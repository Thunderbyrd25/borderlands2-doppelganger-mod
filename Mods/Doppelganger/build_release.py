"""
Assemble the release: the mod's code and the asset deltas, laid out like the Borderlands 2 folder so
installing is "drop everything in" (2026-09-17: no game files ship any more; assets.py builds them on
the player's machine from their own TPS / BL2 files, see delta_make.py).

    python build_release.py [version]

Steps: delta_make.py must have been run for the current live files (assets/assets_manifest.json is
checked against the live install: every target's hash must match, or the deltas are stale). Output:
Mods/release/Doppelganger_<version>/ and Doppelganger_<version>.zip next to it (ignored by git).
"""
import datetime
import hashlib
import json
import os
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
GAME = r"D:\Steam\steamapps\common\Borderlands 2"
RUNTIME = ("__init__.py", "assets.py", "characterslot.py", "classmods.py", "coopnet.py", "customs.py", "diag.py", "digijack.py", "dlcbundle.py",
           "hudslot.py", "playertick.py", "progression.py", "remotejack.py", "rooting.py", "skills.py", "sublibs.py", "upkinflate.py",
           "wwise_bank_tool.py",
           "customs_table.json", "customs_unlocks.json")
# Deployed to the dev install, never released (imported under `except ImportError`): the story lines are work in
# progress (user, 2026-10-02: "for our next version I want the dialogue to not be packaged with the release yet").
DEV_ONLY = ("storylines.py", "netdiag.py", "joindiag.py", "freshprobe.py")
ASSETS = os.path.join(HERE, "assets")
STORY_PROBE = "play_dlc_quince_vo_ep1_pt01_0520_doppelganger"      # one of the story events story_audio.py merges

