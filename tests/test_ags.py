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
    }}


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


if __name__ == "__main__":
    unittest.main()
