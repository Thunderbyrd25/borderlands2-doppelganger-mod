# Doppelganger for Borderlands 2

Handsome Jack (the Doppelganger from Borderlands: The Pre-Sequel) as a playable seventh character
in Borderlands 2, built on the PythonSDK.

What works: the three skill trees, the Digi-Jack action skill, his class mods, all of his heads and
skins (including the DLC ones) with normal drop-based unlocks, his voice lines, vehicles and turrets.
Single player only.

## Installing

Grab the zip from the releases page, drop its contents into the Borderlands 2 folder, start the
game and enable Doppelganger in the MODS menu. Details are in the readme inside the zip. You need the PythonSDK mod manager:
https://bl-sdk.github.io/willow2-mod-db/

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

Jack's character content is Gearbox Software's, from Borderlands: The Pre-Sequel. Thanks to the
Borderlands PythonSDK team, and to the other character ports whose install layouts this one follows.
