"""A hard disk of many disks isn't named after one disk found inside it (AmigaVision showed as
"242"), and an item whose file has gone says so, and goes when it is rechecked."""
import os
import tempfile
import types
import unittest

from turbocat import identify, scanner
from turbocat.catalogue import Catalogue
from pfs3image import build


def row(kind, sha, info="{}"):
    return {"kind": kind, "sha1": sha, "info": info}


class NamesTest(unittest.TestCase):
    def test_only_archives_take_a_name_from_inside(self):
        lst = types.SimpleNamespace(kind="dat", title="Demos", by_sha1={"b" * 40: "242 (1993)(Virtual Dreams).adf"})
        got = identify.identify({1: [row("hdf", "a" * 40), row("adf", "b" * 40)],
                                 2: [row("folder", "c" * 40, '{"whd_games": 30}'), row("adf", "b" * 40)],
                                 3: [row("lha", "d" * 40), row("adf", "b" * 40)]}, [lst])
        self.assertEqual(list(got), [3])                       # the archive, not the hard disk or collection
        got = identify.identify({1: [row("hdf", "b" * 40)]}, [lst])
        self.assertIn(1, got)                                  # a hard disk known for itself still is


class GoneTest(unittest.TestCase):
    def test_recheck_takes_out_a_file_whose_folder_was_renamed(self):
        with tempfile.TemporaryDirectory() as t:
            old = os.path.join(t, "Harddrives")
            os.makedirs(old)
            with open(os.path.join(old, "Work.hdf"), "wb") as f:
                f.write(build({"C": {"Dir": b"\0" * 40}}, volume="Work"))
            cat = Catalogue(os.path.join(t, "c.db"))
            cat.add_scan_roots([t])
            scanner.scan([t], cat, progress=None)
            # only the letter case changed, where the folder names mind it (Linux); Windows and
            # macOS see that as the same folder, so there it gets another name
            new = "HardDrives" if not os.path.exists(os.path.join(t, "HARDDRIVES")) else "Drives"
            os.rename(old, os.path.join(t, new))
            src = os.path.join(old, "Work.hdf")
            mid = cat.db.execute("SELECT id FROM media WHERE source=?", (src,)).fetchone()[0]

            import qt_cleanup  # noqa: F401
            from PySide6.QtWidgets import QApplication
            from turbocat import gui
            app = QApplication.instance() or QApplication([])
            gui._pick_theme()
            panel = gui.DetailsPanel(cat, lambda n: None)
            panel.show_item(next(i for i in gui.load_items(cat) if i.id == mid))
            heads = [w.findChildren(gui.QLabel)[1].text() for _, _, w in panel.note_list]
            self.assertTrue(any("isn't there any more" in h for h in heads), heads)
            panel.deleteLater()
            app.processEvents()

            summary = scanner.recheck([src], cat, progress=None)
            self.assertEqual([s for _, s in summary["removed"]], [src])
            self.assertIsNone(cat.db.execute("SELECT id FROM media WHERE source=?", (src,)).fetchone())
            cat.db.close()


class NumberSearchTest(unittest.TestCase):
    def test_an_item_is_found_by_its_number(self):
        from unittest import mock
        import qt_cleanup  # noqa: F401
        from PySide6.QtWidgets import QApplication
        from turbocat import gui
        app = QApplication.instance() or QApplication([])
        gui._pick_theme()
        with tempfile.TemporaryDirectory() as t:
            path = os.path.join(t, "cat.db")
            cat = Catalogue(path)
            for n, name in ((7, "Agony.adf"), (42, "Zool.adf")):
                cat.add_media({"source": f"/games/{name}", "kind": "adf", "status": "ok", "sha1": str(n) * 40,
                               "volume": name[:-4], "files": []}, number=n)
            cat.commit()
            cat.db.close()
            with mock.patch.object(gui.QTimer, "singleShot"):
                w = gui.MainWindow(path)
            if getattr(w, "loader", None) is not None:
                w.loader.wait(5000)
            app.processEvents()
            for text in ("42", "#42", "#0042"):
                w.search.edit.setText(text)
                w.run_search()
                self.assertEqual([it.number for it in w.model_pool], [42], text)
                self.assertEqual(w.model_pool[0].found, "item #0042")
            w.search.edit.setText("zool")
            w.run_search()
            self.assertEqual([it.number for it in w.model_pool], [42])
            w.worker = None
            w.cat.db.close()
            w.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
