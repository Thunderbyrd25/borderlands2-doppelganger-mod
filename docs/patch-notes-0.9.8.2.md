# Doppelganger 0.9.8.2

A hotfix for 0.9.8.1. Update: drop the new sdk_mods folder in over the old one and start the game. No game files are rebuilt.

## Fixes

- Loading a save soon after reaching the main menu could crash the game. The mod held on to a game object that is replaced when a save loads.
- **Optimism**: the explosion when a Digi-Jack dies now does damage. It only knocked enemies back before. The damage scales with level and your Optimism rank (class mod points included), as in the Pre-Sequel.
- **You Have My Shield**: a Digi-Jack wearing a nova shield now sets off a full nova when it dies, at the size set by the Digi-Jack nova radius setting. Before, only the nova from its shield breaking worked; the one on death had no radius and almost no damage.
- **Sponsored By**: the Maliwan elemental bonus now comes from gun hits only. Merger's wrist lasers and damage over time (including Merger's shock afterwards) no longer set it off.
- **Compound Interest** now works with sniper rifles.

The Optimism and death nova problems were not new in 0.9.8: part of the Digi-Jacks' data didn't survive the port from the Pre-Sequel, and those two effects have been missing it since they arrived.
