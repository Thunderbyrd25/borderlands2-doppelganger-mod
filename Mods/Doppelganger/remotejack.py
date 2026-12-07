"""
Other players' Jacks, as seen from this instance (co-op, 2026-09-17).

Two things the host's Python does for its own Jack never reach anyone else:

* Merger's beams. BL2 replicates a WillowLightProjectileManager's beams (ReplicatedBeams,
  RepBeamEndPoints), and every instance redraws them from the beam's source socket: the two Root-bone
  sockets skills._merger_tick borrows and re-places every tick, on the host's copy of the socket
  objects only. On a client (or on the host, for a client's Jack) the sockets sit where the file
  cooked them, so the beams left Jack's chest sideways (Gaige's screenshot, 2026-09-17). Here every
  instance re-places the same two sockets for each REMOTE Jack: at his real third-person wrist
  sockets, aimed at the replicated end point (a client) or along his view (the host, which computes
  the end points).
* The wrist-laser props (Merger skilled) are runtime components on the host's pawn. A client cannot
  read another player's skill grade, so the host tells it through WillowPawn.MatScalarFadeInfo, the
  replicated material fade digijack already uses as the clones' death signal: a fade named
  p_MergerSkilled (a parameter no material has) with the grade as its value, re-sent when the grade
  changes or a player joins; the struct's last value reaches late joiners with the pawn.
"""
import math
import time
import traceback

import unrealsdk
from unrealsdk.unreal import UObject

from . import characterslot
from . import skills
from . import diag

TAG = "[Doppelganger]"
SIGNAL_NAME = "p_MergerSkilled"
SIGNAL_GRACE = 5.0                  # seconds after a map load before the first signal (the respawn fade owns the struct then)
WRIST_FOR_AIM_SOCKET = {v: k for k, v in skills.MERGER_AIM_SOCKETS.items()}   # FX_Mark -> L_WristBeam_Muzzle, ...
# On a co-op host a joined Jack's Merger beams hang on the wrist sockets THEMSELVES (his own machine's Python moved
# them to the aim sockets; the host's never did), so the steer matched nothing and the server fired them along the
# wrists' facing: off to one side, end points far apart (beam census, 2026-10-06). Those sockets are steered in place
# (same position, rotation at his aim point) and put back once no remote beam uses them: they belong to the body mesh
# every Jack shares, and the host's own Merger reads their position.
WRIST_SOCKETS = set(skills.MERGER_AIM_SOCKETS)
WRIST_RESTORE_AFTER = 0.5
_wrist_backup: dict = {}            # socket name -> (RelativeLocation xyz, RelativeRotation pyr) before we steered it
_wrist_steered_at = 0.0
CONVERGE_MIN, CONVERGE_MAX = 150.0, 5000.0

_remote: dict[str, dict] = {}       # pawn path -> {"props": [comps], "shown": bool, "mgr": path|None, "logged": int}
_scan_next = 0.0
_signal_sent: dict[str, tuple] = {}  # pawn path -> (grade, player count)
_map_started = 0.0
_last_world: str | None = None
_logged: set[str] = set()


# co-op findings in their own file, a line at a time (the SDK log is buffered and BL2 does not flush it at exit: a
# joined copy's lines were lost that way, 2026-10-06). Binaries/Win32/Plugins/doppel_coop.log; .2 for a second copy.
import os as _os
_INSTANCE = _os.environ.get("BL2_INSTANCE", "").strip()
COOP_LOG = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..", "Binaries", "Win32", "Plugins",
                         f"doppel_coop{'.' + _INSTANCE if _INSTANCE and _INSTANCE != '1' else ''}.log")


