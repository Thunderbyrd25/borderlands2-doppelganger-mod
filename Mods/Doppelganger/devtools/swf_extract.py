"""
Pull one sprite, with everything it draws, out of a GFx movie stored in a .upk, into a movie of its own.

    python devtools/swf_extract.py deps  <decompressed.upk> <SwfMovie path> <sprite id>
    python devtools/swf_extract.py write <decompressed.upk> <SwfMovie path> <sprite id> <instance name> <out.gfx>

Written for Sponsored By's large HUD slot (2026-09-25): TPS's buff tray carries a twelfth element,
SubroutineAlert (sprite 1537 of TPS's UI_HUD.HUD), that BL2's tray lacks. `deps` lists the closure of
the sprite (sub-sprites, shapes and the bitmaps their fills name, edit texts and their fonts, GFx
image tags, imported symbols); `write` emits a GFx movie whose root timeline places the sprite once
under the given instance name, with every definition it needs in the original order, so the clip's
own ActionScript keeps working unchanged (its paths are relative to the clip).
"""
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from swf_dump import TAGNAMES, raw_swf  # noqa: E402

DEF_CODES = {2, 22, 32, 83, 6, 20, 21, 35, 36, 10, 48, 75, 11, 33, 37, 34, 7, 39, 46, 84, 14, 1001, 1008, 1009, 1010, 1005}
# GFx image tags as these movies use them (decoded 2026-09-25 on TPS's UI_HUD.HUD): 1009 defines an external image
# (id, format, width, height, export name, file name 'HUD_I30.tga' = texture UI_HUD.HUD_I30 in the movie's package);
# 1008 defines a sub-image (id, image id, x1 y1 x2 y2) cut from one of those atlases. swf_dump's TAGNAMES calls
# 1009 'SubImage' and does not know 1008; the numbers here are what the files hold.


class Bits:
    def __init__(self, b, pos=0):
        self.b, self.pos, self.bit = b, pos, 0

    def u(self, n):
        v = 0
        for _ in range(n):
            byte = self.b[self.pos]
            v = (v << 1) | ((byte >> (7 - self.bit)) & 1)
            self.bit += 1
            if self.bit == 8:
                self.bit, self.pos = 0, self.pos + 1
        return v

    def s(self, n):
        v = self.u(n)
        return v - (1 << n) if n and v & (1 << (n - 1)) else v

    def align(self):
        if self.bit:
            self.bit, self.pos = 0, self.pos + 1


def rect_end(b, pos):
    r = Bits(b, pos)
    n = r.u(5)
    for _ in range(4):
        r.s(n)
    r.align()
    return r.pos


def matrix_end(b, pos):
    r = Bits(b, pos)
    if r.u(1):
        n = r.u(5)
        r.s(n), r.s(n)
    if r.u(1):
        n = r.u(5)
        r.s(n), r.s(n)
    n = r.u(5)
    r.s(n), r.s(n)
    r.align()
    return r.pos


def cxform_end(b, pos, alpha):
    r = Bits(b, pos)
    has_add, has_mult = r.u(1), r.u(1)
    n = r.u(4)
    for _ in range((4 if alpha else 3) * (has_add + has_mult)):
        r.s(n)
    r.align()
    return r.pos


def gradient_end(b, pos, rgba, focal):
    n = b[pos] & 0x0F
    pos += 1 + n * (1 + (4 if rgba else 3))
    return pos + (2 if focal else 0)


def fill_styles(b, pos, shape_ver, refs):
    n = b[pos]
    pos += 1
    if n == 0xFF and shape_ver >= 2:
        (n,) = struct.unpack_from("<H", b, pos)
        pos += 2
    rgba = shape_ver >= 3
    for _ in range(n):
        t = b[pos]
        pos += 1
        if t == 0x00:
            pos += 4 if rgba else 3
        elif t in (0x10, 0x12, 0x13):
            pos = matrix_end(b, pos)
            pos = gradient_end(b, pos, rgba, t == 0x13)
        elif t in (0x40, 0x41, 0x42, 0x43):
            (bid,) = struct.unpack_from("<H", b, pos)
            if bid != 0xFFFF:
                refs.add(bid)
            pos = matrix_end(b, pos + 2)
        else:
            raise ValueError(f"fill type {t:#x}")
    return pos


