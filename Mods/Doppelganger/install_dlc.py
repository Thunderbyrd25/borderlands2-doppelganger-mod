"""
Move the mod's game-side files out of DLC/Tulip and WillowGame/CookedPCConsole
into their own DLC/Doppelganger/Compat folder, and put Tulip back to vanilla.

    python install_dlc.py install     build DLC/Doppelganger/Compat, restore Tulip
    python install_dlc.py rollback    put everything back the way it was
    python install_dlc.py status      what is where

Layout produced (registered at runtime by dlcbundle.py). Nothing of Tulip's is
modified; every file below is an addition:
    DLC/Tulip/Compat/Content/            GD_Doppelganger_Streaming_SF.upk, Doppelganger_Startup_SF.upk,
                                         CD_Doppelganger_Head/Skin_Default_SF.upk
       ; must resolve by name (head/skin at "Loading default character", the
        startup clone) from the first moment, and the engine's package file cache
        only covers CookedPCConsole plus DLC folders installed at startup; ours is
        installed too late. Loaded from CookedPCConsole they raced the engine's own
        startup linking (intermittent "MainGameRefs_SF mislinked" crash).
    WillowGame/CookedPCConsole/          GD_Doppelganger_UI.upk
    DLC/Doppelganger/Compat/
        contver.bin                      FString name + engine version + cooked GUID (from Tulip's)
        Config/WillowDlc.ini             our PackageId, licensed/installed
        Content/                         empty (a bundle listing resident packages relinks them -> crash)
        Textures/CharTextures_doppelganger.tfc
        Audio/Audio_Banks_doppelganger.pck            Init + GD_Doppelganger_Streaming_SF_SFX
        Audio/Audio_Streaming_doppelganger.pck        the one streamed SFX wem
        Audio/English(US)/Audio_Banks_doppelganger.pck      GD_Doppelganger_Streaming_SF_Voice
        Audio/English(US)/Audio_Streaming_doppelganger.pck  Jack's 594 voice wems
Only English(US) voice is shipped; other languages get no Jack voice bank.
The engine loads a package's banks when it loads the package as pawn data (at the
character load, after our bundle is installed), not when the SDK loads it at import;
dlcbundle.py keeps AkEvent.RequiredBank pointed at them as a safety net.
"""
import os
import shutil
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wwise_bank_tool import Bank, Pck  # noqa: E402
from build_jack_audio import (BUS_REMAP_SFX, BUS_REMAP_VOICE, INIT_BANK, QUINCE, QUINCE_SFX, QUINCE_VOICE, LANG_SFX, LANG_EN,  # noqa: E402
                              OUR_FILE, VANILLA, TPS_MAIN_BANKS, TPS_STARTUP_SFX, TPS_MAIN_SFX_KEEP, load)
from wwise_bank_tool import fnv1_32  # noqa: E402

GAME = r"D:\Steam\steamapps\common\Borderlands 2"
TULIP = os.path.join(GAME, "DLC", "Tulip", "Compat")
COOKED = os.path.join(GAME, "WillowGame", "CookedPCConsole")
OURS = os.path.join(GAME, "DLC", "Doppelganger", "Compat")
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
BACKUPS = os.path.join(REPO, "Mods", "upk backups")
MERGED_TULIP_AUDIO = os.path.join(BACKUPS, "DLC_Tulip_Audio")     # the interim build that lived in Tulip's folder
CUSTOMS = os.path.join(BACKUPS, "customs")                         # build_customs.py: Doppelganger_Customs.upk + CD_Doppelganger_*_SF.upk
TPS_CHAR_TFC = r"D:\Steam\steamapps\common\BorderlandsPreSequel\DLC\Quince\Compat\Textures\CharTextures_quince.tfc"

DLC_NAME = "doppelganger"
PACKAGE_ID = 26            # BL2 ships 1..20; another community port uses 25
# Bank names: a package's banks are <file>_SFX / <file>_Voice, so Jack's are named
# after the streaming file (more names here would ship extra copies of the banks).
BANK_NAMES = (OUR_FILE,)
STALE = ["GD_Doppelganger_Audio_SF.upk",     # the retired empty audio carrier (its bank objects never appeared)
         "GD_Doppelganger_Streaming.upk"]     # the streaming file before its _SF suffix (2026-09-17); two files of one package would be ambiguous

