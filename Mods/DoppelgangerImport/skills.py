"""
skills.py -- the imported TPS skill trees, where BL2 needs a hand from Python.

Everything data-driven already runs natively after the v36 package pass:
attribute effects, kill/damage events, the clone side's custom events
(BodyDeath_DigiJack -> CloneDied on Teamwork/Commitment/Accountability/
Collaborate/Optimism/Leadership, the AI's OnKilledPawn -> Jack's Cache), Best
Foot Forward's StartTime push, the grenade-override skills. This module
bridges what TPS did in native code:

  * TPS-only skill events, raised with SkillDefinition.FireCustomEvent (it
    triggers a behavior event by name, Oz* names included):
      menu closed          -> Sponsored By, Money Is Power   (OzOnMenuClosed)
      cash up / cash down  -> Money Is Power                 (OnPickup / OnPaidCashForUse)
      Digi-Jack damaged    -> Accountability                 (OzOnFriendlyDamaged)
      action skill ended   -> Leadership                     (OzOnActionSkillEnd)
  * designer attributes TPS computed natively, written from here:
      Att_CompanyMan_HyperionGearPieces   (Company Man: equipped Hyperion gear)
      Att_EquippedWeaponAmmoFullness      (Taxation of Trade Routes: magazine fullness)
  * Skill_DigiJack_DamageBonuses activated on every clone (its Kill event feeds
    Take Their Freedom), which TPS's action skill did natively
  * Promote the Ranks: first Digi-Jack a badass, later ones roll Att_PromoteTheRanks_BadassChance

Console: `doppelskill grade <leaf>` | `attr <path>` | `set <path> <value>` |
`fire <leaf> <event>` | `active` | `gear`.
"""
import random
import time
import traceback

import unrealsdk
from mods_base import get_pc, hook
from unrealsdk.commands import add_command
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from .characterslot import is_doppelganger

TAG = "[DoppelgangerImport]"

GROUPS = {
    "Hero": "Quince_Doppel_Hero.Skills.",
    "GreaterGood": "Quince_Doppel_GreaterGood.Skills.",
    "FreeEnterprise": "Quince_Doppel_FreeEnterprise.Skills.",
}
SKILLS = {
    "BestFootForward": "Hero", "Bolster": "Hero", "HeroPose": "Hero", "Inspire": "Hero", "JacksCache": "Hero",
    "JustCompensation": "Hero", "LeanOnMe": "Hero", "OnMyMark": "Hero", "Persistence": "Hero", "PromotetheRanks": "Hero",
    "Resolute": "Hero", "TakeTheirFreedom": "Hero", "YouHaveMyShield": "Hero",
    "Accountability": "GreaterGood", "Believe": "GreaterGood", "Collaborate": "GreaterGood", "Commitment": "GreaterGood",
    "Delegation": "GreaterGood", "Diversify": "GreaterGood", "Integrity": "GreaterGood", "Leadership": "GreaterGood",
    "Optimism": "GreaterGood", "Potential": "GreaterGood", "Synergy": "GreaterGood", "Teamwork": "GreaterGood", "Winning": "GreaterGood",
    "AbsoluteAdvantage": "FreeEnterprise", "CompanyMan": "FreeEnterprise", "CompoundInterest": "FreeEnterprise",
    "HighFrequencyTrading": "FreeEnterprise", "Incentives": "FreeEnterprise", "LaserSurplus": "FreeEnterprise",
    "MarginalBenefit": "FreeEnterprise", "Merger": "FreeEnterprise", "MoneyIsPower": "FreeEnterprise",
    "SponsoredBy": "FreeEnterprise", "SupplyAndDemand": "FreeEnterprise", "TaxationofTradeRoutes": "FreeEnterprise",
}
ATT_BADASS_CHANCE = "Quince_Doppel_Hero.Misc.Att_PromoteTheRanks_BadassChance"
ATT_HYPERION_PIECES = "Quince_Doppel_FreeEnterprise.Misc.Att_CompanyMan_HyperionGearPieces"
ATT_AMMO_FULLNESS = "Quince_Doppel_FreeEnterprise.Misc.Att_EquippedWeaponAmmoFullness"
CLONE_DAMAGE_BONUS_SKILL = "GD_Quince_JackClone.Skills.Skill_DigiJack_DamageBonuses"
BADASS_CHANCE_FALLBACK = 0.33

GEAR_REFRESH_SECONDS = 2.0
AMMO_REFRESH_SECONDS = 0.25
DAMAGE_EVENT_MIN_GAP = 0.0         # Accountability: one event per TakeDamage, like TPS (pellets and DoT ticks each count; the graph caps at 50)

_logged: set = set()
_gear_dirty = True
_gear_last = -1
_gear_next_check = 0.0
_ammo_last = -1.0
_ammo_next_check = 0.0
_cash_last: int | None = None
_last_damage_event = 0.0


def _log_once(key: str, message: str) -> None:
    if key not in _logged:
        _logged.add(key)
        unrealsdk.logging.info(f"{TAG} {message}")


def _pc() -> UObject | None:
    try:
        return get_pc()
    except Exception:
        return None


def _ours(pc: UObject | None) -> bool:
    try:
        return pc is not None and is_doppelganger(pc)
    except Exception:
        return False


def skill_path(leaf: str) -> str:
    if "." in leaf:
        return leaf
    group = SKILLS.get(leaf)
    if group is None:
        # helper skills (_Active/_Feedback) share their parent's group
        base = leaf.split("_")[0]
        group = SKILLS.get(base, "Hero")
    return GROUPS[group] + leaf


def skill_def(leaf: str) -> UObject | None:
    try:
        return unrealsdk.find_object("SkillDefinition", skill_path(leaf))
    except Exception:
        _log_once("def:" + leaf, f"skill definition not found: {skill_path(leaf)}")
        return None


def grade(leaf: str, pc: UObject | None = None) -> int:
    """Points the player has in a skill (0 when none / not our character)."""
    pc = pc or _pc()
    d = skill_def(leaf)
    if pc is None or d is None:
        return 0
    try:
        g = pc.GetSkillGrade(Definition=d)
        if isinstance(g, tuple):
            g = g[0]
        return int(g or 0)
    except Exception:
        _log_once("grade:" + leaf, f"GetSkillGrade({leaf}) failed: " + traceback.format_exc().splitlines()[-1])
        return 0


def active_skill(leaf: str, pc: UObject | None = None):
    """The live Skill instance of one of the player's skills (None when it has no points / is not active)."""
    pc = pc or _pc()
    d = skill_def(leaf)
    if pc is None or d is None:
        return None
    try:
        manager = pc.GetSkillManager()
    except Exception:
        return None
    for instigator in (pc, pc.Pawn):
        if instigator is None:
            continue
        try:
            sk = manager.GetActiveSkillForInstigatorByDefinition(SkillInstigator=instigator, Definition=d)
        except Exception:
            sk = None
        if sk is not None:
            return sk
    return None


_fired: dict = {}


BVAR_FLOAT = 3
BVAR_OBJECT = 5     # EBehaviorVariableType (GearboxFramework enum order)


def event_params(*values) -> list:
    """Parameters for ActivateBehaviorEventFromScript, in the order TPS's native raiser declared
    them (the graph's event outputs pick by ConnectionIndex): objects, or floats/ints."""
    out = []
    for v in values:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out.append(unrealsdk.make_struct("BehaviorVariableValue", VariableType=BVAR_FLOAT, FloatValue=float(v), IntValue=int(v)))
        else:
            out.append(unrealsdk.make_struct("BehaviorVariableValue", VariableType=BVAR_OBJECT, ObjectValue=v))
    return out


def fire(leaf: str, event: str, other: UObject | None = None, pc: UObject | None = None, need_grade: bool = True,
         params: list | None = None) -> bool:
    """
    Raise a named behavior event on one of the player's skills (TPS's Oz* names included).
    `params`: event_params(...) in the native raiser's order, for events whose graph reads
    outputs (Accountability's OzOnFriendlyDamaged links SkillInstigator and Enemy).

    Same steps as BL2's Behavior_SkillCustomEvent (decompiled 2026-09-13): find the live
    Skill for the definition, take its behavior consumer handle, and call the static
    BehaviorKernel.ActivateBehaviorEventFromScript(handle, provider, EventName). That node
    locates the controller from ITS context, which for a Digi-Jack is the clone's own mind,
    so the clone-side CloneDied/PetKilledEnemy nodes never reach Jack's skills in BL2 -- this
    fires them on the player's instance instead. SkillDefinition.FireCustomEvent is the
    fallback (it did nothing visible for Sponsored By / Money Is Power in v36).
    """
    pc = pc or _pc()
    if pc is None:
        return False
    sk = active_skill(leaf, pc)
    if sk is None:
        if need_grade:
            return False
    d = skill_def(leaf)
    if d is None:
        return False
    key = f"{leaf}:{event}"
    try:
        if sk is not None:
            handle = sk.GetBehaviorConsumerHandle()
            kernel = unrealsdk.find_class("BehaviorKernel").ClassDefaultObject
            if params:
                kernel.ActivateBehaviorEventFromScript(ConsumerHandle=handle, ProviderDefinition=d.BehaviorProviderDefinition, EventName=event,
                                                       EventOutputToActivate=0, Parameters=params)
            else:
                kernel.ActivateBehaviorEventFromScript(ConsumerHandle=handle, ProviderDefinition=d.BehaviorProviderDefinition, EventName=event, EventOutputToActivate=0)
            n = _fired.get(key, 0) + 1
            _fired[key] = n
            if n <= 3:
                unrealsdk.logging.info(f"{TAG} skill event {event} -> {leaf} (kernel route, #{n})")
            return True
    except Exception:
        _log_once("kernel:" + key, f"kernel event {event} -> {leaf} failed: " + traceback.format_exc().splitlines()[-1])
    try:
        d.FireCustomEvent(EventName=event, InController=pc, OtherParticipant=other)
        _log_once("fire:" + key, f"skill event {event} -> {leaf} via FireCustomEvent (fallback)")
        return True
    except Exception:
        _log_once("fire-fail:" + key, f"FireCustomEvent({leaf}, {event}) failed: " + traceback.format_exc().splitlines()[-1])
        return False


