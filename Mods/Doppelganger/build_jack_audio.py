"""
Build the Tulip audio packages with Jack's TPS sounds added.

BL2 loads the bank `<package file>_SFX` (from Audio_Banks_<dlc>.pck) and
`<package file>_Voice` (from <language>/Audio_Banks_<dlc>.pck) with every
seek-free package it loads; confirmed in game: the engine makes
`Transient.GD_Doppelganger_Streaming_SFX` / `_Voice` AkBank objects for our
streaming file (DLC/Tulip/Compat/Content/GD_Doppelganger_Streaming.upk), and
none for Tulip's own package, which is never loaded with our character. So
Jack's Wwise objects ship as two banks named after OUR file, built from:

  * SFX   : Quince_Doppel_Streaming_SF_SFX (2610852712) + from Tulip's SFX bank
            ONLY the events in TULIP_SFX_KEEP. Everything else of Deathtrap's /
            Gaige's stays out on purpose: our clones run on Deathtrap's AI
            definition, whose behaviour graphs post Deathtrap's hover loop
            (lp_On), laser loop, swipes, pain VO...; with those objects in
            the bank they all played on the Jack clones (the loud hum).
            Without them the events post into nothing, as before the audio work.
  * Voice : Quince_Doppel_Streaming_SF_Voice (849631031) only (Gaige's lines
            are wired into the Anarchy graphs our file still carries).
  * the streamed .wem files the Quince sounds reference are appended to the
    matching Audio_Streaming_tulip.pck (sfx language + English(US)).

Tulip's own banks stay in the pck untouched (vanilla), for real Gaige saves.

The three sounds routed to TPS-only buses are re-parented to the nearest bus
that exists in BL2's Init bank (the parent in TPS's own bus tree). Only
English(US) gets Jack's voice; the other language folders are left vanilla.

    python build_jack_audio.py            -> Mods/upk backups/DLC_Tulip_Audio/...
    python build_jack_audio.py --deploy   -> also copy into the game's DLC/Tulip/Compat/Audio
"""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wwise_bank_tool import Bank, Pck, HIRC_TYPES, fnv1_32  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
VANILLA = os.path.join(ROOT, "Mods", "upk backups", "vanilla_tulip_audio")
QUINCE = r"D:\Steam\steamapps\common\BorderlandsPreSequel\DLC\Quince\Compat\Audio"
GAME = r"D:\Steam\steamapps\common\Borderlands 2\DLC\Tulip\Compat\Audio"
OUT = os.path.join(ROOT, "Mods", "upk backups", "DLC_Tulip_Audio")

OUR_FILE = "GD_Doppelganger_Streaming_SF"   # the streaming file (with its _SF suffix) -> bank names <file>_SFX / _Voice
INIT_BANK = 1355168291
TULIP_SFX, TULIP_VOICE = 3022348129, 537379898
QUINCE_SFX, QUINCE_VOICE = 2610852712, 849631031
LANG_SFX, LANG_EN = 0, 1

# TPS-only bus -> its parent in TPS's bus tree, which BL2's Init bank does have
BUS_REMAP_SFX = {1041600146: 970315961}
BUS_REMAP_VOICE = {794613923: 167515084, 195658101: 466400613}

# Tulip SFX events worth keeping (Wwise event names): the shared explosion the
# Quince package's own AkEvents point at.
TULIP_SFX_KEEP = ("Play_Explosive_Blast_Large",)
# TPS main-game Startup_SFX events the Quince package only imports (2026-09-14: Merger's wrist
# beams post the Maliwan laser loop): their subtrees (32 objects, 7 embedded media, no
# TPS-only bus or switch refs) ride along in our SFX bank.
TPS_MAIN_BANKS = r"D:\Steam\steamapps\common\BorderlandsPreSequel\WillowGame\CookedPCConsole\Audio\Audio_Banks.pck"
TPS_STARTUP_SFX = 4086602428
TPS_MAIN_SFX_KEEP = ("Play_Cork_Wep_Laser_Maliwan_Start", "Play_Cork_Wep_Laser_Maliwan_End")


def load(path):
    return Pck(open(path, "rb").read())


def merge_bank(base_pck, base_id, add_pck, add_id, bus_remap, bl2_init_ids, tps_init_ids, keep_events=()):
    """Quince bank + (optionally) a few event subtrees from the Tulip bank; returns the combined Bank."""
    base, add = Bank(add_pck.bank(add_id)), Bank(base_pck.bank(base_id))
    before = len(base.objects)
    stats = base.merge_subtree(add, [fnv1_32(n) for n in keep_events]) if keep_events else {"objects": 0, "media": 0, "skipped": 0}
    counts = base.remap_u32(bus_remap, expect={k: 1 for k in bus_remap})
    problems = base.validate()
    # anything the merged bank refers to that only TPS's Init bank defines would be silent in BL2
    dangling = (base.referenced_ids() & tps_init_ids) - bl2_init_ids
    kinds = {}
    for t, _, _ in base.objects[before:]:
        kinds[HIRC_TYPES.get(t, t)] = kinds.get(HIRC_TYPES.get(t, t), 0) + 1
    print(f"  {base.name}: {before} Quince objects, +{stats['objects']} from Tulip {kinds}, +{stats['media']} media, {stats['skipped']} duplicate ids skipped; "
          f"bus remaps {counts}; dangling Init refs {sorted(dangling)}; problems {problems[:5]}")
    assert not problems and not dangling
    return base


