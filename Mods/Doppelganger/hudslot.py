"""
Sponsored By's large HUD slot (TPS's "subroutine" slot), step 1: can we put a clip into BL2's buff tray?

TPS draws Sponsored By's manufacturer buff in a twelfth element of the buff tray, SubroutineAlert
(sprite 1537 of TPS's UI_HUD.HUD, depth 144 inside the tray sprite; BL2's tray is the same eleven
icon slots without it). TPS's skills raise it through Behavior_ShowSubroutineLoadedMessage ->
WillowHUDGFxMovie.SubroutineAlertIntro/Outro, a behaviour and HUD code BL2 does not have.

The plan is to leave BL2's HUD movie untouched: create an empty clip in the live tray and loadMovie
a small movie holding TPS's clip into it, then drive it from Python. This module is the proof of
concept for the first half, a console command that only runs when typed:

    doppelhud probe                      where the tray is, its size and position
    doppelhud load <SwfMovie path> [x y scale]   empty clip in the tray + loadMovie(path)
    doppelhud box [x y size]             a red square drawn in the tray, no movie loaded
    doppelhud formats <Package.Object>   three clips side by side, one loadMovie URL form each
    doppelhud clear                      remove the test clip(s)

    step 2, TPS's SubroutineAlert (devtools/swf_extract.py pulls it out of TPS's UI_HUD.HUD):
    doppelhud sub [url]                  the slot movie into the tray at TPS's place (tray origin, 100%);
                                         no url: load Doppelganger_HUD.upk and use its movie
    (loading it from a plain file is NOT possible: a disk path given to loadMovie took the game down
     with "Fatal error!" a frame later, 2026-09-25; the movie has to live in a package)
    doppelhud end                        TPS's no-animation intro: slot, icon holder and icon to "End", icon shown
    doppelhud icon <skill leaf>          the skill's icon movie into the slot (loadMovie + SetTexture, as TPS does)
    doppelhud outro                      TPS's outro: play "Outro", hide the icon

`box` and `load` separate the two unknowns: whether a clip added to the tray is drawn at all, and
whether loadMovie resolves a package path (BL2's own tray never calls loadMovie from ActionScript;
its code fills placeholderTexture natively. TPS's subroutine clip does call it, with a SwfMovie
path). `probe` reads the test clip back: a loaded movie gives it a size and frame counts.
"""
import time
import traceback

import unrealsdk
from . import diag
from unrealsdk.commands import add_command

TAG = "[Doppelganger]"
TRAY_PATHS = ("_root.p1.triggeredSkills", "_root.triggeredSkills")
CLIP_NAME = "DoppelSubroutine"
CLIP_DEPTH = 144                 # TPS's depth for SubroutineAlert inside the tray
AS_NUMBER = 2
AS_STRING = 3


def _movie():
    from mods_base import get_pc
    pc = get_pc()
    return pc.myHUD.GetHUDMovie()


def _tray(movie):
    for path in TRAY_PATHS:
        try:
            obj = movie.GetVariableObject(path)
        except Exception:  # noqa: BLE001
            obj = None
        if obj is not None:
            return path, obj
    return None, None


def _num(obj, member):
    try:
        return f"{float(obj.GetFloat(member)):.1f}"
    except Exception:  # noqa: BLE001
        return "?"


def _probe() -> list:
    movie = _movie()
    path, tray = _tray(movie)
    if tray is None:
        return [f"tray not found at {TRAY_PATHS}"]
    out = [f"tray {path}: x={_num(tray, '_x')} y={_num(tray, '_y')} w={_num(tray, '_width')} h={_num(tray, '_height')} "
           f"xscale={_num(tray, '_xscale')} visible={_num(tray, '_visible')}"]
    try:
        out.append(f"   depth {int(tray.Invoke(Member='getDepth', args=[]).N)}, next free depth {int(tray.GetNextHighestDepth())}")
    except Exception:  # noqa: BLE001
        out.append("   depth unreadable: " + traceback.format_exc().splitlines()[-1][:90])
    try:
        clip = movie.GetVariableObject(f"{path}.{CLIP_NAME}")
        if clip is None:
            out.append("   test clip: none")
        else:
            out.append(f"   test clip: x={_num(clip, '_x')} y={_num(clip, '_y')} w={_num(clip, '_width')} h={_num(clip, '_height')} "
                       f"visible={_num(clip, '_visible')} alpha={_num(clip, '_alpha')} frames loaded/total="
                       f"{_num(clip, '_framesloaded')}/{_num(clip, '_totalframes')} url={_str(clip, '_url')}")
    except Exception:  # noqa: BLE001
        out.append("   test clip unreadable: " + traceback.format_exc().splitlines()[-1][:90])
    return out + _clip_lines(movie, path) + _sub_state(movie)


