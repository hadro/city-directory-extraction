# Handoff: stop the copy guard keeping the 4B's house-number swaps (PIPELINE #42)

**Done 2026-11-19.** What was built differs from "The fix" below in four ways, each found on the
data (ordinals, lettered houses, clean numbers only, address fields only), and `resolve_dittos`
needed a one-line fix too. The rule, the tests and every measured number are in PIPELINE.md #42;
this file is kept as the brief it was.

Written 2026-11-19 for an agent picking this up cold, in this repo
(`~/github/city-directory-extraction`). Read this, then `postprocess/copy_guard.py` (its docstring
and `judge`), then PIPELINE.md "Stage 5 — The copy guard".

## The bug, in one paragraph

The 4B model makes big house numbers smaller by moving their digits, on lines the OCR read
correctly: `804 Washington -> 280 Washington`, `817 B'way -> 187 B'way`, `769 Broadway -> 269
Broadway`, `629 -> 269`, `692 -> 269`. The copy guard exists to undo exactly this kind of rewrite
(its docs list "house numbers transposed, h 623 Grand -> h 263 Grand"), but its `toward-book` rule
keeps it. That rule says that if the model's word is printed in this volume at least `BOOK_WORD` (20)
times, at least `BOOK_RATIO` (10) times as often as the printed word it replaced, and within
`MAX_EDIT` (2) characters, the change is a repair. It is meant for words (`cartmaa -> cartman`). For
house numbers it is wrong: smaller numbers are printed more often in every directory, so almost
every swap toward a smaller number passes. A different number is a different house, however common
it is. In the address finder, such a person shows up under the wrong house and is missing from the
right one.

## Evidence (all re-checkable)

- **Page images.** The line crops of `longworthsameric1826newy:487:1` (printed `h. 629 Broadway`),
  `longworthsameric6118long:274:46` (`h. 769 Broadway`) and `trowsnewyorkcity1857trow:117:96`
  (`692 Broadway`) print what the OCR says. The records' `home_address_resolved` /
  `address_resolved` say `269 Broadway`. Crop URLs are in the records' `crop` column.
- **The guard's own verdict on those lines**, with each volume's real vocabulary: `judge("769",
  "269", vocab)` returns `toward-book` in all four volumes checked (Longworth 1836: `769` printed 2
  times, `269` 45; Trow 1857: `692` 14, `269` 152). `guard_field` leaves `269 Broadway` alone.
- **Scale.** `uv run --with duckdb==2.0.0 python results/guard_number_swaps.py` counts **12,396
  address/home fields in 110 volumes** on `data/space/records.parquet` (built 2026-11-07). That is a
  lower bound: the field's number is absent from the line, and the line prints a clean number of the
  same length, within 2 edits, just before the same street. Top volumes: `newyorkcitydirec00rode`
  751, Trow 1859 724, Trow 1863 703, Trow 1857 666.
- **The gold panel cannot see it.** `copy_guard.py --check-panel 4b-100k` gives 285 fixed, 0 broken
  both with and without the fix below (tested by patching `judge` in memory). The panel has none of
  these swaps, which is how this went unnoticed.

## The fix

In `judge` (`postprocess/copy_guard.py`, about line 165): never return `toward-book` (or
`glued-marker`) when the model wrote a number and the printed text is a number once a glued
residence marker is taken off. Tested 2026-11-19 by patching `judge` in memory, as this wrapper:

```python
    why = orig(printed, wrote, vocab)
    if why in ("toward-book", "glued-marker") and w.isdigit() and MARKER.sub("", p).isdigit():
        return None                  # a different number is a different house, however common
    return why
```

(`p`, `w` are `_squash`ed, as in `judge`.) Write it into `judge` itself, before the `toward-book`
test, not as a wrapper. **The marker part is needed:** the plain `p.isdigit() and w.isdigit()`
version was tried first and fixes `h. 769` but not `h769` or `h.769`. Those fall through to
`toward-book` on the squashed `h769`, which is within 2 edits of `269`. With the marker-aware
rule all three come back, and the panel is unchanged (285 fixed, 0 broken).

Kept by the tested rule, as they should be: `4G5 Court -> 465 Court` (an OCR letter for a digit)
and `judge("hl701", "1701")` (`glued-marker`; the `l` is a misread 1, so not all digits).

**A wrinkle to fix with it:** when the printed number has its marker glued on, the restore copies
the printed token, so the field becomes `h769 Broadway`, not `769 Broadway` as the gold data writes it.
Take the marker off a restored number (`MARKER`), and check what `assemble_records.py` does with
a leading `h` in `home_address` before deciding where that belongs.

Decide these edge cases on evidence (the guard audit, below), not by reasoning alone:
1. **Other letters in the printed number.** `l769 -> 269`: `MARKER` only takes off h, r or b, so
   `toward-book` can still keep this. See whether the audit shows any before widening the rule, and
   don't break the `4G5` kind.
2. **Ordinal streets.** `E 64th -> E 46th` would be the same bug on a street name (`e64th` vs
   `e46th` is not all digits). Not measured. Check with a query like `guard_number_swaps.py`'s on
   the street part before deciding whether the rule should cover it.
3. **Numbers the OCR really misread.** A pure digit-for-digit misread (printed `3`, really `8`) is
   rare in this OCR and was never a `toward-book` repair by design (digits are not in
   `CONFUSIONS`). Restoring the printed number there leaves what the page reads as printed, which
   is the guard's rule anyway.