def line_styles(b, pos, shape_ver, refs):
    n = b[pos]
    pos += 1
    if n == 0xFF:
        (n,) = struct.unpack_from("<H", b, pos)
        pos += 2
    for _ in range(n):
        if shape_ver < 4:
            pos += 2 + (4 if shape_ver >= 3 else 3)
            continue
        pos += 2
        f1, f2 = b[pos], b[pos + 1]
        pos += 2
        join = (f1 >> 4) & 3
        has_fill = (f1 >> 3) & 1
        if join == 2:
            pos += 2
        if has_fill:
            pos = fill_styles(bytes([1]) + b[pos:], 0, shape_ver, refs) - 1 + pos
        else:
            pos += 4
    return pos


def shape_refs(code, p):
    """Bitmap ids named by a DefineShape's fill styles, including the ones a StyleChange record adds."""
    ver = {2: 1, 22: 2, 32: 3, 83: 4}[code]
    refs = set()
    pos = rect_end(p, 2)
    if ver == 4:
        pos = rect_end(p, pos) + 1
    pos = fill_styles(p, pos, ver, refs)
    pos = line_styles(p, pos, ver, refs)
    r = Bits(p, pos)
    nf, nl = r.u(4), r.u(4)
    while True:
        if r.u(1) == 0:
            new, ls, f1, f0, mv = r.u(1), r.u(1), r.u(1), r.u(1), r.u(1)
            if not (new or ls or f1 or f0 or mv):
                break
            if mv:
                n = r.u(5)
                r.s(n), r.s(n)
            if f0:
                r.u(nf)
            if f1:
                r.u(nf)
            if ls:
                r.u(nl)
            if new and ver >= 2:
                r.align()
                q = fill_styles(p, r.pos, ver, refs)
                q = line_styles(p, q, ver, refs)
                r = Bits(p, q)
                nf, nl = r.u(4), r.u(4)
        else:
            if r.u(1):
                n = r.u(4) + 2
                if r.u(1):
                    r.s(n), r.s(n)
                else:
                    r.u(1)
                    r.s(n)
            else:
                n = r.u(4) + 2
                r.s(n), r.s(n), r.s(n), r.s(n)
    return refs


def tags(b, pos, end):
    out = []
    while pos < end:
        (cl,) = struct.unpack_from("<H", b, pos)
        code, ln = cl >> 6, cl & 0x3F
        hdr = 2
        if ln == 0x3F:
            (ln,) = struct.unpack_from("<I", b, pos + 2)
            hdr = 6
        payload = b[pos + hdr: pos + hdr + ln]
        out.append((code, payload, b[pos: pos + hdr + ln]))
        pos += hdr + ln
        if code == 0:
            break
    return out


def place_char(code, p):
    flags = p[0]
    q = 2 if code == 70 else 1
    if flags & 0x02:
        return struct.unpack_from("<H", p, q + 2)[0]
    return None


def refs_of(code, p):
    """Character ids a definition tag depends on."""
    if code == 39:
        return {c for sc, sp, _ in tags(p, 4, len(p)) if sc in (26, 70) for c in [place_char(sc, sp)] if c is not None}
    if code in (2, 22, 32, 83):
        return shape_refs(code, p)
    if code == 37:
        pos = rect_end(p, 2)
        f1 = p[pos]
        if f1 & 0x01:
            return {struct.unpack_from("<H", p, pos + 2)[0]}
        return set()
    if code == 1008:                         # sub-image: id, atlas image id, rect
        return {struct.unpack_from("<H", p, 2)[0]}
    if code == 34:                           # DefineButton2: records until 0
        out, pos = set(), 5
        while p[pos]:
            (cid,) = struct.unpack_from("<H", p, pos + 1)
            out.add(cid)
            pos = matrix_end(p, pos + 5)
            if p[pos - 0] is not None:
                pos = cxform_end(p, pos, True)
        return out
    if code in (11, 33):
        return set()                         # fonts inside text records: not needed for this clip
    return set()


def load_movie(upk, obj):
    data = raw_swf(upk, obj)
    sig, ver = data[:3], data[3]
    body = zlib.decompress(data[8:]) if sig in (b"CWS", b"CFX") else data[8:]
    rect_bytes = rect_end(body, 0)
    return sig, ver, body, rect_bytes