README = """The Doppelganger (Handsome Jack) for Borderlands 2, version {version}

Jack from Borderlands: The Pre-Sequel as a seventh character in Borderlands 2. Skill trees,
Digi-Jacks, class mods, heads and skins. Heads and skins drop from bosses, missions and
challenges like everyone else's do.

This download contains none of Jack's game content. It is built on your PC, on the first launch,
from your own copy of Borderlands: The Pre-Sequel, so you need TPS installed (Steam, Epic or GOG,
any drive; the Doppelganger pack itself does not have to be owned, its files come with the game).

INSTALL

1. Install the Borderlands 2 PythonSDK mod manager if you don't have it:
   https://bl-sdk.github.io/willow2-mod-db/

2. Open your Borderlands 2 folder (the one with Binaries and WillowGame in it), for example:
   C:\Program Files (x86)\Steam\steamapps\common\Borderlands 2

3. Drop the sdk_mods folder from this download into it.

4. Start the game. The first launch takes about half a minute longer while Jack's files are
   built (the log says what it is doing); the mod finds TPS through Steam / Epic / GOG on its
   own. Enable Doppelganger in the MODS menu if it is not on. The Doppelganger shows up in the
   character list when you start a new game.

   If TPS is not found (the MODS menu entry says so), open the console and type
   doppelsetup path <your TPS folder>   for example   doppelsetup path D:\Games\BorderlandsPreSequel
   then restart the game.

UPDATE

Drop the new sdk_mods folder in over the old one and start the game. Only what changed is rebuilt.
Coming from 0.9.0 / 0.9.1 (the versions that shipped the game files): nothing to do, the files you
have are the same ones; the first launch just checks them.

REMOVE

From the main menu, open the console and type   doppelsetup remove   and close the game. The files
the game has open at that moment are deleted at the next launch, before it loads anything (the
console says how many). Then delete sdk_mods\Doppelganger and DLC\Doppelganger. Or delete by hand:
the built files are the ones listed in sdk_mods/Doppelganger/assets/assets_manifest.json ("path"
entries), plus those two folders.

NOTES

- Needs Borderlands 2 on PC with the PythonSDK, and Borderlands: The Pre-Sequel installed.
- Heads and skins that come from BL2 DLC content (Scarlett, Torgue, Hammerlock, Tina, Digistruct
  Peak, the Headhunter packs) need that DLC.
- Saves made with the Doppelganger need the mod installed. Without it the game shows them as
  unloadable save data. Put the mod back and they load again.
- Co-op works, and everyone in the session needs the mod installed and built (a player without it
  cannot join a game with a Doppelganger in it, and cannot see one).
- Jack speaks the game's language when the Pre-Sequel has his lines in it (French, German,
  Italian, Japanese, Spanish), English otherwise.
- MODS menu settings:
    Digi-Jack appearance        a hologram color and a head (any you have unlocked, or the same as
                                Jack's) for each of the two Digi-Jacks.
    Single-point row            points the middle row of each tree needs, 1 as in TPS or 5 as in
                                BL2. Raising it refunds your points, since a build made under the
                                looser rule sits in rows the stricter one will not open.
    Action skill level          the level Jack gets his first point and Expendable Assets, 3 or 5.
    Pre-Sequel skill point total  stop at 68 points instead of Borderlands 2's 76.
    Unlock all cosmetics        every head and skin, without finding them.
    Inspire language            the language Jack's Inspire lines are spoken in, whatever the rest
                                of the game is set to. Applies on the next launch.
    Integrity explosions        the burst Integrity sets off on an enemy; turn it off to see more.
    Compound Interest drops cash  off by default. When Compound Interest pays out, the enemy drops
                                one money pile per 100% on its counter (210% drops 2).
    Jack's chatter              how often he says any of his own lines, down to off.
    Diagnostic logging          for bug reports, see below.
- With Commander Lilith & the Fight for Sanctuary installed, Jack has a level 30 boost entry like
  the other characters.
- For a bug report: turn on "Diagnostic logging" in the MODS menu, reproduce the problem, and send
  Binaries/Win32/Plugins/unrealsdk.log with the output of `doppelsetup status`.

CREDITS

Handsome Jack's character content belongs to Gearbox Software and stays in your copy of
Borderlands: The Pre-Sequel; this mod only describes how to rebuild it for the Borderlands 2
engine. Thanks to the PythonSDK team.
"""


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def story_in_assets(manifest: dict) -> list:
    """What of the story lines the assets would ship: their subtitle files, and their events in the English voice bank."""
    found = sorted({t["path"].rsplit("/", 1)[-1] for t in manifest["targets"] if "/Ake_Quince_VO_Episode_" in t["path"]})
    pck = os.path.join(GAME, "DLC", "Doppelganger", "Compat", "Audio", "English(US)", "Audio_Banks_doppelganger.pck")
    try:
        sys.path.insert(0, HERE)
        from wwise_bank_tool import Bank, Pck, fnv1_32
        with open(pck, "rb") as fh:
            bank = Bank(Pck(fh.read()).bank(fnv1_32("GD_Doppelganger_Streaming_SF_Voice")))
        if any(t == 4 and oid == fnv1_32(STORY_PROBE) for t, oid, _ in bank.objects):
            found.append("story events in the English voice bank")
    except OSError:
        pass
    return found


def missing_modules() -> list:
    """Modules the shipped code imports (from . import x / from .x import y) that are in neither RUNTIME nor DEV_ONLY.
    A runtime module left out of the zip stops the whole mod loading for every player (coopnet.py, new on 2026-10-06,
    was nearly shipped that way)."""
    import re
    shipped = {f[:-3] for f in RUNTIME + DEV_ONLY if f.endswith(".py")}
    missing = set()
    for f in RUNTIME:
        if not f.endswith(".py"):
            continue
        text = open(os.path.join(HERE, f), encoding="utf-8").read()
        for name in re.findall(r"^\s*from \.(?: import |)(\w+)", text, re.M):
            if name not in shipped and os.path.isfile(os.path.join(HERE, name + ".py")):
                missing.add(f"{name}.py (imported by {f})")
    return sorted(missing)


