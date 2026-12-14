#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""
Turn an ENTIRE Internet Archive volume into the `{raw_line, context, record}` JSONL that
`eval/qwen_predict.py` consumes -- the missing first stage of a whole-volume extraction run.

Every `data/*_eval.jsonl` in this repo is hand-built gold from *sampled* pages
(directory-pipeline -> Surya -> make_gold_tool.py). That path is right for an eval panel and
wrong for a volume: it is human-paced and it covers ~50 lines per book. This reads IA's own
hOCR for all ~1,250 leaves and emits ~200k candidate lines with no OCR spend and no GPU.

    # 1. build the lines (CPU + network only; fine on a laptop)
    python3 data_prep/ia_volume_to_jsonl.py --ident 1906BPL --out data/1906BPL_lines.jsonl

    # 2. look at what the filter threw away BEFORE you trust it
    python3 data_prep/ia_volume_to_jsonl.py --ident 1906BPL --dump-dropped /tmp/dropped.txt

    # 3. run the model (this is the part that wants a GPU)
    python3 eval/qwen_predict.py --base-model Qwen/Qwen3.5-4B \
        --model ~/Downloads/scale-runs/adapters/4b-100k \
        --gold data/1906BPL_lines.jsonl --target yaml --batch-size 128 \
        --out data/preds_4b_1906BPL.txt

    python3 data_prep/ia_volume_to_jsonl.py --self-test    # offline; no network, no model

There is no `--gold` to score against and that is expected: a volume sweep is a production
run, not a measurement. The measurement is the frozen 21-volume panel. `record` is emitted as
an empty stub because `qwen_predict.py` reads only `raw_line` and `context`; the stub exists
so the file is shape-compatible with everything else in `data/`.

Why hOCR and not `_djvu.txt`
---------------------------
Measured in historical-ocr-eval: `_djvu.txt` flattens multi-column pages -- several directory
entries merge onto one text line -- and scores CER-all 0.723 against 0.159 for the same page
rebuilt from `_hocr.html` `ocr_line` elements. Same words, 4.5x the error, purely from line
segmentation. Never read the djvu derivative for this corpus.

The filters, and what they are worth
------------------------------------
Two stages, and the honest summary is that only the first one is calibrated.

**Text** (ported from `harvest_occupations.py:gather_lines`): drops page numbers, ALL-CAPS
running heads, sub-8-char fragments, and non-ASCII garbage. Measured on 14 seeded-random
leaves of 1906BPL: keeps **76%** -- and whole-volume it keeps **72.5%**, so quote the second
number, not the first (docs/FIGURE_AUDIT.md). That is a deliberately permissive filter -- built to
feed Gemini, which then discarded non-entries by returning an empty occupation. It is NOT an
entry detector, and it happily passes advertising copy ("Seventh Ave. and Union St.,").

**Geometry** (new here): the hOCR carries boxes, and historical-ocr-eval established they are
trustworthy for this corpus (`under% 0.0`, IoU 0.724). Display ads and section headings are set
in larger type and run wider than body entries, so per page we drop lines taller than 2x the
page's own median line height (`bigtype`) or wider than 1.4x its own BODY line width
(`banner`). Both are judged against the page's own distribution, so no column count is needed
and the same thresholds work on an 1786 single-column folio and a 1933 six-column Polk.

`banner` was measured on six leaves as "32 drops, no false positives found" and that was wrong.
At 300 leaves it was killing 1,038 entry-shaped lines to catch 951 non-entries -- a coin flip --
because its normalizer was a plain median over a BIMODAL width distribution, dragged down into
the body by the page's own short fragments. Corrected 2026-09-13; `body_width` carries the
measurement, and `geom_reject` carries the post-mortem on how six leaves hid it.

It was wrong a second way on a single ragged-right column. Durham NC 1907 (cold test, 2026-12-10)
lost 14% of its lines to `banner`, most of them long entries, which run far past 1.4 body widths
where nothing to their right stops them. Since 2026-12-13, on a page whose text block is one
column wide, a line that reads like an entry and fits the block is kept (`one_column`,
BANNER_ENTRY), except in a volume whose OCR runs lines across a gutter (MERGED_SPLIT_SHARE). The
run says how many it kept and warns when `banner` still cuts 5% of the lines (`banner_report`).

**Wrapped entries are joined first** (see `join_wraps`) -- 37,196 joins in 1906BPL's 329,989
lines. The indent that marks a run-over is read from the swept leaves (`calibrate_indent`) and
printed at the start of the run, with a warning where the layout is not a hanging indent
(`layout_warnings`); `--indent-ratio` pins it. Lines tesseract read across a gutter are cut
first (`split_merged_columns`; `--no-split-columns`). Both have been the CLI's default since
2026-12-13, as they were the New York run's; the counts here were measured before, at 3.0
without splitting. End to end, WHOLE VOLUME: 329,989 hOCR lines -> 292,793 candidate entries ->
**205,103 kept (70.1%)**. Before the `body_width` correction that was 199,012 (68.0%), so the
fix returned **6,091 lines**, disproportionately real entries -- `banner` drops fell 9,492 ->
3,401 with advertising retention unchanged.

Checked on a deliberately opposite volume, `micro_IABROOKLYN_0013` (1836/37 Brooklyn, SINGLE
column, tesseract-on-microfilm rather than ABBYY-on-scan -- the thin tier). Whole volume, 100
content leaves: 3,676 lines -> 3,460 candidates -> **2,899 kept (83.8%)** (2,889 / 83.5% before
the correction), in under a minute. `banner` there caught the volume's display advertising
("IMPORTER of CHINA, GLASS & ...", "SHEFFIELD & BIRMINGHAM SILVER PLATED") and still does --
keeping those two is why the winning normalizer is a body median and not a p90. `bigtype` and
`short` caught tesseract noise. The thresholds are ratios against each page's own distribution,
which is why one setting spans a single-column 1836 microfilm and a two-column 1906 scan without
tuning.

**Two things this deliberately does NOT do.** It does not detect columns -- see `page_geometry`
for the measured reason that failed. And `--drop-off-margin` is opt-in rather than default,
because the three extra points it buys come partly out of real entries; see `margin_reject`.

Neither stage is validated against gold, because no box-level gold exists for this task. So
`--dump-dropped` writes every rejected line with its reason, and you should **read it before
running a model over the survivors**. Selecting only on what a filter kept, and never looking
at what it cut, is the recurring trap this project has already paid for three times.

Boxes are recorded in the hOCR's own pixel space (the jp2's), NOT the space of any JPEG you
may later download -- IA's derivative images are often resized. `context.page_size` is stored
alongside so a later `#xywh=` can be scaled correctly. An unscaled box is a silent, plausible
looking lie.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import html as _html
import json
import re
import statistics
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MASTER = REPO / "data_prep" / "master_directories.csv"
DL = "https://archive.org/download"

WORD_RE = re.compile(
    r'<span class="ocrx_word"[^>]*title="bbox (\d+) (\d+) (\d+) (\d+); x_wconf (\d+)[^"]*"[^>]*>(.*?)</span>',
    re.S,
)
# `bbox` need not be the FIRST property of the title. ABBYY writes title="bbox 0 0 2550 3301",
# but tesseract writes title="image &quot;/tmp/x.jp2&quot;; bbox 0 0 2572 4507; ppageno 0; ...".
# Anchoring on title="bbox silently returned None for every leaf of every tesseract volume, so
# `context.page_size` was null on all 2,889 lines of micro_IABROOKLYN_0013 -- and page_size is
# what makes a stored box scalable to a downloaded JPEG. An unscaled box is a plausible-looking
# lie, so this was that lie across a whole OCR tier. The geometry filter was unaffected: it uses
# per-page medians of the line boxes themselves and never reads page dims.
PAGE_BBOX_RE = re.compile(
    r'<div class="ocr_page"[^>]*?title="[^"]*?\bbbox (\d+) (\d+) (\d+) (\d+)')
TAG_RE = re.compile(r"<[^>]+>")

# --- text filter (harvest_occupations.py:gather_lines) ----------------------------------------
_PAGE_NUM = re.compile(r"^\W*\d{1,4}\W*$")
_HAS_LOWER = re.compile(r"[a-z]")

# --- geometry thresholds (find_ad_pages.py) ---------------------------------------------------
BIG_RATIO = 2.0          # a line this many times the page's median line HEIGHT is display type
# ...and this many times the page's BODY line width is a banner. Not a column width -- no column
# is detected anywhere here, and page_geometry() explains at length why column detection was
# tried and removed (one_column only asks whether a page's whole text block is one column wide).
# On a listing page a body line spans one column, so the body line width IS about one column wide
# in practice, which is what makes the threshold mean "crosses columns" without ever needing to
# find one.
#
# 1.5x THE PLAIN MEDIAN WAS THE ORIGINAL SETTING AND IT WAS A COIN FLIP. Measured 2026-09-13 on 300
# random content leaves of 1906BPL (49,918 lines surviving text+bigtype): it killed 1,038
# entry-shaped lines to catch 951 non-entries -- a 1:0.9 ratio. The rule was not mis-tuned, its
# NORMALIZER was contaminated; see page_geometry.body_width(). Against `body_width` the same
# separation needs only 1.4. See BODY_WIDTH_FLOOR for the measurement table.
WIDE_RATIO = 1.4
# ...except, on a re-OCR'd leaf, a line no wider than the leaf's widest column tile that reads like
# an entry (a capitalised word, after any ditto dash, then lowercase and a digit; PIPELINE #35
# (6b)). On a page of short ditto lines the body width is the dittos' (`—Wm h 12 X`) and a
# full-column entry runs past 1.4 of it: Trow 1914's three parts lost 9-12% of their lines as
# banners, Brooklyn 1912's copies ~7.5% (`ALFORD F. A. CO., fixtures, 1029`, `Molther Wm R
# cashier 29 W 34th Mhtn h 522 Greene av`). Over the 123 re-OCR'd book volumes 165,290 banner
# drops fit a tile column and read so; 36,748 fit one and do not, nearly all ad copy, and stay cut.
# 2026-12-13 (release review fix 3): the shape also takes a residence word where there is no
# number (`h West Durham`, `bds Sans Souci`, Fort Wayne 1900's `r same.`, `b Aldine` and `Co,
# res`) and a mark before the name: a ditto quote (`" Jas S (Abrams & Co) h New London Conn`), the
# M' some early Brooklyn books print as a quote (`‘Narney Hugh`), or the marker Durham 1907 prints
# for its Black residents (`•Adams Louis`, `*Thomas Ida`, `♦'Thomas Henry`) and Brooklyn's 1830s-50s
# books print as `*`. Without the marks the rescue below kept the unmarked entries and cut the
# marked ones: 147 of Durham's 1,439. Read against the page images (2026-12-13, New York survey
# volumes, random samples): by a residence word, 40 of 40 kept through a tile were entries and 25
# of 26 on a one-column listing page; by a mark, 34 of 40 and 9 of 11 (the misses Trow's keyword
# cards, `*Lawyer, Commissioner ...`, and ad fragments). Most other misses sit on pages outside
# the listing (almanac, ads, front matter), which the survey's scope drops later.
BANNER_ENTRY = re.compile(
    r"^(?:[—\-–\"“'‘’*•♦]+\s*)?[A-Z][A-Za-z'’]+\b.*[a-z].*(?:\d|\b(?:h|r|b|bds|res)\b)")
# ...and on a page with no tile, a line that fits the page's text block, where that block is one
# column (one_column): Durham 1907 prints a single ragged-right column 1,290 px wide whose body
# lines run 750, and `banner` cut 1,691 of its lines (14%), most of them entries. One column = a
# block (p95 of right edges less p5 of left) at most BLOCK_ONE_COLUMN body widths across. The two
# kinds of page do not separate cleanly there. Durham's listing pages run 1.26-2.24 (p5 1.58, p95
# 2.06); its leaf 187 is one column at 2.24 and keeps its `banner` cuts (9 entries). Of 1,239
# 1906BPL pages, 36 measure under 2.2: an advertiser index (leaf 6, 2.05) and almanac copy (leaf
# 130, 2.07) are two columns judged one, though no line on them is kept for it. Its two-column
# listing pages run down to 2.23 (leaves 594, 610), so a higher bound would judge them one column,
# where a wide line that reads like an entry is more likely two run across the gutter. A rescued
# line is at most RESCUE_MAX body widths: micro13 leaf 85's lines the OCR ran across both columns
# are 2.16.
BLOCK_ONE_COLUMN = 2.2
BLOCK_TOL = 1.03
RESCUE_MAX = 2.0
# Where the OCR runs lines across a gutter, page shape cannot tell a long entry from two merged
# ones (`Jesberger David, tailor, b. 127 Meserole Johnson James, seaman`): Brooklyn microfilm
# micro_IABROOKLYN_0034 and 0036 would get back 140-157 lines each, most of them merged. Those
# volumes are the ones split_merged_columns cuts (34-70 leaves; 0 for Durham, Fort Wayne and
# 1906BPL, 1 of 100 for micro13 (11 lines on leaf 75), 3 at the New York p90), so the rescue is
# off for a volume where it cut this share of the leaves. It counts leaves, not lines: one leaf
# can split many.
MERGED_SPLIT_SHARE = 0.02
BANNER_WARN = 0.05       # `banner` drops past this share of the lines past the text filter warn
MIN_CHARS_LEAF = 200    # below this a leaf is a blank verso or a plate, not a listing page


# ==============================================================================================
# IA derivative access
# ==============================================================================================
class Item:
    """One IA item's hOCR, fetched once and cached on disk.

    Vendored from historical-ocr-eval `engines/run_ia_derivatives.py` (branch
    `ia-derivatives-engine`) rather than imported: that repo is owned by another working
    session, and this is ~60 stdlib lines. If the two ever diverge, that file is the original.

    The volume-scale difference from the original: a page-at-a-time Range sweep costs ~10 s per
    leaf against IA, which is 3+ hours for a 1,250-leaf book. So by default we pull the whole
    `_hocr.html` ONCE and seek locally with the pageindex byte offsets, which is the same bytes
    for one request instead of 1,250.
    """

    def __init__(self, ident: str, cache: Path, retries: int = 3):
        self.ident, self.cache, self.retries = ident, cache, retries
        self._index = None

    def _url(self, suffix: str) -> str:
        return f"{DL}/{self.ident}/{self.ident}{suffix}"

    def _get(self, suffix: str) -> Path:
        p = self.cache / f"{self.ident}{suffix}"
        if not p.exists() or p.stat().st_size == 0:
            self.cache.mkdir(parents=True, exist_ok=True)
            _download(self._url(suffix), p, self.retries)
        return p

    @property
    def index(self):
        """Per-leaf [searchtext_start, searchtext_end, hocr_byte_start, hocr_byte_end]."""
        if self._index is None:
            with gzip.open(self._get("_hocr_pageindex.json.gz"), "rt") as f:
                self._index = json.load(f)
        return self._index

    def remote_hocr_size(self):
        req = urllib.request.Request(self._url("_hocr.html"), method="HEAD")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return int(r.headers.get("Content-Length") or 0)
        except Exception:                                  # noqa: BLE001 - advisory only
            return 0

    def prefetch_hocr(self) -> Path:
        """Pull the entire `_hocr.html` so every page read is a local seek."""
        return self._get("_hocr.html")

    def page_lines(self, leaf: int):
        """(hocr_lines, page_dims) for one leaf, or (None, None) past the end of the book.

        `sweep` reads pages through this and nothing else, so any object with the same method --
        survey_harvest.WordDump, reading a harvested word dump -- can stand in for the hOCR.
        """
        markup = self.hocr_page(leaf)
        if not markup:
            return None, None
        return hocr_lines(markup), page_dims(markup)

    def page_words(self, leaf: int):
        """(hocr_words, page_dims): the same page before words are joined into line text. What
        `split_merged_columns` needs, since the gutter is only visible in the word boxes."""
        markup = self.hocr_page(leaf)
        if not markup:
            return None, None
        return hocr_words(markup), page_dims(markup)

    def hocr_page(self, leaf: int):
        if leaf >= len(self.index):
            return None
        a, b = self.index[leaf][2], self.index[leaf][3]
        full = self.cache / f"{self.ident}_hocr.html"
        if full.exists() and full.stat().st_size > b:
            with open(full, "rb") as f:
                f.seek(a)
                return f.read(b - a).decode("utf-8", "replace")
        raw, whole = _range_get(self._url("_hocr.html"), a, b, self.retries)
        if whole is not None:                              # node ignored Range; keep the bytes
            self.cache.mkdir(parents=True, exist_ok=True)
            full.write_bytes(whole)
        return raw.decode("utf-8", "replace")


def _download(url: str, dest: Path, retries: int):
    last = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=1800) as r:
                dest.write_bytes(r.read())
            return
        except Exception as e:                             # noqa: BLE001 - network, then surfaced
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"fetch failed after {retries}: {url} ({last})")


def _range_get(url: str, a: int, b: int, retries: int):
    """Bytes [a, b) as (slice, whole_file_or_None).

    IA honours Range on archive.org but its redirect to a storage node sometimes does not and
    returns the whole file with a 200. Both outcomes yield identical bytes; the caller is told
    which happened so it can cache the full download instead of repeating it per page.
    """
    req = urllib.request.Request(url, headers={"Range": f"bytes={a}-{b - 1}"})
    last = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                status, data = r.status, r.read()
            if status == 200 and len(data) > (b - a) * 2:
                return data[a:b], data
            return data, None
        except Exception as e:                             # noqa: BLE001
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"range fetch failed after {retries}: {url} ({last})")


def hocr_words(markup: str):
    """[[[x0, y0, x1, y1, x_wconf, text], ...], ...] -- every word, grouped by hOCR ocr_line.

    The lossless form: `hocr_lines` is derived from this and nothing else, so a word dump taken
    once (survey_harvest.py) reproduces every line this module would ever read from the hOCR.
    """
    out = []
    for seg in re.split(r'(?=<span class="ocr_line")', markup)[1:]:
        seg = seg.split("</p>")[0]
        words = []
        for m in WORD_RE.finditer(seg):
            t = _html.unescape(TAG_RE.sub("", m.group(6))).strip()
            if t:
                words.append([int(m.group(i)) for i in range(1, 6)] + [t])
        if words:
            out.append(words)
    return out


def words_to_lines(lines):
    """[((x0, y0, x1, y1), text)] from `hocr_words` output: the union box and the joined text."""
    return [((min(w[0] for w in ws), min(w[1] for w in ws),
              max(w[2] for w in ws), max(w[3] for w in ws)),
             " ".join(w[5] for w in ws)) for ws in lines]


def hocr_lines(markup: str):
    """[((x0, y0, x1, y1), text)] from the hOCR's own ocr_line grouping."""
    return words_to_lines(hocr_words(markup))


def page_dims(markup: str):
    m = PAGE_BBOX_RE.search(markup)
    return (int(m.group(3)), int(m.group(4))) if m else None


# ==============================================================================================
# Filters
# ==============================================================================================
def text_reject(line: str):
    """Reason this line is not a directory entry, or None to keep it."""
    if len(line) < 8:
        return "short"
    if _PAGE_NUM.match(line):
        return "pagenum"
    if not _HAS_LOWER.search(line):
        return "allcaps"
    if sum(c.isascii() for c in line) / len(line) < 0.85:
        return "nonascii"
    return None


INDENT_RATIO = 3.0       # a next line starting this many median-heights right = a continuation
VGAP_RATIO = 2.5         # ...and no further than this below the line it continues
OVERLAP_FRAC = 0.3       # ...and horizontally overlapping it, i.e. the same column
# ...but under --deep-indent-gate a FULL-SURNAME parent needs this much. OPT-IN, and the reason is
# in join_wraps: 4.4 is calibrated on 1906BPL and is NOT volume-general. It is safe there (a
# uniform sample of 30 blocked joins: 17 false merges, 13 ad/OCR junk, ZERO real wraps) and unsafe
# on 1856BPL, which wraps addresses at word boundaries with no hyphen to protect them.
DEEP_INDENT = 4.4
# ...and a line a re-OCR'd page's own model read as a run-over needs only this much. It is a
# margin guard, not a threshold: see join_wraps, "THE MODEL'S OWN READING".
MODEL_INDENT = 0.5
# A running head as join_wraps sees it: no lowercase, up to six tokens, a page number and a run of
# capitals ("917 SMI", "SAC—SAF 854", "10 AHE-AHR 1896", "98. WILLIAMSBURGH"); not a display
# entry broken at a hyphen ("BLANCHARD BROS INC 1903-")
RUNNING_HEAD = re.compile(r"^(?=.*\b\d{1,4}\b)(?=.*[A-Z]{2})(?!.*[a-z])(?!.*-\s*$)\S+(?:\s+\S+){0,5}\s*$")
# ...measured from where the entry's TEXT begins for a line that opens like a name (join_wraps).
ENTRY_OPENING = re.compile(r"^[A-Z][a-z'’]+[A-Za-z'’-]*\s+(?:[A-Z][a-z]*\.?|&)(?:\s|$)")
# Whether a line's TEXT starts an entry, for join_wraps' indent rule (PIPELINE #47). A printed
# ditto mark always does (`— John engineer h 564 E 144th`, `—National Bank 35 Nassau`). Under an
# entry that opens with a mark, so inside a block, so does a ditto line whose dash the OCR lost --
# a given name the corpus prints at least GIVEN_MIN times, then an initial, `&`, `(` or a
# lowercase word that is no street word (`Moses real estate`, `Thos A plumber`) -- and a surname
# line, a capitalised word then such a given name (`McFaul Celia wid Chas`). Not a place: the
# run-overs open on a place (`Ridge N J`, `Canaan Ct`, `Cove L I`, `St Nicholas av`).
GIVEN_MIN = 5
MARK_OPENING = re.compile(r'^[—–"“”„]')
STREET_WORDS = frozenset("av ave st pl rd ct sq la al dr blvd pk".split())
LOST_DASH_NEXT = re.compile(r"(?:[A-Z]\.?|&|\(.*|[a-z].*)")
PLACE_PAIR = re.compile(r"\b(?:N\.?\s?[JY]|L\.?\s?I|S\.?\s?I)\b")
_GIVEN = None


def given_names() -> set:
    """The given names the corpus prints at least GIVEN_MIN times (data_prep/names)."""
    global _GIVEN
    if _GIVEN is None:
        _GIVEN = set()
        for line in (REPO / "data_prep" / "names" / "given_harvested.tsv").read_text(
                encoding="utf-8").splitlines():
            name, _tab, n = line.partition("\t")
            if n.strip().isdigit() and int(n) >= GIVEN_MIN:
                _GIVEN.add(name.strip())
    return _GIVEN


# PIPELINE #49. Under a FULL-SURNAME entry on the microfilm, a model-read start that opens like
# the next name in the alphabet is the next entry, however far in its box sits. The film re-dump
# (`reocr_pair.py dump --film`) puts some lines' boxes far right of their column (Lain 1858 leaf
# 142: `Fitzgerald William, laborer, h. 234 Water` at x 2085 in a column at 1575), and the indent
# then glued 841 pairs of entries in round 14's first staging. "The next name": a capitalised
# word sharing its first two letters with the entry's surname, then a given name or an initial.
# A leading `E` (Eastern District) or `*` is a marker, not the surname.
NEIGHBOUR_SKIP = frozenset({"E", "*"})


