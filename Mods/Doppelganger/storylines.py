"""
Jack's Pre-Sequel story lines as his replies to Borderlands 2's dialogue (2026-10-02). The first was a test, Angel's
first contact on the glacier -> "Huh? Who's Angel?"; the user chose the rest from the story map on 2026-10-05
(Mods/tps-research/story_lines/story_map.json; the spot ids M*/S*/C* are its ids).

The audio: TPS's GD_Quince_Dialog_SF_Voice (his 318 story, side-quest and contextual events) is merged into his voice
bank by story_audio.py, so every story event is defined in GD_Doppelganger_Streaming_SF_Voice. What BL2 lacks is an
AkEvent object to post, so one is made at runtime per line, the way the Nisha mod does it: a copy of one of Jack's own
voice events, given the line's Wwise id and our voice bank, in a top-level package named after the TPS package the
line's subtitles are filed under (Ake_Quince_VO_Episode_01), so the engine's subtitle lookup finds the copy of TPS's
localization we ship. Package and event are rooted, and found again by path at every use.

The cue: a talk act starting whose AkEvent matches a rule in REPLY_RULES. GearboxDialogComponent.Talk/StopTalking were
tried first and never fired for Angel (user, 2026-10-02): both are native, and a line a map's Kismet starts goes from
native to native without script, where a hook cannot see it. GearboxDialogAct_Talk.TalkStarted / TalkFinished are
script events the dialog system raises for every line (WillowDialogAct_Talk begins and ends the speaker's emote stance
in them), so they are seen whoever started the line. A reply plays whenever its cue does (a story line only plays when
the story reaches it, so a new character or a reload before that point hears it again); REPLY_COOLDOWN only stops a
double trigger. Once per session was the first rule, and a second new character heard nothing (user, 2026-10-02).

Rule modes:
    after    the reply plays REPLY_GAP after the cue line ends; lines that try to start meanwhile are held until
             he is done (the hold section), so he answers the cue, not whoever would have come next
    before   the cue is the line BEFORE the one Jack should precede: he speaks as soon as it ends, without waiting
             for the next line (which is the one he goes before)
    replace  Jack's line in place of a vault hunter line (the password "I love you"; the Dragon Keep arrival,
             where Gaige's "I smell butts and dead people" plays for him). The cue is the line before; when it starts,
             the target's own AkEvent (in the cue's package) is pointed at Jack's line - its Wwise id and our bank -
             and put back when the target line ends (or REPLACE_RESTORE seconds later). The subtitle stays the vault
             hunter's: the engine finds it by the event's name.
Not dialogue (CONTEXT): entering a map (Arid Nexus Badlands, Caustic Caverns), Jack's head under water, and the first
stalker that spawns while Bright Lights, Flying City is active. These wait for the floor to be free.

    doppelstory              status
    doppelstory play [name]  play a line now (default m2), to hear it without replaying the mission
    doppelstory arm          clear the cooldowns and the once-per-session marks
    doppelstory cues / cue <spot>   list the spots / play a spot's real cue line over ECHO, as the story would
    doppelstory holdtest [line]  play a line (default m13, 12 s) and hold whoever talks meanwhile
    doppelstory prio / talktest [line] [priority]   the dialog-system experiment (see its section)
"""
import re
import time
import traceback

import unrealsdk
from mods_base import get_pc, hook
from unrealsdk.commands import add_command
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import diag
from . import dlcbundle
from .wwise_bank_tool import fnv1_32

TAG = "[Doppelganger]"
RF_ROOTSET = 0x4000
# one of Jack's own voice events, copied for every line (bVoice, attenuation, the rest as his lines have them)
TEMPLATE_EVENT = "Ake_Quince_VOBD.Dlc_Quince_VOBD_PL_Doppelganger.Ak_Play_Dlc_Quince_VOBD_Doppelganger_GEN_Start_Inspiration"

# reply -> "the line's sound name (= its subtitle section; the Wwise event is play_<lower case>)|its TPS package".
# Checked against the TPS subtitle files and the merged bank by the generator (2026-10-05). M33 ("my contract'll be up
# by then!") is left out: its event is in TPS's Quince_Startup_SF bank, which is not merged.
LINES = {
    "m2": "Dlc_Quince_VO_EP1_PT01_0520_Doppelganger|Ake_Quince_VO_Episode_01",
    "m3": "Dlc_Quince_VO_EP5_PT01_1757_Doppelganger|Ake_Quince_VO_Episode_05",
    "m5": "Dlc_Quince_VO_EP7_PT01_0600_Doppelganger|Ake_Quince_VO_Episode_07",
    "m7": "Dlc_Quince_VO_EP8_PT01_0400_Doppelganger|Ake_Quince_VO_Episode_08",
    "m8": "Dlc_Quince_VO_EP7_PT01_0210_Doppelganger|Ake_Quince_VO_Episode_07",
    "m9": "Dlc_Quince_VO_EP6_PT01_0770_Doppelganger|Ake_Quince_VO_Episode_06",
    "m11": "Dlc_Quince_VOSQ_IceScreams_0040_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "m13": "Dlc_Quince_VO_EP3_PT01_0380_Doppelganger|Ake_Quince_VO_Episode_03",
    "m14": "Dlc_Quince_VO_EP2_PT01_0553_Doppelganger|Ake_Quince_VO_Episode_02",
    "m16": "Dlc_Quince_VO_EP5_PT01_0415_Doppelganger|Ake_Quince_VO_Episode_05",
    "m19": "Dlc_Quince_VO_EP1_PT01_1091_Doppelganger|Ake_Quince_VO_Episode_01",
    "m20": "Dlc_Quince_VO_EP3_PT01_0760_Doppelganger|Ake_Quince_VO_Episode_03",
    "m23": "Dlc_Quince_VO_EP4_PT01_0872_Doppelganger|Ake_Quince_VO_Episode_04",
    "m26": "Dlc_Quince_VO_EP7_PT03_0320_Doppelganger|Ake_Quince_VO_Episode_07",
    "m27": "Dlc_Quince_VO_EP6_PT01_0200_Doppelganger|Ake_Quince_VO_Episode_06",
    "m28": "Dlc_Quince_VO_EP2_PT01_0710_Doppelganger|Ake_Quince_VO_Episode_02",
    "m30": "Dlc_Quince_VOSQ_JackDoubleEcho_0490_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "m32": "Dlc_Quince_VO_EP8_PT01_0360_Doppelganger|Ake_Quince_VO_Episode_08",
    "m35": "Dlc_Quince_VO_EP7_PT04_0110_Doppelganger|Ake_Quince_VO_Episode_07",
    "m38": "Dlc_Quince_VO_EP6_PT01_1235_Doppelganger|Ake_Quince_VO_Episode_06",
    "m41": "Dlc_Quince_VO_EP8_PT01_0670_Doppelganger|Ake_Quince_VO_Episode_08",
    "m42": "Dlc_Quince_VO_EP9_PT01_0110_Doppelganger|Ake_Quince_VO_Episode_09",
    "m43": "Dlc_Quince_VO_EP6_PT01_1191_Doppelganger|Ake_Quince_VO_Episode_06",
    "s1": "Dlc_Quince_VOSQ_RocketSurgery_0310_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s3": "Dlc_Quince_VOSQ_AnOfficer_0060_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s4": "Dlc_Quince_VOSQ_FragtrapEcho_0270_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s6": "Dlc_Quince_VOSQ_FollowHeart_0200_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s7": "Dlc_Quince_VOSQ_FollowHeart_0220_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s8": "Dlc_Quince_VOSQ_FollowHeart_0160_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s9": "Dlc_Quince_VOSQ_NishaEcho_0050_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s11": "Dlc_Quince_VOSQ_DontShootThe_0050_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s12": "Dlc_Quince_VOSQ_IceScreams_0080_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s13": "Dlc_Quince_VO_EP2_PT01_0551_Doppelganger|Ake_Quince_VO_Episode_02",
    "s15": "Dlc_Quince_VO_EP7_PT02_0340_Doppelganger|Ake_Quince_VO_Episode_07",
    "s16": "Dlc_Quince_VOSQ_RoughLove_0300_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s17": "Dlc_Quince_VOSQ_LastRequests_0010_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s18": "Dlc_Quince_VO_EP2_PT01_0330_Doppelganger|Ake_Quince_VO_Episode_02",
    "s21": "Dlc_Quince_VOSQ_ChalLoose_0010_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s22": "Dlc_Quince_VOSQ_ToTheMoon_0071_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s23": "Dlc_Quince_VOSQ_ChalRobot_0010_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s25": "Dlc_Quince_VO_EP7_PT02_0550_Doppelganger|Ake_Quince_VO_Episode_07",
    "s26": "Dlc_Quince_VOSQ_ToTheMoon_0071_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s28": "Dlc_Quince_VOSQ_WipingTheSlate_0145_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s29": "Dlc_Quince_VOSQ_YouAskHowHigh_0090_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s30": "Dlc_Quince_VOSQ_RoughLove_0160_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s31": "Dlc_Quince_VOSQ_CleanupCrew_0090_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s34": "Dlc_Quince_VOSQ_Rocketeering_0221_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s35": "Dlc_Quince_VOSQ_JackDoubleEcho_0490_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s36": "Dlc_Quince_VOSQ_LastRequests_0060_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s37": "Dlc_Quince_VOSQ_CleanupCrew_0240_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s38": "Dlc_Quince_VOSQ_IllNeverJoinYou_0080_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s43": "Dlc_Quince_VOSQ_LawnmowerJack_0110_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s44": "Dlc_Quince_VOSQ_NishaEcho_0050_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s47": "Dlc_Quince_VOSQ_TalesFromElpis_0110_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s49": "Dlc_Quince_VOSQ_ToTheMoon_0060_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "s53": "Dlc_Quince_VO_EP7_PT02_0011_Doppelganger|Ake_Quince_VO_Episode_07",
    "c2_deep_water": "Dlc_Quince_VOSQ_ChalDive_0010_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "c3_cave": "Dlc_Quince_VOSQ_ChalCave_0010_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "real_jack": "Dlc_Quince_VO_EP1_PT01_0360_Doppelganger|Ake_Quince_VO_Episode_01",
    "regretting": "Dlc_Quince_VO_EP1_PT01_1043_Doppelganger|Ake_Quince_VO_Episode_01",
    "kid_gets_old": "Dlc_Quince_VOSQ_PopRacing_0081_Doppelganger|Ake_Quince_VOSQ_Sidequests",
    "arid_nexus": "Dlc_Quince_VO_EP2_PT01_0523_Doppelganger|Ake_Quince_VO_Episode_02",
    "where_am_i": "Dlc_Quince_VO_EP9_PT01_0273_Doppelganger|Ake_Quince_VO_Episode_09",
}
# each line's length in seconds, from its recording in our streaming pack (the event's own Sound object's wem header),
# for holding the game's next line while Jack speaks
LINE_SECONDS = {
    "m2": 1.52, "m3": 2.79, "m5": 2.12, "m7": 3.82, "m8": 3.61, "m9": 2.45, "m11": 2.46, "m13": 12.10,
    "m14": 4.98, "m16": 0.97, "m19": 5.72, "m20": 1.72, "m23": 1.92, "m26": 1.02, "m27": 4.83, "m28": 4.79,
    "m30": 5.88, "m32": 3.38, "m35": 5.28, "m38": 3.00, "m41": 1.27, "m42": 3.59, "m43": 2.55, "s1": 2.96,
    "s3": 8.98, "s4": 4.06, "s6": 3.05, "s7": 1.89, "s8": 1.81, "s9": 3.16, "s11": 4.34, "s12": 2.71,
    "s13": 1.39, "s15": 1.59, "s16": 3.35, "s17": 1.94, "s18": 1.61, "s21": 2.09, "s22": 1.66, "s23": 3.93,
    "s25": 2.56, "s26": 1.66, "s28": 4.75, "s29": 3.79, "s30": 13.48, "s31": 1.04, "s34": 1.93, "s35": 5.88,
    "s36": 2.91, "s37": 2.26, "s38": 6.97, "s43": 3.30, "s44": 3.16, "s47": 4.21, "s49": 2.72, "s53": 2.37,
    "c2_deep_water": 2.40, "c3_cave": 1.09, "real_jack": 3.06, "regretting": 3.30, "kid_gets_old": 2.32, "arid_nexus": 2.52, "where_am_i": 3.25,
}

