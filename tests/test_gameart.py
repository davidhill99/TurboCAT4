"""Games › By game: box art and screens from the online collection (no network here), and which
disks count as games."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import qt_cleanup  # noqa: F401,E402

from turbocat import gameart, games, pictures      # noqa: E402
from turbocat.catalogue import Catalogue           # noqa: E402

PNG = gameart.PNG + b"\0" * 32


class _Reply:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.data


def index():
    out = {}
    for t in ("Superfrog", "Chaos Engine, The"):
        for f in (gameart.BOX, gameart.TITLE):
            pictures._add(out, pictures.normal(t), f, t + ".png", f"{f}/{t}.png")
            pictures._add(out, "~" + pictures.loose(t), f, t + ".png", f"{f}/{t}.png")
    return out


class ArtTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.opened, self.reply = [], PNG
        for p in (mock.patch.object(gameart, "ART_DIR", self.tmp.name),
                  mock.patch.object(pictures, "online_index", lambda stop=None: index()),
                  mock.patch.object(gameart.urllib.request, "urlopen", self.fake_open)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def fake_open(self, req, timeout=None):
        self.opened.append(req.full_url)
        if isinstance(self.reply, Exception):
            raise self.reply
        return _Reply(self.reply)

    def get(self, wanted):
        got = {}
        ok = gameart.get(wanted, lambda t, k, p: got.__setitem__((t, k), p))
        return ok, got

    def test_a_box_is_fetched_once_and_a_game_without_one_says_so(self):
        want = [("Superfrog", gameart.BOX), ("Superfrog", gameart.SNAP), ("No Such Game", gameart.BOX)]
        ok, got = self.get(want)
        self.assertTrue(ok)
        self.assertTrue(os.path.exists(got["Superfrog", gameart.BOX]))
        self.assertEqual((got["Superfrog", gameart.SNAP], got["No Such Game", gameart.BOX]), ("", ""))
        self.get(want)
        self.assertEqual(len(self.opened), 1)

    def test_no_internet_is_not_remembered_as_no_picture(self):
        self.reply = OSError("offline")
        self.assertEqual(self.get([("Superfrog", gameart.BOX)]), (False, {}))

    def test_something_that_is_not_a_picture_is_not_kept(self):
        self.reply = b"<html>"
        self.assertEqual(self.get([("Superfrog", gameart.BOX)])[1], {("Superfrog", gameart.BOX): ""})
        self.assertEqual(os.listdir(self.tmp.name), [])


class MatchTest(unittest.TestCase):
    """Names as hard disk menus shorten them, against the collection's."""
    HAS = ("King's Quest II - Romancing the Throne", "Magic Pockets (Europe)", "Turrican", "Turrican II - The Final Fight",
           "James Pond II - Codename RoboCod", "Valhalla - Before the War", "Valhalla and the Lord of Infinity",
           "Secret of Monkey Island, The", "Aigle d'Or, L' - Le Retour", "Lotus III - The Ultimate Challenge",
           "Lords of the Realm", "Gobliins 2 - The Prince Buffoon", "Time")

    def box(self, title):
        ix = {}
        for t in self.HAS:
            c = pictures.clean_title(t)
            for key in (pictures.normal(c), "~" + pictures.loose(c)):
                pictures._add(ix, key, gameart.BOX, t + ".png", f"{gameart.BOX}/{t}.png")
        got = gameart.find(ix, title).get(gameart.BOX)
        return got and got.split("/", 1)[1][:-4]

    def test_shortened_and_tagged_names(self):
        for title, want in (("King's Quest II", self.HAS[0]), ("Kings Quest 2 Fr", self.HAS[0]),
                            ("Magic Pockets US", self.HAS[1]), ("Turrican 2 AA", self.HAS[3]),
                            ("James Pond 2 Robocod CD32", self.HAS[4]), ("Secret Of Monkey Isl. De", self.HAS[7]),
                            ("Lords Of The Realm AADe", self.HAS[10]), ("Gobliins 2 It", self.HAS[11])):
            self.assertEqual(self.box(title), want, title)

    def test_rather_none_than_the_wrong_one(self):
        for title in ("Valhalla", "Turrican 3", "Lotus", "Aigle D'Or", "Time Runners 04", "US", "It"):
            self.assertIsNone(self.box(title), title)


