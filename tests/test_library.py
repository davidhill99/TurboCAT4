"""Games › Games: every game in the collection, inside hard disk images (AGS, AmigaVision) too,
each game once with the places its copies are; and the count of games on a hard disk's row."""
import os
import tempfile
import unittest

from turbocat import library
from turbocat.catalogue import Catalogue


def game(title, kind="Game", name=None, year=""):
    return {"title": title, "kind": kind, "name": name or title, "quiet": False, "entry": "",
            "picture": "", "info": {"released": year} if year else {}}


class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cat = Catalogue(os.path.join(self.tmp.name, "c.db"))
        self.ags = self.hdf("/ssd/WinUAE/AGS_UAE/AGS_Drive.hdf",
                            [game("Lemmings 2: The Tribes", year="1993"), game("Agony"),
                             game("State of the Art", kind="Demo"), game("Mod", kind="Module")])
        self.vision = self.hdf("/ssd/AmigaVision.hdf", [game("Lemmings 2 - The Tribes")])

    def tearDown(self):
        self.cat.db.close()
        self.tmp.cleanup()

    def hdf(self, source, games):
        cur = self.cat.db.execute("INSERT INTO media (source, kind, info) VALUES (?, 'hdf', '{}')", (source,))
        self.cat.set_disk_games(cur.lastrowid, games)
        return cur.lastrowid

    def all(self, loose=()):
        entries = list(loose) + library.hdf_entries(
            self.cat, [(self.ags, "/ssd/WinUAE/AGS_UAE/AGS_Drive.hdf"), (self.vision, "/ssd/AmigaVision.hdf")])
        return library.merge(entries)

    def test_games_inside_hard_disks_are_listed_without_music(self):
        titles = [g["title"] for g in self.all()]
        self.assertEqual(titles, ["Agony", "Lemmings 2: The Tribes", "State of the Art"])

    def test_the_same_game_in_several_places_is_one_row(self):
        loose = library.loose_entry(7, "Lemmings 2 - The Tribes", "/home/d/Floppies/Lemmings 2 (1993)(Psygnosis).zip")
        lem = next(g for g in self.all([loose]) if g["title"].startswith("Lemmings"))
        self.assertEqual(len(lem["copies"]), 3)
        self.assertEqual(lem["copies"][0]["item"], 7)                # the loose copy plays first
        self.assertEqual(lem["places"], ["Floppies", "AGS_Drive", "AmigaVision"])
        self.assertEqual(lem["title"], "Lemmings 2: The Tribes")      # the menu's own title
        self.assertEqual(lem["info"]["released"], "1993")
        self.assertEqual(library.where_text(lem, most=2), "Floppies · AGS_Drive +1 more")

    def test_a_loose_set_and_a_menu_demo_of_the_same_name_are_one_row(self):
        demo = dict(game("9 Fingers", kind="Demo"), picture="AGS2/9Fingers.iff")
        self.hdf("/ssd/Extra.hdf", [demo])
        loose = library.loose_entry(9, "9Fingers", "/home/d/Demos/9Fingers (1993)(Spaceballs)(Disk 1 of 2).adf")
        entries = [loose] + library.hdf_entries(self.cat, [(self.ags, "/a.hdf"), (self.vision, "/v.hdf")] +
                                                [(self.cat.db.execute("SELECT max(id) FROM media").fetchone()[0], "/ssd/Extra.hdf")])
        rows = [g for g in library.merge(entries) if library.match_key(g["title"]) == library.match_key("9 Fingers")]
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0]["copies"]), 2)
        self.assertEqual(rows[0]["kind"], "Demo")
        self.assertEqual(rows[0]["shot"]["picture"], "AGS2/9Fingers.iff")    # the set gets the menu's picture

    def test_match_key_ignores_punctuation_the_and_versions(self):
        self.assertEqual(library.match_key("Lemmings 2: The Tribes"), library.match_key("Lemmings 2 - The Tribes v1.1"))
        self.assertNotEqual(library.match_key("Lemmings"), library.match_key("Lemmings 2"))

    def test_counts_of_games_per_hard_disk(self):
        self.assertEqual(library.counts(self.cat, [self.ags, self.vision, 99]), {self.ags: 3, self.vision: 1})

    def test_what_the_row_says_under_the_name(self):
        g = {"kind": "Game", "info": {"released": "1992-05", "developer": "Art & Magic", "players": "2",
                                      "hardware": "OCS"}, "line": ""}
        self.assertEqual(library.facts(g), "1992 · Art & Magic · 2 players · OCS")
        loose = {"kind": "Game", "info": {}, "line": "Set of 4 disks · 1993 · Team 17"}
        self.assertEqual(library.facts(loose), "Set of 4 disks · 1993 · Team 17")

    def test_menu_screenshots_are_read_once_and_kept(self):
        from pfs3image import build
        from test_hdf_music_favs import tree
        hdf = os.path.join(self.tmp.name, "AGS_Drive.hdf")
        with open(hdf, "wb") as f:
            f.write(build(tree(), volume="AGS"))
        old, library.SHOT_DIR = library.SHOT_DIR, os.path.join(self.tmp.name, "shots")
        try:
            pic = "AGS2/[ All Games - By Title ].ags/A.ags/Agony.iff"      # (a bare partition: no drive)
            got = []
            library.shots([(hdf, pic), (hdf, "nothing.iff")], done=lambda *a: got.append(a))
            self.assertTrue(os.path.exists(got[0][2]))
            self.assertEqual(got[0][2], library.shot_path(hdf, pic))
            self.assertIsNone(got[1][2])
        finally:
            library.SHOT_DIR = old


if __name__ == "__main__":
    unittest.main()
