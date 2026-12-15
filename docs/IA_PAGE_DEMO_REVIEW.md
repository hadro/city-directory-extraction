# Review: the one-page IA demo plan

**Status: review only, written 2026-12-15.** It reviews `docs/IA_PAGE_DEMO_PLAN.md` as it stood
that day and proposes changes. It does not edit the plan.

**What this review checked.** The plan; the pipeline at `d05732f` (`ia_volume_to_jsonl.py`,
`assemble_records.py`, `volume_run_report.py`, `iiif_frame.py`); the model at `9f02210`
(`eval/qwen_predict.py`); all 186 sidecars in `nyc/survey/`; the ZeroGPU docs page fetched
2026-12-15. I did **not** hit archive.org, so every IA number below is the plan's, not a new
measurement.

**How to read it.** Items are `C` (correctness), `O` (operations), `U` (UX and scope), `S`
(security and small). `P1` = fix before the milestone named, `P2` = before public, `P3` = when
convenient. `[verified]` means it was read in the code or docs; `[judgment]` is a design call.

**The principle behind C1–C4.** The demo's target is what the published records contain, not the
best reading obtainable from one page. Where the release took a setting from the whole volume, the
demo must take the same setting from the same place. Otherwise the side-by-side comparison measures
the demo's calibration instead of the pipeline's, and its "differs" count is not about page context
at all.

| ID | Sev | Where | One line |
|---|---|---|---|
| C1 | P1 | §4.5, §5, §8 | Read the volume's indent and ditto marks from its sidecar; the window is only the fallback |
| C2 | P1 | §5, §9 | The `banner` rescue is a third volume-level gate and ±5 leaves can flip it |
| C3 | P1 | §4.9 | `usable` is not the release flag without the sidecar; thin neighbours make it worse |
| C4 | P1 | §4.9, §4.11 | Pass `book_says`, or the comparison invents `district`/race differences |
| C5 | P1 | §4.4, §9 | `_range_get` accepts a whole file as the page slice when the file is under 2× the span |
| C6 | P1 | §4.11 | Camera-frame volumes break *pairing*, not only drawing |
| O1 | P1 | §4.7, §6, §9 | 120 s is the ZeroGPU ceiling, not 60; the largest page needs 124 s without fla |
| O2 | P1 | §10 | Move the GPU smoke test to milestone 1.5; four unknowns decide the design |
| O3 | P2 | §4.4, §6 | IA politeness, disk budget, and the no-pageindex case |
| O4 | P3 | §3 | Don't promise that the GPU step raises only two errors |
| U1 | P2 | §1, §3 | Say that "any city" means English, Latin script |
| U2 | P2 | §4.11 | Decompose the live-vs-published difference into OCR and context |
| U3 | P2 | §4.10 | 900 numbered boxes is unreadable; add a full-size page link |
| U4 | P2 | §4.10, §8 | Cache key needs the OCR hash, batch size and line settings; no cache for held-out |
| S1 | P2 | §3, §4.10 | CSV injection, SSRF, year validation, no HTML from model output |
| M1–M4 | P1 | §8 | Four cheap measurements to run before milestone 1 |

---

## C1. Read the volume's line-assembly settings from its sidecar (P1, milestone 2) [verified]

**Finding.** The plan fixes the window's calibration for indent (§5) and accepts that the ditto
gate cannot match the volume (§5, "Ditto-mark switches"). Both are already answered for every New
York volume, in `nyc/survey/ia_<id>.json`:

| Path | What it is | Coverage |
|---|---|---|
| `harvest.filtered.wrap_calibration.indent_ratio` | the threshold the release used | 186 of 186 |
| `harvest.filtered.wrap_calibration.calibrated` | whether a sub-3.0 run-over mode was found | 24 true, 162 false |
| `harvest.filtered.ditto_marks` | the admitted mark set | 68 non-empty; the rest admit none (the book prints none, or the gate refused all) |
| `harvest.filtered.ditto_confirmed` | the human-confirmed marks | 1906BPL: 8 tokens |

