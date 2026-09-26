"""
Build Doppelganger_HUD.upk: Sponsored By's large HUD slot, ported from TPS (2026-09-25).

    python build_hudslot.py [--out <path>]

TPS draws Sponsored By's manufacturer buff in SubroutineAlert, a twelfth element of the buff tray
(sprite 1537 of TPS's UI_HUD.HUD) that BL2's tray lacks; BL2's tray is the same eleven icon slots at
the same positions. hudslot.py puts a clip into BL2's live tray and loads this package's movie into
it. The slot is its own file on purpose: its three textures come from TPS's base Startup.upk, which
may differ between store builds, and a file the character slot does not need is optional to the
asset builder, so a player whose Startup.upk does not match loses only the slot (the small tray
icon stays).

Everything sits under the forced-export package UI_HUD_Qu_Subroutine, the name in the
"/ package/<package>/<object>" URL loadMovie takes (the form the HUD reports as its own _url):
  UI_HUD_Qu_Subroutine          SwfMovie: sprite 1537 and its 28 dependencies (devtools/swf_extract.py),
                                placed once as "SubroutineAlert"; imports $WillowCompact from gfxfontlib
  HUD_I30, texture1, HUD_I5F3   Texture2D: the images it draws from ("HUD_I30.tga" etc. in the movie),
                                copied byte for byte from TPS's UI_HUD; one inline DXT5 mip each

Steps: an empty package (tables at EOF) -> upk_copy_exports copies the three textures under their TPS
paths -> upk_fix_texture_copy rebases their payload offsets -> a fresh write renames UI_HUD, appends
the movie (and its class imports), stamps GUIDs and lays the data out again, rebasing the inline
payload offsets the way upk_compact.py does. The result is re-read and checked before it is kept.
"""
import os
import struct
import subprocess
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "devtools"))
from build_release import GAME  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402
from upk_compact import bulk_headers  # noqa: E402
import swf_extract  # noqa: E402

TPS = os.path.join(os.path.dirname(GAME), "BorderlandsPreSequel")
TPS_STARTUP = os.path.join(TPS, "WillowGame", "CookedPCConsole", "Startup.upk")
DECOMPRESSED = os.path.join(HERE, "..", "..", "extracted-assets", "decompressed_tps", "Startup.upk")
OUT = os.path.join(GAME, "DLC", "Tulip", "Compat", "Content", "Doppelganger_HUD.upk")
TMP = os.path.join(HERE, "..", "..", "extracted-assets", "hudslot_build")

PACKAGE = "UI_HUD_Qu_Subroutine"
SPRITE = 1537
INSTANCE = "SubroutineAlert"
TEXTURES = ("UI_HUD.HUD_I30", "UI_HUD.texture1", "UI_HUD.HUD_I5F3")
NAMESPACE = uuid.UUID("6f3c1a2e-9d3b-4c7e-8a51-2b0e5d7c4f10")     # build_guidcache's: same name, same GUID
PKG_FLAGS = 0x80880009                                              # every cooked package of ours
ENGINE_VERSION, COOKER_VERSION = 1712560, 134
MOVIE_OBJECT_FLAGS = 0xF000400000000                                # as GD_Doppelganger_UI's imported TPS movies
NAME_FLAGS = bytes([0, 0, 0, 0, 0x10, 0, 7, 0])


def fstring(s: str) -> bytes:
    b = s.encode("latin-1") + b"\0"
    return struct.pack("<i", len(b)) + b


def write_fresh(path, names, imports, entries, datas, file_guid):
    """A package from parts: summary, a zero depends map, export data, then the tables at EOF.
    `entries` are raw export entries (their serial offset is set here), `datas` their data."""
    n_exp = len(entries)
    out = bytearray(struct.pack("<IhhI", 0x9E2A83C1, 832, 46, 0))
    out += fstring("None")
    summary_pos = len(out)
    out += bytes(32)                                    # flags .. depends offset, patched below
    ieguids_pos = len(out)
    out += struct.pack("<iiii", 0, 0, 0, 0)             # ImportExportGuidsOffset, counts, ThumbnailTableOffset
    out += file_guid
    out += struct.pack("<i", 1) + struct.pack("<iii", n_exp, len(names), 0)
    out += struct.pack("<iiIi", ENGINE_VERSION, COOKER_VERSION, 0, 0)
    out += struct.pack("<I", 0)                         # PackageSource
    out += struct.pack("<ii", 0, 0)                     # AdditionalPackagesToCook, TextureAllocations
    depends_off = len(out)
    out += bytes(4 * n_exp)
    header_size = len(out)
    new_entries = []
    for entry, data in zip(entries, datas):
        e = bytearray(entry)
        struct.pack_into("<ii", e, 32, len(data), len(out))
        new_entries.append(bytes(e))
        out += data
    name_off = len(out)
    for s, fl in names:
        out += fstring(s) + fl
    import_off = len(out)
    out += b"".join(imports)
    export_off = len(out)
    out += b"".join(new_entries)
    struct.pack_into("<I", out, 8, header_size)
    struct.pack_into("<IiiiIiII", out, summary_pos, PKG_FLAGS, len(names), name_off, n_exp, export_off,
                     len(imports), import_off, depends_off)
    struct.pack_into("<i", out, ieguids_pos, header_size)
    with open(path, "wb") as fh:
        fh.write(out)


