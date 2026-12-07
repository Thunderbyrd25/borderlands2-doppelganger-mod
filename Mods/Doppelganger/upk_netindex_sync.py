"""
One NetIndex per object across ALL our files (2026-10-06), for the packages that are ours.

    python upk_netindex_sync.py [--dry]          every shipped file of ours (build_guidcache.OURS)

A replicated reference is (package, NetIndex), and the same inner package is cooked into several of our files: a
skin's CustomizationDefinition sits in its own CD_Doppelganger_Skin_*_SF file AND in Doppelganger_Customs.upk. Both
copies must carry the same number, and no two objects of one package may share one. upk_fix_net_indices.py works a
file at a time, so it hands out fresh numbers that disagree between files. And build_customs.py writes
Doppelganger_Customs.upk with -1 everywhere (cloned objects): the host's skin choice (PRI.RemoteCustomizations) then
arrived as nothing on a joining client, and Jack wore the default skin there (co-op test on one PC, 2026-10-06).

Per package of ours (a name in GuidCache_doppelganger): every object's valid numbers from every file are gathered;
one agreed number is kept; objects with none, or whose number another object of the package already has, get the next
free number above everything in use; the package's net-object count (GenerationNetObjectCount, the budget the client
checks) becomes max + 1 in every file that carries it. Stock packages are left to upk_fix_net_indices.py.
Writes only the NetIndex ints and the budget int in place (no layout change); a package export with no generation
entry to hold a budget is reported and skipped.
"""
import collections
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_guidcache as gc  # noqa: E402
from upk_fix_net_indices import Table  # noqa: E402


def gather(files, ours):
    """{package: {object path: [(file, index)]}}, plus each file's Table."""
    seen = collections.defaultdict(lambda: collections.defaultdict(list))
    tables = {}
    for f in files:
        tb = Table(f)
        tables[f] = tb
        for top in range(1, tb.ec + 1):
            if tb.k.exports[top - 1][2] != 0 or not tb.is_package(top):
                continue
            name = tb.k.obj_path(top)
            if name not in ours:
                continue
            for i in tb.objects_of(top):
                if tb.netindex_pos(i) is None:
                    continue
                seen[name][tb.k.obj_path(i)].append((f, tb.netindex(i)))
    return seen, tables


def plan(seen):
    """{package: ({object path: index}, budget, notes)}"""
    out = {}
    for pkg, objs in seen.items():
        notes = []
        canon = {}
        taken = {}
        pending = []
        # objects with an agreed valid number first, most-agreed first, so a stray duplicate loses to the majority
        ranked = []
        for path, hits in objs.items():
            valid = collections.Counter(i for _, i in hits if i is not None and i >= 0)
            if valid:
                num, count = valid.most_common(1)[0]
                if len(valid) > 1:
                    notes.append(f"{path}: numbers disagree between files {dict(valid)}; keeping {num}")
                ranked.append((-count, path, num))
            else:
                pending.append(path)
        for _, path, num in sorted(ranked):
            if num in taken:
                notes.append(f"{path}: {num} is {taken[num]}'s already; renumbered")
                pending.append(path)
                continue
            canon[path] = num
            taken[num] = path
        nxt = (max(taken) + 1) if taken else 0
        for path in sorted(pending):
            canon[path] = nxt
            taken[nxt] = path
            nxt += 1
        out[pkg] = (canon, nxt, notes)
    return out


def apply(tables, result, dry):
    report = collections.Counter()
    for f, tb in tables.items():
        t = bytearray(tb.t)
        changed = 0
        for top in range(1, tb.ec + 1):
            if tb.k.exports[top - 1][2] != 0 or not tb.is_package(top):
                continue
            name = tb.k.obj_path(top)
            if name not in result:
                continue
            canon, budget, _ = result[name]
            for i in tb.objects_of(top):
                pos = tb.netindex_pos(i)
                if pos is None:
                    continue
                want = canon[tb.k.obj_path(i)]
                if tb.netindex(i) != want:
                    struct.pack_into("<i", t, pos, want)
                    changed += 1
                    report[name] += 1
            gens = tb.rows[top - 1]["gens"]
            if not gens:
                print(f"  {os.path.basename(f)}: {name} has no generation entry for a budget (relayout needed); skipped")
                continue
            if gens[-1] < budget:
                # the budget int's position: walk the export table to this row
                p = tb.eo
                for k in range(top - 1):
                    p += 48 + 4 * len(tb.rows[k]["gens"]) + 20
                struct.pack_into("<i", t, p + 48 + 4 * (len(gens) - 1), budget)
                changed += 1
        if changed and not dry:
            open(f, "wb").write(bytes(t))
            Table(f)                                    # re-reads cleanly or raises
        if changed:
            print(f"  {os.path.basename(f)}: {changed} value(s) {'would change' if dry else 'written'}")
    return report


def main(argv):
    dry = "--dry" in argv
    files = [f for f in gc.OURS if os.path.isfile(f)]
    ours = set(gc.cache_entries(os.path.join(gc.TULIP, gc.OUT_NAME + ".upk")))
    if not ours:
        raise SystemExit("GuidCache_doppelganger has no names: run build_guidcache.py first")
    seen, tables = gather(files, ours)
    result = plan(seen)
    for pkg, (canon, budget, notes) in sorted(result.items()):
        for n in notes:
            print(f"  {pkg}: {n}")
    report = apply(tables, result, dry)
    total = sum(report.values())
    print(f"{len(files)} files, {len(result)} packages of ours, {total} NetIndex value(s) {'to fix' if dry else 'fixed'}"
          + (": " + ", ".join(f"{k} {v}" for k, v in report.most_common()) if report else ""))
    return total


if __name__ == "__main__":
    main(sys.argv[1:])
