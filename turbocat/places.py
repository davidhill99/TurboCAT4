"""Where you keep the real disk (Disk › Where I keep it…): "Box 3, no. 12", "Attic, blue case".
For anyone whose images are copies of floppies on a shelf. Kept by the disk's contents, like the
names in ownnames.py, so it stays with the disk when its file is moved or rescanned."""
import re

from .catalogue import search_words

META = "own_places"           # catalogue meta: {item key: "Box 3, no. 12"}


def load(cat):
    return dict(cat.get_meta(META, {}) or {})


def tidy(text):
    """One line, single spaces."""
    return " ".join((text or "").split())


def set_place(cat, keys, place):
    """Keep (or, with an empty place, forget) where the disks with these item keys are."""
    places, place = load(cat), tidy(place)
    for key in keys:
        if place:
            places[key] = place
        else:
            places.pop(key, None)
    cat.set_meta(META, places)


def _number_or_word(s):
    return re.findall(r"\d+|[^\W\d_]+", s.lower())


def found(text, place, *also):
    """True if a search is for this place: "box 3" finds "Box 3, no. 12" but not "Box 13". Words
    may also be in the other fields (the disk's names), so "lemmings box 3" works, but at least
    one has to be in the place."""
    if not place:
        return False
    here = _number_or_word(place)
    hay = " ".join(a or "" for a in also).lower()
    hits = 0
    for word in search_words(text):
        parts = _number_or_word(word)
        if parts and all(any(h == p if p.isdigit() else h.startswith(p) for h in here) for p in parts):
            hits += 1
        elif word not in hay:
            return False
    return hits > 0
