"""
customs.py; Jack's heads and skins.

BL2's customization system (read off WillowGame 2026-09-16): CustomizationDefinition objects
(name, type Head/Skin, UsageFlags = a CustomizationUsage class per character, PackageName = the
CD_* package loaded on demand, CustomizationDataName = the CustomizationData_Head/Skin object in
it, ProfileEntryID/Index = the unlock bit in the profile) are collected in
WillowCustomizationManager.AllCustomizations; the Quick Change screen lists those whose usage the
player's PlayerClassDefinition.EligibleUsage carries. Gaige is CustomizationUsage_ExtraPlayerA,
Krieg _ExtraPlayerB; Jack takes _ExtraPlayerC (C..P are unused in BL2). Profile entry 300 holds
indices up to 887 across every BL2 DLC; Jack's start at JACK_PROFILE_INDEX.

Unlocks (2026-09-16, drop-based like TPS): Doppelganger_Customs.upk also carries one
UsableCustomizationItemDefinition + InventoryBalanceDefinition + one-item ItemPoolDefinition per
droppable customization (build_customs.py defs). BL2's reward pools
(GD_CustomItemPools_MainGame.Rewards.*, the DLCs' GD_CustomItemPools_<dlc>.Rewards.*) are
KeyedItemPoolDefinitions: when one is rolled the engine takes the entry of the player's
PlayerClassIdentifierDefinition.CharacterCustomizations whose ItemPoolKey is that pool's Key and
rolls its CustomizationItemPool instead. customs_unlocks.json says which BL2 key each of Jack's
items sits on (reference/customization-sources.md); bind_unlocks() writes the entries on our runtime
class id (re-done whenever characterslot re-constructs it), join_item_libraries() puts the items and
balances in the main game's SKU 0 asset libraries so a save can encode them (see classmods.py, 4),
patch_slot_machine() adds the five items BL2 never drops to the slot machines' skin pool, and
ensure_defaults_unlocked() unlocks what TPS shipped unlocked (the F/G/H colours, Jacked Up, And
Broke His Crown, Gearbox) with the default head/skin.
"""
import time
import traceback

import unrealsdk
from . import diag
from mods_base import hook
from unrealsdk import construct_object
from unrealsdk.commands import add_command
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from .dlcbundle import TULIP_CONTENT_DIR as TULIP_CONTENT      # the packages' folder, derived from this file's location

TAG = "[Doppelganger] customs:"
# Borderlands 2 ships CustomizationUsage_ExtraPlayerA..P; Gaige is A, Krieg is B. Jack was on C
# until 2026-09-24, when Nisha's custom_dlc_loader turned out to hardcode C as well
# (sdk_mods/custom_dlc_loader/__init__.py:12382). Two characters on one usage means each one's heads
# and skins are eligible for the other, and whichever of us registers last renames the shared usage
# object: our log read "usage name 'Lawbringer' -> 'Doppelganger'" on every pass and hers wrote it
# back. D through H are unclaimed in a Doppelganger + Nisha + Athena install. The slot is not
# recorded in a save (unlocks key on ProfileEntryID), so moving it costs players nothing.
#
# PUT BACK TO C on 2026-09-24, and it must not move again until the packages move with it.
# build_customs.py bakes ExtraPlayerC into the packages. Setting the class's EligibleUsage to D
# while the definitions were still tagged C meant the default head and skin - which are applied
# before _fix_usage() re-tags anything - failed the eligibility check: "Jack's Regular Attire"
# unequipped itself on every load and the cliff stand-in had nothing to wear. Moving the slot is a
# package change first and a constant change second, never the other way round.
USAGE_CLASS = "CustomizationUsage_ExtraPlayerC"
USAGE_NAME = "Doppelganger"          # CustomizationUsageName: the item card's "<Name> Head Customization"
CLASS_DEF_PATH = "GD_Doppelganger_Package.Doppelganger"       # characterslot's runtime PlayerClassDefinition
PACKAGE_NAME = "GD_Doppelganger_Package"
JACK_PROFILE_INDEX = 900
ALLOW_APPLY = False          # characterslot._block_customization_for_doppelganger stands aside when True

_made: dict = {}             # leaf -> path of the definitions constructed this session


def _log(msg: str) -> None:
    diag.info(f"{TAG} {msg}")


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except Exception:
        return None


def _manager():
    from . import characterslot
    try:
        g = characterslot._get_willow_globals()
        m = g.TheCustomizationManager if g is not None else None
        if m is not None:
            return m
    except Exception:
        pass
    for m in unrealsdk.find_all("WillowCustomizationManager", exact=False):
        if not m.Name.startswith("Default__"):
            return m
    return None


# WillowCustomizationManager.AllCustomizations is global and survives a character change, so
# everything register() put in it during Jack's session is still there when the next character loads
# from the main menu. The Quick Change filters that list by the player's EligibleUsage, which hides
# Jack's ordinary heads from Gaige - but his DEFAULT head and skin live in GD_DefaultCustoms_*, and
# Borderlands 2 treats those as always unlocked and lists them anyway. So Gaige was offered "Jack"
# next to her own default, and only that one (user's screenshots, 2026-09-23).
#
# Ours come out of the list whenever the player is not Jack, and register() puts them back when he
# is. Only definitions this mod added are touched.
_pruned_for = None


_hold_until = 0.0        # after a registration made FOR Jack, the list is his for this long
_prune_checked_at = 0.0  # the list is scanned at most once a second from the tick


def jack_previewed() -> str:
    """Jack's preview pawn is being dressed (class select, cliff): the list is his for a while, and
    if another character's preview pruned it, it is put back now. Cheap when nothing is pruned."""
    global _hold_until
    _hold_until = time.monotonic() + JACK_HOLD_SECONDS
    if _pruned_for is True:
        return register(for_jack=True)
    return ""


def prune_if_not_ours(is_ours: bool, force: bool = False) -> None:
    """Take Jack's customizations out of the shared manager while someone else is playing.

    Not within JACK_HOLD_SECONDS of register(for_jack=True): while a preview pawn is rebuilt the
    tick's identity read comes back "not Jack" for a few frames, which pruned the list under the
    class-select screen's own picker build and greyed Jack's head and skin out on the second click
    (user, 2026-09-25)."""
    global _pruned_for, _hold_until
    if is_ours:
        _pruned_for = None               # register() owns the list again
        return
    if force:
        # another character's preview pawn is being dressed right now (characterslot's apply hook,
        # name known): the class-select screen built Gaige's picker before the tick got to prune,
        # so her first click listed Jack's head (user, 2026-09-25); the hold is for the tick only
        _hold_until = 0.0
        _pruned_for = None
    if not _made or time.monotonic() < _hold_until:
        return
    # _pruned_for used to mean "done, skip": the engine re-adds Jack's defaults whenever it rebuilds
    # the list (opening the class-select screen), so a flag set at boot let them sit there for
    # Gaige's first picker (doppelcustom list at that screen: all four in AllCustomizations,
    # 2026-09-25). The list itself is the truth; read it, at most once a second.
    global _prune_checked_at
    now = time.monotonic()
    if not force and now < _prune_checked_at + 1.0:
        return
    _prune_checked_at = now
    m = _manager()
    if m is None:
        return
    try:
        ours = set(_made.values()) | set(STRAY_DEFAULTS)
        keep = [c for c in m.AllCustomizations
                if c is None or c._path_name() not in ours]
        removed = len(m.AllCustomizations) - len(keep)
        _pruned_for = True
        if removed:
            m.AllCustomizations = keep
            unrealsdk.logging.info(f"{TAG} {removed} of Jack's customizations taken out of the "
                                   f"shared list for another character")
    except Exception:  # noqa: BLE001
        _pruned_for = True


def fix_stray_usage() -> str:
    """Any customization that loads one of OUR CD_Doppelganger_* packages must be Jack's usage,
    wherever it happens to live.

    The startup package is built from Gaige's, and it kept her GD_DefaultCustoms_*.Mechro group with
    Jack's content dropped into it: Skin_Default reads "Jack's Regular Attire" with PackageName
    CD_Doppelganger_Skin_Default and UsageFlags [ExtraPlayerA]. The registration table only knows the
    .Doppel group it builds itself, so nothing ever looked at that one and Jack's entries were
    offered in Gaige's Quick Change (user's screenshot, 2026-09-23). Keyed on PackageName rather than
    path, so Gaige's own CD_Mechro_* defaults sitting in the same group are left exactly as they are.
    """
    fixed = []
    try:
        everything = list(unrealsdk.find_all("CustomizationDefinition"))
    except Exception:  # noqa: BLE001
        return "stray usage: could not enumerate"
    for d in everything:
        try:
            if not str(d.PackageName).startswith("CD_Doppelganger_"):
                continue
            if d._path_name() in STRAY_DEFAULTS:
                if _bury_stray(d):
                    fixed.append(d._path_name() + " (buried)")
                continue
            if _fix_usage(d):
                fixed.append(d._path_name())
        except Exception:  # noqa: BLE001
            continue
    if not fixed:
        return "stray usage: none"
    return f"stray usage: {len(fixed)} re-tagged to {USAGE_CLASS} ({', '.join(x.split('.')[-1] for x in fixed[:4])})"