`sweep` already takes both: `indent_ratio=` and `confirmed_marks=`. Passing
`ditto_marks | ditto_confirmed` reproduces the volume's admission, because `confirmed` bypasses the
share floor but not the follower ratio (`ia_volume_to_jsonl.py:1669-1673`). Worked examples:
1856BPL 1.5 and no marks; Doggett 1845 1.75; 1906BPL 3.0 with `"`, `'*`, `14`, `4‘`, `“`; Trow
1907 p3 3.0 with `—`, `—&`. `WRAP_PINS` (`survey_harvest.py:124`) holds the human-pinned overrides
and should be merged in.

**Change.**
- Add a settings file shipped with the app, one row per published volume: `indent_ratio`,
  `confirmed_marks`, `book_says`, `non_entry_pages`, `listing`. Generate it once from the sidecars;
  do not read `nyc/survey/` at runtime.
- In the one-page core, `settings_for(ident)` returns the row or `None`.
- Pass `settings.indent_ratio` and `settings.confirmed_marks` to `sweep`.
- The heading and the JSON run record say `settings: volume` or `settings: window (±5)`.
- Keep the Advanced indent override; it is now for volumes with no row.
- Do **not** apply `wrap_calibration.start_cap`: it is for re-OCR'd volumes, and the demo reads
  IA's OCR.

**Acceptance.**
- 1856BPL leaf 200 in its window gives the whole volume's 96 lines (the plan's own figure).
- 1906BPL leaf 606 gives 117 ditto normalizations, as the volume does — not the window's 115 and
  not the lone page's 121 (plan §5).
- Trow 1907 p3: `name_resolved` agreement with whole-volume assembly at least the plan's 96.1%,
  and the residual attributable to the surname carry, not to calibration.

**Notes.** For a volume with no row the window stays, and the UI must not imply otherwise. The
published-records panel is the reason to do this: on those volumes the demo should differ from the
release only by context.

---

## C2. The `banner` rescue is a volume-level gate the plan does not list (P1, milestone 2) [verified]

**Finding.** `sweep` keeps wide entry-shaped lines on a one-column page, then drops them again when
the OCR shows merged columns somewhere in the volume:

```python
if held and stats["split_leaves"] >= MERGED_SPLIT_SHARE * stats["leaves"]:   # :1903
    ...  reasons["banner"] ...  stats["banner_rescue_off"] = True
```

`MERGED_SPLIT_SHARE` is 0.02 (`:211`). Over a whole volume that is a real share. Over ±5 leaves it
is 0.22, so **one** gutter-split leaf in the window flips the decision and every wide entry-shaped
line on the target page is dropped as `banner` — the Durham failure from §3 and §9 arriving
through the fix rather than in spite of it. A single two-column ad page inside a one-column book
can trigger it. §5 lists indent and ditto as the volume-level settings; this is the third.

**Change (recommended).** Decide the rescue on the target page alone: keep wide entry-shaped lines
that fit the page's block, and record them as kept. Keep `banner_rescue_off` for the volume's known
merged-column case only, and add a separate key for the page-level decision so existing readers do
not change meaning. With a volume row (C1) the decision is known; without one, prefer keep-and-mark
over drop. If the lab prefers the volume share, fetch enough leaves to make it meaningful — but
that is a worse trade than the page-level rule.

**Acceptance.** A `--self-test` stub of 11 leaves, one with a merged column and the target page
carrying `Passiglia Jos barber h 708 DeKalb av` (the real line at `:1409`): assert it is kept and
the rescue is not reported off. Add the kept/dropped counts and the rescue flag to the §8 harness;
window and volume must agree on at least 95% of sampled leaves.

---

## C3. `usable` is not the release flag, and thin neighbours make it worse (P1, milestone 3) [verified]

