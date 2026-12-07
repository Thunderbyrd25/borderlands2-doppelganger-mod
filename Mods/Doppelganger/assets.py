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
import shutil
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
# without these Jack would play mute (the bundle does not install with a pck missing, and the
# streaming file then loads with empty banks): the slot waits for them too (first report after
# release: one audio pack failed to build on an Epic Handsome Collection install, 2026-09-21)
SLOT_NEEDS = IMPORT_TIME + ("DLC/Doppelganger/Compat/Audio/Audio_Banks_doppelganger.pck", "DLC/Doppelganger/Compat/Audio/Audio_Streaming_doppelganger.pck",
                            "DLC/Doppelganger/Compat/Audio/English(US)/Audio_Banks_doppelganger.pck",
                            "DLC/Doppelganger/Compat/Audio/English(US)/Audio_Streaming_doppelganger.pck")
MAGIC = b"DGD1"

_manifest = None
_log_lines = []                  # from the build thread, flushed on the game thread
_thread = None
_state = {"phase": "idle", "done": 0, "total": 0, "current": "", "errors": [], "skipped": []}
_lock = threading.Lock()


_outside_log = None                   # build_outside_game's caller's line sink (a mod manager's progress window)


def _log(msg: str) -> None:
    if unrealsdk is None:                     # outside the game (build_outside_game, the dev tools): print as it goes
        if _outside_log is not None:
            _outside_log(msg)
        else:
            print(f"{TAG} {msg}", flush=True)
    elif threading.current_thread() is threading.main_thread():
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


def _tps_under(root: str, depth: int = 2) -> str | None:
    """The TPS folder at `root` or up to `depth` folders below it: a store's record can point at a
    bundle folder that holds the game in a subfolder (the Epic Handsome Collection, first report
    after release, 2026-09-21), and the two games of a collection may share one parent."""
    if not root or not os.path.isdir(root):
        return None
    if _is_tps(root):
        return root
    if depth <= 0:
        return None
    try:
        subs = [os.path.join(root, d) for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)) and not d.startswith(".")]
    except OSError:
        return None
    for sub in subs:                          # the likely names first
        if "presequel" in sub.lower().replace(" ", "").replace("-", "") and _is_tps(sub):
            return sub
    for sub in subs:
        found = _tps_under(sub, depth - 1)
        if found:
            return found
    return None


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
        found = _tps_under(c)
        if found:
            return os.path.normpath(found)
    return None


def set_tps_path(path: str) -> str:
    path = os.path.normpath(path.strip().strip('"'))
    found = _tps_under(path)
    if not found:
        return f"{path} does not look like a Pre-Sequel install ({TPS_MARKER} not found in it or two folders below it)"
    path = os.path.normpath(found)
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
        data = upkinflate.inflate_source(raw, entry["kind"]) if entry["kind"].startswith("package") else raw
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


# The Inspire subtitle files (0.9.9) are plain copies of the player's own Pre-Sequel localization. A Linux player on
# the native Pre-Sequel port (its files under steamassets/) had the English three in a different version and the other
# languages not at all, and because every launch planned those 21 files again, "new files: restart" never cleared and
# Jack's slot stayed off for good (2026-10-01). They are optional now: a missing source leaves the file out without a
# word or a restart, and a different version of the source is copied as it is and recorded as accepted.
def optional_target(entry: dict) -> bool:
    return "copy" in entry and "/Compat/Localization/" in entry["path"] and "/WillowGame." not in entry["path"]


VARIANT = "variant:"


def target_ok(entry: dict, stamps: dict | None = None) -> bool:
    """The file on disk is the manifest's file, or one we deliberately rewrote: by the stamp when
    size and mtime still match, else by hash.

    The Inspire-language swap makes a file that is neither the manifest's size nor its hash, and the
    size test used to reject it before anything else was considered: the audio pack it had just
    rewritten stopped counting as built, the character slot turned itself off for the launch and
    every Jack save read "Unloadable Save Data" (user, 2026-09-22). The override is matched on its
    recorded hash alone and not on the current setting, because at import time, when plan() runs,
    the settings have not been read and the setting says nothing yet."""
    p = target_path(entry)
    if not os.path.isfile(p):
        return False
    st = os.stat(p)
    if optional_target(entry):
        v = (_stamps() if stamps is None else stamps).get(entry["path"])
        if v and len(v) >= 3 and str(v[2]).startswith(VARIANT) and v[0] == st.st_size and v[1] == st.st_mtime_ns:
            return True                  # the player's own version of the source, copied and accepted
    over = _inspire_overrides().get(entry["path"])
    if st.st_size != entry["size"]:
        return bool(over) and over.get("sha1") == sha1_file(p)
    stamps = _stamps() if stamps is None else stamps
    s = stamps.get(entry["path"])
    if s and s[0] == st.st_size and s[1] == st.st_mtime_ns and s[2] == entry["sha1"]:
        return True
    if sha1_file(p) == entry["sha1"]:
        _stamp(entry, stamps)
        return True
    return bool(over) and over.get("sha1") == sha1_file(p)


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
    variant = None
    if optional_target(entry):
        with open(sources.resolve(entry["copy"]), "rb") as fh:
            data = fh.read()
        digest = hashlib.sha1(data).hexdigest()
        if len(data) != entry["size"] or digest != entry["sha1"]:
            variant = digest                 # the player's own version of a text file: copied as it is
    else:
        data = build_bytes(entry, sources)
        if len(data) != entry["size"] or hashlib.sha1(data).hexdigest() != entry["sha1"]:
            raise ValueError(f"{entry['path']}: built {len(data)} B, hash mismatch (a source file differs from the one the release was made with)")
    p = target_path(entry)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".doppelbuild"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, p)
    if variant is None:
        _stamp(entry, stamps)
        return
    st = os.stat(p)
    stamps[entry["path"]] = [st.st_size, st.st_mtime_ns, VARIANT + variant]
    os.makedirs(ASSETS_DIR, exist_ok=True)
    tmp = STAMPS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(stamps, fh)
    os.replace(tmp, STAMPS)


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
        _state.update({"phase": "building", "done": 0, "total": len(entries), "errors": [], "skipped": [], "current": "",
                       "pending": [e["path"] for e in entries]})
    t0 = time.time()
    for e in entries:
        with _lock:
            _state["current"] = e["path"]
            _state["pending"] = [x["path"] for x in entries[entries.index(e) + 1:]]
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
        _state["pending"] = []
    _log(f"{len(entries) - len(_state['errors']) - len(_state['skipped'])} of {len(entries)} file(s) built in {time.time() - t0:.0f}s"
         + (f", {len(_state['errors'])} failed" if _state["errors"] else "") + (f", {len(_state['skipped'])} skipped" if _state["skipped"] else ""))
    ensure_voice_mirrors()
    ensure_inspire_language()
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


