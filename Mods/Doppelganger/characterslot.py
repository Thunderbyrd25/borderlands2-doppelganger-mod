# Adds "Doppelganger" as a genuine 7th roster slot on the character-select screen,
# rather than replacing an existing Vault Hunter (the approach every other BL2 custom
# class mod we could find actually uses).
#
# Reverse-engineered from decompiled WillowGame.upk source (UE Explorer) plus a real,
# shipped example; Gaige's own DLC registration data, pulled directly out of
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
# used as the template for every field below.
#
# Confirmed in-game: registering once at mod import is NOT enough. WillowGlobals gets
# reset/rebuilt on every level transition (including landing on the main menu itself),
# so a one-time registration doesn't survive that. Registration is re-run from several
# PRE-hooks on the actual roster-building/save-load functions themselves, immediately
# before each point that reads it, in addition to the one-time run at import.

import time
import traceback

import unrealsdk
from unrealsdk import construct_object
from unrealsdk.commands import add_command
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct
from mods_base import hook
from . import dlcbundle
from . import rooting
from . import classmods
from . import diag

_PACKAGE_NAME = "GD_Doppelganger_Package"
# The PackageDef's id: 26, the id our WillowDlc.ini declares and the runtime asset-library set
# (classmods) uses. A Jack SAVE records this id (protobuf field 45: Gaige's saves say 2 = Tulip),
# and the startup load of the last save hangs the game when no PackageDef with the saved id
# exists (2026-09-15: three "searching for downloadable content" freezes were this; the value
# had changed between the save and the load). Never change it again; a save written with 9001
# (the old placeholder) would need this switched back to load.
PACKAGE_DEF_ID = 26
_PACKAGE_DEF_NAME = "PackageDef_Doppelganger"
_CHARACTER_DEF_NAME = "CharacterDef_Doppelganger"
_CLASS_ID_NAME = "PlayerClassId_Doppelganger"
_NAME_ID_NAME = "PlayerNameId_Doppelganger"
_PLAYER_CLASS_DEF_NAME = "Doppelganger"
_SAVE_GAME_NAME = "Profile_Doppelganger"
_CHARACTER_NAME = "Jack"
_STREAMING_PACKAGE_NAME = "GD_Doppelganger_Streaming"

# Where Jack's own skill tree should live once it exists.
#
# Confirmed live: PlayerClassDefinition.SkillTreePath is a plain path STRING,
# exactly like PawnArchetypePath; Gaige's reads
# "GD_Tulip_Mechro_Streaming.SkillTree.SkillTree_Mechromancer", and Jack's was
# reading the very same value, which is why editing the tree for Jack also
# edited it for a real Gaige save. Because it is a string and not an object
# reference, separating the two needs no duplication in code at all: rename the
# tree inside our own .upk and point Jack at the new name.
#
# Applied only when an object actually exists at this path, so the mod behaves
# exactly as before until the rename is done, and switches over by itself the
# moment it is.
_SKILL_TREE_PATHS = (
    "GD_Doppelganger_Streaming.SkillTree.SkillTree_Doppelganger",
    "GD_Doppelganger_Skills.SkillTree.SkillTree_Doppelganger",
    "GD_Doppelganger_Skills.SkillTree.SkillTree_Mechromancer",
    "GD_Doppelganger_Streaming.SkillTree.SkillTree_Mechromancer",
)


_OUR_PACKAGES = (
    "GD_Doppelganger_Streaming",
    "GD_Doppelganger_Skills",
    "GD_Doppelganger_DeathTrap",
    "GD_Doppelganger_Balance_SkillActors",
    "UI_Doppelganger_SkillIcons",
    # Imported-from-TPS content keeps its original package names. Nothing in
    # BL2 references them, so on-demand loading never pulls them in and every
    # lookup reports the asset missing even though it is sitting in the file;
    # the same trap as the renamed packages, which is why all eight Digi-Jack
    # assets read MISS immediately after being imported successfully.
    "Anim_JackClone_NPC",
    "Char_Quince_Doppel",
    "GD_Quince_JackClone",
    "Quince_FX",
    # GD_Doppelganger_UI is loaded on its own during registration; the startup
    # package (a Tulip_Startup_SF clone) and the head/skin customizations are
    # loaded on demand by the engine, by name; our Content folder is on the
    # search path via install_dlc.py (user WillowEngine.ini [Core.System] Paths).
    # Never load the startup clone during the engine's own startup: its inner
    # packages carry Tulip's names and collide with the real ones ("mislinked").
    "GD_Doppelganger_UI",
)
_loaded_our_packages = False


def ensure_our_packages_loaded() -> None:
    """
    Pull our own renamed packages into memory before anything looks them up.

    UE3 loads package content on demand, by reference. While our objects were
    named GD_Tulip_* they shadowed Gaige's, so the engine loaded them as a
    side effect of loading hers; something always referenced those names.
    Renaming them fixed the leak and removed that free ride at the same time:
    now nothing references GD_Doppelganger_*, so nothing loads it, so
    find_object cannot see it, so SkillTreePath cannot be repointed at it;
    and Jack falls back to Gaige's tree. Which is exactly what happened: every
    lookup went back to resolving GD_Tulip_* the moment the renames landed.

    Loading them explicitly breaks that circle. Cheap and idempotent; the
    engine ignores a load of something already resident.
    """
    global _loaded_our_packages
    if _loaded_our_packages:
        return
    if not dlcbundle.ready():
        # Loading the streaming file before its DLC bundle is installed leaves
        # its Wwise banks empty for the whole session (see dlcbundle.ready);
        # dlcbundle calls back here as soon as the install has happened.
        diag.info("[Doppelganger] our packages: deferred until the Doppelganger bundle is installed")
        return
    _loaded_our_packages = True
    for package in _OUR_PACKAGES:
        try:
            dlcbundle.load_package(package)
            diag.info(f"[Doppelganger] loaded package {package}")
        except Exception as e:  # noqa: BLE001; a package we haven't created yet is fine
            diag.info(f"[Doppelganger] load_package({package}) failed: {e!r}")
    # Rooted right away: unrooted, the package was purged at the menu-to-map transition and reloaded
    # with cooked values, and everything written to its objects at the menu (dialog groups, the
    # cooldown attribute) was gone with it (2026-09-17).
    try:
        rooting.refresh("post-install load")
    except Exception as e:  # noqa: BLE001
        diag.info(f"[Doppelganger] rooting after the install failed: {e!r}")
    fix_fire_recoil_action()
    # The menu built Jack's cliff stand-in while the pawn package was still held back (dlcbundle refuses
    # the engine's early load of it); now that it is resident, build the stand-in again.
    try:
        from mods_base import get_pc
        pc = get_pc()
        if pc is not None and pc.WorldInfo is not None and pc.WorldInfo.IsMenuLevel():
            pc.RefreshPlayerStandIn()
            diag.info("[Doppelganger] menu stand-in refreshed after the install")
    except Exception as e:  # noqa: BLE001
        diag.info(f"[Doppelganger] stand-in refresh skipped: {e!r}")


def _find_doppelganger_skill_tree():
    """
    Jack's own skill tree object, or (None, None).

    Renames happen in UPK Explorer, so the exact resulting path is not
    something this file can know; it tries the plausible ones and, when none
    hit, REPORTS every skill-tree object that has "Doppelganger" anywhere in
    its path instead of failing silently. That turns a wrong guess into a log
    line naming the right answer, rather than another round trip.
    """
    ensure_our_packages_loaded()
    for path in _SKILL_TREE_PATHS:
        try:
            found = unrealsdk.find_object("Object", path)
        except Exception:
            found = None
        if found is not None:
            return found, path

    # Guessing class names got us nowhere; the scan below reported nothing at
    # all, which means the guesses were wrong, not that the object is absent.
    # Gaige's tree definitely exists at a known path, so ask IT what class a
    # skill tree is and search exactly that.
    class_names = ["SkillTreeBranchDefinition", "SkillTreeDefinition", "SkillTreeBranchDef"]
    # This used to load Gaige's streaming package here just to read her tree's
    # class. Loading GD_Tulip_Mechro_Streaming_SF also loads its Wwise bank
    # (GD_Tulip_Mechro_Streaming_SF_SFX), and Deathtrap's AI graphs; which our
    # clones run on; then play Deathtrap's hover loop, laser loop and pain VO
    # on the Jack clones. Only look at what is already resident.
    try:
        gaige_tree = unrealsdk.find_object(
            "Object", "GD_Tulip_Mechro_Streaming.SkillTree.SkillTree_Mechromancer"
        )
        if gaige_tree is not None:
            real_class = gaige_tree.Class.Name
            diag.info(f"[Doppelganger] a skill tree is a {real_class}")
            if real_class not in class_names:
                class_names.insert(0, real_class)
    except Exception as e:  # noqa: BLE001
        diag.info(f"[Doppelganger] couldn't read Gaige's tree class: {e!r}")

    candidates = []
    for class_name in class_names:
        try:
            for obj in unrealsdk.find_all(class_name):
                try:
                    obj_path = obj._path_name()
                except Exception:
                    continue
                if "doppel" in obj_path.lower() or "digijack" in obj_path.lower():
                    candidates.append(f"{class_name}: {obj_path}")
        except Exception:
            continue
    if candidates:
        diag.info(
            "[Doppelganger] no known skill-tree path resolved, but these look like ours:"
        )
        for candidate in candidates:
            diag.info(f"[Doppelganger]    {candidate}")
    else:
        # Nothing Doppelganger-named of that class exists. List EVERY skill
        # tree loaded instead; if Jack's tree survived the renames under some
        # other name, it is in here, and if the list is only Gaige's then the
        # rename did not produce a separate object at all.
        for class_name in class_names:
            try:
                every = sorted({o._path_name() for o in unrealsdk.find_all(class_name)})
            except Exception:
                continue
            if every:
                diag.info(f"[Doppelganger] all {class_name} objects loaded ({len(every)}):")
                for path in every[:40]:
                    diag.info(f"[Doppelganger]    {path}")
    return None, None

# Anything matching one of these object names is "ours"; used by the licensing-check
# hooks below to force a "yes, licensed/ownable" answer only for our own fake DLC content,
# leaving every real DLC's actual licensing checks completely untouched.
_OUR_OBJECT_NAMES = {_PACKAGE_DEF_NAME, _CHARACTER_DEF_NAME, "CustomItemSetDef_Doppelganger"}   # the last: classmods' DLC item set


def _is_ours(obj: UObject | None) -> bool:
    if obj is None or obj.Name not in _OUR_OBJECT_NAMES:
        return False
    from . import classmods
    return not classmods._probing         # `doppelcom probe` wants the native answers


def is_doppelganger(controller_or_pawn: UObject | None) -> bool:
    """
    True only when the thing passed belongs to OUR Doppelganger character.

    Public on purpose: digijack.py gates its entire lifecycle on this. Jack is
    implemented as a rework of Gaige and shares her PlayerClassDefinition
    template, her skill tree and her Deathtrap definitions, so without an
    explicit check every hook in this mod fires for a real Gaige save too;
    confirmed in-game, where loading Gaige showed Jack's skill tree and an
    action skill behaving oddly, because our clone lifecycle was driving it.

    Accepts a controller or a pawn; both routes reach the same
    PlayerReplicationInfo, and callers have one or the other to hand.
    """
    if controller_or_pawn is None:
        return False
    for getter in (
        lambda: controller_or_pawn.PlayerReplicationInfo,
        lambda: controller_or_pawn.Pawn.PlayerReplicationInfo,
    ):
        try:
            pri = getter()
        except Exception:
            continue
        if pri is None:
            continue
        try:
            name_def = pri.CharacterNameIdDef
        except Exception:
            continue
        if name_def is not None and name_def.CharacterName == _CHARACTER_NAME:
            return True
    return False


_ours_memo: dict = {}          # controller name -> (expires, pawn name, result)
OURS_MEMO_SECONDS = 0.5
_released_for_pawns: set = set()      # pawns of other characters the content was released for


def is_doppelganger_fast(controller: UObject | None, pawn: UObject | None = None) -> bool:
    """is_doppelganger for the per-frame ticks: the property reads behind it cost ~20 us each per
    frame (perf pass 2026-09-15), so the answer is kept for half a second per (controller, pawn)
    pair, keyed on the objects' addresses (no reads at all on a hit). Menus and loads run longer
    than that, so a character switch never sees a stale answer; the event hooks keep calling the
    exact check. Pass the pawn when the caller already read it."""
    if controller is None:
        return False
    try:
        key = controller._get_address()
        if pawn is None:
            pawn = controller.Pawn
        paddr = pawn._get_address() if pawn is not None else 0
    except Exception:
        return False
    now = time.monotonic()
    m = _ours_memo.get(key)
    if m is not None and now < m[0] and m[1] == paddr:
        return m[2]
    r = is_doppelganger(controller)
    # a "no" is kept briefly only: at spawn the PRI has no name for a few frames, and the body swap
    # should follow the first frame it does
    _ours_memo[key] = (now + (OURS_MEMO_SECONDS if r else 0.1), paddr, r)
    return r


def _get_willow_globals() -> UObject | None:
    # find_all() can return more than one WillowGlobals-typed object in memory (e.g. the
    # class default object); blindly taking the first match can give an instance whose
    # PlayerNameIdentifiers holds a single bogus entry, not the real roster. Pick the
    # instance that actually looks like the live singleton; the one already holding
    # several entries.
    candidates = list(unrealsdk.find_all("WillowGlobals"))
    real = [c for c in candidates if len(c.PlayerNameIdentifiers) >= 4]
    if real:
        return real[0]
    return candidates[0] if candidates else None


def _get_dlc_manager() -> UObject | None:
    candidates = list(unrealsdk.find_all("WillowDownloadableContentManager"))
    real = [c for c in candidates if len(c.Characters) >= 1]
    if real:
        return real[0]
    return candidates[0] if candidates else None


def _safe_find_object(cls: str, name: str) -> UObject | None:
    """find_object() raises ValueError if the object isn't resident in memory; a bad
    or not-yet-loaded path here shouldn't take down the whole mod, just leave that one
    field blank."""
    try:
        return unrealsdk.find_object(cls, name)
    except ValueError:
        unrealsdk.logging.warning(f"[Doppelganger] couldn't find {cls} '{name}', leaving blank.")
        return None


_RF_ROOTSET = 0x4000