def neighbour_entry(t: list, parent: list) -> bool:
    t = t[1:] if t and t[0] in NEIGHBOUR_SKIP else t
    parent = parent[1:] if parent and parent[0] in NEIGHBOUR_SKIP else parent
    if len(t) < 2 or not parent or PLACE_PAIR.search(" ".join(t[:4])):
        return False
    w0, w1, surname = t[0].rstrip(".,"), t[1].rstrip(".,"), parent[0].rstrip(".,")
    if w1.lower() in STREET_WORDS or (len(t) > 2 and t[2].rstrip(".,").lower() in STREET_WORDS):
        return False
    if not re.fullmatch(r"[A-Z][A-Za-z'’]+", w0) or surname[:2].lower() != w0[:2].lower():
        return False
    return w1 in given_names() or re.fullmatch(r"[A-Z]", w1) is not None


def opens_entry(text: str, block: bool, parent: str = "", neighbour: bool = False) -> bool:
    """`neighbour` (PIPELINE #49, the microfilm only): outside a block, a line that opens like the
    next name after `parent`'s surname starts an entry too (neighbour_entry)."""
    if MARK_OPENING.match(text):
        return True
    t = text.split()
    if neighbour and not block:
        return neighbour_entry(t, parent.split())
    if not block or len(t) < 2 or PLACE_PAIR.search(" ".join(t[:4])):
        return False
    w0, w1 = t[0].rstrip(".,"), t[1].rstrip(".,")
    if w1.lower() in STREET_WORDS or (len(t) > 2 and t[2].rstrip(".,").lower() in STREET_WORDS):
        return False
    if w0 in given_names() and LOST_DASH_NEXT.fullmatch(t[1]):
        return True                                       # a ditto line, its dash lost
    return re.fullmatch(r"[A-Z][a-z'’]+[A-Za-z'’-]*,?", t[0]) is not None and w1 in given_names()


def word_parent(text):
    """True when this line begins with a real surname rather than a ditto mark.

    The continuation indent is bimodal BY PARENT TYPE, which is the whole basis of the deep-indent
    gate in join_wraps. A ditto-led parent's left edge sits slightly right of the column margin
    (the mark is a narrow glyph), so its continuations measure a SMALLER indent than a
    full-surname parent's. Measured over 9,097 joins on 300 1906BPL leaves:

        mark-parent (ditto entry)    indent median 3.87   p05 3.48
        word-parent (full surname)   indent median 5.22   p05 3.70   p10 4.65

    `INDENT_RATIO = 3.0` admits both, and the word-parent lines below ~4.4 are overwhelmingly not
    continuations at all -- they are THE NEXT ENTRY, a ditto line whose mark ABBYY dropped.

    Uses DITTO_SHAPE, defined further down with the ditto-lead machinery: resolved at call time,
    and shared ON PURPOSE so the two places that ask "is this token a mark?" cannot drift apart.

    Two exclusions, both measured, both load-bearing:

    * **A first token under 2 chars is a MANGLED MARK, not a surname.** `w Patrick liquors 101
      Nassau ay h 603` + `Morgan av` is a real wrap whose ditto ABBYY read as `w`; without this
      the gate blocked it. 12.4% of the raw cell.
    * **A parent ending in `-` is a hyphenated word-break**, which is unambiguous proof of a wrap,
      so the gate never applies to one. 12.7% of the raw cell had one -- ABOVE the 10.8% base rate
      among all joins, so these were guaranteed real wraps being blocked. A 22-line eyeball sample
      showed none of them; the rate only appeared when it was counted. That is the second time in
      this file's history that reading a small sample agreed with the wrong answer.
    """
    t = text.split()
    return (bool(t) and len(t[0]) >= 2 and any(c.isalpha() for c in t[0])
            and not DITTO_SHAPE.match(t[0]) and not text.rstrip().endswith("-"))


def text_start(ws):
    """Where a line's TEXT begins, for join_wraps' margin guard: the x of its first word after any
    leading ditto marks (DITTO_SHAPE, digits excluded: `84 William` is an address), or None when
    the line does not open with a mark and its box already says it."""
    for k, w in enumerate(ws):
        if not (DITTO_SHAPE.match(w[5]) and not any(c.isdigit() for c in w[5])):
            return w[0] if k else None
    return None


def join_wraps(lines, med_h, deep_indent=False, indent_ratio=INDENT_RATIO, cont=None, text_x=None,
               sources=None, start_cap=None, seen=None, neighbour=False):
    """Join wrapped entries into one line. Returns ([(box, text, height)], n_joins).

    `indent_ratio` replaces INDENT_RATIO for one volume; `calibrate_indent` reads it off the
    volume's own indent histogram. See there for why 3.0 is right for 1906BPL and wrong for most
    of the corpus.

    `cont` is a re-OCR'd page's reading of its own line structure, 1 per line where the vision
    model read the printed line as part of the entry above (`reocr_pair.py dump`). See THE
    MODEL'S OWN READING at the end for what it is worth and why it is not the whole rule.

    GROUND_TRUTH_HANDOFF conventions 9a and 15: a printed entry that overflows its column
    continues on an INDENTED next line, and gold joins the two into a single `raw_line` -- with
    a space, except that a hyphenated word-break closes up (`Bar-` + `clay` -> `Barclay`). The
    model was trained and scored on joined entries, so emitting the fragments separately is a
    train/serve mismatch, not a cosmetic difference.

    The indent is the whole signal and hOCR carries it. Measured on six 1906BPL leaves: 199
    joins in 1,557 lines (12.8%). This also recovers lines the text filter was throwing away --
    a continuation like "259 Himrod" is short enough to look like page furniture on its own,
    which is why joining has to happen BEFORE filtering.

    Deliberately local: it compares each line only with the ACCUMULATED entry before it (not the
    previous raw line), so it needs no column model. That is what makes it survive the multi-modal
    left edges that defeated column detection (see page_geometry), and it is also why a third
    printed line can join at all. The vgap is measured from the FIRST segment's top, which caps an
    entry at ~3 printed lines: line 4 lands past `VGAP_RATIO` and is emitted separately, leaving a
    dangling hyphen on 416 lines of 1906BPL (0.21%) plus an orphan tail line each. Measuring the
    vgap from the previous segment instead was tried and REJECTED -- it does what it intends
    (3+ segment joins 104 -> 199, dangling hyphens -18%) and loses 475 kept lines doing it,
    because the longer union boxes trip `banner` more often.

    THE DEEP-INDENT GATE (`deep_indent=True`, CLI `--deep-indent-gate`) is OPT-IN, and the
    reason it is not a default is the most useful thing in this docstring -- see the end.
    With it, a full-surname parent must clear `DEEP_INDENT` rather than `INDENT_RATIO`. Without
    it the rule merges CONSECUTIVE ENTRIES whose ditto mark the OCR dropped, producing a
    confidently wrong composite person:

        'Faye Alfred M h 249 Prospect pi' + 'Edwin M elk h 174 Johnson'
        'Olmer Jos restaurant 51 Broad Mhtn h 143 Himrod' + 'Mary wid August h 143 Himrod'

    Measured whole-volume on 1906BPL: 754 joins in the gated cell, of which **310 survived every
    filter as a fabricated composite**, and 311 split into two separately-surviving records when
    blocked -- so the gate converts ~310 fabrications into ~620 correct entries. Fourteen random
    survivors were hand-read and all fourteen were two entries glued; 37 are triples
    (`Coleman Adolphine wid Davis h 137 Penn Annie wid h 28 Fleet pi Arthur elk h 199 Cornelia`).

    The composite count rose 273 -> 310 when the `banner` normalizer was fixed, because a false
    merge that used to be dropped as over-wide now survives as a record. The two bugs were
    partially masking each other.

    ⚠️ WHY IT IS OPT-IN: 4.4 IS CALIBRATED ON 1906BPL AND DOES NOT TRANSFER. The honest control
    group is a parent ending in `-`, unambiguous proof of a wrap, needing no judgement. Share of
    those PROVEN wraps sitting BELOW the 4.4 threshold:

        1906BPL  38% of 909      1856BPL  61% of 1,120      longworth1798  33% of 6

    So indent alone does not separate wraps from merges on ANY volume. On 1906BPL the gate is
    safe regardless, because `word_parent` exempts hyphen parents and this volume's remaining
    non-hyphen wraps are rare in the band -- a UNIFORM sample of 30 blocked joins found 17 false
    merges, 13 ad/OCR fragments and ZERO real wraps. On 1856BPL it is not safe: Smith breaks
    addresses at word boundaries with no hyphen to protect them, so real wraps land in the band --

        'Wood Jonathan, gardener, h. Pacific st. n.'     + 'Washington av.'
        'Farrar Charles, liquors, 91 South, N. Y. h. 67' + 'Hicks'

    Trow 1915 was probed FIRST because it glues its ditto to the given name (`-Michl`) and was the
    expected failure case. It was not -- 5 blocked joins in 298, four of them ad copy. The failure
    came from the volume nobody suspected, which is the argument for opt-in rather than for a
    better guess at the constant.

    HOW THIS WAS NEARLY MISSED, the same error twice in one file: the first hand-check sampled the
    composites the gate CAUGHT (selected on both-halves-entry-shaped) and scored 14/14. That is
    precision on the caught set and says nothing about what is cut. The uniform sample of the CUT
    is the number above. Selecting on what a rule keeps and never looking at what it removes is
    exactly what `--dump-dropped` exists to prevent, and it still happened.

    THE PRINCIPLED FIX, not implemented: calibrate `DEEP_INDENT` per volume from that volume's own
    hyphen-break distribution -- free, and no labels. Not done here because on 1906BPL a threshold
    below the hyphen p25 (3.91) would gate almost nothing and give up most of the 310. The
    constant and the control group disagree about 1906BPL itself, and that has to be resolved
    before a self-calibrating version can be trusted.

    `height` is carried separately because the joined box spans two printed lines and would
    otherwise trip the `bigtype` rule. Geometry tests use the first segment's height; the union
    box is kept for provenance. The union WIDTH is deliberately NOT corrected the same way:
    testing `banner` against the widest segment instead recovers 4 lines per 300 leaves, because
    58% of banner drops are single-segment and joining is not what makes lines wide.

    THE MODEL'S OWN READING (`cont`, PIPELINE #28). A re-OCR'd page has better evidence than the
    indent: LightOnOCR writes ENTRIES, so `reocr_pair.pair_tile` already knows which printed
    lines it read as one. The indent cannot replace it. All 39 re-OCR'd volumes keep the 3.0
    default (`calibrate_indent` declines each, for ditto marks or for no isolated mode) while
    their run-overs sit about 2 line heights in, so 26,462 of 31,281 of them were left apart, and
    each one costs an entry its tail.

    `cont` LOWERS the floor to MODEL_INDENT; it does not replace the indent, in either direction:

    * **The indent stays as a fallback**, because the model sometimes writes a run-over as a line
      of its own (Smith 1855's "Brunt", "derbilt av."). Then `cont` says start and only the
      indent can join it. On the re-OCR bench's 48 reference pages, 101 of 3,174 reference
      entries are split over two model lines this way (3.2%).
    * **A line at the column margin never joins on `cont` alone**, which is what MODEL_INDENT
      buys. The model sometimes runs consecutive entries into one line -- 19 bench lines hold two
      or more reference entries, one of them five consecutive Boyds -- and `pair_tile` then marks
      every printed line after the first a run-over. Those lines sit AT the margin, where a real
      run-over is indented, so the floor tells them apart with no column model, in keeping with
      the rest of this function. This is the one failure the indent rule did not already have:
      left to itself the indent leaves those entries alone.

      The two are well separated. Hope & Henderson 1856, every line under the entry above
      (10,694 model run-overs, 39,695 model starts), by indent in line heights:

          below 0.25    run-overs  322  (3.0%)    starts  33,563  (84.6%)
          1.5 - 2.0     run-overs 7,107 (66.5%)   starts   3,521   (8.9%)

      0.5 admits 96.6% of the run-overs and holds back the margin cluster, with ~10 px of
      tolerance for box noise at that volume's line height. The starts in the run-over band are
      the first bullet's case, and they keep the indent rule they have always had.

    `cont` also overrides the deep-indent gate, which is a guess at the same question from
    geometry alone. The survey never turns that gate on, so this is theory, not a measured case.

    THE GUARD MEASURES FROM THE TEXT, NOT THE BOX (`text_x`, LINE_ASSEMBLY_HANDOFF step 2). Trow
    hangs its ditto dash in the margin: on Trow 1909 vol 1 leaf 97 a ditto line's box starts at
    x 746 and its name at 775, so an entry AT the margin sits ~1.7 line heights right of the box
    of a ditto line above it and cleared 0.5. Any false `cont` 1 there glued two people: a table
    cell holding two entries (`— Philippa sec 51 Front h Mt Vernon N Y` + `Abbihl Jacob H h 408 W
    150th`), a model line that ran two entries together. So a join on `cont` ALONE, of a line that
    opens like a name (ENTRY_OPENING: `Abbihl Jacob`, `Slaymaker Saml E`), measures its indent from
    where the entry's text begins (`text_x`, per line, None where the line opens with no mark).
    The indent rule keeps the box, and a page without `cont` is unchanged.

    The name test is load-bearing. Measuring every `cont` join from the text (2026-10-24) removed
    1,168 joins on five Trow and Brooklyn parts, and a uniform image-read sample of 40 found 22
    glued entries and 18 REAL run-overs: on these respelled pages run-overs print at or near the
    name's x (`4th av Bklyn`, `& 110 Crosby`), and the dump's boxes are a line height off in places.
    With the name test: 436 joins removed (Trow 1909 vol 1 179, 1908 p2 130, 1907 vol 3 102, 1903
    p1 23, Brooklyn 1905 p1 2, 1876BPL 0), and a fresh uniform sample of 32 read 30 glued entries
    and two lines a place name opens (`Glen Ridge N J`, a run-over; `St Nicholas av`, the end of
    a printed line the dump split in two).

    A MODEL-READ START JOINS ON THE INDENT ONLY SO FAR (`sources`, `start_cap`; PIPELINE #30,
    LINE_ASSEMBLY_HANDOFF step 6). A line the model read as an entry's start (`cont` 0, source
    `model`) keeps the indent rule, for the run-overs it writes as lines of their own, but not past
    `start_cap` line heights: the volume's own model-confirmed run-overs' reach (start_cap). Past it
    the indent was joining display type and the next column's entries: boyd1890 leaf 105's banner
    `LLIOTT, Plumbing, Steam and Gas Fitt` onto `McElroy John A, news agent, ...`; Trow 1909 vol 1
    `— G S & Co printers 168 Duane` + `— L L & Co brokers 27 William R 704`, 63 line heights in. No
    test on the text, and the lower threshold (#28) is untouched. `seen`, a list, gets
    (indent in line heights, cont, source) for every join made: start_cap reads it.
    """
    out, starts, joins = [], [], 0
    for i, (box, text) in enumerate(lines):
        if out:
            pb, pt, ph = out[-1]
            floor = DEEP_INDENT if (deep_indent and word_parent(pt)) else indent_ratio
            indent = box[0] - pb[0]
            if cont is not None and cont[i] and indent <= floor * med_h:
                floor = MODEL_INDENT                    # on the model's word alone
                if starts[-1] is not None and ENTRY_OPENING.match(text):
                    indent = box[0] - starts[-1]
            capped = (start_cap is not None and cont is not None and sources is not None and not cont[i]
                      and sources[i] == "model" and indent > start_cap * med_h)
            # A page's running head takes no run-over: it is the leaf's first line, its page
            # number at the margin puts the first entry an indent to the right of it, and
            # join_wraps runs before the filters that drop it (1879BPL at 1.25: "917 SMI" + "Smith
            # John, mason, h 72 Greenpoint av", 5 of 5 sampled joins; PIPELINE #32, 2026-10-29)
            capped = capped or (len(out) == 1 and RUNNING_HEAD.match(pt) is not None)
            # A model-read start whose text starts an entry is not a run-over, however far in it
            # sits: Trow hangs its dash in the margin and the layer reads some lines' starts late,
            # so the next entry clears the indent (Trow 1907 p2 `— Fred F dentist 300 W 17th` +
            # `— John engineer h 564 E 144th`; `— Moses clerk ...` + `Moses real estate ...`;
            # PIPELINE #47). The indent cannot tell them apart; the text can (opens_entry). With
            # `neighbour` (#49, the microfilm), also under a full-surname entry.
            capped = capped or (cont is not None and sources is not None and not cont[i]
                                and sources[i] in ("model", "model-only")
                                and opens_entry(text, starts[-1] is not None
                                                or MARK_OPENING.match(pt) is not None, pt, neighbour))
            if (not capped and indent > floor * med_h
                    and 0 < box[1] - pb[1] < VGAP_RATIO * med_h
                    and min(box[2], pb[2]) - max(box[0], pb[0]) > OVERLAP_FRAC * (box[2] - box[0])):
                if seen is not None:
                    seen.append(((box[0] - pb[0]) / med_h, cont[i] if cont else None,
                                 sources[i] if sources else None))
                sep = "" if pt.endswith("-") else " "
                out[-1] = ((min(pb[0], box[0]), pb[1], max(pb[2], box[2]), box[3]),
                           (pt[:-1] if pt.endswith("-") else pt) + sep + text, ph)
                joins += 1
                continue
        out.append((box, text, box[3] - box[1]))
        starts.append(text_x[i] if text_x is not None else None)
    return out, joins


# Per-volume wrap threshold. The consecutive-line indent histogram, in median line heights.
CAL_BIN = 0.25                 # histogram bin
CAL_MODE_RANGE = (1.25, 3.0)   # where a runover mode shallower than INDENT_RATIO is looked for
CAL_MIN_MODE = 100             # line pairs in the mode bin before the volume's own mode is believed
CAL_TROUGH_SHARE = 0.05        # the trough below it must fall to this share of the mode
CAL_MAX_MARK_SHARE = 0.05      # lines opening with a ditto mark: at or above this, keep the default
# Hysteresis (PIPELINE #32, 2026-10-29). With the volume's previous calibration given, a measure
# inside this band around its gate keeps the previous side of that gate, and a trough bin within
# CAL_TIE of the emptiest keeps the previous bin: 1876BPL's trough went 5.13% -> 4.98% of the mode
# and 1869BPL's mark share 5.9% -> 4.9% on line-assembly and OCR changes alone, each flipping
# thousands of joins (1876BPL: 8 harmful in 32 read).
CAL_BAND = (0.8, 1.25)         # x the gate: 4.0-6.25% for both 5% gates
CAL_TIE = 1.10                 # a previous trough bin with at most 10% more pairs than the emptiest


def _indent_pairs(raw, med_h):
    """(indent, upper text, lower text) for each line under the one before it, the indent in
    median line heights -- only for pairs join_wraps could join at all (just below it,
    overlapping it)."""
    for (pb, pt), (b, t) in zip(raw, raw[1:]):
        if (0 < b[1] - pb[1] < VGAP_RATIO * med_h
                and min(b[2], pb[2]) - max(b[0], pb[0]) > OVERLAP_FRAC * (b[2] - b[0])):
            yield (b[0] - pb[0]) / med_h, pt, t


def calibrate_indent(item, leaves, split_columns=False, prev: dict | None = None,
                     runovers: list | None = None) -> dict:
    """The wrap threshold for THIS volume, from its own indent histogram. No labels.

    INDENT_RATIO = 3.0 was calibrated on 1906BPL, whose runovers sit at 3.9-5.2 line heights.
    Most of the corpus indents its runovers by ~2.0: measured over the survey's 16.9M scoped
    lines, 517,137 runover lines sat below 3.0 and were never joined (Doggett 1845 2,814 of 2,814;
    1884BPL 17,318). Each one costs an entry its tail and comes back from the model as a person
    named 'Bleecker' or '191 Duane'.

    A volume gets a lower threshold only when both hold:
      * almost no line opens with a ditto mark. In a ditto volume, a line whose mark the OCR
        dropped is indented by the mark's width, 1-2.5 line heights, and joining it glues two
        people together. That is join_wraps' deep-indent problem, and 1906BPL and 1897BPL
        (54% mark-led) keep 3.0.
      * the runover mode is SHARP: the trough below it falls to 5% of the mode. Doggett 1845,
        1884BPL and Rode 1851 trough at 1.7% of a 2.0 mode. Smith 1856 does not (19%), and
        rightly so: its microfilm OCR turns the dash that stands for a repeated surname into `,`,
        `—` or nothing, so its shallow band mixes real runovers with the next entry. The mark
        share cannot see that (2.0% -- the marks are gone); the histogram's shape can.
    The threshold is the trough: the emptiest bin within one line height below the mode.

    `prev`, the volume's last calibration (its sidecar's), adds hysteresis: a mark share or
    trough share inside CAL_BAND around its 5% gate stays on the side of the gate `prev` was on,
    and a near-tied trough bin stays `prev`'s (`held` in the result says which). It cannot judge
    a real move: re-OCR moved the mark share of Trow 1915/1917 4% -> 41% (LightOn reads their `"`)
    and of Brooklyn c1910 5% -> 48%, and the default 3.0 was wrong for the first two (21/21 joins
    lost were run-overs) and right for the third (4/4 joins at 2.0 glued ditto entries). Those are
    pinned in survey_harvest.WRAP_PINS, which also reports every volume whose threshold moved.

    `runovers`, when given a list, gets (indent bin, leaf, upper text, lower text) for every pair
    whose lower line opens like a run-over (RUNOVER_OPENING): what layout_warnings reads.
    """
    prev_cal = bool(prev and prev.get("calibrated"))
    held = []

    def near(value, gate):
        return prev is not None and value is not None and CAL_BAND[0] * gate <= value <= CAL_BAND[1] * gate
    hist, pairs, marks, n_lines = Counter(), 0, 0, 0
    for leaf in leaves:
        if split_columns:
            words, dims = item.page_words(leaf)
            raw = words_to_lines(split_merged_columns(words, dims)[0]) if words else None
        else:
            raw, dims = item.page_lines(leaf)
        if not raw or len(raw) < 8:
            continue
        med_h = statistics.median([b[3] - b[1] for b, _ in raw]) or 1.0
        for _, t in raw:
            tok = t.split()[0] if t.split() else ""
            n_lines += 1
            marks += bool(DITTO_SHAPE.match(tok)) and not any(c.isdigit() for c in tok)
        for r, upper, lower in _indent_pairs(raw, med_h):
            pairs += 1
            hist[round(r / CAL_BIN) * CAL_BIN] += 1
            if runovers is not None and RUNOVER_OPENING.match(lower):
                runovers.append((round(r / CAL_BIN) * CAL_BIN, leaf, upper, lower))
    out = {"indent_ratio": INDENT_RATIO, "calibrated": False, "pairs": pairs,
           "mark_share": round(marks / n_lines, 4) if n_lines else None}
    lo, hi = CAL_MODE_RANGE
    in_range = {b: c for b, c in hist.items() if lo <= b < hi}
    if not in_range:
        return {**out, "reason": "no line pairs in the runover range"}
    mode = max(in_range, key=in_range.get)
    below = {b: hist.get(b, 0) for b in
             [round(mode - k * CAL_BIN, 4) for k in range(1, int(1 / CAL_BIN) + 1)] if b > 0}
    trough = min(below, key=lambda b: (below[b], -b)) if below else None
    p_trough = prev.get("trough") if prev_cal else None
    if (trough is not None and p_trough is not None and p_trough != trough and p_trough in below
            and below[p_trough] <= CAL_TIE * below[trough]):
        trough = p_trough
        held.append("trough bin")
    out.update({"mode": mode, "mode_pairs": hist[mode], "trough": trough,
                "trough_pairs": below.get(trough)})

    def done(res):
        return {**res, "held": held} if held else res
    marks = out["mark_share"]
    if near(marks, CAL_MAX_MARK_SHARE):
        if not prev_cal:
            held.append("mark share")
            return done({**out, "reason": "ditto marks: a dropped mark indents like a runover"})
        if marks >= CAL_MAX_MARK_SHARE:
            held.append("mark share")
    elif marks is not None and marks >= CAL_MAX_MARK_SHARE:
        return done({**out, "reason": "ditto marks: a dropped mark indents like a runover"})
    if hist[mode] < CAL_MIN_MODE:
        return done({**out, "reason": "too few runovers to read a mode"})
    share = below[trough] / hist[mode] if trough is not None else None
    if near(share, CAL_TROUGH_SHARE):
        if not prev_cal:
            held.append("trough share")
            return done({**out, "reason": "runover mode not isolated from the next-entry band"})
        if share > CAL_TROUGH_SHARE:
            held.append("trough share")
    elif trough is None or share > CAL_TROUGH_SHARE:
        return done({**out, "reason": "runover mode not isolated from the next-entry band"})
    return done({**out, "indent_ratio": trough, "calibrated": True, "reason": "sharp runover mode"})


