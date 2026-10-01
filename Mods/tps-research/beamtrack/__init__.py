"""
`beamtrack [seconds]`: a frame-by-frame record of Merger's wrist beams, the same file in TPS and BL2, so the two
games' beam placement and motion can be compared (2026-10-01; beamdump took four snapshots, this takes every frame).

    beamtrack 5      arm; the next Merger beam (Behavior_FireBeam on SpecialMove_DualLaser's provider) starts a
                     capture of every frame for 5 s
    beamtrack off    disarm

Each row: time since the beams fired, the camera (location, pitch, yaw, FOV), the pawn's velocity, the first-person
wrist sockets, and every enabled beam of the player's light-projectile manager (source socket, start, end,
direction). Points are written in world space and in camera space (forward, right, up from the camera), which is
what the comparison uses. Output: beamtrack_<tps|bl2>.csv next to this file (one header per capture).
Dev tool only: lives in Mods/tps-research and is copied to sdk_mods/BeamTrack in either game by hand.
"""
import math
import os
import time

import unrealsdk
from unrealsdk.commands import add_command


def _has_class(name: str) -> bool:
    try:
        unrealsdk.find_class(name)
        return True
    except Exception:  # noqa: BLE001
        return False


GAME = "tps" if _has_class("OzDoppelgangingActionSkill") else "bl2"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"beamtrack_{GAME}.csv")
TAG = f"[beamtrack/{GAME}]"
SOCKETS = ("L_WristBeam_Muzzle", "R_WristBeam_Muzzle")
_st = {"armed": False, "t0": None, "until": 0.0, "seconds": 5.0, "rows": 0}
_mgr_path = [None]


def _pc():
    try:
        from mods_base import get_pc
        return get_pc()
    except Exception:  # noqa: BLE001
        return None


def _basis(pitch_uu: float, yaw_uu: float):
    p, y = pitch_uu * math.pi / 32768.0, yaw_uu * math.pi / 32768.0
    f = (math.cos(p) * math.cos(y), math.cos(p) * math.sin(y), math.sin(p))
    r = (-math.sin(y), math.cos(y), 0.0)
    u = (-math.sin(p) * math.cos(y), -math.sin(p) * math.sin(y), math.cos(p))
    return f, r, u


def _cam_space(pt, cam, basis):
    d = (pt[0] - cam[0], pt[1] - cam[1], pt[2] - cam[2])
    f, r, u = basis
    return tuple(round(sum(a * b for a, b in zip(d, v)), 1) for v in (f, r, u))


def _v(x):
    return (float(x.X), float(x.Y), float(x.Z))


def _hands(pawn):
    for attr in ("Arms", "FirstPersonMesh", "ArmsMesh"):
        try:
            c = getattr(pawn, attr)
            if c is not None:
                return c
        except Exception:  # noqa: BLE001
            continue
    try:
        for comp in pawn.AllComponents:
            try:
                m = comp.SkeletalMesh
            except Exception:  # noqa: BLE001
                continue
            if m is not None and "Hands" in m.Name:
                return comp
    except Exception:  # noqa: BLE001
        pass
    return None


def _socket(comp, name):
    try:
        zero = unrealsdk.make_struct("Vector", X=0, Y=0, Z=0)
        rot0 = unrealsdk.make_struct("Rotator", Pitch=0, Yaw=0, Roll=0)
        r = comp.GetSocketWorldLocationAndRotation(InSocketName=name, OutLocation=zero, OutRotation=rot0)
        for v in (r if isinstance(r, tuple) else (r,)):
            if hasattr(v, "X"):
                return _v(v)
    except Exception:  # noqa: BLE001
        pass
    return None


def _manager(pawn):
    if _mgr_path[0]:
        try:
            m = unrealsdk.find_object("WillowLightProjectileManager", _mgr_path[0])
            if m is not None and m.PawnOwner is not None and m.PawnOwner.Name == pawn.Name:
                return m
        except Exception:  # noqa: BLE001
            pass
    for m in unrealsdk.find_all("WillowLightProjectileManager", exact=False):
        try:
            if not m.Name.startswith("Default__") and m.PawnOwner is not None and m.PawnOwner.Name == pawn.Name:
                _mgr_path[0] = m._path_name()
                return m
        except Exception:  # noqa: BLE001
            continue
    return None


