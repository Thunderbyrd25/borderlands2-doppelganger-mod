"""
Summarise AITrace (+ HomingDiag) lines from one or two unrealsdk.log files so a
TPS run and a BL2 run can be compared side by side.

    python aitrace_summary.py <tps unrealsdk.log> [<bl2 unrealsdk.log>]

Per log: clones seen, clone-seconds observed, time share per animation state,
attack starts per clone-minute by animation, projectiles per clone-minute by
definition (from HomingDiag's "other"/"search" lines), distance to player and
to target (median / 90th percentile), target switches per clone-minute, and
time from first sighting to first attack.
"""
import re
import sys
from collections import Counter, defaultdict

CLONE = re.compile(r"\[AITrace\] clone\s+t=([\d.]+) (\S+) sm=(\S+) dp=(-?\d+) tgt=(\S+) dt=(-?\d+) hp=")
ATTACK = re.compile(r"\[AITrace\] attack t=([\d.]+) (\S+) anim=(\S+)")
FOUND = re.compile(r"\[AITrace\] found\s+t=([\d.]+) (\S+)")
PROJ = re.compile(r"\[HomingDiag\] (?:other|search)\s+\S+ (?:def=(\S+) )?.*?by (WillowAIPawn_\d+)")
SEARCH_DEF = "Projectile_WristLaserBlast"


def pct(values, p):
    if not values:
        return -1
    values = sorted(values)
    return values[min(len(values) - 1, int(p * (len(values) - 1)))]


def summarise(path):
    samples = []
    attacks = []
    found = {}
    projectiles = Counter()
    seen_proj = set()
    for line in open(path, encoding="utf-8", errors="replace"):
        m = CLONE.search(line)
        if m:
            samples.append((float(m.group(1)), m.group(2), m.group(3), int(m.group(4)), m.group(5), int(m.group(6))))
            continue
        m = ATTACK.search(line)
        if m:
            attacks.append((float(m.group(1)), m.group(2), m.group(3)))
            continue
        m = FOUND.search(line)
        if m:
            found.setdefault(m.group(2), float(m.group(1)))
            continue
        m = PROJ.search(line)
        if m:
            key = (line.split("WillowProjectile_")[1].split()[0] if "WillowProjectile_" in line else line, m.group(2))
            if key in seen_proj:
                continue
            seen_proj.add(key)
            projectiles[(m.group(1) or SEARCH_DEF, m.group(2))] += 1
    clones = sorted({s[1] for s in samples})
    clone_set = set(clones) | set(found)
    merged = Counter()
    for (d, who), n in projectiles.items():
        if who in clone_set:
            merged[d] += n
    projectiles = merged
    clone_seconds = 0.1 * len(samples)
    minutes = clone_seconds / 60.0 if clone_seconds else 1.0
    sm_share = Counter(s[2] for s in samples)
    dp = [s[3] for s in samples if s[3] >= 0]
    dt = [s[5] for s in samples if s[5] >= 0]
    switches = 0
    last = {}
    for t, name, sm, _, tgt, _ in samples:
        if tgt != "None" and name in last and last[name] != tgt:
            switches += 1
        if tgt != "None":
            last[name] = tgt
    first_attack = []
    for name, t0 in found.items():
        later = [t for t, n, _ in attacks if n == name and t >= t0]
        if later:
            first_attack.append(min(later) - t0)
    return {
        "clones": len(clones),
        "clone_seconds": clone_seconds,
        "sm_share": [(sm, n / len(samples)) for sm, n in sm_share.most_common(12)] if samples else [],
        "attacks_per_min": [(a, n / minutes) for a, n in Counter(a for _, _, a in attacks).most_common()],
        "projectiles_per_min": [(d, n / minutes) for d, n in projectiles.most_common()],
        "dp": (pct(dp, 0.5), pct(dp, 0.9)),
        "dt": (pct(dt, 0.5), pct(dt, 0.9)),
        "switches_per_min": switches / minutes,
        "first_attack": (pct(first_attack, 0.5) if first_attack else -1),
    }


def show(label, r):
    print(f"=== {label}: {r['clones']} clones, {r['clone_seconds']:.0f} clone-seconds")
    print("  time share per animation state:")
    for sm, share in r["sm_share"]:
        print(f"    {share * 100:5.1f}%  {sm}")
    print("  attack starts per clone-minute:")
    for a, rate in r["attacks_per_min"]:
        print(f"    {rate:5.2f}  {a}")
    print("  projectiles per clone-minute:")
    for d, rate in r["projectiles_per_min"]:
        print(f"    {rate:5.2f}  {d}")
    print(f"  distance to player: median {r['dp'][0]} / p90 {r['dp'][1]}")
    print(f"  distance to target: median {r['dt'][0]} / p90 {r['dt'][1]}")
    print(f"  target switches per clone-minute: {r['switches_per_min']:.2f}")
    print(f"  time to first attack (median): {r['first_attack']:.1f} s")


if __name__ == "__main__":
    for i, path in enumerate(sys.argv[1:]):
        show(["TPS", "BL2"][i] if len(sys.argv) == 3 else path, summarise(path))
