"""
diag.py; the mod's diagnostic logging and its stopwatch, both off unless asked for.

The modules that do the work log a great deal: every step of a clone spawn, every probe that was
put in while a skill was being ported, damage samples, menu state. That is what the development
log was for, and it is what a bug report needs, but by release it cost real time on busy paths
(a 45-minute tester session wrote several thousand lines) and buried the few lines that matter.
So `info()` replaces `unrealsdk.logging.info` in those modules: a message is written when the
MODS menu setting "Diagnostic logging" is on, or when it is one of the always-on kinds below
(what got built, what registered, what a skill did at the top level, anything that failed).
Warnings and errors still go straight to the SDK log. Hooks that exist only to probe live in
DIAG_HOOKS and are registered only while the setting is on.

`doppeldiag on|off|status` does the same from the console.

The second half is the stopwatch behind `doppelperf`. Every hook the mod registers is wrapped at
import (instrument) so its calls and wall time can be counted per hook, and the per-frame ticks book
their sub-steps through section(); with the timing off, a wrapper is one branch. `doppelperf` prints
the window since the last reset sorted by ms per second: calls/s, ms/s, mean and worst call, so the
hooks that sit on busy engine paths (Behavior_* nodes of every AI graph, TakeDamage, dialog) show up
with numbers instead of guesses. Written for the performance pass of 2026-09-15.
"""
import os
import time

import unrealsdk
from unrealsdk.commands import add_command

TAG = "[Doppelganger]"
enabled = False
_option = None
DIAG_HOOKS: list = []           # HookType objects that only probe; enabled with the setting

# messages that are written whatever the setting: the support log. Substrings of the message text.
KEEP = (
    "registered Doppelganger as", "character slot off", "customs:", "class mods:", "SkillTreePath",
    "action-skill cooldown pool", "applied real Doppelganger mesh", "banks:", "rooting: post-install",
    "FX materials (runtime)", "Laser Surplus fix-ups", "attribute not found",
    "unlock all cosmetics", "defaults unlocked", "Spawn() returned None", "could not",
    "no live ResourcePoolManager", "zombie", "failed", "FAILED", "not found", "not bound", "skipped",
    "rejected", "crashed", "unreadable", "boost:",
)
# 0.9.7 housekeeping (user, 2026-09-25): the per-cast lines (skill started / ended, each clone's
# spawn, clones gone, end skill, bar empty, Destroy refused, the action skill keys, remote clones)
# left this list; they are diagnostic-logging only now. What stays is one line per load or setup
# step and anything that went wrong.


def info(msg: str) -> None:
    if enabled or any(k in msg for k in KEEP):
        unrealsdk.logging.info(msg)


def detail(msg: str) -> None:
    """Diagnostic logging only, whatever the message says (info() lets KEEP words through)."""
    if enabled:
        unrealsdk.logging.info(msg)


def set_enabled(on: bool) -> None:
    global enabled
    on = bool(on)
    if on == enabled:
        return
    enabled = on
    for h in DIAG_HOOKS:
        try:
            h.enable() if on else h.disable()
        except Exception as e:  # noqa: BLE001
            unrealsdk.logging.error(f"{TAG} diag hook {getattr(h, '__name__', h)}: {e!r}")
    unrealsdk.logging.info(f"{TAG} diagnostic logging {'on' if on else 'off'} ({len(DIAG_HOOKS)} probe hooks)")


# mods_base 1.12 (SDK 3.8) renamed ValueOption's on_change to on_change_anytime, same behaviour, and
# older ones reject the new name: "DropdownOption.__init__() got an unexpected keyword argument
# 'on_change_anytime'", the mod failed to import and every Jack save read as corrupt (a player on an
# older SDK, 2026-09-30). Options pass their callback through on_change(), which uses whichever name
# the installed mods_base takes.
_on_change_name: str | None = None


def on_change(callback) -> dict:
    """`**diag.on_change(cb)` in an option's constructor: cb runs on every change of its value."""
    global _on_change_name
    if _on_change_name is None:
        try:
            import inspect
            from mods_base import BoolOption
            params = inspect.signature(BoolOption).parameters
            _on_change_name = "on_change_anytime" if "on_change_anytime" in params else "on_change"
        except Exception:  # noqa: BLE001
            _on_change_name = "on_change_anytime"
    return {_on_change_name: callback}


def sdk_note() -> str:
    """The mods_base and Python versions, for the support log."""
    import sys
    try:
        import mods_base
        base = getattr(mods_base, "__version__", "?")
    except Exception:  # noqa: BLE001
        base = "?"
    return f"mods_base {base}, Python {sys.version.split()[0]}"


