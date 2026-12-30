"""The games and demos an AGS2 menu offers (AmigaVision and other AGS2 hard disks).

AGS2 keeps its menu as folders of small files on the disk:
  AGS2/[ All Games - By Title ].ags/A.ags/Agony.run   execute "AGS:Run/Game/Agony (AGA)[en]"
  AGS2/[ All Games - By Title ].ags/A.ags/Agony.txt   Title:, Developer:, Released:, Hardware: ...
  AGS2/[ All Games - By Title ].ags/A.ags/Agony.iff   a screenshot
  AGS2/Run/Game/Agony (AGA)[en]                       ags-cd "G/A/Agony"; whdload "Agony.slave" ...
  AGS2/RunQuiet/Game/Agony (AGA)[en]                  the same, with no splash wait
A menu entry can be in many menus (by title, by year, charts); each launch script counts once.
AmigaVision starts one of them at boot when MiSTer:ags_boot holds its RunQuiet name.
"""
import contextlib
import os
import posixpath
import re

RUN = re.compile(r'execute\s+"?AGS:Run/([^/"]+)/([^"\n]+)"?', re.I)
NOTIFY = re.compile(r'ags-notify\s+TITLE="([^"]*)"', re.I)
CD = re.compile(r'ags-cd\s+(?:"([^"]+)"|(\S+))', re.I)
SLAVE = re.compile(r'whdload\s+(?:>\S+\s+)?"?([^"\s]+\.slave)"?', re.I)
FIELD = re.compile(r"^\s*([A-Za-z][A-Za-z ]*?):\s*(.*?)\s*$")
# Menus to take an entry's name from, best first: the plain list of everything by title.
MENUS = ("[ all games - by title ].ags", "[ all games - non-english ].ags", "[ demo scene ].ags")
QUIET = ("Game", "Demo")                    # kinds AmigaVision's boot hook (ags-launch) can start
MAX_TEXT = 64 * 1024


def root(path):
    """'DH0:AGS2/' for any path inside an AGS2 folder, else None."""
    i = path.lower().find("ags2/")
    if i < 0 or (i and path[i - 1] not in ":/"):
        return None
    return path[:i + 5]


def wanted(path):
    """Is this a file collect() reads: a menu entry (.run, .txt) or a launch script?"""
    top = root(path)
    if not top:
        return False
    rest = path[len(top):]
    low = rest.lower()
    if low.startswith(("run/", "runquiet/")):
        return low.startswith("run/") and low.count("/") == 2
    return low.endswith((".run", ".txt")) and ".ags/" in low


def _text(b):
    return b[:MAX_TEXT].decode("latin-1", "replace").replace("\r", "")


def _rank(menu_path):
    low = menu_path.lower()
    for i, m in enumerate(MENUS):
        if m in low:
            return (i, low.count("/"), low)
    return (len(MENUS), low.count("/"), low)


def collect(texts, listing=()):
    """The entries an AGS2 menu offers, from {path: bytes} of the files wanted() picks and the
    disk's file list (to see which have a RunQuiet script). Sorted by title."""
    have = {p.lower() for p in listing} | {p.lower() for p in texts}
    best = {}                                       # (root, kind, name) -> .run path
    for path, data in texts.items():
        if not path.lower().endswith(".run") or path.lower().startswith(
                (root(path) or "").lower() + "run"):
            continue
        m = RUN.search(_text(data))
        if not m:
            continue                                # options, not something to start
        key = (root(path), m.group(1), m.group(2).strip())
        if key not in best or _rank(path) < _rank(best[key]):
            best[key] = path
    by_lower = {p.lower(): p for p in texts}
    out = []
    for (top, kind, name), run in best.items():
        base = run[:-4]
        info = {}
        txt = by_lower.get((base + ".txt").lower())
        if txt:
            for line in _text(texts[txt]).splitlines():
                f = FIELD.match(line)
                if f and f.group(2):
                    info[f.group(1).strip().lower()] = f.group(2)
        script = by_lower.get(f"{top}Run/{kind}/{name}".lower())
        if script:
            s = _text(texts[script])
            for rx, key in ((NOTIFY, "notify"), (CD, "folder"), (SLAVE, "slave")):
                f = rx.search(s)
                if f:
                    info[key] = next(g for g in f.groups() if g is not None)
        title = info.pop("title", "") or info.get("notify") or posixpath.basename(base)
        pic = base + ".iff"
        out.append({
            "title": title, "kind": kind, "name": name,
            "quiet": f"{top}runquiet/{kind}/{name}".lower() in have and kind in QUIET,
            "entry": run, "picture": pic if pic.lower() in have else "", "info": info})
    out.sort(key=lambda e: (e["title"].lower(), e["name"].lower()))
    return out


