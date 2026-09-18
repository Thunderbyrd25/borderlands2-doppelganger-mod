"""
Build GuidCache_doppelganger.upk: the package name -> GUID map a client needs to accept a host's
package list.

When a client joins, the host sends every package its replicated objects live in and the client
verifies each one against its GuidCache (Engine.GuidCache, one per DLC: GuidCache_tulip.upk holds
Tulip_Startup's inner packages such as GD_Tulip_ClassMods). A name in no cache is looked up as a
file, and an inner package of one of our files has none: "Downloading package 'UI_Doppelganger'
failed: Error opening file", the join bounced to the menu (Nucleus two-instance test, 2026-09-17).

The map: every top-level Package export of our shipped packages (their export-table GUID) and the
files themselves (summary GUID), minus names BL2's own caches already carry. Layout copied from
GuidCache_tulip.upk: a GuidCache export (NetIndex -1, no tagged properties, then the native
TMap<FName, FGuid>) and an ObjectReferencer holding it.

    python build_guidcache.py            -> upk backups/DLC_Tulip_Content/GuidCache_doppelganger.upk
                                            and a copy in the game's DLC/Tulip/Compat/Content
"""
import glob
import os
import struct
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import upk_find_refs  # noqa: E402
from upk_decompress import fstring_len  # noqa: E402
from upk_dump_props import Pkg  # noqa: E402

GAME = r"D:\Steam\steamapps\common\Borderlands 2"
TULIP = os.path.join(GAME, "DLC", "Tulip", "Compat", "Content")
OURS = [os.path.join(GAME, "WillowGame", "CookedPCConsole", "GD_Doppelganger_UI.upk")] + sorted(
    f for f in glob.glob(os.path.join(TULIP, "*.upk")) if os.path.basename(f).startswith(("CD_Doppelganger_", "Doppelganger_", "GD_Doppelganger_")))
OUT_NAME = "GuidCache_doppelganger"
STOCK_CACHES = [os.path.join(GAME, "WillowGame", "CookedPCConsole", "GuidCache.upk"),
                os.path.join(GAME, "WillowGame", "CookedPCConsole", "GuidCache_maingamerefs.upk")] + [
    f for f in glob.glob(os.path.join(GAME, "DLC", "*", "Compat", "Content", "GuidCache_*.upk")) if os.path.basename(f) != OUT_NAME + ".upk"]
OUT = os.path.join(os.path.dirname(HERE), "upk backups", "DLC_Tulip_Content", OUT_NAME + ".upk")
WORK = os.path.join(os.environ.get("TEMP", "."), "doppel_guidcache")
FIXED_NAMES = ["None", "ArrayProperty", "Core", "Class", "Engine", "Package", "GuidCache", "ObjectReferencer", "ReferencedObjects"]


def inflated(path):
    os.makedirs(WORK, exist_ok=True)
    tmp = os.path.join(WORK, os.path.basename(path))
    open(tmp, "wb").write(upk_find_refs.inflate(path))
    return tmp


def package_guids(path):
    """(file name -> summary GUID) plus (inner top-level Package export -> its export-table GUID)."""
    k = Pkg(inflated(path))
    t = k.t
    p0 = fstring_len(t, 12)
    out = {os.path.splitext(os.path.basename(path))[0]: bytes(t[p0 + 48:p0 + 64])}
    ec, eo = struct.unpack_from("<2i", t, p0 + 12)
    p = eo
    for i in range(1, ec + 1):
        row = struct.unpack_from("<iiiiiiIIiiIi", t, p)
        ngen = row[-1]
        p += 48 + 4 * ngen
        guid = bytes(t[p:p + 16])
        p += 20
        if row[2] == 0 and k.class_of(i).endswith("Package"):
            out[k.obj_path(i)] = guid
    return out


def cache_entries(path):
    """The name -> GUID map of an existing GuidCache package."""
    k = Pkg(inflated(path))
    t = k.t
    for i in range(1, len(k.exports) + 1):
        if k.class_of(i).endswith("GuidCache"):
            _, _, _, _, size, off = k.exports[i - 1]
            q = off + 12                                   # NetIndex, then the 'None' tag
            n = struct.unpack_from("<i", t, q)[0]
            q += 4
            out = {}
            for _ in range(n):
                nm, nn = struct.unpack_from("<ii", t, q)
                out[k.names[nm] + (f"_{nn - 1}" if nn else "")] = bytes(t[q + 8:q + 24])
                q += 24
            return out
    return {}


def summary_guid(path):
    t = open(path, "rb").read(512)
    p0 = fstring_len(t, 12)
    return bytes(t[p0 + 48:p0 + 64])


def stock_files():
    """Every package file the game ships (name -> summary GUID), ours excluded: a client resolves these
    names by file, so their GUIDs stay whatever the file says."""
    ours = {os.path.basename(f) for f in OURS}
    out = {}
    for pattern in (os.path.join(GAME, "WillowGame", "CookedPCConsole", "*.upk"), os.path.join(GAME, "DLC", "*", "Compat", "Content", "*.upk")):
        for f in glob.glob(pattern):
            if os.path.basename(f) not in ours and os.path.basename(f) != OUT_NAME + ".upk":
                out[os.path.splitext(os.path.basename(f))[0]] = summary_guid(f)
    return out


