"""
HomingDiag -- TEMPORARY diagnostic, identical for BL2 and TPS.

Logs how the Digi-Jack wrist-laser bolt (Projectile_WristLaserBlast) is aimed,
acquires its homing target and then tracks it, so a TPS run and a BL2 run can
be compared line for line:

  [HomingDiag] search <bolt> age=... by <clone> speed=... aim=<AI target> aim_dist=... aim_err=<deg>
                      found=<actor|None> dist=... off=<deg> same_as_aim=... homing=...
      -- at WillowProjectile.FindHomingTarget (the search the bolt's graph runs
         0.1 s after spawn): the bolt's heading vs the direction to the clone's
         AI target (aim_err = how well the clone aimed), and what the search
         picked / how far off the heading it sits (off)
  [HomingDiag] set    <bolt> target=<actor>
      -- WillowProjectile.SetHomingTarget: the target actually assigned
  [HomingDiag] track  <bolt> t=... dist=... off=<deg> speed=...
      -- every 0.1 s while the bolt lives; a working curve drives off to 0
  [HomingDiag] end    <bolt> samples=... min_dist=... last_off=... target=yes|none reason=...

Hooks: PostBeginPlay (script override, reached via ProcessEvent) to time-stamp
the spawn, FindHomingTarget / SetHomingTarget (native, but called from the
behaviour script so the SDK's CallFunction detour sees them -- measured in an
earlier BL2 session), and PlayerTick for the samples. Reads only plain
numbers / object refs off the projectile itself, never hook arguments (an
enum argument read crashed the BL2 SDK after a level reload).
"""
import math

import unrealsdk
from mods_base import build_mod, get_pc, hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

LOG = "[HomingDiag]"
DEF_LEAF = "Projectile_WristLaserBlast"
DEF_LEAVES = (DEF_LEAF, "Projectile_DigiJack_BadassShot_Child")     # the badass barrage's homing children too
TRACK_SECONDS = 6.0
SAMPLE_INTERVAL = 0.1
MAX_TRACKED = 24

_tracked: dict[str, dict] = {}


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


def _is_wrist_bolt(proj: UObject) -> bool:
    d = _safe(lambda: proj.Definition)
    return d is not None and str(_safe(lambda: d.Name, "")) in DEF_LEAVES


def _vec(v) -> tuple[float, float, float]:
    return (float(v.X), float(v.Y), float(v.Z))


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _len(v) -> float:
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _angle_deg(a, b) -> float:
    la, lb = _len(a), _len(b)
    if la < 1e-3 or lb < 1e-3:
        return -1.0
    c = (a[0] * b[0] + a[1] * b[1] + a[2] * b[2]) / (la * lb)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def _actor_loc(actor):
    return _safe(lambda: _vec(actor.Location))


def _name(obj) -> str:
    if obj is None:
        return "None"
    return str(_safe(lambda: obj.Name, "?"))


def _ai_target(pawn):
    """The clone's current AI target: the first non-None of the usual mind fields."""
    mind = _safe(lambda: pawn.Controller)
    if mind is None:
        return None
    for field in ("Enemy", "Target", "Focus"):
        t = _safe(lambda f=field: getattr(mind, f))
        if t is not None:
            return t
    return None


def _towards(proj, actor):
    """(distance, angle between the bolt's velocity and the direction to actor) or (-1, -1)."""
    p, a = _actor_loc(proj), _actor_loc(actor)
    v = _safe(lambda: _vec(proj.Velocity))
    if p is None or a is None or v is None:
        return -1.0, -1.0
    d = _sub(a, p)
    return _len(d), _angle_deg(v, d)


def _entry_for(proj: UObject) -> dict | None:
    path = proj._path_name()
    entry = _tracked.get(path)
    if entry is None and len(_tracked) < MAX_TRACKED:
        entry = {"t0": _now(), "last": -1.0, "n": 0, "target": None, "min_dist": -1.0,
                 "last_off": -1.0, "aim": "None", "name": _name(proj)}
        _tracked[path] = entry
    return entry


_seen_spawns = 0


