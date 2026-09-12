"""
General-purpose research console commands for TPS.

The point, per the project's own hard-won lesson: a raw .upk export only
serializes properties that DIFFER from their class defaults, so anything left
at a default is invisible to file-level inspection no matter how carefully it
is done -- while a live property read resolves it correctly either way. UPK
Explorer is still the right tool for seeing what EXISTS and for editing; this
is the right tool for finding out what a thing actually IS at runtime.

Deliberately generic (nothing here is Digi-Jack specific except the default
paths in `tpsclone`), so the same file drops into the BL2 mod unchanged.

    tpsfind <text>       -- every loaded object whose path contains <text>,
                            grouped by class.
    tpsdump <path>       -- full property list of one object, by path. Walks
                            BehaviorSequences too when the object has them.
    tpsclone             -- the live Digi-Jack clones while the action skill
                            is running: pawn properties plus EVERY component,
                            with the visual fields spelled out. This is the
                            one that says how to rebuild the look.
"""

import unrealsdk
from unrealsdk.commands import add_command

_MAX_RESULTS = 300

_CLASSES_TO_SEARCH = (
    "MaterialInstanceConstant",
    "Material",
    "Texture2D",
    "SkeletalMesh",
    "StaticMesh",
    "AnimSet",
    "AnimSequence",
    "WillowAnimTree",
    "ParticleSystem",
    "AIClassDefinition",
    "BodyClassDefinition",
    "WillowAIPawn",
    "SkillDefinition",
    "AttributeDefinition",
    "BehaviorProviderDefinition",
    "PopulationDefinition",
    "AIPawnBalanceDefinition",
    # Character-level definitions and HUD movies -- tpsfind PlayerNameId came
    # back empty because these classes were not in the search list.
    "PlayerNameIdentifierDefinition",
    "PlayerClassDefinition",
    "SwfMovie",
)

# Component properties worth reporting verbatim -- these are exactly the fields
# that decide how a pawn LOOKS, which is what a rebuild needs.
_COMPONENT_FIELDS = (
    "SkeletalMesh",
    "StaticMesh",
    "AnimTreeTemplate",
    "AnimSets",
    "PhysicsAsset",
    "Materials",
    "Translation",
    "Rotation",
    "Scale",
    "Scale3D",
    "ParentAnimComponent",
    "Template",
    "LightEnvironment",
    "HiddenGame",
    "bOwnerNoSee",
    "CollisionHeight",
    "CollisionRadius",
    "LikenessOf",
)


import os as _os
import time as _time

# The SDK log is overwritten every session, and a dump captured one evening
# is gone by the next. Everything logged here is ALSO appended to a file
# beside this module, so a comparison can be done across sessions and games.
_DUMP_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "tps_dump.log")


def _log(msg: str) -> None:
    unrealsdk.logging.info(f"[TPSResearch] {msg}")
    try:
        with open(_DUMP_FILE, "a", encoding="utf-8") as fh:
            fh.write(msg + chr(10))
    except Exception:
        pass


def _stamp(command: str, line: str) -> None:
    _log(chr(10) + f"===== {_time.strftime('%Y-%m-%d %H:%M:%S')}  {command}: {line.strip()} =====")


def _path(obj) -> str:
    try:
        return obj._path_name()
    except Exception:
        return repr(obj)


def _dump_properties(obj, label: str, indent: str = "  ") -> None:
    if obj is None:
        _log(f"{label}: <None>")
        return
    _log(f"--- {label}: {_path(obj)} ---")
    try:
        names = sorted(n for n in dir(obj) if not n.startswith("_"))
    except Exception as e:  # noqa: BLE001
        _log(f"{indent}dir() failed: {e!r}")
        return
    for name in names:
        try:
            value = getattr(obj, name)
        except Exception as e:  # noqa: BLE001
            _log(f"{indent}{name} = <failed: {e!r}>")
            continue
        if callable(value):
            continue
        _log(f"{indent}{name} = {value}")


def _dump_behavior_graph(obj) -> None:
    """Walk BehaviorSequences if this object has any -- otherwise do nothing."""
    try:
        sequences = list(obj.BehaviorSequences)
    except Exception:
        return
    _log(f"  == behavior graph: {len(sequences)} sequence(s) ==")
    for seq_index, sequence in enumerate(sequences):
        try:
            seq_name = sequence.BehaviorSequenceName
        except Exception:
            seq_name = "<unnamed>"
        _log(f"   [{seq_index}] '{seq_name}'")
        for field in ("BehaviorData2", "EventData2", "VariableData", "ConsolidatedOutputLinkData"):
            try:
                entries = list(getattr(sequence, field))
            except Exception:
                continue
            if not entries:
                continue
            _log(f"      {field}: {len(entries)}")
            for entry in entries[:80]:
                try:
                    _log(f"         {entry}")
                except Exception:
                    pass


def _tpsfind(line: str, cmd_len: int) -> None:
    _stamp('tpsfind', line)
    needle = line[cmd_len:].strip().lower()
    if not needle:
        _log("usage: tpsfind <text>")
        return
    total = 0
    for class_name in _CLASSES_TO_SEARCH:
        try:
            objects = list(unrealsdk.find_all(class_name))
        except Exception:
            continue
        hits = sorted({_path(o) for o in objects if needle in _path(o).lower()})
        if hits:
            _log(f"=== {class_name} ({len(hits)}) ===")
            for path in hits[:_MAX_RESULTS]:
                _log(f"   {path}")
            total += len(hits)
    _log(f"tpsfind '{needle}': {total} match(es)")


