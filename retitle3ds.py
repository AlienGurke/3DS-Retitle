#!/usr/bin/env python3
"""retitle3ds - give a decrypted 3DS game (.3ds or .cia) its own title ID so it can be
installed next to the original.

What it changes (everything else stays byte for byte):
  1. the title ID in the NCSD/NCCH headers and the exheader (and in TMD and ticket of a CIA)
  2. exheader flag "SD application" (byte 0x0D, bit 1) - a .3ds made from a game card lacks
     it, and a CIA built from it then stays black on a real 3DS
  3. the unique ID in the RomFS file /.crr/static.crr (body, offset 0x340) - the system's RO
     service only loads the game's code modules (CRO) when it matches the running title;
     games with CROs (e.g. Pokemon X/Y/ORAS/SM/USUM) hang on a black screen otherwise
  4. optionally the game's name in its icon (SMDH) - shown on the HOME Menu, in the Activity
     Log, Data Management, FBI, Checkpoint, ...
and recomputes every hash that covers these bytes (exheader, ExeFS, RomFS IVFC levels,
TMD content hash). Signatures are not redone: needs a 3DS with custom firmware (Luma).

The input must be decrypted (NCCH "NoCrypto"). The output is a new file; the input is not
touched.

usage: retitle3ds IN OUT --tid 000400000E11C400 [--name "Pokemon Rascal Ruby"]
"""
import argparse
import hashlib
import os
import shutil
import struct
import sys

MEDIA = 0x200


def die(msg):
    sys.exit("error: " + msg)


class Ncch:
    """an NCCH at file offset `base` of the open file `f`"""

    def __init__(self, f, base):
        self.f, self.base = f, base
        f.seek(base)
        self.hdr = bytearray(f.read(0x200))
        if self.hdr[0x100:0x104] != b"NCCH":
            die("no NCCH at 0x%X" % base)
        if not self.hdr[0x18F] & 0x04:
            die("the game is encrypted - decrypt it first (e.g. GodMode9 'Decrypt file')")
        self.tid = struct.unpack_from("<Q", self.hdr, 0x108)[0]
        self.exefs = struct.unpack_from("<II", self.hdr, 0x1A0)
        self.romfs = struct.unpack_from("<II", self.hdr, 0x1B0)
        self.exh_size = struct.unpack_from("<I", self.hdr, 0x180)[0]

    def write_hdr(self):
        self.f.seek(self.base)
        self.f.write(self.hdr)

    # --- exheader: title ID fields, SD flag, hash
    def patch_exheader(self, old, new):
        f = self.f
        f.seek(self.base + 0x200)
        exh = bytearray(f.read(0x800))
        hits = 0
        for off in (0x1C8, 0x200):          # system info jump ID, ACI program ID
            if struct.unpack_from("<Q", exh, off)[0] == old:
                struct.pack_into("<Q", exh, off, new)
                hits += 1
        exh[0x0D] |= 0x02                    # SD application
        f.seek(self.base + 0x200)
        f.write(exh)
        self.hdr[0x160:0x180] = hashlib.sha256(bytes(exh[: self.exh_size])).digest()
        return hits

    # --- ExeFS: name in the icon
    def patch_icon_name(self, name):
        off, size = self.exefs
        if not size:
            return False
        f = self.f
        ebase = self.base + off * MEDIA
        f.seek(ebase)
        eh = bytearray(f.read(0x200))
        for i in range(10):
            fname = eh[i * 16 : i * 16 + 8].rstrip(b"\0")
            if fname != b"icon":
                continue
            o, s = struct.unpack_from("<II", eh, i * 16 + 8)
            f.seek(ebase + 0x200 + o)
            smdh = bytearray(f.read(s))
            if smdh[:4] != b"SMDH":
                return False
            set_smdh_name(smdh, name)
            f.seek(ebase + 0x200 + o)
            f.write(smdh)
            eh[0xC0 + (9 - i) * 32 : 0xC0 + (10 - i) * 32] = hashlib.sha256(smdh).digest()
            f.seek(ebase)
            f.write(eh)
            hregion = struct.unpack_from("<I", self.hdr, 0x1A8)[0] * MEDIA
            f.seek(ebase)
            self.hdr[0x1C0:0x1E0] = hashlib.sha256(f.read(hregion)).digest()
            return bytes(smdh)
        return False

    # --- RomFS: /.crr/static.crr unique ID
    def patch_crr(self, new):
        off, size = self.romfs
        if not size:
            return "no RomFS"
        f = self.f
        R = self.base + off * MEDIA
        hregion = struct.unpack_from("<I", self.hdr, 0x1B8)[0] * MEDIA
        f.seek(R)
        sb = bytearray(f.read(hregion))
        if sb[:4] != b"IVFC":
            die("RomFS without IVFC header")
        mhs = struct.unpack_from("<I", sb, 8)[0]
        lv = [struct.unpack_from("<QQI", sb, 0xC + i * 0x18) for i in range(3)]
        al = lambda x, s: (x + s - 1) // s * s
        l3 = al(0x60 + mhs, 1 << lv[2][2])
        l1 = al(l3 + lv[2][1], 1 << lv[0][2])
        l2 = al(l1 + lv[0][1], 1 << lv[1][2])
        phys = [l1, l2, l3]
        loc = find_romfs_file(f, R + l3, "/.crr/static.crr")
        if not loc:
            return "no /.crr/static.crr (game without CRO modules - nothing to do)"
        foff, fsize = loc
        f.seek(foff)
        crr = f.read(0x360)
        if crr[:4] != b"CRR0" or fsize < 0x360:
            return "static.crr has an unknown layout - not changed"
        oldu = struct.unpack_from("<I", crr, 0x340)[0]
        newu = new & 0xFFFFFFFF
        mask, pattern = struct.unpack_from("<II", crr, 0x20)
        if newu & mask != pattern:
            print("warning: new ID does not fit the CRR certificate (mask %08X pattern %08X)" % (mask, pattern))
        f.seek(foff + 0x340)
        f.write(struct.pack("<I", newu))

        def blk(li, i):
            bs = 1 << lv[li][2]
            f.seek(R + phys[li] + i * bs)
            b = f.read(min(bs, lv[li][1] - i * bs))
            return b + b"\0" * (bs - len(b))

        # each level holds the hashes of the blocks of the level below (hash first: blk() seeks)
        i3 = (foff + 0x340 - (R + l3)) >> lv[2][2]
        d = hashlib.sha256(blk(2, i3)).digest()
        f.seek(R + l2 + i3 * 32)
        f.write(d)
        i2 = (i3 * 32) >> lv[1][2]
        d = hashlib.sha256(blk(1, i2)).digest()
        f.seek(R + l1 + i2 * 32)
        f.write(d)
        i1 = (i2 * 32) >> lv[0][2]
        sb[0x60 + i1 * 32 : 0x60 + i1 * 32 + 32] = hashlib.sha256(blk(0, i1)).digest()
        f.seek(R)
        f.write(sb)
        self.hdr[0x1E0:0x200] = hashlib.sha256(bytes(sb)).digest()
        return "static.crr: unique ID %08X -> %08X" % (oldu, newu)


