"""
`beamdump` -- one command, same file in TPS and BL2, so the two games' wrist-beam setups
can be diffed line by line.

    beamdump            static dump (every Behavior_FireBeam node and everything it points at,
                        the DualLaser special move, the beam particle down to its distributions),
                        then ARMS a live capture: the next time a beam fires, the light-projectile
                        manager's beam structs, the beam particle components, the first-person
                        arms and the camera are logged at +0.05 s, +0.5 s, +1.5 s and +3 s.
    beamdump off        disarm.

Output: beamdump_<tps|bl2>.log next to this file (appended), plus the SDK log.
"""

import os as _os
import time as _time

import unrealsdk
from unrealsdk.commands import add_command

def _has_class(name: str) -> bool:
    try:
        unrealsdk.find_class(name)
        return True
    except Exception:
        return False


_GAME = "tps" if _has_class("OzDoppelgangingActionSkill") else "bl2"
_DUMP_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), f"beamdump_{_GAME}.log")
_TAG = f"[beamdump/{_GAME}]"


def _log(msg: str) -> None:
    unrealsdk.logging.info(f"{_TAG} {msg}")
    try:
        with open(_DUMP_FILE, "a", encoding="utf-8") as fh:
            fh.write(msg + "\n")
    except Exception:
        pass


def _path(obj) -> str:
    try:
        return obj._path_name()
    except Exception:
        return repr(obj)


def _is_uobject(v) -> bool:
    return hasattr(v, "_path_name") and hasattr(v, "Class")


def _props(obj, label: str, indent: str = "  ", skip=()) -> list:
    """Log every non-callable attribute; return the UObject-valued ones (name, object)."""
    refs = []
    if obj is None:
        _log(f"{label}: <None>")
        return refs
    _log(f"--- {label}: {_path(obj)} [{obj.Class.Name}] ---")
    try:
        names = sorted(n for n in dir(obj) if not n.startswith("_"))
    except Exception as e:  # noqa: BLE001
        _log(f"{indent}dir() failed: {e!r}")
        return refs
    for name in names:
        if name in skip:
            continue
        try:
            value = getattr(obj, name)
        except Exception as e:  # noqa: BLE001
            _log(f"{indent}{name} = <failed: {e!r}>")
            continue
        if callable(value):
            continue
        _log(f"{indent}{name} = {value}")
        if _is_uobject(value):
            refs.append((name, value))
        else:
            try:
                for k, item in enumerate(value):
                    if _is_uobject(item):
                        refs.append((f"{name}[{k}]", item))
            except Exception:
                pass
    return refs


def _dump_tree(root, label: str, prefix: str, seen: set, depth: int = 0, max_depth: int = 6) -> None:
    """Dump `root` and, recursively, every referenced object whose path starts with `prefix`
    (a particle system and all of its emitters, LOD levels, modules and distributions)."""
    if root is None or _path(root) in seen or depth > max_depth:
        return
    seen.add(_path(root))
    refs = _props(root, label, indent="  " * (depth + 1))
    for name, child in refs:
        p = _path(child)
        if p.startswith(prefix) and p not in seen and not child.Name.startswith("Default__"):
            _dump_tree(child, f"{label}.{name}", prefix, seen, depth + 1, max_depth)


def _dump_particle_system(ps, seen: set) -> None:
    if ps is None or _path(ps) in seen:
        return
    _log(f"===== particle system {_path(ps)} =====")
    _dump_tree(ps, "ParticleSystem", _path(ps), seen, 0, 8)


# --- static part --------------------------------------------------------------------------------
def _static_dump() -> None:
    seen: set = set()
    nodes = []
    try:
        nodes = [n for n in unrealsdk.find_all("Behavior_FireBeam", exact=False) if not n.Name.startswith("Default__")]
    except Exception as e:  # noqa: BLE001
        _log(f"find_all(Behavior_FireBeam) failed: {e!r}")
    _log(f"===== {len(nodes)} Behavior_FireBeam node(s) =====")
    for node in nodes:
        refs = _props(node, f"FireBeam node (outer {_path(node.Outer)})")
        for name, ref in refs:
            if ref.Name.startswith("Default__") or _path(ref) in seen:
                continue
            seen.add(_path(ref))
            sub = _props(ref, f"  -> {name}")
            for sname, sref in sub:
                try:
                    cls = sref.Class.Name
                except Exception:
                    continue
                if cls == "ParticleSystem":
                    _dump_particle_system(sref, seen)
                elif sref.Name.startswith("Default__") or _path(sref) in seen:
                    continue
                elif cls in ("AkEvent", "WillowDamageTypeDefinition", "DamageTypeDefinition", "AttributeInitializationDefinition",
                             "LightProjectileDefinition", "BeamDefinition", "WillowLightProjectileDefinition", "ImpactDefinition",
                             "WillowImpactDefinition", "WillowExplosionImpactDefinition", "AttributeDefinition"):
                    seen.add(_path(sref))
                    _props(sref, f"    -> {name}.{sname}")
    # the special move that owns the dual-laser behaviour, and its provider
    moves = []
    try:
        for cls in ("WillowSpecialMove", "SpecialMove", "WillowSpecialMoveDefinition", "SpecialMoveDefinition", "Object"):
            try:
                cand = [o for o in unrealsdk.find_all(cls, exact=False) if "DualLaser" in _path(o) and not o.Name.startswith("Default__")]
            except Exception:
                continue
            if cand:
                moves = cand
                break
    except Exception as e:  # noqa: BLE001
        _log(f"special move search failed: {e!r}")
    _log(f"===== {len(moves)} object(s) with 'DualLaser' in the path =====")
    for o in sorted(moves, key=_path):
        try:
            cls = o.Class.Name
        except Exception:
            cls = "?"
        if cls in ("Behavior_FireBeam",):
            continue
        if _path(o) in seen:
            continue
        seen.add(_path(o))
        _props(o, f"DualLaser object [{cls}]")
        try:
            sequences = list(o.BehaviorSequences)
        except Exception:
            sequences = []
        for si, seq in enumerate(sequences):
            _log(f"   behavior sequence [{si}] '{seq.BehaviorSequenceName}'")
            for field in ("BehaviorData2", "EventData2", "VariableData", "ConsolidatedOutputLinkData", "ConsolidatedVariableLinkData", "ConsolidatedLinkedVariables"):
                try:
                    entries = list(getattr(seq, field))
                except Exception:
                    continue
                _log(f"      {field}: {len(entries)}")
                for e in entries[:120]:
                    _log(f"         {e}")