# ---------------------------------------------------------------- reading an image's menu again

def _volumes(hdf):
    """{drive name upper: reader(path) -> bytes} for an HDF's partitions, opened read-only."""
    from amitools.fs.blkdev.RawBlockDevice import RawBlockDevice
    from amitools.fs.rdb.RDisk import RDisk
    from . import pfs3
    raw = RawBlockDevice(hdf, read_only=True)
    raw.open()
    try:
        return _volumes_of(raw)
    except Exception:
        raw.close()                   # left open, Windows would keep the image locked
        raise


def _volumes_of(raw):
    from amitools.fs.rdb.RDisk import RDisk
    from . import pfs3
    blks = []
    rd = RDisk(raw)
    if rd.open():
        for i in range(rd.get_num_partitions()):
            p = rd.get_partition(i)
            dn = p.get_drive_name()
            blk = p.create_blkdev()
            blk.open()
            blks.append(((dn.get_unicode() if hasattr(dn, "get_unicode") else str(dn)).upper(), blk))
    else:
        blks.append(("", raw))
    vols = {}
    for name, blk in blks:
        first = blk.read_block(0)
        if pfs3.is_pfs(first):
            vols[name] = _pfs_reader(pfs3.open_blkdev(blk))
        elif first[:3] == b"DOS":
            vols[name] = _dos_reader(blk)
    return vols, raw


def _pfs_reader(vol):
    from . import pfs3
    dirs = {}

    def listing(anode):
        if anode not in dirs:
            dirs[anode] = {e.name.lower(): e for e in vol.list_dir(anode)}
        return dirs[anode]

    def read(path):
        node, e = pfs3.ANODE_ROOTDIR, None
        for part in [x for x in path.split("/") if x]:
            e = listing(node).get(part.lower())
            if e is None:
                raise FileNotFoundError(path)
            node = e.anode
        if e is None or e.is_dir:
            raise IsADirectoryError(path)
        return vol.read_file(e)
    return read


def _dos_reader(blk):
    from amitools.fs.ADFSVolume import ADFSVolume
    from amitools.fs.FSString import FSString
    vol = ADFSVolume(blk)
    vol.open()

    def read(path):
        node = vol.get_path_name(FSString(path))
        if node is None or node.is_dir():
            raise FileNotFoundError(path)
        return bytes(node.get_file_data())
    return read


@contextlib.contextmanager
def open_image(hdf):
    """with open_image(hdf) as read: read(path) is one file's bytes ('DH0:AGS2/...', or no drive
    for a bare partition). The image is opened read-only and never loaded whole."""
    vols, raw = _volumes(hdf)

    def read(path):
        drive, _, rest = path.rpartition(":")
        reader = vols.get(drive.upper())
        if reader is None:
            raise FileNotFoundError(path)
        return reader(rest)
    try:
        yield read
    finally:
        raw.close()


def read_image(hdf, paths):
    """{path: bytes} for these paths read from the image (open_image). Paths that can't be read
    are left out."""
    out = {}
    with open_image(hdf) as read:
        for p in paths:
            try:
                out[p] = read(p)
            except Exception:
                pass
    return out


def unread(cat, mid):
    """What to read from the image when its list isn't known yet: (path, size, mtime, wanted paths,
    every AGS2 path), else None. A disk with no AGS2 menu is recorded as having none."""
    if cat.disk_games(mid) is not None:
        return None
    m = cat.media_by_id(mid)
    paths = [r[0] for r in cat.db.execute(
        "SELECT path FROM files WHERE media_id=? AND is_dir=0 AND path LIKE '%AGS2/%'", (mid,))]
    want = [p for p in paths if wanted(p)]
    if not (want and m and m["kind"] == "hdf" and not m["parent_id"]):
        cat.set_disk_games(mid, [])
        return None
    return m["source"], m["size"], m["mtime"], want, paths


