# Book-scan re-OCR and the 4B: what to do when NYU's results land

**Written 2026-10-22, at commit 9cde1ca.** For a model or person picking this up cold when results
come back from NYU's Torch cluster. It says what is out, how to receive each result, how to judge
it, what to do next, and the traps that have already cost a day. The deep record is
[PIPELINE.md](PIPELINE.md) #27 (the re-OCR) and #28; this file is the operating guide on top of it.
Do not follow HANDOFF.md's "Next steps" (June 2026, three cycles stale).

---

## 0. The project in one paragraph

Turn 19th- and early 20th-century city directories (Internet Archive scans) into one record per
printed entry. The chain: OCR (IA's own, or our LightOnOCR-3 re-OCR) -> the survey
(`data_prep/survey_*.py`: listing bounds, sections, page numbers, scoped listing lines per volume,
in sidecars `data_prep/survey/ia_<id>.json`) -> the 4B extractor (`Qwen3.5-4B` + LoRA `4b-100k`,
one line -> an 8-field YAML record, run on NYU Torch by `hpc/35_volumes.sbatch`) -> the copy guard
(`postprocess/copy_guard.py`) -> records (`postprocess/assemble_records.py` -> `data/records/`).
Training is settled; the frontier is whole-volume extraction at corpus scale. The single most
important operational fact: **the model never refuses**, so every non-entry line that reaches it
comes back as a confident fabricated person. `usable` (entry-shaped, a start line, on a listing
page, not eval-held-out) is the conservative record subset, and **usable records per printed
name** (for volumes that print their own count) is the volume-scale accuracy check we have.

## 1. Where things stand

| what | result | commit |
|---|---|---|
| LightOn vs IA OCR, book-scan panel (2,062 gold rows) | line exact 59.1% -> 82.8% (tesseract layer) / **83.6% (IA's words as the layer)**; 4B row EM guarded 55.2 -> 67.2 | 0186733, ea080a9, aa5e016 |
| fast-path kernels (flash-linear-attention only) | 4B **12.59 rows/s at batch 64 vs 7.58**; gold panel 67.21 vs 67.03, 4 flips all toward | 57612f7 |
| canary re-OCR (4 volumes, 8,908 tiles, 1.6 GPU-h) | imported. Scoped lines per printed name: Doggett 1845 1.005 -> **1.000**, Longworth 1826 0.944 -> **0.980**, 1876BPL 1.029 -> 1.054 (margin ads); **Trow 1907 p3 33,522 -> 104,621** scoped lines (IA's OCR had failed page by page; needed the tesseract layer) | f68b067 |
| IA-OCR coverage over the 3 remaining tiers | 3,028 of 73,826 pages under 0.5; mostly six Trow parts 1907-1914 | f68b067 |
| Torch-side staging for the full re-OCR | built and tested end to end (tiles and import byte-identical to the canary's) | 6002d70 |
| import tooling | `reocr_books.py import / coverage / facts`, `survey_adleaves.py features --merge` | 9cde1ca |

**Costs to plan with:** LightOn (vLLM, L40S) **0.53 s a tile**, ~80 s engine start a task. The 4B
**12.6 rows/s** in `venv-kernels` at batch 64 on any card (7.2 without the kernels; an H200 was
no faster than an L40S without them, unmeasured with them).

## 2. What is out at NYU (sent by hadro on or after 2026-10-22)

| | package | runbook (private artifacts; hadro shares them) | comes back as |
|---|---|---|---|
| **A. job 3: the canary's 4B pass** | `cde-volumes-books-canary.tar.gz` (9.6 MB, sha256 cd23bf11...6923): `data/volumes_books_canary` at f68b067, 19 tasks, 312,660 lines | https://claude.ai/artifact/9jx1ZeAycJR572kHrWdYv5 (job 3) | `canary-4b-preds.tar`: `data/volumes/<id>/chunk_NNN.preds_4b-100k.txt` + `.sha1`, `logs/vol-<job>_*.out` |
| **B. abbyy8-damaged re-OCR** | `cde-books-damaged.tar` (358 MB, sha256 1f8d8fa7...7291): code at 6002d70 + 35 volumes' word records | https://claude.ai/artifact/L5hhRFvo22384GUDwNkQZa | `data/reocr_tiers/answers_abbyy8-damaged/<id>.tar` (one per volume, possibly in batches) + `lighton-abbyy8-damaged-logs.tar` + a summary line |

**Update 2026-10-23: A and B are back and done** (canary scored, tier imported: PIPELINE #27). Out
now: **C. the 4B over the damaged tier** (all 35 volumes + the canary's 4 again), RESTAGED
2026-10-26 before sending with every line-assembly fix below and PIPELINE #32 (g)'s ditto dashes
(re-import 657e9c4): `cde-volumes-books-damaged-v4.tar.gz` (152 MB, sha256 f7d04180...ededf4, 258
tasks, 4,678,164 lines, ~103 GPU-h; v2 and v3 were never sent and are deleted). Comes back as
`books-damaged-4b-preds.tar`; install into `data/volumes_books_damaged_v4/`, verify the 258
`.sha1`s as in section 3 step 1, guard, and
assemble with `--out data/records_books_damaged`. Judge the canary four against job 3
(`results/records_books_canary.json`: Longworth 0.859 should rise), and the two "generaldire" Trow
volumes by the glued-entry proxy in PIPELINE #32 (a). 1876BPL and Doggett 1845 keep their earlier
wrap indent (`survey_harvest.WRAP_PINS`: a knife-edge calibration flip, measured harmful).
Also with D, optional: **the table test**, `cde-table-test.tar` (194 MB, sha256 ef27dde3...8c9a):
`hpc/lightonocr_vllm_notables.py` + `hpc/43_lightonocr_notables.sbatch` re-read task 0 (the bench's
138 gold tiles and 188 screen tiles) with table output banned, a separate job that touches nothing
D uses. Back as `notables-answers.tar`; score the slug `lightonocr-3-1b-greedy-vllm-notables` as the
vLLM parity run was (`reocr_pair.py bench <slug> --kind halves`, `post`, `score`) beside
`-vllm`, the 11 table tiles above all: the first step of PIPELINE #32 (b) 5c. NYU's copy of
`hpc/lightonocr_vllm.py` carries their `transformers==5.14.1` pin (now in ours too): never send a
copy without it.
Line-assembly work in progress elsewhere (PIPELINE #30, #32 (b)-(e)): [LINE_ASSEMBLY_HANDOFF.md](LINE_ASSEMBLY_HANDOFF.md);
fixes committed before D returns reach D's import for free. **In the code D's import will use, so
far:** the joiner's margin guard measured from the text for name-shaped lines (PIPELINE #32 (f),
survey; ~100-180 two-person composites a Trow part fewer); unread words placed where the print has
room, and leading runs kept on their tile (#32 (c), import); a side banner's glyph no longer
splits an entry from its run-over (#32 (d), import); LightOn's invented table headings ("Name,
Address") are left out (#32 (b), import); a model-read start no longer joins on the indent past the
volume's own run-overs' reach (#30, survey: banners and the next column's entries). When D lands, run `line_assembly.py tables --damage` on its
volumes: its table rate decides the Torch re-read of table tiles (#32 (b), 5c). #30's panel veto is eval-only. All of
it is in C too, restaged before sending.
Also out: **D. the LightOn re-read of the last two tiers**, `cde-books-first-clean.tar` (875 MB,
sha256 25754bd7...7ae4: word positions for 58 `first` + 17 `abbyy8-clean` volumes, written at 32ebc26;
Torch code unchanged since 6002d70), same runbook page, "Also next". ~165k + ~70k tiles, ~39 GPU-h.
Comes back as `answers_first/` and `answers_abbyy8-clean/` volume tars: receive and import as in
section 4, after PIPELINE #31 (the import on one core would take ~9 h). Watch Trow 1915/1917 (the
`_jp2.tar` frame check has seen one page) and the coverage flags (Bronx 1871, Trow 1863/1876, Trow
1914 p2).

**Update 2026-10-29: C and D are back** (C assembled to `data/records_books_damaged`, D's 61 volumes
imported, 6f5ca31; the record is in PIPELINE #27 after "Staged for the 4B 2026-10-24"). Out now:
**round 11**, `cde-table-reread.tar` (3.9 MB, sha256 6cb34058...2673, code at 0c31a09), runbook
section "Round 11" on the damaged-tier page (v7): (a) the 41,904 tiles of D that LightOn read as
tables, re-read with tables banned (slug `lightonocr-3-1b-greedy-vllm-notables`; PIPELINE #32 (b)
5c); (b) the 14 BPL volumes Pillow 10.4.0 cannot decode, tiled under 12.3.0 (hadro, 2026-10-29: same
pixels and JPEG bytes where both decode) and read whole under the same slug. Comes back as
`answers-round11.tar` (= `data/reocr_tiers/answers_first-bpl14/<id>.tar` + the re-read's answer files
at their own paths) and `logs-round11.tar`. On arrival: untar the outer into scratch, check paths,
extract; then
```bash
python3 data_prep/reocr_books.py import --ids <D's 61> --prefer lightonocr-3-1b-greedy-vllm-notables
python3 data_prep/reocr_books.py import --ids <the 14 BPL> --slug lightonocr-3-1b-greedy-vllm-notables
```
Judge the re-read against this import (commit first, then `facts --against HEAD`), and by
`eval/line_assembly.py tables --damage` on Trow 1915, 1917 and 1922/23 p1: the invented `, ` (28,494
/ 24,437 / 12,548) and lost ditto marks (678 / 722 / 1,239) should fall. If it shows a clear gain,
consider the damaged tier's 6,318 table tiles too (its zips are pruned; hadro: only on a clear gain).
NYU must NOT prune the first / abbyy8-clean / BPL tiers until round 11 is imported; confirm then.
Ogden's versos are now non-entry by leaf (eec4bf0). The tesseract layer is done (f2e86c3): Trow
1914 vol 2 model-only 64.5% -> 6.0%; Flushing 1891/92's 12.5% is margin ads, not a failed layer.
**Before D's re-import after round 11, two things** (PIPELINE #32's
`calibrate_indent` hysteresis, which D's first import skipped and which moved five volumes'
wrap thresholds; and #33, the bulleted run-over, if it is understood by then). The page-level
tesseract layer for pages IA failed in part (`reocr_books.py pages --failed`, 2026-10-29) is
built for D and is picked up by that re-import. Re-importing D after round 11 keeps both (the import uses `data/reocr_books_tess/` wherever it
exists). The runbook sent to NYU is `hpc/runbooks/round11.md` (068cae3).

**Update 2026-10-30: round 11 is back and imported** (PIPELINE #27, "Round 11"). D's 61 volumes
re-imported with the re-read preferred, the 14 BPL volumes imported for the first time; no listing
bounds moved; two-entry cells on Trow 1915/1917/1922-23 fell 39-43%. Banning tables pushes 0.43% of
tiles into a `<figure>` description (and 0.27% of ordinary first reads already were): the import now
treats such an answer as no reading (`reocr_pair.figure_only`). 1875BPL's threshold move to 3.0 was
read on the page and pinned. **Next, in this order:** (1)+(2) STAGED 2026-10-30, for hadro to
send: **round 12**, `hpc/runbooks/round12.md` + runbook page v8 section "Round 12", package
`cde-round12.tar` (0.7 MB, sha256 5dd1c569...9eac7: only the shard lists, 6,318 tiles in 4 tasks,
built by `books_shards.py volumes_abbyy8-damaged.tsv --slug ...-notables --tables`). Step 1 tells
NYU to prune the first, abbyy8-clean and BPL tiers and delete their zips (keep every `answers_*`
tar); steps 2-5 re-download the damaged tier's 35 zips, re-cut (STAGED moved aside; boxes.json and
columns.json must compare equal to the saved copies before reading), re-read with tables banned,
and send back `answers-round12.tar` (the re-read's answer files at their own paths). On arrival:
check paths, extract, `reocr_books.py import --tier abbyy8-damaged --prefer
lightonocr-3-1b-greedy-vllm-notables` (save the before dumps first; commit first); (3) when it lands,
re-import the damaged tier once (re-read + the figure fix) and send a DELTA 4B job, only the lines
with no prediction in `data/volumes_books_damaged_v4` (~1% of its 4.68M lines by D's measure; the
delta script is not written yet, see PIPELINE #27 "What a re-import would cost the 4B"); the canary
(4 volumes, 22 figure tiles) likewise, with `--root data/reocr_books_halves`; (4) the 4B over D's
61 + the 14 BPL (a full first pass: 8,564,738 + 1,840,829 lines, ~189 + ~41 GPU-h at 12.6 rows/s,
`prep_volumes.py --plan`).

**Update 2026-10-31: (4) is STAGED and added to round 12, and (3)'s delta tool is written.**
hadro sends both packages together. The 4B package: `data/volumes_books_first_clean` (lines staged
at 0e384e7; 75 volumes = `volumes_first.tsv` + `volumes_abbyy8-clean.tsv`, 557 tasks of 20,000,
10,405,567 lines, ~229 GPU-h), `cde-volumes-books-first-clean.tar.gz` (318 MB, sha256
c1680577...228ea9), steps 6-9 of `hpc/runbooks/round12.md` and runbook page v9. It comes back as
`first-clean-4b-preds.tar`: check its paths in scratch, install into
`data/volumes_books_first_clean/` (never another staging), check the 557 `.sha1`s, then
`copy_guard.py --volumes data/volumes_books_first_clean --run 4b-100k` and assemble with
`--root data/volumes_books_first_clean --out data/records_books_first_clean`. **This staging is
the release freeze for line assembly** (the "Two-Week Release Plan" doc's recommendation,
applied when hadro said go ahead on 2026-10-31): a fix after 0e384e7 reaches these volumes
through a delta job, never a restage.
The delta (PIPELINE #27, "What a re-import would cost the 4B"): `hpc/delta_volumes.py` (bef90f5).
When round 12 is back and the damaged tier is re-imported, stage the 39 in full as
`data/volumes_books_damaged_v5`, then `delta_volumes.py stage --new data/volumes_books_damaged_v5
--old data/volumes_books_damaged_v4 --out data/volumes_delta_damaged`; pack it with
`hpc/35_volumes.sbatch` (it takes `VOL` now) so it runs as `VOL=$DATA/volumes_delta` beside the
big job; on return, `merge` into `_v5`, then guard and assemble as usual.

**Update 2026-11-03: round 12 is back and imported (f92f7b7); round 13 is staged, NOT SENT.**
Both halves arrived (`~/Downloads/to_josh_20261102` re-read, `_20261103` the 4B; all sha256s match).
(1) The 4B over the 75 volumes: 557 predictions in `data/volumes_books_first_clean/` (sha1 + counts
all match; logs in `data/nyu_logs/round12/`), guarded, assembled to `data/records_books_first_clean`
(summary `results/records_books_first_clean.json`: 10,405,567 rows, 9,131,916 usable). (2) The
damaged tier re-imported with the re-read preferred, the canary re-imported for the figure fix
(`--root data/reocr_books_halves --page-dir data/reocr_books`: the canary's page layer is NOT the
default); a caption-page rule came with it (PIPELINE #27, "Round 12"). (3) Staged for the delta:
`data/volumes_books_damaged_v5` (39 volumes, 4,682,308 lines, at f92f7b7) and
`data/volumes_delta_damaged` (99,968 prompts, 5 tasks, ~2.2 GPU-h), packed as `cde-round13.tar.gz`
(3.4 MB, sha256 fb90b429...0d0c6, with the `VOL`-aware `35_volumes.sbatch`); runbook
`hpc/runbooks/round13.md` + page v10 "Round 13" (also tells NYU to prune the damaged tier and
delete its zips). **On return** (`delta-4b-preds.tar`): check paths in scratch, put the 5
predictions + sha1s into `data/volumes_delta_damaged/delta/`, then
`python3 hpc/delta_volumes.py merge --new data/volumes_books_damaged_v5 --old
data/volumes_books_damaged_v4 --delta data/volumes_delta_damaged`, `copy_guard.py --volumes
data/volumes_books_damaged_v5 --run 4b-100k`, and assemble with `--root
data/volumes_books_damaged_v5 --out data/records_books_damaged` (v5 replaces v4 as that tier's
root; the export rule's "newest re-OCR only" then reads v5).

**Update 2026-11-03 (evening): round 13 RESTAGED over all three re-OCR'd tiers, NOT SENT; the
paragraph above is superseded.** PIPELINE #35 batch 3 (dec98af: cut tiles pasted back at import, an
entry inside its column is no banner) changed the lines of every re-OCR'd volume, so all were
re-imported with their last settings (114 book volumes re-dumped, 39 microfilm re-harvested only:
the microfilm tier was NOT re-dumped, so it still lacks #32's import changes) and staged afresh:
`data/volumes_books_damaged_v6` (39 volumes, 4,755,462 lines), `data/volumes_books_first_clean_v2`
(75, 10,511,908) and `data/volumes_reocr_v2` (39, 508,836). ONE delta over the three,
`data/volumes_delta_round13` (287,920 prompts, 15 tasks, ~6.3 GPU-h; 15,472,635 lines reuse a
prediction), packed as `cde-round13.tar.gz` (11.6 MB, sha256 16243949...bbd8e; the old 3.4 MB
package is superseded). `_v5` and `data/volumes_delta_damaged` are dead: delete them once round 13
is back. **On return** (`delta-4b-preds.tar`): check paths in scratch, put the 15 predictions +
sha1s into `data/volumes_delta_round13/delta/`, then per tier (merge takes one `--new`):
```bash
python3 hpc/delta_volumes.py merge --new data/volumes_books_damaged_v6 --old data/volumes_books_damaged_v4 --delta data/volumes_delta_round13
python3 hpc/delta_volumes.py merge --new data/volumes_books_first_clean_v2 --old data/volumes_books_first_clean --delta data/volumes_delta_round13
python3 hpc/delta_volumes.py merge --new data/volumes_reocr_v2 --old data/volumes_reocr --delta data/volumes_delta_round13
for v in books_damaged_v6 books_first_clean_v2 reocr_v2; do python3 postprocess/copy_guard.py --volumes data/volumes_$v --run 4b-100k; done
```
then assemble each with its new root: `--root data/volumes_books_damaged_v6 --out
data/records_books_damaged`, `--root data/volumes_books_first_clean_v2 --out
data/records_books_first_clean`, and the reocr tier `--root data/volumes_reocr_v2` to wherever
`data/volumes_reocr` assembled (`data/records/4b-100k+guard`; check its summary before
overwriting). Then the release's export rule must read the new roots.

**Update 2026-11-04: round 13 is back and assembled; the paragraph above is done.**
`~/Downloads/to_josh_20261104` (sha256 `0d640062...5e1e61e1fa` matches; NYU job 21824354, 15 tasks,
8.2 GPU-h on L40S at 9.77 rows/s against round 12's 12.31, cause unknown; logs in
`data/nyu_logs/round13/`). NYU's tar says `data/volumes_delta/`: the 15 predictions went into
`data/volumes_delta_round13/delta/`, every sha1, chunk and count matching (287,920). The three merges
reused 15,472,635 predictions (exactly the staged `reused`) and took 303,571 lines from the delta
(some prompts recur). Guarded, assembled to the three new roots, and then re-assembled after
PIPELINE #38 (a second column margin seeded by surname lines). Usable, round 12 -> round 13 ->
round 13 with #38:

| tier | round 12 | round 13 | + #38 |
|---|---|---|---|
| damaged (`_v6`) | 4,284,248 | 4,357,546 | 4,439,308 |
| first + clean + BPL14 (`first_clean_v2`) | 9,131,916 | 9,228,283 | 9,282,947 |
| reocr (`reocr_v2`) | 442,071 | 451,946 | 454,510 |

Round 13's own gains are #35 batch 3's: Trow 1914 p1/p2/p3 +12-14% usable each, Longworth
1798-1840 +4-6% (1826 0.897 -> 0.921, 1813 0.897 -> 0.932 per printed name). Doggett 1845 and 1876BPL
hold at 0.982. The only volume down was Trow 1909 p1 (-187), which is how #38 was found. `_v5` and
`data/volumes_delta_damaged` are deleted, and so are the three stagings round 13 replaced
(`data/volumes_books_damaged_v4`, `data/volumes_books_first_clean`, `data/volumes_reocr`, deleted
by hadro): the next delta's `--old` is the three new roots. browse.db now holds the first/clean
tier too (`browse/sources.toml`): 16,087,138 rows, 25.7 GB, every root's count equal to its
summary. The finder's Parquet: 15,497,151 rows, 547 MB, the new root kept for Doggett 1845,
1906BPL and Mercein; searching it took 9-14 s until PIPELINE #39 (fixed 2026-11-04: a word
index beside it, `records.words.parquet`, 1.5-2.5 s on 2 threads). NOT YET DONE: the release
export's roots.

**Update 2026-11-23: round 14 STAGED, NOT SENT (runbook `hpc/runbooks/round14.md`, page "Round
14").** PIPELINE #47 (the joiner no longer glues the next entry under a dash-led one) and the
microfilm re-dump with `reocr_pair.py dump --film` (#35: the import fixes the book scans had, less
the film's specks) changed the lines of every re-OCR'd volume. Microfilm re-dumped in place
(`--root data/reocr_halves --film`, 4 workers), then the import's post-dump steps over all 153
(`survey_harvest --rederive`, `survey_derive` bounds/pages/sections/scope, `survey_adleaves
features --merge` + `inventory --write`): no listing bound moved; 4 microfilm leaves left the
non-entry list. Staged `data/volumes_books_damaged_v7` (4,766,190 lines), `_first_clean_v3`
(10,530,646) and `data/volumes_reocr_v3` (506,712); ONE delta `data/volumes_delta_round14`:
80,673 prompts, 5 tasks.

**RESTAGED 2026-11-29, still before sending (PIPELINE #49, 34c6a1b).** The 2026-11-29 page audit
found the film re-dump had glued 841 pairs of microfilm entries. The joiner now refuses those on
the 39 film volumes (`reocr.film` in the sidecar), which were re-derived (`survey_harvest
--rederive --ids <the 39>`, `survey_derive` bounds/pages/sections/scope, `survey_adleaves features
--ids <the 39> --merge` + `inventory --write`: no listing bound, page claim or non-entry page
moved) and restaged as `data/volumes_reocr_v3` (508,307 lines; the book stagings untouched). Then
the delta again, same arguments: **81,399 prompts, 5 tasks, ~1.8 GPU-h** (15,723,545 of
15,805,143 lines reuse a prediction; the book volumes' 65,705 prompts identical), packed as
`cde-round14.tar.gz` (2.9 MB, sha256 51c7574c...a657f0cfe1; data only, NYU keeps round 13's
sbatch; the runbook has them delete round 13's `data/volumes_delta` first). The first staging is
kept as `data/volumes_reocr_v3.pre-neighbour`, `data/volumes_delta_round14.pre-neighbour` and
`cde-round14.pre-neighbour.tar.gz`, with the 39 volumes' old `_lines`/`_dropped`/`_listing` and
the ad-leaf features in `data/r14fix_backup_20261129/`: delete them once round 14 is merged.
**On return**
(`delta-4b-preds-round14.tar`): check paths in scratch, put the 5 predictions + sha1s into
`data/volumes_delta_round14/delta/`, then
```bash
python3 hpc/delta_volumes.py merge --new data/volumes_books_damaged_v7 --old data/volumes_books_damaged_v6 --delta data/volumes_delta_round14
python3 hpc/delta_volumes.py merge --new data/volumes_books_first_clean_v3 --old data/volumes_books_first_clean_v2 --delta data/volumes_delta_round14
python3 hpc/delta_volumes.py merge --new data/volumes_reocr_v3 --old data/volumes_reocr_v2 --delta data/volumes_delta_round14
for v in books_damaged_v7 books_first_clean_v3 reocr_v3; do python3 postprocess/copy_guard.py --volumes data/volumes_$v --run 4b-100k; done
```
then assemble each with its new root (`--out data/records_books_damaged`, `data/records_books_first_clean`,
and the reocr tier to `data/records`, with the summaries as in GUARD_NUMBERS_HANDOFF), then
`browse/build_db.py --rebuild` (25.4 GB; check free disk first) and tell the finder session,
which rebuilds the Parquet and uploads to the Hub. PIPELINE #48's carry rule rides this
re-assembly: `assemble_records` passes `lost_marks=True` (it switches itself on for 1906-1908BPL
only; checked on the current records, 1908BPL 7,309 name_resolved change and no other field,
1904BPL none). Once merged, the three old roots
(`_v6`, `_first_clean_v2`, `reocr_v2`) can go.

**Update 2026-11-30: round 14 is back, merged, guarded and assembled, and browse.db, the finder's
Parquet and the renumbering tables are rebuilt; the paragraph above is done but for the Hub.** `~/Downloads/to_josh_20261130` (sha256 `03027e35...52d3fd03` matches; NYU job
25156083, 5 tasks, 2.2 GPU-h on L40S, 9.9-11.4 rows/s on the full tasks; NYU's reading of round 13's
slowdown: it follows the delta's lines, not the nodes; logs and notes in `data/nyu_logs/round14/`).
Every sha1 and record count matches (81,399). The merges reused 15,723,545 predictions (exactly
the staged `reused`) and took 81,598 lines from the delta. The commands above, run as written
(assembly at 41afed6). Usable, before -> after:

| tier | before (2026-11-21) | round 14 |
|---|---|---|
| damaged (`_v7`) | 4,441,659 | 4,451,082 (+9,423) |
| first + clean + BPL14 (`first_clean_v3`) | 9,481,193 | 9,492,608 (+11,415) |
| reocr (`reocr_v3`) | 454,028 | 459,628 (+5,600) |

#47's splits show in the Trows (1915 +3,766, 1917 +1,716, 1914 p2 +934) and Brooklyn 1909-1912;
#49's in Lain 1858-59 (0039 +1,207, 0040 +1,218); #48's carry in 1906-1908BPL only (carried
+2,518/+3,159/+3,212). No volume lost more than 7 usable. The four duplicate-scan decisions of
2026-11-25 still hold (each kept scan has more usable lines). `browse/sources.toml` and
`space/build_parquet.py` name the new roots.

Built after it, from the worktree with d032118 (the duplicate stamps) cherry-picked as 38953cd:
`browse/build_db.py --rebuild --db <main checkout>/data/browse.db` (42 min; 16,116,075 rows,
records 15,301,390, records_superseded 814,685; 26.8 GB; its `source_file` paths are absolute,
since the worktree's data/ is symlinks, so the next incremental build reloads every file);
`space/build_parquet.py`: 15,022,096 rows (+27,700), 148 volumes (the same set), usable
13,932,651 (+23,540), the previous files in `data/space/prev_2026-11-30/`;
`addresses/build.py`: anchors 41,388 -> 41,808, `crosswalk.csv` 8,933 anchors with one changed
(Gold st, 36->41 now 34->42), `eras.py` self-test passes. The hub's `space/known_answers.py`: 8/8
on the new build. On the Hub 2026-11-30: dataset `NYUEngelberg/nyc-directory-finder-data` commit
`0b50410` (after `7bc69b2`) holds the three Parquets and `crosswalk.csv`, each LFS sha256 (the
CSV's git blob) equal to the local file's (records `aacc0a74...`, words `3e07a7d2...`, terms
`c60f86c1...`); the public Space restarted, RUNNING, still on `f84d787`. On the live Space: Lain
1858's `Fitzgerald William, laborer, h. 234 Water` (`micro_IABROOKLYN_0039:142:73`) is listed under
**304** Water st, not 234: the finder files a Brooklyn number before 1875 under today's number, and
the crosswalk maps old 234 to new 304 (the old data had it as `taborer, hy 284 Weiter`, under
neither). 45 Fulton's three known answers and 146 Berkeley pl's two are listed. Hub repo
`releases/v1.toml` names the new roots (caebff0, not pushed). The test Space keeps the old data.

**Update 2026-12-14: round 15 STAGED, NOT SENT (runbook `hpc/runbooks/round15.md`, page "Round
15").** PIPELINE #50: the release's fix 3 (`banner` no longer cuts a long entry on a one-column
page) ported to the lab (775e70f), all 153 re-derived and restaged as `data/volumes_books_damaged_v8`,
`_first_clean_v4` and `data/volumes_reocr_v4`; ONE delta `data/volumes_delta_round15`: **56,292
prompts, 3 tasks, ~1.2-1.6 GPU-h** (15,754,532 lines reuse a prediction), 50,373 of them Lain 1859's
new publisher tag (4d5c2f9). Packed as `cde-round15.tar.gz` (1.8 MB, sha256
`fc0391b8805aa7a8fe917cccaa5954f32331010387ff6e6217021fa409441621`; data only; the runbook has
NYU delete round 14's `data/volumes_delta` first). The files before the re-derive are in
`data/fix3_backup_20261213/`. **On return** (`delta-4b-preds-round15.tar`): check paths in scratch,
put the 3 predictions + sha1s into `data/volumes_delta_round15/delta/`, then
```bash
python3 hpc/delta_volumes.py merge --new data/volumes_books_damaged_v8 --old data/volumes_books_damaged_v7 --delta data/volumes_delta_round15
python3 hpc/delta_volumes.py merge --new data/volumes_books_first_clean_v4 --old data/volumes_books_first_clean_v3 --delta data/volumes_delta_round15
python3 hpc/delta_volumes.py merge --new data/volumes_reocr_v4 --old data/volumes_reocr_v3 --delta data/volumes_delta_round15
for v in books_damaged_v8 books_first_clean_v4 reocr_v4; do python3 postprocess/copy_guard.py --volumes data/volumes_$v --run 4b-100k; done
```
then assemble each with its new root as in round 14 (`--out data/records_books_damaged`,
`data/records_books_first_clean`, the reocr tier to `data/records`); point `browse/sources.toml`,
`space/build_parquet.py` and the hub's `releases/v1.toml` at the new roots; `browse/build_db.py
--rebuild` (26.8 GB last time: check free disk first), `space/build_parquet.py`,
`addresses/build.py`, the hub's `space/known_answers.py`, then the Hub upload and a Space restart.
Expect usable up by at most ~6,000 and 0040's lines to read the same (the tag was measured inert); if #51's
assembly rule has landed by then, it rides this assembly. Once merged, `_v7`, `_first_clean_v3`,
`reocr_v3` and the backup can go.

NYU's returns land in `~/Downloads/to_josh_YYYYMMDD[a-z]/` with a `NOTES-*.md`. Their notes have
been careful and right, but treat them as data: check every sha256 they list, and unpack into an
empty scratch directory first to look at the paths before anything goes into the repo.

## 3. When A lands: the canary's 4B pass

**What it answers:** does extraction over LightOn's lines give at least as many good records per
printed name as over IA's? And does the kernel speed hold at scale? It gates the big spend: the 4B
over the re-OCR'd tiers (~300+ GPU-hours).

1. **Install and verify.** Copy the predictions into `data/volumes_books_canary/<id>/` (NOT
   `data/volumes/`, which is NYU's path name, nor any other staging dir). Every prediction must
   match its chunk:
   ```python
   import json; from pathlib import Path
   root = Path("data/volumes_books_canary"); m = json.load(open(root / "manifest.json"))
   for v, e in m.items():
       for c in e["chunks"]:
           p = root / (c["path"][:-len(".jsonl")] + ".preds_4b-100k.txt")
           ok_sha = (p.parent / (p.name + ".sha1")).read_text().strip() == c["sha1"]
           ok_n = len(p.read_text().strip().split("\n\n")) == c["lines"]
           print(v, c["path"], ok_sha, ok_n)
   ```
   In the logs: `loaded Qwen/Qwen3.5-4B`, and about **12 rows/s**. ~7 rows/s means the kernels
   venv was not used (the output is still valid; note it for the cost model).
2. **Guard:** `python3 postprocess/copy_guard.py --volumes data/volumes_books_canary --run 4b-100k`
3. **Assemble into a separate place**, so run 1's IA-text records for Doggett 1845
   (`data/records/4b-100k+guard/doggettsnewyorkc1845dogg.*`, root `data/volumes_run1`) stay as the
   before:
   ```bash
   python3 postprocess/assemble_records.py --root data/volumes_books_canary --run 4b-100k+guard \
       --out data/records_canary --summary results/records_books_canary.json
   ```
4. **Evaluate.** `results/records_books_canary.json` has, per volume, `rows`, `usable`,
   `entry_shaped`, `roles`, `stated_name_count`, `usable_per_stated_name`.

   | volume | printed names | before | expect |
   |---|---|---|---|
   | Doggett 1845 | 61,333 | **0.984** usable per name on IA's text (run 1; PIPELINE stage 6) | about the same; a drop below ~0.96 is a regression to explain |
   | Longworth 1826 | 27,000 | never extracted; scoped lines/name 0.944 -> 0.980 | usable/name up toward ~0.95 |
   | 1876BPL | 114,724 | never extracted; scoped 1.054 (includes margin ads) | usable/name at or under ~1.0: the ads should fail `entry_shaped`. **Over ~1.03 means ad copy is becoming usable records**: look |
   | Trow 1907 p3 | no count (part of an edition) | IA-era scoped lines 33,522 | usable roughly 3x IA's; read a sample |

   Then look at records, not just counts. `bash browse/serve.sh` serves `data/records/*/*.jsonl.gz`
   (see `browse/sources.toml`; add `data/records_canary` or assemble there temporarily), with each
   line's image beside it. Read ~30 random usable records per volume against their images, and
   every 1876BPL record whose `raw_line` reads like ad copy ("WM. KNABE", "Warerooms").
5. **Decide.** If Doggett holds and nothing shows fabrication rising, the 4B goes over each
   re-OCR'd tier as its import completes (section 4, step 8). If 1876BPL's margin ads leak into
   `usable`, fix that first (section 6, proposal 2): it would recur in every Lain/BPL volume of
   the first tier.

## 4. When B lands: the abbyy8-damaged re-OCR

1. **Receive.** Check sha256s if listed, `tar tf` each `<id>.tar` (paths must start
   `data/reocr_tiers/<id>/`), then extract at the repo root. Each volume gets
   `data/reocr_tiers/<id>/` with `boxes.json`, `columns.json`, `STAGED` and its answers (no tiles).
   `python3 hpc/books_shards.py data/reocr_books_records/volumes_abbyy8-damaged.tsv` works here
   too: it must say `0 without an answer` for every volume received.
2. **Read the GPU logs:** per task `done N, failed F (L looped)`. The canary ran 0.10% loops and
   1 EMPTY in 8,908. Much more in one volume means a layout no one has looked at.
3. **Find the failed-OCR volumes first:**
   `python3 data_prep/reocr_books.py coverage --tier abbyy8-damaged`. Flagged (median < 0.8 or a
   tenth of pages < 0.5): expected **trowsgeneraldir1908p2trow, trowsgeneraldir1908p3trow,
   trowsgeneraldire19073trow, trowsgeneraldire19091trow**. For each, build the tesseract layer
   before importing (it needs the page images on the Mac, ~0.5 GB of zip and ~1.5 GB of pages per
   volume, so one volume at a time and delete after; check `df -h`):
   ```bash
   VP=~/github/directory-pipeline/.venv/bin/python          # system python3 has no PIL
   python3 data_prep/reocr_books.py download --ids X          # -> data/reocr_zips/X_jp2.zip
   $VP data_prep/reocr_books.py pages --ids X                 # -> data/reocr_books/X/ (JSON + JPEG)
   $VP data_prep/reocr_books.py tesseract --ids X --workers 6 # -> data/reocr_books_tess/X/ (~45 min / 400 pages)
   rm data/reocr_books/X/*.jpg data/reocr_zips/X_jp2.zip
   ```
4. **Commit the sidecars** (so `HEAD` is the before), then import:
   ```bash
   python3 data_prep/reocr_books.py import --tier abbyy8-damaged
   ```
   Per volume it runs `reocr_pair.py dump` (IA's words from `data/reocr_books_records/`; the
   tesseract layer from `data/reocr_books_tess/` wherever a volume has it, page by page via
   `better_layer`), then `--rederive`, `survey_derive.py` bounds/pages/sections/scope, the non-entry
   pages (`features --merge`, `inventory --write`), then prints `facts --against HEAD` and the
   volumes whose model-only share is over 10% (they want step 3; then `import --ids` them again).
   Volumes not yet received are left out, so it can run batch by batch.
5. **Evaluate per volume.**
   - The dump's own line: tiles answered, lines model / tesseract / model-only / bleed, and
     `<- look at this volume's pages` where loops or table mode run high.
   - `facts`: **listing bounds must not move** (a re-OCR changes text, not where the listing
     starts); scoped lines should rise, a lot on failed-OCR volumes; model-only well under 0.1.
   - Printed counts are sparse in this tier: `trowsgeneraldir1903p1trow` states 405,264 for the
     whole 1903 edition, so compare it against the sum of the 1903 parts' scoped lines.
   - Read a few pages: a volume's `data/survey_ocr/<id>_listing.jsonl.gz` rows carry `leaf` and
     `bbox`; set one leaf's lines beside its IIIF image
     (`https://iiif.archive.org/iiif/<id>$<leaf>/full/max/0/default.jpg`).
6. **Commit** the sidecars and `results/adleaf_inventory.json`, with the per-volume numbers in the
   message and a short record in PIPELINE #27.
7. **The other two tiers** — first do PIPELINE #31 (parallel dumps and two no-change speedups):
   the damaged tier's import ran 4.5 h on one core, and these two tiers are about twice its pages.
   They need only new records: `python3 data_prep/reocr_books.py records --tier
   first` (and `abbyy8-clean`), a tar of the new `data/reocr_books_records/*.records.jsonl.gz` +
   `volumes_<tier>.tsv` (plus `data_prep/*.py` and the five hpc files if any changed since
   6002d70), and the same runbook with the tier's name. first: 58 volumes, ~37 GB of zips,
   ~25 GPU-hours; abbyy8-clean: 17 volumes, ~13 GB of zips plus Trow 1915/1917's tars, ~16
   GPU-hours. Coverage flags there: Bronx 1871 (perhaps a layout effect), Trow 1863 and 1876
   (median ~0.7, few low pages, perhaps the proxy's line pitch), Trow 1914 p2 (clean tier).
8. **Stage the tier for the 4B**, once its import is committed: `python3 hpc/prep_volumes.py --ids
   <the tier's ids> --chunk 20000 --out data/volumes_<tier>` (a NEW directory), pack with
   `COPYFILE_DISABLE=1 tar -czf cde-volumes-<tier>.tar.gz -s ',^data/volumes_<tier>,data/volumes,'
   data/volumes_<tier>`, and write a runbook like job 3: stash `tasks.txt`, `manifest.json` AND
   `staging.json` before unpacking; submit with `--export=ALL,TASK_OFFSET=0,VENV=$PROJECT/venv-kernels,BATCH=64`;
   build the send-back list from `manifest.json`.

## 5. The traps, each of which has cost time

- **Never restage a sent package's directory in place.** The `.sha1` beside each prediction is the
  only alignment check between a prediction and its chunk. New staging, new directory.
- **Never glob `data/records/<run>/` for a per-run total**: it holds several roots (every row has a
  `root` field). Select volumes.
- NYU's `data/volumes/` holds many runs' chunks and predictions under the same names. Their
  send-back must be built from `manifest.json` (they do this), and a package's tar overwrites
  `tasks.txt`, `manifest.json` and `staging.json` there.
- **System `python3` has no PIL.** Image work (`reocr_books.py pages/tesseract`,
  `reocr_columns.py stage`) uses `~/github/directory-pipeline/.venv/bin/python` (Pillow 10.4.0,
  numpy 2.0.2, the same pins `hpc/books_tiles.py` uses); `hpc/books_tiles.py` runs under `uv run`.
- On macOS a multiprocessing pool cannot run from a script fed on stdin (`python - <<EOF`): the
  spawned workers try to re-import `<stdin>` and hang. Write the script to a file.
- `reocr_pair.py dump` renames IA's dump to `<id>_words.ia.jsonl.gz` once and always reads that as
  its source, so re-importing is safe and idempotent (checked on Longworth 1826).
- `survey_adleaves.py features --ids` without `--merge` overwrites the corpus features file with
  only those volumes. `import` passes `--merge`.
- `facts --against HEAD` is the before only if the sidecars were committed before the import.
- **Trow 1915/1917's `_jp2.tar` holds IA's cropped, upright pages**, not the camera frames IIIF
  serves; `hpc/books_tiles.py` checks every page image against its word record's `page_size` and
  stops a volume that does not match. Only one page of 1915 has been through it.
- Gold pages stay in the volumes, tagged `context.eval_holdout`, and are excluded from `usable`.
  Never train on harvested lines without a line-level gold guard (neighbouring editions reprint
  5-30% of gold lines verbatim).
- Torch: compute nodes have no network; downloads on the DTN, pinned to `dtn012`; `/scratch` holds
  5 M files / 5 TB and is purged after 60 days without access.
- The Mac's disk has run under 15 GB free; the re-OCR answers, dumps and records grow with every
  tier.

## 6. Proposals to weigh once the results are in

Ranked by what they unblock; each needs the results above to decide.

1. **The 4B over each re-OCR'd tier**, with the kernels, as soon as its import is committed and
   section 3 has passed. The line counts will rise (Trow 1907 p3 tripled), so re-estimate the
   GPU-hours from the staging plan (`prep_volumes.py --plan`) rather than from the ~315 quoted
   for IA's line counts.
2. **Margin advertising** (Lain/BPL's "WM. KNABE & CO." side panels, now read cleanly as lines):
   if section 3 shows them reaching `usable`, filter them before the 4B. They sit outside the
   column's text margin, but `synth_line` gives model-only lines the margin's x, so geometry alone
   may not catch them; a short-uppercase/no-address shape test on model-only lines is a cheaper
   first try.
3. **The tesseract fallback at scale.** ~5,000 pages across ~10 volumes is fine on the Mac. If
   coverage flags many more in the first tier, consider a Torch CPU stage, but Torch has no
   tesseract module; it would need a container or conda build.
4. **Small import defects, measured on the canary:** LightOn's own Markdown notes ("Type: table",
   "Advertisement", "Figure - ...": 23 lines in 1876BPL) and a single-row Markdown table `untable`
   cannot split (1 tile; keeps IA's lines). Worth a filter only if they show up in `usable`.
5. **1876BPL's wrap calibration declined on LightOn's text** (indent ratio 1.5 -> 3.0, joins
   21,102 -> 18,046); LightOn joins most run-overs itself, but count unjoined lowercase-start lines
   per volume after the 4B.
6. **causal-conv1d** for the rest of the fast path: it needs nvcc, which Torch's login nodes lack;
   ask NYU only if the 4B's cost becomes the constraint.
7. **Older open items, still open** (PIPELINE "# Next steps"): #28 step 5, re-measuring the thin
   tier's 30.1% fabrication rate on the reocr tier's records (sizes the page-type classifier /
   typesafe.ai Jev decision); running the band rule on Brooklyn 1912 (566 leaves); 0046's OCR
   recall shortfall (5,978 rows for 7,345 names); **backing up the re-OCR outputs to Hugging Face
   before NYU's /scratch purge (~mid-December 2026)**, which waits on hadro's public/private
   decision; and #10, a whole-volume gold slice, still the highest-value expensive item.

## 7. Where things are

| | path |
|---|---|
| canary tiles + LightOn answers | `data/reocr_books_halves/` (boxes.json, answers beside tiles) |
| canary page records + images; tesseract layer | `data/reocr_books/<id>/`, `data/reocr_books_tess/<id>/` |
| per-volume word records for Torch; volume lists | `data/reocr_books_records/<id>.records.jsonl.gz`, `volumes_<tier>.tsv` |
| Torch-path answers (after B) | `data/reocr_tiers/<id>/` |
| canary 4B staging (sent as A) | `data/volumes_books_canary/` |
| survey dumps; IA's originals | `data/survey_ocr/<id>_words.jsonl.gz`; `<id>_words.ia.jsonl.gz` |
| kernel test inputs, outputs, scores | `data/kernel_test/` (`scores.json`) |
| image archives fetched on the Mac | `data/reocr_zips/` |
| scripts, Mac side | `data_prep/reocr_books.py` (records, pages, tesseract, coverage, import, facts), `data_prep/reocr_pair.py` (dump), `hpc/prep_volumes.py` |
| scripts, Torch side | `hpc/41_books_download.sh`, `hpc/42_books_tiles.sbatch` + `hpc/books_tiles.py`, `hpc/books_shards.py`, `hpc/books_pack.py`, `hpc/39_lightonocr.sbatch` (ENGINE=vllm), `hpc/35_volumes.sbatch` |
| runbooks (artifacts) | canary + job 3: https://claude.ai/artifact/9jx1ZeAycJR572kHrWdYv5; damaged tier: https://claude.ai/artifact/L5hhRFvo22384GUDwNkQZa; earlier: microfilm re-OCR https://claude.ai/artifact/DiSuWZ1ax6mT9a5RSXncbn, reocr tier 4B https://claude.ai/artifact/VuDtqkwxhHS2ax5BYzrB8h |
| NYU's notes and returns | `~/Downloads/to_josh_*` |