# Layout warnings (release review fix 2, 2026-12-13). calibrate_indent and join_wraps assume a
# HANGING indent: entries flush, run-overs indented. A line opening lower-case or with a digit
# has a run-over's shape (`h 405 Liberty`, `derhill av`), seldom an entry's, so where such lines
# sit says whether the assumption holds. Measured on the listing leaves of 177 New York volumes
# and of Durham 1907, Salem 1864, Boston 1803 and Fort Wayne 1900, in calibrate_indent's bins:
#   * left unjoined, 1.25 line heights in or more but not past the threshold (ORPHAN_SHARE of all
#     pairs): fires on 25 of the 181 at their own calibration, among them Fort Wayne (4.7%) and
#     Boston (5.7%), whose calibration declined, and Trow 1915/1917 at 3.0 (7.0%, 7.4%), where 21
#     of 21 joins a lower threshold made were real run-overs (survey_harvest.WRAP_PINS). At the
#     thresholds the survey pinned after reading joins it is quiet on Trow (0.1%, 0.2%), Doggett
#     1845 and 1879BPL. It fires on 1869/1871/1875/1876BPL at their pinned 3.0 (5.5-7.9%), and
#     their sampled lines are real run-overs (`Abraham Abraham, drygds. 285 Fulton, h` / `293 1/2
#     Sackett`): 3.0 was kept there because lower thresholds also glued entries, so the warning
#     names that cost.
#   * 1.25 line heights or more LEFT of the line above (FIRST_INDENT_SHARE): a first-line indent,
#     where every entry after a run-over looks like a run-over to the joiner. The highest real
#     volume is 4.4%, OCR garbage on Ogden's Brooklyn 1840s scan; none reaches 8%.
#   * at the margin, against those indented (FLUSH_RATIO): run-overs printed flush, which no
#     threshold can join. One real volume fires: Longworth 1826 (519 against 14), whose re-OCR
#     tiles crop each line's first letter (`ache, Theophylact` for Bache) -- also worth reading.
RUNOVER_OPENING = re.compile(r"^(?:[a-z]|\d)")
LAYOUT_MIN = 100             # run-over-shaped lines before a layout warning
ORPHAN_SHARE = 0.03          # of all line pairs
FIRST_INDENT_SHARE = 0.08    # of all line pairs
FLUSH_RATIO = 3.0            # margin run-over-shaped lines per indented one


def describe_wraps(cal: dict, pinned: float | None = None) -> str:
    """One line on the wrap threshold a run uses and where it came from."""
    ratio = pinned if pinned is not None else cal["indent_ratio"]
    if pinned is not None:
        how = "set by --indent-ratio"
    elif cal["calibrated"]:
        how = "read from this volume's indents"
    else:
        how = f"the default, kept because: {cal['reason']}"
    seen = [f"{cal['pairs']:,} line pairs"]
    if cal.get("mode") is not None:
        seen.append(f"commonest shallow indent {cal['mode']} ({cal['mode_pairs']:,} pairs)")
    if cal.get("mark_share") is not None:
        seen.append(f"{cal['mark_share']:.1%} of lines open with a ditto mark")
    return (f"  wrap joins: a line indented more than {ratio} line heights under the one above is "
            f"joined to it -- {how}\n      ({'; '.join(seen)})")


