"""Add missing ADF(s): what TurboCAT says about each offered disk, the good copies it finds in the
collection, and adding one to the set."""
import os
import random
import tempfile
import unittest
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from turbocat import gui, replace, scanner, sets as disksets
from turbocat.catalogue import Catalogue

TRACK = 11 * 512
FULL = 160 * TRACK
SET = "Froggy (1993)(Team 17)"


def disk(seed, size=FULL, blank_end=0):
    """A non-DOS disk of made-up data; blank_end tracks at its end are empty."""
    r = random.Random(seed)
    data = bytearray(r.getrandbits(8) for _ in range(size))
    data[0:4] = b"XXXX"                       # not a DOS disk: nothing to validate
    if blank_end:
        data[size - blank_end * TRACK:] = bytes(blank_end * TRACK)
    return bytes(data)


def write(folder, name, data):
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, name)
    with open(p, "wb") as f:
        f.write(data)
    return p


def quiet(*a, **k):
    pass


class ReplaceTest(unittest.TestCase):
    def setUp(self):
        gui._pick_theme()
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        self.games = os.path.join(self.home, "Games")
        self.good3 = disk(3)
        write(self.games, f"{SET}(Disk 1 of 4)[cr CSL].adf", disk(1))
        write(self.games, f"{SET}(Disk 2 of 4)[cr CSL].adf", disk(2))
        # disk 3: cut short by two tracks, the two before the gap blank (like Superfrog's)
        short = disk(3, blank_end=4)[:FULL - 2 * TRACK]
        self.short3 = write(self.games, f"{SET}(Disk 3 of 4)[cr CSL][u].adf", short)
        write(self.games, f"{SET}(Disk 4 of 4)[cr CSL].adf", disk(4))
        self.cat = Catalogue(os.path.join(self.home, "cat.db"))
        scanner.scan([self.games], self.cat, progress=quiet)
        self.checker = replace.Checker()
        self._replaced = replace.REPLACED_DIR
        replace.REPLACED_DIR = os.path.join(self.home, "TurboCAT", "Replaced")

    def tearDown(self):
        replace.REPLACED_DIR = self._replaced
        self.checker.close()
        self.cat.db.close()
        self.tmp.cleanup()

    def dset(self):
        items = gui.load_items(self.cat)
        rows, _, _ = gui.make_set_items(items)
        return next(r.dset for r in rows if r.dset.key.startswith("Froggy")), items

    def test_needs_the_damaged_disk(self):
        ds, _ = self.dset()
        self.assertEqual(list(replace.needed(ds)), [3])
        self.assertEqual(replace.legal_sites(ds.key)[0][0], "Dream17")

    def test_verdicts_on_offered_files(self):
        ds, _ = self.dset()
        offers = os.path.join(self.home, "Downloads")
        padded = write(offers, f"{SET}(Disk 3 of 4)[cr CSL][u] copy.adf",
                       disk(3, blank_end=4)[:FULL - 2 * TRACK])
        lost = write(offers, f"{SET}(Disk 3 of 4)[cr CSL][u] bad.adf", disk(30)[:FULL - 2 * TRACK])
        wrong = write(offers, f"{SET}(Disk 2 of 4)[cr CSL].adf", disk(2))
        other = write(offers, "Alien Breed (1991)(Team 17)(Disk 1 of 2).adf", disk(9))
        release = write(offers, f"{SET}(Disk 3 of 4)[cr ABC].adf", self.good3)
        junk = write(offers, "notes.txt", b"hello")
        got = {os.path.basename(c.where): c for c in self.checker.check(
            ds, [padded, lost, wrong, other, release, junk])}
        c = got[os.path.basename(padded)]
        self.assertEqual((c.disk, c.mark, c.pad), (3, "warn", True))
        self.assertIn("blank", c.reasons[0])
        self.assertEqual(got[os.path.basename(lost)].mark, "bad")
        self.assertIn("held data", got[os.path.basename(lost)].reasons[0])
        self.assertIn("already fine", got[os.path.basename(wrong)].reasons[0])
        self.assertIn("not part of this set", got[os.path.basename(other)].reasons[0])
        r = got[os.path.basename(release)]
        self.assertEqual(r.mark, "warn")
        self.assertIn("Another release", r.reasons[0])
        self.assertEqual(got["notes.txt"].mark, "bad")

    def test_good_copy_found_in_an_archive_and_added(self):
        # a good disk 3 inside a zip elsewhere in the collection
        elsewhere = os.path.join(self.home, "Dropbox")
        os.makedirs(elsewhere)
        with zipfile.ZipFile(os.path.join(elsewhere, "froggy.zip"), "w") as z:
            z.writestr(f"{SET}(Disk 3 of 4)[cr CSL].adf", self.good3)
        scanner.scan([elsewhere], self.cat, progress=quiet)
        ds, items = self.dset()
        found = replace.from_collection(self.cat, ds, items)
        self.assertEqual(len(found), 1)
        c = found[0]
        self.assertEqual((c.disk, c.mark, c.top_level), (3, "good", False))
        res = replace.add(self.cat, ds, [c])
        self.assertEqual(len(res.written), 1)
        self.assertEqual(os.path.basename(res.written[0]), f"{SET} (Disk 3 of 4)[cr CSL].adf")
        with open(res.written[0], "rb") as f:
            self.assertEqual(f.read(), self.good3)
        self.assertEqual(len(res.moved), 1)                 # the cut-short disk moved aside
        self.assertFalse(os.path.exists(self.short3))
        self.assertTrue(res.moved[0][1].startswith(replace.REPLACED_DIR))
        scanner.recheck(res.written + [m[0] for m in res.moved], self.cat, progress=quiet)
        ds, _ = self.dset()
        self.assertTrue(ds.complete, ds.badge())
        # adding it again finds the same disk already there and writes nothing
        self.assertEqual(replace.add(self.cat, ds, [c]).written, [])

    def test_padded_copy_from_an_offered_file(self):
        ds, _ = self.dset()
        offered = write(os.path.join(self.home, "Downloads"), f"{SET}(Disk 3 of 4)[cr CSL][u].adf",
                        disk(3, blank_end=4)[:FULL - 2 * TRACK])
        c = self.checker.check(ds, [offered])[0]
        res = replace.add(self.cat, ds, [c], checker=self.checker, move_damaged=False)
        self.assertEqual(os.path.basename(res.written[0]), f"{SET} (Disk 3 of 4)[cr CSL][f].adf")
        self.assertEqual(os.path.getsize(res.written[0]), FULL)
        self.assertTrue(os.path.exists(self.short3))       # left where it was


class JudgeTest(unittest.TestCase):
    def test_bad_dump_and_unknown(self):
        ds = disksets.DiskSet(SET, 2, [], [2], [], [])
        ds.disks = []
        n, mark, why, _ = replace.judge(ds, f"{SET}(Disk 2 of 2)[b].adf", "ok", [], FULL, False,
                                        False, from_lists=True)
        self.assertEqual((n, mark), (2, "bad"))
        n, mark, why, _ = replace.judge(ds, f"{SET}(Disk 2 of 2).adf", "ok", [], FULL, False,
                                        False, from_lists=True)
        self.assertEqual(mark, "warn")
        self.assertIn("Not in the disk lists", why[-1])
        n, mark, why, _ = replace.judge(ds, f"{SET}(Disk 2 of 2)[!].adf", "ok", [], FULL, False,
                                        True, from_lists=True)
        self.assertEqual(mark, "good")
        self.assertIn("verified", why[0])
        n, mark, why, _ = replace.judge(ds, "Disk2.adf", "ok", [], FULL, False, False)
        self.assertEqual((n, mark), (0, "bad"))


if __name__ == "__main__":
    unittest.main()

