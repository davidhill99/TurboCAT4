"""What an AGS2 menu (AmigaVision) offers to start: collected when the hard disk is scanned, or read
from the image (read-only) once for a catalogue made before that."""
import json
import os
import tempfile
import unittest

from turbocat import ags, scanner
from turbocat.catalogue import Catalogue
from pfs3image import build

BY_TITLE = "[ All Games - By Title ].ags"


def menu_tree():
    run = lambda kind, name: f'execute "AGS:Run/{kind}/{name}"\n'.encode()
    script = (b'ags-notify TITLE="Agony"\nags-cd "G/A/Agony"\n'
              b'  whdload >NIL: "Agony.Slave" PAL BUTTONWAIT\nags-notify\n')
    return {"AGS2": {
        BY_TITLE: {"A.ags": {
            "Agony.run": run("Game", "Agony (OCS)[en]"),
            "Agony.txt": b"Title:      Agony\nDeveloper:  Art & Magic\nReleased:   1992\nHardware:   OCS\n",
            "Agony.iff": b"FORM",
            "Alien Breed.run": run("Game", "Alien Breed (OCS)[en]"),
        }},
        "Hall of Fame.ags": {"Agony.run": run("Game", "Agony (OCS)[en]")},     # the same, again
        "[ Demo Scene ].ags": {"Mags.ags": {"Grapevine 4.run": run("DiskMag", "Grapevine 04 (LSD)(OCS)")}},
        "[ Options ].ags": {"Quit Key F10.run": b'setenv whdlqtkey "QuitKey=$59"\n'},
        "Run": {"Game": {"Agony (OCS)[en]": script,
                         "Alien Breed (OCS)[en]": b'ags-cd "G/A/AlienBreed"\nwhdload "AlienBreed.slave"\n'},
                "DiskMag": {"Grapevine 04 (LSD)(OCS)": b"ags-cd M/G/Grapevine04\nwhdload Grapevine.slave\n"}},
        "RunQuiet": {"Game": {"Agony (OCS)[en]": script}},
    }, "WHD": {"G": {"A": {"Agony": {"Agony.Slave": b"slave"}},         # in the menu
                     "M": {"Mappy": {"Mappy.slave": b"slave", "mappy_ecs": bytes(range(256)) * 40,
                                     "Data": {"level 1": b"one"}}}}},    # not in it
        "Libs": {"xfd": {"PackX.slave": b"not a game"}}}


class AgsTest(unittest.TestCase):
    def check(self, games):
        self.assertEqual([g["title"] for g in games], ["Agony", "Alien Breed", "Grapevine 4"])
        agony, breed, mag = games
        self.assertEqual(agony["name"], "Agony (OCS)[en]")
        self.assertTrue(agony["quiet"])
        self.assertFalse(breed["quiet"])                 # no RunQuiet script for it
        self.assertFalse(mag["quiet"])                   # the boot hook starts games and demos only
        self.assertEqual(agony["entry"], f"AGS2/{BY_TITLE}/A.ags/Agony.run")   # by title, not Hall of Fame
        self.assertEqual(agony["picture"], f"AGS2/{BY_TITLE}/A.ags/Agony.iff")
        self.assertEqual(breed["picture"], "")
        self.assertEqual(agony["info"]["developer"], "Art & Magic")
        self.assertEqual(agony["info"]["folder"], "G/A/Agony")
        self.assertEqual(agony["info"]["slave"], "Agony.Slave")
        self.assertEqual(mag["info"]["folder"], "M/G/Grapevine04")
        self.assertEqual(mag["kind"], "DiskMag")

    def test_wanted(self):
        self.assertTrue(ags.wanted(f"DH0:AGS2/{BY_TITLE}/A.ags/Agony.run"))
        self.assertTrue(ags.wanted("DH0:AGS2/Run/Game/Agony (OCS)[en]"))
        self.assertFalse(ags.wanted("DH0:AGS2/RunQuiet/Game/Agony (OCS)[en]"))
        self.assertFalse(ags.wanted(f"DH0:AGS2/{BY_TITLE}/A.ags/Agony.iff"))
        self.assertFalse(ags.wanted("DH0:MyAGS2/x.ags/y.run"))
        self.assertEqual(ags.root("DH0:AGS2/Run/x"), "DH0:AGS2/")

    def test_scanning_collects_the_menu_and_older_catalogues_read_it_once(self):
        with tempfile.TemporaryDirectory() as t:
            hdf = os.path.join(t, "Vision.hdf")
            with open(hdf, "wb") as f:
                f.write(build(menu_tree(), volume="Amiga"))
            before = os.stat(hdf).st_mtime
            path = os.path.join(t, "c.db")
            cat = Catalogue(path)
            scanner.scan([t], cat, progress=None)
            mid = cat.db.execute("SELECT id FROM media WHERE kind='hdf'").fetchone()[0]
            self.check(cat.disk_games(mid))
            self.assertEqual(json.loads(cat.media_by_id(mid)["info"])["ags_games"], 3)

            # a catalogue from before: nothing kept, so it is read from the image
            cat.db.execute("DELETE FROM disk_games")
            cat.db.execute("UPDATE media SET info='{}'")
            cat.commit()
            self.assertIsNone(cat.disk_games(mid))
            self.check(ags.load(cat, mid))
            self.check(cat.disk_games(mid))
            self.assertEqual(os.stat(hdf).st_mtime, before)

            # changed since it was catalogued: not read, tried again later
            cat.db.execute("DELETE FROM disk_games")
            cat.db.execute("UPDATE media SET info='{}', mtime=1")
            cat.commit()
            self.assertEqual(ags.load(cat, mid), [])
            self.assertIsNone(cat.disk_games(mid))

            cat.db.execute("DELETE FROM media")          # forgotten items take their list with them
            self.assertEqual(cat.db.execute("SELECT COUNT(*) FROM disk_games").fetchone()[0], 0)
            cat.db.close()

    def test_a_disk_without_ags2_is_looked_at_once(self):
        with tempfile.TemporaryDirectory() as t:
            with open(os.path.join(t, "Work.hdf"), "wb") as f:
                f.write(build({"C": {"Dir": b"\0" * 40}}, volume="Work"))
            cat = Catalogue(os.path.join(t, "c.db"))
            scanner.scan([t], cat, progress=None)
            mid = cat.db.execute("SELECT id FROM media WHERE kind='hdf'").fetchone()[0]
            self.assertIsNone(cat.disk_games(mid))
            self.assertEqual(ags.load(cat, mid), [])
            self.assertEqual(cat.disk_games(mid), [])
            cat.db.close()


