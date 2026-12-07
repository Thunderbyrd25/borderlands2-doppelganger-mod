"""
Add Jack's Pre-Sequel story lines to his English voice packs (2026-10-02).

TPS keeps the Doppelganger's story, side-quest and contextual lines (318 events: Ake_Quince_VO_Episode_01..09,
VOSQ_Sidequests, VOCT_Contextuals) in the bank GD_Quince_Dialog_SF_Voice, beside the battle lines our voice bank was
built from (Quince_Doppel_Streaming_SF_Voice). Their object ids do not overlap ours, and nothing in them refers to a
bus BL2's Init bank lacks (checked 2026-10-02), so the whole bank merges into GD_Doppelganger_Streaming_SF_Voice as it
is, and the recordings it streams join Audio_Streaming_doppelganger.pck. storylines.py posts the events through AkEvents
it makes at runtime. Like every shipped file, the result reaches players as a delta built from their own TPS files
(rerun delta_make.py afterwards).

    python story_audio.py            -> the merged packs into Mods/upk backups/story_audio/ (originals kept there)
    python story_audio.py --deploy   -> also write them into the game's DLC/Doppelganger/Compat/Audio/English(US),
                                        and the lines' subtitle files (every language) into its Localization
    python story_audio.py --remove   -> the originals (kept by the first run) back into the game, for a release,
                                        and the story subtitle files out
Rerun delta_make.py and deploy_dev.py after either: the manifest describes the install as it is.
Run it with the game closed (the engine holds the packs open). A second run finds the events already present.
"""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wwise_bank_tool import Bank, Pck, fnv1_32  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
GAME = r"D:\Steam\steamapps\common\Borderlands 2"
TPS = r"D:\Steam\steamapps\common\BorderlandsPreSequel"
OURS = os.path.join(GAME, "DLC", "Doppelganger", "Compat", "Audio", "English(US)")
TPS_EN = os.path.join(TPS, "DLC", "Quince", "Compat", "Audio", "English(US)")
OUT = os.path.join(ROOT, "Mods", "upk backups", "story_audio")
OUR_VOICE = fnv1_32("GD_Doppelganger_Streaming_SF_Voice")
TPS_DIALOG_VOICE = fnv1_32("GD_Quince_Dialog_SF_Voice")      # 1001174758
TPS_INIT = 1355168291
LANG_EN = 1
PROBE_EVENT = "play_dlc_quince_vo_ep1_pt01_0520_doppelganger"   # "Huh? Who's Angel?"
VANILLA_TULIP_SFX = os.path.join(ROOT, "Mods", "upk backups", "vanilla_tulip_audio", "Audio_Banks_tulip.pck")


def load(path):
    with open(path, "rb") as fh:
        return Pck(fh.read())


# The lines' subtitles: TPS's files for every story package (delta_make.STORY_SUBTITLE_PACKAGES), per language, beside
# the voice-line subtitles in DLC/Doppelganger/Compat/Localization. --deploy copies them, --remove deletes them.
SUBTITLE_LANGS = (("INT", "int"), ("DEU", "DEU"), ("ESN", "ESN"), ("FRA", "FRA"), ("ITA", "ITA"), ("JPN", "JPN"), ("KOR", "KOR"))
STORY_SUBTITLE_PACKAGES = tuple(f"Ake_Quince_VO_Episode_{n:02d}" for n in range(1, 10)) + ("Ake_Quince_VOSQ_Sidequests", "Ake_Quince_VOCT_Contextuals")


def subtitles(install: bool) -> None:
    n = 0
    for lang, ext in SUBTITLE_LANGS:
        for name in STORY_SUBTITLE_PACKAGES:
            ours = os.path.join(GAME, "DLC", "Doppelganger", "Compat", "Localization", lang, f"{name}.{ext}")
            if install:
                shutil.copyfile(os.path.join(TPS, "DLC", "Quince", "Compat", "Localization", lang, f"{name}.{ext}"), ours)
                n += 1
            elif os.path.isfile(ours):
                os.remove(ours)
                n += 1
    print(f"story subtitles: {'installed' if install else 'removed'} {n} files")


