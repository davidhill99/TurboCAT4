"""Readers for Amiga disk images and archives.

Every reader returns a ContainerResult: details about the container itself plus
a flat list of FileEntry objects describing what is inside it.
"""

import datetime
import gzip
import io
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from . import bootblock, lzx, paths, pfs3, tools

DD_SIZE, HD_SIZE = 901120, 1802240
AMIGA_EPOCH = datetime.datetime(1978, 1, 1)


@dataclass
class FileEntry:
    path: str
    size: int = 0
    date: Optional[datetime.datetime] = None
    comment: str = ""
    protect: str = ""
    is_dir: bool = False
    read: Optional[Callable[[], bytes]] = None


@dataclass
class ContainerResult:
    kind: str                       # adf, adz, dms, hdf, lha, lzx, zip, folder
    volume: str = ""
    fs: str = ""
    boot: Optional[dict] = None
    files: List[FileEntry] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)    # corruption / read errors
    warnings: List[str] = field(default_factory=list)    # suspicious, unsupported
    text: List[str] = field(default_factory=list)         # readable text (non-DOS)
    info: dict = field(default_factory=dict)              # extra details
    notes: List[str] = field(default_factory=list)        # harmless quirks worth knowing
    fs_issues: List[str] = field(default_factory=list)    # validator findings, judged later
    inner_image: Optional[bytes] = None                   # e.g. ADF unpacked from DMS
    closers: list = field(default_factory=list)          # files to close once the scan is done


# ---------------------------------------------------------------- detection

# Zip files that aren't Amiga at all. Word, Excel and LibreOffice documents, e-books and Java
# programs are zips inside, and a scan of a whole Dropbox or home folder finds plenty.
OFFICE_EXTS = {".docx", ".docm", ".dotx", ".xlsx", ".xlsm", ".xltx", ".pptx", ".pptm", ".potx",
               ".vsdx", ".odt", ".ods", ".odp", ".odg", ".ott", ".epub", ".jar", ".apk", ".xpi",
               ".3mf", ".kmz", ".numbers", ".pages", ".key"}
# Files that, on their own in a zip, mean it's from a PC or another computer, not an Amiga
PC_FILES = {".pdf", ".txt", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods",
            ".rtf", ".csv", ".htm", ".html", ".json", ".vcf", ".eml", ".msg",
            ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".heic", ".webp", ".tif", ".tiff", ".svg",
            ".mp3", ".mp4", ".m4a", ".mov", ".avi", ".mkv", ".wav", ".opus", ".ogg", ".flac"}
OTHER_ROMS = {".gb", ".gbc", ".gba", ".nes", ".fds", ".sfc", ".smc", ".md", ".gen", ".smd", ".sms",
              ".gg", ".32x", ".n64", ".z64", ".v64", ".nds", ".3ds", ".a26", ".a52", ".a78", ".pce",
              ".lnx", ".ngp", ".ngc", ".ws", ".wsc", ".vb", ".col", ".int", ".vec",
              ".d64", ".t64", ".prg", ".crt", ".tap", ".tzx", ".z80", ".sna", ".st", ".msa", ".stx",
              ".atr", ".xex", ".cdt", ".cpc"}


SYSTEM_JUNK = {".dropbox", ".dropbox.attr", ".ds_store", "thumbs.db", "desktop.ini", ".localized"}


def not_amiga(names):
    """Why a zip, going by the names of the files in it, isn't Amiga ('an Office document'), or
    None if it might be. Amiga zips (disk images, archives, programs, ROMs, music) are kept: only
    documents, e-books, Java programs and zips holding nothing but PC files or other computers'
    games are left out."""
    files = [n.replace("\\", "/") for n in names if n and not n.endswith("/")]
    # markers PCs and cloud drives leave in folders say nothing about what the zip is
    files = [n for n in files if os.path.basename(n).lower() not in SYSTEM_JUNK
             and not n.lower().startswith("__macosx/")]
    low = {n.lower() for n in files}
    if "[content_types].xml" in low:
        return "an Office document"
    if "mimetype" in low:
        return "a LibreOffice document or e-book"
    if "meta-inf/manifest.mf" in low and any(n.endswith((".class", ".dex")) for n in low):
        return "a Java or Android program"
    if not files:
        return None
    exts = {os.path.splitext(n)[1] for n in low}
    if exts <= OTHER_ROMS:
        return "a game for another computer or console"
    if exts <= PC_FILES | OTHER_ROMS:
        return "PC documents, pictures or media"
    return None


