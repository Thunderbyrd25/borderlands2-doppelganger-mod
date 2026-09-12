"""
On-demand research console commands.

Everything here answers a question that would otherwise mean navigating
packages by hand in UPK Explorer -- and answers it against the LIVE objects,
which is strictly better: a raw .upk export only serializes properties that
differ from their class defaults, so anything sitting at a default value is
invisible to a file-level inspection no matter how carefully done, while a
live property read resolves it correctly either way. (Same reasoning that made
the TPS live dump worth building.)

Commands, all safe to run any time in-game:

    doppelclass          -- full property list of Jack's PlayerClassDefinition
                            AND Gaige's, side by side. Point: find out how the
                            skill tree is referenced, and therefore whether it
                            can be pointed somewhere else per-character.
    doppelfind <text>    -- every loaded object whose path contains <text>,
                            grouped by class. Point: get exact object paths for
                            imported assets (e.g. `doppelfind DigiJack`).
    doppelspawn          -- the DeathTrap action skill's whole behavior graph,
                            every sequence and every behavior in order. Point:
                            find what actually decides where the pawn appears,
                            now that SpawnLocOffset is proven to be an output.
"""

import unrealsdk
from . import dlcbundle
from . import jackbanks
from unrealsdk.commands import add_command

# Kept modest: some of these classes have thousands of loaded instances and the
# log is the only place output lands.
_MAX_RESULTS = 200

_CLASSES_TO_SEARCH = (
    "MaterialInstanceConstant",
    "Material",
    "Texture2D",
    "SkeletalMesh",
    "StaticMesh",
    "AnimSet",
    "WillowAnimTree",
    "ParticleSystem",
    "AIClassDefinition",
    "BodyClassDefinition",
    "WillowAIPawn",
    "SkillDefinition",
    # Skill trees and their branches -- needed to find where a renamed tree
    # actually ended up. SwfMovie because BL2 skill icons are Flash movies
    # rather than textures, so an icon leak shows up here and nowhere else.
    "SkillTreeDefinition",
    "SkillTreeBranchDefinition",
    "SwfMovie",
    "PlayerClassDefinition",
    "AIPawnBalanceDefinition",
    "BehaviorProviderDefinition",
    # Components, so an archetype's children can be checked for having loaded
    # at all -- a property that is set in the file but reads None at runtime
    # means the object it points at failed to load.
    "SkeletalMeshComponent",
    "CustomSkeletalMeshComponent",
    "CylinderComponent",
    "StaticMeshComponent",
)


import os as _os
import time as _time

# Mirrors the TPS side: the SDK log rotates per session, so every dump is also
# appended to a file beside this module for cross-session, cross-game diffs.
_DUMP_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "bl2_dump.log")


def _log(msg: str) -> None:
    unrealsdk.logging.info(f"[DoppelDump] {msg}")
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


def _dump_properties(obj, label: str) -> None:
    """Every readable, non-callable member of an object, one per line."""
    if obj is None:
        _log(f"{label}: <None>")
        return
    _log(f"--- {label}: {_path(obj)} ---")
    try:
        names = sorted(n for n in dir(obj) if not n.startswith("_"))
    except Exception as e:  # noqa: BLE001
        _log(f"  dir() failed: {e!r}")
        return
    for name in names:
        try:
            value = getattr(obj, name)
        except Exception as e:  # noqa: BLE001
            _log(f"  {name} = <failed: {e!r}>")
            continue
        if callable(value):
            continue
        _log(f"  {name} = {value}")


def _doppelclass_command(line: str, cmd_len: int) -> None:
    _stamp('doppelclass', line)
    """
    Console command: `doppelclass`.

    Jack's PlayerClassDefinition is built at runtime as a copy of Gaige's
    CharClass_Mechromancer with only CharacterNameId and PawnArchetypePath
    overridden -- everything else, the skill tree included, is a shared
    reference to the very same object. That is why a Gaige save shows Jack's
    skill tree.

    Whether that can be separated comes down to HOW the tree is referenced. If
    it is a path STRING (the way PawnArchetypePath is), the tree can be renamed
    in our own .upk and Jack pointed at the renamed copy in one line. If it is
    an object reference, the whole tree graph has to be duplicated instead.
    This prints both definitions so that question is settled by looking.
    """
    from .characterslot import _safe_find_object  # local: avoids an import cycle at load

    gaige = _safe_find_object(
        "PlayerClassDefinition", "GD_Tulip_Mechromancer.Character.CharClass_Mechromancer"
    )
    if gaige is None:
        # The package is only guaranteed resident once something has pulled it
        # in; characterslot does this at registration, but not necessarily
        # before this command runs.
        try:
            dlcbundle.load_package("GD_Tulip_Mechromancer")
        except Exception as e:  # noqa: BLE001
            _log(f"load_package('GD_Tulip_Mechromancer') failed: {e!r}")
        gaige = _safe_find_object(
            "PlayerClassDefinition", "GD_Tulip_Mechromancer.Character.CharClass_Mechromancer"
        )

    jack = _safe_find_object("PlayerClassDefinition", "GD_Doppelganger_Package.Doppelganger")

    _dump_properties(gaige, "Gaige CharClass_Mechromancer")
    _dump_properties(jack, "Jack Doppelganger")

    # The live player's own class definition, whichever character is loaded --
    # the authoritative one, in case neither lookup above is what is really in
    # use.
    from mods_base import get_pc

    try:
        pc = get_pc()
        pri = pc.PlayerReplicationInfo
        _log(f"live PlayerReplicationInfo = {_path(pri)}")
        for attr in ("PlayerClassDefinition", "CharacterClassId", "CharacterNameIdDef"):
            try:
                _log(f"  pri.{attr} = {getattr(pri, attr)}")
            except Exception as e:  # noqa: BLE001
                _log(f"  pri.{attr} = <failed: {e!r}>")
        try:
            _log(f"live PlayerSkillTree = {pc.PlayerSkillTree}")
            _log(f"live PlayerSkillTree.Definition = {pc.PlayerSkillTree.Definition}")
        except Exception as e:  # noqa: BLE001
            _log(f"  PlayerSkillTree read failed: {e!r}")
    except Exception as e:  # noqa: BLE001
        _log(f"live controller read failed: {e!r}")


def _doppelfind_command(line: str, cmd_len: int) -> None:
    _stamp('doppelfind', line)
    """
    Console command: `doppelfind <text>`.

    Case-insensitive substring search over the paths of every LOADED object of
    the asset classes we care about. Use it to get an exact object path for
    something just imported -- e.g. `doppelfind DigiJack` to find the holo
    materials, whose real path the mod needs before it can apply them.

    Only finds what is currently in memory; an asset in a package nothing has
    referenced yet will not appear.
    """
    # `line` is the WHOLE console line, command name included -- cmd_len is how
    # much of it the command name takes up. Without trimming that, the search
    # term became "doppelfind digijack" and matched nothing.
    needle = line[cmd_len:].strip().lower()
    if not needle:
        _log("usage: doppelfind <text>   (e.g. doppelfind DigiJack)")
        return

    total = 0
    for class_name in _CLASSES_TO_SEARCH:
        try:
            objects = list(unrealsdk.find_all(class_name))
        except Exception:
            continue
        hits = []
        for obj in objects:
            path = _path(obj)
            if needle in path.lower():
                hits.append(path)
        if hits:
            _log(f"=== {class_name} ({len(hits)}) ===")
            for path in sorted(hits)[:_MAX_RESULTS]:
                _log(f"   {path}")
            total += len(hits)
    _log(f"doppelfind '{needle}': {total} match(es)")


def _doppelspawn_command(line: str, cmd_len: int) -> None:
    _stamp('doppelspawn', line)
    """
    Console command: `doppelspawn`.

    Walks the DeathTrap action skill's entire behavior graph. Needed because
    Behavior_SpawnFromPopulationSystem_8.SpawnLocOffset is now PROVEN to be an
    output, not an input: after a cast it read back (-199.478, -103.715), and
    the pawn's actual offset from the player had the same magnitude to one
    decimal place (224.9 vs 224.8) -- the engine records the spot it chose
    there. Only 3 such behaviors exist in memory, so we are writing to the
    right object; it simply is not the thing that decides placement.

    The pawn consistently lands BEHIND the player, which is player-relative in
    rotation but backwards, so something else in this graph picks the point.
    Printing every behavior in every sequence should show what.
    """
    skill = None
    for path in (
        "GD_Tulip_Mechromancer_Skills.Action.ActionSkill_DeathTrap",
        "GD_Tulip_Mechromancer_Skills.Action.Skill_DeathTrap",
    ):
        try:
            skill = unrealsdk.find_object("Object", path)
        except Exception:
            skill = None
        if skill is not None:
            _dump_properties(skill, f"skill object {path}")

    for bpd in unrealsdk.find_all("BehaviorProviderDefinition"):
        path = _path(bpd)
        if "DeathTrap" not in path and "Tulip" not in path:
            continue
        _log(f"=== BehaviorProviderDefinition {path} ===")
        try:
            sequences = list(bpd.BehaviorSequences)
        except Exception as e:  # noqa: BLE001
            _log(f"   BehaviorSequences unreadable: {e!r}")
            continue
        for seq_index, sequence in enumerate(sequences):
            try:
                seq_name = sequence.BehaviorSequenceName
            except Exception:
                seq_name = "<unnamed>"
            _log(f"   [{seq_index}] sequence '{seq_name}'")
            for field in ("BehaviorData2", "EventData2", "VariableData", "ConsolidatedOutputLinkData"):
                try:
                    entries = list(getattr(sequence, field))
                except Exception:
                    continue
                if not entries:
                    continue
                _log(f"      {field}: {len(entries)} entries")
                for entry in entries[:60]:
                    try:
                        _log(f"         {entry}")
                    except Exception:
                        pass


def _doppeltree_command(line: str, cmd_len: int) -> None:
    _stamp('doppeltree', line)
    """
    Console command: `doppeltree [path]`.

    With no argument, prints Jack's current SkillTreePath. With one, sets it.

    Exists because the correct path depends on what a rename produced in UPK
    Explorer, and the object is not loaded at registration time, so nothing in
    the game can discover it for us -- but trying a candidate costs a console
    line instead of a redeploy and a restart.
    """
    from .characterslot import _safe_find_object

    jack = _safe_find_object("PlayerClassDefinition", "GD_Doppelganger_Package.Doppelganger")
    if jack is None:
        _log("Jack's PlayerClassDefinition not found -- is the character slot registered?")
        return

    wanted = line[cmd_len:].strip()
    if not wanted:
        _log(f"SkillTreePath = {jack.SkillTreePath}")
        _log("usage: doppeltree <path>   (open the skill screen afterwards to test it)")
        return
    previous = jack.SkillTreePath
    jack.SkillTreePath = wanted
    _log(f"SkillTreePath: {previous} -> {jack.SkillTreePath}")


_REFCHECK_CLASSES = (
    "WillowAIPawn", "AIClassDefinition", "BodyClassDefinition", "BodyClassDeathDefinition",
    "AIPawnBalanceDefinition", "PawnBalanceDefinition", "SkillDefinition", "ActionSkillDefinition",
    "BehaviorProviderDefinition", "PopulationDefinition", "PopulationFactoryBalancedAIPawn",
    "SkeletalMeshComponent", "CylinderComponent", "WillowAnimTree", "AnimSet",
    "StanceTypeDefinition", "SpecialMoveDefinition", "WillowAnimDefinition",
    "InputContextDefinition", "ResourcePoolDefinition",
)
_REFCHECK_OURS = ("GD_Doppelganger_", "UI_Doppelganger_")
_REFCHECK_THEIRS = ("GD_Tulip_", "UI_Tulip_")