# --- Level 30 boost ---------------------------------------------------------------------------
# Commander Lilith & the Fight for Sanctuary (Anemone) added a boosted start per class: a second
# PlayerNameIdentifierDefinition (GD_Level30Character.<Class>.<Class>30, CharacterName "<Name>30",
# DlcCharDef the DLC's own character def, so the entry shows only when the DLC is owned) whose
# DefaultSaveGame is a level 30 profile: the story done through Where Angels Fear to Tread, The
# Talon of God active, 25 skill points, 240k cash, five guns, shield, grenade mod, relic and a
# class mod. Jack's pair is built from Gaige's at registration: her profile with our class
# definition and package id and her class mod replaced by one of Jack's (the same generic part
# slots), her name id with Jack's texts and art. Without the DLC's objects there is no boost, as
# for everyone else (2026-09-21).
_BOOST_NAME_ID_NAME = "PlayerNameId_Doppelganger30"
_BOOST_SAVE_GAME_NAME = "Profile_Doppelganger30"
_BOOST_CHARACTER_NAME = "Jack30"
# one of Jack's own customizations, to tell "the save carried nothing" from "the save named
# something we had not built yet" in the load logging below
ONE_CUSTOMIZATION = "GD_AllCustoms_Doppelganger.Doppel.Head_Ma_Jack08"
_BOOST_TEMPLATE_NAME_ID = "GD_Level30Character.Mechromancer.Mechromancer30"
_BOOST_TEMPLATE_PROFILE = "GD_Level30Character.Mechromancer.Profile_Mechromancer30"
_BOOST_DLC_CHAR_DEF = "GD_Level30Character.AnemoneDLCCharacterDef"
# Shared roster order (all our character mods, 2026-10-07): normal tiles 6..15 (Jack 6, Zane 7, Wilhelm 8, Aurelia 9,
# Nisha 10); BL2's level 30 tiles (GD_Level30Character, 6..11) moved up by 100 to 106..111; ours at 112 + that order
# (Jack 112, Zane 113, Wilhelm 114, Aurelia 115, Nisha 116). UISortOrder is an int: shared values interleaved them.
_BOOST_UI_SORT_ORDER = 112
_LEVEL30_PACKAGE = "GD_Level30Character"
_LEVEL30_SHIFT = 100
_BOOST_CLASS_MOD = {                      # the class mod entry's definition fields; the part slots stay Gaige's generic ones
    "ItemDefinition": ("ClassModDefinition", "GD_Quince_ClassMods.A_Item_Doppelganger.ClassMod_Doppelganger_CEO"),
    "BalanceDefinition": ("ClassModBalanceDefinition", "GD_Quince_ItemGrades.ClassMods.BalDef_ClassMod_Doppelganger_02_Uncommon"),
    "ManufacturerDefinition": ("ManufacturerDefinition", "GD_Manufacturers.Manufacturers.Hyperion"),
    "PrefixItemNamePartDefinition": ("ItemNamePartDefinition", "GD_Quince_ClassMods.Prefix_Doppelganger.Prefix_CEO_01_Contemporary"),
}
_boost_state = ""


def _quiet_find(cls: str, name: str):
    try:
        return unrealsdk.find_object(cls, name)
    except ValueError:
        return None


def _runtime_object(cls: str, leaf: str, template: UObject):
    """Our package's object of that name, or a rooted copy of the template (no cooked twin: these
    two exist for the menu only, so nothing replicates them)."""
    obj = _quiet_find(cls, f"{_PACKAGE_NAME}.{leaf}")
    if obj is None:
        pkg = _quiet_find("Package", _PACKAGE_NAME) or construct_object("Package", None, _PACKAGE_NAME)
        obj = construct_object(cls, pkg, leaf, template_obj=template)
    try:
        if not int(obj.ObjectFlags) & _RF_ROOTSET:
            obj.ObjectFlags = int(obj.ObjectFlags) | _RF_ROOTSET
    except Exception:  # noqa: BLE001
        pass
    return obj


def _build_boosted_profile(template: UObject, class_def: UObject) -> UObject:
    prof = _runtime_object("PlayerSaveGame", _BOOST_SAVE_GAME_NAME, template)
    prof.PlayerClassDefinition = class_def
    prof.DLCPlayerClassPackageId = PACKAGE_DEF_ID
    prof.bIsDlcPlayerClass = True
    try:
        ui = prof.UIPreferences
        ui.CharacterName = _CHARACTER_NAME
        prof.UIPreferences = ui
    except Exception:  # noqa: BLE001
        pass
    # Gaige's class mod would be dead weight on Jack: his, or none
    items = prof.ItemData
    idx = None
    for i in range(len(items)):
        try:
            d = items[i].DefinitionData.ItemDefinition
            if d is not None and "ClassMod" in d._path_name():
                idx = i
                break
        except Exception:  # noqa: BLE001
            continue
    if idx is not None:
        resolved = {field: _quiet_find(cls, path) for field, (cls, path) in _BOOST_CLASS_MOD.items()}
        if all(v is not None for v in resolved.values()):
            entry = items[idx]
            dd = entry.DefinitionData
            for field, value in resolved.items():
                setattr(dd, field, value)
            entry.DefinitionData = dd
            items[idx] = entry
        else:
            del items[idx]
            unrealsdk.logging.warning("[Doppelganger] boost: Jack's class mod objects not resident; the boosted profile has no class mod")
    return prof


def _shift_vanilla_boosts(willow_globals) -> None:
    """BL2's level 30 tiles after every normal tile (the shared order above); idempotent, at every registration (their
    DLC objects can arrive late)."""
    for n in willow_globals.PlayerNameIdentifiers:
        try:
            if n is None or n.UISortOrder >= _LEVEL30_SHIFT:
                continue
            top = n
            while top.Outer is not None:
                top = top.Outer
            if top.Name == _LEVEL30_PACKAGE:
                n.UISortOrder = n.UISortOrder + _LEVEL30_SHIFT
        except Exception:  # noqa: BLE001
            continue


def _register_boosted_slot(willow_globals, name_id_def: UObject, class_id_def: UObject) -> None:
    global _boost_state
    _shift_vanilla_boosts(willow_globals)
    existing = next((c for c in willow_globals.PlayerNameIdentifiers
                     if c is not None and c.Name == _BOOST_NAME_ID_NAME), None)
    if existing is not None:
        existing.UISortOrder = _BOOST_UI_SORT_ORDER
        return
    template_id = _quiet_find("PlayerNameIdentifierDefinition", _BOOST_TEMPLATE_NAME_ID)
    template_prof = _quiet_find("PlayerSaveGame", _BOOST_TEMPLATE_PROFILE)
    dlc_char_def = _quiet_find("DownloadableCharacterDefinition", _BOOST_DLC_CHAR_DEF)
    class_def = _quiet_find("PlayerClassDefinition", f"{_PACKAGE_NAME}.{_PLAYER_CLASS_DEF_NAME}")
    if template_id is None or template_prof is None or dlc_char_def is None or class_def is None:
        if _boost_state != "absent":
            _boost_state = "absent"
            diag.info("[Doppelganger] boost: the Fight for Sanctuary boosted profiles are not resident; no level 30 Jack")
        return
    prof = _build_boosted_profile(template_prof, class_def)
    name30 = _runtime_object("PlayerNameIdentifierDefinition", _BOOST_NAME_ID_NAME, template_id)
    copied = 0
    for prop in dir(name_id_def):           # Jack's texts, icons, portrait and HUD wiring, as set on the normal entry above
        if prop.startswith(("GFxActionSkill", "Scaleform", "Localized", "CharacterIcon", "CoopCharacterIcon", "StatusMenuGFx",
                            "PlayerRegistrationPortrait", "CharacterSelectionGFx", "XlastCharacterIdOffset")):
            try:
                setattr(name30, prop, getattr(name_id_def, prop))
                copied += 1
            except Exception:  # noqa: BLE001
                pass
    name30.CharacterName = _BOOST_CHARACTER_NAME
    name30.CharacterClassId = class_id_def
    name30.UISortOrder = _BOOST_UI_SORT_ORDER
    name30.bShouldOwnDLCToBeVisible = True
    name30.DlcCharDef = dlc_char_def
    name30.DefaultSaveGame = prof
    willow_globals.PlayerNameIdentifiers.append(name30)
    if _boost_state != "on":
        _boost_state = "on"
        diag.info(f"[Doppelganger] boost: level 30 Jack registered ({copied} name-id properties mirrored, "
                  f"profile level {prof.ExpLevel}, {len(prof.ItemData)} items, {len(prof.WeaponData)} weapons)")


def _roster_object(cls: str, leaf: str, template: UObject | None = None) -> UObject:
    """One of the roster objects from GD_Doppelganger_Package, the cooked package inside
    GD_Doppelganger_UI.upk (build_roster.py, 2026-09-17). Cooked objects have a NetIndex, so a
    host's PlayerReplicationInfo.CharacterNameIdDef reaches joining clients; the runtime-constructed
    ones never did. Rooted so no map transition's garbage collection takes them. Falls back to
    constructing (an older UI package) with a warning."""
    obj = _safe_find_object(cls, f"{_PACKAGE_NAME}.{leaf}")
    if obj is None:
        unrealsdk.logging.warning(f"[Doppelganger] {_PACKAGE_NAME}.{leaf} is not in the UI package; constructing it (not replicable)")
        pkg = _safe_find_object("Package", _PACKAGE_NAME) or construct_object("Package", None, _PACKAGE_NAME)
        obj = construct_object(cls, pkg, leaf, template_obj=template) if template is not None else construct_object(cls, pkg, leaf)
    try:
        if not int(obj.ObjectFlags) & _RF_ROOTSET:
            obj.ObjectFlags = int(obj.ObjectFlags) | _RF_ROOTSET
    except Exception:  # noqa: BLE001
        pass
    return obj


_off_logged = False
_files_ready = False


def files_ready_this_launch() -> bool:
    """False while Jack cannot be played this launch: game files were created after startup (the
    engine's package cache does not list them, and the DLC bundle is not installed, so the
    streaming file would load with empty Wwise banks: a silent Jack) or were never built. Checked
    on every registration path, not only the import-time one: a tester's 0.9.1 -> 0.9.2 update
    (2026-09-21) went through the level-start re-registration hook, played a whole session as
    Jack without a sound, and reported "no voice lines"."""
    global _off_logged, _files_ready
    if _files_ready:
        return True
    from . import assets
    if not assets.restart_needed and assets.import_files_present():
        _files_ready = True             # stays true for the launch; the check stats files, hooks are frequent
        return True
    if not _off_logged:
        _off_logged = True
        diag.info("[Doppelganger] character slot off this launch: "
                               + ("new game files; restart Borderlands 2" if assets.restart_needed else "Jack's files are not built (doppelsetup status)"))
    return False


