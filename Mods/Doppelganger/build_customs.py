"""
Build Jack's head / skin customization packages for BL2 from TPS's (2026-09-16).

    python build_customs.py heads [Jack001 ...]      -> CD_Doppelganger_Head_<X>_SF.upk
    python build_customs.py skins [BanditA ...]      -> CD_Doppelganger_Skin_<X>_SF.upk
    python build_customs.py defs                     -> Doppelganger_Customs.upk (the definitions customs.py registers)
    python build_customs.py defaults                 -> CD_Doppelganger_Head/Skin_Default_SF.upk re-tagged (build_defaults)
    python build_customs.py check                    -> walk every built package for misaligned exports

Each package is a BL2 template (Gaige's CD_Mechro_* file of the same kind, decompressed with
upk_decompress.py) with:
  * its CustomizationData_Head/Skin object and CustomizationDefinition renamed to ours
    (CD_Doppelganger_<Kind>_<X>.<X>, GD_AllCustoms_Doppelganger.Doppel.<Kind>_<X>) and re-pointed,
  * the definition's UsageFlags -> CustomizationUsage_ExtraPlayerC (Jack's; Gaige is _ExtraPlayerA),
    PackageName / CustomizationDataName / CustomizationName / ProfileEntryIndex set,
    DlcCustomizationSetDef -> None (a DLC set is a licence gate, see classmods.py),
  * TPS's mesh + material instance + textures copied in (upk_copy_exports.py), the mesh's native
    block fixed (offsets, bone names, its Materials entry), every texture's inline mip offsets
    rebased and its TFC name -> CharTextures_doppelganger (the installer's copy of TPS's
    CharTextures_quince.tfc; the mips keep their offsets into it).
Gaige's own mesh/materials/textures stay in the file as dead weight (~70 KB, TFC-streamed);
nothing references them. Requires the TPS install (TPS_CONTENT) for the sources.
"""
import glob
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import contextlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_fix_packed_mesh import trailer  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402

TPS_DLC = r"D:\Steam\steamapps\common\BorderlandsPreSequel\DLC"
# every TPS DLC carrying CD_Doppel_* packages: the Doppelganger pack itself, Claptastic Voyage (Marigold:
# 6 heads, 16 skins), the Holodome (Petunia: 1 + 1), the Lady Hammerlock pack (Crocus: 4 holiday skins)
TPS_SOURCES = tuple(os.path.join(TPS_DLC, d, "Compat", "Content") for d in ("Quince", "Marigold", "Petunia", "Crocus"))
TPS_CONTENT = TPS_SOURCES[0]


def tps_source(kind, x):
    """The TPS folder holding CD_Doppel_<Kind>_<x>_SF.upk."""
    for d in TPS_SOURCES:
        if os.path.isfile(os.path.join(d, f"CD_Doppel_{kind}_{x}_SF.upk")):
            return d
    raise SystemExit(f"no TPS package for {kind} {x}")
BL2_TULIP = r"D:\Steam\steamapps\common\Borderlands 2\DLC\Tulip\Compat\Content"
WORK = os.path.join(os.environ.get("DOPPEL_SCRATCH", os.path.join(os.environ.get("TEMP", "."), "doppel_customs")), "work")
OUT = os.path.join(os.path.dirname(HERE), "upk backups", "customs")
DEFAULTS_SRC = os.path.join(os.path.dirname(HERE), "upk backups", "DLC_Tulip_Content")   # <name>.original_decompressed.upk
USAGE_IMPORT = "WillowGame.CustomizationUsage_ExtraPlayerC|Core|Class"
TFC_NAME = "CharTextures_doppelganger"
HEAD_TEMPLATE = "CD_Mechro_Head_Mechro001_SF"
PROFILE_INDEX_BASE = 900          # profile entry 300; BL2's own customizations stop at 887


def run(tool, *args, quiet=True):
    r = subprocess.run([sys.executable, os.path.join(HERE, tool)] + [str(a) for a in args], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"FAILED: {tool} {args}{chr(10)}{r.stdout[-3000:]}{chr(10)}{r.stderr[-2000:]}")
    if not quiet:
        print(r.stdout.strip())
    return r.stdout


class Build:
    """A chain of tool runs alternating between two work files. With verify=True every step's output is
    walked (tag_problems) and the first misaligned export stops the build naming the step."""

    def __init__(self, start, verify=False):
        os.makedirs(WORK, exist_ok=True)
        self.a, self.b = os.path.join(WORK, "a.upk"), os.path.join(WORK, "b.upk")
        shutil.copyfile(start, self.a)
        self.cur = self.a
        self.verify = verify
        self.check("source")

    def check(self, what):
        if self.verify:
            problems = tag_problems(Pkg(self.cur))
            if problems:
                raise SystemExit(f"after {what}: {len(problems)} export(s) off, first: {problems[0]}")

    def step(self, tool, *args, in_place=False):
        if in_place:                       # tools that patch a file in place take just the file
            r = run(tool, self.cur, *args)
            self.check(tool)
            return r
        out = self.b if self.cur == self.a else self.a
        if tool in ("upk_copy_exports.py", "upk_fix_bpd_tails.py", "upk_remap_mic_tail.py"):      # (ours, source, out, ...)
            r = run(tool, self.cur, args[0], out, *args[1:])
        else:
            r = run(tool, self.cur, out, *args)
        self.cur = out
        self.check(f"{tool} {' '.join(str(a) for a in args)[:80]}")
        return r

    def tag(self, path, tagpath, value):
        return self.step("upk_set_tag.py", path, tagpath, value)

    def int_tag(self, path, prop, value):
        """Set an int tag, inserting it when the template left it out (a Gaige definition at
        ProfileEntryIndex 0 carries no tag)."""
        r = subprocess.run([sys.executable, os.path.join(HERE, "upk_set_tag.py"), self.cur, self.b if self.cur == self.a else self.a, path, prop, str(value)],
                           capture_output=True, text=True)
        if r.returncode == 0:
            self.cur = self.b if self.cur == self.a else self.a
            return r.stdout
        self.names(prop, "IntProperty")
        out = self.step("upk_add_tag.py", path, prop, "Int", str(value))
        self.step("upk_relayout.py")
        return out

    def names(self, *ns):
        return self.step("upk_add_names.py", *ns)

    def finish(self, dst):
        self.step("upk_compact.py")
        self.step("upk_relayout.py")
        shutil.copyfile(self.cur, dst)


def decompressed(src_dir, name):
    """Decompress <src_dir>/<name>.upk into the work dir once."""
    os.makedirs(WORK, exist_ok=True)
    out = os.path.join(WORK, "dec_" + name + ".upk")
    if not os.path.exists(out):
        run("upk_decompress.py", os.path.join(src_dir, name + ".upk"), out)
    return out


def dump(path, obj):
    pkg = Pkg(path)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        pkg.dump(pkg.find(obj))
    return buf.getvalue()


def _param_texture_map(path, donor_mic, our_mic):
    """donor texture -> our texture, matched by texture parameter name (p_Diffuse etc.)."""
    def params(mic):
        out = {}
        for m in re.finditer(r"ParameterName = '(\w+)'\s+ParameterValue -> (\S+)", dump(path, mic)):
            if m.group(2) != "None":
                out[m.group(1)] = m.group(2).replace("(import)", "")
        return out
    a, b = params(donor_mic), params(our_mic)
    return {a[k]: b[k] for k in a if k in b and a[k] != b[k]}


