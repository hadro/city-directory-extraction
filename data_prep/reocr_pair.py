#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""
Pair a vision model's text with tesseract's printed lines (docs/PIPELINE.md #27).

    python3 data_prep/reocr_pair.py bench <slug> [--kind halves|columns|page] [--raw]
    python3 data_prep/reocr_pair.py score <run> [<run> ...] [--pages a_0001,b_0002]
    python3 data_prep/reocr_pair.py post <run>        # turnovers and fractions -> <run>-post
    python3 data_prep/reocr_pair.py screen <slug> [--root data/reocr_screen]   # no-gold checks
    python3 data_prep/reocr_pair.py dump <slug> --root data/reocr_halves [--ids a,b] [--out-dir D]
    python3 data_prep/reocr_pair.py joins <slug> --root data/reocr_halves [--ids a,b]  # run-overs
    python3 data_prep/reocr_pair.py --self-test

WHY (2026-10-13). The hybrid (reocr_bench.hybrid_page) gives each tesseract line the model line
that matches it at >= 0.6, which assumes the model writes printed lines. LightOnOCR-3 writes
ENTRIES (run-overs joined, hyphen breaks closed up), the convention of our gold and of the
wrap-joined book references. And even with Churro's printed lines the hybrid's continuation
lines keep tesseract's text: on the gold page 0036_0391, with every engine's run-overs joined,
the hybrid read 87.6% of entries exactly against Churro's 92.6%. Here each model line is
aligned, in order, to a RUN of 1-RUN consecutive tesseract lines of the same tile. Its words
are split back over those printed lines at the boundaries that fit best, with tesseract's
hyphen kept where the print broke a word ("Mar-" / "shall"). Printed lines keep tesseract's
word boxes, so the downstream wrap-joiner sees what it always sees.

E MARKS. The 1857-58 and 1858-59 Brooklyn directories set a small "E" (Eastern District) before
a name. LightOn drops it. Tesseract sees it, either as a small separate token ("©", "E", "€",
about 2/3 of a word's height) or glued to the name ("EHess", "€Hess", "&Hess"). Where the
model's line begins with that same name, the mark goes back as a separate "E". It stays in the
raw line and out of the record, as the ground-truth conventions treat Hope & Henderson's "*"
(conv #16).

SCORING (`score`). Every engine's lines are joined into entries the way the references are,
guided by the reference: a line takes the next while the join matches some reference entry
better than either alone, never changing a character. E marks are written one way ("EHess",
"© Hess" -> "E Hess") in candidates and references alike. Without the join, a printed-line
engine pays for every run-over and an entry engine never does.
"""
from __future__ import annotations

import argparse
import collections
import difflib
import html
import itertools
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DATA = REPO / "data"
BENCH = DATA / "reocr_benchcols"
RUNS = DATA / "reocr_runs"
sys.path.insert(0, str(HERE))

from survey_twins import eligible, norm  # noqa: E402

PAIR = 0.6              # a model line and a run of printed lines are one entry at this similarity
RUN = 3                 # ...a run of at most this many printed lines
RUN_COST = 0.01         # what each printed line past the first costs a run
ROW_SHARE = 0.5         # two pieces of a column share a printed row when their middles are this
                        # share of the shorter's height apart or less (boxed_lines)...
ROW_HEIGHTS = 0.5       # ...and the shorter is at least this share of the taller: a margin bracket
                        # three lines tall (Ogden 1839 leaf 237) is level with the middle one's middle
MARKS = set("E€©&ᴱ®")   # what tesseract makes of the small E
MARK_H = 0.8            # a separate mark is shorter than this share of the page's median word
HYPHENS = "-—–¬"
CLOSE = 0.8             # as reocr_bench: a reference line is found at this similarity
# the mark as tesseract or a book scan's OCR reads it: "EHess", "© Hess", "sBowron", "eBoyd",
# "£Boyd", ".EWittsdeldt" (a lowercase letter or symbol cannot open a name, so these are marks)
LEAD_MARK = re.compile(r"^\s*[.,'‘]?\s*(?:[E€©&ᴱ®£]\s*|[es])(?=[A-Z][a-z])")


def sim(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def fast_sim(a: str, b: str, floor: float = PAIR) -> float:
    """sim, or 0.0 when it cannot reach `floor` (quick_ratio is an upper bound)."""
    if not a or not b:
        return 0.0
    m = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return m.ratio() if m.real_quick_ratio() >= floor and m.quick_ratio() >= floor else 0.0


def joint(parts: list) -> str:
    """Printed lines read as one entry: "Mar-" + "shall" -> "Marshall"."""
    out = ""
    for p in parts:
        p = p.strip()
        if not out:
            out = p
        elif out[-1] in HYPHENS:
            out = out[:-1] + p
        else:
            out = f"{out} {p}"
    return out


# A printed entry never ENDS on one of these: a connector with nothing after it ("Van Brunt, n."),
# a residence marker with no address ("boarding, h."), a bare house number ("h. 196"), an
# ampersand, or a hyphenated word-break ("Til-").
# A lone direction ("h. 65 S." / "Fifth") belongs here by grammar and is DELIBERATELY LEFT OUT.
# Adding `[NSEW]` bought one split entry in the bench gold and cost Lain 1897 four of its rows:
# that volume's OCR trails an E-mark scrap (`...h 399 17th, " E`), the `E` read as a direction,
# and the merge ran on into the next entry. One case of recall is not worth a volume.
ENTRY_TAIL = re.compile(r"(?:^|\s)(?:n|near|c|cor|corner|b|bet|between|opp|opposite|junc|junction"
                        r"|h|r|bds|bd|res|&|and|\d+|No)\.?,?\s*$", re.I)
# ...and never BEGINS on one: an entry opens with a surname or a ditto mark, not with a residence
# marker ("h. 70 S. Ninth"), a street type ("av."), or a connector. Case-insensitive, so it is
# kept apart from the lower-case test below -- under re.I, `[a-z]` matches capitals too, and one
# regex for both would merge every pair of entries.
ENTRY_HEAD = re.compile(r"^\s*(?:h|r|bds|bd|res|av|ave|st|pl|ct|rd|ter|sq|n|cor|c|b|opp|bet)\.?\s",
                        re.I)
LOWER_HEAD = re.compile(r"^\s*[a-z]")    # "ilton av.", "toga av. h. same": the tail of the line above
HAS_LOWER = re.compile(r"[a-z]")         # ...and an entry has one somewhere: see entry_shaped
MERGE_MAX = 3            # model lines one entry may be put back together from


def entry_shaped(text: str) -> bool:
    """Could this line be a directory entry at all? An entry has a lower-case letter in it and
    opens on a word with a letter in it. Page furniture fails both ways round, and only a line
    that could be an entry may take a run-over.

    This is `ia_volume_to_jsonl.text_reject`'s `allcaps` test plus its page-number case, applied
    here for a different purpose. It is what keeps a running head from swallowing the first entry
    under it: Lain 1897 sets "10 AHE-AHR 1896" above each column, which ends on a bare number, so
    the grammar below read it as an unfinished entry and glued "Ahearn Wm. printer, h 53
    Duffield" onto it. The ad slogans above those heads ("COLOGNE SPIRIT", "MAJOR'S C") did the
    same through their trailing "C", read as `cor`.
    """
    first = text.split()[0] if text.split() else ""
    return bool(HAS_LOWER.search(text)) and bool(re.search(r"[A-Za-z]", first))


def mark_continuations(rows: list) -> int:
    """An entry the model broke over two of its own lines: mark the second a run-over, in place.
    Returns how many were marked. Call AFTER `pair_tile` has filled its rows.

    LightOnOCR writes an ENTRY per line -- that is the whole basis of `cont` (see
    ia_volume_to_jsonl.join_wraps) -- but on some pages it writes the run-over as a line of its
    own instead, and then neither signal joins them: `start` is True on both, so `cont` says
    "entry", and the indent is below the volume's threshold (PIPELINE #28, Hope & Henderson's
    "h. 27" / "Hicks").

    ONLY THE FLAG MOVES. An earlier version merged the model's TEXT before `align` instead, so
    that the whole entry matched a run of printed lines. That works on paper and loses characters
    in practice: `split` then has to re-divide the merged text over those printed lines, and it
    is lossy at exactly the join. On the pilot it produced "...67 Nassau N. Y. 73 S 10th" (the
    `h` gone), "...h 244 N 2d d" and "...n. Columbia ia ad" -- three entries whose merged text
    was character-perfect against gold. Worse, it had to close up the printed hyphen to merge
    ("Colum-" + "bia"), destroying the very mark `join_wraps` uses to rejoin them. Marking the
    flag leaves every character where the pairing put it and lets the wrap-joiner do the joining
    it has always done, hyphens included.

    GRAMMAR SAYS WHEN, ALPHABETICAL ORDER SAYS WHETHER. Two grammar signals propose, either one
    enough, because a directory entry's shape is fixed: the line ends where an entry cannot end
    (ENTRY_TAIL, a hyphen) or the next begins where one cannot begin (ENTRY_HEAD, LOWER_HEAD).
    Grammar alone is not enough to act on -- the first version shipped on grammar alone and had
    to be reverted; PIPELINE #28 records what it cost.

    What it was missing is the page's own alphabet. A directory's entries ascend, so a line whose
    first word FITS between its neighbours' is an entry, however unfinished the line above looks,
    and `fits_alphabet` refuses. "Hicks" after "Hagerty James" and before "Hagerty John" does not
    fit and is a street; "Harding James" between "Harding Geo" and "Hardy" does fit and is a
    person. The same order `dittos` walks, read one line ahead.

    With no line after it to bound the test, a tile's last line is judged against the entry above
    alone, and continuing the alphabet is enough to refuse. That costs a real run-over now and
    then at a tile's foot, and it is the right way to be wrong: a missed join loses a tail, a
    false one destroys a whole entry and cascades into the next. Only a first word with no
    letters (a line opening on a number) goes unjudged, and there the grammar decides.

    Three kinds of line are never marked. A BULLET is LightOn's own list markup for "a new item"
    (`dittos`) and an E-mark glyph opens an entry, so both contradict the model to override. And
    a line only the model read (`model-only`) keeps its place: it has no printed line of its own,
    so `synth_line` gave it a box at the tile's edge, and joining on a box that was never
    measured is not a join the indent can check.
    """
    keys = [name_key(r["text"]) for r in rows]
    marked, heads, run = 0, [], 0

    def fits_alphabet(i: int) -> bool:
        nxt = next((keys[j] for j in range(i + 1, len(rows)) if keys[j]), None)
        prev = next((h for h in reversed(heads) if h), None)
        if not keys[i] or prev is None:
            return False            # no letters to order: let the grammar signal decide
        return prev <= keys[i] <= nxt if nxt is not None else prev <= keys[i]

    for i, r in enumerate(rows):
        prev = rows[i - 1]["text"] if i else ""
        proposes = (i and r.get("start") and r["source"] not in ("tesseract", "model-only")
                    and entry_shaped(prev) and run < MERGE_MAX - 1
                    and not r.get("bullet") and not EGLYPH.match(r["text"])
                    and (ENTRY_TAIL.search(prev.rstrip()) or prev.rstrip()[-1:] in HYPHENS
                         or ENTRY_HEAD.match(r["text"]) or LOWER_HEAD.match(r["text"])))
        if proposes and not fits_alphabet(i):
            r["start"] = False
            marked += 1
            run += 1
            continue
        heads.append(keys[i])
        run = 0
    return marked


def strip_mark(text: str) -> str:
    """A model line without its own leading mark (Churro's <Initial>E</Initial> -> "E Hess")."""
    return re.sub(r"^\s*[E€©&ᴱ®]\s+(?=[A-Z])", "", text)


def canon(text: str) -> str:
    """E marks written one way, for scoring: "EHess", "© Hess", "E Hess" -> "E Hess"."""
    return LEAD_MARK.sub("E ", text)


def align(tess: list, model: list, floor: float = PAIR) -> list:
    """[(i0, i1, j)] in order: model line j covers tesseract lines i0..i1-1. j None: a tesseract
    line no model line covers; i0 == i1: a model line with no printed line found. The monotone
    alignment of greatest total similarity, every pair at least PAIR."""
    n, m = len(tess), len(model)
    runs = {(i, k): norm(joint(tess[i:i + k])) for i in range(n) for k in range(1, RUN + 1)
            if i + k <= n}
    nm = [norm(strip_mark(t)) for t in model]
    # fast_sim(nm[j], run), with each run's SequenceMatcher kept across the model lines: difflib
    # indexes its second string (__chain_b) on every new matcher, a third of the import's time
    # (PIPELINE #31), and the run is that second string, so it is indexed once a tile, not once a
    # model line. Same orientation as fast_sim, so the same ratio to the bit.
    matchers = {}

    def run_sim(a: str, ik: tuple) -> float:
        b = runs[ik]
        if not a or not b:
            return 0.0
        sm = matchers.get(ik)
        if sm is None:
            sm = matchers[ik] = difflib.SequenceMatcher(None, "", b, autojunk=False)
        sm.set_seq1(a)
        return sm.ratio() if sm.real_quick_ratio() >= floor and sm.quick_ratio() >= floor else 0.0
    neg = float("-inf")
    best = [[neg] * (m + 1) for _ in range(n + 1)]
    back = [[None] * (m + 1) for _ in range(n + 1)]
    best[0][0] = 0.0
    for i in range(n + 1):
        for j in range(m + 1):
            s = best[i][j]
            if s == neg:
                continue
            if i < n and s > best[i + 1][j]:
                best[i + 1][j], back[i + 1][j] = s, (i, j, 0)
            if j < m and s > best[i][j + 1]:
                best[i][j + 1], back[i][j + 1] = s, (i, j, -1)
            if j < m:
                for k in range(1, RUN + 1):
                    if i + k > n:
                        break
                    r = run_sim(nm[j], (i, k))
                    # each extra printed line costs a little, so a run takes a line only when
                    # it reads better with it (a junk line normalises to "" and ties otherwise)
                    if r >= floor and s + r - RUN_COST * (k - 1) > best[i + k][j + 1]:
                        best[i + k][j + 1], back[i + k][j + 1] = s + r - RUN_COST * (k - 1), (i, j, k)
    out, i, j = [], n, m
    while (i, j) != (0, 0):
        pi, pj, k = back[i][j]
        out.append((pi, pi + 1, None) if k == 0 else (pi, pi, pj) if k == -1 else (pi, pi + k, pj))
        i, j = pi, pj
    return out[::-1]


GAP_FLOOR = 0.25        # inside a gap between paired lines, a weaker likeness still pairs


def fill_gaps(segs: list, tess: list, model: list) -> list:
    """align()'s segments with the gaps between paired lines filled. Where tesseract's reading of
    a line is garbage ("Glacken Mic clad Hirer 26°8 eT" for "Glacken Michael, laborer, 125 Stagg",
    bleed-through on micro_IABROOKLYN_0047 leaf 90), the model's line falls under PAIR and both
    would be kept: the junk as a line of its own, the model's text as a model-only line with a
    made-up box. Between two paired lines, unpaired tesseract lines and unpaired model lines
    are the same printed lines read twice: paired one to one, in order, when they are as many;
    otherwise by align() at GAP_FLOOR, within the gap."""
    out, run = [], []
    for seg in segs + [None]:
        if seg is not None and (seg[2] is None or seg[0] == seg[1]):
            run.append(seg)
            continue
        if run:
            tl = [r[0] for r in run if r[2] is None]
            ml = [r[2] for r in run if r[0] == r[1]]
            if tl and ml and len(tl) == len(ml):
                out += [(t, t + 1, m) for t, m in zip(tl, ml)]
            elif tl and ml:
                sub = align([tess[t] for t in tl], [model[m] for m in ml], GAP_FLOOR)
                for i0, i1, j in sub:
                    if j is None:
                        out.append((tl[i0], tl[i0] + 1, None))
                    elif i0 == i1:
                        out.append((tl[i0] if i0 < len(tl) else tl[-1] + 1,) * 2 + (ml[j],))
                    else:
                        out.append((tl[i0], tl[i1 - 1] + 1, ml[j]))
            else:
                out += run
            run = []
        if seg is not None:
            out.append(seg)
    return out


ROOM_SLACK = 0.1        # room_cuts: a page's char_w (median over words) runs ~6% wide of a printed
                        # line's own pitch (Trow 1909 vol 1 leaf 95: 14.8 against 13.9), plus a char

def room_cuts(words: list, b: list, part_words: list, char_w: float, col_right: float) -> list:
    """split's cuts, with the words the layer never read between two printed lines' read words
    put where the print has room for them (PIPELINE #32 (c)): first where the layer saw print it
    could not read before line t+1's first read word (that word's x less where the layer saw the
    line begin), then the end of line t, up to the column's edge at `char_w` a character. In that
    order because empty paper after line t is only room, not print: where the model ran two
    entries together, line t is the first one's short last line (Trow 1909 vol 1 leaf 245: `h,`
    and then `—Edwd A salesman h 1537`, the dash name over a garbled layer word). Text likeness alone gave them to
    the longer piece, where unread words cost less ratio: on Trow 1909 vol 1 leaf 95 the layer
    read only `Aachen & J unloh` of `Aachen & Munich Fire Ins Co 84 William`, and `Fire Ins Co S4
    William` went to the run-over, whose first read word (`R`, x 281) sits at the run-over
    indent with no room before it. Laid out leftwards from there the line began at x -64, could
    not join its entry, and was dropped. A cut that disagrees with the layer's reading, or a
    remainder that fits nowhere, keeps the likeness choice; where every word is read nothing moves."""
    nt = [norm(t) for t in words]
    for t in range(len(b) - 2):
        wa = sorted(part_words[t], key=lambda w: w[0])
        wb = sorted(part_words[t + 1], key=lambda w: w[0])
        lo, hi = b[t], b[t + 2]
        if not wa or not wb or hi - lo < 2:
            continue
        pair = pair_words([norm(w[5]) for w in wa + wb], nt[lo:hi])
        in_a = [j for j, i in pair.items() if i < len(wa)]
        in_b = [j for j, i in pair.items() if i >= len(wa)]
        if not in_a or not in_b:
            continue
        last, first = max(in_a), min(in_b)
        if not (lo + last < b[t + 1] <= lo + first) or first - last <= 1:
            continue
        unread = words[lo + last + 1:lo + first]
        slack = 1 + ROOM_SLACK
        # where the layer saw line t+1 begin: its words before the first read one, back as far as
        # all the unread words could reach. A speck further out is not the line's opening
        # (Brooklyn 1905 p1 leaf 163: one at x 221, 27 characters before `Taylor`, took a lone `c`,
        # and respell began the line there, where the entries below glued onto it)
        f = pair[first] - len(wa)
        reach = sum(len(w) + 1 for w in unread) * slack + 1
        begin = f
        while begin > 0 and (wb[f][0] - wb[begin - 1][0]) / char_w <= reach:
            begin -= 1
        room_start = (wb[f][0] - wb[begin][0]) / char_w * slack + 1
        room_end = (col_right - wa[pair[last]][2]) / char_w * slack + 1
        at_start, used = 0, 0
        for w in reversed(unread):
            if used + len(w) + 1 > room_start:
                break
            used, at_start = used + len(w) + 1, at_start + 1
        rest = len(unread) - at_start
        if sum(len(w) + 1 for w in unread[:rest]) <= room_end:
            b[t + 1] = lo + last + 1 + rest
    return b


def split(text: str, parts: list, part_words: list = None, char_w: float = 0.0,
          col_right: float = 0.0) -> list:
    """A model entry spread back over the k printed lines it covers: the word boundaries that
    make each piece most like its line, then tesseract's hyphen where the print broke a word.
    None where the entry has too few words to give that line any (tesseract's text stays).
    With each part's layer words, the page's `char_w` and the column's right edge, words the
    layer never read go where the print has room for them (room_cuts)."""
    k, words = len(parts), text.split()
    if k == 1:
        return [text]
    if len(words) < k:
        return [text] + [None] * (k - 1)
    nparts = [norm(p) for p in parts]
    best = None
    for cuts in itertools.combinations(range(1, len(words)), k - 1):
        b = (0,) + cuts + (len(words),)
        s = sum(sim(norm(" ".join(words[b[t]:b[t + 1]])), q) for t, q in enumerate(nparts))
        if best is None or s > best[0]:
            best = (s, b)
    b = list(best[1])
    if part_words is not None and char_w and col_right:
        b = room_cuts(words, b, part_words, char_w, col_right)
    pieces = [" ".join(words[b[t]:b[t + 1]]) for t in range(k)]
    for t in range(k - 1):
        m = re.search(r"(\w+)[" + HYPHENS + r"]$", parts[t].strip())
        if not m or not pieces[t + 1]:
            continue
        stem = m.group(1)
        head, _, rest = pieces[t + 1].partition(" ")
        cut = len(stem)
        if cut < len(head) and sim(norm(head[:cut]), norm(stem)) >= PAIR:
            pieces[t] = f"{pieces[t]} {head[:cut]}-"
            pieces[t + 1] = (head[cut:] + (f" {rest}" if rest else "")).strip()
    if part_words is not None:
        strays(words, parts, pieces, part_words)
    return pieces


def strays(words: list, parts: list, pieces: list, part_words: list) -> None:
    """An inner printed line of the entry's run that is not the entry's: its layer text pairs
    with none of the entry's words, and what split gave it is in a neighbour's layer text. It
    gives that back and gets "" (pair_tile keeps it as a layer row after the entry). Brooklyn
    1905 p1 leaf 563 (PIPELINE #32 (d)): the layer's pieces are `Dornheim Chas lithographer 4
    New Cham-`, `U)` (the rotated `S.` of a side banner, its top between the entry's two
    printed lines) and `bers Mhtn h 155 Cornelia`; split had to give `U)` a word, gave it `bers`,
    and the joiner, which looks only at the entry above, could not reach it across `U)`."""
    entry = [norm(t) for t in words]
    for t in range(1, len(parts) - 1):
        got = norm(pieces[t] or "")
        if len(got.replace(" ", "")) < 3 or pair_words([norm(w[5]) for w in part_words[t]], entry):
            continue
        for nb in (t + 1, t - 1):
            if pieces[nb] and f" {got} " in f" {norm(parts[nb])} ":
                pieces[nb] = f"{pieces[t]} {pieces[nb]}" if nb > t else f"{pieces[nb]} {pieces[t]}"
                pieces[t] = ""
                break


def mark_of(words: list, median_h: float, name: str) -> bool:
    """Whether tesseract's line opens with a district mark before `name` (the model's first
    word): a small separate mark-like token followed by the name, or a mark glued to it."""
    if not words or not name:
        return False
    t0 = words[0][5]
    if (len(t0) == 1 and t0 in MARKS and len(words) > 1
            and words[0][3] - words[0][1] < MARK_H * median_h):
        return sim(norm(words[1][5]), norm(name)) >= PAIR
    if len(t0) > 2 and t0[0] in MARKS and t0[1].isupper() and t0[0].lower() != name[0].lower():
        return sim(norm(t0[1:]), norm(name)) >= CLOSE
    return False


# What LightOn makes of the small "E" (Eastern District) set before a name: on the full run,
# 4,567 lines of 0039, 0040 and 0042 open "^Butler", "£Ford", "=Cooney", "≡Flynn", "†Taylor" or
# "■Blumberg", each the printed mark on the page images (2026-10-15). Glued to a capitalised
# name it is the mark, and goes back as tesseract's are: "E Butler Edward".
EGLYPH = re.compile(r"^\s*[\^£=≡■†€©®ᴱ](?=[A-Z][a-z])")


def pair_tile(tess: list, model: list, median_h: float, model_marks: bool = False,
              rows: list = None, char_w: float = 0.0, col_right: float = 0.0) -> list:
    """One tile: tesseract's printed lines (word lists, top to bottom) and the model's lines.
    -> [{"text", "words", "source", "mark", "start", "bullet"}] in printed order, model-only
    lines in place. model_marks: the model writes E marks itself (Churro), so a leading "E " is
    one.

    `rows`: each line's printed row (boxed_lines). A word layer cuts some printed lines in two at
    a wide justified space: IA's ABBYY reads Longworth 1826 leaf 409's "Dyckman William,
    shoemaker rear 230 Spring" as "Dyckman William, shoemaker" and, beside it, "cea> i>30 Spring"
    (601 such lines in that volume, 626 in Trow 1907 p3, 2026-10-23). Where one model line covers
    pieces of one row, they are one printed line and get its whole text; otherwise `split` cut the
    entry at the gap and its tail became a nameless row of its own. Only the model's reading
    joins them: a column's row also holds specks and margin marks ("o", "■"; ~30,000 beside lines
    in Brooklyn 1909) that no model line covers, and they stay apart.

    An entry the model broke over two of its own lines leaves both rows `start` True, which no
    downstream signal can undo; `mark_continuations` marks the second a run-over once the rows
    are built, changing the flag and not a character."""
    texts = [" ".join(w[5] for w in ws) for ws in tess]
    out = []
    for i0, i1, j in fill_gaps(align(texts, model), texts, model):
        if j is None:
            out.append({"text": texts[i0], "words": tess[i0], "source": "tesseract", "mark": False})
            continue
        bullet = BULLET.match(model[j]) is not None
        line = BULLET.sub("", model[j], count=1)
        glyph = None if model_marks else EGLYPH.match(line)
        if glyph:
            line = line[glyph.end():]
        if i0 == i1:
            out.append({"text": f"E {line}" if glyph else line, "words": [], "source": "model-only",
                        "mark": bool(glyph), "start": True, "bullet": bullet})
            continue
        # Churro writes the mark itself (<Initial>E</Initial>). LightOn's leading "E " is an
        # initial ("E A cigars"), so its marks are the glyphs it reads them as (EGLYPH) and
        # tesseract's
        body = strip_mark(line) if model_marks else line
        first = re.sub(r"[^\w'-]", "", body.split()[0]) if body.split() else ""
        mark = bool(glyph) or body != line or mark_of(tess[i0], median_h, first)
        group = [[i0]]                        # the run's printed lines: pieces of a row as one
        for i in range(i0 + 1, i1):
            if rows is not None and rows[i] == rows[i - 1]:
                group[-1].append(i)
            else:
                group.append([i])
        parts = [" ".join(texts[i] for i in g) for g in group]
        part_words = [[w for i in g for w in tess[i]] for g in group]
        stray = []
        for t, piece in enumerate(split(body, parts, part_words, char_w, col_right)):
            if piece == "":                   # not the entry's (strays): after it, so the
                stray.append({"text": parts[t], "words": part_words[t], "source": "tesseract",
                              "mark": False})  # entry's printed lines stay together
                continue
            text = piece if piece is not None else parts[t]
            if t == 0 and mark:
                text = f"E {text}"
            out.append({"text": text, "words": [w for i in group[t] for w in tess[i]], "source": "model",
                        "mark": mark and t == 0, "start": t == 0, "bullet": bullet and t == 0})
        out += stray
    mark_continuations(out)
    return out


BULLET = re.compile(r"^\s*-\s+")
DASH = re.compile(r"^[~\-—–‒―_=]+")


def name_key(text: str, marked: bool = False) -> str:
    """The first word's letters, lowercase: what a directory's alphabetical order runs on (after
    the "E " mark, where the pairing put one)."""
    words = (text[2:] if marked and text.startswith("E ") else text).split()
    if not words:
        return ""
    chunk = re.split(r"[—–\-]", words[0])[0] or words[0]      # "HES—HEW" -> "HES"
    return re.sub(r"[^a-z]", "", chunk.lower())


BULLET_AGREE = 0.2      # bullets are dash evidence on a page where this share of them meet a dash
DASH_W = 0.15           # a dash token standing alone is evidence if at least this share of the
DASH_FLAT = 1.5         # page's median word height wide and this many times wider than tall
LONE_LETTER = re.compile(r"^[A-Z]\.?$")      # a section's letter ("D"), never an entry
AMPERSAND = re.compile(r"^&\s+\S")            # "& Oest grocers": a firm under the surname above
FIRM_COMMA = re.compile(r"^\s*,\s*[A-Z]")       # ", Goldfarb & Metzger": the same, Trow's "—," form
QUOTE_MARK = re.compile(r"^(?:[\"“”„«»]|''|,,)")  # a printed `"` ditto as tesseract reads it
QUOTE_ONLY = re.compile(r"^(?:[\"“”„«»]+|''|,,)$")   # ...as a token of its own
QUOTE_DITTO = re.compile(r"^\s*[\"“”„]\s+[A-Z]")      # LightOn's own `" Chas P r10 W43d`
QUOTE_SHARE = 0.2
DASH_SHARE = 0.1        # dittos: a dash page, where tesseract's dash leads this share of entries
LONE_TAIL = re.compile(r"^(?:[,.(&].*|')?$")    # ...and what may follow a standalone dash (lone_dash)
DITTO_DECISIONS = HERE / "ditto_decisions.json"
_GIVEN = None


def confirmed_marks(ident: str) -> frozenset:
    """The ditto marks hadro confirmed for this volume off the page images (ditto_decisions.json,
    as survey_harvest.confirmed_dittos reads them): the forms ITS OCR gives the printed ditto.
    ABBYY-8 reads Trow 1917's `"` as "ii", "n", "1" ..., and with IA's words as the word layer
    (no fresh tesseract) those are a quote page's evidence (dittos, `marks`)."""
    if not DITTO_DECISIONS.exists():
        return frozenset()
    vol = json.loads(DITTO_DECISIONS.read_text(encoding="utf-8"))["volumes"].get(ident) or {}
    return frozenset(vol.get("confirmed") or ())


def given_names() -> set:
    """Given names and their abbreviations seen at least twice in the corpus (names/
    given_harvested.tsv: John, Jos, Wm, Chas, ...), lowercase letters only."""
    global _GIVEN
    if _GIVEN is None:
        _GIVEN = set()
        f = HERE / "names" / "given_harvested.tsv"
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                name, _tab, n = line.partition("\t")
                if n.strip().isdigit() and int(n) >= 2:
                    _GIVEN.add(re.sub(r"[^a-z]", "", name.lower()))
    return _GIVEN


def dittos(rows: list, median_h: float = 0.0, marks: frozenset = frozenset()) -> list:
    """A page's paired rows (reading order) with each entry's ditto decided and written as a
    leading "— " (r["ditto"]; r["ambiguous"] marks the lines worth a look). LightOn's leading
    "- " is Markdown list markup, not the printed dash: it bullets whole runs of entries, new
    surname heads included ("- Smalldone Giacomo" and "- Smalley Arthur" print no dash on 1912
    p3 leaf 291), and whole lists in volumes with no dash dittos at all (0001, 0003, 0004, 0009,
    0042). Tesseract alone misses real dashes ("- E A cigars" read "I A cigars"). Both mistakes
    cascade under the downstream surname carry: a false ditto hands the head's entry the surname
    above, a false head hands its given name to the dittos below.

    So a prefix chain, after historical-ocr-eval (2026-10-14): walking the page, an entry is a
    head when its first word sorts at or after the current head and shares its first two letters
    (Small, Smalldone, Smalley, Smart; given names span A-Z and fail), or its first letter and
    is no known given name (the next two-letter run: Abel -> Ackerman), and it becomes the
    current head. An entry with dash evidence that fails is a ditto: tesseract's first token a
    dash, or LightOn's bullet on a page where bullets meet tesseract dashes (BULLET_AGREE; 68% on
    1912, 0-5% where LightOn bulleted plain lists). An entry with no evidence is a head, as the
    downstream carry will take it, and moves the chain unless it is a known given name that
    fails the test: that one is ambiguous (counted for a look), and the chain stays put, so a
    ditto both readings missed cannot turn the next real head into a ditto.

    Two kinds of line are never dittos (2026-10-14, the plain-list volumes' false ones). A first
    word in capitals (a running head, "BROOKLYN DIRECTORY.", a banner, an ad, a guide word) is a
    head whatever stands before it, so a speck over a running head no longer makes it a ditto;
    it moves the chain as before, which is how 1912's banner and then its guide word ("SMALL")
    start the chain above a column's first, bulleted, entries. A lone letter (a section's "D", a
    neighbour column's sliver, or an initial LightOn cut short, "- G" for "—G A h") is a ditto
    on evidence and never moves the chain; a line that starts in lowercase (a run-over the model
    wrote as a line of its own) is skipped. A bullet alone does not make a ditto of a word
    tesseract read as it is, with nothing before it, that is no given name: checked by eye on
    1912 leaves 291 and 671, that was the one false ditto ("Smeloft", set after "Smeltzer"), and
    9 of the 10 bullet-only dittos tesseract read cleanly were given names or initials, the
    tenth being it. And tesseract's dash, where it stands alone, is
    evidence only if it is a dash: DASH_W of a word's height wide and DASH_FLAT times wider than
    tall. Measured on standalone dash tokens before a capitalised word: 96.7% of 1912's pass,
    13.1% of the specks ("-", "_", "~" off the film) in six plain-list volumes (0013, 0018, 0021,
    0029, 0032, 0047), whose long "——" dittos ("—— Michael, butcher" under Donnally, 0035;
    also read "= Samuel") pass too. Glued to the given name ("—John H", 1912's usual form) it
    counts as it is, but not as "_" or "=": glued so, they lead 73 of 22,199 glued tokens in 1912
    and 268 of 718 in nine plain-list volumes ("_Storan" under "Storm", 0006).

    `marks` are the volume's confirmed ditto forms (confirmed_marks): a first token standing alone
    in that set counts as a quote mark, under the same page gate (QUOTE_SHARE). A book scan
    re-read over IA's words needs it: ABBYY-8 reads Trow 1917's `"` as "ii" (188 of leaf 688's
    entries) or "n", and without it the pilot's Polk 1917 set lost every ditto, 84% -> 12% exact."""
    starts = [r for r in rows if r.get("start")]

    def tlead(r):
        """Tesseract's first token as dash evidence: "glued" to the word, "alone", or None."""
        ws = sorted(r["words"], key=lambda w: w[0]) if r["words"] else []
        lead = DASH.match(ws[0][5]) if ws else None
        if lead is None:
            return None
        if ws[0][5][lead.end():lead.end() + 1].isalpha():
            return None if set(lead.group(0)) & set("_=") else "glued"
        w, h = ws[0][2] - ws[0][0], max(ws[0][3] - ws[0][1], 1)
        return "alone" if w >= DASH_W * median_h and w >= DASH_FLAT * h else None

    def tdash(r):
        return tlead(r) is not None

    def lone_dash(r):
        """Tesseract's first token is a dash standing alone: dashes, then nothing, a mark Trow
        sets after its ditto dash (`—, Breitman & Co`, `—(apartments)`, `—& Country Home Co`), a
        speck read as `.` (`—.Margaret`) or a lone `'` (`-'` before "Potito"). Not a speck's
        glyph (`-■` before "Piemullo", `~>ak` for "Oak") or an apostrophe before a word
        (`-'Atlbolm` for "Aalholm"), each a head (Trow 1907 p2, 1905 p1)."""
        ws = sorted(r["words"], key=lambda w: w[0]) if r["words"] else []
        lead = DASH.match(ws[0][5]) if ws else None
        return lead is not None and LONE_TAIL.match(ws[0][5][lead.end():]) is not None

    def tquote_token(r):
        """Tesseract's first token is a quote mark standing alone, as a `"` ditto reads (Trow
        and Polk from the 1910s: `"`, `«`, `»`, `|"`), not glued to a word as a quotation is."""
        ws = sorted(r["words"], key=lambda w: w[0]) if r["words"] else []
        return bool(ws) and (QUOTE_ONLY.match(ws[0][5].lstrip("|")) is not None
                             or (len(ws) > 1 and ws[0][5] in marks))

    def mquote(r):
        """LightOn wrote the `"` ditto itself: a quote mark, a space, a capitalised word."""
        return QUOTE_DITTO.match(r["text"]) is not None
    # quote marks are this page's ditto only where they lead a fifth of its entries: 0.49 of
    # Trow 1917 leaf 688's lines, under 0.1 on 7,840 of the 7,926 re-read pages, where a quote
    # opens an advertisement's testimonial (0039 leaf 286) or is the small E misread (0040)
    quote_page = sum(tquote_token(r) or mquote(r) for r in starts) >= max(5, QUOTE_SHARE * len(starts))

    def tquote(r):
        return quote_page and tquote_token(r)

    def tmark(r):
        return tdash(r) or tquote(r)
    bulleted = [r for r in starts if r.get("bullet")]
    bullets_mean_marks = (len(bulleted) < 5
                          or sum(tmark(r) for r in bulleted) >= BULLET_AGREE * len(bulleted))
    # the page's own ditto mark, written back as it prints: `"` on a quote page (Trow 1917 leaf
    # 688: LightOn bulleted 281 dittos and wrote 66 as `"`; tesseract read `"`, «, », |"), the
    # dash elsewhere (1912 Brooklyn)
    dashes = sum(tdash(r) or DASH.match(r["text"].lstrip()) is not None for r in starts)
    glyph = '"' if quote_page and sum(tquote(r) or mquote(r) for r in starts) > dashes else "—"
    # a page that dittos with dashes: tesseract's dash leads a tenth of its entries or more. Trow
    # 1903-1909's pages run 25-71%; pages that print every surname run 0.7-2.1% (1876BPL, Hope &
    # Henderson 1856), specks and star marks
    dash_page = sum(tdash(r) for r in starts) >= max(5, DASH_SHARE * len(starts))
    given = given_names()
    head, prev = None, None          # prev: the last start's (key, ditto)
    for r in starts:
        k = name_key(r["text"], r.get("mark"))
        r["ditto"] = r["ambiguous"] = False
        body = r["text"][2:] if r.get("mark") and r["text"].startswith("E ") else r["text"]
        if FIRM_COMMA.match(body) and (dash_page or quote_page):
            # A firm under the surname above, which Trow prints "—, Goldfarb & Metzger furs 47 E9th"
            # (Blumner, Goldfarb & Metzger; `",` in 1917). LightOn reads it without the dash, and so
            # does the layer, which was respelled from LightOn: 7,930 starts open ", " in the
            # re-OCR'd Trow parts (PIPELINE #32, 2026-10-29). No evidence is asked for, unlike "&":
            # a printed line opens on a comma no other way. Written back as printed, no space
            r["ditto"] = True
            r["text"] = (f"E {glyph}{body.lstrip()}" if body is not r["text"] else f"{glyph}{body.lstrip()}")
            prev = (k, True)
            continue
        if AMPERSAND.match(body):
            # A firm under the surname above, which 1912 prints "— & Oest grocers 1508 Bway" and
            # LightOn reads without its dash. On evidence the dash goes back; left bare, the
            # survey's gate admitted "&" itself as the ditto (424 lines), turning "[Surname] &
            # Oest" into "[Surname] Oest", the firm-name loss hadro rejected "&" for in Trow 1915
            r["ditto"] = tmark(r) or bool(bullets_mean_marks and r.get("bullet"))
        elif not k or DASH.match(body) or body.lstrip()[:1].islower():
            continue                 # (a dash the model wrote itself stays as it wrote it; a
                                     # lowercase start is a run-over, "h. Rutledge n. Bedford av")
        caps = len(k) > 1 and body.split()[0].isupper()
        evidence = not caps and (tmark(r) or bool(bullets_mean_marks and r.get("bullet")))
        if AMPERSAND.match(body):
            pass                     # decided above; a firm never moves the chain
        elif LONE_LETTER.match(body.strip()):
            # an initial under a dash (LightOn's "- G" for "—G A h", tesseract's "—G"), or a
            # section's letter, which a speck beside it ("- D", 0003 leaf 23) does not make a
            # ditto; the chain stays either way
            r["ditto"] = not caps and (tlead(r) == "glued" or tquote(r)
                                       or bool(bullets_mean_marks and r.get("bullet")))
        else:
            follows = head is not None and k >= head and (
                k[:2] == head[:2] or (k[0] == head[0] and len(k) > 1 and k not in given))
            # a bullet alone against a word tesseract read as it is, with nothing before it, and
            # no given name: a head the page sets out of order ("Smeloft" after "Smeltzer")
            clean = (evidence and not tmark(r) and bool(r["words"]) and len(k) > 1 and k not in given
                     and sorted(r["words"], key=lambda w: w[0])[0][5] == body.split()[0])
            if evidence and dash_page and (tlead(r) == "glued" or tlead(r) == "alone" and lone_dash(r)):
                # on a page that dittos with dashes, tesseract's dash, on the word or standing
                # alone, is a ditto even where the word fits the chain: firms under a firm name
                # are alphabetical too (Trow 1909 vol 1 leaf 149, under "American": "—Rubber Co",
                # "—Rug Co", "—Safe Deposit Co"), and once one of them was taken for the head, the
                # rest followed it and lost their dashes (788 lines in that volume); so are given
                # names that share the surname's first letters ("— Max real estate 422 W 148th"
                # under a "Ma" surname, the dash alone, 1907 p2 leaf 803). Only there: where a
                # page prints every surname, a "glued dash" is a speck or a star mark
                # ("—Alexander Malcolm" on 1876BPL, "*Townsend" on Hope & Henderson 1856), and the
                # chain is right to overrule it. The chain stays put either way. "Alone" is
                # lone_dash's: "-'Atlbolm" (Aalholm, Trow 1905 p1 leaf 117) also passes tlead's
                # shape test, on the whole word's box, and is a head
                r["ditto"] = True
            elif evidence and not clean:
                if follows or (head is None and not tmark(r)):
                    head = k         # a head after all (bulleted Smalley; a page's first line)
                else:
                    r["ditto"] = True
            elif follows or clean or k not in given:
                head = k             # no dash evidence: downstream will take it as a head too
            elif dash_page and not caps and prev == (k, True):
                # ...but on a dash page, the given name of the ditto line just above is a second
                # entry under that name, which Trow sets with its own dash: "— Max real estate 311
                # E 57th", "Max real estate 422 W 148th" (1907 p2 leaf 803, the layer read "ax").
                # Kept a head, its first word respelled a line height right of the margin and,
                # under the dash above, cleared the joiner's indent: two people in one line
                r["ditto"] = True
            else:
                r["ambiguous"] = True    # a given name with no dash: a ditto both readings
                                         # missed, or a head; kept a head, the chain stays put
        prev = (k, r["ditto"])
        if r["ditto"]:
            r["text"] = (f"E {glyph} {r['text'][2:]}" if r["text"].startswith("E ") and r.get("mark")
                         else f"{glyph} {r['text']}")
    return rows


# ---------------------------------------------------------------- page post-passes

TURNOVER = re.compile(r"\s\[\s*([^\[\]]+?)\s*$")
TURNOVER_MAX = 3        # tokens a turnover carries ("[Hicks", "[45 Front")
STANDALONE = re.compile(r"^\s*\[\s*([^\[\]\s][^\[\]]*?)\s*$")    # a turnover on a line of its own
FRACTIONS = {"½": "1/2", "¼": "1/4", "¾": "3/4", "⅓": "1/3", "⅔": "2/3", "⅛": "1/8", "⅜": "3/8",
             "⅝": "5/8", "⅞": "7/8"}
FRACTION_RX = re.compile(r"(\d)\s*([" + "".join(FRACTIONS) + r"])")


def turnovers(lines: list) -> list:
    """A page's lines in reading order, each TURNOVER put back. 1840s printers set the last words
    of an entry that would not fit at the right end of the next printed line, after a "["
    ("Fletcher James, grocer Nassau c Pearl [Hicks", where "Hicks" ends the entry above); the gold
    puts them back, and on the bench they were 15 of LightOn's 45 non-exact gold lines. Only a
    final "[" with 1-TURNOVER_MAX tokens and no closing bracket moves, to the end of the line
    above in reading order, which may sit in the previous tile or column. A hyphen there closes
    up as the gold does ("Skill-" + "[man" -> "Skillman")."""
    out = list(lines)
    for i in range(1, len(out)):
        s = STANDALONE.match(out[i] or "")
        if s:
            # LightOn sometimes writes the turnover as a line of its own, after the entry it
            # completes ("…merchant, 75 Washington, store 10" / "[Cedar-street New-York"; ~300
            # lines in the full run, mostly 1840s volumes). It goes to the nearest line above,
            # or a word's second half to the nearest hyphenated line up to 3 above ("[pect").
            frag, above = s.group(1), [j for j in range(i - 1, -1, -1) if (out[j] or "").strip()]
            target = above[0] if above else None
            if frag[0].islower() and frag.isalpha():
                target = next((j for j in above[:3] if out[j].rstrip()[-1] in HYPHENS), target)
            if target is not None:
                prev = out[target].rstrip()
                out[target] = prev[:-1] + frag if prev[-1] in HYPHENS else f"{prev} {frag}"
                out[i] = ""
            continue
        m = TURNOVER.search(out[i] or "")
        if not m or len(m.group(1).split()) > TURNOVER_MAX or not out[i][:m.start()].strip():
            continue
        frag, rest = m.group(1), out[i][:m.start()].rstrip()
        if frag[0].islower():
            # A word's second half ("[ington", "[apple") closes up with the nearest hyphenated
            # line up to 3 above ("Pine-" -> "Pineapple"), which need not be the line just above.
            # Other lowercase turnovers ("[h 98 Jay") can belong above or below (the bench has
            # both), so they stay where they are printed.
            if frag.isalpha() and len(frag) >= 3:
                for j in range(i - 1, max(-1, i - 4), -1):
                    prev = (out[j] or "").rstrip()
                    if prev and prev[-1] in HYPHENS:
                        out[j], out[i] = prev[:-1] + frag, rest
                        break
            continue
        prev = (out[i - 1] or "").rstrip()
        out[i] = rest
        out[i - 1] = prev[:-1] + frag if prev and prev[-1] in HYPHENS else f"{prev} {frag}".strip()
    return out


def fractions(text: str) -> str:
    """A fraction glyph after a digit as the gold writes it: "165½" -> "165 1/2" (4 of LightOn's
    45 non-exact gold lines). A glyph with no digit before it is left alone."""
    return FRACTION_RX.sub(lambda m: f"{m.group(1)} {FRACTIONS[m.group(2)]}", text)


def post(lines: list) -> list:
    """Both post-passes, on one page's lines in reading order."""
    return [fractions(t) for t in turnovers(lines)]


def post_run(args) -> int:
    """<run>.jsonl -> <run>-post.jsonl: the post-passes on every page (any engine's run)."""
    from reocr_bench import load_candidate
    rows = load_candidate(RUNS / f"{args.run}.jsonl")
    out = [dict(r, lines=post(r["lines"])) for _k, r in sorted(rows.items())]
    (RUNS / f"{args.run}-post.jsonl").write_text("".join(json.dumps(r) + "\n" for r in out),
                                                 encoding="utf-8")
    moved = sum(a != b for _k, r in rows.items() for a, b in zip(r["lines"], post(r["lines"])))
    print(f"{len(out)} pages, {moved} lines changed -> data/reocr_runs/{args.run}-post.jsonl",
          file=sys.stderr)
    return 0


# ---------------------------------------------------------------- the word dump (production)

LOOP_LOOK = 0.02        # a volume is worth a look past this share of looped tiles (task 0: 1 in 326)
TABLE_LOOK = 0.15       # ...or this share in table mode (twice the bench's 10 of 138)
TALL = 1.8              # a word this many times the line's median height is clamped to the line
MARGIN_REACH = 8        # an entry's first word this many characters in from the margin is moved to it
MARGIN_FAR = 30         # ...or up to this many, for a ditto line hung on a word the layer read as
MISSED = 3              # something else, at least this many in from the margin
DITTO_OPEN = re.compile(r"^\s*[—–\-\"“”„]")  # a ditto line opens an entry; a run-over never does
MARGIN_SPAN = 12        # ...the margin there read off the entry starts within this many line heights
CONF_MODEL = 90         # a word the vision model read: well above CRUMB_CONF (5), where a word
CONF_BLEED = 30         # ...with an odd character is taken for banner crumbs; a bleed_retry tile's
                        # words are less sure (house numbers off by a digit on 0047 leaf 90)


def pair_words(nw: list, nt: list) -> dict:
    """{token index: word index}: layer words (normalised, in reading order) paired in order with
    the model's tokens, each pair at similarity >= 0.5, the in-order pairing of greatest total
    similarity. A token with no pair is a word the layer never read."""
    n, m = len(nw), len(nt)
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            r = 1.0 if nw[i] == nt[j] else sim(nw[i], nt[j])
            best[i][j] = max(best[i + 1][j], best[i][j + 1], best[i + 1][j + 1] + r if r >= 0.5 else 0.0)
    pair, i, j = {}, 0, 0
    while i < n and j < m:
        r = 1.0 if nw[i] == nt[j] else sim(nw[i], nt[j])
        if r >= 0.5 and best[i][j] == best[i + 1][j + 1] + r:
            pair[j] = i
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    return pair


def respell(words: list, text: str, conf: int, limit: float = 0.0, char_w: float = 0.0,
            left_edge: float = None) -> list:
    """Tesseract's words for one printed line, spelled as `text` (the model's piece of the line,
    after the post-passes). Each tesseract word is paired, in order, with the model token most
    like it (similarity >= 0.5; the in-order pairing of greatest total similarity, so "capmker"
    still anchors "capmaker"), and a paired token takes that word's box, its confidence at least
    `conf`. Unpaired tokens fill the gap between their paired neighbours, by length: an "E" mark
    before the name goes just left of it, words tesseract never read ("60 Ewen") run on past its
    last word at the line's character width. A word the model did not read is dropped. Boxes
    stay tesseract's, so the line keeps its place and its indent.

    `left_edge` (the column tile's) and `char_w` (the page's): a line's opening the layer never
    read, laid out leftwards from its first read word, starts no further left than the tile's
    edge, where it fits there (PIPELINE #32 (c)). The line's own width is inflated where the
    layer's boxes abut: ABBYY 8 on Trow 1909 vol 1 leaf 95 gives each word the space after it, so
    a one-letter word measured ~31 px a character against the page's 14.8, and `Aal Siegfried`
    ran leftwards from `clerk` to x -43, off the page. Capping that width instead (at char_w, the
    first version, 2026-10-24) moved 51,834 of Trow 1909 vol 1's line starts, mostly unread ditto
    dashes, and an image-read sample of what it changed downstream was as often worse as better:
    a dash laid too far left had been keeping false run-overs below it from joining, and a line
    off the page was what dropped a pairing failure's composite (leaf 681). Words the layer read
    keep their boxes exactly."""
    toks = text.split()
    if not words or not toks:
        return []
    ws = sorted(words, key=lambda w: w[0])
    m = len(toks)
    pair = pair_words([norm(w[5]) for w in ws], [norm(t) for t in toks])
    # a token far taller than the line's words (a blot, or a rule tesseract read with the line:
    # "mr Walter 721" Minette da -" stood three rows tall on Trow 1917 leaf 688) takes the line's
    # height, or the survey drops the whole line as large type
    hs = sorted(w[3] - w[1] for w in ws)
    h_mid = hs[len(hs) // 2]
    fit = [w for w in ws if w[3] - w[1] <= TALL * h_mid] or ws
    y0, y1 = min(w[1] for w in fit), max(w[3] for w in fit)
    cw = sorted((w[2] - w[0]) / max(len(w[5]), 1) for w in ws)[len(ws) // 2]
    out, j = [], 0
    while j < m:
        if j in pair:
            w = ws[pair[j]]
            box = w[:4] if w[3] - w[1] <= TALL * h_mid else [w[0], y0, w[2], y1]
            out.append([*box, max(w[4], conf), toks[j]])
            j += 1
            continue
        k = j
        while k < m and k not in pair:
            k += 1
        run = toks[j:k]
        need = cw * (sum(len(t) for t in run) + len(run))
        prev = ws[pair[j - 1]] if j > 0 else None
        nxt = ws[pair[k]] if k < m else None
        left = prev[2] + cw / 2 if prev else (nxt[0] - need if nxt else ws[0][0])
        if not prev and nxt and pair[k] > 0:
            # the OCR read words before the first one it shares with the model, too garbled to
            # pair: the line starts where they do. Laid out leftwards from the anchor instead, a
            # long name over ABBYY's "i !^U«S-£has-" (Lain 1897 leaf 45, "Allenburg Chas.") began
            # 140 px left of its column's margin, and the joiner glued three entries together
            left = ws[0][0]
        elif (not prev and nxt and left_edge is not None and left < left_edge and char_w
              and not DITTO_OPEN.match(run[0])
              and char_w * (sum(len(t) for t in run) + len(run)) <= (nxt[0] - left_edge) * (1 + ROOM_SLACK) + char_w):
            # ...and a run that would start left of its column's tile begins at the tile's edge,
            # where it fits there at the page's char_w (PIPELINE #32 (c)), so a name the layer never
            # read does not run off the page. A run that would not fit is not this line's text, and
            # a ditto dash belongs outside the column, so both are left as they were.
            left = left_edge
        right = nxt[0] - cw / 2 if nxt else max(left + need, ws[-1][2] if not prev else left + need)
        if limit and not nxt and right > limit:
            # words tesseract never read, run on past its last: kept inside the column's tile,
            # or the line reads wider than the column and the survey drops it as a banner
            right = max(limit, left + 4 * len(run))
        right = max(right, left + 4)
        total, x = sum(len(t) + 1 for t in run), left
        for t in run:
            nx = x + (right - left) * (len(t) + 1) / total
            out.append([round(x), y0, max(round(x) + 1, round(nx - cw / 2)), y1, conf, t])
            x = nx
        j = k
    return out


def synth_line(text: str, above, below, x0: int, char_w: float, line_h: int, conf: int) -> list:
    """Word boxes for a line the model read and tesseract did not: under the line above (or
    over the line below), at the column's margin, each word as wide as its characters."""
    if above is not None:
        top = above[3] + max(2, line_h // 4)
    elif below is not None:
        top = below[1] - line_h - max(2, line_h // 4)
    else:
        top = 0
    out, x = [], x0
    for t in text.split():
        w = max(4, round(char_w * len(t)))
        out.append([round(x), round(top), round(x) + w, round(top) + line_h, conf, t])
        x += w + char_w
    return out


CUT_REACH = 1.0         # a layer word that begins this many characters left of its tile was cut off
CUT_GLUE = 0.3          # ...and one that abuts the next word closer than this is one word with it
CUT_SPACE = 2.0         # ...and none is the line's that sits further than this from the words the tile showed


def uncut(row: dict, tile_x0: int, char_w: float, film: bool = False) -> bool:
    """A printed line the column's tile cut into: the layer's words that begin left of the tile,
    pasted back over the model's reading of their stubs (PIPELINE #35 (6a)). The column rule set
    Trow 1909 vol 1 leaf 479's c0 tiles at x 265 and the column's text at 205, so LightOn saw the
    tail of each `—Wm` and read `n` (`n H h 70 W 55th`), and `—Willard` as `llard`; 88 such tiles
    in the damaged tier, where the layer read the whole word. The model's tokens before its first
    one paired with a word the tile showed are the stubs; they become the layer's words that began
    outside it (one with the next where the layer split them at no space: `—w alter`). True where
    the row changed. Not a mark row, nor where the stubs are more tokens than the words outside."""
    if row.get("mark") or not row.get("words") or not char_w:
        return False
    ws = sorted(row["words"], key=lambda w: w[0])
    s = next((i for i, w in enumerate(ws) if w[0] >= tile_x0 - CUT_REACH * char_w), len(ws))
    # cut text runs on into the line; a speck out in the margin is not the line's
    if s == 0 or s == len(ws) or ws[s][0] - ws[s - 1][2] > CUT_SPACE * char_w:
        return False
    # `film`: the microfilm's fresh tesseract, where what lies left of a tile is as often a speck
    # or a garbled stub as a cut word. Re-dumped without these, 2,596 lines gained a speck (`_
    # Grogan Bernard`, `| Thompson Robert`), and a model line read whole gained a stub (`ff
    # Cunningham Edward`) or a dash off a speck glued to the word (`—Jackson Wilber`, printed
    # without). So on film: nothing with no letter or digit comes back, uncut adds no dash (a real
    # one is in the row's words, and dittos() writes it back where the page uses dashes), and a
    # line the model began inside its tile has no stub to replace (PIPELINE #35)
    if film and not any(ch.isalnum() for w in ws[:s] for ch in w[5]):
        return False
    toks = row["text"].split()
    pair = pair_words([norm(w[5]) for w in ws], [norm(t) for t in toks])
    j = next((j for j in sorted(pair) if pair[j] >= s), None)
    if j is None or j > s + 1:
        return False
    # the model saw every word that began outside: its token is as long as the layer's, give or
    # take a letter, and like it (`Isaac` over `—Isaaec`, `Terminal` over `Tarmlnai`). It keeps its
    # reading, and gets back only a ditto dash it could not see
    seen = {pair[t]: t for t in range(j) if t in pair and pair[t] < s}
    if len(seen) == s and all(len(norm(toks[t])) >= len(norm(ws[i][5])) - 1
                              and sim(norm(toks[t]), norm(ws[i][5])) >= PAIR for i, t in seen.items()):
        if not film and DITTO_OPEN.match(ws[0][5]) and not DITTO_OPEN.match(toks[0]):
            row["text"] = f"—{row['text'].lstrip()}"
            return True
        return False
    if film and j == 0:
        return False       # the model began the line inside its tile: no stub to put back over
    out = []
    for i, w in enumerate(ws[:s]):
        if out and w[0] - ws[i - 1][2] < CUT_GLUE * char_w:
            out[-1] += w[5]
        else:
            out.append(w[5])
    # at most one stub a word outside: the model token after it is the line's own (`n J manager`
    # over the layer's `—Wm.` and no `J`)
    k = min(j, s)
    if (k == j and pair[j] == s and ws[s][0] - ws[s - 1][2] < CUT_GLUE * char_w
            and len(re.sub(r"\W", "", out[-1])) <= 2):
        out[-1] += toks[j]
        k += 1
    if DITTO_OPEN.match(toks[0]) and not DITTO_OPEN.match(out[0]):
        out[0] = f"—{out[0]}"                 # the model saw the dash (`—W H` over the layer's `WOM`)
    text = " ".join(out + toks[k:])
    if text == row["text"]:
        return False
    row["text"] = text
    return True


def boxed_lines(rec: dict, tiles: dict) -> list:
    """reocr_volumes.column_lines(keyed=True) read off the staged tiles' own boxes: (column,
    upright top, words) per line piece, each word to the column whose tiles hold it on the page
    turned upright by the tiles' angle. Each column's edges are its tiles' box less the padding
    the staging added, so this is column_lines' own assignment over the columns as they were cut,
    by whichever rule (peaks for the microfilm, a book scan's gutters at its volume's count). The
    import then follows the staging, and cannot disagree with it if a column rule changes.

    -> (column, upright top, words, row): pieces of a column whose middles sit within ROW_SHARE of
    the shorter's height, side by side, share a `row` and come left to right, at the row's top.
    Whether they are one printed line is pair_tile's to decide, from the model's reading; a piece
    a pixel higher than its left neighbour no longer comes before it."""
    from reocr_columns import PAD
    from reocr_volumes import turn
    W = rec["page_size"][0]
    angle = next((v[4] for v in tiles.values() if len(v) > 4), 0.0)
    upright = turn(rec["lines"], angle, rec["page_size"])
    by_col = collections.defaultdict(list)
    for name, box in tiles.items():
        by_col[int(name[1:].split("_")[0])].append(box)
    ks = sorted(by_col)
    pad = int(PAD * W)                        # reocr_columns.tile_boxes padded each column so
    cols = []
    for k in ks:
        x0, x1 = min(b[0] for b in by_col[k]), max(b[2] for b in by_col[k])
        cols.append([x0 + pad if x0 > 0 else x0, x1 - pad if x1 < W else x1])

    def col(u):                               # ...and column_lines' own rule from here on
        mid = (u[0] + u[2]) / 2
        return min(range(len(cols)), key=lambda i: 0 if cols[i][0] <= mid < cols[i][1]
                   else min(abs(mid - cols[i][0]), abs(mid - cols[i][1])))
    pieces = collections.defaultdict(list)
    for ws, us in zip(rec["lines"], upright):
        parts = collections.defaultdict(list)
        for w, u in zip(ws, us):
            parts[ks[col(u)]].append((w, u))
        for k, wu in parts.items():
            box = [min(u[0] for _w, u in wu), min(u[1] for _w, u in wu),
                   max(u[2] for _w, u in wu), max(u[3] for _w, u in wu)]
            pieces[k].append((box, [w for w, _u in wu]))
    out, row = [], 0
    for k, ps in pieces.items():
        rows = []                             # [anchor box, boxes, pieces], by middle
        for box, ws in sorted(ps, key=lambda p: p[0][1] + p[0][3]):
            mid, h = (box[1] + box[3]) / 2, box[3] - box[1]
            for r in rows[-3:]:
                a = r[0]
                lo, hi = sorted((h, a[3] - a[1]))
                if (abs(mid - (a[1] + a[3]) / 2) <= ROW_SHARE * lo and lo >= ROW_HEIGHTS * hi
                        and all(box[0] >= b[2] or box[2] <= b[0] for b in r[1])):
                    r[1].append(box)
                    r[2].append((box, ws))
                    break
            else:
                rows.append([box, [box], [(box, ws)]])
        for r in rows:
            top = min(b[1] for b in r[1])
            out += [(k, top, ws, row) for _b, ws in sorted(r[2], key=lambda p: p[0][0])]
            row += 1
    out.sort(key=lambda kywr: (kywr[0], kywr[1], kywr[3]))   # a row's pieces stay left to right
    return out


def page_rows(rec: dict, tiles: dict, answers: dict, marks: frozenset = frozenset(),
              film: bool = False) -> tuple:
    """A page's paired rows in reading order, dittos decided: (rows, median_h, char_w). `tiles`
    maps a tile name (c0_h0, ...) to its box; `answers` maps it to (model lines, bleed) or to None
    where the model has no answer (that tile keeps tesseract's lines). `marks`: the volume's
    confirmed ditto forms (confirmed_marks)."""
    from reocr_columns import PAD
    keyed = boxed_lines(rec, tiles)
    hs = sorted(w[3] - w[1] for _k, _y, ws, _r in keyed for w in ws)
    median_h = hs[len(hs) // 2] if hs else 30
    widths = sorted((w[2] - w[0]) / max(len(w[5]), 1) for _k, _y, ws, _r in keyed for w in ws if len(w[5]) >= 3)
    char_w = widths[len(widths) // 2] if widths else 0.5 * median_h
    rows = []
    for name in sorted(tiles, key=lambda n: (int(n[1:].split("_")[0]), n)):
        k = int(name[1:].split("_")[0])
        j = int(name.split("_h")[1]) if "_h" in name else None
        cut = tiles.get(f"c{k}_h0", [0, 0, 0, 0])[3]
        mine = [(ws, r) for kk, y, ws, r in keyed if kk == k and (j is None or (j == 0) == (y < cut))]
        tess = [ws for ws, _r in mine]
        got = answers.get(name)
        if got is None:
            rows += [{"text": " ".join(w[5] for w in ws), "words": ws, "source": "tesseract",
                      "x0": tiles[name][0], "x1": tiles[name][2]} for ws in tess]
            continue
        model, bleed = got
        # the column's right edge, the staging's padding off (as boxed_lines takes it)
        x1, pad = tiles[name][2], int(PAD * rec["page_size"][0])
        col_right = x1 - pad if x1 < rec["page_size"][0] else x1
        for r in pair_tile(tess, model, median_h, rows=[r for _ws, r in mine], char_w=char_w,
                           col_right=col_right):
            r["source"] = "bleed" if bleed and r["source"] != "tesseract" else r["source"]
            r["x0"], r["x1"] = tiles[name][0], tiles[name][2]
            if r["source"] != "tesseract" and tiles[name][0] > 0:
                uncut(r, tiles[name][0], char_w, film)
            rows.append(r)
    return dittos(rows, median_h, marks), median_h, char_w


def page_dump(rec: dict, tiles: dict, answers: dict, with_starts: bool = False,
              marks: frozenset = frozenset(), paired: tuple = None, film: bool = False) -> tuple:
    """One re-OCR'd page as a word-dump record's lines: (lines, sources). The page's rows
    (page_rows) put through the post-passes in reading order, then every line's text spread over
    its tesseract words (respell), or given boxes where tesseract never saw it (synth_line).
    `with_starts` adds a third list, each line's `start`: False where the model read the printed
    line as part of the entry above (a run-over), True where a model line begins (`joins`).

    An entry's first printed line sits at its column's margin. Where tesseract missed the line's
    opening (a `"` ditto, a first name), its boxes begin at the first word it did read, and the
    survey's wrap-joiner takes that indent for a run-over and glues the entry onto the one above
    (Trow 1917 leaf 688: "Emmons Addison mgr h3056, 3d av" + '" Alice L tchr P S h347 W23d', and
    a run of three `"` entries joined into one wide line the filters then dropped as a banner).
    So an entry start, by the model's reading, whose first word tesseract never read, within
    MARGIN_REACH characters of its column's margin, begins at the margin. A line whose first word
    tesseract read keeps its place, so a real run-over still joins, even one the model wrote as a
    line of its own.

    The margin is local: the 20th percentile of where the column's entry starts begin, among those
    within MARGIN_SPAN line heights of the line. A column's edge drifts down a skewed page (Trow
    1917 leaf 688, a camera frame: x 196 at the top, 122 at the foot), and one margin for the
    whole column (146) put the top's pulled starts 50 px into blank paper, left of the starts
    tesseract read at 196, which then looked indented and were joined on as run-overs.

    `paired`: page_rows' result for `rec`, where the caller has it already (better_layer)."""
    rows, median_h, char_w = paired or page_rows(rec, tiles, answers, marks, film)
    texts = post([r["text"] for r in rows])
    built = []
    for i, (r, text) in enumerate(zip(rows, texts)):
        conf = CONF_BLEED if r["source"] == "bleed" else CONF_MODEL
        if r["source"] == "tesseract":
            ws = respell(r["words"], text, 0) if text != r["text"] else r["words"]
        elif r["words"]:
            ws = respell(r["words"], text, conf, r.get("x1", 0), char_w, r.get("x0"))
            # normal-width letters in boxes far taller than the page's lines: tesseract boxed
            # several printed rows as one (Trow 1917 leaf 688: three lines ~70 px against 22),
            # and the survey drops the line as large type. Large type is wide too, and is left
            h = max(w[3] for w in ws) - min(w[1] for w in ws) if ws else 0
            chars = sum(len(w[5]) for w in ws)
            span = max(w[2] for w in ws) - min(w[0] for w in ws) if ws else 0
            if h > TALL * median_h and chars and span / chars <= TALL * char_w:
                mid_y = (max(w[3] for w in ws) + min(w[1] for w in ws)) / 2
                y0, y1 = int(mid_y - median_h / 2), int(mid_y + median_h / 2)
                ws = [[w[0], y0, w[2], y1, *w[4:]] for w in ws]
        else:
            above = next((_box(rows[q]["words"]) for q in range(i - 1, -1, -1) if rows[q]["words"]), None)
            below = next((_box(rows[q]["words"]) for q in range(i + 1, len(rows)) if rows[q]["words"]), None)
            ws = synth_line(text, above, below, r["x0"] + int(0.01 * rec["page_size"][0]), char_w,
                            int(median_h), conf)
        built.append((r, ws))
    begins = collections.defaultdict(list)
    for r, ws in built:
        if ws and r.get("start") and r["source"] != "tesseract":
            begins[r["x0"]].append((min(w[1] for w in ws), min(w[0] for w in ws), r["source"]))

    def margin(x0, top, measured=False):
        # measured: only starts whose place the layer read, not a model-only line's synth_line
        # box at the tile's edge (Brooklyn 1905's banner ad atop every page, x 30, put the
        # margin there for the page's first entries)
        near = sorted(x for y, x, src in begins.get(x0, ()) if abs(y - top) <= MARGIN_SPAN * median_h
                      and not (measured and src == "model-only"))
        return near[len(near) // 5] if len(near) >= 5 else None
    lines, sources, starts = [], [], []
    for r, ws in built:
        if not ws:
            continue
        m = margin(r["x0"], min(w[1] for w in ws)) if r.get("start") and r["source"] != "tesseract" else None
        if m is not None:
            first = min(range(len(ws)), key=lambda q: ws[q][0])
            # only where tesseract missed the line's opening: a first word it read sits where the
            # print starts, and a run-over LightOn wrote as a line of its own ("Brunt",
            # "derbilt av.", Smith 1855) keeps the indent that joins it to its entry
            read = {(w[0], w[2]) for w in r["words"]}
            x = ws[first][0]
            pull = (x, ws[first][2]) not in read and m < x <= m + MARGIN_REACH * char_w
            # ...and a ditto line, which is always an entry's start, whose first word respell hung
            # on a word the layer read as something else, mid-line. Where the layer caught only
            # the line's tail (Trow 1909 vol 1 leaf 97: "—Kate B h 733 Prospect av" over
            # tesseract's "Too Bruspect_av", x 1519 against a margin of 1321) the line looked
            # indented, and the joiner glued it onto the entry above (PIPELINE #32 (a)). Only
            # ditto lines: widening this to any entry-like opening also moved centred ads and a
            # quarter of a Trow part's lines (2026-10-24). By where the layer's word begins,
            # since respell may share one layer box among several model words.
            said = {w[0]: w[5] for w in r["words"]}.get(x)
            if (not pull and said is not None and DITTO_OPEN.match(ws[first][5])
                    and sim(norm(said), norm(ws[first][5])) < PAIR):
                m2 = margin(r["x0"], min(w[1] for w in ws), measured=True)
                if m2 is not None and m2 + MISSED * char_w <= x <= m2 + MARGIN_FAR * char_w:
                    pull, m = True, m2
            if pull:
                ws = [list(w) for w in ws]
                ws[first][0] = int(m)
        lines.append(ws)
        sources.append(r["source"])
        starts.append(bool(r.get("start")))
    return (lines, sources, starts) if with_starts else (lines, sources)


def _box(words: list):
    return [min(w[0] for w in words), min(w[1] for w in words), max(w[2] for w in words),
            max(w[3] for w in words)]


_RECORDS = {}


def page_record(page_dir: Path, vol: str, stem: str) -> dict:
    """A page's word layer: <page_dir>/<vol>/<stem>.json, or the page's line of
    <page_dir>/<vol>.records.jsonl.gz, the one-file-a-volume form a Torch-staged book scan ships
    (data_prep/reocr_books.py records: ~100k pages need not be ~100k files on the Mac)."""
    f = page_dir / f"{vol}.records.jsonl.gz"
    if f.exists():
        if f not in _RECORDS:
            import gzip
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                _RECORDS[f] = {f"{vol}_{r['leaf']:04d}": r for r in map(json.loads, fh)}
        return _RECORDS[f][stem]
    return json.loads((page_dir / vol / f"{stem}.json").read_text(encoding="utf-8"))


ALT_GAIN = 0.05         # the second word layer is taken where it pairs this share more of a page's
ALT_MIN = 5             # ...rows (and at least this many) than the first


def better_layer(rec: dict, alt: dict, tiles: dict, answers: dict, marks: frozenset) -> tuple:
    """(record, its page_rows or None): the page record whose words pair more of the model's
    lines, and the pairing it was judged by, so page_dump need not pair the page again (PIPELINE
    #31: the tesseract-layer volumes paired each page three times). `rec` unless `alt` leaves
    ALT_MIN lines and ALT_GAIN of the page fewer `model-only`. A model-only line has no OCR words
    under it, so it is given boxes under its neighbour (synth_line): no indent for the joiner, and
    a crop that is not the line. On a book scan whose IA OCR failed page by page (Trow 1907 p3,
    2026-10-21: 243 IA words on leaf 167 against ~400 printed entries), IA's words left 69,270 of
    the volume's lines model-only, and fresh tesseract is the layer there. Where IA covers the page
    it stays, since on the pilot it paired as well as tesseract and read slightly better (83.6% of
    gold entries exact against 82.8%)."""
    if not alt.get("lines"):
        return rec, None
    pa = page_rows(rec, tiles, answers, marks) if rec.get("lines") else None
    pb = page_rows(alt, tiles, answers, marks)
    if pa is None:
        return alt, pb
    a, b = (sum(x["source"] == "model-only" for x in p[0]) for p in (pa, pb))
    return (alt, pb) if b < a - max(ALT_MIN, ALT_GAIN * len(pa[0])) else (rec, pa)


def dump(args) -> int:
    """Swap the re-OCR into a volume's word dump. IA's dump is kept as <id>_words.ia.jsonl.gz
    (once; it is always the source of the leaves not re-read), and <id>_words.jsonl.gz becomes
    IA's records with every re-OCR'd leaf's lines replaced: tesseract's word boxes carrying the
    model's text, model-only lines given boxes, a tile without an answer kept as tesseract read
    it. Each replaced record gains "ocr", per-line "sources" (model / tesseract / model-only
    / bleed, a bleed_retry tile's line) and per-line "cont" (1 where the model read the printed
    line as part of the entry above -- what the survey's wrap-joiner joins on, PIPELINE #28);
    consumers that read only "lines" are unaffected. The sidecar gains a `reocr` block. Then
    `survey_harvest.py --rederive --ids <id>` and `survey_derive.py` re-read the volume from it."""
    import gzip
    root = Path(args.root).resolve()
    page_dir = Path(getattr(args, "page_dir", None) or DATA / "reocr").resolve()
    alt_dir = Path(args.alt_page_dir).resolve() if getattr(args, "alt_page_dir", None) else None
    boxes = json.loads((root / "boxes.json").read_text(encoding="utf-8"))
    pages = collections.defaultdict(dict)
    for key, entry in boxes.items():
        vol, fname = key.split("/")
        stem, name = fname[:-4].rsplit("_c", 1)
        pages[(vol, stem)][f"c{name}"] = entry
    vols = sorted({v for v, _s in pages} if not args.ids else set(args.ids.split(",")))
    survey_ocr = Path(args.out_dir).resolve() if args.out_dir else DATA / "survey_ocr"
    survey_ocr.mkdir(parents=True, exist_ok=True)
    for vol in vols:
        src = DATA / "survey_ocr" / f"{vol}_words.ia.jsonl.gz"
        if not src.exists():
            src = DATA / "survey_ocr" / f"{vol}_words.jsonl.gz"
        dst = survey_ocr / f"{vol}_words.jsonl.gz"
        stats = collections.Counter()
        replaced = {}
        marks = confirmed_marks(vol)
        layers = collections.Counter()
        for (v, stem), tiles in pages.items():
            if v != vol:
                continue
            rec = page_record(page_dir, vol, stem)
            alt_f = alt_dir / vol / f"{stem}.json" if alt_dir else None
            if not rec["lines"] and not (alt_f and alt_f.exists()):
                continue
            answers = {}
            for name in tiles:
                base = root / vol / f"{stem}_{name}"
                slug = tile_slug(base, args.slug, getattr(args, "prefer", None))
                figure = figure_only(base, slug)
                lines = None if figure else model_lines(base, slug, False)
                stats["tiles_figure"] += figure
                meta_f = base.with_name(f"{base.name}_{slug}.meta.json")
                meta = json.loads(meta_f.read_text(encoding="utf-8")) if meta_f.exists() else {}
                answers[name] = None if lines is None else (lines, bool(meta.get("bleed_retry")))
                stats["tiles"] += 1
                stats["tiles_preferred"] += slug != args.slug
                stats["tiles_answered"] += lines is not None
                stats["bleed_retry"] += bool(meta.get("bleed_retry"))
                stats["loop_truncated"] += bool(meta.get("loop_truncated"))
                stats["table_mode"] += bool(meta.get("table_mode"))
            paired = None
            if alt_f and alt_f.exists():
                rec, paired = better_layer(rec, json.loads(alt_f.read_text(encoding="utf-8")),
                                           tiles, answers, marks)
            lines, sources, starts = page_dump(rec, tiles, answers, with_starts=True, marks=marks,
                                               paired=paired, film=args.film)
            # 1 only where the MODEL read the line as part of the entry above. A tesseract line
            # (a tile with no answer, or one the model skipped) carries no start flag and no
            # reading either, so it is 0: the joiner keeps the indent rule for it.
            cont = [0 if st or src == "tesseract" else 1 for st, src in zip(starts, sources)]
            # the word layer: the microfilm's tesseract cache, or IA's own words (reocr_books.py)
            layer = "tesseract-5.5 merge" if rec.get("engine", "tesseract").startswith("tesseract") \
                else rec["engine"]
            layers[layer] += 1
            replaced[rec["leaf"]] = (lines, sources, cont, rec["page_size"], layer)
            stats["pages"] += 1
            stats["lines_runover"] += sum(cont)
            stats.update(f"lines_{s}" for s in sources)
        if not replaced:
            print(f"{vol}: no re-OCR'd pages under {root}", file=sys.stderr)
            continue
        tmp = dst.with_name(dst.name + ".tmp")
        with gzip.open(src, "rt", encoding="utf-8") as fh, gzip.open(tmp, "wt", encoding="utf-8") as out:
            for line in fh:
                r = json.loads(line)
                if r["leaf"] in replaced:
                    lines, sources, cont, size, layer = replaced[r["leaf"]]
                    r.update(lines=lines, sources=sources, cont=cont, page_size=size,
                             chars=sum(len(w[5]) for ws in lines for w in ws),
                             ocr=f"reocr: {layer} + {args.slug}"
                                 + (f" / {args.prefer}" if getattr(args, "prefer", None) else ""))
                    stats["leaves_replaced"] += 1
                out.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
        if args.out_dir is None and src.name.endswith("_words.jsonl.gz"):
            src.rename(src.with_name(f"{vol}_words.ia.jsonl.gz"))   # keep IA's, once
        tmp.rename(dst)
        if args.out_dir is None:
            side = HERE / "survey" / f"ia_{vol}.json"
            doc = json.loads(side.read_text(encoding="utf-8"))
            doc["reocr"] = {"engine": f"{' / '.join(sorted(layers))} + {args.slug}"
                                      + (f" / {args.prefer}" if getattr(args, "prefer", None) else ""),
                            "root": str(root.relative_to(REPO)),
                            "ia_dump": f"data/survey_ocr/{vol}_words.ia.jsonl.gz", **dict(stats),
                            "layers": dict(layers), **({"film": True} if args.film else {}),
                            "dumped": __import__("datetime").date.today().isoformat()}
            side.write_text(json.dumps(doc, indent=1), encoding="utf-8")
        print(f"{vol}: {stats['leaves_replaced']} leaves replaced ({stats['tiles_answered']}/"
              f"{stats['tiles']} tiles answered; lines: {stats['lines_model']} model, "
              f"{stats['lines_tesseract']} tesseract, {stats['lines_model-only']} model-only, "
              f"{stats['lines_bleed']} bleed) -> {dst.relative_to(REPO) if dst.is_relative_to(REPO) else dst}",
              file=sys.stderr)
        if len(layers) > 1 or alt_dir:
            print(f"    word layer by page: {dict(layers)}", file=sys.stderr)
        # Per volume, as historical-ocr-eval asked of the full run (2026-10-15): bleed-through
        # clusters by volume, and a table-mode rate far above the bench's (10 of 138 tiles; 4 of
        # 188 on the screen pages) would mean a layout no one has looked at.
        n = max(stats["tiles_answered"], 1)
        looped, table = stats["bleed_retry"] + stats["loop_truncated"], stats["table_mode"]
        warn = looped > LOOP_LOOK * n or table > TABLE_LOOK * n
        print(f"    looped {looped} ({stats['bleed_retry']} bleed-retried, {stats['loop_truncated']} "
              f"truncated), table mode {table} of {n} tiles, {stats['tiles_figure']} figure-only "
              f"(the layer's words)"
              + (f", {stats['tiles_preferred']} read as {args.prefer}" if getattr(args, "prefer", None) else "")
              + ("  <- look at this volume's pages" if warn else ""), file=sys.stderr)
    return 0


def joins(args) -> int:
    """How the survey's wrap-joiner treats the re-OCR'd pages' run-overs, judged by the model's
    reading (PIPELINE #28). Each printed line the model read as part of the entry above is a
    run-over; one a model line begins with is a start. join_wraps' rule is applied at the
    volume's own threshold (the sidecar's wrap_calibration.indent_ratio, else 3.0). Per volume:
    run-overs joined and left apart (and how many of those sit between 1.5 line heights and the
    threshold), and starts glued onto the line above.

    The labels are the model's, not gold. It mirrors join_wraps with the deep-indent gate off and
    WITHOUT `cont`, on the dump's lines as `page_dump` writes them: before the derive's side-band
    strip and column split, which seldom touch a re-OCR'd page (its lines are cut per column).

    Since 2026-10-16 the survey's joiner takes `cont`, so this is the BEFORE picture -- what the
    indent alone did, which is the table in PIPELINE #28 -- and it is kept that way on purpose.
    Run against the new joiner it would be circular, both sides being the model's reading. Judge
    that change on gold."""
    import statistics
    from ia_volume_to_jsonl import OVERLAP_FRAC, VGAP_RATIO, words_to_lines
    root = Path(args.root).resolve()
    page_dir = Path(args.page_dir).resolve()
    boxes = json.loads((root / "boxes.json").read_text(encoding="utf-8"))
    pages = collections.defaultdict(lambda: collections.defaultdict(dict))
    for key, entry in boxes.items():
        vol, fname = key.split("/")
        stem, name = fname[:-4].rsplit("_c", 1)
        pages[vol][stem][f"c{name}"] = entry
    vols = args.ids.split(",") if args.ids else sorted(v for v in pages if not v.startswith("nypl_"))
    tot = collections.Counter()
    print(f"{'volume':28s} {'ratio':>5s} | {'run-overs joined':>16s} {'apart':>6s} "
          f"{'of which 1.5-ratio':>18s} | {'starts joined':>13s}")
    for vol in vols:
        side = HERE / "survey" / f"ia_{vol}.json"
        doc = json.loads(side.read_text(encoding="utf-8")) if side.exists() else {}
        cal = ((doc.get("harvest") or {}).get("filtered") or {}).get("wrap_calibration") or {}
        ratio = cal.get("indent_ratio", 3.0)
        c = collections.Counter()
        for stem, tiles in sorted(pages[vol].items()):
            rec_f = page_dir / vol / f"{stem}.json"
            rec = json.loads(rec_f.read_text(encoding="utf-8")) if rec_f.exists() else {}
            if not rec.get("lines"):
                continue
            answers = {}
            for name in tiles:
                base = root / vol / f"{stem}_{name}"
                got = model_lines(base, args.slug, False)
                meta_f = base.with_name(f"{base.name}_{args.slug}.meta.json")
                meta = json.loads(meta_f.read_text(encoding="utf-8")) if meta_f.exists() else {}
                answers[name] = None if got is None else (got, bool(meta.get("bleed_retry")))
            lines, sources, starts = page_dump(rec, tiles, answers, with_starts=True,
                                               marks=confirmed_marks(vol))
            raw = words_to_lines(lines)
            if not raw:
                continue
            med_h = statistics.median([b[3] - b[1] for b, _t in raw]) or 1.0
            entry = None                  # the accumulated entry's box, as join_wraps keeps it
            for (box, _t), src, start in zip(raw, sources, starts):
                if entry is not None and 0 < box[1] - entry[1] < VGAP_RATIO * med_h and \
                        min(box[2], entry[2]) - max(box[0], entry[0]) > OVERLAP_FRAC * (box[2] - box[0]):
                    indent = (box[0] - entry[0]) / med_h
                    kind = "tesseract" if src == "tesseract" else "start" if start else "run-over"
                    c[kind, indent > ratio] += 1
                    c["shallow"] += kind == "run-over" and 1.5 <= indent <= ratio
                    if indent > ratio:
                        entry = [min(entry[0], box[0]), entry[1], max(entry[2], box[2]), box[3]]
                        continue
                entry = list(box)
        tot.update(c)
        print(f"{vol:28s} {ratio:5.2f} | {c['run-over', True]:16,d} {c['run-over', False]:6,d} "
              f"{c['shallow']:18,d} | {c['start', True]:13,d}", flush=True)
    print(f"{'TOTAL':28s} {'':5s} | {tot['run-over', True]:16,d} {tot['run-over', False]:6,d} "
          f"{tot['shallow']:18,d} | {tot['start', True]:13,d}")
    return 0


# ---------------------------------------------------------------- the bench (reocr_benchcols)

PLACEHOLDER = re.compile(r"!\[[^\]]*\]\([^)]*\)")
# An entry's printed mark, glued to the name as the page sets it and the gold writes it
# ("*Simmons Aaron", conv #16). LightOn sometimes spaces it ("* Dixon William", "• White Anna" for
# a star, micro_IABROOKLYN_0035 leaf 143 and 0048 leaf 296), and a separate leading "*" is a
# ditto candidate to the survey's gate: on the screen pages it admitted "*" for 0035, which would
# have handed every starred entry the surname above.
MARK_GLUE = re.compile(r"^([*•†‡§✱])\s+(?=[A-Z])")


def demarkdown(text: str) -> list:
    """A Markdown answer as plain lines: placeholders, table rules, tags, heading markers and
    emphasis dropped, table cells joined in order; list markers kept (see below)."""
    out = []
    for t in text.splitlines():
        t = PLACEHOLDER.sub("", t)
        if re.fullmatch(r"\s*\|?\s*:?-{2,}.*", t):
            continue
        t = re.sub(r"<[^>]+>", " ", t)
        t = re.sub(r"^\s*#{1,6}\s+", "", t)
        # No list markers are stripped: LightOn writes 1912 Brooklyn's ditto dash ("same surname
        # as above") as a Markdown bullet, "- LeGrand T h 453 Washn av", but bullets plain lists
        # too, so pair_tile takes the bullet off and dittos() weighs it as evidence. The runner's
        # markdown_to_lines keeps it too.
        t = t.replace("**", "").replace("__", "")
        if "|" in t:
            t = " ".join(c.strip() for c in t.strip().strip("|").split("|"))
        t = MARK_GLUE.sub(r"\1", " ".join(html.unescape(t).split()))
        if t:
            out.append(t)
    return out


def tiles_of(stem: str, page: dict, kind: str) -> list:
    """[(tile path stem, column k, half j or None, cut)] in reading order."""
    ident = stem.rsplit("_", 1)[0]
    out = []
    for c in page["columns"]:
        if kind == "columns":
            out.append((BENCH / "columns" / ident / f"{stem}_c{c['k']}", c["k"], None, c["cut"]))
        else:
            out += [(BENCH / "halves" / ident / f"{stem}_c{c['k']}_h{j}", c["k"], j, c["cut"])
                    for j in (0, 1)]
    return out


_RUNNER = None


def runner():
    """hpc/lightonocr_tiles.py as a module: its to_lines is how an answer becomes lines."""
    global _RUNNER
    if _RUNNER is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("lightonocr_tiles", REPO / "hpc" / "lightonocr_tiles.py")
        _RUNNER = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_RUNNER)
    return _RUNNER


FIGURE = re.compile(r"<figure.*?(?:</figure>|$)", re.S)


def figure_only(path_stem: Path, slug: str) -> bool:
    """LightOn sometimes describes a tile instead of reading it: "<figure> ### Figure – Bank of New
    York Organized 1839 *Type: other* The image is a list of names and addresses ... such as "Marie
    Mrs midwife r40 Macdougal," ..." (Trow 1915 leaf 1467). The entries are in it, but as one
    quoted paragraph under an invented caption. 1,018 of the 1,019 such answers in the first and
    abbyy8-clean tiers hold nothing outside the figure (the other a folio and a heading scrap):
    537 of the first read's 198,874 tiles, 182 of the 41,904 table tiles re-read with tables banned,
    178 of the 14 BPL volumes' 50,792 (round 11, 2026-10-30). Such a tile has no reading: the dump
    takes the first answer under --prefer, else the layer's words, as for an EMPTY tile."""
    f = path_stem.with_name(f"{path_stem.name}_{slug}.raw.txt")
    if "lightonocr" not in slug or not f.exists():
        return False
    raw = f.read_text(encoding="utf-8")
    return "<figure" in raw and sum(1 for t in FIGURE.sub("", raw).splitlines() if t.strip()) < 3


def tile_slug(path_stem: Path, slug: str, prefer: str | None) -> str:
    """Whose answer a tile takes: `prefer`'s where it has a finished one (its .txt), else `slug`'s.
    The table re-read (PIPELINE #32 (b) 5c, 2026-10-29) answers only the tiles LightOn first read
    as a table, under `-vllm-notables`; every other tile keeps its first answer. An EMPTY re-read
    (meta, no .txt) falls back to the first answer rather than to the layer's words. So does a
    re-read that is a figure description (figure_only), or one that stopped short, under half the
    first answer's characters: 56 of round 11's 41,904 (1879BPL leaf 508 read 2 entries of 28,
    1885BPL leaf 29 only the ad banner above them)."""
    if prefer:
        got = path_stem.with_name(f"{path_stem.name}_{prefer}.txt")
        first = path_stem.with_name(f"{path_stem.name}_{slug}.txt")
        if got.exists() and not figure_only(path_stem, prefer) and not (
                first.exists() and 2 * len(got.read_text(encoding="utf-8"))
                < len(first.read_text(encoding="utf-8"))):
            return prefer
    return slug


def model_lines(path_stem: Path, slug: str, raw: bool):
    """A tile's answer as lines, or None where there is none. `raw`: Churro's raw XML. Otherwise
    the .txt marks a finished tile (the runner writes none for one that ran out of clock), and a
    LightOn answer is flattened again from its .raw.txt by the runner's own to_lines, so a fix
    there (the HTML tables, 2026-10-14) reaches answers already made without a rerun. The .raw.txt
    is what the runner flattened: a bleed retry's answer, or a looped one already cut back."""
    f = path_stem.with_name(f"{path_stem.name}_{slug}.raw.txt" if raw else f"{path_stem.name}_{slug}.txt")
    if not f.exists():
        return None
    text = f.read_text(encoding="utf-8")
    if raw:
        from reocr_bench import body_lines
        return body_lines(text)
    raw_f = path_stem.with_name(f"{path_stem.name}_{slug}.raw.txt")
    if "lightonocr" in slug and raw_f.exists():
        text = "\n".join(runner().to_lines(raw_f.read_text(encoding="utf-8"))[0])
    return demarkdown(text)


def bench(args) -> int:
    """Pair a slug's per-tile answers with the bench pages' tesseract lines; also writes the
    plain tesseract run (column-cut, reading order) the pairing starts from."""
    from reocr_volumes import column_lines
    manifest = json.loads((BENCH / "manifest.json").read_text(encoding="utf-8"))
    page_runs = {}
    if args.kind == "page":
        from reocr_bench import load_candidate
        page_runs = load_candidate(RUNS / f"{args.slug}.jsonl")
    paired, plain, marks, sources = [], [], 0, collections.Counter()
    for stem, page in sorted(manifest.items()):
        vol, leaf = stem.rsplit("_", 1)
        rec = json.loads((BENCH / "pages" / vol / f"{stem}.json").read_text(encoding="utf-8"))
        if not rec["lines"]:
            continue
        size = rec["page_size"]
        keyed = column_lines(rec["lines"], size, keyed=True)
        hs = sorted(w[3] - w[1] for _k, _y, ws in keyed for w in ws)
        median_h = hs[len(hs) // 2]
        plain.append({"volume": vol, "leaf": int(leaf),
                      "lines": [" ".join(w[5] for w in ws) for _k, _y, ws in keyed]})
        if args.kind == "page":
            got = page_runs.get((vol, int(leaf)))
            if got is None:
                continue
            tiles = [([ws for _k, _y, ws in keyed], got["lines"])]
        else:
            tiles = []
            for tstem, k, j, cut in tiles_of(stem, page, args.kind):
                lines = model_lines(tstem, args.slug, args.raw)
                if lines is None:
                    tiles = None
                    break
                tess = [ws for kk, y, ws in keyed if kk == k and
                        (j is None or (j == 0) == (y < cut))]
                tiles.append((tess, lines))
            if tiles is None:
                continue
        rows = dittos([r for tess, lines in tiles
                       for r in pair_tile(tess, lines, median_h, model_marks=args.raw)], median_h)
        marks += sum(r["mark"] for r in rows)
        sources.update(r["source"] for r in rows)
        paired.append({"volume": vol, "leaf": int(leaf), "lines": [r["text"] for r in rows],
                       "boxes": [[min(w[0] for w in r["words"]), min(w[1] for w in r["words"]),
                                  max(w[2] for w in r["words"]), max(w[3] for w in r["words"])]
                                 if r["words"] else None for r in rows],
                       "sources": [r["source"] for r in rows]})
    name = f"{args.slug}-{args.kind}-paired"
    RUNS.mkdir(parents=True, exist_ok=True)
    (RUNS / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in paired), encoding="utf-8")
    (RUNS / "tesseract-benchcols.jsonl").write_text("".join(json.dumps(r) + "\n" for r in plain),
                                                   encoding="utf-8")
    print(f"{len(paired)} pages -> data/reocr_runs/{name}.jsonl; lines by source {dict(sources)}; "
          f"{marks} E marks written", file=sys.stderr)
    return 0


def screen(args) -> int:
    """No-gold checks of a model's answers on staged half tiles (reocr_columns.py stage --tiles
    halves --out <root>), per tile against tesseract's lines in the same tile: lines and
    characters, empty/looped/timed-out tiles, Markdown or table output, lines run together into
    paragraphs, and what the pairing leaves unmatched. The 39 deferred volumes are none of the
    bench's, so this is the model's first look at their layouts (1820s single columns, 1912)."""
    root = Path(args.root).resolve()
    page_dir = Path(getattr(args, "page_dir", None) or DATA / "reocr").resolve()
    boxes = json.loads((root / "boxes.json").read_text(encoding="utf-8"))
    pages = collections.defaultdict(dict)
    for key, entry in boxes.items():
        vol, fname = key.split("/")
        stem, name = fname[:-4].rsplit("_c", 1)
        pages[(vol, stem)][f"c{name}"] = entry
    tiles, by_vol = [], collections.defaultdict(list)
    for (vol, stem), named in sorted(pages.items()):
        rec = json.loads((page_dir / vol / f"{stem}.json").read_text(encoding="utf-8"))
        keyed = boxed_lines(rec, named)
        hs = sorted(w[3] - w[1] for _k, _y, ws, _r in keyed for w in ws)
        median_h = hs[len(hs) // 2] if hs else 1
        for name in sorted(named):
            k, j = int(name[1:].split("_h")[0]), int(name.split("_h")[1])
            cut = named.get(f"c{k}_h0", [0, 0, 0, 0])[3]
            mine = [(ws, r) for kk, y, ws, r in keyed if kk == k and (j == 0) == (y < cut)]
            tess = [ws for ws, _r in mine]
            base = root / vol / f"{stem}_{name}"
            meta_f = base.with_name(f"{base.name}_{args.slug}.meta.json")
            meta = json.loads(meta_f.read_text(encoding="utf-8")) if meta_f.exists() else {}
            raw_f = base.with_name(f"{base.name}_{args.slug}.raw.txt")
            raw = raw_f.read_text(encoding="utf-8") if raw_f.exists() else ""
            model = model_lines(base, args.slug, False)
            t_lines = [" ".join(w[5] for w in ws) for ws in tess]
            t_chars = sum(len(t) for t in t_lines)
            row = {"tile": f"{stem}_{name}", "volume": vol, "tess_lines": len(t_lines),
                   "looped": bool(meta.get("looped")), "timed_out": bool(meta.get("timed_out")),
                   "missing": model is None}
            if model is not None:
                pr = pair_tile(tess, model, median_h, rows=[r for _ws, r in mine])
                src = collections.Counter(r["source"] for r in pr)
                m_chars = sum(len(t) for t in model)
                t_med = sorted(len(t) for t in t_lines)[len(t_lines) // 2] if t_lines else 0
                row.update(model_lines=len(model), line_ratio=len(model) / max(len(t_lines), 1),
                           char_ratio=m_chars / max(t_chars, 1), empty=not model,
                           markdown=bool(re.search(r"^\s*(#|\||[-*] |\*\*)", raw, re.M)),
                           paragraphs=sum(len(t) > 3 * max(t_med, 20) for t in model),
                           tess_unpaired=src["tesseract"] / max(len(t_lines), 1),
                           model_only=src["model-only"])
            tiles.append(row)
            by_vol[vol].append(row)
    print(f"{len(tiles)} tiles on {len(pages)} pages in {len(by_vol)} volumes")
    print(f"{'volume':28s} {'tiles':>5s} {'lines/tess':>10s} {'chars/tess':>10s} {'unpaired':>8s} flags")
    flagged = 0
    for vol, rows in sorted(by_vol.items()):
        done = [r for r in rows if not r["missing"]]
        if not done:
            print(f"{vol:28s} {len(rows):5d}   (no answers)")
            continue
        lr = sorted(r["line_ratio"] for r in done)[len(done) // 2]
        cr = sorted(r["char_ratio"] for r in done)[len(done) // 2]
        un = sum(r["tess_unpaired"] for r in done) / len(done)
        flags = [f"{n} {what}" for what, n in (
            ("empty", sum(r["empty"] for r in done)), ("looped", sum(r["looped"] for r in rows)),
            ("timed out", sum(r["timed_out"] for r in rows)), ("markdown", sum(r["markdown"] for r in done)),
            ("paragraph lines", sum(r["paragraphs"] for r in done)),
            ("low chars", sum(r["char_ratio"] < 0.7 for r in done)),
            ("high chars", sum(r["char_ratio"] > 1.3 for r in done))) if n]
        flagged += bool(flags)
        print(f"{vol:28s} {len(rows):5d} {lr:10.2f} {cr:10.2f} {un:8.1%} {', '.join(flags)}")
    (DATA / "reocr_runs").mkdir(parents=True, exist_ok=True)
    out = DATA / "reocr_runs" / f"screen-{args.slug}.json"
    out.write_text(json.dumps(tiles, indent=0) + "\n", encoding="utf-8")
    print(f"{flagged} volumes flagged; per tile -> {out.relative_to(REPO)}")
    return 0


def joined(lines: list, reference: list) -> list:
    """Candidate lines joined into entries the way the references are (see SCORING above)."""
    refs = [norm(canon(r)) for r in reference]
    exact, memo = set(refs), {}

    def best(t):
        """The best similarity of t to any reference, memoised; references whose upper bound
        cannot beat the best so far are skipped (seq2 is fixed, so difflib caches its index)."""
        n = norm(canon(t))
        if n not in memo:
            top = 1.0 if n in exact else 0.0
            if top < 1.0 and n:
                m = difflib.SequenceMatcher(None, autojunk=False)
                m.set_seq2(n)
                for r in refs:
                    m.set_seq1(r)
                    if m.real_quick_ratio() > top and m.quick_ratio() > top:
                        top = max(top, m.ratio())
            memo[n] = top
        return memo[n]
    out, i = [], 0
    while i < len(lines):
        cur, score_ = lines[i], best(lines[i])
        while i + 1 < len(lines):
            nxt = lines[i + 1]
            merged = joint([cur, nxt])
            s = best(merged)
            if s >= CLOSE and s > score_ and s > best(nxt):
                cur, score_, i = merged, s, i + 1
            else:
                break
        out.append(cur)
        i += 1
    return out


def entry_score(candidate: list, reference: list) -> dict:
    """reocr_bench.page_score on entries: E marks canonical, run-overs joined. Plus per-line
    exactness (for paired comparisons) and E-mark recall and precision against the reference."""
    from reocr_bench import page_score
    ref = [canon(r) for r in reference]
    cand = joined([canon(c) for c in candidate], ref)
    s = page_score(cand, ref)
    cset = {norm(c) for c in cand}
    s["exact_lines"] = {norm(r): norm(r) in cset for r in ref if eligible(norm(r))}
    rmark = [r for r in ref if r.startswith("E ")]
    cn = [norm(c) for c in cand]
    hit = 0
    for r in rmark:
        nr = norm(r)
        j = max(range(len(cn)), key=lambda i: sim(nr, cn[i]), default=None)
        hit += j is not None and sim(nr, cn[j]) >= CLOSE and cand[j].startswith("E ")
    s["marks"] = (hit, len(rmark), sum(c.startswith("E ") for c in cand))
    return s


def score(args) -> int:
    from reocr_bench import OUT, load_candidate
    bench_pages = {(p["volume"], p["leaf"]): p for p in json.loads(OUT.read_text())["pages"]}
    runs = {n: load_candidate(RUNS / f"{n}.jsonl") for n in args.runs}
    keys = sorted(set.intersection(*(set(r) for r in runs.values())) & set(bench_pages))
    if args.pages:
        want = {(s.rsplit("_", 1)[0], int(s.rsplit("_", 1)[1])) for s in args.pages.split(",")}
        keys = [k for k in keys if k in want]
    print(f"{len(keys)} pages every run covers")
    pooled = {n: collections.defaultdict(lambda: [0, 0, 0]) for n in runs}
    exact = {n: {} for n in runs}
    marks = {n: [0, 0, 0] for n in runs}
    for k in keys:
        p = bench_pages[k]
        for n, run in runs.items():
            for kind in ("book", "gold"):
                ref = p["reference"] if kind == "book" else p["gold"]
                if not ref:
                    continue
                s = entry_score(run[k]["lines"], ref)
                agg = pooled[n][kind]
                agg[0] += s["ref"]
                agg[1] += round(s["exact"] * s["ref"])
                agg[2] += round(s["close"] * s["ref"])
                if kind == "gold":
                    exact[n].update({(k, line): v for line, v in s["exact_lines"].items()})
                else:
                    marks[n] = [a + b for a, b in zip(marks[n], s["marks"])]
    for n in runs:
        b, g, m = pooled[n]["book"], pooled[n]["gold"], marks[n]
        print(f"  {n:38s} book exact {b[1] / max(b[0], 1):6.1%} close {b[2] / max(b[0], 1):6.1%}"
              f" ({b[0]}) | gold exact {g[1] / max(g[0], 1):6.1%} close {g[2] / max(g[0], 1):6.1%}"
              f" ({g[0]}) | E marks {m[0]}/{m[1]} found, {m[2]} written")
    names = list(runs)
    for a, b in itertools.combinations(names, 2):
        both = set(exact[a]) & set(exact[b])
        a_only = sum(exact[a][x] and not exact[b][x] for x in both)
        b_only = sum(exact[b][x] and not exact[a][x] for x in both)
        print(f"  gold, line by line: {a} right where {b} wrong {a_only}; the reverse {b_only}"
              f" (of {len(both)})")
    return 0


def _self_test() -> int:
    # --- mark_continuations: an entry the model broke over two of its own lines ---------------
    # Every case is a real line from the re-OCR bench or the pilot panel. The ones that must NOT
    # be marked are the regressions that sank the grammar-only first version (PIPELINE #28).
    def marks(texts, source="model"):
        rows = [{"text": t, "source": source, "start": True,
                 "bullet": BULLET.match(t) is not None} for t in texts]
        mark_continuations(rows)
        return [i for i, r in enumerate(rows) if not r["start"]]

    assert marks(["Hagerty Francis, carman, h. 3 Union ct.",
                  "Hagerty James, glass, 92 John, N. Y. h. 27", "Hicks",
                  "Hagerty John, blacksmith, 253 Atlantic"]) == [2], \
        "'Hicks' breaks the Hagerty run, so it is a street, not an entry"
    assert marks(["Burke Louise, wid. h. Van Brunt",
                  "Burke Michael, laborer, h. r. Court st. n. Ham-", "ilton av.",
                  "Burns Ann, widow, h 12 Gold"]) == [2], "a hyphen break is a run-over"
    assert marks(["Cook John, lawyer, 111 Nassau",
                  "Cooke Lyman, fancygoods, 60 Broadway, N. Y.", "h. 70 S. Ninth",
                  "Cooley Sam, mason, h 4 Pine"]) == [2], "no entry OPENS with a marker"
    # boyd1890 row 13: the grammar-only rule ate this surname into the entry above
    assert marks(["Hardenbrook Geo, clerk, h 12 Pearl", "Harding James, driver, h 161 Broadway",
                  "Hardy John, mason, h 9 Front"]) == [], "'Harding James' fits the alphabet"
    # lain 1897: its lines trail an E-mark scrap that the tail rule read as a direction, and the
    # merge cascaded through five entries. Every key here ascends, so none may be marked.
    assert marks(['Adamai August, barber, h 399 17th, " E',
                  'Adame Frank, tailor, h 213 Hopkins, " E',
                  'Adami August, grocer, 1660 Atlantic av, " E',
                  "Adams Jos. japanner, h 175 Ten Eyck"]) == [], "the alphabet refuses each one"
    assert marks(["Smith John, carpenter, h. 12 Front",
                  "Jones Mary, widow, h. 14 Front"]) == [], \
        "`[a-z]` under re.I matches capitals: the lower-case test must be its own pattern"
    # a running head ends on the year and an ad slogan on a "C": both read as unfinished entries
    # by grammar alone, and each swallowed the first entry under it until `entry_shaped`
    assert marks(["COLOGNE SPIRIT", "10 AHE\u2014AHR 1896", "Ahearn Wm. printer, h 53 Duffield",
                  "\u201c Wm. (Rev.) h 852 Pacific"]) == [], "page furniture takes no run-over"
    assert not entry_shaped("10 AHE\u2014AHR 1896") and not entry_shaped("MAJOR'S C")
    assert entry_shaped("Ahearn Wm. printer, h 53 Duffield")
    assert marks(["Burke Patrick, butcher, Gold, n. Tillary, h.",
                  "- Smalley Arthur, clerk"]) == [], "the model's own bullet means a new item"
    # an address running down the page: each key falls, so order never refuses and the cap does
    assert marks(["Zane John, mason, h. r. Court st. n.", "Hamilton av. cor.", "Baltic st. n.",
                  "Union pl"]) == [1, 2], "MERGE_MAX caps a run"
    # a line tesseract never read has a synthesised box, so there is no measured indent to join on
    assert marks(["Pell John, mason, h. Court st. n.", "Hamilton av."], "model-only") == []

    tess = ["Eplen Mathias, shoemaker, Graham av. n. Mar-", "shall",
            "Esdaile Joseph M. H. capmaker, 157 Water, N.Y.", "h. 188 S. 6th",
            "Ewing Isaac, mariner, 91 N. 5th", "| ~~ ."]
    model = ["Eplen Mathias, shoemaker, Graham av. n. Marshall",
             "Esdaile Joseph M. H. capmaker, 157 Water, N.Y. h. 188 S. 6th",
             "Ewing Isaac, mariner, 91 N. 5th"]
    assert align(tess, model) == [(0, 2, 0), (2, 4, 1), (4, 5, 2), (5, 6, None)], align(tess, model)
    assert split(model[0], tess[0:2]) == ["Eplen Mathias, shoemaker, Graham av. n. Mar-", "shall"]
    assert split(model[1], tess[2:4]) == ["Esdaile Joseph M. H. capmaker, 157 Water, N.Y.",
                                          "h. 188 S. 6th"]
    assert joint(["n. Mar-", "shall"]) == "n. Marshall"
    w = lambda t, h=48: [0, 0, 10 * len(t), h, 90, t]               # noqa: E731 - a word box
    assert mark_of([w("©", 30), w("Hess"), w("Christian")], 48, "Hess")
    assert mark_of([w("EHess"), w("George")], 48, "Hess")
    assert mark_of([w("&Hess"), w("John")], 48, "Hess")
    assert not mark_of([w("EVANS")], 48, "EVANS"), "a capitalised E name is not a mark"
    assert not mark_of([w("Eplen"), w("Mathias")], 48, "Eplen")
    assert not mark_of([w("E", 48), w("Hess")], 48, "Hess"), "a full-height E is a letter"
    rows = pair_tile([[w("€Hess"), w("George,"), w("capmaker,")]], ["Hess George, capmaker"], 48)
    assert rows[0]["text"] == "E Hess George, capmaker" and rows[0]["mark"]
    # LightOn's glyph for the mark, with or without tesseract's: one "E", never "E £Ford"
    for tess_first in ("EFord", "Ford"):
        rows = pair_tile([[w(tess_first), w("George,"), w("engineer")]], ["£Ford George, engineer"], 48)
        assert rows[0]["text"] == "E Ford George, engineer" and rows[0]["mark"], rows[0]
    rows = pair_tile([[w("FORSTER"), w("JAMES,")]], ["=FORSTER JAMES, feathers"], 48)
    assert rows[0]["text"].startswith("=FORSTER") and not rows[0]["mark"], "not before capitals"
    # ABBYY's two pieces of one printed line (Longworth 1826 leaf 409), then the next entry
    pieces = [[w("Dyckman"), w("William,"), w("shoemaker")], [w("cea>"), w("i>30"), w("Spring")],
              [w("Dyckman"), w("jr."), w("William"), w("N."), w("attor.")]]
    model = ["Dyckman William, shoemaker rear 230 Spring", "Dyckman jr. William N. attor."]
    rows = pair_tile(pieces, model, 48, rows=[0, 0, 1])
    assert [r["text"] for r in rows] == model and len(rows[0]["words"]) == 6, rows
    rows = pair_tile(pieces, model, 48, rows=[0, 1, 2])
    assert rows[0]["text"] != model[0] and len(rows) == 3, "pieces of two rows: still split"
    assert turnovers(["Napier John, merchant, 75 Washington, store 10", "[Cedar-street New-York",
                      "Nassau Whiting Factory"]) == [
        "Napier John, merchant, 75 Washington, store 10 Cedar-street New-York", "",
        "Nassau Whiting Factory"]
    assert turnovers(["Smith J, 27 Pros-", "Antonio, cigars, 15 High", "[pect"]) == [
        "Smith J, 27 Prospect", "Antonio, cigars, 15 High", ""]
    assert canon("EHess John") == "E Hess John" and canon("Ebert John") == "Ebert John"
    assert canon("© Hess John") == "E Hess John"
    assert canon("sBowron Josiah") == "E Bowron Josiah" and canon(".EWittsdeldt M") == "E Wittsdeldt M"
    assert canon("Eplen Mathias") == "Eplen Mathias" and canon("Shute Wm") == "Shute Wm"
    assert strip_mark("E Agar James, h. Pacific") == "Agar James, h. Pacific"
    ref = ["Eplen Mathias, shoemaker, Graham av. n. Marshall"]
    assert joined(tess[0:2], ref) == ["Eplen Mathias, shoemaker, Graham av. n. Marshall"]
    assert joined(["Ewing Isaac, mariner, 91 N. 5th", "Eplen Mathias, shoemaker"],
                  ["Ewing Isaac, mariner, 91 N. 5th", "Eplen Mathias, shoemaker"]) == \
        ["Ewing Isaac, mariner, 91 N. 5th", "Eplen Mathias, shoemaker"], "a standing line is kept"
    assert demarkdown("# HES—HEW\n- **Hess** John, h. 5 Ewen  \n| a | b |\n|---|---|") == \
        ["HES—HEW", "- Hess John, h. 5 Ewen", "a b"], "a bullet is 1912's ditto dash: kept"
    page = ["Fletcher G. merchant 104 Maiden Lane N. Y. h 135", "Fletcher James, grocer Nassau c Pearl [Hicks",
            "Smith Jacob, h. Myrtle av. n. Skill-", "Jones Wm. 86 Prince [man", "Brown A. [col'd] 5 Main",
            "Rogers G. F. fishmonger h 80 Pine-", "Rogers F. carpenter 154 Johnson",
            "Rogers J. builder 90 Classon [apple", "Rogers Joshua, grocer 36 Willoughby [h 98 Jay"]
    assert post(page) == ["Fletcher G. merchant 104 Maiden Lane N. Y. h 135 Hicks",
                          "Fletcher James, grocer Nassau c Pearl", "Smith Jacob, h. Myrtle av. n. Skillman",
                          "Jones Wm. 86 Prince", "Brown A. [col'd] 5 Main",
                          "Rogers G. F. fishmonger h 80 Pineapple", "Rogers F. carpenter 154 Johnson",
                          "Rogers J. builder 90 Classon",
                          "Rogers Joshua, grocer 36 Willoughby [h 98 Jay"], post(page)
    assert fractions("Force Harvey, mason 165½ Jackson") == "Force Harvey, mason 165 1/2 Jackson"
    assert fractions("½ Main") == "½ Main" and fractions("12 ¾ Pearl") == "12 3/4 Pearl"
    w = lambda t, x=100: [x, 0, x + 10 * len(t), 30, 90, t]        # noqa: E731 - a word box
    rows = [{"text": t, "words": [w(f)] if f else [], "start": True, "bullet": b, "mark": False}
            for t, f, b in [("Small Wm h 5 Ewen", "Small", False),
                            ("Smalldone Giacomo carpr h 478 Prest", "Smalidone", True),
                            ("E A cigars 445 DeKalb", "I", True),
                            ("Chas lab h 34 4th", "—Chas", False),
                            ("Smalley Arthur chocolates h 1430 35th", "Smalley", True),
                            ("Thos h 104 Koscko", "“Thins", True),
                            ("Smallman John driver h 1024 Prest", "Smallman", False)]]
    got = [r["text"].split(" ")[0] for r in dittos(rows)]
    assert got == ["Small", "Smalldone", "—", "—", "Smalley", "—", "Smallman"], got
    rows = [{"text": t, "words": [], "start": True, "bullet": True, "mark": False}
            for t in ("Abbott Jane, widow", "Abel John, cartman", "Ackerman Wm, grocer")]
    assert not any(r["ditto"] for r in dittos(rows)), "a bulleted list of heads has no dittos"
    rows = [{"text": t, "words": [w(f), w(t.split()[0], 140)] if f else [w(t.split()[0])],
             "start": True, "bullet": False, "mark": False}
            for t, f in [("Emmons Addison mgr h3056 3d av", None), ("Alice L tchr P S h347 W23d", "ii"),
                         ("Arth B h60 Park av", "ii"), ("Chas bkpr h378 E140th", "n"),
                         ("Dora Mrs h115 Washn pl", "ii"), ("Edw J v-p h New Milford Conn", "ii"),
                         ("Emmott Jas clk", None)]]
    assert not any(r["ditto"] for r in dittos([dict(r) for r in rows])), "no marks: ABBYY's ii is a word"
    got = [r["text"].split(" ")[0] for r in dittos(rows, marks=frozenset({"ii", "n"}))]
    assert got == ["Emmons", '"', '"', '"', '"', '"', "Emmott"], got
    # a dash page's firm run under "American" (Trow 1909 vol 1 leaf 149, tesseract's words): the
    # firms are alphabetical, so the chain took "Rubber" for a head and then "Rug", "Safe",
    # "Safety", "Sales" followed it. The dash tesseract read on each word is the ditto
    rows = [{"text": t, "words": [w(f)], "start": True, "bullet": False, "mark": False}
            for t, f in [("Round Bale Press Co 49 Wall R 417", "Round"), ("Rubber Co 42 Bway R 1200", "—Rubber"),
                         ("Rug Co 310 E 96th", "—Rug"), ("Sabbath Union 203 Bway R 604", "Sabbath"),
                         ("Safe Deposit Co 501 5th av", "—Sate"), ("Safety Appliance Co 210 Centre", "—Satety"),
                         ("Sales Book Co 90 W Bway R 79", "—Sales")]]
    got = [r["text"].split(" ")[0] for r in dittos(rows)]
    assert got == ["Round", "—", "—", "Sabbath", "—", "—", "—"], got
    # ...but on a page that prints every surname, a "glued dash" is a speck (1876BPL leaf 38,
    # "—Alexander Malcolm"), and the chain keeps the line a head
    rows = [{"text": t, "words": [w(f)], "start": True, "bullet": False, "mark": False}
            for t, f in [("Aldrich John, lab. h 12 York", "Aldrich"), ("Alexander Malcolm, engineer, h 179 York", "-Alexander"),
                         ("Allen Wm. carp'r, h 5 Gold", "Allen"), ("Alley Jas. h 9 Bridge", "Alley"),
                         ("Allison Geo. clk. h 3 Front", "Allison"), ("Alvord Chas. h 7 Pearl", "Alvord")]]
    assert not any(r["ditto"] for r in dittos(rows)), "a speck on a surname page is no ditto"
    # a dash page's second "Max" under "Mayer", its dash unread (Trow 1907 p2 leaf 803): the given
    # name of the ditto line above is a ditto too; a given name after a head stays a head
    rows = [{"text": t, "words": [w(f)], "start": True, "bullet": False, "mark": False}
            for t, f in [("Mayer Abr tailor h 9 Ludlow", "Mayer"), ("Max dyer 318 W 36th", "—Max"),
                         ("Max real estate 311 E 57th", "—Max"), ("Max real estate 422 W 148th", "ax"),
                         ("Meyer clothing 32 6th av", "—Meyer"), ("Meyer B h 4 Pike", "—Meyer"),
                         ("Michael tailor 2 Hester", "—Michael"), ("Michl h 9 Bowery", "Michl"),
                         ("Mayo Jas clerk h 4 Pell", "Mayo"), ("Michl bkpr h 3 Pell", "Michl")]]
    got = [r["text"].split(" ")[0] for r in dittos(rows)]
    assert got == ["Mayer", "—", "—", "—", "—", "—", "—", "Michl", "Mayo", "Michl"], got
    # ...and a dash tesseract read standing alone counts as the glued one does, where the given
    # name fits the chain (a "Ma" surname's "Max"); the first "Max" is a ditto above it
    rows = [{"text": t, "words": ws, "start": True, "bullet": False, "mark": False}
            for t, ws in [("Marks Abr tailor h 9 Ludlow", [w("Marks")]), ("Max dyer 318 W 36th", [w("—Max")]),
                          ("Max real estate 422 W 148th", [[70, 10, 100, 14, 90, "—"], w("Max")]),
                          ("Meyer clothing 32 6th av", [w("—Meyer")]), ("Meyer B h 4 Pike", [w("—Meyer")]),
                          ("Michael tailor 2 Hester", [w("—Michael")])]]
    got = [r["text"].split(" ")[0] for r in dittos(rows)]
    assert got == ["Marks", "—", "—", "—", "—", "—"], got
    # ...but not a dash with a word after it that is not glued to it ("-'Atlbolm" for Aalholm, a
    # head that follows the chain, Trow 1905 p1 leaf 117): its "alone" box is the whole word's
    rows = [{"text": t, "words": ws, "start": True, "bullet": False, "mark": False}
            for t, ws in [("Aachen & Munich Fire Ins Co", [w("Aacben")]), ("Jos manager h 9 Bway", [w("—Jos")]),
                          ("Aalholm Jos J toiletgds 83 John", [[70, 10, 210, 38, 90, "-'Atlbolm"]]),
                          ("Chas E pres 9 Ferry", [w("—Chas")]), ("David trimmings 55 W 26th", [w("—David")]),
                          ("Dora tailor 62 E 13th", [w("—Dora")]), ("Edwd mers 15 Wall", [w("—Edwd")])]]
    got = [r["text"].split(" ")[0] for r in dittos(rows)]
    assert got[2] == "Aalholm", got
    # ...while a firm under a firm name, Trow's "—, Breitman & Co" read "—,", is a ditto
    rows[2] = {"text": "Breitman & Co furs 7 Bleecker", "words": [[70, 10, 100, 14, 90, "—,"], w("Breitman")],
               "start": True, "bullet": False, "mark": False}
    rows[0]["text"], rows[0]["words"] = "Bernstein Abr tailor", [w("Bernstein")]
    for r in rows[1:]:
        r["text"] = r["text"].lstrip("— ")
    got = [r["text"].split(" ")[0] for r in dittos(rows)]
    assert got[2] == "—", got
    junk = ["Gittens Josiah, clerk, 130 Grand", "Glacken Mic clad Hirer 26 8 eT fopirne",
            "Glass John, cartman, 18 Sobwrot"]
    good = ["Gittens Josiah, clerk, 130 Grand", "Glacken Michael, laborer, 125 Stagg",
            "Glass John, cartman, 18 Schols"]
    assert fill_gaps(align(junk, good), junk, good) == [(0, 1, 0), (1, 2, 1), (2, 3, 2)], \
        "a garbled line between two pairs takes the model's reading"
    words = [[100, 10, 180, 40, 80, "€Hess"], [190, 10, 290, 40, 85, "George,"], [300, 10, 420, 40, 20, "capmker,"]]
    rs = respell(words, "E Hess George, capmaker, 60 Ewen", 90)
    assert [w[5] for w in rs] == ["E", "Hess", "George,", "capmaker,", "60", "Ewen"], rs
    assert rs[2][:4] == [190, 10, 290, 40] and rs[2][4] == 90, "a matched word keeps its box"
    assert rs[0][2] <= 100 and rs[1][:4] == [100, 10, 180, 40], "E left of the name, Hess keeps its box"
    assert rs[3][:4] == [300, 10, 420, 40] and rs[3][4] == 90, "capmker anchors capmaker"
    assert rs[4][0] > 420 and rs[5][0] > rs[4][0], "words tesseract never read run on after it"
    assert respell(words, "", 90) == [] and respell([], "Hess", 90) == []
    garbled = [[320, 942, 364, 982, 0, "i"], [364, 944, 554, 982, 0, "!^U«S-£has-"],
               [554, 951, 724, 976, 14, "sasfixtures,"], [724, 953, 751, 976, 11, "h"]]
    rs = respell(garbled, "Allenburg Chas. gasfixtures, h", 90)
    assert rs[0][0] == 320 and rs[1][2] <= 554 and rs[2][:4] == [554, 951, 724, 976], \
        "a name over garbled words takes their place, not the margin's left"
    sl = synth_line("Hess Peter, h. 3", [100, 10, 400, 40], None, 100, 12.0, 30, 90)
    assert [w[5] for w in sl] == ["Hess", "Peter,", "h.", "3"] and sl[0][1] > 40 and sl[0][0] == 100
    # PIPELINE #32 (c), Trow 1909 vol 1 leaf 95 (IA's ABBYY 8 words, char_w 14.75, column edge
    # 768): the layer read `Aachen & J unloh` of the first printed line and nothing of `Fire Ins
    # Co 84 William`, and the run-over's first read word `R` sits where the layer saw it begin
    aachen = [[211, 2984, 315, 3001, 0, "Aachen"], [315, 2984, 348, 3001, 0, "&"],
              [348, 2984, 370, 3001, 0, "J"], [370, 2984, 430, 3001, 0, "unloh"]]
    r902 = [[281, 3003, 319, 3022, 0, "R"], [319, 3003, 364, 3022, 0, "H02."], [387, 3003, 432, 3022, 0, "1.5"],
            [432, 3003, 500, 3022, 0, "Willi."], [505, 3003, 545, 3022, 0, "m"], [545, 3003, 581, 3022, 0, "A"],
            [581, 3003, 641, 3022, 0, "S471"], [641, 3003, 726, 3022, 0, "Brook"], [726, 3003, 751, 3022, 0, "av"]]
    entry, parts = "Aachen & Munich Fire Ins Co S4 William R 902, 95 William & 871 Brook av", \
        ["Aachen & J unloh", "R H02. 1.5 Willi. m A S471 Brook av"]
    assert split(entry, parts)[0] == "Aachen & Munich", "by likeness alone: the run-over takes them"
    assert split(entry, parts, [aachen, r902], 14.75, 768) == \
        ["Aachen & Munich Fire Ins Co S4 William", "R 902, 95 William & 871 Brook av"]
    # ...but print the layer saw and could not read comes first (leaf 245, the tesseract layer):
    # the model ran `h,` (the last line of one entry) and `—Edwd A salesman ...` together, and the
    # dash sits over a speck at 848, not in the room after `h`
    got = split("h, —Edwd A salesman h 1537 Benson av", ["h", ". Ac salesman hot", "ae nsun ay"],
                [[[1162, 532, 1174, 548, 0, "h"]],
                 [[848, 559, 851, 563, 0, "."], [919, 549, 934, 564, 0, "Ac"],
                  [954, 549, 1059, 565, 0, "salesman"], [1079, 550, 1116, 567, 0, "hot"]],
                 [[1169, 552, 1207, 587, 0, "ae"], [1212, 556, 1262, 568, 0, "nsun"],
                  [1280, 555, 1306, 568, 0, "ay"]]], 14.8, 1320)
    assert got[0] == "h," and got[1].startswith("—Edwd A"), got
    # ...as far back as the unread words could reach: a `«` in the margin 27 characters before
    # `Taylor` is not where the run-over begins (Brooklyn 1905 p1 leaf 163; `c` is ABBYY's `o`)
    got = split("Harry W fireproofing Wash'n av c Taylor h 26 Edgecombe av Mhtn",
                ["0 h Harry W fireprooflng Wash'n av o", "« Taylor h 26 Edgecombe av Mhtn"],
                [[[278, 980, 327, 1016, 0, "0"], [327, 982, 348, 1008, 0, "h"],
                  [503, 976, 626, 1001, 0, "Harry"], [626, 976, 687, 998, 0, "W"],
                  [687, 976, 887, 1001, 0, "fireprooflng"], [887, 975, 1032, 997, 0, "Wash'n"],
                  [1032, 980, 1097, 997, 0, "av"], [1097, 981, 1112, 998, 0, "o"]],
                 [[221, 1006, 252, 1032, 0, "«"], [545, 1003, 662, 1028, 0, "Taylor"],
                  [662, 1004, 696, 1025, 0, "h"], [696, 1003, 745, 1025, 0, "26"],
                  [745, 1003, 932, 1028, 0, "Edgecombe"], [932, 1003, 984, 1024, 0, "av"],
                  [984, 1002, 1064, 1024, 0, "Mhtn"]]], 12.0, 1133)
    assert got == ["Harry W fireproofing Wash'n av c", "Taylor h 26 Edgecombe av Mhtn"], got
    # ...and a name the layer never read starts at its tile's edge, not off the page (x -43)
    clerk = [[391, 3024, 464, 3043, 0, "clerk"], [464, 3024, 495, 3043, 0, "h"], [495, 3024, 526, 3043, 0, "2"],
             [526, 3024, 566, 3043, 0, "W"], [566, 3024, 628, 3043, 0, "llStb"]]
    assert respell(clerk, "Aal Siegfried clerk h 2 W 118th", 90, 789)[0][0] < 0
    rs = respell(clerk, "Aal Siegfried clerk h 2 W 118th", 90, 789, 14.75, 173)
    assert rs[0][0] == 173 and rs[2][:4] == clerk[0][:4], rs
    # PIPELINE #32 (d), Brooklyn 1905 p1 leaf 563: a side banner's `U)` between the entry's two
    # printed lines is not the entry's; `bers` goes back to `bers Mhtn`, U) after the entry
    dorn = [[[511, 3036, 674, 3058, 0, "Dornheim"], [674, 3036, 769, 3057, 0, "Chas"],
             [769, 3035, 978, 3059, 0, "lithographer"], [978, 3034, 1014, 3056, 0, "4"],
             [1014, 3034, 1102, 3056, 0, "New"], [1102, 3035, 1205, 3056, 0, "Cham-"]],
            [[338, 3047, 366, 3074, 0, "U)"]],
            [[720, 3063, 818, 3084, 0, "bers Mhtn"], [818, 3062, 854, 3083, 0, "h"],
             [854, 3062, 919, 3084, 0, "155"], [919, 3061, 1045, 3083, 0, "Cornelia"]]]
    rows = pair_tile(dorn, ["Dornheim Chas lithographer 4 New Chambers Mhtn h 155 Cornelia"], 22,
                     char_w=12.0, col_right=1205)
    assert [(r["text"], r["source"]) for r in rows] == [
        ("Dornheim Chas lithographer 4 New Cham-", "model"), ("bers Mhtn h 155 Cornelia", "model"),
        ("U)", "tesseract")], rows
    # PIPELINE #32 (b): the heading LightOn invents over an HTML table is left out of the text, and
    # the rest of the tile reads as before; a <th> row that is an entry stays (the runner's untable)
    got, _ = runner().to_lines("<table><thead><tr><th>Name</th><th>Occupation</th><th>Address</th></tr>"
                               "</thead><tbody><tr><td>Abbihl Jacob H</td><td></td><td>h 408 W 150th</td>"
                               "</tr></tbody></table>")
    assert got == ["Abbihl Jacob H, h 408 W 150th"], got
    got, _ = runner().to_lines("<table><tr><th>Fagans Julius, segars, 145 Ewen</th><th>Falconer David, "
                               "salesman, 66 S. 5th</th></tr><tr><td>Fanjoy & Enoch, grocers</td>"
                               "<td>Farrell Dominick, gardener</td></tr></table>")
    assert got[:2] == ["Fagans Julius, segars, 145 Ewen", "Falconer David, salesman, 66 S. 5th"], got
    # round 11: a figure description is no reading, and a re-read that stopped short loses to the
    # first answer (tile_slug); otherwise the re-read wins
    import tempfile
    # --- uncut: a column tile cut into its lines (Trow 1909 vol 1 leaf 479, tile x 265) ---------
    def cut_row(text, words):
        return {"text": text, "source": "model", "mark": False,
                "words": [[x0, 0, x1, 17, 90, t] for x0, x1, t in words]}
    r = cut_row("n H h 70 W 55th", [(205, 276, "—Wm"), (297, 315, "H"), (336, 348, "h"),
                                    (366, 390, "70"), (405, 420, "W"), (436, 480, "55th")])
    assert uncut(r, 265, 14.0) and r["text"] == "—Wm H h 70 W 55th", r
    r = cut_row("n J manager 135 W 23d", [(204, 279, "—Wm."), (296, 386, "manager"), (406, 446, "135")])
    assert uncut(r, 265, 14.0) and r["text"] == "—Wm. J manager 135 W 23d", "the J is the line's own"
    r = cut_row("alter G lawyer", [(205, 254, "—w"), (258, 311, "alter"), (321, 327, "G"), (351, 434, "lawyer")])
    assert uncut(r, 265, 14.0) and r["text"] == "—walter G lawyer", "split at no space: one word"
    r = cut_row("TON'S ICE CR", [(205, 330, "HORTONS"), (332, 380, "ICE"), (400, 430, "CR")])
    assert uncut(r, 265, 14.0) and r["text"] == "HORTONS ICE CR", "a whole word is not glued on"
    r = cut_row("Isaac lawyer 61 Park row", [(200, 290, "—Isaaec"), (305, 380, "lawyer"), (395, 420, "61")])
    assert uncut(r, 265, 14.0) and r["text"] == "—Isaac lawyer 61 Park row", "read whole: the dash only"
    r = cut_row("Terminal Building", [(200, 320, "Tarmlnai"), (335, 450, "Building")])
    assert not uncut(r, 265, 14.0), "read whole: the model's reading stands"
    r = cut_row("Hagedorn Adolph broker",[(266, 380, "Hagedorn"), (390, 470, "Adolph"), (480, 560, "broker")])
    assert not uncut(r, 265, 14.0), "a line inside its tile is left alone"
    r = cut_row("Smith John h 4 Main", [(150, 230, "xx"), (232, 250, "yy"), (300, 400, "Smitb"),
                                        (410, 470, "John"), (480, 490, "h")])
    assert not uncut(r, 265, 14.0), "more words outside than stubs: nothing to put back"
    # a film speck outside the tile (0033 leaf 264, `_ Grogan Bernard`): pasted on a book scan's
    # layer, never on the microfilm's (`film`); a cut word still comes back there
    speck = [(248, 258, "_"), (270, 380, "Grogan"), (390, 480, "Bernard")]
    r = cut_row("Grogan Bernard, ship-carpenter", speck)
    assert uncut(r, 265, 14.0) and r["text"].startswith("_ "), "book layer: as before"
    r = cut_row("Grogan Bernard, ship-carpenter", speck)
    assert not uncut(r, 265, 14.0, film=True) and r["text"] == "Grogan Bernard, ship-carpenter"
    r = cut_row("n H h 70 W 55th", [(205, 276, "—Wm"), (297, 315, "H"), (336, 348, "h")])
    assert uncut(r, 265, 14.0, film=True) and r["text"] == "—Wm H h 70 W 55th", "a cut word on film"
    r = cut_row("Isaac lawyer 61 Park row", [(200, 290, "—Isaaec"), (305, 380, "lawyer"), (395, 420, "61")])
    assert not uncut(r, 265, 14.0, film=True), "film: no dash from uncut, dittos() decides"
    r = cut_row("Cunningham Edward, stone-mason", [(240, 258, "ff"), (266, 400, "unningham"),
                                                   (410, 480, "Edward,")])
    assert not uncut(r, 265, 14.0, film=True), "film: read whole, nothing to replace (0033 leaf 178)"

    first, re_read = "lightonocr-3-1b-greedy-vllm", "lightonocr-3-1b-greedy-vllm-notables"
    with tempfile.TemporaryDirectory() as d:
        base = Path(d) / "v_0001_c0_h0"
        def answer(slug, raw):
            base.with_name(f"{base.name}_{slug}.raw.txt").write_text(raw, encoding="utf-8")
            base.with_name(f"{base.name}_{slug}.txt").write_text(raw, encoding="utf-8")
        entries = "".join(f"Santore Michl lab h{n} E106th\n" for n in range(20))
        answer(first, entries)
        answer(re_read, '<figure>\n### Figure – Bank of New York Organized 1839\n*Type: other*\n\n'
                        'The text includes names such as "Marie Mrs midwife r40 Macdougal," ...\n</figure>')
        assert figure_only(base, re_read) and not figure_only(base, first)
        assert tile_slug(base, first, re_read) == first, "a figure re-read keeps the first answer"
        answer(re_read, "Santore Michl lab h0 E106th\nSantore Michl lab h1 E106th\n")
        assert tile_slug(base, first, re_read) == first, "a re-read 2 lines of 20 stopped short"
        answer(re_read, entries.replace("lab", '" lab'))
        assert tile_slug(base, first, re_read) == re_read
        answer(re_read, '159\nOVALS, ALTERATIONS AND OM\n<figure>\n### Figure – An advertisement\n</figure>')
        assert figure_only(base, re_read), "a folio and a heading scrap beside the figure are no reading"
    print("self-test ok")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=["bench", "score", "post", "screen", "dump", "joins"])
    ap.add_argument("names", nargs="*", help="bench: the model slug; score: run names")
    ap.add_argument("--kind", default="halves", choices=["halves", "columns", "page"])
    ap.add_argument("--raw", action="store_true", help="read <tile>_<slug>.raw.txt as Churro XML")
    ap.add_argument("--pages", help="score: only these pages, as <volume>_<leaf>")
    ap.add_argument("--root", default="data/reocr_screen", help="screen/dump/joins: the staged half tiles")
    ap.add_argument("--ids", help="dump/joins: only these volumes")
    ap.add_argument("--out-dir", help="dump: write here instead (a dry run: no swap, no sidecar)")
    ap.add_argument("--prefer", help="dump: a second slug whose answer a tile takes where it has one "
                                     "(the table re-read: lightonocr-3-1b-greedy-vllm-notables)")
    ap.add_argument("--page-dir", default="data/reocr",
                    help="screen/dump: the pages' tesseract records, <dir>/<id>/<id>_<leaf>.json")
    ap.add_argument("--alt-page-dir", help="dump: a second word layer for the same pages (a book "
                    "scan's fresh tesseract, reocr_books.py tesseract); each page takes it where it "
                    "leaves clearly fewer of the model's lines unpaired (better_layer)")
    ap.add_argument("--film", action="store_true", help="dump: the microfilm's fresh tesseract "
                    "layer, where a speck left of a tile is not pasted back (uncut); recorded in "
                    "the sidecar's reocr block")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return _self_test()
    if args.cmd == "bench" and len(args.names) == 1:
        args.slug = args.names[0]
        return bench(args)
    if args.cmd == "dump" and len(args.names) == 1:
        args.slug = args.names[0]
        return dump(args)
    if args.cmd == "joins" and len(args.names) == 1:
        args.slug = args.names[0]
        return joins(args)
    if args.cmd == "screen" and len(args.names) == 1:
        args.slug = args.names[0]
        return screen(args)
    if args.cmd == "post" and len(args.names) == 1:
        args.run = args.names[0]
        return post_run(args)
    if args.cmd == "score" and args.names:
        args.runs = args.names
        return score(args)
    ap.error("bench <slug> | score <run> [<run> ...]")
    return 2


if __name__ == "__main__":
    sys.exit(main())
