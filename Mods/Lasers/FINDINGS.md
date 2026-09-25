# Pre-Sequel lasers in Borderlands 2: what the data says

Measured on 2026-09-22 against Borderlands 2 and The Pre-Sequel as installed, not from memory of how
the Doppelganger port went. Everything below is checked, and the checks are repeatable with the
`upk_*.py` tools in `Mods/Doppelganger`.

## Where the data is

All of it is in one file, `WillowGame/CookedPCConsole/Startup.upk` of The Pre-Sequel:

| what | where | count |
| --- | --- | --- |
| definitions | `GD_Cork_Weap_Lasers.*`, `GD_Laser.*` | 880 exports |
| the gun mesh | `Weap_Co_Lasers.GestaltDef_Laser` and its skeletal mesh, physics asset, 31 sockets, 2 textures | 41 exports |
| materials | `Common_Co_GunMaterials.Materials.Laser.*` | |
| first person animations | `Anim_Co_1st_Person.Laser`, `GD_Cork_Weap_Lasers.AnimTree.AnimTree_Laser` | |
| effects | `gd_co_effects.Laser.*` | |

Borderlands 2's own `Startup.upk` is the structural twin of it: same roots, 55087 exports against
52663. So the copy is Startup to Startup, which keeps every intra-package reference intra-package
and gives the lasers the same load timing the stock weapons have.

Both games keep Startup, and every script package, in UE3's **fully compressed** form: no readable
summary at all, just a 16 byte header, a chunk table and LZO blocks. Nothing here handled that
before, which is why `Startup.upk` used to ask for 79 MB out of a 21 MB file. `upk_decompress_full.py`
reads it, and `upk_grep_names.py` falls back to it rather than reporting the package as broken.

## What Borderlands 2 already has

Of every class the 880 laser exports use, only three are missing: `OzBehavior_IsTargetDead` (2 uses),
`OzBehavior_GetRandomEnemyInRange` (1 use), and the editor-only `CascadeParticleSystemComponent`
(5 uses). `Behavior_FireBeam`, which the beam lasers need, is already there.

`WeaponTypeDefinition` is nearly the same class in both games. `AmmoRegenerationRate`,
`bAlternativeKickEnabled`, `bRemoveBaseAccuracyFromRecoilScale` and `ScaleformFrameName` all exist in
Borderlands 2. The one laser-shaped property it lacks is `ContinuousDamagePoolDefinition`, the
Maliwan beam's heat pool, and an unknown property is skipped on load rather than refused.

Best of all, the laser materials parent to `Common_GunMaterials.MasterMaterials.Dahl.MasterMati_DahlCommon`,
in the shared package rather than a Pre-Sequel one, and Borderlands 2's Startup has that master. So
the gun bodies resolve to a master Borderlands 2 has already compiled shaders for, and none of the
shader work the Doppelganger port needed applies to them.

## The two things that have to be rewritten

**The weapon type.** `EWeaponType` in Borderlands 2 is `WT_Pistol, WT_Shotgun, WT_SMG, WT_SniperRifle,
WT_AssaultRifle, WT_RocketLauncher, WT_MAX`. The Pre-Sequel inserted `WT_Laser` at index 6, exactly
where `WT_MAX` sits. A laser imported as it stands resolves to `WT_MAX`, which is outside every
native switch, so each of the four weapon types has to name an existing value instead.

**The damage source.** `InstantHitDamageType` points at the native class `WillowGame.OzWillowDmgSource_Laser`,
which Borderlands 2 has no equivalent of, so it has to be repointed at one of the stock sources.

Three more that are not blocking but will look wrong until they are dealt with: `AmmoResource` wants
`D_Resources.AmmoResources.Ammo_Combat_Laser`, which Borderlands 2 has no pool for;
`ScaleformFrameName = 'Laser'` and `PickupFlagIcon` want an item card frame that does not exist; and
`BodyWeaponHoldName = 'Laser'` wants a third person hold the Borderlands 2 pawn AnimTree has no state for.

