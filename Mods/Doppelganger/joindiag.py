"""
Co-op join diagnostics (2026-10-06, dev-only; joindiag.py - netdiag.py is the older `doppelnet` handshake trace). Two copies of the game on one PC (bl2-mod-profiles: run a profile's
launcher twice) see each other in LAN Find Game, but the join failed, and the SDK log recorded nothing about it.
These hooks log every step of a join the game's script takes part in, on both copies:

    host:    GameInfo.PreLogin / AccessControl.PreLogin (where a joiner is refused, with the error text),
             PostLogin, NotifyPendingConnectionLost
    joiner:  the LAN browser's OnJoinMatchComplete, OnJoinGameComplete, the server connection open / close,
             progress messages, NotifyConnectionError, and the kicks (ClientWasKicked, ClientHandleKicked,
             ClientHandleKickedForNotHavingDlc)

What it found first: "Downloading package 'Ake_TulipCopy_Mechromancer' failed" - packages missing from our GuidCache
(fixed: GUIDs stamped, cache rebuilt; build_release now checks).

Written to their own file, a line at a time with open/append/close (Plugins/doppel_net.log; doppel_net.2.log for a
second copy): the SDK log is buffered, BL2 does not flush it at exit, and the joining copy's side of the first test
was lost that way. Also echoed to the SDK log.
"""
import os
import time

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

TAG = "[Doppelganger] net:"
_INSTANCE = os.environ.get("BL2_INSTANCE", "").strip()
NET_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "Binaries", "Win32", "Plugins",
                       f"doppel_net{'.' + _INSTANCE if _INSTANCE and _INSTANCE != '1' else ''}.log")


def _write(line: str) -> None:
    unrealsdk.logging.info(line)
    try:
        with open(NET_LOG, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%H:%M:%S ") + line + chr(10))
    except OSError:
        pass


_write(f"{TAG} ---- session start (instance {_INSTANCE or 1}) ----")

# (function, PRE or POST, the parameters read). Only the named PARAMETERS are read, never anything else: a PRE hook's
# argument struct also holds the function's LOCALS, uninitialised before the body runs, and reading PostLogin's local
# string 'Address' crashed the host the moment a player joined (2026-10-06). Earlier, dumping every argument crashed
# both copies the same way. Login is left out (its arguments crashed the joiner); PostLogin says a join got through.
WATCH = (
    ("Engine.GameInfo:PreLogin", Type.POST, ("Options", "Address", "ErrorMessage")),
    ("Engine.AccessControl:PreLogin", Type.POST, ("Options", "Address", "OutError")),
    ("WillowGame.WillowCoopGameInfo:PostLogin", Type.PRE, ()),
    ("Engine.GameInfo:NotifyPendingConnectionLost", Type.PRE, ()),
    ("WillowGame.LANServerBrowserGFxMovie:OnJoinMatchComplete", Type.PRE, ("SessionName", "bWasSuccessful")),
    ("WillowGame.FrontendGFxMovie:OnJoinMatchComplete", Type.PRE, ("SessionName", "bWasSuccessful")),
    ("WillowGame.WillowPlayerController:OnJoinGameComplete", Type.PRE, ("SessionName", "bWasSuccessful")),
    ("Engine.LocalPlayer:NotifyServerConnectionOpen", Type.PRE, ()),
    ("Engine.LocalPlayer:NotifyServerConnectionClose", Type.PRE, ()),
    ("Engine.GameViewportClient:SetProgressMessage", Type.PRE, ("Message", "Title")),
    ("Engine.PlayerController:ClientSetProgressMessage", Type.PRE, ()),
    ("WillowGame.WillowGameViewportClient:NotifyConnectionError", Type.PRE, ("Message", "Title")),
    ("Engine.GameViewportClient:NotifyConnectionError", Type.PRE, ("Message", "Title")),
    ("WillowGame.WillowPlayerController:ClientWasKicked", Type.PRE, ()),
    ("WillowGame.WillowPlayerController:ClientHandleKicked", Type.PRE, ()),
    ("WillowGame.WillowPlayerController:ClientHandleKickedForNotHavingDlc", Type.PRE, ()),
    ("WillowGame.WillowAccessControl:ForceKickPlayer", Type.PRE, ("KickReason",)),
)


def _make(func_path: str, when, params: tuple):
    short = func_path.split(":")[-1]
    owner = func_path.split(".")[-1].split(":")[0]

    def callback(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
        bits = []
        for name in params:
            try:
                v = getattr(args, name)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(v, (str, int, float, bool)):
                text = repr(v)
                bits.append(f"{name}={text if len(text) <= 300 else text[:300] + '...'}")
        _write(f"{TAG} {owner}.{short}({', '.join(bits)})")

    return hook(func_path, when, hook_identifier=f"doppel_joindiag_{owner}_{short}")(callback)


ALL_HOOKS = tuple(_make(path, when, params) for path, when, params in WATCH)
