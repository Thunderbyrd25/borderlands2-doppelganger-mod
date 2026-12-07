"""
Jack's class mods (v70+): TPS's twelve Doppelganger COMs wired into BL2's item systems.

What the package carries (v72/v73: copied from Quince_Startup_SF with GD_Cork_* -> GD_* remapped; TPS's
Eridian Vanquisher is BL2's Slayer Of Terramorphous and Celestial Doppelganger is Legendary Doppelganger):
the ClassModDefinitions with their graphs and prefixes, the seven balances + part lists, the six rarity
pools, the pocket-watch item mesh/materials, the COM-only attributes and skill-grade modifiers, and the
attribute presentations for the card. What BL2 needs at runtime, done here at the menu's DLC refresh
and re-checked from Jack's player tick:

1. RequiredPlayerClass / PlayerClassId on the definitions and balances -> our runtime
   PlayerClassIdentifierDefinition (TPS's GD_QuincePackageDef.PlayerClassId.Doppel came in NULL).
2. The class's COM pools: BL2 does not weight per-class sub-pools; the generic
   Pool_ClassMod_0x pools in GD_Globals are empty placeholders and the game substitutes each
   present player class's own pools from PlayerClassIdentifierDefinition.CommonClassMods ...
   SlayerOfTerramorphousClassMods (measured on Gaige's Tulip package, 2026-09-15).
3. Materials: TPS's pocket-watch instances carry a static shader permutation no BL2 cache holds
   (flat colours); each definition gets an instance of BL2's own class-mod master instead.
4. Asset libraries, so the vanilla save can encode the items. The DLC way (a
   DownloadableAssetLibraryDefinition under our package id + a DownloadableItemSetDefinition on the
   balances) encodes fine but makes every COM DLC content, and the native licence check; which no
   compat-installed folder passes; then refuses it ("Requires Doppelganger", and the item is dropped
   from the save; measured 2026-09-15 with `doppelcom probe`). So the assets join the MAIN GAME's
   libraries instead: one PackageAssetSublibrary per type (ItemDefinition, ItemPartDefinition,
   InventoryBalanceDefinition) appended to the base game's PackageAssetLibrary of that type (SKU 0),
   where the encoder finds them at a sublibrary index past the cooked ones.
5. The card's "+N Skill" lines: BL2 resolves a skill-grade attribute through the global
   GD_AttributePresentation._AttributeList lists; TPS shipped Jack's in its item set's override lists.
   Ours are appended to BL2's global lists.

`doppelcom` console: status | setup | probe (the native usability gates) | encode <leaf> [revision]
(save-packing round trip) | give <common|uncommon|rare|veryrare|legendary|slayer|lobelia|economist|antagonist|protagonist|aster|projection|all> [level].
"""

import copy
import time
import traceback

import unrealsdk
from . import diag
from unrealsdk import construct_object
from unrealsdk.commands import add_command
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct
from mods_base import hook

TAG = "[Doppelganger]"
PACKAGE_ID = 26                      # DLC/Doppelganger/Compat/Config/WillowDlc.ini
CLASS_ID_PATH = "GD_Doppelganger_Package.PlayerClassId_Doppelganger"       # characterslot's runtime objects
PACKAGE_DEF_PATH = "GD_Doppelganger_Package.PackageDef_Doppelganger"
COM_GROUP = "GD_Quince_ClassMods.A_Item_Doppelganger"
COMS = ("Antagonist", "BestMan", "CEO", "Economist", "Entrepreneur", "Hero", "Paragon", "Protagonist", "RoleModel", "VIP",
        "Z_LegendaryDoppelganger", "Z_SlayerOfTerramorphous",
        # v74: the BL2-slot extras; Tubby legendaries (Lobelia) and the Tina-DLC alignment COM (Aster)
        "Z_LegendaryEconomist", "Z_LegendaryAntagonist", "Z_LegendaryProtagonist",
        "Conjurer", "Conjurer_LN", "Conjurer_CN", "Conjurer_LG", "Conjurer_CG", "Conjurer_NG", "Conjurer_LE", "Conjurer_CE", "Conjurer_NE",
        "Projection")          # v76: TPS's Holodome purple (slam damage -> accuracy)
PREFIX_GROUP = "GD_Quince_ClassMods.Prefix_Doppelganger"
BALANCE_GROUP = "GD_Quince_ItemGrades.ClassMods"
BALANCES = ("BalDef_ClassMod_Doppelganger", "BalDef_ClassMod_Doppelganger_01_Common", "BalDef_ClassMod_Doppelganger_02_Uncommon",
            "BalDef_ClassMod_Doppelganger_03_Rare", "BalDef_ClassMod_Doppelganger_04_VeryRare", "BalDef_ClassMod_Doppelganger_05_Legendary",
            "BalDef_ClassMod_Doppelganger_06_SlayerOfTerramorphous", "BalDef_ClassMod_Doppelganger_07_Lobelia", "BalDef_ClassMod_Doppelganger_08_Aster",
            # v75: one balance per Tubby legendary (each carries its own manufacturer through BaseDefinition)
            "BalDef_ClassMod_Doppelganger_07_Lobelia_Economist", "BalDef_ClassMod_Doppelganger_07_Lobelia_Antagonist", "BalDef_ClassMod_Doppelganger_07_Lobelia_Protagonist",
            "BalDef_ClassMod_Doppelganger_Projection", "BalDef_ClassMod_Doppelganger_09_Projection")
POOL_GROUP = "GD_Quince_Itempools.ClassModPools"
ITEM_SET_NAME = "CustomItemSetDef_Doppelganger"          # the DLC item set: built by `doppelcom probe` experiments only
PRESENTATION_LISTS = "GD_Quince_AttributePres._AttributeList"    # TPS's lists (in our package)
MAIN_LISTS = "GD_AttributePresentation._AttributeList"           # BL2's global lists (Startup)
COM_MASTER = "Common_Materials.Items.Master_ClassMod_02"   # BL2's compiled class-mod master; TPS's instances carry a
                                                          # static permutation no BL2 shader cache holds -> flat colours
POOLS = {                            # PlayerClassIdentifierDefinition property -> pool leaf
    "CommonClassMods": "Pool_ClassMod_Doppelganger_01_Common",
    "UncommonClassMods": "Pool_ClassMod_Doppelganger_02_Uncommon",
    "RareClassMods": "Pool_ClassMod_Doppelganger_03_Rare",
    "VeryRareClassMods": "Pool_ClassMod_Doppelganger_04_VeryRare",
    "LegendaryClassMods": "Pool_ClassMod_Doppelganger_05_Legendary",
    "SlayerOfTerramorphousClassMods": "Pool_ClassMod_Doppelganger_06_SlayerOfTerramorphous",
    "LobeliaClassMods": "Pool_ClassMod_Doppelganger_07_Lobelia",          # Tubby legendaries (UVHM pack 2 slot)
    "AsterClassMods": "Pool_ClassMod_Doppelganger_08_Aster",              # Tina DLC alignment COMs
}
# the six library types of a character's asset library set, in Tulip's order
LIBRARY_TYPES = (("WeaponTypes", "WeaponTypeDefinition"), ("WeaponParts", "WeaponPartDefinition"), ("ItemTypes", "ItemDefinition"),
                 ("ItemParts", "ItemPartDefinition"), ("Manufacturer", "ManufacturerDefinition"), ("Balance", "InventoryBalanceDefinition"))

_done = False
_next_try = 0.0


def _log(msg: str) -> None:
    diag.info(f"{TAG} class mods: {msg}")


RF_DEAD = 0x0000200000000000 | 0x0000000200000000 | 0x8000 | 0x10000     # PendingKill | Unreachable | BeginDestroyed | FinishDestroyed


def _live(cls: str):
    """find_all() minus objects the engine has already begun destroying (the previous map's managers
    linger until the next GC; touching their properties is a native crash, 2026-09-15)."""
    out = []
    for obj in unrealsdk.find_all(cls):
        try:
            if obj.Name.startswith("Default__") or int(obj.ObjectFlags) & RF_DEAD:
                continue
        except Exception:
            continue
        out.append(obj)
    return out


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except Exception:
        return None


def _prefix_parts() -> list:
    """Every ItemNamePartDefinition of ours (41 in v70, 53 in v74), found by class since their leaf names
    vary, sorted by path: the save stores a part as its index in this list, so the order must not depend
    on load order or on the package's export order (a rebuild would otherwise re-point saved items)."""
    out = []
    for obj in _live("ItemNamePartDefinition"):
        try:
            path = obj._path_name()
            if path.startswith(PREFIX_GROUP + "."):
                out.append((path, obj))
        except Exception:
            continue
    return [obj for _, obj in sorted(out, key=lambda x: x[0])]


def _asset_path_struct(obj: UObject, package: str):
    """PackageAssetSublibrary.AssetPaths entry: the object's path below `package` (the sublibrary's outer),
    right-aligned in six name slots; Tulip's GD_Tulip_ClassMods.PackageAssetSublibrary_0 lists
    ['None','None','None','None','A_Item_Mechromancer','ClassMod_Mechromancer_Roboteer'], mask 0."""
    parts = obj._path_name().split(".")
    if parts[0] == package:
        parts = parts[1:]
    names = ["None"] * (6 - len(parts)) + parts[-6:]
    return unrealsdk.make_struct("NameBasedObjectPath", PathComponentNames=names, IsSubobjectMask=0)


RF_ROOTSET = 0x4000


def _construct(cls: str, outer, leaf: str):
    """construct_object, reusing the object if an earlier setup already made it (so `doppelcom setup`
    can be re-run without piling up same-named objects); the object is put in the root set so no map
    transition's garbage collection takes it (the DLC manager's slot for our library set came back
    nulled after the first map load, 2026-09-15)."""
    existing = _find(cls, f"{outer._path_name()}.{leaf}" if outer is not None else leaf)
    obj = existing if existing is not None else construct_object(cls, outer, leaf)
    try:
        if not int(obj.ObjectFlags) & RF_ROOTSET:
            obj.ObjectFlags = int(obj.ObjectFlags) | RF_ROOTSET
    except Exception:
        pass
    return obj


def _sublibrary(package: str, leaf: str, lib_type: str, objects: list):
    outer = _find("Package", package) or _find("Package", "Transient")
    sub = _construct("PackageAssetSublibrary", outer, leaf)
    sub.LibraryType = unrealsdk.find_class(lib_type)
    sub.CachedPackageName = package
    try:
        sub.Assets = [o._path_name() for o in objects]      # array<string> (editor-side listing)
    except Exception:
        pass
    try:
        sub.AssetPaths = [_asset_path_struct(o, package) for o in objects]
    except Exception:
        _log("AssetPaths not written (" + traceback.format_exc().splitlines()[-1][:120] + "); Assets alone")
    return sub


def _presentations() -> str:
    """Our attribute presentations appended to BL2's global lists (the item card's lookup for a
    modified attribute); TPS's per-list split is kept: COM stats -> ClassModOverride, skills -> Default."""
    added = 0
    extra = []                    # TPS's class-mod overrides BL2 lacks (Accuracy, Health Regen / sec., Max Accuracy; v76)
    for obj in _live("AttributePresentationDefinition"):
        try:
            if obj._path_name().startswith("GD_Quince_AttributePres.ClassMods_Only."):
                extra.append(obj)
        except Exception:
            continue
    for leaf in ("ClassModOverridePresentationList", "DefaultPresentationList"):
        src = _find("AttributePresentationListDefinition", f"{PRESENTATION_LISTS}.{leaf}")
        dst = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.{leaf}")
        if src is None or dst is None:
            return f"presentation lists missing (ours {src is not None}, BL2 {dst is not None})"
        have = set()
        for x in dst.Attributes:
            try:
                if x is not None:
                    have.add(x._path_name())
            except Exception:
                pass
        for x in list(src.Attributes) + (extra if leaf == "ClassModOverridePresentationList" else []):
            if x is None:
                continue
            try:
                path = x._path_name()
            except Exception:
                continue
            if path not in have:
                dst.Attributes.append(x)
                have.add(path)
                added += 1
    return f"{added} presentations added to BL2's lists"


def _presentations_missing() -> bool:
    """Our first class-mod presentation is gone from BL2's list. The list is a plain array that text mods replace
    whole: UCP 5's patch sets ClassModOverridePresentationList's Attributes outright, and run at the main menu after
    our setup it took every Jack stat line off the item cards (compat review, 2026-10-06)."""
    src = _find("AttributePresentationListDefinition", f"{PRESENTATION_LISTS}.ClassModOverridePresentationList")
    dst = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.ClassModOverridePresentationList")
    if src is None or dst is None or not len(src.Attributes):
        return False
    first = src.Attributes[0]
    return first is not None and not any(x is not None and x == first for x in dst.Attributes)


# Our class-mod presentations follow the icon of their nearest BL2 presentation. UCP 5 and Reborn give 46 of BL2's
# presentations an Icon; a card with any icon line switches to the table layout, where every line also gets a number
# column, so an icon-less line of ours read "+26% Hyperion Accuracy ... +26%" (user, 2026-10-06). Without such a
# mod the BL2 ones have no icon and ours keep none either. Ours -> the BL2 presentation whose icon it takes.
_ICON_TEMPLATE_PREFIX = "GD_AttributePresentation.ClassMods_Only."
ICON_TEMPLATES = {
    "GD_Quince_AttributePres.ClassMods_Only.AttrPresent_MaxHealth": "AttrPresent_HealthMaxValue_Player",
    "GD_Quince_AttributePres.ClassMods_Only.AttrPresent_DigiJackHealth": "AttrPresent_HealthMaxValue_Player",
    "GD_Quince_AttributePres.ClassMods_Only.AttrPresent_HealthPassiveRegenerationRate": "AttrPresent_HealthOnIdleRegenerationRate",
    "GD_Quince_AttributePres.ClassMods_Only.AttrPresent_WeaponSpread": "AttrPresent_AccuracyMinValue",
    "GD_Quince_AttributePres.ClassMods_Only.AttrPresent_AccuracyMaxValue": "AttrPresent_AccuracyMinValue",
    "Transient.AttrPresent_ClassMod_AccuracyMaxValue_Doppel": "AttrPresent_AccuracyMinValue",
    "GD_Quince_AttributePres.ClassMods_Only.AttrPresent_WeaponSwapTimeMultiplier": "AttrPresent_WeaponReloadSpeed",
    "GD_Quince_AttributePres.ClassMods_Only.AttrPresent_InstigatedAllTypesStatusDamage": "AttrPresent_WeaponDamage",
}


_number_orig: dict = {}       # our presentation path -> (bUseCustomNumberPlacement, bDontDisplayNumber) as shipped


def _sync_icons() -> str:
    """The icon, and with an icon BL2's number placement: TPS's presentations carry bUseCustomNumberPlacement, which
    writes the number into the label; on a table-layout card that was the second number even once the icon matched
    (CEO's "-34% Team Accuracy ... -34%", user 2026-10-06). Without an icon they go back to TPS's own placement."""
    changed = []
    for ours_path, leaf in ICON_TEMPLATES.items():
        ours = _find("AttributePresentationDefinition", ours_path)
        tmpl = _find("AttributePresentationDefinition", _ICON_TEMPLATE_PREFIX + leaf)
        if ours is None or tmpl is None:
            continue
        try:
            orig = _number_orig.setdefault(ours_path, (bool(ours.bUseCustomNumberPlacement), bool(ours.bDontDisplayNumber)))
            want = str(tmpl.Icon)
            iconed = want not in ("", "None")
            placement = (False, bool(tmpl.bDontDisplayNumber)) if iconed else orig
            if str(ours.Icon) != want:
                ours.Icon = want
                changed.append(f"{ours_path.split('.')[-1]} -> {want}")
            if (bool(ours.bUseCustomNumberPlacement), bool(ours.bDontDisplayNumber)) != placement:
                ours.bUseCustomNumberPlacement, ours.bDontDisplayNumber = placement
                changed.append(f"{ours_path.split('.')[-1]} number " + ("BL2's" if iconed else "TPS's"))
        except Exception:  # noqa: BLE001
            continue
    return ("card icons: " + ", ".join(changed)) if changed else ""


