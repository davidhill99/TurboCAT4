"""The well-known Amiga applications in a collection, wherever they are: on utility and cover disks,
inside archives and on hard disk images (Utilities › By application).

They are found by the names of their program files, so an application is found on a disk whose own
name says nothing of it. Only the applications listed here are looked for: every program with an
icon would bury Deluxe Paint under fonts, preferences and picture viewers."""
import contextlib
import hashlib
import os
import re

from . import ags, amigaimg, paths, pictures
from .pictures import clean_title

ICON_DIR = os.path.join(paths.cache_dir(), "app icons")
TRIES = 6                      # copies whose icon is tried, when the first ones can't be read

KINDS = (("graphics", "Graphics", "magazine"), ("3d", "3D and video", "magazine"),
         ("music", "Music", "music"), ("office", "Office and publishing", "folder"),
         ("code", "Programming", "chip"), ("disk", "Disk and file tools", "disk"),
         ("pack", "Archivers and packers", "archive"), ("virus", "Virus killers", "problem"),
         ("net", "Internet and comms", "harddrive"), ("system", "System tools", "tool"))
KIND_NAMES = {k: name for k, name, _ in KINDS}
KIND_ICONS = {k: ico for k, _, ico in KINDS}

# "Title | its program files (without spaces, dashes or underscores) | least size in KB, if the name
# is one other things have too". After the title, a *: each main version is a row of its own; a ^:
# only a file with a version in its name counts (VT is a virus killer as VT2.54, Viewtek as VT).
_APPS = {
    "graphics": """
ViewTek | viewtek
FastView | fastview
SuperView | superview
Visage | visage
Rend24 | rend24
CyberShow | cybershow
PPShow | ppshow
MacroPaint | macropaint
IFFMaster | iffmaster
ImageLab | imagelab
FontEdit | fontedit
IconEdit | iconedit
PicView | picview
Deluxe Paint* | dpaint, deluxepaint
Personal Paint | ppaint, personalpaint
Brilliance | brilliance, truebrilliance | 100
ImageFX | imagefx
Art Department Professional | adpro, artdepartment
ArtEffect | arteffect
Photogenics | photogenics
TVPaint | tvpaint
PhotonPaint | photonpaint
Digi-Paint | digipaint
Digi-View | digiview
Aegis Images | aegisimages
Aegis Draw | aegisdraw
Express Paint | expresspaint
Graphicraft | graphicraft
Spectracolor | spectracolor
Disney Animation Studio | animationstudio, penciltest, ink&paint | 60
DeluxeVideo | deluxevideo, dvideo
Deluxe PhotoLab | photolab, deluxephotolab
PIXmate | pixmate
Butcher | butcher | 40
ProDraw | prodraw, professionaldraw
Art Expression | artexpression
TypeSmith | typesmith
HamLab | hamlab
Art-Pro | artpro
PicCon | piccon
Iconian | iconian
IconMaster | iconmaster
Personal Fonts Maker | personalfontsmaker, pfm | 60
""",
    "3d": """
LightWave 3D | lightwave, lightwave3d
Imagine | imagine | 150
Real 3D | real3d, real | 500
Cinema 4D | cinema4d
Aladdin 4D | aladdin4d
Tornado 3D | tornado3d
Sculpt 3D | sculpt3d, sculpt4d, sculptanimate4d
VideoScape 3D | videoscape, videoscape3d
Turbo Silver | turbosilver, silver | 100
Caligari | caligari
Vista Pro | vistapro, vista | 100
Scenery Animator | sceneryanimator
World Construction Set | wcs, worldconstructionset | 200
Scala | scala, scalamm | 80
MainActor | mainactor
Adorage | adorage
Movie Setter | moviesetter
Fantavision | fantavision
Video Titler | videotitler
CanDo | cando | 60
AmigaVision | amigavision | 100
Mand2000 | mand2000
ChaosPro | chaospro
MandelVroom | mandelvroom
""",
    "music": """
OctaMED Player | octamedplayer, medplayer
Oktalyzer | oktalyzer
Powertracker | powertracker
IntuiTracker | intuitracker
QuadraPlayer | quadraplayer
Pro-Wizard | prowizard
PS3M | ps3m
XModule | xmodule
Module Master | modulemaster
NoisePlayer | noiseplayer
Music Mouse | musicmouse
Perfect Sound | perfectsound
Future Sound | futuresound
SoundMachine | soundmachine
FMsynth | fmsynth
DigiBooster | digibooster, digiboosterpro
ProTracker | protracker, pt | 60
Noisetracker | noisetracker
Soundtracker | soundtracker, ultimatesoundtracker
StarTrekker | startrekker
OctaMED | octamed, octamedpro, octamedss, octamedsoundstudio, med | 60
Quadra Composer | quadracomposer
Sonic Arranger | sonicarranger
SidMon | sidmon, sidmonii
Future Composer | futurecomposer
AHX | ahx | 30
Musicline | musicline
EdPlayer | edplayer
VideoTracker | videotracker
Boombox | boombox | 100
Aegis Sonix | sonix, aegissonix
Deluxe Music Construction Set | deluxemusic, dmcs
Bars & Pipes | bars&pipes, barsandpipes, bars&pipespro, bars&pipesprofessional
Music-X | musicx
KCS | kcs | 60
Dr. T's Tiger Cub | tigercub
AudioMaster | audiomaster
AudioSculpture | audiosculpture
HippoPlayer | hippoplayer, hip | 30
EaglePlayer | eagleplayer
DeliTracker | delitracker
AmigaAMP | amigaamp
PT-1210 | pt1210
""",
    "office": """
VisiCalc | visicalc
TextPlus | textplus
UEdit | uedit
EdWord | edword, edwordpro
MiserPrint | miserprint
Print Studio | printstudio
AZSpell | azspell
AmigaSpell | amigaspell
PhoneDir | phonedir
MuchMore | muchmore
bBase | bbase, bbaseii, bbaseiii
Wordworth | wordworth
Final Writer | finalwriter
Final Copy | finalcopy
AmigaWriter | amigawriter
Cycas | cycas
ProWrite | prowrite
Protext | protext | 40
KindWords | kindwords
Excellence! | excellence, excellence! | 80
WordPerfect | wordperfect
Scribble! | scribble | 30
TextCraft | textcraft
PageStream | pagestream
Professional Page | professionalpage, propage
PageSetter | pagesetter
Turbo Calc | turbocalc
Final Calc | finalcalc
ProCalc | procalc
MaxiPlan | maxiplan
Superbase | superbase, sbpro
Final Data | finaldata
Datastore | datastore
Digita Organiser | organiser, digitaorganiser | 80
CygnusEd | cygnused, ced, edpro | 60
QED | qed | 40
TextEngine | textengine
GoldED | golded
""",
    "code": """
MVP-Forth | mvpforth
JForth | jforth
Gui4Cli | gui4cli
BlitzBank | blitzbank
AMOS | amos, amospro, amosprofessional, easyamos, amosprounity | 20
Blitz Basic | blitz, blitz2, blitzbasic, blitzbasic2, amiblitz, amiblitz3 | 60
Devpac | devpac, genam | 30
ASM-One | asmone, asmpro, trashmone
Seka | seka, masterseka, kseka | 20
HiSoft BASIC | hisoftbasic, hbasic
AmigaBASIC | amigabasic
SAS/C | sasc, scopts
Aztec C | aztecc
DICE | dcc, dicec | 20
StormC | stormc
Amiga E | ec, amigae | 60
HighSpeed Pascal | hspascal, highspeedpascal
ReSource | resource | 60
MonAm | monam
PureBasic | purebasic, pureeditor
REDPILL | redpilleditor
Power Basic | powerbasic
GFA BASIC | gfabasic
ARexx | rexxmast
""",
    "disk": """
SuperDuper | superduper
ABackup | abackup, abackupenglish
KwikBackup | kwikbackup
HDBackup | hdbackup
RawCopy | rawcopy
AFCopy | afcopy
Sanity Copy | sanitycopy
SuperLock | superlock
DiskX | diskx
DiskMon Pro | diskmonpro
DirMaster | dirmaster
DirWork | dirwork
FileQuest | filequest
DiskSpeed | diskspeed
TrackDOS | trackdos
DOS2DOS | dos2dos
HDToolBox | hdtoolbox
Directory Opus | directoryopus, dopus, diropus
Disk Master | diskmaster
X-Copy | xcopy, xcopypro, xcopyprofessional
D-Copy | dcopy
Marauder II | marauder, marauderii
Nibbler | nibbler | 15
FileMaster | filemaster
SID | sid, sid2 | 40
Quarterback | quarterback
Quarterback Tools | quarterbacktools, qbtools
Ami-Back | amiback
Diavolo Backup | diavolo, diavolopro | 60
MRBackup | mrbackup
DiskSalv | disksalv
Fix Disk | fixdisk
ReOrg | reorg
AZap and NewZAP | newzap, azap, filezap
CrossDOS | crossdos | 10
TurboCAT | turbocat, turbocatpro, turboview | 10
""",
    "pack": """
UnLZX | unlzx
GuiArc | guiarc
Arc | arc | 30
PKAZip | pkazip
LhWarp | lhwarp
MasterCrunch | mastercrunch
PPMore | ppmore
LhA | lha, lharc, lhx | 20
LZX | lzx | 20
DMS | dms, dmswin, dmspro | 15
PowerPacker | powerpacker, powerpackerpro
Imploder | imploder, turboimploder, fileimploder
StoneCracker | stonecracker, stc | 10
CrunchMania | crunchmania, crm | 15
Zoo | zoo | 30
UnZip | unzip | 30
Zip | zip | 30
Exotic Ripper | exoticripper
Multi Ripper | multiripper
""",
    "virus": """
VirusExpert | virusexpert
Virus Control | viruscontrol
NoVirus | novirus
AntiCicloVir | anticiclovir
BootBlockChampion | bootblockchamp, bootblockchampion
VirusX | virusx | 5
VirusZ | virusz, viruszii, viruszapper | 10
Virus Checker | viruschecker | 10
BootX | bootx | 20
Zerovirus | zerovirus, zerovirusiii | 15
VT Virus Killer^ | vt, vtschutz | 60
Master Virus Killer | mastervirkiller, mastervirus, mastervirusk, masterviruskiller | 10
""",
    "net": """
Access! | access! | 60
Handshake | handshake | 40
Mosaic | mosaic, amosaic | 100
AirMail | airmail
Miami | miami, miamidx | 100
AmiTCP | amitcp
IBrowse | ibrowse
AWeb | aweb, awebii, aweb3 | 60
Voyager | voyager, v3 | 150
YAM | yam | 100
AmFTP | amftp
AmIRC | amirc
NComm | ncomm
JR-Comm | jrcomm
Term | term | 100
DCTelnet | dctelnet
AmiExpress | amiexpress
""",
    "system": """
MCP | mcp | 30
MultiCX | multicx
ToolManager | toolmanager
ToolsDaemon | toolsdaemon
ClassAction | classaction
PowerSnap | powersnap | 10
Degrader | degrader | 6
SKick | skick | 5
MachIII | machiii, machii
MagiC64 | magic64
fMSX | fmsx
AmiCDFS | amicdfs
QuickGrab | quickgrab | 8
GOMF | gomf | 8
CLImate | climate
NewMode | newmode | 10
SysInfo | sysinfo | 20
AIBB | aibb
SnoopDos | snoopdos | 10
Scout | scout | 60
Xoper | xoper | 15
ARTM | artm | 15
MagicMenu | magicmenu | 10
MUI | mui, zune | 20
ShapeShifter | shapeshifter
Fusion | fusion | 200
A64 | a64 | 30
PC-Task | pctask
Relokick | relokick | 4
Action Replay | actionreplay | 20
""",
}
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6"}
_AS_ROMAN = {v: k.upper() for k, v in _ROMAN.items()}
# what may follow a program's name in its file name: a version, then its make
_REST = re.compile(r"^(?:v?(\d+(?:\.\d+)*[a-z]?)|(iii|ii|iv|vi|v|i))?(?:\.?(?:pro|professional|68)?"
                   r"(?:000|020|030|040|060)?(?:fpu|fp|ecs|aga|os3|ntsc|pal|pp|exe|run|main)?)$", re.I)
