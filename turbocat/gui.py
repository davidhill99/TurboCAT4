"""TurboCAT 4 desktop window.

Follows the "TurboCAT 4 Window" design: wordmark header, a search box, the
numbered disk list with type icons and status pills, a details panel for the
selected item, and a status line.
Run with:  python -m turbocat window   (add --db FILE for another catalogue)
"""

import dataclasses
import json
import os
import sqlite3
import re
import shutil
import sys
import threading
import time
from dataclasses import dataclass, field

from PySide6.QtCore import (QAbstractTableModel, QIODevice, QItemSelectionModel, QModelIndex,
                            QEvent, QObject, QPoint, QRect, QRectF, QSize, QSortFilterProxyModel, Qt, QThread, QTimer,
                            QStorageInfo, QUrl, Signal)
from PySide6.QtGui import (QTextOption, QColor, QCursor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QIcon,
                           QAction, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractItemView, QTreeView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog,
                               QFrame, QGridLayout, QLayout, QProgressDialog, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QRadioButton,
                               QButtonGroup, QHBoxLayout, QProgressBar,
                               QHeaderView, QLabel, QLineEdit, QMainWindow, QPlainTextEdit, QPushButton,
                               QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QStyle, QStyledItemDelegate,
                               QTableView, QToolButton, QToolTip, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QWidgetItem)

from . import APP_NAME, CONTACT, DONATE, LICENCE, VERSION
from . import ags, amigaimg, aminet, background, diskmap, drivesound, explain, feedback, paths, privacy, madepics, readers, repair, replace, stats
from .bootblock import best_title
from .catalogue import Catalogue, matches, search_words
from . import apps, gameart, library, lists, ownnames, places, reveal, coverdisks, datlists, folders, gameinfo, magcovers, dups as dupes, favourites as favs, identify, setup as setupcheck, sets as disksets, utilities, versions as vers, emulator, games, gotek, music, pictures, turboview
from .scanner import BIG_ARCHIVE, recheck, rescan_all, scan
from .jobs import InfoWorker, OnlineAgainWorker, PictureWorker, TurboViewWorker

ICON_DIR = os.path.join(os.path.dirname(__file__), "icons")

# Colour tokens from the TurboCAT design system (light, dark).
TOKENS = {
    "surface": ("#ffffff", "#16191f"),
    "chrome": ("#f3f4f7", "#1f232b"),
    "line": ("#d5dae1", "#343a45"),
    "row-line": ("#e8ebf0", "#2a2f38"),
    "control-edge": ("#7e8796", "#6b7482"),
    "ink": ("#16191f", "#e8ebf0"),
    "ink-soft": ("#3d4552", "#c2c8d2"),
    "ink-muted": ("#5a6270", "#a3abb8"),
    "accent": ("#1d4f91", "#8db0e6"),
    "on-accent": ("#ffffff", "#0b1220"),
    "accent-tint": ("#e3ecf8", "#1e2c42"),
    "accent-ink": ("#123766", "#c9daf4"),
    "ok": ("#1e6b3a", "#8ad6a4"),
    "ok-tint": ("#e2f3e7", "#17301f"),
    "warn": ("#7a4a00", "#f2c46b"),
    "warn-tint": ("#fff1d6", "#3a2c12"),
    "problem": ("#9a2318", "#f49b92"),
    "problem-tint": ("#fde4e1", "#3d1b18"),
    "neutral-tint": ("#eef1f5", "#262b34"),
}
C = {}  # filled by _pick_theme()

UI_FONTS = ["IBM Plex Sans", "Noto Sans", "Segoe UI", "sans-serif"]
DATA_FONTS = ["IBM Plex Mono", "DejaVu Sans Mono", "monospace"]

IMAGE_KINDS = ("adf", "dms", "adz", "hdf", "lha", "lzx", "zip")
ARCHIVE_KINDS = ("lha", "lzx", "zip")
DISK_KINDS = ("adf", "dms", "adz", "hdf")
KIND_ICON = {"adf": "disk", "dms": "disk", "adz": "disk", "hdf": "harddrive",
             "lha": "archive", "lzx": "archive", "zip": "archive", "folder": "folder",
             "module": "music", "kickstart": "chip"}
SET_TONE = {"ok": ("ok", "ok-tint", "ok"), "warn": ("warn", "warn-tint", "warning"),
            "problem": ("problem", "problem-tint", "problem")}
STATUS = {"ok": ("OK", "ok", "ok-tint", None),
          "warning": ("Warning", "warn", "warn-tint", "warning"),
          "error": ("Problem", "problem", "problem-tint", "problem"),
          "empty": ("Empty", "ink-soft", "neutral-tint", None)}

# Filter chips above the list: key, label, icon, test for an item.
FILTERS = [
    ("all", "All items", None, lambda it: True),
    ("favs", "Favourites", "star", lambda it: it.favourite),
    ("games", "Games", "game", lambda it: bool(it.game)),
    ("music", "Music", "music", lambda it: it.music > 0),
    ("utils", "Utilities", "tool", lambda it: bool(it.utility)),
    ("covers", "Coverdisks", "magazine", lambda it: it.cover is not None),
    ("roms", "Kickstart ROMs", "chip", lambda it: it.type == "Kickstart"),
    ("problems", "Problems", "problem", lambda it: it.status == "error" and not it.good_copy),
    ("warnings", "Warnings", "warning", lambda it: it.status == "warning"),
    ("fixable", "Can be fixed", "tool", lambda it: can_fix(it)),
    ("repaired", "Repaired copies", "tool", lambda it: it.repaired),
    ("dups", "Duplicates", "duplicate", lambda it: it.copies > 1),
    ("sets", "Sets to complete", "disk", lambda it: it.set_problem),
    ("whd", "WHDLoad games", "game", lambda it: it.type == "WHDLoad"),
    ("nondos", "Non-DOS disks", "disk", lambda it: it.non_dos),
    ("hd", "Hard drives", "harddrive", lambda it: it.hard_drive),
    ("empty", "Empty", None, lambda it: it.status == "empty" and not it.good_copy),
]
FILTER_TEST = {k: t for k, _, _, t in FILTERS}
# The chips in two rows: what an item is, and what needs attention. Rarely used ones sit in More.
CHIP_ROWS = [("SHOW", ["all", "favs", "games", "music", "utils", "covers", "whd", "roms"], ["nondos", "hd"]),
             ("NEEDS ATTENTION", ["problems", "fixable", "warnings", "sets", "dups", "empty", "repaired"], [])]


def _pick_theme():
    dark = False
    try:
        dark = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except AttributeError:
        pass
    for k, (light, dk) in TOKENS.items():
        C[k] = QColor(dk if dark else light)


def ui_font(px, weight=QFont.Weight.Normal, italic=False):
    f = QFont()
    f.setFamilies(UI_FONTS)
    f.setPixelSize(px)
    f.setWeight(weight)
    f.setItalic(italic)
    return f


def data_font(px):
    f = QFont()
    f.setFamilies(DATA_FONTS)
    f.setPixelSize(px)
    f.setStyleHint(QFont.StyleHint.Monospace)
    return f


_pix_cache = {}


def icon(name, size):
    """Render one of the design's pixel-art SVG icons, kept crisp."""
    key = (name, size)
    if key not in _pix_cache:
        dpr = QGuiApplication.primaryScreen().devicePixelRatio() if QGuiApplication.primaryScreen() else 1
        pm = QPixmap(int(size * dpr), int(size * dpr))
        pm.fill(Qt.GlobalColor.transparent)
        r = QSvgRenderer(os.path.join(ICON_DIR, name + ".svg"))
        p = QPainter(pm)
        if name.startswith(("logo", "app-icon")):            # smooth shapes, not pixel art
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r.render(p)
        p.end()
        pm.setDevicePixelRatio(dpr)
        _pix_cache[key] = pm
    return _pix_cache[key]


def logo(size):
    """The TurboCAT cat: lighter on a dark theme so it stands off the background."""
    return icon("logo-dark" if C["surface"].lightness() < 128 else "logo", size)


_thumb_cache = {}


def thumb(path, w, h, upscale=True):
    """A picture from the cache folder, fitted into w x h (pixel art kept crisp when enlarged)."""
    key = (path, w, h, upscale)
    if key not in _thumb_cache:
        pm = QPixmap(path)
        if pm.isNull():
            _thumb_cache[key] = None
        else:
            if not upscale and pm.width() <= w and pm.height() <= h:
                out = pm
            else:
                big = pm.width() < w and pm.height() < h
                out = pm.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.FastTransformation if big
                                else Qt.TransformationMode.SmoothTransformation)
            _thumb_cache[key] = out
            if len(_thumb_cache) > 3000:
                _thumb_cache.clear()
    return _thumb_cache[key]


# ---------------------------------------------------------------- data

@dataclass
class Item:
    id: int
    number: int
    file: str
    path: str
    type: str
    icon: str
    title: str
    from_text: bool
    files: str
    status: str
    sha1: str = ""
    dup: bool = False           # the same disk is catalogued more than once
    found: str = ""
    dup_key: str = ""           # content fingerprint: the disk itself, whatever it is wrapped in
    copies: int = 1             # how many copies of this disk there are
    spare_of: int = 0           # a spare copy: the id of the copy TurboCAT keeps (and shows)
    spares: tuple = ()          # the copy kept: ids of its hidden spares
    version_key: str = ""       # the title without TOSEC tags: versions of a disk share it
    versions: int = 1           # how many versions of this disk there are
    version_of: int = 0         # another version: the id of the version shown instead
    other_versions: tuple = ()  # the version shown: ids of the others
    shares: frozenset = frozenset()   # fingerprints of archives/disks it shares with other items
    members: tuple = ()         # a disk set's row: ids of its disks, in disk order
    set_badge: str = ""         # a disk set's row: "Complete · 3 of 3", "Disk 2 missing"...
    set_tone: str = ""          # ok, warn or problem
    set_problem: bool = False   # a set with missing or damaged disks
    dset: object = None         # the sets.DiskSet behind a set's row
    non_dos: bool = False
    hard_drive: bool = False
    thumb_icon: str = ""        # the disk's own Workbench icon (PNG path)
    pic: str = ""               # best picture: on the disk, or found online
    pic_from: str = ""
    pic_origin: str = ""
    game: str = ""              # why it counts as a game ("" if it doesn't)
    utility: str = ""           # why it counts as a utility or application ("" if it doesn't)
    category: tuple = ()        # a utility's kind: (key, label, icon), for its generic picture
    verified: tuple = ()        # ("match" or "differs", collection list title) if a list knows it
    favourite: bool = False     # starred by the user
    tosec_name: str = ""        # the disk's proper name, found by its checksum ("" if unknown)
    identified_by: str = ""     # the list that knew it
    name_guess: str = ""        # a guess from the folder, for a file called "Disk1.adf"
    key: str = ""               # pictures / music key
    music: int = 0              # music modules found inside
    cover: object = None        # a coverdisks.Coverdisk: the magazine, issue and disk it came with
    fixable: tuple = ()         # readers.local_fixes: helper programs that would let it be read
    good_copy: int = 0          # damaged, but this version (id) of the same disk reads fully
    damage: str = ""            # a Problem in plain words: "1 of 220 files damaged — ..."
    repaired: bool = False      # a repaired copy TurboCAT made (not an original dump)
    rebuild: tuple = ()         # (damaged files that can be put back, damaged files): repair.plan
    repaired_copy: int = 0      # the id of a repaired copy TurboCAT made of this damaged disk
    about: str = ""             # its Wikidata entry, when the game or utility was found (gameinfo)
    games_inside: int = 0       # a hard disk image: how many games its menu (or WHDLoad folders) offers
    place: str = ""             # where you keep the real disk ("Box 3, no. 12")
    search_blob: str = field(default="", repr=False)


# How far through load_items each step is, from timing a 78,000-item catalogue (38 s): for the
# progress bar while a big catalogue opens.
LOAD_STEPS = {"start": 0.0, "games": 0.03, "lists": 0.19, "identify": 0.25, "repairs": 0.33,
              "items": 0.55, "versions": 0.92, "done": 1.0}
LOAD_SAYS = {"start": "Reading the list of items", "games": "Sorting out which are games",
             "lists": "Matching disks to the collections they belong to",
             "identify": "Identifying disks by their checksums",
             "repairs": "Working out which damaged disks can be repaired",
             "items": "Putting the list together", "versions": "Grouping copies, sets and versions",
             "done": "Done"}


def _seconds(t):
    """'25 seconds', '1 minute 10 seconds' (rounded to 5 seconds, for a time left)."""
    t = max(5, int(round(t / 5.0)) * 5)
    if t < 60:
        return f"{t} seconds"
    m, sec = divmod(t, 60)
    return f"{m} minute{'s' if m > 1 else ''}" + (f" {sec} seconds" if sec else "")


def load_items(cat, progress=None):
    """Every top-level item, ready for the list. progress(fraction, step), if given, is told how
    far it has got (a big catalogue takes a while: 38 seconds for 78,000 items)."""
    def step(name, within=0.0):
        if progress:
            names = list(LOAD_STEPS)
            nxt = names[min(names.index(name) + 1, len(names) - 1)]
            a, b = LOAD_STEPS[name], LOAD_STEPS[nxt]
            progress(a + (b - a) * within, LOAD_SAYS[name])
    step("start")
    rows = cat.db.execute("SELECT * FROM media WHERE parent_id IS NULL ORDER BY number").fetchall()
    shared_sha = {r["sha1"] for r in cat.duplicate_images()}
    emulator.EXTRA_ROM_DIRS[:] = emulator.catalogued_rom_dirs(cat)   # ROMs found by scanning
    thumbs = pictures.thumbs_by_key(cat)
    about = gameinfo.about_by_key(cat)
    step("games")
    game_why = games.classify(cat)
    step("lists")
    lists = datlists.lists_in({os.path.dirname(m["source"]) for m in rows})
    tunes = {k: len(v) for k, v in pictures.music_by_key(cat).items()}
    top = cat.top_ids()
    inside = {}      # top-level id -> every archive / image found inside it
    for r in cat.db.execute("SELECT * FROM media WHERE parent_id IS NOT NULL ORDER BY id"):
        inside.setdefault(top.get(r["id"]), []).append(r)
    step("identify")
    known = identify.identify({m["id"]: [m] + inside.get(m["id"], []) for m in rows}, lists)
    own = ownnames.load(cat)                 # names given to your own disks (Disk › Name this disk…)
    kept = places.load(cat)                  # where the real disks are (Disk › Where I keep it…)
    for m in rows:
        name = own.get(pictures.item_key(m))
        if name:
            known[m["id"]] = (name, "named by you", "Own")
    not_games = ("Applications", "Compilations - Applications", "Coverdisks", "Demos", "Diskmags",
                 "Docs", "Drivers", "Educational", "Firmware", "Kickstart", "Operating Systems",
                 "Packmags", "Book")
    for mid, (name, _src, which) in known.items():   # an identified disk by a games publisher
        if mid not in game_why and not str(which).startswith(not_games):
            pub = games._publisher(name)
            if pub:
                game_why[mid] = f"identified as a {pub} disk by its checksum ({pub} published games)"
    util_why = utilities.classify(cat, rows, game_why, lists, cat.scan_roots())
    for mid, (_name, _src, which) in known.items():  # TOSEC files it with the applications
        if mid not in util_why and mid not in game_why and str(which).startswith(
                ("Applications", "Compilations - Applications")):
            util_why[mid] = f"in TOSEC's {which} list"
    starred = favs.load(cat)
    mag_covers = magcovers.covers(cat)
    made = repair.repaired_sha1s()
    step("repairs")
    plans = repair.plan_all(cat)
    rank = {"error": 3, "warning": 2}
    items = []
    step("items")
    for n_done, m in enumerate(rows):
        if n_done % 2000 == 1999:
            step("items", n_done / len(rows))
        kind = m["kind"] or ""
        kids = inside.get(m["id"], [])
        # An archive holding a single disk image (the usual TOSEC .zip, or an .lha of one ADF)
        # is shown as that disk: its name, type, status and file count.
        disk = m
        if kind in ARCHIVE_KINDS and not m["whd_name"]:
            direct = [k for k in kids if k["parent_id"] == m["id"]]
            if len(direct) == 1 and direct[0]["kind"] in DISK_KINDS:
                disk = direct[0]
        info = _j(disk["info"], {})
        texts = _j(disk["text"], [])
        dkind = disk["kind"] or ""
        non_dos = "non-DOS" in str(info.get("format", ""))
        if m["whd_name"]:
            typ, ico = "WHDLoad", "game"
        elif disk is not m:
            typ, ico = f"{dkind.upper()} in {kind.upper()}", KIND_ICON.get(dkind, "disk")
        else:
            typ, ico = ({"folder": "Folder", "module": "Module", "kickstart": "Kickstart"}.get(kind, kind.upper()),
                        KIND_ICON.get(kind, "disk"))

        status = disk["status"] or "ok"
        worst = max([m] + kids, key=lambda r: rank.get(r["status"], 0))
        if rank.get(worst["status"], 0) > rank.get(status, 0):
            status = worst["status"]

        title, from_text = m["whd_name"] or disk["volume"] or "", False
        if info.get("whd_games", 0) > 1:
            # A collection of WHDLoad games (AmigaVision): its file's name says more than "Amiga"
            title = pictures.clean_title(m["source"]) or title
        if status == "empty":
            title = "Empty file" if not disk["size"] else "Blank disk"
        if not title and disk is m and kind in ARCHIVE_KINDS:
            first = cat.db.execute("SELECT path FROM files WHERE media_id=? ORDER BY id LIMIT 1",
                                   (m["id"],)).fetchone()
            title = first["path"].split("/")[0] if first else "Empty archive"
        if not title:
            title = best_title(texts)[:60]
            from_text = bool(title)
            if not title:
                title = "Non-DOS data disk" if non_dos or not disk["fs"] else "No volume name"
        if m["id"] in known and (from_text or not (disk["volume"] or m["whd_name"])):
            # Text found on the disk (or nothing) is a poor title next to the disk's real name.
            title, from_text = pictures.clean_title(known[m["id"]][0]), False
        cover = coverdisks.recognise(m["source"], known.get(m["id"])) if kind != "kickstart" else None
        if cover is not None and cover.magazine:
            title, from_text = cover.title(), False       # "Amiga Shopper #47 · Mar 1995 · Disk 2 of 3"

        if disk is m:
            n = (m["file_count"] or 0) + sum(k["file_count"] or 0 for k in kids)
        else:
            n = (disk["file_count"] or 0) + sum(k["file_count"] or 0 for k in kids if k is not disk)
        files = f"{n:,}" if n or (disk["volume"] and not non_dos) else "—"
        if status == "empty" or kind == "kickstart":
            files = "—"
        # Things inside it that also turn up elsewhere (not counting the item's own disk,
        # which is what makes a true duplicate).
        own_key = disk["sha1"] or m["sha1"] or ""
        shares = frozenset({r["sha1"] for r in kids if r["kind"] in IMAGE_KINDS} & shared_sha
                           - {own_key})
        th = thumbs.get(pictures.item_key(m))
        pic = pictures.picture_path(th["pic"]) or "" if th else ""
        pic_from = (th["pic_from"] or "") if th else ""
        pic_origin = (th["origin"] or "") if th else ""
        if not pic and th and th["made"]:
            # no real picture: the one TurboCAT drew from the disk (its Workbench window or a listing)
            pic, pic_from, pic_origin = pictures.picture_path(th["made"]), th["made_from"] or "", "made"
        if cover is not None and cover.magazine and cover.issue:
            # a coverdisk shows the cover of the magazine it came with
            found = mag_covers.get((cover.magazine, magcovers.issue_key(cover.issue)))
            if found and os.path.exists(found[0]):
                pic, pic_from, pic_origin = found[0], f"{found[1]}|{found[2]}", "cover"
        items.append(Item(
            id=m["id"], number=m["number"] or 0, file=os.path.basename(m["source"].rstrip("/")),
            path=m["source"], type=typ, icon=ico, title=title, from_text=from_text, files=files,
            status=status, sha1=own_key, dup_key=own_key if dkind != "folder" else "", shares=shares,
            non_dos=non_dos and status != "empty",
            hard_drive=dkind in ("hdf", "folder") or any(k["kind"] == "hdf" for k in kids),
            thumb_icon=pictures.picture_path(th["icon"]) or "" if th else "",
            pic=pic, pic_from=pic_from, pic_origin=pic_origin,
            game=game_why.get(m["id"], ""), utility=util_why.get(m["id"], ""),
            category=utilities.category(clean_title_of(m["source"]),
                                        clean_title_of(known[m["id"]][0]) if m["id"] in known else "")
            if m["id"] in util_why else (),
            verified=_verified(m, kids, lists),
            favourite=favs.item_key(pictures.item_key(m)) in starred,
            tosec_name=identify.stem(known[m["id"]][0]) if m["id"] in known else "",
            identified_by=known[m["id"]][1] if m["id"] in known else "",
            name_guess="" if m["id"] in known else identify.guess(m["source"]),
            key=pictures.item_key(m), music=tunes.get(pictures.item_key(m), 0), cover=cover,
            about=about.get(pictures.item_key(m), ""), place=kept.get(pictures.item_key(m), ""),
            fixable=tuple(readers.local_fixes(
                [x for r in [m] + kids for f in ("problems", "warnings") for x in _j(r[f], [])])),
            damage=explain.summary([x for r in [m] + kids for x in _j(r["problems"], [])],
                                   int(files.replace(",", "")) if files.replace(",", "").isdigit() else 0)
            if status == "error" else "",
            repaired=bool(own_key) and own_key in made,
            rebuild=(len(plans[m["id"]].usable()), len(plans[m["id"]].lost)) if m["id"] in plans else ()))
    step("versions")
    dupes.mark(items, cat)
    vers.mark(items, cat)
    _link_repairs(items)
    _link_empty_covers(items)
    inside = library.counts(cat, [it.id for it in items if it.type == "HDF"])
    for it in items:
        if it.type == "HDF":
            it.games_inside = inside.get(it.id, 0)
    step("done")
    return items


def _link_empty_covers(items):
    """An empty coverdisk file (0 bytes) whose magazine, issue and disk are in the collection as a
    working image: point it there, so Empty lists only what is really missing."""
    def key(it):
        c = it.cover
        return (c.magazine, c.issue, c.disk) if c is not None and c.magazine and c.issue else None
    good = {}
    for it in sorted((x for x in items if x.status in ("ok", "warning") and key(x)), key=vers.order):
        if not any(t.startswith("b") for t in vers.tags(vers.name_of(it))):
            good.setdefault(key(it), it.id)
    for it in items:
        if it.status == "empty" and not it.good_copy and key(it) in good:
            it.good_copy = good[key(it)]


def _link_repairs(items):
    """Point each damaged disk at the repaired copy TurboCAT made of it (from the repair log, so
    it works whatever the names say). A complete repair counts as a good copy."""
    copies = repair.copies_of()
    if not copies:
        return
    by_sha = {it.sha1: it for it in items if it.repaired}
    for it in items:
        if it.status not in ("error", "warning") or it.repaired:
            continue
        made = [by_sha[sha] for sha in copies.get(it.file, []) if sha in by_sha]
        if not made:
            continue
        whole = [c for c in made if "[b]" not in c.file]
        it.repaired_copy = (whole or made)[-1].id
        if it.status == "error" and whole and not it.good_copy:   # a tidied copy isn't a "good copy"
            it.good_copy = whole[-1].id


def _set_rebuild(members):
    """A set's rebuild counts: over its damaged disks that have no good copy."""
    todo = [m.rebuild for m in members if m.rebuild and can_fix(m)]
    return (sum(a for a, _ in todo), sum(b for _, b in todo)) if todo else ()


def clean_title_of(path):
    return pictures.clean_title(path)


def generic_picture(kind, label):
    """A picture for an item with none of its own and none online: the kind of thing it is, on
    Workbench blue. Drawn once per kind and kept with the other pictures."""
    name = f"generic-{kind}-v1.png"
    path = os.path.join(pictures.PIC_DIR, name)
    if os.path.exists(path):
        return path
    w, h = 640, 400
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(0, 85, 170))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255))
    p.drawEllipse(QRectF(w / 2 - 80, 70, 160, 160))
    sym = {"game": "game", "harddrive": "harddrive"}.get(kind) or next((ico for k, _, ico, _ in utilities._CAT_RE if k == kind),
                                             utilities.GENERAL[2])
    pm = icon(sym, 104)
    p.drawPixmap(int(w / 2 - 52), 98, pm)
    f = QFont()
    f.setPixelSize(34)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor(255, 255, 255))
    p.drawText(QRectF(0, 262, w, 44), Qt.AlignmentFlag.AlignCenter, label)
    f.setPixelSize(17)
    f.setBold(False)
    p.setFont(f)
    p.setPen(QColor(255, 136, 0))
    p.drawText(QRectF(0, 312, w, 30), Qt.AlignmentFlag.AlignCenter, "No picture of this one yet")
    p.end()
    os.makedirs(pictures.PIC_DIR, exist_ok=True)
    img.save(path, "PNG")
    return path


def fix_word(it):
    """The second pill on a damaged row: how it can be fixed, if it can. ('', '') if not."""
    if it.repaired:
        return "Repaired copy", "tool"
    if it.status != "error" and not it.members:
        return "", ""
    if it.good_copy:
        return "", ""
    if it.repaired_copy:
        full = it.rebuild and it.rebuild[0] == it.rebuild[1]
        return ("Can be fully rebuilt now" if full else "Partly repaired"), "tool"
    if it.rebuild and it.rebuild[0]:
        return ("Can be rebuilt" if it.rebuild[0] == it.rebuild[1] else "Partly rebuildable"), "tool"
    if any(here for _, _, here in it.fixable):
        return "Can be fixed now", "tool"
    if it.fixable:
        return "Fix: install " + ", ".join(pkg for _, pkg, _ in it.fixable), "tool"
    return "", ""


def can_fix(it):
    """For the Can be fixed chip: a helper program, or files on other disks, would fix it."""
    if it.repaired or it.good_copy:
        return False
    if it.repaired_copy:            # partly repaired: again only once every file can be put back
        return bool(it.rebuild and it.rebuild[0] == it.rebuild[1])
    return bool(it.fixable) or bool(it.rebuild and it.rebuild[0])


def _verified(m, kids, lists):
    """("match"/"differs", list title) if a collection list beside the item knows it."""
    if not lists:
        return ()
    shas = {(r["sha1"] or "").lower() for r in [m] + kids if r["sha1"]}
    verdict, lst = datlists.check(os.path.basename(m["source"]), os.path.dirname(m["source"]), shas, lists)
    return (verdict, lst.title) if verdict else ()


def make_set_items(items):
    """One row per multi-disk set, built from its disks (spare copies left out).
    Returns (set rows, {disk id: its set's row}, {disk id: disk number})."""
    rows, member_of, number_of = [], {}, {}
    for ds in disksets.group([it for it in items if not it.spare_of],
                             lambda it: (bool(it.version_of), vers.order(it))):
        members = [it for _, it, _ in ds.disks]
        first = members[0]
        with_pic = next((m for m in members if m.pic), first)
        with_icon = next((m for m in members if m.thumb_icon), first)
        worst = max(members, key=lambda m: {"error": 3, "warning": 2}.get(m.status, 0))
        files = sum(int(m.files.replace(",", "")) for m in members if m.files.replace(",", "").isdigit())
        badge, tone = ds.badge()
        have = len(members)
        # A coverdisk set (an issue's disks) is a coverdisk too, titled by its issue, not disk 1
        cover = next((m.cover for m in members if m.cover is not None and m.cover.magazine), None)
        if cover is not None:
            cover = dataclasses.replace(cover, disk="", of="", label="", tosec_name="")
        row = Item(
            id=first.id, number=first.number, file=ds.key, path=first.path,
            type=f"Set of {ds.expected} disks" + (f" · {have} here" if have != ds.expected else ""),
            icon=first.icon, title=cover.title() if cover is not None else first.title,
            from_text=first.from_text,
            files=f"{files:,}" if files else "—", status=worst.status, sha1="",
            non_dos=all(m.non_dos for m in members), hard_drive=False,
            thumb_icon=with_icon.thumb_icon, pic=with_pic.pic, pic_from=with_pic.pic_from,
            pic_origin=with_pic.pic_origin, game=next((m.game for m in members if m.game), ""),
            utility=next((m.utility for m in members if m.utility), ""),
            favourite=any(m.favourite for m in members),
            key=first.key, music=sum(m.music for m in members),
            members=tuple(m.id for m in members), set_badge=badge, set_tone=tone,
            set_problem=not ds.complete, dset=ds, cover=cover,
            fixable=tuple(sorted({f for m in members for f in m.fixable})),
            place=" · ".join(dict.fromkeys(m.place for m in members if m.place)),
            rebuild=_set_rebuild(members))
        rows.append(row)
        for n, m, _ in ds.disks:
            member_of[m.id] = row
            number_of[m.id] = n
    return rows, member_of, number_of


# ---------------------------------------------------------------- table

COLUMNS = ["NO.", "NAME", "VOLUME / TITLE", "FILES", "STATUS"]


class ItemModel(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.items = []

    def set_items(self, items):
        self.beginResetModel()
        self.items = items
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def columnCount(self, parent=QModelIndex()):
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                return COLUMNS[section]
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return int((Qt.AlignmentFlag.AlignRight if section == 3 else Qt.AlignmentFlag.AlignLeft)
                           | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        it = self.items[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return it
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            col = index.column()
            if col == 0:
                return f"#{it.number:04d}"
            if col == 1:
                if role == Qt.ItemDataRole.ToolTipRole:
                    return it.path + (f"\nIdentified as {it.tosec_name}" if it.tosec_name else "")
                return _shown_name(it)
            if col == 2:
                return it.title + (f"\nFound: {it.found}" if it.found else "")
            if col == 3:
                return it.files
            if it.members:
                return it.set_badge
            if role == Qt.ItemDataRole.ToolTipRole and it.status == "error" and it.damage:
                fix = fix_word(it)[0]
                return it.damage + ("\nYou have a good copy: another version reads fully."
                                    if it.good_copy else
                                    f"\n{fix}: {it.rebuild[0]} of {it.rebuild[1]} damaged files are on "
                                    "your other disks." if fix in ("Can be rebuilt", "Partly rebuildable")
                                    else f"\n{fix}." if fix else "")
            v = _version_word(it)
            fix = fix_word(it)[0]
            return (STATUS.get(it.status, STATUS["ok"])[0] + (f" · {fix}" if fix else "")
                    + _dup_word(it, long=True) + (f" · {v}" if v else ""))
        return None


def _dup_word(it, long=False):
    """The duplicate pill: "Spare copy" on a hidden spare, "2 copies" on the copy kept."""
    if it.copies < 2:
        return ""
    word = "Spare copy" if it.spare_of else f"{it.copies} copies"
    return f" · {word}" if long else word


def _renamed(it):
    """True when the disk is identified and its file is called something else."""
    return bool(it.tosec_name) and not it.members and \
        identify.stem(os.path.splitext(it.file)[0]) != it.tosec_name


def _shown_name(it):
    """The name in the list: the identified TOSEC name, else the file name."""
    return it.tosec_name if _renamed(it) else it.file


_NAME_EXT = re.compile(r"\.(zip|adf|adz|dms|lha|lzh|lzx|ipf|hdf|hdz|7z|rar|gz|rom|mod|xm|s3m|it|med)$", re.I)
_DISK_NO = re.compile(r"^(disk|disc|side)\s+\S+(\s+of\s+\S+)?$", re.I)
_YEAR = re.compile(r"^(19|20)[0-9x]{2}(-[0-9x]{2}){0,2}$", re.I)
COUNTRIES = {"US": "USA", "GB": "UK", "EU": "Europe", "FR": "France", "DE": "Germany", "IT": "Italy",
             "ES": "Spain", "NL": "Netherlands", "BE": "Belgium", "SE": "Sweden", "DK": "Denmark",
             "NO": "Norway", "FI": "Finland", "PL": "Poland", "CZ": "Czech", "HU": "Hungary",
             "PT": "Portugal", "GR": "Greece", "AU": "Australia", "JP": "Japan", "CA": "Canada",
             "CH": "Switzerland", "AT": "Austria", "RU": "Russia"}


def name_parts(name):
    """A file name made readable: 'Dune (1992)(Virgin)(Disk 2 of 3)[cr Fairlight].zip' ->
    ('Dune · Disk 2 of 3', ['1992', 'Virgin', 'cracked by Fairlight']). Names without TOSEC
    brackets come back as they are, less the extension."""
    base = os.path.basename(name.rstrip("/"))
    for _ in range(2):
        base = _NAME_EXT.sub("", base)
    cut = re.search(r"\s*[(\[]", base)
    if not cut or cut.start() == 0:
        return base.strip() or name, []
    title, rest = base[:cut.start()].strip(), base[cut.start():]
    details, disk = [], ""
    for paren, square in re.findall(r"\(([^()]*)\)|\[([^\[\]]*)\]", rest):
        if paren:
            f = paren.strip()
            if _DISK_NO.match(f):
                disk = f
            elif f in ("-", "") or f.lower() in ("19xx", "199x", "198x", "20xx"):
                continue
            else:
                codes = f.split("-")
                details.append("/".join(COUNTRIES[c] for c in codes)
                               if all(c in COUNTRIES for c in codes) else f)
        elif square.strip():
            t = square.strip()
            details.append("repaired by TurboCAT" if t == "f TurboCAT" else vers.describe(t))
    return (f"{title} · {disk}" if disk else title), details


def _title_line(it):
    """The big line in the list: the disk's proper name, without its brackets."""
    return name_parts(_shown_name(it))[0]


def _type_line(it):
    """The small line under the name: the type, then year, publisher and tags in plain words."""
    inside = [_n(it.games_inside, "game")] if it.games_inside else []
    return " · ".join([it.type] + inside + ([f"Kept: {it.place}"] if it.place else [])
                      + name_parts(_shown_name(it))[1])


def star_rect(r):
    """Where a row's star sits, at the right of the number column."""
    return QRectF(r.right() - 26, r.top() + (r.height() - 16) / 2, 16, 16)


def _version_word(it):
    """The versions pill: "4 versions" on the version shown, "Other version" on the rest."""
    if it.versions < 2:
        return ""
    return "Other version" if it.version_of else f"{it.versions} versions"


TUNE_COLUMNS = ["TUNE", "ARTIST", "FORMAT", "LENGTH", "SIZE", "NO.", "WHERE"]
SORT_ROLE = Qt.ItemDataRole.UserRole + 1


def _short_size(n):
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n / 1024)):,} KB"


def _n(count, word):
    return f"{count:,} {word}{'' if count == 1 else 's'}"


class TuneModel(QAbstractTableModel):
    """Every music module found, one per row."""

    def __init__(self):
        super().__init__()
        self.rows = []          # (music row, item)
        self.starred = set()    # favourites.tune_key of each favourite tune
        self.sorted_by = None   # (column, descending) once sorted

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        if self.sorted_by is not None:
            self._order()
        self.endResetModel()

    def _order(self):
        col, down = self.sorted_by
        self.rows.sort(key=lambda row: self.sort_value(row, col), reverse=down)

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        if column < 0:
            return
        self.sorted_by = (column, order == Qt.SortOrder.DescendingOrder)
        self.layoutAboutToBeChanged.emit()
        was = self.persistentIndexList()
        held = [self.rows[i.row()] for i in was]
        self._order()
        place = {id(row): n for n, row in enumerate(self.rows)}
        self.changePersistentIndexList(was, [self.index(place[id(r)], i.column()) for r, i in zip(held, was)])
        self.layoutChanged.emit()

    @staticmethod
    def sort_value(row, col):
        r, it = row
        if col == 0:
            return TuneModel.title(r).lower()
        return [None, TuneModel.artist(r).lower(), r["fmt"], r["duration"] or 0, r["size"] or 0,
                it.number, r["shown"].lower()][col]

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(TUNE_COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                return TUNE_COLUMNS[section]
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return int((Qt.AlignmentFlag.AlignRight if section in (3, 4) else Qt.AlignmentFlag.AlignLeft)
                           | Qt.AlignmentFlag.AlignVCenter)
        return None

    @staticmethod
    def title(r):
        """The song name, or the file name when the tune has none."""
        return (r["title"] or "").strip() or TuneModel.file_name(r)

    GENERIC = re.compile(r"^(song|songs|tune|tunes|music|data|sng|mod|module|snd|sound|theme|intro|end|"
                         r"backsong|game|title|main)[\s._\-]*\d*$", re.I)

    @staticmethod
    def file_name(r):
        """The file name without mod./med. prefixes; with its folder in front when the name alone
        says little (Columns › song.0 rather than song.0)."""
        parts = r["file"].split("/")
        name = re.sub(r"^(mod|med|xm|s3m)\.", "", parts[-1], flags=re.I)
        stem = re.sub(r"\.(mod|med|sng|song|xm|s3m|it)$", "", name, flags=re.I)
        if (TuneModel.GENERIC.match(stem) or len(stem) <= 3) and len(parts) > 1:
            folder = next((p for p in reversed(parts[:-1]) if not TuneModel.GENERIC.match(p)), parts[-2])
            return f"{folder} › {name}"
        return name

    @staticmethod
    def named(r):
        """True when the tune has a song name of its own (not just its file name)."""
        t = (r["title"] or "").strip()
        return bool(t) and not pictures._is_file_name(t, r["file"])

    @staticmethod
    def artist(r):
        try:
            return (r["artist"] or "").strip()
        except (IndexError, KeyError):
            return ""

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        r, it = self.rows[index.row()]
        col = index.column()
        dur = r["duration"]
        length = music.fmt_time(dur) if dur and dur > 0 else ("can't play" if dur is not None else "…")
        if role == Qt.ItemDataRole.DisplayRole:
            return [self.title(r), self.artist(r),
                    r["fmt"] + (" (in a program)" if r["length"] else ""),
                    length, _short_size(r["size"] or 0), f"#{it.number:04d}", r["shown"]][col]
        if role == SORT_ROLE:
            return self.sort_value((r, it), col)
        if role == Qt.ItemDataRole.ToolTipRole:
            name = "" if self.named(r) else "\n(no song name in the tune: this is its file name)"
            by = f"\nby {self.artist(r)}" if self.artist(r) else ""
            return f"{self.title(r)}{by}{name}\n{r['shown']}\nDouble-click to play"
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int((Qt.AlignmentFlag.AlignRight if col in (3, 4) else Qt.AlignmentFlag.AlignLeft)
                       | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ForegroundRole:
            if col == 0 and not self.named(r):
                return C["ink-soft"]
            if col in (2, 5, 6):
                return C["ink-muted"]
        if role == Qt.ItemDataRole.FontRole:
            if col == 0:
                return ui_font(14, QFont.Weight.Medium, italic=not self.named(r))
            return data_font(13) if col in (3, 4, 5) else ui_font(13)
        if role == Qt.ItemDataRole.DecorationRole and col == 0:
            return QIcon(icon("star" if favs.tune_key(r) in self.starred else "music", 16))
        return None

    def refresh(self):
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0))


class TuneProxy(QSortFilterProxyModel):
    """Has the TuneModel sort itself: Qt would ask Python about every comparison (4 seconds for a
    hard disk's 6,000 tunes)."""
    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        self.sourceModel().sort(column, order)


class RowDelegate(QStyledItemDelegate):
    """Paints rows the way the design draws them."""
    PAD = 12
    SLOT_W, SLOT_H = 56, 42      # the picture / icon at the start of each row

    def paint(self, p, opt, index):
        it = index.data(Qt.ItemDataRole.UserRole)
        r = opt.rect
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(r, C["accent-tint"] if selected else C["surface"])
        p.setPen(QPen(C["row-line"], 1))
        p.drawLine(r.left(), r.bottom(), r.right(), r.bottom())
        col = index.column()
        x = r.left() + self.PAD
        w = r.width() - 2 * self.PAD
        if col == 0:
            if selected:
                p.fillRect(r.left(), r.top(), 3, r.height(), C["accent"])
            p.setFont(data_font(13))
            p.setPen(C["ink-muted"])
            p.drawText(QRectF(x, r.top(), w, r.height()), Qt.AlignmentFlag.AlignVCenter, f"#{it.number:04d}")
            if it.favourite or selected:            # a click on the star stars / unstars the row
                sr = star_rect(r)
                p.drawPixmap(int(sr.x()), int(sr.y()), icon("star" if it.favourite else "star-off", 16))
        elif col == 1:
            self._paint_thumb(p, it, x, r)
            tx, tw = x + self.SLOT_W + 10, w - self.SLOT_W - 10
            f1, f2 = ui_font(14, QFont.Weight.Medium), data_font(12)
            h = QFontMetrics(f1).height() + QFontMetrics(f2).height()
            y = r.top() + (r.height() - h) / 2
            p.setFont(f1)
            p.setPen(C["ink"])
            p.drawText(QRectF(tx, y, tw, QFontMetrics(f1).height()), Qt.AlignmentFlag.AlignLeft,
                       QFontMetrics(f1).elidedText(_title_line(it), Qt.TextElideMode.ElideRight, int(tw)))
            p.setFont(f2)
            p.setPen(C["ink-muted"])
            p.drawText(QRectF(tx, y + QFontMetrics(f1).height(), tw, QFontMetrics(f2).height()),
                       Qt.AlignmentFlag.AlignLeft,
                       QFontMetrics(f2).elidedText(_type_line(it), Qt.TextElideMode.ElideRight, int(tw)))
        elif col == 2:
            f1 = ui_font(14, italic=it.from_text)
            fs = ui_font(12)
            fm1, fms = QFontMetrics(f1), QFontMetrics(fs)
            h = fm1.height() + (fms.height() if it.found else 0)
            y = r.top() + (r.height() - h) / 2
            title = fm1.elidedText(it.title, Qt.TextElideMode.ElideRight, int(w))
            p.setFont(f1)
            p.setPen(C["ink-soft"] if it.from_text else C["ink"])
            p.drawText(QRectF(x, y, w, fm1.height()), Qt.AlignmentFlag.AlignLeft, title)
            if it.from_text:
                tail = x + fm1.horizontalAdvance(title)
                if tail + 40 < x + w:
                    p.setFont(fs)
                    p.setPen(C["ink-muted"])
                    p.drawText(QRectF(tail, y, x + w - tail, fm1.height()),
                               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                               fms.elidedText(" · from disk text", Qt.TextElideMode.ElideRight,
                                              int(x + w - tail)))
            if it.found:
                p.setFont(fs)
                p.setPen(C["accent-ink"] if selected else C["ink-muted"])
                p.drawText(QRectF(x, y + fm1.height(), w, fms.height()), Qt.AlignmentFlag.AlignLeft,
                           fms.elidedText("Found: " + it.found, Qt.TextElideMode.ElideRight, int(w)))
        elif col == 3:
            p.setFont(data_font(13))
            p.setPen(C["ink"])
            p.drawText(QRectF(x, r.top(), w, r.height()),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, it.files)
        elif it.members:
            fg, bg, ico = SET_TONE[it.set_tone]
            px = self._pill(p, x, r, it.set_badge, C[fg], C[bg], ico)
            fix, fico = fix_word(it)
            if fix:
                self._pill(p, px + 6, r, fix, C["accent"], C["accent-tint"], fico)
        else:
            px = x - 6
            if it.status != "ok":            # only things that need attention get a label
                word, fg, bg, ico = STATUS.get(it.status, STATUS["ok"])
                px = self._pill(p, x, r, word, C[fg], C[bg], ico)
            fix, fico = fix_word(it)
            if fix:
                px = self._pill(p, px + 6, r, fix, C["accent"], C["accent-tint"], fico)
            if it.copies > 1:
                px = self._pill(p, px + 6, r, _dup_word(it), C["ink-soft"], C["neutral-tint"], "duplicate")
            if it.versions > 1:
                self._pill(p, px + 6, r, _version_word(it), C["ink-soft"], C["neutral-tint"], None)
        p.restore()

    @staticmethod
    def status_width(it):
        """How wide this row's status labels are, so the Status column can be just wide enough."""
        fm = QFontMetrics(ui_font(12, QFont.Weight.DemiBold))
        words = ([(it.set_badge, True)] if it.members else
                 ([(STATUS.get(it.status, STATUS["ok"])[0], it.status in ("warning", "error"))]
                  if it.status != "ok" else []))
        fix, fico = fix_word(it)
        if fix:
            words.append((fix, bool(fico)))
        if not it.members:
            if it.copies > 1:
                words.append((_dup_word(it), True))
            if it.versions > 1:
                words.append((_version_word(it), False))
        return sum((4 if ico else 9) + (20 if ico else 0) + fm.horizontalAdvance(t) + 9 + 6 for t, ico in words)

    def _pill(self, p, x, r, text, fg, bg, ico):
        f = ui_font(12, QFont.Weight.DemiBold)
        fm = QFontMetrics(f)
        left = 4 if ico else 9
        w = left + (20 if ico else 0) + fm.horizontalAdvance(text) + 9
        h = 22
        y = r.top() + (r.height() - h) / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(x, y, w, h), h / 2, h / 2)
        tx = x + left
        if ico:
            p.drawPixmap(int(tx), int(y + 3), icon(ico, 16))
            tx += 20
        p.setFont(f)
        p.setPen(fg)
        p.drawText(QRectF(tx, y, w, h), Qt.AlignmentFlag.AlignVCenter, text)
        return x + w

    def _paint_thumb(self, p, it, x, r):
        """Games show their picture (title screen); other items their own Workbench icon.
        Failing those, the picture if there is one, else the generic symbol for the type."""
        sw, sh = self.SLOT_W, self.SLOT_H
        cy = r.top() + (r.height() - sh) // 2
        order = ("pic", "icon") if it.game else ("icon", "pic")
        for what in order:
            if what == "pic" and it.pic:
                pm = thumb(it.pic, sw, sh)
                if pm is not None:
                    px, py = x + (sw - pm.width()) // 2, cy + (sh - pm.height()) // 2
                    p.drawPixmap(px, py, pm)
                    p.setPen(QPen(C["line"], 1))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRect(px, py, pm.width() - 1, pm.height() - 1)
                    return
            if what == "icon" and it.thumb_icon:
                pm = thumb(it.thumb_icon, sw - 8, sh - 4)
                if pm is not None:
                    p.drawPixmap(x + (sw - pm.width()) // 2, cy + (sh - pm.height()) // 2, pm)
                    return
        p.drawPixmap(x + (sw - 32) // 2, cy + (sh - 32) // 2, icon(it.icon, 32))

    def sizeHint(self, opt, index):
        """The width each column needs for this row (used when a divider is double-clicked)."""
        it = index.data(Qt.ItemDataRole.UserRole)
        col = index.column()
        w = 100
        if it is not None:
            if col == 0:
                w = QFontMetrics(data_font(13)).horizontalAdvance(f"#{it.number:04d}")
            elif col == 1:
                w = self.SLOT_W + 10 + max(QFontMetrics(ui_font(14, QFont.Weight.Medium)).horizontalAdvance(_title_line(it)),
                             QFontMetrics(data_font(12)).horizontalAdvance(_type_line(it)))
            elif col == 2:
                w = QFontMetrics(ui_font(14, italic=it.from_text)).horizontalAdvance(it.title)
                if it.from_text:
                    w += QFontMetrics(ui_font(12)).horizontalAdvance(" · from disk text")
            elif col == 3:
                w = QFontMetrics(data_font(13)).horizontalAdvance(it.files)
            else:
                w = (QFontMetrics(ui_font(12, QFont.Weight.DemiBold)).horizontalAdvance(it.set_badge) + 44
                     if it.members else self.status_width(it))
        return QSize(w + 2 * self.PAD + 4, 56)


# ---------------------------------------------------------------- window

class _OnResize(QObject):
    """Calls back when the widget it watches changes size."""

    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            self.callback()
        return False


class SearchBox(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("searchBox")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.setSpacing(8)
        ico = QLabel()
        ico.setPixmap(icon("search", 20))
        ico.setFixedSize(20, 20)
        self.edit = QLineEdit()
        self.edit.setObjectName("searchEdit")
        self.edit.setPlaceholderText("Search games, files, disk names, text on disks, or a #number…")
        self.edit.setToolTip("Search file names, disk names, WHDLoad games, text found on disks, "
                             "or type a #number")
        self.edit.setClearButtonEnabled(True)
        self.edit.setAccessibleName("Search the catalogue")
        self.edit.setFont(ui_font(14))
        hint = QLabel("Ctrl F")
        hint.setObjectName("keyHint")
        hint.setFont(data_font(11))
        lay.addWidget(ico)
        lay.addWidget(self.edit, 1)
        lay.addWidget(hint, 0, Qt.AlignmentFlag.AlignVCenter)
        self.setFixedHeight(38)
        self.setMinimumWidth(120)          # (narrow windows give it a row of its own instead)


# ---------------------------------------------------------------- details panel

KIND_NAME = {"adf": "ADF disk image", "dms": "DMS disk image", "adz": "ADZ disk image",
             "hdf": "HDF hard drive image", "lha": "LHA archive", "lzx": "LZX archive",
             "zip": "ZIP archive", "folder": "Amiga folder", "module": "Music module",
             "kickstart": "Kickstart ROM"}
DENSITY = {"DD": "double density", "HD": "high density"}
FS_ISSUE = "filesystem inconsistency, but every file reads: "


def _j(s, default):
    try:
        return json.loads(s) if s else default
    except ValueError:
        return default


def _size(n):
    if n is None:
        return "—"
    if n < 1024:
        return f"{n:,} bytes"
    if n < 1024 * 1024:
        return f"{n / 1024:,.0f} KB ({n:,} bytes)"
    return f"{n / 1048576:,.1f} MB"


def _breakable(s):
    """Let long paths and engine messages wrap at / : _ and , as well as at spaces."""
    for ch in "/:_,":
        s = s.replace(ch, ch + "​")
    return s


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _cap(s):
    return s[:1].upper() + s[1:] if s else s


class WrapLabel(QLabel):
    """A word-wrapped label that asks its layout for all the lines it needs.

    Qt box and grid layouts don't pass a wrapped label's height-for-width on, so long
    titles and facts were cut off after the first line or two."""

    def _fit(self):
        if self.width() > 0:
            old = self.minimumHeight()
            self.setMinimumHeight(0)       # Qt's measurement includes the current minimum
            h = self.heightForWidth(self.width())
            self.setMinimumHeight(h if h > 0 else old)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def setText(self, text):
        super().setText(text)
        self._fit()

    def setFont(self, font):
        super().setFont(font)
        self._fit()


class SteadyScrollArea(QScrollArea):
    """A scroll area that always keeps room for its scroll bar, and shows the bar only when there is
    something to scroll. With a bar that comes and goes, wrapped text could fit without it and not
    with it: Qt then added and removed it without end, inside itself, until TurboCAT crashed."""

    def __init__(self):
        super().__init__()
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        bar = self.verticalScrollBar()
        bar.setEnabled(False)
        bar.rangeChanged.connect(lambda low, high: bar.setEnabled(high > low))


def _home_short(path):
    """The path with the home folder written as ~ (~/Dropbox/AMIGA)."""
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if folders.within(path, home) else path


def when(t):
    """A time as '5 Nov 2026, 14:03'. (The day without a leading 0 by hand: Windows has no code for it.)"""
    lt = time.localtime(t)
    return f"{lt.tm_mday} {time.strftime('%b %Y, %H:%M', lt)}"


def _wrap_label(text="", font=None, obj=None):
    lab = WrapLabel(text)
    lab.setWordWrap(True)
    lab.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    lab.setMinimumWidth(40)
    # selectable, and links in it can be clicked (selectable alone made them dead text)
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                Qt.TextInteractionFlag.LinksAccessibleByMouse)
    if font is not None:
        lab.setFont(font)
    if obj:
        lab.setObjectName(obj)
    return lab


class HoverMark(QLabel):
    """A small round "i" beside something that has a hover note, so you can see there's more to
    read. It copies its target's hover text (and keeps up as it changes), and hides when there's none."""

    def __init__(self, target=None):
        super().__init__("i")
        self.setObjectName("hoverMark")
        self.setFixedSize(16, 16)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCursor(Qt.CursorShape.WhatsThisCursor)
        f = ui_font(11, QFont.Weight.Bold)
        f.setItalic(True)
        self.setFont(f)
        acc = C["accent"].name() if "accent" in C else "#3b67a2"
        self.setStyleSheet(f"QLabel#hoverMark {{ color: {acc}; border: 1px solid {acc}; border-radius: 8px; "
                           "background: transparent; padding: 0px; }" + TIP_STYLE)
        self.target = target
        if target is not None:
            target.installEventFilter(self)
            self._copy()

    def _copy(self):
        tip = self.target.toolTip()
        self.setToolTip(tip)
        self.setVisible(bool(tip.strip()))

    def eventFilter(self, obj, event):
        if obj is self.target and event.type() == QEvent.Type.ToolTipChange:
            self._copy()
        return False


def with_mark(widget, spacing=6):
    """The widget with a HoverMark after it, in a row of its own."""
    box = QWidget()
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(spacing)
    wraps = isinstance(widget, QLabel) and widget.wordWrap()
    h.addWidget(widget, 1 if wraps else 0)           # a wrapping line takes the width it's given
    h.addWidget(HoverMark(widget), 0, Qt.AlignmentFlag.AlignTop if wraps else Qt.AlignmentFlag.AlignVCenter)
    if not wraps:
        h.addStretch(1)
    return box


MAP_COLOURS = {
    "boot": "#ff8800", "root": "#ffd400", "bitmap": "#b05fd0", "dir": "#4fa3e0", "header": "#2b6cb0",
    "list": "#38b2ac", "data": "#48a868", "damaged": "#f6a03c", "bad": "#d93025", "used": "#8a8a8a",
    "free": "#e4e7eb", "blank": "#c4c8ce", "nondos": "#5b8a8a",
}


# ---------------------------------------------------------------- the copier screen

# What a track shows, most telling first: a track with a bad block is bad, whatever else is on it
TRACK_ORDER = ["bad", "damaged", "nondos", "boot", "root", "bitmap", "dir", "header", "list", "data",
               "used", "blank", "free"]
TRACK_LEGEND = [("data", "Files"), ("header", "File headers"), ("dir", "Folders"), ("root", "Disk's index"),
                ("free", "Empty"), ("blank", "Blank"), ("bad", "Bad"), ("nondos", "Not DOS")]


def track_kinds(adf):
    """160 track kinds (cylinder 0 side 0, cylinder 0 side 1, ...) from an ADF's real contents."""
    return track_plan(adf)[0]


def track_plan(adf):
    """(160 track kinds, the tracks in the order AmigaDOS reaches them) for an ADF."""
    try:
        m = diskmap.build(adf)
    except Exception:
        return ["used"] * 160, list(range(160))
    out = []
    for t in range(160):
        kinds = set(m.kind[t * m.sectors:(t + 1) * m.sectors])
        out.append(next((k for k in TRACK_ORDER if k in kinds), "used"))
    return out, drivesound.visit_tracks(m.order, m.sectors)


class TrackGrid(QWidget):
    """80 cylinders across, side 0 above side 1: tracks fill in as they are written."""

    def __init__(self):
        super().__init__()
        self.kinds = [None] * 160            # None: not written yet
        self.head = -1
        self.setMinimumHeight(86)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, e):
        p = QPainter(self)
        f = data_font(9)
        p.setFont(f)
        label_w = QFontMetrics(f).horizontalAdvance("Side 0") + 8
        cw = max(3, (self.width() - label_w - 2) // 80)
        ch = 22
        top = 18
        p.setPen(C["ink-muted"])
        for cyl in range(0, 80, 10):
            p.drawText(label_w + cyl * cw, 12, str(cyl))
        for side in range(2):
            y = top + side * (ch + 6)
            p.setPen(C["ink-muted"])
            p.drawText(0, y + ch - 7, f"Side {side}")
            for cyl in range(80):
                t = cyl * 2 + side
                k = self.kinds[t]
                colour = QColor(MAP_COLOURS.get(k, "#8a8a8a")) if k else QColor("#3a3f47")
                p.fillRect(label_w + cyl * cw, y, cw - 1, ch, colour)
                if t == self.head:
                    p.setPen(QColor("#ffffff"))
                    p.drawRect(label_w + cyl * cw, y, cw - 2, ch - 1)
        p.end()


class CopierDialog(QDialog):
    """Writing disks, as a copier showed it: each disk's tracks fill in, cylinder by cylinder, with
    the drive's clicks, seeks and hum (Sound, remembered; muted with one click).

    It only shows what is being written: each flow writes its disks as fast as it can and hands each
    one over (add_disk) as it is done, so nothing waits for the picture. A disk takes a second or two
    to fill in, quicker when disks are coming faster than that; Fast (remembered) skips it."""

    stop_requested = Signal()
    TICK_MS = 16
    QUICK = 5                               # how much faster than Normal speed the picture runs

    def __init__(self, parent, cat, title="Writing disks", total=0):
        super().__init__(parent)
        self.cat = cat
        self.setObjectName("dialog")
        self.setWindowTitle(title)
        self.setMinimumWidth(720)
        self.queue, self.total, self.written, self.shown = [], total, 0, 0
        self.finished_text = None
        self.current = None
        self.path = ([], [], 0.0)            # the head's path through the disk being shown
        self.t0 = 0.0
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(8)
        head = QLabel(title)
        head.setFont(ui_font(18, QFont.Weight.Bold))
        v.addWidget(head)
        self.lines = []
        for _ in range(3):
            lab = QLabel(" ")
            lab.setFont(data_font(13))
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            v.addWidget(lab)
            self.lines.append(lab)
        self.grid = TrackGrid()
        v.addWidget(self.grid)
        # empty tracks are near-white: shown as an outline, so the key can be seen on a light window
        legend = QLabel("   ".join((f"<span style='color:{C['ink-muted'].name()}'>□</span>" if k == "free" else
                                    f"<span style='color:{MAP_COLOURS[k]}'>■</span>") + f"&nbsp;{w}"
                                   for k, w in TRACK_LEGEND))
        legend.setTextFormat(Qt.TextFormat.RichText)
        legend.setObjectName("muted")
        legend.setFont(ui_font(11))
        v.addWidget(legend)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        v.addWidget(self.bar)
        self.summary = _wrap_label("", ui_font(12), "muted")
        v.addWidget(self.summary)
        row = QHBoxLayout()
        self.fast = QCheckBox("Fast")
        self.fast.setToolTip("Skip the track-by-track picture: each disk shows at once")
        self.fast.setChecked(bool(cat.get_meta("copier_fast", False)))
        self.fast.toggled.connect(lambda on: cat.set_meta("copier_fast", bool(on)))
        self.normal = QCheckBox("Normal speed")
        self.normal.setToolTip("Write each disk at a real Amiga drive's pace, head moving where "
                               "AmigaDOS would put it. Off: the same, several times faster")
        self.normal.setChecked(bool(cat.get_meta("copier_normal_speed", False)) and not self.fast.isChecked())
        self.normal.toggled.connect(lambda on: cat.set_meta("copier_normal_speed", bool(on)))
        self.fast.toggled.connect(lambda on: on and self.normal.setChecked(False))
        self.normal.toggled.connect(lambda on: on and self.fast.setChecked(False))
        self.sound_btn = QPushButton()
        self.sound_btn.setCheckable(True)
        self.sound_btn.setChecked(bool(cat.get_meta("drive_sound", True)))
        self.sound_btn.toggled.connect(self._sound_toggled)
        self.close_btn = QPushButton("Stop")
        self.close_btn.clicked.connect(self._close_clicked)
        row.addWidget(self.fast)
        row.addWidget(self.normal)
        row.addWidget(self.sound_btn)
        row.addStretch(1)
        row.addWidget(self.close_btn)
        v.addLayout(row)
        self.sounds = {}
        self._sound_toggled(self.sound_btn.isChecked())
        self.timer = QTimer(self, interval=self.TICK_MS)
        self.timer.timeout.connect(self._tick)
        self._status()

    # -- sound: played as the picture moves the head, so it always matches what is shown
    def _sound_toggled(self, on):
        self.cat.set_meta("drive_sound", bool(on))
        self.sound_btn.setText("Sound: on" if on else "Sound: off")
        self.sound_btn.setToolTip("The drive's clicks and hum while disks are written. Click to "
                                  + ("mute" if on else "turn them on"))
        if not on:
            self._stop_sounds()
        elif self.current is not None and not self.fast.isChecked():
            self._play("spin")

    def _stop_sounds(self):
        for snd in self.sounds.values():
            snd.stop()

    def _play(self, name):
        """Play one of the drive's sounds: "spin" (loops), "startup", or "seek-N" (N cylinders)."""
        if not self.sound_btn.isChecked():
            return
        try:
            if not self.sounds:
                from PySide6.QtMultimedia import QSoundEffect
                made = drivesound.effect_files()
                paths = {"spin": made["spin"], "startup": made["startup"]}
                paths.update((f"seek-{n}", path) for n, path in made["seek"].items())
                for key, path in paths.items():
                    snd = QSoundEffect(self)
                    if path:
                        snd.setSource(QUrl.fromLocalFile(path))
                    snd.setVolume(1.0)
                    if key == "spin":
                        snd.setLoopCount(QSoundEffect.Loop.Infinite.value)
                    self.sounds[key] = snd
            snd = self.sounds.get(name)
            if snd is None or (name == "spin" and snd.isPlaying()):
                return
            snd.play()
        except Exception:
            self.sounds = {"spin": _Silent()}

    def _seek_sound(self, cylinders):
        if cylinders > 0:
            self._play(f"seek-{drivesound.seek_length(cylinders)}")

    # -- feeding it
    def add_disk(self, title, target, adf):
        """A disk has just been written: show it. adf: its bytes (the image as written)."""
        self.written += 1
        self.queue.append((title, target) + track_plan(adf))
        self.total = max(self.total, self.written)
        if self.current is None:
            self._next()
        self._status()

    def finish(self, text):
        """Everything has been written: say how it went (shown once the last disk has filled in)."""
        self.finished_text = text
        if self.current is None and not self.queue:
            self._done()

    # -- animation
    def _next(self):
        if not self.queue:
            self.current = None
            self.timer.stop()
            self._stop_sounds()
            if self.finished_text is not None:
                self._done()
            return
        self.current = self.queue.pop(0)
        self.shown += 1
        self.grid.kinds = [None] * 160
        if self.fast.isChecked():
            self.grid.kinds = list(self.current[2])
            self.grid.head = -1
            self.grid.update()
            self._seek_sound(1)
            self._status(cyl=79, side=1)
            QTimer.singleShot(60, self._next)
            return
        # The head follows the disk's own layout. Normal speed: a real drive's pace. Otherwise
        # QUICK times faster, hurrying more (up to 3x) while disks are waiting.
        speed = 1 if self.normal.isChecked() else self.QUICK * min(3, 1 + len(self.queue))
        self.path = drivesound.plan(self.current[3], speed=speed)
        self.done_visits = 0
        self.head_cyl = 0
        if not self.sounds.get("spin") or not self.sounds["spin"].isPlaying():
            self._play("startup")
        self._play("spin")
        self.t0 = time.monotonic()
        self.timer.start()

    def _tick(self):
        visits, _, total = self.path
        now = time.monotonic() - self.t0
        kinds = self.current[2]
        # The tracks the head has reached since the last tick: fill them in, and sound the steps
        # it took to get there (all at once if the window was busy and fell behind).
        stepped = 0
        while self.done_visits < len(visits) and visits[self.done_visits][0] <= now:
            track = visits[self.done_visits][1]
            self.grid.kinds[track] = kinds[track]
            stepped += abs(track // 2 - self.head_cyl)
            self.head_cyl = track // 2
            self.done_visits += 1
        head = visits[self.done_visits - 1][1] if self.done_visits else -1
        finished = now >= total
        if finished:
            self.grid.kinds = list(kinds)           # the tracks no file uses: written too
            stepped += self.head_cyl                # and back to cylinder 0
            head = -1
        self._seek_sound(stepped)
        self.grid.head = head
        self.grid.update()
        self._status(cyl=max(0, head) // 2, side=max(0, head) % 2)
        if finished:
            self.timer.stop()
            QTimer.singleShot(120, self._next)

    def _status(self, cyl=None, side=None):
        if self.current is not None:
            title, target = self.current[:2]
            self.lines[0].setText(f"Disk  {self.shown} of {max(self.total, self.shown)}  {title}")
            self.lines[1].setText(f"To    {target}")
            self.lines[2].setText(f"Cyl   {cyl:2d}   Side {side}" if cyl is not None else "Cyl    0   Side 0")
        self.bar.setRange(0, max(1, self.total))
        self.bar.setValue(self.written)

    def _done(self):
        self.timer.stop()
        self._stop_sounds()
        self.grid.head = -1
        self.grid.update()
        self.lines[2].setText("Done.")
        self.summary.setText(self.finished_text or "")
        self.close_btn.setText("Close")
        self.close_btn.setObjectName("primary")
        self.close_btn.style().unpolish(self.close_btn)
        self.close_btn.style().polish(self.close_btn)

    def _close_clicked(self):
        if self.finished_text is None:
            self.stop_requested.emit()
            self.close_btn.setEnabled(False)
            self.close_btn.setText("Stopping…")
            return
        self.accept()

    def reject(self):                       # Esc or the window's close button
        if self.finished_text is None:
            self._close_clicked()
            return
        super().reject()

    def done(self, r):
        self.timer.stop()
        self._stop_sounds()
        super().done(r)


class _Silent:
    """Stands in for a sound when Qt can't play any (no sound device)."""
    def play(self):
        pass

    def stop(self):
        pass

    def isPlaying(self):
        return False


class DiskMapView(QWidget):
    """X-Copy-style map of a floppy: one small square per block, 80 cylinders across, side 0's
    sectors above side 1's. Hover over a square for what that block is and which file it's in."""

    def __init__(self):
        super().__init__()
        self.map = None
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_map(self, m):
        self.map = m
        self.setFixedHeight(self._height())
        self.update()

    def _cell(self):
        cols = 80
        w = max(2, (self.width() - 2) // cols)
        h = max(3, min(8, w + 2)) if self.map is None or self.map.sectors == 11 else max(2, w)
        return w, h

    def _height(self):
        if self.map is None:
            return 0
        _, h = self._cell()
        return 2 * self.map.sectors * h + 6 + 2

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.map is not None and self.height() != self._height():
            self.setFixedHeight(self._height())

    def _at(self, pos):
        """The block under a point, or None."""
        if self.map is None:
            return None
        w, h = self._cell()
        cyl = int(pos.x() // w)
        y = pos.y()
        side_h = self.map.sectors * h
        side = 0 if y < side_h else 1
        y = y if side == 0 else y - side_h - 6
        sector = int(y // h)
        if not (0 <= cyl < 80 and 0 <= sector < self.map.sectors) or y < 0:
            return None
        n = (cyl * 2 + side) * self.map.sectors + sector
        return n if n < self.map.blocks else None

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip:
            n = self._at(e.pos())
            if n is None:
                QToolTip.hideText()
            else:
                QToolTip.showText(e.globalPos(), self.map.describe(n), self)
            return True
        return super().event(e)

    def paintEvent(self, _e):
        if self.map is None:
            return
        p = QPainter(self)
        w, h = self._cell()
        cols = {k: QColor(v) for k, v in MAP_COLOURS.items()}
        side_h = self.map.sectors * h
        for n, kind in enumerate(self.map.kind):
            cyl, side, sector = self.map.where(n)
            x = cyl * w
            y = sector * h + (0 if side == 0 else side_h + 6)
            p.fillRect(x, y, max(1, w - 1), max(1, h - 1), cols.get(kind, QColor("#000000")))
        p.end()


class Note(QFrame):
    """A tinted note: icon, a heading and up to three detail lines."""
    MAX_LINES = 3

    def __init__(self, tone, ico, heading, lines=(), on_link=None, tip="", button=None):
        super().__init__()
        self.setObjectName("note_" + tone)
        if tip:
            self.setToolTip(tip)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)
        if ico:
            pic = QLabel()
            pic.setPixmap(icon(ico, 32))
            pic.setFixedSize(32, 32)
            lay.addWidget(pic, 0, Qt.AlignmentFlag.AlignTop)
        body = QVBoxLayout()
        body.setSpacing(4)
        head = _wrap_label(heading, ui_font(13))
        head.setTextFormat(Qt.TextFormat.RichText)
        if on_link:
            head.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
            head.linkActivated.connect(on_link)
        body.addWidget(head)
        lines = list(lines)
        for line in lines[:self.MAX_LINES]:
            body.addWidget(_wrap_label(_breakable(line), ui_font(12)))
        if len(lines) > self.MAX_LINES:
            more = _wrap_label(f"… and {len(lines) - self.MAX_LINES} more", ui_font(12, italic=True))
            more.setToolTip("\n".join(lines[self.MAX_LINES:self.MAX_LINES + 40]))
            body.addWidget(more)
        if button:
            b = QPushButton(button[0])
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(button[1])
            row = QHBoxLayout()
            row.addWidget(b)
            row.addStretch(1)
            body.addSpacing(4)
            body.addLayout(row)
        lay.addLayout(body, 1)
        if tip:
            lay.addWidget(HoverMark(self), 0, Qt.AlignmentFlag.AlignTop)


class RepairDialog(QDialog):
    """Make repaired copy: what TurboCAT will do, in plain words, and a go-ahead."""
    MARK = {"strong": "✓", "likely": "✓", "unsure": "?", "none": "✗"}

    def __init__(self, parent, plan):
        super().__init__(parent)
        self.plan = plan
        self.setWindowTitle("Make repaired copy")
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(12)
        lost = plan.lost
        found = [x for x in lost if x.confidence in ("strong", "likely")]
        unsure = [x for x in lost if x.confidence == "unsure"]
        none = [x for x in lost if x.confidence == "none"]
        head = QLabel(f"Repair #{plan.number:04d}?")
        head.setFont(ui_font(16, QFont.Weight.DemiBold))
        v.addWidget(head)
        n = len(lost)
        on = "on your other disks" + (" or on Aminet" if any(x.use.online for x in found) else "")
        if len(found) == n:
            what = f"good copies of {'all ' + str(n) if n > 1 else 'it'} are {on}."
        else:
            what = f"good copies of {len(found)} {'is' if len(found) == 1 else 'are'} {on}."
        intro = _wrap_label(
            f"{_esc(plan.source_file)}<br>has {n} damaged file{'s' if n != 1 else ''}; {what}",
            ui_font(13))
        intro.setTextFormat(Qt.TextFormat.RichText)
        intro.setFixedWidth(580)
        v.addWidget(intro)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)
        for r, x in enumerate(lost):
            mark = QLabel(self.MARK[x.confidence])
            name = QLabel(x.path)
            name.setFont(ui_font(13, QFont.Weight.DemiBold))
            if x.use is None:
                where = "not on your other disks: it will be left out"
            else:
                disks = x.disks or len({s.number for s in x.sources})
                where = f"from {x.use.label}"
                if x.use.online:
                    tip = ("Not on your other disks, but Aminet has a file with exactly the same name and "
                           "size" + (" and date" if x.confidence == "strong" else "") + ", in a freely "
                           "distributable package. TurboCAT downloaded it earlier.")
                elif x.confidence == "strong":
                    tip = (f"Found on {disks} disks, all identical." if disks > 1 else
                           "Found on one disk, with the same file date as the damaged one.")
                elif x.confidence == "likely":
                    tip = ("Found on one disk only. Same name and size, so very probably the same file."
                           if x.versions == 1 else
                           "Several versions exist; this is the only one with the damaged file's date.")
                else:
                    tip = (f"{x.versions} different files have this name and size. TurboCAT would use "
                           "the one found most often, but can't be sure it is the right one.")
                where += "  ·  " + {"strong": "sure", "likely": "very likely", "unsure": "not sure"}[
                    x.confidence]
                for w in (mark, name):
                    w.setToolTip(tip)
            lab = QLabel(where)
            lab.setObjectName("muted")
            if x.use is not None:
                lab.setToolTip(tip)
            grid.addWidget(mark, r, 0)
            grid.addWidget(name, r, 1)
            grid.addWidget(lab, r, 2)
        grid.setColumnStretch(2, 1)
        v.addLayout(grid)

        self.unsure_box = None
        if unsure:
            self.unsure_box = QCheckBox(f"Also use the file{'s' if len(unsure) > 1 else ''} marked "
                                        "“not sure”")
            self.unsure_box.setToolTip("Left unticked, those files are left out and the copy is marked "
                                       "as still damaged [b].")
            v.addWidget(self.unsure_box)

        does = _wrap_label(
            "<b>What TurboCAT will do</b><br>"
            "• Make a <b>new</b> disk image with these files put back. Your original stays exactly as "
            "it is.<br>"
            "• Mark it as repaired, not original: <i>[f TurboCAT]</i> in its name, and in the "
            "catalogue." + ("" if not none else
                            "<br>• Files not found are left out, so the copy is marked as still damaged "
                            "<i>[b]</i>.") +
            f"<br>• Save it in {_esc(repair.REPAIRED_DIR)} and add it to the catalogue.",
            ui_font(13))
        does.setTextFormat(Qt.TextFormat.RichText)
        does.setFixedWidth(580)
        v.addWidget(does)
        self.mark_box = QCheckBox("Also mark the disk itself (recommended)")
        self.mark_box.setChecked(True)
        self.mark_box.setToolTip(f"Adds a {repair.MARKER} text file saying what was done, and a file note "
                                 "on each restored file. Both show on a real Amiga.")
        v.addWidget(self.mark_box)
        how = QLabel("Files are matched by name and size — hover for what that means")
        how.setObjectName("muted")
        how.setToolTip("TurboCAT can't compare a replacement with the damaged file's contents, because "
                       "those are what was lost. A file with the same name and size, found intact "
                       "elsewhere, is almost always the same file, especially when several disks agree.")
        v.addWidget(how)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        go = QPushButton("Make repaired copy")
        go.setObjectName("primary")
        go.setDefault(True)
        cancel.clicked.connect(self.reject)
        go.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(go)
        v.addLayout(row)

    def with_unsure(self):
        return bool(self.unsure_box and self.unsure_box.isChecked())

    def mark(self):
        return self.mark_box.isChecked()


class AddDisksDialog(QDialog):
    """Add missing ADF(s): the disks a set needs, good copies already in the collection, and a
    verdict on every file the user offers. Nothing is copied until Add."""
    MARK = {"good": "✅", "warn": "⚠️", "bad": "❌"}

    def __init__(self, parent, cat, item, items):
        super().__init__(parent)
        self.cat, self.dset = cat, item.dset
        self.checker = None
        self.cands = []                  # [(Candidate, QCheckBox or None)]
        self.setWindowTitle("Add missing ADF(s)")
        self.setAcceptDrops(True)
        self.setMinimumWidth(680)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(10)
        ds = self.dset
        head = QLabel(f"Complete {ds.key}")
        head.setFont(ui_font(16, QFont.Weight.DemiBold))
        head.setWordWrap(True)
        v.addWidget(head)
        lines = []
        for n, old in replace.needed(ds).items():
            if old is None:
                lines.append(f"Disk {n} of {ds.expected}: <b>missing</b>")
            else:
                lines.append(f"Disk {n} of {ds.expected}: <b>#{old.number:04d} has problems</b> "
                             f"<span style='color:{C['ink-muted'].name()}'>{_esc(old.file)}</span>")
        need = _wrap_label("<br>".join(lines), ui_font(13))
        need.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(need)

        self.list_box = QVBoxLayout()
        self.list_box.setSpacing(8)
        self.list_box.setAlignment(Qt.AlignmentFlag.AlignTop)
        holder = QWidget()
        holder.setLayout(self.list_box)
        scroll = SteadyScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(holder)
        scroll.setMinimumHeight(220)
        v.addWidget(scroll, 1)

        found = replace.from_collection(cat, ds, items)
        self._section("Already in your collection")
        if found:
            for c in found:
                self._add_row(c)
        else:
            self._note("No good copy of " + self._disks_text() + " anywhere you've scanned.")
        self.files_head = None

        pick = QHBoxLayout()
        choose = QPushButton("Choose files…")
        choose.clicked.connect(self._choose)
        pick.addWidget(choose)
        hint = QLabel("or drag disk files onto this window · ADF, ADZ, DMS or a zip holding them")
        hint.setObjectName("muted")
        pick.addWidget(hint, 1)
        v.addLayout(pick)

        sites = replace.legal_sites(ds.key)
        acc = C["accent"].name()
        links = [f"<a href='{u}' style='color:{acc}'>{_esc(s)}</a> ({_esc(why)})" for s, u, why in sites]
        links.append(f"<a href='{replace.LEGAL_LIST[1]}' style='color:{acc}'>{_esc(replace.LEGAL_LIST[0])}</a>")
        legal = _wrap_label("Where to get a disk legally: " + " · ".join(links) +
                            ". TurboCAT only opens the page; it never downloads disks itself.", ui_font(12))
        legal.setTextFormat(Qt.TextFormat.RichText)
        legal.setOpenExternalLinks(True)
        v.addWidget(legal)

        self.move_box = QCheckBox(f"Move the damaged disk{'s' if len(ds.problem_disks) > 1 else ''} it "
                                  f"replaces to {replace.REPLACED_DIR.replace(os.path.expanduser('~'), '~')} "
                                  "(never deleted)")
        self.move_box.setChecked(True)
        self.move_box.setVisible(bool(ds.problem_disks))
        v.addWidget(self.move_box)
        self.beside_box = QCheckBox("Also put a copy beside the other disks")
        self.beside_box.setToolTip("A good copy that is already a file of this set is simply used where it "
                                   "is. Tick this to copy it into the set's folder as well.")
        self.beside_box.setVisible(any(c.same_name and c.top_level for c in found))
        v.addWidget(self.beside_box)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        self.go = QPushButton("Add")
        self.go.setObjectName("primary")
        self.go.setDefault(True)
        cancel.clicked.connect(self.reject)
        self.go.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(self.go)
        v.addLayout(row)
        self._tick_best()

    # rows
    def _disks_text(self):
        ns = list(replace.needed(self.dset))
        return ("disk " + ", ".join(map(str, ns))) if ns else "the missing disks"

    def _section(self, text):
        lab = QLabel(text.upper())
        lab.setObjectName("label")
        lab.setFont(ui_font(11, QFont.Weight.DemiBold))
        self.list_box.addWidget(lab)
        return lab

    def _note(self, text):
        lab = _wrap_label(_esc(text), ui_font(13))
        lab.setObjectName("muted")
        self.list_box.addWidget(lab)

    def _add_row(self, c):
        home = os.path.expanduser("~")
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        tick = None
        if c.usable:
            tick = QCheckBox()
            tick.toggled.connect(lambda on, c=c: self._ticked(c, on))
            h.addWidget(tick, 0, Qt.AlignmentFlag.AlignTop)
        else:
            h.addSpacing(22)
        mark = QLabel(self.MARK[c.mark])
        h.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        what = (f"#{c.number:04d} " if c.origin == "collection" and c.number else "")
        if c.origin == "collection" and not c.reasons:
            c.reasons = ["The right disk, complete and readable."]
        disk = f"Disk {c.disk} · " if c.disk else ""
        text = (f"<b>{_esc(disk)}{_esc(what)}{_esc(c.name)}</b><br>"
                f"<span style='color:{C['ink-muted'].name()}'>{_esc(c.where.replace(home, '~'))}</span><br>"
                + "<br>".join(_esc(r) for r in c.reasons))
        lab = _wrap_label(text, ui_font(13))
        lab.setTextFormat(Qt.TextFormat.RichText)
        h.addWidget(lab, 1)
        self.list_box.addWidget(box)
        self.cands.append((c, tick))

    def _ticked(self, c, on):
        if on:                           # one copy per disk
            for other, t in self.cands:
                if t is not None and other is not c and other.disk == c.disk and t.isChecked():
                    t.blockSignals(True)
                    t.setChecked(False)
                    t.blockSignals(False)
        self.go.setEnabled(bool(self.picks()))

    def _tick_best(self):
        done = set()
        for c, t in sorted(self.cands, key=lambda ct: (ct[0].disk,) + ct[0].rank()):
            if t is not None and c.disk not in done and not any(
                    o.disk == c.disk and ot is not None and ot.isChecked() for o, ot in self.cands):
                t.setChecked(True)
                done.add(c.disk)
        self.go.setEnabled(bool(self.picks()))

    def picks(self):
        return [c for c, t in self.cands if t is not None and t.isChecked()]

    # offered files
    def _choose(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "Choose disk files", os.path.expanduser("~"),
            "Amiga disks (*.adf *.adz *.dms *.zip *.ADF *.ADZ *.DMS *.ZIP);;All files (*)")
        if files:
            self.offer(files)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        files = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
        files = [f for f in files if os.path.isfile(f)]
        if files:
            self.offer(files)

    def offer(self, files):
        """Check the offered files and list a verdict on each disk in them."""
        if self.checker is None:
            self.checker = replace.Checker()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            got = self.checker.check(self.dset, files)
        except Exception as ex:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Add missing ADF(s)", f"Those files couldn't be checked: {ex}")
            return
        QApplication.restoreOverrideCursor()
        if self.files_head is None:
            self.files_head = self._section("Files you offered")
        for c in sorted(got, key=lambda c: c.rank() + (c.disk,)):
            self._add_row(c)
        self._tick_best()

    def close_checker(self):
        if self.checker is not None:
            self.checker.close()
            self.checker = None


class ElidedLabel(QLabel):
    """A one-line label that shortens its text with … in the middle when there isn't room, so a
    long path never makes the window wider (the whole text is in its tooltip)."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full = ""
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text):
        self._full = text
        self.setToolTip(text)
        self._fit()

    def text(self):
        return self._full

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self._full) + 2, super().sizeHint().height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def _fit(self):
        QLabel.setText(self, self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle,
                                                           max(0, self.width())))


class FlowLayout(QLayout):
    """Widgets in a row that wraps onto more lines when there isn't room, so a row of buttons
    never makes a narrow panel wider than the space it has."""

    def __init__(self, parent=None, spacing=8):
        super().__init__(parent)
        self._items = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def insertWidget(self, index, widget):
        self.addChildWidget(widget)
        self._items.insert(index, QWidgetItem(widget))
        self.invalidate()

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._place(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._place(rect, move=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for it in self._items:
            if not it.isEmpty():
                size = size.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _place(self, rect, move):
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line = r.x(), r.y(), 0
        gap = self.spacing()
        for it in self._items:
            if it.isEmpty():
                continue
            hint = it.sizeHint()
            if x > r.x() and x + hint.width() > r.right() + 1:
                x, y, line = r.x(), y + line + gap, 0
            if move:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + gap
            line = max(line, hint.height())
        return y + line - rect.y() + m.bottom()


class KeyButton(QPushButton):
    """A button that shows its keyboard shortcut beside its words, in a small key cap like the
    search box's "Ctrl F"."""

    def __init__(self, text, keys):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 10, 0)
        lay.setSpacing(10)
        self.words = QLabel(text)
        self.words.setObjectName("buttonWords")
        native = QKeySequence(keys).toString(QKeySequence.SequenceFormat.NativeText)
        self.cap = QLabel(native.replace("+", " ") if "+" in native and len(native) > 2 else native)
        self.cap.setObjectName("keyHint")
        self.cap.setFont(data_font(11))
        for w in (self.words, self.cap):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            lay.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
        self._fit()

    def setText(self, text):
        self.words.setText(text)
        self._fit()

    def text(self):
        return self.words.text()

    def setFont(self, font):
        super().setFont(font)
        self.words.setFont(font)
        self._fit()

    def _fit(self):
        self.setMinimumWidth(self.layout().sizeHint().width())

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange:
            self.words.setProperty("off", not self.isEnabled())
            self.words.style().unpolish(self.words)
            self.words.style().polish(self.words)

    def sizeHint(self):
        return QSize(self.layout().sizeHint().width(), super().sizeHint().height())


PLAY_TIP = ("Start this disk (and the rest of its set) in Amiberry or FS-UAE "
            "(Ctrl+P, or double-click it in the list)")


class PictureView(QLabel):
    """A picture that fills the panel's width, keeping its shape (pixel art stays crisp)."""

    MAX_H = 360

    def __init__(self):
        super().__init__()
        self.path = None
        self.setObjectName("picture")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set_picture(self, path):
        self.path = path
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        if not self.path or self.width() <= 0:
            return
        src = QPixmap(self.path)
        if src.isNull():
            return
        w = self.width()
        h = min(self.MAX_H, int(src.height() * w / src.width()))
        pm = thumb(self.path, w, h)
        if pm is not None:
            if self.height() != pm.height():
                self.setFixedHeight(pm.height())
            self.setPixmap(pm)


RECHECK_TIP = ("Look again at just this (for a set, all its disks) and the folder it is in: a disk "
               "you have replaced, added or deleted there is picked up without rescanning "
               "everything (Shift+F5)")


def on_star(view, index):
    """Is the mouse on the star at the start of this row of a list of games?"""
    pos = view.viewport().mapFromGlobal(QCursor.pos())
    r = view.visualRect(index.siblingAtColumn(0))
    return r.contains(pos) and pos.x() - r.left() <= 24


class DiskGamesModel(QAbstractTableModel):
    """What a hard disk's AGS2 menu offers (ags.py): its title, then what it is and its year (the
    rest is in its tooltip, and found by the search)."""
    KINDS = {"Game": "", "Demo": "Demo", "DiskMag": "Disk mag", "MusicDisk": "Music disk",
             "WHDLoad": "WHDLoad folder", "Module": "Module"}
    # What the chooser above the list calls each kind, in its order (any others follow)
    CHOICES = {"Game": "Games", "Demo": "Demos", "DiskMag": "Disk magazines", "MusicDisk": "Music disks",
               "Module": "Music modules", "WHDLoad": "WHDLoad folders"}

    def __init__(self, show_disk=False):
        super().__init__()
        self.games = []
        self.starred = set()           # favourites.load: which have a filled star
        self.show_disk = show_disk     # games from several disks (Favourites): say which each is on

    @staticmethod
    def module(r, mid, source):
        """A music module on the disk (a row of the music table), as an entry of the list."""
        dur = r["duration"]
        length = ("can't play" if r["fmt"] not in music.PLAYABLE or (dur is not None and dur <= 0)
                  else music.fmt_time(dur) if dur else "")
        return {"title": TuneModel.title(r), "kind": "Module", "name": r["file"], "quiet": False,
                "entry": "", "picture": "", "mid": mid, "source": source, "row": r,
                "info": {"length": length, "format": r["fmt"], "developer": TuneModel.artist(r)}}

    @staticmethod
    def key(g):
        return favs.tune_key(g["row"]) if g["kind"] == "Module" else favs.game_key(g["source"], g)

    def set_starred(self, starred):
        self.starred = starred
        if self.games:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.games) - 1, 0))

    def set_games(self, games):
        self.beginResetModel()
        self.games = games
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.games)

    def columnCount(self, parent=QModelIndex()):
        return 2

    @classmethod
    def kind_name(cls, g):
        return cls.KINDS.get(g["kind"], g["kind"])

    @classmethod
    def facts(cls, g):
        i = g["info"]
        return " · ".join(x for x in (cls.kind_name(g), i.get("released", "")[:4] or i.get("length", "")) if x)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        g = self.games[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            if index.column() == 0:
                return g["title"]
            on = os.path.splitext(os.path.basename(g["source"]))[0] if self.show_disk else ""
            return " · ".join(x for x in (self.facts(g), on) if x)
        if role == Qt.ItemDataRole.DecorationRole and index.column() == 0:
            return QIcon(icon("star" if self.key(g) in self.starred else "star-off", 16))
        if role == Qt.ItemDataRole.ForegroundRole and index.column() == 1:
            return C["ink-muted"]
        if role == Qt.ItemDataRole.ToolTipRole:
            i = g["info"]
            lines = [g["title"]] + [f"{k.capitalize()}: {i[k]}" for k in (
                "developer", "group", "publisher", "released", "players", "language", "hardware", "country")
                if i.get(k)]
            if i.get("folder"):
                lines.append(f"WHDLoad folder: {i['folder']}")
            if g["kind"] == "Module":
                lines = [g["title"], f"{i['format']} module: {g['name']}"]
            lines.append("Click the star (or press Ctrl+D) to make it a favourite")
            return "\n".join(lines)
        if role == Qt.ItemDataRole.UserRole:
            return g
        if role == Qt.ItemDataRole.UserRole + 1:      # what the filter box looks in
            i = g["info"]
            return " ".join([g["title"], g["name"], self.kind_name(g),
                             "disk magazine" if g["kind"] == "DiskMag" else ""] + [i.get(k, "") for k in (
                "format",
                "developer", "group", "publisher", "released", "hardware", "language", "country")])
        return None


class DiskGamesFilter(QSortFilterProxyModel):
    """Every word typed must be found (in the title, maker, year, hardware...), as in the main search."""
    def __init__(self):
        super().__init__()
        self.words, self.kind, self.favourites = [], "", False

    def set_text(self, text, kind="", favourites=False):
        """Show what matches `text`, of one kind only if given, and only the starred if asked."""
        new = not hasattr(self, "beginFilterChange")      # before Qt 6.9
        if not new:
            self.beginFilterChange()
        self.words, self.kind, self.favourites = search_words(text), kind, favourites
        if not new:
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            self.invalidateRowsFilter()

    def filterAcceptsRow(self, row, parent):
        model = self.sourceModel()
        g = model.games[row]
        if self.kind and g["kind"] != self.kind:
            return False
        if self.favourites and model.key(g) not in model.starred:
            return False
        if not self.words:
            return True
        text = self.sourceModel().index(row, 0, parent).data(Qt.ItemDataRole.UserRole + 1)
        return matches(self.words, text)



class CollectionGamesModel(DiskGamesModel):
    """Games › every game in the collection (library.py): loose disks and archives, and the games
    inside hard disk images, each game once with where its copies are."""

    want = Signal()                   # screenshots are needed: the window reads them (ShotReader)

    def __init__(self):
        super().__init__(show_disk=False)
        self.queue, self.asked, self.rows_of = [], set(), {}
        self.boxes = False                # show box art (else title screens)
        self.online = False               # looking for pictures online is allowed
        self.art = {}                     # (title, kind) -> its file, "" if there is none
        self.art_queue, self.art_rows, self.art_busy = [], {}, set()

    def set_games(self, games):
        super().set_games(games)
        self.rows_of = {}
        self.art_rows = {g["title"]: n for n, g in enumerate(games)}
        for n, g in enumerate(games):
            if g.get("shot"):
                self.rows_of.setdefault((g["shot"]["source"], g["shot"]["picture"]), []).append(n)

    want_art = Signal()               # pictures from the online collection (ArtReader)

    def ask_art(self, title, kind):
        """The box, title screen or in-game shot of a game: its file, "" if there is none, or None
        while it is being fetched."""
        got = self.art.get((title, kind))
        if got is None and (title, kind) not in self.art_busy and (title, kind) not in self.art_queue:
            self.art_queue.append((title, kind))
            self.want_art.emit()
        return got

    def art_read(self, title, kind, path):
        self.art[(title, kind)] = path
        n = self.art_rows.get(title)
        if n is not None:
            self.dataChanged.emit(self.index(n, 0), self.index(n, 1))

    def online_picture(self, title, kinds):
        """The first of these kinds the online collection has: its file, None while they are looked
        for, "" if it has none of them (or looking online is off)."""
        if not self.online:
            return ""
        for kind in kinds:
            got = self.ask_art(title, kind)
            if got != "":
                return got
        return ""

    def picture(self, g, row=None):
        """The picture for a game's row: its menu screenshot once read (asked for if not), else a
        loose copy's picture, else None."""
        c = g.get("shot")
        if c is not None:
            path = library.shot_path(c["source"], c["picture"])
            if os.path.exists(path):
                return path
            key = (c["source"], c["picture"])
            if key not in self.asked:
                self.asked.add(key)
                self.queue.append(key)
                self.want.emit()
        return g.get("pic") or None

    def shot_read(self, source, picture, path):
        for n in self.rows_of.get((source, picture), []):
            self.dataChanged.emit(self.index(n, 0), self.index(n, 1))

    @staticmethod
    def key(g):
        c = g["copies"][0] if g.get("copies") else g
        if c.get("item") is not None:
            return favs.item_key(c.get("item_key", ""))
        return favs.game_key(c["source"], c)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        g = self.games[index.row()]
        if role == Qt.ItemDataRole.DisplayRole and index.column() == 1:
            n = len(g["copies"])
            return " · ".join(x for x in (self.facts(g), library.where_text(g),
                                          f"{n} copies" if n > 1 else "") if x)
        if role == Qt.ItemDataRole.ToolTipRole:
            lines = [super().data(index, role).rsplit("\n", 1)[0], "", "Where it is:"]
            for c in g["copies"]:
                lines.append(f"  {c['where']}" + (" (hard disk)" if c["item"] is None else ""))
            lines += ["", "Double-click to play it from " + g["copies"][0]["where"]
                      + (" · right-click to choose another copy" if len(g["copies"]) > 1 else "")]
            return "\n".join(lines)
        if role == Qt.ItemDataRole.UserRole + 1:
            return " ".join([super().data(index, role) or "", g.get("line", "")] + g["places"])
        return super().data(index, role)


class GameRowDelegate(QStyledItemDelegate):
    """Games › By game: a row like the main list's: star, picture, name, then year, maker and
    players underneath, and where its copies are at the right."""
    PAD, STAR_W, SLOT_W, SLOT_H, ROW_H = 8, 24, 72, 46, 60

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.model = model

    def sizeHint(self, opt, index):
        return QSize(400, self.ROW_H)

    def paint(self, p, opt, index):
        src = index.model().mapToSource(index) if hasattr(index.model(), "mapToSource") else index
        g = index.data(Qt.ItemDataRole.UserRole)
        if g is None:
            return
        r = opt.rect
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(r, C["accent-tint"] if selected else C["surface"])
        p.setPen(QPen(C["row-line"], 1))
        p.drawLine(r.left(), r.bottom(), r.right(), r.bottom())
        if selected:
            p.fillRect(r.left(), r.top(), 3, r.height(), C["accent"])
        x = r.left() + self.PAD
        missing = not g["copies"]               # in a list of games, one you don't have
        if not missing:
            starred = CollectionGamesModel.key(g) in self.model.starred
            p.drawPixmap(x, r.top() + (r.height() - 16) // 2, icon("star" if starred else "star-off", 16))
        x += self.STAR_W
        if g.get("rank"):
            p.setFont(data_font(13))
            p.setPen(C["ink-muted"])
            p.drawText(QRectF(x, r.top(), 32, r.height()), Qt.AlignmentFlag.AlignCenter, str(g["rank"]))
            x += 40
        sx, sy = x, r.top() + (r.height() - self.SLOT_H) // 2
        path = self.model.picture(g, src.row())
        if not path and not g.get("shot"):
            path = self.model.online_picture(g["title"], (gameart.TITLE, gameart.SNAP))
        pm = thumb(path, self.SLOT_W, self.SLOT_H) if path else None
        if pm is not None:
            px, py = sx + (self.SLOT_W - pm.width()) // 2, sy + (self.SLOT_H - pm.height()) // 2
            p.setOpacity(0.35 if missing else 1)
            p.drawPixmap(px, py, pm)
            p.setOpacity(1)
            p.setPen(QPen(C["line"], 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(px, py, pm.width() - 1, pm.height() - 1)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(C["neutral-tint"])
            p.drawRoundedRect(QRectF(sx, sy, self.SLOT_W, self.SLOT_H), 4, 4)
            p.drawPixmap(sx + (self.SLOT_W - 24) // 2, sy + (self.SLOT_H - 24) // 2, icon("game", 24))
        x += self.SLOT_W + 12
        f1, f2, f3 = ui_font(14, QFont.Weight.Medium), data_font(12), ui_font(12)
        fm1, fm2, fm3 = QFontMetrics(f1), QFontMetrics(f2), QFontMetrics(f3)
        n = len(g["copies"])
        where = ("Not in your collection" if missing else
                 library.where_text(g) + (f"  ·  {n} copies" if n > 1 else ""))
        ww = min(fm3.horizontalAdvance(where) + 6, int(r.width() * 0.4))
        right = r.right() - self.PAD - ww
        tw = right - 16 - x
        about = library.facts(g)
        y = r.top() + (r.height() - fm1.height() - (fm2.height() if about else 0)) / 2
        p.setFont(f1)
        p.setPen(C["ink-muted"] if missing else C["ink"])
        p.drawText(QRectF(x, y, tw, fm1.height()), Qt.AlignmentFlag.AlignLeft,
                   fm1.elidedText(g["title"], Qt.TextElideMode.ElideRight, int(tw)))
        p.setFont(f2)
        p.setPen(C["ink-muted"])
        p.drawText(QRectF(x, y + fm1.height(), tw, fm2.height()), Qt.AlignmentFlag.AlignLeft,
                   fm2.elidedText(about, Qt.TextElideMode.ElideRight, int(tw)))
        p.setFont(f3)
        p.drawText(QRectF(right, r.top(), ww, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                   fm3.elidedText(where, Qt.TextElideMode.ElideRight, ww))
        p.restore()


class GameWallDelegate(QStyledItemDelegate):
    """Games › By game as a wall of boxes: the box (or the title screen, for a game with no box
    picture), the title under it, and the star in the corner."""
    CELL_W, CELL_H, BOX_W, BOX_H = 158, 232, 138, 174

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.model = model

    def sizeHint(self, opt, index):
        return QSize(self.CELL_W, self.CELL_H)

    PLAIN = ("#1d4f91", "#7a3b69", "#2f6b4f", "#8a4b1f", "#4a4e8c", "#8c2f39", "#30606b", "#5b5b2e")

    def plain_box(self, p, r, title):
        """A box of our own for a game nobody has a picture of: a plain colour, always the same for
        the same title, with the title on it."""
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.PLAIN[sum(title.encode()) % len(self.PLAIN)]))
        p.drawRect(r)
        p.setBrush(QColor(255, 255, 255, 40))
        p.drawRect(QRectF(r.left(), r.top(), 7, r.height()))        # the spine
        p.setPen(QColor("#ffffff"))
        p.setFont(ui_font(14, QFont.Weight.Bold))
        p.save()
        p.setClipRect(r.adjusted(0, 0, 0, -34))
        how = QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        how.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)    # a long word is broken, not cut
        p.drawText(r.adjusted(16, 14, -9, -34), title, how)
        p.restore()
        p.drawPixmap(int(r.right()) - 30, int(r.bottom()) - 30, icon("game", 20))

    def paint(self, p, opt, index):
        g = index.data(Qt.ItemDataRole.UserRole)
        if g is None:
            return
        r = opt.rect
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(r, C["surface"])
        if opt.state & QStyle.StateFlag.State_Selected:
            p.setPen(QPen(C["accent"], 2))
            p.setBrush(C["accent-tint"])
            p.drawRoundedRect(QRectF(r).adjusted(3, 3, -3, -3), 6, 6)
        missing = not g["copies"]               # in a list of games, one you don't have
        p.setOpacity(0.35 if missing else 1)
        bx, by = r.left() + (r.width() - self.BOX_W) // 2, r.top() + 10
        # its box; else the picture it has here; else any other the online collection has
        path = self.model.online_picture(g["title"], (gameart.BOX,))
        if path == "":
            path = self.model.picture(g) or (None if g.get("shot") else self.model.online_picture(
                g["title"], (gameart.TITLE, gameart.SNAP)))
        pm = thumb(path, self.BOX_W, self.BOX_H) if path else None
        if pm is not None:
            # boxes stand on the shelf: lined up along the bottom
            px, py = bx + (self.BOX_W - pm.width()) // 2, by + self.BOX_H - pm.height()
            p.drawPixmap(px, py, pm)
            p.setPen(QPen(C["line"], 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(px, py, pm.width() - 1, pm.height() - 1)
        elif path == "":
            self.plain_box(p, QRectF(bx + 6, by, self.BOX_W - 12, self.BOX_H), g["title"])
        else:                                   # still being fetched
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(C["neutral-tint"])
            p.drawRoundedRect(QRectF(bx, by, self.BOX_W, self.BOX_H), 4, 4)
            p.drawPixmap(bx + (self.BOX_W - 24) // 2, by + (self.BOX_H - 24) // 2, icon("game", 24))
        p.setOpacity(1)
        if g.get("rank"):                       # its number in the list, on the corner of the box
            tag = QRectF(bx + 6, by + self.BOX_H - 24, 34, 18)
            p.setPen(QPen(C["line"], 1))
            p.setBrush(C["surface"])
            p.drawRoundedRect(tag, 3, 3)
            p.setPen(C["ink"])
            p.setFont(ui_font(11, QFont.Weight.Bold))
            p.drawText(tag, Qt.AlignmentFlag.AlignCenter, str(g["rank"]))
        if library.is_demo(g["title"]):          # it may wear the full game's box: say what it is
            tag = QRectF(bx + self.BOX_W - 52, by + self.BOX_H - 24, 46, 18)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#ff8800"))
            p.drawRoundedRect(tag, 3, 3)
            p.setPen(QColor("#000000"))
            p.setFont(ui_font(10, QFont.Weight.Bold))
            p.drawText(tag, Qt.AlignmentFlag.AlignCenter, "DEMO")
        if not missing and CollectionGamesModel.key(g) in self.model.starred:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(C["surface"])
            p.drawEllipse(QRectF(r.left() + 6, r.top() + 6, 24, 24))
            p.drawPixmap(r.left() + 10, r.top() + 10, icon("star", 16))
        f = ui_font(12, QFont.Weight.Medium)
        fm = QFontMetrics(f)
        p.setFont(f)
        p.setPen(C["ink-muted"] if missing else C["ink"])
        area = QRectF(r.left() + 8, by + self.BOX_H + 5, r.width() - 16, fm.height() * 2 + 2)
        # two lines, the second shortened if the title is longer still
        words, first = g["title"].split(), ""
        while words and fm.horizontalAdvance((first + " " + words[0]).strip()) <= area.width():
            first = (first + " " + words.pop(0)).strip()
        lines = [x for x in (first, " ".join(words)) if x]
        for n, text in enumerate(lines):
            p.drawText(QRectF(area.x(), area.y() + n * fm.height(), area.width(), fm.height()),
                       Qt.AlignmentFlag.AlignHCenter,
                       fm.elidedText(text, Qt.TextElideMode.ElideRight, int(area.width())))
        p.restore()


class AppsModel(QAbstractTableModel):
    """Utilities › By application: each well-known application the collection has (apps.py)."""
    want = Signal()                   # icons are needed: the window reads them (AppIconReader)

    def __init__(self):
        super().__init__()
        self.rows = []
        self.icons = {}               # title -> its icon's file, "" if it has none
        self.queue = []

    def icon(self, title):
        """Its Workbench icon: the file, "" if it has none, None while it is being read."""
        got = self.icons.get(title)
        if got is None and title not in self.queue:
            self.queue.append(title)
            self.want.emit()
        return got

    def icon_read(self, title, path):
        self.icons[title] = path
        for n, g in enumerate(self.rows):
            if g["title"] == title:
                self.dataChanged.emit(self.index(n, 0), self.index(n, 0))

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 1

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        r = self.rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return r["title"]
        if role == Qt.ItemDataRole.UserRole:
            return r
        return None


class AppIconReader(QThread):
    """Reads applications' Workbench icons from the disks they are on (apps.read_icons), all of them
    in one go, those on show first."""
    got = Signal(str, str)

    def __init__(self, wanted):
        super().__init__()
        self.wanted, self.stopping = dict(wanted), False
        self.order, self.lock = list(self.wanted), threading.Lock()

    def first(self, titles):
        """These are on show now: read them next."""
        with self.lock:
            now = [t for t in titles if t in self.order]
            self.order = now + [t for t in self.order if t not in now]

    def _next(self):
        while True:
            with self.lock:
                if not self.order:
                    return
                title = self.order.pop(0)
            yield title, self.wanted[title]

    def run(self):
        apps.read_icons(self._next(), self.got.emit, stop=lambda: self.stopping)


_app_pics = {}


def app_picture(path, size):
    """An application's icon as a square picture this big: its pixels enlarged crisply first, then
    fitted, so that icons of any size end up alike."""
    if (path, size) not in _app_pics:
        pm = QPixmap(path)
        if not pm.isNull():
            by = -(-size // max(pm.width(), pm.height()))        # enough to be at least as big
            if by > 1:
                pm = pm.scaled(pm.width() * by, pm.height() * by, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.FastTransformation)
            pm = pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
        _app_pics[(path, size)] = None if pm.isNull() else pm
    return _app_pics[(path, size)]


class AppWallDelegate(QStyledItemDelegate):
    """Utilities › By application: a wall of Workbench icons, large, each with its name and where it
    is. One with no icon has a plain tile in the colour of its kind."""
    CELL_W, CELL_H, SLOT = 164, 190, 120
    TONES = {"graphics": "#7a3b69", "3d": "#4a4e8c", "music": "#2f6b4f", "office": "#1d4f91", "code": "#30606b",
             "disk": "#8a4b1f", "pack": "#5b5b2e", "virus": "#8c2f39", "net": "#2b6a8a", "system": "#555b66"}

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.model = model

    def sizeHint(self, opt, index):
        return QSize(self.CELL_W, self.CELL_H)

    def paint(self, p, opt, index):
        g = index.data(Qt.ItemDataRole.UserRole)
        if g is None:
            return
        r = opt.rect
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(r, C["surface"])
        if opt.state & QStyle.StateFlag.State_Selected:
            p.setPen(QPen(C["accent"], 2))
            p.setBrush(C["accent-tint"])
            p.drawRoundedRect(QRectF(r).adjusted(3, 3, -3, -3), 6, 6)
        box = QRectF(r.left() + (r.width() - self.SLOT) / 2, r.top() + 12, self.SLOT, self.SLOT)
        path = self.model.icon(g["title"])
        pm = app_picture(path, self.SLOT) if path else None
        if pm is not None:
            p.drawPixmap(int(box.x() + (self.SLOT - pm.width()) / 2), int(box.y() + (self.SLOT - pm.height()) / 2), pm)
        elif path is None:                      # still being read
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(C["neutral-tint"])
            p.drawRoundedRect(box, 4, 4)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self.TONES[g["kind"]]))
            p.drawRoundedRect(box, 4, 4)
            p.setPen(QColor("#ffffff"))
            p.setFont(ui_font(34, QFont.Weight.Bold))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, app_letters(g["title"]))
        f1, f2 = ui_font(13, QFont.Weight.Medium), ui_font(11)
        fm1, fm2 = QFontMetrics(f1), QFontMetrics(f2)
        w, y = r.width() - 14, box.bottom() + 8
        p.setFont(f1)
        p.setPen(C["ink"])
        p.drawText(QRectF(r.left() + 7, y, w, fm1.height()), Qt.AlignmentFlag.AlignHCenter,
                   fm1.elidedText(g["title"], Qt.TextElideMode.ElideRight, w))
        p.setFont(f2)
        p.setPen(C["ink-muted"])
        p.drawText(QRectF(r.left() + 7, y + fm1.height() + 1, w, fm2.height()), Qt.AlignmentFlag.AlignHCenter,
                   fm2.elidedText(apps.where_text(g), Qt.TextElideMode.ElideRight, w))
        p.restore()


def app_letters(title):
    """'Deluxe Paint V' -> 'DP', 'ProTracker' -> 'PT', 'LhA' -> 'LA', 'Scala' -> 'Sc'."""
    caps = re.findall(r"[A-Z0-9]", " ".join(w for w in title.split() if not re.fullmatch(r"[IVX]+", w)))
    return "".join(caps[:2]) if len(caps) > 1 else title[:2]


class AppCard(QWidget):
    """The right-hand panel for an application: its versions, and every copy with where it is."""
    MOST = 40                             # copies shown: X-Copy can be on 150 disks

    def __init__(self):
        super().__init__()
        self.setObjectName("detailsPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 20, 20, 20)
        v.setSpacing(10)
        self.kicker = _wrap_label("", data_font(13), "muted")
        self.title = _wrap_label("", ui_font(24, QFont.Weight.Bold))
        self.line = _wrap_label("", ui_font(13), "muted")
        for w in (self.kicker, self.title, self.line):
            w.setTextFormat(Qt.TextFormat.PlainText)
            v.addWidget(w)
        self.icon = QLabel()
        self.icon.hide()
        v.insertWidget(0, self.icon)
        self.head = QLabel("")
        self.head.setFont(ui_font(12, QFont.Weight.DemiBold))
        self.head.setObjectName("muted")
        v.addSpacing(6)
        v.addWidget(self.head)
        self.copies = QVBoxLayout()
        self.copies.setSpacing(10)
        v.addLayout(self.copies)
        v.addStretch(1)

    def set_icon(self, path):
        pm = app_picture(path, 184) if path else None
        self.icon.setVisible(pm is not None)
        if pm is not None:
            self.icon.setPixmap(pm)

    def show_app(self, g, on_play, on_show, icon=""):
        self.app = g
        self.set_icon(icon)
        self.kicker.setText(apps.KIND_NAMES[g["kind"]].upper())
        self.title.setText(g["title"])
        v = g["versions"]
        self.line.setText(("Version " if len(v) == 1 else "Versions ") + ", ".join(v) if v else
                          "The file names don't say which version")
        n = len(g["copies"])
        self.head.setText("WHERE IT IS" + (f" · {n:,} COPIES" if n > 1 else ""))
        GameCard._clear(self.copies)
        for c in g["copies"][:self.MOST]:
            line = QHBoxLayout()
            line.setSpacing(8)
            words = QVBoxLayout()
            words.setSpacing(1)
            top = _wrap_label(c["where"] + (f" · version {c['version']}" if c["version"] else ""),
                              ui_font(13, QFont.Weight.Medium))
            path = (f"in {c['holder']} › " if c["holder"] else "") + c["path"].replace(":", ": ").replace("/", " › ")
            under = _wrap_label(("Hard disk · " if c["hard"] else "") + path, ui_font(12), "muted")
            for w in (top, under):
                w.setTextFormat(Qt.TextFormat.PlainText)
                w.setToolTip(c["source"])
                words.addWidget(w)
            line.addLayout(words, 1)
            if not c["hard"] and not c["inner"]:
                play = QPushButton("Play")
                play.setFont(ui_font(13))
                play.setCursor(Qt.CursorShape.PointingHandCursor)
                play.setToolTip("Start this disk in the emulator")
                play.clicked.connect(lambda _=False, c=c: on_play(c))
                line.addWidget(play, 0, Qt.AlignmentFlag.AlignTop)
            show = QPushButton("Show")
            show.setFont(ui_font(13))
            show.setCursor(Qt.CursorShape.PointingHandCursor)
            show.setToolTip("Show the disk it is on in the list")
            show.clicked.connect(lambda _=False, c=c: on_show(c))
            line.addWidget(show, 0, Qt.AlignmentFlag.AlignTop)
            self.copies.addLayout(line)
        if n > self.MOST:
            self.copies.addWidget(_wrap_label(f"and {n - self.MOST:,} more", ui_font(13), "muted"))
        self._fit()

    def _fit(self):
        """As tall as its wrapped lines need at this width, so that a long list scrolls."""
        self.setMinimumHeight(max(0, self.layout().totalHeightForWidth(self.width())))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if e.size().width() != e.oldSize().width():
            self._fit()


class GameCard(QWidget):
    """The right-hand panel for a game in Games › By game: its picture, what is known about it, and
    each copy with its own Play."""
    FACTS = (("developer", "Developer"), ("publisher", "Publisher"), ("group", "Group"),
             ("released", "Released"), ("players", "Players"), ("hardware", "Needs"),
             ("language", "Language"), ("country", "Country"))

    def __init__(self):
        super().__init__()
        self.setObjectName("detailsPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 20, 20, 20)
        v.setSpacing(14)
        self.kicker = _wrap_label("", data_font(13), "muted")
        self.title = _wrap_label("", ui_font(24, QFont.Weight.Bold))
        self.line = _wrap_label("", ui_font(13), "muted")
        for w in (self.kicker, self.title, self.line):
            w.setTextFormat(Qt.TextFormat.PlainText)
            v.addWidget(w)
        self.picture = PictureView()
        v.addWidget(self.picture)
        # its box, title screen and an in-game shot, small: click one to see it above
        self.art_row = QWidget()
        ar = QHBoxLayout(self.art_row)
        ar.setContentsMargins(0, 0, 0, 0)
        ar.setSpacing(8)
        self.art_buttons = {}
        for kind, name in gameart.KINDS.items():
            b = QToolButton()
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setText(name)
            b.setFont(ui_font(11))
            b.setIconSize(QSize(84, 84))
            b.setAutoRaise(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(f"{name}: click to see it larger")
            b.clicked.connect(lambda _=False, kind=kind: self.set_picture(self.art.get(kind)))
            ar.addWidget(b)
            self.art_buttons[kind] = b
        ar.addStretch(1)
        self.art = {}
        self.art_row.hide()
        v.addWidget(self.art_row)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(6)
        v.addLayout(self.grid)
        head = QLabel("WHERE IT IS")
        head.setFont(ui_font(12, QFont.Weight.DemiBold))
        head.setObjectName("muted")
        v.addWidget(head)
        self.copies = QVBoxLayout()
        self.copies.setSpacing(8)
        v.addLayout(self.copies)
        v.addStretch(1)
        self.game = None

    @staticmethod
    def _clear(layout):
        while layout.count():
            it = layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
            elif it.layout():
                GameCard._clear(it.layout())

    def show_game(self, g, picture, on_play, on_show):
        self.game = g
        n = len(g["copies"])
        kind = {"Demo": "DEMO", "DiskMag": "DISK MAGAZINE", "MusicDisk": "MUSIC DISK"}.get(g["kind"], "GAME")
        self.kicker.setText(kind + (f" · {n} COPIES" if n > 1 else ""))
        self.title.setText(g["title"])
        self.line.setText(library.facts(g))
        self.set_picture(picture)
        self._clear(self.grid)
        i = g.get("info") or {}
        row = 0
        for key, label in self.FACTS:
            if i.get(key):
                a = QLabel(label)
                a.setFont(ui_font(13))
                a.setObjectName("muted")
                b = _wrap_label(str(i[key]), ui_font(13))
                b.setTextFormat(Qt.TextFormat.PlainText)
                self.grid.addWidget(a, row, 0, Qt.AlignmentFlag.AlignTop)
                self.grid.addWidget(b, row, 1)
                row += 1
        self.grid.setColumnStretch(1, 1)
        self._clear(self.copies)
        if not g["copies"]:
            lab = _wrap_label("Not in your collection, as far as TurboCAT can tell from the titles.", ui_font(13), "muted")
            self.copies.addWidget(lab)
        for k, c in enumerate(g["copies"]):
            line = QHBoxLayout()
            line.setSpacing(8)
            hd = c["item"] is None
            what = (f"On the hard disk {c['where']}" + (f" · {c['info'].get('folder')}" if c["info"].get("folder") else "")
                    if hd else f"In {c['where']}: {os.path.basename(c['source'].rstrip('/'))}")
            lab = _wrap_label(what, ui_font(13))
            lab.setTextFormat(Qt.TextFormat.PlainText)
            lab.setToolTip(c["source"])
            play = QPushButton("Play")
            play.setObjectName("primary" if k == 0 else "")
            play.setFont(ui_font(13, QFont.Weight.DemiBold))
            play.setCursor(Qt.CursorShape.PointingHandCursor)
            play.setToolTip("Start this copy" + (": the hard disk starts straight into the game" if hd else ""))
            play.clicked.connect(lambda _=False, c=c: on_play(c))
            show = QPushButton("Show")
            show.setFont(ui_font(13))
            show.setCursor(Qt.CursorShape.PointingHandCursor)
            show.setToolTip("Show it in the list of items")
            show.clicked.connect(lambda _=False, c=c: on_show(c))
            line.addWidget(lab, 1)
            line.addWidget(play)
            line.addWidget(show)
            self.copies.addLayout(line)

    def set_picture(self, path):
        self.picture.setVisible(bool(path))
        if path:
            self.picture.set_picture(path)

    def set_art(self, art):
        """{kind: file} of what the online collection has of this game."""
        self.art = {k: p for k, p in art.items() if p}
        for kind, b in self.art_buttons.items():
            path = self.art.get(kind)
            pm = thumb(path, 84, 84) if path else None
            b.setVisible(pm is not None)
            if pm is not None:
                b.setIcon(QIcon(pm))
        self.art_row.setVisible(bool(self.art))


class ArtReader(QThread):
    """Fetches box covers and screens for Games › By game in the background (gameart.get)."""
    got = Signal(str, str, str)

    def __init__(self, wanted):
        super().__init__()
        self.wanted, self.stopping, self.ok = wanted, False, True

    def run(self):
        self.ok = gameart.get(self.wanted, self.got.emit, stop=lambda: self.stopping)


class IndexStrip(QWidget):
    """# A B C ... Z down the side of the Games list: click or drag to jump to the first title
    starting with that letter (# for 0-9 and the rest). Letters with no titles are greyed."""
    LETTERS = "#" + "".join(chr(c) for c in range(ord("A"), ord("Z") + 1))
    jump = Signal(int)                    # the list row to go to

    def __init__(self):
        super().__init__()
        self.setFixedWidth(24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.first = {}                   # letter -> first row with it
        self.hot = ""
        self.setToolTip("Jump to a letter: click, or drag up and down")

    @staticmethod
    def letter(title):
        """The letter a title is filed under, as the list sorts it ('The Chaos Engine': C)."""
        k = pictures.normal(title)[:1].upper()
        return k if "A" <= k <= "Z" else "#"

    def set_rows(self, titles):
        self.first = {}
        for n, t in enumerate(titles):
            self.first.setdefault(self.letter(t), n)
        self.update()

    def _letter_at(self, y):
        h = self.height() / len(self.LETTERS)
        return self.LETTERS[max(0, min(len(self.LETTERS) - 1, int(y / h)))]

    def _go(self, y):
        want = self._letter_at(y)
        # that letter, or the next one that has titles
        for ch in self.LETTERS[self.LETTERS.index(want):]:
            if ch in self.first:
                if ch != self.hot:
                    self.hot = ch
                    self.update()
                    self.jump.emit(self.first[ch])
                return

    def mousePressEvent(self, e):
        self._go(e.position().y())

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton:
            self._go(e.position().y())

    def mouseReleaseEvent(self, e):
        self.hot = ""
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = self.height() / len(self.LETTERS)
        size = max(8, min(12, int(h * 0.75)))
        for i, ch in enumerate(self.LETTERS):
            r = QRectF(0, i * h, self.width(), h)
            if ch == self.hot:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(C["accent"])
                d = min(r.width(), r.height()) - 1
                p.drawEllipse(QRectF(r.center().x() - d / 2, r.center().y() - d / 2, d, d))
            p.setFont(ui_font(size, QFont.Weight.DemiBold))
            p.setPen(QColor("white") if ch == self.hot else C["accent"] if ch in self.first else C["line"])
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, ch)


class ShotReader(QThread):
    """Reads hard disk menus' screenshots for the Games list in the background (library.shots)."""
    got = Signal(str, str, object)

    def __init__(self, wanted):
        super().__init__()
        self.wanted, self.stopping = wanted, False

    def run(self):
        library.shots(self.wanted, stop=lambda: self.stopping,
                      done=lambda s, pic, path: self.got.emit(s, pic, path))


def read_file_tree(db, mid):
    """A disk's files as nested folders: {"rows": [(name, folder-or-size, date)], "dirs": {}}.
    Returns (tree, number of rows)."""
    root, total = {"rows": [], "dirs": {}}, 0
    rows = db.execute(
        "SELECT path, size, date, is_dir FROM files WHERE media_id=? ORDER BY path", (mid,))
    for path, size, date, is_dir in rows:
        total += 1
        parts = path.split("/")
        node = root
        for part in parts[:-1]:
            sub = node["dirs"].get(part)
            if sub is None:
                sub = node["dirs"][part] = {"rows": [], "dirs": {}}
                node["rows"].append((part, sub, ""))
            node = sub
        name = parts[-1]
        if is_dir:
            if name not in node["dirs"]:
                sub = node["dirs"][name] = {"rows": [], "dirs": {}}
                node["rows"].append((name, sub, (date or "")[:10]))
        else:
            node["rows"].append((name, size or 0, (date or "")[:10]))
    return root, total


class FileTreeReader(QThread):
    """Reads the file lists of a disk with very many files (a hard disk image), with its own
    read-only connection, so choosing it doesn't stop the window."""
    done = Signal(int, object)

    def __init__(self, db_path, item_id, mids):
        super().__init__()
        self.db_path, self.item_id, self.mids = db_path, item_id, mids

    def run(self):
        db = sqlite3.connect(f"file:{os.path.abspath(self.db_path)}?mode=ro", uri=True, timeout=30)
        try:
            self.done.emit(self.item_id, [read_file_tree(db, mid)[0] for mid in self.mids])
        except sqlite3.Error:
            self.done.emit(self.item_id, None)
        finally:
            db.close()


class DiskGamesReader(QThread):
    """Reads a hard disk's AGS2 menu from the image (read-only), for catalogues made before the
    menu was kept at scan time. Only reads: the panel stores what it found."""
    done = Signal(int, object)

    def __init__(self, mid, job):
        super().__init__()
        self.mid, self.job = mid, job

    def run(self):
        self.done.emit(self.mid, ags.read_menu(*self.job))


class DetailsPanel(QFrame):
    """Everything about the selected item: the right-hand panel of the design."""
    FACTS = ["Name on the disk", "Where I keep it", "Status", "Contents", "Filesystem", "Bootblock", "Size", "Scanned"]

    def __init__(self, cat, on_select_number, on_copy=None, on_online=None, on_play=None,
                 on_start=None):
        super().__init__()
        self.cat = cat
        self.on_select_number = on_select_number
        self.on_keep = None          # keep this copy of a duplicate (set by the window)
        self.on_favourite = None     # star / unstar what is shown (set by the window)
        self.on_recheck = None       # look again at what is shown, and its folder (set by the window)
        self.item = None
        self.on_version = None       # show this version of a disk (set by the window)
        self.source = None
        self.item_id = None
        self.setObjectName("details")
        self.setMinimumWidth(360)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack)

        self.placeholder = QLabel("Select an item to see its details.")
        self.placeholder.setObjectName("message")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.placeholder.setFont(ui_font(14))
        self.stack.addWidget(self.placeholder)

        page = QWidget()
        page.setObjectName("detailsPage")
        v = QVBoxLayout(page)
        v.setContentsMargins(20, 20, 20, 20)
        v.setSpacing(16)

        head = QHBoxLayout()
        head.setSpacing(14)
        self.big_icon = QLabel()
        self.big_icon.setFixedSize(64, 64)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.kicker = _wrap_label("", data_font(13), "muted")
        self.title = _wrap_label("", ui_font(24, QFont.Weight.Bold))
        self.path = _wrap_label("", ui_font(13), "muted")
        for w in (self.kicker, self.title, self.path):
            col.addWidget(w)
        head.addWidget(self.big_icon, 0, Qt.AlignmentFlag.AlignTop)
        head.addLayout(col, 1)
        v.addLayout(head)

        self.picture = PictureView()
        self.pic_caption = _wrap_label("", ui_font(12), "muted")
        self.pic_caption.setTextFormat(Qt.TextFormat.RichText)
        self.pic_caption.linkActivated.connect(
            lambda link: on_online() if link == "#online" and on_online else
            QDesktopServices.openUrl(QUrl(link)))

        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(12)
        self.facts = {}
        self.fact_cells = {}
        self.grid = grid
        for i, name in enumerate(self.FACTS):
            box = QWidget()
            cell = QVBoxLayout(box)
            cell.setContentsMargins(0, 0, 0, 0)
            cell.setSpacing(2)
            cell.addWidget(_wrap_label(name, ui_font(13), "muted"))
            row = QHBoxLayout()
            row.setSpacing(6)
            pic = QLabel()
            pic.setFixedSize(16, 16)
            pic.hide()
            val = _wrap_label("", ui_font(13, QFont.Weight.DemiBold))
            row.addWidget(pic, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(val, 1)
            row.addWidget(HoverMark(box), 0, Qt.AlignmentFlag.AlignTop)
            cell.addLayout(row)
            grid.addWidget(box, i // 2, i % 2)
            self.facts[name] = (pic, val)
            self.fact_cells[name] = box
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        self.notes = QVBoxLayout()
        self.notes.setSpacing(10)
        self.note_list = []          # (priority, order, widget): what needs attention goes first

        lf = ui_font(12, QFont.Weight.DemiBold)
        lf.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.6)
        # What is known about the game or utility (gameinfo: Wikidata and Wikipedia)
        self.on_info = None          # Tools > Find out about games online (set by the window)
        self.about_box = QWidget()
        ab = QVBoxLayout(self.about_box)
        ab.setContentsMargins(0, 0, 0, 0)
        ab.setSpacing(6)
        self.about_label = QLabel("ABOUT THIS GAME")
        self.about_label.setObjectName("section")
        self.about_label.setWordWrap(True)          # a long heading wraps, never widening the panel
        self.about_label.setFont(lf)
        ab.addWidget(self.about_label)
        self.about_text = _wrap_label("", ui_font(13))
        self.about_text.setTextFormat(Qt.TextFormat.RichText)
        self.about_text.linkActivated.connect(
            lambda link: self.on_info() if link == "#info" and self.on_info else
            QDesktopServices.openUrl(QUrl(link)))
        ab.addWidget(self.about_text)
        self.about_box.hide()

        # What a hard disk's AGS2 menu offers (AmigaVision): a list to search, not thousands of items
        self.games_label = QLabel("GAMES ON THIS DISK")
        self.games_label.setObjectName("section")
        self.games_label.setWordWrap(True)          # a long heading wraps, never widening the panel
        self.games_label.setFont(lf)
        v.addWidget(self.games_label)
        self.games_filter = QLineEdit()
        self.games_filter.setPlaceholderText("Find a game, demo, developer or year on this disk…")
        self.games_filter.setClearButtonEnabled(True)
        self.games_filter.setAccessibleName("Search the games on this disk")
        self.games_filter.setFont(ui_font(13))
        v.addWidget(self.games_filter)
        self.games_row = QWidget()
        gr = QHBoxLayout(self.games_row)
        gr.setContentsMargins(0, 0, 0, 0)
        gr.setSpacing(8)
        self.games_kind = QComboBox()
        self.games_kind.setFont(ui_font(13))
        self.games_kind.setMinimumHeight(32)
        self.games_kind.setAccessibleName("Which kind to list")
        self.games_kind.currentIndexChanged.connect(lambda _: self._filter_games(self.games_filter.text()))
        self.games_favs = QPushButton("Favourites")
        self.games_favs.setObjectName("segment")
        self.games_favs.setCheckable(True)
        self.games_favs.setIcon(QIcon(icon("star", 16)))
        self.games_favs.setFont(ui_font(12, QFont.Weight.DemiBold))
        self.games_favs.setToolTip("Only your favourites on this disk (click a star in the list, or press Ctrl+D)")
        self.games_favs.toggled.connect(lambda _: self._filter_games(self.games_filter.text()))
        gr.addWidget(self.games_kind, 1)
        gr.addWidget(self.games_favs)
        v.addWidget(self.games_row)
        self.games_model = DiskGamesModel()
        self.games_proxy = DiskGamesFilter()
        self.games_proxy.setSourceModel(self.games_model)
        self.games_filter.textChanged.connect(self._filter_games)
        self.games = QTreeView()
        self.games.setObjectName("diskGames")
        self.games.setModel(self.games_proxy)
        self.games.setHeaderHidden(True)
        self.games.setRootIsDecorated(False)
        self.games.setUniformRowHeights(True)
        self.games.setFont(ui_font(13))
        self.games.setAllColumnsShowFocus(True)
        gh = self.games.header()
        gh.setStretchLastSection(False)
        gh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        gh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.games.setToolTip("Double-click a game (or select it and press Enter) to start just that one")
        self.on_play_game = None     # start one of them (set by the window)
        self.on_play_tunes = on_play
        self.on_star_tune = None     # star / unstar a module in the list (set by the window)
        self.on_stars = None         # a game was starred or unstarred (set by the window)
        self.games.setIconSize(QSize(16, 16))
        self.games.activated.connect(self._play_game)
        self.games.clicked.connect(self._game_clicked)
        self.games.selectionModel().currentRowChanged.connect(
            lambda cur, _: self.show_game_picture(cur.data(Qt.ItemDataRole.UserRole) if cur.isValid() else None))
        v.addWidget(self.games)
        self.game_picture = PictureView()      # the chosen game's own screenshot, from the disk
        self.game_picture.hide()
        v.addWidget(self.game_picture)
        self._game_wanted = None
        self._game_at_top = False
        self._game_timer = QTimer(self, singleShot=True, interval=120)
        self._game_timer.timeout.connect(self._read_game_picture)
        self._game_pics = {}
        self.games_note = _wrap_label("", ui_font(12), "muted")
        v.addWidget(self.games_note)
        self.games_reader = None     # reading a list from an image catalogued before lists were kept
        self.games_mid = None        # whose list is shown

        self.music_label = QLabel("MUSIC")
        self.music_label.setObjectName("section")
        self.music_label.setWordWrap(True)          # a long heading wraps, never widening the panel
        self.music_label.setFont(lf)
        v.addWidget(self.music_label)
        self.tunes = QTreeWidget()
        self.tunes.setObjectName("tunes")
        self.tunes.setColumnCount(2)
        self.tunes.setHeaderHidden(True)
        self.tunes.setRootIsDecorated(False)
        self.tunes.setUniformRowHeights(True)
        self.tunes.setFont(ui_font(13))
        self.tunes.setIconSize(QSize(16, 16))
        self.tunes.setToolTip("Double-click a tune (or select it and press Enter) to play it")
        mh = self.tunes.header()
        mh.setStretchLastSection(False)
        mh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        mh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tunes.itemActivated.connect(lambda it, _c: on_play and on_play(self.tune_rows, it.data(0, Qt.ItemDataRole.UserRole)))
        v.addWidget(self.tunes)
        self.tune_rows = []

        self.map_label = QLabel("DISK MAP")
        self.map_label.setObjectName("section")
        self.map_label.setWordWrap(True)          # a long heading wraps, never widening the panel
        self.map_label.setFont(lf)
        self.map_label.setToolTip("Every block on the disk, as X-Copy showed it: 80 cylinders across, "
                                  "side 0 above side 1. Hover over a square for what that block is.")
        v.addWidget(with_mark(self.map_label))
        self.map_view = DiskMapView()
        v.addWidget(self.map_view)
        self.map_legend = _wrap_label("", ui_font(12), "muted")
        self.map_legend.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(self.map_legend)
        self._maps = {}               # disk sha1 -> DiskMap (drawing it again is quicker)

        self.contents_label = QLabel("CONTENTS")
        self.contents_label.setObjectName("section")
        self.contents_label.setWordWrap(True)          # a long heading wraps, never widening the panel
        self.contents_label.setFont(lf)
        v.addWidget(self.contents_label)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setFont(data_font(12))
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tree.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tree.setIndentation(16)
        th = self.tree.header()
        th.setStretchLastSection(False)
        th.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        th.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._dir_font = data_font(12)
        self._dir_font.setWeight(QFont.Weight.DemiBold)
        self.tree.itemExpanded.connect(self._open_folder)
        self._pending = {}             # id(folder row) -> (row, its rows not made yet)
        self._tree_job = None          # what the background list reader is reading
        self._tree_readers = set()
        v.addWidget(self.tree)

        buttons = FlowLayout(spacing=8)
        self.fav_btn = QPushButton()
        self.fav_btn.setFont(ui_font(13, QFont.Weight.DemiBold))
        self.fav_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fav_btn.setToolTip("Star it, so it shows under Favourites here and in TurboView (Ctrl+D)")
        self.fav_btn.clicked.connect(lambda: self.on_favourite and self.on_favourite())
        buttons.addWidget(self.fav_btn)
        self.show_btn = QPushButton("Show in folder")
        self.show_btn.setFont(ui_font(13, QFont.Weight.DemiBold))
        self.show_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.show_btn.setToolTip("Open its folder with the file picked out (Ctrl+Shift+O)")
        self.show_btn.clicked.connect(self.show_in_folder)
        buttons.addWidget(self.show_btn)
        self.play_btn = QPushButton("Play in emulator")
        self.play_btn.setObjectName("primary")
        self.play_btn.setFont(ui_font(13, QFont.Weight.DemiBold))
        self.play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_btn.setToolTip(PLAY_TIP)
        self.play_ids = []           # what Play starts: the item, its set, or a good copy of an empty disk
        self.play_btn.clicked.connect(lambda: on_start and self.play_ids and on_start(list(self.play_ids)))
        buttons.insertWidget(0, self.play_btn)
        self.copy_btn = QPushButton("Copy to Gotek stick")
        self.copy_btn.setFont(ui_font(13, QFont.Weight.DemiBold))
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.setToolTip("Copy this disk to a USB stick for a Gotek drive (Ctrl+G)")
        self.copy_btn.clicked.connect(lambda: on_copy and self.item_id and on_copy(
            list(self.item.members) if self.item is not None and self.item.members else [self.item_id]))
        buttons.addWidget(self.copy_btn)
        self.recheck_btn = QPushButton("Recheck")
        self.recheck_btn.setFont(ui_font(13, QFont.Weight.DemiBold))
        self.recheck_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recheck_btn.setToolTip(RECHECK_TIP)
        self.recheck_btn.clicked.connect(lambda: self.on_recheck and self.on_recheck())
        buttons.addWidget(self.recheck_btn)
        # Top to bottom: its picture (first, so it is seen without scrolling), what it is, what you
        # can do with it, what needs attention (and other notes), what the game is about, then the
        # facts, its tunes and its contents.
        v.insertWidget(0, self.picture)
        v.insertWidget(1, self.pic_caption)
        v.insertLayout(3, buttons)
        v.insertLayout(4, self.notes)
        v.insertWidget(5, self.about_box)
        v.insertLayout(6, grid)
        v.addStretch(1)
        scroll = SteadyScrollArea()
        scroll.setObjectName("detailsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        self.stack.addWidget(scroll)
        self.page = scroll
        # Games › By game: a game, rather than the disk it is on
        self.game_card = GameCard()
        gscroll = SteadyScrollArea()
        gscroll.setObjectName("detailsScroll")
        gscroll.setWidgetResizable(True)
        gscroll.setFrameShape(QFrame.Shape.NoFrame)
        gscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        gscroll.setWidget(self.game_card)
        self.stack.addWidget(gscroll)
        self.game_page = gscroll
        self.app_card = AppCard()
        ascroll = SteadyScrollArea()
        ascroll.setObjectName("detailsScroll")
        ascroll.setWidgetResizable(True)
        ascroll.setFrameShape(QFrame.Shape.NoFrame)
        ascroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ascroll.setWidget(self.app_card)
        self.stack.addWidget(ascroll)
        self.app_page = ascroll

    def show_app(self, g, on_play, on_show, icon=""):
        """Utilities › By application: the chosen application, and each copy of it."""
        self.app_card.show_app(g, on_play, on_show, icon)
        self.stack.setCurrentWidget(self.app_page)

    def show_game(self, g, picture, on_play, on_show):
        """Games › By game: the chosen game, its picture and details, and each copy to play."""
        self.game_card.show_game(g, picture, on_play, on_show)
        self.stack.setCurrentWidget(self.game_page)

    # -------------------------------------------------------------- filling
    def clear(self):
        self.source = None
        self.item_id = None
        self.stack.setCurrentWidget(self.placeholder)

    def _descendants(self, mid):
        out, todo = [], [mid]
        while todo:
            rows = self.cat.db.execute(
                f"SELECT * FROM media WHERE parent_id IN ({','.join('?' * len(todo))}) ORDER BY id",
                todo).fetchall()
            out += rows
            todo = [r["id"] for r in rows]
        return out

    def _playable_version(self, item):
        """Another version or copy of this disk that has a real floppy image in it, or None."""
        others = list(item.other_versions) + ([item.version_of] if item.version_of else []) + \
            list(item.spares) + ([item.spare_of] if item.spare_of else [])
        for oid in others:
            rows = [self.cat.media_by_id(oid)] + self._descendants(oid)
            if any(r is not None and r["kind"] in gotek.FLOPPY_KINDS and r["status"] != "empty"
                   and r["size"] for r in rows):
                return oid
        return None

    def _cover_note(self, item, m):
        """What is known about a coverdisk: its magazine, issue and disk, and how sure that is."""
        cd = item.cover
        what = cd.magazine or "a magazine"
        if cd.issue:
            what += f" issue {cd.issue.lstrip('0') or cd.issue}"
        if cd.date:
            what += f" ({cd.date})"
        disk = ""
        if cd.disk and cd.of and cd.of != "1":
            disk = f", disk {cd.disk} of {cd.of}"
        if cd.label and cd.how != "made":
            disk += f" — {_esc(cd.label)}"
        tosec = f"<br>TOSEC's name for it: {_esc(cd.tosec_name)}" if cd.tosec_name else ""
        empty = m["status"] == "empty" or not m["size"]
        if cd.how == "checksum":
            self._add_note(Note(
                "accent", "ok", f"<b>Coverdisk from {_esc(what)}{disk}.</b> Its checksum matches TOSEC's "
                f"list of coverdisks exactly, so this is a known good copy.{tosec}"))
        elif cd.how == "name" and empty:
            self._add_note(Note(
                "warn", "warning", f"<b>Coverdisk from {_esc(what)}{disk}</b> — recognised by its name, "
                "but this file is empty (0 bytes): the disk's data is missing, so it can't be checked "
                f"or played. TOSEC lists the disk, so a good copy exists.{tosec}"))
        elif cd.how == "name":
            ambiguous = "" if cd.tosec_name else (" The file name doesn't say which of the issue's disks "
                                                   "it is.")
            self._add_note(Note(
                "neutral", "magazine", f"<b>Coverdisk from {_esc(what)}{disk}</b> — recognised by its "
                "name. Its checksum isn't the one in TOSEC's list, so it is a different copy of the "
                "disk, or one that has been changed (written to, or saved with a game's progress)."
                f"{ambiguous}{tosec}"))
        elif cd.how == "made":
            self._add_note(Note(
                "neutral", "magazine", f"<b>Made from the coverdisk of {_esc(what)}.</b> It is in a folder "
                "beside the issue's disks, so it was probably made by one of them (an installer or a "
                "“create disks” program). TOSEC doesn't list disks like this."
                + (" This file is empty (0 bytes)." if empty else "")))
        else:
            hint = ("" if identify.have_tosec() else " <b>Tools › Identify disks online…</b> downloads "
                    "TOSEC's lists, to check its issue and disk.")
            self._add_note(Note(
                "neutral", "magazine", f"<b>Coverdisk</b>{' from ' + _esc(what) if cd.magazine else ''}, "
                f"going by its folder. TOSEC's list of coverdisks doesn't have this one.{hint}"))

    def _add_note(self, note, prio=None):
        """Add a note. Problems come first, then what can be done about them, then warnings,
        then everything else (in the order added)."""
        if prio is None:
            prio = {"note_problem": 0, "note_warn": 2}.get(note.objectName(), 3)
        self.note_list.append((prio, len(self.note_list), note))
        self.notes.addWidget(note)

    def _order_notes(self):
        for _, _, w in self.note_list:
            self.notes.removeWidget(w)
        for _, _, w in sorted(self.note_list, key=lambda x: x[:2]):
            self.notes.addWidget(w)

    def _layout_facts(self):
        """Two columns of the facts that apply, with no gaps for the ones that don't."""
        shown = [n for n in self.FACTS if not self.fact_cells[n].isHidden()]
        for n in self.FACTS:
            self.grid.removeWidget(self.fact_cells[n])
        for i, n in enumerate(shown):
            self.grid.addWidget(self.fact_cells[n], i // 2, i % 2)

    def _set_fact(self, name, text, ico=None, color=None):
        self.fact_cells[name].setVisible(bool(text) and text != "—")
        pic, val = self.facts[name]
        val.setText(_breakable(text))
        val.setStyleSheet(f"QLabel {{ color: {color.name()}; }}" + TIP_STYLE if color else "")
        if ico:
            pic.setPixmap(icon(ico, 16))
            pic.show()
        else:
            pic.hide()

    def _disk_files(self, media_id):
        """{path: sha1} of the files on an item's disk (the one disk inside an archive)."""
        kids = self.cat.db.execute("SELECT id, kind FROM media WHERE parent_id=?", (media_id,)).fetchall()
        mid = kids[0]["id"] if len(kids) == 1 and kids[0]["kind"] in DISK_KINDS else media_id
        # AmigaDOS names ignore case: S/Startup-Sequence and S/startup-sequence are one file.
        return {f["path"].lower(): (f["path"], f["sha1"]) for f in self.cat.db.execute(
            "SELECT path, sha1 FROM files WHERE media_id=? AND is_dir=0", (mid,))}

    def _difference(self, a, b):
        """How disk b's files differ from disk a's, in a few words."""
        fa, fb = self._disk_files(a), self._disk_files(b)
        if not fa and not fb:
            return "no files to compare"
        if {k: v[1] for k, v in fa.items()} == {k: v[1] for k, v in fb.items()}:
            return "same files"
        changed = sorted(fb[p][0] for p in fa.keys() & fb.keys() if fa[p][1] != fb[p][1])
        extra = sorted(fb[p][0] for p in fb.keys() - fa.keys())
        gone = sorted(fa[p][0] for p in fa.keys() - fb.keys())
        bits = []
        if changed:
            bits.append("changed " + ", ".join(changed[:3]) + (f" +{len(changed) - 3}" if len(changed) > 3 else ""))
        if extra:
            bits.append("extra " + ", ".join(extra[:3]) + (f" +{len(extra) - 3}" if len(extra) > 3 else ""))
        if gone:
            bits.append("without " + ", ".join(gone[:3]) + (f" +{len(gone) - 3}" if len(gone) > 3 else ""))
        return "files differ: " + "; ".join(bits)

    def _versions_note(self, item):
        """Versions of one disk: which is shown, what the others are, how they differ."""
        acc = C["accent"].name()

        def what(path):
            t = vers.tags(path)
            return "; ".join(_esc(vers.describe(x)) for x in t) if t else "the standard version, no tags"

        def link(row):
            return f"<a href='{row['number']}' style='color:{acc}'>#{row['number']:04d}</a>"

        if item.version_of:
            shown = self.cat.media_by_id(item.version_of)
            if shown is None:
                return Note("neutral", None, "")
            return Note(
                "neutral", "duplicate",
                f"<b>Another version of {link(shown)}</b> — TurboCAT shows that one and hides this one "
                f"while grouping is on. Nothing is deleted. "
                f"<a href='version:{item.id}' style='color:{acc}'>Show this one instead</a>",
                [f"This one: {what(item.path)}"],
                on_link=self._note_link,
                tip=f"#{shown['number']:04d}: {os.path.basename(shown['source'])}\n"
                    f"How this one differs: {self._difference(shown['id'], item.id)}")
        lines, tips = [], []
        for vid in item.other_versions[:8]:
            r = self.cat.media_by_id(vid)
            if r is None:
                continue
            lines.append(f"{link(r)} {what(r['source'])} · "
                         f"<a href='version:{vid}' style='color:{acc}'>show this one instead</a>")
            tips.append(f"#{r['number']:04d} {os.path.basename(r['source'])}\n"
                        f"    differs: {self._difference(item.id, vid)}")
        more = f"<br>and {len(item.other_versions) - 8} more" if len(item.other_versions) > 8 else ""
        return Note(
            "accent", "duplicate",
            f"<b>{item.versions} versions of this disk</b> — this is the one shown; the others are "
            f"hidden while grouping is on. Nothing is deleted.<br>" + "<br>".join(lines) + more,
            on_link=self._note_link, tip="How the others differ from this one:\n"
                                         + "\n".join(tips))

    def _set_note(self, item):
        """A disk set: its disks in order, with gaps, problems and other versions."""
        ds, acc = item.dset, C["accent"].name()
        tone = {"ok": "accent", "warn": "warn", "problem": "problem"}[item.set_tone]
        folders = {os.path.dirname(it.path) for _, it, _ in ds.disks}
        home = os.path.expanduser("~")

        def link(it):
            where = (f" <span style='color:{C['ink-muted'].name()}'>in "
                     f"{_esc(os.path.dirname(it.path).replace(home, '~'))}</span>") if len(folders) > 1 else ""
            bad = " — <b>has problems</b>" if it.status == "error" else ""
            rest = it.file[len(ds.key):].strip() if it.file.startswith(ds.key) else it.file
            return (f"<a href='{it.number}' style='color:{acc}'>#{it.number:04d}</a> "
                    f"{_esc(rest)}{bad}{where}")

        have = {n: (it, others) for n, it, others in ds.disks}
        lines = []
        for n in range(1, ds.expected + 1):
            if n in have:
                it, others = have[n]
                line = f"Disk {n}: {link(it)}"
                if others:
                    line += f"<br>&nbsp;&nbsp;&nbsp;other version{'s' if len(others) > 1 else ''}: " + \
                            ", ".join(link(o) for o in others[:3])
            else:
                line = f"Disk {n}: <b>missing</b>"
            lines.append(line)
        if ds.complete:
            head = f"<b>Complete set of {ds.expected} disks.</b> Play starts them all, disk 1 first."
        else:
            need = ds.missing + ds.problem_disks
            head = (f"<b>Incomplete set:</b> {len(ds.disks)} of {ds.expected} disks here"
                    + (f", needs disk{'s' if len(need) > 1 else ''} {', '.join(map(str, sorted(need)))}"
                       if need else "") + ".")
        flags = "".join(f"<br><i>{_esc(_cap(f))}</i>" for f in ds.flags)
        button = None
        if not ds.complete:
            win = self.window()
            button = ("Add missing ADF(s)…",
                      lambda: win.add_missing_disks(item) if hasattr(win, "add_missing_disks") else None)
        return Note(tone, "disk", f"{head}{flags}<br>" + "<br>".join(lines), on_link=self._note_link,
                    button=button)

    def _note_link(self, href):
        """Links in notes: an item number to jump to, or keep:<id> to keep that copy."""
        if href.startswith("keep:"):
            m = self.cat.media_by_id(int(href[5:]))
            if m is not None and self.on_keep:
                self.on_keep(m)
        elif href.startswith("version:"):
            m = self.cat.media_by_id(int(href[8:]))
            if m is not None and self.on_version:
                self.on_version(m)
        else:
            self.on_select_number(int(href))

    def _partly_repaired_note(self, item):
        """A damaged disk with a repaired copy that is still missing files."""
        copy = self.cat.media_by_id(item.repaired_copy)
        if copy is None:
            return
        made = repair.log_for(copy["sha1"] or "")
        back = [f for f, src in made if src]
        still = [f for f, src in made if not src]
        self._add_note(prio=1, note=Note(
            "neutral", "tool",
            f"<b>Partly repaired</b> — <a href='{copy['number']}'>#{copy['number']:04d}</a> has "
            f"{len(back)} of {len(back) + len(still)} damaged files back. Still missing:",
            [_esc(x) for x in still],
            on_link=lambda h: self.on_select_number(int(h)),
            tip=repair.FINISH_IT))

    def _not_fixable_note(self, item, m, kids, bad):
        """Whether the collection can fix a damaged disk with no good copy: the short answer, and
        the reason on hover."""
        win = self.window()
        everything = getattr(win, "all_items", [])
        reasons = explain.why_not_fixable(item, everything)
        found = explain.found_elsewhere(self.cat, bad, [m["id"]] + [k["id"] for k in kids])
        if bad and found:
            missing = [p for p in bad if p not in found]
            head = ("<b>Could be rebuilt</b> — every damaged file is on your other disks"
                    if not missing else
                    f"<b>Partly rebuildable</b> — {len(found)} of {len(bad)} damaged files "
                    f"{'is' if len(found) == 1 else 'are'} on your other disks")
            lines = [f"{os.path.basename(p)}: on #{', #'.join(f'{n:04d}' for n in nums[:3])}"
                     for p, nums in found.items()]
            mid = m["id"]
            self._add_note(prio=1, note=Note(
                "neutral", "tool", head, [_esc(x) for x in lines],
                tip="\n".join(reasons + ([
                    "Not on your other disks: " + ", ".join(os.path.basename(p) for p in missing) + "."]
                    if missing else []) + [
                    "Make repaired copy… shows exactly what TurboCAT would do, and asks first. "
                    "Your original is never changed."]),
                button=("Make repaired copy…",
                        lambda: win.make_repaired_copy(mid) if hasattr(win, "make_repaired_copy") else None)))
            return
        tip = reasons + ([("The damaged file isn't" if len(bad) == 1 else "None of the damaged files are")
                          + " on any of your other disks either."] if bad else [])
        tip.append("To fix it, get a clean copy of the disk (for free disks, from a PD archive such as "
                   "Aminet).")
        self._add_note(prio=1, note=Note("neutral", None, "<b>Can't be fixed from your collection</b> "
                                  "— hover for why", tip="\n".join(tip)))

    ABOUT_LONGEST = 700          # characters of Wikipedia's summary shown (cut at a sentence)

    def _show_about(self, item):
        """ABOUT THIS GAME: what Wikidata and Wikipedia say about it, when it was found there.
        Before the user has agreed to look things up, a game gets a link offering to."""
        kind = "utility" if item.utility and not item.game else "game"
        self.about_label.setText(f"ABOUT THIS {kind.upper()}")
        qid = item.about or gameinfo.qid_for(self.cat, item.key)    # found since the list was read
        f = gameinfo.facts(self.cat, qid) if qid else None
        if f is None:
            if item.game and not item.members and not self.cat.get_meta(gameinfo.CONSENT, False) \
                    and self.on_info:
                self.about_text.setText(
                    f"<a href='#info'>Find out about this {kind} online…</a> Its genre, who made it, "
                    "when it came out and what it is about, from Wikidata and Wikipedia.")
                self.about_box.show()
            else:
                self.about_box.hide()
            return
        muted = C["ink-muted"].name()
        html = []
        summary = f["summary"]
        if len(summary) > self.ABOUT_LONGEST:
            cut = summary.rfind(". ", 0, self.ABOUT_LONGEST)
            summary = summary[:cut + 1] if cut > 200 else summary[:self.ABOUT_LONGEST].rstrip() + "…"
        if summary:
            html.append(f"<p style='margin:0 0 6px 0'>{_esc(summary)}</p>")
        elif f["what"]:
            html.append(f"<p style='margin:0 0 6px 0'>{_esc(_cap(f['what']))}.</p>")
        rows = [("Genre", ", ".join(f["genres"])), ("Made by", ", ".join(f["developers"])),
                ("Published by", ", ".join(f["publishers"])),
                ("First released", str(f["year"]) if f["year"] else ""),
                ("Players", ", ".join(f["players"]))]
        html.append("<br>".join(f"<span style='color:{muted}'>{_esc(k)}:</span> {_esc(val)}"
                                for k, val in rows if val))
        links = " · ".join(f"<a href='{_esc(url)}'>{_esc(name)}</a>" for name, url in f["links"])
        source = "Wikidata and Wikipedia (CC BY-SA)" if f["summary"] else "Wikidata"
        html.append(f"<p style='margin:6px 0 0 0'>{links}<br><span style='color:{muted}'>"
                    f"From {source}, found by its name, {_esc(f['title'])}.</span></p>")
        self.about_text.setText("".join(html))
        self.about_box.show()

    def show_item(self, item):
        m = self.cat.media_by_id(item.id)
        if m is None:
            self.clear()
            return
        kids = self._descendants(m["id"])
        kind = m["kind"] or ""
        self.source = m["source"]
        self.item_id = m["id"]
        self.item = item
        self._show_about(item)
        self.fav_btn.setIcon(QIcon(icon("star" if item.favourite else "star-off", 16)))
        self.fav_btn.setText("Favourite" if item.favourite else "Add to favourites")
        floppy = any(r["kind"] in gotek.FLOPPY_KINDS and r["status"] != "empty" for r in [m] + kids)
        self.copy_btn.setVisible(floppy and not m["whd_name"])
        ipf = item.game and bool(self.cat.db.execute(
            "SELECT 1 FROM files WHERE media_id=? AND lower(path) LIKE '%.ipf' LIMIT 1", (m["id"],)).fetchone())
        playable = floppy or ipf or (bool(m["whd_name"]) and kind == "lha") \
            or (kind in emulator.HDF_KINDS and m["status"] not in ("empty", "error"))
        self.play_ids = list(item.members) if item.members else [m["id"]]
        play_text, play_tip, play_on = "Play in emulator", PLAY_TIP, True
        if not playable and item.cover is not None:
            # An empty copy of a coverdisk: play another copy of the same disk if there is a good one.
            other = self._playable_version(item)
            if other:
                self.play_ids, playable = [other], True
                play_text = "Play a good copy"
                play_tip = (f"This file is empty; #{self.cat.media_by_id(other)['number']:04d} is a good "
                            "copy of the same disk, and Play starts that one")
            elif m["status"] == "empty" or not m["size"]:
                playable, play_on = True, False
                play_tip = ("This file is empty (0 bytes), so there is no disk to play, and no other copy "
                            "of it is catalogued")
        self.play_btn.setText(play_text)
        self.play_btn.setToolTip(play_tip)
        self.play_btn.setEnabled(play_on)
        self.play_btn.setVisible(playable)
        # An archive holding one disk image is described by that disk.
        d = m
        direct = [k for k in kids if k["parent_id"] == m["id"]]
        if kind in ARCHIVE_KINDS and not m["whd_name"] and len(direct) == 1 \
                and direct[0]["kind"] in DISK_KINDS:
            d = direct[0]
        info = _j(d["info"], {})

        own = thumb(item.thumb_icon, 64, 64, upscale=False) if item.thumb_icon else None
        self.big_icon.setPixmap(own if own is not None else icon(item.icon, 64))
        self.big_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._show_picture(item)
        what = KIND_NAME.get(kind, kind.upper())
        if d is not m:
            what = f"{KIND_NAME.get(d['kind'], d['kind'].upper())} in a {KIND_NAME.get(kind, kind)}"
        if m["whd_name"]:
            what = "WHDLoad game · " + what
        self.kicker.setText(f"#{item.number:04d} · {what}")
        name = _title_line(item) if not item.members else item.title
        self.title.setText(name)
        self.title.setFont(ui_font(24, QFont.Weight.Bold))
        self.title.setToolTip("")
        bits = [] if item.members else name_parts(_shown_name(item))[1]
        self.path.setText(_breakable((" · ".join(bits) + "\n" if bits else "") + m["source"]))
        on_disk = (item.title or "").strip()
        same = re.sub(r"[^a-z0-9]", "", on_disk.lower()) == re.sub(r"[^a-z0-9]", "", name.lower())
        self._set_fact("Name on the disk", "" if same or item.members else on_disk)
        self.facts["Name on the disk"][1].setFont(ui_font(13, QFont.Weight.DemiBold, italic=item.from_text))
        self.fact_cells["Name on the disk"].setToolTip(
            "Text found on the disk, which has no name of its own" if item.from_text else
            "The disk's own name (its volume name), as an Amiga shows it")

        self._set_fact("Where I keep it", item.place)

        # Facts
        non_dos = "non-DOS" in str(info.get("format", ""))
        if d["status"] == "empty":
            fs = "None (no data)"
        elif non_dos:
            fs = _cap(info["format"]) + (f", {DENSITY[info['density']]}"
                                          if info.get("density") in DENSITY else "")
        elif d["fs"]:
            fs = d["fs"] + (f", {DENSITY[info['density']]}" if info.get("density") in DENSITY else "")
        elif info.get("format"):
            fs = _cap(info["format"])
        elif kind in ("lha", "lzx", "zip"):
            fs = "—"                     # the line above already says it's an archive
        elif kind == "folder":
            fs = "Folder on this computer"
        else:
            fs = "—"
        self._set_fact("Filesystem", fs)
        self._set_fact("Bootblock", _cap(d["boot_kind"] or "") or "—")

        # For a one-disk archive, count the disk's files, not the archive's single entry.
        others = [k for k in kids if k["id"] != d["id"]]
        n_files = (d["file_count"] or 0) + sum(k["file_count"] or 0 for k in others)
        n_dirs = self.cat.db.execute(
            f"SELECT COUNT(*) FROM files WHERE is_dir=1 AND media_id IN "
            f"({','.join('?' * (len(others) + 1))})", [d["id"]] + [k["id"] for k in others]).fetchone()[0]
        bits = [f"{n_files:,} file{'s' if n_files != 1 else ''}"]
        if n_dirs:
            bits.append(f"{n_dirs:,} folder{'s' if n_dirs != 1 else ''}")
        if others:
            bits.append(f"{len(others)} archives or images inside" if len(others) > 1
                        else "1 archive or image inside")
        if not n_files and not others and (non_dos or d["status"] == "empty" or not d["fs"]):
            contents = "No AmigaDOS files" if d["status"] != "empty" else "Nothing"
        else:
            contents = ", ".join(bits)
        if kind == "kickstart":
            models = info.get("models") or []
            bits = [f"Version {info['kickstart']}" if info.get("kickstart") else "Version unknown"]
            if info.get("rom_size"):
                bits.append(info["rom_size"])
            if info.get("machine"):
                bits.append("made for the " + info["machine"])
            if models:
                bits.append("Play in emulator uses it for the " + " and ".join(models))
            contents = " · ".join(bits)
        self._set_fact("Contents", contents)

        kid_status = {k["status"] for k in kids}
        status = d["status"] if m["status"] == "ok" else m["status"]
        if status == "ok" and "error" in kid_status:
            status = "error"
        elif status == "ok" and "warning" in kid_status:
            status = "warning"
        word = {"ok": ("OK — no problems found", "ok", "ok"),
                "warning": ("Warning — see above", "warning", "warn"),
                "error": ("Problem — see above", "problem", "problem"),
                "empty": ("Empty — no disk data", None, "ink-soft")}.get(status, (status, None, "ink"))
        self._set_fact("Status", word[0], word[1], C[word[2]])
        self._set_fact("Size", _size(m["size"]))
        self._set_fact("Scanned", when(m["scanned_at"])
                       if m["scanned_at"] else "—")
        self._layout_facts()

        # Notes
        self.note_list = []
        while self.notes.count():
            w = self.notes.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        if item.members:
            self._add_note(self._set_note(item), prio=1)
        if d["status"] == "empty":
            if not d["size"]:
                self._add_note(prio=0, note=Note(
                    "neutral", None, "<b>Empty file</b> — 0 bytes, so there is no disk in it.",
                    ["The original data was probably lost when the file was copied or synced. "
                     "Look for another copy on an older computer, a backup drive or in your "
                     "cloud storage's version history."]))
            else:
                self._add_note(prio=0, note=Note(
                    "neutral", None, "<b>Blank disk</b> — every track is empty (all zeros).",
                    ["Either nothing was ever written to this disk, or the data was lost when "
                     "the image was made or copied."]))
        acc = C['accent'].name()

        def where(r):
            """#0045 Mods_B1.DMS, and the folder it is in."""
            num = self.cat.top_number(r)
            name = os.path.basename(self.cat.label(r).split(" > ", 1)[0])
            if r["parent_id"]:
                name += " › " + r["inner_path"]
            return f"<a href='{num}' style='color:{acc}'>#{num:04d} {_esc(name)}</a>"

        def folder(r):
            return _esc(os.path.dirname(r["source"]).replace(os.path.expanduser("~"), "~"))

        if item.copies > 1 and item.spare_of:
            keep = self.cat.media_by_id(item.spare_of)
            if keep is not None:
                self._add_note(Note(
                    "neutral", "duplicate",
                    f"<b>Spare copy</b> of {where(keep)}, in {folder(keep)}. They are the same disk, "
                    f"so TurboCAT shows that copy and hides this one. Nothing is deleted: this file "
                    f"stays where it is.<br><a href='keep:{item.id}' style='color:{acc}'>"
                    f"Keep this copy instead</a>", on_link=self._note_link))
        elif item.copies > 1:
            rows = [r for r in (self.cat.media_by_id(i) for i in item.spares) if r is not None]
            spares = "<br>".join(f"{where(r)} in {folder(r)} · <a href='keep:{r['id']}' "
                                 f"style='color:{acc}'>keep that one instead</a>" for r in rows[:6])
            more = f"<br>and {len(rows) - 6} more" if len(rows) > 6 else ""
            self._add_note(Note(
                "accent", "duplicate",
                f"<b>{item.copies} copies of this disk.</b> TurboCAT shows this one and hides the "
                f"spare{'s' if len(rows) != 1 else ''} (nothing is deleted):<br>{spares}{more}",
                on_link=self._note_link))
        if item.versions > 1:
            self._add_note(self._versions_note(item))
        if item.shares:
            own = {m["id"]} | {k["id"] for k in kids}
            mine = {k["sha1"]: k for k in kids if k["sha1"] in item.shares}
            lines = []
            for sha, k in list(mine.items())[:3]:
                others = [r for r in self.cat.media_with_sha1(sha) if r["id"] not in own]
                if others:
                    lines.append(f"{_esc(k['inner_path'])} is also in " + ", ".join(where(r) for r in others[:3]))
            if lines:
                self._add_note(Note(
                    "neutral", "duplicate",
                    "<b>Shares files with other disks.</b> The same archive is on more than one "
                    "disk, but the disks themselves are different, so both are kept.<br>"
                    + "<br>".join(lines), on_link=self._note_link))
        if item.game and not m["whd_name"]:
            self._add_note(Note("neutral", "game", f"<b>Game</b> — {_esc(item.game)}"))
        if item.cover is not None and not item.members:
            self._cover_note(item, m)
        if item.tosec_name and item.identified_by == "named by you" and not item.members:
            self._add_note(Note(
                "accent", "ok",
                f"<b>Named by you</b>: {_esc(item.tosec_name)}."
                + ("" if not _renamed(item) else f" The file is still called {_esc(item.file)}.")
                + " Disk › Name this disk… (F2) changes the name.",
                tip="A name you gave this disk. It stays with the disk by its contents, even if the "
                    "file moves or is rescanned."))
        elif item.tosec_name and not item.members and not (item.cover and item.cover.how == "checksum"):
            same = not _renamed(item)
            self._add_note(Note(
                "accent", "ok",
                f"<b>Identified by its checksum</b> — it is in {_esc(item.identified_by)}."
                + ("" if same else
                   f" The file is called {_esc(item.file)}; Tools › Rename files to their proper "
                   "names… can rename it (it asks first)."),
                tip=f"TOSEC's name for it: {item.tosec_name}"))
        elif not item.members and item.cover is None and not identify.have_list() and \
                identify.GENERIC_FILE.match(os.path.splitext(item.file)[0].strip()):
            self._add_note(Note(
                "accent", None,
                f"<b>What is {_esc(item.file)}?</b> Its name doesn't say. TurboCAT can find a disk's "
                "proper name from its checksum: choose <b>Tools › Identify disks online…</b> (it asks "
                "before downloading the list of Amiga disks; your files aren't renamed)."
                + (f"<br>Possibly {_esc(item.name_guess)}, going by the folder it is in." if item.name_guess else "")))
        elif item.name_guess:
            self._add_note(Note(
                "neutral", None,
                f"<b>Possibly {_esc(item.name_guess)}</b> — a guess from the folder it is in; the file "
                f"name and the disk itself don't say. Tools › Identify disks online… can check it "
                "against the TOSEC list of Amiga disks."))
        if item.utility:
            self._add_note(Note("neutral", "tool", f"<b>Utility</b> — {_esc(item.utility)}"))
        if item.verified and item.verified[0] == "match" and item.status == "error":
            self._add_note(Note(
                "neutral", None, "<b>Same as the collection's copy</b> — hover for what that means",
                tip=f"This file is exactly the one listed in {item.verified[1]}.\nSo the damage "
                    "was already in the copy that collection holds: it didn't happen to yours."))
        elif item.verified and item.verified[0] == "match":
            self._add_note(Note(
                "accent", "ok", f"<b>Verified</b> — exactly the file listed in {_esc(item.verified[1])}: "
                "complete and undamaged."))
        elif item.verified:
            self._add_note(Note(
                "warn", "warning", f"<b>Doesn't match the collection list</b> — {_esc(item.verified[1])} "
                "lists a file of this name with different contents. This copy may be damaged, "
                "or a different version."))
        if not m["parent_id"] and not os.path.exists(m["source"]):
            self._add_note(Note(
                "warn", "warning", "<b>This file isn't there any more</b> — what is shown is from when it "
                "was last looked at.",
                [_breakable(m["source"]), "If it was moved or its folder renamed, a Rescan finds "
                 "it in its new place and takes this out; Recheck takes this out on its own."]), prio=0)
        if m["whd_name"]:
            lines = [x for x in (m["whd_copy"], m["whd_info"]) if x]
            self._add_note(Note("accent", "game", f"<b>WHDLoad game:</b> {_esc(m['whd_name'])}",
                                      lines))
        elif _j(m["info"], {}).get("whd_games", 0) > 1:
            hd = kind in emulator.HDF_KINDS
            self._add_note(Note("accent", "game", f"<b>{_j(m['info'], {})['whd_games']:,} WHDLoad games</b> "
                                f"on this {'hard disk' if hd else 'folder'}",
                                [("Play starts the whole disk, with its menu" if _j(m["info"], {}).get("ags_games")
                                  else "Play starts the whole disk") + "; double-click one of its games "
                                 "below to start just that one."] if hd else []))

        if item.repaired:
            made = repair.log_for(item.sha1)
            self._add_note(Note(
                "accent", "tool", "<b>Repaired copy, not an original dump</b> — made by TurboCAT. "
                "Hover for where its restored files came from.",
                tip="\n".join([f"{f}  from {src}" for f, src in made if src]
                               or ["(not in TurboCAT's repair log)"])
                    + "\n\nThe disk also holds a Repaired-by-TurboCAT note, and each restored file "
                      "has a file note saying where it came from."))
            still = [f for f, src in made if not src]
            if still:
                self._add_note(Note(
                    "warn", "warning",
                    f"<b>Still missing {_n(len(still), 'file')}</b> — "
                    f"{'it isn' if len(still) == 1 else 'they aren'}'t anywhere in your collection. "
                    "Hover for how to fix it fully.",
                    [_esc(x) for x in still], tip=repair.FINISH_IT))

        def collect(field):
            out = []
            for r in [m] + kids:
                where = f"{r['inner_path']}: " if r["parent_id"] else ""
                out += [where + x for x in _j(r[field], [])]
            return out
        if m["status"] != "empty":
            problems = collect("problems")
            if problems:
                total = int(item.files.replace(",", "")) if item.files.replace(",", "").isdigit() else 0
                bad = explain.damaged_paths(problems)
                self._add_note(Note(
                    "problem", "problem", f"<b>{_esc(explain.summary(problems, total))}</b>",
                    [_esc(p) for p in bad],
                    tip="What TurboCAT found:\n" + "\n".join(x[:200] for x in problems[:25])
                        + (f"\n… and {len(problems) - 25} more" if len(problems) > 25 else "")))
                if item.repaired_copy and not item.good_copy:
                    self._partly_repaired_note(item)
                full = item.rebuild and item.rebuild[0] == item.rebuild[1]
                if (not item.good_copy and not item.fixable and m["status"] != "empty"
                        and (not item.repaired_copy or full)):
                    self._not_fixable_note(item, m, kids, bad)
        good = self.cat.media_by_id(item.good_copy) if item.good_copy else None
        if good is not None:
            name = os.path.basename(good["source"].rstrip("/"))
            what = [vers.describe(t) for t in vers.tags(name)]
            fixed = (good["sha1"] or "") in repair.repaired_sha1s() or any(
                (k["sha1"] or "") in repair.repaired_sha1s() for k in self._descendants(good["id"]))
            self._add_note(prio=1, note=Note(
                "accent", "ok",
                (f"<b>You have a repaired copy</b> — <a href='{good['number']}'>#{good['number']:04d}</a>, "
                 "made by TurboCAT from this disk and files on your other disks. It isn't an original dump."
                 if fixed else
                 f"<b>Empty file, but you have a working copy</b> — "
                 f"<a href='{good['number']}'>#{good['number']:04d}</a> is the same disk, and it reads "
                 "fully. Nothing is lost; this empty file can be deleted."
                 if item.status == "empty" else
                 f"<b>You have a good copy</b> — <a href='{good['number']}'>#{good['number']:04d}</a> "
                 "is another version of this disk, and it reads fully. Nothing is lost."),
                [_esc(name)] + ([f"That version: {_esc(', '.join(what))}"]
                                if what and item.status != "empty" else []),
                on_link=lambda h: self.on_select_number(int(h))))
        warnings = collect("warnings")
        fs_issues = [w for w in warnings if FS_ISSUE in w]
        warnings = [w for w in warnings if FS_ISSUE not in w]
        if warnings:
            self._add_note(Note("warn", "warning", "<b>Warning</b>", warnings))
        for prog, pkg, here in readers.local_fixes(collect("problems") + collect("warnings")):
            if here:
                self._add_note(prio=1, note=Note(
                    "accent", "tool", "<b>Can be fixed now</b> — "
                    f"{_esc(prog)} has been installed since this was read. Disk › Recheck "
                    "(Shift+F5) reads it again; so will the next scan of its folder."))
            else:
                self._add_note(prio=1, note=Note(
                    "accent", "tool", "<b>Can be fixed on this computer</b> — "
                    f"install {_esc(pkg)}, then scan this folder again and TurboCAT will read "
                    "it properly. Help › Check setup shows how to install it."))
        if fs_issues:
            n = len(fs_issues)
            win = self.window()
            mid = m["id"]
            copy = self.cat.media_by_id(item.repaired_copy) if item.repaired_copy else None
            tip = ("What TurboCAT found in the disk's index (its directory):\n"
                   + "\n".join(w.split(FS_ISSUE, 1)[1] for w in fs_issues[:20])
                   + "\n\nEvery file still reads, so nothing is lost. On an Amiga the disk may not "
                     "find a file, or may say it is corrupt if something is saved to it. A tidied copy "
                     "has the same files in a fresh, correct index; your original isn't changed.")
            # On a drive or in an archive the errors are on disks inside it: say which, and
            # which one the button tidies ("DesertDream Disk.2", not "the disk").
            head = f"<b>The disk's index has {n} small error{'s' if n != 1 else ''}</b>"
            inner = sorted({w.split(": ", 1)[0] for w in fs_issues
                            if not w.startswith(FS_ISSUE) and FS_ISSUE in w.split(": ", 1)[1]})
            if inner and not any(w.startswith(FS_ISSUE) for w in fs_issues):
                untidy = repair.untidy_disk(self.cat, mid)
                first = untidy["inner_path"] if untidy is not None and untidy["inner_path"] in inner \
                    else inner[0]
                k = sum(1 for w in fs_issues if w.startswith(first + ": "))
                where = "on this drive" if m["kind"] == "hdf" else "in this archive"
                head = (f"<b>{_esc(repair.inner_disk_name(m, first))}, a disk {where}, has {k} small "
                        f"error{'s' if k != 1 else ''} in its index</b>")
                if len(inner) > 1:
                    head += (f" ({len(inner) - 1} other disk{'s' if len(inner) > 2 else ''} here "
                             f"{'have' if len(inner) > 2 else 'has'} them too)")
            self._add_note(Note(
                "warn", "warning",
                head + " — every file "
                "still reads" + (f". Tidied copy: <a href='{copy['number']}'>#{copy['number']:04d}</a>"
                                 if copy is not None else ""),
                on_link=lambda h: self.on_select_number(int(h)), tip=tip,
                button=None if copy is not None else (
                    "Make a tidied copy…",
                    lambda: win.make_tidied_copy(mid) if hasattr(win, "make_tidied_copy") else None)))
        notes = []
        for r in [m] + kids:
            ri = _j(r["info"], {})
            notes += ri.get("notes", []) + ([ri["note"]] if ri.get("note") else [])
        if notes:
            self._add_note(Note("neutral", None, "<b>Notes</b>", [_cap(x) for x in notes]))

        self._order_notes()

        self._show_map(d)

        # Contents tree, or the disk's readable text when it has no files
        self.tree.clear()
        self._tree_job = None
        total = self._fill_tree(d, others)
        if total:
            self.contents_label.setText("CONTENTS")
            if total <= 300:
                self._expand_all_rows()
        else:
            texts = _j(d["text"], [])
            for t in texts[:200]:
                it = QTreeWidgetItem([t])
                self.tree.addTopLevelItem(it)
                it.setFirstColumnSpanned(True)
            self.contents_label.setText("TEXT FOUND ON THE DISK" if texts else "CONTENTS")
            if not texts and m["status"] != "empty" and m["kind"] != "kickstart":
                it = QTreeWidgetItem(["Nothing to list."])
                it.setForeground(0, C["ink-muted"])
                self.tree.addTopLevelItem(it)
        self._fill_tunes(item)
        self._fill_games(m)
        has_list = self.tree.topLevelItemCount() > 0
        self.contents_label.setVisible(has_list)
        self.tree.setVisible(has_list)
        self._fit_tree()
        self.stack.setCurrentWidget(self.page)
        self.page.verticalScrollBar().setValue(0)

    def _show_map(self, d):
        """The disk map, for a floppy (the item itself, or the one disk in its archive)."""
        show = d is not None and d["kind"] in ("adf", "adz", "dms") and d["status"] != "empty"
        m = None
        if show:
            key = d["sha1"] or f"id:{d['id']}"
            m = self._maps.get(key)
            if m is None:
                try:
                    adf = gotek.adf_bytes(self.cat, d["id"])
                    m = diskmap.build(adf, explain.damaged_paths(_j(d["problems"], [])))
                    if len(self._maps) > 200:
                        self._maps.clear()
                    self._maps[key] = m
                except Exception:
                    m = None
        for wdg in (self.map_label.parentWidget(), self.map_view, self.map_legend):
            wdg.setVisible(m is not None)
        if m is None:
            return
        self.map_view.set_map(m)
        counts = m.counts()
        bits = [f"<span style='color:{MAP_COLOURS[k]}'>■</span>&nbsp;{_esc(label.split(' (')[0])} "
                f"{counts[k]:,}" for k, label in diskmap.KINDS if counts.get(k)]
        self.map_legend.setText(" &nbsp; ".join(bits))

    def _fill_tunes(self, item):
        self.tunes.clear()
        self.tune_rows = self.cat.db.execute(
            "SELECT * FROM music WHERE key=? ORDER BY rowid", (item.key,)).fetchall() if item.music and item.type != "HDF" else []     # (a hard disk's: _fill_games)
        for i, r in enumerate(self.tune_rows):
            name = r["file"].rsplit("/", 1)[-1]
            title = r["title"] or re.sub(r"^(mod|med|xm|s3m)\.", "", name, flags=re.I)
            ok = r["fmt"] in music.PLAYABLE
            where = f"{r['fmt']}" + (f" · in {name}" if r["length"] else "")
            it = QTreeWidgetItem([title, where])
            it.setData(0, Qt.ItemDataRole.UserRole, i)
            it.setIcon(0, QIcon(icon("music", 16)))
            it.setForeground(1, C["ink-muted"])
            it.setToolTip(0, r["shown"] + ("" if ok else f"\n{r['fmt']} tunes can't be played yet"))
            if not ok:
                it.setDisabled(True)
            self.tunes.addTopLevelItem(it)
        n = len(self.tune_rows)
        self.music_label.setText(f"MUSIC · {n} MODULE{'S' if n != 1 else ''} · DOUBLE-CLICK TO PLAY")
        self.music_label.setVisible(bool(n))
        self.tunes.setVisible(bool(n))
        if n:
            row_h = max(self.tunes.sizeHintForRow(0), 22)
            self.tunes.setFixedHeight(min(n, 10) * row_h + 10)
            self.tunes.setCurrentItem(self.tunes.topLevelItem(0))

    def _fill_games(self, m):
        """The games a hard disk's AGS2 menu offers. An image catalogued before the lists were kept
        has its list read once, in the background."""
        mid = m["id"]
        games = self.cat.disk_games(mid) if not m["parent_id"] else []
        reading = False
        if games is None:
            job = ags.unread(self.cat, mid)
            games = self.cat.disk_games(mid) or []
            if job and self.games_reader is None:
                self.games_reader = DiskGamesReader(mid, job)
                self.games_reader.done.connect(self._games_read)
                self.games_reader.start()
            reading = bool(job)
        if not m["parent_id"] and m["kind"] in emulator.HDF_KINDS and not reading:
            games = games + ags.whd_folders(self.cat, mid, games)
        games = [dict(g, mid=mid, source=m["source"]) for g in games]
        if m["kind"] == "hdf" and not m["parent_id"]:
            games += sorted((DiskGamesModel.module(r, mid, m["source"]) for r in self.cat.db.execute(
                "SELECT * FROM music WHERE key=? ORDER BY rowid", (pictures.item_key(m),))),
                key=lambda g: g["title"].lower())
        new_disk = mid != self.games_mid
        self.games_mid = mid
        self._fill_kinds(games, keep=not new_disk)
        if new_disk:
            self.games_filter.clear()
            self.games_favs.setChecked(False)
        at = self.games.verticalScrollBar().value() if not new_disk else 0
        self.show_game_picture(None)
        self.games_model.starred = favs.load(self.cat)
        self.games_model.set_games(games)
        n = len(games)
        kinds = {g["kind"] for g in games}
        word = ("WHDLOAD GAMES" if kinds == {"WHDLoad"} else "GAMES" if kinds <= {"Game", "WHDLoad"}
                else "MUSIC" if kinds == {"Module"} else "GAMES, DEMOS AND MUSIC" if "Module" in kinds
                else "GAMES AND DEMOS")
        self.games_label.setText(f"{word} ON THIS DISK · {n:,} · DOUBLE-CLICK TO PLAY" if n
                                 else "GAMES ON THIS DISK")
        self.games_note.setText("Reading the list of games from the disk…" if reading else "")
        for w in (self.games_label, self.games_note):
            w.setVisible(bool(n) or reading)
        for w in (self.games_filter, self.games, self.games_row):
            w.setVisible(bool(n))
        if n:
            row_h = max(self.games.sizeHintForRow(0), 22)
            self.games.setFixedHeight(min(n, 12) * row_h + 10)
            self._filter_games(self.games_filter.text())
            self.games.verticalScrollBar().setValue(at)

    def _fill_kinds(self, games, keep):
        """The chooser above the list: everything, or one kind of thing on the disk."""
        counts = {}
        for g in games:
            counts[g["kind"]] = counts.get(g["kind"], 0) + 1
        names = DiskGamesModel.CHOICES
        order = [k for k in names if k in counts] + sorted(k for k in counts if k not in names)
        was = self.games_kind.currentData() if keep else ""
        self.games_kind.blockSignals(True)
        self.games_kind.clear()
        self.games_kind.addItem(f"Everything ({len(games):,})", "")
        for k in order:
            self.games_kind.addItem(f"{names.get(k, k)} ({counts[k]:,})", k)
        self.games_kind.setCurrentIndex(max(0, self.games_kind.findData(was)))
        self.games_kind.blockSignals(False)
        self.games_kind.setEnabled(len(order) > 1)

    def _play_game(self, index):
        g = index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        if g is None or not self.games_mid:
            return
        if QGuiApplication.mouseButtons() != Qt.MouseButton.NoButton and on_star(self.games, index):
            return                   # two quick clicks on its star
        if g["kind"] == "Module":    # in TurboCAT's player, carrying on down the list
            shown = [self.games_proxy.index(i, 0).data(Qt.ItemDataRole.UserRole)
                     for i in range(self.games_proxy.rowCount())]
            rows = [x["row"] for x in shown if x["kind"] == "Module" and x["row"]["fmt"] in music.PLAYABLE]
            key = favs.tune_key(g["row"])
            at = next((i for i, r in enumerate(rows) if favs.tune_key(r) == key), None)
            if at is None:
                self.games_note.setText(f"{g['info']['format']} tunes can't be played yet")
                self.games_note.show()
            elif self.on_play_tunes:
                self.on_play_tunes(rows, at)
        elif self.on_play_game:
            self.on_play_game(self.games_mid, g)

    def _game_clicked(self, index):
        if index.column() == 0 and on_star(self.games, index):
            self.star_game(index.data(Qt.ItemDataRole.UserRole))

    def star_game(self, g=None):
        """Star or unstar an entry of a hard disk's list (the chosen one, if none is given)."""
        if g is None:
            idx = self.games.currentIndex()
            g = idx.data(Qt.ItemDataRole.UserRole) if idx.isValid() else None
        if g is None:
            return
        if g["kind"] == "Module":
            if self.on_star_tune:
                self.on_star_tune(g["row"])
            return
        key = DiskGamesModel.key(g)
        favs.set_favourite(self.cat, {key}, key not in favs.load(self.cat))
        self.show_stars()
        if self.on_stars:
            self.on_stars(g)

    def show_stars(self):
        """The list's stars, after one has changed."""
        self.games_model.set_starred(favs.load(self.cat))
        if self.games_favs.isChecked():
            self._filter_games(self.games_filter.text())

    def show_game_picture(self, g, at_top=False):
        """The screenshot the disk's menu has of this game, under the list (none: nothing), or
        at the top in place of the disk's own picture."""
        if self._game_at_top and self.item is not None:
            self._show_picture(self.item)
        self._game_at_top = at_top
        self._game_wanted = g if g is not None and g["picture"] else None
        if self._game_wanted is None:
            self._game_timer.stop()
            self.game_picture.hide()
        else:
            self._game_timer.start()

    def _read_game_picture(self):
        g = self._game_wanted
        if g is None:
            return
        key = (g["source"], g["picture"])
        if key not in self._game_pics:
            try:
                data = ags.read_image(g["source"], [g["picture"]])[g["picture"]]
                img = amigaimg.square_pixels(*amigaimg.decode_iff(data))
                self._game_pics[key] = pictures.picture_path(pictures._save_png(amigaimg.write_png(img)))
            except Exception:
                self._game_pics[key] = None
        path = self._game_pics[key]
        if self._game_at_top:
            if path:
                self.picture.set_picture(path)
                self.picture.show()
                self.pic_caption.setText(f"{_esc(g['title'])}: the picture in the disk's own menu")
                self.pic_caption.show()
            return
        self.game_picture.setVisible(bool(path))
        if path:
            self.game_picture.set_picture(path)

    def _filter_games(self, text):
        kind, starred = self.games_kind.currentData() or "", self.games_favs.isChecked()
        self.games_proxy.set_text(text, kind, starred)
        shown, n = self.games_proxy.rowCount(), self.games_model.rowCount()
        if self.games_note.text().startswith("Reading"):
            return
        if starred and not shown and not text.strip():
            self.games_note.setText("No favourites here yet: click a star in the list, or press Ctrl+D.")
            self.games_note.show()
            return
        self.games_note.setText(f"{shown:,} of {n:,} found" if text.strip() else "")
        self.games_note.setVisible(bool(text.strip()))

    def _games_read(self, mid, games):
        self.games_reader = None
        if games is not None:
            self.cat.set_disk_games(mid, games)
        m = self.cat.media_by_id(self.item_id) if self.item_id else None
        if m is None:
            return
        if mid == self.item_id and games is None:
            self.games_note.setText("The list of games couldn't be read: the image has gone "
                                    "or changed since it was catalogued. Recheck it to read it again.")
            self.games_note.show()
        else:
            self._fill_games(m)          # this list, or the next one waiting to be read

    def _fit_tree(self, max_rows=16):
        """Size the contents list to its rows (up to max_rows; it scrolls beyond that)."""
        rows, it = 0, self.tree.topLevelItem(0)
        while it is not None and rows < max_rows:
            rows += 1
            it = self.tree.itemBelow(it)
        row_h = self.tree.sizeHintForRow(0) if self.tree.topLevelItemCount() else 24
        self.tree.setFixedHeight(max(rows, 2) * max(row_h, 20) + 12)

    BIG_TREE = 20000                  # more files than this are read in the background

    def _fill_tree(self, m, kids):
        """The files of the disk and of what is inside it. Only the top level is made now; a folder's
        rows are made when it is opened. A disk with very many files (a hard disk image) has its
        list read in the background, so the window never waits for it."""
        self._pending = {}
        count = sum(r["file_count"] or 0 for r in [m] + kids)
        if count > self.BIG_TREE:
            it = QTreeWidgetItem([f"Reading the list of {count:,} files…"])
            it.setForeground(0, C["ink-muted"])
            it.setFirstColumnSpanned(True)
            self.tree.addTopLevelItem(it)
            self._tree_job = (m, kids)
            reader = FileTreeReader(self.cat.db.execute("PRAGMA database_list").fetchone()[2],
                                    self.item_id, [m["id"]] + [k["id"] for k in kids])
            reader.done.connect(self._tree_read)
            reader.finished.connect(lambda r=reader: self._tree_readers.discard(r))
            self._tree_readers.add(reader)
            QTimer.singleShot(150, reader.start)     # after the panel has been drawn
            return count
        roots, total = [], 0
        for r in [m] + kids:
            tree, n = read_file_tree(self.cat.db, r["id"])
            roots.append(tree)
            total += n
        self._put_tree(m, kids, roots)
        return total + len(kids)

    def _tree_read(self, item_id, roots):
        if item_id != self.item_id or not self._tree_job:
            return                   # another item is shown now
        m, kids = self._tree_job
        self._tree_job = None
        self.tree.clear()
        self._pending = {}
        if roots is None:
            it = QTreeWidgetItem(["The list of files couldn't be read."])
            it.setForeground(0, C["ink-muted"])
            self.tree.addTopLevelItem(it)
        else:
            self._put_tree(m, kids, roots)
        self._fit_tree()

    def _put_tree(self, m, kids, roots):
        self._add_rows(None, roots[0])
        for k, root in zip(kids, roots[1:]):
            node = self._mk_row(None, f"{k['inner_path']}  ({KIND_NAME.get(k['kind'], k['kind'])})",
                                is_dir=True)
            node.setForeground(0, C["accent"])
            self._later(node, root)

    def _mk_row(self, parent, name, size="", date="", is_dir=False):
        it = QTreeWidgetItem([name, size, date])
        it.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        it.setForeground(1, C["ink-muted"])
        it.setForeground(2, C["ink-muted"])
        if is_dir:
            it.setFont(0, self._dir_font)
        if parent is not None:
            parent.addChild(it)
        else:
            self.tree.addTopLevelItem(it)
        return it

    def _later(self, it, node):
        """Keep a folder's rows to make when it is opened."""
        if node["rows"]:
            self._pending[id(it)] = (it, node)
            it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)

    def _add_rows(self, parent, node):
        for name, what, date in node["rows"]:
            if isinstance(what, dict):
                self._later(self._mk_row(parent, name + "/", "", date, True), what)
            else:
                self._mk_row(parent, name, f"{what:,}", date)

    def _open_folder(self, it):
        node = self._pending.pop(id(it), (None, None))[1]
        if node is None:
            return
        it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicatorWhenChildless)
        self._add_rows(it, node)

    def _expand_all_rows(self):
        """Open every folder (a short list is shown whole)."""
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop()
            self._open_folder(it)
            stack.extend(it.child(i) for i in range(it.childCount()))
        self.tree.expandAll()

    def _show_picture(self, item):
        if item.pic and os.path.exists(item.pic):
            self.picture.set_picture(item.pic)
            if item.pic_origin == "cover":
                ident, _, title = item.pic_from.partition("|")
                self.pic_caption.setText(
                    f"The cover of the magazine it came with, from its scan on the "
                    f"<a href='{magcovers.DETAILS.format(id=ident)}'>Internet Archive</a> "
                    f"(“{_esc(title)}”). © its publisher; kept on this computer for your own use.")
            elif item.pic_origin == "online":
                path, _, name = item.pic_from.partition("|")
                kind = {"Named_Titles": "Title screen", "Named_Snaps": "Screenshot",
                        "Named_Boxarts": "Box art"}.get(path.split("/")[0], "Picture")
                self.pic_caption.setText(
                    f"{kind} from the <a href='https://github.com/{pictures.LR_REPO}'>"
                    f"libretro-thumbnails</a> collection, matched by the name "
                    f"“{_esc(name)}”. © its publisher; kept on this computer for your own use.")
            elif item.pic_origin == "made":
                self.pic_caption.setText(
                    ("Drawn by TurboCAT from the disk: its Workbench window, with the disk's own "
                     "icons where the disk puts them." if item.pic_from.startswith("Workbench") else
                     "Drawn by TurboCAT from the disk: what an AmigaDOS Shell lists on it.")
                    + " No title screen was found on the disk or online.")
            else:
                self.pic_caption.setText("Picture found on the disk: "
                                         + _esc(_breakable(item.pic_from)))
            self.picture.show()
            self.pic_caption.show()
        elif item.type == "HDF":
            self.picture.set_picture(generic_picture("harddrive", "Hard disk"))
            self.picture.show()
            self.pic_caption.hide()
        elif item.game:
            self.picture.set_picture(generic_picture("game", "Game"))
            self.picture.show()
            self.pic_caption.setText("No picture of this game on the disk, or in the picture collection "
                                     "online. <a href='#online'>Look online again…</a>")
            self.pic_caption.show()
        elif item.category:
            key, label, _ = item.category
            self.picture.set_picture(generic_picture(key, label))
            self.picture.show()
            self.pic_caption.setText(f"{_esc(label)}: there's no picture on this disk, and none "
                                     "online for utilities.")
            self.pic_caption.show()
        else:
            self.picture.hide()
            self.pic_caption.hide()

    def show_in_folder(self):
        if not self.source:
            return
        show_in_file_manager(self.source)


# ---------------------------------------------------------------- scanning

class ScanStopped(Exception):
    pass


class RepairWorker(QThread):
    """Builds repaired copies one after another, with its own database connection."""
    step = Signal(int, int, str)          # done, total, the disk being repaired
    built = Signal(str, str)              # the copy's file, the original's name
    done = Signal(list, list)             # [repair.Result], [(plan, why it failed)]

    def __init__(self, db_path, plans, mark=True):
        super().__init__()
        self.db_path, self.plans, self.mark = db_path, plans, mark
        self.stop_wanted = False

    def run(self):
        cat = Catalogue(self.db_path)
        made, failed = [], []
        try:
            for i, p in enumerate(self.plans):
                if self.stop_wanted:
                    break
                self.step.emit(i, len(self.plans), f"#{p.number:04d} {p.source_file}")
                try:
                    res = repair.build(cat, p, mark=self.mark)
                    made.append(res)
                    self.built.emit(res.path, p.source_file)
                except Exception as ex:
                    failed.append((p, str(ex)))
        finally:
            cat.db.close()
        self.done.emit(made, failed)


class AminetWorker(QThread):
    """Tools › Look on Aminet for missing files: looks up each damaged file that no disk in the
    collection has, one at a time (aminet.py keeps every answer, so each is looked up once)."""
    step = Signal(int, int, str)          # done, total, the file being looked for
    done = Signal(int, int, bool)         # files looked for, files found, stopped

    def __init__(self, db_path):
        super().__init__()
        self.db_path = db_path
        self.stop_wanted = False

    @staticmethod
    def wanted(cat):
        """{(name, size)} still worth looking up: no good copy in the collection, not Commodore's,
        not too plain a name, not looked up already."""
        out = set()
        for p in repair.plan_all(cat).values():
            for x in p.lost:
                if (x.use is None and x.size and not aminet.worth_looking(x.name, x.size)
                        and not aminet.looked(x.name, x.size)):
                    out.add((x.name, x.size))
        return sorted(out, key=lambda t: t[0].lower())

    def run(self):
        cat = Catalogue(self.db_path)
        looked = found = 0
        try:
            todo = self.wanted(cat)
            fetcher = aminet.Fetcher()
            for i, (name, size) in enumerate(todo):
                if self.stop_wanted:
                    break
                self.step.emit(i, len(todo), name)
                try:
                    hits = aminet.look_up(name, size, fetcher, stop=lambda: self.stop_wanted)
                except Exception:
                    continue                  # no answer (offline?): tried again next time
                if not self.stop_wanted:
                    looked += 1
                    found += bool(hits)
        finally:
            cat.db.close()
        self.done.emit(looked, found, self.stop_wanted)


class FixAllDialog(QDialog):
    """Fix all…: every damaged disk TurboCAT can fix, what it would do, and a go-ahead."""

    def __init__(self, parent, plans, recheck, about):
        super().__init__(parent)
        self.setWindowTitle("Fix damaged disks")
        self.plans = plans
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(12)
        full = [p for p in plans if p.complete()]
        part = [p for p in plans if not p.complete()]
        head = QLabel("Fix these damaged disks?")
        head.setFont(ui_font(16, QFont.Weight.DemiBold))
        v.addWidget(head)
        intro = []
        if full:
            intro.append(f"<b>{len(full)}</b> can be rebuilt completely: every damaged file is on your "
                         "other disks.")
        if part:
            intro.append(f"<b>{len(part)}</b> can be rebuilt in part: some damaged files aren't anywhere "
                         "else, so those copies would still be missing files"
                         + (". They're unticked; tick any you want too." if full else
                            ", but have more working files than the originals."))
        if recheck:
            intro.append(f"<b>{len(recheck)}</b> will be read again, now that the helper program they "
                         "needed is installed.")
        lab = _wrap_label("<br>".join(intro), ui_font(13))
        lab.setTextFormat(Qt.TextFormat.RichText)
        lab.setFixedWidth(600)
        v.addWidget(lab)

        self.list = QListWidget()
        self.list.setMinimumHeight(220)
        for p in full + part:
            ok = len(p.usable())
            it = QListWidgetItem(f"#{p.number:04d}  {p.source_file}   —   {ok} of {len(p.lost)} "
                                 f"damaged file{'s' if len(p.lost) != 1 else ''} put back")
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            # partial ones are ticked only when there's nothing better: that's what was asked for
            it.setCheckState(Qt.CheckState.Checked if p.complete() or not full else Qt.CheckState.Unchecked)
            it.setToolTip("\n".join(
                f"{'✓' if x in p.usable() else '✗'} {x.path}"
                + (f"  from {x.use.label}" if x in p.usable() else
                   "  (several different versions: left out)" if x.confidence == "unsure" else
                   "  (not on your other disks: left out)")
                for x in p.lost))
            it.setData(Qt.ItemDataRole.UserRole, p)
            self.list.addItem(it)
        v.addWidget(self.list)
        self.count = QLabel()
        self.count.setObjectName("muted")
        v.addWidget(self.count)
        self.about = about
        self.list.itemChanged.connect(lambda _=None: self._count())

        does = _wrap_label(
            "<b>What TurboCAT will do</b><br>"
            "• Make a <b>new</b> disk image for each ticked disk, with its damaged files put back. "
            "Your originals stay exactly as they are.<br>"
            "• Mark each one as repaired, not original: <i>[f TurboCAT]</i> in its name, and in the "
            "catalogue. Ones still missing files are also marked <i>[b]</i>.<br>"
            f"• Save them in {_esc(repair.REPAIRED_DIR)} and add them to the catalogue.<br>"
            "• Leave out any file with several different versions: hover over a disk to see each file.",
            ui_font(13))
        does.setTextFormat(Qt.TextFormat.RichText)
        does.setFixedWidth(600)
        v.addWidget(does)
        self.mark_box = QCheckBox("Also mark the disks themselves (recommended)")
        self.mark_box.setChecked(True)
        self.mark_box.setToolTip(f"Adds a {repair.MARKER} text file saying what was done, and a file note "
                                 "on each restored file. Both show on a real Amiga.")
        v.addWidget(self.mark_box)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        self.go = QPushButton("Fix them")
        self.go.setObjectName("primary")
        self.go.setDefault(True)
        cancel.clicked.connect(self.reject)
        self.go.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(self.go)
        v.addLayout(row)
        self.recheck = recheck
        self._count()

    def chosen(self):
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.CheckState.Checked]

    def mark(self):
        return self.mark_box.isChecked()

    def _count(self):
        n = len(self.chosen())
        self.count.setText(f"Ticked: {n} of {self.list.count()} · {self.about(n)} · it runs with a "
                           "progress bar, and Stop keeps the copies already made")
        self.go.setEnabled(bool(n or self.recheck))
        self.go.setToolTip("" if self.go.isEnabled() else "Tick at least one disk above")


class ScanWorker(QThread):
    """Runs a scan or rescan with its own database connection, off the window's thread."""
    line = Signal(str)
    step = Signal(str, int, int, object, object, str)   # phase, done, total, bytes done, bytes total, path
    big_found = Signal(list, float)     # big archives to ask about: [(path, kind, size)], bytes a second
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, db_path, folders=None, files=None):
        super().__init__()
        self.db_path = db_path
        self.folders = folders       # None = rescan everything scanned before
        self.files = files           # recheck just these items' files (and their folders)
        self.stop_wanted = False
        self.big_answer = []
        self._answered = threading.Event()

    def _confirm_big(self, big, rate):
        """Ask the window which big archives to read, and wait for the answer."""
        self._answered.clear()
        self.big_answer = []
        self.big_found.emit(big, rate)
        while not self._answered.wait(0.2):
            if self.stop_wanted:
                raise ScanStopped()
        return self.big_answer

    def answer_big(self, paths):
        self.big_answer = list(paths)
        self._answered.set()

    def _progress(self, text):
        self.line.emit(text)
        if self.stop_wanted:
            raise ScanStopped()

    def _step(self, phase, done, total, done_bytes, total_bytes, path):
        self.step.emit(phase, done, total, done_bytes, total_bytes, path)
        if self.stop_wanted:
            raise ScanStopped()

    def run(self):
        cat = None
        try:
            cat = Catalogue(self.db_path)
            if self.files is not None:
                s = recheck(self.files, cat, progress=self._progress, step=self._step,
                            confirm_big=self._confirm_big)
            elif self.folders is None:
                s = rescan_all(cat, progress=self._progress, step=self._step,
                               confirm_big=self._confirm_big)
            else:
                s = scan(self.folders, cat, progress=self._progress, step=self._step,
                         confirm_big=self._confirm_big)
                s["removed"] = []
            self.done.emit(s)
        except ScanStopped:
            cat.commit()
            self.done.emit({"stopped": True})
        except Exception as ex:          # report, don't take the window down
            self.failed.emit(str(ex))
        finally:
            if cat is not None:
                cat.db.close()



# ---------------------------------------------------------------- music

class ModuleStream(QIODevice):
    """Sound for Qt, rendered by libopenmpt as Qt asks for it."""

    def __init__(self, module, rate):
        super().__init__()
        self.module, self.rate, self.done = module, rate, False
        self.open(QIODevice.OpenModeFlag.ReadOnly)

    def readData(self, maxlen):
        if self.done or self.module.mod is None:
            return b""
        pcm = self.module.render(max(1, min(maxlen // 4, 8192)), self.rate)
        if not pcm:
            self.done = True
        return pcm

    def writeData(self, data):
        return -1

    def bytesAvailable(self):
        return 0 if self.done else 1 << 16

    def isSequential(self):
        return True


class ModulePlayer(QObject):
    """Plays one module at a time through Qt Multimedia (PipeWire, PulseAudio, Windows, macOS)."""
    ended = Signal()

    def __init__(self):
        super().__init__()
        self.sink = self.stream = self.module = None
        self.state = "stopped"          # stopped / playing / paused

    def play(self, data):
        from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices
        self.stop()
        device = QMediaDevices.defaultAudioOutput()
        fmt = QAudioFormat()
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        fmt.setSampleRate(music.RATE)
        if not device.isFormatSupported(fmt):
            fmt.setSampleRate(device.preferredFormat().sampleRate() or 44100)
        module = music.open_module(data, fmt.sampleRate())
        self.module = module
        self.stream = ModuleStream(module, fmt.sampleRate())
        self.sink = QAudioSink(device, fmt, self)
        self.sink.setBufferSize(fmt.sampleRate() * 4 // 5)          # about 0.2 s
        self._idle = QAudio.State.IdleState
        self.sink.stateChanged.connect(self._state_changed)
        self._base, self._at = 0.0, 0        # where the last jump went, and when (see position)
        self.sink.start(self.stream)
        self.state = "playing"
        return module

    def _state_changed(self, st):
        # Idle after the stream has run dry means the tune has finished.
        if st == self._idle and self.stream is not None and self.stream.done:
            self.state = "stopped"
            QTimer.singleShot(0, self.ended.emit)

    def pause(self):
        if self.sink and self.state == "playing":
            self.sink.suspend()
            self.state = "paused"

    def resume(self):
        if self.sink and self.state == "paused":
            self.sink.resume()
            self.state = "playing"

    def stop(self):
        if self.sink:
            self.sink.stateChanged.disconnect(self._state_changed)
            self.sink.stop()
            self.sink.deleteLater()
        if self.stream:
            self.stream.close()
        if self.module:
            self.module.close()
        self.sink = self.stream = self.module = None
        self.state = "stopped"

    def position(self):
        if not self.sink:
            return 0.0
        return self._base + (self.sink.processedUSecs() - self._at) / 1e6

    def seek(self, seconds):
        """Jump to a point in the tune, in seconds from its start (rewind and fast forward)."""
        if not self.sink or self.module is None or self.module.mod is None:
            return
        end = self.module.duration or 0.0
        seconds = max(0.0, min(seconds, max(0.0, end - 0.5)))
        self._base = self.module.seek(seconds)
        self._at = self.sink.processedUSecs()


class SeekBar(QProgressBar):
    """The tune's progress; click or drag along it to jump there."""
    seek = Signal(float)                 # 0..1 along the tune

    def __init__(self):
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click or drag along the bar to jump to that part of the tune")

    def _at(self, event):
        if self.width() > 0:
            self.seek.emit(min(1.0, max(0.0, event.position().x() / self.width())))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._at(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._at(event)


class PlayerBar(QFrame):
    """'Now playing' strip above the status line; music carries on while you browse."""

    def __init__(self, cat):
        super().__init__()
        self.cat = cat
        self.setObjectName("playerBar")
        self.player = ModulePlayer()
        self.player.ended.connect(self._ended)
        self.playlist, self.index, self.label, self.labels = [], 0, "", None
        h = QHBoxLayout(self)
        h.setContentsMargins(24, 8, 24, 8)
        h.setSpacing(12)
        note = QLabel()
        note.setPixmap(icon("music", 24))
        self.what = QLabel()
        self.what.setFont(ui_font(13, QFont.Weight.DemiBold))
        self.what.setMinimumWidth(40)
        self.what.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.time = QLabel()
        self.time.setObjectName("muted")
        self.time.setFont(data_font(12))
        self.bar = SeekBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1000)
        self.bar.setFixedWidth(160)
        self.bar.seek.connect(lambda f: self.seek_to(f * (self.duration or 0)))
        self.rew_btn = QPushButton("« 10s")
        self.rew_btn.setToolTip(f"Rewind {self.JUMP} seconds")
        self.rew_btn.setAccessibleName("Rewind")
        self.rew_btn.clicked.connect(lambda: self.jump(-self.JUMP))
        self.ff_btn = QPushButton("10s »")
        self.ff_btn.setToolTip(f"Fast forward {self.JUMP} seconds")
        self.ff_btn.setAccessibleName("Fast forward")
        self.ff_btn.clicked.connect(lambda: self.jump(self.JUMP))
        self.pause_btn = QPushButton("Pause")
        self.next_btn = QPushButton("Next")
        self.stop_btn = QPushButton("Stop")
        self.fav_btn = QPushButton()
        self.fav_btn.setToolTip("Star this tune, so it shows under Favourites in Tunes and in TurboView")
        self.on_favourite = None     # star / unstar the tune playing (set by the window)
        self.fav_btn.clicked.connect(self._favourite)
        for b in (self.fav_btn, self.rew_btn, self.pause_btn, self.ff_btn, self.next_btn, self.stop_btn):
            b.setObjectName("small")
            b.setFont(ui_font(13, QFont.Weight.DemiBold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pause_btn.clicked.connect(self.toggle)
        self.next_btn.clicked.connect(self.next)
        self.stop_btn.clicked.connect(self.stop)
        h.addWidget(note)
        h.addWidget(self.what, 1)
        h.addWidget(self.bar)
        h.addWidget(self.time)
        h.addWidget(self.fav_btn)
        h.addWidget(self.rew_btn)
        h.addWidget(self.pause_btn)
        h.addWidget(self.ff_btn)
        h.addWidget(self.next_btn)
        h.addWidget(self.stop_btn)
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self._tick)
        self.duration = 0.0
        self.hide()

    def play(self, rows, index, label="", labels=None):
        ok, why = music.available()
        self.show()
        if not ok:
            self.what.setText(f"Can't play music: {why} · Help › Check setup")
            self.time.setText("")
            return
        self.playlist, self.index, self.label = list(rows), index, label
        self.labels = labels
        self._start()

    def _start(self):
        r = self.playlist[self.index]
        name = r["file"].rsplit("/", 1)[-1]
        title = r["title"] or name
        try:
            data = pictures.module_data(self.cat, r)
            mod = self.player.play(data)
        except Exception as ex:
            self.what.setText(f"Can't play {title}: {ex}")
            self.time.setText("")
            return
        self.duration = mod.duration
        kind = mod.meta("type_long") or r["fmt"]
        artist = mod.meta("artist")
        bits = [f"{title}"] + ([f"by {artist}"] if artist else []) + [kind]
        if len(self.playlist) > 1:
            bits.append(f"{self.index + 1} of {len(self.playlist)}")
        label = self.labels[self.index] if self.labels else self.label
        if label:
            bits.append(label)
        self.what.setText(" · ".join(bits))
        self.what.setToolTip(r["shown"])
        self.pause_btn.setText("Pause")
        self.next_btn.setEnabled(len(self.playlist) > 1)
        self.show_star()
        self.timer.start()
        self._tick()

    def current(self):
        """The music row of the tune playing (or last played), else None."""
        return self.playlist[self.index] if self.playlist else None

    def show_star(self):
        r = self.current()
        self.fav_btn.setVisible(r is not None)
        if r is None:
            return
        on = favs.tune_key(r) in favs.load(self.cat)
        self.fav_btn.setIcon(QIcon(icon("star" if on else "star-off", 16)))
        self.fav_btn.setText("Favourite" if on else "Add to favourites")

    def _favourite(self):
        r = self.current()
        if r is not None and self.on_favourite:
            self.on_favourite(r)

    def _tick(self):
        pos = min(self.player.position(), self.duration or 0)
        self.time.setText(f"{music.fmt_time(pos)} / {music.fmt_time(self.duration)}")
        self.bar.setValue(int(1000 * pos / self.duration) if self.duration else 0)

    JUMP = 10                            # seconds a rewind or fast forward moves

    def jump(self, by):
        self.seek_to(self.player.position() + by)

    def seek_to(self, seconds):
        if self.player.state in ("playing", "paused"):
            self.player.seek(seconds)
            self._tick()

    def toggle(self):
        if self.player.state == "playing":
            self.player.pause()
            self.pause_btn.setText("Play")
        elif self.player.state == "paused":
            self.player.resume()
            self.pause_btn.setText("Pause")
        elif self.playlist:
            self._start()

    def _next_playable(self, wrap):
        n = len(self.playlist)
        for step in range(1, n + 1):
            i = self.index + step
            if i >= n and not wrap:
                return None
            if self.playlist[i % n]["fmt"] in music.PLAYABLE:
                return i % n
        return None

    def next(self):
        i = self._next_playable(wrap=True)
        if i is not None:
            self.index = i
            self._start()

    def _ended(self):
        i = self._next_playable(wrap=False)       # carry on through the disk's tunes
        if i is not None:
            self.index = i
            self._start()
            return
        self.timer.stop()
        self.pause_btn.setText("Play")
        self.index = 0
        self._tick()

    def stop(self):
        self.player.stop()
        self.timer.stop()
        self.hide()


# ---------------------------------------------------------------- pictures

def _has_disks(cat):
    """True once anything is catalogued (a new user's catalogue is empty)."""
    try:
        return cat.db.execute("SELECT 1 FROM media LIMIT 1").fetchone() is not None
    except Exception:
        return True


# The picture search and game details run in processes of their own: see jobs.py


# ---------------------------------------------------------------- emulators

class PlayDialog(QDialog):
    """Confirm what will be started, and in which emulator and Amiga, then start it."""

    def __init__(self, parent, cat, ids, emulators, game=None):
        super().__init__(parent)
        self.cat, self.emulators = cat, emulators
        self.game = game             # one entry of a hard disk's AGS2 menu (ags.py), started at boot
        self.ids = list(ids)
        self.setObjectName("dialog")
        self.setWindowTitle("Play in emulator")
        self.setMinimumWidth(600)
        self.hdf, self.hdf_ok = emulator.hard_disk(cat, ids), False
        self.whd_folder = None       # a WHDLoad folder on that disk, started by Amiberry's booter
        if game is not None and game["kind"] == "WHDLoad" and self.hdf is not None:
            self.whd_folder, self.hdf = game["name"], None
            self.files, self.whdload, skipped, names = [], game["name"], [], [game["title"]]
        elif self.hdf is not None:
            self.files, self.whdload, skipped = [], None, []
            names = [os.path.basename(self.hdf["source"])]
            self.hdf_configs = {e: emulator.configs_for(e, self.hdf["source"]) for e in ("amiberry", "winuae")
                                if e in emulators and os.path.exists(self.hdf["source"])}
            if "fs-uae" in emulators and os.path.exists(self.hdf["source"]):
                # FS-UAE has no configuration of its own for such a disk: it takes Amiberry's or
                # WinUAE's (AmigaVision's default.uae), with all its drives
                self.hdf_configs["fs-uae"] = (
                    emulator.configs_for("amiberry", self.hdf["source"])
                    or emulator.configs_for("winuae", self.hdf["source"]))
        else:
            self.files, self.whdload, skipped, names = emulator.disk_files(cat, ids)
        self.roms = emulator.find_kickstarts()
        # Amiberry's WHDLoad booter needs Kickstart 3.1: an A1200
        guess = "A1200" if self.hdf is not None or self.whdload else emulator.guess_model(names)
        # A disk with no boot block was opened from Workbench: start a Workbench disk first
        self.boots = True if self.whdload or not self.files else emulator.first_disk_boots(cat, ids)
        self.workbenches = emulator.find_workbenches(cat) if self.files and not self.whdload else []

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 22, 24, 20)
        v.setSpacing(12)
        title = names[0] if names else "Nothing to play"
        head = QLabel(_esc(game["title"]) if game else
                      _esc(re.split(r"\s*[\(\[]", title, maxsplit=1)[0]) if names else title)
        head.setFont(ui_font(20, QFont.Weight.Bold))
        v.addWidget(head)
        self.what = _wrap_label("", ui_font(13), "muted")
        v.addWidget(self.what)
        self.disk_list = None
        if self.files:
            lst = self.disk_list = QListWidget()
            lst.setObjectName("diskList")
            lst.setFont(ui_font(13))
            lst.setIconSize(QSize(16, 16))
            lst.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
            lst.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            lst.setTextElideMode(Qt.TextElideMode.ElideMiddle)
            lst.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            v.addWidget(lst)
        self.wb_check = self.wb_box = None
        if self.files and not self.whdload:
            if self.workbenches:
                row = QHBoxLayout()
                row.setSpacing(10)
                self.wb_check = QCheckBox("Start Workbench first")
                self.wb_check.setFont(ui_font(13, QFont.Weight.DemiBold))
                self.wb_check.setToolTip("Workbench starts from DF0: and these disks go in DF1: (and the "
                                         "disk swapper), so their icons are on the Workbench screen. For "
                                         "disks that were opened from Workbench rather than started.")
                self.wb_box = QComboBox()
                self.wb_box.setFont(ui_font(13))
                for mid, label, major in self.workbenches:
                    self.wb_box.addItem(label, (mid, major))
                row.addWidget(self.wb_check)
                row.addWidget(self.wb_box, 1)
                v.addLayout(row)
                self.wb_check.setChecked(self.boots is False)
                self.wb_check.toggled.connect(self._wb_changed)
                self.wb_box.currentIndexChanged.connect(self._wb_changed)
            if self.boots is False:
                v.addWidget(_wrap_label(
                    "This disk doesn't start by itself (it has no boot block): it was opened from "
                    "Workbench. " + ("TurboCAT starts Workbench first, with it in DF1: — open it by "
                                     "double-clicking its icon." if self.workbenches else
                                     "No Workbench disk is catalogued. Scan the folder with your "
                                     "Workbench disks (from Amiga Forever, or your own) and Play will "
                                     "start Workbench first."), ui_font(12), "muted"))
        self.hdf_box = None
        if self.hdf is not None:
            self._hdf_setup(v)
        if skipped:
            v.addWidget(_wrap_label("Left out: " + "; ".join(f"{n} ({w})" for n, w in skipped[:4]),
                                    ui_font(12), "muted"))

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        grid.addWidget(QLabel("Emulator"), 0, 0)
        self.emu_box = QComboBox()
        for key in emulator.ORDER:
            if key in emulators:
                self.emu_box.addItem(emulator.NAMES[key], key)
        last = cat.get_meta("emulator", "amiberry")
        if self.whdload:                               # only Amiberry boots WHDLoad archives itself
            i = self.emu_box.findData("amiberry")
            for j in reversed(range(self.emu_box.count())):
                if j != i:
                    self.emu_box.removeItem(j)
        if self.game is not None and self.hdf is not None:
            # AGS2 needs the rest of the Amiga its configuration sets up (AmigaVision's Data: drive)
            for j in reversed(range(self.emu_box.count())):
                if not self.hdf_configs.get(self.emu_box.itemData(j)):
                    self.emu_box.removeItem(j)
            if not self.emu_box.count():
                self.hdf_ok = False
                v.addWidget(_wrap_label(
                    "Starting one game needs a configuration made for this disk (for AmigaVision, "
                    "its default.uae in Amiberry), and neither Amiberry nor WinUAE has one for it. "
                    "Play on the disk itself starts it with its menu.", ui_font(12), "muted"))
        fs = self.emu_box.findData("fs-uae")
        if self.hdf is not None and fs >= 0 and self.hdf_configs.get("fs-uae"):
            why = emulator.fsuae_cant(self.hdf_configs["fs-uae"][0])
            if why:                                # (AGS: WinUAE and Amiberry start it)
                self.emu_box.removeItem(fs)
                note = _wrap_label(f"FS-UAE isn't offered: {why}.", ui_font(12), "muted")
                note.setTextFormat(Qt.TextFormat.PlainText)
                v.addWidget(note)
                if not self.emu_box.count():
                    self.hdf_ok = False
        self.emu_box.setCurrentIndex(max(0, self.emu_box.findData(last)))
        grid.addWidget(self.emu_box, 0, 1)
        grid.addWidget(QLabel("Amiga"), 1, 0)
        self.model_box = QComboBox()
        labels = {"A500": "A500 (Kickstart 1.3, OCS)", "A600": "A600 (Kickstart 2.05, ECS)",
                  "A1200": "A1200 (Kickstart 3.1, AGA)"}
        for mdl in emulator.MODELS:
            self.model_box.addItem(labels[mdl] + ("   — suggested" if mdl == guess else ""), mdl)
        self.model_box.setCurrentIndex(emulator.MODELS.index(guess))
        grid.addWidget(self.model_box, 1, 1)
        grid.addWidget(QLabel("Screen"), 2, 0)
        self.display_box = QComboBox()
        size = QGuiApplication.primaryScreen().size() if QGuiApplication.primaryScreen() else None
        for key, label in emulator.DISPLAYS.items():
            if key == "fullscreen" and size is not None:
                label += f" ({size.width()} × {size.height()})"
            self.display_box.addItem(label, key)
        self.display_box.setCurrentIndex(max(0, self.display_box.findData(
            cat.get_meta("emulator_display", "fullscreen"))))
        self.display_box.setToolTip("How big the emulator shows the Amiga (also used by TurboView). "
                                    "The picture keeps the Amiga's shape. In Amiberry, F12 opens its "
                                    "settings, where you can quit or leave full screen.")
        grid.addWidget(self.display_box, 2, 1)
        for w in (self.emu_box, self.model_box, self.display_box):
            w.setFont(ui_font(13))
            w.setMinimumHeight(36)
        for r in range(3):
            grid.itemAtPosition(r, 0).widget().setFont(ui_font(13, QFont.Weight.DemiBold))
        grid.setColumnStretch(1, 1)
        v.addLayout(grid)
        self.rom_note = _wrap_label("", ui_font(12), "muted")
        v.addWidget(self.rom_note)
        self.model_box.currentIndexChanged.connect(self._rom_text)
        self.emu_box.currentIndexChanged.connect(self._rom_text)
        self._rom_text()
        self._wb_changed()

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.go = QPushButton("Start")
        self.go.setObjectName("primary")
        self.go.setDefault(True)
        self.go.clicked.connect(self.start)
        self.go.setEnabled(bool(self.files or self.whdload or self.hdf_ok) and self.emu_box.count() > 0)
        for b in (cancel, self.go):
            b.setFont(ui_font(14, QFont.Weight.DemiBold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            btns.addWidget(b)
        v.addLayout(btns)

    def _drive_files(self):
        """The files in drive order: Workbench first if it is to start first."""
        if self.wb_check is not None and self.wb_check.isChecked():
            return ["(Workbench)"] + self.files
        return list(self.files)

    def _wb_changed(self, *_):
        files = self._drive_files()
        wb = files[:1] == ["(Workbench)"]
        if self.hdf is not None and self.game is not None:
            what = (f"{DiskGamesModel.kind_name(self.game) or 'Game'} on {_esc(os.path.basename(self.hdf['source']))}, "
                    "started straight away by its AGS2 menu. When you quit it, the menu comes up.")
        elif self.hdf is not None:
            what = f"Hard disk image, {_mb(self.hdf['size'] or 0)}, booted as DH0:"
            info = _j(self.hdf["info"], {})
            if info.get("partitions"):
                what += " (" + ", ".join(info["partitions"]) + ")"
        elif self.whd_folder:
            what = ("WHDLoad game folder, copied out of the hard disk image (which is only read) and "
                    f"started by Amiberry's WHDLoad booter: {_esc(self.whd_folder)}")
        elif self.whdload:
            what = "WHDLoad game, started by Amiberry's WHDLoad booter"
        elif wb:
            k = min(len(self.files), emulator.DRIVES - 1)
            what = ("Workbench in DF0:, " + ("the disk in DF1:" if len(self.files) == 1 else
                    f"the disks in DF1:–DF{k}:" + (", all of them in the disk swapper"
                                                   if len(self.files) > k else "")))
        else:
            n = len(self.files)
            k = min(n, emulator.DRIVES)
            what = (f"{n} disk{'s' if n != 1 else ''}: " + ("in DF0:" if n == 1 else
                    f"in DF0:–DF{k - 1}:" + (", all of them in the disk swapper too" if n > k else "")))
        self.what.setText(what)
        if self.wb_box is not None:
            self.wb_box.setEnabled(wb)
        if wb:
            # Workbench 3.1 needs Kickstart 3.1: move up to an Amiga that has it
            major = self.wb_box.currentData()[1]
            mdl = emulator.model_for_workbench(major, self.model_box.currentData())
            self.model_box.setCurrentIndex(emulator.MODELS.index(mdl))
        lst = self.disk_list
        if lst is None:
            return
        lst.clear()
        for i, f in enumerate(files):
            drive = f"DF{i}:  " if i < 2 else "swap:  "
            name = self.wb_box.currentText().split("  ·  ")[0] if f == "(Workbench)" else os.path.basename(f)
            it = QListWidgetItem(drive + name)
            it.setIcon(QIcon(icon("disk", 16)))
            it.setToolTip(self.wb_box.currentText() if f == "(Workbench)" else f)
            lst.addItem(it)
        lst.setFixedHeight(min(len(files), 6) * (max(lst.sizeHintForRow(0), 20) + 6) + 12)

    def _hdf_setup(self, v):
        """For a hard disk image: a copy or the original read-only, and what is known about it."""
        src = self.hdf["source"]
        self.hdf_ok = os.path.exists(src)
        if not self.hdf_ok:
            v.addWidget(_wrap_label(f"The image isn't there any more: {_esc(src)}", ui_font(12), "muted"))
            return
        size = os.path.getsize(src)
        pfs3 = "PFS3" in (self.hdf["fs"] or "") or "PFS3" in (self.hdf["info"] or "")
        room, free = emulator.hdf_copy_room(src)
        ready = emulator.hdf_copy_ready(src)
        row = QHBoxLayout()
        row.setSpacing(10)
        lab = QLabel("Hard disk")
        lab.setFont(ui_font(13, QFont.Weight.DemiBold))
        box = self.hdf_box = QComboBox()
        box.setFont(ui_font(13))
        box.setMinimumHeight(36)
        if room:
            box.addItem("A copy, kept for next time" + ("" if ready else f" (copied first: {_mb(size)})"), "copy")
        if not pfs3:
            box.addItem("The original, read-only", "ro")
        box.addItem("The original, and the Amiga can change it", "rw")
        last = (self.cat.get_meta("hdf_use", {}) or {}).get(os.path.basename(src))
        if box.findData(last) >= 0:
            box.setCurrentIndex(box.findData(last))
        row.addWidget(lab)
        row.addWidget(box, 1)
        v.addLayout(row)
        copy_note = ""
        if pfs3:
            copy_note = ("This disk uses PFS3, which writes to its disk as it starts, so it can't start "
                         "read-only. ")
        if not room:
            copy_note += f"There isn't room for a copy ({_mb(size)} needed, {_mb(free)} free). "
        elif not ready:
            copy_note += (f"The copy is kept in {_esc(os.path.dirname(emulator.hdf_copy_path(src)))}, so "
                          "the next start is quick and what the Amiga saved is still there; delete it "
                          "there to get the space back.")
        else:
            copy_note += "The copy is ready, with what the Amiga saved last time."
        says = {"copy": copy_note,
                "ro": "Read-only keeps the original exactly as it is, but programs can't save to it.",
                "rw": "No copy: the Amiga uses the image itself, as when you start it in the emulator "
                      "yourself, so saves and settings stick, and the image changes as you play. Keep a "
                      "backup of it (or the download it came from) if you'd want to go back."}
        note = _wrap_label("", ui_font(12), "muted")
        box.currentIndexChanged.connect(lambda _: note.setText(says.get(box.currentData(), "")))
        note.setText(says.get(box.currentData(), ""))
        v.addWidget(note)

    def _hdf_config(self):
        """The emulator's own configuration for this image, if it has one (Amiberry, WinUAE)."""
        if self.hdf is None:
            return None
        cfgs = self.hdf_configs.get(self.emu_box.currentData()) or []
        return cfgs[0] if cfgs else None

    def _rom_text(self, *_):
        cfg = self._hdf_config()
        self.model_box.setEnabled(cfg is None and not self.whdload)
        if self.whdload:
            rom = self.roms.get("A1200")
            self.rom_note.setText("Amiberry's WHDLoad booter starts its games on an A1200 (Kickstart 3.1), "
                                  "whatever they were made for; WHDLoad sets the machine up for each game. "
                                  + (f"Kickstart: {rom}" if rom else "No Kickstart 3.1 ROM was found; Help › "
                                     "Check setup says where to get one."))
            return
        if cfg and self.emu_box.currentData() == "fs-uae":
            self.rom_note.setText(f"The Amiga is the one set up in the configuration made for this disk, "
                                  f"{os.path.basename(cfg)} (its Kickstart, processor, memory and other drives "
                                  "too), as near as FS-UAE has it, with TurboCAT's copy of the disk in place "
                                  "of the original.")
            return
        if cfg:
            self.rom_note.setText(f"The Amiga is the one set up in {emulator.NAMES[self.emu_box.currentData()]}'s "
                                  f"configuration for this disk, {os.path.basename(cfg)} (its other drives "
                                  "too), with TurboCAT's copy of the disk in place of the original.")
            return
        mdl = self.model_box.currentData()
        rom = self.roms.get(mdl)
        self.rom_note.setText(f"Kickstart: {rom}" if rom else
                              "No matching Kickstart ROM found; the emulator will use its own "
                              "choice (or AROS). Help › Check setup says where to get one.")

    def start(self):
        emu = self.emu_box.currentData()
        mdl = self.model_box.currentData()
        display = self.display_box.currentData()
        self.cat.set_meta("emulator", emu)
        self.cat.set_meta("emulator_display", display)
        if self.hdf is not None:
            self._start_hdf(emu, mdl, display)
            return
        if self.whd_folder:
            try:
                lha = emulator.whd_folder_copy(self.cat, self.ids[0], self.whd_folder)
                emulator.launch(emulator.whd_archive_command(self.emulators[emu], self.roms.get("A1200"),
                                                             lha, display))
            except OSError as ex:
                QMessageBox.warning(self, "Play in emulator", f"The game could not be started: {ex}")
                return
            self.accept()
            return
        files = self.files
        if self.wb_check is not None and self.wb_check.isChecked():
            try:
                files = [emulator.workbench_file(self.cat, self.wb_box.currentData()[0])] + files
            except Exception as ex:
                QMessageBox.warning(self, "Play in emulator", f"The Workbench disk couldn't be read: {ex}")
                return
        cmd = emulator.command(emu, self.emulators[emu], mdl, self.roms.get(mdl), files,
                               self.whdload, display=display, fast_floppy=files is not self.files)
        try:
            emulator.launch(cmd)
        except OSError as ex:
            QMessageBox.warning(self, "Play in emulator", f"The emulator could not be started: {ex}")
            return
        self.accept()


    def _start_hdf(self, emu, mdl, display):
        src = self.hdf["source"]
        mode = self.hdf_box.currentData()
        read_only = mode == "ro"
        remember = dict(self.cat.get_meta("hdf_use", {}) or {})
        remember[os.path.basename(src)] = mode            # offered first next time
        self.cat.set_meta("hdf_use", remember)
        use = src
        try:
            if mode == "copy":
                use = self._copy_hdf(src)
                if use is None:
                    return                         # stopped
            cfg = self._hdf_config()
            share = ("MiSTer", emulator.ags_boot(self.game)) if cfg and self.game is not None else None
            if cfg and emu == "fs-uae":
                emulator.launch(emulator.fsuae_hdf_command(self.emulators[emu], cfg, src, use, read_only,
                                                           share, display, rom=self.roms.get("A1200")))
                self.accept()
                return
            if cfg:
                cfg = emulator.hdf_config(cfg, src, use, read_only, share=share,
                                          extra=emulator.config_display(display))
            cmd = emulator.hdf_command(emu, self.emulators[emu], mdl, self.roms.get(mdl), use, read_only,
                                       emulator.hdf_geometry(self.hdf), config=cfg, display=display)
            emulator.launch(cmd)
        except OSError as ex:
            QMessageBox.warning(self, "Play in emulator", f"The emulator could not be started: {ex}")
            return
        self.accept()

    def _copy_hdf(self, src):
        """Copy the image (once), showing how far it has got. The copy's path, or None if stopped."""
        if emulator.hdf_copy_ready(src):
            return emulator.hdf_copy_path(src)
        prog = QProgressDialog(f"Copying {os.path.basename(src)} for the emulator…", "Stop", 0, 1000, self)
        prog.setWindowTitle("Play in emulator")
        prog.setMinimumDuration(0)
        prog.setValue(0)
        out = {}

        def copy():
            try:
                out["path"] = emulator.copy_hdf(src, progress=lambda d, t: out.update(done=d, total=t),
                                                stop=lambda: out.get("stop"))
            except OSError as ex:
                out["error"] = ex

        worker = threading.Thread(target=copy, daemon=True)
        try:
            worker.start()
            while worker.is_alive():
                if out.get("total"):
                    prog.setValue(int(1000 * out["done"] / out["total"]))
                    prog.setLabelText(f"Copying {os.path.basename(src)} for the emulator…  "
                                      f"{_mb(out['done'])} of {_mb(out['total'])}")
                QApplication.processEvents()
                out["stop"] = prog.wasCanceled()
                worker.join(0.05)
        finally:
            prog.close()
        if "error" in out:
            raise out["error"]
        return out.get("path")


# ---------------------------------------------------------------- Gotek

def _mb(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB"


class CopyWorker(QThread):
    progress = Signal(int, int, str)
    written = Signal(str, str, bytes)       # disk name, file name on the stick, the ADF as written
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, db_path, disks, dest, numbered):
        super().__init__()
        self.db_path, self.disks, self.dest, self.numbered = db_path, disks, dest, numbered
        self.stop_wanted = False

    def run(self):
        try:
            cat = Catalogue(self.db_path)
            result = gotek.copy_disks(
                cat, self.disks, self.dest, self.numbered,
                progress=lambda i, n, d: self.progress.emit(i, n, d.name if d else ""),
                stop=lambda: self.stop_wanted,
                written=lambda d, name, adf: self.written.emit(d.name, name, adf))
            self.done.emit(result)
        except Exception as ex:
            self.failed.emit(str(ex))


class GotekDialog(QDialog):
    """Choose a USB stick (or folder) and copy the chosen floppies to it as ADF files."""

    CHOOSE = "__choose__"

    def __init__(self, parent, cat, db_path, top_ids):
        super().__init__(parent)
        self.cat, self.db_path = cat, db_path
        self.setObjectName("dialog")
        self.setWindowTitle("Copy to Gotek stick")
        self.setMinimumWidth(620)
        self.plan = gotek.plan(cat, top_ids)
        self.worker = None
        self.dest = None

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 22, 24, 20)
        v.setSpacing(14)

        n = len(self.plan.disks)
        head = QLabel(f"Copy {n:,} disk{'s' if n != 1 else ''} to a Gotek stick" if n
                      else "Nothing to copy")
        head.setFont(ui_font(20, QFont.Weight.Bold))
        v.addWidget(head)
        sub = _wrap_label("", ui_font(13), "muted")
        if n:
            sub.setText(f"{_mb(self.plan.total)} as plain ADF files, unpacked from ZIP, LHA, DMS "
                        "or ADZ where needed. The stick must be FAT32 formatted.")
        else:
            sub.setText("None of the chosen items holds a floppy disk image a Gotek can use.")
        v.addWidget(sub)

        self.list = QListWidget()
        self.list.setObjectName("diskList")
        self.list.setFont(ui_font(13))
        self.list.setIconSize(QSize(16, 16))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bad = 0
        for d in self.plan.disks:
            it = QListWidgetItem(f"#{d.number:04d}  {d.name}")
            if d.status == "error":
                bad += 1
                it.setIcon(QIcon(icon("problem", 16)))
                it.setToolTip("Has problems, but will be copied as it is:\n" + "\n".join(d.problems[:5]))
            elif d.status == "warning":
                it.setIcon(QIcon(icon("warning", 16)))
            else:
                it.setIcon(QIcon(icon("disk", 16)))
            self.list.addItem(it)
        for num, name, why in self.plan.skipped:
            it = QListWidgetItem(f"#{num or 0:04d}  {name}  —  left out: {why}")
            it.setForeground(C["ink-muted"])
            it.setToolTip(why)
            self.list.addItem(it)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        rows = min(self.list.count(), 8)
        row_h = self.list.sizeHintForRow(0) if self.list.count() else 26
        self.list.setFixedHeight(max(1, rows) * (row_h + 6) + 12)
        v.addWidget(self.list)
        notes = []
        if self.plan.skipped:
            k = len(self.plan.skipped)
            notes.append(f"{k:,} left out (greyed above): hover for the reason.")
        if bad:
            notes.append(f"{bad:,} with problems will be copied as they are; they may not load.")
        if notes:
            v.addWidget(_wrap_label(" ".join(notes), ui_font(12), "muted"))

        # Where to
        where = QLabel("Copy to")
        where.setFont(ui_font(13, QFont.Weight.DemiBold))
        v.addWidget(where)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.dest_box = QComboBox()
        self.dest_box.setFont(ui_font(13))
        self.dest_box.setMinimumHeight(40)
        self.dest_box.activated.connect(self._dest_chosen)
        look = QPushButton("Look again")
        look.setFont(ui_font(13, QFont.Weight.DemiBold))
        look.setToolTip("Look again for USB sticks (after plugging one in)")
        look.clicked.connect(self._fill_dests)
        row.addWidget(self.dest_box, 1)
        row.addWidget(look)
        v.addLayout(row)

        names = QLabel("File names")
        names.setFont(ui_font(13, QFont.Weight.DemiBold))
        v.addWidget(names)
        self.by_name = QRadioButton("Disk names, e.g. “Arcade Pool (1994)(Team 17).adf”, for FlashFloppy firmware")
        self.by_number = QRadioButton("Numbered DSKA0000.ADF, DSKA0001.ADF … for stock Gotek or HxC firmware")
        for r in (self.by_name, self.by_number):
            r.setFont(ui_font(13))
            v.addWidget(r)
        numbered = bool(cat.get_meta("gotek_numbered", False))
        (self.by_number if numbered else self.by_name).setChecked(True)

        self.space = _wrap_label("", ui_font(12), "muted")
        v.addWidget(self.space)

        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        v.addWidget(self.bar)
        self.status = _wrap_label("", ui_font(13))
        self.status.hide()
        v.addWidget(self.status)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.open_btn = QPushButton("Open folder")
        self.open_btn.clicked.connect(lambda: self.dest and QDesktopServices.openUrl(QUrl.fromLocalFile(self.dest)))
        self.open_btn.hide()
        self.close_btn = QPushButton("Cancel")
        self.close_btn.clicked.connect(self._close)
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.setObjectName("primary")
        self.copy_btn.setDefault(True)
        self.copy_btn.clicked.connect(self.start)
        for b in (self.open_btn, self.close_btn, self.copy_btn):
            b.setFont(ui_font(14, QFont.Weight.DemiBold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            btns.addWidget(b)
        v.addLayout(btns)
        self._fill_dests()
        if not n:
            self.copy_btn.setEnabled(False)

    # destination
    def _fill_dests(self):
        last = self.cat.get_meta("gotek_dest", "")
        keep = self.dest
        self.dest_box.clear()
        for mnt, label, free in gotek.find_sticks():
            self.dest_box.addItem(f"{label} — USB stick, {_mb(free)} free", mnt)
        if last and os.path.isdir(last) and self.dest_box.findData(last) < 0:
            self.dest_box.addItem(f"{last} (used last time)", last)
        if keep and os.path.isdir(keep) and self.dest_box.findData(keep) < 0:
            self.dest_box.addItem(keep, keep)
        self.dest_box.addItem("Choose a folder…", self.CHOOSE)
        for want in (keep, last):
            i = self.dest_box.findData(want) if want else -1
            if i >= 0:
                self.dest_box.setCurrentIndex(i)
                break
        else:
            self.dest_box.setCurrentIndex(0)
        self._dest_chosen(self.dest_box.currentIndex())

    def _dest_chosen(self, index):
        data = self.dest_box.itemData(index)
        if data == self.CHOOSE:
            folder = QFileDialog.getExistingDirectory(self, "Copy the disks to this folder",
                                                      self.dest or os.path.expanduser("~"))
            if folder:
                self.dest = folder
                self._fill_dests()
                return
            if self.dest is None:
                self.space.setText("No USB stick found. Plug one in and click Look again, "
                                   "or choose a folder.")
                self.copy_btn.setEnabled(False)
                return
            i = self.dest_box.findData(self.dest)
            self.dest_box.setCurrentIndex(max(i, 0))
            data = self.dest
        self.dest = data
        self._check_space()

    def _check_space(self):
        if not self.dest or not self.plan.disks:
            self.copy_btn.setEnabled(False)
            return
        try:
            free = shutil.disk_usage(self.dest).free
        except OSError:
            self.space.setText("That folder can't be read.")
            self.copy_btn.setEnabled(False)
            return
        if free < self.plan.total:
            self.space.setText(f"Not enough room: the disks need {_mb(self.plan.total)} and "
                               f"there is {_mb(free)} free.")
            self.copy_btn.setEnabled(False)
        else:
            self.space.setText(f"Needs {_mb(self.plan.total)}; {_mb(free)} free there.")
            self.copy_btn.setEnabled(True)

    # copying
    def start(self):
        numbered = self.by_number.isChecked()
        self.cat.set_meta("gotek_dest", self.dest)
        self.cat.set_meta("gotek_numbered", numbered)
        for w in (self.copy_btn, self.dest_box, self.by_name, self.by_number):
            w.setEnabled(False)
        self.close_btn.setText("Stop")
        self.bar.setRange(0, len(self.plan.disks))
        self.bar.setValue(0)
        self.bar.show()
        self.status.show()
        self.worker = CopyWorker(self.db_path, self.plan.disks, self.dest, numbered)
        stick = os.path.basename(self.dest.rstrip("/")) or self.dest
        self.copier = CopierDialog(self, self.cat, "Copying to the Gotek stick", total=len(self.plan.disks))
        self.copier.stop_requested.connect(self._close)
        self.worker.written.connect(lambda title, name, adf: self.copier.add_disk(title, f"{stick}  {name}", adf))
        self.copier.show()
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _progress(self, i, n, name):
        self.bar.setValue(i)
        if name:
            self.status.setText(f"Copying {i + 1:,} of {n:,}: {_breakable(name)}")

    def _done(self, result):
        copied, failed, same = result
        self.worker = None
        bits = [f"Copied {len(copied):,} disk{'s' if len(copied) != 1 else ''} to {self.dest}."]
        if same:
            bits.append(f"{len(same):,} {'were' if len(same) != 1 else 'was'} already there.")
        if failed:
            bits.append(f"{len(failed):,} failed: " + "; ".join(
                f"{d.name} ({why})" for d, why in failed[:3]) + (" …" if len(failed) > 3 else ""))
        if copied and gotek.is_removable(self.dest):
            bits.append("Eject the stick from the file manager before you unplug it.")
        self.status.setText(_breakable(" ".join(bits)))
        self.bar.setValue(self.bar.maximum())
        self.close_btn.setText("Close")
        self.open_btn.show()
        if getattr(self, "copier", None) is not None:
            self.copier.finish(" ".join(bits))

    def _failed(self, err):
        self.worker = None
        self.status.setText(f"Copy failed: {err}")
        self.close_btn.setText("Close")
        if getattr(self, "copier", None) is not None:
            self.copier.finish(f"Copy failed: {err}")

    def _close(self):
        if self.worker is not None:
            self.worker.stop_wanted = True
            self.close_btn.setEnabled(False)
            self.worker.wait(30000)
            self.close_btn.setEnabled(True)
            return
        self.accept()

    def reject(self):          # Esc or the window's close button
        if self.worker is not None:
            self._close()
            return
        super().reject()


class ScanFoldersDialog(QDialog):
    """File > Scan folders…: a folder tree with tick boxes, like a cloud drive's selective sync.
    Ticked folders are scanned with everything in them; unticked ones are left out; a half tick
    means some folders inside are left out. Nothing changes until Save; files are never touched."""

    PATH = Qt.ItemDataRole.UserRole

    def __init__(self, parent, cat):
        super().__init__(parent)
        self.setWindowTitle("Scan folders")
        self.resize(720, 620)
        self.cat = cat
        self.old = cat.selection()
        self.sel = cat.selection()
        self.sources = [folders.norm(s) for s in cat.top_sources()]
        self.changed = False
        self.rescan = False
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(10)
        head = QLabel("Choose the folders TurboCAT scans")
        head.setFont(ui_font(16, QFont.Weight.DemiBold))
        v.addWidget(head)
        note = _wrap_label("Ticked folders are scanned, with every folder inside them. Untick a folder to "
                           "leave it out. A half tick means some folders inside are left out.",
                           ui_font(13), "muted")
        note.setToolTip("Changing this never moves, changes or deletes your files.")
        v.addWidget(with_mark(note))

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Folder", "In catalogue"])
        self.tree.setUniformRowHeights(True)
        hdr = self.tree.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        v.addWidget(self.tree, 1)
        self.summary = QLabel()
        self.summary.setObjectName("muted")
        v.addWidget(self.summary)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save")
        save.setDefault(True)
        save.clicked.connect(self._save)
        row.addWidget(cancel)
        row.addWidget(save)
        v.addLayout(row)

        for path, label in self._tops():
            self.tree.addTopLevelItem(self._node(path, label))
        self.tree.itemExpanded.connect(self._expand)
        self.tree.itemChanged.connect(self._clicked)
        for p in self.sel.roots + self.sel.skips:
            self._reveal(p)
        self._paint()

    # ---- the tree
    def _tops(self):
        """Home, then mounted drives (USB sticks, other disks, network shares), then any scanned
        folder outside those (an unplugged drive shows as not found)."""
        home = folders.norm("~")
        tops = [(home, f"Home ({home})")]
        for vol in QStorageInfo.mountedVolumes():
            p = folders.norm(vol.rootPath())
            win_drive = len(p) <= 3 and p[1:2] == ":"
            if not (win_drive or p.startswith(("/media/", "/mnt/", "/run/media/", "/Volumes/"))):
                continue
            if not vol.isValid() or not vol.isReady() or any(folders.within(p, t) for t, _ in tops):
                continue
            tops.append((p, f"{vol.displayName() or os.path.basename(p) or p} ({p})"))
        for p in self.sel.roots + self.sel.skips:
            if not any(folders.within(p, t) for t, _ in tops):
                tops.append((p, p + ("" if os.path.exists(p) else "   (not found: unplugged or moved?)")))
        return tops

    @staticmethod
    def _subfolders(path):
        try:
            with os.scandir(path) as it:
                names = [e.name for e in it if e.is_dir(follow_symlinks=False)
                         and not e.name.startswith((".", "$"))]
        except OSError:
            return []
        return sorted(names, key=str.lower)

    def _node(self, path, label=None):
        it = QTreeWidgetItem([label or os.path.basename(path) or path, ""])
        it.setData(0, self.PATH, path)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        it.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        n = sum(1 for s in self.sources if folders.within(s, path))
        it.setText(1, f"{n:,}" if n else "")
        if os.path.isdir(path) and readers.looks_like_amiga_folder(path):
            it.setToolTip(0, "An Amiga folder: catalogued as one disk, with everything in it")
        elif self._subfolders(path):
            it.addChild(QTreeWidgetItem([""]))        # placeholder until opened
        return it

    def _expand(self, item):
        if item.childCount() == 1 and item.child(0).data(0, self.PATH) is None:
            item.takeChild(0)
            path = item.data(0, self.PATH)
            self.tree.blockSignals(True)
            for name in self._subfolders(path):
                item.addChild(self._node(os.path.join(path, name)))
            self.tree.blockSignals(False)
            self._paint(item)

    def _reveal(self, path):
        """Open the tree down to this folder, so the ticks that matter are in view."""
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            while it is not None and folders.inside(path, it.data(0, self.PATH)):
                it.setExpanded(True)
                nxt = None
                for j in range(it.childCount()):
                    c = it.child(j)
                    cp = c.data(0, self.PATH)
                    if cp and folders.within(path, cp):
                        nxt = c
                        break
                it = nxt

    def _items(self, top=None):
        stack = [top] if top else [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop()
            if it.data(0, self.PATH):
                yield it
            stack.extend(it.child(j) for j in range(it.childCount()))

    def _paint(self, top=None):
        marks = {"on": Qt.CheckState.Checked, "part": Qt.CheckState.PartiallyChecked,
                 "off": Qt.CheckState.Unchecked}
        self.tree.blockSignals(True)
        for it in self._items(top):
            it.setCheckState(0, marks[self.sel.state(it.data(0, self.PATH))])
        self.tree.blockSignals(False)
        gone = len(self._gone())
        n = len(self.sel.roots)
        text = f"Scanning {n} folder{'s' if n != 1 else ''}" if n else "Nothing is ticked: Rescan has nothing to scan"
        if self.sel.skips:
            k = len(self.sel.skips)
            text += f", leaving out {k} folder{'s' if k != 1 else ''} inside"
        text += "."
        if gone:
            text += f" Unticked folders hold {gone:,} item{'s' if gone != 1 else ''} in the catalogue."
        self.summary.setText(text)

    def _clicked(self, item, col):
        if col != 0:
            return
        path = item.data(0, self.PATH)
        if not path:
            return
        if item.checkState(0) == Qt.CheckState.Checked:
            self.sel.tick(path)
        else:
            self.sel.untick(path)
        self._paint()

    # ---- saving
    def _gone(self):
        return [s for s in self.sources if self.old.included(s) and not self.sel.included(s)]

    def _save(self):
        gone = self._gone()
        if gone:
            box = QMessageBox(self)
            box.setWindowTitle("Scan folders")
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(f"The folders you've unticked hold <b>{len(gone):,}</b> item"
                        f"{'s' if len(gone) != 1 else ''} in the catalogue. Keep them, or take them out?")
            box.setInformativeText("Either way, the files themselves stay where they are. Kept items stay "
                                   "as they are now: a Rescan won't update them or notice if they're deleted.")
            remove = box.addButton("Take them out", QMessageBox.ButtonRole.DestructiveRole)
            keep = box.addButton("Keep them", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(keep)
            box.exec()
            if box.clickedButton() not in (remove, keep):
                return
            if box.clickedButton() is remove:
                self.cat.forget(gone)
        self.cat.save_selection(self.sel)
        self.changed = (self.sel.roots, self.sel.skips) != (self.old.roots, self.old.skips) or bool(gone)
        self.rescan = self.sel.gains(self.old)
        self.accept()


class YearsChart(QWidget):
    """Disks by year, as bars."""

    def __init__(self, years):
        super().__init__()
        self.years = sorted(years.items())
        self.setMinimumHeight(260)
        self.setMouseTracking(True)

    def _bars(self):
        if not self.years:
            return []
        w, h = self.width(), self.height()
        n = len(self.years)
        bw = max(6, (w - 20) // n)
        top = max(c for _, c in self.years)
        return [(QRect(10 + i * bw, h - 24 - int((h - 50) * c / top), bw - 3, int((h - 50) * c / top)), y, c)
                for i, (y, c) in enumerate(self.years)]

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip:
            hit = next(((y, c) for r, y, c in self._bars() if r.left() <= e.pos().x() <= r.right()), None)
            if hit:
                QToolTip.showText(e.globalPos(), f"{hit[0]}: {hit[1]:,} disk{'s' if hit[1] != 1 else ''}", self)
            else:
                QToolTip.hideText()
            return True
        return super().event(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = ui_font(11)
        p.setFont(f)
        fm = QFontMetrics(f)
        bars = self._bars()
        step = max(1, len(bars) // 12)            # every year's label if they fit
        for i, (r, y, c) in enumerate(bars):
            p.fillRect(r, C["accent"])
            if i % step == 0:
                p.setPen(C["ink-muted"])
                p.drawText(QRect(r.left() - 10, self.height() - 20, r.width() + 20, 18),
                           Qt.AlignmentFlag.AlignHCenter, y)
            if r.width() >= fm.horizontalAdvance(str(c)):
                p.setPen(C["ink-soft"])
                p.drawText(QRect(r.left() - 6, r.top() - 18, r.width() + 12, 16),
                           Qt.AlignmentFlag.AlignHCenter, str(c))
        p.end()


class StatsDialog(QDialog):
    """Tools › Collection stats…: who cracked, trained, fixed and hacked your disks, who published
    them, and when, from their TOSEC names. Double-click a name to find its disks."""

    def __init__(self, parent, items, on_find):
        super().__init__(parent)
        self.setWindowTitle("Collection stats")
        self.resize(760, 640)
        self.on_find = on_find
        names = [it.tosec_name or it.file for it in items]
        s = stats.collect(names)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(10)
        head = QLabel("Your collection")
        head.setFont(ui_font(20, QFont.Weight.Bold))
        v.addWidget(head)
        years = sorted(s["years"])
        span = f" · {years[0]}–{years[-1]}" if years else ""
        sub = _wrap_label(f"{s['disks']:,} disks · {len(s['groups']):,} groups · "
                          f"{len(s['publishers']):,} publishers{span}", ui_font(13), "muted")
        sub.setToolTip("Read from each disk's TOSEC name (tags such as [cr Skid Row] or [t +2 Fairlight]); "
                       "disks that aren't identified count by their file names. Spare copies and empty "
                       "files aren't counted.")
        v.addWidget(with_mark(sub))
        from PySide6.QtWidgets import QTabWidget
        tabs = QTabWidget()
        v.addWidget(tabs, 1)

        g = QTreeWidget()
        g.setRootIsDecorated(False)
        g.setHeaderLabels(["#", "Group", "Disks", "Cracked", "Trained", "Fixed", "Hacked"])
        for i, (name, total, c) in enumerate(stats.league(s["groups"]), 1):
            it = QTreeWidgetItem([str(i), stats.full_name(name), str(total)] +
                                 [str(c.get(r, "")) for r in ("cracked", "trained", "fixed", "hacked")])
            it.setData(0, Qt.ItemDataRole.UserRole, name)
            it.setToolTip(1, f"Double-click to find the disks {name} worked on")
            g.addTopLevelItem(it)
        self._tidy(g, 1)
        tabs.addTab(g, "Crackers and groups")

        pub = QTreeWidget()
        pub.setRootIsDecorated(False)
        pub.setHeaderLabels(["#", "Publisher", "Disks"])
        for i, (name, n) in enumerate(s["publishers"].most_common(), 1):
            it = QTreeWidgetItem([str(i), name, str(n)])
            it.setData(0, Qt.ItemDataRole.UserRole, name)
            pub.addTopLevelItem(it)
        self._tidy(pub, 1)
        tabs.addTab(pub, "Publishers")

        tabs.addTab(YearsChart(s["years"]), "Years")
        for tree in (g, pub):
            tree.itemDoubleClicked.connect(lambda it, _c: self._find(it.data(0, Qt.ItemDataRole.UserRole)))

        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("Close")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        row.addWidget(close)
        v.addLayout(row)

    @staticmethod
    def _tidy(tree, stretch):
        tree.setUniformRowHeights(True)
        tree.setAlternatingRowColors(True)
        h = tree.header()
        h.setStretchLastSection(False)
        for c in range(tree.columnCount()):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch if c == stretch
                                   else QHeaderView.ResizeMode.ResizeToContents)

    def _find(self, name):
        if name and self.on_find:
            self.on_find(name)


class SetupDialog(QDialog):
    """Help > Check setup: each part TurboCAT uses, whether it is here, and how to get it."""

    ICON = {setupcheck.OK: "ok", setupcheck.PARTIAL: "warning", setupcheck.MISSING: "problem"}

    def __init__(self, parent, on_identify=None):
        super().__init__(parent)
        self.on_identify = on_identify
        self.setObjectName("dialog")
        self.setWindowTitle("Check setup")
        self.setMinimumSize(760, 620)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 22, 24, 20)
        v.setSpacing(10)
        self.head = QLabel()
        self.head.setFont(ui_font(20, QFont.Weight.Bold))
        v.addWidget(self.head)
        self.sub = _wrap_label("", ui_font(13), "muted")
        v.addWidget(self.sub)
        self.area = SteadyScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        v.addWidget(self.area, 1)
        buttons = QHBoxLayout()
        again = QPushButton("Check again")
        again.setToolTip("Look again, e.g. after installing something")
        again.clicked.connect(self.fill)
        close = QPushButton("Close")
        close.setObjectName("primary")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        for b in (again, close):
            b.setFont(ui_font(13, QFont.Weight.DemiBold))
        buttons.addWidget(again)
        buttons.addStretch(1)
        buttons.addWidget(close)
        v.addLayout(buttons)
        self.fill()

    def fill(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.checks = setupcheck.run()
        finally:
            QApplication.restoreOverrideCursor()
        win = self.parent()
        self.feats = (win.setup_features(self.checks) if hasattr(win, "setup_features")
                      else setupcheck.features(self.checks))
        gaps = [f for f in self.feats if f.status != setupcheck.OK]
        self.head.setText("Everything works on this computer." if not gaps else
                          f"{len(gaps)} feature{'s' if len(gaps) > 1 else ''} not fully working yet")
        self.sub.setText(f"On this computer ({setupcheck.platform_name()}). First what works, then the "
                         "parts TurboCAT uses: each missing part says how to get it.")
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 4, 8, 4)
        lay.setSpacing(8)
        lay.addWidget(self._section("WHAT WORKS"))
        for f in self.feats:
            lay.addWidget(self._feature_row(f))
        lay.addSpacing(10)
        lay.addWidget(self._section("THE PARTS TURBOCAT USES"))
        for c in self.checks:
            lay.addWidget(self._row(c))
        lay.addStretch(1)
        self.area.setWidget(body)

    def _section(self, text):
        lab = QLabel(text)
        lab.setObjectName("muted")
        lab.setFont(ui_font(12, QFont.Weight.DemiBold))
        return lab

    def _feature_row(self, f):
        """One line per feature: a mark, its name, and what that means for this collection."""
        row = QFrame()
        h = QHBoxLayout(row)
        h.setContentsMargins(4, 2, 4, 2)
        h.setSpacing(10)
        pic = QLabel()
        ico = {setupcheck.OK: "ok", setupcheck.PARTIAL: "warning"}.get(f.status, "problem")
        pic.setPixmap(icon(ico if f.important or f.status == setupcheck.OK else "warning", 18))
        pic.setFixedSize(18, 18)
        h.addWidget(pic, 0, Qt.AlignmentFlag.AlignTop)
        text = _wrap_label(f"<b>{_esc(f.name)}</b> — {_esc(f.effect)}", ui_font(13))
        text.setTextFormat(Qt.TextFormat.RichText)
        h.addWidget(text, 1)
        missing = [c.name for c in self.checks if c.name in f.needs and c.status != setupcheck.OK]
        guide = setupcheck.guide(f.name)
        row.setToolTip("\n\n".join(x for x in (
            f.detail, guide, "Uses: " + ", ".join(f.needs) + (
                "\nMissing: " + ", ".join(missing) + " (see below for how to get it)" if missing else ""))
            if x))
        h.addWidget(HoverMark(row), 0, Qt.AlignmentFlag.AlignTop)
        return row

    def _row(self, c):
        box = QFrame()
        box.setObjectName("note_neutral" if c.status == setupcheck.OK else
                          ("note_warn" if c.status == setupcheck.PARTIAL or not c.important else "note_problem"))
        h = QHBoxLayout(box)
        h.setContentsMargins(12, 10, 12, 10)
        h.setSpacing(10)
        pic = QLabel()
        pic.setPixmap(icon(self.ICON[c.status] if c.important or c.status == setupcheck.OK else "warning", 20))
        pic.setFixedSize(20, 20)
        h.addWidget(pic, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(3)
        title = _wrap_label(f"<b>{_esc(c.name)}</b> — {_esc(c.purpose)}", ui_font(13))
        title.setTextFormat(Qt.TextFormat.RichText)
        col.addWidget(title)
        if c.detail:
            col.addWidget(_wrap_label(("Found: " if c.status == setupcheck.OK else "") + c.detail, ui_font(12)))
        if c.status != setupcheck.OK:
            if c.without:
                col.addWidget(_wrap_label(f"Without it: {c.without}.", ui_font(12)))
            if c.advice:
                col.addWidget(_wrap_label(c.advice, ui_font(12)))
            actions = QHBoxLayout()
            actions.setSpacing(8)
            if c.command:
                cmd = QLineEdit(c.command)
                cmd.setReadOnly(True)
                cmd.setFont(data_font(12))
                cmd.setCursorPosition(0)
                copy = QPushButton("Copy")
                copy.setObjectName("small")
                copy.setToolTip("Copy the command, then paste it into a terminal")
                copy.clicked.connect(lambda _=False, t=c.command, b=copy: (
                    QGuiApplication.clipboard().setText(t), b.setText("Copied")))
                actions.addWidget(cmd, 1)
                actions.addWidget(copy)
            if c.url:
                web = QPushButton("Open website")
                web.setObjectName("small")
                web.setToolTip(c.url)
                web.clicked.connect(lambda _=False, u=c.url: QDesktopServices.openUrl(QUrl(u)))
                actions.addWidget(web)
            if "identify" in c.tags and self.on_identify:
                go = QPushButton("Identify disks online…")
                go.setObjectName("small")
                go.clicked.connect(lambda: (self.accept(), self.on_identify()))
                actions.addWidget(go)
            if not c.command:
                actions.addStretch(1)
            if actions.count():
                col.addLayout(actions)
        h.addLayout(col, 1)
        guide = setupcheck.guide(c.name)
        if guide:
            box.setToolTip(guide)
            h.addWidget(HoverMark(box), 0, Qt.AlignmentFlag.AlignTop)
        return box


class RenameDialog(QDialog):
    """Show the files that would be renamed to their TOSEC names; rename the ticked ones."""

    LOG = os.path.join(paths.data_dir(), "renames.csv")

    def __init__(self, parent, plan):
        super().__init__(parent)
        self.plan = plan
        self.setObjectName("dialog")
        self.setWindowTitle("Rename files to their proper names")
        self.setMinimumSize(820, 460)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 22, 24, 20)
        v.setSpacing(12)
        head = QLabel(f"Rename {_n(len(plan), 'file')} to {'their' if len(plan) > 1 else 'its'} TOSEC "
                      "name?")
        head.setFont(ui_font(18, QFont.Weight.Bold))
        v.addWidget(head)
        v.addWidget(_wrap_label(
            "These disks were identified by their checksums. Only the names change: the files stay "
            "in their folders, their contents are untouched, and TurboCAT's catalogue follows them. "
            "Untick any you want to keep as they are. Files in a synced folder (such as Dropbox) "
            f"are renamed there too. A list of every rename is kept in {self.LOG}.",
            ui_font(13), "muted"))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Now", "Will be"])
        self.tree.setRootIsDecorated(False)
        self.tree.setFont(ui_font(12))
        for it, old, new in plan:
            row = QTreeWidgetItem([os.path.basename(old), os.path.basename(new)])
            row.setCheckState(0, Qt.CheckState.Checked)
            row.setToolTip(0, old)
            row.setToolTip(1, new)
            self.tree.addTopLevelItem(row)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.tree.setColumnWidth(0, 260)
        v.addWidget(self.tree, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("Rename")
        ok.setObjectName("primary")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        for b in (cancel, ok):
            b.setFont(ui_font(13, QFont.Weight.DemiBold))
            buttons.addWidget(b)
        v.addLayout(buttons)

    def apply(self, cat):
        """Rename the ticked files and update the catalogue. Returns (renamed, failed)."""
        return rename_files(cat, [(old, new) for i, (it, old, new) in enumerate(self.plan)
                                  if self.tree.topLevelItem(i).checkState(0) == Qt.CheckState.Checked])


def rename_files(cat, moves):
    """Rename files [(old path, new path)], keep the catalogue in step and log each rename in
    renames.csv. A file whose new name is taken is left as it is. Returns (renamed, failed)."""
    import csv
    done = failed = 0
    moved = {}
    for old, new in moves:
        if os.path.exists(new) and not identify._same_file(old, new):
            failed += 1
            continue
        try:
            os.rename(old, new)
        except OSError:
            failed += 1
            continue
        cat.db.execute("UPDATE media SET source=? WHERE source=?", (new, old))
        moved[old] = new
        done += 1
    cat.db.commit()
    # Choices remembered by path (which copy or version to show) follow the files.
    for key in (dupes.CHOICES, vers.CHOICES):
        c = cat.get_meta(key, {}) or {}
        if any(p in moved for p in c.values()):
            cat.set_meta(key, {k: moved.get(p, p) for k, p in c.items()})
    if moved:
        log = RenameDialog.LOG
        os.makedirs(os.path.dirname(log), exist_ok=True)
        new_log = not os.path.exists(log)
        with open(log, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new_log:
                w.writerow(["When", "Old name", "New name"])
            for old, new in moved.items():
                w.writerow([time.strftime("%Y-%m-%d %H:%M"), old, new])
    return done, failed


def show_in_file_manager(path):
    """The file picked out in its folder; or, where that isn't possible, the folder opened."""
    if os.path.isfile(path) and reveal.show(path):
        return
    QDesktopServices.openUrl(QUrl.fromLocalFile(path if os.path.isdir(path) else os.path.dirname(path)))


class PlaceDialog(QDialog):
    """Disk › Where I keep it…: where the real disk is, for one disk or many at once."""

    def __init__(self, parent, disks, known=()):
        super().__init__(parent)
        self.disks = disks
        self.setObjectName("dialog")
        self.setWindowTitle("Where I keep it")
        self.setMinimumWidth(520)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 22, 24, 20)
        v.setSpacing(12)
        head = QLabel("Where I keep it")
        head.setFont(ui_font(18, QFont.Weight.Bold))
        v.addWidget(head)
        what = _title_line(disks[0]) if len(disks) == 1 else f"these {len(disks):,} disks"
        lab = _wrap_label(f"Where do you keep the real disk of {what}?" if len(disks) == 1 else
                          f"Where do you keep {what}?", ui_font(13, QFont.Weight.DemiBold))
        lab.setTextFormat(Qt.TextFormat.PlainText)
        v.addWidget(lab)
        now = {d.place for d in disks}
        self.box = QComboBox()
        self.box.setEditable(True)
        self.box.setFont(ui_font(13))
        self.box.addItems(list(known))
        self.box.setEditText(now.pop() if len(now) == 1 else "")
        self.box.lineEdit().setPlaceholderText(
            "They are in different places now: type one for all of them" if now else "e.g. Box 3, no. 12")
        self.box.editTextChanged.connect(self._changed)
        v.addWidget(self.box)
        hint = _wrap_label("It shows in the list and in TurboView, and searching for it finds "
                           "everything kept there. It stays with the disk if its file moves.",
                           ui_font(12), "muted")
        v.addWidget(hint)
        buttons = QHBoxLayout()
        self.forget_btn = QPushButton("Remove")
        self.forget_btn.setToolTip("Forget where it is kept")
        self.forget_btn.setVisible(any(d.place for d in disks))
        self.forget_btn.clicked.connect(self._forget)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton("Save")
        self.ok.setObjectName("primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        for b in (self.forget_btn, cancel, self.ok):
            b.setFont(ui_font(13, QFont.Weight.DemiBold))
        buttons.addWidget(self.forget_btn)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok)
        v.addLayout(buttons)
        self.forget = False
        self._changed()
        self.box.setFocus()
        self.box.lineEdit().selectAll()

    def _changed(self, *_):
        self.ok.setEnabled(bool(places.tidy(self.box.currentText())))

    def _forget(self):
        self.forget = True
        self.accept()

    def apply(self, cat):
        """Keep the place for every chosen disk. Returns a line for the window to show."""
        place = "" if self.forget else places.tidy(self.box.currentText())
        places.set_place(cat, {d.key for d in self.disks}, place)
        what = _title_line(self.disks[0]) if len(self.disks) == 1 else f"{len(self.disks):,} disks"
        return f"{what} kept: {place}" if place else f"Forgot where {what} {'is' if len(self.disks) == 1 else 'are'} kept"


class NameDialog(QDialog):
    """Disk › Name this disk…: give one of your own disks a name, and its file too if you like."""

    def __init__(self, parent, item):
        super().__init__(parent)
        self.item = item
        self.setObjectName("dialog")
        self.setWindowTitle("Name this disk")
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 22, 24, 20)
        v.setSpacing(12)
        head = QLabel("Name this disk")
        head.setFont(ui_font(18, QFont.Weight.Bold))
        v.addWidget(head)
        tosec = item.tosec_name if item.tosec_name and item.identified_by != "named by you" else ""
        intro = ("For your own disks, which no list knows: the name shows in the list, in searches "
                 "and in TurboView, and stays with the disk by its contents if the file moves.")
        if tosec:
            intro += f" TOSEC calls this disk {tosec}; your name will be shown instead."
        lab = _wrap_label(intro, ui_font(13), "muted")
        lab.setTextFormat(Qt.TextFormat.PlainText)
        v.addWidget(lab)
        title, year, by, disk = ownnames.split(item.tosec_name if item.identified_by == "named by you" else "")
        if not title:
            title = item.title if item.title and item.title not in ("Non-DOS data disk", "Empty") \
                and not item.title.lower().startswith(("non-dos", "ndos")) else name_parts(item.file)[0]
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.title_box = QLineEdit(title)
        self.title_box.setPlaceholderText("e.g. My Deluxe Paint pictures")
        self.year_box = QLineEdit(year)
        self.year_box.setPlaceholderText("e.g. 1992 (optional)")
        self.year_box.setMaximumWidth(160)
        self.by_box = QLineEdit(by)
        self.by_box.setPlaceholderText("who made it, e.g. your name (optional)")
        self.disk_box = QLineEdit(disk)
        self.disk_box.setPlaceholderText("e.g. Disk 1 of 3 (optional)")
        self.disk_box.setMaximumWidth(220)
        for row, (label, box) in enumerate((("Name", self.title_box), ("Year", self.year_box),
                                             ("By", self.by_box), ("Disk", self.disk_box))):
            a = QLabel(label)
            a.setFont(ui_font(13, QFont.Weight.DemiBold))
            box.setFont(ui_font(13))
            box.textChanged.connect(self._preview)
            grid.addWidget(a, row, 0)
            grid.addWidget(box, row, 1)
        v.addLayout(grid)
        self.rename_box = QCheckBox("Rename the file too")
        self.rename_box.setFont(ui_font(13, QFont.Weight.DemiBold))
        can = item.type != "Folder" and os.path.isfile(item.path)
        self.rename_box.setChecked(bool(can))
        self.rename_box.setEnabled(bool(can))
        self.rename_box.toggled.connect(self._preview)
        v.addWidget(self.rename_box)
        self.preview = _wrap_label("", ui_font(12), "muted")
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        v.addWidget(self.preview)
        buttons = QHBoxLayout()
        self.forget_btn = QPushButton("Remove my name")
        self.forget_btn.setVisible(item.identified_by == "named by you")
        self.forget_btn.setToolTip("Show the disk under its file name again (the file isn't renamed back)")
        self.forget_btn.clicked.connect(self._forget)
        buttons.addWidget(self.forget_btn)
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton("Save name")
        self.ok.setObjectName("primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        for b in (self.forget_btn, cancel, self.ok):
            b.setFont(ui_font(13, QFont.Weight.DemiBold))
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok)
        v.addLayout(buttons)
        self.forget = False
        self._preview()
        self.title_box.setFocus()
        self.title_box.selectAll()

    def name(self):
        return ownnames.full_name(self.title_box.text(), self.year_box.text(), self.by_box.text(),
                                  self.disk_box.text())

    def target(self):
        """The file's new path, if it is to be renamed and the name changes it."""
        name = self.name()
        if not (name and self.rename_box.isChecked() and self.rename_box.isEnabled()):
            return None
        new = ownnames.new_path(self.item.path, name)
        return new if new != self.item.path else None

    def _preview(self, *_):
        name = self.name()
        self.ok.setEnabled(bool(name))
        if not name:
            self.preview.setText("Type a name.")
            return
        lines = [f"Shown as: {name_parts(name)[0]}" + (" · " + " · ".join(name_parts(name)[1])
                                                        if name_parts(name)[1] else "")]
        new = self.target()
        if new:
            taken = os.path.exists(new) and not identify._same_file(new, self.item.path)
            lines.append(f"File: {os.path.basename(self.item.path)}  →  {os.path.basename(new)}"
                         + ("  (that name is taken in this folder, so the file keeps its name)" if taken else ""))
        elif self.rename_box.isEnabled() and not self.rename_box.isChecked():
            lines.append(f"The file keeps its name: {os.path.basename(self.item.path)}")
        elif not self.rename_box.isEnabled():
            lines.append("The name is kept in TurboCAT's catalogue only (this isn't a file of its own).")
        self.preview.setText("\n".join(lines))

    def _forget(self):
        self.forget = True
        self.accept()

    def apply(self, cat):
        """Keep the name (by the disk's contents) and rename the file if asked. Returns a line for
        the window to show."""
        if self.forget:
            ownnames.set_name(cat, self.item.key, "")
            return f"{self.item.file} shows under its file name again"
        name = self.name()
        ownnames.set_name(cat, self.item.key, name)
        new = self.target()
        if new:
            done, failed = rename_files(cat, [(self.item.path, new)])
            if done:
                return f"Named {name} · file renamed to {os.path.basename(new)}"
            return f"Named {name} · the file couldn't be renamed (that name is taken, or the folder is read-only)"
        return f"Named {name}"


class FeedbackDialog(QDialog):
    """Help › Report a problem… / Suggest an idea…: a few boxes for the tester's words, the
    technical details TurboCAT adds, and the exact text shown before it goes anywhere. Open report
    opens the browser at a new GitHub issue with it all filled in; Copy details is for anyone
    without a GitHub account (paste it in an email or a forum post)."""

    BOXES = {"problem": [("what", "What were you doing?", "e.g. Scanning my Amiga folder, then pressing Play"),
                         ("happened", "What happened?", "e.g. The emulator started with a black screen"),
                         ("expected", "What did you expect?", "e.g. The game to start")],
             "idea": [("idea", "Your idea", "What would you like TurboCAT to do?"),
                      ("why", "Why it would help", "What would it make easier? (optional)")],
             # TurboView on a real Amiga: new, so every report of how it went helps
             "amiga": [("amiga", "Your Amiga",
                        "e.g. A1200, Kickstart 3.1, 2 MB, Gotek and a CF hard drive; or A500, 1.3, 1 MB, floppies"),
                       ("tried", "What you tried",
                        "e.g. booted the TurboView disks; installed on the hard drive; updated after a scan"),
                       ("went", "How it went",
                        "What worked, what didn't or was confusing, and roughly how long things took")]}
    TITLES = {"problem": "Report a problem", "idea": "Suggest an idea",
              "amiga": "How TurboView went on your Amiga"}
    EXAMPLES = {"problem": "e.g. Worms asks for disk 3", "idea": "e.g. Show the year in the list",
                "amiga": "e.g. Installed on my A1200: works, file search takes 20 seconds"}

    def __init__(self, parent, kind="problem", error="", items=None, happened=""):
        super().__init__(parent)
        self.kind = kind
        self.setObjectName("dialog")
        self.setWindowTitle(self.TITLES[kind])
        self.setMinimumWidth(640)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(8)
        head = QLabel(self.windowTitle())
        head.setFont(ui_font(18, QFont.Weight.Bold))
        v.addWidget(head)
        v.addWidget(_wrap_label(
            "This goes to TurboCAT's page on GitHub, where the people working on it see it. "
            "<b>Open report</b> opens your browser with it filled in: check it, then press "
            "<b>Submit</b> there (a free GitHub account is needed). No account? <b>Copy details</b> "
            f"and email it to {CONTACT}, or post it in a forum instead.", ui_font(13), "muted"))
        v.addSpacing(4)
        v.addWidget(QLabel("<b>Sum it up in one line</b> (this becomes its title)"))
        self.title = QLineEdit()
        self.title.setPlaceholderText(self.EXAMPLES[kind])
        v.addWidget(self.title)
        self.boxes = {}
        for key, label, hint in self.BOXES[kind]:
            v.addWidget(QLabel(label))
            box = QPlainTextEdit()
            box.setPlaceholderText(hint)
            box.setFixedHeight(64)
            box.setTabChangesFocus(True)
            v.addWidget(box)
            self.boxes[key] = box
        try:
            checks = setupcheck.run()
        except Exception:
            checks = None
        self.tech = feedback.details(checks, items)
        if error:
            self.tech += "\n\nError:\n" + error
            self.boxes["happened"].setPlainText(happened or "TurboCAT stopped with an error (its details are below).")
        elif happened:
            self.boxes["happened"].setPlainText(happened)
        sent = QLabel("What will be sent")
        with_tip = with_mark(sent)
        sent.setToolTip("Exactly what goes in the report. Your home folder is shown as ~ and your user "
                        "name is taken out; no file lists or catalogue are sent.")
        v.addSpacing(4)
        sent_row = QHBoxLayout()
        sent_row.setContentsMargins(0, 0, 0, 0)
        sent_row.addWidget(with_tip, 1)
        self.privacy_link = QLabel(f"<a href='privacy' style='color:{C['accent'].name()}; "
                                   "text-decoration:none'>Privacy</a>")
        self.privacy_link.setFont(ui_font(12, QFont.Weight.DemiBold))
        self.privacy_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.privacy_link.setToolTip("What TurboCAT sends, what it never does, and what it keeps")
        self.privacy_link.linkActivated.connect(lambda _l: show_privacy(self))
        sent_row.addWidget(self.privacy_link)
        v.addLayout(sent_row)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFont(data_font(11))
        self.preview.setMinimumHeight(140)
        v.addWidget(self.preview, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.copy_btn = QPushButton("Copy details")
        self.copy_btn.clicked.connect(self.copy)
        self.open_btn = QPushButton("Open report")
        self.open_btn.setObjectName("primary")
        self.open_btn.clicked.connect(self.open_report)
        for b in (cancel, self.copy_btn, self.open_btn):
            buttons.addWidget(b)
        v.addLayout(buttons)
        self.title.textChanged.connect(self._update)
        for box in self.boxes.values():
            box.textChanged.connect(self._update)
        self._update()

    def fields(self):
        return {k: feedback.scrub(b.toPlainText()) for k, b in self.boxes.items()}

    def report_title(self):
        t = self.title.text().strip()
        if not t:
            first = next((x for x in self.fields().values() if x.strip()), "")
            t = first.strip().splitlines()[0][:70] if first.strip() else ""
        return feedback.scrub(t)

    def text(self):
        return f"{self.report_title()}\n\n" + feedback.body(self.kind, self.fields(), self.tech)

    def _update(self):
        self.preview.setPlainText(self.text())
        self.open_btn.setEnabled(bool(self.report_title()))

    def copy(self):
        QGuiApplication.clipboard().setText(self.text())
        self.copy_btn.setText("Copied")

    def open_report(self):
        QGuiApplication.clipboard().setText(self.text())      # in case the link has to be cut short
        QDesktopServices.openUrl(QUrl(feedback.issue_url(self.kind, self.report_title(),
                                                          self.fields(), self.tech)))
        self.accept()


class RealAmigaDialog(QDialog):
    """Tools › TurboView on a real Amiga…: the two ways to get TurboView onto a real Amiga, each
    with what to do on the Amiga, and buttons that make what is needed."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.cat = win.cat
        self.folder = self.cat.get_meta("turboview_dir") or turboview.default_folder()
        self.setObjectName("dialog")
        self.setWindowTitle("TurboView on a real Amiga")
        self.setMinimumWidth(660)
        # The explanation scrolls; the result line and the buttons stay put, so a small screen
        # (or a big font) never pushes them off the bottom.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 14)
        outer.setSpacing(8)
        area = SteadyScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        area.setWidget(body)
        outer.addWidget(area, 1)
        self.area = area
        v = QVBoxLayout(body)
        v.setContentsMargins(26, 22, 26, 4)
        v.setSpacing(8)
        head = QLabel("TurboView on a real Amiga")
        head.setFont(ui_font(20, QFont.Weight.Bold))
        v.addWidget(head)
        v.addWidget(_wrap_label(
            "TurboView lists and searches your collection on an Amiga, so on your real Amiga you can "
            "look up which disk or Gotek image holds the game or tool you want. There are two ways "
            "to get it there.", ui_font(13), "muted"))

        def section(title, sub):
            v.addSpacing(10)
            t = QLabel(title)
            t.setFont(ui_font(15, QFont.Weight.DemiBold))
            v.addWidget(t)
            v.addWidget(_wrap_label(sub, ui_font(12), "muted"))

        def steps(lines):
            lab = _wrap_label("".join(f"<p style='margin:4px 0'><b>{i}.</b> {t}</p>"
                                      for i, t in enumerate(lines, 1)), ui_font(13))
            lab.setTextFormat(Qt.TextFormat.RichText)
            v.addWidget(lab)

        section("1. TurboView floppies", "Easiest if you have a Gotek, or can write floppies on this "
                                         "computer. Works on any Amiga, Kickstart 1.3 or later.")
        steps(["TurboCAT makes two disks that start TurboView by themselves: <b>TurboView.adf</b> (disk 1: "
               "your disks and what is on each) and <b>TurboView2.adf</b> (disk 2: for searching every file "
               "name quickly).",
               "Put them on your Gotek's USB stick (the button below does it), or write them to real "
               "floppies with a USB floppy tool such as Greaseweazle.",
               "On the Amiga, choose disk 1 on the Gotek (or put the floppy in) and switch on, and type a "
               "name to search. To search for a file on any disk, boot disk 2. With two drives, put "
               "one in each: TurboView uses both. Already on Workbench? Insert a disk and double-click "
               "its TurboView icon, and keep it open beside your other work."])
        row = QHBoxLayout()
        self.gotek_btn = QPushButton("Copy both to Gotek stick")
        self.gotek_btn.setObjectName("primary")
        self.gotek_btn.clicked.connect(self.to_gotek)
        save = QPushButton("Save disk images…")
        save.clicked.connect(self.save_floppy)
        row.addWidget(self.gotek_btn)
        row.addWidget(save)
        row.addStretch(1)
        v.addLayout(row)
        sticks = gotek.find_sticks()
        self.stick = sticks[0][0] if sticks else None
        self.gotek_btn.setEnabled(self.stick is not None)
        self.gotek_btn.setToolTip(f"Copies TurboView.adf and TurboView2.adf to {self.stick}" if self.stick else
                                  "Plug in your Gotek's USB stick first (FAT32), then open this again")

        size = sum(os.path.getsize(os.path.join(self.folder, n)) for n in turboview.CATALOGUE_FILES
                   if os.path.exists(os.path.join(self.folder, n)))
        section("2. On your hard drive (experimental)",
                f"The full TurboView, with the list of every file on every disk "
                f"({_short_size(size) if size else 'a few MB'}): no limits, and quick searches.")
        note = _wrap_label(
            "<b>New, and not yet tried on a real Amiga.</b> It's meant for an A1200, or any Amiga with "
            "Kickstart 2.04 or later and a hard drive: there TurboView runs in a window on Workbench, "
            "with its own icon, and offers to update itself. On a Kickstart 1.3 A500 it can only run "
            "from the Shell, and installing there is untested. If you try it, please tell us how it went.",
            ui_font(12))
        note.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(note)
        steps(["Make the floppies above. Start your Amiga from its hard drive, put disk 1 in a drive, "
               "open a Shell and type <code>TurboView:TurboView INSTALL DH0:TurboCAT</code> (with your own "
               "drive and drawer). It copies everything, asks for disk 2 when it needs it, and unpacks "
               "the list of files: a few minutes on an A500.",
               "Then double-click <b>TurboView</b> in its drawer. To have it open every time Workbench "
               "starts (Kickstart 2.0 and later), drag its icon into <b>WBStartup</b>. From a Shell: "
               "<code>DH0:TurboCAT/TurboView DH0:TurboCAT</code>.",
               "Or, if your Amiga can read a FAT32 card or stick (with fat95 or similar) or is on a "
               "network: save the files below and copy the <b>TurboCAT</b> drawer across instead."])
        row = QHBoxLayout()
        files = QPushButton("Save files to a folder…")
        files.clicked.connect(self.save_files)
        row.addWidget(files)
        row.addStretch(1)
        v.addLayout(row)

        v.addStretch(1)
        self.result = _wrap_label("After a scan, make the disks again, so TurboView knows about new disks: "
                                  "on a Gotek they replace the old ones. An installed TurboView notices "
                                  "the new disk 1 in a drive and offers to update itself.",
                                  ui_font(12), "muted")
        self.result.setTextFormat(Qt.TextFormat.RichText)
        self.result.setContentsMargins(26, 0, 26, 0)
        outer.addWidget(self.result)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(26, 0, 26, 0)
        tell = QPushButton("Tell us how it went…")
        tell.setToolTip("TurboView on a real Amiga is new: what worked, what didn't, and on which Amiga")
        tell.clicked.connect(lambda: self.win.report("amiga"))
        bottom.addWidget(tell)
        bottom.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        outer.addLayout(bottom)
        self._fit_screen(body)

    def _fit_screen(self, body):
        """As tall as the explanation needs, but never taller than the screen it opens on."""
        screen = (self.parent().screen() if self.parent() is not None else None) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry().height() if screen else 800
        want = body.sizeHint().height() + 150             # the result line, the buttons, the frame
        self.resize(max(self.minimumWidth(), body.sizeHint().width()), min(want, avail - 60))

    def _fresh(self):
        """TurboView's catalogue written just now, so it has the latest scan and favourites."""
        w = getattr(self.win, "tv_worker", None)
        if w is not None:
            w.wait(60000)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            turboview.export(self.cat, load_items(self.cat), self.folder)
        finally:
            QApplication.restoreOverrideCursor()

    def _floppies(self, path1, path2):
        """Both disks; returns disk 1's result (with search=False if disk 2 couldn't be made)."""
        try:
            self._fresh()
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                r = turboview.make_floppy(self.folder, path1)
                try:
                    turboview.make_search_floppy(self.folder, path2)
                    r["search"] = True
                except ValueError as ex:
                    r["search"], r["search_why"] = False, str(ex)
                return r
            finally:
                QApplication.restoreOverrideCursor()
        except Exception as ex:
            QMessageBox.warning(self, "TurboView floppies", f"The disk images couldn't be made: {ex}")
            return None

    def _show_copier(self, paths, r, where):
        """The copier screen, showing the TurboView disks just written."""
        cop = self.copier = CopierDialog(self, self.cat, "Writing the TurboView disks",
                                         total=2 if r.get("search") else 1)
        titles = ("TurboView (disk 1)", "TurboView2 (disk 2, search)")
        for title, path in zip(titles, paths if r.get("search") else paths[:1]):
            with open(path, "rb") as f:
                cop.add_disk(title, f"{where}  {os.path.basename(path)}", f.read())
        cop.finish(re.sub(r"<[^>]+>", "", self._contents_note(r)))
        cop.show()

    def _say(self, text):
        self.result.setText(text)
        self.result.setObjectName("")
        self.result.style().unpolish(self.result)
        self.result.style().polish(self.result)

    def _contents_note(self, r):
        if not r.get("search", True):
            return f"Disk 2 couldn't be made ({_esc(r.get('search_why', ''))}), so only disk 1 is there."
        if r.get("files") == "packed":
            return ("Disk 1 has the list of every file too, packed to fit, so TurboView can show what is on "
                    "each disk; disk 2 searches every file name quickly.")
        return ("It has the list of every file too, so TurboView can show what is on each disk."
                if r["with_files"] else
                "The list of every file on every disk is too big for a floppy, so TurboView shows each "
                "disk's name, type and problems, but not what is on it; the files for your hard drive "
                "have everything.")

    def to_gotek(self):
        numbered = bool(self.cat.get_meta("gotek_numbered", False))
        if numbered:                       # an update reuses the old TurboView disks' numbers
            names = tuple(turboview.gotek_slots(self.stick))
        else:
            names = (turboview.FLOPPY_NAME, turboview.SEARCH_FLOPPY_NAME)
        paths = [os.path.join(self.stick, n) for n in names]
        r = self._floppies(*paths)
        if r:
            self._show_copier(paths, r, os.path.basename(self.stick.rstrip("/")) or self.stick)
            pick = (f"image number {int(names[0][4:8])} (disk 1; disk 2 is number {int(names[1][4:8])})"
                    if numbered else f"{names[0]} (disk 1; disk 2 is {names[1]})")
            self._say(f"<b>Copied to {_esc(self.stick)}.</b> On the Amiga, choose {pick} on the Gotek and "
                      f"switch on. {self._contents_note(r)} Eject the stick safely before unplugging it.")

    def save_floppy(self):
        dest = QFileDialog.getExistingDirectory(self, "Where to save the two TurboView disk images",
                                                os.path.expanduser("~"))
        if dest:
            paths = [os.path.join(dest, n) for n in (turboview.FLOPPY_NAME, turboview.SEARCH_FLOPPY_NAME)]
            r = self._floppies(*paths)
            if r:
                self._show_copier(paths, r, os.path.basename(dest) or dest)
                self._say(f"<b>Saved {turboview.FLOPPY_NAME} and {turboview.SEARCH_FLOPPY_NAME} in "
                          f"{_esc(dest)}.</b> {self._contents_note(r)}")

    def save_files(self):
        dest = QFileDialog.getExistingDirectory(self, "Where to put the TurboCAT drawer", os.path.expanduser("~"))
        if not dest:
            return
        try:
            self._fresh()
            out = turboview.copy_files(self.folder, dest)
        except Exception as ex:
            QMessageBox.warning(self, "TurboView files", f"The files couldn't be saved: {ex}")
            return
        self._say(f"<b>Saved the TurboCAT drawer in {_esc(dest)}.</b> Copy it to the Amiga's hard drive, "
                  "then start it from the Shell: <code>DH0:TurboCAT/TurboView DH0:TurboCAT</code>.")


class PrivacyDialog(QDialog):
    """Help › Privacy: what TurboCAT sends, what it never does, and what it keeps (privacy.py)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("dialog")
        self.setWindowTitle("Privacy")
        self.setMinimumSize(620, 560)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(10)
        head = QLabel("Privacy")
        head.setFont(ui_font(20, QFont.Weight.Bold))
        v.addWidget(head)
        area = SteadyScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        self.text = QLabel(privacy.rich_text(C["accent"].name()))
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setWordWrap(True)
        self.text.setFont(ui_font(13))
        self.text.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.text.setContentsMargins(0, 0, 12, 0)
        area.setWidget(self.text)
        v.addWidget(area, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("Close")
        close.setObjectName("primary")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        row.addWidget(close)
        v.addLayout(row)


def show_privacy(parent):
    dlg = PrivacyDialog(parent)
    dlg.exec()
    dlg.deleteLater()


class IdeaNudge(QFrame):
    """The one-off reminder of the suggestion box: a small note above the status bar's
    "Got an idea?" link. Clicking anywhere else closes it."""

    def __init__(self, parent, on_idea):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("ideaNudge")
        self.setStyleSheet("QFrame#ideaNudge { background: #ffffe1; border: 1px solid #000000; }"
                           " QLabel { color: #000000; background: transparent; }")
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        words = QLabel("<b>Got ideas for TurboCAT?</b><br>You've used it a few times now. If there's "
                       "something you'd like it to do, or something that could be easier, the people "
                       "working on it would like to hear. <b>Got an idea?</b>, at the bottom of the "
                       "window, is always there.")
        words.setWordWrap(True)
        words.setFixedWidth(360)
        words.setFont(ui_font(12))
        v.addWidget(words)
        row = QHBoxLayout()
        row.addStretch(1)
        later = QPushButton("Not now")
        later.clicked.connect(self.close)
        go = QPushButton("Suggest an idea…")
        go.setObjectName("primary")
        go.clicked.connect(lambda: (self.close(), on_idea()))
        for b in (later, go):
            b.setFont(ui_font(12, QFont.Weight.DemiBold))
            row.addWidget(b)
        v.addLayout(row)

    def show_above(self, widget):
        self.adjustSize()
        at = widget.mapToGlobal(QPoint(widget.width(), 0))
        self.move(at.x() - self.width(), at.y() - self.height() - 6)
        self.show()


class CrashRelay(QObject):
    """Carries an unexpected error from whichever thread it happened on to the window's."""
    raised = Signal(object, object, object)


class AboutDialog(QDialog):
    """About TurboCAT 4: version, the catalogue in use and its safety copies, what it is built on."""

    REPO = "https://github.com/davidhill99/TurboCAT4"

    def __init__(self, parent, cat, db_path):
        super().__init__(parent)
        from . import catalogue as catalogue_mod
        import platform
        import PySide6
        from PySide6.QtCore import qVersion
        self.setObjectName("dialog")
        self.setWindowTitle(f"About {APP_NAME}")
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        v.setContentsMargins(28, 24, 28, 20)
        v.setSpacing(14)

        top = QHBoxLayout()
        top.setSpacing(16)
        mark = QLabel()
        mark.setPixmap(logo(64))
        mark.setFixedSize(64, 64)
        top.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(2)
        name = QLabel(f"TurboCAT <span style='color:{C['accent'].name()}'>4</span>")
        name.setFont(ui_font(26, QFont.Weight.Bold))
        name.setTextFormat(Qt.TextFormat.RichText)
        words.addWidget(name)
        ver = QLabel(f"Version {VERSION}")
        ver.setObjectName("muted")
        ver.setFont(data_font(12))
        ver.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        words.addWidget(ver)
        top.addLayout(words, 1)
        v.addLayout(top)

        v.addWidget(_wrap_label(
            "Catalogue and search your Amiga disk images, archives and folders: what is on every "
            "disk, which are games, which have problems or duplicates, their pictures and their "
            "music. A modern revival of TurboCAT and TurboCAT-Pro by David Hill (1994–1996).",
            ui_font(13)))

        def section(title):
            lab = QLabel(title.upper())
            lab.setObjectName("muted")
            lab.setFont(ui_font(11, QFont.Weight.DemiBold))
            v.addWidget(lab)
            grid = QGridLayout()
            grid.setHorizontalSpacing(16)
            grid.setVerticalSpacing(4)
            grid.setColumnStretch(1, 1)
            v.addLayout(grid)
            return grid

        def row(grid, label, value, muted=False):
            r = grid.rowCount()
            k = QLabel(label)
            k.setObjectName("muted")
            k.setFont(ui_font(12))
            k.setMinimumWidth(110)           # both sections line up
            grid.addWidget(k, r, 0, Qt.AlignmentFlag.AlignTop)
            val = _wrap_label(value, ui_font(12), "muted" if muted else None)
            grid.addWidget(val, r, 1)

        # The catalogue in use, and its safety copies
        g = section("Your catalogue")
        st = cat.stats()                 # the same counts as the window's header
        items, files = st["items"], st["files"]
        try:
            size = _short_size(os.path.getsize(db_path))
        except OSError:
            size = "?"
        row(g, "File", db_path)
        row(g, "Holds", f"{_n(items, 'item')}, {files:,} files · {size}")
        self.backup_dir = catalogue_mod.backup_folder(db_path)
        copies = catalogue_mod.backups(db_path)
        if copies:
            newest = when(copies[0][1])
            row(g, "Safety copies", f"{len(copies)} cop{'y' if len(copies) == 1 else 'ies'}, newest {newest}\n{self.backup_dir}")
        else:
            row(g, "Safety copies", "None yet: one is made when TurboCAT next starts", muted=True)

        # What it runs on
        g = section("Built with")
        row(g, "Python", platform.python_version())
        row(g, "Qt", f"{qVersion()} (PySide6 {PySide6.__version__})")
        try:
            from importlib.metadata import version as pkg_version
            ami = pkg_version("amitools")
        except Exception:
            ami = "installed"
        row(g, "amitools", f"{ami}: reads Amiga disks and filesystems")
        vers = music.versions()
        row(g, "libopenmpt", f"{vers['libopenmpt']}: plays music modules" if vers["libopenmpt"]
            else "not installed: music can't play (sudo apt install libopenmpt0)",
            muted=not vers["libopenmpt"])
        row(g, "libxmp", f"{vers['libxmp']}: plays OctaMED synth tunes" if vers["libxmp"]
            else "not installed: OctaMED synth tunes stay silent (sudo apt install libxmp4)",
            muted=not vers["libxmp"])
        row(g, "Pictures", "found on your disks first, then in the libretro-thumbnails collection")

        link = QLabel(f"<a href='{self.REPO}' style='color:{C['accent'].name()}'>{self.REPO}</a>")
        link.setFont(ui_font(12))
        link.setTextFormat(Qt.TextFormat.RichText)
        link.setOpenExternalLinks(True)
        v.addWidget(link)
        v.addWidget(_wrap_label(f"Free software under the GNU General Public License, version 3 or later "
                                f"({LICENCE}). Contact: {CONTACT}", ui_font(12), "muted"))
        v.addWidget(_wrap_label("Ideas are welcome: tell the people working on TurboCAT what you'd like it "
                                "to do, or what didn't work.", ui_font(12), "muted"))
        support = QLabel(f"TurboCAT is free. If it's helped you, you can "
                         f"<a href='{DONATE}' style='color:{C['accent'].name()}'>buy its author a coffee on "
                         f"Ko-fi</a>.")
        support.setObjectName("supportLink")
        support.setFont(ui_font(12))
        support.setWordWrap(True)
        support.setTextFormat(Qt.TextFormat.RichText)
        support.setOpenExternalLinks(True)
        v.addWidget(support)

        buttons = QHBoxLayout()
        win = parent if hasattr(parent, "report") else None
        if win is not None:
            idea = QPushButton("Suggest an idea…")
            idea.setFont(ui_font(13, QFont.Weight.DemiBold))
            idea.clicked.connect(lambda: (self.accept(), win.report("idea")))
            buttons.addWidget(idea)
        buttons.addStretch(1)
        if copies:
            open_btn = QPushButton("Show safety copies")
            open_btn.setFont(ui_font(13, QFont.Weight.DemiBold))
            open_btn.clicked.connect(
                lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.backup_dir)))
            buttons.addWidget(open_btn)
        close = QPushButton("Close")
        close.setObjectName("primary")
        close.setFont(ui_font(13, QFont.Weight.DemiBold))
        close.setDefault(True)
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        v.addLayout(buttons)


class ItemsLoader(QThread):
    """Reads the catalogue's items in the background at start-up, so the window opens at once."""
    loaded = Signal(object)
    failed = Signal(str)
    progress = Signal(float, str)      # how far through (0 to 1), and the step it is on

    def __init__(self, db_path):
        super().__init__()
        self.db_path = db_path

    def run(self):
        try:
            cat = Catalogue(self.db_path)
            items = load_items(cat, self.progress.emit)
            cat.db.close()
            self.loaded.emit(items)
        except Exception as ex:
            self.failed.emit(str(ex))


class MainWindow(QMainWindow):
    def __init__(self, db_path):
        super().__init__()
        self.db_path = db_path
        self.cat = Catalogue(db_path)
        self.all_items = []              # filled in the background (ItemsLoader), see _items_loaded
        self.loading = True
        self.group_sets = bool(self.cat.get_meta("group_sets", True))
        self._make_sets()
        self.setWindowTitle(f"{APP_NAME} — {os.path.basename(db_path)}")
        self.setWindowIcon(QIcon(os.path.join(ICON_DIR, "app-icon.svg")))   # the launcher icon
        self.resize(1280, 860)

        root = QWidget()
        root.setObjectName("root")
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # Header: mark, wordmark and counts
        head = QFrame()
        head.setObjectName("header")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(20, 10, 20, 10)
        hl.setSpacing(12)
        mark = QLabel()
        mark.setPixmap(logo(40))
        mark.setFixedSize(40, 40)
        words = QVBoxLayout()
        words.setSpacing(0)
        name = QLabel(f"TurboCAT <span style='color:{C['accent'].name()}'>4</span>")
        name.setFont(ui_font(22, QFont.Weight.Bold))
        name.setTextFormat(Qt.TextFormat.RichText)
        self.counts = QLabel()
        self.counts.setObjectName("muted")
        self.counts.setFont(ui_font(13))
        words.addWidget(name)
        words.addWidget(with_mark(self.counts))
        hl.addWidget(mark)
        hl.addLayout(words)
        hl.addSpacing(12)
        self.search = SearchBox()
        self.head_row = hl
        hl.addWidget(self.search, 1)                # (its own row in a narrow window: _place_search)
        self._search_at = hl.indexOf(self.search)
        hl.addSpacing(4)
        # The toolbar: what you do most. Play first; scanning in one menu; the rest is in the menus.
        self.play_top = KeyButton("Play", "Ctrl+P")
        self.play_top.setObjectName("primary")
        self.play_top.setToolTip(PLAY_TIP.replace("this disk", "the selected disk"))
        self.play_top.setEnabled(False)
        self.gotek_btn = KeyButton("Copy to Gotek stick", "Ctrl+G")
        self.gotek_btn.setToolTip("Copy the selected disks to a USB stick for a Gotek drive (Ctrl+G). "
                                  "Select several with Ctrl or Shift.")
        self.scan_btn = QPushButton("Scan  ▾")
        self.scan_btn.setObjectName("menuButton")
        self.scan_btn.setToolTip("Rescan your folders (F5), add a folder (Ctrl+O), or choose which "
                                 "folders are scanned")
        scan_menu = QMenu(self.scan_btn)
        scan_menu.addAction("Rescan all folders\tF5", self.rescan)
        scan_menu.addAction("Add a folder…\tCtrl+O", self.scan_folder)
        scan_menu.addSeparator()
        scan_menu.addAction("Choose scan folders…", self.manage_scan_folders)
        self.scan_btn.setMenu(scan_menu)
        self.tv_btn = QPushButton("TurboView")
        self.tv_btn.setToolTip("TurboView is the Amiga side of TurboCAT: it lists and searches your "
                               "collection on an Amiga. This starts it in an emulated Amiga with your "
                               "folders as drives. It also runs on a real Amiga, to find what is on your "
                               "disks and Gotek stick: Tools › TurboView on a real Amiga.")
        self.setup_btn = QPushButton("Setup")
        self.setup_btn.setIcon(QIcon(icon("ok", 16)))
        self.setup_btn.setToolTip("What works on this computer, and what to install for the rest")
        for b in (self.play_top, self.gotek_btn, self.scan_btn, self.tv_btn, self.setup_btn):
            b.setFont(ui_font(14, QFont.Weight.DemiBold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            hl.addWidget(b)
        self.setup_btn.clicked.connect(self.check_setup)
        self.play_top.clicked.connect(self.play_selected)
        self.gotek_btn.clicked.connect(lambda: self.copy_to_gotek())
        self.tv_btn.clicked.connect(self.start_turboview)
        v.addWidget(head)

        # Search
        sw = QWidget()
        sl = QVBoxLayout(sw)
        sl.setContentsMargins(20, 10, 20, 6)
        sl.setSpacing(8)
        self.search_rows = sl
        self.result_label = QLabel()
        self.result_label.setObjectName("muted")
        self.result_label.setFont(ui_font(12))
        self.filter = "all"
        self.chips = {}
        self.chip_group = QButtonGroup(self)
        self.chip_group.setExclusive(True)
        self.chip_rows = []
        self.more_keys = [k for _, _, more in CHIP_ROWS for k in more]
        meta = {k: (label, ico) for k, label, ico, _ in FILTERS}
        lf = ui_font(11, QFont.Weight.DemiBold)
        lf.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.6)
        for heading, keys, more in CHIP_ROWS:
            row_w = QWidget()
            row = QHBoxLayout(row_w)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(10)
            head = QLabel(heading)
            head.setObjectName("section")
            head.setFont(lf)
            head.setFixedWidth(QFontMetrics(lf).horizontalAdvance("NEEDS ATTENTION") + 12)
            row.addWidget(head, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            head.setContentsMargins(0, 9, 0, 0)
            chips = FlowLayout(spacing=8)          # wraps onto another line in a narrow window
            row.addLayout(chips, 1)
            if not self.chip_rows:
                self.show_row = row                # the results line joins this row, at its right
            self.chip_rows.append((row_w, keys))
            sl.addWidget(row_w)
            for key in keys + more:
                self._make_chip(key, *meta[key], chips if key in keys else None)
            if more:
                self.more_btn = QPushButton("More")
                self.more_btn.setObjectName("chip")
                self.more_btn.setCheckable(True)
                self.more_btn.setFont(ui_font(13, QFont.Weight.DemiBold))
                self.more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                self.more_btn.setToolTip("Other ways to narrow the list")
                self.more_menu = QMenu(self.more_btn)
                self.more_actions = {}
                for key in more:
                    a = self.more_menu.addAction(QIcon(icon(meta[key][1], 16)) if meta[key][1] else QIcon(),
                                                 meta[key][0])
                    a.triggered.connect(lambda _=False, k=key: self.set_filter(k))
                    self.more_actions[key] = a
                self.more_btn.clicked.connect(self._show_more)
                chips.addWidget(self.more_btn)
        self.chips["all"][0].setChecked(True)
        self.scan_bar = QFrame()

        self.scan_bar.setObjectName("scanBar")
        bar_rows = QVBoxLayout(self.scan_bar)
        bar_rows.setContentsMargins(12, 6, 8, 6)
        bar_rows.setSpacing(6)
        sb = QHBoxLayout()
        sb.setSpacing(12)
        bar_rows.addLayout(sb)
        self.scan_busy = QProgressBar()
        self.scan_busy.setObjectName("scanMeter")
        self.scan_busy.setRange(0, 0)
        self.scan_busy.setFixedWidth(260)
        self.scan_busy.setTextVisible(False)
        self.scan_text = QLabel()
        self.scan_text.setFont(ui_font(13, QFont.Weight.DemiBold))
        self.scan_text.setWordWrap(True)        # a long result wraps rather than widen the window
        self.scan_file = QLabel()
        self.scan_file.setObjectName("scanFile")
        self.scan_file.setFont(ui_font(12))
        self.scan_file.setMinimumWidth(40)
        self.scan_file.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setFont(ui_font(13, QFont.Weight.DemiBold))
        self.stop_btn.setObjectName("small")
        self.stop_btn.clicked.connect(self._stop_clicked)
        sb.addWidget(self.scan_busy)
        sb.addWidget(self.scan_text)
        sb.addWidget(HoverMark(self.scan_bar), 0, Qt.AlignmentFlag.AlignVCenter)
        sb.addWidget(self.scan_file, 1)
        sb.addWidget(self.stop_btn)
        # A second row while one big file is read: how far into it, and how long it has left.
        self.sub_row = QWidget()
        sr = QHBoxLayout(self.sub_row)
        sr.setContentsMargins(0, 0, 4, 2)
        sr.setSpacing(12)
        self.sub_text = ElidedLabel()            # long archive names shorten with …
        self.sub_text.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.sub_text.setFont(ui_font(12, QFont.Weight.DemiBold))
        self.sub_meter = QProgressBar()
        self.sub_meter.setObjectName("scanMeter")
        self.sub_meter.setRange(0, 1000)
        self.sub_meter.setTextVisible(False)
        self.sub_left = QLabel()
        self.sub_left.setObjectName("scanFile")
        self.sub_left.setFont(ui_font(12))
        sr.addWidget(self.sub_text)
        sr.addWidget(self.sub_meter, 1)
        sr.addWidget(self.sub_left)
        self.sub_row.hide()
        bar_rows.addWidget(self.sub_row)
        self.scan_bar.hide()
        sl.addWidget(self.scan_bar)
        res_row = QHBoxLayout()
        res_row.setSpacing(8)
        # long summaries wrap rather than widen the window
        self.result_label.setWordWrap(True)
        self.result_label.setMinimumWidth(120)
        self.result_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        res_row.addWidget(self.result_label, 1)
        self.fix_btn = QPushButton("Fix all…")
        self.fix_btn.setFont(ui_font(12, QFont.Weight.DemiBold))
        self.fix_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fix_btn.setToolTip("Shows what TurboCAT would do for each of these, and asks first. "
                                "Your original disk images are never changed.")
        self.fix_btn.clicked.connect(self.fix_all)
        self.fix_btn.hide()
        res_row.addWidget(self.fix_btn)
        self.group_btn = QCheckBox("Group sets and versions")
        self.group_btn.setChecked(self.group_sets)
        self.group_btn.setFont(ui_font(12, QFont.Weight.DemiBold))
        self.group_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.group_btn.setToolTip("On: each multi-disk game or program is one row, showing whether the "
                                  "set is complete, and each disk shows one of its versions (TOSEC [h], "
                                  "[m], [o]... variants are hidden). Off: every disk and version on its own row.")
        self.group_btn.toggled.connect(self.set_grouping)
        res_row.addWidget(self.group_btn)
        res_row.addSpacing(8)
        self.view_disks = QPushButton("Disks")
        self.view_tunes = QPushButton("Tunes")
        self.view_group = QButtonGroup(self)
        for b in (self.view_disks, self.view_tunes):
            b.setObjectName("segment")
            b.setCheckable(True)
            b.setFont(ui_font(12, QFont.Weight.DemiBold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.view_group.addButton(b)
            res_row.addWidget(b)
        self.view_disks.setChecked(True)
        self.view_disks.setToolTip("One row per disk or archive that has music on it")
        self.view_tunes.setToolTip("One row per tune: every module TurboCAT has found")
        self.view_disks.clicked.connect(lambda: self.set_tune_view(False))
        self.view_tunes.clicked.connect(lambda: self.set_tune_view(True))
        self.export_tunes_btn = QPushButton("Export list…")
        self.export_tunes_btn.setObjectName("segment")
        self.export_tunes_btn.setFont(ui_font(12, QFont.Weight.DemiBold))
        self.export_tunes_btn.setToolTip("Save this list of tunes as a spreadsheet (CSV)")
        self.export_tunes_btn.clicked.connect(self.export_tunes)
        self.fav_tunes_btn = QPushButton("Favourites")
        self.fav_tunes_btn.setObjectName("segment")
        self.fav_tunes_btn.setCheckable(True)
        self.fav_tunes_btn.setIcon(QIcon(icon("star", 16)))
        self.fav_tunes_btn.setFont(ui_font(12, QFont.Weight.DemiBold))
        self.fav_tunes_btn.setToolTip("Only your favourite tunes (star a tune with Ctrl+D, or click its note)")
        self.fav_tunes_btn.toggled.connect(lambda _: self.run_search())
        self.tunes_from = QComboBox()
        self.tunes_from.setFont(ui_font(12))
        self.tunes_from.setMinimumHeight(30)
        self.tunes_from.setAccessibleName("Whose tunes to list")
        self.tunes_from.setToolTip("Whose tunes to list: a hard disk can have thousands, so they're left "
                                   "out until you choose it")
        self.tunes_from.currentIndexChanged.connect(
            lambda _: self._fill_tunes(self.search.edit.text().strip()))
        res_row.addSpacing(8)
        res_row.addWidget(self.tunes_from)
        self.view_items = QPushButton("Items")
        self.view_games = QPushButton("Games")
        self.fav_group = QButtonGroup(self)
        for b in (self.view_items, self.view_games):
            b.setObjectName("segment")
            b.setCheckable(True)
            b.setFont(ui_font(12, QFont.Weight.DemiBold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda *_: self.run_search())
            self.fav_group.addButton(b)
            res_row.addWidget(b)
        self.view_items.setChecked(True)
        self.view_items.setToolTip("Your favourite disks and archives")
        self.view_games.setToolTip("Your favourite games and demos on hard disks")
        self.fav_games = []
        self.all_games = None          # Games › Games: built when first shown (library.py)
        res_row.addWidget(self.fav_tunes_btn)
        res_row.addWidget(self.export_tunes_btn)
        self.show_row.addLayout(res_row, 1)
        self.tune_view = False
        v.addWidget(sw)

        # List (or an empty / nothing-found message)
        self.model = ItemModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setItemDelegate(RowDelegate(self.table))
        self._fit_timer = QTimer(self, singleShot=True, interval=50)
        self._fit_timer.timeout.connect(lambda: self.widths_set and self._fit_to_window())
        self._list_resize = _OnResize(self._fit_timer.start)
        self.table.viewport().installEventFilter(self._list_resize)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setMouseTracking(False)
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(56)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        hh = self.table.horizontalHeader()
        hf = ui_font(12, QFont.Weight.DemiBold)
        hf.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.6)
        hh.setFont(hf)
        hh.setHighlightSections(False)
        hh.setSectionsClickable(False)
        hh.setMinimumSectionSize(60)
        # Dragging a divider is Qt's own, smooth resizing: the column changes and Status, the last
        # one, takes up the difference. TurboCAT only shares out the room itself when the window
        # changes size (the name gets the extra). Widths are remembered.
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)
        hh.setCascadingSectionResizes(False)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.widths_set = False
        self.save_widths = QTimer(self, singleShot=True, interval=600)
        self.save_widths.timeout.connect(self._save_widths)
        hh.sectionResized.connect(
            lambda *_: self.widths_set and not self.sizing and self.save_widths.start())
        self.sizing = False             # True while TurboCAT itself sets widths (not saved)

        self.message = QLabel()
        self.message.setObjectName("message")
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.message.setFont(ui_font(15))
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.welcome = self._make_welcome()
        self.opening = self._make_opening()

        self.tune_model = TuneModel()
        self.tune_proxy = TuneProxy(self)
        self.tune_proxy.setSourceModel(self.tune_model)
        self.tune_proxy.setSortRole(SORT_ROLE)
        self.tunes_table = QTableView()
        self.tunes_table.setModel(self.tune_proxy)
        self.tunes_table.setObjectName("tunesTable")
        self.tunes_table.setSortingEnabled(True)
        self.tunes_table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.tunes_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tunes_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tunes_table.setShowGrid(False)
        self.tunes_table.setWordWrap(False)
        self.tunes_table.setIconSize(QSize(16, 16))
        self.tunes_table.verticalHeader().hide()
        self.tunes_table.verticalHeader().setDefaultSectionSize(40)
        self.tunes_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tunes_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tunes_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        th2 = self.tunes_table.horizontalHeader()
        th2.setFont(hf)
        th2.setHighlightSections(False)
        th2.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        th2.setStretchLastSection(True)
        for col, width in enumerate((300, 160, 170, 80, 80, 70)):
            self.tunes_table.setColumnWidth(col, width)
        self.tunes_table.doubleClicked.connect(self._play_tune)
        self.tunes_table.activated.connect(self._play_tune)
        self.tunes_table.selectionModel().currentRowChanged.connect(self._tune_row_changed)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.table)
        self.stack.addWidget(self.message)
        self.stack.addWidget(self.welcome)
        self.stack.addWidget(self.opening)
        self.stack.addWidget(self.tunes_table)
        # Favourites › Games: the starred entries of hard disks' menus, started with a double-click
        self.fav_model = DiskGamesModel(show_disk=True)
        self.fav_proxy = DiskGamesFilter()
        self.fav_proxy.setSourceModel(self.fav_model)
        fv = self.fav_view = QTreeView()
        fv.setObjectName("diskGames")
        fv.setModel(self.fav_proxy)
        fv.setHeaderHidden(True)
        fv.setRootIsDecorated(False)
        fv.setUniformRowHeights(True)
        fv.setFont(ui_font(14))
        fv.setIconSize(QSize(16, 16))
        fv.setAllColumnsShowFocus(True)
        fv.header().setStretchLastSection(False)
        fv.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        fv.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        fv.activated.connect(self._play_fav_game)
        fv.clicked.connect(lambda i: i.column() == 0 and on_star(fv, i)
                           and self.details.star_game(i.data(Qt.ItemDataRole.UserRole)))
        fv.selectionModel().currentRowChanged.connect(self._fav_game_changed)
        self.stack.addWidget(fv)
        # Games › By game: every game in the collection, inside hard disks too, each once
        self.games_model = CollectionGamesModel()
        self.games_proxy = DiskGamesFilter()
        self.games_proxy.setSourceModel(self.games_model)
        gv = self.games_view = QTreeView()
        gv.setObjectName("gameRows")
        gv.setModel(self.games_proxy)
        gv.setHeaderHidden(True)
        gv.setRootIsDecorated(False)
        gv.setUniformRowHeights(True)
        gv.setFont(ui_font(14))
        gv.setAllColumnsShowFocus(True)
        gv.setColumnHidden(1, True)
        gv.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        gv.setItemDelegate(GameRowDelegate(self.games_model, gv))
        gv.setMouseTracking(True)
        self.shot_reader = None
        self.games_model.want.connect(lambda: self.shot_timer.start())
        self.shot_timer = QTimer(self, singleShot=True, interval=60)
        self.shot_timer.timeout.connect(self._read_shots)
        gv.activated.connect(self._play_any_game)
        gv.clicked.connect(lambda i: i.column() == 0 and on_star(gv, i)
                           and self._star_any_game(i.data(Qt.ItemDataRole.UserRole)))
        gv.selectionModel().currentRowChanged.connect(self._any_game_changed)
        gv.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        gv.customContextMenuRequested.connect(self._any_game_menu)
        self.games_index = IndexStrip()
        self.games_index.jump.connect(self._jump_to_row)
        # ... or as a wall of boxes: the same list and selection, drawn differently
        wall = self.games_wall = QListView()
        wall.setObjectName("gameRows")
        wall.setModel(self.games_proxy)
        wall.setSelectionModel(gv.selectionModel())
        wall.setViewMode(QListView.ViewMode.IconMode)
        wall.setResizeMode(QListView.ResizeMode.Adjust)
        wall.setMovement(QListView.Movement.Static)
        wall.setUniformItemSizes(True)
        wall.setSpacing(0)
        for view in (gv, wall):
            view.setFrameShape(QFrame.Shape.NoFrame)       # the panel round them has the border
        wall.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        wall.verticalScrollBar().setSingleStep(58)
        wall.setItemDelegate(GameWallDelegate(self.games_model, wall))
        wall.activated.connect(self._play_any_game)
        wall.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        wall.customContextMenuRequested.connect(self._any_game_menu)
        self.games_views = QStackedWidget()
        self.games_views.addWidget(gv)
        self.games_views.addWidget(wall)
        self.art_reader, self.art_wait = None, False
        self.art_timer = QTimer(self, singleShot=True, interval=80)
        self.art_timer.timeout.connect(self._read_art)
        self.games_model.want_art.connect(lambda: self.art_wait or self.art_timer.start())
        self.games_page = QWidget()
        gp = QVBoxLayout(self.games_page)
        gp.setContentsMargins(0, 0, 0, 0)
        gp.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(12, 6, 12, 6)
        bar.setSpacing(6)
        pics = QLabel("Pictures")
        pics.setFont(ui_font(12))
        pics.setObjectName("muted")
        bar.addWidget(pics)
        self.pics_titles, self.pics_boxes = QPushButton("Title screens"), QPushButton("Box art")
        self.pics_group = QButtonGroup(self)
        for b, tip in ((self.pics_titles, "A list, each game with its title screen"),
                       (self.pics_boxes, "A wall of game boxes (fetched online as you scroll, and kept)")):
            b.setObjectName("segment")
            b.setCheckable(True)
            b.setFont(ui_font(12, QFont.Weight.DemiBold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(tip)
            self.pics_group.addButton(b)
            bar.addWidget(b)
        self.pics_titles.clicked.connect(lambda: self.set_game_pictures(False))
        self.pics_boxes.clicked.connect(lambda: self.set_game_pictures(True))
        bar.addStretch(1)
        show = QLabel("Show")
        show.setFont(ui_font(12))
        show.setObjectName("muted")
        bar.addWidget(show)
        self.games_list = QComboBox()
        self.games_list.setFont(ui_font(13))
        self.games_list.setMinimumHeight(30)
        self.games_list.setAccessibleName("Which games to show")
        self.games_list.addItem("All my games", "")
        self.games_list.setItemData(0, "Every game in your collection", Qt.ItemDataRole.ToolTipRole)
        for key, (name, about, _) in lists.LISTS.items():
            self.games_list.addItem(name, key)
            self.games_list.setItemData(self.games_list.count() - 1, about, Qt.ItemDataRole.ToolTipRole)
        self.games_list.setCurrentIndex(max(0, self.games_list.findData(self.cat.get_meta("games_list", "") or "")))
        self.games_list.setToolTip("All your games, or a well-known list: the ones you have, and "
                                   "greyed, the ones you don't")
        self.games_list.currentIndexChanged.connect(self._games_list_chosen)
        bar.addWidget(self.games_list)
        gp.addLayout(bar)
        gl = QHBoxLayout()
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(0)
        gp.addLayout(gl, 1)
        gl.addWidget(self.games_views, 1)
        self._show_boxes(bool(self.cat.get_meta("games_boxes", False)) and
                         bool(self.cat.get_meta("online_pictures", False)))
        gl.addWidget(self.games_index)
        self.stack.addWidget(self.games_page)
        # Utilities › By application: the well-known applications, on disks and hard disks (apps.py)
        self.all_apps = None
        self.apps_model = AppsModel()
        av = self.apps_view = QListView()
        av.setObjectName("gameRows")
        av.setModel(self.apps_model)
        av.setFrameShape(QFrame.Shape.NoFrame)
        av.setUniformItemSizes(True)
        av.setViewMode(QListView.ViewMode.IconMode)
        av.setResizeMode(QListView.ResizeMode.Adjust)
        av.setMovement(QListView.Movement.Static)
        av.setSpacing(0)
        av.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        av.verticalScrollBar().setSingleStep(48)
        av.setItemDelegate(AppWallDelegate(self.apps_model, av))
        av.setAccessibleName("Applications")
        self.app_icon_reader = None
        self.app_icon_timer = QTimer(self, singleShot=True, interval=60)
        self.app_icon_timer.timeout.connect(self._read_app_icons)
        self.apps_model.want.connect(lambda: self.app_icon_timer.start())
        av.selectionModel().currentRowChanged.connect(self._app_changed)
        self.apps_page = QWidget()
        ap = QVBoxLayout(self.apps_page)
        ap.setContentsMargins(0, 0, 0, 0)
        ap.setSpacing(0)
        abar = QHBoxLayout()
        abar.setContentsMargins(12, 6, 12, 6)
        abar.setSpacing(6)
        ashow = QLabel("Show")
        ashow.setFont(ui_font(12))
        ashow.setObjectName("muted")
        abar.addWidget(ashow)
        self.apps_kind = QComboBox()
        self.apps_kind.setFont(ui_font(13))
        self.apps_kind.setMinimumHeight(30)
        self.apps_kind.setAccessibleName("Which kind of application to show")
        self.apps_kind.addItem("Every kind", "")
        for key, name, _ in apps.KINDS:
            self.apps_kind.addItem(name, key)
        self.apps_kind.currentIndexChanged.connect(lambda _: self.run_search())
        abar.addWidget(self.apps_kind)
        abar.addStretch(1)
        ap.addLayout(abar)
        ap.addWidget(av, 1)
        self.stack.addWidget(self.apps_page)
        panel = QFrame()
        panel.setObjectName("panel")
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(1, 1, 1, 1)
        pl.addWidget(self.stack)
        self.details = DetailsPanel(self.cat, self.select_number, self.copy_to_gotek, self.online_again,
                                    self.play_music, self.play_in_emulator)
        self.details.on_keep = self.keep_copy
        self.details.on_play_game = lambda mid, g: self.play_in_emulator([mid], game=g)
        self.details.on_favourite = self.toggle_favourite
        self.details.on_star_tune = lambda r: self._star_tunes([r])
        self.details.on_stars = self._game_starred
        self.details.on_recheck = lambda: self.recheck_items(
            list(self.details.item.members) if self.details.item is not None and self.details.item.members
            else [self.details.item_id] if self.details.item_id else [])
        self.table.clicked.connect(self._row_clicked)
        self.tunes_table.clicked.connect(self._tune_clicked)
        self.tv_timer = QTimer(self, singleShot=True, interval=4000)
        self.tv_timer.timeout.connect(self._update_turboview)
        self.tv_worker = None
        self.details.on_version = self.show_version
        self.details.on_info = self.find_info
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setObjectName("split")
        split.setHandleWidth(20)
        split.setChildrenCollapsible(False)
        split.addWidget(panel)
        split.addWidget(self.details)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setSizes([820, 420])
        lw = QWidget()
        ll = QVBoxLayout(lw)
        ll.setContentsMargins(24, 4, 24, 24)
        ll.addWidget(split)
        v.addWidget(lw, 1)

        self.player_bar = PlayerBar(self.cat)
        self.player_bar.on_favourite = lambda r: self._star_tunes([r])
        v.addWidget(self.player_bar)

        # Status line
        foot = QFrame()
        foot.setObjectName("footer")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(24, 10, 24, 10)
        fl.setSpacing(20)
        # Background work nobody asked for (pictures after a scan) shows here, small, with Stop.
        self.foot_meter = QProgressBar()
        self.foot_meter.setObjectName("scanMeter")
        self.foot_meter.setFixedSize(120, 6)
        self.foot_meter.setTextVisible(False)
        self.foot_meter.hide()
        self.foot_stop = QPushButton("Stop")
        self.foot_stop.setObjectName("small")
        self.foot_stop.setFont(ui_font(12, QFont.Weight.DemiBold))
        self.foot_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.foot_stop.setToolTip("Stop looking for pictures (the next scan carries on)")
        self.foot_stop.clicked.connect(self._foot_stop_clicked)
        self.foot_stop.hide()
        fl.addWidget(self.foot_meter, 0, Qt.AlignmentFlag.AlignVCenter)
        self.foot_left = ElidedLabel()
        self.foot_right = QLabel(f"{APP_NAME} {VERSION}")      # short now: no need to shorten it
        self.foot_right.setToolTip(f"Catalogue: {db_path}\n(Help › About shows more)")
        for lab in (self.foot_left, self.foot_right):
            lab.setObjectName("muted")
            lab.setFont(ui_font(12))
        self.foot_right.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        fl.addWidget(self.foot_left, 1)
        fl.addWidget(self.foot_stop, 0, Qt.AlignmentFlag.AlignVCenter)
        # game details, found alongside the pictures. Shortened with … like the line beside it: a
        # long game title made the window wider than the screen (a plain label insists on room
        # for all of its text, and the window doesn't shrink back)
        self.foot_info = ElidedLabel()
        self.foot_info.setObjectName("muted")
        self.foot_info.setFont(ui_font(12))
        self.foot_info.hide()
        fl.addWidget(self.foot_info, 1, Qt.AlignmentFlag.AlignVCenter)
        # Always in sight: the suggestion box (Help › Suggest an idea…)
        self.idea_link = QLabel(f"<a href='idea' style='color:{C['accent'].name()}; text-decoration:none'>"
                                "Got an idea?</a>")
        self.idea_link.setFont(ui_font(12, QFont.Weight.DemiBold))
        self.idea_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.idea_link.setToolTip("Suggest something you'd like TurboCAT to do. It goes to the people "
                                  "working on it, and other testers can vote for it.")
        self.idea_link.linkActivated.connect(lambda _l: self.report("idea"))
        fl.addWidget(self.idea_link, 0, Qt.AlignmentFlag.AlignVCenter)
        fl.addWidget(self.foot_right, 0)
        fl.addWidget(HoverMark(self.foot_right), 0, Qt.AlignmentFlag.AlignVCenter)
        v.addWidget(foot)

        self.setCentralWidget(root)
        self._style()

        self.timer = QTimer(self, singleShot=True, interval=200)
        self.timer.timeout.connect(self.run_search)
        self.search.edit.textChanged.connect(lambda _: self.timer.start())
        self.search.edit.returnPressed.connect(self.run_search)
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self.focus_search)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self.search.edit, activated=self.search.edit.clear)
        self.table.doubleClicked.connect(lambda _i: self.play_selected())
        self._build_menus()
        QTimer.singleShot(1500, self._setup_on_start)
        QTimer.singleShot(1600, self._count_start)
        self.emulators = None
        self.worker = None
        self.bar_mode = "scan"
        self.pic_asked = self.pic_shown = False
        self.spares_hidden = 0
        self.versions_hidden = 0
        self.closing = False
        self.close_timer = QTimer(self, singleShot=True, interval=15000)
        self.close_timer.timeout.connect(self._close_slow)
        self.hide_bar = QTimer(self, singleShot=True, interval=10000)
        self.hide_bar.timeout.connect(self.scan_bar.hide)
        self.live = QTimer(self, interval=4000)      # show new items while a scan runs
        self.live.timeout.connect(self._live_reload)
        self.live_loader = None                      # reads them in the background (_live_reload)
        self.current_id = None
        self.table.selectionModel().currentRowChanged.connect(self._row_changed)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._selection_changed())

        self.pic_worker = None
        self.info_worker = None                 # finding out about games (jobs.InfoWorker)
        self.again_worker = None                # Look online again… for one item (jobs.OnlineAgainWorker)
        self.pic_refresh = QTimer(self, interval=8000)   # show pictures as they are found
        self.pic_refresh.timeout.connect(self._refresh_pictures)
        self._fill_counts()
        self.run_search()
        self.search.edit.setFocus()
        self.loader = ItemsLoader(db_path)
        self.loader.loaded.connect(self._items_loaded)
        self.loader.progress.connect(self._opening_progress)
        self._opening_start()
        self.loader.failed.connect(lambda err: self._items_loaded(load_items(self.cat)))
        self.loader.start()

    # ------------------------------------------------------------ opening a big catalogue
    BIG_CATALOGUE = 5000          # items: from here, say it is a large collection

    def _make_opening(self):
        """What shows while the catalogue is read at start-up: how big it is, what TurboCAT is
        doing, how far it has got and about how long is left (78,000 items take about 40 s)."""
        page = QWidget()
        page.setObjectName("openingPage")
        outer = QVBoxLayout(page)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        col = QVBoxLayout()
        col.setSpacing(10)
        box = QWidget()
        box.setMaximumWidth(560)
        box.setLayout(col)
        self.open_head = QLabel("Opening the catalogue…")
        self.open_head.setFont(ui_font(18, QFont.Weight.Bold))
        self.open_head.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.open_about = _wrap_label("", ui_font(14), "muted")
        self.open_about.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.open_bar = QProgressBar()
        self.open_bar.setObjectName("openMeter")
        self.open_bar.setTextVisible(False)
        self.open_bar.setRange(0, 1000)
        self.open_step = _wrap_label("", ui_font(13), "muted")
        self.open_step.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for w in (self.open_head, self.open_about, self.open_bar, self.open_step):
            col.addWidget(w)
        row.addWidget(box, 4)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)
        self.open_timer = QTimer(self, interval=1000)    # the time left counts down between steps
        self.open_timer.timeout.connect(self._opening_show)
        return page

    def _opening_start(self):
        try:
            self.open_count = self.cat.db.execute(
                "SELECT COUNT(*) FROM media WHERE parent_id IS NULL").fetchone()[0]
            last = self.cat.get_meta("open_seconds")
        except Exception:
            self.open_count, last = 0, None
        self.open_last = last if isinstance(last, (int, float)) and last > 0 else None
        self.open_started = time.monotonic()
        self.open_total = self.open_last       # the estimate of how long it all takes
        self.open_fraction, self.open_what = 0.0, LOAD_SAYS["start"]
        if self.open_count:
            self.counts.setText(f"Opening {self.open_count:,} items…")
        if self.open_count >= self.BIG_CATALOGUE:
            self.open_head.setText(f"Opening your catalogue of {self.open_count:,} items")
            took = f" (about {_seconds(self.open_last)} last time)" if self.open_last and \
                self.open_last >= 5 else ""
            self.open_about.setText("A large collection takes a while to open" + took +
                                    ". Everything is read from the catalogue on this computer; "
                                    "your disks aren't touched.")
        else:
            self.open_head.setText("Opening the catalogue…")
            self.open_about.setText("")
        self.open_about.setVisible(bool(self.open_about.text()))
        self._opening_show()
        self.open_timer.start()

    def _opening_progress(self, fraction, what):
        self.open_fraction, self.open_what = fraction, what
        elapsed = time.monotonic() - self.open_started
        if fraction >= 0.1:
            self.open_total = elapsed / fraction
        self._opening_show()

    def _opening_show(self):
        self.open_bar.setValue(int(1000 * self.open_fraction))
        text = self.open_what + "…"
        if self.open_total:
            left = self.open_total - (time.monotonic() - self.open_started)
            text += f"  ·  {'nearly done' if left < 3 else 'about ' + _seconds(left) + ' left'}"
        self.open_step.setText(text)

    def _opening_end(self):
        self.open_timer.stop()
        took = time.monotonic() - getattr(self, "open_started", time.monotonic())
        if took >= 1:
            try:
                self.cat.set_meta("open_seconds", round(took, 1))    # the next estimate
            except Exception:
                pass

    def _items_loaded(self, items):
        """The catalogue's items are read: show them, then look for pictures as before."""
        self.loading = False
        self._opening_end()
        self.all_items = items
        self._make_sets()
        self._fill_counts()
        if self.widths_set:
            self.status_need = self._status_need()
            self.last_view_width = None
            self._fit_to_window()
        self.run_search()
        QTimer.singleShot(1500, self.find_pictures)
        if self._turboview_behind():
            QTimer.singleShot(3000, self._update_turboview)

    def _turboview_behind(self):
        """TurboView's copy lists a different number of items than the catalogue has (a scan
        finished, or was stopped, before it was brought up to date)."""
        if not self.all_items:
            return False                 # nothing to list yet
        folder = self.cat.get_meta("turboview_dir") or turboview.default_folder()
        try:
            with open(os.path.join(folder, "TurboCAT.cat"), encoding="latin-1") as f:
                f.readline()
                head = f.readline()
        except OSError:
            return False                 # no TurboView yet: it is made after the first scan
        m = re.search(r"\bITEMS (\d+)", head)
        return m is None or int(m.group(1)) != len(self.all_items)

    def _row_changed(self, current, _previous):
        if not current.isValid():
            self.details.clear()
            return
        it = self.model.items[current.row()]
        self.current_id = it.id
        self.details.show_item(it)

    def selected_ids(self):
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        if not rows and self.table.currentIndex().isValid():
            rows = [self.table.currentIndex().row()]
        return [self.model.items[r].id for r in rows if r < len(self.model.items)]

    def _build_menus(self):
        """The menu bar: every command, with its keyboard shortcut. The header buttons are
        shortcuts to the most used ones."""
        bar = self.menuBar()

        def add(menu, text, slot, keys=None, tip=None):
            a = QAction(text, self)
            if keys:
                a.setShortcut(QKeySequence(keys))
            if tip:
                a.setStatusTip(tip)
                a.setToolTip(tip)
            a.triggered.connect(lambda _=False: slot())
            menu.addAction(a)
            return a

        m = bar.addMenu("&File")
        self.act_scan = add(m, "&Scan folder…", self.scan_folder, "Ctrl+O",
                            "Add a folder of Amiga disk images to the catalogue")
        self.act_rescan = add(m, "&Rescan", self.rescan, "F5",
                              "Look again at every folder scanned before")
        self.act_folders = add(m, "Scan f&olders…", self.manage_scan_folders, None,
                               "See the folders TurboCAT scans; stop scanning one, or leave out a folder "
                               "inside one")
        m.addSeparator()
        add(m, "&Export tune list…", self.export_tune_list, None,
            "Save every tune found as a spreadsheet")
        add(m, "Export &sets to complete…", self.export_sets, None,
            "Save the disk sets with missing or damaged disks, and what each needs, as a spreadsheet")
        m.addSeparator()
        add(m, "&Quit", self.close, "Ctrl+Q")

        m = bar.addMenu("&Disk")
        self.act_play = add(m, "&Play", self.play_selected, "Ctrl+P",
                            "Start the disk in an emulator, or play a tune in TurboCAT")
        self.act_gotek = add(m, "Copy to &Gotek stick…", lambda: self.copy_to_gotek(), "Ctrl+G")
        self.act_fav = add(m, "Add to &favourites", self.toggle_favourite, "Ctrl+D",
                           "Star the selected disks, games, utilities or tune; they show under Favourites "
                           "here and in TurboView")
        self.act_folder = add(m, "Show in &folder", self.show_selected_in_folder, "Ctrl+Shift+O",
                              "Open the folder holding the selected item, with its file picked out")
        self.act_recheck = add(m, "&Recheck", lambda: self.recheck_items(), "Shift+F5", RECHECK_TIP)
        self.act_name = add(m, "&Name this disk…", self.name_disk, "F2",
                            "Give one of your own disks a name (and its file too, if you like): it "
                            "shows in the list, in searches and in TurboView")
        self.act_place = add(m, "Where I &keep it…", self.set_place, "Ctrl+L",
                             "Note where the real disk is, such as Box 3, no. 12: it shows in the list, "
                             "in searches and in TurboView")
        self.act_repair = add(m, "Make re&paired copy…", lambda: self.make_repaired_copy(), None,
                              "Rebuild the selected damaged disk as a new image, putting back its damaged "
                              "files from copies on your other disks (asks first; the original isn't changed)")

        m = bar.addMenu("&Tools")
        self.act_online = add(m, "Find pictures &online", self.find_online, None,
                              "Look up title screens in the libretro-thumbnails collection, and magazine covers for coverdisks on the Internet Archive")
        self.act_info = add(m, "Find out about &games online…", self.find_info, None,
                            "Look up each game and utility on Wikidata and Wikipedia: its genre, who made "
                            "it, when it came out, how many can play, a short description, and links to "
                            "Hall of Light, Lemon Amiga and MobyGames")
        self.act_identify = add(m, "&Identify disks online…", self.identify_online, None,
                                "Find each disk's proper name from its checksum, in the TOSEC list of Amiga disks")
        add(m, "&Rename files to their proper names…", self.rename_to_tosec, None,
            "Rename identified disks' files to their TOSEC names (shows the list first)")
        add(m, "Look on &Aminet for missing files…", self.look_on_aminet, None,
            "Damaged files that none of your disks have: look for freely distributable copies with exactly "
            "the same name and size on Aminet, so Fix all can put them back")
        add(m, "Collection &stats…", self.show_stats, None,
            "Who cracked, trained and fixed your disks, who published them, and when")
        add(m, "TurboView on a &real Amiga…", lambda: self.turboview_real(), None,
            "Put TurboView on your real Amiga (a floppy for a Gotek, or files for a hard drive), with "
            "how to do it")
        add(m, "Start &TurboView", self.start_turboview, None,
            "Start TurboView, the Amiga side of TurboCAT, in an emulated Amiga with your collection mounted "
            "(for a real Amiga: TurboView on a real Amiga…)")

        m = bar.addMenu("&Help")
        add(m, "&Check setup…", self.check_setup, None,
            "What TurboCAT uses (emulator, Kickstart ROMs, music players…), what's missing and how to get it")
        m.addSeparator()
        add(m, "&Report a problem…", lambda: self.report("problem"), None,
            "Tell the people working on TurboCAT what went wrong; the technical details are filled in for you")
        add(m, "Suggest an &idea…", lambda: self.report("idea"), None,
            "Something you'd like TurboCAT to do")
        add(m, "How TurboView went on your &Amiga…", lambda: self.report("amiga"), None,
            "TurboView on a real Amiga is new: tell the people working on it what worked and what didn't")
        self.act_errors = add(m, "Show &error reports", lambda: self.set_error_reports(self.act_errors.isChecked()), None,
                              "When something goes wrong inside TurboCAT, say so and offer to report it. "
                              "Untick to stop these boxes")
        self.act_errors.setCheckable(True)
        add(m, "Pri&vacy…", lambda: show_privacy(self), None,
            "What TurboCAT sends over the internet (and when), what it never does, and what it keeps")
        self.act_errors.setChecked(self.error_reports_on())
        m.addSeparator()
        add(m, f"&About {APP_NAME}", self.show_about, "F1")
        add(m, f"{APP_NAME} on &GitHub", lambda: QDesktopServices.openUrl(QUrl(AboutDialog.REPO)))
        add(m, f"&Support {APP_NAME}…", lambda: QDesktopServices.openUrl(QUrl(DONATE)), None,
            "TurboCAT is free. If it's helped you, you can buy its author a coffee on Ko-fi "
            "(opens in your web browser)")
        self._selection_changed()
        # Right-click on the list: the Disk menu's commands for what is selected
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._list_menu)

    def _list_menu(self, pos):
        index = self.table.indexAt(pos)
        if not index.isValid():
            return
        if not self.table.selectionModel().isRowSelected(index.row(), QModelIndex()):
            self.table.selectRow(index.row())
        menu = QMenu(self)
        for a in (self.act_play, self.act_recheck, self.act_folder, None, self.act_gotek, self.act_fav,
                  self.act_name, self.act_place):
            if a is None:
                menu.addSeparator()
            else:
                menu.addAction(a)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def name_disk(self):
        """Disk › Name this disk… (F2): a name for one of your own disks."""
        ids = set(self.selected_ids())
        chosen = [it for it in self.model.items if it.id in ids]
        if len(chosen) != 1 or chosen[0].members:
            QMessageBox.information(self, "Name this disk", "Choose one disk to name. For a set, "
                                    "name each of its disks (Disk 1 of 3, and so on).")
            return
        dlg = NameDialog(self, chosen[0])
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        msg = dlg.apply(self.cat)
        self.current_id = chosen[0].id
        self.reload()
        self.result_label.setText(msg)

    def show_selected_in_folder(self):
        ids = self.selected_ids()
        m = self.cat.media_by_id(ids[0]) if ids else None
        if m is None:
            return
        show_in_file_manager(m["source"])

    def set_place(self):
        """Disk › Where I keep it…: where the real disks are, for the chosen disks or sets."""
        ids = set(self.selected_ids())
        rows = [it for it in self.model.items if it.id in ids]
        by_id = {it.id: it for it in self.all_items}
        disks = [by_id[i] for it in rows for i in (it.members or (it.id,)) if i in by_id]
        if not disks:
            return
        dlg = PlaceDialog(self, disks, sorted(set(places.load(self.cat).values()), key=str.lower))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        msg = dlg.apply(self.cat)
        self.current_id = rows[0].id
        self.reload()
        self.result_label.setText(msg)

    def export_tune_list(self):
        """File > Export tune list: the Tunes view's list, switching to it if needed."""
        if self.filter != "music":
            self.set_filter("music")
        self.set_tune_view(True)
        self.export_tunes()

    def _selection_changed(self):
        n = len(self.table.selectionModel().selectedRows())
        self.gotek_btn.setText(f"Copy {n:,} to Gotek stick" if n > 1 else "Copy to Gotek stick")
        QTimer.singleShot(0, self._update_play_top)      # once the details show the new choice
        if hasattr(self, "act_play"):
            ids = self.selected_ids()
            chosen = [it for it in self.model.items if it.id in set(ids)]
            tunes = bool(chosen) and all(it.type == "Module" for it in chosen)
            self.act_play.setText("&Play tune" if tunes else "&Play in emulator")
            self.act_gotek.setText(f"Copy {n:,} to &Gotek stick…" if n > 1 else "Copy to &Gotek stick…")
            for a in (self.act_play, self.act_gotek, self.act_folder, self.act_recheck, self.act_place):
                a.setEnabled(bool(ids))
            self.act_name.setEnabled(len(chosen) == 1 and not chosen[0].members)
            self.act_repair.setEnabled(any(it.status == "error" and not it.repaired for it in chosen))
            self.act_recheck.setText(f"&Recheck {n:,} items" if n > 1 else "&Recheck")
            self.act_fav.setText("Remove from &favourites" if chosen and all(c.favourite for c in chosen)
                                 else "Add to &favourites")

    def _make_sets(self):
        self.set_rows, self.member_of, self.disk_no = make_set_items(self.all_items)
        self.fav_games = ags.favourite_games(self.cat)
        self.all_apps = None
        self.all_games = None
        self._build_all_games()               # (quick: the hard disks' lists were read with the items)

    def _grouped(self, shown, text):
        """Replace the disks of each multi-disk set with the set's own row (where its first
        listed disk was). A search hit on any disk brings in the set."""
        out, seen = [], set()
        for it in shown:
            row = self.member_of.get(it.id)
            if row is None:
                out.append(it)
                continue
            if row.id in seen:
                continue
            seen.add(row.id)
            row.found = (f"disk {self.disk_no[it.id]}: {it.found}" if text and it.found else "")
            out.append(row)
        return out

    def set_grouping(self, on):
        self.group_sets = bool(on)
        self.cat.set_meta("group_sets", self.group_sets)
        if self.group_btn.isChecked() != self.group_sets:
            self.group_btn.setChecked(self.group_sets)
        self.run_search()

    def _expand(self, ids):
        """Selected rows -> catalogue ids: a disk set's row stands for all its disks."""
        rows = {it.id: it for it in self.model.items}
        out = []
        for i in ids:
            it = rows.get(i)
            out += list(it.members) if it is not None and it.members else [i]
        return out

    def export_sets(self):
        """File > Export sets to complete: each incomplete set and the disks it needs."""
        todo = [r for r in self.set_rows if r.set_problem]
        if not todo:
            QMessageBox.information(self, "Sets to complete", "Every disk set is complete.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save the list of sets to complete",
                                              os.path.expanduser("~/TurboCAT sets to complete.csv"),
                                              "Spreadsheet (*.csv)")
        if not path:
            return
        import csv
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["Set", "Disks in set", "Disks you have", "Missing", "Damaged", "Notes", "Folder"])
            for r in todo:
                ds = r.dset
                w.writerow([ds.key, ds.expected, ", ".join(str(n) for n, _, _ in ds.disks),
                            ", ".join(map(str, ds.missing)), ", ".join(map(str, ds.problem_disks)),
                            "; ".join(ds.flags), os.path.dirname(r.path)])
        self.result_label.setText(f"Saved {_n(len(todo), 'set')} to complete to {path}")

    def show_version(self, m):
        """Show this version of a disk (the others are hidden while grouping is on)."""
        it = next((x for x in self.all_items if x.id == m["id"]), None)
        if it is None or not it.version_key:
            return
        vers.choose(self.cat, it.version_key, it.path)
        self.reload()
        if not self.group_sets:
            self.set_grouping(True)
        self.select_number(it.number)
        self.result_label.setText(f"Showing #{it.number:04d} {it.file}; the other versions are hidden "
                                  "while grouping is on (nothing is deleted)")

    # -------------------------------------------------------------- favourites
    def toggle_favourite(self):
        """Star or unstar: the tune picked in the Tunes list, else the selected rows (a disk set's
        row stars all its disks). With a hard disk's list of games in use: the game chosen there."""
        if self.details.games.hasFocus() and self.details.games.currentIndex().isValid():
            self.details.star_game()
            return
        if self.stack.currentWidget() is self.fav_view:
            idx = self.fav_view.currentIndex()
            if idx.isValid():
                self.details.star_game(idx.data(Qt.ItemDataRole.UserRole))
            return
        if self.stack.currentWidget() is self.apps_page:          # (an application has no star of its own)
            return
        if self.stack.currentWidget() is self.games_page:         # Games › By game: the game chosen there
            idx = self.games_view.currentIndex()
            if idx.isValid():
                self._star_any_game(idx.data(Qt.ItemDataRole.UserRole))
            return
        if self.filter == "music" and self.tune_view and self.stack.currentWidget() is self.tunes_table:
            idx = self.tunes_table.currentIndex()
            if idx.isValid():
                r, _ = self.tune_model.rows[self.tune_proxy.mapToSource(idx).row()]
                self._star_tunes([r])
            return
        ids = set(self.selected_ids())
        rows = [it for it in self.model.items if it.id in ids]
        if rows:
            self._star_items(rows, not all(it.favourite for it in rows))

    def _game_starred(self, g):
        on = DiskGamesModel.key(g) in favs.load(self.cat)
        self.fav_games = ags.favourite_games(self.cat)
        if self.stack.currentWidget() is self.fav_view:
            self.run_search()
        else:                        # (the list of games stays where it is)
            self._fill_chips(*self._chips_from)
            for b in (self.view_items, self.view_games):
                b.setVisible(self.filter == "favs" and bool(self.fav_games))
            self.view_games.setText(f"Games  {len(self.fav_games):,}")
        self.result_label.setText(("Added to" if on else "Removed from") + f" favourites: {g['title']}")

    def _fill_fav_games(self, text):
        """Favourites › Games: what is starred on hard disks."""
        idx = self.fav_view.currentIndex()
        was = DiskGamesModel.key(idx.data(Qt.ItemDataRole.UserRole)) if idx.isValid() else None
        self.fav_model.starred = favs.load(self.cat)
        self.fav_model.set_games(self.fav_games)
        self.fav_proxy.set_text(text)
        n = self.fav_proxy.rowCount()
        self.result_label.setText(_n(n, "favourite game") + (f" matching “{text}”" if text else
                                                             " on hard disks · double-click to play"))
        if not n:
            self.message.setText(f"No favourite games match “{text}”.")
            self.stack.setCurrentWidget(self.message)
            return
        self.stack.setCurrentWidget(self.fav_view)
        rows = [self.fav_proxy.index(i, 0) for i in range(n)]
        self.fav_view.setCurrentIndex(next(
            (i for i in rows if DiskGamesModel.key(i.data(Qt.ItemDataRole.UserRole)) == was), rows[0]))

    def _fav_game_changed(self, current, _previous=None):
        """Show the disk the chosen game is on, and the game's screenshot."""
        g = current.data(Qt.ItemDataRole.UserRole) if current.isValid() else None
        if g is None:
            return
        it = next((x for x in self.all_items if x.id == g["mid"]), None)
        if it is not None and (self.details.item is None or self.details.item.id != it.id):
            self.current_id = it.id
            self.details.show_item(it)
        self.details.show_game_picture(g, at_top=True)
        self.play_top.setText("Play")
        self.play_top.setEnabled(True)
        self.play_top.setToolTip("Start this game")

    def _play_fav_game(self, index):
        g = index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        if g is None or (QGuiApplication.mouseButtons() != Qt.MouseButton.NoButton
                         and on_star(self.fav_view, index)):
            return
        self.play_in_emulator([g["mid"]], game=g)

    # -------------------------------------------------------------- Games › every game
    def _build_all_games(self):
        """Every game, once (library.py): the game items shown in the list (a set as one), and
        the games inside the hard disk images."""
        entries, hdfs, seen = [], [], set()
        for it in self.all_items:
            if it.spare_of or it.version_of:
                continue
            if it.type == "HDF":
                hdfs.append((it.id, it.path))
                continue
            if not it.game:
                continue
            row = self.member_of.get(it.id, it)
            if row.id in seen:
                continue
            seen.add(row.id)
            title = name_parts(row.file)[0] if row.members else _title_line(it)
            entries.append(library.loose_entry(row.id, title, row.path, it.key, line=_type_line(row),
                                               pic=it.pic or row.pic))
        entries += library.hdf_entries(self.cat, hdfs)
        self.all_games = library.merge(entries)

    def _fill_all_games(self, text):
        """Games › Games: every game in the collection, inside hard disk images too."""
        if self.all_games is None:
            self._build_all_games()
        idx = self.games_view.currentIndex()
        was = idx.data(Qt.ItemDataRole.UserRole)["title"] if idx.isValid() else None
        self.games_model.starred = favs.load(self.cat)
        key = self.games_list.currentData()
        rows = lists.rows(key, self.all_games) if key else self.all_games
        self.games_model.set_games(rows)
        self.games_index.setVisible(not key)            # a list is in its own order, not A to Z
        self.games_proxy.set_text(text)
        n = self.games_proxy.rowCount()
        self.games_index.set_rows([self.games_proxy.index(i, 0).data(Qt.ItemDataRole.UserRole)["title"]
                                   for i in range(n)])
        inside = sum(1 for g in self.all_games if any(c["item"] is None for c in g["copies"]))
        if key:
            have = sum(1 for g in rows if g["copies"])
            self.result_label.setText(f"{lists.LISTS[key][0]}: you have {have} of {len(rows)}" +
                                      (f" · {n} matching “{text}”" if text else ""))
        else:
            self.result_label.setText(
                _n(n, "game") + (f" matching “{text}”" if text else
                                 f" · {inside:,} of them on hard disks · double-click to play"))
        if not n:
            self.message.setText(f"No games match “{text}”." if text else "No games in the catalogue.")
            self.stack.setCurrentWidget(self.message)
            return
        self.stack.setCurrentWidget(self.games_page)
        rows = [self.games_proxy.index(i, 0) for i in range(n)]
        self.games_view.setCurrentIndex(next(
            (i for i in rows if i.data(Qt.ItemDataRole.UserRole)["title"] == was), rows[0]))

    def _games_list_chosen(self):
        self.cat.set_meta("games_list", self.games_list.currentData())
        self.run_search()

    def _show_copy(self, c):
        """Show the item a copy of a game is (or is on), and a hard disk game's screenshot."""
        it = next((x for x in self.set_rows + self.all_items if x.id == c["mid"]), None)
        if it is not None and (self.details.item is None or self.details.item.id != it.id):
            self.current_id = it.id
            self.details.show_item(it)
        if c["item"] is None:
            self.details.show_game_picture(c, at_top=True)

    def _jump_to_row(self, row):
        """The index strip: the first game under that letter, at the top of the list."""
        idx = self.games_proxy.index(row, 0)
        view = self.games_views.currentWidget()
        view.setCurrentIndex(idx)
        view.scrollTo(idx, QAbstractItemView.ScrollHint.PositionAtTop)

    def _show_boxes(self, on):
        self.games_model.boxes = on
        self.games_model.online = bool(self.cat.get_meta("online_pictures", False))
        (self.pics_boxes if on else self.pics_titles).setChecked(True)
        self.games_views.setCurrentWidget(self.games_wall if on else self.games_view)

    def set_game_pictures(self, boxes):
        """Games › By game: a list with title screens, or a wall of boxes. Boxes come from the
        internet, so the first time it asks, like Find pictures online."""
        if boxes and not self.cat.get_meta("online_pictures", False):
            self.find_online()
            if not self.cat.get_meta("online_pictures", False):
                self._show_boxes(False)
                return
        self.cat.set_meta("games_boxes", bool(boxes))
        self._show_boxes(boxes)
        idx = self.games_view.currentIndex()
        if idx.isValid():
            self.games_views.currentWidget().scrollTo(idx, QAbstractItemView.ScrollHint.PositionAtCenter)
            self._any_game_changed(idx)

    def _read_art(self):
        """Fetch the pictures asked for, the newest first: what has scrolled away can wait."""
        if self.closing or self.art_wait:
            return
        if self.art_reader is not None and self.art_reader.isRunning():
            self.art_timer.start(150)
            return
        q = self.games_model.art_queue
        batch, self.games_model.art_queue = q[-24:], q[-200:-24]
        if not batch:
            return
        self.games_model.art_busy = set(batch)
        self.art_reader = ArtReader(batch[::-1])
        self.art_reader.got.connect(self._art_read)
        self.art_reader.finished.connect(self._art_done)
        self.art_reader.start()

    def _art_done(self):
        model = self.games_model
        # what failed on its own (a slow reply) is asked for again when next drawn or chosen
        model.art_busy = set()
        if self.art_reader.ok and not model.art_queue:
            self.games_wall.viewport().update()
        if not self.art_reader.ok:
            # no internet: try again in a minute, rather than at every redraw
            self.art_wait = True
            if self.stack.currentWidget() is self.games_page and model.boxes:
                self.result_label.setText("Can't reach the online picture collection just now: "
                                          "trying again in a minute")
            self.games_model.art_queue = []
            QTimer.singleShot(60000, self._art_retry)
            return
        if self.games_model.art_queue:
            self.art_timer.start()

    def _art_retry(self):
        self.art_wait = False
        if not self.closing:
            self.games_wall.viewport().update()

    def _art_read(self, title, kind, path):
        self.games_model.art_read(title, kind, path)
        g = self.details.game_card.game
        if g is not None and g["title"] == title:
            self._show_art(g, fresh=kind if path else None)

    def _show_art(self, g, fresh=None):
        """The chosen game's box, title screen and in-game shot in the panel on the right."""
        if not self.cat.get_meta("online_pictures", False):
            return
        card, model = self.details.game_card, self.games_model
        art = {k: model.ask_art(g["title"], k) for k in gameart.KINDS}
        card.set_art(art)
        # the box above, in the wall; and any picture at all where there was none
        if (model.boxes and art[gameart.BOX] and fresh in (None, gameart.BOX)) or \
                (fresh and not card.picture.isVisibleTo(card)):
            card.set_picture(art[gameart.BOX if model.boxes and art[gameart.BOX] else fresh])

    def _read_shots(self):
        """Read the screenshots the Games list is waiting for, a batch at a time, in the background."""
        if self.shot_reader is not None and self.shot_reader.isRunning():
            self.shot_timer.start(200)
            return
        wanted, self.games_model.queue = self.games_model.queue, []
        if not wanted:
            return
        self.shot_reader = ShotReader(wanted)
        self.shot_reader.got.connect(self._shot_read)
        self.shot_reader.finished.connect(lambda: self.games_model.queue and self.shot_timer.start())
        self.shot_reader.start()

    def _shot_read(self, source, picture, path):
        self.games_model.shot_read(source, picture, path)
        g = self.details.game_card.game
        if path and g is not None and g.get("shot") and (g["shot"]["source"], g["shot"]["picture"]) == (source, picture):
            self.details.game_card.set_picture(path)

    # -------------------------------------------------------------- Utilities › By application
    def _build_apps(self):
        items = {}
        for it in self.all_items:
            if not it.spare_of and (it.type == "HDF" or not it.game):
                items[it.id] = (library.disk_name(it.path) if it.type == "HDF" else _title_line(it),
                                it.path, it.type == "HDF")
        self.app_items = items
        self.all_apps = apps.find(self.cat, items)
        self.apps_model.icons = {t: p for t, p in self.apps_model.icons.items() if p}    # look again for the rest

    def _fill_apps(self, text):
        words, kind = search_words(text), self.apps_kind.currentData()
        rows = [g for g in self.all_apps if (not kind or g["kind"] == kind) and
                (not words or matches(words, g["title"], apps.KIND_NAMES[g["kind"]], " ".join(g["places"])))]
        idx = self.apps_view.currentIndex()
        was = idx.data(Qt.ItemDataRole.UserRole)["title"] if idx.isValid() else None
        self.apps_model.set_rows(rows)
        self.result_label.setText(_n(len(rows), "application") + (f" matching “{text}”" if text else ""))
        # (the page stays when a kind has none, so that another can be chosen)
        self.stack.setCurrentWidget(self.apps_page)
        if rows:
            self.apps_view.setCurrentIndex(self.apps_model.index(
                next((n for n, g in enumerate(rows) if g["title"] == was), 0), 0))
        else:
            self.details.clear()

    def _app_changed(self, current, _previous=None):
        g = current.data(Qt.ItemDataRole.UserRole) if current.isValid() else None
        if g is None:
            return
        self.details.show_app(g, lambda c: self.play_in_emulator([c["mid"]]), self._show_app_copy,
                              self.apps_model.icon(g["title"]))
        self._update_play_top()

    def _read_app_icons(self):
        """Read the Workbench icons in the background: what is on show first, then all the rest."""
        if self.closing or not self.all_apps:
            return
        titles, self.apps_model.queue = self.apps_model.queue, []
        if self.app_icon_reader is not None and self.app_icon_reader.isRunning():
            self.app_icon_reader.first(titles)
            return
        titles = list(dict.fromkeys(titles + [g["title"] for g in self.all_apps]))
        titles = [t for t in titles if t not in self.apps_model.icons]
        by_title = {g["title"]: g for g in self.all_apps}
        named, wanted = apps.named_icons(self.cat, self.app_items), []
        for t in titles:
            sources = apps.icon_sources(self.cat, by_title[t], named) if t in by_title else []
            if sources:
                wanted.append((t, sources))
            else:
                self._app_icon_read(t, "")
        if not wanted:
            return
        self.app_icon_reader = AppIconReader(wanted)
        self.app_icon_reader.got.connect(self._app_icon_read)
        self.app_icon_reader.start()

    def _app_icon_read(self, title, path):
        self.apps_model.icon_read(title, path)
        card = self.details.app_card
        if path and getattr(card, "app", None) is not None and card.app["title"] == title:
            card.set_icon(path)

    def _show_app_copy(self, c):
        """The disk a copy is on, in the list of every item."""
        it = next((x for x in self.all_items if x.id == c["mid"]), None)
        self.view_items.setChecked(True)
        self.search.edit.clear()
        # another version of a disk is on that disk's row
        self.current_id = it.version_of if it is not None and it.version_of and self.group_sets else c["mid"]
        self.set_filter("all")

    def _app_disk(self):
        """The chosen application's first copy on a disk that can be started, or None."""
        idx = self.apps_view.currentIndex()
        copies = idx.data(Qt.ItemDataRole.UserRole)["copies"] if idx.isValid() else []
        return next((c for c in copies if not c["hard"] and not c["inner"]), None)

    def _any_game_changed(self, current, _previous=None):
        g = current.data(Qt.ItemDataRole.UserRole) if current.isValid() else None
        if g is None:
            return
        self.details.show_game(g, self.games_model.picture(g), self._play_copy, self._show_copy_in_list)
        self.details.game_card.set_art({})
        self._show_art(g)
        self.play_top.setText("Play")
        self.play_top.setEnabled(bool(g["copies"]))
        self.play_top.setToolTip("Start this game from " + g["copies"][0]["where"] if g["copies"] else
                                 "You don't have this one")

    def _play_copy(self, c):
        if c["item"] is None:
            self.play_in_emulator([c["mid"]], game=c)
            return
        row = next((x for x in self.set_rows if x.id == c["item"]), None)
        self.play_in_emulator(list(row.members) if row is not None else [c["item"]])

    def _play_any_game(self, index):
        g = index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        if g is None or not g["copies"] or (QGuiApplication.mouseButtons() != Qt.MouseButton.NoButton
                         and self.games_views.currentWidget() is self.games_view
                         and on_star(self.games_view, index)):
            return
        self._play_copy(g["copies"][0])

    def _any_game_menu(self, pos):
        view = self.games_views.currentWidget()
        index = view.indexAt(pos)
        g = index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        if g is None or not g["copies"]:
            return
        menu = QMenu(self)
        for c in g["copies"]:
            where = c["where"] + (" (hard disk)" if c["item"] is None else "")
            menu.addAction(f"Play from {where}", lambda c=c: self._play_copy(c))
        menu.addSeparator()
        for c in g["copies"]:
            menu.addAction(f"Show {c['where']} in the list", lambda c=c: self._show_copy_in_list(c))
        menu.addSeparator()
        starred = CollectionGamesModel.key(g) in self.games_model.starred
        menu.addAction("Remove from favourites" if starred else "Add to favourites",
                       lambda: self._star_any_game(g))
        menu.exec(view.viewport().mapToGlobal(pos))

    def _show_copy_in_list(self, c):
        """Back to the list of items, with the copy's item (or its hard disk) selected."""
        self.current_id = c["mid"]
        self.view_items.setChecked(True)
        if c["item"] is None:
            self.set_filter("all")             # a hard disk isn't always listed among the games
        else:
            self.run_search()

    def _star_any_game(self, g):
        if not g["copies"]:
            return
        c = g["copies"][0]
        if c["item"] is None:
            self.details.star_game(c)
        else:
            row = next((x for x in self.set_rows + self.all_items if x.id == c["item"]), None)
            if row is not None:
                self._star_items([row], not row.favourite)
        self.games_model.set_starred(favs.load(self.cat))

    def _star_items(self, rows, on):
        by_id = {it.id: it for it in self.all_items}
        targets = []
        for row in rows:
            targets += [by_id[i] for i in row.members if i in by_id] if row.members else [by_id.get(row.id, row)]
        favs.set_favourite(self.cat, {favs.item_key(it.key) for it in targets}, on)
        for it in targets:
            it.favourite = on
        for row in self.set_rows:
            row.favourite = any(by_id[i].favourite for i in row.members if i in by_id)
        self.run_search()
        n = len(rows)
        self.result_label.setText(("Added to" if on else "Removed from") + f" favourites: "
                                  + (rows[0].file if n == 1 else _n(n, "item")))
        self.tv_timer.start()

    def _star_tunes(self, tunes):
        keys = {favs.tune_key(r) for r in tunes}
        on = not keys <= favs.load(self.cat)       # the Tunes list may not have been opened yet
        favs.set_favourite(self.cat, keys, on)
        self.tune_model.starred = {k for k in favs.load(self.cat) if k[0] == "tune"}
        if self.fav_tunes_btn.isChecked():
            self._fill_tunes(self.search.edit.text().strip())
        else:
            self.tune_model.refresh()
        self.player_bar.show_star()
        self.details.show_stars()
        self.result_label.setText(("Added to" if on else "Removed from") + " favourite tunes: "
                                  + TuneModel.title(tunes[0]))
        self.tv_timer.start()

    def _row_clicked(self, index):
        """A click on a row's star stars or unstars it."""
        if index.column() != 0:
            return
        pos = self.table.viewport().mapFromGlobal(QCursor.pos())
        if star_rect(self.table.visualRect(index)).adjusted(-4, -4, 4, 4).contains(pos):
            it = self.model.items[index.row()]
            self._star_items([it], not it.favourite)

    def _tune_clicked(self, index):
        """A click on a tune's note (or star) stars or unstars it."""
        if index.column() != 0:
            return
        pos = self.tunes_table.viewport().mapFromGlobal(QCursor.pos())
        if pos.x() - self.tunes_table.visualRect(index).left() <= 26:
            r, _ = self.tune_model.rows[self.tune_proxy.mapToSource(index).row()]
            self._star_tunes([r])

    def _make_welcome(self):
        """What an empty catalogue shows (a new user's first start): what TurboCAT does and one
        button to begin, instead of an empty list."""
        w = QWidget()
        w.setObjectName("welcome")
        outer = QVBoxLayout(w)
        outer.setContentsMargins(30, 30, 30, 30)
        row = QHBoxLayout()
        col = QWidget()
        col.setMaximumWidth(560)
        v = QVBoxLayout(col)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        row.addStretch(1)
        row.addWidget(col, 4)
        row.addStretch(1)
        outer.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(2)

        def label(text, size, name=None, weight=QFont.Weight.Normal, rich=False):
            lab = QLabel(text)
            if name:
                lab.setObjectName(name)
            lab.setFont(ui_font(size, weight))
            lab.setWordWrap(True)
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if rich:
                lab.setTextFormat(Qt.TextFormat.RichText)
            v.addWidget(lab)
            return lab

        label(f"Welcome to {APP_NAME}", 22, "welcomeHead", QFont.Weight.Bold)
        label("Choose the folder where you keep your Amiga disk images (ADF, DMS, LHA, ZIP…). "
              "TurboCAT reads every disk in it, and in the folders inside it, so you can search, "
              "play and copy them. Your files are only read, never changed.", 14)
        v.addSpacing(6)
        go = QPushButton("Choose your Amiga folder…")
        go.setObjectName("primary")
        go.setFont(ui_font(15, QFont.Weight.DemiBold))
        go.setMinimumHeight(44)
        go.clicked.connect(self.scan_folder)
        v.addWidget(go, 0, Qt.AlignmentFlag.AlignHCenter)
        self.welcome_btn = go
        v.addSpacing(6)
        more = label("Later, Scan › Scan folder… adds more folders. To play disks you'll need an "
                     f"emulator and Kickstart ROMs: <a href='setup' style='color:{C['accent'].name()}'>"
                     "Check setup</a> says what's "
                     "installed.", 12, "welcomeMore", rich=True)
        more.linkActivated.connect(lambda _l: self.check_setup())
        return w

    def _update_turboview(self):
        """Write TurboView's copy of the catalogue (with the favourites), in the background."""
        if self.tv_worker is not None or self.worker is not None:
            self.tv_timer.start()          # busy: try again shortly (the picture search doesn't
            return                         # hold it up: TurboView would wait hours for that)
        self.tv_worker = TurboViewWorker(self.db_path)
        self.tv_worker.finished.connect(lambda: setattr(self, "tv_worker", None))
        self.tv_worker.start()

    def keep_copy(self, m):
        """Keep this copy of a duplicate disk: it is shown, the others become spares."""
        it = next((x for x in self.all_items if x.id == m["id"]), None)
        if it is None or not it.dup_key:
            return
        dupes.choose(self.cat, it.dup_key, it.path)
        self.reload()
        self.select_number(it.number)
        self.result_label.setText(f"Keeping #{it.number:04d} {it.file}; the other "
                                  f"cop{'y is' if it.copies == 2 else 'ies are'} now spare "
                                  f"(nothing is deleted)")

    def _missing_emulator(self, title):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setIcon(QMessageBox.Icon.Information)
        box.setText("No Amiga emulator was found.")
        box.setInformativeText("TurboCAT starts disks in Amiberry or FS-UAE. Check setup shows how to "
                               "install one on this computer.")
        go = box.addButton("Check setup…", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is go:
            self.check_setup()

    def report(self, kind="problem", error="", happened=""):
        dlg = FeedbackDialog(self, kind, error, items=len(getattr(self, "all_items", []) or []),
                             happened=happened)
        dlg.exec()
        dlg.deleteLater()

    def show_crash(self, exc_type, exc, tb):
        """An unexpected error: say so plainly, once per kind of error, and offer to report it.
        The kill switch: the box's "Don't show these again" (or Help › Show error reports) turns
        the boxes off for good, and TurboCAT pauses them by itself for the rest of the session when
        they come too often. Either way, if there were real errors, it offers one report saying why."""
        if issubclass(exc_type, sqlite3.OperationalError) and "locked" in str(exc):
            # Not a fault: a scan held the catalogue (a big hard disk image takes a while) and a
            # change made meanwhile had to wait too long. Say so; nothing else is affected.
            self.foot_left.setText("TurboCAT was busy saving the scan, so your last change wasn't "
                                   "saved. Try it again when the scan has finished.")
            return
        log = self.__dict__.setdefault("crash_log", feedback.CrashLog())
        log.add(exc_type, exc, tb)
        if getattr(self, "closing", False) or getattr(self, "crash_open", False):
            return
        if not self.error_reports_on() or getattr(self, "crash_paused", False):
            self.foot_left.setText(f"TurboCAT hit a problem ({exc_type.__name__}); error reports are off. "
                                   "Help › Report a problem… if something isn't working.")
            return
        sig = (exc_type.__name__, str(exc)[:200])
        seen = self.__dict__.setdefault("crashes_seen", set())
        if sig in seen:
            return
        seen.add(sig)
        if log.storm():
            self.crash_paused = True
            self.foot_left.setText("Error reports paused for now: they were coming too often.")
            self._offer_switch_report("auto")
            return
        self.crash_open = True
        try:
            details = feedback.error_text(exc_type, exc, tb)
            box = QMessageBox(QMessageBox.Icon.Warning, "TurboCAT hit a problem",
                              "Something went wrong inside TurboCAT.", parent=self)
            box.setObjectName("crashBox")
            box.setInformativeText(
                "Your catalogue is saved as TurboCAT goes, so nothing already done is lost. You can "
                "carry on; if things look wrong, close TurboCAT and start it again.\n\n"
                "Reporting it helps get it fixed: what went wrong (Show Details…) is filled in for you.")
            box.setDetailedText(details)
            stop = QCheckBox("Don't show these again")
            stop.setToolTip("Turns these boxes off. Help › Show error reports turns them back on.")
            box.setCheckBox(stop)
            rep_btn = box.addButton("Report it…", QMessageBox.ButtonRole.AcceptRole)
            copy_btn = box.addButton("Copy details", QMessageBox.ButtonRole.ActionRole)
            box.addButton("Carry on", QMessageBox.ButtonRole.RejectRole)
            log.box_shown()
            box.exec()
            if box.clickedButton() is copy_btn:
                QGuiApplication.clipboard().setText(details)
            elif box.clickedButton() is rep_btn:
                self.report("problem", details)
            if stop.isChecked():
                self.set_error_reports(False, offer=box.clickedButton() is not rep_btn)
        finally:
            self.crash_open = False

    def error_reports_on(self):
        return bool(self.cat.get_meta("error_reports", True))

    def set_error_reports(self, on, offer=True):
        """Help › Show error reports, or the box's "Don't show these again"."""
        self.cat.set_meta("error_reports", bool(on))
        if hasattr(self, "act_errors"):
            self.act_errors.setChecked(bool(on))
        if on:
            self.crash_paused = False
        elif offer:
            self._offer_switch_report("user")

    def _offer_switch_report(self, how):
        """Error reports were switched off: if there was a real reason (errors this session), offer
        once to tell the people working on TurboCAT why. Nothing is sent unless the tester does."""
        log = getattr(self, "crash_log", None)
        if log is None or not log.errors or getattr(self, "switch_offered", False):
            return
        self.switch_offered = True
        reason = log.reason(how)
        ask = QMessageBox(QMessageBox.Icon.Information, "Error reports",
                          ("TurboCAT has hit several problems in a short time, so it will stop "
                           "interrupting you with them until you start it again." if how == "auto" else
                           "Error reports are off. Help › Show error reports turns them back on.")
                          + "\n\nTelling the people working on TurboCAT what happened helps get it fixed. "
                          "Nothing is sent unless you choose to.", parent=self)
        ask.setObjectName("errorReportsBox")
        ask.setDetailedText(reason)
        go = ask.addButton("Report it…", QMessageBox.ButtonRole.AcceptRole)
        ask.addButton("No thanks", QMessageBox.ButtonRole.RejectRole)
        self.crash_open = True
        try:
            ask.exec()
        finally:
            self.crash_open = False
        if ask.clickedButton() is go:
            first = log.kinds()[0]
            self.report("problem", reason,
                        happened=f"Error reports were switched off ({'paused by TurboCAT' if how == 'auto' else 'by me'}): "
                                 f"{len(log.errors)} errors, mostly {first[0]}: {first[1]}")

    def check_setup(self):
        dlg = SetupDialog(self, on_identify=self.identify_online)
        dlg.exec()
        missing = sorted(c.name for c in dlg.checks if c.status != setupcheck.OK and c.important)
        self.cat.set_meta("setup_seen", missing)
        self._show_setup_status(dlg.feats)
        dlg.deleteLater()

    def setup_features(self, checks):
        try:
            imp = setupcheck.impact(self.cat)
        except Exception:
            imp = {}
        return setupcheck.features(checks, imp, emulator.find_kickstarts())

    def _show_setup_status(self, feats):
        """The toolbar's Setup button: a green, amber or red mark, and what isn't working on hover."""
        state = setupcheck.overall(feats)
        self.setup_btn.setIcon(QIcon(icon({setupcheck.OK: "ok", setupcheck.PARTIAL: "warning"}.get(
            state, "problem"), 16)))
        gaps = [f for f in feats if f.status != setupcheck.OK]
        self.setup_btn.setToolTip(
            "Everything works on this computer." if not gaps else
            "Not everything works yet:\n" + "\n".join(f"• {f.name}: {f.effect}" for f in gaps)
            + "\n\nClick for what to install.")

    def _setup_on_start(self):
        """Once, if something important is missing (and again if what is missing changes)."""
        try:
            checks = setupcheck.run(music_versions=music.versions())
        except Exception:
            return
        self._show_setup_status(self.setup_features(checks))
        missing = sorted(c.name for c in checks if c.status != setupcheck.OK and c.important)
        if missing and missing != self.cat.get_meta("setup_seen"):
            if not _has_disks(self.cat):
                self.setup_after_scan = True    # a new user sees the welcome first; the report
                return                          # comes once there are disks it matters for
            self.check_setup()

    IDEA_NUDGE_AT = 10            # starts before the one-off reminder of the suggestion box

    def _count_start(self):
        starts = (self.cat.get_meta("starts", 0) or 0) + 1
        self.cat.set_meta("starts", starts)
        if starts >= self.IDEA_NUDGE_AT and not self.cat.get_meta("idea_nudged", False):
            QTimer.singleShot(8000, self._idea_nudge)       # once the window has settled

    def _idea_nudge(self):
        """Show the reminder once: not over another window, nor while TurboCAT is busy."""
        if (QApplication.activeModalWidget() is not None or getattr(self, "closing", False)
                or self._busy() or not self.isVisible() or not self.idea_link.isVisible()):
            QTimer.singleShot(60000, self._idea_nudge)       # try again in a minute
            return
        self.cat.set_meta("idea_nudged", True)
        self.nudge = IdeaNudge(self, lambda: self.report("idea"))
        self.nudge.show_above(self.idea_link)

    def turboview_real(self):
        dlg = RealAmigaDialog(self)
        dlg.exec()
        dlg.deleteLater()

    def show_about(self):
        dlg = AboutDialog(self, self.cat, self.db_path)
        dlg.exec()
        dlg.deleteLater()      # don't leave it to Python's shutdown (that crashed on exit)

    def _update_play_top(self):
        """The toolbar's Play: on when what is selected can be played, and says what it plays."""
        ids = set(self.selected_ids())
        chosen = [it for it in self.model.items if it.id in ids]
        if self.stack.currentWidget() is self.games_page:          # Games › By game
            idx = self.games_view.currentIndex()
            on, text = idx.isValid() and bool(idx.data(Qt.ItemDataRole.UserRole)["copies"]), "Play"
        elif self.stack.currentWidget() is self.apps_page:         # Utilities › By application
            on, text = self._app_disk() is not None, "Play"
        elif not chosen:
            on, text = False, "Play"
        elif all(it.type == "Module" for it in chosen):
            on, text = True, "Play tune" if len(chosen) == 1 else f"Play {len(chosen)} tunes"
        elif len(chosen) == 1 and self.details.item is chosen[0]:
            d = self.details.play_btn
            on, text = d.isVisibleTo(self.details) and d.isEnabled(), "Play"
            if d.text() == "Play a good copy":
                text = "Play a good copy"
        else:
            on, text = True, "Play"
        self.play_top.setText(text)
        self.play_top.setEnabled(on)
        self.play_top.setToolTip(PLAY_TIP.replace("this disk", "the selected disk") if on else
                                 "Select a disk, game or tune to play it" if not chosen else
                                 "This one can't be played: it isn't a disk an emulator can start")

    def play_selected(self):
        """Double-click / Ctrl+P: a tune on its own plays in TurboCAT's player; disks start in
        the emulator."""
        if self.stack.currentWidget() is self.fav_view:       # Favourites › Games
            self._play_fav_game(self.fav_view.currentIndex())
            return
        if self.stack.currentWidget() is self.apps_page:      # Utilities › By application
            c = self._app_disk()
            if c is not None:
                self.play_in_emulator([c["mid"]])
            return
        if self.stack.currentWidget() is self.games_page:     # Games › Games
            idx = self.games_view.currentIndex()
            copies = idx.data(Qt.ItemDataRole.UserRole)["copies"] if idx.isValid() else []
            if copies:
                self._play_copy(copies[0])
            return
        ids = self.selected_ids()
        chosen = [it for it in self.model.items if it.id in set(ids)]
        ids = self._expand(ids)
        if chosen and all(it.type == "Module" for it in chosen):
            rows, labels = [], []
            for it in chosen:
                for r in self.cat.db.execute("SELECT * FROM music WHERE key=? ORDER BY rowid", (it.key,)):
                    rows.append(r)
                    labels.append(f"#{it.number:04d}")
            if rows:
                self.player_bar.play(rows, 0, labels=labels)
            return
        if len(chosen) == 1 and self.details.item is chosen[0] and self.details.play_ids:
            if not self.details.play_btn.isEnabled():       # an empty file with no good copy
                self.result_label.setText(self.details.play_btn.toolTip())
                return
            ids = self.details.play_ids                     # e.g. a good copy of an empty coverdisk
        self.play_in_emulator(ids)

    def play_in_emulator(self, ids=None, game=None):
        """Start the selected disks in Amiberry or FS-UAE (a single disk brings its whole set), or
        one game from a hard disk's AGS2 menu."""
        ids = ids or self.selected_ids()
        if not ids:
            return
        if self.emulators is None:
            self.emulators = emulator.find_emulators()
        if not self.emulators:
            self._missing_emulator("Play in emulator")
            return
        dlg = PlayDialog(self, self.cat, ids, self.emulators, game=game)
        dlg.exec()

    def start_turboview(self):
        """Boot an emulated A1200 from the TurboView folder, with the collection mounted."""
        folder = self.cat.get_meta("turboview_dir") or turboview.default_folder()
        if self.emulators is None:
            self.emulators = emulator.find_emulators()
        emu = self.cat.get_meta("emulator", "amiberry")
        if emu not in (self.emulators or {}):
            emu = next(iter(self.emulators or {}), None)
        # FS-UAE shows only part of TurboView's 1280x512 screen, so there it opens a 640x512 one
        screen = "HIGH" if emu == "fs-uae" else "SUPER"
        if not turboview.install(folder, screen) or not os.path.exists(os.path.join(folder, "TurboCAT.cat")):
            missing = "the TurboView program" if not os.path.exists(os.path.join(folder, "TurboView")) \
                else "the catalogue (it is written after the next look through the disks)"
            QMessageBox.information(self, "TurboView", f"TurboView can't start yet: {missing} "
                                    f"is not in {folder}.")
            return
        if emu is None:
            self._missing_emulator("TurboView")
            return
        rom = emulator.find_kickstarts().get("A1200")
        cmd = emulator.turboview_command(emu, self.emulators[emu], rom, folder,
                                         turboview.roots_with_volumes(self.cat),
                                         display=self.cat.get_meta("emulator_display", "fullscreen"))
        emulator.launch(cmd)

    def play_music(self, rows, index):
        it = next((x for x in self.model.items if x.id == self.current_id), None)
        self.player_bar.play(rows, index, f"#{it.number:04d}" if it else "")

    def copy_to_gotek(self, ids=None):
        ids = ids or self._expand(self.selected_ids())
        if not ids:
            return
        GotekDialog(self, self.cat, self.db_path, ids).exec()

    def _select_row(self, row):
        self.table.setCurrentIndex(self.model.index(row, 0))
        self.table.scrollTo(self.model.index(row, 0), QAbstractItemView.ScrollHint.EnsureVisible)

    def select_number(self, number):
        """Select item #number, clearing the search if it is filtered out (used by links)."""
        for attempt in range(3):
            for row, it in enumerate(self.model.items):
                if it.number == number:
                    self._select_row(row)
                    return
            if self.group_sets and any(it.number == number for it in self.all_items
                                       if it.id in self.member_of or it.version_of):
                self.set_grouping(False)       # a disk of a set: show the disks one per row
                continue
            # Not on show: clear the search and chips; a hidden spare copy is in Duplicates.
            self.filter = "all" if attempt == 0 else "dups"
            self.chips[self.filter][0].setChecked(True)
            self.search.edit.clear()
            self.run_search()

    def _make_chip(self, key, label, ico, layout):
        """One filter chip. Chips kept in More (layout None) are never shown themselves: the More
        button stands in for them."""
        b = QPushButton(label, self)
        b.setObjectName("chip")
        b.setCheckable(True)
        b.setFont(ui_font(13, QFont.Weight.DemiBold))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        if ico:
            label = " " + label
            b.setIcon(QIcon(icon(ico, 16)))
            b.setIconSize(QSize(16, 16))
        b.setProperty("hasIcon", bool(ico))
        b.setText(label)
        b.clicked.connect(lambda _=False, k=key: self.set_filter(k))
        self.chip_group.addButton(b)
        self.chips[key] = (b, label)
        if layout is not None:
            layout.addWidget(b)
        else:
            b.hide()

    def _show_more(self):
        self.more_btn.setChecked(self.filter in self.more_keys)
        self.more_menu.exec(self.more_btn.mapToGlobal(QPoint(0, self.more_btn.height() + 2)))

    def set_filter(self, key):
        if key in ("games", "utils") and self.filter != key:
            self.view_games.setChecked(True)      # the Games chip opens the list of every game
        self.filter = key
        self.chips[key][0].setChecked(True)
        self.run_search()

    def _fill_chips(self, matched, everything=None):
        """Show each chip's count within the current search; hide empty ones.
        matched: what the list shows (spares hidden); everything: spares too."""
        self._chips_from = (matched, everything)
        for key, (b, label) in self.chips.items():
            hits = [it for it in matched if FILTER_TEST[key](it)
                    and (key == "empty" or it.status != "empty")]   # empty files: only under Empty
            if key == "dups":
                n = len({it.dup_key for it in (everything or matched) if it.copies > 1})
                b.setText(f"{label}  {n:,}")
            else:
                n = len(hits)
                if key == "favs":                 # and the starred games on hard disks
                    words = search_words(self.search.edit.text().strip())
                    n += sum(1 for g in self.fav_games if not words or matches(words, g["title"], g["name"]))
                if key == "games" and self.all_games is not None:     # every game, inside hard disks too
                    words = search_words(self.search.edit.text().strip())
                    n = sum(1 for g in self.all_games
                            if not words or matches(words, g["title"], " ".join(g["places"])))
                b.setText(f"{label}  {n:,}")
            if key in self.more_keys:
                self.more_actions[key].setText(f"{label.strip()}  {n:,}")
                self.more_actions[key].setVisible(n > 0 or key == self.filter)
            else:
                b.setVisible(key in ("all", self.filter) or n > 0)
        # More: shows the chosen one when it is one of its own, and hides when it has nothing
        if hasattr(self, "more_btn"):
            chosen = self.filter in self.more_keys
            self.more_btn.setChecked(chosen)
            self.more_btn.setText(f"{self.chips[self.filter][1].strip()}  "
                                  f"{len([i for i in matched if FILTER_TEST[self.filter](i)]):,}  ▾"
                                  if chosen else "More  ▾")
            self.more_btn.setVisible(chosen or any(a.isVisible() for a in self.more_actions.values()))
        # the Needs attention row goes when nothing needs attention
        for row_w, keys in self.chip_rows:
            row_w.setVisible(any(not self.chips[k][0].isHidden() for k in keys))

    def focus_search(self):
        self.search.edit.setFocus()
        self.search.edit.selectAll()

    # -------------------------------------------------------------- scanning
    def scan_folder(self):
        start = (self.cat.scan_roots() or [os.path.expanduser("~")])[0]
        folder = QFileDialog.getExistingDirectory(self, "Scan a folder of Amiga disk images", start)
        if folder:
            sel = self.cat.selection()          # ticks it in Scan folders, even if it was left out
            sel.tick(folder)
            self.cat.save_selection(sel)
            self._start_scan([folder], f"Scanning {folder}…")

    def manage_scan_folders(self):
        """File > Scan folders…: change which folders are scanned, then scan any added back."""
        if self.worker is not None:
            self.result_label.setText("Wait for the scan to finish, then change the scan folders.")
            return
        dlg = ScanFoldersDialog(self, self.cat)
        dlg.exec()
        if not dlg.changed:
            return
        self.reload()
        if dlg.rescan:
            self.rescan()                      # unchanged files are skipped, so this is quick
        else:
            self.result_label.setText("Scan folders saved.")

    def rescan(self):
        roots = self.cat.scan_roots()
        if not roots:
            self.scan_folder()
            return
        self._start_scan(None, f"Rescanning {len(roots)} folder{'s' if len(roots) > 1 else ''}…")
        self.scan_bar.setToolTip("Rescanning:\n" + "\n".join(roots))

    def make_repaired_copy(self, media_id=None):
        """Disk > Make repaired copy…: say what would be done, ask, then build it."""
        if self.worker is not None:
            self.result_label.setText("Wait for the scan to finish, then try again.")
            return
        ids = [media_id] if media_id else self._expand(self.selected_ids())
        p = next((x for x in (repair.plan(self.cat, i) for i in ids) if x), None)
        if p is None:
            QMessageBox.information(self, "Make repaired copy",
                                    "None of the selected disks has damaged files that TurboCAT can "
                                    "put back. (It can only rebuild AmigaDOS floppy disks.)")
            return
        if not p.usable(with_unsure=True):
            QMessageBox.information(
                self, "Make repaired copy",
                f"#{p.number:04d} can't be repaired from your collection: none of its damaged files "
                "are on your other disks.")
            return
        ask = RepairDialog(self, p)
        if ask.exec() != QDialog.DialogCode.Accepted:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            res = repair.build(self.cat, p, with_unsure=ask.with_unsure(), mark=ask.mark())
        except Exception as ex:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Make repaired copy",
                                f"The repaired copy wasn't made: {ex}\n\nNothing was written, and your "
                                "original is unchanged.")
            return
        QApplication.restoreOverrideCursor()
        self._copier_one("Writing the repaired copy", p.source_file, res.path,
                         f"{len(res.restored)} damaged file{'s' if len(res.restored) != 1 else ''} put back"
                         + (f"; {len(res.missing)} still missing." if res.missing else "."))
        self._start_scan([repair.REPAIRED_DIR], "Adding the repaired copy to the catalogue…")
        self.result_label.setText(
            f"Made {os.path.basename(res.path)}: {len(res.restored)} file"
            f"{'s' if len(res.restored) != 1 else ''} put back"
            + (f", {len(res.missing)} still missing" if res.missing else "")
            + f" · in {repair.REPAIRED_DIR}")

    def show_stats(self):
        """Tools › Collection stats…"""
        if self.loading:
            return
        items = [it for it in self.all_items if not it.spare_of and it.status != "empty"]

        def find(name):
            self.set_filter("all")
            self.search.edit.setText(name)
            self.run_search()
            self.raise_()
        StatsDialog(self, items, find).exec()

    def add_missing_disks(self, item):
        """Add missing ADF(s)…: fill a set's gaps and replace its damaged disks, from the collection
        or from files the user offers, each checked first."""
        if self.worker is not None:
            self.result_label.setText("Wait for the scan to finish, then try again.")
            return
        if item is None or item.dset is None or item.dset.complete:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ask = AddDisksDialog(self, self.cat, item, self.all_items)
        finally:
            QApplication.restoreOverrideCursor()
        try:
            if ask.exec() != QDialog.DialogCode.Accepted or not ask.picks():
                return
            try:
                res = replace.add(self.cat, item.dset, ask.picks(), checker=ask.checker,
                                  move_damaged=ask.move_box.isChecked(),
                                  copy_beside=ask.beside_box.isChecked())
            except Exception as ex:
                QMessageBox.warning(self, "Add missing ADF(s)",
                                    f"The disks weren't added: {ex}\n\nYour files are as they were.")
                return
        finally:
            ask.close_checker()
        home = os.path.expanduser("~")
        said = []
        for n, path in res.chosen:
            said.append(f"disk {n}: using {os.path.basename(path)}")
        for path in res.written:
            said.append(f"added {os.path.basename(path)}")
        for frm, to in res.moved:
            said.append(f"moved {os.path.basename(frm)} to {os.path.dirname(to).replace(home, '~')}")
        for n, why in res.skipped:
            said.append(f"disk {n} not added: {why}")
        self.result_label.setText("; ".join(said) if said else "Nothing was added.")
        files = res.written + [frm for frm, _ in res.moved]
        if files:
            self._start_scan([], "Adding the disks to the catalogue…", files=files)
        else:
            self.reload()

    def make_tidied_copy(self, media_id):
        """For a disk whose files all read but whose index (directory) has errors: say what will be
        done, ask, then write the same files to a fresh disk with a correct index."""
        if self.worker is not None:
            self.result_label.setText("Wait for the scan to finish, then try again.")
            return
        p = repair.tidy_plan(self.cat, media_id)
        if p is None:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Make a tidied copy")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"Make a tidied copy of #{p.number:04d}?")
        box.setInformativeText(
            f"TurboCAT copies all {p.total_files} files, unchanged, to a new disk with a fresh, correct "
            f"index, and checks every file reads back the same.\n\nIt's saved as "
            f"{repair.repaired_name(p.copy_stem or p.source_file, True)} in {repair.REPAIRED_DIR}, marked as made by "
            "TurboCAT. Your original isn't changed.")
        go = box.addButton("Make it", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(go)
        box.exec()
        if box.clickedButton() is not go:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            res = repair.build(self.cat, p)
        except Exception as ex:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Make a tidied copy",
                                f"The tidied copy wasn't made: {ex}\n\nNothing was written, and your "
                                "original is unchanged.")
            return
        QApplication.restoreOverrideCursor()
        self._copier_one("Writing the tidied copy", p.source_file, res.path,
                         "The same files, on a fresh disk with a correct index.")
        self._start_scan([repair.REPAIRED_DIR], "Adding the tidied copy to the catalogue…")
        self.result_label.setText(f"Made {os.path.basename(res.path)}: the same files, with a correct "
                                  f"index · in {repair.REPAIRED_DIR}")

    def _copier_one(self, title, original, path, summary):
        """The copier screen for one disk just written (a repaired or tidied copy)."""
        try:
            with open(path, "rb") as f:
                adf = f.read()
        except OSError:
            return
        cop = self.copier = CopierDialog(self, self.cat, title, total=1)
        cop.add_disk(os.path.splitext(original)[0], os.path.basename(path), adf)
        cop.finish(summary + f" It's in {repair.REPAIRED_DIR}; your original isn't changed.")
        cop.show()

    def _save_missing(self, results):
        """Save the files the repaired copies still lack, as a spreadsheet to work from."""
        import csv
        path, _ = QFileDialog.getSaveFileName(self, "Save the list of missing files",
                                              os.path.expanduser("~/TurboCAT missing files.csv"),
                                              "Spreadsheet (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["Disk", "Missing file", "Size (bytes)", "Repaired copy"])
            for r in results:
                for x in r.missing:
                    w.writerow([r.original, x.path, x.size, os.path.basename(r.path)])
        self.result_label.setText(f"Saved the missing files to {path}")

    def look_on_aminet(self):
        """Tools › Look on Aminet for missing files…: says what it will do, asks, then looks."""
        if getattr(self, "aminet_worker", None) is not None:
            return
        todo = AminetWorker.wanted(self.cat)
        if not todo:
            QMessageBox.information(self, "Look on Aminet", "There's nothing new to look for: every damaged "
                                    "file is on your other disks, or has been looked for already, or is "
                                    "one TurboCAT doesn't look for (Commodore's own files, and names too "
                                    "plain to search for, like \u201c1\u201d).")
            return
        mins = max(1, round(len(todo) * 15 / 60))
        verb = "isn't" if len(todo) == 1 else "aren't"
        ask = QMessageBox(QMessageBox.Icon.Question, "Look on Aminet",
                          f"{_n(len(todo), 'damaged file')} {verb} on any of your other disks. TurboCAT can "
                          "look for them on Aminet, which only holds freely distributable software.\n\n"
                          "Only a file with exactly the same name and size is downloaded, and only that "
                          "file is kept. Commodore's own files (Workbench libraries, fonts and commands) "
                          "are never downloaded: they come from your own Workbench disks.\n\n"
                          f"This takes about {mins} minute{'s' if mins != 1 else ''}, as TurboCAT asks "
                          "Aminet one thing at a time. Nothing is changed until you use Fix all.",
                          parent=self)
        go = ask.addButton("Look", QMessageBox.ButtonRole.AcceptRole)
        ask.addButton(QMessageBox.StandardButton.Cancel)
        ask.exec()
        if ask.clickedButton() is not go:
            return
        before = {k for k, p in repair.plan_all(self.cat).items() if p.complete()}
        prog = QProgressDialog("Getting ready…", "Stop", 0, len(todo), self)
        prog.setWindowTitle("Looking on Aminet")
        prog.setMinimumDuration(0)
        prog.setMinimumWidth(520)
        w = self.aminet_worker = AminetWorker(self.db_path)

        def step(done, total, name):
            prog.setValue(done)
            prog.setLabelText(f"Looking for {done + 1} of {total}\n{name}")

        def finished(looked, found, stopped):
            prog.close()
            self.aminet_worker = None
            if getattr(self, "closing", False):
                return
            plans = repair.plan_all(self.cat)
            now = {k for k, p in plans.items() if p.complete()} - before
            helped = [p for p in plans.values() if any(x.use is not None and x.use.online for x in p.lost)]
            lines = [f"Looked for {_n(looked, 'file')}; found {found} on Aminet with exactly the same "
                     "name and size."]
            if helped:
                lines.append(f"\nThat helps {_n(len(helped), 'damaged disk')}"
                             + (f", and {len(now)} of them can now be rebuilt completely" if now else "")
                             + ". Use Fix all to make the repaired copies.")
            elif found == 0 and looked:
                lines.append("\nAminet often has a different version of a file (another size), "
                             "which TurboCAT doesn't use: a program can fail with a library it "
                             "wasn't made for.")
            if stopped:
                lines.append("\nStopped: the rest will be looked for next time.")
            self.reload()
            QMessageBox.information(self, "Look on Aminet", "\n".join(lines))

        w.step.connect(step)
        w.done.connect(finished)
        prog.canceled.connect(lambda: setattr(w, "stop_wanted", True))
        w.start()

    def fix_all(self):
        """Fix all…: rebuild every damaged disk that files on other disks can fix, and read again
        those a newly installed helper program can read. Shows what it will do and asks first."""
        if self.worker is not None or getattr(self, "repairer", None) is not None:
            return
        ids = set(self._expand([it.id for it in self.model.items if can_fix(it)]))
        disks = [it for it in self.all_items if it.id in ids and can_fix(it)]
        recheck = [it for it in disks if any(here for _, _, here in it.fixable)]
        plans = list(repair.plan_all(self.cat, [it.id for it in disks
                                                if it.rebuild and it.rebuild[0]]).values())
        plans = [p for p in plans if p.usable()]
        if not plans and not recheck:
            return
        per = 0.6                                   # seconds per disk, measured on a MacBook

        def about(n):
            secs = n * per
            return ("a few seconds" if secs < 10 else f"about {int(secs) + 1} seconds" if secs < 60
                    else self._about(secs))
        dlg = FixAllDialog(self, plans, recheck, about)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        chosen, files = dlg.chosen(), [it.path for it in recheck]
        if not chosen:
            if files:
                self._start_scan(None, "Reading them again…", files=files)
            return
        self.cat.add_scan_roots([repair.REPAIRED_DIR])     # so a Rescan finds them, whatever happens
        w = self.repairer = RepairWorker(self.db_path, chosen, dlg.mark())
        cop = self.copier = CopierDialog(self, self.cat, "Fixing damaged disks", total=len(chosen))
        cop.stop_requested.connect(lambda: setattr(w, "stop_wanted", True))

        def built(path, original):
            try:
                with open(path, "rb") as f:
                    cop.add_disk(os.path.splitext(original)[0], os.path.basename(path), f.read())
            except OSError:
                pass

        def step(done, total, name):
            pass                                       # the copier screen shows each copy as it's made

        def finished(made, failed):
            self.repairer = None
            if getattr(self, "closing", False):
                return                  # closing: what's made is on disk; the next scan adds it
            if made or files:
                self._start_scan(None, "Adding the repaired copies to the catalogue…",
                                 files=[r.path for r in made] + files)
            stopped = len(made) + len(failed) < len(chosen)
            short = [r for r in made if r.missing]
            self.result_label.setText(
                f"Made {_n(len(made), 'repaired copy')}".replace("copys", "copies")
                + (f" · {len(short)} still missing files (marked [b])" if short else "")
                + (f" · {len(failed)} couldn't be made" if failed else "")
                + (" · stopped: the rest were left" if stopped else "")
                + f" · in {repair.REPAIRED_DIR}")
            lines = [f"Made {_n(len(made), 'repaired copy')}.".replace("copys", "copies")]
            if short:
                lines.append(f"\n{len(short)} of them are still missing files, because those files "
                             "aren't anywhere in your collection. They're marked [b]:")
                for r in short[:8]:
                    names = ", ".join(x.name for x in r.missing[:4]) + (" …" if len(r.missing) > 4 else "")
                    disk = os.path.splitext(r.original)[0]
                    disk = disk if len(disk) <= 50 else disk[:49] + "…"
                    lines.append(f"   {disk}: {names}")
                if len(short) > 8:
                    lines.append(f"   … and {len(short) - 8} more (Save list… has them all)")
                lines.append("\n" + repair.FINISH_IT)
            if stopped:
                lines.append("Stopped: the rest were left as they were.")
            if failed:
                lines.append(f"\n{len(failed)} couldn't be made, and nothing was written for them:")
                lines += [f"   #{p.number:04d} {p.source_file}: {why}" for p, why in failed[:15]]
            lines.append(f"\nThey're in {repair.REPAIRED_DIR}, and are being added to the catalogue now. "
                         "Your original disk images haven't been changed.")
            def report(_result=None):
                box = QMessageBox(QMessageBox.Icon.Warning if failed else QMessageBox.Icon.Information,
                                  "Fixing damaged disks", "\n".join(lines), parent=self)
                save = box.addButton("Save list of missing files…", QMessageBox.ButtonRole.ActionRole) \
                    if short else None
                box.addButton(QMessageBox.StandardButton.Ok)
                box.exec()
                if save is not None and box.clickedButton() is save:
                    self._save_missing(short)
            # the full report once the copier screen is closed
            cop.finished.connect(report)
            cop.finish(lines[0] + (" Close this for the details." if len(lines) > 1 else ""))

        w.step.connect(step)
        w.built.connect(built)
        w.done.connect(finished)
        cop.show()
        w.start()

    def recheck_items(self, ids=None):
        """Disk > Recheck: read the chosen items again, and look in their folders for disks
        replaced, added or deleted, without rescanning every folder."""
        ids = ids if ids is not None else self._expand(self.selected_ids())
        files = []
        for i in ids:
            m = self.cat.media_by_id(i)
            while m is not None and m["parent_id"]:
                m = self.cat.media_by_id(m["parent_id"])
            if m is not None and m["source"] not in files:
                files.append(m["source"])
        if not files:
            return
        folders = sorted({os.path.dirname(f) for f in files})
        what = (os.path.basename(files[0]) if len(files) == 1 else f"{len(files)} files")
        self.recheck_focus = files
        self._start_scan(None, f"Rechecking {what}…", files=files)
        self.scan_bar.setToolTip("Rechecking, and looking for new, changed and deleted files in:\n"
                                 + "\n".join(folders))

    def _start_scan(self, folders, text, files=None):
        if self.worker is not None:
            return
        self.hide_bar.stop()
        self.scan_text.setText(text)
        self.scan_file.setText("")
        self.bar_mode = "scan"
        self.scan_busy.setRange(0, 0)          # busy until the first progress report
        self.read_started = None
        self.read_file = None            # the file being read: (bytes before it, its size, started)
        self.sub_row.hide()
        self.scan_busy.show()
        self.stop_btn.show()
        self.stop_btn.setEnabled(True)
        self.scan_bar.show()
        self.scan_btn.setEnabled(False)
        self.act_scan.setEnabled(False)
        self.act_rescan.setEnabled(False)
        self.details.recheck_btn.setEnabled(False)
        self.found_count = 0
        self.stop_pictures()
        self.worker = ScanWorker(self.db_path, folders, files)
        self.rechecking = files is not None
        self.worker.line.connect(self._scan_line)
        self.worker.step.connect(self._scan_step)
        self.worker.big_found.connect(self._ask_big)
        self.worker.done.connect(self._scan_done)
        self.worker.failed.connect(self._scan_failed)
        self.worker.finished.connect(self._scan_finished)
        self.worker.start()
        self.live.setInterval(4000)
        self.live.start()

    def _stop_clicked(self):
        if self.bar_mode == "pictures":
            if self.pic_worker is not None:
                self.pic_worker.stop_wanted = True
                self.stop_btn.setEnabled(False)
                self.scan_text.setText("Stopping after the current disk…")
                self.scan_file.setText("")
        else:
            self.stop_scan()

    def stop_scan(self):
        if self.worker is not None:
            self.worker.stop_wanted = True
            self.stop_btn.setEnabled(False)
            self.scan_text.setText("Stopping after the current file…")
            self.scan_file.setText("")

    def _scan_line(self, text):
        if text.startswith("#"):
            self.found_count += 1

    @staticmethod
    def _about(seconds):
        """'less than a minute', 'about 5 min', 'about 1 h 20 min'."""
        if seconds < 60:
            return "less than a minute"
        minutes = int(seconds // 60) + 1
        if minutes < 90:
            return f"about {minutes} min"
        return f"about {minutes // 60} h {minutes % 60} min"

    @classmethod
    def _time_left(cls, seconds):
        return cls._about(seconds) + " left"

    def _ask_big(self, big, rate):
        """Before a scan reads them: list the big archives found, say how long each will take,
        and let the user untick any to leave for now."""
        worker = self.worker
        if worker is None:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Big archives found")
        v = QVBoxLayout(dlg)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(12)
        n = len(big)
        head = QLabel(f"{'These archives are' if n > 1 else 'This archive is'} big")
        head.setFont(ui_font(16, QFont.Weight.DemiBold))
        v.addWidget(head)
        intro = QLabel(
            f"TurboCAT opens every disk and archive inside {'an archive' if n > 1 else 'it'}, so "
            f"reading {'one this big' if n > 1 else 'it'} takes minutes, and the rest of the scan "
            f"waits until it is done. Untick any you'd rather leave for now: they are left out of "
            f"the catalogue this time, and the next scan asks again. You can stop a scan at any "
            f"time; an archive stopped part way through is left out too.")
        intro.setWordWrap(True)
        intro.setFixedWidth(560)                 # so its height is worked out for this width
        v.addWidget(intro)
        boxes = QWidget()
        bl = QVBoxLayout(boxes)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(6)
        checks = []
        for path, kind, size in big:
            cb = QCheckBox(f"{os.path.basename(path)}  ·  {size / (1 << 20):,.0f} MB  ·  "
                           f"{self._about(size / rate)}")
            cb.setChecked(True)
            cb.setToolTip(path)
            bl.addWidget(cb)
            # where it is, so one in a folder you meant to leave out is easy to spot
            where = QLabel()
            where.setObjectName("muted")
            where.setIndent(cb.style().pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth) + 8)
            where.setText(where.fontMetrics().elidedText(
                "in " + _home_short(os.path.dirname(path)), Qt.TextElideMode.ElideMiddle, 520))
            where.setToolTip(path)
            bl.addWidget(where)
            bl.addSpacing(4)
            checks.append((cb, path, size))
        if n > 8:
            area = SteadyScrollArea()
            area.setWidget(boxes)
            area.setWidgetResizable(True)
            area.setMinimumHeight(220)
            v.addWidget(area)
        else:
            v.addWidget(boxes)
        total = QLabel()
        total.setObjectName("muted")
        v.addWidget(total)

        def count():
            ticked = [sz for cb, _p, sz in checks if cb.isChecked()]
            total.setText(f"Ticked: {len(ticked)} of {n}, {self._about(sum(ticked) / rate)} to read"
                          if ticked else "None ticked: all of them are left for now")
        for cb, _p, _s in checks:
            cb.toggled.connect(lambda _=False: count())
        count()
        row = QHBoxLayout()
        row.addStretch(1)
        skip = QPushButton("Leave them all for now" if n > 1 else "Leave it for now")
        go = QPushButton("Scan the ticked ones" if n > 1 else "Scan it")
        go.setObjectName("primary")
        go.setDefault(True)
        skip.clicked.connect(dlg.reject)        # closing the window leaves them too
        go.clicked.connect(dlg.accept)
        row.addWidget(skip)
        row.addWidget(go)
        v.addLayout(row)
        ok = dlg.exec() == QDialog.DialogCode.Accepted
        worker.answer_big([p for cb, p, _s in checks if ok and cb.isChecked()])

    def _scan_step(self, phase, done, total, done_bytes, total_bytes, path):
        if self.worker is None or self.worker.stop_wanted:
            return
        if phase.startswith("inside"):
            self._inside_step(phase, done, total, done_bytes, total_bytes, path)
            return
        if phase == "reading":
            self.read_file = (done, total, done_bytes, total_bytes, time.monotonic())
            self.sub_row.hide()
        self.scan_busy.setRange(0, 1000)
        if phase == "checking":
            self.scan_busy.setValue(int(1000 * done / total) if total else 0)
            self.scan_text.setText(f"Looking for new and changed files… {done:,} of {total:,}")
        else:
            if self.read_started is None:
                self.read_started = (time.monotonic(), done_bytes)
            if not total:
                self.scan_busy.setValue(1000)
                self.scan_text.setText("Nothing new or changed")
            else:
                frac = done_bytes / total_bytes if total_bytes else done / total
                self.scan_busy.setValue(int(1000 * frac))
                text = f"Reading {min(done + 1, total):,} of {total:,} new or changed · {frac:.0%}"
                t0, b0 = self.read_started
                elapsed = time.monotonic() - t0
                if elapsed >= 3 and done_bytes > b0 and done < total:
                    rate = (done_bytes - b0) / elapsed
                    text += " · " + self._time_left((total_bytes - done_bytes) / rate)
                self.scan_text.setText(text)
        # "outer.zip › inner.zip › disk.adf": the file, then where it has got to inside it
        name = " › ".join(os.path.basename(x.rstrip("/")) for x in path.split(" › ")) if path else ""
        fm = QFontMetrics(self.scan_file.font())
        self.scan_file.setText(fm.elidedText(name, Qt.TextElideMode.ElideMiddle,
                                             max(40, self.scan_file.width())))
        self.scan_file.setToolTip(path)

    def _inside_step(self, phase, done, total, file_done, file_size, path):
        """Progress inside one file: the main bar moves on through it, and for a big one (or
        one that is taking a while) a second bar shows how far into it the scan has got."""
        if self.read_file is None:
            return
        i, n, before, all_bytes, started = self.read_file
        self._scan_step_main(i, n, before + file_done, all_bytes)
        outer, _, inner = path.partition(" › ")
        name = os.path.basename(outer)
        elapsed = time.monotonic() - started
        if file_size < BIG_ARCHIVE // 4 and elapsed < 3:
            return
        frac = file_done / file_size if file_size else 0
        self.sub_meter.setValue(int(1000 * frac))
        if phase == "inside-load":
            self.sub_meter.setValue(int(1000 * done / total) if total else 0)   # how much has loaded
            self.sub_text.setText(f"Loading {name}: {done:,} of {total:,} MB")
        else:
            what = "files listed" if phase == "inside-read" else "opened"
            self.sub_text.setText(f"Inside {name}: {done:,} of {total:,} {what}")
        left = ""
        if elapsed >= 5 and frac > 0.02:
            left = self._time_left(elapsed * (1 - frac) / frac) + " for this file"
        self.sub_left.setText(left)
        self.sub_row.show()
        inner_name = " › ".join(os.path.basename(x.rstrip("/")) for x in inner.split(" › ")) if inner else name
        fm = QFontMetrics(self.scan_file.font())
        self.scan_file.setText(fm.elidedText(inner_name, Qt.TextElideMode.ElideMiddle,
                                             max(40, self.scan_file.width())))
        self.scan_file.setToolTip(path)

    def _scan_step_main(self, done, total, done_bytes, total_bytes):
        """The main bar and its words, part way through a file."""
        frac = done_bytes / total_bytes if total_bytes else 0
        self.scan_busy.setRange(0, 1000)
        self.scan_busy.setValue(int(1000 * frac))
        text = f"Reading {min(done + 1, total):,} of {total:,} new or changed · {frac:.0%}"
        if self.read_started is not None:
            t0, b0 = self.read_started
            elapsed = time.monotonic() - t0
            if elapsed >= 3 and done_bytes > b0:
                rate = (done_bytes - b0) / elapsed
                text += " · " + self._time_left((total_bytes - done_bytes) / rate)
        self.scan_text.setText(text)

    def _scan_done(self, s):
        self.cat.flush_meta()            # settings changed while the scan held the catalogue
        if s.get("stopped"):
            msg = f"Scan stopped. {self.found_count:,} new or changed item(s) were added first."
        else:
            if getattr(self, "rechecking", False):
                bits = [f"{s.get('scanned', 0):,} read again or new",
                        f"{s.get('skipped', 0):,} other file{'' if s.get('skipped', 0) == 1 else 's'} "
                        f"in the folder unchanged"]
            else:
                bits = [f"{s.get('scanned', 0):,} new or changed", f"{s.get('skipped', 0):,} unchanged"]
            if s.get("removed"):
                bits.append(f"{len(s['removed']):,} removed (files deleted)")
            if s.get("missing"):
                bits.append(f"{len(s['missing'])} folder(s) not found")
            if s.get("failed"):
                n = len(s["failed"])
                bits.append(f"{n} file{'s' if n > 1 else ''} couldn't be catalogued (hover for which)")
                self.scan_bar.setToolTip("Couldn't catalogue:\n" + "\n".join(
                    f"{os.path.basename(p)}: {why}" for p, why in s["failed"][:20]))
            if s.get("not_amiga"):
                n = len(s["not_amiga"])
                bits.append(f"{n:,} file{'s' if n != 1 else ''} left out as not Amiga (Word documents "
                            "and the like)")
            if s.get("left_out"):
                n = len(s["left_out"])
                bits.append(f"{n} folder{'s' if n > 1 else ''} left out (File > Scan folders)")
            msg = ("Recheck finished: " if getattr(self, "rechecking", False) else "Scan finished: ") \
                + ", ".join(bits) + "."
            if s.get("held_back"):
                n = len(s["held_back"])
                msg += (f" {n} big archive{'s were' if n > 1 else ' was'} left for now; "
                        f"the next scan offers {'them' if n > 1 else 'it'} again.")
        self._show_result(msg)

    def _scan_failed(self, err):
        self._show_result(f"Scan failed: {err}")

    def _show_result(self, msg):
        if self.closing:
            return          # stopped by closing: no need to re-read the list for a window that is going
        self.sub_row.hide()
        self.scan_text.setText(msg)
        self.scan_file.setText("")
        self.scan_busy.hide()
        self.stop_btn.hide()
        self.reload()
        if getattr(self, "rechecking", False) and getattr(self, "recheck_focus", None):
            self._select_paths(self.recheck_focus)    # back on what was rechecked (it has new ids)
            self.recheck_focus = None

    def _select_paths(self, paths):
        """Select the row (a disk, or the set it belongs to) for the first of these files."""
        paths = set(paths)
        by_id = {it.id: it for it in self.all_items}
        for row, it in enumerate(self.model.items):
            mine = [it.path] + [by_id[i].path for i in (it.members or []) if i in by_id]
            if paths & set(mine):
                self._select_row(row)
                return
        self.hide_bar.start()

    def _live_reload(self):
        """While a scan runs, show the new items. Reading a big catalogue takes seconds, so it is
        read in the background and shown when ready: the window keeps responding (issue: "TurboCAT
        4 is not responding" during a 74,000-file scan, when reading it took longer than the 4
        seconds between reloads). The next reload waits twice as long as this one took."""
        if not self.found_count or self.closing:
            return
        if self.live_loader is not None and self.live_loader.isRunning():
            return
        loader = ItemsLoader(self.db_path)
        loader.loaded.connect(lambda items, l=loader: self._live_loaded(l, items))
        self.live_loader = loader
        self.live_started = time.monotonic()
        loader.start()

    def _live_loaded(self, loader, items):
        if loader is not self.live_loader or self.worker is None or self.closing:
            return                    # the scan has finished: the reload after it is newer
        self.reload(items)
        took = time.monotonic() - self.live_started
        self.live.setInterval(max(4000, int(2000 * took)))

    def _scan_finished(self):
        self.live.stop()
        self.worker = None
        self.scan_btn.setEnabled(True)
        self.act_scan.setEnabled(True)
        self.act_rescan.setEnabled(True)
        self.details.recheck_btn.setEnabled(True)
        if not self.closing:
            self._update_turboview()          # TurboView gets the new disks now, not after the pictures
            self.find_pictures()
            if getattr(self, "setup_after_scan", False) and _has_disks(self.cat):
                self.setup_after_scan = False
                QTimer.singleShot(1500, self._setup_on_start)

    # -------------------------------------------------------------- pictures
    def find_pictures(self, online=None, asked=False):
        """Look for pictures on new items (and online, once the user has agreed to that).
        asked: the user asked for this, so the progress bar shows from the start."""
        if self.pic_worker is not None or self.worker is not None or self.closing:
            return
        if online is None:
            online = bool(self.cat.get_meta("online_pictures", False))
        self.pic_asked = asked
        self.pic_shown = False
        if asked:
            self._pic_bar("Getting ready…", 0, 0, "")
        self.pic_seen_at = time.time()          # _refresh_pictures: what is found from now on
        self.pic_worker = PictureWorker(self.db_path, online)
        self.pic_worker.progress.connect(self._pic_progress)
        self.pic_worker.done.connect(self._pic_done)
        self.pic_worker.failed.connect(self._pic_failed)
        self.pic_worker.finished.connect(self._pic_finished)
        self.pic_worker.finished.connect(self._pic_finished_then)
        self.act_online.setEnabled(False)
        self.pic_worker.start()
        self.pic_refresh.start()
        if self.cat.get_meta(gameinfo.CONSENT, False):
            self.find_details()               # side by side with the pictures

    def identify_online(self):
        """Tools > Identify disks online: download the TOSEC list once (asking first)."""
        if not self.cat.get_meta(identify.TOSEC_CONSENT, False):
            box = QMessageBox(self)
            box.setWindowTitle("Identify disks online")
            box.setIcon(QMessageBox.Icon.Question)
            box.setText("Identify disks by their checksums?")
            box.setInformativeText(
                f"TurboCAT downloads TOSEC's catalogue of disks from tosecdev.org (about "
                f"{identify.PACK_SIZE_MB} MB, once, then about twice a year when TOSEC publishes a new "
                "one), keeps only its 68 lists of Amiga floppy disks (about 35 MB, close to 100,000 "
                "disks: games, applications, magazine coverdisks, demos, diskmags…) and looks up each "
                "disk's checksum in them. A disk called Disk1.adf can then show its proper name, such "
                "as Superfrog (1993)(Team 17)(Disk 1 of 4), and coverdisks their magazine, issue and "
                "date.\n\nOnly the lists are downloaded: nothing about your disks is sent anywhere. "
                "Your files are not renamed.")
            box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
            box.button(QMessageBox.StandardButton.Yes).setText("Download the lists")
            if box.exec() != QMessageBox.StandardButton.Yes:
                return
            self.cat.set_meta(identify.TOSEC_CONSENT, True)
        elif identify.have_tosec() and not identify.tosec_is_old():
            self.reload()
            n = sum(1 for it in self.all_items if it.tosec_name)
            self.result_label.setText(f"{n:,} disks identified by their checksums (the list is up to date)")
            return
        if self.pic_worker is not None:          # after the search that is running now
            self.identify_pending = True
            return
        self.find_pictures(asked=True)

    def rename_to_tosec(self):
        """Tools > Rename files to their proper names: show every rename, do them on request."""
        spares = []
        plan = identify.rename_plan([it for it in self.all_items if not it.members], spares)
        spare_note = (f" {_n(len(spares), 'file')} {'is a spare copy' if len(spares) == 1 else 'are spare copies'}"
                      " of disks whose properly named file is already in the same folder, so "
                      f"{'it stays' if len(spares) == 1 else 'they stay'} as "
                      f"{'it is' if len(spares) == 1 else 'they are'} (Duplicates lists them)."
                      if spares else "")
        if not plan:
            QMessageBox.information(self, "Rename files", "There is nothing to rename: every identified "
                                    "disk's file already has its proper name." + spare_note if any(
                                        it.tosec_name for it in self.all_items) else
                                    "No disks have been identified yet. Tools › Identify disks online… "
                                    "finds their proper names first.")
            return
        dlg = RenameDialog(self, plan)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        done, failed = dlg.apply(self.cat)
        self.reload()
        msg = f"Renamed {_n(done, 'file')}" + (f"; {failed} couldn't be renamed" if failed else "") + \
              (f" · {len(spares)} spare cop{'y' if len(spares) == 1 else 'ies'} left as they are" if spares else "") + \
              f" · the old and new names are listed in {RenameDialog.LOG}"
        self.result_label.setText(msg)

    def find_online(self):
        if not self.cat.get_meta("online_pictures", False):
            box = QMessageBox(self)
            box.setWindowTitle("Find pictures online")
            box.setIcon(QMessageBox.Icon.Question)
            box.setText("Look up pictures online for disks that have none of their own?")
            box.setInformativeText(
                "TurboCAT matches each disk's title against the libretro-thumbnails collection "
                "(the pictures RetroArch uses), on GitHub, and downloads a title screen when the "
                "name matches exactly. For magazine coverdisks it fetches the cover of the issue "
                "from the magazine scans on the Internet Archive (only the magazine's name is "
                "searched for).\n\nThese pictures belong to their publishers. They "
                "are kept on this computer for your own use. After this, new disks are looked up "
                "automatically after each scan.")
            box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
            box.button(QMessageBox.StandardButton.Yes).setText("Look online")
            if box.exec() != QMessageBox.StandardButton.Yes:
                return
            self.cat.set_meta("online_pictures", True)
            self.games_model.online = True
        if self.pic_worker is not None:      # finish the disk search first, then go online
            self.pic_worker.online = True
            self.pic_asked = True
            if not self.pic_shown:
                self._pic_bar("Finishing the search on your disks, then going online…", 0, 0, "")
            return
        self.find_pictures(online=True, asked=True)

    def online_again(self):
        """The details panel's Look online again…: this item only (all its disks, for a set), not
        the whole catalogue."""
        item = self.details.item
        if item is None:
            return
        if not self.cat.get_meta("online_pictures", False):
            self.find_online()                   # asks first; then looks up every disk
            return
        if self.again_worker is not None:
            return
        ids = list(item.members) or [item.id]
        self.details.pic_caption.setText("Looking online for a picture of this one…")
        w = self.again_worker = OnlineAgainWorker(self.db_path, ids)
        w.done.connect(lambda res, item=item: self._online_again_done(item, res))
        w.failed.connect(lambda msg, item=item: self._online_again_done(item, {"error": msg}))
        w.finished.connect(self._online_again_finished)
        w.start()

    def _online_again_finished(self):
        self.again_worker = None
        if self.closing:
            self._close_when_idle()

    def _online_again_done(self, item, res):
        if self.closing:
            return
        ids = set(item.members or (item.id,))
        found = None
        for it in self.all_items:
            if it.id not in ids or it.members:
                continue
            th = self.cat.db.execute("SELECT * FROM thumbs WHERE key=?", (it.key,)).fetchone()
            if th is not None and th["pic"] and th["origin"] == "online":
                it.pic, it.pic_from, it.pic_origin = (pictures.picture_path(th["pic"]) or "",
                                                      th["pic_from"] or "", "online")
                found = found or it
        if found is not None and not item.pic:
            item.pic, item.pic_from, item.pic_origin = found.pic, found.pic_from, found.pic_origin
            n = self.model.rowCount()
            if n:
                self.model.dataChanged.emit(self.model.index(0, 0), self.model.index(n - 1, len(COLUMNS) - 1))
        if self.details.item is item:
            self.details.show_item(item)
            if found is None:
                why = (" (couldn't reach it: " + _esc(res["error"]) + ")") if res.get("error") else ""
                self.details.pic_caption.setText(
                    "Looked online again: the picture collection has nothing under this game's "
                    f"names{why}. <a href='#online'>Look online again…</a>")

    def find_info(self):
        """Tools > Find out about games online: ask once, then look up in the background (and after
        every scan from then on)."""
        if not self.cat.get_meta(gameinfo.CONSENT, False):
            box = QMessageBox(self)
            box.setWindowTitle("Find out about games online")
            box.setIcon(QMessageBox.Icon.Question)
            box.setText("Look up your games and utilities on Wikidata and Wikipedia?")
            box.setInformativeText(
                "TurboCAT downloads Wikidata's list of about 2,000 Amiga games and programs (once, "
                "then every two months) and matches your disks to it by name. For each title found "
                "it fetches the first lines of its Wikipedia article, slowly, one at a time.\n\n"
                "The details then show its genre, who made it, when it came out, how many can play, "
                "what it is about, and links to Hall of Light, Lemon Amiga and MobyGames.\n\n"
                "Wikidata gets nothing about your disks. Wikipedia is asked for the article of each "
                "title found, by its title. It runs quietly in the background, and waits while you're using TurboCAT; the "
                "status bar shows how far it has got.")
            box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
            box.button(QMessageBox.StandardButton.Yes).setText("Look them up")
            if box.exec() != QMessageBox.StandardButton.Yes:
                return
            self.cat.set_meta(gameinfo.CONSENT, True)
            if self.details.item is not None:
                self.details._show_about(self.details.item)     # the offer goes
        self.result_label.setText("Finding out about your games in the background: the status bar "
                                  "shows how far it has got")
        self.find_details()

    def find_details(self):
        """Find out about the games and utilities, in a process of its own (alongside the picture
        search, if that is running)."""
        if self.info_worker is not None or self.closing:
            return
        self.info_worker = InfoWorker(self.db_path)
        self.info_worker.progress.connect(self._info_progress)
        self.info_worker.done.connect(self._info_done)
        self.info_worker.failed.connect(self._info_failed)
        self.info_worker.finished.connect(self._info_finished)
        self.info_worker.start()

    def _info_progress(self, phase, i, n, what):
        if phase == "list":
            text = "Game details: getting Wikidata's list of Amiga games…"
        elif phase == "match":
            text = f"Game details: matching your disks… {i:,} of {n:,}" if n else ""
        else:
            text = f"Game details from Wikipedia: {i + 1:,} of {n:,}" + (f" ({what})" if what else "")
            if self.details.item is not None:
                self.details._show_about(self.details.item)     # its description may just have come
        if text:
            self.foot_info.setText(text)
            self.foot_info.setToolTip("TurboCAT is finding out about your games and utilities on "
                                      "Wikidata and Wikipedia, slowly and in the background. It waits "
                                      "while you're using TurboCAT.")
            self.foot_info.show()

    def _info_done(self, res):
        if res.get("error"):
            self.foot_info.setText(f"Game details: Wikidata couldn't be reached ({res['error']}); "
                                   "trying again after the next scan")
        elif res.get("stopped"):
            self.foot_info.hide()
            return
        else:
            n = res.get("texts", 0)
            self.foot_info.setText(f"Game details: found out about {_n(n, 'more game')}" if n else
                                   "Game details: up to date")
        if self.details.item is not None:
            self.details._show_about(self.details.item)
        QTimer.singleShot(20000, self.foot_info.hide)

    def _info_failed(self, err):
        self.foot_info.setText(f"Game details: couldn't finish ({err})")
        QTimer.singleShot(20000, self.foot_info.hide)

    def _info_finished(self):
        self.info_worker = None
        if self.closing:
            self._close_when_idle()

    def stop_pictures(self):
        if self.pic_worker is not None:
            self.pic_worker.stop_wanted = True
            self.pic_worker.wait(30000)

    def _pic_note(self, text):
        self.foot_left.setText(text)

    def _pic_foot(self, text, i, n):
        """The picture search when nobody asked for it: a line and a slim meter in the status bar."""
        self.foot_left.setText(text)
        if n:
            self.foot_meter.setRange(0, n)
            self.foot_meter.setValue(i)
        else:
            self.foot_meter.setRange(0, 0)
        self.foot_meter.show()
        stopping = bool(self.pic_worker and self.pic_worker.stop_wanted)
        self.foot_stop.setVisible(not stopping)

    def _pic_foot_end(self):
        self.foot_meter.hide()
        self.foot_stop.hide()

    def _foot_stop_clicked(self):
        if self.pic_worker is not None:
            self.pic_worker.stop_wanted = True
            self.foot_stop.hide()
            self.foot_left.setText("Stopping the picture search after the current disk…")

    def _pic_bar(self, text, i, n, what):
        """Show the picture search in the progress bar under the search box (with Stop) when the
        user asked for it; otherwise only in the status bar."""
        if not (self.pic_asked or self.pic_shown):
            self._pic_foot(text, i, n)
            return
        self.bar_mode = "pictures"
        self.pic_shown = True
        self.hide_bar.stop()
        if n:
            self.scan_busy.setRange(0, n)
            self.scan_busy.setValue(i)
        else:
            self.scan_busy.setRange(0, 0)       # moving bar: working, length unknown
        self.scan_text.setText(text)
        self.scan_file.setText(what)
        self.scan_bar.setToolTip("")
        self.stop_btn.show()
        self.stop_btn.setEnabled(not (self.pic_worker and self.pic_worker.stop_wanted))
        self.scan_bar.show()

    def _pic_progress(self, phase, i, n, what=""):
        if phase == "disk-inside":
            # a big item (an archive of a thousand disks): how far through what's inside it
            outer, _, inner = what.partition("\t")
            if not (self.pic_asked or self.pic_shown):
                self._pic_foot(f"Looking for pictures and music on disks… inside {outer}: {i:,} of {n:,}",
                               i, n)
                return
            if not self.pic_shown:
                self._pic_bar("Looking for pictures and music on disks…", 0, 0, outer)
            self.sub_meter.setValue(int(1000 * i / n) if n else 0)
            self.sub_text.setText(f"Inside {outer}: {i:,} of {n:,}")
            self.sub_left.setText("")
            fm = QFontMetrics(self.scan_file.font())
            self.scan_file.setText(fm.elidedText(f"{outer} › {inner}", Qt.TextElideMode.ElideMiddle,
                                                 max(40, self.scan_file.width())))
            self.sub_row.show()
            return
        if phase != "identify":
            self.sub_row.hide()
        if phase == "identify":
            size = f"{i / 1024:.1f} of {n / 1024:.1f} MB" if n else ""
            if what == "tosec":
                self._pic_bar("Getting TOSEC's lists of Amiga disks from tosecdev.org…", i, n,
                              size or f"about {identify.PACK_SIZE_MB} MB, once")
            else:
                self._pic_bar("Getting the TOSEC list of Amiga disks from GitHub…", i, n,
                              size or "libretro-database, about 12 MB, once")
            return
        if phase == "reading":
            self._pic_bar("Bringing the list up to date…", 0, 0, "")
            return
        if phase == "online" and not n:
            self._pic_bar("Getting the list of pictures from GitHub…", 0, 0,
                          "libretro-thumbnails, Commodore Amiga")
            return
        if not n or i >= n:
            return
        text = {"disk": "Looking for pictures and music on disks…",
                "lengths": "Measuring tunes…",
                "online": "Looking for pictures online…",
                "covers": "Looking for magazine covers on the Internet Archive…",
                "drawing": "Drawing pictures for disks without one…"}[phase]
        # Work in the background stays in the status bar; what the user asked for gets the
        # progress bar under the search box.
        self._pic_bar(f"{text} {i + 1:,} of {n:,}", i, n, what)

    def _pic_done(self, res):
        self._pic_foot_end()
        if self.closing:
            return          # stopped by closing: re-reading the list (a minute on a big one) is no use
        bits = []
        if res["disk"]["looked"]:
            bits.append(f"{res['disk']['found']:,} of {res['disk']['looked']:,} new items had pictures "
                        "or icons on the disk")
        if res.get("identify_fetched"):
            bits.append(f"{res['identified']:,} disks identified by their checksums")
        if res.get("identify_error"):
            bits.append(f"TOSEC's lists couldn't be downloaded: {res['identify_error']}")
        if res.get("turboview_error"):
            bits.append(f"TurboView catalogue not written: {res['turboview_error']}")
        if "online" in res and res["online"]["looked"]:
            n, looked = res["online"]["found"], res["online"]["looked"]
            bits.append(f"{n:,} picture{'' if n == 1 else 's'} found online for "
                        f"{looked:,} disk{'' if looked == 1 else 's'} looked up")
        if res.get("covers", {}).get("looked"):
            n, looked = res["covers"]["found"], res["covers"]["looked"]
            bits.append(f"{n:,} magazine cover{'' if n == 1 else 's'} found for "
                        f"{looked:,} issue{'' if looked == 1 else 's'} with coverdisks")
        if res.get("drawn", {}).get("drawn"):
            n = res["drawn"]["drawn"]
            bits.append(f"{n:,} disk{'' if n == 1 else 's'} without a picture got one drawn from "
                        "their icons or contents")
        if res.get("online", {}).get("stopped") or res.get("covers", {}).get("stopped") \
                or res["disk"].get("stopped"):
            bits.insert(0, "Stopped")
        if self.pic_shown and "online" in res and not res["online"]["looked"] \
                and not res["online"].get("stopped"):
            bits.append("every disk without a picture has been looked up online already")
        self.reload(res.get("items"))
        if bits:
            self._pic_note(" · ".join(bits))
            QTimer.singleShot(15000, self._fill_counts)
        if self.pic_shown:
            self._pic_bar_end(_cap(" · ".join(bits)) if bits else "Finished: nothing new found")

    def _pic_bar_end(self, text):
        self.sub_row.hide()
        self.scan_busy.setRange(0, 1)
        self.scan_busy.setValue(1)
        self.scan_text.setText(text)
        self.scan_file.setText("")
        self.stop_btn.hide()
        self.hide_bar.start()

    def _pic_failed(self, err):
        self._pic_foot_end()
        self._pic_note(f"Finding pictures failed: {err}")
        if self.pic_shown:
            self._pic_bar_end(f"Finding pictures failed: {err}")

    def _pic_finished_then(self):
        if getattr(self, "identify_pending", False) and not self.closing:
            self.identify_pending = False
            QTimer.singleShot(0, lambda: self.find_pictures(asked=True))

    def _pic_finished(self):
        self._pic_foot_end()
        self.pic_worker = None
        self.pic_refresh.stop()
        self.act_online.setEnabled(True)
        if not self.closing:
            self._fill_counts()        # skipped by reload() while the search ran: catch up now

    def _refresh_pictures(self):
        """While the picture search runs: show the pictures and icons it has found so far, in
        place, instead of rebuilding the whole list. Only what was found since the last look is
        read (reading all of it, every 8 seconds, held the window up for 0.4 s on 78,000 items)."""
        since = getattr(self, "pic_seen_at", 0.0)
        try:
            rows = self.cat.db.execute("SELECT * FROM thumbs WHERE made_at >= ?", (since - 5,)).fetchall()
        except Exception:
            return
        self.pic_seen_at = time.time()
        if not rows:
            return
        if getattr(self, "_by_key_for", None) is not self.all_items:     # the list was read again
            self._by_key = {}
            for it in self.all_items:
                if not it.members:
                    self._by_key.setdefault(it.key, []).append(it)
            self._by_key_for = self.all_items
        changed = []
        for th in rows:
            for it in self._by_key.get(th["key"], ()):
                icon = pictures.picture_path(th["icon"]) or ""
                if it.pic_origin == "cover":                 # a magazine cover stays
                    pic, frm, origin = it.pic, it.pic_from, it.pic_origin
                else:
                    pic, frm, origin = (pictures.picture_path(th["pic"]) or "", th["pic_from"] or "",
                                        th["origin"] or "")
                    if not pic and th["made"]:
                        pic, frm, origin = pictures.picture_path(th["made"]), th["made_from"] or "", "made"
                if (icon, pic) != (it.thumb_icon, it.pic):
                    it.thumb_icon, it.pic, it.pic_from, it.pic_origin = icon, pic, frm, origin
                    changed.append(it)
        if not changed:
            return
        n = self.model.rowCount()
        if n:
            self.model.dataChanged.emit(self.model.index(0, 0), self.model.index(n - 1, len(COLUMNS) - 1))
        cur = next((it for it in changed if it.id == self.current_id), None)
        if cur is not None:
            self.details.show_item(cur)        # a picture was just found for it

    def reload(self, items=None):
        """Re-read the catalogue after a scan, keeping the search and selection. items: already
        read (in the background, see _live_reload)."""
        before = {it.id: (it.pic, it.thumb_icon, it.about) for it in self.all_items}
        self.all_items = items if items is not None else load_items(self.cat)
        self._make_sets()
        if self.pic_worker is None:
            self._fill_counts()
        self.run_search()
        cur = next((it for it in self.model.items if it.id == self.current_id), None)
        if cur is not None and before.get(cur.id) != (cur.pic, cur.thumb_icon, cur.about):
            self.details.show_item(cur)        # a picture, or what it is, was just found for it

    def showEvent(self, event):
        super().showEvent(event)
        if not self.widths_set:
            QTimer.singleShot(0, self._set_widths)

    NAME_MIN = 160                  # the narrowest the name column gets when the window shrinks

    def _head_need(self, col):
        return QFontMetrics(self.table.horizontalHeader().font()).horizontalAdvance(COLUMNS[col]) \
            + 2 * RowDelegate.PAD + 8

    def _status_need(self):
        """Status: wide enough for the widest labels in the catalogue (and its heading)."""
        need = max([RowDelegate.status_width(it) for it in self.all_items[:4000]] or [0])
        return min(420, max(self._head_need(4), need + 2 * RowDelegate.PAD + 4))

    def _set_widths(self):
        """Remembered widths, or sensible ones the first time; never narrower than the headings.
        Then share out the room to fit the window."""
        saved = self.cat.get_meta("column_widths3")
        if not (isinstance(saved, list) and len(saved) == 4 and all(isinstance(x, int) for x in saved)):
            saved = [96, 0, 220, 80]                # name 0: it gets the room that's left
        self.sizing = True
        for col, width in zip((0, 1, 2, 3), saved):
            if col != 1:
                self.table.setColumnWidth(col, max(self._head_need(col), width))
        self.table.setColumnWidth(1, max(self.NAME_MIN, saved[1]))
        self.sizing = False
        self.widths_set = True
        self.status_need = self._status_need()
        self.last_view_width = None
        self._fit_to_window(first=not saved[1])

    def _save_widths(self):
        hh = self.table.horizontalHeader()
        old = self.cat.get_meta("column_widths3") or [96, 0, 220, 80]
        vol = hh.sectionSize(2) if not self.table.isColumnHidden(2) else old[2]
        self.cat.set_meta("column_widths3", [hh.sectionSize(0), hh.sectionSize(1), vol, hh.sectionSize(3)])

    def _fit_to_window(self, first=False):
        """The window (or the list beside the details) changed size: the name takes the change,
        so Status keeps the room its labels need. In a narrow window Volume / Title goes out of
        sight before the name gets narrower than NAME_MIN, and comes back when there's room.
        Dragging a divider never comes here, so a drag is never undone."""
        width = self.table.viewport().width()
        if not first and width == self.last_view_width:
            return
        self.last_view_width = width
        hh = self.table.horizontalHeader()
        vol = (self.cat.get_meta("column_widths3") or [0, 0, 220, 0])[2]
        fixed = hh.sectionSize(0) + hh.sectionSize(3) + self.status_need
        self.sizing = True
        show_vol = width - fixed - self.NAME_MIN >= self._head_need(2)
        self.table.setColumnHidden(2, not show_vol)
        if show_vol:
            vol = max(self._head_need(2), min(vol, width - fixed - self.NAME_MIN))
            self.table.setColumnWidth(2, vol)
        self.table.setColumnWidth(1, max(self.NAME_MIN, width - fixed - (vol if show_vol else 0)))
        self.sizing = False

    def _busy(self):
        """What is still running in the background, in words (empty if nothing)."""
        return " and ".join(w for w, t in (("the scan", self.worker), ("the picture search", self.pic_worker),
                                           ("finding out about games", getattr(self, "info_worker", None)),
                                           ("updating TurboView", getattr(self, "tv_worker", None)),
                                           ("looking online", getattr(self, "again_worker", None)),
                                           ("the repairs", getattr(self, "repairer", None)),
                                           ("the Aminet look-up", getattr(self, "aminet_worker", None)))
                            if t is not None)

    SEARCH_ROW_BELOW = 1180       # narrower than this, the search box has a row of its own

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_search()

    def _place_search(self):
        """The search box sits in the header beside the buttons; in a narrow window it moves to a
        row of its own under the header, so neither it nor the buttons are squeezed."""
        narrow = self.width() < self.SEARCH_ROW_BELOW
        in_head = self.head_row.indexOf(self.search) >= 0
        if narrow and in_head:
            self.head_row.removeWidget(self.search)
            self.head_row.insertStretch(self._search_at, 1)
            self.search_rows.insertWidget(0, self.search)
        elif not narrow and not in_head:
            self.search_rows.removeWidget(self.search)
            stretch = self.head_row.itemAt(self._search_at)
            self.head_row.removeItem(stretch)
            self.head_row.insertWidget(self._search_at, self.search, 1)

    def closeEvent(self, event):
        """Close without freezing: ask background work to stop, show that TurboCAT is closing,
        and close for real once it has (each item is saved as it is done, so nothing is lost)."""
        self.cat.flush_meta()
        if getattr(self, "loader", None) is not None and self.loader.isRunning():
            self.loader.wait(15000)          # still reading the catalogue at start-up
        self.closing = True
        if self.live_loader is not None and self.live_loader.isRunning():
            self.live_loader.wait(30000)     # reading it while a scan runs (_live_reload)
        if self.details.games_reader is not None:
            self.details.games_reader.wait(30000)   # a hard disk's list of games (DiskGamesReader)
        for t in (self.shot_reader, self.art_reader, self.app_icon_reader):     # pictures for the lists
            if t is not None and t.isRunning():
                t.stopping = True
                t.wait(15000)
        self.player_bar.player.stop()
        if self.tv_timer.isActive() and self.worker is None and self.pic_worker is None:
            self.tv_timer.stop()             # favourites just changed: give TurboView them first
            self._update_turboview()
        busy = self._busy()
        if not busy:
            super().closeEvent(event)
            return
        event.ignore()
        for t in (self.worker, self.pic_worker, getattr(self, "info_worker", None), self.tv_worker,
                  getattr(self, "again_worker", None), getattr(self, "repairer", None),
                  getattr(self, "aminet_worker", None)):
            if t is not None:
                t.stop_wanted = True
                t.finished.connect(self._close_when_idle)
        if not self.close_timer.isActive():
            self.centralWidget().setEnabled(False)
            self.menuBar().setEnabled(False)
            self.bar_mode = "closing"
            self.hide_bar.stop()
            self.scan_busy.setRange(0, 0)
            self.scan_text.setText(f"Closing: stopping {busy} first…")
            self.scan_file.setText("")
            self.stop_btn.hide()
            self.scan_bar.show()
            self.close_timer.start()

    def _close_when_idle(self):
        if self.closing and not self._busy():
            self.close_timer.stop()
            QTimer.singleShot(0, self.close)

    def _close_slow(self):
        """Still busy after a while (a huge disk image, a stalled download): offer to quit now."""
        busy = self._busy()
        if not busy:
            return
        box = QMessageBox(self)
        box.setWindowTitle(f"Closing {APP_NAME}")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"TurboCAT is still waiting for {busy} to stop.")
        box.setInformativeText("Quit now? Everything catalogued so far is already saved; only the "
                               "item being read at this moment would be looked at again next time.")
        quit_btn = box.addButton("Quit now", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Keep waiting", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is quit_btn and self._busy():
            sys.stdout.flush()
            os._exit(0)            # the threads can't be stopped mid-read; SQLite keeps the data safe
        elif self._busy():
            self.close_timer.start()

    def _fill_counts(self):
        st = self.cat.stats()
        self.files_total = st["files"]
        last = self.cat.db.execute("SELECT MAX(scanned_at) FROM media").fetchone()[0]
        bits = []
        if last:
            bits.append("Catalogue of " + when(last))
        self.foot_left.setText(" · ".join(bits))
        self._show_total()

    def _show_total(self):
        """The heading's count: the same number as All items, with what isn't counted on hover."""
        total = getattr(self, "total_items", None)
        if total is None or getattr(self, "loading", False):
            return                      # while opening, it says how many it is opening
        self.counts.setText(f"{total:,} items · {getattr(self, 'files_total', 0):,} files on them")
        hidden = getattr(self, "total_hidden", [])
        self.counts.setToolTip("Not counted: " + ", ".join(hidden) + ". Nothing is deleted."
                               if hidden else "")

    def run_search(self):
        text = self.search.edit.text().strip()
        if not text:
            for it in self.all_items:
                it.found = ""
            shown = self.all_items
        else:
            hits = self.cat.search_items(text)
            words = search_words(text)
            # "5535" or "#5535" also finds item #5535 (a version or spare copy too, kept out of sight)
            num = re.fullmatch(r"#?0*(\d{1,7})", text)
            number = int(num.group(1)) if num else None
            shown = []
            for it in self.all_items:
                h = hits.get(it.id)
                kept = it.place and places.found(text, it.place, it.file, it.title, it.tosec_name)
                if h is None and kept:
                    it.found = it.place
                    shown.append(it)
                    continue
                if h is None and number is not None and it.number == number:
                    it.found = f"item #{number:04d}"
                    shown.append(it)
                    continue
                if h is None:
                    # Disks identified by checksum are found by their proper name too.
                    if it.tosec_name and matches(words, it.tosec_name):
                        it.found = f"identified as {it.tosec_name}"
                        shown.append(it)
                    continue
                why = ([it.place] if kept else []) + list(dict.fromkeys(h["why"]))
                if h["files"]:
                    more = h["files"] - 1
                    why.insert(0, f"file {h['first_file']}"
                               + (f" and {more:,} more file{'s' if more > 1 else ''}" if more else ""))
                it.found = " · ".join(why) if why else "image file name"
                shown.append(it)
        # Spare copies of a duplicate stay out of sight, except in the Duplicates view, or when a
        # search finds the spare but not the copy kept (it was found by its own file name).
        found_ids = {it.id for it in shown}
        everything = shown
        shown = [it for it in shown if not it.spare_of or (text and it.spare_of not in found_ids)]
        self.spares_hidden = len(everything) - len(shown)
        grouped = self.group_sets and self.filter != "dups"
        self.versions_hidden = 0
        if grouped:
            # Other versions of a disk stay out of sight too (unless only they match a search).
            before = len(shown)
            shown = [it for it in shown if not it.version_of or (text and it.version_of not in found_ids)]
            self.versions_hidden = before - len(shown)
            shown = self._grouped(shown, text)
        self._fill_chips(shown, everything)
        self.model_pool = shown
        matched = sum(1 for it in shown if it.status != "empty" or self.filter == "empty")
        test = FILTER_TEST[self.filter]
        if self.filter == "dups":
            # Each set together: the copy kept, then its spares.
            first = {}
            for it in everything:
                if it.copies > 1:
                    first[it.dup_key] = min(first.get(it.dup_key, it.number), it.number)
            shown = sorted((it for it in everything if test(it)),
                           key=lambda it: (first[it.dup_key], bool(it.spare_of), it.number))
        else:
            shown = [it for it in shown if test(it)]
        # Empty files (0 bytes: nothing to read or play) are listed under the Empty chip only;
        # ones you have a working copy of aren't listed anywhere.
        empty_hidden = empty_covered = 0
        if self.filter not in ("empty", "dups"):
            before = [it for it in shown if it.status == "empty"]
            shown = [it for it in shown if it.status != "empty"]
            empty_covered = sum(1 for it in before if it.good_copy)
            empty_hidden = len(before) - empty_covered
        if not text:
            # One total, used everywhere: the number All items shows
            pool = [it for it in self.model_pool if it.status != "empty"]
            self.total_items = len(pool)
            spares = sum(1 for it in self.all_items if it.spare_of)
            empties = sum(1 for it in self.all_items if it.status == "empty" and not it.spare_of)
            self.total_hidden = [x for x in (
                _n(spares, "spare copy").replace("copys", "copies") if spares else "",
                _n(self.versions_hidden, "other version") + " (grouped)" if self.versions_hidden else "",
                _n(empties, "empty file") if empties else "") if x]
            self._show_total()
        total = getattr(self, "total_items", len(self.all_items))
        label = dict((k, l) for k, l, _, _ in FILTERS)[self.filter]
        if self.filter == "music":
            label = "Items with music"
        if text and self.filter != "all":
            self.result_label.setText(f"{len(shown):,} {label.lower()} among the {matched:,} "
                                      f"items that match “{text}”")
        elif text:
            self.result_label.setText(
                f"{len(shown):,} of {total:,} items match “{text}”")
        elif self.filter == "sets":
            self.result_label.setText(
                f"{_n(len(shown), 'disk set')} with missing or damaged disks · "
                "File › Export sets to complete… saves what each one needs")
        elif self.filter == "problems" and not text:
            spared = sum(1 for it in everything if it.status == "error" and it.good_copy
                         and not it.spare_of and (not grouped or not it.version_of))
            self.result_label.setText(
                f"Problems {len(shown):,} of {total:,} items" + (
                    f" · {_n(spared, 'damaged disk')} not counted: you have a good copy"
                    if spared else ""))
        elif self.filter == "empty" and not text:
            spared = sum(1 for it in everything if it.status == "empty" and it.good_copy)
            self.result_label.setText(
                f"Empty {len(shown):,}: files of 0 bytes, nothing in them (not counted in the {total:,} items)"
                + (f" · {_n(spared, 'more empty file')} not listed: you have a working copy of each"
                   if spared else ""))
        elif self.filter == "fixable":
            full = sum(1 for it in shown if it.rebuild and it.rebuild[0] == it.rebuild[1])
            part = sum(1 for it in shown if it.rebuild and 0 < it.rebuild[0] < it.rebuild[1])
            now = [it for it in shown if any(here for _, _, here in it.fixable)]
            need = sorted({pkg for it in shown for _, pkg, here in it.fixable if not here})
            bits = ([f"{full:,} can be rebuilt from files on your other disks"] if full else []) + (
                [f"{part:,} partly"] if part else []) + (
                [f"{len(now):,} can be read now that a helper program is installed"] if now else []) + (
                [f"install {', '.join(need)} for {'the rest' if (full or part or now) else 'these'} "
                 "(Help › Check setup)"] if need else [])
            self.result_label.setText(f"{_n(len(shown), 'damaged item')} can be fixed · " + " · ".join(bits))
        elif self.filter == "dups":
            sets = len({it.dup_key for it in shown})
            self.result_label.setText(
                f"{_n(sets, 'disk')} catalogued more than once · TurboCAT shows one copy of each and "
                f"hides the {_n(len(shown) - sets, 'spare')} · nothing is deleted")
        elif self.filter != "all":
            self.result_label.setText(f"{label} {len(shown):,} of {total:,} items")
        else:
            n_sets = sum(1 for it in shown if it.members) if grouped else 0
            self.result_label.setText(f"All items {len(shown):,}" + (
                f" · {_n(n_sets, 'disk set')} on one row each" if n_sets else "") + (
                f" · {_n(self.versions_hidden, 'other version')} hidden" if self.versions_hidden else "") + (
                f" · {_n(self.spares_hidden, 'spare copy')} hidden (see Duplicates)"
                .replace("copys", "copies") if self.spares_hidden else ""))
        if empty_hidden:
            self.result_label.setText(self.result_label.text() + f" · {_n(empty_hidden, 'empty file')} "
                                      "hidden (see Empty)")
        if empty_covered:
            self.result_label.setText(self.result_label.text() + f" · {_n(empty_covered, 'more empty file')} "
                                      "hidden: you have working copies")
        self.fix_btn.setVisible(self.filter == "fixable" and self.worker is None and any(
            any(here for _, _, here in it.fixable) or (it.rebuild and it.rebuild[0]) for it in shown))
        keep = set(self.selected_ids()) if self.model.items else set()
        self.model.set_items(shown)
        if shown:
            ids = [it.id for it in shown]
            cur = self.current_id
            if grouped and cur in self.member_of:
                cur = self.member_of[cur].id          # a disk of a set: select the set's row
            self._select_row(ids.index(cur) if cur in ids else 0)
            if len(keep) > 1:          # keep a multiple selection across rescans and searches
                sm = self.table.selectionModel()
                flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
                for row, i in enumerate(ids):
                    if i in keep:
                        sm.select(self.model.index(row, 0), flags)
        else:
            self.details.clear()
        music_view = self.filter == "music"
        for b in (self.view_disks, self.view_tunes):
            b.setVisible(music_view)
        self.group_btn.setVisible(not (music_view and self.tune_view) and self.filter != "dups")
        self.export_tunes_btn.setVisible(music_view and self.tune_view)
        self.fav_tunes_btn.setVisible(music_view and self.tune_view)
        self.tunes_from.setVisible(music_view and self.tune_view and self._fill_tunes_from())
        favs_view = self.filter == "favs" and bool(self.fav_games)
        games_filter = self.filter == "games" and bool(self.all_items)
        apps_filter = self.filter == "utils" and bool(self.all_items)
        for b in (self.view_items, self.view_games):
            b.setVisible(favs_view or games_filter or apps_filter)
        if apps_filter:
            if self.all_apps is None:
                self._build_apps()
            self.view_games.setText(f"By application  {len(self.all_apps):,}")
            self.view_items.setText(f"By disk  {len(shown):,}")
            self.view_items.setToolTip("The disks and archives that are utilities or applications")
            self.view_games.setToolTip("The well-known applications you have, found by their program files: one "
                                       "row each, with every disk and hard disk they are on")
        elif games_filter:
            if self.all_games is None:
                self._build_all_games()
            self.view_games.setText(f"By game  {len(self.all_games):,}")
            self.view_items.setText(f"By disk  {len(shown):,}")
            self.view_items.setToolTip("The disks, sets and archives that are games: a hard disk is one row")
            self.view_games.setToolTip("Every game you have, one row each, including those inside "
                                       "hard disk images (AGS, AmigaVision), with where its copies are")
        else:
            self.view_games.setText(f"Games  {len(self.fav_games):,}")
            self.view_items.setText("Items")
            self.view_items.setToolTip("Your favourite disks and archives")
            self.view_games.setToolTip("Your favourite games and demos on hard disks")
        if favs_view and not shown and not text:
            self.view_games.setChecked(True)            # only games are starred
        if not self.all_items and self.loading:
            self.stack.setCurrentWidget(self.opening)
        elif not self.all_items and self.worker is not None:
            self.message.setText("Reading your disks…\n\nThey appear here as they are read.")
            self.stack.setCurrentWidget(self.message)
        elif not self.all_items:
            self.stack.setCurrentWidget(self.welcome)
        elif music_view and self.tune_view:
            self._fill_tunes(text)
        elif favs_view and self.view_games.isChecked():
            self._fill_fav_games(text)
        elif games_filter and self.view_games.isChecked():
            self._fill_all_games(text)
        elif apps_filter and self.view_games.isChecked():
            self._fill_apps(text)
        elif not shown and text and self.filter != "all":
            self.message.setText(f"No {label.lower()} among the items that match “{text}”.")
            self.stack.setCurrentWidget(self.message)
        elif not shown and text:
            self.message.setText(f"Nothing found for “{text}”.")
            self.stack.setCurrentWidget(self.message)
        elif not shown:
            self.message.setText(f"No {label.lower()} in the catalogue.")
            self.stack.setCurrentWidget(self.message)
        else:
            self.stack.setCurrentWidget(self.table)

    # -------------------------------------------------------------- tunes view
    def set_tune_view(self, on):
        self.tune_view = on
        (self.view_tunes if on else self.view_disks).setChecked(True)
        self.run_search()

    def _fill_tunes_from(self):
        """The chooser of whose tunes to list: all but the hard disks' (which can have thousands),
        everything, or one hard disk's. False when no hard disk has music."""
        hds = [it for it in self.all_items if it.type == "HDF" and it.music and not it.spare_of]
        want = [("All but hard disks", ""), ("All disks", "all")] + [
            (f"{it.title} ({it.music:,})", it.key) for it in hds]
        if [(self.tunes_from.itemText(i), self.tunes_from.itemData(i))
                for i in range(self.tunes_from.count())] != want:
            was = self.tunes_from.currentData()
            self.tunes_from.blockSignals(True)
            self.tunes_from.clear()
            for label, data in want:
                self.tunes_from.addItem(label, data)
            self.tunes_from.setCurrentIndex(max(0, self.tunes_from.findData(was)))
            self.tunes_from.blockSignals(False)
        return bool(hds)

    def _fill_tunes(self, text):
        """Every tune found, or those whose name, format, file or disk matches the search."""
        self.tune_model.starred = {k for k in favs.load(self.cat) if k[0] == "tune"}
        by_key = {}
        for it in self.all_items:
            by_key.setdefault(it.key, it)
        rows = []
        words = search_words(text)
        only = self.tunes_from.currentData() or ""
        for key, tunes in pictures.music_by_key(self.cat).items():
            it = by_key.get(key)
            if it is None:
                continue
            if only not in ("", "all") and key != only:
                continue
            if only == "" and it.type == "HDF" and not self.fav_tunes_btn.isChecked():
                continue                  # (a starred one is listed wherever it is)
            for r in tunes:
                if words and not matches(words, r["title"], TuneModel.artist(r), r["file"], r["shown"],
                                         r["fmt"], it.file, it.title):
                    continue
                if self.fav_tunes_btn.isChecked() and favs.tune_key(r) not in self.tune_model.starred:
                    continue
                rows.append((r, it))
        keep = self._current_tune()
        self.tune_model.starred = {k for k in favs.load(self.cat) if k[0] == "tune"}
        self.tune_model.set_rows(rows)
        # Most Amiga modules don't record an artist: show the column only when some do.
        self.tunes_table.setColumnHidden(1, not any(TuneModel.artist(r) for r, _ in rows))
        total = sum(r["duration"] for r, _ in rows if r["duration"] and r["duration"] > 0)
        hours = f"{total / 3600:.1f} hours" if total >= 3600 else f"{total / 60:.0f} minutes"
        items = len({it.id for _, it in rows})
        what = f"{_n(len(rows), 'tune')} in {_n(items, 'item')}, {hours} of music"
        self.result_label.setText(what + (f" · matching “{text}”" if text else ""))
        if not rows:
            self.message.setText(f"No tunes match “{text}”." if text else
                                 "No music modules found yet. TurboCAT looks for them in the "
                                 "background after each scan.")
            self.stack.setCurrentWidget(self.message)
            return
        self.stack.setCurrentWidget(self.tunes_table)
        row = 0
        if keep is not None:
            for i in range(self.tune_proxy.rowCount()):
                r, _ = self.tune_model.rows[self.tune_proxy.mapToSource(self.tune_proxy.index(i, 0)).row()]
                if (r["key"], r["file"], r["offset"]) == keep:
                    row = i
                    break
        self.tunes_table.setCurrentIndex(self.tune_proxy.index(row, 0))

    def _current_tune(self):
        idx = self.tunes_table.currentIndex()
        if not idx.isValid() or not self.tune_model.rows:
            return None
        r, _ = self.tune_model.rows[self.tune_proxy.mapToSource(idx).row()]
        return (r["key"], r["file"], r["offset"])

    def _tune_row_changed(self, current, _previous):
        if not current.isValid():
            return
        _, it = self.tune_model.rows[self.tune_proxy.mapToSource(current).row()]
        if it.id != self.current_id:
            self.current_id = it.id
            self.details.show_item(it)

    def _play_tune(self, index):
        """Play the tune, then carry on down the list as it is sorted."""
        rows, labels = [], []
        for i in range(self.tune_proxy.rowCount()):
            r, it = self.tune_model.rows[self.tune_proxy.mapToSource(self.tune_proxy.index(i, 0)).row()]
            rows.append(r)
            labels.append(f"#{it.number:04d}")
        self.player_bar.play(rows, index.row(), labels=labels)

    def export_tunes(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save the list of tunes",
                                              os.path.expanduser("~/TurboCAT tunes.csv"),
                                              "Spreadsheet (*.csv)")
        if not path:
            return
        import csv
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["Tune", "Artist", "Format", "Size (bytes)", "Length", "Item", "Item file", "Where"])
            for i in range(self.tune_proxy.rowCount()):
                r, it = self.tune_model.rows[self.tune_proxy.mapToSource(self.tune_proxy.index(i, 0)).row()]
                dur = r["duration"]
                w.writerow([TuneModel.title(r), TuneModel.artist(r), r["fmt"], r["size"],
                            music.fmt_time(dur) if dur and dur > 0 else "",
                            f"#{it.number:04d}", it.path, r["shown"]])
        self.result_label.setText(f"Saved {self.tune_proxy.rowCount():,} tunes to {path}")

    def _style(self):
        c = {k: v.name() for k, v in C.items()}
        self.setStyleSheet(f"""
            #root {{ background: {c['surface']}; }}
            QLabel {{ color: {c['ink']}; }}
            QLabel#muted {{ color: {c['ink-muted']}; }}
            QLabel#message {{ color: {c['ink-muted']}; background: {c['surface']}; padding: 40px; }}
            QWidget#welcome {{ background: {c['surface']}; }}
            QLabel#welcomeMore {{ color: {c['ink-muted']}; }}
            #header {{ border-bottom: 1px solid {c['line']}; background: {c['surface']}; }}
            #footer {{ background: {c['chrome']}; border-top: 1px solid {c['line']}; }}
            #searchBox {{ border: 2px solid {c['accent']}; border-radius: 8px; background: {c['surface']}; }}
            #searchEdit {{ border: none; background: transparent; color: {c['ink']};
                           selection-background-color: {c['accent']}; }}
            QLabel#keyHint {{ color: {c['ink-muted']}; border: 1px solid {c['control-edge']};
                              border-radius: 4px; padding: 2px 6px; }}
            QLabel#buttonWords {{ color: {c['ink']}; background: transparent; }}
            QPushButton#primary QLabel#buttonWords {{ color: {c['on-accent']}; }}
            QPushButton#primary QLabel#keyHint {{ color: {c['on-accent']}; border-color: {c['on-accent']}; }}
            QLabel#buttonWords[off="true"] {{ color: {c['ink-muted']}; }}
            #panel {{ border: 1px solid {c['line']}; border-radius: 8px; background: {c['surface']}; }}
            QTableView {{ border: none; background: {c['surface']}; outline: 0; }}
            QHeaderView::section {{ background: {c['chrome']}; color: {c['ink-muted']}; border: none;
                                    border-bottom: 1px solid {c['line']}; padding: 10px 12px;
                                    border-right: 1px solid {c['row-line']}; }}
            QHeaderView::section:last {{ border-right: none; }}
            #details {{ border: 1px solid {c['line']}; border-radius: 8px; background: {c['surface']}; }}
            #detailsPage {{ background: {c['surface']}; border-radius: 8px; }}
            QLabel#section {{ color: {c['ink-muted']}; }}
            QSplitter#split::handle {{ background: transparent; }}
            #note_accent {{ background: {c['accent-tint']}; border-radius: 8px; }}
            #note_accent QLabel {{ color: {c['accent-ink']}; background: transparent; }}
            #note_warn {{ background: {c['warn-tint']}; border-radius: 8px; }}
            #note_warn QLabel {{ color: {c['warn']}; background: transparent; }}
            #note_problem {{ background: {c['problem-tint']}; border-radius: 8px; }}
            #note_problem QLabel {{ color: {c['problem']}; background: transparent; }}
            #note_neutral {{ background: {c['neutral-tint']}; border-radius: 8px; }}
            #note_neutral QLabel {{ color: {c['ink-soft']}; background: transparent; }}
            QTreeWidget {{ border: 1px solid {c['line']}; border-radius: 8px; background: {c['surface']};
                           color: {c['ink']}; outline: 0; padding: 4px 0; }}
            QTreeWidget::item {{ padding: 3px 4px; border-bottom: 1px solid {c['neutral-tint']}; }}
            QPushButton {{ color: {c['ink']}; background: {c['surface']}; border: 1px solid {c['control-edge']};
                           border-radius: 8px; padding: 0 14px; min-height: 42px; }}
            QPushButton:hover {{ background: {c['chrome']}; }}
            QPushButton:focus {{ border: 2px solid {c['accent']}; }}
            QPushButton:disabled {{ color: {c['ink-muted']}; border-color: {c['line']}; background: {c['chrome']}; }}
            QPushButton#primary {{ background: {c['accent']}; border: 1px solid {c['accent']}; color: {c['on-accent']};
                                   padding: 0 18px; min-height: 42px; }}
            QPushButton#primary:hover {{ background: {c['accent-ink']}; }}
            QPushButton::menu-indicator {{ image: none; width: 0px; }}
            QPushButton#primary:disabled {{ background: {c['line']}; border-color: {c['line']};
                                            color: {c['ink-muted']}; }}
            QMenuBar {{ background: {c['chrome']}; color: {c['ink']}; border-bottom: 1px solid {c['line']};
                        padding: 2px 8px; }}
            QMenuBar::item {{ padding: 5px 10px; border-radius: 4px; background: transparent; }}
            QMenuBar::item:selected, QMenuBar::item:pressed {{ background: {c['accent-tint']}; }}
            QMenu::item:disabled {{ color: {c['ink-muted']}; }}
            QMenu::separator {{ height: 1px; background: {c['line']}; margin: 4px 8px; }}
            QMenu {{ background: {c['surface']}; color: {c['ink']}; border: 1px solid {c['line']};
                     padding: 4px; }}
            QMenu::item {{ padding: 6px 20px 6px 12px; border-radius: 4px; }}
            QMenu::item:selected {{ background: {c['accent-tint']}; color: {c['ink']}; }}
            QPushButton#chip {{ border-radius: 17px; min-height: 34px; padding: 0 14px; }}
            QPushButton#chip[hasIcon="true"] {{ padding-left: 10px; }}
            QPushButton#chip:checked {{ background: {c['accent-tint']}; border: 1px solid {c['accent']};
                                        color: {c['accent-ink']}; }}
            QPushButton#chip:focus {{ border: 2px solid {c['accent']}; }}
            #dialog {{ background: {c['surface']}; }}
            QListWidget#diskList {{ border: 1px solid {c['line']}; border-radius: 8px; background: {c['surface']};
                                   color: {c['ink']}; padding: 4px 0; outline: 0; }}
            QListWidget#diskList::item {{ padding: 3px 8px; }}
            QRadioButton {{ color: {c['ink']}; spacing: 8px; }}
            QComboBox {{ color: {c['ink']}; background: {c['surface']}; border: 1px solid {c['control-edge']};
                         border-radius: 8px; padding: 0 12px; }}
            QComboBox:focus {{ border: 2px solid {c['accent']}; }}
            QComboBox QAbstractItemView {{ color: {c['ink']}; background: {c['surface']};
                                           selection-background-color: {c['accent-tint']};
                                           selection-color: {c['accent-ink']}; }}
            QPushButton#segment {{ min-height: 28px; padding: 0 12px; border-radius: 6px; }}
            QPushButton#segment:checked {{ background: {c['accent-tint']}; border: 1px solid {c['accent']};
                                           color: {c['accent-ink']}; }}
            QTableView#tunesTable::item {{ padding: 0 8px; border-bottom: 1px solid {c['row-line']}; }}
            QTableView#tunesTable::item:selected {{ background: {c['accent-tint']}; color: {c['accent-ink']}; }}
            QPushButton#small {{ min-height: 30px; padding: 0 12px; }}
            #playerBar {{ background: {c['accent-tint']}; border-top: 1px solid {c['line']}; }}
            #playerBar QLabel {{ color: {c['accent-ink']}; }}
            QTreeWidget#tunes::item {{ padding: 3px 4px; }}
            QTreeWidget#tunes::item:selected {{ background: {c['accent-tint']}; color: {c['accent-ink']}; }}
            #scanBar {{ background: {c['accent-tint']}; border-radius: 8px; }}
            #scanBar QLabel {{ color: {c['accent-ink']}; }}
            #scanBar QLabel#scanFile {{ color: {c['ink-muted']}; }}
            QProgressBar {{ border: none; background: {c['surface']}; border-radius: 3px; max-height: 6px; }}
            QProgressBar::chunk {{ background: {c['accent']}; border-radius: 3px; }}
            QProgressBar#scanMeter {{ min-height: 10px; max-height: 10px; border-radius: 5px; }}
            QProgressBar#scanMeter::chunk {{ border-radius: 5px; }}
            QProgressBar#openMeter {{ background: {c['line']}; min-height: 10px; max-height: 10px; border-radius: 5px; }}
            QProgressBar#openMeter::chunk {{ border-radius: 5px; }}
            QScrollBar:vertical {{ background: {c['surface']}; width: 12px; margin: 0; }}
            QScrollBar:horizontal {{ background: {c['surface']}; height: 12px; margin: 0; }}
            QScrollBar::handle:horizontal {{ background: {c['line']}; border-radius: 4px; min-width: 30px;
                                             margin: 2px; }}
            QScrollBar::handle:vertical {{ background: {c['line']}; border-radius: 4px; min-height: 30px;
                                           margin: 2px; }}
            QScrollBar::handle:vertical:disabled {{ background: transparent; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
            QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
                """ + TIP_STYLE)


STARTING_NOTE_AFTER = 0.4     # seconds: a quick check shows no note


def _while_starting(work, db_path):
    """Run work() (the catalogue's check and safety copy) away from the window, and say what is
    happening if it takes a while: on a big catalogue (850 MB, 78,000 items) the check reads the
    whole file, which took 45 seconds after a restart with nothing on screen."""
    out = {}

    def run_it():
        try:
            out["result"] = work()
        except BaseException as ex:      # passed back, as if work() had run here
            out["error"] = ex

    t = threading.Thread(target=run_it, name="catalogue check", daemon=True)
    t.start()
    t.join(STARTING_NOTE_AFTER)
    note = None
    if t.is_alive():
        try:
            size = os.path.getsize(db_path)
        except OSError:
            size = 0
        note = QWidget(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        note.setObjectName("startingNote")
        note.setWindowTitle(APP_NAME)
        v = QVBoxLayout(note)
        v.setContentsMargins(28, 22, 28, 22)
        head = QLabel(f"Starting {APP_NAME}…")
        head.setFont(ui_font(16, QFont.Weight.Bold))
        v.addWidget(head)
        v.addWidget(QLabel(f"Checking the catalogue for damage ({size / (1 << 20):,.0f} MB). "
                           "A big one takes a minute."))
        bar = QProgressBar()
        bar.setRange(0, 0)                # moving: working, length unknown
        v.addWidget(bar)
        note.show()
        while t.is_alive():
            QApplication.processEvents()
            t.join(0.05)
        note.close()
        note.deleteLater()
        QApplication.processEvents()
    if "error" in out:
        raise out["error"]
    return out["result"]


def _catalogue_ready(db_path):
    """Check the catalogue before opening it. A healthy one gets a safety copy; a damaged one is
    offered its newest copy back. False if the window can't open."""
    from . import catalogue as C

    def check_and_copy():
        ok, why = C.check(db_path)
        if ok:
            try:
                C.make_backup(db_path)
            except Exception as ex:      # a copy that fails must never stop TurboCAT starting
                print(f"Couldn't make a safety copy of the catalogue: {ex}", file=sys.stderr)
            try:                         # brings its tables and indexes up to date while the note
                C.Catalogue(db_path).db.close()     # shows (a new index takes a few seconds once)
            except Exception:
                pass                     # the window says what is wrong when it opens it
        return ok, why

    ok, why = _while_starting(check_and_copy, db_path)
    if ok:
        return True
    copies = C.backups(db_path)
    box = QMessageBox()
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle(f"{APP_NAME}: the catalogue is damaged")
    text = (f"The catalogue file can't be read:\n{db_path}\n\nSQLite says: {why}\n\n")
    if not copies:
        box.setText(text + "There is no safety copy to put back. The damaged file has been left as "
                           "it is. Scanning your folders again into a new catalogue will rebuild it.")
        box.setStandardButtons(QMessageBox.Close)
        box.exec()
        return False
    f, made, items = copies[0]
    box.setText(text + f"TurboCAT has a safety copy from {time.strftime('%d %b %Y, %H:%M', time.localtime(made))} "
                       f"with {items:,} items. Put it back?\n\nThe damaged file is kept beside it, renamed, "
                       "and anything changed after that copy was made will need scanning again.")
    restore = box.addButton("Put the copy back", QMessageBox.AcceptRole)
    box.addButton("Quit", QMessageBox.RejectRole)
    box.setDefaultButton(restore)
    box.exec()
    if box.clickedButton() is not restore:
        return False
    try:
        damaged = C.restore(db_path, f)
    except Exception as ex:
        QMessageBox.critical(None, APP_NAME, f"The copy couldn't be put back: {ex}")
        return False
    QMessageBox.information(None, APP_NAME, f"The safety copy is back in place.\n\n"
                                            f"The damaged file is kept as:\n{damaged}")
    return True


# Hover notes: black on pale yellow with a thin black border, whatever the desktop theme, and long
# ones wrapped into a narrower box instead of one very wide line.
# A tooltip is a label created inside the widget being hovered, so it also picks up that part of
# the window's rules (some make labels' backgrounds transparent, which a tooltip shows as black).
# Qt names its tooltip label "qtooltip_label": aiming at that name, last, always wins.
TIP_STYLE = ("QToolTip, QLabel#qtooltip_label { color: #000000; background-color: #ffffe1; "
             "border: 1px solid #000000; padding: 6px; }")
TIP_WIDTH = 380            # pixels a hover note wraps at
TIP_WRAP_FROM = 50         # notes shorter than this stay on one line


def _tip_html(text):
    """A plain hover note as wrapped text in a box TIP_WIDTH wide (paragraphs and bullet lines kept)."""
    body = "<br>".join(_esc(line) if line.strip() else "" for line in text.split("\n"))
    return (f"<table width='{TIP_WIDTH}' cellspacing='0' cellpadding='0'><tr><td>"
            f"<span style='color:#000000'>{body}</span></td></tr></table>")


class TipFormatter(QObject):
    """Shows every hover note in TurboCAT the same way: long plain notes wrapped to TIP_WIDTH.
    Works for widgets and for rows in lists and trees."""

    BUSY = (QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress, QEvent.Type.Wheel)

    def eventFilter(self, obj, event):
        if event.type() in self.BUSY:        # background work waits while the user is busy
            background.user_did_something()
            return False
        if event.type() != QEvent.Type.ToolTip or not isinstance(obj, QWidget):
            return False
        text = obj.toolTip()
        if not text:
            view = obj.parent()
            if isinstance(view, QAbstractItemView) and obj is view.viewport():
                idx = view.indexAt(event.pos())
                text = idx.data(Qt.ItemDataRole.ToolTipRole) if idx.isValid() else ""
        if not isinstance(text, str) or len(text) < TIP_WRAP_FROM or text.lstrip().startswith("<"):
            return False                     # short or already formatted: Qt shows it as it is
        QToolTip.showText(event.globalPos(), _tip_html(text), obj)
        return True


def style_tooltips(app):
    pal = QToolTip.palette()
    pal.setColor(pal.ColorRole.ToolTipBase, QColor("#ffffe1"))
    pal.setColor(pal.ColorRole.ToolTipText, QColor("#000000"))
    QToolTip.setPalette(pal)
    app.setStyleSheet(app.styleSheet() + "\n" + TIP_STYLE)
    app._tips = TipFormatter(app)
    app.installEventFilter(app._tips)


def run(db_path):
    # The windows' class is "turbocat4", the same as the launcher's file name (turbocat4.desktop):
    # that is how the desktop's panel knows a window is TurboCAT and shows its icon, even after Qt
    # opens a hidden window of its own (as its sound system does when a tune starts).
    app = QApplication.instance() or QApplication(["turbocat4"])
    app.setApplicationName("turbocat4")
    app.setWindowIcon(QIcon(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", "app-icon.svg")))
    app.setApplicationVersion(VERSION)
    _pick_theme()
    app.setFont(ui_font(14))
    style_tooltips(app)
    if not _catalogue_ready(db_path):
        return 1
    w = MainWindow(db_path)
    w.crash_relay = CrashRelay()
    w.crash_relay.raised.connect(w.show_crash, Qt.ConnectionType.QueuedConnection)
    feedback.install_catcher(w.crash_relay.raised.emit)
    w.show()
    return app.exec()