def _doppelrefcheck_command(line: str, cmd_len: int) -> None:
    _stamp('doppelrefcheck', line)
    """
    Console command: `doppelrefcheck`.

    Walks every loaded object under our renamed packages and reports any
    property whose value still references Gaige's original GD_Tulip_* /
    UI_Tulip_* objects. A package rename rewrites the references it finds in
    the file; any it misses keep resolving to Gaige's copy, since that still
    exists -- producing objects stitched together from two packages. This is
    the direct check for "do the referenced names actually match".
    """
    findings = 0
    scanned = 0
    # EVERY loaded object, not a curated class list. The first pass missed the
    # Behavior_* children of the behavior graphs entirely (Behavior_PostAkEvent,
    # Behavior_TriggerDialogEvent, Behavior_FireBeam...), which are precisely
    # the objects that run at skill end and on death.
    try:
        everything = list(unrealsdk.find_all("Object", exact=False))
    except Exception:
        everything = []
        for class_name in _REFCHECK_CLASSES:
            try:
                everything += list(unrealsdk.find_all(class_name))
            except Exception:
                pass
    for obj in everything:
        if True:
            path = _path(obj)
            if not any(path.startswith(prefix) for prefix in _REFCHECK_OURS):
                continue
            scanned += 1
            try:
                names = [n for n in dir(obj) if not n.startswith("_")]
            except Exception:
                continue
            for name in names:
                try:
                    value = getattr(obj, name)
                except Exception:
                    continue
                if callable(value):
                    continue
                text = repr(value)
                if any(marker in text for marker in _REFCHECK_THEIRS):
                    findings += 1
                    _log(f"MIXED  {path}.{name} = {text[:220]}")
    _log(f"doppelrefcheck: scanned {scanned} object(s) under {_REFCHECK_OURS}, {findings} reference(s) still into {_REFCHECK_THEIRS}")


_COMPONENT_FIELDS = (
    "SkeletalMesh", "StaticMesh", "AnimTreeTemplate", "AnimSets", "PhysicsAsset", "Materials",
    "Translation", "Rotation", "Scale", "Scale3D", "ParentAnimComponent", "Template",
    "LightEnvironment", "HiddenGame", "bOwnerNoSee", "CollisionHeight", "CollisionRadius",
)


def _doppelclone_command(line: str, cmd_len: int) -> None:
    _stamp('doppelclone', line)
    """
    Console command: `doppelclone`. Run it WHILE Jack's skill is active.

    The BL2 twin of TPS's `tpsclone`, in the same format: every property of
    each live clone pawn, then every component with its visual fields. Running
    both and diffing the two dumps is how a property that differs between a
    real Digi-Jack and ours gets found -- the floating nameplate, the missing
    look-at readout, and anything else -- instead of guessing flag by flag.
    """
    from . import digijack

    pawns = []
    for entry in list(digijack._clones):
        pawn = digijack._resolve_pawn(entry.get("path"))
        if pawn is not None:
            pawns.append(pawn)
    if not pawns:
        _log("no live clones tracked -- run this while the skill is running")
        return
    for index, pawn in enumerate(pawns):
        _dump_properties(pawn, f"clone {index}")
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
                    _log(f"       {field} = {getattr(component, field)}")
                except Exception:
                    pass
        try:
            components = list(pawn.AllComponents)
        except Exception:
            components = []
        _log(f"  >> {len(components)} attached component(s)")
        for component in components:
            if component is None or _path(component) in seen:
                continue
            seen.add(_path(component))
            try:
                class_name = component.Class.Name
            except Exception:
                class_name = "?"
            _log(f"       [{class_name}] {_path(component)}")


def _doppelnameid_command(line: str, cmd_len: int) -> None:
    _stamp('doppelnameid', line)
    """
    Console command: `doppelnameid`. Every GFxActionSkill* HUD property on
    Jack's PlayerNameIdentifierDefinition next to Gaige's -- the duration bar
    path, defer switch, clip paths. For comparing against TPS's Doppelganger
    name id (`tpsfind PlayerNameId`, then `tpsdump <path>`) to see what a real
    Digi-Jack bar references.
    """
    from .characterslot import _safe_find_object
    jack = _safe_find_object("PlayerNameIdentifierDefinition", "GD_Doppelganger_Package.PlayerNameId_Doppelganger")
    gaige = None
    gclass = _safe_find_object("PlayerClassDefinition", "GD_Tulip_Mechromancer.Character.CharClass_Mechromancer")
    if gclass is not None:
        try:
            gaige = gclass.CharacterNameId
        except Exception:
            gaige = None
    for label, obj in (("JACK", jack), ("GAIGE", gaige)):
        if obj is None:
            _log(f"{label}: not found")
            continue
        _log(f"=== {label}: {_path(obj)} ===")
        for prop in sorted(n for n in dir(obj) if n.startswith("GFxActionSkill")):
            try:
                _log(f"   {prop} = {getattr(obj, prop)}")
            except Exception:
                pass


def _doppelbar_command(line: str, cmd_len: int) -> None:
    _stamp('doppelbar', line)
    """
    Console command: `doppelbar`. Everything the native duration bar could be
    reading, in one place: the local player controller's action-skill timing
    fields, the HUD movie's cached values, and the running ActionSkill object.
    Run it once as GAIGE with Deathtrap out (the bar works there) and once as
    JACK with the clones out, and diff the two blocks in bl2_dump.log. Works
    for any character, so the Gaige baseline needs nothing from this mod.
    """
    from mods_base import get_pc
    pc = None
    try:
        pc = get_pc()
    except Exception:
        pc = None
    if pc is None:
        _log("no local player controller")
        return
    _log(f"=== controller {_path(pc)} ===")
    for prop in sorted(n for n in dir(pc) if not n.startswith("_")):
        if not any(k in prop for k in ("ActionSkill", "SkillCooldown", "Cooldown", "SkillTime", "PlayerSkill")):
            continue
        try:
            value = getattr(pc, prop)
        except Exception:
            continue
        if callable(value):
            continue
        _log(f"   {prop} = {value}")
    for fn in ("GetActionSkillDuration", "GetSkillCooldownTime", "GetSkillCooldownTimeRemaining",
               "IsActionSkillOnCooldown", "IsActionSkillCoolingDown"):
        try:
            _log(f"   {fn}() = {getattr(pc, fn)()}")
        except Exception as e:  # noqa: BLE001
            _log(f"   {fn}() failed: {e!r}")

    movie = None
    try:
        movie = pc.myHUD.HUDMovie
    except Exception:
        pass
    _log(f"=== HUD movie {_path(movie) if movie is not None else None} ===")
    if movie is not None:
        for prop in sorted(n for n in dir(movie) if not n.startswith("_")):
            if not any(k in prop for k in ("ActionSkill", "Ability", "Cooldown", "Skill")):
                continue
            try:
                value = getattr(movie, prop)
            except Exception:
                continue
            if callable(value):
                continue
            _log(f"   {prop} = {value}")

    skills = []
    try:
        # exact=False: the live object is a DeathtrapActionSkill, and the
        # default exact class match returned nothing for either character.
        skills = [s for s in unrealsdk.find_all("ActionSkill", exact=False) if "Default__" not in _path(s)]
    except Exception:
        pass
    _log(f"=== {len(skills)} live ActionSkill object(s) ===")
    for skill in skills:
        _dump_properties(skill, "action skill")

    pawn = None
    try:
        pawn = pc.Pawn
    except Exception:
        pass
    if pawn is not None:
        _log(f"=== pawn {_path(pawn)} ===")
        for prop in sorted(n for n in dir(pawn) if not n.startswith("_")):
            if "ActionSkill" not in prop and "Skill" not in prop:
                continue
            try:
                value = getattr(pawn, prop)
            except Exception:
                continue
            if callable(value):
                continue
            _log(f"   {prop} = {value}")
        try:
            _log(f"   IsActionSkillRunning() = {pawn.IsActionSkillRunning()}")
        except Exception as e:  # noqa: BLE001
            _log(f"   IsActionSkillRunning() failed: {e!r}")


add_command("doppelbar", _doppelbar_command)

_watch_state = {"until": 0.0, "next": 0.0, "hooked": False}


def _watch_tick(obj, args, ret, func):
    """PlayerTick sampler behind doppelbarwatch. Logs once a second."""
    now = _time.monotonic()
    if now >= _watch_state["until"]:
        try:
            unrealsdk.hooks.remove_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "doppelbarwatch")
        except Exception:
            pass
        _watch_state["hooked"] = False
        _log("doppelbarwatch: done")
        return
    if now < _watch_state["next"]:
        return
    _watch_state["next"] = now + 1.0
    pc = obj
    try:
        ast = pc.ActionSkillTime
    except Exception:
        ast = "?"
    try:
        cached = pc.myHUD.HUDMovie.CachedActionSkillTime
    except Exception:
        cached = "?"
    try:
        skill = pc.Pawn.MyActionSkill
    except Exception:
        skill = None
    timers = started = nearing = "?"
    deferred = "?"
    if skill is not None:
        try:
            timers = [(t.bIsRunning, round(float(t.Delay), 2), round(float(t.EventTime), 2)) for t in skill.ActionSkillTimers.Timers]
        except Exception:
            pass
        try:
            started = skill.TimeStarted
            nearing = skill.ActionSkillNearingCompletionTime
        except Exception:
            pass
        try:
            deferred = round(float(skill.GetDeferredActionSkillTime()), 2)
        except Exception as e:  # noqa: BLE001
            deferred = f"failed {e!r}"
    try:
        running = pc.Pawn.IsActionSkillRunning()
    except Exception:
        running = "?"
    try:
        world_time = round(float(pc.WorldInfo.TimeSeconds), 2)
    except Exception:
        world_time = "?"
    _log(
        f"t={world_time} running={running} ActionSkillTime={ast} cached={cached} deferred={deferred} "
        f"timers={timers} TimeStarted={started} nearing={nearing}"
    )


def _doppelbarwatch_command(line: str, cmd_len: int) -> None:
    _stamp('doppelbarwatch', line)
    """
    Console command: `doppelbarwatch [seconds]` (default 70). Samples the
    action-skill timing state once a second for that long: the controller's
    ActionSkillTime, the HUD movie's cached copy, the skill's own timers and
    GetDeferredActionSkillTime(). Start it, THEN cast the skill, so the whole
    curve from before activation to after expiry lands in bl2_dump.log. Run as
    Gaige for the working baseline and as Jack for ours.
    """
    seconds = 70.0
    try:
        seconds = float(line[cmd_len:].strip() or 70.0)
    except Exception:
        pass
    now = _time.monotonic()
    _watch_state["until"] = now + seconds
    _watch_state["next"] = now
    if not _watch_state["hooked"]:
        unrealsdk.hooks.add_hook(
            "WillowGame.WillowPlayerController:PlayerTick",
            unrealsdk.hooks.Type.POST,
            "doppelbarwatch",
            _watch_tick,
        )
        _watch_state["hooked"] = True
    _log(f"doppelbarwatch: sampling for {seconds:.0f}s -- cast the skill now")


add_command("doppelbarwatch", _doppelbarwatch_command)

def _fall_find_clones():
    """BL2: the clones the mod is tracking, by path, resolved live."""
    try:
        from . import digijack
    except Exception:
        return []
    out = []
    for i, entry in enumerate(list(getattr(digijack, "_clones", []))):
        try:
            out.append((f"clone{i}", digijack._resolve_pawn(entry["path"])))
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


add_command("doppelfallwatch", lambda line, cmd_len: _fallwatch_command(line, cmd_len, "doppelfallwatch"))

# ---------------------------------------------------------------- physics probe
_phys_state = {"ticks": 0, "hooked": False, "paths": [], "method": ""}


def _phys_readback(obj, args, ret, func):
    """After doppelphys: read every clone's physics/Z/velocity on the next few ticks."""
    _phys_state["ticks"] += 1
    n = _phys_state["ticks"]
    if n in (1, 2, 5, 15, 30, 60):
        for path in _phys_state["paths"]:
            try:
                pawn = unrealsdk.find_object("WillowAIPawn", path)
                _log(f"   +{n:2d} ticks {path.split('.')[-1]}: phys={int(pawn.Physics)} z={pawn.Location.Z:.1f} vz={pawn.Velocity.Z:.1f} base={pawn.Base}")
            except Exception as e:  # noqa: BLE001
                _log(f"   +{n:2d} ticks {path}: gone ({e!r})")
    if n >= 60:
        try:
            unrealsdk.hooks.remove_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "doppelphys")
        except Exception:
            pass
        _phys_state["hooked"] = False
        _log(f"doppelphys {_phys_state['method']}: done")


