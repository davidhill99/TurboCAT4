"""Add missing ADF(s): fill the gaps in a multi-disk set, and replace its damaged disks.

For each disk a set needs, TurboCAT first looks in the collection for a good copy (often there is
one, inside an archive or under another name), then checks any files the user offers. Every
candidate gets a plain verdict before anything is copied:

    good  it is the right disk and a complete, readable copy
    warn  it will probably work, with the reason (another release, not in the TOSEC lists, ...)
    bad   not suitable, with the reason (another game, another disk, cut short, a bad dump ...)

Nothing is written until the user says so. A disk added to the set is written as a plain ADF
beside the set's other disks, named after the set so TurboCAT counts it in. A damaged disk it
replaces can be moved to TurboCAT/Replaced (never deleted). TurboCAT never downloads disks; for
publishers who allowed their old games to be shared it can point to the site that has them.
"""
import hashlib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field

from . import dups, gotek, identify, paths
from . import sets as disksets
from . import versions as vers

FLOPPY = ("adf", "adz", "dms")
TRACK = 11 * 512
DD_SIZE = 80 * 2 * TRACK
REPLACED_DIR = os.path.join(os.path.dirname(paths.repaired_dir()), "Replaced")

# Sites that share a publisher's old Amiga games with its permission (opened in the browser;
# TurboCAT downloads nothing). Matched on the publisher in the set's name.
LEGAL_SITES = {
    "team 17": ("Dream17", "https://dream17.abime.net/", "Team 17 gave permission"),
    "team17": ("Dream17", "https://dream17.abime.net/", "Team 17 gave permission"),
}
LEGAL_LIST = ("Amiga Forever's list of sites with permission", "https://www.amigaforever.com/games/")


@dataclass
class Candidate:
    """One disk that could fill a gap in the set."""
    disk: int = 0                    # which disk of the set it is (0: can't tell)
    mark: str = "bad"                # good, warn or bad
    name: str = ""                   # what it is: its TOSEC name, else its file name
    reasons: list = field(default_factory=list)
    origin: str = "file"             # file (offered by the user) or collection
    where: str = ""                  # its file, for the user
    media_id: int = 0                # collection: its catalogue id; file: its id in the check
    number: int = 0                  # collection: its catalogue number
    top_level: bool = False          # collection: a file of its own (not inside an archive)
    same_name: bool = False          # collection: already named as part of this set
    pad: bool = False                # a cut-short dump whose missing tracks were blank: pad it
    tags: tuple = ()
    verified: bool = False

    @property
    def usable(self):
        return self.mark in ("good", "warn") and self.disk > 0

    def rank(self):
        """Best first: good before warn, verified, the same release as the other disks, from the
        collection, fewest reasons."""
        other = any(r.startswith("Another release") for r in self.reasons)
        return ({"good": 0, "warn": 1, "bad": 2}[self.mark], not self.verified, other,
                self.origin != "collection", len(self.reasons))


def _title(key):
    """'Superfrog (1993)(Team 17)' -> 'superfrog': the game, without year, publisher or tags."""
    return re.sub(r"[^a-z0-9]", "", re.split(r"\s*\(", key or "", maxsplit=1)[0].lower())


def publisher(key):
    m = re.search(r"\(\s*\d{4}[^)]*\)\s*\(([^)]+)\)", key or "")
    return m.group(1).strip() if m else ""


def legal_sites(key):
    """[(site, url, why)] that share this set's publisher's games with permission."""
    site = LEGAL_SITES.get(publisher(key).lower())
    return [site] if site else []


def needed(dset):
    """{disk number: the damaged copy it would replace, or None for a missing disk}."""
    want = {n: None for n in dset.missing}
    for n, it, _ in dset.disks:
        if n in dset.problem_disks:
            want[n] = it
    return dict(sorted(want.items()))


def set_folder(dset):
    """Where the set's disks are: the folder most of them are in."""
    from collections import Counter
    dirs = Counter(os.path.dirname(it.path) for _, it, _ in dset.disks if it.path)
    return dirs.most_common(1)[0][0] if dirs else os.path.expanduser("~")


def _cracks(name):
    return frozenset(m.group(0) for m in disksets._CRACK.finditer(name or ""))


def _low(tags):
    return frozenset(t.lower() for t in tags)


def _release_of_others(dset, n):
    """The crack and trainer tags of the set's other good disks (not disk n)."""
    out = set()
    for m, it, _ in dset.disks:
        if m != n and it.status != "error":
            out |= _cracks(getattr(it, "tosec_name", "") or it.file)
    return frozenset(out)


