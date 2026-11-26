"""Build small PFS3 partition images for the tests, following the pfs3aio on-disk layout (the same
layout the real AmigaVision disks were checked against): 512-byte sectors, 1024-byte reserved
blocks, split anodes, root directory at anode 5.

build(tree) -> bytes. tree maps names to file contents (bytes), to sub-trees (dict) for
directories, or to File(...) for a file with a comment, protection bits or a faked size.
"""
import struct
from dataclasses import dataclass

SECTOR, RBS = 512, 1024
RSEC = RBS // SECTOR
IPB = (RBS - 12) // 4          # index entries per index block
APB = (RBS - 16) // 12         # anodes per anode block

MODE_HARDDISK, MODE_SPLITTED_ANODES, MODE_DIR_EXTENSION = 1, 2, 4
MODE_EXTENSION, MODE_DATESTAMP, MODE_SUPERINDEX, MODE_LARGEFILE = 32, 64, 128, 2048


@dataclass
class File:
    data: bytes = b""
    comment: str = ""
    protect: int = 0               # full 32-bit AmigaDOS protection mask
    size: int = None               # listed size, if not len(data) (for a >4 GB entry)
    day: int = 16000               # days since 1978-01-01 (2021-10-23)
    minute: int = 600
    tick: int = 100


class Builder:
    def __init__(self, sectors, superindex=False, dir_ext=True, large_file=False, run=0,
                 dir_capacity=None, first_anode_block=0):
        self.img = bytearray(sectors * SECTOR)
        self.superindex, self.dir_ext, self.large_file = superindex, dir_ext, large_file
        self.run = run                     # >0: split file data into runs this many sectors long
        self.dir_capacity = dir_capacity   # >0: entries per directory block (forces chains)
        self.next_res = 4                  # reserved blocks from sector 4, after the root
        self.reserved_end = sectors // 4
        self.next_data = self.reserved_end
        self.anodes = {}                   # anodenr -> (clustersize, blocknr, next)
        self.seq = first_anode_block       # anode block sequence number in use
        self.slot = 6 if first_anode_block == 0 else 0   # 0-5 reserved, 5 = root directory

    # ---- allocation
    def res_block(self):
        b = self.next_res
        self.next_res += RSEC
        assert self.next_res <= self.reserved_end, "reserved area full"
        return b

    def data_blocks(self, n):
        b = self.next_data
        self.next_data += n
        assert self.next_data * SECTOR <= len(self.img), "image full"
        return b

    def new_anode(self):
        if self.slot >= APB:
            self.seq, self.slot = self.seq + 1, 0
        nr = (self.seq << 16) | self.slot
        self.slot += 1
        return nr

    def chain(self, runs, first=None):
        """Anode chain over [(clustersize, blocknr)]; returns its first anode number."""
        nrs = [first if (i == 0 and first is not None) else self.new_anode()
               for i in range(len(runs))]
        for i, (size, blk) in enumerate(runs):
            self.anodes[nrs[i]] = (size, blk, nrs[i + 1] if i + 1 < len(nrs) else 0)
        return nrs[0] if nrs else 0

    def put(self, blk, data):
        self.img[blk * SECTOR:blk * SECTOR + len(data)] = data

    # ---- entries
    def entry(self, type_, name, anode, f: File):
        nm, cm = name.encode("latin-1"), f.comment.encode("latin-1")
        e = bytearray(struct.pack(">BbIIHHHBB", 0, type_, anode, (f.size or len(f.data)) & 0xFFFFFFFF,
                                  f.day, f.minute, f.tick, f.protect & 0xFF, len(nm)))
        e += nm + bytes([len(cm)]) + cm
        if len(e) & 1:
            e += b"\0"
        if self.dir_ext:
            # extra fields: link(2 words) uid gid prot(2) virtualsize(2) rollpointer(2) fsizex
            words = [0] * 11
            words[4], words[5] = f.protect >> 16 & 0xFFFF, f.protect & 0xFF00
            if self.large_file and f.size:
                words[10] = f.size >> 32
            flags = 0
            stored = []
            for i, w in enumerate(words):
                if w:
                    flags |= 1 << i
                    stored.append(w)
            # stored backwards from the end: the first present field sits just before the flags
            for w in reversed(stored):
                e += struct.pack(">H", w)
            e += struct.pack(">H", flags)
        e[0] = len(e)
        return bytes(e)

    def write_dir(self, tree, anodenr, parent):
        entries = []
        for name, item in tree.items():
            if isinstance(item, dict):
                sub = self.new_anode()
                entries.append(self.entry(2, name, sub, File(day=15000)))
                self.write_dir(item, sub, anodenr)
            else:
                f = item if isinstance(item, File) else File(item)
                entries.append(self.entry(-3, name, self.write_data(f.data), f))
        # pack entries into directory blocks
        blocks, cur = [], []
        for e in entries:
            room = RBS - 20 - 1 - sum(len(x) for x in cur)
            if cur and (len(e) > room or (self.dir_capacity and len(cur) >= self.dir_capacity)):
                blocks.append(cur)
                cur = []
            cur.append(e)
        blocks.append(cur)
        runs = []
        for b in blocks:
            blk = self.res_block()
            d = bytearray(RBS)
            d[0:2] = b"DB"
            struct.pack_into(">II", d, 12, anodenr, parent)
            pos = 20
            for e in b:
                d[pos:pos + len(e)] = e
                pos += len(e)
            self.put(blk, d)
            runs.append((1, blk))
        self.chain(runs, first=anodenr)

    def write_data(self, data):
        if not data:
            return 0
        n = -(-len(data) // SECTOR)
        start = self.data_blocks(n)
        self.put(start, data)
        step = self.run or n
        runs = [(min(step, n - i), start + i) for i in range(0, n, step)]
        return self.chain(runs)

    # ---- the whole partition
    def finish(self, volume):
        # anode blocks
        by_seq = {}
        for nr, a in self.anodes.items():
            by_seq.setdefault(nr >> 16, {})[nr & 0xFFFF] = a
        ab_blocks = {}
        for seq, slots in by_seq.items():
            blk = self.res_block()
            d = bytearray(RBS)
            d[0:2] = b"AB"
            struct.pack_into(">I", d, 8, seq)
            for off, (size, bnr, nxt) in slots.items():
                struct.pack_into(">III", d, 16 + 12 * off, size, bnr, nxt)
            self.put(blk, d)
            ab_blocks[seq] = blk
        # index blocks
        ib_blocks = {}
        for seq, blk in ab_blocks.items():
            i = seq // IPB
            if i not in ib_blocks:
                ib_blocks[i] = self.res_block()
                d = bytearray(RBS)
                d[0:2] = b"IB"
                struct.pack_into(">I", d, 8, i)
                self.put(ib_blocks[i], d)
            struct.pack_into(">I", self.img, ib_blocks[i] * SECTOR + 12 + 4 * (seq % IPB), blk)
        options = MODE_HARDDISK | MODE_SPLITTED_ANODES | MODE_EXTENSION | MODE_DATESTAMP
        options |= MODE_DIR_EXTENSION if self.dir_ext else 0
        options |= MODE_LARGEFILE if self.large_file else 0
        ext = self.res_block()
        e = bytearray(RBS)
        e[0:2] = b"EX"
        root = bytearray(RBS)
        if self.superindex:
            options |= MODE_SUPERINDEX
            sbs = {}
            for i, blk in ib_blocks.items():
                s = i // IPB
                if s not in sbs:
                    sbs[s] = self.res_block()
                    d = bytearray(RBS)
                    d[0:2] = b"SB"
                    struct.pack_into(">I", d, 8, s)
                    self.put(sbs[s], d)
                    struct.pack_into(">I", e, 64 + 4 * s, sbs[s])
                struct.pack_into(">I", self.img, sbs[s] * SECTOR + 12 + 4 * (i % IPB), blk)
        else:
            for i, blk in ib_blocks.items():
                struct.pack_into(">I", root, 116 + 4 * i, blk)
        self.put(ext, e)
        nm = volume.encode("latin-1")
        struct.pack_into(">IIIHHHH", root, 0, 0x50465301, options, 1, 16000, 0, 0, 0)
        root[20] = len(nm)
        root[21:21 + len(nm)] = nm
        struct.pack_into(">IIIHH", root, 52, self.reserved_end - 1, 2, 0, RBS, RSEC)
        struct.pack_into(">6I", root, 68, 0, 0, 0, 0, len(self.img) // SECTOR, ext)
        self.put(2, root)
        self.img[0:4] = b"PFS\x01"
        return bytes(self.img)


def build(tree, volume="Test", sectors=4096, **kw):
    b = Builder(sectors, **kw)
    b.write_dir(tree, 5, 0)
    return b.finish(volume)
