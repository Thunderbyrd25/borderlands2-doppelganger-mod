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
# Portrait/icon art is now REAL Doppelganger art ported from TPS -- see the comment further
# down where it's assigned for the full provenance/path details.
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
_PLAYER_CLASS_DEF_NAME = "Doppelganger"
_SAVE_GAME_NAME = "Profile_Doppelganger"
_CHARACTER_NAME = "Jack"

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
    #
    # Portrait/icon art: REAL Doppelganger assets, ported directly from Borderlands: The
    # Pre-Sequel's own files (Jack's internal DLC codename there is "Quince" -- also
    # explains the mysterious "CharTextures_quince" TFC mismatch from earlier tonight's
    # texture investigation, before we knew that). Sourced from
    # DLC/Quince/Compat/Content/Quince_Startup_SF.upk via UPK Explorer (each SwfMovie plus
    # its companion Texture2D thumbnail, which the reference-remap step required), imported
    # into a copy of Gaige's Tulip_Startup_SF.upk (to get a valid package shell), then saved
    # and moved to WillowGame/CookedPCConsole/GD_Doppelganger_UI.upk. The import preserved
    # TPS's own nested-package names rather than consolidating them, hence the mixed paths
    # below.
    #
    # find_object() only finds objects already resident in memory -- load_package() blocks
    # until a package is actually loaded. Gaige's nested UI package names worked as
    # load_package() targets because Gearbox explicitly registered them as independent
    # seekfree packages in BL2's own package index. Our nested packages were never
    # registered anywhere like that -- they're just sub-objects inside our own file that
    # nothing points to by those names, so loading them by name silently finds nothing
    # (no error, just an empty result). Load by the actual FILE name instead, which BL2
    # can resolve via a normal directory scan since it's sitting in CookedPCConsole.
    try:
        unrealsdk.load_package("GD_Doppelganger_UI")
    except ValueError:
        unrealsdk.logging.warning(
            "[DoppelgangerImport] could not load GD_Doppelganger_UI -- portrait/icon art "
            "will be left blank instead of crashing the mod."
        )

    name_id_def.StatusMenuGFxPortrait = _safe_find_object("SwfMovie", "UI_Doppelganger.Jack")
    name_id_def.CharacterIconSwfMovie = _safe_find_object(
        "SwfMovie", "UI_CharacterIcons.Handsomejack_Icon"
    )
    name_id_def.CoopCharacterIconSwfMovie = _safe_find_object(
        "SwfMovie", "UI_HUD_CharacterIcons.Coop-handsomejack-icon"
    )
    name_id_def.GFxActionSkillStartExternalClip = _safe_find_object(
        "SwfMovie", "UI_HUD_Qu_AAIcons.AA-HandsomeJack"
    )
    # Mirrors Gaige's own pattern: GFxActionSkillPortrait reuses the coop icon, not the AA one.
    name_id_def.GFxActionSkillPortrait = _safe_find_object(
        "SwfMovie", "UI_HUD_CharacterIcons.Coop-handsomejack-icon"
    )
    name_id_def.DlcCharDef = character_def

    # --- PlayerClassDefinition: placeholder pawn/skill-tree, deliberately reusing Gaige's ---
    #
    # This is the "real" gameplay definition (mesh archetype + skill tree) that only
    # matters once someone actually tries to launch a save as this class -- not needed for
    # the roster slot to appear/be selectable, which is why it was skipped until now.
    # Deliberately using Gaige's own PawnArchetypePath/SkillTreePath as a placeholder here
    # (same strategy LJBreeze used for Nisha -- "she's on gaige's skeleton right now") to
    # get something launchable before tackling a real Doppelganger mesh/texture import,
    # which is a separate, historically much more fragile piece of work.
    #
    # Built from a template_obj copy of Gaige's real CharClass_Mechromancer object (found
    # via UPK Explorer in Tulip_Startup_SF.upk, type-searched as PlayerClassDefinition,
    # since it isn't in her streaming file) -- this copies every property she has
    # (cooldown pools, input context, camera/sprint settings, etc.) without needing to
    # hand-transcribe each one, then only CharacterNameId gets overridden to point back at
    # our own PlayerNameIdentifierDefinition instead of hers.
    #
    # Named literally "Doppelganger" (matching PlayerClassIdentifierDefinition.ClassName) --
    # doesn't seem to matter for the flow confirmed below, but harmless and might matter
    # for some other lookup path (e.g. loading an existing save by class-name string) we
    # haven't exercised yet.
    #
    # CONFIRMED IN-GAME: naming this object correctly was NOT enough on its own -- picking
    # Jack and starting a new game silently loaded as Axton instead. Traced through
    # WillowPlayerController.ClientPublishCachedSaveGameToPRI(): it reads
    # GetCachedSaveGame().PlayerClassDefinition directly, no name-based lookup at all. For
    # a brand new character, that cached save gets seeded from
    # PlayerNameIdentifierDefinition.DefaultSaveGame -- which was deliberately left None
    # earlier ("no starting-inventory profile exists yet"), so there was nothing to pull a
    # class from at all. That's the actual fix: build a PlayerSaveGame (cloned from
    # Gaige's own Profile_Mechromancer template, same trick as the class definition) with
    # its PlayerClassDefinition pointed at ours, and wire it up as DefaultSaveGame below.
    try:
        unrealsdk.load_package("GD_Tulip_Mechromancer")
    except ValueError:
        unrealsdk.logging.warning(
            "[DoppelgangerImport] could not load GD_Tulip_Mechromancer -- can't build a "
            "placeholder PlayerClassDefinition without Gaige's CharClass_Mechromancer as a template."
        )
    try:
        unrealsdk.load_package("GD_TulipPackageDef")
    except ValueError:
        unrealsdk.logging.warning(
            "[DoppelgangerImport] could not load GD_TulipPackageDef -- can't build a "
            "placeholder PlayerSaveGame without Gaige's Profile_Mechromancer as a template."
        )

    gaige_class_def = _safe_find_object(
        "PlayerClassDefinition", "GD_Tulip_Mechromancer.Character.CharClass_Mechromancer"
    )
    gaige_save_game = _safe_find_object(
        "PlayerSaveGame", "GD_TulipPackageDef.Profiles.Profile_Mechromancer"
    )
    if gaige_class_def is not None:
        player_class_def = construct_object(
            "PlayerClassDefinition", pkg, "Doppelganger", template_obj=gaige_class_def
        )
        player_class_def.CharacterNameId = name_id_def

        if gaige_save_game is not None:
            default_save_game = construct_object(
                "PlayerSaveGame", pkg, "Profile_Doppelganger", template_obj=gaige_save_game
            )
            default_save_game.PlayerClassDefinition = player_class_def
            name_id_def.DefaultSaveGame = default_save_game
        else:
            unrealsdk.logging.error(
                "[DoppelgangerImport] Gaige's Profile_Mechromancer not found -- Doppelganger "
                "will still fall back to the default class when starting a new game."
            )
    else:
        unrealsdk.logging.error(
            "[DoppelgangerImport] Gaige's CharClass_Mechromancer not found -- Doppelganger "
            "will appear on the roster but likely can't actually be launched yet."
        )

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


