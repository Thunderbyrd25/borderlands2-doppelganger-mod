"""
Digi-Jack lifecycle, built directly on ScorpioActionSkill's own native spawn
machinery (read from decompiled source via UE-Explorer -- see README).

Key discovery: DeployScorpio() is a generic "fill whichever turret slot is
empty" function, not a "spawn the first/second turret" function:

    simulated function DeployScorpio()
    {
        if (((ScorpioSpawnedActor == none) || GeminiSpawnedActor == none)
            && ActiveProjectile == none)
        {
            ...
        }
    }

In vanilla, the second slot is only ever filled because
StartActionSkillActiveAbility() checks the Gemini skill's grade before
calling DeployScorpio() again. That check lives outside DeployScorpio()
itself -- so we skip it entirely and just call skill.DeployScorpio() directly
from Python whenever a slot is open. Same call handles both "spawn the 2nd
clone at activation" and "respawn a replacement after a death", uniformly,
on a timer.

On death, NotifySkillActorDied() clears the dead clone's slot
(RemoveInstanceData), reopening it for DeployScorpio(). It also
auto-deactivates the whole action skill if BOTH slots are empty at once --
so our own decay/leash logic must never empty both slots in the same tick.
"""

import math
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Block
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

TICK_INTERVAL = 0.5  # seconds between lifecycle checks

# DeployScorpio() only kicks off a throw special-move animation -- the actual
# spawn resolves asynchronously, natively, sometime after. Calling it again
# before that resolves interrupts/restarts the throw animation instead of
# letting it finish (confirmed in-game: player got stuck perpetually
# replaying the throw). A flat cooldown alone forces a choice between "safe"
# and "fast": a 5.0s floor avoided the stuck-throw bug but visibly delayed the
# 2nd clone's initial spawn well past the first; 2.0s was closer but still a
# guess with no relation to how long a throw actually takes.
#
# Confirmed in-game that skill.ActiveProjectile genuinely reflects "a throw is
# currently in flight" (it briefly showed a real WillowProjectile reference,
# then cleared back to None right as the slot filled) -- so retry logic below
# reacts to that clearing directly instead of a flat guessed wait, only using
# this as a minimum safety floor in case retrying the instant it clears is
# still too soon.
MIN_DEPLOY_RETRY_GRACE = 1.0  # seconds

# Per the spec: "verify in-game, do not hardcode blindly." Placeholders.
# GetHealth()/GetMaxHealth() return values on a wildly larger scale than a
# normal HP number (confirmed in-game: ~6.9 million on a level 31 character),
# so decay is expressed as a fraction of max health per second rather than a
# flat absolute amount -- keeps it meaningful regardless of that scale.
HP_DECAY_PERCENT_PER_SEC = 0.10  # placeholder: full health drains in ~10s
LEASH_DISTANCE = 2500.0  # Unreal units

# DeployScorpio()'s native spawn is confirmed gated behind ThrowScorpioSMD
# (the throw special move) actually completing -- nulling it broke spawning
# entirely (see README). Rather than eliminate the throw, speed it up so much
# it's effectively invisible: original PlayRate is 0.65 on both the special
# move and its nested FirstPersonSM. This is a plain property write on
# objects already safely read/used all night, applied only around our own
# refill calls (never the natural first-activation cast, which the user
# wants left alone -- it'll get reskinned to Doppelganger's real cast
# animation later). Placeholder multiplier, needs in-game tuning like
# everything else in this section.
REFILL_THROW_PLAY_RATE = 25.0

_active = False
_pc: UObject | None = None
_action_skill: UObject | None = None
_accum = 0.0
_time_since_deploy_attempt = 0.0

# Cached once from any clone that happens to have a real Mesh component
# (native-spawned, or an earlier custom spawn that got lucky via the
# now-abandoned live-actor-template approach). Used as a *component-level*
# construct_object() template, never as Spawn()'s whole-actor ActorTemplate --
# that was confirmed to kill the live actor used as the template (see
# README), which a raw component object should not be subject to.
_cached_mesh_component: UObject | None = None

# Cached once from any clone with a real (non-tiny) max health -- confirmed
# in-game that a freshly Spawn()'d pawn's default health (~100) is wildly
# smaller than a native-spawned turret's scaled value (millions, presumably
# computed from player level/game stage by native code we never call). Used
# to bring custom spawns up to the same scale so they don't get one-shot by
# any real damage instantly.
_cached_max_health: float | None = None

# Cached once from a live clone's HealthPool.PoolManager. Confirmed in-game
# that SetHealthResourcePoolDefinition() raises "Object is not instance of
# ResourcePoolManager" when passed a HealthPoolDefinition -- it wants the
# manager itself, not (only) the definition.
_cached_pool_manager: UObject | None = None