def _str(obj, member):
    try:
        return str(obj.GetString(member))
    except Exception:  # noqa: BLE001
        return "?"


def _new_clip(movie, path, tray, out):
    try:
        old = movie.GetVariableObject(f"{path}.{CLIP_NAME}")
        if old is not None:
            old.RemoveMovieClip()
            out.append("removed the previous test clip")
    except Exception:  # noqa: BLE001
        pass
    return tray.CreateEmptyMovieClip(CLIP_NAME, CLIP_DEPTH)


def _box(x: float, y: float, size: float) -> list:
    movie = _movie()
    path, tray = _tray(movie)
    if tray is None:
        return [f"tray not found at {TRAY_PATHS}"]
    out = []
    clip = _new_clip(movie, path, tray, out)
    if clip is None:
        return out + ["CreateEmptyMovieClip returned None"]

    def call(member, *nums):
        clip.Invoke(Member=member, args=[unrealsdk.make_struct("ASValue", Type=AS_NUMBER, N=float(v)) for v in nums])
    call("beginFill", 0xFF0000, 100)
    call("moveTo", 0, 0)
    call("lineTo", size, 0)
    call("lineTo", size, size)
    call("lineTo", 0, size)
    call("lineTo", 0, 0)
    clip.Invoke(Member="endFill", args=[])
    clip.SetFloat("_x", x)
    clip.SetFloat("_y", y)
    out.append(f"red square {size}x{size} at x={x} y={y} in {path}; now w={_num(clip, '_width')} h={_num(clip, '_height')}")
    return out


def _load(movie_path: str, x: float, y: float, scale: float) -> list:
    movie = _movie()
    path, tray = _tray(movie)
    if tray is None:
        return [f"tray not found at {TRAY_PATHS}"]
    out = []
    clip = _new_clip(movie, path, tray, out)
    if clip is None:
        return out + ["CreateEmptyMovieClip returned None"]
    for member, value in (("_x", x), ("_y", y), ("_xscale", scale), ("_yscale", scale)):
        try:
            clip.SetFloat(member, value)
        except Exception:  # noqa: BLE001
            out.append(f"setting {member} failed: " + traceback.format_exc().splitlines()[-1][:80])
    clip.Invoke(Member="loadMovie", args=[unrealsdk.make_struct("ASValue", Type=AS_STRING, S=movie_path)])
    out.append(f"clip {path}.{CLIP_NAME} at depth {CLIP_DEPTH}, x={x} y={y} scale={scale}%, loadMovie({movie_path})")
    return out


URL_FORMS = (
    ("dotted", lambda pkg, obj: f"{pkg}.{obj}"),
    ("package url", lambda pkg, obj: f"/ package/{pkg}/{obj}"),     # the form the HUD reports as its own _url
    ("no slash", lambda pkg, obj: f"package/{pkg}/{obj}"),
)


def _formats(target: str) -> list:
    """One test clip per URL form, 60 units apart above the tray; probe them with `doppelhud probe`.
    The first run showed a loaded clip keeping the parent's _url (/%20package/UI%5FHUD/HUD) with
    size 0: the dotted path did not load, and the HUD's own URL suggests the form GFx expects."""
    movie = _movie()
    path, tray = _tray(movie)
    if tray is None:
        return [f"tray not found at {TRAY_PATHS}"]
    pkg, _, obj = target.rpartition(".")
    out = []
    for k, (label, form) in enumerate(URL_FORMS):
        name = f"{CLIP_NAME}{k}"
        try:
            old = movie.GetVariableObject(f"{path}.{name}")
            if old is not None:
                old.RemoveMovieClip()
        except Exception:  # noqa: BLE001
            pass
        clip = tray.CreateEmptyMovieClip(name, CLIP_DEPTH + 1 + k)
        clip.SetFloat("_x", 60.0 * k)
        clip.SetFloat("_y", -80.0)
        url = form(pkg.replace(".", "/"), obj)
        clip.Invoke(Member="loadMovie", args=[unrealsdk.make_struct("ASValue", Type=AS_STRING, S=url)])
        out.append(f"clip {name} ({label}) at x={60 * k}: loadMovie({url})")
    return out