def tps_head_info(dec):
    """(mesh path, MIC path, texture paths, display name, data leaf) of a TPS head package."""
    pkg = Pkg(dec)
    n = len(pkg.exports)
    mesh = mic = None
    textures = []
    name = None
    data = None
    for i in range(1, n + 1):
        cls = pkg.class_of(i).split(".")[-1]
        path = pkg.obj_path(i)
        if cls == "SkeletalMesh" and path.startswith("CD_Heads_"):
            mesh = path
        elif cls == "MaterialInstanceConstant" and path.startswith("CD_Heads_"):
            mic = path
        elif cls == "Texture2D" and path.startswith("CD_Heads_"):
            textures.append(path)
        elif cls == "CustomizationDefinition":
            m = re.search(r"""CustomizationName = (['"])(.*)\1""", dump(dec, path))     # "I Cyan't Believe It" is double-quoted
            name = m.group(2) if m else path.split(".")[-1]
        elif cls == "CustomizationData_Head":
            data = path.split(".")[-1]
    if not (mesh and mic and textures and data):
        raise SystemExit(f"{dec}: mesh {mesh} mic {mic} textures {textures} data {data}")
    return mesh, mic, textures, name, data


BL2_DLC = r"D:\Steam\steamapps\common\Borderlands 2\DLC"
# other Vault Hunters' full-cover heads that fit Jack: the Soldier's meshes are rigged to the very
# head skeleton Jack's are (Root/Hips/Spine1-3/Neck/Head, identical bind positions; 2026-09-16), so
# they copy across like a TPS head; their BL2-compiled material needs no template tail, only its
# texture list re-pointed. our leaf -> (dlc folder, source class, source leaf, Jack's name for it)
# our leaf -> (dlc folder, source class, source leaf, Jack's name for it, vertical offset in units)
BL2_HEADS = {
    "Pumpkin": ("Flax", "Soldier", "Pumpkin", "O" + chr(39) + "-Lantern", -2.0),       # Axton's Out of Your Gourd (Bloody Harvest)
    "Crustacean": ("Nasturtium", "Soldier", "SoldierE", "Crawmerjax", -3.0),            # Axton's To The Max (Son of Crawmerax)
    # Head of Hyperion (Gardenia01's SoldHP01b) was here until 2026-09-21: replaced by the Wedding Day
    # skull the user wanted, and its profile index 920 had collided with Skin_BL1's (see profile_index)
    # Axton's Head Case (Wedding Day Massacre), named after the head it replaced: the skull ends in a
    # wide bowl (z 147-153) with a stub to 148, so it is lowered 4 and gets Jack's own neck merged in
    "HeadCase": ("Nasturtium", "Soldier", "SoldierVday", "Head of Hyperion", -4.0, True),
}


def build_head(x, index):
    """CD_Doppel_Head_<x>_SF (TPS) -> CD_Doppelganger_Head_<x>_SF (ours); or, for a BL2_HEADS entry,
    CD_<Class>_Head_<leaf>_SF of another Vault Hunter's DLC."""
    bl2 = BL2_HEADS.get(x)
    if bl2:
        dlc, cls, leaf = bl2[:3]
        src = decompressed(os.path.join(BL2_DLC, dlc, "Compat", "Content"), f"CD_{cls}_Head_{leaf}_SF")
    else:
        src = decompressed(tps_source("Head", x), f"CD_Doppel_Head_{x}_SF")
    tpl = decompressed(BL2_TULIP, HEAD_TEMPLATE)
    mesh, mic, textures, display, data_leaf = tps_head_info(src)
    if bl2:
        display = bl2[3]
    print(f"== head {x}: {display!r}, mesh {mesh.split('.')[-1]}, {len(textures)} textures, data {data_leaf}, profile index {index}" + (f" (BL2 {cls} {dlc})" if bl2 else ""))
    pkg_name = f"CD_Doppelganger_Head_{x}"
    b = Build(tpl)
    b.step("upk_relayout.py")
    b.names(pkg_name, data_leaf, "GD_AllCustoms_Doppelganger", "Doppel", f"Head_{x}", TFC_NAME, "CustomizationUsage_ExtraPlayerC")
    b.step("upk_add_import.py", USAGE_IMPORT)
    b.step("upk_copy_exports.py", src, mesh, mic, *textures)
    b.step("upk_relayout.py")
    b.step("upk_fix_skelmesh_copy.py", src, mesh, f"--materials={mic}", in_place=True)
    b.step("upk_fix_texture_copy.py", src, *textures, in_place=True)
    for t in textures:
        # the textures keep their offsets into TPS's CharTextures_quince.tfc, which the installer ships
        # as CharTextures_doppelganger.tfc; anything streaming from another cache (the masked heads'
        # Jack011_D / Jack012_D come from Textures_quince.tfc; "I/O failure" on hover, 2026-09-16)
        # is inlined instead
        m = re.search(r"TextureFileCacheName = '?(\w+)'?", dump(b.cur, t))
        if m and m.group(1) == "CharTextures_quince":
            b.tag(t, "TextureFileCacheName", TFC_NAME)
        elif m:
            b.step("upk_inline_from_tfc.py", t, *(BL2_TFC_DIRS if bl2 else TPS_TFC_DIRS))
            b.step("upk_relayout.py")
            print(f"   {t.split('.')[-1]}: inlined from {m.group(1)}.tfc")
    if bl2:
        # a BL2-compiled instance: its resource is valid here, only the texture list is file-specific
        b.step("upk_remap_mic_tail.py", src, mic)
        b.step("upk_relayout.py")
        # Axton's body carries his neck, Jack's heads carry theirs: his heads stop 2-7 units above
        # Jack's collar (lowest rim per 45-degree sector: skull 146.5-151.4, crab 139.8-151, pumpkin
        # 142.9-147.6 against a 144.3 collar). Grafting Jack's neck ring in as a second section
        # (upk_skelmesh_add_neck.py) broke head textures in game, so the mesh is lowered a little instead
        dz = bl2[4] if len(bl2) > 4 else 0.0
        if dz:
            b.step("upk_skelmesh_shift.py", mesh, "0", "0", str(dz))
            b.step("upk_relayout.py")
        # ... or, where the head ends well above the collar, Jack's own neck merged into the head's one
        # section with its UVs on a plain patch of the head's texture (upk_skelmesh_merge_neck.py, 2026-09-21)
        if len(bl2) > 5 and bl2[5]:
            donor = os.path.join(OUT, "CD_Doppelganger_Head_Default_SF.upk")
            b.step("upk_skelmesh_merge_neck.py", mesh, donor, "CD_Heads_Doppelganger_Tulip.Skel_Mechro000", "--zcut=152", "--radius=6.5",
                   "--cap=5,99,145", "--drop=7.5,0,3,147.5")
            b.step("upk_compact.py")
            b.step("upk_relayout.py")
    else:
        # the MIC's native tail (its static-permutation resource: shader-map ids + the textures its
        # expressions use) is TPS's and points at TPS indices; Gaige's same-role MIC in the template has
        # the BL2 one for the same parent; graft it, with Jack's textures in the head-texture slots
        donor = "CD_Heads_Mechro_Tulip.Materials.Mati_Mechro001"
        mapping = ",".join(f"{a}={c}" for a, c in _param_texture_map(b.cur, donor, mic).items())
        b.step("upk_graft_tail.py", mic, donor, f"--map={mapping}")
        b.step("upk_relayout.py")
    # Gaige's objects become ours: package, data object, definition group and definition
    b.step("upk_rename_export.py",
           f"CD_Mechro_Head_Mechro001|Package|-|{pkg_name}",
           f"CD_Mechro_Head_Mechro001.Mechro001|CustomizationData_Head|-|{data_leaf}",
           "GD_AllCustoms_Tulip|Package|-|GD_AllCustoms_Doppelganger",
           "GD_AllCustoms_Tulip.Mechro|Package|-|Doppel",
           f"GD_AllCustoms_Tulip.Mechro.Head_Mechro001|CustomizationDefinition|-|Head_{x}")
    data_path = f"{pkg_name}.{data_leaf}"
    def_path = f"GD_AllCustoms_Doppelganger.Doppel.Head_{x}"
    b.tag(data_path, "HeadMesh", f"{mesh}|SkeletalMesh")
    b.tag(def_path, "UsageFlags[0]", "WillowGame.CustomizationUsage_ExtraPlayerC")
    b.int_tag(def_path, "ProfileEntryIndex", index)
    b.tag(def_path, "DlcCustomizationSetDef", "None")
    b.step("upk_set_str.py", def_path, "PackageName", pkg_name)
    b.step("upk_relayout.py")
    b.step("upk_set_str.py", def_path, "CustomizationDataName", data_leaf)
    b.step("upk_relayout.py")
    b.step("upk_set_str.py", def_path, "CustomizationName", display)
    b.step("upk_relayout.py")
    os.makedirs(OUT, exist_ok=True)
    dst = os.path.join(OUT, f"CD_Doppelganger_Head_{x}_SF.upk")
    b.finish(dst)
    print("   " + dump(dst, def_path).replace(chr(10), chr(10) + "   ").strip())
    print("   " + dump(dst, data_path).replace(chr(10), chr(10) + "   ").strip())
    print(f"   wrote {dst} ({os.path.getsize(dst)} B)")
    return {"leaf": f"Head_{x}", "kind": "head", "package": pkg_name, "data": data_leaf, "name": display, "index": index, "def": def_path}