def make_option():
    """The BoolOption for build_mod(options=...); its saved value applies as the settings load."""
    global _option
    from mods_base import BoolOption
    _option = BoolOption("Diagnostic logging", False,
                         description="Detailed log for bug reports, in Win32\\Plugins\\unrealsdk.log.",
                         **on_change(lambda option, value: set_enabled(value)))
    return _option


# Breadcrumbs for a FREEZE rather than a crash. A hang leaves no minidump and no log tail (the SDK
# log is buffered), so the ordinary diagnostic logging above cannot say where it stopped; these go
# to Plugins/doppel_crumbs.log with an open/write/close per line, which survives the kill.
# `doppeldiag crumbs on`, reproduce the freeze, then read the last line of that file.
_crumbs = False          # the per-frame tick phases
_crumbs_hooks = False    # every one of our hooks, as it is entered
# A second copy of the game on the same PC (co-op testing; bl2-mod-profiles `coop` sets BL2_INSTANCE=2) gets its own
# file names: the first copy holds these files open, and the fault log's rotation would fail and switch it off.
_INSTANCE = os.environ.get("BL2_INSTANCE", "").strip()
_SUFFIX = f".{_INSTANCE}" if _INSTANCE and _INSTANCE != "1" else ""
CRUMB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "..", "..", "Binaries", "Win32", "Plugins", f"doppel_crumbs{_SUFFIX}.log")


def set_crumbs(mode) -> None:
    """off | tick | hooks | all. The tick phases and our hooks are separate because a frame leaves
    ~40 tick crumbs and combat leaves far more hook ones; writing both at once is enough I/O to
    change the timing of what is being hunted."""
    global _crumbs, _crumbs_hooks, _crumb_file
    if mode is True:
        mode = "all"
    mode = (mode or "off") if isinstance(mode, str) else "off"
    on = mode != "off"
    _crumbs = mode in ("tick", "all")
    _crumbs_hooks = mode in ("hooks", "all")
    if not on and _crumb_file is not None:
        try:
            _crumb_file.close()
        except Exception:  # noqa: BLE001
            pass
        _crumb_file = None
    _write_crumb(f"---- crumbs: {mode} ----")
    unrealsdk.logging.info(f"{TAG} freeze breadcrumbs {mode}: {os.path.normpath(CRUMB_PATH)}")


_crumb_file = None


# Where our Python was when the game crashed. A hook reading a property off a freed object is an
# access violation that no except clause catches, and the game's crash dialog shows only
# pyunrealsdk and python314 frames: the 0.9.7 Continue / character-select crashes players sent
# (2026-09-26) are pyunrealsdk walking a freed object's field list by name, with nothing to say
# which of our reads it was. faulthandler writes the Python stack (file, function, line) to
# Plugins/doppel_fault.log before the game's own handler runs, and costs nothing until then. The
# last session's file is kept as .old, so a crash survives one restart before it is sent.
FAULT_PATH = os.path.join(os.path.dirname(CRUMB_PATH), f"doppel_fault{_SUFFIX}.log")
_fault_file = None


def _start_fault_log() -> None:
    global _fault_file
    try:
        import faulthandler
        if os.path.isfile(FAULT_PATH) and os.path.getsize(FAULT_PATH) > 0:
            os.replace(FAULT_PATH, FAULT_PATH + ".old")
        _fault_file = open(FAULT_PATH, "w", encoding="utf-8")
        _fault_file.write(time.strftime("%Y-%m-%d %H:%M:%S") + " Doppelganger session start" + chr(10))
        _fault_file.flush()
        faulthandler.enable(file=_fault_file, all_threads=True)
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.warning(f"{TAG} crash trace unavailable: {e!r}")


_start_fault_log()


def crumb(msg: str) -> None:
    """A tick-phase breadcrumb."""
    if _crumbs:
        _write_crumb(msg)


def hcrumb(name: str) -> None:
    """A hook-entry breadcrumb. Our hooks run inside the engine's own work, after PlayerTick has
    returned, which is where the trail went cold on 2026-09-23."""
    if _crumbs_hooks:
        _write_crumb("hook " + name)


def _write_crumb(msg: str) -> None:
    """The handle stays open and every line is flushed: the flush hands the bytes to the OS, which
    still writes them when the process is killed, at a fraction of the cost of reopening the file."""
    global _crumb_file
    try:
        if _crumb_file is None:
            _crumb_file = open(CRUMB_PATH, "a", encoding="utf-8")
        _crumb_file.write(time.strftime("%H:%M:%S") + " " + msg + chr(10))
        _crumb_file.flush()
    except Exception:  # noqa: BLE001
        _crumb_file = None


