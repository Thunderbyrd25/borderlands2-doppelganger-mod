# Customization unlock sources: Gaige (BL2) vs Jack (TPS)

Mined 2026-09-16 from the cooked packages (`upk_find_refs.py`, scratch `unlocks/parse_sources.py`): every `GD_CustomItemPools_MainGame.Rewards.*` pool is a `KeyedItemPoolDefinition` whose `Key` the class id's `CharacterCustomizations[].ItemPoolKey` must match (Gaige 300..380; TPS numbers its own set 0..77). The engine rolls the class's `CustomizationItemPool` in place of the empty generic pool, so Jack's items have to sit on BL2's keys; this table is the choice of which. Rows marked `-- none` are keys nothing in BL2 drops (promo/SHiFT packs).

## 0. Decisions (approved 2026-09-16; the build reads `UNLOCKS` / `SLOT_MACHINE` / `DEFAULT_UNLOCKED` in `build_customs.py`)

- Shared pools: Jack's item on the same BL2 key and source (section 1), Gearbox excepted (below).
- Heads: Frost -> Head1 (action-skill-kills challenge), One-Eyed -> Head6 (Symbiosis), And Jill -> Head7 (Statuesque),
  Hit the Road -> Head9 (In Memoriam), A Dull Boy -> Head8 (Henry), Could Eat No Fat -> Head2 (BNK-3R),
  Handsome -> Handsome (the Warrior), Of All Trades -> Head3 (the Warrior, Smagal), The Ripper -> Head5 (Terramorphous).