# (cue: the BL2 line's AkEvent name without Ak_Play_, or a regex on it, lower case; the reply; mode; for replace, the
# target line's). The names are the AkEvents', NOT the subtitle sections': the two disagree on the delivery word
# (Claptrap's vo_ep2_pt1_23_echox_claptrap line is Ak_Play_VO_Ep2_Pt1_23_Live_Claptrap) and sometimes the speaker
# (HyperionFemale = HypFemale) - 19 of the first cues never fired for that (user, 2026-10-05). All checked against
# Startup's and the map/DLC packages' names; the match also ignores the delivery word, in case.
_RULES_SRC = (
    # main story
    ("vo_ep2_pt1_01_echo_angel", "m2", "after"),                   # Angel's first contact (any Ep2 Pt1 Angel line was the
                                                                   # test rule: it replayed on her later lines, the door's too)
    ("vo_ep2_pt2_20_live_claptrap", "m3", "after"),               # the earthquake: '...your mom just got outta bed. ZING!'
                                                                   # (user, 2026-10-05; was 'Onward, seeing-eye minion!')
    ("vo_ep2_pt1_44_live_claptrap", "m8", "before"),              # the barge door after Knuckle Dragger: before Angel's 'Let me get that for ya.'
    # removed (user, 2026-10-06): m5 and m35, whose conversations hold up the map script (Claptrap's walk; the
    # Thousand Cuts bot dens), and m7 ('Uh... okay. Sir.' after Jack's first ECHO): Claptrap reaching the plank says 'open'
    # over the ECHO's tail with the kick, and no placement of the reply kept both
    ("vo_ep2_pt4_11_echo_jack", "m9", "after"),                    # '...Butt Stallion says hello.' (11a is its subtitle tail)
    ("vo_ep3_pt4_11_echo_jack", "m11", "after"),
    (r"re:vo_ep4_pt3_09a?_echox_scooter", "m19", "after"),         # '...this city's gonna FLY!' (heights)
    ("vo_ep5_pt1_03_echox_scooter", "regretting", "after"),        # '...get to Frostburn Canyon and rescue his ass!'
    ("vo_ep5_pt1_04_echox_moxxi", "m13", "after"),                 # Moxxi's greeting, Hunting the Firehawk
    ("vo_ep6_pt4_07_echo_jack", "m14", "after"),
    ("vo_ep7_pt3_03a_echox_tinytina", "m16", "after"),             # 'Oh haiiii!'
    ("vo_ep7_pt3_07_echox_tinytina", "kid_gets_old", "after"),     # 'Take 'em take 'em take 'em!'
    ("vo_ep8_pt4_11b_echo_jack", "m20", "after"),
    ("vo_ep9_pt2_44_echo_jack", "m23", "after"),
    ("vo_ep10_pt3_17a_echo_roland", "m26", "after"),
    ("vo_ep11_pt1_22_echox_brick", "m27", "after"),
    ("vo_ep12_pt2_01_echo_angel", "m28", "after"),
    ("vo_ep12_pt2_07_echo_angel", "m30", "after"),
    ("vo_ep12_pt3_11_echo_jack", "m32", "after"),
    ("vo_ep13_pt2_15e_echo_brick", "m38", "before"),               # last auto cannon down: before 'The bunker went airborne'
    ("vo_ep13_pt2_25_echo_angel", "real_jack", "replace", "vo_ep13_pt2_26_live_jack"),   # in place of 'I love you.'
    ("vo_ep17_pt7_01_live_lilith", "m41", "after"),
    ("vo_ep17_pt7_05_live_lilith", "m43", "after"),
    ("vo_ep17_pt7_07_live_lilith", "m42", "after"),
    # Dragon Keep: the narrators' opening, then each vault hunter's line - Gaige's plays for Jack
    ("vo_aster_ep1_07_tinytina_meta", "where_am_i", "replace", "vo_aster_ep1_12_gaige_live"),
    # side quests
    ("vosq_monstermp3_02_live_zed", "s1", "after"),
    ("vosq_oobe_02_echox_loader1340", "s3", "after"),
    ("vosq_boyclothes_01_live_mal", "s4", "after"),
    ("vosq_coldshoulder_01_echox_scooter", "s6", "after"),
    ("vosq_swallowed_02_echo_scooter", "s7", "after"),
    ("vosq_hungryscagp1_01_echo_scooter", "s8", "after"),
    ("vosq_poeticlicense_04_echo_scooter", "s9", "after"),
    ("vosq_poeticlicense_11_echo_scooter", "s11", "after"),
    ("vosq_namegame_02_echo_hammerlock", "s12", "after"),
    ("vosq_namegame_05_echo_hammerlock", "s13", "after"),
    ("vosq_oldslappy_01a_echox_hammerlock", "s15", "after"),
    ("vosq_symbiosis_02_echo_hammerlock", "s16", "after"),
    ("vosq_thebane_03_echox_marcus", "s17", "after"),
    ("vosq_rockpapergeno_02_echox_marcus", "s18", "after"),
    ("vosq_nohardfeel_02_echo_willthebandit", "s21", "after"),
    ("vosq_claptrapbirthday_06_live_claptrap", "s22", "after"),
    ("vosq_claptrapbirthday_12_live_claptrap", "s23", "after"),
    ("vosq_claptrapstash_03_live_claptrap", "s25", "after"),
    ("vosq_splintergroup_01a_echox_tannis", "s26", "after"),
    ("vosq_prettytrainrob_01_echox_tinytina", "s28", "after"),
    ("vosq_famfuedrainbow_04_echo_tectorhodunk", "s29", "after"),  # Clan War: 'That there's the bagman! Follow him...'
    ("vosq_enkinding_01_echox_incineratorclayton", "s30", "after"),
    ("vosq_lightningmatch_01_echox_incineratorclayton", "s31", "after"),
    ("vosq_chosenone_02_echo_kai", "s34", "after"),
    ("vosq_hypcontract873_01_echo_hypfemale", "s35", "after"),
    ("vosq_killyourself_01_echo_jack", "s36", "after"),
    ("vosq_grandmashouse_05_echo_jack", "s37", "after"),
    ("vosq_uncleted_01_echo_una", "s38", "after"),
    ("vosq_youdontknow_02_echo_moorin", "s43", "after"),
    ("vosq_youdontknow_05_echo_jack", "s44", "after"),
    ("vosq_stalkstalk_02_echo_taggart", "s47", "after"),
    ("voee_seven_01_echo_jack", "s49", "after"),
)