def register_doppelganger_slot() -> None:
    """
    Idempotent: safe to call more than once (e.g. mod disable/re-enable, or any of the
    re-registration hooks below firing repeatedly). Checks for our own objects by name
    before constructing/registering anything new.
    """
    # Registration runs at import whatever the bundle's state: the roster objects come from the UI
    # package (no banks), and the menu's save check happens before any hook of ours fires
    # ("Unloadable Save Data" when the slot is missing). Only the streaming file waits for the
    # install (dlcbundle.BANKED_PACKAGES); what needs it here is retried by the re-registration hooks.
    if not files_ready_this_launch():
        return
    willow_globals = _get_willow_globals()
    dlc_manager = _get_dlc_manager()

    if willow_globals is None or dlc_manager is None:
        unrealsdk.logging.error(
            "[Doppelganger] could not find WillowGlobals/WillowDownloadableContentManager "
            "-- character slot NOT registered."
        )
        return

    existing = next(
        (c for c in willow_globals.PlayerNameIdentifiers if c is not None and c.Name == _NAME_ID_NAME),
        None,
    )
    if existing is not None:
        # the boosted entry needs the Fight for Sanctuary objects, which may load after the first
        # registration of a launch: keep trying from every re-registration until it is in
        try:
            _register_boosted_slot(willow_globals, existing, existing.CharacterClassId)
        except Exception:  # noqa: BLE001
            unrealsdk.logging.error("[Doppelganger] boost: registration failed: " + traceback.format_exc().splitlines()[-1])
        return

    # The roster objects are cooked into GD_Doppelganger_UI.upk (build_roster.py); load it first.
    try:
        dlcbundle.load_package("GD_Doppelganger_UI")
    except ValueError:
        unrealsdk.logging.warning("[Doppelganger] could not load GD_Doppelganger_UI; the roster will be constructed at runtime")

    # Every roster object is rooted here, the two fetched later included: a cooked object nothing
    # references yet is garbage-collected at the first map change, and the cooldown pool was gone by
    # the time _ensure_cooldown_pool looked for it (client instance, 2026-09-17).
    _roster_object("ResourcePoolDefinition", "Pool_DigiJackCoolDown")
    _roster_object("DownloadableItemSetDefinition", "CustomItemSetDef_Doppelganger")
    package_def = _roster_object("DownloadablePackageDefinition", _PACKAGE_DEF_NAME)
    # PackageId 26 = the id in DLC/Doppelganger/Compat/Config/WillowDlc.ini (official packages
    # stop at 24). Licensing checks against it are bypassed by the hooks below; what needs the
    # real value is the save file, which packs the owning package id of every item definition in
    # 8 bits (AssetLibraryManager.SKU_ID_BITS); see classmods.py. PackageMask=1 matches
    # Gaige's real PackageDef_Tulip (confirmed via UPK Explorer).
    package_def.PackageId = PACKAGE_DEF_ID
    package_def.PackageMask = 1
    package_def.PackageDisplayName = "Doppelganger"
    package_def.DLCName = "Doppelganger"
    package_def.SeasonPassId = 0

    character_def = _roster_object("DownloadableCharacterDefinition", _CHARACTER_DEF_NAME)
    character_def.PackageDef = package_def
    character_def.ContentId = 1
    character_def.LicenseMask = 1
    character_def.ContentDisplayName = "Doppelganger"

    class_id_def = _roster_object("PlayerClassIdentifierDefinition", _CLASS_ID_NAME)
    class_id_def.ClassName = "Doppelganger"
    class_id_def.LocalizedClassName = "DOPPELGANGER"
    class_id_def.LocalizedClassNameNonCaps = "Doppelganger"
    class_id_def.StatPlayerFirstSkillPoint = "STAT_PLAYER_FIRST_SKILL_POINT_CLASS_DOPPELGANGER"
    class_id_def.DlcCharacterDef = character_def

    name_id_def = _roster_object("PlayerNameIdentifierDefinition", _NAME_ID_NAME)

    name_id_def.CharacterName = "Jack"
    name_id_def.LocalizedCharacterName = "Jack"
    name_id_def.LocalizedCharacterDescription = "Handsome Jack's body double; a decoy with a laser and a grudge."
    # Matches the real TPS class-select card exactly (action skill name + combat style).
    name_id_def.LocalizedActionSkillDescription = "Expendable Assets"
    name_id_def.LocalizedPreferredWeaponDescription = "Doppelganger with Digi-Jack support."
    name_id_def.XlastCharacterIdOffset = 6
    name_id_def.CharacterClassId = class_id_def
    name_id_def.UISortOrder = 6
    name_id_def.GFxActionSkillHasBar = True
    #
    # Portrait/icon art: real Doppelganger assets, ported directly from Borderlands: The
    # Pre-Sequel's own files (Jack's internal DLC codename there is "Quince"). Sourced from
    # DLC/Quince/Compat/Content/Quince_Startup_SF.upk via UPK Explorer (each SwfMovie plus
    # its companion Texture2D thumbnail), imported into a copy of Gaige's Tulip_Startup_SF.upk
    # (to get a valid package shell), then saved and moved to
    # WillowGame/CookedPCConsole/GD_Doppelganger_UI.upk; CookedPCConsole rather than a real
    # DLC/ folder specifically because a real DLC folder needs a valid contver.bin
    # (content-version checksum) that isn't feasible to fabricate; CookedPCConsole only needs
    # a plain load_package() file-search, no DLC-scan validation at all.
    try:
        dlcbundle.load_package("GD_Doppelganger_UI")
    except ValueError:
        unrealsdk.logging.warning(
            "[Doppelganger] could not load GD_Doppelganger_UI; portrait/icon art "
            "will be left blank instead of crashing the mod."
        )

    name_id_def.StatusMenuGFxPortrait = _safe_find_object("SwfMovie", "UI_Doppelganger.Jack")
    name_id_def.CharacterIconSwfMovie = _safe_find_object(
        "SwfMovie", "UI_CharacterIcons.Handsomejack_Icon"
    )
    name_id_def.CoopCharacterIconSwfMovie = _safe_find_object(
        "SwfMovie", "UI_HUD_CharacterIcons.Coop-handsomejack-icon"
    )
    # The AA icon (the green three-Jacks Digi-Jack graphic) is the ACTION SKILL
    # icon and belongs in the HUD's action-skill slot; same as Gaige's slot
    # showing Deathtrap rather than her face. It was being used as the start
    # clip, which plays it at the duration bar's position on summon instead.
    name_id_def.GFxActionSkillPortrait = _safe_find_object(
        "SwfMovie", "UI_HUD_Qu_AAIcons.AA-HandsomeJack"
    )
    # No start flourish for now: Gaige's is a Deathtrap animation, and Jack's
    # own (from TPS) hasn't been imported.
    name_id_def.GFxActionSkillStartExternalClip = None
    name_id_def.DlcCharDef = character_def

    # --- PlayerClassDefinition: the real gameplay definition (mesh archetype + skill tree) ---
    #
    # Built from a template_obj copy of Gaige's real CharClass_Mechromancer object (found via
    # UPK Explorer in Tulip_Startup_SF.upk); copies every property she has (cooldown pools,
    # input context, camera/sprint settings, etc.) without hand-transcribing each one, then
    # only CharacterNameId gets overridden to point back at our own
    # PlayerNameIdentifierDefinition instead of hers.
    try:
        dlcbundle.load_package("GD_Tulip_Mechromancer")
    except ValueError:
        unrealsdk.logging.warning(
            "[Doppelganger] could not load GD_Tulip_Mechromancer; can't build a "
            "placeholder PlayerClassDefinition without Gaige's CharClass_Mechromancer as a template."
        )
    try:
        dlcbundle.load_package("GD_TulipPackageDef")
    except ValueError:
        unrealsdk.logging.warning(
            "[Doppelganger] could not load GD_TulipPackageDef; can't build a "
            "placeholder PlayerSaveGame without Gaige's Profile_Mechromancer as a template."
        )

    gaige_class_def = _safe_find_object(
        "PlayerClassDefinition", "GD_Tulip_Mechromancer.Character.CharClass_Mechromancer"
    )
    gaige_save_game = _safe_find_object(
        "PlayerSaveGame", "GD_TulipPackageDef.Profiles.Profile_Mechromancer"
    )
    # HUD wiring for the action skill; 22 GFxActionSkill* properties on the
    # PlayerNameIdentifierDefinition (bar path, defer-time switch, clip paths,
    # tooltips, fades, guides). Jack's only ever set HasBar, Portrait and the
    # start clip, so the HUD had "has bar" with no bar clip to draw into.
    # Gaige's name id is reached through her class definition's live reference
    # rather than by path: by path it is not resident at registration time.
    if gaige_class_def is not None:
        try:
            gaige_name_id = gaige_class_def.CharacterNameId
        except Exception:
            gaige_name_id = None
        if gaige_name_id is not None:
            # Jack's own portrait and start clip were set above; keep them.
            keep = {}
            for prop in ("GFxActionSkillPortrait", "GFxActionSkillStartExternalClip"):
                try:
                    keep[prop] = getattr(name_id_def, prop)
                except Exception:
                    pass
            copied = 0
            for prop in dir(gaige_name_id):
                if not prop.startswith("GFxActionSkill"):
                    continue
                try:
                    setattr(name_id_def, prop, getattr(gaige_name_id, prop))
                    copied += 1
                except Exception:
                    pass
            for prop, value in keep.items():
                if value is not None:
                    try:
                        setattr(name_id_def, prop, value)
                    except Exception:
                        pass
            diag.info(
                f"[Doppelganger] copied {copied} GFxActionSkill* HUD properties from {gaige_name_id}"
            )
            # Jack's own duration-bar art. From TPS's live name id (tpsdump):
            #   GFxActionSkillStartExternalClip = SwfMovie'UI_HUD_Qu_JackAAMeter.UI_HUD_Qu_JackAAMeter'
            #   GFxActionSkillStartPath   = "activeAbility"
            #   GFxActionSkillStartString = "dlc"
            # The clip is imported into GD_Doppelganger_UI like the AA icon
            # was; until it is there, Gaige's clip (copied above) stays.
            # Imported into the streaming file under a GD_Doppelganger_UI
            # sub-package (first path); the TPS-native path is kept as a
            # fallback in case it is ever moved into GD_Doppelganger_UI.upk.
            # The clip lives in the streaming file, which the skill-tree
            # lookup only loads LATER in this function (the log shows the
            # HUD copy before "loaded package GD_Doppelganger_Streaming").
            ensure_our_packages_loaded()
            # The package was loaded and the object still was not at
            # GD_Doppelganger_UI.UI_HUD_Qu_JackAAMeter (a real file already
            # owns that package name), so find it by NAME among every loaded
            # SwfMovie and log the path the engine actually gave it.
            jack_meter = None
            try:
                for movie in unrealsdk.find_all("SwfMovie"):
                    try:
                        movie_path = movie._path_name()
                    except Exception:
                        continue
                    if movie_path.endswith(".UI_HUD_Qu_JackAAMeter"):
                        jack_meter = movie
                        diag.info(f"[Doppelganger] JackAAMeter clip found at {movie_path}")
                        break
            except Exception:
                unrealsdk.logging.error("[Doppelganger] SwfMovie scan failed: " + traceback.format_exc())
            if jack_meter is not None:
                try:
                    name_id_def.GFxActionSkillStartExternalClip = jack_meter
                    name_id_def.GFxActionSkillStartPath = "activeAbility"
                    name_id_def.GFxActionSkillStartString = "dlc"
                    diag.info(f"[Doppelganger] duration bar clip -> {jack_meter}")
                except Exception:
                    unrealsdk.logging.error("[Doppelganger] setting the bar clip failed: " + traceback.format_exc())
            else:
                diag.info(
                    "[Doppelganger] UI_HUD_Qu_JackAAMeter not in GD_Doppelganger_UI yet; using Gaige's bar clip"
                )
        else:
            unrealsdk.logging.warning("[Doppelganger] Gaige's CharacterNameId unreadable; HUD bar will be missing")

    if gaige_class_def is not None:
        player_class_def = _roster_object("PlayerClassDefinition", _PLAYER_CLASS_DEF_NAME, gaige_class_def)
        player_class_def.CharacterNameId = name_id_def


        # WillowPlayerPawnDataManager.LoadedOnDemandPackageNames is a runtime-appendable
        # registry (found via reflection, UClass._properties()) that lets PawnArchetypePath
        # point at a genuinely custom, non-Gaige package without the native async pawn
        # loader hanging forever or triggering BL2's "corrupt DLC" ini validation (both
        # confirmed dead ends via the ini-based [DlcSeekFreePackages] route). Every package
        # our own content depends on being streamed in has to be registered here.
        try:
            pawn_data_managers = list(unrealsdk.find_all("WillowPlayerPawnDataManager"))
        except Exception as e:  # noqa: BLE001
            unrealsdk.logging.error(f"[Doppelganger] couldn't find WillowPlayerPawnDataManager: {e}")
            pawn_data_managers = []
        for mgr in pawn_data_managers:
            try:
                before_str = [str(n) for n in mgr.LoadedOnDemandPackageNames]
                for pkg_name in (
                    _STREAMING_PACKAGE_NAME,
                    "Doppelganger_Startup_SF",
                    "GD_DefaultCustoms_Doppelganger",
                    "CD_Doppelganger_Skin_Default",
                    "CD_Doppelganger_Head_Default",
                    # PlayerSaveData.bIsUnloadedDlcCharacter (native-set) independently
                    # re-resolves the save's PlayerClassDefinition by path the same way it
                    # would for a real on-disk DLC package; registering our own runtime
                    # package here too, alongside the actual hook-based fix in
                    # _clear_unloaded_dlc_flag/_fix_unloaded_dlc_load_result below.
                    _PACKAGE_NAME,
                ):
                    if pkg_name not in before_str:
                        mgr.LoadedOnDemandPackageNames.append(pkg_name)
            except Exception as e:  # noqa: BLE001
                unrealsdk.logging.error(f"[Doppelganger] couldn't update LoadedOnDemandPackageNames: {e}")

        player_class_def.PawnArchetypePath = "GD_Doppelganger_Streaming.Pawn_Mechromancer"

        # Point Jack at his own skill tree if one has been created; otherwise
        # leave the inherited path alone (still Gaige's, still shared).
        # SkillTreePath is a PATH STRING that the engine resolves lazily, when
        # the skill screen is opened; the object is not loaded at
        # registration time, and neither is Gaige's. The dump proved it: the
        # only SkillTreeBranchDefinition / SkillTreeDefinition objects in
        # memory are the class defaults. So requiring find_object() to succeed
        # before writing the path could never have worked; it was the same
        # lazy-loading trap as the package problem, one level up.
        #
        # Just write the string. A wrong path breaks the skill screen and is
        # trivially reversible; a path we refuse to write is guaranteed wrong.
        _find_doppelganger_skill_tree()  # logs what is/isn't resident, for the record
        previous = player_class_def.SkillTreePath
        player_class_def.SkillTreePath = _SKILL_TREE_PATHS[0]
        diag.info(
            f"[Doppelganger] SkillTreePath: {previous} -> {player_class_def.SkillTreePath}"
        )

        try:
            dlcbundle.load_package("GD_Doppelganger_Streaming")
        except ValueError as e:
            if "deferred" in str(e):
                diag.info("[Doppelganger] GD_Doppelganger_Streaming: deferred until the bundle is installed")
            else:
                unrealsdk.logging.warning(
                    "[Doppelganger] could not load GD_Doppelganger_Streaming; real mesh/"
                    "texture swap won't be available, Gaige's placeholder body will show instead."
                )

        if gaige_save_game is not None:
            default_save_game = _roster_object("PlayerSaveGame", "Profile_Doppelganger", gaige_save_game)
            default_save_game.PlayerClassDefinition = player_class_def
            name_id_def.DefaultSaveGame = default_save_game
        else:
            unrealsdk.logging.error(
                "[Doppelganger] Gaige's Profile_Mechromancer not found; Doppelganger "
                "will still fall back to the default class when starting a new game."
            )
    else:
        unrealsdk.logging.error(
            "[Doppelganger] Gaige's CharClass_Mechromancer not found; Doppelganger "
            "will appear on the roster but likely can't actually be launched yet."
        )

    willow_globals.PlayerClassIdentifiers.append(class_id_def)
    willow_globals.PlayerNameIdentifiers.append(name_id_def)
    try:
        _register_boosted_slot(willow_globals, name_id_def, class_id_def)
    except Exception:  # noqa: BLE001
        unrealsdk.logging.error("[Doppelganger] boost: registration failed: " + traceback.format_exc().splitlines()[-1])

    dlc_manager.ContentPackages.append(package_def)
    dlc_manager.AllContent.append(character_def)
    dlc_manager.Characters.append(character_def)

    # construct_object on the existing class id re-initialised it: put the class-mod drop pools
    # back before the level's first chest is opened (2026-09-16: Jack's COMs stopped dropping
    # after the first map change of a session, every other class's still dropped).
    try:
        diag.info("[Doppelganger] class mods: " + classmods.bind_class_id())
    except Exception:
        unrealsdk.logging.error("[Doppelganger] class mods: re-bind after registration failed: " + traceback.format_exc().splitlines()[-1])
    try:
        from . import customs
        diag.info("[Doppelganger] customs: " + customs.register())
    except Exception:
        unrealsdk.logging.error("[Doppelganger] customs: registration failed: " + traceback.format_exc().splitlines()[-1])

    diag.info("[Doppelganger] registered Doppelganger as a 7th character slot.")


# --- Licensing-check overrides -----------------------------------------------------
#
# WillowGFxLobbyLoadCharacter.extLoadCharacterLobbyReady() and
# CharacterSelectionReduxGFxMovie.BuildCharacterList() both filter the roster down to
# only entries whose DLC content is licensed/purchasable, checking (among others)
# DlcCharacterDef.CanPlayAs() and CharacterSelectionReduxGFxMovie.GetHasPurchaseInfoForDlc().
# Our fake DLC package was never actually "purchased" through Steam/SHiFT, so these
# native checks would fail and our slot would get silently removed from the roster.
# Force them to report "yes" specifically for our own objects (matched by name, since
# UObject equality is unreliable in this SDK), leaving every real DLC's own licensing
# checks completely untouched.


@hook("WillowGame.DownloadableCharacterDefinition:CanPlayAs", Type.PRE)
def _force_can_play_as(
    obj: UObject,
    args: WrappedStruct,
    ret: bool,
    func: BoundFunction,
) -> tuple[type[Block], bool] | None:
    diag.hcrumb("characterslot._force_can_play_as")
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
    diag.hcrumb("characterslot._force_content_licensed")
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
    diag.hcrumb("characterslot._force_content_installed")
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
    diag.hcrumb("characterslot._force_content_can_consume")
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
    diag.hcrumb("characterslot._force_package_licensed")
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
    diag.hcrumb("characterslot._force_package_installed")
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
    diag.hcrumb("characterslot._force_dlc_content_licensed")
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
    diag.hcrumb("characterslot._force_dlc_content_installed")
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
    diag.hcrumb("characterslot._force_has_purchase_info")
    if _is_ours(args.DlcDef):
        return Block, True
    return None


# --- Force GetDefaultPlayerSaveGame() to return our own PlayerSaveGame for "Jack" ----
#
# WillowPlayerController.LoadGame(), for a "default <Name>" load, calls
# WillowGlobals.GetDefaultPlayerSaveGame(CharacterName); a native function that doesn't
# resolve our own PlayerNameIdentifierDefinition/DefaultSaveGame. Bypass it entirely for
# our own character name and hand back the PlayerSaveGame we already built.
@hook("WillowGame.WillowGlobals:GetDefaultPlayerSaveGame", Type.PRE)
def _force_default_save_game(
    obj: UObject,
    args: WrappedStruct,
    ret: UObject,
    func: BoundFunction,
) -> tuple[type[Block], UObject] | None:
    diag.hcrumb("characterslot._force_default_save_game")
    leaf = {_CHARACTER_NAME: _SAVE_GAME_NAME, _BOOST_CHARACTER_NAME: _BOOST_SAVE_GAME_NAME}.get(str(args.CharacterName))
    if leaf is not None:
        save_game = _safe_find_object("PlayerSaveGame", f"{_PACKAGE_NAME}.{leaf}")
        if save_game is not None:
            return Block, save_game
    return None


# --- Force PlayerIsLicensedToSaveGame() to pass for our own save game -----------------
#
# WillowPlayerController.ClientApplySaveGame(); the function that actually kicks off
# real pawn-loading on entering the level; gates the whole thing on
# PlayerIsLicensedToSaveGame(SaveGame). If that fails, it falls into
# ServerPlayerSelectClass("") and silently resolves to the default class instead. Force
# it to pass for our own save game specifically, matched by PlayerClassDefinition's name
# (the save game object itself gets cloned somewhere between caching and this check, but
# the PlayerClassDefinition reference survives the clone intact).
@hook("WillowGame.WillowPlayerController:PlayerIsLicensedToSaveGame", Type.PRE)
def _force_licensed_to_save_game(
    obj: UObject,
    args: WrappedStruct,
    ret: bool,
    func: BoundFunction,
) -> tuple[type[Block], bool] | None:
    diag.hcrumb("characterslot._force_licensed_to_save_game")
    if (
        args.SaveGame is not None
        and args.SaveGame.PlayerClassDefinition is not None
        and args.SaveGame.PlayerClassDefinition.Name == _PLAYER_CLASS_DEF_NAME
    ):
        return Block, True
    return None


# --- Apply Jack's real mesh/materials once the pawn actually spawns -----------------
#
# PawnArchetypePath stays pointed at our own GD_Doppelganger_Streaming package (see
# LoadedOnDemandPackageNames registration above); once the pawn actually exists, this
# copies mesh/material/BodyClass references off Jack's real archetype pawn
# (GD_Doppelganger_Streaming.Pawn_Mechromancer) onto the live pawn's components. Hooked
# on WillowPlayerController:PlayerTick (checking every tick whether the current pawn
# needs the swap) rather than a spawn event, since WillowPlayerPawn:PostBeginPlay never
# actually fires for this. Idempotent per-pawn (tracked via _swapped_pawn_names) so
# repeated ticks after the swap succeeds are cheap no-ops.
_logged_mesh_lookup_failure = False
_swapped_pawn_names: set[str] = set()