**Finding.** `assemble()` takes `non_entry` from the sidecar (`:464`) and then

```python
usable = bool(entry and role in ("start", "thin") and leaf not in non_entry and not held ...)  # :552
```

With no sidecar the set is empty, so ad copy on a listing page is `usable: true`. Separately,
`roles = layout_roles(lines) if all(page_size)` (`:469`): neighbour lines supplied as raw lines
without `page_size`/`bbox` make that false, every role becomes `thin` (`layout_roles` at
`volume_run_report.py:123`, whose `if len(ix) < 8: continue` is at :135), and every line passes the
role test.

**Change.**
- Change the signature to `assemble(ident, pairs, root=None, lead_marks=True, doc=None)`; when
  `doc` is given use it instead of reading `SIDECARS / ia_<id>.json` (`:461`).
- For a New York volume, pass the sidecar's real `non_entry_pages` (C1's row), so `usable` matches
  the release exactly.
- For any other volume, **do not** synthesise `non_entry_pages` from §4.6. That rule misses 5–20%
  of real listing pages (its own measured false-negative rate), and `non_entry` zeroes `usable` for
  the whole page — a visitor would see an empty, unusable page for a page that is fine. Keep §4.6
  as the warning it was designed to be, in a separate `page_looks_like_listing` field.
- Give neighbour pairs the real `page_size` and `bbox` from the window.
- Rename the UI column to `starts_entry`/`entry_shaped`, or keep `usable` and caption it as the
  demo's reading, not the release flag, on volumes with no sidecar.

