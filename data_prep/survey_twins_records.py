#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["duckdb==2.0.0"]
# ///
"""
Twins again, from the re-read records: pairs of volumes that are one printed edition.

    uv run --with duckdb==2.0.0 python data_prep/survey_twins_records.py [--records PARQUET]
    python3 data_prep/survey_twins_records.py --self-test

WHY (2026-11-25). The October pairs pass (`survey_twins.py pairs`) reads the Internet Archive's
own OCR. For the second scans of Trow 1907 p3, 1909 p1, 1914 p2 and Brooklyn 1912 p3 that OCR was
too damaged to pair them. The re-read records show them plainly: Trow 1909 p1 and
`trowsgeneraldire19091trow` share 81,779 exact normalised lines (64.0% of one, 75.7% of the
other), and 100% of the shared lines that carry a printed page sit at one printed-page offset.

Method. Usable rows only; norm = raw_line lower-cased with everything but [a-z0-9] removed, kept
at length >= 20; one hash per distinct norm per volume. Lines found in 2..6 volumes are
counted per pair of volumes. Consecutive editions of one publisher reprint many lines verbatim
(Upington 1909/1910 share 69%), so the share alone cannot separate them; pagination can. A copy
puts its shared lines at one printed-page offset (or, where printed pages are missing or
shifted, at one leaf offset); a neighbouring edition does not (at most ~30% on any pair seen).

Rule: same-edition when shared >= 50% of the smaller volume AND the years agree AND >= 80% of
the shared lines sit at one printed-page offset or at one leaf offset. Else neighbour. Only
pairs sharing >= 5% of the smaller volume are listed. Exact match only: a copy whose OCR is
noisy enough will fall below the bar, so a pair missing here is not proof of no twin.

Writes results/survey_twins_records.json, which `survey_twins.py stamp` accepts as a measured
edition beside the pairs pass. Measured 2026-11-25 on records that still held both copies of
each pair; once the second copies are stamped, the next build drops them, so a rerun on that
build finds nothing to pair. Keep this output, or rerun on records holding both.
"""
import argparse
import datetime
import json
import os
import sys
import tempfile

MIN_LEN, MIN_VOLS, MAX_VOLS = 20, 2, 6
LIST_SHARE = 0.05      # list pairs sharing at least this much of the smaller volume
SAME_SHARE = 0.50      # same-edition: shared >= this of the smaller volume
SAME_OFFSET = 0.80     # ... and this share of shared lines at one page / leaf offset
RULE = {"min_line_len": MIN_LEN, "volumes_per_line": [MIN_VOLS, MAX_VOLS], "list_share": LIST_SHARE,
        "same_share": SAME_SHARE, "same_offset_share": SAME_OFFSET, "same_year": True}


def classify(shared, nd_a, nd_b, year_a, year_b, page_share, leaf_share):
    small = min(nd_a, nd_b)
    if small == 0 or shared < LIST_SHARE * small:
        return None
    off = max(page_share or 0.0, leaf_share or 0.0)
    if shared >= SAME_SHARE * small and year_a == year_b and off >= SAME_OFFSET:
        return "same-edition"
    return "neighbour"


