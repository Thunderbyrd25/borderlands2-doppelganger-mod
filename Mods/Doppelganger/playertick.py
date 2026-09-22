"""
playertick.py; the mod's one POST PlayerTick hook.

skills' tick, the body/head swap and the wrist-laser visibility each used to be a PlayerTick hook of
their own, each reading the pawn and the character identity again (~20 us per engine property read;
perf pass 2026-09-15/16). Now the pawn is read once, the identity once (memoised on addresses), and the
three ticks are called in their old order. digijack's tick is a PRE hook and stays in digijack.
"""
import time
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import characterslot
from . import skills
from . import diag

TAG = "[Doppelganger]"
_failures: dict = {}


def _guard(name: str, fn, *a) -> None:
    try:
        fn(*a)
    except Exception:
        n = _failures.get(name, 0) + 1
        _failures[name] = n
        if n <= 3:
            unrealsdk.logging.error(f"{TAG} {name} failed: " + traceback.format_exc())


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def _on_player_tick(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.frame()
    t = time.perf_counter()
    try:
        dt = float(args.DeltaTime)
    except Exception:
        dt = 0.0
    try:
        pawn = obj.Pawn
    except Exception:
        pawn = None
    # In a vehicle or turret the controller's Pawn IS the vehicle; the character is its Driver.
    # The body swap once ran on a runner's mesh (SetSkeletalMesh took Jack's body; the car
    # rendered as a black floating Jack, 2026-09-17), so only a WillowPlayerPawn goes further.
    if pawn is not None:
        try:
            if pawn.Class.Name != "WillowPlayerPawn":
                driver = getattr(pawn, "Driver", None)
                pawn = driver if driver is not None and driver.Class.Name == "WillowPlayerPawn" else None
        except Exception:
            pawn = None
    ours = characterslot.is_doppelganger_fast(obj, pawn)
    t = diag.section("playertick reads+identity", t)
    _guard("skills.player_tick", skills.player_tick, obj, dt, pawn, ours)
    t = diag.section("skills.tick", t)
    _guard("characterslot.mesh_tick", characterslot.mesh_tick, obj, pawn, ours)
    t = diag.section("characterslot.mesh_tick", t)
    _guard("characterslot.wrist_tick", characterslot.wrist_tick, obj, pawn, ours)
    diag.section("characterslot.wrist_tick", t)


ALL_HOOKS = (_on_player_tick,)
