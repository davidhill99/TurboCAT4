"""Show in folder: open the file manager with the file itself picked out, so it needn't be looked
for among thousands of others."""
import os
import subprocess
import sys
from pathlib import Path

from . import paths


def command(path, platform=None):
    """What to run to show this file, picked out, in the system's file manager."""
    platform = platform or sys.platform
    if platform.startswith("win"):
        # One string: Explorer wants the quotes round the path only, after /select,
        return f'explorer /select,"{path}"'
    if platform == "darwin":
        return ["open", "-R", path]
    # Linux: the call every main file manager answers (Nemo, Nautilus, Dolphin, Caja, Thunar).
    # dbus-send splits its list at commas, so a comma in the path is written as %2C.
    uri = Path(path).as_uri().replace(",", "%2C")
    return ["dbus-send", "--session", "--print-reply", "--reply-timeout=4000",
            "--dest=org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
            "org.freedesktop.FileManager1.ShowItems", f"array:string:{uri}", "string:"]


def show(path):
    """Show the file picked out in its folder. False if that isn't possible here: the caller then
    just opens the folder."""
    path = os.path.abspath(path)
    if not os.path.exists(path):
        return False
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(command(path))         # (Explorer's exit code says nothing useful)
            return True
        return subprocess.run(command(path), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=6,
                              env=paths.outside_env()).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
