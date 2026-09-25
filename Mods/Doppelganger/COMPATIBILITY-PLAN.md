# Making Jack independent of other character mods

Written 2026-09-24, after a session spent chasing three bugs that appeared when Nisha and Athena
were installed alongside Doppelganger. The goal: nothing another character mod does to Borderlands 2
should reach Jack.

## What actually collides, measured

Not guesses. Each of these was observed in this install.

| collision | evidence | kind |
| --- | --- | --- |
| `CustomizationUsage_ExtraPlayerC` | Nisha's `custom_dlc_loader` hardcodes it (`__init__.py:12382`); our log read `usage name 'Lawbringer' -> 'Doppelganger'` on every registration, and hers wrote it back | namespace |
| `DLC/Tulip/Compat/Audio/Audio_Banks_tulip.pck` | Nisha's installer overwrote ours, 2079231 B -> 9351299 B | file |
| asset library sublibrary index | our slots moved `ItemTypes #103 -> #105` as other mods joined; a save encodes the index, so an equipped class mod resolved to someone else's asset and renamed itself | namespace |
| melee `AnimName` | Athena writes `mv.AnimName` on every melee SpecialMove reachable from the player's pawn, including our own `GD_Doppelganger_Streaming.Anims1st.WeaponAnim_Melee` | live object |

## What renaming buys, and what it does not

UE3 identifies objects by full path, so two packages both exporting
`GD_PlayerShared.Anims.WeaponAnim_Melee` share ONE in-memory object. A copy at the same path is not
ours; only a copy at a different path is. Renaming therefore defends against file overwrites, by-path
lookups and bundle collisions.

It does not defend against a mod that walks the live object graph from the player's pawn. Athena's
melee code does exactly that, and it reached an object that is *already* in our namespace. When Jack
is the active character, his objects are the ones under her walk by definition. That case needs our
runtime reassert (written, `characterslot.melee_tick`), or her gating on her own body class.

## Scale

`GD_Doppelganger_Streaming_SF.upk`: 5349 exports under Jack-owned names, **5595 under shared or
Gaige names**. The large shared roots are `FX_Tulip_CHAR_Mechromancer` (1589), `Anim_Mechromancer`
(531), `GD_PlayerShared` (366), `Anim_1st_Person` (361), `Anim_Soldier` (327). Most of those are FX
and animation assets no other mod rewrites; a blanket rename would be a very large job for little
gain. Rename by evidence, not by count.

## The plan, in order of value over risk

**1. Usage slot.** Move Jack to `CustomizationUsage_ExtraPlayerD` (nothing else in the install claims
D through H) and never rename a usage another mod has already named. Small, self-contained, fixes a
proven collision. Was applied and then reverted on 2026-09-24 only because it was briefly suspected
in the cliff bug, which turned out to be null customizations in saves; it is safe to restore.
Note `build_customs.py` bakes `ExtraPlayerC` into the packages in five places; the runtime
`_fix_usage()` re-tags, but the two should agree before the next package build.

**2. Asset library slots.** `classmods.join_sublibraries` appends and takes whatever index it gets,
so our index moves whenever another mod joins first, and saved items resolve to the wrong asset.
Needs a stable slot: either occupy a reserved high index, or stop encoding items by a slot we do not
control. Design work, then a small change. Do not ship a guess - this one corrupts gear.

**3. Audio file name.** `Audio_Banks_tulip.pck` is a Tulip file we overwrite and Nisha overwrites
after us. Jack's own banks already live in `DLC/Doppelganger/Compat/Audio/Audio_Banks_doppelganger.pck`;
find out what still needs the Tulip copy and move it, so no mod's installer can clobber it.

**4. Move our packages out of `DLC/Tulip/Compat/Content`.** The biggest structural win and the one
with a real obstacle. Our 136 files sit in Tulip's folder because
(`install_dlc.py`): "the engine's package file cache only covers CookedPCConsole plus DLC folders
installed at startup; ours is installed too late", and loading them from CookedPCConsole instead
raced the engine's startup linking (the intermittent `MainGameRefs_SF mislinked` crash, 3 of 10
launches). So this is blocked on making `DLC/Doppelganger` a folder the engine enumerates at
startup rather than one we register at runtime. Investigate what BL2 requires of a DLC folder for
the startup scan (contver.bin, WillowDlc.ini, PackageId) before moving anything.

