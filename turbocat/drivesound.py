"""Floppy drive sounds for the copier screen, made here (no recordings): the click of the head
stepping, the rattle of a seek back to cylinder 0, and the hum of the motor.

Each is a short mono 16-bit WAV, written once to ~/.cache/turbocat/sounds; the window plays them
with Qt (QSoundEffect). Pure Python: a few thousand samples each.
"""
import math
import os
import random
import struct

from . import pictures

RATE = 22050
SOUND_DIR = os.path.join(pictures.CACHE, "sounds")
VERSION = 2                     # raise to make the sounds again after changing them here


def _wav(samples):
    data = b"".join(struct.pack("<h", max(-32767, min(32767, int(s * 32767)))) for s in samples)
    return (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, RATE, RATE * 2, 2, 16)
            + b"data" + struct.pack("<I", len(data)) + data)


def _resonator(freq, q):
    """A two-pole band-pass filter (a ringing resonance), as a function of the next input sample."""
    w = 2 * math.pi * freq / RATE
    r = 1 - w / (2 * q)
    a1, a2 = 2 * r * math.cos(w), -r * r
    gain = (1 - r * r) * 0.5
    y1 = y2 = 0.0

    def run(x):
        nonlocal y1, y2
        y = gain * x + a1 * y1 + a2 * y2
        y2, y1 = y1, y
        return y
    return run


def _tick(rnd, n, loud=1.0):
    """One stroke of the head stepper: a sharp metallic tick (noise ringing the drive's frame at a
    few kHz) on top of a short low knock, the way a 3.5" Amiga drive sounds from a metre away."""
    rings = [(_resonator(2300, 9), 1.0), (_resonator(3900, 12), 0.6), (_resonator(1250, 6), 0.7)]
    body = _resonator(190, 4)
    out = []
    for i in range(n):
        t = i / RATE
        burst = (rnd.random() * 2 - 1) * math.exp(-t * 900)          # a 1-2 ms strike
        ring = sum(f(burst) * g for f, g in rings) * math.exp(-t * 120)
        knock = body(burst * 2.5) * math.exp(-t * 60)
        out.append(loud * (ring * 7 + knock * 5))
    return out


def step():
    """One head step while writing: a tick, then the softer tick of the head settling 7 ms later."""
    rnd = random.Random(1)
    n = int(RATE * 0.06)
    out = _tick(rnd, n)
    later = int(RATE * 0.007)
    for i, s in enumerate(_tick(rnd, n - later, 0.35)):
        out[later + i] += s
    return _normalise(out, 0.75)


def seek(steps=40, every=0.006):
    """The head running back to cylinder 0 between disks: fast steps that blur into a "brrrt"."""
    rnd = random.Random(2)
    one = _tick(rnd, int(RATE * 0.03))
    n = int(RATE * (steps * every + 0.05))
    out = [0.0] * n
    for k in range(steps):
        at = int(k * every * RATE)
        for i, s in enumerate(one):
            if at + i < n:
                out[at + i] += s * (0.8 + 0.2 * rnd.random())
    return _normalise(out, 0.6)


def motor(seconds=1.0):
    """The spindle turning a disk at 300 rpm: a soft whirr of the disk rubbing its liner, swelling
    five times a second, with the faint whine of the motor. Loops cleanly."""
    rnd = random.Random(3)
    n = int(RATE * seconds)
    fade = int(RATE * 0.2)
    lo, hi, whine = _resonator(700, 1.2), _resonator(2600, 2), _resonator(1480, 40)
    raw = []
    for i in range(n + fade):
        t = i / RATE
        x = rnd.random() * 2 - 1
        rev = 1 + 0.35 * math.sin(2 * math.pi * 5 * t)               # one turn every 0.2 s
        raw.append((lo(x) * 1.0 + hi(x) * 0.5) * rev + whine(x) * 0.8)
    out = raw[:n]
    for i in range(fade):                       # cross-fade the tail into the start: no click on loop
        k = i / fade
        out[i] = raw[n + i] * (1 - k) + raw[i] * k
    return _normalise(out, 0.12)


def _normalise(samples, peak):
    top = max(abs(s) for s in samples) or 1
    return [s * peak / top for s in samples]


SOUNDS = {"step": step, "seek": seek, "motor": motor}


def files():
    """{name: path of its WAV}, made the first time."""
    os.makedirs(SOUND_DIR, exist_ok=True)
    out = {}
    for name, make in SOUNDS.items():
        path = os.path.join(SOUND_DIR, f"{name}-{VERSION}.wav")
        if not os.path.exists(path):
            tmp = path + ".part"
            with open(tmp, "wb") as f:
                f.write(_wav(make()))
            os.replace(tmp, path)
        out[name] = path
    return out


