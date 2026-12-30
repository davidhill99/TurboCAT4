"""Every game in the collection, wherever it is: loose disks, disk sets and WHDLoad archives, and
each game inside a hard disk image (AGS2 and AmigaVision menus, and WHDLoad folders no menu lists).
The same game in several places is one entry, which lists its copies (the Games view of the list).
"""
import hashlib
import os
import re

from . import ags, amigaimg, paths, pictures

SHOT_DIR = os.path.join(paths.cache_dir(), "game pictures")   # hard disk menus' screenshots, as PNG
_WHD = {}                         # media id -> its WHDLoad folders no menu lists (counts fills it)

HIDDEN_KINDS = {"Module"}          # music modules are in the Tunes list, not here


_HALF = re.compile(r"\s2\.5\b")    # 'Rick Dangerous 2.5' is a game of its own, not version 2.5 of the first


def match_key(title):
    """Titles that differ only in punctuation, 'The', edition words or a version number match:
    'Lemmings 2: The Tribes', 'Lemmings 2 - The Tribes' and 'Lemmings 2 The Tribes v1.1'."""
    if _HALF.search(title):
        return pictures.normal(title)
    t = pictures.clean_title(title) or title
    return pictures.normal(pictures.loose(t)) or pictures.normal(title)


def place(path):
    """Where a loose file is, in a word: the name of its folder."""
    return os.path.basename(os.path.dirname(path.rstrip("/"))) or path


def disk_name(source):
    """A hard disk image by its file name without .hdf: 'AGS_Drive'."""
    return os.path.splitext(os.path.basename(source))[0]


def hdf_entries(cat, hdfs):
    """The games on each hard disk image (mid, source), as copies. Only what the catalogue already
    holds: an image whose menu was never read is read when it is chosen in the list."""
    out = []
    for mid, source in hdfs:
        games = cat.disk_games(mid) or []
        whd = _WHD.get(mid)
        games = games + (whd if whd is not None else ags.whd_folders(cat, mid, games))
        for g in games:
            if g["kind"] in HIDDEN_KINDS:
                continue
            out.append(dict(g, mid=mid, source=source, where=disk_name(source), item=None))
    return out


def loose_entry(item_id, title, path, key="", line="", pic=""):
    """A game that is an item of its own in the list (a disk, a set, a WHDLoad archive). key: the
    item's favourites key; line: what the list says under its name; pic: its picture file."""
    return {"title": title, "kind": "Game", "name": "", "quiet": False, "entry": "", "picture": "",
            "info": {}, "mid": item_id, "source": path, "where": place(path), "item": item_id,
            "item_key": key, "line": line, "pic": pic}


_DEMO = re.compile(r"(?<=\S)\s+(demos?|preview)\b.*$", re.I)


def is_demo(title):
    """'Superfrog Demo The One': a demo of a game, by its title ('Demo Disk One' isn't)."""
    return bool(_DEMO.search(title))


def group_key(title):
    """What one entry gathers: a game's versions together, and each demo of it on its own (the
    same demo in two places is still one)."""
    m = _DEMO.search(title)
    return match_key(title) + ("|" + pictures.normal(pictures.loose(m[0])) if m else "")


