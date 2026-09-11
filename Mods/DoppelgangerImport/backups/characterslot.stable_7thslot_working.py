# Adds "Doppelganger" as a genuine 7th roster slot on the character-select screen,
# rather than replacing an existing Vault Hunter (the approach every other BL2 custom
# class mod we could find actually uses).
#
# Reverse-engineered tonight from decompiled WillowGame.upk source (UE Explorer) plus
# a real, shipped example -- Gaige's own DLC registration data, pulled directly out of
# DLC/Tulip/Compat/Content/Tulip_Startup_SF.upk with UPK Explorer. The chain:
#
#   WillowGlobals (singleton)
#     .PlayerNameIdentifiers[]   <- THE roster GetUISortedValidPlayerNameIdentifiers() reads
#            PlayerNameIdentifierDefinition
#                .CharacterClassId -> PlayerClassIdentifierDefinition (also in WillowGlobals.PlayerClassIdentifiers[])
#                       .DlcCharacterDef -> DownloadableCharacterDefinition
#   WillowDownloadableContentManager (singleton, licensing registry)
#     .ContentPackages[]  <- DownloadablePackageDefinition
#     .AllContent[]       <- DownloadableCharacterDefinition
#     .Characters[]       <- DownloadableCharacterDefinition
#              DownloadableCharacterDefinition.PackageDef -> DownloadablePackageDefinition
#
# Gaige's real values (ClassName="Mechromancer", PackageId=2, PackageMask=1, etc.) were
# used as the template for every field below. What's NOT done yet, on purpose, per the
# "no mesh switching yet" scope: no PlayerClassDefinition (the actual pawn/skill-tree
# object -- only needed once someone actually launches a save with this class, not for
# the slot to appear/be selectable), no class mod item pools, no skins, no DefaultSaveGame.
# Portrait/icon art currently points at Gaige's own real Swf assets as harmless,
# known-working placeholders -- expect Gaige's face until real art is imported.
#
# CONFIRMED IN-GAME: registering once at mod import is NOT enough. WillowGlobals gets
# reset/rebuilt on each level transition into a fresh session (e.g. quitting to main
# menu and starting a New Game wipes PlayerNameIdentifiers back down to just the real
# entries) -- a one-time registration doesn't survive that. So registration is re-run
# from a PRE-hook on the actual roster-building functions themselves, immediately
# before each read, in addition to the one-time run at import (which still helps for
# anything that doesn't go through those two functions).

import unrealsdk
from unrealsdk import construct_object, find_all
from unrealsdk.commands import add_command
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct
from mods_base import hook

_PACKAGE_NAME = "GD_Doppelganger_Package"
_PACKAGE_DEF_NAME = "PackageDef_Doppelganger"
_CHARACTER_DEF_NAME = "CharacterDef_Doppelganger"
_CLASS_ID_NAME = "PlayerClassId_Doppelganger"
_NAME_ID_NAME = "PlayerNameId_Doppelganger"

# Anything matching one of these object names is "ours" -- used by the licensing-check
# hooks below to force a "yes, licensed/ownable" answer only for our own fake DLC content,
# leaving every real DLC's actual licensing checks completely untouched.
_OUR_OBJECT_NAMES = {_PACKAGE_DEF_NAME, _CHARACTER_DEF_NAME}


def _is_ours(obj: UObject | None) -> bool:
    return obj is not None and obj.Name in _OUR_OBJECT_NAMES


def _get_willow_globals() -> UObject | None:
    # find_all() can return more than one WillowGlobals-typed object in memory (e.g. the
    # class default object) -- confirmed the hard way: blindly taking the first match
    # gave us an instance whose PlayerNameIdentifiers held one bogus entry
    # ("SkeletalMeshActor_7"), not the real six-character roster. Pick the instance that
    # actually looks like the live singleton -- the one already holding several entries.
    candidates = list(unrealsdk.find_all("WillowGlobals"))
    unrealsdk.logging.info(
        f"[DoppelgangerImport] found {len(candidates)} WillowGlobals instance(s): "
        f"{[len(c.PlayerNameIdentifiers) for c in candidates]} PlayerNameIdentifiers entries each."
    )
    real = [c for c in candidates if len(c.PlayerNameIdentifiers) >= 4]
    if real:
        return real[0]
    return candidates[0] if candidates else None