DEAD_USAGE_CLASS = "CustomizationUsage_ExtraPlayerP"   # no character claims P; a definition tagged with it is listed for nobody


def _bury_stray(d: UObject) -> int:
    """The streaming file's root-level twin of a default gets a usage no character owns, so the
    engine's own list rebuild (every station open) never lists it for anyone. Taking it out of
    AllCustomizations was not enough: it came back within ten seconds (log, 2026-09-25 03:11)."""
    try:
        usage = unrealsdk.find_class(DEAD_USAGE_CLASS)
        flags = list(d.UsageFlags)
        if usage is None or (len(flags) == 1 and flags[0] is usage):
            return 0
        d.UsageFlags = [usage]
        return 1
    except Exception:  # noqa: BLE001
        return 0


def _fix_usage(d: UObject) -> int:
    """Put Jack's usage on one of his customizations. 1 if it had to be changed.

    UsageFlags is what the customization station filters on, and nothing was ever setting it: the
    definitions are clones of Gaige's and kept her CustomizationUsage_ExtraPlayerA, so Jack's
    entries were offered to Gaige - a player saw his skin in her station (user, 2026-09-23). The
    class definition's EligibleUsage was already ExtraPlayerC; this is the other half of the pair.
    """
    try:
        usage = unrealsdk.find_class(USAGE_CLASS)
        if usage is None:
            return 0
        flags = [u for u in d.UsageFlags]
        if len(flags) == 1 and flags[0] is usage:
            return 0
        d.UsageFlags = [usage]
        return 1
    except Exception:  # noqa: BLE001
        return 0


def set_eligible_usage() -> str:
    d = _find("PlayerClassDefinition", CLASS_DEF_PATH)
    if d is None:
        return "class definition not built yet"
    usage = unrealsdk.find_class(USAGE_CLASS)
    d.EligibleUsage = [usage]
    # the usage class's display name is what the item card prints ("<Name> Head Customization");
    # BL2 localises it per class in WillowGame.int, and an unused slot inherits "Universal". The
    # installer ships an overlay the way Krieg's DLC does; this covers a session where it did not load
    # The display name lives on the usage class's ClassDefaultObject, which is global. Never take
    # one another mod has already named: that is what fought Nisha over 'Lawbringer'. Only an
    # unclaimed slot (Borderlands 2 leaves the spare ones as "Universal") or one already saying ours
    # is written; anything else is left exactly as found and reported.
    name = ""
    try:
        cdo = usage.ClassDefaultObject
        name = str(cdo.CustomizationUsageName)
        if name == USAGE_NAME:
            pass
        elif name in ("", "None", "Universal"):
            cdo.CustomizationUsageName = USAGE_NAME
            name = f"{name!r} -> {USAGE_NAME!r}"
        else:
            name = f"{name!r}, left alone: another mod named this usage"
    except Exception:
        name = "unreadable"
    return f"EligibleUsage of {d.Name} -> [{USAGE_CLASS}] (usage name {name})"


DEF_PACKAGE = "GD_AllCustoms_Doppelganger"
# Until 2026-09-25 the streaming file carried a second, identical pair of Jack's defaults at its ROOT
# (moved since to GD_DefaultCustoms_Doppelganger.Doppel.*, the canonical path, the way Gaige's file
# carries hers, so the engine dedupes it). What follows stays as a safety net for saves written
# by earlier builds, which recorded the old path; those slots now resolve to None and
# _missing_defaults seeds the default. Old description:
# The streaming file also carried a second, identical pair of Jack's defaults at its ROOT
# (GD_Doppelganger_Streaming.Head_Default / Skin_Default: same names, same CD_ packages). Both pairs
# land in the customization manager's list, so Jack's station listed "Jack" twice, and this pair is
# not in the registration table so prune_if_not_ours never took it out for another character: it is
# the "Jack" head Gaige's station offered (her PRI requested exactly this object, 2026-09-25). They
# are kept out of the list altogether; a save that recorded one still resolves it by path.
STRAY_DEFAULTS = ("GD_Doppelganger_Streaming.Head_Default", "GD_Doppelganger_Streaming.Skin_Default")
JACK_HOLD_SECONDS = 5.0    # see prune_if_not_ours
DEFAULTS_PACKAGE = "GD_DefaultCustoms_Doppelganger"     # BL2's always-unlocked defaults all live in GD_DefaultCustoms_*
DEF_GROUP = "Doppel"
_table: list | None = None
_registered_count = 0


def _load_table() -> list:
    global _table
    if _table is None:
        import json
        import os
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "customs_table.json")
        try:
            with open(path) as fh:
                _table = list(json.load(fh).values())
        except Exception:
            _log("customs_table.json unreadable: " + traceback.format_exc().splitlines()[-1])
            _table = []
        # Jack's defaults (the shipped CD_Doppelganger_*_Default packages), always unlocked (index 0)
        _table = [{"leaf": "Head_Default", "kind": "head", "package": "CD_Doppelganger_Head_Default", "data": "Default", "name": "Jack", "index": 0},
                  {"leaf": "Skin_Default", "kind": "skin", "package": "CD_Doppelganger_Skin_Default", "data": "Default", "name": "Jack's Regular Attire", "index": 0}] + _table
        _table = _with_packages(_table)
    return _table


def _with_packages(rows: list) -> list:
    """Only the customizations whose CD package is actually on disk. A build that failed on one file
    used to leave its definition in the list: the head was offered, the engine then asked for a
    package that was not there, and the level after that never finished loading (players, 2026-09-22).
    The rest of the wardrobe still works."""
    import os
    try:
        have = {f[:-4] for f in os.listdir(TULIP_CONTENT) if f.lower().endswith(".upk")}
    except OSError:
        return rows                       # cannot read the folder: assume the build is fine
    keep, gone = [], []
    for row in rows:
        if row["package"] + "_SF" in have or row["package"] in have:
            keep.append(row)
        else:
            gone.append(row["leaf"])
    if gone:
        # always logged, not behind the diagnostic option: this is the one line that separates "the
        # wardrobe is empty because another mod took it" from "the wardrobe is empty because the
        # build failed", and the players who need it have diagnostics off (2026-09-22)
        unrealsdk.logging.warning(
            f"{TAG} {len(gone)} of {len(rows)} customization(s) left out, their package was not built: "
            f"{sorted(gone)[:6]}" + ("..." if len(gone) > 6 else "") + "; run doppelsetup build"
        )
    return keep


RF_ROOTSET = 0x4000


def _rooted(cls: str, outer, leaf: str):
    """construct_object reusing an existing object of that path, put in the root set: nothing else
    references a definition until a manager lists it, and the first GC took all three (2026-09-16)."""
    existing = _find(cls, f"{outer._path_name()}.{leaf}" if outer is not None else leaf)
    obj = existing if existing is not None else construct_object(cls, outer, leaf)
    try:
        if not int(obj.ObjectFlags) & RF_ROOTSET:
            obj.ObjectFlags = int(obj.ObjectFlags) | RF_ROOTSET
    except Exception:
        pass
    return obj


def _def_group(package: str = DEF_PACKAGE):
    pkg = _rooted("Package", None, package)
    return _rooted("Package", pkg, DEF_GROUP)


def _def_path(row: dict) -> str:
    return f"{DEFAULTS_PACKAGE if row['index'] == 0 else DEF_PACKAGE}.{DEF_GROUP}.{row['leaf']}"


def _paths_in(m) -> set:
    """Full paths of the manager's list (leaf names collide: every class has a Head_Default)."""
    out = set()
    try:
        for x in m.AllCustomizations:
            if x is not None:
                out.add(x._path_name())
    except Exception:
        pass
    return out


DEFS_PACKAGE_FILE = "Doppelganger_Customs"       # build_customs.py defs -> DLC/Tulip/Compat/Content


def _load_defs_package():
    """The definitions package (linker-loaded, like GD_AllCustoms_Tulip inside Tulip_Startup_SF):
    a runtime-constructed twin of a CD file's definition export is a fatal error when that file
    loads (2026-09-16), so nothing is constructed any more."""
    import os
    if _find("CustomizationDefinition", f"{DEFAULTS_PACKAGE}.{DEF_GROUP}.Head_Default") is not None:
        return "resident"
    for attempt in (DEFS_PACKAGE_FILE, os.path.join(TULIP_CONTENT, DEFS_PACKAGE_FILE + ".upk")):
        try:
            pkg = unrealsdk.load_package(attempt)
        except Exception:
            pkg = None
        if pkg is not None:
            return f"loaded ({attempt if attempt == DEFS_PACKAGE_FILE else 'by path'})"
    return "NOT loadable"


DEFAULT_CD_PACKAGES = ("CD_Doppelganger_Head_Default_SF", "CD_Doppelganger_Skin_Default_SF")