# Where each package lives. The streaming file / startup clone / head / skin go
# back to DLC/Tulip/Compat/Content (added files; nothing of Tulip's is touched):
# loaded from WillowGame/CookedPCConsole they raced the engine's own startup
# linking and crashed it intermittently ("MainGameRefs_SF mislinked", 3 of 10
# launches), while the Tulip folder has been stable for weeks. The UI package
# stays in CookedPCConsole.
PACKAGE_DEST = {
    "GD_Doppelganger_Streaming_SF.upk": os.path.join(TULIP, "Content"),
    "Doppelganger_Startup_SF.upk": os.path.join(TULIP, "Content"),
    "CD_Doppelganger_Head_Default_SF.upk": os.path.join(TULIP, "Content"),
    "CD_Doppelganger_Skin_Default_SF.upk": os.path.join(TULIP, "Content"),
    "GuidCache_doppelganger.upk": os.path.join(TULIP, "Content"),      # build_guidcache.py: inner-package GUIDs for joining clients
    "GD_Doppelganger_UI.upk": COOKED,
}
PACKAGES = list(PACKAGE_DEST)
PACKAGE_SOURCES = [os.path.join(TULIP, "Content"), os.path.join(OURS, "Content"), COOKED]
# (source dir, file, destination subdir under Compat); the DLC-system files
MOVES = [
    (COOKED, "CharTextures_doppelganger.tfc", "Textures"),
]
# unreferenced leftover in Tulip's folder (the AA icon lives inside GD_Doppelganger_UI)
STRAYS = [(os.path.join(TULIP, "Content"), "AAIcon-HandsomeJackAA.swf")]
TULIP_AUDIO = ["Audio_Banks_tulip.pck", "Audio_Streaming_tulip.pck", os.path.join("English(US)", "Audio_Banks_tulip.pck"), os.path.join("English(US)", "Audio_Streaming_tulip.pck")]

USER_INI = os.path.join(os.path.expanduser("~"), "Documents", "My Games", "Borderlands 2", "WillowGame", "Config", "WillowEngine.ini")
SEARCH_PATH_LINE = r"Paths=..\..\DLC\Doppelganger\Compat\Content"

INI = f"""[DlcInstalledContent]
+PackageId={PACKAGE_ID}
.LicSet=1
"""


def contver(name: str) -> bytes:
    """Tulip's contver.bin is FString(name) + u32 EngineVersion + Guid; ours keeps the game's stamps under our name."""
    src = open(os.path.join(TULIP, "contver.bin"), "rb").read()
    n = struct.unpack_from("<i", src, 0)[0]
    tail = src[4 + n:]                     # engine version + cooked GUID (20 bytes)
    assert len(tail) == 20, f"unexpected contver.bin layout ({len(src)} bytes)"
    s = name.encode("latin1") + b"\x00"
    return struct.pack("<i", len(s)) + s + tail