## Which laser to port first

`Bullet_Laser_Dahl` is the only firing mode in the game that is not a beam, so the Dahl laser is the
one that asks the least of native code. The other 13 firing modes are beams. Starting with
`GD_Cork_Weap_Lasers.A_Weapons.Laser_Dahl` and `WT_Dahl_Laser` answers the ammo, animation, hold and
item card questions without also testing whether Borderlands 2 can draw a continuous beam.

## The seventh weapon type

Decided 2026-09-22: lasers become a real `WT_Laser` rather than borrowing an existing type. What that
costs, measured rather than guessed.

**The enum is a 4 byte edit.** `EWeaponType` is one export in `WillowGame.upk` under `WillowWeaponTypes`:
a 16 byte header, a count, then one 8 byte FName per value. Borderlands 2's is 76 bytes for 7 values,
The Pre-Sequel's is 84 for 8. Adding `WT_Laser` means writing 8 where the 7 is and splicing in a name.

**Almost nothing reads it.** Only three properties in the whole game are typed `EWeaponType`
(`WeaponTypeDefinition.WeaponType`, `WeaponEquippedExpressionEvaluator.WeaponType`,
`WeaponTypeAttributeValueResolver.WeaponTypeSelectorData.WeaponType`) and only three functions touch
those: `WeaponTypeDefinition.GetWeaponTypeName`, `WeaponEquippedExpressionEvaluator.Evaluate` and
`WillowWeapon.IsDamageCauser`. The behaviour a player would call "what kind of gun is this" is not
driven by the enum at all; it is driven by separate fields on the weapon type, which is why the rest
of this list is data and not code.

One thing to watch, since it is the part that cannot be read off the data: the enum's values are
compiled into script bytecode as plain integers, so `WT_MAX` is baked as 6 wherever it was used at
compile time. Putting `WT_Laser` at index 6, where The Pre-Sequel has it, moves `WT_MAX` to 7 in the
reflection data while the baked 6 stays. Appending after `WT_MAX` instead keeps 6 meaning 6 and makes
the laser 7, at the cost of the enum reading oddly. Both resolve The Pre-Sequel's data correctly,
because a byte property with an enum serialises by name. Try index 6 first and watch for anything
that loops or compares against `WT_MAX`.

**Ammo is data, not a native list.** This was the thing that could have killed it. The pools a
character gets are a plain array on the class definition:

    BL2  CharClass_Soldier    ResourcePools : array[7]  ... Ammo_Sniper_Rifle_Pool
    TPS  CharClass_Gladiator  ResourcePools : array[8]  ... Ammo_Sniper_Rifle_Pool, Ammo_Combat_Laser_Pool

So it is one `upk_append_array.py` call per character class, plus these objects copied across, all of
which exist in The Pre-Sequel's Startup:

| | |
| --- | --- |
| `D_Resources.AmmoResources.Ammo_Combat_Laser` | ResourceDefinition |
| `D_Resourcepools.AmmoPools.Ammo_Combat_Laser_Pool` | ResourcePoolDefinition |
| `GD_BlackMarket.Upgrades_Ammo.Upgrades_Ammo_Laser` | the ammo SDU |
| `GD_InventoryPresentations.Definitions.Laser`, `.WeaponAmmo_Laser` | item card |
| `fx_shared_items.Textures.ItemCards.Laser`, `.Ammo_Laser` | icons |

**Two cosmetic gaps with cheap fallbacks.** `ScaleformFrameName` is `'Laser'` against Borderlands 2's
`'ar'` and `'pistol'`, so the HUD wants a frame that is not in its movie; and `BodyWeaponHoldName` is
`'Laser'` against `'Rifle'`, so the third person pawn AnimTree has no state for it. Pointing both at
the rifle's until the art is done costs nothing and does not compromise the type being real: it still
has its own enum value, its own ammo pool, its own SDU and its own item card.

## Seven exports whose class Borderlands 2 does not have