# drawers with other things in them that have an application's name, and games
_NOT_IN = re.compile(r"(^|[:/])(whd|whdload|fonts|libs|devs|catalogs|locale|prefs|env|envarc|demos?|magazines?|data|(?:fw)?textclips|backup|anim_loaders|loaders|savers|env-archive|docs?|"
                     r"datatypes|icons|storage|presets|source|include|games?|wbgames|modules?|mods|classes)[:/]", re.I)
_SEP = re.compile(r"[\s_\-]+")


class App:
    def __init__(self, title, kind, names, least):
        self.title, self.kind, self.least = title.rstrip("*^"), kind, least
        self.by_version, self.needs_version = title.endswith("*"), title.endswith("^")
        self.names = sorted(names, key=len, reverse=True)


def _read():
    out = []
    for kind, text in _APPS.items():
        for line in text.strip().splitlines():
            title, names, *least = [x.strip() for x in line.split(" | ")]
            out.append(App(title, kind, [n.strip() for n in names.split(",")],
                           int(least[0]) * 1024 if least else 20 * 1024))
    return out


APPS = _read()
_BY_NAME = {}                 # 'dpaint' -> App
for _a in APPS:
    for _n in _a.names:
        _BY_NAME[_n] = _a


def _tidy_version(num, roman):
    if roman:
        return _ROMAN[roman.lower()]
    if not num or num.rstrip(".").startswith("0") or num[:3] in ("020", "030", "040", "060", "680"):
        return ""
    num = num.rstrip(".").lower()
    # 'xcopy35' is 3.5, and 'DPaint1200' is no version at all
    return f"{num[0]}.{num[1:]}" if re.fullmatch(r"\d\d", num) else "" if re.match(r"\d{3}", num) else num