SKIN_TEMPLATE_FALLBACK = "BlueA"
TPS_ROOT = r"D:\Steam\steamapps\common\BorderlandsPreSequel"
TPS_TFC_DIRS = (os.path.join(TPS_ROOT, "WillowGame", "CookedPCConsole"),
                *(os.path.join(TPS_DLC, d, "Compat", "Textures") for d in ("Quince", "Marigold", "Petunia", "Crocus")))
BL2_TFC_DIRS = (os.path.join(os.path.dirname(BL2_DLC), "WillowGame", "CookedPCConsole"),
                *sorted(d for d in glob.glob(os.path.join(BL2_DLC, "*", "Compat", "Textures")) if os.path.isdir(d)))
BASE_TEXTURES = {"Body": {"p_Diffuse": "HJBDBody_Dif", "p_Normal": "HJBDBody_Nrm", "p_Masks": "HJBDBody_Mask"},
                 "Head": {"p_Diffuse": "HJBDHead_Dif", "p_Normal": "HJBDHead_Nrm", "p_Masks": "HJBDHead_Mask"}}
STREAMING_TEXTURES = "Quince_Char_Doppelganger.Textures"      # Jack's base textures in GD_Doppelganger_Streaming (inlined there)
# TPS texture leaves a skin may name in p_Diffuse / p_Normal / p_Masks that ARE Jack's base textures:
# his own, and the Holodome pack's copies (Ma_Jack01_*, Ma_JackHead_*: top mip byte-identical to
# HJBDBody_* / HJBDHead_*, compared 2026-09-25). Only these become the streaming package's base
# textures. Four skins name their own - Eridian Loaned (JackPetunia_*), Never Say Dye, Rantaclaus and
# Dia de El Jacko (HJBDBody17/19/20_DIFF/MASK, Ma_Jack09 face paint) - where the chest print and face
# differ; substituting those too showed Jack's Hyperion logo on all four (player report, 2026-09-25).
BASE_EQUIVALENT = {"HJBDBody_Dif", "HJBDBody_Nrm", "HJBDBody_Mask", "HJBDHead_Dif", "HJBDHead_Nrm", "HJBDHead_Mask",
                   "Ma_Jack01_Dif", "Ma_Jack01_Nrm", "Ma_Jack01_Mask", "Ma_JackHead_Dif", "Ma_JackHead_Nrm",
                   "Ma_JackHead_Mask", "None"}
PRM = re.compile(r"ParameterName = '(\w+)'\s+ParameterValue -> (\S+)")


def mic_params(path, mic):
    return {m.group(1): m.group(2).replace("(import)", "") for m in PRM.finditer(dump(path, mic))}


def tps_skin_info(dec):
    """(MICs by role, display name, data leaf, textures by path) of a TPS skin package."""
    pkg = Pkg(dec)
    n = len(pkg.exports)
    mics, name, data, textures = {}, None, None, {}
    for i in range(1, n + 1):
        cls = pkg.class_of(i).split(".")[-1]
        path = pkg.obj_path(i)
        if cls == "MaterialInstanceConstant" and path.startswith("CD_Skins_Doppel_"):
            mics["Head" if path.endswith("_Head") else "Body"] = path
        elif cls == "CustomizationDefinition":
            m = re.search(r"""CustomizationName = (['"])(.*)\1""", dump(dec, path))     # "I Cyan't Believe It" is double-quoted
            name = m.group(2) if m else path.split(".")[-1]
        elif cls == "CustomizationData_Skin":
            data = path.split(".")[-1]
        elif cls == "Texture2D":
            textures[path] = i
    if len(mics) != 2 or not data:
        raise SystemExit(f"{dec}: mics {mics} data {data}")
    return mics, name, data, textures