def name_for_sha(sha):
    """(TOSEC name, True) if the lists know these bytes, else ("", False)."""
    sha = (sha or "").lower()
    if not sha:
        return "", False
    hit = identify.tosec_index().get(sha)
    if hit:
        return hit[0], True
    known = identify.index().get(sha)
    return (known, True) if known else ("", False)


def lists_present():
    return bool(identify.tosec_index()) or bool(identify.index())


def raw_floppy(cat, media_id):
    """The disk's bytes as stored (unpacked from any archive), not padded: to see if it is short."""
    chain = []
    m = cat.media_by_id(media_id)
    while m is not None:
        chain.append(m)
        m = cat.media_by_id(m["parent_id"]) if m["parent_id"] else None
    chain.reverse()
    data, i = gotek.read_outermost(chain)
    for outer, inner in zip(chain[i:], chain[i + 1:]):
        data = gotek._open_inner(data, outer["kind"], inner["inner_path"])
    return gotek._unpack_floppy(chain[-1]["kind"], data)


def blank_tail(data):
    """True if a cut-short dump ends in blank tracks, so the missing ones were very likely blank
    too and padding makes the disk whole."""
    if len(data) >= DD_SIZE or len(data) % TRACK or len(data) < 2 * TRACK:
        return False
    if (DD_SIZE - len(data)) // TRACK > 6:
        return False                  # more than a few tracks gone: too much to guess
    return not any(data[-2 * TRACK:])


def judge(dset, name, status, problems, size, tail_blank, identified, from_lists=None):
    """The verdict on one disk image: (disk number, mark, reasons, pad).

    name: its TOSEC name if known, else its file name; problems: what the scan found;
    size: its length in bytes; identified: True if the TOSEC lists know its checksum."""
    if from_lists is None:
        from_lists = lists_present()
    reasons, pad = [], False
    info = disksets.parse(name)
    if info is None:
        return 0, "bad", ["Can't tell which disk this is: its name has no \"(Disk N of M)\" and "
                          "the disk lists don't know it."], False
    key, n, total = info
    if _title(key) != _title(dset.key):
        return 0, "bad", [f"This is {key}, not part of this set."], False
    want = needed(dset)
    if n not in want:
        if 1 <= n <= dset.expected:
            return n, "bad", [f"Disk {n} is already fine in this set."], False
        return n, "bad", [f"This set has {dset.expected} disks; this is disk {n} of {total}."], False
    mark = "good"
    tags = vers.tags(name)
    low = [t.lower() for t in tags]
    if any(t == "b" or re.fullmatch(r"b\d*", t) for t in low):
        return n, "bad", ["The disk lists call it a bad dump: its contents are known to be damaged."], False
    if any(t == "v" or t.startswith("v ") for t in low):
        return n, "bad", ["The disk lists say it carries a virus."], False
    short = next((p for p in problems if p.startswith("truncated image")), "")
    if short:
        if tail_blank:
            pad, mark = True, "warn"
            reasons.append("Cut short, but the tracks before the gap are blank, so the missing ones "
                           "were very likely blank too. TurboCAT will add blank tracks to make it whole. "
                           "Test it in the emulator.")
        else:
            return n, "bad", ["Cut short: " + short.split(":", 1)[1].split(";")[0].strip()
                              + ", and the end of the disk held data."], False
    other = [p for p in problems if not p.startswith("truncated image")]
    if status == "error" and other:
        return n, "bad", ["Damaged: " + other[0]], False
    if status == "empty":
        return n, "bad", ["The file is empty."], False
    if "u" in low and not short:
        mark = "warn"
        reasons.append("The disk lists call it an underdump: some of the disk may be missing.")
    if "o" in low:
        reasons.append("An overdump (extra tracks at the end): the disk itself is complete.")
    if total != dset.expected:
        mark = "warn"
        reasons.append(f"From a {total}-disk release; this set has {dset.expected} disks, so it "
                       "may be a different version of the game. Test it.")
    mine, theirs = _cracks(name), _release_of_others(dset, n)
    if theirs and _low(mine) != _low(theirs):
        mark = "warn"
        what = ", ".join(sorted(mine)) if mine else "no crack or trainer tag"
        reasons.append(f"Another release: this one is {what}, the other disks are "
                       f"{', '.join(sorted(theirs))}. Disks from different releases don't always "
                       "work together, so test it.")
    if from_lists and not identified:
        mark = "warn"
        reasons.append("Not in the disk lists, so TurboCAT can't confirm it's a known good copy.")
    if "!" in tags:
        reasons.insert(0, "A verified good dump.")
    if mark == "good" and not reasons:
        reasons.append("The right disk, complete and readable.")
    return n, mark, reasons, pad