def _doppelphys_command(line: str, cmd_len: int) -> None:
    _stamp('doppelphys', line)
    """
    Console command: `doppelphys <method>` -- try ONE way of putting the live
    clones into a real fall, and read back what stuck over the next second.
    Run with the clones out (they need to be above the ground to see a fall,
    so cast, then type it quickly, or use it right after a respawn).

      setphysics   pawn.SetPhysics(PHYS_Falling)
      direct       pawn.Physics = 2 written straight to the property
      walkingphys  pawn.WalkingPhysics = PHYS_Walking(1), then SetPhysics(Falling)
      movement     pawn.SetMovementPhysics()
      drop         pawn.DropToGround()   (script: collide, SetPhysics(Falling))
      velocity     pawn.Velocity.Z = -600 with no mode change
      nomind       detach the controller's pawn (UnPossess), SetPhysics(Falling), repossess
      lift         pawn.Physics = 2 then Move((0,0,+1)) to wake physics
    """
    method = line[cmd_len:].strip().lower() or "setphysics"
    try:
        from . import digijack
        entries = list(getattr(digijack, "_clones", []))
        # Also make it the method every NEW clone gets at spawn, so the next
        # cast tests it while the clone is actually in the air.
        digijack.FALL_METHOD = method
        _log(f"doppelphys: FALL_METHOD for new clones = {method}")
    except Exception:
        entries = []
    paths = [e["path"] for e in entries]
    if not paths:
        _log("no live clones tracked -- cast the skill first")
        return
    _phys_state.update({"ticks": 0, "paths": paths, "method": method})
    for path in paths:
        try:
            pawn = unrealsdk.find_object("WillowAIPawn", path)
        except Exception as e:  # noqa: BLE001
            _log(f"{path}: not found ({e!r})")
            continue
        before = int(pawn.Physics)
        try:
            digijack._apply_fall_method(pawn, method)
        except Exception as e:  # noqa: BLE001
            _log(f"   {path.split('.')[-1]}: {method} raised {e!r}")
        _log(f"   {path.split('.')[-1]}: {method}: phys {before} -> {int(pawn.Physics)} (immediate) z={pawn.Location.Z:.1f}")
    if not _phys_state["hooked"]:
        unrealsdk.hooks.add_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "doppelphys", _phys_readback)
        _phys_state["hooked"] = True


add_command("doppelphys", _doppelphys_command)

def _doppeltrace_command(line: str, cmd_len: int) -> None:
    _stamp('doppeltrace', line)
    """
    Console command: `doppeltrace`. Exercises the collision queries we need
    for spawn placement and logs the RAW results, so we stop guessing whether
    Trace/FastTrace/Move work through the SDK:
      - Trace straight down from the player's feet (must hit the floor)
      - FastTrace the same line (False = blocked = floor found)
      - Trace 300 units forward with the clone's extent (hits a wall if you
        stand facing one, otherwise no hit)
      - on each live clone: Move() 50 units sideways and back, SetLocation()
        50 units sideways and back, with the position read back.
    Stand facing a wall about a metre away when you run it.
    """
    import math
    from mods_base import get_pc
    pc = get_pc()
    pawn = pc.Pawn if pc is not None else None
    if pawn is None:
        _log("no player pawn")
        return
    loc = pawn.Location
    yaw = float(pawn.Rotation.Yaw) / 65535.0 * math.tau
    fwd = (math.cos(yaw), math.sin(yaw))
    zero = unrealsdk.make_struct("Vector", X=0.0, Y=0.0, Z=0.0)
    ext = unrealsdk.make_struct("Vector", X=30.0, Y=30.0, Z=88.0)
    down_start = unrealsdk.make_struct("Vector", X=loc.X, Y=loc.Y, Z=loc.Z)
    down_end = unrealsdk.make_struct("Vector", X=loc.X, Y=loc.Y, Z=loc.Z - 600.0)
    fwd_end = unrealsdk.make_struct("Vector", X=loc.X + fwd[0] * 300.0, Y=loc.Y + fwd[1] * 300.0, Z=loc.Z)
    _log(f"player at {loc} yaw={pawn.Rotation.Yaw} physics={int(pawn.Physics)} base={pawn.Base}")
    for label, tracer in (("pawn", pawn), ("pc", pc), ("worldinfo", pc.WorldInfo)):
        for actors in (False, True):
            try:
                r = tracer.Trace(HitLocation=zero, HitNormal=zero, TraceEnd=down_end, TraceStart=down_start, bTraceActors=actors, Extent=zero)
                _log(f"  Trace DOWN via {label} bTraceActors={actors}: {r!r}"[:400])
            except Exception as e:  # noqa: BLE001
                _log(f"  Trace DOWN via {label} bTraceActors={actors}: raised {e!r}")
        try:
            r = tracer.FastTrace(TraceEnd=down_end, TraceStart=down_start)
            _log(f"  FastTrace DOWN via {label}: {r!r}  (False means blocked = floor found)")
        except Exception as e:  # noqa: BLE001
            _log(f"  FastTrace DOWN via {label}: raised {e!r}")
        for actors in (False, True):
            try:
                r = tracer.Trace(HitLocation=zero, HitNormal=zero, TraceEnd=fwd_end, TraceStart=down_start, bTraceActors=actors, Extent=ext)
                _log(f"  Trace FWD(ext) via {label} bTraceActors={actors}: {r!r}"[:400])
            except Exception as e:  # noqa: BLE001
                _log(f"  Trace FWD(ext) via {label} bTraceActors={actors}: raised {e!r}")
        try:
            r = tracer.FastTrace(TraceEnd=fwd_end, TraceStart=down_start, BoxExtent=ext)
            _log(f"  FastTrace FWD(ext) via {label}: {r!r}")
        except Exception as e:  # noqa: BLE001
            _log(f"  FastTrace FWD(ext) via {label}: raised {e!r}")
    try:
        r = pawn.FindSpot(BoxExtent=ext, SpotLocation=fwd_end)
        _log(f"  FindSpot(fwd 300): {r!r}"[:300])
    except Exception as e:  # noqa: BLE001
        _log(f"  FindSpot raised {e!r}")

    # Positive controls -- run this standing in the OPEN. Every line below
    # should be clear (True) if FastTrace works at all through the SDK.
    def v(dx=0.0, dy=0.0, dz=0.0, loc=loc):
        return unrealsdk.make_struct("Vector", X=loc.X + dx, Y=loc.Y + dy, Z=loc.Z + dz)
    controls = [
        ("UP 0->100 (line)", v(), v(dz=100.0), None),
        ("UP 100->200 (line)", v(dz=100.0), v(dz=200.0), None),
        ("UP 100->200 (box)", v(dz=100.0), v(dz=200.0), ext),
        ("FWD 0->10 (line)", v(), v(fwd[0] * 10.0, fwd[1] * 10.0), None),
        ("FWD 150->160 at +150 (line)", v(fwd[0] * 150.0, fwd[1] * 150.0, 150.0), v(fwd[0] * 160.0, fwd[1] * 160.0, 150.0), None),
        ("zero length at +100", v(dz=100.0), v(dz=100.0), None),
    ]
    for label, a, b, extent in controls:
        try:
            if extent is None:
                r = pawn.FastTrace(TraceEnd=b, TraceStart=a)
            else:
                r = pawn.FastTrace(TraceEnd=b, TraceStart=a, BoxExtent=extent)
            _log(f"  CONTROL FastTrace {label}: {r!r}")
        except Exception as e:  # noqa: BLE001
            _log(f"  CONTROL FastTrace {label}: raised {e!r}")
    try:
        r = pawn.FastTrace(v(dz=100.0))
        _log(f"  CONTROL FastTrace positional(TraceEnd=+100 only): {r!r}")
    except Exception as e:  # noqa: BLE001
        _log(f"  CONTROL FastTrace positional: raised {e!r}")
    # FindSpot as a free-space test: a free point must come back unchanged
    for label, pt in (("centre+100", v(dz=100.0)), ("centre+260", v(dz=260.0)), ("fwd 150 +150", v(fwd[0] * 150.0, fwd[1] * 150.0, 150.0)), ("fwd 300 +150", v(fwd[0] * 300.0, fwd[1] * 300.0, 150.0)), ("60 below feet", v(dz=-150.0))):
        try:
            ok, out = pawn.FindSpot(BoxExtent=ext, SpotLocation=pt)
            moved = ((out.X - pt.X) ** 2 + (out.Y - pt.Y) ** 2 + (out.Z - pt.Z) ** 2) ** 0.5
            _log(f"  CONTROL FindSpot {label}: found={ok} moved={moved:.1f}")
        except Exception as e:  # noqa: BLE001
            _log(f"  CONTROL FindSpot {label}: raised {e!r}")

    try:
        from . import digijack
        entries = list(getattr(digijack, "_clones", []))
    except Exception:
        entries = []
    for entry in entries:
        try:
            clone = unrealsdk.find_object("WillowAIPawn", entry["path"])
        except Exception:
            continue
        name = entry["path"].split(".")[-1]
        start = clone.Location
        _log(f"  clone {name} at {start} physics={int(clone.Physics)}")
        for dx in (50.0, -50.0):
            try:
                ok = clone.Move(unrealsdk.make_struct("Vector", X=dx, Y=0.0, Z=0.0))
                _log(f"    Move(x{dx:+.0f}) -> {ok}  now {clone.Location}")
            except Exception as e:  # noqa: BLE001
                _log(f"    Move raised {e!r}")
        for dx in (50.0, -50.0):
            try:
                dest = unrealsdk.make_struct("Vector", X=clone.Location.X + dx, Y=clone.Location.Y, Z=clone.Location.Z)
                ok = clone.SetLocation(dest)
                _log(f"    SetLocation(x{dx:+.0f}) -> {ok}  now {clone.Location}")
            except Exception as e:  # noqa: BLE001
                _log(f"    SetLocation raised {e!r}")


add_command("doppeltrace", _doppeltrace_command)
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


def _doppelanim_command(line: str, cmd_len: int) -> None:
    _stamp('doppelanim', line)
    """Console command: `doppelanim`. Live anim-tree state of every clone: mesh flags, every node, weights, playing/looping."""
    clones = _fall_find_clones()
    if not clones:
        _log("no live clones -- cast first")
    for label, pawn in clones:
        if pawn is not None:
            _dump_pawn_anim(pawn, label)


add_command("doppelanim", _doppelanim_command)

def _dump_composition(pawn, label):
    out = [f"=== {label} {_path(pawn)} ==="]
    try:
        body = pawn.BodyClass
    except Exception:
        body = None
    out.append(f"  BodyClass = {body}  MeshBodyCompositionIndex = {getattr(pawn, 'MeshBodyCompositionIndex', '?')}")
    if body is not None:
        try:
            entries = list(body.BodyComposition.Attachments)
        except Exception as e:  # noqa: BLE001
            entries = []
            out.append(f"  composition read failed: {e!r}")
        for i, entry in enumerate(entries):
            try:
                data = entry.Data
                out.append(
                    f"  [{i}] name={data.Name} type={data.Type} int={data.Int} parent={entry.ParentAttachmentIdentifier} "
                    f"base={entry.AttachmentBaseInstanceDataIndex} switch={entry.SwitchIdentifier} "
                    f"component={data.ComponentData.Component} socket={data.ComponentData.MeshSocketName}"
                )
            except Exception as e:  # noqa: BLE001
                out.append(f"  [{i}] read failed {e!r}")
    try:
        comps = list(pawn.AllComponents)
    except Exception:
        try:
            comps = list(pawn.Components)
        except Exception:
            comps = []
    out.append(f"  {len(comps)} live component(s):")
    for c in comps:
        if c is None:
            continue
        try:
            cls = c.Class.Name
        except Exception:
            cls = "?"
        extra = ""
        for f in ("StaticMesh", "SkeletalMesh", "Template"):
            try:
                v = getattr(c, f)
                if v is not None:
                    extra += f" {f}={v}"
            except Exception:
                pass
        try:
            extra += f" archetype={c.ObjectArchetype}"
        except Exception:
            pass
        out.append(f"     [{cls}] {_path(c).split('.')[-1]}{extra}")
    try:
        atts = list(pawn.Mesh.Attachments)
        out.append(f"  Mesh.Attachments ({len(atts)}):")
        for a in atts:
            out.append(f"     {a.Component} bone/socket={a.BoneName}")
    except Exception as e:  # noqa: BLE001
        out.append(f"  Mesh.Attachments read failed {e!r}")
    _log(chr(10).join(out))


def _doppelcomp_command(line: str, cmd_len: int) -> None:
    _stamp('doppelcomp', line)
    """Console command: `doppelcomp`. Live BodyComposition entries + instanced components for the player pawn and every clone."""
    from mods_base import get_pc
    pc = get_pc()
    if pc is not None and pc.Pawn is not None:
        _dump_composition(pc.Pawn, "PLAYER")
    for label, pawn in _fall_find_clones():
        if pawn is not None:
            _dump_composition(pawn, label)