def _get_dlc_manager() -> UObject | None:
    candidates = list(unrealsdk.find_all("WillowDownloadableContentManager"))
    unrealsdk.logging.info(
        f"[DoppelgangerImport] found {len(candidates)} WillowDownloadableContentManager instance(s): "
        f"{[len(c.Characters) for c in candidates]} Characters entries each."
    )
    real = [c for c in candidates if len(c.Characters) >= 1]
    if real:
        return real[0]
    return candidates[0] if candidates else None


def _safe_find_object(cls: str, name: str) -> UObject | None:
    """find_object() raises ValueError if the object isn't resident in memory -- a bad
    or not-yet-loaded path here shouldn't take down the whole mod, just leave that one
    field blank."""
    try:
        return unrealsdk.find_object(cls, name)
    except ValueError:
        unrealsdk.logging.warning(f"[DoppelgangerImport] couldn't find {cls} '{name}', leaving blank.")
        return None


def register_doppelganger_slot() -> None:
    """
    Idempotent: safe to call more than once (e.g. mod disable/re-enable). Checks for
    our own objects by name before constructing/registering anything new.
    """
    willow_globals = _get_willow_globals()
    dlc_manager = _get_dlc_manager()

    if willow_globals is None or dlc_manager is None:
        unrealsdk.logging.error(
            "[DoppelgangerImport] could not find WillowGlobals/WillowDownloadableContentManager "
            "-- character slot NOT registered. If this happens on every load, this registration "
            "call is running before the engine singletons exist and needs to move to a hook "
            "instead of running at import time."
        )
        return

    existing = next(
        (c for c in willow_globals.PlayerNameIdentifiers if c is not None and c.Name == _NAME_ID_NAME),
        None,
    )
    if existing is not None:
        unrealsdk.logging.info("[DoppelgangerImport] character slot already registered, skipping.")
        return

    pkg = construct_object("Package", None, _PACKAGE_NAME)

    package_def = construct_object("DownloadablePackageDefinition", pkg, _PACKAGE_DEF_NAME)
    # PackageId/PackageMask/SeasonPassId are unused, clearly-out-of-range placeholders --
    # real licensing checks against these are bypassed entirely by the hooks below, so
    # these values only matter if something logs/displays them.
    package_def.PackageId = 9001
    package_def.PackageMask = 0
    package_def.PackageDisplayName = "Doppelganger"
    package_def.DLCName = "Doppelganger"
    package_def.SeasonPassId = 0

    character_def = construct_object("DownloadableCharacterDefinition", pkg, _CHARACTER_DEF_NAME)
    character_def.PackageDef = package_def
    character_def.ContentId = 1
    character_def.LicenseMask = 1
    character_def.ContentDisplayName = "Doppelganger"

    class_id_def = construct_object("PlayerClassIdentifierDefinition", pkg, _CLASS_ID_NAME)
    class_id_def.ClassName = "Doppelganger"
    class_id_def.LocalizedClassName = "DOPPELGANGER"
    class_id_def.LocalizedClassNameNonCaps = "Doppelganger"
    class_id_def.StatPlayerFirstSkillPoint = "STAT_PLAYER_FIRST_SKILL_POINT_CLASS_DOPPELGANGER"
    class_id_def.DlcCharacterDef = character_def
    # Class mod pools / CharacterCustomizations deliberately left empty for now --
    # no Doppelganger-specific itemization or skins exist yet.

    name_id_def = construct_object("PlayerNameIdentifierDefinition", pkg, _NAME_ID_NAME)
    name_id_def.CharacterName = "Jack"
    name_id_def.LocalizedCharacterName = "Jack"
    name_id_def.LocalizedCharacterDescription = "Handsome Jack's body double -- a decoy with a laser and a grudge."
    # Matches the real TPS class-select card exactly (action skill name + combat style).
    name_id_def.LocalizedActionSkillDescription = "Expendable Assets"
    name_id_def.LocalizedPreferredWeaponDescription = "Doppelganger with Digi-Jack support."
    name_id_def.XlastCharacterIdOffset = 6
    name_id_def.CharacterClassId = class_id_def
    name_id_def.UISortOrder = 6
    name_id_def.GFxActionSkillHasBar = True
    # DefaultSaveGame intentionally left None -- no starting-inventory profile exists yet.
    # Portrait/icon art: reusing Gaige's own real, known-working Swf assets as placeholders
    # so nothing references a nonexistent path. Expect to see Gaige's face until real art
    # is imported for Doppelganger.
    #
    # This runs very early (mod import, before the game's own DLC scan finishes), so
    # Gaige's own DLC content file isn't necessarily loaded into memory yet -- find_object
    # only finds objects already resident, it doesn't load anything. load_package() blocks
    # until a package is actually loaded, but loading the container file's own top-level
    # name ("Tulip_Startup_SF") didn't pull these UI sub-packages in -- they're apparently
    # independently-named streamable packages in their own right (matching LJBreeze's note
    # about registering things "under Tulip's [DlcSeekFreePackages]"), not just folders you
    # only reach through the containing file. Load each one directly instead.
    for _pkg_name in (
        "UI_Tulip_CharacterPortraits",
        "UI_Tulip_CharacterIcons",
        "UI_Tulip_HUD_AAIcon",
        "UI_Tulip_HUD_AABar",
    ):
        try:
            unrealsdk.load_package(_pkg_name)
        except ValueError:
            unrealsdk.logging.warning(
                f"[DoppelgangerImport] could not load {_pkg_name} -- placeholder portrait/icon "
                "art referencing it will be left blank instead of crashing the mod."
            )

    name_id_def.StatusMenuGFxPortrait = _safe_find_object(
        "SwfMovie", "UI_Tulip_CharacterPortraits.Mechromancer"
    )
    name_id_def.CharacterIconSwfMovie = _safe_find_object(
        "SwfMovie", "UI_Tulip_CharacterIcons.MechromancerIcon"
    )
    name_id_def.CoopCharacterIconSwfMovie = _safe_find_object(
        "SwfMovie", "UI_Tulip_HUD_AAIcon.Coop-mechromancer-icon"
    )
    name_id_def.GFxActionSkillStartExternalClip = _safe_find_object(
        "SwfMovie", "UI_Tulip_HUD_AABar.Mechromancer"
    )
    name_id_def.GFxActionSkillPortrait = _safe_find_object(
        "SwfMovie", "UI_Tulip_HUD_AAIcon.Coop-mechromancer-icon"
    )
    name_id_def.DlcCharDef = character_def

    # Append into WillowGlobals's two master arrays. WrappedArray supports in-place
    # .append() directly (confirmed against unrealsdk's own type stubs) -- using that
    # instead of read-list-then-reassign removes any doubt about whether whole-array
    # property reassignment round-trips correctly back into the live UE object.
    willow_globals.PlayerClassIdentifiers.append(class_id_def)
    willow_globals.PlayerNameIdentifiers.append(name_id_def)

    # Register into WillowDownloadableContentManager's licensing collections, mirroring
    # exactly what LJBreeze described doing for their own Nisha-in-BL2 mod.
    dlc_manager.ContentPackages.append(package_def)
    dlc_manager.AllContent.append(character_def)
    dlc_manager.Characters.append(character_def)

    unrealsdk.logging.info(
        "[DoppelgangerImport] registered Doppelganger as a 7th character slot "
        "(placeholder art/itemization -- Gaige's portrait will show for now)."
    )