def preload_default_packages() -> str:
    """Pull the default head and skin packages in by path.

    The engine loads a customization's package by name, which only works once the DLC bundle has
    registered our Content folder; a launch where the install came late (an update rebuilding one of
    the files the bundle maps) died on "I/O failure operating on 'CD_Doppelganger_Head_Default_SF'"
    (user, 2026-09-22). Loading them ourselves makes the objects resident, so the engine's by-name
    load is never reached."""
    import os
    from . import characterslot
    done = []
    deferred = []
    for name in DEFAULT_CD_PACKAGES:
        leaf = name[:-3]
        if _find("CustomizationData_Head", f"{leaf}.Default") is not None or _find("CustomizationData_Skin", f"{leaf}.Default") is not None:
            continue                          # already resident
        # At import nothing in Tulip's folder loads by name yet (Gaige's own packages failed the same way,
        # 2026-09-29), and loaded by path this skin package's copies of Gaige's body textures took her paths
        # before the menu built her: black body at launch. So at import it waits; the next registration (the
        # character-select switch, a save load, the 10 s check) loads it by name, as the engine itself would.
        if getattr(characterslot, "_import_phase", False):
            try:
                if unrealsdk.load_package(name) is not None:
                    done.append(name)
                    continue
            except Exception:  # noqa: BLE001
                pass
            deferred.append(name)
            continue
        for attempt in (name, os.path.join(TULIP_CONTENT, name + ".upk")):
            try:
                if unrealsdk.load_package(attempt) is not None:
                    done.append(name)
                    break
            except Exception:  # noqa: BLE001
                continue
    if deferred:
        return f"preloaded {done}; {deferred} wait for a by-name load after import"
    return f"preloaded {done}" if done else "defaults already resident"


# Every Jack customization package carries Gaige's body and head textures under her own paths (his Master_Player
# copy and Mati_Default_Body reference them; 108 skins also carry her skin instance of the same colour), and the
# engine keeps whichever copy loads first. Ours are byte-equivalent to hers, yet when ours win her body renders
# black: at launch with Gaige last played (our default packages load at import, before the menu loads her skin)
# and after a Jack -> Gaige switch (user, 2026-09-29; the same shape as the black class mods of 0.9.6, which the
# Ultra HD pack's copies winning hid). So her own packages are loaded first, by name, and the shared textures
# rooted: our packages then find them resident and use hers.
GAIGE_ORIGINAL_PACKAGES = ("CD_Mechro_Skin_Default_SF", "CD_Mechro_Head_Default_SF", "CD_Mechro_Head_Mechro001_SF")
GAIGE_SHARED_ART = tuple(f"Tulip_Char_Mechromancer.Textures.Mechromancer{part}_{kind}" for part in ("Body", "Head")
                         for kind in ("Dif", "Msk", "Nrm")) \
    + tuple(f"CD_Heads_Mechro_Tulip.Textures.Mechro001_{kind}" for kind in ("Dif", "Nrm", "Comp"))
_gaige_pinned = False


def pin_gaige_originals() -> str:
    global _gaige_pinned
    if _gaige_pinned:
        return "Gaige's art already pinned"
    loaded, failed = [], []
    for name in GAIGE_ORIGINAL_PACKAGES:
        try:
            if unrealsdk.load_package(name) is not None:
                loaded.append(name)
                continue
        except Exception:  # noqa: BLE001
            pass
        failed.append(name)
    rooted = missing = 0
    for path in GAIGE_SHARED_ART:
        tex = _find("Texture2D", path)
        if tex is None:
            missing += 1
            continue
        try:
            if not int(tex.ObjectFlags) & RF_ROOTSET:
                tex.ObjectFlags = int(tex.ObjectFlags) | RF_ROOTSET
            rooted += 1
        except Exception:  # noqa: BLE001
            missing += 1
    _gaige_pinned = not failed
    return (f"Gaige's own art first: {len(loaded)} of {len(GAIGE_ORIGINAL_PACKAGES)} packages loaded"
            + (f" (failed: {failed})" if failed else "") + f", {rooted} textures rooted" + (f", {missing} missing" if missing else ""))


_pin_next_try = 0.0
_pin_tries = 0


def pin_tick() -> None:
    """Retry the pin from the first menu ticks until Tulip's folder loads by name. The pin at import always
    fails (nothing there loads by name yet), and the next registration came too late: at the Jack save load the
    engine had already loaded his skin package, so the pin rooted his copies instead of hers (the black body
    after a Jack -> Gaige switch, 2026-09-29). Half a second after the folder becomes loadable is well before
    the menu loads the last save."""
    global _pin_next_try, _pin_tries
    if _gaige_pinned:
        return
    now = time.monotonic()
    if now < _pin_next_try:
        return
    _pin_next_try = now + 0.5
    _pin_tries += 1
    note = pin_gaige_originals()
    if _gaige_pinned:
        diag.info(f"[Doppelganger] customs: {note} (menu tick, try {_pin_tries})")


def register(for_jack: bool = False) -> str:
    """Jack's usage on his class definition, the definitions package loaded and every definition of
    the table rooted and in the manager's list. Idempotent; called after the slot registration and
    from the class mods' 10 s check.

    `for_jack`: the caller knows this is Jack's own save being loaded (characterslot's
    FinishSaveGameLoad hook). At the character-select cliff pc.Pawn is the PREVIOUS preview's pawn,
    so after Gaige was previewed the guard below read "another character is in play" for Jack's own
    preview and his pruned list was never put back: nothing else runs at the cliff to do it, and
    the stand-in had no head or skin to wear (user, 2026-09-25)."""
    global _registered_count, ALLOW_APPLY, _pruned_for
    # Not while another character is in play. Everything below is global - the shared customization
    # manager, the on-demand package names, and above all preload_default_packages(), which loads
    # CD_Doppelganger_Head_Default_SF and so makes GD_DefaultCustoms_Doppelganger.Doppel.Head_Default
    # resident. Borderlands 2 lists GD_DefaultCustoms_* entries as always-unlocked whatever their
    # usage says, so simply having it loaded put "Jack" in Gaige's Quick Change - taking it back out
    # of AllCustomizations afterwards did not help, because that is not where the screen finds it
    # (user's screenshots, 2026-09-23). At the main menu there is no pawn and this still runs, which
    # is what the character-select preview needs.
    from mods_base import get_pc
    pc = get_pc()
    if for_jack:
        global _hold_until
        _pruned_for = None                       # the list is Jack's again
        _hold_until = time.monotonic() + JACK_HOLD_SECONDS
    elif pc is not None and pc.Pawn is not None and not _playing_jack():
        prune_if_not_ours(False)
        return "another character is in play; Jack's customizations left out"
    notes = [pin_gaige_originals(), set_eligible_usage(), register_on_demand_names()]
    how = _load_defs_package()
    notes.append(f"definitions package {how}")
    notes.append(preload_default_packages())
    m = _manager()
    if m is None:
        return "; ".join(notes) + "; no customization manager yet"
    present = _paths_in(m)
    added = missing = wrong_usage = 0
    for row in _load_table():
        path = _def_path(row)
        d = _find("CustomizationDefinition", path)
        if d is None:
            missing += 1
            continue
        try:
            if not int(d.ObjectFlags) & RF_ROOTSET:
                d.ObjectFlags = int(d.ObjectFlags) | RF_ROOTSET
        except Exception:
            pass
        wrong_usage += _fix_usage(d)
        _made[row["leaf"]] = path
        if path not in present:
            try:
                m.AllCustomizations.append(d)
                added += 1
            except Exception:
                notes.append("append failed: " + traceback.format_exc().splitlines()[-1])
                break
    try:
        strays = [c for c in m.AllCustomizations if c is not None and c._path_name() in STRAY_DEFAULTS]
        if strays:
            m.AllCustomizations = [c for c in m.AllCustomizations
                                   if c is None or c._path_name() not in STRAY_DEFAULTS]
            notes.append(f"{len(strays)} stray root default(s) taken out of the list")
    except Exception:
        notes.append("stray defaults: " + traceback.format_exc().splitlines()[-1][:100])
    _registered_count = len(_made)
    ALLOW_APPLY = bool(_made)
    notes.append(f"{len(_load_table())} definitions ({added} added to the manager, {missing} missing"
                 + (f", {wrong_usage} re-tagged to {USAGE_CLASS}" if wrong_usage else "") + ")")
    for step in (fix_stray_usage, seed_default_profile, bind_unlocks, join_item_libraries, patch_slot_machine):
        try:
            notes.append(step())
        except Exception:
            notes.append(f"{step.__name__} failed: " + traceback.format_exc().splitlines()[-1][:160])
    return "; ".join(notes)


def register_on_demand_names() -> str:
    """Our CD_Doppelganger_* package names in every WillowPlayerPawnDataManager's
    LoadedOnDemandPackageNames; the list characterslot uses for the pawn archetype and the shipped
    default head/skin packages, which resolve by name only through it (2026-09-16)."""
    names = sorted({row["package"] for row in _load_table()} | {DEFS_PACKAGE_FILE})
    n = 0
    try:
        managers = list(unrealsdk.find_all("WillowPlayerPawnDataManager"))
    except Exception:
        managers = []
    for mgr in managers:
        try:
            have = {str(x) for x in mgr.LoadedOnDemandPackageNames}
            for name in names:
                if name not in have:
                    mgr.LoadedOnDemandPackageNames.append(name)
                    n += 1
        except Exception:
            _log("LoadedOnDemandPackageNames append failed: " + traceback.format_exc().splitlines()[-1])
    return f"{len(names)} package names on {len(managers)} pawn data manager(s) ({n} added)"