# --- live part ----------------------------------------------------------------------------------
_live = {"armed": False, "t0": None, "due": [], "fired": 0}
_SNAPSHOTS = (0.05, 0.5, 1.5, 3.0)


def _pc():
    try:
        from mods_base import get_pc
        return get_pc()
    except Exception:
        return None


def _now(pc) -> float:
    try:
        return float(pc.WorldInfo.TimeSeconds)
    except Exception:
        return _time.monotonic()


def _hands(pawn):
    """The first-person arms component (whatever it is called in this game)."""
    for attr in ("Arms", "FirstPersonMesh", "ArmsMesh"):
        try:
            c = getattr(pawn, attr)
            if c is not None:
                return attr, c
        except Exception:
            continue
    try:
        for comp in pawn.AllComponents:
            try:
                m = comp.SkeletalMesh
            except Exception:
                continue
            if m is not None and "Hands" in m.Name:
                return "AllComponents", comp
    except Exception:
        pass
    return None, None


def _playing_anims(comp) -> list:
    out = []
    seen = set()

    def walk(node, depth=0):
        if node is None or depth > 40:
            return
        key = _path(node)
        if key in seen:
            return
        seen.add(key)
        try:
            if node.Class.Name in ("AnimNodeSequence", "WillowAnimNodeSequence") or hasattr(node, "AnimSeqName"):
                if getattr(node, "bPlaying", False):
                    out.append(f"{_path(node)} {node.AnimSeqName} t={getattr(node, 'CurrentTime', '?')} rate={getattr(node, 'Rate', '?')} seq={_path(node.AnimSeq) if getattr(node, 'AnimSeq', None) is not None else None}")
        except Exception:
            pass
        try:
            for ch in node.Children:
                walk(ch.Anim, depth + 1)
        except Exception:
            pass

    try:
        walk(comp.Animations)
    except Exception as e:  # noqa: BLE001
        out.append(f"<anim walk failed: {e!r}>")
    return out


