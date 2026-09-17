"""
Dump the tag structure of a SwfMovie's RawData straight out of a .upk
(SWF/GFX, zlib-compressed or not): frames, labels, sprites, instance names,
exports/imports, GFx external-image references.

Usage:  python swf_dump.py <decompressed.upk> <object path>
"""
import struct
import sys
import zlib

from upk_stale_refs import parse, read_fstring

TAGNAMES = {0: "End", 1: "ShowFrame", 2: "DefineShape", 4: "PlaceObject", 5: "RemoveObject", 6: "DefineBits",
            9: "SetBackgroundColor", 12: "DoAction", 22: "DefineShape2", 26: "PlaceObject2", 28: "RemoveObject2",
            32: "DefineShape3", 34: "DefineButton2", 35: "DefineBitsJPEG3", 36: "DefineBitsLossless2",
            39: "DefineSprite", 43: "FrameLabel", 46: "DefineMorphShape", 56: "ExportAssets", 57: "ImportAssets",
            59: "DoInitAction", 69: "FileAttributes", 70: "PlaceObject3", 71: "ImportAssets2", 75: "DefineFont3",
            76: "SymbolClass", 77: "Metadata", 78: "DefineScalingGrid", 82: "DoABC", 83: "DefineShape4",
            86: "DefineSceneAndFrameLabelData", 88: "DefineFontName", 1000: "GFxExporterInfo",
            1001: "GFxDefineExternalImage", 1002: "GFxFontTextureInfo", 1003: "GFxDefineExternalGradient",
            1004: "GFxDefineGradientMap", 1005: "GFxDefineCompactedFont", 1009: "GFxDefineSubImage",
            1010: "GFxDefineExternalImage2"}


def load(path):
    buf, imports, exports, ipaths, epaths, eset, cls_of = parse(path)
    pos = 12
    _f, pos = read_fstring(buf, pos)
    (_flags, name_count, name_off, *_rest) = struct.unpack_from("<IiiiIiI", buf, pos)
    names = []
    p = name_off
    for _ in range(name_count):
        s, p = read_fstring(buf, p)
        p += 8
        names.append(s)
    return buf, exports, epaths, names


def raw_swf(path, objpath):
    buf, exports, epaths, names = load(path)
    i = epaths.index(objpath)
    e = exports[i]
    d = buf[e["off"]: e["off"] + e["size"]]
    nidx = {n: k for k, n in enumerate(names)}
    k = d.find(struct.pack("<ii", nidx["RawData"], 0))
    (cnt,) = struct.unpack_from("<i", d, k + 24)
    return bytes(d[k + 28: k + 28 + cnt])


def cstr(b, q):
    j = b.find(b"\0", q)
    return (b[q:j].decode("latin-1"), j + 1) if j >= 0 else (b[q:].decode("latin-1"), len(b))


def printable_strings(b, lo=3, hi=80):
    return [s.decode("latin-1") for s in b.split(b"\0") if lo <= len(s) < hi and all(32 <= c < 127 for c in s)]


def dump(data):
    sig = data[:3].decode("latin-1")
    ver = data[3]
    body = data[8:]
    if sig in ("CWS", "CFX"):
        body = zlib.decompress(body)
    nbits = body[0] >> 3
    rect_bytes = (5 + 4 * nbits + 7) // 8
    frame_count = struct.unpack_from("<H", body, rect_bytes + 2)[0]
    print(f"  {sig} v{ver} frames={frame_count} bytes={len(body)}")

    def walk(b, pos, end, indent):
        frame = 0
        while pos < end:
            (code_len,) = struct.unpack_from("<H", b, pos)
            code, ln = code_len >> 6, code_len & 0x3F
            pos += 2
            if ln == 0x3F:
                (ln,) = struct.unpack_from("<I", b, pos)
                pos += 4
            payload = b[pos: pos + ln]
            pos += ln
            name = TAGNAMES.get(code, f"tag{code}")
            info = ""
            if code == 1:
                frame += 1
                continue
            if code == 43:
                info = "label=" + cstr(payload, 0)[0]
            elif code in (26, 70):
                flags = payload[0]
                q = 2 if code == 70 else 1
                (depth,) = struct.unpack_from("<H", payload, q)
                info = f"depth={depth}"
                if flags & 0x02:
                    (cid,) = struct.unpack_from("<H", payload, q + 2)
                    info += f" char={cid}"
                if flags & 0x20:
                    strs = printable_strings(payload[q + 2:])
                    if strs:
                        info += " name=" + strs[-1]
            elif code == 39:
                sid, fc = struct.unpack_from("<HH", payload, 0)
                print(f"{indent}[f{frame}] {name} id={sid} frames={fc}")
                walk(payload, 4, len(payload), indent + "    ")
                continue
            elif code in (56, 76):
                (n,) = struct.unpack_from("<H", payload, 0)
                q = 2
                items = []
                for _ in range(n):
                    (tid,) = struct.unpack_from("<H", payload, q)
                    q += 2
                    nm, q = cstr(payload, q)
                    items.append((tid, nm))
                info = str(items)
            elif code in (57, 71):
                info = "url=" + cstr(payload, 0)[0]
            elif code in (1001, 1009, 1010, 1003, 1004):
                info = "strings=" + str(printable_strings(payload))
                if code in (1001, 1010):
                    cid, w, h = struct.unpack_from("<HHH", payload, 0)
                    info = f"char={cid} {w}x{h} " + info
            elif code == 12:
                info = f"{len(payload)}B actionscript strings={printable_strings(payload)}"
            elif code in (2, 22, 32, 83, 6, 35, 36, 46):
                (sid,) = struct.unpack_from("<H", payload, 0)
                info = f"id={sid} {len(payload)}B"
            print(f"{indent}[f{frame}] {name} {info}")
            if code == 0:
                break

    walk(body, rect_bytes + 4, len(body), "  ")


if __name__ == "__main__":
    dump(raw_swf(sys.argv[1], sys.argv[2]))