- Vault Hunter Prime -> Borderlands1Skin (BL1 loyalty), Vault Hunter Resplendent -> MinecraftSkins (Creepers),
  Snick-It Whites -> SageSkin 801 (Hammerlock's rare-spawns mission).
- No BL2 source but a TPS one (Leader of Men, The Monster, Pretty as a Picture, Dahl NCO, Sophistication by Maliwan):
  the slot machines' skin pool, added at map load for Jack (`customs.patch_slot_machine`).
- No source in either game -> unlocked from the start, like TPS's pack bonuses: Jacked Up, And Broke His Crown,
  Gearbox and the eighteen F/G/H colour skins (`customs.ensure_defaults_unlocked`).
- TPS's DLC set (Claptastic Voyage = Marigold, Holodome = Petunia, Lady Hammerlock pack = Crocus; 7 heads, 21 skins)
  on BL2's DLC keys. Heads: Jack Frost -> AlliumXmasHeads 1703 (the Snowman, 'How Marcus Saved Mercenary Day'),
  Second Helpings -> AlliumTGHeads 1701 (the Wattle Gobbler), Troll Face -> FlaxPumpkinHeads 1601 ('The Bloody
  Harvest'), Guardian Plastic Surgery -> LobeliaHead 1400 (Digistruct Peak), Beardy Double -> OrchidHeads 600 ('X Marks
  the Spot'), Mask of the Trickster -> IrisHeads 700 (Torgue token vendor), Rhys's Rage -> SageHead 800 ('The Fall
  of Nakayama'). Skins, several per farmable boss key (the pool rolls one): Snowman/Xmas 1702 = Rantaclaus,
  The Spirit of Regret, It's Party Time!; Wattle Gobbler 1700 = Double Stuffed, Pleasin' Green, Smooth CEO; Wedding
  Day boss 1801 = Narcissus, Regretful in Pink, Flowers for the Widows; Son of Crawmerax 1800 = Never Say Dye,
  Dopplechaun, Workin' Duds, Contradistinction; Tina's dice chests 1201 = Your Royalness, Dirk Claymore, Show and
  Tale, Don't Trust Manufacturers, Privilege in Check; Digistruct Peak 1401 = Eridian Loaned; FlaxSkins 1600 = Trick
  or Cry (the user confirms Bloody Harvest hands out a skin; no BL2 object references the key by import); Dia de El
  Jacko moved to the Wedding Day key 1801 (user, 2026-09-17). Free for later: AsterHead 1200 (dice chests), NasturtiumVdayHeads 1803, NasturtiumEasterHeads 1802
  (candidates for other Vault Hunters' full-cover headhunter heads, if they can be re-rigged onto Jack).
  Nasturtium's "Easter" content is Son of Crawmerax; Peony has keys but no maps in this install.
- Other Vault Hunters' full-cover heads, re-used on Jack (same male head rig), each on the key every other class
  gets it from: O'-Lantern (Axton's Out of Your Gourd) -> FlaxPumpkinHeads 1601 ('The Bloody Harvest'), Crustacean
  (Axton's To The Max) -> NasturtiumEasterHeads 1802 (Son of Crawmerax), Head Case (Axton's own Wedding Day skull,
  `CD_Soldier_Head_SoldierVday_SF`) -> NasturtiumVdayHeads 1803 (Wedding Day Massacre). Troll Face therefore -> AsterHead 1200 (Tina's dice chests).
  Until 2026-09-21 the Wedding Day head was Head of Hyperion (Axton's Ex-Axton from the Gardenia01 SHiFT pack); the user
  preferred the skull, and its profile index had collided with a skin's.
- Revised 2026-09-16 (user): Beardy Double -> OrchidHeads 600 ('X Marks the Spot'), Mask of the Trickster ->
  IrisHeads 700 (Torgue token vendor), Rhys's Rage -> SageHead 800 ('The Fall of Nakayama').

## 1. Pools both games share (Jack's TPS item lands on the same BL2 source)

| BL2 pool | key | BL2 source | Jack's item |
|---|---|---|---|
| BanditCommon | 300 | vending machine featured slot | Scav Rustbukkit (Skin_BanditA) |
| BanditUncommon | 301 | challenge 'Marauder? I Hardly Know 'Er!' (kill marauders) | Scav Oxidyze (Skin_BanditB) |
| BanditEpic | 302 | challenge 'Knee-Deep in Brass' (rounds fired) | Scav Skorch (Skin_BanditC) |
| Black | 303 | the Four Assassins (Southpaw Steam & Power) | Dark Machinations (Skin_BlackA) |
| BluePattern | 304 | challenge 'This Is No Time for Lazy!' (co-op revives) | True Blue (Skin_BlueA) |
| BlueBoldAccent | 305 | challenge 'Longshot' (sniper kills) | Blueglass (Skin_BlueB) |
| BlueNinja | 306 | Son of Mothrakk | Blue in the Face (Skin_BlueC) |
| BluePale | 307 | challenge 'Fisticuffs!' (melee kills) | The Pale (Skin_BlueD) |
| BlueBold | 308 | challenge 'Open Pandora's Boxes' (open lootables) | The Bold (Skin_BlueE) |
| CyanPattern | 309 | stalkers (Pool_StalkerSkin) | Aquatic Adventures (Skin_CyanA) |
| CyanBoldAccent | 310 |; none in BL2 (promo/SHiFT only) | Leader of Men (Skin_CyanB) |
| CyanNinja | 311 | Dukino's Mom | Cyan Ya Dig It (Skin_CyanC) |
| CyanPale | 312 | mission 'The Overlooked: Medicine Man' | Jack-Ice (Skin_CyanD) |
| CyanBold | 313 | challenge 'Aggravated Assault' (AR kills) | Icebreaker (Skin_CyanE) |
| DahlCommon | 314 | vending machine featured slot | Dahl Fatigues (Skin_DahlA) |
| DahlUncommon | 315 |; none in BL2 (promo/SHiFT only) | Dahl NCO (Skin_DahlB) |
| DahlEpic | 316 | challenge 'Crouching Tiger, Hidden Assault Rifle'; Hector's death (DLC6) | Dahl Stencil (Skin_DahlC) |
| Gearbox | 317 |; none in BL2 (promo/SHiFT only) | Gearbox (Skin_Gearbox) |
| Gray | 318 | challenge 'Not Full of Monkeys' (barrel kills) | Smoke You (Skin_GrayA) |
| GreenPattern | 319 | mission 'The Cold Shoulder' | Envious (Skin_GreenA) |
| GreenBoldAccent | 320 | challenge 'Whaddaya Buyin'?' (buy with Eridium) | Inexperienced (Skin_GreenB) |
| GreenNinja | 321 |; none in BL2 (promo/SHiFT only) | The Monster (Skin_GreenC) |
| GreenPale | 322 | challenge 'Super Novas' (nova kills) | Snake (Skin_GreenD) |
| GreenBold | 323 | challenge 'It's Not Easy Looting Green' | Green-Eyed Jack (Skin_GreenE) |
| HyperionCommon | 324 | vending machine featured slot | Hyperion Boldness (Skin_HyperionA) |
| HyperionUncommon | 325 | challenge 'Load and Lock' (kill loaders) | Hyperion Courage (Skin_HyperionB) |
| HyperionEpic | 326 | challenge 'Eviscerated' (sniper kills on full shields) | Hyperion Defender (Skin_HyperionC) |
| JakobsCommon | 327 | vending machine featured slot | Jakobs Values (Skin_JakobsA) |
| JakobsUncommon | 328 | mission 'Capture the Flags' | Jakobs Ideals (Skin_JakobsB) |
| JakobsEpic | 329 | challenge 'Quickdraw' (pistol quickshot kills) | Jakobs Quality (Skin_JakobsC) |
| MaliwanCommon | 330 | vending machine featured slot | Spirit by Maliwan (Skin_MaliwanA) |
| MaliwanUncommon | 331 |; none in BL2 (promo/SHiFT only) | Sophistication by Maliwan (Skin_MaliwanB) |
| MaliwanEpic | 332 | challenge 'I Just Want to Set the World on Fire' (fire DOT) | Solace by Maliwan (Skin_MaliwanC) |
| OrangePattern | 333 | Captain Flynt | Red Yellow Dead Fellow (Skin_OrangeA) |
| OrangeBoldAccent | 334 | challenge 'Pull the Pin' (grenade kills) | Vitamin Kill (Skin_OrangeB) |
| OrangeNinja | 335 | King Mong | Juicy (Skin_OrangeC) |
| OrangePale | 336 | challenge 'For the Hoard!' (money saved) | Peel the Flesh (Skin_OrangeD) |
| OrangeBold | 337 | challenge 'The Killer' (pistol kills) | Burst (Skin_OrangeE) |
| PinkPandoracorn | 338 | challenges 'JEEEEENKINSSSSSS!!!' / 'Nothing Rhymes with Orange' | Neon Badass (Skin_PinkA) |
| PinkPale | 339 |; none in BL2 (promo/SHiFT only) | Pretty as a Picture (Skin_PinkB) |
| PinkNinja | 340 | Vermivorous | Flushed With Cash (Skin_PinkC) |
| PinkBold | 341 | Terramorphous | Loud Bright and Deadly (Skin_PinkD) |
| PurplePale | 342 | mission 'No Vacancy' | Royalty (Skin_PurpleA) |
| PurpleBold | 343 | challenge 'Badass Bingo' (second wind from badass) | King Jack (Skin_PurpleB) |
| PurpleNinja | 344 | mission 'To Grandmother's House We Go' | Violet and Violent (Skin_PurpleC) |
| PurpleDark | 345 | skags (Pool_SkagSkin) | Purple Darkness (Skin_PurpleD) |
| RedPattern | 346 | spiderants (Pool_SpiderantSkin) | Blood Moon (Skin_RedA) |
| RedBoldAccent | 347 | challenge 'Hail of Bullets' (SMG kills) | Red Eye (Skin_RedB) |
| RedNinja | 348 | Chubbies/Tubbies | Blood on the Lapel (Skin_RedC) |
| RedPale | 349 | challenge 'EXPLOOOOOSIONS!' (MIRV kills) | Donor (Skin_RedD) |
| RedBold | 350 | challenge 'Rocket and Roll' (launcher kills) | Blood Money (Skin_RedE) |
| TedioreCommon | 351 | vending machine featured slot | Tediore Economical (Skin_TedioreA) |
| TedioreUncommon | 352 | slot machines | Tediore After Market (Skin_TedioreB) |
| TedioreEpic | 353 | challenge 'Boomerbang' (Tediore reload kills) | Tediore Top Shelf (Skin_TedioreC) |
| TorgueCommon | 354 | vending machine featured slot; Torgue token vendor (DLC2) | Torgue Nitrous (Skin_TorgueA) |
| TorgueUncommon | 355 | challenge 'Boom.' (explosive kills); Torgue token vendor | Torgue Blast Point (Skin_TorgueB) |
| TorgueEpic | 356 | challenge 'Catch-a-Rocket!' (launcher direct hits); Torgue token vendor | Torgue Shock Front (Skin_TorgueC) |
| VladofCommon | 357 | vending machine featured slot | Vladof Worker (Skin_VladofA) |
| VladofUncommon | 358 | slot machines | Vladof Hammer (Skin_VladofB) |
| VladofEpic | 359 | challenge 'Ammo Eater' (absorb shields) | Vladof Comradeship (Skin_VladofC) |
| White | 360 | threshers (Pool_ThresherSkin) | Pale Shooter (Skin_WhiteA) |
| YellowPattern | 361 | Saturn (Pool_Talos, Arid Nexus - Boneyard) | It POPS Better (Skin_YellowA) |
| YellowBoldAccent | 362 | mission 'Shielded Favors' | Coward in the Making (Skin_YellowB) |
| YellowNinja | 363 | Ultimate Badass Varkid | Buzz Buzz (Skin_YellowC) |
| YellowPale | 364 | challenge 'Blue Sparks' (power-slide kills) | Yell It Out (Skin_YellowD) |
| YellowBold | 365 | challenge 'Shotgun!' (shotgun kills) | Yellowheart (Skin_YellowE) |

## 2. Jack-only drop items that need a BL2 home

| TPS pool | Jack's item | TPS source | proposed BL2 key |
|---|---|---|---|
| Head003 | One-Eyed (Head_Jack003) | mission 'The Voyage of Captain Chef' | Head6 (mission 'Symbiosis') |
| Head004 | And Jill (Head_Jack002) | mission 'Cleanliness Uprising' | Head7 (mission 'Statuesque') |
| Head005 | Frost (Head_Jack005) | challenge (kills while airborne) | Head1 (challenge '...To Pay the Bills') |
| Head006 | Hit the Road (Head_Jack006) | Kelly (unique scav) | Head9 (mission 'In Memoriam') or Head10 (any badass) |
| Head007 | A Dull Boy (Head_Jack007) | The Bosun | Head8 (Henry) |
| Head008 | Could Eat No Fat (Head_Jack008) | Felicity / Bug (proto warbot) | Head2 (BNK-3R) |
| Head009 | Handsome (Head_Jack009) | Colonel Zarpedon's mech | Handsome (the Warrior's 'Handsome' pool) |
| Head011 | Of All Trades (Head_Jack011) | The Sentinel (final boss) | Head3 (The Warrior, Smagal) |
| Head012 | The Ripper (Head_Jack012) | Empyrean Sentinel (raid) | Head5 (Terramorphous) |
| Borderlands1Skin | Vault Hunter Prime (Skin_BL1) | BL1 loyalty (Globals) | Borderlands1Skin (loyalty) |
| DigitalEdSkins | Vault Hunter Resplendent (Skin_DigitalEd) | Digital Deluxe (Globals) | MinecraftSkins, or a DLC skin key |
| SnickitSkin | Snick-It Whites (Skin_Cricket) | mission 'The Don' | a DLC skin key |

## 3. BL2 keys with no Jack item yet

These are claimed anyway. An unclaimed key is not harmless: with no entry for it on the player's
class id the engine rolls the keyed pool's own contents, which are the base classes' items, so the
player is handed another character's head (Midge-Mong gave a Gaige head, 2026-09-22).
`build_customs.EXTRA_KEYS` points each of the six documented ones at the nearest pool Jack does
have, and `customs._fallback_entries` covers anything else resident at runtime, including keys no
table here lists (368 is one) and whatever an installed DLC adds. A roll then gives a duplicate of
one of Jack's own, which unlocks nothing and looks like ordinary bad luck.


| BL2 pool | key | BL2 source |
|---|---|---|
| Head1 | 373 | challenge '...To Pay the Bills' (action-skill kills) |
| Head2 | 375 | BNK-3R |
| Head3 | 376 | The Warrior (also Smagal) |
| Head4 | 369 | Vermivorous |
| Head5 | 370 | Terramorphous |
| Head6 | 371 | mission 'Symbiosis' |
| Head7 | 372 | mission 'Statuesque' |
| Head8 | 377 | Henry |
| Head9 | 374 | mission 'In Memoriam' |
| Head10 | 378 | any badass enemy (BadassEnemyGunsAndGear; base classes only) |
| Handsome | 380 | The Warrior |
| MinecraftHeads | 379 | Badass Creeper |
| MinecraftSkins | 366 | Creepers / Badass Creeper / mining blocks (Caustic Caverns) |
| Borderlands1Head | 382 | BL1 loyalty reward (Globals) |
| DigitalEdHeads | 381 |; none in BL2 (Digital Deluxe entitlement) |

DLC keyed pools (one head/skin key per DLC, every class has an item on each; Gaige's are in each DLC's `*_Startup_SF`):

| DLC | keys | source |
|---|---|---|
| Orchid (Scarlett) | OrchidHeads=600 | plot mission 9 |
| Iris (Torgue) | IrisHeads=700 | Torgue token vendor 'heads' pool |
| Sage (Hammerlock) | SageHead=800, SageSkin=801 | Ep5 mission / rare-spawns mission |
| Aster (Tina) | AsterHead=1200, AsterSkin=1201 | (in the Aster maps) |
| Lobelia (Digistruct Peak) | LobeliaHead=1400, LobeliaSkin=1401 | 'Testing Zone' / 'Unlock Door' missions |
| Flax (Halloween) | FlaxPumpkinHeads=1601, FlaxSkins=1600 | 'Blood Harvest' mission / pumpkin skin pool |
| Allium (Thanksgiving, Xmas) | 1700-1703 | Wattle Gobbler & Snowman bosses, their missions, the train car |
| Nasturtium (V-day, Easter) | 1800-1803 | bosses + missions |
| Peony (Son of Crawmerax) | PeonyHeads=1900, PeonySkins=1901 | ? |
| Anemone (Lilith) | Pool_Customs_<Class>_All | infected/badass drop of any of the class's customizations |

## 4. Jack items with no drop in either game (TPS: unlocked with the pack, no ProfileEntryIndex)

Jacked Up (Head_Jack001), And Broke His Crown (Head_Jack004), Bloo Bloo (Skin_BlueF), Blutarch (Skin_BlueG), Cool as Jack (Skin_BlueH), Blue Green and Mean (Skin_CyanF), I Cyan't Believe It (Skin_CyanG), Moonbound (Skin_CyanH), Vermillionaire (Skin_GreenF), Grassbelly (Skin_GreenG), Reptillian (Skin_GreenH), Tan Jack (Skin_OrangeF), Scurvy Slayer (Skin_OrangeG), Sunblasted (Skin_OrangeH), Scarlet Studies (Skin_RedF), Send Jack Right Over (Skin_RedG), Blush (Skin_RedH), Yellowjack (Skin_YellowF), Nausea (Skin_YellowG), Light in the Dark (Skin_YellowH)

## 5. Jack items sitting on BL2 keys nothing in BL2 drops

CyanBoldAccent = Leader of Men, GreenNinja = The Monster, PinkPale = Pretty as a Picture, DahlUncommon = Dahl NCO, MaliwanUncommon = Sophistication by Maliwan, Gearbox = Gearbox, DigitalEdSkins = Vault Hunter Resplendent

Options: leave them (only `doppelcustom unlockall` reaches them), add those items to the slot-machine skin pool at map load (it holds only Tediore/Vladof Uncommon), or move them onto the free DLC keys above.