**5. Rename `GD_PlayerShared` objects into our namespace.** Only after 1-4, only that root, and only
if something is still reaching them. Our own history warns the cost is real: renaming the shadowed
`GD_Tulip_*` packages stopped them auto-loading, and `SkillTreePath` is a lazily-resolved string a
rename breaks silently.

## Rules for doing this work

Three regressions were introduced on 2026-09-24 while fixing real problems, and all three came from
the same mistake: putting work on a hot path without asking what else the engine was doing.

* Nothing that LOADS a package may run at module import or from a per-frame tick. Both were done
  yesterday; the first raced the startup linker, the second died inside pyunrealsdk during DLC load.
* A save written while our definitions are absent records NULL customizations, and the repair path
  must survive a short `AppliedCustomizations` array (it raised `IndexError` and so never repaired).
* Verify each change on its own before starting the next, and keep the last known-good build
  (`Mods/release/Doppelganger_0.9.6.zip`) as the restore point.

---

# Open: old saves lose the default skin (2026-09-24)

A Jack created AFTER the fixes below is correct: default head and skin, visible on the cliff, and
the skin survives a save and quit. Saves made BEFORE keep losing "Jack's Regular Attire".

What is known:

* It is persisted damage, not live logic - new saves made with the same code are fine.
* The damage window is the evening of 2026-09-24, when two of our changes were briefly live: the
  default head/skin load was deferred off import (so a save written while they were absent records
  NULL customizations), and `EligibleUsage` was moved to `ExtraPlayerD` while the packages still
  tagged the definitions `ExtraPlayerC` (so the engine rejected the default head and skin as
  ineligible and dropped them). Either would explain a save that lost its skin.
* `ensure_pawn_customized` did not log once while loading an affected save. It only acts when
  `getattr(pawn, "SkinCustomizationData") is None` after a 30 s grace, so either the slot is not
  None (it holds something that later fails) or the pawn was already in `_pawn_defaults_done`.
* `_missing_defaults` keeps a slot whose `cur.Name == default.Name`, so a save that still holds
  `Skin_Default` is left alone - correct, unless what it holds is a reference that no longer
  resolves, which would look the same to that test and different to the engine.

What to do next, and NOT by guessing: read one damaged save. There is no parser in the repo
(`bl2save.py` is referenced in memory but absent), so either write one or add a one-shot console
command that prints `save.AppliedCustomizations` for the loaded character. Compare a damaged save
against a new one. That single comparison decides whether the slot is null, holds a dead reference,
or holds something valid that the engine rejects for another reason - three different fixes.

Do not add more repair code before that reading exists. Three regressions on 2026-09-24 came from
fixing this family of bugs by inference.

---

# SOLVED: the black Gaige class mods (2026-09-24)

Reproduced locally at last, and the mechanism is understood.

## Why the developer could never see it

`DLC/Mancana` is the Ultra HD Texture Pack, 9.1 GB, and it supplies remastered textures at the SAME
object paths. On a machine that has it, the remaster wins and neither Tulip's copy nor ours is ever
read - which is why our copy rendered perfectly with its offsets wrong by +79 AND by +20000000.
Roughly half of players do not install it (it costs performance), and those are the reports.

Reproduction rig: rename `DLC/Mancana` aside. The class mod goes black. Rename our
`Doppelganger_Startup_SF.upk` aside as well and it renders again - so the package is the cause, by
control, not by inference.

## The mechanism

`TextureFileCacheName` is a bare string, `'CharTextures_tulip'`, and the engine resolves it against
the DLC that OWNS the package, not the folder the file sits in:

    Tulip's copy   PackageId 2   -> DLC/Tulip/Compat/Textures/CharTextures_tulip.tfc      exists
    our copy       PackageId 26  -> DLC/Doppelganger/Compat/Textures/CharTextures_tulip.tfc  DOES NOT

So our copy's mips never arrive and the class mod is black. The export bytes are **identical** to
Tulip's - same offsets, verified - which is why the 0.9.6 byte-match fix changed nothing: it
corrected offsets that were already right, into a cache we cannot reach.