# ---------------------------------------------------------------- defaults for a new character
PROFILE_PATH = "GD_Doppelganger_Package.Profile_Doppelganger"      # characterslot's PlayerSaveGame template
BOOST_PROFILE_PATH = "GD_Doppelganger_Package.Profile_Doppelganger30"  # the level 30 one, when the Fight for Sanctuary DLC is there
HEAD_SLOT, SKIN_SLOT = 0, 4        # PlayerSaveGame.AppliedCustomizations[5], indexed by CustomizationType.PRICustomizationIndex


def _default_defs():
    return (_find("CustomizationDefinition", f"{DEFAULTS_PACKAGE}.{DEF_GROUP}.Head_Default"),
            _find("CustomizationDefinition", f"{DEFAULTS_PACKAGE}.{DEF_GROUP}.Skin_Default"))


def _missing_defaults(save: UObject, head: UObject, skin: UObject) -> list:
    """Which of the two defaults a save's applied slots lack.

    A slot that already holds one of Jack's own customizations is left alone. It used to be
    rewritten whenever it was not the default, and the engine hands back this same PlayerSaveGame
    object for the character in play (characterslot._force_default_save_game), so every pass of
    register() put the defaults back over whatever the player had picked: the head looked right
    until they saved and quit, and the save on disk always read Head_Default / Skin_Default
    (players on release day, and every Jack save on this machine, 2026-09-22)."""
    ours = set(_made.values())
    try:
        slots = save.AppliedCustomizations
    except Exception:  # noqa: BLE001
        return []
    # A save whose customizations were written while Jack's definitions were not resident comes back
    # with an EMPTY or short AppliedCustomizations, and slots[SKIN_SLOT] then raises "IndexError:
    # TArray index out of range" - thrown from the one path that would have repaired it, so the
    # character stays headless for good and the cliff stand-in renders nothing. Observed repeating
    # once every ten seconds on 2026-09-24 while Jack was invisible in the main menu; re-picking the
    # head by hand and saving was the only cure. Treat a missing slot as empty.
    out = []
    for slot, default in ((HEAD_SLOT, head), (SKIN_SLOT, skin)):
        cur = slots[slot] if slot < len(slots) else None
        keep = False
        if cur is not None:
            try:
                path = cur._path_name()
                # the streaming file's root-level twin of the default shares its leaf name, so the
                # name test alone kept it; it is off the station's list now, so it counts as missing
                keep = path not in STRAY_DEFAULTS and (path in ours or cur.Name == default.Name)
            except Exception:  # noqa: BLE001
                keep = True                  # unreadable: never clobber what is there
        if not keep:
            out.append(default)
    return out


def _set_applied_defaults(save: UObject, need: list) -> None:
    """Only the slots `need` names, so seeding a missing head cannot take the player's skin with it.
    AppliedCustomizations is a fixed array: the SDK reads it as a tuple and only takes a whole
    sequence back (writing one slot raised TypeError, 2026-09-17)."""
    slots = list(save.AppliedCustomizations)
    if len(slots) <= max(HEAD_SLOT, SKIN_SLOT):
        slots += [None] * (max(HEAD_SLOT, SKIN_SLOT) + 1 - len(slots))   # a damaged save is short
    for d in need:
        slots[HEAD_SLOT if d.Name.startswith("Head") else SKIN_SLOT] = d
    save.AppliedCustomizations = tuple(slots)


def migrate_stray_defaults(save: UObject, pri: UObject | None = None) -> str:
    """A save that recorded the streaming file's root-level twin of a default gets the real one
    written into that slot, and requested through the PRI when there is one, so the station shows
    it as equipped and the next save records the proper path (user, 2026-09-25: one "Jack" head
    listed, none marked equipped)."""
    if save is None:
        return ""
    head, skin = _default_defs()
    if head is None or skin is None:
        return ""
    need = []
    try:
        slots = list(save.AppliedCustomizations)
        for slot, default in ((HEAD_SLOT, head), (SKIN_SLOT, skin)):
            cur = slots[slot] if slot < len(slots) else None
            if cur is not None and cur._path_name() in STRAY_DEFAULTS:
                need.append(default)
    except Exception:  # noqa: BLE001
        return "stray defaults: " + traceback.format_exc().splitlines()[-1][:100]
    if not need:
        return ""
    _set_applied_defaults(save, need)
    if pri is not None:
        for d in need:
            try:
                pri.InitiateCustomizationRequest(NewCustomization=d)
            except Exception:  # noqa: BLE001
                pass
    return f"stray twin in the save replaced by {'/'.join(d.Name for d in need)}"


def seed_default_profile() -> str:
    """A new character is built from Profile_Doppelganger, a copy of Gaige's profile: its applied
    customizations are empty, and the engine's fallback found her defaults through the twins the
    old default packages carried. Now that Jack's defaults are his own (usage ExtraPlayerC), write
    them into the template so a new Jack starts with his head and skin (2026-09-17)."""
    save = _find("PlayerSaveGame", PROFILE_PATH)
    if save is None:
        return "profile: not built yet"
    head, skin = _default_defs()
    if head is None or skin is None:
        return "profile: default definitions not resident"
    try:
        done = []
        for label, s in (("", save), ("30", _find("PlayerSaveGame", BOOST_PROFILE_PATH))):
            need = _missing_defaults(s, head, skin) if s is not None else []
            if need:
                _set_applied_defaults(s, need)
                done.append(label)
        if not done:
            return "profile: defaults already set"
        return "profile: default head and skin set" + (" (level 30 profile too)" if "30" in done else "")
    except Exception:
        return "profile: " + traceback.format_exc().splitlines()[-1][:120]


_standin_defaults_done: set = set()


def ensure_standin_customized(standin: UObject) -> None:
    """The character-select / cliff stand-in stays hidden until a head and a skin have applied. Its
    save is the class-select screen's "default Jack" copy of the profile; when that copy has empty
    slots (built before the seed took), put the defaults in it and request them through its PRI,
    which is what picking a head on that screen does (2026-09-17)."""
    if standin is None or standin.Name in _standin_defaults_done:
        return
    try:
        save, pri = standin.SaveGame, standin.OwningPRI
        if save is None or pri is None:
            return
        head, skin = _default_defs()
        if head is None or skin is None:
            return
        need = _missing_defaults(save, head, skin)
        _standin_defaults_done.add(standin.Name)
        if not need:
            return
        _set_applied_defaults(save, need)
        for d in need:
            pri.InitiateCustomizationRequest(NewCustomization=d)
        _log(f"{standin.Name} had no {'/'.join(d.Name for d in need)}: defaults set and requested")
    except Exception:
        _standin_defaults_done.add(standin.Name)
        _log("stand-in defaults: " + traceback.format_exc().splitlines()[-1][:120])


def forget_standin(name: str) -> None:
    _standin_defaults_done.discard(name)


_pawn_defaults_done: set = set()
_pawn_first_seen: dict = {}
PAWN_GRACE = 30.0        # seconds a new pawn is left alone before anything is written to it


def _kind(d) -> str:
    return "Head" if d.Name.startswith("Head") else "Skin"


def _wanted_customizations(pri: UObject) -> tuple:
    """What this character should be wearing, best source first: whatever the replication info
    already holds, then whatever the loaded save asked for, then the defaults. Only the last of
    those is a guess, and it used to be the only one consulted."""
    want, source = {}, {}

    head_def, skin_def = _default_defs()

    def offer(d, why):
        if d is None:
            return
        try:
            if d._path_name() in STRAY_DEFAULTS:      # the root-level twin: use the real default
                d = head_def if _kind(d) == "Head" else skin_def
                why += " (stray twin replaced)"
        except Exception:  # noqa: BLE001
            pass
        if d is not None and _kind(d) not in want:
            want[_kind(d)] = d
            source[d.Name] = why

    try:
        for d in pri.RemoteCustomizations:
            offer(d, "already on the character")
    except Exception:  # noqa: BLE001
        pass
    from . import characterslot
    for _slot, d in characterslot.loaded_customizations():
        offer(d, "from the loaded save")
    offer(head_def, "the default")
    offer(skin_def, "the default")
    return want, source


