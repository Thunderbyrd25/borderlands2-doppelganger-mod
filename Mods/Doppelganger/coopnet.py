"""
Co-op messages between a joined Jack and the host (2026-10-06).

A joined player's action skill runs on the host: the cast (digijack) and his Digi-Jacks exist only there. His key
presses happen on his own machine, where `digijack._active` is False and there are no clones, so On My Mark's tap and
the recall hold did nothing for him (co-op survey). Two messages, through the SDK's networking module:

    host -> the caster:  doppel_coop_cast(active)   his cast started / ended, so his copy knows the skill runs
    caster -> host:      doppel_coop_input(kind)    "tap" (On My Mark) or "hold" (recall) while it runs

The host acts only for the player whose cast it is (skills.relay_input checks the sender against the caster).
Without the networking module (an older SDK) nothing is sent and the joined Jack's tap and hold stay inert.
"""
import time

import unrealsdk

TAG = "[Doppelganger] co-op:"

try:
    from networking import broadcast as _broadcast, host as _host, targeted as _targeted
except Exception:  # noqa: BLE001
    _host = _targeted = _broadcast = None

_remote_cast_active = False          # this copy (a client): the host says my cast is running
_remote_cast_changed = 0.0
_remote_total = 0.0                  # the cast's length and what was left when the host last said so
_remote_remaining = 0.0
_remote_at = 0.0                     # monotonic time of that message
NETWORK_FUNCTIONS: list = []
_remote_boost = ""                   # this copy (a client): the Sponsored By boost the host says is on me
_boost_sent: dict = {}               # host: controller path -> the boost last sent


def available() -> bool:
    return _host is not None


def is_client(pc) -> bool:
    try:
        return int(pc.WorldInfo.NetMode) == 3
    except Exception:  # noqa: BLE001
        return False


def remote_cast_active() -> bool:
    return _remote_cast_active


if _host is not None:
    @_host.string_message
    def doppel_coop_input(kind: str) -> None:
        """Runs on the host: a joined Jack pressed the action-skill key while his cast runs."""
        sender = doppel_coop_input.sender
        try:
            pc = sender.Owner if sender is not None else None
        except Exception:  # noqa: BLE001
            pc = None
        from . import skills
        skills.relay_input(pc, kind)

    @_targeted.json_message
    def doppel_coop_cast(active: bool, total: float = 0.0, remaining: float = 0.0) -> None:
        """Runs on the caster's machine: the host started, updated or ended his cast (its clock, for his own HUD bar:
        the cast runs on the host, so his copy has no duration of its own)."""
        global _remote_cast_active, _remote_cast_changed, _remote_total, _remote_remaining, _remote_at
        was = _remote_cast_active
        _remote_cast_active = bool(active)
        _remote_total, _remote_remaining, _remote_at = float(total), float(remaining), time.monotonic()
        if was != _remote_cast_active:
            _remote_cast_changed = _remote_at
            unrealsdk.logging.info(f"{TAG} the host says my cast is {'running' if active else 'over'}"
                                   + (f" ({remaining:.1f}s of {total:.1f}s)" if active else ""))

    @_host.string_message
    def doppel_coop_look(look: str) -> None:
        """Runs on the host: a joined Jack's Digi-Jack colours and heads (his Mods-menu settings, as JSON)."""
        sender = doppel_coop_look.sender
        try:
            pid = int(sender.PlayerID) if sender is not None else None
        except Exception:  # noqa: BLE001
            pid = None
        from . import digijack
        digijack.remote_look_received(pid, look)

    @_broadcast.json_message
    def doppel_coop_clone(pid: int, side: float, x: float, y: float, z: float, colour: str, head: str) -> None:
        """Runs everywhere: the host spawned a Digi-Jack for player `pid` at (x, y, z), on this side, in this look.
        Clients dress the replicated pawn by it (the look and the spawn-in effect are local to each machine)."""
        from . import digijack
        digijack.clone_tag_received(int(pid), float(side), (float(x), float(y), float(z)), str(colour), str(head))

    @_targeted.string_message
    def doppel_coop_boost(maker: str) -> None:
        """Runs on a joined Jack's machine: the Sponsored By boost the host sees on him ("" = none). The boost skills
        run only on the host, so his copy never found one active and his large HUD slot stayed empty."""
        global _remote_boost
        _remote_boost = str(maker)

    @_targeted.json_message
    def doppel_coop_mark(x: float, y: float, z: float) -> None:
        """Runs on a joined Jack's machine: his On My Mark went off at this point (the host throws the grenades; the
        marker, the painter beam and their sounds are local effects, drawn here from his own view)."""
        from . import skills
        skills.remote_mark((float(x), float(y), float(z)))

    @_host.json_message
    def doppel_coop_points(reset: bool, points: int) -> None:
        """Runs on the host: a joined Jack's copy reset his tree (the single-point row was tightened) and/or worked
        out his unspent points under his own settings. Skill points live on the host (the PRI's GeneralSkillPoints,
        spent by ServerUpgradeSkill): his copy's own writes were overwritten and the host refused his spends."""
        sender = doppel_coop_points.sender
        try:
            pc = sender.Owner if sender is not None else None
        except Exception:  # noqa: BLE001
            pc = None
        from . import progression
        progression.remote_points(pc, bool(reset), int(points))

    NETWORK_FUNCTIONS = [doppel_coop_input, doppel_coop_cast, doppel_coop_look, doppel_coop_clone, doppel_coop_boost,
                         doppel_coop_mark, doppel_coop_points]