def _cue_regex(cue: str):
    body = cue[3:] if cue.startswith("re:") else re.sub(r"_(echox|echo|live)_", "_(?:echox?|live)_", cue)
    return re.compile(r"^ak_play_" + body + "$")


REPLY_RULES = tuple((_cue_regex(r[0]), r[1], r[2], r[3] if len(r) > 3 else None) for r in _RULES_SRC)
# replace targets -> reply: swapped at the target's own start too, should the cue's package not hold it
REPLACE_TARGETS = {"ak_play_" + r[3]: r[1] for r in _RULES_SRC if r[2] == "replace"}

# not dialogue: map file name (lower case) -> reply, once per session
MAP_LINES = {"fyrestone_p": "arid_nexus", "caverns_p": "c3_cave"}
MAP_LINE_DELAY = 4.0          # seconds after the pawn is in the map
WATER_REPLY = "c2_deep_water"
WATER_COOLDOWN = 600.0
STALKER_REPLY = "s53"
STALKER_MISSION = "bright lights, flying city"
CONTEXT_EVERY = 0.5           # seconds between the cheap checks (water, map)
FLOOR_QUIET = 1.0             # a non-dialogue line waits for this long without any story line talking

# the subtitle files of the lines' TPS packages go into the DLC bundle with the rest of Jack's localization
dlcbundle.LOCALIZATION_PACKAGES = dlcbundle.LOCALIZATION_PACKAGES + tuple(
    sorted({v.split("|")[1] for v in LINES.values()} - set(dlcbundle.LOCALIZATION_PACKAGES)))
REPLY_GAP = 0.6           # seconds after the cue line ends, and of quiet before a reply that does not hold the game
# Spots where Jack cuts into a conversation: the game's next line is HELD for him (the hold section) so he answers the
# cue, not whoever comes next (Angel follows Claptrap's ZING with no gap; without the hold 'put a sock in it' landed on
# her). Everywhere else the game is never delayed: many story lines start with a scripted action (Claptrap kicks the
# plank over and says 'open'), and holding the line left the voice behind the action (user, 2026-10-05). There Jack takes
# a gap - REPLY_GAP of quiet after his cue - and skips the reply if none comes within REPLY_STALE.
HOLD_REPLIES = frozenset()     # was m3, m8; Jack's line is now part of the cue's conversation (the insert section)
REPLY_STALE = 8.0         # seconds after the cue ended: a reply that found no gap by then is dropped
# What counts as speech: BL2's story, side-quest, easter-egg and DLC lines. Monster vox and the player's own battle
# barks are talk acts too (bullymong pain, Jack's land/jump lines), and they held or released the floor at random.
STORY_LINE = re.compile(r"^ak_play_vo(?:_|sq_|ee_|ct_)")
# The game's pause menu: the talk act's own timer runs on, the audio stops, so TalkFinished came while the line still
# had the paused time to go and Jack replied over his own ECHO (user, 2026-10-05). Each story line's start notes both
# clocks; at its end, real time minus game time is the time spent paused, and the line counts as talking that long more.
BEFORE_GAP = 0.1          # 'before' rules: the next line is already queued, so speak at once
REPLY_GIVE_UP = 60.0      # seconds after the cue started: play even if an end never came (was 15: Jack's long
                          # 'Hey, kiddo. Jack here.' ECHO outlasted it and the reply talked over him, 2026-10-05)
REPLY_COOLDOWN = 120.0    # seconds: the same reply is not repeated sooner (a cue that fires twice)
REPLACE_RESTORE = 45.0    # seconds: a replaced line's event is put back even if the line never played
_last_played: dict = {}   # reply -> when it last played
_once: set = set()        # once-per-session replies already queued (maps, stalkers)
_pending: dict | None = None     # {"reply", "cue", "act", "armed", "ended", "mode"}
_context: dict | None = None     # {"reply", "due"}: a non-dialogue line waiting for its moment
_replaced: dict | None = None    # {"path", "target", "short_id", "bank", "until", "reply"}
_talking: dict = {}              # act address -> (monotonic, real, game) at its start: story lines talking now
_ends_late: dict = {}            # act address -> when a line that ended over a pause really ends
_last_story_activity = 0.0       # the last story line start or (pause-corrected) end
_logged = 0
SEEN_LOG_LIMIT = 400             # the lines seen each session (logged always while the module is dev-only)
_recent_starts: dict = {}        # act address -> when its start was handled (the Willow and Gearbox events both fire)
_next_context_check = 0.0
_map_key = None                  # the WorldInfo address the map check last saw
_map_entered = 0.0


def _ours(pc=None) -> bool:
    try:
        from . import characterslot
        pc = pc or get_pc()
        return pc is not None and characterslot.is_doppelganger_fast(pc)
    except Exception:  # noqa: BLE001
        return False


def _act_events(act) -> list:
    try:
        return [str(t.TalkAkEvent.Name).lower() for t in act.TalkData if t.TalkAkEvent is not None]
    except Exception:  # noqa: BLE001
        return []


def _cooling(reply: str, now: float) -> bool:
    return now - _last_played.get(reply, -REPLY_COOLDOWN) < REPLY_COOLDOWN


def _talk_started(act, talker=None) -> None:
    global _pending, _logged, _last_story_activity
    try:
        key = act._get_address()
    except Exception:  # noqa: BLE001
        return
    now = time.monotonic()
    if now - _recent_starts.get(key, -1.0) < 0.3:
        return                                   # the same start through the other class's event
    _recent_starts[key] = now
    if len(_recent_starts) > 64:
        _recent_starts.clear()
        _recent_starts[key] = now
    names = _act_events(act)
    _note_start(act, talker, names)
    if any(STORY_LINE.match(n) for n in names):
        _talking[key] = (now,) + _clocks()
        _last_story_activity = max(_last_story_activity, now)
    if _logged < SEEN_LOG_LIMIT:
        _logged += 1
        unrealsdk.logging.info(f"{TAG} story: line started {names[:2]}")
    if _replaced is None:
        for n in names:
            reply = REPLACE_TARGETS.get(n)
            if reply is not None and not _cooling(reply, now) and _ours():
                try:
                    ev = next(t.TalkAkEvent for t in act.TalkData
                              if t.TalkAkEvent is not None and str(t.TalkAkEvent.Name).lower() == n)
                    _swap(ev, reply, n, now, "at its own start (the line may already be playing)")
                except Exception:  # noqa: BLE001
                    pass
    if _pending is not None:
        p = _pending
        if p.get("ins") and p["jack_started"] is None and p["ins"]["event"] in names:
            p["jack_started"] = now
            _last_played[p["reply"]] = now
            unrealsdk.logging.info(f"{TAG} story: {p['reply']} is playing inside the conversation, after {p['cue']}")
        return                                   # one reply at a time
    for pattern, reply, mode, target in REPLY_RULES:
        if _cooling(reply, now):
            continue
        cue = next((n for n in names if pattern.match(n)), None)
        if cue is None or not _ours():
            continue
        if mode == "replace":
            _replace(act, cue, reply, target, now)
            return
        ins = _insert_reply(act, cue, reply)
        _pending = {"reply": reply, "cue": cue, "act": key, "armed": now, "ended": None, "mode": mode, "ins": ins,
                    "jack_started": None}
        unrealsdk.logging.info(f"{TAG} story: {cue} started; {reply} follows it "
                               f"({'in its conversation' if ins else mode + ', played directly'})")
        return


