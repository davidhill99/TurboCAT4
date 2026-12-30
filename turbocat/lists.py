"""Lists of games to see beside your own: which of them you have, and which you don't (Games › By
game, the Show box). A list is only titles; nothing is fetched, and it works with no internet.

BEST_KNOWN is made from Wikidata, whose data is in the public domain (CC0, see
https://www.wikidata.org/wiki/Wikidata:Licensing): the Amiga games with an entry in the Hall of
Light, in order of how many languages of Wikipedia (and its sister sites) have a page about each.
So it says how widely known a game is, on any machine, not how good it is."""
from . import gameart, library, pictures

# Taken on 30 December 2026. The same title given twice there is here once. "A | B": the title,
# then other names the same game goes by on the Amiga.
_BEST_KNOWN = """
Quake
Quake II
Street Fighter II | Street Fighter II: The World Warrior
Mortal Kombat
Arkanoid
SimCity 2000
Bubble Bobble
The Secret of Monkey Island | Monkey Island
Dune II | Dune II: Battle for Arrakis | Dune II: The Battle for Arrakis | Dune II: The Building of a Dynasty
Another World | Out of This World
Monkey Island 2: LeChuck's Revenge
Indiana Jones and the Fate of Atlantis | Indiana Jones Atlantis Adv
Castlevania
Final Fight
Maniac Mansion
SimEarth | SimEarth: The Living Planet
The Lost Vikings
Double Dragon
Lode Runner
Hexen: Beyond Heretic
Battletoads
Super Contra | Super C
Rogue
Worms
Flashback | Flashback: The Quest for Identity
1943: The Battle of Midway
Qix
Paperboy
Populous
Marble Madness
King's Bounty
R-Type
Indiana Jones and the Last Crusade: The Graphic Adventure | Indiana Jones and the Last Crusade: The Adventure | Indiana Jones Last Crus Adv
Dragon's Lair
Out Run
Beneath a Steel Sky
Ghosts 'n Goblins
Altered Beast
Super Street Fighter II: The New Challengers
Teenage Mutant Ninja Turtles | Teenage Mutant Hero Turtles | Teenage Mtnt Hero Turtles | Teenage Mtnt Ninja Turtles
Shinobi
Sid Meier's Pirates! | Pirates!
Archon: The Light and the Dark | Archon
Ninja Gaiden II: The Dark Sword of Chaos
Leisure Suit Larry in the Land of the Lounge Lizards | Leisure Suit Larry | Leisure Suit Larry 1
Dune
Turrican
Ultima IV: Quest of the Avatar
King's Quest I | King's Quest | King's Quest: Quest for the Crown
Prehistorik
Eye of the Beholder
Ikari Warriors
Pac-Land
Bomb Jack
Syndicate
Zaxxon
Gods
Bad Dudes Vs. DragonNinja | Dragon Ninja | Bad Dudes
The Simpsons: Bart vs. the Space Mutants | Bart vs. the Space Mutants
Raiden
Ultima III: Exodus
Curse of Enchantia
Chip's Challenge
Cool Spot
Star Wars
Space Harrier
Renegade
Dungeon Master
King's Quest V | King's Quest V: Absence Makes the Heart Go Yonder
Defender of the Crown
Ghouls 'n Ghosts
Stunts | 4D Sports Driving
Double Dragon 3: The Rosetta Stone
Pipe Mania | Pipe Dream
Rick Dangerous
The Bard's Tale | The Bard's Tale: Tales of the Unknown
The Settlers | Serf City
Joe & Mac | Joe & Mac: Caveman Ninja | Caveman Ninja
Wonder Boy in Monster Land | Super Wonder Boy in Monster Land | Super Wonder Boy
Shadow Dancer
Ultima VI: The False Prophet
Bonanza Bros.
Bionic Commando
Rainbow Islands | Rainbow Islands: The Story of Bubble Bobble 2
Lure of the Temptress
Nebulus | Tower Toppler
Superfrog
Space Ace
Rampage
Desert Strike | Desert Strike: Return to the Gulf
King's Quest VI: Heir Today, Gone Tomorrow
Bonk's Adventure | BC Kid
Wonder Boy
Sensible Soccer | Sensible Soccer: European Champions
SimLife
Laser Squad
Darius | Darius+
Titus the Fox | Titus the Fox: To Marrakech and Back
Test Drive
Space Quest I | Space Quest | Space Quest: The Sarien Encounter
"""


def _read(text):
    return [[n.strip() for n in line.split(" | ")] for line in text.strip().splitlines()]


# key -> (name in the Show box, what it is, its games in order: [title, other names...])
LISTS = {"best-known": ("100 best-known",
                        "The 100 Amiga games written about in the most languages on Wikipedia: well known, "
                        "not always the best. Made from Wikidata, which is in the public domain.",
                        _read(_BEST_KNOWN))}


def _words(title):
    t = pictures.clean_title(title) or title
    return gameart._words(gameart._untagged(t)) or gameart._words(t)


def _joined(words):
    """'Wonderboy' and 'Wonder Boy', 'B.C. Kid' and 'BC Kid' are the same."""
    return "".join(words).replace(".", "")


def match(wanted, games):
    """Which of your games (library.merge) each title of a list is: [game or None], in the list's
    order. A game counts by any of its names, or by a shortened form of just one title in the list
    ('Secret Of Monkey Isl.'); demos don't count, and no sequel is taken for another."""
    names = [[_words(n) for n in entry] for entry in wanted]
    plain = [{pictures.normal(n) for n in entry} for entry in wanted]
    exact = {}
    for n, entry in enumerate(names):
        for words in entry:
            exact.setdefault(_joined(words), n)
    found = {}
    for g in games:
        if library.is_demo(g["title"]) or g["kind"] in ("Demo", "DiskMag", "MusicDisk") or \
                library._HALF.search(g["title"]):
            continue
        words = _words(g["title"])
        n, how = exact.get(_joined(words)), 0
        if n is None:
            near = {k for k, entry in enumerate(names) if any(gameart._short_for(words, w) for w in entry)}
            if len(near) != 1:
                continue
            n, how = near.pop(), 1
        # the title itself, then one with a menu's tags, then a shortened one; then most copies
        rank = (how, pictures.normal(g["title"]) not in plain[n], -len(g["copies"]), len(g["title"]))
        if n not in found or rank < found[n][0]:
            found[n] = (rank, g)
    return [found[n][1] if n in found else None for n in range(len(wanted))]


def rows(key, games):
    """The list as rows for Games › By game: your own games with their number in it, and an entry
    with no copies for each one you don't have."""
    out = []
    for n, (entry, g) in enumerate(zip(LISTS[key][2], match(LISTS[key][2], games)), 1):
        out.append(dict(g, rank=n) if g is not None else {
            "title": entry[0], "kind": "Game", "name": "", "quiet": False, "entry": "", "picture": "",
            "info": {}, "mid": None, "source": "", "where": "", "item": None, "copies": [], "places": [],
            "shot": None, "pic": "", "line": "", "rank": n})
    return out