def _tpsdump(line: str, cmd_len: int) -> None:
    _stamp('tpsdump', line)
    target = line[cmd_len:].strip()
    if not target:
        _log("usage: tpsdump <object path>   (e.g. tpsdump GD_Quince_JackClone.Pawn.Pawn_DigiJack)")
        return
    obj = None
    try:
        obj = unrealsdk.find_object("Object", target)
    except Exception as e:  # noqa: BLE001
        _log(f"find_object('{target}') failed: {e!r}")
        # A package that nothing has referenced yet will not be resident; try
        # pulling it in by its leading package name before giving up.
        package = target.split(".")[0]
        try:
            unrealsdk.load_package(package)
            obj = unrealsdk.find_object("Object", target)
            _log(f"loaded package '{package}' and resolved it")
        except Exception as e2:  # noqa: BLE001
            _log(f"load_package('{package}') failed too: {e2!r}")
            return
    _dump_properties(obj, target)
    _dump_behavior_graph(obj)


def _dump_pawn_fully(pawn, label: str) -> None:
    _dump_properties(pawn, label)

    # Components carry the actual look, and they are separate objects the
    # property dump only prints by name.
    seen = set()
    for attr in ("Mesh", "HeadMesh", "CylinderComponent", "CollisionComponent"):
        try:
            component = getattr(pawn, attr)
        except Exception:
            continue
        if component is None or _path(component) in seen:
            continue
        seen.add(_path(component))
        _log(f"  >> component via pawn.{attr}")
        for field in _COMPONENT_FIELDS:
            try:
                value = getattr(component, field)
            except Exception:
                continue
            _log(f"       {field} = {value}")

    # Everything else hanging off the actor -- wrist lasers, particle systems,
    # the gear-likeness shield prop, and so on.
    try:
        components = list(pawn.AllComponents)
    except Exception:
        try:
            components = list(pawn.Components)
        except Exception:
            components = []
    _log(f"  >> {len(components)} attached component(s)")
    for component in components:
        if component is None:
            continue
        path = _path(component)
        if path in seen:
            continue
        seen.add(path)
        try:
            class_name = component.Class.Name
        except Exception:
            class_name = "?"
        details = []
        for field in _COMPONENT_FIELDS:
            try:
                value = getattr(component, field)
            except Exception:
                continue
            if value is None:
                continue
            details.append(f"{field}={value}")
        _log(f"       [{class_name}] {path}")
        for detail in details:
            _log(f"           {detail}")


def _tpsclone(line: str, cmd_len: int) -> None:
    _stamp('tpsclone', line)
    """
    Dump the live Digi-Jack clones. Run it WHILE the action skill is active.

    Reads the clones straight off the running OzDoppelgangingActionSkill rather
    than searching for pawns, so there is no doubt about which pawns these are.
    """
    skills = []
    try:
        skills = [s for s in unrealsdk.find_all("OzDoppelgangingActionSkill")]
    except Exception as e:  # noqa: BLE001
        _log(f"find_all failed: {e!r}")
        return
    if not skills:
        _log("no OzDoppelgangingActionSkill in memory")
        return

    for skill in skills:
        if "Default__" in _path(skill):
            continue
        _log(f"=== skill {_path(skill)} ===")
        _dump_properties(skill, "action skill")
        _dump_behavior_graph(skill)
        found_any = False
        for slot in ("JackClone", "JackClone2", "JackClone3", "JackClone4"):
            try:
                clone = getattr(skill, slot)
            except Exception:
                continue
            if clone is None:
                continue
            found_any = True
            _dump_pawn_fully(clone, f"clone slot {slot}")
        if not found_any:
            _log("   (no clone slots populated -- run this while the skill is actually running)")




def _fall_find_clones():
    """TPS: the live Digi-Jacks straight off the running action skill."""
    out = []
    try:
        skills = [s for s in unrealsdk.find_all("OzDoppelgangingActionSkill", exact=False) if "Default__" not in _path(s)]
    except Exception:
        return out
    for skill in skills:
        for slot in ("JackClone", "JackClone2"):
            try:
                out.append((slot, getattr(skill, slot)))
            except Exception:
                pass
    return out

# ---------------------------------------------------------------- fall watch
_fall_state = {"until": 0.0, "next": 0.0, "hooked": False, "seen": set(), "t0": None, "cmd": "", "gravity_logged": False}