add_command("doppelcomp", _doppelcomp_command)
# ---------------------------------------------------------------- material dump
def _find_any(path):
    try:
        return unrealsdk.find_object("Object", path)
    except Exception:
        pass
    # The top-level name in an object path is usually a group inside one of
    # our streaming files, not a file of its own (Quince_Char_Doppelganger.*
    # lives in GD_Doppelganger_Streaming.upk), and an object nothing
    # references is gone after the first GC -- so try the path's own package
    # first, then (re)load the files the mod ships.
    for package in (path.split(".")[0], "GD_Doppelganger_Streaming", "GD_Doppelganger_UI"):
        try:
            dlcbundle.load_package(package)
        except Exception:
            continue
        try:
            return unrealsdk.find_object("Object", path)
        except Exception:
            pass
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


add_command("doppelmat", lambda line, cmd_len: _matdump_command(line, cmd_len, "doppelmat"))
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


add_command("doppelmatgraph", lambda line, cmd_len: _matgraph_command(line, cmd_len, "doppelmatgraph"))



def _doppeldump_command(line: str, cmd_len: int) -> None:
    _stamp('doppeldump', line)
    """Console command: `doppeldump <object path>` -- full property list of one object (loads its package if needed)."""
    target = line[cmd_len:].strip()
    obj = _find_any(target) if target else None
    if obj is None:
        _log(f"{target!r}: not found")
        return
    _dump_properties(obj, target)


add_command("doppeldump", _doppeldump_command)

# ---------------------------------------------------------------- hologram look probe
_holo_state = {"head_mics": {}, "head_originals": {}}

_HOLO_SCALARS = ("p_DigiStructEnable", "p_DigistructToggle", "p_EnablePowerEmissive", "p_Hologram_Enable", "p_ColorStructEnable")
_HOLO_PRESETS = {
    "none": {"scalars": {}, "vectors": {}},
    # BL2 Master_Player digistruct branch; Toggle is the dissolve amount
    "digi": {"scalars": {"p_DigiStructEnable": 1.0, "p_DigistructToggle": 1.0}, "vectors": {"p_DigiStructColor": (0.0, 3.0, 4.0, 1.0)}},
    "digi0": {"scalars": {"p_DigiStructEnable": 1.0, "p_DigistructToggle": 0.0}, "vectors": {"p_DigiStructColor": (0.0, 3.0, 4.0, 1.0)}},
    "digihalf": {"scalars": {"p_DigiStructEnable": 1.0, "p_DigistructToggle": 0.5}, "vectors": {"p_DigiStructColor": (0.0, 3.0, 4.0, 1.0)}},
    "digiblue": {"scalars": {"p_DigiStructEnable": 1.0, "p_DigistructToggle": 1.0}, "vectors": {}},
    "digipower": {"scalars": {"p_DigiStructEnable": 1.0, "p_DigistructToggle": 1.0, "p_EnablePowerEmissive": 1.0}, "vectors": {"p_DigiStructColor": (0.0, 3.0, 4.0, 1.0)}},
    "holo": {"scalars": {"p_Hologram_Enable": 1.0}, "vectors": {}},
    "colorstruct": {"scalars": {"p_ColorStructEnable": 1.0}, "vectors": {}},
    "power": {"scalars": {"p_EnablePowerEmissive": 1.0}, "vectors": {}},
}


def _holo_apply(mic, preset, color):
    """Write a preset's parameters onto a material instance (zeroing the others first)."""
    spec = _HOLO_PRESETS[preset]
    for name in _HOLO_SCALARS:
        mic.SetScalarParameterValue(ParameterName=name, Value=float(spec["scalars"].get(name, 0.0)))
    vectors = {"p_DigiStructColor": (0.2, 1.0, 3.0, 1.0)}
    vectors.update(spec["vectors"])
    if color is not None:
        vectors["p_DigiStructColor"] = color
    for name, (r, g, b, a) in vectors.items():
        mic.SetVectorParameterValue(ParameterName=name, Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))


def _doppelholo_command(line: str, cmd_len: int) -> None:
    _stamp('doppelholo', line)
    """
    Console command: `doppelholo <preset> [R G B]` -- hologram-style presets
    from BL2's own Master_Player shader on the live clones.
      body: written straight onto the clone's existing per-pawn material
            instance (creating a new instance on the body was fine but
            unnecessary).
      head: the archetype's shared instance must NOT be written to (that
            blanked the head), so an engine-made child instance is created
            once per head and written to instead.
    Presets: none digi digi0 digihalf digiblue digipower holo colorstruct power; `off` restores.
    """
    parts = line[cmd_len:].split()
    if not parts:
        _log("usage: doppelholo <none|digi|digi0|digihalf|digiblue|digipower|holo|colorstruct|power|off> [R G B]")
        return
    preset = parts[0].lower()
    color = None
    if len(parts) >= 4:
        try:
            color = (float(parts[1]), float(parts[2]), float(parts[3]), 1.0)
        except ValueError:
            pass
    if preset == "zero":
        # doppelholo zero [p_Hologram_Enable]: Zer0's decoy shader with Jack's textures
        from . import digijack
        value = None
        if len(parts) >= 2:
            try:
                value = float(parts[1])
            except ValueError:
                pass
        digijack.holo_zero(value)
        _log(f"zero hologram mode (p_Hologram_Enable={digijack.ZERO_HOLO_ENABLE}) -- applies to clones on the next tick")
        return
    if preset == "creature":
        # doppelholo creature [threshold] [multiplier] [enable] [R G B]:
        # BL2's Master_CreatureDigistruct (the creature/NPC skin shader with
        # the digistruct branch that has p_DigistructThreshold and
        # p_DigistructMultiplier) as parent, Jack's textures on top. The
        # multiplier scales the noise against the height sweep -- large
        # values should let the chunks cover the whole body.
        from . import digijack
        nums = []
        for tok in parts[1:]:
            try:
                nums.append(float(tok))
            except ValueError:
                pass
        threshold = nums[0] if len(nums) >= 1 else 0.0
        multiplier = nums[1] if len(nums) >= 2 else 8.0
        enable = nums[2] if len(nums) >= 3 else 1.0
        color = tuple(nums[3:6]) + (1.0,) if len(nums) >= 6 else (0.0, 3.0, 4.0, 1.0)
        digijack.holo_reparent(
            "Common_Materials.Creature.Master_CreatureDigistruct", "Common_Materials",
            {"p_DigiStructEnable": enable, "p_DigistructThreshold": threshold, "p_DigistructMultiplier": multiplier, "p_fade": 1.0, "p_HighlightsIntensity": 2.0, "p_ShadowsIntensity": 2.0},
            {"p_DissolveColor": color, "p_EmissiveScale": (1.0, 1.0, 1.0, 1.0)},
        )
        _log(f"creature digistruct: threshold={threshold} multiplier={multiplier} enable={enable} color={color} -- applies on the next tick")
        return
    if preset != "off" and preset not in _HOLO_PRESETS:
        _log(f"unknown preset {preset!r}")
        return
    clones = [c for _, c in _fall_find_clones() if c is not None]
    if not clones:
        _log("no live clones -- cast first")
        return
    for pawn in clones:
        # body
        try:
            body = pawn.Mesh
            mats = [body.GetMaterial(i) for i in range(len(list(body.Materials)) or 1)]
        except Exception as e:  # noqa: BLE001
            _log(f"  body materials unreadable {e!r}")
            mats = []
        for i, m in enumerate(mats):
            if m is None:
                continue
            try:
                _holo_apply(m, "none" if preset == "off" else preset, color)
                _log(f"  body[{i}] {_path(m).split('.')[-1]} <- {preset} {color or ''}")
            except Exception as e:  # noqa: BLE001
                _log(f"  body[{i}] failed: {e!r}")
        # head
        try:
            head = pawn.HeadMesh
        except Exception:
            head = None
        if head is None:
            continue
        hkey = _path(head)
        try:
            if preset == "off":
                orig = _holo_state["head_originals"].get(hkey)
                if orig is not None:
                    head.SetMaterial(ElementIndex=0, Material=orig)
                    _holo_state["head_mics"].pop(hkey, None)
                    _log("  head restored")
                continue
            mic = _holo_state["head_mics"].get(hkey)
            if mic is None:
                _holo_state["head_originals"][hkey] = head.GetMaterial(0)
                mic = head.CreateAndSetMaterialInstanceConstant(ElementIndex=0)
                _holo_state["head_mics"][hkey] = mic
            _holo_apply(mic, preset, color)
            _log(f"  head {_path(mic).split('.')[-1]} <- {preset} {color or ''}")
        except Exception as e:  # noqa: BLE001
            _log(f"  head failed: {e!r}")


add_command("doppelholo", _doppelholo_command)


def _doppelfindall_command(line: str, cmd_len: int) -> None:
    _stamp('doppelfindall', line)
    """Console command: `doppelfindall <text>` -- every loaded object of ANY class whose path contains <text>."""
    needle = line[cmd_len:].strip().lower()
    if not needle:
        _log("usage: doppelfindall <text>")
        return
    hits = []
    try:
        for obj in unrealsdk.find_all("Object", exact=False):
            try:
                path = obj._path_name()
            except Exception:
                continue
            if needle in path.lower():
                try:
                    hits.append(f"[{obj.Class.Name}] {path}")
                except Exception:
                    hits.append(path)
    except Exception as e:  # noqa: BLE001
        _log(f"scan failed: {e!r}")
    for h in sorted(hits)[:200]:
        _log("   " + h)
    _log(f"doppelfindall '{needle}': {len(hits)} match(es)")


add_command("doppelfindall", _doppelfindall_command)


def _doppelpulse_command(line: str, cmd_len: int) -> None:
    _stamp('doppelpulse', line)
    """
    Console command -- drives Master_Player's digistruct branch the way the
    game's own re-rez effect does (Toggle held, ENABLE is the amount):
      doppelpulse ramp [seconds] [max]   Enable sweeps 0 -> max (default 5) over seconds (default 20), repeating
      doppelpulse hold <enable>          freeze Enable at a value (e.g. 2.5)
      doppelpulse toggle <0|1>           set the held Toggle mode flag (default 1)
      doppelpulse <lo> <hi> <hz> [R G B] [power]   pulse Enable between lo..hi
      doppelpulse on | off
    """
    from . import digijack
    parts = line[cmd_len:].split()
    if not parts:
        _log(f"pulse: enable {digijack.HOLO_TOGGLE_LO}..{digijack.HOLO_TOGGLE_HI} hz={digijack.HOLO_PULSE_HZ} toggle={digijack.HOLO_TOGGLE_VALUE} color={digijack.HOLO_COLOR} power={digijack.HOLO_POWER_EMISSIVE} enabled={digijack.HOLO_ENABLED} mode={digijack.HOLO_MODE}")
        return
    cmd = parts[0].lower()
    if cmd == "off":
        digijack.holo_reconfigure(digijack.HOLO_TOGGLE_LO, digijack.HOLO_TOGGLE_HI, digijack.HOLO_PULSE_HZ, enabled=False)
        _log("pulse off")
        return
    if cmd == "on":
        digijack.holo_reconfigure(1.5, 3.0, 0.5, (0.0, 3.0, 4.0, 1.0), 0.0, enabled=True, toggle=1.0)
        _log("pulse on (defaults)")
        return
    if cmd == "toggle":
        try:
            v = float(parts[1])
        except (ValueError, IndexError):
            _log("usage: doppelpulse toggle <0|1>")
            return
        digijack.holo_reconfigure(digijack.HOLO_TOGGLE_LO, digijack.HOLO_TOGGLE_HI, digijack.HOLO_PULSE_HZ, enabled=True, ramp=digijack.HOLO_RAMP_SECONDS, toggle=v)
        _log(f"toggle held at {v}")
        return
    if cmd == "hold":
        try:
            v = float(parts[1])
        except (ValueError, IndexError):
            _log("usage: doppelpulse hold <enable value>")
            return
        digijack.holo_reconfigure(v, v, 0.0, enabled=True)
        _log(f"enable held at {v}")
        return
    if cmd == "saw":
        # doppelpulse saw <lo> <hi> <hz>: Enable rises lo -> hi then snaps back (scan band)
        try:
            lo, hi, hz = float(parts[1]), float(parts[2]), float(parts[3])
        except (ValueError, IndexError):
            _log("usage: doppelpulse saw <lo> <hi> <hz>")
            return
        digijack.holo_reconfigure(lo, hi, hz, enabled=True, wave="saw")
        _log(f"saw: Enable {lo} -> {hi} at {hz} Hz")
        return
    if cmd == "ramp":
        try:
            secs = float(parts[1]) if len(parts) > 1 else 20.0
            mx = float(parts[2]) if len(parts) > 2 else 5.0
        except ValueError:
            secs, mx = 20.0, 5.0
        digijack.holo_reconfigure(0.0, mx, 0.0, enabled=True, ramp=secs, ramp_max=mx)
        _log(f"ramp: Enable 0 -> {mx} over {secs:.0f}s, repeating (value = {mx} * seconds / {secs:.0f})")
        return
    try:
        lo, hi, hz = float(parts[0]), float(parts[1]), float(parts[2])
    except (ValueError, IndexError):
        _log("usage: doppelpulse ramp [s] [max] | hold <v> | toggle <0|1> | <lo> <hi> <hz> [R G B] [power] | on | off")
        return
    color = None
    power = None
    rest = parts[3:]
    if len(rest) >= 3:
        try:
            color = (float(rest[0]), float(rest[1]), float(rest[2]), 1.0)
            rest = rest[3:]
        except ValueError:
            pass
    if rest:
        try:
            power = float(rest[0])
        except ValueError:
            pass
    digijack.holo_reconfigure(lo, hi, hz, color, power, enabled=True)
    _log(f"pulse: enable {lo}..{hi} hz={hz} color={color or digijack.HOLO_COLOR} power={power if power is not None else digijack.HOLO_POWER_EMISSIVE}")


