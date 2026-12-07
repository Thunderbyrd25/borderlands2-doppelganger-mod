"""Build the story-line map: every TPS Doppelganger line, and the BL2 spots (cue line -> reply) that fit."""
import json
import re

S = r"C:\Users\Isaac\AppData\Local\Temp\claude\c--Users-Isaac-Documents-2026-project\0faaa755-65bf-4496-bcbe-ee237f7d1ae7\scratchpad"


def load(path):
    out, src = {}, None
    for line in open(path, encoding="cp1252", errors="replace"):
        line = line.rstrip("\n")
        if line.startswith("### "):
            src = line[4:].replace(".int", "")
            continue
        if " | " not in line:
            continue
        k, t = line.split(" | ", 1)
        out[k.strip().lower()] = (k.strip(), t.strip(), src)
    return out


TPS = load(S + r"\quince_lines.txt")
BL2 = load(S + r"\bl2_lines.txt")


def tk(short):
    """TPS key from a short form: 'EP7_PT04_0110', 'EP3_0380', 'SQ:Lab19_0060', 'CT:EP1_0022'."""
    if short.startswith("SQ:"):
        cands = [k for k in TPS if k.startswith("dlc_quince_vosq_" + short[3:].lower().split("_")[0].lower()) and k.endswith(short[3:].lower().split("_", 1)[1] + "_doppelganger")]
        cands = [k for k in TPS if k.startswith(("dlc_quince_vosq_" + short[3:]).lower()) and k.endswith("_doppelganger")]
    elif short.startswith("CT:"):
        cands = [k for k in TPS if k == f"dlc_quince_vo_{short[3:]}_doppelganger".lower() and TPS[k][2] == "Ake_Quince_VOCT_Contextuals"]
    else:
        ep = short.split("_")[0]
        rest = short[len(ep) + 1:]
        if not rest.startswith("PT"):
            rest = "PT01_" + rest
        cands = [k for k in TPS if k == f"dlc_quince_vo_{ep}_{rest}_doppelganger".lower()]
    assert len(cands) == 1, (short, cands[:3])
    return cands[0]