def _fall_tick(obj, args, ret, func):
    """PlayerTick sampler behind *fallwatch: every 0.1s, each clone's physics and Z."""
    now = _time.monotonic()
    if now >= _fall_state["until"]:
        try:
            unrealsdk.hooks.remove_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "fallwatch")
        except Exception:
            pass
        _fall_state["hooked"] = False
        _log(f"{_fall_state['cmd']}: done")
        return
    if now < _fall_state["next"]:
        return
    _fall_state["next"] = now + 0.1
    pc = obj
    if not _fall_state["gravity_logged"]:
        _fall_state["gravity_logged"] = True
        try:
            wi = pc.WorldInfo
            _log(
                f"gravity: WorldInfo GlobalGravityZ={wi.GlobalGravityZ} DefaultGravityZ={wi.DefaultGravityZ} "
                f"WorldGravityZ={wi.WorldGravityZ} GetGravityZ()={wi.GetGravityZ()} RBScaling={wi.RBPhysicsGravityScaling}"
            )
        except Exception as e:  # noqa: BLE001
            _log(f"gravity: WorldInfo read failed {e!r}")
        try:
            p = pc.Pawn
            _log(f"gravity: player pawn GetGravityZ()={p.GetGravityZ()} CustomGravityScaling={getattr(p, 'CustomGravityScaling', '?')} PhysicsVolume={p.PhysicsVolume}")
        except Exception as e:  # noqa: BLE001
            _log(f"gravity: player pawn read failed {e!r}")
    clones = _fall_find_clones()
    if not clones:
        return
    if _fall_state["t0"] is None:
        _fall_state["t0"] = now
    t = now - _fall_state["t0"]
    for label, pawn in clones:
        if pawn is None:
            continue
        path = _path(pawn)
        first = path not in _fall_state["seen"]
        if first:
            _fall_state["seen"].add(path)
            try:
                _log(
                    f"NEW {label} {path}: GetGravityZ()={pawn.GetGravityZ()} CustomGravityScaling={getattr(pawn, 'CustomGravityScaling', '?')} "
                    f"bSimulateGravity={pawn.bSimulateGravity} bSimGravityDisabled={getattr(pawn, 'bSimGravityDisabled', '?')} "
                    f"WalkingPhysics={getattr(pawn, 'WalkingPhysics', '?')} LandMovementState={getattr(pawn, 'LandMovementState', '?')} "
                    f"MaxFallSpeed={pawn.MaxFallSpeed} AIMaxFallSpeedFactor={getattr(pawn, 'AIMaxFallSpeedFactor', '?')} "
                    f"bLimitFallAccel={getattr(pawn, 'bLimitFallAccel', '?')} PhysicsVolume={pawn.PhysicsVolume} "
                    f"AIClass.Physics={getattr(pawn.AIClass, 'Physics', '?')}"
                )
            except Exception as e:  # noqa: BLE001
                _log(f"NEW {label} {path}: static read failed {e!r}")
        try:
            vert = pawn.GetVertDistToNavMesh()
        except Exception:
            vert = "?"
        try:
            _log(
                f"t={t:5.2f} {label} phys={int(pawn.Physics)} z={pawn.Location.Z:.1f} vz={pawn.Velocity.Z:.1f} "
                f"vertDist={vert} base={pawn.Base} ground={getattr(pawn, 'OnGround', '?')}"
            )
        except Exception as e:  # noqa: BLE001
            _log(f"t={t:5.2f} {label} read failed {e!r}")


def _fallwatch_command(line: str, cmd_len: int, name: str) -> None:
    _stamp(name, line)
    seconds = 12.0
    try:
        seconds = float(line[cmd_len:].strip() or 12.0)
    except Exception:
        pass
    now = _time.monotonic()
    _fall_state.update({"until": now + seconds, "next": now, "seen": set(), "t0": None, "cmd": name, "gravity_logged": False})
    if not _fall_state["hooked"]:
        unrealsdk.hooks.add_hook(
            "WillowGame.WillowPlayerController:PlayerTick",
            unrealsdk.hooks.Type.POST,
            "fallwatch",
            _fall_tick,
        )
        _fall_state["hooked"] = True
    _log(f"{name}: sampling clones every 0.1s for {seconds:.0f}s -- cast the skill now")


add_command("tpsfallwatch", lambda line, cmd_len: _fallwatch_command(line, cmd_len, "tpsfallwatch"))

# ---------------------------------------------------------------- anim tree dump
_ANIM_SEQ_FIELDS = ("AnimSeqName", "AnimSeq", "bPlaying", "bLooping", "Rate", "CurrentTime", "NodeTotalWeight", "bRelevant", "bCauseActorAnimEnd")
_ANIM_NODE_FIELDS = ("NodeName", "NodeTotalWeight", "bRelevant", "ActiveChildIndex", "Child2Weight", "BlendTimeToGo", "bSkipTickWhenZeroWeight", "bSkipBlendWhenNotRendered")


def _dump_anim_node(node, depth, seen, out):
    if node is None:
        out.append("  " * depth + "<None>")
        return
    key = _path(node)
    cls = "?"
    try:
        cls = node.Class.Name
    except Exception:
        pass
    line = "  " * depth + f"[{cls}] {key.split('.')[-1]}"
    if key in seen:
        out.append(line + " (seen)")
        return
    seen.add(key)
    details = []
    for f in (_ANIM_SEQ_FIELDS if "Sequence" in cls else _ANIM_NODE_FIELDS):
        try:
            details.append(f"{f}={getattr(node, f)}")
        except Exception:
            pass
    out.append(line + "  " + " ".join(details))
    try:
        children = list(node.Children)
    except Exception:
        children = []
    for i, child in enumerate(children):
        try:
            w = child.Weight
            nm = child.Name
            anim = child.Anim
        except Exception:
            w, nm, anim = "?", "?", None
        out.append("  " * (depth + 1) + f"child[{i}] '{nm}' weight={w}")
        _dump_anim_node(anim, depth + 2, seen, out)


def _dump_pawn_anim(pawn, label):
    out = [f"=== {label} {_path(pawn)} ==="]
    try:
        mesh = pawn.Mesh
    except Exception:
        out.append("  no Mesh")
        _log("\n".join(out))
        return
    for f in ("bPauseAnims", "bNoSkeletonUpdate", "bUpdateSkelWhenNotRendered", "bTickAnimNodesWhenNotRendered",
              "bIgnoreControllersWhenNotRendered", "bForceRefpose", "bHasBeenRendered", "LastRenderTime",
              "AnimTreeTemplate", "AnimSets", "PhysicsAsset", "bHasPhysicsAssetInstance", "bSyncActorLocationToRootRigidBody",
              "TickGroup", "bTickInEditor", "HiddenGame", "bOwnerNoSee", "bEnableFullAnimWeightBodies"):
        try:
            out.append(f"  Mesh.{f} = {getattr(mesh, f)}")
        except Exception:
            pass
    for f in ("Physics", "bHidden", "DrivenVehicle", "SpecialMove", "bPlayedDeath", "Health", "GroundSpeed", "Velocity"):
        try:
            out.append(f"  pawn.{f} = {getattr(pawn, f)}")
        except Exception:
            pass
    try:
        wi = pawn.WorldInfo
        out.append(f"  WorldInfo.TimeSeconds = {wi.TimeSeconds} Pauser={wi.Pauser}")
    except Exception:
        pass
    try:
        root = mesh.Animations
    except Exception:
        root = None
    out.append(f"  Mesh.Animations (root) = {root}")
    seen = set()
    _dump_anim_node(root, 1, seen, out)
    try:
        for ctrl_list in list(mesh.Animations.SkelControlLists):
            out.append(f"  SkelControlList bone={ctrl_list.BoneName} ctrl={ctrl_list.ControlHead}")
    except Exception:
        pass
    _log("\n".join(out))


