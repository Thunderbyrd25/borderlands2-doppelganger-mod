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


def installed_on_disk() -> bool:
    """Our DLC folder is complete: the audio pack is there and no asset build is still writing files
    (the bundle must not be installed over half-built packages; assets.poll installs it after)."""
    from . import assets
    return os.path.isfile(os.path.join(COMPAT_DIR, "Audio", "Audio_Banks_doppelganger.pck")) and not assets.busy() and not assets.restart_needed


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
    # Jack's banks sit in the pck files this install just mapped; jackbanks (an
    # on_installed callback above) binds them to his AkEvents via RequiredBank.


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
    bundle.ContentFiles = [f"{DLC_REL}\\Compat\\{f}" for f in CONTENT_FILES]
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
    register_with(obj)


@hook("WillowGame.DevelopmentDownloadableContentEnumerator:InstallAllDLC", Type.PRE)
def _on_install_all_dev(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    register_with(obj)


# DIAGNOSTIC (2026-09-15 main-menu freeze after the compat install): every unreal call from the
# install until the deadline goes to Binaries/Win32/Plugins/unrealsdk.calls.tsv (see skilltrace).
# unrealsdk.log is buffered and loses its tail on a hard kill; the tsv's tail survives.
CALLS_TRACE_SECONDS = 0.0            # 0 = off
_calls_trace_until = 0.0


def _calls_trace_start() -> None:
    global _calls_trace_until
    if CALLS_TRACE_SECONDS <= 0:
        return
    try:
        unrealsdk.hooks.log_all_calls(True)
        _calls_trace_until = time.monotonic() + CALLS_TRACE_SECONDS
        unrealsdk.logging.info(f"{_LOG} calls trace armed for {CALLS_TRACE_SECONDS:.0f}s (unrealsdk.calls.tsv)")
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
    if _registered_via is not None:
        _fire_installed("InstallAllDLC")
    _calls_trace_start()


@hook("WillowGame.DevelopmentDownloadableContentEnumerator:InstallAllDLC", Type.POST)
def _after_install_all_dev(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    if _registered_via is not None:
        _fire_installed("InstallAllDLC (dev)")


@hook("WillowGame.FrontendGFxMovie:Start", Type.PRE)
def _on_frontend(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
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


@hook("WillowGame.WillowPlayerPawnDataManager:LoadDataPackage", Type.PRE)
def _hold_streaming_until_installed(obj: UObject, args: WrappedStruct, ret: bool, func: BoundFunction):
    global _refused_loads
    if _installed or str(args.PackageName) != _STREAMING_PACKAGE:
        return None
    _refused_loads += 1
    if _refused_loads <= 3:
        unrealsdk.logging.info(f"{_LOG} LoadDataPackage({_STREAMING_PACKAGE}) refused before the install (#{_refused_loads})")
    return Block, False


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


# No install at import: InstallNamedDLC while the engine is still linking its
# startup packages crashes it ("Linker object Package MainGameRefs_SF
# .MainGameRefs mislinked!"); with or without packages in the bundle. The
# first main-menu hook (characterslot: WillowGFxMenuHelperSaveGame:Init /
# BeginGetSaveList, WillowGFxMovie:Start of the frontend) installs it, then the
# packages load with their banks and the roster registration completes, all
# before the menu evaluates the last-used save.
