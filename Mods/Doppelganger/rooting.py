"""
Keep the streaming package's content resident for the whole session.

BL2 keeps a character's on-demand package alive with an Engine.ObjectReferencer:
the cooked file carries one listing its top-level objects, and
WillowPlayerPawnDataManager.LoadedOnDemandPackageReferencers holds it while the
package is "loaded". Our package is pre-registered by NAME only (so the native
loader neither hangs nor rejects it; see characterslot), which means the engine
never picks up a referencer for it: nothing roots GD_Doppelganger_Streaming, and
every object in it that no live actor or skill happens to reference is purged by
the next periodic garbage collection. Measured 2026-09-15: the badass clone's
archetype/balance, Jack's AkEvents and the TPS particles all came and went between
casts, each cast paid a 250 ms reload, once-only package fix-ups silently reverted,
and the Python-side wrappers cached across those purges finally crashed the game
(a reload reused the dead archetype's memory).

Fix: our own ObjectReferencer, flagged RF_RootSet, referencing every object of
ours in the file (paths read from the .upk's export table; ~4900 objects; the
foreign forced-export packages are left alone so BL2's own copies keep winning).
Rebuilt whenever the package is (re)loaded, and probed from the gameplay tick.
"""

import os
import struct
import time
import traceback

import unrealsdk
from unrealsdk import construct_object

from . import dlcbundle
from . import diag

_LOG = "[Doppelganger]"
STREAMING = "GD_Doppelganger_Streaming"
REFERENCER_NAME = "Doppelganger_Root"
# Only objects whose path carries one of these are ours to keep (Jack's data, TPS
# imports); everything else in the file duplicates BL2 content and is not rooted.
ROOT_KEYS = ("Doppelganger", "Doppel_", "Quince", "JackClone", "HandsomeJack", "UI_HUD_Qu_", "FX_CO_Wep_Laser")
SKIP_CLASSES = {"Package", "Class", "ShaderCache", "ObjectReferencer"}
# An object nothing in the running game references: the first to go when the package
# is not rooted, so its absence means "purged, reload and re-root".
SENTINEL = ("AIPawnBalanceDefinition", "GD_Quince_JackClone.Balance.PawnBalance_Badass_DigiJack")
RF_ROOTSET = 0x4000                  # UE3 EObjectFlags; verified at runtime against the Transient package
PROBE_SECONDS = 3.0

_exports: list | None = None         # [(class name, object path)] from the file, parsed once
_rooted_count = 0                    # objects the referencer held after the last build
_next_probe = 0.0
_root_flag_ok: bool | None = None
_fallback_registered = False
_load_failures = 0                   # consecutive probes that reloaded and still found no sentinel
_missing: list = []                  # (class, path) of ours not resident at the last build
_log_counts: dict = {}


def _log(msg: str) -> None:
    diag.info(f"{_LOG} rooting: {msg}")


def _log_limited(key: str, msg: str, limit: int = 3) -> None:
    n = _log_counts.get(key, 0)
    if n < limit:
        _log_counts[key] = n + 1
        _log(msg)


# ------------------------------------------------------------------ the file's export table
def _streaming_file() -> str:
    """The .upk on disk: DLC/Tulip/Compat/Content (where install_dlc.py puts it; a folder the
    engine installs at startup, so by-name loads work), else our own folder or CookedPCConsole."""
    candidates = [
        os.path.join(dlcbundle._GAME_ROOT, "DLC", "Tulip", "Compat", "Content", STREAMING + "_SF.upk"),
        os.path.join(dlcbundle._GAME_ROOT, "DLC", "Tulip", "Compat", "Content", STREAMING + ".upk"),
        dlcbundle.package_file(STREAMING),
        os.path.join(dlcbundle._GAME_ROOT, "WillowGame", "CookedPCConsole", STREAMING + ".upk"),
    ]
    for path in candidates:
        if path is not None and os.path.isfile(path):
            return path
    raise FileNotFoundError(f"{STREAMING}.upk not found in {[c for c in candidates if c]}")