def _clip_lines(movie, path) -> list:
    out = []
    for k in range(len(URL_FORMS)):
        try:
            clip = movie.GetVariableObject(f"{path}.{CLIP_NAME}{k}")
        except Exception:  # noqa: BLE001
            clip = None
        if clip is not None:
            out.append(f"   {CLIP_NAME}{k} ({URL_FORMS[k][0]}): w={_num(clip, '_width')} h={_num(clip, '_height')} "
                       f"frames {_num(clip, '_framesloaded')}/{_num(clip, '_totalframes')} url={_str(clip, '_url')}")
    return out


SLOT_PACKAGE_FILE = "Doppelganger_HUD"          # build_hudslot.py; DLC/Tulip/Compat/Content
SLOT_MOVIE = "UI_HUD_Qu_Subroutine.UI_HUD_Qu_Subroutine"
SLOT_URL = "/ package/UI_HUD_Qu_Subroutine/UI_HUD_Qu_Subroutine"
SUB_CLIP = "DoppelSubroutine"
SUB_NAMES = [SUB_CLIP] + [f"{SUB_CLIP}F{k}" for k in range(3)]
SKILL_GROUP = "Quince_Doppel_FreeEnterprise.Skills."


def _as(v):
    if isinstance(v, bool):
        return unrealsdk.make_struct("ASValue", Type=4, B=v)            # AS_Boolean
    if isinstance(v, (int, float)):
        return unrealsdk.make_struct("ASValue", Type=AS_NUMBER, N=float(v))
    return unrealsdk.make_struct("ASValue", Type=AS_STRING, S=str(v))


def _sub_root(movie):
    path, tray = _tray(movie)
    return (f"{path}.{SUB_CLIP}", tray) if tray is not None else (None, None)


def ensure_package() -> str:
    """Load Doppelganger_HUD.upk if its movie is not resident, and keep the movie and its textures in
    the root set (GC between loads would otherwise take them while the HUD still draws them)."""
    def find():
        try:
            return unrealsdk.find_object("SwfMovie", SLOT_MOVIE)
        except Exception:  # noqa: BLE001
            return None
    movie = find()
    loaded = False
    if movie is None:
        from . import dlcbundle
        dlcbundle.load_package(SLOT_PACKAGE_FILE)
        movie = find()
        loaded = True
    if movie is None:
        return f"{SLOT_MOVIE} not available ({SLOT_PACKAGE_FILE}.upk missing or not loadable)"
    rooted = 0
    for obj in [movie] + [r for r in movie.References if r is not None]:
        try:
            if not int(obj.ObjectFlags) & 0x4000:
                obj.ObjectFlags = int(obj.ObjectFlags) | 0x4000
            rooted += 1
        except Exception:  # noqa: BLE001
            pass
    return f"{SLOT_MOVIE} {'loaded' if loaded else 'already resident'}, {rooted} object(s) rooted"


def _sub(url: str, name: str = SUB_CLIP, y: float = 0.0) -> str:
    movie = _movie()
    path, tray = _tray(movie)
    if tray is None:
        return f"tray not found at {TRAY_PATHS}"
    try:
        old = movie.GetVariableObject(f"{path}.{name}")
        if old is not None:
            old.RemoveMovieClip()
    except Exception:  # noqa: BLE001
        pass
    # one depth per name: a clip created at a taken depth replaces the one there, which silently threw
    # away two of the three subfile attempts in the first run (2026-09-25)
    depth = CLIP_DEPTH + 10 + SUB_NAMES.index(name) if name in SUB_NAMES else CLIP_DEPTH + 20
    clip = tray.CreateEmptyMovieClip(name, depth)
    clip.SetFloat("_y", y)
    clip.SetBool("_lockroot", True)
    clip.Invoke(Member="loadMovie", args=[_as(url)])
    return f"{path}.{name} (depth {depth}, y={y}) <- loadMovie({url})"