def layout_warnings(cal: dict, runovers: list, ratio: float) -> list:
    """Warnings, each with lines to read, where the volume's run-over-shaped lines say its layout
    is not the hanging indent the joiner reads at `ratio`. `runovers` as calibrate_indent fills
    it. See the measurement above RUNOVER_OPENING."""
    pairs = cal["pairs"]
    lo = CAL_MODE_RANGE[0]
    shallow = [x for x in runovers if lo <= x[0] <= ratio]
    left = [x for x in runovers if x[0] <= -lo]
    margin = [x for x in runovers if abs(x[0]) <= 0.5]
    indented = sum(1 for x in runovers if x[0] >= lo)

    def show(xs):
        step = max(1, len(xs) // 3)
        return "".join(f'\n        leaf {leaf}: "{up[:60]}" / "{low[:50]}"'
                       for _, leaf, up, low in xs[::step][:3])
    out = []
    if len(shallow) >= LAYOUT_MIN and len(shallow) >= ORPHAN_SHARE * pairs:
        trough = cal.get("trough")
        try_ = (f"--indent-ratio {max(trough, lo)}" if trough is not None and trough < ratio
                else "a lower --indent-ratio")
        out.append(f"  ⚠ {len(shallow):,} lines ({len(shallow) / pairs:.1%} of line pairs) open "
                   f"lower-case or with a digit {lo}-{ratio} line heights in, short of the "
                   f"threshold: run-overs left on lines of their own?{show(shallow)}\n"
                   f"    If they are, try {try_}, and read a sample of the joins it adds: in a "
                   f"volume with ditto marks or a marker before some names, a lower threshold "
                   f"also joins the next entry when the OCR lost its mark.")
    if len(left) >= LAYOUT_MIN and len(left) >= FIRST_INDENT_SHARE * pairs:
        out.append(f"  ⚠ {len(left):,} lines ({len(left) / pairs:.1%} of line pairs) open "
                   f"lower-case or with a digit {lo} line heights or more LEFT of the line above: "
                   f"entries indented and run-overs flush?{show(left)}\n"
                   f"    The joiner reads only a hanging indent. In this layout it joins each "
                   f"entry that follows a run-over onto it, and no --indent-ratio fixes that; "
                   f"--no-join keeps the entries apart (docs/KNOWN_ISSUES.md).")
    if len(margin) >= LAYOUT_MIN and len(margin) >= FLUSH_RATIO * indented:
        out.append(f"  ⚠ {len(margin):,} lines at the left margin open lower-case or with a "
                   f"digit, against {indented:,} indented: run-overs printed flush, which no "
                   f"--indent-ratio can join, or a scan that cuts off each line's first "
                   f"letter?{show(margin)}")
    return out


# Column-merged microfilm lines
SPLIT_GAP = 0.8          # whitespace that marks a candidate right-column margin, in word heights
CUT_GAP = 0.2            # ...and the least whitespace at which a line is cut there: on microfilm
                         # the left column runs up to the gutter (`Mar-` ends ~50 px before
                         # `Fagans`), so the margin's alignment is the signal, not the gap
SPLIT_MIN_LINES = 4      # a leaf splits only when this many lines split...
SPLIT_MIN_SHARE = 0.2    # ...and at least this share of its lines
SPLIT_ALPHA_SHARE = 0.7  # ...and the right halves read as ONE alphabet column: this share of them
                         # open with the same letter or the next one (Fagans, Falconer, Fales)


def _alpha_column(heads) -> bool:
    """True when these entry-opening words look like a run of an alphabetical listing."""
    initials = [next((c for c in h if c.isalpha()), "") for h in heads]
    initials = [c for c in initials if c.isupper()]
    if len(initials) < SPLIT_MIN_LINES:
        return False
    counts = Counter(initials)
    best = max(counts[c] + counts.get(chr(ord(c) + 1), 0) for c in counts)
    return best >= SPLIT_ALPHA_SHARE * len(initials)


def _alnum(w):
    return any(c.isalnum() for c in w[5])


def _split_at(ws, margin, tol, gap):
    """(left, right) for one hOCR line straddling the gutter, or None. The right half must open
    at the right column's margin, after gutter-sized whitespace, with something that can open an
    entry (a capital or a ditto mark). Lone punctuation at the gutter -- tesseract reads the
    column rule as `|` -- belongs to neither half."""
    last_x1 = None
    for i, w in enumerate(ws):
        if not _alnum(w):
            continue
        if (last_x1 is not None and abs(w[0] - margin) <= tol and w[0] - last_x1 > gap):
            left = [v for v in ws[:i] if _alnum(v) or v[2] <= last_x1]
            right = ws[i:]
            first = right[0][5]
            alpha = next((c for c in first if c.isalpha()), "")
            if alpha.isupper() or DITTO_SHAPE.match(first):
                return left, right
            return None
        last_x1 = w[2]
    return None


CRUMB_CONF = 5            # x_wconf at or below which a word can be a side-banner crumb
CRUMB_RX = re.compile(r"[^\w\s,.'’()&:;\"-]")   # a character an entry does not print
BAND_MIN = 4              # crumbs that must line up before a side band is believed
BAND_TOL = 0.006          # how closely their inner edges line up, as a share of page width
BAND_WIDTH = 0.03         # ...and how wide the band must be: a ditto mark at the margin is not one
BAND_OUTER = 0.35         # a side band sits in this outer share of the page
BAND_PURE = 0.6           # ...and at least this share of the words inside it are scraps


def strip_side_bands(lines, dims):
    """Drop the OCR of a side banner from the ends of lines. Returns (lines, n words dropped).

    Boyd's Flushing directories print an advertisement running down the outer edge of each page,
    and ABBYY reads a scrap of it onto the end of every line it sits beside:
    `■^S2_ Corroll Mrs John, widow, h 66 Amity` on a left-hand page, `Harding James, driver,
    h 161 Broadway gj|3` on a right-hand one. The model files the scrap into the name. Boyd 1890
    scored 24.3 row EM on IA's lines against 90.5 on the gold text (PIPELINE.md #26).

    The scraps cannot be told by word gaps, because ABBYY's word boxes there run edge to edge.
    They are told by where they sit. Each is a low-confidence word with a character no entry
    prints, and on one page they line up: the leading ones end where the column begins
    (leaf 45: x1 534-535, from x0 337-340), the trailing ones begin at the banner's edge
    (leaf 75: x0 2071-2076). So a side band is BAND_MIN such words whose inner edges agree
    within BAND_TOL, in the page's outer BAND_OUTER, and at least BAND_WIDTH wide. The width
    test is what spares ditto marks: Trow's `—` and 1922/23's `■■` are also odd, low-confidence
    and aligned at a column margin, but about 30 px wide, not ~195. Every word inside a found
    band is then dropped whatever its shape (`JEHS`, `52-`), and a leading word only when it
    starts left of the band's inner edge, so a mark AT the margin is never touched. A line is
    never emptied."""
    if not lines or not dims:
        return lines, 0
    W = dims[0]
    tol = max(4.0, BAND_TOL * W)

    def crumb(w):
        # a token opening with a dash is Trow's ditto, alone (`—`) or glued (`—Geo`): never a
        # scrap, though `—` is a character no entry prints (Trow 1914 p2 leaf 91 lost five)
        return (w[4] <= CRUMB_CONF and CRUMB_RX.search(w[5]) is not None
                and not w[5].startswith(("—", "–", "-")))

    def band(pairs):
        """(inner edge, outer edge) of the largest group of inner edges within 2*tol."""
        pairs = sorted(pairs)
        best, j = [], 0
        for i in range(len(pairs)):
            while pairs[i][0] - pairs[j][0] > 2 * tol:
                j += 1
            if i - j + 1 > len(best):
                best = pairs[j:i + 1]
        if len(best) < BAND_MIN:
            return None
        inner = statistics.median(p[0] for p in best)
        outer = statistics.median(p[1] for p in best)
        return (inner, outer) if abs(inner - outer) >= BAND_WIDTH * W else None

    def run(ws, end):
        """The words of the crumb run at one end of a line (a scrap can be two: `»— "£`)."""
        seq = ws if end == "start" else ws[::-1]
        k = 0
        while k < len(seq) - 1 and crumb(seq[k]):
            k += 1
        return seq[:k]

    lead_runs = [r for r in (run(ws, "start") for ws in lines) if r]
    tail_runs = [r for r in (run(ws, "end") for ws in lines) if r]
    left = band([(r[-1][2], r[0][0]) for r in lead_runs if r[-1][2] < BAND_OUTER * W])
    right = band([(r[-1][0], r[0][2]) for r in tail_runs if r[-1][0] > (1 - BAND_OUTER) * W])
    if left is not None:
        # The band ends where the text begins. Measured from the lines that open with a word,
        # not a scrap, so a crumb glued into the text cannot push the edge inward: Trow 1912
        # p2 leaf 1249 lost the ditto dash of `— Karctn barber` to an edge 20 px too far right.
        starts = [ws[0][0] for ws in lines if len(ws) > 1 and not crumb(ws[0])
                  and left[1] + tol <= ws[0][0] <= left[0] + BAND_WIDTH * W]   # first column only
        if starts:
            left = (min(left[0], statistics.median(starts)), left[1])

    def in_left(w):
        return w[2] <= left[0] + tol and w[0] < left[0] - tol

    def in_right(w):
        return w[0] >= right[0] - tol

    def zone(ws, inside, end):
        """The words of a line that lie in a band, from that end inward."""
        seq, k = (ws if end == "start" else ws[::-1]), 0
        while k < len(seq) - 1 and inside(seq[k]):
            k += 1
        return seq[:k]

    def pure(inside, end):
        """A banner's band holds scraps. Where most of what sits in it is ordinary words, the
        aligned crumbs were a coincidence, and the "band" is text: 1867BPL leaf 11 lost
        `Adams`, `Auld` and `Buck` to one, and Trow 1865 (`bub_gb_hY4tAAAAYAAJ`) `(store)` and
        `K 45tb`, before this test (2026-10-05)."""
        words = [w for ws in lines for w in zone(ws, inside, end)]
        return bool(words) and sum(crumb(w) for w in words) >= BAND_PURE * len(words)

    if left is not None and not pure(in_left, "start"):
        left = None
    if right is not None and not pure(in_right, "end"):
        right = None
    if left is None and right is None:
        return lines, 0
    out, n = [], 0
    for ws in lines:
        ws = list(ws)
        if left is not None:
            k = len(zone(ws, in_left, "start"))
            ws, n = ws[k:], n + k
        if right is not None:
            k = len(zone(ws, in_right, "end"))
            ws, n = ws[:len(ws) - k], n + k
        out.append(ws)
    return out, n


# `h`, the residence marker, read as `li`. Mid-line before a house number or `do` it is always
# the marker: 31 of 31 such readings on the real-OCR panel print `h` in the gold (two with an
# OCR'd number besides), on 131,740 run-set lines in 72 volumes, 2.2% of all markers (2026-10-05).
# Never the first token: a LEADING `li` is a ditto reading in Trow 1917.
MARKER_RX = re.compile(r"(?<=\S)\s(?:li|Ii|ll|1i|lI)(?=\s+(?:\d|do\b))")


def fix_residence_markers(text):
    """(text, n): the `li` readings of a mid-line `h` marker put back to `h`."""
    out, n = MARKER_RX.subn(" h", text)
    return out, n


# ABBYY-8's `8` read as `S`, where only a digit can stand: among digits, or before `th`
# (`S3` -> `83`, `1S` -> `18`, `Sth` -> `8th`). Measured 2026-10-05 against the ABBYY-9/11 copies
# of the same pages: 583 of 656 such tokens become right (89%), 9 right tokens broken; and 4 of 4
# on the real-OCR panel's gold (trow1907, hearne1852). `S` -> `5` would be right 1% of the time.
# Not `Sd` (a `d` ordinal follows only 2 and 3), and never a lone `S` or `S.` (South, an initial).
# The other impossible form, a leading `0`, is NOT repaired: Brooklyn's ABBYY-8 font turns 6 into
# 0 (67% right as 6) but Trow's turns 9 into 0 (0 of 9 right on the trow1907 gold), and a wrong
# repair hides a visible error behind a plausible street (`08th` -> `68th` for 98th).
DIGIT_S_RX = re.compile(r"\d+S\d*|S\d+|Sth")


def fix_digit_s(text):
    """(text, n): ABBYY-8's `S` for `8` put back where only a digit can stand."""
    tokens, n = [], 0
    for tok in text.split(" "):
        core = tok.strip(",.;:")
        if DIGIT_S_RX.fullmatch(core):
            new = core.replace("S", "8", 1)
            tok, n = tok.replace(core, new, 1), n + 1
        tokens.append(tok)
    return " ".join(tokens), n


def split_merged_columns(lines, dims):
    """Undo tesseract reading straight across a two-column page's gutter. Returns (lines, n).

    On 58 of Smith 1856's 414 leaves most hOCR lines hold a left-column entry AND a right-column
    entry (`Evans John, brassmoulder, 252 First F. George A. Lawton, n. Broadway`), and the model
    returns one record per line, so the right column never reaches it. 83 volumes have such
    leaves, ~27,000 lines, most of them the Brooklyn microfilm.

    The widest gap in a line is NOT the gutter: the same OCR drops words mid-column, leaving gaps
    as wide (`Ernst John, tailor, 62 Schols rum` has 678 px inside the left column). What is
    reliable is the right column's own margin. Right-column entries open at one x, so words that
    open a line or follow gutter-sized whitespace in the middle of the page pile up at that x
    even on a fully merged leaf. Lines are cut at that margin, only when enough of the leaf's
    lines cut cleanly. Then the leaf is re-read column by column, so dittos and join_wraps see
    each line's true predecessor.

    Two books line up words mid-page without being merged, and both are refused. A one-column
    book aligns its street names (`Burl John, stone cutter 89` | `Hudson av`), and Trow's heading
    indexes are tables. So the cut halves must also read as one alphabet column: most right
    halves open with the same letter or the next (`_alpha_column`).

    Words-in, words-out, and a leaf that does not split is returned untouched, so any volume
    without merged leaves produces byte-identical lines."""
    if not dims or not lines or len(lines) < 10:
        return lines, 0
    W = dims[0]
    hs = sorted(w[3] - w[1] for ws in lines for w in ws)
    h = hs[len(hs) // 2] or 1
    xs = []
    for ws in lines:
        last_x1 = None
        for w in ws:
            if not _alnum(w):
                continue
            if 0.3 * W <= w[0] <= 0.7 * W and (last_x1 is None or w[0] - last_x1 > SPLIT_GAP * h):
                xs.append(w[0])
            last_x1 = w[2]
    if len(xs) < SPLIT_MIN_LINES:
        return lines, 0
    bins = Counter(int(x * 100 / W) for x in xs)
    peak = max(bins, key=lambda b: (bins[b] + bins.get(b - 1, 0) + bins.get(b + 1, 0), -b))
    near = sorted(x for x in xs if abs(int(x * 100 / W) - peak) <= 1)
    margin, tol = near[len(near) // 2], 0.015 * W
    left, right, n = [], [], 0
    for ws in lines:
        cut = _split_at(ws, margin, tol, CUT_GAP * h)
        if cut:
            left.append(cut[0])
            right.append(cut[1])
            n += 1
        elif min(w[0] for w in ws) >= margin - tol:
            right.append(ws)
        else:
            left.append(ws)
    if n < max(SPLIT_MIN_LINES, SPLIT_MIN_SHARE * len(lines)):
        return lines, 0
    # A one-column book aligns its STREETS mid-page (`Burl John, stone cutter 89 | Hudson av`):
    # a right half that opens with Henry, Main, Wall, Adams is an address, not an entry. Merged
    # columns open their right halves with one letter of the alphabet.
    if not _alpha_column([r[0][5] for r in right if r and not DITTO_SHAPE.match(r[0][5])]):
        return lines, 0
    top = lambda ws: min(w[1] for w in ws)
    return sorted(left, key=top) + sorted(right, key=top), n


BODY_WIDTH_FLOOR = 0.5   # a line under this share of the median width is a fragment, not a body line


def body_width(widths):
    """The width of this page's BODY lines -- the normalizer `banner` is judged against.

    NOT the plain median, and the difference is the single largest correctness bug this filter
    has had. Line widths on a listing page are BIMODAL: a short-fragment mode (wrap tails, ditto
    stubs, gutter noise, OCR specks) and the body mode. On 1906BPL leaf 83, 124 of 312 lines sit
    under 150px against a body cluster at 350-600px, so the plain median lands at 400 -- the LOW
    EDGE of the body -- and `1.5 x median = 600` falls inside the body's own upper tail, whose
    max is 599. The rule was cutting real entries at almost exactly the rate it cut advertising.

    So: drop the fragment mode, then take a MEDIAN of what remains. The median (rather than a high
    percentile) is the second half of the fix. `p90 x 1.15` scores better than anything else on
    1906BPL -- 3 entry-kills against 560 catches -- and was rejected anyway, because where
    advertising is a large share of a page's lines p90 IS the ad width: it lets
    `SHEFFIELD & BIRMINGHAM SILVER PLATED` and `IMPORTER of CHINA, GLASS &` through on
    micro_IABROOKLYN_0013. A statistic that the junk mode cannot drag down and the ad tail cannot
    drag up is what the threshold needs, and on a page whose body is most of the page that is a
    median over the body.

    Measured 2026-09-13, three volumes spanning both OCR tiers and 1798-1906, as
    (entry-shaped lines killed / non-entry lines caught) per volume sample:

                            1906BPL       micro13    longworth1798   ad-marker lines kept
        median  x 1.5     1,038 / 951     16 / 87      84 / 589           87 (78%)
        body    x 1.4       101 / 723     19 / 80      36 / 330           87 (78%)

    Identical advertising retention, a tenth of the entry kills on the thick tier. Hand-read:
    1906BPL 0 newly-killed and 937 rescued per 300 leaves (~3,900 volume-wide, `44 Mich'l carp'r
    h 2727 Fort Hamilton P'kway`); longworth 1 newly-killed against 49 rescued. The one
    regression is micro13, 4 newly-killed against 1 rescued in 2,840 lines, and all four are real
    entries with OCR trash appended that makes them wide (`Mason Nehemiah, merchant 116 High
    iple |`) -- a wash, accepted for the thick-tier gain.

    ⚠️ THE ENTRY-SHAPED COUNTS ABOVE ARE A REGEX PROXY, not gold: an occupation token plus a digit
    plus 4+ words. That proxy missed `roofer`, `tinsmith` and `cloakmkr` during the measurement,
    so it UNDERCOUNTS entries and the true rescue is larger than 937. The direction was confirmed
    by reading samples of every delta cell, which is the evidence that matters here; treat the
    absolute numbers as estimates. Scoring this against data/entry_labels_1906BPL.jsonl would
    need a labelling pass aimed at wide lines -- the 140 existing labels are a general sample and
    almost none land on them.

    UNCHANGED FAILURE MODE, stated so it is not mistaken for a fix: a leaf that is ENTIRELY one
    display advertisement has no body mode to find, so this calibrates to the ad exactly as the
    plain median did. That is what `context.band` and the page-type classifier are for.

    Whole-volume effect: 1906BPL 199,012 -> 205,103 kept (+6,091), `banner` drops 9,492 -> 3,401;
    micro_IABROOKLYN_0013 2,889 -> 2,899, `banner` 109 -> 99.

    ⚠️ `data/1906BPL_lines.jsonl` WAS NOT REGENERATED and still holds the 199,012-line version.
    Everything measured on it still reproduces against it; nothing is retracted. But it is no
    longer what this script produces, so entry_rate's 97.5%, the band A/B (pre-registered), the
    implied-surname counts and the 23.5% dispute rate are all pinned to a population that a
    re-run replaces. docs/BANNER_CORRECTION.md is the canonical record and lists every one.
    """
    if not widths:
        return 1.0
    m = statistics.median(widths) or 1.0
    body = [w for w in widths if w >= BODY_WIDTH_FLOOR * m]
    return (statistics.median(body) if body else m) or 1.0


def page_geometry(lines):
    """(median_height, body_width, ad_score) for one page's [(box, text, height)].

    Everything is judged against the PAGE'S OWN distribution, so the rules are self-calibrating
    across a 1786 single-column folio and a 1933 six-column Polk without a column count.

    The width statistic is `body_width`, NOT a plain median -- read that docstring before
    changing it, and note that `ad_score`'s `wide` term moved with it, so ad-score values are
    not comparable across that change.

    Column detection was tried here first and removed. `detection_recall.py:columns_from_boxes`
    clusters left edges and works well on Surya REGION boxes -- a handful of big blocks per
    page. hOCR gives ~260 LINE boxes whose left edges are legitimately multi-modal: on 1906BPL
    leaf 606 the two body columns sit at x=428 (78 lines) and x=1049 (53), but wrapped-line
    indents at 516 and 1018 are dense enough to read as column starts too. Every indent became
    a spurious boundary, the real margins fell outside the derived spans, and the filter
    inverted -- dropping 64% of the page including clean entries ("Kramer Aaron furs 56 Bond")
    while keeping ad copy ("Telephone, 4036 Williamsburgh."). Do not reintroduce it without
    box-level gold to check it against.
    """
    if not lines:
        return 1.0, 1.0, 0.0
    heights = [h for _, _, h in lines]                     # printed line height, not union height
    widths = [b[2] - b[0] for b, _, _ in lines]
    med_h = statistics.median(heights) or 1.0
    med_w = body_width(widths)
    areas = [w * h for w, h in zip(widths, heights)]
    total = sum(areas) or 1
    big = sum(a for a, h in zip(areas, heights) if h > med_h * BIG_RATIO) / total
    wide = sum(1 for w in widths if w > med_w * WIDE_RATIO) / len(lines)
    return med_h, med_w, big + wide


def too_wide(box, body):
    """Wider than WIDE_RATIO `body` widths: geom_reject's `banner` test, and sweep's to count what
    the one-column rescue kept."""
    return box[2] - box[0] > body * WIDE_RATIO


def one_column(lines, body):
    """How wide an entry may run on this page when its text block is one column: the block's width
    (p95 of right edges less p5 of left edges) give or take BLOCK_TOL, at most RESCUE_MAX `body`
    widths. None when the block is wider than BLOCK_ONE_COLUMN bodies (columns side by side) or
    the page has under 8 lines. geom_reject's `col_w` for a page with no re-OCR tile."""
    if len(lines) < 8:
        return None
    x0s = sorted(b[0] for b, _, _ in lines)
    x1s = sorted(b[2] for b, _, _ in lines)
    block = x1s[int(0.95 * (len(x1s) - 1))] - x0s[int(0.05 * (len(x0s) - 1))]
    if block > BLOCK_ONE_COLUMN * body:
        return None
    return min(BLOCK_TOL * block, RESCUE_MAX * body)


def banner_report(stats: dict, reasons: dict) -> list:
    """What the run says about `banner`, from sweep's stats: the one-column rescue's count or why
    it was off, and a warning past BANNER_WARN."""
    out, cut = [], reasons.get("banner", 0)
    if stats["banner_rescue_off"]:
        out.append(f"  `banner` kept no wide lines: the OCR ran lines across a gutter on "
                   f"{stats['split_leaves']:,} of {stats['leaves']:,} leaves, so a wide line that "
                   f"reads like an entry may be two")
    elif stats["banner_rescued"]:
        out.append(f"  {stats['banner_rescued']:,} lines wider than the page's body kept: they read "
                   f"like entries and fit a one-column page")
    share = cut / max(stats["past_text"], 1)
    if share >= BANNER_WARN:
        out.append(f"  ⚠ {cut:,} lines ({share:.1%} of those past the text filter) were cut as "
                   f"`banner`, wider than {WIDE_RATIO}x the page's body lines. Read them in "
                   f"--dump-dropped before trusting the run: on some layouts they are entries.")
    return out


def geom_reject(box, height, med_h, med_w, col_w=None, text=""):
    """Reason this line's geometry says it is not a body entry, or None to keep it.

    `med_w` must come from page_geometry, i.e. be a `body_width` and not a plain median.
    `col_w`: a re-OCR'd leaf's widest column tile, or one_column's width for a page without one,
    inside which an entry-like line is no banner (BANNER_ENTRY).

    ⚠️ THE SIX-LEAF "NO FALSE POSITIVES FOUND" CLAIM WAS WRONG, and it is worth knowing how it
    got made. The original note here read: 28 drops in 1,557 lines, every one inspected a running
    head, an ad headline, or OCR garbage, no false positives. That was six leaves. At 300 leaves
    the false-positive class is unmissable -- `banner` alone was killing 1,038 entry-shaped lines
    per 300 leaves, 58% of them single-segment lines that no join had touched
    (`Passiglia Jos barber h 708 DeKalb av`). Six leaves could not have shown it and a bigger
    sample was never run. The keep-rate figures below were the only thing being watched, and a
    keep-rate cannot distinguish cutting advertising from cutting people.

    It was found by reading --dump-dropped, which is the whole reason that flag exists.

    Keep-rates, text+geometry, whole volume: 1906BPL **70.1%** (199,012 -> 205,103 lines, +6,091)
    and micro_IABROOKLYN_0013 **83.8%** (2,889 -> 2,899). The pre-correction figures were 68.0%
    and 83.5%; the six-leaf 73.1% that used to be quoted here is not comparable to either and has
    been dropped. Text alone keeps 72.5% whole-volume, which the correction does not change.
    """
    if height > med_h * BIG_RATIO:
        return "bigtype"
    if too_wide(box, med_w):
        if col_w and box[2] - box[0] <= col_w and BANNER_ENTRY.match(text):
            return None
        return "banner"
    return None


def left_margins(boxes, tol=18, min_share=0.04):
    """Left-edge clusters holding a real share of the page -- entries share margins, junk does not."""
    xs = sorted(b[0] for b in boxes)
    if not xs:
        return []
    groups, cur = [], [xs[0]]
    for x in xs[1:]:
        if x - cur[-1] <= tol:
            cur.append(x)
        else:
            groups.append(cur)
            cur = [x]
    groups.append(cur)
    need = max(6, int(min_share * len(boxes)))
    return [(g[0], g[-1]) for g in groups if len(g) >= need]


def margin_reject(box, margins, tol):
    """OFF BY DEFAULT -- opt in with --drop-off-margin, and read the trade-off first.

    Buys roughly 3 extra points of cut (73.1% -> 71.7% on the six-leaf sample) and does cut
    real advertising and OCR noise. But it also cuts real entries, because the FIRST entry of a
    column is often outdented past its own margin: "Kramer Aaron furs 56 Bond" starts at x=397
    against a 428 margin, "Petersen Andreas foreman h 294 Hem-" at 403 against 433. Widening
    the tolerance recovers those and simultaneously recovers the ad text sharing the same
    margin, so the two classes are not separable by left edge alone. Three points of cut is not
    worth silently deleting entries, which is why this is opt-in and the default is off.
    """
    if not margins:
        return None
    return None if any(lo - tol <= box[0] <= hi + tol for lo, hi in margins) else "off-margin"


# ==============================================================================================
# Volume sweep
# ==============================================================================================
# The `[publisher=X]` tokens actually present in the SFT data (data/synth_train_250k.jsonl).
# Source of truth for the whole repo -- data_prep/backfill_publisher.py imports this set to audit
# the catalog column against it, so the list lives in one place.
TRAINED_VOCAB = {
    "trow", "polk-tulsa", "lain", "polk", "longworth", "doggett", "upington",
    "duncan", "hopehenderson", "smith", "boyd", "hearne", "rode", "mb",
    "mercein", "franks", "ogden",
}

# Catalog spellings that are a trained token wearing a possessive, an extra "s", or the firm's
# full name. The last two fell back to 'trow' until 2026-12-12 (Lain 1857 and 1859, M&B 1931).
_TAG_ALIASES = {"hearnes": "hearne", "doggetts": "doggett",
                "hope & henderson": "hopehenderson", "hope&henderson": "hopehenderson",
                "j. lain and company": "lain", "manhattan & bronx directory co.": "mb"}


def tag_publisher(publisher: str):
    """(tag, why) -- the trained token to put in the [publisher=X] tag for a catalog publisher.

    `publisher` is catalog truth and is often out of vocabulary: `spooner` is a real Brooklyn
    publisher the model has simply never seen, and `trow/wilson` is a partnership recorded under
    both names. Emitting either verbatim tags the volume with a token that was never trained,
    which is a *different* failure from a wrong-but-trained tag rather than a lesser one -- and
    since the tag is interpolated as free text, both pass silently.

        exact trained token                      -> itself
        possessive or spelling variant           -> the trained token   ("hearnes"     -> hearne)
        partnership with a trained partner       -> that partner        ("trow/wilson" -> trow)
        anything else                            -> "trow", and say so

    The last case is a fallback, not an answer: picking a trained stand-in for a genuinely unseen
    publisher (spooner, reynolds, donnelley) needs an A/B, not an assumption.
    """
    raw = (publisher or "").strip().lower()
    if not raw:
        return "trow", "no publisher in the catalog"
    if raw in TRAINED_VOCAB:
        return raw, ""

    alias = _TAG_ALIASES.get(raw) or re.sub(r"['’]s$|s['’]$|['’]$", "", raw)
    alias = _TAG_ALIASES.get(alias, alias)
    if alias in TRAINED_VOCAB:
        return alias, f"{raw!r} normalised to the trained token {alias!r}"

    for atom in re.split(r"[/&]", raw):
        atom = _TAG_ALIASES.get(atom.strip(), atom.strip())
        if atom in TRAINED_VOCAB:
            return atom, f"{raw!r} tagged as its trained partner {atom!r}"

    return "trow", f"{raw!r} is not in the trained vocabulary -- falling back to 'trow'"


def lookup_master(ident: str):
    """(publisher, year) from master_directories.csv, or ('', '') if the volume is not listed."""
    if not MASTER.exists():
        return "", ""
    with open(MASTER, encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("id") == ident:
                return (row.get("publisher") or "").strip().lower(), (row.get("year") or "").strip()
    return "", ""


EMPTY_RECORD = {"name": "", "is_business": False, "spouse_name": "", "race_designation": "",
                "occupation_role": "", "employer": "", "address": "", "home_address": ""}


# ---------------------------------------------------------------------------------------------
# DITTO-LEAD NORMALIZATION -- measured, not assumed (2026-09-10)
#
# A surname-repeat ditto is printed as `"` and ABBYY reads it as `44`. The generator never emits
# `44` (trained forms are `-` and `" `), so it is out of distribution for every adapter here, and
# it is not cosmetic: it makes the model run the `name` field too far and swallow the occupation.
#
#     44 Wm elk h 86 Laf av   ->  name='44 Wm elk'   occupation=''
#      " Wm elk h 86 Laf av   ->  name='" Wm'        occupation='clk'
#
# n=500 paired rows on 2b-100k, pre-registered: 14 rows where the raw form swallows the occupation
# and the substituted form does not, against 1 the other way. McNemar exact p=0.0010. Non-name
# fields move on 8.2% of rows. Full record: results/ab_ditto44_1906BPL_2b100k*.
#
# WHY A FREQUENCY GATE RATHER THAN A HARD-CODED `44`. `44` is a real house number, so substituting
# it blind would corrupt any line that legitimately starts with one. What proves it is a ditto in
# 1906BPL is the DISTRIBUTION: it leads 84,053 of 199,012 lines (42%). No volume has 42% of its
# entries at house number 44. So a digit form is treated as a ditto only when its share of leading
# tokens is implausibly high for a real address, and the threshold is reported so the call is
# visible rather than buried. On micro_IABROOKLYN_0013 (tesseract) `44` never leads a line at all
# and the gate correctly fires on nothing.
#
# ⚠️ AN EARLIER VERSION ADMITTED PUNCTUATION ON SHAPE ALONE, arguing that a directory line never
# legitimately begins with `**` or `“`. **That was wrong in BOTH directions and the gold panel
# proves it.** Corrected 2026-09-10 after the tail was actually looked at.
#
# WRONG DIRECTION 1 -- over-firing. Shape says nothing about whether a mark introduces an ENTRY.
# On 1906BPL, `“` is followed by a name on 98% of its lines; `—` on 27% (`— ■ Telephone Call:`,
# `— Bay Ridge` are headings) and `*` on 43%. Shape-only rewrote ~430 heading/junk lines as dittos.
#
# WRONG DIRECTION 2 -- and this is the dangerous one. **The same glyph is a ditto in one volume and
# an OCR speck on a COMPLETE entry in another.** From the gold panel, which is a different OCR
# engine across 1786-1933:
#
#     1906BPL   `«* Peter ironwkr h 1355 St Mark s av`      ditto  (given name follows)
#     nyu       `« Douglas Charles. mer. 80 Elm`            SPECK  (surname follows)
#     nyu       `| Devlin Jeremiah, clothier, 33 John`      SPECK
#     nyu       `'Clark Bernard, liquors, 183 Varick`       SPECK
#     polk1917  `" Jno H r205 W141st`                       ditto
#
# Rewriting `'Clark Bernard` to `" Clark Bernard` marks a complete entry as a ditto, and then the
# cross-line pass in postprocess/resolve_dittos.py OVERWRITES `Clark` with the previous line's
# surname. A correct record becomes a confidently wrong one, silently, at scale.
#
# The obvious repair -- look the follower up in the repo's name vocabularies -- does not work
# either: on the panel's 380 non-letter-leading gold rows it is AMBIGUOUS on 188 (52%), because
# `Clark`, `Dick`, `Thomas`, `Henry` are both surnames and given names.
#
# SO THE RULE IS DELIBERATELY CONSERVATIVE, and rests on the one property that IS volume-general:
# **a ditto convention is high-frequency by construction.** It exists to save column inches, so a
# volume that uses one uses it on a large share of lines. A mark leading 0.02% of lines is not that
# volume's convention -- it is OCR noise or a speck. That single threshold rejects the NYU-style
# specks and the ambiguous long tail at once, without needing to classify either.
#
# Measured separation on 1906BPL (share of lines / fraction followed by a name-shaped token):
#
#     44  42.24% 98%  ADMIT      *    0.21% 43%  review      —   0.13% 27%  review
#     “   22.22% 98%  ADMIT      '*   0.16% 99%  review      ‘   0.10% 84%  review
#     "    1.25% 97%  ADMIT      *'   0.14% 98%  review      ”   0.05% 92%  review
#     **   0.61% 98%  ADMIT      4    0.70% 62%  review      .   0.04% 14%  review
#
# THE TRADE IS REAL AND IS NOT PURE GAIN: tightening avoids ~430 wrong rewrites and also gives up
# ~900 correct ones (`'*`, `*'`, `4‘`, `”` are genuine dittos that miss on frequency). That is the
# right side of an asymmetric bet -- a missed ditto leaves the line exactly as the model saw it
# before, while a wrong rewrite corrupts a record AND propagates through the surname carry -- but
# it is a bet, not a free lunch. The near-misses go to the review queue rather than being lost.
DITTO_SHAPE = re.compile(r"^(?:[^\w\s]+|\d{1,3}[^\w\s]?|[^\w\s]?\d{1,3})$")
NAME_FOLLOWER = re.compile(r"^(?:[A-Z][a-z’'.]*|[A-Z])$")
DITTO_FREQ_GATE = 0.05        # digit forms: a leading token on >5% of lines is not a house number
DITTO_MIN_SHARE = 0.005       # punctuation forms: below this it is not a volume's convention
DITTO_MIN_FOLLOWER = 0.70     # and it must actually introduce entries, not headings


def ditto_lead_candidates(texts, gate=DITTO_FREQ_GATE, min_share=DITTO_MIN_SHARE,
                          min_follower=DITTO_MIN_FOLLOWER, confirmed=()):
    """Which leading tokens in THIS volume are ditto marks.

    Returns `(admitted, review, stats, n)`. `review` is every token that looks like a mark but
    missed a threshold -- the queue for later refinement, so a near-miss is deferred rather than
    silently dropped. `stats[token] = (count, share, follower_ratio)`.

    ⚠️ CALIBRATE ON THE WHOLE VOLUME. The gates are shares, so a `--leaves` subset calibrates on
    its own sample and admits a different set. Measured: on the full 1906BPL `"` is 1.25% and is
    admitted; on a 21-leaf slice it is 0.42% and falls to review. Neither answer is a bug -- the
    slice genuinely has less evidence -- but only the whole-volume run is the one to ship. A
    subset run is for inspection.
    """
    counts, follow, n = {}, {}, 0
    for t in texts:
        toks = t.split()
        if not toks:
            continue
        n += 1
        w = toks[0]
        counts[w] = counts.get(w, 0) + 1
        if len(toks) > 1 and NAME_FOLLOWER.match(toks[1]):
            follow[w] = follow.get(w, 0) + 1
    admitted, review, stats = set(), {}, {}
    for w, c in counts.items():
        # A confirmed mark may be letters: ABBYY-8 reads the 1910s Trow/Brooklyn `"` as `ii`,
        # `n`, `it`, `i`, `ti` on 1.05M run-set lines (measured 2026-10-04). Letters are never
        # admitted on the numbers alone -- `n` is also "near" in a wrapped address -- only by a
        # human verdict per volume (data_prep/ditto_decisions.json).
        if not DITTO_SHAPE.match(w) and w not in confirmed:
            continue
        share, ratio = c / max(n, 1), follow.get(w, 0) / c
        stats[w] = (c, share, ratio)
        floor = gate if any(ch.isdigit() for ch in w) else min_share
        # `confirmed` is a human's verdict from a previous run's review queue. It bypasses the
        # SHARE floor (the protection against rare specks, which a person has now ruled out for
        # this volume) but NOT the follower ratio, because that is a property of the data rather
        # than a judgement call -- nobody should be able to promote `—` at 27% by hand.
        if (share > floor or w in confirmed) and ratio >= min_follower:
            admitted.add(w)
        else:
            review[w] = (c, share, ratio)
    return admitted, review, stats, n


def strip_ditto_speck(text, marks):
    """Drop a leading OCR speck when the REAL ditto mark sits right behind it.

        `! 44 Philip meat Wallabout mkt h 687 Quincy`  ->  `44 Philip meat ...`
        `| 44 Sam'l pictures 1092 Bedford av`          ->  `44 Sam'l pictures ...`

    1,021 lines of 1906BPL (0.51%) look like this, and the leading-token rule cannot see any of
    them: position 1 is the speck, position 2 is the mark. They were previously the worst case in
    the file -- no normalization AND two junk tokens into the model.

    This is the SAFE half of the tail, and only because it needs no judgement about the speck
    itself: the mark behind it is one the volume has already proven, so the speck is whatever is
    in front of a known ditto. That is exactly the inference the ambiguous tail does not support.
    """
    toks = text.split(None, 2)
    if len(toks) >= 2 and toks[1] in marks and DITTO_SHAPE.match(toks[0]) \
            and toks[0] not in marks and len(toks[0]) <= 2:
        return " ".join(toks[1:])
    return text


def normalize_ditto_lead(text, marks):
    """Replace a LEADING ditto mark with `"`, the trained form. Leading token only.

    `44` anywhere else in a line is a house number and is never touched. Returns the text
    unchanged when nothing applies, so the caller can test identity to know whether to record
    the original.

    KNOWN GAP, and it is NARROWER than this docstring used to claim. The old text said "Trow
    prints its ditto GLUED to the given name (`-Michl`, no space) ... a Trow volume gets no
    benefit from this." That came from `style_profiles/trow_manhattan_1890s.md`, which observed it
    on an 1890s volume, and it was generalized to "Trow" without measurement.

    MEASURED 2026-09-13 on trowsgeneraldire1915trow, 1,484,446 kept lines: the 1915 ditto IS a
    separate leading token and this function normalized **128,911 lines (8.7%)**. The glued
    dash+word form leads 271 lines (0.018%) and those are institutional ad copy, not dittos. So
    the gap is real for the 1890s volume the card read, and false for 1915 -- a per-VOLUME fact
    that was recorded as a per-PUBLISHER one. `data_prep/reconcile_style_profiles.py` is the
    instrument that caught it.

    The 1915 ditto instead FRAGMENTS across OCR variants, which is a different and more useful
    gap: one printed mark reads as `,,` `..` `„` `11` `.1` `,1`, and each variant is gated
    independently, so a convention that is collectively ~9% of lines is admitted only in the parts
    that individually clear a floor. `.1` (0.72% of lines, 98% name-followed) and `,1` (0.24%,
    99%) both miss the 5% DIGIT gate purely because they contain a digit. Promoting them with
    `--ditto-marks .1,,1` after review adds 21,289 lines; that is what the review queue is for.
    """
    toks = text.split(None, 1)
    if not toks or toks[0] not in marks:
        return text
    return '" ' + toks[1] if len(toks) > 1 else '"'


BAND_PAD = 0.015          # measured, see docs/PAGE_TYPE_CLASSIFIER.md STATUS 3
BAND_MIN_DITTO_LINES = 20


def leaf_bands(buffered, marks, pad=BAND_PAD, min_lines=BAND_MIN_DITTO_LINES):
    """{leaf: (top_frac, bottom_frac)} — where the residential listing sits on each leaf.

    Advertising in a dense directory is sold as a STRIP across the head and foot of ordinary
    listing pages, not by the page: on 1906BPL ditto-lead density is 0.7% in the top decile, 45%
    through the middle eight and 0.0% in the bottom one, and 94% of listing-span leaves have that
    shape. So the body is bounded by the extent of the volume's own ditto-lead lines, padded.

    Measured against 239 hand-labelled leaves (190 with the guess visible, 49 blind):
    **zero advertising lines admitted**, at a cost of 137 lost listing lines in ~63,000 (0.2%) --
    the harmless direction, a lost line being a lost record where an admitted ad line is a
    fabricated person.

    Two properties matter and both are deliberate:

    * **It reads `marks`, the volume's OWN admitted ditto set**, never a hard-coded glyph. A book
      whose gate admits nothing gets no bands at all rather than wrong ones.
    * **It runs on the BUFFERED lines**, i.e. after text_reject. That is not incidental -- it is
      the whole fix. `44` is ABBYY's ditto mark and also a literal street number, and the
      recurring Temple Bar advertisement carries `44 COURT ST.`; computing the extent over
      unfiltered lines let that drag the top edge into the advertisement, admitting 22 lines of ad
      copy on leaf 904 alone. text_reject already calls it `allcaps`, so filtering first costs
      nothing and closes it.

    Returns nothing for a leaf with fewer than `min_lines` ditto lines. That is the honest answer
    for a full-page advertisement or a volume that does not use dittos, and those leaves are what
    a review queue is for -- they are NOT silently banded.
    """
    if not marks:
        return {}
    ys = {}
    for text, leaf, box, dims in buffered:
        if not dims:
            continue
        tok = text.split()[0] if text.split() else ""
        if tok in marks:
            ys.setdefault(leaf, []).append(box[1] / dims[1])
    return {leaf: (max(0.0, min(v) - pad), min(1.0, max(v) + pad))
            for leaf, v in ys.items() if len(v) >= min_lines}


START_CAP_Q = 0.99      # start_cap: this quantile of the volume's model run-overs' join indents...
START_CAP_MIN = 1000    # ...measured over at least this many of them, or no cap (Longworth 1826's 51
                        # put the 99th percentile at 182 line heights; the pilot's Boyd has one)


def start_cap(item, leaves, indent_ratio=INDENT_RATIO) -> dict:
    """How far right a model-read start may still join on the indent (join_wraps): the
    START_CAP_Q quantile of the indents at which the volume's model run-overs (`cont` 1) join,
    the run-overs the model itself confirms, in line heights. A pass of the joiner, uncapped, over
    the leaves as sweep reads them. {"start_cap": float or None, "run_over_joins": n}."""
    seen, stats = [], Counter()
    for leaf in leaves:
        raw, _dims, cont, text_x, sources = page_raw(item, leaf, True, stats)
        if raw and cont is not None:
            med_h = statistics.median([b[3] - b[1] for b, _ in raw]) or 1.0
            join_wraps(raw, med_h, False, indent_ratio, cont, text_x, sources, None, seen)
    runs = sorted(d for d, c, _s in seen if c)
    cap = round(runs[int(START_CAP_Q * (len(runs) - 1))], 2) if len(runs) >= START_CAP_MIN else None
    return {"start_cap": cap, "run_over_joins": len(runs)}


def page_raw(item, leaf, split_columns, stats):
    """One leaf's lines as join_wraps takes them: (raw, dims, cont, text_x, sources). sweep's first
    step, start_cap's and eval/line_assembly.py `joins`', so a joiner change is measured on exactly
    what it reads. Counts side bands, column splits and dropped `cont` into `stats`."""
    if not split_columns:
        raw, dims = item.page_lines(leaf)
        return raw, dims, None, None, None
    words, dims = item.page_words(leaf)
    # the model's own line structure, where the dump carries one (join_wraps). It is read now,
    # while the lines are still the dump's: strip_side_bands returns one line per line, but a
    # column split re-cuts and re-orders them, so the flag is dropped for a leaf that splits and
    # that leaf joins on the indent alone.
    cont = item.page_cont(leaf) if hasattr(item, "page_cont") else None
    sources = item.page_sources(leaf) if hasattr(item, "page_sources") else None
    words, banded = strip_side_bands(words, dims) if words else (words, 0)
    stats["band_words"] += banded
    stats["band_leaves"] += bool(banded)
    words, cut = split_merged_columns(words, dims) if words else (words, 0)
    raw = words_to_lines(words) if words else None
    stats["splits"] += cut
    stats["split_leaves"] += bool(cut)
    if cont is not None and raw and (cut or len(cont) != len(raw)):
        stats["cont_dropped_leaves"] += 1
        cont = None
    if cont is None or sources is None or len(sources) != len(cont):
        sources = None                                # dropped wherever cont is
    text_x = [text_start(ws) for ws in words] if cont is not None and raw else None
    return raw, dims, cont, text_x, sources


def sweep(item, publisher, year, leaves, use_geometry, margin_tol, join, dropped_fh, out_fh,
          normalize_dittos=True, confirmed_marks=(), band=True, deep_indent=False,
          holdout=None, indent_ratio=INDENT_RATIO, split_columns=False, digit_s=False,
          model_start_cap=None, col_widths=None, neighbour_guard=False):
    """Walk leaves, emit kept lines, return (stats, reasons, ad_scores, ditto_report).

    `neighbour_guard`: join_wraps' `neighbour` (PIPELINE #49), for the microfilm's film re-dump.

    `col_widths`: {leaf: its widest column tile's width}, for the re-OCR'd leaves (geom_reject).
    Other leaves are judged by one_column, when `split_columns` is on (it is how a volume whose
    OCR merges columns is known: MERGED_SPLIT_SHARE turns that rescue off at the end).

    `indent_ratio` is the wrap-join threshold (see calibrate_indent); `model_start_cap` how far a
    model-read start may still join on it (start_cap, join_wraps). `split_columns` cuts hOCR
    lines that run across a two-column page's gutter (see split_merged_columns); it reads words
    through `item.page_words`, and counts cut lines in stats["splits"].

    Kept lines are buffered rather than streamed so the ditto-lead frequency gate can see the
    whole volume before deciding which leading tokens are dittos (~50 MB for a 200k-line book).
    Normalization is applied at EMISSION, after every filter has run on the original text, so the
    text/geometry keep-rates documented above stay exactly as measured.

    `holdout` maps leaf -> tag ("gold" / "adjacent") for leaves an eval set was built from; their
    lines are emitted with `context.eval_holdout` so no consumer has to remember to filter them.
    """
    stats = {"leaves": 0, "raw": 0, "joins": 0, "kept": 0, "splits": 0, "split_leaves": 0,
             "band_words": 0, "band_leaves": 0, "marker_fixes": 0, "digit_fixes": 0,
             "model_runovers": 0, "cont_dropped_leaves": 0, "past_text": 0,
             "banner_rescued": 0, "banner_rescue_off": False}
    reasons, ad_scores, buffered, held = {}, [], [], []
    for n, leaf in enumerate(leaves, 1):
        raw, dims, cont, text_x, sources = page_raw(item, leaf, split_columns, stats)
        if not raw:
            continue
        stats["leaves"] += 1
        stats["raw"] += len(raw)

        # Join BEFORE filtering: a continuation like "259 Himrod" is short enough that the text
        # filter would discard it, and the entry it belongs to would silently lose its address.
        med_h_raw = statistics.median([b[3] - b[1] for b, _ in raw]) or 1.0
        if join:
            lines, joins = join_wraps(raw, med_h_raw, deep_indent, indent_ratio, cont, text_x,
                                      sources, model_start_cap, neighbour=neighbour_guard)
            stats["joins"] += joins
            stats["model_runovers"] += sum(cont) if cont else 0
        else:
            lines = [(b, t, b[3] - b[1]) for b, t in raw]

        med_h, med_w, ad = page_geometry(lines)
        ad_scores.append((leaf, round(ad, 3)))
        margins = left_margins([b for b, _, _ in lines]) if margin_tol is not None else []
        tile = (col_widths or {}).get(leaf)
        col_w = tile or (one_column(lines, med_w) if split_columns else None)

        for box, text, height in lines:
            why = text_reject(text)
            stats["past_text"] += why is None
            if why is None and use_geometry:
                why = geom_reject(box, height, med_h, med_w, col_w, text)
            if why is None and margin_tol is not None:
                why = margin_reject(box, margins, margin_tol)
            if why is not None:
                reasons[why] = reasons.get(why, 0) + 1
                if dropped_fh:
                    dropped_fh.write(f"{leaf}\t{why}\t{box}\t{text}\n")
                continue
            if use_geometry and not tile and too_wide(box, med_w):
                held.append(len(buffered))           # kept by one_column: judged at the end
            buffered.append((text, leaf, list(box), list(dims) if dims else None))
            stats["kept"] += 1
        if n % 50 == 0:
            print(f"  ... {n}/{len(leaves)} leaves, {stats['kept']:,} lines kept", file=sys.stderr)

    stats["banner_rescued"] = len(held)
    if held and stats["split_leaves"] >= MERGED_SPLIT_SHARE * stats["leaves"]:
        # This OCR runs lines across a gutter, so a wide entry-shaped line may be two entries.
        for i in held:
            text, leaf, box, _ = buffered[i]
            if dropped_fh:
                dropped_fh.write(f"{leaf}\tbanner\t{tuple(box)}\t{text}\n")
        reasons["banner"] = reasons.get("banner", 0) + len(held)
        stats["kept"] -= len(held)
        stats["banner_rescued"], stats["banner_rescue_off"] = 0, True
        gone = set(held)
        buffered = [b for i, b in enumerate(buffered) if i not in gone]

    marks, ditto_report = set(), None
    if normalize_dittos:
        marks, review, mark_stats, _total = ditto_lead_candidates(
            (t for t, _, _, _ in buffered), confirmed=confirmed_marks)
        ditto_report = {"marks": sorted(marks), "applied": 0, "despecked": 0,
                        "stats": {w: mark_stats[w] for w in sorted(marks)},
                        "review": dict(sorted(review.items(), key=lambda kv: -kv[1][0])[:40])}
        # one real sample per review token, so a human can judge ditto-vs-speck by reading
        samples = {}
        for text, _, _, _ in buffered:
            tok = text.split()[0] if text.split() else ""
            if tok in ditto_report["review"] and tok not in samples:
                samples[tok] = text[:90]
        ditto_report["samples"] = samples

    bands = leaf_bands(buffered, marks) if band else {}
    band_report = {"leaves_banded": len(bands), "head": 0, "body": 0, "foot": 0,
                   "unbanded": 0} if band else None

    for text, leaf, box, dims in buffered:
        out = text
        if marks:
            # De-speck FIRST: `! 44 Philip ...` only becomes normalizable once the speck is gone.
            out = strip_ditto_speck(out, marks)
            despecked = out != text
            out = normalize_ditto_lead(out, marks)
            if despecked:
                ditto_report["despecked"] += 1
        dittoed = out != text
        out, fixed = fix_residence_markers(out)
        stats["marker_fixes"] += fixed
        if digit_s:                                  # ABBYY-8 volumes only: where it was measured
            out, fixed = fix_digit_s(out)
            stats["digit_fixes"] += fixed
        ctx = {
            "publisher": publisher,                  # already a trained token (tag_publisher)
            "directory_year": year or "",
            "ia_id": item.ident,
            "leaf": leaf,
            # hOCR/jp2 pixel space -- scale to any JPEG you download before using as #xywh=
            "bbox": box,
            "page_size": dims,
        }
        if holdout and leaf in holdout:
            ctx["eval_holdout"] = holdout[leaf]
        if out != text:
            # The audit trail against the page image. Stored only when something changed, so an
            # unnormalized volume costs nothing, and `raw_line` still means "what we fed the model".
            ctx["raw_line_original"] = text
            if dittoed:
                ditto_report["applied"] += 1
        if bands:
            # MARK, never drop. A ditto whose parent surname was cut has nothing to point at, so a
            # cut here would break stage 5 exactly as `alpha_run_filter --apply` does. Downstream
            # decides; this only records. `null` means the leaf had too few ditto lines to bound.
            if dims and leaf in bands:
                top, bot = bands[leaf]
                y = box[1] / dims[1]
                ctx["band"] = "body" if top <= y <= bot else ("head" if y < top else "foot")
                band_report[ctx["band"]] += 1
            else:
                ctx["band"] = None
                band_report["unbanded"] += 1
        out_fh.write(json.dumps({"raw_line": out, "context": ctx, "record": EMPTY_RECORD},
                                ensure_ascii=False) + "\n")
    return stats, reasons, ad_scores, ditto_report, band_report


# ==============================================================================================
def _self_test() -> int:
    assert text_reject("Koebel And'w gilder h 346 Ashford") is None
    # note the ORDER: the length test fires first, so a bare "42" is "short", not "pagenum".
    # _PAGE_NUM only earns its keep on decorated running numbers long enough to survive that.
    assert text_reject("42") == "short"
    assert text_reject("[ 1234 ]") == "pagenum"
    assert text_reject("BROOKLYN DIRECTORY") == "allcaps"
    assert text_reject("ab c") == "short"
    # ...and the ALL-CAPS test fires before the ASCII one, so a purely CJK run reads as
    # "allcaps". Reaching "nonascii" needs lowercase latin mixed with the garbage.
    assert text_reject("九万主九万主九万主") == "allcaps"
    assert text_reject("abc九万主九万主九万主def") == "nonascii"

    # ---- leaf_bands. The ad line is `44 COURT ST.` from 1906BPL leaf 86, not invented: it is a
    # real ditto mark used as a real street number, and computing the extent over UNFILTERED
    # lines let it drag the top edge into the advertisement.
    dims = [2000, 3000]
    buf = [("44 Wm elk h 86 Laf av", 7, [100, 300 + 20 * i, 400, 318 + 20 * i], dims)
           for i in range(25)]                               # body: y 0.100 .. 0.260
    assert leaf_bands(buf, {"44"}) == {7: (0.085, 0.275)}, leaf_bands(buf, {"44"})

    # The same leaf with an ad at the top carrying `44 COURT ST.` at y=0.02. text_reject calls it
    # `allcaps`, so it never reaches the buffer and the band is UNCHANGED.
    assert text_reject("44 COURT ST.") == "allcaps"
    assert leaf_bands(buf, {"44"}) == {7: (0.085, 0.275)}, "filtered ad line must not move the top"

    # Too few ditto lines -> no band at all, rather than a band built on four lines.
    assert leaf_bands(buf[:4], {"44"}) == {}
    # A volume whose gate admitted nothing gets no bands, never a hard-coded glyph.
    assert leaf_bands(buf, set()) == {}
    # A leaf with no page dims cannot be banded: y-fractions would be meaningless.
    assert leaf_bands([(t, l, b, None) for t, l, b, _ in buf], {"44"}) == {}

    # three tidy columns of ten body lines each
    boxes = [(x, 100 + 20 * i, x + 300, 118 + 20 * i) for x in (100, 500, 900) for i in range(10)]
    lines = [(b, "Smith John clk 12 Pine", b[3] - b[1]) for b in boxes]
    med_h, med_w, ad = page_geometry(lines)
    assert (med_h, med_w, ad) == (18, 300, 0.0), (med_h, med_w, ad)
    assert all(geom_reject(b, b[3] - b[1], med_h, med_w) is None for b in boxes)

    # a display-ad headline: tall type
    assert geom_reject((100, 50, 400, 140), 90, med_h, med_w) == "bigtype"
    # a normal-height line running far wider than the page's own body lines
    assert geom_reject((100, 50, 1180, 68), 18, med_h, med_w) == "banner"
    # a re-OCR'd leaf's full-column entry over a body of ditto stubs (Brooklyn 1912 leaf 41)
    full = (1271, 1253, 1965, 1278)
    assert geom_reject(full, 25, 26, 475, None, "—Frank J realestate 43 Woodbine h 496 Hart") == "banner"
    assert geom_reject(full, 25, 26, 475, 910, "—Frank J realestate 43 Woodbine h 496 Hart") is None
    assert geom_reject(full, 25, 26, 475, 910, "ALFORD F. A. CO., fixtures, 1029") is None
    assert geom_reject(full, 25, 26, 475, 910, "The only Publication that will give you") == "banner"
    assert geom_reject(full, 25, 26, 475, 600, "—Frank J realestate 43 Woodbine h 496 Hart") == "banner", \
        "wider than any column: across the gutter"

    # ---- body_width: the BIMODAL page, which is what a real listing leaf looks like and what
    # the plain median got wrong. Proportions are 1906BPL leaf 83: ~40% short fragments (wrap
    # tails like "Laf av", ditto stubs, gutter specks) against a body cluster of full entries.
    frag, body = [40] * 124, [350 + 2 * i for i in range(188)]     # body 350..724, median 537
    ws = frag + body
    assert statistics.median(ws) == 413.0, statistics.median(ws)   # dragged BELOW the body
    assert body_width(ws) == 537.0, body_width(ws)                 # the body's own middle
    # the bug in one line: a full-width body entry, inside the body cluster, that the old
    # `1.5 x plain median` cut (threshold 619) and the new `1.4 x body width` keeps (751).
    entry = (100, 50, 100 + 700, 68)
    assert 700 > 1.5 * statistics.median(ws), "the old rule cut this real entry"
    assert geom_reject(entry, 18, 20.0, body_width(ws)) is None
    # ...and a genuine banner, wider than any body line on the page, is still cut
    assert geom_reject((100, 50, 100 + 1200, 68), 18, 20.0, body_width(ws)) == "banner"
    # a page with no fragment mode is unchanged: body_width IS the median there
    assert body_width(body) == statistics.median(body) == 537.0
    # degenerate pages must not divide by zero or crash
    assert body_width([]) == 1.0 and body_width([0, 0, 0]) == 1.0

    # --- wrapped entries (GROUND_TRUTH_HANDOFF 9a/15) -----------------------------------------
    wrapped = [((100, 100, 400, 118), "Kramer Aaron furs 56 Bond Mihtn h"),
               ((190, 122, 380, 140), "1653 St Mark's av"),      # indented -> continuation
               ((100, 144, 390, 162), "Aaron realestate h 272 S 1st")]  # back at margin -> new
    joined, n = join_wraps(wrapped, 18)
    assert n == 1 and len(joined) == 2, (n, joined)
    assert joined[0][1] == "Kramer Aaron furs 56 Bond Mihtn h 1653 St Mark's av", joined[0][1]
    # the union box spans both printed lines, but the height carried forward is ONE line's, so
    # a joined entry is not mistaken for display type
    assert joined[0][0] == (100, 100, 400, 140) and joined[0][2] == 18, joined[0]
    assert geom_reject(joined[0][0], joined[0][2], 18, 300) is None

    # a hyphenated word-break closes up instead of taking a space
    hyph = [((100, 100, 400, 118), "Petersen Andreas foreman h 294 Hem-"),
            ((190, 122, 300, 140), "street")]
    assert join_wraps(hyph, 18)[0][0][1] == "Petersen Andreas foreman h 294 Hemstreet"

    # a line that is indented but too far below is a new entry, not a continuation
    far = [((100, 100, 400, 118), "Kramer Aaron furs 56 Bond"),
           ((190, 300, 380, 318), "Smith John clk 12 Pine")]
    assert join_wraps(far, 18)[1] == 0

    # --- the DEEP-INDENT gate (word_parent). Cases are real 1906BPL lines. ---------------------
    # A full-surname parent plus a SHALLOW indent is the next entry, not a continuation: a ditto
    # line whose mark the OCR dropped. Joining them fabricates a composite person.
    assert word_parent("Faye Alfred M h 249 Prospect pi")
    merge = [((400, 100, 800, 118), "Faye Alfred M h 249 Prospect pi"),
             ((472, 122, 860, 140), "Edwin M elk h 174 Johnson")]      # indent 72/18 = 4.0
    # OFF BY DEFAULT: the unguarded rule merges the next entry, which is the bug the flag fixes.
    assert join_wraps(merge, 18)[1] == 1, "default must stay the pre-gate behaviour"
    assert join_wraps(merge, 18, deep_indent=True)[1] == 0, \
        "with the gate, a shallow-indent word parent must NOT absorb the next entry"
    # ...and the same parent DOES take a genuine continuation at the deeper wrap indent
    wrap = [((400, 100, 800, 118), "Faye Alfred M h 249 Prospect"),
            ((490, 122, 700, 140), "pi cor Sixth av")]                 # indent 90/18 = 5.0
    assert join_wraps(wrap, 18, deep_indent=True)[1] == 1

    # A ditto-led parent keeps the shallow INDENT_RATIO -- its left edge already sits right of the
    # column margin, so its real continuations measure a smaller indent (3.87 median vs 5.22).
    assert not word_parent('44 Rob’t J jeweler 31 Gold Mhtn h 83')
    ditto = [((430, 100, 800, 118), "44 Rob’t J jeweler 31 Gold Mhtn h 83"),
             ((502, 122, 640, 140), "Garfield pi")]                    # indent 72/18 = 4.0
    assert join_wraps(ditto, 18, deep_indent=True)[1] == 1, "a ditto parent's real wrap must join"

    # A 1-char leading token is a MANGLED mark, not a surname: `w` here was a ditto ABBYY misread.
    assert not word_parent("w Patrick liquors 101 Nassau ay h 603")
    mangled = [((400, 100, 800, 118), "w Patrick liquors 101 Nassau ay h 603"),
               ((472, 122, 620, 140), "Morgan av")]
    assert join_wraps(mangled, 18, deep_indent=True)[1] == 1, \
        "a mangled mark must not be read as a surname"

    # A hyphenated word-break is unambiguous proof of a wrap, so the gate never applies to it.
    # This exemption is load-bearing: 38% of 1906BPL's PROVEN wraps sit below DEEP_INDENT.
    assert not word_parent("Petersen Andreas foreman h 294 Hem-")
    brk = [((400, 100, 800, 118), "Petersen Andreas foreman h 294 Hem-"),
           ((472, 122, 600, 140), "street")]                           # shallow, but hyphenated
    assert join_wraps(brk, 18, deep_indent=True)[0][0][1] == \
        "Petersen Andreas foreman h 294 Hemstreet"

    # The 1856BPL failure that made this opt-in: Smith wraps addresses at a word boundary, so a
    # REAL continuation lands in the gated band with no hyphen to protect it. Recorded as a known
    # false positive of the flag, not as a passing case.
    smith = [((400, 100, 800, 118), "Wood Jonathan, gardener, h. Pacific st. n."),
             ((462, 122, 700, 140), "Washington av.")]                 # indent 62/18 = 3.4
    assert join_wraps(smith, 18)[1] == 1, "default keeps Smith's real wrap"
    assert join_wraps(smith, 18, deep_indent=True)[1] == 0, \
        "and the flag destroys it -- this is why it is not a default"

    # --- a re-OCR'd page's own reading (`cont`, PIPELINE #28) ---------------------------------
    # A run-over the indent leaves apart, because this volume's runovers sit ~2 line heights in
    # and it keeps the 3.0 default. The model read it as part of the entry above, so it joins.
    shallow = [((100, 100, 400, 118), "Hagerty James, glass, 92 John, N. Y. h. 27"),
               ((136, 122, 240, 140), "Hicks")]                          # indent 36/18 = 2.0
    assert join_wraps(shallow, 18)[1] == 0, "the indent alone leaves it apart"
    assert join_wraps(shallow, 18, cont=[0, 1])[1] == 1, "the model's reading joins it"
    assert join_wraps(shallow, 18, cont=[0, 1])[0][0][1] == \
        "Hagerty James, glass, 92 John, N. Y. h. 27 Hicks"
    # ...but a line AT the column margin never joins on the model's word alone. LightOn runs
    # consecutive entries into one line on a dense page (five Boyds on one bench line), and
    # `pair_tile` then marks every printed line after the first a run-over.
    margin = [((100, 100, 400, 118), "Boyd Valentine, ship joiner, h. 114 Adams"),
              ((100, 122, 390, 140), "Boyd William, baker, 41 Gold")]    # indent 0
    assert join_wraps(margin, 18, cont=[0, 1])[1] == 0, "two entries, not an entry and its tail"
    # ...and on a join on the model's word alone the margin is where the entry's TEXT begins.
    # Trow hangs its ditto dash (Trow 1909 vol 1 leaf 97: dash at 746, name at 774), so an entry
    # at the margin sat 1.6 line heights right of a ditto line's box. LightOn's table cell held
    # both entries, so the second was marked a run-over and glued on.
    hang = [((746, 1866, 1319, 1890), "— Philippa sec 51 Front h Mt Vernon N Y"),
            ((775, 1888, 1194, 1908), "Abbihl Jacob H h 408 W 150th")]
    assert join_wraps(hang, 18, cont=[0, 1])[1] == 1, "measured from the dash"
    assert join_wraps(hang, 18, cont=[0, 1], text_x=[774, None])[1] == 0, "from the name: two people"
    # a real run-over under a ditto line sits a line height past the name and still joins (leaf 347)
    under = [((785, 562, 1298, 580), "— Ferdinand flowers 686 Bway h 30"),
             ((830, 584, 923, 601), "W 127th")]
    assert join_wraps(under, 18, cont=[0, 1], text_x=[813, None])[1] == 1, "an entry and its tail"
    # ...and so does one printed AT the name's x, as Trow often sets them (leaf 671, read off the
    # image: dash 1302, `Wm` 1320, `4th` 1320): only a line that opens like a name is measured
    # from the text
    at_name = [((1302, 950, 1690, 968), "— Wm G Z coffee 54 Stone R 23 A h 42"),
               ((1320, 972, 1540, 990), "4th av Bklyn")]
    assert join_wraps(at_name, 18, cont=[0, 1], text_x=[1320, None])[1] == 1, "a run-over at the name"
    # PIPELINE #30, joiner half: a line the model read as a start joins on the indent only up to
    # the volume's start_cap. boyd1890 leaf 105 (the LightOn pilot): a banner beside the drop cap
    # ELLIOTT, read as a start, 6 line heights in, under McElroy John A
    mcelroy = [((561, 3688, 2123, 3763), "McElroy John A, news agent, h 84 Bradford ave"),
               ((891, 3802, 2458, 3857), "LLIOTT, Plumbing, Steam and Gas Fitt")]
    assert join_wraps(mcelroy, 54, cont=[0, 0], sources=["model", "model"])[1] == 1, "the indent alone"
    assert join_wraps(mcelroy, 54, cont=[0, 0], sources=["model", "model"], start_cap=4.0)[1] == 0
    assert join_wraps(mcelroy, 54, cont=[0, 0], sources=["model", "tesseract"], start_cap=4.0)[1] == 1, \
        "only a line the model read"
    # PIPELINE #49: the film re-dump's misplaced box (Lain 1858 microfilm, leaf 142, as dumped):
    # under a full-surname entry the indent glues the next Fitzgerald on; `neighbour` stops it
    fitz = [((1575, 1223, 2600, 1295), "Fitzgerald Thomas, seaman, h. 53 Front"),
            ((2085, 1300, 2900, 1372), "Fitzgerald William, laborer, h. 234 Water")]
    two = dict(cont=[0, 0], sources=["model", "model"])
    assert join_wraps(fitz, 72, **two)[1] == 1, "without the guard, as staged on 2026-11-23"
    assert join_wraps(fitz, 72, **two, neighbour=True)[1] == 0, "two Fitzgeralds"
    for parent, child in [("Essig Peter, salesman, h. 196 High", "Esslinger J. F. warden, h. Henry"),
                          ("E Shannon Thomas, cabinetmkr. h. 2d", "E Shannon Thomas, smith, h. N. 10th"),
                          ("Pike Robert G, President b Clinton", "Pilgrim Charles, veterinary surgeon")]:
        pair = [(fitz[0][0], parent), (fitz[1][0], child)]
        assert join_wraps(pair, 72, **two, neighbour=True)[1] == 0, child
    # ...and a run-over still joins: a place (N Y), a street, or a word not near the surname
    for parent, child in [("Knight Daniel M, merchant 53", "Cedar N Y h Union b"),
                          ("Kennedy James, mason, h.", "Kent av. c. Myrtle av"),
                          ("Robinson Wm, carman, h.", "Bridge n. Water")]:
        pair = [(fitz[0][0], parent), (fitz[1][0], child)]
        assert join_wraps(pair, 72, **two, neighbour=True)[1] == 1, child
    assert opens_entry("Fitzgerald William, laborer", False) is False, "#47 alone: a block only"
    assert opens_entry("— John engineer h 564 E 144th", False) is True, "a mark always"
    seen = []
    join_wraps(shallow, 18, cont=[0, 1], sources=["model", "model"], seen=seen)
    assert seen == [(2.0, 1, "model")], seen
    assert text_start([[746, 0, 760, 9, 0, "—"], [774, 0, 830, 9, 0, "Philippa"]]) == 774
    assert text_start([[100, 0, 120, 9, 0, "84"], [130, 0, 190, 9, 0, "William"]]) is None
    assert text_start([[100, 0, 160, 9, 0, "Abbihl"]]) is None
    # a start the model wrote as a line of its own ("Brunt", "derbilt av.", Smith 1855) keeps
    # the indent rule as its fallback: cont says start, the indent says run-over
    assert join_wraps(wrapped, 18, cont=[0, 0, 0])[1] == 1, "the indent rule still runs"

    # margins: three dense clusters; junk in the gutter matches none of them
    ms = left_margins(boxes)
    assert ms == [(100, 100), (500, 500), (900, 900)], ms
    assert margin_reject((100, 200, 400, 218), ms, 40) is None
    assert margin_reject((10, 200, 60, 218), ms, 40) == "off-margin"
    # the outdented first-entry case this rule gets WRONG at a tight tolerance, right at 40
    assert margin_reject((69, 200, 369, 218), ms, 18) == "off-margin"
    assert margin_reject((69, 200, 369, 218), ms, 40) is None
    # with no margins found (a sparse page) the rule abstains rather than rejecting everything
    assert margin_reject((10, 200, 60, 218), [], 40) is None

    markup = ('<div class="ocr_page" title="bbox 0 0 2000 3000">'
              '<p><span class="ocr_line" title="bbox 100 100 400 118">'
              '<span class="ocrx_word" title="bbox 100 100 200 118; x_wconf 90">Smith</span> '
              '<span class="ocrx_word" title="bbox 210 100 400 118; x_wconf 90">John</span>'
              '</span></p>')
    got = hocr_lines(markup)
    assert got == [((100, 100, 400, 118), "Smith John")], got
    assert hocr_words(markup) == [[[100, 100, 200, 118, 90, "Smith"],
                                   [210, 100, 400, 118, 90, "John"]]]
    assert page_dims(markup) == (2000, 3000)

    # Both hOCR dialects this corpus actually contains. The tesseract form is verbatim from
    # micro_IABROOKLYN_0013 leaf 20; reading it as None left page_size null on that whole volume.
    tess = ('<div class="ocr_page" id="page_000020" title="image '
            '&quot;/tmp/micro_IABROOKLYN_0013_jp2/micro_IABROOKLYN_0013_0020.jp2&quot;; '
            'bbox 0 0 2572 4507; ppageno 0; scan_res 400 400">')
    assert page_dims(tess) == (2572, 4507), page_dims(tess)

    # ---- ditto-lead normalization. Cases are REAL LINES from 1906BPL and micro13, not invented;
    # the apostrophe post-mortem in HANDOFF is about exactly this (a test written from
    # imagination confirms the imagined case).
    #
    # A volume where `44` leads 40% of lines: it is the ditto, and the gate says so.
    dense = (["44 Wm elk h 86 Laf av"] * 40 + ["** Louis clothing 288 Atlantic ay"] * 5
             + [f"Ackerman{i} lab h 1 Main" for i in range(55)])
    marks, review, _, _ = ditto_lead_candidates(dense)
    assert marks == {"44", "**"}, marks
    assert normalize_ditto_lead("44 Wm elk h 86 Laf av", marks) == '" Wm elk h 86 Laf av'
    assert normalize_ditto_lead("** Louis clothing 288 Atlantic ay", marks) == \
        '" Louis clothing 288 Atlantic ay'
    # A volume where 44 is a house number: it is RARE, so the gate must not fire. Without the
    # frequency test this line would silently become a ditto and lose its address.
    sparse = ["44 Broadway grocer"] + [f"Ackerman{i} lab h 1 Main" for i in range(99)]
    marks_sparse, _, _, _ = ditto_lead_candidates(sparse)
    assert marks_sparse == set(), marks_sparse
    assert normalize_ditto_lead("44 Broadway grocer", set()) == "44 Broadway grocer"
    # LEADING token only -- a 44 inside the line is a house number in every volume
    assert normalize_ditto_lead("Ackerman Jos lab h 44 Main", {"44"}) == "Ackerman Jos lab h 44 Main"
    # a real surname is never a mark, whatever the gate decided
    assert normalize_ditto_lead("Ackerman Jos lab h 1 Main", {"44"}) == "Ackerman Jos lab h 1 Main"
    # micro13 (tesseract) has NO 44-lead lines at all; the gate must fire on nothing
    marks_micro, _, _, _ = ditto_lead_candidates([f"Brady John{i}, tavern Jackson" for i in range(50)])
    assert marks_micro == set(), marks_micro
    # a bare mark with nothing after it does not crash
    assert normalize_ditto_lead('44', {"44"}) == '"'

    # ---- the NAME-FOLLOWER test, which is what stops a heading mark being read as a ditto.
    # `—` leads 254 lines of 1906BPL and only 27% introduce an entry (`— Bay Ridge` is a section
    # heading). Shape alone admitted it; the ratio must not.
    headings = ["— Bay Ridge"] * 3 + ["— ■ Telephone Call:"] * 12 + \
               [f"Ackerman{i} lab h 1 Main" for i in range(85)]
    m_h, rev_h, _, _ = ditto_lead_candidates(headings)
    assert "—" not in m_h, "a mark that mostly introduces headings is not a ditto"
    assert "—" in rev_h, "and it belongs in the review queue, not silently dropped"

    # ---- THE CASE THE GOLD PANEL TAUGHT: the same glyph is a ditto in one volume and an OCR
    # speck on a COMPLETE entry in another. These are real nyu_eval lines. Rewriting them would
    # mark a full entry as a ditto and the surname carry would then overwrite `Clark`/`Devlin`.
    nyu = (["'Clark Bernard, liquors, 183 Varick, h. 183 Varick",
            "| Devlin Jeremiah, clothier, 33 John",
            "« Douglas Charles. mer. 80 Elm"]
           + [f"Ackerman{i} lab h 1 Main" for i in range(300)])
    m_nyu, _, _, _ = ditto_lead_candidates(nyu)
    assert m_nyu == set(), f"rare specks must never be admitted as marks: {m_nyu}"

    # ---- speck stripping: safe ONLY because the mark behind it is already proven for the volume
    assert strip_ditto_speck("! 44 Philip meat Wallabout mkt", {"44"}) == "44 Philip meat Wallabout mkt"
    assert strip_ditto_speck("| 44 Sam'l pictures 1092 Bedford av", {"44"}) == \
        "44 Sam'l pictures 1092 Bedford av"
    # nothing behind the speck that is a known mark -> untouched
    assert strip_ditto_speck("| Devlin Jeremiah, clothier", {"44"}) == "| Devlin Jeremiah, clothier"
    # the speck must be short and mark-shaped; a real leading word is never stripped
    assert strip_ditto_speck("No. 44 Philip meat", {"44"}) == "No. 44 Philip meat"
    # and de-specking then normalizing composes to the intended end state
    assert normalize_ditto_lead(strip_ditto_speck("! 44 Philip meat", {"44"}), {"44"}) == \
        '" Philip meat'

    # ---- --ditto-marks: a human promoting a mark from the review queue. `'*` is 0.16% of
    # 1906BPL (below the share floor) but 99% name-followed, so it is a real ditto the gate
    # gives up. Confirming it must work...
    rare = (["'* Peroxide & Chemical Co 356 13th"]                    # 1 of 401 = 0.25%
            + [f"Ackerman{i} lab h 1 Main" for i in range(400)])
    assert "'*" not in ditto_lead_candidates(rare)[0], "rare mark is not admitted by default"
    assert "'*" in ditto_lead_candidates(rare, confirmed=("'*",))[0], "a human can confirm it"
    # ...but confirming must NOT be able to override the follower ratio, which is a property of
    # the data rather than a judgement. `—` introduces headings 73% of the time on 1906BPL.
    heads = ["— ■ Telephone Call:"] * 30 + [f"Ackerman{i} lab h 1 Main" for i in range(70)]
    assert "—" not in ditto_lead_candidates(heads, confirmed=("—",))[0], \
        "a heading mark must not be promotable by hand"
    # ...and a letter-shaped mark is never admitted unconfirmed, however common: Trow 1915's
    # `ii` leads 33% of its lines, and `n` is also "near" in a wrapped address
    trow = ["ii Geo J gro 424 E80th"] * 40 + [f"Ackerman{i} lab h 1 Main" for i in range(60)]
    assert "ii" not in ditto_lead_candidates(trow)[0], "letters are never admitted on counts"
    assert "ii" in ditto_lead_candidates(trow, confirmed=("ii",))[0], "a human can confirm them"
    assert normalize_ditto_lead("ii Geo J gro 424 E80th", {"ii"}) == '" Geo J gro 424 E80th'
    near = ["n fulton h 12 Main"] * 40 + [f"Ackerman{i} lab h 1 Main" for i in range(60)]
    assert "n" not in ditto_lead_candidates(near, confirmed=("n",))[0], \
        "a confirmed letter still needs the name-follower ratio"

    # --- strip_side_bands: Boyd 1890's side banner, word boxes from leaf 45 and leaf 75
    dims_b = [2648, 4216]
    lead = [[[340, 100, 534, 140, 0, "■^S2_"], [534, 100, 786, 140, 44, "Corroll"],
             [786, 100, 935, 140, 31, "Mrs"], [935, 100, 1137, 140, 34, "John,"]],
            [[339, 200, 535, 240, 0, "g_«H"], [535, 200, 740, 240, 29, "Corse"],
             [740, 200, 891, 240, 34, "Mrs"]],
            [[337, 300, 535, 340, 0, "£jjgr"], [535, 300, 740, 340, 24, "Corse"],
             [740, 300, 954, 340, 14, "Titus,"]],
            [[340, 400, 534, 440, 0, "^^j"], [534, 400, 818, 440, 34, "Costello"],
             [818, 400, 1116, 440, 43, "Michael,"]],
            [[536, 500, 794, 540, 45, "Cornell"], [794, 500, 1079, 540, 46, "William"]],
            [[536, 600, 560, 640, 0, "—"], [560, 600, 800, 640, 20, "Mary"]]]
    cleaned, n = strip_side_bands(lead, dims_b)
    assert n == 4 and [ws[0][5] for ws in cleaned] == \
        ["Corroll", "Corse", "Corse", "Costello", "Cornell", "—"], "crumbs out, a margin mark kept"
    trail = [[[89, 100, 379, 140, 7, "Harding"], [921, 100, 2071, 140, 28, "Broadway"],
              [2071, 100, 2201, 140, 0, "gj|3"]],
             [[93, 200, 382, 240, 39, "Harding"], [1217, 200, 2075, 240, 48, "Broadway"],
              [2075, 200, 2128, 240, 0, "»—"], [2128, 200, 2174, 240, 0, '"£']],
             [[96, 300, 366, 340, 33, "Harpell"], [1060, 300, 2076, 340, 61, "Congress"],
              [2076, 300, 2175, 340, 0, "P^"]],
             [[95, 400, 380, 440, 20, "Harned"], [1000, 400, 2073, 440, 30, "ave"],
              [2073, 400, 2190, 440, 0, "JEHS"]],
             [[97, 500, 380, 540, 20, "Harris"], [1000, 500, 2072, 540, 30, "Amity"],
              [2072, 500, 2170, 540, 0, "£•§"]]]
    cleaned, n = strip_side_bands(trail, dims_b)
    assert n == 6 and [ws[-1][5] for ws in cleaned] == \
        ["Broadway", "Broadway", "Congress", "ave", "Amity"], "every word in the band goes"
    dittos = [[[535, 100 * i, 565, 100 * i + 40, 0, "■■"], [565, 100 * i, 800, 100 * i + 40, 20,
                                                            "Jos"]] for i in range(8)]
    assert strip_side_bands(dittos, dims_b) == (dittos, 0), "a column of ditto marks is no band"
    assert strip_side_bands(lead[:3], dims_b)[1] == 0, "three crumbs do not make a band"
    # 1867BPL leaf 11: crumbs line up, but real surnames sit in the same zone -- text, not band
    names = [[[300, 1000 + 50 * i, 500, 1040 + 50 * i, 20, s], [530, 1000 + 50 * i, 800,
                                                               1040 + 50 * i, 20, "Calvin,"]]
             for i, s in enumerate(["Adams", "Adama", "Auld", "Austin", "Buck", "Burr", "Bush",
                                    "Byrd"])]
    assert strip_side_bands(lead[:4] + names, dims_b)[1] == 0, "a band holding names is text"
    # Trow 1912 p2 leaf 1249: crumbs glued 20 px into the text must not carry a ditto dash off
    glued = [[[340, 100 * i, 556, 100 * i + 40, 0, "■^S"], [556, 100 * i, 800, 100 * i + 40, 30,
                                                            "Smith"]] for i in range(4)]
    dash = [[[535, 900, 548, 940, 0, "—"], [548, 900, 800, 940, 30, "Karctn"]]]
    plain = [[[535, 1000 + 50 * i, 800, 1040 + 50 * i, 30, "Jones"],
              [800, 1000 + 50 * i, 900, 1040 + 50 * i, 30, "Wm"]] for i in range(6)]
    kept = strip_side_bands(glued + dash + plain, dims_b)[0]
    assert kept[4][0][5] == "—", "a ditto mark at the text margin is never a scrap"
    # Trow 1914 p2 leaf 91: dash dittos glued to names at the page edge are not a band
    trow = [[[8, 60 * i, 75, 60 * i + 30, 1, s], [75, 60 * i, 200, 60 * i + 30, 3, "carpntr"]]
            for i, s in enumerate(["—Geo", "—Cm", "—Ida", "—Wm", "—Jno", "—", "—Fred"])]
    assert strip_side_bands(trow, [2108, 3185])[1] == 0, "Trow's glued ditto dashes are kept"

    # --- fix_residence_markers: Boyd 1890's `li` for `h`, never a leading token
    assert fix_residence_markers("Cornell Mrs Sarah, widow, li 13 Elliott") == \
        ("Cornell Mrs Sarah, widow, h 13 Elliott", 1)
    assert fix_residence_markers("Harpell Thomas S, laundry, 3 1-2 Jaggar ave, li do")[0] \
        .endswith(", h do")
    assert fix_residence_markers("—Thos fitter ll 235 E 74th")[0] == "—Thos fitter h 235 E 74th"
    assert fix_residence_markers("li Jas H h232 W134th") == ("li Jas H h232 W134th", 0), \
        "a leading li is a ditto reading (Trow 1917)"
    assert fix_residence_markers("Wong Li laundry 12 Pell")[1] == 0
    assert fix_residence_markers("Bellini Tullio, li 12 Mott")[0] == "Bellini Tullio, h 12 Mott"
    # --- fix_digit_s: ABBYY-8's S for 8, only where a digit must stand
    assert fix_digit_s("Smith Wm lab h S3 Sth av") == ("Smith Wm lab h 83 8th av", 2)
    assert fix_digit_s("Jones Jno clk h 1S4, W 4th") == ("Jones Jno clk h 184, W 4th", 1)
    assert fix_digit_s("Sands S. lab h 12 S 3d") == ("Sands S. lab h 12 S 3d", 0), "S alone: South"
    assert fix_digit_s("Sloan h 5 Sd av")[1] == 0, "Sd is not 8d: d follows only 2 and 3"

    # --- split_merged_columns: a merged two-column page is cut at the right column's margin
    def word(x, y, t, w=None):
        return [x, y, x + (w or 18 * len(t)), y + 40, 90, t]

    def merged_line(k, left, right, junk=False):
        y = 100 + 60 * k
        ws, x = [], 100
        for t in left.split():
            ws.append(word(x, y, t)); x = ws[-1][2] + 15
        if junk:
            ws.append(word(1010, y, "|", 6))
        x = 1050
        for t in right.split():
            ws.append(word(x, y, t)); x = ws[-1][2] + 15
        return ws
    surnames = ["Fagans", "Falconer", "Fales", "Fall", "Fallon", "Falvey", "Fancher", "Fanjoy",
                "Farley", "Farmer", "Farnam", "Farrel"]
    page = [merged_line(k, f"Erb{k} Henry, tailor, 11 Grand", f"{s} John, 4 Main", junk=k == 3)
            for k, s in enumerate(surnames)]
    out, n = split_merged_columns(page, (2000, 3000))
    assert n == 12 and len(out) == 24, (n, len(out))
    assert [w[5] for w in out[12]] == ["Fagans", "John,", "4", "Main"], "right column after left"
    assert all(w[5] != "|" for ws in out for w in ws), "the column rule belongs to neither half"
    assert out[:12] == [ws[:5] for ws in page], "left halves keep their words and order"
    # a one-column book aligns its street names mid-page: same geometry, not one alphabet column
    streets = ["Henry", "Main", "Wall", "Adams", "Nassau", "Jay", "York", "Pearl", "Sands",
               "Court", "Hicks", "Navy"]
    page = [merged_line(k, f"Burl{k} John, stone cutter 89", f"{s} st") for k, s in
            enumerate(streets)]
    assert split_merged_columns(page, (2000, 3000)) == (page, 0), "streets are not a column"
    assert split_merged_columns(page[:5], (2000, 3000)) == (page[:5], 0), "too few lines to judge"

    # --- calibrate_indent: a sharp runover mode below 3.0 lowers the threshold; dittos veto it
    class FakeItem:
        def __init__(self, pages):
            self.pages = pages

        def page_lines(self, leaf):
            return self.pages[leaf], (2000, 3000)

    def leaf_lines(first="Abbott"):
        out, y = [], 100
        for k in range(12):                         # entry, then a runover indented 2.0 heights
            out.append(((100, y, 900, y + 20), f"{first}{k} John, grocer, 12"))
            out.append(((140, y + 22, 400, y + 42), "Pearl"))
            y += 44
        return out
    item = FakeItem({L: leaf_lines() for L in range(10)})
    cal = calibrate_indent(item, range(10))
    assert cal["calibrated"] and cal["mode"] == 2.0 and cal["indent_ratio"] < 2.0, cal
    joined, n = join_wraps(item.pages[0], 20, indent_ratio=cal["indent_ratio"])
    assert n == 12 and joined[0][1] == "Abbott0 John, grocer, 12 Pearl", (n, joined[0])
    assert join_wraps(item.pages[0], 20)[1] == 0, "the default 3.0 joins none of them"
    ditto = FakeItem({L: leaf_lines(first='" ') for L in range(10)})
    assert not calibrate_indent(ditto, range(10))["calibrated"], "a ditto volume keeps 3.0"
    # hysteresis: a mark share of 4.6% (11 of 240 lines) is under the 5% gate but inside the band
    edge = {L: leaf_lines() for L in range(10)}
    edge[0] = [((b, ('" ' + t) if k < 22 and k % 2 == 0 else t)) for k, (b, t) in enumerate(edge[0])]
    edge = FakeItem(edge)
    free = calibrate_indent(edge, range(10))
    assert free["calibrated"] and 0.04 < free["mark_share"] < 0.05, free
    kept = calibrate_indent(edge, range(10), prev={"calibrated": False, "indent_ratio": 3.0})
    assert not kept["calibrated"] and kept["held"] == ["mark share"], "declined before: stays declined"
    moved = calibrate_indent(edge, range(10), prev={"calibrated": True, "indent_ratio": 1.75,
                                                    "trough": free["trough"]})
    assert moved["calibrated"] and "held" not in moved, "calibrated before, under the gate: as before"
    far = calibrate_indent(item, range(10), prev={"calibrated": False, "indent_ratio": 3.0})
    assert far["calibrated"], "a share far from the gate (0%) is not held"

    # publisher tags, on the catalog's own spellings (master_directories.csv)
    for catalog, tag, why in (("Trow", "trow", ""), ("Hearnes", "hearne", "normalised"),
                              ("Doggett's", "doggett", "normalised"),
                              ("Hope & Henderson", "hopehenderson", "normalised"),
                              ("J. LAIN AND COMPANY", "lain", "normalised"),
                              ("Manhattan & Bronx Directory Co.", "mb", "normalised"),
                              ("Trow/Wilson", "trow", "trained partner"),
                              ("Spooner", "trow", "falling back"), ("", "trow", "no publisher")):
        got, said = tag_publisher(catalog)
        assert got == tag, (catalog, got)
        assert why in said, (catalog, said)
        assert bool(said) == bool(why), (catalog, said)

    _layout_checks()
    _banner_checks()
    print("self-test OK", file=sys.stderr)
    return 0


def _layout_checks():
    """The CLI's wrap threshold and layout warnings (release review fix 2), on a real page."""
    import contextlib
    import io
    import tempfile

    # Fort Wayne 1900 (fortwayneindiana1900rlpo) leaf 268, lines 25-37 and 60-70 as IA's hOCR
    # gives them. Polk indents its run-overs ~2.0 line heights, under the default 3.0.
    page = [((409, 433, 1866, 487), "Gaskins Thomas F, fireman Penn Co, b 188 W Creighton"),
            ((514, 503, 576, 528), "av."),
            ((404, 545, 1866, 597), "Gasper Charlotte, wid Peter), line cor Chestnut and Lum-"),
            ((514, 602, 632, 641), "ba'rd."),
            ((405, 657, 1676, 709), "Gassert Frederick J, eondr Penn Co, b 208 Smith."),
            ((404, 711, 1684, 766), "Gassert Nicholas, janitor Penn Co, h 316 Lafayette."),
            ((409, 767, 1868, 830), "GASTON ELLIS D? Traveling Agent Richmond Casket Co,"),
            ((516, 823, 1279, 876), "h 140 Columbia av, Tel 531 B."),
            ((406, 880, 1584, 931), "Gatchell Grant U, condr Penn Co, h 21 Euclid"),
            ((405, 935, 1219, 988), "Gates Abraham, h 326 Harrison."),
            ((406, 992, 1623, 1044), "Gates George, cigar mkr F J Gruber, h 86 Barr."),
            ((407, 1047, 1648, 1100), "Gates Horatio S, elk Penn Co, h 52 E Williams."),
            ((406, 1103, 1272, 1156), "Gates Maude M, b 29 E Williams."),
            ((408, 2457, 1871, 2512), "Geake Edward C, stone cutter Wm Geake, h 254 W Jeffer-"),
            ((518, 2539, 610, 2565), "son."),
            ((412, 2569, 1870, 2630), "Geake Marina J, teacher Washington school, b 254 W Jef-"),
            ((516, 2637, 675, 2676), "ferson."),
            ((412, 2686, 1215, 2740), "Geake Maud, b 254 W Jefferson."),
            ((410, 2742, 1253, 2795), "Geake Sarah, b 142 W Jefferson."),
            ((409, 2794, 1790, 2851), "Geake Thomas M, appr Wm Geake, b 142 W Jefferson."),
            ((410, 2851, 1616, 2905), "Geake Walter, stone cutter, b 254 W Jefferson."),
            ((412, 2903, 1870, 2962), "GEAKE WM. Steam Stone Works, 76-82 Pearl, Tel 94 M, h"),
            ((522, 2964, 1225, 3020), "142 W Jefferson, Tel 659 M."),
            ((410, 3019, 1574, 3073), "Geake Wm C, law student, b 142 W Jefferson.")]
    tails = ["av.", "ba'rd.", "h 140 Columbia av, Tel 531 B.", "son.", "ferson.",
             "142 W Jefferson, Tel 659 M."]

    class Volume:
        """Copies of the page, for a volume's worth of pairs. One word per line, so sweep's
        word-level steps (side bands, column splits) see the lines unchanged."""
        ident, prefix = "fortwayneindiana1900rlpo", None

        def __init__(self, lines, leaves=20):
            self.lines, self.index = lines, [[0, 1000, 0, 0]] * leaves

        def page_lines(self, leaf):
            return self.lines, (2046, 3456)

        def page_words(self, leaf):
            return [[[*b, 90, t]] for b, t in self.lines], (2046, 3456)

    seen = []
    cal = calibrate_indent(Volume(page), range(20), runovers=seen)
    assert cal["calibrated"], cal
    assert cal["mode"] == 2.0, cal
    assert cal["indent_ratio"] == 1.75, cal
    assert len(seen) == 120, len(seen)
    assert {low for _, _, _, low in seen} == set(tails), "only the run-overs"
    assert seen[0] == (2.0, 0, page[0][1], "av."), seen[0]
    assert seen[-1][1] == 19, "each pair keeps its leaf"
    assert layout_warnings(cal, seen, 1.75) == [], "at its own threshold every run-over joins"
    said = describe_wraps(cal)
    assert "more than 1.75 line heights" in said, said
    assert "read from this volume's indents" in said, said
    assert "360 line pairs; commonest shallow indent 2.0 (120 pairs); 0.0% of lines" in said, said
    assert "set by --indent-ratio" in describe_wraps(cal, 3.0)
    assert "more than 3.0 line heights" in describe_wraps(cal, 3.0)
    warned = layout_warnings(cal, seen, 3.0)
    assert len(warned) == 1, warned
    assert "120 lines (33.3% of line pairs)" in warned[0], warned
    assert "short of the threshold" in warned[0], warned
    assert "try --indent-ratio 1.75" in warned[0], warned
    assert f'leaf 0: "{page[0][1]}" / "av."' in warned[0], warned
    assert warned[0].count("\n        leaf ") == 3, "three lines to read"
    assert "try a lower --indent-ratio" in layout_warnings({**cal, "trough": None}, seen, 3.0)[0]
    assert "try a lower --indent-ratio" in layout_warnings({**cal, "trough": 3.0}, seen, 3.0)[0]
    assert layout_warnings(cal, seen[:99], 3.0) == [], "under LAYOUT_MIN lines"
    assert layout_warnings(cal, seen[:100], 3.0) != [], "LAYOUT_MIN lines"
    assert layout_warnings({**cal, "pairs": 4001}, seen, 3.0) == [], "under 3% of pairs"
    assert layout_warnings({**cal, "pairs": 4000}, seen, 3.0) != [], "3% of pairs"
    # the band's edges: 1.25 line heights in, and the threshold itself (joining needs more)
    for edge, ratio in ((1.25, 3.0), (3.0, 3.0)):
        moved = [(edge, *x[1:]) for x in seen]
        assert len(layout_warnings(cal, moved, ratio)) == 1, (edge, ratio)

    # The same lines re-laid in the two other styles -- real text and widths, moved boxes (no
    # New York volume prints either): entries indented 2.0 line heights with run-overs flush,
    # and everything flush.
    def relaid(entry_dx, tail_x):
        return [((tail_x, b[1], tail_x + b[2] - b[0], b[3]) if t in tails else
                 (b[0] + entry_dx, b[1], b[2] + entry_dx, b[3]), t) for b, t in page]
    # First-line indent: a flush run-over shorter than the indent (`av.`, `son.`) is not under
    # its entry at all, so only the three long ones count, and only the two longest reach far
    # enough under the next entry to be joined to it: 60 leaves give 180 and 120.
    seen = []
    first = calibrate_indent(Volume(relaid(106, 409), 60), range(60), runovers=seen)
    assert first["calibrated"], "the histogram alone reads the entries as run-overs"
    assert first["mode_pairs"] == 120, first
    assert len(seen) == 180, len(seen)
    warned = layout_warnings(first, seen, first["indent_ratio"])
    assert len(warned) == 1, warned
    assert "LEFT of the line above" in warned[0], warned
    assert "180 lines (" in warned[0], warned
    assert layout_warnings({**first, "pairs": 2251}, seen, first["indent_ratio"]) == [], "< 8%"
    assert layout_warnings({**first, "pairs": 2250}, seen, first["indent_ratio"]) != [], "8%"
    assert layout_warnings(first, seen[:99], first["indent_ratio"]) == [], "under LAYOUT_MIN"
    assert layout_warnings(first, seen[:100], first["indent_ratio"]) != [], "LAYOUT_MIN"
    moved = [(-1.25, *x[1:]) for x in seen]
    assert len(layout_warnings(first, moved, first["indent_ratio"])) == 1, "1.25 to the left"
    seen = []
    flush = calibrate_indent(Volume(relaid(0, 409)), range(20), runovers=seen)
    assert not flush["calibrated"], flush
    assert "kept because: no line pairs in the runover range" in describe_wraps(flush)
    warned = layout_warnings(flush, seen, flush["indent_ratio"])
    assert len(warned) == 1, warned
    assert "120 lines at the left margin" in warned[0], warned
    assert "against 0 indented" in warned[0], warned
    for edge in (0.5, -0.5):
        moved = [(edge, *x[1:]) for x in seen]
        assert len(layout_warnings(flush, moved, 3.0)) == 1, edge
    # indented from 1.25: 41 there (under LAYOUT_MIN, so no warning of their own) outweigh 120
    assert layout_warnings(flush, seen + [(1.25, 0, "", "x")] * 41, 3.0) == [], "120 < 3 x 41"
    assert len(layout_warnings(flush, seen + [(1.25, 0, "", "x")] * 40, 3.0)) == 1, "120 = 3 x 40"
    assert layout_warnings(flush, seen[:99], 3.0) == [], "under LAYOUT_MIN"
    assert layout_warnings(flush, seen[:100], 3.0) != [], "LAYOUT_MIN"

    # The CLI: calibrated and column-split by default, each with a flag to turn it off
    g, calls = globals(), []
    real = g["Item"], g["calibrate_indent"], g["sweep"]

    def calibrate(*a, **k):
        calls.append(("calibrate", k["split_columns"]))
        return real[1](*a, **k)

    def swept(*a, **k):
        calls.append(("sweep", k["split_columns"], k["indent_ratio"]))
        return real[2](*a, **k)
    g["Item"] = lambda ident, cache, prefix=None: Volume(page)
    g["calibrate_indent"], g["sweep"] = calibrate, swept
    try:
        with tempfile.TemporaryDirectory() as tmp:
            def run(*flags):
                calls.clear()
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    assert main(["--ident", "fortwayneindiana1900rlpo", "--publisher", "polk",
                                 "--year", "1900", "--leaves", "0-19", "--range-only",
                                 "--out", f"{tmp}/out.jsonl", *flags]) == 0
                lines = [json.loads(x)["raw_line"] for x in open(f"{tmp}/out.jsonl")]
                return lines, err.getvalue()
            lines, err = run()
            assert calls == [("calibrate", True), ("sweep", True, 1.75)], calls
            assert f"{page[6][1]} {tails[2]}" in lines, lines[:8]
            assert tails[2] not in lines, "joined, not left on its own line"
            assert "read from this volume's indents" in err, err
            assert "wrap threshold 1.75 line heights, no layout warning" in err, err
            lines, err = run("--indent-ratio", "3.0", "--no-split-columns")
            assert calls == [("calibrate", False), ("sweep", False, 3.0)], calls
            assert tails[2] in lines, "3.0 leaves the run-over on its own line"
            assert "set by --indent-ratio" in err, err
            assert err.count("⚠ 120 lines (33.3% of line pairs)") == 2, "before and after"
            lines, err = run("--no-join")
            assert calls == [("sweep", True, INDENT_RATIO)], calls
            assert "wrap joins" not in err, err
            assert "wrap threshold" not in err, err
    finally:
        g["Item"], g["calibrate_indent"], g["sweep"] = real


def _banner_checks():
    """`banner` on a one-column ragged-right page (release review fix 3), on real pages."""
    import contextlib
    import io
    import tempfile

    # Durham NC 1907 (durhamncdirector1907hill), every raw hOCR line of leaves 36 and 274 as
    # page_raw gives them: each a listing between ads, one column, ragged right, so a long entry
    # runs far past the body lines.
    leaf36 = [
        ((208, 44, 772, 136), 'J. S. HALL CO.'),
        ((208, 190, 494, 228), '228 West Main St'),
        ((619, 191, 773, 227), 'Phone 127'),
        ((882, 46, 1498, 122), 'FUNERAL DIRECTORS'),
        ((883, 139, 1498, 182), 'AND LIVERYMEN'),
        ((995, 205, 1383, 237), 'DURHAM, N. C.'),
        ((283, 267, 558, 296), 'ABERXATHY'),
        ((893, 267, 963, 304), '(34)'),
        ((1393, 267, 1574, 297), 'ADCOCK'),
        ((285, 368, 1207, 406), 'Abernathy Victoria wid William, h East Durham'),
        ((286, 415, 1253, 454), 'Academy of Music, City Hall, J W Burroughs mngr'),
        ((287, 463, 905, 500), '•Adams Allen, lab h 510 s Queen'),
        ((286, 509, 1576, 549), 'ADAMS CLAUDE A, physician lOBi/o e Main— phone 33 h 405 Lib-'),
        ((422, 556, 653, 594), 'erty— phone 320'),
        ((286, 603, 1158, 640), 'Adams Daisy Miss, h Angier av, East Durham'),
        ((286, 651, 1352, 688), 'Adams Erastus,, grocer 103 s Young av h 108 s Young av'),
        ((286, 697, 1020, 735), 'Adams Erwin H, appr h 211 Elizabeth'),
        ((288, 744, 1020, 781), '*Adams Prank, lab h 1240 e Pettigrew'),
        ((288, 791, 1576, 829), 'Adams Gaston T Rev, pastor Trinity ;\\I E Church South h 219 n'),
        ((348, 838, 480, 868), 'Church'),
        ((287, 884, 945, 922), '*Adams Henry, lab h 806 Whitted'),
        ((287, 931, 1253, 968), 'Adams Hiram R, tinner 314 w Main h 211 Elizabeth'),
        ((285, 979, 1145, 1016), 'Adams J Franklin, h Angier av, East Durham'),
        ((286, 1026, 1054, 1063), 'Adams James A, farmer h 504 Angier av'),
        ((287, 1072, 980, 1109), '*Adams Jefferson, lab h 113 Ferrell'),
        ((287, 1119, 946, 1157), '•Adams Joseph, lab h 514 Ramsey'),
        ((287, 1167, 1576, 1205), 'Adams Joseph A, driver National Steam Laundry h 718 Annette'),
        ((349, 1223, 390, 1244), 'av'),
        ((287, 1261, 1535, 1297), 'Adams Ii A, stengr The Erwin Cotton Mills Co h West Durham'),
        ((286, 1308, 921, 1342), '•Adams Louis, lab h 806 Whitted'),
        ((288, 1355, 945, 1391), 'Adams Lydia Miss, h 219 n Church'),
        ((287, 1402, 1105, 1439), '•Adams Nathaniel, lab h 1206 Morehead av'),
        ((285, 1448, 946, 1481), 'Adams Ollie Miss, bds 108 Walker'),
        ((286, 1495, 1021, 1533), 'Adams Orville E, lab h 718 Annette av'),
        ((286, 1543, 1426, 1581), 'Adams Oscar F, v-pres Durham Paper Box Co h 415 Liberty'),
        ((285, 1590, 1021, 1627), 'Adams Pansy B Miss, h 718 Annette av'),
        ((285, 1636, 905, 1674), 'Adams Ruth Miss, h 415 Liberty'),
        ((286, 1684, 1095, 1720), '•Adams Sandy, driver h 1206 Morehead av'),
        ((286, 1731, 1128, 1768), '•Adams Thomas, driver h 1206 Morehead av'),
        ((285, 1778, 1278, 1816), 'Adams Thomas, shoemkr 2051/2 e Main h 414 Liberty'),
        ((286, 1825, 1019, 1858), 'Adams William, mchst bds 1201 e Main'),
        ((286, 1872, 1128, 1909), '•Adams William H, dyer h 1240 e Pettigrew'),
        ((284, 1919, 1028, 1958), 'Adeock Charles J, carp h 616 Shepherd'),
        ((285, 1965, 945, 1999), 'Adeock Clara Miss, h 124 Railroad'),
        ((284, 2012, 1019, 2050), 'Adeock Emily Miss, bds 908 n Roxboro'),
        ((284, 2059, 1207, 2091), 'Adeock Garland E, sub carrier P 0 h 1109 e Main'),
        ((284, 2107, 1102, 2140), 'Adeock James, barber bds 116 Peachtree al'),
        ((284, 2153, 1103, 2190), 'Adeock Lillie Miss, h 127 Morning Glory av'),
        ((285, 2201, 944, 2232), 'Adeock Lizzie Mrs, h East Durham'),
        ((284, 2247, 1053, 2284), 'Adeock Mary wid Orrin, h 124 Railroad'),
        ((285, 2294, 1169, 2331), 'Adeock Nettie B Miss, h 127 Morning Glory av'),
        ((100, 2374, 850, 2452), 'MERCHANTS BANK'),
        ((99, 2479, 850, 2510), 'C. C. THOMAS, Pres. P. S. HUTCHINS, Cashier'),
        ((268, 2529, 682, 2556), 'J. A. WARREN. Asst. Cashier'),
        ((984, 2373, 1546, 2414), 'Ample Capital and Resources to'),
        ((942, 2423, 1546, 2463), 'meet your requirements. A reasonable'),
        ((941, 2472, 1545, 2514), 'rate will be paid you on time deposits.'),
        ((941, 2521, 1162, 2562), 'Inquire of us.'),
    ]
    leaf274 = [
        ((156, 92, 1444, 174), 'R. BLACKNALL & SON'),
        ((177, 187, 1400, 249), 'Northeast Corner Main Drtl^^lStS 801 Chapel Bill'),
        ((216, 238, 1324, 276), 'and Corcoran Sts. BS Street'),
        ((102, 2308, 216, 2402), 'IZ'),
        ((274, 312, 1570, 353), 'THOMAS (268) THOMPSON'),
        ((279, 417, 991, 455), 'Thomas George W, carp h 618 e Main'),
        ((279, 464, 975, 502), 'Thomas Hattie Miss, bds Sans Souci'),
        ((280, 509, 1398, 549), "♦'Thomas Henry, janitor The Fidelity Bank h 305 Mobile av"),
        ((278, 558, 824, 595), 'Thomas Henry A, h 601 Eva'),
        ((277, 605, 823, 642), '*Thomas Ida, h 512 Ramsey'),
        ((278, 652, 890, 691), 'Thomas Ira, painter h 315 Pearl'),
        ((278, 699, 902, 737), 'Thomas Jesse, weaver h 601 Eva'),
        ((279, 746, 1093, 783), 'Thomas John, mill hand h 120 Peachtree al'),
        ((278, 792, 1066, 831), 'Thomas John C, mill hand h 327 Franklin'),
        ((276, 840, 989, 878), 'Thomas John L, carp h West Durham'),
        ((278, 887, 900, 925), 'Thomas Maggie Miss, h 601 Eva'),
        ((277, 933, 991, 971), 'Thomas Mamie Miss, h West Durham'),
        ((276, 981, 1047, 1019), 'Thomas Mary E wid John, h 1020 Glenn'),
        ((275, 1028, 887, 1065), 'Thomas Maude Mrs, h 443 Wall'),
        ((280, 1075, 976, 1112), 'Thomas IMinnie M Miss, h 606 e Main'),
        ((279, 1121, 977, 1160), 'Thomas Nannie Miss, bds 214 Morris'),
        ((280, 1168, 903, 1207), 'Thomas Nannie Miss, h 601 Eva'),
        ((281, 1213, 1532, 1253), 'Thomas Octavia D wid Dr R W, propr Sans Souci h 314 e Main'),
        ((278, 1262, 1422, 1301), 'Thomas Pharmacy Co, 102 e Main, Benjamin H Thomas pres'),
        ((276, 1309, 1173, 1349), 'Thomas Repsie Miss, h Driver av. East Durham'),
        ((276, 1356, 979, 1396), 'Thomas Robert D, inspr h 606 e Main'),
        ((276, 1404, 949, 1441), 'Thomas Rosa Miss, h West Durham'),
        ((279, 1451, 992, 1487), 'Thomas Rose Miss, h 120 Peachtree al'),
        ((280, 1498, 977, 1535), 'Thomas Sallie Miss, h West Durham'),
        ((281, 1544, 1201, 1583), 'Thomas Samuel, carp h Driver av, East Durham'),
        ((277, 1591, 904, 1630), '•Thomas Samuel, lab h 1004 Pine'),
        ((282, 1637, 1276, 1678), '*Thomas Squire, driver h Morehead av beyond limits'),
        ((280, 1686, 977, 1725), 'Thomas Stephen H, lab h 1020 Glenn'),
        ((279, 1730, 1572, 1770), 'Thomas, White Co (Ine), wholesale grocers 328-330 e Peabody,'),
        ((343, 1779, 1133, 1818), 'Charles C Thomas pres, C L Howard treas'),
        ((280, 1825, 1347, 1864), 'Thomas William H, elk Sorrell, Stone & Co h 618 e Main'),
        ((280, 1873, 1240, 1912), 'Thomas Zachariah R, sawyer h Hart, East Durham'),
        ((280, 1918, 1574, 1960),
         'Thomason Edgar, auditor Durham and Southern Ry Co h 806 Viekers'),
        ((340, 1980, 382, 2000), 'av'),
        ((280, 2014, 1057, 2051), 'Thomason Paul, student h 806 Viekers av'),
        ((281, 2060, 1126, 2096), 'Thomasson William A, lab h 108 n Blacknall'),
        ((278, 2108, 941, 2149), 'Thompson Addie Miss, h 107 s Elm'),
        ((281, 2155, 1102, 2196), 'Thompson Albert W, carp h 313 s Alston av'),
        ((282, 2202, 1018, 2243), '♦Thompson Allen, lab h 311 Fowler av'),
        ((281, 2249, 1018, 2290), '•Thompson Alvis, lab 401 Piedmont av'),
        ((281, 2294, 1241, 2337), '•Thompson Americus, drayman h 410 Piedmont av'),
        ((128, 2426, 1546, 2548), 'W. L WALL Wood & Coal'),
        ((216, 2547, 1547, 2627), "S17 E. Pettigrew St. Phone Sl'i SHuigleS & Ldths"),
    ]
    # 1906BPL leaf 443: five lines from each of its two columns
    bpl443 = [
        ((402, 1806, 995, 1827), 'Hamilton Wm architect 608 Fulton h Hemp-'),
        ((434, 1851, 889, 1871), '“ Wm electrician h 333 Milford'),
        ((434, 1875, 913, 1893), "*' Wm fireman h 134 Carlton av"),
        ((433, 1897, 948, 1916), '44 Wm florist Franklin av c Fulton'),
        ((433, 1920, 913, 1939), '44 Wm hatter h 743 DeKalb av'),
        ((1055, 970, 1490, 992), '44 H’y conductor h 43 S 10th'),
        ((1055, 994, 1618, 1016), '44 H’y Democratic Club 82 T’pkins av'),
        ((1055, 1017, 1470, 1037), '44 John shoemkr h 367 17th'),
        ((1055, 1040, 1522, 1062), '44 John jr mechanic h 367 17th'),
        ((1055, 1064, 1457, 1086), '44 John A insp h 1250 46th'),
    ]

    def text(page, start):
        return next(t for _, t in page if t.startswith(start))

    def rows(page):
        return [(b, t, b[3] - b[1]) for b, t in page]

    # --- BANNER_ENTRY: an entry's shape, with a number or a residence word, marked or not
    for line in (text(leaf36, "Adams Ii A"),                                # `h`, no number
                 text(leaf274, "Thomas Hattie"),                            # `bds`
                 "Beamer Henry, hostler F H Myers, r same.",                # Fort Wayne 1900 leaf 110
                 "Adelman Israel M, stenogr N Y, C & St L R R, b Aldine",   # leaf 78
                 "BERGHOFF HERMAN J, Pres Berghoff Brewing Co, res",        # leaf 119
                 text(leaf36, "ADAMS CLAUDE A"),
                 text(leaf274, "♦'Thomas Henry"),                           # Durham's markers
                 text(leaf274, "*Thomas Ida"),
                 text(leaf36, "•Adams Louis"),
                 '" Jas S (Abrams & Co) h New London Conn',                 # Trow 1915, a tile
                 "‘Narney Hugh, dealer in old iron 202 Prospect",           # Brooklyn 1840s M'
                 "’ Mullen James, cartman, h. Stewart, n. York"):           # Brooklyn micro34
        assert BANNER_ENTRY.match(line), line
    for line in (text(leaf274, "THOMAS (268)"),                             # a running head
                 text(leaf274, "and Corcoran"),                             # an ad's second line
                 # leaf 257's lumber ad: `bei.` is no residence word (the closing \b)
                 "Hardwoods (s„ bei. p^e, m^i m) Richmond, va.",
                 # Boston 1803 leaf 33: a speck before the name, so no entry's shape (the speck
                 # also pulled the line's left edge out, and join_wraps hung the next entry on it)
                 "| Brooks Peter C. infurance office, State ftreet ; houfe Atkinfon itreet. "
                 "Brooks John, tailor, no. 8, Cornhill."):
        assert not BANNER_ENTRY.match(line), line
    # its known miss: leaf 274's top ad reads like an entry, number and all (kept below)
    assert BANNER_ENTRY.match(text(leaf274, "Northeast Corner"))

    # --- too_wide and geom_reject's tile test, at their edges: leaf 36's `Adams Gaston T Rev`,
    # joined to its run-over, is 1,288 px wide and `Adams Joseph A` 1,289
    gaston, joseph = (288, 791, 1576, 868), (287, 1167, 1576, 1244)
    assert not too_wide(gaston, 920.0), "1,288 is 1.4 x 920: not wider"
    assert too_wide(joseph, 920.0)
    said = text(leaf36, "Adams Gaston")
    assert geom_reject(gaston, 38, 37.0, 744, 1288, said) is None, "fits a 1,288 px column"
    assert geom_reject(gaston, 38, 37.0, 744, 1287, said) == "banner"

    # --- one_column: how wide an entry may run on a page whose text block is one column
    p274 = rows(leaf274)
    body = page_geometry(p274)[1]
    assert body == 774.0, body
    # the block: p95 of right edges (1,547) less p5 of left (156), give or take 3%
    assert round(one_column(p274, body), 2) == 1432.73, one_column(p274, body)
    assert one_column(p274[5:13], body) is not None, "8 lines are enough to judge"
    assert one_column(p274[5:12], body) is None, "7 are not"
    edge = 1391 / 2.2                  # a body that puts the block at exactly BLOCK_ONE_COLUMN
    assert one_column(p274, edge) == 2 * edge, "still one column, capped at RESCUE_MAX bodies"
    assert one_column(p274, edge - 0.01) is None, "past BLOCK_ONE_COLUMN: columns"
    two = rows(bpl443)
    assert page_geometry(two)[1] == 473.0
    assert one_column(two, 473.0) is None, "these ten lines span 2.37 bodies (the page, 3.06)"

    # --- sweep: the pages as the CLI reads them, columns split (so one_column is on), joined at
    # Durham's own calibrated 1.25
    class Durham:
        ident, prefix = "durhamncdirector1907hill", None

        def __init__(self, n):
            self.pages = {k: (leaf274, (1629, 2635)) if k % 2 else (leaf36, (1629, 2620))
                          for k in range(n)}
            self.index = [[0, 1000, 0, 0]] * n

        def page_lines(self, leaf):
            return self.pages[leaf]

        def page_words(self, leaf):           # one word per line: no word-level step moves it
            lines, dims = self.pages[leaf]
            return [[[*b, 90, t]] for b, t in lines], dims

    def run(n, use_geometry=True, **kw):
        out, dropped = io.StringIO(), io.StringIO()
        stats, reasons, *_ = sweep(Durham(n), "hill", "1907", range(n), use_geometry, None, True,
                                   dropped, out, normalize_dittos=False, band=False,
                                   indent_ratio=1.25, **{"split_columns": True, **kw})
        kept = [json.loads(x)["raw_line"] for x in out.getvalue().splitlines()]
        return stats, reasons, kept, dropped.getvalue().splitlines()

    stats, reasons, kept, dropped = run(2)
    assert stats["past_text"] == 89, stats     # 106 lines, 7 joined to the one above, 10 cut by text
    assert reasons == {"allcaps": 7, "short": 3, "bigtype": 2, "banner": 1}, reasons
    assert stats["banner_rescued"] == 12, stats
    assert not stats["banner_rescue_off"], stats
    assert stats["kept"] == len(kept) == 86, (stats, len(kept))
    for start in ("ADAMS CLAUDE A", "Adams Erastus", "Adams Gaston", "Adams Joseph A",
                  "Adams Oscar F", "♦'Thomas Henry", "Thomas Octavia", "Thomas Pharmacy",
                  "Thomas, White", "Thomason Edgar"):
        assert any(k.startswith(start) for k in kept), start
    assert text(leaf36, "Adams Ii A") in kept
    assert "1\tbanner\t(216, 238, 1324, 276)\tand Corcoran Sts. BS Street" in dropped, dropped
    # the known false rescue: the ad above leaf 274's listing, as wide as an entry and shaped
    # like one (a number), on a page whose block is one column
    assert text(leaf274, "Northeast Corner") in kept
    # with --no-split-columns nothing is judged one column, and all thirteen are cut
    off, why_off, kept_off, _ = run(2, split_columns=False)
    assert why_off["banner"] == 13, why_off
    assert off["banner_rescued"] == 0, off
    assert len(kept_off) == 86 - 12, len(kept_off)
    assert text(leaf36, "Adams Ii A") not in kept_off
    # without the geometry filter nothing is cut for its width, so nothing is rescued
    raw_only = run(2, use_geometry=False)
    assert "banner" not in raw_only[1], raw_only[1]
    assert raw_only[0]["banner_rescued"] == 0, raw_only[0]
    # a re-OCR tile, where a leaf has one, is the measure instead: as if leaf 274 had one 1,250
    # px wide, its three entries wider than that are cut, and only leaf 36's six count
    tiled = run(2, col_widths={1: 1250})
    assert tiled[1]["banner"] == 4, tiled[1]
    assert tiled[0]["banner_rescued"] == 6, tiled[0]
    assert text(leaf274, "Thomas Pharmacy") in tiled[2]
    assert not any(k.startswith("Thomas Octavia") for k in tiled[2])

    # --- the gate: no rescue in a volume whose OCR runs lines across a gutter. One leaf cut in
    # 50 is MERGED_SPLIT_SHARE: as if split_merged_columns had cut 11 lines on leaf 0, as it does
    # on micro13's leaf 75. It counts leaves, not lines: 11 lines on 1 leaf in 51 leave it on
    g, real_split = globals(), split_merged_columns

    def gated(n):
        calls = []

        def cut_first(words, dims):
            calls.append(dims)
            return words, 11 if len(calls) == 1 else 0
        g["split_merged_columns"] = cut_first
        try:
            return run(n)
        finally:
            g["split_merged_columns"] = real_split
    s50, r50, k50, d50 = gated(50)
    assert s50["split_leaves"] == 1, s50
    assert s50["splits"] == 11, s50
    assert s50["banner_rescue_off"], s50
    assert s50["banner_rescued"] == 0, s50
    same = run(50, split_columns=False)
    assert k50 == same[2], "it keeps what --no-split-columns keeps"
    assert r50 == same[1], (r50, same[1])
    assert sorted(d50) == sorted(same[3]), "and lists the same cuts"
    assert s50["kept"] == same[0]["kept"], (s50, same[0])
    s51 = gated(51)[0]
    assert not s51["banner_rescue_off"], "1 leaf in 51 is under the share"
    assert s51["banner_rescued"] == 26 * 6 + 25 * 6, s51

    # --- what the run says
    assert banner_report(stats, reasons) == [
        "  12 lines wider than the page's body kept: they read like entries and fit a one-column "
        "page"], banner_report(stats, reasons)
    said = banner_report(off, why_off)
    assert len(said) == 1, said
    assert "⚠ 13 lines (14.6% of those past the text filter) were cut as `banner`" in said[0], said
    said = banner_report(s50, r50)
    assert len(said) == 2, said
    assert said[0].startswith("  `banner` kept no wide lines: the OCR ran lines across a gutter "
                              "on 1 of 50 leaves"), said
    assert "⚠ 325 lines (14.6%" in said[1], said
    assert len(banner_report(dict(stats, past_text=20), reasons)) == 2, "1 cut in 20 is 5%: warns"
    assert len(banner_report(dict(stats, past_text=21), reasons)) == 1, "1 in 21 is under"

    # --- the CLI prints it, and --no-split-columns turns the rescue off
    real_item = g["Item"]
    g["Item"] = lambda ident, cache, prefix=None: Durham(2)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            def cli(*flags):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    assert main(["--ident", "durhamncdirector1907hill", "--publisher", "hill",
                                 "--year", "1907", "--leaves", "0-1", "--range-only",
                                 "--indent-ratio", "1.25", "--out", f"{tmp}/out.jsonl",
                                 *flags]) == 0
                return err.getvalue()
            err = cli()
            assert "12 lines wider than the page's body kept" in err, err
            assert "were cut as `banner`" not in err, err
            err = cli("--no-split-columns")
            assert "lines wider than the page's body kept" not in err, err
            assert "⚠ 13 lines (14.6% of those past the text filter)" in err, err
    finally:
        g["Item"] = real_item


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ident", help="Internet Archive identifier, e.g. 1906BPL")
    ap.add_argument("--out", default=None, help="output JSONL (default data/<ident>_lines.jsonl)")
    ap.add_argument("--cache", default=str(REPO / "data" / "ia_cache"),
                    help="where derivatives are cached (data/ is git-ignored)")
    ap.add_argument("--publisher", default=None, help="override; else looked up in the master CSV")
    ap.add_argument("--year", default=None, help="override; else looked up in the master CSV")
    ap.add_argument("--leaves", default=None,
                    help="leaf range 'A-B' or a comma list; default every content leaf")
    ap.add_argument("--min-chars", type=int, default=MIN_CHARS_LEAF,
                    help="skip leaves whose pageindex census is below this (blank versos, plates)")
    ap.add_argument("--no-geometry", action="store_true",
                    help="text filter only (76%% keep on 1906BPL); default adds bigtype+banner "
                         "for 73.1%%")
    ap.add_argument("--no-join", action="store_true",
                    help="do NOT join wrapped entries. The gold convention joins them and the "
                         "model was trained that way, so this is for diagnosis only.")
    ap.add_argument("--indent-ratio", type=float, default=None, metavar="R",
                    help="join a line to the one above when it is indented more than R median "
                         "line heights. Default: read from the swept leaves' own indents "
                         "(calibrate_indent), as the New York run did, or %.1f when they show no "
                         "clean run-over indent; the run prints which. Set it to pin a value."
                         % INDENT_RATIO)
    ap.add_argument("--no-split-columns", action="store_true",
                    help="do NOT cut lines the OCR read across two columns. Default is to cut "
                         "them where the right halves read as one alphabetical column "
                         "(split_merged_columns), as the New York run did. Also turns off "
                         "keeping wide entry-shaped lines on one-column pages (one_column), "
                         "which relies on these cuts to know a volume whose OCR merges columns.")
    ap.add_argument("--drop-off-margin", nargs="?", const=40, type=int, default=None,
                    metavar="TOL",
                    help="ALSO drop lines that do not start at a common left margin (~3 extra "
                         "points of cut). OFF by default because it also cuts outdented "
                         "column-leading entries -- see margin_reject(). Optional px tolerance, "
                         "default 40.")
    ap.add_argument("--deep-indent-gate", action="store_true",
                    help="stop join_wraps merging the NEXT ENTRY into the one above it when a "
                         "ditto mark was dropped by the OCR. On 1906BPL this blocks 779 joins and "
                         "converts ~310 fabricated composite people into ~620 correct records; a "
                         "uniform sample of 30 blocked joins found ZERO real wraps. OPT-IN because "
                         "the %.1f threshold is calibrated on that volume and does NOT transfer -- "
                         "on 1856BPL it destroys real wraps, because Smith breaks addresses at word "
                         "boundaries with no hyphen to protect them. Read join_wraps before turning "
                         "this on for a volume it has not been checked against, and check it with "
                         "--no-join as the comparison." % DEEP_INDENT)
    ap.add_argument("--no-ditto-normalize", action="store_true",
                    help="do NOT rewrite a leading ditto mark to '\"'. Default is to rewrite it: "
                         "measured p=0.0010 that the OCR'd form makes the model swallow the "
                         "occupation into the name (results/ab_ditto44_1906BPL_2b100k*). Digit "
                         "forms must clear a >5%% leading-token frequency gate, so a real house "
                         "number is never touched. Originals go to context.raw_line_original.")
    ap.add_argument("--ditto-marks", default=None,
                    help="comma-separated marks a HUMAN confirmed from a previous run's "
                         "--ditto-review queue. Bypasses the share floor for those tokens only; "
                         "the name-follower ratio still applies, so a heading mark cannot be "
                         "promoted by hand. Record the volume it was decided for.")
    ap.add_argument("--no-band", action="store_true",
                    help="do NOT write context.band. Default is to write it: advertising in a "
                         "dense directory is a STRIP across the head and foot of ordinary listing "
                         "pages, and the listing body is bounded by the volume's own ditto-lead "
                         "extent padded by %.3f. Measured on 239 hand-labelled leaves: zero ad "
                         "lines admitted, 0.2%%%% of listing lines lost "
                         "(docs/PAGE_TYPE_CLASSIFIER.md). It MARKS, never drops -- cutting here "
                         "would strand dittos exactly as alpha_run_filter --apply does. A leaf "
                         "with too few ditto lines gets band=null rather than a guess."
                         % BAND_PAD)
    ap.add_argument("--ditto-review", default=None,
                    help="write the mark-shaped tokens that were NOT rewritten, with counts, "
                         "share, name-follower ratio and a sample line each. The queue for "
                         "refining coverage later without guessing at glyphs.")
    ap.add_argument("--dump-dropped", default=None,
                    help="write every rejected line with its reason. READ THIS before trusting a run.")
    ap.add_argument("--range-only", action="store_true",
                    help="Range-request each page instead of pulling the whole hOCR first. "
                         "Fine for a handful of leaves; ~10 s/leaf, so hours for a volume.")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)

    if args.self_test:
        return _self_test()
    if not args.ident:
        ap.error("--ident is required (or use --self-test)")

    out_path = Path(args.out) if args.out else REPO / "data" / f"{args.ident}_lines.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    item = Item(args.ident, Path(args.cache))

    pub, yr = lookup_master(args.ident)
    catalog_publisher = args.publisher if args.publisher is not None else pub
    year = args.year if args.year is not None else yr

    # The catalog records who actually published the volume; the tag has to be one of the 17
    # tokens the model was trained on. They are usually but not always the same string.
    publisher, why = tag_publisher(catalog_publisher)
    if why:
        print(f"  ! {args.ident}: tagging [publisher={publisher}] -- {why}.", file=sys.stderr)
    if not catalog_publisher or not year:
        missing = ", ".join(k for k, v in (("publisher", catalog_publisher), ("year", year)) if not v)
        print(f"  ! {args.ident}: no {missing} in master_directories.csv "
              f"(publisher={catalog_publisher or 'BLANK'}, year={year or 'BLANK'}). "
              f"The model was trained with a [publisher=X; year=Y] tag, so pass --publisher/--year "
              f"if you know them -- a wrong tag is a silent quality loss, not an error. The 'trow' "
              f"default matches harvest_occupations.py, but on an 1830s Brooklyn volume it is "
              f"simply the wrong publisher. `python3 data_prep/backfill_publisher.py` fills many "
              f"blanks from the catalog's own title/notes.", file=sys.stderr)

    idx = item.index
    if args.leaves:
        if "-" in args.leaves and "," not in args.leaves:
            a, b = args.leaves.split("-")
            leaves = list(range(int(a), int(b) + 1))
        else:
            leaves = [int(x) for x in args.leaves.split(",")]
    else:
        leaves = [i for i, e in enumerate(idx) if e[1] - e[0] > args.min_chars]
    print(f"{args.ident}: {len(idx)} leaves, {len(leaves)} with text "
          f"(>{args.min_chars} chars) | publisher={publisher} year={year or '?'}",
          file=sys.stderr)

    if not args.range_only:
        size = item.remote_hocr_size()
        cached = Path(args.cache) / f"{args.ident}_hocr.html"
        if not cached.exists():
            print(f"  fetching {args.ident}_hocr.html ({size / 1e6:.0f} MB) once, "
                  f"then seeking locally -- Range-per-page would be ~{len(leaves) * 10 / 3600:.1f} h",
                  file=sys.stderr)
        item.prefetch_hocr()

    # The New York run's assembly (survey_harvest.derive): the wrap threshold read off the
    # volume's own indents, and lines read across the gutter cut, before the sweep.
    split = not args.no_split_columns
    ratio, layout = INDENT_RATIO, []
    if not args.no_join:
        runovers = []
        cal = calibrate_indent(item, leaves, split_columns=split, runovers=runovers)
        ratio = args.indent_ratio if args.indent_ratio is not None else cal["indent_ratio"]
        print(describe_wraps(cal, args.indent_ratio), file=sys.stderr)
        layout = layout_warnings(cal, runovers, ratio)
        for w in layout:
            print(w, file=sys.stderr)

    dropped_fh = open(args.dump_dropped, "w", encoding="utf-8") if args.dump_dropped else None
    with open(out_path, "w", encoding="utf-8") as out_fh:
        stats, reasons, ad_scores, ditto_report, band_report = sweep(
            item, publisher, year, leaves, not args.no_geometry, args.drop_off_margin,
            not args.no_join, dropped_fh, out_fh, not args.no_ditto_normalize,
            confirmed_marks=tuple(args.ditto_marks.split(",")) if args.ditto_marks else (),
            band=not args.no_band, deep_indent=args.deep_indent_gate, indent_ratio=ratio,
            split_columns=split)
    if dropped_fh:
        dropped_fh.close()

    entries = stats["raw"] - stats["joins"]                # lines after wrapped ones are merged
    pct = 100 * stats["kept"] / entries if entries else 0
    print(f"\n{stats['leaves']} leaves | {stats['raw']:,} hOCR lines "
          f"- {stats['joins']:,} wrap-joins = {entries:,} candidate entries "
          f"-> {stats['kept']:,} kept ({pct:.1f}% of candidates)", file=sys.stderr)
    for why, n in sorted(reasons.items(), key=lambda kv: -kv[1]):
        print(f"    dropped {n:>7,}  {why}", file=sys.stderr)
    for line in banner_report(stats, reasons):
        print(line, file=sys.stderr)
    if stats["splits"]:
        print(f"  {stats['splits']:,} lines read across the gutter were cut in two, on "
              f"{stats['split_leaves']:,} leaves (--no-split-columns turns this off)",
              file=sys.stderr)
    if not args.no_join:
        print(f"  wrap threshold {ratio} line heights" + ("" if layout else
              ", no layout warning"), file=sys.stderr)
        for w in layout:                             # again: the sweep's progress buried them
            print(w, file=sys.stderr)
    if band_report is not None:
        b = band_report
        placed = b["head"] + b["body"] + b["foot"]
        if placed:
            strips = b["head"] + b["foot"]
            print(f"  band: {b['leaves_banded']:,} leaves bounded | body {b['body']:,} · "
                  f"head {b['head']:,} · foot {b['foot']:,} "
                  f"({strips/max(placed,1):.1%} of placed lines are strip), "
                  f"{b['unbanded']:,} lines unbanded", file=sys.stderr)
            print(f"    MARKED, not dropped — context.band. Strip lines are the fabrication "
                  f"risk; unbanded lines are the review queue.", file=sys.stderr)
        else:
            print("  band: no leaf had enough ditto lines to bound — context.band not written. "
                  "This volume is outside the rule (thin/no-ditto tier).", file=sys.stderr)
    if ditto_report is not None:
        if ditto_report["marks"]:
            adm = ", ".join(f"{w!r} {ditto_report['stats'][w][1]:.1%}/{ditto_report['stats'][w][2]:.0%}"
                            for w in ditto_report["marks"])
            print(f"  ditto-lead normalized -> '\"' on {ditto_report['applied']:,} lines "
                  f"({ditto_report['applied']/max(stats['kept'],1):.1%}), of which "
                  f"{ditto_report['despecked']:,} needed a leading speck stripped first",
                  file=sys.stderr)
            print(f"    admitted (share/name-follower): {adm}", file=sys.stderr)
            print(f"    originals kept in context.raw_line_original", file=sys.stderr)
        else:
            print("  ditto-lead normalization: no mark cleared the gates (nothing changed)",
                  file=sys.stderr)
        if args.ditto_review and ditto_report["review"]:
            with open(args.ditto_review, "w", encoding="utf-8") as fh:
                fh.write("token\tlines\tshare\tname_follower\tsample_line\n")
                for w, (c, s, r) in ditto_report["review"].items():
                    fh.write(f"{w}\t{c}\t{s:.4f}\t{r:.2f}\t"
                             f"{ditto_report['samples'].get(w,'')}\n")
            print(f"  ditto review queue -> {args.ditto_review}", file=sys.stderr)
        if ditto_report["review"]:
            top = list(ditto_report["review"].items())[:6]
            shown = ", ".join(f"{w!r} {c:,} ({s:.2%}/{r:.0%})" for w, (c, s, r) in top)
            print(f"  ⚠ REVIEW QUEUE — {len(ditto_report['review'])} mark-shaped tokens missed a "
                  f"threshold and were NOT rewritten:\n      {shown}", file=sys.stderr)
            print(f"      Deliberate: a ditto convention is high-frequency, so a rare mark is more "
                  f"likely an OCR speck on a complete entry (see the module comment). "
                  f"--ditto-review PATH dumps all of them with samples.", file=sys.stderr)
    if ad_scores:
        worst = sorted(ad_scores, key=lambda kv: -kv[1])[:8]
        print(f"  highest ad-scores (leaf, big%+wide%): {worst}", file=sys.stderr)
        print("    -- spot-check those leaves; a high score is display advertising or a "
              "section-heading page, both of which produce fake entries.", file=sys.stderr)
    print(f"\nwrote {out_path}", file=sys.stderr)
    if dropped_fh:
        print(f"rejected lines -> {args.dump_dropped}  (READ THIS: the geometry stage is "
              f"uncalibrated and can cut real entries)", file=sys.stderr)
    # 4b-100k is the release candidate (SCALE_RUNS.md), so it is what the hint recommends -- but
    # say what it costs. Only the 0.8B and 2B bases are cached locally; the 4B directory in the HF
    # cache is a 24 KB stub with no safetensors, so this line starts an ~8 GB download, and on a
    # 16 GB machine the 4B then has almost no headroom. 2b-100k is the cheap comparable.
    print(f"\nnext: python3 eval/qwen_predict.py --base-model Qwen/Qwen3.5-4B \\\n"
          f"        --model ~/Downloads/scale-runs/adapters/4b-100k \\\n"
          f"        --gold {out_path} --target yaml --batch-size 128\n"
          f"      (4B base is NOT cached -- ~8 GB download. For a quick look swap in\n"
          f"       Qwen/Qwen3.5-2B + adapters/2b-100k, which is cached and ~1 point behind.)",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
