"""v84: vehicle and turret crew animations. Jack's body class carried Gaige's DLCVehicleAnimSetMappings
(BanditTechnical/LightRunner/BanditTurret_Mechromancer; female rig; and Pawn_CannonTurret -> None,
which falls back to the bandit rig's Anim_Cannon_Bandit: Boom Boom's cannon looked wrong, 2026-09-17).
Jack is on the male rig (Skel_Doppelganger_Body has every one of the Soldier sets' 27 track bones), so
Axton's sets are copied in from where BL2 cooks them and the mappings re-pointed. These live in map /
vehicle streaming files, so they must be exports here (an import of a package that is not a file is
None from the moment ours loads)."""
import os
import shutil
import subprocess
import sys

D = r"C:\Users\Isaac\Documents\borderlands2-doppelganger-mod\Mods\Doppelganger"
B = r"C:\Users\Isaac\Documents\borderlands2-doppelganger-mod\Mods\upk backups\DLC_Tulip_Content"
S = r"C:\Users\Isaac\AppData\Local\Temp\claude\c--Users-Isaac-Documents-2026-project\0faaa755-65bf-4496-bcbe-ee237f7d1ae7\scratchpad\unlocks"
src = os.path.join(B, "GD_Doppelganger_Streaming_digijack_v83.upk")
dst = os.path.join(B, "GD_Doppelganger_Streaming_digijack_v84.upk")
SETS = (  # (decompressed source, AnimSet path)
    (os.path.join(S, "dec_SouthernShelf_Dynamic.upk"), "Anim_SouthernShelf.Anim_Cannon_Soldier"),
    (os.path.join(S, "dec_Frost_Dynamic.upk"), "Anim_Soldier.BanditTurret_Soldier"),
    (os.path.join(S, "dec_GD_BTech_Streaming_SF.upk"), "Anim_Soldier.BanditTechnical_Soldier"),
    (os.path.join(S, "dec_GD_Runner_Streaming_SF.upk"), "Anim_Soldier.LightRunner_Soldier"),
)
BODY = "GD_Doppelganger_Streaming.BodyClass_Mechromancer"
MAPPINGS = {  # index in DLCVehicleAnimSetMappings -> set
    0: "Anim_Soldier.BanditTechnical_Soldier",      # Vehicle_SawBladeTechnical
    1: "Anim_Soldier.BanditTechnical_Soldier",      # Vehicle_CatapultTechnical
    2: "Anim_Soldier.LightRunner_Soldier",          # Vehicle_LightRunnerMG
    3: "Anim_Soldier.LightRunner_Soldier",          # Vehicle_RocketRunner
    4: "Anim_SouthernShelf.Anim_Cannon_Soldier",    # Pawn_CannonTurret (was None -> bandit fallback)
    5: "Anim_Soldier.BanditTurret_Soldier",         # Pawn_BanditTurret
}


def run(*args, tail=1):
    r = subprocess.run([sys.executable] + list(args), cwd=D, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print("FAILED:", args[0], args[1:3], chr(10), r.stdout[-3000:], chr(10), r.stderr[-2000:])
        sys.exit(1)
    for l in r.stdout.strip().splitlines()[-tail:]:
        print("  ", l[:220])


a, b = os.path.join(B, "v84_a.upk"), os.path.join(B, "v84_b.upk")
shutil.copyfile(src, a)


def step(tool, *args):
    global a, b
    run(tool, a, b, *args)
    a, b = b, a


step("digijack_shadercache.py")
for source, path in SETS:
    run("upk_copy_exports.py", a, source, b, path, "--children")
    a, b = b, a
    step("digijack_shadercache.py")
    step("upk_fix_name_numbers.py")
    step("digijack_shadercache.py")
for k, path in MAPPINGS.items():
    step("upk_set_tag.py", BODY, f"DLCVehicleAnimSetMappings[{k}].AnimSet", path + "|AnimSet")
    step("digijack_shadercache.py")
step("upk_set_tag.py", "GD_Doppelganger_Streaming.Vehicles.AnimSets_BTechs_Mechromancer", "Mappings[0].TheAnimSet", "Anim_Soldier.BanditTechnical_Soldier|AnimSet")
step("digijack_shadercache.py")
step("upk_compact.py")
step("digijack_shadercache.py")
shutil.copyfile(a, dst)
for t in (a, b):
    if os.path.exists(t):
        os.remove(t)
print("wrote", dst, os.path.getsize(dst))
