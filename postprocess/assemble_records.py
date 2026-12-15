#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""
Assemble a whole-volume run into records someone outside this repo can use (PIPELINE.md #13).

    python3 postprocess/assemble_records.py --root data/volumes_run1 --run 4b-100k+guard
    python3 postprocess/assemble_records.py --root data/volumes_run1 --run 4b-100k --ids 1906BPL
    python3 postprocess/assemble_records.py --self-test

Predictions used to land in a `.txt` and stop. This joins each one to everything the repo knows
about the line it came from, and writes one row per line to
data/records/<run>/<volume>.jsonl.gz and .csv.gz (gitignored), plus a summary to
results/records_<run>.json.

EVERY ROW CARRIES
    record_id           <volume>:<leaf>:<n>, n the line's order on its leaf. Stable across
                        re-runs of the same lines
    canvas, xywh        the IIIF canvas and the line's box on it (`#xywh=`); `crop` is the IIIF
                        image of just that line, upright. The hOCR's pixel space is the scan's on
                        182 of 184 volumes; Trow 1915 and 1917 OCR'd a cropped, turned page, and
                        data_prep/iiif_frame.py maps their boxes onto the camera image
    printed_page        the folio the survey's margin fit gives the leaf, and printed_page_how:
                        `read` off its margin, `repaired` (the margin's number with a leading digit
                        the OCR dropped put back from the sequence: survey_folios.repair_leading),
                        or `inferred` from the sequence around it
    section             the residential run the line came from (`listing`, `late_names`, ...)
    raw_line            what the model read, verbatim
    the 8 fields        what the model wrote, verbatim: the panel measures exactly this, so it
                        is never overwritten (the rule resolve_dittos.py and copy_guard.py keep)
    name_resolved       for a ditto-led line, the carried surname + the given names; else `name`
    home_address_resolved   resolve_dittos.annotate's within-line expansion (`h do`)
    address_resolved    the early volumes' slot grammar (`27 Ann do.` -> `27 Ann-street`,
                        resolve_dittos.resolve_address_run), with its status in address_ditto
    ditto_source        the record_id of the line the surname was carried from, or null where it
                        came from a dropped header (ditto_header)
    ditto_header        the surname block header it came from: ingest drops every one (`ANDERSON`
                        over a column), dropped_headers puts them back for the carry
    name_mark           a leading MARKER the line opens with, as the OCR printed it -- the
                        Eastern District `E` (or its misreadings `Æ`, a quote), a column rule
                        (`|`, `1`), a `*` -- found per volume by resolve_dittos.
                        classify_lead_marks. It is stripped from name_resolved, never from `name`
    district            `Eastern` where the volume marks Eastern District residents and this line
                        carries the mark, or the line is in a section printed for that district
                        (micro_IABROOKLYN_0036's); else null. From 2026-11-04 (PIPELINE #37) a
                        star marks it too where the sidecar's `star_meaning` is
                        `eastern_district` (Hope & Henderson's printed `*`; the raised E the OCR
                        reads as `*` in micro 0039/0040/0042 and Lain 1866)
    race_designation_resolved   the model's race_designation where the volume's own convention
                        supports it, else empty (PIPELINE #37, race_resolved). What marks a
                        colored person is the volume's, read into the sidecar by
                        data_prep/survey_race_markers.py: in the 32 `*` volumes it is `*` wherever
                        the line opens on a star, whatever the model did (it left half of them
                        empty); in the 31 textual ones, the model's value where it is a form of
                        "colored"; in every other volume, empty -- a firm's star, Colorado
                        (`(Col)`), a collector (`col.`)
    ditto_flags         resolve_dittos.resolve_cross_line's review flags: cross_leaf,
                        letter_conflict, orphan, and mark_lost (from 2026-11-01, PIPELINE #34: no
                        ditto mark read, but the line opens on a given name such as `Wm`, or, in
                        a volume that dittos, on one name and straight on to its occupation
                        (`Wilbur electrician`), so it took the carry; neither sets it). Kept,
                        never acted on; and mark_spurious (#35): a ditto mark read before a surname that opens a
                        new block (`" Ulmer A`, a broken capital), so the line sets the carry. The
                        carry is `strict` from
                        2026-10-20 (only a capitalised surname inside its leaf's letters sets it)
                        and reads the headers; 1906BPL's disputed share went 23.2% -> 6.6%, much
                        of that by construction -- results/carry_rules.py has the evidence that
                        is not: agreement with the printed headers, 47.8% -> 84.8%

AND WHAT IT KNOWS ABOUT THE LINE, AS FLAGS, NOT FILTERS
    role                start | runover | other | thin, from the box alone
                        (volume_run_report.layout_roles). A runover is the tail of the entry
                        above; the model makes a person of it anyway
    entry_shaped        entry_rate.is_entry on the record: a name and an address-like field
    non_entry_page      the leaf is in the survey's `non_entry_pages` (survey_adleaves.py): a
                        full-page ad, or a page whose OCR failed
    eval_holdout        gold / adjacent / volume: measurement lines, never to be published as
                        records or trained on
    line_source         on a re-OCR'd volume, whose reading the line's first printed line is
                        (reocr_pair.py dump's `sources`): `model` (LightOn's text on the word
                        layer's box), `tesseract` (the layer's own text; no model answer),
                        `bleed`, or `model-only` -- a line no layer read, whose box is a STAND-IN
                        at its tile's edge, so xywh and crop do not show it (2026-10-29: Brooklyn
                        1909 p1 leaf 901, where IA's OCR lost a whole column). Null elsewhere
    duplicate_of        on a re-OCR'd volume, the record_id of the model line a `tesseract` line
                        repeats (reocr_pair left the two unpaired: LightOn's `Howe Philip, grocer,
                        34 Grand` and tesseract's `EHowe Phili 34 Grand 2`, PIPELINE #35); or,
                        anywhere on the leaf, of the copy kept where a `model-only` line and
                        another reading of the same entry were both usable (#51: LightOn's is
                        kept, on a real box where it has one). Such a row is never `usable`.
                        Null elsewhere
    name_fragment       the name read opens on a lowercase word that is no particle (`n H` for a
                        cut `—Wm H`, `rank` for Frank, a run-over's `of Old New Yorkers`): the tile
                        or the scan cut the line's start, or it is not a name at all (#35), so
                        name_resolved is left empty; `name` keeps the model's reading
    root                the --root the volume was assembled from. One <run> directory can hold
                        volumes from several roots (4b-100k+guard holds run 1's five and the
                        reocr tier's 39), and this is the only thing on the row that says which

`usable` is the conservative export: entry-shaped, a start (or thin) line, on a listing page, not
held out, not a duplicate (#35, #51), with a name_resolved (#43, 2026-11-20). Nothing is dropped; a consumer
filters on the flags.

The summary sets usable records against the volume's printed name count
(book_says.stated_name_count, survey_counts.py): on Doggett 1845 run 1's named start lines came
to 1.002 per printed name.
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as _dt
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO / "postprocess"), str(REPO / "eval"), str(REPO / "data_prep")]
from entry_rate import is_entry  # noqa: E402
from iiif_frame import crop_url, xywh as canvas_xywh  # noqa: E402
from evaluate import FIELDS, load_pred  # noqa: E402
from resolve_dittos import (annotate, classify_glued_marks, classify_lead_marks,  # noqa: E402
                           given_harvest, given_only_names, prefixed_surname, resolve_address_run,
                           resolve_cross_line, surname_token)
from survey_folios import fit as fit_folios, load as load_folios  # noqa: E402
from volume_run_report import layout_roles  # noqa: E402

SIDECARS = REPO / "data_prep" / "survey"
OCR = REPO / "data" / "survey_ocr"
IIIF = "https://iiif.archive.org/iiif"
FIRM_COMMA = re.compile(r"^\s*,\s*[A-Z]")      # a firm line whose ditto was lost ("—, Goldfarb & Metzger")
FIRM_LEAD = re.compile(r"^[\s,\-—\"“”«»]+")     # what the model may keep of it in `name`
ADVERTISER_MARKS = ("•",)                         # Trow's mark before an advertiser's name
CSV_COLUMNS = (["record_id", "volume", "leaf", "printed_page", "printed_page_how", "section",
                "canvas", "xywh", "raw_line"] + FIELDS +
               ["name_resolved", "address_resolved", "address_ditto", "home_address_resolved",
                "ditto_source", "ditto_flags", "role", "entry_shaped", "non_entry_page",
                "eval_holdout", "usable", "root", "ditto_header", "name_mark", "district",
                "line_source", "duplicate_of", "name_fragment", "race_designation_resolved"])


class Incomplete(Exception):
    """A volume whose predictions do not cover its chunks: it is skipped and reported, never
    assembled from part of its lines."""


def load_run(vdir: Path, run: str) -> list:
    """[(line, record)] in volume order. A missing, short or stale prediction file makes the
    volume Incomplete, never truncated. Stale means made from another staging of the chunk: the
    cluster writes the chunk's SHA-1 beside each prediction (hpc/35_volumes.sbatch), and a
    restaged chunk keeps its name."""
    out = []
    for c in sorted(vdir.glob("chunk_*.jsonl")):
        raw = c.read_bytes()
        lines = [json.loads(x) for x in raw.decode("utf-8").splitlines() if x.strip()]
        p = c.with_name(f"{c.stem}.preds_{run}.txt")
        if not p.exists():
            raise Incomplete(f"missing predictions {p.name}")
        sha = p.with_name(p.name + ".sha1")
        if sha.exists() and sha.read_text().strip() != hashlib.sha1(raw).hexdigest():
            raise Incomplete(f"{p.name} was made from another staging of {c.name}")
        preds = load_pred(str(p), "yaml")
        if len(preds) != len(lines):
            raise Incomplete(f"{p.name}: {len(preds)} records for {len(lines)} lines -- they "
                             f"must align 1:1")
        out += list(zip(lines, preds))
    return out


def printed_pages(ident: str) -> dict:
    """{leaf: (page, "read"|"inferred")} from the survey's margin fit (survey_folios.fit) over the
    volume's word dump: the same fit whose segments the sidecar stores, per leaf. The sidecar's
    segments cannot be unrolled, because they skip the unnumbered leaves inside them and do not
    say which. Calibrated at 99.5% (read) and 98.0% (inferred) against IA's read numbers."""
    try:
        leaves, cands = load_folios(ident)
    except FileNotFoundError:
        return {}
    return fit_folios(leaves, cands)


# A surname block header: one ALL-CAPS word, as results/surname_headers_dropped_1906BPL.py
# defines it. Ingest drops every one (as `short` under 8 chars, else `allcaps`), and 1906BPL and
# Brooklyn 1912 print one over every column (`ANDERSON` at the head of leaf 27's two columns).
HEADER_RE = re.compile(r"^[A-Z][A-Z'’]{2,14}$")
DROPPED_BOX = re.compile(r"\((\d+), (\d+), (\d+), (\d+)\)")


def dropped_headers(ident: str, lines: list) -> dict:
    """{index of the line a dropped header sits over: surname}, for resolve_cross_line's `heads`.

    The header is read from data/survey_ocr/<id>_dropped.txt.gz and placed by its box: over the
    nearest kept line of the same leaf that starts within 5% of a page width of its left edge and
    within 2.5 header heights below it. Spelled as the volume's own entries spell it where they
    do (`ANDERSON` -> `Anderson`), else title-cased; resolve_cross_line's `strict` still holds it
    to the leaf's letters.

    NO follower test, although the header finding defined headers by one (ALL-CAPS followed by a
    ditto-lead line). Over a full entry a header is harmless -- the entry's own surname replaces it
    on the very next line -- and over a DAMAGED one it is the only antecedent there is: 1906BPL
    leaf 318 prints ENNIS over `Ennis Adam B`, OCR'd `iimnis Adam`, which `strict` refuses as
    lowercase, so with the follower test its dittos fell back to the previous block's `Enners`."""
    path = OCR / f"{ident}_dropped.txt.gz"
    if not path.exists():
        return {}
    found = collections.defaultdict(list)
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
        for row in fh:
            parts = row.rstrip("\n").split("\t")
            if len(parts) < 4 or parts[1] not in ("short", "allcaps"):
                continue
            box = DROPPED_BOX.fullmatch(parts[2].strip())
            if box and HEADER_RE.match(parts[3].strip()) and parts[0].isdigit():
                found[int(parts[0])].append((tuple(map(int, box.groups())), parts[3].strip()))
    by_leaf = collections.defaultdict(list)
    spellings = collections.defaultdict(collections.Counter)
    for i, ln in enumerate(lines):
        ctx = ln.get("context") or {}
        if ctx.get("leaf") in found and len(ctx.get("bbox") or []) == 4:
            by_leaf[ctx["leaf"]].append((i, ctx["bbox"], (ctx.get("page_size") or [2500])[0]))
        sur = surname_token(ln.get("raw_line") or "") or prefixed_surname(ln.get("raw_line"))
        if sur and sur[0].isupper():
            spellings[sur.lower()][sur] += 1
    heads = {}
    for leaf, hs in found.items():
        for (x0, _y0, _x1, y1), text in hs:
            h = max(y1 - _y0, 1)
            near = [(b[1] - y1, i) for i, b, pw in by_leaf.get(leaf, [])
                    if abs(b[0] - x0) <= 0.05 * pw and -0.5 * h <= b[1] - y1 <= 2.5 * h]
            if not near:
                continue
            i = min(near)[1]
            seen = spellings.get(text.lower())
            heads[i] = seen.most_common(1)[0][0] if seen else text.title()
    return heads


# The Eastern District mark of the consolidated Brooklyn volumes (micro_IABROOKLYN_0039/0040/0042:
# "Names marked thus (E) are persons residing in the Eastern District"), as the OCR prints it:
# `E`, and on the page-checked misreadings `Æ` (`ÆArron Louis`), `©` (`© Anderson George W.`),
# `€` (`€Clare Patrick`), `®` (`®Donop Bern`) and a quote (`"Bridge Margaret`, `“Kleinschnitz
# George`). `|` and `1` are a column rule (`| Cahill Robert J.`), not this mark.
EAST_MARKS = frozenset({"E", "Æ", "©", "€", "®", '"', "“", "”", "'", "‘", "’"})


def line_sources(ident: str, lines: list) -> list:
    """Each line's `line_source` (see the module docstring), or None where the volume's word dump
    carries no `sources` (not re-OCR'd). An entry's box opens at its first printed line's (run-overs
    are indented), so it is found by leaf, top edge and left edge within 40 px (side-band
    stripping can trim a leading word): all of 95,258 + 150,944 + 142,492 lines matched on three
    damaged-tier volumes."""
    path = OCR / f"{ident}_words.jsonl.gz"
    if not path.exists():
        return [None] * len(lines)
    by_leaf = collections.defaultdict(list)
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for raw in fh:
            r = json.loads(raw)
            for ws, src in zip(r["lines"], r.get("sources") or []):
                if ws:
                    by_leaf[r["leaf"]].append((min(w[0] for w in ws), min(w[1] for w in ws), src))
    out = []
    for ln in lines:
        ctx = ln.get("context") or {}
        bbox = ctx.get("bbox") or []
        hit = None
        if len(bbox) == 4:
            hit = next((s for x, y, s in by_leaf.get(ctx.get("leaf"), ())
                        if y == bbox[1] and abs(x - bbox[0]) <= 40), None)
        out.append(hit)
    return out


# A tesseract line repeats a model line when, within DUP_WINDOW rows on its leaf, most of its
# characters fall in the model line (DUP_SHARE of them, in order: the model writes more, `grocer,`
# that tesseract lost) and every number of two digits or more in it is the model's too (`Coles
# William E. clerk, h 69` is not `Coles William, clerk, h. 266 Degraw`). Measured 2026-11-02:
# ~2,100 `usable` rows, 1,658 in the reocr tier (PIPELINE #35).
DUP_WINDOW, DUP_SHARE, DUP_MIN = 3, 0.8, 8
NUMBER = re.compile(r"\d{2,}")


def _alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def tesseract_duplicates(lines: list, sources: list) -> dict:
    """{index of a `tesseract` line: index of the model line it repeats}."""
    import difflib
    out = {}
    for i, (ln, src) in enumerate(zip(lines, sources)):
        if src != "tesseract":
            continue
        raw = ln.get("raw_line") or ""
        a, leaf = _alnum(raw), (ln.get("context") or {}).get("leaf")
        if len(a) < DUP_MIN:
            continue
        nums = NUMBER.findall(raw)
        for j in sorted(range(max(0, i - DUP_WINDOW), min(len(lines), i + DUP_WINDOW + 1)),
                        key=lambda j: abs(j - i)):
            if j == i or sources[j] not in ("model", "model-only") \
                    or (lines[j].get("context") or {}).get("leaf") != leaf:
                continue
            other = lines[j].get("raw_line") or ""
            if not set(nums) <= set(NUMBER.findall(other)):
                continue
            b = _alnum(other)
            sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
            if sum(m.size for m in sm.get_matching_blocks()) / len(a) < DUP_SHARE:
                continue
            # ...and the same printed line: the boxes overlap where the model's box is real (a
            # model-only box is a stand-in), or the model line's opening is in tesseract's text.
            # `" Elise M W cards 75 Spring h 1145 Laf av` is not `Evertz Carl A cards 75 Spring
            # h 1145 Laf av` three lines up (Trow 1903 p1 leaf 815)
            bi = (ln.get("context") or {}).get("bbox") or []
            bj = (lines[j].get("context") or {}).get("bbox") or []
            overlap = (sources[j] == "model" and len(bi) == len(bj) == 4
                       and min(bi[3], bj[3]) > max(bi[1], bj[1]))
            if overlap or b[:5] in a:
                out[i] = j
                break
    return out


# PIPELINE #51. Where reocr_pair fails to pair a stretch of a page, LightOn's reading of each entry
# in it goes `model-only` (a stand-in box) and the word layer's reading of the same print stays
# too: two usable records of one entry, any distance apart on the leaf (1887BPL leaf 244: LightOn's
# `Clarry John A. lawyer, 26 Court & 679 De Kalb av, h 134 1/2 Kosciusko`, 41 rows from
# tesseract's `Clarry John A. lawyer, 26 Court & 67S De`), which tesseract_duplicates' window
# cannot reach. Two lines read one entry when the model read the same name from both (_same_name),
# they open on the same TWIN_OPEN letters or digits, one reads as the other's opening at
# TWIN_RATIO (on TWIN_MIN characters or more), and every number of two digits or more in the
# shorter opens a number of the longer (tesseract's `67S` is the `679` it cut). Where both are
# LightOn's (a `model` line), they must also say the same words (_same_words).
TWIN_OPEN, TWIN_RATIO, TWIN_MIN, TWIN_SLIP = 6, 0.9, 20, 5


def _words(text: str | None) -> list:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def _one_slip(a: str, b: str) -> bool:
    """At most one letter differs, is added or is lost."""
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    short, long_ = sorted((a, b), key=len)
    return len(long_) - len(short) == 1 and any(long_[:k] + long_[k + 1:] == short
                                                for k in range(len(long_)))


def _slip(x: str, y: str) -> bool:
    """One word read two ways: a word of TWIN_SLIP letters or more, one letter apart. A shorter word,
    an initial or a number must agree."""
    return x == y or (min(len(x), len(y)) >= TWIN_SLIP and x.isalpha() and y.isalpha()
                      and _one_slip(x, y))


def _same_name(a: str | None, b: str | None) -> bool:
    """The model read one name from both lines, word for word but for _slip (`Paschburg Wm` /
    tesseract's `Paschborg Wm`, Trow 1905). Mary and Mark, or `S.` and `S. jr.`, are two people, as
    are `Williams Miss Frances` and `Williams Miss Margaret, Cottage row Stanton n Willoughby`, and
    `Poynter Frank` and `Poynter Mary, florist, 132 Court, h 320 Pacific` (1879BPL leaf 844),
    which pass every other test."""
    wa, wb = _words(a), _words(b)
    return bool(wa) and len(wa) == len(wb) and all(_slip(x, y) for x, y in zip(wa, wb))


def _same_words(a: str, b: str) -> bool:
    """Two of LightOn's readings of one print say the same words, but for _slip, as far as the
    shorter goes. Its single readings of two namesakes differ by a word, and a line reads at
    TWIN_RATIO even so: `Hamilton James, laborer, h. 3d c. N. 6th` and `Hamilton James, miller,
    ...` (micro_IABROOKLYN_0039 leaf 179), or `h. 5` and `h. 11 State`."""
    return all(_slip(x, y) for x, y in zip(_words(a), _words(b)))


def _opens_alike(a: str, b: str) -> float:
    """How closely one line reads as the other's opening: the SequenceMatcher ratio if the
    TWIN_* tests pass, else 0.0."""
    import difflib
    a, b = " ".join(a.split()), " ".join(b.split())
    if _alnum(a)[:TWIN_OPEN] != _alnum(b)[:TWIN_OPEN]:
        return 0.0
    short, long_ = sorted((a, b), key=len)
    if not all(any(m.startswith(n) for m in NUMBER.findall(long_)) for n in NUMBER.findall(short)):
        return 0.0
    best = 0.0
    if len(b) >= TWIN_MIN:
        best = difflib.SequenceMatcher(None, a[:len(b)], b, autojunk=False).ratio()
    if len(a) >= TWIN_MIN:
        best = max(best, difflib.SequenceMatcher(None, a, b[:len(a)], autojunk=False).ratio())
    return best if best >= TWIN_RATIO else 0.0


def model_only_twins(lines: list, sources: list, names: list, usable: list,
                     located=frozenset()) -> dict:
    """{index of a usable line set aside: index of its twin, kept} (#51): a `model-only` line and
    another usable line of its leaf that read the same entry. LightOn's reading is kept (hadro,
    2026-12-15): the model-only line over tesseract's, the worse text; but over a `model` line,
    LightOn's own text on the layer's real box, the model-only line goes, since its box is a
    stand-in.

    A model-only line in `located` is left alone: tesseract_duplicates already found its own
    printed line (a tesseract line within DUP_WINDOW rows), so any other reading that matches it is
    a namesake's: `McLaughlin Patrick, cooper Water n Jay` beside the `laborer` of the same name
    and street (micro_IABROOKLYN_0023 leaf 190). Pairs are taken best first and a line joins one
    pair only: tesseract's `Aass Peter, baker, 253 Gold` reads as the opening of LightOn's `Aass
    Peter, packer, h 253 Gold` too (1885BPL leaf 1, two men), and pairs with its own reading."""
    by_leaf = collections.defaultdict(list)
    for i, ln in enumerate(lines):
        if usable[i] and _words(names[i]):
            by_leaf[(ln.get("context") or {}).get("leaf")].append(i)
    pairs = []
    for idx in by_leaf.values():
        for i in idx:
            if sources[i] != "model-only" or i in located:
                continue
            for j in idx:
                if sources[j] == "model-only" or not _same_name(names[i], names[j]):
                    continue
                a, b = lines[i].get("raw_line") or "", lines[j].get("raw_line") or ""
                score = _opens_alike(a, b)
                if score and (sources[j] != "model" or _same_words(a, b)):
                    pairs.append((-score, abs(i - j), i, j))
    out, taken = {}, set()
    for _score, _dist, i, j in sorted(pairs):
        if i in taken or j in taken:
            continue
        taken |= {i, j}
        if sources[j] == "model":
            out[i] = j
        else:
            out[j] = i
    return out


# The lowercase words a name may open on (`de Glanville Wm`, `van Wyck`); any other is a fragment
NAME_PARTICLES = frozenset("de van von du da di del della des la le ten ter ver vander vanden".split())
ELIDED = re.compile(r"^[dlo]['’][A-Z]")


_SURNAMES = None


# The census list holds 40,000 names, fragments among them (Rank 3,339, Arter, Ates, Clerk, Shed);
# a surname the OCR set whole in lowercase is a common one (Butler 218,847)
COMMON_SURNAME = 5000


def _surnames() -> frozenset:
    global _SURNAMES
    if _SURNAMES is None:
        with open(REPO / "data_prep" / "names" / "surnames.tsv", encoding="utf-8") as fh:
            _SURNAMES = frozenset(r[0].lower() for r in csv.reader(fh, delimiter="\t")
                                  if len(r) > 1 and r[1].isdigit() and int(r[1]) >= COMMON_SURNAME)
    return _SURNAMES


def name_fragment(name: str) -> bool:
    """Does this name open on a lowercase word that no name opens on (#35)? A whole surname the
    OCR set lowercase (`butler Edward` on the early microfilm) is a name in the wrong case, not a
    cut: four letters or more and a COMMON_SURNAME, it stays."""
    first = (name or "").split()[0] if (name or "").split() else ""
    if not first or not first[0].islower() or first.lower() in NAME_PARTICLES or ELIDED.match(first):
        return False
    word = first.strip(".,;:")
    return not (len(word) >= 4 and word.isalpha() and word.lower() in _surnames())


def is_east(mark: str | None) -> bool:
    return bool(mark) and any(p in EAST_MARKS for p in mark.split())


# PIPELINE #37: a form of "colored" as the 4B copies it into race_designation. Read off the 31
# textual volumes' values 2026-11-04: `(col'd)` 13,017, `(col.)` 6,783, `colored`, `(colored)`,
# `col.`, and the OCR's damage to them (`(col d)`, `(cold.)`, `(col:)`, `(col')`). Not `colr` or
# `coll.` (a collector in Trow 1917 and Lain 1875), nor `(c)` (Trow 1857's broken `Mc`)
RACE_TEXT = re.compile(r"^\(?\s*(rev\.?\s+)?(col(or(ed|['’]d)?|oured|['’]?d\.?|['’:]|\s+d)?"
                       r"|co['’]d|color['’]d|cold(['’]d)?)\s*\.?\s*\)?$", re.I)
# The star as the OCR reads it at a line's head: `•` in micro 0015 and nine more `*` volumes
STAR_GLYPHS = frozenset("*•")
# (after at most one stray character: `E *Taylor J. W. A. waiter`, micro 0043, where nothing
# else marks the line; not a star after the address, `Jackman Peter, tailor 109 Atlantic 11*`)
STAR_LEAD = re.compile(r"^\s*(?:\S\s*)?[*•]\s*[A-Z]")
# ...and the form in a textual volume's printed line, where the model did not copy it
# (`Jewell William, col. driver`: Lain 1862's 371; `*Jones Thomas, (col.) steward`, where it
# copied the Eastern District mark instead). It follows the name: before the first digit, and a
# bare one, in lowercase, within four words and before a lowercase word -- not `tax col. office`,
# `dep. col.`, `pres. col. ins. co.` (the Columbian), `Whiting Henry, Col. assistant Q. M. Gen.`,
# 1856BPL's "See advertisement on colored page", or a second entry run into the line. Never the
# abbreviations key (`col. colored; com. commission`), which `usable` can let through
LINE_FORM = re.compile(r"(?i:\((?:col['’]?\s?d|col|colou?red|co['’]d|cold)\s*\.?\s*\))"
                       r"|(?<=[\s,])(?:col['’]d\.?|col\.|colou?red)(?=,?\s+[a-z])"
                       r"(?!,?\s+(?:ins|coll?|paper|page|glass)\b)")
KEY_GLOSS = re.compile(r"\bcol(?:['’]d|\.)?\s*,?\s*colou?red\b", re.I)
NOT_RACE_BEFORE = re.compile(r"\b(?:dep|dept|deputy|tax|ass['’]?t|agt|pres|prof|Columbia)\.?,?\s*$",
                             re.I)


def line_form(raw: str) -> str:
    """The "colored" form a textual volume's line prints after its name, or ''."""
    if not raw or KEY_GLOSS.search(raw):
        return ""
    for m in LINE_FORM.finditer(raw):
        before = raw[:m.start()]
        if re.search(r"\d", before):
            return ""
        if m.group(0).startswith("(") or (len(before.split()) <= 4
                                          and not NOT_RACE_BEFORE.search(before)):
            return m.group(0)
    return ""


def starred(mark: str | None, raw: str | None) -> bool:
    """Does the line open on a star: the assembly's mark, or the raw line where the mark
    classifier passed it by (`*M'Garrell Thomas, steward`, micro 0029)?"""
    return any(g in (mark or "") for g in STAR_GLYPHS) or bool(STAR_LEAD.match(raw or ""))


def race_resolved(model: str | None, mark: str | None, raw: str | None, form: str | None) -> str:
    """race_designation_resolved for one line; `form` is the volume's `race_marker` (None where it
    prints none). A `*` volume: `*` where the line opens on a star or the model read one, else
    empty. A textual volume: the model's value where it is a form of "colored" (RACE_TEXT), else
    the form as the line prints it (LINE_FORM)."""
    model = (model or "").strip()
    if not form:
        return ""
    if form == "*":
        return "*" if starred(mark, raw) or model in STAR_GLYPHS else ""
    return model if RACE_TEXT.match(model) else line_form(raw)


def strip_mark(name: str, mark: str) -> str:
    """The model's `name` less its leading marker(s). The model re-spells the E's misreadings (it
    writes `" Kleinschnitz George` for `“Kleinschnitz`, `EE Adams` for `E EAdams`), so any of
    EAST_MARKS stands for one of them, as often as it repeats; a mark comes off only before a
    space or a capital, never out of `Edwards`."""
    name = (name or "").strip()
    forms = set(mark.split()) | (EAST_MARKS if is_east(mark) else set())
    for _ in range(3):
        for f in sorted(forms, key=len, reverse=True):
            rest = name[len(f):]
            if name.startswith(f) and rest[:1] and (rest[:1].isspace() or rest[:1].isupper()):
                name = rest.strip()
                break
        else:
            break
    return name


def strip_lead(name: str, lead: str) -> str:
    """The given names of a ditto-led name: the model's `name` less the mark it copied."""
    name = (name or "").strip()
    if lead and name.startswith(lead):
        return name[len(lead):].strip()
    return re.sub(r"^\W+", "", name).strip()


def assemble(ident: str, pairs: list, root: str | None = None, lead_marks: bool = True) -> tuple:
    """-> (rows, summary) for one volume, `root` the chunk directory it was read from.
    `lead_marks=False` skips the leading-marker step, for results/lead_marks.py's before/after."""
    side = SIDECARS / f"ia_{ident}.json"
    doc = json.loads(side.read_text(encoding="utf-8")) if side.exists() else {}
    folios = printed_pages(ident)
    non_entry = set((doc.get("non_entry_pages") or {}).get("leaves") or [])
    book = doc.get("book_says") or {}
    race_form = (book.get("race_marker") or {}).get("value")
    star_east = (book.get("star_meaning") or {}).get("value") == "eastern_district"
    lines = [ln for ln, _ in pairs]
    roles = layout_roles(lines) if all((ln.get("context") or {}).get("page_size")
                                       for ln in lines) else ["thin"] * len(lines)

    # record ids: order of the line on its leaf, in emission (reading) order
    per_leaf = collections.Counter()
    rids = []
    for ln in lines:
        leaf = ln["context"]["leaf"]
        rids.append(f"{ident}:{leaf}:{per_leaf[leaf]}")
        per_leaf[leaf] += 1

    # the surname carry over the whole volume, in reading order
    seq = [(ln["context"]["leaf"], ln.get("raw_line") or "") for ln in lines]
    glued = tuple(m for m, d in classify_glued_marks(seq).items() if d["verdict"] == "DITTO")
    # A firm under the surname above prints "—, Goldfarb & Metzger" (Blumner, Goldfarb & Metzger;
    # `",` in Trow 1917), and the re-OCR loses the dash: 7,930 lines open ", " in the re-OCR'd
    # Trow parts (PIPELINE #32 (g)). A printed line cannot otherwise open on a comma, so in a
    # volume that dittos, the volume's own mark goes back in front for the carry
    firm = {i for i, (_l, t) in enumerate(seq) if FIRM_COMMA.match(t)} if glued else set()
    for i in firm:
        seq[i] = (seq[i][0], glued[0] + seq[i][1].lstrip())
    # the dropped surname headers put back, and only lines that can be a surname setting it
    # (resolve_dittos.can_set_carry); measured in results/carry_rules.py
    heads = dropped_headers(ident, lines)
    # leading markers, per volume, by what follows them (resolve_dittos.classify_lead_marks)
    mark_verdicts = classify_lead_marks(seq) if lead_marks else {}
    markers = tuple(m for m, d in mark_verdicts.items() if d["verdict"] == "MARKER")
    if lead_marks:
        # Trow prints "•" before an advertiser's name ("•FORD FRANCIS W., city surveyor", "•Berkefeld
        # Filter Co"; PIPELINE #33, read on the page 2026-10-29): a marker wherever it opens a line,
        # though a handful a volume never reaches classify_lead_marks' min_n
        markers += tuple(m for m in ADVERTISER_MARKS if m not in markers)
    east = "E" in markers                        # this volume marks Eastern District residents
    # a given name where the surname goes, or a lone name under a block in a volume that dittos,
    # is a lost ditto mark (#34, 2026-11-01)
    carry = list(resolve_cross_line(seq, glued, heads=heads, strict=True, markers=markers,
                                    given=given_only_names(), lone=True, prefixed=True, streets=True,
                                    order=True, harvest=given_harvest(), runovers=True,
                                    leads=True, lost_marks=True))
    addresses = list(resolve_address_run(rec.get("address") for _ln, rec in pairs))
    sources = line_sources(ident, lines)
    dups = tesseract_duplicates(lines, sources)

    rows, last_surname = [], None
    for i, ((ln, rec), cr, role, (addr, addr_status), line_source) in enumerate(
            zip(pairs, carry, roles, addresses, sources)):
        ctx = ln.get("context") or {}
        leaf = ctx.get("leaf")
        if cr["status"] == "not_ditto" and cr["resolved"]:
            last_surname = rids[i]
        if cr["status"] == "resolved" and i in firm:
            # the firm's name as printed: "Blumner, Goldfarb & Metzger"
            given = FIRM_LEAD.sub("", rec.get("name") or "")
            name_resolved = f"{cr['resolved']}, {given}".strip(", ")
            source = (rids[cr["firm_row"]] if "firm_row" in cr     # the firm lead's line (#43)
                      else None if cr.get("header") else last_surname)
        elif cr["status"] == "resolved":
            given = strip_lead(rec.get("name"), cr["lead"])
            name_resolved = f"{cr['resolved']} {given}".strip()
            source = (rids[cr["firm_row"]] if "firm_row" in cr     # the firm lead's line (#43)
                      else None if cr.get("header") else last_surname)
        else:
            name_resolved = "" if cr["status"] == "orphan" else (rec.get("name") or "")
            if cr.get("mark"):
                name_resolved = strip_mark(name_resolved, cr["mark"])
            elif "mark_spurious" in cr["flags"]:
                # `" Ulmer A liquors`: a broken capital read as a ditto mark (#35)
                name_resolved = strip_lead(rec.get("name"), cr["lead"])
            source = None
        fragment = name_fragment(name_resolved)
        if fragment:
            name_resolved = ""
        mark = cr.get("mark")
        district = ("Eastern" if (east and is_east(mark))
                    or (star_east and starred(mark, ln.get("raw_line")))
                    or "EASTERN" in str(ctx.get("section") or "").upper() else None)
        ann = annotate(rec)
        bbox = ctx.get("bbox")
        xywh = canvas_xywh(ident, leaf, bbox) if bbox and len(bbox) == 4 else None
        entry = is_entry(rec)
        held = ctx.get("eval_holdout")
        # and a name: `entry` reads the model's `name`, which the carry or name_fragment may have
        # emptied (`nna caps 41 E4th`, a cut line; `treas autos 1896 Bway`, a run-over): #43
        usable = bool(entry and role in ("start", "thin") and leaf not in non_entry and not held
                      and i not in dups and name_resolved)
        rows.append({
            "record_id": rids[i], "volume": ident, "leaf": leaf,
            "printed_page": (folios.get(leaf) or (None, None))[0],
            "printed_page_how": (folios.get(leaf) or (None, None))[1],
            "section": ctx.get("section"),
            "canvas": f"{IIIF}/{ident}${leaf}/canvas", "xywh": xywh,
            "crop": crop_url(ident, leaf, bbox) if xywh else None,
            "raw_line": ln.get("raw_line"),
            **{f: rec.get(f, "") for f in FIELDS},
            "name_resolved": name_resolved,
            "address_resolved": addr, "address_ditto": addr_status,
            "home_address_resolved": ann["home_address_resolved"],
            "race_designation_resolved": race_resolved(rec.get("race_designation"), mark,
                                                       ln.get("raw_line"), race_form),
            "ditto_source": source, "ditto_flags": cr["flags"],
            "ditto_header": cr.get("header"),
            "name_mark": mark, "district": district,
            "role": role, "entry_shaped": entry, "non_entry_page": leaf in non_entry,
            "eval_holdout": held, "usable": usable, "root": root, "line_source": line_source,
            "duplicate_of": rids[dups[i]] if i in dups else None, "name_fragment": fragment})

    # #51: one usable copy of an entry read both model-only and paired
    twins = model_only_twins(lines, sources, [rec.get("name") for _ln, rec in pairs],
                             [r["usable"] for r in rows], located=set(dups.values()))
    for j, i in twins.items():
        rows[j]["usable"], rows[j]["duplicate_of"] = False, rids[i]

    stated = (doc.get("book_says") or {}).get("stated_name_count") or {}
    usable_n = sum(r["usable"] for r in rows)
    summary = {
        "rows": len(rows), "usable": usable_n,
        "named": sum(1 for r in rows if (r["name"] or "").strip()),
        "entry_shaped": sum(r["entry_shaped"] for r in rows),
        "roles": dict(collections.Counter(r["role"] for r in rows)),
        "non_entry_page_rows": sum(r["non_entry_page"] for r in rows),
        "eval_holdout_rows": sum(1 for r in rows if r["eval_holdout"]),
        "printed_page_known": sum(1 for r in rows if r["printed_page"] is not None),
        "line_source": dict(collections.Counter(r["line_source"] for r in rows if r["line_source"])),
        "duplicates": len(dups),
        "model_only_twins": len(twins),
        "name_fragment": sum(1 for r in rows if r["name_fragment"]),
        # PIPELINE #37: the volume's convention, and the usable rows it marks, against the model's
        "race": {"form": race_form, "star_meaning": (book.get("star_meaning") or {}).get("value"),
                 "usable_marked": sum(1 for r in rows if r["usable"]
                                      and r["race_designation_resolved"]),
                 "usable_model_set": sum(1 for r in rows if r["usable"]
                                         and (r["race_designation"] or "").strip())},
        "ditto": {"carried": sum(1 for c in carry if c["status"] == "resolved"),
                  "orphan": sum(1 for c in carry if c["status"] == "orphan"),
                  # cross_leaf / letter_conflict, as before #34; mark_lost is counted apart
                  "disputed": sum(1 for c in carry if c["status"] == "resolved"
                                  and set(c["flags"]) - {"mark_lost"}),
                  "mark_lost": sum(1 for c in carry if "mark_lost" in c["flags"]),
                  "glued_marks": list(glued),
                  "headers_placed": len(heads),
                  "from_header": sum(1 for c in carry if c.get("header")),
                  "lead_marks": {m: (mark_verdicts.get(m) or {}).get("n") or sum(1 for c in carry if c.get("mark") == m)
                                for m in markers if m in mark_verdicts or any(c.get("mark") == m for c in carry)},
                  "marked_lines": sum(1 for c in carry if c.get("mark")),
                  "district_eastern": sum(1 for r in rows if r["district"] == "Eastern"),
                  "address_slots": sum(1 for _a, st in addresses if st.startswith("resolved")),
                  "address_no_antecedent": sum(1 for _a, st in addresses
                                               if st == "no_antecedent")},
        "stated_name_count": stated.get("value"),
        "stated_approximate": bool(stated.get("approximate")),
        "usable_per_stated_name": round(usable_n / stated["value"], 3)
        if stated.get("value") else None}
    return rows, summary


def write(rows: list, out_dir: Path, ident: str):
    out_dir.mkdir(parents=True, exist_ok=True)
    with gzip.open(out_dir / f"{ident}.jsonl.gz", "wt", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with gzip.open(out_dir / f"{ident}.csv.gz", "wt", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "ditto_flags": ",".join(r["ditto_flags"])})


def _self_test() -> int:
    assert strip_lead('" Wm H', '"') == "Wm H"
    assert strip_lead("44 John C", "44") == "John C"
    assert strip_lead("-Adolph", "-") == "Adolph"
    ctx = {"page_size": [1000, 1000]}
    pairs = [({"raw_line": "Smith John, grocer, 12 Pine",
               "context": {**ctx, "leaf": 5, "bbox": [100, 100, 600, 120]}},
              {"name": "Smith John", "occupation_role": "grocer", "address": "12 Pine"}),
             ({"raw_line": '" Wm, carman, 3 Oak, h do',
               "context": {**ctx, "leaf": 5, "bbox": [100, 130, 600, 150]}},
              {"name": '" Wm', "occupation_role": "carman", "address": "3 Oak",
               "home_address": "do"})]
    rows, s = assemble("no_such_volume", pairs, root="data/volumes_x")
    assert rows[0]["record_id"] == "no_such_volume:5:0" and rows[1]["record_id"].endswith(":5:1")
    assert rows[0]["root"] == rows[1]["root"] == "data/volumes_x"
    assert rows[1]["name_resolved"] == "Smith Wm", rows[1]["name_resolved"]
    assert rows[1]["ditto_source"] == "no_such_volume:5:0"
    assert rows[1]["home_address_resolved"] == "3 Oak"
    assert rows[1]["address_resolved"] == "3 Oak" and rows[1]["address_ditto"] == "not_ditto"
    assert rows[0]["xywh"] == "100,100,500,20"
    assert rows[0]["line_source"] is None, "no word dump: not a re-OCR'd volume"
    assert rows[1]["name"] == '" Wm', "the model's field stays verbatim"
    assert s["ditto"]["carried"] == 1 and s["rows"] == 2
    assert strip_mark("E Cox L.", "E") == "Cox L."
    assert strip_mark('" Kleinschnitz George', "“") == "Kleinschnitz George", "the model re-spells it"
    assert strip_mark("Edwards John", "E") == "Edwards John", "never out of a surname"
    assert strip_mark("*Abadie Paul", "*") == "Abadie Paul"
    assert strip_mark("Abadie Paul", "*") == "Abadie Paul", "the model already dropped it"
    assert strip_mark("EE Adams Henry R.", "E") == "Adams Henry R.", "a doubled mark"
    assert strip_mark("E Bennett William J.", "E *") == "Bennett William J.", "stacked marks"
    assert strip_mark("E Edwards John", "E") == "Edwards John"
    assert is_east("E *") and is_east("©") and not is_east("*") and not is_east(None)
    # #35, micro_IABROOKLYN_0039 leaf 207 and 82: a repeat, and a namesake that is not one
    dl = [{"raw_line": t, "context": {"leaf": 207}} for t in
          ("Howe Philip, grocer, 34 Grand", "Howe Richard M. furniture, 87 Grand, h. 86 S.",
           "EHowe Phili 34 Grand 2", "Coles William, clerk, h. 266 Degraw",
           "EColes William E. clerk, h, 69 8. 3d")]
    assert tesseract_duplicates(dl, ["model-only", "model", "tesseract", "model", "tesseract"]) \
        == {2: 0}
    assert tesseract_duplicates(dl, [None] * 5) == {}, "not a re-OCR'd volume"
    tr = [{"raw_line": "Evertz Carl A cards 75 Spring h 1145 Laf av Bklyn",
           "context": {"leaf": 815, "bbox": [304, 1270, 916, 1320]}},
          {"raw_line": '" Elise M W cards 75 Spring h 1145 Laf av Bkl',
           "context": {"leaf": 815, "bbox": [305, 1352, 916, 1403]}}]
    assert tesseract_duplicates(tr, ["model", "tesseract"]) == {}, "another man, three lines down"

    # #51: lines, sources and the model's names from the records, each read on its page 2026-12-15
    def twins(leaf, *rows, usable=None):
        return model_only_twins([{"raw_line": t, "context": {"leaf": leaf}} for t, _s, _n in rows],
                                [s for _t, s, _n in rows], [n for _t, _s, n in rows],
                                usable or [True] * len(rows))
    clarry = (("Clarry John A. lawyer, 26 Court & 679 De Kalb av, h 134 1/2 Kosciusko", "model-only",
               "Clarry John A."),
              ("Clarry John A. lawyer, 26 Court & 67S De", "tesseract", "Clarry John A."))
    assert twins(244, *clarry) == {1: 0}, "1887BPL: tesseract's `67S` is the 679 it cut"
    assert twins(244, *clarry, usable=[True, False]) == {}, "a copy already set aside"
    assert model_only_twins([{"raw_line": t, "context": {"leaf": lf}} for (t, _s, _n), lf
                             in zip(clarry, (244, 245))], ["model-only", "tesseract"],
                            ["Clarry John A."] * 2, [True, True]) == {}, "another leaf"
    lewis = (("Lewis William M. clk. h 5 Hicks", "model-only", "Lewis William M."),
             ("Lewis William M. pictureframemkr. h 30 Cheever pl", "model-only", "Lewis William M."),
             ("Lewis William M. elk. h 5 Hicks", "tesseract", "Lewis William M."),
             ("Lewis William M. pictureframemkr. h 30", "tesseract", "Lewis William M."))
    assert twins(727, *lewis) == {2: 0, 3: 1}, "1887BPL: two men of one name, each read twice"
    abbey = (("Abbey Westminster S. grocer, 61 Front N.Y.", "tesseract", "Abbey Westminster S."),
             ("Abbey Westminster S. grocer, 61 Front N.Y. h 279 Union", "model-only",
              "Abbey Westminster S."),
             ("Abbey Westminster S. jr. grocer, 61 Front N.Y. h 279 Union", "model-only",
              "Abbey Westminster S. jr."))
    assert twins(35, *abbey) == {0: 1}, "1886BPL: the father's twin; the son stays"
    assert twins(35, abbey[0], abbey[2]) == {}, "S. and S. jr. are two men"
    poynter = (("Poynter Frank, florist, 132 Court, h 320 Pacific", "model-only", "Poynter Frank"),
               ("Poynter Mary, florist, 132 Court, h 320 Pacific", "model-only", "Poynter Mary"),
               ("Poynter Frank, florist, 132 Court, h 320", "tesseract", "Poynter Frank"),
               ("Poynter Mary, florist, 132 Court, h 320 Pacific", "tesseract", "Poynter Mary"))
    assert twins(844, *poynter) == {2: 0, 3: 1}, "1879BPL: one trade and house, two people"
    assert twins(844, poynter[0], poynter[3]) == {}, "Frank is not Mary"
    williams = (("Williams Miss Frances, Cottage row Stanton n Willoughby", "tesseract",
                 "Williams Miss Frances"),
                ("Williams Miss Frances, Cottage row Stanton n Willoughby", "model-only",
                 "Williams Miss Frances"),
                ("Williams Miss Margaret, Cottage row Stanton n Willoughby", "model",
                 "Williams Miss Margaret"))
    assert twins(335, *williams, usable=[False, True, True]) == {}, \
        "micro_IABROOKLYN_0025: Frances's one usable reading is not her sister's twin"
    junge = (('" Wm T (Rev) h385 E155th', "model", '" Wm T'),
             ('" Wm T (Rev) h385 E155th', "model-only", '" Wm T'))
    assert twins(253, *junge) == {1: 0}, "Trow 1914 p2: LightOn's reading on the real box stays"
    assert twins(179, ("Hamilton James, laborer, h. 3d c. N. 6th", "model-only", "Hamilton James"),
                 ("Hamilton James, miller, h. 3d c. N. 6th", "model", "Hamilton James")) == {}, \
        "micro_IABROOKLYN_0039: LightOn read two men once each"
    mclaughlin = (("McLaughlin Patrick, laborer Water n Jay", "model", "McLaughlin Patrick"),
                  ("‘McLaughlin Patrick, cooper Water n Jay", "tesseract", "McLaughlin Patrick"),
                  ("McLaughlin Patrick, cooper Water n Jay", "model-only", "McLaughlin Patrick"))
    assert model_only_twins([{"raw_line": t, "context": {"leaf": 190}} for t, _s, _n in mclaughlin],
                            [s for _t, s, _n in mclaughlin], [n for _t, _s, n in mclaughlin],
                            [True, False, True], located={2}) == {}, \
        "micro_IABROOKLYN_0023: the cooper's own line is found; the laborer is another man"
    aass = (("Aass Peter, baker, 253 Gold", "tesseract", "Aass Peter"),
            ("Aass Peter, packer, h 253 Gold", "tesseract", "Aass Peter"),
            ("Aass Peter, baker, 253 Gold", "model-only", "Aass Peter"),
            ("Aass Peter, packer, h 253 Gold", "model-only", "Aass Peter"))
    assert twins(1, *aass) == {0: 2, 1: 3}, "1885BPL: two men, each with his own reading"
    assert twins(1, *aass[:3]) == {0: 2}, "the baker's reading is taken: the packer stays"
    # ...and through assemble(), each line's source as its volume's word dump gives it
    pc = {"name": "McLaughlin Patrick"}
    lines51 = [(190, "McLaughlin Patrick, laborer Water n Jay", "model",
                {**pc, "occupation_role": "laborer", "address": "Water n Jay"}),
               (190, "McLaughlin Patrick, laborer Pacific n Boerum", "model",
                {**pc, "occupation_role": "laborer", "address": "Pacific n Boerum"}),
               (190, "McLaughlin Patrick, pedlar 118 Concord", "model",
                {**pc, "occupation_role": "pedlar", "address": "118 Concord"}),
               (190, "McLaughlin Patrick, laborer 132 Carll", "model",
                {**pc, "occupation_role": "laborer", "address": "132 Carll"}),
               (190, "‘McLaughlin Patrick, cooper Water n Jay", "tesseract",
                {**pc, "occupation_role": "cooper", "address": "Water n Jay"}),
               (190, "McLaughlin Patrick, cooper Water n Jay", "model-only",
                {**pc, "occupation_role": "cooper", "address": "Water n Jay"}),
               (244, clarry[0][0], "model-only", {"name": "Clarry John A.", "occupation_role": "lawyer",
                                                  "address": "26 Court & 679 De Kalb av",
                                                  "home_address": "134 1/2 Kosciusko"}),
               (244, clarry[1][0], "tesseract", {"name": "Clarry John A.", "occupation_role": "lawyer",
                                                 "address": "26 Court & 67 S De"})]
    global line_sources
    real_sources, line_sources = line_sources, lambda _ident, _lines: [s for _l, _t, s, _r in lines51]
    try:
        rows, s = assemble("no_such_volume", [({"raw_line": t, "context": {"leaf": lf}}, rec)
                                              for lf, t, _s, rec in lines51])
    finally:
        line_sources = real_sources
    assert [r["usable"] for r in rows] == [True] * 4 + [False, True, True, False]
    assert rows[4]["duplicate_of"] == "no_such_volume:190:5", "#35's: the cooper's tesseract line"
    assert rows[7]["duplicate_of"] == "no_such_volume:244:0" and rows[6]["duplicate_of"] is None
    assert s["model_only_twins"] == 1 and s["duplicates"] == 1 and s["usable"] == 6
    assert twins(991, ("Paschburg Wm shoemkr h 713 Amsterdam av", "model-only", "Paschburg Wm"),
                 ("Paschborg Wm shoemkr h 713 Amsterdaa", "tesseract", "Paschborg Wm")) == {1: 0}, \
        "Trow 1905 p2: one slip in a long word"
    assert twins(62, ("Baxter Bette, wid. George H. h 140 N. Oxford", "model-only", "Baxter Bette"),
                 ("Baxter Uette, wid. George II. h 140 N. Oxford", "tesseract", "Baxter Uette")) \
        == {1: 0}, "1889BPL: a slip in a word of TWIN_SLIP letters"
    assert twins(294, ("Erl Isaac, h 287 7th", "model-only", "Erl Isaac"),
                 ("Erl Isaac, h 287 7th", "tesseract", "Erl Isaac")) == {1: 0}, \
        "1903BPL: a line of TWIN_MIN characters"
    assert twins(899, ("—Isidor agent h 2164 5th av", "model-only", "-Isidor"),
                 ("—Isidor agent h 2164", "tesseract", "-Isidor")) == {1: 0}, \
        "Trow 1907 c3: tesseract's box stops at TWIN_MIN characters"
    assert twins(147, ("Mumby John, 26 Front", "model-only", "Mumby John"),
                 ('Mumby John, 26 Front, |..." . Woh TS', "tesseract", "Mumby John")) == {1: 0}, \
        "micro_IABROOKLYN_0021: LightOn's TWIN_MIN, tesseract's with the leaf's back showing through"
    assert twins(773, ("Whitbread Wm. T. caulker, 42 1/2 Columbia", "model-only", "Whitbread Wm. T."),
                 ("Whitbread Wm. T. caulker, 42^- Colmnbia", "tesseract", "Whitbread Wm. T.")) \
        == {1: 0}, "Rode 1850-51: twins at TWIN_RATIO itself"
    assert not _same_name("Baxter Mary E.", "Baxter Marv E."), \
        "1889BPL: tesseract's slip, missed on purpose; Mary and Mark are two people"
    assert _same_name("Starsonneck Frank", "Starsoneck Frank"), "a letter lost"
    assert not _same_name("Paschalis Geo", "Paschalli Cei") and not _same_name("", "")
    assert [name_fragment(n) for n in ("n H", "rank", "of Old New Yorkers", "de Glanville Wm",
                                       "d’Este Jos", "Smith John", "", "McMahon Patrick",
                                       "butler Edward", "ardeles John")] \
        == [True, True, True, False, False, False, False, False, False, True]
    # PIPELINE #37, lines read 2026-11-04
    assert race_resolved("", "*", "*Lewis Elizabeth, washerwoman 56 Talman", "*") == "*", \
        "a star volume: the model left it empty"
    assert race_resolved("", "•", "•Philips Henry, laborer 103 Nassau", "*") == "*", "0015's star"
    assert race_resolved("", None, "*M'Garrell Thomas, steward 11 Stewart", "*") == "*"
    assert race_resolved("'", None, "'Millen Wm. millwright 14 James", "*") == "", "Ogden's M'"
    assert race_resolved("*", "*", "*Globe Clock Co 50 Maiden la", None) == "", "a firm's star"
    assert race_resolved("*", "E *", "E *Russ George, carpenter, h. 10 Cook", "(col.)") == "", \
        "0039: the raised E, read as a star"
    assert [race_resolved(m, None, "", "(col'd)") for m in
            ("(col'd)", "(col d)", "(cold.)", "(Rev. col.)", "(Col)", "colored", "col.")] \
        == ["(col'd)", "(col d)", "(cold.)", "(Rev. col.)", "(Col)", "colored", "col."]
    assert [race_resolved(m, None, "", "(col'd)") for m in
            ("colr", "coll.", "(c)", "(German)", "*", "wid Max")] == [""] * 6
    assert race_resolved("(Col)", None, '" Mine Co (Col) Franklin Lynch pres', None) == "", \
        "Colorado, in a volume that prints no race"
    assert race_resolved("*", "*", "*Jones Thomas, (col.) steward, h. r. Broadway", "(col.)") \
        == "(col.)", "0039: the model copied the E's star, not the race"
    assert race_resolved("", None, "Moore Richard, col. laborer, h. r. Tillary", "(col.)") == "col."
    assert race_resolved("", None, "al. alley; av. avenue; bldg. building; col. colored; com.",
                         "(col.)") == "", "the abbreviations key"
    assert race_resolved("", None, "Colyer Ezra, collector, 12 Pine", "(col.)") == ""
    assert race_resolved("", None, "Wilson Wm, teacher Colored Orphan Asylum", "(col'd)") == ""
    assert [line_form(t) for t in (
        "Estabrook Ethan, assess clk. tax col. office City Hall, h. 274 Adams",
        "Dunshee Sam'l, dep. col. ass. 7 Hall Rec. h. 199 Hester",
        "Shotwell John, fancygds, 32 College pl. h. 32 Col. pl.",
        "HAVEN HENRY, grates, 243 Water, N. Y. See advertisement on colored page",
        "JACKSON CHARLES H. physician, medicated, vapor & cold water shower baths",
        "Hutchins Charles, boatman, h 39 West Hutchins Christopher J. (col'd), waiter",
        "Miner William, pres. col. ins. co. 63 Wall",
        "BAUER & BODEN, colored paper and fancy paper boxes, 74 Fulton",
        "Dunshee Saml. dept. col. ass. 7 Hall Rec. h. 199 Hester",
        "Whiting Henry, Col. assistant Q. M. Gen. 60 G.wich",
        "Drisler Henry, prof Columbia col. h 3 W. 24th",
        "Adams Caroline R. wid. Wm. (col'd), h 71 Thompson",
        "E Richardson Harriet, col. wid. laundress, h. 13 Marshall",
        "Lee Peter, (Rev.) col. h. 324 Broadway")] \
        == [""] * 11 + ["(col'd)", "col.", "col."]
    assert starred(None, "E *Taylor J. W. A. waiter, 284 South 4th")
    assert not starred(None, "Jackman Peter, tailor 109 Atlantic 11*")
    print("self-test ok")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", help="chunk directories: <root>/<volume>/chunk_NNN.jsonl")
    ap.add_argument("--run", help="prediction run: chunk_NNN.preds_<run>.txt")
    ap.add_argument("--ids", help="comma list of volumes (default: every one with the run)")
    ap.add_argument("--out", default=str(REPO / "data" / "records"))
    ap.add_argument("--summary", help="default results/records_<run>.json")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return _self_test()
    if not (args.root and args.run):
        ap.error("--root and --run are required")
    root = Path(args.root)
    vols = sorted(d.name for d in root.iterdir()
                  if d.is_dir() and any(d.glob(f"chunk_*.preds_{args.run}.txt")))
    if args.ids:
        vols = [v for v in vols if v in set(args.ids.split(","))]
    out_dir = Path(args.out) / args.run
    report = {"derived": _dt.date.today().isoformat(), "run": args.run, "root": args.root,
              "volumes": {}, "incomplete": {}}
    for ident in vols:
        try:
            pairs = load_run(root / ident, args.run)
        except Incomplete as e:
            report["incomplete"][ident] = str(e)
            print(f"{ident:30s} INCOMPLETE: {e}")
            continue
        rows, summary = assemble(ident, pairs, root=args.root)
        write(rows, out_dir, ident)
        report["volumes"][ident] = summary
        per = summary["usable_per_stated_name"]
        print(f"{ident:30s} {summary['rows']:8,d} rows  {summary['usable']:8,d} usable"
              f"{'' if per is None else f'  {per:.3f} per printed name'}")
    path = Path(args.summary or REPO / "results" / f"records_{args.run}.json")
    path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(f"-> {out_dir}/<volume>.jsonl.gz, .csv.gz; summary {path}")
    if report["incomplete"]:
        print(f"{len(report['incomplete'])} volumes incomplete, not assembled: re-run their chunks")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