def program(name):
    """(App, version or "") for a program file's name: 'DPaintIV' -> (Deluxe Paint, '4'). None for
    any other file ('dpaint.info', 'DPaint.guide', 'Scalar')."""
    flat = _SEP.sub("", re.sub(r"\.?\([^()]*\)$", "", name)).lower().replace("pro.v", "prov")
    for cut in range(len(flat), 1, -1):
        app = _BY_NAME.get(flat[:cut])
        if app is not None:
            m = _REST.match(flat[cut:])
            if m:
                version = _tidy_version(m[1], m[2])
                return (app, version) if version or not app.needs_version else None
    return None


def _version_near(app, *names):
    """The version, from the drawers a program is in or the name of its disk: 'DPaintV/DPaint'."""
    for name in names:
        flat = _SEP.sub("", clean_title(name) if "(" in name else name).lower()
        for n in app.names + [_SEP.sub("", app.title).lower()]:
            m = re.search(re.escape(n) + r"(?:pro|professional)?v?(\d(?:\.\d+)?[a-z]?|iii|ii|iv|vi|v)(?![a-z])", flat)
            if m:
                return _tidy_version(*((m[1], None) if m[1][0].isdigit() else (None, m[1])))
    return ""


def candidates(cat):
    """The files that could be one of the applications: those whose names start as one does, by the
    index on names (a read of every file in a big collection takes far longer)."""
    wanted = set()
    for n in _BY_NAME:
        wanted.add(n[:3])
        for sep in " -_":                     # 'X-Copy', 'D Copy': apart after the first letters
            wanted.update((n[:1] + sep + n[1:2], n[:2] + sep))
    for start in sorted(wanted):
        yield from cat.db.execute(
            "SELECT media_id, path, name, size FROM files WHERE name >= ? COLLATE NOCASE AND "
            "name < ? COLLATE NOCASE AND size > 4000 AND is_dir = 0", (start, start[:-1] + chr(ord(start[-1]) + 1)))


