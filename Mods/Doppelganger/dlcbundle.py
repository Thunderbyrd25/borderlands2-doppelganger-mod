"""
Our own DLC bundle: DLC/Doppelganger/Compat instead of files dropped into
DLC/Tulip and WillowGame/CookedPCConsole.

How BL2 mounts DLC content (measured, not read from any other mod's code): the
enumerator's native scan fills DownloadableContentEnumerator's bundle arrays
with one OnlineContent-derived struct per DLC folder (NameInfo{ContentName,
CookedVersionID, EngineVersion}, ContentPath = "../../DLC/<Folder>\\Compat",
ContentPackages = the .upk files, ContentFiles = the .pck/.tfc/ini/contver.bin
files), then InstallAllDLC hands every entry to DownloadableContentManager.
Installing an entry is what registers the Content folder on the package search
path and maps the Audio_*_<name>.pck files for Wwise. A folder the scan does not
know about can be described by hand and either appended before InstallAllDLC
runs or handed straight to DownloadableContentManager.InstallNamedDLC.

The version stamps the engine checks (EngineVersion + cooked GUID) are the ones
install_dlc.py wrote into our contver.bin, copied from Tulip's.

The files are put in place by install_dlc.py; this module only registers them.
"""
import os
import struct
import traceback

import time
import unrealsdk
from mods_base import hook
from unrealsdk.commands import add_command
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import diag
from .wwise_bank_tool import Bank, Pck, fnv1_32

DLC_NAME = "doppelganger"
DLC_FOLDER = "Doppelganger"
FRIENDLY_NAME = "Doppelganger"
DLC_REL = f"../../DLC/{DLC_FOLDER}"   # the engine's own spelling: relative to Binaries/Win32, backslashes below

# No packages in the bundle: ours are resident long before any install happens
# (loaded at import for the roster registration; see install_dlc.py for where
# they live), and an install that lists resident packages links them a second
# time; "Linker object Package ... mislinked!" and a crash. The bundle only
# maps the audio pck files and the TFC.
CONTENT_PACKAGES = ()
CONTENT_FILES = (
    "Audio\\Audio_Banks_doppelganger.pck",
    "Audio\\Audio_Streaming_doppelganger.pck",
    "Audio\\English(US)\\Audio_Banks_doppelganger.pck",
    "Audio\\English(US)\\Audio_Streaming_doppelganger.pck",
    "Textures\\CharTextures_doppelganger.tfc",
    "Config\\WillowDlc.ini",
    "contver.bin",
)

_GAME_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
COMPAT_DIR = os.path.join(_GAME_ROOT, "DLC", DLC_FOLDER, "Compat")


def content_files() -> list:
    """CONTENT_FILES plus the voice pair in every other language folder assets.py mirrored it into
    (the engine takes the _Voice bank from the folder of the game's language, so a French game
    needs Audio\\French(France)\\... listed, as a real DLC lists every language it ships)."""
    files = list(CONTENT_FILES)
    audio = os.path.join(COMPAT_DIR, "Audio")
    try:
        langs = sorted(d for d in os.listdir(audio) if d != "English(US)" and os.path.isdir(os.path.join(audio, d)))
    except OSError:
        langs = []
    pair = ("Audio_Banks_doppelganger.pck", "Audio_Streaming_doppelganger.pck")
    for lang in langs:
        if all(os.path.isfile(os.path.join(audio, lang, f)) for f in pair):
            files += [f"Audio\\{lang}\\{f}" for f in pair]
    return files + localization_files()


# Localization files the engine reads through the bundle: the echo lines' subtitles (Ake_Quince_VOBD, looked up
# by the Wwise sound's name when the line plays) and the speaker name (GD_Quince_Dialog_Player / _DialogName).
# The native scan lists everything in the folder, but the bundle we install in its place listed only the audio,
# so the files were on disk and the game never read them (players: Inspire's lines have no subtitles, 2026-09-29).
# Our WillowGame.int stays out: customs.py names the usage class at runtime.
LOCALIZATION_PACKAGES = ("Ake_Quince_VOBD", "GD_Quince_Dialog_Player", "GD_Quince_DialogName")   # storylines.py adds its own


def localization_files() -> list:
    out = []
    loc = os.path.join(COMPAT_DIR, "Localization")
    try:
        langs = sorted(d for d in os.listdir(loc) if os.path.isdir(os.path.join(loc, d)))
    except OSError:
        return out
    for lang in langs:
        for f in sorted(os.listdir(os.path.join(loc, lang))):
            if os.path.splitext(f)[0] in LOCALIZATION_PACKAGES:
                out.append(f"Localization\\{lang}\\{f}")
    return out


CONTENT_DIR = os.path.join(COMPAT_DIR, "Content")
TULIP_CONTENT_DIR = os.path.join(_GAME_ROOT, "DLC", "Tulip", "Compat", "Content")   # where the packages actually live (install_dlc.py)

# Our packages must not load before the bundle is installed: a seek-free
# package fetches its Wwise banks (<file>_SFX / _Voice) as it loads, from the
# pck files mapped at that moment. Real DLC is installed by the engine during
# its own startup; compatibility folders like ours only by a later pass, so the
# mapping has to be done by the mod first (install_now) and everything of ours
# loaded after it.
# The streaming file is a seek-free package (GD_Doppelganger_Streaming_SF.upk since 2026-09-17): the engine
# makes its Wwise bank objects (<file>_SFX / _Voice) when the file loads, and a bank made before the
# install is empty for the session. Its load waits for the install; the roster comes from the UI package
# (cooked, no banks) so registration at import no longer needs it.
DEFER_LOADS_UNTIL_INSTALL = True
BANKED_PACKAGES = ("GD_Doppelganger_Streaming",)      # bare names (with or without _SF) whose load waits for the install