**Tests to add** to `_self_test`, with a `vocab` holding `269: 45, 769: 2` (the counts that make
`toward-book` fire; without them the test passes even on the old code):
`guard_field("269 Broadway", "Gould Charles, 21 Wall h. 769 Broadway", vocab, "home_address")`
gives `769 Broadway`, and the same for `h769` and `h.769`. Run them on the old code first: they
must fail there. Also assert that `4G5 -> 465` is still kept. Keep every existing assert passing. Then `python3 postprocess/copy_guard.py --self-test` and `--check-panel
4b-100k`: **broken must stay 0** and fixed must not drop below 285.

## Re-running it on the data

The guard never overwrites the model's predictions. It writes `chunk_NNN.preds_4b-100k+guard.txt`
beside them, plus `guard_audit.tsv` per volume (every word it restored or dropped). It is
deterministic and fast (seconds per volume), so a re-run changes only what the fix changes.

**Before you start:** copy each volume's `guard_audit.tsv` aside (for example to
`data/guard_audit_before/<tier>/<volume>.tsv`), and keep the three `results/records_*.json`
summaries. The diff of the audits is the exact effect of the fix.

The three tiers that ship, as they were last assembled (2026-11-04, `results/records_*.json` record
the roots):

```bash
python3 postprocess/copy_guard.py --volumes data/volumes_books_damaged_v6 --run 4b-100k
python3 postprocess/assemble_records.py --root data/volumes_books_damaged_v6 --run 4b-100k+guard \
    --out data/records_books_damaged --summary results/records_books_damaged.json

python3 postprocess/copy_guard.py --volumes data/volumes_books_first_clean_v2 --run 4b-100k
python3 postprocess/assemble_records.py --root data/volumes_books_first_clean_v2 --run 4b-100k+guard \
    --out data/records_books_first_clean --summary results/records_books_first_clean.json

python3 postprocess/copy_guard.py --volumes data/volumes_reocr_v2 --run 4b-100k
python3 postprocess/assemble_records.py --root data/volumes_reocr_v2 --run 4b-100k+guard
#   (default --out data/records and --summary results/records_4b-100k+guard.json, as on 2026-11-04;
#    data/records/4b-100k+guard also holds run 1's five volumes, which are superseded or never ship)
```

Check `assemble_records.py --help` against this before running. The 2026-11-04 commands are not
written down verbatim anywhere; these are rebuilt from the summaries' `root` fields and
BOOKSCAN_HANDOFF.md's `--out` names.

Then the downstream rebuilds, in order:

```bash
python3 browse/build_db.py                                   # data/browse.db (Datasette), from the record files
uv run space/build_parquet.py                                # data/space/records.parquet + its two word indexes
uv run --with duckdb==2.0.0 python addresses/build.py data/space/records.parquet   # renumbering tables + data/space/crosswalk.csv
```

The last step matters. The Brooklyn renumbering crosswalk is fitted from people listed at one number
before 1871 and another after (`data/addresses/stayers.parquet`), so swapped numbers feed it wrong
anchors. Record the crosswalk's anchor count and `space/eras.py`'s self-test result before and after.

## What "done" means

1. `--self-test` passes; `--check-panel 4b-100k` shows broken 0 and fixed of at least 285.
2. `results/guard_number_swaps.py` on the rebuilt Parquet drops from 12,396 to near zero. List what
   remains, by kind.
3. The audit diff: count the new `restored` changes in number fields, and **look at 20 of them on
   the page images**, chosen at random across volumes. The printed number should be right in at
   least 19 of 20. Report the ones that are not.
4. `usable` counts in the three summaries do not move (the guard changes field text, not whether a
   line is an entry); explain any change.
5. PIPELINE.md #42 written up as DONE, with the measured numbers; the stage 5 table gets a row for
   this fix; the memory note `guard-number-swaps` updated.

## Do not

- Do not push, upload to the Hugging Face Hub, or touch the test or public Space. The v1 data
  release and the finder's data on the Hub (`NYUEngelberg/nyc-directory-finder-data`) were built
  before this fix. Re-releasing is hadro's decision (see the memory note on release decisions).
  Report and stop.
- Do not stop a server you did not start. hadro runs `serve.sh` on :8001 and often the finder on
  :7873. A rebuilt `records.parquet` needs those restarted: tell hadro, don't do it.
- Do not commit files you did not change. The working tree may hold another session's uncommitted
  work in `space/` (the renumbering wording, 2026-11-19). Stage your own paths only.
- Follow the privacy rule in your memory about example addresses when choosing examples for
  tests, docs or commit messages.
- The laptop has run into swap before: use DuckDB with `SET threads=2`, and don't run two copies
  of the finder.

## Also port it

The release pipeline repo has the same guard at
`~/github/cde-split/city-directory-pipeline/cdpipeline/postprocess/copy_guard.py` (paths in the
docstring differ, logic is identical). Port the fix and its tests there once it is done here, in
its own commit. It is pushed private to `NYUEngelberg`; do not push the port without asking.

## Not this job, but worth a line in the write-up

The guard is the safety net. The model's habit is the cause, probably learned from training data
where house numbers skew small (the synthetic generator, `data_prep/`). A future retrain could fix
it at the source; nothing here measured that.
