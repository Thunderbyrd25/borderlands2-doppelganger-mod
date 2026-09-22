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
    "action-skill cooldown pool", "applied real Doppelganger mesh", "skill started", "skill ended",
    "custom-spawned Digi-Jack clone", "clones gone", "end skill", "bar empty", "banks:", "rooting: post-install",
    "FX materials (runtime)", "Laser Surplus fix-ups", "attribute not found", "action skill key",
    "remote clone:", "unlock all cosmetics", "defaults unlocked", "Spawn() returned None", "could not",
    "no live ResourcePoolManager", "zombie", "failed", "FAILED", "not found", "not bound", "skipped",
    "rejected", "refused on", "crashed", "unreadable", "boost:",
)


def info(msg: str) -> None:
    if enabled or any(k in msg for k in KEEP):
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


def make_option():
    """The BoolOption for build_mod(options=...); its saved value applies as the settings load."""
    global _option
    from mods_base import BoolOption
    _option = BoolOption("Diagnostic logging", False,
                         description="Write the mod's detailed log to the SDK log. Turn it on, reproduce the bug, "
                                     "then send Binaries\\Win32\\Plugins\\unrealsdk.log.",
                         on_change_anytime=lambda option, value: set_enabled(value))
    return _option


def _command(line: str, cmd_len: int) -> None:
    arg = line[cmd_len:].strip().lower()
    if arg in ("on", "off"):
        if _option is not None:
            _option.value = arg == "on"        # through the option, so the setting is saved with the mod's
        else:
            set_enabled(arg == "on")
    else:
        unrealsdk.logging.info(f"{TAG} diagnostic logging is {'on' if enabled else 'off'}; doppeldiag on | off")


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