add_command("doppelpulse", _doppelpulse_command)


def _doppelgfx_command(line: str, cmd_len: int) -> None:
    _stamp('doppelgfx', line)
    """
    Console command: `doppelgfx <actionscript path> [frame]` -- resolve a
    Scaleform object in the live HUD movie, report its _name/_totalframes/
    _currentframe, and optionally GotoAndStopI(frame) it. With no path, tries
    the likely homes of the action-skill bar clip.
    """
    from mods_base import get_pc
    pc = get_pc()
    try:
        movie = pc.myHUD.HUDMovie
    except Exception:
        movie = None
    if movie is None:
        _log("no HUD movie")
        return
    parts = line[cmd_len:].split()
    frame = None
    if len(parts) >= 2:
        try:
            frame = int(parts[1])
        except ValueError:
            pass
    if parts:
        paths = [parts[0]]
    else:
        # LiftActionSkill.EnableActionSkillHUD (WillowGame.upk bytecode) talks to
        # "p1.activeAbility.gotoAndStop", so the player HUD sits under a p1 panel.
        prefixes = ("_root.p1.", "p1.", "_root.", "", "_root.hud.p1.", "_level0.p1.")
        suffixes = ("activeAbility", "activeAbility.placeholderTexture", "activeAbility.bar",
                    "activeAbility.placeholderTexture.bar", "activeAbility.meter", "activeAbility.clip")
        paths = [pre + suf for pre in prefixes for suf in suffixes]
    found_any = False
    gfx_class = unrealsdk.find_class("GFxObject")
    for path in paths:
        try:
            obj = movie.GetVariableObject(Path=path, Type=gfx_class)
        except Exception as e:  # noqa: BLE001
            _log(f"  {path}: GetVariableObject raised {e!r}")
            continue
        if obj is None:
            if parts:
                _log(f"  {path}: <no object>")
            continue
        found_any = True
        info = {}
        for member in ("_name", "_totalframes", "_currentframe", "_visible", "_alpha", "_x", "_y", "_width", "_height"):
            try:
                info[member] = obj.GetFloat(Member=member) if member != "_name" else obj.GetString(Member=member)
            except Exception:
                pass
        _log(f"  {path}: {info}")
        if frame is not None and parts:
            try:
                obj.GotoAndStopI(frame=frame)
                _log(f"    GotoAndStopI({frame}) -> _currentframe={obj.GetFloat(Member='_currentframe')}")
            except Exception as e:  # noqa: BLE001
                _log(f"    GotoAndStopI raised {e!r}")
    if not found_any:
        _log("  nothing resolved at any candidate path")


add_command("doppelgfx", _doppelgfx_command)


_PATTERN_TEXTURES = {
    "cube": "FX_Shared_Digistruct.Textures.Tex_Cube_Scanlines",
    "grainy": "FX_Shared_Digistruct.Textures.GrainyScanLines",
    "sides": "FX_CharacterAbilities.Textures.Digistruct_CubeSides",
    "uv": "FX_CharacterAbilities.Smesh.DigistructUV_Template",
}


def _doppelpattern_command(line: str, cmd_len: int) -> None:
    _stamp('doppelpattern', line)
    """
    Console command: `doppelpattern <cube|grainy|sides|uv|path> [intensity] [R G B A] [scale] [scroll]`
    -- paint a digistruct pattern texture over the clones' real skin through
    Master_Player's pattern overlay layer, scrolling over time.
    `doppelpattern off` disables all hologram driving.
    """
    from . import digijack
    parts = line[cmd_len:].split()
    if not parts:
        _log("usage: doppelpattern <cube|grainy|sides|uv|texture path> [intensity] [R G B A] [scale] [scroll] | off")
        return
    if parts[0].lower() == "off":
        digijack.holo_reconfigure(digijack.HOLO_TOGGLE_LO, digijack.HOLO_TOGGLE_HI, digijack.HOLO_PULSE_HZ, enabled=False)
        _log("pattern off")
        return
    tex = _PATTERN_TEXTURES.get(parts[0].lower(), parts[0])
    nums = []
    for tok in parts[1:]:
        try:
            nums.append(float(tok))
        except ValueError:
            pass
    intensity = nums[0] if len(nums) >= 1 else None
    color = tuple(nums[1:5]) if len(nums) >= 5 else None
    scale = nums[5] if len(nums) >= 6 else None
    scroll = nums[6] if len(nums) >= 7 else None
    digijack.holo_pattern(tex, intensity, color, scale, scroll)
    _log(f"pattern: tex={tex} intensity={digijack.HOLO_PATTERN_INTENSITY} color={digijack.HOLO_PATTERN_COLOR} scale={digijack.HOLO_PATTERN_SCALE} scroll={digijack.HOLO_PATTERN_SCROLL}")


add_command("doppelpattern", _doppelpattern_command)


_matswap_originals = {}


def _doppelmatswap_command(line: str, cmd_len: int) -> None:
    _stamp('doppelmatswap', line)
    """
    Console command: `doppelmatswap [body path] [head path]` -- put material
    instances straight onto the live clones' body and head (defaults: the
    TPS Digi-Jack instances imported into the streaming file). `off` restores.
    Rendering as the grey default material means the instance's shader is
    not available; rendering as TPS's Digi-Jack means the shader cache took.
    """
    parts = line[cmd_len:].split()
    body_path = parts[0] if parts else "Quince_Char_Doppelganger.Materials.MI_DigiJack_Body"
    head_path = parts[1] if len(parts) > 1 else "Quince_Char_Doppelganger.Materials.MI_DigiJack_Head"
    clones = [c for _, c in _fall_find_clones() if c is not None]
    if not clones:
        _log("no live clones -- cast first")
        return
    if parts and parts[0].lower() == "off":
        for pawn in clones:
            for comp_name in ("Mesh", "HeadMesh"):
                comp = getattr(pawn, comp_name, None)
                if comp is None:
                    continue
                orig = _matswap_originals.get(_path(comp))
                if orig is not None:
                    comp.SetMaterial(ElementIndex=0, Material=orig)
        _log("restored")
        return
    body = _find_any(body_path)
    head = _find_any(head_path)
    _log(f"body instance: {body}  head instance: {head}")
    for pawn in clones:
        for comp_name, mic in (("Mesh", body), ("HeadMesh", head)):
            comp = getattr(pawn, comp_name, None)
            if comp is None or mic is None:
                continue
            key = _path(comp)
            if key not in _matswap_originals:
                _matswap_originals[key] = comp.GetMaterial(0)
            try:
                comp.SetMaterial(ElementIndex=0, Material=mic)
                _log(f"  {comp_name} <- {_path(mic)}")
            except Exception as e:  # noqa: BLE001
                _log(f"  {comp_name} failed: {e!r}")


add_command("doppelmatswap", _doppelmatswap_command)


def _doppelhole_command(line: str, cmd_len: int) -> None:
    _stamp('doppelhole', line)
    """
    Console command: `doppelhole <scale> [glow]` -- tune the Digi-Jack hole
    density live. The patched shader kills a pixel where
    saturate(scale * LUT_A.g * LUT_B.g + 0.075) < 1/3, i.e. where the noise
    product is below 0.258 / scale: SMALLER scale = MORE holes (TPS ships 40).
    `glow` scales the cyan scanline glow (1 = TPS). Values land on the shared
    MI_DigiJack instances and on every per-clone child, so they apply at once.
    """
    parts = line[cmd_len:].split()
    if not parts:
        _log("usage: doppelhole <scale> [glow]   (TPS: 40 1; try 20, 10, 5)")
        return
    scale = float(parts[0])
    glow = float(parts[1]) if len(parts) > 1 else None
    targets = []
    for path in ("Quince_Char_Doppelganger.Materials.MI_DigiJack_Body", "Quince_Char_Doppelganger.Materials.MI_DigiJack_Head"):
        mic = _find_any(path)
        if mic is not None:
            targets.append(mic)
    for _, pawn in _fall_find_clones():
        if pawn is None:
            continue
        for comp_name in ("Mesh", "HeadMesh"):
            comp = getattr(pawn, comp_name, None)
            try:
                mat = comp.GetMaterial(0) if comp is not None else None
            except Exception:  # noqa: BLE001
                mat = None
            if mat is not None and mat not in targets:
                targets.append(mat)
    n = 0
    for mat in targets:
        try:
            mat.SetScalarParameterValue(ParameterName="p_HoleScale", Value=scale)
            if glow is not None:
                mat.SetScalarParameterValue(ParameterName="p_GlowIntensity", Value=glow)
            n += 1
        except Exception as e:  # noqa: BLE001
            _log(f"  {_path(mat)}: {e!r}")
    _log(f"p_HoleScale={scale}" + (f" p_GlowIntensity={glow}" if glow is not None else "") + f" on {n} material(s)")


add_command("doppelhole", _doppelhole_command)













add_command("doppelnameid", _doppelnameid_command)
add_command("doppelclone", _doppelclone_command)
add_command("doppelrefcheck", _doppelrefcheck_command)
add_command("doppeltree", _doppeltree_command)
add_command("doppelclass", _doppelclass_command)
add_command("doppelfind", _doppelfind_command)
add_command("doppelspawn", _doppelspawn_command)


def _doppelseqscan_command(line: str, cmd_len: int) -> None:
    _stamp('doppelseqscan', line)
    """
    Console command: `doppelseqscan` -- list every AnimSequence in memory whose
    RotationCompressionFormat is ACF_None (0): that is exactly what the
    engine's "0: unknown or unsupported animation compression format" crash
    is complaining about, so whatever shows up here is the culprit.
    """
    total = 0; bad = []
    for seq in unrealsdk.find_all("AnimSequence"):
        total += 1
        try:
            rot = int(seq.RotationCompressionFormat)
            key = int(seq.KeyEncodingFormat)
            frames = int(seq.NumFrames)
            name = str(seq.SequenceName)
        except Exception as e:  # noqa: BLE001
            bad.append(f"{_path(seq)}: unreadable {e!r}")
            continue
        if rot == 0 or frames == 0:
            bad.append(f"{_path(seq)} seq={name} rot={rot} key={key} frames={frames}")
    _log(f"{total} AnimSequences in memory; {len(bad)} with ACF_None rotation / zero frames:")
    for b in bad[:80]:
        _log("   " + b)
    if not bad:
        _log("   none -- the bad sequence is created later (at scope time)")


add_command("doppelseqscan", _doppelseqscan_command)