def find_romfs_file(f, l3, path):
    """offset and size of a file in a RomFS level 3"""
    f.seek(l3)
    h = struct.unpack("<10I", f.read(0x28))
    dmo, dms, fmo, fms, fdo = h[3], h[4], h[7], h[8], h[9]
    f.seek(l3 + dmo)
    dm = f.read(dms)
    f.seek(l3 + fmo)
    fm = f.read(fms)
    parts = path.strip("/").split("/")
    d = 0
    for p in parts[:-1]:
        c = struct.unpack_from("<I", dm, d + 8)[0]
        while c != 0xFFFFFFFF:
            nl = struct.unpack_from("<I", dm, c + 0x14)[0]
            if dm[c + 0x18 : c + 0x18 + nl].decode("utf-16le") == p:
                break
            c = struct.unpack_from("<I", dm, c + 4)[0]
        if c == 0xFFFFFFFF:
            return None
        d = c
    fo = struct.unpack_from("<I", dm, d + 0xC)[0]
    while fo != 0xFFFFFFFF:
        sib, do, sz = struct.unpack_from("<4xIQQ", fm, fo)
        nl = struct.unpack_from("<I", fm, fo + 0x1C)[0]
        if fm[fo + 0x20 : fo + 0x20 + nl].decode("utf-16le") == parts[-1]:
            return l3 + fdo + do, sz
        fo = sib
    return None


def set_smdh_name(smdh, name):
    """the short and long name in every language that has one"""
    enc = name.encode("utf-16le")
    for l in range(16):
        b = 8 + l * 0x200
        if smdh[b : b + 2] == b"\0\0":
            continue
        smdh[b : b + 0x80] = (enc[:0x7E] + b"\0" * 0x80)[:0x80]
        smdh[b + 0x80 : b + 0x180] = (enc[:0xFE] + b"\0" * 0x100)[:0x100]


def patch_ncch(f, base, new, name):
    n = Ncch(f, base)
    old = n.tid
    struct.pack_into("<Q", n.hdr, 0x108, new)
    if struct.unpack_from("<Q", n.hdr, 0x118)[0] == old:
        struct.pack_into("<Q", n.hdr, 0x118, new)
    hits = n.patch_exheader(old, new)
    print("NCCH title ID %016X -> %016X (exheader: %d fields, SD flag set)" % (old, new, hits))
    smdh = n.patch_icon_name(name) if name else False
    if name:
        print("icon name:", "set" if smdh else "no icon found")
    print(n.patch_crr(new))
    n.write_hdr()
    return old, smdh