def definitions(body, rect_bytes):
    top = tags(body, rect_bytes + 4, len(body))
    defs = {}
    for k, (code, p, raw) in enumerate(top):
        if code in DEF_CODES and len(p) >= 2:
            (cid,) = struct.unpack_from("<H", p, 0)
            defs.setdefault(cid, (k, code, p, raw))
    return top, defs


def closure(defs, root):
    need, todo, missing = set(), [root], set()
    while todo:
        c = todo.pop()
        if c in need:
            continue
        if c not in defs:
            missing.add(c)
            continue
        need.add(c)
        _k, code, p, _raw = defs[c]
        try:
            todo += list(refs_of(code, p))
        except Exception as e:  # noqa: BLE001
            print(f"  ! could not parse {TAGNAMES.get(code, code)} {c}: {e}")
    return need, missing


def main():
    mode, upk, obj, sid = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
    sig, ver, body, rect_bytes = load_movie(upk, obj)
    top, defs = definitions(body, rect_bytes)
    need, missing = closure(defs, sid)
    by = {}
    for c in need:
        by.setdefault(TAGNAMES.get(defs[c][1], f"tag{defs[c][1]}"), []).append(c)
    exports = {}
    for code, p, _raw in top:
        if code == 56:
            (n,) = struct.unpack_from("<H", p, 0)
            q = 2
            for _ in range(n):
                (tid,) = struct.unpack_from("<H", p, q)
                j = p.index(b"\0", q + 2)
                exports[tid] = p[q + 2:j].decode("latin-1")
                q = j + 1
    if mode == "deps":
        print(f"sprite {sid}: {len(need)} definitions, missing (imported or undefined) {sorted(missing)}")
        for k, v in sorted(by.items()):
            print(f"  {k:28s} {len(v):3d}  {sorted(v)[:14]}")
        for c in sorted(need):
            code = defs[c][1]
            if code in (1001, 1010):
                p = defs[c][2]
                strs = [s.decode("latin-1") for s in p[8:].split(b"\0") if s]
                print(f"  image {c}: {strs[:3]} export={exports.get(c)}")
            elif c in exports:
                print(f"  exported {c}: {exports[c]}")
        imports = [(code, p) for code, p, _ in top if code in (57, 71)]
        for code, p in imports:
            url = p.split(b"\0")[0].decode("latin-1")
            print(f"  import from {url}")
        return
    if mode == "write":
        name, out = sys.argv[5], sys.argv[6]
        keep = sorted(need, key=lambda c: defs[c][0])
        # imported symbols (the $WillowCompact font from gfxfontlib.swf): carry the import tags that name them
        imports = b""
        for code, p, raw in top:
            if code not in (57, 71):
                continue
            url_end = p.index(b"\0")
            q = url_end + 1 + (2 if code == 71 else 0)
            (n,) = struct.unpack_from("<H", p, q)
            q += 2
            ids = []
            for _ in range(n):
                (tid,) = struct.unpack_from("<H", p, q)
                q = p.index(b"\0", q + 2) + 1
                ids.append(tid)
            if set(ids) & missing:
                imports += raw
        blob = imports + b"".join(defs[c][3] for c in keep)
        # a single PlaceObject2 (move=0, has char, has name) of the sprite at depth 1, then ShowFrame, End
        po = bytes([0x02 | 0x20]) + struct.pack("<HH", 1, sid) + name.encode("latin-1") + b"\0"
        po_tag = struct.pack("<H", (26 << 6) | 0x3F) + struct.pack("<I", len(po)) + po
        show = struct.pack("<H", 1 << 6)
        end = struct.pack("<H", 0)
        header_tail = body[:rect_bytes] + struct.pack("<HH", struct.unpack_from("<H", body, rect_bytes)[0], 1)
        # keep the original GFx exporter info / file attributes at the start (tags before the first definition)
        lead = b"".join(raw for code, p, raw in top[:8] if code in (1000, 69, 9))
        new_body = header_tail + lead + blob + po_tag + show + end
        data = b"GFX" + bytes([ver]) + struct.pack("<I", 8 + len(new_body)) + new_body
        with open(out, "wb") as fh:
            fh.write(data)
        print(f"wrote {out}: {len(keep)} definitions, {len(imports)} bytes of imports, 1 placement, {len(data)} bytes; "
              f"unresolved ids {sorted(missing)}")


if __name__ == "__main__":
    main()
