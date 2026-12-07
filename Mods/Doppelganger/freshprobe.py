"""
No-restart first launch, gate test (dev-only, 2026-10-08; see memory bl2-first-launch-no-restart-plan).

The first launch builds Jack's packages after the engine has indexed the package files, so nothing can load them by
name until the next launch: the restart. BL2's own DLC install (DownloadableContentManager.InstallNamedDLC) adds a
bundle's ContentPackages to that index at runtime. The check, in one session, no prep:

    doppelfresh test    the Frost head package copied under a NEW file name (CD_DoppelFreshProbe_SF) into its own
                        folder - a file the engine has never seen, like a first-launch build - then installed as a
                        runtime bundle and loaded by that name. Its objects showing up = the index took it.
    doppelfresh clean   delete the probe file (next session: it is in no folder the engine indexes at startup)

Moving a real package out instead would make assets.py rebuild it at startup and lock Jack's slot ("restart").
The probe bundle has its own folder (DLC/DoppelgangerFresh/Compat, no WillowDlc.ini, no contver.bin, so the startup
scan ignores it): installing it re-reads nobody's DLC config. It refuses when the head's objects are already loaded
(two packages with the same objects), and an install during startup linking crashes, so it runs from the console.
"""
import os
import shutil
import time
import traceback

import unrealsdk
from unrealsdk.commands import add_command

TAG = "[Doppelganger] fresh:"
GAME = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
SOURCE = os.path.join(GAME, "DLC", "Tulip", "Compat", "Content", "CD_Doppelganger_Head_Jack005_SF.upk")
LEAF = "CD_DoppelFreshProbe_SF"
PROBE_FOLDER = os.path.join(GAME, "DLC", "DoppelgangerFresh", "Compat")
TARGET = os.path.join(PROBE_FOLDER, "Content", LEAF + ".upk")
PROBE_NAME = "doppelfresh"
DATA_PATH = "CD_Doppelganger_Head_Jack005.Jack005"      # customs_table: package + data


def _log(line: str) -> None:
    unrealsdk.logging.info(f"{TAG} {line}")


def _resident(name: str) -> bool:
    try:
        return unrealsdk.find_object("Package", name) is not None
    except Exception:  # noqa: BLE001
        return False


def _bundle():
    from . import dlcbundle
    bundle = dlcbundle._new_bundle_struct()
    engine, guid = dlcbundle._version_stamps()
    bundle.NameInfo.ContentName = PROBE_NAME
    bundle.NameInfo.EngineVersion = engine
    for field, value in zip(("A", "B", "C", "D"), guid):
        setattr(bundle.NameInfo.CookedVersionID, field, value)
    bundle.LicenseMask = 1
    bundle.bIsCorrupt = False
    bundle.FriendlyName = "Doppelganger (fresh files)"
    bundle.Filename = ""
    bundle.ContentPath = "..\\..\\DLC\\DoppelgangerFresh\\Compat"
    bundle.ContentPackages = ["..\\..\\DLC\\DoppelgangerFresh\\Compat\\Content\\" + LEAF + ".upk"]
    bundle.ContentFiles = []
    bundle.CachedAppIdInfo = []
    bundle.TOCInfo.TOC = ""
    bundle.TOCInfo.RootPath = ""
    bundle.TOCInfo.Path = ""
    return bundle


def test() -> list:
    out = []
    # 1. a file the engine has never indexed, as a first-launch build writes it
    if _resident(LEAF) or _data() is not None:
        return out + ["the Frost head's objects are already loaded (worn, or a Digi-Jack's): pick another head, "
                      "or test right after loading a save without it"]
    if not os.path.isfile(SOURCE):
        return out + [f"{SOURCE} missing"]
    os.makedirs(os.path.dirname(TARGET), exist_ok=True)
    shutil.copy2(SOURCE, TARGET)
    out.append(f"{LEAF}.upk written (a copy of the Frost head under a name the engine has never seen)")
    # 2. the runtime bundle
    from . import dlcbundle
    manager = dlcbundle._live("WillowDownloadableContentManager") or dlcbundle._live("DownloadableContentManager")
    if manager is None:
        return out + ["no DownloadableContentManager: try again at the main menu or in game"]
    t = time.perf_counter()
    try:
        result = manager.InstallNamedDLC(NamedDLCBundle=_bundle())
        out.append(f"InstallNamedDLC('{PROBE_NAME}') -> {result} ({(time.perf_counter() - t) * 1000:.0f} ms)")
    except Exception:  # noqa: BLE001
        return out + ["InstallNamedDLC failed: " + traceback.format_exc().splitlines()[-1]]
    # 3. by NAME, which is what the engine's own loads (character select, Quick Change, co-op) do
    t = time.perf_counter()
    try:
        pkg = unrealsdk.load_package(LEAF)
        out.append(f"load_package('{LEAF}') by name -> {pkg} ({(time.perf_counter() - t) * 1000:.0f} ms)")
    except Exception:  # noqa: BLE001
        out.append("load_package by name failed: " + traceback.format_exc().splitlines()[-1])
    data = _data()
    out.append(f"{DATA_PATH}: " + ("FOUND - the engine's index took a file written this session, no restart"
                                   if data is not None else "not found - the runtime install did not index it"))
    return out


def _data():
    try:
        return unrealsdk.find_object("CustomizationData_Head", DATA_PATH)
    except Exception:  # noqa: BLE001
        return None


def _command(line: str, cmd_len: int) -> None:
    arg = line[cmd_len:].strip().lower()
    try:
        if arg in ("", "test"):
            for l_ in test():
                _log(l_)
        elif arg == "status":
            _log(f"{LEAF}: file {os.path.isfile(TARGET)}, package loaded {_resident(LEAF)}, Frost data loaded {_data() is not None}")
        elif arg == "clean":
            try:
                os.remove(TARGET)
                _log("probe file deleted")
            except OSError as e:
                _log(f"probe file not deleted ({e}); it is loaded this session: run clean next session")
        else:
            _log("doppelfresh [test | status | clean]")
    except Exception:  # noqa: BLE001
        unrealsdk.logging.error(f"{TAG} " + traceback.format_exc())


add_command("doppelfresh", _command)
