"""
TEMPORARY diagnostic: figure out what actually determines where the native
DeathTrap pawn spawns.

Context: Behavior_SpawnFromPopulationSystem_8 has a literal, editable
SpawnLocOffset field (originally X=279.7141, Y=15.359049, Z=0.9996163), but
editing it (tried Y=200, then Z=200) produced no visible change in-game --
while a DisplayName edit in the same chain (Pawn_Balance_DeathTrap) DID take
effect, proving the file-edit pipeline works. So either the field isn't read,
or it's overridden at runtime, or placement comes from somewhere else
entirely (a strong candidate: SpecialMove_SummonDeathtrap_* -- Deathtrap is
thrown, and this project already established Scorpio's turret spawn is gated
behind its throw special move, so the landing spot may decide position).

This answers three questions per activation:
  1. Does our edited SpawnLocOffset read back live in memory?
  2. What offset does the spawn ACTUALLY produce (forward/right/up relative
     to where the player was standing/facing at cast time)?
  3. Is a throw/projectile involved?
"""

import math

import unrealsdk
from mods_base import hook
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from .characterslot import is_doppelganger

# Jack's own copy after the package renames; the GD_Tulip_* path now belongs to
# Gaige alone and raised "Couldn't find object" here every activation.
SPAWN_BEHAVIOR = "GD_Doppelganger_Skills.Action.ActionSkill_DeathTrap:BehaviorProviderDefinition_15.Behavior_SpawnFromPopulationSystem_8"
POP_FACTORY = SPAWN_BEHAVIOR + ".PopulationFactoryBalancedAIPawn_0"
PAWN_BALANCE = "GD_Tulip_Balance_SkillActors.DeathTrap.Pawn_Balance_DeathTrap"

_cast_loc = None
_cast_rot = None
_reported = False


def _safe(fn):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 -- diagnostic only
        return f"<failed: {e!r}>"


def _offset_components(origin_loc, origin_rot, target_loc):
    # True UE3 right vector is (-sin, cos). This used to be (sin, -cos) --
    # the LEFT vector -- so every "right=" number logged before this change
    # (the TPS reference dump included) was really a leftward offset.
    yaw_rad = origin_rot.Yaw / 65535.0 * math.tau
    fwd_x, fwd_y = math.cos(yaw_rad), math.sin(yaw_rad)
    right_x, right_y = -math.sin(yaw_rad), math.cos(yaw_rad)
    dx = target_loc.X - origin_loc.X
    dy = target_loc.Y - origin_loc.Y
    dz = target_loc.Z - origin_loc.Z
    return dx * fwd_x + dy * fwd_y, dx * right_x + dy * right_y, dz


