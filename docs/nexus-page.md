# Nexus page draft: Doppelganger

Structure first (what the established BL2 SDK character pages do: a one-line pitch, a feature list,
requirements before installation, numbered install steps, a bug-report section that says what to
send, credits and permissions), then the text to paste. Nexus takes BBCode; the headings below map
to [size=5][b]...[/b][/size] lines, the lists to [list][*]...[/list].

Fields on the page itself
- Title: Doppelganger - Handsome Jack as a 7th Vault Hunter
- Category: Characters (or Gameplay Changes if the site has no character category)
- Tags: Pre-Sequel, New Character, PythonSDK, Co-op
- Requirements tab: PythonSDK (link the willow2 mod manager page), Borderlands: The Pre-Sequel
  (an installed copy on the same PC: Steam, Epic or GOG), Commander Lilith & the Fight for
  Sanctuary (optional: the level 30 boost only)
- Files tab: one main file, Doppelganger_<version>.zip, "drop into the Borderlands 2 folder"
- Images: character select with Jack, the skill trees, a Digi-Jack fight, the Quick Change list of
  heads, a co-op shot with two Jacks
- Permissions: no reuploads; the source is public (link the repository); TPS assets are never
  redistributed (the mod rebuilds Jack's files from the player's own Pre-Sequel installation)

---

## Description

Handsome Jack's body double, the Doppelganger from Borderlands: The Pre-Sequel, as a seventh
playable character in Borderlands 2. Not a reskin: his three skill trees, his Digi-Jack action
skill, his class mods, all of his heads and skins with drop-based unlocks, his voice lines, and
co-op.

## Features

- All 38 skills across The Hero of This Story, Greater Good and Free Enterprise, with their TPS
  behaviour reproduced in BL2, the co-op ones included (Commitment, Supply and Demand, Integrity,
  Inspire, Leadership, Collaborate).
- Expendable Assets: two Digi-Jacks with TPS's combat AI and wrist lasers, Badass Digi-Jacks and
  the Digi-Missile Barrage from Promote the Ranks, On My Mark. The Merger gives Jack the wrist
  lasers, as in TPS.
- Every Doppelganger class mod, blue through legendary, dropping from the same sources as the
  other classes' mods, with Jack's own presentations and card text.
- All of Jack's heads and skins, including the DLC ones, unlocked the way the other Vault
  Hunters' are (Bloody Harvest, Wedding Day Massacre, Son of Crawmerax, Tiny Tina's chests, the
  slot machines, Torgue tokens, and so on). A MODS menu setting unlocks everything for players
  who do not want to farm.
- Jack's voice: skill quotes, taunts, the menu greeting, downed and revive lines, vehicles, in the
  game's language when the Pre-Sequel has it.
- Three settings for how the trees fill: the one-point middle row (1 point as in TPS or 5 as in
  BL2), the action skill level (3 or 5), and the Pre-Sequel's 68-point total instead of BL2's 76.
  Raising the middle row refunds your points, since a build made under the looser rule sits in
  rows the stricter one will not open.
- An Inspire language setting: his Inspire lines in French, German, Italian, Japanese or Spanish
  while the rest of the game stays in yours.
- Switches for the things people asked to turn down: Integrity's explosion on an enemy, and how
  often Jack talks, from every time down to off. Inspire is never held back.
- Co-op: works as host or client. Everyone in the session needs the mod installed and built.
- A Create New Level 30 DOPPELGANGER entry next to the other classes' when Commander Lilith & the
  Fight for Sanctuary is installed.

## Requirements

- Borderlands 2 on PC with the PythonSDK mod manager installed (willow2 mod manager, link).
- Borderlands: The Pre-Sequel installed on the same PC (Steam, Epic or GOG; any drive). The mod
  ships no Pre-Sequel content: on the first launch it rebuilds Jack's game files (about 260 MB)
  from your own Pre-Sequel and Borderlands 2 installations, in about half a minute. Without a
  Pre-Sequel installation the character does not appear.
- Windows. Tested on Steam Borderlands 2 with a Steam Pre-Sequel.

## Installation

1. Install the PythonSDK mod manager and run the game once so it sets itself up.
2. Download Doppelganger_<version>.zip and extract it into your Borderlands 2 folder (the one with
   Binaries, DLC and WillowGame in it). It only adds a sdk_mods\Doppelganger folder.
3. Start the game. The mod turns itself on (it shows as enabled under MODS), finds your Pre-Sequel
   installation and builds Jack's files. A message appears when they are ready: restart the game
   once.
4. Jack is in the character list.

If the Pre-Sequel is somewhere the mod cannot find, open the console and run
doppelsetup path <folder> with your Pre-Sequel folder, then restart.

## Updating

Extract the new zip over the old one and start the game. Changed files are rebuilt in place; a
restart is only asked for when the update adds new files. Your Jack saves carry over.

## Uninstalling

Run doppelsetup remove in the console and close the game; the files the game had open are
deleted at the next launch, before it loads anything. Then delete sdk_mods\Doppelganger and
DLC\Doppelganger. Saves made with Jack show as unloadable while the mod is absent and load again
once it is back.

## Known issues

- Jack speaks the game's language where the Pre-Sequel has his lines in it (French, German, Italian,
  Japanese, Spanish), English otherwise.
- Photo mode (the SDK photomode mod) works with the Digi-Jacks out; they pause while you frame
  the shot.
- The Digi-Jacks are the player's Deathtrap slot under the hood; a few Deathtrap-specific effects
  from other mods may touch them.
- A first launch on a slow drive can take a minute before the "restart" message.

## FAQ

**Does it work with Quick Startup?**
Yes, with Quick Startup's **Safe Mode** on (its default). It can load you straight into your Jack
save. With Safe Mode off, some setups freeze on the legal screen at launch. That happens with or
without Doppelganger installed, so keep Safe Mode on. Offline Helpers makes Safe Mode start almost
as fast. If you're already stuck: close the game, open
`sdk_mods\settings\quick_startup.json` and set `"Safe Mode"` to `true`.

## Bug reports

Turn on "Diagnostic logging" in the MODS menu entry for Doppelganger, reproduce the problem, then
post the SDK log (Borderlands 2\Binaries\Win32\Plugins\unrealsdk.log) with the output of
doppelsetup status from the console. Say which store your Pre-Sequel comes from and the game
language.

## Credits

- Gearbox Software for the Doppelganger and everything of his that this mod rebuilds from The
  Pre-Sequel and Borderlands 2 on your own PC.
- The Borderlands PythonSDK team (willow2 mod manager, unrealsdk, mods_base).
- LJBreeze, whose Nisha mod showed how a custom DLC folder can carry a new character's audio.
- The testers who played through the builds and sent logs.

Source and issue tracker: <repository link>.
