"""Box covers, title screens and in-game shots for Games › By game, from the libretro-thumbnails
collection on GitHub (the one Find pictures online uses), found by the game's title. Only what is
looked at is fetched; each picture is kept in the cache folder. Used only once the user has said
yes to looking for pictures online."""
import concurrent.futures
import hashlib
import os
import re
import urllib.parse
import urllib.request

from . import paths, pictures

ART_DIR = os.path.join(paths.cache_dir(), "game art")
BOX, TITLE, SNAP = "Named_Boxarts", "Named_Titles", "Named_Snaps"
KINDS = {BOX: "Box", TITLE: "Title screen", SNAP: "In the game"}
PNG = b"\x89PNG\r\n\x1a\n"


_NUMBERS = {"2": "II", "3": "III", "4": "IV"}
_NUMBERS.update({v: k for k, v in list(_NUMBERS.items())})


def _other_number(title):
    """'James Pond 2 - Codename RoboCod' as 'James Pond II - ...', and the other way round."""
    return re.sub(r"(?<=\s)(II|III|IV|2|3|4)(?=$|[\s:,-])", lambda m: _NUMBERS[m[1]], title, count=1)


def find(index, title):
    """{kind: path in the collection} for a game's title; {} if the collection doesn't have it."""
    names = [n for n in (title, pictures.clean_title(title)) if n]
    names = list(dict.fromkeys(names + [_other_number(n) for n in names]))
    for key in [pictures.normal(n) for n in names] + ["~" + pictures.loose(n) for n in names]:
        if key not in ("", "~") and key in index:
            return index[key]
    return {}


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
