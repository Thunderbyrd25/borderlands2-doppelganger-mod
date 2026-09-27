"""
Field-by-field diff of two packages' headers: the summary (every field through the texture
allocations), the Generations table, the name, import, export and depends tables. Written for the
laser Startup.upk (2026-09-25): a build that adds four objects to a stock Startup crashes at load
while the zero-object control boots, so everything the copy changed beyond the four new entries is
a suspect.

    python upk_header_diff.py <stock.upk> <ours.upk>

Both must be decompressed. Export entries are compared by index for the stock count (the copier
appends); SerialOffset is expected to move and is reported only as a count.
"""
import struct
import sys

from upk_import_shadercache import Package, read_fstring


def summary_fields(pkg):
    """(name, value) for the v832 summary, in file order."""
    b = pkg.buf
    out = [("Tag", hex(pkg.tag)), ("Version", (pkg.ver, pkg.lic)), ("TotalHeaderSize", pkg.header_size),
           ("FolderName", pkg.folder)]
    p = pkg.summary_pos
    names = ("PackageFlags", "NameCount", "NameOffset", "ExportCount", "ExportOffset", "ImportCount",
             "ImportOffset", "DependsOffset", "ImportExportGuidsOffset", "ImportGuidsCount", "ExportGuidsCount",
             "ThumbnailTableOffset")
    for n in names:
        (v,) = struct.unpack_from("<I" if n == "PackageFlags" else "<i", b, p)
        out.append((n, hex(v) if n == "PackageFlags" else v))
        p += 4
    out.append(("Guid", b[p:p + 16].hex()))
    p += 16
    (gen_count,) = struct.unpack_from("<i", b, p)
    p += 4
    gens = []
    for _ in range(gen_count):
        gens.append(struct.unpack_from("<iii", b, p))
        p += 12
    out.append(("Generations", gens))
    engine, cooker, comp = struct.unpack_from("<iiI", b, p)
    p += 12
    out += [("EngineVersion", engine), ("CookerVersion", cooker), ("CompressionFlags", comp)]
    (chunks,) = struct.unpack_from("<i", b, p)
    p += 4 + 16 * chunks
    out.append(("CompressedChunks", chunks))
    (source,) = struct.unpack_from("<I", b, p)
    p += 4
    out.append(("PackageSource", hex(source)))
    (n_add,) = struct.unpack_from("<i", b, p)
    p += 4
    adds = []
    for _ in range(n_add):
        s, p = read_fstring(b, p)
        adds.append(s)
    out.append(("AdditionalPackagesToCook", adds))
    (n_tex,) = struct.unpack_from("<i", b, p)
    p += 4
    tex = []
    for _ in range(n_tex):
        size_x, size_y, mips, fmt, create_flags, n_idx = struct.unpack_from("<iiiIIi", b, p)
        p += 24
        idx = list(struct.unpack_from(f"<{n_idx}i", b, p))
        p += 4 * n_idx
        tex.append((size_x, size_y, mips, fmt, create_flags, idx))
    out.append(("TextureAllocations", tex))
    out.append(("summary end", p))
    return out


def export_fields(raw):
    cls, sup, outer, nidx, nnum, arch = struct.unpack_from("<iiiiii", raw, 0)
    (oflags,) = struct.unpack_from("<Q", raw, 24)
    size, off, eflags, ncount = struct.unpack_from("<iiIi", raw, 32)
    nets = list(struct.unpack_from(f"<{ncount}i", raw, 48))
    p = 48 + 4 * ncount
    guid = raw[p:p + 16].hex()
    (pflags,) = struct.unpack_from("<I", raw, p + 16)
    return {"class": cls, "super": sup, "outer": outer, "name": (nidx, nnum), "arch": arch, "objflags": hex(oflags),
            "size": size, "off": off, "exportflags": hex(eflags), "netcounts": nets, "guid": guid, "pkgflags": hex(pflags)}


def depends_counts(pkg, n):
    """The depends table: one TArray<int> per export. Returns (entries read, end offset)."""
    b, p = pkg.buf, pkg.depends_off
    counts = []
    for _ in range(n):
        (c,) = struct.unpack_from("<i", b, p)
        counts.append(c)
        p += 4 + 4 * max(c, 0)
    return counts, p


def main(stock_path, ours_path):
    a, b = Package(stock_path), Package(ours_path)
    print("== summary")
    fa, fb = summary_fields(a), summary_fields(b)
    for (n, va), (_n, vb) in zip(fa, fb):
        if n == "TextureAllocations":
            print(f"   {n}: stock {len(va)} groups / {sum(len(t[5]) for t in va)} textures, "
                  f"ours {len(vb)} / {sum(len(t[5]) for t in vb)}" + ("" if va == vb else "  DIFFERENT"))
            if va != vb:
                for i, (ta, tb) in enumerate(zip(va, vb)):
                    if ta != tb:
                        print(f"      group {i}: stock {ta[:5]} {len(ta[5])} idx, ours {tb[:5]} {len(tb[5])} idx; "
                              f"first differing idx {[x for x in zip(ta[5], tb[5]) if x[0] != x[1]][:3]}")
                        break
            continue
        mark = "" if va == vb else "   <-- differs"
        print(f"   {n}: stock {va}  ours {vb}{mark}")
    print("== names")
    same = sum(1 for x, y in zip(a.names, b.names) if x == y)
    print(f"   stock {len(a.names)}, ours {len(b.names)}; first {same} identical" +
          ("" if same == len(a.names) else f"; first difference at {same}: {a.names[same]} vs {b.names[same]}"))
    print(f"   added: {[s for s, _ in b.names[len(a.names):]][:12]}")
    print("== imports")
    same = sum(1 for x, y in zip(a.imports, b.imports) if x == y)
    print(f"   stock {len(a.imports)}, ours {len(b.imports)}; first {same} identical")
    print("== exports")
    moved, other = 0, []
    for i in range(len(a.exports)):
        ea, eb = export_fields(a.export_raw[i]), export_fields(b.export_raw[i])
        if ea["off"] != eb["off"]:
            moved += 1
        diffs = {k: (ea[k], eb[k]) for k in ea if k != "off" and ea[k] != eb[k]}
        if diffs:
            other.append((i + 1, a.obj_path(i + 1), diffs))
    print(f"   stock entries: {moved} with a moved SerialOffset (expected), {len(other)} with another field changed")
    for idx, path, diffs in other[:25]:
        print(f"      #{idx} {path}: {diffs}")
    print("   new entries:")
    for i in range(len(a.exports), len(b.exports)):
        f = export_fields(b.export_raw[i])
        print(f"      #{i + 1} {b.obj_path(i + 1)}: {f}")
    # a stock top-level package entry for comparison with a new one
    for i in range(len(a.exports)):
        if a.exports[i]["outer"] == 0:
            f = export_fields(a.export_raw[i])
            if f["netcounts"]:
                print(f"   stock top-level package for comparison: #{i + 1} {a.obj_path(i + 1)}: {f}")
                break
    print("== depends")
    ca, enda = depends_counts(a, len(a.exports))
    cb, endb = depends_counts(b, len(b.exports))
    print(f"   stock: {len(ca)} entries, {sum(1 for c in ca if c)} non-empty, ends at {enda} (header {a.header_size})")
    print(f"   ours:  {len(cb)} entries, {sum(1 for c in cb if c)} non-empty, ends at {endb} (header {b.header_size})")
    print(f"   first export data: stock {min(e['off'] for e in a.exports if e['size'])}, "
          f"ours {min(e['off'] for e in b.exports if e['size'])}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
