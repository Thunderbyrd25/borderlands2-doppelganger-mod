# Targets willow2-mod-manager v3.x, which is built on the shared `mods_base` package
# (the same one used by BL3/WL/BL4's SDKs). This replaces the older `Mods.ModMenu`
# (SDKMod/Hook/RegisterMod) API from the archived bl-sdk/PythonSDK repo — that API
# may still work through a "Legacy Compat" shim, but this is the current, supported
# style, confirmed against the mods_base source (hook.py / mod_factory.py).

import unrealsdk
from mods_base import build_mod, hook
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import dlcbundle  # noqa: F401 -- registers DLC/Doppelganger with the DLC enumerator (hooks) before anything loads our packages
from . import jackbanks  # noqa: F401 -- binds Jack's Wwise banks to his AkEvents once the bundle is installed (doppelbankfix)
from . import digijack  # noqa: F401 -- registers the digi-jack decay/leash hooks
from . import skills  # noqa: F401 -- TPS-only skill events / attributes bridged from Python (doppelskill)
from . import skilltrace  # noqa: F401 -- cast-time skill-system breadcrumbs (doppeltrace)
from . import characterslot
from . import dumpinfo  # noqa: F401 -- registers the doppelclass/doppelfind/doppelspawn console commands

__author__ = "Isaac"
__version__ = "0.0.1"

# TODO: once Doppelganger actually exists as a playable class in-game, gate this
# hook so it only fires for that class. Right now it fires for whatever action
# skill the current character has, which is fine for proving the hook works but
# is not the real behavior.


@hook("WillowGame.ActionSkill:OnActionSkillEnded")
def _on_action_skill_ended(
    obj: UObject,
    args: WrappedStruct,
    ret: None,
    func: BoundFunction,
) -> None:
    # Confirmed via `obj dump BuzzaxeActionSkill_0`: the ActionSkill instance carries
    # a direct MyWillowPC property pointing at the owning WillowPlayerController
    # (MyWillowPawn/MyWillowPlayerPawn give the pawn, if that's needed instead).
    pc = obj.MyWillowPC
    if not characterslot.is_doppelganger(pc):
        return  # a real Gaige/other-character skill ending -- none of our business
    _fire_laser_cone(pc)


def _fire_laser_cone(pc: UObject) -> None:
    """
    Placeholder for Laser Surplus's payout: TPS fires a cone of lasers forward
    on Butt Slam landing. Retargeted here to fire when the action skill ends,
    since BL2 has no slam mechanic to hook.

    Not implemented yet -- this just proves the hook fires. Real damage needs
    one of:
      A) find an existing weapon/skill damage-dealing UFunction via
         `obj dump` in-game and call it with unrealsdk, or
      B) find an existing laser projectile class (unrealsdk.find_object) and
         spawn instances of it in a cone in front of the player.
    Do not trust a guessed object path here -- look it up in-game first.
    """
    unrealsdk.logging.info("[DoppelgangerImport] action skill ended -> laser cone (placeholder, no damage yet)")


build_mod(
    name="Doppelganger Import",
    description=(
        "WIP: brings Jack the Doppelganger (BL:TPS) to BL2. "
        "Currently just the Laser Surplus retarget proof-of-concept -- "
        "no character/skill tree ported yet."
    ),
    auto_enable=True,
    # build_mod() auto-discovers hooks by scanning THIS module's own namespace
    # (inspect.getmembers) for HookType instances -- it does not recurse into
    # imported submodules. `from . import digijack` only puts the name
    # `digijack` (a module object) in scope, not the HookType objects living
    # inside it, so digijack's hooks were silently never enabled. Must list
    # every hook explicitly once any of them live outside this file.
    hooks=(
        _on_action_skill_ended,
        digijack._on_started,
        digijack._on_ended,
        digijack._on_tick,
        digijack._on_skill_tick,
        digijack._on_deferred_skill_time,
        digijack._diag_take_damage,
        digijack._diag_died,
        digijack._suppress_retiring_projectiles,
        *skills.ALL_HOOKS,
        *skilltrace.ALL_HOOKS,
        *characterslot.ALL_HOOKS,
        *dlcbundle.ALL_HOOKS,
    ),
)

# Registers the 7th character slot (WillowGlobals/WillowDownloadableContentManager
# arrays) right away. Per LJBreeze's own notes, if this runs before the engine
# singletons exist the very first character-select build will simply miss it and
# self-correct next time that screen is entered -- see characterslot.py for details.
characterslot.register_doppelganger_slot()
characterslot._import_phase = False