Found 2026-09-23, on picking the work back up. The copy itself was sound: 4032 exports added, 0
suspect imports, 0 stale references, 0 unsplit FName numbers. What it also added was 21 imports, and
five of those name classes that only exist in The Pre-Sequel.

Three of the five class exports, and an export whose class cannot be resolved is not a reference that
quietly becomes None, it is an object the loader cannot create:

| class | exports | where |
| --- | --- | --- |
| `Engine.OzParticleModuleLocationLine` | 4 | `Part_Laser_Continuous_{Corrosive,Ice,Incendiary,Shock}` |
| `WillowGame.OzBehavior_IsTargetDead` | 2 | `Projectile_Tesla`, `Skill_Excalibastard` |
| `WillowGame.OzBehavior_GetRandomEnemyInRange` | 1 | `Skill_Vibrapulse` |

`OzOxygenResourcePool` and `OzWillowDmgSource_Laser` class nothing, so they resolve to None and cost
only what points at them, which for the damage source is what `Mods/Lasers/__init__.py` repoints.

All seven are in content the first port does not need: beam laser effects, and the behaviour graphs
of three unique guns. `upk_neutralize.py --retype` re-classes them onto a class the file already
imports and empties their data, so each becomes a real, harmless object taking its new class's
defaults:

    python upk_neutralize.py in.upk s1.upk --exact --retype=Engine.ParticleModuleLocation <the 4 paths>
    python upk_neutralize.py s1.upk s2.upk --exact --retype=WillowGame.Behavior_DebugMessage <the 3 paths>
    python upk_compress_full.py s2.upk Startup.lasers.upk --verify

`--exact` was added for this. The default is a prefix match, and the four particle modules each own
two `DistributionVectorParticleParameter` children, a class Borderlands 2 has and a component header
the new class would not have accounted for, so the prefix match took twelve objects where seven were
meant.

**Check this against the stock game before believing it.** Auditing the laser build alone reports ten
unresolvable classes, and the same audit of a vanilla Borderlands 2 `Startup.upk` reports four of the
same ones covering 2194 exports: `Core.Package`, `Engine.StaticMesh`, `GFxUI.SwfMovie` and
`UnrealEd.CascadeParticleSystemComponent` are intrinsic or live in packages that are not script
packages, so an audit that only knows Engine, Core, WillowGame and GearboxFramework calls them
missing. The shipping game disproves that. `CascadeParticleSystemComponent` in particular already
classes 16 exports in the stock file, so the laser copy's 21 are not a new problem.

## What is installed, 2026-09-23

`Startup.upk` in the game is the laser build: 21277763 bytes compressed, 69503808 uncompressed, with
the sidecar `Startup.upk.uncompressed_size` updated to match. Vanilla is kept at
`Mods/upk backups/Startup.vanilla.compressed.upk.bak`, outside the game tree and not named like a
package, because a `.upk` backup in a content folder is a second package the engine may load.

Borderlands 2 will not load `Startup.upk` decompressed: a stock one, merely decompressed, crashes
before the log gets a line. So the compressed form is the only one worth testing, and a boot failure
of a decompressed build says nothing about its contents.

`WeaponType` is still left alone for this first test, so the four laser types load as `WT_MAX`. The
enum edit that makes `WT_Laser` real is a change to `WillowGame.upk`, a script package, and running
both changes into one boot would leave two variables in one result.

## The first boot: Bad name index, and what it really was

The retyped build crashed at once with `Bad name index -2108857856/29354`, before the log got past
FaceFX. 29354 is this package's name count, so it was ours. The number is not stored anywhere in the
file, which is the tell: it is not a wrong index, it is a *misaligned read*. Something upstream made
the engine consume the wrong number of bytes and the next four it took for an FName were whatever
happened to be there.

The cause was not the seven retypes. It was that **none of the native-block fixers had ever been run
on this copy.** `upk_copy_exports.py` remaps the tagged property block; everything a class serializes
itself after that is copied verbatim, and it carries name indices and absolute file offsets that mean
something else in our file. `upk_check_tails.py` was written to find these: it compares each copied
export's native tail with the source's and reports the ones still byte for byte identical. There were
63.

