"""Problems in plain English: what is wrong with a disk, how much of it is affected, and whether
anything in the collection can fix it. The scanner's own messages stay as the technical detail
(shown on hover)."""
import os

from . import versions as vers

UNREADABLE = "file unreadable: "

# The start of a technical message, and what it means
PLAIN = [
    ("truncated image", "The disk image is cut short: part of the disk is missing"),
    ("not a usable ADF", "Not a usable disk image"),
    ("unexpected ADF size", "The disk image is the wrong size"),
    ("filesystem unreadable", "The disk's directory is damaged, so its files can't be listed"),
    ("filesystem:", "Part of the disk's directory is damaged"),
    ("LHA archive unreadable", "An LHA archive on it can't be opened"),
    ("ZIP archive unreadable", "The ZIP archive can't be opened"),
    ("LZX archive unreadable", "An LZX archive on it can't be opened"),
    ("DMS", "The DMS image can't be unpacked properly"),
    ("ADZ", "The ADZ image can't be unpacked"),
    ("RDB", "The hard disk's partition table can't be read"),
    ("partition", "A hard disk partition can't be read"),
    ("could not read", "The file can't be read"),
]


def damaged_paths(messages):
    """The files named in 'file unreadable' messages, in order, once each. The path ends where
    the reason in brackets starts, so look for the last ' (' that opens a bracket closed at the end."""
    out = []
    for msg in messages:
        if UNREADABLE not in msg:
            continue
        text = msg[msg.index(UNREADABLE):]          # after "inner.adf: " when inside an archive
        rest = text[len(UNREADABLE):]
        depth, cut = 0, len(rest)
        for i in range(len(rest) - 1, -1, -1):       # walk back to the bracket matching the last ')'
            if rest[i] == ")":
                depth += 1
            elif rest[i] == "(":
                depth -= 1
                if depth == 0:
                    cut = i
                    break
        path = rest[:cut - 1] if cut and rest[cut - 1] == " " else rest[:cut]   # names can end in a space
        if path and path not in out:
            out.append(path)
    return out


def summary(messages, total_files):
    """One plain sentence for the heading: '1 of 220 files damaged — the other 219 read fine'."""
    bad = len(damaged_paths(messages))
    if bad and total_files:
        good = max(total_files - bad, 0)
        head = f"{bad:,} of {total_files:,} file{'s' if total_files != 1 else ''} damaged"
        return head + (f" — the other {good:,} read fine" if good > 1 else
                       " — the other one reads fine" if good == 1 else "")
    if bad:
        return f"{bad:,} file{'s' if bad != 1 else ''} damaged"
    for start, plain in PLAIN:
        if any(msg.startswith(start) or f": {start}" in msg for msg in messages):
            return plain
    return "Something on this disk can't be read"


def why_not_fixable(item, all_items):
    """Why the collection holds no good copy: one short line per other version."""
    out = []
    for o in all_items:
        if o is item or not item.version_key or o.version_key != item.version_key or o.spare_of:
            continue
        t = vers.tags(vers.name_of(o))
        if o.status == "empty":
            why = "it is an empty file"
        elif any(x.startswith("b") for x in t):
            why = "TOSEC marks it as a bad dump [b]" + (", and TurboCAT can't read its files either"
                                                        if o.files in ("—", "0") else "")
        elif o.status == "error":
            why = "it is damaged too"
        else:
            continue
        out.append(f"#{o.number:04d} is another version of this disk, but {why}.")
    return out


FOUND_LIMIT = 50             # other disks looked at for each damaged file (three are shown)


def found_elsewhere(cat, paths, own_ids):
    """Damaged files found intact (same name and size, read without error) on other disks:
    {path: [disk numbers]}."""
    found = {}
    if not paths or not own_ids:
        return found
    marks = ",".join("?" * len(own_ids))
    # The damaged files' sizes in one pass over the disk's files (a hard disk image has hundreds of
    # thousands, and asking once per file made choosing it take seconds).
    sizes, want = {}, list(dict.fromkeys(paths))
    for i in range(0, len(want), 500):
        part = want[i:i + 500]
        for r in cat.db.execute(
                f"SELECT path, size FROM files WHERE media_id IN ({marks}) "
                f"AND path IN ({','.join('?' * len(part))})", (*own_ids, *part)):
            sizes.setdefault(r["path"], r["size"])
    own = set(own_ids)
    tops = {}                    # media id -> number of the disk it is on, looked up once each

    def top_number(mid):
        chain = []
        while mid not in tops:
            up = cat.db.execute("SELECT parent_id, number FROM media WHERE id=?", (mid,)).fetchone()
            if up is None:
                tops[mid] = None
                break
            chain.append(mid)
            if not up["parent_id"]:
                tops[mid] = up["number"] or None
                break
            mid = up["parent_id"]
        for c in chain:
            tops[c] = tops[mid]
        return tops[mid]

    for p in paths:
        size = sizes.get(p)
        if not size:
            continue
        name = os.path.basename(p)
        nums = set()
        # A common tool can be on thousands of disks, and only a few are shown, so a bounded number
        # is looked at. Following every copy up its chain of containers, one query at a time, made
        # choosing a damaged pack stop the window for minutes on a large catalogue.
        for r in cat.db.execute(
                "SELECT DISTINCT media_id FROM files "
                "WHERE name=? COLLATE NOCASE AND size=? AND sha1 IS NOT NULL AND NOT is_dir LIMIT ?",
                (name, size, len(own) + FOUND_LIMIT)):
            if r["media_id"] in own:
                continue
            n = top_number(r["media_id"])
            if n:
                nums.add(n)
                if len(nums) >= FOUND_LIMIT:
                    break
        if nums:
            found[p] = sorted(nums)
    return found
