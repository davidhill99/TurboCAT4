"""Favourites: starring items and tunes, and TurboView's catalogue carrying them.

Run with:  ~/turbocat-env/bin/python -m unittest discover -s tests
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from turbocat import favourites    # noqa: E402
from turbocat.catalogue import Catalogue  # noqa: E402


class FavouritesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cat = Catalogue(os.path.join(self.tmp.name, "t.db"))

    def tearDown(self):
        self.cat.db.close()
        self.tmp.cleanup()

    def test_star_and_unstar(self):
        a, b = favourites.item_key("sha-a"), favourites.item_key("sha-b")
        favourites.set_favourite(self.cat, {a, b}, True)
        self.assertEqual(favourites.load(self.cat), {a, b})
        favourites.set_favourite(self.cat, {a}, False)
        self.assertEqual(favourites.load(self.cat), {b})

    def test_a_tune_is_known_by_its_item_file_and_place(self):
        row = {"key": "sha-a", "file": "mods/mod.tune", "offset": 0}
        inside = {"key": "sha-a", "file": "intro", "offset": 1234}
        self.assertNotEqual(favourites.tune_key(row), favourites.tune_key(inside))
        favourites.set_favourite(self.cat, {favourites.tune_key(row)}, True)
        self.assertIn(favourites.tune_key(dict(row)), favourites.load(self.cat))

    def test_starring_twice_is_harmless(self):
        k = favourites.item_key("x")
        favourites.set_favourite(self.cat, {k}, True)
        favourites.set_favourite(self.cat, {k}, True)
        self.assertEqual(len(favourites.load(self.cat)), 1)


class PlayerStarTest(unittest.TestCase):
    def test_the_tune_playing_can_be_starred_from_the_player(self):
        from unittest import mock
        import qt_cleanup  # noqa: F401
        from PySide6.QtWidgets import QApplication
        from turbocat import gui
        app = QApplication.instance() or QApplication([])
        gui._pick_theme()
        with tempfile.TemporaryDirectory() as t:
            path = os.path.join(t, "cat.db")
            Catalogue(path).db.close()
            with mock.patch.object(gui.QTimer, "singleShot"):
                w = gui.MainWindow(path)
            if getattr(w, "loader", None) is not None:
                w.loader.wait(5000)
            app.processEvents()
            bar = w.player_bar
            row = {"key": "sha-a", "file": "mod.goremaster", "offset": 0, "title": "goremaster"}
            bar.playlist, bar.index = [row], 0      # as if it were playing (no sound in a test)
            bar.show_star()
            self.assertEqual(bar.fav_btn.text(), "Add to favourites")
            bar.fav_btn.click()
            self.assertIn(favourites.tune_key(row), favourites.load(w.cat))
            self.assertEqual(bar.fav_btn.text(), "Favourite")
            bar.fav_btn.click()
            self.assertNotIn(favourites.tune_key(row), favourites.load(w.cat))
            self.assertEqual(bar.fav_btn.text(), "Add to favourites")
            w.worker = None
            w.cat.db.close()
            w.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
