"""v89: byte-exact textures. Jack's body / head / arms / class-mod / wrist-laser textures and a few FX
sheets were inlined through a DXT re-encoder from umodel PNG exports (v58-v65): the same picture, not
the same bytes, so the release could not describe them as copies of the player's TPS files
(delta_make.py, 2026-09-17: 27 MB of the streaming file was "ours" for that reason). Every mip is
now the TPS original's, inline and raw (upk_reinline_from_tps.py). Bolts_Omni stays as it is: it is
a greyscale composite the SubUV master needs, to be rebuilt from the original another way."""
import os
import shutil
import subprocess
import sys

D = r"C:\Users\Isaac\Documents\borderlands2-doppelganger-mod\Mods\Doppelganger"
B = r"C:\Users\Isaac\Documents\borderlands2-doppelganger-mod\Mods\upk backups\DLC_Tulip_Content"
S = r"C:\Users\Isaac\AppData\Local\Temp\claude\c--Users-Isaac-Documents-2026-project\0faaa755-65bf-4496-bcbe-ee237f7d1ae7\scratchpad"
TPS = r"D:\Steam\steamapps\common\BorderlandsPreSequel"
TFC_DIRS = ";".join((os.path.join(TPS, "DLC", "Quince", "Compat", "Textures"), os.path.join(TPS, "WillowGame", "CookedPCConsole")))
src = os.path.join(B, "GD_Doppelganger_Streaming_digijack_v88.upk")
dst = os.path.join(B, "GD_Doppelganger_Streaming_digijack_v89.upk")
STREAMING = {   # ours = TPS (in Quince_Doppel_Streaming_SF)
    **{f"Quince_Char_Doppelganger.Textures.{leaf}": f"Char_Quince_Doppel.Textures.{leaf}" for leaf in
       ("HJBDHead_Nrm", "HJBDHead_Mask", "HJBDHead_Dif", "HJBDBody_Nrm", "HJBDBody_Mask", "HJBDBody_Dif",
        "HJBDArms_Nrm", "HJBDArms_Mask", "HJBDArms_Dif", "HJBD_WristLaser_D", "HJBD_WristLaser_N")},
    "Quince_FX.Textures.T_FX_Rainbow_D": "Quince_FX.Textures.T_FX_Rainbow_D",
    "Quince_FX.Textures.ProjectileTrail": "FX_CO_FinalBoss.Textures.ProjectileTrail",
    "FX_Fast_Travel.Textures.Moonshot_Fire": "FX_Fast_Travel.Textures.Moonshot_Fire",
    "Quince_FX.Textures.T_FX_Disillusioned_SadJack_M": "Quince_FX.Textures.T_FX_Disillusioned_SadJack_M",
    "Quince_FX.Textures.T_FX_Disillusioned_SadJack_D": "Quince_FX.Textures.T_FX_Disillusioned_SadJack_D",
}
STARTUP = {f"Item_Quince_ClassMods.Textures.{leaf}": f"Item_Quince_ClassMods.Textures.{leaf}" for leaf in ("HJBDClassMod_Dif", "HJBDClassMod_Nrm", "HJBDClassMod_Mask")}


def run(*args, tail=1):
    r = subprocess.run([sys.executable] + list(args), cwd=D, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print("FAILED:", args[0], chr(10), r.stdout[-3000:], chr(10), r.stderr[-2000:])
        sys.exit(1)
    for l in r.stdout.strip().splitlines()[-tail:]:
        print("  ", l[:200])
    return r.stdout


a, b = os.path.join(B, "v89_a.upk"), os.path.join(B, "v89_b.upk")
shutil.copyfile(src, a)


def step(tool, *args, tail=1):
    global a, b
    run(tool, a, b, *args, tail=tail)
    a, b = b, a


step("digijack_shadercache.py")
step("upk_reinline_from_tps.py", os.path.join(S, "tps_streaming.dec"), TFC_DIRS, *[f"{o}={t}" for o, t in STREAMING.items()], tail=len(STREAMING) + 1)
step("digijack_shadercache.py")
step("upk_reinline_from_tps.py", os.path.join(S, "tps_startup.dec"), TFC_DIRS, *[f"{o}={t}" for o, t in STARTUP.items()], tail=len(STARTUP) + 1)
step("upk_compact.py")
step("digijack_shadercache.py")
assert "0 changed" in run("upk_fix_net_indices.py", "--dry", a, tail=0), "net indices moved"
assert "0 GUID(s) to stamp" in run("upk_stamp_package_guids.py", "--dry", a, tail=0), "package GUIDs moved"
shutil.copyfile(a, dst)
for t in (a, b):
    if os.path.exists(t):
        os.remove(t)
print("wrote", dst, os.path.getsize(dst))