def coop_log(line: str) -> None:
    unrealsdk.logging.info(line)
    try:
        with open(COOP_LOG, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%H:%M:%S ") + line + chr(10))
    except OSError:
        pass


def _log_once(key: str, msg: str) -> None:
    if key not in _logged:
        _logged.add(key)
        diag.info(f"{TAG} {msg}")


def _v(x) -> str:
    try:
        return f"({x.X:.0f},{x.Y:.0f},{x.Z:.0f})"
    except Exception:  # noqa: BLE001
        return str(x)


def _is_jack(pawn: UObject) -> bool:
    try:
        pri = pawn.PlayerReplicationInfo
        name_id = pri.CharacterNameIdDef if pri is not None else None
        return name_id is not None and str(name_id.CharacterName) == characterslot._CHARACTER_NAME
    except Exception:  # noqa: BLE001
        return False


def _net_mode(pc: UObject) -> int:
    try:
        return int(pc.WorldInfo.NetMode)          # 0 standalone, 1 dedicated, 2 listen, 3 client
    except Exception:  # noqa: BLE001
        return 0


def _remote_jacks(pc: UObject) -> list:
    """Every Jack player pawn in the world that is not this instance's own."""
    me = pc.Pawn
    out = []
    for pawn in unrealsdk.find_all("WillowPlayerPawn"):
        try:
            if pawn.Name.startswith("Default__") or pawn.PlayerReplicationInfo is None or (me is not None and pawn.Name == me.Name):
                continue
            if _is_jack(pawn):
                out.append(pawn)
        except Exception:  # noqa: BLE001
            continue
    if out:
        try:
            from . import classmods
            classmods.ensure_materials("remote Jack")      # his class mod draws on this machine
        except Exception:  # noqa: BLE001
            pass
    return out


# --- the wrist-laser props ----------------------------------------------------------------------------------
def _skeleton(pawn: UObject) -> str:
    try:
        return str(pawn.Mesh.SkeletalMesh.Name)
    except Exception:  # noqa: BLE001
        return ""


def _show_props(pawn: UObject, st: dict, show: bool) -> None:
    # The props hang on bones only Jack's skeleton has (R_Laser / L_Laser). The local Jack waits for his body swap
    # before attaching; this did not, and on a joining client the props sat at the mesh root, a black bar at the remote
    # Jack's hip (two copies on one PC, 2026-10-06). So: only onto Jack's skeleton, and again if the skeleton changes.
    skeleton = _skeleton(pawn)
    if st["props"] and st.get("skeleton") != skeleton:
        for comp in st["props"]:
            try:
                pawn.Mesh.DetachComponent(comp)
            except Exception:  # noqa: BLE001
                pass
        st["props"], st["shown"] = [], False
    if show and not st["props"]:
        if not skeleton.startswith(characterslot._JACK_BODY_MESH_PREFIX):
            _log_once("props-wait:" + pawn.Name, f"remote Jack {pawn.Name}: waiting for Jack's skeleton before the wrist "
                                                 f"lasers (has {skeleton or 'none'})")
            return
        try:
            st["props"] = characterslot._attach_wrist_lasers_to(pawn.Mesh, f"{pawn.Name} (remote Jack)")
            st["skeleton"] = skeleton
        except Exception:  # noqa: BLE001
            _log_once("props:" + pawn.Name, f"remote Jack props on {pawn.Name} failed: " + traceback.format_exc().splitlines()[-1])
            return
        if st["props"]:
            _log_once("props-on:" + pawn.Name, f"remote Jack {pawn.Name}: wrist-laser props attached ({len(st['props'])}) "
                                               f"on {skeleton}")
    if st["props"] and st["shown"] != show:
        st["shown"] = show
        if show:
            # the body's light environment, lighting channels and render flags, as the local Jack's props get them
            # before they show; without it a remote Jack's props were unlit, dark lumps (2026-10-06)
            try:
                characterslot._match_render_setup(pawn.Mesh, st["props"])
            except Exception:  # noqa: BLE001
                _log_once("render:" + pawn.Name, "remote Jack props render setup failed: " + traceback.format_exc().splitlines()[-1])
        characterslot._set_third_person_wrist_lasers_hidden(st["props"], not show)


def _merger_skilled_remote(pc: UObject, pawn: UObject) -> bool | None:
    """The host knows (the skill tree is server side); a client reads the host's signal."""
    if _net_mode(pc) != 3:
        try:
            ctrl = pawn.Controller
            return ctrl is not None and skills.grade("Merger", ctrl) > 0
        except Exception:  # noqa: BLE001
            return None
    try:
        fade = pawn.MatScalarFadeInfo
        if str(fade.Name) == SIGNAL_NAME:
            return float(fade.StartValue) > 0.0
    except Exception:  # noqa: BLE001
        pass
    return None


def _signal_tick(pc: UObject, now: float) -> None:
    """Host only: tell the clients which Jacks have Merger, through the replicated fade."""
    if _net_mode(pc) in (0, 3) or now - _map_started < SIGNAL_GRACE:
        return
    try:
        players = len([p for p in pc.WorldInfo.GRI.PRIArray if p is not None])
    except Exception:  # noqa: BLE001
        players = 0
    pawns = []
    own = characterslot.character_pawn(pc)              # the driver when in a vehicle, never the vehicle
    if own is not None and _is_jack(own):
        pawns.append(own)
    pawns += _remote_jacks(pc)
    for pawn in pawns:
        try:
            ctrl = pawn.Controller
            if ctrl is None:
                continue
            g = skills.grade("Merger", ctrl)
            key = pawn._path_name()
            if _signal_sent.get(key) == (g, players):
                continue
            fade = pawn.MatScalarFadeInfo
            if bool(fade.bRunning) and str(fade.Name) != SIGNAL_NAME:
                continue                                  # the game's own fade (respawn digistruct) is running: later
            pawn.Behavior_MaterialScalarFade(ScalarName=SIGNAL_NAME, StartValue=float(g), EndValue=float(g), FadeTime=0.05)
            _signal_sent[key] = (g, players)
            _log_once(f"signal:{key}:{g}:{players}", f"Merger signal on {pawn.Name}: grade {g} ({players} players)")
        except Exception:  # noqa: BLE001
            _log_once("signal:fail", "Merger signal failed: " + traceback.format_exc().splitlines()[-1])


# --- the beams ----------------------------------------------------------------------------------------------
def _manager_for(pawn: UObject, st: dict) -> UObject | None:
    path = st.get("mgr")
    if path:
        try:
            mgr = unrealsdk.find_object("WillowLightProjectileManager", path)
            if mgr.PawnOwner is not None and mgr.PawnOwner.Name == pawn.Name:
                return mgr
        except Exception:  # noqa: BLE001
            pass
        st["mgr"] = None
    now = time.monotonic()
    if now < st.get("mgr_next", 0.0):
        return None
    st["mgr_next"] = now + 1.0                        # a pawn without a manager yet: one sweep a second, not one a frame
    owners = []
    for mgr in unrealsdk.find_all("WillowLightProjectileManager", exact=False):
        try:
            if mgr.PawnOwner is not None and mgr.PawnOwner.Name == pawn.Name:
                st["mgr"] = mgr._path_name()
                return mgr
            owners.append(f"{mgr.Name}->{mgr.PawnOwner.Name if mgr.PawnOwner is not None else None}")
        except Exception:  # noqa: BLE001
            continue
    if not st.get("nomgr_logged"):
        st["nomgr_logged"] = True
        coop_log(f"{TAG} remote Merger: no beam manager owned by {pawn.Name} ({len(owners)} manager(s): {owners[:6]})")
    return None


# A client draws a remote Jack's beams toward the end points the host replicates, which arrive in steps at the net
# update rate while his body glides on interpolation: the far end jumped (user, 2026-10-06). Each end eases toward the
# latest replicated point instead; a jump far beyond a smoothing step (a new target) is taken at once.
END_SMOOTH_RATE = 18.0          # 1/s: about 55 ms to close most of a gap
END_SNAP_DISTANCE = 1500.0      # uu: further than this, snap


def _smooth_end(st: dict, i: int, target: tuple) -> tuple:
    now = time.monotonic()
    ends = st.setdefault("ends", {})
    prev = ends.get(i)
    if prev is None or now - prev[1] > 0.25:
        ends[i] = (target, now)
        return target
    (px, py, pz), t = prev
    dx, dy, dz = target[0] - px, target[1] - py, target[2] - pz
    if dx * dx + dy * dy + dz * dz > END_SNAP_DISTANCE * END_SNAP_DISTANCE:
        ends[i] = (target, now)
        return target
    k = min(1.0, (now - t) * END_SMOOTH_RATE)
    out = (px + dx * k, py + dy * k, pz + dz * k)
    ends[i] = (out, now)
    return out


def _backup_wrist(name: str, so: UObject) -> None:
    global _wrist_steered_at
    _wrist_steered_at = time.monotonic()
    if name in _wrist_backup:
        return
    try:
        loc, rot = so.RelativeLocation, so.RelativeRotation
        _wrist_backup[name] = ((float(loc.X), float(loc.Y), float(loc.Z)), (int(rot.Pitch), int(rot.Yaw), int(rot.Roll)))
    except Exception:  # noqa: BLE001
        pass


def _restore_wrists(now: float) -> None:
    """Put the wrist sockets back once no remote beam has steered them for WRIST_RESTORE_AFTER."""
    if not _wrist_backup or now - _wrist_steered_at < WRIST_RESTORE_AFTER:
        return
    for name, (loc, rot) in list(_wrist_backup.items()):
        try:
            so = skills._body_socket(name)
            if so is not None:
                so.RelativeLocation = unrealsdk.make_struct("Vector", X=loc[0], Y=loc[1], Z=loc[2])
                so.RelativeRotation = unrealsdk.make_struct("Rotator", Pitch=rot[0], Yaw=rot[1], Roll=rot[2])
        except Exception:  # noqa: BLE001
            pass
    _wrist_backup.clear()


def _beam_census(pawn: UObject, mgr: UObject, st: dict) -> None:
    """Once per pawn while a beam is enabled: what this machine's copy of his beam manager holds. The host drew a
    joined Jack's Merger beams off to one side and the steer code never matched a beam (co-op, 2026-10-06)."""
    if st.get("census"):
        return
    try:
        rows = []
        for i, b in enumerate(mgr.MyBeams):
            core = b.CoreBeamState
            rows.append(f"[{i}] on={bool(core.bEnabled)} socket={core.SourceData.Socket} "
                        f"start {_v(b.CurrentStartPoint)} end {_v(b.CurrentEndPoint)}")
        if not any("on=True" in r for r in rows):
            return
        st["census"] = True
        try:
            ends = [_vec(e) for e in mgr.RepBeamEndPoints]
        except Exception:  # noqa: BLE001
            ends = "unreadable"
        coop_log(f"{TAG} remote Merger census {pawn.Name}: "
                 f"{len(rows)} beam(s): " + "; ".join(rows) + f" | rep ends {ends} | Merger aim sockets {sorted(WRIST_FOR_AIM_SOCKET)}")
    except Exception:  # noqa: BLE001
        st["census"] = True
        coop_log(f"{TAG} remote Merger census failed: " + traceback.format_exc().splitlines()[-1])


def _vec(x):
    """A replicated end point as (x, y, z), whatever struct it comes in."""
    for attr in ("X", "Location", "EndPoint", "Point"):
        try:
            v = getattr(x, attr)
            if attr == "X":
                return (float(x.X), float(x.Y), float(x.Z))
            return (float(v.X), float(v.Y), float(v.Z))
        except Exception:  # noqa: BLE001
            continue
    return None


def _socket_world(mesh: UObject, socket: str):
    zero = unrealsdk.make_struct("Vector", X=0, Y=0, Z=0)
    rot0 = unrealsdk.make_struct("Rotator", Pitch=0, Yaw=0, Roll=0)
    r = mesh.GetSocketWorldLocationAndRotation(InSocketName=socket, OutLocation=zero, OutRotation=rot0)
    if isinstance(r, tuple):
        for v in r:
            if hasattr(v, "X"):
                return v
    return None


def _view_ray(pc: UObject, pawn: UObject):
    """The remote player's eye and view direction: on the host his controller's rotation, on a client
    the pawn's yaw plus the replicated RemoteViewPitch (a byte, high 8 bits of the pitch)."""
    eye = pawn.GetPawnViewLocation()
    yaw = int(pawn.Rotation.Yaw)
    pitch = None
    if _net_mode(pc) != 3:
        try:
            ctrl = pawn.Controller
            if ctrl is not None:
                pitch, yaw = int(ctrl.Rotation.Pitch), int(ctrl.Rotation.Yaw)
        except Exception:  # noqa: BLE001
            pitch = None
    if pitch is None:
        try:
            rvp = int(pawn.RemoteViewPitch)
            pitch = (rvp << 8) if rvp < 128 else ((rvp - 256) << 8)
        except Exception:  # noqa: BLE001
            pitch = 0
    p, y = pitch * math.pi / 32768.0, yaw * math.pi / 32768.0
    return eye, (math.cos(p) * math.cos(y), math.cos(p) * math.sin(y), math.sin(p))


def _steer_beams(pc: UObject, pawn: UObject, st: dict) -> None:
    mgr = _manager_for(pawn, st)
    if mgr is None:
        return
    _beam_census(pawn, mgr, st)
    mesh = pawn.Mesh
    if mesh is None:
        return
    client = _net_mode(pc) == 3
    ends = None
    if client:
        try:
            ends = list(mgr.RepBeamEndPoints)
        except Exception:  # noqa: BLE001
            ends = None
    eye = ray = None
    for i, b in enumerate(mgr.MyBeams):
        try:
            core = b.CoreBeamState
            if not core.bEnabled:
                continue
            aim_name = str(core.SourceData.Socket)
            wrist = WRIST_FOR_AIM_SOCKET.get(aim_name)
            direct = False
            if wrist is None and aim_name in WRIST_SOCKETS:
                wrist, direct = aim_name, True            # the beam hangs on the wrist socket itself (a joined Jack)
            if wrist is None:
                continue                                  # not one of Merger's
            so = skills._body_socket(aim_name)
            if direct and so is not None:
                _backup_wrist(aim_name, so)
            origin = _socket_world(mesh, wrist)
            if so is None or origin is None:
                _log_once("nosocket:" + aim_name, f"remote Merger: socket {aim_name} / wrist {wrist} not found on {pawn.Name}")
                continue
            target = None
            if ends is not None and i < len(ends):
                target = _vec(ends[i])
                if target is not None and abs(target[0]) + abs(target[1]) + abs(target[2]) < 1.0:
                    target = None
                if target is not None:
                    target = _smooth_end(st, i, target)
            if target is None:
                if eye is None:
                    eye, ray = _view_ray(pc, pawn)
                ep = b.CurrentEndPoint
                d = math.sqrt((ep.X - eye.X) ** 2 + (ep.Y - eye.Y) ** 2 + (ep.Z - eye.Z) ** 2) if abs(ep.X) + abs(ep.Y) + abs(ep.Z) > 1.0 else CONVERGE_MAX
                d = max(CONVERGE_MIN, min(d, CONVERGE_MAX))
                target = (eye.X + ray[0] * d, eye.Y + ray[1] * d, eye.Z + ray[2] * d)
            tx, ty, tz = target[0] - origin.X, target[1] - origin.Y, target[2] - origin.Z
            yaw = int(round(math.atan2(ty, tx) * 32768.0 / math.pi))
            pitch = int(round(math.atan2(tz, math.sqrt(tx * tx + ty * ty)) * 32768.0 / math.pi))
            skills._place_socket_world(mesh, so, origin, pitch, yaw)
            if st["logged"] < 6:
                st["logged"] += 1
                # logged without diag for now: the host drew a joined Jack's beams off to one side (co-op, 2026-10-06)
                try:
                    view = f"pawn yaw {int(pawn.Rotation.Yaw) & 65535} ctrl " + (
                        f"pitch {int(pawn.Controller.Rotation.Pitch) & 65535} yaw {int(pawn.Controller.Rotation.Yaw) & 65535}"
                        if pawn.Controller is not None else "none") + f" rvp {int(pawn.RemoteViewPitch)}"
                except Exception:  # noqa: BLE001
                    view = "view unreadable"
                coop_log(f"{TAG} remote Merger {pawn.Name} beam[{i}] {aim_name}<-{wrist}: origin {_v(origin)} target ({target[0]:.0f},{target[1]:.0f},{target[2]:.0f})"
                         f" {'replicated end' if ends is not None else 'view ray'} | engine start {_v(b.CurrentStartPoint)} dir {_v(b.CurrentDirection)}"
                         f" | net {_net_mode(pc)} {view}")
        except Exception:  # noqa: BLE001
            _log_once("steer:fail", "remote Merger steer failed: " + traceback.format_exc().splitlines()[-1])


# --- entry ----------------------------------------------------------------------------------------------------
_coop = False
_coop_check_at = 0.0
COOP_CHECK_SECONDS = 2.0


def tick(pc: UObject) -> None:
    """Every frame from digijack's PlayerTick hook, on every instance, for whoever the local player is."""
    global _scan_next, _map_started, _last_world, _coop_check_at, _coop
    try:
        now = time.monotonic()
        # Whether anyone else is here is decided once every COOP_CHECK_SECONDS: the five property
        # reads it takes were 210 us of every frame for a player alone (doppelperf, 2026-09-25).
        # Solo play is an online session too (NetMode 2), and the PRI array holds the menu
        # stand-ins' PRIs, so the listen server's own player count is the test; a client (no
        # Game object) is always in someone's game.
        if now >= _coop_check_at:
            _coop_check_at = now + COOP_CHECK_SECONDS
            _coop = False
            if pc is not None and pc.Pawn is not None and _net_mode(pc) != 0:
                try:
                    game = pc.WorldInfo.Game
                    _coop = game is None or int(game.NumPlayers) > 1
                except Exception:  # noqa: BLE001
                    _coop = False
        if not _coop:
            return
        try:
            world = pc.WorldInfo._path_name()
        except Exception:  # noqa: BLE001
            world = None
        if world != _last_world:
            _last_world = world
            _map_started = now
            _remote.clear()
            _signal_sent.clear()
        if now >= _scan_next:
            _scan_next = now + 1.0
            live = set()
            for pawn in _remote_jacks(pc):
                key = pawn._path_name()
                live.add(key)
                characterslot.apply_eye_height(pawn)      # the host aims their shots from it
                st = _remote.setdefault(key, {"props": [], "shown": False, "mgr": None, "logged": 0})
                skilled = _merger_skilled_remote(pc, pawn)
                if skilled is not None:
                    _show_props(pawn, st, skilled)
            for key in list(_remote):
                if key not in live:
                    _remote.pop(key, None)
            _signal_tick(pc, now)
        for key, st in list(_remote.items()):
            try:
                pawn = unrealsdk.find_object("WillowPlayerPawn", key)
            except Exception:  # noqa: BLE001
                _remote.pop(key, None)
                continue
            _steer_beams(pc, pawn, st)
        _restore_wrists(now)
    except Exception:  # noqa: BLE001
        _log_once("tick:fail", "remote Jack tick failed: " + traceback.format_exc().splitlines()[-1])