def build_audio(out_dir: str) -> None:
    quince_sfx = load(os.path.join(QUINCE, "Audio_Banks_quince.pck"))
    quince_voice = load(os.path.join(QUINCE, "English(US)", "Audio_Banks_quince.pck"))
    quince_stream_sfx = load(os.path.join(QUINCE, "Audio_Streaming_quince.pck"))
    quince_stream_en = load(os.path.join(QUINCE, "English(US)", "Audio_Streaming_quince.pck"))
    tulip_sfx = load(os.path.join(VANILLA, "Audio_Banks_tulip.pck"))
    tulip_voice = load(os.path.join(VANILLA, "English(US)", "Audio_Banks_tulip.pck"))
    tulip_stream_sfx = load(os.path.join(VANILLA, "Audio_Streaming_tulip.pck"))
    tulip_stream_en = load(os.path.join(VANILLA, "English(US)", "Audio_Streaming_tulip.pck"))

    tps_startup = Bank(load(TPS_MAIN_BANKS).bank(TPS_STARTUP_SFX))
    bl2_init_ids = {oid for _, oid, _ in Bank(tulip_sfx.bank(INIT_BANK)).objects}
    tps_init_ids = {oid for _, oid, _ in Bank(quince_sfx.bank(INIT_BANK)).objects}
    sfx_banks, voice_banks = [], []
    for base in BANK_NAMES:
        sfx = Bank(quince_sfx.bank(QUINCE_SFX))
        sfx.remap_u32(BUS_REMAP_SFX, expect={k: 1 for k in BUS_REMAP_SFX})
        # main-game TPS events the Quince package only imports (Merger's laser loop)
        stats = sfx.merge_subtree(tps_startup, [fnv1_32(n) for n in TPS_MAIN_SFX_KEEP])
        dangling = (sfx.referenced_ids() & tps_init_ids) - bl2_init_ids
        assert not dangling, f"TPS-only Init refs after the Startup_SFX merge: {sorted(dangling)}"
        print(f"  + TPS Startup_SFX {TPS_MAIN_SFX_KEEP}: +{stats['objects']} objects, +{stats['media']} media")
        sfx.rename(base + "_SFX")
        voice = Bank(quince_voice.bank(QUINCE_VOICE))
        voice.remap_u32(BUS_REMAP_VOICE, expect={k: 1 for k in BUS_REMAP_VOICE})
        voice.rename(base + "_Voice")
        assert not sfx.validate() and not voice.validate()
        sfx_banks.append(sfx)
        voice_banks.append(voice)
    sfx, voice = sfx_banks[0], voice_banks[0]         # the streamed media is the same for every copy

    def pck_like(template: Pck) -> Pck:
        p = Pck()
        p.version = template.version
        p.langmap_raw = template.langmap_raw
        p.langs = dict(template.langs)
        return p

    banks_sfx = pck_like(tulip_sfx)
    banks_sfx.set_bank(INIT_BANK, LANG_SFX, tulip_sfx.bank(INIT_BANK))      # BL2's Init bank, like every DLC pck carries
    for b in sfx_banks:
        banks_sfx.set_bank(b.bank_id, LANG_SFX, b.to_bytes())
    banks_en = pck_like(tulip_voice)
    for b in voice_banks:
        banks_en.set_bank(b.bank_id, LANG_EN, b.to_bytes())

    wems = {e[0]: e for e in quince_stream_sfx.sounds}
    wems.update({e[0]: e for e in quince_stream_en.sounds})
    stream_sfx = pck_like(tulip_stream_sfx)
    stream_en = pck_like(tulip_stream_en)
    for bank, pck in ((sfx, stream_sfx), (voice, stream_en)):
        missing = []
        for fid in sorted(bank.streamed_file_ids()):
            if fid in wems:
                _, lang, blob = wems[fid]
                pck.add_sound(fid, lang, blob)
            else:
                missing.append(fid)
        assert not missing, f"wems not found in the Quince streaming pcks: {missing[:5]}"

    outputs = {
        os.path.join(out_dir, "Audio_Banks_doppelganger.pck"): banks_sfx,
        os.path.join(out_dir, "Audio_Streaming_doppelganger.pck"): stream_sfx,
        os.path.join(out_dir, "English(US)", "Audio_Banks_doppelganger.pck"): banks_en,
        os.path.join(out_dir, "English(US)", "Audio_Streaming_doppelganger.pck"): stream_en,
    }
    for path, pck in outputs.items():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = pck.to_bytes()
        check = Pck(data)
        assert all(not Bank(blob).validate() for _, _, blob in check.banks)
        open(path, "wb").write(data)
        print(f"  {os.path.relpath(path, out_dir):45} {len(data) / 1e6:6.2f} MB  banks {[b[0] for b in check.banks]} streamed {len(check.sounds)}")


def paths(remove: bool = False) -> None:
    """
    Put our Content folder on the engine's package search path ([Core.System]
    Paths in the user's WillowEngine.ini). The engine builds its package file
    cache from these at startup, so our packages resolve BY NAME from the first
    moment; like Tulip's did, whose folder is registered by the DLC system
    before mods load. Without it every load has to go by full path, and the
    startup package (a copy of Tulip_Startup_SF) loaded by path during the
    engine's own startup collides with the real one ("... mislinked!" crash).
    """
    if not os.path.exists(USER_INI):
        print("  user WillowEngine.ini not found:", USER_INI)
        return
    lines = open(USER_INI, encoding="utf-8", errors="replace").read().splitlines()
    present = any(l.strip() == SEARCH_PATH_LINE for l in lines)
    if remove:
        if present:
            lines = [l for l in lines if l.strip() != SEARCH_PATH_LINE]
            open(USER_INI, "w", encoding="utf-8", newline="").write(os.linesep.join(lines) + os.linesep)
            print("  search path line removed from WillowEngine.ini")
        return
    if present:
        print("  search path already in WillowEngine.ini")
        return
    # after the last Paths= line of the [Core.System] section
    start = next(i for i, l in enumerate(lines) if l.strip() == "[Core.System]")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("[")), len(lines))
    last = max(i for i in range(start, end) if lines[i].startswith("Paths="))
    lines.insert(last + 1, SEARCH_PATH_LINE)
    open(USER_INI, "w", encoding="utf-8", newline="").write(os.linesep.join(lines) + os.linesep)
    print(f"  added '{SEARCH_PATH_LINE}' to [Core.System] in WillowEngine.ini")