def zip_not_amiga(path):
    """not_amiga() for a zip file on disk, reading only its list of files (quick, even for a big
    zip). None if it might be Amiga or can't be read."""
    import zipfile
    if os.path.splitext(path)[1].lower() in OFFICE_EXTS:
        return "an Office document"
    try:
        with zipfile.ZipFile(path) as z:
            return not_amiga(z.namelist())
    except Exception:
        return None


def detect(name: str, head: bytes, size: int) -> Optional[str]:
    """Identify a file by its content (and size/extension as a fallback)."""
    ext = os.path.splitext(name)[1].lower()
    if head[:4] == b"DMS!":
        return "dms"
    if len(head) >= 7 and head[2:5] in (b"-lh", b"-lz") and head[6:7] == b"-":
        return "lha"
    if head[:3] == b"LZX":
        return "lzx"
    if head[:4] == b"PK\x03\x04":
        return "zip"
    if head[:8] in (b"UAE-1ADF", b"UAE--ADF"):
        return "extadf"
    if head[:2] == b"\x1f\x8b" and ext in (".adz", ".gz"):
        return "adz"
    if size in (DD_SIZE, HD_SIZE) or ext == ".adf":
        return "adf"
    if ext in (".hdf", ".hdz", ".hdd", ".rdb") or b"RDSK" in head[:512]:
        return "hdf"
    return None


# ---------------------------------------------------------------- AmigaDOS

def _walk_volume(vol) -> List[FileEntry]:
    out = []

    def walk(node, prefix):
        for e in node.get_entries_sorted_by_name():
            name = e.get_file_name().get_unicode_name()
            path = f"{prefix}{name}"
            mi = e.get_meta_info()
            try:
                date = AMIGA_EPOCH + datetime.timedelta(seconds=int(mi.get_mod_time()))
            except Exception:
                date = None
            try:
                comment = mi.get_comment_unicode_str() or ""
            except Exception:
                comment = ""
            prot = mi.get_protect_short_str() if hasattr(mi, "get_protect_short_str") else ""
            if e.is_dir():
                out.append(FileEntry(path, 0, date, comment, prot, True))
                walk(e, path + "/")
            else:
                out.append(FileEntry(path, e.get_size(), date, comment, prot, False,
                                     (lambda f=e: bytes(f.get_file_data()))))

    walk(vol.get_root_dir(), "")
    return out


def _validate(blkdev):
    """Run amitools' filesystem validator; return (errors, warnings) messages."""
    from amitools.fs.validate.Validator import Validator
    from amitools.fs.validate.Log import Log
    v = Validator(blkdev, min_level=Log.WARN)
    boot_dos, _ = v.scan_boot()
    if boot_dos and v.scan_root():
        v.scan_dir_tree()
        v.scan_files()
        v.scan_bitmap()
    errs = [str(e) for e in v.log.entries if e.level >= Log.ERROR]
    warns = [str(e) for e in v.log.entries if e.level == Log.WARN]
    return errs, warns


def read_dos_blkdev(blkdev, res: ContainerResult, validate=True):
    from amitools.fs.ADFSVolume import ADFSVolume
    vol = ADFSVolume(blkdev)
    vol.open()
    res.volume = vol.get_volume_name().get_unicode()
    res.files = _walk_volume(vol)
    if validate:
        try:
            errs, warns = _validate(blkdev)
        except Exception as ex:          # validator itself failed
            res.notes.append(f"filesystem check could not run: {ex}")
            return vol
        bitmap = [m for m in errs + warns if "bitmap" in m.lower()]
        if bitmap:
            # Games often leave the free-space map stale or blank on purpose; files still read.
            res.notes.append("free-space map (bitmap) does not match the files; common on game "
                             "disks and harmless while every file reads")
        res.fs_issues += [" ".join(m.split()) for m in errs + warns if m not in bitmap][:20]
    return vol