def ensure_pawn_customized(pawn: UObject) -> None:
    """A Jack pawn that has ended up with no head or skin gets one, from the 3 s tick in classmods.

    This used to read `pawn.HeadCustomizationData is None` and request the defaults on the spot. The
    pawn exists well before a loaded save's customizations reach it, so on a load the tick could get
    there first and ask for the default head and skin over the player's own; the next save then wrote
    the defaults to disk, which is why a chosen head held until a save and quit and came back wrong
    (players, 2026-09-22). So: nothing is written to a pawn for its first PAWN_GRACE seconds, longer
    than any load takes, and the defaults are the last resort rather than the only answer, behind
    what the character already has and what the save asked for (_wanted_customizations)."""
    if pawn is None or pawn.Name in _pawn_defaults_done:
        return
    if time.monotonic() - _pawn_first_seen.setdefault(pawn.Name, time.monotonic()) < PAWN_GRACE:
        return
    try:
        pri = pawn.PlayerReplicationInfo
        if pri is None:
            return
        _pawn_defaults_done.add(pawn.Name)
        want, source = _wanted_customizations(pri)
        need = [d for slot, d in (("HeadCustomizationData", want.get("Head")),
                                  ("SkinCustomizationData", want.get("Skin")))
                if d is not None and getattr(pawn, slot) is None]
        for d in need:
            pri.InitiateCustomizationRequest(NewCustomization=d)
        if need:
            unrealsdk.logging.info(
                f"{TAG} {pawn.Name} still had no "
                + "/".join(("head" if d.Name.startswith("Head") else "skin") for d in need)
                + f" {PAWN_GRACE:.0f}s in: requested "
                + ", ".join(f"{d.Name} ({source[d.Name]})" for d in need)
            )
    except Exception:
        _pawn_defaults_done.add(pawn.Name)
        _log("pawn defaults: " + traceback.format_exc().splitlines()[-1][:120])


def forget_pawns() -> None:
    """From a level change: the next level's pawn is a new one and gets its own grace period."""
    _pawn_defaults_done.clear()
    _pawn_first_seen.clear()


_registered_ok_until = 0.0     # a full pass that came back True holds for this long
_registered_len = -1           # the manager list's length when that pass ran
REGISTERED_CHECK_SECONDS = 60.0


def invalidate_checks() -> None:
    """A level change: every cached answer below is stale (the managers are rebuilt per map)."""
    global _registered_ok_until, _registered_len
    _registered_ok_until = 0.0
    _registered_len = -1


def registered() -> bool:
    """Are our definitions still in the manager's list, the reward keys on the class id, the items
    in the SKU 0 libraries and the slot machines patched? (Jack's tick only.)

    The full pass walks the whole customization list through the engine and find_all()s the
    asset-library managers: 29 ms in one frame, every ten seconds, the hitch a player feels in
    ordinary play (doppelperf, 2026-09-25). So a True answer holds for a minute, and inside that a
    list whose LENGTH has not changed since the pass cannot have lost an entry (removal is the only
    way ours go missing), which is one integer read instead of a few hundred path reads."""
    global _registered_ok_until, _registered_len
    m = _manager()
    if m is None or not _made:
        return False
    now = time.monotonic()
    try:
        n = len(m.AllCustomizations)
    except Exception:  # noqa: BLE001
        n = -2
    if now < _registered_ok_until and n == _registered_len:
        return True
    present = _paths_in(m)
    if not all(path in present for path in _made.values()):
        return False
    ok = unlocks_bound() and item_libraries_joined() and slot_machine_patched()
    if ok:
        _registered_ok_until = now + REGISTERED_CHECK_SECONDS
        _registered_len = n
    return ok


# ---------------------------------------------------------------- unlock items (customs_unlocks.json)
ITEMS_PACKAGE = "GD_Doppelganger_Items"
SLOT_POOL = "gd_slotmachine.ItemPools.SlotMachineSkins"       # per-map object; BL2 lists Tediore/Vladof Uncommon in it
_unlocks: dict | None = None


def _load_unlocks() -> dict:
    global _unlocks
    if _unlocks is None:
        import json
        import os
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "customs_unlocks.json")
        try:
            with open(path) as fh:
                _unlocks = json.load(fh)
        except Exception:
            _log("customs_unlocks.json unreadable: " + traceback.format_exc().splitlines()[-1])
            _unlocks = {}
    return _unlocks


def _class_id():
    from . import classmods
    return _find("PlayerClassIdentifierDefinition", classmods.CLASS_ID_PATH)


def _root(obj) -> None:
    try:
        if not int(obj.ObjectFlags) & RF_ROOTSET:
            obj.ObjectFlags = int(obj.ObjectFlags) | RF_ROOTSET
    except Exception:
        pass


def _playing_jack() -> bool:
    try:
        from mods_base import get_pc
        from . import characterslot
        return characterslot.is_doppelganger_fast(get_pc())
    except Exception:
        return False


def _entries():
    """(BL2 keyed pool path, its Key, our pool object) for every unlock whose pool is resident."""
    out, missing, seen = [], [], set()
    for leaf, e in _load_unlocks().get("pools", {}).items():
        if (e["key"], e["ours"]) in seen:          # several skins share a farmable boss key
            continue
        pool = _find("ItemPoolDefinition", e["ours"])
        if pool is None:
            missing.append(leaf)
            continue
        seen.add((e["key"], e["ours"]))
        _root(pool)
        out.append((e["pool"], int(e["key"]), pool))
    return out, missing


def bind_unlocks() -> str:
    """The class id's CharacterCustomizations, exactly the shape of Gaige's
    GD_TulipPackageDef.PlayerClassId.Mechromancer list: BL2 reward pool path + Key -> our pool."""
    cid = _class_id()
    if cid is None:
        return "unlocks: no class id yet"
    entries, missing = _entries()
    if not entries:
        return "unlocks: item pools not resident"
    u = _load_unlocks()
    for cls, paths in (("UsableCustomizationItemDefinition", u.get("items", {}).values()), ("InventoryBalanceDefinition", u.get("balances", {}).values())):
        for path in paths:
            obj = _find(cls, path)
            if obj is not None:
                _root(obj)
    if unlocks_bound():
        return f"unlocks: {len(entries)} reward keys already bound"
    # the runtime struct is (ItemPoolKey, CustomizationItemPool) only: the ItemPoolDefPath the cooked
    # class ids carry is a stale tag the loader skips (WillowGame.upk's CustomizationItemData has two
    # fields; TypeError on the kwarg, 2026-09-16); the Key alone matches the keyed pool
    arr = cid.CharacterCustomizations
    arr.clear()
    for path, key, pool in entries:
        arr.emplace_struct(ItemPoolKey=key, CustomizationItemPool=pool)
    spare = _fallback_entries({key for _p, key, _pool in entries})
    for key, pool in spare:
        arr.emplace_struct(ItemPoolKey=key, CustomizationItemPool=pool)
    return (f"unlocks: {len(entries)} reward keys bound to {cid.Name}"
            + (f" (+{len(spare)} unclaimed keys covered)" if spare else "")
            + (f" ({len(missing)} pools missing: {missing[:4]})" if missing else ""))


# Every reward pool Jack has no entry for hands out another character's cosmetic: the engine rolls
# the keyed pool's own contents when the player's class id does not claim its key, which is how a
# player killing Midge-Mong was given Gaige's head (2026-09-22). customs_unlocks.json names the keys
# Jack has a real item for; this covers the rest, whatever the installed DLC happen to add, so the
# roll produces a duplicate of one of his own instead of someone else's.
FALLBACK_HEAD = "Head1"          # Frost, the challenge head
FALLBACK_SKIN = "Gray"


def _our_pool(leaf: str):
    """One of the mod's own reward pools by leaf, found through the paths the table already holds
    rather than by rebuilding the package name here."""
    for e in _load_unlocks().get("pools", {}).values():
        path = e.get("ours", "")
        if path.rsplit(".", 1)[-1] == leaf:
            return _find("ItemPoolDefinition", path)
    return None


def _fallback_entries(claimed: set) -> list:
    head, skin = _our_pool(FALLBACK_HEAD), _our_pool(FALLBACK_SKIN)
    if head is None or skin is None:
        return []
    out, named = [], []
    for path, key in keyed_pools():
        if key in claimed:
            continue
        claimed.add(key)                      # two pools can share a key
        leaf = path.split(".")[-1]
        pool = head if "Head" in leaf else skin
        _root(pool)
        out.append((key, pool))
        named.append(f"{leaf}[{key}]")
    if named:
        unrealsdk.logging.info(f"{TAG} reward keys with no Jack item, covered with a duplicate: " + ", ".join(named))
    return out


def unlocks_bound() -> bool:
    cid = _class_id()
    if cid is None:
        return False
    wanted = {(int(e["key"]), e["ours"]) for e in _load_unlocks().get("pools", {}).values()}
    try:
        have = set()
        for x in cid.CharacterCustomizations:
            pool = x.CustomizationItemPool
            have.add((int(x.ItemPoolKey), pool._path_name() if pool is not None else None))
    except Exception:
        return False
    return bool(wanted) and wanted <= have


_libraries_joined = False


def join_item_libraries() -> str:
    """Our items and balances in the main game's SKU 0 asset libraries (one sublibrary per type
    appended to the base game's PackageAssetLibrary, the way classmods does for the COMs), so the
    save can encode a customization item left in the backpack."""
    global _libraries_joined
    from . import classmods
    u = _load_unlocks()
    items = [x for x in (_find("UsableCustomizationItemDefinition", p) for p in u.get("items", {}).values()) if x is not None]
    balances = [x for x in (_find("InventoryBalanceDefinition", p) for p in u.get("balances", {}).values()) if x is not None]
    if not items or not balances:
        return "libraries: items not resident"
    if item_libraries_joined():
        return f"libraries: {len(items)} items already in SKU 0"
    subs = {"ItemTypes": classmods._sublibrary(ITEMS_PACKAGE, "PackageAssetSublibrary_Customs", "ItemDefinition", items),
            "Balance": classmods._sublibrary(ITEMS_PACKAGE, "PackageAssetSublibrary_CustomsBalance", "InventoryBalanceDefinition", balances)}
    how = classmods.join_sublibraries(subs, {"ItemTypes": 0, "Balance": 0})
    _libraries_joined = True
    return f"libraries: {len(items)} items + {len(balances)} balances -> {how}"


