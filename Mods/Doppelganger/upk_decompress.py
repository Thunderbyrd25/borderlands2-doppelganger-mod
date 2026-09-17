"""
Fully decompress a cooked, LZO-chunked package (BL2 / TPS) so the other upk_*.py tools can read it.

    python upk_decompress.py <in.upk> <out.upk>

Every chunk is inflated to its uncompressed offset (the summary's offsets already are
decompressed-file offsets), CompressionFlags is cleared and the chunk table is REMOVED from the
summary: the linker keys compressed reading off the chunk count, not the flag (a package with the
flag cleared and the table kept crashed the game at load, 2026-09-16). The summary's tail
(PackageSource, AdditionalPackagesToCook, TextureAllocations) moves up over the table and the freed
bytes become padding before the name table, so no offset changes; PKG_StoreCompressed (0x02000000) is
cleared from PackageFlags like UPK Explorer's decompressed saves. Written for the CD_*_Head/Skin
customization packages, the only cooked files of ours still compressed on disk.
"""
import struct
import sys

import lzo

TAG = 0x9E2A83C1


def fstring_len(t, p):
    n = struct.unpack_from("<i", t, p)[0]
    return p + 4 + (-2 * n if n < 0 else n)


def decompress(src, dst):
    t = open(src, "rb").read()
    if struct.unpack_from("<I", t, 0)[0] != TAG:
        raise SystemExit(f"{src}: not a package")
    p = fstring_len(t, 12)
    p += 48 + 16                                       # counts/offsets, package guid
    gens, = struct.unpack_from("<i", t, p); p += 4 + 12 * gens
    p += 8                                             # engine, cooker version
    cflags_pos = p
    cflags, nchunks = struct.unpack_from("<Ii", t, p); p += 8
    chunks = [struct.unpack_from("<iiii", t, p + 16 * k) for k in range(nchunks)]
    if not chunks or cflags == 0:
        open(dst, "wb").write(t)
        print(f"{src}: not compressed; copied")
        return
    total = max(uo + us for uo, us, co, cs in chunks)
    out = bytearray(total)
    header_end = min(uo for uo, us, co, cs in chunks)
    out[:header_end] = t[:header_end]
    for uo, us, co, cs in chunks:
        c = t[co:co + cs]
        tag, bsz, csum, usum = struct.unpack_from("<IIII", c, 0)
        if tag != TAG:
            raise SystemExit(f"{src}: bad chunk header at {co}")
        nblk = (usum + bsz - 1) // bsz
        blocks = [struct.unpack_from("<II", c, 16 + 8 * k) for k in range(nblk)]
        q = 16 + 8 * nblk
        buf = bytearray()
        for bcs, bus in blocks:
            buf += lzo.decompress(bytes(c[q:q + bcs]), False, bus)
            q += bcs
        if len(buf) != us:
            raise SystemExit(f"{src}: chunk at {uo} inflated to {len(buf)} B, expected {us}")
        out[uo:uo + us] = buf
    # drop the chunk table: summary tail up by 16 * nchunks, zeros where it ended (before the name table)
    p0 = fstring_len(t, 12)
    name_off = struct.unpack_from("<i", t, p0 + 8)[0]
    table_pos = cflags_pos + 8
    table_len = 16 * nchunks
    tail = bytes(out[table_pos + table_len:name_off])
    out[cflags_pos:cflags_pos + 8] = struct.pack("<Ii", 0, 0)
    flags = struct.unpack_from("<I", out, p0)[0]                  # PackageFlags: PKG_StoreCompressed off (the
    struct.pack_into("<I", out, p0, flags & ~0x02000000)          # engine-decompressed streaming file has it off)
    out[table_pos:table_pos + len(tail)] = tail
    out[table_pos + len(tail):name_off] = bytes(table_len)
    open(dst, "wb").write(bytes(out))
    print(f"{src}: {len(chunks)} chunks -> {len(out)} B, chunk table removed; wrote {dst}")


if __name__ == "__main__":
    decompress(sys.argv[1], sys.argv[2])