@hook("WillowGame.WillowProjectile:PostBeginPlay", Type.POST)
def _on_spawn(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    global _seen_spawns
    if _seen_spawns < 10:      # self-check: proves the hook fires and shows what a projectile's Definition reads as here
        _seen_spawns += 1
        d = _safe(lambda: obj.Definition)
        unrealsdk.logging.info(f"{LOG} spawn  {_name(obj)} def={_name(d)} by {_name(_safe(lambda: obj.Instigator))}")
    if _is_wrist_bolt(obj):
        _entry_for(obj)
    elif len(_pending_defs) < 64:
        _pending_defs[obj._path_name()] = _now()      # Definition is still None here; read it next tick


_pending_defs: dict[str, float] = {}


def _flush_pending(now: float) -> None:
    """Log every AI-fired projectile's definition once (is the lob's energy ball spawned at all?)."""
    for path, t0 in list(_pending_defs.items()):
        proj = _safe(lambda: unrealsdk.find_object("Object", path))
        d = _safe(lambda: proj.Definition) if proj is not None else None
        if d is not None:
            unrealsdk.logging.info(f"{LOG} other  {_name(proj)} def={_name(d)} by {_name(_safe(lambda: proj.Instigator))} "
                                   f"phys={_safe(lambda: int(proj.Physics), '?')} speed={_len(_safe(lambda: _vec(proj.Velocity), (0.0, 0.0, 0.0))):.0f}")
            if _name(d) not in DEF_LEAVES:
                _probe(proj, d)
            _pending_defs.pop(path, None)
        elif proj is None or now - t0 > 1.0:
            _pending_defs.pop(path, None)


def _probe(proj, d) -> None:
    """One-shot runtime dump of a non-wrist projectile: class, definition refs, every component and its mesh."""
    try:
        unrealsdk.logging.info(f"{LOG} probe  {_name(proj)} class={_name(_safe(lambda: proj.Class))} hidden={_safe(lambda: bool(proj.bHidden))} "
                               f"explosion={_name(_safe(lambda: d.DefaultExplosionDefinition))} bounce={_name(_safe(lambda: d.BounceImpact))} "
                               f"defmesh={_name(_safe(lambda: d.Mesh))} projclass={_name(_safe(lambda: d.ProjectileClass))} "
                               f"mesh={_name(_safe(lambda: proj.Mesh))} meshclone={_name(_safe(lambda: proj.MyMeshClone))}")
        comps = _safe(lambda: list(proj.AllComponents), []) or []
        unrealsdk.logging.info(f"{LOG} probe  {_name(proj)} {len(comps)} components")
        for c in comps[:16]:
            unrealsdk.logging.info(f"{LOG}   comp {_name(c)} class={_name(_safe(lambda: c.Class))} staticmesh={_name(_safe(lambda: c.StaticMesh))} "
                                   f"template={_name(_safe(lambda: c.Template))} hiddengame={_safe(lambda: bool(c.HiddenGame))} attached={_safe(lambda: bool(c.bAttached))} "
                                   f"active={_safe(lambda: bool(c.bIsActive))} auto={_safe(lambda: bool(c.bAutoActivate))} scale={_safe(lambda: float(c.Scale))}")
        atts = _safe(lambda: list(d.BodyComposition.Attachments), []) or []
        for k, a in enumerate(atts[:12]):
            unrealsdk.logging.info(f"{LOG}   att[{k}] name={_safe(lambda: str(a.Data.Name))} type={_safe(lambda: int(a.Data.Type), '?')} "
                                   f"comp={_name(_safe(lambda: a.Data.ComponentData.Component))} int={_safe(lambda: int(a.Data.Int), '?')} "
                                   f"idx={_safe(lambda: int(a.Data.BodyCompositionIndex), '?')} parent={_safe(lambda: str(a.ParentAttachmentIdentifier))} sw={_safe(lambda: int(a.SwitchIdentifier), '?')}")
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.info(f"{LOG} probe failed: {e!r}")


_owner_logged: set[str] = set()


def _log_ownership(proj: UObject) -> None:
    """Once per clone: who the engine will credit for this bolt's damage (master / owner / controller chain)."""
    pawn = _safe(lambda: proj.Instigator)
    if pawn is None:
        return
    key = pawn._path_name()
    if key in _owner_logged:
        return
    _owner_logged.add(key)
    mind = _safe(lambda: pawn.Controller)
    unrealsdk.logging.info(
        f"{LOG} owner  clone={_name(pawn)} PlayerMaster={_name(_safe(lambda: pawn.PlayerMaster))} "
        f"PlayerMasterPRI={_name(_safe(lambda: pawn.PlayerMasterPRI))} Owner={_name(_safe(lambda: pawn.Owner))} "
        f"Controller={_name(mind)} mindPRI={_name(_safe(lambda: mind.PlayerReplicationInfo))} "
        f"bolt.Owner={_name(_safe(lambda: proj.Owner))} bolt.InstigatorController={_name(_safe(lambda: proj.InstigatorController))} "
        f"bolt.Allegiance={_name(_safe(lambda: proj.Allegiance))} pawn.Allegiance={_name(_safe(lambda: pawn.Allegiance))}"
    )


@hook("WillowGame.WillowProjectile:FindHomingTarget", Type.POST)
def _on_find(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    if not _is_wrist_bolt(obj):
        return
    _log_ownership(obj)
    try:
        entry = _entry_for(obj)
        age = (_now() - entry["t0"]) if entry else -1.0
        pawn = _safe(lambda: obj.Instigator)
        aim = _ai_target(pawn) if pawn is not None else None
        aim_dist, aim_err = _towards(obj, aim) if aim is not None else (-1.0, -1.0)
        speed = _len(_safe(lambda: _vec(obj.Velocity), (0.0, 0.0, 0.0)))
        found = _safe(lambda: obj.HomingActor)
        dist, off = _towards(obj, found) if found is not None else (-1.0, -1.0)
        same = found is not None and aim is not None and _name(found) == _name(aim)
        unrealsdk.logging.info(
            f"{LOG} search {_name(obj)} age={age:.2f} by {_name(pawn)} speed={speed:.0f} aim={_name(aim)} "
            f"aim_dist={aim_dist:.0f} aim_err={aim_err:.1f} found={_name(found)} dist={dist:.0f} off={off:.1f} "
            f"same_as_aim={same} homing={_safe(lambda: bool(obj.bIsHoming))}"
        )
        if entry is not None:
            entry["aim"] = _name(aim)
            if found is not None:
                entry["target"] = found._path_name()
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.info(f"{LOG} search hook failed: {e!r}")


@hook("WillowGame.WillowProjectile:SetHomingTarget", Type.POST)
def _on_set(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    if not _is_wrist_bolt(obj):
        return
    try:
        target = _safe(lambda: obj.HomingActor)
        unrealsdk.logging.info(f"{LOG} set    {_name(obj)} target={_name(target)}")
        entry = _entry_for(obj)
        if entry is not None and target is not None:
            entry["target"] = target._path_name()
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.info(f"{LOG} set hook failed: {e!r}")


def _finish(path: str, entry: dict, reason: str) -> None:
    unrealsdk.logging.info(
        f"{LOG} end    {entry['name']} samples={entry['n']} min_dist={entry['min_dist']:.0f} "
        f"last_off={entry['last_off']:.1f} target={'yes' if entry['target'] else 'none'} reason={reason}"
    )
    _tracked.pop(path, None)


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def _on_tick(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    now = _now()
    if _pending_defs:
        _flush_pending(now)
    if not _tracked:
        return
    for path, entry in list(_tracked.items()):
        if now - entry["t0"] > TRACK_SECONDS:
            _finish(path, entry, "timeout")
            continue
        if now - entry["last"] < SAMPLE_INTERVAL:
            continue
        entry["last"] = now
        proj = _safe(lambda: unrealsdk.find_object("Object", path))
        if proj is None or _safe(lambda: bool(proj.bDeleteMe), True):
            _finish(path, entry, "gone")
            continue
        target = None
        if entry["target"]:
            target = _safe(lambda: unrealsdk.find_object("Object", entry["target"]))
        if target is None:
            target = _safe(lambda: proj.HomingActor)
            if target is not None:
                entry["target"] = target._path_name()
        dist, off = _towards(proj, target) if target is not None else (-1.0, -1.0)
        speed = _len(_safe(lambda: _vec(proj.Velocity), (0.0, 0.0, 0.0)))
        entry["n"] += 1
        if dist >= 0 and (entry["min_dist"] < 0 or dist < entry["min_dist"]):
            entry["min_dist"] = dist
        entry["last_off"] = off
        unrealsdk.logging.info(
            f"{LOG} track  {entry['name']} t={now - entry['t0']:.2f} dist={dist:.0f} off={off:.1f} speed={speed:.0f}"
        )


_dmg_shown = 0
_dmg_fields_logged = False


@hook("WillowGame.WillowDamageTypeDefinition:DisplayRecentDamageForPlayer", Type.POST)
def _on_display_damage(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    """The engine event behind the floating damage numbers: who it fires for, and for which damage."""
    global _dmg_shown, _dmg_fields_logged
    if _dmg_shown >= 60:
        return
    _dmg_shown += 1
    try:
        ev = _safe(lambda: args.DamageEventData)
        if not _dmg_fields_logged and ev is not None:
            _dmg_fields_logged = True
            unrealsdk.logging.info(f"{LOG} dmgnum fields: {[n for n in dir(ev) if not n.startswith('_')]}")
        vals = {}
        for f in ("TotalDamageForDamageType", "DamagedActor", "DamageTypeDefinition", "DamageTime"):     # PlayerRecentDamageEventData fields (DamageEventFlags is a byte enum: not read)
            v = _safe(lambda f=f: getattr(ev, f))
            if v is not None:
                vals[f] = _name(v) if hasattr(v, "_path_name") else v
        unrealsdk.logging.info(f"{LOG} dmgnum type={_name(obj)} pc={_name(_safe(lambda: args.PC))} {vals}")
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.info(f"{LOG} dmgnum hook failed: {e!r}")


mod = build_mod(
    name="HomingDiag",
    description="TEMPORARY diagnostic: how the Digi-Jack wrist laser aims, acquires and tracks its homing target",
    auto_enable=True,
    hooks=(_on_spawn, _on_find, _on_set, _on_tick, _on_display_damage),
)
# mods_base only auto-enables a mod that was enabled last time (settings file); a
# fresh install therefore loads but stays off. Say so in the log rather than staying silent.
unrealsdk.logging.info(f"{LOG} loaded, enabled={mod.is_enabled}")