def main(deploy=False):
    tulip_sfx = load(os.path.join(VANILLA, "Audio_Banks_tulip.pck"))
    tulip_voice = load(os.path.join(VANILLA, "English(US)", "Audio_Banks_tulip.pck"))
    tulip_stream_sfx = load(os.path.join(VANILLA, "Audio_Streaming_tulip.pck"))
    tulip_stream_en = load(os.path.join(VANILLA, "English(US)", "Audio_Streaming_tulip.pck"))
    quince_sfx = load(os.path.join(QUINCE, "Audio_Banks_quince.pck"))
    quince_voice = load(os.path.join(QUINCE, "English(US)", "Audio_Banks_quince.pck"))
    quince_stream_sfx = load(os.path.join(QUINCE, "Audio_Streaming_quince.pck"))
    quince_stream_en = load(os.path.join(QUINCE, "English(US)", "Audio_Streaming_quince.pck"))

    bl2_init_ids = {oid for _, oid, _ in Bank(tulip_sfx.bank(INIT_BANK)).objects}
    tps_init_ids = {oid for _, oid, _ in Bank(quince_sfx.bank(INIT_BANK)).objects}

    print("banks:")
    sfx = merge_bank(tulip_sfx, TULIP_SFX, quince_sfx, QUINCE_SFX, BUS_REMAP_SFX, bl2_init_ids, tps_init_ids, TULIP_SFX_KEEP)
    tps_startup = Bank(load(TPS_MAIN_BANKS).bank(TPS_STARTUP_SFX))
    stats = sfx.merge_subtree(tps_startup, [fnv1_32(n) for n in TPS_MAIN_SFX_KEEP])
    dangling = (sfx.referenced_ids() & tps_init_ids) - bl2_init_ids
    print(f"  + TPS Startup_SFX {TPS_MAIN_SFX_KEEP}: +{stats['objects']} objects, +{stats['media']} media, {stats['skipped']} skipped; dangling {sorted(dangling)}; problems {sfx.validate()[:5]}")
    assert not dangling and not sfx.validate()
    voice = merge_bank(tulip_voice, TULIP_VOICE, quince_voice, QUINCE_VOICE, BUS_REMAP_VOICE, bl2_init_ids, tps_init_ids)
    for merged, pck, lang, suffix in ((sfx, tulip_sfx, LANG_SFX, "_SFX"), (voice, tulip_voice, LANG_EN, "_Voice")):
        merged.rename(OUR_FILE + suffix)
        assert not merged.validate()
        pck.set_bank(merged.bank_id, lang, merged.to_bytes())      # added beside Tulip's untouched banks
        print(f"  -> bank {merged.name!r} id {merged.bank_id}")

    print("streams:")
    quince_wems = {e[0]: e for e in quince_stream_sfx.sounds}
    quince_wems.update({e[0]: e for e in quince_stream_en.sounds})
    for label, bank, pck in (("sfx", sfx, tulip_stream_sfx), ("english(us)", voice, tulip_stream_en)):
        need = bank.streamed_file_ids()
        have = pck.sound_ids()
        missing = need - have - set(quince_wems)
        added = 0
        size = 0
        for fid in sorted(need - have):
            if fid in quince_wems:
                _, lang, blob = quince_wems[fid]
                if pck.add_sound(fid, lang, blob):
                    added += 1
                    size += len(blob)
        print(f"  {label}: bank streams {len(need)} files; {len(have)} already in the Tulip pck, +{added} from Quince ({size / 1e6:.1f} MB); unresolvable {sorted(missing)[:5]}")
        assert not missing

    outputs = {
        os.path.join(OUT, "Audio_Banks_tulip.pck"): tulip_sfx,
        os.path.join(OUT, "Audio_Streaming_tulip.pck"): tulip_stream_sfx,
        os.path.join(OUT, "English(US)", "Audio_Banks_tulip.pck"): tulip_voice,
        os.path.join(OUT, "English(US)", "Audio_Streaming_tulip.pck"): tulip_stream_en,
    }
    print("written:")
    for path, pck in outputs.items():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = pck.to_bytes()
        open(path, "wb").write(data)
        check = Pck(data)   # must parse back, banks must validate
        assert all(not Bank(blob).validate() for _, _, blob in check.banks)
        print(f"  {os.path.relpath(path, OUT):40} {len(data) / 1e6:7.2f} MB  banks {[b[0] for b in check.banks]} streamed {len(check.sounds)}")
    if deploy:
        for path in outputs:
            dst = os.path.join(GAME, os.path.relpath(path, OUT))
            shutil.copyfile(path, dst)
            print("  deployed ->", dst)


if __name__ == "__main__":
    main(deploy="--deploy" in sys.argv)
