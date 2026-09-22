"""
progression.py; how fast Jack's trees fill. Three settings, because the two games disagree.

TPS opens the next row of a tree after one point in its single-skill row, gives the action skill
and the first point at level 3, and stops at level 70 (68 points). BL2 wants five points in every
row, starts at 5, and runs to 80 (76 points). The tier numbers live in the tree data
(SkillTreeBranchDefinition.Tiers[n].PointsToUnlockNextTier); the points per level come from
GD_Globals.Skills.INI_SkillPointsPerLevelUp, which every class in BL2 shares, so the level rules
are applied to Jack on the level-up itself rather than by editing that.
"""
import time
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import diag

TAG = "[Doppelganger] progression:"
BRANCHES = ("Quince_Doppel_Hero.SkillTree.Branch_TheHeroofthisStory",
            "Quince_Doppel_GreaterGood.SkillTree.Branch_GreaterGood",
            "Quince_Doppel_FreeEnterprise.SkillTree.Branch_FreeEnterprise")
SINGLE_POINT_TIER = 2          # the third tier of each tree: one point in TPS, five in BL2
BL2_FIRST_POINT_LEVEL = 5      # GD_Globals.Skills.INI_SkillPointsPerLevelUp's condition
TPS_TOTAL = 68                 # levels 3..70
TIER_CHOICES = ("1 point (TPS)", "5 points (BL2)")
LEVEL_CHOICES = ("3 (TPS)", "5 (BL2)")

_tier_option = None
_level_option = None
_total_option = None
_tiers_applied: str | None = None       # the choice the resident branches carry, None after a level change
_points_before: dict[str, int] = {}     # controller path -> GeneralSkillPoints when the level-up began


def make_options() -> list:
    global _tier_option, _level_option, _total_option
    from mods_base import BoolOption, SpinnerOption
    _tier_option = SpinnerOption(
        "Single-point row", TIER_CHOICES[0], list(TIER_CHOICES),
        description="Points needed in each tree's single-skill row to open the next. The Pre-Sequel asks 1, "
                    "Borderlands 2 asks 5. Raising it refunds your points.",
        on_change_anytime=lambda option, value: _tiers_changed(value))       # called before the value updates
    _level_option = SpinnerOption(
        "Action skill level", LEVEL_CHOICES[1], list(LEVEL_CHOICES),
        description="Level Jack gets his first skill point and Expendable Assets at. The Pre-Sequel uses 3, "
                    "Borderlands 2 uses 5. Unspent points are recounted.",
        on_change_anytime=lambda option, value: _recount_soon())
    _total_option = BoolOption(
        "Pre-Sequel skill point total", False,
        description="Stop at 68 skill points, what The Pre-Sequel gives over 70 levels. Leave it off for "
                    "Borderlands 2's 76. Unspent points are recounted.",
        on_change_anytime=lambda option, value: _recount_soon())
    return [_tier_option, _level_option, _total_option]


def tier_points(choice: str | None = None) -> int:
    """The requirement a choice means; None asks the option, which is also what an unapplied
    setting counts as when working out whether a change tightened the rule."""
    if choice is None:
        choice = _tier_option.value if _tier_option is not None else TIER_CHOICES[0]
    return 5 if choice == TIER_CHOICES[1] else 1


def first_point_level() -> int:
    return 3 if _level_option is not None and _level_option.value == LEVEL_CHOICES[0] else 5


def total_cap() -> int | None:
    return TPS_TOTAL if _total_option is not None and _total_option.value else None


# --- the single-point row ---------------------------------------------------------------------
def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def apply_tiers(choice: str | None = None, force: bool = False) -> str:
    """Write the chosen requirement into the third tier of each resident branch."""
    global _tiers_applied
    if choice is None:
        choice = _tier_option.value if _tier_option is not None else TIER_CHOICES[0]
    if _tiers_applied == choice and not force:
        return "unchanged"
    points = tier_points(choice)
    done = []
    for path in BRANCHES:
        branch = _find("SkillTreeBranchDefinition", path)
        if branch is None:
            continue
        try:
            tiers = branch.Tiers
            if len(tiers) <= SINGLE_POINT_TIER:
                continue
            tier = tiers[SINGLE_POINT_TIER]
            if int(tier.PointsToUnlockNextTier) != points:
                tier.PointsToUnlockNextTier = points
                tiers[SINGLE_POINT_TIER] = tier
            done.append(path.split(".")[-1])
        except Exception:  # noqa: BLE001
            unrealsdk.logging.error(f"{TAG} {path}: " + traceback.format_exc().splitlines()[-1])
    if len(done) == len(BRANCHES):
        _tiers_applied = choice
    return f"single-point row -> {points} point(s) on {len(done)} of {len(BRANCHES)} trees"