def _sub_state(movie) -> list:
    out = []
    path, tray = _tray(movie)
    for name in [SUB_CLIP] + [f"{SUB_CLIP}F{k}" for k in range(3)]:
        try:
            clip = movie.GetVariableObject(f"{path}.{name}")
        except Exception:  # noqa: BLE001
            clip = None
        if clip is None:
            continue
        try:
            inner = movie.GetVariableObject(f"{path}.{name}.SubroutineAlert")
        except Exception:  # noqa: BLE001
            inner = None
        out.append(f"   {name}: w={_num(clip, '_width')} h={_num(clip, '_height')} url={_str(clip, '_url')} "
                   f"SubroutineAlert={'present, frame ' + _num(inner, '_currentframe') + '/' + _num(inner, '_totalframes') if inner is not None else 'none'}")
    return out


def _sub_call(what: str, arg: str | None = None) -> list:
    """Run one step on every loaded copy of the slot (the main clip and whichever subfile forms loaded)."""
    movie = _movie()
    path, tray = _tray(movie)
    if tray is None:
        return ["tray not found"]
    out = []
    for name in [SUB_CLIP] + [f"{SUB_CLIP}F{k}" for k in range(3)]:
        try:
            present = movie.GetVariableObject(f"{path}.{name}.SubroutineAlert") is not None
        except Exception:  # noqa: BLE001
            present = False
        if present:
            out += [f"{name}: {l_}" for l_ in _sub_step(movie, f"{path}.{name}", what, arg)]
    return out or ["no loaded copy of the slot (doppelhud probe says what loaded)"]


def _sub_step(movie, root: str, what: str, arg: str | None) -> list:
    alert = f"{root}.SubroutineAlert"
    icon = f"{alert}.IconScalar.Icon"
    out = []

    def call(path, member, *args):
        obj = movie.GetVariableObject(path)
        if obj is None:
            out.append(f"{path} not found")
            return None
        return obj.Invoke(Member=member, args=[_as(a) for a in args])

    if what == "end":                       # WillowHUDGFxMovie.SubroutineAlertIntroWithNoAnimation, minus the icon
        call(alert, "gotoAndStop", "End")
        call(f"{alert}.IconScalar", "gotoAndStop", "End")
        call(icon, "gotoAndStop", "End")
        obj = movie.GetVariableObject(icon)
        if obj is not None:
            obj.SetBool("_visible", True)
        out.append("slot, icon holder and icon at End; icon shown")
    elif what == "icon":
        d = unrealsdk.find_object("SkillDefinition", SKILL_GROUP + arg)
        if d is None or d.SkillIcon is None:
            return [f"no skill icon for {SKILL_GROUP}{arg}"]
        url = "/ package/" + d.SkillIcon._path_name().replace(".", "/")
        # TPS passes SkillIconTextureName, a frame label in a many-icon movie; BL2's SkillDefinition has
        # no such property and the port gave every boost a single-image movie, so there is nothing to pick
        frame = getattr(d, "SkillIconTextureName", None)
        ph = movie.GetVariableObject(f"{icon}.placeholderTexture")
        if ph is None:
            return [f"{icon}.placeholderTexture not found"]
        ph.SetBool("_lockroot", True)
        ph.Invoke(Member="loadMovie", args=[_as(url)])
        if frame:
            ph.Invoke(Member="SetTexture", args=[_as(str(frame))])
        obj = movie.GetVariableObject(icon)
        if obj is not None:
            obj.SetBool("_visible", True)
        out.append(f"icon {url} frame {frame} loaded into the slot")
    elif what == "outro":                   # WillowHUDGFxMovie.SubroutineAlertOutro
        call(alert, "gotoAndPlay", "Outro")
        obj = movie.GetVariableObject(icon)
        if obj is not None:
            obj.SetBool("_visible", False)
        out.append("outro played, icon hidden")
    return out