Two of the classes were doing real damage:

* `Weap_Co_Lasers.GestaltDef_Laser_GestaltSkeletalMesh`, whose 1.5 MB block holds 16 bone FNames, a
  name-index map and an inline bulk header pointing at absolute offset 43575099 in The Pre-Sequel's
  file. `upk_fix_skelmesh_copy.py` re-indexed 32 names and rebased it to 65496658.
* 28 `Texture2D`, each with up to 7 inline mips whose payload offsets are absolute.
  `upk_fix_texture_copy.py` rebased 194 offsets by between -4.9 MB and +12.8 MB.

**Static meshes cannot be copied between these two games at all.** Of the 54 StaticMesh paths that
exist in both games' Startup, all 54 have a different native block size, TPS's always smaller: the
vertex positions are packed as 8 byte int16 where Borderlands 2 wants 12 byte floats, so the engine
reads past the end of every one. `upk_fix_tps_mesh_copy.py` converts them but asserts on a mesh with
no element material, which the two laser scope meshes are. All three (the beam tether and the two
scopes) are stubbed to empty Package objects with `upk_neutralize.py --natives-to-package` for now;
nothing the Dahl laser needs refers to them, and the class audit's StaticMesh count drops back to the
stock game's exact 61.

31 unremapped tails remain and are believed harmless for a first boot: 12 `AnimSequence` (compressed
key streams, no indices, and the Doppelganger port already showed TPS animations load in Borderlands
2), 12 `BehaviorProviderDefinition` with nothing in their tail to remap, and 7 material and physics
objects whose tails matter at render time rather than load time.

### Two tool faults found on the way

`upk_fix_skelmesh_copy.py --dry` is not dry. It returns before patching the mesh, but only after
`ensure_name` has already added missing bone names and rewritten the file.

Worse, `ensure_name` requires the tables-at-EOF layout and does not check for it. Run on a stock
layout, where the name table sits mid file, it shifts every offset after it: one added name
(`Mag_Maliwan_Spin_02`, 32 bytes) turned a clean package into 943 exports with out-of-range name
indices. Run `upk_relayout.py` first. This cost an hour of chasing a corruption I had made myself,
in a file I then measured instead of the one I had installed.

### Check, control, then believe

`upk_check_names.py` reports tagged-block FNames whose index is past the end of the name table: the
offline form of the crash. `upk_check_tails.py` reports unremapped native tails. Both are worth
nothing without a control. Run every audit against a package you have not touched:

* the unresolvable-class audit flags `Core.Package`, `Engine.StaticMesh`, `GFxUI.SwfMovie` and
  `UnrealEd.CascadeParticleSystemComponent` in the *stock* Startup too, covering 2194 exports, so
  four of its ten findings were never findings;
* keying a before/after export diff on the object path reported nine stock SwfMovie exports as
  destroyed, because a Gearbox icon SwfMovie and its packed Texture2D share a path. Diff by export
  index.

## Installed, 2026-09-23 (second attempt)

23396216 bytes compressed, 79744464 uncompressed, sidecar updated, compression round trip identical.
Clean on: 0 out-of-range name indices, 0 suspect imports, 0 stale references, 0 unsplit FName
numbers, and no export left classed by a Pre-Sequel-only class.

## upk_compress_full.py writes a file Borderlands 2 will not load

Established 2026-09-23 by control, after three boots spent on the wrong theory.

Take the stock `Startup.upk`, decompress it with `upk_decompress_full.py`, recompress it with
`upk_compress_full.py`, change nothing else, and the game dies with
`Bad name index -2108857856/28576` before the log gets past FaceFX. 28576 is the stock package's own
name count. Put Gearbox's file back and the same install loads every startup package in 10.7 seconds
and reaches the main menu.