@hook("WillowGame.ActionSkill:OnActionSkillStarted")
def _diag_on_started(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    global _cast_loc, _cast_rot, _reported

    # Diagnostics are scoped to our character too -- otherwise every Gaige
    # save's Deathtrap fills the log with irrelevant dumps.
    if not is_doppelganger(args.TheController):
        _cast_loc = None
        return
    _reported = False

    pc = args.TheController
    if pc is not None and pc.Pawn is not None:
        _cast_loc = pc.Pawn.Location
        _cast_rot = pc.Pawn.Rotation
        unrealsdk.logging.info(f"[SpawnDiag] cast at loc={_cast_loc} rot={_cast_rot}")

    # 1. Is our edited SpawnLocOffset actually live in memory?
    # Duration-bar investigation. The HUD only draws the action-skill bar if
    # the skill reports a real duration, so dump every duration-ish value the
    # skill and controller expose. A zero/absent duration here would explain
    # both the missing bar AND the "skill runs forever" behavior.
    # Previous guesses (ActionSkillDuration/Duration/GetActionSkillDuration)
    # were all AttributeError -- those names exist in WillowGame.upk only as
    # FUNCTION PARAMETERS, not properties. So discover the real names instead
    # of guessing: list every duration/time/bar-ish member actually present
    # on the skill, the controller, and the HUD, then read the ones found.
    def _probe(label, o):
        if o is None:
            unrealsdk.logging.info(f"[SpawnDiag] {label}: <None>")
            return
        try:
            hits = sorted(
                n for n in dir(o)
                if any(k in n.lower() for k in ("duration", "actionskilltime", "skillbar", "hasbar", "cooldown"))
            )
        except Exception as e:  # noqa: BLE001
            unrealsdk.logging.info(f"[SpawnDiag] {label}: dir() failed {e!r}")
            return
        vals = {n: _safe(lambda n=n: getattr(o, n)) for n in hits if not n.startswith("__")}
        unrealsdk.logging.info(f"[SpawnDiag] {label} duration-ish members: {vals}")

    _probe("skill", obj)
    _probe("controller", pc)
    _probe("HUD", _safe(lambda: pc.myHUD) if pc is not None else None)

    # ActionSkillTime came back as -1.0 with all three ActionSkillTimers
    # stopped -- that's the HUD's own duration value, and -1 reads as "no
    # duration", which would explain both the missing bar and the skill
    # running forever as a single root cause. GetActionSkillDuration lives on
    # the CONTROLLER (not the skill, which is why earlier probes errored), so
    # ask it directly what duration it thinks this skill has.
    if pc is not None:
        unrealsdk.logging.info(
            "[SpawnDiag] duration probe: "
            f"GetActionSkillDuration()={_safe(lambda: pc.GetActionSkillDuration())}, "
            f"ActionSkillTime={_safe(lambda: pc.ActionSkillTime)}, "
            f"GetActionSkillDurationRemaining={_safe(lambda: pc.GetActionSkillDurationRemaining())}, "
            f"IsActionSkillOnCooldown()={_safe(lambda: pc.IsActionSkillOnCooldown())}"
        )
    if pc is not None:
        unrealsdk.logging.info(
            f"[SpawnDiag] skill tree action skill = {_safe(lambda: pc.PlayerSkillTree.GetActionSkill())}"
        )

    # digijack._end_action_skill() has to guess at how to stop a running
    # action skill (the decompiled tick body elides ServerDeactivateSkill's
    # arguments). List what actually exists so the guessing can stop.
    def _names(label, o, keys):
        if o is None:
            return
        try:
            hits = sorted(n for n in dir(o) if any(k in n.lower() for k in keys))
        except Exception as e:  # noqa: BLE001
            unrealsdk.logging.info(f"[SpawnDiag] {label}: dir() failed {e!r}")
            return
        unrealsdk.logging.info(f"[SpawnDiag] {label} deactivate-ish members: {hits}")

    _names("skill", obj, ("deactivate", "stopskill", "endskill", "finish", "setactionskilltime"))
    _names("controller", pc, ("deactivate", "stopskill", "endskill", "setactionskilltime"))

    # --- where the duration bar actually lives --------------------------------
    # A string scan of BL2's own decompressed WillowGame.upk turned up the real
    # machinery, and none of it is on the objects probed above: GFxActionSkillHasBar,
    # GFxActionSkillBarPath, GFxActionSkillDeferTimeToSkill, CachedActionSkillTime,
    # TickActionSkillHUD, EnableActionSkillHUD / DisableActionSkillHUD. Those are
    # WillowHUDGFxMovie members -- the Scaleform HUD movie, which is a DIFFERENT
    # object from pc.myHUD (a WillowHUD). That is why every earlier probe of the
    # skill/controller/HUD came up empty. Find the movie and read them.
    hud = _safe(lambda: pc.myHUD) if pc is not None else None
    movie = None
    if hud is not None and not isinstance(hud, str):
        # Take the HUDMovie PROPERTY, not whatever member happens to sort first
        # -- the previous pass grabbed the bound function CloseHUDMovie and then
        # reported every GFxActionSkill* read as an AttributeError on it.
        for attr in ("HUDMovie",):
            candidate = _safe(lambda a=attr: getattr(hud, a))
            if candidate is not None and not isinstance(candidate, str) and not callable(candidate):
                movie = candidate
                unrealsdk.logging.info(f"[SpawnDiag] HUD movie from property '{attr}': {movie}")
                break
        if movie is None:
            candidate = _safe(lambda: hud.GetHUDMovie())
            if candidate is not None and not isinstance(candidate, str):
                movie = candidate
                unrealsdk.logging.info(f"[SpawnDiag] HUD movie from GetHUDMovie(): {movie}")
    if movie is not None:
        _names("HUD movie", movie, ("actionskill",))
        for name in (
            "GFxActionSkillHasBar",
            "GFxActionSkillDeferTimeToSkill",
            "GFxActionSkillBarPath",
            "CachedActionSkillTime",
            "GFxActionSkillHasFade",
        ):
            unrealsdk.logging.info(f"[SpawnDiag]   movie.{name} = {_safe(lambda n=name: getattr(movie, n))}")
    else:
        unrealsdk.logging.info("[SpawnDiag] could not reach the HUD GFx movie")

    # DeathtrapActionSkill carries GetDeferredActionSkillTime, and the HUD has a
    # GFxActionSkillDeferTimeToSkill switch -- so Deathtrap's bar is very likely
    # driven by the SKILL reporting its own remaining time, not by the
    # controller's ActionSkillTime at all. That would explain ActionSkillTime
    # sitting at -1.0 while the bar still works in vanilla.
    unrealsdk.logging.info(
        f"[SpawnDiag] GetDeferredActionSkillTime() = {_safe(lambda: obj.GetDeferredActionSkillTime())}"
    )

    behavior = unrealsdk.find_object("Behavior_SpawnFromPopulationSystem", SPAWN_BEHAVIOR)
    if behavior is not None:
        vals = {
            p: _safe(lambda p=p: getattr(behavior, p))
            for p in ("SpawnLocOffset", "bRelativeSpawnOffset", "bSpawnOnGround", "SpawnRotationOffset")
        }
        unrealsdk.logging.info(f"[SpawnDiag] behavior settings: {vals}")


@hook("WillowGame.ActionSkill:OnActionSkillTick")
def _diag_on_tick(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    # 2. What offset did the spawn ACTUALLY produce?
    global _reported
    if _reported or _cast_loc is None:
        return
    if not is_doppelganger(getattr(obj, "MyWillowPC", None)):
        return
    dt = getattr(obj, "DeathTrap", None)
    if dt is None:
        return
    _reported = True
    loc = dt.Location

    # Report in two reference frames: relative to where/how the player was
    # facing at cast time, and relative to where/how they are right now. If
    # the player turned in between, these differ -- and the one that matches
    # the configured SpawnLocOffset tells us which rotation the engine used.
    fwd_c, right_c, up_c = _offset_components(_cast_loc, _cast_rot, loc)
    unrealsdk.logging.info(
        f"[SpawnDiag] DeathTrap appeared at {loc}\n"
        f"[SpawnDiag]   vs CAST frame:    forward={fwd_c:.1f}, right={right_c:.1f}, up={up_c:.1f}"
    )
    from mods_base import get_pc
    pc = get_pc()
    if pc is not None and pc.Pawn is not None:
        fwd_n, right_n, up_n = _offset_components(pc.Pawn.Location, pc.Pawn.Rotation, loc)
        unrealsdk.logging.info(
            f"[SpawnDiag]   vs CURRENT frame: forward={fwd_n:.1f}, right={right_n:.1f}, up={up_n:.1f} "
            f"(cast_yaw={_cast_rot.Yaw}, now_yaw={pc.Pawn.Rotation.Yaw})"
        )
    unrealsdk.logging.info(f"[SpawnDiag]   DeathTrap.Physics = {_safe(lambda: dt.Physics)}, Base = {_safe(lambda: dt.Base)}")