def _tiers_changed(value: str) -> None:
    """The option's own change: the branches are often not resident yet (a flip at the main menu
    logged "0 of 3 trees"), so this is a first attempt and the tick is what makes it stick."""
    global _tiers_applied, _synced, _refund_owed
    if tier_points(value) > tier_points(_tiers_applied):
        _refund_owed = True          # the build may now sit in rows the stricter rule keeps shut
    _tiers_applied = None
    _synced = None
    try:
        unrealsdk.logging.info(f"{TAG} " + apply_tiers(value))
    except Exception:  # noqa: BLE001
        pass


def reset_session() -> None:
    """A level change reloads the packages' cooked values; the tick re-applies."""
    global _tiers_applied, _synced
    _tiers_applied = None
    _synced = None          # the tree is built again per level, so its thresholds are stale again
    _points_before.clear()
    # _refund_owed deliberately survives: the setting is often changed at the main menu, where there
    # is no tree to refund, and the character loaded next is the one the change strands. It is
    # one-shot, so it cannot fire twice.


_next_try = 0.0


def tick() -> None:
    """From the per-tick path once the packages are resident: the tier rule, once per session
    (a look-up per second until the branches are there, then the live tree once)."""
    global _next_try, _synced, _refund_owed
    if _tiers_applied is not None and _synced == _tiers_applied:
        return
    now = time.monotonic()
    if now < _next_try:
        return
    _next_try = now + 1.0
    if _tiers_applied is None:
        r = apply_tiers()
        if _tiers_applied is None:
            return               # the branches are not resident yet; the option change lands here
        diag.info(f"{TAG} {r}")
    # the definitions are right, so the tree the player is looking at can be brought up to them
    from mods_base import get_pc
    pc = get_pc()
    if pc is None or pc.PlayerSkillTree is None:
        return                   # before the character exists: try again next second
    # the refund comes first: it empties the tree, and which tiers are open is worked out from what
    # is spent in each branch, so doing it the other way round leaves every tier reading unlocked
    if _refund_owed:
        _refund_owed = False
        unrealsdk.logging.info(f"{TAG} " + refund_tree(pc))
    _synced = _tiers_applied
    unrealsdk.logging.info(f"{TAG} " + sync_live_tree(pc, "single-point row"))


def points_tick(pc: UObject) -> None:
    """From the per-tick path: the recount, when a setting has just changed or once for the session."""
    global _recount_at
    if _recount_at == 0.0 and _last_recount is not None:
        return
    if time.monotonic() - _recount_at < 0.5 and _recount_at != 0.0:
        return                                 # let the option settle before reading the tree
    _recount_at = 0.0
    recount_points(pc, "skill points")


# --- the live tree ------------------------------------------------------------------------------
# Writing the definitions is only half of it. The controller's PlayerSkillTree holds its own copy of
# the thresholds: each entry of its Tiers array carries BranchPointsToUnlockTier, the running total
# of the branch definition's PointsToUnlockNextTier up to that tier, worked out once when the tree
# is initialised. Nothing recomputes it in place, so a changed setting did nothing until the next
# load re-initialised the tree, which is the save and quit players kept having to do
# (`doppelcheck tree`, 2026-09-22). Reading the same dump:
#
#   Tiers[3]  {SkillIndices: [6, 7], BranchPointsToUnlockTier: 10, Index: 3, TierNumber: 2,
#              ParentBranchIndex: 1, bUnlocked: True, ...}
#
# so a tier knows its branch and its number within it, and 0/5/10/15/20/25 against a definition of
# [5, 5, 5, 5, 5, 0] gives the rule: the threshold for tier n is the sum of the first n.
_synced: str | None = None
_refund_owed = False


def _thresholds(branch_def) -> list:
    """The cumulative points a branch's definition now asks for, one per tier."""
    out, running = [], 0
    for tier in branch_def.Tiers:
        out.append(running)
        running += int(tier.PointsToUnlockNextTier)
    return out


