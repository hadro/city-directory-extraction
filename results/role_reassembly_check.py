"""PIPELINE #45: after re-assembling with the split-column peak, nothing but `role` and `usable`
changed, and `usable` only on a line whose role changed. A sibling of race_reassembly_check.py.

    python3 -I results/role_reassembly_check.py <NEW>
<NEW> holds the re-assembled tiers as <NEW>/{first_clean,damaged,reocr}/4b-100k+guard/<vol>.jsonl.gz
(assemble_records.py --out <NEW>/<tier> --summary <NEW>/<tier>.json); the current records are the
"before". Prints per-tier totals and the volumes whose usable moved most.
"""
import collections, gzip, json, sys
from concurrent.futures import ProcessPoolExecutor

NEW = sys.argv[1]
T = [("first_clean", "data/records_books_first_clean/4b-100k+guard"),
     ("damaged", "data/records_books_damaged/4b-100k+guard"),
     ("reocr", "data/records/4b-100k+guard")]


def one(job):
    tier, old_dir, v = job
    c = collections.Counter()
    old = gzip.open(f"{old_dir}/{v}.jsonl.gz", "rt")
    new = gzip.open(f"{NEW}/{tier}/4b-100k+guard/{v}.jsonl.gz", "rt")
    for lo, ln in zip(old, new):
        a, b = json.loads(lo), json.loads(ln)
        c["rows"] += 1
        role_moved = a.pop("role") != b.pop("role")
        ua, ub = a.pop("usable"), b.pop("usable")
        c["role_changed"] += role_moved
        c["usable_gained"] += ub and not ua
        c["usable_lost"] += ua and not ub
        if ua != ub and not role_moved:
            c["usable_moved_without_role"] += 1
        if a != b:
            c["other_field_changed"] += 1
            if c["other_field_changed"] <= 3:
                print(v, a["record_id"], [k for k in set(a) | set(b) if a.get(k) != b.get(k)],
                      file=sys.stderr)
    c["row_count_mismatch"] += bool(old.readline()) or bool(new.readline())
    return tier, v, c


if __name__ == "__main__":
    jobs = [(t, d, v) for t, d in T for v in json.load(open(f"{NEW}/{t}.json"))["volumes"]]
    tiers, vols = collections.defaultdict(collections.Counter), {}
    with ProcessPoolExecutor(6) as ex:
        for t, v, c in ex.map(one, jobs):
            tiers[t].update(c)
            vols[v] = c
    for t, c in tiers.items():
        print(t, dict(c))
    for v, c in sorted(vols.items(), key=lambda kv: -kv[1]["usable_gained"])[:12]:
        print(f"  {v:34s} +{c['usable_gained']:>7,} -{c['usable_lost']:>4,}  of {c['rows']:,}")
    bad = sum(c[k] for c in tiers.values()
              for k in ("other_field_changed", "usable_moved_without_role", "row_count_mismatch"))
    print("OK" if not bad else f"PROBLEM: {bad}")
