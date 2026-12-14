#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""
Survey Phase 1 -- the OCR harvest. Every IA volume's hOCR, fetched once, reduced to a
word dump, filtered into candidate lines, and deleted. See docs/SURVEY_PLAN.md "Phase 1".

    python3 data_prep/survey_harvest.py --plan              # what would run, and the byte budget
    python3 data_prep/survey_harvest.py                     # harvest everything not yet done
    python3 data_prep/survey_harvest.py --ids 1857BPL       # one volume
    python3 data_prep/survey_harvest.py --rederive          # re-filter from the dumps, no network
    python3 data_prep/survey_harvest.py --report            # summary + dead-ocr flags
    python3 data_prep/survey_harvest.py --self-test         # offline

Serial, one volume at a time, resumable: a volume whose sidecar says `harvest.status == ok`
and whose dump is on disk is skipped. Kill it at any point and re-run.

Per volume, under data/survey_ocr/ (gitignored):

    <id>_words.jsonl.gz     THE ASSET. One record per hOCR leaf, every word with its box and
                            x_wconf, grouped by ocr_line. Lossless for everything this repo reads
                            out of hOCR (`hocr_lines` is derived from `hocr_words` and nothing
                            else), at ~7.6% of the hOCR's bytes -- measured on 1857BPL, 60.5 MB
                            of hOCR -> 4.6 MB gzipped, so ~1.6 GB for the 21.7 GB corpus.
    <id>_lines.jsonl.gz     ia_volume_to_jsonl.sweep() over the dump: the `{raw_line, context,
                            record}` file eval/qwen_predict.py reads. Default filters, plus the
                            two per-volume corrections the CLI also makes by default: the wrap
                            threshold is read off the volume's own indent histogram
                            (calibrate_indent), and lines tesseract ran across the gutter are cut
                            (split_merged_columns). On a
                            re-OCR'd leaf the wrap-joiner also reads the dump's `cont` (see
                            page_cont and join_wraps).
    <id>_dropped.txt.gz     every line the filters rejected, with its reason. Together with
                            _lines it accounts for every candidate line.

Why a word dump and not just the filtered lines the plan first named: the filters are not
finished. The banner normalizer changed 1906BPL's kept count by 6,091 lines on 2026-09-13, and
the [publisher=] tag in every line comes from a CSV column the survey is actively correcting
(the Spooner series). A harvest of filtered lines would have to re-download 21.7 GB the next time
either moves. From the dump, `--rederive` redoes all 184 volumes offline.

Deliberately NOT written to data/<id>_lines.jsonl: several of those files are pinned artifacts
that published figures were measured against (docs/BANNER_CORRECTION.md). The harvest never
touches them.

Eval holdout. A full-volume harvest contains every gold page by construction. Rather than cut
those leaves -- Phase 2 needs whole volumes to find listing bounds -- they are MARKED, in the
dump record and in every emitted line (`context.eval_holdout`: "gold", "adjacent", or "volume"
for a whole held-out volume such as 1897BPL), so no
consumer has to remember to filter. The gold leaf is not trusted from the jp2 filename: the
gold lines are matched against the dump text and the best-matching leaf wins, with both numbers
recorded. HANDOFF.md: "never trust canvas arithmetic to exclude a gold page; verify after
downloading." The neighbours of the verified leaf are marked "adjacent" as a margin.

