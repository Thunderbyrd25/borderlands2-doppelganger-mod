"""
skilltrace.py -- breadcrumbs for a native hang at cast.

A hang between two frames leaves nothing in the log, so this hooks the script
side of the skill system (Skill.Activate/Deactivate/Pause/Resume, the
Behavior_* nodes that skill graphs run, the HUD's tracked-skill events) and
prints every call for TRACE_SECONDS after the action skill starts. The last
line before the log stops names what the engine was doing.

Armed by digijack._on_started (arm()); `doppeltrace on|off|calls|N` from the console
(`calls` = the next cast also writes the SDK's all-calls log, unrealsdk.calls.tsv).
"""
import time

import unrealsdk
from mods_base import hook
from unrealsdk.commands import add_command
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

TAG = "[DoppelgangerImport] trace:"
TRACE_SECONDS = 4.0
MAX_LINES = 600
# Performance pass 2026-09-15: the breadcrumb hooks sit on the busiest nodes of every AI graph in
# the world (Behavior_Conditional, CompareFloat, ...) and on TakeDamage, so none of them is
# registered at start-up any more. `doppeltrace on|<seconds>|calls` enables them (and the
# weapon-path call hooks) on demand; a cast only opens a window once that has happened.
ENABLED = False
_hooks_live = False

_until = 0.0
_lines = 0
_always = False


_call_hooks_enabled = False
_all_calls = False
_all_calls_next = False      # `doppeltrace calls`: the next cast also runs the SDK's all-calls log
_next_seconds = TRACE_SECONDS   # `doppeltrace <N>`: window length for the next cast (and right now)


def _close_window_if_due() -> None:
    global _all_calls
    if _all_calls and not window_open():
        _all_calls = False
        try:
            unrealsdk.hooks.log_all_calls(False)
        except Exception:
            pass
        unrealsdk.logging.info(f"{TAG} window closed; all-calls log stopped")


def _ensure_hooks() -> None:
    """Enable the breadcrumb hooks and the weapon-path call hooks (once, on demand: a launch with
    the call hooks registered from the start died at the splash screen)."""
    global _hooks_live, _call_hooks_enabled
    if _hooks_live:
        return
    _hooks_live = True
    _call_hooks_enabled = True
    n = 0
    for h in _TRACE_HOOKS + _call_hooks:
        try:
            h.enable()
            n += 1
        except Exception as e:
            unrealsdk.logging.info(f"{TAG} could not enable {h.hook_funcs}: {e}")
    unrealsdk.logging.info(f"{TAG} {n} trace hooks enabled")


def arm(seconds: float | None = None, on_cast: bool = False) -> None:
    """Open the window. From a cast (on_cast) only once tracing was asked for with `doppeltrace`."""
    global _until, _lines
    if on_cast and not (_hooks_live or ENABLED):
        return
    _ensure_hooks()
    if seconds is None:
        seconds = _next_seconds
    _until = time.monotonic() + seconds
    _lines = 0
    # Every unreal function call (ProcessEvent + CallFunction) for the window, to
    # Binaries/Win32/Plugins/unrealsdk.calls.tsv -- the wildcard the named hooks are not
    # (~1 MB per second, so only when asked for with `doppeltrace calls`). This is what
    # found the Collaborate hang: unrealsdk.log is buffered and loses its last lines
    # when the process is killed, the tsv still showed the spawn's skill activation.
    global _all_calls, _all_calls_next
    if _all_calls_next:
        _all_calls_next = False
        try:
            unrealsdk.hooks.log_all_calls(True)
            _all_calls = True
        except Exception as e:
            unrealsdk.logging.info(f"{TAG} log_all_calls unavailable: {e}")
    unrealsdk.logging.info(f"{TAG} armed for {seconds:.0f}s" + (" (all calls -> unrealsdk.calls.tsv)" if _all_calls else ""))


def _on(count: bool = True) -> bool:
    global _lines
    if not (_always or time.monotonic() < _until):
        return False
    if count:
        if _lines >= MAX_LINES:
            return False
        _lines += 1
    return True


def window_open() -> bool:
    return _always or time.monotonic() < _until


def _name(o) -> str:
    try:
        return o._path_name() if o is not None else "None"
    except Exception:
        return str(o)


def _skill_line(obj: UObject, what: str) -> None:
    if not _on():
        return
    try:
        d = obj.Definition
        st = obj.SkillState
        unrealsdk.logging.info(f"{TAG} Skill.{what} {d.Name if d is not None else None} state={st} grade={obj.Grade} "
                               f"instigator={_name(obj.SkillInstigator).split('.')[-1]}")
    except Exception as e:
        unrealsdk.logging.info(f"{TAG} Skill.{what} ({e})")