def _command(line: str, cmd_len: int) -> None:
    arg = line[cmd_len:].strip().lower()
    if arg.startswith("crumbs"):
        bits = arg.split()
        set_crumbs(bits[1] if len(bits) > 1 else "all")
        return
    if arg.startswith("calls"):
        # every UnrealScript call for N seconds -> Binaries/Win32/Plugins/unrealsdk.calls.tsv, the
        # way to see which engine function builds a screen before hooking it (class-select pickers,
        # 2026-09-25); the player tick switches it off at the deadline (dlcbundle.calls_trace_tick)
        bits = arg.split()
        from . import dlcbundle
        dlcbundle._calls_trace_start(float(bits[1]) if len(bits) > 1 else 30.0)
        return
    if arg in ("on", "off"):
        if _option is not None:
            _option.value = arg == "on"        # through the option, so the setting is saved with the mod's
        else:
            set_enabled(arg == "on")
    else:
        unrealsdk.logging.info(f"{TAG} diagnostic logging is {'on' if enabled else 'off'}; "
                               f"doppeldiag on | off | crumbs [off|tick|hooks|all] | calls [seconds]")


add_command("doppeldiag", _command)


# --- the stopwatch (doppelperf) -----------------------------------------------------------------
_timing = False           # `doppelperf on` for a session's numbers; off otherwise

_stats: dict[str, list] = {}      # name -> [calls, total seconds, worst seconds]
_window_start = time.perf_counter()
_frames = 0


def _book(name: str, dt: float) -> None:
    s = _stats.get(name)
    if s is None:
        _stats[name] = [1, dt, dt]
    else:
        s[0] += 1
        s[1] += dt
        if dt > s[2]:
            s[2] = dt


def section(name: str, t0: float) -> float:
    """Book the time since t0 under `name`; returns now, so sections chain: t = diag.section("x", t)."""
    now = time.perf_counter()
    if _timing:
        _book(name, now - t0)
    return now


def frame() -> None:
    global _frames
    _frames += 1


def instrument(hooks) -> None:
    """Wrap each mods_base HookType's callback with a timer (before the mod enables them)."""
    for h in hooks:
        inner = h.__wrapped__
        name = getattr(inner, "__module__", "?").split(".")[-1] + "." + getattr(inner, "__name__", "?")
        targets = ",".join(f"{fn.split(':')[-1]}" for fn, _ in h.hook_funcs) or "?"
        label = f"{name} <- {targets}"

        def wrapper(obj, args, ret, func, _inner=inner, _label=label):
            if not _timing:
                return _inner(obj, args, ret, func)
            t0 = time.perf_counter()
            try:
                return _inner(obj, args, ret, func)
            finally:
                _book(_label, time.perf_counter() - t0)

        wrapper.__name__ = getattr(inner, "__name__", "wrapper")
        wrapper.__qualname__ = getattr(inner, "__qualname__", "wrapper")
        wrapper.__module__ = getattr(inner, "__module__", __name__)
        h.__wrapped__ = wrapper


def reset() -> None:
    global _window_start, _frames
    _stats.clear()
    _window_start = time.perf_counter()
    _frames = 0


def report(top: int = 30) -> str:
    span = max(1e-6, time.perf_counter() - _window_start)
    rows = sorted(_stats.items(), key=lambda kv: kv[1][1], reverse=True)
    total = sum(s[1] for _, s in rows)
    lines = [f"{span:.1f} s window, {_frames} frames ({_frames / span:.0f} fps), mod Python {total / span * 1000:.1f} ms per second "
             f"({total / max(1, _frames) * 1000:.2f} ms per frame); top {min(top, len(rows))} of {len(rows)} by ms/s:",
             f"{'ms/s':>7} {'calls/s':>8} {'mean us':>8} {'worst ms':>9}  name"]
    for name, (calls, tot, worst) in rows[:top]:
        lines.append(f"{tot / span * 1000:7.2f} {calls / span:8.1f} {tot / calls * 1e6:8.1f} {worst * 1000:9.2f}  {name}")
    return chr(10).join(lines)


def _perf_command(line: str, cmd_len: int) -> None:
    global _timing
    arg = line[cmd_len:].strip().lower()
    if arg == "reset":
        reset()
        unrealsdk.logging.info(f"{TAG} perf: window reset")
    elif arg == "off":
        _timing = False
        unrealsdk.logging.info(f"{TAG} perf: off")
    elif arg == "on":
        _timing = True
        reset()
        unrealsdk.logging.info(f"{TAG} perf: on, window reset")
    else:
        try:
            top = int(arg) if arg else 30
        except ValueError:
            top = 30
        unrealsdk.logging.info(f"{TAG} perf: " + report(top))


