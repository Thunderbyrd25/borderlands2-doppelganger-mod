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
import traceback

import unrealsdk
from unrealsdk import construct_object
from unrealsdk.commands import add_command
from unrealsdk.unreal import UObject

from .dlcbundle import TULIP_CONTENT_DIR as TULIP_CONTENT      # the packages' folder, derived from this file's location

TAG = "[Doppelganger] customs:"
USAGE_CLASS = "CustomizationUsage_ExtraPlayerC"
USAGE_NAME = "Doppelganger"          # CustomizationUsageName: the item card's "<Name> Head Customization"
CLASS_DEF_PATH = "GD_Doppelganger_Package.Doppelganger"       # characterslot's runtime PlayerClassDefinition
PACKAGE_NAME = "GD_Doppelganger_Package"
JACK_PROFILE_INDEX = 900
ALLOW_APPLY = False          # characterslot._block_customization_for_doppelganger stands aside when True

_made: dict = {}             # leaf -> path of the definitions constructed this session


def _log(msg: str) -> None:
    unrealsdk.logging.info(f"{TAG} {msg}")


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


def set_eligible_usage() -> str:
    d = _find("PlayerClassDefinition", CLASS_DEF_PATH)
    if d is None:
        return "class definition not built yet"
    usage = unrealsdk.find_class(USAGE_CLASS)
    d.EligibleUsage = [usage]
    # the usage class's display name is what the item card prints ("<Name> Head Customization");
    # BL2 localises it per class in WillowGame.int, and an unused slot inherits "Universal". The
    # installer ships an overlay the way Krieg's DLC does; this covers a session where it did not load
    name = ""
    try:
        cdo = usage.ClassDefaultObject
        name = str(cdo.CustomizationUsageName)
        if name != USAGE_NAME:
            cdo.CustomizationUsageName = USAGE_NAME
            name = f"{name!r} -> {USAGE_NAME!r}"
    except Exception:
        name = "unreadable"
    return f"EligibleUsage of {d.Name} -> [{USAGE_CLASS}] (usage name {name})"


DEF_PACKAGE = "GD_AllCustoms_Doppelganger"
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
    return _table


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


def register() -> str:
    """Jack's usage on his class definition, the definitions package loaded and every definition of
    the table rooted and in the manager's list. Idempotent; called after the slot registration and
    from the class mods' 10 s check."""
    global _registered_count, ALLOW_APPLY
    notes = [set_eligible_usage(), register_on_demand_names()]
    how = _load_defs_package()
    notes.append(f"definitions package {how}")
    m = _manager()
    if m is None:
        return "; ".join(notes) + "; no customization manager yet"
    present = _paths_in(m)
    added = missing = 0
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
        _made[row["leaf"]] = path
        if path not in present:
            try:
                m.AllCustomizations.append(d)
                added += 1
            except Exception:
                notes.append("append failed: " + traceback.format_exc().splitlines()[-1])
                break
    _registered_count = len(_made)
    ALLOW_APPLY = bool(_made)
    notes.append(f"{len(_load_table())} definitions ({added} added to the manager, {missing} missing)")
    for step in (seed_default_profile, bind_unlocks, join_item_libraries, patch_slot_machine):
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
HEAD_SLOT, SKIN_SLOT = 0, 4        # PlayerSaveGame.AppliedCustomizations[5], indexed by CustomizationType.PRICustomizationIndex


def _default_defs():
    return (_find("CustomizationDefinition", f"{DEFAULTS_PACKAGE}.{DEF_GROUP}.Head_Default"),
            _find("CustomizationDefinition", f"{DEFAULTS_PACKAGE}.{DEF_GROUP}.Skin_Default"))


def _missing_defaults(save: UObject, head: UObject, skin: UObject) -> list:
    """Which of the two defaults a save's applied slots lack."""
    slots = save.AppliedCustomizations
    out = []
    if slots[HEAD_SLOT] is None or slots[HEAD_SLOT].Name != head.Name:
        out.append(head)
    if slots[SKIN_SLOT] is None or slots[SKIN_SLOT].Name != skin.Name:
        out.append(skin)
    return out


def _set_applied_defaults(save: UObject, head: UObject, skin: UObject) -> None:
    """AppliedCustomizations is a fixed array: the SDK reads it as a tuple and only takes a whole
    sequence back (writing one slot raised TypeError, 2026-09-17)."""
    slots = list(save.AppliedCustomizations)
    slots[HEAD_SLOT] = head
    slots[SKIN_SLOT] = skin
    save.AppliedCustomizations = tuple(slots)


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
        if not _missing_defaults(save, head, skin):
            return "profile: defaults already set"
        _set_applied_defaults(save, head, skin)
        return "profile: default head and skin set"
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
        _set_applied_defaults(save, head, skin)
        for d in need:
            pri.InitiateCustomizationRequest(NewCustomization=d)
        _log(f"{standin.Name} had no {'/'.join(d.Name for d in need)}: defaults set and requested")
    except Exception:
        _standin_defaults_done.add(standin.Name)
        _log("stand-in defaults: " + traceback.format_exc().splitlines()[-1][:120])


def forget_standin(name: str) -> None:
    _standin_defaults_done.discard(name)


_pawn_defaults_done: set = set()


def ensure_pawn_customized(pawn: UObject) -> None:
    """A Jack pawn with no head or skin data (a character created before the profile carried the
    defaults) asks for them through its PRI, which also records them in the save."""
    if pawn is None or pawn.Name in _pawn_defaults_done:
        return
    try:
        pri = pawn.PlayerReplicationInfo
        if pri is None:
            return
        head, skin = _default_defs()
        need = []
        if pawn.HeadCustomizationData is None and head is not None:
            need.append(head)
        if pawn.SkinCustomizationData is None and skin is not None:
            need.append(skin)
        _pawn_defaults_done.add(pawn.Name)
        for d in need:
            pri.InitiateCustomizationRequest(NewCustomization=d)
        if need:
            _log(f"{pawn.Name} had no {'/'.join(d.Name for d in need)}: defaults requested")
    except Exception:
        _pawn_defaults_done.add(pawn.Name)
        _log("pawn defaults: " + traceback.format_exc().splitlines()[-1][:120])


def registered() -> bool:
    """Are our definitions still in the manager's list, the reward keys on the class id, the items
    in the SKU 0 libraries and the slot machines patched? (the 10 s check, Jack's tick only)"""
    m = _manager()
    if m is None or not _made:
        return False
    present = _paths_in(m)
    if not all(path in present for path in _made.values()):
        return False
    return unlocks_bound() and item_libraries_joined() and slot_machine_patched()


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
    return f"unlocks: {len(entries)} reward keys bound to {cid.Name}" + (f" ({len(missing)} pools missing: {missing[:4]})" if missing else "")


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
    how = classmods.join_sublibraries(subs)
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
        try:
            prob = unrealsdk.make_struct("AttributeInitializationData", BaseValueConstant=1.0, BaseValueScaleConstant=1.0)
            pool.BalancedItems.emplace_struct(ItmPoolDefinition=ours, InvBalanceDefinition=None, Probability=prob, ProbabilityDisplayString="100.00%", bDropOnDeath=True)
        except Exception:
            pool.BalancedItems.emplace_struct(ItmPoolDefinition=ours, InvBalanceDefinition=None, ProbabilityDisplayString="100.00%", bDropOnDeath=True)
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
        description="Every one of Jack's heads and skins available without finding them. Off leaves what is unlocked as it is.",
        on_change_anytime=changed)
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
