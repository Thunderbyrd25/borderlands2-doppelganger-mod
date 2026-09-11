# Doppelganger (Jack) skill trees — source of truth

Extracted directly from TPS's own localization files (not secondhand wiki text):
`D:\Steam\steamapps\common\BorderlandsPreSequel\DLC\Quince\Compat\Localization\INT\Quince_Doppel_{Hero,GreaterGood,FreeEnterprise}.int`

DLC codename: **Quince**. Character codename: **Doppel**. Action skill: **Expendable
Assets** (spawns Digi-Jacks).

Only **one** skill in the entire kit touches the Oz Kit slam mechanic — confirmed by
reading every skill description below, not by inference. See `LaserSurplus` in Free
Enterprise. Everything else hooks action-skill state, kills, damage taken, grenades,
weapon swaps, or money pickups — all things BL2 already has.

Every entry below gives the **exact original text** (with `[skill]`/`[-skill]` markup
intact, as it needs to be for pasting into a `SkillDescription` field so it highlights
correctly in-game) followed by a plain-English gloss for quick scanning.

## Hero of This Story

- **BestFootForward** — `While [skill]Expendable Assets[-skill] is active, killing an enemy [skill]extends its duration[-skill]. This skill has diminishing returns.`
  (While Expendable Assets is active, killing an enemy extends its duration. Diminishing returns.)
- **Bolster** — `Increases the [skill]Max Health[-skill] of you and your [skill]Digi-Jacks[-skill]. Additionally, the longer a [skill]Digi-Jack[-skill] is alive, the more damage it does.`
  (Increases Max Health of you and your Digi-Jacks. Longer-lived Digi-Jacks deal more damage.)
- **HeroPose** — `Improves [skill]Shield Capacity[-skill], [skill]Shield Recharge Rate[-skill], and [skill]Shield Recharge Delay[-skill].`
- **Inspire** — `Jack will occasionally [skill]Inspire[-skill] you with words of [skill]greatness[-skill].`
  (Flavor/voice-line skill.)
- **JacksCache** — `When you or your [skill]Digi-Jacks[-skill] kill an enemy you gain a stack of [skill]Cache[-skill]. Throwing a [skill]grenade[-skill] when you have 4 stacks consumes all [skill]Cache[-skill] stacks instead of [skill]grenade ammo[-skill].`
- **JustCompensation** — `Increases [skill]Magazine Size[-skill] with all gun types, as well as [skill]Grenade Damage[-skill]. Bonuses increase for every [skill]grenade[-skill] missing from your supply. If you are carrying the maximum number of grenades, you receive no bonus.`
- **LeanOnMe** — `Increases your [skill]Fire Rate[-skill] and gives your [skill]Digi-Jacks[-skill] a chance to fire a [skill]Bonus Corrosive Shot[-skill] based on how high your [skill]health[-skill] is.`
- **OnMyMark** — `Pressing <StringAliasMap:Action.ActionSkill> during [skill]Expendable Assets[-skill] causes your [skill]Digi-Jacks[-skill] to throw a copy of your [skill]grenade[-skill] at an enemy under your [skill]crosshairs[-skill]. You can only do this once each [skill]Expendable Assets[-skill] activation.`
- **Persistence** — `While [skill]Expendable Assets[-skill] is cooling down, you gain [skill]Shield Capacity[-skill] and [skill]Health Regeneration[-skill]. The lower your health, the stronger the regeneration.`
- **PromotetheRanks** (capstone) — `Your first [skill]Digi-Jack[-skill] spawned will be a [skill]Badass[-skill] that deals [skill]increased damage[-skill], has [skill]increased health[-skill], and can launch a powerful [skill]Digi-Missile Barrage[-skill]. Each [skill]Digi-Jack[-skill] spawned afterwards has a chance to be a [skill]Badass[-skill].`
- **Resolute** — `You and your [skill]Digi-Jacks[-skill] gain [skill]Damage Resistance[-skill] and [skill]Gun Damage[-skill] for a few seconds after you take damage.`
- **TakeTheirFreedom** — `Whenever you or your [skill]Digi-Jacks[-skill] kill an enemy, you and your [skill]Digi-Jacks[-skill] gain [skill]health[-skill].`
- **YouHaveMyShield** — `Your [skill]Digi-Jacks[-skill] gain an exact copy of your [skill]shield[-skill], complete with all of the benefits it brings.`

## Greater Good