def build_skin(x, index):
    """CD_Doppel_Skin_<x>_SF (TPS) -> CD_Doppelganger_Skin_<x>_SF (ours): the two TPS material instances
    (Jack's parameter values) on the BL2 template's compiled resources, base textures from the streaming
    package, decals/patterns from the template when the design is the same, Jack-only ones inlined."""
    src = decompressed(tps_source("Skin", x), f"CD_Doppel_Skin_{x}_SF")
    tpl_x = x if os.path.isfile(os.path.join(BL2_TULIP, f"CD_Mechro_Skin_{x}_SF.upk")) else SKIN_TEMPLATE_FALLBACK
    tpl = decompressed(BL2_TULIP, f"CD_Mechro_Skin_{tpl_x}_SF")
    mics, display, data_leaf, tps_textures = tps_skin_info(src)
    tpl_mics = {"Body": f"CD_Skins_Mechro_Tulip.Mati_{tpl_x}_Body", "Head": f"CD_Skins_Mechro_Tulip.Mati_{tpl_x}_Head"}
    print(f"== skin {x}: {display!r} on template {tpl_x}, data {data_leaf}, profile index {index}")
    pkg_name = f"CD_Doppelganger_Skin_{x}"
    # what each parameter should point at in our file, and which TPS textures must come along
    plan = {}          # (role, param) -> object path in our file
    extra = []         # TPS texture paths to copy + inline
    parents = {}       # role -> the TPS instance this one is parented to (the B/C manufacturer bodies -> A's)
    roles = dict(mics)
    for role, mic in mics.items():
        pm = re.search(r"Parent -> (\S+)", dump(src, mic))
        if pm and pm.group(1).startswith("CD_Skins_Doppel_"):
            # a chained instance: the parent's parameters are its defaults. The child gets them
            # merged in and the master as parent; the parent comes along as a role of its own (base
            # textures, BL2 tail) so nothing in the file is left with a TPS resource; 12 skins
            # rendered flat with the parent missing (2026-09-16)
            parents[role] = pm.group(1)
            roles[role + "Parent"] = pm.group(1)
            tpl_mics[role + "Parent"] = tpl_mics[role]
            BASE_TEXTURES[role + "Parent"] = BASE_TEXTURES[role]
    for role, mic in roles.items():
        tps = mic_params(src, mic)
        if role in parents:
            tps = {**mic_params(src, parents[role]), **tps}
        gai = mic_params(tpl, tpl_mics[role])
        for pname, val in tps.items():
            if pname in BASE_TEXTURES[role] and val.split(".")[-1] in BASE_EQUIVALENT:
                plan[(role, pname)] = f"{STREAMING_TEXTURES}.{BASE_TEXTURES[role][pname]}"
            elif pname in gai and gai[pname].split(".")[-1] == val.split(".")[-1]:
                plan[(role, pname)] = gai[pname]
            elif val in tps_textures:
                plan[(role, pname)] = val
                if val not in extra:
                    extra.append(val)
            else:
                # an import in TPS (Patterns.X) -> BL2's Common_GunMaterials.Patterns.X
                leaf = val.split(".")[-1]
                plan[(role, pname)] = f"Common_GunMaterials.Patterns.{leaf}"
    b = Build(tpl)
    b.step("upk_relayout.py")
    b.names(pkg_name, data_leaf, "GD_AllCustoms_Doppelganger", "Doppel", f"Skin_{x}", "CustomizationUsage_ExtraPlayerC",
            "Quince_Char_Doppelganger", "Textures", *sorted({v for r in BASE_TEXTURES.values() for v in r.values()}))
    imports = [USAGE_IMPORT] + [f"{STREAMING_TEXTURES}.{leaf}|Engine|Texture2D" for role in BASE_TEXTURES.values() for leaf in role.values()]
    for (role, pname), target in plan.items():
        if target.startswith("Common_GunMaterials.Patterns."):
            imports.append(f"{target}|Engine|Texture2D")
    b.step("upk_add_import.py", *dict.fromkeys(imports))
    b.step("upk_copy_exports.py", src, *roles.values(), *extra, "--remap-imports=Patterns=Common_GunMaterials.Patterns")
    b.step("upk_relayout.py")
    for role, parent in parents.items():
        b.step("upk_mic_merge_parent.py", mics[role], parent)
        b.step("upk_relayout.py")
        b.tag(mics[role], "Parent", "Common_Materials.Player.Master_Player|Material")
        b.step("upk_relayout.py")
    if extra:
        b.step("upk_fix_texture_copy.py", src, *extra, in_place=True)
        for t in extra:
            b.step("upk_inline_from_tfc.py", t, *TPS_TFC_DIRS)
        b.step("upk_relayout.py")
    for role, mic in roles.items():
        ours = mic_params(b.cur, mic)
        for k, pname in enumerate(ours):
            want = plan.get((role, pname))
            if want and ours[pname] != want:
                b.tag(mic, f"TextureParameterValues[{k}].ParameterValue", want + "|Texture2D")
        # the template MIC's BL2 resource with Jack's textures in its texture slots
        donor_params = mic_params(b.cur, tpl_mics[role])
        mapping = {donor_params[pn]: plan[(role, pn)] for pn in donor_params if (role, pn) in plan and donor_params[pn] != plan[(role, pn)]}
        b.step("upk_graft_tail.py", mic, tpl_mics[role], "--map=" + ",".join(f"{a}={c}" for a, c in mapping.items()))
        b.step("upk_relayout.py")
    b.step("upk_rename_export.py",
           f"CD_Mechro_Skin_{tpl_x}|Package|-|{pkg_name}",
           f"CD_Mechro_Skin_{tpl_x}.{tpl_x}|CustomizationData_Skin|-|{data_leaf}",
           "GD_AllCustoms_Tulip|Package|-|GD_AllCustoms_Doppelganger",
           "GD_AllCustoms_Tulip.Mechro|Package|-|Doppel",
           f"GD_AllCustoms_Tulip.Mechro.Skin_{tpl_x}|CustomizationDefinition|-|Skin_{x}")
    data_path = f"{pkg_name}.{data_leaf}"
    def_path = f"GD_AllCustoms_Doppelganger.Doppel.Skin_{x}"
    b.tag(data_path, "BodyMaterial", mics["Body"] + "|MaterialInstanceConstant")
    b.tag(data_path, "HeadMaterial", mics["Head"] + "|MaterialInstanceConstant")
    b.tag(def_path, "UsageFlags[0]", "WillowGame.CustomizationUsage_ExtraPlayerC")
    b.int_tag(def_path, "ProfileEntryIndex", index)
    b.tag(def_path, "DlcCustomizationSetDef", "None")
    b.step("upk_set_str.py", def_path, "PackageName", pkg_name)
    b.step("upk_set_str.py", def_path, "CustomizationDataName", data_leaf)
    b.step("upk_set_str.py", def_path, "CustomizationName", display)
    b.step("upk_relayout.py")
    os.makedirs(OUT, exist_ok=True)
    dst = os.path.join(OUT, f"CD_Doppelganger_Skin_{x}_SF.upk")
    b.finish(dst)
    print("   " + dump(dst, data_path).replace(chr(10), chr(10) + "   ").strip())
    for role, mic in mics.items():
        print(f"   {role}: " + ", ".join(f"{k}={v.split('.')[-1]}" for k, v in mic_params(dst, mic).items()))
    print(f"   wrote {dst} ({os.path.getsize(dst)} B)")
    return {"leaf": f"Skin_{x}", "kind": "skin", "package": pkg_name, "data": data_leaf, "name": display, "index": index, "def": def_path}


def _tps_list(kind):
    out = []
    for d in TPS_SOURCES:
        for f in sorted(os.listdir(d)):
            m = re.match(rf"CD_Doppel_{kind}_(\w+)_SF\.upk", f)
            if m and "Default" not in f:
                out.append(m.group(1))
    return out


def tps_skins():
    return _tps_list("Skin")


def tps_heads():
    return _tps_list("Head") + list(BL2_HEADS)


def profile_index(table, leaf, kind):
    """A customization keeps the profile index it was first built with (the unlock bit in the
    profile); a new one takes the next free index of its kind (heads from 900, skins from 920;
    the DLC heads 911.., the DLC skins 1007..). Never renumber: profiles already hold the bits."""
    if leaf in table:
        return int(table[leaf]["index"])
    # the next free index over BOTH kinds: heads and skins share one profile bit space (the twenty-first
    # head, Head of Hyperion, took 920, Skin_BL1's bit; the BL1 loyalty unlock kept it unlocked, 2026-09-21)
    used = [int(r["index"]) for r in table.values() if int(r["index"]) > 0]
    return (max(used) + 1) if used else (PROFILE_INDEX_BASE if kind == "head" else PROFILE_INDEX_BASE + 20)


DEFS_FILE = "Doppelganger_Customs"
DEFAULT_ROWS = [{"leaf": "Head_Default", "kind": "head", "package": "CD_Doppelganger_Head_Default", "data": "Default", "name": "Jack", "index": 0},
                {"leaf": "Skin_Default", "kind": "skin", "package": "CD_Doppelganger_Skin_Default", "data": "Default", "name": "Jack's Regular Attire", "index": 0}]