_registered_via = None       # how our entry got in ("enumerator", "manager") once it has
_installed = False           # the engine has actually installed the bundle (pck files mapped, content path known)
_callbacks = []              # run once the bundle is installed
_LOG = "[Doppelganger] dlc:"


# what the bundle itself maps; only these have to be finished before it is installed
BUNDLE_TARGETS = tuple("DLC/Doppelganger/Compat/" + f.replace(chr(92), "/") for f in CONTENT_FILES)


def installed_on_disk() -> bool:
    """Our DLC folder is complete: the audio pack is there, nothing the bundle maps is still being
    written, and no restart is pending.

    It used to wait for the whole asset build. An update that changed any background file therefore
    pushed the install past the engine's own InstallAllDLC, and the late InstallNamedDLC route does
    not register the Content folder for by-name loads: the engine's own load of a head package then
    failed with "I/O failure operating on 'CD_Doppelganger_Head_Default_SF'" (user, 2026-09-22)."""
    from . import assets
    if assets.restart_needed:
        return False
    if not os.path.isfile(os.path.join(COMPAT_DIR, "Audio", "Audio_Banks_doppelganger.pck")):
        return False
    return not assets.rebuilding_any(BUNDLE_TARGETS)


def ready() -> bool:
    """
    Whether our packages may be loaded now. A seek-free package pulls in its
    Wwise banks (<file>_SFX / _Voice) as it loads; if that happens before the
    bundle is installed the pck holding them is not mapped yet, the AkBank
    objects exist but stay empty, and every Jack sound is silent for the
    session. So while the folder exists, wait for the install.
    """
    if not DEFER_LOADS_UNTIL_INSTALL:
        return True
    from . import assets
    if assets.busy():
        return False                      # the files are still being built
    if assets.restart_needed:
        return False                      # files the engine has not seen: no install this launch, so no loads either
    return _installed or not installed_on_disk()


def on_installed(callback) -> None:
    _callbacks.append(callback)
    if _installed:
        callback()


def _fire_installed(where: str) -> None:
    global _installed
    if _installed:
        return
    _installed = True
    unrealsdk.logging.info(f"{_LOG} bundle installed ({where}); running {len(_callbacks)} deferred loader(s)")
    for cb in list(_callbacks):
        try:
            cb()
        except Exception:
            unrealsdk.logging.error(f"{_LOG} deferred loader failed: " + traceback.format_exc())
    # Jack's banks sit in the pck files this install just mapped; the bank half of this module (an
    # on_installed callback above) binds them to his AkEvents via RequiredBank.
    _subtitle_probe()


def _subtitle_probe() -> None:
    """One line saying whether the engine now finds an echo line's subtitle (Localize reads the same files)."""
    try:
        cdo = unrealsdk.find_class("Object").ClassDefaultObject
        text = cdo.Localize("Dlc_Quince_VOBD_Doppelganger_GEN_Start_Inspiration_01", "Subtitles[0]", "Ake_Quince_VOBD")
        unrealsdk.logging.info(f"{_LOG} subtitles: {len(localization_files())} localization file(s) in the bundle; "
                               f"Localize(Start_Inspiration_01) -> {str(text)[:80]!r}")
    except Exception:  # noqa: BLE001
        unrealsdk.logging.info(f"{_LOG} subtitles: probe failed: " + traceback.format_exc().splitlines()[-1])


def package_file(name: str) -> str | None:
    """Absolute path of one of our packages by bare name (with or without the _SF suffix), in our folder
    or Tulip's (install_dlc.py keeps the by-name packages there)."""
    for folder in (CONTENT_DIR, TULIP_CONTENT_DIR, os.path.join(_GAME_ROOT, "WillowGame", "CookedPCConsole")):   # the UI package lives with the cooked files
        for candidate in (f"{name}.upk", f"{name}_SF.upk"):
            path = os.path.join(folder, candidate)
            if os.path.isfile(path) and os.path.basename(path).startswith(("GD_Doppelganger_", "Doppelganger_", "CD_Doppelganger_")):
                return path
    return None


def load_package(name: str):
    """
    unrealsdk.load_package by name, falling back to our file's full path when
    the name is not on the engine's search path (bundle not installed yet, or
    the engine never registered our Content folder). Non-Doppelganger names
    behave exactly like unrealsdk.load_package.
    """
    path = package_file(name)
    if (name[:-3] if name.endswith("_SF") else name) in BANKED_PACKAGES and not ready():
        raise ValueError(f"{name}: deferred until the Doppelganger bundle is installed (its Wwise banks would load empty)")
    # The engine's own loader opens cooked character packages as <name>_SF.upk (the streaming file is
    # GD_Doppelganger_Streaming_SF.upk since 2026-09-17, so clients' pawn data manager can load it),
    # so a bare name is tried both ways before the path fallback.
    for attempt in (name, name + "_SF") if not name.endswith("_SF") else (name,):
        try:
            pkg = unrealsdk.load_package(attempt)
        except Exception:
            if path is None:
                raise
            pkg = None
        if pkg is not None:
            return pkg
    if path is None:
        return None
    pkg = unrealsdk.load_package(path)
    unrealsdk.logging.info(f"{_LOG} loaded {name} by path ({path}) -> {pkg}")
    return pkg


