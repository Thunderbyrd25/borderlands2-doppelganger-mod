# Doppelganger 0.9.8

Update: drop the new sdk_mods folder in over the old one and start the game. No game files are rebuilt.

## New

- **Chronicler Of Pandora**, a new legendary class mod for Jack, based on the Pre-Sequel's Chronicler Of Elpis with its cryo bonuses turned into slag: +Slag Chance (slag guns), +Slag Damage, +Shield Capacity, and +4 to Lean On Me, Persistence, Optimism, Winning and Company Man. It is a reward for "More History of Simulated Violence" (the repeatable Digistruct Peak run): every time you finish it as Jack you can pick it instead of the gun. Other characters only see the gun.
- New setting, **Lean On Me slag shot** (off by default): the Digi-Jacks' Lean On Me bonus shot is slag instead of corrosive, and the skill's description says so.
- New setting, **More accurate On My Mark** (off by default): the Digi-Jacks throw their On My Mark grenades straight at the marked enemy on a fast, flat path, leading it if it moves, instead of lobbing them over.
- New setting, **Digi-Jacks scale with OP level** (on by default): Digi-Jacks are your level plus your Overpower level, so they keep up in OP levels.
- New setting, **Digi-Jack nova radius** (1x to 5x): with You Have My Shield, the Digi-Jacks wear a copy of your shield; this makes a nova shield's blast bigger on their copies. Your own shield's nova is not changed.

## Fixes

- Travelling (fast travel or walking into a new area) while Digi-Jacks are out: they are now removed before the new map loads. Before, they stayed in the world through the loading screen, which fits the reports of loads that hung for a long time and maps that came up with no enemies, vendors or ammo crates, mostly with the action skill active.
- Jack's tubby class mods (Legendary Economist, Antagonist, Protagonist) and his Dragon Keep class mod (Sorcerer) now drop reliably. The game rebuilds those loot lists every time you spawn or change maps, and Jack only came back into them up to a minute later, so anything rolled in between left him out, including every tubby that spawned with the map. He is now put back right before the loot is rolled. Thanks to the Loot Randomizer's author for the approach.
- The quotes of Optimism, Compound Interest and Supply and Demand showed twice in the skill tooltip at ranks 1 to 4. They now show once, in orange, at the end of the description, and Compound Interest's Next Level line is no longer cut off at the bottom of the box.
- Starting or ending the action skill while driving no longer causes an error. The action skill's HUD update was sent to the vehicle instead of Jack.
- Removed leftover debug code that ran on enemies' behaviour and wrote lines to the log.

## Tip: Jack grunts but never talks

If you hear Jack's jump and melee grunts and the Digi-Jacks talking, but never Jack's own lines, turn on Player Callouts in the game's audio options. Jack's voice comes from the Pre-Sequel, where that setting silences his spoken lines but not his grunts (it did the same there). Gaige ignores the setting, which is why it doesn't show up with her.

## Reports we'd like logs for

**Crashes.** Some players get a crash when continuing, loading a save from the character select screen, or saving and quitting. We haven't been able to reproduce it yet. To find it, the mod now writes where its own code was when the game crashed to `Borderlands 2\Binaries\Win32\Plugins\doppel_fault.log` (the previous session's is kept as `doppel_fault.log.old`). If you get a crash, please send that file together with `unrealsdk.log` from the same folder, before starting the game again.

**Money Is Power losing its stacks.** There are reports of the stacks resetting at random, or when getting into a vehicle or the Boom Bewm cannon. We couldn't make it happen, so the mod now writes a line to `unrealsdk.log` whenever the stacks are reset, saying what was going on at the time. If it happens to you, please send `unrealsdk.log` before starting the game again.
