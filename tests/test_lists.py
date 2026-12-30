"""Lists of games (the 100 best-known) beside your own: which you have, and which you don't."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from turbocat import library, lists      # noqa: E402

WANTED = lists.LISTS["best-known"][2]


def games(*titles, kind="WHDLoad"):
    return library.merge([{"title": t, "kind": kind, "name": t, "quiet": False, "entry": "", "picture": "",
                           "info": {}, "mid": 1, "source": "/x/Games.hdf", "where": "Games", "item": None}
                          for t in titles])


def have(*titles, **k):
    return {w[0]: g["title"] for w, g in zip(WANTED, lists.match(WANTED, games(*titles, **k))) if g}


class Lists(unittest.TestCase):
    def test_a_hundred_different_games(self):
        self.assertEqual(len(WANTED), 100)
        by = {}
        for n, entry in enumerate(WANTED):
            for name in entry:
                self.assertEqual(by.setdefault(lists._joined(lists._words(name)), n), n, name)
        self.assertNotIn("", by)

    def test_found_by_other_names_and_short_ones(self):
        for title, want in (("Secret Of Monkey Isl. Es", "The Secret of Monkey Island"),
                            ("Dune 2", "Dune II"), ("Wonderboy", "Wonder Boy"),
                            ("B.C. Kid", "Bonk's Adventure"), ("Pipe Dream NTSC", "Pipe Mania"),
                            ("Lost Vikings, The CD32", "The Lost Vikings"),
                            ("Kings Quest 6", "King's Quest VI: Heir Today, Gone Tomorrow")):
            self.assertEqual(have(title), {want: title})

    def test_no_sequel_demo_or_namesake(self):
        for title in ("Turrican 2", "Rick Dangerous 2", "Rick Dangerous 2.5", "SimCity", "Superfrog Demo",
                      "StarQuake", "Star Wars Return of the Jedi", "Out Run Europa", "Sensible World Of Soccer",
                      "Archon 2", "King's Quest 2", "Super Cars", "Indiana Jones"):
            self.assertEqual(have(title), {}, title)

    def test_the_plain_version_is_preferred(self):
        self.assertEqual(have("Superfrog CD32", "Superfrog"), {"Superfrog": "Superfrog"})

    def test_rows_in_order_with_the_missing_ones(self):
        rows = lists.rows("best-known", games("Superfrog", "Worms"))
        self.assertEqual([g["rank"] for g in rows], list(range(1, 101)))
        self.assertEqual([g["title"] for g in rows if g["copies"]], ["Worms", "Superfrog"])
        self.assertEqual(rows[0]["title"], "Quake")
        self.assertEqual(library.facts(rows[0]), "")

    def test_2000_is_part_of_a_title(self):
        self.assertEqual(have("SimCity 2000"), {"SimCity 2000": "SimCity 2000"})
        self.assertEqual(len(games("Gunship", "Gunship 2000")), 2)
        self.assertEqual(len(games("Rick Dangerous", "Rick Dangerous 2.5")), 2)


if __name__ == "__main__":
    unittest.main()