# -- A whole disk, written the way AmigaDOS would reach its blocks --------------------------------
#
# The copier picture follows the head through the disk in AmigaDOS order (boot block, the root in
# the middle of the disk, the bitmap, then each file's header and data): a click for every cylinder
# the head steps over, a whirr while it reads or writes a track. render() makes a whole disk's sound
# at once (for videos and tests); the copier itself plays the sounds below as its head moves. The clicks and whirr are the recordings of a real drive that UAE
# emulators ship (WinUAE's, also in FS-UAE and Amiberry) when one is installed; TurboCAT doesn't
# carry them itself, and falls back to the sounds made above.

import array
import glob
import wave

TRACK_TIME = 0.13        # a track read or written (a real drive takes 0.2 s): a "chud" every 0.26 s
STEP_TIME = 0.006        # head steps while seeking: close enough to blur into a "brrrt"
SETTLE = 0.012           # the head settling after a seek
START = 0.25             # the motor spinning up before the first track
MAX_DISK = 15.0          # no disk takes longer than this on screen
CLICK = 0.4              # a step's click against the motor's whirr
LEVEL = 0.7              # the loudest moment of a disk's sound (1 = full scale)
STEP_ONE = 1.6           # a single step to the next cylinder: the drive's "chud"
SEEK_SOFT = 0.35         # the steps in the middle of a seek, against its first and last


def _sample_dirs():
    home = os.path.expanduser("~")
    pats = [
        "/usr/share/fs-uae/floppy_sounds", "/usr/local/share/fs-uae/floppy_sounds",
        "/usr/share/amiberry/data/floppy_sounds", "/usr/share/amiberry/floppy_sounds",
        "/usr/local/share/amiberry/data/floppy_sounds", "/opt/amiberry/data/floppy_sounds",
        home + "/Amiberry/data/floppy_sounds", home + "/amiberry/data/floppy_sounds",
        home + "/.local/share/lutris/runners/fs-uae/share/fs-uae/floppy_sounds",
        "/var/lib/flatpak/app/*/*/*/*/files/share/amiberry/data/floppy_sounds",
        home + "/.local/share/flatpak/app/*/*/*/*/files/share/amiberry/data/floppy_sounds",
        "/var/lib/flatpak/app/*/*/*/*/files/share/fs-uae/floppy_sounds",
        home + "/.local/share/flatpak/app/*/*/*/*/files/share/fs-uae/floppy_sounds",
        "/Applications/FS-UAE*.app/Contents/Resources/share/fs-uae/floppy_sounds",
        "/Applications/Amiberry*.app/Contents/Resources/data/floppy_sounds",
        "C:/Program Files*/WinUAE/uae_data", "C:/Program Files*/FS-UAE/*/share/fs-uae/floppy_sounds",
        "C:/Program Files*/Amiberry/data/floppy_sounds",
    ]
    for pat in pats:
        for d in sorted(glob.glob(pat)):
            if os.path.isfile(os.path.join(d, "drive_click.wav")):
                yield d


def _read_wav(path):
    """(rate, mono floats) of a 16-bit WAV."""
    with wave.open(path) as w:
        rate, ch = w.getframerate(), w.getnchannels()
        if w.getsampwidth() != 2:
            raise ValueError("not 16-bit")
        a = array.array("h", w.readframes(w.getnframes()))
    if ch > 1:
        a = a[::ch]
    return rate, [s / 32768 for s in a]


_VOICE = None


def voice():
    """The drive's sounds: {"rate", "click", "spin", "startup", "from"}: a real drive's recordings
    from an installed emulator when there is one, otherwise the ones made here."""
    global _VOICE
    if _VOICE is None:
        for d in _sample_dirs():
            try:
                rate, click = _read_wav(os.path.join(d, "drive_click.wav"))
                r2, spin = _read_wav(os.path.join(d, "drive_spin.wav"))
                startup = None
                if os.path.isfile(os.path.join(d, "drive_startup.wav")):
                    r3, startup = _read_wav(os.path.join(d, "drive_startup.wav"))
                    startup = startup if r3 == rate else None
                if r2 == rate and click and spin:
                    _VOICE = {"rate": rate, "click": click, "spin": spin, "startup": startup, "from": d}
                    break
            except Exception:
                continue
        if _VOICE is None:
            _VOICE = {"rate": RATE, "click": step(), "spin": motor(0.2), "startup": None, "from": ""}
    return _VOICE