def rebuilding_any(paths) -> bool:
    """Is one of these manifest paths in the batch the background thread is working through? The DLC
    install waits for the files the bundle maps, and for nothing else: waiting for the whole build
    pushed the install past the engine's own InstallAllDLC, and the late route cannot register the
    Content folder (user, 2026-09-22)."""
    if not busy():
        return False
    with _lock:
        pending = set(_state.get("pending") or ())
        current = _state.get("current")
    if current:
        pending.add(current)
    return any(p in pending for p in paths)


# --- Jack's voice in the game's other languages ---------------------------------------------------------------
# The engine fetches a package's _Voice bank from Audio\<language>\Audio_Banks_<dlc>.pck, <language>
# being the Wwise folder of the game's Language= (WillowEngine.ini [Wwise]: English(US),
# French(France), German, Italian, Japanese, Spanish(Spain)). Jack's voice is built for English(US)
# only (his lines in TPS's other languages would need their own deltas against files this machine
# does not have), so the English pair is mirrored into every language folder BL2's own Tulip DLC
# carries and the DLC bundle lists them: a player on one of those languages hears Jack in English
# rather than not at all (tester, 2026-09-21: "voice lines aren't working").
VOICE_LANG = "English(US)"
VOICE_FILES = ("Audio_Banks_doppelganger.pck", "Audio_Streaming_doppelganger.pck")

# Not as a byte copy: a Wwise file package carries its own language map ({0: 'sfx', 1: '<language>'},
# names lowercase, sorted) and the engine looks a voice bank up under the current language's name,
# so a copy that still says 'english(us)' is silent in a Spanish game (the Spanish tester, later
# that day). Each mirror is the English pack with its map renamed to that language.


def _langmap(names: dict) -> bytes:
    """A Wwise file-package language map: count, (offset, id) per name sorted by name, the names
    as null-terminated UTF-16LE, padded to 4 bytes; the layout of BL2's own per-language packs."""
    items = sorted(names.items(), key=lambda kv: kv[1])
    strings = b""
    entries = []
    base = 4 + 8 * len(items)
    for lid, name in items:
        entries.append(struct.pack("<II", base + len(strings), lid))
        strings += name.encode("utf-16-le") + b"\x00\x00"
    raw = struct.pack("<I", len(items)) + b"".join(entries) + strings
    return raw + b"\x00" * (-len(raw) % 4)


def _bank_tool():
    try:
        from . import wwise_bank_tool
    except ImportError:                      # run as a plain script (tests, delta tooling)
        import wwise_bank_tool
    return wwise_bank_tool


# Jack's lines in the other languages come from the Pre-Sequel's own files of that language, which
# every Steam install of TPS carries under DLC\Quince\Compat\Audio\<language>: the Quince voice bank
# of that language (its streamed media ids differ per language, so the English bank cannot be
# reused), the two TPS-only buses re-parented as for English, renamed to our file's bank, and the
# streamed lines it references taken from that language's streaming pack (six of the 594 are in no
# pack of TPS's either; those stay silent there too). When TPS has no files for a language, the
# English pair is written with its language map renamed instead, so Jack still speaks.
QUINCE_VOICE_BANK = 849631031
BUS_REMAP_VOICE = {794613923: 167515084, 195658101: 466400613}
OUR_VOICE_BANK = "GD_Doppelganger_Streaming_SF_Voice"
VOICE_STAMP = "doppelganger_voice.json"


def _tps_voice_files(tps_root: str | None, lang: str) -> tuple:
    if not tps_root:
        return None, None, None
    q = os.path.join(tps_root, "DLC", "Quince", "Compat", "Audio")
    bank, stream, root = (os.path.join(q, lang, "Audio_Banks_quince.pck"), os.path.join(q, lang, "Audio_Streaming_quince.pck"),
                          os.path.join(q, "Audio_Streaming_quince.pck"))
    if os.path.isfile(bank) and os.path.isfile(stream):
        return bank, stream, (root if os.path.isfile(root) else None)
    return None, None, None


def _voice_stamp_path(lang: str) -> str:
    return os.path.join(_audio_dir(), lang, VOICE_STAMP)


