#!/usr/bin/env python3
"""
House numbers the 4B rewrote and the copy guard kept (PIPELINE #42, docs/GUARD_NUMBERS_HANDOFF.md).

    uv run --with duckdb==2.0.0 python results/guard_number_swaps.py [records.parquet] [--sample N]

A field counts when its leading number (after a residence marker, if it opens with one: `h 578
Park av`) is not in the printed line, and the line prints a clean number (a whole token, maybe with
a glued h/r/b marker) of the same length, within 2 edits, right before a word starting like the
field's street: "280 Washington" from "laborer, 804 Washington". That is a lower bound: a swap that
changed the length, or a street the OCR mangled, is not counted.
Measured on data/space/records.parquet, 2026-11-19: before the fix 26,871 fields in 112 volumes
(12,396 in 110 before marker-led fields were counted); after it, 240 in 64 (211).
"""
import random
import re
import sys
from collections import Counter

import duckdb

QUERY = r"""
  WITH f AS (SELECT record_id, volume, raw_line, 'address' AS field, address_resolved AS a
             FROM read_parquet(?) WHERE address_resolved <> ''
             UNION ALL SELECT record_id, volume, raw_line, 'home', home_address_resolved
             FROM read_parquet(?) WHERE home_address_resolved <> '')
  SELECT record_id, volume, field, raw_line, a FROM f
  WHERE regexp_matches(a, '^([hrbHRB]\.?\s?)?\d+\s')
    AND NOT regexp_matches(raw_line,
                           '(^|\D)' || regexp_extract(a, '^(?:[hrbHRB]\.?\s?)?(\d+)\s', 1) || '(\D|$)')"""


def dist(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def swapped(raw: str, a: str) -> str | None:
    """The printed number the field's number replaced, or None."""
    num, street = re.match(r"(?:[hrb]\.?\s?)?(\d+)\s+(\S+)", a, re.I).groups()
    st = re.sub(r"[^a-z]", "", street.lower())[:4]
    toks = raw.split()
    for i in range(len(toks) - 1):
        m = re.fullmatch(r"(?:[hrb]\.?)?(\d+)[,.]?", toks[i])
        if m and m[1] != num and len(m[1]) == len(num) and st and dist(m[1], num) <= 2 and \
                re.sub(r"[^a-z]", "", toks[i + 1].lower()).startswith(st):
            return m[1]
    return None


def self_test():
    assert swapped("Little Francis, laborer, 804 Washington", "280 Washington") == "804"
    assert swapped("Gould Charles, 21 Wall h. 769 Broadway", "269 Broadway") == "769"
    assert swapped("Asmus Thomas, basketmkr. h 758 Park av", "h 578 Park av") == "758", "a marker"
    assert swapped("-Adolph A salesman h768 Lenox av", "h268 Lenox av") == "768", "glued"
    assert swapped("Goodeve, John, candler, 2,3 Bridge", "23 Bridge") is None, "an OCR-split number"
    assert swapped("Smith John, 45 Pearl", "45 Pearl") is None


def main():
    self_test()
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    n = int(sys.argv[sys.argv.index("--sample") + 1]) if "--sample" in sys.argv else 12
    path = next((a for a in args if not a.isdigit()), "data/space/records.parquet")
    con = duckdb.connect()
    con.execute("SET threads=2")
    rows = con.execute(QUERY, [path, path]).fetchall()
    hits = [(rid, vol, field, raw, a, p) for rid, vol, field, raw, a in rows
            if (p := swapped(raw, a))]
    vols = Counter(h[1] for h in hits)
    print(f"{path}: {len(rows):,} numbered fields whose number is not in the line; "
          f"{len(hits):,} swapped against a clean printed number, in {len(vols)} volumes")
    print("most:", vols.most_common(8))
    random.seed(1)
    for rid, vol, field, raw, a, p in random.sample(hits, min(n, len(hits))):
        print(f"  {rid:40} {field:7} printed {p:>5} wrote {a!r}")


if __name__ == "__main__":
    main()