def remove() -> None:
    """Put the packs without the story lines back (the originals the first merge kept)."""
    subtitles(install=False)
    for name in ("Audio_Banks_doppelganger.pck", "Audio_Streaming_doppelganger.pck"):
        original = os.path.join(OUT, "original_" + name)
        if not os.path.isfile(original):
            raise SystemExit(f"no {original}: nothing to restore")
        shutil.copyfile(original, os.path.join(OURS, name))
        print(f"restored {name} ({os.path.getsize(original) / 1e6:.2f} MB)")


def main(deploy: bool = False) -> None:
    if deploy:
        subtitles(install=True)
    banks_path = os.path.join(OURS, "Audio_Banks_doppelganger.pck")
    stream_path = os.path.join(OURS, "Audio_Streaming_doppelganger.pck")
    banks, streams = load(banks_path), load(stream_path)
    ours = Bank(banks.bank(OUR_VOICE))
    if any(oid == fnv1_32(PROBE_EVENT) for t, oid, _ in ours.objects if t == 4):
        print("the story events are already in the voice bank; nothing to do")
        return
    dialog = Bank(load(os.path.join(TPS_EN, "Audio_Banks_quince.pck")).bank(TPS_DIALOG_VOICE))
    shared = {oid for _, oid, _ in ours.objects} & {oid for _, oid, _ in dialog.objects}
    assert not shared, f"{len(shared)} object ids in both banks: merge would keep ours for them"
    bl2_init = {oid for _, oid, _ in Bank(load(VANILLA_TULIP_SFX).bank(TPS_INIT)).objects}
    tps_init = {oid for _, oid, _ in Bank(load(os.path.join(TPS, "DLC", "Quince", "Compat", "Audio", "Audio_Banks_quince.pck")).bank(TPS_INIT)).objects}
    before = len(ours.objects)
    stats = ours.merge(dialog)
    problems = ours.validate()
    dangling = (ours.referenced_ids() & tps_init) - bl2_init
    print(f"voice bank: {before} objects + {stats['objects']} from GD_Quince_Dialog_SF_Voice ({stats['media']} in-bank media, "
          f"{stats['skipped']} skipped); events now {sum(1 for t, _, _ in ours.objects if t == 4)}; "
          f"TPS-only Init refs {sorted(dangling)}; problems {problems[:5]}")
    assert not problems and not dangling
    banks.set_bank(OUR_VOICE, LANG_EN, ours.to_bytes())

    tps_streams = {e[0]: e for e in load(os.path.join(TPS_EN, "Audio_Streaming_quince.pck")).sounds}
    need, have = ours.streamed_file_ids(), streams.sound_ids()
    missing = need - have - set(tps_streams)
    added, size = 0, 0
    for fid in sorted(need - have):
        if fid in tps_streams:
            _, lang, blob = tps_streams[fid]
            if streams.add_sound(fid, lang, blob):
                added += 1
                size += len(blob)
    print(f"streams: the bank streams {len(need)} files, {len(have)} already in our pack, +{added} from TPS ({size / 1e6:.1f} MB); "
          f"unresolvable {sorted(missing)[:5]}")
    assert not missing

    os.makedirs(OUT, exist_ok=True)
    for path, pck in ((banks_path, banks), (stream_path, streams)):
        original = os.path.join(OUT, "original_" + os.path.basename(path))
        if not os.path.exists(original):
            shutil.copyfile(path, original)
        data = pck.to_bytes()
        check = Pck(data)
        assert all(not Bank(blob).validate() for _, _, blob in check.banks)
        merged = os.path.join(OUT, os.path.basename(path))
        with open(merged, "wb") as fh:
            fh.write(data)
        print(f"  {os.path.basename(path):34} {len(data) / 1e6:7.2f} MB -> {merged}")
        if deploy:
            with open(path, "wb") as fh:
                fh.write(data)
            print(f"    deployed -> {path}")


if __name__ == "__main__":
    if "--remove" in sys.argv:
        remove()
    else:
        main(deploy="--deploy" in sys.argv)