def _branch_spend(tree) -> dict:
    """Points spent in each branch, by branch index. GetBranchState is the same call the respec
    check uses; the live Branches entries carry no spend of their own."""
    out = {}
    for branch in tree.Branches:
        d = branch.Definition
        if d is None:
            continue
        try:
            state = tree.GetBranchState(BranchDef=d)
            if isinstance(state, tuple):
                state = state[-1]
            out[int(branch.Index)] = int(state.PointsSpentInBranch)
        except Exception:  # noqa: BLE001
            continue
    return out


def sync_live_tree(pc: UObject, why: str) -> str:
    """Put the definitions' thresholds onto the tree the player is looking at, and say which tiers
    that opens or shuts.

    `UpdateBranchProgression` would be the engine's own recompute, but it wants an argument the mod
    has no business inventing (`TypeError: missing 1 required positional argument: 'GF...'`, so a
    GFx movie, 2026-09-22). The rule is not complicated: the thresholds run non-decreasing up a
    branch, so a tier is open exactly when the branch's spend reaches its own. Loosening the rule is
    where this matters, since a tier that stays shut is one the player cannot spend in."""
    tree = pc.PlayerSkillTree if pc is not None else None
    if tree is None:
        return "no live tree yet"
    try:
        wanted = {int(b.Index): _thresholds(b.Definition) for b in tree.Branches if b.Definition is not None}
        spent = _branch_spend(tree)
        tiers = tree.Tiers
        moved, opened, shut = 0, 0, 0
        for i in range(len(tiers)):
            tier = tiers[i]
            branch = int(tier.ParentBranchIndex)
            per_tier = wanted.get(branch)
            n = int(tier.TierNumber)
            if not per_tier or n >= len(per_tier):
                continue
            threshold = per_tier[n]
            unlocked = spent[branch] >= threshold if branch in spent else bool(tier.bUnlocked)
            if int(tier.BranchPointsToUnlockTier) == threshold and bool(tier.bUnlocked) == unlocked:
                continue
            moved += int(tier.BranchPointsToUnlockTier) != threshold
            opened += unlocked and not bool(tier.bUnlocked)
            shut += bool(tier.bUnlocked) and not unlocked
            tier.BranchPointsToUnlockTier = threshold
            tier.bUnlocked = unlocked
            tiers[i] = tier
    except Exception:  # noqa: BLE001
        return "live tree: " + traceback.format_exc().splitlines()[-1][:110]
    if not (moved or opened or shut):
        return "live tree already matches"
    return (f"live tree ({why}): {moved} threshold(s) moved, {opened} tier(s) opened, "
            f"{shut} shut; branch spend {sorted(spent.items())}")


def refund_tree(pc: UObject) -> str:
    """Give the points back when the single-point row is tightened.

    A build put together under the Pre-Sequel's rule can sit in tiers the Borderlands 2 rule will
    not open: with one point in the middle row a player is several tiers further down than five
    points would have taken them, so after the change the spent points are in rows the tree no
    longer unlocks and there is no way to move them (user, 2026-09-22). Loosening the rule never
    strands anything, so only a tightening refunds. ResetSkillTree is the quick-change station's own
    path, which it reaches after charging; called here it is free."""
    if pc is None:
        return "no controller to refund yet"
    try:
        spent = int(pc.PlayerSkillTree.GetSkillPointsSpentInTree())
    except Exception:  # noqa: BLE001
        return "refund: " + traceback.format_exc().splitlines()[-1][:110]
    if spent <= 0:
        return "nothing spent, no refund needed"
    try:
        pc.ResetSkillTree(bIgnoreProficiencies=True, bIsCharacterLoad=False)
    except Exception:  # noqa: BLE001
        return "refund failed: " + traceback.format_exc().splitlines()[-1][:110]
    # ResetSkillTree clears the grades but does not hand the points back: after refunding 12 of a
    # level 80 character's 76, GeneralSkillPoints still read 64 (user, 2026-09-22). The count that
    # is now correct is the one recount_points works out, since nothing is spent any more.
    return f"single-point row tightened, {spent} point(s) cleared; " + recount_points(pc, "after the refund", force=True)