def _parse_exports() -> list:
    """(class name, object path) for every export of ours in the streaming file. The tables sit
    at the end of the file (our relayout tools put them there); only that tail is read."""
    path = _streaming_file()
    with open(path, "rb") as f:
        head = f.read(4096)
        n = struct.unpack_from("<i", head, 12)[0]
        pos = 16 + (n if n > 0 else -2 * n)
        _flags, nc, no, ec, eo, ic, io = struct.unpack_from("<IiiiIiI", head, pos)
        base = min(no, io, eo)
        f.seek(base)
        t = f.read()
    names = []
    p = no - base
    for _ in range(nc):
        n = struct.unpack_from("<i", t, p)[0]
        p += 4
        if n < 0:
            names.append(t[p:p + (-n) * 2].decode("utf-16-le")[:-1])
            p += (-n) * 2
        else:
            names.append(t[p:p + n].decode("latin1")[:-1])
            p += n
        p += 8
    imports = []
    p = io - base
    for _ in range(ic):
        _cp, _cpn, _cn, _cnn, pk, nm, ni = struct.unpack_from("<iiiiiii", t, p)
        p += 28
        imports.append((pk, names[nm] + (f"_{ni - 1}" if ni else "")))
    exports = []
    p = eo - base
    for _ in range(ec):
        cls, _sup, outer, nm, ni, _arche, _fl, _sz, _off, _ef, ncount = struct.unpack_from("<iiiiiiQiiIi", t, p)
        p += 48 + 4 * ncount + 20
        exports.append((cls, outer, names[nm] + (f"_{ni - 1}" if ni else "")))

    def opath(i: int) -> str:
        parts = []
        while i > 0:
            parts.append(exports[i - 1][2])
            i = exports[i - 1][1]
        while i < 0:
            parts.append(imports[-i - 1][1])
            i = imports[-i - 1][0]
        return ".".join(reversed(parts))

    def cname(i: int) -> str:
        if i == 0:
            return "Class"
        if i < 0:
            return imports[-i - 1][1]
        return exports[i - 1][2]

    out = []
    for j, e in enumerate(exports):
        c = cname(e[0])
        if c in SKIP_CLASSES:
            continue
        pth = opath(j + 1)
        if e[1] == 0:                                     # a root-level object of the file itself
            pth = STREAMING + "." + pth
        if any(k in pth for k in ROOT_KEYS):
            out.append((c, pth))
    return out


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except Exception:
        try:
            return unrealsdk.find_object("Object", path)   # class name unknown to find_class: any class will do
        except Exception:
            return None


# ------------------------------------------------------------------ the referencer
def _root_flag_verified() -> bool:
    """Is RF_RootSet really bit 0x4000 in this build? The Transient package is AddToRoot()ed by
    the engine at startup, so it must carry the bit."""
    global _root_flag_ok
    if _root_flag_ok is None:
        try:
            transient = unrealsdk.find_object("Package", "Transient")
            _root_flag_ok = bool(int(transient.ObjectFlags) & RF_ROOTSET)
            _log(f"Transient package flags=0x{int(transient.ObjectFlags):x} -> RF_RootSet(0x4000) {'confirmed' if _root_flag_ok else 'NOT set; using the pawn-data-manager referencer list instead'}")
        except Exception:
            _root_flag_ok = False
            _log("could not read the Transient package's flags: " + traceback.format_exc().splitlines()[-1])
    return _root_flag_ok


def _referencer(create: bool = True):
    try:
        return unrealsdk.find_object("ObjectReferencer", "Transient." + REFERENCER_NAME)
    except Exception:
        pass
    if not create:
        return None
    transient = unrealsdk.find_object("Package", "Transient")
    flags = RF_ROOTSET if _root_flag_verified() else 0
    ref = construct_object("ObjectReferencer", transient, REFERENCER_NAME, flags)
    try:
        if flags and not (int(ref.ObjectFlags) & RF_ROOTSET):
            ref.ObjectFlags = int(ref.ObjectFlags) | RF_ROOTSET
    except Exception:
        _log("could not set RF_RootSet on the referencer: " + traceback.format_exc().splitlines()[-1])
    _log(f"referencer {ref._path_name()} created, flags=0x{int(ref.ObjectFlags):x}")
    if not flags:
        _register_fallback(ref)
    return ref


def _register_fallback(ref) -> None:
    """Without a verified root flag: hang the referencer off the engine's own on-demand list
    (an ObjectReferencer array on a persistent manager), which is exactly where the engine
    keeps the cooked referencers of the real characters' packages."""
    global _fallback_registered
    if _fallback_registered:
        return
    try:
        for mgr in unrealsdk.find_all("WillowPlayerPawnDataManager"):
            if all(r is None or r.Name != ref.Name for r in mgr.LoadedOnDemandPackageReferencers):
                mgr.LoadedOnDemandPackageReferencers.append(ref)
            _fallback_registered = True
            _log(f"referencer appended to {mgr.Name}.LoadedOnDemandPackageReferencers ({len(mgr.LoadedOnDemandPackageReferencers)} entries)")
    except Exception:
        _log("fallback registration failed: " + traceback.format_exc().splitlines()[-1])


def refresh(reason: str, load: bool = False) -> str:
    """(Re)build the referencer from whatever of ours is resident; `load` pulls the package in
    first (the ~250 ms fallback the cast path used to pay on every purge)."""
    global _exports, _rooted_count
    t0 = time.perf_counter()
    notes = []
    if load:
        try:
            tl = time.perf_counter()
            dlcbundle.load_package(STREAMING)
            notes.append(f"load_package {1000 * (time.perf_counter() - tl):.0f} ms")
        except Exception as e:
            notes.append(f"load_package failed: {str(e)[:80]}")
    if _exports is None:
        try:
            tp = time.perf_counter()
            _exports = _parse_exports()
            notes.append(f"export table {len(_exports)} of ours, parsed in {1000 * (time.perf_counter() - tp):.0f} ms")
        except Exception:
            _exports = []
            notes.append("export table unreadable: " + traceback.format_exc().splitlines()[-1])
    global _missing
    found = []
    _missing = []
    for cls, path in _exports:
        obj = _find(cls, path)
        if obj is not None:
            found.append(obj)
        else:
            _missing.append((cls, path))
    try:
        ref = _referencer()
        try:
            ref.ReferencedObjects = found
        except Exception:
            arr = ref.ReferencedObjects
            arr.clear()
            for obj in found:
                arr.append(obj)
        _rooted_count = len(ref.ReferencedObjects)
    except Exception:
        _rooted_count = 0
        notes.append("referencer failed: " + traceback.format_exc().splitlines()[-1])
    missing = len(_exports) - len(found)
    how = f"{reason}: rooted {_rooted_count} objects ({missing} of ours not resident) in {1000 * (time.perf_counter() - t0):.0f} ms; {'; '.join(notes)}"
    _log(how)
    return how