def _tpsanim(line: str, cmd_len: int) -> None:
    _stamp('tpsanim', line)
    """Console command: `tpsanim`. Live anim-tree state of every Digi-Jack: mesh flags, every node, weights, playing/looping."""
    clones = _fall_find_clones()
    if not clones:
        _log("no live clones -- cast first")
    for label, pawn in clones:
        if pawn is not None:
            _dump_pawn_anim(pawn, label)


add_command("tpsanim", _tpsanim)

# ---------------------------------------------------------------- material dump
def _find_any(path):
    try:
        return unrealsdk.find_object("Object", path)
    except Exception:
        pass
    package = path.split(".")[0]
    try:
        unrealsdk.load_package(package)
        return unrealsdk.find_object("Object", path)
    except Exception:
        return None


def _dump_material(obj, depth=0):
    ind = "  " * depth
    if obj is None:
        _log(ind + "<None>")
        return
    try:
        cls = obj.Class.Name
    except Exception:
        cls = "?"
    _log(f"{ind}=== [{cls}] {_path(obj)} ===")
    # instance: parent + overridden parameters
    for field in ("ScalarParameterValues", "VectorParameterValues", "TextureParameterValues", "FontParameterValues"):
        try:
            entries = list(getattr(obj, field))
        except Exception:
            continue
        for e in entries:
            try:
                name = e.ParameterName
            except Exception:
                name = "?"
            val = None
            for vf in ("ParameterValue",):
                try:
                    val = getattr(e, vf)
                except Exception:
                    pass
            _log(f"{ind}  {field[:-15]:8s} {name} = {val}")
    for field in ("BlendMode", "LightingModel", "TwoSided", "bUsedWithSkeletalMesh", "OpacityMaskClipValue", "bIsMasked", "PhysMaterial"):
        try:
            _log(f"{ind}  {field} = {getattr(obj, field)}")
        except Exception:
            pass
    # master: parameter expressions
    try:
        expressions = list(obj.Expressions)
    except Exception:
        expressions = []
    params = []
    for ex in expressions:
        if ex is None:
            continue
        try:
            ecls = ex.Class.Name
        except Exception:
            continue
        if "Parameter" not in ecls:
            continue
        try:
            pname = ex.ParameterName
        except Exception:
            pname = "?"
        default = ""
        for df in ("DefaultValue", "Texture"):
            try:
                default = f" default={getattr(ex, df)}"
                break
            except Exception:
                pass
        try:
            group = f" group={ex.Group}"
        except Exception:
            group = ""
        params.append(f"{ind}  param [{ecls.replace('MaterialExpression', '')}] {pname}{default}{group}")
    if expressions:
        _log(f"{ind}  {len(expressions)} expression(s), {len(params)} parameter(s):")
        for line in sorted(params):
            _log(line)
    # walk up
    try:
        parent = obj.Parent
    except Exception:
        parent = None
    if parent is not None and depth < 4:
        _dump_material(parent, depth + 1)


def _matdump_command(line: str, cmd_len: int, name: str) -> None:
    _stamp(name, line)
    target = line[cmd_len:].strip()
    if not target:
        _log(f"usage: {name} <material or instance path>")
        return
    obj = _find_any(target)
    if obj is None:
        _log(f"{target}: not found (even after load_package)")
        return
    _dump_material(obj)


add_command("tpsmat", lambda line, cmd_len: _matdump_command(line, cmd_len, "tpsmat"))
# ---------------------------------------------------------------- material graph dump
_ROOT_INPUTS = ("DiffuseColor", "DiffusePower", "EmissiveColor", "SpecularColor", "SpecularPower", "Opacity",
                "OpacityMask", "Distortion", "TwoSidedLightingMask", "TwoSidedLightingColor", "Normal",
                "CustomLighting", "CustomSkylightDiffuse", "AnisotropicDirection", "WorldPositionOffset",
                "WorldDisplacement", "TessellationMultiplier", "SubsurfaceInscatteringColor",
                "SubsurfaceAbsorptionColor", "SubsurfaceScatteringRadius")
_EXPR_SCALARS = ("ParameterName", "Texture", "DefaultValue", "R", "G", "B", "A", "Period", "SpeedX", "SpeedY",
                 "CoordinateIndex", "UTiling", "VTiling", "Exponent", "ConstA", "ConstB", "ConstAlpha", "Const",
                 "Desc", "Group", "Function", "MinValue", "MaxValue", "ClampMode", "Value", "SamplerType",
                 "Fraction", "MaskR", "MaskG", "MaskB", "MaskA", "ConstCoordinate", "Sequence", "bUnMirrorU", "bUnMirrorV",
                 "Code", "Description", "Variable", "InputName", "Component", "bRelative", "MaterialFunction",
                 "AGreaterThanB", "AEqualsB", "ALessThanB", "ThresholdSum", "Threshold", "Mode", "TextureOverrides")