def _snapshot(pc, t: float) -> None:
    pawn = pc.Pawn
    if pawn is None:
        return
    _log(f"===== live snapshot t=+{t:.2f}s =====")
    for name in ("FOVAngle", "ForegroundFOV", "DefaultFOV", "DesiredFOV", "Rotation"):
        try:
            _log(f"  pc.{name} = {getattr(pc, name)}")
        except Exception:
            pass
    try:
        pov = pc.PlayerCamera.CameraCache.POV
        _log(f"  camera POV = {pov}")
    except Exception as e:  # noqa: BLE001
        _log(f"  camera POV: <failed {e!r}>")
    for name in ("Location", "Rotation", "Velocity", "Physics", "EyeHeight", "BaseEyeHeight"):
        try:
            _log(f"  pawn.{name} = {getattr(pawn, name)}")
        except Exception:
            pass
    try:
        _log(f"  pawn.GetPawnViewLocation() = {pawn.GetPawnViewLocation()}")
    except Exception:
        pass
    try:
        sm = pawn.SpecialMoveComponent.CurrentSpecialMove
        _log(f"  special move = {_path(sm) if sm is not None else None}")
    except Exception:
        pass
    attr, hands = _hands(pawn)
    if hands is not None:
        _log(f"  first-person arms via pawn.{attr}: {_path(hands)}")
        for name in ("SkeletalMesh", "Translation", "Rotation", "Scale", "Scale3D", "AbsoluteTranslation", "AbsoluteRotation", "DepthPriorityGroup",
                     "bOnlyOwnerSee", "bOwnerNoSee", "HiddenGame", "AnimSets", "bForceUpdateAttachmentsInTick", "bUpdateSkelWhenNotRendered"):
            try:
                _log(f"    arms.{name} = {getattr(hands, name)}")
            except Exception:
                pass
        for sock in ("L_WristBeam_Muzzle", "R_WristBeam_Muzzle"):
            try:
                zero = unrealsdk.make_struct("Vector", X=0, Y=0, Z=0)
                rot0 = unrealsdk.make_struct("Rotator", Pitch=0, Yaw=0, Roll=0)
                r = hands.GetSocketWorldLocationAndRotation(InSocketName=sock, OutLocation=zero, OutRotation=rot0)
                _log(f"    arms socket {sock}: {r}")
            except Exception as e:  # noqa: BLE001
                _log(f"    arms socket {sock}: <failed {e!r}>")
        for line in _playing_anims(hands):
            _log(f"    arms anim playing: {line}")
    try:
        body = pawn.Mesh
        _log(f"  body mesh: {_path(body)} Translation={body.Translation} Rotation={body.Rotation} Scale={body.Scale}")
        for sock in ("L_WristBeam_Muzzle", "R_WristBeam_Muzzle"):
            try:
                zero = unrealsdk.make_struct("Vector", X=0, Y=0, Z=0)
                rot0 = unrealsdk.make_struct("Rotator", Pitch=0, Yaw=0, Roll=0)
                r = body.GetSocketWorldLocationAndRotation(InSocketName=sock, OutLocation=zero, OutRotation=rot0)
                _log(f"    body socket {sock}: {r}")
            except Exception as e:  # noqa: BLE001
                _log(f"    body socket {sock}: <failed {e!r}>")
    except Exception:
        pass
    # the manager and its beams
    mgrs = []
    try:
        mgrs = [m for m in unrealsdk.find_all("WillowLightProjectileManager", exact=False)
                if not m.Name.startswith("Default__") and m.PawnOwner is not None and m.PawnOwner.Name == pawn.Name]
    except Exception as e:  # noqa: BLE001
        _log(f"  manager search failed: {e!r}")
    if not mgrs:
        _log("  no WillowLightProjectileManager owned by the player pawn")
    for mgr in mgrs:
        _props(mgr, "manager", skip=("MyBeams",))
        try:
            beams = list(mgr.MyBeams)
        except Exception as e:  # noqa: BLE001
            _log(f"  MyBeams: <failed {e!r}>")
            beams = []
        for i, b in enumerate(beams):
            try:
                enabled = b.CoreBeamState.bEnabled
            except Exception:
                enabled = "?"
            _log(f"  MyBeams[{i}] enabled={enabled}: {b}")
            try:
                part = b.PartRef
            except Exception:
                part = None
            if part is not None and enabled:
                _props(part, f"  MyBeams[{i}].PartRef", indent="      ", skip=("InstanceParameters",))
                try:
                    _log(f"      InstanceParameters = {list(part.InstanceParameters)}")
                except Exception:
                    pass


def _on_fire(obj, args, ret, func):
    if "Default__" in _path(obj):
        return None
    st = _live
    if not st["armed"]:
        return None
    pc = _pc()
    t0 = _now(pc) if pc is not None else _time.monotonic()
    st["fired"] += 1
    if st["t0"] is None or t0 - st["t0"] > 6.0:
        st["t0"] = t0
        st["due"] = list(_SNAPSHOTS)
        _log(f"===== beam fired by {_path(obj)} on {args.ContextObject}: capture starts (t=0) =====")
    return None


def _on_tick(obj, args, ret, func):
    st = _live
    if not st["armed"] or st["t0"] is None or not st["due"]:
        return None
    t = _now(obj) - st["t0"]
    if t >= st["due"][0]:
        due = st["due"].pop(0)
        try:
            _snapshot(obj, due)
        except Exception as e:  # noqa: BLE001
            _log(f"snapshot failed: {e!r}")
        if not st["due"]:
            _log("===== capture complete =====")
    return None


_HOOKS = (("WillowGame.Behavior_FireBeam:ApplyBehaviorToContext", unrealsdk.hooks.Type.POST, "beamdump_fire", _on_fire),
          ("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "beamdump_tick", _on_tick))


def _command(line: str, cmd_len: int) -> None:
    arg = line[cmd_len:].strip().lower()
    st = _live
    if arg == "off":
        for fn, typ, name, _ in _HOOKS:
            try:
                unrealsdk.hooks.remove_hook(fn, typ, name)
            except Exception:
                pass
        st.update({"armed": False, "t0": None, "due": []})
        _log("disarmed")
        return
    _log(f"\n===== {_time.strftime('%Y-%m-%d %H:%M:%S')} beamdump ({_GAME}) =====")
    try:
        _static_dump()
    except Exception as e:  # noqa: BLE001
        _log(f"static dump failed: {e!r}")
    if not st["armed"]:
        for fn, typ, name, cb in _HOOKS:
            unrealsdk.hooks.add_hook(fn, typ, name, cb)
        st.update({"armed": True, "t0": None, "due": []})
    _log(f"armed: fire the wrist beams (Merger / dual laser) now; snapshots at {_SNAPSHOTS}; `beamdump off` to stop. File: {_DUMP_FILE}")


add_command("beamdump", _command)
