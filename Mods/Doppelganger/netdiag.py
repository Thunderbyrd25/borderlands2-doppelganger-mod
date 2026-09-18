"""
netdiag.py; a trace of the multiplayer join handshake (`doppelnet on|off`).

Retail BL2 logs nothing about networking and the SDK log is one file per install, which two
Nucleus instances share, so this hooks every script function on the game-info, access-control,
viewport, online-subsystem and player-controller classes whose name looks like part of a login,
travel or session step, and writes each call with its arguments (PRE) and result / out params
(POST) to its own file next to this module, named after the instance folder. Run `doppelnet on`
in both windows before hosting and joining, `doppelnet off` afterwards. Written 2026-09-17 for
the two-instance Nucleus Co-op test, where a client joining a Jack host bounced straight back to
the main menu with no reason shown.
"""
import os
import re
import time

import unrealsdk
from unrealsdk.commands import add_command
from unrealsdk.hooks import Type

from .dlcbundle import _GAME_ROOT

TAG = "[Doppelganger] netdiag:"
CLASS_PATTERN = re.compile(r"gameinfo|accesscontrol|viewportclient|gameinterface|onlinesubsystem|lobby|onlinegame|gamereplicationinfo"
                           r"|willowplayercontroller|willowplayerreplicationinfo|gameengine|downloadablecontent|savegamemanager", re.I)
FUNC_PATTERN = re.compile(r"login|travel|progress|connect|join|reject|kick|error|dlc|compat|version|welcome|session|mismatch|accept"
                          r"|deny|verify|auth|invite|leave|host|netmode|networkmode|seamless|receivedplayer|initgame|spawnplayer"
                          r"|canplayas|islicensed|isinstalled|required|bundle|packageid|unloadable|ready|handshake|matchstart", re.I)
SKIP_PATTERN = re.compile(r"tick|timer|replicat|getpackage", re.I)
_hooked: list[tuple[str, Type, str]] = []
# One file per game instance: the SDK imports this module through the real game folder even when a
# Nucleus instance runs from its own symlinked copy, so the copy's name comes from the working directory
# (<instance>\Binaries\Win32), and the file goes next to the real module (the copy is deleted on exit).
_instance = os.path.basename(os.path.dirname(os.path.dirname(os.getcwd()))) or os.path.basename(_GAME_ROOT)
_file = os.path.join(os.path.dirname(os.path.realpath(__file__)), f"netdiag_{_instance}.log")