def skeleton(path):
    """The outer package export the textures are copied under, already present: the copier needs one
    export entry to model its new entries on, resolves the textures' outer (UI_HUD) to it, and wants
    names -> imports -> exports at EOF with imports strictly before exports. finish() renames it."""
    names = [("None", NAME_FLAGS), ("Core", NAME_FLAGS), ("Package", NAME_FLAGS), ("Class", NAME_FLAGS), ("UI_HUD", NAME_FLAGS)]
    core = struct.pack("<iiiii", 1, 0, 2, 0, 0) + struct.pack("<ii", 1, 0)          # Core.Package'Core'
    pkg_class = struct.pack("<iiiii", 1, 0, 3, 0, -1) + struct.pack("<ii", 2, 0)     # Core.Class'Package'
    entry = (struct.pack("<iii", -2, 0, 0) + struct.pack("<ii", 4, 0) + struct.pack("<i", 0)
             + struct.pack("<Q", 0x7000400000000) + struct.pack("<ii", 0, 0) + struct.pack("<Ii", 1, 0)
             + uuid.uuid5(NAMESPACE, PACKAGE).bytes + struct.pack("<I", 0x20000001))
    data = struct.pack("<i", -1) + struct.pack("<ii", 0, 0)                         # NetIndex, None
    write_fresh(path, names, [core, pkg_class], [entry], [data], uuid.uuid5(NAMESPACE, "Doppelganger_HUD.skeleton").bytes)


def run(*args):
    r = subprocess.run([sys.executable, *args], cwd=HERE, capture_output=True, text=True)
    sys.stdout.write(r.stdout[-2000:])
    if r.returncode:
        sys.stdout.write(r.stderr[-3000:])
        raise SystemExit(f"{os.path.basename(args[0])} failed")


def movie_bytes() -> bytes:
    sig, ver, body, rect_bytes = swf_extract.load_movie(DECOMPRESSED, "UI_HUD.HUD")
    top, defs = swf_extract.definitions(body, rect_bytes)
    tmp = os.path.join(TMP, "slot.gfx")
    sys.argv = ["swf_extract", "write", DECOMPRESSED, "UI_HUD.HUD", str(SPRITE), INSTANCE, tmp]
    swf_extract.main()
    return open(tmp, "rb").read()


def finish(copied_path, out_path, swf):
    pkg = Package(copied_path)
    names = list(pkg.names)
    index = {s: i for i, (s, _) in enumerate(names)}

    def name(s):
        if s not in index:
            names.append((s, NAME_FLAGS))
            index[s] = len(names) - 1
        return index[s]

    def fname(s):
        return struct.pack("<ii", name(s), 0)

    imports = list(pkg.imports)

    def find_import(cls_pkg, cls_name, outer, obj):
        for k, raw in enumerate(imports):
            a, _, b, _, o, c, _ = struct.unpack("<iiiiiii", raw)
            if names[a][0] == cls_pkg and names[b][0] == cls_name and o == outer and names[c][0] == obj:
                return -(k + 1)
        imports.append(fname(cls_pkg) + fname(cls_name) + struct.pack("<i", outer) + fname(obj))
        return -len(imports)

    gfxui = find_import("Core", "Package", 0, "GFxUI")
    swf_class = find_import("Core", "Class", gfxui, "SwfMovie")

    entries, datas = [], []
    tex_index = {}
    outer_index = None
    for j, (e, raw) in enumerate(zip(pkg.exports, pkg.export_raw)):
        entry = bytearray(raw)
        data = bytearray(pkg.buf[e["off"]:e["off"] + e["size"]])
        path = pkg.obj_path(j + 1)
        if path == "UI_HUD":
            outer_index = j + 1
            struct.pack_into("<ii", entry, 12, name(PACKAGE), 0)
            net = struct.unpack_from("<i", entry, 44)[0]
            entry[48 + 4 * net:48 + 4 * net + 16] = uuid.uuid5(NAMESPACE, PACKAGE).bytes
        elif path in TEXTURES:
            tex_index[path] = j + 1
        entries.append(bytes(entry))
        datas.append((e["off"], data))
    if outer_index is None or len(tex_index) != len(TEXTURES):
        raise SystemExit(f"copy incomplete: outer {outer_index}, textures {sorted(tex_index)}")
    # the movie: NetIndex 0, RawData, References (the three textures), bUsesFontlib, None
    props = bytearray(struct.pack("<i", 0))
    props += fname("RawData") + fname("ArrayProperty") + struct.pack("<ii", 4 + len(swf), 0) + struct.pack("<i", len(swf)) + swf
    refs = [tex_index[p] for p in TEXTURES]
    props += fname("References") + fname("ArrayProperty") + struct.pack("<ii", 4 + 4 * len(refs), 0)
    props += struct.pack("<i", len(refs)) + b"".join(struct.pack("<i", r) for r in refs)
    props += fname("bUsesFontlib") + fname("BoolProperty") + struct.pack("<ii", 0, 0) + b"\x01"
    props += fname("None")
    movie_entry = (struct.pack("<iii", swf_class, 0, outer_index) + fname(PACKAGE) + struct.pack("<i", 0)
                   + struct.pack("<Q", MOVIE_OBJECT_FLAGS) + struct.pack("<ii", 0, 0) + struct.pack("<Ii", 1, 0)
                   + bytes(16) + struct.pack("<I", 0))
    entries.append(movie_entry)
    datas.append((None, props))
    # lay the data out afresh; every inline payload offset follows its export (upk_compact's rule)
    tmp_out = out_path + ".tmp"
    header_guess = None
    final = []
    for attempt in range(2):
        write_fresh(tmp_out, names, imports, entries, [bytes(d) for _, d in datas],
                    uuid.uuid5(NAMESPACE, "Doppelganger_HUD").bytes)
        laid = Package(tmp_out)
        changed = False
        new_datas = []
        for (old_off, data), e in zip(datas, laid.exports):
            d = bytearray(data)
            if old_off is not None and old_off != e["off"]:
                for p, _size in bulk_headers(d, old_off):
                    struct.pack_into("<i", d, p, e["off"] + p + 4)
                changed = True
            new_datas.append((e["off"], d))
        datas = new_datas
        if not changed:
            break
    os.replace(tmp_out, out_path)
    return refs