So the two laser builds were never being judged on their contents. The tell was there and I missed
it: **the bad index is the same constant, -2108857856, in all three crashes**, while the count
tracked the package (29354, 29355, 28576). A misaligned read landing on real data would give a
different number each time; a constant across three different files is not being read out of any of
them.

What makes this awkward is that the output looks correct by every measure available offline:

* the containers are structurally identical - same tag, `blockSize` 131072, 459 chunks, identical
  per-chunk uncompressed sizes, payload starting at 3688, and `header + table + payload == file`;
* every chunk decodes under `upkinflate.lzo1x_decompress`, the plain-Python decoder written to
  match what the engine does, not just under the C module;
* the whole file inflates to **byte-identical** output, 60134127 bytes, same package flags
  0x8488000D, same name count.

Only the compressed bytes differ, and ours are 5% larger (18701738 against 17797241), which is a
compression-level difference and should not be a correctness one. Somewhere between "inflates to the
same bytes under our decoder" and "the engine can read it" there is a requirement we are not meeting.
`lzo.compress(chunk, 1, False)` is LZO1X-1 with no header, which is the right family, so the next
things to look at are whether the engine uses the unsafe `lzo1x_decompress` (which reads ahead of the
input and needs slack the safe variant does not), and whether Gearbox's chunks have a property ours
lack, such as a bound on compressed chunk size or trailing padding.

**Until this is solved, no Startup.upk edit can be tested at all**, so it blocks the whole laser port
ahead of anything to do with laser data. The native-block work below it is still right and still
needed; it just was not what was crashing.

### Solved: the compressor stored raw blocks

    blocks.append(chunk if len(packed) >= len(chunk) else packed)

A block LZO would make bigger was stored as it is, signalled by `compressed == uncompressed`, and
`upk_decompress_full.py` honoured the same convention, so the round trip verified. The engine has no
raw case: it LZO-decodes every chunk in the table. 42 of 459 chunks in a recompressed stock Startup
went to the decompressor as if they were compressed.

Gearbox's file is the oracle. Its largest compressed chunk is **131592 bytes against a 131072
block**, an expanded stream kept as a stream; a recompression whose max chunk is exactly the block
size still has the shortcut. Fixed by always storing the LZO stream; `upk_decompress_full.py` now
always decodes too. `upkinflate.py`, which runs on players' machines, never had the shortcut, so no
released build was affected.

|  | file | raw chunks | max chunk | inflates |
| --- | --- | --- | --- | --- |
| Gearbox original | 17800929 | 0 | 131592 | byte-identical |
| ours, before | 18701738 | 42 | 131072 | chunk 255: lookbehind underrun |
| ours, after | 18723478 | 0 | 131590 | byte-identical |

## Where the port actually stands

The laser build now gets a **different** crash, so the compressor is behind us: a real access
violation (read of 0x00000C3F, `eax`/`esi` both INDEX_NONE) under `GetOutermost`, still during
startup package load. That is laser data.

The three stubbed static meshes are NOT the cause: `upk_find_refs.py` finds nothing in the package
referring to any of them.

The copy is 4032 exports under 54 roots, and most of it is not needed to hold a Dahl laser:

    1370  FX_CO_Wep_Laser          730  FX_CO_Wep_Laser_Px       190  FX_CO_Wep_Ice_Px
     879  GD_Cork_Weap_Lasers      108  FX_ENV_Sparks_Px          90  FX_CO_Wep_Ice
      87  FX_WEP_Scopes             65  Anim_Co_1st_Person        58  Common_Co_GunMaterials
      41  Weap_Co_Lasers            ... 45 more roots

Over half is beam and elemental effects for guns the first test does not fire. The next build should
be the Dahl subset the top of this file argued for - definitions, gun mesh, first person animations,
gun materials, ammo, item card - and nothing else, rebuilt from vanilla with `upk_copy_exports.py`
so it can be bisected. Whack-a-mole on a 4032 object copy costs a boot per guess.

`Mods/Lasers/work/_added_paths.txt` lists all 4032 paths the existing copy added, which is the
starting point for choosing that subset.