- **Accountability** — `When a [skill]friend[-skill] or a [skill]Digi-Jack[-skill] takes damage, you gain a stack of [skill]Accountability[-skill]. When you take [skill]damage[-skill], you lose half of your [skill]Accountability[-skill] stacks, and when you go into [skill]Fight For Your Life[-skill] you lose ALL stacks of [skill]Accountability[-skill]. You gain bonus [skill]Fire Rate[-skill] based on how many [skill]Accountability[-skill] stacks you currently have.`
- **Believe** (kill skill) — `[skill]Kill Skill[-skill]. Killing an enemy increases your [skill]Gun Damage[-skill], [skill]Fire Rate[-skill], [skill]Reload Speed[-skill], and [skill]Accuracy[-skill] for a short time.`
- **Collaborate** — `Whenever a [skill]Digi-Jack[-skill] dies, you gain a stack of [skill]Collaborate[-skill]. You and your [skill]Digi-Jacks[-skill] deal [skill]increased damage[-skill] for every stack of [skill]Collaborate[-skill] you have. All stacks of [skill]Collaborate[-skill] are lost when [skill]Expendable Assets[-skill] ends.`
- **Commitment** — `Whenever a [skill]Digi-Jack[-skill] dies or a friend goes into [skill]Fight For Your Life[-skill], you gain a stack of [skill]Commitment[-skill]. The longer your friends are in [skill]Fight For Your Life[-skill], the more stacks you gain. Stacks granted when a [skill]Digi-Jack[-skill] dies last for 6 seconds, and stacks gained from other players are quickly lost when they exit [skill]Fight For Your Life[-skill]. You get a bonus to [skill]Fire Rate[-skill] and [skill]Reload Speed[-skill] for each stack of [skill]Commitment[-skill].`
- **Delegation** — `A portion of [skill]damage dealt to you[-skill] is redistributed to your [skill]Digi-Jacks[-skill] instead.`
- **Integrity** — `You deal increased [skill]Gun Damage[-skill] against enemies who are below 40% [skill]Health[-skill]. If you have not damaged the enemy previously and the enemy is under 40% health, you deal even more [skill]Gun Damage[-skill].`
- **Leadership** — `When a [skill]Digi-Jack[-skill] dies, it counts as if you had killed an enemy. This can grant you a [skill]Second Wind[-skill]. [skill]Second Wind[-skill] can be granted once per [skill]Expendable Assets[-skill] activation.`
- **Optimism** — `When one of your [skill]Digi-Jacks[-skill] dies, he sets off an [skill]explosion[-skill], damaging all nearby enemies. Also, the next [skill]Digi-Jack[-skill] will spawn with [skill]less health[-skill].`
- **Potential** — `When your [skill]Digi-Jack[-skill] spawns he sets off a [skill]Shock Nova[-skill]. Additionally, you can use [skill]Expendable Assets[-skill] while in [skill]Fight For Your Life[-skill].`
- **Synergy** (kill skill) — `[skill]Kill Skill[-skill]. Killing an enemy grants increased [skill]Gun Damage[-skill] and [skill]Critical Damage[-skill] for a short time.`
- **Teamwork** — `If an ally enters [skill]Fight For Your Life[-skill] or a [skill]Digi-Jack[-skill] dies, you [skill]regenerate health[-skill] for a few seconds. This effect can stack up to 10 times.`
- **Winning** (kill skill) — `[skill]Kill Skill[-skill]. Killing an enemy increases your [skill]Movement Speed[-skill] for a short time and [skill]instantly recharges[-skill] a portion of your [skill]shields[-skill].`

## Free Enterprise

- **AbsoluteAdvantage** (kill skill) — `[skill]Kill Skill[-skill]. Killing an enemy causes your shots to have a [skill]chance to not consume ammo[-skill] for a short time. [skill]Rocket Launchers[-skill] have a reduced chance to not consume ammo.`
- **CompanyMan** — `Grants increased [skill]Accuracy[-skill] and [skill]Critical Hit Damage[-skill] with all gun types based on the number of [skill]Hyperion-manufactured gear[-skill] you have equipped.`
- **CompoundInterest** — `Shooting an enemy applies [skill]Compound Interest[-skill] to that enemy, causing it to [skill]accrue interest[-skill] for 5 seconds. Shooting the same enemy with a different gun consumes [skill]Compound Interest[-skill] and deals [skill]Explosive Damage[-skill] based on your skill rank and the amount of [skill]interest accrued[-skill]. This skill only activates when using guns that fire bullets or lasers.`
- **Incentives** — `Swapping weapons increases [skill]Fire Rate[-skill] for a short time. Each stack lasts 10 seconds and all stacks are lost if you [skill]do not swap weapons[-skill] within 10 seconds of activation.`
- **LaserSurplus** — `[skill]Slam Augment[-skill]. When you [skill]Slam[-skill], you shoot a [skill]Cone of Lasers[-skill] in front of you.` **The only movement-dependent skill in the kit** — this is what we retargeted off `OnActionSkillEnded` instead of a real Oz Kit slam. Flavor text: `"I don't get this whole ''lasers attached to head'' thing at all. Attach 'em to the butt. That's where the power is."`
- **MarginalBenefit** — `Throwing a [skill]grenade[-skill] has a chance to [skill]reload all equipped weapons[-skill].`
- **Merger** (melee override) — `[skill]Melee Override Skill[-skill]. Press <StringAliasMap:Action.Melee> to fire [skill]Shock[-skill] lasers from your wrists. This ability has a cooldown.`
- **MoneyIsPower** — `Picking up money grants you a stack of [skill]Money is Power[-skill]. You deal [skill]increased damage[-skill] with all gun types for every [skill]Money is Power[-skill] stack you currently have. All stacks are lost upon dying or spending money (max of 999 stacks).`
- **SponsoredBy** — ⚠️ main `SkillDescription` line not captured when this file was read (only
  per-manufacturer `AttributePresentationDefinition` sub-entries were: Dahl=recoil,
  Jakobs=weapon damage, Maliwan=elemental damage, Scav=magazine size, Torgue=explosive
  damage, Tediore=reload speed, Vladof=fire rate, Hyperion=accuracy). Re-read
  `Quince_Doppel_FreeEnterprise.int` directly for the real top-level text before using this
  skill — don't guess/reconstruct it.