def do_3ds(path, new, name):
    with open(path, "r+b") as f:
        h = bytearray(f.read(0x1200))
        if h[0x100:0x104] != b"NCSD":
            die("not a .3ds (NCSD)")
        off = struct.unpack_from("<I", h, 0x120)[0] * MEDIA
        old, _ = patch_ncch(f, off, new, name)
        for o in (0x108, 0x190, 0x1108, 0x1118):   # media ID, partition 0 ID, card info copies
            if struct.unpack_from("<Q", h, o)[0] == old:
                struct.pack_into("<Q", h, o, new)
        f.seek(0)
        f.write(h)


def al64(x):
    return (x + 63) // 64 * 64


SIG_SIZE = {0x10003: 0x240, 0x10004: 0x140, 0x10005: 0x80}


def do_cia(path, new, name):
    with open(path, "r+b") as f:
        hsize, typ, ver, cert, tik, tmd, meta, csize = struct.unpack("<IHHIIIIQ", f.read(0x20))
        o_tik = al64(hsize) + al64(cert)
        o_tmd = o_tik + al64(tik)
        o_con = o_tmd + al64(tmd)
        o_meta = o_con + al64(csize)
        f.seek(o_tmd)
        t = bytearray(f.read(tmd))
        st = struct.unpack(">I", t[:4])[0]
        h = SIG_SIZE.get(st) or die("unknown TMD signature type")
        ncont = struct.unpack_from(">H", t, h + 0x9E)[0]
        chunks = h + 0xC4 + 0x900
        # content 0 = the game; it must be the first in the CIA and not encrypted
        cid, cidx, ctype, csz = struct.unpack_from(">IHHQ", t, chunks)
        if ctype & 1:
            die("the CIA content is encrypted - decrypt it first (e.g. GodMode9 'Decrypt file')")
        old, smdh = patch_ncch(f, o_con, new, name)
        # content hash
        print("hashing content 0 (%d MB)..." % (csz >> 20))
        f.seek(o_con)
        hs = hashlib.sha256()
        left = csz
        while left:
            b = f.read(min(left, 32 << 20))
            hs.update(b)
            left -= len(b)
        t[chunks + 0x10 : chunks + 0x30] = hs.digest()
        # content info record 0 covers the chunk records
        cnt = struct.unpack_from(">H", t, h + 0xC4 + 2)[0] or ncont
        t[h + 0xC4 + 4 : h + 0xC4 + 0x24] = hashlib.sha256(bytes(t[chunks : chunks + cnt * 0x30])).digest()
        t[h + 0xA4 : h + 0xC4] = hashlib.sha256(bytes(t[h + 0xC4 : h + 0xC4 + 0x900])).digest()
        if struct.unpack_from(">Q", t, h + 0x4C)[0] == old:
            struct.pack_into(">Q", t, h + 0x4C, new)
        f.seek(o_tmd)
        f.write(t)
        # ticket
        f.seek(o_tik)
        k = bytearray(f.read(tik))
        hk = SIG_SIZE.get(struct.unpack(">I", k[:4])[0])
        if hk and struct.unpack_from(">Q", k, hk + 0x9C)[0] == old:
            struct.pack_into(">Q", k, hk + 0x9C, new)
            f.seek(o_tik)
            f.write(k)
        # the icon copy in the meta block
        if meta >= 0x400 + 0x36C0 and smdh:
            f.seek(o_meta + 0x400)
            f.write(smdh)
        print("CIA: TMD and ticket title ID, content hash updated")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--tid", required=True, help="new title ID, 16 hex digits, e.g. 000400000E11C400")
    ap.add_argument("--name", help="the game's name in its icon (HOME Menu, Activity Log, FBI, ...)")
    a = ap.parse_args()
    new = int(a.tid, 16)
    if new >> 32 != 0x00040000:
        die("title ID must start with 00040000")
    uid = (new >> 8) & 0xFFFFF
    if new & 0xFF or not 0x300 <= uid < 0xF8000:
        die("unique ID %05X: must be between 00300 and F7FFF and the ID must end in 00" % uid)
    if os.path.abspath(a.input) == os.path.abspath(a.output):
        die("output must be a new file")
    if os.path.exists(a.output):
        die("%s exists already - choose another name or delete it first" % a.output)
    with open(a.input, "rb") as f:
        magic = f.read(0x104)[0x100:0x104]
    print("copying...")
    try:
        shutil.copyfile(a.input, a.output)
        if magic == b"NCSD":
            do_3ds(a.output, new, a.name)
        else:
            do_cia(a.output, new, a.name)
    except BaseException:
        # (never leave a half-made file behind, whatever went wrong)
        if os.path.exists(a.output):
            os.remove(a.output)
        raise
    print("done:", a.output)


if __name__ == "__main__":
    main()
