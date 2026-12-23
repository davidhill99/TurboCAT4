"""Every game in the collection, wherever it is: loose disks, disk sets and WHDLoad archives, and
each game inside a hard disk image (AGS2 and AmigaVision menus, and WHDLoad folders no menu lists).
The same game in several places is one entry, which lists its copies (the Games view of the list).
"""
import os

from . import ags, pictures

HIDDEN_KINDS = {"Module"}          # music modules are in the Tunes list, not here


def match_key(title):
    """Titles that differ only in punctuation, 'The', edition words or a version number match:
    'Lemmings 2: The Tribes', 'Lemmings 2 - The Tribes' and 'Lemmings 2 The Tribes v1.1'."""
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
        games = games + ags.whd_folders(cat, mid, games)
        for g in games:
            if g["kind"] in HIDDEN_KINDS:
                continue
            out.append(dict(g, mid=mid, source=source, where=disk_name(source), item=None))
    return out


def loose_entry(item_id, title, path, key=""):
    """A game that is an item of its own in the list (a disk, a set, a WHDLoad archive). key: the
    item's favourites key."""
    return {"title": title, "kind": "Game", "name": "", "quiet": False, "entry": "", "picture": "",
            "info": {}, "mid": item_id, "source": path, "where": place(path), "item": item_id,
            "item_key": key}


def merge(entries):
    """One entry per game: the first copy's details, with "copies" (every copy, items before hard
    disk games, so a double-click starts the quickest) and "where" (each place, once)."""
    groups = {}
    for e in entries:
        groups.setdefault((match_key(e["title"]), e["kind"] == "Demo"), []).append(e)
    out = []
    for copies in groups.values():
        copies.sort(key=lambda c: (c["item"] is None, c["where"].lower()))
        best = dict(copies[0])
        info = next((c["info"] for c in copies if c["info"]), {})
        best["info"] = info
        best["title"] = next((c["title"] for c in copies if c["item"] is None), best["title"])
        best["copies"] = copies
        best["places"] = list(dict.fromkeys(c["where"] for c in copies))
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
        n = menu.get(mid, 0) + len(ags.whd_folders(cat, mid, cat.disk_games(mid) or []))
        if n:
            out[mid] = n
    return out