# ---------------------------------------------------------------- the bundle
def _version_stamps():
    """(EngineVersion, (A, B, C, D)) from our contver.bin: FString name, u32 engine version, Guid."""
    data = open(os.path.join(COMPAT_DIR, "contver.bin"), "rb").read()
    n = struct.unpack_from("<i", data, 0)[0]
    engine, a, b, c, d = struct.unpack_from("<Iiiii", data, 4 + n)
    return engine, (a, b, c, d)


def _bundle_struct_type():
    """The struct InstallNamedDLC takes (its parameter's type); no need to know its name."""
    fn = unrealsdk.find_object("Function", "Engine.DownloadableContentManager:InstallNamedDLC")
    for prop in fn._properties():
        if str(prop.Name) == "NamedDLCBundle":
            return prop.Struct
    raise RuntimeError("InstallNamedDLC has no NamedDLCBundle parameter?")


def _new_bundle_struct() -> WrappedStruct:
    st = _bundle_struct_type()
    try:
        return unrealsdk.make_struct(st._path_name(), True)
    except Exception:
        return unrealsdk.make_struct(str(st.Name))


def make_bundle(template: WrappedStruct | None = None, with_packages: bool = False) -> WrappedStruct:
    """
    with_packages=False leaves ContentPackages empty on purpose: our packages are
    already resident by the time any install happens (loaded by full path at
    import, for the roster registration), and an install that lists them makes
    the engine link them again under the DLC path; "Linker object Package ...
    mislinked!" and a crash on the legal screen. The install still maps the
    audio pcks / TFC (ContentFiles) and registers the Content folder (ContentPath).
    """
    bundle = _new_bundle_struct()
    if template is not None:
        engine = template.NameInfo.EngineVersion
        guid = tuple(getattr(template.NameInfo.CookedVersionID, f) for f in ("A", "B", "C", "D"))
    else:
        engine, guid = _version_stamps()
    bundle.NameInfo.ContentName = DLC_NAME
    bundle.NameInfo.EngineVersion = engine
    for field, value in zip(("A", "B", "C", "D"), guid):
        setattr(bundle.NameInfo.CookedVersionID, field, value)
    if template is not None:
        for field in ("NamedContentType", "ContentType", "UserIndex", "DeviceID", "LicenseMask"):
            try:
                setattr(bundle, field, getattr(template, field))
            except Exception:
                pass
    try:
        unrealsdk.logging.info(f"{_LOG} bundle template LicenseMask={int(bundle.LicenseMask)} -> 1")
    except Exception:
        pass
    bundle.LicenseMask = 1          # the licence bit our content definitions ask for (LicenseMask=1, ini LicSet=1);
                                    # the native scan's entry carried whatever Steam said about an app it does not know
    bundle.bIsCorrupt = False
    bundle.FriendlyName = FRIENDLY_NAME
    bundle.Filename = ""
    bundle.ContentPath = f"{DLC_REL}\\Compat"
    bundle.ContentPackages = [f"{DLC_REL}\\Compat\\Content\\{f}" for f in CONTENT_PACKAGES] if with_packages else []
    bundle.ContentFiles = [f"{DLC_REL}\\Compat\\{f}" for f in content_files()]
    bundle.CachedAppIdInfo = []
    bundle.TOCInfo.TOC = ""
    bundle.TOCInfo.RootPath = ""
    bundle.TOCInfo.Path = ""
    return bundle


def _find_named(bundles, name: str):
    for b in bundles:
        try:
            if str(b.NameInfo.ContentName).lower() == name:
                return b
        except Exception:
            pass
    return None


def _live(cls: str):
    for o in unrealsdk.find_all(cls):
        if "Default__" not in o._path_name():
            return o
    return None


def register_with(enumerator: UObject) -> bool:
    """Before the enumerator installs everything: make sure our entry is in its compatibility list."""
    global _registered_via
    if not installed_on_disk():
        return False
    try:
        bundles = list(enumerator.NamedDLCCompatibilityBundles)
        ours = _find_named(bundles, DLC_NAME)
        if _installed:
            # already handed to the manager at mod init; the native scan's own
            # (corrupt-flagged) entry for the folder must not install it twice
            if ours is not None:
                enumerator.NamedDLCCompatibilityBundles = [b for b in bundles if b is not ours]
                unrealsdk.logging.info(f"{_LOG} dropped the native scan's entry for our folder (already installed at init)")
            return True
        if ours is not None:
            try:
                pk, fl = [str(x) for x in ours.ContentPackages], [str(x) for x in ours.ContentFiles]
                unrealsdk.logging.info(f"{_LOG} native scan entry: corrupt={bool(ours.bIsCorrupt)} path={str(ours.ContentPath)!r} "
                                       f"packages={len(pk)} files={len(fl)} {fl}")
            except Exception:
                pass
            # the scan's entry may be a partial description (it did flag the folder
            # corrupt); swap in ours, complete by construction, keeping its stamps
            replacement = make_bundle(ours)
            enumerator.NamedDLCCompatibilityBundles = [replacement if b is ours else b for b in bundles]
            _registered_via = "enumerator (native scan entry replaced)"
            unrealsdk.logging.info(f"{_LOG} replaced the native scan's entry for our folder with the full bundle")
            return True
        bundles.append(make_bundle(_find_named(bundles, "tulip")))
        enumerator.NamedDLCCompatibilityBundles = bundles
        _registered_via = "enumerator"
        unrealsdk.logging.info(f"{_LOG} appended '{DLC_NAME}' to {enumerator} ({len(bundles)} compatibility bundles) before InstallAllDLC")
        return True
    except Exception:
        unrealsdk.logging.error(f"{_LOG} registration failed: " + traceback.format_exc())
        return False