# ---------------------------------------------------------------- placement probe
# `doppelplace [seconds]`: the BL2 twin of tps-research's `tpsplace`, same
# maths and same output lines, so the two logs can be laid side by side:
# for each clone, where it APPEARS and how it falls/rests, as forward / right
# / up in the player's view frame at cast time, feet relative to the player's
# feet (Location.Z - CollisionHeight on both), physics mode and vertical
# velocity every 0.25s.
import math as _math
_place_state = {"until": 0.0, "next": 0.0, "hooked": False, "seen": {}, "t0": None, "frame": None, "seconds": 6.0}


def _place_frame(pc):
    pawn = pc.Pawn
    yaw = pc.Rotation.Yaw / 65535.0 * _math.tau
    fwd = (_math.cos(yaw), _math.sin(yaw))
    right = (-_math.sin(yaw), _math.cos(yaw))
    loc = pawn.Location
    try:
        floor = pawn.Floor
        floor_txt = f"({floor.X:.2f},{floor.Y:.2f},{floor.Z:.2f}) slope={_math.degrees(_math.acos(max(-1.0, min(1.0, floor.Z)))):.1f}deg"
        uphill = -(floor.X * fwd[0] + floor.Y * fwd[1])
        floor_txt += f" ahead={'UP' if uphill > 0.02 else 'DOWN' if uphill < -0.02 else 'flat'}({uphill:+.2f})"
    except Exception:
        floor_txt = "?"
    try:
        half = float(pawn.CylinderComponent.CollisionHeight)
    except Exception:
        half = 66.0
    return {"origin": (loc.X, loc.Y, loc.Z), "feet_z": loc.Z - half, "half": half, "fwd": fwd, "right": right, "floor": floor_txt, "yaw": pc.Rotation.Yaw}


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
            unrealsdk.hooks.remove_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "doppelplace")
        except Exception:
            pass
        st["hooked"] = False
        _log("doppelplace: done")
        return
    pc = obj
    clones = [(l, c) for l, c in _fall_find_clones() if c is not None]
    if not clones:
        try:
            st["frame"] = _place_frame(pc)
        except Exception as e:  # noqa: BLE001
            _log(f"doppelplace: frame read failed {e!r}")
        return
    if st["t0"] is None:
        st["t0"] = now
        fr = st["frame"]
        _log(f"CAST frame: origin=({fr['origin'][0]:.0f},{fr['origin'][1]:.0f},{fr['origin'][2]:.0f}) feet_z={fr['feet_z']:.0f} "
             f"(player CollisionHeight {fr['half']:.0f}) yaw={fr['yaw']} floor={fr['floor']}")
    t = now - st["t0"]
    if t > st["seconds"]:
        st["until"] = 0.0
    fr = st["frame"]
    for label, pawn in clones:
        path = _path(pawn)
        try:
            f, r, up = _place_rel(fr, pawn.Location)
            half = float(pawn.CylinderComponent.CollisionHeight)
            feet_up = (pawn.Location.Z - half) - fr["feet_z"]
        except Exception as e:  # noqa: BLE001
            _log(f"t={t:4.2f} {label}: read failed {e!r}")
            continue
        if path not in st["seen"]:
            st["seen"][path] = now
            try:
                mesh_z = pawn.Mesh.Translation.Z
            except Exception:
                mesh_z = "?"
            _log(f"APPEAR {label}: forward={f:.0f} right={r:.0f} up={up:.0f} (feet {feet_up:+.0f} vs player feet) phys={int(pawn.Physics)} "
                 f"CollisionHeight={half:.0f} Mesh.Translation.Z={mesh_z} gravity={pawn.GetGravityZ():.0f}")
        elif now >= st["next"]:
            try:
                vz = pawn.Velocity.Z
            except Exception:
                vz = 0.0
            _log(f"t={t:4.2f} {label}: forward={f:.0f} right={r:.0f} up={up:.0f} feet={feet_up:+.0f} phys={int(pawn.Physics)} vz={vz:.0f}")
    if now >= st["next"]:
        st["next"] = now + 0.25


def _doppelplace_command(line: str, cmd_len: int) -> None:
    _stamp("doppelplace", line)
    seconds = 6.0
    try:
        seconds = float(line[cmd_len:].strip() or 6.0)
    except Exception:
        pass
    now = _time.monotonic()
    _place_state.update({"until": now + seconds + 30.0, "next": now, "seen": {}, "t0": None, "frame": None, "seconds": seconds})
    if not _place_state["hooked"]:
        unrealsdk.hooks.add_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "doppelplace", _place_tick)
        _place_state["hooked"] = True
    _log(f"doppelplace: waiting for the cast (up to 30s), then sampling {seconds:.0f}s -- stand still on flat ground and cast now")


add_command("doppelplace", _doppelplace_command)


# ---------------------------------------------------------------- particle / effect probes
# `doppelfx <ParticleSystem path> [distance] [height]`: spawn the system in
# front of the player (default 300u ahead, at feet+88) so an imported system
# can be judged on its own. `doppelfx list` prints the imported TPS systems.
# `doppelcfx <CoordinatedEffectDefinition path> [player]`: push the effect on
# the first live clone (or the player's pawn) through the mod's helper, which
# logs whether the coordinator reports it running.
_FX_KNOWN = [
    "Quince_FX.Particles.PS_DigiJacks_DeRez",
    "Quince_FX.Particles.Part_DigiJack_Spawn_Shock",
    "FX_ENV_InteractiveObjects.Particles.EmergencyTeleportOutpostRespawn_Part",
    "FX_Shared_Digistruct.Particles.Misc.Part_Digistruct_Background_Lines",
    "FX_ENV_Sparks_Px.Particles.Part_Generator_Shock_Px",
    "FX_Tulip_CHAR_Mechromancer.Particles.Part_Summon_DeathTrap",
    "FX_Shared_Digistruct.Particles.Part_Tediore_Digistruct",
]


_fx_kill_state = {"pending": [], "hooked": False}


def _fx_kill_tick(obj, args, ret, func):
    """Kill the named emitters' particles a couple of ticks after a doppelfx spawn (their burst lands on the first tick)."""
    st = _fx_kill_state
    keep = []
    for comp, names, ticks in st["pending"]:
        if ticks > 0:
            keep.append((comp, names, ticks - 1))
            continue
        for name in names:
            try:
                comp.KillParticlesInEmitter(EmitterName=name)
                _log(f"doppelfx: killed particles of emitter {name}")
            except Exception as e:  # noqa: BLE001
                _log(f"doppelfx: KillParticlesInEmitter({name}) failed {e!r}")
    st["pending"] = keep
    if not keep and st["hooked"]:
        try:
            unrealsdk.hooks.remove_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "doppelfx_kill")
        except Exception:
            pass
        st["hooked"] = False


def _doppelfx_command(line: str, cmd_len: int) -> None:
    _stamp("doppelfx", line)
    args = line[cmd_len:].split()
    if not args or args[0] == "list":
        for i, path in enumerate(_FX_KNOWN):
            _log(f"   [{i}] {path}")
        _log("usage: doppelfx <path or index> [distance=300] [height above feet=0] [scale=1] [pitch=0] [off:Emitter,Emitter] [lod:N]")
        _log("   DeRez emitters: DigiSprites, DigiMesh (cubes), Spikes (streaks)")
        return
    # doppelfx <path|index> [distance] [height above feet] [scale] [pitch] [off:Emitter,Emitter]
    path = _FX_KNOWN[int(args[0])] if args[0].isdigit() else args[0]
    nums = [a for a in args[1:] if not a.startswith("off:") and not a.startswith("lod:")]
    off = [a[4:] for a in args[1:] if a.startswith("off:")]
    lod = [int(a[4:]) for a in args[1:] if a.startswith("lod:")]
    disable = off[0].split(",") if off else []
    dist = float(nums[0]) if len(nums) > 0 else 300.0
    height = float(nums[1]) if len(nums) > 1 else 0.0
    scale = float(nums[2]) if len(nums) > 2 else 1.0
    pitch = int(nums[3]) if len(nums) > 3 else 0
    try:
        from . import digijack
        template = digijack._find_object_any(path, "ParticleSystem")
    except Exception as e:  # noqa: BLE001
        _log(f"doppelfx: lookup failed {e!r}")
        return
    if template is None:
        _log(f"doppelfx: {path} not found")
        return
    try:
        pc = unrealsdk.find_all("WillowPlayerController")
        pc = [c for c in pc if "Default__" not in c._path_name()][0]
        pawn = pc.Pawn
        try:
            eff = template.EffectiveParticleSystemAfterPhysXMutator()
            if eff is not None and eff != template:
                _log(f"doppelfx: PhysX variant in use: {eff}")
                template = eff
        except Exception:
            pass
        yaw = pc.Rotation.Yaw / 65535.0 * _math.tau
        feet = pawn.Location.Z - float(pawn.CylinderComponent.CollisionHeight)
        loc = unrealsdk.make_struct("Vector", X=pawn.Location.X + _math.cos(yaw) * dist, Y=pawn.Location.Y + _math.sin(yaw) * dist, Z=feet + height)
        rot = unrealsdk.make_struct("Rotator", Pitch=pitch, Yaw=int(pc.Rotation.Yaw), Roll=0)
        comp = pawn.WorldInfo.MyEmitterPool.SpawnEmitter(EmitterTemplate=template, SpawnLocation=loc, SpawnRotation=rot)
        if comp is not None and scale != 1.0:
            comp.SetScale(scale)
        if lod:
            try:
                comp.SetLODLevel(InLODLevel=lod[0])
                _log(f"doppelfx: LOD forced to {lod[0]}; now GetLODLevel()={comp.GetLODLevel()}")
            except Exception as e:  # noqa: BLE001
                _log(f"doppelfx: SetLODLevel failed {e!r}")
        else:
            try:
                _log(f"doppelfx: LOD in use = {comp.GetLODLevel()} (template LODMethod={template.LODMethod}, LODDistances={list(template.LODDistances)})")
            except Exception as e:  # noqa: BLE001
                _log(f"doppelfx: LOD query failed {e!r}")
        # BL2's ParticleSystemComponent has no SetEmitterEnable; the closest is
        # killing that emitter's particles once they exist (next tick), so
        # off:Name is done through a one-shot tick hook.
        if disable:
            _fx_kill_state["pending"].append((comp, list(disable), 2))
            if not _fx_kill_state["hooked"]:
                unrealsdk.hooks.add_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "doppelfx_kill", _fx_kill_tick)
                _fx_kill_state["hooked"] = True
        _log(f"doppelfx: spawned {path} at ({loc.X:.0f},{loc.Y:.0f},{loc.Z:.0f}) height={height:.0f} scale={scale} pitch={pitch} -> {comp}")
    except Exception as e:  # noqa: BLE001
        _log(f"doppelfx: spawn failed {e!r}")


add_command("doppelfx", _doppelfx_command)


def _doppelcfx_command(line: str, cmd_len: int) -> None:
    _stamp("doppelcfx", line)
    args = line[cmd_len:].split()
    if not args:
        _log("usage: doppelcfx <CoordinatedEffectDefinition path> [player]")
        return
    path = args[0]
    try:
        from . import digijack
        target = None
        if len(args) < 2 or args[1] != "player":
            clones = [(l, c) for l, c in _fall_find_clones() if c is not None]
            target = clones[0][1] if clones else None
        if target is None:
            pc = [c for c in unrealsdk.find_all("WillowPlayerController") if "Default__" not in c._path_name()][0]
            target = pc.Pawn
        ok = digijack._apply_coordinated_effect(target, path, label=f"doppelcfx {path.split('.')[-1]}")
        _log(f"doppelcfx: {path} on {target} -> {ok} (see the SDK log line for the coordinator's verdict)")
    except Exception as e:  # noqa: BLE001
        _log(f"doppelcfx failed: {e!r}")


add_command("doppelcfx", _doppelcfx_command)