def merge(entries):
    """One entry per game: the first copy's details, with "copies" (every copy, items before hard
    disk games, so a double-click starts the quickest) and "where" (each place, once)."""
    groups = {}
    for e in entries:
        # by title alone: a loose disk counts as a game even when a menu calls it a demo
        # (Spaceballs' 9 Fingers: a set of 2 disks, and a Demo in AGS)
        groups.setdefault(group_key(e["title"]), []).append(e)
    out = []
    for copies in groups.values():
        copies.sort(key=lambda c: (c["item"] is None, c["where"].lower()))
        best = dict(copies[0])
        info = next((c["info"] for c in copies if c["info"]), {})
        best["info"] = info
        best["kind"] = next((c["kind"] for c in copies if c["item"] is None), best["kind"])
        # its title: a hard disk menu's, else a loose copy's, else the plainest folder name
        # ("Superfrog" rather than "Superfrog CD32")
        best["title"] = next((c["title"] for c in copies if c["item"] is None and c["kind"] != "WHDLoad"),
                             None) or next((c["title"] for c in copies if c["item"] is not None), None) or \
            min((c["title"] for c in copies), key=len)
        best["copies"] = copies
        best["places"] = list(dict.fromkeys(c["where"] for c in copies))
        # its picture: the menu's own screenshot, else a loose copy's picture
        best["shot"] = next((c for c in copies if c["item"] is None and c["picture"]), None)
        best["pic"] = next((c["pic"] for c in copies if c.get("pic")), "")
        best["line"] = next((c["line"] for c in copies if c.get("line")), "")
        out.append(best)
    out.sort(key=lambda g: (pictures.normal(g["title"]), g["title"].lower()))
    return out


def where_text(g, most=3):
    """'AGS_Drive' or 'AGS_Drive · Floppies' or 'AGS_Drive · AmigaVision · Floppies +2 more'."""
    places = g.get("places") or [g.get("where", "")]
    text = " · ".join(places[:most])
    return text + (f" +{len(places) - most} more" if len(places) > most else "")


def counts(cat, hdf_ids):
    """How many entries each hard disk image adds to the Games view (its menu's games, demos and
    disk magazines, and WHDLoad folders no menu lists): {media id: count}."""
    menu = {r[0]: r[1] for r in cat.db.execute(
        "SELECT media_id, COUNT(*) FROM disk_games WHERE kind NOT IN ('Module') GROUP BY media_id")}
    out = {}
    for mid in hdf_ids:
        _WHD[mid] = ags.whd_folders(cat, mid, cat.disk_games(mid) or [])
        n = menu.get(mid, 0) + len(_WHD[mid])
        if n:
            out[mid] = n
    return out


def facts(g):
    """What the list says under a game's name: year, maker, players, what it needs. A loose copy
    with no menu entry says what the main list says of it (type, year, publisher)."""
    i = g.get("info") or {}
    kind = {"Demo": "Demo", "DiskMag": "Disk magazine", "MusicDisk": "Music disk",
            "WHDLoad": "WHDLoad"}.get(g["kind"], "")
    bits = [i.get("released", "")[:4], i.get("developer") or i.get("publisher") or i.get("group", ""),
            i.get("players", "") and f"{i['players']} player" + ("" if i["players"] == "1" else "s"),
            i.get("hardware", ""), kind]
    bits = [b for b in bits if b]
    return " · ".join(bits) if bits and i else (g.get("line") or " · ".join(bits))


def shot_path(source, picture):
    """Where a hard disk menu's screenshot is kept once read (shots)."""
    key = hashlib.sha1(f"{os.path.basename(source)}|{picture}".encode()).hexdigest()[:20]
    return os.path.join(SHOT_DIR, key + ".png")


def shots(wanted, stop=None, done=None):
    """Read screenshots from hard disk menus: wanted is [(source, picture)]. Each image is opened
    once for all its pictures. done(source, picture, path or None) after each one."""
    by_source = {}
    for source, picture in wanted:
        by_source.setdefault(source, []).append(picture)
    os.makedirs(SHOT_DIR, exist_ok=True)
    for source, pics in by_source.items():
        try:
            with ags.open_image(source) as read:
                for picture in pics:
                    if stop and stop():
                        return
                    path = shot_path(source, picture)
                    try:
                        if not os.path.exists(path):
                            img = amigaimg.square_pixels(*amigaimg.decode_iff(read(picture)))
                            with open(path + ".part", "wb") as f:
                                f.write(amigaimg.write_png(img))
                            os.replace(path + ".part", path)
                    except Exception:
                        path = None
                    if done:
                        done(source, picture, path)
        except Exception:
            for picture in pics:
                if done:
                    done(source, picture, None)
