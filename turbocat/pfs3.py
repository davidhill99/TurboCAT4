"""Read-only PFS3 (Professional File System 3) reader.

PFS3 is the filesystem most big Amiga hard-disk setups use (AmigaVision, ClassicWB and many
WHDLoad installs). amitools reads only OFS/FFS, so this walks PFS3's own structures, following the
layout in the open-source pfs3aio sources:

- block 0 holds the DosType ("PFS\\1", "PFS\\2", "PFS\\3", "PDS\\3", ...), block 2 the root block.
- Metadata lives in "reserved blocks" (usually 1024 bytes, so two 512-byte sectors). Every block
  number on disk counts sectors from the start of the partition.
- Files and directories are reached through anodes: (clustersize, blocknr, next) runs of sectors.
  Anode n lives in anode block n >> 16 at slot n & 0xffff. Anode blocks are found through index
  blocks listed in the root block, or, on big partitions (MODE_SUPERINDEX), through super index
  blocks listed in the root block extension.
- A directory's anode chain gives its directory blocks; each holds packed variable-size entries.
- Files over 4 GB (MODE_LARGEFILE) keep size bits 32-47 in the entry's extra fields.

Nothing is ever written.
"""

import datetime
import struct
from functools import lru_cache

AMIGA_EPOCH = datetime.datetime(1978, 1, 1)

# DosTypes that use this layout (first three bytes of block 0)
PFS_TAGS = (b"PFS", b"PDS", b"AFS")

# root block options
MODE_HARDDISK = 1
MODE_SPLITTED_ANODES = 2
MODE_DIR_EXTENSION = 4
MODE_DELDIR = 8
MODE_SIZEFIELD = 16
MODE_EXTENSION = 32
MODE_DATESTAMP = 64
MODE_SUPERINDEX = 128
MODE_SUPERDELDIR = 256
MODE_EXTROVING = 512
MODE_LONGFN = 1024
MODE_LARGEFILE = 2048

ROOTBLOCK = 2
ANODE_ROOTDIR = 5

# reserved block ids
ID_DIRBLOCK = b"DB"
ID_ANODEBLOCK = b"AB"
ID_INDEXBLOCK = b"IB"
ID_SUPERBLOCK = b"SB"
ID_EXTENSION = b"EX"

# directory entry types
ST_FILE = -3
ST_USERDIR = 2
ST_SOFTLINK = 3
ST_LINKDIR = 4
ST_LINKFILE = -4
ST_ROLLOVERFILE = -16

MAX_CHAIN = 50_000_000         # anodes in one chain: far past any real disk, stops a loop


class PFS3Error(Exception):
    pass


def is_pfs(block0: bytes) -> bool:
    return block0[:3] in PFS_TAGS and block0[3:4] in (b"\x01", b"\x02", b"\x03")


def _date(day, minute, tick):
    try:
        return AMIGA_EPOCH + datetime.timedelta(days=day, minutes=minute, seconds=tick / 50)
    except (OverflowError, ValueError):
        return None


def protect_str(mask: int) -> str:
    """The protection bits as amitools writes them for OFS/FFS ("hsparwed" style)."""
    from amitools.fs.ProtectFlags import ProtectFlags
    return ProtectFlags(mask).short_str()


class Entry:
    __slots__ = ("name", "type", "anode", "size", "date", "protect", "comment")

    def __init__(self, name, type_, anode, size, date, protect, comment):
        self.name, self.type, self.anode, self.size = name, type_, anode, size
        self.date, self.protect, self.comment = date, protect, comment

    @property
    def is_dir(self):
        return self.type == ST_USERDIR

    @property
    def is_file(self):
        return self.type in (ST_FILE, ST_ROLLOVERFILE)