# ---------------------------------------------------------------- material parameter poke
# `doppelmatparam <MaterialInstanceConstant path> <param> <r> <g> <b> [a]` sets
# a vector parameter on a material instance asset at runtime (persists until
# the game exits) -- for colour experiments on the imported particle
# materials, e.g. doppelmatparam Quince_FX.Materials.MI_FX_DigiJack_Optimism p_color 0.3 0.6 2 1
def _doppelmatparam_command(line: str, cmd_len: int) -> None:
    _stamp("doppelmatparam", line)
    args = line[cmd_len:].split()
    if len(args) < 5:
        _log("usage: doppelmatparam <MIC path> <param> <r> <g> <b> [a]")
        return
    path, pname = args[0], args[1]
    r, g, b = (float(x) for x in args[2:5])
    a = float(args[5]) if len(args) > 5 else 1.0
    try:
        from . import digijack
        mic = digijack._find_object_any(path, "MaterialInstanceConstant")
        if mic is None:
            _log(f"doppelmatparam: {path} not found")
            return
        mic.SetVectorParameterValue(ParameterName=pname, Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
        _log(f"doppelmatparam: {path}.{pname} = ({r}, {g}, {b}, {a})")
    except Exception as e:  # noqa: BLE001
        _log(f"doppelmatparam failed: {e!r}")


add_command("doppelmatparam", _doppelmatparam_command)


# `doppelmattex <MIC path> <param> <Texture2D path>` -- texture parameter poke
# (e.g. Opc_GP EngineResources.WhiteSquareTexture on the Optimism instance).
def _doppelmattex_command(line: str, cmd_len: int) -> None:
    _stamp("doppelmattex", line)
    args = line[cmd_len:].split()
    if len(args) < 3:
        _log("usage: doppelmattex <MIC path> <param> <Texture2D path>")
        return
    try:
        from . import digijack
        mic = digijack._find_object_any(args[0], "MaterialInstanceConstant")
        tex = digijack._find_object_any(args[2], "Texture2D")
        if mic is None or tex is None:
            _log(f"doppelmattex: mic={mic} tex={tex}")
            return
        mic.SetTextureParameterValue(ParameterName=args[1], Value=tex)
        _log(f"doppelmattex: {args[0]}.{args[1]} = {tex}")
    except Exception as e:  # noqa: BLE001
        _log(f"doppelmattex failed: {e!r}")


add_command("doppelmattex", _doppelmattex_command)


# `doppelmatval <material path> <param> [param ...]` -- BL2 twin of tpsmatval:
# the values the engine resolves for those parameters (vector/scalar/texture).
def _bl2_matval(obj, pname):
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


def _doppelmatval_command(line: str, cmd_len: int) -> None:
    _stamp("doppelmatval", line)
    args = line[cmd_len:].split()
    if len(args) < 2:
        _log("usage: doppelmatval <material path> <param> [param ...]")
        return
    try:
        from . import digijack
        obj = digijack._find_object_any(args[0], "MaterialInterface")
    except Exception as e:  # noqa: BLE001
        _log(f"doppelmatval: lookup failed {e!r}")
        return
    if obj is None:
        _log(f"doppelmatval: {args[0]} not found")
        return
    _log(f"{_path(obj)} [{obj.Class.Name}]")
    for pname in args[1:]:
        _log(f"   {pname}: {_bl2_matval(obj, pname)}")


add_command("doppelmatval", _doppelmatval_command)


# ---------------------------------------------------------------- death-burst tuning knobs
# `doppelburst color <r> <g> <b> [a]`  -> the cube emitters get a runtime
#     material instance (child of Deathtrap's Mat_DigistructCube_Face) with
#     that Color_Multiply; TPS's own cube material has NO such multiply, so
#     (1,1,1) is the neutral starting point and the particle colour (blue-white)
#     does the rest.
# `doppelburst mesh tps|orange|slag` -> which cube-group mesh the two mesh
#     emitters use (TPS's repaired import vs Deathtrap's).
# `doppelburst material slag|face|inst|mine` -> cube material: the Slag
#     instance (purple), the bare Face master (BL2 orange default), the orange
#     _INST, or the runtime instance from `color`.
_burst_mic = {"mic": None}
_BURST_MESHES = {"tps": "Quince_FX.Meshes.DigistructCube_Group_Smesh",
                 "orange": "FX_Tulip_CHAR_Mechromancer.Mesh.DigistructCube_Group_Smesh_Orange",
                 "slag": "FX_Tulip_CHAR_Mechromancer.Mesh.DigistructCube_Group_Smesh_Slag"}
_BURST_MATS = {"slag": "FX_Tulip_CHAR_Mechromancer.Materials.Mat_DigistructCube_Slag",
               "face": "FX_Tulip_CHAR_Mechromancer.Materials.Mat_DigistructCube_Face",
               "inst": "FX_Tulip_CHAR_Mechromancer.Materials.Mat_DigistructCube_Face_INST"}
_BURST_CUBE_MODULES = ("Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleRequired_3",
                       "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleRequired_5")
_BURST_MESH_MODULES = ("Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleTypeDataMesh_0",
                       "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleTypeDataMesh_2")


def _doppelburst_command(line: str, cmd_len: int) -> None:
    _stamp("doppelburst", line)
    args = line[cmd_len:].split()
    if not args:
        _log("usage: doppelburst color r g b [a] | mesh tps|orange|slag | material slag|face|inst|mine")
        return
    try:
        from . import digijack
        if args[0] == "color":
            r, g, b = (float(x) for x in args[1:4])
            a = float(args[4]) if len(args) > 4 else 1.0
            mic = _burst_mic["mic"]
            if mic is None:
                parent = digijack._find_object_any(_BURST_MATS["face"], "Material")
                mic = unrealsdk.construct_object("MaterialInstanceConstant", parent.Outer, "MIC_DigiJackBurstCubes", 0, None)
                mic.SetParent(NewParent=parent)
                _burst_mic["mic"] = mic
            mic.SetVectorParameterValue(ParameterName="Color_Multiply", Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
            for path in _BURST_CUBE_MODULES:
                mod = digijack._find_object_any(path, "ParticleModuleRequired")
                if mod is not None:
                    mod.Material = mic
            _log(f"doppelburst: cube material = runtime instance, Color_Multiply=({r}, {g}, {b}, {a})")
        elif args[0] == "mesh":
            mesh = digijack._find_object_any(_BURST_MESHES[args[1]], "StaticMesh")
            for path in _BURST_MESH_MODULES:
                mod = digijack._find_object_any(path, "ParticleModuleTypeDataMesh")
                if mod is not None:
                    mod.Mesh = mesh
            _log(f"doppelburst: cube mesh = {mesh}")
        elif args[0] == "material":
            mat = _burst_mic["mic"] if args[1] == "mine" else digijack._find_object_any(_BURST_MATS[args[1]], "MaterialInterface")
            for path in _BURST_CUBE_MODULES:
                mod = digijack._find_object_any(path, "ParticleModuleRequired")
                if mod is not None:
                    mod.Material = mat
            _log(f"doppelburst: cube material = {mat}")
        else:
            _log("doppelburst: unknown subcommand")
    except Exception as e:  # noqa: BLE001
        _log(f"doppelburst failed: {e!r}")


add_command("doppelburst", _doppelburst_command)


# `doppelburst stretch x|y|z [max=10] [min=2]`: which mesh axis the DeRez cube
# emitters elongate over life (their SizeMultiplyLife curve is (1,1,2) ->
# (1,1,10) on Z, which in BL2 stretches the thin axis of TPS's card boxes into
# needles; TPS shows wide cards, i.e. the stretch lands on a long side there).
def _doppelburst_stretch(args):
    from . import digijack
    axis = args[0].lower()
    hi = float(args[1]) if len(args) > 1 else 10.0
    lo = float(args[2]) if len(args) > 2 else 2.0
    curve = digijack._find_object_any("Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleSizeMultiplyLife_4.DistributionVectorConstantCurve_3", "DistributionVectorConstantCurve")
    if curve is None:
        _log("doppelburst stretch: curve object not found")
        return
    def vec(v):
        return unrealsdk.make_struct("Vector", X=v if axis == "x" else 1.0, Y=v if axis == "y" else 1.0, Z=v if axis == "z" else 1.0)
    cc = curve.ConstantCurve
    pts = cc.Points
    vals = [lo, hi]
    for i in range(len(pts)):
        pt = pts[i]
        pt.OutVal = vec(vals[min(i, 1)])
        pts[i] = pt
    cc.Points = pts
    curve.ConstantCurve = cc
    try:
        curve.bIsDirty = True
    except Exception:
        pass
    back = [(round(p.InVal, 2), (round(p.OutVal.X, 1), round(p.OutVal.Y, 1), round(p.OutVal.Z, 1))) for p in curve.ConstantCurve.Points]
    _log(f"doppelburst stretch {axis}: curve now {back}")


_old_doppelburst = _doppelburst_command


def _doppelburst_command2(line: str, cmd_len: int) -> None:
    args = line[cmd_len:].split()
    if args and args[0] == "stretch":
        _stamp("doppelburst", line)
        try:
            _doppelburst_stretch(args[1:])
        except Exception as e:  # noqa: BLE001
            _log(f"doppelburst stretch failed: {e!r}")
        return
    _old_doppelburst(line, cmd_len)


try:
    from unrealsdk.commands import remove_command as _remove_command
    _remove_command("doppelburst")
except Exception:
    pass
add_command("doppelburst", _doppelburst_command2)


# ---------------------------------------------------------------- burst asset dump (BL2 twin of tpsdumpburst)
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


def _doppeldumpburst_command(line: str, cmd_len: int) -> None:
    _stamp("doppeldumpburst", line)
    from . import digijack
    for path in _BURST_OBJECTS:
        obj = digijack._find_object_any(path)
        if obj is None:
            _log(f"--- {path}: <None>")
            continue
        _log(f"--- {path}: {_path(obj)} ---")
        for name in sorted(n for n in dir(obj) if not n.startswith("_")):
            try:
                value = getattr(obj, name)
            except Exception as e:  # noqa: BLE001
                _log(f"  {name} = <failed: {e!r}>")
                continue
            if callable(value):
                continue
            _log(f"  {name} = {value}")


add_command("doppeldumpburst", _doppeldumpburst_command)



# ---------------------------------------------------------------- teleport-ring tuning
# doppelring z <u above feet> | pitch <0|32768> | scale <s> | climb <u/s>
# Rewrites the summon's ring entry (SUMMON_PARTICLES[0]) and its counter-climb
# in digijack live; the next summon uses the new values.
def _doppelring_command(line: str, cmd_len: int) -> None:
    _stamp("doppelring", line)
    args = line[cmd_len:].split()
    try:
        from . import digijack
        entry = list(digijack.SUMMON_PARTICLES[0])
        name = entry[0].split(".")[-1]
        if len(args) < 2:
            _log(f"ring: z={entry[2][2]} pitch={entry[3]} scale={entry[4]} counter-climb={digijack.RING_COUNTER_CLIMB.get(name)}")
            _log("usage: doppelring z <u above feet> | pitch <0|32768> | scale <s> | climb <u/s of component drift>")
            return
        what, val = args[0], float(args[1])
        if what == "z":
            entry[2] = (entry[2][0], entry[2][1], val)
        elif what == "pitch":
            entry[3] = int(val)
        elif what == "scale":
            entry[4] = val
            # the ring climbs 120 u/s in local space; component scale multiplies that, so drift the component down by the excess
            digijack.RING_COUNTER_CLIMB[name] = (-120.0 * (val - 1.0), 1.2)
        elif what == "climb":
            digijack.RING_COUNTER_CLIMB[name] = (val, 1.2)
        else:
            _log("doppelring: unknown field")
            return
        digijack.SUMMON_PARTICLES = (tuple(entry),) + tuple(digijack.SUMMON_PARTICLES[1:])
        _log(f"ring now: z={entry[2][2]} pitch={entry[3]} scale={entry[4]} counter-climb={digijack.RING_COUNTER_CLIMB.get(name)}")
    except Exception as e:  # noqa: BLE001
        _log(f"doppelring failed: {e!r}")


add_command("doppelring", _doppelring_command)


# ---------------------------------------------------------------- ring watch (doppelringwatch)
# `doppelringwatch [seconds]`: after the next summon, every 0.05s log where the teleport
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
            unrealsdk.hooks.remove_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "doppelringwatch")
        except Exception:
            pass
        st["hooked"] = False
        _log("doppelringwatch: done")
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
        _log(f"doppelringwatch: find_all failed {e!r}")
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
    _stamp("doppelringwatch", line)
    seconds = 4.0
    try:
        seconds = float(line[cmd_len:].strip() or 4.0)
    except Exception:
        pass
    now = _time.monotonic()
    _ringwatch.update({"until": now + seconds + 30.0, "t0": None, "seen": {}, "next": now})
    if not _ringwatch["hooked"]:
        unrealsdk.hooks.add_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "doppelringwatch", _ringwatch_tick)
        _ringwatch["hooked"] = True
    _log(f"doppelringwatch: waiting for the summon (up to 30s), then sampling the ring for {seconds:.0f}s -- cast now")


add_command("doppelringwatch", _ringwatch_command)


