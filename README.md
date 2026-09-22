# Doppelganger for Borderlands 2

Handsome Jack (the Doppelganger from Borderlands: The Pre-Sequel) as a playable seventh character
in Borderlands 2, built on the PythonSDK.

What works: the three skill trees, the Digi-Jack action skill, his class mods, all of his heads and
skins (including the DLC ones) with normal drop-based unlocks, his voice lines, vehicles, co-op, and
the level 30 boost when the Fight for Sanctuary DLC is installed.

## Installing

You need the PythonSDK mod manager (https://bl-sdk.github.io/willow2-mod-db/) and a Borderlands:
The Pre-Sequel installation on the same PC. The zip carries no Pre-Sequel content: drop it into the
Borderlands 2 folder, start the game, and the mod rebuilds Jack's game files from your own two
installations (about half a minute), then asks for one restart. Details, updating and removal are in
the readme inside the zip; the player-facing text is in `docs/nexus-page.md`.

## Layout

- `Mods/Doppelganger/` - the mod itself (the `*.py` modules that ship) and the tools that build
  the game packages (`upk_*.py`, `build_*.py`, `install_dlc.py`, `build_release.py`). The tools work
  on the cooked `.upk` files directly, no editor involved. `devtools/` holds diagnostic modules
  (object dumps, breadcrumbs, skill tracing) that are not part of the mod.
- `reference/` - notes pulled from the game data: Jack's skills, where every head and skin drops from.
- `docs/DEVLOG.md` - the working log kept while building this, if you want to know why something is
  the way it is.
- `Mods/upk backups/`, `Mods/release/`, `extracted-assets/` - build outputs, not in git.

## Building the packages

Everything Jack-shaped is rebuilt from a Borderlands 2 install and a Pre-Sequel install with the
scripts in `Mods/Doppelganger`. The streaming package is versioned (`build_vNN.py` steps),
heads and skins come from `build_customs.py`, and `build_release.py` assembles the release zip.

## Credits

Jack's character content is Gearbox Software's, from Borderlands: The Pre-Sequel, rebuilt on the
player's PC from their own copy. Thanks to the Borderlands PythonSDK team, and to LJBreeze, whose
Nisha mod showed how a mod's own DLC folder can carry a character's audio (looked at for the idea,
no code shared).
