"""A hard disk image with very many files: choosing it must not stop the window, its file list is
made a folder at a time, and the panel never grows wider than its space. Also the player's rewind,
fast forward and click-to-jump."""
import os
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from turbocat import explain, gui, music
from turbocat.catalogue import Catalogue

app = QApplication.instance() or QApplication([])


def add_disk(cat, source, files, kind="hdf", parent=None, inner=""):
    cur = cat.db.execute(
        "INSERT INTO media (parent_id, source, inner_path, kind, size, status, file_count) "
        "VALUES (?,?,?,?,?,?,?)", (parent, source, inner, kind, 1, "ok",
                                   sum(1 for f in files if not f[2])))
    mid = cur.lastrowid
    cat.db.executemany(
        "INSERT INTO files (media_id, path, name, size, date, is_dir, sha1) VALUES (?,?,?,?,?,?,?)",
        [(mid, p, p.rsplit("/", 1)[-1], size, "2024-01-02 10:00", d, None if d else "x")
         for p, size, d in files])
    cat.db.commit()
    return mid


class BigDiskTreeTest(unittest.TestCase):
    def setUp(self):
        gui._pick_theme()
        self.tmp = tempfile.TemporaryDirectory()
        self.cat = Catalogue(os.path.join(self.tmp.name, "cat.db"))
        self.panel = gui.DetailsPanel(self.cat, lambda n: None)

    def tearDown(self):
        for r in list(self.panel._tree_readers):
            r.wait(10000)
        self.cat.db.close()
        self.tmp.cleanup()

    def rows(self, parent=None):
        if parent is None:
            t = self.panel.tree
            return [t.topLevelItem(i) for i in range(t.topLevelItemCount())]
        return [parent.child(i) for i in range(parent.childCount())]

    def test_folders_are_filled_when_opened(self):
        files = [("Games", 0, 1), ("Games/Lemmings", 0, 1), ("Games/Lemmings/Lemmings", 100, 0),
                 ("Games/Lemmings/Lemmings.info", 20, 0), ("Games/Zool/Zool", 300, 0),
                 ("Startup-Sequence", 5, 0)]
        mid = add_disk(self.cat, "/x/small.hdf", files)
        total = self.panel._fill_tree(self.cat.media_by_id(mid), [])
        self.assertEqual(total, 6)
        top = self.rows()
        self.assertEqual([r.text(0) for r in top], ["Games/", "Startup-Sequence"])
        games = top[0]
        self.assertEqual(games.childCount(), 0)            # not made until opened
        self.panel.tree.expandItem(games)
        self.assertEqual([r.text(0) for r in self.rows(games)], ["Lemmings/", "Zool/"])
        zool = self.rows(games)[1]                          # a folder with no row of its own
        self.panel.tree.expandItem(zool)
        self.assertEqual([(r.text(0), r.text(1)) for r in self.rows(zool)], [("Zool", "300")])

    def test_short_list_is_shown_whole(self):
        mid = add_disk(self.cat, "/x/tiny.adf", [("c", 0, 1), ("c/Dir", 50, 0)], kind="adf")
        self.panel._fill_tree(self.cat.media_by_id(mid), [])
        self.panel._expand_all_rows()
        c = self.rows()[0]
        self.assertTrue(c.isExpanded())
        self.assertEqual([r.text(0) for r in self.rows(c)], ["Dir"])

    def test_many_files_are_read_in_the_background(self):
        files = [(f"Dir{i // 1000}/File{i}", i, 0) for i in range(gui.DetailsPanel.BIG_TREE + 500)]
        mid = add_disk(self.cat, "/x/big.hdf", files)
        inner = add_disk(self.cat, "/x/big.hdf", [("Inside", 7, 0)], kind="lha", parent=mid,
                         inner="Dir0/Game.lha")
        m, kids = self.cat.media_by_id(mid), [self.cat.media_by_id(inner)]
        self.panel.item_id = mid
        t = time.time()
        self.panel._fill_tree(m, kids)
        self.assertLess(time.time() - t, 1.0)               # nothing read yet
        self.assertTrue(self.rows()[0].text(0).startswith("Reading the list of 20,501 files"))
        t = time.time()
        while self.panel._tree_job and time.time() - t < 30:
            app.processEvents()
            time.sleep(0.01)
        names = [r.text(0) for r in self.rows()]
        self.assertEqual(len(names), 22)                    # 21 folders and the archive
        self.assertIn("Dir0/", names)
        self.assertTrue(names[-1].startswith("Dir0/Game.lha"))
        self.panel.tree.expandItem(self.rows()[-1])
        self.assertEqual([r.text(0) for r in self.rows(self.rows()[-1])], ["Inside"])

    def test_list_for_an_item_no_longer_shown_is_dropped(self):
        files = [(f"F{i}", 1, 0) for i in range(gui.DetailsPanel.BIG_TREE + 1)]
        mid = add_disk(self.cat, "/x/big.hdf", files)
        self.panel.item_id = mid
        self.panel._fill_tree(self.cat.media_by_id(mid), [])
        self.panel.item_id = 999                            # another item was chosen meanwhile
        reader = next(iter(self.panel._tree_readers))
        t = time.time()
        while self.panel._tree_readers and time.time() - t < 30:
            app.processEvents()
            time.sleep(0.01)
        reader.wait(10000)
        app.processEvents()
        self.assertTrue(self.rows()[0].text(0).startswith("Reading"))

    def test_long_headings_wrap(self):
        self.panel.games_label.setText("GAMES AND DEMOS ON THIS DISK · 4,597 · DOUBLE-CLICK TO PLAY")
        self.assertLess(self.panel.games_label.minimumSizeHint().width(), 300)


