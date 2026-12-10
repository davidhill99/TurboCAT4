"""Play boots a hard disk image (HDF): on a kept copy, or the original read-only, never the original
to write to. When the emulator has its own configuration for the image (AmigaVision's default.uae
in Amiberry), that is used, with only that one drive changed. A hard disk of many WHDLoad games
isn't named after the first slave on it."""
import json
import os
import struct
import tempfile
import unittest

from turbocat import emulator, scanner, whdload
from turbocat.catalogue import Catalogue
from pfs3image import build


def make_slave(name):
    """A tiny WHDLoad slave: a hunk file whose code starts with the WHDLOADS header."""
    blob = bytearray(64)
    blob[4:12] = b"WHDLOADS"
    struct.pack_into(">HHI", blob, 12, 17, 0, 0x80000)
    struct.pack_into(">HHH", blob, 36, 48, 0, 0)
    blob[48:48 + len(name)] = name.encode()
    blob += bytes(-len(blob) % 4)
    return (struct.pack(">IIIII", 0x3F3, 0, 1, 0, 0) + struct.pack(">I", len(blob) // 4)
            + struct.pack(">II", 0x3E9, len(blob) // 4) + bytes(blob) + struct.pack(">I", 0x3F2))


CONFIG = """config_description=AmigaVision
use_gui=yes
kickstart_rom_file=AmigaVision.rom
chipset=aga
cpu_type=68060
chipmem_size=4
z3mem_size=256
hardfile2=rw,DH0:Vision.hdf,0,0,0,512,0,,uae0
uaehf0=hdf,rw,DH0:Vision.hdf,0,0,0,512,0,,uae0
hardfile2=rw,DH1:Saves.hdf,0,0,0,512,-128,,uae1
uaehf1=hdf,rw,DH1:Saves.hdf,0,0,0,512,-128,,uae1
filesystem2=rw,DH2:Shared:Shared,-128
"""


def read(path, mode="r"):
    with open(path, mode) as f:
        return f.read()


class HdfPlayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.old = (emulator.PLAY_DIR, emulator.AMIBERRY_CONF, emulator.CONFIG_DIRS)
        emulator.PLAY_DIR = os.path.join(t, "play")
        self.drives, self.configs = os.path.join(t, "HardDrives"), os.path.join(t, "Configurations")
        os.makedirs(self.drives)
        os.makedirs(self.configs)
        conf = os.path.join(t, "amiberry.conf")
        with open(conf, "w") as f:
            f.write(f"config_path={self.configs}\nharddrive_path={self.drives}/\n")
        emulator.AMIBERRY_CONF = [conf]
        emulator.CONFIG_DIRS = {"amiberry": [], "winuae": []}
        self.hdf = os.path.join(self.drives, "Vision.hdf")
        with open(self.hdf, "wb") as f:
            f.write(os.urandom(300000))
        with open(os.path.join(self.configs, "default.uae"), "w") as f:
            f.write(CONFIG)
        with open(os.path.join(self.configs, "other.uae"), "w") as f:
            f.write("hardfile2=rw,DH0:Other.hdf,0,0,0,512,0,,uae0\n")

    def tearDown(self):
        emulator.PLAY_DIR, emulator.AMIBERRY_CONF, emulator.CONFIG_DIRS = self.old
        self.tmp.cleanup()

    def test_finds_the_emulators_own_configuration(self):
        self.assertEqual(emulator.configs_for("amiberry", self.hdf), [os.path.join(self.configs, "default.uae")])
        self.assertEqual(emulator.configs_for("winuae", self.hdf), [])

    def test_only_that_drive_changes(self):
        cfg = emulator.configs_for("amiberry", self.hdf)[0]
        copy = "/copies/Vision, mine [1234].hdf"
        out = read(emulator.hdf_config(cfg, self.hdf, copy, read_only=False)).splitlines()
        self.assertIn(f'hardfile2=rw,DH0:"{copy}",0,0,0,512,0,,uae0', out)
        self.assertIn(f'uaehf0=hdf,rw,DH0:"{copy}",0,0,0,512,0,,uae0', out)
        self.assertIn("hardfile2=rw,DH1:Saves.hdf,0,0,0,512,-128,,uae1", out)     # its save disk
        self.assertIn("filesystem2=rw,DH2:Shared:Shared,-128", out)
        self.assertIn("use_gui=no", out)
        self.assertNotIn("use_gui=yes", out)
        ro = read(emulator.hdf_config(cfg, self.hdf, self.hdf, read_only=True))
        self.assertIn(f"hardfile2=ro,DH0:{self.hdf},", ro)
        self.assertIn(f"uaehf0=hdf,ro,DH0:{self.hdf},", ro)
        self.assertEqual(read(cfg), CONFIG)              # the emulator's own file is untouched

    def test_the_copy_is_kept_and_replaced_when_the_original_changes(self):
        before = read(self.hdf, "rb")
        seen = []
        copy = emulator.copy_hdf(self.hdf, progress=lambda d, t: seen.append(d), chunk=100000)
        self.assertTrue(copy.startswith(emulator.PLAY_DIR))
        self.assertEqual(read(copy, "rb"), before)
        self.assertEqual(seen[-1], len(before))
        self.assertTrue(emulator.hdf_copy_ready(self.hdf))
        self.assertEqual(emulator.copy_hdf(self.hdf), copy)
        os.utime(self.hdf, (1e9, 1e9))
        again = emulator.copy_hdf(self.hdf)
        self.assertNotEqual(again, copy)
        self.assertFalse(os.path.exists(copy))                  # one copy per image
        self.assertEqual(read(self.hdf, "rb"), before)

    def test_a_stopped_copy_leaves_nothing(self):
        self.assertIsNone(emulator.copy_hdf(self.hdf, stop=lambda: True))
        self.assertEqual(os.listdir(os.path.join(emulator.PLAY_DIR, emulator.HDF_COPY_DIR)), [])

    def test_commands(self):
        cmd = emulator.hdf_command("amiberry", ["amiberry"], "A1200", "k.rom", self.hdf, True)
        self.assertIn(f"hardfile2=ro,DH0:{self.hdf},0,0,0,512,0,,uae0", cmd)
        cmd = emulator.hdf_command("amiberry", ["amiberry"], "A1200", None, "c.hdf", False, config="x.uae")
        self.assertEqual(cmd[:4], ["amiberry", "-f", "x.uae", "-G"])
        cmd = emulator.hdf_command("fs-uae", ["fs-uae"], "A1200", None, self.hdf, True)
        self.assertIn(f"--hard_drive_0={self.hdf}", cmd)
        self.assertIn("--hard_drive_0_read_only=1", cmd)
        self.assertEqual(emulator.hdf_geometry({"info": json.dumps({"layout": "RDB"})}), "0,0,0,512")
        self.assertEqual(emulator.hdf_geometry({"info": "{}"}), "32,1,2,512")

    def test_fs_uae_gets_the_amiga_the_configuration_describes(self):
        cfg = emulator.configs_for("amiberry", self.hdf)[0]
        with open(os.path.join(self.drives, "Saves.hdf"), "wb"):
            pass
        os.makedirs(os.path.join(self.drives, "Shared"))
        cmd = emulator.fsuae_hdf_command(["fs-uae"], cfg, self.hdf, "/copies/Vision [1].hdf", False,
                                         share=("MiSTer", "/boot"), rom="/roms/kick31.rom")
        for arg in ("--amiga_model=A1200", "--cpu=68060", "--fpu=68060", "--chip_memory=2048",
                    "--zorro_iii_memory=262144",
                    "--hard_drive_0=/copies/Vision [1].hdf",
                    f"--hard_drive_1={os.path.join(self.drives, 'Saves.hdf')}", "--hard_drive_1_priority=-128",
                    f"--hard_drive_2={os.path.join(self.drives, 'Shared')}", "--hard_drive_2_label=Shared",
                    "--hard_drive_3=/boot", "--hard_drive_3_label=MiSTer"):
            self.assertIn(arg, cmd)
        self.assertNotIn("--hard_drive_0_read_only=1", cmd)
        kick = [a for a in cmd if a.startswith("--kickstart_file=")]
        self.assertEqual(len(kick), 1)        # its own ROM where it is found, else the A1200's
        self.assertTrue(kick[0].endswith(("AmigaVision.rom", "/roms/kick31.rom")))
        self.assertEqual(read(cfg), CONFIG)

    def test_one_game_is_started_by_ags_boot(self):
        game = {"title": "Agony", "kind": "Game", "name": "Agony (OCS)[en]", "quiet": True, "info": {}}
        mag = {"title": "Grapevine #4", "kind": "DiskMag", "name": "Grapevine 04 (LSD)(OCS)", "quiet": False}
        self.assertEqual(emulator.ags_boot_name(game), "Agony (OCS)[en]")
        self.assertEqual(emulator.ags_boot_name(mag), "//Run/DiskMag/Grapevine 04 (LSD)(OCS)")
        folder = emulator.ags_boot(mag)
        with open(os.path.join(folder, "ags_current"), "w") as f:
            f.write("Grapevine #4")                            # left by the last game
        self.assertEqual(emulator.ags_boot(game), folder)
        self.assertEqual(os.listdir(folder), ["ags_boot"])
        self.assertEqual(read(os.path.join(folder, "ags_boot")), "Agony (OCS)[en]\n")
        cfg = emulator.configs_for("amiberry", self.hdf)[0]
        out = read(emulator.hdf_config(cfg, self.hdf, self.hdf, False, share=("MiSTer", folder))).splitlines()
        self.assertIn(f"filesystem2=rw,MISTER:MiSTer:{folder},-128", out)
        self.assertIn(f"uaehf2=dir,rw,MISTER:MiSTer:{folder},-128", out)     # after uaehf0 and 1

    def test_the_play_dialog_for_one_game(self):
        from unittest import mock
        from PySide6.QtWidgets import QApplication
        from turbocat import gui
        app = QApplication.instance() or QApplication([])
        gui._pick_theme()
        cat = Catalogue(os.path.join(self.tmp.name, "c.db"))
        mid = cat.add_media({"source": self.hdf, "kind": "hdf", "status": "ok", "size": 300000,
                             "fs": "PFS3", "info": {"layout": "RDB"}, "files": []}, number=1)
        cat.commit()
        game = {"title": "Agony", "kind": "Game", "name": "Agony (OCS)[en]", "quiet": True, "info": {}}
        dlg = gui.PlayDialog(None, cat, [mid], {"amiberry": ["amiberry"], "fs-uae": ["fs-uae"]}, game=game)
        self.assertEqual([dlg.emu_box.itemData(i) for i in range(dlg.emu_box.count())], ["amiberry", "fs-uae"])
        self.assertIn("started straight away by its AGS2 menu", dlg.what.text())
        self.assertTrue(dlg.go.isEnabled())
        with mock.patch.object(emulator, "launch") as launch:
            dlg.start()
        cmd = launch.call_args[0][0]
        conf = read(cmd[cmd.index("-f") + 1])
        self.assertIn("MISTER:MiSTer:", conf)
        self.assertIn("DH1:Saves.hdf", conf)
        boot = os.path.join(emulator.PLAY_DIR, emulator.AGS_BOOT_DIR, "ags_boot")
        self.assertEqual(read(boot), "Agony (OCS)[en]\n")
        dlg.deleteLater()

        # FS-UAE takes Amiberry's configuration for the disk
        with open(os.path.join(self.drives, "Saves.hdf"), "wb"):
            pass
        dlg = gui.PlayDialog(None, cat, [mid], {"amiberry": ["amiberry"], "fs-uae": ["fs-uae"]}, game=game)
        dlg.emu_box.setCurrentIndex(dlg.emu_box.findData("fs-uae"))
        self.assertIn("as near as FS-UAE has it", dlg.rom_note.text())
        with mock.patch.object(emulator, "launch") as launch:
            dlg.start()
        cmd = launch.call_args[0][0]
        self.assertEqual(cmd[0], "fs-uae")
        self.assertIn(f"--hard_drive_0={emulator.hdf_copy_path(self.hdf)}", cmd)       # PFS3: a copy
        self.assertIn(f"--hard_drive_1={os.path.join(self.drives, 'Saves.hdf')}", cmd)
        self.assertIn("--hard_drive_3_label=MiSTer", cmd)
        dlg.deleteLater()

        # no configuration of its own for this disk: only the whole disk can be started
        os.remove(os.path.join(self.configs, "default.uae"))
        dlg = gui.PlayDialog(None, cat, [mid], {"amiberry": ["amiberry"]}, game=game)
        self.assertFalse(dlg.go.isEnabled())
        dlg.deleteLater()
        app.processEvents()
        cat.db.close()


class CollectionNameTest(unittest.TestCase):
    def test_game_folders(self):
        self.assertEqual(len(whdload.game_folders(["G/A/Agony/Agony.slave", "G/A/Agony/AgonyAGA.slave"])), 1)
        self.assertEqual(len(whdload.game_folders(["DH1:WHD/A/Agony/Agony.slave", "DH1:WHD/B/Bat/Bat.slave"])), 2)

    def test_a_disk_of_games_isnt_named_after_the_first(self):
        tree = {"WHD": {"Agony": {"Agony.slave": make_slave("Agony")},
                        "Zool": {"Zool.slave": make_slave("Zool")}}}
        one = {"Agony": {"Agony.slave": make_slave("Agony"), "AgonyAGA.slave": make_slave("Agony AGA")}}
        with tempfile.TemporaryDirectory() as t:
            for name, tr in (("Games.hdf", tree), ("Agony.hdf", one)):
                with open(os.path.join(t, name), "wb") as f:
                    f.write(build(tr, volume="Work"))
            cat = Catalogue(os.path.join(t, "c.db"))
            scanner.scan([t], cat, progress=None)
            rows = {os.path.basename(r["source"]): r for r in cat.db.execute(
                "SELECT * FROM media WHERE parent_id IS NULL AND kind='hdf'")}
            self.assertEqual(rows["Games.hdf"]["whd_name"], "")
            self.assertEqual(json.loads(rows["Games.hdf"]["info"])["whd_games"], 2)
            self.assertEqual(rows["Agony.hdf"]["whd_name"], "Agony")
            self.assertIsNotNone(emulator.hard_disk(cat, [rows["Games.hdf"]["id"]]))
            _, _, skipped, _ = emulator.disk_files(cat, [rows["Games.hdf"]["id"]])
            self.assertEqual(len(skipped), 1)
            cat.db.close()

    def test_older_catalogues_are_put_right(self):
        with tempfile.TemporaryDirectory() as t:
            path = os.path.join(t, "c.db")
            cat = Catalogue(path)
            files = [{"path": p, "size": 1, "date": None, "comment": "", "protect": "", "sha1": None,
                      "is_dir": False} for p in ("DH1:WHD/A/Agony/Agony.slave", "DH1:WHD/Z/Zool/Zool.slave")]
            info = {"whd_name": "Agony", "whd_slave": "DH1:WHD/A/Agony/Agony.slave", "layout": "RDB"}
            mid = cat.add_media({"source": "/x/AmigaVision.hdf", "kind": "hdf", "status": "ok",
                                 "whd_name": "Agony", "info": info, "files": files}, number=1)
            cat.db.execute("DELETE FROM meta WHERE key='whd_collections_fixed'")
            cat.commit()
            cat.db.close()
            cat = Catalogue(path)
            m = cat.media_by_id(mid)
            self.assertEqual(m["whd_name"], "")
            self.assertEqual(json.loads(m["info"]), {"layout": "RDB", "whd_games": 2})
            cat.db.close()


if __name__ == "__main__":
    unittest.main()
