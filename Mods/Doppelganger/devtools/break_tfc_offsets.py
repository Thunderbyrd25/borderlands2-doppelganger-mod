"""
Deliberately point a texture's STREAMED mips at the wrong place in its .tfc, to reproduce the
black-class-mod bug a tester sees and the developer cannot.

    python devtools/break_tfc_offsets.py <package.upk> <delta> <texture path> [...]

Why this exists (2026-09-24). Our Doppelganger_Startup_SF carries Gaige's textures at Gaige's own
paths, so the game has two candidates for each and whichever package loads first wins. On the
developer's machine Tulip's copy wins and ours is never read - a copy with +79 wrong offsets still
rendered perfectly. On testers' machines ours wins, and because the delta build pins a sha1 the
offsets are the BUILD machine's, not theirs, so they index the wrong bytes of their own
CharTextures_tulip.tfc and the class mod renders black.

A texture's pixels are not in the package: the mip table holds, per mip, BulkDataFlags /
SavedElementCount / SavedSizeOnDisk / SavedOffsetInFile, and for a streamed mip that offset is a
position inside the .tfc. Shifting those by a large delta is what a mismatched cache looks like.
Inline mips are left alone - they are in the package and always correct.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import struct  # noqa: E402
from upk_fix_packed_mesh import trailer  # noqa: E402
from upk_fix_texture_copy import BULKDATA_STORE_IN_SEPARATE_FILE  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402


def break_one(pkg, path, delta):
    e, props_end, t = trailer(pkg, path)
    block = bytearray(t)
    q = 16
    count = struct.unpack_from("<i", block, q)[0]
    q += 4
    moved = []
    for k in range(count):
        flags, elems, sod, off = struct.unpack_from("<IiiI", block, q)
        if flags & BULKDATA_STORE_IN_SEPARATE_FILE:
            struct.pack_into("<I", block, q + 12, (off + delta) & 0xFFFFFFFF)
            moved.append(k)
            q += 16
        else:
            q += 16 + sod
        q += 8
    pkg.buf[props_end:props_end + len(block)] = block
    return f"{path}: {count} mips, moved {len(moved)} streamed offset(s) by {delta:+d}"


if __name__ == "__main__":
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    f, delta = sys.argv[1], int(sys.argv[2])
    p = Package(f)
    for path in sys.argv[3:]:
        print("  " + break_one(p, path, delta))
    open(f, "wb").write(bytes(p.buf))
    print(f"wrote {f}")