def install_now() -> bool:
    """Late path: enumeration already happened; hand our bundle straight to the manager."""
    global _registered_via
    if not installed_on_disk():
        unrealsdk.logging.warning(f"{_LOG} {COMPAT_DIR} is not there; run install_dlc.py first")
        return False
    manager = _live("WillowDownloadableContentManager") or _live("DownloadableContentManager")
    if manager is None:
        unrealsdk.logging.warning(f"{_LOG} no DownloadableContentManager yet; cannot install now")
        return False
    try:
        enumerator = _live("DownloadableContentEnumerator") or _live("DevelopmentDownloadableContentEnumerator")
        template = None
        if enumerator is not None:
            template = _find_named(list(enumerator.NamedDLCCompatibilityBundles), "tulip")
        bundle = make_bundle(template)
        result = manager.InstallNamedDLC(NamedDLCBundle=bundle)
        _registered_via = "manager"
        unrealsdk.logging.info(f"{_LOG} InstallNamedDLC('{DLC_NAME}') -> {result}")
        _fire_installed("InstallNamedDLC")
        return True
    except Exception:
        unrealsdk.logging.error(f"{_LOG} InstallNamedDLC failed: " + traceback.format_exc())
        return False


def ensure_installed(where: str) -> None:
    if _registered_via is None and installed_on_disk():
        unrealsdk.logging.info(f"{_LOG} not registered yet at {where}; installing through the manager")
        install_now()