def _voice_inputs(lang: str, tps_root: str | None) -> dict:
    """What a language's pair is made from, with sizes and mtimes: the stamp compares against it."""
    src_dir = os.path.join(_audio_dir(), VOICE_LANG)
    files = {"english": [os.path.join(src_dir, n) for n in VOICE_FILES]}
    bank, stream, root = _tps_voice_files(tps_root, lang)
    files["tps"] = [f for f in (bank, stream, root) if f]
    out = {"source": "tps" if bank else "english", "inspire": inspire_language(), "inputs": {}}
    for group, paths in files.items():
        for f in paths:
            # Jack's own English pair by its path below OUT_ROOT: a mod manager builds it in the mod's folder and
            # the game sees the same file under the game folder (MO2, 2026-10-08); an absolute key re-mirrored
            # every language on the first launch after an install-time build
            key = os.path.relpath(f, OUT_ROOT).replace(os.sep, "/") if group == "english" else f
            try:
                st = os.stat(f)
                out["inputs"][key] = [st.st_size, int(st.st_mtime)]
            except OSError:
                out["inputs"][key] = None
    return out


def _voice_current(lang: str, inputs: dict) -> bool:
    dst_dir = os.path.join(_audio_dir(), lang)
    if not all(os.path.isfile(os.path.join(dst_dir, n)) for n in VOICE_FILES):
        return False
    try:
        with open(_voice_stamp_path(lang), encoding="utf-8") as fh:
            stamp = json.load(fh)
    except (OSError, ValueError):
        return False
    return (stamp.get("source") == inputs["source"] and stamp.get("inputs") == inputs["inputs"]
            and stamp.get("inspire", "") == inputs["inspire"])


def _write_voice_from_tps(lang: str, bank_src: str, stream_src: str, root_src: str | None, dst_dir: str) -> str:
    wb = _bank_tool()
    with open(bank_src, "rb") as fh:
        quince = wb.Pck(fh.read())
    bank = wb.Bank(quince.bank(QUINCE_VOICE_BANK))
    bank.remap_u32(BUS_REMAP_VOICE, expect={k: 1 for k in BUS_REMAP_VOICE})
    # Jack's routes as in the English pack: his voice at a BL2 character's level, his spoken lines on a callouts
    # sub-bus so the Player Callouts setting works on him (wwise_bank_tool.JACK_VOICE_ROUTES). The other languages
    # never had the 0.9.9 level fix: they were still 7 dB down (2026-10-01).
    routed = bank.apply_jack_voice_routes()
    want_routes = len(wb.JACK_VOICE_ROUTES) + len(wb.JACK_CALLOUT_CONTAINERS)
    if len(routed) != want_routes:
        _log(f"voice routes for {lang}: {len(routed)} of {want_routes} nodes found; the rest keep TPS's")
    bank.rename(OUR_VOICE_BANK)
    problems = bank.validate()
    if problems:
        raise ValueError(f"voice bank for {lang} does not validate: {problems[:2]}")
    src_dir = os.path.join(_audio_dir(), VOICE_LANG)
    with open(os.path.join(src_dir, VOICE_FILES[0]), "rb") as fh:
        out_bank = wb.Pck(fh.read())                     # the English pack's version and layout
    out_bank.langmap_raw = _langmap({0: "sfx", 1: lang.lower()})
    out_bank.banks = [[bank.bank_id, 1, bank.to_bytes()]]
    have = {}
    if root_src:
        with open(root_src, "rb") as fh:
            have.update({e[0]: e for e in wb.Pck(fh.read()).sounds})
    with open(stream_src, "rb") as fh:
        have.update({e[0]: e for e in wb.Pck(fh.read()).sounds})
    need = bank.streamed_file_ids()
    with open(os.path.join(src_dir, VOICE_FILES[1]), "rb") as fh:
        out_stream = wb.Pck(fh.read())
    out_stream.langmap_raw = _langmap({0: "sfx", 1: lang.lower()})
    out_stream.sounds = [[fid, 1, have[fid][2]] for fid in sorted(need) if fid in have]
    missing = len(need - set(have))
    os.makedirs(dst_dir, exist_ok=True)
    for name, pck in zip(VOICE_FILES, (out_bank, out_stream)):
        dst = os.path.join(dst_dir, name)
        tmp = dst + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(pck.to_bytes())
        os.replace(tmp, dst)
    return f"{len(need) - missing} of {len(need)} lines from the Pre-Sequel's {lang} files" + (f" ({missing} are in no Pre-Sequel pack either)" if missing else "")


def _write_voice_from_english(lang: str, dst_dir: str) -> str:
    wb = _bank_tool()
    src_dir = os.path.join(_audio_dir(), VOICE_LANG)
    os.makedirs(dst_dir, exist_ok=True)
    for name in VOICE_FILES:
        with open(os.path.join(src_dir, name), "rb") as fh:
            pck = wb.Pck(fh.read())
        pck.langmap_raw = _langmap({0: "sfx", 1: lang.lower()})
        dst = os.path.join(dst_dir, name)
        tmp = dst + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(pck.to_bytes())
        os.replace(tmp, dst)
    return "English lines (the Pre-Sequel has no files for this language here)"


def _audio_dir() -> str:
    return os.path.join(OUT_ROOT, "DLC", "Doppelganger", "Compat", "Audio")


def game_languages() -> list:
    """The language folders this install can play in, other than English(US): Tulip's Audio folder."""
    tulip = os.path.join(GAME_ROOT, "DLC", "Tulip", "Compat", "Audio")
    try:
        return sorted(d for d in os.listdir(tulip) if d != VOICE_LANG and os.path.isdir(os.path.join(tulip, d)))
    except OSError:
        return []