def shadowed_functions() -> list:
    """A module that defines the same function twice keeps only the last one, silently. skills.py had two _rot_axes
    with different signatures, and every caller of the first failed (2026-10-06: the remote Merger beam steer). Uses
    pyflakes when it is installed."""
    import subprocess
    files = [os.path.join(HERE, f) for f in RUNTIME if f.endswith(".py")]
    try:
        r = subprocess.run([sys.executable, "-m", "pyflakes", *files], capture_output=True, text=True)
    except OSError:
        return []
    if "No module named pyflakes" in r.stderr:
        print("(pyflakes not installed: the duplicate-function check is skipped)")
        return []
    return [l.split(HERE + os.sep)[-1] for l in r.stdout.splitlines() if "redefinition of unused" in l]


def coop_package_check() -> list:
    """Problems that break co-op joins: an inner package with an unstamped GUID, or a name missing from our GuidCache.

    A joining client checks every host package name against the GuidCaches; a name in none of them is looked up as a
    file and the join drops ("Downloading package 'Ake_TulipCopy_Mechromancer' failed"). The 2026-09-29 TulipCopy
    renames and later customs packages shipped in 0.9.10 without either step (found 2026-10-06, two copies on one PC)."""
    import subprocess
    import build_guidcache as gc
    problems = []
    r = subprocess.run([sys.executable, os.path.join(HERE, "upk_stamp_package_guids.py"), "--dry"] + gc.OURS,
                       capture_output=True, text=True)
    last = (r.stdout + r.stderr).strip().splitlines()[-1:] or ["(no output)"]
    if " 0 GUID(s) to stamp" not in last[0]:
        problems.append(f"package GUIDs not stamped ({last[0]}): python upk_stamp_package_guids.py <files>")
    stock = set()
    for c in gc.STOCK_CACHES:
        if os.path.isfile(c):
            stock |= set(gc.cache_entries(c))
    ours = set(gc.cache_entries(os.path.join(gc.TULIP, gc.OUT_NAME + ".upk")))
    stock |= set(gc.stock_files())                   # stock files are found by file, as the cache builder skips them
    missing = sorted({n for f in gc.OURS for n in gc.package_guids(f)} - stock - ours)
    if missing:
        problems.append(f"{len(missing)} package name(s) missing from {gc.OUT_NAME} ({', '.join(missing[:5])}): "
                        f"python build_guidcache.py")
    # one NetIndex per object across our files (a skin's definition is in its CD file and in Doppelganger_Customs)
    r = subprocess.run([sys.executable, os.path.join(HERE, "upk_netindex_sync.py"), "--dry"], capture_output=True, text=True)
    last = (r.stdout + r.stderr).strip().splitlines()[-1:] or ["(no output)"]
    if " 0 NetIndex value(s) to fix" not in last[0] or "no generation entry" in r.stdout:
        problems.append(f"NetIndex values out of step ({last[0][:120]}): python upk_netindex_sync.py")
    return problems


