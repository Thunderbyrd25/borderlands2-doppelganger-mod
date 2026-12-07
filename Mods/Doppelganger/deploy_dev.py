"""
Copy the mod into the live install: the runtime modules, the data files and the whole assets folder.

    python deploy_dev.py            copy, then report what the game will rebuild on the next launch
    python deploy_dev.py --check    report only

The assets folder is the part that is easy to forget, and forgetting it is worse than doing nothing:
the game compares each built file against the manifest it has, so a stale manifest makes it rebuild
the file it already has back to the old bytes. That is how a hand-patched streaming file was silently
reverted on the next launch (2026-09-22).
"""
import filecmp
import hashlib
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from build_release import DEV_ONLY, RUNTIME  # noqa: E402
import sys as _sys
_sys.path.insert(0, r"C:\Users\Isaac\Documents\bl2-mo2")
import bl2_layout  # noqa: E402  our mods install through Mod Organizer 2 (2026-10-08)
GAME = bl2_layout.mod_root("Doppelganger")   # the install: the mod's MO2 folder, laid out like the game root

LIVE_MOD = os.path.join(GAME, "sdk_mods", "Doppelganger")
# the mod profile tool (Documents/bl2-mod-profiles) parks a mod a profile turns off as sdk_mods/.Doppelganger,
# which the SDK skips: deploy into the parked folder then, so it stays whole (a partial live folder would load)
if not os.path.isdir(LIVE_MOD) and os.path.isdir(os.path.join(GAME, "sdk_mods", ".Doppelganger")):
    LIVE_MOD = os.path.join(GAME, "sdk_mods", ".Doppelganger")


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_hook_decorators(paths):
    """Every name in a module's ALL_HOOKS / HOOKS tuple must be a def with a decorator directly on
    it. A helper inserted between "@hook(...)" and "def _on_tick" moved the decorator onto the helper;
    the mod then failed to import ("'function' object has no attribute '__wrapped__'") and every save
    read "Unloadable Save Data" (2026-09-25). compile() cannot see that; this does."""
    import ast
    bad = []
    for path in paths:
        try:
            tree = ast.parse(open(path, encoding="utf-8").read())
        except SyntaxError as e:
            bad.append(f"{os.path.basename(path)}: {e}")
            continue
        decorated = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.decorator_list}
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in ("ALL_HOOKS", "HOOKS") for t in node.targets):
                for el in getattr(node.value, "elts", []):
                    if isinstance(el, ast.Name) and el.id not in decorated:
                        bad.append(f"{os.path.basename(path)}: {el.id} is listed as a hook but has no decorator on its def")
    return bad


def check_runtime_imports() -> list:
    """Every sibling module a runtime file imports must be in RUNTIME, or deploy and release leave
    it behind and the mod fails to import (hudslot.py, 2026-09-25: the new import deployed, the
    module did not)."""
    import ast
    bad = []
    for name in RUNTIME:
        if not name.endswith(".py"):
            continue
        tree = ast.parse(open(os.path.join(HERE, name), encoding="utf-8").read())
        optional = set()          # imports under `except ImportError` (dev-only netdiag) or inside a
        for t in ast.walk(tree):  # function (runs on demand; cannot stop the mod from importing)
            if isinstance(t, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for n2 in ast.walk(t):
                    optional.add(id(n2))
            if isinstance(t, ast.Try) and any(
                    h.type is not None and "ImportError" in ast.dump(h.type) for h in t.handlers):
                for inner in t.body:
                    for n2 in ast.walk(inner):
                        optional.add(id(n2))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 1 and id(node) not in optional:
                mods = [node.module] if node.module else [a.name for a in node.names]
                for m in mods:
                    if os.path.isfile(os.path.join(HERE, m + ".py")) and m + ".py" not in RUNTIME:
                        bad.append(f"{name} imports {m}, which is not in build_release.RUNTIME")
    return bad


def main(check=False):
    if not os.path.isdir(LIVE_MOD):
        raise SystemExit(f"{LIVE_MOD} is not there; nothing to deploy to")
    problems = check_hook_decorators([os.path.join(HERE, n) for n in RUNTIME if n.endswith(".py")])
    problems += check_runtime_imports()
    if problems:
        raise SystemExit("not deployed:" + chr(10) + "  " + (chr(10) + "  ").join(problems))
    copied = []
    for name in RUNTIME + DEV_ONLY:         # dev-only modules too: a release leaves them out (build_release.DEV_ONLY)
        src, dst = os.path.join(HERE, name), os.path.join(LIVE_MOD, name)
        if os.path.isfile(dst) and filecmp.cmp(src, dst, shallow=False):
            continue
        copied.append(name)
        if not check:
            shutil.copyfile(src, dst)
    src_assets, dst_assets = os.path.join(HERE, "assets"), os.path.join(LIVE_MOD, "assets")
    os.makedirs(dst_assets, exist_ok=True)
    keep = set()
    for name in sorted(os.listdir(src_assets)):
        if not (name.endswith(".delta") or name == "assets_manifest.json" or name.startswith("DLC__")):
            continue
        keep.add(name)
        src, dst = os.path.join(src_assets, name), os.path.join(dst_assets, name)
        if os.path.isfile(dst) and filecmp.cmp(src, dst, shallow=False):
            continue
        copied.append("assets/" + name)
        if not check:
            shutil.copyfile(src, dst)
    for name in sorted(os.listdir(dst_assets)):       # deltas of files the release no longer ships
        if name.endswith(".delta") and name not in keep:
            copied.append("assets/" + name + " (removed)")
            if not check:
                os.remove(os.path.join(dst_assets, name))
    print(f"{len(copied)} file(s) {'would be ' if check else ''}copied" + (": " + ", ".join(copied[:8]) + ("..." if len(copied) > 8 else "") if copied else ""))

    manifest = json.load(open(os.path.join(src_assets, "assets_manifest.json")))
    try:            # files the Inspire-language setting deliberately rewrote are not stale
        overrides = json.load(open(os.path.join(dst_assets, "inspire_overrides.json")))
        overrides = overrides.get("files", overrides)      # the record grew a "want" beside them
    except (OSError, ValueError):
        overrides = {}
    stale = []
    for e in manifest["targets"]:
        p = os.path.join(GAME, *e["path"].split("/"))
        if not os.path.isfile(p):
            stale.append((e["path"], "missing"))
        elif os.path.getsize(p) != e["size"] or sha1(p) != e["sha1"]:
            over = overrides.get(e["path"])
            if not (over and over.get("sha1") == sha1(p)):
                stale.append((e["path"], "differs"))
    if stale:
        print(f"the game will rebuild {len(stale)} file(s) on the next launch:")
        for path, why in stale[:10]:
            print(f"   {why:8} {path}")
    else:
        print("every built file in the install matches the manifest; nothing to rebuild")
    return 0


if __name__ == "__main__":
    sys.exit(main("--check" in sys.argv))
