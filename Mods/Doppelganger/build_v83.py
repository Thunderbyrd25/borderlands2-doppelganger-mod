"""v83: the third-person wrist-laser props' material (Mati_WirstLasers, TPS's instance parented to Jack's
body instance) still carried TPS's compiled permutation (shader-map id ec3a1ef0..., a null texture slot);
BL2 has no shader for it and drew a washed-out ghost (first seen on the inventory model, 2026-09-17).
Its parent Mati_Doppelganger_Body is BL2-compiled (57d52f29...), so that tail is grafted on with the
wrist textures in the body-texture slots, as the heads' materials are built."""
import os
import shutil
import subprocess
import sys

D = r"C:\Users\Isaac\Documents\borderlands2-doppelganger-mod\Mods\Doppelganger"
B = r"C:\Users\Isaac\Documents\borderlands2-doppelganger-mod\Mods\upk backups\DLC_Tulip_Content"
src = os.path.join(B, "GD_Doppelganger_Streaming_digijack_v82.upk")
dst = os.path.join(B, "GD_Doppelganger_Streaming_digijack_v83.upk")
T = "Quince_Char_Doppelganger.Textures."
MAP = ",".join(f"{T}{a}={T}{b}" for a, b in (("HJBDBody_Nrm", "HJBD_WristLaser_N"), ("HJBDBody_Dif", "HJBD_WristLaser_D")))


def run(*args, tail=1):
    r = subprocess.run([sys.executable] + list(args), cwd=D, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print("FAILED:", args[0], args[1:3], chr(10), r.stdout[-3000:], chr(10), r.stderr[-2000:])
        sys.exit(1)
    for l in r.stdout.strip().splitlines()[-tail:]:
        print("  ", l[:220])


a, b = os.path.join(B, "v83_a.upk"), os.path.join(B, "v83_b.upk")
shutil.copyfile(src, a)


def step(tool, *args):
    global a, b
    run(tool, a, b, *args)
    a, b = b, a


step("digijack_shadercache.py")
step("upk_graft_tail.py", "Quince_Char_Doppelganger.Materials.Mati_WirstLasers", "Quince_Char_Doppelganger.Materials.Mati_Doppelganger_Body", "--map=" + MAP)
step("digijack_shadercache.py")
step("upk_compact.py")
step("digijack_shadercache.py")
shutil.copyfile(a, dst)
for t in (a, b):
    if os.path.exists(t):
        os.remove(t)
print("wrote", dst, os.path.getsize(dst))