def verify(out_path, swf):
    pkg = Package(out_path)
    src = Package(DECOMPRESSED)
    lines = []
    for leaf in ("HUD_I30", "texture1", "HUD_I5F3"):
        j = pkg.find_export(f"{PACKAGE}.{leaf}")
        k = src.find_export(f"UI_HUD.{leaf}")
        a = bytes(pkg.buf[pkg.exports[j]["off"]:pkg.exports[j]["off"] + pkg.exports[j]["size"]])
        b = bytes(src.buf[src.exports[k]["off"]:src.exports[k]["off"] + src.exports[k]["size"]])
        heads = bulk_headers(bytearray(a), pkg.exports[j]["off"])
        payload_ok = all(a[p + 4:p + 4 + size] == b[p + 4:p + 4 + size] for p, size in heads)
        lines.append(f"{leaf}: {len(a)} B (source {len(b)}), {len(heads)} inline payload(s) at their own offsets, "
                     f"payload bytes identical: {payload_ok}")
        if len(a) != len(b) or not heads or not payload_ok:
            raise SystemExit("VERIFY FAILED: " + lines[-1])
    j = pkg.find_export(f"{PACKAGE}.{PACKAGE}")
    d = bytes(pkg.buf[pkg.exports[j]["off"]:pkg.exports[j]["off"] + pkg.exports[j]["size"]])
    if swf not in d:
        raise SystemExit("VERIFY FAILED: the movie's RawData is not the extracted movie")
    lines.append(f"movie: {len(d)} B, RawData = the extracted {len(swf)} B movie; class {pkg.obj_path(pkg.exports[j]['class'])}")
    lines.append(f"exports: {[pkg.obj_path(i + 1) for i in range(len(pkg.exports))]}")
    return lines


def main():
    out = OUT
    if "--out" in sys.argv:
        out = sys.argv[sys.argv.index("--out") + 1]
    os.makedirs(TMP, exist_ok=True)
    if not os.path.isfile(DECOMPRESSED):
        run("upk_decompress_full.py", TPS_STARTUP, DECOMPRESSED)
    swf = movie_bytes()
    skel = os.path.join(TMP, "skeleton.upk")
    copied = os.path.join(TMP, "copied.upk")
    skeleton(skel)
    run("upk_copy_exports.py", skel, DECOMPRESSED, copied, *TEXTURES)
    run("upk_fix_texture_copy.py", copied, DECOMPRESSED, *TEXTURES)
    staged = os.path.join(TMP, "Doppelganger_HUD.upk")
    finish(copied, staged, swf)
    for line in verify(staged, swf):
        print(line)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(staged, "rb") as fh, open(out, "wb") as dst:
        dst.write(fh.read())
    print(f"wrote {out} ({os.path.getsize(out)} bytes)")


if __name__ == "__main__":
    main()