def read_menu(source, size, mtime, want, paths):
    """The list, read from the image (read-only); None if it has gone or changed since it was
    catalogued (so it is tried again another time). Safe to run in the background."""
    try:
        st = os.stat(source)
        if (size, mtime) != (st.st_size, st.st_mtime):
            return None
        return collect(read_image(source, want), paths)
    except Exception:
        return None


def load(cat, mid):
    """The AGS2 entries of a catalogued hard disk image. Catalogues from before they were collected
    at scan time read them from the image once (read-only) and keep them. An image that has gone
    or changed since it was catalogued gives [] and is tried again next time."""
    job = unread(cat, mid)
    if job is None:
        return cat.disk_games(mid) or []
    games = read_menu(*job)
    if games is None:
        return []
    cat.set_disk_games(mid, games)
    return games


def favourite_games(cat):
    """The starred entries of every hard disk's list (favourites.game_key), by title, each with
    its disk's id ("mid") and file ("source")."""
    from . import favourites
    keys = [k for kind, k in favourites.load(cat) if kind == "game"]
    if not keys:
        return []
    disks = {}                                     # file name -> disk: one that is there, if any is
    for m in cat.db.execute("SELECT id, source FROM media WHERE parent_id IS NULL AND kind='hdf' ORDER BY number"):
        name = os.path.basename(m["source"])
        if name not in disks or not os.path.exists(disks[name]["source"]):
            disks[name] = m
    by_disk = {}
    for key in keys:
        name, kind, what = key.split("/", 2)
        if name in disks:
            by_disk.setdefault(disks[name]["id"], (disks[name], set()))[1].add((kind, what))
    out = []
    for m, wanted_here in by_disk.values():
        games = cat.disk_games(m["id"]) or []
        if any(kind == "WHDLoad" for kind, _ in wanted_here):
            games = games + whd_folders(cat, m["id"], games)
        out += [dict(g, mid=m["id"], source=m["source"]) for g in games
                if (g["kind"], g["name"]) in wanted_here]
    out.sort(key=lambda g: g["title"].lower())
    return out


# ---------------------------------------------------------------- WHDLoad folders it doesn't list

_JOINS = re.compile(r"(?<=[a-z])(?=[A-Z0-9])(?<!\bMc)(?<!\sMc)|(?<=[0-9])(?=[A-Z][a-z])|(?<=[A-Z])(?=[A-Z][a-z])|"
                    r"(?<=[0-9])(?=(?:AGA|NTSC|CD32|CDTV|CD|ECS|OCS|MT32)(?![a-z]))")


def spaced(name):
    """A WHDLoad folder's name as a title: 'SuperfrogDemoCUAmiga' -> 'Superfrog Demo CU Amiga',
    'Zool2AGA' -> 'Zool 2 AGA'. A name with spaces already is left alone."""
    if " " in name or "_" in name:
        return name
    return " ".join(_JOINS.sub(" ", name.replace("&", " & ")).split())


def whd_folders(cat, mid, games=()):
    """WHDLoad game folders on a catalogued disk that its menu doesn't offer (all of them on a disk
    with no AGS2 menu), as entries of kind "WHDLoad": started from a copy of the folder by the
    emulator's own WHDLoad booter, not by the menu."""
    listed = {g["info"].get("folder", "").strip("/").lower() for g in games} - {""}
    slaves = {}
    for (path,) in cat.db.execute(
            "SELECT path FROM files WHERE media_id=? AND is_dir=0 AND lower(path) LIKE '%.slave'", (mid,)):
        folder, _, name = path.rpartition("/")
        low = folder.lower()
        inside = low.split(":", 1)[-1]
        if not folder or "/libs/" in f"/{inside}/":       # xfd's slaves aren't games
            continue
        parts = inside.split("/")
        if any("/".join(parts[i:]) in listed for i in range(len(parts))):
            continue
        slaves.setdefault(folder, name)
    out = [{"title": spaced(posixpath.basename(folder)), "kind": "WHDLoad", "name": folder, "quiet": False,
            "entry": "", "picture": "", "info": {"folder": folder, "slave": slave}}
           for folder, slave in slaves.items()]
    out.sort(key=lambda e: e["title"].lower())
    return out