def main(version):
    out = os.path.join(os.path.dirname(HERE), "release", f"Doppelganger_{version}")
    if os.path.exists(out):
        shutil.rmtree(out)
    manifest_path = os.path.join(ASSETS, "assets_manifest.json")
    if not os.path.isfile(manifest_path):
        raise SystemExit("run delta_make.py first (no assets/assets_manifest.json)")
    m = json.load(open(manifest_path, encoding="utf-8"))
    # the deltas describe the live files, or they describe nothing
    stale = []
    for t in m["targets"]:
        live = os.path.join(GAME, *t["path"].split("/"))
        if not os.path.isfile(live) or os.path.getsize(live) != t["size"] or sha1(live) != t["sha1"]:
            stale.append(t["path"])
    if stale:
        raise SystemExit(f"assets are stale for {len(stale)} live file(s) (run delta_make.py): {stale[:5]}")
    story = story_in_assets(m)
    if story and "--with-story" not in sys.argv:
        raise SystemExit("the assets carry the story lines (" + "; ".join(story) + "), which are not released yet. With the game "
                         "closed: python story_audio.py --remove, python delta_make.py, python deploy_dev.py, then build again. "
                         "Afterwards python story_audio.py --deploy + delta_make.py + deploy_dev.py bring them back for development.")
    shadowed = shadowed_functions()
    if shadowed:
        raise SystemExit("a module defines the same name twice (the first is silently lost): " + "; ".join(shadowed))
    unlisted = missing_modules()
    if unlisted:
        raise SystemExit("modules imported by the mod but not shipped (add them to RUNTIME): " + ", ".join(unlisted))
    coop = coop_package_check()
    if coop and "--skip-coop-check" not in sys.argv:
        raise SystemExit("co-op joins would fail: " + "; ".join(coop) + " (then delta_make.py, deploy_dev.py)")
    files = []      # (relative path, source)
    for f in RUNTIME:
        files.append((f"sdk_mods/Doppelganger/{f}", os.path.join(HERE, f)))
    for f in sorted(os.listdir(ASSETS)):
        if f in ("built_state.json", "tps_path.txt"):
            continue                                   # per-machine state
        files.append((f"sdk_mods/Doppelganger/assets/{f}", os.path.join(ASSETS, f)))
    missing = [s for _, s in files if not os.path.isfile(s)]
    if missing:
        raise SystemExit("missing: " + ", ".join(missing))
    total = 0
    manifest = []
    for rel, src in files:
        dst = os.path.join(out, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        size = os.path.getsize(dst)
        total += size
        manifest.append(f"new {size:>12}  {sha1(dst)}  {rel.replace('/', chr(92))}")
    open(os.path.join(out, "DOPPELGANGER-README.txt"), "w", newline=chr(13) + chr(10)).write(README.format(version=version))
    built = chr(10).join(f"built {t['size']:>11}  {t['sha1']}  {t['path'].replace('/', chr(92))}" for t in m["targets"])
    open(os.path.join(out, "MANIFEST.txt"), "w", newline=chr(13) + chr(10)).write(
        f"# Doppelganger {version}. Columns: kind, bytes, sha1, path relative to the Borderlands 2 folder{chr(10)}"
        f"# {len(manifest)} files in this download, {total} bytes; the 'built' files are made on your PC by the mod{chr(10)}" + chr(10).join(manifest) + chr(10) + built + chr(10))
    zpath = out + ".zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root, _dirs, names in os.walk(out):
            for n in names:
                full = os.path.join(root, n)
                z.write(full, os.path.relpath(full, out))
    print(f"{len(manifest)} files, {total / 1e6:.1f} MB -> {out}{chr(10)}zip: {zpath} ({os.path.getsize(zpath) / 1e6:.1f} MB); {len(m['targets'])} game files built on the player's PC")


LEFTOVERS = ("Binaries/Win32/Plugins/doppel_crumbs.log", "Binaries/Win32/Plugins/beamdump_bl2.log",
             "DLC/Tulip/Compat/Content/GD_Doppelganger_Streaming.upk",         # 0.9.0's name for the streaming file
             "DLC/Tulip/Compat/Config/WillowDlc.ini.backup_before_doppelganger", "DLC/Tulip/Compat/Content/AAIcon-HandsomeJackAA.swf",
             "sdk_mods/settings/Doppelganger.json")


def uninstall(manifest):
    """Take the mod out of the live install: every path in a release MANIFEST.txt, the mod folder,
    the settings file, the whole DLC/Doppelganger folder and known dev leftovers. Steam's file
    verification never removes added files, so this is how a fresh-install test starts."""
    paths = []
    for line in open(manifest):
        if line.startswith("#") or not line.strip():
            continue
        paths.append(line.split(None, 3)[3].strip().replace("\\", "/"))
    paths += list(LEFTOVERS)
    gone = 0
    for rel in paths:
        full = os.path.join(GAME, *rel.split("/"))
        if os.path.isfile(full):
            os.remove(full)
            gone += 1
    for folder in ("sdk_mods/Doppelganger", "sdk_mods/DoppelgangerImport", "DLC/Doppelganger"):
        full = os.path.join(GAME, *folder.split("/"))
        if os.path.isdir(full):
            shutil.rmtree(full)
            gone += 1
    print(f"removed {gone} files/folders from {GAME}")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--uninstall":
        uninstall(sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(HERE), "release", "Doppelganger_0.9.0", "MANIFEST.txt"))
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else datetime.date.today().isoformat())
