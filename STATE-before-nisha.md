# Install state before adding the Nisha mod

Taken 2026-09-23 23:38. Purpose: the Nisha 0.8 public build is going in
alongside Doppelganger to find out whether it is what turns Gaige's class mods black. This is what
to put back if it is not.

## The one file Nisha overwrites

    DLC/Tulip/Compat/Audio/Audio_Banks_tulip.pck   2079231 B  sha1 dcae24edee403ba17d2ea65395d72fceca84ca9e

Nisha's copy of that path is 9351299 B, so it replaces it. It is NOT one of the mod's 144 delta
targets, so assets.py will not notice and will not rebuild it. Backed up to:

    Mods/upk backups/before_nisha/Audio_Banks_tulip.pck.bak

Jack's own voice is not in that file. It is in DLC/Doppelganger/Compat/Audio/, which Nisha does
not touch, and those four .pck files ARE delta targets, so they rebuild themselves if damaged.

## Everything else Nisha adds is new, so uninstalling is deletion

    WillowGame/CookedPCConsole/Nisha_AudioCarrier_SF.upk
    DLC/Tulip/Compat/Audio/Audio_Banks_nisha.pck
    DLC/Tulip/Compat/Audio/Audio_Streaming_nisha.pck
    DLC/Tulip/Compat/Content/GD_Nisha_Streaming_SF.upk
    DLC_Custom/  (whole folder, 35 files)

    sdk_mods/custom_dlc_loader/          sdk_mods/nisha_*_runtime/  (10 folders)
    sdk_mods/nisha_audio_bank_loader/    sdk_mods/settings/*.json   (3 new)

## Startup.upk

    17800929 B  sha1 b9c6c0a7dd33d2b4dc3ca75a655490ce41b4b88c   = Gearbox stock

The laser work edits this file. It is stock right now. If it is ever not stock and the game will
not launch, restore from Mods/upk backups/Startup.vanilla.compressed.upk.bak and write 60134127
into WillowGame/CookedPCConsole/Startup.upk.uncompressed_size.

## sdk_mods as it stands

    .stubs
    BL2Fix
    BackpackManager
    Commander
    Commander.sdkmod
    Doppelganger
    Quickload
    ReadOnly
    SanitySaver
    SkillRandomizer
    UserFeedback
    __main__.py
    console_mod_menu.sdkmod
    dialog_skipper.sdkmod
    keybinds.sdkmod
    legacy_compat.sdkmod
    mods_base.sdkmod
    networking.sdkmod
    photomode.sdkmod
    save_options.sdkmod
    settings
    ui_utils.sdkmod
    willow2_mod_menu.sdkmod

## settings as it stands

    .gitignore
    BL2Fix.json
    BackpackManager.json
    Commander.json
    Commander.txt
    Doppelganger.json
    Quickload.json
    ReadOnly.json
    SanitySaver.json
    dialog_skipper.json
    photomode.json
    python-sdk.json

## Doppelganger

    version 0.9.6, 144 of 144 built files present and matching the manifest
    release zip: Mods/release/Doppelganger_0.9.6.zip

---

# After installing Nisha, then Athena (2026-09-24)

Gaige's class mods are still not black with Nisha in, so Athena went in too.

## What changed on disk

    DLC/Tulip/Compat/Audio/Audio_Banks_tulip.pck   OVERWRITTEN by Nisha
        was 2079231 B sha1 dcae24edee403ba1   (backup: Mods/upk backups/before_nisha/)
        now 9351299 B sha1 faeb79db6bcde53a

Nisha, as listed above. Athena installs differently: four packages straight into the cooked folder
rather than a DLC bundle, plus three sdk_mods folders and a log directory.

    WillowGame/CookedPCConsole/Athena_Startup_SF.upk
    WillowGame/CookedPCConsole/GD_Athena_Streaming_SF.upk
    WillowGame/CookedPCConsole/AthenaMesh_C2.upk
    WillowGame/CookedPCConsole/AthenaMesh_D2_Anims.upk
    sdk_mods/athena/  sdk_mods/Enums/  sdk_mods/Structs/
    Binaries/Win32/athena_report/

    new settings: custom_dlc_loader.json, nisha_audio_bank_loader.json, nisha_skills_runtime.json

Neither mod wrote into DLC/Tulip/Compat/Content beyond Nisha's own GD_Nisha_Streaming_SF.upk, so
Jack's 230-odd CD_Doppelganger_* files and the two GuidCache files are untouched.

## Loose end, unrelated to either mod

    DLC/Tulip/Compat/Content/CD_Doppelganger_Head_Default_SF.upk.tmp.dec   8522255 B, 2026-09-17

A temporary file our own asset builder left behind five days ago. It does not end in .upk so the
engine will not load it as a package, but it is 8 MB of litter in a content folder and should be
deleted; see the note about backup naming making a second, ambiguous package.