# ---------------------------------------------------------------- the collection

def from_collection(cat, dset, items=()):
    """Good copies of the disks this set needs that are already catalogued: inside archives, on
    other disks or under other names. Returns [Candidate], best first for each disk."""
    want = needed(dset)
    if not want:
        return []
    title = _title(dset.key)
    in_set = {it.id for _, it, _ in dset.disks}
    damaged = {(getattr(it, "sha1", "") or "") for it in want.values() if it is not None}
    by_id = {it.id: it for it in items}
    out, seen = [], set()
    rows = cat.db.execute(
        "SELECT id, parent_id, number, source, inner_path, kind, status, problems, sha1 FROM media "
        "WHERE kind IN ('adf', 'adz', 'dms') AND status IN ('ok', 'warning')").fetchall()
    for r in rows:
        if r["id"] in in_set:
            continue
        listed, known = name_for_sha(r["sha1"])
        own = os.path.basename((r["inner_path"] or r["source"] or "").rstrip("/"))
        name = listed or own
        info = disksets.parse(name)
        if info is None or _title(info[0]) != title or info[1] not in want:
            continue
        if (r["sha1"] or "") in damaged:
            continue
        n, mark, reasons, pad = judge(dset, name, r["status"], [], DD_SIZE, False, known)
        if mark == "bad":
            continue
        top = r["parent_id"] is None
        where = r["source"] + (f" › {r['inner_path']}" if r["inner_path"] else "")
        number = r["number"] or (cat.top_number(r) if hasattr(cat, "top_number") else 0)
        if (n, r["sha1"]) in seen:
            continue                          # the same disk in several archives: once is enough
        seen.add((n, r["sha1"]))
        it = by_id.get(r["id"])
        out.append(Candidate(
            disk=n, mark=mark, name=identify.stem(name), reasons=reasons, origin="collection",
            where=where, media_id=r["id"], number=number or 0, top_level=top,
            same_name=top and disksets.parse(name)[0].lower() == dset.key.lower() and it is not None,
            tags=tuple(vers.tags(name)), verified="!" in vers.tags(name)))
    out.sort(key=lambda c: (c.disk,) + c.rank())
    return out


# ---------------------------------------------------------------- files the user offers

class Checker:
    """Reads the files the user offers in a catalogue of their own (a temporary file), so the
    real catalogue is untouched until a disk is added."""

    def __init__(self):
        from .catalogue import Catalogue
        self.dir = tempfile.mkdtemp(prefix="turbocat-check-")
        self.cat = Catalogue(os.path.join(self.dir, "check.db"))

    def close(self):
        try:
            self.cat.db.close()
        except Exception:
            pass
        shutil.rmtree(self.dir, ignore_errors=True)

    def check(self, dset, files):
        """[Candidate] for every floppy disk in the files (an archive can hold several)."""
        from . import scanner
        import json
        files = [os.path.abspath(f) for f in files]
        before = {r["id"] for r in self.cat.db.execute("SELECT id FROM media")}
        scanner.scan(files, self.cat, progress=lambda *a, **k: None, add_roots=False,
                     force=set(files))
        out = []
        for path in files:
            rows = self.cat.db.execute(
                "SELECT * FROM media WHERE source=? ORDER BY id", (path,)).fetchall()
            rows = [r for r in rows if r["id"] not in before] or rows
            disks = [r for r in rows if r["kind"] in FLOPPY]
            if not disks:
                out.append(Candidate(mark="bad", name=os.path.basename(path), where=path,
                                     reasons=["Not an Amiga floppy disk image (ADF, ADZ or DMS, "
                                              "or an archive holding one)."]))
                continue
            for r in disks:
                listed, known = name_for_sha(r["sha1"])
                own = os.path.basename((r["inner_path"] or r["source"]).rstrip("/"))
                problems = json.loads(r["problems"] or "[]")
                try:
                    data = raw_floppy(self.cat, r["id"])
                except Exception as ex:          # an archive that can't be unpacked here
                    out.append(Candidate(mark="bad", name=own, where=path,
                                         reasons=[f"Couldn't be read: {ex}"]))
                    continue
                n, mark, reasons, pad = judge(dset, listed or own, r["status"], problems, len(data),
                                              blank_tail(data), known)
                name = listed or own
                out.append(Candidate(
                    disk=n, mark=mark, name=identify.stem(name), reasons=reasons, origin="file",
                    where=path + (f" › {r['inner_path']}" if r["inner_path"] else ""),
                    media_id=r["id"], pad=pad, tags=tuple(vers.tags(name)),
                    verified="!" in vers.tags(name)))
        return out