def release(reason: str) -> None:
    """Deliberately nothing, since 2026-09-25. Kept so the callers and the console keep working.

    It used to drop every reference while another character was played so GC could purge our
    content. That purge is the Gaige -> save-quit -> Jack "crash in load" (fatal, execute of
    unmapped 0x006C0049, exe-only stack, four dumps): the class-mod definitions and balances sit
    in Borderlands 2's asset libraries and the equipped-item paths by POINTER once resolved, the
    purge freed them, the tick's dialog binder reloaded the package mid-session at new addresses
    (log: "BodyClass_Mechromancer: not found directly, fallback load_package" during Gaige's Quick
    Change), and Jack's next equip called through the old ones (crumbs: skills._on_equipped x2,
    then the fault). Timing-dependent - it needs a GC between the release and the reload - which is
    why single-run bisects pointed at three wrong causes first. ~50 MB stays resident for every
    character; that is the price of handing cooked objects to native tables."""
    _log(f"release skipped ({reason}): our content stays rooted for the whole session")
    return
    global _rooted_count
    if _rooted_count == 0:
        return
    ref = _referencer(create=False)
    if ref is None:
        _rooted_count = 0
        return
    try:
        ref.ReferencedObjects = []
    except Exception:
        try:
            ref.ReferencedObjects.clear()
        except Exception:
            pass
    _rooted_count = 0
    _log(f"released ({reason})")


def sentinel_resident() -> bool:
    return _find(*SENTINEL) is not None


def tick(in_gameplay_as_jack: bool) -> None:
    """From the player tick: every few seconds make sure the content is there and rooted;
    if it was purged (or never rooted), reload it and root it, logging the fact."""
    global _next_probe, _load_failures
    now = time.monotonic()
    if now < _next_probe:
        return
    # a reload that still leaves the sentinel missing is not retried every few seconds
    _next_probe = now + (PROBE_SECONDS if _load_failures < 2 else 10 * PROBE_SECONDS)
    if not in_gameplay_as_jack:
        return
    try:
        ref = _referencer(create=False)
        held = len(ref.ReferencedObjects) if ref is not None else 0
        resident = sentinel_resident()
        if held == 0 or not resident:
            refresh("gameplay probe" + (" (content purged)" if held else " (first root)"), load=not resident)
        elif held < _rooted_count:
            _log_limited("shrunk", f"referencer shrank {_rooted_count} -> {held}; rebuilding")
            refresh("gameplay probe (referencer shrank)", load=False)
        else:
            return
        if sentinel_resident():
            _load_failures = 0
        else:
            _load_failures += 1
            _log_limited("noload", f"sentinel still missing after a reload ({_load_failures}); backing off")
    except Exception:
        _log_limited("tick", "probe failed: " + traceback.format_exc().splitlines()[-1])


def after_fallback_load(reason: str) -> None:
    """Call after any load_package(GD_Doppelganger_Streaming) elsewhere: the reload brought
    fresh objects that must be rooted (and the Python caches re-resolved by path)."""
    try:
        refresh(f"after fallback load ({reason})")
    except Exception:
        _log_limited("after", "refresh failed: " + traceback.format_exc().splitlines()[-1])


def missing_report(limit: int = 40) -> str:
    """What of ours was not resident at the last build, grouped by top-level package."""
    groups: dict = {}
    for cls, path in _missing:
        groups.setdefault(path.split(".")[0], []).append(f"{path.split('.', 1)[1]} [{cls}]")
    lines = [f"{len(_missing)} of ours not resident:"]
    for top, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        lines.append(f"  {top}: {len(items)}; " + ", ".join(items[:6]) + (" ..." if len(items) > 6 else ""))
    return chr(10).join(lines[:limit])


def status() -> str:
    ref = _referencer(create=False)
    held = len(ref.ReferencedObjects) if ref is not None else 0
    flags = f"0x{int(ref.ObjectFlags):x}" if ref is not None else "-"
    return (f"referencer {'present' if ref is not None else 'absent'} flags={flags} holds {held} (last build {_rooted_count}); "
            f"sentinel {SENTINEL[1].split('.')[-1]} {'resident' if sentinel_resident() else 'NOT resident'}; "
            f"export list {len(_exports) if _exports is not None else 'unparsed'}")
