"""Disk › Name this disk…: a name for one of your own disks, kept by its contents, shown in the
list, and the file renamed too if you like."""
import os
import tempfile
import unittest
from unittest import mock

from PySide6.QtWidgets import QApplication

from turbocat import ownnames, scanner
from turbocat.catalogue import Catalogue


class OwnNamesTest(unittest.TestCase):
    def test_names_in_the_tosec_style_and_back(self):
        self.assertEqual(ownnames.full_name("My Demos", "1992", "David Hill"), "My Demos (1992)(David Hill)")
        self.assertEqual(ownnames.full_name("Paint", by="Me"), "Paint (19xx)(Me)")
        self.assertEqual(ownnames.full_name("Saves", disk="Disk 2 of 3"), "Saves (Disk 2 of 3)")
        self.assertEqual(ownnames.full_name("  ( )  "), "")
        self.assertEqual(ownnames.split("My Demos (1992)(David Hill)(Disk 1 of 2)"),
                         ("My Demos", "1992", "David Hill", "Disk 1 of 2"))
        self.assertEqual(ownnames.split("Paint (19xx)(Me)"), ("Paint", "", "Me", ""))
        # os.path.join, not "/": Windows joins the folder and the name with a backslash
        self.assertEqual(ownnames.new_path(os.path.join("a", "Disk1.adf"), "My Demos (1992)(Me)"),
                         os.path.join("a", "My Demos (1992)(Me).adf"))

    def test_naming_a_disk_shows_it_and_renames_the_file(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication.instance() or QApplication([])
        from turbocat import gui
        from test_replace import disk, write, quiet
        with tempfile.TemporaryDirectory() as t:
            folder = os.path.join(t, "Mine")
            write(folder, "Disk1.adf", disk(31))
            cat = Catalogue(os.path.join(t, "c.db"))
            scanner.scan([folder], cat, progress=quiet)
            it = next(i for i in gui.load_items(cat) if i.file == "Disk1.adf")
            with mock.patch.object(gui.RenameDialog, "LOG", os.path.join(t, "renames.csv")):
                dlg = gui.NameDialog(None, it)
                dlg.title_box.setText("My Demos")
                dlg.year_box.setText("1992")
                dlg.by_box.setText("David Hill")
                msg = dlg.apply(cat)
            self.assertIn("file renamed", msg)
            self.assertTrue(os.path.exists(os.path.join(folder, "My Demos (1992)(David Hill).adf")))
            again = next(i for i in gui.load_items(cat) if i.id == it.id)
            self.assertEqual(again.tosec_name, "My Demos (1992)(David Hill)")
            self.assertEqual(gui._title_line(again), "My Demos")
            # rescanned after the move, the name stays: it goes by the disk's contents
            scanner.scan([folder], cat, progress=quiet)
            names = [i.tosec_name for i in gui.load_items(cat)]
            self.assertIn("My Demos (1992)(David Hill)", names)
            cat.db.close()


if __name__ == "__main__":
    unittest.main()
