"""Box covers, title screens and in-game shots for Games › By game, from the libretro-thumbnails
collection on GitHub (the one Find pictures online uses), found by the game's title. Only what is
looked at is fetched; each picture is kept in the cache folder. Used only once the user has said
yes to looking for pictures online."""
import concurrent.futures
import functools
import hashlib
import os
import re
import unicodedata
import urllib.parse
import urllib.request

from . import paths, pictures

ART_DIR = os.path.join(paths.cache_dir(), "game art")
BOX, TITLE, SNAP = "Named_Boxarts", "Named_Titles", "Named_Snaps"
KINDS = {BOX: "Box", TITLE: "Title screen", SNAP: "In the game"}
PNG = b"\x89PNG\r\n\x1a\n"


# What hard disk menus (AGS above all) put after a title: chipset, language, format. "AADe" and
# "FilesUS" run two together.
_LANG = r"(us|uk|eng?|de|ger|fr|it|es|sp|pl|fi|se|dk|nl|no|cz|gr|tr|hu)"
_FORMAT = (r"(aa|aga|ocs|ecs|ntsc|pal|ngc|cd|cd32|cdtv|image|files?|fst|fast|slow|lw|ddisk|[1-9]dsk|"
           r"[1-9]disk|512k|1mb|[12]mb|low ?mem|chip|mt32|censored|prerel|beta|hack|le|rtg|hd|floppy)")
_TAGS = re.compile(rf"\s+({_FORMAT}{_LANG}?|{_LANG}{_FORMAT}?)\s*$", re.I)
_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7"}
# Words that make a longer title another game (or an add-on), not the same one written in full
_ANOTHER = {"return", "returns", "retour", "again", "junior", "jr", "data", "expansion", "addon",
            "construction", "editor", "sequel", "scenario", "levels", "extra", "special", "plus"}
_SMALL = {"the", "a", "an", "and", "of", "in", "to"}


def _untagged(title):
    """'Lords Of The Realm AADe' -> 'Lords Of The Realm'. Never the whole title."""
    title = re.sub(r"(?<=\S)\s+(demos?|preview)\b.*$", "", title, flags=re.I)      # its game's box will do
    for _ in range(3):
        short = _TAGS.sub("", title)
        if short == title or len(short) < 3:
            break
        title = short
    return title


@functools.lru_cache(maxsize=None)
def _words(title):
    """A title's words for comparing: no accents, 2 for II, no small words, 'X, The' the same as
    'The X'. A word cut short with a full stop keeps it ('Isl.')."""
    t = unicodedata.normalize("NFKD", title.replace("\u00df", "ss"))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"['\u2019]", "", t.replace("&", " "))
    words = [_ROMAN.get(w, w) for w in re.findall(r"[a-z0-9]+\.?(?=[^a-z0-9.]|$)|[a-z0-9]+", t)]
    return tuple(w for w in words if w.rstrip(".") not in _SMALL)


def _same(word, other):
    return other.startswith(word[:-1]) if word.endswith(".") and len(word) > 2 else word == other.rstrip(".")


def _numbers(words):
    return [w for w in words if w.isdigit()]


def _short_for(words, full):
    """Is this a shorter way to write the full title? 'james pond 2 robocod' for 'james pond 2
    codename robocod': the same first word, every word there and in order, and the same numbers,
    so that no sequel is taken for another. One word alone has to be all that comes before a
    subtitle, which the caller checks."""
    if len(words) < 2 or not _same(words[0], full[0]) or _numbers(words) != _numbers(full):
        return False
    rest = iter(full)
    return all(any(_same(w, f) for f in rest) for w in words)


@functools.lru_cache(maxsize=2)
def _by_first(paths):
    """The collection's titles by their first two letters: [(words, words before the subtitle, path)]."""
    out = {}
    for path in paths:
        title = pictures.clean_title(path.split("/", 1)[1])
        words = _words(title)
        if words:
            head = _words(re.split(r"\s+-\s+|:\s", title, maxsplit=1)[0])
            out.setdefault(words[0][:2], []).append((words, head, path))
    return out


def _titles(index):
    if index.get("") is None:                # kept with the index it was made from
        index[""] = _by_first(tuple(sorted({p for k, slot in index.items() if k for p in slot.values()})))
    return index[""]


def find(index, title):
    """{kind: path in the collection} for a game's title; {} if the collection doesn't have it. The
    title as it is comes first, then without a menu's tags, then as a shortened form of exactly one
    title in the collection: if two would do, neither is used, as a wrong box is worse than none."""
    out = {}
    clean = pictures.clean_title(title)
    names = list(dict.fromkeys(n for n in (title, clean, _untagged(clean)) if n))
    for key in [pictures.normal(n) for n in names] + ["~" + pictures.loose(n) for n in names]:
        if key not in ("", "~"):
            for kind, path in index.get(key, {}).items():
                out.setdefault(kind, path)
    if BOX in out:
        return out
    titles = _titles(index)
    for name in reversed(names):
        words = _words(name)
        if not words:
            continue
        near = titles.get(words[0][:2], [])
        for test in (lambda full, head: full == words,
                     lambda full, head: head == words and len("".join(words)) > 3,
                     lambda full, head: _short_for(words, full)):
            hits = {}
            for full, head, path in near:
                if test(full, head) and not _ANOTHER & (set(full) - set(words)):
                    hits.setdefault(full, []).append(path)
            if len(words) == 1 and hits and any(full[0] == words[0] and full not in hits and
                                                not full[1:2][0].isdigit() for full, _, _ in near
                                                if len(full) > 1):
                return out                  # one word that begins another game's title too
            if len(hits) == 1:
                for path in sorted(next(iter(hits.values())), key=lambda p: ("(" in p, p)):
                    out.setdefault(path.split("/", 1)[0], path)
                return out
            if hits:
                return out                  # more than one it could be
    return out


def local_path(remote):
    return os.path.join(ART_DIR, hashlib.sha1(remote.encode()).hexdigest()[:20] + ".png")


def fetch(remote):
    """The picture's file on this computer, downloaded if it isn't here yet. None if what comes
    back isn't a picture; raises OSError when the network fails."""
    path = local_path(remote)
    if os.path.exists(path):
        return path
    req = urllib.request.Request(pictures.LR_RAW + urllib.parse.quote(remote),
                                 headers={"User-Agent": pictures.USER_AGENT})
    with urllib.request.urlopen(req, timeout=10) as r:
        data = r.read()
    if data[:8] != PNG:
        return None
    os.makedirs(ART_DIR, exist_ok=True)
    part = f"{path}.{os.getpid()}.part"
    with open(part, "wb") as f:
        f.write(data)
    os.replace(part, path)
    return path


def get(wanted, done, stop=lambda: False):
    """Fetch pictures: wanted is [(title, kind)], done(title, kind, path) is called for each as it
    comes (path "" when the collection has none). Returns False if nothing could be fetched for want
    of a network; what wasn't reported can be asked for again later."""
    try:
        index = pictures.online_index(stop)
    except (OSError, ValueError, pictures.Stopped):
        return False
    todo = []
    for title, kind in wanted:
        remote = find(index, title).get(kind)
        if remote:
            todo.append((title, kind, remote))
        else:
            done(title, kind, "")
    fetched = failed = 0

    def one(job):
        return None if stop() else (fetch(job[2]) or "")

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {pool.submit(one, job): job for job in todo}
        for f in concurrent.futures.as_completed(jobs):
            title, kind, _ = jobs[f]
            try:
                path = f.result()
            except OSError:
                failed += 1
                continue
            if path is not None:
                fetched += 1
                done(title, kind, path)
    return fetched > 0 or not failed