def find(cat, items, files=None):
    """Every application the collection has, as rows for the list: {"title", "kind", "copies", ...},
    by title. items: {id of a top-level item: (its name, its file, is it a hard disk image)}, for
    the items to look in; the copies of one on the same disk count once (on a hard disk image: once
    in each drawer)."""
    rows, seen = {}, set()
    media = inside = None
    for f in (candidates(cat) if files is None else files):
        got = program(f["name"])
        if got is None or (f["size"] or 0) < got[0].least or _NOT_IN.search(f["path"]):
            continue
        if media is None:
            media = {r["id"]: (r["parent_id"], r["inner_path"]) for r in
                     cat.db.execute("SELECT id, parent_id, inner_path FROM media")}
            inside = {}                    # how many disks or archives each one holds
            for parent, _ in media.values():
                inside[parent] = inside.get(parent, 0) + 1
        mid = top = f["media_id"]
        while media.get(top, (None,))[0]:
            top = media[top][0]
        if top not in items:
            continue
        name, source, hard = items[top]
        app, version = got
        path = f["path"].replace("\\", "/")
        drawers = [d for d in re.split(r"[/:]", path)[:-1] if d]
        # which disk of an archive of many: its name in there
        inner = os.path.basename((media.get(mid, (0, ""))[1] or "").rstrip("/")) if inside.get(top, 0) > 1 and mid != top else ""
        version = version or _version_near(app, *reversed(drawers), *([inner] if inner else []), name)
        main = version.split(".")[0] if app.by_version else ""
        key = (app.title, main, mid, "/".join(drawers).lower() if hard else version)
        if key in seen:
            continue
        seen.add(key)
        title = f"{app.title} {_AS_ROMAN.get(main, main)}".strip()
        row = rows.setdefault(title, {"title": title, "kind": app.kind, "app": app.title, "main": main, "copies": []})
        row["copies"].append({"mid": top, "media": mid, "where": clean_title(inner) or name if inner else name,
                              "holder": name if inner else "", "source": source, "hard": hard,
                              "path": path, "version": version, "inner": inner})
    for row in rows.values():
        # disks before hard disk images, the newest version first
        row["copies"].sort(key=lambda c: (c["hard"], [-int(x) for x in re.findall(r"\d+", c["version"])] or [1],
                                          c["where"].lower(), c["path"].lower()))
        row["versions"] = sorted({c["version"] for c in row["copies"] if c["version"]},
                                 key=lambda v: ([int(x) for x in re.findall(r"\d+", v)], v))
        row["places"] = list(dict.fromkeys(c["where"] for c in row["copies"]))
    return sorted(rows.values(), key=lambda r: r["title"].lower())


