# Development log

The working notes kept while building the mod, oldest first. The project README is in the repo root.

Goal: bring Jack the Doppelganger (playable character from Borderlands: The Pre-Sequel)
into Borderlands 2 as a playable Vault Hunter, via a PythonSDK mod.

## Status

willow2-mod-manager is installed, TPS is downloading. First test attempt (Krieg, action
skill ended) produced no log line; traced to a bug: the hook string used the old legacy
dot-separated format (`WillowGame.ActionSkill.OnActionSkillEnded`) instead of the current
`pyunrealsdk` format, which requires a colon before the function name
(`Package.Class:Function`). Fixed to `WillowGame.ActionSkill:OnActionSkillEnded` and
**confirmed working**; console shows `[Doppelganger] action skill ended -> laser
cone (placeholder, no damage yet)` when Krieg's action skill ends.

`obj.Outer` turned out wrong; it resolved to `Level:PersistentLevel`, not a controller.
Ran `obj dump BuzzaxeActionSkill_0` in-game and found the real property: ActionSkill
instances carry `MyWillowPC` (a WillowPlayerController) and `MyWillowPawn`/
`MyWillowPlayerPawn` (a WillowPlayerPawn) directly. Switched `_on_action_skill_ended` to
`obj.MyWillowPC`; not yet re-tested after the switch, but high confidence given it's a
direct property read off the real dumped instance, not a hierarchy guess.

Also noted from the dump, for later reference: Krieg's skill objects live under
`GD_Lilac_Skills*` packages (`GD_Lilac_SkillsBase.ActionSkill.ActionSkill_BuzzaxeBarrage`,
`GD_Lilac_Skills_Mania.Skills.ReleaseTheBeast`); confirms each BL2 class has a
codename-prefixed package (Krieg = Lilac). Worth checking what Jack/Doppelganger's TPS
codename is once we're extracting his assets, same convention likely applies there.

## Toolchain (to install)