# (where, cue key (BL2), jack line (short TPS key), fit, note)
MAIN = [
    ("Ep 1 intro: Marcus 'a container of tentacles and disappointment' (bus cinematic; Jack may not be spawned yet)", "vo_ep1_pt1_01a_live_marcus", "EP3_0320", "Maybe", "'... Tentacles?'"),
    ("Ep 2 Blindsided: Angel's first contact", "vo_ep2_pt1_01_echo_angel", "EP1_0520", "Done", "Live: cue on any Ak_Play_VO_Ep2_Pt1_*_echo_Angel"),
    ("Ep 2: Claptrap 'Onward, seeing-eye minion!'", "vo_ep2_pt1_23_echox_claptrap", "EP5_1757", "Good", "'put a sock in it already!'"),
    ("Ep 2: Claptrap 'Just eat my minion! I'm nowhere near as chewy!'", "vo_ep2_pt2_15_live_claptrap", "EP7_0330", "Strong", "TPS: the Claptrap he loses it with"),
    ("Ep 2: Claptrap insults you once his eye is back", "vo_ep2_pt1_51n_echox_claptrap", "EP7_0600", "Good", "TPS: he loses patience with a Claptrap"),
    ("Ep 2: Claptrap 'Minion, what have you DONE?! ...SCREW those guys!'", "vo_ep2_pt3_20_live_claptrap", "SQ:CleanupCrew_0090", "Strong", ""),
    ("Ep 2: Jack's first ECHO ('Hey, kiddo. Jack here.')", "vo_ep2_pt3_21_echo_jack", "EP8_0400", "Strong", "He answers his boss"),
    ("Ep 2: Claptrap's locked gate", "vo_ep2_pt3_25_echox_claptrap", "EP7_0210", "Strong", "TPS: the Claptrap that opens doors"),
    ("Ep 2: 'Butt Stallion says hello.'", "vo_ep2_pt4_11a_echo_jack", "EP6_0770", "Strong", ""),
    ("Ep 3: Jack envies bandits' 'good looks'", "vo_ep3_pt4_01_echo_jack", "EP1_1090", "Good", "TPS: Jack flirting with his own face"),
    ("Ep 3: Jack 'Hey, y'like my speech? I was lying...'", "vo_ep3_pt4_11_echo_jack", "SQ:IceScreams_0040", "Good", ""),
    ("Ep 4: Scooter 'is you Hyperion? ...robots and you eat metal'", "vo_ep4_pt4_10_live_scooter", "EP7_PT04_0120", "Strong", "He is Hyperion"),
    ("Ep 5: Moxxi greets you in her bar", "vo_ep5_pt1_04_echox_moxxi", "EP3_0380", "Strong", "Said to Moxxi in TPS; Jack's ex in both games"),
    ("Ep 6: Jack 'clean up this planet... kill bandits'", "vo_ep6_pt4_07_echo_jack", "EP2_0553", "Strong", "'you've already, like, killed a WHOLE bunch of people'"),
    ("Ep 6: Jack 'I'm smarter than you!'", "vo_ep6_pt3_03_echo_jack", "SQ:NovaNoProblem_0020", "Good", ""),
    ("Ep 7: Tiny Tina 'Oh haiiii!'", "vo_ep7_pt3_03a_echox_tinytina", "EP5_0415", "Strong", ""),
    ("Ep 7: Wilhelm 'This is gonna hurt!'", "vo_ep7_pt3_22_live_wilhelm", "EP7_PT05_0001", "Good", ""),
    ("Ep 8: Jack 'I shot ONE baby!'", "vo_ep8_pt2_08_echo_jack", "EP7_PT05_0020", "Strong", "Under his breath: 'You psychopath.'"),
    ("Ep 8: Jack 'A flying city?' (Sanctuary in the sky)", "vo_ep8_pt3_07_echo_jack", "EP1_1091", "Strong", "Afraid of heights"),
    ("Ep 8: Jack 'Angel's working for me.'", "vo_ep8_pt4_11b_echo_jack", "EP3_0760", "Good", ""),
    ("Ep 9: Jack 'I poisoned him before you guys fought' (Wilhelm)", "vo_ep9_pt1_01c_echo_jack", "SQ:NishaEcho_0050", "Strong", "'Wow. That got dark.'"),
    ("Ep 9: Jack 'you're kinda pissing me off here, kiddo'", "vo_ep9_pt1_01d_echo_jack", "EP3_0020", "Strong", "Bleeped in the subtitle"),
    ("Ep 9: Jack 'Send in the constructors!'", "vo_ep9_pt2_44_echo_jack", "EP4_0872", "Good", "'this guy just doesn't give up!'"),
    ("Ep 9: Jack 'you're really going to disappoint me'", "vo_ep9_pt2_45_echo_jack", "EP9_0060", "Good", "'That's what worries me.'"),
    ("Ep 10 Wildlife Preserve: Mordecai on Jack's slag experiments", "vo_ep10_pt4_09_echox_mordecai", "EP7_PT04_0124", "Good", "'Physically, if not morally.'"),
    ("Ep 10: Roland 'I'm sorry about Bloodwing, soldier'", "vo_ep10_pt3_17a_echo_roland", "EP7_PT03_0320", "Good", "'Oh, no.'"),
    ("Ep 11 Thousand Cuts: Brick 'did you see that guy's face melt?!'", "vo_ep11_pt1_22_echox_brick", "EP6_0200", "Good", ""),
    ("Ep 12: Angel 'one of the body doubles Jack uses'", "vo_ep12_pt2_01_echo_angel", "EP2_0710", "Strong", "He is one"),
    ("Ep 12: the other double 'nearly as good as intercourse'", "vo_ep12_pt2_05_live_jacksdouble", "EP6_0422", "Strong", ""),
    ("Ep 12: Angel 'you've got Jack's bio-data'", "vo_ep12_pt2_07_echo_angel", "SQ:JackDoubleEcho_0490", "Good", "'STILL haven't gotten paid'"),
    ("Ep 12: Opportunity kiosk 'pleasure palace... life-sized likeness'", "vo_ep12_pt3_09_echox_jack", "SQ:FollowHeart_0190", "Good", "'Wasn't that supposed to be a picture of me?'"),
    ("Ep 12: Opportunity kiosk 'littering is punishable by death'", "vo_ep12_pt3_11_echox_jack", "EP8_0360", "Strong", ""),
    ("Ep 12: Angel 'you will speak in Jack's voice' (voice modulator)", "vo_ep12_pt3_20_echo_angel", "CT:EP1_PT01_0022", "Strong", "He already has one; the BL2 VH-line slot (vo_ep12_pt3_25-32) has nothing for Gaige-based classes"),
    ("Ep 12: Jack 'Do you see that shining city?'", "vo_ep12_pt3_33_echo_jack", "EP6_0680", "Good", "'THIS is what we're building?'"),
    ("Ep 13: Jack's Tannis torture story", "vo_ep13_pt2_14_echo_jack", "EP7_PT04_0110", "Strong", "Tannis is a scientist"),
    ("Ep 13: Jack 'You get the hell away from MY DAUGHTER!'", "vo_ep13_pt3_06_live_jack", "EP9_0200", "Strong", "'Huh. That's... wow.'"),
    ("Ep 13: Jack 'He's not coming back. You killed my little girl.'", "vo_ep13_pt4_05_live_jack", "EP7_PT03_0320", "Strong", "'Oh, no.' (Roland and Angel); keep it quiet after"),
    ("Ep 17: Jack 'You don't stand a chance against my Warrior!'", "vo_ep17_pt6_49_echox_jack", "EP6_1235", "Strong", "'fighting now! Fighting!'"),
    ("Ep 17: the Warrior dies ('practically a GOD!')", "vo_ep17_pt6_56_echox_jack", "EP9_0380", "Good", "'Woah.'"),
    ("Ep 17: Lilith 'Hey, hero.'", "vo_ep17_pt6_68_echox_lilith", "SQ:Lab19_0060", "Good", "'Yeah! Go me.'"),
    ("Ep 17: Lilith 'Either you kill Jack, or I'll kill him for you.'", "vo_ep17_pt7_01_live_lilith", "EP8_0670", "Strong", "'I'm not you, Jack.' The best line in the set"),
    ("Ep 17: you shoot Jack (Lilith 'Heh. Nice shot.')", "vo_ep17_pt7_07_live_lilith", "EP9_0110", "Good", ""),
    ("Ep 17: Lilith shoots Jack ('This is for Roland, asshole.')", "vo_ep17_pt7_05_live_lilith", "EP6_1191", "Good", "'Um. I guess it's for the best.'"),
]
SIDE = [
    ("Medical Mystery / Zed's creature parts: 'I'm a ''doctor''.'", "vosq_monstermp3_02_echox_zed", "SQ:RocketSurgery_0310", "Strong", ""),
    ("Shoot This Guy in the Face", "vosq_shootinface_01_live_shootyface", "SQ:Zapped3_0044", "Strong", "'Do go on, loud guy.'"),
    ("Out of Body Experience: Loader 1340 '...Also, die.'", "vosq_oobe_02_echox_loader1340", "SQ:AnOfficer_0060", "Strong", "'Stupid insane computer'"),
    ("A Real Boy: Mal wants to be human", "vosq_boyclothes_01_live_mal", "SQ:FragtrapEcho_0270", "Strong", ""),
    ("A Real Boy: 'Once I've murdered you, I will truly be a human being!'", "vosq_boyhuman_02_live_mal", "SQ:Eradicate_0100", "Good", ""),
    ("Positive Self Image? no - Cold Shoulder: Scooter's 'distantly related' girlfriend", "vosq_coldshoulder_01_echox_scooter", "SQ:FollowHeart_0200", "Strong", ""),
    ("Swallowed Whole: Scooter's 'brother-uncle'", "vosq_swallowed_02_echo_scooter", "SQ:FollowHeart_0220", "Good", ""),
    ("Hungry Like the Skag: the wounded skag pup", "vosq_hungryscagp1_01_echo_scooter", "SQ:FollowHeart_0160", "Strong", ""),
    ("Poetic License: a bandit hung from his tombstone", "vosq_poeticlicense_04_echo_scooter", "SQ:NishaEcho_0050", "Strong", "'Wow. That got dark.'"),
    ("Poetic License: Scooter's poem played to Daisy", "vosq_poeticlicense_09_echo_scooter", "SQ:TalesFromElpis_0030", "Good", "'It was... nice!'"),
    ("Poetic License: Scooter 'So, what'd she think?'", "vosq_poeticlicense_11_echo_scooter", "SQ:DontShootThe_0050", "Strong", "'I'm sorry, but... uhh, she's dead.'"),
    ("The Name Game: 'I shall call them primal beasts!'", "vosq_namegame_02_echo_hammerlock", "SQ:IceScreams_0080", "Strong", "'a reaaaaally crappy band name'"),
    ("The Name Game: 'Bonerfart.'", "vosq_namegame_05_echo_hammerlock", "EP2_0551", "Good", "'Hee-hee!'"),
    ("Bad Hair Day: Hammerlock's hat", "vosq_badhairday_01_echox_hammerlock", "SQ:TheDon_0100", "Good", ""),
    ("Safe and Sound? no - Hammerlock 'Take my hand.' (Old Slappy)", "vosq_oldslappy_01a_echox_hammerlock", "EP7_PT02_0340", "Strong", "'Do you know HOW hands work?'"),
    ("Symbiosis: a midget riding a bullymong", "vosq_symbiosis_02_echo_hammerlock", "SQ:RoughLove_0300", "Strong", "'Diff'rent strokes'"),
    ("The Bane: Marcus 'it's cursed'", "vosq_thebane_03_echox_marcus", "SQ:LastRequests_0010", "Strong", "'what's the worst that could happen?'"),
    ("Rock, Paper, Genocide: 'try out the fire weapon first'", "vosq_rockpapergeno_02_live_marcus", "EP2_0330", "Strong", "'That gonna burn me or anything?'"),
    ("Customer Service: Marcus's mailed-out offers", "vosq_customerservice_01_echox_marcus", "SQ:FollowHeart_0060", "Strong", "'Got a package for you'"),
    ("Neither Rain nor Sleet nor Skags: 'Too slow!'", "vosq_neitherrain_02_echo_lancescapelli", "SQ:ChalRace_0010", "Good", "'Jack be quick!'"),
    ("No Hard Feelings: Will the Bandit 'TRAP!'", "vosq_nohardfeel_02_echo_willthebandit", "SQ:ChalLoose_0010", "Strong", "'that was dumb, that was dumb'"),
    ("Claptrap's Birthday Bash: 'pizza and sparkling wigglers'", "vosq_claptrapbirthday_06_echox_claptrap", "SQ:ToTheMoon_0071", "Strong", "'Oh hey, a pizza party!'"),
    ("Claptrap's Birthday Bash: 'you enjoying the party?'", "vosq_claptrapbirthday_12_echox_claptrap", "SQ:ChalRobot_0010", "Strong", "'is this dancing?'"),
    ("Claptrap's Birthday Bash: 'pizza's kinda cold. Sorry 'bout that.'", "vosq_claptrapbirthday_14_echox_claptrap", "EP7_PT02_0030", "Good", "'Stop saying you're sorry, kid.'"),
    ("Claptrap's Secret Stash: the stash 'fell apart'", "vosq_claptrapstash_03_echox_claptrap", "EP7_PT02_0550", "Good", "'No loot? ...this place sucks.'"),
    ("Splinter Group: Tannis's pizza lure", "vosq_splintergroup_01a_echox_patriciatannis", "SQ:ToTheMoon_0071", "Strong", "'Oh hey, a pizza party!'"),
    ("Doctor's Orders: Jack 'let's say we start that test?'", "vosq_docorders_02_echo_jack", "SQ:Lab19_0040", "Good", ""),
    ("The Pretty Good Train Robbery: Tina 'high explosives'", "vosq_prettytrainrob_01_echo_tinytina", "SQ:WipingTheSlate_0145", "Strong", "'am I insured for explosive damage?'"),
    ("Breaking the Bank: Brick 'blow stuff up... get paid'", "vosq_breakingthebank_01_echox_brick", "SQ:YouAskHowHigh_0090", "Strong", "'blood rainbow'"),
    ("Enkindling: 'Time to sacrifice HEATHENS'", "vosq_enkinding_01_live_incineratorclayton", "SQ:RoughLove_0160", "Strong", "'NOT murdering these people?'"),
    ("Lighting the Match: 'demanded another sacrifice!'", "vosq_lightningmatch_01_live_incineratorclayton", "SQ:CleanupCrew_0090", "Good", "'You're nuts!'"),
    ("Hell Hath No Fury: Moxxi dumped Jack", "vosq_hellhath_01_echox_moxxi", "EP7_PT05_1476", "Good", "'Welp, blew my chances with her.'"),
    ("Home Movies: Moxxi's camera", "vosq_homemovies_02_live_moxxi", "SQ:Mementos_0020", "Good", "'draw Jack lookin' pretty'"),
    ("Kai's Korner (The Chosen One)", "vosq_chosenone_02_echo_kai", "SQ:Rocketeering_0221", "Good", "'everyone's a musician'"),
    ("Hyperion Contract 873", "vosq_hypcontract873_01_echo_hyperionfemale", "SQ:JackDoubleEcho_0490", "Strong", "'STILL haven't gotten paid'"),
    ("Kill Yo'Self: Jack will pay you to kill yourself", "vosq_killyourself_01_echo_jack", "SQ:LastRequests_0060", "Strong", "'You're a dick. Sorry.'"),
    ("Hyperion Slaughter? no - Grandma's house: 'still gonna kill ya, though'", "vosq_grandmashouse_05_echo_jack", "SQ:CleanupCrew_0240", "Strong", "'Sure. Asshole.'"),
    ("Uncle Teddy: Hyperion robbed my uncle", "vosq_uncleted_01_echo_una", "SQ:IllNeverJoinYou_0080", "Strong", "'Hyperion's the BEST!'"),
    ("This Just In: Hyperion's newscast", "vosq_thisjustin_02_live_hunterhellquist", "EP3_0760", "Good", ""),
    ("Written by the Victor: the Hall of History tour", "vosq_writenvictor_02_live_misterblake", "SQ:LawnmowerJack_0080", "Strong", "'Why are we the best?'"),
    ("Statuesque: Jack's propaganda statues", "vosq_statuesque_01_echox_claptrap", "SQ:FollowHeart_0190", "Good", ""),
    ("You Don't Know Jack: 'know more about the man you're killing'", "vosq_youdontknow_01_echox_mordecai", "SQ:LawnmowerJack_0130", "Strong", "'Describe our childhood.'"),
    ("You Don't Know Jack: Moorin brings up Jack's wife", "vosq_youdontknow_02_live_moorin", "SQ:LawnmowerJack_0110", "Strong", "'Do we have any family? A wife? Children?'"),
    ("You Don't Know Jack: Jack strangles Moorin", "vosq_youdontknow_05_live_jack", "SQ:NishaEcho_0050", "Good", ""),
    ("The Overlooked / Free Wilhelm? no - Free Willy: kill the Hyperion engineers", "vosq_freewilly_01_echox_mordecai", "EP7_PT04_0124", "Good", ""),
    ("Helena Pierce's audio logs", "vosq_jackhere_02_echox_hammerlock", "SQ:JackDoubleEcho_0020", "Good", "'shouldn't that stuff be, like... hidden?'"),
    ("Taggart's journal (Stalker of Stalkers)", "vosq_stalkstalk_02_echo_taggartthehuntsman", "SQ:TalesFromElpis_0110", "Good", ""),
    ("Danger Zone: 'I'm in the danger zone, man!'", "vosq_closemissiles_01_echox_loggins", "SQ:EggBox_0020", "Strong", "'References! We're all in on it!'"),
    ("Easter egg: 'What's in the BOX?!'", "voee_seven_01_echo_jack", "SQ:ToTheMoon_0060", "Good", "'Oh. Wonder what THIS does.'"),
    ("The Lost Treasure? no - Ulysses wants a lunar supply beacon", "vosq_theescape_02_echox_ulysses", "SQ:ToTheMoon_0030", "Strong", "'jump into a Moonshot Cannon'"),
    ("Minecart Mischief: escorting the rock chunk", "vosq_minecart_01_echo_harchek", "SQ:FreshAir_0040", "Good", "'So... that was it?' (better on its end)"),
    ("Clan War: Ellie 'Hey, cutie! Got a job for ya.'", "vosq_famfuedwar_00_echo_ellie", "EP2_0180", "Strong", "'The name's Jack... babe.'"),
    ("Stalker of Stalkers: Hammerlock on the stalkers", "vosq_stalkstalk_01_echox_sirhammerlock", "EP7_PT02_0011", "Good", "'these things can go invisible?'"),
    ("In Memoriam: Lilith faked her death", "vosq_inmemor_01_echox_lilith", "SQ:FollowHeart_0240", "Good", "'Huh.'"),
    ("Note for Self-Esteem? no - Crank 'SPEAK WORDS, GUN MAN.'", "vosq_noteforself_01_echo_crankthegoliath", "SQ:AnOfficer_0300", "Good", "'What're you talking about?!'"),
]
# not answers to a line: a moment the mod would have to detect some other way
CONTEXT = [
    ("A long drop or a jumping puzzle (Hero's Pass, the Fridge, Sanctuary's edge)", "SQ:ChalHill_0010"),
    ("Jumping into deep water", "SQ:ChalDive_0010"),
    ("Entering a cave area for the first time (Caustic Caverns, Tundra Express)", "SQ:ChalCave_0010"),
    ("Turning in a mission", "SQ:ChalFiler_0010"),
    ("A melee kill / a three-kill streak", "SQ:ChalHook_0010"),
    ("Opening a chest that turns out empty", "EP7_PT02_0550"),
    ("A fast-travel or a teleport", "SQ:LandAmongStars_0060"),
    ("Sliding down / a big jump in a vehicle", "SQ:ChalWhee_0010"),
]