# ---------------------------------------------------------------- adding

def target_name(dset, cand):
    """The file name a disk gets in the set's folder: the set's own name, so TurboCAT counts it
    in, with the disk's release tags. A padded underdump drops [u] and gains [f] (fixed)."""
    tags = [t for t in cand.tags if t.lower() not in ("u", "!")]
    if cand.pad:
        tags = [t for t in tags if t.lower() != "f"] + ["f"]
    if "!" in cand.tags:
        tags.append("!")
    name = f"{dset.key} (Disk {cand.disk} of {dset.expected})" + "".join(f"[{t}]" for t in tags)
    return gotek.safe_name(name + ".adf", limit=200)


@dataclass
class Added:
    written: list = field(default_factory=list)      # new files
    chosen: list = field(default_factory=list)       # (disk, path) the set now uses, nothing copied
    moved: list = field(default_factory=list)        # (from, to): damaged disks moved aside
    skipped: list = field(default_factory=list)      # (disk, why)


def add(cat, dset, picks, checker=None, move_damaged=True, copy_beside=False):
    """Put the chosen candidates into the set. picks: [Candidate], at most one per disk.

    A catalogued copy that is already a file of this set's name is simply chosen (nothing
    copied) unless copy_beside. Anything else is written as a plain ADF in the set's folder; the
    damaged copy it replaces is then moved to TurboCAT/Replaced if move_damaged."""
    res = Added()
    folder = set_folder(dset)
    want = needed(dset)
    for c in picks:
        if not c.usable or c.disk not in want:
            res.skipped.append((c.disk, "not a usable copy of a disk this set needs"))
            continue
        if c.origin == "collection" and c.top_level and c.same_name and not copy_beside:
            m = cat.media_by_id(c.media_id)
            vers.choose(cat, vers.version_key(m["source"]), m["source"])
            res.chosen.append((c.disk, m["source"]))
            continue
        source_cat = checker.cat if c.origin == "file" else cat
        data = raw_floppy(source_cat, c.media_id)
        if len(data) < DD_SIZE:
            if not c.pad:
                res.skipped.append((c.disk, "cut short"))
                continue
            data += bytes(DD_SIZE - len(data))
        dest = os.path.join(folder, target_name(dset, c))
        there = _free(dest, data)
        # the same bytes may be in the collection already (inside an archive, say): keep this
        # copy, the one named as part of the set, as the one shown
        dups.choose(cat, hashlib.sha1(data).hexdigest(), there or _same(dest, data))
        dest = there
        if dest is not None:
            os.makedirs(folder, exist_ok=True)
            with open(dest + ".part", "wb") as f:
                f.write(data)
            os.replace(dest + ".part", dest)
            res.written.append(dest)
        old = want.get(c.disk)
        if move_damaged and old is not None and old.path and os.path.isfile(old.path) \
                and cat.media_by_id(old.id) is not None and cat.media_by_id(old.id)["parent_id"] is None:
            os.makedirs(REPLACED_DIR, exist_ok=True)
            to = _unique(os.path.join(REPLACED_DIR, os.path.basename(old.path)))
            shutil.move(old.path, to)
            res.moved.append((old.path, to))
    return res


def _free(dest, data):
    """dest, or a free variant of it ([a], [a2] ...); None if the same disk is already there."""
    stem, ext = os.path.splitext(dest)
    sha = hashlib.sha1(data).hexdigest()
    for i in range(0, 20):
        cand = dest if i == 0 else f"{stem}[a{'' if i == 1 else i}]{ext}"
        if not os.path.exists(cand):
            return cand
        with open(cand, "rb") as f:
            if hashlib.sha1(f.read()).hexdigest() == sha:
                return None
    raise ValueError("too many files of that name in the set's folder")


def _same(dest, data):
    """The file in dest's folder, named like dest, that already holds these bytes."""
    stem, ext = os.path.splitext(dest)
    sha = hashlib.sha1(data).hexdigest()
    for i in range(0, 20):
        cand = dest if i == 0 else f"{stem}[a{'' if i == 1 else i}]{ext}"
        if os.path.exists(cand):
            with open(cand, "rb") as f:
                if hashlib.sha1(f.read()).hexdigest() == sha:
                    return cand
    return dest


def _unique(path):
    stem, ext = os.path.splitext(path)
    i = 2
    while os.path.exists(path):
        path = f"{stem} ({i}){ext}"
        i += 1
    return path