def send_input(kind: str) -> bool:
    """From the caster's machine. True when sent."""
    if _host is None:
        return False
    try:
        doppel_coop_input(kind)
        return True
    except Exception:  # noqa: BLE001
        return False


def tell_cast(pc, active: bool, total: float = 0.0, remaining: float = 0.0) -> None:
    """From the host: tell a joined caster his cast started / is at / ended (nothing for the host's own player)."""
    if _targeted is None or pc is None:
        return
    try:
        from . import characterslot
        if characterslot.is_local_controller(pc):
            return
        doppel_coop_cast(pc.PlayerReplicationInfo, bool(active), float(total), float(remaining))
    except Exception:  # noqa: BLE001
        pass


def send_look(look: str) -> bool:
    """From a joined Jack's machine: his Digi-Jack look, for the host's copies of his clones."""
    if _host is None:
        return False
    try:
        doppel_coop_look(look)
        return True
    except Exception:  # noqa: BLE001
        return False


def tell_clone(pid: int, side: float, loc, colour: str, head: str) -> None:
    """From the host, at each clone's spawn (only when someone has joined)."""
    if _broadcast is None:
        return
    try:
        doppel_coop_clone(int(pid), float(side), float(loc.X), float(loc.Y), float(loc.Z), str(colour), str(head))
    except Exception:  # noqa: BLE001
        pass


def remote_boost() -> str:
    return _remote_boost


def tell_boost(pc, maker: str) -> None:
    """From the host: a joined Jack's Sponsored By boost, when it changes."""
    if _targeted is None or pc is None:
        return
    try:
        key = pc._path_name()
        if _boost_sent.get(key) == maker:
            return
        doppel_coop_boost(pc.PlayerReplicationInfo, str(maker))
        _boost_sent[key] = maker
    except Exception:  # noqa: BLE001
        pass


def tell_mark(pc, aim) -> None:
    """From the host: a joined Jack's On My Mark point, for his marker and beam."""
    if _targeted is None or pc is None:
        return
    try:
        doppel_coop_mark(pc.PlayerReplicationInfo, float(aim[0]), float(aim[1]), float(aim[2]))
    except Exception:  # noqa: BLE001
        pass


def send_points(reset: bool, points: int) -> bool:
    """From a joined Jack's machine: reset his tree on the host (reset) and set his unspent points there."""
    if _host is None:
        return False
    try:
        doppel_coop_points(bool(reset), int(points))
        return True
    except Exception:  # noqa: BLE001
        return False


def remote_clock():
    """(total, remaining now) of this client's cast as the host last said, counted down since; None when not running."""
    if not _remote_cast_active or _remote_total <= 0.0:
        return None
    return _remote_total, max(0.0, _remote_remaining - (time.monotonic() - _remote_at))


def reset() -> None:
    """A new world: no cast of mine is running."""
    global _remote_cast_active, _remote_boost
    _remote_cast_active = False
    _remote_boost = ""
    _boost_sent.clear()
