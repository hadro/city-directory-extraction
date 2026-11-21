"""
Manhattan or the Bronx: which one a street is in today, from NYC's street centerline, for a line of
a New York directory that names no place. The West Bronx joined the city in 1874 and the East Bronx
in 1895, so Trow's lists its people from then on, unmarked (565 Courtlandt av, 594 Prospect av),
and the finder took every one of them for Manhattan (PIPELINE #46).

    python3 space/boroughs.py data/streets/cscl_mn_bx.csv     # -> space/streets_mn_bx.csv
    python3 space/boroughs.py --self-test

The input is the city's Centerline (NYC Open Data inkn-q76z), Manhattan's and the Bronx's segments:
  https://data.cityofnewyork.us/resource/inkn-q76z.csv?$select=full_street_name,boroughcode,
    l_low_hn,l_high_hn,r_low_hn,r_high_hn&$where=boroughcode in('1','2')&$limit=300000
The output keeps one row per street, borough and type, with the runs of house numbers its segments
cover ("2400-4580;4600-4799"; a segment numbered 0 has no addresses, a bridge or a ramp).

A street is the Bronx's when the Bronx's runs of that street reach the house number and
Manhattan's do not (Third av: Manhattan's run to 2375, the Bronx's from 2381). Streets renamed or
gone since are not in today's list, so the old name decides nothing; a number past today's runs
leaves the line in Manhattan.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

try:
    import find_address as fa                     # deployed: copied in beside this file
except ImportError:                               # in the repo: browse/find_address.py
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "browse"))
    import find_address as fa

HERE = Path(__file__).resolve().parent
TABLE = HERE / "streets_mn_bx.csv"
BOROUGHS = {"1": "Manhattan", "2": "Bronx"}
BRONX_FROM = 1874          # the West Bronx joined New York City
SPELLED = {"first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5", "sixth": "6",
           "seventh": "7", "eighth": "8", "ninth": "9", "tenth": "10", "eleventh": "11",
           "twelfth": "12", "bway": "broadway"}          # and Trow's Broadway, as the city does not


def key(words: list) -> tuple:
    """(direction, the street's words with ordinals as digits): ['e', '150th'] -> ('e', ('150',)),
    ['third'] -> ('', ('3',)), so the directories' spellings meet the city's (E 150 ST, 3 AVE)."""
    direction, street = fa.split_direction(words)
    return direction, tuple(fa.ordinal(w) or SPELLED.get(w, w) for w in street)


GAP = 20                   # runs this close are one (the far side of a cross street)


def merge(spans: list) -> list:
    out = []
    for lo, hi in sorted(spans):
        if out and lo <= out[-1][1] + GAP:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return out


def build(src: str, out: Path = TABLE) -> int:
    spans = {}
    for row in csv.DictReader(open(src, encoding="utf-8")):
        try:
            _, words, kind = fa.parse("1 " + row["full_street_name"].lower())
        except SystemExit:
            continue
        d, name = key(words)
        k = (BOROUGHS[row["boroughcode"]], d, " ".join(name), kind)
        spans.setdefault(k, [])
        for a, b in (("l_low_hn", "l_high_hn"), ("r_low_hn", "r_high_hn")):
            lo, hi = row.get(a) or "", row.get(b) or ""
            if lo.isdigit() and hi.isdigit() and int(lo) > 0 and int(hi) >= int(lo):
                spans[k].append((int(lo), int(hi)))
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["borough", "direction", "street", "kind", "numbers"])
        for (b, d, s, k), v in sorted(spans.items()):
            w.writerow([b, d, s, k, ";".join(f"{lo}-{hi}" for lo, hi in merge(v))])
    return len(spans)


class Streets:
    def __init__(self, path: Path = TABLE):
        self.by_name = {}
        if Path(path).exists():
            for r in csv.DictReader(open(path, encoding="utf-8")):
                spans = [tuple(map(int, s.split("-"))) for s in r["numbers"].split(";") if s]
                self.by_name.setdefault(tuple(r["street"].split()), []).append(
                    (r["borough"], r["direction"], r["kind"], spans))

    def bronx(self, number: str, words: list, kind: str) -> bool:
        """Is the street, as asked, the Bronx's and not Manhattan's (see the module's doc)?"""
        d, name = key(words)
        rows = [x for x in self.by_name.get(name, ())
                if (not d or not x[1] or x[1] == d) and (not kind or not x[2] or x[2] == kind)]
        n = int(number) if number.isdigit() else None
        # the number decides, even where only the Bronx has the name ("6 AVE" there is a lane
        # numbered 30131-30134; Manhattan's 6th av is Avenue of the Americas today), against each
        # street's span, not its runs: E 150 st's runs leave 405-745 to segments with no numbers.
        # No house number here reaches 10000; those runs are the data's slips (Third av 40023)
        reach = set()
        for borough, _, _, runs in rows:
            runs = [r for r in runs if r[0] < 10000]
            if n is not None and runs and min(r[0] for r in runs) <= n <= max(r[1] for r in runs):
                reach.add(borough)
        return reach == {"Bronx"}


def self_test():
    s = Streets.__new__(Streets)
    s.by_name = {("courtlandt",): [("Bronx", "", "av", [(1, 900)])],
                 ("3",): [("Manhattan", "", "av", [(1, 2300)]), ("Bronx", "", "av", [(2400, 4600)])],
                 ("150",): [("Bronx", "e", "st", [(1, 198), (265, 404), (746, 853)]),
                            ("Manhattan", "w", "st", [(400, 600)])],
                 ("prospect",): [("Bronx", "", "av", [(400, 1400)]), ("Manhattan", "", "pl", [(1, 50)])]}
    assert merge([(10, 20), (30, 50), (200, 300)]) == [[10, 50], [200, 300]]
    assert s.bronx("565", ["courtlandt"], "av") and s.bronx("565", ["courtlandt"], "")
    assert s.bronx("2900", ["third"], "av") and not s.bronx("1200", ["3d"], "av")
    assert not s.bronx("5000", ["3d"], "av"), "both have it and neither reaches it: Manhattan"
    assert s.bronx("585", ["e", "150th"], "st") and not s.bronx("585", ["w", "150th"], "st")
    assert s.bronx("594", ["prospect"], "av") and not s.bronx("20", ["prospect"], "")
    assert not s.bronx("45", ["fulton"], ""), "a street neither has"
    s.by_name[("6",)] = [("Bronx", "", "av", [(30131, 30134)])]
    assert not s.bronx("500", ["6th"], "av"), "a name only the Bronx has, at a number it lacks"
    assert key(["e", "150th"]) == ("e", ("150",)) and key(["third"]) == ("", ("3",))
    assert key(["bway"]) == ("", ("broadway",))
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    else:
        print(f"{build(sys.argv[1])} streets -> {TABLE}")