- [willow2-mod-manager](https://github.com/bl-sdk/willow2-mod-manager); current PythonSDK
  mod manager for BL2/TPS/AoDK (the old `bl-sdk/PythonSDK` repo is superseded by this +
  `unrealsdk`/`pyunrealsdk`/`mods_base`).
- [borderlandsmodding.com](https://borderlandsmodding.com/bl2tps/); install/setup guide.
- UModel (umodel); extracts meshes/animations/textures from TPS's package files.
- UE Explorer; decompiles UnrealScript, lets you browse SkillDefinition/Behavior objects.
- In-game console commands `obj dump <ClassName>` / `obj dump <ObjectName>`; the actual
  way to find real object paths (SkillDefinition names, Behavior graphs, etc). Anything in
  this repo marked `TODO: verify` needs to be looked up this way; do not trust a guessed
  object path.

### Install steps (Steam, Windows)

1. Install the latest **Microsoft Visual C++ Redistributable** if you don't already have it.
2. Grab the latest release from
   [willow2-mod-manager/releases/latest](https://github.com/bl-sdk/willow2-mod-manager/releases/latest)
   (the packaged zip, not a "Source code" archive).
3. Find the BL2 install folder: Steam → right-click Borderlands 2 → Manage → Browse Local
   Files (typically `...\Steam\steamapps\common\Borderlands 2`).
4. Unzip the SDK release **directly into that game folder**, allowing overwrites.
5. Launch BL2 normally. Confirm it worked: the main menu should now show a **MODS** option.
6. Copy this project's `Mods/Doppelganger` folder into the game's new `sdk_mods`
   folder (created by step 4), so you end up with
   `...\Borderlands 2\sdk_mods\Doppelganger\__init__.py`.
7. Restart BL2, open MODS from the main menu, and enable "Doppelganger Import" if it's
   not auto-enabled. Look for the `[Doppelganger] action skill ended -> laser cone`
   line in the SDK's console/log when any character's action skill ends.
8. Repeat steps 2-5 for the TPS install once you're ready to extract Doppelganger's
   assets from it (same mod manager repo covers TPS and AoDK too).

## Movement-mechanic research

Full skill list now pulled straight from TPS's own localization files; see
`reference/doppelganger-skills.md`. This superseded the earlier secondhand wiki/MentalMars
citations. Confirmed by reading every skill description directly: **LaserSurplus** (Free
Enterprise) is the *only* skill in the entire kit tied to the Oz Kit slam mechanic
("Slam Augment. When you Slam, you shoot a Cone of Lasers in front of you."). Everything
else in all three trees only touches action-skill state, kills, damage taken, grenades,
weapon swaps, or money pickups; all things BL2 already has natively.

Decision stands: **cheap retarget**, not a full Oz Kit port. Currently firing
LaserSurplus's payout off `ActionSkill.OnActionSkillEnded` instead of a real slam; see
`Mods/Doppelganger/__init__.py`.

## Character build

**Architecture decision:** BL2's class-select system is a fixed enum baked into UI and
network replication; modding can't add a genuinely new 7th slot. Every known precedent
(the Torgue playable-character mod, the "Lilith in BL2" mod; its own description says
"this is not a new character, but a rather extensive rework of Maya") works by **reworking
an existing class's slot**: swap its skeletal mesh/animations/skill trees for the new
character's, while it's still technically that class under the hood.

**Host class: Axton.** His action skill (deployable turret ally) parallels Digi-Jack
summons, and his kit is already built around weapon-swapping, which mirrors the "Free
Enterprise" tree. We inherit his base skeleton, weapon-hold animations, and action-skill
spawn/despawn/AI-controller scaffolding; Doppelganger effectively becomes a total
conversion of Axton, not a new slot.

### Asset pipeline

**Codenames confirmed** (found via UModel package browser + direct filesystem search of
the TPS install): DLC pack = **Quince**, character = **Doppel**. Base game characters
follow the same scheme: Wilhelm=Enforcer, Nisha=Lawbringer, Athena=Gladiator,
Fragtrap=Prototype.

Real files, found at `D:\Steam\steamapps\common\BorderlandsPreSequel\DLC\Quince\`:

- `Compat\Content\Quince_Doppel_Streaming_SF.upk` (3 MB); the core package. No separate
  `GD_Doppel_Skills*.upk` exists at the DLC root, so his skeletal mesh, animset, and skill
  BehaviorProviderDefinitions are almost certainly all bundled in here (TPS-era seekfree
  cooking bundles a character's whole kit into one streaming package, vs. BL2/Krieg's many
  small `GD_Lilac_*` files; different cook settings between the two games).
- `Compat\Content\CD_Doppel_Head_*_SF.upk` / `CD_Doppel_Skin_*_SF.upk`; cosmetic head and
  skin packages, ~130 heads/skins worth. Not needed for the first pass.
- `Compat\Content\Quince_Startup_SF.upk`; likely character-select UI text/icon.
- `Compat\Content\GD_Quince_Dialog_SF.upk`; dialog/voice-line behavior hooks.
- `Compat\Localization\INT\*.int`; plain-text skill descriptions, already extracted to
  `reference/doppelganger-skills.md`. `.int` files elsewhere in the tree (`GD_Doppel_Items_Quince.int`,
  `Quince_Doppel_Skills.int`) aren't pulled yet; item flavor text and tree/cost UI text,
  not blocking.

**Done:** exported `Skel_Doppel_Body`, `Skel_Doppel_Head`, and `Skel_HJBD_Arms` (plus their
materials/textures) via `umodel -export`, into `extracted-assets/`. Command needed
`-path` scoped to `DLC\Quince\Compat` (not just `Compat\Content`); the actual texture
pixel data lives in sibling `.tfc` files under `Compat\Textures\`
(`CharTextures_quince.tfc`, `Textures_quince.tfc`), which umodel couldn't find until the
scan root covered both folders. All three meshes exported clean (`.psk`, ActorX format,
100-300KB each) with no missing-texture errors on the second attempt.

Full skill/mesh/animset/action-skill inventory (real object names, not guesses) is now in
`reference/doppelganger-skills.md`.

### Direct-reference experiment: ruled out

Tested whether BL2 could load `Quince_Doppel_Streaming_SF.upk` straight from TPS without
any reimport, via `unrealsdk.load_package()` + `obj dump` in-game. Result: **no**; three
clean tests all failed:

1. Copied the `.upk` + its `.tfc`s into a new `DLC\Quince\Compat\Content` folder in BL2
   (mirroring TPS's own structure) → `obj dump Skel_Doppel_Body` found nothing.
2. Control test to isolate the cause: `unrealsdk.load_package("GD_Lilac_Psycho_Streaming_SF")`
   (Krieg's real, Steam-owned package) + `obj dump GD_Lilac_Skills_Mania.Skills.ReleaseTheBeast`
   **worked**; confirms `load_package`/`obj dump` function correctly in general.
3. Moved the Quince package into BL2's base `WillowGame\CookedPCConsole` folder instead
   (not gated by DLC/Steam entitlement at all) → still failed. `print(unrealsdk.load_package(...))`
   returned `None` directly; the load itself fails, not just the subsequent `obj dump`.

Conclusion: BL2 needs a package to be registered somewhere beyond just being present on
disk in a scanned folder; likely tied to `WillowGame\CookedPCConsole\GuidCache.upk` (a
base-game master package registry we found, though its exact role is normally
network-replication GUID mapping in stock UE3, so this is a plausible but not fully
confirmed mechanism). Chose not to poke at that file directly; modifying a core engine
cache for uncertain payoff is a bad risk/reward trade, especially since every actual BL2
modding guide we found only ever describes **editing the contents of an
already-registered package**, never registering a brand-new one from scratch.

**Real next step:** since our architecture is "rework Axton" anyway, we don't need a new
package name recognized at all; inject Jack's mesh/texture objects directly into Axton's
own existing, already-loadable package instead. Confirmed via filesystem:
`WillowGame\CookedPCConsole\GD_Soldier_Streaming_SF.upk` is Axton's real package (Soldier
= his archetype name, same naming convention as Krieg=Lilac/Psycho). This requires an
actual package editor capable of cross-package object injection (UE Explorer or similar,
not yet set up); the "proper reimport" pipeline we always suspected might be necessary,
now confirmed necessary rather than assumed.

### Cross-package mesh injection: working (in-place replacement, not new objects)

Used **UPK Explorer** (Advanced mode) for the actual injection; same tool believed to be
behind the existing LJBreeze Nisha-in-BL2 mod, so its capability here isn't in question.
First attempt added Jack's mesh as a **new sibling object** (`Skel_Doppel_Body`, alongside
Axton's untouched `Skel_SoldierBody`) via the "Import as child" wizard. This failed in a
very specific way worth recording in detail:

- The saved file genuinely contained the new object (confirmed by reopening it fresh).
- `unrealsdk.load_package("GD_Soldier_Streaming_SF")` succeeded (non-`None`).
- `obj dump Char_Soldier.Mesh.Skel_Doppel_Body` in-game **succeeded**; full property dump.
- But `unrealsdk.find_object(...)` and even an unfiltered `unrealsdk.find_all("Object")`
  scan by exact name **both came up empty**; confirmed this isn't a path-syntax issue,
  since the identical call pattern (`find_object("SkeletalMesh", "Char_Soldier.Mesh.Hands_Soldier")`)
  works fine for a real, original object.
- Ruled out via direct comparison against a working object: ObjectFlags (blank on both,
  not a real signal), class mismatch (none), raw Object Exports table metadata (identical
  format/storage pattern), Name Table (single clean entry, no duplicates). `obj garbage`
  and the `obj mark`/`obj markcheck` pair didn't change anything either (the latter pair
  produced no output at all; likely unsupported in this BL2 build).
- Conclusion: a **brand-new, never-referenced object** added this way gets written into
  the package's export table (which is why the file-level tools and `obj dump` can all see
  it) but never gets promoted into the engine's live, registered object graph; nothing in
  BL2's existing code points at it, so it's never actually constructed as a usable
  `UObject`. `obj dump` apparently reads export data more directly/permissively than the
  engine's real `StaticFindObject`/`GObjects` machinery that everything else (including
  actual gameplay code) relies on.

**Fix: don't add a new object; replace an existing, already-referenced one's data
in-place**, keeping its original name/identity. Redid the injection targeting
`Skel_SoldierBody` directly (its own Import icon, not "Import as child" on the Mesh
group), overwriting Axton's body mesh with Jack's while keeping the `Skel_SoldierBody`
name. **This worked immediately**; no console commands needed at all; Axton's model is
visibly Jack's geometry in normal gameplay, confirmed by screenshot (clearly different
silhouette and head shape). Colors looked mismatched (a skin's material applied to Jack's
different UV layout); cosmetic, not a sign of a real problem, and expected until his own
materials/textures get the same in-place-replacement treatment.

**Established technique for the rest of the port:** every asset (head, arms, animsets,
materials/textures) should replace the *existing* corresponding Axton object in-place,
never get added as a new object. Given the extensive live-debugging already done to reach
this, treat this as settled rather than re-litigating it per-asset.

### Head swap: crashes, unresolved

Tried the same in-place-replacement technique on the head; separate package
(`CD_Soldier_Head_Default_SF.upk`, real object name `CD_Heads_Soldier_MainGame\Skel_Soldier000`,
found by checking rather than guessing; heads are a swappable cosmetic system independent
of the main body package, same pattern as Jack's own `CD_Doppel_Head_*` files). Result:
**reproducible fatal crash** on the character customization screen, confirmed independent
of which head skin was equipped beforehand (retested with Default explicitly). Reverted
both attempts (`.upk.broken` / `.upk.broken2` sit next to the restored original in
`CookedPCConsole` if useful for later comparison).

Ruled out: the crash isn't from the material-null step (step 2 of the wizard showed the
exact same single `MaterialInstanceConstant` unresolved reference as the body did, and
that didn't cause a crash there). No crash log available to dig further; this game has no
native UE3 `Logs\Launch.log` (stripped in the shipping build), and the SDK's own logs only
capture Python-level activity, not native engine crashes; a Windows minidump was generated
but we have no debugger tool installed to symbolicate it. Leading theory: something
specific to how a head mesh attaches to the body skeleton via bone socket (heads aren't
their own skeleton root the way a body is), but this is speculation, not confirmed.
Posted to the community Discord along with the mesh-injection findings above; no answer
on this specific part yet. **Head/arms swap is on hold pending that, or someone with
deeper engine-internals knowledge.** Not blocking the rest of the port.

### Skills: retexting technique confirmed working

Axton's skills live in the same `GD_Soldier_Streaming_SF.upk`, under
`GD_Soldier_Skills\<TreeName>\<SkillName>` (trees: `Guerrilla`, `Gunpowder`, `Survival` -
~11 real pickable skills each, ~33 total, close enough to Doppelganger's 35 across his
three trees for a near one-to-one mapping). Each skill's actual mechanics live in a
`BehaviorProviderDefinition`; a hand-built Kismet-style behavior graph, not something we
have tooling or expertise to port from TPS's completely different logic.

**Working approach (hybrid):** keep Axton's existing mechanical behavior for now, but
retext the skill to display as the correct Doppelganger skill; real mechanical porting
happens later, per-skill, via Python hooks (extending the Laser Surplus pattern already
built). Confirmed technique, tested end-to-end on `LaserSight` → `LaserSurplus`:

1. **Not needed, skip:** renaming the object's own internal name (Names tab); this
   doesn't affect the displayed skill name at all. Tried it first, wasted a step: it also
   grows the file's Name Table by the byte-length difference, which the tool explicitly
   warned "might not be supported by the game"; didn't cause a problem in this case, but
   avoid it if there's no reason to touch it.
2. **The actual fix:** the display name and tooltip are separate string *properties*
   directly on the `SkillDefinition` object; `SkillName` and `SkillDescription`; editable
   directly in UPK Explorer's Objects tab. Changed both to Doppelganger's real text (from
   `reference/doppelganger-skills.md`), left `SkillIcon` alone (still shows Axton's laser
   icon; reasonable placeholder; real icon swapping needs JPEXS Flash Decompiler, not set
   up yet). Saved as copy, swapped in; **worked immediately**, confirmed in-game: correct
   name, correct tooltip, no crash.
3. Also confirmed: some skills have a *localization override* in
   `WillowGame\Localization\INT\GD_Soldier_Skills.int` (keyed `[TreeName.SkillName
   SkillDefinition]`, `SkillDescription=...`); but this is optional set-dressing on top of
   the object's own baked-in default, not required. `LaserSight` had no such entry and
   still worked fine editing just the object property.

**Status: all three trees done.** Guerrilla/Gunpowder/Survival all successfully retexted
with Doppelganger's names, descriptions, point costs, and tree placement; confirmed
working in-game, no crashes, across all three trees simultaneously.

### The corruption saga: root causes, for future reference

Getting here took a long debugging detour (multiple boot crashes and Skills-menu crashes
across many hours). Worth recording clearly since it'll matter for every future asset:

1. **Cross-file imports are fundamentally unreliable in UPK Explorer**; every crash this
   session traced back to using the "Import"/"Import as child" wizard to bring an object in
   from a *different* file, whether that was foreign TPS behavior graphs
   (`HighFrequencyTrading`, abandoned) or native BL2 objects moved between two separate BL2
   file copies (re-importing an already-good Guerrilla tree from one file into another -
   also produced corruption, confirming it's the cross-file mechanism itself, not the data).
   **Every success was an in-place edit within a single open file**: property edits
   (`SkillName`/`SkillDescription`), or an object's own "Import" icon replacing its own data
   in place (the mesh swap). Lesson: avoid cross-file imports entirely; do multi-skill work
   in one continuous UPK Explorer session against one file when possible.
2. **`SkillTreeBranchLayoutDefinition` (`Layout_Guerrilla` etc.) contains binary data UPK
   Explorer cannot read or write**; opening one shows "Empty object" with an explicit tool
   warning: *"This object contains 30B of unsupported data. Export/Import might only work
   within this package."* Touching these (via cross-file import, or direct edit trying to
   fix a visual glitch) reliably produced either a cosmetic layout glitch or an outright
   crash. **Fix: never touch `Layout_*` objects at all.** Leave the tree's positional data
   exactly as Axton's original; only rename/retext the individual `SkillDefinition`
   objects sitting in those same original slots. Result: skills render in Axton's original
   grid shape (not Doppelganger's true tree shape) but text/points/placement all work
   correctly and reliably. This is the one open cosmetic compromise from this whole saga.
3. Also found and fixed along the way, real but not the main cause: two duplicate
   `SkillDefinition`-derived objects whose `Class` property had been corrupted to `None`
   (an artifact of repeated edit/save cycles); genuinely broken, correctly identified and
   deleted, but not sufficient on its own to fix the crash (root cause was #2).

### Next steps

1. Reimplement each skill's actual mechanical effect via Python hooks (per the Laser
   Surplus pattern), replacing Axton's original behavior graph logic underneath the
   retexted names; not started beyond Laser Surplus's own placeholder. Numbers currently
   shown in-game are Axton's original values, not Jack's real ones.
2. Community resources for later, not needed yet: **UE-Explorer** (decompiler; for
   understanding `SkillTreeBranchDefinition` if we ever revisit true tree-shape accuracy)
   and **JPEXS Flash Decompiler** (real skill icons, Scaleform/Flash-based; currently
   showing Axton's original icons as placeholders).
3. Fill remaining reference-doc gaps: `SponsoredBy` and `Diversify` still need their real
   `SkillName`/`SkillDescription` text pulled from the TPS package directly (no
   localization entry for either) before they get proper text instead of a leftover Axton
   name.
4. Separately, still pending: bring over Jack's materials/textures (fixes the body's
   cosmetic color mismatch), pull the `Anim_Co_Doppel_*` animsets, retry the head swap
   (parked earlier on an unrelated crash; bone/socket attachment issue, not the
   Layout-object issue found above), and clone Axton's CharacterClassDefinition
   (name/description shown at character select, starting skills).
5. The action skill (Sabre Turret → Digi-Jack summons) remains its own large, separate
   undertaking; a real AI companion pawn/controller rework, not a text or property edit.
   Most of Hero of This Story/Greater Good's real mechanics (per step 1) depend on
   Digi-Jacks existing to reference, so that work and the action-skill rework are linked.

## Action skill research: Sabre Turret → Digi-Jacks

Set up **UE-Explorer** (github.com/UE-Explorer/UE-Explorer, v1.6.2, MSI installer) to read
actual decompiled UnrealScript; needed because the answer to "what spawns the turret"
turned out to require reading compiled class logic, not just data properties.

**Getting BL2 packages to open in UE-Explorer:** it can't read compressed packages
directly ("Compressed packages are not supported"). Fix: Gildor's separate **Unreal
Package Decompressor** tool (`decompress.exe`, from gildor.org/downloads; not the same
tool as umodel, download it separately). Usage:
```
decompress.exe -path="<CookedPCConsole folder>" -lzo -out="<output folder>" WillowGame.upk
```
Produces an uncompressed copy UE-Explorer can open normally. `WillowGame.upk` (in BL2's
own `CookedPCConsole`, ~13MB uncompressed) holds the core native gameplay classes
including character action skills; decompressed copy saved to
`extracted-assets/decompressed/WillowGame.upk`.

**Finding `ScorpioActionSkill`** (Axton's action skill class): opened `WillowGame.upk` →
Classes tab → searched by name. Full decompiled source pulled and read. Key finding:
**the actual turret-spawning logic is native (compiled C++), not UnrealScript.** The class
is declared `native`, several of its functions are explicit `native function` stubs with
no visible body, and `DeployScorpio()`; the function that conceptually "deploys" the
turret; only plays a throw animation and does state bookkeeping; it never actually
constructs anything. `SetInstanceData`/`GetInstanceData` only *receive* a reference to an
already-spawned `DeployableTurretActor` (`ScorpioSpawnedActor = DeployableTurretActor(InstanceData.Object)`)
- the spawn call itself happens in engine-native code we have no access to edit.
**Conclusion: there is no "change what class gets spawned" property or reference to edit,
anywhere, with any tool we have.** Binary-patching the executable is out of scope.

One genuinely reusable finding from this same class: the turret marks itself as friendly
to the player via `Class'Engine.PawnAllegiance'.static.SetParent(ITargetable(MyWillowPawn), ITargetable(ScorpioSpawnedActor))`
- a generic engine-level allegiance API, not turret-specific. This is directly reusable
for a custom companion via Python.

**Real plan: build the Digi-Jack ourselves in Python, bypassing BL2's native turret
system entirely**, rather than trying to reconfigure it:

1. Hook `OnActionSkillStarted` (a normal, hookable UnrealScript function visible in
   `ScorpioActionSkill`'s own source; same pattern already used for `OnActionSkillEnded`
   in the Laser Surplus hook).
2. Spawn our own actor via `unrealsdk.construct_object()`.
3. Call `PawnAllegiance.SetParent()` on it to mark it friendly (confirmed real API, see
   above).
4. Drive its behavior ourselves via Python, since native AI code isn't ours to edit either.

**Researched `WillowAIPawn`** (base class for every AI-controlled pawn in the game, hostile
or friendly; confirmed via class list search, alongside other candidates: `Behavior_AIFollow`,
`Behavior_ToggleNPCAlly`, `WillowSeqAct_AIScriptedFollow` exist as reusable engine
behaviors/utilities, though none of these were dug into in depth yet). Read most of its
decompiled source (very large class, cut off mid-read by tooling limits; more to read if
needed later). Confirmed reusable pieces:

- **`PlayerMaster` / `PlayerMasterPRI`**; built directly into the base class itself, not
  turret-specific. This is the exact mechanism `ScorpioActionSkill` uses
  (`ScorpioSpawnedActor.PlayerMasterPRI = MyWillowPC.PlayerReplicationInfo`); confirms any
  `WillowAIPawn` can be "assigned" to a specific player via this same generic field.
  `UpdatePlayerMaster()` shows the pattern: sets both fields from the pawn's `Owner`.
- **`AIClassDefinition AIClass`**; the main template/config object: default weapon
  (`AddDefaultWeapon()` reads `AIClassDefinition.DefaultWeapon`, spawned through the normal
  item-pool balance system; same system loot uses), turret-vs-mobile flag (`AIClass.bIsTurret`),
  physics/audio/death behavior. This is very likely where a Digi-Jack's "template" would
  need to live; either a new `AIClassDefinition` or a clone of an existing humanoid one.
  Weapon-mimicking the player's *current* gun (not a fixed default) isn't handled by this
  system as-is; would need a Python hook watching the player's equipped weapon and
  updating the companion's inventory to match in real time.
- **`MyWillowMind`** (type `WillowMind`); the actual AI controller/"brain" driving
  movement, targeting, and combat decisions for every AI pawn in the game. Referenced
  everywhere (`NotifyAttackedBy`, `ActivateEventRule`, `CleanSpawnFamily`, etc.) but not
  yet dug into directly; this is where "follow the player and shoot nearby enemies"
  behavior would actually need to be configured or hooked. Not yet researched in depth.

**Read `WillowMind`'s decompiled source; this is the breakthrough.** Found
`OnAIScriptedFollow(WillowSeqAct_AIScriptedFollow Action)`:
```
FollowActor = Action.ToFollow;
FollowMinDist = Action.HoldStillDistance;
FollowMaxDist = Action.CatchupDistance;
bScriptedCanAttack = Action.bCanShoot;
ScriptedStance = Action.Stance;
```
`WillowMind` has **native, built-in support for "follow an actor within a distance range,
optionally attacking while doing so."** Normally triggered by a Kismet sequence action
(used for scripted mission moments, e.g. an NPC escort briefly fighting alongside you) -
but the actual mechanism underneath is just plain controller variables
(`FollowActor`/`FollowMinDist`/`FollowMaxDist`/`bScriptedCanAttack`), settable directly via
Python with no need to trigger any Kismet sequence at all. This is very likely the actual
mechanism to use for "Digi-Jack follows the player and shoots nearby enemies"; a
data-only configuration, not custom AI code.

Also confirmed the exact controller/pawn pairing sequence from `Possess()`:
```
MyWillowPawn = WillowAIPawn(inPawn);
AIClass = MyWillowPawn.AIClass;
MyWillowPawn.UpdatePlayerMaster();
super.Possess(inPawn, bVehicleTransition);
MyWillowPawn.MyWillowMind = self;
CharacterClass = MyWillowPawn.AIClass;
InitializeCharacterClass();
MyWillowPawn.InitializeBehaviorProviders();
MyWillowPawn.PostSpawn();
```
This is essentially the setup checklist for spawning a controlled AI pawn from Python:
spawn pawn → spawn/assign a `WillowMind` controller → possess → this sequence runs.

**Confirmed working end-to-end.** Rather than spawning a new pawn (more complex, not
needed to test the core mechanic), grabbed an already-existing live enemy in the level and
set its existing `WillowMind` controller's `Follow*` properties directly via Python
(`Mods/Doppelganger/test_follow.py`, run via `pyexec`; the in-game console has an
input-length limit that truncates long one-liners, so a file was necessary):
```python
mind.FollowActor = player
mind.FollowMinDist = 150.0
mind.FollowMaxDist = 400.0
mind.bScriptedCanAttack = True
```
**Result: the enemy pawn started following the player in real time.** Confirms the core
"follow the player" mechanic is real and controllable via simple property writes, no
spawning, no native code, no Kismet sequence needed.

Two real bugs hit and fixed along the way, useful for future SDK work in this project:
- `unrealsdk.find_all("WillowAIPawn")` includes dead pawns (no `Controller` once dead) -
  filter with `p.Controller is not None`.
- `unrealsdk.find_all("WillowPlayerController")` includes the class's **default/template
  object** (`WillowGame.Default__WillowPlayerController`) alongside the real live
  controller; filter with `c.Pawn is not None` to get the actual player.

Tested: `bScriptedCanAttack=True` did **not** make the pawn fight for the player; it
just follows, doesn't attack anything. Allegiance was never touched in this test
(`PawnAllegiance.SetParent()` not called), so this is inconclusive on its own; but see
below, this whole line of research may be moot.

### Correction: Digi-Jacks are stationary, not mobile companions

Important correction from the user (who's actually played TPS): **Digi-Jacks don't move
once deployed**; they're stationary, closer in spirit to a turret/sentry than a mobile
following companion. This was **my own unverified assumption**, not something confirmed
by anything we'd actually extracted; none of Doppelganger's skill text we pulled earlier
says "follow," I just defaulted to a generic "companion summon" mental model. Worth
flagging as a reminder to verify gameplay assumptions the same rigorously as everything
else in this project, not just data/technical claims.

**This significantly simplifies the whole action-skill problem.** If Digi-Jacks are
stationary, Axton's existing native turret system; deploy at a fixed point, auto-target
nearby enemies, stay put; may already be mechanically very close to correct. The
`WillowAIPawn`/`WillowMind` mobile-follow research above is still valid, reusable
knowledge (confirmed real, working mechanism) but may not be the right tool for *this*
specific job. The real remaining gap shrinks to: **visual appearance** (turret machine →
Jack-shaped hologram) and **weapon-mimicking** (turret has a fixed weapon; Digi-Jacks
reportedly mimic the player's current gun); not building custom companion AI from
scratch.

**Confirmed: `DeployableTurretActor extends WillowAIPawn` directly**; not a separate,
unrelated actor type. It's the exact same base pawn class already researched above, with
turret-specific effect/damage-threshold properties layered on. This means it has a normal
`Mesh` component reference, same as any other pawn (Axton included).

**Found and swapped the turret's mesh.** `GD_Soldier_Streaming_SF.upk` →
`Weap_SoldierTurret\Mesh\Weap_SoldierTurret` (3974 vertices, 3323 faces, 31 bones, 32
effect-attachment sockets); same in-place-Import technique as the body swap, targeting
`Skel_Doppel_Body`. Before doing this, checked whether Digi-Jacks have their own dedicated
mesh in `Quince_Doppel_Streaming_SF.upk` (they might, since we'd found a separate
`Anim_JackClone` animset); confirmed via the full package listing that only three real
meshes exist there (`Skel_Doppel_Body`/`Skel_Doppel_Head`/`Skel_HJBD_Arms`), no separate
Digi-Jack model. Makes sense: Digi-Jacks are holographic clones *of Jack*, so they reuse
his own body mesh; the separate animset is very likely just different animation *data*
(simpler AI combat loops) applied to that same mesh, not a different visual model.

**Result: confirmed working in-game.** The deployed turret now visually renders as a
standing, stationary, Jack-shaped humanoid figure (screenshot confirmed) instead of the
mechanical turret; and critically, **it still targets and fires at enemies correctly**,
confirming the gameplay logic is fully intact and independent of the mesh swap.

**Known remaining issues, all animation-related (not mechanic-related):**
- No visual rotation to track targets; still fires and makes rotation audio, just doesn't
  visually turn. The turret's original rotation animation was built for its own 31-bone
  mechanical rig; Jack's skeleton doesn't have matching bones for it to drive.
- Appears to "fall over" briefly during the deploy/setup animation, before settling into a
  static idle stance; same root cause, the deploy animation can't correctly pose bones
  that don't exist in the same configuration on the new skeleton.
- The turret's deploy box (thrown before the turret assembles) still shows the original
  visual; very likely a separate static mesh/particle effect unrelated to the
  `SkeletalMesh` that was swapped, not yet investigated.

**Most likely fix for the animation issues:** swap the **animset** too, not just the mesh
- use Jack's own `Anim_Co_Doppel_Base` (or whichever of his animsets is appropriate)
instead of the turret's original animation data, since Jack's real animations reference
bone names that actually match his own skeleton. Ties directly into "pull the
`Anim_Co_Doppel_*` animsets," already on the backlog from earlier; now with a concrete
reason to prioritize it. Materials/textures (the color-mismatch issue from the body swap)
apply here too, and the deploy-box mesh is a small separate loose end.

**Overall: this is now a functional, damage-dealing, stationary companion in-game.** A
genuinely major milestone; the action-skill problem, originally scoped as "build a
custom AI companion system from scratch," turned out to be almost entirely solvable with
the same mesh-reskin technique already proven earlier in the project, once the (corrected)
understanding that Digi-Jacks are stationary was in place. Remaining work is animation
polish and (separately, still unstarted) weapon-mimicking; not core architecture.

## Real mechanics spec (user-provided, from actual TPS gameplay knowledge)

User supplied a corrected, authoritative mechanics writeup for "Expendable Assets"
(`reference/doppelganger-skills.md` territory, effectively) that overrides several of my
own earlier assumptions:

- **No weapon-mimicking.** Digi-Jacks fire fixed homing wrist-laser blasts, not a copy of
  the player's equipped weapon (some skills change this, e.g. `Diversify` → shotgun laser,
  `On My Mark` → throws the player's grenade once). My earlier "weapon-mimicking" framing
  in this doc was wrong; corrected here.
- **Two clones, not one**, alive at once; hard cap, no skill raises it.
- **Core loop is decay + auto-respawn, not "deploy and it stays until killed."** Clones
  passively drain their own HP every tick regardless of combat, and die from that alone if
  nothing else kills them first. Whenever a clone dies (self-decay, enemy damage, or the
  leash; see below), a replacement spawns immediately next to the player.
- **Leash, not follow.** Clones are stationary and never pathfind/chase; if the player
  moves too far too fast, the current clone self-destructs and a fresh one appears at the
  player's new position. This looks like "following" but is actually destroy-and-respawn.
- **Clone kills don't count as player kills by default**; only the `Leadership` capstone
  routes clone kills into the player's kill-skill triggers.
- Duration 40s / cooldown 40s, confirmed safe to use as-is. HP decay rate, leash distance,
  clone base HP/damage, and early-end cooldown refund % are explicitly *not* reliably
  documented anywhere; must be tuned empirically in-game, not hardcoded from a wiki guess.
- User explicitly said not to worry about which existing Axton skill got renamed to what
  during the earlier skill-tree retext pass (e.g. any hardcoded native reference like
  `ActionSkill_Scorpio`'s presumed `Gemini`/second-turret check pointing at whatever skill
  now displays as something else); not a concern worth spending time on.

### Functionality-first pivot

User explicitly deprioritized textures/animations/models in favor of action skill
*functionality*; the deploy-box visual, turret rotation, and fall-over-on-deploy issues
documented above are parked, not abandoned.

**Resolved: the "second turret" lead paid off.** User pulled the actual decompiled
`ScorpioActionSkill` source in UE-Explorer. Full picture:

```
var DeployableTurretActor ScorpioSpawnedActor;
var DeployableTurretActor GeminiSpawnedActor;
var WillowProjectile ActiveProjectile;
var(Skills) const SkillDefinition GeminiSkill;

simulated function StartActionSkillActiveAbility(...)
{
    ...
    if (GeminiSkill != none
        && skillManager.GetActiveSkillForInstigatorByDefinition(MyWillowPC, GeminiSkill).GetGrade() > 0
        && GeminiSpawnedActor == none && MyWillowPC != none && !MyWillowPC.bThrowingGrenade)
    {
        DeployScorpio();
    }
}

simulated function DeployScorpio()
{
    if (((ScorpioSpawnedActor == none) || GeminiSpawnedActor == none) && ActiveProjectile == none)
    {
        ... // native spawn happens here; result comes back through SetInstanceData
    }
}

function NotifySkillActorDied(Actor SkillActor)
{
    if (SkillActor == GeminiSpawnedActor) RemoveInstanceData('Gemini');
    else if (SkillActor == ScorpioSpawnedActor) RemoveInstanceData('Scorpio');
    if (GeminiSpawnedActor == none && ScorpioSpawnedActor == none && MyWillowPC != none
        && MyWillowPC.PlayerSkillTree != none)
    {
        MyWillowPC.ServerDeactivateSkill(MyWillowPC.PlayerSkillTree.GetActionSkill());
    }
}
```

**`DeployScorpio()` is a generic "fill whichever turret slot is empty" function, not a
"spawn the first/second turret" function.** The only place vanilla gameplay gates the
second slot behind the `Gemini` skill's grade is in `StartActionSkillActiveAbility`; a
check that lives *outside* `DeployScorpio()` itself. So instead of forcing a skill grade
(the original plan), **we just call `skill.DeployScorpio()` directly from Python and skip
the gate entirely.** Since the same function fills *whichever* slot is open, this one call
uniformly covers both "spawn the 2nd clone at activation" and "respawn a replacement after
any death"; no hand-rolled `unrealsdk.construct_object()` spawn needed after all, the
"Real plan" fallback from earlier in this doc turned out to be unnecessary.

One real hazard visible in the source: `NotifySkillActorDied()` auto-deactivates the whole
action skill if both `ScorpioSpawnedActor` and `GeminiSpawnedActor` are `none` at the same
time. Since our own decay/leash logic is what kills clones now, it must never empty both
slots in the same tick, or the skill would end early; 40s duration should hold regardless
of how many times clones cycle through.

**Implemented (untested in-game yet): full decay + leash + respawn loop.**
`Mods/Doppelganger/digijack.py`, wired into `__init__.py`:
- Hooks `OnActionSkillStarted`/`OnActionSkillEnded` to capture the `ScorpioActionSkill`
  instance itself (not just the player controller; needed to read
  `ScorpioSpawnedActor`/`GeminiSpawnedActor` and call `DeployScorpio()`/
  `NotifySkillActorDied()` directly) and arm/disarm the tick loop.
- Hooks `WillowGame.WillowPlayerController:PlayerTick`, throttled to a 0.5s accumulator,
  to: decay each live tracked clone's `Health`, leash-kill any clone beyond
  `LEASH_DISTANCE` from the player, guard against killing both in the same tick, and call
  `DeployScorpio()` whenever a slot is open (covers both initial double-spawn and every
  later respawn uniformly).
- On a kill (decay or leash), calls `skill.NotifySkillActorDied(c)` explicitly rather than
  relying on a bare `Health = 0` write to get noticed and routed there on its own; this
  was flagged as an untested assumption previously; driving the bookkeeping call directly
  removes that uncertainty for the *bookkeeping* side (slot clearing, respawn unlock).
- `HP_DECAY_PER_SEC` and `LEASH_DISTANCE` are explicit placeholders pending in-game tuning,
  per the spec's own caution against hardcoding these from guesses.
- **Still open / to verify in-game**: does `Health = 0` alone make the pawn *visually* die
  properly (ragdoll/despawn/death fx), or does it just sit there as an inert corpse since
  we're bypassing the normal `TakeDamage` chain? This is the one remaining piece of the old
  concern; now purely cosmetic/secondary (the game-logic bookkeeping is handled
  explicitly regardless), so it's fine to test and iterate on rather than block on.
- Not yet implemented: homing wrist-laser attack (still fires the turret's original
  weapon), `Diversify`/`On My Mark`/`Leadership` kill-skill-routing and other skill-tree
  modifiers from the spec; deliberately out of scope for this first functional pass.

### Two real bugs hit getting `digijack.py` running at all

**Bug 1; two separate copies of the mod exist on disk.** This project's
`Mods/Doppelganger/` (where all edits happen) is *not* what the game loads; BL2
loads from `<BL2 install>/sdk_mods/Doppelganger/`, a separate, independent copy.
Editing files here and restarting the game does nothing until they're also copied to the
live `sdk_mods` folder. Cost a full debugging cycle (restart, check console, "still
nothing") before this was caught by directly diffing the two folders. **Going forward:
any edit to files under `Mods/Doppelganger/` must be copied to
`sdk_mods/Doppelganger/` before testing in-game**; a symlink would remove this step
but hasn't been set up yet (open question, not yet decided).

**Bug 2; `build_mod()`'s hook auto-discovery doesn't cross module boundaries.**
Read the actual `mods_base` source (unpacked from `sdk_mods/mods_base.sdkmod`, a zip
archive) to confirm: `build_mod()` finds hooks by calling `inspect.getmembers()` on the
*calling* module only (`__init__.py`) and picking out `HookType` instances directly in its
namespace. `from . import digijack` binds the name `digijack`; a module object; into
`__init__.py`'s namespace; it does not expose the individual `@hook`-decorated functions
living inside `digijack.py` as top-level attributes there, so they were never found, never
enabled, and never fired, silently, no error anywhere. This is why the Laser Surplus hook
(defined directly in `__init__.py`) kept working throughout while every hook in
`digijack.py` stayed completely dead regardless of restarts or file syncing.
**Fix: pass every hook explicitly via `build_mod(hooks=(...))`** rather than relying on
auto-discovery once a mod's code is split across multiple files; done in `__init__.py`,
now explicitly listing `_on_action_skill_ended` plus all three `digijack` hooks. General
lesson for this project going forward: **any future multi-file split needs the same
explicit `hooks=` treatment**, auto-discovery only ever covers `__init__.py` itself.

**Bug 3; `UObject` equality (`==`) is not reliable for identity comparison.** With bugs
1 and 2 fixed, hooks finally fired (`heartbeat: PlayerTick firing` and
`action skill started; digi-jack lifecycle armed` both confirmed in-game), but the tick
loop still never actually ran its body; heartbeat showed `_active=True, _pc_match=False`
every single time. The `_on_tick` hook was gating on `obj != _pc`, comparing the
`WillowPlayerController` currently ticking against the one captured earlier via
`obj.MyWillowPC` in `_on_started`; these should be the exact same underlying object in
singleplayer, but `==` returned `False` regardless. Root cause not fully dug into (likely
`UObject.__eq__` isn't overridden to compare the underlying native pointer, so Python falls
back to identity-per-wrapper-instance); worth remembering for any future code that tries
to compare two separately-fetched `UObject` references. **Fix: dropped the equality check
entirely**; singleplayer only ever has one real ticking player controller, so gating on
`_active` alone is sufficient. **General lesson: don't compare two `UObject` handles with
`==` expecting identity semantics; untested/unreliable in this SDK.** If a future feature
genuinely needs to tell two objects apart, compare `.Name` (unique per instance) instead.

**Bug 4; `obj.MyWillowPC` reads back `none` inside a PRE-hook on `OnActionSkillStarted`.**
With bug 3 fixed, the tick loop still silently did nothing (`_accum` stuck at exactly
`0.0` forever, confirmed by adding it to the heartbeat log). Traced to `_pc` itself being
`None`; `obj.MyWillowPC` isn't populated yet at the point our hook fires, almost certainly
because it only gets set inside `super.OnActionSkillStarted()`'s own native body, which
hasn't run yet when a PRE-hook (the default `@hook` type) intercepts the call. **Fix**:
the decompiled signature (`OnActionSkillStarted(WillowPawn TheWillowPawn, Controller
TheController, ...)`) already hands us the controller directly as a function argument -
read `args.TheController` instead of `obj.MyWillowPC`. Confirmed working: `_pc` now
resolves to the real `WillowPlayerController`, `_accum` climbs normally, and
`_tick_lifecycle()` finally runs every 0.5s as intended.

**Bug 5; calling `DeployScorpio()` every tick re-triggers the throw animation before it
can ever resolve.** Once the tick loop actually ran, the player got stuck perpetually
replaying the turret's throw-out animation, with `ScorpioSpawnedActor`/`ActiveProjectile`
staying `none` forever. Root cause: `DeployScorpio()`'s own body only plays a throw
special-move animation (`PlayThrowAnimation()` → `SMComponent.Play(ThrowScorpioSMD)`); the
actual spawn resolves asynchronously, natively, sometime after, presumably as that special
move completes. Calling `DeployScorpio()` again every 0.5s (our original "keep slots
filled" logic) restarted that special move before it ever got the chance to finish and
resolve into `SetInstanceData('ActiveProjectile', ...)` /
`SetInstanceData('Scorpio', ...)`. **Fix**: added `DEPLOY_RETRY_COOLDOWN = 5.0` seconds -
`_tick_lifecycle()` now only calls `skill.DeployScorpio()` if that long has passed since
the last attempt, giving the throw animation room to actually complete.
`_time_since_deploy_attempt` starts at 0 (not "ready") when the skill arms, so the native
automatic first deploy also gets a full cooldown window undisturbed before our own retry
logic would ever attempt a redundant call. Not yet confirmed in-game whether 5s is the
right number; pure guess pending an actual timed observation of how long the vanilla
throw+deploy sequence takes. **Confirmed working**: with this fix, both slots filled in
(`Scorpio=DeployableTurretActor_0`, `Gemini=DeployableTurretActor_1`) and the throw
animation completed normally; no more getting stuck.

**Bug 6; `DeployableTurretActor` has no plain `.Health` property.** Reading `.Health`
raised `AttributeError` in-game. Rather than guess a replacement name blind, used
`dir(obj)` directly from Python (confirmed `UObject.__dir__()` lists real UE fields, not
just Python attributes; see `.stubs/unrealsdk/unreal/_uobject.pyi`) to print every
attribute name containing `"health"` the instant the error was caught, avoiding the need
to race the console trying to `obj dump` a turret that dies and gets replaced within
seconds of real combat. Confirmed: no `Health` field at all, but a `GetHealth()`/
`SetHealth()` function pair exists (Gearbox's usual attribute-based health system for
anything that interacts with resistances/shields, rather than a raw int field). **Fix**:
`digijack.py` now calls `c.GetHealth()`/`c.SetHealth(x)` instead of reading/writing
`.Health` directly; same calling convention already proven for `skill.DeployScorpio()`
and `skill.NotifySkillActorDied()`. **General lesson for this project**: when a property
read raises `AttributeError` on an unfamiliar Willow class, `dir(obj)` from Python is a
faster and non-racy alternative to `obj dump` in console for narrowing down the real name
- especially for anything that dies/respawns quickly enough to make console commands miss
the window.

**Also observed, unprompted, while debugging the above**: real enemy combat damage
(an "Impact Rifleman" shooting the turret) already killed a tracked clone and the
`DeployScorpio()` retry logic correctly refilled the slot once its cooldown elapsed -
confirming the "respawn on death" half of the spec works via the game's own native
death-handling path, independent of whether our own decay logic is functioning.

**Bug 7; `GetHealth()` operates on a vastly different scale than expected.** With the
`GetHealth()`/`SetHealth()` fix in place, the tick log finally showed real numbers; but
the value was ~6,944,824 on a level 31 character, decrementing by exactly 1.0 per tick
(matching `HP_DECAY_PER_SEC=2.0 * TICK_INTERVAL=0.5` precisely; the math itself was
correct). At that scale, draining to 0 via a flat `2.0`/sec would take **weeks**, making
decay completely imperceptible in practice. **Fix**: switched to
`HP_DECAY_PERCENT_PER_SEC = 0.10`, computing actual decay as
`GetMaxHealth() * HP_DECAY_PERCENT_PER_SEC * TICK_INTERVAL` each tick; a full-health
clone now drains in ~10 seconds (itself just a placeholder pace, needs in-game feel-tuning
like everything else in this section) regardless of whatever huge internal scale this
particular attribute uses. **General lesson: don't assume any Willow attribute-based stat
(anything behind a `Get*()/Set*()` pair rather than a plain property) is a "normal-sized"
number; always print and sanity-check the actual value in-game before picking a rate to
apply to it.**

### Round 2 of user feedback after the lifecycle loop first ran successfully

Three issues reported after actually playing with the working decay/leash/respawn loop:

1. **A decayed/leashed clone's corpse stays there forever.** Root cause: we only call
   `SetHealth(0)` + `skill.NotifySkillActorDied(c)`; the latter is pure `ScorpioActionSkill`
   bookkeeping (clearing its slot pointer), not an actual death trigger on the pawn itself.
   We're bypassing the normal damage/`TakeDamage` chain entirely, so nothing ever tells the
   pawn to ragdoll/despawn. **Attempted fix**: `HandleHealthDepleted()` showed up in the
   `dir(c)` health-property dump from Bug 6 and sounds like the real "health hit zero, now
   die" trigger; now called (with a `dir()` fallback search for death/kill/destroy-named
   members if it raises `AttributeError`) right after `SetHealth(0)`. **Not yet confirmed
   in-game** whether this actually fixes the corpse, or what the fallback search turns up if
   not.
2. **Duration measured at ~24s in-game, not the spec's 40s.** This is a leftover from
   reusing Axton's original Sabre Turret `SkillDefinition`/grade values wholesale during the
   skill-tree retext, not something `digijack.py`'s own logic controls. Rather than risk
   another UPK edit (the whole earlier skill-tree corruption saga was about avoiding exactly
   that), tried overriding it from Python instead: the decompiled
   `StartActionSkillActiveAbility` signature has a float parameter literally named
   `ActionSkillDuration`, suggesting the base `ActionSkill` class tracks a same/similarly
   named property. `_on_started` now does a `dir(obj)` search for `"duration"` (logged for
   visibility) and tries `ActionSkillDuration`/`SkillDuration`/`Duration` in turn, setting
   whichever one exists to `40.0`. **Not yet confirmed in-game** whether any of these names
   actually exist or whether setting one this way (at PRE-hook time, before
   `super.OnActionSkillStarted()` runs) actually takes effect for that activation.
3. **Both clones should appear together at activation, not one 5 seconds after the other.**
   `DEPLOY_RETRY_COOLDOWN=5.0` (chosen only to be "safely large enough" to avoid Bug 5's
   stuck-throw-animation loop) was overly conservative, delaying the 2nd clone's *initial*
   spawn by a very noticeable margin instead of it appearing alongside the first. Tightened
   to `2.0`; **not yet confirmed in-game** whether this is still safely above whatever the
   real throw-animation resolve time is, or whether it reintroduces the Bug 5 stuck-throw
   loop. If it does, needs to go back up (or ideally, replaced with an actual signal for
   "the throw resolved" instead of a guessed flat cooldown, if one can be found).

### Round 2 test results and follow-up fixes

Tested the three attempts above:

1. **Corpse fix**: no visible change; clone still doesn't disappear. Added a success-path
   log (`{c}.HandleHealthDepleted() called without error`) so the next test can tell whether
   the function runs without error but just doesn't trigger visible death, versus hitting
   the `AttributeError` fallback; that distinction wasn't captured this round.
2. **Duration fix**: `dir()` search for `"duration"` came back **completely empty**; none
   of `ActionSkillDuration`/`SkillDuration`/`Duration` exist on this object at all, so the
   real duration value must live elsewhere (`SkillDefinition` grade data, a differently
   named field, or computed rather than stored); not a simple property override.
   **Broadened the search**: `_on_started` now scans `dir(obj)` for `"duration"`, `"time"`,
   `"active"`, and `"cooldown"` as separate keyword passes, logged individually, to gather
   more candidates in one shot next test rather than guessing more names blind.
3. **Simultaneous spawn**: closer than the original 5s gap, but still visibly staggered -
   user wants both spawned from what feels like one throw. Root cause of the remaining gap:
   `DEPLOY_RETRY_COOLDOWN` was a flat guessed wait with no relation to how long a throw
   actually takes to resolve. Confirmed in-game that `skill.ActiveProjectile` reliably
   reflects "a throw is in flight" (it showed a real `WillowProjectile` reference, then
   cleared back to `None` exactly as the slot filled); so **replaced the flat cooldown
   with a reactive check**: retry as soon as `ActiveProjectile is None` (the real "previous
   throw resolved" signal), using a small `MIN_DEPLOY_RETRY_GRACE=1.0`s only as a safety
   floor against retrying in the brief window before `ActiveProjectile` gets set in the
   first place. Should make the 2nd clone appear as soon as the game genuinely allows,
   rather than after an arbitrary guessed delay; not yet confirmed in-game. A literal
   single-throw-spawns-both-clones effect isn't achievable through `DeployScorpio()` at all
   (each call is one throw → one spawn); getting closer than "as fast as two consecutive
   throws can resolve" would require abandoning the native spawn path for a hand-built
   `unrealsdk.construct_object()` duplicate (the original "Real plan" fallback from early
   in this research); a much bigger lift, not undertaken yet.

**Bug 8; cross-tick both-slots-empty race ends the skill early.** Playtest hit this
directly: `Scorpio` decayed to death and its slot went to `none` (a `DeployScorpio()` retry
already in flight, throw not yet resolved); before that throw landed, `Gemini` *also*
decayed to 0 in a later tick. At that moment both slots were `none` simultaneously →
`NotifySkillActorDied()`'s auto-deactivate condition fired → the whole action skill ended
early, exactly contradicting the spec ("at most 2 alive... but never [ends] because of
this; runs the full duration regardless of cycling"). The existing `killed_one_this_tick`
guard only covered two clones dying *in the same tick*; it didn't cover one already being
mid-respawn (empty slot, throw not yet resolved) when the other separately decays out in a
later tick. **Fix**: `_tick_lifecycle()` now snapshots which clone occupies the *other*
slot at the start of each tick (`other_slot_occupant`), and a clone is only allowed to
actually finalize a death if that other slot currently holds a live clone. Otherwise it's
held at 1 HP and re-checked next tick, once the other slot has refilled. Combined with the
existing same-tick guard, this should make it structurally impossible for our own
decay/leash logic to ever empty both slots at once; not yet confirmed in-game.

**Duration search came back empty-handed via live Python properties.** Broadened
`dir(obj)` scan for `"time"`/`"active"`/`"cooldown"` turned up a lot of generic timer
machinery (`ActionSkillTimers`, `SetTimer`/`GetRemainingTimeForTimer`,
`ActiveSkillMeaningfulCompletionTime`) but nothing resembling a flippable "duration in
seconds" field. Conclusion: duration is very likely pulled from the `SkillDefinition`'s
`GradeUpgrades` array (the same per-grade scaling data every BL2 skill uses) by native code
at activation time, not stored as a settable property on the live `ActionSkill` instance.
**Next step, not yet done**: check the Sabre Turret's `SkillDefinition` in UPK Explorer for
a `Duration`/`Cooldown`-named `GradeUpgrades` entry; the same proven-safe in-place-edit
technique already used for `SkillName`/`SkillDescription` earlier in this project, rather
than continuing to guess live object property names from Python.

**Duration found and fixed via UPK Explorer, not Python.** User opened `Skill_Scorpio`
(the `SkillDefinition`, not the `ScorpioActionSkill` class instance) directly and found
`InitialDuration = 24`; an exact match for the measured ~24s, confirming this (not
anything on the live `ActionSkill` object) is the real source. Set to `40` via the same
proven in-place-edit technique already used for `SkillName`/`SkillDescription`. No
`Cooldown` field visible on the same screen; may live inside one of the 4
`SkillEffectDefinitions` items instead; not yet checked, not blocking.

**Bug 9; Bug 8's fix didn't cover real combat deaths.** Tested Bug 8's per-tick
"don't finalize a kill unless the other slot is occupied" guard: the skill *still* ended
immediately when both clones died at the same time. Root cause: that guard only wraps our
own decay/leash-triggered kills inside `_tick_lifecycle()`; it has no effect when the
game's own native combat/damage system kills both clones directly (e.g. an explosion or
enough enemy fire hitting both at once), since that death path never goes through our
Python tick loop at all, only through the engine's own `TakeDamage` → death →
`NotifySkillActorDied()` chain.

**Fix: intercept `NotifySkillActorDied()` itself**, rather than trying to prevent the
triggering condition from ever occurring. It's a normal (non-native) UnrealScript function
per the decompiled source, so it's hookable and blockable regardless of who/what triggers a
clone's death. New hook `WillowGame.ScorpioActionSkill:NotifySkillActorDied` in
`digijack.py` (`_on_skill_actor_died`) now runs on *every* call to this function; ours or
the game's own; manually replicates its slot-clearing job
(`obj.RemoveInstanceData('Gemini'/'Scorpio')` depending on which spawned actor died) and
then unconditionally returns `Block`, preventing the real function (and its
both-slots-empty auto-deactivate check) from ever running at all. This should make it
structurally impossible for *any* death path; ours or the native combat one; to end the
skill early; the skill should now only end from its own duration/cooldown or the player
releasing it. **Not yet confirmed in-game.**

**Reminder applied**: per the Bug 2 lesson, this new hook was added to `__init__.py`'s
explicit `hooks=(...)` list (`digijack._on_skill_actor_died`); easy to forget again since
hooks defined in `digijack.py` never auto-register just by existing there.

## Round 3: full 40s duration confirmed, two remaining asks

After deploying the `InitialDuration=40` UPK edit to the live game directory (it had only
been saved to a copy in `extracted-assets/`, same class of "edited the wrong file" mistake
as the mod-folder sync issue earlier; caught because the user asked "did you not swap in
the new file") and the `_on_skill_actor_died` interception, the skill now runs its full
duration regardless of how clones cycle. Two things remain:

1. **Corpse still persists** after `HandleHealthDepleted()`; confirmed it ran without
   error but didn't make the corpse disappear (we're bypassing the normal damage chain
   entirely, so whatever internal state that function expects isn't there). **Fix**: call
   `c.Destroy()` directly instead; unconditionally removes the actor from the world, no
   dependency on reverse-engineering the "real" death sequence. Thematically fits better
   too (a digi-clone should wink out of existence, not fall over dead). Not yet confirmed
   in-game.
2. **User's stated ideal**: clones should summon/digistruct in place, with no throw
   animation or thrown box at all; not just a faster/synced version of the existing throw.
   Asked the user to choose between (a) trying to shrink/hide `ThrowScorpioSMD`'s animation
   via the same proven UPK-edit technique, cheap but might only reduce rather than eliminate
   it, since the native spawn is very likely triggered by that special move completing, or
   (b) building a full custom Python spawn path, bypassing `DeployScorpio()`/the throw
   entirely. **User chose (b)**; the bigger, more thorough option.

### Building a custom spawn path (in progress)

This revives the original "Real plan" fallback from early in this doc's Action Skill
research section (construct a pawn via `unrealsdk.construct_object()`, mark it friendly via
`PawnAllegiance.SetParent()`, drive it via a `WillowMind`-style controller); abandoned at
the time once `DeployScorpio()`'s dual-slot support was discovered, now needed after all
since the ask is specifically "no throw at all," not just "faster."

Rather than write this blind, added a one-time diagnostic (`_dump_reference_turret()` in
`digijack.py`, fires once the first time any clone exists) that captures everything needed
before disabling the native path: the native-spawned turret's `Controller`/
`Controller.Class` (need to know the real controller class to replicate, may not be generic
`WillowMind`; turrets might use a specialized stationary-AI controller subclass), `AIClass`
and `Mesh` (template data), `Location`/`Rotation`/`PlayerMasterPRI`, plus `dir()` scans on
both the controller (for `Possess`/`Spawn`-related functions) and the pawn (for
`Spawn`-related helpers) to find the right calling convention. **Not yet run**; next step
is to trigger the action skill once more with this diagnostic in place, read the dump, then
design the actual construct/possess/allegiance sequence from real data instead of guessing.
Only once that works should `DeployScorpio()` get permanently blocked (via a new PRE hook
returning `Block` unconditionally) to fully remove the native throw path.

**Reference dump results**: `Controller` is a plain `WillowMind` (confirmed generic, not a
turret-specific controller subclass). `Class.ClassDefaultObject.AIClass` came back `None`
- confirming `AIClass` is **not** a compile-time class default, it's assigned per-instance
during the native spawn (to `AIClassDefinition'GD_Scorpio.Character.CharClass_Scorpio'`,
read straight off the live reference instance). `SpawnDefaultController` and `Spawn` both
exist and are callable.

**Implemented `_spawn_clone(skill, slot)`** in `digijack.py`: `player.Spawn(DeployableTurretActor, ...)`
directly (no throw), explicitly sets `AIClass` to the value found above (since it's not a
class default), calls `SpawnDefaultController()` to create+possess an AI controller the
same way the native path does, sets `PlayerMasterPRI`/`bHideInfoOnHud`, calls
`PawnAllegiance.ClassDefaultObject.SetParent(player, new_pawn)` to mark it friendly, and
assigns the result directly into `skill.ScorpioSpawnedActor`/`GeminiSpawnedActor`.
Every step wrapped in its own try/except with a full traceback logged on failure, so a
partial failure is diagnosable rather than an opaque crash.

**Staged rollout, not a full swap**: only the *refill* path (`_tick_lifecycle`'s "open slot"
logic) was switched to call `_spawn_clone()`; the very first clone at activation still goes
through the native `DeployScorpio()` throw (triggered automatically inside
`OnActionSkillStarted`, before any of this code runs). This is deliberate: if the custom
spawn path has problems, there's still a known-working path for at least one clone, rather
than risking total spawn failure. `DeployScorpio()` itself is not blocked yet; that's the
next step, only once `_spawn_clone()` is confirmed reliable. **Not yet tested in-game.**

**First in-game test: spawn/AI/allegiance all working, but invisible.** Backend fully
functional; `Spawn()` succeeds, `SpawnDefaultController()` correctly assigns a `WillowMind`,
`PlayerMasterPRI`/`PawnAllegiance` didn't error, and the decay/respawn loop kept cycling
through custom-spawned actors indefinitely exactly as designed. But the reference dump (this
run happened to capture one of our *own* custom spawns) showed `Mesh = None`; the pawn has
no mesh component at all, making it completely invisible. Explains the user's report of
"only one clone ever spawns": the first (native-throw) clone is visible as always, every
custom-spawned replacement after it is functionally alive but invisible, so visually it
looks like nothing replaces the first one. **Fix attempted**: `Spawn()` was called with no
`ActorTemplate` (passed `None`); likely the reason no default components got instanced.
Now passes a template: an existing live clone (whichever slot is occupied, guaranteed
correct `Mesh`) if one exists, otherwise `DeployableTurretActor`'s class default object.
**Not yet confirmed in-game.**

**Second in-game test: mesh fix worked, three new issues surfaced.** Custom-spawned
clones are now visible for the first time; confirms the mesh/template fix. New reports:
custom-spawned clones float (not grounded), have no health bar, and two appeared close
together after the first clone died (read as "simultaneous", though the refill logic only
fills one empty slot per tick with a full `MIN_DEPLOY_RETRY_GRACE` reset between attempts -
most likely both slots were empty at once after the first death and got filled ~1s apart,
perceived as instant rather than a real double-spawn bug; not yet independently confirmed).

- **Floating fixed (attempted)**: `player.Location` is the center of the collision capsule,
  not the feet; spawning at that exact Z put the clone floating roughly chest-height off
  the ground. Now subtracts `player.CylinderComponent.CollisionHeight` (with an untested
  44.0 fallback guess if that property doesn't exist) to approximate ground level.
- **No health bar**: `bHideInfoOnHud=False` is already being set, same as native spawn, so
  the health bar UI must be registered somewhere else too. Added a `dir()` scan for
  `healthbar`/`hud`/`infoonhud`-named members on the spawned pawn to find the real
  mechanism next test, rather than guessing blind.

Both fixes/diagnostics **not yet confirmed in-game.**

**Bug 10; using a live actor as `Spawn()`'s `ActorTemplate` kills it.** Third in-game
test: user reported behavior looked unchanged from before this whole rewrite. Log analysis
found why; a serious, reproducible side effect: every time `_spawn_clone()` used the
*other* live clone as its `Spawn()` template (to get a correct `Mesh`), that other clone's
health got zeroed and it died immediately afterward, regardless of its actual decay state.
Confirmed twice in the same log (`DeployableTurretActor_1` died right after being used as
`_2`'s template; `_2` died right after being used as `_3`'s template); a genuine engine
side effect of passing a live, actively-simulated Pawn as `ActorTemplate`, not a bug in our
own decay logic. This created a cascading kill-and-respawn loop that looked, from the
outside, similar to the churn the mesh-fix was supposed to eliminate; explaining "behavior
seems entirely the same as before."

Presented the user with three options: push further into manual component construction, fall
back to shrinking the native throw instead, or accept invisible clones for now and move on.
**User chose to keep pushing.**

**Fix**: never use a live actor as `Spawn()`'s `ActorTemplate` again; always use
`DeployableTurretActor`'s class default object there (confirmed side-effect-free, since
nothing "lives" to be harmed). Since the CDO's own `Mesh` is `None` (confirmed earlier),
this alone still leaves clones invisible; so a `SkeletalMeshComponent` is now built
separately, at the *component* level rather than the whole-actor level:
`_cache_mesh_component_if_needed()` grabs a real `Mesh` component reference from any
currently-live clone once (called every tick, cheap no-op once cached; the very first
clone still comes from the native throw, so it should have a valid `Mesh` to seed this from
before anything can happen to it), then `_spawn_clone()` calls
`unrealsdk.construct_object("SkeletalMeshComponent", new_pawn, "Mesh", 0, cached_component)`
using that cached reference as the template; a component-level `construct_object()`,
untested whether it carries the same live-template side effect `Spawn()` had (expected not
to, since nothing is being "spawned" as a live actor here, but not yet confirmed); assigns
it to `new_pawn.Mesh`, and tries `new_pawn.AttachComponent(new_mesh)` to actually register it
(with a `dir()` fallback search for `attach`/`component`-named members if that function
doesn't exist). **Not yet tested in-game**; this is the least-proven part of the whole
night's work; expect it may need another round or two given how many small gaps have shown
up in each previous attempt.

**Result: hard engine crash.** Confirmed the risk flagged when this path was chosen; the
game crashed with a native fault (raw engine stack trace, no Python traceback, nothing
catchable) the moment `_spawn_clone()`'s new mesh-construction code ran for the first time
(refilling the Scorpio slot after the first clone's death). Implicates either
`construct_object("SkeletalMeshComponent", ..., template_obj=<live, already-attached
component>)` or `AttachComponent()` on an already-spawned, already-ticking pawn; most
likely conclusion: this engine does not safely support attaching/replacing a Pawn's Mesh
component after the fact, only at initial construction. **Pulled the mesh-construction code
out entirely** (reverted to no mesh at all on custom spawns) to stop risking further
crashes; this is now the live, deployed state. Custom-spawned clones are functionally
correct (targeting, decay, respawn, allegiance, no more cascading kills) but invisible
again, same as right before the component-construction attempt.

This crash is a materially bigger signal than anything else hit tonight; every previous
bug was recoverable (a traceback, a log line, a graceful failure); this one wasn't.
Re-raised the three-way choice from earlier with the user, now with this new information in
hand, rather than unilaterally picking a direction.

**User chose to try once more, avoiding the specific thing that crashed**: instead of
attaching a component to an already-live pawn, do the mesh setup on an object that's never
brought to life in the first place. New `_get_mesh_template()`: builds (once, cached) a
throwaway `DeployableTurretActor` via `construct_object()` directly; critically, **never**
`Spawn()`'d, meaning never possessed, ticked, or registered with the level, unlike either
prior crash point; assigns it a real `Mesh` component (built the same
`construct_object("SkeletalMeshComponent", ...)` way as before, but this time on an object
that was never live to begin with), and uses *that* holder as the real `Spawn()` call's
`ActorTemplate`. This is really just the class-default-object pattern already proven safe
all night (the CDO is itself a `construct_object()`-only, never-`Spawn()`'d instance) -
just with a `Mesh` added onto an equivalent throwaway object before using it as a template.
**Not yet tested in-game**; reasoned to be safer than either prior attempt, but this is
still genuinely new ground.

**Result: mesh fix confirmed working, no crash, but two new bugs found.** Good news first:
the never-`Spawn()`'d template holder worked exactly as reasoned; custom-spawned clones
got real `Mesh` values (`SkeletalMeshComponent_183`/`_184` etc.) and the game stayed stable
through a full decay/respawn cycle. No crash.

**Bug 11; race condition with the still-unblocked native first-throw.** A second test
showed the *first* clone getting filled by our custom spawn (`Mesh=None`, no cache existed
yet) while the *native* throw's turret ended up in the Gemini slot instead
(`hp=6944824`, real mesh). Root cause: switching refills from `DeployScorpio()` to
`_spawn_clone()` dropped the `skill.ActiveProjectile is None` check, which was still needed
as a guard against the native automatic first-throw (never blocked, still fires inside
`OnActionSkillStarted`); not just against our own retries as originally reasoned. Our
refill logic saw "Scorpio empty" while the native throw was still mid-flight and jumped in
with a competing custom spawn, stomping the native throw's eventual slot assignment; it
fell through to Gemini per `DeployScorpio()`'s own "assign to whichever's still open" logic.
**Fix**: re-added `and skill.ActiveProjectile is None` to the refill gate.

**Bug 12; custom-spawned clones have wildly under-scaled health.** A freshly `Spawn()`'d
pawn's default health (~100) is nowhere near a native-spawned turret's scaled value
(millions, presumably computed by native code from player level/game stage that we never
call); meaning any custom-spawned clone would get one-shot by real combat damage almost
instantly, regardless of the decay system. **Fix**: `_cache_reference_values_if_needed()`
(renamed from the mesh-only version) now also caches a real max-health value from any live
clone (threshold >1000, safely above any `Spawn()` default and below the native scale), and
`_spawn_clone()` calls `SetMaxHealth()`/`SetHealth()` with it after spawning. Both fixes
**not yet confirmed in-game.**

**Test result: race and health-scale fixes both worked, but a new (5th) serious bug
appeared.** Native first-throw now correctly lands in Scorpio, custom spawn correctly
picked up the cached max-health scale; but partway through a refill, the *other* live
clone's health silently dropped to 0, without `_spawn_clone()` ever touching that actor
directly. Not the earlier "live actor as Spawn() template" bug (not doing that anymore) -
something about the setup calls themselves (`SetMaxHealth`/`SetHealth`,
`SpawnDefaultController`, or `PawnAllegiance.SetParent`) apparently reaches into shared
state between same-class pawns rather than being purely per-instance. Given this is the
fifth serious problem in a row on this path (one a hard crash), explicitly checked with the
user whether to keep going; **user chose to continue**.

Rather than guess again, added per-step diagnostics: `_spawn_clone()` now logs the *other*
slot's live clone's health after each individual setup call (`SetMaxHealth/SetHealth`,
`AIClass`, `SpawnDefaultController`, `PlayerMasterPRI`/`bHideInfoOnHud`,
`PawnAllegiance.SetParent`), so the next test should pinpoint exactly which call is
responsible instead of continuing to guess blind. **Not yet run.**

**Diagnostic result; major reframe of the bug.** The very *first* checkpoint ("before any
setup calls", logged immediately after `Spawn()` returns) already showed the other clone's
health at `0.0`. This means the corruption happens inside `Spawn()` itself, before any of
`_spawn_clone()`'s own setup calls run; and critically, this test used the never-`Spawn()`'d
mesh template holder (not a live actor) as `ActorTemplate`, yet the same corruption still
happened. **Conclusion: this isn't about which template is used at all; calling `Spawn()`
for a new `DeployableTurretActor` appears to zero the health of any other already-alive
instance of the same class, as an inherent side effect**, regardless of template choice.
The native `DeployScorpio()` path clearly doesn't have this problem (two natively-spawned
turrets tracked independent health all night before custom spawning was introduced), so it
must perform some additional per-instance initialization step our raw `Spawn()` call skips.

Leading candidate from the earlier `dir()` dump: `SetHealthResourcePoolDefinition` (and a
plain `HealthPool` property); naming that suggests health might be tracked via a shared
pool *definition* object rather than a purely per-instance value, and that pool needs to be
explicitly instanced per-pawn (a step the native path presumably takes, that we don't).
Added a one-time diagnostic dumping `HealthPool`'s value/type from a live reference to
inform whether it can be copied directly or needs a dedicated per-instance setup call.
**Not yet run.**

**`HealthPool` dumped; confirms the theory.** `{PoolManager: ResourcePoolManager_7,
PoolIndexInManager: 0, PoolGUID: 0, Data: HealthResourcePool_5}`; a `WrappedStruct`. Health
is tracked via a level-wide `ResourcePoolManager` actor handing out indexed pool slots, not
a purely per-pawn value. A raw `Spawn()`'d pawn that's never registered for its own slot
almost certainly defaults to (or collides with) slot 0; the same slot the other live clone
already owns; meaning they end up sharing one literal `HealthResourcePool` object, which
is exactly why setting one's health affects the other.

**Tried**: `new_pawn.PostSpawn()`, called right after `Spawn()` and before touching health
at all. Named candidate from two independent sources: tonight's own `dir()` dump (listed
under spawn-related pawn functions) and the `WillowMind.Possess()` sequence documented much
earlier this project (`MyWillowPawn.PostSpawn()` is called as part of normal AI pawn setup,
alongside `InitializeBehaviorProviders()`); never previously called anywhere in
`_spawn_clone()`, a real gap. Wrapped carefully given the prior hard crash. **Not yet tested
in-game.**

**Result: `PostSpawn()` didn't fix it, and the corruption pattern is more specific than
first thought.** Two refills tested back to back: the first (Gemini, paired against the
*natively*-spawned Scorpio) showed **zero corruption**; every checkpoint held steady
through the full setup sequence, `PostSpawn()` included. The second (a Scorpio replacement,
paired against Gemini; itself one of *our* custom spawns from the first refill) corrupted
immediately, before `PostSpawn()` even ran. **Pattern: native-paired-with-custom is fine;
custom-paired-with-custom breaks.** Most likely explanation: our custom spawns never get a
properly unique resource-pool slot at all (probably all quietly sharing one via the reused
mesh-template holder), but this only becomes *visible* once two of our own pawns coexist and
one's health write clobbers the other's shared slot.

**Paused here, not abandoned.** This is a harder class of problem than anything else
tonight (shared native state we can't see the source of, doesn't reproduce consistently,
a named-guess fix didn't work); explicitly recommended stopping and falling back to
shrinking the native throw instead, given the escalating risk (including the earlier hard
crash) for an uncertain payoff.

**User's counter-proposal, genuinely promising**: Gaige's Deathtrap action skill summons in
place with no thrown box at all; meaning BL2 already has a *working* no-throw summon
implementation somewhere in its own code. Reading its decompiled source (same UE-Explorer
technique already used for `ScorpioActionSkill`) could reveal either the missing
resource-pool initialization step our custom spawn needs, or make the case for building the
Digi-Jack action skill on top of `DeathtrapActionSkill` instead of `ScorpioActionSkill`
entirely; sidestepping the throw-based design, and its resource-pool bug, altogether.
**Next step**: find and decompile `DeathtrapActionSkill` (likely under a Mechromancer skill
package, `GD_Tulip_...` per BL2's flower-codename convention) in UE-Explorer.

**`DeathtrapActionSkill` read; confirms the throw is Scorpio-specific, not a universal
mechanism.** No `DeployScorpio()`-equivalent function anywhere in the class, no
`SpecialMoveDefinition` property at all; `OnActionSkillStarted` just calls
`super.OnActionSkillStarted()` and does skill-sharing bookkeeping. Deathtrap's actual spawn
happens entirely in native code too, but isn't gated behind any special-move/throw step the
way Scorpio's is. `SetInstanceData`'s `'DeathTrap'` case is nearly identical to Scorpio's
`'Scorpio'` case (`PlayerMasterPRI` + `PawnAllegiance.SetParent`), confirming both action
skills share the same native "resolve spawned instance" pipeline; they just differ in
*how* that instance comes to exist.

**Cheap experiment tried: null `ThrowScorpioSMD` on the `ActionSkill_Scorpio` archetype**
(the property gating `PlayThrowAnimation()`'s entire body) via the same in-place UPK-edit
technique as `InitialDuration`. **Result: negative, and informative.** With it nulled,
`DeployScorpio()`'s automatic call inside `OnActionSkillStarted` became a complete no-op -
no throw, but also no native spawn at all. Confirmed via health scale: both slots this test
showed `~100`-range health (the raw `Spawn()` default), not the native millions-scale value
- meaning *neither* clone came from the native path this run, both fell through to our own
custom spawn (which then also had `Mesh=None`, since no native reference ever existed to
seed `_cached_mesh_component` from). **Conclusion: the throw animation's completion is what
triggers the actual native spawn; there's no independent "spawn directly" path hiding
behind this property.** Reverted immediately (this was a regression, not an improvement -
copied the last known-good UPK, with `InitialDuration=40` intact and `ThrowScorpioSMD`
restored, back over the live file).

**Where this leaves the "no throw" goal**: the cheap property-flip option is now ruled out.
The two remaining paths are the same two from before Deathtrap was raised: keep fighting the
custom-spawn resource-pool bug (informed by Deathtrap's source, which didn't reveal a new
spawn mechanism, just confirmed the native pipeline is shared and opaque either way), or
undertake a much bigger port of the Digi-Jack action skill onto `DeathtrapActionSkill`
itself instead of `ScorpioActionSkill`; inheriting Deathtrap's throw-free native spawn at
the cost of reworking everything else (weapon/AI/mesh integration) to fit Gaige's companion
system instead of Axton's turret system. Neither attempted yet; decision point for the
user on which (if either) to pursue further, versus accepting the throw and moving on to
other functionality.

**Major scope clarification from the user, playing TPS from memory**: the real
"Expendable Assets" skill *does* have a cast/activation animation for the initial summon -
only respawns during the duration are instant no-throw digistructs. This means the current
architecture (native `DeployScorpio()` throw for the very first clone, custom spawn for
every refill) was already structurally correct all along; the activation throw doesn't
need eliminating at all (it'll just get reskinned to Doppelganger's real cast animation
later, a deferred animation task). **The only remaining blocker is making the custom-spawn
refill path fully correct**; visibility, health scale, and the resource-pool corruption -
not a bigger architectural change. Resuming the resource-pool investigation with this
narrower, confirmed-correct scope.

Added a deeper diagnostic rather than guess `SetHealthResourcePoolDefinition()`'s argument
blind: dumps the `ResourcePoolManager` (referenced from a live `HealthPool`) for any
`register`/`claim`/`allocate`/`add`/`create`/`new`-named function (a proper "give me my own
slot" call, if one exists), and separately dumps the pawn's `AIClassDefinition` for any
`health`-named property (in case the correct pool *definition* to pass is configured there,
per-class, rather than needing to be discovered from a live pool). **Not yet run.**

**Diagnostic hit both leads at once.** `ResourcePoolManager` dir() included `CreatePool`/
`CreatePoolAtIndex`; proper allocation functions, not just the arithmetic operators (`Add_*`)
that filled most of the list. `AIClass` dir() included `HealthPoolDefinition`; a
per-AIClass-configured definition object, exactly what `SetHealthResourcePoolDefinition()`
was always going to need as its argument. **Fix**: reordered `_spawn_clone()` so `AIClass`
is set immediately after `PostSpawn()` (moved earlier; previously set much later, after
health), then immediately calls
`new_pawn.SetHealthResourcePoolDefinition(new_pawn.AIClass.HealthPoolDefinition)` before
touching `SetMaxHealth`/`SetHealth` at all. Reasoned this should give the new pawn its own
properly-configured resource pool up front, before any health value gets written into
whatever pool it's using. **Not yet tested in-game.**

**Result: wrong argument type, but a useful error.** `SetHealthResourcePoolDefinition(health_pool_def)`
raised `RuntimeError: Object is not instance of ResourcePoolManager`; confirms the function
wants the `ResourcePoolManager` itself (not just the definition) as (at least) one of its
arguments. **Fix**: added `_cached_pool_manager`, cached from a live clone's
`HealthPool.PoolManager` the same way mesh/max-health are cached, and now calls
`SetHealthResourcePoolDefinition(manager, definition)`; both together, manager first
matching the error's implied type, definition second. **Not yet tested in-game.**

**Result: correct call, same corruption, deeper finding.** The fixed two-arg call ran
without error (`SetHealthResourcePoolDefinition(ResourcePoolManager_7,
ResourcePoolDefinition'GD_Balance_HealthAndDamage.ResourcePools.Pool_Health') called
without error`); but the other slot's health was *already* `0.0` at the very first
checkpoint, immediately after `Spawn()` returned, before this call (or any of our post-spawn
code) ever ran. **This means any fix applied after `Spawn()` is fundamentally too late** -
the corruption happens inside the native `Spawn()` call itself.

**New approach, still untested**: since the only thing we control *before* `Spawn()` runs
is the template, `_get_mesh_template()` was reworked to build a **fresh, uncached** throwaway
template for every single spawn (previously built once and reused) and now calls
`SetHealthResourcePoolDefinition()` on that fresh template itself, before it's ever used as
`Spawn()`'s `ActorTemplate`; hoping the copy-from-template step brings over an
already-correct, unique pool reference. A single shared/reused template was ruled out
specifically for this: if every spawn used the same template, they'd likely all end up
sharing whatever pool got set on it once, defeating the purpose. Genuinely uncertain whether
`SetHealthResourcePoolDefinition()` allocates a truly new pool per call or just re-links to
an existing shared one (which would make this not work either); **not yet tested in-game.**

**Result: second hard crash.** Confirmed the risk flagged going in; the game crashed again,
almost certainly from calling `SetHealthResourcePoolDefinition()` on the fresh,
never-`Spawn()`'d template holder. Likely cause: that function assumes actor initialization
state (some native subsystem reference set up during normal `PostBeginPlay`/actor lifecycle)
that a bare `construct_object()`-only instance never receives; unlike simple property
assignment (e.g. setting `.Mesh`), which is just a reference write and stayed safe, calling
a native *function* that does real internal work on an object that was never properly
"born" as a live actor apparently isn't.

**Decision: reverted the entire custom-spawn refill path back to the native
`DeployScorpio()` call.** Two separate hard crashes plus an unresolved cross-actor
health-corruption bug across three serious fix attempts (naming-matched guesses each time,
each ruled out or crashing) made continuing not worth the risk. `DeployScorpio()` was
reliable for hours before this whole detour, with no crashes and no corruption; trading
away "no throw on respawn" for actual stability. Every refill (not just the first clone) now
shows the small throw animation again, same as the very first version of this feature.
`_spawn_clone()` and its supporting functions (`_get_mesh_template`, cached mesh/health/pool
reference values) are left in the file, unused by the live code path, in case this is
revisited later with more native-engine knowledge or a different approach; not deleted,
since they represent real, hard-won findings (working mesh, working health scale, the
resource-pool lead) even though the assembly of all of it together isn't safe yet.

**Current state, end of this investigation**: the mod is back to a fully stable,
crash-free, non-corrupting state. The action skill spawns 2 clones (first via native throw,
second via a native-throw-triggered `DeployScorpio()` refill), both track independent
correct-scale health, decay and leash-kill correctly without ending the skill early, respawn
correctly on death (native path, so with a small throw each time), and run the full 40s
duration. The one unmet goal from tonight's push is "no throw on respawn"; parked, not
solved, given the crash risk of continuing to chase it blind.

## Resuming, at user's request: matching the documented native order

User asked to keep trying. Rather than another isolated function guess, went back to the
`WillowMind.Possess()` sequence researched much earlier this project and rebuilt
`_spawn_clone()`'s setup order to actually match it:
```
AIClass = MyWillowPawn.AIClass
MyWillowPawn.UpdatePlayerMaster()
super.Possess(...)
MyWillowPawn.MyWillowMind = self
InitializeCharacterClass()
MyWillowPawn.InitializeBehaviorProviders()
MyWillowPawn.PostSpawn()
```
Our previous order was backwards; `PostSpawn()` was called *first*, before `AIClass` was
even set, and `UpdatePlayerMaster()`/`InitializeBehaviorProviders()` were never called at
all. New order: `AIClass` → `Owner = player` + `UpdatePlayerMaster()` (reads the pawn's own
`Owner` to derive `PlayerMasterPRI`, per this project's own earlier research; replaces the
direct property assignment used before) → `SpawnDefaultController()` → 
`InitializeBehaviorProviders()` (never called before, named directly in the documented
sequence) → `PostSpawn()` (moved to its correct, last position) → 
`SetHealthResourcePoolDefinition()` → health values → `bHideInfoOnHud` → 
`PawnAllegiance.SetParent()`.

Critically, **everything above runs on the live pawn after `Spawn()` completes**; the same
safe location `PostSpawn()` was already proven at; never on the never-spawned template
(that's specifically what caused the 2nd crash). `_get_mesh_template()` was reverted back to
mesh-only, no function calls on the template at all. The custom-spawn refill path is
re-enabled. **Not yet tested in-game.**

**Result: a third hard crash, this time when the first clone died and a refill was
attempted.** Almost certainly `UpdatePlayerMaster()` or `InitializeBehaviorProviders()` -
the two functions never called before this attempt. **Three crashes now, from three
different specific causes**, across the whole custom-spawn investigation:
1. Attaching a constructed `SkeletalMeshComponent` to an already-live, already-spawned pawn.
2. Calling `SetHealthResourcePoolDefinition()` on a never-`Spawn()`'d `construct_object()`-only template.
3. Almost certainly `UpdatePlayerMaster()` or `InitializeBehaviorProviders()` on a live custom-spawned pawn.

This is a pattern, not bad luck: calling native functions we haven't specifically verified
safe, on pawns constructed outside the normal native spawn pipeline, is fundamentally
unpredictable; there's no way to check safety ahead of time short of testing in-game, and
testing in-game means risking a crash each time. **Reverted for good, this time.** The live
code path now uses `DeployScorpio()` (native) for every spawn and every refill, matching the
proven-stable behavior from before this whole investigation began; no custom spawn, no
crash risk, no resource-pool corruption. `_spawn_clone()` and its supporting functions
remain in the file, unused, as a record of what was tried.

**Where this stands**: "no throw on respawn" is not solved and, based on tonight's evidence,
would need a fundamentally different approach to solve safely; likely reading actual
native/C++ engine source rather than UnrealScript-visible functions and `dir()` exploration,
which is outside this toolset's reach. Recommended not resuming this specific line of work
without such a change in approach.

## New direction: speed up the throw instead of eliminating it

User confirmed a new report worth tracking separately: a fatal error now pops up when
closing the game, first noticed since starting the custom-spawn investigation; possibly
leftover debris from tonight's constructed objects (holders, mesh components, orphaned
pawns) never getting cleaned up. Not yet diagnosed (no error text captured yet); revisit if
it recurs now that custom spawning is fully reverted.

User asked to keep trying on the no-throw goal despite the crash history. Proposed a
meaningfully lower-risk angle: rather than eliminating `DeployScorpio()`'s native spawn or
building pawns from scratch (the source of all three crashes), **speed up the throw
animation itself** so it's imperceptible, while leaving the native spawn mechanism -
proven reliable all night; completely untouched. `SpecialMove_ThrowScorpio_Master` has
`PlayRate=0.65` and a notify at `Time=0.49` (49% through playback) that's very likely what
triggers the actual native spawn; nulling `ThrowScorpioSMD` entirely broke spawning (Bug:
"cheap experiment" above), but a fast-but-nonzero `PlayRate` should still let that notify
fire, just much sooner in wall-clock time.

**Implemented `_deploy_scorpio_fast()`**: temporarily sets `skill.ThrowScorpioSMD.PlayRate`
(and its nested `FirstPersonSM.PlayRate`) to `REFILL_THROW_PLAY_RATE` (placeholder: `25.0`,
vs. the default `0.65`) immediately before calling `skill.DeployScorpio()`, then restores
the original rates right after in a `finally` block. Reasoned to be safe because it's a
plain property write on objects already read/used safely all night; no `construct_object()`,
no `Spawn()`, no calling any native function we haven't already proven safe. Already-started
playback keeps whatever rate it was given when `Play()` was invoked, so restoring
immediately after the call shouldn't retroactively affect it; only a *later*, separate
activation would see the restored normal rate.

Wired into the existing refill call site only; the very first clone still goes through the
untouched native throw at normal speed (kept deliberately, per the user's clarification that
the initial cast animation is fine and will be reskinned later); every refill (2nd clone at
activation, and every respawn after a death) now uses the fast path uniformly, matching how
the code already treated both cases identically before. **Not yet tested in-game.**

## Bug 14; crash on quit-to-menu, unrelated to the fast-throw change

**Test result**: fast-throw refill worked (visibly faster, still functional); but the game
crashed on save-and-quit, right after reaching the main menu. Also noted: even at 25x
`PlayRate`, the throw still blocks shooting/ADS for roughly its original duration; the
input lockout is very likely a separate timer on the special move, independent of playback
speed, so the visual got faster without the functional lockout actually shortening. Parked
that refinement pending the crash fix.

**Crash diagnosed from the actual dump** (not guessed): the stack trace showed
`PyEval_EvalFrameDefault`/`PyObject_CallOneArg`; a Python hook callback; firing while
already at the main menu. Root cause: `_on_tick` (`PlayerTick`) is a global hook with no
scope to "real gameplay"; a frontend/menu `WillowPlayerController` also ticks, and if the
action skill was still *active* when the player quit (no `OnActionSkillEnded` ever fires for
a quit-to-menu, only for a normal skill deactivation), `_pc`/`_action_skill` and the cached
mesh/pool-manager globals stayed pointing at objects from the now-torn-down level. Touching
those dangling references crashed the engine natively; not something Python's own
try/except can catch, since a native use-after-free isn't a Python exception.

**Fix**: `_on_tick` now checks `obj.Pawn is None` as its very first action, before touching
anything else. `obj` is always the fresh, valid controller for the current call (provided by
the hook system itself, never something cached); main-menu/frontend controllers reliably
have no `Pawn`, so this cheaply and safely distinguishes "not in real gameplay" without ever
touching a potentially-stale reference to make that determination. When true, resets *all*
tracked and cached state (`_active`, `_pc`, `_action_skill`, `_cached_mesh_component`,
`_cached_max_health`, `_cached_pool_manager`, both `_dumped_*` flags) and returns
immediately. **Confirmed fixed in-game**; same reproduction (skill active, save-and-quit to
main menu) no longer crashes. General lesson for this project: any hook that persists across
level transitions needs an explicit "am I actually in gameplay" check using only fresh,
hook-provided data; cached state from a previous session can silently become dangling with
no Python-visible signal that it happened.

## Revisiting the corpse-persistence bug

With the mod stable again, returned to an older unresolved issue: decayed/leashed clones'
meshes stay visible forever, even though `c.Destroy()` has been called in that code path for
a while (added back during the custom-spawn investigation, never actually confirmed
working). Two gaps in the previous attempt: no check of `Destroy()`'s own return value (a
bool in native UE3; silently assumed success), and no handling for a common UE3 pattern
where a still-possessed Pawn refuses to actually destroy while its Controller holds it.

**Added**: `controller.UnPossess()` (if the clone still has a live `Controller`) immediately
before `Destroy()`, and now logs `Destroy()`'s actual return value. Both are well-understood,
safe Actor/Controller functions already implicitly relied on elsewhere (not in the same risk
category as the native pawn-construction calls that caused tonight's three crashes).

**Found the actual gap via a test log**: the corpse the user saw had no `clone decayed
out:`/`UnPossess`/`Destroy` lines preceding it at all; meaning it came from a **real combat
kill** (an enemy shooting the turret directly), not our own decay/leash logic. Combat deaths
route through `_on_skill_actor_died` (the hook intercepting *every* death, ours and native
alike) but that hook only ever did bookkeeping (`RemoveInstanceData` + `Block`); it never
called `Destroy()` at all. Since decay takes ~10s and enemies typically kill these clones
well before that, **most real deaths in practice were never going through our Destroy()
fix in the first place**, regardless of whether that fix itself worked.

**Fix**: moved the `UnPossess()` + `Destroy()` logic into `_on_skill_actor_died` itself, so
it runs for every death path uniformly; our own decay/leash kills (which still call
`skill.NotifySkillActorDied(c)`, routing through this same hook) and native combat kills
alike. Removed the now-duplicate copy from the decay/leash loop.

**Result: a fourth hard crash**, this time on a clone dying. Reverted the
`UnPossess()`/`Destroy()` call immediately (bookkeeping-only again, corpses persist for now)
- pattern held: this hook fires from *inside* the native `TakeDamage → Die() →
NotifySkillActorDied` call chain for real combat kills, and destroying the actor there almost
certainly pulls it out from under still-executing native code further up that same call
stack. Four crashes tonight now, each from a different specific native call
(pawn-construction functions, `SetHealthResourcePoolDefinition`, `UpdatePlayerMaster`/
`InitializeBehaviorProviders`, now `Destroy()`/`UnPossess()`).

**Much lower-risk alternative, tried next**: don't touch the actor's lifecycle at all -
just stop it from rendering. Set `dead.bHidden = True` in `_on_skill_actor_died`. `bHidden`
is a plain rendering-visibility flag present on every UE3 Actor; a property write, not a
function call that could interfere with in-progress native processing the way `Destroy()`
apparently does. Doesn't actually remove the actor from the world (still exists, might still
collide/be targetable; not yet addressed), but achieves the actual visual goal without the
crash risk. **Not yet tested in-game.**

## Install layout (hygiene pass, 2026-09-12)

Goal: nothing of Tulip's (Mechromancer DLC) is modified any more; every file the mod
needs is an addition, and the mod's own DLC folder carries what the engine can take
from a late-installed folder. `python Mods/Doppelganger/install_dlc.py install`
puts everything in place (`status` / `rollback` / `audio` also exist).

- `DLC/Tulip/Compat/Content/` (added files): `GD_Doppelganger_Streaming.upk`,
  `Doppelganger_Startup_SF.upk`, `CD_Doppelganger_Head_Default_SF.upk`,
  `CD_Doppelganger_Skin_Default_SF.upk`. These must resolve **by name** from the
  first frame (the menu loads the head/skin itself), and the engine's package file
  cache only covers `WillowGame/CookedPCConsole` plus DLC folders installed at
  startup. Ours is installed too late for that, and loading them from
  `CookedPCConsole` raced the engine's own startup linking (intermittent
  `MainGameRefs_SF mislinked` crash, 3 of 10 launches). Tulip's own files are vanilla.
- `WillowGame/CookedPCConsole/GD_Doppelganger_UI.upk` (added file).
- `DLC/Doppelganger/Compat/`: `contver.bin` (Tulip's engine version + cooked GUID under
  our name), `Config/WillowDlc.ini` (PackageId 26), `Textures/CharTextures_doppelganger.tfc`,
  `Audio/*.pck` (Jack's TPS banks, see below), an empty `Content/`.
- `dlcbundle.py` registers the folder: the engine's native scan does find it but flags it
  corrupt (no Steam app id); a PRE hook on `DownloadableContentEnumerator:InstallAllDLC`
  swaps in a complete `NamedDLCBundle` struct. That pass runs ~30 s after mod init, after
  the main menu is up. Rules measured the hard way: never call `InstallNamedDLC` during
  startup (linker crash), never list already-resident packages in a bundle (relink crash),
  `[Core.System] Paths` in the user ini does nothing for cooked packages.
- Audio: banks are `<package file>_SFX` / `_Voice`, so Jack's are named after the
  streaming file and shipped in `Audio_Banks_doppelganger.pck` (+ `English(US)/`), with
  the streamed .wem files in `Audio_Streaming_doppelganger.pck`. The engine creates its
  `Transient.GD_Doppelganger_Streaming_SFX/_Voice` bank objects, loads the banks and sets
  `AkEvent.RequiredBank` on the package's events only when **it** loads the character's
  pawn data (not when the SDK loads the package at import). Measured twice, once clicking
  through the menu as fast as possible: the bundle install came 10-28 s after mod init,
  the character load 20 s after that, so the pck is mapped in time. `jackbanks.py` keeps
  `RequiredBank` in place as a safety net (after the install, at skill start, before each
  sound the mod plays; ids read from the pck's HIRC); `doppelbankfix [status|bind]`.
- Console: `doppeldlc [install|load]` dumps the DLC bundles / manager state;
  `doppelbanks [play]` lists AkBank objects; `doppelsound <event> [delay] [nr|world|...]`.
- Retired on the way: an empty "carrier" package whose banks would load after the
  install (no bank objects ever appeared for packages loaded through the SDK or through
  `WillowPlayerPawnDataManager.LoadDataPackage`), and merging Jack's banks into Tulip's
  own pck files (worked, but modified Tulip; `build_jack_audio.py` still builds it).

## Clone combat: first look and port plan (2026-09-12)

Measured from TPS's `Quince_Doppel_Streaming_SF.upk` with `upk_dump_props.py` (prints an
object's tagged properties, or `--refs` for who references it, `--class` for all of a class).

**How a TPS Digi-Jack is built**; entirely data, one package `GD_Quince_JackClone` (677
exports): `PopDef.GD_Pop_DigiJack` (population def, factory
`PopulationFactoryBalancedAIPawn_1` -> `Balance.PawnBalance_DigiJack`) -> archetype
`Pawn.Pawn_DigiJack` (WillowAIPawn: `AIClass` -> `Character.CharClass_DigiJack`, `BodyClass`
-> `Body.BodyClass_DigiJack`, `bSpawnInFixedPosition`, allegiance Player) ->
`CharClass_DigiJack` (`AIDef` -> `AI.AIDef_DigiJack_BaseAndBadass`, `bIsTurret`,
`GroundSpeed 0`, health x3.5 / non-weapon damage x3, `PassiveSkills` =
`Skills.Skill_DigiJack_DamageBonuses`). `AI.AIDef_DigiJack` is a thin tree over the shared
BaseAndBadass behaviour provider (Priority node "Tree" with three `Action_AnimAttack`
children, then GoToScriptedDestination / "Plasma Bolt" / Patrol nodes). The attacks are
`Action_AttackLoop` / `Action_AnimAttack` nodes playing `WillowAnimDefinition`s
(`Anims.Anim_Clone_L/RWristGunBlast_Start/Loop/End`, `..._ShotGunBlast_Loop`,
`Anim_DigiJack_BadassBlast`, `Anim_DigiJack_Melee`, `Anim_DigiJack_EnergyThrow_Backup`)
whose notifies run `Behavior_SpawnProjectile` -> `Projectiles.Projectile_WristLaserBlast`
(homing: `ProjectileBehavior_FindHomingTarget`, speed 5000, search radius 800, 5 s life,
explodes with `Explosion.Explosion_Digijack_WristLaser` / `_Bolster1..3` variants) and
`Behavior_MeleeAttack` -> `Melee.MeleeDef_DigiJack_Melee`. Skill hooks live in `Misc`
(`Att_Bolster_*`, `Att_Resolute_*`, `Att_Collaborate_*`, `Init_*_Calc`) and `Flags`
(`FullySpawned`, `Desummon`, `IsBadassDigiJack`, `HasShotgunSkill`, `IsThrowingGrenade`,
`CanFireUp`). The animations themselves (`Anim_JackClone_NPC.Anim_JackClone`, 32 sequences)
and `Anims.AnimTree_DigiJack_Holo` are already in our file.

**Portability**: every class the 677 exports use exists in BL2 except seven objects of
five TPS-only classes: `OzBehavior_GiveEquipmentToAI` x3, `OzBehavior_SetAITarget`,
`Behavior_Trace`, `OzTargetShieldStateExpressionEvaluator` (all inside
`AIDef_DigiJack_BaseAndBadass.AIBehaviorProviderDefinition_0`) and
`OzFlagAttributeValueResolver` (under `Misc.Att_PromoteTheRanks_BadassHealthBonus`). The
GiveEquipment nodes hand the clone Jack's gun/grenade for skills we do not have yet; they
can be emptied with `upk_neutralize.py` after the import (their graph links then lead to
inert nodes) or the behaviours replaced with BL2 equivalents later.

**What we run today**: Gaige's Deathtrap spawn. Our skill graph's
`Behavior_SpawnFromPopulationSystem_8.PopulationFactoryBalancedAIPawn_0` points at
`GD_Doppelganger_Balance_SkillActors.DeathTrap.Pawn_Balance_DeathTrap` -> `Pawn_DeathTrap` ->
`CharClass_DeathTrap` -> `WillowAIDef_DeathTrap`, and `digijack.py` re-skins/re-targets that
at runtime (mesh swap, wrist-laser attachments, AI special-move retargets, sound silencing,
physics and health-pool workarounds). Everything Deathtrap-shaped about the clones comes
from that chain.

**Port plan** (each step testable on its own):
1. UPK Explorer: import all of `GD_Quince_JackClone` except the four objects already present
   (AI, Anims, Balance, Body, Character, Death, Explosion, Flags, HitRegions, Melee, Misc,
   Pawn, PopDef, Projectiles, Skills). Then the usual post-import pass: `upk_stale_refs.py`,
   name-index check (`upk_fix_aimoffset_names.py` pattern), neutralize the seven TPS-only
   objects.
2. `upk_set_objref.py`: repoint `PopulationFactoryBalancedAIPawn_0.PawnBalanceDefinition`
   from `Pawn_Balance_DeathTrap` to `GD_Quince_JackClone.Balance.PawnBalance_DigiJack` (one
   4-byte reference, like the melee hold and cast-node fixes). The native spawn then produces
   a real Digi-Jack pawn with its own class, body, AI and attacks.
3. `digijack.py`: strip the Deathtrap re-skinning/retargeting that the real archetype makes
   redundant (keep spawn placement, decay/respawn cadence, dialog binding, effects); the
   Deathtrap sound-silencing goes away with the Deathtrap AI. Expect the physics/health
   workarounds to need re-measuring against the new class (`bIsTurret`, PHYS_None).
4. Skill attributes referenced by the AI (`Att_DigiJack_DamageBonusFromSkills` etc.) read as
   0 until the skill tree exists; fine; they are the hook for the skills milestone.

## Clone combat: working (2026-09-13)

The Digi-Jacks now fight with TPS's own AI, attacks, effects and sounds. Package
builds live in `Mods/upk backups/DLC_Tulip_Content/` as
`GD_Doppelganger_Streaming_digijack_vNN.upk`; the live file is v29. What each
step established, in the order it was learned:

### Post-import pass (after every UPK Explorer save)

UPK Explorer remaps only tagged properties. Run, in this order, against the
decompressed source package the objects came from (TPS's
`Quince_Doppel_Streaming_SF` or a BL2 map package):

1. `digijack_shadercache.py raw out`; rebuilds the shader cache AND moves the
   name/import/export tables to the end of the file; every tool that grows a
   table relies on that layout.
2. `upk_dedupe_packages.py` if the import created a package name that is now
   both an export and an import.
3. `upk_fix_none_terminators.py ours source out`; property-less components
   keep the source's `None` name index ("Serial size mismatch").
4. `upk_fix_archetypes.py ours source out -roots=A,B`; export-table Archetype
   fields keep source indices ("Bad import index").
5. `upk_fix_bpd_tails.py ours source out`; the native tail of every
   (AI)BehaviorProviderDefinition (per-variable records: Attribute 5 ints,
   InstanceData int+FName, BinaryMath 3, Object 1, Float/Int/Bool 1,
   NamedVariable 0, Vector 3 floats) keeps source object/name indices.
   `upk_add_names.py` first if it reports missing names.
6. `upk_set_prop.py` for every reference the import nulled (`--nested` for
   struct members); `upk_set_export_data.py` to give a retyped stub the one
   property its class needs.
7. `upk_stale_refs.py out` as the final sanity scan; `upk_bpd_graph.py` to read
   a behaviour graph (events, pins, delays) when something misbehaves.

BL2 gameplay data is cooked into map packages: only 9 loose `GD_*.upk` exist.
Gildor's `decompress.exe` works on BL2 and TPS files (into a folder outside the
game tree); `umodel -list` reads compressed packages directly and was used to
compare class property sets between the two games.

### Attacks

- Wrist bolts: `Projectile_WristLaserBlast`, 5000 u/s, TPS's own homing values
  (50 deg/s, search 500 u / 90 deg). BL2 homes projectiles with exactly the
  same `HomingRotationRate` / `ProjectileBehavior_FindHomingTarget` knobs and
  class defaults as TPS. A two-game diagnostic (`Mods/HomingDiag`) showed
  TPS's own search acquires a target on about 1 bolt in 25, so wrist bolts are
  effectively straight shots there too; a wide search let the nearest enemy
  steal bolts aimed at another one, so the TPS numbers stay.
- Lob: `Action_AnimAttack_11` -> `Anim_DigiJack_EnergyThrow_Backup` ->
  `Projectile_BackupEnergyBall` (range limit 512-6000 u with an arc
  line-of-sight check, so long lobs are by design). Its five particle
  attachments use the wrist-bullet particle from the v21 FX import; its three
  E-tech muzzle flashes are BL2 objects (imports added by hand).
- Grenade throw: `Anim_DigiJackShared_Throw` -> BL2's own
  `GD_EnemySharedProjectiles.Projectiles.Projectile_GenericGrenade`, imported
  from `SouthernShelf_Dynamic.upk` (the map-only Bandit/Hyperion/Torgue models
  point at the always-loaded Vladof one).
- Melee, targeting (`GD_AI_Targeting.Targeting_Stationary`, a cooked copy in
  our file) and the attack limits match the TPS source node for node.

Deliberate deltas from TPS, all for the skill milestone: the skill evaluators
for Diversify / Potential / Resolute / Optimism use a Deathtrap-only stand-in
skill, `YouHaveMyShieldActive` is None, `Flag_Target_Is_Airborne` reads a
never-set Deathtrap flag, three melee cosmetics (hit sound, screen swipe,
camera flinch) are map-only BL2 assets and stay empty, and TPS-only laser
sounds map to Jack's digi-laser event.

### Lifecycle rules BL2 forces (each one cost a crash run)

- **Never interrupt a clone's `Action_AttackLoop`.** BL2 defines
  `PlayLoopAnim` only inside that action's Attack state; TPS added a
  class-level stub. Anything that makes the action leave the state with the
  loop callback pending dies with "Failed to find function PlayLoopAnim":
  `HoldAIForMatinee`, the scripted no-attack flags, pausing the mesh, a
  de-rez special move over the loop, the engine's own skill-end handling of a
  PlayerMaster-owned pawn, and clearing PlayerMaster on a live pawn. The
  engine's death path (`SetHealth(0)`) tears the action down safely.
- **`Destroy()` is refused on these pawns** (returns False, every time). A
  "cleaned up" clone used to live on invisible with a running AI: that was the
  phantom-attack bug. Cleanup now tries Destroy, falls back to the engine
  death with the controller intact (never null `Controller` / `MyWillowMind`
  first: that was a fatal error), and a zombie check confirms the pawn is gone.
  Every retired clone's path stays on a projectile-suppression list for the
  map.
- **The engine ends the skill by its own 40 s timer** (the skill definition's
  `InitialDuration`), regardless of the elapsed fraction we write. The de-rez
  starts 2.5 s early so the clones are dead before that end; the written
  fraction is capped at 0.99 so the engine never ends it with live pets.
- **Damage numbers** need `PlayerMaster` on the clone (BL2 credits pets
  through it; `PlayerMasterPRI`, all TPS sets, is not enough). With it set,
  TPS's own AI upkeep chain (metronome -> health drain -> distance-to-master
  kill) killed every clone 2 s after spawn, so that metronome's output link is
  cut in the package (v29); the mod runs decay and leash itself.
- **Level**: a hand-spawned pawn is level 0 (nameplate "00", health 353 at a
  level-6 game stage vs 824 native). `SetGameStage`/`SetExpLevel` before the
  controller and health pool init fixes both; badass clones get +1.
- **Cooldown**: the copies of Gaige's startup data in `Doppelganger_Startup_SF`
  and `GD_Doppelganger_UI` still carry her `Pool_DeathTrapCoolDown` under her
  path, whose maximum is her 60 s attribute; the streaming package's 40 s
  attribute only feeds the skill's effect entries. Jack's class definition
  gets its own pool object (built lazily from the save-load hooks; building
  it at import crashed the launch with "MainGameRefs_SF mislinked").
- **Cast hitch** was the mod's own Python (a leftover diagnostic module, a full
  AkEvent sweep, one-time dumps); now a one-time ~80 ms on the first cast of
  a session (the first PlayAkEvent of the cast sound), under 10 ms after.

### Diagnostics

`Mods/HomingDiag` is a temporary mod that runs unchanged in BL2 and TPS
(copy the folder to `sdk_mods/` AND write `sdk_mods/settings/HomingDiag.json`
= `{"enabled": true}`: a new mod is not auto-enabled). It logs projectile
spawns, homing searches and tracking, each clone's ownership chain, every
damage-number event, and dumps any non-wrist projectile's components once.
`digijack.py` logs cast-path laps over 10 ms, damage taken by clones, clone
deaths, and health samples.

Proposed parity check before calling the AI done: the same sampler in both
games recording each clone at 10 Hz (animation / special move, distance to
player and target, target identity, health, attack events by type), then
compare time share per animation state, attacks per minute by type,
engagement distances, target-switch rate, time to first attack and respawn
cadence between a TPS fight and a BL2 fight.

### AI parity check, TPS vs BL2 (2026-09-13)

`Mods/AITrace` (10 Hz clone sampler, same file in both games) plus
`aitrace_summary.py`; one fight per game, 16 clones / 140 clone-seconds in
TPS vs 21 / 133 in BL2:

| measure | TPS | BL2 |
|---|---|---|
| idle (no special move) share | 31% | 33% |
| turning animations share | 16% | 13% |
| wrist-bolt loop share | 6% | 15% |
| energy-lob share | 29% | 13% |
| wrist bolts per clone-minute | 11 | 30 |
| lobs per clone-minute | 8 | 4 |
| melee attack starts per clone-minute | 0.4 | 0.9 |
| target switches per clone-minute | 9.9 | 10.4 |
| distance to target, median / p90 | 1887 / 3883 | 1245 / 2672 |

The AI definition's NodeList (23 nodes) is identical in both packages: a
priority node tries the badass blasts, then melee (range <= 256), then the
two bolt loops (range 256-8000, FULL line of sight required, 3 s valid), and
falls through to the energy lob (range 512-6000, ARC line of sight, height
2000) only when the bolts cannot run. The lob-heavier TPS mix is therefore
cover and verticality (bolts refused for lack of a straight line), not the
port: the same distance bucket in BL2 still prefers bolts because Liar's Berg
is open ground. Target switching (the "turns away from the enemy beside it"
observation) is the shared Targeting_Stationary definition (exposed targets
weight 2, previous target 0.25) behaving the same in both games. Clone
lifetime differs only through balance: TPS clones at a high level had 670k
HP, BL2 level-6 clones lose real health to enemy fire. The only stand-in in
the AI proper is the TPS-only target-shield-state evaluator, which lives in
the Skills sequence (OnTakeDamage branch), not in attack selection.

## Skill trees and skills (2026-09-13, in progress)

Roadmap item 3. The three TPS trees now come in as TPS's real objects (v30
onwards): `Quince_Doppel_Hero/GreaterGood/FreeEnterprise` skill groups, their
SkillTreeBranchDefinitions, the skills' BehaviorProviderDefinitions and
attribute definitions, imported with UPK Explorer (null references set to
None) and then relinked.

### Import pass (once, on top of the combat build v29)

```
digijack_shadercache.py                           tables to EOF
upk_fix_none_terminators / upk_fix_archetypes -roots=Quince_Doppel_...
upk_add_names.py            JackClone JackClone2 ReadiedButNotEquippedWeapons  (BPD tails wanted them)
upk_fix_bpd_tails.py        (new records: BVAR_Vector fff, BVAR_UnaryMath ii, BVAR_AllPlayers)
upk_neutralize -retype     13 TPS-only behavior nodes -> WillowGame.Behavior_DebugMessage stubs,
                            1 -> GearboxFramework.ConstantAttributeValueResolver
upk_relink_from_source.py   ours tps out -roots=Quince_Doppel_... [--replace]
                            lockstep walk of every object slot vs the TPS source; fills None,
                            rewrites stand-ins; plain 4-byte arrays are only treated as object
                            arrays when named in OBJECT_ARRAYS (Skills, Knowledge, ...)
upk_set_array_elem.py       SkillTree_Doppelganger.Root -> Branch_Actionskill_Doppelganger;
                            its Tiers[0].Skills[0] -> GD_Doppelganger_Skills.Action.Skill_DeathTrap
upk_set_prop -nested       LeanOnMe ExplosionPSTemplate -> a BL2 corrosive impact particle
```

Result (user-tested v30/v31): all three trees show with the right layout and
names, Hero Pose and Bolster boost stats, the action skill behaves as before.
Branch names are upper-cased (v31): BL2 shows every character's tree names in
caps, TPS used title case.

### Skill icons (v32 - v34)

BL2's SkillDefinition has no `SkillIconTextureName`; it plays the `SkillIcon`
SwfMovie. TPS's shared icon movie holds 38 images and places none of them, so
every imported skill showed a blank icon (v30). A BL2 single-icon movie is one
`DefineBitsLossless2` image + `ExportAssets(name)` + a shape placed on stage
(`swf_dump.py`), and UE3's GFx loader binds that image at runtime to the object
in `References[]` **whose name matches the name written in the SWF**. So
re-pointing Gaige's `SkillIcon-MechroNN` movies at Jack's textures (v33) drew
nothing: the movie asked for "SkillIcon-MechroNN" and found no such object.

v34 keeps every movie and its own texture untouched and paints Jack's pixels
into those textures instead (both are 64x64 DXT5, one mip):

```
upk_clone_exports.py  w1 w2  'UI_Doppelganger_SkillIcons.SkillIcon-Mechro02|SwfMovie|-|SkillIcon-JackExtra1' \
                             '...|SwfMovie|-|SkillIcon-JackExtra2' \
                             'UI_Doppelganger_SkillIcons.SkillIcon-Mechro02|Texture2D|SharedSkillIcons_HandsomeJack|SkillIcon-Mechro02' \
                             'UI_Doppelganger_SkillIcons.SkillIcon-Mechro02|Texture2D|Quince_Doppel_Skills|SkillIcon-Mechro02'
        (Jack has 38 icons, Gaige 36 spare movies: two more movie+texture pairs, the textures
         keep the leaf name the SWF asks for, under other outers)
upk_set_array_elem.py w2 w3  <JackExtraN> References 0 <its cloned texture>
upk_assign_skill_icons.py w3 w4 SharedSkillIcons_HandsomeJack <36 Mechro movies> <2 JackExtra> -keep-refs
        (SkillIcon of the 53 skill definitions -> one movie per icon name; prints PAINT lines)
upk_inline_texture.py v34 <texture> <Jack icon png> -fix -repaint      x38
        (--repaint re-encodes inline mips too; without it the tool only inlines streamed mips)
```

The icon PNGs come from umodel exports of TPS's `Quince_Doppel_Streaming_SF`
(`scratchpad/umodel_icons/.../Texture2D/<icon>.png`). Clone tool gotcha:
`Table.ensure_name` inserts into the name table and shifts the import/export
tables, so add every new name before locating export entries.

v34 in game: 36 icons right, the two on the cloned movies (Take Their Freedom,
You Have My Shield) both showed Company Man, i.e. the texture at
`UI_Doppelganger_SkillIcons.SkillIcon-Mechro02`. The clones' References pointed
at their own (differently outered) textures, so the loader does not go through
References: it binds the name written in the SWF (ExportAssets + the external
image's export name and `.tga` file name, 4 occurrences) to the texture of
that name next to the movie, and/or caches the image per name. v35 gives each
clone its own name everywhere:

```
digijack_shadercache.py v34 x1                     tables to EOF
upk_add_names.py       x1 x2 SkillIcon-JackExt1 SkillIcon-JackExt2
upk_rename_export.py   x2 x3 '<cloned texture>|Texture2D|UI_Doppelganger_SkillIcons|SkillIcon-JackExt1' ...
                             (textures moved next to the movies, movies renamed to match: Gaige's layout)
upk_swf_rename_image.py x3 v35 UI_Doppelganger_SkillIcons.SkillIcon-JackExt1 SkillIcon-Mechro02 SkillIcon-JackExt1
                             (same-length rename inside the zlib'd CFX RawData, export re-emitted at EOF)
```

### Skill functionality (v36, 2026-09-13)

Survey first (`scratchpad/skill_survey.py`, `skill_refs.py`: every imported
skill diffed against the TPS source, dropped references, retyped nodes, the
clone side's references into the skills). Findings that shaped the work:

- Our copies are byte-identical to TPS apart from 24 dropped references and
  13 retyped TPS-only nodes (9 Behavior_ShowSubroutineLoadedMessage, 3
  OzBehavior_ArrayAt, 1 OzBehavior_NotifyInstinctSkillAction).
- Most "holder" effects with EffectTarget TARGET_None only exist so the skill
  card can print a per-level number; their attribute never matters.
- The clone side already wires itself to the skills by data: BodyDeath_DigiJack
  raises CloneDied on Teamwork/Commitment/Accountability/Collaborate/Optimism/
  Leadership, the AI's OnKilledPawn raises Jack's Cache's PetKilledEnemy, and
  Skill_DigiJack_DamageBonuses' Kill event feeds Take Their Freedom. With
  PlayerMaster set on the clones these Behavior_SkillCustomEvent nodes reach
  the master's skills.
- Best Foot Forward extends the skill by pushing the live Skill's StartTime
  forward (Att_DigiJack_StartTime = ObjectProperty 'StartTime' resolved on the
  action skill by name); Winning restores shields through a native-tail
  reference to ShieldMaxValue_Player, which BL2 lacks.
- BL2 does have the grenade-override mechanism (SkillDefinition
  .OnThrowGrenadeOverrideSkillActivated, the modifier stack on the
  controller); only the attribute object was missing.
- TPS-only skill events (SkillDefinition.OzOn* functions) are just behavior
  event names; `SkillDefinition.FireCustomEvent(EventName, InController,
  OtherParticipant)` raises any of them from Python. Designer attributes are
  written with `AttributeDefinitionBase.SetAttributeBaseValue(ContextSource,
  BaseValue)` (Engine, not WillowGame).

Package pass (new tools, all requiring tables at EOF; digijack_shadercache.py
between appending steps):

```
upk_copy_exports.py  ours source out <path>... [--children] [--rename=old=new]
        cross-package copy with name/object remapping (tagged properties; native
        tails verbatim -> upk_fix_bpd_tails.py after). Brought over from TPS:
        Quince_Doppel_Skills.Misc.Init_HealthPercentage(_Inverse) (Persistence, Lean On Me,
        Supply and Demand), SpecialMove_GrenadeThrow + SpecialMove_ThrowGrenade_1stPerson
        (Marginal Benefit, Jack's Cache), D_Attributes.SkillAttributes
        .IsSkillListeningForThrowGrenadeOverrideEvent, a sink designer attribute
        (Att_Unused_Sink) for TPS-only targets; from BL2's GD_Assassin_Streaming_SF:
        D_Attributes.Weapon.WeaponSwapTimeMultiplier (High-Frequency Trading) and
        ReceivedSkillDamageModifier (Resolute).
upk_set_tag.py       in out export tagpath value     any nested tag (SkillEffectDefinitions[2]
                     .AttributeToModify, FlagChain[0].FlagDefinition, PathComponentNames#4, ...)
upk_replace_ref.py   in out old new                  every tagged reference package-wide
upk_bpd_tail_set.py  in out provider var slot obj    one object slot of a native variable tail
upk_rename_export.py in out 'path|class|outer|leaf'  rename / re-parent (copied objects whose outer
                     is an import get moved under Quince_Doppel_Skills.Misc)
```

Edits: Company Man's gear count and Taxation's magazine fullness became
DesignerAttributeDefinitions (cloned from Att_Incentives_Count; the old
constant-resolver attribute renamed *_Const, references swapped); Winning's
tail -> ShieldMaxValue; Persistence's ShieldMaxValue_Player -> ShieldMaxValue;
Sponsored By's OzOnOldWeaponSwapped events renamed to BL2's OnWeaponSwapped;
Att_DigiJack_StartTime's skill path -> GD_Doppelganger_Skills.Action
.Skill_DeathTrap; Compound Interest's Nisha flag gate -> our
YouHaveMyShieldActive flag (FLAG_IsFalse: passes).

Python (`skills.py`): FireCustomEvent bridges (menu closed -> Sponsored By /
Money Is Power; cash up/down -> Money Is Power OnPickup / OnPaidCashForUse;
Digi-Jack damaged -> Accountability OzOnFriendlyDamaged; skill end ->
Leadership OzOnActionSkillEnd), the two designer attributes refreshed on the
tick, Skill_DigiJack_DamageBonuses activated on every clone, Promote the Ranks
(first clone a badass from Pawn_DigiJack_Badass / CharClass_DigiJack_Badass /
PawnBalance_Badass_DigiJack, later ones roll Att_PromoteTheRanks_BadassChance),
and the duration driver now counts from the live Skill.StartTime so Best Foot
Forward's push reaches the bar and the de-rez. `doppelskill` console command
for probing (grade / attr / set / fire / active / gear).

Not done: co-op-only events (OzOnFriendlyEnterInjuredState, OzOnDuelEnded),
OzOnExitedVehicle (Incentives), the Sponsored By subroutine HUD messages,
missing particle templates (Compound Interest numbers/explosions, Integrity's
Eridian explosion, Best Foot Forward's arrow, Inspire's screen FX, Merger's
beam particle, Laser Surplus' impact), Inspire's ally iteration
(OzBehavior_ArrayAt), Jack's Cache with zero grenades (CanThrowGrenadeWithoutAmmo).

### Skill functionality, second pass (v37-v40, 2026-09-14)

Measured rules of BL2 that decided the port (each cost a test cycle):

- **Clone-side skill checks.** `SkillExpressionEvaluator.Evaluate(ContextSource)` asks the
  context's OWN controller whether the skill is active (probe: Optimism grade 5 ->
  pawn False, mind False, player True). PlayerMaster does not redirect it. So every
  Digi-Jack graph conditional on a Jack skill (Potential nova, Optimism explosion and
  health cut, Diversify's shotgun-laser flag, You Have My Shield, On My Mark,
  Collaborate's death check) was false. Same model as BL2's own Deathtrap, whose
  skills Gaige's graphs activate ON Deathtrap. Fix: `skills.activate_clone_side_skills`
  activates the player's clone-checked skills on each clone's mind at the player's
  grade, before `InitializeBehaviorProviders()` (their sequence-enabled conditionals run
  there).
- **Clone -> master skill events.** `Behavior_SkillCustomEvent` from a clone-instigated
  skill DOES reach the master's skill (a clone kill healed the clones through
  Skill_DigiJack_DamageBonuses' Kill node with our bridge off). BodyDeath's CloneDied
  nodes do not fire for our clones (they die hidden through SetHealth(0)), so
  CloneDied and Leadership's kill events are raised from Python with the kernel route
  (`BehaviorKernel.ActivateBehaviorEventFromScript(handle, provider, EventName)` on
  the player's Skill instance, what the node itself calls). Best Foot Forward has no
  clone-side sender: its `Kill` is raised on clone kills.
- **Named instance data.** `WillowPlayerController.GetInstanceData` answers from the
  controller's own list and never forwards to the action skill (TPS's player pawn did),
  so Take Their Freedom's JackClone/JackClone2 targets fell back to the player: three
  heals on Jack, none on the clones. Registering each clone on the controller AND the
  action skill fixed it (one heal of 2.5% x grade per clone per kill).
- **Clone max health.** `SetMaxHealth` never sticks on pool-backed AI health (7379 was
  written, 177 read back, the pool recomputed to 7379 on its own). MT_Scale modifiers
  on `HealthMaxValue` are what change it, so v40 gives Skill_DigiJack_DamageBonuses'
  health effect a clone-local designer attribute `Att_DigiJack_HealthScale`, set per
  clone to (1 + 0.06 x Bolster + 0.5 x badass) - 1 before the skill activates. The
  decay tick is 10% of the base, so ticks = 10 x multiplier (user-measured in TPS:
  13 / 15 / 18). The engine's level-27 reference is 7379.
- **Death burst on summon** = the engine's own death pizazz (PS_DigiJacks_DeRez) for
  the native reference pawn retired at cast; BodyDeath_DigiJack's two pizazz nodes are
  nulled at cast (`_silence_clone_body_death`), `_play_death_burst` is the one burst.
- **Respec.** `WillowPlayerPawnDataManager.LoadSkillTreeDefinition` returns None for
  our tree and the SkillTreeDefinition object is garbage-collected once the
  PlayerSkillTree exists, so the quick-change station computed 0 points spent. The
  station hook now recomputes `bHasSpentSkillPoints` from `PlayerSkillTree.Branches[]
  .Definition` + `GetBranchState(BranchDef=, OutBranchState=)`.
- **Bar.** Skill_DeathTrap.InitialDuration = 43 (v38); the bar runs 40 s, empties with
  its flourish, the clones de-rez underneath and the skill deactivates once they are
  gone; the engine's own end at 43 s is the safety net (`SKILL_END_MARGIN`).
- **Cast hitch.** The two cast/end AkEvents are referenced by nothing, get
  garbage-collected 20-30 s after use (probe), and every cast reloads the 47 MB
  streaming package to get them back (160-500 ms). Open: reference them from the
  package (TPS played them from the action skill graph's PostAkEvent nodes).
- **Launch crash "MainGameRefs mislinked"**: the not-in-gameplay tick reset must not
  re-arm the package load or the cooldown-pool build (they then run at the splash
  screen); the pool is re-checked at cast time instead.
- Package edits need `Pkg.full_path` for imports under forced-export outers; the Bash
  tool mangles `</font>` and multiple heredocs; write patch scripts to files.

### Skill functionality, third pass: the clone graphs (2026-09-14, v41 live)

- **"Freeze on cast with Collaborate"** was never the cast. `activate_clone_side_skills`
  activated Collaborate on the clone's mind (it was in `CLONE_CHECKED_SKILLS` for the
  body-death graph's check); Collaborate's `OnActivated` graph then deactivates and
  re-activates its tracked HUD feedback skill on an AI controller and `ActivateSkill`
  never returns. The Python log pointed at a frame boundary a full second earlier
  because `unrealsdk.log` is buffered: a hard kill loses the last few KB (the whole
  spawn tick). What found it was the SDK's wildcard, `unrealsdk.hooks.log_all_calls`
  (`unrealsdk.calls.tsv`, every ProcessEvent/CallFunction). `skilltrace.py` keeps the
  breadcrumb hooks (Skill.Activate/Pause/Resume, the graph nodes, the HUD's tracked-skill
  events, per-frame markers) armed at every cast; `doppeltrace calls` adds the wildcard
  for the next cast, `doppeltrace <N>` sets the window. Collaborate is off the clone list;
  the v42 constraint swap made under the wrong theory is not live (v41 is).
- **Clone death goes through the clone's own body-death graph.** TPS's native skill raised
  `CE_CloneDespawned` on `BodyDeath_DigiJack` when it retired a Digi-Jack; raised from
  Python with the kernel route on the PAWN's consumer handle (`skills.fire_on_clone`) it
  does the whole TPS list at once: CloneDied to Teamwork / Commitment / Collaborate /
  Optimism / Leadership (the `Behavior_SkillCustomEvent` nodes resolve the master through
  the clone; traced running "on WillowPlayerController"), CloneGibbed to
  Accountability, and Optimism's `Explosion_Digijack_Optimism` at the clone. The engine's
  `OnKilledBy` never reaches that sequence for our clones (only the YouHaveMyShield one),
  so the per-skill Python bridge is the fallback only. `EChangeStatus`: CHANGE_Disable =
  0, CHANGE_Enable = 1 (`doppelskill seqon` disabled a sequence before that was known).
- **The clone graphs' skill checks evaluate on the master.** The AI and body-death
  conditionals log "on WillowPlayerController_2": their context is the PlayerMaster, so
  Potential's nova, Optimism's explosion and the On My Mark / You Have My Shield spawn
  checks work off the player's own skills. The mind-side activation is still what makes
  the pawn-context evaluator true (`doppelskill eval`: pawn=True, mind=True) and stays.
- **Diversify**: the AI graph's shotgun check hangs off a zero-delay
  `OnBehaviorSequenceEnabled` link that never fires on our clones (its +0.3 s sibling,
  Potential's nova, does; the data is byte-identical to TPS). `skills.apply_clone_flags`
  sets `GD_Quince_JackClone.Flags.HasShotgunSkill` on the clone after
  `InitializeBehaviorProviders()` (`FlagDefinition.SetValue(ContextSource=pawn, Value)`;
  the flag's resolver chain maps the pawn to its mind); the wrist-laser projectiles read
  the flag and become blasts. `doppelskill flag <path> <0|1>` for experiments.
- **Optimism's missing health** (user-measured in TPS): max health stays; each new clone
  spawns with health missing, 5% per Digi-Jack death this cast (10% per wave), floor
  17.5%, reset at cast. Applied when the clone's pool settles (0.5 s), before the first
  decay tick. Counted in Python: Optimism's own graph caps `Att_Optimism_KillCount` at 7.
- The splash-screen "MainGameRefs mislinked" crash showed up twice, each time on the
  launch right after a hard kill of a hung game (once before any mod Python ran); a plain
  relaunch works. Not a mod bug until it repeats on a clean relaunch.

### Skill functionality, fourth pass: Free Enterprise and the rest (2026-09-14, v43-v49)

Every one of these was a TPS-vs-BL2 difference in the *engine*, not in the skill data:

- **Event parameters.** TPS's native raisers (`SkillDefinition.OzOnFriendlyDamaged(ConsumerHandle,
  SkillInstigator, DamageSource, DamagedFriendly, Enemy, Damage, Health, MaxHealth)` etc.) filled
  the event's output variables; a graph output picks its parameter by `ConnectionIndex`. Python
  raisers passed nothing, so Accountability's first node compared an empty Enemy and stopped.
  `skills.fire(..., params=event_params(...))` now hands `ActivateBehaviorEventFromScript` the
  `BehaviorVariableValue` array in the native order (`VariableType` 5 object / 3 float).
- **Parameter index shifts.** TPS's `OnDamagedEnemy`/`OnDamagedByEnemy` have an extra
  `OxygenDamageDone`, so every output after it is one index off in BL2. Audited every graph:
  Sponsored By's Torgue boost (HitLocation 7->6), Compound Interest (ExcessDamageDone 8->7),
  Delegation (DamageSource 6->5); fixed in v44 with `upk_set_tag ...
  ConsolidatedVariableLinkData[k].ConnectionIndex`.
- **Sponsored By** ("bonus from the last gun you held"): BL2's `OnWeaponSwapped` carries the NEW
  weapon, so the boost followed the gun swapped to. TPS's separate `OzOnOldWeaponSwapped
  (SkillInstigator, OldWeapon)` is what the skill was built on: v45 renames the graph's two
  swap events to it and `skills._on_weapon_changed` (WillowPlayerPawn.WeaponChanged) raises it
  with the previous main weapon. Cryo/laser leftovers re-pointed (v43): `WeaponDamage_Is_Ice`
  -> `_Amp` (evaluator + the graphs' variable tails), `DmgType_Ice_Impact*` -> slag impact,
  `Status_Ice` -> `Status_Amp`, `OzWillowDmgSource_Laser` constraints -> bullet.
  HUD: the boosts were TPS "subroutines" (`TRACKEDSKILL_Subroutine`, no SkillIcon; TPS's
  `UI_HUD_Qu_Sponsored_Icons` is a one-frame movie its HUD drove by script -> black in BL2), so
  v46-v48 make them `TRACKEDSKILL_Triggered` with eight single-image icon movies cloned from
  Gaige's wrapper (the v34/v35 recipe: clone under an 18-char name, `upk_swf_rename_image`,
  texture next to the movie, `upk_inline_texture -repaint` from umodel PNGs of TPS's logos).
  v49: Scav -> Bandit in the card text and a repainted Bandit wordmark (placeholder art).
- **Money Is Power**: cash pickups never reach `OnCurrencyChanged` (only spends do; the earlier
  replicated-value diff reported pickups as spends). The cash item's own `OnUsed ->
  Behavior_IncrementPlayerStat(STAT_PLAYER_DOLLARS_COLLECTED_FROM_CASH_DROPS)` is the hook
  (`_on_cash_stat`); spends still clear stacks through the currency delta (`args.ChangedCurrency`).
- **Jack's Cache at 0 grenades**: TPS's `JacksCache_Active` also set `CanThrowGrenadeWithoutAmmo`
  (no such attribute in BL2, sunk on import), so the input died in `CanAffordGrenadeCost` before
  the throw-override the skill listens on. That check is answered yes while the cached throw is
  armed (`_on_can_afford_grenade`, PRE hook returning `(Block, True)`).
- **Potential in FFYL**: BL2's downed input mode drops the action-skill key before
  `StartActionSkill` (no trace at all). `WillowUIInteraction:InputKey` (the SDK keybind hook)
  fires in every state: with Potential graded and the pawn injured, the bound key calls
  `StartActionSkill()` directly and the native activation accepts it.
- **Integrity**: TPS's `HealthStateExpressionEvaluator` has `bUsePercentage`/`HealthPercentage`;
  BL2's only `bDead/bInjured/bHealthy`, `Evaluate` is native (no hook path) and it fails for the
  enemy-mind context whatever the flags. `_on_integrity_conditional` blocks the two conditionals'
  script and, when the enemy is under 40%, fires their output link 1 through
  `BehaviorKernel.ActivateBehaviorOutputLink(KernelInfo, 1)`; what the script itself does.
  The bonus is a second damage event two frames after the hit (TPS's HUD folded same-frame
  numbers together; BL2 popped 25 then 10), so `_on_display_damage` blocks the hit's
  `DisplayRecentDamageForPlayer` popup, re-issues it with the bonus added (hit x 0.08 x grade,
  x4 on the first-hit branch) and swallows the bonus's own popup: one 35.
- `UObject._path_name()` writes `Outer:Sub.Sub` (colon after the outermost object); compare
  paths with `.replace(":", ".")` or the hook silently never matches (cost two test cycles).
- `Skill.SkillState`: 1 = Active, 2 = Paused, 0 = Deactivated (from the trace).
- Still TPS-only events nothing raises yet: `OzOnFriendlyEnterInjuredState` (Commitment, Teamwork:
  a co-op friend downed), `OzOnExitedVehicle` (Incentives), `OzOnDuelEnded` (Compound Interest);
  `OnBledOut` (Inspire, Merger, Money Is Power) is a BL2 event and untested.

### Compound Interest's effects (2026-09-14, v50-v56)

- **The payout burst** (`part_CompoundInterest_Explosion`, v53) loaded only after a copy-tool bug
  was found: UE3's `Distribution*` classes are `UComponent`s, and a component's export data
  starts with `TemplateOwnerClass` (an object ref, always `None` in cooked data) and THEN
  `NetIndex`. `upk_copy_exports` wrote its usual `-1` NetIndex at byte 0, which made the curve's
  TemplateOwnerClass import #1 (an AkEvent); "Fatal error!" at "Searching for downloadable
  content" for three builds, even with the particle unreferenced. Both copy tools now write
  `(0, -1)` for components. The Money emitter flies TPS's `Doppel_Money_Smesh` (v55,
  `upk_fix_tps_mesh_copy.py`: rebases the cooked lazy-array file offset at ~tail+104, remaps the
  element material ref, dequantises the packed positions, inserts BL2's tail byte) in Deathtrap's
  digistruct cube material.
- **The floating "$ 170" counter** (`Part_CompoundInterest_Number`, v54-v56). TPS's particle is a
  copy of BL2's own particle damage number (`FX_CHAR_Damage_Matrix.Particles.Part_Dynamic_Number`,
  Startup), so the digits simply use BL2's `Mat_Number_SixDigit` (the value rides in vertex alpha
  via the `NumberValue` particle parameter, colour in `NumberColor`). The "$" and the coin are
  byte-copies of BL2's `Mat_Number_K`; a 17-instruction pixel shader that draws its glyph in a
  seven-cell strip at `u' = 7u - 4 - 0.4*(digits-1)`, i.e. right after the last digit; with
  re-Id'd trailers and, in our SeekFreeShaderCache (`digijack_shadercache.GLYPHS`), the same
  shader with two `def` constants changed: "$" at `7u - 2 + 0.4*(digits-1)` (one cell left of
  the first digit), the coin at `7u - 3` on TPS's 840x120 coin sprite (middle cell, the number
  sits on it). Textures in that shader's convention: red = emissive (times NumberColor), blue =
  opacity; TPS's `Tex_MoneySign` already is. Both need a black margin; outside its cell the
  shader clamps to the texture's edge column, and any glyph pixel there smears into a line
  across the whole sprite.
- `upk_grep_names.py` scans a whole cooked install's name tables (python-lzo, chunks covering
  the table only) in seconds; how the number materials were found.
- **The counter's life** is a `WillowServerSideProjectile` spawned by `CompoundInterest_Active`
  (a skill hosted on the enemy) from one of four Compounding sequences. In BL2 `bAttachToContext`
  leaves it loose (no `FX_Mark` socket on BL2 pawns) and the sequence's `Behavior_Destroy` of its
  saved `FX_ProjectileN` never removes it; `Destroy()` from the mod is refused too (`False`, like
  the clones). `skills._on_ci_spawn` books each counter per (enemy, slot) and bases it on the
  pawn (`Physics = PHYS_None`, `SetBase`), `_on_ci_destroy`/`on_enemy_died` hide it and set
  `LifeSpan = 0.1` so the engine deletes it from native code. A refused Destroy leaves the object
  alive: never forget a seen counter, or the next spawn scan adopts the corpse's.

### Merger, Leadership's popup, and the last three skills (2026-09-14/15, v57-v64)

- **Merger's beams** (v57 TPS `Part_Jack_WristLaserBeam` on `FireMode_Merger`, v58 the Maliwan
  laser start/end AkEvents in our SFX bank on `FiringModeSoundDef_Merger`). The geometry is
  driven from `skills._merger_tick`, not the emitter: `beamdump` (same file in both games)
  showed TPS starts each beam at the FIRST-PERSON wrist socket with its lateral offset scaled
  x3.45 (so the beam hides behind the gauntlet) and aims every beam at one point on the
  crosshair ray; the eased minimum of the beams' own hit distances (`MERGER_ORIGIN_MODE="tps"`,
  `MERGER_FP_SCALE`, `MERGER_CONVERGE_RATE`; the "shared" entry must be excluded from that
  minimum or it ratchets down forever). Socket placement is done in the bone frame
  (`GetBoneLocation/GetBoneQuaternion`), and the socket/manager lookups are path-cached
  (`find_all` per tick was 45 ms). Console: `doppelskill beamshift/beamscale/beamlead/beamk/beamorigin`.
- **Leadership's revive popup under the duration bar**: the HUD's `p1.dying1` module is
  `swapDepths`'d above `p1.activeAbility` (`_raise_revive_module`, restored later); GFx calls
  go through `GFxObject.Invoke(Member, args=[ASValue(Type=2, N=...)])`.
- **Laser Surplus** (v59 Bandit icon for Sponsored By; v60-v64 visuals). BL2 has no slam, so it
  fires on a grenade throw: `WillowPlayerController:ThrowGrenade` (PRE) gated on
  `bThrowingGrenade` and `CanAffordGrenadeCost` (no cone on an empty pouch or key spam), then
  `ActivateSkill(LaserSurplus_Active)`. The TPS tracer/impact particles are copied as-is; their
  TPS materials are rebuilt at runtime as MICs of BL2's `Mat_FX_Unlit_Add_MS` /
  `Mat_Basic_FX_Unlit_Tran_MS` (`FX_RUNTIME_MATERIALS`, `_fx_apply_materials`; the v60 package
  clones carried TPS static permutations with no BL2 shader map and rendered as checkerboards).
  `Laser_Default_Comp` is a channel pack (R streaks, G core, B glow); read as RGB it is green;
  v64 ships a single solid-line texture (`laser_bolt_solid.png`, `upk_inline_texture.py -repaint`)
  with the hue from the particle colour and `p_color` x2.5 for TPS's CoreStrength. The cone
  spawns from the view location (`bSpawnFromContextViewLocation`, `LS_CONE_OFFSET`); impacts use
  BL2's incendiary bullet burst. Description string set with `upk_set_str.py`.
- **Inspire**: the line plays from `_on_dialog_event`; screen effects via
  `pc.ShowScreenParticle(InitParams=node.Parameters)` with the TPS screen particles, the
  action-skill bar hidden for their duration (screen particles are world-rendered; the HUD always
  draws over them). Disillusion is a 50% roll on going down (`_disillusion_tick`).
- **On My Mark's grenades** whiffed until the projectile was built the way the native throw does
  it: `SpawnProjectile` -> `InitializeFromDefinition(..., bSkipOnSpawn=True)` -> copy the mod's
  attributes -> `OnGrenadeSpawned` on the mod and every `*ItemPartDefinition` -> enable the
  projectile graph's sequences (`Delivery_Lob`, `Payload_*`) through
  `BehaviorKernel.ChangeBehaviorSequenceActivationStatus` -> `Init(Direction)` -> `DoOnSpawn()`.
  `DetonateProjectile()` takes no arguments; `Explode(HitLocation, HitNormal)` is the fallback.
- **Promote the Ranks' Digi-Missile Barrage**: the badass AI tree gates on the flags
  `IsBadassDigiJack` and `CanFireUp`, neither of which reaches a hand-spawned clone, so
  `arm_badass` sets them (`FlagDefinition.SetValue`). TPS-only assets on the barrage projectiles
  get BL2 stand-ins (`BADASS_FIXUPS`: skill damage source, launcher muzzle flash, rocket trails
  through `ProjectileDefinition.InFlightEffects`).

### The streaming package was never rooted (2026-09-15, `rooting.py`)

The fatal crash on "save-quit, continue, summon" was the last symptom of one cause: nothing
keeps `GD_Doppelganger_Streaming` alive. BL2 keeps a character's on-demand package resident
through the `Engine.ObjectReferencer` cooked into the file, held in
`WillowPlayerPawnDataManager.LoadedOnDemandPackageReferencers`; our package is registered by
NAME only (so the native loader neither hangs nor rejects it), so the engine never picks that
referencer up. Every object of ours that no live actor or skill happens to reference is purged
by the next periodic GC: the badass archetype and balance, Jack's AkEvents and the TPS particles
came and went between casts (each cast paid a 250 ms `load_package`), the once-only package
fix-ups silently reverted, the reskin's cached `SkeletalMesh` wrapper started failing
"not instance of SkeletalMesh" (its memory had been reused), and a cached badass archetype
wrapper finally pointed at freed memory during a spawn.

Fix: our own `ObjectReferencer` in `Transient`, constructed with `RF_RootSet` (0x4000, verified
at runtime against the engine's own rooted `Transient` package), referencing every object of ours
in the file; ~4900 paths read from the .upk's export table at runtime (`ROOT_KEYS`; the foreign
forced-export packages are left alone so BL2's copies keep winning). Built on the first gameplay
tick with Jack in play, probed every 3 s (a missing sentinel object means "purged": reload and
re-root), rebuilt after any fallback load, released when another character is played. Alongside
it every cache of a package object in `digijack.py` now stores a PATH and re-finds it
(`_resolve_first`, `_get_pawn_archetype`, `_asset_cache`, `_cached_ai_class`, the balance
fields). Console: `doppelroot [status|refresh|reload|release|gc]`; `gc` runs the engine's
`obj garbage` and prints the status before/after, so the rooting can be verified in one session.

### Digi-Missile Barrage visuals (2026-09-15, v65)

- **Jack's Promote the Ranks lines** were never triggered: in TPS the summon graph fires
  `VOBD_Gen_Start_Askill_Promote` on the player right after each badass spawn
  (`Behavior_TriggerDialogEvent_129/130` off the badass branches of `ActionSkill_SummonDigiJack`);
  `skills.on_clone_spawned` now does the same for a badass.
- **Trails pointing nowhere**: BL2's rocket trails are local-space emitters that fire backwards along
  the projectile's rotation, and every BL2 rocket sets `bAlwaysOrientInDirectionOfMovement`; TPS's
  barrage projectiles leave it off. Set at fix-up time on both definitions.
- **The comet itself** (v65): TPS puts `FX_CO_FinalBoss.Particles.Part_FinalBoss_MortarProjectile_Fire`
  on both barrage projectiles' body-composition `ParticleSystemComponent`s (scale 2 / 0.8); our copy
  had the template NULLed (TPS-only). BL2 has no such particle (`upk_grep_names`: nothing named
  MortarProjectile), so it is copied from Jack's TPS streaming file with its children into
  `Quince_FX.Particles.Part_BadassShot_Fire` (`build_v65.py`; the copier's `FX_CO_FinalBoss` package
  exports are parked under `Quince_FX`). Six emitters: two `ribbon_dark` ribbon tails
  (`Mat_FinalBoss_ProjectileTrail_Trans` on TPS's `ProjectileTrail` streaks), a local-space head flare
  (`Mati_SlagFlare`), `Embers` and a spawn burst (`Mat_GlowingEmbers`, textureless), and a 4x2 SubUV
  crackle (`Mat_EridianBolts_Omni` on `Bolts_Omni`, a channel pack: R bolts, G radial glow). All four
  materials are TPS-only: package MIC clones of BL2's FX masters (`MI_FX_MortarTrail` translucent,
  `MI_FX_MortarGlow` / `MI_FX_MortarBolts` additive) carry the inlined textures (`ProjectileTrail`
  512x256; `Bolts_Omni` re-encoded as the greyscale composite R + 0.35 G), and the runtime MICs in
  `skills.FX_RUNTIME_MATERIALS` (`MortarTrail`, `MortarBolts`, `Sparkle` for the flare/embers) take
  over before each barrage (`arm_badass` -> `_fx_apply_materials`; unnamed emitters are matched by
  object name). `BADASS_FX_MODE` / `doppelskill barragefx psc|inflight|both` chooses between the
  cooked component (TPS's slot) and BL2's `InFlightEffects` slot in case the component does not play;
  `doppelskill fxmaster <material> add|tran|subuv` swaps a runtime material's master live.

### Export names with numbers (v66, 2026-09-15)

`doppelroot missing` listed 606 objects of ours as not resident: every particle module, emitter, LOD
level and behavior provider our own tools had copied or cloned. They were loaded and working; but
unreachable by path. UE3 builds every FName from a string by splitting a trailing `_<digits>` (no
leading zero) into the name NUMBER: the engine stores `ParticleModuleSpawn_14` as
`('ParticleModuleSpawn', 15)` and `FName("...ParticleModuleSpawn_14")` from a path is that same pair.
`upk_copy_exports` / `upk_clone_exports` / `upk_rename_export` wrote the whole display string as the
name (number 0), so the display matched and every reference by index worked, while
`find_object` by path could never match; the reason `_fx_apply_materials` had to walk particle
systems by property. All three tools now split through `upk_fix_archetypes.split_fname`;
`upk_fix_name_numbers.py` rewrote the 493 existing entries in place (v66; references are by
index, nothing else moves).

### Comet materials, the skill-cosmetics audit and hold-to-retract (2026-09-15, v67-v68)

- **Squares instead of sprites** came from three separate things, found by isolating emitters with
  `doppelskill comet <ribbon|flare|embers|bolts|burst|all>`: (1) BL2's SubUV master
  (`Mat_FX_Unlit_Add_SubUV_MS`) samples `SubUV_Texture`, not `Emissive_GP`; the override was
  silently ignored and every particle drew the master's flat white stub; (2) the bolt sheet's
  greyscale composite carried the wide radial glow channel, lit to the cell edges (v67: R + 0.4 G^3);
  (3) TPS drives the comet at HDR colours (flare x10, bolts x3-10, ribbon x1-5, a 128-unit burst with
  alpha 0) through materials with their own falloff; on BL2's additive masters a soft flare at x10
  clips into a flat square. The flare/embers now use the translucent master (shape from opacity),
  the ribbon the only additive master compiled for beam/ribbon emitters (`Mat_FX_Unlit_Add_2-Sided_MS`),
  the curves are trimmed in the modules (`COMET_TONE`) and the burst is disabled. Those colours are
  MEANT to clip; (1, 0.1, 0.01) x10 lands at (1, 1, 0.1), a yellow core fading through orange to
  red; trimmed to x0.15 the comet went plain red. Master parameter names come from dumping the
  masters in WillowGame.upk (`Emissive_GP`/`Opc_GP` + `Emissive_GP_Channel`/`OPC_Mask_Channel`
  static masks + `sw_SingleGP_or_DXT5`; SubUV: `SubUV_Texture`, `SubUV_Channel`, `p_color`).
- **Cosmetics audit** (every Behavior_SpawnParticleSystem / ScreenParticle / PostAkEvent /
  TriggerDialogEvent under the skills, TPS vs ours): Compound Interest's payout burst was NULL on
  three of its four Compounding sequences (v68 wires it); Best Foot Forward's kill arrow
  (`Part_BestFootForward_Up` = BL2's Goliath level-up mesh + Lilith's flare, all Startup residents)
  and On My Mark's target marker (`PS_LaserGuided_Target`, BL2 materials) were never imported (v68
  copies both; the marker is spawned from `skills._omm_show_marker` through the emitter pool with the
  trace/stop sounds); Integrity's E-tech burst (`Part_EridianExplosionSmall`) is cooked into three BL2
  maps only, so BL2's small slag explosion stands in at fix-up time. Incentives has no cosmetics in
  TPS (a 10 s fire-rate/accuracy buff on weapon swap, no graph FX, no sound). Still open: TPS's target
  painter beam on On My Mark (`Behavior_FireBeam` with `FireMode_TargetPainter` from the weapon's
  SnapZoom socket; the node's native signature takes kernel/context structs), the clone laser shot
  sound (`Ak_Play_Cork_Wep_Laser_Maliwan_Shot_Short`, needs the v58 bank surgery) and the clones'
  melee hit sound (`Ak_Play_Imp_Axe_Flesh`, a map-cooked BL2 event).
- **Hold to retract**: TPS ends Expendable Assets early on a held action-skill key, then
  `Skill_EndActionSkillEarly` ("Retract Drones", 3 s) adds `Att_ExpendableAssets_EndEarly_
  CooldownRefundRate` x 0.4 to the cooldown's consumption rate, the rate being remaining seconds x 0.68
 ; 82% of the unused duration comes off the cooldown. Here: the action-skill key while the skill runs
  starts a timer (`WillowUIInteraction:InputKey`, press/release); a release before 0.75 s is the tap
  (On My Mark), the tick past 0.75 s calls `digijack.end_action_skill_early` (the empty-bar path:
  de-rez, deactivate once the clones are gone) and a POST hook on
  `WillowPlayerController:StartActiveSkillCooldown` takes the refund off `SkillCooldownPool.Data`
  (`ResourcePool.SetCurrentValue`). Corrections after testing: BL2 fills the cooldown pool at CAST
  (`StartActiveSkillCooldown` fires with the next activation), so the refund is applied from the tick
  once the controller reports the cooldown running; and, like TPS's 3 s skill, drained over 3 s
  (a fast charge-back, then the normal cooldown) rather than as a lump; the pool's counting direction
  is measured on the first slice. Integrity's bonus shows as its own damage number (TPS does; the
  merge is kept behind `INTEGRITY_MERGE_NUMBERS`), its burst is spawned on the enemy from the
  conditional hook, and Best Foot Forward's arrow is imported but off (`BFF_ARROW_ENABLED`): TPS
  shows nothing either; the node lands on the controller there too, or it is cut content.
- **v69**: Integrity's real burst. TPS uses BL2's own `FX_WEP_Explosions.Particles.Eridan.
  Part_EridianExplosionSmall`, which BL2 cooks into three map files only; it is copied from
  `Grass_Cliffs_Dynamic` as a forced export with the three of its materials that live there
  (`Mat_CrabPortalDistortion`, `Mat_EnergyHoleSparkles`, `Mat_ShockTrail`; their textures and the two
  other materials are Startup residents reached through imports; only `T_Liquid_Puddle_GP_02` is
  map-cooked too and stays an import). Copying a BL2 material keeps its shader-map Id and a BL2 texture
  its Textures.tfc offsets, so nothing needs re-shadering or inlining.

### Class mods (2026-09-15, v70-v73, `classmods.py`)

- **Data** (v70, `build_v70.py`; rebuilt as v72 with the fixed copier): from `Quince_Startup_SF`
  the twelve ClassModDefinitions with graphs and 41 prefix parts, the seven balances + part lists,
  the six rarity pools, the pocket-watch mesh/physics/13 material instances/3 textures (inlined),
  the COM-only attributes (`D_Quince_Attributes`, `GD_Quince_ClassMods.Misc`) and skill-grade
  modifiers, and `GD_Quince_AttributePres` (COM stats + 27 skill presentations, v73). TPS's
  `GD_Cork_ClassMods`/`GD_Cork_ItemGrades` are BL2's `GD_ClassMods`/`GD_ItemGrades` (same objects;
  only `Prefix_Eridian_Vanquisher` is missing) -> `upk_copy_exports.py -remap-imports=`. Eridian
  Vanquisher became **Slayer Of Terramorphous** (BL2's own `Prefix_Z_SlayerOfTerramorphous` part,
  def/balance/pool renamed `_Z_SlayerOfTerramorphous`) and Celestial Doppelganger **Legendary
  Doppelganger** (prefix text + object names). The Legendary COM's "All Hyperion All the Time" reads
  `WeaponTotalAutomaticFiringTime`, a TPS attribute over a property BL2's WillowWeapon also has --
  copied from TPS Startup into `GD_Quince_ClassMods.Misc`; its max clamp through Salvador's
  `Att_KeepFiring_TimeActive` never binds and is switched off rather than copying a second object onto
  a BL2 path (`GD_Mercenary_Skills` is Salvador's package: same-path copies overwrite the real thing
  in co-op).
- **The copier bug** (v70/v71 shipped it): `upk_copy_exports.py` remapped a 4-byte-per-element
  array as objects only when its name was on a hand list, so `TitleList`, `PrefixList`,
  `ClassModDefinitions`, `CustomPresentations`, `Attributes`, `Bodies`, `BodySetup` kept TPS's raw
  indices (a COM's title was `Engine.ParticleModuleSpawn`). Now `object_arrays.json` (every
  ArrayProperty's element class from the script packages, `upk_object_arrays.py`) decides, unknown
  arrays are noted, and `upk_verify_copy.py ours source -remap-imports=... -prefix=...` audits every
  copy against its source (BAD = wrong path, NULL = dropped). `upk_relink_from_source.py` uses the
  same catalogue. Also new: `upk_compact.py` (rewrites the package without dead bytes; 135 -> 45 MB;
  only inline bulk-data offsets are rebased, verified export by export; run the relayout after it).
- **Runtime** (`classmods.setup`, at the menu's `NotifyDlcRefreshComplete`; the startup last-save
  load follows it; and re-checked every 10 s from Jack's tick, since each map makes a new
  `AssetLibraryManager`): `RequiredPlayerClass`/`PlayerClassId` -> our class id; the class id's
  `CommonClassMods`..`LegendaryClassMods`/`SlayerOfTerramorphousClassMods` -> our pools (BL2's
  generic `Pool_ClassMod_0x` are empty placeholders the game swaps for the present class's own);
  `OverrideMaterial` -> a runtime instance of BL2's `Master_ClassMod_02` with the TPS instance's
  parameters (TPS's instances carry a static permutation no BL2 cache holds -> flat colours); the
  card's "+N Skill" lines from our presentations appended to BL2's global
  `GD_AttributePresentation._AttributeList` lists.
- **Saving** was the hard part. The save encodes every asset as (library type 4 bits, sublibrary,
  asset) with a per-item SKU (8 bits, `AssetLibraryManager.SKU_ID_BITS`), resolved through
  `RuntimeAssetLibraries` (one `SKURuntimeLibrarySet` per DLC package, built from
  `[DlcAssetLibraries]` inis). A set of our own under id 26 encodes (`doppelcom encode` round-trips
  through `AssetLibraryManager.Encode/Decode`) but the encoder picks an item's SKU from its
  balance's `DlcItemSet` (`DownloadableItemSetDefinition.PackageDef`), and that item set makes the
  COM DLC content: the native licence check (`DownloadableItemSetDefinition.CanUse` ->
  `IsLicensed`, keyed on Steam-owned content; a compat-installed folder is never licensed, no hook
  reaches a native-to-native call) refuses it ("Requires Doppelganger") and drops it from the save.
  `doppelcom probe` asks those natives directly. Final route: the COMs are **main-game items** --
  three `PackageAssetSublibrary` objects (definitions, prefix parts, balances; `AssetPaths` relative
  to the sublibrary's outer package, as Tulip's) appended to the base game's `PackageAssetLibrary`
  of each type in the SKU 0 set (ItemTypes #103, ItemParts #6, Balance #141 at the time of writing --
  the index shifts if another mod adds sublibraries before ours, which would re-point saved items).
  The PackageDef's id is 26 (protobuf field 45 of a save = the class's DLC package id; changing it
  between save and load hangs the startup last-save load; three "searching for downloadable
  content" freezes were that, not the install pass).
- Diagnostics kept: `crumbs.py` (kill-proof breadcrumbs, `Plugins/doppel_crumbs.log`, ENABLED
  flag), `dlcbundle.CALLS_TRACE_SECONDS` (all-calls trace from the install), scratchpad
  `bl2save.py` / `bl2serial.py` (SHA1 + LZO + WSG + Huffman -> protobuf; saves are in the
  OneDrive-redirected Documents). Console: `doppelcom status | setup | probe | encode <leaf> |
  give <rarity|all> [level]` (spawn + `WillowItem.DropFrom` at the player's feet).

### Class mods, second pass: new COMs, cards, makers, kill skills (2026-09-15, v74-v79)

- **New definitions** (v74, `build_v74.py`, all under `GD_Quince_ClassMods.A_Item_Doppelganger`):
  Slayer Of Terramorphous rebuilt on BL2's Gaige Slayer template (burn damage, burn chance, max
  health; the other classes' stats; the class id's `SlayerOfTerramorphousClassMods` pool); three
  Tubby legendaries on the Lobelia template; **Legendary Economist** (Supply and Demand, Incentives,
  Marginal Benefit, Taxation of Trade Routes, Lean On Me; gun damage + swap speed), **Legendary
  Antagonist** (Collaborate, Delegation, Winning, Best Foot Forward, Synergy; cooldown rate),
  **Legendary Protagonist** (Bolster, Hero Pose, Take Their Freedom, Persistence, Supply and Demand;
  max health + team shield capacity); via `LobeliaClassMods` -> `Pool_ClassMod_Doppelganger_07_Lobelia`
  (level-62 gate) -> `_07_Lobelia_Rolls` (one balance per legendary); **Conjurer** + eight alignment
  defs (Absolute Advantage, Taxation of Trade Routes, Just Compensation; the alignment prefixes decide
  the stats) via `AsterClassMods` -> `_08_Aster`; **Projection** (Holodome: Hyperion gun damage +
  accuracy instead of TPS's slam damage; Best Foot Forward, Absolute Advantage, Company Man; drop
  source still undecided). Each legendary uses the material of the COM it is named after; Projection
  got its own `Mati_ClassMod_PocketWatch_Projection`. Chronicler of Elpis parked (cryo stats).
- **Cards** (v75, `build_v75.py`): the BL2 templates' tilted `UIMeshRotation` (0,20936,3644) -> the
  pocket watch's (0,32768,0); the Economist's sniper-template `UIStatList` (sniper-constrained lines)
  trimmed to gun damage + swap speed and the Antagonist's inherited "Increases Action Skill Cooldown
  Rate" blurb dropped with the new `upk_truncate_array.py` (struct and object arrays; re-emits the
  export at EOF, relayout after); the Protagonist's shield line marked team (`Att_TeamConstraint`).
  CEO "-25% Team Accuracy -25%" / VIP health regen doubled numbers: TPS's ClassMods_Only presentation
  overrides for `WeaponSpread`, `AccuracyMaxValue`, `HealthPassiveRegenerationRate` copied to
  `GD_Quince_AttributePres.ClassMods_Only` and appended to BL2's `ClassModOverridePresentationList`.
- **Makers and rarity** (v76-v78): the maker comes from `ClassModDefinition.ManufacturerOverride`,
  not the balance's `Manufacturers` (Economist/Protagonist/Conjurer Hyperion, Antagonist Bandit).
  Balances cloned from TPS's legendary balances ignore BL2 part lists (every roll came out
  `Spec_Legendary`); the BL2-copied Lobelia/Aster balances with `BaseDefinition =
  BalDef_ClassMod_AllParts` roll BL2's spec/stat/penalty parts properly, so a blue Conjurer carries two
  skills like any BL2 blue. A balance's `InventoryDefinition` inherited through `BaseDefinition`
  overrides its `ClassModDefinitions`.
- **Skill grades** (`skills.py`): `effective_grade` reads `<Tree>.SkillGradeModifiers.<Skill>`, whose
  chain resolves to the live `Skill.Grade` (tree + class mod); it is the grade itself, not an add-on
  (adding it to the tree's points gave 21 Bolster decay ticks at 5/5 instead of 18). The Python-side
  magnitudes (Bolster clone health, Promote the Ranks, Integrity, the clone-side grades) use it: 10/5
  Bolster -> 21 ticks on a badass. Clones with a Protagonist on had an empty shield bar (the team
  shield modifier gives them capacity, nothing filled it) -> `_fill_bonus_shield` at spawn.
- **Kill skills and class mods** (v79): `doppelskill comsweep` starts the kill skills as a kill would,
  reads the equipped mod's slots (`WillowClassMod.IsModifyingSkill`, `AttributeSlots`) and prints
  tree + mod = expected vs the live instance's Grade for all 24 boostable skills (Commitment, Money
  Is Power and Sponsored By have no grade attribute in TPS: not boostable). A +5 Absolute Advantage
  Conjurer read Grade 5 / 0.4 free-ammo chance: its skill slots had `bRunEffectsAsSkill=False`, so
  the modifier was applied once at equip time to whatever resolved then; passives yes, a kill skill
  whose instance is created at kill time never. BL2's own COMs and the TPS originals set it True on
  every skill slot (the slot runs as a runtime skill that re-attaches as instances appear); the nine
  Conjurers and the Protagonist's first three slots are now True. The offline audit
  (scratchpad `audit_skill_effects.py`) shows every boostable magnitude derives from the live Grade
  (PerGradeUpgrade constants, a formula scaled by the grade attribute; `BASEVALUE_
  InitializationDefScalesBaseValue` with the grade as the base; or the attribute in a formula), so
  the grade reaching the instance is the whole question. Absolute Advantage's dice roll is per
  `SkillEffectUpdateIterval` (0.25 s), not per shot: free ammo comes in bursts. Accountability's fire
  rate is `Att_Accountability_FireRatePerStack` x stacks with no grade term in TPS's own data.

### Performance pass (2026-09-15/16, `perf.py`, `playertick.py`)

- **Measured, not guessed**: `perf.instrument` wraps every hook the mod registers with a timer at
  import; the ticks book their sub-steps with `perf.section`. `doppelperf` prints calls/s, ms/s,
  mean and worst call per hook and section (`reset`, `on`, `off`). First window: 128 ms of Python
  per second at 55 fps (2.3 ms a frame); the world-wide hooks (SpawnProjectile, TakeDamage,
  Conditional, damage numbers) were all negligible; the cost sat in the four per-frame ticks, and
  an engine property read through the SDK costs ~20 us, so the per-frame budget is a read count.
- **Cut**: the `HomingDiag` / `AITrace` diagnostic side mods left the game folder (archived under
  `Mods/`); `skilltrace`'s 29 breadcrumb hooks (the busiest nodes of every AI graph) and its 46
  weapon-path call hooks register only through `doppeltrace` now; the four dialog probes, the
  per-frame phase log and the per-second kill-skill / health-sample lines are off. digijack caches
  each clone's material instances for the effect's life (the component walk was a several-ms burst
  per frame during summon and de-rez), reads the game clock once per tick, drives the bar at 20 Hz.
  skills only reads skill grades when a refresh is due, polls going-down at 10 Hz. characterslot
  memoises the identity check (addresses, half a second), runs the wrist-laser tick at 20 Hz, sets
  `SetHidden` only on change, and no longer calls `load_package` per attach (a 1.6 s stall on the
  first frame of a map even with the package resident). Second window: 48 ms/s (0.9 ms a frame).
- **Merged**: the three POST PlayerTick hooks (skills, body swap, wrist lasers) are one hook in
  `playertick.py` that reads the pawn and the identity once; digijack's PRE tick stays.
- **Found on the way**: `construct_object` on an existing name re-initialises that object. The slot
  registration runs its whole body on every map (the check looks in the map's new WillowGlobals),
  so the class id lost its class-mod drop pools after the first map of a session; Jack's COMs then
  never dropped again while every other class's did. `classmods.bind_class_id` runs from the
  registration and `_pools_bound` from the 10 s check. Also: the pocket-watch mesh stands on its
  edge on a pickup (bounds 1.5 x 5 x 5.5); `SkeletalMesh.RotOrigin` lays it flat everywhere but the
  inventory icon is framed from the stored bounds (huge icons), so `classmods._on_attach_mesh_to_pickup`
  turns only the clone attached to a `WillowPickup` (`PICKUP_ROTATION_DEG`), card untouched.
- Sponsored By's boost skills activate (`doppelskill active` at cast shows
  `SponsoredBy_WeaponBoost_Vladof`); the Legendary Doppelganger's accuracy skill works
  (`doppelskill comskills` sampler); `doppelskill tracked` dumps the PRI's tracked-skill slots.

### Heads and skins (2026-09-16, `customs.py`, `build_customs.py`)

- **BL2's system**: `CustomizationDefinition` objects (name, type Head/Skin, `UsageFlags` = a
  `CustomizationUsage_*` class per character, `PackageName` = the `CD_*` file loaded on demand,
  `CustomizationDataName`, `ProfileEntryID`/`Index` = the profile's unlock bit) collected in
  `WillowCustomizationManager.AllCustomizations` (a new manager per map) and filtered by the
  `PlayerClassDefinition.EligibleUsage` of the player. Gaige is `_ExtraPlayerA`, Krieg `_B`; Jack
  takes `_ExtraPlayerC` (C..P are unused). The always-unlocked defaults are the ones in
  `GD_DefaultCustoms_*` packages (index 0 itself means nothing: Krieg's heads are index 0 too).
  Unlocks live in profile entry 300; BL2 uses indices up to 887, Jack's heads are 900.., skins
  920..; written only when the game saves the profile, so a crashed session loses them. Saves
  keep applied customizations as object paths. `WillowPlayerPawnDataManager.LoadedOnDemandPackageNames`
  is what lets a late-added CD file resolve by name; the SDK loads such files only as `<name>_SF`.
- **The packages** (`build_customs.py heads|skins|defs`, output `Mods/upk backups/customs/`, sources
  the user's TPS install): each head/skin is Gaige's same-named `CD_Mechro_*` file (decompressed by
  `upk_decompress.py`) with its data object and definition renamed to ours and TPS's content copied
  in. Heads: mesh (`upk_fix_skelmesh_copy.py`, exact now: RefSkeleton records, NameIndexMap, the one
  bulk header, the Materials slot; BL2 and TPS serialise SkeletalMesh identically, parsed to the
  end), material instance (TPS parameters, but the template MIC's BL2-compiled tail grafted on with
  Jack's textures in its slots: `upk_graft_tail.py -map`), three textures streaming from
  `CharTextures_doppelganger.tfc`, which the installer now copies from TPS's `CharTextures_quince.tfc`
  (offsets unchanged; the old file under that name was an unused copy of Tulip's cache). Skins: the
  two MICs with the base textures as imports of the streaming package's, decals/patterns from the
  template when the design matches (103 of 114), Jack's own eleven inlined from TPS's caches
  (`upk_inline_from_tfc.py`). 85 of TPS's 88 skins have a same-named Gaige template; BL1, Cricket,
  DigitalEd use BlueA's. `Doppelganger_Customs.upk` carries every definition (cloned from Gaige's,
  `upk_add_tag.py` for the missing index tags); `customs.py` loads it at slot registration, roots the
  definitions, appends them to the manager and re-checks with the class mods' 10 s tick.
- **Three load crashes, none the mesh** (found by bisecting with `doppelcustom load <X>` variants):
  the decompressor left the chunk table and `PKG_StoreCompressed` in the summary (the linker keys
  compressed reading off them); the mesh fixer's byte-wise scan for offsets/names rewrote bone
  quaternions and section headers; and a runtime-constructed definition with the same path as the
  package's export is fatal when that package loads; hence the definitions package.
- **A fourth, on hover** ("Bad name index -82/485"): `upk_graft_tail.py -map` had substituted the
  donor's texture indices at every 4-aligned int of the grafted tail; Gaige's skin base textures are
  low export numbers that also occur as FName indices in the tail's static-parameter set, so 23
  skins (the ones on templates with that layout) carried an import index where a name goes. Only the
  tail's texture list (count at +32, refs from +36) is rewritten now, and `build_customs.py check`
  scans every built package for out-of-range name/type indices, bad texture lists and import-sized
  ints past the list.
- "I Cyan't Believe It" (Skin_CyanG) was showing its leaf name: the dumper double-quotes a string with an
  apostrophe and the builder's regex only took single quotes; fixed, CyanG and the definitions rebuilt.
- Unlock sources, mined from both games' cooked packages into `reference/customization-sources.md`:
  every `GD_CustomItemPools_MainGame.Rewards.*` pool is a `KeyedItemPoolDefinition` whose `Key` the class
  id's `CharacterCustomizations[].ItemPoolKey` must match (Gaige 300..380), and the engine rolls the
  class's own pool in its place. BL2 sources: manufacturer Common = vending featured slot, Uncommon =
  kill challenges/slot machines, Epic = weapon challenges; colour skins = named enemies, missions and
  challenges; heads = BNK-3R, Warrior, Verm, Terra, Henry, three missions, one challenge. Jack's TPS set
  shares 66 pools by name; his nine drop heads + BL1/DigitalEd/Snick-It skins need BL2 keys, and 20
  items (F/G/H colours, Jacked Up, And Broke His Crown) were pack bonuses in TPS with no drop at all.
- **Drop-based unlocks** (`build_customs.py defs` also builds them into `Doppelganger_Customs.upk`;
  `customs_unlocks.json`; decisions in `reference/customization-sources.md` section 0): per droppable
  customization one `UsableCustomizationItemDefinition` + `InventoryBalanceDefinition` + one-item
  `ItemPoolDefinition`, cloned from Gaige's `GD_Mechro_Items_Tulip` / `GD_CustomItemPools_tulip`
  objects (the templates renamed into the first entries; Gaige's `Skin_BanditA`/`Head8` leaves
  collided with Jack's same-named ones on the first build). At runtime `customs.bind_unlocks()` fills
  the class id's `CharacterCustomizations` with (BL2 reward pool path, its `Key`, our pool); 77
  entries, re-done whenever characterslot re-constructs the class id and checked by the 10 s tick;
  `join_item_libraries()` appends the items and balances to the SKU 0 asset libraries the way the
  COMs do; `patch_slot_machine()` adds the five keys BL2 never drops to this map's
  `gd_slotmachine.ItemPools.SlotMachineSkins` for Jack; `ensure_defaults_unlocked()` unlocks the 21
  pack bonuses with the default head/skin. `doppelcustom unlocks` reports, `doppelcustom give
  <Leaf>` spawns an item, `doppelcustom give pool:<RewardLeaf>` rolls a BL2 reward pool through the
  keys (what a boss does).
- First in-game pass (2026-09-16): `bind_unlocks` threw `CustomizationItemData.__init__() got an
  unexpected keyword argument 'ItemPoolDefPath'`; `make_struct` by leaf name resolved a same-named
  struct of another class; the entries are now built in place with the array's own
  `emplace_struct`. Hovering "The Ripper" (and "Of All Trades") was an I/O failure on
  `CharTextures_doppelganger.tfc`: the two masked heads' diffuse textures stream from TPS's
  *Textures_quince.tfc*, not CharTextures, and the head builder had stamped every texture with our
  cache name; textures from any other cache are inlined now (`upk_inline_from_tfc.py`, as the skins'
  extras are). The default skin is "Jack's Regular Attire" (TPS's name; "Body Double" was mine).
- **Second in-game pass**: the struct behind `CharacterCustomizations` is `(ItemPoolKey,
  CustomizationItemPool)` only; the `ItemPoolDefPath` the cooked class ids show is a stale tag the
  loader skips, so the Key alone matches the keyed pool. Twelve manufacturer B/C skins rendered flat:
  in TPS their body instances are parented to the A skin's instance (`Parent -> Mati_DahlA_Body`), not
  the master; `upk_mic_merge_parent.py` folds the parent's parameters into the child (child wins),
  the child is re-parented to the master, and the parent comes along as a role of its own with a BL2
  tail so nothing in the file keeps a TPS resource. Default skin renamed "Jack's Regular Attire".
- **DLC heads and skins** (Claptastic Voyage 6 + 16, Holodome 1 + 1, Lady Hammerlock pack 4 holiday
  skins): the builder now reads every TPS DLC folder (`TPS_SOURCES`), inlines whatever streams from
  a cache other than CharTextures_quince (the 500 MB `CharTextures_marigold.tfc` is not worth
  shipping; the seven heads are 6-17 MB each, loaded on demand), and keeps profile indices stable
  through `customs_table.json` (new entries take the next free index of their kind: heads 911-917,
  skins 1007-1027; the unlock mask is a dynamic array per product, so nothing caps at 1024). They
  sit on BL2's DLC keys; `reference/customization-sources.md` section 0; with several skins per
  farmable boss key (`upk_struct_array_dup.py` grows the pool's `BalancedItems`).
- **Other Vault Hunters' heads on Jack** (`BL2_HEADS` in the builder): the Soldier's Bloody Harvest
  pumpkin (`CD_Soldier_Head_Pumpkin_SF`) is rigged to exactly the head skeleton Jack's heads use
  (Root/Hips/Spine1-3/Neck/Head, identical bind positions; Jack is on BL2's male rig), so it copies
  across like a TPS head; being BL2-compiled its material keeps its own tail and only the texture
  list is re-pointed (`upk_remap_mic_tail.py`), textures inlined from `CharTextures_flax_ct.tfc`.
  Renamed for Jack: O'-Lantern (the pumpkin), Crustacean (Axton's To The Max) and Head of Hyperion
  (Axton's Ex-Axton from the Gardenia01 SHiFT pack, on the Wedding Day key), on Bloody Harvest, Son
  of Crawmerax and Wedding Day Massacre; Troll Face moved to Tina's dice chests, and the user re-homed
  Beardy Double (X Marks the Spot), Mask of the Trickster (Torgue vendor), Rhys's Rage (Nakayama).
- **Necks**: Axton's body carries his neck and Jack's heads carry theirs, so the three Axton heads
  stop 2-7 units above Jack's collar (lowest rim per 45-degree sector: skull 146.5-151.4, crab
  139.8-151, pumpkin 142.9-147.6; the collar is at 144.3). First attempt: `upk_skelmesh_add_neck.py`
  grafted the neck ring of Jack's default head onto each as a second section (vertices re-encoded
  into the 40-byte three-UV format, own chunk with bones mapped by name, sections/bounds/LODInfo
  arrays extended, material slot 1 an import of `Mati_BodyDouble_Head`); structurally sound, but
  in game it broke head textures across the board, so it was reverted (tool kept; the cooked LOD
  layout is in its docstring). Instead `upk_skelmesh_shift.py` lowers each ported mesh (every
  vertex, both bounds' origins): skull -4, crab -3, pumpkin -2 units, per-head in `BL2_HEADS`.
- The item card said "Universal Head Customization": the usage class's `CustomizationUsageName`
  is localised per class in WillowGame.int and `_ExtraPlayerC` inherited the base value. The
  installer now writes `DLC/Doppelganger/Compat/Localization/INT/WillowGame.int` the way Krieg's
  Lilac ships his ("Psycho"), and `customs.set_eligible_usage()` sets the class default's name too.
- **v82; quote colour**: TPS shows skill flavour quotes in orange two ways. Ten skills carry the
  quote as a card line (an `AttributePresentationDefinition` with `Prefix '<font color="#c66613">'`,
  `Suffix '</font>'`, `bDontDisplayNumber`, last in `SkillEffectPresentations`); BL2 renders those
  fine. Optimism, Compound Interest and Supply and Demand had the quote inside `SkillDescription`,
  where TPS's localisation file added the tag; in the package text a `<font>` there coloured the
  per-rank stat lines below it (why `upk_set_str.py` stripped the tags on 2026-09-13), so they read
  white. v82 (`build_v82.py`) moves the three into the card-line form: Merger's quote presentation
  cloned under each skill as `AttributePresentationDefinition_9`, text set, appended to the list,
  the `<br><br>quote` cut from the description.
- **v83; wrist-laser material**: the third-person props' `Mati_WirstLasers` (TPS's instance, parent
  Jack's body instance) still carried TPS's compiled permutation (shader-map id `ec3a1ef0…`, a null
  texture slot); BL2 drew its fallback, a washed-out ghost, first noticed on the inventory model.
  Its parent `Mati_Doppelganger_Body` is BL2-compiled (`57d52f29…`, the same id as the head
  material), so that tail is grafted on with the wrist textures in the body slots (`build_v83.py`).
  Also found on the way: the status menu draws the *live pawn* through a menu camera with the game
  paused (probe: `GetInventoryPawn() == Pawn`, no `PlayerStandIn`, `bBehindView False`), so the
  player tick that drives the props' visibility never runs there; the menu's Start/OnClose hooks
  now show/hide them directly and copy the body mesh's light environment and depth priority group
  (this engine build has no view-owner DPG). Stand-in support (`PlayerStandIn.PostInitBodyComposition`)
  stays for the character-select previews.
- **v84; vehicles and turrets**: the body class carried Gaige's `DLCVehicleAnimSetMappings`
  (`BanditTechnical/LightRunner/BanditTurret_Mechromancer`, female rig) and `Pawn_CannonTurret ->
  None`, whose crew table falls back to the bandit rig's `Anim_Cannon_Bandit`; Boom Boom's cannon
  animated wrong. Jack is on the male rig (`Skel_Doppelganger_Body` has all 27 track bones of the
  Soldier's sets), so Axton's `BanditTechnical_Soldier` / `LightRunner_Soldier` /
  `BanditTurret_Soldier` / `Anim_Cannon_Soldier` are copied in from the vehicle streaming files and
  maps that cook them (an import of a package that is not a file is None from the moment ours
  loads) and the six mappings plus `AnimSets_BTechs_Mechromancer` re-pointed (`build_v84.py`). The
  turret creak/scrape foley `AkEvent`s are map-cooked and come through as None (silent notifies).
  First build crashed the main menu ("Bad name index 8891/6510"): `upk_copy_exports.py` remapped
  8-byte name arrays only for a hard-coded list of property names, and an AnimSet's
  `TrackBoneNames` came through with the source's indices; it also left `Sequences` raw because the
  catalogue calls it "mixed" (names in one class, objects in another). Now the catalogue's all-name
  arrays are remapped, and a mixed array with 4-byte elements is read as objects (a name is 8 bytes,
  so that is the only possible reading). Verified by parsing all 209 copied objects and
  `upk_verify_copy.py` per set. Head renamed: Crustacean -> "Crawmerjax".
- **Housekeeping (2026-09-17)**: HomingDiag / AITrace (BL2) and HomingDiag / AITrace / DigiJackDump
  (TPS) diagnostic mods and their settings deleted; `perf.ENABLED` defaults to False (`doppelperf
  on` for a session); the `beamdump` diagnostic import and the stage-1 `doppelcustom test` path
  (runtime definitions borrowing Gaige's packages) removed; stray dump files cleared from the
  deployed folder. The shipped runtime is exactly: `__init__ characterslot classmods crumbs customs
  digijack dlcbundle dumpinfo jackbanks perf playertick rooting skills skilltrace
  wwise_bank_tool` + `customs_table.json` + `customs_unlocks.json`.
- **Release packaging** (`build_release.py [version]`): the Athena release the user pointed at is
  simply the game folder's layout zipped (packages, a DLC folder's audio, `sdk_mods/<mod>`), a
  player README and a `MANIFEST.txt` of every file with size and sha1; it ships TPS-derived content
  and replaces three stock files. Ours replaces nothing: `DLC/Doppelganger/Compat/*` (contver,
  WillowDlc.ini, the localization overlay, the TFC, the four audio pcks), `DLC/Tulip/Compat/Content/`
  (streaming v84, Doppelganger_Startup_SF, Doppelganger_Customs, the 132 CD packages),
  `WillowGame/CookedPCConsole/GD_Doppelganger_UI.upk`, `sdk_mods/Doppelganger/` (15 modules +
  2 JSON) and `sdk_mods/settings/Doppelganger.json` (`enabled: true`, so it is on without a
  visit to the mod menu). Game files are taken from the live install (asserted to be the backed-up
  v84 build), the code from the repo. First build: 0.9.0, 162 files, 264 MB, 147 MB zipped, into
  `Mods/release/` (git-ignored). The old `install_dlc.py paths` search-path edit of the user's
  WillowEngine.ini is not in use (the DLC Content folder is empty; everything resolves from Tulip's).
- Console: `doppelcustom status | unlocks | pools | bind | give <Leaf|pool:X> [level] | register |
  unlockall | lockall | load <X> | headmesh <X> | apply <Leaf>`; `pools` lists every reward key
  resident in the session (main game + installed DLCs) with what Jack rolls for it, and
  `give pool:<leaf>` rolls any of them (`pool:Head2`, `pool:AlliumXmasHeads`, `pool:AsterSkin`).

### New-character defaults (2026-09-17)

A fresh Jack had no head or skin (headless in the inventory, blank in the character-select
preview until a head was picked). A new character is built from Profile_Doppelganger, a copy of
Gaige's Profile_Mechromancer whose AppliedCustomizations[5] (slot 0 head, slot 4 skin, from
CustomizationType.PRICustomizationIndex) are empty; the engine's fallback used to find "Jack's"
defaults only because the shipped default packages carried twins of Gaige's default definition
paths (GD_DefaultCustoms_Tulip.Mechro.*, usage ExtraPlayerA). With Jack's defaults now his own
(GD_DefaultCustoms_Doppelganger.Doppel.*, usage ExtraPlayerC) that fallback found nothing. Fixed
three ways: customs.seed_default_profile() writes the two defaults into the template at
registration; customs.ensure_pawn_customized() asks for them through the PRI on a Jack pawn that
has no head/skin data (characters made before the fix); and the two default packages were
rebuilt so their definitions are GD_DefaultCustoms_Doppelganger.Doppel.* with Jack's usage,
which also removes the twin that shadowed Gaige's own defaults whenever Jack's were loaded.

The first rebuild crashed the main menu with "Ran out of virtual memory". Two mistakes stacked:
the rebuild started from upk_find_refs.inflate() output, which kept the compressed summary
(6 and 9 chunk entries, CompressionFlags 2), so the linker tried to decompress plain data; and
the in-place repair of that summary used upk_decompress.py's recipe, which took the summary
tail (PackageSource, AdditionalPackagesToCook, TextureAllocations) from the inflated bytes
between the chunk table and the name table. In the compressed file the tail follows the chunk
table and precedes the first chunk; in the decompressed layout it follows CompressionFlags
directly, ending at NameOffset. Reading it from the wrong place only works while the table is
shorter than the tail (the stock 4-chunk packages, whose truncated tail happened to read as
"no texture allocations"); with 6 or 9 chunks the slice assignment grew the file by 24 and 72
bytes and every export's data shifted (garbage name indices from export 1 on). upk_decompress.py
now builds the summary as header + cleared flags + the real tail and asserts it lands on the
name table; upk_find_refs.inflate() shares it. The compressed originals were overwritten by the
broken rebuild, so the decompressed originals were reassembled from the inflated data (verified
export by export) plus the tails of the Sep 5 backups, and are kept as
upk backups/DLC_Tulip_Content/CD_Doppelganger_*_Default_SF.original_decompressed.upk.
`build_customs.py defaults` rebuilds both from them, walking every step's output (Build(verify=True)),
and `check` now includes the export walk for all 132 packages.

With the packages sound the class-select preview was still blank until a head was picked by hand.
The registration note had the reason all along: `profile: TypeError: 'tuple' object does not
support item assignment`. The SDK reads a fixed-size array property (AppliedCustomizations[5]) as
a tuple and only accepts a whole sequence back, so the seed never wrote the defaults; the panel's
labels came from the engine's fallback lookup, but a PlayerStandIn stays hidden until both a head
and a skin have applied (bHasHead/bHasSkin), and the fallback path never got them there.
seed_default_profile() now assigns the whole array, and ensure_standin_customized() (from the
stand-in's PostInitBodyComposition) writes the defaults into a stand-in's save copy and requests
them through its PRI, the path the head picker uses. Verified: preview, in game, save/reload.

### Co-op (2026-09-17)

Tested with two Nucleus Co-op instances on one PC (handler: LAN mode in both, Find Games to join;
`open <ip>` does not work with BL2's Steamworks net driver). Every finding came from `doppelnet`
(netdiag.py): a join-handshake trace, a pawn dump, replicated-property lists and a NetIndex probe
read straight from UObject memory (offset 36), since the SDK has no accessor.

1. The client refused the host's package list: "Downloading package 'UI_Doppelganger' failed:
   Error opening file". A joining client verifies every package the host's replicated objects
   live in against its GuidCache (one per DLC: GuidCache_tulip.upk maps Tulip's inner packages to
   GUIDs); a name in no cache is looked up as a file, and an inner package of ours has none.
   build_guidcache.py writes GuidCache_doppelganger.upk (317 names) into Tulip's folder, where the
   engine merges it at startup. upk_stamp_package_guids.py first gave every inner package one
   consistent GUID across all 135 files (tool-made ones had zero, a few names differed per file).
2. The host's pawn and the Digi-Jacks then never reached the client. A replicated reference is
   (package, NetIndex): the NetIndex is the first int of an export's data (second for components)
   and the inner package's GenerationNetObjectCount in the export table is the budget it must stay
   under; cooked files keep the source package's numbering (Gaige's Pawn_Mechromancer is 229 of
   231). Our copies kept TPS numbering under budgets copied from elsewhere (Pawn_DigiJack 2589
   under 104), -1 for everything our tools cloned (all customization definitions), no budget at
   all for tool-made packages. upk_fix_net_indices.py renumbers and rebudgets (extras in
   stock-named packages from 100000 so they cannot collide with stock objects; the stock scan
   covers every DLC and the base game's non-map packages).
3. PlayerReplicationInfo.CharacterNameIdDef replicates, and ours was constructed at runtime (no
   NetIndex): magenta class icon, unknown class on the client. build_roster.py cooks the roster
   (package/character defs, class and name ids, class definition, profile, cooldown pool) into
   GD_Doppelganger_Package inside GD_Doppelganger_UI.upk, cloned from the Gaige twins that file
   carried; characterslot finds them (rooted) instead of constructing. Same object paths, saves
   unaffected.
4. Still no pawn: BL2 sends a player's pawn only to clients whose pawn data manager reports the
   pawn's LinkedOnDemandPackage loaded, and the manager only opens <name>_SF.upk. The streaming
   file is GD_Doppelganger_Streaming_SF.upk now. Banks are named after the file
   (GD_Doppelganger_Streaming_SF_SFX / _Voice), so the audio packs were rebuilt; jackbanks and the
   loaders follow the new name; 0.9.0 installs must delete the old file (release 0.9.1's README).
5. With the suffix the engine loads the file itself, and does so at the menu, before our bundle is
   installed: banks made then are empty (skill sounds gone in single player). dlcbundle now refuses
   the manager's LoadDataPackage for it until the install and defers its own load likewise
   (DEFER_LOADS_UNTIL_INSTALL, BANKED_PACKAGES); the roster registers at import from the UI package
   regardless; the menu stand-in is refreshed after the install. The package is rooted the moment
   it loads: unrooted it was purged at the menu-to-map change and came back with cooked values,
   which silenced Jack's own lines (the dialog binding is verified by object now, not by flag).
6. Client side: the host's Python dresses its own actors only. digijack dresses replicated clones
   (materials, badass tint, resting hologram state, death burst on hide/removal) and binds Jack's
   dialog group whenever any player in the session is Jack, so a Gaige client hears the host.

Verified: join, class icon, Jack's body on the client, regular and badass clones, bursts, Jack's
lines and skill sounds on the client. Not done: Merger's wrist lasers on a remote Jack (the client
cannot read that player's skill grade), the spawn-in ramp on clients, and vehicles in co-op.

### Co-op skills (2026-09-17, later)

The other players' side of the tree, host-driven from `skills.py` (`_ally_tick`, 10 Hz, co-op only):

- **Teamwork / Accountability**: an ally entering Fight For Your Life raises
  `OzOnFriendlyEnterInjuredState` (SkillInstigator, DamagedFriendly) on Teamwork; every hit an ally
  takes (`WillowPlayerPawn:TakeDamage` on the host) raises Accountability's `OzOnFriendlyDamaged`
  with the clone-hit parameter set. Both confirmed.
- **Commitment**: its own route walks the player list with TPS's `OzBehavior_ArrayAt` (a stub
  here) to count `AlliesInDownState`; `CE_AddCommitmentStack` then adds THAT MANY stacks and
  `CE_RemoveAllCommitmentStacks` takes the same count back, so both ran and changed nothing
  (`doppelskill commitment`: 0 -> 0). The loop is Python now, on the two events the clone route
  uses, which take a plain 1: `CE_AddCommitmentStackFromClone` once per downed ally a second
  (Behavior_Delay's default, TPS's cadence) and, once nobody is down, `CE_RemoveCommitmentStack`
  every 0.1 s for the stacks it added (the graph's own decay rate). Confirmed.
- **Integrity's first hit**: the graph remembers "hit by Jack" as `DamagedBy` instance data on the
  enemy (Behavior_AddInstanceDataFromBehaviorContext + CompareObject), all of which BL2 has; an
  enemy an ally brings under 40% takes the x4 branch on Jack's first shot. Confirmed, nothing to add.
  `doppelskill instdata` lists the instance data on live AI pawns.
- **Inspire**: the partner's copy of the inspired / disillusioned line arrives through
  `GearboxDialogComponent:TalkReplicated` on a WillowDialogEchoActor (no PRI); the line is
  recognised by its AkEvent path and the screen effect drawn locally. Confirmed.
- **Supply and Demand, v87** (`build_v87.py`): the ally entry had `EffectTarget =
  TARGET_Allies_ExcludeSelf`, an enum value BL2's EEffectTarget lacks (BL2: None, Self, Allies,
  Enemies, All, Pets); the loader reads an unknown enum name as MAX, so it targeted nobody. Now
  `TARGET_Allies` with `bIncludeSelfAsTarget=False` (Maya's Elated is the same target with the
  flag True). It is the only such effect in our packages (checked skills, class mods, items in
  Streaming / Startup / UI). The value is `0.2 x 0.01 x MaxHealth x (1 - health fraction)` per
  grade evaluated in Jack's context, so allies regenerate only while Jack is hurt;
  `doppelskill regen` prints every player's health and live regen from the live controllers'
  pawns (a native call on a torn-down pawn from `find_all` was a hard crash).
- Found on the way, no effect in BL2: every imported BPD's `ImplementedCustomEvents` name array
  kept TPS's name indices (UPK Explorer did not know the array's element type); BL2's
  BehaviorProviderDefinition has no such property, so the loader drops it. Custom events are
  matched by name in EventData2, which is correct.

### Optimism and Potential particles (v88, 2026-09-17)

`Explosion_Digijack_Optimism` / `_Potential` (the clone's death graph and the AI graph's spawn nova)
carried BL2's explosive / shock shield novas since v55. `build_v88.py` copies TPS's
`Quince_FX.Particles.PS_DigiJack_Optimism` (9 emitters: digistruct sprites and two cube-mesh
bursts, distortion ring, spark streaks, energy ring, spikes, a 4x4 fire-to-smoke flipbook, black
smoke) and `PS_DigiJack_Potential` (10: ring, sparks, flashes, flare, modulate, heat haze, two
Eridian-bolt crackle sheets, distortion) with their children and points the explosions at them.
Materials: everything but four resolves in BL2 through the copied imports; `Mati_Black_Smoke`,
`Mati_Explosive_Spikes`, `Mati_Fireworks_Crate_Explosion_02` and `Math_Based_Spark_Mat` are not in
Startup or any map, they are cooked into WillowGame.upk (Startup imports them from there too). The
four TPS-only ones: the cube face material and cube mesh on Optimism's DigiMesh emitters go the
DeRez way (Deathtrap's Slag cube instance in the file, `digijack.BURST_CUBE_MODULES` puts the
neutral runtime instance over it, our fixed TPS cube mesh), the Spikes streaks take BL2's
`Math_Based_Spark_Mat`, and Potential's two `Mat_EridianBolts_Omni_INST` sheets take the barrage
comet's `MI_FX_MortarBolts` (runtime `MortarBolts` via `FX_PARTICLE_EMITTERS`). Potential's
PhysX system reference (`FX_WEP_Explosions_Px...`) is None: no BL2 twin. 209 exports, net indices
renumbered (Quince_FX budget 3303 -> 3512), package GUIDs unchanged.
- Potential's nova drew without its green crackle: the two bolt emitters' runtime material is set
  by `_fx_apply_materials`, which only ran before a barrage / laser cone / Inspire screen; the
  `_fx_materials_tick` retry loop existed but nothing called it. `player_tick` now runs it from the
  first tick on every instance (a client draws a remote Jack's nova and comet from the same package).

### Remote Jacks (`remotejack.py`, 2026-09-17)

`doppelskill beams` on Gaige's client: her WillowLightProjectileManager mirrors the host's beams
(`ReplicatedBeams`, `RepBeamEndPoints`) and redraws them from the source socket, the Root-bone
sockets `FX_Mark` / `MissionDirectParticle` that `skills._merger_tick` re-places every tick on the
host's socket objects only; hers held the cooked placement (pitch 0, a fixed yaw), so the beams
left Jack's chest sideways. remotejack.tick (from digijack's PlayerTick hook, co-op only) re-places
the same two sockets on every instance for each Jack who is not the local player: at his real
third-person wrist sockets, aimed at the replicated end point (client) or along his controller's
view (host, for a client's Jack). Wrist-laser props on remote Jacks: the host sends "Merger
skilled" through `WillowPawn.MatScalarFadeInfo` (`Behavior_MaterialScalarFade`, name
`p_MergerSkilled`, grade as value, 5 s after map load and on grade / player-count changes, never
over a running fade), and clients attach the props when the pawn carries it; the struct's last
value reaches late joiners with the pawn. Confirmed: beams converge on Jack's aim from Gaige's view.
Merger's first-person geometry (`tps` origin mode, lead 1) accepted as is.

### No TPS content in the download (0.9.2, 2026-09-17)

The user's call after the tester round: the release must not carry TPS assets; it must stay easy
to install, update and remove, and work across stores and drives. The download is the mod's code
plus 3.2 MB of deltas (3.6 MB zipped, was 147 MB); Jack's 144 game files are built on the
player's machine from their own TPS / BL2 files.

- **Byte-exact first.** `delta_make.py` describes each shipped file as copies out of source files
  plus our own bytes (64-byte block index, matches extended both ways, copies under 1 KB kept
  literal). The first run said 27 MB of the streaming file and 91 MB of the customization set
  were "ours": Jack's body / head / arms / class-mod / wrist-laser textures and a few FX sheets
  had been inlined through a DXT re-encoder from umodel exports (the same picture, not the same
  bytes), the three Axton heads' BL2 textures likewise. v89 (`upk_reinline_from_tps.py`) and the
  customs pass (`build_v90_customs.py` / `upk_reinline_exact.py`) copy every mip from the TPS
  export or its .tfc chunk instead, and mirror BL2's own streamed mip tables for BL2 textures.
  A cook-stripped top mip (HJBDClassMod_Nrm, LODBias 2) is dropped and the texture declared at
  the size that exists. After that: streaming 6.9 MB literal, customs 4.3 MB over 131 files.
- **Sources.** 174 files: Quince's streaming / startup / dialog packages, the CD_Doppel_* packages
  of Quince, Marigold, Petunia and Crocus (their Compat folders carry them all: no TPS DLC
  purchase needed, the Compat copies equal the Lic ones), BL2's CD_Mechro_* templates, three
  CD_Soldier heads, GD_Tulip_Mechro / Soldier / Assassin / Siren streaming, a few map files, the
  Tulip and Quince audio packs, and eight texture caches read as chunk subsets (every chunk a
  source texture streams from, hashed individually, so the builder never hashes a 1.5 GB file).
  `upkinflate.py` (+ `pylzo.py`, pure Python) inflates identically on both machines.
- **Builder** (`assets.py`): finds TPS through Steam's library list (registry + the vdf next to
  BL2), Epic's manifests, GOG's registry keys, the usual paths, or `doppelsetup path <folder>`;
  size / mtime stamps skip re-hashing; every output is hash-checked before it is written;
  `doppelsetup status | where | path | build | remove`. All 144 files rebuild identical in 24 s
  with the game's Python. The 7 files registration needs are built before the mod goes on, the
  rest in a thread; dlcbundle treats the folder as absent while the thread runs and installs the
  bundle when it is done.
- **Restart once.** The engine's package cache only lists files present at startup: the freshly
  written roster package could not be found by name (the "Unloadable Save Data" dialog on the
  first try), so a launch that creates new files skips the character slot, builds everything, and
  shows a training dialog "Jack's files are ready. Restart Borderlands 2". Updates that replace
  files in place need no restart. Verified: fresh folder -> first launch builds -> dialog ->
  second launch normal, files identical to the originals.

### Unlock-all setting and the negative emissive skins (2026-09-17)

- **MODS menu option "Unlock all cosmetics"** (`customs.make_option`, a mods_base BoolOption): on,
  every head and skin is unlocked for the profile when flipped and again each session; off changes
  nothing (`doppelcustom lockall` resets a profile).
- **Juicy / Dark Machinations / The Monster left the head unlit** (tester report). The skin's head
  material instance carries `p_EmissiveColor`, which the game copies onto whichever head is worn;
  TPS gave those three NEGATIVE colours ((-5,-2,-2), (-3,-3,-3), (-7,-5,0)) and every other skin a
  positive one. Master_Player's surviving parameter expressions are identical in TPS and BL2 (same
  master, same defaults), and BL2 lights Jack's heads fine with a positive value
  (`doppelcustom emissive r g b [masks <Texture>]` sets it on the live head and on the skins'
  asset instances); TPS shows the master's DEFAULT emissive, (0.023, 9.047, 1.309) green, for those
  skins (the tester's TPS shot), so its engine drops the negative override. The three head
  instances now carry the default (`upk_set_vector_param.py`, in place). Deltas regenerated,
  0.9.2 rebuilt.

### Head Case replaces Head of Hyperion; one profile index space (2026-09-21)

- **"Lock all" left Head of Hyperion unlocked.** Not Axton's unlock criteria: the head's profile
  index was 920, the same bit as Skin_BL1's, and the BL1 loyalty reward re-lit it every session.
  `profile_index` handed heads the next index of their own kind from 900 and skins from 920, so the
  twenty-first head ran into the skins. Now a new entry takes the next free index over both kinds
  (Head Case is 1028); existing indices are untouched.
- **Head Case** (Axton's Wedding Day Massacre skull, `CD_Soldier_Head_SoldierVday_SF`, Nasturtium
  Compat) replaces the Gardenia01 head on the NasturtiumVdayHeads key, keeping the name Head of
  Hyperion (user); leaf `HeadCase`. Lowered 4 units like the old one, textures mirrored as BL2
  streams them (`build_v90_customs.py --only HeadCase`), the old package in `assets.LEFTOVERS`.
- **Its neck** (user: "space between the head and body", then "neck in his mouth"). Slicing the
  meshes: the skull is a wide bowl at z 147-153 with a 2.5-radius throat stub down to 144 at x 7.5,
  the mouth is wide open with no floor (front rays at |y| 4 pass into it from z 146 up; at y 0
  the tongue hangs to 150 and the chin's bottom is at 148), and Jack's body ends in a neck ring at
  z 144-145 that his own head's neck ring matches vertex for vertex, the throat sloping from the
  chin (x 9.5, z 150) back to the seam (x 3, z 144). Lowering alone leaves the jaw floating over
  the collar. `upk_skelmesh_merge_neck.py` copies Jack's neck (r 6.5 about x 3.2, z <= 152) into
  the skull's ONE section (bones by name, soft vertices appended, UVs re-mapped onto a plain patch
  of Axton's peeled-skin texture, mirrored cylindrical so no seam; the second-section graft of
  2026-09-16 is what broke textures), then (a) pushes every copied vertex under the skull's lowest
  surface at its x, y (`--clip`), (b) caps everything forward of x 5 at z 145 (`--cap`), the jaw's
  bottom edge at the mouth's corners, because with an open mouth anything higher shows between the
  teeth, and (c) drops the skull's own stub triangles (`--drop`), which poked out of the new
  throat. Checked without launching: `upk_skelmesh_render.py`, a small numpy z-buffer render of
  the head on the body from eight angles (the front / from-below views reproduced the in-game
  "neck in the mouth" exactly; per-|y| caps that let the throat rise under the chin's centre made
  a lumpy tower and were rejected). +117 vertices, +183 -156 triangles.

### Voice lines in a non-English game (2026-09-21)

- A tester reported no voice lines. The engine fetches a package's `_Voice` bank from
  `Audio\<language>\Audio_Banks_<dlc>.pck`, `<language>` being the Wwise folder of the game's
  `Language=` (WillowEngine.ini `[Wwise] WwiseLanguageEquivalent_INT=English(US)`, `_FRA=French(France)`,
  `_DEU=German`, `_ITA=Italian`, `_JPN=Japanese`, `_ESN=Spanish(Spain)`); the SFX bank comes from the
  root pck. Jack's voice pair existed in `English(US)` only, so any other game language gets his
  sound effects and no lines. `assets.ensure_voice_mirrors()` now hard-links (or copies) the
  English pair into every language folder BL2's Tulip DLC carries (all six on Steam), after every
  build and at startup, and `dlcbundle.content_files()` lists them in the bundle as a real DLC lists
  its languages; `doppelsetup remove` deletes them. Jack speaks English in a localised game; his
  TPS lines in the other languages would need deltas against Tulip's other-language voice pcks,
  which this machine does not have (Steam installs only the chosen languages' audio).

### A silent Jack after an update: the restart gate had a hole (2026-09-21)

- The English tester's log: 136 of 144 files were current (a 0.9.1 install), the other 8 (the
  DLC/Doppelganger folder: contver.bin, WillowDlc.ini, WillowGame.int, the four audio pcks, the
  tfc) were built this launch, `restart_needed` was set and the "restart" dialog shown at 13:26:51;
  the tester played on for 45 minutes in that session. The import-time registration was skipped as
  designed, but `NotifyMatchStarted` and the other re-registration hooks call
  `register_doppelganger_slot()` unconditionally, and `dlcbundle.ready()` returned True (the folder
  did not count as "installed on disk" while a restart was pending, so there was "nothing to wait
  for"), so the streaming file loaded at 13:27:23 with no pck mapped: AkBank objects present, empty
  (`banks: {'SFX': 3, 'Voice': 0, 'kept': 102}`), no bundle install line in the whole log. Jack was
  playable and mute; the tester noticed the lines.
- Fix: `characterslot.files_ready_this_launch()` is checked inside `register_doppelganger_slot()`
  (every path), `dlcbundle.ready()` is False while `assets.restart_needed`, so in such a launch Jack
  is not in the character list at all, and the next launch is normal. For the tester: restart.
- **Photo mode orphaned the clones** (user, 2026-09-21). The SDK photo mode toggles with
  `Unpossess()` + `ServerSpectate()` + `bPlayersOnly`, `Possess()` on the way out; the tick's
  "no pawn = left gameplay" test then reset everything, `_clones` included, so the clones outlived
  the skill untracked: no decay, no death, no cleanup. Now an unpossessed tick with a tracked clone
  still resolving in the same world just returns (`_clones_still_present`); the reset stays for the
  menu and level changes, where the clone paths no longer resolve. Screenshots: `shot` / `tiledshot`
  write to `WillowGame\ScreenShots` under the game folder (`ScreenShotPath` in WillowEngine.ini).
- **Enabled on a fresh install** (user question, 2026-09-21: "is it on by default?"). It was not:
  mods_base enables a mod at launch only when its settings file says so, and a new install has no
  settings file, so a first launch imported and built Jack's files with every hook off (no restart
  dialog, no DLC install) until the player opened MODS. `__init__` now calls `enable()` when the
  settings file does not exist; a player who turns the mod off later stays off. One restart total.
- **Removal from inside the game** (user's uninstall test, 2026-09-21): `doppelsetup remove` got
  WinError 32 on ten files, the packages the engine had loaded this session and the audio pcks the
  bundle mapped. Now it deletes what it can, writes `assets/removed.txt` ("pending"), and the next
  launch finishes the job at import, before the DLC scan and our loads (marker "done"); a removed
  install builds nothing and registers nothing until the folder is deleted or `doppelsetup build`
  clears the marker (and, adding files mid-session, asks for the restart). The zip readme carried
  BEL characters where `ssetsssets_manifest.json` had been written in a plain string; the path
  now uses forward slashes there.
- **First report after release** (2026-09-21): a player with the Handsome Collection version of
  the Pre-Sequel. Store records can point at a bundle folder with the game in a subfolder, and the
  detection only tested each candidate folder itself. `assets._tps_under` now looks up to two
  folders below every candidate (Steam libraries, Epic manifests, GOG keys, the usual paths) and
  `doppelsetup path` accepts a parent folder too. Whether the Epic build's files hash the same as
  Steam's is the other half of that report; the log will say.
- **Two more reports the same day.** (1) Two players, Steam and Epic, failed the hash check on
  BL2's `Tulip\Compat\Audio\Audio_Banks_tulip.pck`: that file is not the same on every install
  (this machine's, with no `Tulip\Lic`, is the base-game copy; theirs is probably the DLC depot's).
  The SFX pack's delta no longer uses it: the ~150 KB it contributed (BL2's Init bank and the kept
  Deathtrap objects) is literal in the delta, and the pack rebuilds from the Quince pack alone
  (verified byte-identical). Nothing else used that source. (2) The Spanish tester had no voice
  lines: the per-language mirrors were byte copies of the English pack, and a Wwise file package
  carries its own language map ({0: 'sfx', 1: '<language>'}, lowercase, sorted by name, UTF-16LE,
  padded to 4); the engine looks the voice bank up under the current language's name, so a pack
  that says 'english(us)' is silent in a Spanish game. `assets._langmap` reproduces BL2's own maps
  byte for byte for all six languages, and each mirror is now the English pack re-languaged (the
  streaming pack too, 12 MB per language, no longer hard links). A mirror is current when it names
  its language in its map and is no older than the English file, so the old copies are replaced.

### Progression settings and localised voice (2026-09-21)

- **Three MODS settings** (`progression.py`): the single-point row (`Tiers[2].PointsToUnlockNextTier`
  of each tree, 1 in the TPS data, written to 1 or 5 on every branch once per session and on
  change), the action skill level (3 or 5) and the Pre-Sequel total (68). BL2's skill points come
  from `GD_Globals.Skills.INI_SkillPointsPerLevelUp` (one per level from 5; TPS's from 3, and TPS
  has `GlobalsDefinition.UnlockActionSkillAtLevel = 3`, a property BL2 lacks), shared by every
  class, so Jack's points are corrected on `WillowPlayerController.OnExpLevelChange` (PRE records
  the points, POST compares the engine's award with Jack's rules and adjusts). The tier rule is
  per tier (`PointsSpentInTier` against `PointsToUnlockNextTier`); Gaige's own BFF tree also has a
  1 on its third tier. Whether the action skill itself unlocks at 3 from the point alone is the
  thing to test.
- **Localised voice.** TPS carries Jack's lines in six languages under `DLC\Quince\Compat\Audio`
  (every Steam install; the main game's Audio folder has only the installed language). The voice
  bank differs per language (same object ids, different streamed media ids), so the English bank
  cannot be reused: `assets._write_voice_from_tps` takes that language's Quince voice bank, applies
  the two bus re-parents, renames it to `GD_Doppelganger_Streaming_SF_Voice`, and fills the
  streaming pack with the 588 of 594 referenced lines the language's pack has (six are in no TPS
  pack for any language, silent there too). A stamp (`doppelganger_voice.json`) records the
  inputs' sizes and mtimes; 0.7 s for five languages, a no-op after. Without TPS files for a
  language the English pair is written re-languaged, as before.

### Fewer shipped modules (2026-09-22)

The release carried 19 Python files; four of them did not earn one. `pylzo` (the plain-Python LZO
decompressor) only ever had one caller and is now the top of `upkinflate`. `perf` (the stopwatch
behind `doppelperf`) joined `diag`, which was already the mod's other instrumentation; callers use
`diag.section` / `diag.frame` / `diag.instrument`. `jackbanks` folded into `dlcbundle`, whose
subject it shared (our DLC folder's audio and keeping `AkEvent.RequiredBank` pointed at it);
`status` became `bank_status` there, the console command is unchanged. `netdiag`, the Nucleus join
trace, is a development tool and no longer ships; `__init__` imports it only if the file is there.
15 modules now. The merge left one `dlcbundle.` self-reference in what is now its own body, which
an ast pass for names a module loads but never binds caught before it could raise in
`doppelbankfix`; worth keeping that check for any future merge.

## 0.9.3: the release-day reports (2026-09-22)

- **Cosmetics never saved** (several players; proved by decoding the saves: every Jack save on this
  machine, including one written today, held `GD_DefaultCustoms_Doppelganger.Doppel.Head_Default`).
  The save stores applied customizations as object paths in protobuf field 35, written by
  `WillowPlayerController.SaveAppliedCustomizationData` from `PRI.RemoteCustomizations`. Ours were
  being overwritten at the other end: `customs.seed_default_profile` rewrote the template's head and
  skin slots whenever they were "not the default", and `characterslot._force_default_save_game`
  hands the engine that same PlayerSaveGame object, so every pass of `register()` (level load, roster
  read, the class mods' 10 s check) put the defaults back over the player's choice. The pawn kept
  the look it had already applied, which is why it only showed after a save and quit. Now a slot
  holding any of Jack's own customizations is left alone, and only the slots that need seeding are
  written. A save decoder lives in the scratchpad notes: SHA1 + LZO + WSG + Huffman + protobuf,
  field 1 the class, 2 the level, 35 the customizations.
- **No recoil on some guns** (two players, one on a clean install; "the second I add him"). The
  streaming file is seek-free, so it carries its own copy of every shared object it touches, and
  whichever package loads first is the copy the game uses. Ours loads at import, and a build step
  had mis-linked one object index in its copy of
  `GD_PlayerShared.WeaponHolds1st.WeaponHold_Player_Default`: the `BWA_FireRecoil` action came out
  with `Expression -> GD_Doppelganger_DeathTrap.AI.Targeting_DeathTrap_Friendly.FlagExpressionEvaluator_3`
  where the real one has none. An Action whose Expression does not pass is skipped, so the
  fire-recoil animation never played, for every character, from the moment the mod was installed.
  Found by diffing every shared export against Gaige's package: 4542 shared paths, one non-bulk
  difference, two bytes. Fixed in the package (`upk_clear_stray_refs.py`, offset 164 -> 0) and at
  runtime (`characterslot.fix_fire_recoil_action`, after our packages load and once per level) so an
  install with the old file is repaired either way. `upk_diff_shared.py` is the guard: run it against
  `GD_Tulip_Mechro_Streaming_SF.upk` after any rebuild of the streaming file; it exits non-zero when
  a shared object differs. The first attempt at this bug (re-resolving the weapons' cached AnimNode
  slots after the body swap) was wrong but harmless, and stays as `doppelanim` / `doppelanim fix`.
- **The action skill could only be cancelled on F.** One binding carries both halves of the command
  ("StartActionSkill | OnRelease StopActionSkill") and the key scan skipped any command mentioning
  Stop, so it found nothing and fell back to BL2's defaults, which are right only for a player still
  on F. The scan now matches on StartActionSkill alone and is re-read when a menu closes.
- **Collaborate did not reach the clones already standing.** Effect [2] of
  `Skill_DigiJack_DamageBonuses` takes its value from `Init_Collaborate_DamageBonus_Calc` when the
  skill is applied, and it is applied once, as the clone spawns: a stack gained afterwards did
  nothing until that clone was replaced, so one Digi-Jack hit harder than the other.
  `skills.refresh_clone_skill_effects` calls `SkillEffectManager.RefreshSkillsForInstigator` on the
  live clones when one dies.
- **Jack's Cache drew over Sponsored By**: both ship with `TrackedSkillHUDSlot` unset, so both sat in
  slot 0. Jack's other tracked skills hold 1..10 and Gaige's Typecast Iconoclast proves 11 renders,
  so Jack's Cache is moved there at runtime (`skills.HUD_SLOTS`).
- **Source hash failures on other installs.** After the Tulip audio pack, an Epic Handsome Collection
  player failed on `GD_Siren_Streaming_SF.upk`. Every base-game source is out of the deltas now
  (seven packages worth 0.43 MB and the two base texture caches worth 0.65 MB, all literal instead):
  the build depends only on DLC-folder files of both games, which have matched on every store so
  far. 3.3 -> 3.5 MB of deltas, outputs unchanged.
- **Never-ending loading screens.** Two contributing causes fixed. `LoadDataPackage` for the
  streaming file was refused for as long as the bundle was not installed, so a session where the
  install never happened could never finish loading a map with Jack in it (the level came up empty
  and the screen stayed); it now gives up refusing after four tries. And a customization whose CD
  package failed to build was still offered in the Quick Change, so picking it asked the engine for
  a file that was not there; `customs._with_packages` drops those rows and says so.
- **"I/O failure operating on CD_Doppelganger_Head_Default_SF"** right after the recoil fix, and a
  self-inflicted revert alongside it. Two separate things, both about the asset builder.
  (1) `installed_on_disk()` waited for the *whole* background build, so an update that changed any
  file at all pushed the DLC install past the engine's own `InstallAllDLC` and onto the late
  `InstallNamedDLC` route, which does not register our Content folder for by-name loads; the
  engine's own load of the head package then threw. It now waits only for the files the bundle
  actually maps (`dlcbundle.BUNDLE_TARGETS`, checked against `assets.rebuilding_any`), and
  `customs.preload_default_packages` pulls the two default CD packages in by path so the by-name
  load is never reached. (2) The hand-patched streaming file came back on the next launch: the
  deltas had been regenerated but not copied into the game's `sdk_mods/Doppelganger/assets`, so the
  builder compared the patched file against the old manifest and rebuilt it back to the old bytes.
  `deploy_dev.py` now copies the modules, the data files and the assets folder together and then
  says what the game will rebuild; `--check` reports without copying.

### What the first fixes got wrong, and what `doppelcheck` said (2026-09-22)

Four of the release-day fixes did not work, and guessing a second time would have been three more.
`doppelcheck` (in skills.py) dumps the runtime state behind all four at once; one run settled three
of them and the save decoder settled the fourth.

- **Cosmetics do save.** The dump showed the PRI holding `Head_Ma_Jack08` and
  `GeneratePlayerSaveGame()` producing a save game that contained it, so the write path was already
  right; the save the verdict had been based on was written by a session that started before the fix
  was deployed. The save on disk now reads
  `GD_AllCustoms_Doppelganger.Doppel.Head_Ma_Jack08` / `Skin_CyanH` where every Jack save before it
  read the two defaults. Decoding the file, rather than looking at the character, is what settled it.
- **The action-skill key: `PlayerInput.Bindings` is empty in this build**, 0 entries, so every
  version of the scan found nothing and fell through to the defaults, which are right only for a
  player still on F. BL2 remaps named input actions instead
  (`GD_Input.Actions.InputAction_ActionSkill`, `ActionName = 'ActionSkill'`), and
  `WillowPlayerInput.GetKeyForAction(ActionName, bOnlyKeyboardMouse, bNoRemapping)` answers for the
  current key; asked for both keyboard and controller, with the old routes left as fallbacks.
- **Collaborate never reached the clones at all**, rather than going stale: with 5 points and 2
  stacks the clone's `Att_DigiJack_DamageBonusFromSkills` read exactly 1.0.
  `Init_Collaborate_DamageBonus_Calc` works the share out from two DASCOPE_Local attributes on the
  clone, `Att_Collaborate_Stacks` and `Att_Collaborate_DamagePerStack`, which TPS's native action
  skill wrote and nothing in BL2 does, so both read 0. `skills.push_collaborate_to_clones` writes the
  player's stack count and 0.01 per point (`Att_Collaborate_DmgPerStackPerLevel`) onto each live
  clone at spawn, on a clone death and on a one-second check, then recomputes.
- **The buff tray**: Jack's Cache had moved to slot 11 but `JacksCache_Feedback` was still on 0 with
  Sponsored By, and the feedback half is the one the tray draws (every other tracked skill keeps its
  pair on one slot). Both halves are on 11.
- **Skill points** (user): correcting only the level-up left an existing character on whatever the
  old rule gave, so changing a setting looked like it did nothing. `progression.recount_points` sets
  the unspent count to `earned_points(level) - spent` when a setting changes and once per session,
  where `earned_points` is `level - first + 1` capped at the chosen total. No respec needed. The
  single-point row genuinely does need a save and quit (the tree's per-tier state is instantiated
  per save), and the three descriptions now say which is which.

### The cosmetics were being reset by this mod (2026-09-22)

The save on disk held `Head_Ma_Jack08` and `Skin_CyanH` and the character still came back in the
defaults, so the loss was somewhere on the load side. The last session's log had already said where:

    customs: WillowPlayerPawn_0 had no Head_Default/Skin_Default: defaults requested
    customs: WillowPlayerPawn_1 had no Head_Default/Skin_Default: defaults requested

`customs.ensure_pawn_customized`, from the 3 s tick in classmods, read `pawn.HeadCustomizationData
is None` and asked for the defaults through `PRI.InitiateCustomizationRequest`, which is the same
path as picking a head at a Quick Change station. The pawn exists well before a loaded save's
customizations reach it, so on every load the tick got there first, and the next save wrote the
defaults to disk. It fired on every pawn of the session, which is why the character looked right
until a save and quit and why the save file kept looking like the culprit.

The pawn is now left alone for its first 30 seconds, and the defaults are the last resort rather
than the only answer: `customs._wanted_customizations` takes what the replication info already
holds, then what the loaded save asked for, then the defaults.
`characterslot._block_customization_for_doppelganger` records the incoming array so the second of
those exists, and logs the first eight applies with the save object it was handed and what that
carried, alongside every `InitiateCustomizationRequest` and `ClearCustomizations`. Both pawn slots
were still `None` half a minute in, so whether the engine's own load-side apply works for Jack at
all is still open; the save-carried fallback covers it either way.

### Other characters' heads from BL2's reward pools (2026-09-22)

A player who killed Midge-Mong was given a Gaige head. BL2's `Rewards.*` pools are
`KeyedItemPoolDefinition`s: when one is rolled the engine looks for the entry of the player's
`PlayerClassIdentifierDefinition.CharacterCustomizations` whose `ItemPoolKey` matches, and rolls
that instead. With no matching entry it rolls the pool's own contents, which are the base classes'
items. `bind_unlocks` clears the array it inherited from Gaige's class id and writes the 94 keys
`customs_unlocks.json` names, so every key Jack has no item for was a pool handing out someone
else's cosmetic: 317, 369, 378, 379, 381, 382 among the documented ones, and 368, which no table
here lists at all. 378 is "any badass enemy", which is why this showed up on an early boss.

`build_customs.EXTRA_KEYS` claims the six documented gaps, each pointing at the nearest pool Jack
does have, and the same rows went straight into the shipped `customs_unlocks.json` so no package
needed rebuilding. `customs._fallback_entries` then covers whatever is left: after the table's keys
are bound it walks every resident `KeyedItemPoolDefinition` and gives each unclaimed key a
duplicate of Jack's Head1 or Gray pool, chosen on whether the pool's name says head, and logs the
keys it covered. That closes undocumented keys and any a future DLC adds. A roll now produces a
duplicate of one of Jack's own, which unlocks nothing and reads as ordinary bad luck.

### Athena and Nisha: what actually overlaps (2026-09-22)

Both other BL2 custom characters were checked against the manifest, file by file.

**No file collides.** Jack writes 144 files, Athena ships 145 and Nisha 67, and the three sets are
disjoint. Athena lives in `WillowGame/CookedPCConsole`, `DLC/Sage` and `DLC/Gladiolus`; Nisha in
`DLC/Tulip/Compat/Audio` plus one streaming package; Jack's packages are all
`CD_Doppelganger_*` / `Doppelganger_*` under `DLC/Tulip/Compat/Content`, with his audio in
`DLC/Doppelganger/Compat/Audio` and one new file, `GD_Doppelganger_UI.upk`, in the cooked folder.
Nisha does replace `Audio_Banks_tulip.pck`, but Jack's banks are his own and none of his 164 delta
sources is a BL2 audio file, so that is not shared either.

| | Jack | Athena | Nisha |
|---|---|---|---|
| DLC PackageId | 26 | 25 | 25 |
| DLCName | Doppelganger | Gladiator | (Tulip character def) |
| UISortOrder | 6 (12 for the level 30 slot) | 5 | 6 |
| customization usage | ExtraPlayerC | Siren (`customs: false` in the release build, though the code has ExtraPlayerC behind it) | ExtraPlayerC |

So the only overlaps with Jack are the roster sort order against Nisha, which decides nothing but
the order of two adjacent entries, and the ExtraPlayerC usage class against Nisha, which would make
each character's heads visible to the other rather than hide anything. Athena and Nisha share
PackageId 25 with each other, which is the pairing worth warning about.

Athena replaces `WillowGame/CookedPCConsole/RefShaderCache-PC-D3D-SM3.upk`. Jack's materials carry
their own per-package `SeekFreeShaderCache` and no delta source reads the reference cache, so
nothing in the build depends on it, but it is the one file of hers that could plausibly affect his
shaders and is worth remembering if a report mentions both mods and black or missing materials.

None of this explains the "only one head and skin" report. `customs._with_packages` drops any
customization whose CD package is not on disk, which leaves exactly the two defaults, and those are
preloaded by path so they survive: that is the reported symptom precisely. The line saying so was
behind the diagnostic-logging option, which the players who need it have off, so it is now an
always-on warning naming the count and the first few leaves.

### The single-point row needed a save and quit because the tree keeps its own copy (2026-09-22)

`doppelcheck tree`, printing each live tier in full rather than truncated:

    Tiers[3]  {SkillIndices: [6, 7], BranchPointsToUnlockTier: 10, Index: 3, TierNumber: 2,
               ParentBranchIndex: 1, PrevTierIndex: 2, NextTierIndex: 4, bUnlocked: True, ...}

The controller's `PlayerSkillTree` holds its own thresholds. Each entry of its `Tiers` array carries
`BranchPointsToUnlockTier`, and against a branch definition of `[5, 5, 5, 5, 5, 0]` the six tiers of
a tree read 0, 5, 10, 15, 20, 25: the running total of the definition's `PointsToUnlockNextTier` up
to that tier. It is worked out when the tree is initialised and nothing recomputes it, so
`apply_tiers` writing the definition changed nothing the tree screen enforced until the next load
re-initialised it. Each tier names its own branch and its number within it
(`ParentBranchIndex`, `TierNumber`), so `progression.sync_live_tree` can walk the array, write the
total the definition now implies, and call `PlayerSkillTree.UpdateBranchProgression` to recompute
`bUnlocked`.

The same dump caught a second one. The option's `on_change` runs `apply_tiers` on the spot, and at
the main menu that logged `single-point row -> 5 point(s) on 0 of 3 trees`: the branches are not
resident yet, so the flip wrote nothing at all. The per-second tick was already retrying, so it
healed itself, but the change now waits for the tick deliberately and the tick does the live tree
straight after, once per choice.

Three other things fell out of the same log and needed no further testing. The reward keys bind:
`100 reward keys bound to PlayerClassId_Doppelganger (+1 unclaimed keys covered)`, up from 94, and
the fallback named the undocumented one, `DigitalEdSkins[368]`. The cosmetics load: `customization
apply #3: character=Jack allow=True blocked=False; Transient.PlayerSaveGame_15 carried
0:Head_Jack004, 4:Skin_BlueG`, with nothing requesting a default afterwards; that also rules out the
shared `Profile_Doppelganger` being handed to the apply, since the save object is a real per-
character one. And no `left out, their package was not built` warning, so every definition built.

The live-tree update works, and it exposed the thing the update alone does not solve: a build made
under the Pre-Sequel's rule sits several rows further down than five points a row would have taken
it, so tightening the setting leaves points in tiers the tree will no longer open and no way to move
them (user, 2026-09-22). `progression.refund_tree` calls
`ResetSkillTree(bIgnoreProficiencies=True, bIsCharacterLoad=False)`, the quick-change station's own
path, reached here without the charge. It runs only when the rule is tightened, worked out from
`_tiers_applied`, the choice the definitions are actually carrying, rather than from the option,
whose value has often already moved by the time the callback runs. Loosening strands nothing, so it
refunds nothing. The flag is one-shot and deliberately survives a level change, because the setting
is usually changed at the main menu where there is no tree yet and the character loaded next is the
one the change strands.

Two things the first attempt at it got wrong, both from the log:

    progression: single-point row tightened: 12 point(s) refunded, 64 unspent
    progression: live tree ... progression refreshed: failed: TypeError:
      UpdateBranchProgression() missing 1 required positional argument: 'GF...'

`ResetSkillTree` clears the grades but does not hand the points back. A level 80 character with 12
of 76 spent still read 64 unspent afterwards. It looked as though it worked the first time only
because `recount_points` happened to run twenty seconds later and corrected it; the second refund of
the session got nothing, since that recount runs once. `refund_tree` now calls `recount_points`
itself with `force=True`, which is right by construction: nothing is spent, so the count is the
whole earned total.

And `UpdateBranchProgression` wants a GFx argument, so nothing was recomputing `bUnlocked`. The rule
is simple enough to do directly: the thresholds run non-decreasing up a branch, so a tier is open
exactly when the branch's spend, from `GetBranchState`, reaches its own. `sync_live_tree` writes
both fields and reports how many tiers that opened and shut. It runs after the refund rather than
before, because the refund empties the tree and the unlock states are worked out from what is spent.

One consequence worth remembering rather than fixing: the action skill level and the point total are
independent settings, so the Pre-Sequel's level 3 with no Pre-Sequel cap gives 78 points at level
80, two more than Borderlands 2's 76. That is what the two settings say, and the recount message
now prints `uncapped` rather than implying a 76 that is not being applied.

### The Inspire language (2026-09-22)

mopi's idea, via the user: Jack's Inspire barks in a language of the player's choosing while the
rest of the game stays in theirs. The skill's graph triggers two dialog events,
`Behavior_TriggerDialogEvent_393/394` in `Quince_Doppel_Hero.Skills.Inspire`, which reach the dialog
act's `TalkAkEvent`. Their AkEvent exports give the Wwise ShortIds directly (`WwiseName` drops the
`Ak_` prefix, and `fnv1_32` of it matches `ShortId`): `Play_Dlc_Quince_VOBD_Doppelganger_
GEN_Start_Inspiration` is 1860133447 and `..._GEN_React_Disappointment` is -1363562979.

What made this cheap was a property of the Pre-Sequel's own files. Each event fans out through one
action to a random container of 20 recorded lines, and **the Sound objects behind those 40 lines
carry the same object ids in every language; only the media ids under them differ.** Checked across
English, Japanese and German: identical sound ids, forty different media ids each. So no event has
to be added, nothing renamed and the bank is not touched at all. For each of the 40 sounds,
`assets._apply_inspire` writes the chosen language's recording into our streaming pack under the id
this language's bank already asks for.

Walking the graph needed its own traversal. `Bank.subtree` scans every u32 in an object body for
ids it recognises, which reaches the shared buses and from there the whole bank: it returned 968 of
the bank's sounds for one event. `assets._inspire_lines` goes event to action to container and then
takes only the container's children that are Sound objects, which gives exactly 20 each.

Verified offline against a copy of the English pair, swapped to Japanese: `40 of 40 Inspire lines`,
594 sounds before and after, every id unchanged, and the 40 changed blobs are exactly the Inspire
lines and nothing else.

The one wrinkle is that `DLC/Doppelganger/Compat/Audio/English(US)/Audio_Streaming_doppelganger.pck`
is a manifest target, so a swapped file would fail `target_ok` and be rebuilt from its delta on
every launch, undoing the setting. `assets.INSPIRE_OVERRIDES` records what the swap made and from
which language, and `target_ok` accepts a file that matches a live override. Changing the setting
makes the override stale, so the builder restores the base file and the swap re-applies with the new
language; choosing "Match the game" clears the overrides and the next build puts everything back.
The mirror stamp carries the choice too, so the other languages rebuild the same way.

### doppelcompat (2026-09-22)

The file-by-file comparison in the previous entry is worth having in the game rather than in a
devlog, since another custom Vault Hunter is the first thing to suspect in a report and asking a
player to list their `sdk_mods` gets a screenshot at best. `doppelcompat` (dlcbundle) says which of
Athena and Nisha it can find on disk, lists every registered `DownloadablePackageDefinition` by id
so two mods claiming one show up as a pair, says whether ours is still 26, and names every player
class using `CustomizationUsage_ExtraPlayerC`, which is shared with Nisha and makes each
character's heads visible to the other rather than hiding any.

### The Inspire language bricked the character slot (2026-09-22)

The setting worked on the second try and took the save list with it: every Jack save read
"Unloadable Save Data" at the main menu. The log has the whole story in three lines, seconds apart:

    19:24:33.512  assets: all 144 game files present
    19:24:34.952  assets: Inspire language English(US): 40 of 40 Inspire line(s) in French(France)
    19:24:34.957  character slot off this launch: Jack's files are not built

`DLC/Doppelganger/Compat/Audio/English(US)/Audio_Streaming_doppelganger.pck` is in
`assets.SLOT_NEEDS`, and the swap had just rewritten it. `target_ok` did have the override check
added for exactly this, but it sat at the bottom of the function, under an early
`if st.st_size != entry["size"]: return False` — and a French line is not the same number of bytes
as an English one. So the file it had deliberately written stopped counting as built,
`import_files_present()` went false, `characterslot.files_ready_this_launch` turned the slot off for
the launch, and with no slot registered the engine calls a Jack save unloadable DLC content.

Two changes. The override is consulted before the size test rather than after it. And it is matched
on its recorded hash alone, not on what the setting currently says: `plan()` runs from `startup()` at
import, long before mods_base has read the settings, so at that moment the setting says nothing and
comparing against it would have failed the file again on the next launch for a different reason.

Clearing the setting needed the same care. Dropping the records and waiting for the next build left
files that matched neither the manifest nor an override, which is the same dead slot;
`_restore_overridden` now rebuilds those targets from their deltas and rewrites the mirrors before
the records go.

Checked against the live install rather than by eye: `SLOT_NEEDS failing target_ok: none`,
`import_files_present(): True`, `plan(): 144 ok, 0 to build`. `deploy_dev.py` reads the override file
too, so its "will rebuild" report does not keep pointing at a file that is meant to differ.

That fix was right and the save list still would not load, because the first one had hidden a
second fault behind it. `""` meant two different things to `ensure_inspire_language`: the player
chose "Match the game", or nobody has been asked yet. `startup()` runs at import, before
`build_mod()` makes the option, so on a launch where the setting was already saved as
French(France) the import-time call read its own override records against an empty setting, decided
the player had cleared it, and started putting the files back. `build()` ends by calling
`ensure_voice_mirrors()` and `ensure_inspire_language()`, so restoring from inside the latter
re-entered it, and the log shows the same 12.3 MB audio pack rebuilt over and over until the game
was killed. `build_mod()` never returned, which is why the MODS entry was missing from the main
menu that time and why the saves were unloadable again: no mod object, no hooks, no character slot.

So: until the option exists, this does nothing at all and says so; `_inspire_busy` refuses the
re-entry; the override record is cleared before the restore rather than after it; and the restore
rebuilds every affected target in one `build()` call instead of one call each.

Simulated offline against the live install before shipping it, which is what should have happened
the first time: import with no option (nothing changes), the settings load and fire the change
(French applied, `plan(): 144 ok, 0 to build`), the player picks "Match the game" (files restored,
0 overrides), and back to French. `import_files_present()` stays True at every step, so the slot
never turns itself off.

### The language of the language you are playing (2026-09-22)

Set French, heard French; set Japanese, still heard French. The log says why:

    Inspire language for English(US): [WinError 5] Access is denied:
      '...English(US)\Audio_Streaming_doppelganger.pck.tmp' -> '...Audio_Streaming_doppelganger.pck'
    Inspire language French(France): 40 of 40 Inspire line(s) in Japanese
    Inspire language German: 40 of 40 ... (and Italian, Japanese, Spanish)

The engine holds open the pack of the language it is playing in. A change made from the MODS menu
rewrites every other language folder happily and cannot touch the only one that is being read, so
the lines stay as they were until the next launch. That part is the documented restart.

The dangerous part was the bookkeeping. The failed language fell out of the override record, which
left a file matching neither the manifest nor a record: `target_ok` false, `import_files_present()`
false, character slot off, every save "Unloadable Save Data" on the launch after. `_keep` carries
the previous record forward when the write could not happen, but only when it still matches the
file, so nothing claims a file we did not write. The half-written `.tmp` is removed rather than
left beside the package it shadows, and the return value names the languages that are waiting.

A file the background builder is about to write from its delta is skipped for the same reason, since
`build()` calls back here when it has finished and applying first would only be undone.

### The Inspire trail was drawing its whole sprite sheet (2026-09-22)

The star and its rainbow tail came out as big hard-edged coloured quads. `Rainbow_Trail` and `Star`
are the only two SubUV emitters in `Part_Inspire_Screen`: both declare `SubImages_Horizontal` and
`SubImages_Vertical` of 2 on their Required module, `PSUVIM_Random` and `PSUVIM_Linear`. BL2 selects
the frame in the material, through the SubUV master's `MaterialExpressionTextureSampleParameterSubUV`
(the same fact, from the other side, as the note about `Emissive_GP` being ignored on that master),
so on a plain additive master each particle samples the whole sheet at once. Both now use
`FX_MASTER_SUBUV`; `Star` gets its own entry, `StarSpark`, because `Sparkle` is shared with four
emitters that are not SubUV. `doppelskill fxmaster Rainbow add` puts either back for a comparison.
The text emitters were right already and were left alone.

### What the Inspire diagnostic actually said (2026-09-22)

Three rounds of reasoning about the blocky Inspire effect were wrong, one after another: the
materials matched TPS's own, the SubUV frame data was intact, the NULL distributions were just how
cooked UE3 stores baked curves. `doppelskill inspirediag` reads the live objects instead, and the
answer was in the emitter list:

    emitter Inspired_ENG enabled=True material=Transient.MI_FX_Runtime_InspiredText_5 screenalign=1
    emitter Inspired_DEU enabled=True material=None screenalign=1
    emitter Inspired_ESN enabled=True material=None screenalign=1
    emitter Inspired_FRA enabled=True material=None screenalign=1
    emitter Inspired_ITA enabled=True material=None screenalign=1
    emitter Inspired_RUS enabled=True material=None screenalign=1

TPS ships one text emitter per language. Only the English one came through the import with a
material; the other five are live with none, and an emitter with no material draws the engine's
default, a flat screen-aligned quad tinted by its own colour modules. Five of those overlapping is
what the screenshot shows. The package looked innocent because each one's burst count is gated on a
particle parameter named after it (`Inspired_DEU` and so on, with no Constant, against `Inspired`
= 1 for English), which is why this was dismissed the first time; the live objects say otherwise.
Nothing here can give them the right word, since TPS's other-language text textures were never
imported, so `_mute_materialless_emitters` switches off any emitter of ours whose Required module
has no material, from the same pass that assigns the rest.

The same dump cleared the other suspects for good: every texture is fully resident
(`ResidentMips` 9, 10 and 1 for a single-mip 512x128), and the runtime instances carry the
parameters they should, on the parents they should.

It also answered the timing. `GearboxDialogComponent` has `IsTalking` and `StopTalking`, so the word
no longer waits a fixed four seconds, which was wrong however it was chosen: the twenty recorded
lines behind an event all run for different lengths, and the four came from `Behavior_Delay_30065`,
which sits on the branch that iterates over the other players rather than on the line. The queue now
watches `IsTalking` and fires when it goes quiet, with a twelve second timeout only so a line that
never reports finishing cannot strand an entry.

### Diffing the Inspire system against the Pre-Sequel's own copy (2026-09-22)

Guessing at the blocky effect failed four times, so the emitters were compared field by field against
`Quince_Doppel_Streaming_SF.upk` from the Pre-Sequel itself. Delays, durations and enabled flags are
identical. The materials are not:

| emitter | the Pre-Sequel | ours |
|---|---|---|
| Star | `MI_FX_LuckyCharms` | MI_FX_Sparkle |
| Rainbow_Trail | `M_FX_Inspire_Rainbow` | MI_FX_Rainbow |
| GeneratorBody, the three sparks | `M__FX_Sparkles` | MI_FX_Sparkle |
| Inspired_ENG | `M_FX_Inspired` | MI_FX_InspiredText |

Three of those are `Material` objects, not instances: custom shader graphs. Their textures, resolved
from the export bytes against the count in `ReferencedTextureGuids`, are `M__FX_Sparkles` ->
Round_Flare_Sun_Dif (one, exactly what we use, so the sparks are right), `M_FX_Inspired` ->
T_FX_Inspired (one, also what we use) and `M_FX_Inspire_Rainbow` -> T_FX_Rainbow_D plus
`FX_Shared_CubeMaps.CubeMaps.SphericalSpots_Cube` and `Snow_Splash_UV_Dif` (three). So the rainbow
wave is a three-texture graph with a cube map and what is almost certainly a UV warp, and we draw
its diffuse alone on a stock additive master: a full-bleed rainbow with no falloff on a square
sprite is a hard-edged coloured square, which is what the screenshot shows.

The same explains the other two complaints. The word appears at once because `M_FX_Inspired`'s graph
reveals it and a flat translucent instance does not, and both emitters carry `EmitterDelay = 0` in
the Pre-Sequel too, so no amount of sequencing on our side will do it. And the Star is not a flare
at all: `MI_FX_LuckyCharms` is the translucent master over
`FX_CO_Env_Magic.Textures.ButtStallionImpact`, a texture that exists in the Pre-Sequel's package and
was never imported into ours.

The sting was a separate question and has a clean answer: `Ak_Play_Dlc_Quince_FX_Jack_Inspire_Rainbow`
is `bVoice = True`, so it lives in the Voice bank rather than the SFX bank that was searched first.
Ours has it, with both of its sounds embedded in the bank, for English. The German bank references
878475905 for the second sound and carries it nowhere, which is one of the six lines the Pre-Sequel
itself has no media for.

### Scoping the shader port for the Inspire materials (2026-09-22)

Reconnaissance before committing to rebuilding `M_FX_Inspire_Rainbow`, `M_FX_Inspired` and
`M__FX_Sparkles` as BL2 shaders.

The Pre-Sequel has **no RefShaderCache at all**, only `GlobalShaderCache-PC-D3D-SM3.bin` (engine
shaders). Every material shader ships inside its own package, so everything there is to have is in
`Quince_Doppel_Streaming_SF`'s `SeekFreeShaderCache`: 470 shader entries, 83 material maps,
1,132,669 bytes, of which 62 carry compiled pixel bytecode (41 of them
`TBasePassPixelShaderFNoLightMapPolicySkyLight`, the base pass an unlit particle material compiles
into). `d3d9shader.disassemble` reads them fine.

What is not yet solved is tying a material map to its shader. Walking the blob the way
`upk_import_shadercache.Remapper.walk` does gives the shader list and the map regions, and the maps
carry a readable friendly name, so the rainbow's map is found immediately (1381 bytes). Its shader
references are `(FName type, GUID, FName type)` triples and the window scan used here matches only
uncoded entries, so the map-to-code link needs parsing properly rather than by scanning.

Worth being clear about the size of the job even once that is done. The glyph shaders, the precedent
for this, were 17-instruction shaders that already existed in BL2 and needed two `def` constants
changed. These are graphs BL2 has no equivalent of, so the work is: read the algorithm out of the
Pre-Sequel's bytecode, re-implement it in BL2 shader bytecode, assemble it, key a shader map to our
material's Id and lay out a uniform expression set to match. Nothing about that is blocked, and it
is days rather than hours.

### The Star and the rainbow, rebuilt from the Pre-Sequel's own materials (2026-09-22)

Both fixed without touching a package, because of where the assets turned out to live.

**Star.** The Pre-Sequel draws it with `MI_FX_LuckyCharms`, the translucent master over
`FX_CO_Env_Magic.Textures.ButtStallionImpact`, which is why it reads as a star and our round flare
read as a blob. That texture is streamed from a TFC there, so importing it looked like a package job
until its `SourceFilePath` gave it away: `SourceContent\DLC\Aster\Effects\Textures\
ButtStallionImpact.tga`, a Borderlands 2 asset to begin with. Borderlands 2 has it in the Aster and
Anemone startup packages, and Anemone is the Commander Lilith DLC every copy of the game ships with
and which the level 30 slot already depends on. Its own instance,
`FX_Anem_ButtStallion.Materials.Mati_ButtStallionImpact`, is the same master with the same single
`Emissive_GP`, so `StarCharm` is the Pre-Sequel's material rebuilt exactly, from BL2's own texture,
at runtime.

**Rainbow.** `M_FX_Inspire_Rainbow` is a custom graph and stays unported, but the diff said what it
was buying: opacity. `T_FX_Rainbow_D` is a full-bleed sheet with no falloff, and drawing it
additively on a square sprite is a hard-edged coloured square, which is exactly what was reported.
The translucent master takes a separate opacity texture, so the round flare's falloff now shapes the
particle and the rainbow supplies the colour. Not the Pre-Sequel's warp, but soft-edged.

`_mute_materialless_emitters` also reports what it saw rather than a bare count: it returned 0 on a
run where `inspirediag` had just listed five live emitters with no material, and silent `continue`s
in its loops hid the reason.

### Looking at the textures (2026-09-22)

Several rounds of reasoning about how these particles should render ended when the textures were
decoded out of the packages and looked at (`texlook.py`: walks the Texture2D trailer, takes the
largest in-package mip, decodes DXT1 to PNG).

`ButtStallionImpact` is a **2x2 sheet**: butterfly, heart, star, horseshoe. Lucky charms, as the
material name says. The Pre-Sequel draws it on the plain translucent master and still gets one charm
per particle, so its renderer hands the sprite its sub-UVs; Borderlands 2's does not, and all four
appeared at once. It is on the SubUV master now, which is what does frame selection here.

`T_FX_Rainbow_D` is a **plain vertical rainbow gradient**: no shapes, no alpha, nothing sprite-like.
It is a colour lookup, not a particle texture. That settles the rainbow trail for good:
`M_FX_Inspire_Rainbow` samples the ramp for colour and gets its shape elsewhere, so no arrangement
of stock masters reproduces it, and drawing the ramp as a sprite is a rainbow-coloured square by
construction. The trail's own colour modules are no help either, `ParticleModuleColor_1` being a
flat 0.5 grey with a 0 -> 1.2 -> 0 fade over life. The stock-master version is soft-edged and
tinted, and that is as close as it gets without the shader port.

The same fact explains the word. `M_FX_Inspired` reveals it as the wave crosses, which is shader
work, and both games' emitters carry `EmitterDelay = 0`. So the emitter is simply held back instead:
Rainbow_Trail starts at 0.1 and runs 2.2, and `INSPIRE_TEXT_DELAY` (1.8 by default, retunable live
with `doppelskill inspiredelay <seconds>`) puts the word under the middle of the sweep.

### The restore path could strand a file too (2026-09-22)

`import_files_present()` went false again and would have taken the character slot with it. Same
shape as the apply-side bug, on the other side: `_restore_overridden` rebuilds a target from its
delta, and that write is refused for the pack of the language being played exactly as the swap is,
leaving a file that matches neither the manifest nor an override record. It now checks `target_ok`
on each target afterwards and keeps a record for anything it could not put back, so the file stays
valid until a launch where it can be. Live state repaired the same way: `SLOT_NEEDS failing: none`,
`import_files_present(): True`, `plan(): 144 ok, 0 to build`.

### StopTalking, and giving up on the ramp as a sprite (2026-09-22)

`IsTalking` alone released the effect about a quarter of a second in: it goes true and false again
while the dialog act is still starting, so "spoke, then quiet" was satisfied immediately and the
effect landed on top of the line it was meant to follow.
`GearboxDialogComponent.StopTalking` is the event that actually ends a line, so a POST hook on it
drains the queue; the poll survives only as a backstop, held off by `INSPIRE_SCREEN_FLOOR` so the
flicker cannot trip it, with the timeout still catching a line that never reports at all. The hook
had to be added to `skills.ALL_HOOKS` by hand, as every hook outside `__init__` does.

The rainbow trail is now the sparkle sprite. Every attempt to draw `T_FX_Rainbow_D` as the particle
produced what the texture is, a plain vertical gradient with no shape and no alpha: additively a
rainbow rectangle, and masked on the translucent master a green transparent one, green being the
middle of the ramp. A stock master cannot sample a ramp for colour and a sprite for shape at once,
which is precisely what `M_FX_Inspire_Rainbow` does, so the honest stock-master version is sparks
and per-particle rainbow is the thing the shader port would buy.

### The white squares were the master, not the texture (2026-09-22)

Round_Flare_Sun_Dif on the additive master gave Rainbow_Trail white squares while the four spark
emitters, on that exact material, looked right. The difference is in the emitter: Rainbow_Trail and
Star are the only two here declaring `SubImages 2x2` with `PSA_Square` alignment, every other
emitter being 1x1 and `PSA_Rectangle`. On any master but the SubUV one a sub-UV sprite comes out
untextured, which is what had been read as "the texture is wrong" for four rounds; the SubUV master
is exactly what had just fixed Star, and the same answer applies here. The trail now samples
`T_World_MuzzleFlashSubUV_GP_01`, a real 2x2 sheet of soft flash frames that the laser impact
already uses with a 2x2 emitter of its own, so the frames line up.

That leaves the colour, which the ramp can never supply through a stock master.
`skills._rainbow_tick` sweeps the trail material's `p_color` around the hue wheel for
`RAINBOW_SWEEP_SECONDS` (2.4, `doppelskill rainbowsweep <seconds|off>`) from the moment the effect
starts. Every live particle shares the colour at any instant, so it reads as a sweep through the
spectrum rather than a spread across it: the half of `M_FX_Inspire_Rainbow` a stock master can
reach, and the remaining half is what the shader port would buy.

### The shader port is unblocked (2026-09-22)

Two parsing mistakes had been making the Pre-Sequel's cache look far less readable than it is, and
both are fixed in `upk_shadermap.py`.

A material map's body is two ints, then the reference count, then that many 32-byte
`(FName shaderType, GUID shaderId, FName shaderType)` triples, then the friendly name. Scanning the
region for GUID-shaped windows, which is what had been done, only ever matched references whose
shader carried no code.

And the version token inside a shader body is the D3D9 one written little endian: ps_3_0 is the
bytes `00 03 ff ff`, not `ff ff 03 00`. Searching for the latter matches part of the constant table,
which is why 66 of 470 shaders looked compiled. **All 470 carry bytecode** and disassemble.

`M_FX_Inspire_Rainbow`'s base pass pixel shader is 636 bytes, 20 instructions, 14 slots:

    samplerCUBE PixelTextureCube_0;    s2      float4 UniformPixelVector_0;   c8
    sampler2D   PixelUE_Texture2D_0;   s0
    sampler2D   PixelUE_Texture2D_1;   s1

    texld  r0, v0, s1            ; the mask, at the sprite's own UV
    add_sat r0.x, r0.x, r0.x     ; doubled and saturated
    mul_pp oC0.w, r0.x, v1.w     ; alpha = that x the particle's alpha
    nrm    r0.xyz, v2            ; normalise the interpolated direction on texcoord3
    mad    r0.xyz, r0.z, c0.xxyw, -r0
    texld  r0, r0, s2            ; the cube map, by that direction: this is the rainbow
    mul    r1.xy, c0.zyzw, v0    ; UV with V doubled
    texld  r1, r1, s0            ; the ramp
    mad    r0.xyz, r0, v1, r1    ; cube x particle colour + ramp
    add_pp r0.xyz, r0, c8
    min_pp r1.xyz, r0, c0.w      ; clamp at 4
    mad_pp oC0.xyz, r1, v3.w, v3 ; fog

So the spread of colour is a cube map sampled by direction, which is exactly why the screenshots
show the hue varying across the sweep rather than over time, and why no stock master reproduces it:
nothing in Borderlands 2's set samples a cube map for a particle's colour. Twenty instructions and
three samplers is a small shader, and `d3d9shader` reassembles.

What remains: import the three materials and the textures they sample (`T_FX_Rainbow_D` is already
ours, `SphericalSpots_Cube` and `Snow_Splash_UV_Dif` are not, and a cube map is a new asset type for
this pipeline), wrap the bytecode in a Borderlands 2 shader body, and key a material map to each
imported material with a uniform expression set laid out for s0/s1/s2/c8.

### Both of the rainbow shader's other textures are in Borderlands 2 (2026-09-22)

Reading the disassembly paid for itself twice over. Sampler s1 is what gives each particle its
shape: `texld r0, v0, s1` at the sprite's own UV, doubled and saturated into `oC0.w`. That sampler
is `Snow_Splash_UV_Dif`, a sub-UV sheet of splash fragments, which is why the Pre-Sequel's trail is
made of pieces and every soft round or flash sprite tried here came out as mist.

Both textures that shader samples beyond the ramp exist in Borderlands 2, found through
`Anemone_Startup_SF`'s import table:

    FX_Fast_Travel.Textures.Snow_Splash_UV_Dif        Texture2D
    FX_Shared_CubeMaps.CubeMaps.SphericalSpots_Cube   TextureCube

So the trail now draws with the Pre-Sequel's own shape texture on the SubUV master, which is the
shape half of the effect without any shader work. And the port needs no texture imported: the three
materials still have to be brought over and their shader bodies rebuilt, but every texture they
sample is already in the game, which takes the cube map, the one genuinely new asset type, off the
list entirely.

### A donor shader with the Pre-Sequel's exact signature (2026-09-22)

The port turns on one question: a shader body is `head, code length, code, tail`, and the tail is the
parameter map the engine binds registers through, so dropping the Pre-Sequel's bytecode into a
Borderlands 2 body only works if the two agree on which register is what. Searching the reference
cache answers it generously. Of its 83,026 shaders, 68,702 are pixel shaders, 5,393 bind a cube
sampler and 2,499 of those are base pass. Narrowing to the Pre-Sequel's own type with exactly two 2D
samplers and one cube leaves a set whose smallest member is an exact match:

    donor  dd3db4b810ca264f90e90a8bbc0e2974  TBasePassPixelShaderFNoLightMapPolicySkyLight  668 B
    UniformPixelVector_0 c8   PixelUE_Texture2D_0 s0   PixelUE_Texture2D_1 s1   PixelTextureCube_0 s2

which is register for register what `M_FX_Inspire_Rainbow` declares, down to the input
declarations (`dcl_texcoord v0.xy`, `dcl_texcoord1 v1`, `dcl_texcoord3 v2.xyz`, `dcl_texcoord7 v3`).
Its tail can therefore be reused as it stands, which is the same move the `$` and coin glyphs made,
and recorded in `inspire_shader_donor.json` so it is not re-derived.

Remaining, and none of it is now unknown: bring the three `Material` objects into
`GD_Doppelganger_Streaming_SF` so the maps have a cooked Id to key on, build each body as the
donor's head and tail around the Pre-Sequel's code with a fresh GUID (`finish_body` already rebases
the one absolute offset a tail carries), add a material map per material with a uniform expression
set feeding s0 the ramp, s1 the mask, s2 the cube and c8 the vector, and regenerate the deltas.

### The three materials are in, and they carry the right Ids (2026-09-22)

Keying the maps to the material instances we already ship looked like it would save the import, and
it will not: `MI_FX_Rainbow` and `MI_FX_Sparkle` have byte-identical static parameter sets under the
same `BaseMaterialId` (`6ed84783e057b3409e1df7514679c3e7`, their shared `Mat_FX_Unlit_Add_MS`
parent), so a map keyed there could not tell them apart and would answer for every instance of that
master, Borderlands 2's own included. The Pre-Sequel's materials have Ids of their own, and
importing one is the proven route here: `M_DigiJack_Master` is already an imported TPS `Material`.

`upk_copy_exports` took all three cleanly, native tails and all:

    M_FX_Inspire_Rainbow  615 B (tail 112)      M_FX_Inspired  497 B (tail 88)
    M__FX_Sparkles        509 B (tail 88)
    added import FX_Fast_Travel.Textures.Snow_Splash_UV_Dif
    upk_stale_refs: 0 STALE, 0 SHARED

It resolved `Snow_Splash_UV_Dif` to a Borderlands 2 import by itself, which is the earlier finding
confirmed from the other direction. One note to keep: `M_FX_Inspired.Expressions[8]` pointed at a
`MaterialExpressionTextureSampleParameter2D` that is cooked away, so it came across as None; the
expression graph is not what renders, the compiled shader is.

Each copied material carries, inside its export data, exactly the `BaseMaterialId` its shader map is
keyed on, which is the thing the whole approach depends on:

    M_FX_Inspire_Rainbow  59c9eed79cf60e44a2e3f10d4948eaa2   at +515 of 615
    M_FX_Inspired         b87392dea930e2498770d7313e32033b   at +421 of 497
    M__FX_Sparkles        f53f7b749915ed4c8cedb9328f713e7a   at +433 of 509

`inspire_shader_maps.json` holds those Ids and all nine shader references per material with their
GUIDs, kinds and code sizes; `inspire_shader_donor.json` holds the donor. What is left is building
the bodies (donor head and tail around the Pre-Sequel's code, fresh GUID, `finish_body` for the
offset), the maps with their uniform expression sets, appending them to the package cache, and then
the live rebuild and deltas.

### The maps decoded: the port is now specification, not investigation (2026-09-22)

`shadercache_maps.decode_map_body`, the decoder written for the glyph work, reads the Pre-Sequel's
material maps as they stand, which gives the whole blueprint:

    M_FX_Inspire_Rainbow  59c9eed79cf60e44a2e3f10d4948eaa2
      vertex factories: FParticlePointSprite, FParticle, FParticleSubUV, FLocal (9 shaders each)
      uniform: vector [SelectionColor]  scalar []  tex2d [Tex#0, Tex#2]  texcube [Tex#1]
    M_FX_Inspired         b87392dea930e2498770d7313e32033b
      vertex factories: FParticleDynamicParameter, FLocal
      uniform: vector [SelectionColor]  tex2d [TexParam[Text]#0]
    M__FX_Sparkles        f53f7b749915ed4c8cedb9328f713e7a
      vertex factories: the four particle ones plus FParticleBeamTrail, and FLocal
      uniform: vector [SelectionColor]  tex2d [Tex#0]

The fourth uniform set is texture cubes, so the rainbow's three samplers land exactly where the
disassembly said: `Tex#0` and `Tex#2` are s0 and s1, `Tex#1` the cube at s2, and the material's own
referenced-texture array supplies them. None of the three carries a static parameter, so each map's
key is just its Id and four empty arrays, the `sset` shape the glyph maps already use.

The best news is the count. Across the rainbow's four vertex factories there are only **two**
distinct base pass pixel shaders: the three particle factories share `f2f4bfcc`, the 636-byte one
disassembled earlier, and `FLocalVertexFactory` has its own. A pixel shader is the material's logic
and is not per factory, so the new bodies to build are two, not thirty-six. Everything else in each
map is generic and can reference Borderlands 2's own GUIDs for the matching (factory, type), which
is what `patched_bodies` already does for the shaders it does not touch.

So the remaining work is: pick a Borderlands 2 particle material map out of the reference cache to
borrow the generic GUIDs from, build two bodies per material as the donor's head and tail around the
Pre-Sequel's code, write the three maps, append, rebuild and regenerate the deltas.

### A structural twin in Borderlands 2's own cache (2026-09-22)

Borrowing the generic shader GUIDs from a Borderlands 2 map turned up a real engine difference
first: where the Pre-Sequel has one `TBasePassVertexShaderFNoLightMapPolicy`, Borderlands 2 splits it
into four density-policy variants (`FSphere`, `FLinearHalfspace`, `FConstant`, `FNoDensityPolicy`),
so twelve shaders per factory against the Pre-Sequel's nine. The map we write has to use
Borderlands 2's set, because that is what its engine asks for, which means only the base pass pixel
shader is ours to replace and the Pre-Sequel's vertex shaders are not needed at all. The two games
agree on the pixel shader's name and, as the disassembly showed, on its inputs.

Searching the reference cache for a map whose base pass pixel shader carries the Pre-Sequel's
register signature, per vertex factory, produced better than a donor:

    M_FX_WaterSplash_Droplets  (map 790)  base 7c67730e1be27d4a833e7fce9a91e863
      FParticlePointSprite, FParticle, FParticleSubUV, FLocal    12 shaders each, no statics
      base pass PS fe034fdfb667514fa177271ae1f9d9f4, shared across the three particle factories
      uniform: vector [SelectionColor]  scalar []  tex2d [Tex#0, Tex#2]  texcube [Tex#1]

That uniform layout is `M_FX_Inspire_Rainbow`'s, exactly, and one pixel shader shared across the
particle factories is how the Pre-Sequel's map is built too. So Borderlands 2 already contains a
structural twin of the material being ported, and the rainbow's map is map 790 with four changes:
the base material Id, the friendly name, the base pass pixel shader GUID, and that shader's body
rebuilt as map 790's head and tail around the Pre-Sequel's 636 bytes of code. `Mat_JellySplatter`
(map 20) covers `FLocalVertexFactory` the same way.

Saved: `inspire_generic_guids.json` (map 790's full GUID set per factory) and
`inspire_tail_donors.json` (the per-factory tail donors and their spans in the reference cache).

### The rainbow shader is ported and in the package (2026-09-22)

Built, verified and installed. `inspire_shaders.py` holds the port and `digijack_shadercache.py`
writes it into the same `SeekFreeShaderCache` the Digi-Jack and glyph maps live in, since a package
can only have one.

The map is Borderlands 2's `M_FX_WaterSplash_Droplets` with four things changed: the base material
Id, the friendly name, the base pass pixel shader's GUID, and that shader's body, rebuilt as the
donor's two-byte head and its tail around the Pre-Sequel's 636 bytes of code. Everything else
references Borderlands 2's own shaders, which is what makes the type mismatch a non-issue: the map
carries Borderlands 2's twelve per factory, including the four density-policy vertex shaders the
Pre-Sequel does not have.

Read back out of the finished package, the map is right:

    M_FX_Inspire_Rainbow  (12 refs)
      TBasePassPixelShaderFNoLightMapPolicySkyLight   ps_3_0, 636B
      TBasePassVertexShaderFNoLightMapPolicyF*DensityPolicy x4   (reference cache)
      ...
    samplerCUBE PixelTextureCube_0, sampler2D PixelUE_Texture2D_0/1; dcl_cube present, 3 texld, 20 instructions

and the material's own texture references came through the copy remapped, in the order the uniform
sets expect: `Tex#0` the ramp at s0, `Tex#1` the cube at s2, `Tex#2` the mask at s1.

`skills.PORTED_MATERIALS` points Rainbow_Trail straight at
`Quince_FX.Materials.M_FX_Inspire_Rainbow` instead of building a runtime instance, and says so in
the log if the material is not resident rather than silently drawing the stock master.

The delta regenerated at 1.37 MB over 1262 ops, and 2.6 MB of the package now comes from the
player's own `Quince_Doppel_Streaming_SF.upk`, so the Pre-Sequel's shader is sourced from their
install and not shipped. 144 targets, `import_files_present()` true, nothing pending to rebuild.

Untested in game. If it will not load, `DIGIJACK_BISECT=nomaps` leaves every material map out and
`noshaders` every patched body, which brackets whether the fault is the new map or the new shader.

### The black squares were a NameError, and the check that exists to catch those was not running

`Part_Inspire_Screen/Rainbow_Trail>Rainbow failed: NameError: name '_find_object_any' is not defined`

`_find_object_any` lives in digijack.py; skills.py never imported it. The exception was caught by
the per-emitter handler, went into the `failures` list, and that list only appears in the
diagnostic-gated summary, so with diagnostics off nothing was logged at all. The emitter kept
whatever the package baked in, which is `MI_FX_Rainbow`, the Pre-Sequel instance whose static
permutation has no Borderlands 2 shader map: the same thing the v60 clones did, and what draws
black. The port itself was never reached.

Two fixes beyond the obvious one. Failures in `_fx_apply_materials`, per emitter and per system, are
now logged whether or not diagnostic logging is on, because an emitter silently keeping its baked
material looks exactly like a material that rendered wrong.

And `_check.py`, which exists in this repo precisely because three NameErrors had already shipped,
**checks nothing when given no arguments and prints CHECK OK**. Every patch this session was
followed by the bare form, so it reported success on a file it had not read. It now defaults to
every module in `build_release.RUNTIME`, and carries a baseline of the thirty known false positives
(names bound by a comprehension or an outer scope the walker does not follow, module constants read
by a function defined above them) so a real one stands out instead of being lost among them. Its
`_is_known` matcher also had to stop parsing the path with `[^:]+`, which on Windows stops at the
drive letter. Verified against a canary file that it does catch this exact error.

### 0.9.4, clean installed (2026-09-22)

Built from `build_release.py 0.9.4` and installed the way a player would: `doppelsetup remove`, then
`sdk_mods\Doppelganger`, `sdk_mods\settings\Doppelganger.json` and `DLC\Doppelganger` deleted, then
the zip's `sdk_mods` dropped in. Deleting the settings file matters, because first-launch auto-enable
only runs when there is none and that is what a tester hit on release day.

All of it checks: the 144 files build, the mod enables itself, the slot is there, the settings are
present at their defaults, and the ported Inspire shader survives a build from scratch rather than
only an in-place patch. That last one is the thing in-place updates never exercised, since a problem
in the delta rather than in the package would show nowhere else.

### A Pre-Sequel DLC package that is not the same on every install (2026-09-22)

A player on Discord, before 0.9.4:

    1 of Jack's files could not be built: DLC/Tulip/Compat/Content/CD_Doppelganger_Head_JackPet_SF.upk
    (ValueError: tps:DLC/Petunia/Compat/Content/CD_Doppel_Head_JackPet_SF.upk: not the expected file (hash))

The same shape as the Tulip audio pack before it: a source file that differs between installs. Both
copies here, `DLC/Petunia/Compat/Content` and `DLC/Petunia/Lic/Content`, are byte-identical, so it
is their build of the DLC that differs rather than which of the two paths resolved.

Those two Petunia content packages contributed 132 KB between them, so they are out of the source
list and travel as literal bytes instead. Removing them from `tps_cd` alone was not enough: that
only moved them into `main_pkgs`, and `Doppelganger_Customs.upk` went on reading the very file that
had failed, so they are excluded from both groups. The Petunia texture cache stays, being 8.4 MB,
matched chunk by chunk, and those chunks did match for that player, which is the useful clue: the
content of the DLC is stable across builds and the package metadata around it is not.

144 targets, deltas 3.6 -> 3.7 MB, 162 sources rather than 164.

Worth remembering for the next one of these: nothing about this stopped Jack working. The head is
not in SLOT_NEEDS, so the slot still registers, `customs._with_packages` drops the one customization
whose package is missing, and the player keeps everything else. The dialog says so badly.
