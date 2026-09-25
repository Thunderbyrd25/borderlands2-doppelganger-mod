"""
Build a Borderlands 2 Startup.upk with the Pre-Sequel's lasers copied into it.

    python build_lasers.py [--set=dahl|full|none | --roots=a,b,c] [--keep] [--install]

The 2026-09-22 build took every laser object it could reach, 4032 exports under 54 roots, and over
half of that is beam and elemental effects for guns a first test never fires. It also crashed, and
with no script behind it there was no way to bisect: every guess cost a boot. This is that script.
`--set=dahl` is the subset FINDINGS.md argued for from the start, the Dahl being the only laser
whose firing mode is not a beam.

Sources are the players' own files and nothing from them is redistributed:
  Borderlands 2  WillowGame/CookedPCConsole/Startup.upk   (stock: see VANILLA below)
  Pre-Sequel     WillowGame/CookedPCConsole/Startup.upk

Steps, each a tool in Mods/Doppelganger: decompress both (they are fully compressed, no readable
summary), put our tables at EOF (the copier requires it), copy the chosen roots with their children,
fix the native blocks the copier leaves as the source's bytes, tables to EOF again, compress.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.abspath(os.path.join(HERE, "..", "Doppelganger"))
WORK = os.path.join(HERE, "work")
BL2 = r"D:\Steam\steamapps\common\Borderlands 2"
TPS = r"D:\Steam\steamapps\common\BorderlandsPreSequel"
# the stock file, kept outside the game tree: a .upk backup in a content folder is a second package
VANILLA = os.path.abspath(os.path.join(HERE, "..", "upk backups", "Startup.vanilla.compressed.upk.bak"))
TPS_STARTUP = os.path.join(TPS, "WillowGame", "CookedPCConsole", "Startup.upk")

# TPS names its shared base packages GD_Cork_* / Common_Co_* where Borderlands 2 has the same
# objects under the plain name; imports naming those resolve to ours instead of being copied.
REMAP = "GD_Cork_Impacts=GD_Impacts,D_Cork_Attributes=D_Attributes"

# Everything the Dahl needs and nothing else. What is deliberately absent, and why:
#   FX_CO_Wep_Laser*, FX_CO_Wep_Ice*, FX_ENV_Sparks*, gd_co_effects   2600+ exports of muzzle,
#       beam and elemental effects. References to them resolve to None, so the gun fires without
#       flash or impact art, which is the right trade for a first load.
#   GD_Cork_Weap_Lasers.Skills, .A_Weapons_Unique/_Legendary/_Mission   the unique guns, and the
#       home of OzBehavior_IsTargetDead / OzBehavior_GetRandomEnemyInRange, classes BL2 lacks.
#   GD_Cork_Weap_Lasers.Projectiles.Projectile_Tesla                    the third such behaviour.
#   GD_Cork_Weap_Lasers.Sight, FX_WEP_Scopes                            scope meshes, and TPS
#       serialises StaticMesh differently from BL2 (all 54 shared meshes differ in size).
#   D_Attributes.OxygenResourcePool, .WeaponContinuousDamageResourcePool  oxygen and the Maliwan
#       beam's heat pool; the first needs OzOxygenResourcePool, which BL2 does not have.
DAHL = [
    "GD_Cork_Weap_Lasers.A_Weapons", "GD_Cork_Weap_Lasers.Body", "GD_Cork_Weap_Lasers.Barrel",
    "GD_Cork_Weap_Lasers.Stock", "GD_Cork_Weap_Lasers.FrontGrip", "GD_Cork_Weap_Lasers.Accessory",
    "GD_Cork_Weap_Lasers.elemental", "GD_Cork_Weap_Lasers.Name", "GD_Cork_Weap_Lasers.Misc",
    "GD_Cork_Weap_Lasers.ManufacturerMaterials", "GD_Cork_Weap_Lasers.FiringModes",
    "GD_Cork_Weap_Lasers.AnimTree",
    "Weap_Co_Lasers", "Anim_Co_1st_Person.Laser", "Common_Co_GunMaterials",
    "D_Attributes.AmmoResource_Combat_Laser", "D_Attributes.Weapon", "D_Attributes.WeaponManufacturer",
    "D_Attributes.WeaponDamageType", "D_Attributes.DamageTypeModifers", "D_Attributes.GameplayAttributes",
    "D_Resources.AmmoResources", "D_Resourcepools.AmmoPools",
    "GD_Laser", "GD_BlackMarket.Upgrades_Ammo", "GD_InventoryPresentations.Definitions",
    "fx_shared_items.Textures.ItemCards", "Common_GunTextures.CompTextures",
]

# the whole 2026-09-22 set, for comparison; work/_added_paths.txt has it export by export
FULL = ["GD_Cork_Weap_Lasers", "Weap_Co_Lasers", "Anim_Co_1st_Person", "Common_Co_GunMaterials",
        "D_Attributes", "D_Resources", "D_Resourcepools", "GD_Laser", "GD_BlackMarket",
        "GD_InventoryPresentations", "fx_shared_items", "Common_GunTextures", "FX_CO_Wep_Laser",
        "FX_CO_Wep_Laser_Px", "FX_WEP_Scopes", "gd_co_effects", "GD_Weap_Accessories"]


def _added_packages(ours_path, stock_path):
    """Object paths in ours that the stock package does not have."""
    sys.path.insert(0, TOOLS)
    from upk_dump_props import Pkg                                              # noqa: PLC0415
    stock = Pkg(stock_path)
    have = {stock.obj_path(j + 1) for j in range(len(stock.exports))}
    ours = Pkg(ours_path)
    return [p for p in (ours.obj_path(j + 1) for j in range(len(ours.exports))) if p not in have]


def run(script, *args, ok=(0,)):
    """ok lists the acceptable exit codes: the check_* tools return 1 to mean "found some"."""
    cmd = [sys.executable, os.path.join(TOOLS, script), *[str(a) for a in args]]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode not in ok:
        print(r.stdout[-4000:])
        print(r.stderr[-2000:], file=sys.stderr)
        raise SystemExit(f"{script} failed")
    return r.stdout


def main(which, keep, install):
    os.makedirs(WORK, exist_ok=True)
    w = lambda n: os.path.join(WORK, n)                                          # noqa: E731

    for src, out, what in ((VANILLA, w("_bl2.dec.upk"), "Borderlands 2"),
                           (TPS_STARTUP, w("_tps.dec.upk"), "Pre-Sequel")):
        if not os.path.exists(out) or not keep:
            if not os.path.exists(src):
                raise SystemExit(f"{what} Startup.upk not found at {src}")
            print(f"decompressing {what} Startup ...")
            run("upk_decompress_full.py", src, out)

    print("tables to EOF ...")
    run("upk_relayout.py", w("_bl2.dec.upk"), w("_base.upk"))

    roots = which if isinstance(which, list) else {"dahl": DAHL, "full": FULL, "none": []}[which]
    print(f"copying {len(roots)} root(s) [{which}] ...")
    if not roots:
        # the control: vanilla through the whole pipeline, nothing copied. It says whether a
        # failure is in the laser data or in what the pipeline does to the file, the relayout
        # to tables-at-EOF above all, which is not how Gearbox ships Startup.upk.
        import shutil                                                        # noqa: PLC0415
        shutil.copyfile(w("_base.upk"), w("_copied.upk"))
        out = ""
    else:
        out = run("upk_copy_exports.py", w("_base.upk"), w("_tps.dec.upk"), w("_copied.upk"),
                  *roots, "--children", f"--remap-imports={REMAP}")
    nones = [l for l in out.splitlines() if "-> None" in l or "not found" in l]
    print(out.splitlines()[-1] if out.strip() else "(no output)")
    print(f"{len(nones)} reference(s) could not be resolved and became None")
    with open(w("_unresolved.txt"), "w", newline="\n") as fh:
        fh.write("\n".join(nones))

    print("native blocks: behavior provider tails ...")
    run("upk_fix_bpd_tails.py", w("_copied.upk"), w("_tps.dec.upk"), w("_bpd.upk"))
    # the skeletal mesh fixer adds any missing bone name, and ensure_name only works on the
    # tables-at-EOF layout: on a stock layout it shifts every offset past the name table and the
    # package becomes 900+ exports of out-of-range name indices (2026-09-23).
    run("upk_relayout.py", w("_bpd.upk"), w("_fixed.upk"))

    sys.path.insert(0, TOOLS)
    from upk_check_tails import tagged_end, body_start                          # noqa: PLC0415
    from upk_dump_props import Pkg                                              # noqa: PLC0415
    ours, src = Pkg(w("_fixed.upk")), Pkg(w("_tps.dec.upk"))
    srci = {}
    for j in range(len(src.exports)):
        srci.setdefault(src.obj_path(j + 1), j + 1)
    todo = {}
    for j in range(len(ours.exports)):
        path, cls = ours.obj_path(j + 1), ours.class_of(j + 1).split(".")[-1]
        size, off = ours.exports[j][4], ours.exports[j][5]
        si = srci.get(path)
        if size == 0 or si is None or cls not in ("Texture2D", "SkeletalMesh"):
            continue
        end = tagged_end(ours, body_start(ours, j + 1), off + size)
        ssize, soff = src.exports[si - 1][4], src.exports[si - 1][5]
        send = tagged_end(src, body_start(src, si), soff + ssize)
        if end is None or send is None or off + size - end <= 0:
            continue
        if soff + ssize - send == off + size - end and ours.t[end:off + size] == src.t[send:soff + ssize]:
            todo.setdefault(cls, []).append(path)

    for mesh in todo.get("SkeletalMesh", []):
        print(f"native blocks: skeletal mesh {mesh} ...")
        run("upk_fix_skelmesh_copy.py", w("_fixed.upk"), w("_tps.dec.upk"), mesh)
    if todo.get("Texture2D"):
        print(f"native blocks: rebasing {len(todo['Texture2D'])} texture(s) ...")
        run("upk_fix_texture_copy.py", w("_fixed.upk"), w("_tps.dec.upk"), *todo["Texture2D"])
    print(run("upk_check_tails.py", w("_fixed.upk"), w("_tps.dec.upk"), w("_bl2.dec.upk"),
              ok=(0, 1)).strip())

    # Every export carries a NetIndex, and its top-level package carries the budget (the
    # GenerationNetObjectCount in the export table) those indices must stay under. The copier brings
    # TPS's numbering across and gives the new inner package a budget of 0, so the engine sizes its
    # net-object array at zero and then indexes it: an access violation reading a tiny address, with
    # INDEX_NONE in the registers, before the log reaches FaceFX. It happens for ANY object added to
    # Startup.upk - two textures that reference nothing are enough (2026-09-23).
    #
    # --only matters. Run bare, the fixer also wants to renumber 11 STOCK packages, and it wants the
    # same on an untouched vanilla file, so those are false positives from the Gearbox icon
    # SwfMovie/Texture2D path collision. Only the packages this build added get rewritten.
    if roots:
        added = sorted({p_.split(".")[0] for p_ in _added_packages(w("_fixed.upk"), w("_bl2.dec.upk"))})
        if added:
            print(f"net indices for {len(added)} added package(s) ...")
            out = run("upk_fix_net_indices.py", f"--only={','.join(added)}",
                      "--stock", w("_bl2.dec.upk"), w("_fixed.upk"))
            for line in out.splitlines():
                if "budget" in line:
                    print("   " + line.strip())

    # Startup.upk must go back to the stock layout: tables in the header, data after,
    # TotalHeaderSize covering them. A relayouted Startup (tables at EOF) kills the game before the
    # log reaches FaceFX even when all 55087 exports are byte-identical to the stock file.
    print("canonical layout ...")
    print(run("upk_canonical.py", w("_fixed.upk"), w("_final.dec.upk"),
              f"--summary-from={w('_bl2.dec.upk')}").strip().splitlines()[0])
    print("compressing ...")
    print(run("upk_compress_full.py", w("_final.dec.upk"), w("Startup.lasers.upk"), "--verify").strip())
    print(run("upk_check_names.py", w("_final.dec.upk"), ok=(0, 1)).strip())

    if install:
        dst = os.path.join(BL2, "WillowGame", "CookedPCConsole", "Startup.upk")
        size = os.path.getsize(w("_final.dec.upk"))
        with open(w("Startup.lasers.upk"), "rb") as fh:
            data = fh.read()
        with open(dst, "wb") as fh:
            fh.write(data)
        with open(dst + ".uncompressed_size", "wb") as fh:
            fh.write(f"{size}\r\n".encode())
        print(f"installed {len(data)} B, sidecar {size}")


if __name__ == "__main__":
    a = sys.argv[1:]
    explicit = next((x.split("=", 1)[1] for x in a if x.startswith("--roots=")), None)
    main(explicit.split(",") if explicit else
         next((x.split("=", 1)[1] for x in a if x.startswith("--set=")), "dahl"),
         "--keep" in a, "--install" in a)