CLONE_BODY_DEATH_BPD = "GD_Quince_JackClone.Death.BodyDeath_DigiJack.BehaviorProviderDefinition_6"
CLONE_AI_BPD = "GD_Quince_JackClone.AI.AIDef_DigiJack_BaseAndBadass.AIBehaviorProviderDefinition_0"
CHANGE_ENABLE = 1       # EChangeStatus: CHANGE_Disable = 0, CHANGE_Enable = 1 (measured: 0 disabled the sequence)


def _kernel():
    return unrealsdk.find_class("BehaviorKernel").ClassDefaultObject


def fire_on_clone(pawn: UObject, event: str, provider_path: str = CLONE_BODY_DEATH_BPD) -> bool:
    """
    Raise a named behavior event on one of a clone's own graphs (the pawn is the behavior
    consumer of its BodyClass death graph; its mind runs the AI graph). TPS's native action
    skill raised CE_CloneDespawned on the body-death graph when it retired a Digi-Jack:
    that sequence sends CloneDied / CloneGibbed to the master's skills and sets off
    Optimism's explosion.
    """
    try:
        provider = unrealsdk.find_object("BehaviorProviderDefinition", provider_path)
        handle = pawn.GetBehaviorConsumerHandle()
        _kernel().ActivateBehaviorEventFromScript(ConsumerHandle=handle, ProviderDefinition=provider, EventName=event, EventOutputToActivate=0)
        key = "clone:" + event
        n = _fired.get(key, 0) + 1
        _fired[key] = n
        if n <= 3:
            unrealsdk.logging.info(f"{TAG} clone graph event {event} -> {pawn.Name} (#{n})")
        return True
    except Exception:
        _log_once("clonefire:" + event, f"clone graph event {event} failed: " + traceback.format_exc().splitlines()[-1])
        return False


def clone_sequence_states(pawn: UObject) -> str:
    """Enabled state of every sequence of the clone's death and AI graphs (IsBehaviorSequenceEnabled)."""
    out = []
    for provider_path in (CLONE_BODY_DEATH_BPD, CLONE_AI_BPD):
        try:
            provider = unrealsdk.find_object("BehaviorProviderDefinition", provider_path)
            consumer = pawn if provider_path == CLONE_BODY_DEATH_BPD else pawn.Controller
            handle = consumer.GetBehaviorConsumerHandle()
            for seq in provider.BehaviorSequences:
                name = str(seq.BehaviorSequenceName)
                on = _kernel().IsBehaviorSequenceEnabled(ConsumerHandle=handle, ProviderDefinition=provider, BehaviorSequenceName=name)
                out.append(f"{provider_path.split('.')[-2]}/{name}={on}")
        except Exception:
            out.append(f"{provider_path.split('.')[-1]}: ERR " + traceback.format_exc().splitlines()[-1])
    return ", ".join(out)


def enable_clone_sequence(pawn: UObject, name: str, provider_path: str = CLONE_BODY_DEATH_BPD) -> bool:
    try:
        provider = unrealsdk.find_object("BehaviorProviderDefinition", provider_path)
        consumer = pawn if provider_path == CLONE_BODY_DEATH_BPD else pawn.Controller
        _kernel().ChangeBehaviorSequenceActivationStatus(ConsumerHandle=consumer.GetBehaviorConsumerHandle(), ProviderDefinition=provider,
                                                          SequenceName=name, ActivationStatusChanage=CHANGE_ENABLE)
        return True
    except Exception:
        _log_once("seqenable:" + name, f"enabling sequence {name} failed: " + traceback.format_exc().splitlines()[-1])
        return False


def _attr(path: str) -> UObject | None:
    for cls in ("AttributeDefinition", "DesignerAttributeDefinition"):
        try:
            a = unrealsdk.find_object(cls, path)
            if a is not None:
                return a
        except Exception:
            continue
    _log_once("attr:" + path, f"attribute not found: {path}")
    return None


def attr_value(path: str, ctx: UObject | None) -> float | None:
    a = _attr(path)
    if a is None or ctx is None:
        return None
    try:
        r = a.GetValue(ContextSource=ctx)
        if isinstance(r, tuple):
            r = r[0]
        return float(r)
    except Exception:
        _log_once("getvalue:" + path, f"GetValue({path}) failed: " + traceback.format_exc().splitlines()[-1])
        return None


def set_attr(path: str, ctx: UObject | None, value: float) -> bool:
    a = _attr(path)
    if a is None or ctx is None:
        return False
    try:
        a.SetAttributeBaseValue(ContextSource=ctx, BaseValue=float(value), bSuppressNotify=False)
        return True
    except Exception:
        _log_once("setvalue:" + path, f"SetAttributeBaseValue({path}) failed: " + traceback.format_exc().splitlines()[-1])
        return False


# --- skill lifecycle (called from digijack) --------------------------------------------------------------------------
_promote_grade_at_start = 0
_bolster_grade_at_start = 0
_skill_def_cache: UObject | None = None


def on_skill_start(pc: UObject | None) -> None:
    global _gear_dirty, _bolster_grade_at_start, _skill_def_cache, _clone_slot, _clone_deaths_this_cast
    _clone_deaths_this_cast = 0
    _gear_dirty = True
    _bolster_grade_at_start = grade("Bolster", pc)
    _skill_def_cache = None
    _clone_slot = 0


def reset_session() -> None:
    """Level change / save-quit: drop every cached package object."""
    global _skill_def_cache, _cash_last, _gear_last, _ammo_last, _last_weapon_path, _action_skill_keys
    _skill_def_cache = None
    _last_weapon_path = None
    _action_skill_keys = None
    _cash_last = None
    _gear_last = -1
    _ammo_last = -1.0


STACKS_RESET_AT_SKILL_END = ("Quince_Doppel_GreaterGood.Misc.Att_Collaborate_CurrentStacks",)


def on_skill_end(pc: UObject | None) -> None:
    fire("Leadership", "OzOnActionSkillEnd", pc=pc)
    # Collaborate's stacks live in a designer attribute the feedback skill only displays; TPS's
    # native action skill zeroed it at the end, otherwise the next cast shows the old count.
    if pc is not None and pc.Pawn is not None:
        for path in STACKS_RESET_AT_SKILL_END:
            set_attr(path, pc.Pawn, 0.0)
            set_attr(path, pc, 0.0)


BOLSTER_HEALTH_PER_GRADE = 0.06      # Att_Bolster_DigiJackHealthPerLevel
BADASS_HEALTH_BONUS = 0.5            # Att_PromoteTheRanks_BadassHealthBonus (TPS flag resolver; additive with Bolster)
OPTIMISM_HEALTH_PER_DEATH = 0.05     # Att_Optimism_HealthReductionAmount, per stack of Att_Optimism_KillCount
ATT_OPTIMISM_KILLS = "Quince_Doppel_GreaterGood.Misc.Att_Optimism_KillCount"
OPTIMISM_MIN_HEALTH_FRACTION = 0.175 # TPS (user-measured): each wave spawns 10% lower (two deaths), never below 17.5%


_clone_deaths_this_cast = 0


def optimism_kill_count(pc: UObject | None = None) -> int:
    """Digi-Jack deaths this cast. Optimism's own graph keeps Att_Optimism_KillCount too, but its
    SimpleMath caps that at 7 (-35%) while TPS's spawn keeps going down to 11% health, so the
    count is ours (reset at cast)."""
    pc = pc or _pc()
    if pc is None or grade("Optimism", pc) <= 0:
        return 0
    return _clone_deaths_this_cast


def clone_health_multiplier(badass: bool) -> float:
    """Health multiplier a clone gets over the base Digi-Jack; the decay tick is 10% of the base,
    so this is also ticks / 10: Bolster 5/5 -> 1.3, badass -> 1.5, both -> 1.8 (measured in TPS)."""
    return 1.0 + BOLSTER_HEALTH_PER_GRADE * _bolster_grade_at_start + (BADASS_HEALTH_BONUS if badass else 0.0)


def optimism_spawn_health_fraction() -> float:
    """Optimism in TPS (user-measured): the max health stays, the next Digi-Jacks spawn with health
    MISSING -- 5% per death this cast (10% per wave, both die together), never below 17.5%."""
    kills = optimism_kill_count()
    if not kills:
        return 1.0
    frac = max(1.0 - OPTIMISM_HEALTH_PER_DEATH * kills, OPTIMISM_MIN_HEALTH_FRACTION)
    _log_once(f"optimism:hp:{kills}", f"Optimism: {kills} Digi-Jack death(s) this cast -> next clones spawn at {frac:.0%} health")
    return frac


ACTION_SKILL_DEF = "GD_Doppelganger_Skills.Action.Skill_DeathTrap"


def action_skill_start_time(pc: UObject | None) -> float:
    """StartTime of the live Skill instance behind the action skill (Best Foot Forward pushes it forward)."""
    global _skill_def_cache
    if pc is None:
        return 0.0
    if _skill_def_cache is None:
        _skill_def_cache = unrealsdk.find_object("SkillDefinition", ACTION_SKILL_DEF)
    manager = pc.GetSkillManager()
    for instigator in (pc, pc.Pawn):
        if instigator is None:
            continue
        try:
            sk = manager.GetActiveSkillForInstigatorByDefinition(SkillInstigator=instigator, Definition=_skill_def_cache)
        except Exception:
            sk = None
        if sk is not None:
            return float(sk.StartTime)
    return 0.0