def read_pfs3_blkdev(blkdev, res: ContainerResult):
    """List a PFS3 partition (DosType PFS\\1-3, PDS\\3) into res, like read_dos_blkdev."""
    vol = pfs3.open_blkdev(blkdev)
    res.volume = vol.name
    res.fs = "PFS3"
    res.info["dostype"] = f"{vol.dostype[:3].decode('latin-1')}\\{vol.dostype[3]}"   # PFS\1
    for path, e in vol.walk():
        out = FileEntry(path, 0 if e.is_dir else e.size, e.date, e.comment,
                        pfs3.protect_str(e.protect), e.is_dir)
        if not e.is_dir:
            out.read = lambda e=e: vol.read_file(e)
        res.files.append(out)
    res.problems += vol.errors
    if vol.skipped_links:
        res.notes.append(f"{vol.skipped_links} link{'s' if vol.skipped_links != 1 else ''} "
                         "(hard or soft) not listed")
    return vol


# ---------------------------------------------------------------- ADF

def read_adf(data: bytes, kind="adf", validate=True) -> ContainerResult:
    from amitools.fs.blkdev.ADFBlockDevice import ADFBlockDevice
    res = ContainerResult(kind)
    if len(data) < 1024:
        res.problems.append(f"not a usable ADF: only {len(data)} bytes")
        return res
    if len(data) not in (DD_SIZE, HD_SIZE):
        track = 11 * 512
        if len(data) < DD_SIZE:
            short = DD_SIZE - len(data)
            tracks = short / track
            what = (f"{int(tracks)} track{'s' if tracks != 1 else ''}" if short % track == 0
                    else f"{short:,} bytes")
            res.problems.append(f"truncated image: {what} short of a full disk "
                                f"({len(data):,} of {DD_SIZE:,} bytes); the end of the disk is missing")
            data = data + bytes(short)       # pad so whatever survives can still be listed
        else:
            # Overdumps (TOSEC "[o]"): the whole disk plus extra tracks past the end, usually
            # 81-84 cylinders. The disk itself is complete, so read it at its normal size.
            base = HD_SIZE if len(data) > HD_SIZE else DD_SIZE
            btrack = track * (2 if base == HD_SIZE else 1)
            extra = len(data) - base
            if extra % btrack == 0 and extra // btrack <= 10:
                n = extra // btrack
                tail = data[base:]
                res.notes.append(
                    f"overdump: {n} extra track{'s' if n != 1 else ''} past the end of the disk "
                    + ("(they hold data - some copy-protected disks use them)"
                       if tail.count(0) != len(tail) else "(blank)")
                    + "; the disk itself is complete")
                data = data[:base]
            else:
                res.problems.append(f"unexpected ADF size {len(data):,} bytes "
                                    f"(expected {DD_SIZE:,} or {HD_SIZE:,})")
                data = data[:HD_SIZE] if len(data) > HD_SIZE else data + bytes(HD_SIZE - len(data))
    hd = len(data) == HD_SIZE
    res.info["density"] = "HD" if hd else "DD"
    res.boot = bootblock.analyse(data[:1024])
    if res.boot["kind"].endswith("SUSPICIOUS"):
        res.warnings.append("bootblock: " + "; ".join(res.boot["flags"]))
    res.notes += [f"bootblock: {n}" for n in res.boot.get("notes", [])]
    res.fs = res.boot["fs"] or ""

    if res.boot["dos"] and len(data) in (DD_SIZE, HD_SIZE):
        try:
            blk = ADFBlockDevice(None, read_only=True, fobj=io.BytesIO(data), hd=hd)
            blk.open()
            read_dos_blkdev(blk, res, validate)
            return res
        except Exception as ex:
            if res.boot["bootable"]:
                # DOS boot code but no readable filesystem: custom loader disk
                res.info["format"] = "non-DOS (custom loader)"
            else:
                res.info["format"] = "custom-format data disk (AmigaDOS header only)"
                res.warnings.append("AmigaDOS header but no readable filesystem: usually a game "
                                    f"data disk in its own format, occasionally damage ({ex})")
    else:
        res.info["format"] = "non-DOS"

    # Non-DOS disk: record readable text and track usage for identification
    res.text = bootblock.readable_strings(data, 8, 60)
    track = 11 * 512 * (2 if hd else 1)
    blank = sum(1 for t in range(len(data) // track)
                if data[t * track:(t + 1) * track].count(0) == track)
    res.info["blank_tracks"] = blank
    return res


# ---------------------------------------------------------------- DMS / ADZ

def read_dms(data: bytes) -> ContainerResult:
    exe = tools.which("xdms")
    if not exe:
        r = ContainerResult("dms")
        r.warnings.append("DMS not unpacked: the 'xdms' tool is not installed")
        return r
    with tempfile.TemporaryDirectory() as td:
        src, dst = os.path.join(td, "in.dms"), os.path.join(td, "out.adf")
        with open(src, "wb") as f:
            f.write(data)
        p = subprocess.run([exe, "-q", "u", src, "+" + dst], capture_output=True, text=True, **paths.no_window())
        if not os.path.exists(dst):
            r = ContainerResult("dms")
            r.problems.append("DMS could not be unpacked: "
                              + (p.stderr or p.stdout).strip()[:200])
            return r
        with open(dst, "rb") as f:          # closed before its folder goes (Windows insists)
            adf = f.read()
    res = read_adf(adf, "dms")
    res.inner_image = adf
    if p.returncode != 0:
        res.problems.append("DMS unpacked with errors (CRC or packing problem)")
    return res


def read_adz(data: bytes) -> ContainerResult:
    try:
        adf = gzip.decompress(data)
    except Exception as ex:
        r = ContainerResult("adz")
        r.problems.append(f"ADZ could not be decompressed: {ex}")
        return r
    res = read_adf(adf, "adz")
    res.inner_image = adf
    return res


# ---------------------------------------------------------------- HDF

def read_hdf(path_or_data) -> ContainerResult:
    """Read a hard-disk image: RDB with partitions, or a single bare partition."""
    from amitools.fs.blkdev.RawBlockDevice import RawBlockDevice
    from amitools.fs.rdb.RDisk import RDisk
    res = ContainerResult("hdf")
    fobj = io.BytesIO(path_or_data) if isinstance(path_or_data, (bytes, bytearray)) else None
    fname = None if fobj else path_or_data
    raw = RawBlockDevice(fname, read_only=True, fobj=fobj)
    raw.open()
    res.closers.append(raw.close)   # the scan reads files from it later; Windows locks it while open
    try:
        rdisk = RDisk(raw)
        if rdisk.open():
            res.info["layout"] = "RDB"
            parts = []
            for i in range(rdisk.get_num_partitions()):
                p = rdisk.get_partition(i)
                dn = p.get_drive_name()
                pname = dn.get_unicode() if hasattr(dn, "get_unicode") else str(dn)
                pres = ContainerResult("partition")
                pname_desc = pname
                try:
                    blk = p.create_blkdev()
                    blk.open()
                    first = blk.read_block(0)
                    pres.boot = bootblock.analyse((first + blk.read_block(1))[:1024]) if blk.block_bytes == 512 else None
                    if first[:3] == b"DOS":
                        pres.fs = bootblock.DOS_TYPES.get(first[3], "")
                        read_dos_blkdev(blk, pres)
                        pname_desc = f"{pname} ({pres.volume}, {pres.fs})"
                    elif pfs3.is_pfs(first):
                        read_pfs3_blkdev(blk, pres)
                        pname_desc = f"{pname} ({pres.volume}, {pres.fs})"
                    else:
                        tag = first[:4].rstrip(b"\x00")
                        pres.warnings.append(
                            f"partition {pname}: filesystem {tag.decode('latin-1', 'replace')!r} "
                            "is not supported yet (only OFS/FFS and PFS3)")
                except Exception as ex:
                    pres.problems.append(f"partition {pname}: {ex}")
                parts.append(pname_desc)
                if pres.fs and not res.fs:
                    res.fs = pres.fs
                res.files += [FileEntry(f"{pname}:{fe.path}", fe.size, fe.date, fe.comment,
                                        fe.protect, fe.is_dir, fe.read) for fe in pres.files]
                res.problems += [f"{pname}: {m}" for m in pres.problems]
                res.warnings += [m if m.startswith("partition") else f"{pname}: {m}"
                                 for m in pres.warnings]
                if pres.fs == "PFS3":       # (OFS/FFS partition notes have never been passed up)
                    res.notes += [f"{pname}: {m}" for m in pres.notes]
                if not res.volume and pres.volume:
                    res.volume = pres.volume
            res.info["partitions"] = parts
            return res
    except Exception as ex:
        res.problems.append(f"RDB could not be read: {ex}")
        return res

    # No RDB: try a bare partition image (common for emulator HDFs)
    res.info["layout"] = "single partition"
    first = raw.read_block(0)
    if pfs3.is_pfs(first):
        try:
            read_pfs3_blkdev(raw, res)
        except Exception as ex:
            res.fs = "PFS3"
            res.problems.append(f"filesystem unreadable: {ex}")
        return res
    if first[:3] != b"DOS":
        res.warnings.append("not an AmigaDOS hard disk image (no RDB, no DOS partition)")
        return res
    from amitools.fs.blkdev.BlkDevFactory import BlkDevFactory
    res.fs = bootblock.DOS_TYPES.get(first[3], "")
    try:
        if fname:
            blk = BlkDevFactory().open(fname, read_only=True)
        else:
            tmp = tempfile.NamedTemporaryFile(suffix=".hdf", delete=False)
            tmp.write(path_or_data)
            tmp.close()
            blk = BlkDevFactory().open(tmp.name, read_only=True)
        res.closers.append(blk.close)
        read_dos_blkdev(blk, res)
    except Exception as ex:
        res.problems.append(f"filesystem unreadable: {ex}")
    finally:
        if not fname:
            os.unlink(tmp.name)
    return res


# ---------------------------------------------------------------- archives

# (program, arguments, folder to run it in): lha (lhasa or jlha) also reads -lh1-, and is run inside
# the output folder because jlha ignores w=<dir>. 7-Zip reads some header types but not -lh1-.
LHA_TOOLS = (("7z", ["x", "-y", "-bd", "-bso0", "-bsp0", "-oout", "--", "arc.lha"], "."),
             ("lha", ["xqf", "../arc.lha"], "out"))

# Helper programs, and the start of the problem or warning an item gets when one couldn't help.
# When one of these is installed after a scan, the items with its message are read again once.
HELPER_TOOLS = {"7z": "LHA archive unreadable", "lha": "LHA archive unreadable",
                "xdms": "DMS not unpacked"}


def helper_tools():
    """The helper programs installed on this computer."""
    return sorted(t for t in HELPER_TOOLS if tools.which(t))


# What to install to fix an item with one of these messages: (message start, program, package)
LOCAL_FIXES = (("LHA archive unreadable", "lha", "lhasa"),
               ("DMS not unpacked", "xdms", "xdms"))


def local_fixes(messages):
    """The helper programs that would let TurboCAT read what these problems or warnings say it
    couldn't: [(program, package, installed now)], one per program."""
    out = []
    for start, prog, pkg in LOCAL_FIXES:
        if any(start in m for m in messages):
            out.append((prog, pkg, tools.which(prog) is not None))
    return out


def amiga_text(s):
    """A name read back from this computer's disk that isn't valid UTF-8 (an Amiga name in Latin-1,
    like "Français", unpacked by lha) as proper text. Valid names are left as they are."""
    if not isinstance(s, str):
        return s
    try:
        s.encode("utf-8")
        return s
    except UnicodeEncodeError:
        raw = s.encode("utf-8", "surrogateescape")
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("latin-1")


def _lha_with_tool(data):
    """Open an LHA archive with 7-Zip or lha, for the old ones lhafile can't read (the -lh1- method
    of 1990-91, header variants). Returns a list of FileEntry, or None if no tool could."""
    for tool, args, run_in in LHA_TOOLS:
        exe = tools.which(tool)
        if not exe:
            continue
        with tempfile.TemporaryDirectory(prefix="turbocat-lha-") as tmp:
            with open(os.path.join(tmp, "arc.lha"), "wb") as f:
                f.write(data)
            out = os.path.join(tmp, "out")
            os.makedirs(out)
            try:
                r = subprocess.run([exe] + args, cwd=os.path.join(tmp, run_in), capture_output=True,
                                   timeout=60, **paths.no_window())
            except (OSError, subprocess.TimeoutExpired):
                continue
            entries = []
            for folder, dirs, files in os.walk(out):
                for name in sorted(dirs) + sorted(files):
                    full = os.path.join(folder, name)
                    rel = amiga_text(os.path.relpath(full, out).replace(os.sep, "/"))
                    if os.path.islink(full):
                        continue
                    st = os.stat(full)
                    date = datetime.datetime.fromtimestamp(st.st_mtime)
                    if os.path.isdir(full):
                        entries.append(FileEntry(rel, 0, date, "", "", True, None))
                    else:
                        with open(full, "rb") as f:
                            content = f.read()
                        entries.append(FileEntry(rel, len(content), date, "", "", False,
                                                 (lambda c=content: c)))
            # 7-Zip says when it fails; jlha doesn't, so judge by what it wrote
            if (r.returncode == 0 or tool != "7z") and any(not e.is_dir for e in entries):
                return entries
    return None


def read_lha(data: bytes) -> ContainerResult:
    import lhafile
    res = ContainerResult("lha")
    try:
        arc = lhafile.LhaFile(io.BytesIO(data))
        for info in arc.infolist():
            if info.compress_type not in (b"-lh0-", b"-lh4-", b"-lh5-", b"-lh6-", b"-lh7-", b"-lhd-"):
                raise ValueError(f"unsupported compression {info.compress_type!r}")
    except Exception as ex:
        files = _lha_with_tool(data)
        if files is None:
            res.problems.append(f"LHA archive unreadable: {ex}")
        else:
            res.files = files
        return res
    for info in arc.infolist():
        name = info.filename.replace("\\", "/")
        is_dir = info.compress_type == b"-lhd-" or name.endswith("/")
        comment = info.comment.decode("latin-1") if isinstance(info.comment, bytes) else (info.comment or "")

        def reader(n=info.filename, a=arc):
            return a.read(n)

        res.files.append(FileEntry(name.rstrip("/"), info.file_size, info.date_time,
                                   comment, "", is_dir, None if is_dir else reader))
    return res


def read_zip(data: bytes) -> ContainerResult:
    """ZIP archives, as used by TOSEC and most download sites (usually one image each)."""
    import zipfile
    res = ContainerResult("zip")
    try:
        arc = zipfile.ZipFile(io.BytesIO(data))
    except Exception as ex:
        res.problems.append(f"ZIP archive unreadable: {ex}")
        return res
    for info in arc.infolist():
        name = info.filename.replace("\\", "/")
        is_dir = info.is_dir()
        try:
            date = datetime.datetime(*info.date_time)
        except ValueError:
            date = None

        def reader(i=info, a=arc):
            return a.read(i)

        res.files.append(FileEntry(name.rstrip("/"), info.file_size, date,
                                   info.comment.decode("latin-1", "replace"), "", is_dir,
                                   None if is_dir else reader))
    return res


def read_lzx(data: bytes) -> ContainerResult:
    res = ContainerResult("lzx")
    try:
        for e in lzx.list_lzx(data):
            res.files.append(FileEntry(e["name"], e["size"], e["date"], e["comment"]))
        res.info["note"] = "LZX: contents listed, files not unpacked"
    except Exception as ex:
        res.problems.append(f"LZX archive unreadable: {ex}")
    return res


# ---------------------------------------------------------------- folders

AMIGA_FOLDER_MARKERS = ("s/startup-sequence", "c/loadwb", "libs/exec.library",
                        "_uaefsdb.___", "devs/system-configuration")


def looks_like_amiga_folder(path: str) -> bool:
    for m in AMIGA_FOLDER_MARKERS:
        parts = m.split("/")
        cur = path
        ok = True
        for p in parts:
            try:
                match = next((x for x in os.listdir(cur) if x.lower() == p), None)
            except (NotADirectoryError, PermissionError, FileNotFoundError):
                match = None
            if match is None:
                ok = False
                break
            cur = os.path.join(cur, match)
        if ok:
            return True
    return False


def read_folder(path: str) -> ContainerResult:
    res = ContainerResult("folder", volume=os.path.basename(os.path.normpath(path)))
    for root, dirs, files in os.walk(path):
        dirs.sort()
        rel_root = os.path.relpath(root, path)
        rel_root = "" if rel_root == "." else rel_root.replace(os.sep, "/") + "/"
        for d in dirs:
            st = os.stat(os.path.join(root, d))
            res.files.append(FileEntry(rel_root + d, 0,
                                       datetime.datetime.fromtimestamp(st.st_mtime), is_dir=True))
        for f in sorted(files):
            if f.lower() in ("_uaefsdb.___",) or f.lower().endswith(".uaem"):
                continue
            full = os.path.join(root, f)
            st = os.stat(full)
            res.files.append(FileEntry(rel_root + f, st.st_size,
                                       datetime.datetime.fromtimestamp(st.st_mtime),
                                       read=(lambda p=full: open(p, "rb").read())))
    return res


def read_module(data: bytes, name: str = "module") -> ContainerResult:
    """A music module on its own (a .mod, .xm, .s3m... in a PC folder): one item holding one tune."""
    from . import music
    res = ContainerResult("module")
    found = music.identify(name, data)
    if found:
        res.info["format"] = f"{found[0]} music module"
        if found[1]:
            res.volume = found[1]
    res.files.append(FileEntry(os.path.basename(name), len(data), None, "", "", False,
                               (lambda d=data: d)))
    return res


def read_kickstart(data: bytes, path: str = "") -> ContainerResult:
    """A Kickstart ROM: its release and version, and which Amiga models it suits."""
    from . import emulator
    res = ContainerResult("kickstart")
    key = emulator.read_key(os.path.dirname(path)) if path and data[:11] == emulator.AF_HEADER else None
    rom, encrypted = emulator.rom_data(data, key)
    af = " (Amiga Forever, encrypted)" if encrypted else ""
    if rom is None:
        res.info["format"] = "Amiga ROM" + af
        if encrypted and not key:
            res.volume = "Kickstart ROM"
            res.warnings.append("encrypted Amiga Forever ROM: rom.key isn't beside it, so its "
                                "version can't be read and emulators can't use it")
        else:
            res.volume = "Other Amiga ROM"         # e.g. a CD32 FMV cartridge ROM
        return res
    rd = emulator.describe_rom(rom)
    res.volume = rd["name"]
    if rd["machine"] in emulator.NOT_FOR_PLAY and rd["machine"] not in rd["name"]:
        res.volume += f" ({rd['machine']})"
    res.info["format"] = ("Kickstart ROM" if rd["kickstart"] else
                          "AROS ROM" if rd["aros"] else "Amiga ROM") + af
    if rd["version"]:
        res.info["kickstart"] = rd["version"]
    if rd["machine"]:
        res.info["machine"] = rd["machine"]
    res.info["rom_crc"] = rd["crc"]
    res.info["rom_size"] = f"{len(rom) // 1024} KB"
    res.info["models"] = (emulator.models_for(rd["major"], rd["minor"], rd["crc"])
                          if rd["kickstart"] else [])
    return res


READERS = {"adf": read_adf, "dms": read_dms, "adz": read_adz,
           "lha": read_lha, "lzx": read_lzx, "zip": read_zip,
           "module": read_module}
