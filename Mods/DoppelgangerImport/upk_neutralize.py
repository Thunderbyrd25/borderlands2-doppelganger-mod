"""
Bisect helper: empty the serialized data of exports (property-only classes)
so the objects still exist but carry nothing -- NetIndex + FName None.

Only valid for classes whose Serialize is the plain UObject one (ParticleSystem,
ParticleSpriteEmitter, ParticleLODLevel, ParticleModule*, Distribution*,
Behavior*, definitions...). Materials, textures and meshes have native
trailers and must NOT be emptied this way.

Usage:  python upk_neutralize.py <in.upk> <out.upk> <export path prefix> [...]
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_import_shadercache import Package  # noqa: E402

NATIVE = {"Material", "MaterialInstanceConstant", "Texture2D", "StaticMesh", "SkeletalMesh", "AnimSequence",
          "PhysicsAsset", "Package", "ShaderCache"}


def main(src, out, prefixes, to_package=False, force_package=False):
    p = Package(src)
    d = p.buf
    none_idx = p.name_index["None"]
    core_pkg = p.find_import("Core.Package")
    done = skipped = 0
    for j, e in enumerate(p.exports):
        try:
            path = p.obj_path(j + 1)
            cls = p.obj_path(e["class"]).split(".")[-1]
        except Exception:
            continue
        if not any(path == x or path.startswith(x + ".") for x in prefixes):
            continue
        if cls in NATIVE or force_package:
            if (to_package or force_package) and cls != "Package":
                # turn it into an empty Package object: class -> Core.Package
                # import, data -> NetIndex -1 + None (what group exports carry)
                struct.pack_into("<i", d, e["entry_pos"], -(core_pkg + 1))
                blob = struct.pack("<i", -1) + struct.pack("<ii", none_idx, 0)
                new_off = len(d)
                d += blob
                struct.pack_into("<ii", d, e["entry_pos"] + 32, len(blob), new_off)
                done += 1
                print(f"   -> Package stub {path} [{cls}]")
                continue
            skipped += 1
            print(f"   keep (native) {path} [{cls}]")
            continue
        # keep the native header in front of the tagged properties: 4 bytes
        # (NetIndex) for plain objects, 8 for UComponent-derived ones
        # (Distribution*: an extra int before the first tag). Detect it by
        # finding where a valid property tag (or None) starts.
        hdr = None
        for cand in (4, 8, 12):
            try:
                n1 = p.name(struct.unpack_from("<i", d, e["off"] + cand)[0])
                if n1 == "None":
                    hdr = cand
                    break
                t1 = p.name(struct.unpack_from("<i", d, e["off"] + cand + 8)[0])
                if t1.endswith("Property"):
                    hdr = cand
                    break
            except Exception:
                pass
        if hdr is None:
            skipped += 1
            print(f"   keep (unknown header) {path} [{cls}]")
            continue
        blob = bytes(d[e["off"]:e["off"] + hdr]) + struct.pack("<ii", none_idx, 0)
        new_off = len(d)
        d += blob
        struct.pack_into("<ii", d, e["entry_pos"] + 32, len(blob), new_off)
        done += 1
    open(out, "wb").write(bytes(d))
    print(f"emptied {done} export(s), kept {skipped} native; wrote {out}")


if __name__ == "__main__":
    args = [a for a in sys.argv[3:] if not a.startswith("--")]
    main(sys.argv[1], sys.argv[2], args, "--natives-to-package" in sys.argv, "--force-package" in sys.argv)