def _expr_inputs(expr):
    """[(input name, target expression, mask string)] for every ExpressionInput on an expression."""
    out = []
    try:
        names = [n for n in dir(expr) if not n.startswith("_")]
    except Exception:
        return out
    for n in names:
        if n in _EXPR_SCALARS or n in ("Class", "Outer", "Name", "ObjectArchetype", "Material", "Expressions", "Comments", "Compiler"):
            continue
        try:
            v = getattr(expr, n)
        except Exception:
            continue
        if callable(v):
            continue
        try:
            target = v.Expression
        except Exception:
            continue
        mask = ""
        try:
            if v.Mask:
                mask = "." + "".join(ch for ch, on in (("r", v.MaskR), ("g", v.MaskG), ("b", v.MaskB), ("a", v.MaskA)) if on)
        except Exception:
            pass
        out.append((n, target, mask))
    return out


def _matgraph_command(line: str, cmd_len: int, name: str) -> None:
    _stamp(name, line)
    target = line[cmd_len:].strip()
    obj = _find_any(target) if target else None
    if obj is None:
        _log(f"usage: {name} <material or instance path>  (not found: {target!r})")
        return
    mat = obj
    for _ in range(6):
        try:
            parent = mat.Parent
        except Exception:
            break
        if parent is None:
            break
        mat = parent
    _log(f"=== graph of {_path(mat)} (reached from {_path(obj)}) ===")
    try:
        exprs = [e for e in mat.Expressions]
    except Exception as e:  # noqa: BLE001
        _log(f"no Expressions ({e!r})")
        return
    index = {}
    for i, e in enumerate(exprs):
        if e is not None:
            index[_path(e)] = i
    def ref(e, index=index):
        if e is None:
            return "None"
        return f"#{index.get(_path(e), '?')}"
    for f in ("BlendMode", "LightingModel", "TwoSided", "bIsMasked", "OpacityMaskClipValue", "bUsedWithSkeletalMesh", "bUsedWithParticleSprites"):
        try:
            _log(f"  {f} = {getattr(mat, f)}")
        except Exception:
            pass
    for f in _ROOT_INPUTS:
        try:
            v = getattr(mat, f)
            if v.Expression is not None:
                mask = ""
                try:
                    if v.Mask:
                        mask = "." + "".join(ch for ch, on in (("r", v.MaskR), ("g", v.MaskG), ("b", v.MaskB), ("a", v.MaskA)) if on)
                except Exception:
                    pass
                _log(f"  ROOT {f} <- {ref(v.Expression)}{mask}")
        except Exception:
            pass
    for i, e in enumerate(exprs):
        if e is None:
            _log(f"  #{i}: None")
            continue
        try:
            cls = e.Class.Name.replace("MaterialExpression", "")
        except Exception:
            cls = "?"
        props = []
        for f in _EXPR_SCALARS:
            try:
                v = getattr(e, f)
            except Exception:
                continue
            if v is None or v == "" or (isinstance(v, (int, float)) and v == 0 and f not in ("DefaultValue", "R", "G", "B", "A")):
                continue
            props.append(f"{f}={v}")
        inputs = [f"{n}<-{ref(t)}{m}" for n, t, m in _expr_inputs(e) if t is not None]
        _log(f"  #{i} [{cls}] " + " ".join(props) + ((" | " + " ".join(inputs)) if inputs else ""))


add_command("tpsmatgraph", lambda line, cmd_len: _matgraph_command(line, cmd_len, "tpsmatgraph"))

add_command("tpsfind", _tpsfind)
add_command("tpsdump", _tpsdump)
add_command("tpsclone", _tpsclone)


# ---------------------------------------------------------------- placement probe
# `tpsplace [seconds]`: cast the skill on flat ground / facing uphill /
# downhill / into a wall / wall on one side. Logs, for each clone, where it
# APPEARS and where it comes to REST, as forward / right / up components in
# the player's view frame at cast time, plus the player's floor normal
# (slope) -- TPS's spawn placement is native, so this measures it instead.
import math as _math
_place_state = {"until": 0.0, "next": 0.0, "hooked": False, "seen": {}, "t0": None, "origin": None, "frame": None}


def _place_frame(pc):
    pawn = pc.Pawn
    yaw = pc.Rotation.Yaw / 65535.0 * _math.tau
    fwd = (_math.cos(yaw), _math.sin(yaw))
    right = (-_math.sin(yaw), _math.cos(yaw))   # +right = player's right (BL2 mod convention: right = (sin, -cos) was 'left'?)
    loc = pawn.Location
    try:
        floor = pawn.Floor
        floor_txt = f"({floor.X:.2f},{floor.Y:.2f},{floor.Z:.2f}) slope={_math.degrees(_math.acos(max(-1.0, min(1.0, floor.Z)))):.1f}deg"
        # is the slope rising ahead? floor normal tilted against the forward vector = uphill
        uphill = -(floor.X * fwd[0] + floor.Y * fwd[1])
        floor_txt += f" ahead={'UP' if uphill > 0.02 else 'DOWN' if uphill < -0.02 else 'flat'}({uphill:+.2f})"
    except Exception:
        floor_txt = "?"
    try:
        half = float(pawn.CylinderComponent.CollisionHeight)
    except Exception:
        half = 66.0
    return {"origin": (loc.X, loc.Y, loc.Z), "feet_z": loc.Z - half, "fwd": fwd, "right": right, "floor": floor_txt, "yaw": pc.Rotation.Yaw}


