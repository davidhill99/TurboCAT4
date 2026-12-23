"""A hard disk can be played from the original, written to (AGS: PFS3 can't start read-only, and a
copy of a 16 GB image fills a small system disk). The choice is remembered for that image."""
import os
import tempfile
import unittest
from unittest import mock

from PySide6.QtWidgets import QApplication

from turbocat import emulator, scanner
from turbocat.catalogue import Catalogue
from pfs3image import build


class WritableHdfTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from turbocat import gui
        self.gui = gui
        self.tmp = tempfile.TemporaryDirectory()
        self.old = emulator.PLAY_DIR
        emulator.PLAY_DIR = os.path.join(self.tmp.name, "play")
        folder = os.path.join(self.tmp.name, "AGS_UAE")
        os.makedirs(folder)
        self.hdf = os.path.join(folder, "Games.hdf")
        with open(self.hdf, "wb") as f:
            f.write(build({"Games": {"readme": b"hello"}}, volume="Games"))
        self.cat = Catalogue(os.path.join(self.tmp.name, "c.db"))
        scanner.scan([folder], self.cat, progress=None)
        self.mid = self.cat.db.execute("SELECT id FROM media WHERE kind='hdf'").fetchone()[0]

    def tearDown(self):
        emulator.PLAY_DIR = self.old
        self.cat.db.close()
        self.tmp.cleanup()

    def dialog(self):
        return self.gui.PlayDialog(None, self.cat, [self.mid], {"winuae": ["winuae"]})

    def test_the_original_can_be_written_to_without_a_copy(self):
        dlg = self.dialog()
        choices = [dlg.hdf_box.itemData(i) for i in range(dlg.hdf_box.count())]
        self.assertIn("rw", choices)
        self.assertNotIn("ro", choices)                     # PFS3 can't start read-only
        dlg.hdf_box.setCurrentIndex(dlg.hdf_box.findData("rw"))
        with mock.patch.object(emulator, "launch") as launch, \
                mock.patch.object(dlg, "_copy_hdf") as copy:
            dlg._start_hdf("winuae", "A1200", "window")
        copy.assert_not_called()
        cfg = launch.call_args[0][0][-1]
        self.assertIn(f"hardfile2=rw,DH0:{self.hdf},", open(cfg).read())
        again = self.dialog()
        self.assertEqual(again.hdf_box.currentData(), "rw")             # offered first next time


if __name__ == "__main__":
    unittest.main()
