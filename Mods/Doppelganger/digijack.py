"""
Digi-Jack lifecycle, built on top of Gaige's real DeathtrapActionSkill (read
from decompiled source via UE-Explorer; see README) rather than Axton's
ScorpioActionSkill this file originally targeted.

Why the rework: the skill tree's actual action-skill archetype
(SkillTree_Mechromancer.Root -> Skill_DeathTrap -> ActionSkill_DeathTrap) is a
DeathtrapActionSkill, not a ScorpioActionSkill; confirmed via its full
decompiled source. Key architectural difference from Scorpio:

    var WillowAIPawn DeathTrap;   // ONE native slot, not two

There is no DeployScorpio()-equivalent repeatable native spawn function;
DeathTrap is populated once by native code triggered from
OnActionSkillStarted, via the generic SetInstanceData('DeathTrap', ...)
bookkeeping pattern. DeathtrapActionSkill is architecturally single-pet.

To still summon TWO Digi-Jacks (per spec/flavor), this file leaves the native
DeathTrap pawn's entire lifecycle untouched (native spawn, native combat
death, native tick-based cleanup) and layers a SECOND, fully Python-managed
clone on top of it; reusing the same construct_object()-template ->
Spawn() -> AIClass/UpdatePlayerMaster/SpawnDefaultController/
InitializeBehaviorProviders/PostSpawn sequence already proven safe for
Scorpio's refill clones (that sequence is a generic WillowMind.Possess()
recipe, not Scorpio-specific).

Important native behavior found in OnActionSkillTick's decompiled source:

    if (Role == ROLE_Authority && DeathTrap != none && DeathTrap.IsDead())
        MyWillowPC.ServerDeactivateSkill(...);

i.e. DeathtrapActionSkill deactivates the WHOLE action skill the moment its
one native pawn dies, entirely via its own tick; there is no
NotifySkillActorDied-style override to intercept the way Scorpio's dual-slot
auto-deactivate was blocked before. Rather than hook OnActionSkillTick itself
(fires every frame, risks disturbing its other tick-driven behaviors;
MedicBeam, TryToShareShields), this file does NOT try to prevent that native
early-deactivation at all. Instead it treats OnActionSkillEnded (a generic
base-class ActionSkill hook, fires regardless of *why* the skill ended) as
the single source of truth for cleaning up our own custom clone; so an
early end triggered by DeathTrap's native combat death still tidies up
correctly, no special-casing required.

Current behavior (updated as the real TPS values were reverse-engineered):
  - Both pawns decay over time (HP_DECAY_PERCENT_PER_SEC = 0.10, matching
    TPS's real Att_DigiJack_HealthTickPercent) and both are leashed at
    LEASH_DISTANCE = 1600 (matching Att_DigiJack_DespawnDistance). The native
    pawn only started needing a leash once it was made stationary; see
    below.
  - The native pawn no longer wanders: TPS's CharClass_DigiJack sets
    bIsTurret=True with GroundSpeed/JumpZ/SprintingPct zeroed, so real
    Digi-Jacks are literally configured as turrets. Mirroring those values
    onto BL2's own CharClass_DeathTrap makes it hold position natively
    (confirmed: Physics drops to 0/PHYS_None). An earlier per-tick
    Location-rewrite "anchor" hack did this from Python and visibly
    rubber-banded; it is gone.
  - Both slots refill while the skill runs, matching TPS (clone health was
    observed snapping straight back to full after hitting 0). The blocker
    used to be that a spawn needed a LIVE native pawn as its Spawn()
    template, so once everything was dead there was nothing left to copy
    from; the permanent Pawn_DeathTrap ARCHETYPE is used as the fallback
    template instead, which is what makes a from-nothing respawn possible.
  - The native pawn's death no longer ends the skill. DeathtrapActionSkill
    ends everything the instant it ticks and sees "DeathTrap != none &&
    DeathTrap.IsDead()", so a per-frame PRE hook (_on_skill_tick) unslots a
    dead native pawn via RemoveInstanceData before that check can run, and
    our own decay retires it rather than ever writing its health to 0.
  - The action-skill duration is driven from Python (_drive_duration).
    GetActionSkillDuration() reports a real 40.0 while ActionSkillTime sits
    at -1.0 with every ActionSkillTimer stopped; the value exists, nothing
    counts it down, which explains both the missing HUD bar and the skill
    running forever.
  - AIClass for the custom clone is cached at runtime from the live native
    DeathTrap pawn itself (same "capture from a real reference" pattern
    already used for Mesh/MaxHealth/PoolManager), not a hardcoded guess.
  - Spawn placement uses the CONTROLLER's rotation, not the pawn's; a
    player pawn's own Rotation doesn't track view direction, which made
    clones appear on a fixed world side regardless of facing.

Visuals are still a plain copy of the real DeathTrap pawn (its own native
class, mesh, and AIClass, all cached from the live reference); re-skinning
the custom clone to actually look like Jack is a separate, not-yet-attempted
piece of work, same as it was under the old
Scorpio-based design (see this docstring's own predecessor).
"""

import math
import os
import time
import random
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from .characterslot import is_doppelganger
from . import characterslot
from . import coopnet         # co-op: a joined caster's tap / hold, and his cast state (coopnet.py)
from . import skills          # TPS-only skill events / attributes bridged from Python (Promote the Ranks, Leadership, ...)
from . import dlcbundle
from . import rooting        # keeps the streaming package's content resident (RF_RootSet ObjectReferencer)
from . import remotejack     # other players' Jacks on this instance (co-op)
from . import assets         # Jack's game files built from the player's own TPS / BL2 files
from . import diag

TICK_INTERVAL = 0.1  # seconds between lifecycle checks (was 0.5; the spawn stagger needs the resolution)

# How long to wait after OnActionSkillStarted before attempting our own
# custom second spawn. Gives the native DeathTrap pawn time to actually
# resolve (skill.DeathTrap populated, real Mesh/AIClass/HealthPool readable
# from it) before we try to copy any of that; the actual gate used below is
# "skill.DeathTrap is not None", this is just a floor in case that check
# would otherwise pass on a stale reference the instant OnActionSkillStarted
# returns.
# Was 1.5s. The engine-spawned pawn is retired within a frame now, so there is
# nothing to wait for; the old delay plus the RESPAWN_DELAY gate between
# attempts read in-game as a clone dying and being replaced.
SECOND_CLONE_SPAWN_DELAY = 1.0  # seconds; TPS: first clone ~1.0s after the press (its summon animation), stopwatched

# GetHealth()/GetMaxHealth() return values on a wildly larger scale than a
# normal HP number (confirmed in-game: ~6.9 million on a level 31 character),
# so decay is expressed as a fraction of max health per second rather than a
# flat absolute amount; keeps it meaningful regardless of that scale.
# Confirmed correct via in-game testing: full health should drain in ~10s.
# Confirmed matching TPS's own real Att_DigiJack_HealthTickPercent constant
# (0.1), found via UPK Explorer in Quince_Doppel_Streaming_SF.upk.
HP_DECAY_PERCENT_PER_SEC = 0.10

# Confirmed matching TPS's own real Att_DigiJack_DespawnDistance constant
# (1600), found the same way; was previously a guessed 2500.0.
LEASH_DISTANCE = 1600.0  # Unreal units; matches Att_DigiJack_DespawnDistance

# How long to wait before (re)spawning our clone after the slot goes empty.
# Real Digi-Jacks are replaced when they die for as long as the skill runs;
# this also throttles retries if a spawn attempt fails.
# Near-zero. TPS replaces a dead clone immediately (its health was seen
# snapping straight back to full in the live dump); the visible stagger after
# the first cast is just the clones not dying at the same time. 2.0s here was
# reading as a forced stagger on every replacement.
RESPAWN_DELAY = 0.0  # seconds; TPS (tpstiming): the replacement appears the instant the old body is destroyed

# --- de-rez -----------------------------------------------------------------
# TPS (tpstiming, game clock): health 0 -> body gone = 1.0s, during which the
# clone holds its pose and de-rezzes (Anim_DigiJack_Derez: Idle held on its
# last frame + the Doppelganger_DeSummon_Alt material effect); the
# replacement appears the moment the body is destroyed. Ours killed the pawn
# at health 0 and respawned the next tick, i.e. 1s early.
# Doppelganger_DeSummon_Alt (decoded): EffectDuration 1.5, p_DigiStructEnable
# 5 -> 1 across the whole effect (curve time is normalised, see SPAWN_IN_*),
# i.e. 2.67 Enable-units per second; TPS then flips Switch_Derez at 2.0s and
# destroys the pawn when the move stops. Ours runs the same rate down to
# DEREZ_RAMP_END so nothing is left standing, then destroys.
DEREZ_SECONDS = 1.8
DEREZ_RAMP_SECONDS = 1.75     # (5 - 0.3) / 2.67 per second
DEREZ_RAMP_END = 0.3          # p_DigiStructEnable at the end: below 1 even the feet are gone
# TPS distinguishes the two ends (user-confirmed side by side): a clone that
# DIES (decay / killed) bursts into digistruct particles at once
# (BodyDeath_DigiJack -> a shatter effect + tear-off), while the de-rez fade
# above is only what plays when the SKILL ENDS and the clones are dismissed.
# TPS's shatter (Ice_Status_Shatter + tear-off) takes the body away the same
# frame health hits 0; the slot then stays EMPTY for 1.0s before the
# replacement is spawned (tpstiming), and that one is invisible for another
# ~0.2s of its own summon curve; the "die, about a second of nothing, then
# the spawn animation" the user sees in TPS. BL2's Player_DigistructKillVolume
# turned out to be a 2.0s slow dissolve (decoded: Enable 5 -> 1 over the
# whole effect), so with it the body was still half there when the
# replacement came in and the two read as back to back. Now: a burst of BL2's
# own digistruct particles + the death sound at health 0, the material
# dissolved in DEATH_DISSOLVE_SECONDS and the body hidden, then the empty
# second, then the replacement.
DEATH_SECONDS = 1.0           # TPS (tpstiming): health 0 -> body gone -> replacement spawned
DEATH_DISSOLVE_SECONDS = 0.25 # our stand-in for the instant shatter
# Jack's Wwise events (TPS's Ake_Quince_FX_Player_Jack, already in our file;
# the bank objects behind them come from build_jack_audio.py merging Quince's
# banks into Tulip's, which BL2 loads with the streaming package). Which event
# plays where is TPS's own wiring: the clone AI posts Digi_Start + Hologram_Amb
# at spawn, BodyDeath_DigiJack posts Digi_Death_TEST, Anim_DigiJack_Derez posts
# Digi_UnSummon_01, ActionSkill_SummonDigiJack posts ActionSkill_Foley on start
# and ActionSkill_End_UI on end.
JACK_FX = "Ake_Quince_FX_Player_Jack"
DEATH_SOUND = JACK_FX + ".DigiJack.Ak_Play_Dlc_Quince_FX_Jack_Digi_Death_TEST"
DEATH_SOUND_FALLBACK = "Ake_FX_Global.Ak_Play_FX_Death_and_Dying_Start_3D"   # what the KillVolume effect played
SUMMON_SOUNDS = (JACK_FX + ".DigiJack.Ak_Play_Dlc_Quince_FX_Jack_Digi_Start",)
# TPS's AI also posts this hologram hum at spawn; its Sound sits at -18 dB in
# the bank (barely audible in TPS) but came through loud here and, being a
# loop, outlived the pawn. Off until the level/stop question is settled.
HOLOGRAM_HUM = JACK_FX + ".DigiJack.Ak_Play_Hologram_Amb_TEST"
PLAY_HOLOGRAM_HUM = False
# The clones run on Deathtrap's AI definition, whose behaviour graphs post
# Deathtrap's own sounds (hover loop lp_On, laser loop, swipes, pain VO). They
# are silent only while no loaded bank carries them; the moment Gaige's
# streaming package is resident they all play on the Jack clones. So every
# Behavior_PostAkEvent under GD_Doppelganger_DeathTrap is retargeted once per
# session: names listed here get Jack's event, everything else gets none.
DEATHTRAP_SOUND_RETARGET = {
    "Ak_Play_DLC_Tulip_Deathtrap_Laser_Lp_Start": JACK_FX + ".DigiJack.Ak_Play_Dlc_Quince_FX_Jack_Digi_Laser_BA",
}
# Clone lines through the DigiJack dialog group: TPS's AI triggers a spawn
# line on summon and nothing on death (a clone bursting is silent apart from
# the FX), so no death tag here.
CLONE_SPAWN_TAG = "GD_Quince_DialogName.EventTags.VOBD_DigiJack_Spawn"
CLONE_DEATH_TAG = ""
# In TPS the clones' spawn lines wait for Jack's own cast line to finish (and
# don't talk over each other): spawn lines are queued and released one at a
# time while nobody in the party is talking, with a deadline so a stuck
# IsTalking() can't swallow them.
SPAWN_LINE_MIN_DELAY = 0.3
SPAWN_LINE_GAP = 0.6
SPAWN_LINE_TIMEOUT = 8.0
# The DigiJack group itself enables React_Death (TPS's clones still never say
# it; they never die the normal way). Here the native Deathtrap pawn we
# retire at skill start DID die normally, with the DigiJack group bound to its
# body class, and spoke a Jack death line as the "hurt sound" on every cast.
CLONE_GROUP_DISABLE_TAGS = ("VOBD_GEN_React_Death",)
# Melee line / melee hit: both come from the SMNotifies of the third-person
# melee special move. Our weapon hold used to point at
# GD_Doppelganger_Streaming.Anims.WeaponAnim_Melee, a hollowed-out copy with no
# notifies; since package v8 it points at GD_PlayerShared.Anims.WeaponAnim_Melee
# like TPS's own Jack hold does (upk_set_objref.py), so nothing to do here.
# Anim_DigiJack_Derez's own behaviour graph posts UnSummon_01 when the special
# move plays (as in TPS), and posting it here as well once made the end sound
# doubled. But the special move is never played now (the PlayLoopAnim crash, see
# _begin_derez), so nothing posted it and a recall was silent where TPS's clones
# make their de-summon noise (players, 2026-09-29): it is posted here, per clone.
DEREZ_SOUND = JACK_FX + ".DigiJack.Ak_Play_Dlc_Quince_FX_Jack_Digi_UnSummon_01"
DEREZ_SOUND_EVENT = JACK_FX + ".DigiJack.Ak_Play_Dlc_Quince_FX_Jack_Digi_UnSummon_01"
SKILL_START_SOUND = JACK_FX + ".Skills.Ak_Play_Dlc_Quince_FX_Jack_ActionSkill_Foley"
SKILL_END_SOUND = JACK_FX + ".Skills.Ak_Play_Dlc_Quince_FX_Jack_ActionSkill_End_UI"
# Jack's line on casting: the generic VOBD_PL_Start_Action_Skill event links
# straight to his Start_Action_Skill talk act (dialog events with no
# OutputAction are graph nodes of their own, NodeID = index + 1, wired through
# OutputLinksToStructs). Nothing fires that event for our skill; there is no
# DET_ActionSkill in the dialog globals, each action skill class raises it
# itself, and Deathtrap's never did for us; so it is triggered here. TPS's
# skill graph additionally triggers VOBD_Gen_Start_Askill_Promote (the Promote
# the Ranks lines, which outrank the plain one); keep that for when the skill
# exists and only when it is specced.
SKILL_START_LINE_TAG = "GD_Dialog_Player.VOBD_PL_Events.VOBD_PL_Start_Action_Skill"
SKILL_PROMOTE_LINE_TAG = "GD_Quince_Dialog_Player.VOBD_Player_Doppel.VOBD_Gen_Start_Askill_Promote"

# Voice: a pawn's lines come from BodyClassDefinition.DialogGroups[0] (+ the
# name tag), read through WillowPawn.GetDialogGroups() when an event fires, so
# pointing our body classes at TPS's groups is enough. The groups, their acts
# and the Ake_Quince_VOBD events are imported from Quince_Doppel_Streaming_SF;
# until they are, this silently keeps Gaige's group.
JACK_VO = "Ake_Quince_VOBD.Dlc_Quince_VOBD_PL_Doppelganger"
JACK_DIALOG = {
    # body class -> (dialog group, dialog name tag)
    "GD_Doppelganger_Streaming.BodyClass_Mechromancer": (
        "GD_Quince_Dialog_Player.VOBD_Player_Doppel.DialogGroup_PL_Doppel",
        "GD_Quince_Dialog_Player.VOBD_Player_Doppel.DialogName_PL_Doppel"),
    "GD_Doppelganger_Streaming.BodyClass_DigiJack": (
        "GD_Quince_DialogName.Groups.DialogGroup_DigiJack", "GD_Quince_DialogName.Names.DialogName_DigiJack"),
    "GD_Doppelganger_DeathTrap.Character.BodyClass_DeathTrap": (
        "GD_Quince_DialogName.Groups.DialogGroup_DigiJack", "GD_Quince_DialogName.Names.DialogName_DigiJack"),
}
JACK_BREATHING = (JACK_VO + ".Ak_Play_Dlc_Quince_VOBD_Doppelganger_PL_Start_Breathing",
                  JACK_VO + ".Ak_Break_Dlc_Quince_VOBD_Doppelganger_PL_Start_Breathing")
JACK_MENU_SELECT = JACK_VO + ".Ak_Play_Dlc_Quince_VOBD_Doppelganger_PL_Menu_Select"
# the clone body's pain line (BodyClass_DeathTrap carries Deathtrap's VO otherwise)
JACK_CLONE_PAIN = "Ake_Quince_VOBD.Dlc_Quince_VOBD_Doppelganger_DigiJack.Ak_Play_Dlc_Quince_VOBD_DigiJack_GEN_React_Pain_3D"
# (particle system path, height above the feet). Deathtrap's own summon flash
# (Anim_DeathTrap_Summoned spawns it on the Root bone) is, side by side, the
# closest thing in BL2 to the TPS clones blowing apart; user's call after
# seeing both it and the Tediore digistruct burst.
# TPS's real death (BodyDeath_DigiJack, OnPlayDeathPizazz): Behavior_
# SpawnParticleSystem(PS_DigiJacks_DeRez) at the pawn; the digistruct cube
# burst; then Switch_Derez and Destroy. Imported 2026-09-11; Deathtrap's
# summon flash stays as the fallback if the file predates the import.
DEATH_BURST_PARTICLES = (
    ("Quince_FX.Particles.PS_DigiJacks_DeRez", 88.0),
)
DEATH_BURST_SCALE = 1.0       # TPS's Behavior_SpawnParticleSystem spawns it unscaled (1.5 read too big once the mesh was right)
# TPS's cube material (FX_CharacterAbilities Mat_DigistructCube_Face) has no
# colour multiply; BL2's stand-in (Deathtrap's) does, defaulting to Deathtrap
# orange. A runtime instance with a neutral multiply lets the particle colour
# (blue-white) show, as in TPS. Tune live with `doppelburst color r g b`.
BURST_CUBE_MASTER = "FX_Tulip_CHAR_Mechromancer.Materials.Mat_DigistructCube_Face"
BURST_CUBE_COLOR = (1.0, 1.0, 1.0, 1.0)
BURST_CUBE_MODULES = ("Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleRequired_3",
                      "Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleRequired_5",
                      # Optimism's explosion (v88) throws the same cubes
                      "Quince_FX.Particles.PS_DigiJack_Optimism.ParticleModuleRequired_1",
                      "Quince_FX.Particles.PS_DigiJack_Optimism.ParticleModuleRequired_3")
_burst_material_done = False
DEATH_BURST_FALLBACK = (
    ("FX_Tulip_CHAR_Mechromancer.Particles.Part_Summon_DeathTrap", 0.0),
)

# --- TPS's own coordinated effects, applied for real ------------------------------
# With their particle systems imported, Doppelganger_Summon_Alt (2.0s:
# EmergencyTeleportOutpostRespawn_Part + Part_DigiJack_Spawn_Shock at 0,
# Part_Digistruct_Background_Lines at 0.4s, the material curves) and
# Doppelganger_DeSummon_Alt (1.5s: curves + PS_DigiJacks_DeRez at 1.125s) run
# through the game's effect coordinator exactly as in TPS. The coordinator
# drives the body/head materials itself, so the hand ramps below then only
# cover the wrist-laser instances (BodyClass static meshes the coordinator
# may not reach). Falls back to the hand ramps for everything when the
# effect is not in the file.
# 2026-09-12: the effect coordinator was applied without error on every
# spawn yet nothing of the effect showed on the clones, so the mod now runs
# the effects itself: the material curves by hand (below) and the particle
# systems on the schedule decoded from the definitions (SUMMON_PARTICLES /
# DESUMMON_PARTICLES). The coordinator route is kept for `doppelcfx` tests.
USE_TPS_EFFECTS = False
SUMMON_EFFECT = "GD_Quince_CoordEffects.Player.Doppelganger_Summon_Alt"
DESUMMON_EFFECT = "GD_Quince_CoordEffects.Player.Doppelganger_DeSummon_Alt"
SUMMON_EFFECT_SECONDS = 2.0        # EffectDuration; our final material re-assert lands after it

# Particle schedule of Doppelganger_Summon_Alt / _DeSummon_Alt, decoded:
# (system, seconds after start = TriggerTime x EffectDuration, LocationOffset,
# RotationOffset pitch, ParticleScale, base). The coordinator attaches these
# at the pawn's FEET (offsets of -1/-2 only make sense from the ground; the
# teleport cylinder, pitched 180 degrees, plays upward from there as the body
# digistructs in; user-confirmed against TPS). The de-rez burst is the same
# system the death spawns at the body's centre. Each is attached to the pawn.
# Live-tunable start of the teleport ring: `doppelring z <u above feet>`,
# `doppelring pitch <0|32768>`, `doppelring scale <s>` rewrite the first entry
# below and the counter-climb, so the ring's start height can be matched
# against TPS side by side without redeploying.
SUMMON_PARTICLES = (
    # The Ring emitter moves its cylinder at -120 u/s along its LOCAL Z for
    # 1.0s (bUseLocalSpace); the definition's 180-degree pitch is what turns
    # that into the rise from the feet (unflipped it sinks into the floor).
    # Definition's scale 2 (a bigger ring), but SetScale on the component also
    # doubles the ring's local-space climb (240 u/s -> above the head while
    # the fill was at the knees), so the component is walked back down at
    # 120 u/s while it lives (RING_COUNTER_CLIMB); net 120 u/s like TPS.
    # tpsring (2026-09-12): TPS's ring component sits 89 u BELOW the feet when
    # the effect starts (Scale3D 2, pitch 180) and its bounds centre climbs to
    # about +55 over ~0.85 s, i.e. it fades in as it crosses the feet.
    ("FX_ENV_InteractiveObjects.Particles.EmergencyTeleportOutpostRespawn_Part", 0.0, (0.0, 0.0, -89.0), 32768, 2.0, "feet"),
    ("Quince_FX.Particles.Part_DigiJack_Spawn_Shock", 0.0, (0.0, 0.0, -1.0), 0, 1.5, "feet"),
    ("FX_Shared_Digistruct.Particles.Misc.Part_Digistruct_Background_Lines", 0.4, (0.0, 0.0, -1.0), 0, 1.0, "feet"),
)
# (system name suffix -> (world u/s to move the component, seconds to keep doing it))
# ring climbs 120 u/s in local space x2 scale = 240; TPS measured ~170 net
RING_COUNTER_CLIMB = {"EmergencyTeleportOutpostRespawn_Part": (-70.0, 1.2)}

# TPS's summon effect (material curve + particles) only starts once the clone
# is on the ground: tpsring saw the ring component appear with the clone's
# feet already at rest, while tpsplace had shown the clone falling for ~0.5 s
# after it appears. Ours started everything at spawn, mid-air. The clone stays
# primed invisible until it lands (or this long, whichever is first).
# 0 = start at spawn (user, side by side: waiting for the landing read far
# worse; in TPS the ring is already visible rising from below the clone as
# the digistruct begins, so the earlier start with the ring from -89 is the
# closer match). Raise it to gate the effect on landing again.
SUMMON_LAND_TIMEOUT = 0.0
_tracked_fx: list[dict] = []   # {"comp", "x", "y", "z0", "t0", "dz", "until"} (real time)

DESUMMON_PARTICLES = (
    ("Quince_FX.Particles.PS_DigiJacks_DeRez", 1.125, (0.0, 0.0, -0.9), 0, 1.5, "centre"),
)

# Deathtrap's AI tree opens with Action_PlayCustomAnimation_2 -> Anim_DeathTrap_
# Summoned (the flash above + DeathTrap glow) and closes with _3 -> Anim_
# DeathTrap_Desummoned; our clones run that AI definition, so every spawn
# flashed like Deathtrap on top of Jack's digistruct-in; the "death trap
# lighting" that also read as the clone appearing high up. The actions are
# retargeted once per session to TPS's own definitions (our renamed copy of
# the AI def only; Gaige's vanilla one is left alone).
DEATHTRAP_AI_DEF = "GD_Doppelganger_DeathTrap.AI.WillowAIDef_DeathTrap"
DEATHTRAP_AI_RETARGET = {
    "Action_PlayCustomAnimation_2": "GD_Quince_JackClone.Anims.DigiJack_Summon",
    "Action_PlayCustomAnimation_3": "GD_Quince_JackClone.Anims.Anim_DigiJack_Derez",
}
DEATH_EFFECT = ""             # coordinated effect on death (off: see above)
USE_COORDINATED_EFFECTS = True

# --- TPS's own animation definitions (imported, see reference notes) ------------
# Played through the pawns' SpecialMoveComponent, exactly as TPS's AI/action
# skill graphs do. Each is skipped silently if the object is not in the file.
USE_SPECIAL_MOVES = True
PLAYER_SUMMON_SM = "Quince_Doppel_Skills.SpecialMoves.SpecialMove_Summon"     # 1.0s, ActionSkill + ActionSkill_1st, weapon hidden
CLONE_SUMMON_SM = "GD_Quince_JackClone.Anims.DigiJack_Summon"                 # Idle at 1.75x = 0.8s
CLONE_DEREZ_SM = "GD_Quince_JackClone.Anims.Anim_DigiJack_Derez"              # Idle at 1.2x, held on the last frame
CLONE_IDLECHAT_SM = "GD_Quince_JackClone.Anims.Anim_DigiJack_IdleChat"        # Talking_Var1, 5.4s
# From TPS's AI tree (AIDef_DigiJack_BaseAndBadass NodeList[21] "Idle chat",
# the lowest-priority node under the combat priority): TimedStart 10-15 s
# after the tree starts before it may run at all, TimedReset 15-20 s between
# runs, condition FullySpawned. With an 11 s life that is why a clone chats
# at most once, late; exactly the "starts about halfway through their
# lifespan" observation. It runs only when nothing above it can (no target).
IDLE_CHAT_FIRST = (10.0, 15.0)
IDLE_CHAT_RESET = (15.0, 20.0)

# Gap between the first and second clone on the initial summon. TPS's own graph
# (ActionSkill_SummonDigiJack:BehaviorProviderDefinition_0) has a
# Behavior_Delay_459 between its spawns, and its Delay reads 1.0; confirmed
# with tpsdump on the live object. Ticks are 0.5s, so this lands exactly.
CLONE_SPAWN_STAGGER = 1.0  # seconds; TPS: second clone 1.0s after the first (stopwatched, and Behavior_Delay_459.Delay = 1.0); TPS's Behavior_Delay_459.Delay is 1.0; trimmed by request

# How often the health-decay percentage is actually applied. Deliberately
# separate from TICK_INTERVAL: confirmed in-game via diagnostic logging that
# applying HP_DECAY_PERCENT_PER_SEC * TICK_INTERVAL (5% every 0.5s) was
# mathematically exactly the intended 10%/sec rate, but visibly chunking the
# health bar down twice a second read as "too fast". Applying the full
# per-second percentage once per real second instead reads as the intended
# pace, same total rate.
HEALTH_DECAY_INTERVAL = 1.0  # seconds

# How many Digi-Jacks stand at once. TPS's OzDoppelgangingActionSkill declares
# four clone slots but only fills two at base rank, which is what the live TPS
# dump actually showed.
MAX_CLONES = 2

# STRIP-BACK SWITCH. With this on, a clone is built with the bare spawn only;
# Spawn() from the archetype, AIClass, PlayerMasterPRI, controller, init,
# health pool; and retired with hide + Destroy(). Everything else (reskin,
# head, BodyClass, balance state, nameplate, allegiance, physics, PlayerMaster
# clearing, the CharClass turret overrides, controller/allegiance teardown) is
# skipped. Cosmetically it will look like a plain Deathtrap.
#
# Why: the file's import table has been checked mechanically and has zero
# pointers into the old package names, so the rename is not the problem. What
# changed alongside it was a lot of code, and eight targeted theories have
# not found which piece. This partitions it: stable here means the fault is in
# one of the skipped pieces and they get re-enabled in halves; a crash here
# means the core spawn-from-archetype path itself is the fault.
MINIMAL_MODE = False

# BISECTION; MINIMAL_MODE (everything off) was stable, so the fault is in one
# of the pieces it skipped. Split in two and re-enable one half at a time.
#
#   VISUALS: reskin (mesh / anim tree / material / collision size / physics
#            asset), the hand-built head component, pre-init BodyClass.
#   STATE:   balance state, nameplate flag, allegiance SetParent, physics
#            drop, PlayerMaster clearing, CharClass turret overrides, and the
#            controller / allegiance teardown steps at cleanup.
#
# Round 1: VISUALS on, STATE off. Stable -> the fault is in STATE; crash -> in
# VISUALS. Either way the next round halves the guilty half again.
# Bisection complete: the runtime head component was the fault (see
# ATTACH_DIGIJACK_HEAD). Both halves back on.
SKIP_VISUALS = False
SKIP_STATE = False

# The controller-destroy and allegiance-unregister steps at cleanup were added
# as crash theories. The bisection proved the crash was the runtime head
# component and that cleanup without these steps is stable; and running them
# on the ENGINE-spawned pawn's controller crashed the game the instant the
# skill was cast. They are risk with no upside now. Off.
EXTRA_TEARDOWN = False

# Placement in the player's own frame, measured from that same live TPS dump:
# clone1 (forward=285.8, right=202.1), clone2 (forward=287.7, right=-199.3).
SPAWN_OFFSET_FORWARD = 286.0
SPAWN_OFFSET_RIGHT = 200.0
CLONE_SIDES = (-1.0, 1.0)  # left first, then right; TPS order (user-confirmed)

# UE3 EPhysics. Clones are spawned a little off the ground in PHYS_Falling and
# allowed to drop, which is what real Digi-Jacks do (they appear slightly
# elevated and fall). Previously the clone copied the native pawn's own
# Physics, which is PHYS_None now that CharClass_DeathTrap is configured as a
# turret; PHYS_None means no gravity at all, so whatever height a clone
# spawned at is where it stayed, hanging in the air.
PHYS_NONE = 0
PHYS_FALLING = 2

# How far above/below a candidate spot to look for real floor. Clones are
# PLACED on the ground rather than dropped onto it: SetPhysics(PHYS_FALLING)
# was confirmed to do nothing (logged "physics 0 -> 0"), because bIsTurret on
# CharClass_DeathTrap pins the pawn at PHYS_None; which is also exactly what
# keeps it from wandering, so it is not worth undoing. A pawn that cannot fall
# has to be put down accurately instead.
GROUND_TRACE_UP = 200.0
GROUND_TRACE_DOWN = 2000.0

# The native pawn takes the first side (see _apply_native_spawn_offset, which
# now writes that placement at runtime); ours fill whatever is left over.
NATIVE_SIDE = CLONE_SIDES[0]

# The real, persistent DeathTrap pawn ARCHETYPE; the same object BL2's own
# PopulationFactoryBalancedAIPawn spawns from. Critically it is NOT the class
# default object (which has no CylinderComponent, and produced clones that
# fell straight through the world) and NOT a live pawn (which gets destroyed).
# Being permanent is the whole point: it is what makes a respawn possible
# after every clone in the world is already gone, which is exactly the state
# the leash used to leave us in.
NATIVE_PAWN_ARCHETYPE_PATHS = (
    "GD_Quince_JackClone.Pawn.Pawn_DigiJack",                 # package v10: TPS's real Digi-Jack archetype (the skill's spawn factory points at its balance)
    "GD_Doppelganger_DeathTrap.Character.Pawn_DeathTrap",
    "GD_Tulip_DeathTrap.Character.Pawn_DeathTrap",
)

# Retire the engine-spawned pawn immediately and run BOTH Digi-Jacks ourselves.
#
# The native pawn has been the source of every remaining difference between the
# two clones: it lands wherever the skill's behavior graph decides, it is fully
# initialized with Deathtrap's AnimTree before we can touch it, and it never
# goes through the spawn path that produces a correct clone. Its placement in
# particular is not reachable from data; Behavior_SpawnFromPopulationSystem_8's
# SpawnLocOffset is PROVEN to be an output (after a cast it read back
# (-199.478, -103.715), the same magnitude as the pawn's actual offset to one
# decimal place), and the Default behavior sequence computes the real spot from
# a BVAR_DirectionVector fed through BVAR_BinaryMath nodes whose values are not
# reachable through the SDK.
#
# So don't fight it. We can already spawn from the permanent Pawn_DeathTrap
# archetype, and DeathtrapActionSkill only ever cares that its slot is empty
# (it deactivates on "DeathTrap != none && IsDead()", which an empty slot never
# satisfies). Cache what we need off the native pawn on the tick it appears,
# retire it, and spawn every clone through the one code path we control.
# A/B TEST: back to keeping the engine-spawned pawn. Retiring it immediately
# landed in the same window as the renames, and it leaves the skill's
# DeathTrap slot NULL for the whole duration; a state vanilla never reaches
# at skill end (the pawn is either alive or dead-but-referenced). If the
# native end-of-skill code touches that slot unguarded, that is a crash a
# frame or two after the skill ends, which is exactly where every one has
# landed. This test keeps a real pawn in the slot right through to the end.
USE_NATIVE_PAWN = False

# And do not retire it early on decay/leash for this test, so the slot is
# still populated when the skill ends.
NATIVE_RETIRE_ON_DECAY = True

# Fallback only; the real value is read live from the controller's own
# GetActionSkillDuration(), which reports 40.0.
ACTION_SKILL_DURATION_FALLBACK = 43.0
# Skill_DeathTrap.InitialDuration is 43 in the package (v38): the bar runs 40 s, the clones
# de-rez when it empties, and the engine's own end sits 3 s later as the safety net.
SKILL_END_MARGIN = 3.0

# --- data shared with Gaige -----------------------------------------------
# Jack is a rework of Gaige: he shares her PlayerClassDefinition template, her
# skill tree, and every GD_Tulip_DeathTrap definition. Anything edited in the
# .upk to make Digi-Jacks behave therefore changes Gaige's real Deathtrap too
#; confirmed in-game. These are the Deathtrap-side changes, moved out of the
# .upk and applied here instead: set while OUR skill runs, restored the moment
# it ends, so a Gaige save never sees them.
#
# NOTE: this only helps once the equivalent edits are removed from
# CharClass_DeathTrap in the .upk. While they are still baked in there, the
# "vanilla" values captured below are the already-modified ones and restoring
# is a no-op.
# Candidate paths, most-specific first. Renaming the shadowed GD_Tulip_*
# packages inside our own .upk is what stops Jack's edits reaching a real Gaige
# save; but which packages ended up renamed, and to what, is a decision made
# in UPK Explorer rather than here. So every lookup tries the Doppelganger-owned
# name first and falls back to Gaige's original, and logs which one answered.
# That keeps the mod working before, during and after the renames, and the log
# line doubles as a record of what the file actually contains.
DEATHTRAP_AICLASS_PATHS = (
    "GD_Quince_JackClone.Character.CharClass_DigiJack",       # v10: the class the clones actually spawn with (bIsTurret must still be cleared in BL2)
    "GD_Doppelganger_DeathTrap.Character.CharClass_DeathTrap",
    "GD_Tulip_DeathTrap.Character.CharClass_DeathTrap",
)
PAWN_BALANCE_PATHS = (
    "GD_Quince_JackClone.Balance.PawnBalance_DigiJack",         # v10
    "GD_Doppelganger_Balance_SkillActors.DeathTrap.Pawn_Balance_DeathTrap",
    "GD_Tulip_Balance_SkillActors.DeathTrap.Pawn_Balance_DeathTrap",
)
DIGIJACK_DISPLAY_NAME = "Digi-Jack"

# What makes a Deathtrap hold still and act like a Digi-Jack. Mirrors TPS's own
# CharClass_DigiJack, which really is configured as a turret with its movement
# speeds zeroed.
# Values from a line-by-line diff of a LIVE TPS Digi-Jack against a live BL2
# clone (tpsclone vs doppelclone): of ~60 movement properties the two matched
# on everything; Physics=12 NavMeshWalking, bSimulateGravity, MaxStepHeight,
# WalkableFloorZ, GroundSpeed=0, JumpZ=0; except AirSpeed (TPS 440, ours 0)
# and AccelRate (TPS 2048, ours 4000). AirSpeed was zeroed here by me; a pawn
# with no air speed that steps off the navmesh has nowhere to go, which fits
# the hanging. So this now mirrors TPS exactly rather than guessing.
TURRET_OVERRIDES = {
    # True, as TPS ships it. Cleared until 2026-09-25 so the drop could start; but the direct
    # Physics write below starts the fall with the flag on, and a non-turret that lands where the
    # map has no navmesh (the start of Opportunity, Sanctuary's pillar) was walked to the nearest
    # mesh edge at ~1400 u/s by BL2's off-navmesh recovery - the sliding clones. The flag is
    # class-wide, so clearing it per drop exposed every clone already standing.
    "bIsTurret": True,
    # The fall. tpsfallwatch vs doppelfallwatch (2026-09-10): a TPS clone
    # appears in PHYS_Falling (2), its velocity ramps to -716 u/s, it drops
    # ~350 units in a second and Landed() puts it into NavMeshWalking. Ours
    # is NavMeshWalking (12) from its first frame, velocity 0, and slides down
    # at a constant ~120 u/s; the navmesh Z-smoothing, not gravity. The one
    # class-level difference: CharClass_DigiJack.Physics = 0 (unspecified),
    # CharClass_DeathTrap.Physics = 12. That forced value is what every
    # SetPhysics(PHYS_Falling) has been reading back as 12 (and as 0 while
    # bIsTurret pinned PHYS_None). Unspecified lets the pawn start Falling.
    "Physics": 0,
    "GroundSpeed": 0.0,
    "AirSpeed": 440.0,
    "AccelRate": 2048.0,
    "JumpZ": 0.0,
    "WalkingPct": 0.0,
    "SprintingPct": 0.0,
}
_saved_aiclass_values: dict | None = None
_saved_display_name: str | None = None

# --- clone appearance -----------------------------------------------------
# Step one of making the clones actually be Digi-Jacks instead of Deathtraps.
# Deliberately a RUNTIME reskin of the pawn that already spawns, not a new
# pawn archetype: every asset it needs (Jack's body mesh, his material) is
# already imported into the mod's own UPK for the PLAYER's mesh swap, so this
# needs no new import and no .upk round-trip to test.
#
# Jack's player pawn archetype is Gaige's own Pawn_Mechromancer with its mesh
# repointed at the imported Doppelganger body inside the mod package; see
# characterslot.py, which uses exactly this pair of objects and the same
# SetSkeletalMesh/SetMaterial + detach/reattach recipe (a plain property write
# does not mark the render state dirty; a full detach/reattach is what finally
# made the player swap show up).
APPLY_DIGIJACK_LOOK = True
JACK_PAWN_ARCHETYPE_PATH = "GD_Doppelganger_Streaming.Pawn_Mechromancer"
JACK_BODY_MATERIAL_PATH = "Quince_Char_Doppelganger.Materials.Mati_Doppelganger_Body"

# --- the real Digi-Jack recipe --------------------------------------------
# Read straight off a LIVE clone in TPS (`tpsclone` while the skill runs), so
# this is what a real Digi-Jack is, not what a package file implies:
#
#   body  SkeletalMesh      Char_Quince_Doppel.Mesh.Skel_Doppel_Body
#         AnimTreeTemplate  GD_Quince_JackClone.Anims.AnimTree_DigiJack_Holo
#         AnimSets          [Anim_JackClone_NPC.Anim_JackClone]
#         PhysicsAsset      Char_Quince_Doppel.PhAT.Phat_Doppel
#         Materials[0]      Quince_FX.Materials.MI_DigiJack_Body
#         Translation Z     -90.99999      Scale 1.038
#   head  SkeletalMesh      Char_Quince_Doppel.Mesh.Skel_Doppel_Head
#         AnimTreeTemplate  (same holo tree)     AnimSets  []
#         ParentAnimComponent -> the BODY component
#         Materials[0]      Quince_FX.Materials.MI_DigiJack_Head
#   lasers  two StaticMeshComponents, HJBD_WristLaser_Left/Right,
#           Materials[0] Quince_FX.Materials.MI_DigiJackWristLasers
#   collision  CollisionHeight 88, CollisionRadius 30
#
# Every path is resolved at runtime and simply skipped when the asset is not
# in BL2 yet, so each import switches its own piece on with no code change.
DIGIJACK_MESH_TRANSLATION_Z = -91.0
DIGIJACK_MESH_SCALE = 1.038
DIGIJACK_COLLISION_HEIGHT = 88.0
DIGIJACK_COLLISION_RADIUS = 30.0

DIGIJACK_ASSETS = {
    # Imports keep whatever package UPK Explorer put them in, NOT the TPS
    # original; confirmed in the file: the head landed at
    # Quince_Char_Doppelganger.Mesh.Skel_Doppel_Head, beside the body.
    "body_mesh": ("SkeletalMesh", "Quince_Char_Doppelganger.Mesh.Skel_Doppelganger_Body"),
    "head_mesh": ("SkeletalMesh", "Quince_Char_Doppelganger.Mesh.Skel_Doppel_Head"),
    "anim_tree": ("WillowAnimTree", "GD_Quince_JackClone.Anims.AnimTree_DigiJack_Holo"),
    "anim_set": ("AnimSet", "Anim_JackClone_NPC.Anim_JackClone"),
    "physics_asset": ("PhysicsAsset", "Char_Quince_Doppel.PhAT.Phat_Doppel"),
    "body_material": ("MaterialInstanceConstant", "Quince_Char_Doppelganger.Materials.MI_DigiJack_Body"),
    "head_material": ("MaterialInstanceConstant", "Quince_Char_Doppelganger.Materials.MI_DigiJack_Head"),
    "laser_material": ("MaterialInstanceConstant", "Quince_Char_Doppelganger.Materials.MI_DigiJack_WristLasers"),
}
_asset_cache: dict = {}
_logged_asset_report = False

# --- Digi-Jack materials ---------------------------------------------------
# TPS's MI_DigiJack_Body/_Head (imported into the streaming file) rendered by
# BL2's own Master_Player shaders, patched for the holes + glow and shipped
# in the file's SeekFreeShaderCache (see digijack_shadercache.py). Put on
# every clone at spawn; nothing references the instances so they can be
# collected between casts, hence the package reload fallback.
DIGIJACK_MATERIALS_ON_SPAWN = True
_OUR_STREAMING_PACKAGE = "GD_Doppelganger_Streaming"
# The hole mask multiplies two samples of this block-noise texture; its
# 128x128 mip lives in CharTextures.tfc and the streamer never pulled it in
# for the clones, leaving the 64x64 in-package mip; which, simulated against
# the real texture, gives ~3% holes instead of TPS's ~15-20%. Forcing the mips
# resident restores the density (LODBias 2 caps it at 128 anyway).
DIGIJACK_EFFECT_TEXTURES = (
    "FX_CharacterAbilities.Textures.FastTravel_Enter_LUT",
    "FX_Shared_Digistruct.Textures.GrainyScanLines",
)
_effect_textures_forced = False


def _find_material_instance(path: str):
    for package in (None, _OUR_STREAMING_PACKAGE):
        if package is not None:
            try:
                dlcbundle.load_package(package)
                rooting.after_fallback_load(path.split(".")[-1])
            except Exception:
                pass
        try:
            found = unrealsdk.find_object("MaterialInstanceConstant", path)
        except Exception:
            found = None
        if found is not None:
            return found
    return None


def _force_effect_textures_resident() -> None:
    global _effect_textures_forced
    if _effect_textures_forced:
        return
    _effect_textures_forced = True
    for path in DIGIJACK_EFFECT_TEXTURES:
        try:
            tex = unrealsdk.find_object("Texture2D", path)
            tex.bForceMiplevelsToBeResident = True
            diag.info(f"[Doppelganger] forced mips resident: {path}")
        except Exception as e:  # noqa: BLE001
            diag.info(f"[Doppelganger] could not force mips for {path}: {e!r}")


_fallback_loads_logged: set = set()
_sound_probe_next = 0.0


def _probe_sound_residency(now: float) -> None:
    """Every 10 s of an activation: is the cast sound still findable? (GC collecting an
    unreferenced AkEvent between casts vs find_object never seeing it directly.)"""
    global _sound_probe_next
    if now < _sound_probe_next:
        return
    _sound_probe_next = now + 10.0
    try:
        found = unrealsdk.find_object("AkEvent", SKILL_START_SOUND)
    except Exception:
        found = None
    diag.info(f"[Doppelganger] sound probe t={now - (_started_time or now):.0f}s: {SKILL_START_SOUND.split('.')[-1]} "
                           f"{'resident' if found is not None else 'NOT resident'}"
                           + (f" flags=0x{int(found.ObjectFlags):x}" if found is not None else ""))


def _find_object_any(path: str, cls: str = "Object"):
    for package in (None, _OUR_STREAMING_PACKAGE):
        if package is not None:
            # The fallback is a full LoadPackage of the 47 MB streaming file; if a path
            # needs it on every cast that is the cast hitch, so say which path did.
            _tl = time.perf_counter()
            try:
                dlcbundle.load_package(package)
            except Exception:
                pass
            if path not in _fallback_loads_logged:
                _fallback_loads_logged.add(path)
                diag.info(f"[Doppelganger] {path}: not found directly, fallback load_package took {1000 * (time.perf_counter() - _tl):.0f} ms")
            rooting.after_fallback_load(path.split(".")[-1])
        try:
            found = unrealsdk.find_object(cls, path)
        except Exception:
            found = None
        if found is not None:
            return found
    return None


SUMMON_GRAPH_NODE = "GD_Doppelganger_Skills.Action.ActionSkill_DeathTrap.BehaviorProviderDefinition_15.Behavior_SpecialMove_10"
_summon_wiring_checked = False


def _is_digijack_pawn(pawn) -> bool:
    try:
        return pawn is not None and pawn.AIClass is not None and "CharClass_DigiJack" in pawn.AIClass._path_name()
    except Exception:
        return False


_damage_logged = 0


@hook("WillowGame.WillowAIPawn:TakeDamage", Type.PRE)      # WillowAIPawn overrides TakeDamage: a WillowPawn hook never sees a clone
def _diag_take_damage(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("digijack._diag_take_damage")
    """Damage diagnostics: what damages a Digi-Jack (first 40 hits per session), so enemy fire is visible in the log.
    Also the Accountability bridge: TPS raised OzOnFriendlyDamaged on the master's skills for every hit a Digi-Jack took."""
    global _damage_logged
    if not _is_digijack_pawn(obj):
        return
    try:
        with using_clone(obj):
            skills.on_clone_damaged(obj, float(args.Damage), args.InstigatedBy)
    except Exception:
        unrealsdk.logging.error("[Doppelganger] skills.on_clone_damaged failed: " + traceback.format_exc().splitlines()[-1])
    if _damage_logged >= 40:
        return
    _damage_logged += 1
    try:
        diag.info(f"[Doppelganger] diag: clone {obj.Name} takes {args.Damage:.1f} from {args.InstigatedBy} "
                               f"(pawn {args.InstigatedBy.Pawn if args.InstigatedBy is not None else None}); health {obj.GetHealth():.0f}/{obj.GetMaxHealth():.0f}")
    except Exception as e:  # noqa: BLE001
        diag.info(f"[Doppelganger] diag: TakeDamage on {obj} (unreadable: {e!r})")


@hook("WillowGame.WillowAIPawn:Died", Type.PRE)
def _diag_died(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("digijack._diag_died")
    # An enemy killed by a Digi-Jack counts as Jack's kill in TPS (kill skills, Best Foot
    # Forward, Jack's Cache); BL2 credits pet kills to nobody's skills.
    if not _is_digijack_pawn(obj):
        try:
            killer = args.Killer
            kp = killer.Pawn if killer is not None else None
            ours = kp is not None and _is_digijack_pawn(kp)
            owner = None
            if ours:
                owner = key_for_clone(kp)
                with _using(owner):
                    skills.on_clone_killed(obj, kp)
            elif _is_clone_controller(killer):
                ours = True
                owner = _clone_controller_owner(killer)
                with _using(owner):
                    skills.on_clone_killed(obj, None)
            # the engine credits Jack itself while the killer still has a pet pawn with a master (WillowAIPawn.Died)
            engine_credits = kp is not None and getattr(kp, "PlayerMasterPRI", None) is not None
            if ours and not engine_credits:
                _credit_orphan_kill(obj, owner)
        except Exception:
            unrealsdk.logging.error("[Doppelganger] clone-kill bridge failed: " + traceback.format_exc().splitlines()[-1])
        try:
            skills.on_enemy_died(obj)          # Compound Interest's counter must not outlive the enemy
        except Exception:
            unrealsdk.logging.error("[Doppelganger] enemy-death cleanup failed: " + traceback.format_exc().splitlines()[-1])
        return
    try:
        diag.info(f"[Doppelganger] diag: {obj} DIED: killer={args.Killer} type={args.DamageType} "
                               f"health {obj.GetHealth():.1f}/{obj.GetMaxHealth():.1f} at {_game_now() - (_started_time or 0):.2f}s after cast")
    except Exception as e:  # noqa: BLE001
        diag.info(f"[Doppelganger] diag: Died on {obj} (unreadable: {e!r})")


_health_sample_at = 0.0
LOG_HEALTH_SAMPLES = False      # a "diag ...s: clone+1=..." line every second while the skill runs (off: performance pass 2026-09-15)


def _diag_sample_health(now: float) -> None:
    """Every 0.25 s for the first 6 s of a cast: health of the native pawn and every tracked clone."""
    global _health_sample_at
    if _started_time is None or now < _health_sample_at:
        return
    _health_sample_at = now + (0.25 if now - _started_time < 6.0 else 1.0)     # dense for the first 6 s, then once a second
    parts = []
    pawns = []
    try:
        if _action_skill is not None and _action_skill.DeathTrap is not None:
            pawns.append(("native", _action_skill.DeathTrap))
    except Exception:
        pass
    for entry in list(_clones):
        pawns.append((f"clone{entry['side']:+.0f}", _resolve_pawn(entry["path"])))
    for label, pawn in pawns:
        if pawn is None:
            parts.append(f"{label}=gone")
            continue
        try:
            parts.append(f"{label}={pawn.GetHealth():.0f}/{pawn.GetMaxHealth():.0f} phys={int(pawn.Physics)} dead={bool(pawn.bIsDead) if hasattr(pawn, 'bIsDead') else '?'}")
        except Exception as e:  # noqa: BLE001
            parts.append(f"{label}=? ({e!r})")
    if parts:
        diag.info(f"[Doppelganger] diag {now - _started_time:.2f}s: " + "  ".join(parts))


def _lap(label: str, t0: float) -> float:
    """Log a cast-path step that took noticeable wall time (hitch hunting); returns now, so laps chain."""
    now = time.perf_counter()
    dt = now - t0
    if dt >= 0.01:
        diag.info(f"[Doppelganger] timing: {label} took {dt * 1000:.0f} ms")
    return now


def _check_summon_wiring() -> None:
    """Log once per session which special move the skill graph's cast node plays (package v9: SpecialMove_Summon)."""
    global _summon_wiring_checked
    if _summon_wiring_checked:
        return
    _summon_wiring_checked = True
    try:
        node = _find_object_any(SUMMON_GRAPH_NODE)
        current = node.SpecialMove if node is not None else None
        path = current._path_name() if current is not None else None
        if path != PLAYER_SUMMON_SM:
            unrealsdk.logging.warning(f"[Doppelganger] cast node {SUMMON_GRAPH_NODE} plays {path}; expected {PLAYER_SUMMON_SM} (package older than v9?)")
        else:
            diag.info(f"[Doppelganger] cast animation: graph node -> {path}")
    except Exception:
        unrealsdk.logging.error("[Doppelganger] cast wiring check failed: " + traceback.format_exc())


def _play_special_move(pawn: UObject | None, path: str, rate: float = 1.0, label: str = "") -> float | None:
    """SpecialMoveComponent.Play(TPS definition) on a pawn; returns the duration the engine reports."""
    if not USE_SPECIAL_MOVES or pawn is None:
        return None
    sm = _find_object_any(path)
    if sm is None:
        diag.info(f"[Doppelganger] special move {label or path}: not in the file, skipped")
        return None
    try:
        comp = pawn.SMComponent          # GearboxPawn.SMComponent (SpecialMoveComponent)
        if comp is None:
            diag.info(f"[Doppelganger] special move {label}: {pawn} has no SMComponent")
            return None
        try:
            current = comp.GetCurrent()
        except Exception:
            current = None
        duration = comp.Play(NewSMD=sm, PlayRateScale=rate, Duration=0.0, CallbackName="None", CallbackObject=None, Data=None)
        diag.info(f"[Doppelganger] special move {label or path} on {pawn}: was {current}, Play -> {duration}")
        return duration
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] special move {label or path} failed:" + chr(10) + traceback.format_exc())
        return None


_deathtrap_ai_retargeted: bool | None = None   # None = not tried yet


def _retarget_deathtrap_ai_anims() -> bool:
    """
    Point Deathtrap's spawn/despawn AI actions at TPS's Digi-Jack definitions
    (see DEATHTRAP_AI_RETARGET). Once per session; returns True when the
    spawn action now plays DigiJack_Summon itself.
    """
    global _deathtrap_ai_retargeted
    if _deathtrap_ai_retargeted is not None:
        return _deathtrap_ai_retargeted
    _deathtrap_ai_retargeted = False
    if not USE_SPECIAL_MOVES:
        return False
    done = 0
    for action_name, sm_path in DEATHTRAP_AI_RETARGET.items():
        action = _find_object_any(f"{DEATHTRAP_AI_DEF}.{action_name}", "Action_PlayCustomAnimation")
        sm = _find_object_any(sm_path)
        if action is None or sm is None:
            diag.info(f"[Doppelganger] AI retarget {action_name}: action={action} move={sm}; skipped")
            continue
        try:
            was = action.SpecialMove
            action.SpecialMove = sm
            diag.info(f"[Doppelganger] AI retarget {action_name}: {was} -> {sm}")
            done += 1
            if action_name == "Action_PlayCustomAnimation_2":
                _deathtrap_ai_retargeted = True
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] AI retarget {action_name} failed: " + traceback.format_exc())
    return _deathtrap_ai_retargeted


_dialog_bound: bool | None = None
_dialog_last_attempt = 0.0
_dialog_verified_at = 0.0
DIALOG_VERIFY_SECONDS = 5.0


def _player_body_bound() -> bool:
    """Is the player body class still pointing at Jack's group? A purge and reload of the streaming
    package (a map change while nothing rooted it) brings back the cooked objects with Gaige's group,
    and the pawn spawned from them stayed silent although the binding had been logged (2026-09-17)."""
    body_path, (group_path, _) = next(iter(JACK_DIALOG.items()))
    body = _find_object_any(body_path, "BodyClassDefinition")
    group = _find_object_any(group_path, "GearboxDialogGroup")
    if body is None or group is None:
        return False
    try:
        return any(g is not None and g._path_name() == group._path_name() for g in body.DialogGroups)
    except Exception:  # noqa: BLE001
        return False


def _jack_in_session(controller: UObject) -> bool:
    """The local player is Jack, or another player in this game is (a co-op client hears the host's
    lines only once its own body class carries his group, 2026-09-17)."""
    try:
        if is_doppelganger(controller):
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        for pri in controller.WorldInfo.GRI.PRIArray:
            name_id = pri.CharacterNameIdDef if pri is not None else None
            if name_id is not None and str(name_id.CharacterName) == "Jack":
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _bind_jack_dialog(controller: UObject | None = None) -> bool:
    """
    Point the body classes at Jack's dialog groups / name tags / breathing
    loops (JACK_DIALOG). Retried now and then until the imported objects exist;
    True once the player body speaks with Jack's group. With a controller it
    only acts for our own character (the tick calls it before any cast).
    """
    global _dialog_bound, _dialog_last_attempt, _dialog_verified_at
    now = time.monotonic()
    if _dialog_bound:
        # the verification is two find_objects and a property read; from the tick that was every
        # frame (doppelperf, 2026-09-25). A purge-and-reload is what it guards against, and that
        # cannot happen more than once in a few seconds.
        if now - _dialog_verified_at < DIALOG_VERIFY_SECONDS:
            return True
        _dialog_verified_at = now
        if _player_body_bound():
            return True
    if now - _dialog_last_attempt < 5.0:
        return False
    _dialog_last_attempt = now
    if controller is not None and not _jack_in_session(controller):
        return False
    bound = 0
    for body_path, (group_path, name_path) in JACK_DIALOG.items():
        body = _find_object_any(body_path, "BodyClassDefinition")
        group = _find_object_any(group_path, "GearboxDialogGroup")
        if body is None or group is None:
            if _dialog_bound is None:
                diag.info(f"[Doppelganger] dialog: {body_path} -> {group_path}: body={body} group={group}; not bound")
            continue
        try:
            body.DialogGroups = [group]
            name_tag = _find_object_any(name_path, "WillowDialogNameTag")
            if name_tag is not None:
                body.DialogName = name_tag
            if body_path.endswith("BodyClass_Mechromancer"):
                _apply_breathing(body)
                menu = _find_object_any(JACK_MENU_SELECT, "AkEvent")
                if menu is not None:
                    try:
                        body.MenuSelectDialog = menu
                    except Exception:
                        pass
                bound += 1
            else:
                # Deathtrap's body class carries its own pain VO line; the
                # DigiJack group's React_Pain event covers pain now (as in TPS)
                try:
                    for line in body.PainDialogLines:
                        line.AkEvent = None
                except Exception:
                    pass
            if not body_path.endswith("BodyClass_Mechromancer") and CLONE_GROUP_DISABLE_TAGS:
                disabled = 0
                try:
                    for event in group.DialogEvents:
                        tag = event.Tag
                        if tag is not None and str(tag.Name).startswith(CLONE_GROUP_DISABLE_TAGS) and event.bEnabled:
                            event.bEnabled = False
                            disabled += 1
                except Exception:
                    unrealsdk.logging.error("[Doppelganger] dialog: disabling clone death lines failed: " + traceback.format_exc())
                if disabled:
                    diag.info(f"[Doppelganger] dialog: {group.Name}: disabled {disabled} death event(s)")
            diag.info(f"[Doppelganger] dialog: {body_path.split('.')[-1]} -> {group.Name} / {name_tag.Name if name_tag is not None else None}")
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] dialog: binding {body_path} failed: " + traceback.format_exc())
    _dialog_bound = bound > 0
    return _dialog_bound


_deathtrap_sounds_done = False


CLONE_BODY_DEATH_BPD = "GD_Quince_JackClone.Death.BodyDeath_DigiJack.BehaviorProviderDefinition_6"
CLONE_BODY_DEATH_SILENCE = (("Behavior_SpawnParticleSystem_3", "ParticleEffect"), ("Behavior_PostAkEvent_5", "Event"))
_clone_body_death_silenced = False


def _silence_clone_body_death() -> None:
    """
    BodyDeath_DigiJack's OnPlayDeathPizazz spawns PS_DigiJacks_DeRez + the death sound on
    every engine death of a Digi-Jack; including the native reference pawn retired at
    cast (the "death burst on summon", 2026-09-14) and on top of our own burst on real
    deaths. Null the two nodes' assets; _play_death_burst is the one burst. Once per
    session (the flag resets with the other package edits after a reload).
    """
    global _clone_body_death_silenced
    if _clone_body_death_silenced:
        return
    done = 0
    for node, prop in CLONE_BODY_DEATH_SILENCE:
        obj = _find_object_any(f"{CLONE_BODY_DEATH_BPD}.{node}")
        if obj is None:
            continue
        try:
            setattr(obj, prop, None)
            done += 1
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] silencing {node}.{prop} failed: " + traceback.format_exc().splitlines()[-1])
    if done == len(CLONE_BODY_DEATH_SILENCE):
        _clone_body_death_silenced = True
    diag.info(f"[Doppelganger] clone body death: {done}/{len(CLONE_BODY_DEATH_SILENCE)} pizazz nodes silenced")


def _silence_deathtrap_sounds() -> None:
    """Retarget every Behavior_PostAkEvent under GD_Doppelganger_DeathTrap (see DEATHTRAP_SOUND_RETARGET); once per session."""
    global _deathtrap_sounds_done
    if _deathtrap_sounds_done:
        return
    changed = 0
    kept = 0
    try:
        nodes = [n for n in unrealsdk.find_all("Behavior_PostAkEvent") if n._path_name().startswith("GD_Doppelganger_DeathTrap.")]
    except Exception:
        unrealsdk.logging.error("[Doppelganger] deathtrap sounds: scan failed: " + traceback.format_exc())
        return
    if not nodes:
        return              # package not resident yet; try again next time
    for node in nodes:
        try:
            event = node.Event
            if event is None:
                continue
            replacement = DEATHTRAP_SOUND_RETARGET.get(str(event.Name))
            new_event = _find_object_any(replacement, "AkEvent") if replacement else None
            if replacement and new_event is None:
                kept += 1
                continue
            node.Event = new_event
            changed += 1
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] deathtrap sounds: {node} failed: " + traceback.format_exc())
    _deathtrap_sounds_done = True
    diag.info(f"[Doppelganger] deathtrap sounds: {changed} PostAkEvent node(s) retargeted/silenced, {kept} kept (replacement missing)")


_cfx_counter = 0


def _effect_coordinator():
    """The level's WillowEffectCoordinator (WillowGlobals.GetEffectCoordinator())."""
    try:
        for obj in unrealsdk.find_all("WillowEffectCoordinator"):
            if "Default__" not in obj._path_name():
                return obj
    except Exception:
        pass
    return None


def _apply_coordinated_effect(pawn: UObject | None, effect_path: str, enable: bool = True, label: str = "") -> bool:
    """
    Run a CoordinatedEffectDefinition on a pawn the way the game's own graphs
    do: a Behavior_CoordinatedEffect applied to the pawn as its context. The
    result is verified against the coordinator (HasEffect); if the behaviour
    route did not register it, the effect is pushed on the coordinator
    directly. Returns True only when the coordinator reports it running.
    """
    global _cfx_counter
    if not USE_COORDINATED_EFFECTS or pawn is None:
        return False
    effect = _find_object_any(effect_path, "CoordinatedEffectDefinition")
    if effect is None:
        if diag.enabled:
            diag.info(f"[Doppelganger] coordinated effect {label or effect_path}: not found, skipped")
        return False
    coord = _effect_coordinator()

    def running():
        try:
            return bool(coord.HasEffect(Target=pawn, TheDefinition=effect, EffectOwner=pawn)) if coord is not None else None
        except Exception:
            return None

    try:
        _cfx_counter += 1
        beh = unrealsdk.construct_object("Behavior_CoordinatedEffect", pawn, f"DoppelCfx_{_cfx_counter}", 0, None)
        beh.Effect = effect
        beh.Status = 0 if enable else 1          # CHANGE_Enable / CHANGE_Disable
        beh.ApplyBehaviorToContext(
            ContextObject=pawn, SelfObject=pawn, MyInstigatorObject=pawn, OtherEventParticipantObject=None,
            KernelInfo=unrealsdk.make_struct("BehaviorKernelInfo"), EventData=unrealsdk.make_struct("BehaviorParameters"),
        )
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] coordinated effect {label or effect_path} behaviour failed:" + chr(10) + traceback.format_exc())
    state = running()
    if not enable:
        if diag.enabled:
            diag.info(f"[Doppelganger] coordinated effect {label or effect_path} disable -> {pawn}")
        return True
    if state is None:
        if diag.enabled:
            diag.info(f"[Doppelganger] coordinated effect {label or effect_path} -> {pawn} (coordinator {coord}: cannot verify)")
        return True
    if state:
        if diag.enabled:
            diag.info(f"[Doppelganger] coordinated effect {label or effect_path} -> {pawn}: running (behaviour route)")
        return True
    # behaviour route did nothing: push it on the coordinator ourselves
    try:
        duration = coord.PushEffect(Target=pawn, TheDefinition=effect, EffectOwner=pawn, StartingPercent=0.0,
                                    IgnoreInstanceData="None", bViaReplication=False, EffectCompleteDelegate=None)
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] coordinated effect {label or effect_path} PushEffect failed:" + chr(10) + traceback.format_exc())
        duration = None
    state = running()
    if diag.enabled:
        diag.info(f"[Doppelganger] coordinated effect {label or effect_path} -> {pawn}: behaviour route NOT running; PushEffect -> {duration}, running={state}")
    return bool(state)


def _apply_digijack_materials(pawn: UObject) -> None:
    """What `doppelmatswap` did by hand: the Digi-Jack instances on body and head."""
    if not DIGIJACK_MATERIALS_ON_SPAWN:
        return
    _force_effect_textures_resident()
    body = _find_material_instance(DIGIJACK_ASSETS["body_material"][1])
    head = _find_material_instance(DIGIJACK_ASSETS["head_material"][1])
    for comp_name, mic in (("Mesh", body), ("HeadMesh", head)):
        try:
            comp = getattr(pawn, comp_name, None)
            if comp is None or mic is None:
                if diag.enabled:
                    diag.info(f"[Doppelganger] digijack material skipped: {comp_name} comp={comp} mic={mic}")
                continue
            comp.SetMaterial(ElementIndex=0, Material=mic)
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] digijack material on {comp_name} failed:" + chr(10) + traceback.format_exc())
    # The wrist lasers are StaticMeshComponents instanced from BodyClass_DigiJack's
    # composition; they have no property on the pawn, so find them by mesh name.
    laser = _find_material_instance(DIGIJACK_ASSETS["laser_material"][1])
    if laser is None:
        return
    try:
        comps = list(pawn.AllComponents)
    except Exception:
        comps = []
    for comp in comps:
        try:
            mesh = comp.StaticMesh
            if mesh is not None and "WristLaser" in mesh.Name:
                comp.SetMaterial(ElementIndex=0, Material=laser)
        except Exception:
            continue

# OFF for now, on purpose. Jack's body mesh will render in its bind pose
# without a compatible AnimTree, which is a fine first milestone for a clone
# that is meant to stand still anyway. The candidate here is the PLAYER anim
# tree off the same archetype (already proven bone-compatible with this
# skeleton, since the player wears it), but handing a player AnimTree to an
# AI pawn is exactly the kind of thing that has crashed this project before,
# so it gets its own test rather than riding along with the reskin.
# The real long-term target is TPS's own AnimTree_DigiJack_Holo +
# Anim_JackClone AnimSet, both of which live in Quince_Doppel_Streaming_SF.
# Now ON. Leaving the pawn's original DeathTrap AnimTree/AnimSets in place is
# not a neutral "no animation" state; it actively drives Jack's skeleton
# with Deathtrap's animation data, which is what bent the clones double in
# testing. So there are only two sane options, and this picks which: copy the
# player archetype's tree (bone-compatible with this skeleton, since the
# player wears it), or clear the anim data entirely for a clean bind pose.
COPY_JACK_ANIMTREE = True

# OFF until the rest of the reskin is confirmed, then flip this on its own.
# Jack's body mesh is headless; TPS's Pawn_DigiJack carries the head as a
# SEPARATE component (CustomSkeletalMeshComponent_130, Skel_Doppel_Head).
# BodyClass can't supply it here: characterslot.py shows the player's head
# arrives through the player-customization pipeline
# (CD_Doppelganger_Head_Default), which an AI pawn never runs. So the head has
# to be built and attached by hand; the same construct_object + attach
# pattern already proven on the wrist lasers, sourced from the live player
# pawn, which is wearing the correct head right now.
# ON now. Only the occasional clone ended up with a head via BodyClass
# assembly, which is not something we control; building the component
# explicitly is the deterministic route.
# BISECTION round 2: visuals half crashed, so it is reskin, head, or
# BodyClass. Head off as the single variable; it is a hand-built component
# attached to a spawned pawn, the exact pattern this project has seen crash
# the engine before. Stable -> the head is the fault; crash -> reskin/BodyClass.
ATTACH_DIGIJACK_HEAD = False

# The archetype now carries a HeadMesh (Pawn_DeathTrap.HeadMesh, a BL2-native
# CustomSkeletalMeshComponent), and the engine instances it on every clone
# with the right mesh and material; but never attaches it, so it is not
# rendered. TPS's WillowAIPawn does that itself at init; BL2's never had a
# reason to. This is NOT the runtime-built head that crashed: that component
# was constructed by us from the player's live head. This one is engine-made
# and engine-owned; we only add the attach + parent calls the engine skipped.
ATTACH_ARCHETYPE_HEAD = True

# Real Digi-Jacks have no floating title over them in TPS; they read as
# ordinary NPCs, showing name and health only when you actually look at them.
# The permanent nameplate is Deathtrap behaviour (so you can always find him),
# and bHideInfoOnHud is what this mod has been explicitly setting to False to
# keep it. Flip it.
# False; matching the live TPS Digi-Jack (bHideInfoOnHud = False there). This
# flag governs the LOOK-AT name/health readout, not the floating tag; setting it
# True is what removed the health bar. The floating tag is Behavior_ToggleNPCAlly
# in the skill graph, which TPS's graph simply never calls.
HIDE_CLONE_NAMEPLATE = False

# The permanent floating tag is drawn from MasteredDisplayName, the pet name
# format ("%s's %n" -> "<player>'s Digi-Jack"); not from bHideInfoOnHud,
# which is set True and changes nothing. Real Digi-Jacks read as ordinary
# NPCs, so blank it; the look-at readout comes from elsewhere and should
# survive. Set to None to restore Deathtrap's always-visible tag.
# REVERTED to None (leave it alone). Blanking it did the opposite of what was
# wanted: the floating tag stayed and the look-at name/health readout went
# away, so this string feeds the readout, not the tag.
CLONE_MASTERED_DISPLAY_NAME = None

# The persistent floating marker is what BL2 draws over a PET, and PlayerMaster
# (the owning controller) is what makes a pawn one; it is the only remaining
# property on the pawn that could govern it, with bHideInfoOnHud already True
# and CurrentNameTag already None. PlayerMasterPRI is deliberately KEPT: that
# is what TPS's own OzDoppelgangingActionSkill sets for ownership and damage
# attribution, and it is a different field from the one the HUD keys off.
# REVERTED. Clearing PlayerMaster removed only the "<player>'s" prefix from
# the floating tag and killed the look-at name/health readout; so it is not
# the tag's switch, and the readout needs it. Whatever suppresses the tag on a
# real Digi-Jack is something else, to be found by diffing a live TPS clone
# against ours (tpsclone / doppelclone).
CLEAR_PLAYER_MASTER = False

# Damage numbers: BL2 shows floating damage for a player's OWN damage and for
# pets credited to that player through the pawn's PlayerMaster (the owning
# controller; UpdatePlayerMaster() derives it from Owner, which we never call).
# TPS's skill sets only PlayerMasterPRI, but BL2's Deathtrap carries both.
# Test build 2026-09-13: point PlayerMaster at the player controller as well.
SET_PLAYER_MASTER = True

# Suicide() routes a clone through the engine's real death pipeline; death
# animation, death behaviours and death audio. It existed only because nothing
# else removed the floating nameplate; HIDE_CLONE_NAMEPLATE handles that now,
# so the pipeline buys nothing and carries every risk inside it.
USE_SUICIDE_ON_CLEANUP = False

# DIAGNOSTIC. "hide" retires a clone without ever calling Destroy(); it is
# hidden, unpossessed, unregistered from allegiance, and simply left in the
# world. Set to "destroy" for normal behaviour.
#
# The point is to partition the problem rather than guess again: four separate
# cleanup fixes have not moved the crash, it always lands right after the
# Destroy() calls, and the stack has no Python frames; so the question worth
# answering is whether destruction is involved at all. If "hide" is stable,
# it is; if it still crashes, the cause is in the spawn setup and only shows
# at teardown, and the next move is stripping the spawn path back.
CLONE_RETIRE_MODE = "destroy"

# Build clones from Gaige's untouched Pawn_DeathTrap instead of our renamed
# copy. Their AIClass is assigned explicitly afterwards either way, so they
# still behave as Digi-Jacks; this only changes which archetype they are
# stamped from, for ruling out damage done by the package rename.
# ON for this test. Before the package renames the clones worked; after, they
# crash at skill end. Building them from Gaige's UNTOUCHED archetype instead of
# our renamed copy is the direct A/B: if this is stable, the renamed package is
# the problem (most likely a reference the rename missed, still pointing into
# GD_Tulip_DeathTrap and producing a pawn stitched from two packages).
PREFER_VANILLA_ARCHETYPE = False

_reskinned_pawns: set[str] = set()
_dropped_pawns: set[str] = set()
_head_counter = 0
_dumped_spawn_behaviors = False
_logged_deferred_time = False
_logged_trace_shape = False
_dumped_hud_flags = False
_logged_archetype_head = False

# Pawns waiting to be destroyed on a later tick. OnActionSkillEnded runs inside
# the engine's own skill-teardown call stack, and destroying actors from there
# crashed the game on skill end; the same hazard this file already documents
# for Destroy()/UnPossess() inside a native TakeDamage->Die() stack. Our own
# logs all completed before the crash, so nothing we called failed; the damage
# was done to the native code that resumed afterwards. Queue instead, and drain
# from PlayerTick, which is our own stack and safe.
_pending_cleanup: list[str] = []
_initial_spawns = 0
_spawn_serial = 0            # spawns this activation: the first one is Promote the Ranks' guaranteed badass
_start_time_logged = False
_last_live_start = 0.0
_badass_paths: set[str] = set()     # clone paths spawned as Promote the Ranks badasses (red tint)
_hud_bar_enabled = False
_hud_tick_failed = False
_last_frame_delta = 0.0
_spawn_failures = 0
_cached_balance_fields: dict | None = None
_dumped_name_state = False

_active = False
_pc: UObject | None = None
_pc_path: str | None = None    # the last caster's controller path (co-op: a joined Jack casts on the host)
_live_pc: UObject | None = None    # the controller from the last PlayerTick; see _game_now
_action_skill: UObject | None = None
_bar_hidden_until = 0.0


def _player_body(pc: UObject | None) -> UObject | None:
    """The player's own pawn for the action-skill HUD calls: the driver while in a vehicle or turret,
    where pc.Pawn is the vehicle and has no NotifyHUDOfEnableActionSkill (the skill ended while the
    player was in a car and the bar-off call failed, 2026-09-27)."""
    return characterslot.character_pawn(pc) if pc is not None else None


def hide_duration_bar(seconds: float) -> None:
    """Take the action-skill duration bar off the HUD for a moment (Leadership's revive message
    draws in the same spot and the bar covered it); the tick re-enables it afterwards."""
    global _hud_bar_enabled, _bar_hidden_until
    _bar_hidden_until = _game_now() + seconds
    if _action_skill is None:
        return
    try:
        # whatever the mod's flag says (the HUD re-shows the bar on its own after FFYL: the
        # flag read "off" while the bar was up, 2026-09-14), disable and let the tick re-enable
        body = _player_body(_pc)
        if body is not None:
            body.NotifyHUDOfEnableActionSkill(Skill=_action_skill, bEnable=False)
        _hud_bar_enabled = False
    except Exception:
        unrealsdk.logging.error("[Doppelganger] hide_duration_bar failed: " + traceback.format_exc().splitlines()[-1])
# Wall-clock timestamp (time.monotonic()) of the last lifecycle tick, not an
# accumulated DeltaTime sum; confirmed in-game that decay was running
# roughly twice as fast as the intended rate. BL2 runs as a listen-server
# internally even offline; if WillowPlayerController:PlayerTick ever fires
# more than once per real frame, summing args.DeltaTime across those calls
# would reach TICK_INTERVAL twice as fast as real time actually elapsed.
# Gating on an actual timestamp sidesteps that regardless of cause.
_last_tick_time: float | None = None
_last_decay_apply_time: float | None = None
_last_spawn_attempt_time: float | None = None
# Wall-clock timestamp (time.monotonic()) of when the skill started, used to
# gate the second clone's spawn delay; replaces a per-tick accumulator for
# the same reason as _last_tick_time above.
_started_time: float | None = None

# Our own Python-managed clones: {"pawn": UObject, "side": float} per entry,
# so a replacement respawns on the same side its predecessor held. Replaces
# the old single _second_clone slot; now that the native pawn's death no
# longer ends the skill, we have to be able to own BOTH clones.
# Entries are {"path": str, "side": float}; a PATH, never a live reference.
#
# Holding UObject references across frames is what has been crashing the game.
# A clone can stop existing between our ticks (killed by an enemy, cleaned up
# by the engine, garbage collected), and a stale pointer looks fine right up
# until something reads a property off it; at which point the crash lands
# inside pyunrealsdk's own property conversion, exactly as the last crash stack
# shows (_cast_to_ffield / _enum_as_py_enum under PyEval_EvalFrameDefault). No
# try/except can catch that; it is a hard native fault, which is also why every
# run logged zero Python errors and died anyway.
#
# Resolving by path each time we need the pawn fixes it at the root: the object
# lookup fails cleanly once the object is gone, instead of handing back memory
# that used to be a pawn.
_clones: list[dict] = []
_dumped_next_tick_physics = 0  # ticks of physics-trajectory logging remaining

# Duration state. The controller reports a real GetActionSkillDuration() of
# 40.0 while its ActionSkillTime sits at -1.0 and every entry in
# ActionSkillTimers is stopped (bIsRunning=False, Delay=0, EventTime=0); the
# duration VALUE exists, nothing is counting it down. That is a single root
# cause for both the missing HUD bar and the skill running forever, so drive
# it from here instead of hoping the native timers start.
_skill_duration: float | None = None
_duration_expired = False
_set_action_skill_time_failed = False
_skill_has_deathtrap = False
# Facing at the moment the skill was cast. Placement has to use this rather
# than a live read, because the native pawn is repositioned a tick or two
# later, by which point the player may have turned.
_cast_yaw: float | None = None
_repositioned_native = False
_cached_archetype: UObject | None = None
_archetype_lookup_failed = False

# Cached once from the live native DeathTrap pawn; see module docstring.
_cached_mesh_component: UObject | None = None
_cached_max_health: float | None = None
_cached_pool_manager: UObject | None = None
_cached_ai_class: str | None = None       # path of the reference AIClassDefinition
_cached_collision_values: dict | None = None
_cached_actor_class: UObject | None = None

# Incremented every _get_mesh_template() call; see that function for why.
_template_counter = 0

# --- TEMPORARY diagnostics, remove once the lifecycle is confirmed working ---
_DEBUG = False
_heartbeat_accum = 0.0
_started_call_count = 0
_dumped_reference_turret = False
_dumped_health_pool = False
# -------------------------------------------------------------------------


def _distance(a: WrappedStruct, b: WrappedStruct) -> float:
    return math.sqrt((a.X - b.X) ** 2 + (a.Y - b.Y) ** 2 + (a.Z - b.Z) ** 2)


def _game_now() -> float:
    """
    The GAME clock (WorldInfo.TimeSeconds): frozen while paused, scaled by
    time dilation. Everything the skill times; duration, health decay,
    spawn stagger, the hologram pulse; runs on this. time.monotonic() kept
    the skill running through the inventory screen and ignored the Commander
    mod's game-speed changes (the native duration honoured them, the decay
    did not).
    """
    # Off the controller the engine ticked last, not the one cached when the skill started. Both
    # are the same object in play; they differ for the frames after a save and quit, where the
    # cached one has been freed with its world and reading through it is an access violation that
    # the except below cannot catch (2026-09-23).
    global _gnow_memo
    memo = _gnow_memo
    if memo is not None and memo[0] == _frame_token and time.perf_counter() - memo[1] < 0.1:
        return memo[2]
    try:
        value = float((_live_pc or _pc).WorldInfo.TimeSeconds)
    except Exception:
        return time.monotonic()
    _gnow_memo = (_frame_token, time.perf_counter(), value)
    return value


# WorldInfo.TimeSeconds is two engine reads (~0.1 ms) and was read many times a frame (the tick, the lifecycle, the
# duration bar three times per update): the first read of a frame is kept for the rest of it. _frame_token moves at
# every PlayerTick; the 0.1 s wall-clock limit covers frames where it does not (menus, a paused game).
_frame_token = 0
_gnow_memo = None


def _same(a, b) -> bool:
    """Two UObjects are the same object (by address; never None == None)."""
    try:
        return a is not None and b is not None and a._get_address() == b._get_address()
    except Exception:  # noqa: BLE001
        return False


def _is_cast_skill(obj) -> bool:
    """The ActionSkill of the cast this file is running. In co-op every player's action skill fires these hooks on
    the host, and checking only `_active` let a joined player's skill end or tick the running cast (2026-10-06)."""
    return _active and _same(obj, _action_skill)


# --- one cast record per Jack (co-op phase 2, 2026-10-06) ----------------------------------------------------------
# Every Jack's action skill runs on the host, and this file kept ONE set of globals for "the cast", so only one Jack
# could cast at a time. Each Jack (keyed by his controller's path) now has his own record of the per-cast globals below
# (and of skills.py's). The record of whoever an event belongs to is loaded into the module globals before the existing
# code runs, and this machine's own player's record is loaded again after (_rest). Solo there is only one record, and
# every switch is a no-op. Shared: caches, logging, the clone-path dicts and queues that are a union by nature.
_CAST_DEFAULTS = {
    "_active": False, "_pc": None, "_pc_path": None, "_action_skill": None,
    "_last_tick_time": None, "_last_decay_apply_time": None, "_last_spawn_attempt_time": None, "_started_time": None,
    "_clones": list, "_skill_duration": None, "_duration_expired": False, "_set_action_skill_time_failed": False,
    "_skill_has_deathtrap": False, "_cast_yaw": None, "_repositioned_native": False,
    "_initial_spawns": 0, "_spawn_serial": 0, "_start_time_logged": False, "_last_live_start": 0.0,
    "_logged_deferred_time": False, "_hud_bar_enabled": False, "_hud_tick_failed": False, "_bar_hidden_until": 0.0,
    "_live_start_next": 0.0, "_live_start_value": 0.0, "_duration_next": 0.0, "_last_end_facts": dict,
    "_bar_clip": None, "_bar_last_frame": None, "_bar_failed": False, "_bar_disable_at": None,
    "_bar_ended_early": False, "_bar_disable_skill": None,
    "_end_deadline": None, "_early_end_refund": 0.0, "_end_began_at": None, "_end_sound_played": False,
    "_retire_paths": list, "_retire_started": None,
    "_refund_last_time": None, "_refund_window_part": 0.0, "_refund_window_start": None, "_refund_instant": 0.0,
    "_refund_paid": 0.0, "_refund_direction": 0, "_refund_rate_value": 0.0,
    "_coop_sent_at": 0.0,           # when this cast's clock last went to its (joined) caster
    # cached off the cast's own native DeathTrap (templates for its clones; nulled at its end)
    "_cached_mesh_component": None, "_cached_max_health": None, "_cached_pool_manager": None,
    "_cached_ai_class": None, "_cached_actor_class": None,
}
_SKILLS_CAST_DEFAULTS = {
    "_bolster_grade_at_start": 0, "_clone_deaths_this_cast": 0, "_clone_slot": 0,
    "_omm_used": False, "_omm_queue": list, "_omm_shot": dict, "_omm_notes": list,
    "_leadership_used": False, "_leadership_was_down": False,
    "_kill_skills_until": 0.0, "_kill_skill_probe_at": 0.0, "_kill_timer_seen": None,
    "_collab_pushed": None, "_collab_due": 0.0, "_collab_next": 0.0,
}
_coop_sent_at = 0.0
_casts: dict = {}               # controller path -> saved record (every Jack's but the loaded one)
_loaded_key: str | None = None  # whose record is in the globals now
_secondary = False              # the tick's per-cast pass for a record that is not this machine's player's


def _fresh(defaults: dict) -> dict:
    return {k: (v() if callable(v) else v) for k, v in defaults.items()}


def _capture() -> dict:
    g = globals()
    rec = {k: g[k] for k in _CAST_DEFAULTS}
    rec["__skills__"] = {k: getattr(skills, k) for k in _SKILLS_CAST_DEFAULTS}
    return rec


def _install(rec: dict) -> None:
    g = globals()
    for k in _CAST_DEFAULTS:
        g[k] = rec[k]
    for k, v in rec["__skills__"].items():
        setattr(skills, k, v)


def _record_live(rec: dict) -> bool:
    """Work left: the cast, its clones, its end and its refund (paid after the skill ends), its bar, a volley."""
    return bool(rec["_active"] or rec["_clones"] or rec["_end_deadline"] is not None or rec["_early_end_refund"]
                or rec["_refund_window_start"] is not None or rec["_bar_disable_at"] is not None or rec["_retire_paths"]
                or rec["__skills__"]["_omm_queue"])


def _switch(key: str | None) -> None:
    global _loaded_key
    if key == _loaded_key:
        return
    cur = _capture()
    if _record_live(cur):
        owner = _loaded_key or cur["_pc_path"]
        if owner:
            _casts[owner] = cur
    rec = _casts.pop(key, None) if key else None
    if rec is None:
        rec = _fresh(_CAST_DEFAULTS)
        rec["__skills__"] = _fresh(_SKILLS_CAST_DEFAULTS)
    _install(rec)
    _loaded_key = key


def _local_key() -> str | None:
    try:
        from mods_base import get_pc
        pc = get_pc()
        return pc._path_name() if pc is not None else None
    except Exception:  # noqa: BLE001
        return None


def _rest() -> None:
    """This machine's player's record back in the globals (what input, the HUD and the console act on)."""
    _switch(_local_key())


class _using:
    """with _using(key): the record of `key` loaded for the block, this machine's player's after."""

    def __init__(self, key):
        self.key = key

    def __enter__(self):
        if self.key:
            _switch(self.key)
        return self

    def __exit__(self, *exc):
        if self.key:
            _rest()
        return False


def using_key(key):
    return _using(key)


def _all_records() -> list:
    """(key, record) for every record, the loaded one as a live view."""
    out = [(_loaded_key, None)]
    out += list(_casts.items())
    return out


def _key_for_skill(obj) -> str | None:
    if _same(obj, _action_skill):
        return _loaded_key or _pc_path
    for k, rec in _casts.items():
        if _same(obj, rec["_action_skill"]):
            return k
    return None


def _key_for_clone_path(path: str) -> str | None:
    if not path:
        return None
    if any(e.get("path") == path for e in _clones):
        return _loaded_key or _pc_path
    for k, rec in _casts.items():
        if any(e.get("path") == path for e in rec["_clones"]):
            return k
    return None


def key_for_clone(pawn) -> str | None:
    try:
        return _key_for_clone_path(pawn._path_name()) if pawn is not None else None
    except Exception:  # noqa: BLE001
        return None


def using_clone(pawn):
    return _using(key_for_clone(pawn))


def all_clone_entries() -> list:
    """Every cast's clone entries (the shared watchdogs, projectile suppression and address sets)."""
    out = list(_clones)
    for rec in _casts.values():
        out.extend(rec["_clones"])
    return out


def any_cast_active() -> bool:
    return _active or any(rec["_active"] for rec in _casts.values())


def _other_casts_live() -> bool:
    return any(_record_live(rec) for rec in _casts.values())


def _cast_controller():
    """The loaded cast's controller, found by path (never a held object)."""
    if not _pc_path:
        return None
    try:
        return unrealsdk.find_object("WillowPlayerController", _pc_path)
    except Exception:  # noqa: BLE001
        return None


def _cast_is_local() -> bool:
    """The loaded cast is this machine's player's: only that one drives this machine's HUD bar."""
    return not _pc_path or _pc_path == _local_key()


def _prune_departed() -> None:
    """A Jack who left took his controller with him: his record's clones are dropped untouched, the record goes."""
    for k in list(_casts):
        try:
            gone = unrealsdk.find_object("WillowPlayerController", k) is None
        except Exception:  # noqa: BLE001
            gone = True
        if gone:
            rec = _casts.pop(k)
            n = len(rec["_clones"])
            unrealsdk.logging.info(f"[Doppelganger] co-op: {k.split('.')[-1]} left; {n} Digi-Jack reference(s) of his dropped")


# --- a client's own HUD bar, from the host's clock -----------------------------------------------------------------
_client_skill_path: str | None = None
_client_bar_on = False


def _on_client(pc) -> bool:
    try:
        return int(pc.WorldInfo.NetMode) == 3
    except Exception:  # noqa: BLE001
        return False


def _same_path(obj, path: str) -> bool:
    try:
        return obj is not None and obj._path_name() == path
    except Exception:  # noqa: BLE001
        return False


def _client_bar_begin(skill) -> None:
    global _client_skill_path
    try:
        _client_skill_path = skill._path_name()
    except Exception:  # noqa: BLE001
        _client_skill_path = None


def _client_bar_end(why: str) -> None:
    global _client_bar_on, _client_skill_path
    if _client_bar_on or _client_skill_path:
        try:
            from mods_base import get_pc
            if SKILL_END_SOUND and get_pc().Pawn is not None:
                _play_sound(get_pc().Pawn, SKILL_END_SOUND, "skill end", not_replicated=True)
        except Exception:  # noqa: BLE001
            pass
    if _client_bar_on:
        try:
            from mods_base import get_pc
            pc = get_pc()
            skill = unrealsdk.find_object("ActionSkill", _client_skill_path) if _client_skill_path else None
            body = _player_body(pc)
            if body is not None and skill is not None:
                body.NotifyHUDOfEnableActionSkill(Skill=skill, bEnable=False)
        except Exception:  # noqa: BLE001
            pass
    _client_bar_on = False
    _client_skill_path = None


def _client_bar_tick(pc) -> None:
    """On a client: the HUD bar of this player's cast, which runs on the host (coopnet.remote_clock)."""
    global _client_bar_on
    clock = coopnet.remote_clock()
    if clock is None:
        if _client_bar_on or _client_skill_path:
            if not coopnet.remote_cast_active():
                _client_bar_end("cast over")
        return
    total, remaining = clock
    fraction = max(0.0, min(0.99, (total - remaining) / total))
    try:
        pc.ActionSkillTime = fraction              # the native bar reads the fraction elapsed (see _drive_duration)
    except Exception:  # noqa: BLE001
        pass
    try:
        skill = unrealsdk.find_object("ActionSkill", _client_skill_path) if _client_skill_path else None
    except Exception:  # noqa: BLE001
        skill = None
    if not _client_bar_on and skill is not None:
        try:
            body = _player_body(pc)
            if body is not None:
                body.NotifyHUDOfEnableActionSkill(Skill=skill, bEnable=True)
                _client_bar_on = True
        except Exception:  # noqa: BLE001
            pass
    try:                                           # Jack's own bar clip, as _seek_bar_clip draws it for the host
        movie = pc.myHUD.HUDMovie
        clip = movie.GetVariableObject(Path=BAR_CLIP_PATH, Type=unrealsdk.find_class("GFxObject")) if movie is not None else None
        if clip is not None and clip.GetFloat(Member="_totalframes") >= 100:
            frame = 1 + int(round(min(1.0, (total - remaining) / total) * (BAR_DRAIN_FRAMES - 1)))
            if int(clip.GetFloat(Member="_currentframe")) != frame:
                clip.GotoAndStopI(frame=frame)
    except Exception:  # noqa: BLE001
        pass


def _coop_clock_tick() -> None:
    """On the host, for a joined Jack's running cast: his clock to his copy about once a second."""
    global _coop_sent_at
    if not _active or _pc is None or _cast_is_local():
        return
    now = time.monotonic()
    if now - _coop_sent_at < 1.0:
        return
    _coop_sent_at = now
    total = (_skill_duration if _skill_duration is not None else ACTION_SKILL_DURATION_FALLBACK) - SKILL_END_MARGIN
    coopnet.tell_cast(_cast_controller(), True, total, remaining_duration())


def _secondary_passes(obj, args) -> None:
    """The per-cast part of the tick for every other Jack's live record (co-op)."""
    global _secondary
    if not _casts:
        return
    _prune_departed()
    for key in list(_casts):
        if not _record_live(_casts.get(key) or {"_active": False, "_clones": [], "_end_deadline": None,
                                                "_early_end_refund": 0, "_refund_window_start": None,
                                                "_bar_disable_at": None, "_retire_paths": [],
                                                "__skills__": {"_omm_queue": []}}):
            _casts.pop(key, None)
            continue
        with _using(key):
            _secondary = True
            try:
                _on_tick_body(obj, args)
                try:
                    skills.cast_tick()
                except Exception:  # noqa: BLE001
                    unrealsdk.logging.error("[Doppelganger] co-op cast tick failed: " + traceback.format_exc().splitlines()[-1])
            finally:
                _secondary = False


def _on_server_start_skill(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):     # retired with phase 2 (not hooked)
    """One Jack's cast at a time until each Jack has his own cast state (co-op phase 2). Refused at the press - the
    call every player's action-skill key reaches the host with - like a skill on cooldown: no cooldown spent, nothing
    started. The guard in _on_started alone let the second Jack's skill start natively with nothing to run or end it,
    and it sat 'active' with a full bar for good (co-op test, 2026-10-06)."""
    return None


@hook("WillowGame.ActionSkill:OnActionSkillStarted")
def _on_started(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("digijack._on_started")
    try:
        key = args.TheController._path_name() if is_doppelganger(args.TheController) else None
    except Exception:  # noqa: BLE001
        key = None
    if key is None:
        return                              # another character's skill: not ours to touch
    if _on_client(args.TheController):
        # A joined Jack's cast runs on the host, which spawns his Digi-Jacks and replicates them. His own copy ran it
        # too and spawned a second pair only he could see (4 on his screen, 2 on the host's; co-op test 2026-10-06).
        # Here only the skill object is noted: his HUD bar runs from the host's clock (_client_bar_tick).
        _client_bar_begin(obj)
        _coop_look_tick(args.TheController, force=True)
        try:                                # the wrist-tap foley: the host's copy plays on his pawn and skips its owner
            if SKILL_START_SOUND and args.TheController.Pawn is not None:
                _play_sound(args.TheController.Pawn, SKILL_START_SOUND, "skill start", not_replicated=True)
        except Exception:  # noqa: BLE001
            pass
        return
    with _using(key):                       # the caster's own record (co-op phase 2)
        _on_started_body(obj, args)


def _on_started_body(obj: UObject, args: WrappedStruct) -> None:
    global _active, _pc, _action_skill, _started_call_count
    global _started_time, _last_decay_apply_time
    global _last_spawn_attempt_time
    global _skill_duration, _duration_expired, _skill_has_deathtrap
    global _cast_yaw, _repositioned_native
    # Hard gate: everything this file does is scoped to our own character.
    # Without this, every hook here also drove a real Gaige save's Deathtrap.
    # Another character's cast is not ours to touch: in co-op a joined Gaige's Deathtrap used to switch the running
    # Jack cast off here (2026-10-06).
    if not is_doppelganger(args.TheController):
        return

    was_active = _active
    _active = True
    _refund_reset()
    diag.info("[Doppelganger] cast: OnActionSkillStarted entered")
    try:
        characterslot.refresh_cooldown_pool()
    except Exception:
        unrealsdk.logging.error("[Doppelganger] cooldown pool refresh failed: " + traceback.format_exc().splitlines()[-1])
    _last_decay_apply_time = None
    _last_spawn_attempt_time = None
    # obj.MyWillowPC reads back None here; likely only gets populated inside
    # super.OnActionSkillStarted()'s own native body, which hasn't run yet at
    # PRE-hook time. The controller is already handed to us directly as a
    # function argument though, so use that instead.
    _pc = args.TheController
    global _pc_path
    try:
        _pc_path = _pc._path_name()     # the caster, found again by path (skills._cast_pc): never a held object
    except Exception:  # noqa: BLE001
        _pc_path = None
    _action_skill = obj
    _started_time = _game_now()
    coopnet.tell_cast(_pc, True)        # a joined caster's copy: his cast runs here, on the host (the clock follows)
    global _coop_sent_at
    _coop_sent_at = 0.0
    _t0 = time.perf_counter()
    _bind_jack_dialog()
    _silence_deathtrap_sounds()
    _silence_clone_body_death()
    dlcbundle.bind(quiet=True)      # events reloaded since the install-time sweep need their RequiredBank again
    _t = _lap("dialog+banks", _t0)
    diag.info("[Doppelganger] cast: dialog/sounds/banks bound")
    if skills.grade("PromotetheRanks", _pc) > 0:      # the first spawn is a badass: its archetype/balance must be resident by then
        _get_pawn_archetype(True)
        _find_object_any(BADASS_BALANCE_PATH, "AIPawnBalanceDefinition")
    try:
        if _pc.Pawn is not None:
            if SKILL_START_SOUND:
                _play_sound(_pc.Pawn, SKILL_START_SOUND, "skill start", not_replicated=_cast_is_local())
            _t = _lap("start sound", _t)
            if SKILL_START_LINE_TAG:
                _trigger_dialog(_pc.Pawn, SKILL_START_LINE_TAG, "skill start line")
    except Exception:
        unrealsdk.logging.error("[Doppelganger] skill start sound/line failed: " + traceback.format_exc())
    _t = _lap("start sound+line", _t)

    # Defensive: OnActionSkillEnded should always have cleared this already,
    # but if a fresh activation somehow starts with a stale clone still
    # tracked, clean it up rather than silently losing the reference and
    # leaking a live pawn in the world.
    _cleanup_all_clones("stale clones left over from a previous activation")
    _t = _lap("stale clone cleanup", _t)

    # Only DeathtrapActionSkill has a DeathTrap slot. Resolve that once here
    # rather than in the per-frame tick hook, which would otherwise eat an
    # AttributeError every frame for any other character's action skill.
    try:
        obj.DeathTrap
        _skill_has_deathtrap = True
    except Exception:
        _skill_has_deathtrap = False

    # Take over the duration ourselves (see _drive_duration).
    _duration_expired = False
    _skill_duration = None
    global _end_deadline
    _end_deadline = None
    try:
        duration = _pc.GetActionSkillDuration()
        if duration is not None and duration > 0:
            _skill_duration = duration
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] GetActionSkillDuration() failed:\n{traceback.format_exc()}")
    # The no-arg SetActionSkillTime() is presumably how the engine primes
    # ActionSkillTime from the skill's duration; it has never run for this
    # skill (the value sits at -1.0), so give it one chance to do its job
    # before we start writing the property by hand.
    try:
        _pc.SetActionSkillTime()
        diag.info(f"[Doppelganger] SetActionSkillTime() -> ActionSkillTime={_pc.ActionSkillTime}")
    except Exception:
        diag.info(f"[Doppelganger] SetActionSkillTime() (no args) rejected: {traceback.format_exc(limit=0).strip()}")
    _t = _lap("duration probe", _t)

    diag.info(
        f"[Doppelganger] skill started: duration={_skill_duration} "
        f"(fallback {ACTION_SKILL_DURATION_FALLBACK}), has_deathtrap={_skill_has_deathtrap}"
    )

    if not SKIP_STATE:
        _apply_shared_data()
    _t = _lap("apply shared data", _t)

    global _logged_deferred_time
    _logged_deferred_time = False
    _repositioned_native = False
    global _initial_spawns, _hud_bar_enabled, _hud_tick_failed, _spawn_serial, _start_time_logged, _bar_ended_early
    _initial_spawns = 0
    _spawn_serial = 0
    _start_time_logged = False
    _bar_ended_early = False
    try:
        skills.on_skill_start(_pc)
    except Exception:
        unrealsdk.logging.error("[Doppelganger] skills.on_skill_start failed: " + traceback.format_exc())
    _hud_bar_enabled = False
    _hud_tick_failed = False
    _bar_reset()
    if not _other_casts_live():             # another Jack's clones may be mid spawn-in (keyed by path: a union)
        _spawn_in_done.clear()
        _spawn_in_started.clear()
        _zero_applied.clear()
    _cast_yaw = None
    # Jack's own summon animation (arms + body, 1.0s) is played by the skill's
    # behaviour graph itself: ActionSkill_DeathTrap.BehaviorProviderDefinition_15
    # .Behavior_SpecialMove_10; the same Behavior_SpecialMove node TPS's
    # ActionSkill_SummonDigiJack graph uses; repointed in the package (v9,
    # upk_set_objref.py) from Gaige's SpecialMove_SummonDeathtrap_Master (anim
    # 'Summon_Robot', absent from Jack's animsets) to TPS's SpecialMove_Summon.
    # Playing it from here (PRE hook) was useless: the graph's node ran right
    # after and replaced it with the silent Gaige one. Just verify the wiring.
    _check_summon_wiring()
    _lap("skill start handler total", _t0)
    try:
        _cast_yaw = _pc.Rotation.Yaw if _pc.Rotation is not None else _pc.Pawn.Rotation.Yaw
    except Exception:
        _cast_yaw = None

    # Place the native pawn. Previously this was a UPK edit that had to be
    # re-swapped by hand every iteration; SpawnLocOffset turns out to be
    # writable live, which both removes that round-trip and settles the
    # question of whether the field is read at all; zeroing it in the file
    # visibly moved the native pawn from in front of the player to behind
    # them, so it IS an input, just one the engine also overwrites afterwards
    # (which is why reading it back later looked like it had been ignored).
    _apply_native_spawn_offset()

    if _DEBUG:
        _started_call_count += 1
        diag.info(
            f"[Doppelganger] OnActionSkillStarted call #{_started_call_count} "
            f"(was_active={was_active}, skill={obj}, class={obj.Class.Name})"
        )


@hook("WillowGame.ActionSkill:OnActionSkillEnded")
def _on_ended(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("digijack._on_ended")
    if _client_skill_path and _same_path(obj, _client_skill_path):
        _client_bar_end("skill ended")
    key = _key_for_skill(obj)
    if key is None:
        return
    with _using(key):
        _on_ended_body(obj, args)


def _on_ended_body(obj: UObject, args: WrappedStruct) -> None:
    global _active, _action_skill
    global _cached_mesh_component, _cached_ai_class, _cached_actor_class, _cached_pool_manager
    if not _is_cast_skill(obj):
        # Not our skill; e.g. a real Gaige save's Deathtrap ending, or another co-op player's action skill. Touching
        # anything here would clean up pawns we never spawned.
        return
    _active = False
    _action_skill = None
    coopnet.tell_cast(_pc, False)
    try:
        skills.on_skill_end(_pc)            # Leadership listens for TPS's OzOnActionSkillEnd
    except Exception:
        unrealsdk.logging.error("[Doppelganger] skills.on_skill_end failed: " + traceback.format_exc())
    _clear_clone_masters("skill ended")     # PRE hook: before the engine's own end handling sees pet pawns
    if not any_cast_active():               # another Jack's clones still need the Digi-Jack values (co-op)
        _restore_shared_data()
    global _end_sound_played
    if SKILL_END_SOUND and _pc is not None and not _end_sound_played:
        try:
            if _pc.Pawn is not None:
                _play_sound(_pc.Pawn, SKILL_END_SOUND, "skill end", not_replicated=True)
        except Exception:
            pass
    _end_sound_played = False
    _credit_end_gap()
    # Play the clip's end flourish; the HUD-off notify follows from the tick
    # once it has had BAR_END_FLOURISH_SECONDS (immediately if no clip).
    if not _bar_ended_early:
        _bar_finish(obj)
    if _hud_bar_enabled and _bar_disable_at is None and _pc is not None and not _bar_ended_early and _cast_is_local():
        try:
            body = _player_body(_pc)
            if body is not None:
                body.NotifyHUDOfEnableActionSkill(Skill=obj, bEnable=False)
        except Exception:
            unrealsdk.logging.error("[Doppelganger] NotifyHUDOfEnableActionSkill(False) failed: " + traceback.format_exc())

    # Single source of truth for cleaning up our own clone, regardless of why
    # the skill ended; natural duration expiry, the player releasing it
    # early, or DeathtrapActionSkill's own OnActionSkillTick deactivating the
    # skill early because the native DeathTrap pawn died in combat (see
    # module docstring). Full hide+destroy via _cleanup_pawn();
    # confirmed in-game that a plain bHidden=True alone left a permanent,
    # undestroyed pawn that crashed the next activation's spawn attempt.
    _queue_cleanup_all("skill ended")
    if not _other_casts_live():
        _reskinned_pawns.clear()
        _dropped_pawns.clear()

    # The NATIVE pawn needs cleaning up here too. Vanilla Deathtrap despawns
    # itself on skill end, but ours is now configured as a stationary turret
    # (bIsTurret, PHYS_None) and was observed surviving the skill ending;
    # one clone just stood there permanently. Read DeathTrap off the skill
    # object passed into this hook, since _action_skill was cleared above.
    try:
        native = obj.DeathTrap
    except Exception:
        native = None
    if native is not None:
        diag.info(f"[Doppelganger] skill ended; cleaning up native DeathTrap {native}")
        _cleanup_pawn(native)
        try:
            obj.RemoveInstanceData("DeathTrap")
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] RemoveInstanceData on end failed:\n{traceback.format_exc()}")

    # These cache the native DeathTrap's own Mesh/AIClass/actor-class/pool-
    # manager OBJECTS (not plain values) once per session and were never
    # invalidated; fine as long as that DeathTrap pawn stuck around
    # forever, but now that it also decays to a real death (see below), the
    # pawn those references point to can be destroyed by the time the next
    # activation reuses them as a construct_object() template. Confirmed
    # in-game: crashed the second activation's clone spawn. Reset them here
    # so every activation re-caches fresh from whatever DeathTrap is
    # currently live. _cached_collision_values is deliberately NOT reset;
    # it's plain scalar values (no object reference), safe to keep forever.
    _cached_mesh_component = None
    _cached_ai_class = None
    _cached_actor_class = None
    _cached_pool_manager = None


def _rooting_command(args: str) -> None:
    """doppelroot [status|refresh|reload|release|missing|gc]: the streaming package's residency."""
    parts = args.split()
    cmd = parts[0].lower() if parts else "status"
    try:
        if cmd == "refresh":
            unrealsdk.logging.info(f"[Doppelganger] {rooting.refresh('console')}")
        elif cmd == "reload":
            unrealsdk.logging.info(f"[Doppelganger] {rooting.refresh('console reload', load=True)}")
        elif cmd == "release":
            rooting.release("console")
        elif cmd == "missing":
            unrealsdk.logging.info(f"[Doppelganger] rooting: {rooting.missing_report()}")
            return
        elif cmd == "gc":
            # UE3's own 'obj garbage' console command: a full collection right now, so the
            # rooting can be verified in one session instead of waiting for the periodic purge.
            before = rooting.status()
            if _pc is not None:
                _pc.ConsoleCommand("obj garbage")
            unrealsdk.logging.info(f"[Doppelganger] rooting before GC: {before}")
            unrealsdk.logging.info(f"[Doppelganger] rooting after GC:  {rooting.status()}")
            return
        unrealsdk.logging.info(f"[Doppelganger] rooting: {rooting.status()}")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] doppelroot failed:\n{traceback.format_exc()}")


# --- doppelclone: what a live clone's physics is doing (the sliding clones, 2026-09-25) --------------
_clone_watch_until = 0.0
_clone_watch_next = 0.0


def _mind_action(pawn) -> str:
    """What the clone's mind is doing, by whichever accessor this build answers to."""
    try:
        mind = pawn.Controller
    except Exception:  # noqa: BLE001
        return "?"
    if mind is None:
        return "no controller"
    for name, fn in (("GetActiveActionName", lambda m: m.GetActiveActionName()),
                     ("CurrentAction", lambda m: m.CurrentAction.Name if m.CurrentAction is not None else "None"),
                     ("GetActionName", lambda m: m.GetActionName()),
                     ("MyAction", lambda m: m.MyAction.Name if m.MyAction is not None else "None"),
                     ("Class", lambda m: "mind " + m.Class.Name)):
        try:
            return f"{fn(mind)} [{name}]"
        except Exception:  # noqa: BLE001
            continue
    return "?"


def _clone_state_lines() -> list:
    """One line per live clone: physics mode (2 falling, 12 navmesh walking), velocity, base, location
    and what its mind is running. Every field is read on its own: one attribute that does not exist
    (bIsTurret is on the AI class definition, not the pawn) blanked the whole line and cost a test
    run (2026-09-25). Sliding is velocity with no walk: a pawn left in PHYS_Falling on a surface
    that never produced Landed() slides along that surface's normal."""

    def get(obj, expr, fmt=str):
        try:
            v = expr(obj)
            return fmt(v)
        except Exception:  # noqa: BLE001
            return "?"

    def vec(v):
        return f"({v.X:.0f},{v.Y:.0f},{v.Z:.0f})"

    def name_of(o):
        return o.Name if o is not None else "None"

    out = []
    for e in list(_clones):
        try:
            pawn = unrealsdk.find_object("WillowAIPawn", e["path"])
        except Exception:  # noqa: BLE001
            out.append(f"  {e['path'].split('.')[-1]}: gone")
            continue
        bits = [
            f"phys={get(pawn, lambda p: int(p.Physics))}",
            f"vel={get(pawn, lambda p: p.Velocity, vec)}",
            f"acc={get(pawn, lambda p: p.Acceleration, vec)}",
            f"loc={get(pawn, lambda p: p.Location, vec)}",
            f"base={get(pawn, lambda p: p.Base, name_of)}",
            f"vol={get(pawn, lambda p: p.PhysicsVolume, name_of)}",
            f"floor={get(pawn, lambda p: p.Floor, vec)}",
            f"speed={get(pawn, lambda p: float(p.GroundSpeed), lambda x: f'{x:.0f}')}",
            f"walking={get(pawn, lambda p: int(p.WalkingPhysics))}",
            f"action={_mind_action(pawn)}",
        ]
        out.append(f"  {pawn.Name}: " + " ".join(bits))
    return out or ["  (no clones)"]


PHYS_WALKING = 1
_ground_watch_next = 0.0
_ground_pinned = 0
_drops_logged = 0
_landed_spots: list = []          # (X, Y, Z) where recent clones came to rest: a replacement near one is placed there
_no_drop_paths: set = set()       # pawns placed at a remembered height: _drop_pawn skips them
LANDED_REUSE_RADIUS = 220.0
LANDED_REUSE_HEIGHT = 160.0       # and no further than this from the requested (player-level) height


def _landed_near(x: float, y: float, z: float):
    """A remembered resting height within LANDED_REUSE_RADIUS of (x, y) and LANDED_REUSE_HEIGHT of z,
    or None. The height limit keeps a replacement off a remembered floor the player has since
    climbed away from (a ledge within the radius)."""
    best = None
    for lx, ly, lz in _landed_spots:
        d = ((lx - x) ** 2 + (ly - y) ** 2) ** 0.5
        if d <= LANDED_REUSE_RADIUS and abs(lz - z) <= LANDED_REUSE_HEIGHT and (best is None or d < best[0]):
            best = (d, lz)
    return None if best is None else best[1]


def _ground_watchdog(now: float) -> None:
    """A clone that landed into PHYS_Walking is pinned to PHYS_None with its velocity cleared.

    Still needed with the class a turret: a few landings per cast come down in walking physics off
    the navmesh (5 in the confirming run, 2026-09-25) and this is what holds those.

    The clones are placed, dropped, and Landed() hands them to NavMeshWalking (12) - where there is
    a navmesh under them. At the start of Opportunity and by Sanctuary's pillar there is none, so
    the engine fell back to plain walking physics (phys=1, base=WorldInfo) and the mind's
    acceleration became velocity: a turret with no walk animation, sliding 500 units between two
    half-second samples (doppelclone watch, 2026-09-25). The stationary clone beside it read
    PHYS_None, the state the turret behaviour leaves them in, so that is where a walker goes."""
    global _ground_watch_next, _ground_pinned
    entries = all_clone_entries()          # every Jack's clones (co-op)
    if not entries:
        return
    if now < _ground_watch_next:
        return
    _ground_watch_next = now + 0.25
    # each clone is looked up once per pass and shared with the head heal: three lookups per clone, four times a
    # second, were a real share of the tick with a crowd of Digi-Jacks out (doppelperf, 9 clones, 2026-09-30)
    pawns = []
    for e in entries:
        pawn = _resolve_pawn(e["path"])
        if pawn is not None:
            pawns.append((e, pawn))
    _heal_heads(pawns)
    for e, pawn in pawns:
        try:
            phys = int(pawn.Physics)
        except Exception:  # noqa: BLE001
            continue
        if not e.get("landed_noted"):
            if phys == PHYS_FALLING:
                continue
            try:
                loc = pawn.Location
                e["landed_noted"] = True
                _landed_spots.append((float(loc.X), float(loc.Y), float(loc.Z)))
                del _landed_spots[:-6]
            except Exception:  # noqa: BLE001
                continue
        try:
            if phys != PHYS_WALKING:
                continue
            pawn.Velocity = unrealsdk.make_struct("Vector", X=0.0, Y=0.0, Z=0.0)
            pawn.Acceleration = unrealsdk.make_struct("Vector", X=0.0, Y=0.0, Z=0.0)
            pawn.Physics = PHYS_NONE
            _ground_pinned += 1
            if _ground_pinned <= 6:
                loc = pawn.Location
                unrealsdk.logging.info(f"[Doppelganger] clone {pawn.Name} landed off the navmesh (walking physics) at "
                                       f"({loc.X:.0f},{loc.Y:.0f},{loc.Z:.0f}); pinned in place")
        except Exception:  # noqa: BLE001
            pass


# --- arrival watch: does the player fall after a map change? -----------------------------------------
# User report 2026-09-25: with clones out, travelling into some maps drops Jack through the floor.
# Nothing in the mod writes the player's physics, collision or location (every such write is on a
# clone found by WillowAIPawn class), so this measures before anything is changed: for 20 s after the
# player's pawn is new it samples Z / Physics / Base at 4 Hz and writes one line if the player drops
# more than 1000 units, with how long ago clones or the skill were last active. Silent otherwise.
_arrival = {"pawn": "", "until": 0.0, "z0": 0.0, "next": 0.0, "logged": False}
_last_clone_activity = 0.0
_low_spawn_health_logged = 0


_arrival_poll_next = 0.0


def _arrival_watch(now: float, pc) -> None:
    global _last_clone_activity, _arrival_poll_next
    if _clones or _active:
        _last_clone_activity = now
    if now < _arrival_poll_next:
        return
    _arrival_poll_next = now + 0.25      # its samples are 4 Hz anyway; the class and path reads were every frame
    try:
        pawn = pc.Pawn
        if pawn is None or pawn.Class.Name != "WillowPlayerPawn":
            return
        path = pawn._path_name()
    except Exception:  # noqa: BLE001
        return
    a = _arrival
    if path != a["pawn"]:
        a.update(pawn=path, until=now + 20.0, z0=float(pawn.Location.Z), next=now + 0.25, logged=False)
        return
    if a["logged"] or now > a["until"] or now < a["next"]:
        return
    a["next"] = now + 0.25
    try:
        z = float(pawn.Location.Z)
        if z < a["z0"] - 1000.0:
            a["logged"] = True
            base = pawn.Base
            unrealsdk.logging.warning(
                f"[Doppelganger] arrival watch: player fell {a['z0'] - z:.0f} units within "
                f"{20.0 - (a['until'] - now):.1f}s of arriving (z {a['z0']:.0f} -> {z:.0f}, physics {int(pawn.Physics)}, "
                f"base {base.Name if base is not None else None}, collideWorld {bool(pawn.bCollideWorld)}, "
                f"clones/skill last active {now - _last_clone_activity:.1f}s ago, clones now {len(_clones)})")
    except Exception:  # noqa: BLE001
        pass


def _clone_watch_tick(now: float) -> None:
    global _clone_watch_next
    if now >= _clone_watch_until or now < _clone_watch_next:
        return
    _clone_watch_next = now + 0.5
    for line in _clone_state_lines():
        unrealsdk.logging.info(f"[Doppelganger] clone watch: {line.strip()}")


def _clone_command(arg: str) -> None:
    global _clone_watch_until, _clone_watch_next
    arg = arg.strip().lower()
    if arg == "kill":
        # every live Digi-Jack through its own death path (nova, Optimism, Leadership...), for testing the death effects
        killed = [e["path"].rsplit(".", 1)[-1] for e in list(_clones) if kill_clone(e["path"], "doppelclone kill")]
        unrealsdk.logging.info(f"[Doppelganger] clones: killed {len(killed)} ({', '.join(killed) or 'none alive'})")
        return
    if arg.startswith("headmode"):
        global CLONE_HEAD_MODE
        bits = arg.split()
        if len(bits) > 1 and bits[1] in ("apply", "swap", "off"):
            CLONE_HEAD_MODE = bits[1]
        unrealsdk.logging.info(f"[Doppelganger] clones: head mode {CLONE_HEAD_MODE} (doppelclone headmode apply|swap|off)")
        return
    if arg.startswith("watch"):
        bits = arg.split()
        secs = float(bits[1]) if len(bits) > 1 else 10.0
        _clone_watch_until = time.monotonic() + secs
        _clone_watch_next = 0.0
        unrealsdk.logging.info(f"[Doppelganger] clone watch: every 0.5 s for {secs:.0f} s")
        return
    unrealsdk.logging.info("[Doppelganger] clones:")
    for line in _clone_state_lines():
        unrealsdk.logging.info(f"[Doppelganger] {line}")


try:
    from unrealsdk.commands import add_command as _add_command
    _add_command("doppelroot", lambda line, cmd_len: _rooting_command(line[cmd_len:]))
    _add_command("doppelclone", lambda line, cmd_len: _clone_command(line[cmd_len:]))
except Exception:
    unrealsdk.logging.error(f"[Doppelganger] doppelroot command not registered:\n{traceback.format_exc()}")


# --- Digi-Jacks of another player (co-op clients, 2026-09-17) -------------------------------------
#
# A host's clones replicate to clients as plain WillowAIPawns spawned from the Pawn_DigiJack
# archetypes; the materials, the badass tint, the summon effect and the death burst are all applied
# by the host's Python to its own actors and never travel. Clients notice the pawns as they begin
# play and dress them with the same routines; the death burst plays when the host hides or removes
# the pawn (both replicate).
_remote_clones: dict[str, dict] = {}      # pawn path -> state


@hook("WillowGame.WillowAIPawn:PostBeginPlay", Type.POST)
def _on_remote_clone_begin(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("digijack._on_remote_clone_begin")
    try:
        if int(obj.Role) == 3:                       # ROLE_Authority: our own spawn, dressed by the spawn path
            return
        arch = obj.ObjectArchetype
        name = str(arch.Name) if arch is not None else ""
        if not name.startswith("Pawn_DigiJack"):
            if name.startswith("Default__"):          # an archetype the package map could not deliver
                diag.info(f"[Doppelganger] remote AI pawn without archetype: {obj._path_name()} body={obj.BodyClass}")
            return
        _remote_clones[obj._path_name()] = {"badass": name.endswith("Badass"), "dressed": False, "gone": False,
                                            "seen": time.monotonic(), "ramp_start": None}
        diag.info(f"[Doppelganger] remote clone: {obj._path_name()} ({name})")
    except Exception:  # noqa: BLE001
        pass


def _tend_remote_clones() -> None:
    for path, st in list(_remote_clones.items()):
        try:
            pawn = unrealsdk.find_object("WillowAIPawn", path)
        except Exception:  # noqa: BLE001
            pawn = None
        hidden = pawn is None
        if pawn is not None:
            try:
                hidden = bool(pawn.bHidden) or float(pawn.GetHealth()) <= 0.0
            except Exception:  # noqa: BLE001
                hidden = bool(pawn.bHidden)
        if pawn is not None and not st["dressed"]:
            # its owner, side and look come in the host's tag (see _tag_clone); without one in time (an older host,
            # no networking) the default look. The spawn-in ramp is driven here below: a per-pawn instance left at the
            # curve's start draws nothing (the badass was invisible on the client before there was a driver, 2026-09-17)
            tag = _take_clone_tag(pawn)
            if tag is not None or time.monotonic() - st.get("seen", 0.0) >= CLONE_TAG_WAIT:
                st["dressed"] = True
                try:
                    _dress_remote_clone(pawn, st, tag)
                except Exception:  # noqa: BLE001
                    unrealsdk.logging.error("[Doppelganger] remote clone dressing failed: " + traceback.format_exc().splitlines()[-1])
                    st["ramp_start"] = None
                    try:
                        _effect_off(_holo_materials(pawn))
                    except Exception:  # noqa: BLE001
                        pass
        if pawn is not None and st.get("ramp_start") is not None and not st["gone"] and not hidden:
            try:
                _drive_remote_spawn_in(pawn, st)
            except Exception:  # noqa: BLE001
                st["ramp_start"] = None
        if pawn is not None and not st["gone"]:
            try:
                fade = pawn.MatScalarFadeInfo
                going = bool(fade.bRunning) and str(fade.Name) == "p_DigiStructEnable"
            except Exception:  # noqa: BLE001
                going = False
            if going:
                # the host started its ramp: the death burst for the short dissolve, the de-summon
                # particles for the long one; its death sound comes replicated with it
                st["gone"] = True
                st["ramp_start"] = None
                st["fade"] = (time.monotonic(), float(fade.StartValue), float(fade.EndValue), max(0.05, float(fade.FadeTime)))
                try:
                    if float(fade.FadeTime) <= DEATH_DISSOLVE_SECONDS + 0.05:
                        _play_death_burst(pawn, sound=False)
                except Exception:  # noqa: BLE001
                    unrealsdk.logging.error("[Doppelganger] remote clone burst failed: " + traceback.format_exc().splitlines()[-1])
        if pawn is not None and st.get("fade") and not hidden:
            start, a, b, seconds = st["fade"]
            elapsed = time.monotonic() - start
            frac = min(1.0, elapsed / seconds)
            if seconds > DEATH_DISSOLVE_SECONDS + 0.05:
                _drive_fx_schedule(st, pawn, elapsed, DESUMMON_PARTICLES, "desummon_fx", "remote de-summon")
            for mat in _holo_materials(pawn):
                try:
                    mat.SetScalarParameterValue(ParameterName="p_DigistructToggle", Value=1.0)
                    mat.SetScalarParameterValue(ParameterName="p_DigiStructEnable", Value=a + (b - a) * frac)
                except Exception:  # noqa: BLE001
                    pass
        elif hidden and not st["gone"]:
            st["gone"] = True                         # went without a fade (old host): burst now
            if pawn is not None:
                try:
                    _play_death_burst(pawn, sound=False)
                except Exception:  # noqa: BLE001
                    pass
        if pawn is None:
            _remote_clones.pop(path, None)


def _clones_still_present(pc: UObject) -> bool:
    """A tracked clone still exists in the controller's world (the level did not change)."""
    try:
        world = pc.WorldInfo
    except Exception:  # noqa: BLE001
        world = None
    for entry in list(_clones):
        pawn = _resolve_pawn(entry.get("path"))
        if pawn is None:
            continue
        try:
            if bool(pawn.bDeleteMe):
                continue
            if world is not None and pawn.WorldInfo is not None and pawn.WorldInfo._path_name() != world._path_name():
                continue
        except Exception:  # noqa: BLE001
            continue
        return True
    return False


def _tick_lap(name: str, t0: float) -> float:
    """A _step crumb plus a doppelperf section for the block that ended here (2026-09-25: the tick
    was 0.8 ms of every frame with only two of its blocks on the report)."""
    _step(name)
    return diag.section("digijack.tick " + name, t0)


@hook("WillowGame.WillowPlayerController:PlayerTick")
def _on_tick(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    if not characterslot.is_local_controller(obj):
        return                         # a joined player's controller on the host: the cast is driven through _pc
    pawn_cache_begin()                 # see _resolve_pawn: for this call only
    try:
        _rest()                        # this machine's player's record
        if _client_skill_path or coopnet.remote_cast_active():
            _client_bar_tick(obj)      # a client: this player's cast runs on the host
        if _on_client(obj):
            _coop_look_tick(obj)       # a client: my Digi-Jack look, for the host's copies of my clones
        _on_tick_body(obj, args)
        _secondary_passes(obj, args)   # every other Jack's live cast (co-op)
    finally:
        pawn_cache_end()


def _on_tick_body(obj: UObject, args: WrappedStruct) -> None:
    diag.hcrumb("digijack._on_tick")
    global _last_tick_time, _heartbeat_accum, _active, _pc, _action_skill, _live_pc
    global _cached_mesh_component, _cached_max_health, _cached_pool_manager, _cached_ai_class, _cached_actor_class
    global _cached_collision_values, _cached_archetype, _cached_badass_archetype, _cached_balance_fields, _early_end_refund
    global _end_began_at
    global _saved_aiclass_values, _saved_display_name, _deathtrap_sounds_done, _deathtrap_ai_retargeted
    global _dialog_bound, _summon_wiring_checked, _clone_body_death_silenced
    global _dumped_reference_turret, _dumped_health_pool
    global _duration_expired, _skill_duration

    # Confirmed via an actual crash dump (from the old Scorpio-based version
    # of this file): this hook keeps firing even at the main menu, and if the
    # action skill was still active when the player quit to menu, stale
    # cached references crashed the engine natively when later touched.
    # obj is always fresh/valid for the current call; use it, not anything
    # cached, to detect "not really in gameplay right now" and clear all
    # tracked/cached state before it can be touched by anything below.
    # Drain first, and before the _active check; the queue is filled by
    # OnActionSkillEnded, which has already set _active False by the time we
    # get here.
    _step("tick in")
    _ts = time.perf_counter()          # doppelperf: each _lap names the block that just ran
    _live_pc = obj                # see _game_now: the one controller that is certainly not stale
    if not _secondary:
        assets.poll()             # the background asset build's log lines, and the DLC install once it is done
    # Whether this is really gameplay, settled before anything below can reach a cached object.
    # The steps in this prelude deliberately run outside the _active check, and the reset that
    # clears every cache is further down, so each of them used to run once more after a save and
    # quit - against a controller, an ActionSkill and a pawn the engine had already freed with
    # their world. That is the crash a player reported and the user reproduced as action skill ->
    # hold to recall -> save and quit: the minidump has an access violation inside pyunrealsdk
    # reading a property off the freed WillowPlayerController, whose pointer by then held a stale
    # float rather than an object (2026-09-23). The recall is what makes it reproducible. The
    # cooldown refund is the only prelude step that touches the controller every frame, and it
    # only does so for the END_EARLY_REFUND_SECONDS window that an early end opens; the crash
    # lands when the world goes away inside those three seconds.
    # Clone upkeep and the head passes only with a pawn in the world: on a save and quit this
    # prelude runs once more against a world being torn down, and a property read through a
    # freed controller or pawn is an access violation, not an exception (crash in
    # enum_as_py_enum on quitting after a Pumpkin-head cast, 2026-09-25).
    _now_tick = time.monotonic()
    _tick_pawn = obj.Pawn                  # read once: an engine read costs ~50 us and this was three a frame
    if _tick_pawn is not None and not _secondary:
        _ground_watchdog(_now_tick)
        _sync_head_slot(_now_tick)
        _prewarm_head(_now_tick)
        _head_choices_tick(_now_tick, obj)
        _arrival_watch(_now_tick, obj)
        _clone_watch_tick(_now_tick)
        _head_watch_tick(_now_tick)
    _ts = _tick_lap("assets+watchdogs", _ts)
    in_play = _tick_pawn is not None
    if _remote_clones and not _secondary:
        _tend_remote_clones()
    _ts = _tick_lap("remote clones", _ts)
    if not _secondary:
        remotejack.tick(obj)      # other players' Jacks: their Merger beams and wrist-laser props (co-op only, returns at once otherwise)
    _ts = _tick_lap("remote jack", _ts)
    if _pending_cleanup and in_play and not _secondary:
        try:
            _drain_pending_cleanup()
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] drain failed:\n{traceback.format_exc()}")
    # Jack's voice from the first line, not the first cast (cheap: returns at once when bound / throttled).
    _ts = _tick_lap("pending cleanup", _ts)
    if in_play:
        if not _secondary:
            _refresh_clone_addrs()  # which pawns' attack loops are tracked (every cast's clones)
        _retire_tick()          # a recall ends the skill as soon as no clone has an attack callback queued
        _finish_deferred_end()  # runs even when nothing was queued, so the deferred deactivation cannot get stuck
        _retire_watch_tick()
        if not _secondary:
            _forget_retired()
        _apply_cooldown_refund_tick(_cast_controller() or obj)   # the caster's cooldown (co-op: not the host's)
    _ts = _tick_lap("addrs+retire+refund", _ts)
    if not _secondary:
        _reap_zombies()
    _ts = _tick_lap("reap", _ts)
    if not _secondary:
        _bind_jack_dialog(obj)
    _ts = _tick_lap("dialog bind", _ts)

    if _tick_pawn is None and _secondary:
        return                     # this machine's player is not in the world: the primary pass decides
    if _tick_pawn is None:
        # Unpossessed but still in the same world: the SDK photo mode (Unpossess + ServerSpectate +
        # bPlayersOnly on P, Possess on the way out) and spectating. The clones are still there, so
        # nothing is stale; they are just not driven until the pawn is back. Resetting here left
        # them untracked for good: no decay, no death, no cleanup (user, 2026-09-21).
        if _active and _clones_still_present(obj):
            _ts = _tick_lap("tick out (unpossessed)", _ts)
            return
        if _active or _pc is not None or _action_skill is not None:
            if _DEBUG:
                diag.info(
                    "[Doppelganger] obj.Pawn is None (not in real gameplay, e.g. main menu) "
                    "-- resetting all tracked/cached state"
                )
            _active = False
            _pc = None
            _action_skill = None
            coopnet.reset()
            _casts.clear()                  # every Jack's record goes with the world
            _last_tick_time = None
            _clones.clear()
            _clone_controllers.clear()      # controller paths start over with the next world
            _duration_expired = False
            _skill_duration = None
            _refund_reset()
            _end_began_at = None
            _retiring_addrs.clear()         # addresses are reused after a map change: never starve a stranger's attack
            _retire_paths.clear()
            _loop_pending.clear()
            _clone_addrs.clear()
            _clone_addr_by_path.clear()
            _cached_mesh_component = None
            _cached_max_health = None
            _cached_pool_manager = None
            _cached_ai_class = None
            _cached_actor_class = None
            _cached_collision_values = None
            _dumped_reference_turret = False
            _dumped_health_pool = False
            _dead_paths.clear()
            _badass_paths.clear()
            _zombies.clear()
            # The deferred retirement queue goes with the world as well. It used to survive: a
            # skill ends early, its clones go into the queue on a DEREZ_SECONDS timer, the player
            # travels before it drains, and the next tick in the new map resolves those paths
            # again. Nothing says the new world has not reused them - Loader.TheWorld's
            # WillowAIPawn numbering starts over per map - so the drain could hide, zero the health
            # of and destroy an unrelated actor that had just spawned there, and _ending_derez was
            # still holding coordinated-effect objects belonging to the map that had gone.
            _pending_cleanup.clear()
            _pending_not_before.clear()
            _ending_derez.clear()
            # Every package object cached by reference goes stale across a save-quit /
            # level load: the 2026-09-13 crash after "save and quit, re-enter, cast"
            # was _apply_shared_data writing to a dead AIClassDefinition (setattr ->
            # "TArray index out of range", then native death). Re-resolve by path.
            _resolved_paths.clear()
            _cached_archetype = None
            _cached_badass_archetype = None
            _cached_balance_fields = None      # holds a BalanceDefinition object
            _saved_aiclass_values = None
            _saved_display_name = None
            # once-per-session package edits: a reload can bring the packages back from disk
            _deathtrap_sounds_done = False
            _clone_body_death_silenced = False
            _deathtrap_ai_retargeted = None
            _dialog_bound = None
            _summon_wiring_checked = False
            characterslot.reset_session_caches()
            skills.reset_session()
        return

    if _DEBUG:
        _heartbeat_accum += args.DeltaTime
        if _heartbeat_accum >= 3.0:
            _heartbeat_accum = 0.0
            diag.info(
                f"[Doppelganger] heartbeat: PlayerTick firing, _active={_active}, "
                f"DeltaTime={args.DeltaTime}, _pc={_pc}, _action_skill={_action_skill}"
            )

    if not _active or _pc is None:
        # A recall now ends the skill while the clones are still digistructing out, and everything below is the
        # active skill's; the fade froze at its first value and the clones stood unfaded until removed (user,
        # 2026-09-29). Their fade runs on real time from its own list, so it keeps going here.
        if _ending_derez and in_play and not _secondary:
            try:
                _drive_derez(0.0)
            except Exception:
                unrealsdk.logging.error("[Doppelganger] de-rez after the skill ended: " + traceback.format_exc().splitlines()[-1])
        return
    # hitch hunting: any frame over 150 ms while the skill is active, with what the mod did last
    try:
        if args.DeltaTime > 0.15:
            diag.info(f"[Doppelganger] timing: frame spike {args.DeltaTime * 1000:.0f} ms, "
                                   f"{_game_now() - (_started_time or 0):.2f}s after cast, last spawn {(_game_now() - _last_spawn_wall) if _last_spawn_wall else -1:.2f}s ago")
    except Exception:
        pass
    # Note: deliberately not checking `obj == _pc` here; that comparison
    # came back False even for what should be the same WillowPlayerController
    # (see README). Singleplayer only has one real ticking player controller
    # anyway, so this isn't needed.
    now = time.monotonic()
    _ts = _tick_lap("spike check", _ts)
    if _bar_disable_at is not None:
        try:
            _bar_pending_disable()
        except Exception:
            unrealsdk.logging.error("[Doppelganger] _bar_pending_disable crashed: " + traceback.format_exc())
    _ts = _tick_lap("bar disable", _ts)
    if _tracked_fx and not _secondary:
        try:
            _drive_tracked_fx()
        except Exception:
            unrealsdk.logging.error("[Doppelganger] _drive_tracked_fx() crashed: " + traceback.format_exc())
    _ts = _tick_lap("tracked fx", _ts)
    gnow = _game_now() if (_active or _ending_derez) else 0.0      # one WorldInfo read per tick, not six
    if _active and LOG_HEALTH_SAMPLES and diag.enabled:
        try:
            _diag_sample_health(gnow)
        except Exception:
            pass
    _ts = _tick_lap("health sample", _ts)
    if _active or _ending_derez:
        try:
            if _active:
                _drive_spawn_in(gnow)
                _ts = _tick_lap("spawn in", _ts)
                _drive_spawn_lines(gnow)
                _ts = _tick_lap("spawn lines", _ts)
                _drive_idle_chat(gnow)
                _ts = _tick_lap("idle chat", _ts)
            _drive_derez(gnow if _active else 0.0)
            _ts = _tick_lap("derez", _ts)
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] _drive_spawn_in() crashed:\n{traceback.format_exc()}")
    if _active and HOLO_ENABLED:
        try:
            _drive_holo(gnow)
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] _drive_holo() crashed:\n{traceback.format_exc()}")
        _ts = _tick_lap("holo", _ts)
    if _last_tick_time is not None and now - _last_tick_time < TICK_INTERVAL:
        return
    _last_tick_time = now
    _coop_clock_tick()
    _step("lifecycle")
    try:
        _tick_lifecycle()
    except Exception:
        # Hook callback exceptions appear to be swallowed silently by the
        # dispatcher with no console output; surface them explicitly.
        unrealsdk.logging.error(f"[Doppelganger] _tick_lifecycle() crashed:\n{traceback.format_exc()}")
    diag.section("digijack.tick lifecycle", _ts)


# ---------------------------------------------------------------------------
# Digi-Jack hologram look, driven at runtime on BL2's own Master_Player shader.
#
# TPS's M_DigiJack_Master is a derivative of BL2's Common_Materials.Player.
# Master_Player (same parameter family, identical emissive defaults), and the
# BL2 master already has the digistruct branch every player skin is compiled
# with: p_DigiStructEnable switches it on, p_DigistructToggle is the dissolve
# amount, p_DigiStructColor the tint. A frozen Toggle of 0.5 already read as
# "pretty close"; the TPS clone is that dissolve MOVING; a hologram
# pulsing between mostly-real and mostly-blue; so Toggle is animated here
# with a sine between HOLO_TOGGLE_LO and HOLO_TOGGLE_HI at HOLO_PULSE_HZ.
# Tunable live with the `doppelpulse` console command.
#
# The body already has a per-pawn instance (the customization system makes
# one); the head uses the archetype's SHARED instance, which must not be
# written to (that blanked the head), so an engine-made child is created for
# it once per clone. No object references are cached: materials are
# re-resolved off the pawn every frame (see the stale-reference lesson).
HOLO_ENABLED = False   # user: off by default until the look is right
# TPS reference (screenshot 2026-09-10): the clone reads as mostly REAL
# skin with scattered cyan digistruct chunks and a cyan rim, not a blue
# body; that is a LOW dissolve amount. 0.5 was already "full blue".
# Measured the other way round in-game (screenshot): 0.06-0.22 rendered the
# body SOLID cyan, so low Toggle = fully digistructed and high = revealed;
# the TPS look lives near the top of the range.
# Read out of GD_CoordinatedEffects.Player.Player_ReRez (the game's own
# digistruct-in on Master_Player): p_DigistructToggle is held at 1 while the
# effect runs (a mode flag), and p_DigiStructEnable is the AMOUNT; it ramps
# 1 -> 5 over 0.8s. Every earlier test held Enable at 1 and swept Toggle,
# which only ever gives solid cyan. So: Toggle fixed, Enable pulsed/ramped.
HOLO_TOGGLE_VALUE = 1.0
HOLO_TOGGLE_LO = 1.5      # now the ENABLE range (names kept so doppelpulse still works)
HOLO_TOGGLE_HI = 3.0
HOLO_PULSE_HZ = 0.5
HOLO_RAMP_MAX = 5.0       # ramp sweeps Enable 0 -> this
HOLO_WAVE = "sine"        # "sine" | "saw"; shape of the Enable pulse
# "zero" mode: Jack's textures through Zer0's Decepti0n decoy material
# (Char_Assassin.Materials.Mati_Assassin_Body_Holo; sw_EnableHologram
# permutation compiled, p_Hologram_Enable 2.0). A child instance of it with
# Jack's diffuse/normal/masks and colour triplets swapped in.
ZERO_HOLO_MIC = "Char_Assassin.Materials.Mati_Assassin_Body_Holo"
ZERO_HOLO_PACKAGE = "GD_Assassin_Streaming_SF"
_zero_applied: set[str] = set()   # pawn paths already swapped
# doppelpulse ramp: sweep Toggle 0 -> 1 over HOLO_RAMP_SECONDS, repeating, so
# the whole range can be eyeballed in one go. None = normal pulse.
HOLO_RAMP_SECONDS: float | None = None
# "pattern" mode: paint a cyan digistruct pattern texture OVER the real skin
# through Master_Player's pattern overlay layer (p_Pattern / p_PatternColor /
# p_PatternIntensity / p_PatternScalePosition), scrolled over time. The
# digistruct branch itself is all-or-nothing on this master (ramp 0..1 stayed
# solid cyan), so the TPS "chunks over real skin" has to come from a layer.
HOLO_MODE = "digistruct"              # "digistruct" | "pattern"
HOLO_PATTERN_TEXTURE = "FX_Shared_Digistruct.Textures.Tex_Cube_Scanlines"
HOLO_PATTERN_INTENSITY = 1.0
HOLO_PATTERN_COLOR = (0.0, 3.0, 4.0, 2.0)
HOLO_PATTERN_SCALE = 4.0
HOLO_PATTERN_SCROLL = 0.05            # UV units per second
HOLO_COLOR = (0.0, 3.0, 4.0, 1.0)     # TPS DigiJack_Color default
HOLO_POWER_EMISSIVE = 0.0
_holo_initialised: set[str] = set()   # material paths already given Enable/colour
_holo_started: float | None = None


# TPS's MI_BadAss_DigiJack_Body is MI_DigiJack_Body plus one vector parameter,
# DigiJack_Color = (4.0, 0.5, 0.1, 1.0); the red-orange badass tint (the
# master material's default is the blue). Set on the per-pawn body/head
# instances, so a plain clone's shared instances are never touched.
BADASS_TINT_PARAM = "DigiJack_Color"
BADASS_TINT = (4.0, 0.5, 0.1, 1.0)


def _clone_color(path: str | None):
    """Digistruct colour for a clone: TPS's blue, or the badass red for Promote the Ranks' clones."""
    return BADASS_TINT if path is not None and path in _badass_paths else HOLO_COLOR


CLONE_WEARS_PLAYER_HEAD = True
# How a clone gets the player's head: "apply" hands the player's CustomizationData_Head to the
# engine's own CustomizationData.ApplyCustomization(Target=clone), the path BL2 uses for AI heads;
# "swap" is our hand-rolled mesh swap (crashed with heads of another skeleton, 2026-09-25);
# "off" keeps Jack's default head. doppelclone headmode apply|swap|off.
CLONE_HEAD_MODE = "apply"
_head_mic_logged = 0


def _texture_params(mat) -> dict:
    """Name -> texture for a material instance chain, the child's value winning over its parents'."""
    out = {}
    depth = 0
    while mat is not None and depth < 6:
        try:
            for p_ in mat.TextureParameterValues:
                name = str(p_.ParameterName)
                if name not in out and p_.ParameterValue is not None:
                    out[name] = p_.ParameterValue
        except Exception:  # noqa: BLE001
            break
        try:
            mat = mat.Parent
        except Exception:  # noqa: BLE001
            break
        depth += 1
    return out


_head_prewarm_next = 0.0
_head_prewarmed = ""


def _head_mics(src) -> list:
    """The hologram head instances for the player's head component, one per material element,
    built once per head mesh and kept (rooted, in Transient)."""
    base = _find_material_instance(DIGIJACK_ASSETS["head_material"][1])
    if base is None or src is None or src.SkeletalMesh is None:
        return []
    transient = unrealsdk.find_object("Package", "Transient")
    mesh_leaf = src.SkeletalMesh.Name
    out = []
    for i in range(max(1, len(src.SkeletalMesh.Materials))):
        name = f"DigiJackHead_{mesh_leaf}_{i}"
        try:
            mic = unrealsdk.find_object("MaterialInstanceConstant", f"Transient.{name}")
        except Exception:  # noqa: BLE001
            mic = None
        if mic is None:
            mic = unrealsdk.construct_object("MaterialInstanceConstant", transient, name)
            mic.ObjectFlags = int(mic.ObjectFlags) | 0x4000          # RF_RootSet: no GC between casts
            mic.SetParent(NewParent=base)
            for pname, tex in _texture_params(src.GetMaterial(i)).items():
                mic.SetTextureParameterValue(ParameterName=pname, Value=tex)
        out.append(mic)
    return out


# --- head watch: a log-only diagnostic for the clone-head crashes ---------------------------------
# Changes nothing in the game. 20 times a second it reads (plain property reads, no engine calls)
# the head mesh, the first material override and the anim tree of every live clone and of the
# player, and writes one line whenever any of them changed, to the SDK log and to the crumb file.
# The crumb file is flushed line by line and survives a crash (the SDK log loses its tail), so after
# a crash its last lines say whether a head changed just before, whose, and to what; the tick and
# hook crumbs around it say which of our calls was running. HEAD_DIAG_BUILD also switches the crumbs
# on at load (the previous crumb file kept as .old) so a run cannot be lost to a forgotten command.
# Turn HEAD_DIAG_BUILD off before a release.
HEAD_DIAG_BUILD = False          # True for the head watch + crumbs at load (found the IDT_CustomHead swap)
HEAD_WATCH_INTERVAL = 0.05
_head_watch_next = 0.0
_head_watch_seen: dict = {}      # pawn path -> (mesh, material, tree)
_head_watch_first: dict = {}     # pawn path -> monotonic time first seen
_head_watch_facts_logged = False


def _head_state(head) -> tuple:
    def name(o):
        return o.Name if o is not None else None
    try:
        mesh = name(head.SkeletalMesh)
    except Exception:  # noqa: BLE001
        mesh = "?"
    try:
        mats = head.Materials
        mat = mats[0] if len(mats) else None
        if mat is not None:
            parent = getattr(mat, "Parent", None)
            mat = f"{mat.Name} ({name(parent)})"
    except Exception:  # noqa: BLE001
        mat = "?"
    try:
        tree = name(head.AnimTreeTemplate)
    except Exception:  # noqa: BLE001
        tree = "?"
    return (mesh, mat, tree)


def _head_watch_note(msg: str) -> None:
    unrealsdk.logging.info("[Doppelganger] head watch: " + msg)
    diag._write_crumb("HEAD " + msg)


def _head_watch_facts() -> None:
    """Once: what the Digi-Jack body classes tell the engine to put on the head (read only)."""
    global _head_watch_facts_logged
    _head_watch_facts_logged = True
    for body_path in ("GD_Quince_JackClone.Body.BodyClass_DigiJack", "GD_Quince_JackClone.Body.BodyClass_DigiJack_Badass"):
        try:
            body = unrealsdk.find_object("BodyClassDefinition", body_path)
            atts = body.BodyComposition.Attachments
            for k in range(len(atts)):
                if _is_custom_head_type(atts[k].Data.Type):
                    obj = atts[k].Data.Object
                    _head_watch_note(f"{body_path.split('.')[-1]} attachment {k} is a custom head: "
                                     f"{obj._path_name() if obj is not None else None}")
        except Exception as exc:  # noqa: BLE001
            _head_watch_note(f"{body_path.split('.')[-1]}: unreadable ({str(exc)[:60]})")


def _head_watch_tick(now: float) -> None:
    global _head_watch_next
    if not HEAD_DIAG_BUILD or now < _head_watch_next:
        return
    _head_watch_next = now + HEAD_WATCH_INTERVAL
    targets = []
    try:
        if _live_pc is not None and _live_pc.Pawn is not None:
            targets.append(("player", _live_pc.Pawn._path_name()))
    except Exception:  # noqa: BLE001
        pass
    for e in list(_clones):
        targets.append((None, e["path"]))
    if _clones and not _head_watch_facts_logged:
        _head_watch_facts()
    live = set()
    for label, path in targets:
        try:
            pawn = unrealsdk.find_object("WillowPlayerPawn" if label else "WillowAIPawn", path)
            head = pawn.HeadMesh if pawn is not None else None
        except Exception:  # noqa: BLE001
            continue
        if head is None:
            continue
        live.add(path)
        state = _head_state(head)
        first = _head_watch_first.setdefault(path, now)
        old = _head_watch_seen.get(path)
        if old == state:
            continue
        _head_watch_seen[path] = state
        who = label or path.split(".")[-1]
        if old is None:
            _head_watch_note(f"{who} +{now - first:.2f}s first seen: mesh {state[0]}, material {state[1]}, tree {state[2]}")
            continue
        bits = [f"{k} {a} -> {b}" for k, a, b in zip(("mesh", "material", "tree"), old, state) if a != b]
        _head_watch_note(f"{who} +{now - first:.2f}s " + "; ".join(bits))
    for path in [p_ for p_ in _head_watch_seen if p_ not in live]:
        _head_watch_seen.pop(path, None)
        _head_watch_first.pop(path, None)


def _head_diag_start() -> None:
    """At import: crumbs on for the diagnostic build, the last run's file kept as .old."""
    if not HEAD_DIAG_BUILD:
        return
    try:
        path = os.path.normpath(diag.CRUMB_PATH)
        if os.path.isfile(path):
            old = path + ".old"
            if os.path.isfile(old):
                os.remove(old)
            os.replace(path, old)
    except Exception:  # noqa: BLE001
        pass
    diag.set_crumbs("all")


_head_diag_start()


# --- the body class's custom-head slot follows the player's head ---------------------------------
# Both Digi-Jack body classes carry a BodyComposition attachment of type IDT_CustomHead whose Object
# was Jack's default head (GD_DefaultCustoms_Doppelganger.Doppel.Head_Default). The engine applies
# it to the clone's head at spawn: during the spawn when that head's data is loaded (our head goes
# on after it and wins), about 0.1 s after the spawn when it is not - the first clone of a session
# and the first after a head change - and then it replaces our head with Skel_Mechro000 and its
# flesh material. The head watch caught that on clones 49, 69, 70 and 74 (2026-09-25), and the
# crash two frames after 74's swap, inside the summon-in material pass on that head. Pointed at
# the head the player wears, the engine applies the head the clone already has. Checked every tick
# (one property chain), written only when the player's head differs from what the slots hold.
HEAD_SLOT_FOLLOWS_PLAYER = True
CLONE_BODY_CLASSES = ("GD_Quince_JackClone.Body.BodyClass_DigiJack", "GD_Quince_JackClone.Body.BodyClass_DigiJack_Badass")
_slot_def = ""
_slot_check_next = 0.0


IDT_CUSTOM_HEAD = 11      # Engine.IInstanceData.EInstanceDataType: ... IDT_PickupTemplate 10, IDT_CustomHead 11, IDT_CustomSkin 12


def _is_custom_head_type(t) -> bool:
    """The SDK hands this struct field back as a plain number, not an enum member, so a name test
    never matched and the first build of this change silently did nothing (2026-09-25)."""
    try:
        if "CustomHead" in str(t):
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        return int(t) == IDT_CUSTOM_HEAD
    except Exception:  # noqa: BLE001
        return False


_slot_poll_next = 0.0


def _sync_head_slot(now: float) -> None:
    global _slot_def, _slot_check_next, _slot_poll_next
    if not HEAD_SLOT_FOLLOWS_PLAYER or now < _slot_poll_next:
        return
    _slot_poll_next = now + 0.5         # the head is read twice a second, not every frame (a head changes at a station)
    try:
        data = _live_pc.Pawn.HeadCustomizationData
        definition = data.MyDefinition if data is not None else None
        want = definition._path_name() if definition is not None else ""
    except Exception:  # noqa: BLE001
        return
    if not want or (want == _slot_def and now < _slot_check_next):
        return
    _slot_check_next = now + 1.0          # a periodic re-check covers a reload of the body classes
    written = []
    for body_path in CLONE_BODY_CLASSES:
        try:
            body = unrealsdk.find_object("BodyClassDefinition", body_path)
            if body is None:
                continue
            atts = body.BodyComposition.Attachments
            for k in range(len(atts)):
                a = atts[k]
                if not _is_custom_head_type(a.Data.Type):
                    continue
                cur = a.Data.Object
                if cur is not None and cur._path_name() == want:
                    continue
                d = a.Data
                d.Object = definition
                a.Data = d
                atts[k] = a
                now_obj = body.BodyComposition.Attachments[k].Data.Object
                written.append(f"{body_path.split('.')[-1]}[{k}] {cur.Name if cur is not None else None} -> "
                               f"{now_obj.Name if now_obj is not None else None}")
        except Exception:  # noqa: BLE001
            unrealsdk.logging.error(f"[Doppelganger] clone head slot {body_path}: " + traceback.format_exc().splitlines()[-1])
    _slot_def = want
    if written:
        diag.detail("[Doppelganger] clone head slot: " + "; ".join(written))
        diag._write_crumb("HEAD slot " + "; ".join(written))


_head_heals = 0
_head_refused: set = set()     # clones kept on Jack's default head because the tree would not come off


_head_owner_override = None     # a client dressing a replicated clone: its owner's pawn, for that call only


def _head_owner_pawn():
    """The pawn whose head the Digi-Jacks wear: the caster's (found by path), else this machine's player. In co-op a
    joined Jack's clones are spawned on the host, and read the host's head through _live_pc (2026-10-06)."""
    if _head_owner_override is not None:
        return _head_owner_override
    pc = None
    if _pc_path:
        try:
            pc = unrealsdk.find_object("WillowPlayerController", _pc_path)
        except Exception:  # noqa: BLE001
            pc = None
    pc = pc or _live_pc
    try:
        return pc.Pawn if pc is not None else None
    except Exception:  # noqa: BLE001
        return None


def _head_is_right(pawn: UObject) -> bool:
    """The clone's head is the player's mesh and element 0 draws through a hologram head instance
    (ours, or a per-clone child of it: the spawn ramp and the badass tint make those)."""
    try:
        src = _head_owner_pawn().HeadMesh
        head = pawn.HeadMesh
        if src is None or head is None or src.SkeletalMesh is None or head.SkeletalMesh is None:
            return True                           # nothing to compare: leave it alone
        if head.SkeletalMesh._path_name() != src.SkeletalMesh._path_name():
            return True                           # spawned with another head: kept until it is replaced
        diag.crumb(f"heal: check {pawn.Name}")
        mat, depth = head.GetMaterial(0), 0
        while mat is not None and depth < 6:
            if mat.Name.startswith("DigiJackHead_"):
                return True
            mat = getattr(mat, "Parent", None)
            depth += 1
        return False
    except Exception:  # noqa: BLE001
        return True


HEAD_HEAL_WINDOW = 8.0      # game seconds after a clone's spawn that the heal keeps checking it


def _heal_heads(pawns: list) -> None:
    """From the ground watchdog's 4 Hz pass: re-dress a clone whose head missed. The first clone
    after a head change twice came out wrong (no head; then Jack's plain textured head on a
    badass clone, user 2026-09-25) while every clone after it was right - a race this cannot lose.
    The race is at the spawn, so a clone is checked for its first HEAD_HEAL_WINDOW seconds only (every clone,
    every pass, for its whole life was a cost that grew with the crowd; perf pass 2026-09-30)."""
    global _head_heals
    if not pawns or not CLONE_WEARS_PLAYER_HEAD or _head_owner_pawn() is None:
        return
    gnow = _game_now()
    for e, pawn in pawns:
        if gnow - e.get("spawned", gnow) > HEAD_HEAL_WINDOW:
            continue
        chosen = _clone_heads.get(e["path"])
        if chosen is not None:
            _heal_chosen_head(pawn, chosen)
            continue
        if e["path"] in _head_refused or _head_is_right(pawn):
            continue
        try:
            # a live clone keeps the mesh it spawned with: every crash so far came after a head was
            # (re)applied to a clone that was already animating, so a head change takes effect with
            # the next clone and this only repairs the hologram material
            if pawn.HeadMesh.SkeletalMesh._path_name() != _head_owner_pawn().HeadMesh.SkeletalMesh._path_name():
                continue
        except Exception:  # noqa: BLE001
            continue
        diag.crumb(f"heal: re-dress {pawn.Name}")
        _apply_player_head(pawn)
        try:
            if e["path"] in _badass_paths:
                _apply_badass_tint(pawn)
            if e["path"] in _clone_colours:
                _apply_clone_colour(pawn, _clone_colours[e["path"]])
        except Exception:  # noqa: BLE001
            pass
        _head_heals += 1
        if _head_heals <= 10:
            unrealsdk.logging.info(f"[Doppelganger] clone {pawn.Name}: head was not the player's hologram head; re-dressed "
                                   f"(now right: {_head_is_right(pawn)})")


def _heal_chosen_head(pawn: UObject, data_path: str) -> None:
    """The heal pass for a clone on a chosen head: the hologram material only, never the mesh (a
    live clone keeps the mesh it spawned with)."""
    try:
        head = pawn.HeadMesh
        data = unrealsdk.find_object("CustomizationData_Head", data_path)
        if head is None or data is None or head.SkeletalMesh is None or data.HeadMesh is None:
            return
        if head.SkeletalMesh._path_name() != data.HeadMesh._path_name():
            return
        mat, depth = head.GetMaterial(0), 0
        while mat is not None and depth < 6:
            if mat.Name.startswith("DigiJackHead_"):
                return
            mat = getattr(mat, "Parent", None)
            depth += 1
        for i, mic in enumerate(_head_mics_for_mesh(data.HeadMesh)):
            head.SetMaterial(ElementIndex=i, Material=mic)
        path = pawn._path_name()
        if path in _badass_paths:
            _apply_badass_tint(pawn)
        if path in _clone_colours:
            _apply_clone_colour(pawn, _clone_colours[path])
        diag.detail(f"[Doppelganger] clone {pawn.Name}: chosen head's hologram re-applied")
    except Exception:  # noqa: BLE001
        pass


def _prewarm_head(now: float) -> None:
    """Build the instances for the player's current head ahead of any clone. Built at the moment a
    clone spawned, the first clone after a head change drew no head at all - its per-clone
    hologram child was derived from an instance whose resources were not up yet - while every
    clone after it was fine (user, 2026-09-25). Checked once a second; builds only on a change."""
    global _head_prewarm_next, _head_prewarmed
    if now < _head_prewarm_next or not CLONE_WEARS_PLAYER_HEAD:
        return
    _head_prewarm_next = now + 1.0
    try:
        src = _live_pc.Pawn.HeadMesh if _live_pc is not None and _live_pc.Pawn is not None else None
        leaf = src.SkeletalMesh.Name if src is not None and src.SkeletalMesh is not None else ""
        if leaf and leaf != _head_prewarmed:
            _head_mics(src)
            _head_prewarmed = leaf
    except Exception:  # noqa: BLE001
        pass
    try:
        _prewarm_chosen_heads()
    except Exception:  # noqa: BLE001
        pass


def _apply_player_head(pawn: UObject) -> None:
    """The clone wears the head the player has equipped, as in TPS, still as a hologram: the head's
    mesh, and per material element a child of MI_DigiJack_Head (our own instance on the patched
    Master_Player shader, never a shared BL2 master) carrying that element's textures. The instances
    live in Transient, rooted, one per (head mesh, element), reused by every clone after the first.
    Runs before the badass tint and the spawn ramp, which derive their per-clone children from
    whatever sits in element 0."""
    global _head_mic_logged
    if not CLONE_WEARS_PLAYER_HEAD or _head_owner_pawn() is None:
        return
    try:
        src = _head_owner_pawn().HeadMesh
        head = pawn.HeadMesh
        if src is None or head is None or src.SkeletalMesh is None:
            return
        if CLONE_HEAD_MODE == "off":
            return
        if CLONE_HEAD_MODE == "apply" and (head.SkeletalMesh is None
                                           or head.SkeletalMesh._path_name() != src.SkeletalMesh._path_name()):
            data = _head_owner_pawn().HeadCustomizationData
            if data is None:
                return
            diag.crumb(f"head: ApplyCustomization {data.Name} on {pawn.Name}")
            data.ApplyCustomization(Target=pawn)
            diag.crumb("head: ApplyCustomization done")
            head = pawn.HeadMesh
            now_mesh = head.SkeletalMesh.Name if head is not None and head.SkeletalMesh is not None else None
            unrealsdk.logging.info(f"[Doppelganger] clone {pawn.Name}: engine applied {data.Name} -> head mesh {now_mesh}")
            if head is None or now_mesh != src.SkeletalMesh.Name:
                return
        elif head.SkeletalMesh is None or head.SkeletalMesh._path_name() != src.SkeletalMesh._path_name():
            # The archetype head carries AnimTree_DigiJack_Holo, built for Jack's own head skeleton;
            # the player's head component follows the body with no tree of its own. A head of
            # another skeleton (the Pumpkin, Second Helpings) under that tree read animation tracks
            # through a bone mapping that no longer fit: "10: unknown or unsupported animation
            # compression format" a frame after the spawn (user, 2026-09-25, twice; the head
            # packages themselves carry no animation at all). So: copy the player's head setup,
            # CHECK the tree is really gone, and only then change the mesh. If it is not, the clone
            # keeps Jack's default head - a wrong head, never a crash.
            def tree_state(c):
                try:
                    t = c.AnimTreeTemplate
                    a = c.Animations
                    par = c.ParentAnimComponent
                    return (t.Name if t is not None else None, a is not None, par.Name if par is not None else None)
                except Exception:  # noqa: BLE001
                    return ("?", "?", "?")
            diag.crumb(f"head: swap to {src.SkeletalMesh.Name} on {pawn.Name}")
            before = tree_state(head)
            try:
                diag.crumb("head: SetAnimTreeTemplate")
                head.SetAnimTreeTemplate(src.AnimTreeTemplate)
            except Exception as exc:  # noqa: BLE001
                unrealsdk.logging.info(f"[Doppelganger] clone head: SetAnimTreeTemplate refused ({str(exc)[:80]})")
            for field in ("AnimSets", "MorphSets"):
                try:
                    setattr(head, field, list(getattr(src, field)))
                except Exception:  # noqa: BLE001
                    pass
            try:
                head.SetParentAnimComponent(pawn.Mesh)
            except Exception:  # noqa: BLE001
                pass
            after, player = tree_state(head), tree_state(src)
            tree_left = player[0] is None and (after[0] is not None or after[1] is True)
            unrealsdk.logging.info(f"[Doppelganger] clone head {src.SkeletalMesh.Name}: tree/instanced/parent "
                                   f"before {before}, after {after}, player's {player}"
                                   + ("; tree still on, keeping Jack's default head" if tree_left else ""))
            if tree_left:
                _head_refused.add(pawn._path_name())     # the self-check leaves this clone alone
                return
            diag.crumb("head: SetSkeletalMesh")
            head.SetSkeletalMesh(src.SkeletalMesh)
            diag.crumb("head: SetSkeletalMesh done")
        mics = _head_mics(src)
        if not mics:
            return
        mesh_leaf = src.SkeletalMesh.Name
        count = len(mics)
        for i, mic in enumerate(mics):
            diag.crumb(f"head: SetMaterial {i}")
            head.SetMaterial(ElementIndex=i, Material=mic)
        if _head_mic_logged < 12:
            _head_mic_logged += 1
            diag.detail(f"[Doppelganger] clone {pawn.Name} wears the player's head {mesh_leaf} ({count} material element(s))")
    except Exception:
        unrealsdk.logging.error("[Doppelganger] clone head from the player failed: " + traceback.format_exc().splitlines()[-1])


def _apply_badass_tint(pawn: UObject) -> None:
    path = _pawn_path(pawn)
    if path is not None:
        _badass_paths.add(path)
    r, g, b, a = BADASS_TINT
    applied = 0
    for mat in _holo_materials(pawn):          # body, head and both wrist lasers: TPS tints all four (MI_BadAss_DigiJack_*)
        try:
            mat.SetVectorParameterValue(ParameterName=BADASS_TINT_PARAM, Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
            mat.SetVectorParameterValue(ParameterName="p_DigiStructColor", Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
            applied += 1
        except Exception:
            unrealsdk.logging.error("[Doppelganger] badass tint failed: " + traceback.format_exc().splitlines()[-1])
    if diag.enabled:
        diag.info(f"[Doppelganger] badass tint applied to {applied} material instance(s)")


def _holo_materials(pawn: UObject, lasers_only: bool = False) -> list[UObject]:
    """
    The writable instances for a clone: per-pawn body, per-clone head child,
    and the two wrist-laser children. lasers_only=True returns just the
    lasers (the coordinated effects drive body/head themselves).
    """
    out = []
    if lasers_only:
        return _laser_materials(pawn)
    try:
        mesh = pawn.Mesh
        if mesh is not None:
            body = mesh.GetMaterial(0)
            if body is not None:
                body_path = body._path_name()
                if not body_path.startswith(pawn._path_name()):
                    body = mesh.CreateAndSetMaterialInstanceConstant(ElementIndex=0)
                out.append(body)
    except Exception:
        pass
    try:
        head = pawn.HeadMesh
        if head is not None:
            hm = head.GetMaterial(0)
            if hm is not None and not hm._path_name().startswith(head._path_name()):
                hm = head.CreateAndSetMaterialInstanceConstant(ElementIndex=0)
            if hm is not None:
                out.append(hm)
    except Exception:
        pass
    # The wrist lasers (BodyClass composition static meshes) digistruct with the
    # body in TPS; each gets its own per-clone child instance too.
    out += _laser_materials(pawn)
    return out


def _laser_materials(pawn: UObject) -> list[UObject]:
    out = []
    try:
        for comp in pawn.AllComponents:
            try:
                if comp.Class.Name != "StaticMeshComponent":      # an attribute miss raised for every other component
                    continue
                mesh = comp.StaticMesh
            except Exception:
                continue
            if mesh is None or "WristLaser" not in mesh.Name:
                continue
            lm = comp.GetMaterial(0)
            if lm is not None and not lm._path_name().startswith(comp._path_name()):
                lm = comp.CreateAndSetMaterialInstanceConstant(ElementIndex=0)
            if lm is not None:
                out.append(lm)
    except Exception:
        pass
    return out


def _drive_holo(now: float) -> None:
    global _holo_started
    if _holo_started is None:
        _holo_started = now
    t = now - _holo_started
    if HOLO_RAMP_SECONDS:
        amount = HOLO_RAMP_MAX * (t % HOLO_RAMP_SECONDS) / HOLO_RAMP_SECONDS
    elif HOLO_WAVE == "saw":
        amount = HOLO_TOGGLE_LO + (HOLO_TOGGLE_HI - HOLO_TOGGLE_LO) * ((t * HOLO_PULSE_HZ) % 1.0)
    else:
        phase = 0.5 + 0.5 * math.sin(2.0 * math.pi * HOLO_PULSE_HZ * t)
        amount = HOLO_TOGGLE_LO + (HOLO_TOGGLE_HI - HOLO_TOGGLE_LO) * phase
    for entry in list(_clones):
        pawn = _resolve_pawn(entry["path"])
        if pawn is None:
            continue
        if entry["path"] not in _spawn_in_done:
            continue  # still digistructing in; _drive_spawn_in owns its materials
        if HOLO_MODE == "zero":
            if entry["path"] not in _zero_applied:
                _zero_applied.add(entry["path"])
                _apply_zero_hologram(pawn)
            continue
        for mat in _holo_materials(pawn):
            try:
                key = mat._path_name()
                if HOLO_MODE == "pattern":
                    if key not in _holo_initialised:
                        _holo_initialised.add(key)
                        mat.SetScalarParameterValue(ParameterName="p_DigiStructEnable", Value=0.0)
                        mat.SetScalarParameterValue(ParameterName="p_DigistructToggle", Value=0.0)
                        mat.SetScalarParameterValue(ParameterName="p_EnablePowerEmissive", Value=HOLO_POWER_EMISSIVE)
                        try:
                            tex = unrealsdk.find_object("Texture2D", HOLO_PATTERN_TEXTURE)
                            mat.SetTextureParameterValue(ParameterName="p_Pattern", Value=tex)
                        except Exception:
                            diag.info(f"[Doppelganger] pattern texture {HOLO_PATTERN_TEXTURE} not found")
                        mat.SetScalarParameterValue(ParameterName="p_PatternIntensity", Value=HOLO_PATTERN_INTENSITY)
                        r, g, b, a = HOLO_PATTERN_COLOR
                        mat.SetVectorParameterValue(ParameterName="p_PatternColor", Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
                        mat.SetVectorParameterValue(ParameterName="p_PatternChannelScale", Value=unrealsdk.make_struct("LinearColor", R=1.0, G=1.0, B=1.0, A=0.0))
                    off = (t * HOLO_PATTERN_SCROLL) % 1.0
                    mat.SetVectorParameterValue(
                        ParameterName="p_PatternScalePosition",
                        Value=unrealsdk.make_struct("LinearColor", R=HOLO_PATTERN_SCALE, G=HOLO_PATTERN_SCALE, B=off, A=off * 0.5),
                    )
                    continue
                if key not in _holo_initialised:
                    _holo_initialised.add(key)
                    mat.SetScalarParameterValue(ParameterName="p_DigistructToggle", Value=HOLO_TOGGLE_VALUE)
                    mat.SetScalarParameterValue(ParameterName="p_EnablePowerEmissive", Value=HOLO_POWER_EMISSIVE)
                    r, g, b, a = _clone_color(entry["path"])
                    mat.SetVectorParameterValue(
                        ParameterName="p_DigiStructColor",
                        Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a),
                    )
                mat.SetScalarParameterValue(ParameterName="p_DigiStructEnable", Value=amount)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Spawn-in: TPS's Doppelganger_Summon_Alt, decoded from the TPS package.
# EffectDuration 2.0, and a coordinated effect's curves run on NORMALISED
# time (every BL2/TPS effect curve tops out at InVal 1.0 whether the effect
# lasts 0.25s or 5s), so:
#   p_DigiStructEnable 0.5 -> 5.0 over 0.8 x 2.0 = 1.6s; and 0.5 draws
#   nothing at all, so the clone stays invisible for its first ~0.2s;
#   p_DigistructToggle 1 until 1.6s, then 0 (effect off).
# Health decay starts when the effect ends (2.0s): TPS clones live 11.0s
# (tpstiming) = that 2.0s + nine more 10% ticks. The old values (1 -> 5 over
# 0.8s, decay from ~1s) read as "fading in too fast / respawning too quickly
# after a death" side by side.
SPAWN_IN_SECONDS = 1.6
SPAWN_IN_RAMP_SECONDS = 1.6
SPAWN_IN_START = 0.5
DECAY_START_SECONDS = 2.0
SPAWN_IN_PARTICLE = ""   # BL2's re-rez cloud was the stand-in before the TPS systems came in
_spawn_in_done: set[str] = set()
_spawn_in_started: set[str] = set()


def _hide_pawn_now(pawn: UObject) -> None:
    """Every visible piece off this frame, before the death pipeline runs."""
    _freeze_ai(pawn, "hide")
    try:
        pawn.bHidden = True
    except Exception:
        pass
    for comp_name in ("Mesh", "HeadMesh"):
        try:
            comp = getattr(pawn, comp_name, None)
            if comp is not None:
                comp.SetHidden(True)
        except Exception:
            pass
    try:
        for comp in pawn.AllComponents:
            try:
                comp.SetHidden(True)
            except Exception:
                pass
    except Exception:
        pass


def _spawn_fx(pawn: UObject, path: str, offset=(0.0, 0.0, 0.0), pitch: int = 0, scale: float = 1.0,
              base: str = "feet", attach: bool = True, label: str = "", disable=()):
    """
    Spawn a particle system on a pawn the way a coordinated effect entry would:
    at Location + offset, pawn yaw + pitch, scaled, attached. BL2 swaps in the
    PhysX variant itself when the PhysX level allows (PhysxParticleSystemRef),
    the same way the game does it, so Part_DigiJack_Spawn_Shock becomes
    Part_Generator_Shock_Px on machines that run those.
    """
    template = _find_object_any(path, "ParticleSystem")
    if template is None:
        diag.info(f"[Doppelganger] fx {label or path}: not found")
        return None
    try:
        effective = template.EffectiveParticleSystemAfterPhysXMutator()
        if effective is not None and effective != template:
            diag.info(f"[Doppelganger] fx {label or path}: PhysX variant {effective.Name}")
            template = effective
    except Exception:
        pass
    try:
        base_z = pawn.Location.Z
        if base == "feet":
            try:
                base_z -= float(pawn.CylinderComponent.CollisionHeight)
            except Exception:
                base_z -= DIGIJACK_COLLISION_HEIGHT
        loc = unrealsdk.make_struct("Vector", X=pawn.Location.X + offset[0], Y=pawn.Location.Y + offset[1], Z=base_z + offset[2])
        rot = unrealsdk.make_struct("Rotator", Pitch=int(pitch), Yaw=int(pawn.Rotation.Yaw), Roll=0)
        track = RING_COUNTER_CLIMB.get(path.split(".")[-1])
        if track is not None:
            attach = False      # the component itself is moved every frame; an attached one could not be
        comp = pawn.WorldInfo.MyEmitterPool.SpawnEmitter(EmitterTemplate=template, SpawnLocation=loc, SpawnRotation=rot,
                                                         AttachToActor=pawn if attach else None)
        if comp is not None and scale != 1.0:
            try:
                comp.SetScale(scale)
            except Exception:
                pass
        if comp is not None and track is not None:
            now = time.monotonic()
            _tracked_fx.append({"comp": comp, "x": loc.X, "y": loc.Y, "z0": loc.Z, "t0": now, "dz": track[0], "until": now + track[1]})
        for emitter_name in disable:
            try:
                comp.SetEmitterEnable(EmitterName=emitter_name, bNewEnable=False)
            except Exception:
                unrealsdk.logging.error(f"[Doppelganger] fx {label}: SetEmitterEnable({emitter_name}) failed: " + traceback.format_exc())
        return comp
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] fx {label or path} failed: " + traceback.format_exc())
        return None


def _drive_tracked_fx() -> None:
    """Walk counter-climbing emitter components (see RING_COUNTER_CLIMB) each frame; drop them when done."""
    if not _tracked_fx:
        return
    now = time.monotonic()
    for fx in list(_tracked_fx):
        if now >= fx["until"]:
            _tracked_fx.remove(fx)
            continue
        try:
            z = fx["z0"] + fx["dz"] * (now - fx["t0"])
            fx["comp"].SetTranslation(NewTranslation=unrealsdk.make_struct("Vector", X=fx["x"], Y=fx["y"], Z=z))
        except Exception:
            _tracked_fx.remove(fx)


def _drive_fx_schedule(entry: dict, pawn: UObject, elapsed: float, schedule, key: str, label: str) -> None:
    """Fire each (system, time, ...) of a schedule once as `elapsed` passes its time."""
    done = entry.setdefault(key, set())
    for k, (path, at, offset, pitch, scale, base) in enumerate(schedule):
        if k in done or elapsed < at:
            continue
        done.add(k)
        _spawn_fx(pawn, path, offset, pitch, scale, base=base, label=f"{label} {path.split('.')[-1]}")


def _ensure_burst_material() -> None:
    """Once per session: the DeRez cube emitters get the neutral-multiply instance (see BURST_CUBE_COLOR)."""
    global _burst_material_done
    if _burst_material_done:
        return
    _burst_material_done = True
    try:
        parent = _find_object_any(BURST_CUBE_MASTER, "Material")
        modules = [m for m in (_find_object_any(x, "ParticleModuleRequired") for x in BURST_CUBE_MODULES) if m is not None]
        if parent is None or not modules:
            diag.info(f"[Doppelganger] burst material: master={parent} modules={len(modules)}; left as is")
            return
        mic = unrealsdk.construct_object("MaterialInstanceConstant", parent.Outer, "MIC_DigiJackBurstCubes", 0, None)
        mic.SetParent(NewParent=parent)
        r, g, b, a = BURST_CUBE_COLOR
        mic.SetVectorParameterValue(ParameterName="Color_Multiply", Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
        for m in modules:
            m.Material = mic
        diag.info(f"[Doppelganger] burst material: {len(modules)} cube emitter(s) -> {mic} Color_Multiply={BURST_CUBE_COLOR}")
    except Exception:
        unrealsdk.logging.error("[Doppelganger] burst material setup failed: " + traceback.format_exc())


_sound_warned: set[str] = set()


# Jack talks a lot. Every line the mod triggers itself goes through _trigger_dialog, so the setting
# is applied here rather than in each caller (a player, 2026-09-22). The two Inspire tags are exempt:
# they are the skill's payoff rather than chatter, and the screen effect waits on the line ending.
CHATTER_ALWAYS = ("VOBD_Gen_Start_Inspiration", "VOBD_Gen_React_Disappointment")
_chatter_option = None
_chatter_skipped = 0


CHATTER_CHOICES = ("Every time", "Half as often", "A quarter as often", "Off")
_chatter_forced = None


def chatter_chance() -> float:
    value = _chatter_forced if _chatter_forced is not None else (
        str(_chatter_option.value) if _chatter_option is not None else CHATTER_CHOICES[0])
    return {"Every time": 1.0, "Half as often": 0.5, "A quarter as often": 0.25, "Off": 0.0}.get(value, 1.0)


def _chatter_changed(value) -> None:
    global _chatter_forced
    _chatter_forced = str(value)


# Jack's oxygen gasps (setting, off by default; the Enforcer session's request, 2026-11-01): the breathing loop BL2 plays
# when the shield breaks is the Pre-Sequel's Oz-kit breathing, a loud gasp players found distracting. Off: the loop's
# start is the same "break" event as its stop, which stops nothing that plays, so the gasp never starts; no empty slot
# for the engine to meet, and not Gaige's breathing either (the body class is Jack's own copy).
# The same setting drops the Oz-kit exertion dialog lines (VOBD_PL_* with Jump, Land or Breathing), blocked in
# skills._on_dialog_chatter for the local Jack (the Enforcer session's second request, 2026-11-01).
_breathing_option = None
JACK_BODY_PATH = "GD_Doppelganger_Streaming.BodyClass_Mechromancer"
EXERTION_PREFIX = "VOBD_PL_"
EXERTION_WORDS = ("Jump", "Land", "Breathing")


def make_breathing_option():
    global _breathing_option
    from mods_base import BoolOption
    _breathing_option = BoolOption(
        "Jack's oxygen-kit lines", False, "On", "Off",
        description="Jack's oxygen-kit gasps and grunts: when his shield breaks, and when he jumps and lands.",
        **diag.on_change(lambda option, value: _breathing_changed(value)))
    return _breathing_option


def exertion_dropped(name: str) -> bool:
    """A dialog event that the setting drops while off."""
    return (not _breathing_on() and name.startswith(EXERTION_PREFIX)
            and any(w in name for w in EXERTION_WORDS))


def _breathing_on(value=None) -> bool:
    if value is not None:
        return bool(value)
    return bool(_breathing_option.value) if _breathing_option is not None else False


def _apply_breathing(body, value=None) -> None:
    start = _find_object_any(JACK_BREATHING[0], "AkEvent")
    stop = _find_object_any(JACK_BREATHING[1], "AkEvent")
    try:
        if start is not None and stop is not None and len(body.BreathingLoops):
            body.BreathingLoops[0].StartAkEvent = start if _breathing_on(value) else stop
            body.BreathingLoops[0].StopAkEvent = stop
    except Exception:
        unrealsdk.logging.error("[Doppelganger] dialog: breathing loop swap failed: " + traceback.format_exc())


def _breathing_changed(value) -> None:
    """Applied with the value handed over (the option's own value is set after this returns)."""
    try:
        body = unrealsdk.find_object("BodyClassDefinition", JACK_BODY_PATH)
    except Exception:  # noqa: BLE001
        body = None
    if body is not None:
        _apply_breathing(body, value)


def make_chatter_option():
    global _chatter_option
    from mods_base import SpinnerOption
    _chatter_option = SpinnerOption(
        "Jack's chatter", CHATTER_CHOICES[0], list(CHATTER_CHOICES),
        description="How often Jack speaks his own lines. Inspire is never held back.",
        **diag.on_change(lambda option, value: _chatter_changed(value)))
    return _chatter_option


def _trigger_dialog(pawn: UObject, tag_path: str, label: str, chatter: bool = True) -> bool:
    """GearboxDialogComponent.TriggerEvent(EventTag) on the pawn's own dialog component; what Behavior_TriggerDialogEvent does.

    The chatter setting is not applied here any more: gating the mod's own calls covered the clone
    lines and the action skill line and nothing else, while Sponsored By, Leadership, Promote the
    Ranks and the rest are triggered by the Pre-Sequel's own behaviour graphs, which never come
    through this function (user, 2026-09-22). skills._on_dialog_chatter gates the dialog component
    instead, which is where all of them meet."""
    tag = _find_object_any(tag_path, "WillowDialogEventTag")
    if tag is None:
        if tag_path not in _sound_warned:
            _sound_warned.add(tag_path)
            unrealsdk.logging.warning(f"[Doppelganger] {label} line: event tag {tag_path} not found")
        return False
    try:
        comp = pawn.DialogComponent
        if comp is None:
            return False
        comp.TriggerEvent(EventTag=tag)
        return True
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] {label} line: TriggerEvent failed: " + traceback.format_exc())
        return False


def _stop_sounds(pawn: UObject, label: str) -> None:
    """WillowPawn.StopSounds (native): silence what the pawn is still playing; the hologram hum; before its death / de-rez sound."""
    try:
        pawn.StopSounds()
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] {label}: StopSounds failed: " + traceback.format_exc())


def _play_sound(actor: UObject, path: str, label: str, fallback: str | None = None, not_replicated: bool = False) -> bool:
    """
    PlayAkEvent `path` on the actor. bStopWhenOwnerDestroyed is off by default
    in Actor.PlayAkEvent; without it the clone's hologram hum outlived the
    pawn; so every sound here dies with its actor. One warning per missing event.

    not_replicated: a replicated PlayAkEvent on the LOCAL PLAYER's own pawn is
    inaudible (measured: PostAkEvent/PlayAkEvent returned playing ids yet
    nothing was heard; bNotReplicated=True and a world post at the pawn's
    location were heard); the owner is skipped as if a client would hear it
    itself. Sounds meant for the player's pawn pass True; clones keep the
    replicated default, which is audible for them.
    """
    for candidate in (path, fallback):
        if not candidate:
            continue
        try:
            event = _find_object_any(candidate, "AkEvent")
        except Exception:
            event = None
        if event is None:
            if candidate not in _sound_warned:
                _sound_warned.add(candidate)
                unrealsdk.logging.warning(f"[Doppelganger] {label} sound: AkEvent {candidate} not found")
            continue
        try:
            _tf = time.perf_counter()
            dlcbundle.ensure(event)
            _tp = time.perf_counter()
            actor.PlayAkEvent(InSoundCue=event, bNotReplicated=not_replicated, bStopWhenOwnerDestroyed=True)
            if time.perf_counter() - _tf > 0.05:
                diag.info(f"[Doppelganger] timing: {label} sound: ensure {1000 * (_tp - _tf):.0f} ms, PlayAkEvent {1000 * (time.perf_counter() - _tp):.0f} ms")
            return True
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] {label} sound failed: " + traceback.format_exc())
            return False
    return False


def _play_death_burst(pawn: UObject, sound: bool = True) -> None:
    """The TPS death burst at the body's centre, scaled like the de-summon entry, plus the death sound."""
    _ensure_burst_material()
    spawned = 0
    bursts = DEATH_BURST_PARTICLES
    if not any(_find_object_any(ps, "ParticleSystem") is not None for ps, _ in bursts):
        bursts = DEATH_BURST_FALLBACK
    for ps_path, height in bursts:
        try:
            offset_z = height - DIGIJACK_COLLISION_HEIGHT   # heights are from the feet; _spawn_fx works from the centre
            if _spawn_fx(pawn, ps_path, (0.0, 0.0, offset_z), 0, DEATH_BURST_SCALE, base="centre", attach=False, label="death burst") is not None:
                spawned += 1
        except Exception:
            unrealsdk.logging.error("[Doppelganger] death burst particle failed: " + traceback.format_exc())
    if DEATH_SOUND and sound:
        _play_sound(pawn, DEATH_SOUND, "death", fallback=DEATH_SOUND_FALLBACK)
    if diag.enabled:
        diag.info(f"[Doppelganger] death burst on {pawn}: {spawned} particle system(s)")


def _replicate_fade(pawn: UObject, seconds: float, label: str) -> None:
    """WillowPawn's own replicated material fade (MatScalarFadeInfo), started alongside our ramp with
    the same curve: it reaches clients within a net update, and they take it as the moment the clone
    starts to go (burst, dissolve). bHidden alone told them a quarter second late (2026-09-17)."""
    try:
        pawn.Behavior_MaterialScalarFade(ScalarName="p_DigiStructEnable", StartValue=5.0, EndValue=DEREZ_RAMP_END, FadeTime=seconds)
    except Exception:  # noqa: BLE001
        unrealsdk.logging.error(f"[Doppelganger] replicated fade ({label}) failed: " + traceback.format_exc().splitlines()[-1])


def _begin_death(entry: dict, pawn: UObject, now: float) -> None:
    """
    A clone dying mid-skill (TPS pacing): burst + dissolve now, body hidden at
    DEATH_DISSOLVE_SECONDS, actor destroyed and the replacement spawned at
    DEATH_SECONDS. The pawn is kept alive in between only so the slot timing
    holds.
    """
    entry["derez_until"] = now + DEATH_SECONDS
    entry["death_start"] = now
    try:
        pawn.SetHealth(max(1.0, pawn.GetHealth()))
    except Exception:
        pass
    _dt = time.perf_counter()
    try:
        skills.on_clone_died(pawn, entry.get("badass", False), leadership=not entry.get("no_leadership"))
    except Exception:
        unrealsdk.logging.error("[Doppelganger] skills.on_clone_died failed: " + traceback.format_exc().splitlines()[-1])
    _dt = diag.section("digijack.death skills (this frame)", _dt)
    _stop_sounds(pawn, "death")
    _replicate_fade(pawn, DEATH_DISSOLVE_SECONDS, "death")
    if CLONE_DEATH_TAG:
        _trigger_dialog(pawn, CLONE_DEATH_TAG, "clone death")
    if DEATH_EFFECT:
        _apply_coordinated_effect(pawn, DEATH_EFFECT, label="death burst")
    else:
        _play_death_burst(pawn)
    diag.section("digijack.death sound+fade+line+burst", _dt)


# --- for other mods (Extra Skill Trees' Divide and Conquer: Lateral Transfer) ------------------------------
def live_clone_paths() -> list:
    """Paths of the Digi-Jacks that are up (not de-rezzing after a death)."""
    return [e["path"] for e in _clones if e.get("derez_until") is None]


def kill_clone(path: str, label: str = "") -> dict | None:
    """Kill one of our Digi-Jacks through its death path, as if it had died: burst, dissolve and on_clone_died
    (Leadership, Optimism, Collaborate, ...). Returns its entry, or None when it is not ours or already going.
    The upkeep loop replaces it once the body is gone, unless another clone was registered first
    (spawn_clone_at)."""
    for entry in _clones:
        if entry["path"] != path:
            continue
        if entry.get("derez_until") is not None:
            return None
        pawn = _resolve_pawn(path)
        if pawn is None:
            return None
        diag.info(f"[Doppelganger] clone killed by {label or 'another mod'} (side={entry['side']}): {pawn}")
        _begin_death(entry, pawn, _game_now())
        return entry
    return None


def spawn_clone_at(location, side: float, label: str = "", extra: bool = False) -> UObject | None:
    """A Digi-Jack at a given spot (Lateral Transfer puts one where Jack stood), spawned and registered the way the
    upkeep loop spawns a replacement, so the loop does not top up past MAX_CLONES. None while the skill is not
    running.

    extra=True (Divide and Conquer) registers one on top of the set instead: it is left out of the MAX_CLONES count
    and the taken sides, so the loop keeps the usual two as well, and it is never leashed, so it only dies to damage
    and decay. It retires with the others when the skill ends, and its death runs the usual death path."""
    global _spawn_serial
    skill = _action_skill
    if not _active or skill is None or _duration_expired:
        return None
    _spawn_serial += 1
    try:
        badass = skills.badass_roll(first=(_spawn_serial == 1))
    except Exception:
        badass = False
    new_pawn = _spawn_clone(skill.DeathTrap, side, badass, at=location)
    path = _pawn_path(new_pawn) if new_pawn is not None else None
    if path is None:
        return None
    entry = {"path": path, "side": side, "spawned": _game_now(), "cfx": _pending_cfx.pop(path, False), "badass": badass,
             "health_mult": skills.clone_health_multiplier(badass),
             "spawn_health_fraction": skills.optimism_spawn_health_fraction()}
    if extra:
        entry["extra"] = True
    _clones.append(entry)
    diag.info(f"[Doppelganger] {'extra ' if extra else ''}clone spawned for {label or 'another mod'} at "
              f"({location[0]:.0f}, {location[1]:.0f}, {location[2]:.0f}): {new_pawn}")
    return new_pawn


def _freeze_ai(pawn: UObject, label: str) -> None:
    """
    Deliberately a no-op. Every attempt to stop a retiring clone's AI at skill
    end crashed BL2 when the clone was mid attack-loop: HoldAIForMatinee, the
    scripted no-attack flags, and pausing the mesh animation (2026-09-13, four
    crash runs). BL2's Action_AttackLoop only defines PlayLoopAnim inside its
    Attack state (TPS added a class-level stub), so anything that makes the
    action leave that state with a loop callback pending dies with "Failed to
    find function PlayLoopAnim". The engine's own death pipeline and a plain
    Destroy() tear the action down safely, so the AI is left running until
    then; the bolts it would still fire are destroyed at spawn instead
    (_suppress_retiring_projectiles).
    """
    return


_dead_paths: set[str] = set()          # every clone ever handed to cleanup this map: its projectiles are dropped for good
_zombies: dict[str, dict] = {}         # cleaned-up pawns still to be confirmed gone -> escalation state


def _watch_zombie(pawn: UObject) -> None:
    """Destroy() can silently fail on a live pawn (measured 2026-09-13: an invisible clone kept attacking for a minute);
    confirm the pawn is gone next tick and escalate through the engine's own death path if it is not."""
    try:
        path = pawn._path_name()
    except Exception:
        return
    _dead_paths.add(path)
    _zombies[path] = {"deadline": time.monotonic() + 0.5, "stage": 0}


def _reap_zombies() -> None:
    if not _zombies:
        return
    now = time.monotonic()
    for path, z in list(_zombies.items()):
        if now < z["deadline"]:
            continue
        pawn = _resolve_pawn(path)
        gone = pawn is None
        if not gone:
            try:
                gone = bool(pawn.bDeleteMe)
            except Exception:
                gone = True
        if gone:
            if z["stage"]:
                diag.info(f"[Doppelganger] zombie {path.split('.')[-1]} confirmed gone after stage {z['stage']}")
            _zombies.pop(path, None)
            continue
        if z["stage"] == 0:
            alive = False
            try:
                alive = pawn.GetHealth() > 0 and pawn.Controller is not None
            except Exception:
                alive = False
            if alive:
                diag.info(f"[Doppelganger] zombie {path.split('.')[-1]}: still alive after Destroy(); killing through the engine")
                try:
                    pawn.SetHealth(0.0)
                except Exception:
                    unrealsdk.logging.error("[Doppelganger] zombie SetHealth(0) failed: " + traceback.format_exc().splitlines()[-1])
            z.update(stage=1, deadline=now + 1.0)
        elif z["stage"] == 1:
            # Behavior_Destroy, not Destroy: a native-index function called from Python is dropped
            # and "returned False" every time, so this step never removed anything (2026-09-26)
            try:
                pawn.Behavior_Destroy()
                diag.info(f"[Doppelganger] zombie {path.split('.')[-1]}: Behavior_Destroy -> "
                          f"{'removed' if bool(pawn.bDeleteMe) else 'still there'}")
            except Exception:
                unrealsdk.logging.error("[Doppelganger] zombie Behavior_Destroy failed: " + traceback.format_exc().splitlines()[-1])
            z.update(stage=2, deadline=now + 2.0)
        else:
            diag.info(f"[Doppelganger] zombie {path.split('.')[-1]}: giving up; its projectiles stay suppressed")
            _zombies.pop(path, None)


def _retiring_clone_paths() -> set[str]:
    """Paths of clones that are de-rezzing, dying or already hidden; their new projectiles are dropped."""
    paths = {entry["path"] for entry in all_clone_entries() if entry.get("derez_start") is not None or entry.get("death_start") is not None}
    paths |= _dead_paths
    for d in _ending_derez:
        if d.get("path"):
            paths.add(d["path"])
    return paths


_suppressed_logged: set[str] = set()


@hook("WillowGame.WillowProjectile:PostBeginPlay", Type.POST)
def _suppress_retiring_projectiles(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("digijack._suppress_retiring_projectiles")
    """A retiring clone keeps its attack loop (see _freeze_ai); its bolts and lobs are destroyed as they spawn."""
    if not _clones and not _ending_derez and not _dead_paths:
        return
    try:
        inst = obj.Instigator
        if inst is None:
            return
        path = inst._path_name()
        if path not in _retiring_clone_paths():
            return
        obj.Destroy()
        if path not in _suppressed_logged:
            _suppressed_logged.add(path)
            diag.info(f"[Doppelganger] dropped a projectile from retiring clone {inst.Name}")
    except Exception:
        pass


def _begin_derez(entry: dict, pawn: UObject, now: float) -> None:
    """Start the 1s de-rez: pose held by TPS's Derez definition, material digistructing out, then cleanup."""
    entry["derez_until"] = now + DEREZ_SECONDS
    entry["derez_start"] = now
    try:
        pawn.SetHealth(max(1.0, pawn.GetHealth()))
    except Exception:
        pass
    _stop_sounds(pawn, "de-rez")
    _replicate_fade(pawn, DEREZ_RAMP_SECONDS, "de-rez")
    # No de-rez special move: replacing the attack loop's special move on a
    # PlayerMaster-owned clone crashed BL2 every time ("Failed to find function
    # PlayLoopAnim in Action_AttackLoop", 5 of 5 runs, 2026-09-13). The clone
    # keeps animating under the digistruct-out until it is destroyed.
    _freeze_ai(pawn, "de-rez")      # after the de-rez move starts: the pose it holds is frozen, no more anim notifies
    if DEREZ_SOUND:
        _play_sound(pawn, DEREZ_SOUND, "de-rez")
    entry["cfx"] = USE_TPS_EFFECTS and _apply_coordinated_effect(pawn, DESUMMON_EFFECT, label="de-summon effect")


def _drive_derez(now: float) -> None:
    """
    Material digistruct-out: the slow de-rez (skill end / fallback) at
    DEREZ_RAMP_SECONDS, the death dissolve at DEATH_DISSOLVE_SECONDS followed
    by hiding the body outright.
    """
    jobs = [(entry, entry["derez_start"], now, DEREZ_RAMP_SECONDS) for entry in _clones if entry.get("derez_start") is not None]
    jobs += [(entry, entry["death_start"], now, DEATH_DISSOLVE_SECONDS) for entry in _clones
             if entry.get("death_start") is not None and entry.get("derez_start") is None]
    real = time.monotonic()
    jobs += [(d, d["start"], real, DEREZ_RAMP_SECONDS) for d in _ending_derez]
    for entry, start, clock, ramp in jobs:
        if ramp == DEATH_DISSOLVE_SECONDS and entry.get("hidden"):
            continue                # dissolved and hidden: nothing on screen to write to until the entry goes
        pawn = _resolve_pawn(entry["path"])
        if pawn is None:
            continue
        if entry in _ending_derez:
            _revalidate_fade_materials(entry, pawn, real)
        if ramp == DEREZ_RAMP_SECONDS and not entry.get("cfx"):
            _ensure_burst_material()
            _drive_fx_schedule(entry, pawn, clock - start, DESUMMON_PARTICLES, "desummon_fx", "de-summon")
        frac = min(1.0, (clock - start) / ramp)
        amount = 5.0 - (5.0 - DEREZ_RAMP_END) * frac
        for mat in _entry_materials(entry, pawn, lasers_only=bool(entry.get("cfx")) and ramp == DEREZ_RAMP_SECONDS):
            try:
                mat.SetScalarParameterValue(ParameterName="p_DigistructToggle", Value=1.0)
                mat.SetScalarParameterValue(ParameterName="p_DigiStructEnable", Value=amount)
            except Exception:
                pass
        if ramp == DEATH_DISSOLVE_SECONDS and frac >= 1.0 and not entry.get("hidden"):
            entry["hidden"] = True
            _hide_pawn_now(pawn)


# A retiring clone whose skill has already ended (the recall ends it at once now) can have its body material replaced
# while it fades: the engine re-dresses a pawn whose owner changed, and the fade kept writing to the cached instance no
# longer on screen, so the clone stood there unfaded until it was removed (user, 2026-09-29). Every 0.2 s the cached
# body instance is checked against the one the mesh shows, and re-bound if it is not.
_fade_rebind_logged = 0


def _revalidate_fade_materials(entry: dict, pawn: UObject, now: float) -> None:
    global _fade_rebind_logged
    if now - entry.get("mats_checked", 0.0) < 0.2:
        return
    entry["mats_checked"] = now
    cached = entry.get("mats_all") or []
    try:
        on_screen = pawn.Mesh.GetMaterial(0) if pawn.Mesh is not None else None
    except Exception:
        return
    if not cached or on_screen is None:
        return
    try:
        same = cached[0]._path_name() == on_screen._path_name()
    except Exception:
        same = False
    if same:
        return
    entry.pop("mats_all", None)
    entry.pop("mats_lasers", None)
    if _fade_rebind_logged < 4:
        _fade_rebind_logged += 1
        unrealsdk.logging.info(f"[Doppelganger] de-rez: {pawn.Name}'s body material was replaced mid-fade "
                               f"({on_screen.Name}); the fade follows the new one")


def _has_target(pawn: UObject) -> bool:
    """Whether the clone's AI is on someone (the tree's combat nodes outrank the chat)."""
    try:
        controller = pawn.Controller
        for field in ("Enemy", "Target", "CurrentTarget"):
            try:
                if getattr(controller, field) is not None:
                    return True
            except Exception:
                pass
        mind = getattr(pawn, "MyWillowMind", None)
        if mind is not None:
            try:
                if mind.GetTarget() is not None:
                    return True
            except Exception:
                pass
    except Exception:
        pass
    return False


_last_line_release = 0.0
_party_check_next = 0.0
PARTY_CHECK_SECONDS = 0.25     # every clone's IsTalking() each frame while a line waited (crowd perf, 2026-10-01)


def _is_talking(actor: UObject | None) -> bool:
    try:
        comp = actor.DialogComponent if actor is not None else None
        return bool(comp is not None and comp.IsTalking())
    except Exception:
        return False


def _party_talking() -> bool:
    """The player or any live clone mid-line (GearboxDialogComponent.IsTalking)."""
    try:
        if _pc is not None and _is_talking(_pc.Pawn):
            return True
    except Exception:
        pass
    for other in _clones:
        if _is_talking(_resolve_pawn(other["path"])):
            return True
    return False


def _drive_spawn_lines(now: float) -> None:
    """Release queued clone spawn lines one at a time, once nobody is talking (see SPAWN_LINE_*)."""
    global _last_line_release
    if now - _last_line_release < SPAWN_LINE_GAP:
        return          # a line just started; IsTalking() needs a moment to reflect it
    for entry in _clones:
        due = entry.get("spawn_line_due")
        if due is None or now < due:
            continue
        if entry.get("derez_start") is not None or entry.get("death_start") is not None:
            entry["spawn_line_due"] = None
            continue
        if now < entry.get("spawn_line_deadline", now):
            global _party_check_next
            if now < _party_check_next:
                return
            _party_check_next = now + PARTY_CHECK_SECONDS
            if _party_talking():
                return
        entry["spawn_line_due"] = None
        pawn = _resolve_pawn(entry["path"])
        if pawn is not None:
            _trigger_dialog(pawn, CLONE_SPAWN_TAG, "clone spawn")
            _last_line_release = now
        return          # one per tick


def _drive_idle_chat(now: float) -> None:
    """TPS's AI tree: Anim_DigiJack_IdleChat first 10-15 s after spawn, then every 15-20 s, only while idle."""
    if not USE_SPECIAL_MOVES:
        return
    for entry in _clones:
        if entry.get("derez_start") is not None or entry.get("death_start") is not None or entry["path"] not in _spawn_in_done:
            continue
        due = entry.get("chat_due")
        if due is None:
            entry["chat_due"] = entry.get("spawned", now) + random.uniform(*IDLE_CHAT_FIRST)
            continue
        if now >= due:
            pawn = _resolve_pawn(entry["path"])
            if pawn is None:
                continue
            if _has_target(pawn):
                entry["chat_due"] = now + 1.0      # a combat node has priority; look again shortly
                continue
            entry["chat_due"] = now + random.uniform(*IDLE_CHAT_RESET)
            _play_special_move(pawn, CLONE_IDLECHAT_SM, label="clone idle chat")


_pending_cfx: dict[str, bool] = {}   # pawn path -> summon effect applied (read when the clone entry is made)


def _prime_spawn_in(pawn: UObject, lasers_only: bool = False) -> None:
    """
    Materials into the start of the spawn-in curve (Toggle on, Enable at
    SPAWN_IN_START = nothing drawn). Called from the spawn itself so the pawn's
    first rendered frame is already invisible, not a fully formed clone that
    the driver only catches a frame later.
    """
    r, g, b, a = _clone_color(_pawn_path(pawn))
    for mat in _holo_materials(pawn, lasers_only=lasers_only):
        try:
            mat.SetScalarParameterValue(ParameterName="p_DigistructToggle", Value=1.0)
            mat.SetScalarParameterValue(ParameterName="p_DigiStructEnable", Value=SPAWN_IN_START)
            mat.SetVectorParameterValue(ParameterName="p_DigiStructColor", Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
        except Exception:
            pass


def _effect_off(mats) -> None:
    """Digistruct effect off on these instances: the resting hologram state."""
    for mat in mats:
        try:
            mat.SetScalarParameterValue(ParameterName="p_DigistructToggle", Value=0.0)
            mat.SetScalarParameterValue(ParameterName="p_DigiStructEnable", Value=0.0)
            _holo_initialised.discard(mat._path_name())
        except Exception:
            pass


def _entry_materials(entry: dict, pawn: UObject, lasers_only: bool) -> list[UObject]:
    """_holo_materials for a clone, resolved once per entry and kept for the effect's life: the
    component walk cost several ms a frame per clone during the summon and de-rez ramps (perf pass
    2026-09-15). The caller has just re-resolved the pawn by path, so its instances (outer'd to its
    mesh components) are alive too; the cache dies with the entry."""
    key = "mats_lasers" if lasers_only else "mats_all"
    mats = entry.get(key)
    if mats is None:
        mats = _holo_materials(pawn, lasers_only=lasers_only)
        if mats:
            entry[key] = mats
    return mats


def _drive_spawn_in(now: float) -> None:
    for entry in list(_clones):
        path = entry["path"]
        if path in _spawn_in_done:
            continue
        pawn = _resolve_pawn(path)
        if pawn is None:
            continue
        if "fx_start" not in entry:
            try:
                landed = int(pawn.Physics) != PHYS_FALLING
            except Exception:
                landed = True
            if landed or now - entry.get("spawned", now) >= SUMMON_LAND_TIMEOUT:
                entry["fx_start"] = now
                if diag.enabled:
                    diag.info(f"[Doppelganger] summon effect start {'(landed)' if landed else '(timeout)'} "
                                           f"{now - entry.get('spawned', now):.2f}s after spawn: {pawn}")
                for sound in SUMMON_SOUNDS:
                    _play_sound(pawn, sound, "summon")
                if PLAY_HOLOGRAM_HUM:
                    _play_sound(pawn, HOLOGRAM_HUM, "summon hum")
                if CLONE_SPAWN_TAG:
                    entry["spawn_line_due"] = now + SPAWN_LINE_MIN_DELAY
                    entry["spawn_line_deadline"] = now + SPAWN_LINE_TIMEOUT
            else:
                continue          # still falling: primed invisible, nothing playing yet
        age = now - entry["fx_start"]
        cfx = bool(entry.get("cfx"))
        # with the TPS effect running, the hand ramp only covers the lasers
        hand = _entry_materials(entry, pawn, lasers_only=cfx)
        if path not in _spawn_in_started:
            _spawn_in_started.add(path)
            if not cfx:
                _prime_spawn_in(pawn)
                if SPAWN_IN_PARTICLE:
                    try:
                        template = unrealsdk.find_object("ParticleSystem", SPAWN_IN_PARTICLE)
                        pawn.WorldInfo.MyEmitterPool.SpawnEmitter(EmitterTemplate=template, SpawnLocation=pawn.Location)
                    except Exception:
                        pass  # cosmetic; the material effect is the point
        if not cfx:
            _drive_fx_schedule(entry, pawn, age, SUMMON_PARTICLES, "summon_fx", "summon")
        if cfx and _DEBUG_CFX and age >= 1.0 and not entry.get("mid_logged"):
            entry["mid_logged"] = True
            _log_material_state(pawn, f"mid-summon (t={age:.2f})")
        if age < SPAWN_IN_RAMP_SECONDS:
            amount = SPAWN_IN_START + (5.0 - SPAWN_IN_START) * min(1.0, age / SPAWN_IN_RAMP_SECONDS)
            for mat in hand:
                try:
                    mat.SetScalarParameterValue(ParameterName="p_DigiStructEnable", Value=amount)
                except Exception:
                    pass
            continue
        # ramp finished: the hand-driven instances rest now; the coordinated
        # effect (if any) is still finishing on the body, so the final
        # re-assert on EVERY instance waits until it has ended and restored.
        if not entry.get("hand_done"):
            entry["hand_done"] = True
            _effect_off(hand)
        if age < (SUMMON_EFFECT_SECONDS + 0.1 if cfx else SPAWN_IN_SECONDS):
            continue
        if cfx and _DEBUG_CFX:
            _log_material_state(pawn, f"end of summon effect (t={age:.2f}, before re-assert)")
        _effect_off(_holo_materials(pawn))
        _spawn_in_done.add(path)


_DEBUG_CFX = True


def _log_material_state(pawn: UObject, label: str) -> None:
    if not diag.enabled:
        return
    """One line: Toggle/Enable as the body instance reports them (coordinator behaviour check)."""
    try:
        mats = _holo_materials(pawn)
        bits = []
        for mat in mats[:2]:
            vals = []
            for pname in ("p_DigistructToggle", "p_DigiStructEnable"):
                try:
                    ok, val = mat.GetScalarParameterValue(ParameterName=pname, OutValue=0.0)
                    vals.append(f"{val:.2f}" if ok else "-")
                except Exception:
                    vals.append("?")
            bits.append(f"{mat.Name}: T={vals[0]} E={vals[1]}")
        try:
            current = pawn.Mesh.GetMaterial(0)
        except Exception:
            current = None
        diag.info(f"[Doppelganger] materials {label}: {'; '.join(bits)}; Mesh[0]={current}")
    except Exception:
        pass


_TEXTURE_PARAMS = ("p_Diffuse", "p_Normal", "p_Masks")
_COLOUR_PARAMS = ("p_AColorShadow", "p_AColorMidtone", "p_AColorHilight", "p_BColorShadow", "p_BColorMidtone",
                  "p_BColorHilight", "p_CColorShadow", "p_CColorMidtone", "p_CColorHilight", "p_EmissiveColor")


REPARENT_PARENT = ZERO_HOLO_MIC        # material or instance the clone slots get re-parented onto
REPARENT_PACKAGE = ZERO_HOLO_PACKAGE
REPARENT_SCALARS: dict = {}            # extra scalar params written on the child
REPARENT_VECTORS: dict = {}            # extra vector params written on the child


def _apply_zero_hologram(pawn: UObject) -> None:
    """Re-parent each of the clone's slots onto REPARENT_PARENT, keeping Jack's textures/colours."""
    holo = None
    for cls in ("MaterialInstanceConstant", "Material", "MaterialInterface"):
        try:
            holo = unrealsdk.find_object(cls, REPARENT_PARENT)
            break
        except Exception:
            holo = None
    if holo is None:
        try:
            dlcbundle.load_package(REPARENT_PACKAGE)
            holo = unrealsdk.find_object("MaterialInterface", REPARENT_PARENT)
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] {REPARENT_PARENT} unavailable: " + traceback.format_exc())
            return
    for comp_name in ("Mesh", "HeadMesh"):
        try:
            comp = getattr(pawn, comp_name)
        except Exception:
            comp = None
        if comp is None:
            continue
        try:
            original = comp.GetMaterial(0)
            if original is None:
                continue
            # harvest Jack's values off the material we are replacing
            textures, colours = {}, {}
            for name in _TEXTURE_PARAMS:
                ok, val = original.GetTextureParameterValue(ParameterName=name, OutValue=None)
                if ok and val is not None:
                    textures[name] = val
            for name in _COLOUR_PARAMS:
                ok, val = original.GetVectorParameterValue(ParameterName=name, OutValue=unrealsdk.make_struct("LinearColor", R=1.0, G=1.0, B=1.0, A=1.0))
                if ok:
                    colours[name] = (val.R, val.G, val.B, val.A)
            comp.SetMaterial(ElementIndex=0, Material=holo)
            child = comp.CreateAndSetMaterialInstanceConstant(ElementIndex=0)
            for name, tex in textures.items():
                child.SetTextureParameterValue(ParameterName=name, Value=tex)
            for name, (r, g, b, a) in colours.items():
                child.SetVectorParameterValue(ParameterName=name, Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
            for pname, pval in REPARENT_SCALARS.items():
                child.SetScalarParameterValue(ParameterName=pname, Value=float(pval))
            for pname, (r, g, b, a) in REPARENT_VECTORS.items():
                child.SetVectorParameterValue(ParameterName=pname, Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
            diag.info(
                f"[Doppelganger] reparent {comp_name} -> {REPARENT_PARENT}: {len(textures)} texture(s), {len(colours)} colour(s), "
                f"scalars={REPARENT_SCALARS} -> {child}"
            )
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] zero hologram on {comp_name} failed: " + traceback.format_exc())


ZERO_HOLO_ENABLE = 2.0


# --- Digi-Jack appearance (Mods menu, one colour per clone) --------------------------------------
# The user's request (2026-09-25): pick each clone's colour. It is the Digi-Jack tint (DigiJack_Color /
# p_DigiStructColor, the two parameters the badass tint sets) on body, head and wrist lasers, applied
# at spawn. "Default" leaves each clone as it was (TPS cyan, badass orange). A Decepti0n look through
# Zer0's decoy hologram was tried and dropped (user, 2026-09-25).
COLOURS = {"Default": None, "Cyan": (0.0, 3.0, 4.0, 1.0), "Blue": (0.2, 1.2, 6.0, 1.0), "Red": (5.0, 0.3, 0.2, 1.0),
           "Orange": (4.0, 0.5, 0.1, 1.0), "Gold": (4.0, 2.6, 0.3, 1.0), "Green": (0.4, 4.5, 0.6, 1.0),
           "Purple": (2.6, 0.4, 5.0, 1.0), "Pink": (5.0, 0.8, 3.0, 1.0), "White": (3.0, 3.0, 3.0, 1.0)}
APPEARANCE_SIDES = ((-1.0, "First Digi-Jack"), (1.0, "Second Digi-Jack"))
_appearance: dict = {}          # side -> SpinnerOption
_clone_colours: dict = {}       # clone path -> the tint picked for it (re-applied if the head is re-dressed)


def make_appearance_option():
    from mods_base import DropdownOption, NestedOption, SpinnerOption
    children = []
    heads = list(_head_table())
    for side, title in APPEARANCE_SIDES:
        # the identifier stays the clone's title, which is what the color was saved under before the
        # head setting existed; display_name gives it the longer label
        opt = SpinnerOption(title, "Default", list(COLOURS), display_name=f"{title} color",
                            description="This Digi-Jack's hologram color. Default: cyan (orange as a badass).")
        _appearance[side] = opt
        # every head at first, so a saved choice survives the settings load; trimmed to the saved
        # choice by trim_head_choices() right after, and to the unlocked heads by refresh_head_choices()
        head = DropdownOption(f"{title} head", HEAD_SAME, [HEAD_SAME] + heads, display_name=f"{title} head",
                              description="The head this Digi-Jack wears. Same as Jack follows yours.",
                              **diag.on_change(lambda option, value: _head_choice_changed(value)))
        _head_options[side] = head
        children += [opt, head]
    return NestedOption("Digi-Jack appearance", children,
                        description="Each Digi-Jack's color and head, from the next summon on.")


# --- Digi-Jack heads (the user's request, 2026-09-25) -----------------------------------------------
# Each clone can wear any head the profile has unlocked, or follow the player's ("Same as Jack", the
# default). A chosen head goes on through the same engine call the player's head does
# (CustomizationData.ApplyCustomization on the new clone, before it animates) and gets the same
# hologram instances, built from that head mesh's own materials and prewarmed like the player's.
# The body class slot keeps following the player's head (loaded, so the engine applies it inside
# the spawn and ours goes on after it). A head's CD package is loaded at Jack's save load or when
# the head is picked in the menu, never in the spawn path; a clone whose head is not resident wears
# Jack's head instead. The list shows only unlocked heads: refreshed at Jack's save load and every
# ten seconds in play (unlocks are per profile).
HEAD_SAME = "Same as Jack"
HEAD_CHOICES_SECONDS = 10.0
_head_options: dict = {}        # side -> DropdownOption
_clone_heads: dict = {}         # clone path -> CustomizationData_Head path it was given
_head_choices_next = 0.0
_head_table_cache: dict | None = None
_chosen_head_warned: set = set()


def _head_table() -> dict:
    """Display name -> customs row, for the heads whose package was built (customs' own table)."""
    global _head_table_cache
    if _head_table_cache is None:
        try:
            from . import customs
            _head_table_cache = {r["name"]: r for r in customs._load_table() if r.get("kind") == "head"}
        except Exception:  # noqa: BLE001
            return {}
    return _head_table_cache


def _head_data_path(name: str) -> str | None:
    row = _head_table().get(name)
    return f"{row['package']}.{row['data']}" if row is not None else None


def _head_data(name: str):
    """The resident CustomizationData_Head for a display name, or None."""
    path = _head_data_path(name) if name and name != HEAD_SAME else None
    if path is None:
        return None
    try:
        return unrealsdk.find_object("CustomizationData_Head", path)
    except Exception:  # noqa: BLE001
        return None


def _head_choice(side: float) -> str:
    opt = _head_options.get(-1.0 if side < 0 else 1.0)
    return str(opt.value) if opt is not None else HEAD_SAME


def trim_head_choices() -> None:
    """After the settings load: until the unlocks are known, list only the saved choice."""
    for opt in _head_options.values():
        keep = [HEAD_SAME] + ([opt.value] if opt.value != HEAD_SAME else [])
        opt.choices[:] = keep


def refresh_head_choices(pc) -> str:
    """The head lists: Same as Jack plus the heads this profile has unlocked, in the table's order.
    A choice that is no longer unlocked goes back to Same as Jack. Needs Jack's definitions resident
    (they are while he is played); leaves the lists alone when it cannot tell."""
    if pc is None or not _head_options:
        return "no controller"
    try:
        from . import customs
        m = customs._manager()
    except Exception:  # noqa: BLE001
        m = None
    if m is None:
        return "no customization manager"
    unlocked = []
    for name, row in _head_table().items():
        d = customs._find("CustomizationDefinition", customs._def_path(row))
        if d is None:
            return f"{row['leaf']} not resident; lists unchanged"
        try:
            r = m.IsCustomizationUnlocked(Definition=d, Controller=pc, IsNew=0)
            if isinstance(r, tuple):
                r = r[0]
        except Exception:  # noqa: BLE001
            return "IsCustomizationUnlocked failed: " + traceback.format_exc().splitlines()[-1][:80]
        if r:
            unlocked.append(name)
    for opt in _head_options.values():
        want = [HEAD_SAME] + unlocked
        if opt.value not in want:
            opt.value = HEAD_SAME
        if list(opt.choices) != want:
            opt.choices[:] = want
    return f"{len(unlocked)} of {len(_head_table())} heads unlocked"


def _head_choices_tick(now: float, pc) -> None:
    global _head_choices_next
    if now < _head_choices_next:
        return
    _head_choices_next = now + HEAD_CHOICES_SECONDS
    try:
        if not characterslot.is_doppelganger_fast(pc):
            return
    except Exception:  # noqa: BLE001
        return
    refresh_head_choices(pc)


def _load_head(name: str) -> str:
    """Make one chosen head's data resident and rooted. Outside any engine load only."""
    row = _head_table().get(name)
    if row is None:
        return f"{name}: not in the head table"
    data = _head_data(name)
    if data is None:
        from . import customs
        package = row["package"] + "_SF"
        for attempt in (package, os.path.join(customs.TULIP_CONTENT, package + ".upk")):
            try:
                if unrealsdk.load_package(attempt) is not None:
                    break
            except Exception:  # noqa: BLE001
                continue
        data = _head_data(name)
    if data is None:
        return f"{name}: {row['package']} did not load"
    try:
        data.ObjectFlags = int(data.ObjectFlags) | 0x4000        # RF_RootSet: kept between maps
    except Exception:  # noqa: BLE001
        pass
    return f"{name} ready"


def preload_clone_heads(why: str) -> str:
    """The chosen heads' packages, at Jack's save load."""
    notes = []
    for side, opt in _head_options.items():
        if opt.value != HEAD_SAME:
            notes.append(_load_head(str(opt.value)))
    return f"{why}: " + ("; ".join(notes) if notes else "both Digi-Jacks wear Jack's head")


def _head_choice_changed(value: str) -> None:
    """Picked in the menu: load it now (the game is paused in the menu, not loading), so the next
    cast has it. Also runs at the settings load at startup, where there is no pawn and nothing loads."""
    try:
        if value == HEAD_SAME or _live_pc is None or _live_pc.Pawn is None:
            return
        unrealsdk.logging.info("[Doppelganger] Digi-Jack head: " + _load_head(str(value)))
    except Exception:  # noqa: BLE001
        pass


def _head_mics_for_mesh(mesh) -> list:
    """_head_mics for a head the player is not wearing: the textures come from the mesh's own
    materials instead of the player's head component. Same names, so a head the player also
    wears shares one set."""
    base = _find_material_instance(DIGIJACK_ASSETS["head_material"][1])
    if base is None or mesh is None:
        return []
    transient = unrealsdk.find_object("Package", "Transient")
    out = []
    mats = list(mesh.Materials)
    for i in range(max(1, len(mats))):
        name = f"DigiJackHead_{mesh.Name}_{i}"
        try:
            mic = unrealsdk.find_object("MaterialInstanceConstant", f"Transient.{name}")
        except Exception:  # noqa: BLE001
            mic = None
        if mic is None:
            mic = unrealsdk.construct_object("MaterialInstanceConstant", transient, name)
            mic.ObjectFlags = int(mic.ObjectFlags) | 0x4000
            mic.SetParent(NewParent=base)
            for pname, tex in _texture_params(mats[i] if i < len(mats) else None).items():
                mic.SetTextureParameterValue(ParameterName=pname, Value=tex)
        out.append(mic)
    return out


_chosen_prewarmed: set = set()


def _prewarm_chosen_heads() -> None:
    """From _prewarm_head's once-a-second pass: the chosen heads' instances ahead of any clone."""
    for opt in _head_options.values():
        data = _head_data(str(opt.value))
        if data is None or data.HeadMesh is None:
            continue
        leaf = data.HeadMesh.Name
        if leaf in _chosen_prewarmed:
            continue
        _head_mics_for_mesh(data.HeadMesh)
        _chosen_prewarmed.add(leaf)


def _apply_chosen_head(pawn: UObject, data) -> bool:
    """The chosen head on a new clone, the engine's way, then its hologram instances."""
    head = pawn.HeadMesh
    mesh = data.HeadMesh
    if head is None or mesh is None:
        return False
    if head.SkeletalMesh is None or head.SkeletalMesh._path_name() != mesh._path_name():
        diag.crumb(f"head: ApplyCustomization {data.Name} (chosen) on {pawn.Name}")
        data.ApplyCustomization(Target=pawn)
        diag.crumb("head: ApplyCustomization done")
        head = pawn.HeadMesh
        now_mesh = head.SkeletalMesh.Name if head is not None and head.SkeletalMesh is not None else None
        if now_mesh != mesh.Name:
            unrealsdk.logging.info(f"[Doppelganger] clone {pawn.Name}: {data.Name} did not go on (head mesh {now_mesh})")
            return False
    mics = _head_mics_for_mesh(mesh)
    if not mics:
        return False
    for i, mic in enumerate(mics):
        head.SetMaterial(ElementIndex=i, Material=mic)
    return True


def _apply_clone_head(pawn: UObject, side: float, name: str | None = None) -> None:
    """The head for a new clone: the menu's choice for its side (the caster's own, in co-op), or the player's."""
    if name is None:
        name = _cast_look(side)[1]
    path = _pawn_path(pawn) or ""
    _clone_heads.pop(path, None)
    if name != HEAD_SAME:
        data = _head_data(name)
        if data is not None:
            try:
                if _apply_chosen_head(pawn, data):
                    _clone_heads[path] = data._path_name()
                    if diag.enabled:
                        diag.detail(f"[Doppelganger] clone {pawn.Name} wears {name}")
                    return
            except Exception:  # noqa: BLE001
                unrealsdk.logging.error(f"[Doppelganger] clone head {name}: " + traceback.format_exc().splitlines()[-1])
        elif name not in _chosen_head_warned:
            _chosen_head_warned.add(name)
            unrealsdk.logging.info(f"[Doppelganger] Digi-Jack head {name} is not loaded yet; this clone wears Jack's head "
                                   f"(it loads at the next save load, or pick it again in the menu)")
    _apply_player_head(pawn)


def _appearance_colour(side: float) -> str:
    opt = _appearance.get(-1.0 if side < 0 else 1.0)
    return str(opt.value) if opt is not None else "Default"


def _apply_clone_colour(pawn: UObject, colour: tuple) -> None:
    r, g, b, a = colour
    for mat in _holo_materials(pawn):          # body, head and both wrist lasers, like the badass tint
        try:
            mat.SetVectorParameterValue(ParameterName=BADASS_TINT_PARAM, Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
            mat.SetVectorParameterValue(ParameterName="p_DigiStructColor", Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
        except Exception:
            pass


def _apply_clone_appearance(pawn: UObject, side: float, name: str | None = None) -> None:
    path = _pawn_path(pawn) or ""
    if name is None:
        name = _cast_look(side)[0]
    colour = COLOURS.get(name)
    if colour is None:
        _clone_colours.pop(path, None)
        return
    _clone_colours[path] = colour
    _apply_clone_colour(pawn, colour)
    if diag.enabled:
        diag.detail(f"[Doppelganger] clone {pawn.Name}: color {name}")


# --- co-op: each Jack's look on every machine (2026-10-06) --------------------------------------------------------
# A joined Jack's Digi-Jacks are spawned on the host, which dressed them in the HOST's menu colours and heads; and the
# look, the head swap and the spawn-in ramp are all Python on local actors, so nothing of them replicated: his own
# copy showed his clones in the archetype look, popping in with no summon effect (co-op test). Now:
#   - every joined Jack sends the host his look (colour + head per side) when it changes, every 15 s and at each cast;
#   - the host dresses his clones by it, and tags every clone it spawns (owner, side, spawn point, look) to everyone;
#   - each client dresses a replicated clone by its tag (its own player's clones by its live settings) and runs the
#     spawn-in ramp and summon particles itself (the summon sounds replicate from the host's pawn).
_remote_looks: dict = {}        # host: PlayerID -> {"c": [left, right], "h": [left, right]}
_look_sent = ("", 0.0)
_look_checked = 0.0
_clone_tags: list = []          # client: tags from the host, matched to replicated pawns by spawn point
CLONE_TAG_MATCH_DISTANCE = 600.0
CLONE_TAG_WAIT = 0.6            # a client waits this long for a clone's tag before dressing it in the default look


def _local_look() -> dict:
    return {"c": [_appearance_colour(-1.0), _appearance_colour(1.0)], "h": [_head_choice(-1.0), _head_choice(1.0)]}


def _cast_look(side: float) -> tuple:
    """(colour, head) for a new clone of the loaded cast: this machine's settings for its own player, else the look
    the caster's copy sent (the default look when none came: an older mod version, or no networking)."""
    i = 0 if side < 0 else 1
    if _cast_is_local():
        return _appearance_colour(side), _head_choice(side)
    try:
        look = _remote_looks.get(int(_cast_controller().PlayerReplicationInfo.PlayerID))
    except Exception:  # noqa: BLE001
        look = None
    if not look:
        return "Default", HEAD_SAME
    try:
        return str(look["c"][i]), str(look["h"][i])
    except Exception:  # noqa: BLE001
        return "Default", HEAD_SAME


def remote_look_received(pid, look: str) -> None:
    """Host: a joined Jack's look; his chosen heads are loaded now (a network message in play, never an engine load
    or the spawn path), so they are resident by his next cast."""
    import json
    if pid is None:
        return
    try:
        data = json.loads(look)
        new = {"c": [str(data["c"][0]), str(data["c"][1])], "h": [str(data["h"][0]), str(data["h"][1])]}
    except Exception:  # noqa: BLE001
        return
    if _remote_looks.get(pid) == new:
        return
    _remote_looks[pid] = new
    remotejack.coop_log(f"[Doppelganger] co-op: player {pid}'s Digi-Jack look: {new}")
    try:
        if _live_pc is not None and _live_pc.Pawn is not None:
            for name in set(new["h"]):
                if name != HEAD_SAME and name in _head_table() and _head_data(name) is None:
                    remotejack.coop_log("[Doppelganger] co-op: Digi-Jack head for player " + str(pid) + ": " + _load_head(name))
    except Exception:  # noqa: BLE001
        pass


def _coop_look_tick(pc, force: bool = False) -> None:
    """A joined Jack's copy: his look to the host when it changed, every 15 s, and (force) at his cast."""
    global _look_sent, _look_checked
    import json
    now = time.monotonic()
    if not force and now - _look_checked < 1.0:
        return
    _look_checked = now
    try:
        s = json.dumps(_local_look(), separators=(",", ":"))
    except Exception:  # noqa: BLE001
        return
    if not force and s == _look_sent[0] and now - _look_sent[1] < 15.0:
        return
    if coopnet.send_look(s):
        _look_sent = (s, now)


def _tag_clone(pawn: UObject, side: float) -> None:
    """Host: everyone learns this clone's owner, side and look (nothing when no one has joined)."""
    try:
        if len(list(pawn.WorldInfo.GRI.PRIArray)) < 2:
            return
        pc = _cast_controller() or _pc
        pid = int(pc.PlayerReplicationInfo.PlayerID)
        colour, head = _cast_look(side)
        coopnet.tell_clone(pid, side, pawn.Location, colour, head)
    except Exception:  # noqa: BLE001
        pass


def clone_tag_received(pid: int, side: float, loc: tuple, colour: str, head: str) -> None:
    now = time.monotonic()
    _clone_tags[:] = [t for t in _clone_tags if now - t["t"] < 10.0]
    _clone_tags.append({"t": now, "pid": pid, "side": side, "loc": loc, "colour": colour, "head": head})


def _take_clone_tag(pawn: UObject):
    """The unclaimed tag nearest this replicated clone, if one is close enough."""
    try:
        loc = pawn.Location
        here = (loc.X, loc.Y, loc.Z)
    except Exception:  # noqa: BLE001
        return None
    best, best_d = None, CLONE_TAG_MATCH_DISTANCE
    for t in _clone_tags:
        d = math.dist(here, t["loc"])
        if d < best_d:
            best, best_d = t, d
    if best is not None:
        _clone_tags.remove(best)
    return best


def _local_pid():
    try:
        from mods_base import get_pc
        return int(get_pc().PlayerReplicationInfo.PlayerID)
    except Exception:  # noqa: BLE001
        return None


def _pawn_of_pid(pid):
    try:
        for pawn in unrealsdk.find_all("WillowPlayerPawn", exact=False):
            try:
                pri = pawn.PlayerReplicationInfo
                if pri is not None and int(pri.PlayerID) == pid and not pawn.Name.startswith("Default__"):
                    return pawn
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass
    return None


def _dress_remote_clone(pawn: UObject, st: dict, tag) -> None:
    """Client: a replicated clone in its owner's look, primed at the invisible start of the spawn-in curve."""
    global _head_owner_override
    colour, head = "Default", HEAD_SAME
    owner = None
    if tag is not None:
        colour, head = tag["colour"], tag["head"]
        if tag["pid"] == _local_pid():                # my own clone: my settings as they are now
            colour, head = _local_look()["c"][0 if tag["side"] < 0 else 1], _local_look()["h"][0 if tag["side"] < 0 else 1]
        owner = _pawn_of_pid(tag["pid"])
    _apply_digijack_materials(pawn)
    if owner is not None:
        _head_owner_override = owner
        try:
            _apply_clone_head(pawn, tag["side"], name=head)
        except Exception:  # noqa: BLE001
            unrealsdk.logging.error("[Doppelganger] remote clone head: " + traceback.format_exc().splitlines()[-1])
        finally:
            _head_owner_override = None
    if st["badass"]:
        _apply_badass_tint(pawn)
    _apply_clone_appearance(pawn, tag["side"] if tag is not None else -1.0, name=colour)
    r, g, b, a = BADASS_TINT if st["badass"] else HOLO_COLOR
    for mat in _holo_materials(pawn):
        try:
            mat.SetScalarParameterValue(ParameterName="p_DigistructToggle", Value=1.0)
            mat.SetScalarParameterValue(ParameterName="p_DigiStructEnable", Value=SPAWN_IN_START)
            mat.SetVectorParameterValue(ParameterName="p_DigiStructColor", Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
        except Exception:  # noqa: BLE001
            pass
    st["ramp_start"] = time.monotonic()
    if SPAWN_IN_PARTICLE:
        try:
            template = unrealsdk.find_object("ParticleSystem", SPAWN_IN_PARTICLE)
            pawn.WorldInfo.MyEmitterPool.SpawnEmitter(EmitterTemplate=template, SpawnLocation=pawn.Location)
        except Exception:  # noqa: BLE001
            pass
    remotejack.coop_log(f"[Doppelganger] co-op: remote clone {pawn.Name} dressed: "
                        + (f"player {tag['pid']} side {tag['side']:+.0f}, {colour}, {head}" if tag else "no tag (default look)")
                        + f", after {time.monotonic() - st['seen']:.2f}s")


def _drive_remote_spawn_in(pawn: UObject, st: dict) -> None:
    """Client: the spawn-in ramp and summon particles the host plays on its own copy of the clone."""
    age = time.monotonic() - st["ramp_start"]
    _drive_fx_schedule(st, pawn, age, SUMMON_PARTICLES, "summon_fx", "remote summon")
    mats = st.get("mats")
    if mats is None:
        mats = st["mats"] = _holo_materials(pawn)
    if age < SPAWN_IN_RAMP_SECONDS:
        amount = SPAWN_IN_START + (5.0 - SPAWN_IN_START) * min(1.0, age / SPAWN_IN_RAMP_SECONDS)
        for mat in mats:
            try:
                mat.SetScalarParameterValue(ParameterName="p_DigiStructEnable", Value=amount)
            except Exception:  # noqa: BLE001
                pass
        return
    _effect_off(_holo_materials(pawn))
    st["ramp_start"] = None
    st.pop("mats", None)


def holo_zero(enable_value: float | None = None) -> None:
    """Console entry point (doppelholo zero [value]): Zer0's decoy shader with Jack's textures."""
    global ZERO_HOLO_ENABLE
    if enable_value is not None:
        ZERO_HOLO_ENABLE = enable_value
    holo_reparent(ZERO_HOLO_MIC, ZERO_HOLO_PACKAGE, {"p_Hologram_Enable": ZERO_HOLO_ENABLE}, {})


def holo_reparent(parent: str, package: str, scalars: dict, vectors: dict) -> None:
    """Console entry point: put the clones on a child of `parent` with Jack's textures plus these params."""
    global HOLO_MODE, HOLO_ENABLED, REPARENT_PARENT, REPARENT_PACKAGE, REPARENT_SCALARS, REPARENT_VECTORS, _holo_started
    REPARENT_PARENT, REPARENT_PACKAGE = parent, package
    REPARENT_SCALARS, REPARENT_VECTORS = dict(scalars), dict(vectors)
    HOLO_MODE = "zero"
    HOLO_ENABLED = True
    _zero_applied.clear()
    _holo_started = None


def holo_reconfigure(lo: float, hi: float, hz: float, color=None, power=None, enabled=True, ramp=None, toggle=None, ramp_max=None, wave=None) -> None:
    """Console entry point (doppelpulse): retune and re-initialise every clone's materials."""
    global HOLO_TOGGLE_LO, HOLO_TOGGLE_HI, HOLO_PULSE_HZ, HOLO_COLOR, HOLO_POWER_EMISSIVE, HOLO_ENABLED
    global HOLO_RAMP_SECONDS, _holo_started, HOLO_TOGGLE_VALUE, HOLO_RAMP_MAX, HOLO_MODE
    HOLO_MODE = "digistruct"
    HOLO_TOGGLE_LO, HOLO_TOGGLE_HI, HOLO_PULSE_HZ = lo, hi, hz
    HOLO_RAMP_SECONDS = ramp
    if toggle is not None:
        HOLO_TOGGLE_VALUE = toggle
    if ramp_max is not None:
        HOLO_RAMP_MAX = ramp_max
    global HOLO_WAVE
    if wave is not None:
        HOLO_WAVE = wave
    _holo_started = None
    if color is not None:
        HOLO_COLOR = color
    if power is not None:
        HOLO_POWER_EMISSIVE = power
    HOLO_ENABLED = enabled
    _holo_initialised.clear()
    if not enabled:
        for entry in list(_clones):
            pawn = _resolve_pawn(entry["path"])
            if pawn is None:
                continue
            for mat in _holo_materials(pawn):
                try:
                    mat.SetScalarParameterValue(ParameterName="p_DigiStructEnable", Value=0.0)
                    mat.SetScalarParameterValue(ParameterName="p_DigistructToggle", Value=0.0)
                    mat.SetScalarParameterValue(ParameterName="p_EnablePowerEmissive", Value=0.0)
                    mat.SetScalarParameterValue(ParameterName="p_PatternIntensity", Value=0.0)
                except Exception:
                    pass


def holo_pattern(texture: str | None, intensity: float | None, color=None, scale: float | None = None, scroll: float | None = None) -> None:
    """Console entry point (doppelpattern): switch to the pattern-overlay look."""
    global HOLO_MODE, HOLO_ENABLED, HOLO_PATTERN_TEXTURE, HOLO_PATTERN_INTENSITY, HOLO_PATTERN_COLOR
    global HOLO_PATTERN_SCALE, HOLO_PATTERN_SCROLL, _holo_started
    HOLO_MODE = "pattern"
    HOLO_ENABLED = True
    if texture:
        HOLO_PATTERN_TEXTURE = texture
    if intensity is not None:
        HOLO_PATTERN_INTENSITY = intensity
    if color is not None:
        HOLO_PATTERN_COLOR = color
    if scale is not None:
        HOLO_PATTERN_SCALE = scale
    if scroll is not None:
        HOLO_PATTERN_SCROLL = scroll
    _holo_initialised.clear()
    _holo_started = None


def _dump_reference_turret(turret: UObject) -> None:
    """
    One-time diagnostic: capture everything needed to replicate a
    natively-spawned pawn's setup. Kept from the original Scorpio-based
    version; generic, not Scorpio-specific, just gated behind _DEBUG.
    """
    diag.info(f"[Doppelganger] === reference turret dump: {turret} ===")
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
            diag.info(f"[Doppelganger]   {label} = {getter()}")
        except Exception as e:  # noqa: BLE001; diagnostic only, want to see all of them
            diag.info(f"[Doppelganger]   {label}; failed: {e!r}")
    diag.info("[Doppelganger] === end reference turret dump ===")


def _cache_reference_values_if_needed(skill: UObject) -> None:
    """
    Grabs the real native Actor class, a real SkeletalMeshComponent, AIClass,
    health-pool manager, and a real (non-default) max health value from the
    live native DeathTrap pawn, once each. Caching the component object
    itself (not just the asset) since a bare CDO-templated Spawn() produces
    no Mesh component at all to assign an asset onto; caching AIClass rather
    than hardcoding it, since it's None on the class default object and must
    be copied from a live instance; caching max health since a freshly
    Spawn()'d pawn's default (~100) is wildly smaller than a native-spawned
    pawn's scaled value (millions), confirmed in-game with the old
    Scorpio-based version.

    Caching c.Class (the real DeathTrap actor class) rather than hardcoding
    "DeployableTurretActor" (a leftover from the old Scorpio-based version,
    which was correct there since Axton's turret really is that class) is
    the important one here; DeathTrap's real native class is something
    else entirely, and spawning a DeployableTurretActor body with a
    DeathTrap AIClass grafted on produced a pawn that "succeeded" through
    every setup call but never actually showed up as a working pet in-game
    (confirmed: only the one real native DeathTrap was ever visible).
    """
    global _cached_mesh_component, _cached_max_health, _cached_pool_manager
    global _cached_ai_class, _cached_actor_class, _cached_collision_values, _dumped_health_pool
    c = skill.DeathTrap
    if c is None:
        return

    # Reskin the native pawn as well, before anything is cached off it; so
    # the cached mesh component carries Jack rather than Deathtrap too.
    _apply_digijack_look(c)
    _hide_nameplate(c)
    if _DEBUG:
        _dump_spawn_behaviors()
    if USE_NATIVE_PAWN:
        _reposition_native(c)
    _capture_balance_state(c)
    try:
        if c.Name not in _dropped_pawns:
            _dropped_pawns.add(c.Name)
            _drop_pawn(c)
    except Exception:
        pass

    if _cached_actor_class is None and c.Class is not None:
        _cached_actor_class = c.Class
        diag.info(f"[Doppelganger] cached reference actor class: {_cached_actor_class}")

    # Deliberately caching plain scalar VALUES read off the live
    # CylinderComponent, never the component object itself as a construction
    # template; confirmed in-game the real DeathTrap's own skill lost its
    # duration bar and ran forever right after this code started using the
    # live component as a construct_object() template. Matches this file's
    # own established danger pattern: using a LIVE object as a
    # construct_object()/Spawn() template has previously had side effects on
    # the original (a live pawn used as Spawn()'s template had its health
    # zeroed). Merely reading properties off a live object is a different,
    # already-safe operation used elsewhere in this same function
    # (GetMaxHealth(), HealthPool.PoolManager); only the earlier
    # template-construction use was the risk, not reading values from it.
    # (The class default object has no CylinderComponent at all here, so
    # that alternative source isn't available either.)
    if _cached_collision_values is None and c.CylinderComponent is not None:
        cc = c.CylinderComponent
        _cached_collision_values = {
            "CollisionHeight": cc.CollisionHeight,
            "CollisionRadius": cc.CollisionRadius,
            "CollideActors": cc.CollideActors,
            "BlockActors": cc.BlockActors,
            "BlockRigidBody": cc.BlockRigidBody,
        }
        diag.info(f"[Doppelganger] cached reference collision values: {_cached_collision_values}")

    if _cached_mesh_component is None and c.Mesh is not None:
        _cached_mesh_component = c.Mesh
        diag.info(f"[Doppelganger] cached reference mesh component: {_cached_mesh_component}")

    if _cached_ai_class is None and c.AIClass is not None:
        _cached_ai_class = c.AIClass._path_name()      # a path: the definition is re-found at each spawn (never a wrapper across GCs)
        diag.info(f"[Doppelganger] cached reference AIClass: {_cached_ai_class}")

    if _cached_pool_manager is None:
        try:
            manager = c.HealthPool.PoolManager
            if manager is not None:
                _cached_pool_manager = manager
                diag.info(f"[Doppelganger] cached reference pool manager: {_cached_pool_manager}")
        except Exception as e:  # noqa: BLE001
            diag.info(f"[Doppelganger] reading HealthPool.PoolManager failed: {e!r}")

    if _cached_max_health is None:
        max_health = c.GetMaxHealth()
        if max_health > 0:     # read off the native pawn, so any real value is right (a >1000 guard kept low-level clones from ever being retired)
            _cached_max_health = max_health
            diag.info(f"[Doppelganger] cached reference max health: {_cached_max_health}")

    if _DEBUG and not _dumped_health_pool:
        _dumped_health_pool = True
        try:
            pool = c.HealthPool
            diag.info(f"[Doppelganger] reference HealthPool = {pool!r} (type={type(pool)})")
        except Exception as e:  # noqa: BLE001
            diag.info(f"[Doppelganger] reading HealthPool failed: {e!r}")


def _get_mesh_template(turret_class: UObject, player: UObject) -> UObject | None:
    """
    Builds a fresh throwaway instance of turret_class (the cached real
    DeathTrap actor class) via construct_object() for every spawn. Never
    Spawn()'d, so never possessed/ticked/registered with the level;
    purely to carry a real Mesh component for use as a real Spawn() call's
    ActorTemplate.

    Deliberately mesh-only, nothing else: calling
    SetHealthResourcePoolDefinition() on a template built this way hard
    crashed the engine (see README); that function likely assumes actor
    initialization state a construct_object()-only instance never receives.
    All further pawn setup (AIClass, health, controller, allegiance) happens
    on the LIVE pawn after Spawn(), never here.
    """
    if _cached_mesh_component is None:
        return None

    # Unique name every call; the holder built here is never Spawn()'d or
    # destroyed, so a fixed name ("DigiJackMeshTemplate") would collide with
    # the leftover from any earlier activation still sitting under the same
    # outer (player) this session. Confirmed in-game: the mechanic worked on
    # a fresh session's first activation, then hard-crashed on a second
    # activation later the same session; exactly the pattern a
    # StaticConstructObject name collision would produce.
    global _template_counter
    _template_counter += 1
    suffix = _template_counter

    try:
        holder = unrealsdk.construct_object(
            turret_class, player, f"DigiJackMeshTemplate_{suffix}", 0, turret_class.ClassDefaultObject
        )
        new_mesh = unrealsdk.construct_object("SkeletalMeshComponent", holder, f"Mesh_{suffix}", 0, _cached_mesh_component)
        holder.Mesh = new_mesh
        diag.info(f"[Doppelganger] built mesh template holder: {holder} (Mesh={holder.Mesh})")
        return holder
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] building mesh template failed:\n{traceback.format_exc()}")
        return None


def _dump_physics_state(pawn: UObject, label: str) -> None:
    """
    Diagnostic: compare the custom clone's physics/collision/base state
    against the real native DeathTrap's, to find out why the clone
    consistently free-falls ~3100-3200 units within a second of spawning
    while the native one stays put. Each piece wrapped individually so one
    missing/unreadable property doesn't lose the rest.
    """
    for prop_label, getter in (
        ("Physics", lambda: pawn.Physics),
        ("Base", lambda: pawn.Base),
        ("Location", lambda: pawn.Location),
        ("Velocity", lambda: pawn.Velocity),
        ("bHidden", lambda: pawn.bHidden),
        ("DrawScale", lambda: pawn.DrawScale),
        ("Mesh.HiddenGame", lambda: pawn.Mesh.HiddenGame),
        ("CylinderComponent", lambda: pawn.CylinderComponent),
        ("CylinderComponent.CollisionHeight", lambda: pawn.CylinderComponent.CollisionHeight),
        ("CylinderComponent.CollisionRadius", lambda: pawn.CylinderComponent.CollisionRadius),
        ("CylinderComponent.CollideActors", lambda: pawn.CylinderComponent.CollideActors),
        ("CylinderComponent.BlockActors", lambda: pawn.CylinderComponent.BlockActors),
        ("CylinderComponent.BlockRigidBody", lambda: pawn.CylinderComponent.BlockRigidBody),
        ("bCollideWorld", lambda: pawn.bCollideWorld),
        ("bBlockActors", lambda: pawn.bBlockActors),
        ("bPathColliding", lambda: pawn.bPathColliding),
        ("bCollideActors", lambda: pawn.bCollideActors),
    ):
        try:
            diag.info(f"[Doppelganger]   [{label}] {prop_label} = {getter()}")
        except Exception as e:  # noqa: BLE001; diagnostic only, want to see all of them
            diag.info(f"[Doppelganger]   [{label}] {prop_label}; failed: {e!r}")


_last_spawn_wall: float | None = None


# An enemy's death credits its killer's master only while the killer's controller still has its pet pawn
# (WillowAIPawn.Died: Killer.Pawn with PlayerMasterPRI -> master pawn.KilledEnemy, which in Fight For Your Life is the
# Second Wind). A Digi-Jack's nova sets enemies burning/corroding after it, and by the time the DoT kills, the clone is
# gone: no Second Wind (user, 2026-10-02). So every clone's controller is remembered by path, and a kill by one whose
# pawn the engine no longer counts is handed to Jack the way the engine does it (_credit_orphan_kill).
_clone_controllers: dict[str, tuple] = {}      # controller path -> (when the clone spawned, its Jack's controller path)
CLONE_CONTROLLER_KEEP = 180.0                  # seconds: a clone's life plus its longest DoT, with room to spare


def _remember_controller(pawn) -> None:
    try:
        ctrl = pawn.Controller
        if ctrl is None:
            return
        now = time.monotonic()
        for k in [k for k, t in _clone_controllers.items() if now - t[0] > CLONE_CONTROLLER_KEEP]:
            del _clone_controllers[k]
        _clone_controllers[ctrl._path_name()] = (now, _pc_path)
    except Exception:  # noqa: BLE001
        pass


def _clone_controller_owner(ctrl) -> str | None:
    try:
        return _clone_controllers.get(ctrl._path_name(), (0.0, None))[1]
    except Exception:  # noqa: BLE001
        return None


def _is_clone_controller(ctrl) -> bool:
    if ctrl is None or not _clone_controllers:
        return False
    try:
        return ctrl._path_name() in _clone_controllers
    except Exception:  # noqa: BLE001
        return False


_orphan_logged = 0
_injured_fn_path: str | None = None        # "" once looked for and not found


def _injured_killed_enemy():
    """WillowPlayerPawn's `injured` state KilledEnemy (the Second Wind), by path; the lookup result is logged once."""
    global _injured_fn_path
    if _injured_fn_path == "":
        return None
    for path in ([_injured_fn_path] if _injured_fn_path else
                 ["WillowGame.WillowPlayerPawn:injured.KilledEnemy", "WillowGame.WillowPlayerPawn.injured.KilledEnemy"]):
        try:
            fn = unrealsdk.find_object("Function", path)
        except Exception:  # noqa: BLE001
            fn = None
        if fn is not None:
            if _injured_fn_path is None:
                unrealsdk.logging.info(f"[Doppelganger] Second Wind for late Digi-Jack kills: {fn._path_name()} found")
            _injured_fn_path = path
            return fn
    _injured_fn_path = ""
    unrealsdk.logging.error("[Doppelganger] Second Wind for late Digi-Jack kills: WillowPlayerPawn's injured KilledEnemy not found")
    return None


def _credit_orphan_kill(victim, owner: str | None = None) -> None:
    """What WillowAIPawn.Died does for a pet's kill: the master's pawn hears KilledEnemy (in Fight For Your Life, the
    injured state's version: the Second Wind). The clone's own Jack (co-op), else this machine's player."""
    global _orphan_logged
    pc = None
    if owner:
        try:
            pc = unrealsdk.find_object("WillowPlayerController", owner)
        except Exception:  # noqa: BLE001
            pc = None
    pc = pc or _live_pc or _pc
    pawn = pc.Pawn if pc is not None else None
    if pawn is None or "PlayerPawn" not in str(pawn.Class.Name):
        return
    try:
        injured = int(pawn.InjuredState) != 0
    except Exception:  # noqa: BLE001
        injured = bool(getattr(pawn, "bIsInjured", False))
    try:
        fn = _injured_killed_enemy()             # looked up on every first late kill, downed or not, so the log shows it
        if injured:
            if fn is None:
                raise LookupError("WillowPlayerPawn's injured KilledEnemy not found")
            BoundFunction(fn, pawn)(aTargetPawn=victim)
        else:
            pawn.KilledEnemy(aTargetPawn=victim)
    except Exception:  # noqa: BLE001
        unrealsdk.logging.error("[Doppelganger] crediting a Digi-Jack's late kill failed: " + traceback.format_exc().splitlines()[-1])
        return
    if _orphan_logged < 4 or injured:
        _orphan_logged += 1
        unrealsdk.logging.info(f"[Doppelganger] {victim.Name} died to a Digi-Jack that is gone (its DoT); counted as Jack's"
                               + (" (Second Wind)" if injured else ""))


def _spawn_clone(reference_pawn: UObject | None, side: float = -1.0, badass: bool = False, at=None) -> UObject | None:
    global _last_spawn_wall
    t0 = time.perf_counter()
    pawn = None
    try:
        pawn = _spawn_clone_inner(reference_pawn, side, badass, at)
        return pawn
    finally:
        if pawn is not None:
            _remember_controller(pawn)
        _last_spawn_wall = _game_now()
        _lap(f"spawn clone side={side} badass={badass}", t0)


_spawn_t = 0.0


def _spl(name: str) -> None:
    """doppelperf: book the spawn step that just ended (a no-op unless `doppelperf on`)."""
    global _spawn_t
    _spawn_t = diag.section("digijack.spawn " + name, _spawn_t)


def _spawn_clone_inner(reference_pawn: UObject | None, side: float = -1.0, badass: bool = False, at=None) -> UObject | None:
    """
    Custom spawn path for our own second Digi-Jack; DeathtrapActionSkill
    has no native repeatable spawn function to piggyback on (see module
    docstring), so this always goes through construct_object()/Spawn()
    directly, never a native throw/deploy call.

    Sequence matches the documented native WillowMind.Possess() order
    (researched earlier this project, proven safe for Scorpio's refill
    clones): AIClass, UpdatePlayerMaster(), SpawnDefaultController(),
    InitializeBehaviorProviders(), PostSpawn(), in that order. Two things
    confirmed unsafe with earlier approaches, still avoided here: using a
    LIVE pawn as Spawn()'s ActorTemplate (kills/zeroes its health as a side
    effect), and attaching a component to an already-spawned pawn (hard
    crashed the engine); template is a never-Spawn()'d holder built via
    construct_object() only.
    """
    if _pc is None or _pc.Pawn is None:
        return None
    global _spawn_t
    _spawn_t = time.perf_counter()

    # Everything needed to build a clone now has two sources: values cached
    # off a live native pawn (preferred, proven), and the permanent
    # Pawn_DeathTrap archetype (the fallback that makes respawning possible
    # once no live pawn is left to copy from; previously this function
    # simply bailed in that state, which is why leashing both clones ended in
    # a permanently empty world for the rest of the skill).
    archetype = _get_pawn_archetype(badass)
    ai_class = None
    if _cached_ai_class is not None:
        try:
            ai_class = unrealsdk.find_object("AIClassDefinition", _cached_ai_class)
        except Exception:
            ai_class = None
    turret_class = _cached_actor_class
    if archetype is not None:
        if ai_class is None or badass:
            ai_class = archetype.AIClass      # a badass takes CharClass_DigiJack_Badass from its own archetype
        if turret_class is None:
            turret_class = archetype.Class
    if badass:
        reference_pawn = None                 # never template a badass off a plain clone: its own archetype carries the badass body/class
    if ai_class is None or turret_class is None:
        if diag.enabled:
            diag.info(
                "[Doppelganger] no AIClass/actor class from either a live pawn or the archetype "
                "-- skipping clone spawn this attempt"
            )
        return None

    player = _pc.Pawn
    # player.Location is the *center* of the player's collision capsule, not
    # their feet; spawning at that exact Z put the clone floating roughly
    # chest-height off the ground (confirmed in-game). Approximate the ground
    # by subtracting the capsule's half-height, when readable.
    try:
        ground_z = player.Location.Z - player.CylinderComponent.CollisionHeight
    except AttributeError:
        ground_z = player.Location.Z - 44.0  # rough fallback guess, untested

    # Real offset confirmed via a live diagnostic dump run directly inside
    # TPS (reading the actual OzDoppelgangingActionSkill.JackClone/JackClone2
    # positions relative to the player while the real skill was active, since
    # no stored literal value for this exists anywhere in the file; see
    # module docstring). Both real clones spawn ~286 units in front of the
    # player and ~200 units to each side (mirrored): clone1
    # (forward=285.8, right=202.1), clone2 (forward=287.7, right=-199.3).
    # We only manage one custom clone, so pick one side (left, i.e. negative
    # right) arbitrarily; there's no way to coordinate with wherever the
    # native DeathTrap happens to land, since that placement stays entirely
    # native/opaque.
    #
    # An earlier blind guess at a sideways offset (without this real data)
    # spawned the clone in mid-air over a gap, since ground_z above is only
    # validated at the player's own exact feet; FindSpot() below re-
    # validates the offset point properly, which that earlier attempt never
    # had.
    # Sign confirmed in-game: negative put the clone on the player's RIGHT,
    # so positive is left. The native clone takes the right side (via
    # Behavior_SpawnFromPopulationSystem_8's own SpawnLocOffset), so ours
    # takes the left to mirror it like real Digi-Jacks.
    # Use the CONTROLLER's rotation, not the pawn's. Confirmed in-game that
    # pawn-relative placement came out world-fixed (clones always appeared on
    # the same world side regardless of which way the player faced); a
    # WillowPlayerPawn's own Rotation doesn't track view direction, the
    # controller's does.
    view_rot = _pc.Rotation if _pc.Rotation is not None else player.Rotation
    (forward_x, forward_y), (right_x, right_y) = _forward_right(view_rot.Yaw)
    # Face the way the player is LOOKING. player.Rotation is the pawn's body
    # yaw, which lags the view; clones spawned after turning came out
    # facing sideways (user report).
    spawn_rot = unrealsdk.make_struct("Rotator", Pitch=0, Yaw=int(view_rot.Yaw), Roll=0)
    if diag.enabled:
        diag.info(
            f"[Doppelganger] spawn rotation: controller_yaw={view_rot.Yaw}, "
            f"pawn_yaw={player.Rotation.Yaw}, side={side}"
        )
    lateral = SPAWN_OFFSET_RIGHT * side
    candidate_loc = unrealsdk.make_struct(
        "Vector",
        X=player.Location.X + forward_x * SPAWN_OFFSET_FORWARD + right_x * lateral,
        Y=player.Location.Y + forward_y * SPAWN_OFFSET_FORWARD + right_y * lateral,
        Z=player.Location.Z,
    )
    # The sideways-only point: obstacles shorten the FORWARD leg from here,
    # so a clone stays out on its own side (TPS) instead of sliding toward
    # the centre line along the diagonal.
    lateral_loc = unrealsdk.make_struct(
        "Vector",
        X=player.Location.X + right_x * lateral,
        Y=player.Location.Y + right_y * lateral,
        Z=player.Location.Z,
    )
    # Wall/floor accommodation, the way TPS does it: the clone appears
    # BETWEEN the player and any obstacle on the way to its spot. Measured
    # with doppeltrace (2026-09-10): Trace() never reports a hit through the
    # SDK, but FastTrace() does (False = blocked), FindSpot() genuinely nudges
    # a point out of geometry, and Move()/SetLocation() on an already-spawned
    # clone are refused outright; so the spot has to be right BEFORE Spawn().
    if at is not None:      # a given spot (spawn_clone_at): where the player just stood, so already clear
        candidate_loc, swept = unrealsdk.make_struct("Vector", X=float(at[0]), Y=float(at[1]), Z=float(at[2])), True
    else:
        candidate_loc, swept = _place_clone(player, candidate_loc, collision_extent(archetype), lateral_loc if TWO_LEG_SWEEP else None)

    # Actor.FindSpot(Extent, out Location) is a standard, non-opaque UE3
    # engine function (confirmed present in BL2's own WillowGame.upk, not
    # something TPS-specific); searches near the given Location for clear
    # space large enough for an actor of the given Extent (matching a
    # CylinderComponent's radius/height) and adjusts Location in place if it
    # finds one. Used here to get a properly validated spawn point instead
    # of blindly trusting candidate_loc, falling back to it unchanged if
    # FindSpot fails or behaves unexpectedly for any reason.
    spawn_loc = candidate_loc
    collision_values = _cached_collision_values
    if collision_values is None and archetype is not None and archetype.CylinderComponent is not None:
        cc = archetype.CylinderComponent
        collision_values = {"CollisionRadius": cc.CollisionRadius, "CollisionHeight": cc.CollisionHeight}
    # FindSpot is only a fallback now. It is a free-space SEARCH with no sense
    # of direction: given a point at feet height it happily returned spots 85
    # units DOWN and sideways (through thin terrain), which is the "spawned
    # in the floor" report. The sweep above already yields a point proven
    # clear by the same collision test, so only consult FindSpot when the
    # sweep could not run at all.
    if collision_values is not None and not swept:
        try:
            extent = unrealsdk.make_struct(
                "Vector",
                X=collision_values["CollisionRadius"],
                Y=collision_values["CollisionRadius"],
                Z=collision_values["CollisionHeight"],
            )
            # Confirmed in-game: this returns a (bool, Vector) tuple rather
            # than mutating candidate_loc in place; the real found
            # location is the tuple's second element, not candidate_loc.
            found, found_loc = player.FindSpot(extent, candidate_loc)
            if diag.enabled:
                diag.info(f"[Doppelganger] FindSpot({extent}, {candidate_loc}) -> found={found}, Location={found_loc}")
            if found:
                spawn_loc = found_loc
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] FindSpot failed, falling back to candidate_loc:\n{traceback.format_exc()}")

    # Using the LIVE reference DeathTrap itself as Spawn()'s ActorTemplate,
    # instead of the mesh-only construct_object() holder used until now.
    # Deliberately avoided earlier in this project (confirmed: a live actor
    # used as a template has its own health zeroed as a side effect); but
    # that's a side effect with an already-proven fix (restoring health via
    # SetMaxHealth()/SetHealth() from a cached value, already done below for
    # the new pawn regardless). A search of WillowGame.upk turned up no
    # script-level spawn function for DeathTrap to call directly; it's
    # pure native C++ with no script hook; so the only way left to get a
    # MORE complete clone (correct level placement, working collision, not
    # just a copied Mesh component) is a template with more to copy from.
    # The "attaching a component to an already-spawned pawn crashes the
    # engine" danger documented elsewhere in this file is a DIFFERENT
    # operation (modifying a pawn that already exists) and doesn't apply to
    # using an existing pawn as a template argument during a NEW Spawn()
    # call.
    template = reference_pawn
    if template is None:
        template = archetype
    if template is None:
        template = _get_mesh_template(turret_class, player) or turret_class.ClassDefaultObject
    if diag.enabled:
        diag.info(
            f"[Doppelganger] spawn template = {template} "
            f"({'live native pawn' if template is reference_pawn else 'Pawn_DeathTrap archetype' if template is archetype else 'constructed fallback'})"
        )
    reference_health_before = None
    if reference_pawn is not None:
        try:
            reference_health_before = (reference_pawn.GetHealth(), reference_pawn.GetMaxHealth())
        except Exception:
            reference_health_before = None

    # Spawn() has no explicit "which level" parameter; it uses the calling
    # actor's own level context. Confirmed in-game: every custom clone so
    # far fell straight through solid ground with correct gravity but zero
    # collision response, completely independent of where/how high it was
    # spawned; consistent with it landing in a different level than the
    # one holding the actual terrain collision (player.Spawn() previously
    # used here; the player pawn's own outer showed a different level than
    # the real native DeathTrap's). Spawning FROM the live reference
    # DeathTrap instead, since it's already confirmed resident in the level
    # that actually holds the terrain. (Confirmed in a prior test that just
    # changing WHO calls Spawn() didn't change the resulting level on its
    # own; kept anyway since it's still correct to spawn from the actor
    # that's actually resident where we want the clone to end up, and costs
    # nothing.)
    # bNoCollisionFail=True: confirmed in-game that Spawn() silently returns
    # None (no exception at all) when the target location overlaps existing
    # collision and this is False. Now that the template is a live pawn
    # with a real collision extent (75 tall / 40 radius) instead of the old
    # mesh-only holder with no meaningful collision at spawn-time, spawning
    # exactly at the player's own location can genuinely fail that overlap
    # check; allow it anyway and let normal collision push-apart resolve
    # the overlap afterward, same as reasoned about (but never actually
    # needed) for the sideways-offset spawn point tried earlier.
    spawner = reference_pawn if reference_pawn is not None else player
    try:
        # A replacement where a clone already came to rest is placed at that measured height and
        # not dropped (fewer landings for the ground watchdog to catch). Written while the turret
        # flag was still toggled per drop; kept because the confirming run used it. The first pair
        # of a cast still falls from player level, as the user wants.
        placed_at_rest = None
        try:
            placed_at_rest = _landed_near(float(spawn_loc.X), float(spawn_loc.Y), float(spawn_loc.Z))
        except Exception:  # noqa: BLE001
            placed_at_rest = None
        if placed_at_rest is not None:
            spawn_loc = unrealsdk.make_struct("Vector", X=spawn_loc.X, Y=spawn_loc.Y, Z=placed_at_rest)
        new_pawn = spawner.Spawn(turret_class, None, "None", spawn_loc, spawn_rot, template, True)
        _spl("place+Spawn")
        if placed_at_rest is not None and new_pawn is not None:
            try:
                _no_drop_paths.add(new_pawn._path_name())
                if diag.enabled:
                    diag.info(f"[Doppelganger] replacement placed at a remembered resting height ({placed_at_rest:.0f}); no drop")
            except Exception:  # noqa: BLE001
                pass
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] Spawn() failed:\n{traceback.format_exc()}")
        return None
    if new_pawn is None:
        if diag.enabled:
            diag.info("[Doppelganger] Spawn() returned None")
        return None

    # Ground correction, the one query that has always worked: the freshly
    # spawned pawn's own GetNearestPositionOnNavMesh(). Nothing after Spawn()
    # can move a pawn (SetLocation/Move are refused), so if it came out too
    # high the bare pawn; no controller, no init yet; is destroyed and
    # spawned again at floor + CollisionHeight + SPAWN_LIFT. One extra Spawn
    # at most, before any of the expensive setup below.
    try:
        half_height = float(new_pawn.CylinderComponent.CollisionHeight)
    except Exception:
        half_height = 88.0
    try:
        nearest = new_pawn.GetNearestPositionOnNavMesh().Position
        feet_above = (new_pawn.Location.Z - half_height) - nearest.Z
        horiz = ((nearest.X - new_pawn.Location.X) ** 2 + (nearest.Y - new_pawn.Location.Y) ** 2) ** 0.5
    except Exception:
        nearest, feet_above, horiz = None, 0.0, 0.0
    if GROUND_RELATIVE_SPAWN and nearest is not None and horiz <= 120.0 and feet_above > SPAWN_LIFT + 30.0:
        corrected = unrealsdk.make_struct("Vector", X=spawn_loc.X, Y=spawn_loc.Y, Z=nearest.Z + half_height + SPAWN_LIFT)
        if diag.enabled:
            diag.info(
                f"[Doppelganger] spawn was {feet_above:.0f} above the navmesh; respawning at z={corrected.Z:.0f}"
            )
        # A bare Destroy() left the high pawn standing (it dropped onto its
        # replacement; "clones on top of clones"). Hide it the way the
        # regular cleanup does, then destroy, and log what Destroy() returns.
        try:
            new_pawn.bHidden = True
            if new_pawn.Mesh is not None:
                new_pawn.Mesh.SetHidden(True)
            if new_pawn.HeadMesh is not None:
                new_pawn.HeadMesh.SetHidden(True)
            new_pawn.SetCollision(False, False, False)
            destroyed = new_pawn.Destroy()
            if diag.enabled:
                diag.info(f"[Doppelganger] high spawn hidden; Destroy() -> {destroyed}")
        except Exception:
            unrealsdk.logging.error("[Doppelganger] destroying the high spawn failed: " + traceback.format_exc())
        try:
            respawned = spawner.Spawn(turret_class, None, "None", corrected, spawn_rot, template, True)
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] corrected Spawn() failed:\n{traceback.format_exc()}")
            respawned = None
        if respawned is None:
            if diag.enabled:
                diag.info("[Doppelganger] corrected Spawn() returned None; spawning at the original spot")
            try:
                respawned = spawner.Spawn(turret_class, None, "None", spawn_loc, spawn_rot, template, True)
            except Exception:
                respawned = None
            if respawned is None:
                return None
        new_pawn = respawned
        spawn_loc = corrected
    if diag.enabled:
        diag.info(f"[Doppelganger] Spawn() succeeded: {new_pawn} (Mesh={new_pawn.Mesh})")

    # (Reference health is restored at the very END of this function, not
    # here; see _restore_reference_health() call below for why.)

    # Confirmed in-game: a Spawn() built from a construct_object()-only
    # template comes back with CylinderComponent == None; no collision
    # component at all, meaning nothing physically supports the pawn. It sat
    # motionless for the first tick or two, then fell straight through the
    # floor regardless of location once the physics system caught up. Same
    # missing-default-subobject gap already documented for Mesh (see
    # _get_mesh_template's docstring), just showing up on a different
    # component here.
    #
    # Fixed by building a fresh CylinderComponent from ITS OWN class default
    # object (a generic, always-safe template; never a live, in-use
    # object), then copying over just the plain scalar values cached from
    # the live reference. Deliberately NOT using the live reference
    # component itself as a construct_object() template; confirmed in-game
    # that caused the real DeathTrap's own skill to lose its duration bar
    # and run forever.
    # Now using the live reference pawn itself as the Spawn() template (see
    # above), so a real CylinderComponent may already have come through;
    # only build a fallback one if it's still missing.
    if new_pawn.CylinderComponent is not None:
        if diag.enabled:
            diag.info(f"[Doppelganger] CylinderComponent already present from template: {new_pawn.CylinderComponent}")
    else:
        try:
            new_cylinder = unrealsdk.construct_object(
                "CylinderComponent",
                new_pawn,
                f"CollisionCylinder_{_template_counter}",
                0,
                unrealsdk.find_class("CylinderComponent").ClassDefaultObject,
            )
            if _cached_collision_values is not None:
                for prop_name, value in _cached_collision_values.items():
                    setattr(new_cylinder, prop_name, value)
            new_pawn.CylinderComponent = new_cylinder
            if diag.enabled:
                diag.info(f"[Doppelganger] assigned fallback CylinderComponent: {new_pawn.CylinderComponent}")
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] building/assigning CylinderComponent failed:\n{traceback.format_exc()}")

    # Confirmed in-game: gravity/velocity simulation runs correctly (clean,
    # constant acceleration every tick) but the pawn falls straight through
    # solid level geometry with zero collision response, despite every
    # CylinderComponent/actor-level collision property matching the
    # reference exactly; pointing at the component never being properly
    # registered with the level's live collision system in the first place
    # (a plain property assignment likely doesn't trigger that). This is a
    # standard, routinely-used native Actor function for exactly this
    # situation (a component reference changed at runtime needs the actor to
    # re-register everything); not obscure internals, so lower risk than
    # further guessing.
    try:
        new_pawn.ForceUpdateComponents(True, False)
        _spl("respawn+components")
        if diag.enabled:
            diag.info("[Doppelganger] ForceUpdateComponents(True, False) called without error")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] ForceUpdateComponents failed:\n{traceback.format_exc()}")

    # Actor-level collision flags; a separate layer from the
    # CylinderComponent-level ones above, governing whether the actor
    # interacts with static level geometry (the floor) at all. Never
    # checked before; plain property reads off the live reference, not a
    # construction template, so no risk of the side effect seen with
    # CylinderComponent.
    flag_source = reference_pawn if reference_pawn is not None else archetype
    if flag_source is not None:
        for flag_name in ("bCollideWorld", "bBlockActors", "bPathColliding", "bCollideActors"):
            try:
                setattr(new_pawn, flag_name, getattr(flag_source, flag_name))
            except Exception:
                unrealsdk.logging.error(f"[Doppelganger] copying {flag_name} failed:\n{traceback.format_exc()}")
        if diag.enabled:
            diag.info(
                f"[Doppelganger] copied actor-level collision flags: "
                f"bCollideWorld={new_pawn.bCollideWorld}, bBlockActors={new_pawn.bBlockActors}, "
                f"bPathColliding={new_pawn.bPathColliding}, bCollideActors={new_pawn.bCollideActors}"
            )

    # The reskin has to happen BEFORE the pawn initializes, not after it. A
    # SkeletalMeshComponent instances its AnimTree during initialization, and
    # nothing later re-instances it from a changed template; which is why
    # only the very first clone ever looked right (it was Spawn()'d from an
    # already-reskinned template, so it never instanced Deathtrap's tree) and
    # every clone built from the archetype came out contorted.
    if not SKIP_VISUALS:
        _apply_digijack_look(new_pawn)
        _spl("look")

    # Head attaches BEFORE the pawn initialises; where it used to be, and
    # where it did not crash. Moving it after InitializeCharacterClass()/
    # PostSpawn() rested on a wrong diagnosis: init was never discarding the
    # heads, they were invisible because bOwnerNoSee came across from the
    # player's head component. That is fixed separately, so the late attach
    # bought nothing, and it correlates exactly with the crash appearing.
    if ATTACH_DIGIJACK_HEAD and not SKIP_VISUALS:
        try:
            _attach_digijack_head(new_pawn)
            _spl("head attach")
        except Exception:
            unrealsdk.logging.error("[Doppelganger] head attach failed: " + traceback.format_exc())

    # BodyClass has to land BEFORE InitializeCharacterClass()/PostSpawn(), since
    # that is when body/head assembly actually runs; setting it afterwards
    # (as the reskin pass does) can only fix the material, never add the head.
    try:
        jack_archetype = unrealsdk.find_object("WillowPlayerPawn", JACK_PAWN_ARCHETYPE_PATH)
    except Exception:
        jack_archetype = None
    # Once the archetype carries a clone-specific body class (BodyClass_DigiJack,
    # a copy of Jack's with the wrist-laser entries pointed at the clean TPS
    # templates), leave it alone: the composition it names is instanced
    # natively at Spawn(), which is the TPS route. Overriding it here with the
    # PLAYER's class would put Gaige's status-menu backdrop plane on every
    # clone (its composition entry 10 is un-gated) and swap the mesh entry to
    # the player anim tree.
    try:
        archetype_body = new_pawn.BodyClass
    except Exception:
        archetype_body = None
    already_clone_body = archetype_body is not None and "DigiJack" in str(archetype_body)
    if already_clone_body:
        if diag.enabled:
            diag.info(f"[Doppelganger] archetype BodyClass kept: {archetype_body}")
    elif APPLY_DIGIJACK_LOOK and not SKIP_VISUALS and jack_archetype is not None and jack_archetype.BodyClass is not None:
        try:
            new_pawn.BodyClass = jack_archetype.BodyClass
            if diag.enabled:
                diag.info(f"[Doppelganger] pre-init BodyClass -> {new_pawn.BodyClass}")
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] pre-init BodyClass failed:\n{traceback.format_exc()}")

    if not SKIP_STATE:
        _apply_balance_state(new_pawn, reference_pawn, badass)
        _spl("body class+balance")
    _apply_clone_level(new_pawn, badass)        # before the controller / health pool init so the pool scales with it

    try:
        new_pawn.AIClass = ai_class
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] setting AIClass failed:\n{traceback.format_exc()}")

    # Confirmed via TPS's own real OzDoppelgangingActionSkill.SetInstanceData()
    # source (the actual Digi-Jack action skill class): it sets
    # JackClone.PlayerMasterPRI = MyWillowPC.PlayerReplicationInfo directly,
    # a plain property assignment; NOT via UpdatePlayerMaster(), which is
    # what this file called instead every single test so far, and which
    # logged PlayerMasterPRI=None every single time. Matching the real,
    # proven-correct pattern instead.
    try:
        new_pawn.Owner = player
        new_pawn.PlayerMasterPRI = _pc.PlayerReplicationInfo
        if SET_PLAYER_MASTER:
            new_pawn.PlayerMaster = _pc
        if CLEAR_PLAYER_MASTER and not SKIP_STATE:
            new_pawn.PlayerMaster = None
        if diag.enabled:
            diag.info(f"[Doppelganger] set PlayerMasterPRI directly: {new_pawn.PlayerMasterPRI}")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] setting PlayerMasterPRI failed:\n{traceback.format_exc()}")

    try:
        new_pawn.SpawnDefaultController()
        _spl("level+AI class+controller")
        if diag.enabled:
            diag.info(f"[Doppelganger] after SpawnDefaultController(): Controller={new_pawn.Controller}")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] SpawnDefaultController() failed:\n{traceback.format_exc()}")

    # Two steps from the documented native Possess() sequence (see this
    # function's docstring) never actually implemented until now: the
    # pawn's own back-reference to its controller, and the controller-side
    # InitializeCharacterClass() call. AI-driven movement/physics mode
    # (plausibly what keeps a real DeathTrap properly grounded) likely
    # depends on the controller having this initialization; confirmed
    # in-game the clone renders correctly and has a real CylinderComponent
    # now, but still eventually falls through the floor, so this targets
    # the one remaining documented gap.
    try:
        new_pawn.MyWillowMind = new_pawn.Controller
        if diag.enabled:
            diag.info(f"[Doppelganger] set MyWillowMind = {new_pawn.MyWillowMind}")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] setting MyWillowMind failed:\n{traceback.format_exc()}")

    try:
        new_pawn.Controller.InitializeCharacterClass()
        _spl("InitializeCharacterClass")
        if diag.enabled:
            diag.info("[Doppelganger] Controller.InitializeCharacterClass() called without error")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] Controller.InitializeCharacterClass() failed:\n{traceback.format_exc()}")

    # The clone's health scale (Bolster / badass) and the skills its graphs test for; before
    # InitializeBehaviorProviders(), whose sequence-enabled conditionals read them.
    try:
        skills.set_attr("GD_Quince_JackClone.Misc.Att_DigiJack_HealthScale", new_pawn, skills.clone_health_multiplier(badass) - 1.0)
        skills.prime_clone_collaborate(new_pawn)   # before the damage-bonus skill is applied: it reads them then
        skills.activate_clone_side_skills(new_pawn)
        _spl("clone skills")
    except Exception:
        unrealsdk.logging.error("[Doppelganger] clone-side skills failed: " + traceback.format_exc().splitlines()[-1])

    try:
        new_pawn.InitializeBehaviorProviders()
        _spl("behavior providers")
        if diag.enabled:
            diag.info("[Doppelganger] InitializeBehaviorProviders() called without error")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] InitializeBehaviorProviders() failed:\n{traceback.format_exc()}")
    try:
        skills.apply_clone_flags(new_pawn)
    except Exception:
        unrealsdk.logging.error("[Doppelganger] clone AI flags failed: " + traceback.format_exc().splitlines()[-1])

    try:
        new_pawn.PostSpawn()
        _spl("flags+PostSpawn")
        if diag.enabled:
            diag.info("[Doppelganger] PostSpawn() called without error")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] PostSpawn() failed:\n{traceback.format_exc()}")

    # Read the pool manager LIVE, off the player, every time. It used to be
    # cached from the native DeathTrap pawn; which is now retired the moment
    # it appears, taking its ResourcePoolManager with it. Every clone after that
    # was handing a dangling pointer to native code, and the log shows exactly
    # that going wrong ("Object is not instance of ResourcePoolManager") right
    # before the game died. A stale reference passed into native code is the
    # crash, not the Python error; the error was the lucky case where the
    # memory had already been reused by something type-checkable.
    try:
        health_pool_def = new_pawn.AIClass.HealthPoolDefinition
        pool_manager = _live_pool_manager()
        if pool_manager is not None:
            new_pawn.SetHealthResourcePoolDefinition(pool_manager, health_pool_def)
            if diag.enabled:
                diag.info(
                    f"[Doppelganger] SetHealthResourcePoolDefinition({pool_manager}, {health_pool_def}) ok"
                )
        else:
            if diag.enabled:
                diag.info("[Doppelganger] no live ResourcePoolManager; skipping health pool setup")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] SetHealthResourcePoolDefinition failed:\n{traceback.format_exc()}")

    if _cached_max_health is not None:
        # the native reference pawn's engine-scaled health at the player's level (14758 at 27);
        # the target with Bolster / badass on top is enforced from the upkeep tick once the
        # clone's own skill has settled (see "health_target" in the clone entry)
        try:
            new_pawn.SetMaxHealth(_cached_max_health)
            new_pawn.SetHealth(_cached_max_health)
            if diag.enabled:
                diag.info(f"[Doppelganger] SetMaxHealth({_cached_max_health:.0f}) -> GetMaxHealth {new_pawn.GetMaxHealth():.0f}")
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] setting max health failed:\n{traceback.format_exc()}")

    if not SKIP_STATE:
        _hide_nameplate(new_pawn)
        _spl("health pool+nameplate")

    # Cheap insurance: never explicitly confirmed non-hidden before. Every
    # setup call has succeeded and the pawn sits at a valid, correct-looking
    # Location, yet nothing has been visible in-game across every test so
    # far; plain render-visibility flags, never checked directly.
    try:
        new_pawn.bHidden = False
        if new_pawn.Mesh is not None:
            new_pawn.Mesh.SetHidden(False)
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] forcing visibility failed:\n{traceback.format_exc()}")

    try:
        pawn_allegiance = unrealsdk.find_class("PawnAllegiance").ClassDefaultObject
        if not SKIP_STATE:
            pawn_allegiance.SetParent(player, new_pawn)
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] PawnAllegiance.SetParent failed:\n{traceback.format_exc()}")

    # Drop it under gravity; called last, after every other setup step, so
    # nothing later overwrites the physics mode.
    if not SKIP_STATE:
        _drop_pawn(new_pawn)

    # Put the clone ON the navmesh at its spawn point. Both Trace() and
    # FastTrace() see no world geometry through the SDK, but the navmesh
    # itself can be asked directly: NavigationHandle.ComputeValidFinalDestination
    # projects a point onto the mesh and returns the corrected position; the
    # very query a NavMeshWalking pawn uses to decide where it stands, so its
    # answer is exactly where the clone would slowly settle to anyway. TPS's
    # spawn graph grounds its clones before they appear (Behavior_Trace), and
    # the short drop there is why they look faster; ours started at the
    # player's foot height 286 units away and snapped down from wherever the
    # slope left them.
    # Probe only. The user confirmed the air spawn itself is the correct look
    # (TPS clones appear above the ground and drop); what is wrong is how
    # slowly ours come down. Every grounding call was refused anyway;
    # Move() and SetLocation() both returned False with the position
    # unchanged; so the sweep is off and only the navmesh numbers are logged.
    try:
        _snap_to_navmesh(new_pawn, probe_only=not SNAP_TO_NAVMESH)
        _spl("visibility+drop+navmesh")
    except Exception:
        unrealsdk.logging.error("[Doppelganger] navmesh snap crashed (clone kept): " + traceback.format_exc())

    # Straight from the live TPS clone's dump: it runs PHYS_NavMeshWalking
    # with bSimulateGravity, bAllowLedgeOverhang and bCanWalkOffLedges all
    # True. Ours are NavMeshWalking now but without those, and NavMeshWalking
    # on its own does not fall; it snaps to the mesh within a small height
    # tolerance and otherwise stays put, which is the "mostly floating,
    # sometimes drops" behaviour, and the hanging-on-a-rock one (the mesh
    # polygon's edge, not the visible rock, is what it caught on).
    try:
        before = (new_pawn.bSimulateGravity, new_pawn.bAllowLedgeOverhang, new_pawn.bCanWalkOffLedges, new_pawn.Physics)
        new_pawn.bSimulateGravity = True
        new_pawn.bAllowLedgeOverhang = True
        new_pawn.bCanWalkOffLedges = True
        if diag.enabled:
            diag.info(
                f"[Doppelganger] gravity flags (simGrav, ledgeOverhang, walkOffLedges, physics) {before} -> "
                f"({new_pawn.bSimulateGravity}, {new_pawn.bAllowLedgeOverhang}, {new_pawn.bCanWalkOffLedges}, {new_pawn.Physics})"
            )
    except Exception:
        unrealsdk.logging.error("[Doppelganger] gravity flags failed: " + traceback.format_exc())

    # The movement numbers live on the PAWN (with a *BaseValue twin each), and
    # writing them to CharClass_DeathTrap did not reach it: the 12:21 live
    # dump of a clone still read AirSpeed 0 / AccelRate 4000 / WalkingPct 0
    # against TPS's 440 / 2048 / 1.0. Write the pawn directly and read back.
    try:
        _apply_pawn_movement(new_pawn)
        _spl("gravity+movement")
    except Exception:
        unrealsdk.logging.error("[Doppelganger] pawn movement crashed (clone kept): " + traceback.format_exc())

    # Restore the reference pawn's health LAST, after every setup call above.
    # Two things clobber it and they happen at different points: using a live
    # pawn as Spawn()'s template zeroes its current health, and
    # SetHealthResourcePoolDefinition() re-inits the shared ResourcePoolManager
    # slot (health here is pool-backed, not per-pawn). Restoring immediately
    # after Spawn(); as this used to; got undone by that later pool call,
    # which is why the surviving clone still visibly healed every time the
    # other one respawned. Only current health is ever restored; calling
    # SetMaxHealth would refill the pool to full.
    if reference_health_before is not None and reference_pawn is not None:
        try:
            ref_health, _ref_max = reference_health_before
            current = reference_pawn.GetHealth()
            if current != ref_health:
                reference_pawn.SetHealth(ref_health)
                if diag.enabled:
                    diag.info(
                        f"[Doppelganger] restored reference DeathTrap health: {current} -> {ref_health}"
                    )
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] restoring reference health failed:\n{traceback.format_exc()}")

    if ATTACH_ARCHETYPE_HEAD:
        try:
            head = new_pawn.HeadMesh
            if head is not None:
                try:
                    head.SetParentAnimComponent(new_pawn.Mesh)
                except Exception:
                    unrealsdk.logging.error("[Doppelganger] archetype head: SetParentAnimComponent failed: " + traceback.format_exc())
                new_pawn.AttachComponent(head)
                if diag.enabled:
                    diag.info(f"[Doppelganger] archetype head attached: {head}")
        except Exception:
            unrealsdk.logging.error("[Doppelganger] archetype head attach failed: " + traceback.format_exc())

    if not SKIP_VISUALS:
        _apply_digijack_materials(new_pawn)
        _spl("materials")
        _apply_clone_head(new_pawn, side)             # the menu's head for this side, or the player's
        if badass:
            _apply_badass_tint(new_pawn)
        _apply_clone_appearance(new_pawn, side)       # the Mods-menu look and colour for this clone
        # Materials into the invisible start of the curve before the first
        # frame. Body/head only when hand-driven: under the coordinated effect
        # the coordinator owns them (and would restore our primed values when
        # it ends); the lasers are always ours.
        cfx_ok = USE_TPS_EFFECTS and _apply_coordinated_effect(new_pawn, SUMMON_EFFECT, label="summon effect")
        _prime_spawn_in(new_pawn, lasers_only=cfx_ok)
        _tag_clone(new_pawn, side)                    # co-op: every client dresses its copy of this clone the same
        _spl("head+appearance+prime")
        _pending_cfx[_pawn_path(new_pawn) or ""] = cfx_ok

    # Drop it AGAIN now that every init step has run: the early _drop_pawn()
    # logs 12 -> 2, but controller/PostSpawn/attach work after it can put the
    # pawn back on NavMeshWalking, whose Z-smoothing sinks it at ~120 u/s
    # instead of falling; invisible at the old +10 spawn, obvious at TPS's
    # +81 ("gravity is slow again").
    _drop_pawn(new_pawn)

    # TPS's spawn special move (DigiJack_Summon: the Idle sequence at 1.75x,
    # 0.8s, on the SpecialMoveBlend node); the pose a clone holds while it
    # digistructs in; the material ramp runs alongside from _drive_spawn_in.
    # When Deathtrap's AI spawn action has been retargeted to it, the AI plays
    # it itself a few frames in (as TPS's AI does) and a direct Play here would
    # only be restarted by that.
    if not SKIP_VISUALS and not _retarget_deathtrap_ai_anims():
        _play_special_move(new_pawn, CLONE_SUMMON_SM, label="clone summon")

    # The head now comes from the archetype (Pawn_DeathTrap.HeadMesh), so
    # report what the engine actually instanced; every field that could make
    # a present-but-invisible head. Once per session.
    global _logged_archetype_head
    if not _logged_archetype_head:
        _logged_archetype_head = True
        try:
            head = new_pawn.HeadMesh
            if head is None:
                if diag.enabled:
                    diag.info("[Doppelganger] archetype head: pawn.HeadMesh is None; the property did not instance")
            else:
                fields = {}
                for f in ("SkeletalMesh", "HiddenGame", "bOwnerNoSee", "bOnlyOwnerSee", "ParentAnimComponent",
                          "AnimTreeTemplate", "Materials", "Translation", "Scale", "LightEnvironment"):
                    try:
                        fields[f] = getattr(head, f)
                    except Exception:
                        pass
                try:
                    attached = any(c is not None and c._path_name() == head._path_name() for c in new_pawn.AllComponents)
                except Exception:
                    attached = "?"
                if diag.enabled:
                    diag.info(f"[Doppelganger] archetype head: {head} attached={attached} {fields}")
        except Exception:
            unrealsdk.logging.error("[Doppelganger] archetype head probe failed: " + traceback.format_exc())

    global _dumped_name_state
    if not _dumped_name_state:
        _dumped_name_state = True
        if reference_pawn is not None:
            _dump_name_state(reference_pawn, "native (titled)")
        _dump_name_state(new_pawn, "ours")

    if diag.enabled:
        diag.info(
            f"[Doppelganger] custom-spawned Digi-Jack clone: {new_pawn} (side={side}, badass={badass}, "
            f"level={new_pawn.GetExpLevel()} maxhp={new_pawn.GetMaxHealth():.0f}, "
            f"requested spawn_loc={spawn_loc}, actual post-setup Location={new_pawn.Location})"
        )
    try:        # what a client will be sent: the archetype by (package, NetIndex), and the roles (co-op, 2026-09-17)
        if diag.enabled:
            diag.info(f"[Doppelganger] clone net state: archetype={new_pawn.ObjectArchetype._path_name() if new_pawn.ObjectArchetype else None} "
                                   f"role={int(new_pawn.Role)}/{int(new_pawn.RemoteRole)} hidden={bool(new_pawn.bHidden)} class={new_pawn.Class.Name}")
    except Exception:  # noqa: BLE001
        pass
    # Skill_DigiJack_DamageBonuses (Kill -> Take Their Freedom's custom event) was activated on each
    # clone by TPS's native action skill; do it from here.
    try:
        skills.on_clone_spawned(new_pawn, badass, _action_skill, side)
        _spl("on_clone_spawned")
    except Exception:
        unrealsdk.logging.error("[Doppelganger] skills.on_clone_spawned failed: " + traceback.format_exc())
    return new_pawn


def _cleanup_pawn(clone: UObject) -> None:
    try:
        skills.release_shield_copy(_pawn_path(clone), "cleanup")      # You Have My Shield's copy goes first
    except Exception:  # noqa: BLE001
        pass
    _cleanup_pawn_body(clone)


def _cleanup_pawn_body(clone: UObject) -> None:
    """
    Full cleanup for a clone pawn (ours OR the native one). Confirmed in-game that manually
    replicating individual visual/HUD hide steps (bHidden, Mesh.SetHidden(),
    bHideInfoOnHud, Destroy()) never fully worked; the nameplate kept
    showing no matter what was toggled, meaning the actor was never actually
    going through a real death. Pawn.Suicide() is the standard UE3 function
    for a real self-inflicted death: it routes through the same native
    Died()/cleanup pipeline as any normal combat kill, which is what
    actually owns unregistering the nameplate/HUD entry; not something a
    plain property write can replicate. Called from here, our own
    independent tick/hook context, never from inside a native
    TakeDamage->Die() call stack (the specific scenario documented elsewhere
    in this file as unsafe for Destroy()/UnPossess()), so it should be safe.

    The manual hide/Destroy() calls are kept as a fallback in case Suicide()
    doesn't apply (e.g. it's already dead from a real combat kill by the
    time this runs).
    """
    if USE_SUICIDE_ON_CLEANUP:
        try:
            clone.Suicide()
            diag.info(f"[Doppelganger] called Suicide() on clone: {clone}")
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] Suicide() failed:\n{traceback.format_exc()}")

    try:
        clone.bHidden = True
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] hiding clone failed:\n{traceback.format_exc()}")

    try:
        if clone.Mesh is not None:
            clone.Mesh.SetHidden(True)
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] hiding clone mesh failed:\n{traceback.format_exc()}")

    try:
        clone.bHideInfoOnHud = True
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] hiding clone HUD info failed:\n{traceback.format_exc()}")

    # Matches TPS's own real OzDoppelgangingActionSkill.RemoveInstanceData()
    # cleanup pattern: clear PlayerMaster/PlayerMasterPRI before letting the
    # clone go, fully disconnecting it from the player.
    try:
        clone.PlayerMaster = None
        clone.PlayerMasterPRI = None
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] clearing clone PlayerMaster/PlayerMasterPRI failed:\n{traceback.format_exc()}")

    # Retire the controller BEFORE the pawn. Each clone gets its own WillowMind
    # from SpawnDefaultController(), and destroying the pawn out from under it
    # leaves the controller ticking a pawn that no longer exists; the engine
    # holding a dangling reference, the same failure mode we just fixed on our
    # own side. The breadcrumbs put the crash exactly here: both Destroy()
    # calls logged "without error" and the log ended immediately after.
    try:
        controller = clone.Controller
    except Exception:
        controller = None
    if controller is not None and EXTRA_TEARDOWN:
        try:
            controller.UnPossess()
            diag.info("[Doppelganger] UnPossess() ok")
        except Exception:
            unrealsdk.logging.error("[Doppelganger] UnPossess() failed:\n" + traceback.format_exc())
        try:
            controller.Destroy()
            diag.info("[Doppelganger] controller destroyed")
        except Exception:
            unrealsdk.logging.error("[Doppelganger] destroying controller failed:\n" + traceback.format_exc())
    # The controller is deliberately left in place: Destroy() is refused on
    # these pawns (returns False, measured 2026-09-13) and the fallback is an
    # engine death, which needs the mind intact; SetHealth(0) on a pawn whose
    # Controller had been nulled was a fatal error.

    # Unregister from the player's allegiance tree before destroying. Spawn
    # calls PawnAllegiance.SetParent(player, clone), which puts the clone in
    # the PLAYER's AllegianceChildren; destroying the pawn without removing
    # it leaves the player holding a dangling entry. Exactly the failure shape
    # as the orphaned controller, one level further out, and the crash is still
    # landing right after these Destroy() calls.
    try:
        if EXTRA_TEARDOWN:
            clone.AllegianceParent = None
    except Exception:
        pass
    try:
        if EXTRA_TEARDOWN and _pc is not None and _pc.Pawn is not None:
            children = list(_pc.Pawn.AllegianceChildren)
            remaining = [c for c in children if c is not None and c != clone]
            if len(remaining) != len(children):
                _pc.Pawn.AllegianceChildren = remaining
                diag.info(
                    "[Doppelganger] removed clone from player AllegianceChildren "
                    f"({len(children)} -> {len(remaining)})"
                )
    except Exception:
        unrealsdk.logging.error("[Doppelganger] allegiance cleanup failed:\n" + traceback.format_exc())

    # Detach the head we built by hand, so nothing keeps pointing at a
    # component whose outer is about to be destroyed.
    try:
        if clone.HeadMesh is not None:
            clone.DetachComponent(clone.HeadMesh)
            clone.HeadMesh = None
    except Exception:
        pass

    if CLONE_RETIRE_MODE != "destroy":
        diag.info(f"[Doppelganger] retired WITHOUT Destroy(): {clone}")
        return

    diag.info(f"[Doppelganger] cleaning up second clone: {clone} (bHidden={clone.bHidden})")
    try:
        clone.bNoDelete = False
    except Exception:
        pass
    try:
        _watch_zombie(clone)
        destroyed = bool(clone.Destroy())
        diag.info(f"[Doppelganger] Destroy() -> {destroyed}")
        if not destroyed:
            try:
                if clone.GetHealth() > 0:
                    clone.SetHealth(0.0)
                    diag.info("[Doppelganger] Destroy() refused on a live pawn; killed through the engine instead")
            except Exception:
                unrealsdk.logging.error("[Doppelganger] engine kill after refused Destroy() failed: " + traceback.format_exc().splitlines()[-1])
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] destroying clone failed:\n{traceback.format_exc()}")


SPAWN_BEHAVIOR_PATHS = (
    "GD_Doppelganger_Skills.Action.ActionSkill_DeathTrap:"
    "BehaviorProviderDefinition_15.Behavior_SpawnFromPopulationSystem_8",
    "GD_Tulip_Mechromancer_Skills.Action.ActionSkill_DeathTrap:"
    "BehaviorProviderDefinition_15.Behavior_SpawnFromPopulationSystem_8",
)

def _forward_right(yaw: float) -> tuple[tuple[float, float], tuple[float, float]]:
    """
    Unit forward and RIGHT vectors for an unreal yaw (0..65535 == a full turn).

    The right vector here is the real UE3 one, (-sin, cos); the previous
    version of this file used (sin, -cos), which is the LEFT vector, so every
    "right=" number this project has logged (including the TPS reference dump)
    was really describing a leftward offset. Sides are now chosen explicitly
    per clone (see CLONE_SIDES), so the sign has to be honest.
    """
    r = yaw / 65535.0 * math.tau
    return (math.cos(r), math.sin(r)), (-math.sin(r), math.cos(r))


def _attach_digijack_head(pawn: UObject) -> None:
    """
    Give a clone Jack's head.

    Sourced from the LIVE player pawn rather than an archetype, because the
    player is already wearing the correct assembled head (mesh + materials)
    right now, and no archetype in the mod package carries one; the head is
    customization data, not part of the body mesh or the BodyClass.

    A head is a second SkeletalMeshComponent driven by the BODY's skeleton via
    ParentAnimComponent, which is how BL2 pawns wear heads at all; without
    that it would sit in its own bind pose and never follow the neck.
    """
    global _head_counter
    if _pc is None or _pc.Pawn is None:
        return
    source = _pc.Pawn.HeadMesh
    if source is None or pawn.Mesh is None:
        if diag.enabled:
            diag.info("[Doppelganger] head: no source HeadMesh on the player pawn")
        return
    real_head = _digijack_asset("head_mesh")
    head_material = _digijack_asset("head_material")
    _head_counter += 1
    try:
        head = unrealsdk.construct_object(
            "SkeletalMeshComponent", pawn, f"DigiJackHead_{_head_counter}", 0, source
        )
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] head: construct_object failed:\n{traceback.format_exc()}")
        return

    # A real clone's head shares the BODY's skeleton (ParentAnimComponent) and
    # carries no AnimSets of its own; confirmed in the live dump.
    if real_head is not None:
        try:
            head.SetSkeletalMesh(real_head)
        except Exception:
            head.SkeletalMesh = real_head
    if head_material is not None:
        try:
            head.SetMaterial(0, head_material)
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] head material failed:\n{traceback.format_exc()}")
    try:
        head.AnimSets = []
    except Exception:
        pass

    # THE reason no head has ever rendered. The component is cloned from the
    # PLAYER's head, where bOwnerNoSee=True is correct; you should not see
    # your own head in first person. Copied onto a clone whose Owner is the
    # player, it hides the head from precisely the person looking at it, which
    # is why every attach succeeded and nothing appeared.
    for flag, value in (("bOwnerNoSee", False), ("bOnlyOwnerSee", False), ("HiddenGame", False)):
        try:
            setattr(head, flag, value)
        except Exception:
            pass

    try:
        head.SetParentAnimComponent(pawn.Mesh)
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] head: SetParentAnimComponent failed:\n{traceback.format_exc()}")

    try:
        pawn.HeadMesh = head
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] head: HeadMesh assignment failed:\n{traceback.format_exc()}")

    try:
        pawn.AttachComponent(head)
        if diag.enabled:
            diag.info(f"[Doppelganger] head attached: {head} (SkeletalMesh={head.SkeletalMesh})")
        # The head is created and attached without error every single time, yet
        # never renders; so the interesting question is what state it is in
        # afterwards, not whether the calls succeeded.
        for field in ("HiddenGame", "bOwnerNoSee", "Translation", "Scale", "ParentAnimComponent", "Materials"):
            try:
                if diag.enabled:
                    diag.info(f"[Doppelganger]   head.{field} = {getattr(head, field)}")
            except Exception:
                pass
        try:
            attached = [c._path_name() for c in pawn.AllComponents]
            if diag.enabled:
                diag.info(
                    f"[Doppelganger]   head in AllComponents = {head._path_name() in attached} "
                    f"({len(attached)} components)"
                )
        except Exception:
            pass
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] head: AttachComponent failed:\n{traceback.format_exc()}")


def _apply_shared_data() -> None:
    """
    Apply the Digi-Jack-specific values to the definitions Jack shares with
    Gaige, remembering what was there first. See TURRET_OVERRIDES.
    """
    global _saved_aiclass_values, _saved_display_name

    ai_class = _resolve_first("AIClassDefinition", DEATHTRAP_AICLASS_PATHS, "DeathTrap AIClass")
    if ai_class is not None:
        if _saved_aiclass_values is None:
            saved = {}
            for key in TURRET_OVERRIDES:
                try:
                    saved[key] = getattr(ai_class, key)
                except Exception:
                    pass
            _saved_aiclass_values = saved
            diag.info(f"[Doppelganger] saved Gaige's CharClass_DeathTrap values: {saved}")
        for key, value in TURRET_OVERRIDES.items():
            try:
                setattr(ai_class, key, value)
            except Exception:
                unrealsdk.logging.error(f"[Doppelganger] setting {key} failed:\n{traceback.format_exc()}")
        global _ground_pinned, _drops_logged
        _ground_pinned = _drops_logged = 0      # every cast logs its own first few

    # The nameplate title. Same story: edited in the .upk it renames Gaige's
    # Deathtrap too, so drive it from here and put it back afterwards.
    balance = _resolve_first("AIPawnBalanceDefinition", PAWN_BALANCE_PATHS, "DeathTrap balance")
    if balance is not None and len(balance.PlayThroughs) > 0:
        try:
            play_through = balance.PlayThroughs[0]
            if _saved_display_name is None:
                _saved_display_name = play_through.DisplayName
                diag.info(f"[Doppelganger] saved Gaige's Deathtrap DisplayName: {_saved_display_name!r}")
            play_through.DisplayName = DIGIJACK_DISPLAY_NAME
            diag.info(
                f"[Doppelganger] DisplayName now {balance.PlayThroughs[0].DisplayName!r}"
            )
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] setting DisplayName failed:\n{traceback.format_exc()}")


def _restore_shared_data() -> None:
    """Put Gaige's own values back. Runs whenever our skill ends, for any reason."""
    global _saved_aiclass_values, _saved_display_name

    if _saved_aiclass_values is not None:
        ai_class = _resolve_first("AIClassDefinition", DEATHTRAP_AICLASS_PATHS, "DeathTrap AIClass")
        if ai_class is not None:
            for key, value in _saved_aiclass_values.items():
                try:
                    setattr(ai_class, key, value)
                except Exception:
                    unrealsdk.logging.error(f"[Doppelganger] restoring {key} failed:\n{traceback.format_exc()}")
            diag.info("[Doppelganger] restored Gaige's CharClass_DeathTrap values")
        _saved_aiclass_values = None

    if _saved_display_name is not None:
        balance = _resolve_first("AIPawnBalanceDefinition", PAWN_BALANCE_PATHS, "DeathTrap balance")
        # The renamed balance definition can have an empty PlayThroughs array,
        # which threw IndexError here; and a saved name from an EARLIER
        # activation (against the pre-rename object) is not valid for it anyway.
        if balance is not None and len(balance.PlayThroughs) > 0:
            try:
                balance.PlayThroughs[0].DisplayName = _saved_display_name
            except Exception:
                unrealsdk.logging.error(f"[Doppelganger] restoring DisplayName failed:\n{traceback.format_exc()}")
        _saved_display_name = None


SWEEP_PULLBACK = 20.0     # keep the cylinder off the wall it stopped at
SWEEP_MIN_DISTANCE = 40.0 # just past the two cylinders' radii; never push a clone INTO a wall to satisfy it
# Height above the player's centre that a clone digistructs in at. TPS
# (tpsfallwatch): clones appear ~350 units above where they land, i.e. about
# 260 above a player standing on that floor, and take ~1s to drop.
# Measured in TPS with `tpsplace` (2026-09-11, 5 casts): a clone always
# APPEARS with its feet 81 units above the player's feet, whatever the ground
# does, then drops onto whatever is under it (~0.5s on flat ground, lands
# 80 up a 15-degree rise without falling at all, 205 down a drop).
SPAWN_LIFT = 81.0
# Same measurements, obstacle rule: the spawn point is the (forward 287,
# right 201) diagonal from the player, SHORTENED ALONG THAT DIAGONAL by the
# first thing the clone's box would hit; a wall 2m ahead gave both clones
# forward 221 / right 155 (0.77 of both), a wall on the left gave the left
# clone forward 80 / right 56 (0.28 of both) while the right one kept 287 /
# 201. So the lateral spread does shrink with the distance; the two-leg
# (sideways, then forward) variant is kept switchable but off.
TWO_LEG_SWEEP = False
# How far below the placed point to look for the floor at the spawn spot.
SPAWN_DROP_SEARCH = 700.0
# Stand clones on the ground at their own spot instead of at the player's
# level. Off: the user wants them level with Jack, falling off ledges.
GROUND_RELATIVE_SPAWN = False


def collision_extent(archetype: UObject | None) -> WrappedStruct:
    values = _cached_collision_values
    if values is None and archetype is not None and archetype.CylinderComponent is not None:
        cc = archetype.CylinderComponent
        values = {"CollisionRadius": cc.CollisionRadius, "CollisionHeight": cc.CollisionHeight}
    if values is None:
        values = {"CollisionRadius": 30.0, "CollisionHeight": 88.0}
    return unrealsdk.make_struct(
        "Vector", X=values["CollisionRadius"], Y=values["CollisionRadius"], Z=values["CollisionHeight"]
    )


def _box_free(player: UObject, point: WrappedStruct, extent: WrappedStruct) -> bool:
    """
    True if a box of `extent` centred on `point` overlaps nothing.

    Built on FindSpot, not FastTrace: with the clones out, FastTrace reported
    a zero-extent line going straight UP from the player's centre, in the
    open, as blocked at zero; it returns False unconditionally through the
    SDK. FindSpot (doppeltrace) genuinely relocates a point that is inside
    geometry and hands a free point back unchanged, so "unchanged" is a
    truthful free-space test.
    """
    found, out = player.FindSpot(BoxExtent=extent, SpotLocation=point)
    if not found:
        return False
    return abs(out.X - point.X) < 1.0 and abs(out.Y - point.Y) < 1.0 and abs(out.Z - point.Z) < 1.0


def _sweep(player: UObject, start: WrappedStruct, target: WrappedStruct, extent: WrappedStruct) -> tuple[float, float]:
    """
    Farthest fraction of the start->target line at which the clone's box is
    still free, and the line's length. Bisection on _box_free: 7 probes for
    ~3-unit precision over a 350-unit line. `start` itself is not tested.
    """
    dx, dy, dz = target.X - start.X, target.Y - start.Y, target.Z - start.Z
    length = (dx * dx + dy * dy + dz * dz) ** 0.5
    if length < 1.0:
        return 1.0, length
    if _box_free(player, target, extent):
        return 1.0, length
    lo, hi = 0.0, 1.0
    for _ in range(7):
        mid = (lo + hi) * 0.5
        point = unrealsdk.make_struct("Vector", X=start.X + dx * mid, Y=start.Y + dy * mid, Z=start.Z + dz * mid)
        if _box_free(player, point, extent):
            lo = mid
        else:
            hi = mid
    return lo, length


def _place_clone(player: UObject, target: WrappedStruct, extent: WrappedStruct,
                 lateral: WrappedStruct | None = None) -> tuple[WrappedStruct, bool]:
    """
    Where a clone digistructs in. Leg 1: the clone's box straight UP from a
    little above the player's centre to the spawn height (a low ceiling
    shortens it). Leg 2: the box SIDEWAYS to the clone's own side (`lateral`,
    the target minus its forward component). Leg 3: the box FORWARD from
    there to the spot. A wall or a rising slope shortens only the forward
    leg, so the clone still appears out on its side, just nearer; TPS
    behaviour (user-confirmed: slopes/walls change the distance, never the
    left/right spread). Without `lateral` the old single diagonal sweep is
    used. All legs are FindSpot-based free-space bisections. Returns
    (spot, True), or (target, False) if the queries raised.
    """
    start = player.Location
    # Height is FEET-relative: the clone's cylinder (88 half-height) is taller
    # than the player's, so "centre near the player's centre" put its feet
    # well above the player's; the original "too high". Its centre goes at
    # player feet + clone half-height + SPAWN_LIFT, i.e. feet SPAWN_LIFT above
    # the player's feet wherever the player stands: on flat ground it hovers
    # just above the floor; off a rock it falls, as wanted.
    try:
        player_half = float(player.CylinderComponent.CollisionHeight)
    except Exception:
        player_half = 66.0
    feet_z = start.Z - player_half
    target_z = feet_z + float(extent.Z) + SPAWN_LIFT
    try:
        base = unrealsdk.make_struct("Vector", X=start.X, Y=start.Y, Z=start.Z)
        top = unrealsdk.make_struct("Vector", X=start.X, Y=start.Y, Z=target_z)
        if target_z > start.Z + 1.0:
            up_frac, up_len = _sweep(player, base, top, extent)
            lift = up_len if up_frac >= 1.0 else max(0.0, up_frac * up_len - SWEEP_PULLBACK)
            lifted_z = start.Z + lift
        else:
            lift, lifted_z = target_z - start.Z, target_z
        lifted = unrealsdk.make_struct("Vector", X=start.X, Y=start.Y, Z=lifted_z)
        side_note = ""
        if lateral is not None:
            # leg 2: sideways. A wall on that side shortens it (never below
            # the two cylinders' radii); the forward leg starts from here.
            side_target = unrealsdk.make_struct("Vector", X=lateral.X, Y=lateral.Y, Z=lifted.Z)
            side_frac, side_len = _sweep(player, lifted, side_target, extent)
            side_dist = side_len if side_frac >= 1.0 else max(SWEEP_MIN_DISTANCE, side_frac * side_len - SWEEP_PULLBACK)
            sf = min(1.0, side_dist / side_len) if side_len > 0 else 1.0
            lifted = unrealsdk.make_struct(
                "Vector", X=lifted.X + (side_target.X - lifted.X) * sf, Y=lifted.Y + (side_target.Y - lifted.Y) * sf, Z=lifted.Z
            )
            side_note = f", side {side_dist:.0f}/{side_len:.0f}" + (" (obstacle)" if side_frac < 1.0 else "")
            out_target = unrealsdk.make_struct(
                "Vector", X=lifted.X + (target.X - lateral.X), Y=lifted.Y + (target.Y - lateral.Y), Z=lifted.Z
            )
            forward_min = 0.0          # fully blocked ahead: the clone sits beside the player
        else:
            out_target = unrealsdk.make_struct("Vector", X=target.X, Y=target.Y, Z=lifted.Z)
            forward_min = SWEEP_MIN_DISTANCE
        out_frac, out_len = _sweep(player, lifted, out_target, extent)
    except Exception:
        unrealsdk.logging.error("[Doppelganger] placement sweep failed: " + traceback.format_exc())
        return target, False
    if out_frac >= 1.0:
        distance = out_len
    else:
        distance = max(forward_min, out_frac * out_len - SWEEP_PULLBACK)
    frac = min(1.0, distance / out_len) if out_len > 0 else 1.0
    placed = unrealsdk.make_struct(
        "Vector",
        X=lifted.X + (out_target.X - lifted.X) * frac,
        Y=lifted.Y + (out_target.Y - lifted.Y) * frac,
        Z=lifted.Z,
    )
    # Ground-relative placement (navmesh floor at the spot) was tried and
    # rejected: the user wants player-level spawns that fall off ledges.
    if GROUND_RELATIVE_SPAWN:
        floor_z = _navmesh_floor_z(placed, extent)
        if floor_z is not None:
            stand_z = floor_z + float(extent.Z) + SPAWN_LIFT
            if abs(placed.Z - stand_z) <= SPAWN_DROP_SEARCH:
                placed = unrealsdk.make_struct("Vector", X=placed.X, Y=placed.Y, Z=stand_z)
    diag.info(
        f"[Doppelganger] placement: feet +{SPAWN_LIFT:.0f} over the player's (centre z {placed.Z:.0f}), "
        f"forward {distance:.0f}/{out_len:.0f}" + (" (obstacle)" if out_frac < 1.0 else "") + side_note
    )
    return placed, True


_logged_anchor_shape = False


def _navmesh_floor_z(point: WrappedStruct, extent: WrappedStruct) -> float | None:
    """
    Z of the navmesh under `point`, via the static anchor lookup, or None.

    The lookup answered False for a point ~180 units above the mesh, so it
    only validates points near a polygon: walk a ladder of heights downward
    and take the first one it accepts.
    """
    global _logged_anchor_shape
    try:
        cdo = unrealsdk.find_class("NavigationHandle").ClassDefaultObject
    except Exception:
        return None
    zero = unrealsdk.make_struct("Vector", X=0.0, Y=0.0, Z=0.0)
    step = 60.0
    n = int(SPAWN_DROP_SEARCH // step) + 1
    for k in range(n):
        probe = unrealsdk.make_struct("Vector", X=point.X, Y=point.Y, Z=point.Z - k * step)
        try:
            result = cdo.StaticGetValidatedAnchorPosition(
                StartCheckBaseLocation=probe, Extent=extent, out_NewAnchorLoc=zero
            )
        except Exception:
            if not _logged_anchor_shape:
                _logged_anchor_shape = True
                unrealsdk.logging.error("[Doppelganger] StaticGetValidatedAnchorPosition failed: " + traceback.format_exc())
            return None
        try:
            ok, anchor = bool(result[0]), result[1]
        except Exception:
            return None
        if ok and anchor is not None and abs(anchor.X - point.X) <= 120.0 and abs(anchor.Y - point.Y) <= 120.0:
            if not _logged_anchor_shape:
                _logged_anchor_shape = True
                diag.info(f"[Doppelganger] navmesh anchor accepted at step {k} ({k * step:.0f} down): {anchor}")
            return float(anchor.Z)
    return None


def _trace_ground(near: WrappedStruct) -> float | None:
    """
    Real floor height under a candidate spawn point, or None.

    Needed because the clones cannot fall. SetPhysics(PHYS_FALLING) was
    confirmed inert; the log shows "physics 0 -> 0"; since bIsTurret pins
    these pawns at PHYS_None, and that same flag is what stops them wandering,
    so it stays. A pawn that can't fall has to be placed on the ground exactly,
    and the player's own feet height is only correct on flat ground directly
    underfoot, which is why clones offset onto a slope hung in the air.
    """
    global _logged_trace_shape
    if _pc is None or _pc.Pawn is None:
        return None
    try:
        start = unrealsdk.make_struct("Vector", X=near.X, Y=near.Y, Z=near.Z + GROUND_TRACE_UP)
        end = unrealsdk.make_struct("Vector", X=near.X, Y=near.Y, Z=near.Z - GROUND_TRACE_DOWN)
        zero = unrealsdk.make_struct("Vector", X=0.0, Y=0.0, Z=0.0)
        # Out params are REQUIRED arguments here, not just positional ones:
        # naming the inputs alone still failed with "Trace() missing 2 required
        # positional arguments: 'HitLocation', and 'HitNormal'". So hand it
        # throwaway vectors for both and read the real values off the returned
        # tuple. (FindSpot needed the same treatment for its single out param.)
        # bTraceActors=True now: with it False the trace reported no hit at all
        # (returned actor None) even straight down onto solid ground.
        # No variant has ever returned a hit, so try several. TPS's own spawn
        # graph traces to the ground before spawning (Behavior_Trace_26/27), and
        # NavMeshWalking pawns only snap to the mesh within a small height
        # tolerance; which is exactly the "sometimes they fall, mostly they
        # float" behaviour. A long ray from well above, from more than one
        # tracing actor, since a pawn's own trace can be blocked by its start
        # point sitting inside geometry.
        far_start = unrealsdk.make_struct("Vector", X=near.X, Y=near.Y, Z=near.Z + 1500.0)
        far_end = unrealsdk.make_struct("Vector", X=near.X, Y=near.Y, Z=near.Z - 4000.0)
        tracers = [("pawn", _pc.Pawn), ("controller", _pc)]
        try:
            tracers.append(("worldinfo", _pc.WorldInfo))
        except Exception:
            pass
        result = None
        for label, tracer in tracers:
            for actors in (False, True):
                try:
                    r = tracer.Trace(
                        HitLocation=zero, HitNormal=zero, TraceEnd=far_end, TraceStart=far_start,
                        bTraceActors=actors, Extent=zero,
                    )
                except Exception:
                    continue
                if r and r[0] is not None:
                    result = r
                    if not _logged_trace_shape:
                        diag.info(
                            f"[Doppelganger] ground trace HIT via {label} bTraceActors={actors}: {r[1]}"
                        )
                    break
            if result is not None:
                break
        if result is None:
            # Trace() never hits world geometry through the SDK, from any actor.
            # FastTrace only answers "is the line clear?", but a bisection of a
            # dozen of them finds the floor to within a couple of units, and it
            # has no out-params to go wrong.
            floor = _ground_via_fasttrace(near)
            if not _logged_trace_shape:
                _logged_trace_shape = True
                diag.info(
                    f"[Doppelganger] ground trace: Trace() missed; FastTrace bisection -> {floor}"
                )
            return floor
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] ground trace failed:\n{traceback.format_exc()}")
        return None
    # Trace returns (hit actor, HitLocation, HitNormal, ...); the actor is
    # None when nothing was hit, in which case there is no floor to report.
    try:
        if not _logged_trace_shape:
            _logged_trace_shape = True
            diag.info(f"[Doppelganger] Trace() returned: {result!r}")
        hit_actor = result[0]
        hit_location = result[1]
        if hit_actor is None:
            return None
        return hit_location.Z
    except Exception:
        diag.info(f"[Doppelganger] unexpected Trace() result shape: {result!r}")
        return None


def _fast_clear(tracer: UObject, x: float, y: float, z_from: float, z_to: float) -> bool:
    """True if the vertical line from z_from down to z_to at (x, y) is unobstructed."""
    a = unrealsdk.make_struct("Vector", X=x, Y=y, Z=z_from)
    b = unrealsdk.make_struct("Vector", X=x, Y=y, Z=z_to)
    return bool(tracer.FastTrace(TraceEnd=b, TraceStart=a))


def _ground_via_fasttrace(near: WrappedStruct) -> float | None:
    """
    Floor height under `near` by bisecting FastTrace between a high point and a
    low point: the line from high to mid is clear while mid is above the floor,
    and blocked once mid is below it. ~12 probes for ~1-unit precision over a
    5000-unit span. Returns None if the whole span is clear (no floor) or the
    whole span is blocked (started inside geometry).
    """
    if _pc is None or _pc.Pawn is None:
        return None
    tracer = _pc.Pawn
    x, y = near.X, near.Y
    high = near.Z + 1500.0
    low = near.Z - 3500.0
    try:
        if _fast_clear(tracer, x, y, high, low):
            return None  # nothing between; no floor under this point
        if not _fast_clear(tracer, x, y, high, high - 1.0):
            return None  # start is inside geometry
        for _ in range(13):
            mid = (high + low) * 0.5
            if _fast_clear(tracer, x, y, high, mid):
                high = mid
            else:
                low = mid
        return high
    except Exception:
        unrealsdk.logging.error("[Doppelganger] FastTrace bisection failed: " + traceback.format_exc())
        return None


def _reposition_native(native: UObject) -> None:
    """
    Put the natively-spawned pawn where we actually want it, after the fact.

    Driving Behavior_SpawnFromPopulationSystem_8.SpawnLocOffset does not work:
    with (-290.7, -193.1, 40) written and read back intact, the pawn still
    appeared ~272 units directly BEHIND the player with no lateral offset at
    all; a placement that matches neither the value written nor any rotation
    of it. So either the running skill uses a different behavior object than
    the one that path resolves, or the field is not what decides this. Either
    way, moving the pawn once it exists is deterministic and settles it; the
    old per-tick Location rewrite that visibly rubber-banded is not what this
    is; it happens exactly once, on the tick the pawn first appears.
    """
    global _repositioned_native
    if _repositioned_native or _pc is None or _pc.Pawn is None or _cast_yaw is None:
        return
    _repositioned_native = True
    player = _pc.Pawn
    (fwd_x, fwd_y), (right_x, right_y) = _forward_right(_cast_yaw)
    lateral = SPAWN_OFFSET_RIGHT * NATIVE_SIDE
    try:
        ground_z = player.Location.Z - player.CylinderComponent.CollisionHeight
    except Exception:
        ground_z = player.Location.Z - 44.0
    target = unrealsdk.make_struct(
        "Vector",
        X=player.Location.X + fwd_x * SPAWN_OFFSET_FORWARD + right_x * lateral,
        Y=player.Location.Y + fwd_y * SPAWN_OFFSET_FORWARD + right_y * lateral,
        Z=ground_z,
    )
    traced = _trace_ground(target)
    if traced is not None:
        target = unrealsdk.make_struct("Vector", X=target.X, Y=target.Y, Z=traced)
    # SetLocation refuses the move if the destination overlaps geometry, and it
    # did exactly that last run (returned False) because the ground trace was
    # broken and the target Z came from the player's own feet; 71 units below
    # the terrain the pawn was standing on. Try the traced spot, then the
    # pawn's existing height, then progressively higher, and report which took.
    before = native.Location
    candidates = [target]
    candidates.append(unrealsdk.make_struct("Vector", X=target.X, Y=target.Y, Z=before.Z))
    for lift in (50.0, 150.0, 300.0):
        candidates.append(unrealsdk.make_struct("Vector", X=target.X, Y=target.Y, Z=target.Z + lift))
    for attempt, candidate in enumerate(candidates):
        try:
            if native.SetLocation(candidate):
                diag.info(
                    f"[Doppelganger] repositioned native pawn: {before} -> {native.Location} "
                    f"(candidate #{attempt} {candidate})"
                )
                return
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] SetLocation failed:\n{traceback.format_exc()}")
            return
    diag.info(
        f"[Doppelganger] could not reposition native pawn; every candidate was rejected "
        f"(target={target}, still at {native.Location})"
    )


def _dump_spawn_behaviors() -> None:
    """
    One-time: list every Behavior_SpawnFromPopulationSystem in memory.

    SPAWN_BEHAVIOR_PATH resolves and accepts writes, but the pawn ignores
    them, so the obvious suspect is that the running skill uses a different
    one of these objects entirely. Enumerating them says so outright.
    """
    global _dumped_spawn_behaviors
    if _dumped_spawn_behaviors:
        return
    _dumped_spawn_behaviors = True
    try:
        found = list(unrealsdk.find_all("Behavior_SpawnFromPopulationSystem"))
    except Exception:
        diag.info(f"[Doppelganger] find_all failed: {traceback.format_exc(limit=0).strip()}")
        return
    diag.info(f"[Doppelganger] {len(found)} Behavior_SpawnFromPopulationSystem objects in memory:")
    for behavior in found:
        try:
            diag.info(
                f"[Doppelganger]   {behavior._path_name()} SpawnLocOffset={behavior.SpawnLocOffset} "
                f"bRelative={behavior.bRelativeSpawnOffset} bOnGround={behavior.bSpawnOnGround} "
                f"SavedRef={behavior.SavedReferenceName}"
            )
        except Exception:
            diag.info(f"[Doppelganger]   {behavior} (unreadable)")


def _hide_nameplate(pawn: UObject | None) -> None:
    """
    Stop the permanent floating title over a clone.

    Deathtrap deliberately shows one so you can always find him; Digi-Jacks
    don't; in TPS they behave like any other NPC, showing name and health
    only when looked at. bHideInfoOnHud is the flag this file was explicitly
    setting to False to keep the Deathtrap behaviour.
    """
    if pawn is None:
        return
    global _dumped_hud_flags
    if CLONE_MASTERED_DISPLAY_NAME is not None:
        try:
            before = pawn.MasteredDisplayName
            pawn.MasteredDisplayName = CLONE_MASTERED_DISPLAY_NAME
            if diag.enabled:
                diag.info(
                    f"[Doppelganger] MasteredDisplayName {before!r} -> {pawn.MasteredDisplayName!r}"
                )
        except Exception:
            unrealsdk.logging.error("[Doppelganger] MasteredDisplayName failed:\n" + traceback.format_exc())
    try:
        pawn.bHideInfoOnHud = HIDE_CLONE_NAMEPLATE
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] bHideInfoOnHud failed:\n{traceback.format_exc()}")
    # If hiding the title also hides the look-at readout, the separate flag
    # for that is in here somewhere; dump the candidates once.
    if _DEBUG and not _dumped_hud_flags:
        _dumped_hud_flags = True
        try:
            # bHideInfoOnHud is set True and the floating tag still shows, so
            # it is not the flag that governs it. Widened to every boolean that
            # could plausibly drive a pet nameplate; BL2 draws those for
            # PlayerMaster-owned pawns (which is what Deathtrap is), so the
            # answer is likely an allegiance/master flag rather than a HUD one.
            hits = sorted(
                n for n in dir(pawn)
                if not n.startswith("_")
                and any(k in n.lower() for k in (
                    "hud", "nameplate", "showname", "infoon", "minimap",
                    "tag", "master", "ally", "allegiance", "friend", "icon", "display",
                ))
            )
            values = {}
            for n in hits:
                try:
                    v = getattr(pawn, n)
                except Exception:
                    continue
                if not callable(v):
                    values[n] = v
            if diag.enabled:
                diag.info(f"[Doppelganger] pawn HUD flags: {values}")
        except Exception:
            pass


# With a crowd out, the same clones were looked up by path over and over in one frame (the watchdogs, the spawn-in,
# the lifecycle, skills' amp and Collaborate passes: twelve Digi-Jacks under Hostile Takeover, 2026-10-01). Inside one
# PlayerTick hook call the answer cannot change (objects are only freed by the garbage collector, between frames), so
# lookups are remembered for that call alone and dropped when it returns; outside it every call looks up afresh.
_pawn_cache: dict | None = None
_MISS = object()


def _resolve_pawn(path: str | None) -> UObject | None:
    """A pawn by path, or None if it no longer exists. See _clones."""
    if not path:
        return None
    cache = _pawn_cache
    if cache is not None:
        hit = cache.get(path, _MISS)
        if hit is not _MISS:
            return hit
    try:
        pawn = unrealsdk.find_object("WillowAIPawn", path)
    except Exception:
        pawn = None
    if cache is not None:
        cache[path] = pawn
    return pawn


def pawn_cache_begin() -> None:
    global _pawn_cache, _frame_token
    _pawn_cache = {}
    _frame_token += 1


def pawn_cache_end() -> None:
    global _pawn_cache
    _pawn_cache = None


def _pawn_path(pawn: UObject) -> str | None:
    try:
        return pawn._path_name()
    except Exception:
        return None


def _live_pool_manager() -> UObject | None:
    """
    A ResourcePoolManager that is definitely still alive.

    Sourced from the PLAYER pawn, which by definition outlives every clone;
    unlike the native DeathTrap pawn this used to be cached from, which gets
    retired seconds into the skill. Type-checked before returning, because the
    whole point is to never hand native code something stale.
    """
    if _pc is None or _pc.Pawn is None:
        return None
    try:
        manager = _pc.Pawn.HealthPool.PoolManager
    except Exception:
        manager = None
    if manager is None:
        try:
            managers = [m for m in unrealsdk.find_all("ResourcePoolManager") if "Default__" not in m._path_name()]
            manager = managers[0] if managers else None
        except Exception:
            manager = None
    if manager is None:
        return None
    try:
        if manager.Class.Name != "ResourcePoolManager":
            diag.info(f"[Doppelganger] pool manager candidate was a {manager.Class.Name}; ignoring")
            return None
    except Exception:
        return None
    return manager


# Straight from the live TPS Digi-Jack dump (tps_dump.log, clone slot
# JackClone): value and BaseValue pairs the pawn actually carries.
# TPS Digi-Jack: GetGravityZ() = -400 on the clone. BL2 world gravity is
# -500, so scale the clone to match (0.8). Read back through GetGravityZ()
# to confirm BL2 honours the attribute; the log line says either way.
DIGIJACK_GRAVITY_SCALE = 0.8

DIGIJACK_PAWN_MOVEMENT = {
    "CustomGravityScaling": DIGIJACK_GRAVITY_SCALE,
    "AccelRate": 2048.0,
    "AirSpeed": 440.0,
    "AirControl": 0.05,
    "GroundSpeed": 0.0,
    "JumpZ": 0.0,
    "WalkingPct": 1.0,
    "MaxFallSpeed": 1200.0,
    "MaxStepHeight": 70.0,
    "WalkableFloorZ": 0.7,
}


def _apply_pawn_movement(pawn: UObject) -> None:
    # The before/after reads are for the log only: three engine reads and a write per value cost ~2.5 ms a spawn
    # (doppelperf, 2026-10-01), so without diagnostic logging the values are only written.
    if not diag.enabled:
        for key, value in DIGIJACK_PAWN_MOVEMENT.items():
            for name in _MOVEMENT_FIELDS.setdefault(key, [key, key + "BaseValue"]):
                try:
                    setattr(pawn, name, value)
                except Exception:
                    _MOVEMENT_FIELDS[key] = [n for n in _MOVEMENT_FIELDS[key] if n != name]   # not on this class: skip it next time
        return
    before, after = {}, {}
    for key, value in DIGIJACK_PAWN_MOVEMENT.items():
        for name in (key, key + "BaseValue"):
            try:
                before[name] = getattr(pawn, name)
            except Exception:
                continue
            try:
                setattr(pawn, name, value)
                after[name] = getattr(pawn, name)
            except Exception:
                after[name] = "FAILED"
    if diag.enabled:
        diag.info(f"[Doppelganger] pawn movement before: {before}")
        if diag.enabled:
            diag.info(f"[Doppelganger] pawn movement after:  {after}")
    try:
        if diag.enabled:
            diag.info(
                f"[Doppelganger] pawn GetGravityZ() = {pawn.GetGravityZ()} (TPS clone: -400; unscaled BL2: -500)"
            )
    except Exception:
        pass


_MOVEMENT_FIELDS: dict = {}       # movement value -> the pawn fields it is written to (a missing one is dropped)
SNAP_TO_NAVMESH = False


def _snap_to_navmesh(pawn: UObject, probe_only: bool = False) -> None:
    """
    Stand the clone on the navmesh at its spawn point.

    First pass used Controller.NavigationHandle.ComputeValidFinalDestination
    and NavigationHandle.LineCheck; both ran without error and both reported
    no mesh under every spawn point (the handle has no pathing params cached
    on a fresh controller, so its polygon lookup has zero search extent).
    WillowPawn carries its own native navmesh queries; from WillowGame.upk:
        GetNearestPositionOnNavMesh() -> Vector   [Final Native]
        GetVertDistToNavMesh() -> float           [Final Native]
        IsAboveNavMesh() -> bool                  [Final Native]
    These are what the pawn's own NavMeshWalking physics uses, so they see the
    mesh the pawn will stand on. Every value is logged so the first run tells
    us whether the returned point is floor height or pawn-centre height.
    """
    before = pawn.Location
    try:
        half_height = float(pawn.CylinderComponent.CollisionHeight)
    except Exception:
        half_height = 88.0
    try:
        above = pawn.IsAboveNavMesh()
    except Exception:
        above = "?"
    try:
        vert = pawn.GetVertDistToNavMesh()
    except Exception:
        vert = "?"
    try:
        nearest = pawn.GetNearestPositionOnNavMesh()
    except Exception:
        unrealsdk.logging.error("[Doppelganger] GetNearestPositionOnNavMesh failed: " + traceback.format_exc())
        nearest = None
    if diag.enabled:
        diag.info(
            f"[Doppelganger] navmesh probe: loc z={before.Z:.1f} above={above} vertDist={vert} nearest={nearest}"
        )
    # It returns a BasedPosition struct, not a Vector: {Base, Position,
    # CachedBaseLocation, ...}. Reading .X off it raised, which aborted
    # _spawn_clone AFTER Spawn() and before the pawn was registered; so the
    # lifecycle tick spawned another one every 0.1s (218 clones). The numbers
    # from that run: loc z 7572.1, Position.Z 7337.5, vertDist 146.6, and
    # 7572.1 - 7337.5 - 146.6 = 88 = CollisionHeight. So Position is the floor,
    # vertDist is measured from the feet, and the clone stands at
    # Position.Z + CollisionHeight; the spawn point was 146 units up in the
    # air, which is the floating.
    try:
        nearest = nearest.Position
    except Exception:
        pass
    if nearest is None or (abs(nearest.X) < 1.0 and abs(nearest.Y) < 1.0 and abs(nearest.Z) < 1.0):
        if diag.enabled:
            diag.info("[Doppelganger] navmesh probe: no usable point; leaving the clone where it is")
        return
    if abs(nearest.Z - before.Z) < 2.0 and abs(nearest.X - before.X) < 2.0 and abs(nearest.Y - before.Y) < 2.0:
        if diag.enabled:
            diag.info("[Doppelganger] navmesh probe: already on the mesh")
        return
    if probe_only:
        return
    # SetLocation(Position.Z + CollisionHeight) came back moved=False on every
    # clone: a teleport whose cylinder ends up touching the floor is an
    # encroachment and the engine refuses it. Actor.Move(Delta) is a collision
    # SWEEP instead; it slides the cylinder down until it contacts the floor
    # and stops there, which is exactly "stand on the ground". Sweep by the
    # measured vertical distance plus a margin; contact ends it early.
    drop = None
    try:
        drop = float(vert)
    except Exception:
        drop = float(before.Z - (nearest.Z + half_height))
    delta = unrealsdk.make_struct("Vector", X=0.0, Y=0.0, Z=-(drop + 20.0))
    moved = None
    try:
        moved = pawn.Move(delta)
    except Exception:
        unrealsdk.logging.error("[Doppelganger] navmesh snap Move failed: " + traceback.format_exc())
    try:
        after_z = pawn.Location.Z
        after_vert = pawn.GetVertDistToNavMesh()
        after_above = pawn.IsAboveNavMesh()
    except Exception:
        after_z, after_vert, after_above = "?", "?", "?"
    if diag.enabled:
        diag.info(
            f"[Doppelganger] navmesh snap: Move(z {-(drop + 20.0):.1f}) -> {moved}; "
            f"z {before.Z:.1f} -> {after_z} vertDist {vert} -> {after_vert} above={after_above}"
        )
    # If the sweep left it well above the mesh, try the teleport a little
    # above the floor so the cylinder is not touching anything.
    try:
        still_high = float(after_vert) > 25.0
    except Exception:
        still_high = False
    if still_high:
        for lift in (4.0, 16.0, 40.0):
            dest = unrealsdk.make_struct("Vector", X=nearest.X, Y=nearest.Y, Z=nearest.Z + half_height + lift)
            try:
                ok = pawn.SetLocation(dest)
            except Exception:
                ok = False
            if diag.enabled:
                diag.info(f"[Doppelganger] navmesh snap: SetLocation(floor+{half_height:.0f}+{lift:.0f}) -> {ok}")
            if ok:
                break


def _drop_pawn(pawn: UObject | None) -> None:
    """
    Put a clone into PHYS_Falling so gravity actually applies to it.

    History: with bIsTurret on, SetPhysics read back 0 -> 0 (PHYS_None
    pinned); with it off, 12 -> 12 (NavMeshWalking pinned) even after the
    class def's Physics was cleared to 0. The pawn refuses the call itself.
    Writing the property directly (FALL_METHOD "direct") is what works.
    """
    try:
        if pawn is not None and pawn._path_name() in _no_drop_paths:
            _no_drop_paths.discard(pawn._path_name())
            return                            # placed at a remembered resting height: no fall, no turret window
    except Exception:  # noqa: BLE001
        pass
    if pawn is None:
        return
    try:
        before = pawn.Physics
        _apply_fall_method(pawn, FALL_METHOD)
        global _drops_logged
        if _drops_logged < 12:
            _drops_logged += 1
            if diag.enabled:
                diag.info(f"[Doppelganger] drop: {pawn.Name} physics {int(before)} -> {int(pawn.Physics)}")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] fall method {FALL_METHOD!r} failed:\n{traceback.format_exc()}")


# Which way a freshly spawned clone is pushed into a real fall. Switchable at
# runtime by the `doppelphys <method>` console command. RESULT (2026-09-10,
# doppelfallwatch): SetPhysics(PHYS_Falling) is refused by the pawn and reads
# back 12 every time, whatever the class def says; writing the Physics
# property DIRECTLY sticks; phys=2, velocity ramps -16 -> -467 u/s over
# 0.45s, then Landed() hands it to NavMeshWalking (12). Same curve shape as a
# TPS Digi-Jack.
FALL_METHOD = "direct"


def _apply_fall_method(pawn: UObject, method: str) -> None:
    if method == "setphysics":
        pawn.SetPhysics(PHYS_FALLING)
    elif method == "direct":
        pawn.Physics = PHYS_FALLING
    elif method == "walkingphys":
        pawn.WalkingPhysics = 1
        pawn.SetPhysics(PHYS_FALLING)
    elif method == "movement":
        pawn.SetMovementPhysics()
    elif method == "drop":
        pawn.DropToGround()
    elif method == "velocity":
        pawn.Velocity = unrealsdk.make_struct("Vector", X=0.0, Y=0.0, Z=-600.0)
    elif method == "nomind":
        ctrl = pawn.Controller
        if ctrl is not None:
            ctrl.UnPossess()
        pawn.SetPhysics(PHYS_FALLING)
        if ctrl is not None:
            ctrl.Possess(pawn, False)
    elif method == "lift":
        pawn.Physics = PHYS_FALLING
        pawn.Move(unrealsdk.make_struct("Vector", X=0.0, Y=0.0, Z=1.0))
    elif method == "none":
        return
    else:
        raise ValueError(f"unknown fall method {method!r}")


def _capture_balance_state(pawn: UObject) -> None:
    """
    Remember the native pawn's BalanceDefinitionState field-by-field.

    The "Digi-Jack" half of a clone's nameplate comes from the balance
    definition's PlayThroughs[0].DisplayName, which the engine attaches when
    it spawns a pawn through the population system. Our own Spawn()'d clones
    skip that entirely, which is why the first (native) clone is titled and
    every replacement after it shows only the player's name.

    Captured as plain field VALUES rather than by holding the struct, for the
    same reason every other cache in this file does: the pawn it came off gets
    destroyed, and a respawn has to work when nothing live is left.
    """
    global _cached_balance_fields
    if _cached_balance_fields is not None:
        return
    try:
        state = pawn.BalanceDefinitionState
    except Exception:
        diag.info("[Doppelganger] pawn has no BalanceDefinitionState property")
        _cached_balance_fields = {}
        return
    fields = {}
    try:
        for name in dir(state):
            if name.startswith("_"):
                continue
            try:
                value = getattr(state, name)
            except Exception:
                continue
            if callable(value):
                continue
            fields[name] = value
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] reading BalanceDefinitionState failed:\n{traceback.format_exc()}")
    _cached_balance_fields = fields
    diag.info(f"[Doppelganger] captured BalanceDefinitionState: {fields}")


BADASS_LEVEL_BONUS = 1      # Promote the Ranks' badass clones spawn one level above the player in TPS


def _player_level() -> int:
    for fn in (lambda: int(_pc.PlayerReplicationInfo.ExpLevel), lambda: int(_pc.Pawn.GetExpLevel())):
        try:
            level = fn()
            if level > 0:
                return level
        except Exception:
            pass
    return 1


# --- Digi-Jacks and Overpower levels (the user's request, 2026-09-27; on by default) ---------------------
# On OP levels the enemies are the player's level plus the OP level, which the game keeps in
# WillowGameReplicationInfo.OverpowerLevelModifier; the clones took the player's level alone and fell
# behind them. With the setting on they take the OP level on top.
_op_option = None
_op_logged = False


def make_op_option():
    global _op_option
    from mods_base import BoolOption
    _op_option = BoolOption(
        "Digi-Jacks scale with OP level", True, "On", "Off",
        description="On OP levels, Digi-Jacks spawn at your level plus the OP level, like enemies.")
    return _op_option


def _op_level() -> int:
    if _op_option is not None and not _op_option.value:
        return 0
    try:
        return max(0, int((_pc or _live_pc).WorldInfo.GRI.OverpowerLevelModifier))
    except Exception:  # noqa: BLE001
        return 0


def _apply_clone_level(pawn: UObject, badass: bool = False) -> None:
    """
    Level the clone like the population system would: a hand-spawned pawn
    keeps GameStage/ExpLevel 0, so its nameplate read "00" and its health
    pool and non-weapon damage scaled as level 0 (2026-09-13). TPS clones
    match the player's level; badass ones sit one above.
    """
    op = _op_level()
    level = _player_level() + op + (BADASS_LEVEL_BONUS if badass else 0)
    if op:
        global _op_logged
        if not _op_logged:
            _op_logged = True
            unrealsdk.logging.info(f"[Doppelganger] Digi-Jacks at level {level}: your level {_player_level()} + OP {op}"
                                   + (" + 1 (badass)" if badass else ""))
    try:
        pawn.SetGameStage(NewGameStage=level)
        pawn.SetExpLevel(NewExpLevel=level)
        if diag.enabled:
            diag.info(f"[Doppelganger] clone level set to {level}: GetExpLevel()={pawn.GetExpLevel()} GameStage={pawn.GameStage}")
    except Exception:
        unrealsdk.logging.error("[Doppelganger] setting clone level failed: " + traceback.format_exc().splitlines()[-1])


BADASS_BALANCE_PATH = "GD_Quince_JackClone.Balance.PawnBalance_Badass_DigiJack"


def _apply_balance_state(pawn: UObject, reference_pawn: UObject | None, badass: bool = False) -> None:
    """Give a hand-spawned clone the same balance state (and so the same
    nameplate title) the natively-spawned one gets for free. A badass gets the
    cached fields with the balance definition swapped for the badass one."""
    global _cached_balance_fields
    if not _cached_balance_fields:
        # No native reference pawn any more (v41 cut the graph's spawn node: with Potential
        # skilled its delayed spawn nova fired on the retired pawn and hung the game). The
        # engine-spawned pawn's state was measured as exactly these three fields.
        balance = _resolve_first("AIPawnBalanceDefinition", PAWN_BALANCE_PATHS, "DeathTrap balance")
        if balance is not None:
            _cached_balance_fields = {"BalanceDefinition": balance, "GradeIndex": -1, "bGradeCustomizationsApplied": True}
    if badass and _cached_balance_fields:
        try:
            fields = dict(_cached_balance_fields)
            balance = _find_object_any(BADASS_BALANCE_PATH, "AIPawnBalanceDefinition")
            for key in fields:
                if "BalanceDefinition" in key and not isinstance(fields[key], (int, float)):
                    fields[key] = balance
            pawn.BalanceDefinitionState = unrealsdk.make_struct("BalanceDefSpawnedActorState", **fields)
            if diag.enabled:
                diag.info(f"[Doppelganger] badass BalanceDefinitionState -> {pawn.BalanceDefinitionState}")
            return
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] badass BalanceDefinitionState failed:\n{traceback.format_exc()}")
    if reference_pawn is not None:
        try:
            pawn.BalanceDefinitionState = reference_pawn.BalanceDefinitionState
            if diag.enabled:
                diag.info("[Doppelganger] copied BalanceDefinitionState from the live native pawn")
            return
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] copying BalanceDefinitionState failed:\n{traceback.format_exc()}")
    # The struct's real type name is BalanceDefSpawnedActorState (it showed up
    # in the pawn dump as ScriptStruct'Engine.Pawn:BalanceDefSpawnedActorState')
    #; "BalanceDefinitionState" is only the PROPERTY name, which is why
    # make_struct kept reporting "Couldn't find struct". That failure is
    # exactly why every clone after the first lost its title: the first one
    # copies the struct off the live native pawn and works, and every
    # replacement after it had to rebuild and couldn't.
    if _cached_balance_fields:
        try:
            fields = dict(_cached_balance_fields)
            # the cached BalanceDefinition is a wrapper captured at some earlier spawn: swap in a
            # fresh lookup so a purge-and-reload of the package in between cannot hand Spawn() a
            # dead pointer (the 2026-09-15 crash pattern)
            balance = _resolve_first("AIPawnBalanceDefinition", PAWN_BALANCE_PATHS, "DeathTrap balance")
            if balance is not None:
                for key in fields:
                    if "BalanceDefinition" in key and not isinstance(fields[key], (int, float)):
                        fields[key] = balance
            pawn.BalanceDefinitionState = unrealsdk.make_struct(
                "BalanceDefSpawnedActorState", **fields
            )
            if diag.enabled:
                diag.info(
                    f"[Doppelganger] rebuilt BalanceDefinitionState -> {pawn.BalanceDefinitionState}"
                )
            return
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] rebuilding BalanceDefinitionState failed:\n{traceback.format_exc()}")


def _dump_name_state(pawn: UObject, label: str) -> None:
    """
    One-time comparison of every name/title-ish member on a pawn.

    The nameplate title is confirmed to come from the balance definition (the
    DisplayName edit in Pawn_Balance_DeathTrap is what put "Digi-Jack" there),
    but which property the HUD actually reads it through is a guess; so dump
    both pawns' name-ish state once and compare a titled clone against an
    untitled one instead of guessing again.
    """
    if not diag.enabled:
        return                                   # a dir() walk of the pawn: only for the diagnostic log
    try:
        hits = sorted(
            n for n in dir(pawn)
            if not n.startswith("_")
            and any(k in n.lower() for k in ("name", "balance", "display", "title"))
        )
    except Exception:
        return
    values = {}
    for n in hits:
        try:
            v = getattr(pawn, n)
        except Exception:
            continue
        if callable(v):
            continue
        values[n] = v
    diag.info(f"[Doppelganger] name state [{label}]: {values}")


_resolved_paths: dict = {}


def _resolve_first(class_name: str, paths, label: str):
    """
    First of `paths` that actually resolves, or None. Logged once per label.

    Renaming a package inside our .upk moves every object under it, so a single
    hardcoded path would break the moment a rename lands (and silently; the
    lookups here are all wrapped). Trying the candidates in order and reporting
    the winner makes a rename a no-op for the code and tells us what the file
    really holds.
    """
    if label in _resolved_paths:
        _, cached_path = _resolved_paths[label]
        if cached_path is not None:
            # The wrapper itself is never reused across calls: a GC purge between two calls
            # left the 2026-09-15 badass archetype pointing at freed (then reused) memory.
            try:
                found = unrealsdk.find_object(class_name, cached_path)
            except Exception:
                found = None
            if found is not None:
                return found
            diag.info(f"[Doppelganger] {label}: {cached_path} was purged since it was resolved; resolving again")
    # A miss is never cached. Package content loads on demand, so "not found"
    # means "not loaded yet" at least as often as it means "does not exist";
    # caching that would permanently pin us to the fallback name after one
    # early lookup.
    from .characterslot import ensure_our_packages_loaded

    ensure_our_packages_loaded()
    for path in paths:
        try:
            found = unrealsdk.find_object(class_name, path)
        except Exception:
            found = None
        if found is not None:
            _resolved_paths[label] = (None, path)
            diag.info(f"[Doppelganger] resolved {label}: {path}")
            return found
    # After a save-quit the streaming package is back on disk and ensure_our_packages_loaded()
    # is a once-per-process no-op: the badass archetype came back NONE at cast time while the
    # balance was fetched by _find_object_any's fallback load a moment later, and the spawn that
    # followed crashed the game (2026-09-15). Load the streaming package here, the same fallback.
    try:
        _tl = time.perf_counter()
        dlcbundle.load_package(_OUR_STREAMING_PACKAGE)
        diag.info(f"[Doppelganger] {label}: not resident, fallback load_package took {1000 * (time.perf_counter() - _tl):.0f} ms")
        rooting.after_fallback_load(label)
        for path in paths:
            try:
                found = unrealsdk.find_object(class_name, path)
            except Exception:
                found = None
            if found is not None:
                _resolved_paths[label] = (None, path)
                diag.info(f"[Doppelganger] resolved {label}: {path} (after the fallback load)")
                return found
    except Exception:
        diag.info(f"[Doppelganger] {label}: fallback load_package failed: " + traceback.format_exc().splitlines()[-1])
    if label not in _resolved_paths:
        diag.info(f"[Doppelganger] resolved {label}: NONE of {list(paths)}")
        _resolved_paths[label] = (None, None)
    return None


def _finish_reskin(pawn: UObject, jack: UObject) -> None:
    """
    The BodyClass + re-attach tail of a reskin.

    Split out because the real-anim-tree path returns early from
    _apply_digijack_look, and skipping the re-attach would leave the render
    proxy showing the old mesh; the detach/reattach is what actually makes
    a swap appear (established with the player mesh swap).
    """
    try:
        if jack.BodyClass is not None:
            pawn.BodyClass = jack.BodyClass
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] reskin BodyClass failed:\n{traceback.format_exc()}")
    try:
        pawn.ForceUpdateComponents(False, False)
    except Exception:
        pass
    try:
        pawn.DetachComponent(pawn.Mesh)
        pawn.AttachComponent(pawn.Mesh)
        diag.info(f"[Doppelganger] reskin applied to {pawn}")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] reskin detach/reattach failed:\n{traceback.format_exc()}")


def _digijack_asset(key: str):
    """
    Resolve one entry of DIGIJACK_ASSETS, or None if it is not in BL2 yet.

    Deliberately soft: an asset that has not been imported simply leaves its
    own piece of the reskin alone rather than failing the whole thing, so the
    imports can land one at a time and each takes effect on its own.
    """
    global _logged_asset_report
    # Hits are cached, misses are not; same reasoning as _resolve_first: an
    # asset that is not resident yet would otherwise stay "missing" forever.
    class_name, path = DIGIJACK_ASSETS[key]
    try:
        found = unrealsdk.find_object(class_name, path)   # by path every time: never a wrapper across GCs
    except Exception:
        found = None
    if found is not None:
        _asset_cache[key] = path
    return found


def _report_digijack_assets() -> None:
    """One line per asset saying whether it is present; an import checklist."""
    global _logged_asset_report
    if _logged_asset_report:
        return
    _logged_asset_report = True
    missing = []
    for key in DIGIJACK_ASSETS:
        class_name, path = DIGIJACK_ASSETS[key]
        present = _digijack_asset(key) is not None
        diag.info(f"[Doppelganger] asset {'OK  ' if present else 'MISS'} {key}: {path}")
        if not present:
            missing.append(path)
    if missing:
        diag.info(f"[Doppelganger] {len(missing)} Digi-Jack asset(s) still to import")


def _apply_digijack_look(pawn: UObject | None) -> None:
    """
    Reskin a spawned clone from Deathtrap into Jack, at runtime.

    Same recipe characterslot.py uses on the player pawn, which is already
    confirmed working in-game: SetSkeletalMesh/SetMaterial (the setters, not
    property writes; those don't dirty the render state), then
    ForceUpdateComponents, then a full detach/reattach of the mesh component,
    which is the step that actually made the player's swap appear.

    Every part is individually guarded: this runs at the very end of a spawn
    that is otherwise already working, so a failure here must never cost us a
    clone. Idempotent per pawn via _reskinned_pawns.
    """
    if not APPLY_DIGIJACK_LOOK or pawn is None:
        return
    try:
        if pawn.Mesh is None:
            return
        # Full path, not pawn.Name; bare names are only unique within a level,
        # and clones live in Loader.TheWorld while the native pawn lives in the
        # map's own level, so a collision would silently skip a whole reskin.
        name = pawn._path_name()
    except Exception:
        return
    if name in _reskinned_pawns:
        return
    _reskinned_pawns.add(name)

    try:
        jack = unrealsdk.find_object("WillowPlayerPawn", JACK_PAWN_ARCHETYPE_PATH)
    except Exception:
        jack = None
    if jack is None or jack.Mesh is None or jack.Mesh.SkeletalMesh is None:
        if diag.enabled:
            diag.info(
                f"[Doppelganger] reskin skipped: {JACK_PAWN_ARCHETYPE_PATH} not resolvable"
            )
        return

    _report_digijack_assets()

    # Prefer TPS's real clone body; fall back to whatever the player archetype
    # is wearing, which is the same skeleton under a different name.
    body_mesh = _digijack_asset("body_mesh") or jack.Mesh.SkeletalMesh

    # If the archetype already carries Jack's body (the data-side rebuild of
    # Pawn_DeathTrap), there is nothing for this pass to do; and doing it
    # anyway means a detach/reattach of the body mesh underneath an archetype
    # HeadMesh that is parented to it. Leave a pawn that is born correct alone.
    try:
        if pawn.Mesh.SkeletalMesh is not None and pawn.Mesh.SkeletalMesh == body_mesh:
            if diag.enabled:
                diag.detail("[Doppelganger] archetype already carries Jack's body; reskin skipped")
            return
    except Exception:
        pass
    try:
        pawn.Mesh.SetSkeletalMesh(body_mesh)
        if diag.enabled:
            diag.info(f"[Doppelganger] reskin: SetSkeletalMesh({body_mesh})")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] reskin SetSkeletalMesh failed:\n{traceback.format_exc()}")
        return

    physics_asset = _digijack_asset("physics_asset")
    if physics_asset is not None:
        try:
            pawn.Mesh.PhysicsAsset = physics_asset
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] reskin PhysicsAsset failed:\n{traceback.format_exc()}")

    # Real Digi-Jacks use a much narrower, taller capsule than Deathtrap's
    # (88/30 against 75/40); Jack is a person, Deathtrap is a robot.
    try:
        if pawn.CylinderComponent is not None:
            pawn.CylinderComponent.CollisionHeight = DIGIJACK_COLLISION_HEIGHT
            pawn.CylinderComponent.CollisionRadius = DIGIJACK_COLLISION_RADIUS
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] reskin collision size failed:\n{traceback.format_exc()}")

    # The holo material is the whole "digistructed" look; confirmed from the
    # live dump that it is a MATERIAL, not particles (the only ParticleSystem
    # on a real clone is the wrist-gun muzzle effect).
    material = _digijack_asset("body_material")
    if material is None:
        try:
            material = unrealsdk.find_object("MaterialInstanceConstant", JACK_BODY_MATERIAL_PATH)
        except Exception:
            material = None
    if material is not None:
        try:
            pawn.Mesh.SetMaterial(0, material)
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] reskin SetMaterial failed:\n{traceback.format_exc()}")

    # Jack's skeleton sits at a different origin than Deathtrap's, so the
    # component offset the pawn ships with would bury or float him.
    try:
        pawn.Mesh.Translation = unrealsdk.make_struct("Vector", X=0.0, Y=0.0, Z=DIGIJACK_MESH_TRANSLATION_Z)
        pawn.Mesh.Scale = DIGIJACK_MESH_SCALE
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] reskin translation/scale failed:\n{traceback.format_exc()}")

    # Deathtrap's AnimTree driving Jack's skeleton is what bent the clones
    # double, so the original anim data can't just be left alone. Copy the
    # player archetype's tree if we can, and fall back to clearing the anim
    # data outright; a clean bind pose beats a contorted one.
    # AnimTreeTemplate is only a template: writing the property does NOT
    # re-instance the tree the component is already running, so a pawn that
    # was initialized with Deathtrap's tree kept driving Jack's skeleton with
    # Deathtrap's animation data no matter what the property said; that is
    # what bent the clones double. The only one that ever came out right was
    # the very first, because it was Spawn()'d from a template that had
    # already been reskinned, so it never instanced the wrong tree at all.
    # SetAnimTreeTemplate is the real setter and does re-instance.
    # TPS's own clone anim tree + animset, once imported, is the correct
    # answer and replaces the player-tree stand-in entirely.
    real_tree = _digijack_asset("anim_tree")
    real_animset = _digijack_asset("anim_set")
    if real_tree is not None:
        try:
            if real_animset is not None:
                pawn.Mesh.AnimSets = [real_animset]
            try:
                pawn.Mesh.SetAnimTreeTemplate(real_tree)
            except Exception:
                pawn.Mesh.AnimTreeTemplate = real_tree
            if diag.enabled:
                diag.info(f"[Doppelganger] reskin: real Digi-Jack anim tree {real_tree}")
            _finish_reskin(pawn, jack)
            return
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] real anim tree failed:\n{traceback.format_exc()}")

    copied_anims = False
    if COPY_JACK_ANIMTREE:
        try:
            pawn.Mesh.AnimSets = jack.Mesh.AnimSets
            try:
                pawn.Mesh.SetAnimTreeTemplate(jack.Mesh.AnimTreeTemplate)
                setter = "SetAnimTreeTemplate"
            except Exception:
                pawn.Mesh.AnimTreeTemplate = jack.Mesh.AnimTreeTemplate
                setter = "property assignment (SetAnimTreeTemplate unavailable)"
            copied_anims = True
            if diag.enabled:
                diag.info(
                    f"[Doppelganger] reskin: anim tree via {setter} -> {pawn.Mesh.AnimTreeTemplate}"
                )
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] reskin anim copy failed:\n{traceback.format_exc()}")
    if not copied_anims:
        try:
            pawn.Mesh.AnimSets = []
            pawn.Mesh.AnimTreeTemplate = None
            if diag.enabled:
                diag.info("[Doppelganger] reskin: cleared Deathtrap anim data (bind pose)")
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] reskin anim clear failed:\n{traceback.format_exc()}")

    # BodyClassDefinition.BodyComposition; not the pawn's own Mesh/HeadMesh
    # properties; is what drives real body/head assembly via its
    # CustomSkin/CustomHead attachments (established for the player swap in
    # characterslot.py). Jack's body mesh is headless on its own, which is why
    # the clones have no head; his BodyClass is what knows about the separate
    # head mesh.
    try:
        if jack.BodyClass is not None:
            pawn.BodyClass = jack.BodyClass
            if diag.enabled:
                diag.info(f"[Doppelganger] reskin: BodyClass -> {pawn.BodyClass}")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] reskin BodyClass failed:\n{traceback.format_exc()}")

    try:
        pawn.ForceUpdateComponents(False, False)
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] reskin ForceUpdateComponents failed:\n{traceback.format_exc()}")

    try:
        pawn.DetachComponent(pawn.Mesh)
        pawn.AttachComponent(pawn.Mesh)
        if diag.enabled:
            diag.info(f"[Doppelganger] reskin applied to {pawn}")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] reskin detach/reattach failed:\n{traceback.format_exc()}")


BADASS_PAWN_ARCHETYPE_PATHS = ("GD_Quince_JackClone.Pawn.Pawn_DigiJack_Badass",)
_cached_badass_archetype: UObject | None = None


def _get_pawn_archetype(badass: bool = False) -> UObject | None:
    """
    The permanent Pawn_DeathTrap archetype; see NATIVE_PAWN_ARCHETYPE_PATH.
    Looked up once and kept; unlike the live-pawn references cached elsewhere
    in this file, an archetype is a package object that is never destroyed, so
    it deliberately survives _on_ended's cache reset. `badass` picks TPS's
    Pawn_DigiJack_Badass (Promote the Ranks), falling back to the plain one.
    """
    global _cached_archetype, _archetype_lookup_failed, _cached_badass_archetype
    # Resolved by path on every call (find_object is a hash lookup): the wrappers cached here
    # until 2026-09-15 outlived the objects when the package went unrooted between casts.
    if badass:
        found = _resolve_first("WillowAIPawn", BADASS_PAWN_ARCHETYPE_PATHS, "badass pawn archetype")
        if found is not None:
            return found
    if _archetype_lookup_failed:
        return None
    found = _resolve_first("WillowAIPawn", NATIVE_PAWN_ARCHETYPE_PATHS, "pawn archetype")
    if found is not None and _cached_archetype is not None:
        return found                                   # the one-time report below already ran
    if found is None:
        _archetype_lookup_failed = True
        diag.info(
            "[Doppelganger] no pawn archetype found; respawns will only work while a "
            "live native pawn exists"
        )
        return None
    _cached_archetype = found
    diag.info(
        f"[Doppelganger] cached pawn archetype: {found} "
        f"(CylinderComponent={found.CylinderComponent}, Mesh={found.Mesh}, AIClass={found.AIClass})"
    )
    # Decisive test for whether a data reference pulls an imported asset in:
    # if the archetype's own AnimSets lists Anim_JackClone, the object IS
    # loaded and find_object should see it. If it lists it but find_object
    # still reports MISS, the path or class in DIGIJACK_ASSETS is wrong rather
    # than the loading.
    try:
        diag.info(
            f"[Doppelganger] archetype Mesh.AnimSets = {list(found.Mesh.AnimSets)}, "
            f"AnimTreeTemplate = {found.Mesh.AnimTreeTemplate}"
        )
        # Spawned pawns come back with HeadMesh None. This says whether the
        # ARCHETYPE has it (edit took, Spawn() just doesn't copy it) or not
        # (the .upk edit didn't land); two different fixes.
        try:
            head = found.HeadMesh
            detail = "" if head is None else f" (SkeletalMesh={head.SkeletalMesh}, class={head.Class.Name})"
            diag.info(f"[Doppelganger] archetype HeadMesh = {head}{detail}")
        except Exception as e:  # noqa: BLE001
            diag.info(f"[Doppelganger] archetype HeadMesh unreadable: {e!r}")
        # Is HeadMesh even loadable from disk on this class? A property flagged
        # transient (CPF_Transient = 0x2000) is never deserialized, so a value
        # sitting in the .upk is simply ignored; which would explain a
        # correctly-edited file reading None at runtime twice in a row, with
        # two different components.
        for owner in ("WillowGame.WillowAIPawn", "WillowGame.WillowPawn", "Engine.Pawn", "WillowGame.WillowPlayerPawn"):
            try:
                prop = unrealsdk.find_object("ObjectProperty", f"{owner}:HeadMesh")
            except Exception:
                prop = None
            if prop is None:
                continue
            try:
                flags = int(prop.PropertyFlags)
                diag.info(
                    f"[Doppelganger] {owner}:HeadMesh PropertyFlags=0x{flags:x} "
                    f"transient={bool(flags & 0x2000)} component={bool(flags & 0x800000)}"
                )
            except Exception as e:  # noqa: BLE001
                diag.info(f"[Doppelganger] {owner}:HeadMesh flags unreadable: {e!r}")
            break
        else:
            diag.info("[Doppelganger] no HeadMesh ObjectProperty found on any candidate class")
    except Exception:
        diag.info("[Doppelganger] couldn't read archetype AnimSets")
    return found


def _apply_native_spawn_offset() -> None:
    """
    Write the native pawn's spawn placement live, instead of editing the UPK.

    Behavior_SpawnFromPopulationSystem_8.SpawnLocOffset was written off
    earlier as an engine-only OUTPUT, because reading it back after a cast
    showed a value nobody had set. The read-back is real, but the conclusion
    was wrong: zeroing the field in the UPK visibly moved the native pawn from
    in front of the player to consistently behind them, which only makes sense
    if the field is also an input. So it is read at spawn time and overwritten
    afterwards; writing it fresh on every activation covers that, and does
    it without a manual file swap between tests.

    SUPERSEDED, kept because it is harmless and still worth a data point:
    with an offset written and read back intact, the native pawn still landed
    ~272 units directly behind the player with no lateral component, matching
    neither the value written nor any rotation of it. _reposition_native does
    the real work now.
    """
    behavior = _resolve_first(
        "Behavior_SpawnFromPopulationSystem", SPAWN_BEHAVIOR_PATHS, "native spawn behavior"
    )
    if behavior is None:
        diag.info("[Doppelganger] native spawn behavior not found; leaving placement to the engine")
        return

    # bRelativeSpawnOffset turns out to mean "relative to the context actor's
    # LOCATION", not its rotation: with a fixed offset written, the native pawn
    # landed at a constant position relative to the player but a constant
    # direction in the WORLD, unaffected by which way the player faced. So the
    # rotation has to be applied on this side; write an offset already
    # rotated into world axes using the player's facing at cast time.
    yaw = None
    try:
        if _pc is not None:
            yaw = _pc.Rotation.Yaw if _pc.Rotation is not None else _pc.Pawn.Rotation.Yaw
    except Exception:
        yaw = None
    if yaw is None:
        diag.info("[Doppelganger] no yaw available; skipping native spawn placement")
        return
    (fwd_x, fwd_y), (right_x, right_y) = _forward_right(yaw)
    lateral = SPAWN_OFFSET_RIGHT * NATIVE_SIDE

    try:
        behavior.SpawnLocOffset = unrealsdk.make_struct(
            "Vector",
            X=fwd_x * SPAWN_OFFSET_FORWARD + right_x * lateral,
            Y=fwd_y * SPAWN_OFFSET_FORWARD + right_y * lateral,
            Z=0.0,
        )
        behavior.bRelativeSpawnOffset = True
        behavior.bSpawnOnGround = True
        diag.info(
            f"[Doppelganger] wrote native SpawnLocOffset={behavior.SpawnLocOffset} for yaw={yaw} "
            f"(bRelativeSpawnOffset={behavior.bRelativeSpawnOffset}, bSpawnOnGround={behavior.bSpawnOnGround})"
        )
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] writing SpawnLocOffset failed:\n{traceback.format_exc()}")


def _retire_native(skill: UObject, native: UObject) -> None:
    """
    Remove the native pawn AND free the skill's DeathTrap slot, together.

    DeathtrapActionSkill.OnActionSkillTick ends the entire action skill the
    moment it sees `DeathTrap != none && DeathTrap.IsDead()`. Destroying the
    pawn alone is not enough; the reference survives as pending-kill but
    non-null, so that check still passes and the skill still ends. That single
    line is what made walking out of leash range kill both clones, and what
    made the native pawn's own decay timeout end the skill early.
    RemoveInstanceData is DeathtrapActionSkill's own native API for clearing
    the slot, so the two always happen as a pair.
    """
    # Anything cached OFF this pawn dies with it. _cached_max_health is a plain
    # float and the class/AIClass references are permanent package objects, so
    # those survive; but the mesh component and pool manager are subobjects of
    # the pawn about to be destroyed, and keeping them is how a dangling pointer
    # reaches native code later.
    global _cached_mesh_component, _cached_pool_manager
    _cached_mesh_component = None
    _cached_pool_manager = None

    _cleanup_pawn(native)
    try:
        skill.RemoveInstanceData("DeathTrap")
        diag.info(f"[Doppelganger] retired native pawn; DeathTrap slot now {skill.DeathTrap}")
    except Exception:
        unrealsdk.logging.error(f"[Doppelganger] RemoveInstanceData('DeathTrap') failed:\n{traceback.format_exc()}")


_ending_derez: list[dict] = []     # clones fading out on skill end: {"path", "start"} (real time)
_pending_not_before: dict[str, float] = {}


def _queue_cleanup_all(reason: str) -> None:
    """
    Hand every tracked clone to the deferred queue instead of destroying it now.
    See _pending_cleanup for why this cannot happen inline on skill end.
    Standing clones get TPS's de-rez first (Anim_DigiJack_Derez + the material
    digistructing out) and are destroyed DEREZ_SECONDS later; a clone already
    mid-death keeps its own timer.
    """
    if not _clones:
        return
    diag.info(f"[Doppelganger] queueing {len(_clones)} clone(s) for cleanup: {reason}")
    now = time.monotonic()
    for entry in list(_clones):
        path = entry["path"]
        _pending_cleanup.append(path)
        if entry.get("derez_until") is None:
            pawn = _resolve_pawn(path)
            if pawn is not None:
                _stop_sounds(pawn, "de-rez")
                # the replicated fade tells clients to play the de-summon (see _tend_remote_clones); only deaths and
                # _begin_derez sent it, so a recall's or a timed end's clones just vanished on a client (2026-10-06)
                _replicate_fade(pawn, DEREZ_RAMP_SECONDS, "end de-rez")
                # no de-rez special move here either; see _begin_derez
                if DEREZ_SOUND:
                    _play_sound(pawn, DEREZ_SOUND, "de-rez")
                cfx = USE_TPS_EFFECTS and _apply_coordinated_effect(pawn, DESUMMON_EFFECT, label="de-summon effect")
                _ending_derez.append({"path": path, "start": now, "cfx": cfx})
            _pending_not_before[path] = now + DEREZ_SECONDS
    _clones.clear()


# Save and quit, or travel, while clones are still retiring. Ending the skill early does not
# destroy the clones, it queues them on a DEREZ_SECONDS timer (see _queue_cleanup_all), and
# _ending_derez holds the coordinated effects playing on them; the world can then go away
# underneath all of it, leaving the queues pointing at freed actors.
#
# This is hygiene, not the fix for the recall-then-quit crash it was first written for: the
# minidump put that one in the cooldown refund instead (see the note in the tick prelude), and the
# queues had already drained a second before it. Worth keeping anyway - it closes the window the
# level-change branch of the tick cannot, because a save and quit tears the world down before that
# branch runs.
#
# Nothing is destroyed here on purpose. The pawns and their effects are about to be collected with
# the world, so reaching for them is the crash rather than the cleanup - all we have to do is stop
# holding references and stop the drain from waking up again.
def retire_for_map_change() -> tuple[int, int]:
    """A level transition or fast travel with clones out. BL2 keeps the persistent world and streams
    the maps under it, so the clones are not collected with the old map: they rode the whole load
    with their AI running, the tick took the missing player pawn for photo mode and kept them, and
    the drain then killed them in the new map, where they never went away (the zombie reaper gave up
    on every one; user's session, 2026-09-26). Players reported loads that hung and maps that came
    up without enemies, vendors or ammo crates, mostly with the skill out. So every clone goes
    through the drain's own retirement here, while the old map is still whole, the way the
    population system retires its AI at this point; then nothing of ours points at them.

    The kill alone stopped their AI before the load but left the bodies: in a map the engine clears
    a dead clone within half a second, during a load that cleanup does not run, and the zombie
    reaper gave up on both a second later (2026-09-26, first build of this). So the body is removed
    too, with Behavior_Destroy (the script wrapper around Destroy; Destroy itself is dropped when
    called from Python), which is also how the population system removes its own AI here."""
    paths = [e["path"] for e in _clones] + list(_pending_cleanup) + [d["path"] for d in _ending_derez if d.get("path")]
    seen, retired, removed = set(), 0, 0
    for path in paths:
        if not path or path in seen:
            continue
        seen.add(path)
        pawn = _resolve_pawn(path)
        if pawn is None or not _is_digijack_pawn(pawn):
            continue
        try:
            if bool(pawn.bDeleteMe):
                continue
            _hide_pawn_now(pawn)
            _cleanup_pawn(pawn)
            retired += 1
            pawn.Behavior_Destroy()
            if bool(pawn.bDeleteMe):
                removed += 1
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] map change: retiring {path.split('.')[-1]} failed: "
                                    + traceback.format_exc().splitlines()[-1])
    abandon_clones("map change")
    return retired, removed


def abandon_clones(reason: str) -> int:
    for k in list(_casts):                  # every other Jack's record too (co-op): their clones go with the world
        with _using(k):
            _abandon_loaded(reason)
        _casts.pop(k, None)
    return _abandon_loaded(reason)


def _abandon_loaded(reason: str) -> int:
    n = len(_clones) + len(_pending_cleanup) + len(_ending_derez)
    _clones.clear()
    _pending_cleanup.clear()
    _pending_not_before.clear()
    _ending_derez.clear()
    if n:
        diag.info(f"[Doppelganger] dropped {n} clone reference(s) untouched: {reason}")
    return n


@hook("WillowGame.WillowPlayerController:ReturnToTitleScreen", Type.PRE)
def _on_return_to_title(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    diag.hcrumb("digijack._on_return_to_title")
    try:
        skills.release_all_shield_copies("save and quit")
    except Exception:  # noqa: BLE001
        pass
    abandon_clones("save and quit")


@hook("WillowGame.WillowPlayerController:PreClientTravel", Type.PRE)
def _on_pre_client_travel(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    diag.hcrumb("digijack._on_pre_client_travel")
    try:
        skills.release_all_shield_copies("travel")
    except Exception:  # noqa: BLE001
        pass
    abandon_clones("travel")


# Fast travel and level transitions never call PreClientTravel (none in the 2026-09-26 calls trace):
# the old map is streamed out by CommitMapChange, and PreCommitMapChange is the last point before
# that where the map is still whole. The population system destroys its own AI here; our clones are
# not population actors, so You Have My Shield's copies are ours to remove (see skills._shield_copies).
@hook("Engine.GameInfo:PreCommitMapChange", Type.PRE)
def _on_pre_commit_map_change(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    diag.hcrumb("digijack._on_pre_commit_map_change")
    _clone_controllers.clear()                 # the next world reuses controller paths
    try:
        skills.merger_end_infinite("map change")         # TPS lost them at a zone transition; BL2 keeps the pawn
    except Exception:  # noqa: BLE001
        unrealsdk.logging.error("[Doppelganger] Merger at map change: " + traceback.format_exc().splitlines()[-1])
    try:
        skills.release_all_shield_copies("map change")
    except Exception:  # noqa: BLE001
        unrealsdk.logging.error("[Doppelganger] shield copies at map change: " + traceback.format_exc().splitlines()[-1])
    for k in list(_casts):                  # every other Jack's Digi-Jacks retire with the old map too (co-op)
        with _using(k):
            if _clones:
                n, removed = retire_for_map_change()
                unrealsdk.logging.info(f"[Doppelganger] map change: {k.split('.')[-1]}'s {n} clone(s) retired, {removed} removed")
        _casts.pop(k, None)
    if _clones or _pending_cleanup or _ending_derez:
        n, removed = retire_for_map_change()
        unrealsdk.logging.info(f"[Doppelganger] map change: {n} clone(s) retired before the old map went, {removed} removed")


def _drain_pending_cleanup() -> None:
    """Destroy anything queued, from our own tick rather than the engine's."""
    if not _pending_cleanup:
        return
    # One pawn per tick. Destroying two actors in the same frame is what every
    # crash so far has landed immediately after; staggering costs nothing and
    # removes a whole class of ordering problems inside the engine.
    now = time.monotonic()
    ready = [q for q in _pending_cleanup if _pending_not_before.get(q, 0.0) <= now]
    if not ready:
        return
    pending = [ready[0]]
    _pending_cleanup.remove(ready[0])
    _pending_not_before.pop(ready[0], None)
    _ending_derez[:] = [d for d in _ending_derez if d["path"] != ready[0]]
    drained_last = not _pending_cleanup
    for path in pending:
        pawn = _resolve_pawn(path)
        if pawn is not None and not _is_digijack_pawn(pawn):
            diag.info(f"[Doppelganger] queue: {path} no longer resolves to a clone; left alone")
            continue
        if pawn is None:
            continue
        try:
            _hide_pawn_now(pawn)
            _cleanup_pawn(pawn)
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] deferred cleanup failed:\n{traceback.format_exc()}")

    # Every clone is gone now, so it is finally safe to hand Gaige her AI
    # class values back; see the note in _on_ended for why this cannot
    # happen while any clone is still alive.
    if drained_last and not any_cast_active():
        _restore_shared_data()


def _clear_clone_masters(reason: str) -> None:
    """
    Drop the clones' PlayerMaster BEFORE the engine processes the skill end.
    PlayerMaster (set at spawn so BL2 shows their damage numbers) makes them
    pets in the engine's eyes, and its own skill-end handling then yanks a
    mid-loop Action_AttackLoop out of its state; the "Failed to find
    function PlayLoopAnim" crash came back the moment PlayerMaster was set
    (2026-09-13). PlayerMasterPRI stays for kill credit.
    """
    for entry in list(_clones):
        pawn = _resolve_pawn(entry["path"])
        if pawn is None:
            continue
        try:
            pawn.PlayerMaster = None
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] {reason}: clearing PlayerMaster failed: " + traceback.format_exc().splitlines()[-1])


def _cleanup_all_clones(reason: str) -> None:
    """Retire every clone we own. Used on skill end and on a fresh activation."""
    if not _clones:
        return
    diag.info(f"[Doppelganger] cleaning up {len(_clones)} tracked clone(s): {reason}")
    for entry in list(_clones):
        pawn = _resolve_pawn(entry["path"])
        if pawn is None:
            continue
        try:
            _cleanup_pawn(pawn)
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] cleanup of {entry} failed:\n{traceback.format_exc()}")
    _clones.clear()


_live_start_next = 0.0
_live_start_value = 0.0
DURATION_DRIVE_INTERVAL = 0.05      # the bar and the end check at 20 Hz (per frame it cost ~0.45 ms: a skill lookup + reads; perf pass 2026-09-15)
_duration_next = 0.0


_last_end_facts: dict = {}      # what the duration clock last computed from, for the end line


def _drive_duration() -> None:
    """
    Run the action-skill duration ourselves and feed the HUD bar.

    The controller reports GetActionSkillDuration() == 40.0, but its
    ActionSkillTime is -1.0 and all three ActionSkillTimers are stopped
    (bIsRunning=False, Delay=0, EventTime=0); nothing native is counting
    anything down, which is one root cause for both the missing bar and the
    skill running forever. SetActionSkillTime is a real function on
    WillowPlayerController (it showed up in the live member dump), so push the
    remaining time into it every frame and deactivate at zero.
    """
    global _duration_expired, _set_action_skill_time_failed, _end_deadline, _start_time_logged, _bar_ended_early, _duration_next
    if _pc is None or _started_time is None:
        return
    _now_mono = time.monotonic()
    if _now_mono < _duration_next:
        return
    _duration_next = _now_mono + DURATION_DRIVE_INTERVAL
    duration = (_skill_duration if _skill_duration is not None else ACTION_SKILL_DURATION_FALLBACK) - SKILL_END_MARGIN
    # Best Foot Forward extends the skill the TPS way: its graph pushes the live
    # Skill's StartTime forward on every kill (Att_DigiJack_StartTime, an
    # ObjectProperty resolver on the action skill's StartTime). Count from that
    # value, so the extension reaches the bar, the de-rez and the engine alike.
    global _last_live_start, _live_start_next, _live_start_value
    start = _started_time
    try:
        # StartTime lives on the runtime Skill object for the action skill's definition
        # (what Att_DigiJack_StartTime's SkillAttributeContextResolver reads), not on
        # the ActionSkill actor; the first attempt read the wrong object.
        # Read four times a second (a skill-manager lookup each, ~0.2 ms): Best Foot Forward's push
        # reaches the bar within a quarter second; the bar itself still moves at 20 Hz.
        if _now_mono >= _live_start_next:
            _live_start_next = _now_mono + 0.25
            _live_start_value = skills.action_skill_start_time(_pc)
        live_start = _live_start_value
        # Only garbage is rejected (unset, or from before this cast). This used to demand
        # |live_start - cast time| < duration, so once Best Foot Forward's pushes added up to more
        # than the skill's own 40 s - easy with Leadership counting every clone death as a kill -
        # the extension was thrown away in one frame, remaining fell to zero and the skill ended
        # with the bar still showing time (players' "stops with duration left", 2026-09-25).
        if live_start > 0.0 and live_start >= _started_time - 1.0:
            start = live_start
        if not _start_time_logged:
            _start_time_logged = True
            _last_live_start = live_start
            diag.info(f"[Doppelganger] skill StartTime={live_start:.2f} vs hook time {_started_time:.2f} (now {_game_now():.2f})")
        elif abs(live_start - _last_live_start) > 0.05:
            diag.info(f"[Doppelganger] Best Foot Forward: StartTime {_last_live_start:.2f} -> {live_start:.2f} (+{live_start - _last_live_start:.2f}s)")
            if live_start > _last_live_start:
                skills.bff_arrow(_pc)          # TPS's kill arrow on Jack
            _last_live_start = live_start
    except Exception:
        if not _start_time_logged:
            _start_time_logged = True
            diag.info("[Doppelganger] skill StartTime unreadable: " + traceback.format_exc().splitlines()[-1])
    remaining = min(duration, max(0.0, duration - (_game_now() - start)))
    _last_end_facts.update(start=start, cast=_started_time, now=_game_now(), duration=duration)

    # SetActionSkillTime turned out to take NO arguments ("takes 0 positional
    # args, but 1 were given"); it is the engine's own recalculate call, not
    # a setter we can feed. ActionSkillTime is a plain float property, so write
    # it directly.
    #
    # UNCONFIRMED that this is what the HUD reads, though; see
    # _on_deferred_skill_time below, which is the likelier route for Deathtrap
    # specifically. Harmless either way.
    # MEASURED, not assumed (doppelbarwatch, Gaige with Deathtrap out): the
    # controller's ActionSkillTime rises linearly 0.0156 -> 0.9887 over the
    # 60s, the HUD movie caches exactly that value, and the skill's
    # GetDeferredActionSkillTime() returns 0.0 the whole time. So the bar reads
    # ActionSkillTime as the FRACTION ELAPSED, 0..1. We had been writing
    # seconds remaining (39.3 -> 0.9), which is off the top of the bar for the
    # entire activation; and the "split-second flash" the user saw was the
    # last second, when the value finally dipped below 1.0.
    if not _set_action_skill_time_failed:
        try:
            # Capped below 1.0: the engine deactivates the skill itself the frame this
            # fraction reaches 1.0, which happened with the clones still alive and
            # mid attack-loop (the PlayLoopAnim crash, 2026-09-13). The skill is
            # deactivated by _finish_deferred_end once the de-rezzed clones are gone.
            _pc.ActionSkillTime = min(0.99, max(0.0, (duration - remaining) / duration)) if duration > 0 else 0.99
        except Exception:
            _set_action_skill_time_failed = True
            unrealsdk.logging.error(
                "[Doppelganger] writing ActionSkillTime failed; the bar stays unavailable, "
                f"but the skill will still be ended on time:\n{traceback.format_exc()}"
            )

    # Decoded from WillowGame.upk's bytecode, not guessed: ActionSkill's
    # EnableActionSkillHUD / TickActionSkillHUD / DisableActionSkillHUD are
    # EMPTY events in the base class ("04 0b 53"; return nothing) and
    # DeathtrapActionSkill does not override them (only Buzzaxe, DualWield,
    # Execute and Lift do). Calling them did nothing, which is why the bar never
    # drew. The real switch is native: WillowHUDGFxMovie.EnableActionSkill(
    # bEnable, Skill), reached through WillowPawn.NotifyHUDOfEnableActionSkill(
    # bEnable, Skill); a script function whose whole body is
    #   PC = PlayerController(Controller); HUD = WillowHUD(PC.myHUD);
    #   HUD.GetHUDMovie().EnableActionSkill(bEnable, Skill)
    # After that the native WillowHUDGFxMovie.UpdateActionSkill() drives the
    # fill on its own from the controller's ActionSkillTime, kept written above.
    if not _duration_expired:
        _seek_bar_clip(duration, remaining)

    global _hud_bar_enabled, _hud_tick_failed
    skill = _action_skill
    if skill is not None and not _hud_bar_enabled and not _hud_tick_failed and _game_now() >= _bar_hidden_until and _cast_is_local():
        _hud_bar_enabled = True
        try:
            pawn = _player_body(_pc)
            # Keyword args only: the .upk export table lists params in reverse
            # declaration order, and positional (True, skill) was rejected with
            # "Unable to cast bool to UObject".
            pawn.NotifyHUDOfEnableActionSkill(Skill=skill, bEnable=True)
            diag.info(f"[Doppelganger] NotifyHUDOfEnableActionSkill(True, {skill}) ok")
        except Exception:
            _hud_tick_failed = True
            unrealsdk.logging.error("[Doppelganger] NotifyHUDOfEnableActionSkill failed: " + traceback.format_exc())

    if remaining <= 0.0 and not _duration_expired:
        # The bar is empty: de-rez now (TPS), then deactivate once the clones are gone.
        # The package gives the engine SKILL_END_MARGIN more seconds before it would end
        # the skill itself with the clones still mid attack-loop (the PlayLoopAnim crash).
        _duration_expired = True
        f_ = _last_end_facts
        diag.detail(
            f"[Doppelganger] bar empty: {duration:.0f}s of skill time; cast at {f_.get('cast', 0):.1f}, counted from "
            f"{f_.get('start', 0):.1f} (Best Foot Forward +{f_.get('start', 0) - f_.get('cast', 0):.1f}s), now "
            f"{f_.get('now', 0):.1f}; de-rezzing the clones, the skill deactivates once they are gone")
        _bar_ended_early = True
        _bar_finish(_action_skill)          # the HUD sees the skill end now; the de-rez runs underneath
        _begin_end(_pc)
        _queue_cleanup_all("skill ending")
        _end_deadline = time.monotonic() + DEREZ_SECONDS + 2.0


# Jack's TPS meter clip (UI_HUD_Qu_JackAAMeter) is a 110-frame timeline that
# drains over frames 1-96 and plays an end flourish on 97-110. BL2's HUD only
# knows how to seek Gaige-style clips, so it parks Jack's on frame 1 (doppelgfx:
# _root.p1.activeAbility.placeholderTexture, _totalframes 110, _currentframe
# 1). Seek it ourselves from the same fraction the controller carries.
BAR_CLIP_PATH = "_root.p1.activeAbility.placeholderTexture"
BAR_DRAIN_FRAMES = 96
BAR_END_FRAME = 97
_bar_clip: UObject | None = None       # GFxObject, valid for one activation
_bar_last_frame: int | None = None
_bar_failed = False


def _bar_reset() -> None:
    global _bar_clip, _bar_last_frame, _bar_failed
    _bar_clip, _bar_last_frame, _bar_failed = None, None, False


def _seek_bar_clip(duration: float, remaining: float) -> None:
    global _bar_clip, _bar_last_frame, _bar_failed
    if _bar_failed or _pc is None or duration <= 0 or not _cast_is_local():
        return
    try:
        # Resolve the clip EVERY time: opening the inventory makes the HUD
        # rebuild activeAbility, so a cached GFxObject goes stale and the bar
        # sat at whatever frame the new clip loaded on. Two Scaleform calls
        # at 10 Hz is nothing.
        movie = _pc.myHUD.HUDMovie
        if movie is None:
            return
        clip = movie.GetVariableObject(Path=BAR_CLIP_PATH, Type=unrealsdk.find_class("GFxObject"))
        if clip is None:
            return
        if _bar_clip is None:
            total = clip.GetFloat(Member="_totalframes")
            if total < 100:
                # Gaige's clip (1-frame root) or something else; leave it to the HUD
                _bar_failed = True
                diag.info(f"[Doppelganger] bar clip at {BAR_CLIP_PATH} has {total} frames; not seeking it")
                return
            diag.info(f"[Doppelganger] seeking Jack's bar clip ({total:.0f} frames)")
        _bar_clip = clip
        fraction = max(0.0, min(1.0, (duration - remaining) / duration))
        frame = 1 + int(round(fraction * (BAR_DRAIN_FRAMES - 1)))
        try:
            current = int(clip.GetFloat(Member="_currentframe"))
        except Exception:
            current = None
        if frame != _bar_last_frame or current != frame:
            _bar_last_frame = frame
            clip.GotoAndStopI(frame=frame)
    except Exception:
        _bar_failed = True
        unrealsdk.logging.error("[Doppelganger] bar clip seek failed: " + traceback.format_exc())


# Game-time deadline after which the HUD-off notify is finally sent, so the
# clip's 97-110 end flourish (TPS's subtle end animation) gets to play.
BAR_END_FLOURISH_SECONDS = 0.7
_bar_disable_at: float | None = None
_bar_ended_early = False            # the bar emptied and played out while the clones were still de-rezzing
_bar_disable_skill: UObject | None = None


def _bar_finish(skill: UObject | None) -> None:
    """Skill over: play the clip's end flourish and defer the HUD-off notify."""
    global _bar_clip, _bar_disable_at, _bar_disable_skill
    played = False
    try:
        if _bar_clip is not None and _pc is not None and _cast_is_local():
            movie = _pc.myHUD.HUDMovie
            clip = movie.GetVariableObject(Path=BAR_CLIP_PATH, Type=unrealsdk.find_class("GFxObject"))
            if clip is not None:
                clip.GotoAndPlayI(frame=BAR_END_FRAME)
                played = True
    except Exception:
        pass
    _bar_reset()
    if played:
        _bar_disable_at = _game_now() + BAR_END_FLOURISH_SECONDS
        _bar_disable_skill = skill
    else:
        _bar_disable_at = None
        _bar_disable_skill = None


def _bar_pending_disable() -> None:
    """Called every tick: send the deferred HUD-off notify once the flourish has played."""
    global _bar_disable_at, _bar_disable_skill
    if _bar_disable_at is None:
        return
    if _game_now() < _bar_disable_at:
        return
    skill = _bar_disable_skill
    _bar_disable_at, _bar_disable_skill = None, None
    if _active and not _bar_ended_early:
        return  # a new activation started; it owns the HUD now
    if not _cast_is_local():
        return  # another Jack's cast (co-op): this machine's HUD is not his
    try:
        body = _player_body(_pc)
        if body is not None and skill is not None:
            body.NotifyHUDOfEnableActionSkill(Skill=skill, bEnable=False)
    except Exception:
        unrealsdk.logging.error("[Doppelganger] deferred NotifyHUDOfEnableActionSkill(False) failed: " + traceback.format_exc())


_end_deadline: float | None = None      # set at duration expiry: deactivate once the de-rezzed clones are destroyed
# TPS: holding the action-skill key retracts the Digi-Jacks early; Skill_EndActionSkillEarly ("Retract
# Drones", 3 s) then adds Att_ExpendableAssets_EndEarly_CooldownRefundRate x 0.4 to the cooldown's
# consumption rate, the rate being (remaining seconds x 0.68); 3 x 0.4 x 0.68 = 82% of the unused
# duration comes off the cooldown. Applied here as a lump sum when the cooldown starts.
END_EARLY_REFUND_FRACTION = 0.82
_early_end_refund = 0.0
# TPS deactivates the skill the moment it ends (a recall or the bar running out): the end sound plays, the clones
# de-summon on their own and the cooldown is already running. Ours has to stay active until the clones are gone
# (deactivating with a clone mid attack loop is the PlayLoopAnim crash), and BL2 starts the cooldown only at the
# deactivation, so it sat still for the ~2-4 s the de-rez takes (players, 2026-09-29). So the end sound plays when the
# end begins, and the time between that and the deactivation is added to the cooldown refund: the cooldown ends when
# it would have had it started at the recall.
_end_began_at: float | None = None
_end_sound_played = False


def _begin_end(pc) -> None:
    """The skill's end has begun (recall or empty bar): the moment TPS would have deactivated it."""
    global _end_began_at, _end_sound_played
    _end_began_at = _game_now()
    _start_retire()
    if SKILL_END_SOUND and not _end_sound_played:
        try:
            if pc is not None and pc.Pawn is not None:
                _play_sound(pc.Pawn, SKILL_END_SOUND, "skill end", not_replicated=True)
                _end_sound_played = True
        except Exception:
            pass


# --- Ending the skill at the recall itself --------------------------------------------------------------------------
# The crash that forced the deferral is narrow: BL2's Action_AttackLoop defines PlayLoopAnim only inside its Attack
# state (TPS added a class-level one), and every attack animation is played with a callback NAME the engine calls when
# the animation finishes (PlayAnim(Anim, CallbackName)). Pull the action out of Attack while such a callback is queued
# (the engine's skill-end handling of a pet does, and so does clearing PlayerMaster) and the call finds no function:
# "Failed to find function PlayLoopAnim". So when the end begins, every retiring clone's attack loop is starved: its
# PlayAnim is skipped (reported as played, so the action just waits) and the callback already queued is let fire. Once
# no retiring clone has a callback queued, their PlayerMaster goes and the skill is ended there and then: the cooldown
# starts while the clones are still digistructing out, as in TPS (players, 2026-09-29). If that is not seen within
# RETIRE_SAFE_TIMEOUT (a hook that never fired, a callback that never came), the old path ends it once they are gone.
RETIRE_SAFE_TIMEOUT = 1.5
RECALL_FAST_END = True                    # `doppelskill recallfast on|off`: off = the old end, once the clones are gone
_loop_pending: dict[int, str] = {}        # clone pawn address -> the callback its attack loop is waiting on
_clone_addrs: set[int] = set()            # live clone addresses (refreshed from _clones every tick)
_retiring_addrs: set[int] = set()
_retire_paths: list[str] = []
_retire_started: float | None = None
_fast_end_logged = 0


def _addr(obj) -> int | None:
    try:
        return obj._get_address() if obj is not None else None
    except Exception:
        return None


def _action_pawn_addr(action) -> int | None:
    try:
        return _addr(action.MyGearboxPawn)
    except Exception:
        return None


@hook("WillowGame.Action_AttackLoop:PlayAnim", Type.PRE, hook_identifier="doppel_loop_playanim")
def _on_loop_play_anim(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    if not _clone_addrs and not _retiring_addrs:
        return None
    a = _action_pawn_addr(obj)
    if a is None:
        return None
    if a in _retiring_addrs:
        _loop_pending.pop(a, None)
        return Block, True              # no animation, no callback: the action waits, harmlessly, to be torn down
    if a in _clone_addrs:
        try:
            _loop_pending[a] = str(args.CallbackName)
        except Exception:
            _loop_pending[a] = "?"
    return None


def _loop_callback_fired(obj: UObject) -> None:
    if not _loop_pending:
        return
    a = _action_pawn_addr(obj)
    if a is not None:
        _loop_pending.pop(a, None)


@hook("WillowGame.Action_AttackLoop:Attack.PlayLoopAnim", Type.PRE, hook_identifier="doppel_loop_cb_loop")
def _on_loop_cb_loop(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _loop_callback_fired(obj)


@hook("WillowGame.Action_AttackLoop:Attack.AnimFinished", Type.PRE, hook_identifier="doppel_loop_cb_finished")
def _on_loop_cb_finished(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _loop_callback_fired(obj)


@hook("WillowGame.Action_AttackLoop:Attack.PlayStopAnim", Type.PRE, hook_identifier="doppel_loop_cb_stop")
def _on_loop_cb_stop(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _loop_callback_fired(obj)


_clone_addr_by_path: dict[str, int] = {}
_clone_addrs_checked = 0.0


def _refresh_clone_addrs() -> None:
    """Every frame: a new clone's address is known from its first frame (its attack loop must be tracked before a
    recall can starve it); the whole set is re-read four times a second, not every frame (one lookup per clone per
    frame, perf pass 2026-09-30)."""
    global _clone_addrs_checked
    now = time.monotonic()
    paths = {entry["path"] for entry in all_clone_entries()}
    full = now - _clone_addrs_checked >= 0.25
    if not full and paths == _clone_addr_by_path.keys():
        return
    if full:
        _clone_addrs_checked = now
        _clone_addr_by_path.clear()
    for path in list(_clone_addr_by_path):
        if path not in paths:
            del _clone_addr_by_path[path]
    for path in paths:
        if path not in _clone_addr_by_path:
            a = _addr(_resolve_pawn(path))
            if a is not None:
                _clone_addr_by_path[path] = a
    live = set(_clone_addr_by_path.values())
    _clone_addrs.clear()
    _clone_addrs.update(live)
    for a in list(_loop_pending):
        if a not in live and a not in _retiring_addrs:
            _loop_pending.pop(a, None)


def _start_retire() -> None:
    """The end begins: every clone about to be queued for de-rez is starved of new attack animations."""
    global _retire_started
    if not _other_casts_live():             # another Jack's retiring clones keep their entries (co-op)
        _retiring_addrs.clear()
    _retire_paths.clear()
    if not RECALL_FAST_END:
        return
    for entry in _clones:
        pawn = _resolve_pawn(entry["path"])
        a = _addr(pawn)
        if a is not None:
            _retiring_addrs.add(a)
            _retire_paths.append(entry["path"])
    _retire_started = time.monotonic()


def _retire_tick() -> None:
    """End the skill as soon as no retiring clone has an attack callback queued."""
    global _retire_started, _end_deadline, _fast_end_logged
    if _retire_started is None:
        return
    if not _active:
        _retire_started = None
        return
    waiting = []
    alive = []
    for path in _retire_paths:
        pawn = _resolve_pawn(path)
        a = _addr(pawn)
        if a is None:
            continue
        alive.append((path, pawn))
        if a in _loop_pending:
            waiting.append(_loop_pending[a])
    elapsed = time.monotonic() - _retire_started
    if waiting:
        if elapsed > RETIRE_SAFE_TIMEOUT:
            _retire_started = None
            if _fast_end_logged < 6:
                _fast_end_logged += 1
                unrealsdk.logging.info(f"[Doppelganger] recall: {len(waiting)} clone(s) still had an attack callback queued "
                                       f"({', '.join(waiting)}) after {RETIRE_SAFE_TIMEOUT:.1f}s; the skill ends once they are gone")
        return
    _retire_started = None
    for path, pawn in alive:
        try:
            pawn.PlayerMaster = None        # no callback queued: safe now, and the engine's pet teardown leaves them be
        except Exception:
            unrealsdk.logging.error("[Doppelganger] recall: clearing PlayerMaster failed: " + traceback.format_exc().splitlines()[-1])
    # The clones are the action skill's (and the controller's) JackClone instance data, and the skill's end tears
    # down what its instance data points at: on the first recall that ended the skill at once the clones vanished
    # instead of fading (user, 2026-09-29). Nothing addresses them by that name once they are retiring.
    for holder in (_action_skill, _pc):
        if holder is None:
            continue
        for name in ("JackClone", "JackClone2", "JackClone3", "JackClone4"):
            try:
                holder.RemoveInstanceData(name)
            except Exception:
                pass
    if _fast_end_logged < 6:
        _fast_end_logged += 1
        unrealsdk.logging.info(f"[Doppelganger] recall: no attack callback queued on {len(alive)} retiring clone(s) after "
                               f"{elapsed:.2f}s; ending the skill now, the clones keep digistructing out")
    global _retire_watch_until, _retire_watch_next
    if _retire_watches < 2:
        _retire_watch_until = time.monotonic() + 2.0
        _retire_watch_next = 0.0
    _end_deadline = None
    _end_action_skill()


# The first two early ends log what their clones do for two seconds (still there? hidden? health?), so whatever
# takes them away before the fade finishes shows up in an ordinary log.
_retire_watch_until = 0.0
_retire_watch_next = 0.0
_retire_watches = 0


def _retire_watch_tick() -> None:
    global _retire_watch_next, _retire_watch_until, _retire_watches
    if not _retire_watch_until:
        return
    now = time.monotonic()
    if now > _retire_watch_until:
        _retire_watch_until = 0.0
        _retire_watches += 1
        return
    if now < _retire_watch_next:
        return
    _retire_watch_next = now + 0.25
    states = []
    for path in _retire_paths:
        pawn = _resolve_pawn(path)
        if pawn is None:
            states.append(f"{path.split('.')[-1]}: gone")
            continue
        try:
            mat_note = "-"
            try:
                m = pawn.Mesh.GetMaterial(0) if pawn.Mesh is not None else None
                if m is not None:
                    r = m.GetScalarParameterValue(ParameterName="p_DigiStructEnable", OutValue=0.0)
                    val = r[1] if isinstance(r, tuple) and len(r) > 1 else r
                    mat_note = f"{m.Name} DigiStructEnable {float(val):.2f}"
            except Exception:
                mat_note = "unreadable"
            states.append(f"{pawn.Name}: hidden {bool(pawn.bHidden)}, health {float(pawn.GetHealth()):.0f}, body {mat_note}")
        except Exception:
            states.append(f"{path.split('.')[-1]}: unreadable")
    unrealsdk.logging.info(f"[Doppelganger] recall watch +{2.0 - (_retire_watch_until - now):.2f}s: " + "; ".join(states))


def _credit_end_gap() -> None:
    """At the real deactivation: the seconds since the end began come off the cooldown too."""
    global _end_began_at, _early_end_refund, _refund_rate_value, _refund_last_time
    if _end_began_at is None:
        return
    gap = max(0.0, _game_now() - _end_began_at)
    _end_began_at = None
    if gap <= 0.0:
        return
    _early_end_refund += gap
    global _refund_instant
    _refund_instant += gap                              # time the cooldown should already have run: all of it at once
    _refund_last_time = None
    diag.info(f"[Doppelganger] cooldown: {gap:.1f}s between the end and the deactivation credited back "
              f"({_early_end_refund:.1f}s to refund in all)")


def remaining_duration() -> float:
    """Seconds of the activation left, counted from the live StartTime like the bar."""
    if _pc is None or _started_time is None or not _active:
        return 0.0
    duration = (_skill_duration if _skill_duration is not None else ACTION_SKILL_DURATION_FALLBACK) - SKILL_END_MARGIN
    start = _started_time
    try:
        live_start = skills.action_skill_start_time(_pc)
        # Only garbage is rejected (unset, or from before this cast). This used to demand
        # |live_start - cast time| < duration, so once Best Foot Forward's pushes added up to more
        # than the skill's own 40 s - easy with Leadership counting every clone death as a kill -
        # the extension was thrown away in one frame, remaining fell to zero and the skill ended
        # with the bar still showing time (players' "stops with duration left", 2026-09-25).
        if live_start > 0.0 and live_start >= _started_time - 1.0:
            start = live_start
    except Exception:
        pass
    return max(0.0, duration - (_game_now() - start))


def end_action_skill_early(reason: str) -> bool:
    """The hold-to-retract: de-rez the clones now (what the empty bar does) and remember the unused
    time for the cooldown refund. False when nothing is running or the end is already under way."""
    global _duration_expired, _bar_ended_early, _end_deadline, _early_end_refund, _refund_rate_value, _refund_last_time
    if not _active or _duration_expired or _pc is None:
        return False
    remaining = remaining_duration()
    _refund_reset()
    _early_end_refund = remaining * END_EARLY_REFUND_FRACTION
    _refund_rate_value = _early_end_refund / END_EARLY_REFUND_SECONDS      # seconds of cooldown per second, TPS's 3 s window
    global _refund_window_part, _refund_window_start
    _refund_window_part = _early_end_refund
    _refund_window_start = _game_now()                 # TPS's Retract Drones starts with the recall, not the deactivation
    _refund_last_time = None
    _duration_expired = True
    _bar_ended_early = True
    diag.info(f"[Doppelganger] ending the action skill early ({reason}): {remaining:.1f}s unused -> {_early_end_refund:.1f}s of cooldown to refund")
    try:
        _bar_finish(_action_skill)
    except Exception:
        unrealsdk.logging.error("[Doppelganger] early end: bar finish failed: " + traceback.format_exc())
    recalled = [p for p in (_resolve_pawn(e["path"]) for e in _clones if e.get("death_start") is None and e.get("derez_until") is None
                                and not e.get("no_leadership"))      # Hostile Takeover's: not Leadership's on a recall either
                if p is not None]
    _begin_end(_pc)
    try:
        skills.on_clones_recalled(recalled)      # Leadership hears a recall as Digi-Jack deaths
    except Exception:
        unrealsdk.logging.error("[Doppelganger] recall Leadership failed: " + traceback.format_exc().splitlines()[-1])
    _queue_cleanup_all("skill ended early")
    _end_deadline = time.monotonic() + DEREZ_SECONDS + 2.0
    return True


END_EARLY_REFUND_SECONDS = 3.0           # TPS's Retract Drones lasts 3 s: the refund drains the cooldown fast over that window, then it cools normally
_refund_last_time: float | None = None
# The refund is paid on TPS's clock (a player, 2026-10-03: it started later than TPS's). TPS's Retract Drones boosts the
# cooldown for 3 s from the recall; ours can only touch the cooldown once the skill has deactivated, a moment after
# the recall (an attack callback may still be queued). So what is owed by now is worked out from the recall: the
# window's share by elapsed time, plus the end-to-deactivation gap at once, less what has been paid; the first
# cooldown frame pays what the late start held back.
_refund_window_part = 0.0                # the 82% of the unused time, paid over END_EARLY_REFUND_SECONDS from the recall
_refund_window_start: float | None = None
_refund_instant = 0.0                    # paid on the first cooldown frame
_refund_paid = 0.0


def _refund_reset() -> None:
    global _early_end_refund, _refund_window_part, _refund_window_start, _refund_instant, _refund_paid, _refund_last_time
    _early_end_refund = 0.0
    _refund_window_part = 0.0
    _refund_window_start = None
    _refund_instant = 0.0
    _refund_paid = 0.0
    _refund_last_time = None


def _refund_due(now: float) -> float:
    """Seconds of cooldown owed by `now`, less what has been paid."""
    if _refund_window_start is None:
        share = _refund_window_part
    else:
        share = _refund_window_part * min(1.0, max(0.0, now - _refund_window_start) / END_EARLY_REFUND_SECONDS)
    return max(0.0, share + _refund_instant - _refund_paid)
_refund_direction = 0                    # +1: the pool counts down (subtract), -1: counts up (add); 0: not measured yet


def _apply_cooldown_refund_tick(pc: UObject) -> None:
    """After an early end: once the engine has the cooldown running, drain the refund off the pool
    over END_EARLY_REFUND_SECONDS (TPS boosts the consumption rate for 3 s rather than refunding at
    once). BL2 fills the pool at CAST (StartActiveSkillCooldown fired with the next activation, not
    at the end, 2026-09-15), so the pool is edited here from the tick. The pool's direction is
    measured on the first slice rather than assumed."""
    global _early_end_refund, _refund_last_time, _refund_direction
    # `pc` is the controller the engine is ticking right now, never the module-level _pc that was
    # captured when the skill started: this runs after the skill has ended, which is exactly when
    # a save and quit can free the cached one underneath it. A native read through a dangling
    # UObject is an access violation, not a Python exception, so the try below cannot catch it.
    if _early_end_refund <= 0.0 or _active or pc is None:
        _refund_last_time = None
        return
    try:
        if not pc.IsActionSkillOnCooldown():
            _refund_last_time = None
            return
        pool = pc.SkillCooldownPool.Data
        if pool is None:
            return
        now = _game_now()
        global _refund_paid
        if _refund_last_time is None:
            _refund_last_time = now
            since = (now - _refund_window_start) if _refund_window_start is not None else 0.0
            diag.info(f"[Doppelganger] cooldown refund: {_early_end_refund:.1f}s, the cooldown started {since:.2f}s after the recall "
                      f"(remaining {float(pc.GetSkillCooldownTimeRemaining()):.1f}s, pool {float(pool.GetCurrentValue()):.1f} of {float(pool.GetMaxValue()):.1f})")
        _refund_last_time = now
        slice_ = min(_early_end_refund, _refund_due(now))
        if slice_ <= 0.0:
            return
        current = float(pool.GetCurrentValue())
        before = float(pc.GetSkillCooldownTimeRemaining())
        if _refund_direction == 0:
            pool.SetCurrentValue(Value=max(0.0, current - slice_))
            after = float(pc.GetSkillCooldownTimeRemaining())
            if after > before + 0.01:                    # the pool counts up: refund by adding
                _refund_direction = -1
                pool.SetCurrentValue(Value=min(float(pool.GetMaxValue()), current + slice_))
            else:
                _refund_direction = 1
            diag.info(f"[Doppelganger] cooldown pool counts {'down' if _refund_direction > 0 else 'up'}")
        elif _refund_direction > 0:
            pool.SetCurrentValue(Value=max(0.0, current - slice_))
        else:
            pool.SetCurrentValue(Value=min(float(pool.GetMaxValue()), current + slice_))
        _early_end_refund -= slice_
        _refund_paid += slice_
        if _early_end_refund <= 0.001:
            since = (now - _refund_window_start) if _refund_window_start is not None else 0.0
            _refund_reset()
            diag.info(f"[Doppelganger] cooldown refund done {since:.2f}s after the recall: remaining {float(pc.GetSkillCooldownTimeRemaining()):.1f}s")
    except Exception:
        _refund_reset()
        unrealsdk.logging.error("[Doppelganger] cooldown refund failed: " + traceback.format_exc())


_refund_rate_value = 0.0


def _early_end_refund_rate() -> float:
    return _refund_rate_value


def _forget_retired() -> None:
    """Once the queue is empty the retiring clones are gone: nothing left to starve."""
    if _retiring_addrs and not _pending_cleanup and not _retire_watch_until:
        _retiring_addrs.clear()
        _retire_paths.clear()
        for a in list(_loop_pending):
            if a not in _clone_addrs:
                _loop_pending.pop(a, None)


def _finish_deferred_end() -> None:
    """
    Deactivate the skill only after the clones are gone. Calling
    ServerDeactivateSkill while a clone still runs its attack loop crashed BL2
    ("Failed to find function PlayLoopAnim", 2026-09-13): the engine's own
    skill-end handling of PlayerMaster-owned pawns ends their action mid-loop.
    With the pawns already destroyed there is nothing for it to touch.
    """
    global _end_deadline
    if _end_deadline is None or not _active:
        return
    if _pending_cleanup and time.monotonic() < _end_deadline:
        return
    _end_deadline = None
    diag.info(f"[Doppelganger] clones gone ({len(_pending_cleanup)} still pending); deactivating the action skill")
    _end_action_skill()


def _end_action_skill() -> None:
    """
    Deactivate the running action skill.

    The exact call isn't documented anywhere we have access to; the
    decompiled tick body only shows `MyWillowPC.ServerDeactivateSkill(...)`
    with its arguments elided; so try the plausible shapes and log which one
    lands, the same probe-and-record approach that settled FindSpot's real
    return type. Once one is confirmed the rest can be deleted.
    """
    # Settled by the probe: ServerDeactivateSkill takes a SkillToDeactivate,
    # and it must be a SkillDefinition; passing the running ActionSkill
    # instance was rejected with "Object is not instance of SkillDefinition".
    # The definition is the one the skill tree hands out.
    skill = _action_skill
    definition = None
    if _pc is not None:
        try:
            definition = _pc.PlayerSkillTree.GetActionSkill()
        except Exception:
            definition = None
    if definition is None and skill is not None:
        for attr in ("Definition", "SkillDef", "MySkillDefinition"):
            try:
                definition = getattr(skill, attr)
            except Exception:
                definition = None
            if definition is not None:
                break

    attempts = []
    if _pc is not None and definition is not None:
        attempts.append(
            (f"pc.ServerDeactivateSkill({definition})", lambda: _pc.ServerDeactivateSkill(definition))
        )
    if skill is not None:
        attempts += [
            ("skill.ClientActionSkillWantsToDeactivate()", lambda: skill.ClientActionSkillWantsToDeactivate()),
            ("skill.OnActionSkillWantsToDeactivate()", lambda: skill.OnActionSkillWantsToDeactivate()),
        ]
    for label, call in attempts:
        try:
            call()
        except Exception as e:  # noqa: BLE001; probing unknown signatures
            diag.info(f"[Doppelganger] end skill: {label} rejected ({e!r})")
            continue
        diag.info(f"[Doppelganger] end skill: {label} ACCEPTED")
        return
    unrealsdk.logging.warning(
        "[Doppelganger] end skill: no call shape accepted; leaving the skill running"
    )


@hook("WillowGame.ActionSkill:GetDeferredActionSkillTime", Type.PRE)
def _on_deferred_skill_time(
    obj: UObject,
    args: WrappedStruct,
    ret: None,
    func: BoundFunction,
) -> tuple[type[Block], float] | None:
    diag.hcrumb("digijack._on_deferred_skill_time")
    key = _key_for_skill(obj)
    if key is None:
        return None
    with _using(key):
        return _on_deferred_skill_time_body(obj, args)


def _on_deferred_skill_time_body(obj: UObject, args: WrappedStruct) -> tuple[type[Block], float] | None:
    """
    Report our remaining duration when the HUD asks the skill for it.

    A string scan of BL2's own WillowGame.upk turned up the real duration-bar
    machinery, and none of it was on the objects probed until now:
    GFxActionSkillHasBar, GFxActionSkillBarPath, GFxActionSkillDeferTimeToSkill,
    CachedActionSkillTime, TickActionSkillHUD; all members of
    WillowHUDGFxMovie, the Scaleform HUD movie, which is a different object
    from pc.myHUD. Crucially there is a "defer time to skill" switch, and
    DeathtrapActionSkill really does carry GetDeferredActionSkillTime. So for
    Deathtrap the bar is most likely fed by the SKILL reporting its own
    remaining time; which would also mean the controller's ActionSkillTime
    sitting at -1.0 is completely normal and never was the problem.

    Cheap to test either way: if Deathtrap doesn't use the deferred path this
    hook simply never fires for it.
    """
    # Retired as an override. doppelbarwatch on Gaige shows the native
    # DeathtrapActionSkill returning 0.0 here for the whole activation while
    # her bar works, so feeding it seconds was at best ignored and at worst
    # the thing pushing ActionSkillTime off-scale. Left in place only to log
    # that the engine still asks, once.
    if not _is_cast_skill(obj) or _started_time is None:
        return None
    global _logged_deferred_time
    if not _logged_deferred_time:
        _logged_deferred_time = True
        diag.info("[Doppelganger] GetDeferredActionSkillTime called; leaving the native 0.0")
    return None


@hook("WillowGame.ActionSkill:OnActionSkillTick")
def _on_skill_tick(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    diag.hcrumb("digijack._on_skill_tick")
    key = _key_for_skill(obj)
    if key is None:
        return
    with _using(key):
        _on_skill_tick_body(obj, args)


def _on_skill_tick_body(obj: UObject, args: WrappedStruct) -> None:
    """
    Per-frame guard that runs BEFORE DeathtrapActionSkill's own tick body.

    Two jobs, both of which have to happen at frame rate rather than on this
    file's 0.5s lifecycle tick: unslot a dead native pawn before the native
    code can see it and end the whole skill (see _retire_native), and keep the
    duration bar moving smoothly (see _drive_duration).
    """
    if not _is_cast_skill(obj):
        return
    global _last_frame_delta
    try:
        _last_frame_delta = float(args.DeltaTime)
    except Exception:
        pass
    if _skill_has_deathtrap:
        try:
            native = obj.DeathTrap
        except Exception:
            native = None
        if native is not None and not USE_NATIVE_PAWN:
            # Hide it the same frame it appears. The real retire still happens
            # on the lifecycle tick (never Destroy() inside the engine's own
            # tick stack), but this stops it being visible behind the player
            # for the half-second in between.
            try:
                if not native.bHidden:
                    native.bHidden = True
                    if native.Mesh is not None:
                        native.Mesh.SetHidden(True)
            except Exception:
                pass
        if native is not None:
            try:
                dead = native.IsDead()
            except Exception:
                dead = False
            if dead:
                diag.info(
                    "[Doppelganger] native pawn is dead; unslotting it before the native tick "
                    "can end the skill"
                )
                _retire_native(obj, native)
    _drive_duration()


# A native fault cannot be caught or logged after the fact, so the only way
# to localise one is to leave a trail before it happens: the last breadcrumb
# in the log names the phase we died in. Four log lines per frame while the skill runs:
# off since the performance pass (2026-09-15); flip it back on for the next crash hunt.
LOG_TICK_PHASES = False


def _phase(name: str) -> None:
    if LOG_TICK_PHASES:
        diag.info("[Doppelganger] .. " + name)


LOG_STEPS = False        # per-frame breadcrumbs of the skill tick (a debugging aid; off)


def _step(name: str) -> None:
    # diag.info goes to the buffered SDK log, which a freeze loses; diag.crumb goes to
    # doppel_crumbs.log a line at a time, which it does not. See `doppeldiag crumbs on`.
    diag.crumb(name)
    if LOG_STEPS:
        diag.info("[Doppelganger] . " + name)


def _tick_lifecycle() -> None:
    global _dumped_reference_turret, _dumped_next_tick_physics, _duration_expired
    skill = _action_skill
    if skill is None or _pc is None or _pc.Pawn is None:
        if _DEBUG:
            diag.info(
                f"[Doppelganger] tick skipped: skill={skill}, pc={_pc}, "
                f"pc.Pawn={_pc.Pawn if _pc is not None else 'N/A'}"
            )
        return

    if _DEBUG:
        deathtrap_hp = skill.DeathTrap.GetHealth() if skill.DeathTrap else "N/A"
        diag.info(
            f"[Doppelganger] tick: DeathTrap={skill.DeathTrap} (hp={deathtrap_hp}), "
            f"clones={[(e['side'], e['path']) for e in _clones]}"
        )

    if _DEBUG and not _dumped_reference_turret and skill.DeathTrap is not None:
        _dumped_reference_turret = True
        _dump_reference_turret(skill.DeathTrap)

    # Cache reference values from the native DeathTrap pawn; must happen
    # before we can build our own custom clone from them.
    _phase("cache reference values")
    _tc = time.perf_counter()
    _cache_reference_values_if_needed(skill)
    _lap("cache reference values", _tc)

    # Decay and leash are the same rules for every Digi-Jack, native or ours,
    # so settle whether this tick applies decay before touching any of them.
    global _last_decay_apply_time
    now = _game_now()
    # Charge decay for the GAME time that actually elapsed, not a fixed
    # interval's worth: at high game speed (Commander) several game-seconds
    # pass per real tick, and a fixed 1s charge per application let the
    # clones live 2-4x too long (one respawn cycle instead of four).
    should_decay = _last_decay_apply_time is None or now - _last_decay_apply_time >= HEALTH_DECAY_INTERVAL
    decay_seconds = HEALTH_DECAY_INTERVAL
    if should_decay:
        if _last_decay_apply_time is not None:
            decay_seconds = min(max(now - _last_decay_apply_time, HEALTH_DECAY_INTERVAL), 10.0)
        _last_decay_apply_time = now

    # --- retire the native pawn outright -----------------------------------
    # Everything it needs to be copied has been cached by now (see
    # _cache_reference_values_if_needed, which runs just above), so it has no
    # further use; and leaving it alive means one clone that is placed,
    # animated and assembled differently from the other. See USE_NATIVE_PAWN.
    if not USE_NATIVE_PAWN and skill.DeathTrap is not None and _cached_max_health is not None:
        diag.info("[Doppelganger] retiring the native pawn; running both clones ourselves")
        _tr = time.perf_counter()
        _retire_native(skill, skill.DeathTrap)
        _lap("retire native pawn", _tr)

    # --- the native pawn ---------------------------------------------------
    # Treated as just another Digi-Jack: it decays and leashes exactly like
    # ours do. The one thing that must never happen is leaving it sitting in
    # the DeathTrap slot while dead, so its health is deliberately never
    # written down to 0; once decay WOULD take it there it gets retired
    # instead, slot and all. (A kill by anything else is caught a frame later
    # by _on_skill_tick, which does the same thing.)
    _phase("native upkeep")
    native = skill.DeathTrap
    if native is not None and NATIVE_RETIRE_ON_DECAY:
        try:
            reason = None
            health = native.GetHealth()
            if health <= 0:
                reason = "died"
            elif _distance(_pc.Pawn.Location, native.Location) > LEASH_DISTANCE:
                reason = "leashed"
            elif should_decay:
                new_health = health - native.GetMaxHealth() * HP_DECAY_PERCENT_PER_SEC * decay_seconds
                if new_health <= 0:
                    reason = "decayed"
                else:
                    native.SetHealth(new_health)
            if reason is not None:
                diag.info(f"[Doppelganger] native pawn {reason}; retiring it")
                _retire_native(skill, native)
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] native pawn upkeep failed:\n{traceback.format_exc()}")

    # --- our own clones ----------------------------------------------------
    # Each is leashed against its OWN distance from the player, which is the
    # per-clone leash asked for: walking away from one no longer has any
    # bearing on the other, and neither one leaving ends the skill.
    _phase("clone upkeep")
    _lt = diag.section("digijack.life native+reference", _tc)
    try:
        player_loc = _pc.Pawn.Location        # once per tick, not once per clone
    except Exception:  # noqa: BLE001
        player_loc = None
    for entry in list(_clones):
        pawn = _resolve_pawn(entry["path"])
        if pawn is None:
            # Gone already; the engine got there first. Drop the entry rather
            # than touching it.
            diag.info(f"[Doppelganger] clone no longer exists, dropping: {entry['path']}")
            _clones.remove(entry)
            continue
        try:
            # De-rezzing: hold it alive and still until the body goes (TPS: 1.0s).
            if entry.get("derez_until") is not None:
                if now >= entry["derez_until"]:
                    diag.info(f"[Doppelganger] clone de-rezzed (side={entry['side']}); cleaning up {pawn}")
                    _hide_pawn_now(pawn)      # TPS destroys the actor outright; no lingering body
                    _cleanup_pawn(pawn)
                    _clones.remove(entry)
                else:
                    try:
                        if pawn.GetHealth() <= 0:
                            pawn.SetHealth(1.0)
                    except Exception:
                        pass
                continue
            reason = None
            health = pawn.GetHealth()
            if health <= 0:
                reason = "died"
            elif not entry.get("extra") and player_loc is not None and _distance(player_loc, pawn.Location) > LEASH_DISTANCE:
                reason = "leashed"          # extra clones (spawn_clone_at(extra=True)) are never leashed
            else:
                # Per-clone tick clock: the first 10% tick lands
                # DECAY_START_SECONDS after the spawn (the summon effect's
                # end), then one every HEALTH_DECAY_INTERVAL, so a clone lives
                # exactly TPS's 11.0s (2.0 + 9 x 1.0) whatever phase the shared
                # lifecycle clock is in. The shared should_decay clock put the
                # first tick anywhere in [1, 2)s and ours died at 10s. Several
                # ticks are charged at once if game time jumped (Commander).
                if not entry.get("hp_logged") and now - entry.get("spawned", now) >= 0.5:
                    entry["hp_logged"] = True     # SetMaxHealth does not stick on pool-backed health; the clone skill scales it (v40)
                    diag.info(f"[Doppelganger] clone health settled at {pawn.GetMaxHealth():.0f} (x {entry.get('health_mult', 1.0):.2f} over the engine's level value)")
                    # The pool has settled, so the clone's health is set here: max x Optimism's spawn
                    # fraction (1.0 without it). Always, not only for Optimism: gear given to the clone
                    # at spawn can leave its current health far below its max. An adaptive shield under
                    # You Have My Shield (whose Special02 slot is a max-health modifier) left clones at
                    # about 1 of 29996, so the first decay tick at 2 s "decayed" them (user, 2026-09-25).
                    frac = entry.get("spawn_health_fraction", 1.0)
                    try:
                        max_h = pawn.GetMaxHealth()
                        before = pawn.GetHealth()
                        want = max_h * frac
                        if abs(before - want) > 1.0:
                            pawn.SetHealth(want)
                            health = pawn.GetHealth()
                            if frac < 1.0:
                                diag.info(f"[Doppelganger] Optimism: clone spawned at {frac:.0%} health -> {health:.0f}/{max_h:.0f}")
                            elif before < want * 0.5:
                                global _low_spawn_health_logged
                                _low_spawn_health_logged += 1
                                if _low_spawn_health_logged <= 6:
                                    unrealsdk.logging.info(f"[Doppelganger] clone {pawn.Name} came out at {before:.0f}/{max_h:.0f} "
                                                           f"health (gear on the clone); set to {health:.0f}")
                    except Exception:
                        unrealsdk.logging.error("[Doppelganger] clone spawn health failed: " + traceback.format_exc().splitlines()[-1])
                # Bolster's damage grows with the time alive, a few times a second (the skill's effects update 4x/s)
                if now >= entry.get("next_bolster", 0.0):
                    entry["next_bolster"] = now + 0.25
                    try:
                        skills.bolster_damage_tick(pawn, now - entry.get("spawned", now))
                    except Exception:  # noqa: BLE001
                        pass
                due = entry.setdefault("next_decay", entry.get("spawned", now) + DECAY_START_SECONDS)
                ticks = 0
                while now >= due and ticks < 10:
                    ticks += 1
                    due += HEALTH_DECAY_INTERVAL
                if ticks:
                    entry["next_decay"] = due
                    max_health = pawn.GetMaxHealth()
                    # TPS's tick is 10% of the clone's BASE health, so bonus health buys
                    # ticks: Bolster maxed 13, badass 15, both 18 (user-measured in TPS).
                    tick_amount = max_health * HP_DECAY_PERCENT_PER_SEC / max(1.0, entry.get("health_mult", 1.0))
                    new_health = health - tick_amount * HEALTH_DECAY_INTERVAL * ticks
                    if new_health <= max_health * 0.001:   # ten 10% ticks land on 0 give or take float error
                        reason = "decayed"
                    else:
                        pawn.SetHealth(new_health)
            if reason is not None:
                diag.info(
                    f"[Doppelganger] clone {reason} (side={entry['side']}); death burst on {pawn}"
                )
                _lt = diag.section("digijack.life upkeep", _lt)
                _begin_death(entry, pawn, now)
                _lt = diag.section("digijack.life death", _lt)
        except Exception:
            unrealsdk.logging.error(f"[Doppelganger] clone upkeep failed, dropping it:\n{traceback.format_exc()}")
            if entry in _clones:
                _clones.remove(entry)

    _lt = diag.section("digijack.life upkeep", _lt)
    # --- top back up to MAX_CLONES ----------------------------------------
    # Real Digi-Jacks are replaced whenever one dies, for as long as the skill
    # runs (confirmed in the live TPS dump: clone health snapped straight back
    # to full the instant it hit 0). The old version could only ever refill
    # one slot, and gave up entirely once the native pawn was gone, because it
    # used that live pawn as its spawn template; the archetype fallback in
    # _spawn_clone is what lifts that restriction.
    global _last_spawn_attempt_time
    # extra clones (spawn_clone_at(extra=True)) sit on top of the set: not counted here, not holding a side below
    alive = sum(1 for e in _clones if not e.get("extra")) + (1 if skill.DeathTrap is not None else 0)
    # The RESPAWN_DELAY gate is for replacements after a death; the initial
    # fill should put every clone down at once, so it only applies once the
    # first spawn has happened.
    # One spawn per tick, gated by CLONE_SPAWN_STAGGER during the initial
    # fill and by RESPAWN_DELAY for replacements after a death; TPS staggers
    # its first two clones slightly rather than placing both at once.
    # "Initial fill" means the activation has not yet placed its full set;
    # not "no clones yet". The old test flipped to False the moment clone 1
    # existed, so clone 2 waited out the 2s RESPAWN_DELAY meant for deaths.
    global _initial_spawns
    initial_fill = _initial_spawns < MAX_CLONES
    gap = CLONE_SPAWN_STAGGER if initial_fill else RESPAWN_DELAY
    gate_ok = _last_spawn_attempt_time is None or now - _last_spawn_attempt_time >= gap
    if (
        alive < MAX_CLONES
        and not _duration_expired
        and _started_time is not None
        and now - _started_time >= SECOND_CLONE_SPAWN_DELAY
        and gate_ok
    ):
        alive += 1
        _last_spawn_attempt_time = now
        if initial_fill:
            _initial_spawns += 1
        taken = {round(e["side"], 3) for e in _clones if not e.get("extra")}
        if skill.DeathTrap is not None:
            taken.add(round(NATIVE_SIDE, 3))
        side = next((s for s in CLONE_SIDES if round(s, 3) not in taken), CLONE_SIDES[-1])
        _dumped_next_tick_physics = 0
        # Circuit breaker. If _spawn_clone raises after Spawn() has already
        # succeeded, the pawn exists but is never registered, and this block
        # runs again next tick; that is exactly how one AttributeError put
        # 218 clones in the level. Any exception here ends the activation.
        global _spawn_failures, _spawn_serial
        _spawn_serial += 1
        # Promote the Ranks: the activation's first Digi-Jack is a badass, later ones roll the chance.
        try:
            badass = skills.badass_roll(first=(_spawn_serial == 1))
        except Exception:
            badass = False
            unrealsdk.logging.error("[Doppelganger] badass roll failed: " + traceback.format_exc())
        try:
            new_pawn = _spawn_clone(skill.DeathTrap, side, badass)
        except Exception:
            _spawn_failures += 1
            unrealsdk.logging.error(
                f"[Doppelganger] _spawn_clone raised ({_spawn_failures}); ending the skill rather than "
                "retrying every tick: " + traceback.format_exc()
            )
            _duration_expired = True
            _end_action_skill()
            return
        if new_pawn is not None:
            path = _pawn_path(new_pawn)
            if path is not None:
                _clones.append({"path": path, "side": side, "spawned": now, "cfx": _pending_cfx.pop(path, False), "badass": badass,
                                "health_mult": skills.clone_health_multiplier(badass),
                                "spawn_health_fraction": skills.optimism_spawn_health_fraction()})

    _lt = diag.section("digijack.life spawn", _lt)
    _phase("duration")
    _drive_duration()
    _probe_sound_residency(now)
    diag.section("digijack.life duration", _lt)
