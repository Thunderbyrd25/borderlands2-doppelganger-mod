"""v88: Optimism's and Potential's own particles. TPS's Explosion_Digijack_Optimism / _Potential spawn
Quince_FX.Particles.PS_DigiJack_Optimism / PS_DigiJack_Potential; ours carried BL2's shield novas as
stand-ins since the v55 explosion wiring. Both systems are copied from Jack's TPS streaming file with
their children. Every material but four is a BL2 resident reached through imports (Startup, or
WillowGame.upk for Mati_Black_Smoke / Mati_Explosive_Spikes / Mati_Fireworks_Crate_Explosion_02 /
Math_Based_Spark_Mat); the four: TPS's cube face material and cube mesh on the two DigiMesh emitters
go the DeRez way (Deathtrap's Slag cube instance in the file, digijack's neutral runtime instance
over it, our fixed TPS cube mesh), the Spikes streaks take BL2's Math_Based_Spark_Mat master, and the
two Eridian-bolt sheets of Potential take the barrage comet's MI_FX_MortarBolts (runtime: MortarBolts)."""
import os
import shutil
import subprocess
import sys

D = r"C:\Users\Isaac\Documents\borderlands2-doppelganger-mod\Mods\Doppelganger"
B = r"C:\Users\Isaac\Documents\borderlands2-doppelganger-mod\Mods\upk backups\DLC_Tulip_Content"
S = r"C:\Users\Isaac\AppData\Local\Temp\claude\c--Users-Isaac-Documents-2026-project\0faaa755-65bf-4496-bcbe-ee237f7d1ae7\scratchpad"
SF = os.path.join(S, "tps_streaming.dec")          # Quince_Doppel_Streaming_SF.upk, decompressed
src = os.path.join(B, "GD_Doppelganger_Streaming_digijack_v87.upk")
dst = os.path.join(B, "GD_Doppelganger_Streaming_digijack_v88.upk")
OPT = "Quince_FX.Particles.PS_DigiJack_Optimism"
POT = "Quince_FX.Particles.PS_DigiJack_Potential"
CUBE_MAT = "FX_Tulip_CHAR_Mechromancer.Materials.Mat_DigistructCube_Slag"
CUBE_MESH = "Quince_FX.Meshes.DigistructCube_Group_Smesh|StaticMesh"
SPARK = "FX_Shared_Materials.Materials.Math_Based_Spark_Mat"
BOLTS = "Quince_FX.Materials.MI_FX_MortarBolts|MaterialInstanceConstant"
EXPLOSIONS = {"GD_Quince_JackClone.Explosion.Explosion_Digijack_Optimism": OPT, "GD_Quince_JackClone.Explosion.Explosion_Digijack_Potential": POT}


def run(*args, tail=1):
    r = subprocess.run([sys.executable] + list(args), cwd=D, capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = r.stdout.strip().splitlines()
    if r.returncode != 0:
        print("FAILED:", args[0], args[3:] if len(args) > 3 else "", chr(10), r.stdout[-3000:], chr(10), r.stderr[-2000:])
        sys.exit(1)
    for l in lines[-tail:]:
        print("  ", l[:240])
    return r.stdout


a, b = os.path.join(B, "v88_a.upk"), os.path.join(B, "v88_b.upk")
for t in (a, b):
    if os.path.exists(t):
        os.remove(t)
cur = src


def nxt():
    return b if cur != b else a


def step(tool, *args, tail=1):
    global cur
    out = nxt()
    if tool == "upk_copy_exports.py":
        run(tool, cur, args[0], out, *args[1:], tail=tail)
    else:
        run(tool, cur, out, *args, tail=tail)
    cur = out


def relayout():
    step("digijack_shadercache.py")


def settag(export, tag, value):
    step("upk_set_tag.py", export, tag, value)


print("== relayout")
relayout()
print("== particle systems")
step("upk_copy_exports.py", SF, OPT, POT, "--children", tail=16)
relayout()
step("upk_fix_name_numbers.py")
relayout()
print("== audit (before the deliberate relinks; the PhysX system TPS names has no BL2 twin)")
r = subprocess.run([sys.executable, "upk_verify_copy.py", cur, SF, "--prefix=Quince_FX.Particles.PS_DigiJack_Optimism,Quince_FX.Particles.PS_DigiJack_Potential"],
                   cwd=D, capture_output=True, text=True, encoding="utf-8", errors="replace")
print("   " + chr(10).join("   " + l for l in r.stdout.strip().splitlines()[-6:]).strip())
assert "0 wrong references" in r.stdout, "copy audit found wrong references"
print("== materials and meshes")
settag(f"{OPT}.ParticleModuleRequired_1", "Material", CUBE_MAT)
settag(f"{OPT}.ParticleModuleRequired_3", "Material", CUBE_MAT)
settag(f"{OPT}.ParticleModuleTypeDataMesh_0", "Mesh", CUBE_MESH)
settag(f"{OPT}.ParticleModuleRequired_4", "Material", SPARK)
settag(f"{POT}.ParticleModuleRequired_8", "Material", BOLTS)
settag(f"{POT}.ParticleModuleRequired_9", "Material", BOLTS)
print("== explosions")
for expl, ps in EXPLOSIONS.items():
    settag(expl, "ExplosionScale[0].ExplosionPSTemplate", ps + "|ParticleSystem")
print("== compact + cache")
step("upk_compact.py")
relayout()
print("== net indices for the new exports, GUIDs untouched")
run("upk_fix_net_indices.py", cur, tail=4)
assert "0 GUID(s) to stamp" in run("upk_stamp_package_guids.py", "--dry", cur, tail=0), "package GUIDs moved"
out = run("upk_dump_props.py", cur, *EXPLOSIONS, tail=0)
assert out.count("ExplosionPSTemplate -> Quince_FX.Particles.PS_DigiJack_") == 2, out[:3000]
shutil.copyfile(cur, dst)
for t in (a, b):
    if os.path.exists(t):
        os.remove(t)
print("wrote", dst, os.path.getsize(dst))