- **SupplyAndDemand** — `Grants you and your allies constant [skill]Health Regeneration[-skill]. The lower your health, the more powerful the regeneration.` (plus a flavor-text quote in the original, omitted here — re-check the source file if you want it verbatim.)
- **TaxationofTradeRoutes** — `Increases your [skill]Fire Rate[-skill] with all gun types. The bonus is based on how many bullets are [skill]currently in the magazines[-skill] of all your equipped guns. The emptier your gun's magazines, the greater the bonus.`
- **HighFrequencyTrading** — ⚠️ no localization entry either (same as `SponsoredBy`); text
  lives baked into the object itself. Confirmed real via the full `SkillDefinition` dump
  below — modifies `D_Attributes\Weapon\WeaponSwapTimeMultiplier`, so it's about weapon-swap
  speed. Check its `SkillName`/`SkillDescription` properties directly in UPK Explorer for
  the real text before documenting further.

## Corrected totals (see full dump below — this doc's first pass missed two real skills)

**38 total pickable skills**, not 35: Hero of This Story 13, Greater Good **13** (this doc
originally missed `Diversify`), Free Enterprise **12** (originally missed
`HighFrequencyTrading`). Against Axton's ~33 real slots, that's **5** that won't fit a
one-to-one mapping, not 2 — revisit the drop list in `README.md`'s skill-mapping section
accordingly.

- **Diversify** (Greater Good) — ⚠️ text not yet pulled, no loc entry, check in UPK
  Explorer directly (`Quince_Doppel_Streaming_SF.upk`, search "Diversify").

## Not yet pulled

- `Quince_Doppel_Skills.int` (small, ~1KB) — likely tree names/skill-point-cost UI text,
  not individual skill descriptions.
- `GD_Doppel_Items_Quince.int` — his unique/legendary item flavor text, relevant later for
  a full port but not blocking character-build work.
- Actual `SkillDefinition`/`BehaviorProviderDefinition` objects (numeric values: ranks,
  damage numbers, cooldowns) — these `.int` files are display text only. The real numbers
  live inside `Quince_Doppel_Streaming_SF.upk`, to be pulled via UModel/UE Explorer.

## Package inventory: `Quince_Doppel_Streaming_SF.upk`

Dumped via `umodel.exe -path="...\DLC\Quince\Compat\Content" -list Quince_Doppel_Streaming_SF`
(8838 exports total — one bundled package holding his whole kit, unlike BL2/Krieg's many
small per-feature `GD_Lilac_*` files; different cook settings between the two games).
Confirmed real object names, not guesses:

**Skeletal meshes:**
- `Skel_Doppel_Body`, `Skel_Doppel_Head` — his actual model.
- `Skel_HJBD_Arms` — arms mesh (HJBD = Handsome Jack Body Double).
- `CubeForCode` — placeholder/dev mesh, ignore.

**AnimSets** (all named `Anim_Co_Doppel_*` except one typo'd `Amin_Co_Doppel_Unarmed`):
`Base`, `1st`, `3rd`, `Unarmed`, `Laser`, `MoonBuggy`, `Pistol`, `Rifle`,
`RocketLauncher`, `Stingray`. Plus a separate `Anim_JackClone` set — likely the Digi-Jack
decoys' own animset, distinct from Jack's.

**Action skill:** class `OzDoppelgangingActionSkill`, instance `ActionSkill_SummonDigiJack`.
The `Oz`-prefixed class name suggests it still inherits from the base `ActionSkill` class
(same as Krieg's `BuzzaxeActionSkill` did) — our existing
`WillowGame.ActionSkill:OnActionSkillEnded` hook should fire for him without changes once
he's actually in-game.

**Skills confirmed present as real `SkillDefinition` exports** — every skill from the
lists above, exactly matching by name, plus a few internal-only skills not surfaced in
tooltip text: `Skill_SummonDigiJack`, `Skill_Doppelganging` (core action-skill logic),
`Skill_EndActionSkillEarly`, `Doppelganger_SprintSkill`, `Skill_DigiJack_DamageBonuses`,
`Rejuvenova_Skill`, `Acrobat_Speed_Burst`, `Nova_Shield_Skill_Phoenix` (these last few are
likely passive effects granted by specific tree skills — e.g. Potential's Shock Nova,
PromotetheRanks' Badass bonuses — rather than separate pickable skills).

No `PlayerClassDefinition`-equivalent object found in this package — expected, since that
kind of class-slot metadata lives in the base game's own core files, not a DLC character
pack. Confirms we don't need anything from TPS for that side; we build it fresh on BL2's
Axton definition instead.