def _write(line: str) -> None:
    try:
        with open(OUT, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


def _row(pc, t: float) -> None:
    pawn = pc.Pawn
    if pawn is None:
        return
    try:
        pov = pc.PlayerCamera.CameraCache.POV
        cam, pitch, yaw, fov = _v(pov.Location), float(pov.Rotation.Pitch), float(pov.Rotation.Yaw), float(pov.FOV)
    except Exception:  # noqa: BLE001
        loc = pawn.GetPawnViewLocation()
        cam, pitch, yaw, fov = _v(loc), float(pc.Rotation.Pitch), float(pc.Rotation.Yaw), -1.0
    pitch = pitch - 65536 if pitch > 32768 else pitch
    basis = _basis(pitch, yaw)
    cols = [f"{t:.3f}", *(f"{c:.1f}" for c in cam), f"{pitch:.0f}", f"{yaw % 65536:.0f}", f"{fov:.1f}"]
    try:
        cols += [f"{c:.1f}" for c in _v(pawn.Velocity)]
    except Exception:  # noqa: BLE001
        cols += ["", "", ""]
    hands = _hands(pawn)
    for s in SOCKETS:
        p = _socket(hands, s) if hands is not None else None
        cols += list(map(str, _cam_space(p, cam, basis))) if p else ["", "", ""]
    mgr = _manager(pawn)
    beams = []
    if mgr is not None:
        for b in mgr.MyBeams:
            try:
                core = b.CoreBeamState
                if not core.bEnabled:
                    continue
                st, en, dr = _v(b.CurrentStartPoint), _v(b.CurrentEndPoint), b.CurrentDirection
                beams.append((str(core.SourceData.Socket), st, en, float(dr.Pitch), float(dr.Yaw)))
            except Exception:  # noqa: BLE001
                continue
    beams.sort(key=lambda x: x[0])
    for sock, st, en, dp, dy in beams[:4]:
        cols += [sock, *map(str, _cam_space(st, cam, basis)), *map(str, _cam_space(en, cam, basis)),
                 f"{((dp + 32768) % 65536) - 32768:.0f}", f"{((dy - yaw + 32768) % 65536) - 32768:.0f}"]
    _write(",".join(cols))
    _st["rows"] += 1


def _write_fovs(pc) -> None:
    """The view and first-person FOVs: TPS's beam start sits where the gauntlet shows on screen, which hangs on them."""
    vals = []
    for name in ("FOVAngle", "ForegroundFOV", "bForegroundFOV", "DefaultFOV", "DesiredFOV", "CachedFOVAngle",
                 "FOVAspectRatioScalar_Fore", "FOVAspectRatioScalar_View"):
        try:
            vals.append(f"{name}={getattr(pc, name)}")
        except Exception:  # noqa: BLE001
            vals.append(f"{name}=?")
    try:
        wt = pc.Pawn.Weapon.DefinitionData.WeaponTypeDefinition
        vals.append(f"FirstPersonMeshFOV={wt.FirstPersonMeshFOV} ({wt.Name})")
    except Exception:  # noqa: BLE001
        vals.append("FirstPersonMeshFOV=?")
    try:
        vp = pc.Player.ViewportClient
        vals.append(f"viewport={vp}")
    except Exception:  # noqa: BLE001
        pass
    _write("# fov " + "; ".join(vals))


def _write_params(pc) -> None:
    """Each enabled beam's particle instance parameters (source/target points, tangents, ...), once per capture."""
    mgr = _manager(pc.Pawn) if pc.Pawn is not None else None
    if mgr is None:
        return
    for i, b in enumerate(mgr.MyBeams):
        try:
            if not b.CoreBeamState.bEnabled or b.PartRef is None:
                continue
            part = b.PartRef
            items = []
            for ip in part.InstanceParameters:
                try:
                    items.append(f"{ip.Name}: type {ip.ParamType} scalar {ip.Scalar} vector {ip.Vector} actor {ip.Actor}")
                except Exception:  # noqa: BLE001
                    items.append(str(ip))
            _write(f"# params beam[{i}] {b.CoreBeamState.SourceData.Socket} template {part.Template.Name if part.Template else None}: " + " | ".join(items))
        except Exception as e:  # noqa: BLE001
            _write(f"# params beam[{i}] failed: {e!r}")


def _on_fire(obj, args, ret, func):
    try:
        if not _st["armed"] or _st["t0"] is not None or "SpecialMove_DualLaser" not in obj._path_name():
            return None
    except Exception:  # noqa: BLE001
        return None
    _st["t0"] = time.monotonic()
    _st["until"] = _st["t0"] + _st["seconds"]
    _st["rows"] = 0
    _write(f"# {time.strftime('%Y-%m-%d %H:%M:%S')} {GAME} capture, fired by {obj._path_name()}")
    _write_fovs(_pc())
    _st["params_due"] = _st["t0"] + 0.4
    _write("t,camX,camY,camZ,pitch,yaw,fov,velX,velY,velZ,fpL_f,fpL_r,fpL_u,fpR_f,fpR_r,fpR_u,"
           "[beam: socket,start_f,start_r,start_u,end_f,end_r,end_u,dir_pitch,dir_yaw_rel_view]...")
    unrealsdk.logging.info(f"{TAG} beams fired: capturing {_st['seconds']:.1f} s")
    return None


def _on_tick(obj, args, ret, func):
    if _st["t0"] is None:
        return None
    now = time.monotonic()
    if now > _st["until"]:
        unrealsdk.logging.info(f"{TAG} capture done: {_st['rows']} frames -> {OUT}")
        _st.update(armed=False, t0=None)
        _unhook()
        return None
    try:
        _row(obj, now - _st["t0"])
    except Exception as e:  # noqa: BLE001
        _write(f"# row failed: {e!r}")
    if _st.get("params_due") and now >= _st["params_due"]:
        _st["params_due"] = 0.0
        try:
            _write_params(obj)
        except Exception as e:  # noqa: BLE001
            _write(f"# params failed: {e!r}")
    return None


_HOOKS = (("WillowGame.Behavior_FireBeam:ApplyBehaviorToContext", unrealsdk.hooks.Type.POST, "beamtrack_fire", _on_fire),
          ("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "beamtrack_tick", _on_tick))


def _unhook():
    for fn, typ, name, _ in _HOOKS:
        try:
            unrealsdk.hooks.remove_hook(fn, typ, name)
        except Exception:  # noqa: BLE001
            pass


def _command(line: str, cmd_len: int) -> None:
    arg = line[cmd_len:].strip().lower()
    if arg == "off":
        _unhook()
        _st.update(armed=False, t0=None)
        unrealsdk.logging.info(f"{TAG} disarmed")
        return
    try:
        _st["seconds"] = float(arg) if arg else 5.0
    except ValueError:
        _st["seconds"] = 5.0
    _unhook()
    for fn, typ, name, cb in _HOOKS:
        unrealsdk.hooks.add_hook(fn, typ, name, cb)
    _st.update(armed=True, t0=None)
    unrealsdk.logging.info(f"{TAG} armed: use Merger; {_st['seconds']:.1f} s of frames go to {OUT}")


add_command("beamtrack", _command)
