"""Favourites: disks, games, utilities and tunes the user has starred.

Stored in the catalogue by content (an item's fingerprint, a tune's place in it), so a favourite
stays a favourite when files are renamed, moved or rescanned. TurboView gets them too.
"""

import os

SCHEMA = """CREATE TABLE IF NOT EXISTS favourites (
    kind  TEXT NOT NULL,      -- 'item', 'tune' or 'game'
    key   TEXT NOT NULL,
    added REAL,
    PRIMARY KEY (kind, key)
)"""


def _ensure(cat):
    cat.db.execute(SCHEMA)


def item_key(key):
    return ("item", key)


def tune_key(row):
    """A tune: its item's key, its file and (for tunes inside a program) where it starts."""
    return ("tune", f"{row['key']}|{row['file']}|{row['offset'] or 0}")


def game_key(source, game):
    """One game or demo on a hard disk's menu (ags.py). Known by the image's file name, not its
    contents: an emulator writes to a hard disk, so those change each time it is used."""
    return ("game", f"{os.path.basename(source)}/{game['kind']}/{game['name']}")


def load(cat):
    """Every favourite, as a set of (kind, key)."""
    _ensure(cat)
    return {(r["kind"], r["key"]) for r in cat.db.execute("SELECT kind, key FROM favourites")}


def set_favourite(cat, keys, on):
    """Star (on=True) or unstar these (kind, key) pairs."""
    import time
    _ensure(cat)
    if on:
        cat.db.executemany("INSERT OR IGNORE INTO favourites (kind, key, added) VALUES (?, ?, ?)",
                           [(k, v, time.time()) for k, v in keys])
    else:
        cat.db.executemany("DELETE FROM favourites WHERE kind=? AND key=?", list(keys))
    cat.db.commit()