def audio() -> None:
    """Rebuild just the audio packages in the DLC folder."""
    build_audio(os.path.join(OURS, "Audio"))


def remove_stale() -> None:
    for f in STALE:
        for d in PACKAGE_SOURCES:
            path = os.path.join(d, f)
            if os.path.exists(path):
                os.remove(path)
                print(f"  removed retired {os.path.relpath(path, GAME)}")


def status() -> None:
    for f in PACKAGES:
        where = [os.path.relpath(d, GAME) for d in PACKAGE_SOURCES if os.path.exists(os.path.join(d, f))]
        print(f"  {f:40} in: {where or 'NOWHERE'}   (wanted: {os.path.relpath(PACKAGE_DEST[f], GAME)})")
    for f in STALE:
        where = [os.path.relpath(d, GAME) for d in PACKAGE_SOURCES if os.path.exists(os.path.join(d, f))]
        if where:
            print(f"  {f:40} STALE, still in: {where}")
    for src, f, sub in MOVES:
        here = os.path.exists(os.path.join(src, f))
        there = os.path.exists(os.path.join(OURS, sub, f))
        print(f"  {f:40} old location: {'yes' if here else 'no ':3}   DLC/Doppelganger: {'yes' if there else 'no'}")
    for f in ("contver.bin", os.path.join("Config", "WillowDlc.ini"), os.path.join("Audio", "Audio_Banks_doppelganger.pck"), os.path.join("Audio", "English(US)", "Audio_Streaming_doppelganger.pck")):
        print(f"  {f:40} DLC/Doppelganger: {'yes' if os.path.exists(os.path.join(OURS, f)) else 'no'}")
    for f in TULIP_AUDIO:
        live = os.path.join(TULIP, "Audio", f)
        vanilla = os.path.join(VANILLA, f)
        same = os.path.exists(live) and os.path.exists(vanilla) and os.path.getsize(live) == os.path.getsize(vanilla)
        print(f"  Tulip {f:38} {'vanilla' if same else 'MODIFIED'}")


LOCALIZATION = {          # our DLC's localization overlay, the way Krieg's Lilac ships WillowGame.int
    "WillowGame.int": (
        "[WillowGame.Default__CustomizationUsage_ExtraPlayerC CustomizationUsage_ExtraPlayerC]",
        "CustomizationUsageName=Doppelganger",
        "",
        "[CustomizationUsage_ExtraPlayerC]",
        "CustomizationUsageName=Doppelganger",
        "",
    ),
}


def install_localization() -> None:
    """DLC/Doppelganger/Compat/Localization/INT/*.int (UTF-16 LE with BOM, CRLF, like the game's):
    the usage class's display name, which the customization item card reads ("Universal Head
    Customization" without it, 2026-09-16)."""
    d = os.path.join(OURS, "Localization", "INT")
    os.makedirs(d, exist_ok=True)
    for name, lines in LOCALIZATION.items():
        with open(os.path.join(d, name), "wb") as fh:
            fh.write((chr(13) + chr(10)).join(lines).encode("utf-16"))       # codecs write the BOM first
    print(f"localization: {len(LOCALIZATION)} file(s) -> {os.path.relpath(d, GAME)}")


def install_customs() -> None:
    """Jack's heads/skins (2026-09-16): the definitions package and every CD_Doppelganger_*_SF file
    into Tulip's Content folder (resolved by name like the default head/skin), and TPS's
    CharTextures_quince.tfc as our CharTextures_doppelganger.tfc (their textures keep their offsets
    into it)."""
    print("customizations:")
    if not os.path.isdir(CUSTOMS):
        print("  WARNING: no customs build (python build_customs.py heads/skins/defs)")
        return
    n = 0
    for f in sorted(os.listdir(CUSTOMS)):
        if f.endswith(".upk"):
            shutil.copyfile(os.path.join(CUSTOMS, f), os.path.join(TULIP, "Content", f))
            n += 1
    print(f"  {n} package(s) -> DLC/Tulip/Compat/Content")
    dst = os.path.join(OURS, "Textures", "CharTextures_doppelganger.tfc")
    if os.path.isfile(TPS_CHAR_TFC):
        if not os.path.isfile(dst) or os.path.getsize(dst) != os.path.getsize(TPS_CHAR_TFC):
            shutil.copyfile(TPS_CHAR_TFC, dst)
            print("  CharTextures_doppelganger.tfc <- TPS CharTextures_quince.tfc")
        else:
            print("  CharTextures_doppelganger.tfc already TPS's cache")
    else:
        print(f"  WARNING: {TPS_CHAR_TFC} not found; head/skin textures will stay at their 64 px in-package mips")