The sidecar (data_prep/survey/ia_<id>.json) gets a `harvest` block: status, hOCR sha1 as
downloaded vs as censused (a mismatch means IA re-derived the OCR since 2026-09-12), counts,
filter outcome, and the git commit the filters ran at. Status codes are the failure register's:
ok · no-hocr · fetch-failed · derive-failed; `--report` adds dead-ocr (chars per content leaf an order of
magnitude below the volume's OCR-engine class).
"""
from __future__ import annotations

import argparse
import collections
import datetime as _dt
import gzip
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

from ia_volume_to_jsonl import (MIN_CHARS_LEAF, Item, calibrate_indent,  # noqa: E402
                                hocr_words, lookup_master, page_dims, start_cap, sweep,
                                tag_publisher, words_to_lines)
from verify_harvest_leakage import BANNED_IA_ITEMS, gold_pages, page_id  # noqa: E402

SIDECARS = HERE / "survey"
OUT = REPO / "data" / "survey_ocr"
CACHE = REPO / "data" / "ia_cache"
DL = "https://archive.org/download"
UA = "city-directory-survey/1.0 (+research; serial, one volume at a time)"

DEAD_OCR_RATIO = 0.1     # chars/content-leaf below this share of the engine-class median
HOLDOUT_WINDOW = 3       # search this many leaves either side of the jp2 number for the gold leaf
# Volumes whose wrap threshold is held where it was, against calibrate_indent's own reading, and
# why. 2026-10-25, the damaged tier's restage: the line-assembly fixes of that week (PIPELINE #32
# (c), (d)) moved a few dozen of 1876BPL's line pairs, and its trough went from 5.13% of the
# run-over mode to 4.98%, under CAL_TROUGH_SHARE's 5%: calibrated 3.0 -> 1.5, +3,497 joins. An
# image-read sample of 32 of them: 12 real run-overs, 8 harmful (each listing page's running head,
# `858 STE`, glued onto its first entry; ad banners onto entries; two entries), 12 neutral. Doggett
# 1845's trough moved between two near-equal bins, 1.75 -> 1.5 (+117 joins, unmeasured). A knife
# edge is no reason to change a volume's joins; the rule wants hysteresis (PIPELINE #32: added to
# calibrate_indent 2026-10-29).
# 2026-10-29, after the re-OCR imports moved six thresholds, each judged on a uniform sample of
# the joins only the lower threshold makes, read on the page (scratch ratio_joins.py):
#   Trow 1915 1.5 and 1917 1.75: re-OCR'd, their mark share went 4% -> 41% (LightOn reads the `"`)
#     and the gate sent both to 3.0, dropping 79,156 and 83,547 joins; 21 of 21 read were real
#     run-overs ("291 Bway R507", "jail h1431 Longfellow av"), so they are held where they were.
#   1869BPL and 1871BPL 3.0: their mark share fell under 5% (5.9 -> 4.9, 5.4 -> 4.2) and 1.75
#     added 1,898 and 2,907 joins: 6 real run-overs, 3 harmful (two Eastern District entries glued:
#     the `E` pushes a line right; a banner onto an entry), 4 ad lines. Held at 3.0.
#   1879BPL 1.5 (moved from 1.25: right -- 5 of 5 joins only 1.25 made glued the running head,
#     "917 SMI", onto the page's first entry) and Brooklyn c1910 3.0 (moved from 2.0: right -- 4 of
#     4 entry joins only 2.0 made glued two ditto entries, "Chas clk h 1424 Greene av" + "Chas L
#     autos"; its layer's box starts after the `"`, Trow's includes it). Pinned so they stay.
# 2026-10-30, round 11's import of the 14 BPL volumes (their first re-OCR):
#   1875BPL 3.0 (moved from 1.5 on IA's text: right -- of 13 sampled listing joins only 1.5 makes,
#     read on the page, 6 harmful (Fry Samuel + Fry William T., Starr & Adams + Starran Ann E, and
#     the running heads "414 JAH—JAM" and "888 WAT—WAY" onto each page's first entry: join_wraps'
#     running-head guard looks only at a page's first line, and margin-ad lines come before
#     these heads in reading order (line 104 and 92)), 3 real run-overs
#     ("Rollhaus Philip ... N. Y. h." + "293 Livingston"), 4 ads or scraps). Pinned so it stays.
WRAP_PINS = {"1876BPL": 3.0, "doggettsnewyorkc1845dogg": 1.75,
             "trowsgeneraldire1915trow": 1.5, "trowsgeneraldire1917trow": 1.75,
             "1869BPL": 3.0, "1871BPL": 3.0, "1879BPL": 1.5, "brooklynnewyorkc1910geor": 3.0,
             "1875BPL": 3.0}


# ==============================================================================================
# The dump
# ==============================================================================================
class WordDump:
    """Stands in for ia_volume_to_jsonl.Item inside sweep(): same `page_lines(leaf)` contract.

    Reads the gzip SEQUENTIALLY -- sweep walks leaves in ascending order, so a forward cursor
    keeps memory at one leaf rather than a whole 2,480-leaf Trow. A backwards request reopens.
    """

    def __init__(self, path: Path, ident: str = ""):
        self.path, self.ident = path, ident
        self._fh = None
        self._rec = None

    def _open(self):
        if self._fh:
            self._fh.close()
        self._fh = gzip.open(self.path, "rt", encoding="utf-8")
        self._rec = None

    def records(self):
        with gzip.open(self.path, "rt", encoding="utf-8") as fh:
            for line in fh:
                yield json.loads(line)

    def page_lines(self, leaf: int):
        words, dims = self.page_words(leaf)
        return (words_to_lines(words), dims) if words is not None else (None, None)

    def page_words(self, leaf: int):
        if self._fh is None or (self._rec is not None and self._rec["leaf"] > leaf):
            self._open()
        while self._rec is None or self._rec["leaf"] < leaf:
            line = self._fh.readline()
            if not line:
                return None, None
            self._rec = json.loads(line)
        if self._rec["leaf"] != leaf:
            return None, None
        dims = tuple(self._rec["page_size"]) if self._rec["page_size"] else None
        return self._rec["lines"], dims

    def page_cont(self, leaf: int):
        """Per line, 1 where a re-OCR'd page's model read the printed line as part of the entry
        above, or None for a leaf the dump has no such reading for (`reocr_pair.py dump`, which
        writes it beside `sources`). The wrap-joiner joins on it; see join_wraps."""
        if self._rec is None or self._rec["leaf"] != leaf:
            return None
        return self._rec.get("cont")

    def page_sources(self, leaf: int):
        """Per line, who read it (`model`, `model-only`, `tesseract`, `bleed`), beside `cont`, or
        None. The joiner caps a model-read start's indent join with it (join_wraps)."""
        if self._rec is None or self._rec["leaf"] != leaf:
            return None
        return self._rec.get("sources")

    def close(self):
        if self._fh:
            self._fh.close()


def replica_urls(ident: str, filename: str) -> list:
    """Direct URLs on each server holding the item, from IA's metadata endpoint.

    Needed because the archive.org/download redirector can pick a storage node that answers 500
    for one item for many minutes on end, while the item's own replicas serve it fine. Measured
    2026-09-22: micro_IABROOKLYN_0003 failed 4/4 through the redirector over ~8 minutes, while a
    curl to ia601602.us.archive.org returned all 2,010,792 bytes at the same time.
    """
    try:
        req = urllib.request.Request(f"https://archive.org/metadata/{ident}",
                                     headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            m = json.load(r)
        servers = m.get("workable_servers") or [s for s in (m.get("d1"), m.get("d2")) if s]
        return [f"https://{s}{m['dir']}/{filename}" for s in servers]
    except Exception:                                      # noqa: BLE001 - fallback only
        return []


def download(url: str, dest: Path, retries: int = 4, fallbacks=()) -> tuple[str, int]:
    """Stream `url` to `dest` via a .part file; return (sha1, bytes). Never holds it in memory:
    the largest volume is 1.6 GB. Each attempt tries `url` and then every fallback (replica)
    before backing off."""
    urls = [url, *fallbacks]
    last = None
    for attempt in range(retries * len(urls)):
        url = urls[attempt % len(urls)]
        part = dest.with_suffix(dest.suffix + ".part")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            h, n = hashlib.sha1(), 0
            with urllib.request.urlopen(req, timeout=300) as r, open(part, "wb") as out:
                want = int(r.headers.get("Content-Length") or 0)
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
                    h.update(chunk)
                    n += len(chunk)
            if want and n != want:
                raise IOError(f"short read: {n} of {want} bytes")
            part.rename(dest)
            return h.hexdigest(), n
        except Exception as e:                             # noqa: BLE001 - retried, then surfaced
            last = e
            part.unlink(missing_ok=True)
            host = url.split("/")[2]
            if (attempt + 1) % len(urls):
                print(f"    ! {e} from {host} -- trying the next replica", file=sys.stderr)
                continue
            wait = 30 * (2 ** (attempt // len(urls)))
            print(f"    ! {e} from {host} -- round {attempt // len(urls) + 1}/{retries} "
                  f"failed on all {len(urls)} sources, retry in {wait}s", file=sys.stderr)
            time.sleep(wait)
    raise RuntimeError(f"fetch failed after {retries} rounds of {len(urls)} sources: "
                       f"{urls[0]} ({last})")


def sha1_file(p: Path) -> tuple[str, int]:
    h, n = hashlib.sha1(), 0
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
            n += len(chunk)
    return h.hexdigest(), n


def write_dump(item: Item, hocr: Path, dest: Path) -> dict:
    """One JSON record per pageindex leaf, in leaf order, empty leaves included -- so the dump's
    leaf count IS the volume's, and leaf L here is hOCR pageindex L is IIIF canvas L."""
    idx = item.index
    tmp = dest.with_suffix(".tmp")
    st = collections.Counter()
    confs = []
    with open(hocr, "rb") as src, gzip.open(tmp, "wt", encoding="utf-8") as out:
        for leaf, (a0, a1, b0, b1) in enumerate(idx):
            src.seek(b0)
            markup = src.read(b1 - b0).decode("utf-8", "replace")
            lines = hocr_words(markup)
            dims = page_dims(markup)
            rec = {"leaf": leaf, "page_size": list(dims) if dims else None,
                   "chars": a1 - a0, "lines": lines}
            out.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
            nw = sum(len(ws) for ws in lines)
            st["leaves"] += 1
            st["leaves_with_text"] += bool(lines)
            st["content_leaves"] += (a1 - a0) > MIN_CHARS_LEAF
            st["lines"] += len(lines)
            st["words"] += nw
            st["chars"] += sum(len(w[5]) for ws in lines for w in ws)
            st["no_page_size"] += dims is None and bool(lines)
            confs.extend(w[4] for ws in lines for w in ws)
    tmp.rename(dest)
    out = dict(st)
    out["mean_wconf"] = round(statistics.fmean(confs), 1) if confs else None
    out["chars_per_content_leaf"] = round(st["chars"] / st["content_leaves"]) \
        if st["content_leaves"] else 0
    return out


# ==============================================================================================
# Eval holdout
# ==============================================================================================
_TOK = re.compile(r"[A-Za-z]{3,}")


def gold_by_volume() -> dict:
    """{ia id (lowercase): {jp2 number: [gold raw_line, ...]}, plus the eval files naming each}."""
    pages = gold_pages()
    want = {pid for pid in pages if pid[0] == "ia"}
    lines = collections.defaultdict(lambda: collections.defaultdict(list))
    sets = collections.defaultdict(set)
    data = REPO / "data"
    for path in sorted(data.glob("*_eval.jsonl")):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                d = json.loads(line)
                ctx = d.get("context") or {}
                img = ctx.get("image")
                if img and img != "?":
                    pid = page_id(img)
                    if pid not in want:
                        continue
                    ident, leaf = pid[1], int(pid[2])
                elif ctx.get("ia_id") and isinstance(ctx.get("leaf"), int):
                    # built by ia_volume_to_jsonl itself (micro13_*, 1906BPL_sample500): already
                    # an hOCR leaf, and verification should find it at offset 0
                    ident, leaf = ctx["ia_id"].lower(), ctx["leaf"]
                else:
                    continue
                lines[ident][leaf].append(d.get("raw_line") or "")
                sets[ident].add(path.name)
    return {k: {"leaves": dict(v), "sets": sorted(sets[k])} for k, v in lines.items()}


# Gold editions the corpus ALSO holds as a different scan. The gold pages are in the twin too,
# under other leaf numbers, and nothing in the gold's image path names it, so without this map
# the twin's gold pages were emitted as ordinary, untagged lines (found 2026-09-28 by a sibling
# session: each gold file fuzzy-matched volume-wide; the twin reads the gold 67-83% EXACT, while
# consecutive editions share ~0.4%). Pair editions by the printed "year ending", never by the
# year in the identifier: 1856BPL is the 1855-56 edition, micro_IABROOKLYN_0034's twin. Keyed by
# gold SET, not by the gold's own volume, because some gold is NYPL-sourced (polk1917) and names
# no IA volume at all. Twins confirmed line by line by the sibling session
# (results/survey_twins_gold.json).
GOLD_TWINS = {                                       # gold set -> other scans of the SAME edition
    "smith1856_eval.jsonl": ["1857BPL"],             # Smith, year ending May 1857
    "smith1855_eval.jsonl": ["1856BPL"],             # Smith, year ending May 1856
    "hearne1852_eval.jsonl": ["hearnesbrooklync1852unse"],
    "ogden1839_eval.jsonl": ["micro_IABROOKLYN_0016"],   # Brooklyn Directory 1839-40
    "franks1786_eval.jsonl": ["newyorkdirectory00durs_0",  # Durst's 1874 reprint
                              "newyorkbrooklynd00durs"],   # 1876 reprint, long s printed as f
    "polk1917_eval.jsonl": ["trowsgeneraldire1917trow"],   # NYPL gold; ABBYY reads the ditto `ii`
    # the 500-line 1906BPL evaluation sample (leaf-keyed, unlabelled, but held out all the same);
    # the 1906 edition is also held as three geor scans, each holding part of the book
    "1906BPL_sample500_eval.jsonl": ["brooklynnewyorkc1906geor", "brooklynnewyorkc00geor",
                                     "brooklynnewyorkc19062geor"],
}
TWIN_MIN_MATCH = 0.5     # a twin page is tagged only when found this convincingly
# Twins the text ranker cannot place -- a part-of-the-book scan, gold sampled ~20 lines a page --
# take their leaves from a page-structure map (survey_twins.py leafmap: each source leaf's modal
# partner by exact line match, with its share and a consistency check against its neighbours).
TWIN_LEAF_MAPS = {"1906BPL_sample500_eval.jsonl": "results/survey_twins_leafmap_1906BPL.json"}
MAP_MIN_SHARE = 0.8      # a mapped partner is used at this share and only if `consistent`
MAP_INTERP = 15          # an unplaceable page inside a mapped range: its nearest mapped neighbours,
MAP_WINDOW = 2           # within this many source leaves each side, interpolate it; this many
                         # leaves either side of that are tagged


def gold_page_key(ctx: dict) -> str:
    """One gold page's identity, IA or NYPL: `ia:<ident>:<jp2>`, `nypl:<id>`, or `leaf:<n>`."""
    img = (ctx or {}).get("image")
    if img and img != "?":
        return ":".join(page_id(img))
    return f"leaf:{(ctx or {}).get('leaf')}"


def twin_gold() -> dict:
    """{twin ident (lower): gold entry} for every GOLD_TWINS twin, built from the gold set's own
    pages, so NYPL-sourced gold (polk1917) is covered too. `leaves` is keyed by a page number:
    the jp2 number for an IA page, else the page's order in the file. It is only a label, since a
    twin's gold is searched for volume-wide. `pages` maps it back to gold_page_key."""
    out = {}
    for set_file, twins in GOLD_TWINS.items():
        path = REPO / "data" / set_file
        if not path.exists():
            continue
        leaves, pages = collections.defaultdict(list), {}
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            key = gold_page_key(d.get("context"))
            n = next((k for k, v in pages.items() if v == key), None)
            if n is None:
                pid = key.split(":")
                n = int(pid[2]) if pid[0] == "ia" and pid[2].isdigit() else 100000 + len(pages)
                pages[n] = key
            leaves[n].append(d["raw_line"])
        lmap = (json.loads((REPO / TWIN_LEAF_MAPS[set_file]).read_text(encoding="utf-8"))
                if set_file in TWIN_LEAF_MAPS else None)
        for t in twins:
            assert t.lower() not in out, f"{t} is a twin of two gold sets -- extend twin_gold"
            out[t.lower()] = {"sets": [set_file], "leaves": dict(leaves), "pages": pages,
                              "twin_of": set_file}
            if lmap is not None:
                entries = lmap["twins"].get(t, {})
                out[t.lower()]["leaf_map"] = {
                    int(k): v["leaf"] for k, v in entries.items()
                    if v["share"] >= MAP_MIN_SHARE and v["consistent"] is True}
                out[t.lower()]["leaf_map_file"] = TWIN_LEAF_MAPS[set_file]
    return out


def locate_by_map(gold: dict) -> tuple[dict, list]:
    """locate_holdout for a twin with a page-structure map. A gold page's source leaf maps to its
    partner. A page the map cannot place, but whose neighbours it does place (the twin holds the
    range, too garbled on that page to match), is tagged by LINEAR interpolation between its
    nearest mapped neighbours, MAP_WINDOW leaves either side. Not a median offset, because the
    geor scans run ~2 leaves per source leaf (blank versos) and the offset drifts across a gap:
    19062geor's 1115 sits between 1112->1037 and 1126->1065, so at 1043. A page outside the
    twin's range is not in the twin."""
    lm = gold["leaf_map"]
    tags, evidence = {}, []
    for n in sorted(gold["leaves"]):
        key = gold["pages"][n]
        src = int(key.split(":")[-1]) if key.split(":")[-1].isdigit() else None
        ev = {"jp2": n, "page": key, "twin_of": gold["twin_of"], "via": "leaf-map"}
        if src in lm:
            tags[lm[src]] = "gold"
            evidence.append({**ev, "leaf": lm[src], "tagged": True})
            continue
        a = max((k for k in lm if src is not None and src - MAP_INTERP <= k < src), default=None)
        b = min((k for k in lm if src is not None and src < k <= src + MAP_INTERP), default=None)
        if a is not None and b is not None:
            at = round(lm[a] + (src - a) * (lm[b] - lm[a]) / (b - a))
            for L in range(at - MAP_WINDOW, at + MAP_WINDOW + 1):
                tags[L] = "gold"
            evidence.append({**ev, "via": "leaf-map-interpolated", "leaf": at,
                             "between": [[a, lm[a]], [b, lm[b]]], "tagged": True})
        else:
            evidence.append({**ev, "leaf": None, "tagged": False})
    for L in list(tags):
        for m in (L - 1, L + 1):
            tags.setdefault(m, "adjacent")
    return tags, evidence


def with_twins(gold: dict) -> dict:
    """gold_by_volume() plus every GOLD_TWINS twin. A twin's entry carries `twin_of`, which makes
    locate_holdout search the whole volume rather than near the jp2 number."""
    out = dict(gold)
    for ident, g in twin_gold().items():
        assert ident not in gold, f"{ident} holds gold of its own AND is a twin -- merge them"
        out[ident] = g
    return out


def locate_holdout(dump: WordDump, gold: dict) -> tuple[dict, list]:
    """Verify each gold jp2 number against the dump text. Returns ({leaf: tag}, evidence).

    For a twin (`gold["twin_of"]`) the jp2 number means nothing, so every leaf is a candidate,
    and a page is tagged only at TWIN_MIN_MATCH or better: an unconvincing best guess would
    miss the gold page and tag one unrelated page instead.

    ⚠️ The twin search assumes a WHOLE-BOOK twin and whole gold pages. Tried on 1906BPL_sample500
    (~20 sampled lines per page) against the geor scans, which each hold only part of the book,
    it placed pages the scan does not hold, at coverage up to 0.87. The right placements scored
    as low as 0.67, so no floor separates them. Twins like that need a page-structure map, not
    this ranker."""
    if gold.get("leaf_map") is not None:
        return locate_by_map(gold)
    want = {}
    for jp2, glines in gold["leaves"].items():
        toks = [set(_TOK.findall(g.lower())) for g in glines]
        want[jp2] = [t for t in toks if t]
    twin = bool(gold.get("twin_of"))
    lo = -1 if twin else min(want) - HOLDOUT_WINDOW
    hi = 10 ** 9 if twin else max(want) + HOLDOUT_WINDOW
    text = {}
    for rec in dump.records():
        if lo <= rec["leaf"] <= hi:
            text[rec["leaf"]] = set(_TOK.findall(
                " ".join(w[5] for ws in rec["lines"] for w in ws).lower()))
    tags, evidence = {}, []
    for jp2, toks in sorted(want.items()):
        def score(leaf):
            vocab = text.get(leaf, set())
            return sum(len(t & vocab) / len(t) >= 0.5 for t in toks) / max(len(toks), 1)

        def coverage(leaf):
            vocab = text.get(leaf, set())
            return sum(len(t & vocab) / len(t) for t in toks) / max(len(toks), 1)
        cands = sorted(text) if twin else range(jp2 - HOLDOUT_WINDOW, jp2 + HOLDOUT_WINDOW + 1)
        # Volume-wide, the thresholded score saturates: in Durst's 1786 reprint, a page of the S
        # entries scored 1.0 against gold page B (`merchant`, `Wall-street` are everywhere), tied
        # with the true page and won the tie. Mean token coverage separates them (0.56 vs 0.93).
        best = max(cands, key=(lambda L: (coverage(L), score(L))) if twin
                   else (lambda L: (score(L), -abs(L - jp2))))
        s = score(best)
        # An unconvincing match marks the jp2 number itself as well: a false "gold" costs one
        # leaf of training data, a missed one is a leak.
        if twin:
            chosen = {best} if s >= TWIN_MIN_MATCH else set()
        else:
            chosen = {best} if s >= 0.5 else {best, jp2}
        for L in chosen:
            tags[L] = "gold"
        evidence.append({"jp2": jp2, "leaf": best, "match": round(s, 2),
                         **({"coverage": round(coverage(best), 3)} if twin else {}),
                         "gold_lines": len(toks), "offset": best - jp2,
                         **({"twin_of": gold["twin_of"], "page": gold["pages"][jp2],
                             "tagged": bool(chosen)} if twin else {})})
    for L in list(tags):
        for n in (L - 1, L + 1):
            tags.setdefault(n, "adjacent")
    return tags, evidence


# ==============================================================================================
# Per volume
# ==============================================================================================
def sidecar_path(ident: str) -> Path:
    safe = "".join(c if (c.isalnum() or c in "._-") else "_" for c in ident)[:90]
    return SIDECARS / f"ia_{safe}.json"


def load_volumes() -> list:
    vols = []
    for p in sorted(SIDECARS.glob("ia_*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        dv = d.get("derivatives") or {}
        vols.append({"id": d["id"], "path": p, "doc": d,
                     "bytes": dv.get("hocr_bytes") or 0, "sha1": dv.get("hocr_sha1"),
                     "engine": ((d.get("catalog_says") or {}).get("ia") or {}).get("ocr")})
    return sorted(vols, key=lambda v: (v["bytes"], v["id"]))


def git_rev() -> str:
    try:
        rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO,
                             capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "data_prep/"], cwd=REPO,
                               capture_output=True, text=True).stdout.strip()
        return rev + ("-dirty" if dirty else "")
    except Exception:                                      # noqa: BLE001
        return "unknown"


def paths(ident: str) -> dict:
    return {k: OUT / f"{ident}_{k}" for k in
            ("words.jsonl.gz", "lines.jsonl.gz", "dropped.txt.gz")}


DITTO_DECISIONS = HERE / "ditto_decisions.json"


def confirmed_dittos(ident: str) -> tuple:
    """The ditto marks hadro confirmed for this volume off the page images (ditto_decisions.json).
    They skip the gate's share floors, never its name-follower ratio."""
    if not DITTO_DECISIONS.exists():
        return ()
    vol = json.loads(DITTO_DECISIONS.read_text(encoding="utf-8"))["volumes"].get(ident) or {}
    return tuple(vol.get("confirmed") or ())


def column_widths(ident: str, side_doc: dict) -> dict:
    """{leaf: its widest column tile's width} for a re-OCR'd volume, from the staging's boxes.json
    under the sidecar's `reocr.root` (sweep's `col_widths`, PIPELINE #35 (6b)); {} for any other.
    A tile's box is its column padded on both sides, so a line inside it fits the column."""
    root = (side_doc.get("reocr") or {}).get("root")
    f = REPO / root / "boxes.json" if root else None
    if f is None or not f.exists():
        return {}
    out = {}
    for key, box in json.loads(f.read_text(encoding="utf-8")).items():
        vol, fname = key.split("/")
        if vol != ident:
            continue
        leaf = int(fname[:-4].rsplit("_c", 1)[0].rsplit("_", 1)[1])
        out[leaf] = max(out.get(leaf, 0), box[2] - box[0])
    return out


def derive(ident: str, holdout: dict) -> dict:
    """Filter the dump into candidate lines. Offline; the same code path as a live harvest."""
    p = paths(ident)
    confirmed = confirmed_dittos(ident)
    side = SIDECARS / f"ia_{ident}.json"
    side_doc = json.loads(side.read_text(encoding="utf-8")) if side.exists() else {}
    ocr = ((side_doc.get("catalog_says") or {}).get("ia") or {}).get("ocr") or ""
    prev = ((side_doc.get("harvest") or {}).get("filtered") or {}).get("wrap_calibration")
    abbyy8 = ocr.startswith("ABBYY FineReader 8")   # fix_digit_s was measured on this engine
    film = bool((side_doc.get("reocr") or {}).get("film"))   # the microfilm's re-dump (PIPELINE #49)
    dump = WordDump(p["words.jsonl.gz"], ident)
    content, reocr = [], False
    for r in dump.records():
        if r["chars"] > MIN_CHARS_LEAF:
            content.append(r["leaf"])
        reocr = reocr or "cont" in r
    catalog_pub, year = lookup_master(ident)
    publisher, why = tag_publisher(catalog_pub)
    wraps = calibrate_indent(dump, content, split_columns=True, prev=prev)
    if ident in WRAP_PINS:       # held where it was (WRAP_PINS); the calibration stays on record
        wraps.update({"indent_ratio": WRAP_PINS[ident], "pinned": True})
    if prev and prev.get("indent_ratio") != wraps["indent_ratio"]:
        # never silently: each move so far needed an image check to judge (WRAP_PINS)
        print(f"  !! {ident}: wrap threshold {prev.get('indent_ratio')} -> {wraps['indent_ratio']} "
              + ("(WRAP_PINS)" if wraps.get("pinned") else
                 f"({wraps.get('reason')}; mark share {wraps.get('mark_share')}, trough "
                 f"{wraps.get('trough_pairs')}/{wraps.get('mode_pairs')}) -- read a sample of the "
                 f"joins that change before it stands, or pin it"), file=sys.stderr, flush=True)
        wraps["moved_from"] = prev.get("indent_ratio")
    if reocr:                    # a re-OCR'd volume: how far its model-read starts may join
        wraps.update(start_cap(dump, content, wraps["indent_ratio"]))
    col_widths = column_widths(ident, side_doc)
    tmp_l = p["lines.jsonl.gz"].with_suffix(".tmp")
    tmp_d = p["dropped.txt.gz"].with_suffix(".tmp")
    with gzip.open(tmp_l, "wt", encoding="utf-8") as out_fh, \
            gzip.open(tmp_d, "wt", encoding="utf-8") as dropped_fh:
        stats, reasons, ad_scores, ditto, band = sweep(
            dump, publisher, year, content, True, None, True, dropped_fh, out_fh,
            holdout=holdout, indent_ratio=wraps["indent_ratio"], split_columns=True,
            confirmed_marks=confirmed, digit_s=abbyy8, model_start_cap=wraps.get("start_cap"),
            col_widths=col_widths, neighbour_guard=film)
    dump.close()
    tmp_l.rename(p["lines.jsonl.gz"])
    tmp_d.rename(p["dropped.txt.gz"])
    cand = stats["raw"] - stats["joins"]
    return {
        "publisher_tag": publisher, "publisher_tag_note": why or None, "year_tag": year or None,
        "hocr_lines": stats["raw"], "wrap_joins": stats["joins"], "candidates": cand,
        **({"neighbour_guard": True} if film else {}),
        "wrap_calibration": wraps,
        **({"model_runovers": stats["model_runovers"],
            "cont_dropped_leaves": stats["cont_dropped_leaves"]} if stats["model_runovers"] else {}),
        "column_splits": {"lines": stats["splits"], "leaves": stats["split_leaves"]},
        "side_bands": {"words": stats["band_words"], "leaves": stats["band_leaves"]},
        "marker_fixes": stats["marker_fixes"],
        **({"digit_fixes": stats["digit_fixes"]} if abbyy8 else {}),
        "kept": stats["kept"], "keep_rate": round(stats["kept"] / cand, 4) if cand else None,
        "dropped": dict(sorted(reasons.items(), key=lambda kv: -kv[1])),
        "ditto_marks": ditto["marks"] if ditto else [],
        "ditto_applied": ditto["applied"] if ditto else 0,
        **({"ditto_confirmed": list(confirmed)} if confirmed else {}),
        "band": band,
        "top_ad_leaves": [leaf for leaf, _ in sorted(ad_scores, key=lambda kv: -kv[1])[:10]],
        "filters_at": git_rev(),
        "derived": _dt.date.today().isoformat(),
    }


def harvest_one(v: dict, gold: dict, keep_hocr: bool) -> dict:
    ident = v["id"]
    OUT.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    p = paths(ident)
    item = Item(ident, CACHE)
    hocr = CACHE / f"{ident}_hocr.html"
    preexisting = hocr.exists() and hocr.stat().st_size > 0
    h = {"fetched": _dt.date.today().isoformat()}
    t0 = time.time()
    try:
        _ = item.index                                     # pageindex first: small, and required
        if preexisting:
            sha, n = sha1_file(hocr)
            h["hocr_source"] = "cache"
        else:
            sha, n = download(f"{DL}/{ident}/{ident}_hocr.html", hocr,
                              fallbacks=replica_urls(ident, f"{ident}_hocr.html"))
            h["hocr_source"] = "download"
    except Exception as e:                                 # noqa: BLE001
        return {"status": "fetch-failed", "error": str(e)[:300], **h}
    h.update({"hocr_sha1": sha, "hocr_bytes": n,
              "sha1_matches_census": (sha == v["sha1"]) if v["sha1"] else None,
              "fetch_s": round(time.time() - t0)})
    if v["sha1"] and sha != v["sha1"]:
        print(f"    ! sha1 differs from the 2026-09-12 census -- IA re-derived this hOCR",
              file=sys.stderr)

    try:
        h["dump"] = write_dump(item, hocr, p["words.jsonl.gz"])
        h["status"] = "no-hocr" if h["dump"]["words"] == 0 else "ok"
        holdout, evidence = {}, []
        g = gold.get(ident.lower())
        if g:
            holdout, evidence = locate_holdout(WordDump(p["words.jsonl.gz"]), g)
        if ident.lower() in BANNED_IA_ITEMS:
            # a held-out VOLUME (verify_harvest_leakage.BANNED_IA_ITEMS): every leaf is off
            # limits, and the verified gold leaves keep their sharper tag
            g = g or {"sets": [], "leaves": {}}

            for L in range(h["dump"]["leaves"]):
                holdout.setdefault(L, "volume")
        if holdout:
            _tag_dump(p["words.jsonl.gz"], holdout)
            h["eval_holdout"] = {
                "sets": g["sets"], "evidence": evidence,
                "gold_leaves": sorted(L for L, t in holdout.items() if t == "gold"),
                "adjacent_leaves": sorted(L for L, t in holdout.items() if t == "adjacent"),
                "whole_volume": ident.lower() in BANNED_IA_ITEMS,
                **({"twin_of": g["twin_of"]} if g.get("twin_of") else {})}
        if h["status"] == "ok":
            h["filtered"] = derive(ident, holdout)
        h["words_gz_bytes"] = p["words.jsonl.gz"].stat().st_size
    except Exception as e:                                 # noqa: BLE001 - a bug, not the network
        h.update({"status": "derive-failed", "error": f"{type(e).__name__}: {e}"[:300]})
    finally:
        if not preexisting and not keep_hocr and hocr.exists():
            hocr.unlink()                                  # peak disk stays at one volume
            h["hocr_deleted"] = True
    h["elapsed_s"] = round(time.time() - t0)
    return h


def _tag_dump(path: Path, holdout: dict):
    """Stamp `eval_holdout` into the dump's own leaf records, so the raw asset carries the mark
    too and not only the filtered lines derived from it."""
    tmp = path.with_suffix(".tmp")
    with gzip.open(path, "rt", encoding="utf-8") as src, \
            gzip.open(tmp, "wt", encoding="utf-8") as out:
        for line in src:
            rec = json.loads(line)
            if rec["leaf"] in holdout:
                rec["eval_holdout"] = holdout[rec["leaf"]]
                line = json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n"
            elif "eval_holdout" in rec:
                # `holdout` is always the volume's complete map, so a stamp outside it is stale
                # (a re-located twin page); the dump must say exactly what the sidecar says
                del rec["eval_holdout"]
                line = json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n"
            out.write(line)
    tmp.rename(path)


def save(v: dict, harvest: dict):
    doc = json.loads(v["path"].read_text(encoding="utf-8"))   # re-read: never clobber others
    doc["harvest"] = harvest
    v["path"].write_text(json.dumps(doc, indent=1), encoding="utf-8")
    v["doc"] = doc


def done(v: dict) -> bool:
    h = v["doc"].get("harvest") or {}
    return h.get("status") in ("ok", "no-hocr") and paths(v["id"])["words.jsonl.gz"].exists()


# ==============================================================================================
# Report
# ==============================================================================================
def engine_class(engine) -> str:
    e = (engine or "none").lower()
    if "tesseract" in e:
        return "tesseract"
    m = re.search(r"abbyy finereader (\d+)", e)
    return f"abbyy-{m.group(1)}" if m else e


def report(vols: list) -> int:
    rows = [(v, v["doc"].get("harvest") or {}) for v in vols]
    st = collections.Counter(h.get("status", "pending") for _, h in rows)
    print(f"{len(vols)} IA volumes: " + ", ".join(f"{k} {n}" for k, n in st.most_common()))
    ok = [(v, h) for v, h in rows if h.get("status") == "ok"]
    if not ok:
        return 0
    by_class = collections.defaultdict(list)
    for v, h in ok:
        by_class[engine_class(v["engine"])].append(h["dump"]["chars_per_content_leaf"])
    med = {c: statistics.median(xs) for c, xs in by_class.items()}
    print("\nchars per content leaf, by OCR engine class (median, n):")
    for c, xs in sorted(by_class.items()):
        print(f"  {c:12} {med[c]:>7,.0f}  n={len(xs)}")
    dead = [(v["id"], h["dump"]["chars_per_content_leaf"], engine_class(v["engine"]))
            for v, h in ok
            if h["dump"]["chars_per_content_leaf"] < DEAD_OCR_RATIO * med[engine_class(v["engine"])]]
    print(f"\ndead-ocr (< {DEAD_OCR_RATIO:.0%} of class median): {len(dead)}")
    for d in dead:
        print(f"  {d[0]:40} {d[1]:>6} chars/leaf  ({d[2]})")
    words = sum(h["dump"]["words"] for _, h in ok)
    kept = sum(h["filtered"]["kept"] for _, h in ok if h.get("filtered"))
    gz = sum(h.get("words_gz_bytes", 0) for _, h in ok)
    hb = sum(h.get("hocr_bytes", 0) for _, h in ok)
    print(f"\n{words:,} words, {kept:,} candidate lines kept; dumps {gz / 1e9:.2f} GB "
          f"from {hb / 1e9:.2f} GB of hOCR ({gz / hb:.1%})")
    changed = [v["id"] for v, h in ok if h.get("sha1_matches_census") is False]
    print(f"hOCR re-derived by IA since the census: {len(changed)} {changed[:10]}")
    held = [(v["id"], h["eval_holdout"]) for v, h in ok if h.get("eval_holdout")]
    print(f"\neval holdout marked on {len(held)} volumes:")
    for ident, e in held:
        offs = collections.Counter(x["offset"] for x in e["evidence"])
        weak = [x for x in e["evidence"] if x["match"] < 0.5]
        print(f"  {ident:40} gold leaves {len(e['gold_leaves']):>3}  jp2->leaf offsets "
              f"{dict(offs)}{'  ⚠ weak match ' + str(len(weak)) if weak else ''}")
    failed = [(v["id"], h.get("error")) for v, h in rows if h.get("status") == "fetch-failed"]
    for f in failed:
        print(f"  fetch-failed {f[0]}: {f[1]}")
    return 0


# ==============================================================================================
def _self_test() -> int:
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    recs = [{"leaf": 0, "page_size": None, "chars": 0, "lines": []},
            {"leaf": 1, "page_size": [2000, 3000], "chars": 900,
             "lines": [[[100, 100, 200, 118, 90, "Smith"], [210, 100, 400, 118, 80, "John"]]]},
            {"leaf": 3, "page_size": [2000, 3000], "chars": 900,
             "lines": [[[100, 100, 200, 118, 90, "Jones"], [210, 102, 400, 120, 80, "Ann"]]]}]
    p = tmp / "x_words.jsonl.gz"
    with gzip.open(p, "wt") as f:
        for r in recs:
            f.write(json.dumps(r) + "\n")
    d = WordDump(p)
    assert d.page_lines(1) == ([((100, 100, 400, 118), "Smith John")], (2000, 3000))
    assert d.page_lines(2) == (None, None), "a missing leaf is empty, not the next leaf"
    assert d.page_lines(3)[0] == [((100, 100, 400, 120), "Jones Ann")]
    assert d.page_lines(1)[0][0][1] == "Smith John", "a backwards request reopens"
    assert d.page_lines(9) == (None, None)

    # holdout: the jp2 number says 2, the text is on leaf 3 -- the text wins, both neighbours
    # of the verified leaf are marked adjacent, and the jp2 number is NOT gold
    tags, ev = locate_holdout(WordDump(p), {"leaves": {2: ["Jones Ann, cartman"]}, "sets": []})
    assert tags == {3: "gold", 2: "adjacent", 4: "adjacent"}, tags
    assert ev[0]["offset"] == 1 and ev[0]["match"] == 1.0, ev
    # no convincing match anywhere -> the jp2 number is marked too, rather than trusting a guess
    tags, _ = locate_holdout(WordDump(p), {"leaves": {1: ["Zebedee Quux, cartman"]}, "sets": []})
    assert tags[1] == "gold", tags

    _tag_dump(p, {3: "gold"})
    assert [r.get("eval_holdout") for r in WordDump(p).records()] == [None, None, "gold"]
    assert engine_class("ABBYY FineReader 8.0") == "abbyy-8"
    assert engine_class("tesseract 5.3.0-6-g76ae") == "tesseract"
    # a twin placed by page-structure map: mapped, interpolated across a garbled gap, or absent
    g = {"twin_of": "s.jsonl", "leaves": {0: ["a"], 1: ["b"], 2: ["c"]},
         "pages": {0: "leaf:10", 1: "leaf:15", 2: "leaf:90"},
         "leaf_map": {10: 20, 12: 24, 18: 36}}
    tags, ev = locate_by_map(g)
    assert tags[20] == "gold" and tags[19] == tags[21] == "adjacent", tags
    assert ev[1]["leaf"] == 30 and all(tags[L] == "gold" for L in range(28, 33)), \
        "15 lies between 12->24 and 18->36: linear, at 30"
    assert ev[2]["tagged"] is False and not any(80 <= L <= 200 for L in tags), \
        "a page outside the twin's mapped range is not in the twin"
    print("self-test OK", file=sys.stderr)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ids", default=None, help="comma list of IA identifiers (default: all)")
    ap.add_argument("--limit", type=int, default=None, help="stop after N volumes this run")
    ap.add_argument("--max-mb", type=float, default=None,
                    help="skip volumes whose hOCR exceeds this (the four >500 MB Trows)")
    ap.add_argument("--redo", action="store_true", help="re-harvest volumes already done")
    ap.add_argument("--keep-hocr", action="store_true", help="do not delete downloaded hOCR")
    ap.add_argument("--pause", type=float, default=3.0, help="seconds between volumes")
    ap.add_argument("--rederive", action="store_true",
                    help="re-run the filters over existing dumps; no network")
    ap.add_argument("--relocate-holdout", action="store_true",
                    help="re-find the gold pages in already-harvested volumes (default: the "
                         "GOLD_TWINS twins), stamp the dump, and re-derive their lines")
    ap.add_argument("--plan", action="store_true", help="list what would run and stop")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return _self_test()

    vols = load_volumes()
    if args.ids:
        want = set(args.ids.split(","))
        vols = [v for v in vols if v["id"] in want]
        missing = want - {v["id"] for v in vols}
        if missing:
            print(f"no IA sidecar for: {sorted(missing)}", file=sys.stderr)
    if args.report:
        return report(vols)

    if args.relocate_holdout:
        gold = with_twins(gold_by_volume())
        twins = {t.lower() for ts in GOLD_TWINS.values() for t in ts}
        todo = [v for v in vols if (v["doc"].get("harvest") or {}).get("status") == "ok"
                and v["id"].lower() in gold and (args.ids or v["id"].lower() in twins)]
        for v in todo:
            h, g = v["doc"]["harvest"], gold[v["id"].lower()]
            holdout, evidence = locate_holdout(WordDump(paths(v["id"])["words.jsonl.gz"]), g)
            if holdout:
                _tag_dump(paths(v["id"])["words.jsonl.gz"], holdout)
            h["eval_holdout"] = {
                "sets": g["sets"], "evidence": evidence,
                "gold_leaves": sorted(L for L, t in holdout.items() if t == "gold"),
                "adjacent_leaves": sorted(L for L, t in holdout.items() if t == "adjacent"),
                "whole_volume": v["id"].lower() in BANNED_IA_ITEMS,
                **({"twin_of": g["twin_of"]} if g.get("twin_of") else {})}
            h["filtered"] = derive(v["id"], holdout)
            save(v, h)
            print(f"{v['id']}: gold leaves {h['eval_holdout']['gold_leaves']} "
                  f"{[(e['jp2'], e['leaf'], e.get('match', e.get('via'))) for e in evidence]}",
                  file=sys.stderr)
        return 0

    if args.rederive:
        # derive-failed is included: its dump was written before the filters broke, so fixing
        # the bug and re-deriving costs no download
        todo = [v for v in vols if (v["doc"].get("harvest") or {}).get("status")
                in ("ok", "derive-failed") and paths(v["id"])["words.jsonl.gz"].exists()]
        for i, v in enumerate(todo, 1):
            h = v["doc"]["harvest"]
            held = h.get("eval_holdout") or {}
            holdout = {L: "gold" for L in held.get("gold_leaves", [])}
            holdout.update({L: "adjacent" for L in held.get("adjacent_leaves", [])})
            if held.get("whole_volume"):
                for L in range(h["dump"]["leaves"]):
                    holdout.setdefault(L, "volume")
            h["filtered"] = derive(v["id"], holdout)
            h["status"] = "ok"
            h["words_gz_bytes"] = paths(v["id"])["words.jsonl.gz"].stat().st_size
            h.pop("error", None)
            save(v, h)
            print(f"[{i}/{len(todo)}] {v['id']}: kept {h['filtered']['kept']:,}", file=sys.stderr)
        return 0

    todo = [v for v in vols if args.redo or not done(v)]
    if args.max_mb:
        big = [v["id"] for v in todo if v["bytes"] > args.max_mb * 1e6]
        todo = [v for v in todo if v["bytes"] <= args.max_mb * 1e6]
        if big:
            print(f"deferred (> {args.max_mb:.0f} MB): {big}", file=sys.stderr)
    if args.limit:
        todo = todo[:args.limit]
    total = sum(v["bytes"] for v in todo)
    print(f"{len(todo)} volumes to harvest, {total / 1e9:.2f} GB of hOCR "
          f"({len(vols) - len(todo)} done or deferred)", file=sys.stderr)
    if args.plan:
        for v in todo:
            print(f"  {v['bytes'] / 1e6:>8.1f} MB  {v['id']}")
        return 0

    gold = with_twins(gold_by_volume())
    got = 0
    for i, v in enumerate(todo, 1):
        print(f"[{i}/{len(todo)}] {v['id']}  {v['bytes'] / 1e6:.0f} MB  "
              f"(done {got / 1e9:.2f} of {total / 1e9:.2f} GB)", file=sys.stderr)
        try:
            h = harvest_one(v, gold, args.keep_hocr)
        except Exception as e:                             # noqa: BLE001 - register, move on
            h = {"status": "fetch-failed", "error": f"{type(e).__name__}: {e}"[:300],
                 "fetched": _dt.date.today().isoformat()}
        save(v, h)
        got += v["bytes"]
        f = h.get("filtered") or {}
        print(f"    {h['status']}  {h.get('dump', {}).get('words', 0):,} words  "
              f"kept {f.get('kept', 0):,} ({f.get('keep_rate') or 0:.1%})  "
              f"{h.get('elapsed_s', 0)}s{'  HOLDOUT' if h.get('eval_holdout') else ''}"
              f"{'  ' + h['error'] if h.get('error') else ''}", file=sys.stderr)
        time.sleep(args.pause)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
