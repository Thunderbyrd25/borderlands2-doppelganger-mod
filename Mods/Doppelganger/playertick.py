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
from . import hudslot
try:
    from . import storylines      # dev-only (build_release.DEV_ONLY)
except ImportError:
    storylines = None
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
    if not characterslot.is_local_controller(obj):
        return                         # this machine's player only (co-op: a joined player's controller on the host)
    from . import digijack
    digijack.pawn_cache_begin()        # clone lookups remembered for this call only (digijack._resolve_pawn)
    try:
        _player_tick_body(obj, args)
    finally:
        digijack.pawn_cache_end()


def _player_tick_body(obj: UObject, args: WrappedStruct) -> None:
    diag.hcrumb("playertick._on_player_tick")
    diag.crumb("post tick: in")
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
    diag.crumb("post tick: skills done")
    t = diag.section("skills.tick", t)
    _guard("hudslot.tick", hudslot.tick, obj, pawn, ours)       # Sponsored By's large HUD slot
    t = diag.section("hudslot.tick", t)
    _guard("characterslot.mesh_tick", characterslot.mesh_tick, obj, pawn, ours)
    diag.crumb("post tick: mesh done")
    t = diag.section("characterslot.mesh_tick", t)
    _guard("characterslot.wrist_tick", characterslot.wrist_tick, obj, pawn, ours)
    if storylines is not None:
        _guard("storylines.tick", storylines.tick, obj, pawn, ours)     # a story reply, once its cue line has ended
    # Runs for every character, not just Jack: the customization manager is shared, so his entries
    # have to be taken back out of it when someone else is playing (see customs.prune_if_not_ours).
    from . import customs, dlcbundle
    # NOTE 2026-09-24: gating this on `pawn is not None` - so we only prune while someone else is
    # actually playing - stopped the cliff stand-in appearing, including for a brand new save that
    # had just been verified working. Reverted pending an explanation; the class-select screen not
    # letting Jack's head and skin be edited is the symptom that gating was meant to fix, and the
    # two are evidently the same mechanism pulling in opposite directions.
    _guard("customs.pin_tick", customs.pin_tick)              # Gaige's own body art resident before any of Jack's
    _guard("dlcbundle.gaige_bank_tick", dlcbundle.gaige_bank_tick, obj)   # and her own events bound to her own banks
    _guard("customs.prune_if_not_ours", customs.prune_if_not_ours, ours)
    if pawn is not None:                     # a character in play (not a menu or a load): who it is is settled
        from . import classmods
        _guard("classmods.reward_sync_tick", classmods.reward_sync_tick, ours)
    diag.section("characterslot.wrist_tick", t)
    diag.crumb("post tick: out")


ALL_HOOKS = (_on_player_tick,)