def _place_rel(frame, loc):
    dx, dy, dz = loc.X - frame["origin"][0], loc.Y - frame["origin"][1], loc.Z - frame["origin"][2]
    f = dx * frame["fwd"][0] + dy * frame["fwd"][1]
    r = dx * frame["right"][0] + dy * frame["right"][1]
    return f, r, dz


def _place_tick(obj, args, ret, func):
    now = _time.monotonic()
    st = _place_state
    if now >= st["until"]:
        try:
            unrealsdk.hooks.remove_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "tpsplace")
        except Exception:
            pass
        st["hooked"] = False
        _log("tpsplace: done")
        return
    pc = obj
    clones = [(l, c) for l, c in _fall_find_clones() if c is not None]
    if not clones:
        # keep the frame fresh until the clones show up: it must be the cast-time frame
        try:
            st["frame"] = _place_frame(pc)
        except Exception as e:  # noqa: BLE001
            _log(f"tpsplace: frame read failed {e!r}")
        return
    if st["t0"] is None:
        st["t0"] = now
        fr = st["frame"]
        _log(f"CAST frame: origin=({fr['origin'][0]:.0f},{fr['origin'][1]:.0f},{fr['origin'][2]:.0f}) feet_z={fr['feet_z']:.0f} yaw={fr['yaw']} floor={fr['floor']}")
    t = now - st["t0"]
    if t > st.get("seconds", 6.0):
        st["until"] = 0.0          # sampled long enough; the next tick unhooks
    fr = st["frame"]
    for label, pawn in clones:
        path = _path(pawn)
        try:
            f, r, up = _place_rel(fr, pawn.Location)
            feet_up = (pawn.Location.Z - float(pawn.CylinderComponent.CollisionHeight)) - fr["feet_z"]
        except Exception as e:  # noqa: BLE001
            _log(f"t={t:4.2f} {label}: read failed {e!r}")
            continue
        if path not in st["seen"]:
            st["seen"][path] = now
            _log(f"APPEAR {label}: forward={f:.0f} right={r:.0f} up={up:.0f} (feet {feet_up:+.0f} vs player feet) phys={int(pawn.Physics)}")
        elif now >= st["next"]:
            try:
                vz = pawn.Velocity.Z
            except Exception:
                vz = 0.0
            _log(f"t={t:4.2f} {label}: forward={f:.0f} right={r:.0f} up={up:.0f} feet={feet_up:+.0f} phys={int(pawn.Physics)} vz={vz:.0f}")
    if now >= st["next"]:
        st["next"] = now + 0.25


def _tpsplace_command(line: str, cmd_len: int) -> None:
    _stamp("tpsplace", line)
    seconds = 6.0
    try:
        seconds = float(line[cmd_len:].strip() or 6.0)
    except Exception:
        pass
    now = _time.monotonic()
    _place_state.update({"until": now + seconds + 30.0, "next": now, "seen": {}, "t0": None, "frame": None, "seconds": seconds})
    if not _place_state["hooked"]:
        unrealsdk.hooks.add_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "tpsplace", _place_tick)
        _place_state["hooked"] = True
    _log(f"tpsplace: waiting for the cast (up to 30s), then sampling {seconds:.0f}s -- stand still and cast now")


add_command("tpsplace", _tpsplace_command)


# ---------------------------------------------------------------- timing probe
# `tpstiming`: cast the skill, let the clones die (or shoot one), let it run
# out. Logs, on the game clock, every lifecycle event per clone slot:
# APPEAR after cast, DEAD (health 0), GONE (slot cleared), RESPAWN, plus the
# player's special move (the 1st-person summon anim) start/stop.
_timing = {"active": False, "t0": None, "slots": {}, "next": 0.0, "sm": None}


def _timing_now(pc):
    try:
        return float(pc.WorldInfo.TimeSeconds)
    except Exception:
        return _time.monotonic()


def _timing_started(obj, args, ret, func):
    if "Default__" in _path(obj):
        return None
    st = _timing
    if not st["active"]:
        return None
    try:
        pc = obj.MyWillowPC
    except Exception:
        pc = None
    st["t0"] = _timing_now(pc) if pc is not None else _time.monotonic()
    st["slots"] = {}
    _log("SKILL START t=0.000")
    return None


def _timing_ended(obj, args, ret, func):
    if "Default__" in _path(obj) or not _timing["active"] or _timing["t0"] is None:
        return None
    try:
        pc = obj.MyWillowPC
    except Exception:
        pc = None
    _log(f"SKILL END t={_timing_now(pc) - _timing['t0']:.3f}")
    return None


def _timing_tick(obj, args, ret, func):
    st = _timing
    if not st["active"] or st["t0"] is None:
        return
    pc = obj
    t = _timing_now(pc) - st["t0"]
    # player's special move (summon anim)
    try:
        sm = pc.Pawn.SpecialMoveComponent.CurrentSpecialMove if pc.Pawn is not None else None
        smp = _path(sm) if sm is not None else None
    except Exception:
        smp = "?"
    if smp != st["sm"]:
        _log(f"t={t:6.3f} player special move -> {smp}")
        st["sm"] = smp
    for label, pawn in _fall_find_clones():
        slot = st["slots"].setdefault(label, {"path": None, "dead": False})
        path = _path(pawn) if pawn is not None else None
        if path != slot["path"]:
            if slot["path"] is not None and path is None:
                _log(f"t={t:6.3f} {label} GONE ({slot['path']})")
            elif path is not None:
                try:
                    hp = f"{pawn.GetHealth():.0f}/{pawn.GetMaxHealth():.0f} z={pawn.Location.Z:.0f} phys={int(pawn.Physics)}"
                except Exception:
                    hp = "?"
                _log(f"t={t:6.3f} {label} {'RESPAWN' if slot['path'] is not None else 'APPEAR'} {path} {hp}")
            slot["path"] = path; slot["dead"] = False
        if pawn is not None and not slot["dead"]:
            try:
                if pawn.GetHealth() <= 0.0 or pawn.bIsDead:
                    slot["dead"] = True
                    _log(f"t={t:6.3f} {label} DEAD ({path})")
            except Exception:
                pass


