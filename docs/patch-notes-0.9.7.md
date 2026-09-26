# Doppelganger 0.9.7

Update: drop the new sdk_mods folder in over the old one and start the game. Only what changed is rebuilt.

## New

- Digi-Jack appearance (top of the Doppelganger settings): pick a hologram color and a head for each of the two Digi-Jacks. The head list shows the heads you have unlocked; the default, Same as Jack, follows the head you're wearing.
- Sponsored By now shows its manufacturer bonus in the large Pre-Sequel HUD slot, like it does in TPS. The slot is built from your TPS files; if that fails, the small icon is used as before.
- New setting, Compound Interest drops cash (off by default): when Compound Interest pays out, the enemy also drops one money pile per 100% on its counter, rounded down (210% drops 2, 1400% drops 14). In co-op this works when the Jack player is the host.

## Fixes

Digi-Jacks and skills
- The first Digi-Jack after a head change no longer comes out with the default or an untextured head.
- Changing heads while a Digi-Jack is about to spawn no longer crashes the game.
- Digi-Jacks no longer slide around in spots with no navmesh (the start of Opportunity, next to the pillar in Sanctuary).
- Delegation keeps working after the first pair of Digi-Jacks.
- Winning now restores shield when a Digi-Jack dies with Leadership.
- Compound Interest is no longer consumed by damage that isn't from a gun (for example an Antagonist shield's slag ball).
- With You Have My Shield and an adaptive shield, Digi-Jacks no longer come out nearly dead and die straight away.
- With You Have My Shield, travelling while Digi-Jacks are out no longer ends in an endless loading screen or Jack falling through the floor.
- Kill skills no longer run out while the game is paused (inventory, menus).

Class mods
- Tubbies now drop Jack's Legendary Economist, Antagonist and Protagonist, weighted toward your own class the same way as everyone else's (Ultimate Vault Hunter Mode only, as in vanilla).
- Jack's Tiny Tina's Assault on Dragon Keep class mod (the Sorcerer) now drops from the same places as the other characters' (Dragon Keep's storage lockers, cash chests and Buttstallion), weighted toward your own class.
- Projection now actually grants its Hyperion gun damage and Hyperion accuracy (a tighter resting crosshair on Hyperion guns), and the card says so.

Skill points
- The skill point settings (Action skill level, Pre-Sequel skill point total, Single-point row) no longer affect other characters. A character who picked up 2 extra points from this is recounted the next time you load it.
- Points can no longer be put into the trees before Expendable Assets has its point.
- With the Pre-Sequel skill point total on, a save and quit no longer gives back 10 spare points.

Heads, skins and the character screen
- Eridian Loaned, Never Say Dye, Rantaclaus and Dia de El Jacko now show their own chest prints (and Dia de El Jacko its face paint) instead of the Hyperion logo.
- Jack's holstered pistol now shows on his thigh on the character select cliff and in the inventory.
- Jack no longer appears headless or invisible on the main menu cliff with some saves.
- Jack's head and skin no longer grey out when you click him a second time in character select.
- Gaige's Quick Change no longer offers Jack's head.
- A save that listed one "Jack" head with nothing equipped now shows the right head as equipped.
- Five of Jack's skins can now come out of slot machines.
- Gaige's body no longer renders black on the character select cliff for players without the Ultra HD pack.

## Changes

- The Conjurer class mod is now called Sorcerer. Ones you already have are renamed automatically.
- Less work per frame: the skill point checks, Compound Interest's counters, Sponsored By with shotguns and the class mod checks were all trimmed.
- A quieter log. The detailed lines written on every cast and kill now only appear with Diagnostic logging turned on.