# ---------------------------------------------------------------------------------------------- unlocks
# Which BL2 keyed reward pool each of Jack's customizations drops from (reference/customization-sources.md,
# approved 2026-09-16): the class id's CharacterCustomizations entry is (that pool's path, its Key, our
# one-item pool). Same-named pools keep Gaige's key; Jack's nine drop heads and the BL1/DigitalEd/Snick-It
# skins take the BL2 keys chosen there.
MAIN_REWARDS = "GD_CustomItemPools_MainGame.Rewards."
UNLOCKS = {
    "Head_Jack005": ("Head1", 373),          # challenge '...To Pay the Bills' (TPS: airborne-kills challenge)
    "Head_Jack003": ("Head6", 371),          # mission 'Symbiosis' (TPS: 'The Voyage of Captain Chef')
    "Head_Jack002": ("Head7", 372),          # mission 'Statuesque' (TPS: 'Cleanliness Uprising')
    "Head_Jack006": ("Head9", 374),          # mission 'In Memoriam' (TPS: Kelly)
    "Head_Jack007": ("Head8", 377),          # Henry (TPS: the Bosun)
    "Head_Jack008": ("Head2", 375),          # BNK-3R (TPS: Felicity)
    "Head_Jack009": ("Handsome", 380),       # the Warrior's Handsome pool (TPS: Zarpedon)
    "Head_Jack011": ("Head3", 376),          # the Warrior (TPS: the Sentinel)
    "Head_Jack012": ("Head5", 370),          # Terramorphous (TPS: the Empyrean Sentinel)
    "Skin_BL1": ("Borderlands1Skin", 367),   # BL1 loyalty (Globals), as in TPS
    "Skin_DigitalEd": ("MinecraftSkins", 366),      # Creepers (TPS: Digital Deluxe entitlement)
    "Skin_Cricket": ("GD_CustomItemPools_Sage.Rewards.SageSkin", 801),      # Hammerlock's rare-spawns mission (TPS: 'The Don')
    "Skin_BanditA": ("BanditCommon", 300),
    "Skin_BanditB": ("BanditUncommon", 301),
    "Skin_BanditC": ("BanditEpic", 302),
    "Skin_BlackA": ("Black", 303),
    "Skin_BlueA": ("BluePattern", 304),
    "Skin_BlueB": ("BlueBoldAccent", 305),
    "Skin_BlueC": ("BlueNinja", 306),
    "Skin_BlueD": ("BluePale", 307),
    "Skin_BlueE": ("BlueBold", 308),
    "Skin_CyanA": ("CyanPattern", 309),
    "Skin_CyanB": ("CyanBoldAccent", 310),
    "Skin_CyanC": ("CyanNinja", 311),
    "Skin_CyanD": ("CyanPale", 312),
    "Skin_CyanE": ("CyanBold", 313),
    "Skin_DahlA": ("DahlCommon", 314),
    "Skin_DahlB": ("DahlUncommon", 315),
    "Skin_DahlC": ("DahlEpic", 316),
    "Skin_GrayA": ("Gray", 318),
    "Skin_GreenA": ("GreenPattern", 319),
    "Skin_GreenB": ("GreenBoldAccent", 320),
    "Skin_GreenC": ("GreenNinja", 321),
    "Skin_GreenD": ("GreenPale", 322),
    "Skin_GreenE": ("GreenBold", 323),
    "Skin_HyperionA": ("HyperionCommon", 324),
    "Skin_HyperionB": ("HyperionUncommon", 325),
    "Skin_HyperionC": ("HyperionEpic", 326),
    "Skin_JakobsA": ("JakobsCommon", 327),
    "Skin_JakobsB": ("JakobsUncommon", 328),
    "Skin_JakobsC": ("JakobsEpic", 329),
    "Skin_MaliwanA": ("MaliwanCommon", 330),
    "Skin_MaliwanB": ("MaliwanUncommon", 331),
    "Skin_MaliwanC": ("MaliwanEpic", 332),
    "Skin_OrangeA": ("OrangePattern", 333),
    "Skin_OrangeB": ("OrangeBoldAccent", 334),
    "Skin_OrangeC": ("OrangeNinja", 335),
    "Skin_OrangeD": ("OrangePale", 336),
    "Skin_OrangeE": ("OrangeBold", 337),
    "Skin_PinkA": ("PinkPandoracorn", 338),
    "Skin_PinkB": ("PinkPale", 339),
    "Skin_PinkC": ("PinkNinja", 340),
    "Skin_PinkD": ("PinkBold", 341),
    "Skin_PurpleA": ("PurplePale", 342),
    "Skin_PurpleB": ("PurpleBold", 343),
    "Skin_PurpleC": ("PurpleNinja", 344),
    "Skin_PurpleD": ("PurpleDark", 345),
    "Skin_RedA": ("RedPattern", 346),
    "Skin_RedB": ("RedBoldAccent", 347),
    "Skin_RedC": ("RedNinja", 348),
    "Skin_RedD": ("RedPale", 349),
    "Skin_RedE": ("RedBold", 350),
    "Skin_TedioreA": ("TedioreCommon", 351),
    "Skin_TedioreB": ("TedioreUncommon", 352),
    "Skin_TedioreC": ("TedioreEpic", 353),
    "Skin_TorgueA": ("TorgueCommon", 354),
    "Skin_TorgueB": ("TorgueUncommon", 355),
    "Skin_TorgueC": ("TorgueEpic", 356),
    "Skin_VladofA": ("VladofCommon", 357),
    "Skin_VladofB": ("VladofUncommon", 358),
    "Skin_VladofC": ("VladofEpic", 359),
    "Skin_WhiteA": ("White", 360),
    "Skin_YellowA": ("YellowPattern", 361),
    "Skin_YellowB": ("YellowBoldAccent", 362),
    "Skin_YellowC": ("YellowNinja", 363),
    "Skin_YellowD": ("YellowPale", 364),
    "Skin_YellowE": ("YellowBold", 365),
    # TPS's DLC heads and skins on BL2's DLC keys (reference/customization-sources.md section 0; a
    # farmable boss key holds several skins and rolls one)
    "Head_Ma_Jack08": ("GD_CustomItemPools_Allium.Rewards.AlliumXmasHeads", 1703),      # Jack Frost: the Snowman, 'How Marcus Saved Mercenary Day'
    "Head_Ma_Jack07": ("GD_CustomItemPools_Allium.Rewards.AlliumTGHeads", 1701),        # Second Helpings: the Wattle Gobbler
    "Head_Ma_Jack02": ("GD_CustomItemPools_Aster.Rewards.AsterHead", 1200),             # Troll Face: Tina's dice chests
    "Head_Pumpkin": ("GD_CustomItemPools_Flax.Rewards.FlaxPumpkinHeads", 1601),          # O'-Lantern: 'The Bloody Harvest', as for everyone else
    "Head_Crustacean": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumEasterHeads", 1802),   # Son of Crawmerax, as for everyone else
    "Head_HeadCase": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumVdayHeads", 1803),       # Wedding Day Massacre, as for everyone else
    "Head_JackPet": ("GD_CustomItemPools_Lobelia.Rewards.LobeliaHead", 1400),           # Guardian Plastic Surgery: Digistruct Peak
    "Head_Ma_Jack01": ("GD_CustomItemPools_Orchid.Rewards.OrchidHeads", 600),           # Beardy Double: 'X Marks the Spot'
    "Head_Ma_Jack03": ("GD_CustomItemPools_Iris.Rewards.IrisHeads", 700),               # Mask of the Trickster: the Torgue token vendor
    "Head_Ma_Jack04": ("GD_CustomItemPools_Sage.Rewards.SageHead", 800),                # Rhys's Rage: 'The Fall of Nakayama'
    "Skin_JackPet": ("GD_CustomItemPools_Lobelia.Rewards.LobeliaSkin", 1401),           # Eridian Loaned: Digistruct Peak
    "Skin_Ma_Jack19": ("GD_CustomItemPools_Allium.Rewards.AlliumXmasSkins", 1702),      # Rantaclaus
    "Skin_MercDay": ("GD_CustomItemPools_Allium.Rewards.AlliumXmasSkins", 1702),        # The Spirit of Regret
    "Skin_Ma_Jack13": ("GD_CustomItemPools_Allium.Rewards.AlliumXmasSkins", 1702),      # It's Party Time!
    "Skin_Ma_Jack18": ("GD_CustomItemPools_Allium.Rewards.AlliumTGSkins", 1700),        # Double Stuffed
    "Skin_Ma_Jack06": ("GD_CustomItemPools_Allium.Rewards.AlliumTGSkins", 1700),        # Pleasin' Green
    "Skin_Ma_Jack07": ("GD_CustomItemPools_Allium.Rewards.AlliumTGSkins", 1700),        # Smooth CEO
    "Skin_Ma_Jack15": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumVdaySkins", 1801),   # Narcissus
    "Skin_Pcorn": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumVdaySkins", 1801),       # Regretful in Pink
    "Skin_Ma_Jack11": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumVdaySkins", 1801),   # Flowers for the Widows
    "Skin_Ma_Jack17": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumEasterSkins", 1800), # Never Say Dye
    "Skin_Ma_Jack16": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumEasterSkins", 1800), # Dopplechaun
    "Skin_Ma_Jack09": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumEasterSkins", 1800), # Workin' Duds
    "Skin_Ma_Jack05": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumEasterSkins", 1800), # Contradistinction
    "Skin_Ma_Jack08": ("GD_CustomItemPools_Aster.Rewards.AsterSkin", 1201),             # Your Royalness
    "Skin_Ma_Jack12": ("GD_CustomItemPools_Aster.Rewards.AsterSkin", 1201),             # Dirk Claymore
    "Skin_Ma_Jack04": ("GD_CustomItemPools_Aster.Rewards.AsterSkin", 1201),             # Show and Tale
    "Skin_MfrUnity": ("GD_CustomItemPools_Aster.Rewards.AsterSkin", 1201),              # Don't Trust Manufacturers
    "Skin_Ma_Jack10": ("GD_CustomItemPools_Aster.Rewards.AsterSkin", 1201),             # Privilege in Check
    "Skin_BHarvest": ("GD_CustomItemPools_Flax.Rewards.FlaxSkins", 1600),               # Trick or Cry
    "Skin_Ma_Jack20": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumVdaySkins", 1801),   # Dia de El Jacko (user: Mad Moxxi's Wedding Day)
}
# keys nothing in BL2 drops (promo/SHiFT packs) while TPS did drop Jack's item: the slot machines' skin
# pool gets these five at map load (Jack only), next to BL2's own Tediore/Vladof Uncommon
SLOT_MACHINE = ("Skin_CyanB", "Skin_GreenC", "Skin_PinkB", "Skin_DahlB", "Skin_MaliwanB")
# no source in either game: TPS shipped them unlocked with the pack (no ProfileEntryIndex); so do we
DEFAULT_UNLOCKED = ("Head_Jack001", "Head_Jack004", "Skin_Gearbox",
                    "Skin_BlueF", "Skin_BlueG", "Skin_BlueH", "Skin_CyanF", "Skin_CyanG", "Skin_CyanH",
                    "Skin_GreenF", "Skin_GreenG", "Skin_GreenH", "Skin_OrangeF", "Skin_OrangeG", "Skin_OrangeH",
                    "Skin_RedF", "Skin_RedG", "Skin_RedH", "Skin_YellowF", "Skin_YellowG", "Skin_YellowH")