# --- the total ------------------------------------------------------------------------------------
# Points are handed out one per level from the first-point level on, so a character at level L has
# earned L - first + 1 of them (capped where the Pre-Sequel total is chosen). Correcting only the
# level-up left an existing character on whatever the old rule had given: changing the setting looked
# like it did nothing (user, 2026-09-22). The recount sets the unspent count to earned - spent, which
# both applies a changed setting at once and repairs a character that was levelled under the other
# one. Spending is never touched, so a respec is not needed.
_recount_at = 0.0
_last_recount: tuple | None = None


def earned_points(level: int) -> int:
    first = first_point_level()
    n = max(0, level - first + 1)
    cap = total_cap()
    return min(n, cap) if cap is not None else n


def _recount_soon() -> None:
    """From an option change: the next tick does it, when a controller is certainly there."""
    global _recount_at, _last_recount
    _recount_at = time.monotonic()
    _last_recount = None


def recount_points(pc: UObject, why: str, force: bool = False) -> str:
    global _last_recount
    try:
        pri = pc.PlayerReplicationInfo
        tree = pc.PlayerSkillTree
        if pri is None or tree is None:
            return "no tree yet"
        level = int(pri.ExpLevel)
        spent = int(tree.GetSkillPointsSpentInTree())
        have = int(pri.GeneralSkillPoints)
    except Exception:  # noqa: BLE001
        return "unreadable: " + traceback.format_exc().splitlines()[-1]
    want = max(0, earned_points(level) - spent)
    key = (level, spent, want)
    if have == want:
        _last_recount = key
        return f"level {level}: {spent} spent, {have} unspent, correct"
    if _last_recount == key and not force:
        return "already corrected"
    try:
        pri.GeneralSkillPoints = want
    except Exception:  # noqa: BLE001
        return "could not write GeneralSkillPoints: " + traceback.format_exc().splitlines()[-1]
    _last_recount = key
    cap = total_cap()
    msg = (f"{why}: level {level}, {spent} spent, {earned_points(level)} earned under Jack's rules "
           f"(first point at {first_point_level()}, "
           f"{'capped at ' + str(cap) if cap else 'uncapped'}); unspent {have} -> {want}")
    unrealsdk.logging.info(f"{TAG} {msg}")
    return msg


# --- the level-up ----------------------------------------------------------------------------
def _ours(pc: UObject) -> bool:
    try:
        from . import characterslot
        return characterslot.is_doppelganger_fast(pc)
    except Exception:  # noqa: BLE001
        return False


def _points(pc: UObject) -> int | None:
    try:
        return int(pc.PlayerReplicationInfo.GeneralSkillPoints)
    except Exception:  # noqa: BLE001
        return None


@hook("WillowGame.WillowPlayerController:OnExpLevelChange", Type.PRE, hook_identifier="doppel_progression_pre")
def _on_level_pre(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        if not args.bNaturalLevelup or not _ours(obj):
            return
        n = _points(obj)
        if n is not None:
            _points_before[obj._path_name()] = n
    except Exception:  # noqa: BLE001
        pass


@hook("WillowGame.WillowPlayerController:OnExpLevelChange", Type.POST, hook_identifier="doppel_progression_post")
def _on_level_post(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """After the engine's own award for this level: what Jack's rules say he should have got."""
    try:
        if not args.bNaturalLevelup or not _ours(obj):
            return
        key = obj._path_name()
        before = _points_before.pop(key, None)
        now = _points(obj)
        if before is None or now is None:
            return
        pri = obj.PlayerReplicationInfo
        level = int(pri.ExpLevel)
        awarded = now - before                              # the engine's: 1 from BL2_FIRST_POINT_LEVEL on
        first = first_point_level()
        cap = total_cap()
        wanted = earned_points(level) - earned_points(level - 1)
        delta = wanted - awarded
        if delta:
            pri.GeneralSkillPoints = now + delta
        unrealsdk.logging.info(f"{TAG} level {level}: engine gave {awarded}, Jack's rules give {wanted} "
                               f"(first point at {first}, total {'capped at ' + str(cap) if cap else 'uncapped'}); "
                               f"skill points {before} -> {now + delta}")
    except Exception:  # noqa: BLE001
        unrealsdk.logging.error(f"{TAG} level-up hook failed: " + traceback.format_exc().splitlines()[-1])


ALL_HOOKS = (_on_level_pre, _on_level_post)
