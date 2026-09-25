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
    try:
        note = _runtime_materials(defs)
    except Exception:
        note = "materials failed: " + traceback.format_exc().splitlines()[-1][:160]
    _materials_done = not note.startswith("materials failed")
    _log(f"runtime materials ({why or 'on demand'}): {note}")
    return note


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
    return join_sublibraries(_our_sublibraries(defs, parts, balances))


def join_sublibraries(subs: dict) -> str:
    """{type leaf -> PackageAssetSublibrary} appended to the base game's library of that type in every
    live manager (customs.py joins the customization items the same way)."""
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
    global _pickup_rotations_logged
    try:
        if obj.Class.Name != "WillowClassMod":
            return
        d = obj.DefinitionData.ItemDefinition
        if d is None or not d._path_name().startswith(COM_GROUP + "."):
            return
    except Exception:
        return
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


_managers_cache: list = []
_managers_cache_until = 0.0
MANAGERS_CACHE_SECONDS = 60.0


def _managers() -> list:
    """The live AssetLibraryManagers, found by find_all() at most once a minute (the scan of every
    object in the game was most of an 8.7 ms frame every ten seconds, doppelperf 2026-09-25). A
    level change clears it; a dead manager in the list is skipped by the callers' own try/except,
    the way _live()'s callers always had to."""
    global _managers_cache, _managers_cache_until
    now = time.monotonic()
    if now >= _managers_cache_until:
        _managers_cache = _live("AssetLibraryManager")
        _managers_cache_until = now + MANAGERS_CACHE_SECONDS
    return _managers_cache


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


def tick() -> None:
    """From the Jack player tick (after rooting.tick): bind everything once the package is resident,
    retrying every few seconds until it is; afterwards make sure the SKU set is still registered."""
    global _next_try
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
            diag.section("classmods.tick cheap", _t)
            return
        _full_check_at = now + FULL_CHECK_SECONDS
        reg = _registered()
        _t = diag.section("classmods.tick registered?", _t)
        # The materials left setup() on 2026-09-24 (they are built on demand, see ensure_materials);
        # this tick only ever runs with Jack in play, so ask for them here too. It used to gate the
        # customization re-registration below on _materials_applied(), which setup() no longer makes
        # true, so after another character's preview pruned Jack's list nothing ever put it back and
        # his cliff stand-in had no head or skin to wear (user, 2026-09-25).
        ensure_materials("tick")
        _t = diag.section("classmods.tick materials", _t)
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
        _t = diag.section("classmods.tick customs ensure_*", _t)
        pools, creg = _pools_bound(), customs.registered()
        diag.section("classmods.tick pools+registered", _t)
        if reg and pools and creg:
            return
        if reg and pools:                            # only the customization list needs re-adding
            _log("customs: " + customs.register())
            return
    try:
        how = setup(force=_done)
        if _done:
            _log("re-registered: " + how)
    except Exception:
        _log("setup failed: " + traceback.format_exc())


def reset() -> None:
    global _done
    _done = False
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
             "aster": "08_Aster", "conjurer": "08_Aster", "projection": "09_Projection",
             "z_legendarydoppelganger": "05_Legendary", "z_slayerofterramorphous": "06_SlayerOfTerramorphous"}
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
_card_fixes_logged = False


def _card_fixes() -> str:
    """Definition edits the card and the stats need (2026-09-25), applied at every setup:

    - Conjurer (all nine alignment definitions): Absolute Advantage -> High Frequency Trading, by
      design. A saved Conjurer follows, since its skills live on the definition, not the item.
    - Projection: the accuracy line is Hyperion guns only, like its damage line (the Holodome
      design: +Hyperion gun damage, +Hyperion gun accuracy). The slot and the card line both lacked
      the constraint, so it read, and applied, as plain accuracy."""
    notes = []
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
        elif parts[0] == "probe":
            out(f"{TAG} class mods probe: {probe(pc)}")
        elif parts[0] == "encode":
            out(f"{TAG} class mods: {encode_test(parts[1] if len(parts) > 1 else 'CEO', int(parts[2]) if len(parts) > 2 else 0)}")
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