# Jack's pawn is Gaige's (our streaming package's Pawn_Mechromancer is her archetype: BaseEyeHeight 62, EyeHeight 77),
# so the first-person camera sat at her height (user, 2026-10-02). TPS's Quince_Doppel_Streaming.Pawn_Doppelganger has
# 71 / 80. Set on the live pawn when his body goes on, re-checked every few seconds (a crouch or a vehicle ends on the
# pawn's own values), and on other players' Jacks for a co-op host (the server aims their shots from the eye).
JACK_BASE_EYE_HEIGHT = 71.0
JACK_EYE_HEIGHT = 80.0
_eye_check_next = 0.0


def apply_eye_height(pawn) -> bool:
    """Jack's eye height on a player pawn; True when something was changed."""
    try:
        if abs(float(pawn.BaseEyeHeight) - JACK_BASE_EYE_HEIGHT) < 0.01:
            return False
        before = float(pawn.BaseEyeHeight)
        pawn.BaseEyeHeight = JACK_BASE_EYE_HEIGHT
        if abs(float(pawn.EyeHeight) - before) < 0.01 or float(pawn.EyeHeight) < JACK_BASE_EYE_HEIGHT:
            pawn.EyeHeight = JACK_EYE_HEIGHT
        diag.info(f"[Doppelganger] eye height on {pawn.Name}: base {before:.0f} -> {JACK_BASE_EYE_HEIGHT:.0f}")
        return True
    except Exception:  # noqa: BLE001
        return False


_jack_elsewhere_cache: tuple[float, bool] = (0.0, False)


def _jack_elsewhere(pc: UObject) -> bool:
    """Another player in this game is Jack (their PRI's name id replicates). Read once a second."""
    global _jack_elsewhere_cache
    now = time.monotonic()
    if now - _jack_elsewhere_cache[0] < 1.0:
        return _jack_elsewhere_cache[1]
    found = False
    try:
        if int(pc.WorldInfo.NetMode) != 0:              # NM_Standalone: nobody else
            for pri in pc.WorldInfo.GRI.PRIArray:
                name_id = pri.CharacterNameIdDef if pri is not None else None
                if name_id is not None and str(name_id.CharacterName) == _CHARACTER_NAME:
                    found = True
                    break
    except Exception:  # noqa: BLE001
        pass
    _jack_elsewhere_cache = (now, found)
    return found


# Every WillowWeapon caches the two AnimNodeSlots it plays through: WeaponAnimNodeSlot for the gun
# itself and ArmAnimNodeSlot for the first-person arms. The swap below re-instances the mesh's
# AnimTree (SetSkeletalMesh, then the detach/reattach the render proxy needs) and the arms come with
# it, so a weapon that was already in a slot keeps pointing into the tree that has just been thrown
# away: its fire animation plays into nothing and the gun has no recoil, while a gun picked up later
# looks them up fresh and behaves (players on release day, 2026-09-22). Clearing the caches makes
# GetWeaponAnimNodeSlot find them again, and PostInitAnimTree re-caches the pawn's own nodes.
_anim_recache: dict[str, int] = {}          # pawn name -> ticks left to keep clearing (weapons arrive over a few frames)


def _recache_weapon_anim_slots(pawn: UObject) -> int:
    n = 0
    try:
        pawn.PostInitAnimTree(SkelComp=pawn.Mesh)
    except Exception:
        try:
            pawn.PostInitAnimTree(pawn.Mesh)
        except Exception:  # noqa: BLE001  not fatal: the slots below are what the gun plays through
            pass
    try:
        inv = pawn.InvManager
    except Exception:  # noqa: BLE001
        inv = None
    weapons = []
    if inv is not None:
        for slot in (1, 2, 3, 4):
            try:
                w = inv.GetWeaponInSlot(NewWeaponSlot=slot)
            except Exception:
                try:
                    w = inv.GetWeaponInSlot(slot)
                except Exception:  # noqa: BLE001
                    w = None
            if w is not None:
                weapons.append(w)
    try:
        if pawn.Weapon is not None and pawn.Weapon not in weapons:
            weapons.append(pawn.Weapon)
    except Exception:  # noqa: BLE001
        pass
    for w in weapons:
        for field in ("WeaponAnimNodeSlot", "ArmAnimNodeSlot"):
            try:
                if getattr(w, field) is not None:
                    setattr(w, field, None)
                    n += 1
            except Exception:  # noqa: BLE001
                pass
    return n


def _anim_recache_tick(pawn: UObject) -> None:
    """For a few frames after the swap, because the weapons are equipped over several of them."""
    left = _anim_recache.get(pawn.Name)
    if not left:
        return
    _anim_recache[pawn.Name] = left - 1
    cleared = _recache_weapon_anim_slots(pawn)
    if cleared:
        diag.info(f"[Doppelganger] weapon animation slots re-resolved after the body swap ({cleared} on {pawn.Name})")


# Our streaming file is seek-free, so it carries its own copy of every shared object it touches,
# GD_PlayerShared.WeaponHolds1st.WeaponHold_Player_Default among them: the first-person weapon hold
# every class falls back to. A build step mis-linked one object index in that copy, and its
# BWA_FireRecoil action came out with an Expression (a flag evaluator from the DeathTrap AI) where
# the real one has none. An Action whose Expression does not pass is skipped, so the fire-recoil
# animation never played, and because our package loads at import its copy is the one the game uses
# for the rest of the session, whichever character is being played: guns stopped kicking the moment
# the mod was installed (players, 2026-09-22). The package is fixed at source too; this repairs an
# install that already has the old file, and covers whichever copy won the load.
RECOIL_HOLD = "GD_PlayerShared.WeaponHolds1st.WeaponHold_Player_Default"
_recoil_hold_checked = False


def fix_fire_recoil_action(force: bool = False) -> str:
    global _recoil_hold_checked
    if _recoil_hold_checked and not force:
        return "already checked"
    hold = _safe_find_object("BodyWeaponHoldDefinition", RECOIL_HOLD)
    if hold is None:
        return "the shared weapon hold is not resident yet"
    _recoil_hold_checked = True
    cleared = 0
    try:
        for wa in hold.WeaponActions:
            actions = wa.Actions
            for k in range(len(actions)):
                a = actions[k]
                try:
                    if str(a.Action) != "BWA_FireRecoil" or a.Expression is None:
                        continue
                except Exception:  # noqa: BLE001
                    continue
                a.Expression = None
                actions[k] = a                 # nested struct arrays: write the element back
                cleared += 1
    except Exception:
        _recoil_hold_checked = False
        return "fire-recoil repair failed: " + traceback.format_exc().splitlines()[-1]
    if cleared:
        unrealsdk.logging.info(f"[Doppelganger] fire-recoil animation: cleared {cleared} stray condition(s) on {RECOIL_HOLD}")
    return f"{cleared} stray condition(s) cleared"


def mesh_tick(obj: UObject, pawn: UObject | None, ours: bool) -> None:
    """From playertick (was its own POST PlayerTick hook): Jack's body/head swap once per pawn,
    the rooting and class-mod probes while Jack is in play."""
    global _logged_mesh_lookup_failure

    dlcbundle.calls_trace_tick()
    if pawn is None:
        return
    if not ours:
        if _jack_elsewhere(obj):
            # a co-op game with a Jack in it: his content stays rooted here too, or the clone archetype
            # nothing referenced between two casts was purged and the next badass never spawned on this
            # machine (2026-09-17); probe like a Jack session does
            rooting.tick(True)
            return
        if pawn.Name not in _released_for_pawns:          # another character: let the content go (once per pawn)
            try:
                pri = pawn.PlayerReplicationInfo
                name_def = pri.CharacterNameIdDef if pri is not None else None
                if name_def is not None:                  # only once the PRI says who this is (it is empty for a few frames at spawn)
                    _released_for_pawns.add(pawn.Name)
                    rooting.release(f"playing {name_def.CharacterName}")
            except Exception:
                pass
        return
    # Jack is in play: keep the streaming package's content rooted for the whole session
    # (probes every few seconds; reloads + re-roots if the engine purged it).
    _pt = time.perf_counter()
    rooting.tick(True)
    _pt = diag.section("characterslot.tick rooting probe", _pt)
    classmods.tick()
    diag.section("characterslot.tick classmods check", _pt)
    if _new_picks:
        _new_picks_tick(pawn)

    if pawn.Name in _swapped_pawn_names:      # the common frame: swapped already, nothing to look up
        _anim_recache_tick(pawn)
        global _eye_check_next
        now = time.monotonic()
        if now >= _eye_check_next:
            _eye_check_next = now + 3.0
            apply_eye_height(pawn)
        return
    jack_pawn = _safe_find_object("WillowPlayerPawn", f"{_STREAMING_PACKAGE_NAME}.Pawn_Mechromancer")
    if jack_pawn is None:
        if not _logged_mesh_lookup_failure:
            unrealsdk.logging.error(
                "[Doppelganger] couldn't find Jack's real pawn archetype; mesh swap "
                "skipped, Gaige's placeholder body will show instead."
            )
            _logged_mesh_lookup_failure = True
        return

    if pawn.Name in _swapped_pawn_names:
        return
    _swapped_pawn_names.add(pawn.Name)
    apply_eye_height(pawn)

    # Reuses Gaige's own real, already-correctly-compiled material object and just has its
    # texture parameters edited in place (in the .upk itself) to point at Jack's imported
    # textures instead of hers; importing/copying a Material object wholesale in UPK
    # Explorer drops its compiled shader data silently (see the upk-explorer-copy-paste
    # memory note), so this avoids that entirely.
    body_material = _safe_find_object(
        "MaterialInstanceConstant", "Quince_Char_Doppelganger.Materials.Mati_Doppelganger_Body"
    )

    # Proper UE3 setter functions (SetSkeletalMesh/SetMaterial) instead of raw property
    # assignment; a plain property write doesn't reliably mark the component's render
    # state dirty.
    if pawn.Mesh is not None and jack_pawn.Mesh is not None:
        try:
            pawn.Mesh.SetSkeletalMesh(jack_pawn.Mesh.SkeletalMesh)
        except Exception as e:  # noqa: BLE001; fall back to raw property assignment
            unrealsdk.logging.warning(f"[Doppelganger] Mesh.SetSkeletalMesh() failed ({e}), using property assignment instead.")
            pawn.Mesh.SkeletalMesh = jack_pawn.Mesh.SkeletalMesh
        if body_material is not None:
            try:
                pawn.Mesh.SetMaterial(0, body_material)
            except Exception as e:  # noqa: BLE001
                unrealsdk.logging.warning(f"[Doppelganger] Mesh.SetMaterial() failed ({e}), using property assignment instead.")
                pawn.Mesh.Materials = [body_material]

    # BodyClassDefinition.BodyComposition (not the pawn's own Mesh/HeadMesh component
    # properties) is what actually drives real body/head material+mesh assembly via its
    # CustomSkin/CustomHead attachments; the pawn spawns with Gaige's real, untouched
    # BodyClass_Mechromancer since it comes from her real PawnArchetypePath, so it needs
    # to be swapped to our own explicitly.
    if jack_pawn.BodyClass is not None:
        try:
            pawn.BodyClass = jack_pawn.BodyClass
        except Exception as e:  # noqa: BLE001
            unrealsdk.logging.warning(f"[Doppelganger] BodyClass assignment failed: {e}")

    try:
        pawn.ForceUpdateComponents(False, False)
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.warning(f"[Doppelganger] ForceUpdateComponents() failed: {e}")

    # A full detach/reattach forces a complete teardown and rebuild of the component's
    # render state from its current property values; needed because even with the
    # property confirmed correct via reflection, the existing render proxy doesn't notice
    # the change from SetSkeletalMesh()/SetMaterial()/ForceUpdateComponents() alone.
    if pawn.Mesh is not None:
        try:
            pawn.DetachComponent(pawn.Mesh)
            pawn.AttachComponent(pawn.Mesh)
        except Exception as e:  # noqa: BLE001
            unrealsdk.logging.warning(f"[Doppelganger] Mesh detach/reattach failed: {e}")
    if pawn.HeadMesh is not None:
        try:
            pawn.DetachComponent(pawn.HeadMesh)
            pawn.AttachComponent(pawn.HeadMesh)
        except Exception as e:  # noqa: BLE001
            unrealsdk.logging.warning(f"[Doppelganger] HeadMesh detach/reattach failed: {e}")

    # the swap has just thrown away the AnimTree the weapons' cached slots pointed into
    _anim_recache[pawn.Name] = 120            # ~2 s of frames: the backpack fills over several
    _anim_recache_tick(pawn)
    _strip_gaige_melee_mesh(pawn)
    diag.info("[Doppelganger] applied real Doppelganger mesh to spawned pawn.")


# Jack's body classes began as Gaige's and kept her melee weapon mesh (Tulip_Melee.MecromancerHammer): Merger's
# special move shows the melee mesh, so her hammer sat in Jack's left hand (user, 2026-09-29). TPS's Jack (and his
# Digi-Jacks) have no melee mesh at all, only the 'Weapon' socket. The body classes lose it, and so does the live
# pawn, whose components were filled from the body class when it spawned.
JACK_BODY_CLASSES = ("GD_Doppelganger_Streaming.BodyClass_Mechromancer", "GD_Doppelganger_Streaming.BodyClass_DigiJack")


def _strip_gaige_melee_mesh(pawn: UObject | None = None) -> None:
    for path in JACK_BODY_CLASSES:
        body = _safe_find_object("BodyClassDefinition", path)
        try:
            if body is not None and body.MeleeWeaponMesh is not None:
                body.MeleeWeaponMesh = None
        except Exception:  # noqa: BLE001
            pass
    if pawn is None:
        return
    for attr in ("MeleeWeaponMesh", "AttachedMeleeWeaponMesh"):
        try:
            comp = getattr(pawn, attr)
            if comp is not None and comp.StaticMesh is not None and "Hammer" in comp.StaticMesh.Name:
                comp.SetStaticMesh(NewMesh=None)
                comp.SetHidden(True)
        except Exception:  # noqa: BLE001
            pass


# ApplyPlayerCustomizationData(NewSaveGame) is the load half of the cosmetics: it reads a loaded
# save's AppliedCustomizations and puts them on the player. A save on disk was decoded and does hold
# the head and skin the player picked, and Jack still comes back in the defaults, so this call is
# where they go missing; the first few of a session are logged with what the save handed over and
# what we did with it (user, 2026-09-22). What the save asked for is kept for customs.py, which
# would otherwise seed the defaults over it. The logging is behind the diagnostic option now that
# the bug is found; turning it on is the first thing to ask for if cosmetics go missing again.
_applies_logged = 0
_loaded_customizations: list = []


def loaded_customizations() -> list:
    """The customization definitions the last loaded save carried, as (slot, definition). Empty
    until the engine has applied a save this session."""
    return list(_loaded_customizations)


def _save_customizations(save: UObject) -> list:
    out = []
    try:
        for i, c in enumerate(save.AppliedCustomizations):
            if c is not None:
                out.append((i, c))
    except Exception:  # noqa: BLE001
        pass
    return out


