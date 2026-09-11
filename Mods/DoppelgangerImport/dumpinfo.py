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
            unrealsdk.load_package("GD_Tulip_Mechromancer")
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






add_command("doppelnameid", _doppelnameid_command)
add_command("doppelclone", _doppelclone_command)
add_command("doppelrefcheck", _doppelrefcheck_command)
add_command("doppeltree", _doppeltree_command)
add_command("doppelclass", _doppelclass_command)
add_command("doppelfind", _doppelfind_command)
add_command("doppelspawn", _doppelspawn_command)