def _write(line: str) -> None:
    with open(_file, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%H:%M:%S')} {line}\n")


def _short(v) -> str:
    s = str(v)
    return s if len(s) <= 700 else s[:700] + "..."


def _pre(obj, args, ret, func):
    _write(f"-> {func} on {obj} {_short(args)}")


def _post(obj, args, ret, func):
    _write(f"<- {func} ret={_short(ret)} {_short(args)}")


def _candidates():
    for fn in unrealsdk.find_all("Function"):
        cls = fn.Outer
        if cls is None or cls.Class is None or cls.Class.Name != "Class":
            continue
        name, cname = str(fn.Name), str(cls.Name)
        if not CLASS_PATTERN.search(cname) or not FUNC_PATTERN.search(name) or SKIP_PATTERN.search(name):
            continue
        yield f"{cls.Outer.Name}.{cname}:{name}"


PAWN_CLASS_PATTERN = re.compile(r"^(WillowPlayerPawn|WillowPawn|WillowPlayerPawnDataManager|WillowPlayerReplicationInfo|WillowCustomizationManager"
                                r"|CustomizationData|CustomizationData_Head|CustomizationData_Skin|WillowPlayerController)$")
PAWN_FUNC_PATTERN = re.compile(r"PostBeginPlay|PreBeginPlay|PostNetReceive|ReplicatedEvent|Destroyed|PostInitAnimTree|InitializePawnMeshes"
                               r"|BodyComposition|BodyClass|Customiz|OnDemand|PawnData|Possess|SetHidden|Relevan|Confirm|ReadyFor|ClientRestart"
                               r"|ReceivedPawn|SetPawn|NotifyPawn|LinkedOnDemand|ApplyPlayer|AllowFallback|GetDesired|PlayerPawnData|Loaded", re.I)


def _pawn_candidates():
    for fn in unrealsdk.find_all("Function"):
        cls = fn.Outer
        if cls is None or cls.Class is None or cls.Class.Name != "Class":
            continue
        name, cname = str(fn.Name), str(cls.Name)
        if not PAWN_CLASS_PATTERN.search(cname) or SKIP_PATTERN.search(name):
            continue
        if cname == "WillowPlayerPawnDataManager" or PAWN_FUNC_PATTERN.search(name):
            yield f"{cls.Outer.Name}.{cname}:{name}"


def on(candidates=None, label="join") -> None:
    if _hooked:
        unrealsdk.logging.info(f"{TAG} already on ({len(_hooked) // 2} functions); file {_file}")
        return
    for path in sorted(set(candidates if candidates is not None else _candidates())):
        for typ, cb in ((Type.PRE, _pre), (Type.POST_UNCONDITIONAL, _post)):
            ident = f"netdiag_{path}_{typ.name}"
            try:
                unrealsdk.hooks.add_hook(path, typ, ident, cb)
                _hooked.append((path, typ, ident))
            except Exception as e:  # noqa: BLE001
                unrealsdk.logging.info(f"{TAG} cannot hook {path}: {e}")
    _write(f"===== {label} trace on: {len(_hooked) // 2} functions, {os.path.basename(_GAME_ROOT)} =====")
    unrealsdk.logging.info(f"{TAG} on: {len(_hooked) // 2} functions -> {_file}")


def off() -> None:
    for path, typ, ident in _hooked:
        try:
            unrealsdk.hooks.remove_hook(path, typ, ident)
        except Exception:
            pass
    n = len(_hooked) // 2
    _hooked.clear()
    _write("===== trace off =====")
    unrealsdk.logging.info(f"{TAG} off ({n} functions)")


def _get(obj, path, default="?"):
    try:
        for part in path.split("."):
            obj = getattr(obj, part)
            if obj is None:
                return None
        return obj
    except Exception as e:  # noqa: BLE001
        return f"{default}({type(e).__name__})"


def _name(v) -> str:
    try:
        return v._path_name() if v is not None and hasattr(v, "_path_name") else str(v)
    except Exception:  # noqa: BLE001
        return str(v)


def pawns() -> None:
    """What this machine holds for every player and AI pawn of Jack's: body, customizations, PRI links."""
    lines = []
    for cls in ("WillowPlayerPawn", "WillowAIPawn"):
        for p in unrealsdk.find_all(cls):
            if p.Name.startswith("Default__"):
                continue
            body = _get(p, "BodyClass")
            if cls == "WillowAIPawn" and (body is None or "Jack" not in _name(body) and "Doppel" not in _name(body)):
                continue
            lines.append(f"{p._path_name()} role={_get(p, 'Role')}/{_get(p, 'RemoteRole')} hidden={_get(p, 'bHidden')} "
                         f"ondemand={_name(_get(p, 'LinkedOnDemandPackage'))} "
                         f"archetype={_name(_get(p, 'ObjectArchetype'))} body={_name(body)} mesh={_name(_get(p, 'Mesh.SkeletalMesh'))} "
                         f"meshhidden={_get(p, 'Mesh.HiddenGame')} head={_name(_get(p, 'HeadCustomizationData'))} skin={_name(_get(p, 'SkinCustomizationData'))}")
            pri = _get(p, "PlayerReplicationInfo")
            if pri is not None and not isinstance(pri, str):
                lines.append(f"    PRI {pri.Name}: name={_get(pri, 'PlayerName')} nameid={_name(_get(pri, 'CharacterNameIdDef'))} "
                             f"classid={_name(_get(pri, 'CharacterClassIdDef'))} class={_name(_get(pri, 'PlayerClass'))} "
                             f"remote_customs={_get(pri, 'RemoteCustomizations')}")
    for pc in unrealsdk.find_all("WillowPlayerController"):
        if not pc.Name.startswith("Default__"):
            lines.append(f"{pc._path_name()} role={_get(pc, 'Role')} pawn={_name(_get(pc, 'Pawn'))} netmode={_get(pc, 'WorldInfo.NetMode')}")
            for prop in _props(pc.Class, "OnDemand"):
                lines.append(f"    {prop} = {_short(_get(pc, prop))}")
    for mgr in unrealsdk.find_all("WillowPlayerPawnDataManager"):
        if not mgr.Name.startswith("Default__"):
            for prop in _props(mgr.Class, ""):
                lines.append(f"{mgr.Name}.{prop} = {_short(_get(mgr, prop))}")
    for line in lines:
        unrealsdk.logging.info(f"{TAG} {line}")
        _write(line)


def _props(cls, substring: str) -> list:
    """Property names of a class (and its parents) containing `substring`."""
    out = []
    c = cls
    while c is not None and not isinstance(c, str):
        try:
            for prop in c._properties():
                if substring.lower() in str(prop.Name).lower():
                    out.append(str(prop.Name))
        except Exception:  # noqa: BLE001
            pass
        c = _get(c, "SuperField")
    return out


def replicated(class_name: str) -> None:
    """The replicated (CPF_Net) properties of a class, to know what a client can ever receive."""
    try:
        cls = unrealsdk.find_class(class_name)
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.info(f"{TAG} {class_name}: {e}")
        return
    out = []
    c = cls
    while c is not None:
        try:
            for prop in c._properties():
                if int(prop.PropertyFlags) & 0x20:
                    out.append(f"{c.Name}.{prop.Name}")
        except Exception as e:  # noqa: BLE001
            out.append(f"{c.Name}: {e}")
        c = _get(c, "SuperField")
        if isinstance(c, str):
            break
    unrealsdk.logging.info(f"{TAG} {class_name} replicated: {out}")
    _write(f"{class_name} replicated: {out}")


NET_PROBES = ("GD_Tulip_Mechro_Streaming.Pawn_Mechromancer", "GD_Tulip_Mechro_Streaming.BodyClass_Mechromancer", "Tulip_Char_Mechromancer.Mesh.Skel_MechromancerBody",
              "GD_Doppelganger_Streaming.Pawn_Mechromancer", "GD_Doppelganger_Streaming.BodyClass_Mechromancer", "Quince_Char_Doppelganger.Mesh.Skel_Doppelganger_Body",
              "GD_Quince_JackClone.Pawn.Pawn_DigiJack", "GD_Quince_JackClone.Body.BodyClass_DigiJack", "GD_Doppelganger_Skills.Action.Cooldown_DeathTrap",
              "GD_Doppelganger_Package.PlayerNameId_Doppelganger", "GD_Doppelganger_Package.Doppelganger", "GD_DefaultCustoms_Doppelganger.Doppel.Head_Default",
              "GD_AllCustoms_Doppelganger.Doppel.Head_Jack003", "GD_Doppelganger_Items.ClassMods.ClassMod_Doppelganger_Accountant")


def net_index(paths) -> None:
    """UObject.NetIndex (offset 36 in Willow's UObject) of a few objects: -1 means the package map can
    never send them. The SDK has no accessor, so it is read straight from the object's memory."""
    import ctypes
    for path in paths:
        try:
            obj = unrealsdk.find_object("Object", path)
        except Exception:  # noqa: BLE001
            line = f"{path}: not found"
        else:
            try:
                addr = obj._get_address()
                ni = ctypes.c_int32.from_address(addr + 36).value
                line = f"{path}: NetIndex={ni} outermost={_name(_get(obj, 'Outer'))}"
                o = obj
                while _get(o, "Outer") is not None and not isinstance(_get(o, "Outer"), str):
                    o = o.Outer
                line += f" top={o.Name}"
            except Exception as e:  # noqa: BLE001
                line = f"{path}: {e!r}"
        unrealsdk.logging.info(f"{TAG} {line}")
        _write(line)


def _command(line: str, cmd_len: int) -> None:
    arg = line[cmd_len:].strip()
    if arg.lower() == "on":
        on()
    elif arg.lower() == "pawntrace":
        on(list(_pawn_candidates()), "pawn")
    elif arg.lower() == "off":
        off()
    elif arg.lower() == "pawns":
        pawns()
    elif arg.lower().startswith("rep "):
        replicated(arg[4:].strip())
    elif arg.lower().startswith("net"):
        net_index(arg.split()[1:] or NET_PROBES)
    else:
        unrealsdk.logging.info(f"{TAG} doppelnet on|pawntrace|off|pawns|rep <Class>|net [paths] ({'on' if _hooked else 'off'}, file {_file})")


add_command("doppelnet", _command)