def facts(row):
    """The small line under its name: 'Music · versions 2.3a, 3.0b'."""
    v = row["versions"]
    text = KIND_NAMES[row["kind"]]
    if v:
        text += (" · version " if len(v) == 1 else " · versions ") + ", ".join(v[:6]) + (" and more" if len(v) > 6 else "")
    return text


def where_text(row):
    """'Work', or 'on 14 disks and Work'."""
    hard = list(dict.fromkeys(c["where"] for c in row["copies"] if c["hard"]))
    disks = len({c["media"] for c in row["copies"] if not c["hard"]})
    bits = ([f"{disks:,} disks" if disks > 1 else next(c["where"] for c in row["copies"] if not c["hard"])] if disks else []) + hard
    return " · ".join(bits[:3]) + (f" +{len(bits) - 3} more" if len(bits) > 3 else "")


# ---------------------------------------------------------------- their Workbench icons

def named_icons(cat, items):
    """Icons that have an application's name, wherever they are (beside a drawer, or in another
    folder than its program): {application: [(media id, path, version, on a hard disk)]}."""
    media = {r["id"]: r["parent_id"] for r in cat.db.execute("SELECT id, parent_id FROM media")}
    out = {}
    for start in sorted({n[:2] for n in _BY_NAME} | {n[0] + sep for n in _BY_NAME for sep in " -_"}):
        for f in cat.db.execute(
                "SELECT media_id, path, name FROM files WHERE name >= ? COLLATE NOCASE AND name < ? COLLATE NOCASE "
                "AND name LIKE '%.info' AND is_dir = 0", (start, start[:-1] + chr(ord(start[-1]) + 1))):
            got = program(f["name"][:-5].strip())
            if got is None or _NOT_IN.search(f["path"]):
                continue
            top = f["media_id"]
            while media.get(top):
                top = media[top]
            if top in items:
                app, path = got[0], f["path"].replace("\\", "/")
                version = got[1] or _version_near(app, *[d for d in reversed(re.split(r"[/:]", path)[:-1]) if d])
                out.setdefault(app.title, []).append((f["media_id"], f["path"], version, items[top][2]))
    return out


