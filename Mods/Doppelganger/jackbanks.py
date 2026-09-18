"""
Keep Jack's Wwise banks bound to his AkEvents.

A seek-free package's banks (<file>_SFX from Audio_Banks_<dlc>.pck, <file>_Voice
from <language>/Audio_Banks_<dlc>.pck) are loaded by the engine when IT loads
the package as the player's pawn data; not when the SDK loads it at import.
Measured 2026-09-12: no bank objects exist after the import-time load; the
engine creates Transient.GD_Doppelganger_Streaming_SF_SFX / _Voice at the
character load (~20 s after our DLC bundle is installed, even when the menu is
clicked through as fast as possible) and, at the same time, sets
AkEvent.RequiredBank on the package's events to those bank objects. Since the
pck files in DLC/Doppelganger/Compat/Audio are mapped by then, the banks load
and Jack is audible.

RequiredBank is the engine's own late binding (the bank an event needs, loaded
when the event is posted), so this module keeps it in place as a safety net:
after the install, at every skill start, and right before each PlayAkEvent the
mod issues, every AkEvent whose Wwise id is defined in Jack's banks gets
RequiredBank set to the engine's bank object if it is not already. Which events
belong to which bank is read from the shipped pck files themselves (HIRC Event
objects), so nothing else has to be kept in sync. `doppelbankfix [status|bind]`
reports / repeats it from the console.
"""
import os
import traceback

import unrealsdk
from unrealsdk.commands import add_command

from . import dlcbundle
from .wwise_bank_tool import Bank, Pck, fnv1_32

BANK_BASE = "GD_Doppelganger_Streaming_SF"  # engine-made AkBank objects: Transient.<file>_SFX / _Voice (the file is the _SF one)
_LOG = "[Doppelganger] banks:"

_event_kind: dict[int, str] | None = None   # Wwise event id -> "SFX" | "Voice"


def _pck(lang_dir: str = "") -> str:
    return os.path.join(dlcbundle.COMPAT_DIR, "Audio", lang_dir, f"Audio_Banks_{dlcbundle.DLC_NAME}.pck")


def event_kinds() -> dict[int, str]:
    """Every Wwise event id defined in Jack's SFX / Voice banks, from the shipped pck files."""
    global _event_kind
    if _event_kind is None:
        kinds: dict[int, str] = {}
        for lang_dir, suffix in (("", "SFX"), ("English(US)", "Voice")):
            path = _pck(lang_dir)
            if not os.path.isfile(path):
                continue
            try:
                with open(path, "rb") as f:
                    bank = Bank(Pck(f.read()).bank(fnv1_32(f"{BANK_BASE}_{suffix}")))
                for kind, oid, _ in bank.objects:
                    if kind == 4:       # HIRC Event
                        kinds[oid] = suffix
            except Exception:
                unrealsdk.logging.error(f"{_LOG} could not read {path}: " + traceback.format_exc())
        _event_kind = kinds
        n_sfx = sum(v == "SFX" for v in kinds.values())
        unrealsdk.logging.info(f"{_LOG} {n_sfx} SFX + {len(kinds) - n_sfx} Voice event ids in the shipped banks")
    return _event_kind


def bank_object(suffix: str):
    """The engine's AkBank object for Jack's <suffix> bank, or None before the character has loaded."""
    try:
        return unrealsdk.find_object("AkBank", f"Transient.{BANK_BASE}_{suffix}")
    except Exception:
        return None


_jack_event_paths: list[str] | None = None   # Jack's AkEvents as found by the last full sweep (the cheap re-bind path)