# the cleaned labels
for lst in (MAIN, SIDE):
    for i, row in enumerate(lst):
        where = re.sub(r"^.*? no - ", "", row[0])
        lst[i] = (where,) + row[1:]


def spot(row, area, n):
    where, cue, jack, fit, note = row
    assert cue.lower() in BL2, cue
    k = tk(jack)
    return {"id": f"{area}{n}", "area": area, "where": where, "cue": BL2[cue.lower()][0], "cue_event": "Ak_Play_" + BL2[cue.lower()][0],
            "cue_text": BL2[cue.lower()][1], "jack": TPS[k][0], "jack_text": TPS[k][1], "jack_file": TPS[k][2], "fit": fit, "note": note}


spots = [spot(r, "M", i + 1) for i, r in enumerate(MAIN)] + [spot(r, "S", i + 1) for i, r in enumerate(SIDE)]
context = [{"where": w, "jack": TPS[tk(j)][0], "jack_text": TPS[tk(j)][1], "jack_file": TPS[tk(j)][2]} for w, j in CONTEXT]
used = {}
for s in spots:
    used.setdefault(s["jack"].lower(), []).append(s["id"])
for i, c in enumerate(context):
    used.setdefault(c["jack"].lower(), []).append(f"C{i + 1}")
lines = [(k, v) for k, v in TPS.items() if k.endswith("_doppelganger") and v[1].strip()]
TPS_ONLY = """EP1_1000 EP1_1130 EP2_0210 EP2_0280 EP2_0430 EP2_0760 EP3_0270 EP3_0450 EP3_0580 EP3_0910 EP3_1000 EP4_0440 EP4_0454
EP4_0650 EP4_0681 EP4_1350 EP5_1020 EP5_1610 EP6_1330 EP7_0082 EP7_0191 EP7_0405 EP7_0700 EP7_PT02_0013 EP7_PT02_0230
EP7_PT02_0450 EP7_PT03_0120 EP7_PT05_0052 EP7_PT05_0080 EP7_PT05_0261 EP7_PT05_0360 EP7_PT05_1400 EP7_PT05_1480 EP8_0192
EP8_0210 EP8_0340 EP8_0611 EP8_0613 EP9_0080 EP9_0272 EP9_0360 EP1_0490 SQ:AnotherPickle_0111 SQ:AthenaEcho_0050
SQ:BoardingParty_0030 SQ:Grinders_0041a SQ:Grinders_0110 SQ:PickingPieces_0010 SQ:PopRacing_0010 SQ:PopRacing_0081
SQ:RedThenDead_0010 SQ:RoughLove_0020 SQ:RoughLove_0050 SQ:RoughLove_0110 SQ:RoughLove_0200 SQ:SpaceSlam_0020 SQ:SpaceSlam_0050
SQ:SpaceSlam_0060 SQ:SpaceSlam_0100 SQ:TheseAreTheBots_0105 SQ:VoiceOver_0010 SQ:VoiceOver_0101 SQ:VoiceOver_0102
SQ:VoiceOver_0110 SQ:Wherefore_0031 SQ:Wherefore_0033 SQ:Wherefore_0038 SQ:WipingTheSlate_0010 SQ:YouAskHowHigh_0170
SQ:Eradicate_0130 SQ:Eradicate_0150 SQ:InfiniteLoop_0060 SQ:NishaEcho_0010 SQ:WilhelmEcho_0060""".split()
tps_only = set()
for short in TPS_ONLY:
    if short.startswith("EP1_0490"):
        short = "EP1_0490"
    tps_only.add(tk(short))
