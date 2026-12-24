"""Names you give your own disks (Disk › Name this disk…): the ones no list knows, such as
floppies of your own work. A name is kept by the disk's contents, so it stays with the disk when
the file is moved or the collection is rescanned, and it can also become the file's name."""
import os
import re

from . import identify

META = "own_names"            # catalogue meta: {item key: "Title (Year)(By)"}


def load(cat):
    return dict(cat.get_meta(META, {}) or {})


def set_name(cat, key, name):
    """Keep (or, with an empty name, forget) the name for the disk with this item key."""
    names = load(cat)
    if name:
        names[key] = name
    else:
        names.pop(key, None)
    cat.set_meta(META, names)


def full_name(title, year="", by="", disk=""):
    """The name in the TOSEC style the rest of TurboCAT reads: 'My Demos (1992)(David Hill)',
    with (Disk 1 of 3) after it for one disk of several. A name with only who made it gets
    TOSEC's 'year not known', 19xx."""
    title = re.sub(r"[()\[\]]", "", title).strip()
    if not title:
        return ""
    year, by, disk = year.strip(), re.sub(r"[()\[\]]", "", by).strip(), disk.strip()
    name = title
    if year or by:
        name += f" ({year or '19xx'})"
    if by:
        name += f"({by})"
    if disk:
        name += ("" if name.endswith(")") else " ") + f"({disk})"
    return name


def split(name):
    """full_name the other way: (title, year, by, disk) for filling in the boxes again."""
    m = re.match(r"^(.*?)\s*(?:\(([^()]*)\))?(?:\(([^()]*)\))?(?:\((Dis[ck] [^()]*)\))?\s*$", name or "")
    if not m:
        return name or "", "", "", ""
    title, year, by, disk = (g or "" for g in m.groups())
    if by.lower().startswith("disk ") and not disk:
        by, disk = "", by
    return title, "" if year.lower() == "19xx" else year, by, disk


def new_path(path, name):
    """Where the file goes when it takes the name: the same folder and extension."""
    folder, current = os.path.split(path)
    ext = os.path.splitext(current)[1]
    base = identify._safe(name)
    return os.path.join(folder, base if ext and base.lower().endswith(ext.lower()) else base + ext)