def pres_report(attrs: list) -> list:
    """Every presentation in BL2's two global lists for these attribute names, in list order (the card takes the
    first that matches), with the fields that decide how a line is drawn."""
    out = []
    want = {a.lower() for a in attrs}
    # what the game itself answers (natives: GlobalsDefinition.GetAttributePresentationForAttribute and the class
    # mod's own GetAttributePresentationOverride), and which list objects the globals name
    try:
        from mods_base import get_pc
        pc = get_pc()
        g = unrealsdk.find_object("GlobalsDefinition", "GD_Globals.General.Globals")
        cm_list, def_list = g.ClassModAttributePresentationOverride, g.DefaultAttributePresentation
        out.append(f"globals: class-mod list {cm_list._path_name() if cm_list else None}, "
                   f"default {def_list._path_name() if def_list else None}")
        com = None
        try:
            for x in unrealsdk.find_all("WillowClassMod", exact=False):
                if not x.Name.startswith("Default__") and x.DefinitionData.ItemDefinition is not None and                         x.DefinitionData.ItemDefinition._path_name().startswith(COM_GROUP) and x.Owner is not None:
                    com = x
                    break
        except Exception:  # noqa: BLE001
            com = None
        for name in attrs:
            attr = None
            for cand in unrealsdk.find_all("AttributeDefinition", exact=False):
                if cand.Name.lower() == name.lower():
                    attr = cand
                    break
            if attr is None:
                out.append(f"  lookup {name}: no such attribute")
                continue
            r1 = g.GetAttributePresentationForAttribute(Attribute=attr, OverrideList=cm_list)
            r2 = g.GetAttributePresentationForAttribute(Attribute=attr, OverrideList=None)
            r3 = com.GetAttributePresentationOverride(Attribute=attr) if com is not None else "no Jack COM held"
            fmt = lambda r: r._path_name() if hasattr(r, "_path_name") else r  # noqa: E731
            out.append(f"  lookup {attr._path_name()}: with class-mod list -> {fmt(r1)}; no override -> {fmt(r2)}; "
                       f"COM {com.Name if com is not None else '-'} override -> {fmt(r3)}")
    except Exception:  # noqa: BLE001
        out.append("lookup failed: " + traceback.format_exc().splitlines()[-1][:160])
    for leaf in ("ClassModOverridePresentationList", "DefaultPresentationList"):
        lst = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.{leaf}")
        if lst is None:
            out.append(f"{leaf}: missing")
            continue
        items = list(lst.Attributes)
        out.append(f"{leaf}: {len(items)} entries")
        for i, x in enumerate(items):
            try:
                a = x.Attribute.Name if x is not None and x.Attribute is not None else None
            except Exception:  # noqa: BLE001
                a = None
            if a is None or str(a).lower() not in want:
                continue
            bits = []
            for f in ("Icon", "Description", "NoConstraintText", "bDontDisplayNumber", "bUseCustomNumberPlacement",
                      "SignStyle", "RoundingMode", "bDisplayPercentAsFloat", "Prefix", "Suffix"):
                try:
                    bits.append(f"{f}={getattr(x, f)!r}")
                except Exception:  # noqa: BLE001
                    pass
            out.append(f"  [{i}] {a}: {x._path_name()} " + " ".join(bits))
    return out


# A console `set` of the whole list (to make the engine take notice) was tried and is gone: a 370-entry array
# came out of the console as 259 - it cut DefaultPresentationList short (2026-10-06). It was also not the cause:
# an item works its stat lines out ONCE, when it is created (WillowItem.UIStatModifierData keeps the presentation),
# so a class mod loaded while UCP's list lacked ours kept BL2's weapon presentation (number in the label) for the
# whole session. The repair therefore has to run before the save's inventory exists: characterslot's
# LaunchSaveGame hook calls presentations_before_launch (text mods have run by then: Text Mod Loader execs at
# FrontendGFxMovie:Start).
def presentations_before_launch() -> str:
    if not _done:
        return "class mods not set up"
    notes = [_sync_icons()]
    if _presentations_missing():
        notes.append("presentations were replaced by another mod; " + _presentations() + "; " + _card_fixes()
                     + "; " + _chronicler_presentations())
    _sync_icons()
    return "; ".join(n for n in notes if n) or "presentations in place"


def _presentations_ensure() -> None:
    """From the full check (once per map and every minute): put the presentations and the card fixes back, and keep
    our card icons in step with BL2's (see ICON_TEMPLATES). Items created from now on get them; the ones loaded with
    the save were fixed by presentations_before_launch."""
    try:
        note = _sync_icons()
        if note:
            unrealsdk.logging.info(f"{TAG} class mods: {note}")
    except Exception:  # noqa: BLE001
        _log("card icon sync failed: " + traceback.format_exc().splitlines()[-1][:160])
    try:
        if not _done or not _presentations_missing():
            return
        note = ("presentations were replaced by another mod; " + _presentations() + "; " + _card_fixes()
                + "; " + _chronicler_presentations())
        unrealsdk.logging.info(f"{TAG} class mods: {note}")
    except Exception:  # noqa: BLE001
        _log("presentations re-add failed: " + traceback.format_exc().splitlines()[-1][:160])



_materials_done = False
_full_check_at = 0.0          # see tick(): the next time the expensive checks run
FULL_CHECK_SECONDS = 60.0


def ensure_materials(why: str = "") -> str:
    """The runtime class-mod materials, built once per session the first time Jack is actually in play:
    a Jack save finishing its load (characterslot), or a remote Jack pawn showing up (remotejack).

    Until 2026-09-24 this ran inside setup(), at DLC refresh, on every machine and in every session.
    With it there, Gaige's body on the character-select cliff rendered black for players without the
    Ultra HD pack; with the pass disabled and nothing else changed, textured. The cause is somewhere in
    SetParent / the parameter binds on 25 instances of BL2's shared Master_ClassMod_02 at that moment
    (copying the cooked TPS instance as a template instead crashes the render thread: it inherits
    bHasStaticPermutationResource with no resource behind it). So the pass now waits for a session
    that needs the materials at all, which a Gaige session never does."""
    global _materials_done
    if _materials_done:
        return "already built"
    defs = [_find("ClassModDefinition", f"{COM_GROUP}.ClassMod_Doppelganger_{leaf}") for leaf in COMS]
    if any(d is None for d in defs):
        return "package objects missing"
    chron = _find("ClassModDefinition", f"{COM_GROUP}.ClassMod_Doppelganger_{CHRONICLER_LEAF}")
    if chron is not None:
        defs.append(chron)
    try:
        note = _runtime_materials(defs)
    except Exception:
        note = "materials failed: " + traceback.format_exc().splitlines()[-1][:160]
    _materials_done = not note.startswith("materials failed")
    _log(f"runtime materials ({why or 'on demand'}): {note}")
    return note


# Another character's game holding one of Jack's COMs (a drop, a backpack, a co-op trade) never ran the pass above,
# so the COM kept TPS's material, which BL2 cannot draw: untextured (Enforcer session, 2026-11-01). The pickup hook
# flags one on screen, and any_character_tick looks through the backpack and equipped items every 10 s. Both run in
# game only, never at the main menu or the DLC refresh (the black Gaige cliff above).
ANY_CHARACTER_SECONDS = 10.0
_com_seen = False
_any_next = 0.0


def _is_our_com(item) -> bool:
    try:
        if item is None or item.Class.Name != "WillowClassMod":
            return False
        d = item.DefinitionData.ItemDefinition
        return d is not None and d._path_name().startswith(COM_GROUP + ".")
    except Exception:  # noqa: BLE001
        return False


def _holds_our_com(pc) -> bool:
    try:
        mgr = pc.GetPawnInventoryManager()
    except Exception:  # noqa: BLE001
        mgr = None
    if mgr is None:
        return False
    try:
        if any(_is_our_com(it) for it in mgr.Backpack):
            return True
        item = mgr.ItemChain
        while item is not None:
            if _is_our_com(item):
                return True
            item = item.Inventory
    except Exception:  # noqa: BLE001
        pass
    return False


def any_character_tick(pc) -> None:
    """From every player tick, any character, in game."""
    global _any_next
    if _materials_done:
        return
    if _com_seen:
        ensure_materials("Jack's class mod on screen")
        return
    now = time.monotonic()
    if now < _any_next:
        return
    _any_next = now + ANY_CHARACTER_SECONDS
    if pc is not None and _holds_our_com(pc):
        ensure_materials("Jack's class mod in the inventory")


def _runtime_materials(defs: list) -> str:
    """Give each definition an OverrideMaterial instanced from BL2's own class-mod master, with the TPS
    instance's parameters copied over (same route as the FX materials in skills.py)."""
    master = _find("Material", COM_MASTER)
    if master is None:
        return "class-mod master material not resident"
    holder = _find("Package", "Transient")
    done = 0
    for d in defs:
        src = d.OverrideMaterial
        if src is None or src.Name.startswith("MI_COM_"):
            continue
        mic = _construct("MaterialInstanceConstant", holder, "MI_COM_" + d.Name.split("_")[-1])
        try:
            mic.SetParent(master)
            for e in src.ScalarParameterValues:
                mic.SetScalarParameterValue(ParameterName=e.ParameterName, Value=float(e.ParameterValue))
            for e in src.VectorParameterValues:
                v = e.ParameterValue
                mic.SetVectorParameterValue(ParameterName=e.ParameterName, Value=unrealsdk.make_struct("LinearColor", R=v.R, G=v.G, B=v.B, A=v.A))
            for e in src.TextureParameterValues:
                if e.ParameterValue is not None:
                    mic.SetTextureParameterValue(ParameterName=e.ParameterName, Value=e.ParameterValue)
            d.OverrideMaterial = mic
            done += 1
        except Exception:
            return f"material for {d.Name} failed: " + traceback.format_exc().splitlines()[-1][:120]
    return f"{done} runtime materials"


def _our_sublibraries(defs: list, parts: list, balances: list) -> dict:
    return {
        "ItemTypes": _sublibrary("GD_Quince_ClassMods", "PackageAssetSublibrary_Types", "ItemDefinition", defs),
        "ItemParts": _sublibrary("GD_Quince_ClassMods", "PackageAssetSublibrary_Parts", "ItemPartDefinition", parts),
        "Balance": _sublibrary("GD_Quince_ItemGrades", "PackageAssetSublibrary_Balance", "InventoryBalanceDefinition", balances),
    }


def _main_libraries(mgr: UObject) -> dict:
    """type leaf -> the base game's PackageAssetLibrary in this manager's SKU 0 set."""
    out = {}
    for st in mgr.RuntimeAssetLibraries:
        if int(st.Id) != 0:
            continue
        for lib in st.Libraries:
            if lib is None:
                continue
            try:
                lt = lib.LibraryType.Name if lib.LibraryType is not None else ""
            except Exception:
                continue
            for leaf, cls_name in LIBRARY_TYPES:
                if lt == cls_name:
                    out[leaf] = lib
        break
    return out


def _join_main_game_libraries(defs: list, parts: list, balances: list) -> str:
    """Append our three sublibraries to the base game's libraries in every live manager (a new one is
    made per map; the library objects themselves are the cooked GD_AssetLibraries ones, so an append
    usually survives, and the tick re-checks)."""
    return join_sublibraries(_our_sublibraries(defs, parts, balances),
                             {"ItemTypes": 1, "ItemParts": 0, "Balance": 1})


def join_sublibraries(subs: dict, ordinals: dict = None) -> str:
    """{type leaf -> PackageAssetSublibrary} at the Doppelganger's fixed index in the base game's library of that
    type (sublibs.py; customs.py joins the customization items the same way). ordinals: {type leaf -> our n-th
    sublibrary of that type}: customs are 0 (ItemTypes 103, Balance 141), class mods 1 (104, 142) and their
    parts 0 (ItemParts 6), the indices a save made with the Doppelganger alone has always used. Appending
    instead put another mod's sublibrary between ours (Lawbringer's at 104, 2026-10-08), moving our saved
    class mods."""
    if ordinals is None:
        # a caller written before the registry (the Extra Skill Trees mod up to 2026-10-08 called this with subs
        # only): the old append, so it keeps working; it gets no fixed index
        return _append_sublibraries(subs)
    from . import sublibs
    notes = sublibs.claim_all("Doppelganger", [(leaf, ordinals[leaf], sub) for leaf, sub in subs.items()])
    return ", ".join(notes)


def _append_sublibraries(subs: dict) -> str:
    """The pre-registry join: each sublibrary appended to the base game's library of its type in every live manager."""
    notes = []
    managers = _live("AssetLibraryManager")
    for mgr in managers:
        try:
            libs = _main_libraries(mgr)
            where = []
            for leaf, sub in subs.items():
                lib = libs.get(leaf)
                if lib is None:
                    where.append(f"{leaf}: no main library")
                    continue
                path = sub._path_name()
                names = [str(x) for x in lib.Sublibraries]
                if path not in names:
                    lib.Sublibraries.append(path)
                    names.append(path)
                links = lib.SublibraryLinks
                if not any(l is not None and l.Name == sub.Name for l in links):
                    links.append(sub)
                where.append(f"{leaf} #{names.index(path)}/{len(links)}")
            notes.append(f"{mgr.Name}: " + ", ".join(where))
        except Exception:
            notes.append(f"{mgr.Name}: join failed: " + traceback.format_exc().splitlines()[-1][:120])
    if not managers:
        notes.append("no AssetLibraryManager instance found")
    return "; ".join(notes)


def setup(force: bool = False) -> str:
    """Once per session, with Jack in play and the package rooted."""
    global _done
    if _done and not force:
        return "already done"
    class_id = _find("PlayerClassIdentifierDefinition", CLASS_ID_PATH)
    package_def = _find("DownloadablePackageDefinition", PACKAGE_DEF_PATH)
    if class_id is None or package_def is None:
        return "runtime class definitions not built yet"
    defs = [_find("ClassModDefinition", f"{COM_GROUP}.ClassMod_Doppelganger_{leaf}") for leaf in COMS]
    balances = [_find("ClassModBalanceDefinition", f"{BALANCE_GROUP}.{leaf}") for leaf in BALANCES]
    if any(d is None for d in defs) or any(b is None for b in balances):
        return f"package objects missing: defs {[COMS[i] for i, d in enumerate(defs) if d is None]} balances {[BALANCES[i] for i, b in enumerate(balances) if b is None]}"
    notes = []
    try:
        chron = build_chronicler()
        if chron is not None:
            defs.append(chron["def"])            # last in ItemTypes and Balance: no saved index moves
            balances.append(chron["balance"])
            notes.append(chron["note"])
        else:
            notes.append(f"{CHRONICLER_NAME}: templates not resident")
    except Exception:
        notes.append(f"{CHRONICLER_NAME} failed: " + traceback.format_exc().splitlines()[-1][:160])
    for d in defs:
        d.RequiredPlayerClass = class_id
    for b in balances:
        try:
            b.PlayerClassId = class_id
        except Exception:
            pass
    notes.append(f"{len(defs)} definitions and {len(balances)} balances bound to {class_id.Name}")
    for prop, leaf in POOLS.items():
        pool = _find("ItemPoolDefinition", f"{POOL_GROUP}.{leaf}")
        if pool is not None:
            setattr(class_id, prop, pool)
        else:
            notes.append(f"pool {leaf} missing")
    notes.append("class pools set")
    notes.append(_ensure_class_lists())
    for b in balances:
        try:
            b.DlcItemSet = None          # never DLC content: the licence gate would refuse it (see the module doc)
        except Exception:
            pass
    try:
        notes.append(_presentations())
    except Exception:
        notes.append("presentations failed: " + traceback.format_exc().splitlines()[-1][:160])
    try:
        notes.append(_card_fixes())
    except Exception:
        notes.append("card fixes failed: " + traceback.format_exc().splitlines()[-1][:160])
    try:
        notes.append(_chronicler_presentations())
    except Exception:
        notes.append("Chronicler card failed: " + traceback.format_exc().splitlines()[-1][:160])
    parts = _prefix_parts()
    try:
        notes.append(_join_main_game_libraries(defs, parts, balances))
    except Exception:
        notes.append("asset libraries failed: " + traceback.format_exc().splitlines()[-1][:160])
    _done = True
    how = "; ".join(notes)
    _log(how)
    return how