# --- the driver: Sponsored By shows its manufacturer boost in the slot ---------------------------
# TPS: each SponsoredBy_WeaponBoost_<maker> skill's OnActivated runs Behavior_ShowSubroutineLoadedMessage
# with bNoAnimation (-> WillowHUDGFxMovie.SubroutineAlertIntroWithNoAnimation: slot, icon holder and icon
# to "End", the skill's icon loaded, icon shown), and the base skill's OnDeactivated runs it with
# bUnloaded (-> SubroutineAlertOutro: play "Outro", hide the icon). BL2 has neither the behaviour nor the
# HUD code (the port's nodes are Behavior_DebugMessage stubs), so the same steps run from here: a poll
# four times a second of which boost is live, and HUD calls only when that changes. The HUD movie is
# rebuilt on every map and after every menu, taking our clip with it, so a shown slot is looked for
# 20 times a second (one GetVariableObject) and put back at once: checked once a second, it took about
# a second to reappear after leaving a menu (user, 2026-09-25).
# The package is loaded at Jack's save load (characterslot), never from the tick; without it the
# boosts keep their small tray icons (the fallback when a player's TPS Startup.upk did not match).
SLOT_ENABLED = True
BOOSTS = ("Dahl", "Hyperion", "Jakobs", "Maliwan", "Scav", "Tediore", "Torgue", "Vladof")
SLOT_POLL_SECONDS = 0.25
SLOT_PRESENCE_SECONDS = 0.2     # a rebuilt HUD gets the slot back within a fifth of a second (20 Hz cost ~3 ms a second)
_slot_ready = False
_slot_shown = ""             # the boost on screen, "" when the slot is hidden
_slot_next = 0.0
_slot_check_next = 0.0
_slot_logged = 0


def _slot_movie_resident() -> bool:
    try:
        return unrealsdk.find_object("SwfMovie", SLOT_MOVIE) is not None
    except Exception:  # noqa: BLE001
        return False


def on_jack_save_load() -> str:
    """From WillowPlayerController:FinishSaveGameLoad on a Jack save: load and root the package, and
    take the boosts out of the small tray only if the slot can actually draw them."""
    global _slot_ready, _slot_shown
    _slot_shown = ""
    note = ensure_package()
    _slot_ready = SLOT_ENABLED and _slot_movie_resident()
    if _slot_ready:
        from . import skills
        note += "; " + skills.sponsored_slot("Untracked")
    else:
        note += "; the boosts keep their small tray icons"
    return note


def _active_boost(pc, shown: str | None = None) -> str:
    from . import skills
    shown = _slot_shown if shown is None else shown
    # the one on show first: it is nearly always still the one, so one skill lookup instead of eight
    if shown and skills.active_skill(f"SponsoredBy_WeaponBoost_{shown}", pc) is not None:
        return shown
    for maker in BOOSTS:
        if skills.active_skill(f"SponsoredBy_WeaponBoost_{maker}", pc) is not None:
            return maker
    return ""


def _slot_present(movie, path) -> bool:
    try:
        return movie.GetVariableObject(f"{path}.{SUB_CLIP}.SubroutineAlert") is not None
    except Exception:  # noqa: BLE001
        return False


def _show(pc, maker: str) -> bool:
    movie = pc.myHUD.GetHUDMovie()
    if movie is None:                        # no HUD movie while some menus are up
        return False
    path, tray = _tray(movie)
    if tray is None:
        return False
    if not _slot_present(movie, path):
        try:
            old = movie.GetVariableObject(f"{path}.{SUB_CLIP}")
            if old is not None:
                old.RemoveMovieClip()
        except Exception:  # noqa: BLE001
            pass
        clip = tray.CreateEmptyMovieClip(SUB_CLIP, CLIP_DEPTH + 10)
        clip.SetBool("_lockroot", True)
        clip.Invoke(Member="loadMovie", args=[_as(SLOT_URL)])
        if not _slot_present(movie, path):
            return False                     # not there yet: the next poll tries again
    root = f"{path}.{SUB_CLIP}"
    out = _sub_step(movie, root, "end", None) + _sub_step(movie, root, "icon", f"SponsoredBy_WeaponBoost_{maker}")
    return not any("not found" in l_ for l_ in out)