def _dopplecheck_command(line: str, cmd_len: int) -> None:
    """
    Console command: `dopplecheck`. Prints live diagnostic state and re-runs
    registration on demand -- lets us test whether re-registering *after* the game's
    own DLC scan has fully finished (rather than at mod-import time, which runs too
    early) actually gets the slot to appear, without needing to relaunch the game.
    """
    willow_globals = _get_willow_globals()
    dlc_manager = _get_dlc_manager()

    if willow_globals is None or dlc_manager is None:
        unrealsdk.logging.error("[dopplecheck] WillowGlobals/WillowDownloadableContentManager not found.")
        return

    names_present = [c.Name for c in willow_globals.PlayerNameIdentifiers if c is not None]
    unrealsdk.logging.info(f"[dopplecheck] PlayerNameIdentifiers ({len(names_present)}): {names_present}")
    unrealsdk.logging.info(f"[dopplecheck] our entry present: {_NAME_ID_NAME in names_present}")

    unrealsdk.logging.info("[dopplecheck] re-running register_doppelganger_slot()...")
    register_doppelganger_slot()

    names_present = [c.Name for c in willow_globals.PlayerNameIdentifiers if c is not None]
    unrealsdk.logging.info(f"[dopplecheck] PlayerNameIdentifiers after re-run ({len(names_present)}): {names_present}")


