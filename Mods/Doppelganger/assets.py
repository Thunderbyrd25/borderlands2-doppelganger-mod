"""
Jack's game files, built on the player's machine from their own copies of Borderlands: The
Pre-Sequel and Borderlands 2 (2026-09-17). The release carries no TPS content: for every shipped
package assets/assets_manifest.json (delta_make.py) says which TPS / BL2 files it is made of and
assets/<file>.delta says how (copy this range of that file, then these bytes of ours). The result is
byte-identical to the developer's tested file, checked by hash before it is written.

* TPS is found through Steam's library list, Epic's manifests, GOG's registry entries or a path the
  player gives (`doppelsetup path <folder>`, kept in assets/tps_path.txt). Absolute paths: stores
  and drives can be mixed freely.
* A launch checks every shipped file against the manifest (size + mtime stamp, hash on change) and
  rebuilds only what is missing or stale, so an update is "unzip over it, start the game".
* The files the mod needs at import (the roster package, the startup and definitions packages,
  the small config files) are built before the mod goes on; the rest (the streaming package, the
  heads and skins, the audio, the texture cache copy) in a background thread while the menu is up,
  and the DLC install waits for it (dlcbundle.installed_on_disk).
* `doppelsetup remove` deletes everything the manifest names and nothing else.
"""
import hashlib
import json
import os
import re
import struct
import threading
import time
import traceback
import zlib

try:
    import unrealsdk
    from unrealsdk.commands import add_command
except ImportError:                                   # the dev tools import this module too
    unrealsdk = None
    add_command = None

try:
    from . import upkinflate
except ImportError:                                   # run as a plain script (tests)
    import upkinflate

TAG = "[Doppelganger] assets:"
MOD_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(MOD_DIR, "assets")
GAME_ROOT = os.path.abspath(os.path.join(MOD_DIR, os.pardir, os.pardir))
OUT_ROOT = GAME_ROOT                                  # where the built files go (a test redirects it)
MANIFEST = os.path.join(ASSETS_DIR, "assets_manifest.json")
STAMPS = os.path.join(ASSETS_DIR, "built_state.json")
TPS_PATH_FILE = os.path.join(ASSETS_DIR, "tps_path.txt")
TPS_MARKER = os.path.join("DLC", "Quince", "Compat", "Content", "Quince_Doppel_Streaming_SF.upk")
# built before the mod goes on: what registration / the menu need at import
IMPORT_TIME = ("WillowGame/CookedPCConsole/GD_Doppelganger_UI.upk", "DLC/Tulip/Compat/Content/Doppelganger_Startup_SF.upk",
               "DLC/Tulip/Compat/Content/Doppelganger_Customs.upk", "DLC/Tulip/Compat/Content/GuidCache_doppelganger.upk",
               "DLC/Doppelganger/Compat/contver.bin", "DLC/Doppelganger/Compat/Config/WillowDlc.ini",
               "DLC/Doppelganger/Compat/Localization/INT/WillowGame.int")
MAGIC = b"DGD1"

_manifest = None
_log_lines = []                  # from the build thread, flushed on the game thread
_thread = None
_state = {"phase": "idle", "done": 0, "total": 0, "current": "", "errors": [], "skipped": []}
_lock = threading.Lock()


def _log(msg: str) -> None:
    if threading.current_thread() is threading.main_thread() and unrealsdk is not None:
        unrealsdk.logging.info(f"{TAG} {msg}")
    else:
        with _lock:
            _log_lines.append(msg)


def flush_log() -> None:
    with _lock:
        lines, _log_lines[:] = list(_log_lines), []
    for line in lines:
        if unrealsdk is not None:
            unrealsdk.logging.info(f"{TAG} {line}")
        else:
            print(f"{TAG} {line}")


def manifest() -> dict:
    global _manifest
    if _manifest is None:
        with open(MANIFEST, encoding="utf-8") as fh:
            _manifest = json.load(fh)
    return _manifest