def our_files():
    return {os.path.splitext(os.path.basename(f))[0]: summary_guid(f) for f in OURS}


NAMESPACE = uuid.UUID("6f3c1a2e-9d3b-4c7e-8a51-2b0e5d7c4f10")     # fixed: the same name always gets the same GUID


def canonical_guid(name, stock_caches, stock, ours):
    """The one GUID a package name carries everywhere: None for names BL2's caches know (left as they
    are), a stock file's own GUID, one of our files' own GUID, else uuid5 of the name."""
    if name in stock_caches:
        return None
    if name in stock:
        return stock[name]
    if name in ours:
        return ours[name]
    return uuid.uuid5(NAMESPACE, name).bytes


def fstring(s):
    b = s.encode("latin-1") + b"\0"
    return struct.pack("<i", len(b)) + b


def split_name(n, idx):
    """A package name as (name index, number): Foo_3 is stored as (Foo, 4) unless Foo_3 itself is a name."""
    if n in idx:
        return idx[n], 0
    base, num = n.rsplit("_", 1)
    return idx[base], int(num) + 1


def build(entries, dst):
    """A package holding one GuidCache with these entries, laid out like GuidCache_tulip.upk."""
    plain = set()
    for n in entries:
        if "_" in n and n.rsplit("_", 1)[1].isdigit():
            plain.add(n.rsplit("_", 1)[0])
        else:
            plain.add(n)
    names = FIXED_NAMES + sorted(plain - set(FIXED_NAMES))
    idx = {n: i for i, n in enumerate(names)}
    name_table = b"".join(fstring(n) + struct.pack("<II", 0x00070010, 0) for n in names)   # name flags as the stock file
    imports = [(idx["Core"], idx["Class"], -3, idx["GuidCache"]), (idx["Core"], idx["Class"], -3, idx["ObjectReferencer"]),
               (idx["Core"], idx["Package"], 0, idx["Engine"])]
    import_table = b"".join(struct.pack("<7i", cp, 0, cn, 0, outer, nm, 0) for cp, cn, outer, nm in imports)
    cache_data = struct.pack("<iii", -1, idx["None"], 0) + struct.pack("<i", len(entries))
    for n in sorted(entries):
        ni, nn = split_name(n, idx)
        cache_data += struct.pack("<ii", ni, nn) + entries[n]
    ref_data = (struct.pack("<i", -1) + struct.pack("<iiiiii", idx["ReferencedObjects"], 0, idx["ArrayProperty"], 0, 8, 0)
                + struct.pack("<ii", 1, 1) + struct.pack("<ii", idx["None"], 0))
    header_len = 21 + 48 + 16 + 16 + 8 + 8 + 12               # folder 'None', counts, guid, one generation, versions, compression, tail
    name_off = header_len
    import_off = name_off + len(name_table)
    export_off = import_off + len(import_table)
    depends_off = export_off + 2 * 68
    data_off = depends_off + 8
    exports = [(-1, 0, 0, idx["GuidCache"], 0, 0, 0, 0x00070000, len(cache_data), data_off, 0, 0),
               (-2, 0, 0, idx["ObjectReferencer"], 1, 0, 0, 0x00070000, len(ref_data), data_off + len(cache_data), 0, 0)]
    export_table = b"".join(struct.pack("<iiiiiiIIiiIi", *e) + bytes(20) for e in exports)
    header = struct.pack("<IHHi", 0x9E2A83C1, 832, 46, header_len) + fstring("None")
    header += struct.pack("<I", 12) + struct.pack("<iiiiiii", len(names), name_off, 2, export_off, 3, import_off, depends_off)
    header += struct.pack("<iiii", data_off, 0, 0, 0) + uuid.uuid4().bytes      # the stock file puts its data start here
    header += struct.pack("<i", 1) + struct.pack("<iii", 2, len(names), 0)
    header += struct.pack("<ii", 1712560, 134) + struct.pack("<Ii", 0, 0)
    header += struct.pack("<Iii", 0x67766d24, 0, 0)
    assert len(header) == header_len, (len(header), header_len)
    out = header + name_table + import_table + export_table + bytes(8) + cache_data + ref_data
    open(dst, "wb").write(out)
    return out


def main():
    stock_caches = {}
    for c in STOCK_CACHES:
        stock_caches.update(cache_entries(c))
    stock, ours = stock_files(), our_files()
    entries = {}
    unstamped = []
    for f in OURS:
        for name, guid in package_guids(f).items():
            want = canonical_guid(name, stock_caches, stock, ours)
            if want is None or name in stock:
                continue                                    # the client finds these in its own caches / files
            entries[name] = want
            if guid != want:
                unstamped.append((name, os.path.basename(f)))
    print(f"{len(OURS)} packages, {len(entries)} names for our cache ({len(stock_caches)} in BL2's caches, {len(stock)} stock files)")
    if unstamped:
        print(f"  WARNING: {len(unstamped)} export(s) still carry another GUID (run upk_stamp_package_guids.py): {unstamped[:8]}")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    data = build(entries, OUT)
    check = cache_entries(OUT)
    assert check == entries, "re-read differs"
    print(f"wrote {OUT} ({len(data)} B), {len(check)} entries re-read")
    dst = os.path.join(TULIP, OUT_NAME + ".upk")
    open(dst, "wb").write(data)
    print(f"copied to {dst}")


if __name__ == "__main__":
    main()
