"""
AITrace -- TEMPORARY diagnostic, identical for BL2 and TPS.

Samples every Digi-Jack clone at 10 Hz so a TPS fight and a BL2 fight can be
compared as numbers (time share per animation state, attacks per minute by
type, engagement distances, target switching, time to first attack):

  [AITrace] clone  t=<world s> <pawn> sm=<special move / animation> dp=<dist to player>
                   tgt=<AI target> dt=<dist to target> hp=<health>/<max>
  [AITrace] attack t=<world s> <pawn> anim=<attack animation>     -- Action_AnimAttack.Start
  [AITrace] gone   t=<world s> <pawn> reason=<dead|deleted|lost>

Clones register themselves at PostBeginPlay (AIClass is a Digi-Jack class) and
are then tracked by path; nothing is held across frames. Summarise a
log with aitrace_summary.py.
"""
import math

import unrealsdk
from mods_base import build_mod, get_pc, hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

LOG = "[AITrace]"
CLONE_CLASSES = ("CharClass_DigiJack", "CharClass_DigiJack_Badass")
SAMPLE_INTERVAL = 0.1

_tracked: dict[str, dict] = {}
_last_sample = -1.0


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:  # noqa: BLE001 -- diagnostic only
        return default


def _now() -> float:
    try:
        return float(get_pc().WorldInfo.TimeSeconds)
    except Exception:  # noqa: BLE001
        return 0.0


def _name(obj) -> str:
    if obj is None:
        return "None"
    return str(_safe(lambda: obj.Name, "?"))


def _dist(a, b) -> float:
    try:
        return math.sqrt((a.X - b.X) ** 2 + (a.Y - b.Y) ** 2 + (a.Z - b.Z) ** 2)
    except Exception:  # noqa: BLE001
        return -1.0


def _is_clone(pawn) -> bool:
    ai = _safe(lambda: pawn.AIClass)
    return ai is not None and str(_safe(lambda: ai.Name, "")) in CLONE_CLASSES


def _ai_target(pawn):
    mind = _safe(lambda: pawn.Controller)
    if mind is None:
        return None
    for field in ("Enemy", "Target", "Focus"):
        t = _safe(lambda f=field: getattr(mind, f))
        if t is not None:
            return t
    return None


def _register(pawn, now: float) -> None:
    path = pawn._path_name()
    if path not in _tracked:
        _tracked[path] = {"name": _name(pawn), "t0": now, "last_sm": None, "last_tgt": None, "switches": 0}
        unrealsdk.logging.info(f"{LOG} found  t={now:.2f} {_name(pawn)}")


@hook("WillowGame.WillowAIPawn:PostBeginPlay", Type.POST)
def _on_ai_pawn_spawned(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    """Clones register themselves as they spawn. (A find_all scan every second crashed TPS during a
    loading screen: it touched pawns mid-destruction.)"""
    try:
        if _is_clone(obj):
            _register(obj, _now())
    except Exception:  # noqa: BLE001
        pass


def _sample(now: float) -> None:
    player = _safe(lambda: get_pc().Pawn)
    ploc = _safe(lambda: player.Location) if player is not None else None
    for path, entry in list(_tracked.items()):
        pawn = _safe(lambda: unrealsdk.find_object("WillowAIPawn", path))
        if pawn is None or _safe(lambda: bool(pawn.bDeleteMe), True):
            unrealsdk.logging.info(f"{LOG} gone   t={now:.2f} {entry['name']} reason=deleted")
            _tracked.pop(path, None)
            continue
        hp = _safe(lambda: float(pawn.GetHealth()), -1.0)
        if hp is not None and hp <= 0:
            unrealsdk.logging.info(f"{LOG} gone   t={now:.2f} {entry['name']} reason=dead")
            _tracked.pop(path, None)
            continue
        sm = _safe(lambda: pawn.SMComponent.GetCurrent())
        sm_name = _name(sm)
        target = _ai_target(pawn)
        tgt_name = _name(target)
        if entry["last_tgt"] is not None and tgt_name != entry["last_tgt"] and target is not None:
            entry["switches"] += 1
        entry["last_tgt"] = tgt_name
        entry["last_sm"] = sm_name
        loc = _safe(lambda: pawn.Location)
        dp = _dist(loc, ploc) if loc is not None and ploc is not None else -1.0
        dt = _dist(loc, _safe(lambda: target.Location)) if loc is not None and target is not None else -1.0
        unrealsdk.logging.info(
            f"{LOG} clone  t={now:.2f} {entry['name']} sm={sm_name} dp={dp:.0f} tgt={tgt_name} dt={dt:.0f} "
            f"hp={hp:.0f}/{_safe(lambda: float(pawn.GetMaxHealth()), -1.0):.0f}"
        )


@hook("WillowGame.Action_AnimAttack:Start", Type.POST)
def _on_attack_start(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    try:
        anim = _safe(lambda: obj.AttackAnim)
        mind = _safe(lambda: obj.MyMind) or _safe(lambda: obj.Outer)
        pawn = _safe(lambda: mind.MyWillowPawn) if mind is not None else None
        if pawn is not None and not _is_clone(pawn):
            return
        unrealsdk.logging.info(f"{LOG} attack t={_now():.2f} {_name(pawn)} anim={_name(anim)} action={_name(obj)}")
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.info(f"{LOG} attack hook failed: {e!r}")


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def _on_tick(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    global _last_sample
    if not _tracked:
        return
    try:
        if obj.Pawn is None:            # menus / loading screens: drop everything, touch nothing
            _tracked.clear()
            return
    except Exception:  # noqa: BLE001
        return
    now = _now()
    if now - _last_sample >= SAMPLE_INTERVAL or now < _last_sample:
        _last_sample = now
        _sample(now)


mod = build_mod(
    name="AITrace",
    description="TEMPORARY diagnostic: 10 Hz Digi-Jack clone sampler for TPS/BL2 behaviour comparison",
    auto_enable=True,
    hooks=(_on_ai_pawn_spawned, _on_attack_start, _on_tick),
)
unrealsdk.logging.info(f"{LOG} loaded, enabled={mod.is_enabled}")