## What the package actually is

    679 exports, of which 674 are at paths Tulip also owns
    673 of those 674 are BYTE-IDENTICAL to Tulip's
    unique to us: GD_DefaultCustoms_Doppelganger.Mechro.Head_Default / .Skin_Default (+3 packages)
    modified by us: UI_Tulip_CharacterPortraits.Mechromancer (974 B in Tulip, 4642 B here)

The whole package exists to add two customization definitions and change one portrait. Everything
else is clone baggage, and every one of those 674 is a load-order lottery with Tulip and with any
other mod. Eleven are streamed textures, and those are the ones that visibly break.

## The fix

Rebuild `Doppelganger_Startup_SF.upk` with only what is ours: the two `GD_DefaultCustoms_Doppelganger`
definitions and their package objects, everything else resolved as IMPORTS of Tulip's package rather
than re-exported. Then:

* without the HD pack, Tulip's copy serves the textures - correct;
* with the HD pack, the remaster serves them - correct;
* 673 duplicate objects stop competing with Tulip and with other character mods.

Decide separately what `UI_Tulip_CharacterPortraits.Mechromancer` is for. It sits at GAIGE's portrait
path, so whatever we put there is what Gaige shows whenever our package wins the load; if Jack needs
his own portrait it belongs at a Doppelganger path, not hers.

## Correction, and the complete mechanism (2026-09-24, later)

Two things above are WRONG and are corrected here.

**Duplicate exports are not a "load-order lottery" between equals.** When a package exports a path
that already exists, the engine keeps the first object and the second package's own references bind
to the existing one. So our copies were harmless ALIASES - our materials asked for Gaige's textures
and got Tulip's working ones - right up until our package is the one that loads first. It is:
"Doppelganger_Startup_SF" sorts before "Tulip_Startup_SF" in the same Content folder.

**So it was never about our offsets.** Our texture exports are byte-identical to Tulip's and their
mip offsets are correct. They fail because `TextureFileCacheName = 'CharTextures_tulip'` resolves
against the DLC that OWNS the package: from `PackageId 26` that cache does not exist. Ours load
first, so OUR texture objects are the ones that exist, and Tulip's own materials then bind to them
too.

Why only the class mods and not her body: we duplicate the six class-mod textures and the ten
`Tulip_Char_Mechromancer.Materials.Mati_ClassMod_Mechro_*` instances, but NOT her body textures.
Anything we do not duplicate comes from Tulip and works.

Why the Ultra HD pack hides it: `DLC/Mancana` supplies remastered textures at the same paths and
wins ahead of both, so neither copy is read. Half of players do not install it.

**Renaming is NOT the fix, tried and reverted.** Renaming our five package objects stopped the
shadowing but turned our aliases into real, separate objects, so our own materials bound to copies
that genuinely cannot reach the cache - Gaige's whole body went black and Jack crashed. Renaming
only the textures drags the MICs; renaming the MICs drags the ClassModDefinitions; every one of
those shadows Tulip too. The chain does not terminate.

**The fix is to stop exporting the duplicates.** Remove the duplicated exports from
`Doppelganger_Startup_SF.upk` and resolve what remains as IMPORTS of Tulip's package. Note
`upk_add_import.py` reuses an export of the same path as an import's outer, so the outer chain has
to be handled deliberately or the import resolves back inside our own package.

Given the package is 673 byte-identical copies of Tulip's existing to provide two junk definitions
(`GD_DefaultCustoms_Doppelganger.Mechro.Head_Default` is literally Gaige's, and the one object we
modified is a vestigial portrait graft the code no longer uses), the better job is to rebuild it
from nothing containing only what is ours, rather than to subtract from the clone.

Reproduction rig: rename `DLC/Mancana` aside, and the class mods go black on the developer's machine.

---

# RESOLVED: the black Gaige class mods, for real this time (2026-09-24, late)

The mechanism above (a bare `TextureFileCacheName` resolved against the DLC that owns the package)
was right; the section above still understated the scope and proposed the wrong remedy. What the
bisect established, one package at a time, with `devtools/bisect_target.py` (file AND manifest
entry removed, because `assets.py` rebuilds a missing target at import and had voided the earlier
"remove the file" test):

    both packages out                 -> class mod textured
    GD_Doppelganger_UI in (pristine)  -> black        it is a full Tulip_Startup_SF clone too, not a UI package
    UI textures renamed, Startup in   -> black        rename drags the ten Mati_ClassMod_* by export index
    both packages in, six textures
      INLINED in each                 -> TEXTURED

