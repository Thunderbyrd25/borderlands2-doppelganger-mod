"""
Take one shipped file out of the live install for a bisect, or put it back.

    python devtools/bisect_target.py off <manifest path>     e.g. WillowGame/CookedPCConsole/GD_Doppelganger_UI.upk
    python devtools/bisect_target.py on  <manifest path>
    python devtools/bisect_target.py status

"off" moves the file to devtools/bisect_hold/ AND removes its entry from the LIVE manifest
(sdk_mods/Doppelganger/assets/assets_manifest.json). The entry is the whole point: assets.py rebuilds
any target whose file is missing when the mod imports, so a file simply renamed aside is back before
the game reads it. That silently voided the first "remove Doppelganger_Startup_SF and see" test of
the black-class-mod bug (2026-09-24); the package was judged innocent for a day on that result.

"on" restores the file and re-inserts the entry from the repo's manifest. deploy_dev.py copies the
repo manifest over the live one and so undoes every "off": re-run the toggle after any deploy.
"status" lists what is currently held.
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
sys.path.insert(0, MOD)
from build_release import GAME  # noqa: E402

LIVE_MANIFEST = os.path.join(GAME, "sdk_mods", "Doppelganger", "assets", "assets_manifest.json")
REPO_MANIFEST = os.path.join(MOD, "assets", "assets_manifest.json")
HOLD = os.path.join(HERE, "bisect_hold")


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _save(path, manifest):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, separators=(",", ":"))


def main(mode, rel=None):
    if mode == "status":
        held = sorted(os.listdir(HOLD)) if os.path.isdir(HOLD) else []
        live = {t["path"] for t in _load(LIVE_MANIFEST)["targets"]}
        repo = {t["path"] for t in _load(REPO_MANIFEST)["targets"]}
        print(f"held files: {held or 'none'}")
        print(f"live manifest is missing {len(repo - live)} target(s) the repo has: {sorted(repo - live) or 'none'}")
        return
    live = _load(LIVE_MANIFEST)
    full = os.path.join(GAME, rel.replace("/", os.sep))
    held = os.path.join(HOLD, os.path.basename(rel))
    if mode == "off":
        live["targets"] = [t for t in live["targets"] if t["path"] != rel]
        if os.path.isfile(full):
            os.makedirs(HOLD, exist_ok=True)
            shutil.move(full, held)
    elif mode == "on":
        entry = [t for t in _load(REPO_MANIFEST)["targets"] if t["path"] == rel]
        if not entry:
            raise SystemExit(f"{rel} is not a target in the repo manifest")
        if not any(t["path"] == rel for t in live["targets"]):
            live["targets"] += entry
        if os.path.isfile(held):
            os.makedirs(os.path.dirname(full), exist_ok=True)
            shutil.move(held, full)
    else:
        raise SystemExit(__doc__)
    _save(LIVE_MANIFEST, live)
    print(f"{rel}: {mode}; live manifest has {len(live['targets'])} targets, file present={os.path.isfile(full)}")


if __name__ == "__main__":
    if len(sys.argv) < 2 or (sys.argv[1] != "status" and len(sys.argv) < 3):
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
