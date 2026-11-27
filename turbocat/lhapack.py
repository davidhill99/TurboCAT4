"""Write an LHA archive without compression (-lh0-, level 2 headers), so a WHDLoad game folder
copied out of a hard disk image can be given to Amiberry's WHDLoad booter, which takes archives
(.lha) but doesn't boot a folder."""
import os
import struct
import time


def _table():
    out = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
        out.append(c)
    return out


TABLE = _table()


def crc16(data, crc=0):
    """LHA's CRC (CRC-16/ARC)."""
    for b in data:
        crc = (crc >> 8) ^ TABLE[(crc ^ b) & 0xFF]
    return crc


def _ext(kind, data):
    return struct.pack("<HB", len(data) + 3, kind) + data


def _name(s):
    return s.encode("latin-1", "replace")


def entry(path, data=None, mtime=None):
    """One member: a file (data: bytes) or, with data None, a folder. path uses '/'."""
    folder, _, name = path.strip("/").rpartition("/")
    is_dir = data is None
    if is_dir:
        folder, name, data = path.strip("/"), "", b""
    exts = [_ext(0x00, b"\0\0"),                 # the header's own CRC, filled in below
            _ext(0x01, _name(name))]
    if folder:
        exts.append(_ext(0x02, _name(folder).replace(b"/", b"\xff") + b"\xff"))
    stream = b"".join(exts) + b"\0\0"             # each starts with its size; 0 ends the list
    head = struct.pack("<H5sIIIBBHB", 24 + len(stream), b"-lhd-" if is_dir else b"-lh0-", len(data),
                       len(data), int(mtime if mtime is not None else time.time()), 0x20, 2,
                       crc16(data), ord("A"))
    header = bytearray(head + stream)
    struct.pack_into("<H", header, 27, crc16(header))
    return bytes(header) + data


def pack(members, out_path):
    """members: [(path, bytes or None for a folder)], folders before what is in them."""
    with open(out_path + ".part", "wb") as f:
        for path, data in members:
            f.write(entry(path, data))
        f.write(b"\0")
    os.replace(out_path + ".part", out_path)
    return out_path