def item_libraries_joined() -> bool:
    from . import classmods
    return classmods.sublibrary_registered("PackageAssetSublibrary_Customs")


def patch_slot_machine() -> str:
    """The five skins BL2 never drops (keys only the promo packs use) go into this map's slot-machine
    skin pool, next to BL2's own Tediore/Vladof Uncommon entries; Jack only, single player."""
    if not _playing_jack():
        return "slot machines: not Jack's session"
    pool = _find("ItemPoolDefinition", SLOT_POOL)
    if pool is None:
        return "slot machines: no pool in this map"
    have = set()
    try:
        for x in pool.BalancedItems:
            if x.ItmPoolDefinition is not None:
                have.add(x.ItmPoolDefinition._path_name())
    except Exception:
        return "slot machines: pool unreadable"
    n = 0
    for path in _load_unlocks().get("slot_machine", []):
        ours = _find("ItemPoolDefinition", path)
        if ours is None or path in have:
            continue
        # BL2's BalancedInventoryData is ItmPoolDefinition / InvBalanceDefinition / Probability /
        # bDropOnDeath; ProbabilityDisplayString is TPS's, and passing it made both calls raise, so the
        # five skins never reached the slot machine (TypeError in the log, 2026-09-25)
        try:
            prob = unrealsdk.make_struct("AttributeInitializationData", BaseValueConstant=1.0, BaseValueScaleConstant=1.0)
            pool.BalancedItems.emplace_struct(ItmPoolDefinition=ours, InvBalanceDefinition=None, Probability=prob, bDropOnDeath=True)
        except Exception:
            pool.BalancedItems.emplace_struct(ItmPoolDefinition=ours, InvBalanceDefinition=None, bDropOnDeath=True)
            last = pool.BalancedItems[len(pool.BalancedItems) - 1]
            last.Probability.BaseValueConstant = 1.0
            last.Probability.BaseValueScaleConstant = 1.0
        have.add(path)
        n += 1
    try:
        probs = [float(x.Probability.BaseValueConstant) for x in pool.BalancedItems]
    except Exception:
        probs = "?"
    return f"slot machines: {n} of {len(_load_unlocks().get('slot_machine', []))} added ({len(have)} entries now, weights {probs})"


def slot_machine_patched() -> bool:
    pool = _find("ItemPoolDefinition", SLOT_POOL)
    if pool is None:
        return True
    try:
        have = {x.ItmPoolDefinition._path_name() for x in pool.BalancedItems if x.ItmPoolDefinition is not None}
    except Exception:
        return False
    return all(path in have for path in _load_unlocks().get("slot_machine", []))


def give(pc: UObject, leaf: str, level: int = 1) -> str:
    """Spawn the unlock item of one customization in front of the player (testing the pickup, the
    card, the use and the save encoding); `doppelcustom give pool <PoolLeaf>` rolls a BL2 reward
    pool the way a boss would, through the class id's keys."""
    from . import classmods
    u = _load_unlocks()
    try:
        kernel = unrealsdk.find_class("ItemPool").ClassDefaultObject
    except Exception:
        return "no ItemPool kernel"
    if leaf.startswith("pool:"):
        pool = keyed_pool(leaf[5:])
        if pool is None:
            return f"no reward pool {leaf[5:]} resident (doppelcustom pools lists them)"
        ret = kernel.SpawnBalancedInventoryFromPool(Definition=pool, GameStage=level, AwesomeLevel=0, ContextSource=pc.Pawn, SpawnedInventory=[], OuterPoolChance=1.0, GameStageVarianceFormula=None, bInventoryMayDropOnDeath=True)
        ok, spawned = ret if isinstance(ret, tuple) else (ret, [])
        return f"pool {pool.Name} -> {ok} " + classmods._drop_and_describe(pc, spawned, None)
    path = u.get("balances", {}).get(leaf)
    bal = _find("InventoryBalanceDefinition", path) if path else None
    if bal is None:
        return f"{leaf}: no unlock item (default-unlocked or not built)" if leaf in u.get("default_unlocked", []) or not path else f"{leaf}: balance not resident"
    ret = kernel.SpawnBalancedInventoryFromInventoryBalanceDefinition(InvBalanceDefinition=bal, Quantity=1, GameStage=level, AwesomeLevel=0, ContextSource=pc.Pawn, SpawnedInventory=[])
    ok, spawned = ret if isinstance(ret, tuple) else (ret, [])
    return f"{leaf} -> {ok} " + classmods._drop_and_describe(pc, spawned, None)


def keyed_pools() -> list:
    """Every resident KeyedItemPoolDefinition (BL2's main-game Rewards.* plus each installed DLC's),
    as (path, key)."""
    out = []
    try:
        for x in unrealsdk.find_all("KeyedItemPoolDefinition"):
            if x.Name.startswith("Default__"):
                continue
            try:
                out.append((x._path_name(), int(x.Key)))
            except Exception:
                continue
    except Exception:
        pass
    return sorted(out, key=lambda t: t[1])


def keyed_pool(name: str):
    """A reward pool by leaf ('Head2', 'AlliumXmasHeads'), by full path, or a plain pool path."""
    for cls in ("KeyedItemPoolDefinition", "ItemPoolDefinition"):
        obj = _find(cls, name) if "." in name else _find(cls, "GD_CustomItemPools_MainGame.Rewards." + name)
        if obj is not None:
            return obj
    for path, _ in keyed_pools():
        if path.split(".")[-1].lower() == name.lower():
            return _find("KeyedItemPoolDefinition", path)
    return None


def pools_report() -> str:
    """Which reward keys are live in this session and what Jack rolls for each."""
    u = _load_unlocks()
    mine = {}
    for leaf, e in u.get("pools", {}).items():
        mine.setdefault(int(e["key"]), []).append(leaf)
    lines = []
    for path, key in keyed_pools():
        leaves = mine.get(key)
        lines.append(f"{path.split('.')[-1]} [{key}]" + (": " + ", ".join(leaves) if leaves else ": -"))
    return f"{len(lines)} reward pools resident; " + " | ".join(lines)


def unlocks_status() -> str:
    u = _load_unlocks()
    cid = _class_id()
    lines = [f"table: {len(u.get('pools', {}))} keyed, {len(u.get('slot_machine', []))} slot-machine, {len(u.get('default_unlocked', []))} default-unlocked"]
    try:
        lines.append(f"class id entries: {len(cid.CharacterCustomizations) if cid is not None else 'no class id'}; bound={unlocks_bound()}")
    except Exception:
        lines.append("class id entries unreadable")
    entries, missing = _entries()
    lines.append(f"pools resident: {len(entries)}, missing {missing[:6]}")
    lines.append(f"libraries joined: {item_libraries_joined()}; slot machine: {'no pool here' if _find('ItemPoolDefinition', SLOT_POOL) is None else slot_machine_patched()}")
    return "; ".join(lines)


_defaults_unlocked = False


def ensure_defaults_unlocked(pc: UObject) -> None:
    """Jack's default head/skin, and everything TPS shipped unlocked with the pack (no drop in either
    game: customs_unlocks.json "default_unlocked"), unlocked for this profile (once per session; BL2
    does not treat a runtime definition at profile index 0 as unlocked, 2026-09-16)."""
    global _defaults_unlocked
    if _defaults_unlocked or pc is None:
        return
    m = _manager()
    if m is None:
        return
    n = 0
    paths = [f"{DEFAULTS_PACKAGE}.{DEF_GROUP}.{leaf}" for leaf in ("Head_Default", "Skin_Default")]
    paths += [f"{DEF_PACKAGE}.{DEF_GROUP}.{leaf}" for leaf in _load_unlocks().get("default_unlocked", [])]
    for path in paths:
        leaf = path.split(".")[-1]
        d = _find("CustomizationDefinition", path)
        if d is None:
            return
        try:
            r = m.IsCustomizationUnlocked(Definition=d, Controller=pc, IsNew=0)
            if isinstance(r, tuple):          # (ReturnValue, IsNew): the out param rides along
                r = r[0]
            if not r:
                m.SetCustomizationLocked(Definition=d, Controller=pc, bLocked=False)
                n += 1
        except Exception:
            _log(f"unlocking {leaf} failed: " + traceback.format_exc().splitlines()[-1])
            return
    _defaults_unlocked = True
    if n:
        try:
            pc.WriteCustomizationUnlocksToProfile()
        except Exception:
            pass
        _log(f"defaults unlocked ({n} of {len(paths)} were locked)")