**Acceptance.** On a New York volume, `usable` for the target page equals the published records'
`usable` for the same rows (the 25-leaf harness reproduces the plan's 92.0% page-alone agreement
and its 98.4% with the window's dropped headers, which §4.9 already supplies). On a non-New-York
page, the §4.6 warning appears without changing any `usable` value. 1876BPL leaf 376
(`STEVEDORES AND CARMEN OF COAL…`, the ad-copy example in `AGENTS.md` §7) shows the residual limit
honestly: the leaf is inside the listing (31–1056) and is not in the sidecar's 33 `non_entry_pages`,
so with the release's own settings its ad lines stay `usable: true`. That is what the published
records do too — so caption the flag, do not tighten it.

---

## C4. Pass `book_says`, or the comparison invents differences (P1, milestone 3) [verified]

**Finding.** `assemble()` reads `race_marker` and `star_meaning` from the sidecar (`:466-467`) to
produce `race_designation_resolved` and `district`. §5 reports both fields at 100% agreement in
every mode — measured against whole-volume assembly **with** the sidecar. Without it the demo will
differ from the published records for a reason that is neither the model nor the page, on exactly
the volumes where the panel is shown (`micro_IABROOKLYN_0039/0040/0042` and the race-marker
volumes).

**Change.** Ship `book_says.race_marker.value` and `book_says.star_meaning.value` in the C1
settings row and pass `doc` (C3). Ship `listing.start_leaf`/`end_leaf` with it.

**Acceptance.** On an Eastern District leaf, `district` is `Eastern` where the volume run says so;
on a race-marker volume, `race_designation_resolved` equals the volume run for the target page.

---

## C5. `_range_get` can return a whole file as the page (P1, milestone 2) [verified]

**Finding.** At `:400` a 200 response is accepted as the slice whenever `len(data) <= 2*(b-a)`. For
an item whose whole `_hocr.html` is less than twice the requested span, the **whole file** comes
back as the leaf's markup: `hocr_lines()` parses every page in it, and `page_dims()` (`:440`) takes
page 1's dimensions, so every box is placed against the wrong page. The plan's rule ("abort when
the status is not 206 or the length is far above the range") catches the 1.5 GB case only. Also
`r.read()` happens before the status and length checks, so a streamed abort needs a chunked read
(`r.status` is available before `read()`).

**Change.**
- On 200: read with a cap. If the body fits the cache budget, write it whole and slice locally from
  the page index — correct, and cheap for small files. If it exceeds the cap, abort.
- Validate every slice before parsing: exactly one `ocr_page` div, a page bbox, and the expected
  leaf marker. On failure drop the cached page index, refetch once, then fail with the plain "no
  OCR file this demo can read" message.
- Keep the plan's 15–20 s timeouts and one retry (§4.4).

**Acceptance.** `--self-test` against a local `http.server`: (a) 200 with a body under twice the
span returns exactly the leaf's slice; (b) 200 with a 1.5 GB body aborts after the cap; (c) 206
returns the slice unchanged; (d) a slice holding two `ocr_page` divs is rejected and refetched.

---

## C6. Camera-frame volumes break pairing, not only drawing (P1, milestone 2/5) [verified]

**Finding.** Published `xywh`/`crop` are in camera coordinates: `iiif_frame.xywh` (`:166`) calls
`region` (`:132`), which maps an upright hOCR box through scandata's crop and rotation. Live hOCR
boxes are upright. §4.11 pairs rows "by box overlap" — on the 13.9% of New York lines on turned
pages that pairing silently fails or mismatches. The plan's risk table covers drawing (§4.10) but
not pairing.

**Change.** Pair by `record_id`/leaf+order where the line sets match, else by text, and only then
by box after mapping both sides through `iiif_frame.region`. Fetch `_scandata.xml` only for items
`mismatched()` reports (6.7 s, 757 KB per appendix B) and cache it. Never pair by raw coordinates
on a camera-frame volume.

**Acceptance.** `trowsgeneraldire1915trow` leaf 470: the live box `(1112, 140, 1870, 250)` maps to
`4534,1545,110,758` at rotation 270 (`iiif_frame._self_test`), and pairs with the published row
carrying that `xywh`. Assert that pairing on the raw box finds nothing.

---

## O1. 120 s is the ZeroGPU ceiling (P1, milestone 6) [verified]

**Finding.** The docs (2026-12-15) give 60 s default and allow `duration=` up to 120 s; `large` is
half a Blackwell at 48 GB and 1× quota, `xlarge` 96 GB and 2×. The plan's largest page is 123.8 s
without fla, so it is unreadable in one call. The docs also charge on effective duration, so a
duration callable is a cap, not a cost.

**Change.**
- One `@spaces.GPU(duration=callable)` call per page, chunking inside it. Do not call the GPU once
  per 128-line chunk: each call is a queue wait and a separate duration, and a time-out leaves a
  half-page with no run record.
- The callable is `min(120, base + per_line * n)`; refuse or truncate above the page size that
  fits. Return `(records, completed_chunks, truncated)` and mark unread chunks "not read".
- Log lines/s per call; below about 7 means fla is off.

**Acceptance.** The 941-line page either reads in one call or is refused with the message; a forced
10 s duration returns partial records and `truncated: true` in the JSON run record.

---

## O2. Move the GPU smoke test to milestone 1.5 (P1, before milestone 2) [judgment]

**Finding.** Milestone 4 is the first GPU contact, but four unknowns decide the design: whether fla
works on Blackwell under ZeroGPU, whether the pinned stack installs in the Space build, whether
48 GB holds batch 64 inside the multimodal wrapper, and whether the roughly 8 GB host-to-device
copy lands inside the first call's duration. If fla does not work, the quota math moves from ~8 to
~5 pages signed out and O1's cap changes.

**Change.** Insert milestone 1.5: a private Space that loads the adapter, prints the adapter-keys
check, reads 20 lines, and logs seconds per line on the first and second call.

**Acceptance.** The model card's line gives its card answer; a removed adapter fails start-up; both
calls' lines/s are recorded. Note in the plan that the first call's rate is not the steady rate.

---

## O3. IA politeness, disk, and the no-pageindex case (P2, milestone 6) [judgment]

**Finding.** Every page view is 3–5 archive.org requests, concentrated from one HF region, and the
Space's disk is ephemeral and small; a cached 1.5 GB whole file would fill it. The plan covers
items with no hOCR (§4.4) but not items with hOCR and no `_hocr_pageindex.json.gz`, which is where
the page slice is otherwise a whole-file download.

**Change.** One global concurrency cap; a descriptive User-Agent; 429/503 backoff; an LRU byte
budget for `ia_cache`; and a tested path for no-pageindex items (try BookReader's per-page text
endpoint before falling back to the whole file, and measure what it returns on an hOCR-only item).

**Acceptance.** A synthetic 429 is retried and surfaced; the cache evicts at the budget; one known
no-pageindex item reads one page.

---

## O4. Don't promise that the GPU step raises only two errors (P3, milestone 5) [judgment]

OOM, CUDA faults, adapter load failure and time-outs are all possible, and quota is charged on
effective duration regardless. Give the UI a generic "the GPU run failed" path that still writes
the JSON run record, and say the button's estimate is compute time, not queue wait.

---

## U1. Say what "any city" means (P2, milestone 5) [judgment]

The model is trained on English-language, Latin-script US directories. Add one line to the UI
("English-language directories printed in Latin script") and treat anything else as a warning, not
a refusal. §4.6 is validated on New York only; say so where it warns.

---

## U2. Decompose the live-vs-published difference (P2, milestone 5) [judgment]

The comparison is two differences at once: IA OCR vs re-OCR, and one page vs whole volume. Without
the published `raw_line` beside the live one, a reader reads OCR noise as a model correction. Show
the published line and split the count into lines that differ (OCR) and records that differ on the
same line (model or context).

---

## U3. Boxes: outline all, number the focused row (P2, milestone 5) [judgment]

900 numbered labels on the largest pages is unreadable and bad for accessibility. Keep an
aria-hidden outline layer for all rows, label only the row in focus, and link to the full-size page
(archive.org, or IIIF `pct:100`) — at `_s2` a person cannot check the reading, which is the
promise.

---

## U4. Cache key and held-out pages (P2, milestone 6) [judgment]

Add the OCR slice's SHA-256, batch size, indent ratio and mark set to the key, not only
`(id, leaf, year, pub, revision, commit)`: batch composition and the line text both move rows, and
a stale pageindex without a hash is undetectable. For held-out leaves, allow the read (§11.4) but
do not cache, and tag them visibly.

---

## S1. Four small ones with real consequences (P2, milestone 5) [judgment]

- **CSV formula injection.** Prefix `= + - @` cells in the CSV only; `- 44 Philip` is a real line.
- **SSRF.** Parse only the identifier and path; rebuild every URL from constants; reject
  non-archive hosts and `javascript:`/`data:` before any fetch.
- **Year.** Validate the editable year to four digits in the corpus range (1780–1935).
- **Escaping.** Render model output as text, never markdown or HTML, in the table and the run
  record.

---

## Measurements to run before milestone 1

**M1 — what the window's ditto set costs (CPU, about an hour).** For 25 leaves per volume on
1906BPL and Trow 1907 p3, count lines whose leading token is normalized under one mark set and not
the other. Under 0.1% of lines: §5's worry is a rounding error. Around 0.5%: the model is reading
different text than the release did. The plan's 121 vs 117 is four lines — enough to look at, not
enough to conclude.

**M2 — how big a window the indent needs (network, about an hour).** Durham has no New York
sidecar, so the window is the only instrument. Run `calibrate_indent` over ±5, ±15, ±25 and ±50
leaves and report `indent_ratio`, `calibrated` and the run-over pairs. §5 says 11 leaves was too
few; find whether 25 or 50 calibrates before accepting the Advanced override as the answer.

**M3 — how common the no-pageindex item is (network, about an hour).** Count items with
`_hocr.html` but no `_hocr_pageindex.json.gz` in a sample of the catalog, and time BookReader's
text endpoint on one. This decides O3's fallback.

**M4 — window fetch time (network, about an hour).** Time the ±5 window in one range request on
the five §5 volumes. The plan notes it is unmeasured and it sits on the visitor's first ten
seconds.

---

## Suggested edits by plan section

| Plan § | Edit |
|---|---|
| §1, §3 | U1 scope line; C1's `settings: volume`/`window` line in the heading; O4 error copy |
| §4.4 | C5's 200-handling and slice validation; O3's no-pageindex case |
| §4.5 | Replace "reuse `sweep` unchanged" with C1: volume settings first, window fallback |
| §4.6 | Keep it a warning: do not feed it to `usable` (C3), because it misses 5–20% of listing pages |
| §4.9 | C3's `doc=` signature; C4's `book_says`; drop the "write a temp dropped file" idea in favour of passing rows to `dropped_headers` |
| §4.11 | C6 pairing order; U2's published `raw_line` and diff decomposition |
| §5 | Add `banner` and `leaf_bands` to the list of volume-level settings; add M1 and M2 |
| §6 | O1's 120 s ceiling and one-call-per-page rule |
| §7 | Add the shipped settings file; note it is generated, not read from `nyc/survey/` |
| §8 | Add `banner_rescue_off`, `usable`, `district` to the harness bars; add M1–M4 |
| §9 | Add rows for the 200-as-slice bug (C5), camera-frame pairing (C6), and the cache key (U4) |
| §10 | Insert milestone 1.5 (O2); map C1/C2/C5 to milestone 2, C3/C4 to 3, O1/O3/U4 to 6 |
| §11 | Note that C1 removes most of the need for the Advanced indent override on New York volumes |

---

## What not to change

The two-step gate; showing the page before any GPU spend; the JSON run record; the visible "Lines
not read" with dashed boxes; warn-not-block on the listing check; the explicit "not a replacement
for the published records" framing; building private first. The djvu fallback measurement in §4.4
(Durham identical, Lakeside 338 of 339 boxes) is convincing and worth keeping.

---

## Bookkeeping

- The review is lab-only, like the plan. Add to `cde-split/MANIFEST.tsv` after line 611:
  ```
  docs/IA_PAGE_DEMO_REVIEW.md	lab-only	
  ```
- The plan itself is untracked in the lab repo (`git status`: `?? docs/IA_PAGE_DEMO_PLAN.md`);
  commit the plan and this review together.
- Keep this review's numbers pinned to this checkout: if the sidecar counts change after a
  re-derive, C1's coverage table changes with them.

---

## Appendix: reading the settings

```python
def volume_settings(doc: dict) -> dict:
    """The release's line-assembly settings for one volume, from its survey sidecar."""
    f = (doc.get("harvest") or {}).get("filtered") or {}
    w = f.get("wrap_calibration") or {}
    book = doc.get("book_says") or {}
    return {
        "indent_ratio": w.get("indent_ratio"),          # None -> window fallback
        "calibrated": bool(w.get("calibrated")),
        "confirmed_marks": set(f.get("ditto_marks") or []) |
                           set(f.get("ditto_confirmed") or []),
        "race_marker": (book.get("race_marker") or {}).get("value"),
        "star_east": (book.get("star_meaning") or {}).get("value") == "eastern_district",
        "non_entry_pages": set((doc.get("non_entry_pages") or {}).get("leaves") or []),
        "listing": ((doc.get("listing") or {}).get("start_leaf"),
                    (doc.get("listing") or {}).get("end_leaf")),
    }
```

The two call sites that need the port:

```python
# sweep: same call, settings from the volume when present
s = volume_settings(doc)
sweep(..., indent_ratio=s["indent_ratio"], confirmed_marks=s["confirmed_marks"], ...)

# assemble: doc in, instead of the module-level SIDECARS read at :461
assemble(ident, pairs, doc=doc)
```