# --- the Inspire language -------------------------------------------------------------------------
# Jack's Inspire barks in a language of the player's choosing while the rest of the game stays in
# theirs (mopi, via the user). The two events the skill's graph triggers are
# Behavior_TriggerDialogEvent_393/394 in Quince_Doppel_Hero.Skills.Inspire, which reach the dialog
# act's TalkAkEvent; their AkEvent exports give the Wwise ShortIds below, and each fans out through
# one action to a random container of 20 recorded lines.
#
# What makes this cheap: the Sound objects behind those 40 lines carry the SAME object ids in every
# language of the Pre-Sequel, and only the media ids under them differ. So there is no need to add
# events, rename anything or touch the bank at all; for each of the 40 sounds, the chosen language's
# recording is written into our streaming pack under the id this language's bank already asks for.
INSPIRE_EVENTS = (1860133447, (-1363562979) & 0xFFFFFFFF)   # GEN_Start_Inspiration, GEN_React_Disappointment
INSPIRE_FOLLOW = "Match the game"
INSPIRE_OVERRIDES = os.path.join(ASSETS_DIR, "inspire_overrides.json")
_inspire_option = None


def tps_voice_languages() -> list:
    """The languages the player's Pre-Sequel has Jack's voice for."""
    tps = find_tps()
    if not tps:
        return []
    base = os.path.join(tps, "DLC", "Quince", "Compat", "Audio")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    return [n for n in names if _tps_voice_files(tps, n)[0]]


# startup() runs at import, before build_mod() has made the options and long before mods_base has
# read the saved settings, so the swap always saw "" and did nothing at all (user, 2026-09-22). The
# option's own change callback is what applies it: mods_base fires that as the settings load, which
# is still early enough that the engine has not opened our audio packs. The callback runs before
# option.value moves, so the chosen value is kept here rather than read back.
_inspire_choice: str | None = None


def inspire_language() -> str:
    """The language chosen for the Inspire lines, or "" to leave them as the game's."""
    if _inspire_choice is not None:
        value = _inspire_choice
    else:
        value = _inspire_option.value if _inspire_option is not None else INSPIRE_FOLLOW
    return "" if value == INSPIRE_FOLLOW else str(value)


def _inspire_changed(value) -> None:
    global _inspire_choice
    _inspire_choice = str(value)
    try:
        _log("Inspire language: " + ensure_inspire_language())
    except Exception:  # noqa: BLE001
        _log("Inspire language: " + traceback.format_exc().splitlines()[-1][:130])


def make_inspire_option():
    global _inspire_option
    from mods_base import SpinnerOption
    from . import diag
    choices = [INSPIRE_FOLLOW] + tps_voice_languages()
    _inspire_option = SpinnerOption(
        "Inspire language", INSPIRE_FOLLOW, choices,
        **diag.on_change(lambda option, value: _inspire_changed(value)),
        description="Language of Jack's Inspire lines only. Applies after a restart.")
    return _inspire_option


def _inspire_lines(bank) -> dict:
    """{sound object id: media id} for the lines behind the two Inspire events.

    Walked event -> action -> container rather than with Bank.subtree, which follows every u32 it
    recognises and so reaches the shared buses and from there the whole bank (968 of its sounds)."""
    import struct as _s
    by_id = {oid: (t, body) for t, oid, body in bank.objects}
    media = {snd[0]: snd[3] for snd in bank.sounds()}
    out = {}
    for eid in INSPIRE_EVENTS:
        event = by_id.get(eid)
        if event is None:
            continue
        count = _s.unpack_from("<I", event[1], 0)[0]
        for k in range(count):
            action = by_id.get(_s.unpack_from("<I", event[1], 4 + 4 * k)[0])
            if action is None:
                continue
            target = by_id.get(_s.unpack_from("<HI", action[1], 0)[1])
            if target is None:
                continue
            body = target[1]
            for j in range(0, len(body) - 3):
                child = _s.unpack_from("<I", body, j)[0]
                if child in media:
                    out[child] = media[child]
    return out


# {"want": "<language or empty>", "files": {manifest path: {"lang": ..., "sha1": ...}}}. The want is
# remembered because of when the engine opens things: the pack of the language being played is held
# open, so a change made from the MODS menu cannot land on the only folder that matters and the
# lines stay as they were ([WinError 5], user, 2026-09-22). Written down, the next launch applies it
# from startup(), before the DLC bundle install opens anything, and it simply works.
_record_cache: dict | None = None