def _hide(pc) -> None:
    movie = pc.myHUD.GetHUDMovie()
    if movie is None:
        return
    path, tray = _tray(movie)
    if tray is not None and _slot_present(movie, path):
        _sub_step(movie, f"{path}.{SUB_CLIP}", "outro", None)


_host_next = 0.0
_pred_weapon = None                          # a joined Jack: the gun in hand when the boost was last predicted
_pred_maker = ""
_pred_until = 0.0
PREDICT_SECONDS = 2.0                        # the host's word for a swap arrives well inside this
MAKER_BOOST = {"Bandit": "Scav"}             # manufacturer name -> boost name where they differ


def _client_boost(pc, pawn, now: float) -> str:
    """A joined Jack's boost: the host's word (coopnet), which trails a swap by a poll and a network hop (the slot
    lagged, co-op test 2026-10-06). On a swap the gun's maker shows at once, until the host's word catches up."""
    global _pred_weapon, _pred_maker, _pred_until
    from . import coopnet, skills
    try:
        w = pawn.Weapon
        wpath = w._path_name() if w is not None else None
    except Exception:  # noqa: BLE001
        w, wpath = None, None
    if wpath != _pred_weapon:
        # the boost is the maker of the gun swapped AWAY from (skills fires OzOnOldWeaponSwapped with the old one);
        # the first version showed the gun in hand (user, 2026-10-06)
        old_path, _pred_weapon = _pred_weapon, wpath
        maker = ""
        try:
            old = unrealsdk.find_object("WillowWeapon", old_path) if old_path else None
            m = old.DefinitionData.ManufacturerDefinition.Name if old is not None else ""
            maker = MAKER_BOOST.get(str(m), str(m))
        except Exception:  # noqa: BLE001
            pass
        if maker in BOOSTS and skills.grade("SponsoredBy", pc) > 0:
            _pred_maker, _pred_until = maker, now + PREDICT_SECONDS
        else:
            _pred_maker, _pred_until = "", 0.0
    told = coopnet.remote_boost()
    if _pred_maker and now < _pred_until and told != _pred_maker:
        return _pred_maker
    _pred_until = 0.0
    return told


def _host_boosts(pc, now: float) -> None:
    """On the host, four times a second: each joined Jack's active boost to his copy (coopnet.tell_boost sends only
    changes). His boost skills run here, so his own copy cannot see them."""
    global _host_next
    if now < _host_next:
        return
    _host_next = now + SLOT_POLL_SECONDS
    try:
        if int(pc.WorldInfo.NetMode) == 3 or len(list(pc.WorldInfo.GRI.PRIArray)) < 2:
            return
        from . import coopnet, skills
        for other in skills._jack_controllers():
            if other is None or other.IsLocalPlayerController():
                continue
            maker = _active_boost(other, shown="") if skills.grade("SponsoredBy", other) > 0 else ""
            coopnet.tell_boost(other, maker)
    except Exception:  # noqa: BLE001
        pass


_tray_next = 0.0
_tray_fixed = 0


def _client_tray(pc, now: float) -> None:
    """A joined Jack's skill tray. WillowHUDGFxMovie.InitSkillIconsAvailability builds the tray's slots
    (AvailableTrackedSkills: one per skill with points, each with its remapped place) from the skill tree when the HUD
    loads. On a client the tree's grades have not come from the host by then, so the list stayed empty: no slot boxes,
    and icons at their raw places, one under Sponsored By's slot (co-op test 2026-10-06; a menu later rebuilt it).
    While it is empty, rebuild it every two seconds (a script function: callable)."""
    global _tray_next, _tray_fixed
    if now < _tray_next or _tray_fixed >= 20:
        return
    _tray_next = now + 2.0
    try:
        movie = pc.myHUD.HUDMovie
        if movie is None or len(movie.AvailableTrackedSkills) > 0:
            return
        movie.InitSkillIconsAvailability()
        n = len(movie.AvailableTrackedSkills)
        if n:
            _tray_fixed += 1
            diag.info(f"{TAG} hud: joined Jack's skill tray rebuilt ({n} slot(s))")
    except Exception:  # noqa: BLE001
        pass


