# Doppelganger 0.9.9.1

A hotfix for 0.9.9. Update: drop the new sdk_mods folder in over the old one and start the game. No game files are rebuilt.

## Fixes

- **Older PythonSDK versions:** the mod failed to load on them (the error mentions `on_change_anytime`), and Jack's saves showed as corrupt. That error is gone. If the mod still doesn't load for you, update the PythonSDK to its latest release.
- **Money Is Power:** saving, quitting and going straight back in could keep your stacks. Every load now starts with none. Fast travel still keeps them.
- **Sponsored By on the Orphan Maker** (setting): the element it rolls on you now lands after the Orphan Maker's hit, not before it. With a Transformer, the absorbed shock used to arrive while the shield was still full and was wasted, so the shield stayed one hit short of full for as long as you kept firing.

## For mod authors

- `digijack.spawn_clone_at(..., extra=True)` spawns a Digi-Jack on top of the usual two. It isn't counted toward the limit and doesn't need to stay near Jack, and it retires with the others when the skill ends. The Extra Skill Trees mod's Divide and Conquer uses it.