@hook("WillowGame.WillowPlayerController:ApplyPlayerCustomizationData", Type.PRE)
def _block_customization_for_doppelganger(
    obj: UObject,
    args: WrappedStruct,
    ret: None,
    func: BoundFunction,
) -> tuple[type[Block], None] | None:
    diag.hcrumb("characterslot._block_customization_for_doppelganger")
    global _applies_logged, _loaded_customizations
    from . import customs
    pawn = obj.Pawn
    pri = pawn.PlayerReplicationInfo if pawn is not None else None
    name = None
    try:
        if pri is not None and pri.CharacterNameIdDef is not None:
            name = str(pri.CharacterNameIdDef.CharacterName)
    except Exception:  # noqa: BLE001
        pass
    ours = name in (_CHARACTER_NAME, _BOOST_CHARACTER_NAME)
    if ours:
        # the class-select screen dresses Jack's preview through this call, and a second click on
        # him rebuilt the pawn while the tick's identity read said "not Jack" for a few frames,
        # which pruned his list under the picker build and greyed head and skin out (2026-09-25)
        try:
            note = customs.jack_previewed()
            if note:
                diag.info(f"[Doppelganger] customs: Jack previewed: {note}")
        except Exception:  # noqa: BLE001
            pass
    elif name is not None:
        # a named other character is being dressed: take Jack's entries out before its picker is
        # built, not on the next tick (a first click on Gaige in class select listed "Jack")
        try:
            customs.prune_if_not_ours(False, force=True)
        except Exception:  # noqa: BLE001
            pass
    blocked = ours and not customs.ALLOW_APPLY
    slots = _save_customizations(args.NewSaveGame) if args.NewSaveGame is not None else []
    if ours and slots:
        _loaded_customizations = slots
    if ours and _applies_logged < 8:
        _applies_logged += 1
        carried = ", ".join(f"{i}:{c._path_name()}" for i, c in slots) or "nothing"
        # which object this is matters as much as what is in it: GetDefaultPlayerSaveGame is forced
        # to hand back the shared Profile_Doppelganger, which holds the defaults, and the defaults
        # are exactly what the player keeps getting back
        which = args.NewSaveGame._path_name() if args.NewSaveGame is not None else "None"
        diag.info(
            f"[Doppelganger] customization apply #{_applies_logged}: character={name} "
            f"allow={customs.ALLOW_APPLY} blocked={blocked}; {which} carried {carried}"
        )
        if not slots:
            # an empty array here, for a save that does hold paths, means the engine could not
            # resolve them, which it cannot do before our definitions have been built
            found = _safe_find_object("CustomizationDefinition", ONE_CUSTOMIZATION)
            diag.info(
                f"[Doppelganger] customization apply #{_applies_logged}: {len(customs._made)} definitions built; "
                f"{ONE_CUSTOMIZATION} resolves to {found}"
            )
    if blocked:
        return Block
    return None


# --- A new Jack wears the head and skin picked on the new-character screen ------------------------------------------
# The screen's ConfirmCharacter(PlayerIndex) requests EquippedHeadCustomization[PlayerIndex] and
# EquippedSkinCustomization[PlayerIndex] through the menu's replication info, publishes the cached save and starts the
# game. For Jack the game-start ApplyPlayerCustomizationData is then handed the PREVIOUS Jack's save (seen 2026-09-29:
# SaveGameId 65532, 27093 s played), and that save's head is what the new character came in wearing; the skin mostly
# survived (user, 2026-09-29, twice). So the picks are read off the screen at confirm, by path (never held as objects
# across the map change), and once the new Jack is in play they are requested through his replication info, and again
# whenever RemoteCustomizations does not list them, for NEW_PICKS_WATCH seconds: a single request made during the load
# was overridden by the rest of it. Choosing an existing character from the load list drops the picks.
# An earlier version of this (removed the same day) never ran: its hooks were not in ALL_HOOKS, and it read the
# Equipped* fixed arrays as single objects (they are per-player tuples).
NEW_PICKS_SECONDS = 300.0       # a confirm older than this did not start the game being entered
NEW_PICKS_FIRST = 3.0           # first request, seconds after the new Jack is first seen in play
NEW_PICKS_RETRY = 2.0
NEW_PICKS_WATCH = 40.0          # seconds after the first sighting to keep them on
NEW_PICKS_MAX_ROUNDS = 12
_new_picks: dict[str, str] = {}             # "Head" / "Skin" -> CustomizationDefinition path
_new_picks_at = 0.0
_new_picks_state: dict = {}


def _jack_definition(c) -> str | None:
    """The path of one of Jack's own customization definitions, else None."""
    try:
        if c is None:
            return None
        from . import customs
        path = c._path_name()
        if path in set(customs._made.values()) or path.startswith(customs.DEFAULTS_PACKAGE + "."):
            return path
    except Exception:  # noqa: BLE001
        pass
    return None


def forget_new_picks(why: str = "") -> None:
    global _new_picks_at
    if _new_picks and why:
        unrealsdk.logging.info(f"[Doppelganger] customs: new-character picks dropped ({why})")
    _new_picks.clear()
    _new_picks_state.clear()
    _new_picks_at = 0.0


