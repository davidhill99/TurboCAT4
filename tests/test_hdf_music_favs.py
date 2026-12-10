"""A hard disk with an AGS2 menu (AmigaVision): its logo, its music modules, and starring one of
its games."""
import os
import struct
import tempfile
import unittest
from unittest import mock

import qt_cleanup  # noqa: F401
from turbocat import ags, favourites, pictures, scanner, turboview
from turbocat.catalogue import Catalogue
from pfs3image import build
from test_ags import menu_tree


def module(title=b"Tune one"):
    return title.ljust(1080, b"\0") + b"M.K." + bytes(2048)


def iff(w, h):
    chunk = lambda tag, b: tag + struct.pack(">I", len(b)) + b + b"\0" * (len(b) % 2)
    body = (chunk(b"BMHD", struct.pack(">HHhhBBBBHBBhh", w, h, 0, 0, 1, 0, 0, 0, 0, 10, 11, w, h))
            + chunk(b"CMAP", bytes([0, 0, 90, 255, 255, 255])) + chunk(b"BODY", b"\xf0" * (w // 8 * h)))
    return b"FORM" + struct.pack(">I", len(body) + 4) + b"ILBM" + body


def tree():
    t = menu_tree()
    t["AGS2"]["About.iff"] = iff(320, 128)
    t["AGS2"]["[ All Games - By Title ].ags"]["A.ags"]["Agony.iff"] = iff(320, 128)
    t["Music"] = {"mod.one": module(), "song.ahx": b"THX\0" + bytes(900), "mod.nothing": b"x" * 700}
    return t


class HdfMusicTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = self.tmp.name
        self.old, pictures.PIC_DIR = pictures.PIC_DIR, os.path.join(self.t, "pics")
        self.hdf = os.path.join(self.t, "Vision.hdf")
        self.write(tree())
        self.db = os.path.join(self.t, "c.db")
        self.cat = Catalogue(self.db)
        scanner.scan([self.t], self.cat, progress=None)
        pictures.build(self.cat)
        self.mid = self.cat.db.execute("SELECT id FROM media WHERE kind='hdf'").fetchone()[0]

    def tearDown(self):
        pictures.PIC_DIR = self.old
        self.cat.db.close()
        self.tmp.cleanup()

    def write(self, t):
        with open(self.hdf, "wb") as f:
            f.write(build(t, volume="Amiga"))

    def rows(self):
        return self.cat.db.execute("SELECT * FROM music ORDER BY file").fetchall()

    def star(self, title):
        g = next(x for x in self.cat.disk_games(self.mid) + ags.whd_folders(self.cat, self.mid)
                 if x["title"] == title)
        favourites.set_favourite(self.cat, {favourites.game_key(self.hdf, g)}, True)

    def test_its_logo_and_its_tunes(self):
        th = self.cat.db.execute("SELECT * FROM thumbs").fetchone()
        self.assertEqual((th["pic_w"], th["pic_h"]), (320, 72))          # without the list of controls
        self.assertTrue(th["pic_from"].endswith("AGS2/About.iff"))
        self.assertEqual([(r["fmt"], r["title"]) for r in self.rows()],
                         [("ProTracker", "Tune one"), ("AHX", "")])
        with mock.patch.object(pictures, "_container_data", side_effect=AssertionError("read it whole")):
            self.assertEqual(pictures.module_data(self.cat, self.rows()[0]), module())
            pictures.measure_music(self.cat)

    def test_favourites_stay_when_an_emulator_has_written_to_it(self):
        pictures.measure_music(self.cat)
        self.cat.db.execute("UPDATE music SET duration=99 WHERE file LIKE '%mod.one'")
        old = self.rows()[0]
        favourites.set_favourite(self.cat, {favourites.tune_key(old), favourites.item_key(old["key"])}, True)
        self.star("Agony")
        changed = tree()
        changed["Saved"] = {"game": b"saved"}
        self.write(changed)
        os.utime(self.hdf, (1e9, 1e9))
        scanner.scan([self.t], self.cat, progress=None)
        pictures.build(self.cat)
        new = self.rows()
        self.assertEqual(len(new), 2)                                    # the old ones have gone
        self.assertNotEqual(new[0]["key"], old["key"])
        self.assertEqual(new[0]["duration"], 99)                         # not worked out again
        starred = favourites.load(self.cat)
        self.assertIn(favourites.tune_key(new[0]), starred)
        self.assertIn(favourites.item_key(new[0]["key"]), starred)
        self.assertNotIn(favourites.tune_key(old), starred)
        self.assertEqual([g["title"] for g in ags.favourite_games(self.cat)], ["Agony"])

    def test_turboview_isnt_given_a_hard_disks_tunes(self):
        from turbocat import gui
        out = os.path.join(self.t, "tv")
        turboview.export(self.cat, gui.load_items(self.cat), out)
        with open(os.path.join(out, "TurboCAT.mus"), encoding="latin-1") as f:
            self.assertNotIn("Tune one", f.read())

    def window(self):
        from PySide6.QtWidgets import QApplication
        from turbocat import gui
        self.app = QApplication.instance() or QApplication([])
        gui._pick_theme()
        pictures.measure_music(self.cat)
        with mock.patch.object(gui.QTimer, "singleShot"):
            w = gui.MainWindow(self.db)
        if getattr(w, "loader", None) is not None:
            w.loader.wait(5000)
        w._update_turboview = w.find_pictures = lambda *a: None
        self.app.processEvents()
        return w

    def close(self, w):
        w.tv_timer.stop()
        w.worker = None
        w.cat.db.close()
        w.deleteLater()
        self.app.processEvents()

    def test_the_list_of_games(self):
        w = self.window()
        d = w.details
        d.show_item(next(i for i in w.all_items if i.type == "HDF"))
        kinds = [d.games_kind.itemData(i) for i in range(d.games_kind.count())]
        self.assertEqual(kinds, ["", "Game", "DiskMag", "Module", "WHDLoad"])
        titles = lambda: [d.games_proxy.index(i, 0).data() for i in range(d.games_proxy.rowCount())]
        d.games_kind.setCurrentIndex(kinds.index("Module"))
        self.assertEqual(sorted(titles()), ["Tune one", "song.ahx"])
        with mock.patch.object(w.player_bar, "play") as play:
            for i in range(2):
                d._play_game(d.games_proxy.index(i, 0))
        self.assertEqual([r["title"] for r in play.call_args[0][0]], ["Tune one"])
        self.assertEqual(play.call_count, 1)                             # AHX can't be played
        d.games_filter.setText("Tune one")
        d.games.setCurrentIndex(d.games_proxy.index(0, 0))
        d.star_game()
        self.assertIn(favourites.tune_key(self.rows()[0]), favourites.load(w.cat))
        d.games_filter.clear()
        d.games_kind.setCurrentIndex(0)
        d.games_filter.setText("Agony")
        d.games.setCurrentIndex(d.games_proxy.index(0, 0))
        d._read_game_picture()
        self.assertFalse(d.game_picture.isHidden())
        d.star_game()
        d.games_filter.clear()
        d.games_favs.setChecked(True)
        self.assertEqual(titles(), ["Agony", "Tune one"])
        d.star_game(d.games_proxy.index(0, 0).data(d_role()))
        self.assertEqual(titles(), ["Tune one"])
        self.close(w)

    def test_favourites_lists_the_games(self):
        self.star("Agony")
        self.star("Mappy")
        w = self.window()
        w.filter = "favs"
        w.run_search()                                                   # no disks are: the games show
        self.assertIs(w.stack.currentWidget(), w.fav_view)
        self.assertEqual([w.fav_proxy.index(i, 0).data() for i in range(w.fav_proxy.rowCount())],
                         ["Agony", "Mappy"])
        self.assertTrue(w.chips["favs"][0].text().endswith("2"))
        with mock.patch.object(w, "play_in_emulator") as play:
            w.play_selected()
        self.assertEqual(play.call_args[0][0], [self.mid])
        self.assertEqual(play.call_args[1]["game"]["title"], "Agony")
        w.toggle_favourite()
        self.assertEqual([g["title"] for g in w.fav_games], ["Mappy"])
        self.close(w)

    def test_tunes_leaves_hard_disks_out_until_chosen(self):
        w = self.window()
        w.filter = "music"
        w.set_tune_view(True)
        self.assertFalse(w.tunes_from.isHidden())
        self.assertEqual(w.tune_model.rows, [])
        w.tunes_from.setCurrentIndex(2)
        self.assertEqual(len(w.tune_model.rows), 2)
        w.tunes_table.sortByColumn(0, gui_order())
        self.assertEqual([w.tune_proxy.index(i, 0).data() for i in range(2)], ["Tune one", "song.ahx"])
        self.close(w)


def d_role():
    from PySide6.QtCore import Qt
    return Qt.ItemDataRole.UserRole


def gui_order():
    from PySide6.QtCore import Qt
    return Qt.SortOrder.DescendingOrder


if __name__ == "__main__":
    unittest.main()