add_command("doppelperf", _perf_command)


# --- what a black texture actually is (doppeltex) ------------------------------------------------
# Testers without the Ultra HD pack see Gaige's class mods, and her body on the character-select
# cliff, render black while our mod is on; with the pack, DLC/Mancana supplies its own copies at the
# same paths and the fault hides. Our packages carry copies of her art at her own paths and the
# engine keeps whichever loaded first, so the question is what is wrong with the copy it kept. The
# offsets into CharTextures_tulip.tfc turned out to be right, so this asks the live objects instead:
# how many mips a texture actually has resident, and what each material on a pawn is sampling.
GAIGE_TEXTURES = (
    "Tulip_Char_Mechromancer.Textures.MechromancerBody_Dif",
    "Tulip_Char_Mechromancer.Textures.MechromancerBody_Msk",
    "Tulip_Char_Mechromancer.Textures.MechromancerBody_Nrm",
    "Tulip_Char_Mechromancer.Textures.MechromancerHead_Dif",
    "Tulip_Char_Mechromancer.Textures.MechromancerClassMod01_Dif",
    "Tulip_Char_Mechromancer.Textures.MechromancerClassMod01_Msk",
    "Tulip_Char_Mechromancer.Textures.MechromancerClassMod01_Nrm",
    "Tulip_Char_Mechromancer.Textures.Mechro_ClassMod_Decal_01",
)
GAIGE_MATERIALS = (
    "Tulip_Char_Mechromancer.Materials.Mati_ClassMod_Mechro_Anarchist",
    "Tulip_Char_Mechromancer.Materials.Mati_ClassMod_Mechro_Legendary",
)


def _tex_line(path: str) -> str:
    try:
        t = unrealsdk.find_object("Texture2D", path)
    except Exception:  # noqa: BLE001
        return f"  {path}: NOT LOADED"
    bits = []
    for name in ("SizeX", "SizeY", "ResidentMips", "RequestedMips", "TextureFileCacheName",
                 "NeverStream", "bHasBeenLoadedFromPersistentArchive", "LODBias", "FirstResourceMemMip"):
        try:
            bits.append(f"{name}={getattr(t, name)}")
        except Exception:  # noqa: BLE001
            pass
    return f"  {path}: " + " ".join(bits)


def _mat_lines(mat, depth: int = 0) -> list:
    """A material and, for an instance, the textures it overrides and its whole parent chain.

    The chain is what matters: a class mod draws through two runtime instances before it reaches the
    definition's material, so a walk that stops early says "no textures" about an instance that was
    never meant to carry any."""
    pad = "  " + "  " * depth
    if mat is None:
        return [pad + "(no material)"]
    out = [f"{pad}{mat.Class.Name} {mat._path_name()}"]
    try:
        for p in mat.TextureParameterValues:
            v = p.ParameterValue
            out.append(f"{pad}  {p.ParameterName} = {v._path_name() if v else 'None'}")
    except Exception:  # noqa: BLE001
        pass
    # a runtime instance carries no textures of its own, but it can still turn the result black
    # through a colour or scalar override (a multiply of zero), so those are worth a line each
    try:
        for p in mat.VectorParameterValues:
            v = p.ParameterValue
            out.append(f"{pad}  {p.ParameterName} = ({v.R:g}, {v.G:g}, {v.B:g}, {v.A:g})")
    except Exception:  # noqa: BLE001
        pass
    try:
        for p in mat.ScalarParameterValues:
            out.append(f"{pad}  {p.ParameterName} = {p.ParameterValue:g}")
    except Exception:  # noqa: BLE001
        pass
    try:
        parent = mat.Parent
    except Exception:  # noqa: BLE001
        return out
    if parent is None:
        out.append(f"{pad}  (no parent)")
    elif depth >= 8:
        out.append(f"{pad}  Parent = {parent._path_name()} (chain cut here)")
    else:
        out += _mat_lines(parent, depth + 1)
    return out