class WhdFolderTest(unittest.TestCase):
    """A WHDLoad folder the menu doesn't offer is started from an archive of it, made from the image
    (only read), by Amiberry's WHDLoad booter, which doesn't boot folders."""
    def test_listed_copied_and_started(self):
        from unittest import mock
        from turbocat import emulator, lhapack, readers
        with tempfile.TemporaryDirectory() as t:
            hdf = os.path.join(t, "Vision.hdf")
            with open(hdf, "wb") as f:
                f.write(build(menu_tree(), volume="Amiga"))
            cat = Catalogue(os.path.join(t, "c.db"))
            scanner.scan([t], cat, progress=None)
            mid = cat.db.execute("SELECT id FROM media WHERE kind='hdf'").fetchone()[0]
            extra = ags.whd_folders(cat, mid, cat.disk_games(mid))
            self.assertEqual([(g["title"], g["kind"], g["name"]) for g in extra],
                             [("Mappy", "WHDLoad", "WHD/G/M/Mappy")])
            self.assertEqual(len(ags.whd_folders(cat, mid)), 2)            # no menu: every game folder

            old = emulator.PLAY_DIR
            emulator.PLAY_DIR = os.path.join(t, "play")
            try:
                lha = emulator.whd_folder_copy(cat, mid, "WHD/G/M/Mappy")
                with open(lha, "rb") as f:
                    res = readers.read_lha(f.read())
                got = {fe.path: fe.read() for fe in res.files if not fe.is_dir}
                self.assertEqual(got, {"Mappy/Mappy.slave": b"slave", "Mappy/mappy_ecs": bytes(range(256)) * 40,
                                       "Mappy/Data/level 1": b"one"})
                cmd = emulator.whd_archive_command(["amiberry"], "k.rom", lha)
                self.assertEqual(cmd[-2:], ["--autoload", lha])
                with open(cmd[cmd.index("-f") + 1]) as f:
                    conf = f.read()
                self.assertNotIn("hardfile", conf)                  # nothing else is mounted
                self.assertIn("kickstart_rom_file=k.rom", conf)

                from PySide6.QtWidgets import QApplication
                from turbocat import gui
                app = QApplication.instance() or QApplication([])
                gui._pick_theme()
                dlg = gui.PlayDialog(None, cat, [mid], {"amiberry": ["amiberry"], "fs-uae": ["fs-uae"]},
                                     game=extra[0])
                self.assertEqual(dlg.emu_box.count(), 1)
                self.assertIn("copied out of the hard disk image", dlg.what.text())
                with mock.patch.object(emulator, "launch") as launch:
                    dlg.start()
                self.assertEqual(launch.call_args[0][0][-1], lha)
                dlg.deleteLater()
                app.processEvents()
            finally:
                emulator.PLAY_DIR = old
            cat.db.close()

    def test_catalogued_archives_start_on_the_same_plain_amiga(self):
        from turbocat import emulator
        with tempfile.TemporaryDirectory() as t:
            old = emulator.PLAY_DIR
            emulator.PLAY_DIR = t
            try:
                cmd = emulator.command("amiberry", ["amiberry"], "A500", "k.rom", [], whdload="/g/Game.lha")
            finally:
                emulator.PLAY_DIR = old
            self.assertEqual(cmd[-2:], ["--autoload", "/g/Game.lha"])
            self.assertNotIn("--model", cmd)               # not built on Amiberry's default configuration
            with open(cmd[cmd.index("-f") + 1]) as f:
                conf = f.read()
            self.assertIn("chipset=aga", conf)                 # the booter needs an A1200
            self.assertNotIn("hardfile", conf)

    def test_the_archive(self):
        from turbocat import lhapack, readers
        with tempfile.TemporaryDirectory() as t:
            out = lhapack.pack([("G", None), ("G/a b.bin", b"x" * 3000), ("G/Empty", None), ("G/e", b"")],
                               os.path.join(t, "g.lha"))
            with open(out, "rb") as f:
                res = readers.read_lha(f.read())
            self.assertEqual({fe.path: fe.read() for fe in res.files if not fe.is_dir},
                             {"G/a b.bin": b"x" * 3000, "G/e": b""})
        self.assertEqual(lhapack.crc16(b"123456789"), 0xBB3D)          # CRC-16/ARC's check value