class FoundElsewhereTest(unittest.TestCase):
    def test_sizes_looked_up_together(self):
        with tempfile.TemporaryDirectory() as tmp:
            cat = Catalogue(os.path.join(tmp, "cat.db"))
            bad = add_disk(cat, "/x/bad.adf", [("c/Dir", 50, 0), ("c/List", 60, 0)], kind="adf")
            good = add_disk(cat, "/x/good.adf", [("C/Dir", 50, 0)], kind="adf")
            cat.db.execute("UPDATE media SET number=7 WHERE id=?", (good,))
            cat.db.commit()
            self.assertEqual(explain.found_elsewhere(cat, ["c/Dir", "c/List", "c/Gone"], [bad]),
                             {"c/Dir": [7]})
            cat.db.close()

    def test_common_files_on_many_disks_are_quick(self):
        """A damaged pack whose files are on thousands of other disks (common tools): choosing it
        took minutes when every copy was followed up its containers one query at a time."""
        with tempfile.TemporaryDirectory() as tmp:
            cat = Catalogue(os.path.join(tmp, "cat.db"))
            names = [f"Tool{i}" for i in range(200)]
            bad = add_disk(cat, "/x/pack.zip", [(n, 1000 + i, 0) for i, n in enumerate(names)], kind="zip")
            for d in range(1500):
                top = add_disk(cat, f"/x/d{d}.zip", [], kind="zip")
                cat.db.execute("UPDATE media SET number=? WHERE id=?", (d + 1, top))
                add_disk(cat, f"/x/d{d}.zip", [(f"c/{n}", 1000 + i, 0) for i, n in enumerate(names)],
                         kind="adf", parent=top, inner="a.adf")
            cat.db.commit()
            t = time.time()
            found = explain.found_elsewhere(cat, names, [bad])
            self.assertLess(time.time() - t, 2.0)
            self.assertEqual(set(found), set(names))
            self.assertTrue(all(0 < len(v) <= explain.FOUND_LIMIT for v in found.values()))
            cat.db.close()


class FakeSink:
    def __init__(self):
        self.us = 0

    def processedUSecs(self):
        return self.us


class FakeModule:
    mod = 1
    duration = 120.0

    def __init__(self):
        self.at = None

    def seek(self, s):
        self.at = s
        return s


class SeekTest(unittest.TestCase):
    def setUp(self):
        self.p = gui.ModulePlayer()
        self.p.sink, self.p.module, self.p.state = FakeSink(), FakeModule(), "playing"
        self.p._base, self.p._at = 0.0, 0

    def tearDown(self):
        self.p.sink = self.p.module = None

    def test_jumps_and_position(self):
        self.p.sink.us = 30_000_000                     # 30 s played
        self.assertAlmostEqual(self.p.position(), 30.0)
        self.p.seek(self.p.position() + 10)             # fast forward
        self.assertEqual(self.p.module.at, 40.0)
        self.p.sink.us += 2_000_000
        self.assertAlmostEqual(self.p.position(), 42.0)
        self.p.seek(self.p.position() - 100)            # rewind past the start
        self.assertEqual(self.p.module.at, 0.0)
        self.p.seek(500)                                # past the end: just before it
        self.assertEqual(self.p.module.at, 119.5)

    def test_bar_click_and_buttons(self):
        bar = gui.PlayerBar.__new__(gui.PlayerBar)
        gui.QFrame.__init__(bar)
        bar.player, bar.duration = self.p, 120.0
        bar.time, bar.bar = gui.QLabel(), gui.SeekBar()
        bar.bar.setRange(0, 1000)
        bar.seek_to(60)
        self.assertEqual(self.p.module.at, 60.0)
        self.assertEqual(bar.bar.value(), 500)
        bar.jump(-gui.PlayerBar.JUMP)
        self.assertEqual(self.p.module.at, 50.0)
        self.p.state = "stopped"                        # the tune has ended: nothing to move
        bar.seek_to(10)
        self.assertEqual(self.p.module.at, 50.0)


@unittest.skipUnless(music.available()[0], "libopenmpt is not installed")
class ModuleSeekTest(unittest.TestCase):
    def test_libopenmpt_seek(self):
        # A silent four-channel ProTracker module: 8 patterns of 64 rows, about 10 seconds.
        head = b"silence".ljust(20, b"\0") + b"\0" * (31 * 30) + bytes([8, 127]) \
            + bytes(range(8)).ljust(128, b"\0") + b"M.K."
        mod = music.Module(head + b"\0" * (1024 * 8))
        try:
            self.assertGreater(mod.duration, 5)
            self.assertAlmostEqual(mod.seek(4.0), 4.0, delta=0.5)
        finally:
            mod.close()


if __name__ == "__main__":
    unittest.main()
