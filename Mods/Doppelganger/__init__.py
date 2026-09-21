# Targets willow2-mod-manager v3.x, which is built on the shared `mods_base` package
# (the same one used by BL3/WL/BL4's SDKs). This replaces the older `Mods.ModMenu`
# (SDKMod/Hook/RegisterMod) API from the archived bl-sdk/PythonSDK repo; that API
# may still work through a "Legacy Compat" shim, but this is the current, supported
# style, confirmed against the mods_base source (hook.py / mod_factory.py).

from mods_base import build_mod

# Jack's game files are built from the player's own TPS / BL2 files (assets.py): what registration
# needs is built right here, before anything below opens a package; the rest in the background.
from . import assets
try:
    _assets_note = assets.startup()
except Exception:  # noqa: BLE001
    import traceback as _tb
    _assets_note = "asset build failed: " + _tb.format_exc().splitlines()[-1]
import unrealsdk as _unrealsdk
_unrealsdk.logging.info(f"[Doppelganger] assets: {_assets_note}")

from . import dlcbundle  # noqa: F401  registers DLC/Doppelganger with the DLC enumerator (hooks) before anything loads our packages
from . import jackbanks  # noqa: F401  binds Jack's Wwise banks to his AkEvents once the bundle is installed (doppelbankfix)
from . import digijack  # noqa: F401  registers the digi-jack decay/leash hooks
from . import skills  # noqa: F401  TPS-only skill events / attributes bridged from Python (doppelskill)
from . import characterslot
from . import classmods  # noqa: F401  Jack's class mods: class binding, drop pools, save asset libraries (doppelcom)
from . import perf  # noqa: F401  per-hook / per-tick cost of the mod's Python (doppelperf)
from . import playertick  # the one POST PlayerTick hook (skills, mesh swap, wrist lasers)
from . import customs  # noqa: F401  Jack's heads and skins (doppelcustom)
from . import netdiag  # noqa: F401  multiplayer join trace (doppelnet)

__author__ = "Isaac"
__version__ = "0.9.2"

HOOKS = (
    digijack._on_started,
    digijack._on_ended,
    digijack._on_tick,
    digijack._on_remote_clone_begin,
    digijack._on_skill_tick,
    digijack._on_deferred_skill_time,
    digijack._diag_take_damage,
    digijack._diag_died,
    digijack._suppress_retiring_projectiles,
    *playertick.ALL_HOOKS,
    *skills.ALL_HOOKS,
    *characterslot.ALL_HOOKS,
    *dlcbundle.ALL_HOOKS,
    *classmods.ALL_HOOKS,
)
perf.instrument(HOOKS)      # wraps each callback with a timer before the mod enables them

build_mod(
    name="Doppelganger",
    description=(
        "Brings Jack the Doppelganger (BL:TPS) to BL2: a 7th character slot with Jack's "
        "body, voice, skill trees and Digi-Jack action skill. Laser Surplus fires on a grenade throw. "
        "Jack's files are built from your own Pre-Sequel install on first launch (doppelsetup status). "
        f"Assets: {_assets_note}"
    ),
    auto_enable=True,
    # build_mod() auto-discovers hooks by scanning THIS module's own namespace
    # (inspect.getmembers) for HookType instances; it does not recurse into
    # imported submodules. `from . import digijack` only puts the name
    # `digijack` (a module object) in scope, not the HookType objects living
    # inside it, so digijack's hooks were silently never enabled. Must list
    # every hook explicitly once any of them live outside this file.
    hooks=HOOKS,
    options=[customs.make_option()],
)

# Registers the 7th character slot (WillowGlobals/WillowDownloadableContentManager
# arrays) right away. Per LJBreeze's own notes, if this runs before the engine
# singletons exist the very first character-select build will simply miss it and
# self-correct next time that screen is entered; see characterslot.py for details.
if assets.restart_needed:
    # the engine's package cache only knows files present at startup: the roster package was just
    # written, so registering now would leave a class the game cannot load. Next launch.
    _unrealsdk.logging.info("[Doppelganger] assets: new game files this launch; the character slot registers on the next start")
elif not assets.import_files_present():
    # TPS not found or the build failed: the roster package is not there, and a runtime-built roster
    # would list a Jack nothing can load
    _unrealsdk.logging.info("[Doppelganger] assets: Jack's files are not built; the character slot stays off (doppelsetup status)")
else:
    characterslot.register_doppelganger_slot()
characterslot._import_phase = False
