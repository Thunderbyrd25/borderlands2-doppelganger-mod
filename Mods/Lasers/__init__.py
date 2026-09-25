"""Pre-Sequel lasers in Borderlands 2, first experiment.

The weapon data itself is not here: it is 4032 objects copied out of The Pre-Sequel's Startup.upk
into Borderlands 2's, which Mods/Lasers/FINDINGS.md describes. This module only does the things that
cannot be baked into the package, and gives us a way to get a laser in hand without waiting for one
to drop.

What has to happen at runtime, and why it is not in the package:

  InstantHitDamageType on every laser weapon type points at the native class OzWillowDmgSource_Laser,
  which Borderlands 2 does not have, so the import resolves to None on load. Repointing it here
  rather than rewriting the package means we can try other damage sources without a 70 MB repack.

Everything else the lasers need is already in the package: the ammo resource and its pool are copied
and the pool is on all four character classes, the item card and the pickup icon are copied, and the
gun materials parent to a master Borderlands 2 already has shaders for.

WeaponType is deliberately left alone. The Pre-Sequel's value WT_Laser sits exactly where Borderlands
2's enum ends, so it loads as WT_MAX, and finding out what that actually breaks is the point of the
experiment. Only three functions in the game read the enum at all.
"""
import traceback

import unrealsdk
from mods_base import build_mod, get_pc

TAG = "[Lasers]"

WEAPON_TYPES = ("GD_Cork_Weap_Lasers.A_Weapons.WT_Dahl_Laser",
                "GD_Cork_Weap_Lasers.A_Weapons.WT_Hyperion_Laser",
                "GD_Cork_Weap_Lasers.A_Weapons.WT_Maliwan_Laser",
                "GD_Cork_Weap_Lasers.A_Weapons.WT_Tediore_Laser")
DAMAGE_SOURCE = "WillowGame.WillowDmgSource_Bullet"

# the Dahl laser is the only one that fires bolts rather than a beam, so it is the one that asks the
# least of native code; the others are here so `laser <name>` can reach them once it works
BALANCES = {"dahl": "GD_Cork_Weap_Lasers.A_Weapons.Laser_Dahl",
            "hyperion": "GD_Cork_Weap_Lasers.A_Weapons.Laser_Hyperion",
            "maliwan": "GD_Cork_Weap_Lasers.A_Weapons.Laser_Maliwan",
            "tediore": "GD_Cork_Weap_Lasers.A_Weapons.Laser_Tediore"}


def _find(cls, path):
    try:
        return unrealsdk.find_object(cls, path)
    except Exception:  # noqa: BLE001  not loaded is a normal answer here
        return None


def fix_damage_sources() -> str:
    """Repoint InstantHitDamageType away from the Pre-Sequel's native class."""
    src = _find("Class", DAMAGE_SOURCE)
    if src is None:
        return f"{DAMAGE_SOURCE} is not loaded"
    done, absent = [], []
    for path in WEAPON_TYPES:
        wt = _find("WeaponTypeDefinition", path)
        if wt is None:
            absent.append(path.split(".")[-1])
            continue
        if wt.InstantHitDamageType is None:
            wt.InstantHitDamageType = src
            done.append(path.split(".")[-1])
    note = f"damage source set on {len(done)} weapon type(s)"
    return note + (f"; {len(absent)} not loaded: {absent}" if absent else "")


def report() -> None:
    """Say what of the laser data actually made it into the running game."""
    rows = [("weapon type", "WeaponTypeDefinition", WEAPON_TYPES[0]),
            ("balance", "WeaponBalanceDefinition", BALANCES["dahl"]),
            ("ammo resource", "ResourceDefinition", "D_Resources.AmmoResources.Ammo_Combat_Laser"),
            ("ammo pool", "ResourcePoolDefinition", "D_Resourcepools.AmmoPools.Ammo_Combat_Laser_Pool"),
            ("gestalt mesh", "GestaltSkeletalMeshDefinition", "Weap_Co_Lasers.GestaltDef_Laser"),
            ("item card", "InventoryCardPresentationDefinition", "GD_InventoryPresentations.Definitions.Laser")]
    for label, cls, path in rows:
        found = _find(cls, path)
        unrealsdk.logging.info(f"{TAG} {label:<14} {'found' if found is not None else 'MISSING'}  {path}")
    wt = _find("WeaponTypeDefinition", WEAPON_TYPES[0])
    if wt is not None:
        unrealsdk.logging.info(f"{TAG} WT_Dahl_Laser: WeaponType={wt.WeaponType} "
                               f"AmmoResource={wt.AmmoResource} DamageType={wt.InstantHitDamageType}")


def spawn(which: str = "dahl") -> None:
    """Drop one laser on the floor in front of the player.

    A dropped pickup rather than a straight-to-backpack grant on purpose: walking over it exercises
    the pickup icon and the item card, which are two of the things most likely to be wrong.
    """
    path = BALANCES.get(which)
    if path is None:
        unrealsdk.logging.warning(f"{TAG} no such laser {which!r}; try {sorted(BALANCES)}")
        return
    bal = _find("WeaponBalanceDefinition", path)
    if bal is None:
        unrealsdk.logging.warning(f"{TAG} {path} is not loaded; is the modified Startup.upk installed?")
        return
    pc = get_pc()
    pawn = pc.Pawn if pc is not None else None
    if pawn is None:
        unrealsdk.logging.warning(f"{TAG} no pawn to drop next to")
        return
    try:
        pool = unrealsdk.construct_object("ItemPoolDefinition", outer=None)
        pool.BalancedItems = [(None, bal, (0, None, None, 1.0), True)]
        beh = unrealsdk.construct_object("Behavior_SpawnLootAroundPoint", outer=None)
        beh.ItemPools = [pool]
        beh.SpawnVelocityRelativeTo = 1
        beh.CustomLocation = (pawn.Location, None, "")
        beh.ApplyBehaviorToContext(pawn, (), None, None, None, ())
        unrealsdk.logging.info(f"{TAG} dropped {which}")
    except Exception:  # noqa: BLE001  the struct shapes are the thing being tested
        unrealsdk.logging.error(f"{TAG} spawn failed:\n{traceback.format_exc()}")


def _command(line: str) -> None:
    parts = line.split()
    verb = parts[0].lower() if parts else "spawn"
    if verb == "report":
        report()
    elif verb == "fix":
        unrealsdk.logging.info(f"{TAG} " + fix_damage_sources())
    else:
        spawn(parts[-1].lower() if parts and parts[-1].lower() in BALANCES else "dahl")


from unrealsdk.commands import add_command  # noqa: E402

add_command("laser", lambda line, cmd_len: _command(line[cmd_len:].strip()))

unrealsdk.logging.info(f"{TAG} loaded; `laser report` to see what is present, `laser` to drop a Dahl")
unrealsdk.logging.info(f"{TAG} " + fix_damage_sources())

mod = build_mod()