print(f"{len(spots)} spots ({len(MAIN)} main, {len(SIDE)} side), {len(context)} contextual; {len(lines)} lines, {len(used)} used")
unused = [(k, v) for k, v in lines if k not in used]
open(S + r"\unused_lines.txt", "w", encoding="utf-8").write("\n".join(f"{v[0]} | {v[1]}" for k, v in unused))
print(len(unused), "unused")
FILES = {"Ake_Quince_VO_Episode_0%d" % n: f"Story, episode {n}" for n in range(1, 10)}
FILES.update({"Ake_Quince_VOSQ_Sidequests": "Side quests", "Ake_Quince_VOCT_Contextuals": "Contextual (intro)"})
all_lines = []
for k, v in sorted(TPS.items(), key=lambda kv: (list(FILES).index(kv[1][2]) if kv[1][2] in FILES else 99, kv[0])):
    if not (k.endswith("_doppelganger") and v[1].strip()):
        continue
    status = "placed" if k in used else ("tps" if k in tps_only else "reusable")
    all_lines.append({"key": v[0], "text": v[1], "file": FILES.get(v[2], v[2]), "status": status, "spots": used.get(k, [])})
json.dump({"spots": spots, "context": context, "lines": all_lines}, open(S + r"\story_map.json", "w", encoding="utf-8"), indent=1)
print({st: sum(1 for l in all_lines if l["status"] == st) for st in ("placed", "reusable", "tps")})