def self_test():
    assert classify(81779, 127697, 108082, 1909, 1909, 1.0, 0.84) == "same-edition"
    assert classify(22501, 40401, 33697, 1912, 1912, 0.89, 0.42) == "same-edition"  # page offset only
    assert classify(120616, 162006, 150738, 1914, 1914, None, 0.84) == "same-edition"  # no pages
    assert classify(47406, 68876, 75311, 1909, 1910, 0.01, 0.04) == "neighbour"  # 69% but years differ
    assert classify(47406, 68876, 75311, 1910, 1910, 0.01, 0.04) == "neighbour"  # same year, no offset
    assert classify(100, 5000, 5000, 1900, 1900, 1.0, 1.0) is None               # under 5%
    print("self-test ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--records", default="data/space/records.parquet")
    ap.add_argument("--out", default="results/survey_twins_records.json")
    ap.add_argument("--tmp", default=os.path.join(tempfile.gettempdir(), "survey_twins_records"),
                    help="DuckDB's spill folder")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    import duckdb
    os.makedirs(args.tmp, exist_ok=True)
    c = duckdb.connect()
    c.sql(f"SET memory_limit='8GB'; SET threads=4; SET temp_directory='{args.tmp}'")
    src = f"read_parquet('{args.records}')"
    norm = "regexp_replace(lower(raw_line),'[^a-z0-9]','','g')"
    c.sql(f"""create temp table vh as select volume, hash({norm}) h, min(leaf) lf, min(printed_page) pp
              from {src} where usable=1 and length({norm})>={MIN_LEN} group by 1,2""")
    c.sql("create temp table vs as select volume, count(*) nd from vh group by 1")
    c.sql(f"""create temp table common as select h from vh group by h
              having count(*) between {MIN_VOLS} and {MAX_VOLS}""")
    c.sql(f"""create temp table pairs as select a.volume va, b.volume vb, count(*) shared
              from vh a join vh b on a.h=b.h and a.volume<b.volume
              where a.h in (select h from common) group by 1,2""")
    c.sql(f"""create temp table cand as select va, vb, shared from pairs p
              join vs x on x.volume=va join vs y on y.volume=vb
              where shared >= {LIST_SHARE} * least(x.nd, y.nd)""")
    c.sql("""create temp table j as select c.va, c.vb, a.lf-b.lf dl, a.pp-b.pp dp
             from cand c join vh a on a.volume=c.va join vh b on b.volume=c.vb and a.h=b.h""")
    c.sql("""create temp table lm as select va, vb, max(n)::double/sum(n) s from
             (select va, vb, dl, count(*) n from j group by 1,2,3) group by 1,2""")
    c.sql("""create temp table pm as select va, vb, max(n)::double/sum(n) s from
             (select va, vb, dp, count(*) n from j where dp is not null group by 1,2,3) group by 1,2""")
    c.sql(f"""create temp table meta as select volume, any_value(year) yr, sum(usable) usable
              from {src} group by 1""")
    rows = c.sql("""select c.va, c.vb, c.shared, x.nd, y.nd, m.yr, n.yr, m.usable, n.usable, pm.s, lm.s
                    from cand c join vs x on x.volume=c.va join vs y on y.volume=c.vb
                    join meta m on m.volume=c.va join meta n on n.volume=c.vb
                    left join pm on pm.va=c.va and pm.vb=c.vb
                    left join lm on lm.va=c.va and lm.vb=c.vb""").fetchall()
    pairs = []
    for a, b, sh, na, nb, ya, yb, ua, ub, ps, ls in rows:
        rel = classify(sh, na, nb, ya, yb, ps, ls)
        pairs.append({"a": a, "b": b, "shared": sh, "share_a": round(sh / na, 4), "share_b": round(sh / nb, 4),
                      "page_offset_share": None if ps is None else round(ps, 4),
                      "leaf_offset_share": None if ls is None else round(ls, 4),
                      "year_a": ya, "year_b": yb, "usable_a": int(ua), "usable_b": int(ub), "relation": rel})
    pairs.sort(key=lambda p: (p["relation"] != "same-edition", -max(p["share_a"], p["share_b"])))
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w") as f:
        json.dump({"derived": datetime.date.today().isoformat(), "records": args.records, "rule": RULE,
                   "pairs": pairs}, f, indent=1)
    same = [p for p in pairs if p["relation"] == "same-edition"]
    print(f"{len(pairs)} pairs listed, {len(same)} same-edition -> {args.out}")
    for p in same:
        print(f"  {p['a']} / {p['b']}  shared {p['shared']}  {p['share_a']:.1%}/{p['share_b']:.1%}  "
              f"page {p['page_offset_share']}  leaf {p['leaf_offset_share']}")


if __name__ == "__main__":
    sys.exit(main())