def _clocks() -> tuple:
    """(real, game) seconds of the world, or (0, 0)."""
    try:
        w = get_pc().WorldInfo
        return float(w.RealTimeSeconds), float(w.TimeSeconds)
    except Exception:  # noqa: BLE001
        return 0.0, 0.0


def _talk_finished(act) -> None:
    global _last_story_activity, _pending
    try:
        key = act._get_address()
    except Exception:  # noqa: BLE001
        return
    now = time.monotonic()
    end = now
    if _test is not None:
        _note_finish(act, _act_events(act))
    started = _talking.pop(key, None)
    if started is not None:
        real, game = _clocks()
        paused = (real - started[1]) - (game - started[2]) if started[1] else 0.0
        if paused > 0.25:
            end = now + paused
            _ends_late[key] = end
            unrealsdk.logging.info(f"{TAG} story: a line ended over {paused:.1f}s of pause; it counts as talking that much longer")
        _last_story_activity = max(_last_story_activity, end)
    r = _replaced
    if r is not None and r["target"] in _act_events(act):
        unrealsdk.logging.info(f"{TAG} story: {r['reply']} played in place of {r['target']}")
        _restore()
    p = _pending
    if p is None:
        return
    names = _act_events(act)
    if p.get("ins") and p["jack_started"] is not None and p["ins"]["event"] in names:
        _undo_insert(p["ins"])
        _pending = None
        unrealsdk.logging.info(f"{TAG} story: {p['reply']} finished; its node is taken out again")
        return
    if key == p["act"] and p["ended"] is None and (p["cue"] in names or not names):
        p["ended"] = end


def _replace(act, cue: str, reply: str, target: str, now: float) -> None:
    """Point the target line's own AkEvent (in the cue line's package) at Jack's line until it has played."""
    if _replaced is not None:
        _restore()
    try:
        cue_event = next(t.TalkAkEvent for t in act.TalkData
                         if t.TalkAkEvent is not None and str(t.TalkAkEvent.Name).lower() == cue)
        path = f"{cue_event.Outer._path_name()}.Ak_Play_{target}"
        target_event = unrealsdk.find_object("AkEvent", path)
    except Exception:  # noqa: BLE001
        target_event = None
        path = "?"
    if target_event is None:
        unrealsdk.logging.info(f"{TAG} story: {cue} started but {path} is not loaded: no {reply}")
        return
    _swap(target_event, reply, "ak_play_" + target, now, f"after {cue}")


def _swap(target_event, reply: str, target: str, now: float, when: str) -> None:
    global _replaced
    ours = _ready_event(reply)
    if ours is None:
        unrealsdk.logging.info(f"{TAG} story: {reply} not ready (Jack's voice bank or events not loaded)")
        return
    bank = target_event.RequiredBank
    _replaced = {"path": target_event._path_name(), "target": target, "short_id": int(target_event.ShortId),
                 "bank": bank._path_name() if bank is not None else None, "until": now + REPLACE_RESTORE, "reply": reply}
    target_event.ShortId = ours.ShortId
    target_event.RequiredBank = ours.RequiredBank
    _last_played[reply] = now
    unrealsdk.logging.info(f"{TAG} story: {target} will play {reply} ({when})")


def _restore() -> None:
    global _replaced
    r, _replaced = _replaced, None
    if r is None:
        return
    try:
        ev = unrealsdk.find_object("AkEvent", r["path"])
        if ev is None:
            return
        ev.ShortId = r["short_id"]
        ev.RequiredBank = unrealsdk.find_object("AkBank", r["bank"]) if r["bank"] else None
    except Exception:  # noqa: BLE001
        pass