@hook("WillowGame.Skill:Activate", Type.PRE)
def _skill_activate(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _skill_line(obj, "Activate")


@hook("WillowGame.Skill:Deactivate", Type.PRE)
def _skill_deactivate(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _skill_line(obj, "Deactivate")


@hook("WillowGame.Skill:Pause", Type.PRE)
def _skill_pause(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _skill_line(obj, "Pause")


@hook("WillowGame.Skill:Resume", Type.PRE)
def _skill_resume(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _skill_line(obj, "Resume")


@hook("WillowGame.Skill:RunSkillEventResponses", Type.PRE)
def _skill_responses(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if not _on():
        return
    try:
        d = obj.Definition
        unrealsdk.logging.info(f"{TAG} Skill.RunSkillEventResponses {d.Name if d is not None else None} event={args.EventType}")
    except Exception as e:
        unrealsdk.logging.info(f"{TAG} Skill.RunSkillEventResponses ({e})")


def _node_line(obj: UObject, args: WrappedStruct) -> None:
    if not _on():
        return
    try:
        ctx = args.ContextObject
        unrealsdk.logging.info(f"{TAG} node {_name(obj).split('.', 1)[-1]} on {_name(ctx).split('.')[-1]}")
    except Exception as e:
        unrealsdk.logging.info(f"{TAG} node {_name(obj)} ({e})")


@hook("WillowGame.Behavior_ActivateSkill:ApplyBehaviorToContext", Type.PRE)
def _b_activate(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _node_line(obj, args)


@hook("WillowGame.Behavior_DeactivateSkill:ApplyBehaviorToContext", Type.PRE)
def _b_deactivate(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _node_line(obj, args)


@hook("WillowGame.Behavior_CompareFloat:ApplyBehaviorToContext", Type.PRE)
def _b_compare(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        extra = f"A={obj.ValueA:g} B={obj.ValueB:g}"
    except Exception as e:
        extra = f"({e})"
    _node_line_extra(obj, args, extra)


@hook("WillowGame.Behavior_CompareInt:ApplyBehaviorToContext", Type.PRE)
def _b_compare_int(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        extra = f"A={obj.ValueA} B={obj.ValueB}"
    except Exception as e:
        extra = f"({e})"
    _node_line_extra(obj, args, extra)


@hook("WillowGame.Behavior_SimpleMath:ApplyBehaviorToContext", Type.PRE)
def _b_simple_math(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        extra = f"A={obj.A:g} B={obj.B:g} op={obj.Operation}"
    except Exception as e:
        extra = f"({e})"
    _node_line_extra(obj, args, extra)


@hook("WillowGame.Behavior_IntMath:ApplyBehaviorToContext", Type.PRE)
def _b_int_math(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        extra = f"A={obj.A} B={obj.B} op={obj.Operation}"
    except Exception as e:
        extra = f"({e})"
    _node_line_extra(obj, args, extra)


@hook("WillowGame.Behavior_Conditional:ApplyBehaviorToContext", Type.PRE)
def _b_conditional(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    extra = ""
    try:
        ctx = args.ContextObject
        if ctx is not None and hasattr(ctx, "GetHealth"):
            extra = f"ctx health {ctx.GetHealth():.0f}/{ctx.GetMaxHealth():.0f}"
    except Exception as e:
        extra = f"({e})"
    _node_line_extra(obj, args, extra)


@hook("WillowGame.Behavior_SkillCustomEvent:ApplyBehaviorToContext", Type.PRE)
def _b_custom(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _node_line(obj, args)


@hook("WillowGame.Behavior_RemoteCustomEvent:ApplyBehaviorToContext", Type.PRE)
def _b_remote(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _node_line(obj, args)


@hook("WillowGame.Behavior_CauseDamage:ApplyBehaviorToContext", Type.PRE)
def _b_damage(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _node_line(obj, args)


@hook("WillowGame.Behavior_IntSwitchRange:ApplyBehaviorToContext", Type.PRE)
def _b_switch(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _node_line(obj, args)


def _node_line_extra(obj: UObject, args: WrappedStruct, extra: str) -> None:
    """Like _node_line, with the node's linked inputs (the kernel copies them into the node's
    properties before ApplyBehaviorToContext, so they are the live values)."""
    if not _on():
        return
    try:
        ctx = args.ContextObject
        unrealsdk.logging.info(f"{TAG} node {_name(obj).split('.', 1)[-1]} on {_name(ctx).split('.')[-1]} {extra}")
    except Exception as e:
        unrealsdk.logging.info(f"{TAG} node {_name(obj)} ({e})")


@hook("WillowGame.Behavior_CompareObject:ApplyBehaviorToContext", Type.PRE)
def _b_compare_obj(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        extra = f"A={_name(obj.ObjectA).split('.')[-1]} B={_name(obj.ObjectB).split('.')[-1]}"
    except Exception as e:
        extra = f"({e})"
    _node_line_extra(obj, args, extra)


@hook("WillowGame.Behavior_AssignObjectVariable:ApplyBehaviorToContext", Type.PRE)
def _b_assign_obj(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        extra = f"Value={_name(obj.Value).split('.')[-1]}"
    except Exception as e:
        extra = f"({e})"
    _node_line_extra(obj, args, extra)


@hook("WillowGame.Behavior_AddObjectInstanceData:ApplyBehaviorToContext", Type.PRE)
def _b_add_inst(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        extra = f"{obj.InstanceDataName}={_name(obj.InstanceDataObject).split('.')[-1]}"
    except Exception as e:
        extra = f"({e})"
    _node_line_extra(obj, args, extra)


@hook("WillowGame.Behavior_SpawnProjectile:ApplyBehaviorToContext", Type.PRE)
def _b_spawn_proj(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _node_line(obj, args)


@hook("GearboxFramework.Behavior_IsSequenceEnabled:ApplyBehaviorToContext", Type.PRE)
def _b_is_seq(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _node_line_extra(obj, args, f"seq={obj.SequenceName}")


@hook("GearboxFramework.Behavior_ChangeRemoteBehaviorSequenceState:ApplyBehaviorToContext", Type.PRE)
def _b_seq_state(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _node_line_extra(obj, args, f"seq={obj.SequenceName} action={obj.Action}")


@hook("WillowGame.WillowHUDGFxMovie:ToggleKillSkills", Type.PRE)
def _hud_toggle(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if _on():
        unrealsdk.logging.info(f"{TAG} HUD.ToggleKillSkills bEnable={args.bEnable}")


@hook("WillowGame.WillowHUDGFxMovie:AddTrackedSkill", Type.PRE)
def _hud_add(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if _on():
        unrealsdk.logging.info(f"{TAG} HUD.AddTrackedSkill {_name(args.SkillDef).split('.')[-1]}")


@hook("WillowGame.WillowHUDGFxMovie:InitSkillIconsAvailability", Type.PRE)
def _hud_init(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if _on():
        unrealsdk.logging.info(f"{TAG} HUD.InitSkillIconsAvailability")


@hook("WillowGame.WillowHUDGFxMovie:TEMPClearOtherSkillIcons", Type.PRE)
def _hud_clear(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if _on():
        unrealsdk.logging.info(f"{TAG} HUD.TEMPClearOtherSkillIcons")


@hook("WillowGame.WillowAIPawn:TakeDamage", Type.PRE)
def _enemy_damage(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """Every damage event an AI pawn takes from the player during the window: type, source, amount
    (is the skill's bonus damage actually landing?)."""
    if not _on():
        return
    try:
        inst = args.InstigatedBy
        if inst is None or inst.Class.Name != "WillowPlayerController":
            return
        dt = args.DamageType
        causer = args.DamageCauser
        unrealsdk.logging.info(f"{TAG} {obj.Name} takes {args.Damage:.1f} type={dt.Name if dt is not None else None} "
                               f"causer={causer.Class.Name if causer is not None else None} pipeline={getattr(args, 'Pipeline', None)}")
    except Exception as e:
        unrealsdk.logging.info(f"{TAG} enemy TakeDamage ({e})")


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.PRE)
def _frame_in(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if _on(count=False):        # one line per frame; does not eat the event budget
        try:
            unrealsdk.logging.info(f"{TAG} frame t={obj.WorldInfo.TimeSeconds:.3f} dt={args.DeltaTime * 1000:.0f}ms")
        except Exception:
            unrealsdk.logging.info(f"{TAG} frame")


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def _frame_out(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """Registered after digijack's POST hook: the last line of the mod's work in a frame."""
    if _on(count=False):
        unrealsdk.logging.info(f"{TAG} frame end (mod work done)")
    else:
        _close_window_if_due()


def active_skills_report(pc: UObject) -> str:
    """Every skill active on the player: definition, state, grade -- the build, in the log."""
    out = []
    try:
        for sk in pc.GetSkillManager().ActiveSkills:
            try:
                d = sk.Definition
                if sk.SkillInstigator != pc and sk.SkillInstigator != pc.Pawn:
                    continue
                out.append(f"{d.Name if d is not None else None}:{sk.SkillState}:g{sk.Grade}")
            except Exception:
                pass
    except Exception as e:
        return f"(unreadable: {e})"
    return ", ".join(out)


# Script functions on the path from "summon special move ends" to "weapon back in hand"
# (the hang lands 1.0 s after the cast, the summon animation's length): entry and return
# of each, so the last line names the native call that never came back.
TRACED_CALLS = (
    "WillowGame.WillowWeapon:GetEquipTime",
    "WillowGame.WillowWeapon:PlayWeaponEquip",
    "WillowGame.WillowWeapon:TimeWeaponEquipping",
    "WillowGame.WillowWeapon:PlayWeaponPutDown",
    "WillowGame.WillowWeapon:TimeWeaponPutDown",
    "WillowGame.WillowWeapon:InitializeWeaponAfterBringUp",
    "WillowGame.WillowWeapon:InitializeAmmoAfterBringUp",
    "WillowGame.WillowPawn:SetWeaponVisibility",
    "WillowGame.WillowPawn:RequestChangeWeaponVisibility",
    "WillowGame.WillowPawn:NotifyActionSkillWeaponsRestricted",
    "WillowGame.WillowPawn:NotifyActionSkillWeaponSwitched",
    "WillowGame.WillowPawn:PlaySpecialMoveOverride",
    "WillowGame.WillowPlayerPawn:SetWeaponVisibility",
    "WillowGame.WillowPlayerController:ActionSkillCallback",
    "WillowGame.WillowPlayerController:SetWeaponsRestricted",
    "WillowGame.WillowPlayerController:OnWeaponsRestrictedChange",
    "WillowGame.WillowPlayerController:NotifyActionSkillRunTime",
    "WillowGame.ActionSkill:OnActionSkillWeaponsRestricted",
    "WillowGame.WillowPlayerController:ServerStartActionSkill",
    "WillowGame.WillowPlayerController:StartActionSkill",
    "WillowGame.WillowPlayerController:StartActionSkillActiveAbility",
    "WillowGame.WillowPlayerController:ActionSkillCooldownComplete",
    "WillowGame.Skill:OnSkillStateChanged",
    "GearboxFramework.GearboxPawn:ServerSpecialMove_Stop",
)


def _make_call_hooks(fn_path: str):
    label = fn_path.split(":")[-1]

    @hook(fn_path, Type.PRE, hook_identifier=f"DoppelgangerImport:skilltrace:{fn_path}:pre")
    def _pre(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
        if _on():
            unrealsdk.logging.info(f"{TAG} call {label} on {_name(obj).split('.')[-1]}")

    @hook(fn_path, Type.POST, hook_identifier=f"DoppelgangerImport:skilltrace:{fn_path}:post")
    def _post(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
        if _on():
            unrealsdk.logging.info(f"{TAG} ret  {label}" + (f" = {ret}" if ret is not None else ""))

    return _pre, _post


_call_hooks = tuple(h for fn in TRACED_CALLS for h in _make_call_hooks(fn))

_TRACE_HOOKS = (_skill_activate, _skill_deactivate, _skill_pause, _skill_resume, _skill_responses,
                _b_activate, _b_deactivate, _b_compare, _b_compare_int, _b_simple_math, _b_int_math, _b_conditional, _b_custom, _b_remote, _b_damage, _b_switch,
                _b_compare_obj, _b_assign_obj, _b_add_inst, _b_spawn_proj, _b_is_seq, _b_seq_state,
                _hud_toggle, _hud_add, _hud_init, _hud_clear, _enemy_damage, _frame_in, _frame_out)
# Nothing is registered with the mod unless ENABLED: the trace hooks (and _call_hooks) go live
# through _ensure_hooks() when `doppeltrace` is used.
ALL_HOOKS = _TRACE_HOOKS if ENABLED else ()


def _command(line: str, cmd_len: int) -> None:
    global _always, _until, _all_calls_next, _next_seconds, _lines
    arg = line[cmd_len:].strip().lower()
    if arg == "calls":
        _ensure_hooks()
        _all_calls_next = True
        unrealsdk.logging.info(f"{TAG} the next cast also logs every unreal call to unrealsdk.calls.tsv")
    elif arg.startswith("calls "):
        # right now, for N seconds: `doppeltrace calls 30`
        global _all_calls
        try:
            secs = float(arg.split()[1])
        except (IndexError, ValueError):
            secs = TRACE_SECONDS
        _ensure_hooks()
        _until = time.monotonic() + secs
        _lines = 0
        try:
            unrealsdk.hooks.log_all_calls(True)
            _all_calls = True
        except Exception as e:
            unrealsdk.logging.info(f"{TAG} log_all_calls unavailable: {e}")
        unrealsdk.logging.info(f"{TAG} all calls -> unrealsdk.calls.tsv for {secs:.0f}s (breadcrumb hooks too)")
    elif arg == "on":
        _ensure_hooks()
        _always = True
        unrealsdk.logging.info(f"{TAG} always on")
    elif arg == "off":
        _always = False
        _until = 0.0
        _close_window_if_due()
        unrealsdk.logging.info(f"{TAG} off")
    else:
        try:
            _next_seconds = float(arg) if arg else TRACE_SECONDS
            arm(_next_seconds)
        except ValueError:
            unrealsdk.logging.info(f"{TAG} usage: doppeltrace on|off|calls|<seconds>")


add_command("doppeltrace", _command)
