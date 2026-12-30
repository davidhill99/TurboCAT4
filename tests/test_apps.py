"""Utilities > By application: well-known applications found by their program files."""
import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from turbocat import apps, versions            # noqa: E402
from turbocat.catalogue import Catalogue       # noqa: E402


def got(name):
    r = apps.program(name)
    return r and (r[0].title, r[1])


def rec(source, files, kind="adf", inner=""):
    return {"source": source, "kind": kind, "status": "ok", "inner_path": inner,
            "files": [{"path": p, "size": n, "date": "", "comment": "", "protect": "", "sha1": "", "is_dir": False}
                      for p, n in files]}


class Programs(unittest.TestCase):
    def test_names_and_versions(self):
        for name, want in (("DPaint", ("Deluxe Paint", "")), ("dpaintIV", ("Deluxe Paint", "4")),
                           ("X-CopyPro", ("X-Copy", "")), ("xcopy35", ("X-Copy", "3.5")),
                           ("ProTracker_v2.3a", ("ProTracker", "2.3a")), ("PT3.00", ("ProTracker", "3.00")),
                           ("Lightwave.fp", ("LightWave 3D", "")), ("BootXv4.70", ("BootX", "4.70")),
                           ("TurboCat_V1.6(UR)", ("TurboCAT", "1.6")), ("TurboCAT-Pro.V2(PD)", ("TurboCAT", "2")),
                           ("VT2.53", ("VT Virus Killer", "2.53"))):
            self.assertEqual(got(name), want, name)

    def test_other_files_are_not(self):
        for name in ("DPaint.info", "DPaint.guide", "Scalar", "VT", "Imagination", "medal", "ptr", "SIDmon.doc",
                     "Protracker.library", "FutureComposer_1.3.s"):
            self.assertIsNone(got(name), name)

    def test_no_name_twice(self):
        names = [n for a in apps.APPS for n in a.names]
        self.assertEqual(sorted(names), sorted(set(names)))
        self.assertEqual(len({a.title for a in apps.APPS}), len(apps.APPS))


class Finding(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cat = Catalogue(os.path.join(self.dir.name, "c.db"))
        self.items = {}

    def tearDown(self):
        self.cat.db.close()
        self.dir.cleanup()

    def add(self, source, files, hard=False):
        mid = self.cat.add_media(rec(source, files, "hdf" if hard else "adf"), number=len(self.items) + 1)
        self.items[mid] = (os.path.basename(source).rsplit(".", 1)[0], source, hard)
        return mid

    def find(self):
        return {r["title"]: r for r in apps.find(self.cat, self.items)}

    def test_on_disks_and_hard_disks(self):
        self.add("/a/Utils 5.adf", [("tools/X-Copy", 40000), ("c/LhA", 60000), ("DPaint", 200)])
        self.add("/a/Work.hdf", [("DH4:Graphics/DPaintV/DPaint", 700000), ("DH4:Music/PT/PT2.3", 90000),
                                 ("DH4:Games/Imagine/Imagine", 700000), ("DH4:WHDLoad/G/data/seka", 90000)], hard=True)
        r = self.find()
        self.assertEqual(sorted(r), ["Deluxe Paint V", "LhA", "ProTracker", "X-Copy"])
        self.assertEqual(r["Deluxe Paint V"]["copies"][0]["path"], "DH4:Graphics/DPaintV/DPaint")
        self.assertEqual(apps.where_text(r["Deluxe Paint V"]), "Work")
        self.assertEqual(apps.facts(r["ProTracker"]), "Music · version 2.3")

    def test_disks_first_and_newest_first(self):
        self.add("/a/Work.hdf", [("DH0:SysInfo", 50000)], hard=True)
        self.add("/a/Old.adf", [("SysInfo2.73", 50000)])
        self.add("/a/New.adf", [("SysInfoV3.23", 50000)])
        r = self.find()["SysInfo"]
        self.assertEqual([c["where"] for c in r["copies"]], ["New", "Old", "Work"])
        self.assertEqual(r["versions"], ["2.73", "3.23"])
        self.assertEqual(apps.where_text(r), "2 disks · Work")

    def test_a_disk_in_an_archive_of_many(self):
        top = self.cat.add_media(rec("/a/Everything.zip", [], "zip"), number=9)
        self.items[top] = ("Everything", "/a/Everything.zip", False)
        for n in ("Paint Disk (1990)(PD).adf", "Other (1991)(PD).adf"):
            self.cat.add_media(rec("/a/Everything.zip", [("DPaint", 200000)] if "Paint" in n else [("x", 9)],
                                   inner=n), parent_id=top)
        c = self.find()["Deluxe Paint"]["copies"]
        self.assertEqual([(x["mid"], x["where"], x["holder"]) for x in c], [(top, "Paint Disk", "Everything")])

    def test_items_left_out(self):
        self.cat.add_media(rec("/a/Game.adf", [("DPaint", 200000)]), number=3)
        self.assertEqual(self.find(), {})


class HardDisks(unittest.TestCase):
    def test_two_drives_with_one_name_are_not_versions(self):
        def item(n, path, kind):
            return types.SimpleNamespace(id=n, number=n, path=path, type=kind, spare_of=0, status="ok", files="5",
                                         versions=1, version_of=0, other_versions=(), good_copy=0)
        with tempfile.TemporaryDirectory() as d:
            cat = Catalogue(os.path.join(d, "c.db"))
            its = [item(1, "/a/Work.hdf", "HDF"), item(2, "/b/Work.hdf", "HDF"),
                   item(3, "/a/Disk (PD).adf", "ADF"), item(4, "/a/Disk (PD)[h X].adf", "ADF")]
            versions.mark(its, cat)
            cat.db.close()
        self.assertEqual([i.version_of for i in its], [0, 0, 0, 3])


if __name__ == "__main__":
    unittest.main()