@hook("WillowGame.WillowDialogAct_Talk:TalkStarted", Type.PRE, hook_identifier="doppel_story_started")
def _on_talk_started(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _talk_started(obj, args.InTalker)


@hook("GearboxFramework.GearboxDialogAct_Talk:TalkStarted", Type.PRE, hook_identifier="doppel_story_started_gbx")
def _on_talk_started_gbx(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _talk_started(obj, args.InTalker)


@hook("WillowGame.WillowDialogAct_Talk:TalkFinished", Type.POST, hook_identifier="doppel_story_finished")
def _on_talk_finished(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _talk_finished(obj)


@hook("GearboxFramework.GearboxDialogAct_Talk:TalkFinished", Type.POST, hook_identifier="doppel_story_finished_gbx")
def _on_talk_finished_gbx(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _talk_finished(obj)


@hook("WillowGame.WillowAIPawn:PostBeginPlay", Type.POST, hook_identifier="doppel_story_stalker")
def _on_ai_begin(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """S53: the first stalker while Bright Lights, Flying City is active ('these things can go invisible?')."""
    global _context
    if STALKER_REPLY in _once or _context is not None:
        return
    try:
        arch = obj.ObjectArchetype
        if arch is None or "stalker" not in arch._path_name().lower():
            return
        pc = get_pc()
        if not _ours(pc) or not _mission_active(pc, STALKER_MISSION):
            return
        _once.add(STALKER_REPLY)
        _context = {"reply": STALKER_REPLY, "due": time.monotonic() + 1.5}
        unrealsdk.logging.info(f"{TAG} story: a stalker ({arch.Name}) during Bright Lights, Flying City; {STALKER_REPLY} queued")
    except Exception:  # noqa: BLE001
        pass


def _mission_active(pc, name: str) -> bool:
    try:
        for entry in pc.WorldInfo.GRI.MissionTracker.MissionList:
            m = entry.MissionDef
            if m is not None and str(m.MissionName).lower() == name:
                return int(entry.Status) in (1, 2, 3)      # active, objectives done, ready to turn in
    except Exception:  # noqa: BLE001
        pass
    return False


def _floor_free(now: float, quiet: float) -> bool:
    """No story line talking (a pause-extended end included), and none started or ended in the last `quiet` seconds."""
    for k in [k for k, t in _talking.items() if now - t[0] > 90.0]:
        del _talking[k]                          # a line whose end never came does not hold the floor for ever
    for k in [k for k, t in _ends_late.items() if t <= now]:
        del _ends_late[k]
    return not _talking and not _ends_late and now - _last_story_activity >= quiet


def _context_checks(pc, pawn, now: float) -> None:
    global _context, _map_key, _map_entered, _next_context_check
    if now < _next_context_check:
        return
    _next_context_check = now + CONTEXT_EVERY
    try:
        world = pc.WorldInfo
        wkey = world._get_address()
        if wkey != _map_key:
            _map_key = wkey
            _map_entered = now
            reply = MAP_LINES.get(str(world.GetMapName(bIncludePrefix=False)).lower())
            if reply is not None and reply not in _once and _context is None:
                _once.add(reply)
                _context = {"reply": reply, "due": now + MAP_LINE_DELAY}
                diag.info(f"{TAG} story: map line {reply} queued")
    except Exception:  # noqa: BLE001
        pass
    if _context is None and now - _last_played.get(WATER_REPLY, -WATER_COOLDOWN) >= WATER_COOLDOWN:
        try:
            head = pawn.HeadVolume
            if head is not None and head.bWaterVolume:
                _last_played[WATER_REPLY] = now
                _context = {"reply": WATER_REPLY, "due": now + 0.3}
        except Exception:  # noqa: BLE001
            pass


def tick(pc, pawn, ours: bool) -> None:
    """From playertick: the pending reply, once its cue has ended and the floor is free; the non-dialogue lines."""
    global _pending, _context
    now = time.monotonic()
    if _test is not None:
        test_tick()
    hold_tick(now)
    r = _replaced
    if r is not None and now >= r["until"]:
        unrealsdk.logging.info(f"{TAG} story: {r['target']} never played; its event is put back")
        _restore()
    if not ours or pawn is None:
        return
    p = _pending
    if p is not None and p.get("ins"):
        if p["jack_started"] is not None:
            if now - p["jack_started"] >= INSERT_TIMEOUT:
                _undo_insert(p["ins"])
                _pending = None
            return
        late = now - p["armed"] >= REPLY_GIVE_UP
        if not late and (p["ended"] is None or now - p["ended"] < INSERT_GRACE):
            return
        _undo_insert(p["ins"])
        p["ins"] = None                          # the game did not play the added line: play it directly, as before
        unrealsdk.logging.info(f"{TAG} story: the game skipped {p['reply']}'s added line; playing it directly")
    if p is not None:
        late = now - p["armed"] >= REPLY_GIVE_UP
        if not late:
            if p["ended"] is None:
                return
            holds = p["reply"] in HOLD_REPLIES
            if p["mode"] == "before":
                if now - p["ended"] < BEFORE_GAP:
                    return
            elif holds:
                if now - p["ended"] < REPLY_GAP or not _floor_free(now, 0.0):
                    return
            elif now - p["ended"] < REPLY_GAP or not _floor_free(now, REPLY_GAP):
                if now - p["ended"] >= REPLY_STALE:
                    _pending = None
                    unrealsdk.logging.info(f"{TAG} story: {p['reply']} dropped: no gap within {REPLY_STALE:.0f}s of {p['cue']}")
                return
        _pending = None
        _last_played[p["reply"]] = now
        how = play(p["reply"], pawn)
        unrealsdk.logging.info(f"{TAG} story: {p['reply']} after {p['cue']}"
                               + (" (its end never came)" if late and p["ended"] is None else "") + f": {how}")
        return
    _context_checks(pc, pawn, now)
    c = _context
    if c is not None and now >= c["due"] and _floor_free(now, FLOOR_QUIET):
        _context = None
        _last_played[c["reply"]] = now
        unrealsdk.logging.info(f"{TAG} story: {c['reply']}: {play(c['reply'], pawn)}")


def _line(reply: str):
    sound, package_name = LINES[reply].split("|")
    return "play_" + sound.lower(), sound, package_name


def _event(reply: str):
    """The runtime AkEvent for a line: found by path, or made (and rooted) the first time."""
    wwise, sound, package_name = _line(reply)
    name = "Ak_Play_" + sound
    try:
        return unrealsdk.find_object("AkEvent", f"{package_name}.{name}")
    except Exception:  # noqa: BLE001
        pass
    try:
        template = unrealsdk.find_object("AkEvent", TEMPLATE_EVENT)
    except Exception:  # noqa: BLE001
        template = None
    if template is None:
        diag.info(f"{TAG} story: Jack's voice events are not loaded yet ({TEMPLATE_EVENT})")
        return None
    try:
        package = unrealsdk.find_object("Package", package_name)
    except Exception:  # noqa: BLE001
        package = None
    if package is None:
        package = unrealsdk.construct_object("Package", None, package_name, RF_ROOTSET)
        _root(package)
    event = unrealsdk.construct_object(template.Class, package, name, RF_ROOTSET, template)
    _root(event)
    sid = fnv1_32(wwise)
    event.ShortId = sid if sid < 0x80000000 else sid - 0x100000000
    diag.info(f"{TAG} story: made {event._path_name()} (Wwise id {sid})")
    return event


def _ready_event(reply: str):
    """The line's event with our voice bank as its RequiredBank, or None while either is missing."""
    event = _event(reply)
    if event is None:
        return None
    bank = dlcbundle.bank_object("Voice")
    if bank is None:
        return None
    event.RequiredBank = bank
    return event


def _root(obj) -> None:
    try:
        if not (int(obj.ObjectFlags) & RF_ROOTSET):
            obj.ObjectFlags = int(obj.ObjectFlags) | RF_ROOTSET
    except Exception:  # noqa: BLE001
        pass


def play(reply: str, pawn) -> str:
    """Post a line on Jack. Returns what happened, for the log."""
    if reply not in LINES:
        return f"no line called {reply!r} (have {sorted(LINES)})"
    try:
        event = _ready_event(reply)
        if event is None:
            return "not ready (Jack's voice bank or events not loaded)"
        pawn.PlayAkEvent(InSoundCue=event, bNotReplicated=True, bStopWhenOwnerDestroyed=True)
        _jack_spoke(reply)
        return f"posted {event.Name} (id {int(event.ShortId) & 0xFFFFFFFF}) on {pawn.Name}"
    except Exception:  # noqa: BLE001
        return "failed: " + traceback.format_exc().splitlines()[-1]


def _command(line: str, cmd_len: int) -> None:
    global _pending, _context, _force_hold
    parts = line[cmd_len:].strip().split()
    out = unrealsdk.logging.info
    if parts and parts[0] == "play":
        pc = get_pc()
        if pc is None or pc.Pawn is None:
            out(f"{TAG} story: no pawn")
            return
        out(f"{TAG} story: {play(parts[1] if len(parts) > 1 else 'm2', pc.Pawn)}")
        return
    if parts and parts[0] == "cues":
        _list_cues()
        return
    if parts and parts[0] == "cue":
        if len(parts) < 2:
            out(f"{TAG} story: doppelstory cue <spot> (doppelstory cues lists them)")
        else:
            _play_cue(parts[1])
        return
    if parts and parts[0] == "holdtest":
        pc = get_pc()
        if pc is None or pc.Pawn is None:
            out(f"{TAG} story: no pawn")
            return
        name = parts[1] if len(parts) > 1 else "m13"
        _force_hold = True
        try:
            out(f"{TAG} story: {play(name, pc.Pawn)} - {LINE_SECONDS.get(name, 3.0):.1f}s; talk to someone now")
        finally:
            _force_hold = False
        return
    if parts and parts[0] == "prio":
        _list_priorities()
        return
    if parts and parts[0] == "talktest":
        _talk_test(parts[1] if len(parts) > 1 else "m3", parts[2] if len(parts) > 2 else None)
        return
    if parts and parts[0] == "arm":
        _last_played.clear()
        _once.clear()
        _pending = None
        _context = None
        _restore()
        out(f"{TAG} story: cooldowns cleared")
        return
    now = time.monotonic()
    out(f"{TAG} story: {len(LINES)} lines, {len(REPLY_RULES)} cues; last played "
        f"{({k: f'{now - v:.0f}s ago' for k, v in _last_played.items()})}; waiting {(_pending or {}).get('reply')} "
        f"(cue {(_pending or {}).get('cue')}); context {(_context or {}).get('reply')}; "
        f"replaced {(_replaced or {}).get('target')}; once {sorted(_once)}")


# ---------------------------------------------------------------------------------------------------------------------
# The dialog-system experiment (user, 2026-10-05: "can we make the game know Jack is talking?"). A reply posted straight
# on Jack's pawn is invisible to the dialog manager, so the game never holds its next line for him. His battle barks do
# go through it (talk acts on his DialogComponent, triggered by the dialog globals' DET_* event tags, each with a
# GearboxDialogPriority). The priority rule itself is native: this finds out by trying. One of his bark acts, captured
# when it plays (jump and land once), is pointed at a story line - its AkEvents' Wwise id and bank, as replace mode does -
# and DET_JumpLand is fired through his DialogComponent, optionally with another event's priority. Make an NPC talk while
# he speaks; the log shows every start and end, with times, the talker and the event's priority:
#   the NPC line starts after Jack's ends -> it waited (what we want)
#   Jack's ends early, as the NPC starts  -> it cut him off
#   no NPC line at all                    -> it was dropped
#
#   doppelstory prio                       the priorities (manager rank) and each DET_* tag's
#   doppelstory talktest [line] [priority] fire it (line default m3; priority: a GearboxDialogPriority name, or a
#                                          DET_* tag name to borrow its priority; default: the bark's own)
TEST_EVENT = "DET_JumpLand"
TEST_LOG_SECONDS = 40.0
_bark_act_path: str | None = None        # the last bark act of Jack's seen (a path: never a held object)
_test: dict | None = None                # {"t0", "until", "events": [(path, short_id, bank path)], "tag", "prio"}


def _probe(text: str) -> None:
    t = _test
    if t is not None and time.monotonic() < t["until"]:
        unrealsdk.logging.info(f"{TAG} talktest +{time.monotonic() - t['t0']:5.2f}s {text}")


def _talker_info(talker) -> str:
    try:
        comp = talker.GetDialogComponent() if talker is not None else None
        data = comp.EventData if comp is not None else None
        info = data.EventInfo if data is not None else None
        tag = getattr(info, "EventTag", None) if info is not None else None
        prio = tag.Priority if tag is not None else None
        rank = _manager().GetPriority(prio) if prio is not None else None
        return f"{talker.Name} tag={tag.Name if tag is not None else None} prio={prio.Name if prio is not None else None}({rank})"
    except Exception as e:  # noqa: BLE001
        return f"{getattr(talker, 'Name', talker)} (no event info: {e})"


def _manager():
    g = next(o for o in unrealsdk.find_all("GearboxGlobals", exact=False) if not str(o.Name).startswith("Default__"))
    return g.TheDialogManager


def _note_start(act, talker, names) -> None:
    global _bark_act_path
    try:
        if talker is not None and any("_doppelganger_pl_" in n or "_doppelganger_gen_" in n for n in names):
            pc = get_pc()
            if pc is not None and talker == pc.Pawn:
                _bark_act_path = act._path_name()
    except Exception:  # noqa: BLE001
        pass
    if _test is not None:
        _probe(f"START {names[:1]} by {_talker_info(talker)}")


def _note_finish(act, names) -> None:
    if _test is not None:
        _probe(f"END   {names[:1]}")
        t = _test
        if act._path_name() == t.get("act"):
            _test_restore("its act finished")


def _priority_named(name: str):
    for p in unrealsdk.find_all("GearboxDialogPriority", exact=False):
        if str(p.Name).lower() == name.lower():
            return p
    try:
        tag = getattr(get_pc().Pawn.GetDialogGlobals(), name)
        return tag.Priority
    except Exception:  # noqa: BLE001
        return None


def _list_priorities() -> None:
    out = unrealsdk.logging.info
    mgr = _manager()
    ranks = sorted((int(mgr.GetPriority(p)), p._path_name()) for p in unrealsdk.find_all("GearboxDialogPriority", exact=False)
                   if not str(p.Name).startswith("Default__"))
    out(f"{TAG} talktest: priorities (manager rank, object): " + "; ".join(f"{r} {n}" for r, n in ranks))
    try:
        g = get_pc().Pawn.GetDialogGlobals()
        for attr in dir(g):
            if attr.startswith("DET_"):
                tag = getattr(g, attr)
                if tag is not None:
                    out(f"{TAG} talktest:   {attr}: prio {tag.Priority.Name if tag.Priority is not None else None}"
                        f" ({mgr.GetPriority(tag.Priority) if tag.Priority is not None else '-'})")
    except Exception as e:  # noqa: BLE001
        out(f"{TAG} talktest: DET_* tags not read: {e}")


def _talk_test(reply: str, prio_name: str | None) -> None:
    global _test
    out = unrealsdk.logging.info
    pc = get_pc()
    pawn = pc.Pawn if pc is not None else None
    if pawn is None or not _ours(pc):
        out(f"{TAG} talktest: play as Jack")
        return
    if reply not in LINES:
        out(f"{TAG} talktest: no line {reply!r}")
        return
    if _bark_act_path is None:
        out(f"{TAG} talktest: jump and land once first, so one of Jack's bark acts is captured")
        return
    _test_restore("a new test")
    ours = _ready_event(reply)
    act = unrealsdk.find_object("GearboxDialogAct_Talk", _bark_act_path)
    tag = getattr(pawn.GetDialogGlobals(), TEST_EVENT)
    if ours is None or act is None or tag is None:
        out(f"{TAG} talktest: not ready (line {ours}, act {act}, tag {tag})")
        return
    swapped = []
    for t in act.TalkData:
        ev = t.TalkAkEvent
        if ev is not None:
            bank = ev.RequiredBank
            swapped.append((ev._path_name(), int(ev.ShortId), bank._path_name() if bank is not None else None))
            ev.ShortId = ours.ShortId
            ev.RequiredBank = ours.RequiredBank
    old_prio = tag.Priority
    _test = {"t0": time.monotonic(), "until": time.monotonic() + TEST_LOG_SECONDS, "events": swapped,
             "tag": tag._path_name(), "prio": old_prio._path_name() if old_prio is not None else None, "act": _bark_act_path}
    if prio_name:
        prio = _priority_named(prio_name)
        if prio is None:
            out(f"{TAG} talktest: no priority or DET_ tag called {prio_name!r} (see doppelstory prio)")
        else:
            tag.Priority = prio
    mgr = _manager()
    out(f"{TAG} talktest: {reply} through {act.Name} ({len(swapped)} events), {TEST_EVENT} prio "
        f"{tag.Priority.Name if tag.Priority is not None else None} ({mgr.GetPriority(tag.Priority) if tag.Priority is not None else '-'})"
        f" - now make someone talk")
    try:
        data = pawn.DialogComponent.TriggerEvent(EventTag=tag, Other=None, ObjectParameter=None, TemplateEventData=None)
        _probe(f"TriggerEvent -> {data.Name if data is not None else None}; Jack IsTalking={pawn.DialogComponent.IsTalking()}")
    except Exception:  # noqa: BLE001
        out(f"{TAG} talktest: TriggerEvent failed: " + traceback.format_exc().splitlines()[-1])
        _test_restore("the trigger failed")


def _test_restore(why: str) -> None:
    """Put the bark's events and the tag's priority back (the probe log keeps running to its end)."""
    t = _test
    if t is None or not t["events"]:
        return
    for path, sid, bank in t["events"]:
        try:
            ev = unrealsdk.find_object("AkEvent", path)
            ev.ShortId = sid
            ev.RequiredBank = unrealsdk.find_object("AkBank", bank) if bank else None
        except Exception:  # noqa: BLE001
            pass
    try:
        tag = unrealsdk.find_object("GearboxDialogEventTag", t["tag"])
        tag.Priority = unrealsdk.find_object("GearboxDialogPriority", t["prio"]) if t["prio"] else None
    except Exception:  # noqa: BLE001
        pass
    t["events"] = []
    _probe(f"bark restored ({why})")


def test_tick() -> None:
    global _test
    t = _test
    if t is not None and time.monotonic() >= t["until"]:
        _test_restore("time")
        _test = None


# ---------------------------------------------------------------------------------------------------------------------
# Holding the game's lines while Jack talks (2026-10-05). Dialog priority does not make other speakers wait (tested:
# Marshal Friedman talked over a priority-100 Jack line). But a talk act starts through GearboxDialogAct_Talk.Activate,
# a native EVENT (flags 0x800): it goes through ProcessEvent, so a PRE hook sees it before the line's audio is posted.
# While a reply plays (LINE_SECONDS from its recording, + HOLD_PAD), any other story or NPC talk act that tries to
# start is blocked and remembered; when Jack is done, each is activated again, in order and one at a time (the next
# when the last has ended), and its line plays then. Activate reads its event from the dialog manager's
# CurrentEventContext, a pooled record the game reuses within seconds, so the record's contents are copied at the hold
# and written back for the restart (CONFIRMED 2026-10-05: Marshal Friedman held 11.6 s, then spoke; the record came
# back active with his act live and his component's EventData on it).
# Jack's own barks are not held, and nothing waits longer than HOLD_MAX.
HOLD_PAD = 0.3
HOLD_MAX = 20.0
_jack_until = 0.0                # monotonic time Jack's current (holding) reply ends
_force_hold = False              # doppelstory holdtest: hold for any line
_held: list = []                 # [(act path, when held)]
_releasing = False


def jack_talking(now: float) -> bool:
    return now < _jack_until


def _jack_spoke(reply: str) -> None:
    global _jack_until
    if reply not in HOLD_REPLIES and not _force_hold:
        return
    _jack_until = max(_jack_until, time.monotonic() + LINE_SECONDS.get(reply, 3.0) + HOLD_PAD)


@hook("GearboxFramework.GearboxDialogAct_Talk:Activate", Type.PRE, hook_identifier="doppel_story_hold")
def _on_talk_activate(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    return _hold_activate(obj)


# BL2's talk acts are WillowDialogAct_Talk, whose own Activate is the one the engine calls (the Gearbox one above never
# fired; a call trace showed WillowDialogAct_Talk:Activate -> WwiseClientHearSound -> TalkStarted, 2026-10-05)
@hook("WillowGame.WillowDialogAct_Talk:Activate", Type.PRE, hook_identifier="doppel_story_hold_willow")
def _on_willow_talk_activate(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    return _hold_activate(obj)


def _hold_activate(obj):
    if _releasing:
        return None
    _check_steal(obj)
    now = time.monotonic()
    if not jack_talking(now):
        p = _pending
        if p is None or p["reply"] not in HOLD_REPLIES:
            return None
        try:
            same_act = obj._get_address() == p["act"]
        except Exception:  # noqa: BLE001
            same_act = False
        # a queued reply claims the floor once its cue has ended - or once the cue's (shared) act is asked to play
        # the next line, which is the cue ending even if its TalkFinished has not come yet. Lines that try to start
        # DURING the cue play as they would without the mod (holding them through a 30 s ECHO went wrong, 2026-10-05).
        if p["ended"] is None and not same_act:
            return None
    names = _act_events(obj)
    if not any(STORY_LINE.match(n) for n in names):
        return None                              # Jack's barks, monsters: as they are
    try:
        ctx = _manager().CurrentEventContext
        snap = {f: _snap(getattr(ctx, f)) for f in SNAP_FIELDS} if ctx is not None else None
        # BL2 plays most story lines through ONE shared talk act per dialog group (GearboxDialogGroup.SharedTalkAct,
        # here WillowDialogAct_Talk_14), filling its TalkData with the line just before Activate - so the line itself
        # is saved, not just the act (restarting the bare act replayed whatever it held by then: Jack's own ECHO).
        talk = [_snap(t) for t in obj.TalkData]
        node = (snap or {}).get("EventInfo", ("none",))
        entry = {"path": obj._path_name(), "since": now, "ctx": ctx._path_name() if ctx is not None else None,
                 "snap": snap, "talk": talk, "names": names, "key": (obj._path_name(), _snap_text(node), tuple(names))}
        same = next((k for k, h in enumerate(_held) if h["key"] == entry["key"]), None)
        if same is not None:
            entry["since"] = _held[same]["since"]
            _held[same] = entry                  # the very same line asking again: one place
        else:
            _held.append(entry)
    except Exception:  # noqa: BLE001
        unrealsdk.logging.info(f"{TAG} story: hold failed: " + traceback.format_exc().splitlines()[-1])
        return None
    unrealsdk.logging.info(f"{TAG} story: held {names[:1]} until Jack finishes "
                           f"({'his reply is queued' if _pending is not None else f'{_jack_until - now:.1f}s'}); "
                           f"event {_ctx_state(ctx)}")
    if snap is not None:
        unrealsdk.logging.info(f"{TAG} story:   its event: " + "; ".join(f"{k}={_snap_text(v)}" for k, v in snap.items()))
    return Block


def _ctx_state(ctx) -> str:
    """What the dialog event the held line belongs to looks like (the restart needs it alive)."""
    if ctx is None:
        return "None"
    bits = [ctx.Name]
    for name, get in (("active", lambda: ctx.IsActive()), ("live", lambda: ctx.LiveTalkAction.Name if ctx.LiveTalkAction else None),
                      ("liveid", lambda: int(ctx.LiveTalkActionDataID)), ("last", lambda: ctx.LastTalker.Name if ctx.LastTalker else None),
                      ("instigator", lambda: ctx.Instigator.Name if ctx.Instigator else None),
                      ("finish", lambda: round(float(ctx.TalkFinishTime), 1)), ("uses", lambda: int(ctx.UseCount))):
        try:
            bits.append(f"{name}={get()}")
        except Exception as e:  # noqa: BLE001
            bits.append(f"{name}=?({type(e).__name__})")
    try:
        comp = ctx.Instigator.DialogComponent
        bits.append(f"instigator's EventData={'this' if comp.EventData == ctx else (comp.EventData.Name if comp.EventData else None)}")
    except Exception:  # noqa: BLE001
        pass
    return " ".join(bits)


# The event record the manager holds while an act activates is a pooled GearboxDialogEventData (EventDataPool): by the
# time Jack is done the game has reused it for other lines (seen: 9 more uses in 11 s, another instigator), so its
# contents are copied at the hold - as paths and plain values, never live objects - and written back for the restart.
SNAP_FIELDS = ("Instigator", "Other", "ObjectParameter", "LiveTriggerAction", "EventInfo", "TemplateEventInfo")


def _snap(value, depth: int = 0):
    from unrealsdk.unreal import UObject as _UObject, WrappedStruct as _WrappedStruct
    if isinstance(value, _UObject):
        return ("obj", value.Class.Name, value._path_name())
    if isinstance(value, _WrappedStruct):
        if depth > 3:
            return ("skip",)
        out = {}
        for f in dir(value):
            if f.startswith("_"):
                continue
            try:
                out[f] = _snap(getattr(value, f), depth + 1)
            except Exception:  # noqa: BLE001
                pass
        return ("struct", out)
    if value is None:
        return ("none",)
    if isinstance(value, (int, float, str, bool)):
        return ("val", value)
    return ("skip",)


def _unsnap_into(target, name: str, snap) -> None:
    kind = snap[0]
    if kind == "obj":
        setattr(target, name, unrealsdk.find_object(snap[1], snap[2]))
    elif kind == "none":
        setattr(target, name, None)
    elif kind == "val":
        setattr(target, name, snap[1])
    elif kind == "struct":
        sub = getattr(target, name)
        for f, v in snap[1].items():
            try:
                _unsnap_into(sub, f, v)
            except Exception:  # noqa: BLE001
                pass


def _snap_text(snap) -> str:
    kind = snap[0]
    if kind == "obj":
        return snap[2].split(".")[-1]
    if kind == "struct":
        return "{" + ", ".join(f"{k}={_snap_text(v)}" for k, v in snap[1].items() if v[0] not in ("skip",)) + "}"
    if kind == "val":
        return repr(snap[1])
    return kind


# ---------------------------------------------------------------------------------------------------------------------
# Jack's reply as a line of the cue's own conversation (2026-10-06). A BL2 story line is a one-line conversation: in its
# GearboxDialogGroup, an event node (DialogEvents[i], node id i+1) links to one talk node (TalkActs[j], node id
# len(DialogEvents)+j+1; OutputLinksToStructs holds the links) and nothing after it. What comes next - Angel after
# Claptrap's ZING, the plank kick and its 'open' after Jack's ECHO - is the mission's script starting the next
# conversation when this one finishes. So when a cue line starts, a talk node for Jack's line (his own name tag, so he
# says it and his subtitle shows) is appended to the group and linked after the cue's node: the conversation now ends
# with Jack, and everything the game was waiting on waits for him, voice and action together. Nothing the game did not
# already wait for is delayed (holding the game's lines did that, and voices fell behind their actions). The node is
# taken out again when his line ends. If the game does not play it (INSERT_GRACE after the cue), the edit is undone and
# the line is played straight on Jack, as before.
INSERT_GRACE = 1.5               # seconds after the cue ends without Jack's added line starting: play it directly
INSERT_TIMEOUT = 40.0            # seconds after Jack's added line started: undo even if its end never came


def _our_event_name(reply: str) -> str:
    return "ak_play_" + _line(reply)[1].lower()


def _insert_reply(act, cue: str, reply: str):
    """Append Jack's line to the cue's conversation. Returns the undo record, or None (with the reason logged)."""
    from unrealsdk.unreal import WrappedStruct as _WrappedStruct
    try:
        group = act.Outer
        if group is None or not str(group.Class.Name).endswith("DialogGroup"):
            unrealsdk.logging.info(f"{TAG} story: insert: {cue}'s act is not in a dialog group ({group})")
            return None
        ctx = _manager().CurrentEventContext
        ne, na = len(group.DialogEvents), len(group.TalkActs)
        cue_node = int(ctx.LiveTalkActionDataID) if ctx is not None else 0
        if not ne < cue_node <= ne + na and ctx is not None:
            ev_node = int(ctx.EventInfo.NodeID)
            cue_node = next((int(l.ToNodeID) for l in group.OutputLinksToStructs if int(l.FromNodeID) == ev_node), 0)
        if not ne < cue_node <= ne + na:
            unrealsdk.logging.info(f"{TAG} story: insert: {cue}'s talk node not found (live {cue_node}, {ne} events, {na} acts)")
            return None
        cue_act = group.TalkActs[cue_node - ne - 1]
        if not any(t.TalkAkEvent is not None and str(t.TalkAkEvent.Name).lower() == cue for t in cue_act.TalkData):
            unrealsdk.logging.info(f"{TAG} story: insert: node {cue_node} is not {cue}")
            return None
        new_id = ne + na + 1
        used = {int(l.FromNodeID) for l in group.OutputLinksToStructs} | {int(l.ToNodeID) for l in group.OutputLinksToStructs}
        used |= {int(n.NodeID) for n in group.Nodes if n is not None}
        if new_id in used:
            unrealsdk.logging.info(f"{TAG} story: insert: node id {new_id} is taken in {group.Name}")
            return None
        pawn = get_pc().Pawn
        event = _ready_event(reply)
        if event is None or pawn is None:
            unrealsdk.logging.info(f"{TAG} story: insert: {reply} not ready")
            return None
        row = _WrappedStruct(cue_act.TalkData[0]._type)
        row.NameTag = pawn.GetDialogNameTag()
        row.TalkAkEvent = event
        new = _WrappedStruct(cue_act._type)
        new.OutputDelay = 0.0
        new.bInstigatorTalker = False
        new.TalkerVariable = None
        new.OutputAction = None
        new.TalkData = [row]
        group.TalkActs.append(new)
        links = group.OutputLinksToStructs
        moved = []
        for k, l in enumerate(links):
            if int(l.FromNodeID) == cue_node:
                l.FromNodeID = new_id                # whatever followed the cue now follows Jack
                moved.append(k)
        link = _WrappedStruct(links[0]._type)
        link.FromNodeID = cue_node
        link.LinkNumber = 0
        link.ToNodeID = new_id
        links.append(link)
        ok = (len(group.TalkActs) == na + 1 and int(group.OutputLinksToStructs[len(group.OutputLinksToStructs) - 1].ToNodeID) == new_id)
        unrealsdk.logging.info(f"{TAG} story: {reply} added to {group.Name} as node {new_id} after {cue} (node {cue_node})"
                               f"{'' if ok else ' - but it did not read back'}; {len(moved)} links moved")
        return {"group": group._path_name(), "cue_node": cue_node, "new_id": new_id, "moved": moved,
                "event": _our_event_name(reply)}
    except Exception:  # noqa: BLE001
        unrealsdk.logging.info(f"{TAG} story: insert failed: " + traceback.format_exc().splitlines()[-1])
        return None


def _check_steal(act) -> None:
    """Another line taking the cue's act before Jack's added line plays: the game's flow wins.

    The cue's (shared) talk act is taken over by the next scripted line - Claptrap reaching the plank says 'open' over
    the tail of Jack's first ECHO, in the unmodded game too. That cut-off conversation would then run on into Jack's
    added node, which takes the act straight back and loses 'open' (user, 2026-10-06). So the node is taken out at once,
    the scripted line plays on time with its action, and Jack's reply goes in the next gap, played directly."""
    p = _pending
    if p is None or not p.get("ins") or p["jack_started"] is not None:
        return
    try:
        if act._get_address() != p["act"]:
            return
        names = _act_events(act)
    except Exception:  # noqa: BLE001
        return
    if not names or p["cue"] in names or p["ins"]["event"] in names:
        return
    _undo_insert(p["ins"])
    p["ins"] = None
    p["ended"] = p["ended"] or time.monotonic()
    unrealsdk.logging.info(f"{TAG} story: {names[:1]} took over {p['cue']}'s act; {p['reply']} leaves the conversation "
                           f"and waits for a gap")


def _undo_insert(rec) -> None:
    """Take Jack's node out again: the group as the game shipped it."""
    if rec is None:
        return
    try:
        group = unrealsdk.find_object("GearboxDialogGroup", rec["group"])
        if group is None:
            return
        links = group.OutputLinksToStructs
        for k in range(len(links) - 1, -1, -1):
            if int(links[k].FromNodeID) == rec["cue_node"] and int(links[k].ToNodeID) == rec["new_id"]:
                links.pop(k)
                break
        for k in rec["moved"]:
            if k < len(links) and int(links[k].FromNodeID) == rec["new_id"]:
                links[k].FromNodeID = rec["cue_node"]
        acts = group.TalkActs
        last = acts[len(acts) - 1] if len(acts) else None
        if last is not None and any(t.TalkAkEvent is not None and str(t.TalkAkEvent.Name).lower() == rec["event"]
                                    for t in last.TalkData):
            acts.pop(len(acts) - 1)
    except Exception:  # noqa: BLE001
        unrealsdk.logging.info(f"{TAG} story: undo failed: " + traceback.format_exc().splitlines()[-1])


def hold_tick(now: float) -> None:
    """Release the held lines one at a time once Jack is done (or the first has waited HOLD_MAX)."""
    global _releasing
    if not _held:
        return
    head = _held[0]
    overdue = now - head["since"] >= HOLD_MAX
    if (jack_talking(now) or (_pending is not None and _pending["reply"] in HOLD_REPLIES) or _talking) and not overdue:
        return
    try:
        act = unrealsdk.find_object("GearboxDialogAct_Talk", head["path"])
        mgr = _manager()
    except Exception:  # noqa: BLE001
        act = None
    if act is None:
        _held.pop(0)
        return
    if any(d is not None and d.IsActive() and d.LiveTalkAction == act for d in mgr.EventDataPool):
        # the shared act is playing another line: this one waits for it (never restarted over it)
        if now - head["since"] >= HOLD_MAX * 3:
            _held.pop(0)
            unrealsdk.logging.info(f"{TAG} story: gave up on held {head['names'][:1]}: its act stayed busy")
        return
    _held.pop(0)
    _releasing = True
    try:
        ctx = unrealsdk.find_object("GearboxDialogEventData", head["ctx"]) if head["ctx"] else None
        if ctx is not None and ctx.IsActive():
            ctx = next((d for d in mgr.EventDataPool if d is not None and not d.IsActive()), None)
        if ctx is not None and head["snap"] is not None:
            for f, v in head["snap"].items():
                try:
                    _unsnap_into(ctx, f, v)
                except Exception as e:  # noqa: BLE001
                    unrealsdk.logging.info(f"{TAG} story:   {f} not restored: {e}")
        _restore_talk_data(act, head["talk"])
        previous = mgr.CurrentEventContext
        if ctx is not None:
            mgr.CurrentEventContext = ctx            # Activate reads the event it belongs to from the manager
        try:
            act.Activate()
        finally:
            mgr.CurrentEventContext = previous
        unrealsdk.logging.info(f"{TAG} story: released {head['names'][:1]} after {now - head['since']:.1f}s "
                               f"(act now {_act_events(act)[:1]}); event now {_ctx_state(ctx)}")
    except Exception:  # noqa: BLE001
        unrealsdk.logging.info(f"{TAG} story: release of {head['names'][:1]} failed: " + traceback.format_exc().splitlines()[-1])
    finally:
        _releasing = False


def _restore_talk_data(act, talk: list) -> None:
    """Put the held line back into the (shared) act: a fresh TalkData array built from the snapshot."""
    from unrealsdk.unreal import WrappedStruct as _WrappedStruct
    arr = act.TalkData
    if not talk or len(arr) == 0:
        return
    stype = arr[0]._type
    rows = []
    for snap in talk:
        row = _WrappedStruct(stype)
        if snap[0] == "struct":
            for f, v in snap[1].items():
                try:
                    _unsnap_into(row, f, v)
                except Exception:  # noqa: BLE001
                    pass
        rows.append(row)
    act.TalkData = rows

# ---------------------------------------------------------------------------------------------------------------------
# Testing a spot without reaching it (2026-10-06): `doppelstory cue <reply>` makes the game play the reply's real cue
# line through the dialog manager - WillowDialogManager.PlayEchoDialog(event, speaker, bForcePlayAsPureEcho), which
# plays any dialog event over the ECHO radio, so the speaker need not be there. It runs the cue's own conversation, so
# Jack's added line (or the direct fallback) follows exactly as in the story. The reply's cooldown is cleared first.
#   doppelstory cues            the spots and their cue lines
#   doppelstory cue <reply>     play that spot's cue (e.g. m3, s29, regretting)
def _rule_for(reply: str):
    return next((r for r in _RULES_SRC if r[1] == reply), None)


def _cue_key(rule) -> str:
    key = rule[0][3:] if rule[0].startswith("re:") else rule[0]
    return key.replace("a?", "").replace("\\w+", "01").replace("echox?", "echo")


def _find_cue(key: str):
    """(event tag, speaker name tag) for a cue line, found among the loaded dialog data."""
    norm = re.sub(r"_(echox|echo|live)_", "_", key)
    tag = None
    for t in unrealsdk.find_all("GearboxDialogEventTag", exact=False):
        n = str(t.Name).lower()
        if n == key or re.sub(r"_(echox|echo|live)_", "_", n) == norm:
            tag = t
            if n == key:
                break
    name = None
    want = "ak_play_" + key
    for g in unrealsdk.find_all("GearboxDialogGroup", exact=False):
        try:
            for a in g.TalkActs:
                for row in a.TalkData:
                    ev = row.TalkAkEvent
                    if ev is not None and re.sub(r"_(echox|echo|live)_", "_", str(ev.Name).lower()) == "ak_play_" + norm:
                        name = row.NameTag
                        break
                if name is not None:
                    break
        except Exception:  # noqa: BLE001
            continue
        if name is not None:
            break
    return tag, name, want


def _play_cue(reply: str) -> None:
    out = unrealsdk.logging.info
    rule = _rule_for(reply)
    if rule is None:
        out(f"{TAG} story: no spot {reply!r} (doppelstory cues lists them)")
        return
    key = _cue_key(rule)
    tag, name, _ = _find_cue(key)
    if tag is None:
        out(f"{TAG} story: {key}'s dialog event is not loaded here (its map or DLC may need to be)")
        return
    _last_played.pop(reply, None)
    try:
        _manager().PlayEchoDialog(InEvent=tag, InName=name, bForcePlayAsPureEcho=True)
        out(f"{TAG} story: cue {tag.Name} played over ECHO (speaker {name.Name if name else None}) for {reply}")
    except Exception:  # noqa: BLE001
        out(f"{TAG} story: cue {key} failed: " + traceback.format_exc().splitlines()[-1])


def _list_cues() -> None:
    out = unrealsdk.logging.info
    for r in _RULES_SRC:
        out(f"{TAG}   {r[1]:14} {r[2]:8} {_cue_key(r)}")


add_command("doppelstory", _command)

ALL_HOOKS = (_on_talk_started, _on_talk_started_gbx, _on_talk_finished, _on_talk_finished_gbx, _on_ai_begin,
             _on_talk_activate, _on_willow_talk_activate)
