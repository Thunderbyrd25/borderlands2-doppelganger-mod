"""v87: Supply and Demand's ally regen. TPS gave its second effect EffectTarget TARGET_Allies_ExcludeSelf,
an enum value BL2 does not have; the loader reads an unknown enum name as the MAX value, so the effect
targeted nobody and allies never regenerated (Nucleus co-op test, 2026-09-17). BL2's TARGET_Allies with
bIncludeSelfAsTarget=False (already False) is the same set: Maya's Elated is TARGET_Allies with the flag
True to reach Maya too. Jack keeps his own full-value entry [0]."""
import os
import shutil
import subprocess
import sys

D = r"C:\Users\Isaac\Documents\borderlands2-doppelganger-mod\Mods\Doppelganger"
B = r"C:\Users\Isaac\Documents\borderlands2-doppelganger-mod\Mods\upk backups\DLC_Tulip_Content"
src = os.path.join(B, "GD_Doppelganger_Streaming_digijack_v86.upk")
dst = os.path.join(B, "GD_Doppelganger_Streaming_digijack_v87.upk")
SKILL = "Quince_Doppel_FreeEnterprise.Skills.SupplyAndDemand"


def run(*args, tail=1):
    r = subprocess.run([sys.executable] + list(args), cwd=D, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print("FAILED:", args[0], args[1:3], chr(10), r.stdout[-3000:], chr(10), r.stderr[-2000:])
        sys.exit(1)
    for l in r.stdout.strip().splitlines()[-tail:]:
        print("  ", l[:220])
    return r.stdout


a, b = os.path.join(B, "v87_a.upk"), os.path.join(B, "v87_b.upk")
shutil.copyfile(src, a)


def step(tool, *args):
    global a, b
    run(tool, a, b, *args)
    a, b = b, a


step("upk_add_names.py", "TARGET_Allies")
step("digijack_shadercache.py")
step("upk_set_tag.py", SKILL, "SkillEffectDefinitions[1].EffectTarget", "TARGET_Allies")
step("upk_compact.py")                 # each shader-cache run appends a fresh blob + tables; drop the dead ones
step("digijack_shadercache.py")
out = run("upk_dump_props.py", a, SKILL, tail=0)
assert "EffectTarget : EEffectTarget = TARGET_Allies\n" in out and "TARGET_Allies_ExcludeSelf" not in out, out[:2000]
# the net indices and package GUIDs a joining client checks must be untouched
assert "0 changed" in run("upk_fix_net_indices.py", "--dry", a, tail=0), "net indices moved"
assert "0 GUID(s) to stamp" in run("upk_stamp_package_guids.py", "--dry", a, tail=0), "package GUIDs moved"
shutil.copyfile(a, dst)
for t in (a, b):
    if os.path.exists(t):
        os.remove(t)
print("wrote", dst, os.path.getsize(dst))