def bind(quiet: bool = False, full: bool = False) -> dict:
    """
    Point every Jack AkEvent's RequiredBank at its bank. Safe to repeat
    (reloaded events pick it up). A full sweep walks every AkEvent in memory
    (thousands; ~50 ms, measured 2026-09-13 as the bulk of the cast-time
    hitch) and remembers Jack's by path; later calls re-resolve just those
    paths (~100 lookups) unless `full` is asked for.
    """
    global _jack_event_paths
    kinds = event_kinds()
    counts = {"SFX": 0, "Voice": 0, "kept": 0, "no bank": 0}
    if not kinds:
        return counts
    banks = {suffix: bank_object(suffix) for suffix in ("SFX", "Voice")}
    sweep = full or _jack_event_paths is None
    if sweep:
        events = unrealsdk.find_all("AkEvent")
    else:
        events = []
        for path in _jack_event_paths:
            try:
                ev = unrealsdk.find_object("AkEvent", path)
            except Exception:
                ev = None
            if ev is not None:
                events.append(ev)
    found: list[str] = []
    for ev in events:
        try:
            kind = kinds.get(int(ev.ShortId) & 0xFFFFFFFF)
            if kind is None:
                continue
            found.append(ev._path_name())
            bank = banks[kind]
            if bank is None:
                counts["no bank"] += 1
                continue
            current = ev.RequiredBank
            if current is not None and current._path_name() == bank._path_name():
                counts["kept"] += 1
                continue
            ev.RequiredBank = bank
            counts[kind] += 1
        except Exception:
            unrealsdk.logging.error(f"{_LOG} binding failed: " + traceback.format_exc())
    if sweep:
        _jack_event_paths = found
    # quiet callers (skill start) still get one line whenever something was actually (re)bound
    if not quiet or counts["SFX"] or counts["Voice"]:
        names = [b._path_name() if b is not None else None for b in banks.values()]
        unrealsdk.logging.info(f"{_LOG} {counts} (banks {names})")
    return counts


def ensure(event) -> None:
    """One event, right before it is posted (covers events reloaded after the last sweep)."""
    try:
        kind = event_kinds().get(int(event.ShortId) & 0xFFFFFFFF)
        if kind is None:
            return
        bank = bank_object(kind)
        if bank is not None and (event.RequiredBank is None or event.RequiredBank._path_name() != bank._path_name()):
            event.RequiredBank = bank
    except Exception:
        pass


def status() -> None:
    log = unrealsdk.logging.info
    log(f"{_LOG} pck present: {os.path.isfile(_pck())} / voice {os.path.isfile(_pck('English(US)'))}; bundle installed: {dlcbundle._installed}")
    try:
        for b in unrealsdk.find_all("AkBank"):
            if "Doppelganger" in b._path_name():
                log(f"   {b._path_name()} ShortId={int(b.ShortId) & 0xFFFFFFFF} AutoLoad={b.AutoLoad} NumAsyncLoaders={b.NumAsyncLoaders}")
    except Exception as e:  # noqa: BLE001
        log(f"{_LOG} AkBank scan failed {e!r}")
    kinds = event_kinds()
    per_bank: dict[str, int] = {}
    loaded = 0
    for ev in unrealsdk.find_all("AkEvent"):
        try:
            if kinds.get(int(ev.ShortId) & 0xFFFFFFFF) is None:
                continue
            loaded += 1
            rb = ev.RequiredBank
            key = rb._path_name() if rb is not None else "None"
            per_bank[key] = per_bank.get(key, 0) + 1
        except Exception:
            pass
    log(f"{_LOG} {loaded} of Jack's {len(kinds)} events are loaded; RequiredBank: {per_bank}")
    mgr = dlcbundle._live("WillowDownloadableContentManager")
    if mgr is not None:
        for audio in (f"Audio_Banks_{dlcbundle.DLC_NAME}", f"Audio_Streaming_{dlcbundle.DLC_NAME}", "Audio_Banks_tulip"):
            try:
                log(f"{_LOG} GetDLCAudioPackageBasePath({audio!r}) -> {mgr.GetDLCAudioPackageBasePath(AudioPackageFile=audio, Path='')}")
            except Exception as e:  # noqa: BLE001
                log(f"{_LOG} GetDLCAudioPackageBasePath({audio!r}) raised {e!r}")


def _command(line: str, cmd_len: int) -> None:
    """`doppelbankfix [status|bind]`; report Jack's bank binding, or redo it first."""
    arg = line[cmd_len:].strip().lower() or "status"
    if arg == "bind":
        bind(full=True)
    elif arg != "status":
        unrealsdk.logging.info(f"{_LOG} usage: doppelbankfix [status|bind]")
    status()


add_command("doppelbankfix", _command)
dlcbundle.on_installed(bind)