@hook("WillowGame.WillowGameViewportClient:NotifyDlcRefreshComplete", Type.PRE)
def _on_dlc_refresh_complete(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("classmods._on_dlc_refresh_complete")
    """The menu's DLC pass is over and the startup last-save load follows (~15 s later); a save
    holding one of our COMs decodes through the asset libraries, so they must exist by then."""
    from . import rooting
    try:
        if not rooting.sentinel_resident():
            _log("at DLC refresh complete: " + rooting.refresh("class mods", load=True))
        _log("at DLC refresh complete: " + setup())
    except Exception:
        _log("setup at DLC refresh failed: " + traceback.format_exc().splitlines()[-1][:160])


# The pocket-watch mesh is modelled standing on its edge (bounds 1.5 x 5 x 5.5), so on a pickup it
# stood up where a BL2 class mod lies flat (user 2026-09-16). SkeletalMesh.RotOrigin fixed the world but
# broke the inventory icon's framing (the icon camera fits the stored bounds, which RotOrigin does not
# rotate -> huge icons), so only the mesh clone the game attaches to a WillowPickup is turned, here.
# Physics bodies follow the component, so a dropped one settles flat too; the card is untouched.
COM_MESH = "Item_Quince_ClassMods.Mesh.HJBDClassMod01"


def _deg_to_unreal(deg: float) -> int:
    return int(round(deg * 65536.0 / 360.0)) & 0xFFFF


PICKUP_ROTATION_DEG = (90.0, 0.0, 0.0)      # pitch, yaw, roll; `doppelcom rot 90 0 0` was the look the user picked
_pickup_rotations_logged = 0


@hook("WillowGame.WillowItem:AttachMeshToPickup", Type.POST)
def _on_attach_mesh_to_pickup(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("classmods._on_attach_mesh_to_pickup")
    global _pickup_rotations_logged, _com_seen
    try:
        if obj.Class.Name != "WillowClassMod":
            return
        d = obj.DefinitionData.ItemDefinition
        if d is None or not d._path_name().startswith(COM_GROUP + "."):
            return
    except Exception:
        return
    _com_seen = True                 # any character's game: any_character_tick builds the materials next tick
    comp = None
    try:
        comp = args.NewMesh
    except Exception:
        comp = None
    if comp is None:
        try:
            for c in args.Pickup.AllComponents:
                try:
                    if c.Class.Name == "SkeletalMeshComponent" and c.SkeletalMesh is not None and c.SkeletalMesh.Name == COM_MESH.split(".")[-1]:
                        comp = c
                        break
                except Exception:
                    continue
        except Exception:
            comp = None
    if comp is None:
        if _pickup_rotations_logged < 3:
            _pickup_rotations_logged += 1
            _log("pickup mesh not found on attach; watch left standing")
        return
    try:
        p, y, r = PICKUP_ROTATION_DEG
        comp.SetRotation(NewRotation=unrealsdk.make_struct("Rotator", Pitch=_deg_to_unreal(p), Yaw=_deg_to_unreal(y), Roll=_deg_to_unreal(r)))
        if _pickup_rotations_logged < 3:
            _pickup_rotations_logged += 1
            _log(f"pickup mesh {comp.Name} of {d.Name} rotated {PICKUP_ROTATION_DEG}")
    except Exception:
        _log("pickup mesh rotation failed: " + traceback.format_exc().splitlines()[-1])


ALL_HOOKS = (_on_dlc_refresh_complete, _on_attach_mesh_to_pickup)


def licence_report() -> str:
    """What the engine holds for installed content licences (InstalledContentInfo.LicenseMask per bundle)."""
    out = []
    for mgr in _live("WillowDownloadableContentManager"):
        try:
            for c in mgr.InstalledContent:
                try:
                    out.append(f"{c.ContentName}: lic={int(c.LicenseMask)} type={int(c.ContentType)} device={int(c.DeviceID)} apps={len(c.CachedAppIdInfo)}")
                except Exception:
                    out.append("(unreadable entry)")
        except Exception:
            out.append("InstalledContent unreadable: " + traceback.format_exc().splitlines()[-1][:100])
        break
    return "; ".join(out) or "no manager"


def _registered() -> bool:
    """Are our sublibraries still in the main libraries of a live AssetLibraryManager?"""
    return sublibrary_registered("PackageAssetSublibrary_Types")


_managers_cache: list = []         # PATHS, never wrappers
_managers_cache_until = 0.0
MANAGERS_CACHE_SECONDS = 60.0
_managers_path_logged: list = []


def _managers() -> list:
    """The live AssetLibraryManagers, found by find_all() at most once a minute (the scan of every
    object in the game was most of an 8.7 ms frame every ten seconds, doppelperf 2026-09-25).
    The cache holds their paths and each call looks them up again: a load replaces the manager and
    frees the old one, and reading a freed object is an access violation that no try/except
    catches (the 2026-09-28 crash loading a save within a minute of the cache filling:
    _main_libraries on a freed manager). Nothing calls reset() on a load, so the cache cannot rely
    on being cleared; a manager that is gone is simply not found by path."""
    global _managers_cache, _managers_cache_until
    now = time.monotonic()
    fresh = None
    if now >= _managers_cache_until:
        fresh = _live("AssetLibraryManager")
        _managers_cache = [m._path_name() for m in fresh]
        _managers_cache_until = now + MANAGERS_CACHE_SECONDS
    out = []
    for path in _managers_cache:
        mgr = _find("AssetLibraryManager", path)
        try:
            if mgr is None or int(mgr.ObjectFlags) & RF_DEAD:
                continue
        except Exception:
            continue
        out.append(mgr)
    if len(out) < len(_managers_cache):
        if fresh is None:            # one went away (a load): scan again now rather than report none
            _managers_cache_until = 0.0
            return _managers()
        # just scanned and still not found by its own path: use the scan itself, this call only
        if not _managers_path_logged:
            _managers_path_logged.append(True)
            _log(f"an AssetLibraryManager is not found by its path ({_managers_cache}); using find_all")
        return fresh
    return out


def sublibrary_registered(leaf: str) -> bool:
    for mgr in _managers():
        try:
            lib = _main_libraries(mgr).get("ItemTypes")
            if lib is not None and any(str(x).endswith("." + leaf) for x in lib.Sublibraries):
                return True
        except Exception:
            continue
    return False


def _pools_bound() -> bool:
    """Does the class id still point at our drop pools? (A level change re-constructs it, which resets
    every property classmods set; Jack's COMs then stop dropping while the SKU set still reads fine.)"""
    class_id = _find("PlayerClassIdentifierDefinition", CLASS_ID_PATH)
    if class_id is None:
        return False
    try:
        pool = class_id.VeryRareClassMods
        return pool is not None and pool.Name == POOLS["VeryRareClassMods"]
    except Exception:
        return False


def bind_class_id() -> str:
    """The cheap half of setup: the class id's drop pools and the definitions'/balances' class
    requirement. Called by characterslot right after it (re)constructs the class id, so world drops
    never see the reset; setup() does the same plus the once-per-session work."""
    class_id = _find("PlayerClassIdentifierDefinition", CLASS_ID_PATH)
    if class_id is None:
        return "no class id"
    n = 0
    for prop, leaf in POOLS.items():
        pool = _find("ItemPoolDefinition", f"{POOL_GROUP}.{leaf}")
        if pool is not None:
            setattr(class_id, prop, pool)
            n += 1
    m = 0
    for leaf in COMS:
        d = _find("ClassModDefinition", f"{COM_GROUP}.ClassMod_Doppelganger_{leaf}")
        if d is not None:
            d.RequiredPlayerClass = class_id
            m += 1
    for leaf in BALANCES:
        b = _find("ClassModBalanceDefinition", f"{BALANCE_GROUP}.{leaf}")
        if b is not None:
            try:
                b.PlayerClassId = class_id
            except Exception:
                pass
    return f"{n} pools and {m} definitions re-bound to {class_id.Name}"


def _materials_applied() -> bool:
    d = _find("ClassModDefinition", f"{COM_GROUP}.ClassMod_Doppelganger_CEO")
    return d is not None and d.OverrideMaterial is not None and d.OverrideMaterial.Name.startswith("MI_COM_")


# Tubby legendaries (the 2019 pack, "Lobelia"): tubbies roll GD_Itempools.Runnables.Pool_ChubbieUniques,
# whose heaviest entry (weight 1600 against 1 for each of the other four) is Pool_ClassMod_Lobelia_All.
# That list is empty in Lobelia_Startup_SF; the game fills it at runtime with the six stock classes'
# pools (each pool one legendary at 100%), every entry weighted 0 + a Transient
# AttributeInitializationDefinition whose ValueFormula is
#   Multiplier = PlayerController context -> PlayerClassAttributeValueResolver(PlayerClassId = that class)
#   Level      = no context               -> ClassDropWeightValueResolver(PlayerClassId = that class)
# (`doppelcom cond`, 2026-09-25), so a class's entry only weighs anything when that class plays. Jack's
# class id names his pool but it never joins the list (20 rolls as Jack: nothing). His pool is added
# with a weight of the same shape built for his class id, and put back if the list is refilled; not
# while the list is still empty, so whatever fills it is not pre-empted.
LOBELIA_ALL = "GD_Lobelia_Itempools.ClassModPools.Pool_ClassMod_Lobelia_All"
# Tina's alignment class mods (Dragon Keep, "Aster") come from GD_Aster_ItemPools.ClassModPools.
# Pool_ClassMod_00_Aster: the storage lockers' Aster_ClassMod list, the cash chests and Buttstallion.
# On disk it lists the six classes' pools at a plain 1 each; Jack's Pool_ClassMod_Doppelganger_08_Aster
# was never in it, so the Sorcerer only came from `doppelcom give` (user, 2026-09-25). Same repair as
# the tubby list, in whichever shape the list has at runtime.
ASTER_LIST = "GD_Aster_ItemPools.ClassModPools.Pool_ClassMod_00_Aster"
CLASS_LISTS = (                          # (label, list, Jack's pool leaf, name for his class-check weight)
    ("lobelia", LOBELIA_ALL, POOLS["LobeliaClassMods"], "Doppelganger_LobeliaWeight"),
    ("aster", ASTER_LIST, POOLS["AsterClassMods"], "Doppelganger_AsterWeight"),
)


# --- Chronicler of Pandora (the user's request, 2026-09-27) ---------------------------------------------
# TPS's Chronicler of Elpis for Jack (the Holodome DLC, Petunia: CrossDLCClassMod_Z_Doppel_ChroniclerOfElpis)
# is a card and nothing more: cryo chance, cryo damage and cryo status damage, shield capacity, and points
# in Lean On Me, Persistence, Optimism and Winning; both of its behaviour graphs are empty. Ours is built
# here at every setup from Legendary Doppelganger (look, mesh, parts), with slag in cryo's place. Slag
# damage is BL2's own InstigatedAmpDamageModifier; BL2 has no slag-only status chance, so the chance is
# the gun status-chance modifier constrained to slag guns (WeaponDamage_Is_Amp, Projection's recipe),
# which leaves every other element alone. The status-damage line has no slag meaning and is dropped
# (user, 2026-09-27). Nothing of TPS's is used: the Holodome DLC is not in every Pre-Sequel install.
# Save safety: the definition and balance go on the end of the ItemTypes and Balance lists, and the name
# part's leaf sorts after every other part (_prefix_parts sorts by path), so no saved item's index moves.
# It is the reward for "More History of Simulated Violence" (Digistruct Peak, once per OP level), on top
# of its very rare gun, for Jack only: the pool goes on the mission's reward just before the engine works
# out a player's rewards (MissionDefinition.GetItemRewardsForPlayer), and comes off for anyone else.
CHRONICLER_LEAF = "Z_ChroniclerOfPandora"
CHRONICLER_TEMPLATE = "Z_LegendaryDoppelganger"
CHRONICLER_NAME = "Chronicler Of Pandora"                      # capital O, as TPS's "Chronicler Of Elpis" (user)
CHRONICLER_PREFIX = "Prefix_zz_ChroniclerOfPandora"            # lower-case z: after every existing part
CHRONICLER_PREFIX_TEMPLATE = "Prefix_LegendaryDoppelganger"
CHRONICLER_BALANCE = "BalDef_ClassMod_Doppelganger_10_Chronicler"
CHRONICLER_BALANCE_TEMPLATE = "BalDef_ClassMod_Doppelganger_07_Lobelia_Antagonist"
CHRONICLER_POOL = "Pool_ClassMod_Doppelganger_10_Chronicler"
CHRONICLER_POOL_TEMPLATE = "Pool_ClassMod_Doppelganger_05_Legendary"
CHRONICLER_MISSION = "GD_Lobelia_TestingZone.M_TestingZoneRepeatable"
CHRONICLER_SKILLS = ("Quince_Doppel_Hero.SkillGradeModifiers.LeanOnMe", "Quince_Doppel_Hero.SkillGradeModifiers.Persistence",
                     "Quince_Doppel_GreaterGood.SkillGradeModifiers.Optimism", "Quince_Doppel_GreaterGood.SkillGradeModifiers.Winning",
                     "Quince_Doppel_FreeEnterprise.SkillGradeModifiers.CompanyMan")      # TPS's ninth slot, Skill5
A_SLAG_CHANCE = "D_Attributes.Weapon.WeaponStatusEffectChanceModifier"
A_IS_SLAG = "D_Attributes.WeaponDamageType.WeaponDamage_Is_Amp"
A_SLAG_DAMAGE = "D_Attributes.DamageTypeModifers.InstigatedAmpDamageModifier"
A_SHIELD = "D_Attributes.ShieldResourcePool.ShieldMaxValue"
A_SHIELD_ON = "D_Attributes.Shield.ShieldIsEquipped"
I_STAT = "GD_ClassMods.Misc.Init_StatBonus_Medium"
I_SHIELD = "GD_Balance_HealthAndDamage.HealthAndDamage.Init_HealthBonusFromShields_Formula"
# A slot only works, and only makes a card line, when the definition's own AttributeSlotUpgrades activates
# its name: WillowItem keeps a native record per activated slot, and InitUIStats shows a line only for an
# attribute an active record modifies, with that record's value (read from the exe and measured with
# `doppelcom cardlab`, 2026-09-27). Legendary Doppelganger's list names PrimaryStatBonus02/03 and Skill1-6
# only, so the first builds' PrimaryStatBonus and StatPenalty slots did nothing at all, on the card or off
# it; the Chronicler gets a list of its own. The card does not test constraints (the slot keeps its slag-
# guns-only one), but a line's text is the attribute's global presentation, so the slag chance is shown
# through a twin slot on an attribute nothing reads: PrimaryStatBonus_Offhand, which BL2's stat parts
# raise by the same grade as PrimaryStatBonus, so the number is always the real slot's.
CARD_CHANCE_ATTR = "Doppel_ChroniclerSlagChance_Card"
# The twin's attribute is a copy of a local-scope designer attribute: equipping applies every activated slot, and
# the engine resolves an attribute's context through ContextResolverChain[0] (Borderlands2.exe+0xBF6787 reads
# element 0 without a count check). The first build made it with construct_object and no template, an empty chain,
# and equipping the Chronicler crashed on that null read (user's minidump, 2026-09-28). A copy of a plain stat would
# share that stat's value resolver (WeaponStatusEffectChanceModifier writes an object property); a designer
# attribute keeps its own value, keyed by the definition, which nothing else reads.
CARD_ATTR_TEMPLATE = "GD_Shields.Misc.Att_ShieldNovaSize_Fire"
# the card text: a copy of the relic Slag Damage line (number in the right column only; the weapon-card
# "Slag Chance" presentation prints it inline as well, so the first card read "+50% Slag Chance  +50%")
SLAG_CHANCE_PRES = "GD_AttributePresentation.Artifacts.AttrPresent_ArtifactInstigatedAmpDamageModifier"


def _construct_from(cls: str, outer_path: str, leaf: str, template):
    """An object of ours made as a copy of `template`, or the one an earlier setup made (construct_object
    on an existing name would put every property back to the template's)."""
    existing = _find(cls, f"{outer_path}.{leaf}")
    if existing is not None:
        return existing
    outer = _find("Package", outer_path)
    if outer is None:
        raise ValueError(f"{outer_path} not resident")
    obj = construct_object(cls, outer, leaf, 0, template)
    try:
        obj.ObjectFlags = int(obj.ObjectFlags) | RF_ROOTSET
    except Exception:  # noqa: BLE001
        pass
    return obj


def _init_data(const: float, init_path: str | None, scale: float = 1.0):
    return unrealsdk.make_struct("AttributeInitializationData", BaseValueConstant=float(const), BaseValueAttribute=None,
                                 InitializationDefinition=_find("Object", init_path) if init_path else None,
                                 BaseValueScaleConstant=float(scale))


def build_chronicler() -> dict | None:
    """The definition, name part, balance and pool, (re)applied; None while the templates are not resident."""
    template = _find("ClassModDefinition", f"{COM_GROUP}.ClassMod_Doppelganger_{CHRONICLER_TEMPLATE}")
    prefix_t = _find("Object", f"{PREFIX_GROUP}.{CHRONICLER_PREFIX_TEMPLATE}")
    bal_t = _find("ClassModBalanceDefinition", f"{BALANCE_GROUP}.{CHRONICLER_BALANCE_TEMPLATE}")
    pool_t = _find("ItemPoolDefinition", f"{POOL_GROUP}.{CHRONICLER_POOL_TEMPLATE}")
    if template is None or prefix_t is None or bal_t is None or pool_t is None:
        return None
    prefix = _construct_from("ItemNamePartDefinition", PREFIX_GROUP, CHRONICLER_PREFIX, prefix_t)
    prefix.PartName = CHRONICLER_NAME
    d = _construct_from("ClassModDefinition", COM_GROUP, f"ClassMod_Doppelganger_{CHRONICLER_LEAF}", template)
    d.PrefixList = [prefix]
    d.CustomPresentations = []
    d.BehaviorProviderDefinition = None          # Legendary Doppelganger's own effect is not the Chronicler's
    slots = list(template.AttributeSlotEffects)
    stat = next(x for x in slots if str(x.SlotName) == "PrimaryStatBonus02")
    skill = next(x for x in slots if str(x.SlotName) == "Skill1")

    def stat_slot(name, attr, constraint, like, base, per):
        e = copy.copy(stat)
        e.SlotName = name
        e.AttributeToModify = _find("Object", attr)
        e.ConstraintAttribute = _find("Object", constraint) if constraint else None
        e.ModifierType = like.ModifierType
        e.BaseModifierValue = base
        e.PerGradeUpgrade = per
        e.bEnforceMinimumGrade = True
        return e
    card_attr = _find("DesignerAttributeDefinition", f"Transient.{CARD_CHANCE_ATTR}")
    if card_attr is None:
        card_template = _find("DesignerAttributeDefinition", CARD_ATTR_TEMPLATE)
        if card_template is None:
            return None
        card_attr = construct_object("DesignerAttributeDefinition", _find("Package", "Transient"), CARD_CHANCE_ATTR, 0, card_template)
        card_attr.ObjectFlags = int(card_attr.ObjectFlags) | RF_ROOTSET
    if not list(card_attr.ContextResolverChain):
        return None                               # never hand the engine an attribute it cannot resolve
    # TPS's Chronicler of Elpis numbers (its shield: 0.18 of the shield formula, 0.01 of it per grade)
    new = [stat_slot("PrimaryStatBonus", A_SLAG_CHANCE, A_IS_SLAG, stat, _init_data(1, I_STAT), _init_data(0.01, None)),
           stat_slot("PrimaryStatBonus02", A_SLAG_DAMAGE, None, stat, _init_data(1, I_STAT), _init_data(0.01, None)),
           stat_slot("StatPenalty", A_SHIELD, A_SHIELD_ON, skill, _init_data(0, I_SHIELD, 0.18), _init_data(0.01, I_SHIELD, 0.01))]
    # the shield slot came out with bIncludeInFunStats on, which put a stray "Shield Capacity" bullet under the
    # card's own lines (Enforcer session, 2026-11-01); its UIStatList line below is the one to show
    new[-1].bIncludeInFunStats = False
    shown = stat_slot("PrimaryStatBonus_Offhand", A_SLAG_CHANCE, None, stat, _init_data(1, I_STAT), _init_data(0.01, None))
    shown.AttributeToModify = card_attr
    new.append(shown)
    for k, path in enumerate(CHRONICLER_SKILLS):
        e = copy.copy(skill)
        e.SlotName = f"Skill{k + 1}"
        e.AttributeToModify = _find("Object", path)
        # the base skill points alone: Init_BaseSkillPointCalculation is 4 at high item level, and the
        # template's 0.34 per grade added a fifth at legendary grade; TPS's Chronicler gives +4 (user)
        e.PerGradeUpgrade = _init_data(0, None)
        new.append(e)
    missing = [x for x in (A_SLAG_CHANCE, A_IS_SLAG, A_SLAG_DAMAGE, A_SHIELD, A_SHIELD_ON, I_STAT, I_SHIELD) + CHRONICLER_SKILLS
               if _find("Object", x) is None]
    d.AttributeSlotEffects = new
    ui = list(template.UIStatList)
    lines = []
    for attr in (card_attr, _find("Object", A_SLAG_DAMAGE), _find("Object", A_SHIELD)):
        e = copy.copy(ui[0])
        e.Attribute = attr
        e.ConstraintAttribute = None
        lines.append(e)
    d.UIStatList = lines
    # activate exactly the slot names used above (no grade: the parts grade the stat slots as on any COM)
    up = copy.copy(d.AttributeSlotUpgrades[0])
    ups = []
    for name in dict.fromkeys(str(e.SlotName) for e in new):
        u = copy.copy(up)
        u.SlotName = name
        u.GradeIncrease = 0
        u.bActivateSlot = True
        ups.append(u)
    d.AttributeSlotUpgrades = ups
    bal = _construct_from("ClassModBalanceDefinition", BALANCE_GROUP, CHRONICLER_BALANCE, bal_t)
    bal.ClassModDefinitions = [d] * max(1, len(bal_t.ClassModDefinitions))
    bal.ItemPartListCollection = bal_t.ItemPartListCollection
    pool = _construct_from("ItemPoolDefinition", POOL_GROUP, CHRONICLER_POOL, pool_t)
    try:
        pool.MinGameStageRequirement = None      # a reward in any mode (the Lobelia pools are UVHM-gated)
    except Exception:  # noqa: BLE001
        pass
    if len(pool.BalancedItems) != 1 or pool.BalancedItems[0].InvBalanceDefinition is None \
            or pool.BalancedItems[0].InvBalanceDefinition.Name != CHRONICLER_BALANCE:
        pool.BalancedItems = []
        pool.BalancedItems.emplace_struct(ItmPoolDefinition=None, InvBalanceDefinition=bal, Probability=_init_data(1, None),
                                          bDropOnDeath=True)
    note = f"{CHRONICLER_NAME}: {len(new)} slots, balance and pool ready" + (f"; not found {missing}" if missing else "")
    return {"def": d, "prefix": prefix, "balance": bal, "pool": pool, "note": note}


def _chronicler_presentations() -> str:
    """The card lines: 'Slag' as the chance line's qualifier (the card reads it off the constraint's
    presentation, as Projection's 'Hyperion'), and a slag-damage line if no list has one."""
    notes = []
    default = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.DefaultPresentationList")
    override = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.ClassModOverridePresentationList")
    if default is None:
        return "presentations: default list not resident"

    def listed(attr_name):
        for lst in (override, default):
            if lst is not None and any(x is not None and x.Attribute is not None and x.Attribute.Name == attr_name for x in lst.Attributes):
                return True
        return False
    is_slag = _find("Object", A_IS_SLAG)
    if is_slag is not None and not listed("WeaponDamage_Is_Amp"):
        pres = _construct("AttributePresentationDefinition", _find("Package", "Transient"), "AttrPresent_WeaponDamage_Is_Amp_Doppel")
        pres.Attribute = is_slag
        pres.Description = "Slag"
        default.Attributes.append(pres)
        notes.append("'Slag' qualifier added")
    if not listed("InstigatedAmpDamageModifier"):
        relic = _find("Object", "GD_AttributePresentation.Artifacts.AttrPresent_ArtifactInstigatedAmpDamageModifier")
        if relic is not None:
            default.Attributes.append(relic)
            notes.append("slag damage line added")
    card_attr = _find("AttributeDefinition", f"Transient.{CARD_CHANCE_ATTR}")
    src = _find("Object", SLAG_CHANCE_PRES)
    if card_attr is not None and src is not None and not listed(CARD_CHANCE_ATTR):
        pres = _find("AttributePresentationDefinition", f"Transient.AttrPresent_{CARD_CHANCE_ATTR}")
        if pres is None:
            pres = construct_object("AttributePresentationDefinition", _find("Package", "Transient"), f"AttrPresent_{CARD_CHANCE_ATTR}", 0, src)
            pres.ObjectFlags = int(pres.ObjectFlags) | RF_ROOTSET
        pres.Attribute = card_attr
        pres.Description = "Slag Chance"
        pres.bDontDisplayNumber = True
        default.Attributes.append(pres)
        notes.append("slag chance line added")
    # Optimism is the one Jack skill our package has no card text for (the skill point applies either way)
    optimism = _find("Object", "Quince_Doppel_GreaterGood.SkillGradeModifiers.Optimism")
    lean = _find("Object", "GD_Quince_AttributePres.Skills_Doppelganger.AttrPresent_LeanOnMe")
    if optimism is not None and lean is not None and not listed("Optimism"):
        pres = _find("AttributePresentationDefinition", "Transient.AttrPresent_Optimism_Doppel")
        if pres is None:
            pres = construct_object("AttributePresentationDefinition", _find("Package", "Transient"), "AttrPresent_Optimism_Doppel", 0, lean)
            pres.ObjectFlags = int(pres.ObjectFlags) | RF_ROOTSET
        pres.Attribute = optimism
        pres.Description = "Optimism Skill"
        default.Attributes.append(pres)
        notes.append("Optimism skill line added")
    return "Chronicler card: " + (", ".join(notes) if notes else "already applied")


def card_probe() -> list:
    """`doppelcom card`: what the card of a Chronicler in the world or the inventory is built from: each
    UIStatList line's presentation as the globals find it, and the item's computed UIStatModifiers."""
    out = []
    item = None
    for x in _live("WillowClassMod"):
        try:
            d = x.DefinitionData.ItemDefinition
            if d is not None and d.Name.endswith(CHRONICLER_LEAF) and not x.Name.startswith("Default__"):
                item = x
                break
        except Exception:  # noqa: BLE001
            continue
    if item is None:
        return ["no Chronicler of Pandora item found (spawn one with doppelcom give chronicler)"]
    d = item.DefinitionData.ItemDefinition
    out.append(f"item {item.Name}, alpha {getattr(item.DefinitionData.AlphaItemPartDefinition, 'Name', None)}")
    glob = _find("GlobalsDefinition", "GD_Globals.General.Globals")
    override = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.ClassModOverridePresentationList")
    for k, e in enumerate(d.UIStatList):
        a = e.Attribute
        found = None
        try:
            r = glob.GetAttributePresentationForAttribute(Attribute=a, OverrideList=override)
            found = r[0] if isinstance(r, tuple) else r
        except Exception as ex:  # noqa: BLE001
            found = f"lookup failed: {ex}"
        desc = getattr(found, "Description", "") if found is not None and not isinstance(found, str) else ""
        out.append(f"UIStatList[{k}] {getattr(a, 'Name', None)} constraint {getattr(e.ConstraintAttribute, 'Name', None)} "
                   f"-> presentation {getattr(found, 'Name', found)} {desc!r}")
    try:
        for m in item.UIStatModifiers:
            ap, cp = m.AttributePresentation, m.ConstraintAttributePresentation
            out.append(f"UIStatModifier def#{m.DefinitionIndex}: {getattr(ap, 'Name', None)} {getattr(ap, 'Description', '')!r} "
                       f"total {float(m.ModifierTotal):.3f} constraint {getattr(cp, 'Name', None)}")
    except Exception as ex:  # noqa: BLE001
        out.append(f"UIStatModifiers unreadable: {ex}")
    try:
        out.append("fun stats: " + repr(item.GenerateFunStatsText())[:300])
    except Exception as ex:  # noqa: BLE001
        out.append(f"fun stats unreadable: {ex}")
    return out


def _lab_dump(tag: str, item) -> list:
    """One spawned class mod: its parts, a fresh InitUIStats, and the native per-slot records WillowItem keeps at
    +0x234 (0x50 bytes each, at most 19; one per slot whose name the definition activates, in slot order, so the
    slot labels below are only right when every slot has one): InitUIStats shows a card line only when a record
    with that attribute has flag 0x4, and its number is the record's value at +0x44 (2026-09-27)."""
    import ctypes
    import struct
    out = []
    dd = item.DefinitionData
    d = dd.ItemDefinition
    addr = item._get_address()
    try:
        defptr = struct.unpack("<I", ctypes.string_at(addr + 0x8a8, 4))[0]
        out.append(f"{tag}: {item.Name} def {d.Name} (def pointer at +0x8a8 {'matches' if defptr == d._get_address() else 'DOES NOT match'})")
    except Exception as ex:  # noqa: BLE001
        out.append(f"{tag}: {item.Name} def {d.Name} (pointer check failed: {ex})")
    parts = []
    for f in ("Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta", "Eta", "Theta", "Material"):
        p = getattr(dd, f"{f}ItemPartDefinition", None)
        parts.append(f"{f}={getattr(p, 'Name', None)}")
    out.append(f"{tag}: parts " + " ".join(parts) + f"; grade index {getattr(dd, 'ManufacturerGradeIndex', None)} stage {getattr(dd, 'GameStage', None)}")
    try:
        item.InitUIStats()
    except Exception as ex:  # noqa: BLE001
        out.append(f"{tag}: InitUIStats failed: {ex}")
    for m in item.UIStatModifiers:
        ap = m.AttributePresentation
        out.append(f"{tag}: card line def#{m.DefinitionIndex} {getattr(ap, 'Name', None)} {getattr(ap, 'Description', '')!r} total {float(m.ModifierTotal):.4f}")
    slots = list(d.AttributeSlotEffects)
    names = {}
    for e in slots:
        if e.AttributeToModify is not None:
            names[e.AttributeToModify._get_address()] = e.AttributeToModify.Name
    for i in range(min(19, len(slots))):
        e = slots[i]
        raw = ctypes.string_at(addr + 0x234 + i * 0x50, 0x50)
        flags, attr = struct.unpack_from("<I", raw, 0)[0], struct.unpack_from("<I", raw, 0x18)[0]
        out.append(f"{tag}: slot[{i}] {e.SlotName} ext={e.bExternalSlot} skill={e.bRunEffectsAsSkill} minG={e.bEnforceMinimumGrade}/{e.MinimumGrade} "
                   f"constraint {getattr(e.ConstraintAttribute, 'Name', None)} -> native flags {flags:#x} attr {names.get(attr, hex(attr))} "
                   f"value {struct.unpack_from('<f', raw, 0x44)[0]:.4f} | {raw.hex()}")
    return out


def card_lab(pc) -> list:
    """`doppelcom cardlab`: a stock Legendary Sniper (whose shield line shows) next to the Chronicler as built, each
    spawned (not dropped) and dumped by _lab_dump."""
    out = []
    try:
        level = int(pc.PlayerReplicationInfo.ExpLevel)
    except Exception:  # noqa: BLE001
        level = 50
    kernel = unrealsdk.find_class("ItemPool").ClassDefaultObject

    def spawn(bal):
        ret = kernel.SpawnBalancedInventoryFromInventoryBalanceDefinition(InvBalanceDefinition=bal, Quantity=1, GameStage=level,
                                                                          AwesomeLevel=0, ContextSource=pc.Pawn, SpawnedInventory=[])
        got = ret[1] if isinstance(ret, tuple) else []
        return got[0] if got else None
    sniper_bal = _find("ClassModBalanceDefinition", "GD_Lobelia_ItemGrades.ClassMods.BalDef_ClassMod_Lobelia_Assassin_05_Legendary")
    if sniper_bal is None:
        out.append("control: Lobelia assassin legendary balance not resident")
    else:
        item = None
        for _ in range(12):
            item = spawn(sniper_bal)
            if item is not None and item.DefinitionData.ItemDefinition.Name.endswith("LegendarySniper"):
                break
        if item is not None:
            out += _lab_dump("control", item)
    bal = _find("ClassModBalanceDefinition", f"{BALANCE_GROUP}.{CHRONICLER_BALANCE}")
    d = _find("ClassModDefinition", f"{COM_GROUP}.ClassMod_Doppelganger_{CHRONICLER_LEAF}")
    if bal is None or d is None:
        return out + ["Chronicler not built"]
    try:
        out.append(f"balance runtime part list {getattr(getattr(bal, 'RuntimePartListCollection', None), 'Name', None)}, "
                   f"part list {getattr(bal.ItemPartListCollection, 'Name', None)}")
    except Exception:  # noqa: BLE001
        pass
    out.append("chronicler: definition activates " + " ".join(f"{u.SlotName}{'' if u.bActivateSlot else '(off)'}" for u in d.AttributeSlotUpgrades))
    item = spawn(bal)
    return out + (_lab_dump("chronicler", item) if item is not None else ["chronicler: spawn failed"])


_chron_logged: set = set()
_in_player_rewards = 0


def _chronicler_reward(mission: UObject, pc, why: str, ours: bool | None = None) -> None:
    try:
        if mission.Name != "M_TestingZoneRepeatable" or mission._path_name() != CHRONICLER_MISSION:
            return
    except Exception:  # noqa: BLE001
        return
    try:
        pool = _find("ItemPoolDefinition", f"{POOL_GROUP}.{CHRONICLER_POOL}")
        if ours is None:
            from .characterslot import is_doppelganger
            ours = pc is not None and is_doppelganger(pc)
        want = pool is not None and ours
        r = mission.Reward
        cur = [x for x in r.RewardItemPools if x is not None]
        new = [x for x in cur if x.Name != CHRONICLER_POOL] + ([pool] if want else [])
        if [x._path_name() for x in new] != [x._path_name() for x in cur]:
            r.RewardItemPools = new
            mission.Reward = r
        key = f"{why}:{want}"
        if key not in _chron_logged:
            _chron_logged.add(key)
            unrealsdk.logging.info(f"{TAG} class mods: More History of Simulated Violence ({why}): "
                                   f"{CHRONICLER_NAME} {'in the rewards (Jack)' if want else 'not in the rewards'}")
    except Exception:  # noqa: BLE001
        if "error" not in _chron_logged:
            _chron_logged.add("error")
            unrealsdk.logging.error(f"{TAG} class mods: Chronicler reward failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.MissionDefinition:GetItemRewardsForPlayer", Type.PRE, hook_identifier="doppel_chron_rewards")
def _before_player_rewards(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    diag.hcrumb("classmods._before_player_rewards")
    global _in_player_rewards
    _in_player_rewards += 1
    _chronicler_reward(obj, args.WillowPC, "rewards")


@hook("WillowGame.MissionDefinition:GetItemRewardsForPlayer", Type.POST, hook_identifier="doppel_chron_rewards_post")
def _after_player_rewards(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    global _in_player_rewards
    _in_player_rewards = max(0, _in_player_rewards - 1)


@hook("WillowGame.MissionDefinition:GetItemRewardPools", Type.PRE, hook_identifier="doppel_chron_pools")
def _before_reward_pools(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """The reward list on its own (the mission screens): the local player decides, unless a player's
    rewards are being worked out right now (that call already set it for them)."""
    diag.hcrumb("classmods._before_reward_pools")
    if _in_player_rewards:
        return
    from mods_base import get_pc
    _chronicler_reward(obj, get_pc(), "reward list")


ALL_HOOKS += (_before_player_rewards, _after_player_rewards, _before_reward_pools)

_reward_sync_at = 0.0


def reward_sync_tick(ours: bool) -> None:
    """From the PlayerTick of every character, every few seconds: the mission's one reward list is shared
    and the mission screens read it directly, so it follows the local character between turn-ins. Only
    the turn-in hooks set it once, and the offer screens showed whatever the last turn-in left: no class
    mod on Jack's first run, the class mod on another character's until they finished it (user, 2026-09-27)."""
    global _reward_sync_at
    now = time.monotonic()
    if now < _reward_sync_at:
        return
    _reward_sync_at = now + 3.0
    mission = _find("MissionDefinition", CHRONICLER_MISSION)
    if mission is not None:
        _chronicler_reward(mission, None, "local character", ours)


def _describe_probability(p) -> str:
    def nm(o):
        return o.Name if o is not None else None
    try:
        return (f"const={float(p.BaseValueConstant):g} attr={nm(p.BaseValueAttribute)} "
                f"init={nm(p.InitializationDefinition)} scale={float(p.BaseValueScaleConstant):g}")
    except Exception:
        return "unreadable"


def _class_weight(class_id, template, name: str):
    """Jack's weight, a copy of a stock one (template: its ValueFormula's other terms) with its own two
    attributes and resolvers aimed at his class id. Never shares the stock objects."""
    existing = _find("AttributeInitializationDefinition", f"Transient.{name}")
    if existing is not None:
        return existing
    transient = _find("Package", "Transient")
    init = construct_object("AttributeInitializationDefinition", transient, name, 0, template)

    def attribute(attr_name, source, ctx_cls, val_cls):
        attr = construct_object("AttributeDefinition", init, attr_name, 0, source)
        ctx = construct_object(ctx_cls, attr, f"{ctx_cls}_0")
        val = construct_object(val_cls, attr, f"{val_cls}_0")
        val.PlayerClassId = class_id
        attr.ContextResolverChain = [ctx]
        attr.ValueResolverChain = [val]
        return attr

    formula = template.ValueFormula
    init.ValueFormula.Multiplier.BaseValueAttribute = attribute(
        "IsDoppelganger", formula.Multiplier.BaseValueAttribute,
        "PlayerControllerAttributeContextResolver", "PlayerClassAttributeValueResolver")
    init.ValueFormula.Level.BaseValueAttribute = attribute(
        "DoppelgangerDropWeight", formula.Level.BaseValueAttribute,
        "NoContextNeededAttributeContextResolver", "ClassDropWeightValueResolver")
    return init


def _is_class_weight(init) -> bool:
    """A stock entry weighted by the class check (the runtime Lobelia shape), not a plain weight."""
    try:
        chain = init.ValueFormula.Multiplier.BaseValueAttribute.ValueResolverChain
        return len(chain) > 0 and chain[0].Class.Name == "PlayerClassAttributeValueResolver"
    except Exception:
        return False


def _ensure_class_list_entry(label: str, list_path: str, leaf: str, weight_name: str) -> str:
    """Jack's pool in one of the lists that hold a pool per class, weighted like the stock entries:
    with the class-check shape, his own weight object (_class_weight); with a plain weight (Tina's
    list as it is on disk: six pools at 1 each), a copy of it."""
    pool = _find("ItemPoolDefinition", list_path)
    ours = _find("ItemPoolDefinition", f"{POOL_GROUP}.{leaf}")
    class_id = _find("PlayerClassIdentifierDefinition", CLASS_ID_PATH)
    if pool is None or ours is None or class_id is None:
        return f"{label}: {'list' if pool is None else 'our pool' if ours is None else 'class id'} not resident"
    items = pool.BalancedItems
    if not len(items):
        return f"{label}: list still empty"
    ours_path = ours._path_name()
    mine, template = None, None
    for b in items:
        entry_pool = b.ItmPoolDefinition
        if entry_pool is not None and entry_pool._path_name() == ours_path:
            mine = b
        elif template is None and entry_pool is not None:
            template = b
    if template is None:
        return f"{label}: no stock entry to copy the weight from"
    ref = template.Probability
    class_shaped = _is_class_weight(ref.InitializationDefinition)
    weight = _class_weight(class_id, ref.InitializationDefinition, weight_name) if class_shaped else ref.InitializationDefinition
    if mine is not None:
        cur = mine.Probability.InitializationDefinition
        cur_path = cur._path_name() if cur is not None else None
        want_path = weight._path_name() if weight is not None else None
        if cur_path == want_path and float(mine.Probability.BaseValueConstant) == float(ref.BaseValueConstant):
            return f"{label}: our pool listed"
        mine.Probability.InitializationDefinition = weight
        mine.Probability.BaseValueConstant = float(ref.BaseValueConstant)
        mine.Probability.BaseValueScaleConstant = float(ref.BaseValueScaleConstant)
        how = "re-weighted"
    else:
        prob = unrealsdk.make_struct("AttributeInitializationData", BaseValueConstant=float(ref.BaseValueConstant),
                                     BaseValueAttribute=None if class_shaped else ref.BaseValueAttribute,
                                     InitializationDefinition=weight,
                                     BaseValueScaleConstant=float(ref.BaseValueScaleConstant))
        items.emplace_struct(ItmPoolDefinition=ours, InvBalanceDefinition=None, Probability=prob,
                             bDropOnDeath=bool(template.bDropOnDeath))
        mine = items[len(items) - 1]
        how = f"added as entry {len(items)}"
    shape = "a plain weight, as the stock entries"
    if class_shaped:
        formula = weight.ValueFormula
        shape = (f"class check {formula.Multiplier.BaseValueAttribute.ValueResolverChain[0].PlayerClassId.Name}, "
                 f"drop weight {formula.Level.BaseValueAttribute.ValueResolverChain[0].PlayerClassId.Name}")
    note = (f"{label}: {ours.Name} {how} of {pool.Name} ({_describe_probability(mine.Probability)}; {shape}; "
            f"template {template.ItmPoolDefinition.Name})")
    unrealsdk.logging.info(f"{TAG} class mods: {note}")      # rare: once per session, again only if the list is refilled
    return note


def _ensure_class_lists() -> str:
    return "; ".join(_ensure_class_list_entry(*row) for row in CLASS_LISTS)


# The lists above are rebuilt by the game at every character load, and tick() put Jack back once per
# map and then once a minute, so whatever rolled in between rolled without him: tubby and Tina class
# mods were "still not working properly" (user, 2026-09-26). Enemies roll their drops when they
# SPAWN (AIPawnBalanceDefinition.SetupPawnItemPoolList -> WillowPawn.AddPoolItems ->
# ItemPool.SpawnBalancedInventoryFromPool, calls trace 2026-09-26), so the tubbies a map spawns with
# had rolled before the check came round. The Loot Randomizer's author gave the fix: change the lists
# at the roll itself. Both roll points below check them first (chests, lockers and Butt Stallion
# spawn through Behavior_SpawnLoot, whose ApplyBehaviorToContext SpawnLootAroundPoint and
# SpawnLootAtPoints inherit); with Jack already listed that is one read per list.
_roll_repairs = 0
_roll_repair_failed = False


def _class_lists_missing() -> bool:
    for _label, list_path, leaf, _weight in CLASS_LISTS:
        pool = _find("ItemPoolDefinition", list_path)
        if pool is None:
            continue
        items = pool.BalancedItems
        n = len(items)
        if not n:
            continue                              # not filled yet: _ensure_class_list_entry waits for that too
        last = items[n - 1].ItmPoolDefinition     # ours goes on the end
        if last is not None and last.Name == leaf:
            continue
        if not any(b.ItmPoolDefinition is not None and b.ItmPoolDefinition.Name == leaf for b in items):
            return True
    return False


def _repair_before_roll(reason: str) -> None:
    global _roll_repairs, _roll_repair_failed
    if not _done:
        return
    try:
        from mods_base import get_pc
        from . import characterslot
        if not characterslot.is_doppelganger_fast(get_pc()) or not _class_lists_missing():
            return
        _ensure_class_lists()                     # logs each entry it adds
        _roll_repairs += 1
        if _roll_repairs <= 8:
            unrealsdk.logging.info(f"{TAG} class mods: lists repaired before a {reason}")
    except Exception:  # noqa: BLE001
        if not _roll_repair_failed:
            _roll_repair_failed = True
            unrealsdk.logging.error(f"{TAG} class mods: repair before a {reason} failed: "
                                    + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.ItemPool:SpawnBalancedInventoryFromPool", Type.PRE)
def _before_pool_roll(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("classmods._before_pool_roll")
    _repair_before_roll("pool roll")


@hook("WillowGame.Behavior_SpawnLoot:ApplyBehaviorToContext", Type.PRE)
def _before_loot_spawn(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("classmods._before_loot_spawn")
    _repair_before_roll("loot spawn")


ALL_HOOKS += (_before_pool_roll, _before_loot_spawn)


# The full check below ran its five parts in one frame, once per map and every minute after: one of the mod's worst
# single frames (characterslot.mesh_tick worst 28.9 ms, doppelperf 2026-09-30). The parts now run one per frame on
# consecutive frames; only the last one acts on what the others found.
_full_stage = 0
_full_found: dict = {}


def _customs_ensure() -> None:
    from . import customs
    try:
        from mods_base import get_pc
        pc = get_pc()
        customs.ensure_defaults_unlocked(pc)
        customs.ensure_unlock_all(pc)
        from . import characterslot
        customs.ensure_pawn_customized(characterslot.character_pawn(pc))
    except Exception:
        pass


def _full_check_step() -> None:
    global _full_stage
    from . import customs
    _t = time.perf_counter()
    stage = _full_stage
    if stage == 1:
        _full_found["reg"] = _registered()
        diag.section("classmods.tick registered?", _t)
    elif stage == 2:
        # The materials left setup() on 2026-09-24 (they are built on demand, see ensure_materials);
        # this tick only ever runs with Jack in play, so ask for them here too. It used to gate the
        # customization re-registration below on _materials_applied(), which setup() no longer makes
        # true, so after another character's preview pruned Jack's list nothing ever put it back and
        # his cliff stand-in had no head or skin to wear (user, 2026-09-25).
        ensure_materials("tick")
        diag.section("classmods.tick materials", _t)
    elif stage == 3:
        _customs_ensure()
        diag.section("classmods.tick customs ensure_*", _t)
    elif stage == 4:
        _full_found["pools"], _full_found["creg"] = _pools_bound(), customs.registered()
        _presentations_ensure()
        diag.section("classmods.tick pools+registered+presentations", _t)
    else:
        _full_stage = 0
        _ensure_class_lists()                    # logs its own adds
        diag.section("classmods.tick class lists", _t)
        reg, pools, creg = _full_found.get("reg"), _full_found.get("pools"), _full_found.get("creg")
        _full_found.clear()
        if reg and pools and creg:
            return
        if reg and pools:                            # only the customization list needs re-adding
            _log("customs: " + customs.register())
            return
        try:
            _log("re-registered: " + setup(force=True))
        except Exception:
            _log("setup failed: " + traceback.format_exc())
        return
    _full_stage = stage + 1


def tick() -> None:
    """From the Jack player tick (after rooting.tick): bind everything once the package is resident,
    retrying every few seconds until it is; afterwards make sure the SKU set is still registered."""
    global _next_try, _full_stage
    if _full_stage:
        _full_check_step()                   # a full check in progress: its next part, this frame
        return
    now = time.monotonic()
    if now < _next_try:
        return
    _next_try = now + (10.0 if _done else 3.0)
    if _done:
        global _full_check_at
        _t = time.perf_counter()
        # the full re-registration checks walk lists and scan objects: once per map (the per-map
        # reset sets _full_check_at back) and every minute after that; the ten-second cadence keeps
        # only the cheap work
        if now < _full_check_at:
            ensure_materials("tick")
            _customs_ensure()
            diag.section("classmods.tick cheap", _t)
            return
        _full_check_at = now + FULL_CHECK_SECONDS
        _full_found.clear()
        _full_stage = 1
        _full_check_step()
        return
    try:
        how = setup(force=_done)
        if _done:
            _log("re-registered: " + how)
    except Exception:
        _log("setup failed: " + traceback.format_exc())


def reset() -> None:
    global _done, _full_stage
    _done = False
    _full_stage = 0                  # a check that was half done belongs to the map that went
    _full_found.clear()
    global _full_check_at, _managers_cache_until
    _full_check_at = 0.0             # a new map: run the full checks on the next tick
    _managers_cache_until = 0.0
    try:
        from . import customs
        customs.invalidate_checks()
    except Exception:
        pass


def status() -> str:
    lines = []
    class_id = _find("PlayerClassIdentifierDefinition", CLASS_ID_PATH)
    if class_id is not None:
        lines.append("pools: " + ", ".join(f"{p}={getattr(class_id, p).Name if getattr(class_id, p) is not None else None}" for p in POOLS))
    d = _find("ClassModDefinition", f"{COM_GROUP}.ClassMod_Doppelganger_CEO")
    lines.append(f"CEO def: {'resident' if d is not None else 'MISSING'}, RequiredPlayerClass={d.RequiredPlayerClass.Name if d is not None and d.RequiredPlayerClass is not None else None}")
    for mgr in _live("AssetLibraryManager"):
        try:
            libs = _main_libraries(mgr)
            lines.append(f"{mgr.Name}: main libraries " + ", ".join(f"{k}={len(v.Sublibraries)} subs (ours: {any('Quince' in str(x) for x in v.Sublibraries)})" for k, v in libs.items()))
        except Exception:
            lines.append(f"{mgr.Name}: unreadable: " + traceback.format_exc().splitlines()[-1][:100])
    return " | ".join(lines)


def give(pc: UObject, leaf: str, level: int) -> str:
    """Spawn one of our COMs at the player's feet through the balance spawner."""
    if leaf == "all":
        return "; ".join(give(pc, l, level) for l in ("common", "uncommon", "rare", "veryrare", "legendary", "slayer", "lobelia", "aster"))
    # a rarity balance rolls the COM type from its part list; the legendary ones pin theirs
    import random
    tiers = {"common": "01_Common", "uncommon": "02_Uncommon", "rare": "03_Rare", "veryrare": "04_VeryRare",
             "legendary": "05_Legendary", "slayer": "06_SlayerOfTerramorphous",
             "lobelia": random.choice(("07_Lobelia_Economist", "07_Lobelia_Antagonist", "07_Lobelia_Protagonist")), "tubby": "07_Lobelia_Economist",
             "economist": "07_Lobelia_Economist", "antagonist": "07_Lobelia_Antagonist", "protagonist": "07_Lobelia_Protagonist",
             "aster": "08_Aster", "conjurer": "08_Aster", "sorcerer": "08_Aster", "projection": "09_Projection",
             "z_legendarydoppelganger": "05_Legendary", "z_slayerofterramorphous": "06_SlayerOfTerramorphous",
             "chronicler": "10_Chronicler"}
    bal_leaf = "BalDef_ClassMod_Doppelganger_" + tiers.get(leaf.lower(), "04_VeryRare")
    if leaf.lower().startswith("pool:"):          # doppelcom give pool:<pool leaf>; the item pool route (what a drop does)
        pool = _find("ItemPoolDefinition", f"{POOL_GROUP}.{leaf[5:]}")
        if pool is None:
            return f"pool {leaf[5:]} not resident"
        try:
            kernel = unrealsdk.find_class("ItemPool").ClassDefaultObject
            ret = kernel.SpawnBalancedInventoryFromPool(Definition=pool, GameStage=level, AwesomeLevel=0, ContextSource=pc.Pawn, SpawnedInventory=[], OuterPoolChance=1.0, GameStageVarianceFormula=None, bInventoryMayDropOnDeath=True)
            ok, spawned = ret if isinstance(ret, tuple) else (ret, [])
            return f"pool {pool.Name} at level {level} -> {ok} " + _drop_and_describe(pc, spawned, None)
        except Exception:
            return "pool spawn failed: " + traceback.format_exc().splitlines()[-1][:160]
    bal = _find("ClassModBalanceDefinition", f"{BALANCE_GROUP}.{bal_leaf}")
    if bal is None:
        return f"{bal_leaf} not resident"
    try:
        kernel = unrealsdk.find_class("ItemPool").ClassDefaultObject
        ret = kernel.SpawnBalancedInventoryFromInventoryBalanceDefinition(InvBalanceDefinition=bal, Quantity=1, GameStage=level, AwesomeLevel=0, ContextSource=pc.Pawn, SpawnedInventory=[])
        ok, spawned = ret if isinstance(ret, tuple) else (ret, [])
        return f"spawned from {bal_leaf} at level {level} -> {ok} " + _drop_and_describe(pc, spawned, bal)
    except Exception:
        return f"spawn failed: " + traceback.format_exc().splitlines()[-1][:160]


def _drop_and_describe(pc: UObject, spawned, bal) -> str:
    try:
        # the spawner only makes the inventory objects; DropFrom turns each into a WillowPickup
        # a couple of metres in front of the player (the same call a pawn's death drops use)
        pawn = pc.Pawn
        import math
        yaw = float(pawn.Rotation.Yaw) * math.pi / 32768.0
        fwd = (math.cos(yaw), math.sin(yaw))
        names = []
        for k, inv in enumerate(spawned or []):
            try:
                dd = inv.DefinitionData
                names.append(f"{dd.ItemDefinition.Name if dd.ItemDefinition is not None else '?'} ({inv.Name}; balance {dd.BalanceDefinition.Name if dd.BalanceDefinition is not None else None}, "
                             f"maker {dd.ManufacturerDefinition.Name if dd.ManufacturerDefinition is not None else None}, alpha {dd.AlphaItemPartDefinition.Name if dd.AlphaItemPartDefinition is not None else None}, "
                             f"prefix {dd.PrefixItemNamePartDefinition.Name if dd.PrefixItemNamePartDefinition is not None else None})")
            except Exception:
                names.append(inv.Name + " (definition data unreadable: " + traceback.format_exc().splitlines()[-1][:80] + ")")
            try:
                loc = unrealsdk.make_struct("Vector", X=pawn.Location.X + fwd[0] * 150 + k * 30, Y=pawn.Location.Y + fwd[1] * 150, Z=pawn.Location.Z + 40)
                vel = unrealsdk.make_struct("Vector", X=fwd[0] * 60, Y=fwd[1] * 60, Z=120)
                pickup = inv.DropFrom(StartLocation=loc, StartVelocity=vel, bTorque=False, Torque=unrealsdk.make_struct("Vector", X=0, Y=0, Z=0), bForceNoRBPhysics=False)
                names[-1] += f" -> {pickup.Name if pickup is not None else 'no pickup'}"
            except Exception:
                names[-1] += " -> DropFrom failed: " + traceback.format_exc().splitlines()[-1][:100]
        if bal is None:
            return str(names)
        try:
            rt = bal.RuntimePartListCollection
            parts = [w.Part.Name if w.Part is not None else None for w in rt.AlphaPartData.WeightedParts] if rt is not None else "no runtime list"
            makers = [m.Manufacturer.Name if m.Manufacturer is not None else None for m in bal.Manufacturers]
            names.append(f"balance runtime alpha parts {parts}; Manufacturers {makers}; ItemPartListCollection {bal.ItemPartListCollection.Name if bal.ItemPartListCollection is not None else None}")
        except Exception:
            names.append("balance introspection failed: " + traceback.format_exc().splitlines()[-1][:100])
        return str(names)
    except Exception:
        return "drop failed: " + traceback.format_exc().splitlines()[-1][:160]


def encode_test(leaf: str, revision: int) -> str:
    """AssetLibraryManager.Encode/Decode round trip for one definition; the same packing the save
    file uses (LIB_TYPE_BITS 4, SKU_ID_BITS 8, then sublibrary/asset bits per LibraryConfigs)."""
    d = _find("ClassModDefinition", f"{COM_GROUP}.ClassMod_Doppelganger_{leaf}")
    if d is None:
        return f"{leaf} not resident"
    out = []
    for mgr in _live("AssetLibraryManager"):
        try:
            code = int(mgr.Encode(Obj=d, SKUID=0))
            back = mgr.Decode(EncodedObj=code, Revision=revision, SKUID=0, DecodedResult=None)
            gaige = _find("ClassModDefinition", "GD_Tulip_ClassMods.A_Item_Mechromancer.ClassMod_Mechromancer_Roboteer")
            ref = int(mgr.Encode(Obj=gaige, SKUID=2)) if gaige is not None else None
            soldier = _find("ClassModDefinition", "GD_ClassMods.A_Item_Soldier.ClassMod_Soldier_Rifleman")
            ref2 = int(mgr.Encode(Obj=soldier, SKUID=0)) if soldier is not None else None
            out.append(f"{mgr.Name}: {d.Name} -> {code} (0x{code & 0xffffffff:08x}) -> {back}; Gaige's Roboteer -> {ref}; Axton's Rifleman -> {ref2}")
        except Exception:
            out.append(f"{mgr.Name}: " + traceback.format_exc().splitlines()[-1][:160])
    return "; ".join(out) or "no manager"


_probing = False


def probe(pc: UObject) -> str:
    """Which gate refuses the COM: the class requirement (ItemDefinition.PlayerClassRequirementMet, native)
    or the DLC one (IItemCardable.IsDLCRequirementMet -> DownloadableItemSetDefinition.CanUse, native).
    Our own hooks step aside while this runs so the native answers show."""
    global _probing
    lines = []
    d = _find("ClassModDefinition", f"{COM_GROUP}.ClassMod_Doppelganger_CEO")
    item_set = _find("DownloadableItemSetDefinition", f"GD_Doppelganger_Package.{ITEM_SET_NAME}")
    class_id = _find("PlayerClassIdentifierDefinition", CLASS_ID_PATH)
    _probing = True
    try:
        try:
            lines.append(f"pc.PlayerClass={pc.PlayerClass._path_name() if pc.PlayerClass is not None else None}; "
                         f"PRI class id={pc.PlayerReplicationInfo.CharacterNameIdDef.CharacterClassId._path_name() if pc.PlayerReplicationInfo.CharacterNameIdDef is not None else None}")
        except Exception:
            lines.append("player class: " + traceback.format_exc().splitlines()[-1][:100])
        if d is not None:
            try:
                lines.append(f"CEO.RequiredPlayerClass={d.RequiredPlayerClass._path_name() if d.RequiredPlayerClass is not None else None} (same object as ours: {d.RequiredPlayerClass == class_id})")
                lines.append(f"CEO.PlayerClassRequirementMet={d.PlayerClassRequirementMet(WillowPC=pc)}")
            except Exception:
                lines.append("class requirement: " + traceback.format_exc().splitlines()[-1][:120])
        if item_set is not None:
            for name, call in (("CanUse", lambda: item_set.CanUse(Controller=pc)), ("IsLicensed", lambda: item_set.IsLicensed()),
                               ("IsInstalled", lambda: item_set.IsInstalled()), ("CanConsume", lambda: item_set.CanConsume()),
                               ("GetDLCRestrictedMessage", lambda: item_set.GetDLCRestrictedMessage(bShort=False))):
                try:
                    lines.append(f"item set {name}={call()}")
                except Exception:
                    lines.append(f"item set {name}: " + traceback.format_exc().splitlines()[-1][:100])
            from . import characterslot
            mgr = characterslot._get_dlc_manager()
            if mgr is not None:
                for name, call in (("IsContentLicensed", lambda: mgr.IsContentLicensed(Controller=pc, DownloadableContentDef=item_set)),
                                   ("IsContentInstalled", lambda: mgr.IsContentInstalled(DownloadableContentDef=item_set)),
                                   ("IsPackageFullyLicensed", lambda: mgr.IsPackageFullyLicensed(DownloadablePackageDef=item_set.PackageDef)),
                                   ("IsPackageFullyInstalled", lambda: mgr.IsPackageFullyInstalled(DownloadablePackageDef=item_set.PackageDef))):
                    try:
                        lines.append(f"manager {name}={call()}")
                    except Exception:
                        lines.append(f"manager {name}: " + traceback.format_exc().splitlines()[-1][:100])
        # a COM of ours in the world or backpack
        for inv in unrealsdk.find_all("WillowClassMod"):
            try:
                if inv.Name.startswith("Default__"):
                    continue
                idef = inv.DefinitionData.ItemDefinition
                if idef is None or not idef._path_name().startswith(COM_GROUP):
                    continue
                lines.append(f"{inv.Name} ({idef.Name}): CanBeUsedBy={inv.CanBeUsedBy(Other=pc.Pawn)} IsPlayerRestricted={inv.IsPlayerRestricted(PawnToCheck=pc.Pawn)} "
                             f"IsDLCRequirementMet={inv.IsDLCRequirementMet(Other=pc.Pawn)} msg={inv.GetDLCRestrictedMessage(bShort=False, Other=pc.Pawn)!r} "
                             f"LastCanBeUsedByResult={int(inv.LastCanBeUsedByResult)} DlcItemSet={inv.DefinitionData.BalanceDefinition.DlcItemSet.Name if inv.DefinitionData.BalanceDefinition is not None and inv.DefinitionData.BalanceDefinition.DlcItemSet is not None else None}")
                break
            except Exception:
                lines.append(f"{inv.Name}: " + traceback.format_exc().splitlines()[-1][:120])
                break
    finally:
        _probing = False
    return " | ".join(lines)


def mesh_rotation(pitch: float, yaw: float, roll: float) -> str:
    """Try a RotOrigin on the pocket-watch SkeletalMesh (applied by the engine everywhere the mesh
    is used: pickups, chests, the card). Runtime only; the package bakes the value that looks right."""
    mesh = unrealsdk.find_object("SkeletalMesh", COM_MESH)
    before = mesh.RotOrigin
    before_txt = f"({before.Pitch}, {before.Yaw}, {before.Roll})"
    mesh.RotOrigin = unrealsdk.make_struct("Rotator", Pitch=_deg_to_unreal(pitch), Yaw=_deg_to_unreal(yaw), Roll=_deg_to_unreal(roll))
    after = mesh.RotOrigin
    return f"{COM_MESH}.RotOrigin {before_txt} -> ({after.Pitch}, {after.Yaw}, {after.Roll}); spawn a new one (doppelcom give) to see it"


def ui_rotation(pitch: float, yaw: float, roll: float) -> str:
    n = 0
    for leaf in COMS:
        d = _find("ClassModDefinition", f"{COM_GROUP}.ClassMod_Doppelganger_{leaf}")
        if d is None:
            continue
        d.UIMeshRotation = unrealsdk.make_struct("Rotator", Pitch=_deg_to_unreal(pitch), Yaw=_deg_to_unreal(yaw), Roll=_deg_to_unreal(roll))
        n += 1
    return f"UIMeshRotation ({_deg_to_unreal(pitch)}, {_deg_to_unreal(yaw)}, {_deg_to_unreal(roll)}) on {n} definitions; reopen the inventory"


SKILL_GRADE_ATTRS = "Quince_Doppel_FreeEnterprise.SkillGradeModifiers."
CONJURER_PARTS = ("00_TN", "01_LN", "01_CN", "01_LG", "01_CG", "01_NG", "01_LE", "01_CE", "01_NE")
_card_fixes_logged = False


def _card_fixes() -> str:
    """Definition edits the card and the stats need (2026-09-25), applied at every setup:

    - Conjurer (all nine alignment definitions): Absolute Advantage -> High Frequency Trading, by
      design. A saved Conjurer follows, since its skills live on the definition, not the item.
    - Conjurer is shown as "Sorcerer" (user, 2026-09-25): the nine alignment name parts' PartName.
      Only the text changes; the objects keep their names, since a saved item stores its name part
      as an index into our parts sorted by path (_prefix_parts) and a rename would re-point saves.
    - Projection: the accuracy line is Hyperion guns only, like its damage line (the Holodome
      design: +Hyperion gun damage, +Hyperion gun accuracy). The slot and the card line both lacked
      the constraint, so it read, and applied, as plain accuracy.
    - Projection: both stat slots run as a skill. They shipped with bRunEffectsAsSkill False, which
      applies the modifier once at equip with no weapon to test the Hyperion constraint against, so
      neither bonus reached a gun (user, 2026-09-25: card right, stats absent). Every gun damage,
      spread and accuracy slot on BL2's own 44 class mods runs as a skill, constrained or not.
    - Projection's accuracy line is the spread stat only. Accuracy skills scale the pool minimum,
      the pool maximum and spread together, and a Hyperion gun's resting crosshair is the maximum,
      but an effect ADDED to AttributeSlotEffects at runtime never reaches the item: three tries
      (PrimaryStatBonus02_Offhand, a second PrimaryStatBonus02, StatPenalty) all left the item on
      its five packaged slots (doppelcom acc, 2026-09-25), while in-place edits of existing entries
      (bRunEffectsAsSkill, ConstraintAttribute) do apply. A new stat needs the package or a skill.
    - Projection: so the accuracy line is the accuracy MAXIMUM, edited in place on the existing
      PrimaryStatBonus02 entry and its card line (user's choice, 2026-09-25). A Hyperion gun starts
      at the maximum and tightens while firing, so this is the resting crosshair; spread's tighter
      grouping is given up for it. BL2 has class-mod card text only for the accuracy MINIMUM
      (ClassMods_Only.AttrPresent_AccuracyMinValue, sign flipped so a reduction reads "+X%"); a copy
      of it for the maximum goes into ClassModOverridePresentationList."""
    notes = []
    renamed = 0
    for leaf in CONJURER_PARTS:
        part = _find("ItemNamePartDefinition", f"{PREFIX_GROUP}.Prefix_Conjurer_{leaf}")
        if part is None:
            continue
        try:
            name = str(part.PartName)
            if "Conjurer" in name:
                part.PartName = name.replace("Conjurer", "Sorcerer")
                renamed += 1
        except Exception:
            notes.append(f"Prefix_Conjurer_{leaf}: " + traceback.format_exc().splitlines()[-1][:100])
    if renamed:
        notes.append(f"Conjurer shown as Sorcerer on {renamed} name part(s)")
    hft = _find("AttributeDefinition", SKILL_GRADE_ATTRS + "HighFrequencyTrading")
    for leaf in COMS:
        if not leaf.startswith("Conjurer"):
            continue
        d = _find("ClassModDefinition", f"{COM_GROUP}.ClassMod_Doppelganger_{leaf}")
        if d is None or hft is None:
            continue
        try:
            slots = d.AttributeSlotEffects
            for i in range(len(slots)):
                e = slots[i]
                a = e.AttributeToModify
                if a is not None and a.Name == "AbsoluteAdvantage":
                    e.AttributeToModify = hft
                    slots[i] = e
                    notes.append(f"{leaf}: Absolute Advantage -> High Frequency Trading")
        except Exception:
            notes.append(f"{leaf}: " + traceback.format_exc().splitlines()[-1][:100])
    d = _find("ClassModDefinition", f"{COM_GROUP}.ClassMod_Doppelganger_Projection")
    if d is not None:
        try:
            slots = d.AttributeSlotEffects
            hyperion = None
            for i in range(len(slots)):
                if str(slots[i].SlotName) == "PrimaryStatBonus":
                    hyperion = slots[i].ConstraintAttribute
            for i in range(len(slots)):
                e = slots[i]
                if str(e.SlotName) in ("PrimaryStatBonus", "PrimaryStatBonus02") and not e.bRunEffectsAsSkill:
                    e.bRunEffectsAsSkill = True
                    slots[i] = e
                    notes.append(f"Projection: {e.SlotName} runs as a skill")
            if hyperion is not None:
                for i in range(len(slots)):
                    e = slots[i]
                    if str(e.SlotName) == "PrimaryStatBonus02" and e.ConstraintAttribute is None:
                        e.ConstraintAttribute = hyperion
                        slots[i] = e
                        notes.append("Projection: accuracy slot -> Hyperion guns only")
                ui = d.UIStatList
                for i in range(len(ui)):
                    e = ui[i]
                    if e.Attribute is not None and e.Attribute.Name == "WeaponSpread" and e.ConstraintAttribute is None:
                        e.ConstraintAttribute = hyperion
                        ui[i] = e
                        notes.append("Projection: accuracy card line -> Hyperion")
            acc_max = (_find("ResourcePoolAttributeDefinition", "D_Attributes.AccuracyResourcePool.AccuracyMaxValue")
                       or _find("AttributeDefinition", "D_Attributes.AccuracyResourcePool.AccuracyMaxValue"))
            if acc_max is not None:
                for i in range(len(slots)):
                    e = slots[i]
                    if (str(e.SlotName) == "PrimaryStatBonus02" and e.AttributeToModify is not None
                            and e.AttributeToModify.Name == "WeaponSpread"):
                        e.AttributeToModify = acc_max
                        slots[i] = e
                        notes.append("Projection: accuracy slot WeaponSpread -> AccuracyMaxValue")
                ui = d.UIStatList
                for i in range(len(ui)):
                    e = ui[i]
                    if e.Attribute is not None and e.Attribute.Name == "WeaponSpread":
                        e.Attribute = acc_max
                        ui[i] = e
                        notes.append("Projection: accuracy card line WeaponSpread -> AccuracyMaxValue")
                notes.append(_accuracy_max_card_text(acc_max))
        except Exception:
            notes.append("Projection: " + traceback.format_exc().splitlines()[-1][:100])
    # The card prints a constrained line's qualifier from the CONSTRAINT attribute's presentation
    # ("+X% Sniper Rifle Damage" comes from AttrPresent_Weapon_Is_Sniper_Rifle, Description
    # 'Sniper Rifle'). BL2 ships one for every weapon type and none for a manufacturer, so
    # Projection's Hyperion lines read as plain gun damage and accuracy.
    try:
        lst = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.DefaultPresentationList")
        attr = _find("AttributeDefinition", "D_Attributes.WeaponManufacturer.Weapon_Is_Hyperion")
        if lst is not None and attr is not None:
            have = any(x is not None and x.Attribute is not None and x.Attribute.Name == "Weapon_Is_Hyperion" for x in lst.Attributes)
            if not have:
                pres = _construct("AttributePresentationDefinition", _find("Package", "Transient"), "AttrPresent_Weapon_Is_Hyperion_Doppel")
                pres.Attribute = attr
                pres.Description = "Hyperion"
                lst.Attributes.append(pres)
                notes.append("presentation for Weapon_Is_Hyperion added ('Hyperion')")
    except Exception:
        notes.append("Hyperion presentation: " + traceback.format_exc().splitlines()[-1][:100])
    return "card fixes: " + ("; ".join(notes) if notes else "already applied")


def _accuracy_max_card_text(acc_max) -> str:
    """A class-mod card entry for the accuracy maximum: BL2's class-mod one for the minimum
    (description 'Accuracy', sign flipped so a reduction reads as a bonus) with the attribute swapped."""
    lst = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.ClassModOverridePresentationList")
    src = _find("AttributePresentationDefinition", "GD_AttributePresentation.ClassMods_Only.AttrPresent_AccuracyMinValue")
    if lst is None or src is None:
        return f"accuracy-max card text skipped (list {lst is not None}, template {src is not None})"
    try:
        if any(x is not None and x.Attribute is not None and x.Attribute.Name == "AccuracyMaxValue" for x in lst.Attributes):
            return "accuracy-max card text already present"
        pres = _construct("AttributePresentationDefinition", _find("Package", "Transient"), "AttrPresent_ClassMod_AccuracyMaxValue_Doppel")
        for f in ("Description", "NoConstraintText", "Prefix", "Suffix", "BasePriority", "bBiggerIsBetter",
                  "bDontDisplayNumber", "bDisplayPercentAsFloat", "bIncludeSuffixInTranslation",
                  "bIncludePrefixInTranslation", "bEnableTextColor", "RoundingMode", "SignStyle", "Icon"):
            try:
                setattr(pres, f, getattr(src, f))
            except Exception:  # noqa: BLE001
                pass
        pres.Attribute = acc_max
        lst.Attributes.append(pres)
        return "accuracy-max card text added (sign flipped, as BL2's class-mod accuracy line)"
    except Exception:
        return "accuracy-max card text: " + traceback.format_exc().splitlines()[-1][:100]


def slots_report(pc) -> list:
    """Every Jack class mod the player carries: which attribute slots its rolled parts switch on
    (a part's AttributeSlotUpgrades), against the slots its definition defines. A card stat is
    missing when its slot is defined but no rolled part upgrades it - the definition alone does
    nothing (Slayer's max health, Projection's accuracy; audit of 2026-09-25)."""
    out = []
    items = []
    try:
        inv = pc.GetPawnInventoryManager()
        seen = set()
        for it in list(unrealsdk.find_all("WillowClassMod")):
            try:
                if it.Name.startswith("Default__") or it.Owner is None:
                    continue
                d = it.DefinitionData.ItemDefinition
                if d is None or "Doppelganger" not in d.Name:
                    continue
                key = it._path_name()
                if key not in seen:
                    seen.add(key)
                    items.append(it)
            except Exception:
                continue
    except Exception:
        return ["could not read the inventory: " + traceback.format_exc().splitlines()[-1]]
    if not items:
        return ["no Jack class mods on the player or in the backpack"]
    for it in items:
        dd = it.DefinitionData
        d = dd.ItemDefinition
        defined = []
        try:
            for e in d.AttributeSlotEffects:
                a = e.AttributeToModify
                defined.append((str(e.SlotName), a.Name if a is not None else "None"))
        except Exception:
            pass
        upgraded = {}
        partnames = []
        for field in ("AlphaItemPartDefinition", "BetaItemPartDefinition", "GammaItemPartDefinition", "DeltaItemPartDefinition",
                      "EpsilonItemPartDefinition", "ZetaItemPartDefinition", "EtaItemPartDefinition", "ThetaItemPartDefinition",
                      "MaterialItemPartDefinition"):
            try:
                part = getattr(dd, field)
            except Exception:
                continue
            if part is None:
                continue
            partnames.append(f"{field[:-18]}={part.Name}")
            try:
                for u in part.AttributeSlotUpgrades:
                    upgraded[str(u.SlotName)] = upgraded.get(str(u.SlotName), 0) + int(u.GradeIncrease)
            except Exception:
                pass
        bal = dd.BalanceDefinition
        out.append(f"{d.Name} (balance {bal.Name if bal is not None else None})")
        out.append(f"   parts: {', '.join(partnames) or 'none'}")
        for slot, attr in defined:
            state = f"ON (+{upgraded[slot]} grade)" if slot in upgraded else "OFF - no rolled part upgrades this slot"
            out.append(f"   {slot:22s} {attr:40s} {state}")
        extra = [k for k in upgraded if k not in {s_ for s_, _ in defined}]
        if extra:
            out.append(f"   parts also upgrade slots the definition lacks: {extra}")
    return out


ACC_ATTRS = (
    ("WeaponDamage", ("AttributeDefinition",), "D_Attributes.Weapon.WeaponDamage"),
    ("WeaponSpread", ("AttributeDefinition",), "D_Attributes.Weapon.WeaponSpread"),
    ("AccuracyMinValue", ("ResourcePoolAttributeDefinition", "AttributeDefinition"), "D_Attributes.AccuracyResourcePool.AccuracyMinValue"),
    ("AccuracyMaxValue", ("ResourcePoolAttributeDefinition", "AttributeDefinition"), "D_Attributes.AccuracyResourcePool.AccuracyMaxValue"),
    ("Weapon_Is_Hyperion", ("AttributeDefinition",), "D_Attributes.WeaponManufacturer.Weapon_Is_Hyperion"),
)


def accuracy_report(pc) -> list:
    """doppelcom acc: the equipped gun's live attribute values (GetValue, bonuses in) against their
    base (GetBaseValue, bonuses out). Read-only. Run it with a class mod on and off: a bonus that
    reaches the gun moves 'live' and leaves 'base'. WeaponDamage is the control (Projection's
    Hyperion damage was confirmed working, 2026-09-25)."""
    out = []
    try:
        weapon = pc.Pawn.Weapon
    except Exception:  # noqa: BLE001
        weapon = None
    if weapon is None:
        return ["no weapon equipped"]
    try:
        maker = weapon.DefinitionData.ManufacturerDefinition
        out.append(f"weapon {weapon.Name} ({maker.Name if maker is not None else '?'})")
    except Exception:  # noqa: BLE001
        out.append(f"weapon {weapon.Name}")
    for label, classes, path in ACC_ATTRS:
        attr = None
        for cls in classes:
            attr = _find(cls, path)
            if attr is not None:
                break
        if attr is None:
            out.append(f"   {label:20s} attribute not found")
            continue
        for src_name, src in (("weapon", weapon), ("pawn", pc.Pawn)):
            try:
                live = attr.GetValue(ContextSource=src)
                base = attr.GetBaseValue(ContextSource=src)
                live_v, ctx = (live[0], live[1]) if isinstance(live, tuple) else (live, None)
                base_v = base[0] if isinstance(base, tuple) else base
                out.append(f"   {label:20s} from {src_name:6s} live {live_v:10.4f}  base {base_v:10.4f}  "
                           f"x{(live_v / base_v) if base_v else float('nan'):.3f}  context {ctx.Name if ctx is not None else None}")
            except Exception:  # noqa: BLE001
                out.append(f"   {label:20s} from {src_name:6s} " + traceback.format_exc().splitlines()[-1][:90])
    out += _com_slot_state(pc)
    return out


def _com_slot_state(pc) -> list:
    """The item's own copy of its slots (WillowInventory.AttributeSlots, built from the definition by
    InitializeAttributeSlots) and the runtime skill that carries the run-as-skill ones: whether an
    effect added to the definition made it onto the item, at what grade and value, and into the skill."""
    def nm(o):
        return o.Name if o is not None else None
    out = []
    try:
        mods = [it for it in unrealsdk.find_all("WillowClassMod")
                if not it.Name.startswith("Default__") and it.Owner is not None
                and it.DefinitionData.ItemDefinition is not None and "Doppelganger" in it.DefinitionData.ItemDefinition.Name]
    except Exception:  # noqa: BLE001
        return ["class mods unreadable: " + traceback.format_exc().splitlines()[-1][:90]]
    for it in mods:
        d = it.DefinitionData.ItemDefinition
        out.append(f"class mod {d.Name} ({it.Name}) equipped={getattr(it, 'bEquipped', '?')}")
        try:
            for sl in it.AttributeSlots:
                if str(sl.SlotName) == "None":
                    continue
                out.append(f"   slot {str(sl.SlotName):26s} {nm(sl.AttributeToModify)!s:36s} con={nm(sl.ConstraintAttribute)} "
                           f"grade={sl.EffectGrade} value={sl.ComputedModifierValue:.4f} active={sl.bActivated} "
                           f"skill={sl.bRunEffectsAsSkill} ext={sl.bExternalSlot}")
        except Exception:  # noqa: BLE001
            out.append("   slots unreadable: " + traceback.format_exc().splitlines()[-1][:90])
        try:
            sk = it.RuntimeAttributeSlotSkill
            out.append(f"   runtime skill: {sk._path_name() if sk is not None else None}")
            if sk is not None:
                for e in sk.SkillEffectDefinitions:
                    bits = []
                    for f in ("AttributeToModify", "ConstraintAttribute", "EffectTarget", "TargetContext", "ModifierType"):
                        try:
                            v = getattr(e, f)
                            bits.append(f"{f}={nm(v) if hasattr(v, 'Name') else v}")
                        except Exception:  # noqa: BLE001
                            pass
                    try:
                        bits.append(f"base={e.BaseModifierValue.BaseValueConstant:.4f}")
                    except Exception:  # noqa: BLE001
                        pass
                    out.append("      effect " + " ".join(bits))
        except Exception:  # noqa: BLE001
            out.append("   runtime skill unreadable: " + traceback.format_exc().splitlines()[-1][:90])
    return out


ROLL_ALIASES = {
    # the tubby ("chubby") drop: the 20% uniques pool of GD_Itempools.ListDefs.ChubbyEnemyGunsAndGear,
    # which Gearbox's hotfixes extend with the UVHM-pack-2 legendary class mods (nothing in the files)
    "tubby": "GD_Itempools.Runnables.Pool_ChubbieUniques",
    # that pack's class-mod pool: empty on disk like BL2's own rarity pools, filled per player class
    # (the class id's LobeliaClassMods, Jack's Pool_ClassMod_Doppelganger_07_Lobelia)
    "lobelia": "GD_Lobelia_Itempools.ClassModPools.Pool_ClassMod_Lobelia_All",
    "legendary": "GD_Itempools.ClassModPools.Pool_ClassMod_06_Legendary",
    "aster": "GD_Aster_ItemPools.ClassModPools.Pool_ClassMod_00_Aster",      # Tina's alignment class mods
}


_OBJECT_FIELDS = {"Class", "Name", "Outer", "ObjectFlags", "ObjectArchetype", "HashNext", "HashOuterNext", "StateFrame",
                  "Linker", "LinkerIndex", "NetIndex", "VfTableObject", "ObjectInternalInteger"}


def _fields(obj) -> list:
    """Every non-callable property of obj as 'name=value' (values cut at 1500 characters)."""
    out = []
    for name in sorted(n for n in dir(obj) if not n.startswith("_") and n not in _OBJECT_FIELDS):
        try:
            v = getattr(obj, name)
        except Exception:
            continue
        if callable(v):
            continue
        out.append(f"{name}={str(v)[:1500]}")
    return out


def _refs(value) -> list:
    """UObjects directly held by a property value (an object, an array, a struct one level down)."""
    found = []

    def take(v):
        if isinstance(v, UObject):
            found.append(v)
        elif isinstance(v, WrappedStruct):
            for n in dir(v):
                if not n.startswith("_"):
                    try:
                        take(getattr(v, n))
                    except Exception:
                        pass
        elif hasattr(v, "__iter__") and not isinstance(v, (str, bytes)):
            try:
                for x in v:
                    take(x)
            except Exception:
                pass
    take(value)
    return found


def cond_report(pool_path: str) -> list:
    """doppelcom cond: the weights behind a pool's entries. The tubby legendary list weights each class's
    pool through an AttributeInitializationDefinition the game builds at runtime (none in the files);
    this dumps them and every attribute / resolver they reach, to see what each one tests."""
    pool_path = ROLL_ALIASES.get(pool_path.lower(), pool_path)
    pool = _find("ItemPoolDefinition", pool_path)
    if pool is None:
        return [f"{pool_path}: not resident"]
    out, seen, queue = [], set(), []
    for b in pool.BalancedItems:
        init = b.Probability.InitializationDefinition
        name = b.ItmPoolDefinition.Name if b.ItmPoolDefinition else (b.InvBalanceDefinition.Name if b.InvBalanceDefinition else None)
        out.append(f"entry {name}: init {init._path_name() if init else None}")
        if init is not None:
            queue.append((init, 0))
    while queue:
        obj, depth = queue.pop(0)
        path = obj._path_name()
        if path in seen or depth > 4:
            continue
        seen.add(path)
        out.append(f"{'  ' * depth}{path} [{obj.Class.Name}]")
        for line in _fields(obj):
            out.append(f"{'  ' * depth}   {line}")
            fname = line.split("=", 1)[0]
            try:
                for r in _refs(getattr(obj, fname)):
                    rp = r._path_name()
                    # follow the runtime objects and attribute machinery, not whole packages of content
                    if rp not in seen and ("Attribute" in r.Class.Name or "Resolver" in r.Class.Name
                                           or "Initialization" in r.Class.Name or "Transient" in rp):
                        queue.append((r, depth + 1))
            except Exception:
                pass
    return out


def _attr_value(attr, context) -> str:
    if attr is None:
        return "-"
    try:
        ret = attr.GetValue(ContextSource=context)
        val = ret[0] if isinstance(ret, tuple) else ret
        return f"{float(val):g}"
    except Exception:
        return "err " + traceback.format_exc().splitlines()[-1][:80]


def weights_report(pc, pool_path: str) -> list:
    """doppelcom weights: what each entry of a pool weighs for this player, term by term. The tubby
    legendary list's entries are weighted by a class check (multiplier) times a class drop weight
    (level); this evaluates both, and the whole entry, with the player controller, the pawn and no
    context, so the vanilla weighting can be measured on a stock character and on Jack."""
    pool_path = ROLL_ALIASES.get(pool_path.lower(), pool_path)
    pool = _find("ItemPoolDefinition", pool_path)
    if pool is None:
        return [f"{pool_path}: not resident"]
    try:
        evaluator = unrealsdk.find_class("AttributeInitializationDefinition").ClassDefaultObject
    except Exception:
        evaluator = None
    pawn = pc.Pawn
    try:
        me = pc.PlayerClass.Name if pc.PlayerClass is not None else None
    except Exception:
        me = "?"
    out = [f"{pool.Name} for a {me} player (values: controller / pawn / no context)"]
    first = True
    for b in pool.BalancedItems:
        name = b.ItmPoolDefinition.Name if b.ItmPoolDefinition else (b.InvBalanceDefinition.Name if b.InvBalanceDefinition else None)
        init = b.Probability.InitializationDefinition
        total = []
        for ctx in (pc, pawn, None):
            try:
                ret = evaluator.EvaluateInitializationData(InitializationData=b.Probability, ContextSource=ctx)
                total.append(f"{float(ret[0] if isinstance(ret, tuple) else ret):g}")
            except Exception:
                total.append("err")
        line = f"{name}: weight {' / '.join(total)}"
        if init is not None:
            try:
                f = init.ValueFormula
                mult = f.Multiplier.BaseValueAttribute
                lvl = f.Level.BaseValueAttribute
                line += (f"; class check {' / '.join(_attr_value(mult, c) for c in (pc, pawn, None))}"
                         f"; drop weight {' / '.join(_attr_value(lvl, c) for c in (pc, pawn, None))}")
                if first:
                    first = False
                    out.append(f"   formula ({init.Name}): {str(f)[:1500]}")
            except Exception:
                line += "; terms unreadable: " + traceback.format_exc().splitlines()[-1][:80]
        out.append("   " + line)
    return out


def roll_report(pc, pool_path: str, times: int, level: int, context: str = "pawn", quiet: bool = False) -> list:
    """doppelcom roll: roll an item pool through the ItemPool kernel. context "pawn" rolls with the
    player's pawn as the context (class-mod pools resolve through the players' class ids, and the tubby
    list's class check then zeroes every other class); "none" rolls with no context, as a kill most
    likely does (the class check counts as 1, leaving the class drop weights). One roll drops what
    comes out in front of the player; more rolls only count it (by definition) and destroy it."""
    pool_path = ROLL_ALIASES.get(pool_path.lower(), pool_path)
    pool = _find("ItemPoolDefinition", pool_path) or _find("KeyedItemPoolDefinition", pool_path)
    if pool is None:
        return [f"{pool_path}: not resident (its DLC not installed or not loaded yet)"]
    try:
        kernel = unrealsdk.find_class("ItemPool").ClassDefaultObject
    except Exception:
        return ["no ItemPool kernel"]
    out = []
    try:
        items = [f"{(b.ItmPoolDefinition or b.InvBalanceDefinition).Name if (b.ItmPoolDefinition or b.InvBalanceDefinition) else None}"
                 for b in pool.BalancedItems]
        if not quiet:
            out.append(f"{pool.Name}: {len(items)} entries now {items[:12]}")
            for name, b in list(zip(items, pool.BalancedItems))[:12]:
                out.append(f"   {name}: {_describe_probability(b.Probability)}")
    except Exception:
        out.append(f"{pool.Name}: entries unreadable")
    source = pc.Pawn if context == "pawn" else pc if context == "pc" else None
    tally = {}
    empty = 0
    for n in range(times):
        ret = kernel.SpawnBalancedInventoryFromPool(Definition=pool, GameStage=level, AwesomeLevel=0, ContextSource=source,
                                                    SpawnedInventory=[], OuterPoolChance=1.0, GameStageVarianceFormula=None,
                                                    bInventoryMayDropOnDeath=True)
        ok, spawned = ret if isinstance(ret, tuple) else (ret, [])
        spawned = list(spawned or [])
        if not spawned:
            empty += 1
        if times == 1:
            out.append("dropped: " + _drop_and_describe(pc, spawned, None))
            continue
        for inv in spawned:
            try:
                d = inv.DefinitionData.ItemDefinition or getattr(inv.DefinitionData, "WeaponTypeDefinition", None)
                key = d.Name if d is not None else inv.Class.Name
            except Exception:
                key = inv.Class.Name
            tally[key] = tally.get(key, 0) + 1
            try:
                inv.Destroy()
            except Exception:
                pass
    if times > 1:
        jack = sum(v for k, v in tally.items() if "Doppelganger" in k)
        coms = sum(v for k, v in tally.items() if k.startswith("ClassMod"))
        out.append(f"{pool.Name}, {times} rolls at level {level}, context {context}: {empty} gave nothing; class mods {coms}, Jack's {jack}")
        for k, v in sorted(tally.items(), key=lambda kv: -kv[1])[:20]:
            out.append(f"   {v:4d}  {k}")
    return out


LOBELIA_ITEM_SET = "GD_LobeliaPackageDef.CustomItemSetDef_Lobelia"


def tubbycheck_report(pc, level: int) -> list:
    """doppelcom tubbycheck: why a class's tubby legendaries do or do not come out. The stock balances
    carry DlcItemSet CustomItemSetDef_Lobelia (the native licence gate); this asks the gate for this
    player, then rolls the legendary list with the pawn and with no context, rolls this class's own
    Lobelia pool directly, and rolls the tubby pool with no context."""
    out = [f"player class {pc.PlayerClass.Name if pc.PlayerClass is not None else None}, level {level}"]
    bits = []
    for name, call in (("playthrough", lambda: pc.GetCurrentPlaythrough()),
                       ("map", lambda: unrealsdk.find_all("WorldInfo")[-1].GetMapName(bIncludePrefix=False)),
                       ("region stage", lambda: pc.GetCurrentRegionGameStage() if hasattr(pc, "GetCurrentRegionGameStage") else "n/a")):
        try:
            bits.append(f"{name}={call()}")
        except Exception:
            bits.append(f"{name}=err")
    out.append(" ".join(bits))
    item_set = _find("DownloadableItemSetDefinition", LOBELIA_ITEM_SET) or _find("DownloadableContentDefinition", LOBELIA_ITEM_SET)
    if item_set is None:
        out.append(f"{LOBELIA_ITEM_SET}: not found")
    else:
        bits = []
        for name, call in (("CanUse", lambda: item_set.CanUse(Controller=pc)), ("IsLicensed", lambda: item_set.IsLicensed()),
                           ("IsInstalled", lambda: item_set.IsInstalled())):
            try:
                bits.append(f"{name}={call()}")
            except Exception:
                bits.append(f"{name}=err")
        try:
            pkg = item_set.PackageDef
            bits.append(f"package {pkg.Name if pkg else None} id {int(pkg.PackageId) if pkg else None}")
        except Exception:
            pass
        out.append(f"{item_set.Name} [{item_set.Class.Name}]: " + " ".join(bits))
    for ctx in ("pawn", "none"):
        out += roll_report(pc, "lobelia", 60, level, ctx, quiet=True)
    # this class's own pool, straight (the entry whose class check is 1 for this player)
    pool = _find("ItemPoolDefinition", LOBELIA_ALL)
    own = None
    if pool is not None:
        for b in pool.BalancedItems:
            init = b.Probability.InitializationDefinition
            try:
                mult = init.ValueFormula.Multiplier.BaseValueAttribute if init is not None else None
                ret = mult.GetValue(ContextSource=pc) if mult is not None else 0
                if float(ret[0] if isinstance(ret, tuple) else ret) > 0 and b.ItmPoolDefinition is not None:
                    own = b.ItmPoolDefinition._path_name()
                    break
            except Exception:
                pass
    if own is None:
        out.append("own Lobelia pool: none matched this player")
    else:
        out += roll_report(pc, own, 10, level, "pawn", quiet=True)
        # the gate test: the Lobelia pools carry MinGameStageRequirement GameStage_62 (a constant 62); if
        # the kernel checks it against the area's game stage rather than the stage passed in, a Normal or
        # TVHM character gets nothing. Cleared for these rolls only, then put back.
        own_pool = _find("ItemPoolDefinition", own)
        saved = own_pool.MinGameStageRequirement if own_pool is not None else None
        if own_pool is not None and saved is not None:
            try:
                own_pool.MinGameStageRequirement = None
                out.append(f"gate test: {own_pool.Name}.MinGameStageRequirement cleared for 10 rolls")
                out += roll_report(pc, own, 10, level, "pawn", quiet=True)
            finally:
                own_pool.MinGameStageRequirement = saved
            out.append(f"gate test: restored ({own_pool.MinGameStageRequirement.Name if own_pool.MinGameStageRequirement else None})")
    out += roll_report(pc, "tubby", 100, level, "none", quiet=True)
    out += weights_report(pc, "lobelia")
    # each stock legendary straight from its balance, past every pool
    try:
        kernel = unrealsdk.find_class("ItemPool").ClassDefaultObject
    except Exception:
        kernel = None
    for cls in ("Assassin", "Merc", "Siren", "Soldier", "Mechromancer", "Psycho"):
        bal = _find("ClassModBalanceDefinition", f"GD_Lobelia_ItemGrades.ClassMods.BalDef_ClassMod_Lobelia_{cls}_05_Legendary")
        if bal is None or kernel is None:
            out.append(f"balance {cls}: not found")
            continue
        got = []
        for source in (pc.Pawn, None):
            try:
                ret = kernel.SpawnBalancedInventoryFromInventoryBalanceDefinition(InvBalanceDefinition=bal, Quantity=1, GameStage=level,
                                                                                   AwesomeLevel=0, ContextSource=source, SpawnedInventory=[])
                spawned = list((ret[1] if isinstance(ret, tuple) else []) or [])
            except Exception:
                spawned = None
            if spawned is None:
                got.append("err")
                continue
            names = []
            for inv in spawned:
                try:
                    names.append(inv.DefinitionData.ItemDefinition.Name)
                except Exception:
                    names.append(inv.Class.Name)
                try:
                    inv.Destroy()
                except Exception:
                    pass
            got.append(",".join(names) or "nothing")
        out.append(f"balance {cls} (pawn / no context): {' / '.join(got)}")
    return out


def _command(line: str, cmd_len: int) -> None:
    parts = line[cmd_len:].split()
    out = unrealsdk.logging.info
    try:
        from mods_base import get_pc
        pc = get_pc()
        if not parts or parts[0] == "status":
            out(f"{TAG} class mods: {status()}")
            out(f"{TAG} class mods: licences: {licence_report()}")
        elif parts[0] == "setup":
            out(f"{TAG} class mods: {setup(force=True)}")
        elif parts[0] == "slots":
            for l_ in slots_report(pc):
                out(f"{TAG} {l_}")
        elif parts[0] == "acc":
            for l_ in accuracy_report(pc):
                out(f"{TAG} acc: {l_}")
        elif parts[0] == "probe":
            out(f"{TAG} class mods probe: {probe(pc)}")
        elif parts[0] == "encode":
            out(f"{TAG} class mods: {encode_test(parts[1] if len(parts) > 1 else 'CEO', int(parts[2]) if len(parts) > 2 else 0)}")
        elif parts[0] == "weights":
            for l_ in weights_report(pc, parts[1] if len(parts) > 1 else "lobelia"):
                out(f"{TAG} weights: {l_}")
        elif parts[0] == "cond":
            for l_ in cond_report(parts[1] if len(parts) > 1 else "lobelia"):
                out(f"{TAG} cond: {l_}")
        elif parts[0] == "tubbycheck":
            try:
                level = int(pc.PlayerReplicationInfo.ExpLevel)
            except Exception:
                level = 30
            for l_ in tubbycheck_report(pc, level):
                out(f"{TAG} tubbycheck: {l_}")
        elif parts[0] == "roll" and len(parts) > 1:
            times = int(parts[2]) if len(parts) > 2 else 1
            level = int(parts[3]) if len(parts) > 3 else 0
            context = parts[4] if len(parts) > 4 else "pawn"
            if not level:
                try:
                    level = int(pc.PlayerReplicationInfo.ExpLevel)
                except Exception:
                    level = 30
            for l_ in roll_report(pc, parts[1], times, level, context):
                out(f"{TAG} roll: {l_}")
        elif parts[0] == "card":
            for l_ in card_probe():
                out(f"{TAG} card: {l_}")
        elif parts[0] == "cardlab":
            for l_ in card_lab(pc):
                out(f"{TAG} cardlab: {l_}")
        elif parts[0] == "pres":
            # doppelcom pres [attribute ...]: what the item card reads for these attributes (compat, UCP double numbers)
            for l_ in pres_report(parts[1:] or ["AccuracyMaxValue", "WeaponSpread", "PlayerCriticalHitBonus", "AccuracyMinValue"]):
                out(f"{TAG} pres: {l_}")
        elif parts[0] == "give":
            level = int(parts[2]) if len(parts) > 2 else int(pc.PlayerReplicationInfo.ExpLevel)
            out(f"{TAG} class mods: {give(pc, parts[1] if len(parts) > 1 else 'veryrare', level)}")
        elif parts[0] == "rot":
            # doppelcom rot <pitch> <yaw> <roll> (degrees): the pocket-watch mesh's RotOrigin, live; then `give` one and look at it
            out(f"{TAG} class mods: {mesh_rotation(*(float(x) for x in parts[1:4]))}")
        elif parts[0] == "uirot":
            # doppelcom uirot <pitch> <yaw> <roll> (degrees): every definition's UIMeshRotation, live (the inventory card)
            out(f"{TAG} class mods: {ui_rotation(*(float(x) for x in parts[1:4]))}")
        else:
            out(f"{TAG} doppelcom status | setup | probe | encode <leaf> [revision] | give <common|uncommon|rare|veryrare|legendary|slayer|lobelia|economist|antagonist|protagonist|aster|projection|all> [level]")
    except Exception:
        unrealsdk.logging.error(f"{TAG} doppelcom failed:\n{traceback.format_exc()}")


add_command("doppelcom", _command)