def badass_roll(first: bool) -> bool:
    """Promote the Ranks: the first Digi-Jack of an activation is a badass, every later one has a chance."""
    pc = _pc()
    g = grade("PromotetheRanks", pc)      # read live: in TPS speccing in mid-skill makes the next spawns roll
    if g <= 0:
        return False
    if first:
        return True
    chance = attr_value(ATT_BADASS_CHANCE, pc)
    if chance is None or chance <= 0:
        chance = BADASS_CHANCE_FALLBACK
    roll = random.random()
    unrealsdk.logging.info(f"{TAG} Promote the Ranks: chance {chance:.2f}, roll {roll:.2f} -> {'badass' if roll < chance else 'regular'}")
    return roll < chance


_clone_slot = 0
IDT_OBJECT = 4      # EInstanceDataType: Bool, Int, Float, Vector, Object, ...

# Skills the Digi-Jack graphs test with SkillExpressionEvaluator (AI: Diversify, Potential,
# OnMyMark, YouHaveMyShield, Optimism; BodyDeath: Collaborate, Optimism, YouHaveMyShield).
# BL2's evaluator asks the CONTEXT's own controller, so the clone has to have them active itself.
# NOT Collaborate: activating it on a clone's mind runs its OnActivated graph, which
# deactivates/activates its tracked HUD feedback skill on an AI controller and hangs the
# engine inside ActivateSkill (the "freeze on cast", traced with log_all_calls: the last
# calls were Behavior_DeactivateSkill_30 -> WillowMind.Behavior_DeactivateSkill on the
# clone's mind). Its only clone-side use is BodyDeath's CloneDied check, raised from Python.
CLONE_CHECKED_SKILLS = ("Potential", "Optimism", "Diversify", "YouHaveMyShield", "OnMyMark")


def activate_clone_side_skills(pawn: UObject) -> None:
    """
    Before the clone's behavior providers initialise (their OnSpawned / sequence-enabled
    conditionals run then): activate Skill_DigiJack_DamageBonuses plus every clone-checked
    skill the player has points in, with the clone's mind as instigator and the player's grade.
    """
    pc = _pc()
    if pc is None or pawn.Controller is None:
        _log_once("cloneskills:noctrl", "clone-side skills: no controller yet")
        return
    manager = pc.GetSkillManager()
    ctrl = pawn.Controller

    def already(d):
        try:
            return bool(manager.IsSkillActive(SkillInstigator=ctrl, Definition=d))
        except Exception:
            return False

    try:
        d = unrealsdk.find_object("SkillDefinition", CLONE_DAMAGE_BONUS_SKILL)
        if already(d):
            _log_once("dmgbonus:dup", "Skill_DigiJack_DamageBonuses was already active on a fresh clone (not re-activated)")
        else:
            ok = manager.ActivateSkill(Definition=d, SkillInstigator=ctrl)
            _log_once("dmgbonus:ok", f"Skill_DigiJack_DamageBonuses activated on a clone (returned {ok})")
        n = 0
        for sk in manager.ActiveSkills:
            try:
                if sk.Definition is not None and sk.Definition.Name == d.Name and sk.SkillInstigator is not None and sk.SkillInstigator.Pawn is not None and sk.SkillInstigator.Pawn.Name == pawn.Name:
                    n += 1
            except Exception:
                pass
        if n != 1:
            unrealsdk.logging.info(f"{TAG} Skill_DigiJack_DamageBonuses instances on {pawn.Name}: {n}")
    except Exception:
        _log_once("dmgbonus:fail", "ActivateSkill(Skill_DigiJack_DamageBonuses) failed: " + traceback.format_exc().splitlines()[-1])
    done = []
    for leaf in CLONE_CHECKED_SKILLS:
        g = grade(leaf, pc)
        if g <= 0:
            continue
        d = skill_def(leaf)
        if d is None or already(d):
            continue
        try:
            manager.ActivateSkill(Definition=d, SkillInstigator=ctrl, SkillGrade=g)
            done.append(f"{leaf}:{g}")
        except Exception:
            _log_once("cloneskill:" + leaf, f"ActivateSkill({leaf}) on a clone failed: " + traceback.format_exc().splitlines()[-1])
    if done:
        _log_once("cloneskills:" + ",".join(done), f"clone-side skills activated: {done}")


# AI flags the Digi-Jack graphs would set from skill checks on OnBehaviorSequenceEnabled --
# that event's zero-delay links never run on our clones (traced 2026-09-14: Conditional_31's
# +0.3 s link fires, Conditional_29's immediate one does not), so the flags are set here.
FLAG_SHOTGUN = "GD_Quince_JackClone.Flags.HasShotgunSkill"      # Diversify: the wrist lasers become shotgun blasts
CLONE_SKILL_FLAGS = (("Diversify", FLAG_SHOTGUN, True),)


def set_flag(path: str, ctx: UObject, value: bool) -> bool:
    """FlagDefinition.SetValue(ContextSource, Value) -- the flag's own resolver chain maps a pawn to its mind."""
    try:
        flag = unrealsdk.find_object("FlagDefinition", path)
        return bool(flag.SetValue(ContextSource=ctx, Value=bool(value)))
    except Exception:
        _log_once("flag:" + path, f"SetValue({path}) failed: " + traceback.format_exc().splitlines()[-1])
        return False


def apply_clone_flags(pawn: UObject) -> None:
    """After InitializeBehaviorProviders(): the per-skill AI flags (see CLONE_SKILL_FLAGS)."""
    pc = _pc()
    if pc is None:
        return
    for leaf, path, value in CLONE_SKILL_FLAGS:
        if grade(leaf, pc) > 0:
            ok = set_flag(path, pawn, value)
            _log_once(f"cloneflag:{leaf}:{ok}", f"{leaf}: {path.split('.')[-1]}={value} on the clone (returned {ok})")


def on_clone_spawned(pawn: UObject, badass: bool, action_skill: UObject | None = None, side: float = 0.0) -> None:
    """
    What TPS's native action skill did per clone: activate Skill_DigiJack_DamageBonuses on
    it, register it as the JackClone / JackClone2 instance data the skill graphs address
    (Take Their Freedom heals them by that name), and copy the player's shield to it when
    You Have My Shield is skilled (BL2's own DeathtrapActionSkill.TryToShareShields, done
    for our hand-spawned pawns).
    """
    global _clone_slot
    pc = _pc()
    if pc is None:
        return
    name = "JackClone" if side < 0 else "JackClone2"
    for holder, label in ((pc, "controller"), (action_skill, "action skill")):
        if holder is None:
            continue
        try:
            data = unrealsdk.make_struct("InstanceDataUnion", Name=name, Type=IDT_OBJECT, Object=pawn)
            r = holder.SetInstanceData(InstanceData=data, bAllowDuplicateNames=False)
            _log_once(f"instdata:{name}:{label}", f"instance data {name} -> clone on the {label} (returned {r})")
        except Exception:
            _log_once(f"instdata:fail:{label}", f"SetInstanceData({name}) on the {label} failed: " + traceback.format_exc().splitlines()[-1])
    if grade("YouHaveMyShield", pc) > 0:
        share_shield(pc, pawn)
    # Bolster's clone-side total (TPS's native skill wrote it from the skill's holder effect);
    # feeds the clone damage-bonus skill's damage formula. Health is enforced by digijack.
    bolster = BOLSTER_HEALTH_PER_GRADE * _bolster_grade_at_start
    if bolster > 0:
        set_attr("GD_Quince_JackClone.Misc.Att_Bolster_TotalHealthBonus", pawn, bolster)


def share_shield(pc: UObject, pawn: UObject) -> None:
    """You Have My Shield: give the clone a copy of the player's equipped shield (TryToShareShields' recipe)."""
    try:
        player = pc.Pawn
        for item in list(player.EquippedItems):
            if item is None or "Shield" not in str(item.Class.Name):
                continue
            copy = item.CreateClone()
            if copy is None:
                _log_once("shield:none", "You Have My Shield: CreateClone returned None")
                return
            try:
                copy.bDropOnDeath = False
            except Exception:
                pass
            copy.GiveTo(Other=pawn, bReady=True, bPlayPickupSound=False)
            _log_once("shield:ok", f"You Have My Shield: {item.Class.Name} copied to a clone; clone shield now {pawn.GetMaxShieldStrength():.0f}")
            return
        _log_once("shield:noitem", "You Have My Shield: no shield equipped")
    except Exception:
        _log_once("shield:fail", "You Have My Shield failed: " + traceback.format_exc().splitlines()[-1])


CLONE_DIED_LISTENERS = ("Teamwork", "Commitment", "Collaborate", "Optimism", "Leadership")
SEVT_KILLED_ENEMY = 11          # ESkillEventType (BL2): ..., SEVT_ShieldDepletedAfterBeingFull = 10, SEVT_KilledEnemy = 11
CLONE_KILLS_COUNT_AS_PLAYER_KILLS = False    # off until the OnKilledEnemy diag shows whether BL2 already routes pet kills


LEADERSHIP_KILL_LISTENERS = ("BestFootForward", "TakeTheirFreedom", "JacksCache")


TTF_BRIDGE = False
_health_snapshot_due = 0.0


def _snapshot_clone_health(label: str) -> None:
    """Log every live clone's health now and again 0.3 s later (heal sizing)."""
    global _health_snapshot_due
    from . import digijack
    parts = []
    for entry in list(digijack._clones):
        pawn = digijack._resolve_pawn(entry["path"])
        if pawn is not None:
            parts.append(f"{pawn.Name} {pawn.GetHealth():.0f}/{pawn.GetMaxHealth():.0f}")
    pc = _pc()
    if pc is not None and pc.Pawn is not None:
        parts.append(f"player {pc.Pawn.GetHealth():.0f}/{pc.Pawn.GetMaxHealth():.0f}")
    unrealsdk.logging.info(f"{TAG} health {label}: {parts}")
    if label.startswith("before"):
        _health_snapshot_due = time.monotonic() + 0.3