add_command("dopplecheck", _dopplecheck_command)


# --- Licensing-check overrides -----------------------------------------------------
#
# WillowGFxLobbyLoadCharacter.extLoadCharacterLobbyReady() and
# CharacterSelectionReduxGFxMovie.BuildCharacterList() both filter the roster down to
# only entries whose DLC content is licensed/purchasable, checking (among others)
# DlcCharacterDef.CanPlayAs() and CharacterSelectionReduxGFxMovie.GetHasPurchaseInfoForDlc().
# Our fake DLC package was never actually "purchased" through Steam/SHiFT, so these
# native checks would fail and our slot would get silently removed from the roster.
# Force them to report "yes" specifically for our own objects (matched by name, since
# UObject equality is unreliable in this SDK -- confirmed earlier this session), leaving
# every real DLC's own licensing checks completely untouched.


@hook("WillowGame.DownloadableCharacterDefinition:CanPlayAs", Type.PRE)
def _force_can_play_as(
    obj: UObject,
    args: WrappedStruct,
    ret: bool,
    func: BoundFunction,
) -> tuple[type[Block], bool] | None:
    if _is_ours(obj):
        return Block, True
    return None


@hook("WillowGame.DownloadableContentDefinition:IsLicensed", Type.PRE)
def _force_content_licensed(
    obj: UObject,
    args: WrappedStruct,
    ret: bool,
    func: BoundFunction,
) -> tuple[type[Block], bool] | None:
    if _is_ours(obj):
        return Block, True
    return None


@hook("WillowGame.DownloadableContentDefinition:IsInstalled", Type.PRE)
def _force_content_installed(
    obj: UObject,
    args: WrappedStruct,
    ret: bool,
    func: BoundFunction,
) -> tuple[type[Block], bool] | None:
    if _is_ours(obj):
        return Block, True
    return None


@hook("WillowGame.DownloadableContentDefinition:CanConsume", Type.PRE)
def _force_content_can_consume(
    obj: UObject,
    args: WrappedStruct,
    ret: bool,
    func: BoundFunction,
) -> tuple[type[Block], bool] | None:
    if _is_ours(obj):
        return Block, True
    return None


@hook("WillowGame.WillowDownloadableContentManager:IsPackageFullyLicensed", Type.PRE)
def _force_package_licensed(
    obj: UObject,
    args: WrappedStruct,
    ret: bool,
    func: BoundFunction,
) -> tuple[type[Block], bool] | None:
    if _is_ours(args.DownloadablePackageDef):
        return Block, True
    return None