def icon_sources(cat, row, named):
    """Where an application's own Workbench icon is: [(rows down to its disk, the .info file)]: beside
    its program, hard disk images first (they have the colourful ones), then any icon with its name.
    Never Deluxe Paint IV's for Deluxe Paint III. named: named_icons. [] when there is none."""
    icons = named.get(row["app"], [])
    beside = {(media, path.replace("\\", "/").lower()): path for media, path, _, _ in icons}
    found = []
    for c in sorted(row["copies"], key=lambda c: (not c["hard"], bool(c["inner"]))):
        path = beside.get((c["media"], c["path"].lower() + ".info"))
        if path is not None:
            found.append((c["media"], path))
    apart = next(a.by_version for a in APPS if a.title == row["app"])
    for wanted in ((row["main"], "") if row["main"] else ("",) if apart else ("", None)):
        found += [(media, path) for media, path, version, hard in sorted(icons, key=lambda n: not n[3])
                  if wanted is None or version.split(".")[0] == wanted]
    return [(pictures.chain_to(cat, media), path) for media, path in list(dict.fromkeys(found))[:TRIES]]


def _tile(img):
    """A classic icon as it looked: on Workbench 1.3's blue or 2.0's grey, with some room round it
    and its tall pixels (640x256 screens) made square. Colourful GlowIcons keep their own edges."""
    if isinstance(img, bytes):                     # an OS4 icon is a PNG already
        return img
    if not img.note.startswith("Workbench"):
        return amigaimg.write_png(img)
    old = img.note == "Workbench 1.3"
    if old or img.width > img.height * 1.6:
        img = amigaimg.scale(img, 1, 2)
    back = bytes((0, 85, 170, 255) if old else (149, 149, 149, 255))
    side = max(img.width, img.height) + 12
    left, top = (side - img.width) // 2, (side - img.height) // 2
    out = bytearray(back * (side * side))
    for y in range(img.height):
        for x in range(img.width):
            i = (y * img.width + x) * 4
            if img.rgba[i + 3]:
                o = ((y + top) * side + x + left) * 4
                out[o:o + 4] = img.rgba[i:i + 4]
    return amigaimg.write_png(amigaimg.Image(side, side, bytes(out), img.planes, img.note))


def icon_path(title, sources):
    """Where its icon is kept once read."""
    key = "|".join(["2", title] + [f"{chain[0]['source']}|{chain[-1]['inner_path']}|{path}" for chain, path in sources[:1]])
    return os.path.join(ICON_DIR, hashlib.sha1(key.encode("utf-8", "replace")).hexdigest()[:20] + ".png")


def read_icons(wanted, done, stop=lambda: False):
    """Read icons: wanted gives (title, icon_sources) pairs; done(title, file or "") after each. A hard
    disk image is opened once for them all."""
    os.makedirs(ICON_DIR, exist_ok=True)
    with contextlib.ExitStack() as stack:
        opened = {}

        def read(chain, path):
            if len(chain) > 1 or chain[0]["kind"] != "hdf":
                return pictures.read_from(chain, path)
            source = chain[0]["source"]
            if source not in opened:
                opened[source] = None              # (an image that can't be opened is tried once)
                opened[source] = stack.enter_context(ags.open_image(source))
            if opened[source] is None:
                raise OSError(source)
            return opened[source](path)

        for title, sources in wanted:
            if stop():
                return
            target, found = icon_path(title, sources), ""
            if os.path.exists(target):
                done(title, target)
                continue
            for chain, path in sources:
                try:
                    img = amigaimg.decode_icon(read(chain, path))
                    if img is None:
                        continue
                    data = _tile(img)
                    with open(target + ".part", "wb") as f:
                        f.write(data)
                    os.replace(target + ".part", target)
                    found = target
                    break
                except Exception:                  # a damaged disk, or one that has moved: the next copy
                    continue
            done(title, found)
