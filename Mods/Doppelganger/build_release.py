"""
Assemble the release: a folder (and zip) laid out like the Borderlands 2 folder, so installing is
"drop everything in", the same shape as the Athena release (2026-09-17).

    python build_release.py [version]

Sources: the game files come from the live install (the state that was played and verified), the
mod's Python and JSON from this folder. Nothing of the stock game is replaced; every file is an
addition, and MANIFEST.txt lists each with its size and sha1 so a player can remove them by hand.
Output: Mods/release/Doppelganger_<version>/ and Doppelganger_<version>.zip next to it (ignored by git).
"""
import datetime
import hashlib
import os
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
GAME = r"D:\Steam\steamapps\common\Borderlands 2"
BACKUPS = os.path.join(os.path.dirname(HERE), "upk backups")
LIVE_STREAMING_BACKUP = os.path.join(BACKUPS, "DLC_Tulip_Content", "GD_Doppelganger_Streaming_digijack_v84.upk")
RUNTIME = ("__init__.py", "characterslot.py", "classmods.py", "customs.py", "digijack.py", "dlcbundle.py",
           "jackbanks.py", "perf.py", "playertick.py", "rooting.py", "skills.py", "wwise_bank_tool.py",
           "customs_table.json", "customs_unlocks.json")
DLC_FILES = ("Compat/contver.bin", "Compat/Config/WillowDlc.ini", "Compat/Localization/INT/WillowGame.int",
             "Compat/Textures/CharTextures_doppelganger.tfc",
             "Compat/Audio/Audio_Banks_doppelganger.pck", "Compat/Audio/Audio_Streaming_doppelganger.pck",
             "Compat/Audio/English(US)/Audio_Banks_doppelganger.pck", "Compat/Audio/English(US)/Audio_Streaming_doppelganger.pck")
TULIP_CONTENT = "DLC/Tulip/Compat/Content"
COOKED_FILES = ("GD_Doppelganger_UI.upk",)

README = """The Doppelganger (Handsome Jack) for Borderlands 2, version {version}

Jack from Borderlands: The Pre-Sequel as a seventh character in Borderlands 2. Skill trees,
Digi-Jacks, class mods, heads and skins. Heads and skins drop from bosses, missions and
challenges like everyone else's do.

INSTALL

1. Install the Borderlands 2 PythonSDK mod manager if you don't have it:
   https://bl-sdk.github.io/willow2-mod-db/

2. Open your Borderlands 2 folder (the one with Binaries and WillowGame in it), for example:
   C:\Program Files (x86)\Steam\steamapps\common\Borderlands 2

3. Drop everything from this folder (DLC, WillowGame, sdk_mods) into it. No game files get
   replaced, everything in here is new.

4. Start the game, enable Doppelganger in the MODS menu, then restart the game. The
   Doppelganger shows up in the character list when you start a new game.

To update, drop the new version in the same way and overwrite.

NOTES

- Needs Borderlands 2 on PC with the PythonSDK. The Mechromancer DLC folder (DLC\Tulip) has to
  exist, which it does on any current Steam install.
- Heads and skins that come from DLC content (Scarlett, Torgue, Hammerlock, Tina, Digistruct
  Peak, the Headhunter packs) need that DLC.
- Single player only. Co-op is untested.
- Saves made with the Doppelganger need the mod installed. Without it the game shows them as
  unloadable save data. Put the mod back and they load again.

REMOVE

Delete the files listed in MANIFEST.txt (paths are relative to the Borderlands 2 folder) and the
sdk_mods\Doppelganger folder. Nothing else was changed.

CREDITS

Handsome Jack's character content belongs to Gearbox Software and comes from Borderlands: The
Pre-Sequel. This mod rebuilds it for the Borderlands 2 engine. Thanks to the PythonSDK team.
"""


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(version):
    out = os.path.join(os.path.dirname(HERE), "release", f"Doppelganger_{version}")
    if os.path.exists(out):
        shutil.rmtree(out)
    files = []      # (relative path, source)
    for f in DLC_FILES:
        files.append((f"DLC/Doppelganger/{f}", os.path.join(GAME, "DLC", "Doppelganger", *f.split("/"))))
    tulip = os.path.join(GAME, *TULIP_CONTENT.split("/"))
    for f in sorted(os.listdir(tulip)):
        if f.startswith(("CD_Doppelganger_", "Doppelganger_", "GD_Doppelganger_")) and f.endswith(".upk"):
            files.append((f"{TULIP_CONTENT}/{f}", os.path.join(tulip, f)))
    for f in COOKED_FILES:
        files.append((f"WillowGame/CookedPCConsole/{f}", os.path.join(GAME, "WillowGame", "CookedPCConsole", f)))
    for f in RUNTIME:
        files.append((f"sdk_mods/Doppelganger/{f}", os.path.join(HERE, f)))
    # sanity: the live streaming package is the backed-up build we mean to ship
    live = os.path.join(tulip, "GD_Doppelganger_Streaming.upk")
    if os.path.getsize(live) != os.path.getsize(LIVE_STREAMING_BACKUP) or sha1(live) != sha1(LIVE_STREAMING_BACKUP):
        raise SystemExit(f"live GD_Doppelganger_Streaming.upk is not {os.path.basename(LIVE_STREAMING_BACKUP)}")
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
    # the DLC folder's empty Content directory, kept by a placeholder so the zip carries it
    keep = os.path.join(out, "DLC", "Doppelganger", "Compat", "Content", "README.txt")
    os.makedirs(os.path.dirname(keep), exist_ok=True)
    open(keep, "w").write("This folder is part of the Doppelganger DLC layout; the game packages live in DLC\\Tulip\\Compat\\Content.\n")
    for extra in (keep,):
        rel = os.path.relpath(extra, out)
        manifest.append(f"new {os.path.getsize(extra):>12}  {sha1(extra)}  {rel}")
    open(os.path.join(out, "DOPPELGANGER-README.txt"), "w", newline="\r\n").write(README.format(version=version))
    open(os.path.join(out, "MANIFEST.txt"), "w", newline="\r\n").write(
        f"# Doppelganger {version}. Columns: kind, bytes, sha1, path relative to the Borderlands 2 folder\n# {len(manifest)} files, {total} bytes\n" + "\n".join(manifest) + "\n")
    zpath = out + ".zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root, _dirs, names in os.walk(out):
            for n in names:
                full = os.path.join(root, n)
                z.write(full, os.path.relpath(full, out))
    print(f"{len(manifest)} files, {total / 1e6:.1f} MB -> {out}\nzip: {zpath} ({os.path.getsize(zpath) / 1e6:.1f} MB)")


LEFTOVERS = ("Binaries/Win32/Plugins/doppel_crumbs.log", "Binaries/Win32/Plugins/beamdump_bl2.log",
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