@hook("WillowGame.WillowDownloadableContentManager:IsPackageFullyInstalled", Type.PRE)
def _force_package_installed(
    obj: UObject,
    args: WrappedStruct,
    ret: bool,
    func: BoundFunction,
) -> tuple[type[Block], bool] | None:
    if _is_ours(args.DownloadablePackageDef):
        return Block, True
    return None


@hook("WillowGame.WillowDownloadableContentManager:IsContentLicensed", Type.PRE)
def _force_dlc_content_licensed(
    obj: UObject,
    args: WrappedStruct,
    ret: bool,
    func: BoundFunction,
) -> tuple[type[Block], bool] | None:
    if _is_ours(args.DownloadableContentDef):
        return Block, True
    return None


@hook("WillowGame.WillowDownloadableContentManager:IsContentInstalled", Type.PRE)
def _force_dlc_content_installed(
    obj: UObject,
    args: WrappedStruct,
    ret: bool,
    func: BoundFunction,
) -> tuple[type[Block], bool] | None:
    if _is_ours(args.DownloadableContentDef):
        return Block, True
    return None


@hook("WillowGame.CharacterSelectionReduxGFxMovie:GetHasPurchaseInfoForDlc", Type.PRE)
def _force_has_purchase_info(
    obj: UObject,
    args: WrappedStruct,
    ret: bool,
    func: BoundFunction,
) -> tuple[type[Block], bool] | None:
    if _is_ours(args.DlcDef):
        return Block, True
    return None





# --- Re-register right before every roster read --------------------------------------
#
# Confirmed in-game: WillowGlobals.PlayerNameIdentifiers gets reset on each level
# transition into a fresh session, so the one-time import-time registration doesn't
# survive to the moment the roster actually gets read. GetUISortedValidPlayerNameIdentifiers()
# is the single shared native call both WillowGFxLobbyLoadCharacter and
# CharacterSelectionReduxGFxMovie funnel through to build it -- hooking this one function
# covers both call sites. Re-running registration here, every time, right before the
# native body reads the array, means it doesn't matter whether/how often WillowGlobals
# gets reset elsewhere.


@hook("WillowGame.WillowGlobals:GetUISortedValidPlayerNameIdentifiers", Type.PRE)
def _reregister_before_roster_read(
    obj: UObject,
    args: WrappedStruct,
    ret: None,
    func: BoundFunction,
) -> None:
    register_doppelganger_slot()


# --- Diagnostics --------------------------------------------------------------------
#
# Logging the actual output (a POST_UNCONDITIONAL hook, so it fires whether or not it
# "blocked") tells us definitively whether "Jack" makes it into the post-filter list at
# all, separating "never got registered", "registered but filtered out by a licensing
# check we haven't hooked", and "in the list, but the UI itself isn't rendering it for
# some other reason" -- rather than guessing further.


@hook("WillowGame.WillowGlobals:GetUISortedValidPlayerNameIdentifiers", Type.POST_UNCONDITIONAL)
def _debug_log_roster(
    obj: UObject,
    args: WrappedStruct,
    ret: None,
    func: BoundFunction,
) -> None:
    try:
        names = [n.CharacterName if n is not None else "<none>" for n in args.OutPlayerNameIdentifiers]
    except Exception as e:  # noqa: BLE001 -- diagnostic only, never let this crash the hook
        names = f"<error reading OutPlayerNameIdentifiers: {e}>"
    unrealsdk.logging.info(f"[DoppelgangerImport] roster after GetUISortedValidPlayerNameIdentifiers: {names}")


ALL_HOOKS = (
    _force_can_play_as,
    _force_content_licensed,
    _force_content_installed,
    _force_content_can_consume,
    _force_package_licensed,
    _force_package_installed,
    _force_dlc_content_licensed,
    _force_dlc_content_installed,
    _force_has_purchase_info,
    _reregister_before_roster_read,
    _debug_log_roster,
)