def visit_tracks(order, sectors):
    """The tracks (0-159: cylinder * 2 + side) the head reaches, in order, from the blocks in the
    order AmigaDOS reaches them. Each track is reached once, when first needed."""
    out, seen = [], set()
    for b in order:                     # each track once, when first needed: DOS buffers what it
        t = b // sectors                # has read, so the head doesn't chase every block
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def plan(tracks, speed=1.0):
    """The head's path for a disk: (visits [(seconds, track)], clicks [(seconds, loudness)], total).
    Starts and ends on cylinder 0, the way a drive is left. speed > 1 runs it faster."""
    visits, clicks = [], []
    t, cyl = START, 0

    def seek_to(c):
        nonlocal t, cyl
        if c != cyl:
            n = abs(c - cyl)
            for k in range(n):                  # a fast seek buzzes: firm at its ends, soft between
                clicks.append((t, STEP_ONE if n == 1 else 1.0 if k == 0 else 0.8 if k == n - 1 else SEEK_SOFT))
                t += STEP_TIME
            t += SETTLE
            cyl = c

    for tr in tracks:
        seek_to(tr // 2)
        visits.append((t, tr))
        t += TRACK_TIME
    seek_to(0)
    total = t + 0.1
    scale = min(1.0, MAX_DISK / total) / max(1.0, speed)
    return ([(a * scale, tr) for a, tr in visits], [(a * scale, g) for a, g in clicks], total * scale)


def render(clicks, total, v=None):
    """The sound of one disk: the motor's whirr all through, a click at each step (a new click
    cuts the last one short, as a drive's head does). Returns WAV bytes."""
    v = v or voice()
    rate = v["rate"]
    n = int(total * rate) + 1
    spin = v["spin"]
    out = (spin * (n // len(spin) + 1))[:n]
    out = [s * 0.55 for s in out]
    if v["startup"]:
        st = v["startup"][:n]
        out[:len(st)] = [a * 0.3 + b * 0.6 for a, b in zip(out, st)]
    click = v["click"]
    clicks = [c if isinstance(c, tuple) else (c, 1.0) for c in clicks]
    starts = [(int(c * rate), g) for c, g in clicks] + [(n, 0)]
    for (a, g), (b, _) in zip(starts, starts[1:]):
        b = min(b, a + len(click), n)
        if b > a:
            k = CLICK * g
            out[a:b] = [x + c * k for x, c in zip(out[a:b], click)]
    k = LEVEL / (max(map(abs, out)) or 1)              # every disk as loud as the next
    data = array.array("h", (max(-32767, min(32767, int(s * k * 32767))) for s in out)).tobytes()
    return (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
            + b"data" + struct.pack("<I", len(data)) + data)


# -- Sounds played as the copier's head moves ------------------------------------------------------
#
# The copier triggers these as its picture moves the head, so the sound can't drift from what is
# shown: a seek of n cylinders (n = 1 is the single "chud" of stepping to the next cylinder), and
# the motor's spin, looped while a disk is written. Seeks are made for a few lengths; a jump plays
# the nearest one.

SEEK_LENGTHS = [1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 24, 32, 40, 48, 64, 80]


def seek_length(n):
    """The made seek nearest to a jump of n cylinders."""
    return min(SEEK_LENGTHS, key=lambda q: abs(q - n))


def _effect_wav(samples, rate, k):
    data = array.array("h", (max(-32767, min(32767, int(s * k * 32767))) for s in samples)).tobytes()
    return (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
            + b"data" + struct.pack("<I", len(data)) + data)


def effect_files():
    """{"spin": path, "startup": path or None, "seek": {n: path}}: WAVs for the copier to play,
    at one shared level (a single step peaks at LEVEL), made once in the cache."""
    v = voice()
    rate, click = v["rate"], v["click"]
    k = LEVEL / ((max(map(abs, click)) or 1) * CLICK * STEP_ONE)
    tag = "real" if v["from"] else "made"
    folder = os.path.join(SOUND_DIR, f"drive-{VERSION}-{tag}")
    os.makedirs(folder, exist_ok=True)

    def made(name, samples):
        path = os.path.join(folder, name + ".wav")
        if not os.path.exists(path):
            with open(path + ".part", "wb") as f:
                f.write(_effect_wav(samples, rate, k))
            os.replace(path + ".part", path)
        return path

    out = {"spin": made("spin", [s * 0.55 for s in v["spin"]]),
           "startup": made("startup", [s * 0.6 for s in v["startup"]]) if v["startup"] else None,
           "seek": {}}
    for n in SEEK_LENGTHS:
        length = int(((n - 1) * STEP_TIME) * rate) + len(click)
        samples = [0.0] * length
        for i in range(n):
            g = STEP_ONE if n == 1 else 1.0 if i == 0 else 0.8 if i == n - 1 else SEEK_SOFT
            at = int(i * STEP_TIME * rate)
            end = min(length, at + len(click), int((i + 1) * STEP_TIME * rate) if i < n - 1 else length)
            for j in range(at, end):
                samples[j] += click[j - at] * CLICK * g
        out["seek"][n] = made(f"seek-{n}", samples)
    return out