# --- the "unlock all cosmetics" mod setting (MODS menu, 2026-09-17) ---------------------------------
# On: every head and skin of Jack's is unlocked for the profile, re-applied each session (a newly
# added one included). Off: nothing is re-locked (earned and unlocked look the same to us);
# `doppelcustom lockall` resets a profile to the defaults on request.
_unlock_all_option = None
_unlock_all_applied = False


def make_option():
    """The BoolOption for build_mod(options=...)."""
    global _unlock_all_option
    from mods_base import BoolOption

    def changed(option, value):
        global _unlock_all_applied
        _unlock_all_applied = False
        if value:
            try:
                from mods_base import get_pc
                pc = get_pc()
                if pc is not None and _manager() is not None and _made:
                    _log("unlock all cosmetics: " + unlock_all(pc))
                    _unlock_all_applied = True
            except Exception:
                _log("unlock all cosmetics failed: " + traceback.format_exc().splitlines()[-1])
        else:
            _log("unlock all cosmetics: off (what is unlocked stays; doppelcustom lockall resets a profile)")

    _unlock_all_option = BoolOption(
        "Unlock all cosmetics", False, "On", "Off",
        description="All of Jack's heads and skins without finding them. Off keeps what you have.",
        **diag.on_change(changed))
    return _unlock_all_option


def ensure_unlock_all(pc: UObject) -> None:
    """Once per session when the setting is on: everything unlocked (from the same tick as the defaults)."""
    global _unlock_all_applied
    if _unlock_all_applied or _unlock_all_option is None or not _unlock_all_option.value or pc is None:
        return
    if _manager() is None or not _made:
        return
    _unlock_all_applied = True
    _log("unlock all cosmetics (setting on): " + unlock_all(pc))


def unlock_all(pc: UObject) -> str:
    """Every one of ours unlocked for this profile (testing / until the unlock items exist)."""
    m = _manager()
    n = 0
    for leaf, path in _made.items():
        d = _find("CustomizationDefinition", path)
        if d is None:
            continue
        try:
            m.SetCustomizationLocked(Definition=d, Controller=pc, bLocked=False)
            n += 1
        except Exception:
            return f"unlock failed at {leaf}: " + traceback.format_exc().splitlines()[-1]
    try:
        pc.WriteCustomizationUnlocksToProfile()
    except Exception:
        pass
    return f"{n} customizations unlocked"


def lock_all(pc: UObject) -> str:
    """Testing: every one of ours locked again except the defaults and the pack bonuses (so a profile
    that ran unlockall can show the default set and take the unlock items)."""
    m = _manager()
    keep = {"Head_Default", "Skin_Default"} | set(_load_unlocks().get("default_unlocked", []))
    n = 0
    for leaf, path in _made.items():
        if leaf in keep:
            continue
        d = _find("CustomizationDefinition", path)
        if d is None:
            continue
        try:
            m.SetCustomizationLocked(Definition=d, Controller=pc, bLocked=True)
            n += 1
        except Exception:
            return f"lock failed at {leaf}: " + traceback.format_exc().splitlines()[-1]
    try:
        pc.WriteCustomizationUnlocksToProfile()
    except Exception:
        pass
    return f"{n} customizations locked ({len(keep)} kept)"


def status(pc: UObject) -> str:
    lines = []
    d = _find("PlayerClassDefinition", CLASS_DEF_PATH)
    try:
        lines.append(f"EligibleUsage: {[u.Name for u in d.EligibleUsage] if d is not None else None}")
    except Exception as e:
        lines.append(f"EligibleUsage unreadable: {e}")
    m = _manager()
    if m is None:
        lines.append("no customization manager")
    else:
        try:
            allc = list(m.AllCustomizations)
            by_usage: dict = {}
            for c in allc:
                try:
                    for u in c.UsageFlags:
                        by_usage[u.Name] = by_usage.get(u.Name, 0) + 1
                except Exception:
                    pass
            lines.append(f"manager {m.Name}: {len(allc)} customizations; by usage {by_usage}")
        except Exception as e:
            lines.append(f"AllCustomizations unreadable: {e}")
        for leaf, path in _made.items():
            c = _find("CustomizationDefinition", path)
            if c is None:
                lines.append(f"  {leaf}: gone")
                continue
            try:
                r = m.IsCustomizationUnlocked(Definition=c, Controller=pc, IsNew=0)
                lines.append(f"  {leaf}: unlocked={r[0] if isinstance(r, tuple) else r} ({path})")
            except Exception as e:
                lines.append(f"  {leaf}: IsCustomizationUnlocked failed: {e}")
    try:
        pawn = pc.Pawn
        h, s = pawn.HeadCustomizationData, pawn.SkinCustomizationData
        lines.append(f"pawn head data {h._path_name() if h is not None else None}, skin data {s._path_name() if s is not None else None}")
    except Exception as e:
        lines.append(f"pawn customization data unreadable: {e}")
    try:
        lines.append(f"CustomizationUnlocks on the controller: {len(pc.CustomizationUnlocks)} entries; apply allowed={ALLOW_APPLY}")
    except Exception:
        pass
    return chr(10).join(lines)


def probe_load(x: str) -> str:
    """`doppelcustom load <X>`: load CD_Doppelganger_Head_<X> through the SDK and read its objects
    (survives = the file parses; the mesh's numbers are printed for a sanity check)."""
    import os
    name = f"CD_Mechro_Head_{x}" if x.startswith("Mechro") else f"CD_Doppelganger_Head_{x}"   # a Mechro name = the control test on Gaige's own file
    out = []
    pkg = None
    for attempt in (name, name + "_SF", os.path.join(TULIP_CONTENT, name + "_SF.upk")):
        try:
            pkg = unrealsdk.load_package(attempt)
        except Exception as e:
            pkg = None
            out.append(f"load_package({attempt}) raised {str(e)[:120]}")
            continue
        out.append(f"load_package({attempt}) -> {pkg}")
        if pkg is not None:
            break
    if pkg is None:
        return chr(10).join(out)
    data = _find("CustomizationData_Head", f"{name}.{x}")
    out.append(f"data object {data._path_name() if data is not None else None}")
    mesh = data.HeadMesh if data is not None else None
    if mesh is not None:
        try:
            b = mesh.Bounds
            out.append(f"mesh {mesh._path_name()}: bounds origin ({b.Origin.X:.1f}, {b.Origin.Y:.1f}, {b.Origin.Z:.1f}) radius {b.SphereRadius:.1f}; "
                       f"{len(mesh.RefSkeleton)} bones; LODInfo {len(mesh.LODInfo)}; materials {[m._path_name() if m is not None else None for m in mesh.Materials]}")
        except Exception:
            out.append("mesh fields unreadable: " + traceback.format_exc().splitlines()[-1])
        try:
            for m in mesh.Materials:
                if m is None:
                    continue
                for tp in m.TextureParameterValues:
                    t = tp.ParameterValue
                    out.append(f"  {tp.ParameterName}: {t._path_name() if t is not None else None} {t.SizeX if t is not None else ''}x{t.SizeY if t is not None else ''} tfc={t.TextureFileCacheName if t is not None else ''}")
        except Exception:
            out.append("material fields unreadable: " + traceback.format_exc().splitlines()[-1])
    return chr(10).join(out)


def probe_apply(pc: UObject, leaf: str) -> str:
    """`doppelcustom apply <Leaf>`: the gameplay path (PRI.InitiateCustomizationRequest) for one of
    our definitions, without the Quick Change preview in between."""
    path = _made.get(leaf) or f"{DEF_PACKAGE}.{DEF_GROUP}.{leaf}"
    d = _find("CustomizationDefinition", path)
    if d is None:
        return f"{path}: not found"
    try:
        pc.PlayerReplicationInfo.InitiateCustomizationRequest(NewCustomization=d)
        return f"requested {d.Name} on {pc.PlayerReplicationInfo.Name}"
    except Exception:
        return "request failed: " + traceback.format_exc().splitlines()[-1]


def probe_headmesh(pc: UObject, x: str) -> str:
    """`doppelcustom headmesh <X>`: put the head mesh straight on the pawn's HeadMesh component
    (no customization system involved); a render test of the copied mesh."""
    mesh = _find("SkeletalMesh", f"CD_Heads_Mechro_Tulip.Skel_{x}" if x.startswith("Mechro") else f"CD_Heads_Doppel_Quince.Skel_{x}")
    if mesh is None:
        return f"Skel_{x} not loaded (doppelcustom load {x} first)"
    pawn = pc.Pawn
    try:
        before = pawn.HeadMesh.SkeletalMesh
        pawn.HeadMesh.SetSkeletalMesh(mesh)
        return f"HeadMesh {before._path_name() if before is not None else None} -> {mesh._path_name()}"
    except Exception:
        return "SetSkeletalMesh failed: " + traceback.format_exc().splitlines()[-1]