ITEMS_PACKAGE = "GD_Doppelganger_Items"
POOLS_PACKAGE = "GD_CustomItemPools_Doppelganger"
ITEMS_GROUP = "Doppel"
PRESENTATION = ITEMS_PACKAGE + ".AttributePresentation_Doppel"
TULIP_STARTUP = "Tulip_Startup_SF"
ITEM_TEMPLATES = {"head": ("GD_Mechro_Items_Tulip.Mechro.Head_Mechro001", "GD_Mechro_Items_Tulip.BalanceDefs.Mechro_Head_Mechro001"),
                  "skin": ("GD_Mechro_Items_Tulip.Mechro.Skin_BanditA", "GD_Mechro_Items_Tulip.BalanceDefs.Mechro_Skin_BanditA")}
POOL_TEMPLATE = "GD_CustomItemPools_tulip.Mechro.Head8"


def item_paths(leaf):
    return (f"{ITEMS_PACKAGE}.{ITEMS_GROUP}.{leaf}", f"{ITEMS_PACKAGE}.BalanceDefs.Doppel_{leaf}")


# BL2 reward keys Jack has no item of. An unclaimed key is not harmless: the engine rolls the keyed
# pool's own contents when the player's class id has no entry for it, which hands out another
# character's head (a player killing Midge-Mong got Gaige's, 2026-09-22). Each of these points at
# the nearest pool Jack does have, so the roll produces a duplicate of his own instead.
EXTRA_KEYS = {
    "Head4": (369, "Head5"),                  # Vermivorous, a raid boss: Jack's other raid head
    "Head10": (378, "Head9"),                 # any badass enemy; the same head In Memoriam gives
    "MinecraftHeads": (379, "Head9"),         # Badass Creeper, a badass like any other
    "Gearbox": (317, "Gray"),                 # promo/SHiFT only, and Jack's Gearbox skin starts unlocked
    "DigitalEdHeads": (381, "Head1"),         # Digital Deluxe entitlement, no Jack head of its own
    "Borderlands1Head": (382, "Head1"),       # BL1 loyalty reward, likewise
}


def pool_path(leaf):
    return f"{POOLS_PACKAGE}.{ITEMS_GROUP}.{UNLOCKS[leaf][0].split('.')[-1]}"


def pool_groups(drop):
    """pool leaf -> [customization leaves] in table order (a shared key holds several items)."""
    groups = {}
    for l in drop:
        groups.setdefault(UNLOCKS[l][0].split(".")[-1], []).append(l)
    return groups


