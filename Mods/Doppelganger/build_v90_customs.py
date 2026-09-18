"""v90 (customs): every texture in the 131 head / skin packages and the two default packages a byte-exact
derivative of its original (upk_reinline_exact.py), so delta_make.py can source them from the player's
files: Jack's TPS textures inline and exact (they were DXT re-encodes of umodel exports), the three
Axton heads' BL2 textures streamed from BL2's own caches as BL2 streams them (they were inlined too).
Looks the same; 91 MB of the 145 MB customization set stops being ours (2026-09-17).

    python build_v90_customs.py [--dry] [--only <substring>]

Reads and writes the live DLC/Tulip/Compat/Content set; the previous files go to
upk backups/DLC_Tulip_Content/customs_before_exact/.
"""
import glob
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from upk_dump_props import Pkg  # noqa: E402
from upk_reinline_exact import Src  # noqa: E402
from build_customs import tag_problems  # noqa: E402

GAME = r"D:\Steam\steamapps\common\Borderlands 2"
TPS = r"D:\Steam\steamapps\common\BorderlandsPreSequel"
LIVE = os.path.join(GAME, "DLC", "Tulip", "Compat", "Content")
BACKUP = os.path.join(os.path.dirname(HERE), "upk backups", "DLC_Tulip_Content", "customs_before_exact")
WORK = os.path.join(os.environ.get("TEMP", "."), "doppel_v90")
TPS_CD_DIRS = [os.path.join(TPS, "DLC", d, sub, "Content") for d, sub in (("Quince", "Compat"), ("Marigold", "Lic"), ("Marigold", "Compat"), ("Petunia", "Lic"), ("Petunia", "Compat"), ("Crocus", "Compat"))]
TPS_TFC = ";".join(os.path.join(TPS, "DLC", d, "Compat", "Textures") for d in ("Quince", "Marigold", "Petunia", "Crocus")) + ";" + os.path.join(TPS, "WillowGame", "CookedPCConsole")
BL2_HEADS = {   # ours -> Axton's BL2 package
    "Head_Pumpkin": os.path.join(GAME, "DLC", "Flax", "Compat", "Content", "CD_Soldier_Head_Pumpkin_SF.upk"),
    "Head_Crustacean": os.path.join(GAME, "DLC", "Nasturtium", "Compat", "Content", "CD_Soldier_Head_SoldierE_SF.upk"),
    "Head_HeadOfHyperion": os.path.join(GAME, "DLC", "Gardenia01", "Compat", "Content", "CD_Soldier_Head_SoldHP01b_SF.upk"),
}
GENERAL = [os.path.join(TPS, "DLC", "Quince", "Compat", "Content", "Quince_Doppel_Streaming_SF.upk")]


def run(tool, *args):
    r = subprocess.run([sys.executable, os.path.join(HERE, tool)] + list(args), cwd=HERE, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit(f"{tool} failed:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}")
    return r.stdout


def sources_for(leaf):
    out = []
    if leaf in BL2_HEADS:
        out.append(BL2_HEADS[leaf])
    twin = os.path.join(GAME, "DLC", "Tulip", "Compat", "Content", f"CD_Mechro_{leaf}_SF.upk")   # the BL2 template: shared textures mirror BL2
    if os.path.isfile(twin):
        out.append(twin)
    for d in TPS_CD_DIRS:
        cand = os.path.join(d, f"CD_Doppel_{leaf}_SF.upk")
        if os.path.isfile(cand):
            out.append(cand)
            break
    return out + GENERAL


def tfc_names(src_path):
    """The TextureFileCacheName values a BL2 source's textures carry (names our package must know)."""
    from upk_reinline_from_tps import parse_texture
    s = Src(src_path)
    names = set()
    for idxs in s.textures.values():
        for ti in idxs:
            _, _, tfc, _, _ = parse_texture(s.pkg, ti)
            if tfc:
                names.add(tfc)
    return names


def main():
    dry = "--dry" in sys.argv
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(BACKUP, exist_ok=True)
    files = sorted(glob.glob(os.path.join(LIVE, "CD_Doppelganger_*_SF.upk")))
    changed = []
    for f in files:
        name = os.path.basename(f)
        leaf = name[len("CD_Doppelganger_"):-len("_SF.upk")]
        if only and only not in name:
            continue
        srcs = sources_for(leaf)
        a = os.path.join(WORK, "a.upk")
        b = os.path.join(WORK, "b.upk")
        shutil.copyfile(f, a)
        if leaf in BL2_HEADS:
            need = tfc_names(BL2_HEADS[leaf])
            have = set(Pkg(a).names)
            missing = sorted(need - have)
            if missing:
                run("upk_add_names.py", a, b, *missing)
                a, b = b, a
        out = run("upk_reinline_exact.py", a, b, "--sources", ";".join(srcs), "--tps-tfc", TPS_TFC, *(["--dry"] if dry else []))
        lines = [l for l in out.splitlines() if "inline from" in l or "mirrors BL2" in l and "already" not in l]
        summary = out.strip().splitlines()[-1]
        print(f"{name}: {summary}")
        for l in lines:
            print("   " + l.strip()[:170])
        if dry or summary.startswith("0 texture"):
            continue
        a, b = b, a
        run("upk_compact.py", a, b)
        a, b = b, a
        run("upk_relayout.py", a, b)
        a, b = b, a
        problems = tag_problems(Pkg(a))
        if problems:
            raise SystemExit(f"{name}: broken after rewrite: {problems[0]}")
        if not os.path.exists(os.path.join(BACKUP, name)):
            shutil.copyfile(f, os.path.join(BACKUP, name))
        shutil.copyfile(a, f)
        changed.append(name)
    print(f"{len(changed)} package(s) rewritten" + (" (dry run: none)" if dry else ""))


if __name__ == "__main__":
    main()