class PanelTest(unittest.TestCase):
    """The details pane lists the games, with a box to find one; a catalogue from before the lists
    were kept reads it in the background."""
    @classmethod
    def setUpClass(cls):
        import qt_cleanup  # noqa: F401
        from PySide6.QtWidgets import QApplication
        from turbocat import gui
        cls.app = QApplication.instance() or QApplication([])
        gui._pick_theme()
        cls.gui = gui

    def test_the_list_and_its_search(self):
        with tempfile.TemporaryDirectory() as t:
            with open(os.path.join(t, "Vision.hdf"), "wb") as f:
                f.write(build(menu_tree(), volume="Amiga"))
            cat = Catalogue(os.path.join(t, "c.db"))
            scanner.scan([t], cat, progress=None)
            mid = cat.db.execute("SELECT id FROM media WHERE kind='hdf'").fetchone()[0]
            cat.db.execute("DELETE FROM disk_games")
            cat.db.execute("UPDATE media SET info='{}' WHERE id=?", (mid,))
            cat.commit()
            panel = self.gui.DetailsPanel(cat, lambda n: None)
            item = next(i for i in self.gui.load_items(cat) if i.id == mid)
            panel.show_item(item)
            self.assertTrue(panel.games_note.text().startswith("Reading"))
            panel.games_reader.wait(10000)
            self.app.processEvents()
            self.assertIsNone(panel.games_reader)
            self.assertEqual(len(cat.disk_games(mid)), 3)          # kept for next time
            self.assertEqual(panel.games_label.text(), "GAMES AND DEMOS ON THIS DISK · 4 · DOUBLE-CLICK TO PLAY")
            self.assertFalse(panel.games.isHidden())
            panel.games_filter.setText("art magic 1992")
            self.assertEqual(panel.games_proxy.rowCount(), 1)
            self.assertEqual(panel.games_proxy.index(0, 0).data(), "Agony")
            self.assertEqual(panel.games_proxy.index(0, 1).data(), "1992")
            self.assertEqual(panel.games_note.text(), "1 of 4 found")
            panel.games_filter.setText("disk magazine")
            self.assertEqual(panel.games_proxy.index(0, 0).data(), "Grapevine 4")
            panel.games_filter.setText("whdload")                   # the folder the menu doesn't list
            self.assertEqual(panel.games_proxy.index(0, 0).data(), "Mappy")
            self.assertEqual(panel.games_proxy.index(0, 1).data(), "WHDLoad folder")
            panel.games_filter.setText("disk magazine")
            panel.show_item(item)                                   # the same item again: kept
            self.assertEqual(panel.games_filter.text(), "disk magazine")
            panel.deleteLater()
            cat.db.close()


if __name__ == "__main__":
    unittest.main()
