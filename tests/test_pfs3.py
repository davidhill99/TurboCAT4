"""PFS3 hard-disk partitions (AmigaVision, ClassicWB and most big WHDLoad setups use PFS3) are
listed and read by TurboCAT's own reader, turbocat/pfs3.py. The images here are built by
pfs3image.py, small enough to make in a moment."""
import datetime
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from turbocat import bootblock, pfs3, readers
from pfs3image import File, SECTOR, build

DAY = datetime.datetime(1978, 1, 1) + datetime.timedelta(days=16000, minutes=600, seconds=2)

TREE = {
    "ReadMe": b"hello from PFS3\n" * 40,
    "Empty": b"",
    "C": {"Dir": bytes(range(256)) * 30, "List": os.urandom(5000)},
    "WHD": {"Games": {"Turrican": {"Turrican.Slave": b"\x00\x00\x03\xf3" + bytes(900)}}},
    "Noted": File(b"x" * 600, comment="a comment", protect=0x40),     # s bit set, rwed allowed
    "Français": b"accents\n",
}


def listing(res):
    return {f.path: f for f in res.files}


class Pfs3Test(unittest.TestCase):
    def check_tree(self, res, prefix="", extra=()):
        self.assertEqual(res.problems, [])
        self.assertEqual(res.warnings, [])
        self.assertEqual(res.fs, "PFS3")
        files = listing(res)
        p = prefix
        self.assertEqual(sorted(files), sorted(p + x for x in [
            "C", "C/Dir", "C/List", "Empty", "Français", "Noted", "ReadMe", "WHD", "WHD/Games",
            "WHD/Games/Turrican", "WHD/Games/Turrican/Turrican.Slave", *extra]))
        self.assertTrue(files[p + "WHD/Games"].is_dir)
        self.assertEqual(files[p + "C/Dir"].read(), TREE["C"]["Dir"])
        self.assertEqual(files[p + "C/List"].read(), TREE["C"]["List"])
        self.assertEqual(files[p + "ReadMe"].size, len(TREE["ReadMe"]))
        self.assertEqual(files[p + "ReadMe"].read(), TREE["ReadMe"])
        self.assertEqual(files[p + "Empty"].read(), b"")
        self.assertEqual(files[p + "Français"].read(), b"accents\n")
        self.assertEqual(files[p + "ReadMe"].date, DAY)
        self.assertEqual(files[p + "Noted"].comment, "a comment")
        self.assertEqual(files[p + "Noted"].protect, pfs3.protect_str(0x40))
        self.assertIn("s", files[p + "Noted"].protect)
        return files

    def test_a_bare_pfs3_partition_is_listed_and_read(self):
        res = readers.read_hdf(build(TREE, volume="Work"))
        self.assertEqual(res.volume, "Work")
        self.assertEqual(res.info["layout"], "single partition")
        self.check_tree(res)

    def test_fragmented_files_and_long_directories(self):
        tree = dict(TREE, Many={f"File{i:02}": bytes([i]) * (i * 37) for i in range(40)})
        img = build(tree, run=1, dir_capacity=3, sectors=8192)
        res = readers.read_hdf(img)
        files = self.check_tree(res, extra=["Many"] + [f"Many/File{i:02}" for i in range(40)])
        for i in range(40):
            self.assertEqual(files[f"Many/File{i:02}"].read(), bytes([i]) * (i * 37))

    def test_without_directory_extension(self):
        res = readers.read_hdf(build(TREE, dir_ext=False))
        files = listing(res)
        self.assertEqual(files["C/Dir"].read(), TREE["C"]["Dir"])
        self.assertEqual(files["Noted"].comment, "a comment")

    def test_anode_blocks_past_the_first_index_block(self):
        res = readers.read_hdf(build(TREE, first_anode_block=300))
        self.check_tree(res)

    def test_super_index_mode(self):
        # big partitions: anode block 64,100 is reached through the second super index block
        res = readers.read_hdf(build(TREE, superindex=True, first_anode_block=64100))
        self.check_tree(res)

    def test_files_over_4gb_list_their_full_size(self):
        big = 5 * 1024 ** 3 + 123
        vol = pfs3.PFS3Volume(_reader(build({"Huge": File(b"abc", size=big)}, large_file=True)))
        (path, e), = list(vol.walk())
        self.assertEqual((path, e.size), ("Huge", big))

    def test_pfs3_inside_an_rdb(self):
        rdbtool = shutil.which("rdbtool") or os.path.join(os.path.dirname(sys.executable), "rdbtool")
        if not os.path.exists(rdbtool):
            self.skipTest("amitools' rdbtool isn't installed here")
        with tempfile.TemporaryDirectory() as td:
            hdf = os.path.join(td, "pfs.hdf")
            subprocess.run([rdbtool, "-f", hdf, "create", "size=4Mi", "+", "init", "+", "add",
                            "size=90%", "name=DH0", "dostype=PFS1"],
                           check=True, capture_output=True)
            from amitools.fs.blkdev.RawBlockDevice import RawBlockDevice
            from amitools.fs.rdb.RDisk import RDisk
            raw = RawBlockDevice(hdf, read_only=True)
            raw.open()
            rd = RDisk(raw)
            rd.open()
            blk = rd.get_partition(0).create_blkdev()
            blk.open()
            off, n = blk.blk_off, blk.num_blocks
            rd.close()
            raw.close()
            with open(hdf, "r+b") as f:
                f.seek(off * SECTOR)
                f.write(build(TREE, volume="Games", sectors=n))
            res = readers.read_hdf(hdf)
            try:
                self.assertEqual(res.info["layout"], "RDB")
                self.assertEqual(res.info["partitions"], ["DH0 (Games, PFS3)"])
                self.assertEqual(res.volume, "Games")
                self.check_tree(res, "DH0:")
            finally:
                for close in res.closers:     # the scan does this; Windows won't delete an open file
                    close()

    def test_damage_is_reported_not_crashed_on(self):
        img = bytearray(build(TREE))
        ab = bytes(img).find(b"AB\x00\x00")            # the anode block
        img[ab:ab + 2] = b"XX"
        res = readers.read_hdf(bytes(img))
        self.assertTrue(res.problems)
        self.assertIn("expected a AB block", res.problems[0])

    def test_a_damaged_folder_does_not_hide_the_rest(self):
        img = bytearray(build(TREE))
        # the C folder's directory block: the one whose own anode is C's
        vol = pfs3.PFS3Volume(_reader(bytes(img)))
        c = next(e for p, e in vol.walk() if p == "C")
        pos = bytes(img).find(b"DB\x00\x00" + bytes(8) + struct.pack(">I", c.anode))
        img[pos:pos + 2] = b"ZZ"
        res = readers.read_hdf(bytes(img))
        files = listing(res)
        self.assertNotIn("C/Dir", files)
        self.assertEqual(files["WHD/Games/Turrican/Turrican.Slave"].size, 904)
        self.assertEqual(len(res.problems), 1)
        self.assertIn("folder C unreadable", res.problems[0])

    def test_a_looping_anode_chain_stops(self):
        img = bytearray(build({"Loop": b"y" * 5000}, run=1))
        vol = pfs3.PFS3Volume(_reader(bytes(img)))
        (_, e), = list(vol.walk())
        # point the file's second anode back at its first
        ab = bytes(img).find(b"AB\x00\x00")
        first = e.anode & 0xFFFF
        _, _, second = struct.unpack(">III", img[ab + 16 + 12 * first:ab + 28 + 12 * first])
        struct.pack_into(">I", img, ab + 16 + 12 * (second & 0xFFFF) + 8, e.anode)
        e.size = 10 ** 9
        vol = pfs3.PFS3Volume(_reader(bytes(img)))
        with self.assertRaisesRegex(pfs3.PFS3Error, "loops"):
            vol.read_file(e)

    def test_other_pfs_dostypes(self):
        for tag in (b"PFS\x02", b"PFS\x03", b"PDS\x03"):
            img = bytearray(build(TREE))
            img[0:4] = tag
            self.check_tree(readers.read_hdf(bytes(img)))
        self.assertFalse(pfs3.is_pfs(b"DOS\x01"))

    def test_bootblock_names_pfs(self):
        self.assertEqual(bootblock.analyse(build(TREE)[:1024])["fs"], "PFS")


def _reader(img):
    return lambda first, count: img[first * SECTOR:(first + count) * SECTOR]


if __name__ == "__main__":
    unittest.main()