class PFS3Volume:
    """A PFS3 partition, read through read_sectors(first, count) -> bytes (count sectors of
    sector_size bytes, counted from the start of the partition)."""

    def __init__(self, read_sectors, sector_size=512, num_sectors=None):
        self._read = read_sectors
        self.sector_size = sector_size
        self.num_sectors = num_sectors
        self.dostype = self._sectors(0, 1)[:4]
        if not is_pfs(self.dostype):
            raise PFS3Error(f"not a PFS3 partition (DosType {self.dostype!r})")
        root = self._sectors(ROOTBLOCK, 1)
        if len(root) < 512:
            raise PFS3Error("root block missing")
        (self.disktype, self.options, self.datestamp, cday, cmin, ctick, _prot) = \
            struct.unpack(">IIIHHHH", root[:20])
        if self.disktype >> 8 not in (0x504653, 0x504453, 0x414653):
            raise PFS3Error(f"bad root block (disk type {self.disktype:#010x})")
        self.created = _date(cday, cmin, ctick)
        nl = min(root[20], 31)
        self.name = root[21:21 + nl].decode("latin-1")
        (self.lastreserved, self.firstreserved, _rfree, self.rbs, _rclus) = \
            struct.unpack(">IIIHH", root[52:68])
        (self.blocksfree, _always, _rov, self.deldir, self.disksize, self.extension) = \
            struct.unpack(">6I", root[68:92])
        if self.rbs < 512 or self.rbs % sector_size or self.rbs > 32768:
            raise PFS3Error(f"bad reserved block size {self.rbs}")
        self.rsec = self.rbs // sector_size                 # sectors per reserved block
        root = self._sectors(ROOTBLOCK, self.rsec)
        self._root = root
        self.ipb = (self.rbs - 12) // 4                     # entries per index block
        self.apb = (self.rbs - 16) // 12                    # anodes per anode block
        self.split = bool(self.options & MODE_SPLITTED_ANODES)
        self.dir_ext = bool(self.options & MODE_DIR_EXTENSION)
        self.large_file = bool(self.options & MODE_LARGEFILE)
        self.superindex = []
        if self.options & MODE_SUPERINDEX:
            if not (self.options & MODE_EXTENSION) or not self.extension:
                raise PFS3Error("super index mode without a root block extension")
            ext = self.reserved(self.extension, ID_EXTENSION)
            self.superindex = list(struct.unpack(">16I", ext[64:128]))
            self.indexblocks = []
        else:
            # small root block: 5 bitmap index entries, then 99 index block numbers
            n = (self.rbs - 116) // 4
            self.indexblocks = list(struct.unpack(f">{n}I", root[116:116 + 4 * n]))
        self.skipped_links = 0
        self.errors = []

    # ------------------------------------------------------------ blocks

    def _sectors(self, first, count):
        if first < 0 or (self.num_sectors is not None and first + count > self.num_sectors):
            raise PFS3Error(f"block {first} is outside the partition")
        data = self._read(first, count)
        if len(data) < count * self.sector_size:
            raise PFS3Error(f"block {first} could not be read (image too short)")
        return data

    @lru_cache(maxsize=8192)
    def reserved(self, blocknr, want_id=None):
        if blocknr == 0:
            raise PFS3Error("reference to block 0 (missing index or anode block)")
        d = self._sectors(blocknr, self.rsec)
        if want_id and d[:2] != want_id:
            raise PFS3Error(f"block {blocknr} is {d[:2]!r}, expected a {want_id.decode()} block")
        return d

    def _index(self, blocknr, i, want_id):
        d = self.reserved(blocknr, want_id)
        o = 12 + 4 * i
        return struct.unpack(">I", d[o:o + 4])[0]

    def anode_block(self, seqnr):
        ipb = self.ipb
        if self.superindex:
            s, rest = divmod(seqnr, ipb * ipb)
            if s >= len(self.superindex):
                raise PFS3Error(f"anode block {seqnr} is past the super index")
            ib = self._index(self.superindex[s], rest // ipb, ID_SUPERBLOCK)
        else:
            i = seqnr // ipb
            if i >= len(self.indexblocks):
                raise PFS3Error(f"anode block {seqnr} is past the index")
            ib = self.indexblocks[i]
        return self._index(ib, seqnr % ipb, ID_INDEXBLOCK)

    def anode(self, nr):
        """(clustersize, blocknr, next) of anode nr."""
        if self.split:
            seqnr, off = nr >> 16, nr & 0xFFFF
        else:
            seqnr, off = divmod(nr, self.apb)
        if off >= self.apb:
            raise PFS3Error(f"bad anode number {nr:#x}")
        d = self.reserved(self.anode_block(seqnr), ID_ANODEBLOCK)
        o = 16 + 12 * off
        return struct.unpack(">III", d[o:o + 12])

    def chain(self, nr):
        """The (clustersize, blocknr) runs of anode chain nr."""
        seen = set()
        while nr:
            if nr in seen or len(seen) > MAX_CHAIN:
                raise PFS3Error(f"anode chain loops at {nr:#x}")
            seen.add(nr)
            size, blk, nxt = self.anode(nr)
            yield size, blk
            nr = nxt

    # ------------------------------------------------------------ directories

    def list_dir(self, anodenr):
        out = []
        for size, blk in self.chain(anodenr):
            for i in range(size):
                d = self.reserved(blk + i * self.rsec, ID_DIRBLOCK)
                out += self._entries(d)
        return out

    def _entries(self, d):
        out, pos, end = [], 20, len(d)
        while pos + 19 < end:
            nxt = d[pos]
            if nxt == 0:
                break
            if nxt < 20 or pos + nxt > end:
                raise PFS3Error("damaged directory entry")
            e = d[pos:pos + nxt]
            type_ = struct.unpack(">b", e[1:2])[0]
            anode, fsize, cday, cmin, ctick = struct.unpack(">IIHHH", e[2:16])
            prot, nl = e[16], e[17]
            name = e[18:18 + nl].decode("latin-1")
            cl = e[18 + nl] if 18 + nl < nxt else 0
            comment = e[19 + nl:19 + nl + cl].decode("latin-1")
            base = 19 + nl + cl
            base += base & 1
            if self.dir_ext and nxt >= base + 2:
                extra = self._extra(e)
                prot |= extra[1] & 0xFFFFFF00
                if self.large_file:
                    fsize |= extra[4] << 32
            out.append(Entry(name, type_, anode, fsize, _date(cday, cmin, ctick), prot, comment))
            pos += nxt
        return out

    @staticmethod
    def _extra(e):
        """The extra fields at the end of an entry: (link, prot, virtualsize, rollpointer,
        fsizex). Stored backwards from the end, a flags word saying which are present."""
        n = len(e)
        flags = struct.unpack(">H", e[n - 2:n])[0]
        pos = n - 2
        words = []
        for i in range(11):
            w = 0
            if flags & (1 << i) and pos >= 20:
                pos -= 2
                w = struct.unpack(">H", e[pos:pos + 2])[0]
            words.append(w)
        return ((words[0] << 16) | words[1], (words[4] << 16) | words[5],
                (words[6] << 16) | words[7], (words[8] << 16) | words[9], words[10])

    def walk(self, anodenr=ANODE_ROOTDIR, prefix="", depth=0):
        """(path, Entry) for everything below a directory, sorted by name, parents first.
        Hard and soft links are skipped (counted in skipped_links). A damaged directory below
        the root is skipped and its error kept in errors; damage at the root raises PFS3Error."""
        if depth > 100:
            raise PFS3Error(f"directories nested too deep at {prefix}")
        try:
            entries = self.list_dir(anodenr)
        except PFS3Error as ex:
            if depth == 0:
                raise
            self.errors.append(f"folder {prefix.rstrip('/')} unreadable: {ex}")
            return
        for e in sorted(entries, key=lambda e: e.name.lower()):
            path = prefix + e.name
            if e.is_dir:
                yield path, e
                yield from self.walk(e.anode, path + "/", depth + 1)
            elif e.is_file:
                yield path, e
            else:
                self.skipped_links += 1

    # ------------------------------------------------------------ files

    def read_file(self, e: Entry) -> bytes:
        left = e.size
        parts = []
        for size, blk in self.chain(e.anode):
            if left <= 0:
                break
            n = min(size, -(-left // self.sector_size))
            chunk = self._sectors(blk, n)
            parts.append(chunk[:left])
            left -= len(parts[-1])
        if left > 0:
            raise PFS3Error(f"file is {e.size} bytes but its blocks hold only {e.size - left}")
        return b"".join(parts)


def open_blkdev(blk) -> PFS3Volume:
    """A PFS3Volume on an amitools block device (a partition from an RDB, or a whole image)."""
    raw = getattr(blk, "raw_blkdev", None)
    if raw is not None and hasattr(blk, "blk_off"):          # PartBlockDevice
        spb, off = blk.sec_per_blk, blk.blk_off

        def read(first, count):
            return raw.read_block(off + first * spb, num_blks=count * spb)
    else:                                                    # RawBlockDevice
        def read(first, count):
            return blk.read_block(first, num_blks=count)
    return PFS3Volume(read, blk.block_bytes, getattr(blk, "num_blocks", None))