class FolderNamesTest(unittest.TestCase):
    def test_run_together_names(self):
        from turbocat import ags
        for name, want in (("SuperfrogDemoCUAmiga", "Superfrog Demo CU Amiga"), ("SuperfrogCD32", "Superfrog CD32"),
                           ("AlienBreed3DDemo", "Alien Breed 3D Demo"), ("Zool2AGA", "Zool 2 AGA"),
                           ("Might&Magic3De", "Might & Magic 3 De"), ("McDonaldLand", "McDonald Land"),
                           ("Pang", "Pang"), ("1943", "1943"), ("R-Type", "R-Type"), ("Has Spaces2", "Has Spaces2")):
            self.assertEqual(ags.spaced(name), want)

    def test_versions_are_one_game_and_each_demo_has_its_own_place(self):
        from turbocat import library

        def entry(title, where):
            return {"title": title, "kind": "WHDLoad", "name": title, "item": None, "where": where,
                    "info": {}, "picture": ""}
        got = library.merge([entry(t, w) for t, w in (
            ("Superfrog CD32", "A"), ("Superfrog", "B"), ("Superfrog Demo The One", "A"),
            ("Superfrog Demo The One", "B"), ("Superfrog Demo CU Amiga", "A"), ("Demo Disk One", "A"))])
        self.assertEqual({g["title"]: len(g["copies"]) for g in got}, {
            "Superfrog": 2, "Superfrog Demo The One": 2, "Superfrog Demo CU Amiga": 1, "Demo Disk One": 1})
        self.assertEqual([library.is_demo(t) for t in ("Superfrog Demo The One", "Superfrog", "Demo Disk One",
                                                       "Demolition")], [True, False, False, False])


class WhatIsAGameTest(unittest.TestCase):
    def classify(self, *disks):
        with tempfile.TemporaryDirectory() as t:
            cat = Catalogue(os.path.join(t, "c.db"))
            for n, path in enumerate(disks, 1):
                cat.add_media({"source": path, "kind": "adf", "status": "ok", "sha1": f"{n:040x}",
                               "boot_kind": games.CUSTOM_BOOT, "files": []}, number=n)
            cat.db.commit()
            with mock.patch.object(games, "_libretro_titles", lambda: {"magicpockets"}):
                found = games.classify(cat)
            out = [r["source"] for r in cat.db.execute("SELECT id, source FROM media ORDER BY number")
                   if r["id"] in found]
            cat.db.close()
            return out

    def test_copy_and_utility_disks_that_start_themselves_are_not_games(self):
        self.assertEqual(self.classify("/a/Super Copy-Disk (19xx)(Free Network).adf",
                                       "/a/CopyDisk 6.1 (1990)(Mighty Druids, The).adf",
                                       "/a/Fighter Utility Disk v2.5 (19xx)(Iron Eagle).adf",
                                       "/a/Directory Opus v4.12CU (1994)(GPSoftware).adf",
                                       "/a/MED_v3.22.adf"), [])
        self.assertEqual(len(self.classify("/a/Disk1.adf")), 1)      # still a likely guess

    def test_a_known_title_is_a_game_whatever_words_are_in_it(self):
        self.assertEqual(len(self.classify("/a/Magic Pockets (1991)(Renegade).adf")), 1)

    def test_a_repaired_copy_is_what_its_original_is(self):
        tag = "[f TurboCAT].adf"
        self.assertEqual(self.classify("/r/Subsoftware CD 088 (1990)(Subsoftware)" + tag), [])
        self.assertEqual(len(self.classify("/a/Superfrog (1993)(Team 17).adf",
                                           "/r/Superfrog (1993)(X)" + tag)), 2)


if __name__ == "__main__":
    unittest.main()