def sha1_file(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --- where TPS is --------------------------------------------------------------------------------------------
def _is_tps(root: str) -> bool:
    return bool(root) and os.path.isfile(os.path.join(root, TPS_MARKER))


def _steam_libraries():
    """Every Steam library folder: from the registry's Steam path and from the library file next to
    whichever library BL2 itself sits in."""
    roots = set()
    try:
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"), (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for name in ("SteamPath", "InstallPath"):
                        try:
                            roots.add(os.path.normpath(winreg.QueryValueEx(k, name)[0]))
                        except OSError:
                            pass
            except OSError:
                pass
    except ImportError:
        pass
    steamapps = os.path.abspath(os.path.join(GAME_ROOT, os.pardir, os.pardir))    # <lib>/steamapps/common/Borderlands 2
    if os.path.basename(steamapps).lower() == "steamapps":
        roots.add(os.path.dirname(steamapps))
    libs = set(roots)
    for r in list(roots):
        vdf = os.path.join(r, "steamapps", "libraryfolders.vdf")
        if os.path.isfile(vdf):
            try:
                with open(vdf, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
                for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                    libs.add(os.path.normpath(m.group(1).replace("\\\\", "\\")))
            except OSError:
                pass
    return sorted(libs)


def _epic_installs():
    out = []
    base = os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "Epic", "EpicGamesLauncher", "Data", "Manifests")
    if not os.path.isdir(base):
        return out
    for f in os.listdir(base):
        if not f.endswith(".item"):
            continue
        try:
            with open(os.path.join(base, f), encoding="utf-8") as fh:
                d = json.load(fh)
            loc = d.get("InstallLocation") or ""
            if loc:
                out.append(loc)
        except (OSError, ValueError):
            continue
    return out


def _gog_installs():
    out = []
    try:
        import winreg
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for key in (r"SOFTWARE\WOW6432Node\GOG.com\Games", r"SOFTWARE\GOG.com\Games"):
                try:
                    with winreg.OpenKey(hive, key) as games:
                        i = 0
                        while True:
                            try:
                                sub = winreg.EnumKey(games, i)
                            except OSError:
                                break
                            i += 1
                            try:
                                with winreg.OpenKey(games, sub) as g:
                                    for name in ("path", "PATH", "exePath"):
                                        try:
                                            v = winreg.QueryValueEx(g, name)[0]
                                            out.append(v if os.path.isdir(v) else os.path.dirname(v))
                                            break
                                        except OSError:
                                            continue
                            except OSError:
                                continue
                except OSError:
                    continue
    except ImportError:
        pass
    return out


def find_tps() -> str | None:
    """The TPS folder: the saved answer first, then every store's records, then the usual places."""
    cands = []
    try:
        with open(TPS_PATH_FILE, encoding="utf-8") as fh:
            saved = fh.read().strip()
        if saved:
            cands.append(saved)
    except OSError:
        pass
    for lib in _steam_libraries():
        cands.append(os.path.join(lib, "steamapps", "common", "BorderlandsPreSequel"))
    cands += _epic_installs()
    cands += _gog_installs()
    cands.append(os.path.join(os.path.dirname(GAME_ROOT), "BorderlandsPreSequel"))
    for drive in "CDEFGH":
        cands += [rf"{drive}:\Program Files (x86)\Steam\steamapps\common\BorderlandsPreSequel", rf"{drive}:\Program Files\Epic Games\BorderlandsPreSequel",
                  rf"{drive}:\Epic Games\BorderlandsPreSequel", rf"{drive}:\GOG Games\Borderlands The Pre-Sequel", rf"{drive}:\Program Files (x86)\GOG Galaxy\Games\Borderlands The Pre-Sequel"]
    for c in cands:
        if _is_tps(c):
            return os.path.normpath(c)
    return None


def set_tps_path(path: str) -> str:
    path = os.path.normpath(path.strip().strip('"'))
    if not _is_tps(path):
        return f"{path} does not look like a Pre-Sequel install ({TPS_MARKER} not found)"
    os.makedirs(ASSETS_DIR, exist_ok=True)
    with open(TPS_PATH_FILE, "w", encoding="utf-8") as fh:
        fh.write(path + chr(10))
    return f"TPS folder set to {path}"


# --- sources ---------------------------------------------------------------------------------------------------
class Sources:
    """The player's files the deltas copy from, opened and inflated on demand and verified once."""

    def __init__(self, tps_root: str):
        self.roots = {"tps": tps_root, "bl2": GAME_ROOT}
        self.paths = {}          # sid -> resolved path
        self.data = {}           # sid -> inflated bytes (packages, raw files)
        self.tfc = {}            # sid -> (file handle, chunk cache {index: payload})
        self.missing = []
        self.bad = []

    def resolve(self, sid: str) -> str | None:
        if sid in self.paths:
            return self.paths[sid]
        entry = manifest()["sources"][sid]
        root = self.roots[entry["store"]]
        for rel in entry["paths"]:
            p = os.path.join(root, *rel.split("/"))
            if os.path.isfile(p):
                self.paths[sid] = p
                return p
        self.paths[sid] = None
        return None

    def check(self, sid: str) -> bool:
        """Present and (for whole files) the expected bytes."""
        entry = manifest()["sources"][sid]
        p = self.resolve(sid)
        if p is None:
            return False
        if os.path.getsize(p) != entry["size"]:
            return False
        if entry.get("sha1") and entry["kind"] != "tfc":
            return sha1_file(p) == entry["sha1"]
        return True

    def _load(self, sid: str) -> bytes:
        if sid in self.data:
            return self.data[sid]
        entry = manifest()["sources"][sid]
        p = self.resolve(sid)
        with open(p, "rb") as fh:
            raw = fh.read()
        if hashlib.sha1(raw).hexdigest() != entry["sha1"]:
            raise ValueError(f"{sid}: not the expected file (hash)")
        data = upkinflate.inflate_package(raw) if entry["kind"] == "package" else raw
        if len(data) != entry["inflated"]:
            raise ValueError(f"{sid}: inflated to {len(data)} B, expected {entry['inflated']}")
        self.data[sid] = data
        return data

    def _tfc_read(self, sid: str, off: int, length: int) -> bytes:
        entry = manifest()["sources"][sid]
        if sid not in self.tfc:
            self.tfc[sid] = (open(self.resolve(sid), "rb"), {})
        fh, cache = self.tfc[sid]
        out = bytearray()
        chunks = entry["chunks"]                   # [virtual offset, file offset, inflated size, file size, sha1]
        pos = off
        end = off + length
        while pos < end:
            k = _chunk_at(chunks, pos)
            voff, foff, usz, fsz, digest = chunks[k]
            if k not in cache:
                fh.seek(foff)
                raw = fh.read(fsz)
                if hashlib.sha1(raw).hexdigest() != digest:
                    raise ValueError(f"{sid}: chunk at {foff} is not the expected data")
                cache[k] = upkinflate.inflate_chunk(raw, 0)[0]
            payload = cache[k]
            a = pos - voff
            take = min(end, voff + usz) - pos
            out += payload[a:a + take]
            pos += take
        return bytes(out)

    def read(self, sid: str, off: int, length: int) -> bytes:
        if manifest()["sources"][sid]["kind"] == "tfc":
            return self._tfc_read(sid, off, length)
        return self._load(sid)[off:off + length]

    def copy_file(self, sid: str) -> bytes:
        entry = manifest()["sources"][sid]
        with open(self.resolve(sid), "rb") as fh:
            raw = fh.read()
        if hashlib.sha1(raw).hexdigest() != entry["sha1"]:
            raise ValueError(f"{sid}: not the expected file (hash)")
        return raw


def _chunk_at(chunks, pos):
    lo, hi = 0, len(chunks) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if chunks[mid][0] <= pos:
            lo = mid
        else:
            hi = mid - 1
    return lo


# --- targets ---------------------------------------------------------------------------------------------------
def target_path(entry: dict) -> str:
    return os.path.join(OUT_ROOT, *entry["path"].split("/"))


def _stamps() -> dict:
    try:
        with open(STAMPS, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _stamp(entry: dict, stamps: dict) -> None:
    p = target_path(entry)
    st = os.stat(p)
    stamps[entry["path"]] = [st.st_size, st.st_mtime_ns, entry["sha1"]]
    os.makedirs(ASSETS_DIR, exist_ok=True)
    tmp = STAMPS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(stamps, fh)
    os.replace(tmp, STAMPS)


def target_ok(entry: dict, stamps: dict | None = None) -> bool:
    """The file on disk is the manifest's file: by the stamp when size and mtime still match, else by hash."""
    p = target_path(entry)
    if not os.path.isfile(p):
        return False
    st = os.stat(p)
    if st.st_size != entry["size"]:
        return False
    stamps = _stamps() if stamps is None else stamps
    s = stamps.get(entry["path"])
    if s and s[0] == st.st_size and s[1] == st.st_mtime_ns and s[2] == entry["sha1"]:
        return True
    if sha1_file(p) == entry["sha1"]:
        _stamp(entry, stamps)
        return True
    return False


def plan(paths=None):
    """(up to date, to build) target entries; `paths` limits to those manifest paths."""
    stamps = _stamps()
    ok, todo = [], []
    for e in manifest()["targets"]:
        if paths is not None and e["path"] not in paths:
            continue
        (ok if target_ok(e, stamps) else todo).append(e)
    return ok, todo


def build_bytes(entry: dict, sources: Sources) -> bytes:
    if "file" in entry:
        with open(os.path.join(ASSETS_DIR, entry["file"]), "rb") as fh:
            return fh.read()
    if "copy" in entry:
        return sources.copy_file(entry["copy"])
    with open(os.path.join(ASSETS_DIR, entry["delta"]), "rb") as fh:
        blob = fh.read()
    if blob[:4] != MAGIC:
        raise ValueError(f"{entry['delta']}: not a delta")
    ops = zlib.decompress(blob[4:])
    sids = entry["sources"]
    out = bytearray()
    p = 0
    n = len(ops)
    while p < n:
        kind = ops[p]
        p += 1
        if kind == 0x4C:                                         # 'L'
            length = struct.unpack_from("<I", ops, p)[0]
            p += 4
            out += ops[p:p + length]
            p += length
        elif kind == 0x43:                                       # 'C'
            si, off, length = struct.unpack_from("<HQI", ops, p)
            p += 14
            out += sources.read(sids[si], off, length)
        else:
            raise ValueError(f"{entry['delta']}: bad op {kind} at {p - 1}")
    return bytes(out)


def build_one(entry: dict, sources: Sources, stamps: dict) -> None:
    data = build_bytes(entry, sources)
    if len(data) != entry["size"] or hashlib.sha1(data).hexdigest() != entry["sha1"]:
        raise ValueError(f"{entry['path']}: built {len(data)} B, hash mismatch (a source file differs from the one the release was made with)")
    p = target_path(entry)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".doppelbuild"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, p)
    _stamp(entry, stamps)


def missing_sources(entries, sources: Sources):
    need = set()
    for e in entries:
        need.update(e.get("sources", []))
        if "copy" in e:
            need.add(e["copy"])
    return sorted(sid for sid in need if not sources.check(sid))


def build(entries, tps_root: str) -> dict:
    """Build these targets now (any thread). Returns the state dict."""
    sources = Sources(tps_root)
    stamps = _stamps()
    with _lock:
        _state.update({"phase": "building", "done": 0, "total": len(entries), "errors": [], "skipped": [], "current": ""})
    t0 = time.time()
    for e in entries:
        with _lock:
            _state["current"] = e["path"]
        try:
            gone = [sid for sid in e.get("sources", []) + ([e["copy"]] if "copy" in e else []) if sources.resolve(sid) is None]
            if gone:
                with _lock:
                    _state["skipped"].append((e["path"], gone))
                _log(f"skipped {e['path']}: needs {', '.join(g.split(':', 1)[1] for g in gone[:3])}")
                continue
            t1 = time.time()
            build_one(e, sources, stamps)
            _log(f"built {e['path']} ({e['size'] / 1e6:.1f} MB, {time.time() - t1:.1f}s)")
        except Exception:                                        # noqa: BLE001
            msg = traceback.format_exc().splitlines()[-1]
            with _lock:
                _state["errors"].append((e["path"], msg))
            _log(f"FAILED {e['path']}: {msg}")
        with _lock:
            _state["done"] += 1
    with _lock:
        _state["phase"] = "done"
        _state["current"] = ""
    _log(f"{len(entries) - len(_state['errors']) - len(_state['skipped'])} of {len(entries)} file(s) built in {time.time() - t0:.0f}s"
         + (f", {len(_state['errors'])} failed" if _state["errors"] else "") + (f", {len(_state['skipped'])} skipped" if _state["skipped"] else ""))
    return dict(_state)


def start_background(entries, tps_root: str) -> None:
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    _thread = threading.Thread(target=build, args=(entries, tps_root), name="doppelganger-assets", daemon=True)
    _thread.start()


def busy() -> bool:
    return _thread is not None and _thread.is_alive()


def state() -> dict:
    with _lock:
        return dict(_state)


def remove() -> str:
    """Delete every file the manifest names (and the stamps); the mod's own folder stays."""
    gone, kept = [], []
    for e in manifest()["targets"]:
        p = target_path(e)
        if os.path.isfile(p):
            try:
                os.remove(p)
                gone.append(e["path"])
            except OSError as ex:
                kept.append(f"{e['path']}: {ex}")
    for extra in (STAMPS,):
        if os.path.isfile(extra):
            os.remove(extra)
    return f"removed {len(gone)} file(s)" + (f"; could not remove {kept}" if kept else "") + ". Delete sdk_mods\\Doppelganger and DLC\\Doppelganger to finish."


# --- startup ---------------------------------------------------------------------------------------------------
_startup_note = ""
restart_needed = False           # a file the engine did not see at startup was created: its package cache
                                 # only lists files present then, so Jack stays off until the next launch
RESTART_TEXT = "Jack's files are ready. Restart Borderlands 2 to play the Doppelganger."


def import_files_present() -> bool:
    """The files registration reads are on disk and current (a development install without a
    manifest counts as present)."""
    if not os.path.isfile(MANIFEST):
        return True
    stamps = _stamps()
    return all(target_ok(e, stamps) for e in manifest()["targets"] if e["path"] in IMPORT_TIME)


# files older versions put in the game folder that the manifest no longer names: two files of one
# package is an ambiguous package to the engine (0.9.0's streaming file next to 0.9.1's)
LEFTOVERS = ("DLC/Tulip/Compat/Content/GD_Doppelganger_Streaming.upk", "DLC/Tulip/Compat/Content/AAIcon-HandsomeJackAA.swf",
             "DLC/Tulip/Compat/Config/WillowDlc.ini.backup_before_doppelganger", "DLC/Doppelganger/Compat/Content/README.txt")


def remove_leftovers() -> None:
    for rel in LEFTOVERS:
        p = os.path.join(OUT_ROOT, *rel.split("/"))
        if os.path.isfile(p):
            try:
                os.remove(p)
                _log(f"removed an older version's file: {rel}")
            except OSError as e:
                _log(f"could not remove {rel}: {e}")


def _show_dialog(title: str, message: str) -> None:
    try:
        from mods_base import get_pc
        pc = get_pc()
        pc.GFxUIManager.ShowTrainingDialog(Message=message, Title=title, PauseDuration=0.0, StatusMenuTab=0, bNoPause=True)
    except Exception:  # noqa: BLE001
        _log("(dialog unavailable) " + message)


def startup() -> str:
    """At import: build what registration needs now, the rest in the background. Returns a one-line
    status for the log / the MODS menu."""
    global _startup_note, restart_needed
    if not os.path.isfile(MANIFEST):
        _startup_note = "no assets manifest (development install)"
        return _startup_note
    remove_leftovers()
    ok, todo = plan()
    if not todo:
        _startup_note = f"all {len(ok)} game files present"
        return _startup_note
    tps = find_tps()
    if tps is None:
        _startup_note = ("Borderlands: The Pre-Sequel was not found; Jack's files cannot be built. "
                         "Install TPS, or tell the mod where it is: doppelsetup path <folder>")
        return _startup_note
    restart_needed = any(not os.path.isfile(target_path(e)) for e in todo)
    first = [e for e in todo if e["path"] in IMPORT_TIME]
    later = [e for e in todo if e["path"] not in IMPORT_TIME]
    if first:
        build(first, tps)
        flush_log()
    if later:
        start_background(later, tps)
    _startup_note = (f"building {len(todo)} of {len(ok) + len(todo)} game files from {tps} ({len(first)} before the menu, {len(later)} in the background)"
                     + ("; new files: the game must be restarted once they are done" if restart_needed else ""))
    return _startup_note


_finished_seen = False


def poll() -> None:
    """From a game-thread tick: forward the thread's log lines, and once the background build is
    done hand the DLC folder to the game (dlcbundle waited for it)."""
    global _finished_seen
    if _log_lines:
        flush_log()
    if _thread is not None and not _thread.is_alive() and not _finished_seen:
        _finished_seen = True
        st = state()
        if st["errors"]:
            _log(f"{len(st['errors'])} file(s) could not be built; Jack stays off until they are (doppelsetup status)")
            _show_dialog("Doppelganger", f"{len(st['errors'])} of Jack's files could not be built. See the SDK log (doppelsetup status).")
        elif restart_needed:
            _log(RESTART_TEXT)
            _show_dialog("Doppelganger", RESTART_TEXT)
        else:
            try:
                from . import dlcbundle
                dlcbundle.ensure_installed("asset build finished")
            except Exception:  # noqa: BLE001
                _log("DLC install after the build failed: " + traceback.format_exc().splitlines()[-1])


def status_text() -> str:
    st = state()
    if busy():
        return f"building {st['done']}/{st['total']}: {st['current']}"
    ok, todo = plan()
    tps = find_tps()
    return (f"{len(ok)} of {len(ok) + len(todo)} game files up to date; TPS: {tps or 'not found'}"
            + (f"; failed: {[e for e, _ in st['errors']]}" if st["errors"] else "") + (f"; skipped: {[e for e, _ in st['skipped']]}" if st["skipped"] else ""))


def _command(line: str, cmd_len: int) -> None:
    parts = line[cmd_len:].split()
    out = unrealsdk.logging.info
    try:
        if not parts or parts[0] == "status":
            out(f"{TAG} {status_text()}")
        elif parts[0] == "where":
            out(f"{TAG} game {GAME_ROOT}; TPS {find_tps()}; Steam libraries {_steam_libraries()}; Epic {_epic_installs()[:5]}; GOG {_gog_installs()[:5]}")
        elif parts[0] == "path":
            out(f"{TAG} " + set_tps_path(" ".join(parts[1:])))
        elif parts[0] == "build":
            ok, todo = plan()
            if not todo:
                out(f"{TAG} nothing to build ({len(ok)} files up to date)")
                return
            tps = find_tps()
            if tps is None:
                out(f"{TAG} TPS not found; doppelsetup path <folder>")
                return
            gone = missing_sources(todo, Sources(tps))
            if gone:
                out(f"{TAG} {len(gone)} source file(s) missing or different: {gone[:6]}")
            start_background(todo, tps)
            out(f"{TAG} building {len(todo)} file(s) in the background from {tps}")
        elif parts[0] == "remove":
            if busy():
                out(f"{TAG} a build is running; wait for it")
                return
            out(f"{TAG} " + remove())
        else:
            out(f"{TAG} doppelsetup status | where | path <TPS folder> | build | remove")
    except Exception:                                            # noqa: BLE001
        out(f"{TAG} doppelsetup failed: " + traceback.format_exc())


if add_command is not None:
    add_command("doppelsetup", _command)