def build_items(b, table):
    """Into the definitions package: Gaige's head/skin item + balance + pool templates copied from
    Tulip_Startup_SF, renamed to ours and cloned per droppable customization, each item on its
    definition, each balance on its item (DlcItemSet None: never DLC content, see classmods.py), each
    pool on its balance. The runtime wires the pools to BL2's keys from customs_unlocks.json."""
    startup = decompressed(BL2_TULIP, TULIP_STARTUP)
    rows = {r["leaf"]: r for r in table.values()}
    missing = [l for l in list(UNLOCKS) + list(SLOT_MACHINE) + list(DEFAULT_UNLOCKED) if l not in rows]
    if missing:
        raise SystemExit(f"unlock table names customizations not built: {missing}")
    drop = [l for l in table if l in UNLOCKS]
    b.names(ITEMS_PACKAGE, POOLS_PACKAGE, "BalanceDefs", "AttributePresentation_Doppel",
            *sorted({f"Doppel_{l}" for l in drop} | set(pool_groups(drop))))
    b.step("upk_copy_exports.py", startup, *ITEM_TEMPLATES["head"], *ITEM_TEMPLATES["skin"], POOL_TEMPLATE,
           "GD_Mechro_Items_Tulip.AttributePresentation_Mechro")
    b.step("upk_relayout.py")
    b.step("upk_rename_export.py",
           f"GD_Mechro_Items_Tulip|Package|-|{ITEMS_PACKAGE}",
           f"GD_Mechro_Items_Tulip.Mechro|Package|-|{ITEMS_GROUP}",
           f"GD_CustomItemPools_tulip|Package|-|{POOLS_PACKAGE}",
           f"GD_CustomItemPools_tulip.Mechro|Package|-|{ITEMS_GROUP}",
           "GD_Mechro_Items_Tulip.AttributePresentation_Mechro|AttributePresentationDefinition|-|AttributePresentation_Doppel")
    tpl_item = {k: f"{ITEMS_PACKAGE}.{ITEMS_GROUP}." + v[0].split(".")[-1] for k, v in ITEM_TEMPLATES.items()}
    tpl_bal = {k: f"{ITEMS_PACKAGE}.BalanceDefs." + v[1].split(".")[-1] for k, v in ITEM_TEMPLATES.items()}
    tpl_pool = f"{POOLS_PACKAGE}.{ITEMS_GROUP}." + POOL_TEMPLATE.split(".")[-1]
    # the templates become the first row of their kind (Gaige's Skin_BanditA / Head8 leaves would
    # otherwise collide with Jack's same-named entries and leave strays); the rest are clones of those
    first = {}
    renames = []
    for l in drop:
        kind = rows[l]["kind"]
        if kind not in first:
            first[kind] = l
            renames += [f"{tpl_item[kind]}|UsableCustomizationItemDefinition|-|{l}", f"{tpl_bal[kind]}|InventoryBalanceDefinition|-|Doppel_{l}"]
    groups = pool_groups(drop)
    first_pool = next(iter(groups))
    renames.append(f"{tpl_pool}|ItemPoolDefinition|-|{first_pool}")
    b.step("upk_rename_export.py", *renames)
    specs = []
    for l in drop:
        kind = rows[l]["kind"]
        if l != first[kind]:
            specs.append(f"{item_paths(first[kind])[0]}|UsableCustomizationItemDefinition|{ITEMS_PACKAGE}.{ITEMS_GROUP}|{l}")
            specs.append(f"{item_paths(first[kind])[1]}|InventoryBalanceDefinition|{ITEMS_PACKAGE}.BalanceDefs|Doppel_{l}")
    for pool in groups:
        if pool != first_pool:
            specs.append(f"{POOLS_PACKAGE}.{ITEMS_GROUP}.{first_pool}|ItemPoolDefinition|{POOLS_PACKAGE}.{ITEMS_GROUP}|{pool}")
    for k in range(0, len(specs), 24):
        b.step("upk_clone_exports.py", *specs[k:k + 24])
        b.step("upk_relayout.py")
    for l in drop:
        item, bal = item_paths(l)
        b.tag(item, "CustomizationDef", f"{DEF_PACKAGE_OF(rows[l])}.Doppel.{l}|CustomizationDefinition")
        b.tag(item, "CustomPresentations[0]", PRESENTATION + "|AttributePresentationDefinition")
        b.tag(bal, "InventoryDefinition", item + "|UsableCustomizationItemDefinition")
        b.tag(bal, "DlcItemSet", "None")
    for pool, leaves in groups.items():
        path = f"{POOLS_PACKAGE}.{ITEMS_GROUP}.{pool}"
        if len(leaves) > 1:
            b.step("upk_struct_array_dup.py", path, "BalancedItems", str(len(leaves)))
            b.step("upk_relayout.py")
        for k, l in enumerate(leaves):
            b.tag(path, f"BalancedItems[{k}].InvBalanceDefinition", item_paths(l)[1] + "|InventoryBalanceDefinition")
    b.step("upk_relayout.py")
    unlocks = {
        "pools": dict(
            {l: {"pool": (UNLOCKS[l][0] if "." in UNLOCKS[l][0] else MAIN_REWARDS + UNLOCKS[l][0]), "key": UNLOCKS[l][1], "ours": pool_path(l)} for l in drop},
            **{f"BL2_{pool}": {"pool": MAIN_REWARDS + pool, "key": key,
                               "ours": f"{POOLS_PACKAGE}.{ITEMS_GROUP}.{ours}"} for pool, (key, ours) in EXTRA_KEYS.items()},
        ),
        "items": {l: item_paths(l)[0] for l in drop},
        "balances": {l: item_paths(l)[1] for l in drop},
        "slot_machine": [pool_path(l) for l in SLOT_MACHINE],
        "default_unlocked": list(DEFAULT_UNLOCKED),
        "presentation": PRESENTATION,
    }
    out = os.path.join(HERE, "customs_unlocks.json")
    json.dump(unlocks, open(out, "w"), indent=1)
    print(f"   {len(drop)} unlock items/balances in {len(groups)} pools; {len(SLOT_MACHINE)} slot-machine, {len(DEFAULT_UNLOCKED)} default-unlocked; {out}")
    return drop


def DEF_PACKAGE_OF(row):
    return "GD_DefaultCustoms_Doppelganger" if row["index"] == 0 else "GD_AllCustoms_Doppelganger"


def build_defs(table):
    """Doppelganger_Customs.upk: every CustomizationDefinition of the table (plus Jack's two defaults),
    cloned from Gaige's Head_Mechro001 definition in the head template, under
    GD_AllCustoms_Doppelganger.Doppel / GD_DefaultCustoms_Doppelganger.Doppel. Loaded at slot
    registration; the CD_ files' forced-export copies then reuse these linker-loaded objects (a
    runtime-constructed twin of a package's export is a fatal error at load, 2026-09-16)."""
    tpl = decompressed(BL2_TULIP, HEAD_TEMPLATE)
    rows = DEFAULT_ROWS + list(table.values())
    src_def = "GD_AllCustoms_Tulip.Mechro.Head_Mechro001"
    b = Build(tpl)
    b.step("upk_relayout.py")
    b.names("GD_AllCustoms_Doppelganger", "GD_DefaultCustoms_Doppelganger", "Doppel", "CustomizationUsage_ExtraPlayerC", "CustomizationType_Skin",
            *sorted({r["leaf"] for r in rows}))
    b.step("upk_add_import.py", USAGE_IMPORT, "WillowGame.CustomizationType_Skin|Core|Class")
    b.step("upk_clone_exports.py", "GD_AllCustoms_Tulip|Package|-|GD_AllCustoms_Doppelganger", "GD_AllCustoms_Tulip|Package|-|GD_DefaultCustoms_Doppelganger")
    b.step("upk_relayout.py")                  # the clones' data lands after the export table
    b.step("upk_clone_exports.py", "GD_AllCustoms_Tulip.Mechro|Package|GD_AllCustoms_Doppelganger|Doppel", "GD_AllCustoms_Tulip.Mechro|Package|GD_DefaultCustoms_Doppelganger|Doppel")
    b.step("upk_relayout.py")
    specs = [f"{src_def}|CustomizationDefinition|{'GD_DefaultCustoms_Doppelganger' if r['index'] == 0 else 'GD_AllCustoms_Doppelganger'}.Doppel|{r['leaf']}" for r in rows]
    for k in range(0, len(specs), 20):
        b.step("upk_clone_exports.py", *specs[k:k + 20])
        b.step("upk_relayout.py")
    for r in rows:
        path = f"{'GD_DefaultCustoms_Doppelganger' if r['index'] == 0 else 'GD_AllCustoms_Doppelganger'}.Doppel.{r['leaf']}"
        b.tag(path, "UsageFlags[0]", "WillowGame.CustomizationUsage_ExtraPlayerC")
        b.tag(path, "ProfileEntryIndex", str(int(r["index"])))
        b.tag(path, "DlcCustomizationSetDef", "None")
        if r["kind"] == "skin":
            b.tag(path, "CustomizationType", "WillowGame.CustomizationType_Skin")
        b.step("upk_set_str.py", path, "PackageName", r["package"])
        b.step("upk_set_str.py", path, "CustomizationDataName", r["data"])
        b.step("upk_set_str.py", path, "CustomizationName", r["name"])
    b.step("upk_relayout.py")
    drop = build_items(b, table)
    os.makedirs(OUT, exist_ok=True)
    dst = os.path.join(OUT, DEFS_FILE + ".upk")
    b.finish(dst)
    print(f"wrote {dst} ({os.path.getsize(dst)} B): {len(rows)} definitions, {len(drop)} unlock items")
    for r in rows[:2] + rows[-1:]:
        path = f"{'GD_DefaultCustoms_Doppelganger' if r['index'] == 0 else 'GD_AllCustoms_Doppelganger'}.Doppel.{r['leaf']}"
        print("   " + dump(dst, path).replace(chr(10), chr(10) + "   ").strip())
    for path in (item_paths(drop[0])[0], item_paths(drop[0])[1], pool_path(drop[0])):
        print("   " + dump(dst, path).replace(chr(10), chr(10) + "   ").strip())
    return dst


