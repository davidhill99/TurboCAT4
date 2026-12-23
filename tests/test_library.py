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

    def test_match_key_ignores_punctuation_the_and_versions(self):
        self.assertEqual(library.match_key("Lemmings 2: The Tribes"), library.match_key("Lemmings 2 - The Tribes v1.1"))
        self.assertNotEqual(library.match_key("Lemmings"), library.match_key("Lemmings 2"))

    def test_counts_of_games_per_hard_disk(self):
        self.assertEqual(library.counts(self.cat, [self.ags, self.vision, 99]), {self.ags: 3, self.vision: 1})


if __name__ == "__main__":
    unittest.main()