**Fix shipped:** `upk_inline_from_tfc.py` on the six `Tulip_Char_Mechromancer.Textures.*ClassMod*`
copies in BOTH `GD_Doppelganger_UI.upk` (1.0 -> 2.3 MB) and `Doppelganger_Startup_SF.upk`
(0.7 -> 1.9 MB); deltas regenerated, manifest spliced, both verified to rebuild byte-identical
(+~1.1 MB download). The copies are now self-sufficient, so it no longer matters which package wins
or whether the Ultra HD pack is installed.

Everything static had said the copies were fine (0 of 673 export bytes differ, mip offsets equal,
native tails equal, asset sublibraries equal, no RefShaderCache Id collision, and the runtime
`ResidentMips` mirror read 10/10 while the mesh drew black). Rebuilding the clones "from nothing"
remains the better long-term shape, but it is no longer needed for this bug.

**Second bug found on the way:** the runtime class-mod material pass in `classmods.py` (SetParent +
Set*ParameterValue on 25 instances of BL2's shared `Master_ClassMod_02`, at DLC refresh) blacks
Gaige's whole body on the character-select cliff; disabling that pass alone clears it. Rewritten to
construct each instance from the cooked TPS MIC as a template with no calls afterwards (in test).

---

# 2026-09-25 wrap-up: what was fixed today, and what is left

Confirmed in play, one at a time:

1. Black Gaige class mods (no Ultra HD pack): six streamed texture copies inlined in
   `GD_Doppelganger_UI.upk` and `Doppelganger_Startup_SF.upk` (section above).
2. Black Gaige body on the character-select cliff: the runtime class-mod material pass moved out of
   `classmods.setup()` into `ensure_materials()`, built only when Jack is in play.
3. Skill points spendable before the action skill: `progression.sync_live_tree` now walks the parent
   branch (`_open_branches`) the way the engine does.
4. Gaige -> Quick Change -> save-quit -> Jack fatal in load: `rooting.release()` is a no-op; our content
   stays rooted for the whole session so native tables never point at freed objects. GC-timed; the
   three earlier "fixes" were guesses and are recorded as such in memory.
5. Jack missing from the cliff after another character's preview: `customs.register(for_jack=True)`
   from the FinishSaveGameLoad hook, and `classmods.tick()` no longer gates the customization
   re-registration on materials it no longer builds.
6. "Jack" head offered to Gaige, and listed twice for Jack: a stray second pair of his defaults at the
   ROOT of the streaming file (`GD_Doppelganger_Streaming.Head_Default` / `Skin_Default`, tagged with
   Gaige's usage). Buried under an unclaimed usage (`_bury_stray`), saves migrated off it
   (`migrate_stray_defaults`).
7. Class-select pickers greyed on a second click / Gaige offered "Jack" on a first click: a 5 s hold on
   pruning after a Jack registration (the tick's identity read flickers while a preview pawn is rebuilt),
   and `prune_if_not_ours` reads the list instead of a "done" flag, because the engine re-adds Jack's
   defaults on every rebuild. `doppeldiag calls <seconds>` traced the screen's call sequence.

Left:

- DONE 2026-09-25: the stray pair in `GD_Doppelganger_Streaming_SF.upk` was not deleted but MOVED to
  its canonical path (`GD_DefaultCustoms_Doppelganger.Doppel.*`, cloned package objects, the four
  body classes follow by index) - the way Gaige's streaming file carries her own defaults, so the
  engine dedupes it against the customs file's copy. Confirmed in play; the runtime burial and
  save migration stay as safety nets for saves written by earlier builds.
- The Quick Change strip hook that 0.9.6 shipped with is gone; it re-assigned arrays on a reused
  movie object. Testers on 0.9.6 have the crash in fix 4 as well; both need the next release.
- The repo's last commit predates 0.9.6. Commit when the user says so; never `git checkout` a
  runtime file (Mods/release/Doppelganger_0.9.6.zip is the baseline).