def _tpstiming_command(line: str, cmd_len: int) -> None:
    _stamp("tpstiming", line)
    on = (line[cmd_len:].strip().lower() != "off")
    st = _timing
    if on and not st["active"]:
        unrealsdk.hooks.add_hook("WillowGame.OzDoppelgangingActionSkill:OnActionSkillStarted", unrealsdk.hooks.Type.POST, "tpstiming_start", _timing_started)
        unrealsdk.hooks.add_hook("WillowGame.OzDoppelgangingActionSkill:OnActionSkillEnded", unrealsdk.hooks.Type.PRE, "tpstiming_end", _timing_ended)
        unrealsdk.hooks.add_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "tpstiming_tick", _timing_tick)
        st.update({"active": True, "t0": None, "slots": {}, "sm": None})
        _log("tpstiming: armed -- cast, shoot a clone, let it run out; `tpstiming off` to stop")
    elif not on and st["active"]:
        for fn, typ, name in (("WillowGame.OzDoppelgangingActionSkill:OnActionSkillStarted", unrealsdk.hooks.Type.POST, "tpstiming_start"),
                              ("WillowGame.OzDoppelgangingActionSkill:OnActionSkillEnded", unrealsdk.hooks.Type.PRE, "tpstiming_end"),
                              ("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "tpstiming_tick")):
            try:
                unrealsdk.hooks.remove_hook(fn, typ, name)
            except Exception:
                pass
        st["active"] = False
        _log("tpstiming: off")


add_command("tpstiming", _tpstiming_command)


# ---------------------------------------------------------------- particle / material probes (A/B with BL2's doppelfx / doppelmatval)
# `tpsfx <ParticleSystem path> [distance=300] [height above feet=0] [scale=1] [pitch=0]`
# spawns a system in front of the player exactly like BL2's doppelfx, so the
# same asset can be photographed in both games at the same spot and moment.
import math as _math2


def _tpsfx_command(line: str, cmd_len: int) -> None:
    _stamp("tpsfx", line)
    args = line[cmd_len:].split()
    if not args:
        _log("usage: tpsfx <ParticleSystem path> [distance=300] [height above feet=0] [scale=1] [pitch=0]")
        return
    path = args[0]
    dist = float(args[1]) if len(args) > 1 else 300.0
    height = float(args[2]) if len(args) > 2 else 0.0
    scale = float(args[3]) if len(args) > 3 else 1.0
    pitch = int(args[4]) if len(args) > 4 else 0
    template = _find_any(path)
    if template is None:
        _log(f"tpsfx: {path} not found")
        return
    try:
        pc = [c for c in unrealsdk.find_all("WillowPlayerController") if "Default__" not in _path(c)][0]
        pawn = pc.Pawn
        try:
            eff = template.EffectiveParticleSystemAfterPhysXMutator()
            if eff is not None and eff != template:
                _log(f"tpsfx: PhysX variant in use: {eff}")
                template = eff
        except Exception:
            pass
        yaw = pc.Rotation.Yaw / 65535.0 * _math2.tau
        feet = pawn.Location.Z - float(pawn.CylinderComponent.CollisionHeight)
        loc = unrealsdk.make_struct("Vector", X=pawn.Location.X + _math2.cos(yaw) * dist, Y=pawn.Location.Y + _math2.sin(yaw) * dist, Z=feet + height)
        rot = unrealsdk.make_struct("Rotator", Pitch=pitch, Yaw=int(pc.Rotation.Yaw), Roll=0)
        comp = pawn.WorldInfo.MyEmitterPool.SpawnEmitter(EmitterTemplate=template, SpawnLocation=loc, SpawnRotation=rot)
        if comp is not None and scale != 1.0:
            comp.SetScale(scale)
        try:
            _log(f"tpsfx: LOD in use = {comp.GetLODLevel()} (LODMethod={template.LODMethod}, LODDistances={list(template.LODDistances)})")
        except Exception:
            pass
        _log(f"tpsfx: spawned {path} at ({loc.X:.0f},{loc.Y:.0f},{loc.Z:.0f}) height={height:.0f} scale={scale} pitch={pitch} -> {comp}")
    except Exception as e:  # noqa: BLE001
        _log(f"tpsfx: spawn failed {e!r}")


add_command("tpsfx", _tpsfx_command)


# `tpsmatval <material or instance path> <param> [param ...]`: the values the
# engine actually resolves for those parameters (vector, scalar and texture are
# all tried), including a Material's compiled defaults, which the stripped
# expression list cannot show.
def _matval(obj, pname):
    out = []
    try:
        ok, val = obj.GetVectorParameterValue(ParameterName=pname, OutValue=unrealsdk.make_struct("LinearColor"))
        if ok:
            out.append(f"vector=({val.R:.3f}, {val.G:.3f}, {val.B:.3f}, {val.A:.3f})")
    except Exception as e:  # noqa: BLE001
        out.append(f"vector? {e!r}"[:60])
    try:
        ok, val = obj.GetScalarParameterValue(ParameterName=pname, OutValue=0.0)
        if ok:
            out.append(f"scalar={val:.4f}")
    except Exception:
        pass
    try:
        ok, val = obj.GetTextureParameterValue(ParameterName=pname, OutValue=None)
        if ok:
            out.append(f"texture={val}")
    except Exception:
        pass
    return ", ".join(out) if out else "(not a parameter of this material)"


def _tpsmatval_command(line: str, cmd_len: int) -> None:
    _stamp("tpsmatval", line)
    args = line[cmd_len:].split()
    if len(args) < 2:
        _log("usage: tpsmatval <material path> <param> [param ...]")
        return
    obj = _find_any(args[0])
    if obj is None:
        _log(f"tpsmatval: {args[0]} not found")
        return
    _log(f"{_path(obj)} [{obj.Class.Name}]")
    for pname in args[1:]:
        _log(f"   {pname}: {_matval(obj, pname)}")


add_command("tpsmatval", _tpsmatval_command)


# ---------------------------------------------------------------- burst asset dump (every property, engine view)
_BURST_OBJECTS = (
    "Quince_FX.Particles.PS_DigiJacks_DeRez",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleSpriteEmitter_3",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleSpriteEmitter_3.ParticleLODLevel_3",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleRequired_3",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleTypeDataMesh_0",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleSize_3",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleSizeMultiplyLife_4",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleSizeMultiplyLife_4.DistributionVectorConstantCurve_3",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleMeshRotation_0",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleLifetime_3",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleColorOverLife_2",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleSpawn_13",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleSpriteEmitter_4",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleRequired_4",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleSize_4",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleVelocity_0",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleSizeMultiplyVelocity_0",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleSpriteEmitter_2",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleRequired_2",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleColor_0",
    "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleSize_2",
)


def _tpsdumpburst_command(line: str, cmd_len: int) -> None:
    _stamp("tpsdumpburst", line)
    for path in _BURST_OBJECTS:
        obj = _find_any(path)
        _dump_properties(obj, path)


add_command("tpsdumpburst", _tpsdumpburst_command)


# ---------------------------------------------------------------- ring watch (tpsring)
# `tpsring [seconds]`: after the next summon, every 0.05s log where the teleport
# cylinder's particle component is (component transform, its bounds' centre =
# where the ring itself is) relative to the first clone's feet, plus the
# component's rotation/scale as the game set them -- identical output in TPS
# and BL2 so the two can be laid side by side.
_ringwatch = {"until": 0.0, "hooked": False, "t0": None, "seen": {}, "next": 0.0}
_RING_TEMPLATE = "EmergencyTeleportOutpostRespawn_Part"


def _ringwatch_clones():
    return [(l, c) for l, c in _fall_find_clones() if c is not None]


def _ringwatch_tick(obj, args, ret, func):
    now = _time.monotonic()
    st = _ringwatch
    if now >= st["until"]:
        try:
            unrealsdk.hooks.remove_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "tpsring")
        except Exception:
            pass
        st["hooked"] = False
        _log("tpsring: done")
        return
    if now < st["next"]:
        return
    st["next"] = now + 0.05
    clones = _ringwatch_clones()
    comps = []
    try:
        for c in unrealsdk.find_all("ParticleSystemComponent"):
            try:
                tpl = c.Template
                if tpl is not None and tpl.Name == _RING_TEMPLATE and c.bIsActive:
                    comps.append(c)
            except Exception:
                pass
    except Exception as e:  # noqa: BLE001
        _log(f"tpsring: find_all failed {e!r}")
        return
    if not comps:
        return
    if st["t0"] is None:
        st["t0"] = now
    t = now - st["t0"]
    feet = None
    if clones:
        try:
            pawn = clones[0][1]
            feet = pawn.Location.Z - float(pawn.CylinderComponent.CollisionHeight)
        except Exception:
            feet = None
    for c in comps:
        key = _path(c)
        try:
            tr, rot, sc = c.Translation, c.Rotation, c.Scale
            b = c.Bounds
            owner = c.Owner
            base = getattr(c, "AttachedToActor", None)
        except Exception as e:  # noqa: BLE001
            _log(f"t={t:5.2f} {key}: read failed {e!r}")
            continue
        rel = (lambda z: f"{z - feet:+.0f}" if feet is not None else f"{z:.0f}")
        if key not in st["seen"]:
            st["seen"][key] = now
            try:
                sc3 = c.Scale3D
                sc3s = f"({sc3.X:.2f},{sc3.Y:.2f},{sc3.Z:.2f})"
            except Exception:
                sc3s = "?"
            _log(f"NEW ring comp {key}: owner={owner} attached={base} Translation.Z={rel(tr.Z)} (vs clone feet) "
                 f"Rotation=({rot.Pitch},{rot.Yaw},{rot.Roll}) Scale={sc:.2f} Scale3D={sc3s} AbsoluteTranslation={getattr(c, 'AbsoluteTranslation', '?')} "
                 f"AbsoluteRotation={getattr(c, 'AbsoluteRotation', '?')}")
        _log(f"t={t:5.2f} ring: comp z={rel(tr.Z)} bounds centre z={rel(b.Origin.Z)} bounds extent z={b.BoxExtent.Z:.0f} "
             f"(feet {feet if feet is None else round(feet)})")


def _ringwatch_command(line: str, cmd_len: int) -> None:
    _stamp("tpsring", line)
    seconds = 4.0
    try:
        seconds = float(line[cmd_len:].strip() or 4.0)
    except Exception:
        pass
    now = _time.monotonic()
    _ringwatch.update({"until": now + seconds + 30.0, "t0": None, "seen": {}, "next": now})
    if not _ringwatch["hooked"]:
        unrealsdk.hooks.add_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "tpsring", _ringwatch_tick)
        _ringwatch["hooked"] = True
    _log(f"tpsring: waiting for the summon (up to 30s), then sampling the ring for {seconds:.0f}s -- cast now")


add_command("tpsring", _ringwatch_command)