def _classmod_lines() -> list:
    """Every class mod object in play, and the material its definition hands the renderer.

    classmods.py gives each of Jack's definitions a runtime OverrideMaterial. If one of those ever
    landed on a definition of Gaige's, her class mod would draw through a material built from Jack's
    parameters, which is one of the few ways left for it to come out black."""
    out = []
    for com in unrealsdk.find_all("WillowClassMod"):
        try:
            d = com.DefinitionData.ItemDefinition
        except Exception:  # noqa: BLE001
            continue
        if d is None:
            continue
        try:
            mat = d.OverrideMaterial
            out.append(f"  {d._path_name()}  OverrideMaterial={mat._path_name() if mat else 'None'}")
        except Exception:  # noqa: BLE001
            out.append(f"  {d._path_name()}  (no OverrideMaterial property)")
    return out or ["  (no class mod objects)"]


def _component_lines(comp) -> list:
    """One mesh component: the mesh it draws and the material in every slot."""
    out = []
    try:
        mesh = getattr(comp, "SkeletalMesh", None) or getattr(comp, "StaticMesh", None)
    except Exception:  # noqa: BLE001
        mesh = None
    out.append(f"{comp._path_name()}  mesh={mesh._path_name() if mesh else 'None'}")
    bits = []
    for name in ("HiddenGame", "bAcceptsLights", "bAcceptsDynamicLights", "CastShadow", "Scale"):
        try:
            bits.append(f"{name}={getattr(comp, name)}")
        except Exception:  # noqa: BLE001
            pass
    try:
        le = comp.LightEnvironment
        bits.append(f"LightEnvironment={le._path_name() if le else 'None'}")
    except Exception:  # noqa: BLE001
        pass
    if bits:
        out.append("  " + " ".join(bits))
    try:
        slots = list(comp.Materials)
    except Exception:  # noqa: BLE001
        slots = []
    if not slots:
        # an empty Materials array means the component draws the mesh's own defaults
        try:
            slots = list(mesh.Materials) if mesh else []
            out.append("  (component overrides nothing; the mesh's own materials follow)")
        except Exception:  # noqa: BLE001
            slots = []
    for i, mat in enumerate(slots):
        out.append(f"  [{i}]")
        out += _mat_lines(mat, 1)
    if not slots:
        out.append("  NO MATERIAL IN ANY SLOT")
    return out


def _mesh_components(pawn) -> list:
    """Every mesh component on the pawn: the body, and whatever is attached to it (the class mod)."""
    found, seen = [], set()
    for comp in list(getattr(pawn, "AllComponents", None) or ()):
        try:
            if not (hasattr(comp, "SkeletalMesh") or hasattr(comp, "StaticMesh")):
                continue
            key = comp._path_name()
        except Exception:  # noqa: BLE001
            continue
        if key not in seen:
            seen.add(key)
            found.append(comp)
    try:
        for comp in list(pawn.Mesh.AttachedComponents):
            key = comp._path_name()
            if key not in seen and (hasattr(comp, "SkeletalMesh") or hasattr(comp, "StaticMesh")):
                seen.add(key)
                found.append(comp)
    except Exception:  # noqa: BLE001
        pass
    return found


def _tex_command(line: str, cmd_len: int) -> None:
    args = line[cmd_len:].split()
    if args:
        for path in args:
            try:
                obj = unrealsdk.find_object("Object", path)
            except Exception:  # noqa: BLE001
                unrealsdk.logging.info(f"  {path}: NOT LOADED")
                continue
            if "Texture" in obj.Class.Name:
                unrealsdk.logging.info(_tex_line(path))
            else:
                for out in _mat_lines(obj):
                    unrealsdk.logging.info(out)
        return
    unrealsdk.logging.info(f"{TAG} textures:")
    for path in GAIGE_TEXTURES:
        unrealsdk.logging.info(_tex_line(path))
    unrealsdk.logging.info(f"{TAG} class mods in play:")
    for out in _classmod_lines():
        unrealsdk.logging.info(out)
    unrealsdk.logging.info(f"{TAG} class-mod materials:")
    for path in GAIGE_MATERIALS:
        try:
            mat = unrealsdk.find_object("MaterialInstanceConstant", path)
        except Exception:  # noqa: BLE001
            unrealsdk.logging.info(f"  {path}: NOT LOADED")
            continue
        for out in _mat_lines(mat):
            unrealsdk.logging.info(out)
    try:
        pawn = unrealsdk.find_all("WillowPlayerController")[-1].Pawn
    except Exception:  # noqa: BLE001
        pawn = None
    if pawn is None:
        unrealsdk.logging.info(f"{TAG} no pawn; load a character to see its materials")
        return
    unrealsdk.logging.info(f"{TAG} {pawn._path_name()} mesh components:")
    for comp in _mesh_components(pawn):
        for out in _component_lines(comp):
            unrealsdk.logging.info("  " + out)


add_command("doppeltex", _tex_command)