# --- Force GetDefaultPlayerSaveGame() to return our own PlayerSaveGame for "Jack" ----
#
# CONFIRMED IN-GAME: even with PlayerNameIdentifierDefinition.DefaultSaveGame wired up
# correctly, picking Jack and starting a new game still silently fell back to whatever
# was previously loaded. Traced through WillowPlayerController.LoadGame(): for a "default
# <Name>" load, it calls WillowGlobals.GetDefaultPlayerSaveGame(CharacterName) -- a NATIVE
# function, so its internals aren't visible to us, but the symptom (silent no-op, no
# crash, stale state left in place) matches it returning none for "Jack" rather than
# actually finding our PlayerNameIdentifierDefinition and reading its DefaultSaveGame.
# Rather than keep guessing at why the native lookup doesn't find it, just bypass it
# entirely for our own character name and hand back the PlayerSaveGame we already built.


@hook("WillowGame.WillowGlobals:GetDefaultPlayerSaveGame", Type.PRE)
def _force_default_save_game(
    obj: UObject,
    args: WrappedStruct,
    ret: UObject,
    func: BoundFunction,
) -> tuple[type[Block], UObject] | None:
    unrealsdk.logging.info(
        f"[DoppelgangerImport] GetDefaultPlayerSaveGame called with CharacterName={args.CharacterName!r}"
    )
    if args.CharacterName == _CHARACTER_NAME:
        save_game = _safe_find_object("PlayerSaveGame", f"{_PACKAGE_NAME}.{_SAVE_GAME_NAME}")
        unrealsdk.logging.info(f"[DoppelgangerImport] our save_game lookup result: {save_game}")
        if save_game is not None:
            return Block, save_game
    return None


# --- Force PlayerIsLicensedToSaveGame() to pass for our own save game -----------------
#
# CONFIRMED IN-GAME: even with GetDefaultPlayerSaveGame() correctly returning our save
# game, actual gameplay spawn still fell back to Axton. Traced through
# WillowPlayerController.ClientApplySaveGame() -- the function that actually kicks off
# the real pawn-loading process on entering the level -- which re-fetches the cached save
# game and gates the whole thing on PlayerIsLicensedToSaveGame(SaveGame). If that fails,
# it falls into ServerPlayerSelectClass("") (an empty string), which evidently resolves
# to the default class. Force it to pass for our own save game specifically.


@hook("WillowGame.WillowPlayerController:PlayerIsLicensedToSaveGame", Type.PRE)
def _force_licensed_to_save_game(
    obj: UObject,
    args: WrappedStruct,
    ret: bool,
    func: BoundFunction,
) -> tuple[type[Block], bool] | None:
    save_game_name = args.SaveGame.Name if args.SaveGame is not None else "<none>"
    class_name = None
    if args.SaveGame is not None and args.SaveGame.PlayerClassDefinition is not None:
        class_name = args.SaveGame.PlayerClassDefinition.Name
    unrealsdk.logging.info(
        f"[DoppelgangerImport] PlayerIsLicensedToSaveGame called with SaveGame={save_game_name!r}, "
        f"PlayerClassDefinition={class_name!r}"
    )
    # Match on PlayerClassDefinition's name, not the save game's own name -- CONFIRMED
    # in-game that the save game object gets cloned somewhere between caching and this
    # check (shows up here as an auto-named "PlayerSaveGame_22" or similar), but the
    # PlayerClassDefinition reference itself survives the clone intact.
    if (
        args.SaveGame is not None
        and args.SaveGame.PlayerClassDefinition is not None
        and args.SaveGame.PlayerClassDefinition.Name == _PLAYER_CLASS_DEF_NAME
    ):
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
    _force_default_save_game,
    _force_licensed_to_save_game,
    _reregister_before_roster_read,
    _debug_log_roster,
)