def build_defaults():
    """The default head ("Jack") and skin ("Jack's Regular Attire"): the two CD_Doppelganger_*_Default_SF
    packages built on 2026-09-05 from Gaige's, whose definition copies still sat in GD_DefaultCustoms_Tulip.Mechro
    with her usage flag and DLC set. They move to GD_DefaultCustoms_Doppelganger.Doppel with the same tags as
    the definitions package's rows (usage _ExtraPlayerC, no DLC set, profile entry 300), so the copy the CD
    file carries matches the object customs.py registers and the new-character screen shows Jack in them.
    Source: the decompressed originals kept in DEFAULTS_SRC (their compressed form was lost to the first,
    misaligned rebuild on 2026-09-17; upk_decompress.py's summary bug, fixed the same day)."""
    for kind in ("Head", "Skin"):
        name = f"CD_Doppelganger_{kind}_Default_SF"
        src = os.path.join(DEFAULTS_SRC, name + ".original_decompressed.upk")
        b = Build(src, verify=True)
        b.step("upk_relayout.py")
        b.names("GD_DefaultCustoms_Doppelganger", "Doppel", "CustomizationUsage_ExtraPlayerC")
        b.step("upk_add_import.py", USAGE_IMPORT)
        b.step("upk_relayout.py")
        b.step("upk_rename_export.py", "GD_DefaultCustoms_Tulip|Package|-|GD_DefaultCustoms_Doppelganger", "GD_DefaultCustoms_Tulip.Mechro|Package|-|Doppel")
        path = f"GD_DefaultCustoms_Doppelganger.Doppel.{kind}_Default"
        b.tag(path, "UsageFlags[0]", "WillowGame.CustomizationUsage_ExtraPlayerC")
        b.tag(path, "DlcCustomizationSetDef", "None")
        b.tag(path, "ProfileEntryID", "300")
        os.makedirs(OUT, exist_ok=True)
        dst = os.path.join(OUT, name + ".upk")
        b.finish(dst)
        problems = tag_problems(Pkg(dst))
        if problems:
            raise SystemExit(f"{dst}: {problems[0]}")
        print(f"wrote {dst} ({os.path.getsize(dst)} B)")
        print("   " + dump(dst, path).replace(chr(10), chr(10) + "   ").strip())


def tag_problems(pkg):
    """Every export's tagged-property chain walked from its start: a name or type index out of range means
    the export data no longer line up with the export table."""
    import struct
    t, nn = pkg.t, len(pkg.names)
    problems = []
    for i in range(1, len(pkg.exports) + 1):
        _, _, _, _, size, off = pkg.exports[i - 1]
        if off < 0 or size < 0 or off + size > len(t):
            problems.append(f"{pkg.obj_path(i)}: export data {off}+{size} outside the {len(t)} B file")
            continue
        q = off + (8 if is_component_class(pkg.class_of(i)) else 4)
        end = off + size
        while q + 8 <= end:
            ni = struct.unpack_from("<i", t, q)[0]
            if not 0 <= ni < nn:
                problems.append(f"{pkg.obj_path(i)}: name index {ni} at +{q - off}")
                break
            if pkg.names[ni] == "None":
                break
            ti = struct.unpack_from("<i", t, q + 8)[0]
            if not 0 <= ti < nn:
                problems.append(f"{pkg.obj_path(i)}: type index {ti} at +{q + 8 - off}")
                break
            typ, psize = pkg.names[ti], struct.unpack_from("<i", t, q + 16)[0]
            q += 24 + (8 if typ in ("StructProperty", "ByteProperty") else 0) + (1 if typ == "BoolProperty" else psize)
    return problems


def check(files=None):
    """Offline sanity pass over the built packages: every tagged property name/type index in range, every
    MIC tail texture reference a real object, and no import-sized negative int past the texture list
    (the "Bad name index -82/485" a blanket tail substitution produced on 23 skins, 2026-09-16)."""
    import struct
    from upk_import_shadercache import Package
    from upk_fix_packed_mesh import trailer
    files = files or sorted(f for f in os.listdir(OUT) if f.endswith(".upk"))
    bad = 0
    for f in files:
        fp = os.path.join(OUT, f)
        pkg, p = Pkg(fp), Package(fp)
        problems = tag_problems(pkg)
        for i in range(1, len(pkg.exports) + 1):
            cls = pkg.class_of(i).split(".")[-1]
            if cls == "MaterialInstanceConstant":
                _, _, tail = trailer(p, pkg.obj_path(i))
                n = struct.unpack_from("<i", tail, 32)[0]
                refs = struct.unpack_from(f"<{n}i", tail, 36) if 0 < n < 64 else ()
                if not refs or any(v == 0 or v > len(pkg.exports) or -v > len(pkg.imports) for v in refs):
                    problems.append(f"{pkg.obj_path(i)}: tail texture list {refs}")
                stray = [(k, v) for k in range(36 + 4 * n, len(tail) - 3, 4) for v in [struct.unpack_from("<i", tail, k)[0]] if -len(pkg.imports) - 1 < v < 0]
                if stray:
                    problems.append(f"{pkg.obj_path(i)}: import-sized ints past the texture list {stray[:3]}")
        if problems:
            bad += 1
            print(f"{f}: " + "; ".join(problems))
    print(f"check: {len(files)} file(s), {bad} with problems")
    return bad


def main(argv):
    what = argv[0] if argv else "heads"
    if what == "check":
        raise SystemExit(1 if check(argv[1:]) else 0)
    table_path = os.path.join(HERE, "customs_table.json")
    table = json.load(open(table_path)) if os.path.exists(table_path) else {}
    if what == "heads":
        heads = argv[1:] or tps_heads()
        for x in heads:
            table[f"Head_{x}"] = build_head(x, profile_index(table, f"Head_{x}", "head"))
        json.dump(table, open(table_path, "w"), indent=1)
        print(f"table: {table_path} ({len(table)} entries)")
    elif what == "skins":
        skins = argv[1:] or tps_skins()
        for x in skins:
            table[f"Skin_{x}"] = build_skin(x, profile_index(table, f"Skin_{x}", "skin"))
        json.dump(table, open(table_path, "w"), indent=1)
        print(f"table: {table_path} ({len(table)} entries)")
    elif what == "defs":
        build_defs(table)
    elif what == "defaults":
        build_defaults()
    else:
        raise SystemExit("heads | skins | defs | defaults | check")
    coop_finish()


def coop_finish() -> None:
    """What a joining client needs after any rebuild here (co-op test on one PC, 2026-10-06). The cloned definitions
    come out with NetIndex -1 and new inner packages with no GUID. Then the host's skin choice reached the client as
    nothing (default skin there), and an unknown package name dropped the join. So: stamp the GUIDs, rebuild the
    GuidCache, and give every object of ours one NetIndex across all files."""
    import subprocess
    import build_guidcache as gc
    for args in (["upk_stamp_package_guids.py"] + gc.OURS, ["build_guidcache.py"], ["upk_netindex_sync.py"]):
        r = subprocess.run([sys.executable, os.path.join(HERE, args[0])] + args[1:], capture_output=True, text=True)
        lines = (r.stdout + r.stderr).strip().splitlines()
        print(f"co-op: {args[0]}: {lines[-1] if lines else '(no output)'}")
        if r.returncode:
            raise SystemExit(f"co-op step {args[0]} failed")
    print("co-op: a package with no budget entry is reported above; give it one with "
          "upk_fix_net_indices.py --only=<package> <file>. Then delta_make.py.")


if __name__ == "__main__":
    main(sys.argv[1:])