def on_clone_died(pawn: UObject, badass: bool) -> None:
    """A Digi-Jack dies: raise CE_CloneDespawned on ITS body-death graph, what TPS's native action
    skill did when it retired one. That 'Skill' sequence sends CloneDied to Teamwork, Commitment,
    Collaborate, Optimism and Leadership on the master (its SkillCustomEvent nodes resolve the
    player through the clone's PlayerMaster -- traced 2026-09-14), CloneGibbed to Accountability,
    and sets off Optimism's explosion at the clone. The engine's own OnKilledBy never reaches that
    sequence for our clones (they die through SetHealth(0) after the dissolve), so the per-skill
    CloneDied bridge stays only as the fallback.

    Leadership's own graph then fires CE_LeadershipActivate at the kill-event skills through a
    TPS-only node that is stubbed here, so that half of Leadership ("a Digi-Jack death counts as
    a kill") is done directly."""
    global _clone_deaths_this_cast
    _clone_deaths_this_cast += 1
    if not fire_on_clone(pawn, "CE_CloneDespawned"):
        for leaf in CLONE_DIED_LISTENERS:
            fire(leaf, "CloneDied", other=pawn)
    pc = _pc()
    if pc is not None and grade("Leadership", pc) > 0:
        for leaf in LEADERSHIP_KILL_LISTENERS:
            fire(leaf, "CE_LeadershipActivate", other=pawn)
        try:
            pc.GetSkillManager().NotifySkillEvent(EventType=SEVT_KILLED_ENEMY, EventInstigator=pc, EventRecipient=pawn)
            _log_once("leadership:kill", "Leadership: clone death raised as a player kill (kill skills)")
        except Exception:
            _log_once("leadership:fail", "Leadership NotifySkillEvent failed: " + traceback.format_exc().splitlines()[-1])


def on_clone_killed(victim: UObject, clone: UObject) -> None:
    """A Digi-Jack killed an enemy: Jack's kill skills, Best Foot Forward, Jack's Cache and Take
    Their Freedom all count it in TPS. SkillEffectManager.NotifySkillEvent(SEVT_KilledEnemy) with
    the player as instigator is the engine's own kill-skill entry point."""
    pc = _pc()
    if pc is None:
        return
    _snapshot_clone_health("before clone kill")
    if not CLONE_KILLS_COUNT_AS_PLAYER_KILLS:
        # the dedicated clone-kill events only; the generic kill event would reach the same handlers twice
        # Take Their Freedom and Jack's Cache already hear clone kills natively: the clone's own
        # Skill_DigiJack_DamageBonuses (Kill) and its AI (OnKilledPawn) raise them with
        # Behavior_SkillCustomEvent, which does reach the master's skills (measured 2026-09-14:
        # two clone kills with the bridge off still healed the clones). Best Foot Forward has no
        # clone-side sender, so its Kill is raised here.
        if TTF_BRIDGE:
            fire("TakeTheirFreedom", "CE_OnDigiJackKilledEnemy", other=victim)
            fire("JacksCache", "PetKilledEnemy", other=victim)
        fire("BestFootForward", "Kill", other=victim)
        return
    try:
        pc.GetSkillManager().NotifySkillEvent(EventType=SEVT_KILLED_ENEMY, EventInstigator=pc, EventRecipient=victim)
        n = _fired.get("clonekill", 0) + 1
        _fired["clonekill"] = n
        if n <= 3:
            unrealsdk.logging.info(f"{TAG} clone kill -> player kill event ({victim.Name}), #{n}")
    except Exception:
        _log_once("clonekill:fail", "NotifySkillEvent(KilledEnemy) failed: " + traceback.format_exc().splitlines()[-1])


CI_ACTIVE_SKILL = "CompoundInterest_Active"
CI_PROJECTILE = "Projectile_CompoundInterestFX"
CI_BPD = "Quince_Doppel_FreeEnterprise.Skills.CompoundInterest_Active.BehaviorProviderDefinition_0"
# Compound Interest's floating "$ 170" counter is a WillowServerSideProjectile that
# CompoundInterest_Active (a skill hosted ON the marked enemy) spawns from one of its four
# Compounding sequences and destroys from the same sequence (Behavior_Destroy on the saved
# FX_ProjectileN variable). In BL2 neither end works: bAttachToContext leaves the projectile
# loose where the enemy stood (v56 log: attached=None base=None owner=None) and the counters
# were never destroyed -- seven alive after four kills. So the mod keeps its own book: counter
# per (enemy, sequence slot), attached here, destroyed on the slot's own Destroy/payout node
# and on the enemy's death.
_ci_counters: dict[tuple[str, str], str] = {}     # (enemy pawn name, slot) -> counter projectile path
_ci_known: set[str] = set()


def _ci_slot(node: UObject) -> str:
    """The Compounding sequence a node belongs to, by the node's numeric suffix (Compounding1's
    nodes are _76/_103, 2's _73/_97, 3's _72/_96, 4's _71/_95)."""
    n = node.Name.rsplit("_", 1)[-1]
    return {"76": "1", "103": "1", "73": "2", "97": "2", "72": "3", "96": "3", "71": "4", "95": "4"}.get(n, n)


def _ci_node_is_ours(node: UObject) -> bool:
    try:
        return node.Outer._path_name().replace(":", ".") == CI_BPD
    except Exception:
        return False


def _ci_pawn_of(ctx: UObject | None) -> UObject | None:
    """The enemy behind a behavior context (the pawn itself, its controller, or an instance-data
    wrapper carrying an Owner/Pawn)."""
    if ctx is None:
        return None
    for attr in (None, "Pawn", "Owner", "Instigator"):
        o = ctx if attr is None else getattr(ctx, attr, None)
        if o is not None and hasattr(o, "GetMaxHealth") and hasattr(o, "Controller"):
            return o
    return None


def _ci_destroy(path: str, why: str) -> bool:
    """Destroy() is refused on these projectiles (returns False, like on the clones), so hide
    the counter at once and let the engine's own LifeSpan tick delete it. The path stays in
    _ci_known: a refused Destroy leaves the object alive, and forgetting it made the next spawn
    scan re-adopt the corpse's counter as the new one (v56 test: every mark after the first
    booked a stale projectile and hid the real one)."""
    try:
        proj = unrealsdk.find_object("WillowServerSideProjectile", path) if path else None
    except Exception:
        proj = None                                       # already gone
    if proj is None:
        return False
    try:
        ok = proj.Destroy()
        if not ok:
            proj.SetHidden(True)
            proj.LifeSpan = 0.1
        if _fired.get("ci:destroyed", 0) < 6:
            unrealsdk.logging.info(f"{TAG} Compound Interest counter {proj.Name} removed ({why}, Destroy -> {ok})")
        _fired["ci:destroyed"] = _fired.get("ci:destroyed", 0) + 1
        return True
    except Exception:
        _log_once("ci:destroy", "counter destroy failed: " + traceback.format_exc().splitlines()[-1])
        return False


def _ci_prune_known() -> None:
    if len(_ci_known) < 400:
        return
    for path in list(_ci_known):
        try:
            unrealsdk.find_object("WillowServerSideProjectile", path)
        except Exception:
            _ci_known.discard(path)


def _ci_release(pawn_name: str, slot: str | None, why: str) -> int:
    n = 0
    for key in [k for k in _ci_counters if k[0] == pawn_name and (slot is None or k[1] == slot)]:
        path = _ci_counters.pop(key)
        if _ci_destroy(path, why):
            n += 1
    return n