@hook("WillowGame.CharacterSelectionReduxGFxMovie:ConfirmCharacter", Type.PRE, hook_identifier="doppel_confirm_character")
def _on_confirm_character(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    diag.hcrumb("characterslot._on_confirm_character")
    global _new_picks_at
    forget_new_picks()
    try:
        index = int(args.PlayerIndex)
    except Exception:  # noqa: BLE001
        index = 0
    got = {}
    for kind, attr in (("Head", "EquippedHeadCustomization"), ("Skin", "EquippedSkinCustomization")):
        try:
            slots = getattr(obj, attr)
            c = slots[index] if 0 <= index < len(slots) else None
        except Exception:  # noqa: BLE001
            c = None
        path = _jack_definition(c)
        if path:
            got[kind] = path
    if not got:
        return                                  # another class confirmed (or nothing picked)
    _new_picks.update(got)
    _new_picks_at = time.monotonic()
    unrealsdk.logging.info("[Doppelganger] customs: new Jack confirmed wearing "
                           + ", ".join(p.split(".")[-1] for p in got.values()))


def _new_picks_tick(pawn: UObject) -> None:
    """From mesh_tick while Jack is in play: put the new character's picks on him and keep them there."""
    if not _new_picks:
        return
    now = time.monotonic()
    st = _new_picks_state
    if not st:
        if now - _new_picks_at > NEW_PICKS_SECONDS:
            forget_new_picks(f"the confirm was over {NEW_PICKS_SECONDS:.0f} s before Jack came into play")
            return
        st.update(started=now, due=now + NEW_PICKS_FIRST, rounds=0, requested=0, worn_logged=False)
        return
    if now < st["due"]:
        return
    st["due"] = now + NEW_PICKS_RETRY
    try:
        pri = pawn.PlayerReplicationInfo
        if pri is None:
            return
        worn = []
        try:
            worn = [c._path_name() for c in pri.RemoteCustomizations if c is not None]
        except Exception:  # noqa: BLE001
            pass
        missing = [path for path in _new_picks.values() if path not in worn]
        leaf = lambda paths: ", ".join(x.split(".")[-1] for x in paths) or "nothing"   # noqa: E731
        if now - st["started"] > NEW_PICKS_WATCH or st["rounds"] >= NEW_PICKS_MAX_ROUNDS:
            if missing:
                unrealsdk.logging.info(f"[Doppelganger] customs: the new Jack still lacks {leaf(missing)} after "
                                       f"{st['requested']} request(s); he wears {leaf(worn)}")
            forget_new_picks()
            return
        if not missing:
            if not st["worn_logged"]:
                st["worn_logged"] = True
                unrealsdk.logging.info(f"[Doppelganger] customs: the new Jack wears the screen's picks "
                                       f"({leaf(_new_picks.values())}) after {st['requested']} request(s)")
            return                              # watched to the end of the window: the load can still swap them
        st["rounds"] += 1
        st["worn_logged"] = False
        for path in missing:
            d = _safe_find_object("CustomizationDefinition", path)
            if d is not None:
                pri.InitiateCustomizationRequest(NewCustomization=d)
                st["requested"] += 1
        if st["rounds"] <= 4:
            unrealsdk.logging.info(f"[Doppelganger] customs: new Jack wore {leaf(worn)}; requested {leaf(missing)} "
                                   f"({now - st['started']:.1f} s in)")
    except Exception:  # noqa: BLE001
        unrealsdk.logging.error("[Doppelganger] customs: new-character picks: " + traceback.format_exc().splitlines()[-1])
        forget_new_picks()


@hook("WillowGame.WillowPlayerReplicationInfo:InitiateCustomizationRequest", Type.PRE)
def _log_customization_request(
    obj: UObject,
    args: WrappedStruct,
    ret: None,
    func: BoundFunction,
) -> None:
    diag.hcrumb("characterslot._log_customization_request")
    """Every head and skin change, ours and the player's alike. Whatever runs last is what the next
    save records, so the order of these against the apply above is the whole question."""
    global _applies_logged
    if _applies_logged >= 24:
        return None
    _applies_logged += 1
    try:
        c = args.NewCustomization
        diag.info(
            f"[Doppelganger] customization requested: "
            f"{c._path_name() if c is not None else None} on {obj.Name}"
        )
    except Exception:  # noqa: BLE001
        pass
    return None


@hook("WillowGame.WillowPlayerController:ClearCustomizations", Type.PRE)
def _log_clear_customizations(
    obj: UObject,
    args: WrappedStruct,
    ret: None,
    func: BoundFunction,
) -> None:
    diag.hcrumb("characterslot._log_clear_customizations")
    global _applies_logged
    if _applies_logged < 24:
        _applies_logged += 1
        diag.info("[Doppelganger] the engine cleared the player's customizations")
    return None


# --- Fix: "Unable to load this save data..." dialog when loading an existing save ----
#
# FOUND VIA DECOMPILED SOURCE (UE Explorer): WillowGFxMenuHelperSaveGame:LoadSelectedCharacter
# reads a native-set PlayerSaveData.bIsUnloadedDlcCharacter flag on the menu's cached save
# list and shows a blocking "unloaded DLC" dialog if true:
#     if (Data.bIsUnloadedDlcCharacter) { ShowDialog().DisplayOkBox(...); return; }
# Both SaveGames (the array) and CurrentSelection (the index) are plain member variables
# on the object itself. This specific read-and-branch is plain script (only whatever sets
# the flag earlier is native), so it's directly hookable; clear the flag on our own
# character's entry right before this function runs.
#
# This screen never goes through GetUISortedValidPlayerNameIdentifiers (that's only
# exercised by New Game's class-select roster), so re-registering here too is necessary:
# past the bIsUnloadedDlcCharacter check, this function calls
# WillowSaveGameManager.BeginLoadGame(..., Data.FilePath, ...), which has to resolve the
# save's serialized PlayerClassDefinition object (GD_Doppelganger_Package.Doppelganger)
# back to a live object; if WillowGlobals was reset since our last registration, that
# object may no longer exist in memory.
_cooldown_pool_done = False


def reset_session_caches() -> None:
    """After a save-quit / level change. Deliberately does NOT re-arm the package load or
    the cooldown-pool build: the not-in-gameplay tick also fires at the splash screen, and
    loading / constructing there is the "MainGameRefs mislinked" launch crash (2026-09-14).
    The pool is re-checked at cast time instead (refresh_cooldown_pool)."""
    return


def refresh_cooldown_pool() -> None:
    """Cast time, in gameplay: a reload may have brought the class definition back from disk
    with Gaige's pool, so re-run the (idempotent) lazy build."""
    global _cooldown_pool_done
    _cooldown_pool_done = False
    _ensure_cooldown_pool()


def _ensure_cooldown_pool() -> None:
    """
    Action-skill cooldown. Gaige's class carries Pool_DeathTrapCoolDown, whose
    maximum is her Cooldown_DeathTrap attribute (60 s); the copies of those
    objects in Doppelganger_Startup_SF / GD_Doppelganger_UI still sit under her
    path with her value, so Jack cooled down for 60 s while the streaming
    package's own Cooldown_DeathTrap (40 s) only feeds the skill's effect
    entries (measured 2026-09-13). Our class definition gets its own pool
    object pointing at the 40 s attribute; Gaige's objects stay untouched.
    Built lazily from the character-select hooks: constructing it during
    registration (at import, before the frontend) crashed the launch with
    "Linker object Package MainGameRefs_SF.MainGameRefs mislinked!".
    """
    global _cooldown_pool_done
    if _cooldown_pool_done:
        return
    try:
        class_def = unrealsdk.find_object("PlayerClassDefinition", f"{_PACKAGE_NAME}.{_PLAYER_CLASS_DEF_NAME}")
        attr = unrealsdk.find_object("InventoryAttributeDefinition", "GD_Doppelganger_Skills.Action.Cooldown_DeathTrap")
    except ValueError as e:
        diag.info(f"[Doppelganger] cooldown pool: not yet ({e}); will retry")
        return                          # not resident yet; try again on the next hook
    try:
        gaige_pool = class_def.SkillCooldownPoolDefinition
        if gaige_pool is None:
            unrealsdk.logging.warning("[Doppelganger] cooldown pool override skipped: class definition has no cooldown pool")
            _cooldown_pool_done = True
            return
        if str(gaige_pool.Name) == "Pool_DigiJackCoolDown":
            _cooldown_pool_done = True
            return
        jack_pool = _roster_object("ResourcePoolDefinition", "Pool_DigiJackCoolDown", gaige_pool)
        base_max = jack_pool.BaseMaxValue
        base_max.BaseValueAttribute = attr
        jack_pool.BaseMaxValue = base_max
        class_def.SkillCooldownPoolDefinition = jack_pool
        _cooldown_pool_done = True
        diag.info(
            f"[Doppelganger] action-skill cooldown pool -> {jack_pool.Name} "
            f"(max from {jack_pool.BaseMaxValue.BaseValueAttribute})"
        )
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.error(f"[Doppelganger] cooldown pool override failed: {e!r}")
        _cooldown_pool_done = True      # do not retry every hook


@hook("WillowGame.WillowGFxMenuHelperSaveGame:LoadSelectedCharacter", Type.PRE)
def _clear_unloaded_dlc_flag(
    obj: UObject,
    args: WrappedStruct,
    ret: None,
    func: BoundFunction,
) -> None:
    diag.hcrumb("characterslot._clear_unloaded_dlc_flag")
    forget_new_picks("an existing character was chosen")
    try:
        register_doppelganger_slot()
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.error(f"[Doppelganger] pre-load register_doppelganger_slot() failed: {e!r}")
    _ensure_cooldown_pool()
    try:
        idx = obj.CurrentSelection
        save_games = obj.SaveGames
        if 0 <= idx < len(save_games):
            entry = save_games[idx]
            class_def_name = str(entry.PlayerClassDefName)
            if entry.bIsUnloadedDlcCharacter and _PLAYER_CLASS_DEF_NAME in class_def_name:
                entry.bIsUnloadedDlcCharacter = False
                save_games[idx] = entry
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.error(f"[Doppelganger] _clear_unloaded_dlc_flag failed: {e!r}")
    return None


# --- Fix: the SECOND, independent "unloaded DLC" gate deeper in the load pipeline -----
#
# Even after the fix above, WillowPlayerController:FinishSaveGameLoad is called by a
# separate, independent native-driven callback (WillowPlayerController:OnLoadSaveGame,
# the real async completion handler LoadGame() registers; entirely separate from the
# menu helper's OnSaveGameLoadComplete, which never fires for this flow) with LoadResult
# ALREADY computed as LGR_UnloadedDLCFailure(4): a second, independent re-derivation of
# the same "is this DLC content available" concept. WillowGFxLobbyLoadCharacter's
# FinishConditionalLoadGame has no special case for that value, so it falls into the
# generic "dlgErrorLoadingSavedCharacter" dialog.
#
# Confirmed in-game: just mutating args.LoadResult here and letting the original call
# proceed does NOT work; a hook's args struct reflects the mutation, but the function
# body's own internal logic (NotifySaveGameLoadedDelegates, the real return value) still
# sees the original value. By-value enum params don't feed back into an in-flight call
# this way. Instead, Block the original call outright and re-invoke the same function via
# func(args); reusing the WrappedStruct (now with the fields corrected) as a single
# positional argument, per BoundFunction's documented calling convention. Safe against
# re-entrancy: if func() re-enters this same hook, LoadResult is already 1 by then, so the
# "== 4" check simply won't match on the recursive call.
#
# The same caller also pre-decides bShouldRefreshStandIn based on the original (bad)
# LoadResult before this hook ever runs (confirmed via direct log comparison: Jack's
# preview loads always showed bShouldRefreshStandIn=False, other characters' showed True)
#; that's why RefreshPlayerStandIn() (which spawns the cliff/panel preview pawn) never
# ran for Jack even after fixing LoadResult alone. Force it True too.
@hook("WillowGame.WillowPlayerController:FinishSaveGameLoad", Type.PRE)
def _fix_unloaded_dlc_load_result(
    obj: UObject,
    args: WrappedStruct,
    ret: object,
    func: BoundFunction,
) -> tuple[type[Block], object] | None:
    diag.hcrumb("characterslot._fix_unloaded_dlc_load_result")
    _ensure_cooldown_pool()
    try:
        save_game = args.SaveGame
        class_def = save_game.PlayerClassDefinition if save_game is not None else None
        is_ours = (
            class_def is not None
            and class_def.Name == _PLAYER_CLASS_DEF_NAME
            and class_def.Outer is not None
            and class_def.Outer.Name == _PACKAGE_NAME
        )
        try:
            from . import progression          # the shared level gate follows the save being loaded
            progression.set_gate_for(is_ours, "save load",
                                     other_mod=not is_ours and progression.modded_class_def(class_def))
        except Exception:  # noqa: BLE001
            pass
        global _menu_save_is_jack
        _menu_save_is_jack = bool(is_ours)
        if is_ours:
            from . import customs
            diag.info("[Doppelganger] customs: Jack save load: " + customs.register(for_jack=True))
            note = customs.migrate_stray_defaults(save_game, obj.PlayerReplicationInfo)
            if note:
                diag.info(f"[Doppelganger] customs: Jack save load: {note}")
            classmods.ensure_materials("Jack save load")   # before the stand-in that shows his class mod
            try:
                from . import skills                       # Money Is Power starts every load at no stacks
                skills.mip_reset_on_load()
            except Exception:  # noqa: BLE001
                unrealsdk.logging.error("[Doppelganger] Money Is Power load reset: " + traceback.format_exc().splitlines()[-1])
            from . import hudslot                          # Sponsored By's large HUD slot: its package loads here, not in a tick
            unrealsdk.logging.info("[Doppelganger] hud: Jack save load: " + hudslot.on_jack_save_load())
            try:
                from . import digijack                     # the Digi-Jack head lists and the chosen heads' packages
                diag.info("[Doppelganger] Digi-Jack heads: " + digijack.refresh_head_choices(obj) + "; "
                          + digijack.preload_clone_heads("Jack save load"))
            except Exception:  # noqa: BLE001
                unrealsdk.logging.error("[Doppelganger] Digi-Jack heads at save load: " + traceback.format_exc().splitlines()[-1])
        if is_ours and int(args.LoadResult) == 4:  # LGR_UnloadedDLCFailure
            args.LoadResult = 1  # LGR_Success
            args.bShouldRefreshStandIn = True
            result = func(args)
            return Block if result is None else (Block, result)
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.error(f"[Doppelganger] _fix_unloaded_dlc_load_result failed: {e!r}")
    return None


# --- Re-register right before every roster read --------------------------------------
#
# WillowGlobals.PlayerNameIdentifiers gets reset on each level transition into a fresh
# session, so the one-time import-time registration doesn't survive to the moment the
# roster actually gets read. GetUISortedValidPlayerNameIdentifiers() is the single shared
# native call both WillowGFxLobbyLoadCharacter and CharacterSelectionReduxGFxMovie funnel
# through to build it; hooking this one function covers both call sites.
@hook("WillowGame.WillowGlobals:GetUISortedValidPlayerNameIdentifiers", Type.PRE)
def _reregister_before_roster_read(
    obj: UObject,
    args: WrappedStruct,
    ret: None,
    func: BoundFunction,
) -> None:
    diag.hcrumb("characterslot._reregister_before_roster_read")
    register_doppelganger_slot()


# --- Re-register on every level load, including the main menu itself -----------------
#
# The main menu's class icon (top-right HUD) and cliff-background character preview
# model both need a LIVE PlayerNameIdentifierDefinition/PlayerClassDefinition object to
# render from, and the main menu tries to render them immediately on landing on that
# screen; before the player ever opens "Load Character" or "New Game" again, i.e.
# before either of the two re-registration hooks above get a chance to fire.
# NotifyMatchStarted fires for every level load, including the frontend/menu map itself
# (it's a genuine level like any other in UE3), so hooking it here catches that gap.
@hook("Engine.WorldInfo:NotifyMatchStarted", Type.PRE)
def _reregister_on_level_start(
    obj: UObject,
    args: WrappedStruct,
    ret: None,
    func: BoundFunction,
) -> None:
    diag.hcrumb("characterslot._reregister_on_level_start")
    _ensure_cooldown_pool()
    fix_fire_recoil_action()      # cheap once it has been done; the shared hold is everyone's
    register_doppelganger_slot()


# CharacterSelectionReduxGFxMovie:UpdatePlayerSaveGameFromSelectedCharacter is the
# Character Select screen's "switch which saved character is highlighted/previewed"
# handler; switching the highlighted character doesn't trigger any level transition at
# all, so neither NotifyMatchStarted nor a menu re-open fires to re-register us first.
@hook("WillowGame.CharacterSelectionReduxGFxMovie:UpdatePlayerSaveGameFromSelectedCharacter", Type.PRE)
def _reregister_before_character_select_switch(
    obj: UObject,
    args: WrappedStruct,
    ret: None,
    func: BoundFunction,
) -> None:
    diag.hcrumb("characterslot._reregister_before_character_select_switch")
    _ensure_cooldown_pool()
    register_doppelganger_slot()


# --- Wrist-laser visibility: hidden by default until "The Merger" skill exists -------
#
# In TPS, Jack's wrist lasers only show up once he's skilled into "The Merger"; they're
# not meant to be always-on. There's no skill tree yet, so _MERGER_SKILL_ACTIVE is a
# placeholder flag: flip it (or replace the check that reads it) to a real skill-point
# lookup once "The Merger" is actually implemented.
#
# Confirmed in-game: the live first-person hands component is a GearboxSkeletalMeshComponent
# (a WillowGame subclass). Several more standard approaches were tried and ruled out before
# landing on the real fix: it has no HiddenMaterials property; setting Materials[1] to None
# has zero visible effect (falls back to the mesh asset's own baked-in default material for
# that section, which already is the laser material); bHideSkin visibly hides the arm skin
# but leaves the laser untouched (a whole-skin toggle, not a per-section one). What actually
# works: HideBone/UnHideBone (standard Unreal Engine 3 SkeletalMeshComponent functions) on
# the L_Laser/R_Laser bones the laser geometry is rigged to, found via MatchRefBone(name)
# (RefSkeleton itself came back as plain ints through this reflection binding, not readable
# MeshBone structs, so the name-to-index lookup function is used instead of parsing it).
_MERGER_SKILL_ACTIVE = False
_wrist_laser_applied_pawns: set[str] = set()
_wrist_laser_fp_state: dict[str, bool] = {}       # pawn name -> first-person lasers currently shown
_merger_grade_cache: tuple[float, bool] = (0.0, False)


def _merger_skilled(pc: UObject) -> bool:
    """Merger has points: the wrist lasers show on Jack (TPS showed them with the skill).
    Read once a second; GetSkillGrade every tick is pointless."""
    global _merger_grade_cache
    import time as _time
    now = _time.monotonic()
    if now - _merger_grade_cache[0] > 1.0:
        try:
            from . import skills
            val = skills.grade("Merger", pc) > 0
        except Exception:
            val = _MERGER_SKILL_ACTIVE
        _merger_grade_cache = (now, val)
    return _merger_grade_cache[1]


def _find_hands_component(pawn: UObject) -> UObject | None:
    candidates = []
    for attr in ("Components", "AllComponents", "AttachedComponents"):
        try:
            candidates.extend(list(getattr(pawn, attr)))
        except Exception:  # noqa: BLE001
            continue
    for comp in candidates:
        if comp is None:
            continue
        try:
            mesh = comp.SkeletalMesh
        except Exception:  # noqa: BLE001; not every component has this attribute
            continue
        if mesh is not None and "Hands_Mechromancer" in mesh.Name:
            return comp
    return None


def _get_wrist_laser_bone_indices(comp: UObject) -> list[int]:
    indices = []
    for bone_name in ("L_Laser", "R_Laser"):
        try:
            idx = comp.MatchRefBone(bone_name)
        except Exception as e:  # noqa: BLE001
            unrealsdk.logging.error(f"[Doppelganger] MatchRefBone({bone_name!r}) failed: {e!r}")
            continue
        if idx is not None and idx >= 0:
            indices.append(idx)
    return indices


def _set_wrist_laser_hidden(comp: UObject, hidden: bool) -> None:
    for idx in _get_wrist_laser_bone_indices(comp):
        try:
            if hidden:
                comp.HideBone(idx, 0)
            else:
                comp.UnHideBone(idx)
        except Exception as e:  # noqa: BLE001
            unrealsdk.logging.error(f"[Doppelganger] HideBone/UnHideBone failed on bone {idx}: {e!r}")


# --- Third-person wrist-laser props ----------------------------------------------------
#
# Confirmed in-game (after a long detour through the file-level BodyComposition.Attachments
# mechanism, which never actually clones these onto a runtime-mesh-swapped pawn; see git
# history / memory for that dead end): the fix is calling AttachComponent on pawn.Mesh (the
# SkeletalMeshComponent) instead of on pawn (the Actor). Actor.AttachComponent bases the new
# component on the Actor's root component; for a Pawn, that's the CylinderComponent
# collision capsule, which only moves/rotates with overall pawn position, never with
# skeletal animation. That produced the earlier symptom exactly: followed the player's
# position but stayed frozen relative to arm/aim animation. SkeletalMeshComponent.
# AttachComponent requires an explicit BoneName (unlike the Actor version, confirmed via a
# clean TypeError in-game); pass the real bone the socket is bound to, then still call
# AttachComponentToSocket for the socket's own relative offset.
_WRIST_LASER_TP_MESH_NAMES = (
    "Quince_Char_Doppelganger.Mesh.HJBD_WristLaser_Right",
    "Quince_Char_Doppelganger.Mesh.HJBD_WristLaser_Left",
)
_WRIST_LASER_TP_SOCKETS = ("R_WristBeam", "L_WristBeam")
_WRIST_LASER_TP_BONES = ("R_Laser", "L_Laser")
_wrist_laser_tp_components: dict[str, list[UObject]] = {}


def _attach_third_person_wrist_lasers(pawn: UObject) -> list[UObject]:
    if pawn.Name in _wrist_laser_tp_components:
        return _wrist_laser_tp_components[pawn.Name]
    # Wait until the body-mesh swap has actually happened first, so this binds to Jack's
    # real skeleton (which has these bones) instead of Gaige's original one on the very
    # first tick. Deliberately doesn't mark itself as "attempted" until the mesh is ready,
    # so it naturally retries on a later tick instead of giving up permanently.
    if pawn.Name not in _swapped_pawn_names or pawn.Mesh is None:
        return []
    comps = _attach_wrist_lasers_to(pawn.Mesh, pawn.Name)
    if comps:
        _wrist_laser_tp_components[pawn.Name] = comps
    return comps


def _attach_wrist_lasers_to(mesh_comp: UObject, owner_name: str) -> list[UObject]:
    """The two wrist-laser props on a SkeletalMeshComponent that carries Jack's body skeleton;
    the live pawn's Mesh, or a preview actor's PlayerMeshComp (inventory / character select,
    2026-09-17). Returns [] (and nothing recorded) when the props' package is not resident."""
    if _safe_find_object("Object", _WRIST_LASER_TP_MESH_NAMES[0]) is None:
        # not resident: rooting.tick brings the package back on its own probe; one fallback load
        # here, not one per attempt (it stalled 1.6 s even with the package resident)
        try:
            dlcbundle.load_package(_STREAMING_PACKAGE_NAME)
            rooting.after_fallback_load("third-person wrist lasers")
        except ValueError:
            return []
    comps = []
    for mesh_name, socket_name, bone_name in zip(
        _WRIST_LASER_TP_MESH_NAMES, _WRIST_LASER_TP_SOCKETS, _WRIST_LASER_TP_BONES
    ):
        mesh = _safe_find_object("Object", mesh_name)
        if mesh is None:
            unrealsdk.logging.error(f"[Doppelganger] couldn't find {mesh_name} for third-person wrist laser")
            continue
        try:
            comp = construct_object("StaticMeshComponent", mesh_comp)
            comp.StaticMesh = mesh
            translation = comp.Translation
            translation.X = 0.0
            translation.Y = 0.0
            translation.Z = 0.0
            comp.Translation = translation
            rotation = comp.Rotation
            rotation.Pitch = 0
            rotation.Yaw = 0
            rotation.Roll = 0
            comp.Rotation = rotation
            mesh_comp.AttachComponent(comp, bone_name)
            mesh_comp.AttachComponentToSocket(comp, socket_name)
            # This is a THIRD-PERSON-only prop, distinct from the separate first-person
            # wrist laser geometry rigged onto Hands_Mechromancer. Confirmed in-game: it
            # originally rendered directly in front of/around the first-person camera too.
            # bOwnerNoSee was tried here but hides the component from the owning player's
            # camera in EVERY mode (including genuine third-person contexts like vehicles
            # or the menu preview), not just first-person; confirmed in-game it also
            # broke third-person visibility, so that's not the real mechanism BL2 uses to
            # keep your own body off-camera while aiming. The actual fix is dynamic: see
            # _update_third_person_wrist_laser_visibility below, which checks bBehindView
            # (the standard first/third-person camera flag) every tick instead.
            comps.append(comp)
            diag.info(f"[Doppelganger] attached {mesh_name} to socket {socket_name!r} of {owner_name}")
        except Exception as e:  # noqa: BLE001
            unrealsdk.logging.error(f"[Doppelganger] couldn't attach {mesh_name} to {socket_name!r}: {e!r}")
    return comps


# --- The preview actors: inventory screen, character select, the main menu's cliff --------
#
# Those show a PlayerStandIn (an Actor with PlayerMeshComp built from the same body class),
# never the live pawn, so the props above never reached them. Attach after the stand-in's
# body composition is built; whether they show follows Merger's points; from the local
# controller when the stand-in is the local player's, else from the stand-in's save game.
# Jack's body skeletons: the player's (Quince_Char_Doppelganger.Mesh.Skel_Doppelganger_Body) and the Digi-Jacks'
# (Char_Quince_Doppel.Mesh.Skel_Doppel_Body). This was "Skel_Doppel_Body" alone, which the player's never matched, so
# a remote Jack never got his wrist lasers once they waited for his skeleton (2026-10-06). A tuple: str.startswith.
_JACK_BODY_MESH_PREFIX = ("Skel_Doppelganger_Body", "Skel_Doppel_Body")
_standin_wrist_components: dict[str, list[UObject]] = {}


def _standin_is_jack(standin: UObject) -> bool:
    try:
        pri = standin.OwningPRI
        if pri is not None and pri.CharacterNameIdDef is not None:
            return pri.CharacterNameIdDef.CharacterName == _CHARACTER_NAME
    except Exception:  # noqa: BLE001
        pass
    try:
        comp = standin.PlayerMeshComp
        mesh = comp.SkeletalMesh if comp is not None else None
        return mesh is not None and mesh.Name.startswith(_JACK_BODY_MESH_PREFIX)
    except Exception:  # noqa: BLE001
        return False


def _standin_merger_skilled(standin: UObject) -> bool:
    """Merger's grade for the character a stand-in portrays."""
    try:
        from mods_base import get_pc
        pc = get_pc()
        pri = standin.OwningPRI
        if pc is not None and pri is not None and pc.PlayerReplicationInfo is not None and pri.Name == pc.PlayerReplicationInfo.Name:
            return _merger_skilled(pc)
    except Exception:  # noqa: BLE001
        pass
    try:
        save = standin.SaveGame
        if save is not None:
            for entry in save.SkillData:
                d = entry.SkillDefinition
                if d is not None and d.Name == "Merger":
                    return int(entry.Grade) > 0
            return False
    except Exception:  # noqa: BLE001
        pass
    return _wrist_laser_test_override.get("standin", _MERGER_SKILL_ACTIVE)


def _dress_standin(standin: UObject, why: str) -> None:
    if not _standin_is_jack(standin):
        return
    comp = standin.PlayerMeshComp
    if comp is None or comp.SkeletalMesh is None:
        return
    comps = _standin_wrist_components.get(standin.Name)
    if not comps:
        comps = _attach_wrist_lasers_to(comp, f"{standin.Name} ({why})")
        if not comps:
            return
        _standin_wrist_components[standin.Name] = comps
    _set_third_person_wrist_lasers_hidden(comps, not _standin_merger_skilled(standin))


@hook("WillowGame.PlayerStandIn:PostInitBodyComposition", Type.POST)
def _on_standin_body_built(obj: UObject, args: WrappedStruct, ret: object, func: BoundFunction) -> None:
    diag.hcrumb("characterslot._on_standin_body_built")
    try:
        if _standin_is_jack(obj):
            from . import customs
            customs.ensure_standin_customized(obj)
        _dress_standin(obj, "body built")
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.error(f"[Doppelganger] stand-in wrist lasers: {e!r}")


@hook("WillowGame.PlayerStandIn:Destroyed", Type.PRE)
def _on_standin_destroyed(obj: UObject, args: WrappedStruct, ret: object, func: BoundFunction) -> None:
    diag.hcrumb("characterslot._on_standin_destroyed")
    _standin_wrist_components.pop(obj.Name, None)
    from . import customs
    customs.forget_standin(obj.Name)


# The status menu (inventory / skills / map): if it shows the live pawn through a menu camera,
# bBehindView stays False and the props would hide; treat the open menu as third person.
# Its Start/OnClose also log what the screen is actually looking at (probe, 2026-09-17).
_status_menu_open = False


def _log_status_menu_view(pc: UObject, when: str) -> None:
    if not diag.enabled:
        return
    try:
        inv = pc.GetInventoryPawn()
        cam = pc.PlayerCamera
        style = str(cam.CameraStyle) if cam is not None else "?"
        standins = []
        for si in unrealsdk.find_all("PlayerStandIn"):
            if si.Name.startswith("Default__"):
                continue
            mesh = si.PlayerMeshComp.SkeletalMesh if si.PlayerMeshComp is not None else None
            standins.append(f"{si.Name}:{mesh.Name if mesh is not None else None}")
        diag.info(f"[Doppelganger] status menu {when}: inventory pawn {inv.Name if inv is not None else None} "
                               f"({inv.Class.Name if inv is not None else '-'}), pawn {pc.Pawn.Name if pc.Pawn is not None else None}, "
                               f"bBehindView {bool(pc.bBehindView)}, camera {style}, stand-ins {standins}")
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.error(f"[Doppelganger] status menu probe failed: {e!r}")


_RENDER_FLAGS = ("bInWorldForeground", "bAcceptsLights", "bAcceptsDynamicLights", "bAcceptsSkyLight", "bUseOnePassLightingOnTranslucency",
                 "bPlayerOwnerNoSee", "bOnlyPlayerOwnerSee", "TranslucencySortPriority", "MotionBlurInstanceScale")


def _match_render_setup(mesh_comp: UObject, comps: list[UObject]) -> str:
    """The props render the way the body does: light environment, depth priority group, lighting
    channels and the Gearbox render flags; above all bInWorldForeground, which keeps the pawn sharp
    in the status menu while the world behind it is depth-of-field blurred (a blurred prop over a
    sharp body read as a see-through ghost, 2026-09-17). Every field on its own: a name this engine
    build lacks must not skip the rest. Changed components are hidden and shown again so the render
    state picks the flags up."""
    notes = []
    env = dpg = None
    try:
        env = mesh_comp.LightEnvironment
    except Exception as e:  # noqa: BLE001
        notes.append(f"env unreadable {e!r}")
    try:
        dpg = int(mesh_comp.DepthPriorityGroup)
    except Exception as e:  # noqa: BLE001
        notes.append(f"dpg unreadable {e!r}")
    flags = {}
    for f in _RENDER_FLAGS:
        try:
            flags[f] = getattr(mesh_comp, f)
        except Exception:  # noqa: BLE001
            pass
    try:
        channels = mesh_comp.LightingChannels
    except Exception:  # noqa: BLE001
        channels = None
    notes.append(f"mesh: env={env.Name if env is not None else None} dpg={dpg} " + " ".join(f"{k}={v}" for k, v in flags.items()))
    for c in comps:
        changed = False
        try:
            if env is not None and (c.LightEnvironment is None or c.LightEnvironment.Name != env.Name):
                c.SetLightEnvironment(env)
        except Exception as e:  # noqa: BLE001
            notes.append(f"{c.Name} env: {e!r}")
        try:
            if dpg is not None and int(c.DepthPriorityGroup) != dpg:
                c.SetDepthPriorityGroup(dpg)
        except Exception as e:  # noqa: BLE001
            notes.append(f"{c.Name} dpg: {e!r}")
        for f, v in flags.items():
            try:
                if getattr(c, f) != v:
                    setattr(c, f, v)
                    changed = True
            except Exception as e:  # noqa: BLE001
                notes.append(f"{c.Name} {f}: {e!r}")
        if channels is not None:
            try:
                c.SetLightingChannels(channels)
            except Exception:  # noqa: BLE001
                try:
                    c.LightingChannels = channels
                    changed = True
                except Exception as e:  # noqa: BLE001
                    notes.append(f"{c.Name} channels: {e!r}")
        if changed:
            try:
                was_hidden = bool(c.HiddenGame)
                c.SetHidden(True)
                c.SetHidden(was_hidden)
            except Exception:  # noqa: BLE001
                pass
    return "; ".join(notes)


def character_pawn(pc: UObject) -> UObject | None:
    """The WillowPlayerPawn behind a controller: its Pawn, or the Driver when the Pawn is a vehicle
    or turret (never the vehicle itself; the body swap once replaced a runner's mesh)."""
    try:
        pawn = pc.Pawn
        if pawn is None:
            return None
        if pawn.Class.Name == "WillowPlayerPawn":
            return pawn
        driver = getattr(pawn, "Driver", None)
        return driver if driver is not None and driver.Class.Name == "WillowPlayerPawn" else None
    except Exception:  # noqa: BLE001
        return None


def _menu_props_state(pc: UObject, menu_open: bool) -> str:
    """Show/hide the live pawn's props for the status menu right now: the game is paused while it
    is open, so the player tick (which normally drives the visibility) does not run (2026-09-17).
    The menu draws the live pawn (probe: inventory pawn == Pawn, no stand-ins)."""
    pawn = character_pawn(pc)
    if pawn is None:
        return "no pawn"
    comps = _attach_third_person_wrist_lasers(pawn)
    if not comps:
        return "no props"
    render = _match_render_setup(pawn.Mesh, comps) if pawn.Mesh is not None else "no mesh"
    feature_active = _wrist_laser_test_override.get(pawn.Name, _merger_skilled(pc))
    try:
        behind = bool(pc.bBehindView)
    except Exception:  # noqa: BLE001
        behind = False
    hidden = not (feature_active and (menu_open or behind))
    _wrist_laser_tp_hidden[pawn.Name] = hidden
    _set_third_person_wrist_lasers_hidden(comps, hidden)
    state = []
    for c in comps:
        try:
            state.append(f"{c.Name}: HiddenGame={bool(c.HiddenGame)} attached={bool(c.bAttached)} owner={c.Owner.Name if c.Owner is not None else None} mesh={c.StaticMesh.Name if c.StaticMesh is not None else None}")
        except Exception as e:  # noqa: BLE001
            state.append(f"{c.Name}: unreadable {e!r}")
    return f"merger={feature_active} hidden={hidden}; {render}; " + " | ".join(state)


@hook("WillowGame.StatusMenuExGFxMovie:Start", Type.POST)
def _on_status_menu_start(obj: UObject, args: WrappedStruct, ret: object, func: BoundFunction) -> None:
    diag.hcrumb("characterslot._on_status_menu_start")
    global _status_menu_open
    _status_menu_open = True
    try:
        pc = obj.WPCOwner
    except Exception:  # noqa: BLE001
        pc = None
    if pc is not None and is_doppelganger_fast(pc):
        _log_status_menu_view(pc, "open")
        try:
            if diag.enabled:
                diag.info("[Doppelganger] status menu props: " + _menu_props_state(pc, True))
        except Exception as e:  # noqa: BLE001
            unrealsdk.logging.error(f"[Doppelganger] status menu props failed: {e!r}")
        for si in unrealsdk.find_all("PlayerStandIn"):
            if not si.Name.startswith("Default__"):
                try:
                    _dress_standin(si, "status menu")
                except Exception:  # noqa: BLE001
                    pass


@hook("WillowGame.StatusMenuExGFxMovie:OnClose", Type.PRE)
def _on_status_menu_close(obj: UObject, args: WrappedStruct, ret: object, func: BoundFunction) -> None:
    diag.hcrumb("characterslot._on_status_menu_close")
    global _status_menu_open
    _status_menu_open = False
    try:
        pc = obj.WPCOwner
        if pc is not None and is_doppelganger_fast(pc):
            _menu_props_state(pc, False)
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.error(f"[Doppelganger] status menu close: {e!r}")


def _set_third_person_wrist_lasers_hidden(comps: list[UObject], hidden: bool) -> None:
    for comp in comps:
        # Confirmed in-game: writing the HiddenGame property directly left an already-
        # visible component floating in place until something unrelated forced a render
        # state refresh (e.g. a camera mode change); the property write alone doesn't
        # flag the render state dirty. SetHidden() is the real native setter (confirmed via
        # reflection dump of PrimitiveComponent's functions) and updates immediately.
        try:
            comp.SetHidden(hidden)
        except Exception as e:  # noqa: BLE001
            unrealsdk.logging.error(f"[Doppelganger] couldn't SetHidden on {comp}: {e!r}")


# Per-pawn manual override for `dopplewrist` testing: True/False forces the feature-active
# state for that pawn regardless of _MERGER_SKILL_ACTIVE; absent (the normal case) falls
# back to _MERGER_SKILL_ACTIVE. Kept separate from the module-level flag so toggling it
# in-game doesn't require a code change/redeploy each time.
_wrist_laser_test_override: dict[str, bool] = {}
_wrist_laser_tp_hidden: dict[str, bool] = {}          # pawn name -> the third-person props' last SetHidden state
WRIST_TICK_INTERVAL = 0.05
_wrist_next = 0.0


def _update_third_person_wrist_laser_visibility(obj: UObject, pawn: UObject, tp_comps: list[UObject]) -> None:
    # The third-person prop must stay hidden while the camera is actually first-person;
    # Confirmed in-game it otherwise renders directly in front of/around the camera, since
    # the third-person body's resting arm pose (used for a camera that's never meant to see
    # it) can sit very close to where the first-person camera actually is. bBehindView is
    # the standard Engine.PlayerController flag distinguishing first- vs third-person
    # camera (true = camera is behind/outside the pawn, i.e. third person). Re-checked
    # every tick, not just once at attach time, since camera mode changes dynamically
    # (entering/exiting vehicles, menu previews, etc.).
    try:
        is_behind_view = bool(obj.bBehindView)
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.error(f"[Doppelganger] couldn't read bBehindView: {e!r}, assuming first-person")
        is_behind_view = False
    feature_active = _wrist_laser_test_override.get(pawn.Name, _merger_skilled(obj))
    hidden = not (feature_active and (is_behind_view or _status_menu_open))
    if _wrist_laser_tp_hidden.get(pawn.Name) == hidden:      # SetHidden every frame is a native call for nothing
        return
    _wrist_laser_tp_hidden[pawn.Name] = hidden
    if not hidden and pawn.Mesh is not None:
        _match_render_setup(pawn.Mesh, tp_comps)
    _set_third_person_wrist_lasers_hidden(tp_comps, hidden)


def wrist_tick(obj: UObject, pawn: UObject | None, ours: bool) -> None:
    """From playertick (was its own POST PlayerTick hook): the wrist lasers' first/third-person
    visibility, 20 Hz."""
    global _wrist_next
    now = time.monotonic()
    if now < _wrist_next:          # 20 Hz is plenty for a camera-mode check (perf pass 2026-09-15)
        return
    _wrist_next = now + WRIST_TICK_INTERVAL
    if pawn is None or not ours:
        return
    want = _wrist_laser_test_override.get(pawn.Name, _merger_skilled(obj))
    if _wrist_laser_fp_state.get(pawn.Name) != want:
        comp = _find_hands_component(pawn)
        if comp is not None:
            _wrist_laser_fp_state[pawn.Name] = want
            _wrist_laser_applied_pawns.add(pawn.Name)
            _set_wrist_laser_hidden(comp, not want)

    tp_comps = _attach_third_person_wrist_lasers(pawn)
    if tp_comps:
        _update_third_person_wrist_laser_visibility(obj, pawn, tp_comps)


def _wrist_material_probe(arg: str) -> str:
    """`dopplewrist mat <com|body|path>`: put another material on the live pawn's third-person props
    (probe for the ghostly look in menus, 2026-09-17: is it the material's missing static-mesh
    shader permutation?). `com` = the class-mod master, `body` = Jack's body instance."""
    from mods_base import get_pc
    pc = get_pc()
    pawn = character_pawn(pc) if pc is not None else None
    if pawn is None:
        return "no pawn"
    comps = _wrist_laser_tp_components.get(pawn.Name) or []
    if not comps:
        return "no props on the pawn yet"
    path = {"com": "Common_Materials.Items.Master_ClassMod_02", "body": "Quince_Char_Doppelganger.Materials.Mati_Doppelganger_Body",
            "wrist": "Quince_Char_Doppelganger.Materials.Mati_WirstLasers"}.get(arg, arg)
    mat = _safe_find_object("MaterialInterface", path) or _safe_find_object("Object", path)
    if mat is None:
        return f"{path}: not resident"
    out = []
    for c in comps:
        try:
            before = c.GetMaterial(0)
            c.SetMaterial(0, mat)
            out.append(f"{c.Name}: {before.Name if before is not None else None} -> {mat.Name}")
        except Exception as e:  # noqa: BLE001
            out.append(f"{c.Name}: {e!r}")
    return "; ".join(out)


def _dopplewrist_command(line: str, cmd_len: int) -> None:
    """Console command: `dopplewrist`. Toggles the first-person (bone-hide on
    Hands_Mechromancer) and third-person (separate socket-attached static mesh props)
    wrist lasers together, since they're two genuinely different objects that should
    always be shown/hidden as a pair for testing, independent of _MERGER_SKILL_ACTIVE.
    Replaces the old separate dopplewristbone/dopplewristtp commands. Note: the
    third-person prop still only actually renders while the camera is in third-person
    (bBehindView); toggling this "on" while playing normal first-person gameplay marks
    it as active but it won't visibly appear until the camera actually goes third-person
    (vehicle, menu preview, etc.), by design."""
    parts = line[cmd_len:].split()
    if parts and parts[0] == "mat":
        unrealsdk.logging.info("[dopplewrist] " + _wrist_material_probe(parts[1] if len(parts) > 1 else "com"))
        return
    try:
        pcs = list(unrealsdk.find_all("WillowPlayerController"))
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.error(f"[dopplewrist] find_all failed: {e}")
        return
    for pc in pcs:
        pawn = character_pawn(pc)
        if pawn is None:
            continue
        pri = pawn.PlayerReplicationInfo
        if pri is None or pri.CharacterNameIdDef is None or pri.CharacterNameIdDef.CharacterName != _CHARACTER_NAME:
            continue

        fp_comp = _find_hands_component(pawn)
        fp_bone_indices = _get_wrist_laser_bone_indices(fp_comp) if fp_comp is not None else []
        is_hidden = True
        if fp_comp is not None and fp_bone_indices:
            try:
                is_hidden = bool(fp_comp.IsBoneHidden(fp_bone_indices[0]))
            except Exception as e:  # noqa: BLE001
                unrealsdk.logging.warning(f"[dopplewrist] IsBoneHidden failed: {e!r}, assuming hidden")
        show = is_hidden

        if fp_comp is not None and fp_bone_indices:
            _set_wrist_laser_hidden(fp_comp, not show)
        else:
            unrealsdk.logging.warning("[dopplewrist] no first-person wrist laser bones found.")

        _wrist_laser_test_override[pawn.Name] = show
        tp_comps = _attach_third_person_wrist_lasers(pawn)
        if tp_comps:
            _update_third_person_wrist_laser_visibility(pc, pawn, tp_comps)
        else:
            unrealsdk.logging.warning("[dopplewrist] no third-person wrist laser components found/attached.")

        unrealsdk.logging.info(f"[dopplewrist] wrist lasers now marked {'active' if show else 'inactive'}")


add_command("dopplewrist", _dopplewrist_command)

def _doppelanim_command(line: str, cmd_len: int) -> None:
    """`doppelanim` reports what the pawn and its guns are animating through; `doppelanim fix` clears
    the weapons' cached slots (the body swap's after-effect: no recoil on a gun equipped before it)."""
    from mods_base import get_pc
    out = unrealsdk.logging.info
    pc = get_pc()
    pawn = character_pawn(pc) if pc is not None else None
    if pawn is None:
        out("[Doppelganger] anim: no character pawn")
        return
    try:
        out(f"[Doppelganger] anim: {pawn.Name} mesh={pawn.Mesh.SkeletalMesh.Name if pawn.Mesh is not None and pawn.Mesh.SkeletalMesh is not None else None} "
            f"AnimSets={[a.Name for a in pawn.Mesh.AnimSets] if pawn.Mesh is not None else None} tree={pawn.Mesh.AnimTreeTemplate.Name if pawn.Mesh is not None and pawn.Mesh.AnimTreeTemplate is not None else None}")
    except Exception:
        out("[Doppelganger] anim: mesh unreadable: " + traceback.format_exc().splitlines()[-1])
    try:
        inv = pawn.InvManager
        for slot in (1, 2, 3, 4):
            try:
                w = inv.GetWeaponInSlot(NewWeaponSlot=slot)
            except Exception:
                w = None
            if w is None:
                continue
            out(f"[Doppelganger] anim: slot {slot} {w.Name} type={w.WeaponType} "
                f"WeaponAnimNodeSlot={w.WeaponAnimNodeSlot} ArmAnimNodeSlot={w.ArmAnimNodeSlot}")
    except Exception:
        out("[Doppelganger] anim: weapons unreadable: " + traceback.format_exc().splitlines()[-1])
    out("[Doppelganger] anim: " + fix_fire_recoil_action(force=True))
    if line[cmd_len:].strip().lower() == "fix":
        out(f"[Doppelganger] anim: cleared {_recache_weapon_anim_slots(pawn)} cached slot(s); fire a shot and look again")


add_command("doppelanim", _doppelanim_command)


def _dopplebonecheck_command(line: str, cmd_len: int) -> None:
    """
    Console command: `dopplebonecheck`. Diagnostic for the third-person wrist laser
    mystery: checks whether the THIRD-PERSON BODY skeleton (pawn.Mesh) actually has
    L_Laser/R_Laser bones at all, as opposed to the first-person ARMS skeleton
    (Hands_Mechromancer, confirmed via dopplewristbone to have them). If pawn.Mesh lacks
    these bones entirely, that explains both why the native BodyComposition attachment
    silently skips our two entries (nothing valid to attach to) and why the runtime
    Python attach falls back to the root bone ("in the butt") instead of erroring;
    MatchRefBone/AttachComponentToSocket failing to find the named bone/socket on this
    particular skeleton, rather than a bug in our attach code itself.
    """
    try:
        pcs = list(unrealsdk.find_all("WillowPlayerController"))
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.error(f"[dopplebonecheck] find_all failed: {e}")
        return
    for pc in pcs:
        pawn = character_pawn(pc)
        if pawn is None:
            continue
        pri = pawn.PlayerReplicationInfo
        if pri is None or pri.CharacterNameIdDef is None or pri.CharacterNameIdDef.CharacterName != _CHARACTER_NAME:
            continue
        comp = pawn.Mesh
        if comp is None:
            unrealsdk.logging.warning("[dopplebonecheck] pawn.Mesh is None.")
            continue
        skel_mesh = getattr(comp, "SkeletalMesh", None)
        unrealsdk.logging.info(
            f"[dopplebonecheck] pawn.Mesh = {comp.Name}, SkeletalMesh = {skel_mesh.Name if skel_mesh else None}"
        )
        for bone_name in ("L_Laser", "R_Laser"):
            try:
                idx = comp.MatchRefBone(bone_name)
            except Exception as e:  # noqa: BLE001
                unrealsdk.logging.error(f"[dopplebonecheck] MatchRefBone({bone_name!r}) failed: {e!r}")
                continue
            unrealsdk.logging.info(f"[dopplebonecheck] MatchRefBone({bone_name!r}) on pawn.Mesh = {idx}")
        # GetNumBones doesn't exist on this SkeletalMeshComponent binding; walk
        # GetBoneName upward instead, capped well above any plausible humanoid rig size,
        # and stop at the first failure (that failure IS the bone count).
        laser_bones = []
        bone_count = 0
        for i in range(300):
            try:
                name = str(comp.GetBoneName(i))
            except Exception:  # noqa: BLE001
                bone_count = i
                break
            if "laser" in name.lower() or "wrist" in name.lower():
                laser_bones.append((i, name))
        unrealsdk.logging.info(f"[dopplebonecheck] pawn.Mesh has {bone_count} bones (GetBoneName walk).")
        unrealsdk.logging.info(f"[dopplebonecheck] bones matching 'laser'/'wrist' on pawn.Mesh: {laser_bones}")


add_command("dopplebonecheck", _dopplebonecheck_command)



# --- Earliest main-menu moments: install our DLC bundle, load, register -------------
#
# Registration cannot happen at import (our packages must not load before the
# bundle maps their audio, and installing the bundle during startup crashes the
# engine), and the menu evaluates the last-used save before any of the hooks
# above run. These three fire as the frontend comes up, before that evaluation;
# register_doppelganger_slot() installs the bundle itself when it finds it missing.
def _early_register(where: str) -> None:
    try:
        if not dlcbundle.ready():
            diag.info(f"[Doppelganger] {where}: first chance after startup; installing the bundle and registering")
        register_doppelganger_slot()
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.error(f"[Doppelganger] {where}: early registration failed: {e!r}")


@hook("WillowGame.WillowGFxMenuHelperSaveGame:Init", Type.PRE)
def _register_on_save_helper_init(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("characterslot._register_on_save_helper_init")
    _early_register("WillowGFxMenuHelperSaveGame:Init")


@hook("WillowGame.WillowGFxMenuHelperSaveGame:BeginGetSaveList", Type.PRE)
def _register_on_save_list(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("characterslot._register_on_save_list")
    _early_register("WillowGFxMenuHelperSaveGame:BeginGetSaveList")


@hook("WillowGame.WillowGFxMovie:Start", Type.PRE)
def _register_on_frontend_start(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("characterslot._register_on_frontend_start")
    try:
        cls = str(obj.Class.Name)
    except Exception:
        cls = ""
    if "Frontend" in cls:
        _early_register(f"{cls}:Start")
        try:
            from . import skills                   # the main menu: whatever comes next starts Money Is Power at none
            skills.mip_reset_on_load()
        except Exception:  # noqa: BLE001
            unrealsdk.logging.error("[Doppelganger] Money Is Power menu reset: " + traceback.format_exc().splitlines()[-1])


# Quick Startup (juso/mopioid, 2026-10-06 compat): its POST hook on FrontendGFxMovie:Start calls LaunchSaveGame on the
# spot, so the save loads without the main menu ever settling. What normally happens at the menu must be done by then:
# the bundle and the roster registration (done above, at the same Start, PRE), and the class mods' asset libraries,
# which classmods sets up at the menu's NotifyDlcRefreshComplete (a save holding one of our COMs decodes through them).
# Each step is once per session, so the normal Continue click goes straight through.
# A Jack save launched before his files can be read crashed the game (a player with Quick Startup, 2026-10-09: "I/O
# failure operating on 'CD_Doppelganger_Head_Jack002_SF'", and the same failure from inside our Python). His head and
# skin packages sit in Gaige's DLC folder, which the engine indexes in BL2's compat pass 10-50 s after the main menu
# appears when the Mechromancer DLC is not owned; after an update our build also rewrites files in the background for
# a while. Quick Startup launches the save the moment the menu starts, and a fast Continue click can do the same. So a
# Jack save's launch waits until the build is done, his DLC bundle is installed and his head packages load by name,
# then goes ahead by itself (or after LAUNCH_HOLD_MAX seconds, whatever the state).
LAUNCH_HOLD_MAX = 90.0
_menu_save_is_jack = False
_held_launch: dict | None = None          # {"movie": path, "playthrough": n, "since": t, "next": t}
_releasing = False


def _jack_files_ready() -> str:
    """'' when a Jack save may launch, else what it is waiting for."""
    from . import assets, customs
    if assets.busy():
        return "Jack's files are still being built"
    if dlcbundle.installed_on_disk() and not dlcbundle._installed:
        return "Jack's DLC bundle is not installed yet"
    leaf = customs.DEFAULT_CD_PACKAGES[0]
    if customs._find("CustomizationData_Head", f"{leaf[:-3]}.Default") is not None:
        return ""
    try:                                       # by name, the way the engine loads an equipped head
        if unrealsdk.load_package(leaf) is not None:
            return ""
    except Exception:  # noqa: BLE001
        pass
    return "Jack's head packages are not indexed yet (BL2's DLC pass)"


@hook("WillowGame.WillowGameViewportClient:Tick", Type.POST, hook_identifier="doppel_launch_hold_tick")
def _launch_hold_tick(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    global _held_launch, _releasing
    if _held_launch is None:
        return
    now = time.monotonic()
    if now < _held_launch["next"]:
        return
    _held_launch["next"] = now + 0.5
    waiting = _jack_files_ready()
    timed_out = now - _held_launch["since"] >= LAUNCH_HOLD_MAX
    if waiting and not timed_out:
        return
    held, _held_launch = _held_launch, None
    unrealsdk.logging.info(f"[Doppelganger] launching the held Jack save after {now - held['since']:.1f}s"
                           + (f" (gave up waiting: {waiting})" if waiting else ""))
    try:
        movie = unrealsdk.find_object("FrontendGFxMovie", held["movie"])
        if movie is None:
            return
        _releasing = True
        try:
            movie.LaunchSaveGame(PlayThrough=held["playthrough"])
        finally:
            _releasing = False
    except Exception:  # noqa: BLE001
        unrealsdk.logging.error("[Doppelganger] held launch failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.FrontendGFxMovie:LaunchSaveGame", Type.PRE, hook_identifier="doppel_launch_save_ready")
def _ready_before_launch(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction):
    diag.hcrumb("characterslot._ready_before_launch")
    global _held_launch
    if _menu_save_is_jack and not _releasing:
        waiting = _jack_files_ready()
        if waiting:
            if _held_launch is None:
                try:
                    playthrough = int(args.PlayThrough)
                except Exception:  # noqa: BLE001
                    playthrough = 0
                now = time.monotonic()
                _held_launch = {"movie": obj._path_name(), "playthrough": playthrough, "since": now, "next": now + 0.5}
                unrealsdk.logging.info(f"[Doppelganger] Jack save launch held: {waiting}; it goes ahead by itself")
            return Block
    _early_register("FrontendGFxMovie:LaunchSaveGame")
    try:
        from . import classmods, rooting
        if not classmods._done:
            if not rooting.sentinel_resident():
                diag.info("[Doppelganger] at LaunchSaveGame: " + rooting.refresh("class mods", load=True))
            diag.info("[Doppelganger] at LaunchSaveGame (before the menu's DLC refresh): class mods " + classmods.setup())
        # before the save's items exist: an item works out its card lines once, at creation (UCP compat)
        unrealsdk.logging.info("[Doppelganger] at LaunchSaveGame: class mod cards: " + classmods.presentations_before_launch())
    except Exception:  # noqa: BLE001
        unrealsdk.logging.error("[Doppelganger] class mods at LaunchSaveGame: " + traceback.format_exc().splitlines()[-1])


ALL_HOOKS = (
    _ready_before_launch,
    _launch_hold_tick,
    _register_on_save_helper_init,
    _register_on_save_list,
    _register_on_frontend_start,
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
    _block_customization_for_doppelganger,
    _on_confirm_character,
    _log_customization_request,
    _log_clear_customizations,
    _clear_unloaded_dlc_flag,
    _fix_unloaded_dlc_load_result,
    _reregister_before_roster_read,
    _reregister_on_level_start,
    _reregister_before_character_select_switch,
    _on_standin_body_built,
    _on_standin_destroyed,
    _on_status_menu_start,
    _on_status_menu_close,
)


# Our packages load only once the Doppelganger bundle is installed (their Wwise
# banks come from its pck); dlcbundle calls this the moment that has happened.
dlcbundle.on_installed(ensure_our_packages_loaded)

# True while the mod's own import is running (set False by __init__ afterwards):
# registration must not trigger a DLC install in that window.
_import_phase = True


# --- this machine's own controller -------------------------------------------------------------------------------
# PlayerTick-driven upkeep is for this machine's player. On a co-op host the hook may also run for joined players'
# controllers, and digijack's tick resets every cast global when the ticking controller has no pawn - a joined Jack
# dying would wipe the running cast (co-op survey, 2026-10-06). The cast logic drives the caster through its own
# stored controller, so nothing needs a remote controller's tick. The local controller's address is re-read once a
# second, so the per-frame check is one address compare.
_local_pc_addr = None
_local_pc_until = 0.0


def is_local_controller(pc) -> bool:
    global _local_pc_addr, _local_pc_until
    if pc is None:
        return False
    now = time.monotonic()
    if now >= _local_pc_until:
        _local_pc_until = now + 1.0
        try:
            from mods_base import get_pc
            local = get_pc()
            _local_pc_addr = local._get_address() if local is not None else None
        except Exception:  # noqa: BLE001
            _local_pc_addr = None
    try:
        return _local_pc_addr is None or pc._get_address() == _local_pc_addr
    except Exception:  # noqa: BLE001
        return True