def tick(pc, pawn, ours: bool) -> None:
    """From playertick, every frame; does its work four times a second."""
    global _slot_next, _slot_shown, _slot_check_next, _slot_logged
    now = time.monotonic()
    _host_boosts(pc, now)
    if ours:
        try:
            if int(pc.WorldInfo.NetMode) == 3:
                _client_tray(pc, now)
        except Exception:  # noqa: BLE001
            pass
    if not (_slot_ready and ours and pawn is not None):
        return
    if _slot_shown and now >= _slot_check_next:
        _slot_check_next = now + SLOT_PRESENCE_SECONDS
        movie = pc.myHUD.GetHUDMovie()
        if movie is not None and not _slot_present(movie, TRAY_PATHS[0]):
            _slot_shown = ""                 # a rebuilt HUD (menu closed, new map): show it again now
            _slot_next = 0.0
    if now < _slot_next:
        return
    _slot_next = now + SLOT_POLL_SECONDS
    from . import skills
    if int(pc.WorldInfo.NetMode) == 3:       # a joined Jack: his boost skills run on the host, which says which is on
        maker = _client_boost(pc, pawn, now)
    elif skills.grade("SponsoredBy", pc) <= 0:
        maker = ""                           # no points: no boost to look for (eight skill lookups four times a second)
    else:
        maker = _active_boost(pc)
        if not maker:
            _slot_next = now + 1.0           # none on yet (no swap since loading): look again in a second
    if maker == _slot_shown:
        return
    if maker:
        if not _show(pc, maker):
            return
    else:
        _hide(pc)
    if _slot_logged < 12:
        _slot_logged += 1
        diag.detail(f"{TAG} hud: Sponsored By slot {_slot_shown or 'hidden'} -> {maker or 'hidden'}")
    _slot_shown = maker


def _clear() -> list:
    movie = _movie()
    path, tray = _tray(movie)
    if tray is None:
        return [f"tray not found at {TRAY_PATHS}"]
    removed = 0
    for name in [CLIP_NAME] + [f"{CLIP_NAME}{k}" for k in range(len(URL_FORMS))] + [f"{SUB_CLIP}F{k}" for k in range(3)]:
        try:
            clip = movie.GetVariableObject(f"{path}.{name}")
        except Exception:  # noqa: BLE001
            clip = None
        if clip is not None:
            clip.RemoveMovieClip()
            removed += 1
    return [f"{removed} test clip(s) removed"]


def _command(line: str, cmd_len: int) -> None:
    bits = line[cmd_len:].split()
    try:
        if not bits or bits[0] == "probe":
            lines = _probe()
        elif bits[0] == "load" and len(bits) > 1:
            nums = [float(v) for v in bits[2:5]] + [0.0, 0.0, 100.0][len(bits[2:5]):]
            lines = _load(bits[1], *nums)
        elif bits[0] == "box":
            nums = [float(v) for v in bits[1:4]] + [0.0, -60.0, 50.0][len(bits[1:4]):]
            lines = _box(*nums)
        elif bits[0] == "formats" and len(bits) > 1:
            lines = _formats(bits[1])
        elif bits[0] == "sub":
            if len(bits) > 1:
                lines = [_sub(" ".join(bits[1:]))]
            else:
                lines = [ensure_package(), _sub(SLOT_URL)]
        elif bits[0] in ("end", "outro"):
            lines = _sub_call(bits[0])
        elif bits[0] == "icon" and len(bits) > 1:
            lines = _sub_call("icon", bits[1])
        elif bits[0] == "clear":
            lines = _clear()
        else:
            lines = ["doppelhud probe | box [x y size] | load <SwfMovie path> [x y scale] | formats <Package.Object> | clear"]
    except Exception:  # noqa: BLE001
        lines = ["doppelhud failed: " + traceback.format_exc().splitlines()[-1]]
    for l_ in lines:
        unrealsdk.logging.info(f"{TAG} hud: {l_}")


add_command("doppelhud", _command)