# hooks (listed in __init__'s build_mod; hooks in submodules are not discovered on their own)
@hook("Engine.DownloadableContentEnumerator:InstallAllDLC", Type.PRE)
def _on_install_all(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("dlcbundle._on_install_all")
    register_with(obj)


@hook("WillowGame.DevelopmentDownloadableContentEnumerator:InstallAllDLC", Type.PRE)
def _on_install_all_dev(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("dlcbundle._on_install_all_dev")
    register_with(obj)


# DIAGNOSTIC (2026-09-15 main-menu freeze after the compat install): every unreal call from the
# install until the deadline goes to Binaries/Win32/Plugins/unrealsdk.calls.tsv (see skilltrace).
# unrealsdk.log is buffered and loses its tail on a hard kill; the tsv's tail survives.
CALLS_TRACE_SECONDS = 0.0            # 0 = off
_calls_trace_until = 0.0


def _calls_trace_start(seconds: float | None = None) -> None:
    global _calls_trace_until
    if (seconds or CALLS_TRACE_SECONDS) <= 0:
        return
    try:
        unrealsdk.hooks.log_all_calls(True)
        _calls_trace_until = time.monotonic() + (seconds or CALLS_TRACE_SECONDS)
        unrealsdk.logging.info(f"{_LOG} calls trace armed for {(seconds or CALLS_TRACE_SECONDS):.0f}s (unrealsdk.calls.tsv)")
    except Exception as e:
        unrealsdk.logging.info(f"{_LOG} log_all_calls unavailable: {e}")


def calls_trace_tick() -> None:
    """From the player tick: switch the trace off at the deadline."""
    global _calls_trace_until
    if _calls_trace_until and time.monotonic() >= _calls_trace_until:
        _calls_trace_until = 0.0
        try:
            unrealsdk.hooks.log_all_calls(False)
        except Exception:
            pass
        unrealsdk.logging.info(f"{_LOG} calls trace stopped")


@hook("Engine.DownloadableContentEnumerator:InstallAllDLC", Type.POST)
def _after_install_all(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("dlcbundle._after_install_all")
    if _registered_via is not None:
        _fire_installed("InstallAllDLC")
    _calls_trace_start()


@hook("WillowGame.DevelopmentDownloadableContentEnumerator:InstallAllDLC", Type.POST)
def _after_install_all_dev(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("dlcbundle._after_install_all_dev")
    if _registered_via is not None:
        _fire_installed("InstallAllDLC (dev)")


@hook("WillowGame.FrontendGFxMovie:Start", Type.PRE)
def _on_frontend(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("dlcbundle._on_frontend")
    ensure_installed("FrontendGFxMovie:Start")


# The pawn data manager names a character package's Wwise banks after the file it loads
# (<file>_SFX / _Voice) and loads them right there. Since the streaming file carries the _SF suffix
# (2026-09-17, so clients can load it for a Jack host), the manager can open it itself, and does so at
# the main menu for the last-played Jack: before our bundle is installed, so the pck is not mapped
# yet and the SFX bank stays empty for the session (voice lines played, no skill sounds). Until the
# install the request is refused, as it failed by itself while the file had no suffix; the character
# load after the install makes the banks properly.
_STREAMING_PACKAGE = "GD_Doppelganger_Streaming"
_refused_loads = 0
MAX_REFUSED_LOADS = 4          # the menu preload is one or two; a session that never installs must not be held up


@hook("WillowGame.WillowPlayerPawnDataManager:LoadDataPackage", Type.PRE)
def _hold_streaming_until_installed(obj: UObject, args: WrappedStruct, ret: bool, func: BoundFunction):
    diag.hcrumb("dlcbundle._hold_streaming_until_installed")
    """Refusing this is only meant to stop the menu's preload of Jack's data before the bundle maps
    his audio. It used to refuse for as long as the bundle was not installed, and a session where
    the install never happened could then never finish loading a map with Jack in it: the level came
    up with nothing in it and the loading screen stayed (players, 2026-09-22). After a few refusals
    the load goes through; a silent Jack beats a game that will not start, and the banks are re-bound
    when the install does happen."""
    global _refused_loads
    if _installed or str(args.PackageName) != _STREAMING_PACKAGE:
        return None
    _refused_loads += 1
    if _refused_loads <= MAX_REFUSED_LOADS:
        unrealsdk.logging.info(f"{_LOG} LoadDataPackage({_STREAMING_PACKAGE}) refused before the install (#{_refused_loads})")
        return Block, False
    if _refused_loads == MAX_REFUSED_LOADS + 1:
        unrealsdk.logging.warning(f"{_LOG} the bundle is still not installed after {_refused_loads} requests for "
                                  f"{_STREAMING_PACKAGE}; letting it load (doppeldlc install, then doppelbankfix bind)")
    return None


ALL_HOOKS = (_on_install_all, _on_install_all_dev, _after_install_all, _after_install_all_dev, _on_frontend, _hold_streaming_until_installed)


# ---------------------------------------------------------------- doppeldlc
def _doppeldlc_command(line: str, cmd_len: int) -> None:
    """`doppeldlc` dumps the DLC bundles the engine knows and whether our packages resolve; `doppeldlc install` runs the late install."""
    arg = line[cmd_len:].strip().lower()
    log = unrealsdk.logging.info
    log(f"{_LOG} folder {COMPAT_DIR} present={installed_on_disk()} registered_via={_registered_via}")
    if arg == "install":
        install_now()
    for cls in ("DownloadableContentEnumerator", "DevelopmentDownloadableContentEnumerator"):
        en = _live(cls)
        if en is None:
            continue
        for field in ("NamedDLCCompatibilityBundles", "NamedDLCBundles", "DLCBundles", "OldCompatibilityBundles"):
            try:
                bundles = list(getattr(en, field))
            except Exception as e:  # noqa: BLE001
                log(f"{_LOG} {en}.{field}: unreadable {e!r}")
                continue
            names = []
            for b in bundles:
                try:
                    names.append(str(b.NameInfo.ContentName))
                except Exception:
                    try:
                        names.append(str(b.FriendlyName))
                    except Exception:
                        names.append("?")
            log(f"{_LOG} {en}.{field}: {len(bundles)} entries {names[:12]}")
            for b in bundles:
                try:
                    name = str(b.NameInfo.ContentName)
                except Exception:
                    continue
                if name.lower() not in (DLC_NAME, "tulip"):
                    continue
                try:
                    log(f"   {name}: corrupt={bool(b.bIsCorrupt)} engine={b.NameInfo.EngineVersion} type={b.NamedContentType}/{b.ContentType} "
                        f"lic={b.LicenseMask} path={str(b.ContentPath)!r} filename={str(b.Filename)!r}")
                    pk, fl = list(b.ContentPackages), list(b.ContentFiles)
                    log(f"      packages ({len(pk)}): {[str(x) for x in pk[:4]]}")
                    log(f"      files ({len(fl)}): {[str(x) for x in fl[:8]]}")
                except Exception as e:  # noqa: BLE001
                    log(f"   {name}: (partly unreadable {e!r})")
    mgr = _live("WillowDownloadableContentManager")
    if mgr is not None:
        for field in ("InstalledContent", "RejectedContent", "LoadedPackages"):
            try:
                vals = list(getattr(mgr, field))
                shown = []
                for v in vals[:16]:
                    try:
                        shown.append(str(v.NameInfo.ContentName))
                    except Exception:
                        shown.append(str(v)[:60])
                log(f"{_LOG} manager.{field}: {len(vals)} {shown}")
            except Exception as e:  # noqa: BLE001
                log(f"{_LOG} manager.{field}: unreadable {e!r}")
    for name in ("GD_Doppelganger_Streaming", "Doppelganger_Startup_SF", "CD_Doppelganger_Head_Default_SF", "GD_Doppelganger_UI"):
        try:
            pkg = unrealsdk.find_object("Package", name)
        except Exception:
            pkg = None
        log(f"{_LOG} package {name}: resident={pkg is not None}")
    if mgr is not None:
        for audio in ("Audio_Banks_doppelganger", "Audio_Banks_doppelganger.pck", "Audio_Streaming_doppelganger", "Audio_Banks_tulip", "Audio_Banks_tulip.pck", "Audio_Banks"):
            try:
                log(f"{_LOG} GetDLCAudioPackageBasePath({audio!r}) -> {mgr.GetDLCAudioPackageBasePath(AudioPackageFile=audio, Path='')}")
            except Exception as e:  # noqa: BLE001
                log(f"{_LOG} GetDLCAudioPackageBasePath({audio!r}) raised {e!r}")
        for other in ("CharTextures_doppelganger.tfc", "CharTextures_doppelganger", "CharTextures_tulip.tfc", "contver.bin"):
            try:
                log(f"{_LOG} GetDLCNonPackageFilePath({other!r}) -> {mgr.GetDLCNonPackageFilePath(NonPackageFileName=other, Path='')}")
            except Exception as e:  # noqa: BLE001
                log(f"{_LOG} GetDLCNonPackageFilePath({other!r}) raised {e!r}")
    if arg == "load":
        for name in ("GD_Doppelganger_UI", "Doppelganger_Startup_SF"):
            try:
                log(f"{_LOG} load_package({name}) by name -> {unrealsdk.load_package(name)}")
            except Exception as e:  # noqa: BLE001
                log(f"{_LOG} load_package({name}) by name raised {e!r}")
    try:
        banks = sorted(str(b.Name) for b in unrealsdk.find_all("AkBank") if "Doppelganger" in str(b.Name))
        log(f"{_LOG} our AkBank objects: {banks}")
    except Exception:
        pass


add_command("doppeldlc", _doppeldlc_command)

# --- doppelcompat -----------------------------------------------------------------------------
# Other custom Vault Hunters are the first thing to suspect in a report, and asking a player to
# list their sdk_mods folder gets a screenshot at best. Comparing the three mods' shipped files
# offline (2026-09-22) found no collision at all: Athena installs into WillowGame/CookedPCConsole,
# DLC/Sage and DLC/Gladiolus, Nisha into DLC/Tulip/Compat/Audio plus one streaming package, and
# Jack's own packages are all CD_Doppelganger_* / Doppelganger_* with his audio under
# DLC/Doppelganger. What can still collide is claimed at runtime rather than on disk, so this says
# what is installed and checks those three things directly.
OTHER_CHARACTERS = {
    "Athena": ("sdk_mods/athena", "WillowGame/CookedPCConsole/GD_Gladiator_Streaming_SF.upk"),
    "Nisha": ("sdk_mods/nisha_skills_runtime", "DLC/Tulip/Compat/Content/GD_Nisha_Streaming_SF.upk"),
}
# what each is known to claim, for the report; ours are DLC package id 26 and ExtraPlayerC
KNOWN_CLAIMS = {"Athena": (25, "Gladiator"), "Nisha": (25, None)}
OUR_PACKAGE_ID = 26            # characterslot.PACKAGE_DEF_ID; a save records it, never change it


def _installed_others() -> dict:
    out = {}
    for name, paths in OTHER_CHARACTERS.items():
        found = [q for q in paths if os.path.exists(os.path.join(_GAME_ROOT, *q.split("/")))]
        if found:
            out[name] = found
    return out


def _claimed_package_ids() -> dict:
    """Every DownloadablePackageDefinition the game has registered, by id, so two mods claiming the
    same one show up as a pair rather than as a mystery."""
    out = {}
    try:
        for pkg in unrealsdk.find_all("DownloadablePackageDefinition"):
            if pkg.Name.startswith("Default__"):
                continue
            try:
                out.setdefault(int(pkg.PackageId), []).append(str(pkg.DLCName or pkg.Name))
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass
    return out


def _usage_sharers() -> list:
    """Which player classes list the customization usage Jack claims. More than one is not a fault
    in itself: it makes each character's heads visible to the other rather than hiding any."""
    out = []
    try:
        for cls in unrealsdk.find_all("PlayerClassDefinition"):
            if cls.Name.startswith("Default__"):
                continue
            try:
                if any(u is not None and u.Name == "CustomizationUsage_ExtraPlayerC" for u in cls.EligibleUsage):
                    out.append(cls.Name)
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass
    return sorted(out)


def compat_report() -> list:
    lines = []
    others = _installed_others()
    lines.append(f"{_LOG} other custom characters installed: "
                 + (", ".join(f"{n} ({len(f)} marker file(s))" for n, f in others.items()) if others else "none found"))
    ids = _claimed_package_ids()
    ours = ids.get(OUR_PACKAGE_ID, [])
    lines.append(f"{_LOG} our DLC package id {OUR_PACKAGE_ID} is claimed by: {ours or 'nothing (not registered yet)'}")
    clashes = {k: v for k, v in ids.items() if len(v) > 1}
    lines.append(f"{_LOG} package ids claimed twice: {clashes or 'none'}"
                 + ("  <- two mods cannot both own an id; a save records it" if clashes else ""))
    for name, (pid, _dlc) in KNOWN_CLAIMS.items():
        if name in others and pid == OUR_PACKAGE_ID:
            lines.append(f"{_LOG} {name} is installed and claims id {pid}, the same as ours")
    sharers = _usage_sharers()
    lines.append(f"{_LOG} classes using CustomizationUsage_ExtraPlayerC: {sharers or 'none'}"
                 + ("  (their heads and ours list together; not a fault)" if len(sharers) > 1 else ""))
    return lines


def _doppelcompat_command(line: str, cmd_len: int) -> None:
    for text in compat_report():
        unrealsdk.logging.info(text)


add_command("doppelcompat", _doppelcompat_command)



# No install at import: InstallNamedDLC while the engine is still linking its
# startup packages crashes it ("Linker object Package MainGameRefs_SF
# .MainGameRefs mislinked!"); with or without packages in the bundle. The
# first main-menu hook (characterslot: WillowGFxMenuHelperSaveGame:Init /
# BeginGetSaveList, WillowGFxMovie:Start of the frontend) installs it, then the
# packages load with their banks and the roster registration completes, all
# before the menu evaluates the last-used save.


# --- Jack's Wwise banks, kept bound to his AkEvents ----------------------------------------------
# Keep Jack's Wwise banks bound to his AkEvents.
#
# A seek-free package's banks (<file>_SFX from Audio_Banks_<dlc>.pck, <file>_Voice
# from <language>/Audio_Banks_<dlc>.pck) are loaded by the engine when IT loads
# the package as the player's pawn data; not when the SDK loads it at import.
# Measured 2026-09-12: no bank objects exist after the import-time load; the
# engine creates Transient.GD_Doppelganger_Streaming_SF_SFX / _Voice at the
# character load (~20 s after our DLC bundle is installed, even when the menu is
# clicked through as fast as possible) and, at the same time, sets
# AkEvent.RequiredBank on the package's events to those bank objects. Since the
# pck files in DLC/Doppelganger/Compat/Audio are mapped by then, the banks load
# and Jack is audible.
#
# RequiredBank is the engine's own late binding (the bank an event needs, loaded
# when the event is posted), so this module keeps it in place as a safety net:
# after the install, at every skill start, and right before each PlayAkEvent the
# mod issues, every AkEvent whose Wwise id is defined in Jack's banks gets
# RequiredBank set to the engine's bank object if it is not already. Which events
# belong to which bank is read from the shipped pck files themselves (HIRC Event
# objects), so nothing else has to be kept in sync. `doppelbankfix [status|bind]`
# reports / repeats it from the console.
BANK_BASE = "GD_Doppelganger_Streaming_SF"  # engine-made AkBank objects: Transient.<file>_SFX / _Voice (the file is the _SF one)

_event_kind: dict[int, str] | None = None   # Wwise event id -> "SFX" | "Voice"


def _pck(lang_dir: str = "") -> str:
    return os.path.join(COMPAT_DIR, "Audio", lang_dir, f"Audio_Banks_{DLC_NAME}.pck")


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
                unrealsdk.logging.error(f"{_LOG} banks: could not read {path}: " + traceback.format_exc())
        _event_kind = kinds
        n_sfx = sum(v == "SFX" for v in kinds.values())
        unrealsdk.logging.info(f"{_LOG} banks: {n_sfx} SFX + {len(kinds) - n_sfx} Voice event ids in the shipped banks")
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
            unrealsdk.logging.error(f"{_LOG} banks: binding failed: " + traceback.format_exc())
    if sweep:
        _jack_event_paths = found
    # quiet callers (skill start) still get one line whenever something was actually (re)bound
    if not quiet or counts["SFX"] or counts["Voice"]:
        names = [b._path_name() if b is not None else None for b in banks.values()]
        unrealsdk.logging.info(f"{_LOG} banks: {counts} (banks {names})")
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


def bank_status() -> None:
    log = unrealsdk.logging.info
    log(f"{_LOG} banks: pck present: {os.path.isfile(_pck())} / voice {os.path.isfile(_pck('English(US)'))}; bundle installed: {_installed}")
    try:
        for b in unrealsdk.find_all("AkBank"):
            if "Doppelganger" in b._path_name():
                log(f"   {b._path_name()} ShortId={int(b.ShortId) & 0xFFFFFFFF} AutoLoad={b.AutoLoad} NumAsyncLoaders={b.NumAsyncLoaders}")
    except Exception as e:  # noqa: BLE001
        log(f"{_LOG} banks: AkBank scan failed {e!r}")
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
    log(f"{_LOG} banks: {loaded} of Jack's {len(kinds)} events are loaded; RequiredBank: {per_bank}")
    mgr = _live("WillowDownloadableContentManager")
    if mgr is not None:
        for audio in (f"Audio_Banks_{DLC_NAME}", f"Audio_Streaming_{DLC_NAME}", "Audio_Banks_tulip"):
            try:
                log(f"{_LOG} banks: GetDLCAudioPackageBasePath({audio!r}) -> {mgr.GetDLCAudioPackageBasePath(AudioPackageFile=audio, Path='')}")
            except Exception as e:  # noqa: BLE001
                log(f"{_LOG} banks: GetDLCAudioPackageBasePath({audio!r}) raised {e!r}")


# --- Gaige's own events, bound to her own banks --------------------------------------------------------------------
# 2026-09-29, second half: binding afterwards was not enough. The engine makes a package's voice bank object only for
# voice events that package's own linker creates, and ours kept every one of hers resident, so no bank existed to bind
# to. The streaming package's three Gaige namespaces are now renamed (Ake_Tulip_Mechromancer -> Ake_TulipCopy_...,
# Ake_Tulip_VOBD_PL_Mechromancer -> Ake_TulipCopy_..., GD_Tulip_Dialog_Player -> GD_TulipCopy_...): our copies keep
# serving the Digi-Jacks by index, and hers load from her own package. This binder stays for the six BL2 events her
# SFX bank shares with ours and for the renamed copies her animations' notifies may still point at.
# Jack's streaming package began as Gaige's and still carries every one of her AkEvents under her own paths (68 voice
# lines, 30 skill and Deathtrap sounds), plus her dialog group and tags. It loads at the menu, before her package, so
# those copies are the ones in memory, and the engine sets RequiredBank only on the events of the package it loads as
# a character: hers were never bound, her voice bank was never asked for, and Gaige said nothing whenever the mod was
# on (vanilla: she talks; user, 2026-09-29). So once her character has loaded (the engine's Transient bank objects
# exist), every event of her banks is pointed at them, read from Tulip's own pck files. Her voice always; her skill /
# Deathtrap sounds only while no Jack is in the game, since his Digi-Jacks run Deathtrap's graphs and stay quiet only
# because those events have no bank (see the note on build_jack_audio).
GAIGE_BANK_BASE = "GD_Tulip_Mechro_Streaming_SF"
TULIP_AUDIO_DIR = os.path.join(_GAME_ROOT, "DLC", "Tulip", "Compat", "Audio")
GAIGE_BIND_SECONDS = 3.0
_gaige_kinds: dict[int, str] | None = None
_gaige_event_paths: list[str] | None = None
_gaige_bound_to: dict[str, str] = {}          # kind -> the bank object path the events were last bound to
_gaige_next = 0.0


def gaige_event_kinds() -> dict[int, str]:
    global _gaige_kinds
    if _gaige_kinds is None:
        kinds: dict[int, str] = {}
        for lang_dir, suffix in (("", "SFX"), ("English(US)", "Voice")):
            path = os.path.join(TULIP_AUDIO_DIR, lang_dir, "Audio_Banks_tulip.pck")
            try:
                with open(path, "rb") as f:
                    bank = Bank(Pck(f.read()).bank(fnv1_32(f"{GAIGE_BANK_BASE}_{suffix}")))
                for kind, oid, _ in bank.objects:
                    if kind == 4:
                        kinds[oid] = suffix
            except Exception:  # noqa: BLE001
                unrealsdk.logging.error(f"{_LOG} Gaige's banks: could not read {path}: " + traceback.format_exc().splitlines()[-1])
        _gaige_kinds = kinds
    return _gaige_kinds


_gaige_voice_logged = False


def _make_gaige_voice_bank(template: UObject):
    """The engine made her SFX bank object but not her voice one (2026-09-29: bound 28 SFX events, no
    Transient.GD_Tulip_Mechro_Streaming_SF_Voice to bind her 68 lines to): it makes a package's voice bank only for
    voice events that package brings itself, and all of hers were already resident as Jack's copies. So it is made
    here the way the engine makes its own: Transient.<file>_Voice, ShortId = FNV-1 of the name (her voice bank's id
    in Tulip's language pck), the rest copied from her SFX bank object. Posting an event that requires it loads it."""
    global _gaige_voice_logged
    name = f"{GAIGE_BANK_BASE}_Voice"
    try:
        transient = unrealsdk.find_object("Package", "Transient")
        bank = unrealsdk.construct_object("AkBank", transient, name, 0x4000)     # RF_RootSet: nothing else holds it
        want_id = fnv1_32(name)
        try:
            if (int(bank.ShortId) & 0xFFFFFFFF) != want_id:
                bank.ShortId = want_id
        except Exception:  # noqa: BLE001
            pass
        for attr in ("AutoLoad", "NumAsyncLoaders", "GenerateDefinition"):
            try:
                setattr(bank, attr, getattr(template, attr))
            except Exception:  # noqa: BLE001
                pass
        if not _gaige_voice_logged:
            _gaige_voice_logged = True
            unrealsdk.logging.info(
                f"{_LOG} Gaige's voice bank object made: {bank._path_name()} ShortId={int(bank.ShortId) & 0xFFFFFFFF} "
                f"(want {want_id}); her SFX bank ShortId={int(template.ShortId) & 0xFFFFFFFF} "
                f"(FNV-1 {fnv1_32(GAIGE_BANK_BASE + '_SFX')}), AutoLoad={template.AutoLoad} NumAsyncLoaders={template.NumAsyncLoaders}")
        return bank
    except Exception:  # noqa: BLE001
        if not _gaige_voice_logged:
            _gaige_voice_logged = True
            unrealsdk.logging.error(f"{_LOG} Gaige's voice bank object could not be made: " + traceback.format_exc().splitlines()[-1])
        return None


def gaige_bank_tick(pc: UObject) -> None:
    """From the tick, for every character: bind Gaige's events once her bank objects exist, and again whenever the
    engine remakes them (a level load)."""
    global _gaige_next, _gaige_event_paths
    now = time.monotonic()
    if now < _gaige_next:
        return
    _gaige_next = now + GAIGE_BIND_SECONDS
    try:
        from . import digijack
        jack_in_game = bool(digijack._jack_in_session(pc))
    except Exception:  # noqa: BLE001
        jack_in_game = True                   # unsure: leave the skill sounds alone
    banks = {}
    for suffix in ("Voice", "SFX"):
        try:
            banks[suffix] = unrealsdk.find_object("AkBank", f"Transient.{GAIGE_BANK_BASE}_{suffix}")
        except Exception:  # noqa: BLE001
            banks[suffix] = None
    # (a script-made Transient.<file>_Voice AkBank never loaded: posting through it returned AkPlayingId 0,
    # 2026-09-29; the real fix is that her voice events are her own package's again, see the rename note above)
    if jack_in_game:
        banks["SFX"] = None
    want = {k: b._path_name() for k, b in banks.items() if b is not None}
    if not want:
        return
    kinds = gaige_event_kinds()
    if not kinds:
        return
    # the first pass walks every AkEvent (~50 ms); later ones re-check hers by path (~100 lookups every few
    # seconds), which also catches bank objects the engine remade under the same name at a level load
    if _gaige_event_paths is None:
        events = unrealsdk.find_all("AkEvent")
    else:
        events = []
        for path in _gaige_event_paths:
            try:
                events.append(unrealsdk.find_object("AkEvent", path))
            except Exception:  # noqa: BLE001
                pass
    found, counts = [], {"Voice": 0, "SFX": 0, "kept": 0}
    for ev in events:
        try:
            kind = kinds.get(int(ev.ShortId) & 0xFFFFFFFF)
            if kind is None:
                continue
            found.append(ev._path_name())
            bank = banks.get(kind)
            if bank is None:
                continue
            cur = ev.RequiredBank
            if cur is not None and cur._path_name() == bank._path_name():
                counts["kept"] += 1
                continue
            ev.RequiredBank = bank
            counts[kind] += 1
        except Exception:  # noqa: BLE001
            continue
    if _gaige_event_paths is None:
        _gaige_event_paths = found
    _gaige_bound_to.update(want)
    if counts["Voice"] or counts["SFX"]:
        unrealsdk.logging.info(f"{_LOG} Gaige's events bound to her own banks: {counts} of {len(found)} "
                               f"({', '.join(want.values())}{'; skill sounds left alone, a Jack is in the game' if jack_in_game else ''})")


def _doppelbankfix_command(line: str, cmd_len: int) -> None:
    """`doppelbankfix [status|bind]`; report Jack's bank binding, or redo it first."""
    arg = line[cmd_len:].strip().lower() or "status"
    if arg == "bind":
        bind(full=True)
    elif arg != "status":
        unrealsdk.logging.info(f"{_LOG} banks: usage: doppelbankfix [status|bind]")
    bank_status()


add_command("doppelbankfix", _doppelbankfix_command)
on_installed(bind)