# ---------------------------------------------------------------- doppelsound
# `doppelsound <AkEvent path or object name>`: PlayAkEvent on the player pawn.
# Checks that the merged Tulip banks (build_jack_audio.py) really carry Jack's
# Wwise objects -- an AkEvent object whose bank is missing plays nothing.
# `doppelsound list` prints every Ake_Quince event object loaded.
_sound_pending = {"at": 0.0, "event": None, "mode": "pawn", "hooked": False}


def _doppelsound_fire(obj, args, ret, func):
    st = _sound_pending
    if st["event"] is None or _time.monotonic() < st["at"]:
        return
    event = st["event"]
    st["event"] = None
    mode = st["mode"]
    try:
        pc = [c for c in unrealsdk.find_all("WillowPlayerController") if "Default__" not in c._path_name()][0]
        actor = pc.Pawn
        if mode == "clone":
            clones = [c for _, c in _fall_find_clones() if c is not None]
            if not clones:
                _log("doppelsound: no live clone to play on -- cast first")
                return
            actor = clones[0]
        loc = actor.Location
        where = f"actor {actor} at ({loc.X:.0f},{loc.Y:.0f},{loc.Z:.0f})"
        if mode == "ui":
            actor.PlayUIAkEvent(Event=event)
            _log(f"doppelsound[ui]: PlayUIAkEvent {event.Name} on {where}")
        elif mode == "world":
            mgr = unrealsdk.find_class("WorldSoundManager").ClassDefaultObject
            info = mgr.StaticPlayWorldAkEvent(InSoundCue=event, SoundLocation=loc)
            _log(f"doppelsound[world]: StaticPlayWorldAkEvent {event.Name} at {where} -> {info}")
        elif mode == "client":
            pc.ClientPlayAkEvent(Event=event, Location=loc)
            _log(f"doppelsound[client]: pc.ClientPlayAkEvent {event.Name} at {where}")
        elif mode == "nr":
            actor.PlayAkEvent(InSoundCue=event, bNotReplicated=True)
            _log(f"doppelsound[nr]: PlayAkEvent(bNotReplicated) {event.Name} on {where}")
        else:
            info = actor.PostAkEvent(InAkEvent=event, bStopWhenOwnerDestroyed=True)
            comp = None
            try:
                comp = info.SourceComponent
            except Exception:
                pass
            detail = ""
            if comp is not None:
                try:
                    cl = comp.Location if hasattr(comp, "Location") else None
                    tr = comp.Translation
                    detail = (f" emitter {comp.Name}: Translation=({tr.X:.0f},{tr.Y:.0f},{tr.Z:.0f}) Owner={comp.Owner} "
                              f"attached={getattr(comp, 'bAttached', '?')} active={getattr(comp, 'bIsActive', '?')} occlusion={getattr(comp, 'Occlusion', '?')}")
                except Exception as e:  # noqa: BLE001
                    detail = f" emitter probe failed {e!r}"
            _log(f"doppelsound[pawn]: PostAkEvent {event.Name} on {where} -> {info}{detail}")
    except Exception as e:  # noqa: BLE001
        _log(f"doppelsound: play failed {e!r}")


def _doppelsound_command(line: str, cmd_len: int) -> None:
    """`doppelsound <name> [delay s=5] [ui]` -- waits so the console can be closed first; 3D PostAkEvent on the pawn (the path the clones use), `ui` for the 2D path."""
    _stamp("doppelsound", line)
    parts = line[cmd_len:].split()
    events = []
    try:
        events = [e for e in unrealsdk.find_all("AkEvent") if "Default__" not in e._path_name()]
    except Exception as e:  # noqa: BLE001
        _log(f"doppelsound: find_all failed {e!r}")
    if not parts or parts[0] == "list":
        jack = sorted(e._path_name() for e in events if e._path_name().startswith("Ake_Quince"))
        _log(f"doppelsound: {len(events)} AkEvents loaded, {len(jack)} from Quince:")
        for path in jack:
            _log("   " + path)
        _log("usage: doppelsound <path | object name> [delay seconds=5] [pawn|clone|ui|world|client|nr]")
        return
    arg = parts[0]
    delay = 5.0
    mode = "nr"      # the path that is audible on the local player's pawn
    for extra in parts[1:]:
        if extra.lower() in ("ui", "clone", "pawn", "3d", "world", "client", "nr"):
            mode = {"3d": "pawn"}.get(extra.lower(), extra.lower())
        else:
            try:
                delay = float(extra)
            except ValueError:
                pass

    def find():
        return [e for e in events if e._path_name() == arg or e.Name == arg or e._path_name().endswith("." + arg)]

    match = find()
    if not match and "." in arg:
        try:
            direct = unrealsdk.find_object("AkEvent", arg)     # base-game events (imports) by full path
            if direct is not None:
                match = [direct]
        except Exception:
            pass
    if not match:
        # the streaming package's AkEvents are collected while nothing references them (before the first cast)
        try:
            dlcbundle.load_package("GD_Doppelganger_Streaming")
            events = [e for e in unrealsdk.find_all("AkEvent") if "Default__" not in e._path_name()]
            match = find()
            _log(f"doppelsound: reloaded the streaming package ({len(events)} AkEvents now)")
        except Exception as e:  # noqa: BLE001
            _log(f"doppelsound: reload failed {e!r}")
    if not match:
        _log(f"doppelsound: no loaded AkEvent matches {arg!r}")
        return
    jackbanks.ensure(match[0])
    _sound_pending.update({"at": _time.monotonic() + delay, "event": match[0], "mode": mode})
    if not _sound_pending["hooked"]:
        unrealsdk.hooks.add_hook("WillowGame.WillowPlayerController:PlayerTick", unrealsdk.hooks.Type.POST, "doppelsound_fire", _doppelsound_fire)
        _sound_pending["hooked"] = True
    _log(f"doppelsound: {match[0]._path_name()} in {delay:.0f}s ({mode}) -- close the console now")


add_command("doppelsound", _doppelsound_command)


# ---------------------------------------------------------------- doppelbanks
# `doppelbanks`: which Wwise banks the engine has objects for (it creates AkBank
# objects for banks it loads), the DLC expansion definitions' string fields
# (where a bank name might be configured), and how the loaded streaming
# packages are named -- to settle which bank name BL2 asks for with our file.
# `doppelbanks play` additionally test-plays a Tulip Deathtrap event and a Jack
# event back to back (Deathtrap audible + Jack silent = merge problem; both
# silent = the bank is not loaded at all).
def _doppelbanks_command(line: str, cmd_len: int) -> None:
    _stamp("doppelbanks", line)
    try:
        banks = [b for b in unrealsdk.find_all("AkBank") if "Default__" not in b._path_name()]
        _log(f"doppelbanks: {len(banks)} AkBank object(s)")
        for b in banks:
            info = {}
            for field in ("ShortID", "ShortId", "AutoLoad", "NumAsyncLoaders", "GenerateDefinition"):
                try:
                    info[field] = getattr(b, field)
                except Exception:
                    pass
            _log(f"   {b._path_name()} {info}")
    except Exception as e:  # noqa: BLE001
        _log(f"doppelbanks: AkBank scan failed {e!r}")
    for cls in ("DownloadableExpansionDefinition", "DownloadableItemSetDefinition"):
        try:
            for d in unrealsdk.find_all(cls):
                if "Default__" in d._path_name():
                    continue
                vals = {}
                for field in ("AlwaysLoadedMapSoundBankName", "PackageName", "DLCName", "ContentName", "StreamingPackageName"):
                    try:
                        vals[field] = getattr(d, field)
                    except Exception:
                        pass
                _log(f"   {cls} {d._path_name()} {vals}")
        except Exception as e:  # noqa: BLE001
            _log(f"doppelbanks: {cls} scan failed {e!r}")
    try:
        pkgs = sorted({o._path_name() for o in unrealsdk.find_all("Package") if "Streaming" in o._path_name() or "Tulip" in o._path_name() or "Doppel" in o._path_name()})
        _log(f"   packages: {pkgs[:30]}")
    except Exception as e:  # noqa: BLE001
        _log(f"doppelbanks: package scan failed {e!r}")
    try:
        mgr = [m for m in unrealsdk.find_all("WillowDownloadableContentManager") if "Default__" not in m._path_name()]
        for m in mgr:
            for field in ("LoadedAudioPackageToId", "AudioPackageFilePathmap"):
                try:
                    _log(f"   {m._path_name()}.{field} = {getattr(m, field)}")
                except Exception as e:  # noqa: BLE001
                    _log(f"   {m._path_name()}.{field}: unreadable ({e!r})")
    except Exception as e:  # noqa: BLE001
        _log(f"doppelbanks: DLC manager scan failed {e!r}")
    if line[cmd_len:].strip() == "play":
        try:
            pc = [c for c in unrealsdk.find_all("WillowPlayerController") if "Default__" not in c._path_name()][0]
            pawn = pc.Pawn
            for name in ("Ak_Play_DLC_Tulip_Deahtrap_VO_Pain", "Ak_Play_Dlc_Quince_FX_Jack_Digi_Start"):
                ev = [e for e in unrealsdk.find_all("AkEvent") if e.Name == name]
                if not ev:
                    _log(f"   {name}: no AkEvent object loaded")
                    continue
                pawn.PlayUIAkEvent(Event=ev[0])
                _log(f"   played (UI/2D) {ev[0]._path_name()}")
        except Exception as e:  # noqa: BLE001
            _log(f"doppelbanks: play failed {e!r}")


add_command("doppelbanks", _doppelbanks_command)


# ---------------------------------------------------------------- doppeldialogwatch
# `doppeldialogwatch [off]`: log every GearboxDialogComponent.TriggerEvent (who,
# which tag) -- shows which dialog events actually fire on summon / melee / hits.
_DIALOG_HOOKS = (
    # explicit triggers from the SDK (ours)
    ("GearboxFramework.GearboxDialogComponent:TriggerEvent", "trigger"),
    # behaviour graphs (melee anims, skills, AI) -- the native TriggerEvent they call never shows, this script wrapper does
    ("GearboxFramework.Behavior_TriggerDialogEvent:ApplyBehaviorToContext", "behavior"),
    # every line that actually starts, with the talker
    ("WillowGame.WillowDialogAct_Talk:TalkStarted", "talk"),
)


def _dialog_watch_hook(obj, args, ret, func):
    try:
        fname = str(func).split(".")[-1].split(" ")[0]
        if "TriggerEvent" in str(func):
            tag = args.EventTag
            _log(f"dialog trigger: {obj.Owner} <- {tag._path_name() if tag is not None else None}")
        elif "ApplyBehaviorToContext" in str(func):
            tag = obj.EventTag
            grp = obj.Group
            ctx = None
            try:
                ctx = args.ContextObject
            except Exception:
                pass
            _log(f"dialog behavior: {obj._path_name()} tag={tag._path_name() if tag is not None else None} group={grp._path_name() if grp is not None else None} context={ctx}")
        else:
            talker = args.InTalker
            events = []
            try:
                for td in obj.TalkData:
                    ev = td.TalkAkEvent
                    events.append(f"{td.NameTag.Name if td.NameTag is not None else None}:{ev.Name if ev is not None else None}")
            except Exception:
                pass
            _log(f"dialog talk: {obj._path_name()} talker={talker} lines={events}")
    except Exception as e:  # noqa: BLE001
        _log(f"dialog: (unreadable {e!r})")


def _doppeldialogwatch_command(line: str, cmd_len: int) -> None:
    _stamp("doppeldialogwatch", line)
    if line[cmd_len:].strip().lower() == "off":
        for fn, _ in _DIALOG_HOOKS:
            try:
                unrealsdk.hooks.remove_hook(fn, unrealsdk.hooks.Type.PRE, "doppeldialogwatch")
            except Exception:
                pass
        _log("doppeldialogwatch: off")
        return
    for fn, _ in _DIALOG_HOOKS:
        try:
            unrealsdk.hooks.add_hook(fn, unrealsdk.hooks.Type.PRE, "doppeldialogwatch", _dialog_watch_hook)
        except Exception as e:  # noqa: BLE001
            _log(f"doppeldialogwatch: hook {fn} failed {e!r}")
    _log("doppeldialogwatch: logging dialog triggers, behaviour nodes and started lines (doppeldialogwatch off to stop)")


add_command("doppeldialogwatch", _doppeldialogwatch_command)