# NOTE: templates (built by _get_mesh_template()) are no longer cached in a
# module-level global -- a fresh throwaway DeployableTurretActor is built via
# construct_object() for every single spawn now (see that function's
# docstring for why a shared/reused one was ruled out). Never Spawn()'d into
# the world -- never possessed, ticked, or registered with the level. Two
# things were confirmed unsafe with earlier approaches: using a LIVE pawn as
# ActorTemplate kills it as a side effect, and attaching a component to an
# already-spawned pawn hard crashes the engine -- building everything on a
# never-spawned template object, the same way the class default object is
# already safely used as a template, sidesteps both since nothing here is
# ever "live".

# --- TEMPORARY diagnostics, remove once the lifecycle is confirmed working ---
_DEBUG = True
_heartbeat_accum = 0.0
_started_call_count = 0
_dumped_reference_turret = False
_dumped_health_pool = False
# -------------------------------------------------------------------------


def _distance(a: WrappedStruct, b: WrappedStruct) -> float:
    return math.sqrt((a.X - b.X) ** 2 + (a.Y - b.Y) ** 2 + (a.Z - b.Z) ** 2)


@hook("WillowGame.ActionSkill:OnActionSkillStarted")
def _on_started(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    global _active, _pc, _action_skill, _started_call_count, _time_since_deploy_attempt
    was_active = _active
    _active = True
    # obj.MyWillowPC reads back None here -- likely only gets populated inside
    # super.OnActionSkillStarted()'s own native body, which hasn't run yet at
    # PRE-hook time. The controller is already handed to us directly as a
    # function argument though (see decompiled signature in the module
    # docstring), so use that instead.
    _pc = args.TheController
    _action_skill = obj
    # Start at 0 (not "ready") so our own retry logic waits at least
    # MIN_DEPLOY_RETRY_GRACE before its first attempt, giving the native
    # activation's own automatic first deploy time to resolve undisturbed.
    _time_since_deploy_attempt = 0.0

    # Spec says 40s duration; measured in-game at ~24s. First attempt (guessing
    # ActionSkillDuration/SkillDuration/Duration) came back completely empty --
    # dir() found no "duration"-containing name on this object at all, so the
    # real value must live elsewhere (SkillDefinition grade data, a
    # differently-named field, or computed rather than stored). Broaden the
    # keyword search rather than guess more names blind.
    if _DEBUG:
        for keyword in ("duration", "time", "active", "cooldown"):
            matches = [name for name in dir(obj) if keyword in name.lower()]
            unrealsdk.logging.info(f"[DoppelgangerImport] dir() names containing '{keyword}': {matches}")
    # NOTE: no longer resetting _accum here -- if this handler fires
    # repeatedly (suspected, see _started_call_count below) that reset was
    # clobbering the tick accumulator far more often than every 0.5s, which
    # would fully explain why _tick_lifecycle() never ran.
    if _DEBUG:
        _started_call_count += 1
        unrealsdk.logging.info(
            f"[DoppelgangerImport] OnActionSkillStarted call #{_started_call_count} "
            f"(was_active={was_active}, skill={obj}, class={obj.Class.Name})"
        )


@hook("WillowGame.ActionSkill:OnActionSkillEnded")
def _on_ended(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    global _active, _action_skill
    _active = False
    _action_skill = None


@hook("WillowGame.ScorpioActionSkill:NotifySkillActorDied")
def _on_skill_actor_died(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> type[Block]:
    """
    Fully replaces the native NotifySkillActorDied() rather than letting it
    run. The real one clears the dead clone's slot (RemoveInstanceData) *and*
    auto-deactivates the whole action skill if both slots end up empty at
    once -- confirmed in-game this fires even when both clones are killed by
    real enemy combat damage simultaneously, a path our own per-tick
    decay/leash guard (in _tick_lifecycle) has no visibility into, since it's
    entirely native/game-driven rather than something we triggered ourselves.

    Always clear the correct slot ourselves and always block the native
    function, so its auto-deactivate check can never run for any reason --
    per spec the skill should only ever end from its own duration/cooldown or
    the player releasing it early, never from clone deaths.
    """
    dead = args.SkillActor
    if dead == obj.GeminiSpawnedActor:
        obj.RemoveInstanceData("Gemini")
    elif dead == obj.ScorpioSpawnedActor:
        obj.RemoveInstanceData("Scorpio")
    if _DEBUG:
        unrealsdk.logging.info(f"[DoppelgangerImport] intercepted NotifySkillActorDied for {dead} -- blocked auto-deactivate")

    # UnPossess()/Destroy() here caused a 4th hard crash (see README) -- this
    # hook fires from *inside* the native TakeDamage -> Die() ->
    # NotifySkillActorDied call chain for real combat kills, and destroying
    # the actor there almost certainly pulls it out from under still-
    # executing native code further up that same call stack.
    #
    # Much lower-risk alternative: don't touch the actor's lifecycle at all,
    # just stop it from rendering. bHidden is a plain rendering-visibility
    # flag on every UE3 Actor -- a property write, not a function call that
    # could interfere with in-progress native processing.
    try:
        dead.bHidden = True
    except Exception:
        unrealsdk.logging.error(f"[DoppelgangerImport] setting bHidden failed:\n{traceback.format_exc()}")

    return Block


@hook("WillowGame.WillowPlayerController:PlayerTick")
def _on_tick(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    global _accum, _heartbeat_accum, _active, _pc, _action_skill
    global _cached_mesh_component, _cached_max_health, _cached_pool_manager
    global _dumped_reference_turret, _dumped_health_pool

    # Confirmed via an actual crash dump: this hook keeps firing even at the
    # main menu (a frontend/menu WillowPlayerController also ticks), and if
    # the action skill was still active when the player quit to menu (no
    # OnActionSkillEnded ever fires for that), _pc/_action_skill and the
    # cached mesh/pool-manager globals stayed pointing at objects from the
    # now-torn-down level. Touching those stale references crashed the
    # engine natively -- not something Python's own exception handling can
    # catch, since it's a native use-after-free, not a Python exception.
    #
    # obj is always fresh/valid for the current call (provided by the hook
    # system itself, never something we cached) -- use it, not anything we
    # stored earlier, to detect "not really in gameplay right now" and clear
    # all stale state before it can be touched by anything below.
    if obj.Pawn is None:
        if _active or _pc is not None or _action_skill is not None:
            if _DEBUG:
                unrealsdk.logging.info(
                    "[DoppelgangerImport] obj.Pawn is None (not in real gameplay, e.g. main menu) "
                    "-- resetting all tracked/cached state"
                )
            _active = False
            _pc = None
            _action_skill = None
            _cached_mesh_component = None
            _cached_max_health = None
            _cached_pool_manager = None
            _dumped_reference_turret = False
            _dumped_health_pool = False
        return

    if _DEBUG:
        # Proves PlayerTick is actually firing at all, independent of _active.
        _heartbeat_accum += args.DeltaTime
        if _heartbeat_accum >= 3.0:
            _heartbeat_accum = 0.0
            unrealsdk.logging.info(
                f"[DoppelgangerImport] heartbeat: PlayerTick firing, _active={_active}, "
                f"DeltaTime={args.DeltaTime}, _accum={_accum}, _pc={_pc}, _action_skill={_action_skill}"
            )

    if not _active or _pc is None:
        return
    # Note: deliberately not checking `obj == _pc` here -- that comparison came
    # back False even for what should be the same WillowPlayerController (see
    # README), so it was gating out every tick. Singleplayer only has one real
    # ticking player controller anyway, so this isn't needed.
    _accum += args.DeltaTime
    if _accum < TICK_INTERVAL:
        return
    _accum = 0.0
    try:
        _tick_lifecycle()
    except Exception:
        # Hook callback exceptions appear to be swallowed silently by the
        # dispatcher with no console output -- surface them explicitly.
        unrealsdk.logging.error(f"[DoppelgangerImport] _tick_lifecycle() crashed:\n{traceback.format_exc()}")


def _deploy_scorpio_fast(skill: UObject) -> None:
    """
    Calls skill.DeployScorpio() with ThrowScorpioSMD's PlayRate (and its
    nested FirstPersonSM's PlayRate) temporarily boosted, so the throw
    animation plays too fast to see -- rather than eliminating it (confirmed
    unsafe: nulling ThrowScorpioSMD outright breaks the native spawn, which
    is gated behind that special move actually completing). Restores the
    original rates immediately after the call: the already-started playback
    keeps whatever rate it was given when Play() was invoked, so this
    shouldn't affect playback already in flight, only what a *later*
    natural activation (a fresh action skill press) would see.

    Deliberately only used for our own refill calls, never for the very
    first clone at activation -- that one should stay a normal-speed cast
    animation (to be reskinned to Doppelganger's real animation later).
    """
    smd = skill.ThrowScorpioSMD
    if smd is None:
        skill.DeployScorpio()
        return

    first_person = None
    try:
        first_person = smd.FirstPersonSM
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.info(f"[DoppelgangerImport] reading ThrowScorpioSMD.FirstPersonSM failed: {e!r}")

    original_rate = smd.PlayRate
    original_first_person_rate = first_person.PlayRate if first_person is not None else None

    try:
        smd.PlayRate = REFILL_THROW_PLAY_RATE
        if first_person is not None:
            first_person.PlayRate = REFILL_THROW_PLAY_RATE
        if _DEBUG:
            unrealsdk.logging.info(
                f"[DoppelgangerImport] boosted throw PlayRate to {REFILL_THROW_PLAY_RATE} for refill "
                f"(was {original_rate}/{original_first_person_rate})"
            )
        skill.DeployScorpio()
    except Exception:
        unrealsdk.logging.error(f"[DoppelgangerImport] DeployScorpio() with boosted PlayRate failed:\n{traceback.format_exc()}")
    finally:
        smd.PlayRate = original_rate
        if first_person is not None:
            first_person.PlayRate = original_first_person_rate


def _tracked_clones() -> list[UObject]:
    skill = _action_skill
    if skill is None:
        return []
    return [c for c in (skill.ScorpioSpawnedActor, skill.GeminiSpawnedActor) if c is not None]


def _dump_reference_turret(turret: UObject) -> None:
    """
    One-time diagnostic: capture everything needed to replicate a
    natively-spawned turret's setup (controller class, AI/mesh template,
    transform) via unrealsdk.construct_object()/Spawn() instead, so the
    throw-box animation can be removed entirely rather than just sped up.
    Each piece wrapped individually so one failure doesn't lose the rest.
    """
    unrealsdk.logging.info(f"[DoppelgangerImport] === reference turret dump: {turret} ===")
    for label, getter in (
        ("Controller", lambda: turret.Controller),
        ("Controller.Class", lambda: turret.Controller.Class),
        ("AIClass", lambda: turret.AIClass),
        ("Mesh", lambda: turret.Mesh),
        ("Location", lambda: turret.Location),
        ("Rotation", lambda: turret.Rotation),
        ("PlayerMasterPRI", lambda: turret.PlayerMasterPRI),
        ("Class.ClassDefaultObject.AIClass", lambda: turret.Class.ClassDefaultObject.AIClass),
    ):
        try:
            unrealsdk.logging.info(f"[DoppelgangerImport]   {label} = {getter()}")
        except Exception as e:  # noqa: BLE001 -- diagnostic only, want to see all of them
            unrealsdk.logging.info(f"[DoppelgangerImport]   {label} -- failed: {e!r}")

    try:
        possess_related = [name for name in dir(turret.Controller) if any(kw in name.lower() for kw in ("possess", "spawn"))]
        unrealsdk.logging.info(f"[DoppelgangerImport]   Controller dir() names containing possess/spawn: {possess_related}")
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.info(f"[DoppelgangerImport]   Controller dir() failed: {e!r}")

    try:
        spawn_related = [name for name in dir(turret) if "spawn" in name.lower()]
        unrealsdk.logging.info(f"[DoppelgangerImport]   Pawn dir() names containing 'spawn': {spawn_related}")
    except Exception as e:  # noqa: BLE001
        unrealsdk.logging.info(f"[DoppelgangerImport]   Pawn dir() failed: {e!r}")
    unrealsdk.logging.info("[DoppelgangerImport] === end reference turret dump ===")


def _cache_reference_values_if_needed(skill: UObject) -> None:
    """
    Grabs a real SkeletalMeshComponent reference and a real (non-default)
    max health value from any currently-live clone, once each -- caching the
    component object itself (not just the SkeletalMesh asset), since a bare
    CDO-templated Spawn() produces no Mesh component at all to assign an
    asset onto in the first place; caching max health since a freshly
    Spawn()'d pawn's default (~100) is wildly smaller than a native-spawned
    turret's scaled value (millions), confirmed in-game.
    """
    global _cached_mesh_component, _cached_max_health, _cached_pool_manager, _dumped_health_pool
    for c in (skill.ScorpioSpawnedActor, skill.GeminiSpawnedActor):
        if c is None:
            continue
        if _cached_mesh_component is None and c.Mesh is not None:
            _cached_mesh_component = c.Mesh
            unrealsdk.logging.info(f"[DoppelgangerImport] cached reference mesh component: {_cached_mesh_component}")
        if _cached_pool_manager is None:
            try:
                manager = c.HealthPool.PoolManager
                if manager is not None:
                    _cached_pool_manager = manager
                    unrealsdk.logging.info(f"[DoppelgangerImport] cached reference pool manager: {_cached_pool_manager}")
            except Exception as e:  # noqa: BLE001
                unrealsdk.logging.info(f"[DoppelgangerImport] reading HealthPool.PoolManager failed: {e!r}")
        if _cached_max_health is None:
            max_health = c.GetMaxHealth()
            if max_health > 1000:  # arbitrary threshold well above any Spawn() default, well below native scale
                _cached_max_health = max_health
                unrealsdk.logging.info(f"[DoppelgangerImport] cached reference max health: {_cached_max_health}")
        if _DEBUG and not _dumped_health_pool:
            # Investigating Bug 12/13: spawning a new instance of this class
            # appears to zero another live instance's health, confirmed to
            # happen inside Spawn() itself (before any of our own setup calls
            # run), regardless of what ActorTemplate is used. HealthPool /
            # SetHealthResourcePoolDefinition (from the earlier dir() dump)
            # suggest health might be tracked via a shared pool *definition*
            # rather than a purely per-instance value -- dumping it once to
            # see what kind of object it actually is.
            _dumped_health_pool = True
            try:
                pool = c.HealthPool
                unrealsdk.logging.info(f"[DoppelgangerImport] reference HealthPool = {pool!r} (type={type(pool)})")
            except Exception as e:  # noqa: BLE001
                unrealsdk.logging.info(f"[DoppelgangerImport] reading HealthPool failed: {e!r}")
                pool = None

            # Look for a proper "give me my own slot" registration function --
            # rather than guess SetHealthResourcePoolDefinition()'s argument
            # blind, check what the manager itself (referenced from the live
            # pool) and the AIClassDefinition expose.
            try:
                manager = pool.PoolManager if pool is not None else None
                candidates = [name for name in dir(manager) if any(kw in name.lower() for kw in ("register", "claim", "allocate", "add", "create", "new"))]
                unrealsdk.logging.info(f"[DoppelgangerImport] ResourcePoolManager ({manager}) dir() names containing register/claim/allocate/add/create/new: {candidates}")
            except Exception as e:  # noqa: BLE001
                unrealsdk.logging.info(f"[DoppelgangerImport] ResourcePoolManager dir() failed: {e!r}")

            try:
                ai_class = c.AIClass
                health_related = [name for name in dir(ai_class) if "health" in name.lower()]
                unrealsdk.logging.info(f"[DoppelgangerImport] AIClass ({ai_class}) dir() names containing 'health': {health_related}")
            except Exception as e:  # noqa: BLE001
                unrealsdk.logging.info(f"[DoppelgangerImport] AIClass dir() failed: {e!r}")


def _get_mesh_template(turret_class: UObject, player: UObject) -> UObject | None:
    """
    Builds a fresh throwaway DeployableTurretActor via construct_object() for
    every spawn. Never Spawn()'d, so never possessed/ticked/registered with
    the level -- purely to carry a real Mesh component for use as a real
    Spawn() call's ActorTemplate.

    Deliberately mesh-only, nothing else: calling
    SetHealthResourcePoolDefinition() on a template built this way hard
    crashed the engine (see README) -- that function likely assumes actor
    initialization state a construct_object()-only instance never receives.
    Simple property assignment (like .Mesh here) stayed safe; calling native
    functions that do real internal work did not. All further pawn setup
    (AIClass, health, controller, allegiance) happens on the LIVE pawn after
    Spawn(), never here.
    """
    if _cached_mesh_component is None:
        return None

    try:
        holder = unrealsdk.construct_object(turret_class, player, "DigiJackMeshTemplate", 0, turret_class.ClassDefaultObject)
        new_mesh = unrealsdk.construct_object("SkeletalMeshComponent", holder, "Mesh", 0, _cached_mesh_component)
        holder.Mesh = new_mesh
        unrealsdk.logging.info(f"[DoppelgangerImport] built mesh template holder: {holder} (Mesh={holder.Mesh})")
        return holder
    except Exception:
        unrealsdk.logging.error(f"[DoppelgangerImport] building mesh template failed:\n{traceback.format_exc()}")
        return None


def _spawn_clone(skill: UObject, slot: str) -> UObject | None:
    """
    Custom spawn path for the 2nd clone and all respawns thereafter -- no
    throw animation, no thrown box, just appears near the player. Built from
    a one-time reference dump of a natively-spawned turret (see README):
    Spawn() the pawn directly, explicitly assign AIClass (confirmed NOT a
    class default -- None on the CDO, must be set per-instance to match what
    the native path uses), SpawnDefaultController() to create and possess an
    AI controller the same way native spawns do, then
    PlayerMasterPRI/bHideInfoOnHud/PawnAllegiance to mark it friendly --
    replicating SetInstanceData's 'Scorpio'/'Gemini' case.

    The very first clone at activation still goes through the native
    DeployScorpio() throw (triggered automatically inside
    OnActionSkillStarted, before this code ever runs) -- only refills go
    through this, so a known-working spawn path stays available if this
    doesn't pan out.
    """
    if _pc is None or _pc.Pawn is None:
        return None

    player = _pc.Pawn
    turret_class = unrealsdk.find_class("DeployableTurretActor")

    # player.Location is the *center* of the player's collision capsule, not
    # their feet -- spawning at that exact Z put the clone floating roughly
    # chest-height off the ground (confirmed in-game). Approximate the ground
    # by subtracting the capsule's half-height, when readable.
    try:
        ground_z = player.Location.Z - player.CylinderComponent.CollisionHeight
    except AttributeError:
        ground_z = player.Location.Z - 44.0  # rough fallback guess, untested

    side = 1.0 if slot == "Scorpio" else -1.0
    spawn_loc = unrealsdk.make_struct(
        "Vector",
        X=player.Location.X + 150.0,
        Y=player.Location.Y + 150.0 * side,
        Z=ground_z,
    )

    # IMPORTANT: never pass a live (Spawn()'d) actor as Spawn()'s
    # ActorTemplate -- confirmed in-game this kills/zeroes the health of
    # whichever actor is used as the template, as a side effect. And never
    # attach a component to an already-spawned pawn after the fact -- that
    # hard-crashed the engine. Instead, use a throwaway, never-Spawn()'d
    # holder object (built via construct_object() only) that already carries
    # a real Mesh -- falls back to the plain class default object (no mesh)
    # if the holder couldn't be built for any reason.
    template = _get_mesh_template(turret_class, player) or turret_class.ClassDefaultObject

    try:
        new_pawn = player.Spawn(turret_class, None, "None", spawn_loc, player.Rotation, template, False)
    except Exception:
        unrealsdk.logging.error(f"[DoppelgangerImport] Spawn() failed:\n{traceback.format_exc()}")
        return None
    if new_pawn is None:
        unrealsdk.logging.info("[DoppelgangerImport] Spawn() returned None")
        return None
    unrealsdk.logging.info(f"[DoppelgangerImport] Spawn() succeeded: {new_pawn} (Mesh={new_pawn.Mesh})")

    # Diagnostic only: track the OTHER slot's health across each step below,
    # to pin down exactly which call is responsible for the cross-actor
    # health corruption confirmed in-game (the other live clone's health went
    # to 0 sometime during a refill, without us ever touching it directly).
    other_actor = skill.GeminiSpawnedActor if slot == "Scorpio" else skill.ScorpioSpawnedActor

    def _log_other_hp(checkpoint: str) -> None:
        if _DEBUG and other_actor is not None:
            try:
                unrealsdk.logging.info(f"[DoppelgangerImport]   [checkpoint: {checkpoint}] other slot ({other_actor}) hp={other_actor.GetHealth()}")
            except Exception as e:  # noqa: BLE001
                unrealsdk.logging.info(f"[DoppelgangerImport]   [checkpoint: {checkpoint}] other slot hp read failed: {e!r}")

    _log_other_hp("before any setup calls")

    # New lead: HealthPool dump showed health is tracked via a level-wide
    # ResourcePoolManager handing out indexed pool slots (PoolIndexInManager),
    # not a per-pawn value -- a raw Spawn()'d pawn that never registers for
    # its own slot may default to (or collide with) slot 0, explaining why
    # setting this pawn's health affects another live one. PostSpawn() is a
    # named candidate from both tonight's dir() dump and the Possess()
    # Full rewrite of the setup sequence to match the documented native order
    # (WillowMind.Possess(), researched much earlier this project), rather
    # than isolated guesses -- our previous order was backwards (PostSpawn()
    # called FIRST, before AIClass was even set) and never called
    # UpdatePlayerMaster() or InitializeBehaviorProviders() at all:
    #     AIClass = MyWillowPawn.AIClass
    #     MyWillowPawn.UpdatePlayerMaster()
    #     super.Possess(...)
    #     MyWillowPawn.MyWillowMind = self
    #     InitializeCharacterClass()
    #     MyWillowPawn.InitializeBehaviorProviders()
    #     MyWillowPawn.PostSpawn()
    # Everything below runs on the LIVE pawn post-Spawn() (the safe location
    # -- matches PostSpawn()'s already-proven-safe precedent), never on a
    # never-spawned template (that's what caused the 2nd hard crash).

    try:
        new_pawn.AIClass = unrealsdk.find_object("AIClassDefinition", "GD_Scorpio.Character.CharClass_Scorpio")
    except Exception:
        unrealsdk.logging.error(f"[DoppelgangerImport] setting AIClass failed:\n{traceback.format_exc()}")
    _log_other_hp("after setting AIClass")

    # UpdatePlayerMaster() reads the pawn's own Owner to derive
    # PlayerMaster/PlayerMasterPRI (per this project's earlier research) --
    # set Owner first rather than assigning PlayerMasterPRI directly
    # ourselves, in case the direct assignment we were doing before skipped
    # some other side effect this native function performs.
    try:
        new_pawn.Owner = player
        new_pawn.UpdatePlayerMaster()
        unrealsdk.logging.info(f"[DoppelgangerImport] UpdatePlayerMaster() called without error (PlayerMasterPRI={new_pawn.PlayerMasterPRI})")
    except Exception:
        unrealsdk.logging.error(f"[DoppelgangerImport] UpdatePlayerMaster() failed:\n{traceback.format_exc()}")
    _log_other_hp("after UpdatePlayerMaster")

    try:
        new_pawn.SpawnDefaultController()
        unrealsdk.logging.info(f"[DoppelgangerImport] after SpawnDefaultController(): Controller={new_pawn.Controller}")
    except Exception:
        unrealsdk.logging.error(f"[DoppelgangerImport] SpawnDefaultController() failed:\n{traceback.format_exc()}")
    _log_other_hp("after SpawnDefaultController")

    # New: never called before. Named directly in the documented Possess()
    # sequence, right after controller-side InitializeCharacterClass().
    try:
        new_pawn.InitializeBehaviorProviders()
        unrealsdk.logging.info(f"[DoppelgangerImport] InitializeBehaviorProviders() called without error")
    except Exception:
        unrealsdk.logging.error(f"[DoppelgangerImport] InitializeBehaviorProviders() failed:\n{traceback.format_exc()}")
    _log_other_hp("after InitializeBehaviorProviders")

    # PostSpawn() moved here (was called FIRST before this rewrite) --
    # documented sequence has it LAST, after everything else above.
    try:
        new_pawn.PostSpawn()
        unrealsdk.logging.info(f"[DoppelgangerImport] PostSpawn() called without error")
    except Exception:
        unrealsdk.logging.error(f"[DoppelgangerImport] PostSpawn() failed:\n{traceback.format_exc()}")
    _log_other_hp("after PostSpawn")

    try:
        health_pool_def = new_pawn.AIClass.HealthPoolDefinition
        if _cached_pool_manager is not None:
            new_pawn.SetHealthResourcePoolDefinition(_cached_pool_manager, health_pool_def)
            unrealsdk.logging.info(
                f"[DoppelgangerImport] SetHealthResourcePoolDefinition({_cached_pool_manager}, {health_pool_def}) called without error"
            )
        elif _DEBUG:
            unrealsdk.logging.info("[DoppelgangerImport] no cached pool manager yet -- skipping SetHealthResourcePoolDefinition")
    except Exception:
        unrealsdk.logging.error(f"[DoppelgangerImport] SetHealthResourcePoolDefinition failed:\n{traceback.format_exc()}")
    _log_other_hp("after SetHealthResourcePoolDefinition")

    if _cached_max_health is not None:
        try:
            new_pawn.SetMaxHealth(_cached_max_health)
            new_pawn.SetHealth(_cached_max_health)
        except Exception:
            unrealsdk.logging.error(f"[DoppelgangerImport] setting max health failed:\n{traceback.format_exc()}")
    elif _DEBUG:
        unrealsdk.logging.info("[DoppelgangerImport] no cached max health yet -- clone will have Spawn() default health (~100)")
    _log_other_hp("after SetMaxHealth/SetHealth")

    try:
        new_pawn.bHideInfoOnHud = False
    except Exception:
        unrealsdk.logging.error(f"[DoppelgangerImport] bHideInfoOnHud failed:\n{traceback.format_exc()}")
    _log_other_hp("after bHideInfoOnHud")

    try:
        pawn_allegiance = unrealsdk.find_class("PawnAllegiance").ClassDefaultObject
        pawn_allegiance.SetParent(player, new_pawn)
    except Exception:
        unrealsdk.logging.error(f"[DoppelgangerImport] PawnAllegiance.SetParent failed:\n{traceback.format_exc()}")
    _log_other_hp("after PawnAllegiance.SetParent")

    if slot == "Scorpio":
        skill.ScorpioSpawnedActor = new_pawn
    else:
        skill.GeminiSpawnedActor = new_pawn

    if _DEBUG:
        # No health bar showing over custom-spawned clones despite
        # bHideInfoOnHud=False set above -- confirmed in-game. Native spawn
        # must register it somewhere else too; search for candidates.
        try:
            hud_related = [name for name in dir(new_pawn) if any(kw in name.lower() for kw in ("healthbar", "hud", "infoonhud"))]
            unrealsdk.logging.info(f"[DoppelgangerImport] dir() names containing healthbar/hud/infoonhud: {hud_related}")
        except Exception as e:  # noqa: BLE001
            unrealsdk.logging.info(f"[DoppelgangerImport] hud dir() search failed: {e!r}")

    unrealsdk.logging.info(f"[DoppelgangerImport] custom-spawned clone into {slot} slot: {new_pawn}")
    return new_pawn


def _tick_lifecycle() -> None:
    global _time_since_deploy_attempt
    skill = _action_skill
    if skill is None or _pc is None or _pc.Pawn is None:
        if _DEBUG:
            unrealsdk.logging.info(
                f"[DoppelgangerImport] tick skipped: skill={skill}, pc={_pc}, "
                f"pc.Pawn={_pc.Pawn if _pc is not None else 'N/A'}"
            )
        return

    if _DEBUG:
        scorpio_hp = skill.ScorpioSpawnedActor.GetHealth() if skill.ScorpioSpawnedActor else "N/A"
        gemini_hp = skill.GeminiSpawnedActor.GetHealth() if skill.GeminiSpawnedActor else "N/A"
        unrealsdk.logging.info(
            f"[DoppelgangerImport] tick: Scorpio={skill.ScorpioSpawnedActor} (hp={scorpio_hp}), "
            f"Gemini={skill.GeminiSpawnedActor} (hp={gemini_hp}), ActiveProjectile={skill.ActiveProjectile}"
        )

    global _dumped_reference_turret
    if _DEBUG and not _dumped_reference_turret:
        reference = skill.ScorpioSpawnedActor or skill.GeminiSpawnedActor
        if reference is not None:
            _dumped_reference_turret = True
            _dump_reference_turret(reference)

    _cache_reference_values_if_needed(skill)

    player_loc = _pc.Pawn.Location
    killed_one_this_tick = False
    # Snapshot which clone occupies the *other* slot, at the start of this
    # tick, for each currently-tracked clone. A clone is only safe to
    # actually finalize a death for if its other slot is currently filled --
    # otherwise (that slot already empty from an earlier death still waiting
    # on DeployScorpio() to refill it) killing this one too would empty both
    # slots at once, which triggers NotifySkillActorDied()'s auto-deactivate
    # of the whole action skill (confirmed in-game: skill ended early when
    # Gemini decayed out while Scorpio's slot was still empty mid-respawn).
    other_slot_occupant = {
        skill.ScorpioSpawnedActor: skill.GeminiSpawnedActor,
        skill.GeminiSpawnedActor: skill.ScorpioSpawnedActor,
    }
    other_slot_occupant.pop(None, None)

    for c in _tracked_clones():
        # DeployableTurretActor has no plain .Health property -- confirmed via
        # dir(c) in-game, health is managed through the attribute-based
        # Get/SetHealth() function pair instead (Gearbox's usual pattern for
        # anything whose health interacts with resistances/shields/etc.).
        health = c.GetHealth()

        if health <= 0:
            continue  # already dead, waiting on the game's own cleanup

        max_health = c.GetMaxHealth()
        new_health = max(0, health - max_health * HP_DECAY_PERCENT_PER_SEC * TICK_INTERVAL)
        decayed = new_health <= 0
        leashed = not decayed and _distance(player_loc, c.Location) > LEASH_DISTANCE

        if (decayed or leashed) and (killed_one_this_tick or other_slot_occupant.get(c) is None):
            # Unsafe to finalize this death right now -- either we already
            # killed the other one this tick, or its slot is already empty
            # from an earlier death still respawning. Hold at 1 HP instead of
            # letting it actually die; it'll get re-evaluated next tick once
            # the other slot has refilled.
            c.SetHealth(1)
            continue

        if decayed or leashed:
            unrealsdk.logging.info(
                f"[DoppelgangerImport] clone {'decayed' if decayed else 'leashed'} out: {c}"
            )
            c.SetHealth(0)
            # Corpse cleanup (UnPossess + Destroy) now happens centrally in
            # _on_skill_actor_died, which this call routes through -- covers
            # our own decay/leash kills and real combat kills uniformly, so
            # it isn't duplicated here anymore.
            skill.NotifySkillActorDied(c)
            killed_one_this_tick = True
        else:
            c.SetHealth(new_health)

    # Refills use the native DeployScorpio() path (custom Python-spawned
    # pawns were abandoned after three separate hard engine crashes -- see
    # README). New attempt: instead of eliminating the throw, temporarily
    # boost ThrowScorpioSMD's PlayRate so the animation plays too fast to
    # see, then restore it immediately after -- a plain property write on
    # objects already safely used all night, not a new native function call
    # or actor construction. Only applied to our own refill calls, never the
    # natural first-activation cast (untouched, plays at normal speed).
    _time_since_deploy_attempt += TICK_INTERVAL
    if (
        (skill.ScorpioSpawnedActor is None or skill.GeminiSpawnedActor is None)
        and _time_since_deploy_attempt >= MIN_DEPLOY_RETRY_GRACE
        and skill.ActiveProjectile is None
    ):
        _time_since_deploy_attempt = 0.0
        if _DEBUG:
            unrealsdk.logging.info("[DoppelgangerImport] calling DeployScorpio() (fast) to fill an open slot")
        _deploy_scorpio_fast(skill)
