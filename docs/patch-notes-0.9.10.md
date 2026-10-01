# Doppelganger 0.9.10

Update: drop the new sdk_mods folder in over the old one and start the game. On the first launch the mod rebuilds Jack's English voice bank. If it asks you to restart the game afterwards, do.

## New

- **Merger's lasers work like the Pre-Sequel's.** They come out of Jack's wrist gauntlets and meet where your crosshair lands, on walls, enemies and curved surfaces alike. They stay locked to the wrists through fast turns, strafing and jumps. Their damage lands where you aim.
- **Activating your action skill during Merger** cancels Merger and sends out the Digi-Jacks, as in the Pre-Sequel. BL2 used to ignore the button until Merger finished.
- **You Have My Shield, special shields on a Digi-Jack's death:**
  - **Impaler and Antagonist:** the Digi-Jack fires a burst of the shield's spikes (the Impaler's homing corrosive darts, the Antagonist's slag balls) at nearby enemies as it dies.
  - **Flame of the Firehawk:** one Phoenix nova when the Digi-Jack dies.
  - **Deadly Bloom:** its nova goes off when the Digi-Jack dies, standing in for the Fight For Your Life nova. A Digi-Jack that dies with its shield still up, for example when its time runs out, gets two novas: the shield break and the death.
- **Leadership:** recalling the Digi-Jacks by holding the action skill button now counts as their deaths for Leadership, as in the Pre-Sequel.
- New settings, all off by default:
  - **Marginal Benefit: in hand only.** Marginal Benefit's reload on a grenade throw refills only the weapon in your hands.
  - **Money Is Power keeps its stacks.** Your stacks survive a save and quit.
  - **Infinite Merger (Pre-Sequel bug).** The Pre-Sequel's endless Merger glitch: activate your action skill just as Jack's arms finish rising, before the lasers appear. The lasers then keep firing while you shoot, throw grenades and drive, until you use Merger again or change zones.

## Fixes

- **Sponsored By's Maliwan bonus** now applies its element with weapons that can't crit: launchers, Torgue-barreled guns and anything else that hits with splash damage. The bonus damage showed, but slag (or any other element) never stuck.
- **Player Callouts** now covers Jack. With it off, his lines and skill quotes (Leadership, Promote the Ranks, Sponsored By and the rest) are silent, like every other character's. Inspire's lines still play, since they are the skill's effect. With it on, the default, nothing changes.
- **Linux:** with the native Linux version of the Pre-Sequel, Jack's character slot stayed locked, asking for a restart on every launch. The Inspire subtitle files it was waiting for are now optional: a language your Pre-Sequel doesn't have is skipped, and a different version of a file is used as it is.
- **Performance:** less work per frame with a crowd of Digi-Jacks out, and a periodic check that could cause a small hitch is now spread over several frames.
- **Settings menu:** descriptions are shorter, so they fit the menu's description box.
