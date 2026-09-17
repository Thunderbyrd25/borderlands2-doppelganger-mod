"""
perf.py; what the mod's Python costs per second (`doppelperf`).

Every hook the mod registers is wrapped at import (perf.instrument) so its calls and wall time are
counted per hook; the per-frame ticks book their sub-steps through `section()`. `doppelperf` prints
the window since the last reset sorted by ms per second: calls/s, ms/s, mean and worst call, so the
hooks that sit on busy engine paths (Behavior_* nodes of every AI graph, TakeDamage, dialog) show
up with real numbers instead of guesses. `doppelperf reset` starts a new window, `doppelperf off`
stops counting (the wrappers stay, one perf_counter pair per call).

Written for the performance pass of 2026-09-15.
"""
import time

import unrealsdk
from unrealsdk.commands import add_command

TAG = "[Doppelganger] perf:"
ENABLED = False           # `doppelperf on` for a session's numbers; off for release (2026-09-17)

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
    """Book the time since t0 under `name`; returns now, so sections chain: t = perf.section("x", t)."""
    now = time.perf_counter()
    if ENABLED:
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
            if not ENABLED:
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


def _command(line: str, cmd_len: int) -> None:
    global ENABLED
    arg = line[cmd_len:].strip().lower()
    if arg == "reset":
        reset()
        unrealsdk.logging.info(f"{TAG} window reset")
    elif arg == "off":
        ENABLED = False
        unrealsdk.logging.info(f"{TAG} off")
    elif arg == "on":
        ENABLED = True
        reset()
        unrealsdk.logging.info(f"{TAG} on, window reset")
    else:
        try:
            top = int(arg) if arg else 30
        except ValueError:
            top = 30
        unrealsdk.logging.info(f"{TAG} " + report(top))


add_command("doppelperf", _command)