def _inspire_record() -> dict:
    """Cached: target_ok asks for this once per manifest entry, 144 times a plan()."""
    global _record_cache
    if _record_cache is None:
        try:
            with open(INSPIRE_OVERRIDES, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            raw = {}
        if "files" not in raw:                  # the first shape: a bare map of path -> entry
            raw = {"want": "", "files": raw}
        _record_cache = {"want": raw.get("want") or "", "files": raw.get("files") or {}}
    return _record_cache


def _inspire_overrides() -> dict:
    return _inspire_record()["files"]


def _wanted_language() -> str:
    """The language to apply: what the option says once it exists, else what was written down."""
    if _inspire_option is not None or _inspire_choice is not None:
        return inspire_language()
    return _inspire_record()["want"]


def _write_inspire_overrides(overrides: dict, want: str | None = None) -> None:
    global _record_cache
    record = {"want": _inspire_record()["want"] if want is None else want, "files": dict(overrides)}
    os.makedirs(ASSETS_DIR, exist_ok=True)
    tmp = INSPIRE_OVERRIDES + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(record, fh)
    os.replace(tmp, INSPIRE_OVERRIDES)
    _record_cache = record


def _apply_inspire(lang: str, want: str, tps_root: str | None) -> str:
    """Put the chosen language's Inspire recordings into one language folder's streaming pack."""
    wb = _bank_tool()
    dst_dir = os.path.join(_audio_dir(), lang)
    bank_path, stream_path = (os.path.join(dst_dir, n) for n in VOICE_FILES)
    if not (os.path.isfile(bank_path) and os.path.isfile(stream_path)):
        return "no voice pair"
    their_bank, their_stream, their_root = _tps_voice_files(tps_root, want)
    if not their_bank:
        return f"the Pre-Sequel has no {want} voice here"
    with open(bank_path, "rb") as fh:
        ours = _inspire_lines(wb.Bank(wb.Pck(fh.read()).banks[0][2]))
    with open(their_bank, "rb") as fh:
        theirs = _inspire_lines(wb.Bank(wb.Pck(fh.read()).bank(QUINCE_VOICE_BANK)))
    blobs = {}
    for src in (their_root, their_stream):
        if src:
            with open(src, "rb") as fh:
                blobs.update({e[0]: e[2] for e in wb.Pck(fh.read()).sounds})
    with open(stream_path, "rb") as fh:
        out = wb.Pck(fh.read())
    entries = {e[0]: e for e in out.sounds}
    swapped, missing = 0, 0
    for sound, here in ours.items():
        there = theirs.get(sound)
        if there is None or here not in entries:
            continue
        if there not in blobs:
            missing += 1
            continue
        entries[here][2] = blobs[there]
        swapped += 1
    if not swapped:
        return f"no {want} lines could be matched"
    tmp = stream_path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(out.to_bytes())
    try:
        os.replace(tmp, stream_path)
    except OSError:
        # the engine holds the pack of the language it is playing in, so a change made from the
        # MODS menu cannot land on that one until the next launch ([WinError 5] Access is denied,
        # user, 2026-09-22). Leave no half-written file behind and let the caller keep the record.
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return f"{swapped} of {len(ours)} Inspire line(s) in {want}" + (f" ({missing} are in no {want} pack)" if missing else "")


def _keep(fresh: dict, path: str, was: dict | None, full: str) -> None:
    """Carry a record forward when the file could not be rewritten this time. Only a record that
    still matches the file is worth keeping; anything else would claim a file we did not write."""
    if was and os.path.isfile(full) and was.get("sha1") == sha1_file(full):
        fresh[path] = was


def _restore_overridden(paths: list) -> str:
    """Rebuild the manifest's own version of files the swap had changed, in one pass.

    build() finishes by calling ensure_voice_mirrors() and ensure_inspire_language(), so restoring
    from inside the latter re-enters it; the first attempt rebuilt the same audio pack over and over
    until the game was killed (user, 2026-09-22). _inspire_busy stops the re-entry, the override
    record is cleared before this runs so there is nothing left to undo, and the mirrors need no
    help here: their stamp carries the chosen language, so build()'s own ensure_voice_mirrors()
    finds them stale and writes them once."""
    entries = [e for e in manifest()["targets"] if e["path"] in paths]
    tps = find_tps()
    if not entries or not tps:
        return "nothing to restore"
    keep = dict(_inspire_record()["files"])
    try:
        build(entries, tps)
    except Exception:  # noqa: BLE001
        pass
    # the rebuild is refused for the pack of the language being played, exactly as the swap is, and
    # a file that then matches neither the manifest nor a record fails target_ok: slot off, every
    # save "Unloadable Save Data". Whatever could not be put back keeps its record until it can be
    # (user, twice, 2026-09-22).
    stuck = {}
    for e in entries:
        if target_ok(e):
            continue
        was = keep.get(e["path"])
        full = target_path(e)
        if was and os.path.isfile(full) and was.get("sha1") == sha1_file(full):
            stuck[e["path"]] = was
        elif os.path.isfile(full):
            stuck[e["path"]] = {"lang": "", "sha1": sha1_file(full)}   # ours, just not put back yet
    if stuck:
        _write_inspire_overrides(stuck, want=_inspire_record()["want"])
        _log(f"{len(stuck)} file(s) could not be put back yet (the game has them open); next launch")
    return f"{len(entries) - len(stuck)} of {len(entries)} built file(s) restored"


_inspire_busy = False


def ensure_inspire_language() -> str:
    """Apply the setting to every language folder that carries Jack's voice, and record what was
    done so target_ok knows the changed file is meant to be changed rather than rebuilt."""
    global _inspire_busy
    if _inspire_busy:                       # build() calls this at its end, and we call build()
        return "already running"
    _inspire_busy = True
    try:
        return _ensure_inspire_language()
    finally:
        _inspire_busy = False


def _ensure_inspire_language() -> str:
    # Before the option exists this used to do nothing, because "" could equally mean "the player
    # chose Match the game" and "nobody has been asked yet", and acting on the second sent it into
    # restoring files it had just written (user, 2026-09-22). The written-down want settles that,
    # and makes the import-time pass the useful one: nothing has opened the audio packs yet.
    want = _wanted_language()
    overrides = _inspire_overrides()
    if not want:
        if overrides:                       # back to the game's own language: put the files back now
            _write_inspire_overrides({}, want="")   # first: nothing left for a re-entrant pass to undo
            return "back to the game's own language; " + _restore_overridden(list(overrides))
        _write_inspire_overrides({}, want="")
        return "not set (the lines stay in the game's own language)"
    tps = find_tps()
    done, fresh, later = [], {}, []
    for lang in voice_languages():
        path = "/".join(("DLC", "Doppelganger", "Compat", "Audio", lang, VOICE_FILES[1]))
        full = os.path.join(_audio_dir(), lang, VOICE_FILES[1])
        was = overrides.get(path)
        if was and was.get("lang") == want and os.path.isfile(full) and was.get("sha1") == sha1_file(full):
            fresh[path] = was
            continue
        if rebuilding_any((path,)):
            # the builder is about to write this file from its delta; build() calls us again when
            # it has finished, and applying now would only be undone
            _keep(fresh, path, was, full)
            later.append(lang)
            continue
        try:
            how = _apply_inspire(lang, want, tps)
        except (OSError, AssertionError, struct.error, ValueError) as ex:
            # the language being played cannot be rewritten while the game holds it open. Keeping
            # the record matters as much as the message: a file that matches neither the manifest
            # nor a record fails target_ok, and then the character slot turns itself off and every
            # save reads "Unloadable Save Data" (user, 2026-09-22).
            _keep(fresh, path, was, full)
            later.append(lang)
            _log(f"Inspire language for {lang}: not now ({str(ex)[:60]}); it changes on the next launch")
            continue
        if not how.startswith(("no ", "the Pre-Sequel")):
            fresh[path] = {"lang": want, "sha1": sha1_file(full)}
            done.append(f"{lang}: {how}")
    if fresh != overrides or _inspire_record()["want"] != want:
        _write_inspire_overrides(fresh, want=want)
    for line in done:
        _log(f"Inspire language {line}")
    return (f"{len(fresh)} language folder(s) carry {want} Inspire lines"
            + (f"; {', '.join(later)} on the next launch" if later else ""))


def ensure_voice_mirrors() -> list:
    """Jack's voice pair in each other language folder, from the Pre-Sequel's files of that
    language when it has them, else the English pair re-languaged; returns the languages done."""
    src_dir = os.path.join(_audio_dir(), VOICE_LANG)
    if not all(os.path.isfile(os.path.join(src_dir, n)) for n in VOICE_FILES):
        return []
    tps = find_tps()
    done = []
    for lang in game_languages():
        inputs = _voice_inputs(lang, tps)
        if _voice_current(lang, inputs):
            done.append(lang)
            continue
        dst_dir = os.path.join(_audio_dir(), lang)
        try:
            for name in VOICE_FILES:                     # an older mirror may be a hard link of the English file
                d = os.path.join(dst_dir, name)
                if os.path.lexists(d):
                    os.remove(d)
            bank, stream, root = _tps_voice_files(tps, lang)
            if bank:
                try:
                    how = _write_voice_from_tps(lang, bank, stream, root, dst_dir)
                except Exception as ex:  # noqa: BLE001  a pack this tool cannot read: English rather than nothing
                    _log(f"voice for {lang}: the Pre-Sequel's files could not be used ({str(ex)[:120]}); English instead")
                    inputs["source"] = "english"
                    how = _write_voice_from_english(lang, dst_dir)
            else:
                how = _write_voice_from_english(lang, dst_dir)
            with open(_voice_stamp_path(lang), "w", encoding="utf-8") as fh:
                json.dump(inputs, fh)
            _log(f"voice for {lang}: {how}")
            done.append(lang)
        except (OSError, AssertionError, struct.error, ValueError) as ex:
            _log(f"voice for {lang}: could not write: {ex}")
    return done


def voice_languages() -> list:
    """The language folders that currently carry Jack's voice pair (English(US) included)."""
    out = []
    for lang in [VOICE_LANG] + game_languages():
        if all(os.path.isfile(os.path.join(_audio_dir(), lang, n)) for n in VOICE_FILES):
            out.append(lang)
    return out


def remove_voice_mirrors() -> int:
    n = 0
    for lang in game_languages():
        d = os.path.join(_audio_dir(), lang)
        for name in VOICE_FILES + (VOICE_STAMP,):
            p = os.path.join(d, name)
            if os.path.isfile(p):
                try:
                    os.remove(p)
                    n += 1
                except OSError as ex:
                    _log(f"could not remove {p}: {ex}")
        try:
            os.rmdir(d)
        except OSError:
            pass
    return n


# `doppelsetup remove` from inside the game cannot delete what the engine has open (the packages it
# loaded this session, the audio pcks the DLC bundle mapped: WinError 32). Those are deleted at the
# next launch, at import, before the DLC scan and our own loads touch them; the marker file records
# that a removal is pending and, once done, that the install is removed, so nothing is rebuilt until
# the folder is deleted or `doppelsetup build` asks for it (user's uninstall test, 2026-09-21).
REMOVED_MARKER = os.path.join(ASSETS_DIR, "removed.txt")
removed = False                  # this launch found (or finished) a removal: no build, no slot


def _delete_targets() -> tuple:
    """(paths deleted, "path: error" for the rest) over the manifest's targets and the voice mirrors."""
    gone, kept = [], []
    for e in manifest()["targets"]:
        p = target_path(e)
        if os.path.isfile(p):
            try:
                os.remove(p)
                gone.append(e["path"])
            except OSError as ex:
                kept.append(f"{e['path']}: {ex}")
    mirrors = remove_voice_mirrors()
    if os.path.isfile(STAMPS):
        try:
            os.remove(STAMPS)
        except OSError:
            pass
    return gone, kept, mirrors


def remove() -> str:
    """Delete what can be deleted now; leave a marker for what the engine still has open."""
    global removed
    gone, kept, mirrors = _delete_targets()
    remove_leftovers()
    removed = True
    finish = "Then delete sdk_mods\\Doppelganger and DLC\\Doppelganger, or run doppelsetup build to put Jack back."
    if kept:
        with open(REMOVED_MARKER, "w", encoding="utf-8") as f:
            f.write("pending" + chr(10))
        return (f"removed {len(gone)} file(s)" + (f" and {mirrors} voice mirror(s)" if mirrors else "")
                + f"; {len(kept)} in use by the game go at the next launch, before it loads them. Close the game. {finish}")
    with open(REMOVED_MARKER, "w", encoding="utf-8") as f:
        f.write("done" + chr(10))
    return f"removed {len(gone)} file(s)" + (f" and {mirrors} voice mirror(s)" if mirrors else "") + f". {finish}"


def finish_removal() -> str | None:
    """At import: complete a pending removal (nothing of ours is open yet), or note a finished one."""
    global removed
    if not os.path.isfile(REMOVED_MARKER):
        return None
    try:
        state = open(REMOVED_MARKER, encoding="utf-8").read().strip()
    except OSError:
        state = "pending"
    removed = True
    if state == "pending":
        gone, kept, mirrors = _delete_targets()
        remove_leftovers()
        if kept:
            _log(f"removal: {len(kept)} file(s) still could not be deleted: {kept[:4]}")
            return f"removal pending: {len(kept)} file(s) could not be deleted (doppelsetup status)"
        with open(REMOVED_MARKER, "w", encoding="utf-8") as f:
            f.write("done" + chr(10))
        return f"removed the last {len(gone)} game file(s); delete sdk_mods\\Doppelganger and DLC\\Doppelganger to finish, or doppelsetup build to reinstall"
    return "removed (doppelsetup remove); delete sdk_mods\\Doppelganger and DLC\\Doppelganger to finish, or doppelsetup build to reinstall"


def clear_removal() -> None:
    global removed
    removed = False
    if os.path.isfile(REMOVED_MARKER):
        try:
            os.remove(REMOVED_MARKER)
        except OSError:
            pass


# --- startup ---------------------------------------------------------------------------------------------------
_startup_note = ""
restart_needed = False           # a file the engine did not see at startup was created: its package cache
                                 # only lists files present then, so Jack stays off until the next launch
RESTART_TEXT = "Jack's files are ready. Restart Borderlands 2 to play the Doppelganger."


def import_files_present() -> bool:
    """The files registration reads are on disk and current (a development install without a
    manifest counts as present)."""
    if removed:
        return False
    if not os.path.isfile(MANIFEST):
        return True
    stamps = _stamps()
    return all(target_ok(e, stamps) for e in manifest()["targets"] if e["path"] in SLOT_NEEDS)


# files older versions put in the game folder that the manifest no longer names: two files of one
# package is an ambiguous package to the engine (0.9.0's streaming file next to 0.9.1's); the Head
# of Hyperion package is the head 0.9.2 builds before 2026-09-21 shipped in Head Case's place
LEFTOVERS = ("DLC/Tulip/Compat/Content/GD_Doppelganger_Streaming.upk", "DLC/Tulip/Compat/Content/AAIcon-HandsomeJackAA.swf",
             "DLC/Tulip/Compat/Config/WillowDlc.ini.backup_before_doppelganger", "DLC/Doppelganger/Compat/Content/README.txt",
             "DLC/Tulip/Compat/Content/CD_Doppelganger_Head_HeadOfHyperion_SF.upk")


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
    note = finish_removal()
    if note is not None:
        _startup_note = note
        return _startup_note
    remove_leftovers()
    ok, todo = plan()
    if not todo:
        langs = ensure_voice_mirrors()
        ensure_inspire_language()
        _startup_note = f"all {len(ok)} game files present" + (f"; voice mirrored for {', '.join(langs)}" if langs else "")
        return _startup_note
    tps = find_tps()
    if tps is None:
        _startup_note = ("Borderlands: The Pre-Sequel was not found; Jack's files cannot be built. "
                         "Install TPS, or tell the mod where it is: doppelsetup path <folder>")
        return _startup_note
    todo = drop_unavailable_optional(todo, tps)
    if not todo:
        langs = ensure_voice_mirrors()
        ensure_inspire_language()
        _startup_note = f"all {len(ok)} game files present" + (f"; voice mirrored for {', '.join(langs)}" if langs else "")
        return _startup_note
    restart_needed = any(not os.path.isfile(target_path(e)) for e in todo if not optional_target(e))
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


_optional_left_out = 0


def drop_unavailable_optional(todo: list, tps_root: str) -> list:
    """The optional files whose source is not in this Pre-Sequel install: left out (one log line per launch)."""
    global _optional_left_out
    sources = Sources(tps_root)
    keep, gone = [], []
    for e in todo:
        (gone if optional_target(e) and sources.resolve(e["copy"]) is None else keep).append(e)
    if gone and not _optional_left_out:
        langs = sorted({e["path"].split("/Localization/")[1].split("/")[0] for e in gone})
        _log(f"Inspire subtitles: {len(gone)} file(s) not in your Pre-Sequel install ({', '.join(langs)}); "
             f"those languages show the lines without subtitles")
    _optional_left_out = len(gone)
    return keep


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
            detail = "; ".join(f"{path}: {msg}" for path, msg in st["errors"][:3])
            # Only a file the slot needs actually stops Jack. A head or a skin that did not build is
            # dropped from the wardrobe and nothing else, and saying "Jack stays off" sent a player
            # hunting through their install for a fault that was not stopping them (Discord,
            # 2026-09-22). The count of each is what decides the wording.
            blocking = [p for p, _ in st["errors"] if p in SLOT_NEEDS]
            n = len(st["errors"])
            if blocking:
                _log(f"{n} file(s) could not be built, {len(blocking)} of them needed to play as Jack "
                     f"(doppelsetup status): {detail}")
                _show_dialog("Doppelganger", f"{n} of Jack's files could not be built, including one he needs to play: "
                                             f"{blocking[0]}. Open the console and run doppelsetup status.")
            elif all("/Compat/Localization/" in p and "/WillowGame." not in p for p, _ in st["errors"]):
                # only the echo lines' subtitles (copies of TPS's localization): the lines still play
                _log(f"the subtitles of Jack's Inspire lines could not be copied from your Pre-Sequel files; the lines "
                     f"play without them (doppelsetup status): {detail}")
            elif all(p.endswith("/Doppelganger_HUD.upk") for p, _ in st["errors"]):
                # only Sponsored By's large HUD slot: it comes from TPS's base Startup.upk, which can
                # differ between store builds; the boosts keep BL2's small tray icons instead
                _log(f"Sponsored By's large HUD slot could not be built from your Pre-Sequel files; "
                     f"its buffs use the small tray icon instead (doppelsetup status): {detail}")
            else:
                _log(f"{n} cosmetic file(s) could not be built; Jack plays, those heads or skins are left out "
                     f"(doppelsetup status): {detail}")
                _show_dialog("Doppelganger", f"Jack is ready to play. {n} of his heads or skins could not be built from "
                                             f"your Pre-Sequel files and are left out: {st['errors'][0][0].split('/')[-1]}. "
                                             "Console: doppelsetup status.")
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
    if removed:
        return _startup_note or "removed; doppelsetup build to reinstall"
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
            clear_removal()
            ok, todo = plan()
            tps = find_tps()
            if todo and tps is not None:
                todo = drop_unavailable_optional(todo, tps)
            if not todo:
                out(f"{TAG} nothing to build ({len(ok)} files up to date)")
                return
            if tps is None:
                out(f"{TAG} TPS not found; doppelsetup path <folder>")
                return
            gone = missing_sources(todo, Sources(tps))
            if gone:
                out(f"{TAG} {len(gone)} source file(s) missing or different: {gone[:6]}")
            global restart_needed
            if any(not os.path.isfile(target_path(e)) for e in todo if not optional_target(e)):
                restart_needed = True         # new files: the engine's package cache will not know them until a restart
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


# --- building before the game starts ---------------------------------------------------------------------------
# The game lists its package files once, at startup, so files built while it runs need a restart before Jack can be
# played (RESTART_TEXT). A mod manager can build them when it installs the mod instead (Mod Organizer 2's BL2 mod
# builder plugin, 2026-10-08): the mod sits in its own folder laid out like the game root, so this module's
# default OUT_ROOT is that folder and only the game's own files (GAME_ROOT) need pointing at the real install.
def build_outside_game(game_root: str, out_root: str | None = None, tps_root: str | None = None, log=None) -> int:
    """Build every missing target outside the game. 0: Jack is ready; 1: a file he needs failed or was skipped;
    2: nothing could be built (no TPS, no manifest, not a BL2 folder). log: a callable taking one line (default
    print)."""
    global GAME_ROOT, OUT_ROOT, _outside_log
    _outside_log = log
    GAME_ROOT = os.path.abspath(game_root)
    if out_root:
        OUT_ROOT = os.path.abspath(out_root)
    if not os.path.isfile(os.path.join(GAME_ROOT, "Binaries", "Win32", "Borderlands2.exe")):
        _log(f"{GAME_ROOT} is not a Borderlands 2 folder (no Binaries/Win32/Borderlands2.exe)")
        return 2
    if not os.path.isfile(MANIFEST):
        _log("no assets manifest beside this file: nothing to build")
        return 2
    tps = set_tps_path(tps_root) if tps_root else None
    if tps and not tps.startswith("TPS folder set"):
        _log(tps)
        return 2
    tps = find_tps()
    if tps is None:
        _log("Borderlands: The Pre-Sequel was not found; pass --tps <folder>")
        return 2
    _log(f"game {GAME_ROOT}; output {OUT_ROOT}; TPS {tps}")
    ok, todo = plan()
    todo = drop_unavailable_optional(todo, tps)
    if not todo:
        langs = ensure_voice_mirrors()
        ensure_inspire_language()
        _log(f"all {len(ok)} game files present" + (f"; voice mirrored for {', '.join(langs)}" if langs else ""))
        return 0
    st = build(todo, tps)
    blocking = [p for p, _ in st["errors"]] + [p for p, _ in st["skipped"]]
    blocking = [p for p in blocking if p in SLOT_NEEDS]
    if blocking:
        _log(f"files Jack needs were not built: {', '.join(blocking)}")
        return 1
    return 0


if __name__ == "__main__":
    import argparse
    _parser = argparse.ArgumentParser(description="Build the Doppelganger's game files outside the game.")
    _parser.add_argument("command", choices=["build"])
    _parser.add_argument("--game", required=True, help="the Borderlands 2 folder (read: its own packages)")
    _parser.add_argument("--out", help="where the files go (default: two folders above this file, the mod's root)")
    _parser.add_argument("--tps", help="the Pre-Sequel folder (default: found through Steam / Epic / GOG)")
    _args = _parser.parse_args()
    raise SystemExit(build_outside_game(_args.game, _args.out, _args.tps))