def probe_emissive(pc: UObject, values=None, masks=None) -> str:
    """`doppelcustom emissive [r g b]`: the live head's material instances (the pawn's HeadMesh and
    the menu stand-in's) and their p_EmissiveColor; with values, set it on all of them (a render test:
    TPS's Juicy / Dark Machinations / The Monster skins carry NEGATIVE emissive colours the BL2
    master shader does not light, 2026-09-17)."""
    from . import characterslot
    comps = []
    pawn = characterslot.character_pawn(pc)
    if pawn is not None and pawn.HeadMesh is not None:
        comps.append(("pawn", pawn.HeadMesh))
    try:
        for si in unrealsdk.find_all("PlayerStandIn"):
            try:
                if si.Name.startswith("Default__"):
                    continue
                for attr in ("PlayerHeadMeshComp", "HeadMeshComp", "PlayerMeshComp"):
                    comp = getattr(si, attr, None)
                    if comp is not None:
                        comps.append((f"{si.Name}.{attr}", comp))
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass
    lines = []
    targets = []
    for who, comp in comps:
        try:
            mats = list(comp.Materials) or []
            if not mats:
                mats = [comp.GetMaterial(0)]
        except Exception:  # noqa: BLE001
            mats = []
        targets += [(who, k, m) for k, m in enumerate(mats) if m is not None]
    # the skins' own head instances too: the live one is a copy the game remakes on every change, so a
    # value set only there is gone at the next re-apply; on the asset it survives the re-apply
    for m in unrealsdk.find_all("MaterialInstanceConstant"):
        try:
            path = m._path_name()
            if "CD_Skins_Doppel" in path and m.Name.endswith("_Head"):
                targets.append(("asset", 0, m))
        except Exception:  # noqa: BLE001
            continue
    for who, k, m in targets:
        if True:
            try:
                r = m.GetVectorParameterValue(ParameterName="p_EmissiveColor", OutValue=unrealsdk.make_struct("LinearColor", R=0, G=0, B=0, A=0))
                cur = r[1] if isinstance(r, tuple) else None
                cur_txt = f"({cur.R:.2f},{cur.G:.2f},{cur.B:.2f})" if cur is not None else "?"
            except Exception:  # noqa: BLE001
                cur_txt = "unreadable"
            if values is not None:
                try:
                    m.SetVectorParameterValue(ParameterName="p_EmissiveColor", Value=unrealsdk.make_struct("LinearColor", R=values[0], G=values[1], B=values[2], A=1.0))
                    cur_txt += f" -> {values}"
                except Exception:  # noqa: BLE001
                    cur_txt += " (set failed: " + traceback.format_exc().splitlines()[-1] + ")"
            if masks is not None:
                try:
                    tex = next((t for t in unrealsdk.find_all("Texture2D") if t.Name == masks), None)
                    if tex is None:
                        cur_txt += f" (texture {masks} not resident)"
                    else:
                        m.SetTextureParameterValue(ParameterName="p_Masks", Value=tex)
                        cur_txt += f" p_Masks -> {tex._path_name()}"
                except Exception:  # noqa: BLE001
                    cur_txt += " (masks failed: " + traceback.format_exc().splitlines()[-1] + ")"
            lines.append(f"{who} material[{k}] {m._path_name()} ({m.Class.Name}) p_EmissiveColor {cur_txt}")
    return chr(10).join(lines) if lines else "no head material found"



def list_definitions() -> str:
    """Every resident customization definition of ours: path, name, type, usage, and how many times
    it sits in each live manager's lists. Written for the doubled "Jack" head entry (2026-09-25)."""
    from collections import Counter
    ours = []
    for d in unrealsdk.find_all("CustomizationDefinition"):
        try:
            if d.Name.startswith("Default__"):
                continue
            path = d._path_name()
            if "Doppelganger" not in path and not str(d.PackageName).startswith("CD_Doppelganger_"):
                continue
            ours.append(d)
        except Exception:  # noqa: BLE001
            continue
    counts: Counter = Counter()
    managers = 0
    for mgr in unrealsdk.find_all("WillowCustomizationManager"):
        managers += 1
        for field in ("HeadCustomizations", "SkinCustomizations", "AllCustomizations", "Customizations"):
            try:
                for c in getattr(mgr, field):
                    if c is not None:
                        counts[(field, c._path_name())] += 1
            except Exception:  # noqa: BLE001
                continue
    lines = [f"{len(ours)} definition(s) of ours resident; {managers} manager(s)"]
    for d in sorted(ours, key=lambda x: x._path_name()):
        path = d._path_name()
        bits = []
        for attr in ("CustomizationName", "CustomizationUsageName", "PackageName"):
            try:
                bits.append(f"{attr.replace('Customization', '')}={getattr(d, attr)!r}")
            except Exception:  # noqa: BLE001
                pass
        try:
            t = d.CustomizationType
            bits.append(f"type={t._path_name().split('.')[-1] if t is not None else None}")
        except Exception:  # noqa: BLE001
            pass
        seen = {f: n for (f, p2), n in counts.items() if p2 == path}
        lines.append(f"  {path}  " + " ".join(bits) + (f"  in lists: {seen}" if seen else "  in lists: none"))
    return chr(10).join(lines)


def _command(line: str, cmd_len: int) -> None:
    global ALLOW_APPLY
    parts = line[cmd_len:].split()
    out = unrealsdk.logging.info
    try:
        from mods_base import get_pc
        pc = get_pc()
        if not parts or parts[0] == "status":
            out(f"{TAG} " + status(pc))
        elif parts[0] == "allow":
            ALLOW_APPLY = parts[1] != "0" if len(parts) > 1 else True
            out(f"{TAG} apply allowed={ALLOW_APPLY}")
        elif parts[0] == "usage":
            out(f"{TAG} {set_eligible_usage()}")
        elif parts[0] == "list":
            for l in list_definitions().splitlines():
                out(f"{TAG} {l}")
        elif parts[0] == "register":
            out(f"{TAG} {register()}")
        elif parts[0] == "load":
            out(f"{TAG} {probe_load(parts[1])}")
        elif parts[0] == "apply":
            out(f"{TAG} {probe_apply(pc, parts[1])}")
        elif parts[0] == "headmesh":
            out(f"{TAG} {probe_headmesh(pc, parts[1])}")
        elif parts[0] == "unlockall":
            out(f"{TAG} {unlock_all(pc)}")
        elif parts[0] == "lockall":
            out(f"{TAG} {lock_all(pc)}")
        elif parts[0] == "unlocks":
            out(f"{TAG} {unlocks_status()}")
        elif parts[0] == "pools":
            out(f"{TAG} {pools_report()}")
        elif parts[0] == "bind":
            out(f"{TAG} {bind_unlocks()}; {join_item_libraries()}; {patch_slot_machine()}")
        elif parts[0] == "give":
            out(f"{TAG} {give(pc, parts[1], int(parts[2]) if len(parts) > 2 else 1)}")
        elif parts[0] == "emissive":
            # doppelcustom emissive [r g b] [masks <TextureLeaf>]: the head materials' emissive colour, and
            # optionally another mask texture (which channel BL2's master reads the glow from)
            vals = [float(x) for x in parts[1:4]] if len(parts) >= 4 and parts[1] != "masks" else None
            masks = parts[parts.index("masks") + 1] if "masks" in parts and parts.index("masks") + 1 < len(parts) else None
            out(f"{TAG} {probe_emissive(pc, vals, masks)}")
        else:
            out(f"{TAG} doppelcustom status | unlocks | pools | bind | give <Leaf|pool:<RewardLeaf>> [level] | register | unlockall | lockall | load <X> | headmesh <X> | apply <Leaf> | allow [0|1] | usage")
    except Exception:
        unrealsdk.logging.error(f"{TAG} doppelcustom failed:" + chr(10) + traceback.format_exc())


add_command("doppelcustom", _command)


# --- the Quick Change station ------------------------------------------------------------------
#
# Jack's default head kept appearing in Gaige's station however his definitions were tagged (user,
# 2026-09-23, four screenshots). Tagging was never going to be enough: the station's list is built
# by CustomizationGFxMovie.CacheCustomizations, which asks
# CustomizationDefinition.GetAvailableAndUnauthorizedCustomizationsForPlayer - and that one is
# native (110 bytes in WillowGame, parameter declarations and nothing else). Whatever it decides
# about UsageFlags, EligibleUsage and the always-unlocked GD_DefaultCustoms_* groups it decides in
# C++, so re-tagging the definitions and pruning WillowCustomizationManager.AllCustomizations both
# left the head exactly where it was.
#
# CacheCustomizations is script, though, and it parks the answer on the movie in six arrays before
# the screen reads them. Taking Jack's entries out there is the first point in the chain we can
# actually reach.
# The Quick Change station once had a POST hook on CustomizationGFxMovie:CacheCustomizations that
# removed Jack's entries from the movie's cached arrays while another character was at the station.
# It crashed the NEXT character load: Gaige at a station, save-quit, load Jack -> fatal in load,
# every time, and never with the hook off (bisected 2026-09-25; the movie object is reused across
# characters and the engine still held the arrays it had just been handed). It was also unnecessary:
# with the hook off Jack's head still stays out of Gaige's list, the usage tag does that. Do not
# put it back; if his entries ever show for another character again, gate the DEFINITIONS before
# the cache is built (a PRE hook), never edit the cache after.
ALL_HOOKS = ()


