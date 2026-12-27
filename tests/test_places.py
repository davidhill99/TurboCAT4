"""Where I keep it (the real disk's place) and Show in folder with the file picked out."""
import csv
import os
import tempfile
import unittest
from unittest import mock

from PySide6.QtWidgets import QApplication

from turbocat import cli, paths, places, reveal, scanner, turboview
from turbocat.catalogue import Catalogue


class PlacesTest(unittest.TestCase):
    def test_a_search_for_a_place(self):
        self.assertTrue(places.found("box 3", "Box 3, no. 12"))
        self.assertTrue(places.found("Box3", "Box 3, no. 12"))
        self.assertTrue(places.found("lemmings box 3", "Box 3", "Lemmings (1991).adf"))
        self.assertTrue(places.found("att", "Attic"))
        self.assertFalse(places.found("box 3", "Box 13"))
        self.assertFalse(places.found("box 1", "Box 13"))
        self.assertFalse(places.found("lemmings", "Box 3", "Lemmings (1991).adf"))   # not about the place
        self.assertFalse(places.found("box 3", ""))
        self.assertFalse(places.found("", "Box 3"))

    def test_kept_found_exported_and_forgotten(self):
        app = QApplication.instance() or QApplication([])
        from turbocat import gui
        from test_replace import disk, write, quiet
        with tempfile.TemporaryDirectory() as t:
            folder = os.path.join(t, "Mine")
            write(folder, "One.adf", disk(41))
            write(folder, "Two.adf", disk(42))
            write(folder, "Three.adf", disk(43))
            cat = Catalogue(os.path.join(t, "c.db"))
            scanner.scan([folder], cat, progress=quiet)
            items = {i.file: i for i in gui.load_items(cat)}
            dlg = gui.PlaceDialog(None, [items["One.adf"], items["Two.adf"]])
            self.assertFalse(dlg.ok.isEnabled())
            dlg.box.setEditText("  Box 3,   no. 12 ")
            self.assertTrue(dlg.ok.isEnabled())
            self.assertEqual(dlg.apply(cat), "2 disks kept: Box 3, no. 12")

            # moved and rescanned, it stays with the disk
            os.rename(os.path.join(folder, "One.adf"), os.path.join(folder, "Moved.adf"))
            scanner.scan([folder], cat, progress=quiet)
            items = {i.file: i for i in gui.load_items(cat)}
            self.assertEqual(items["Moved.adf"].place, "Box 3, no. 12")
            self.assertEqual(items["Three.adf"].place, "")
            self.assertIn("Kept: Box 3, no. 12", gui._type_line(items["Moved.adf"]))

            # TurboView's list and the spreadsheet have it
            turboview.export(cat, list(items.values()), os.path.join(t, "tv"))
            with open(os.path.join(t, "tv", "TurboCAT.cat"), encoding="latin-1") as f:
                lines = [x for x in f if "Moved.adf" in x or "Three.adf" in x]
            self.assertEqual(["[Box 3, no. 12]" in x for x in sorted(lines, key=lambda x: "Three" in x)],
                             [True, False])
            out = os.path.join(t, "disks.csv")
            with mock.patch("builtins.print"):
                cli.cmd_export(cat, mock.Mock(what="disks", file=out))
            with open(out, encoding="utf-8", newline="") as f:
                rows = {r["Image file"]: r["Where I keep it"] for r in csv.DictReader(f)}
            self.assertEqual(rows["Moved.adf"], "Box 3, no. 12")
            self.assertEqual(rows["Three.adf"], "")

            dlg = gui.PlaceDialog(None, [items["Moved.adf"]])
            self.assertEqual(dlg.box.currentText(), "Box 3, no. 12")
            dlg._forget()
            dlg.apply(cat)
            items = {i.file: i for i in gui.load_items(cat)}
            self.assertEqual((items["Moved.adf"].place, items["Two.adf"].place), ("", "Box 3, no. 12"))
            cat.db.close()


class RevealTest(unittest.TestCase):
    def test_the_command_on_each_system(self):
        self.assertEqual(reveal.command(r"C:\My disks\a, b.adf", "win32"),
                         r'explorer /select,"C:\My disks\a, b.adf"')
        self.assertEqual(reveal.command("/a/b.adf", "darwin"), ["open", "-R", "/a/b.adf"])

    @unittest.skipIf(os.name == "nt", "Linux paths")
    def test_commas_and_spaces_on_linux(self):
        cmd = reveal.command("/a/Dune II, disk 1.adf", "linux")
        self.assertIn("array:string:file:///a/Dune%20II%2C%20disk%201.adf", cmd)

    def test_opens_the_folder_when_it_cant_pick_out_the_file(self):
        from turbocat import gui
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "a.adf")
            open(f, "w").close()
            for shown, opened in ((True, 0), (False, 1)):
                with mock.patch.object(gui.reveal, "show", return_value=shown), \
                        mock.patch.object(gui.QDesktopServices, "openUrl") as op:
                    gui.show_in_file_manager(f)
                    self.assertEqual(op.call_count, opened)

    def test_other_programs_dont_get_the_packages_libraries(self):
        env = {"LD_LIBRARY_PATH": "/app/_internal:/mine", "LD_LIBRARY_PATH_ORIG": "/mine"}
        with mock.patch.dict(os.environ, env), mock.patch.object(paths.sys, "frozen", True, create=True):
            out = paths.outside_env()
            self.assertEqual(out["LD_LIBRARY_PATH"], "/mine")
            self.assertNotIn("LD_LIBRARY_PATH_ORIG", out)
        with mock.patch.dict(os.environ, {"LD_LIBRARY_PATH": "/mine"}):
            self.assertEqual(paths.outside_env()["LD_LIBRARY_PATH"], "/mine")


if __name__ == "__main__":
    unittest.main()