@hook("WillowGame.Behavior_SpawnProjectile:ApplyBehaviorToContext", Type.POST, hook_identifier="doppel_ci_spawn")
def _on_ci_spawn(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """A Compounding sequence just spawned its counter: adopt it, attach it to the enemy."""
    if not _ci_node_is_ours(obj):
        return
    try:
        pawn = _ci_pawn_of(args.ContextObject) or _ci_pawn_of(getattr(args, "SelfObject", None))
        slot = _ci_slot(obj)
        fresh = []
        for proj in unrealsdk.find_all("WillowServerSideProjectile", exact=False):
            d = proj.Definition
            if d is None or d.Name != CI_PROJECTILE or proj.Name.startswith("Default__"):
                continue
            path = proj._path_name()
            if path not in _ci_known:
                _ci_known.add(path)
                fresh.append((path, proj))
        if not fresh:
            _log_once("ci:nospawn", f"Compound Interest spawn node {obj.Name} ran but no new counter appeared (context {args.ContextObject})")
            return
        if pawn is None:
            _log_once("ci:nopawn", f"Compound Interest spawn: no pawn behind context {args.ContextObject} / self {getattr(args, 'SelfObject', None)}")
            return
        _ci_prune_known()
        try:
            dead = pawn.GetHealth() <= 0 or not pawn.IsAliveAndWell()
        except Exception:
            dead = False
        for path, proj in fresh:
            if dead:                                          # the killing shot re-marks the corpse
                _ci_destroy(path, "marked a dead enemy")
                continue
            old = _ci_counters.pop((pawn.Name, slot), None)
            if old:
                _ci_destroy(old, "slot reused")
            _ci_counters[(pawn.Name, slot)] = path
            try:
                proj.Physics = 0                              # PHYS_None: ride the base
                proj.SetBase(NewBase=pawn)
            except Exception:
                _log_once("ci:attach", "counter attach failed: " + traceback.format_exc().splitlines()[-1])
        if dead:
            return
        if _fired.get("ci:spawn", 0) < 4:
            unrealsdk.logging.info(f"{TAG} Compound Interest counter {fresh[-1][1].Name} on {pawn.Name} slot {slot} (attached, base {fresh[-1][1].Base})")
        _fired["ci:spawn"] = _fired.get("ci:spawn", 0) + 1
    except Exception:
        _log_once("ci:spawnhook", "Compound Interest spawn hook failed: " + traceback.format_exc().splitlines()[-1])


@hook("GearboxFramework.Behavior_Destroy:ApplyBehaviorToContext", Type.PRE, hook_identifier="doppel_ci_destroy")
def _on_ci_destroy(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """The sequence's own Destroy of its counter (its FX_ProjectileN variable is empty in BL2)."""
    if not _ci_node_is_ours(obj):
        return
    try:
        slot = _ci_slot(obj)
        pawn = _ci_pawn_of(getattr(args, "SelfObject", None)) or _ci_pawn_of(args.ContextObject)
        if _fired.get("ci:destroynode", 0) < 4:
            unrealsdk.logging.info(f"{TAG} Compound Interest Destroy node {obj.Name}: context {args.ContextObject}, self {getattr(args, 'SelfObject', None)}, pawn {pawn.Name if pawn is not None else None}")
        _fired["ci:destroynode"] = _fired.get("ci:destroynode", 0) + 1
        if pawn is not None:
            _ci_release(pawn.Name, slot, f"sequence {slot} ended")
        else:
            for key in [k for k in _ci_counters if k[1] == slot]:
                _ci_destroy(_ci_counters.pop(key), f"sequence {slot} ended (no pawn)")
    except Exception:
        _log_once("ci:destroyhook", "Compound Interest destroy hook failed: " + traceback.format_exc().splitlines()[-1])


def on_enemy_died(pawn: UObject) -> None:
    """The counter must not outlive the enemy: deactivate the enemy-hosted skill (its own
    cleanup chain) and drop every counter booked on the pawn."""
    pc = _pc()
    name = pawn.Name
    if pc is not None:
        try:
            for sk in list(pc.GetSkillManager().ActiveSkills):
                d = sk.Definition
                if d is None or d.Name != CI_ACTIVE_SKILL:
                    continue
                inst = sk.SkillInstigator
                host = getattr(inst, "Pawn", None) if inst is not None else None
                if (inst is not None and inst.Name == name) or (host is not None and host.Name == name):
                    sk.Deactivate()
        except Exception:
            _log_once("ci:deactivate", "Compound Interest deactivate on death failed: " + traceback.format_exc().splitlines()[-1])
    n = _ci_release(name, None, "enemy died")
    if n and _fired.get("ci:died", 0) < 6:
        unrealsdk.logging.info(f"{TAG} Compound Interest: {n} counter(s) removed with {name}")
        _fired["ci:died"] = _fired.get("ci:died", 0) + 1


def on_clone_damaged(pawn: UObject, damage: float = 0.0, instigator: UObject | None = None) -> None:
    """Accountability: a Digi-Jack taking damage is a friendly taking damage. TPS's native raiser
    was SkillDefinition.OzOnFriendlyDamaged(ConsumerHandle, SkillInstigator, DamageSource,
    DamagedFriendly, Enemy, Damage, Health, MaxHealth); the graph links SkillInstigator (its
    'Inst' variable) and Enemy, so the whole list is passed. Zero-damage hits and hits from the
    player or the other Digi-Jack (Potential's nova) are not enemy damage."""
    global _last_damage_event
    if damage <= 0.0:
        return
    pc = _pc()
    if pc is None:
        return
    enemy = None
    if instigator is not None:
        try:
            enemy = instigator.Pawn if hasattr(instigator, "Pawn") else instigator
        except Exception:
            enemy = None
    try:
        if enemy is not None and (enemy == pc.Pawn or (enemy.AIClass is not None and "DigiJack" in str(enemy.AIClass.Name))):
            return
    except Exception:
        pass
    now = time.monotonic()
    if now - _last_damage_event < DAMAGE_EVENT_MIN_GAP:
        return
    _last_damage_event = now
    try:
        health, max_health = float(pawn.GetHealth()), float(pawn.GetMaxHealth())
    except Exception:
        health, max_health = 0.0, 0.0
    fire("Accountability", "OzOnFriendlyDamaged", other=pawn,
         params=event_params(pc, None, pawn, enemy, float(damage), health, max_health))


# --- designer attributes ------------------------------------------------------------------------------------------------
def _equipped_weapons(pc: UObject) -> list:
    weapons = []
    try:
        inv = pc.GetPawnInventoryManager()
    except Exception:
        return weapons
    if inv is None:
        return weapons
    for slot in (1, 2, 3, 4):
        try:
            w = inv.GetWeaponInSlot(NewWeaponSlot=slot)
        except Exception:
            try:
                w = inv.GetWeaponInSlot(slot)
            except Exception:
                w = None
        if w is not None:
            weapons.append(w)
    return weapons


def _equipped_items(pc: UObject) -> list:
    items = []
    try:
        inv = pc.GetPawnInventoryManager()
        it = inv.ItemChain if inv is not None else None
        guard = 0
        while it is not None and guard < 16:
            items.append(it)
            it = it.Inventory
            guard += 1
    except Exception:
        pass
    return items


def _manufacturer_name(inv_obj: UObject) -> str:
    try:
        m = inv_obj.DefinitionData.ManufacturerDefinition
        return str(m.Name) if m is not None else ""
    except Exception:
        return ""


def hyperion_gear_count(pc: UObject) -> int:
    n = 0
    for obj in _equipped_weapons(pc) + _equipped_items(pc):
        if _manufacturer_name(obj) == "Hyperion":
            n += 1
    return n


def ammo_fullness(pc: UObject) -> float:
    """Average magazine fullness of the equipped weapons (TPS's EquippedWeaponsAverageAmmoFullness)."""
    total, count = 0.0, 0
    for w in _equipped_weapons(pc):
        try:
            clip = float(w.ClipSize)
            if clip > 0:
                total += max(0.0, min(1.0, float(w.ReloadCnt) / clip))
                count += 1
        except Exception:
            continue
    return total / count if count else 1.0


def _refresh_attributes(pc: UObject) -> None:
    global _gear_dirty, _gear_last, _gear_next_check, _ammo_last, _ammo_next_check
    now = time.monotonic()
    pawn = pc.Pawn
    if pawn is None:
        return
    if grade("CompanyMan", pc) > 0 and (_gear_dirty or now >= _gear_next_check):
        _gear_dirty = False
        _gear_next_check = now + GEAR_REFRESH_SECONDS
        n = hyperion_gear_count(pc)
        if n != _gear_last:
            _gear_last = n
            if set_attr(ATT_HYPERION_PIECES, pawn, n):
                unrealsdk.logging.info(f"{TAG} Company Man: {n} Hyperion piece(s) equipped")
    if grade("TaxationofTradeRoutes", pc) > 0 and now >= _ammo_next_check:
        _ammo_next_check = now + AMMO_REFRESH_SECONDS
        f = ammo_fullness(pc)
        if abs(f - _ammo_last) > 0.01:
            _ammo_last = f
            set_attr(ATT_AMMO_FULLNESS, pawn, f)


# --- hooks -----------------------------------------------------------------------------------------------------------------
@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def _on_tick(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    if not _ours(obj):
        return
    global _health_snapshot_due
    if _health_snapshot_due and time.monotonic() >= _health_snapshot_due:
        _health_snapshot_due = 0.0
        _snapshot_clone_health("after")
    try:
        _refresh_attributes(obj)
    except Exception:
        _log_once("tick", "attribute refresh failed: " + traceback.format_exc().splitlines()[-1])
    global _last_weapon_path
    if _last_weapon_path is None:
        try:
            w = obj.Pawn.Weapon if obj.Pawn is not None else None
            if w is not None:
                _last_weapon_path = w._path_name()      # so the first swap after a load already counts
        except Exception:
            pass


@hook("WillowGame.WillowPlayerController:GFxMenuClosed", Type.POST)
def _on_menu_closed(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    global _gear_dirty
    if not _ours(obj):
        return
    _gear_dirty = True
    fire("SponsoredBy", "OzOnMenuClosed", pc=obj)
    fire("MoneyIsPower", "OzOnMenuClosed", pc=obj)


def _cash(pc: UObject) -> int | None:
    try:
        return int(list(pc.PlayerReplicationInfo.CurrencyOnHand)[0])
    except Exception:
        pass
    try:
        return int(pc.PlayerReplicationInfo.GetCurrencyOnHand(0))
    except Exception:
        return None


CURRENCY_CASH = 0       # ECurrency: cash, then Eridium, Seraph crystals, Torgue tokens
_currency_logged = 0


@hook("WillowGame.WillowPlayerController:OnCurrencyChanged", Type.POST)
def _on_currency_changed(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    """Money Is Power: a stack per cash pickup, stacks lost on money spent (TPS's OnPickup /
    OnPaidCashForUse). The engine hands the delta in: OnCurrencyChanged(ChangedCurrency
    {FormOfCurrency, StatName, CurrentAmount, LastKnownAmount}); the replicated
    CurrencyOnHand read before this lagged and reported pickups as spends."""
    global _currency_logged
    if not _ours(obj):
        return
    try:
        c = args.ChangedCurrency
        form, now_amount, last_amount = int(c.FormOfCurrency), int(c.CurrentAmount), int(c.LastKnownAmount)
    except Exception:
        _log_once("cash", "OnCurrencyChanged args unreadable: " + traceback.format_exc().splitlines()[-1])
        return
    if _currency_logged < 6:
        _currency_logged += 1
        unrealsdk.logging.info(f"{TAG} currency {form}: {last_amount} -> {now_amount}")
    if form != CURRENCY_CASH or grade("MoneyIsPower", obj) <= 0:
        return
    # Only spends arrive here (measured: cash pickups never change LastKnownAmount, purchases do);
    # pickups come from the pickup actor itself (_on_picked_up).
    if now_amount < last_amount:
        fire("MoneyIsPower", "OnPaidCashForUse", pc=obj)


_pickups_logged = 0


@hook("WillowGame.WillowPickup:PickedUpBy", Type.PRE)
def _on_picked_up(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    """Money Is Power's stack: a cash pickup taken by our pawn (WillowPickup.PickedUpBy(P), the
    pickup's Inventory is the currency item)."""
    global _pickups_logged
    pc = _pc()
    try:
        if pc is None or not _ours(pc) or args.P != pc.Pawn:
            return
    except Exception:
        return
    path = ""
    try:
        d = obj.GetPickupableInventoryDefinition()     # cash pickups carry no Inventory actor, only the definition
        path = d._path_name() if d is not None else ""
    except Exception:
        d = None
    if not path:
        try:
            inv = obj.GetPickupableInventory()
            path = inv.DefinitionData.ItemDefinition._path_name() if inv is not None else ""
        except Exception:
            pass
    if _pickups_logged < 6:
        _pickups_logged += 1
        extra = {}
        for attr in ("Inventory", "InventoryClass", "PickupParticles", "InventoryRarityLevel", "bCostsToPickUp", "CostsToPickUpAmount", "CostsToPickUpType"):
            try:
                v = getattr(obj, attr)
                extra[attr] = getattr(v, "Name", v) if v is not None else None
            except Exception as e:
                extra[attr] = f"ERR {e}"
        try:
            extra["mesh"] = obj.GetPickupableMeshActor()
        except Exception as e:
            extra["mesh"] = f"ERR {e}"
        unrealsdk.logging.info(f"{TAG} pickup: {obj.Class.Name} def={path!r} {extra}")
    # GD_Currency.A_Item.Currency_Money_Little / _Big (Eridium and crystals are Currency_Eridium_* / Currency_Crystal)
    if "Currency_Money" in path and grade("MoneyIsPower", pc) > 0 and "cash:stat" not in _logged:
        fire("MoneyIsPower", "OnPickup", pc=pc)


@hook("WillowGame.WillowInventoryManager:OnEquipped", Type.POST)
def _on_equipped(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    global _gear_dirty
    _gear_dirty = True


def tree_report(pc: UObject) -> str:
    """What the quick-change station computes for the Respec button, step by step:
    LoadSkillTreeDefinition(SkillTreePath).Root.Children -> PlayerSkillTree.GetBranchState(child)."""
    parts = []
    try:
        tree_path = pc.PlayerClass.SkillTreePath
        parts.append(f"path={tree_path}")
        tree = pc.PlayerSkillTree
        parts.append(f"PlayerSkillTree={tree}")
        loaded = pc.GetWillowGlobals().GetPlayerPawnDataManager().LoadSkillTreeDefinition(SkillTreeDataPath=tree_path, PlayerContext=pc)
        parts.append(f"loaded={loaded}")
        root = loaded.Root if loaded is not None else None
        parts.append(f"root={root}")
        for child in (list(root.Children) if root is not None else []):
            try:
                st = tree.GetBranchState(BranchDef=child)
                if isinstance(st, tuple):
                    st = st[-1]
                parts.append(f"{child.Name}: spent={st.PointsSpentInBranch} max={st.MaxPointsForBranch}")
            except Exception:
                parts.append(f"{child.Name}: GetBranchState failed: " + traceback.format_exc().splitlines()[-1])
        try:
            raw = [f"{s.BranchDefinition.Name if s.BranchDefinition is not None else None}={s.PointsSpentInBranch}" for s in tree.Branches]
        except Exception:
            raw = ["<Branches unreadable: " + traceback.format_exc().splitlines()[-1] + ">"]
        parts.append(f"raw states={raw}")
        parts.append(f"grades: PromotetheRanks={grade('PromotetheRanks', pc)} Bolster={grade('Bolster', pc)} Potential={grade('Potential', pc)}")
        parts.append(f"unspent={pc.PlayerReplicationInfo.GeneralSkillPoints}")
    except Exception:
        parts.append("report failed: " + traceback.format_exc().splitlines()[-1])
    return "; ".join(parts)


SKILL_TREE_DEF = "GD_Doppelganger_Streaming.SkillTree.SkillTree_Doppelganger"


def branch_points(pc: UObject) -> list:
    """[(branch name, spent, max)] from the player's own PlayerSkillTree (its Branches carry the
    branch definitions; the SkillTreeDefinition object itself is garbage-collected once the
    tree is built, which is also why the station's loader finds nothing)."""
    out = []
    tree = pc.PlayerSkillTree
    for b in list(tree.Branches):
        d = b.Definition
        if d is None or int(b.ParentBranchIndex) < 0:      # the root (action-skill) branch has no parent
            continue
        st = tree.GetBranchState(BranchDef=d, OutBranchState=unrealsdk.make_struct("SkillTreeBranchStateData"))
        if isinstance(st, tuple):
            st = st[-1]
        out.append((str(d.BranchName), int(st.PointsSpentInBranch), int(st.MaxPointsForBranch)))
    return out


@hook("WillowGame.CustomizationGFxMovie:CacheSkillBranchDescriptions", Type.POST)
def _on_customization_cache(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    """
    The quick-change station's Respec entry is enabled from bHasSpentSkillPoints, which this
    function computes after WillowPlayerPawnDataManager.LoadSkillTreeDefinition(SkillTreePath)
    -- and that native loader returns None for our tree (logged 2026-09-13), so the station
    saw 0 points spent in every branch. Recompute from the tree object itself.
    """
    try:
        pc = obj.WPCOwner
        if not _ours(pc):
            return
        pts = branch_points(pc)
        spent = any(n > 0 for _, n, _ in pts)
        obj.bHasSpentSkillPoints = spent
        try:
            obj.SkillBranchDescriptions = [f"{name}: {n}/{m}" for name, n, m in pts]
        except Exception:
            pass
        unrealsdk.logging.info(f"{TAG} respec check: engine bHasSpentSkillPoints=False, set {spent}; branches {pts}")
    except Exception:
        _log_once("respec", "respec fix failed: " + traceback.format_exc().splitlines()[-1] + "; " + tree_report(pc))


_kill_logged = 0


@hook("WillowGame.SkillDefinition:OnKilledEnemy", Type.POST)
def _on_skill_killed_enemy(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    """Diagnostic: which kills reach Jack's kill-event skills (does BL2 route Digi-Jack kills here?)."""
    global _kill_logged
    if _kill_logged >= 20:
        return
    try:
        if not str(obj._path_name()).startswith("Quince_Doppel_"):
            return
        _kill_logged += 1
        unrealsdk.logging.info(f"{TAG} kill event reached {obj.Name}: instigator {args.SkillInstigator} enemy {args.Enemy}")
    except Exception:
        pass


_heal_logged = 0


@hook("WillowGame.Behavior_CauseDamage:ApplyBehaviorToContext", Type.PRE)
def _on_cause_damage(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    """Diagnostic: Take Their Freedom's heal nodes (how many fire per kill, on what)."""
    global _heal_logged
    if _heal_logged >= 24:
        return
    try:
        path = obj._path_name()
        if "TakeTheirFreedom" not in path:
            return
        _heal_logged += 1
        tgt = args.ContextObject
        hp = ""
        try:
            hp = f" hp {tgt.GetHealth():.0f}/{tgt.GetMaxHealth():.0f}"
        except Exception:
            pass
        unrealsdk.logging.info(f"{TAG} heal node {path.split('.')[-1]} on {tgt}{hp}")
    except Exception:
        pass


_explode_logged = 0


@hook("WillowGame.Behavior_Explode:ApplyBehaviorToContext", Type.PRE)
def _on_explode(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    """Diagnostic: which explosion definitions the Digi-Jack graphs actually run (the burst on spawn)."""
    global _explode_logged
    if _explode_logged >= 12:
        return
    try:
        me = args.SelfObject
        ai = getattr(me, "AIClass", None)
        if ai is None or "DigiJack" not in str(ai.Name):
            return
        _explode_logged += 1
        d = obj.Definition
        unrealsdk.logging.info(f"{TAG} explode: {d.Name if d is not None else None} on {me.Name} (node {obj.Name}, provider {obj.Outer.Name})")
    except Exception:
        pass


@hook("WillowGame.Behavior_IncrementPlayerStat:ApplyBehaviorToContext", Type.PRE)
def _on_cash_stat(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    """Money Is Power's stack, the reliable way: BL2's cash items (GD_Currency.A_Item.Currency*) run
    OnUsed -> Behavior_IncrementPlayerStat(STAT_PLAYER_DOLLARS_COLLECTED_FROM_CASH_DROPS) when
    picked up; the pickup actor itself has no inventory left by the time PickedUpBy runs."""
    try:
        if "DOLLARS_COLLECTED_FROM_CASH" not in str(obj.StatId):
            return
        pc = _pc()
        if pc is None or not _ours(pc):
            return
        ctx = args.ContextObject
        if ctx is not None and ctx != pc and ctx != pc.Pawn and getattr(ctx, "Controller", None) != pc:
            return
    except Exception:
        return
    _log_once("cash:stat", "cash pickup seen through the currency item's stat node")
    if grade("MoneyIsPower", pc) > 0:
        fire("MoneyIsPower", "OnPickup", pc=pc)


_last_weapon_path: str | None = None
_swaps_logged = 0


@hook("WillowGame.WillowPlayerPawn:WeaponChanged", Type.POST)
def _on_weapon_changed(obj: UObject, args: WrappedStruct, ret: None, func: BoundFunction) -> None:
    """Sponsored By: TPS raised OzOnOldWeaponSwapped(SkillInstigator, OldWeapon) on every swap and the
    skill's graph checks the manufacturer of THAT gun ("the last gun you held"). BL2 only has
    OnWeaponSwapped(NewWeapon), which made the boost follow the gun swapped TO, so the graph
    (v45) listens to the old-weapon event and it is raised here with the previous main weapon."""
    global _last_weapon_path, _swaps_logged
    pc = _pc()
    try:
        if pc is None or not _ours(pc) or obj != pc.Pawn or args.bOffHandWeapon:
            return
        new = args.TheWeapon
        new_path = new._path_name() if new is not None else None
    except Exception:
        return
    old_path = _last_weapon_path
    if new_path is None or new_path == old_path:
        return
    _last_weapon_path = new_path
    if old_path is None:
        return
    old = None
    try:
        old = unrealsdk.find_object("WillowWeapon", old_path)
    except Exception:
        pass
    if _swaps_logged < 8:
        _swaps_logged += 1
        try:
            mf = old.DefinitionData.ManufacturerDefinition.Name if old is not None else None
        except Exception:
            mf = "?"
        unrealsdk.logging.info(f"{TAG} weapon swap: from {old_path.split('.')[-1] if old_path else None} ({mf}) to {new_path.split('.')[-1]}")
    if old is not None and grade("SponsoredBy", pc) > 0:
        fire("SponsoredBy", "OzOnOldWeaponSwapped", pc=pc, params=event_params(pc, old))


JACKS_CACHE_ACTIVE = "Quince_Doppel_Hero.Skills.JacksCache_Active"
_cache_throws_logged = 0


@hook("WillowGame.WillowPlayerController:CanAffordGrenadeCost", Type.PRE)
def _on_can_afford_grenade(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    """Jack's Cache with an empty grenade pouch: TPS's JacksCache_Active also set
    CanThrowGrenadeWithoutAmmo (no such attribute in BL2, sunk on import), so at 0 grenades the
    input never reached the throw-override path the skill listens on. While the cached throw is
    armed, the ammo check says yes; the override skill then does the throw and spends stacks."""
    global _cache_throws_logged
    try:
        if not _ours(obj):
            return None
        sk = active_skill(JACKS_CACHE_ACTIVE, obj)
        if sk is None or int(sk.SkillState) != 1:      # SKILL_Active
            return None
    except Exception:
        return None
    if _cache_throws_logged < 5:
        _cache_throws_logged += 1
        unrealsdk.logging.info(f"{TAG} Jack's Cache armed: grenade cost check bypassed")
    return (Block, True)


INTEGRITY_CONDITIONALS = {
    "Quince_Doppel_GreaterGood.Skills.Integrity.BehaviorProviderDefinition_0.Behavior_Conditional_266",
    "Quince_Doppel_GreaterGood.Skills.Integrity.BehaviorProviderDefinition_0.Behavior_Conditional_267",
}
INTEGRITY_HEALTH_FRACTION = 0.4
INTEGRITY_DAMAGE_PER_LEVEL = 0.08        # Att_Integrity_DamagePerLevel
INTEGRITY_FIRST_HIT_MULT = 4.0           # Att_Integrity_BonusMultiplier (the "not damaged previously" branch)
_integrity_logged = 0
_integrity_pending: dict = {}            # enemy name -> the bonus popup expected after the hit
_in_display = False
_merges_logged = 0


@hook("WillowGame.WillowDamageTypeDefinition:DisplayRecentDamageForPlayer", Type.PRE)
def _on_display_damage(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    """One damage number for an Integrity hit (TPS shows 35, BL2 showed 25 then 10): the graph's
    bonus is a second damage event two frames later, so its popup is a separate record. When the
    conditional has just fired for this enemy, the hit's popup is shown with the bonus folded in
    and the bonus's own popup is swallowed."""
    global _in_display, _merges_logged
    if _in_display or not _integrity_pending:
        return None
    try:
        pc = args.PC
        if pc is None or not _ours(pc):
            return None
        ev = args.DamageEventData
        actor = ev.DamagedActor
        if actor is None:
            return None
        pend = _integrity_pending.get(actor.Name)
        if pend is None:
            return None
        now = time.monotonic()
        if now - pend["t"] > 0.5:
            _integrity_pending.pop(actor.Name, None)
            return None
        amount = float(ev.TotalDamageForDamageType)
        if pend["expected"] is None:
            # the hit itself: show hit + bonus, remember what the bonus popup will say
            bonus = amount * pend["mult"]
            pend["expected"] = bonus
            merged = unrealsdk.make_struct("PlayerRecentDamageEventData", DamagedActor=actor, DamageTypeDefinition=ev.DamageTypeDefinition,
                                           TotalDamageForDamageType=amount + bonus, DamageTime=ev.DamageTime, DamageLocation=ev.DamageLocation,
                                           DamageEventFlags=ev.DamageEventFlags, bDirty=ev.bDirty)
            _in_display = True
            try:
                obj.DisplayRecentDamageForPlayer(PC=pc, DamageEventData=merged)
            finally:
                _in_display = False
            if _merges_logged < 5:
                _merges_logged += 1
                unrealsdk.logging.info(f"{TAG} Integrity: damage number {amount:.1f} shown as {amount + bonus:.1f} (bonus {bonus:.1f} folded in)")
            return Block
        expected = pend["expected"]
        if abs(amount - expected) <= max(1.0, 0.15 * expected):
            _integrity_pending.pop(actor.Name, None)
            return Block                     # the bonus's own popup, already counted
    except Exception:
        _log_once("integrity:merge", "Integrity damage-number merge failed: " + traceback.format_exc().splitlines()[-1])
    return None


@hook("WillowGame.Behavior_Conditional:ApplyBehaviorToContext", Type.PRE)
def _on_integrity_conditional(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    """Integrity's 'enemy below 40% health' test. TPS's HealthStateExpressionEvaluator has
    bUsePercentage/HealthPercentage; BL2's only bDead/bInjured/bHealthy and, given the enemy's
    MIND as context, it says no whatever the flags (traced: bHealthy=True still fired nothing).
    So the conditional is decided here the way its own script does it: measure the enemy's
    health fraction and fire the node's output link 1 (its single condition's id) through the
    kernel when the enemy is low; the script is blocked either way."""
    global _integrity_logged
    try:
        if obj._path_name().replace(":", ".") not in INTEGRITY_CONDITIONALS:      # _path_name writes Outer:Sub.Sub
            return None
        ctx = args.ContextObject
        pawn = getattr(ctx, "Pawn", None) if ctx is not None and not hasattr(ctx, "GetHealth") else ctx
        if pawn is None:
            return None
        hp, mx = float(pawn.GetHealth()), float(pawn.GetMaxHealth())
        low = mx > 0 and hp / mx < INTEGRITY_HEALTH_FRACTION
        if low:
            _kernel().ActivateBehaviorOutputLink(KernelInfo=args.KernelInfo, OutputLinkId=1)
            # for the damage-number merge: bonus = hit x 0.08 x grade (x4 on the first hit, node 266)
            mult = INTEGRITY_DAMAGE_PER_LEVEL * grade("Integrity", _pc()) * (INTEGRITY_FIRST_HIT_MULT if obj.Name.endswith("266") else 1.0)
            _integrity_pending[pawn.Name] = {"t": time.monotonic(), "mult": mult, "expected": None}
    except Exception:
        _log_once("integrity:fail", "Integrity health test failed: " + traceback.format_exc().splitlines()[-1])
        return None
    if (low and _integrity_logged < 26) or _integrity_logged < 6:
        _integrity_logged += 1
        unrealsdk.logging.info(f"{TAG} Integrity health test ({obj.Name[-3:]}) on {pawn.Name}: {hp:.0f}/{mx:.0f} -> "
                               f"{'BELOW 40%: output link fired' if low else 'above 40%'}")
    return Block


# --- Potential: the action skill while in Fight For Your Life -------------------------------------------------------
_action_skill_keys: set | None = None
_ffyl_casts_logged = 0
IE_PRESSED = 0


def _action_skill_key_names(pc: UObject) -> set:
    """The keys bound to StartActionSkill in the player's input config."""
    keys = set()
    try:
        for b in pc.PlayerInput.Bindings:
            cmd = str(b.Command)
            if "StartActionSkill" in cmd and "Stop" not in cmd:
                keys.add(str(b.Name))
    except Exception:
        pass
    return keys or {"F", "XboxTypeS_LeftShoulder"}      # BL2's defaults when the bindings cannot be read


@hook("WillowGame.WillowUIInteraction:InputKey", Type.PRE)
def _on_input_key(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """Potential: 'you can use your Action Skill while in Fight For Your Life'. TPS did that
    natively; BL2's downed input mode never lets the action-skill key reach StartActionSkill (the
    press leaves no trace at all), so the raw key is caught here -- the same hook the SDK's own
    keybinds use, which fires in every pawn state -- and the exec is called directly (confirmed
    working 2026-09-14)."""
    global _action_skill_keys, _ffyl_casts_logged
    try:
        if int(args.Event) != IE_PRESSED:
            return
        pc = _pc()
        if pc is None or pc.Pawn is None or not pc.Pawn.bIsInjured or not _ours(pc):
            return
        if _action_skill_keys is None:
            _action_skill_keys = _action_skill_key_names(pc)
            unrealsdk.logging.info(f"{TAG} action skill key(s): {sorted(_action_skill_keys)}")
        if str(args.Key) not in _action_skill_keys or grade("Potential", pc) <= 0:
            return
        if _ffyl_casts_logged < 6:
            _ffyl_casts_logged += 1
            unrealsdk.logging.info(f"{TAG} Potential: action skill pressed in FFYL -> StartActionSkill()")
        pc.StartActionSkill()
    except Exception:
        _log_once("ffyl:cast", "Potential FFYL cast failed: " + traceback.format_exc().splitlines()[-1])


ALL_HOOKS = (_on_tick, _on_menu_closed, _on_currency_changed, _on_picked_up, _on_cash_stat, _on_equipped, _on_weapon_changed, _on_can_afford_grenade, _on_integrity_conditional, _on_display_damage, _on_input_key, _on_customization_cache, _on_explode, _on_skill_killed_enemy, _on_cause_damage, _on_ci_spawn, _on_ci_destroy)


# --- console -----------------------------------------------------------------------------------------------------------------
def _command(line: str, cmd_len: int) -> None:
    parts = line[cmd_len:].split()
    pc = _pc()
    out = unrealsdk.logging.info
    try:
        if not parts or parts[0] == "help":
            out(f"{TAG} doppelskill grade <leaf> | attr <path> | set <path> <value> | fire <leaf> <event> | active | gear | respec | tree | starttime")
        elif parts[0] == "grade":
            out(f"{TAG} {parts[1]}: grade {grade(parts[1], pc)}")
        elif parts[0] == "attr":
            out(f"{TAG} {parts[1]} = {attr_value(parts[1], pc)} (pc) / {attr_value(parts[1], pc.Pawn)} (pawn)")
        elif parts[0] == "set":
            ok = set_attr(parts[1], pc.Pawn, float(parts[2]))
            out(f"{TAG} set {parts[1]} = {parts[2]} on pawn -> {ok}; reads back {attr_value(parts[1], pc.Pawn)}")
        elif parts[0] == "fire":
            out(f"{TAG} fire {parts[1]} {parts[2]} -> {fire(parts[1], parts[2], pc=pc, need_grade=False)}")
        elif parts[0] == "active":
            manager = pc.GetSkillManager()
            names = []
            for s in manager.ActiveSkills:
                try:
                    names.append(f"{s.Definition.Name}({s.SkillInstigator.Name if s.SkillInstigator is not None else '-'}, grade {s.Grade})")
                except Exception:
                    names.append(str(s))
            out(f"{TAG} active skills: {names}")
        elif parts[0] == "gear":
            out(f"{TAG} Hyperion pieces {hyperion_gear_count(pc)}, ammo fullness {ammo_fullness(pc):.2f}, cash {_cash(pc)}")
        elif parts[0] == "respec":
            # free respec for testing: the station's own path (ServerPurchaseSkillTreeReset) ends here after charging
            r = pc.ResetSkillTree(bIgnoreProficiencies=True, bIsCharacterLoad=False)
            pri = pc.PlayerReplicationInfo
            pri.GeneralSkillPoints = int(pri.GeneralSkillPoints) + int(r or 0)
            out(f"{TAG} ResetSkillTree() -> {r}; unspent now {pri.GeneralSkillPoints}")
        elif parts[0] == "eval":
            # evaluate a clone-side skill check the way the AI graph does: doppelskill eval Potential
            from . import digijack
            d = skill_def(parts[1])
            ev = unrealsdk.find_object("SkillExpressionEvaluator", "GD_Quince_JackClone.AI.AIDef_DigiJack_BaseAndBadass.AIBehaviorProviderDefinition_0.Behavior_Conditional_31.SkillExpressionEvaluator_0")
            saved = ev.Skill
            ev.Skill = d
            results = []
            for entry in list(digijack._clones):
                pawn = digijack._resolve_pawn(entry["path"])
                if pawn is None:
                    continue
                for ctx_name, ctx in (("pawn", pawn), ("mind", pawn.Controller)):
                    try:
                        results.append(f"{ctx_name}={ev.Evaluate(ContextSource=ctx)}")
                    except Exception:
                        results.append(f"{ctx_name}=ERR " + traceback.format_exc().splitlines()[-1])
                break
            results.append(f"pc={ev.Evaluate(ContextSource=pc)}")
            ev.Skill = saved
            out(f"{TAG} SkillExpressionEvaluator({parts[1]}, grade {grade(parts[1], pc)}): {results}")
        elif parts[0] == "cattr":
            # an attribute evaluated on the first live clone (what a clone-context graph variable would read)
            from . import digijack
            for entry in list(digijack._clones):
                pawn = digijack._resolve_pawn(entry["path"])
                if pawn is not None:
                    out(f"{TAG} {parts[1]} on clone {pawn.Name} = {attr_value(parts[1], pawn)}; clone GetMaxHealth={pawn.GetMaxHealth():.0f} "
                        f"shield {pawn.GetShieldStrength():.0f}/{pawn.GetMaxShieldStrength():.0f}; player = {attr_value(parts[1], pc.Pawn)}")
                    break
            else:
                out(f"{TAG} no live clone")
        elif parts[0] == "cskill":
            # the clone damage-bonus skill's inputs, read on the first live clone
            from . import digijack
            for entry in list(digijack._clones):
                pawn = digijack._resolve_pawn(entry["path"])
                if pawn is None:
                    continue
                vals = {}
                for a in ("GD_Quince_JackClone.Misc.Att_DigiJack_HealthBonusFromSkills", "GD_Quince_JackClone.Misc.Att_DigiJack_DamageBonusFromSkills",
                          "GD_Quince_JackClone.Misc.Att_Bolster_TotalHealthBonus", "GD_Quince_JackClone.Misc.Att_PromoteTheRanks_BadassHealthBonus",
                          "D_Attributes.HealthResourcePool.HealthMaxValue", "D_Attributes.HealthResourcePool.HealthCurrentValue"):
                    vals[a.split(".")[-1]] = attr_value(a, pawn)
                active = []
                try:
                    for sk in pc.GetSkillManager().ActiveSkills:
                        inst = sk.SkillInstigator
                        if inst is not None and (inst is pawn.Controller or (getattr(inst, "Pawn", None) is not None and inst.Pawn.Name == pawn.Name)):
                            active.append(f"{sk.Definition.Name} grade {sk.Grade}")
                except Exception:
                    active = ["<unreadable: " + traceback.format_exc().splitlines()[-1] + ">"]
                out(f"{TAG} clone {pawn.Name} maxhp {pawn.GetMaxHealth():.0f} hp {pawn.GetHealth():.0f}: {vals}; clone-instigated skills {active}")
                break
            else:
                out(f"{TAG} no live clone")
        elif parts[0] == "seq":
            # sequence enabled states on the first live clone's death + AI graphs
            from . import digijack
            for entry in list(digijack._clones):
                pawn = digijack._resolve_pawn(entry["path"])
                if pawn is not None:
                    out(f"{TAG} {pawn.Name}: {clone_sequence_states(pawn)}")
                    break
            else:
                out(f"{TAG} no live clone")
        elif parts[0] in ("despawn", "cloneevent"):
            # raise a body-death graph event on the first live clone: doppelskill despawn [EventName]
            from . import digijack
            event = parts[1] if len(parts) > 1 else "CE_CloneDespawned"
            for entry in list(digijack._clones):
                pawn = digijack._resolve_pawn(entry["path"])
                if pawn is not None:
                    out(f"{TAG} {event} on {pawn.Name}: {fire_on_clone(pawn, event)}")
                    break
            else:
                out(f"{TAG} no live clone")
        elif parts[0] == "flag":
            # doppelskill flag <FlagDefinition path> <0|1>  -- set an AI flag on the first live clone
            from . import digijack
            for entry in list(digijack._clones):
                pawn = digijack._resolve_pawn(entry["path"])
                if pawn is not None:
                    out(f"{TAG} {parts[1]} = {parts[2]} on {pawn.Name}: {set_flag(parts[1], pawn, parts[2] not in ('0', 'false', 'False'))}")
                    break
            else:
                out(f"{TAG} no live clone")
        elif parts[0] == "seqon":
            from . import digijack
            for entry in list(digijack._clones):
                pawn = digijack._resolve_pawn(entry["path"])
                if pawn is not None:
                    out(f"{TAG} enable {parts[1]} on {pawn.Name}: {enable_clone_sequence(pawn, parts[1])}; now {clone_sequence_states(pawn)}")
                    break
            else:
                out(f"{TAG} no live clone")
        elif parts[0] == "ttfbridge":
            global TTF_BRIDGE
            TTF_BRIDGE = parts[1].lower() in ("on", "1", "true")
            out(f"{TAG} Take Their Freedom clone-kill bridge {'on' if TTF_BRIDGE else 'off'}")
        elif parts[0] == "loadpkg":
            mgr = pc.GetWillowGlobals().GetPlayerPawnDataManager()
            r = mgr.LoadDataPackage(PackageName="GD_Doppelganger_Streaming", PlayerContext=pc)
            t = mgr.LoadSkillTreeDefinition(SkillTreeDataPath=pc.PlayerClass.SkillTreePath, PlayerContext=pc)
            out(f"{TAG} LoadDataPackage -> {r}; LoadSkillTreeDefinition now -> {t}")
        elif parts[0] == "tree":
            out(f"{TAG} " + tree_report(pc))
        elif parts[0] == "starttime":
            from . import digijack
            att = attr_value("GD_Doppelganger_Skills.Skills_Misc.Att_DigiJack_StartTime", pc)
            out(f"{TAG} skill StartTime={action_skill_start_time(pc)} hook start={digijack._started_time} now={pc.WorldInfo.TimeSeconds:.2f} "
                f"Att_DigiJack_StartTime(pc)={att} BFF grade={grade('BestFootForward', pc)}")
        else:
            out(f"{TAG} unknown doppelskill subcommand {parts[0]!r}")
    except Exception:
        out(f"{TAG} doppelskill failed: " + traceback.format_exc())


add_command("doppelskill", _command)
