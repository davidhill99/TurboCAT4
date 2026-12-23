"""AGS (Amiga Game Selector) for WinUAE: its settings file sits in the WinUAE folder, beside the
AGS_UAE folder of hard disk images, with Windows-style relative paths (.\\AGS_UAE\\Games.hdf).
Play finds it from any of the images and writes a copy whose drive and ROM paths are absolute,
so it starts the whole AGS set-up wherever the copy is, on Linux and macOS as well as Windows."""
import os
import tempfile
import unittest
from unittest import mock

from turbocat import emulator

AGS = r"""use_gui=no
win32.rom_path=./
kickstart_rom_file=.\roms\AmigaForever\amiga-os-310-a1200.rom
chipset=aga
hardfile2=rw,DH0:.\AGS_UAE\Workbench.hdf,0,0,0,512,0,,uae0
uaehf0=hdf,rw,DH0:.\\AGS_UAE\\Workbench.hdf,0,0,0,512,0,,uae0
hardfile2=rw,DH4:.\AGS_UAE\Games.hdf,0,0,0,512,0,,uae2
uaehf4=hdf,rw,DH4:.\\AGS_UAE\\Games.hdf,0,0,0,512,0,,uae2
filesystem2=rw,DH6:SHARED:.\AGS_UAE\SHARED,0
uaehf6=dir,rw,DH6:SHARED:.\AGS_UAE\SHARED,0
"""


class AgsWinUAETest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = emulator.PLAY_DIR, emulator.CONFIG_DIRS, emulator.AMIBERRY_CONF
        emulator.PLAY_DIR = os.path.join(self.tmp.name, "play")
        emulator.CONFIG_DIRS = {"amiberry": [], "winuae": []}
        emulator.AMIBERRY_CONF = []
        self.wu = os.path.join(self.tmp.name, "WinUAE")
        self.ags = os.path.join(self.wu, "AGS_UAE")
        os.makedirs(os.path.join(self.ags, "SHARED"))
        os.makedirs(os.path.join(self.wu, "roms", "AmigaForever"))
        for name in ("Workbench.hdf", "Games.hdf"):
            open(os.path.join(self.ags, name), "wb").close()
        self.rom = os.path.join(self.wu, "roms", "AmigaForever", "amiga-os-310-a1200.rom")
        open(self.rom, "wb").close()
        self.cfg = os.path.join(self.wu, "AGS_UAE.uae")
        with open(self.cfg, "w") as f:
            f.write(AGS)

    def tearDown(self):
        emulator.PLAY_DIR, emulator.CONFIG_DIRS, emulator.AMIBERRY_CONF = self.old
        self.tmp.cleanup()

    def test_found_from_any_of_its_images(self):
        for name in ("Games.hdf", "Workbench.hdf"):
            self.assertEqual(emulator.configs_for("winuae", os.path.join(self.ags, name)), [self.cfg])

    def test_the_copy_has_absolute_paths_and_the_chosen_image(self):
        games = os.path.join(self.ags, "Games.hdf")
        out = open(emulator.hdf_config(self.cfg, games, games, read_only=True)).read().splitlines()
        wb = os.path.normpath(os.path.join(self.ags, "Workbench.hdf"))
        shared = os.path.normpath(os.path.join(self.ags, "SHARED"))
        self.assertIn(f"hardfile2=rw,DH0:{wb},0,0,0,512,0,,uae0", out)
        self.assertIn(f"uaehf0=hdf,rw,DH0:{wb},0,0,0,512,0,,uae0", out)
        self.assertIn(f"hardfile2=ro,DH4:{games},0,0,0,512,0,,uae2", out)
        self.assertIn(f"filesystem2=rw,DH6:SHARED:{shared},0", out)
        self.assertIn(f"uaehf6=dir,rw,DH6:SHARED:{shared},0", out)
        self.assertIn(f"kickstart_rom_file={os.path.normpath(self.rom)}", out)

    def test_full_screen_wins_over_the_set_ups_window(self):
        """AGS's file says a window (gfx_fullscreen_amiga=false); Full screen in Play must win,
        for its RTG menu screen too."""
        with open(self.cfg, "a") as f:
            f.write("gfx_fullscreen_amiga=false\ngfx_fullscreen_picasso=false\n")
        games = os.path.join(self.ags, "Games.hdf")
        out = open(emulator.hdf_config(self.cfg, games, games, read_only=True,
                                       extra=emulator.config_display("fullscreen"))).read().splitlines()
        last = {}
        for line in out:
            k, _, v = line.partition("=")
            last[k] = v
        self.assertEqual(last["gfx_fullscreen_amiga"], "fullwindow")
        self.assertEqual(last["gfx_fullscreen_picasso"], "fullwindow")

    def test_fs_uae_isnt_offered_a_set_up_with_an_rtg_card(self):
        self.assertEqual(emulator.fsuae_cant(self.cfg), "")
        with open(self.cfg, "a") as f:
            f.write("gfxcard_size=128\ngfxcard_type=ZorroIII\n")
        self.assertIn("RTG", emulator.fsuae_cant(self.cfg))

    def test_backslashes_are_folders_only_off_windows(self):
        with mock.patch.object(emulator.paths, "system", return_value="linux"):
            self.assertEqual(emulator._host_path(r".\\AGS_UAE\\Work.hdf"), "./AGS_UAE/Work.hdf")
        with mock.patch.object(emulator.paths, "system", return_value="windows"):
            self.assertEqual(emulator._host_path(r".\AGS_UAE\Work.hdf"), r".\AGS_UAE\Work.hdf")


if __name__ == "__main__":
    unittest.main()
