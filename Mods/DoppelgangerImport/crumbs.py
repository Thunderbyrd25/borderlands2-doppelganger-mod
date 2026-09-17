"""
DIAGNOSTIC: breadcrumbs that survive a hard kill. unrealsdk.log is buffered (its last few KB never
reach the disk when the game is killed while hung -- 2026-09-14 and again 2026-09-15 with the
main-menu freeze), so these lines go to Binaries/Win32/Plugins/doppel_crumbs.log with an open /
write / close per line. ENABLED = False makes crumb() a no-op.
"""
import os
import time

ENABLED = False           # on for the 2026-09-15 menu freeze / map-load crash hunts; the heartbeat writes a line every 5 s
PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "Binaries", "Win32", "Plugins", "doppel_crumbs.log")
_t0 = time.monotonic()
_last_beat = 0.0


def crumb(msg: str) -> None:
    if not ENABLED:
        return
    try:
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} +{time.monotonic() - _t0:8.1f}s  {msg}\n")
    except Exception:
        pass


def heartbeat(where: str, every: float = 5.0) -> None:
    """crumb() at most once per `every` seconds -- from a tick, to date the last frame that ran."""
    global _last_beat
    now = time.monotonic()
    if now - _last_beat >= every:
        _last_beat = now
        crumb(f"tick {where}")


crumb("---- session start ----")
