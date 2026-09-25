"""
Put Jack's roster objects into a cooked package: GD_Doppelganger_Package inside GD_Doppelganger_UI.upk.

Until 2026-09-17 characterslot.py constructed them at runtime (package def, character def, class and
name identifiers, the PlayerClassDefinition, the profile save game, the cooldown pool). A runtime
object has no NetIndex, so a host's PlayerReplicationInfo.CharacterNameIdDef (a replicated field)
arrived on joining clients as None: no class icon, no way to know the pawn was Jack's. Cloned here
from the Gaige twins the UI package already carries (it is a Tulip_Startup_SF clone loaded at
import), under the names the runtime uses, with the links between them and the package id baked in;
everything else (names, icons, HUD wiring, paths) characterslot still writes at registration.

    python build_roster.py       rebuilds the live WillowGame/CookedPCConsole/GD_Doppelganger_UI.upk
                                 (previous file kept in upk backups/DLC_Tulip_Content)

It edits the live file in place, which matters: that file carries Gaige's six class-mod textures with
their mips INLINED (upk_inline_from_tfc.py, 2026-09-24). As a Tulip_Startup_SF clone sitting in
CookedPCConsole it cannot route 'CharTextures_tulip' to Tulip's cache, so with the streamed copies
its textures won the path race and Gaige's class mods drew black for anyone without the Ultra HD
pack. Never rebuild this package from a pre-2026-09-24 backup without redoing that step.
"""
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from build_customs import Build, dump  # noqa: E402

GAME = r"D:\Steam\steamapps\common\Borderlands 2"
LIVE = os.path.join(GAME, "WillowGame", "CookedPCConsole", "GD_Doppelganger_UI.upk")
BACKUPS = os.path.join(os.path.dirname(HERE), "upk backups", "DLC_Tulip_Content")
PKG = "GD_Doppelganger_Package"
PACKAGE_ID = 26                      # characterslot.PACKAGE_DEF_ID; the save file records it, never change it
CLONES = [   # template in the UI package, class, our leaf
    ("GD_TulipPackageDef.PackageDef_Tulip", "DownloadablePackageDefinition", "PackageDef_Doppelganger"),
    ("GD_TulipPackageDef.CharacterDef_Tulip", "DownloadableCharacterDefinition", "CharacterDef_Doppelganger"),
    ("GD_TulipPackageDef.CustomItemSetDef_Tulip", "DownloadableItemSetDefinition", "CustomItemSetDef_Doppelganger"),
    ("GD_TulipPackageDef.PlayerClassId.Mechromancer", "PlayerClassIdentifierDefinition", "PlayerClassId_Doppelganger"),
    ("GD_TulipPackageDef.PlayerNameId.Mechromancer", "PlayerNameIdentifierDefinition", "PlayerNameId_Doppelganger"),
    ("GD_Tulip_Mechromancer.Character.CharClass_Mechromancer", "PlayerClassDefinition", "Doppelganger"),
    ("GD_TulipPackageDef.Profiles.Profile_Mechromancer", "PlayerSaveGame", "Profile_Doppelganger"),
    ("GD_Tulip_Mechromancer_Skills.Action.Pool_DeathTrapCoolDown", "ResourcePoolDefinition", "Pool_DigiJackCoolDown"),
]
LINKS = [    # object, tag, target: the roster's own cross references
    ("PackageDef_Doppelganger", "PackageId", str(PACKAGE_ID)),
    ("CharacterDef_Doppelganger", "PackageDef", f"{PKG}.PackageDef_Doppelganger"),
    ("CustomItemSetDef_Doppelganger", "PackageDef", f"{PKG}.PackageDef_Doppelganger"),
    ("PlayerClassId_Doppelganger", "DlcCharacterDef", f"{PKG}.CharacterDef_Doppelganger"),
    ("PlayerNameId_Doppelganger", "CharacterClassId", f"{PKG}.PlayerClassId_Doppelganger"),
    ("PlayerNameId_Doppelganger", "DefaultSaveGame", f"{PKG}.Profile_Doppelganger"),
    ("Doppelganger", "CharacterNameId", f"{PKG}.PlayerNameId_Doppelganger"),
    ("Profile_Doppelganger", "PlayerClassDefinition", f"{PKG}.Doppelganger"),
]


def main():
    backup = os.path.join(BACKUPS, f"GD_Doppelganger_UI.before_roster_{time.strftime('%Y%m%d_%H%M')}.upk")
    shutil.copyfile(LIVE, backup)
    b = Build(LIVE, verify=True)
    b.names(PKG, *[leaf for _, _, leaf in CLONES])
    b.step("upk_clone_exports.py", f"GD_TulipPackageDef|Package|-|{PKG}")
    b.step("upk_relayout.py")
    b.step("upk_clone_exports.py", *[f"{tpl}|{cls}|{PKG}|{leaf}" for tpl, cls, leaf in CLONES])
    b.step("upk_relayout.py")
    for leaf, tag, value in LINKS:
        b.tag(f"{PKG}.{leaf}", tag, value)
    b.finish(LIVE)
    import subprocess          # GUIDs, net indices and the cache: in place on the finished file
    for tool in ("upk_stamp_package_guids.py", "upk_fix_net_indices.py"):
        r = subprocess.run([sys.executable, os.path.join(HERE, tool), LIVE], capture_output=True, text=True)
        if r.returncode != 0:
            raise SystemExit(f"{tool} failed:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
        print("   " + r.stdout.strip().splitlines()[-1][:160])
    r = subprocess.run([sys.executable, os.path.join(HERE, "build_guidcache.py")], capture_output=True, text=True)
    print("   " + r.stdout.strip().splitlines()[-2][:160])
    print(f"wrote {LIVE} ({os.path.getsize(LIVE)} B); previous file: {backup}")
    for _, _, leaf in CLONES[:2] + CLONES[4:7]:
        print("   " + dump(LIVE, f"{PKG}.{leaf}").replace(chr(10), chr(10) + "   ").strip()[:700])


if __name__ == "__main__":
    main()