def install() -> None:
    for sub in ("Content", "Textures", "Config", "Audio", os.path.join("Audio", "English(US)")):
        os.makedirs(os.path.join(OURS, sub), exist_ok=True)
    print("packages:")
    for f in PACKAGES:
        dst = os.path.join(PACKAGE_DEST[f], f)
        for d in PACKAGE_SOURCES:
            src = os.path.join(d, f)
            if src != dst and os.path.exists(src):
                if os.path.exists(dst):
                    os.remove(dst)
                shutil.move(src, dst)
                print(f"  {f}: {os.path.relpath(d, GAME)} -> {os.path.relpath(PACKAGE_DEST[f], GAME)}")
                break
        else:
            print(f"  {f}: {'already in ' + os.path.relpath(PACKAGE_DEST[f], GAME) if os.path.exists(dst) else 'WARNING: not found anywhere'}")
        # no second copy anywhere else (two files of one package name is an ambiguous package)
        for d in PACKAGE_SOURCES:
            stray = os.path.join(d, f)
            if stray != dst and os.path.exists(stray):
                os.remove(stray)
                print(f"     removed duplicate {os.path.relpath(stray, GAME)}")
    print("moving:")
    for src, f, sub in MOVES:
        s, d = os.path.join(src, f), os.path.join(OURS, sub, f)
        if os.path.exists(s):
            if os.path.exists(d):
                os.remove(d)
            shutil.move(s, d)
            print(f"  {f} -> Compat/{sub}")
        elif os.path.exists(d):
            print(f"  {f} already in Compat/{sub}")
        else:
            print(f"  WARNING: {f} not found anywhere")
    for src, f in STRAYS:
        s = os.path.join(src, f)
        if os.path.exists(s):
            shutil.move(s, os.path.join(BACKUPS, "DLC_Tulip_Content", f))
            print(f"  {f} (unreferenced) -> Mods/upk backups/DLC_Tulip_Content")
    open(os.path.join(OURS, "Config", "WillowDlc.ini"), "w", newline="\r\n").write(INI)
    open(os.path.join(OURS, "contver.bin"), "wb").write(contver(DLC_NAME))
    install_localization()
    install_customs()
    print("audio:")
    build_audio(os.path.join(OURS, "Audio"))
    remove_stale()
    paths(remove=True)      # [Core.System] Paths is not consulted for cooked packages (measured); leave the user ini alone
    print("restoring Tulip's audio to vanilla:")
    for f in TULIP_AUDIO:
        shutil.copyfile(os.path.join(VANILLA, f), os.path.join(TULIP, "Audio", f))
        print(f"  {f}")
    print("done. Tulip's own WillowDlc.ini was never modified (identical to its backup).")


def rollback() -> None:
    print("packages back to DLC/Tulip/Compat/Content and CookedPCConsole:")
    for f in PACKAGES:
        back = PACKAGE_DEST[f]
        for d in PACKAGE_SOURCES:
            src = os.path.join(d, f)
            if src != os.path.join(back, f) and os.path.exists(src):
                shutil.move(src, os.path.join(back, f))
                print(f"  {f} -> {os.path.relpath(back, GAME)}")
                break
    print("moving back:")
    for src, f, sub in MOVES:
        s, d = os.path.join(OURS, sub, f), os.path.join(src, f)
        if os.path.exists(s):
            if os.path.exists(d):
                os.remove(d)
            shutil.move(s, d)
            print(f"  {f} -> {os.path.relpath(src, GAME)}")
    print("restoring the interim Tulip audio build:")
    for f in TULIP_AUDIO:
        src = os.path.join(MERGED_TULIP_AUDIO, f)
        if os.path.exists(src):
            shutil.copyfile(src, os.path.join(TULIP, "Audio", f))
            print(f"  {f}")
    paths(remove=True)
    for leftover in (os.path.join(OURS, "Config", "WillowDlc.ini"), os.path.join(OURS, "contver.bin")):
        if os.path.exists(leftover):
            os.remove(leftover)
    print("DLC/Doppelganger/Compat/Audio left in place (harmless without a bundle); delete the folder by hand if wanted.")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    {"install": install, "rollback": rollback, "status": status, "audio": audio, "paths": paths}[cmd]()
