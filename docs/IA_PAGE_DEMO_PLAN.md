# Read one Internet Archive page: a demo Space (plan)

**Status: plan only. Nothing is built.** Written 2026-12-15. Revised the same day with hadro's
decisions (section 11) and the review in `docs/IA_PAGE_DEMO_REVIEW.md`. Appendix D lists each
review item and what this plan did with it. The plan replaces the rough estimate given in chat on
2026-12-14 (see "Corrections to the first estimate" at the end of section 6).

**Decided by hadro, 2026-12-15:**
- The Space goes in hadro's personal account, private.
- The model stays a private repo in that account.
- Nothing goes public before the January 2027 release.
- The demo does not read the held-out gold pages, but they may serve as unseen neighbour context
  in a window (decided in a second message the same day).
- The pipeline changes the demo needs go into the release before it ships (about 8 January 2027),
  not after.
- The acceptance bars are the table in section 8, to be revised as evidence comes in.

**Building it: start with `docs/IA_PAGE_DEMO_HANDOFF.md`.**

The evidence comes from four sources:
- the release repos as checked out in `~/github/cde-split` (pipeline `d05732f` with its 186 survey
  sidecars in `nyc/survey/`, model `9f02210`, hub `2553ce2`);
- live requests to archive.org and huggingface.co on 2026-12-14 and 2026-12-15;
- the source of the `spaces` package, version 0.46.0 from PyPI, read 2026-12-15;
- measurement scripts run on those days.

The scripts and their small outputs are kept, uncommitted, in the lab's git-ignored
`data/ia_page_demo_research/`, with a README. Each measurement below also says what was run, so it
can be repeated. Milestones 2 and 3 in section 10 rebuild the important ones as tests.

Every number says whether it was **measured** (and where) or **estimated** (and from what).

---

## 1. What it is

A Hugging Face Space where someone pastes a link to one page of a city directory on the Internet
Archive. The page can be from any city, not only New York, as long as the directory is in English
and printed in Latin script, which is what the model learned from. Anything else gets a warning,
not a refusal.

The Space finds the book and the page and shows the page image. When asked, it reads the page with
this project's own pipeline:
- IA's existing OCR for that page (hOCR), with no new OCR;
- the line assembly that turns OCR lines into one line per entry;
- the 4B extractor (LoRA on `Qwen/Qwen3.5-4B`), on a GPU;
- the copy guard and record assembly.

It shows the records in a table, with an outline on the page image for each one. If the page
belongs to one of the New York volumes already published, it also shows the published records for
that page beside the live reading.

What it is not, in version 1:
- No uploads. A page must be on archive.org. See section 12.
- No new OCR. It reads IA's OCR as IA serves it.
- One page at a time, not a whole volume.
- Not public. It stays private in hadro's account until the January 2027 release.
- Not a replacement for the published records. Those come from better OCR and from a whole
  volume's context, and they will usually be better than the demo's reading of the same page.

## 2. Why a link to an IA page, not an upload

**What it reuses.** The production path already starts from IA's hOCR. The fetch code
(`city-directory-pipeline/cdpipeline/ingest/ia_volume_to_jsonl.py`, class `Item` at :219) already
reads one page by byte range. The only GPU step is the model. An upload would need an OCR model
on the GPU as well (tesseract for boxes plus LightOnOCR-3, as the re-OCR did), which costs about
as much GPU time again as the model step, and that path has never run on one page.

**What it gets for free.**
- The page image from IA.
- Line boxes in the same pixel frame as that image.
- A stable citation: identifier plus leaf.
- For the New York volumes, the published records on the same boxes. Measured on Doggett 1847
  leaf 57: the published records' boxes are exactly IA's hOCR line boxes, so the two readings
  pair line by line. (On the two camera-frame volumes they need mapping first; section 4.11.)

**What it gives up.**
- IA's OCR quality. On 17 New York book-scan gold sets, the whole pipeline scores 55.2 whole-row
  exact with IA's OCR against 67.0 with the re-OCR (`city-directory-model/docs/RESULTS.md`, "End
  to end").
- On microfilm, IA's OCR reads only 3–40% of hand-checked lines exactly, against 67–83% on book
  scans of the same editions (memory note `microfilm-book-scan-twins`, measured 2026-09-28).
- Directories that are not on IA.

## 3. What the person sees

Two steps, so that no GPU time is spent until the person has seen the right page. The design
follows the finder Space and reuses its parts (section 4.10).

**Step 1: find the page (CPU only, no quota).** A box labelled "Link to a page on the Internet
Archive", with a hint: open the directory on archive.org, turn to a page of names, and copy the
address bar. Below it, one line on scope ("Works on English-language directories printed in Latin
script") and a few example links (section 8 says which pages). After submitting, the Space shows:
- the page image, with a link to the full-size page;
- a heading such as "Page 53 (leaf 57 of 528) · Doggett's New York City Directory, 1847";
- the number of OCR lines on the page, and where the line settings come from: "settings: this
  volume's" for a published New York volume, or "settings: read from nearby pages" (section 4.5);
- Previous and Next buttons;
- any warnings:
  - not a page of the alphabetical listing;
  - microfilm OCR, or Fraktur OCR;
  - page too dense;
  - words may be split (the djvu fallback, section 4.4);
  - the text does not look like English in Latin script;
- for a New York volume, the published records for this page, or the reason there are none
  (outside the listing, a dropped duplicate scan, held out for testing).

**Held-out pages.** If the page is one the project keeps aside to test the model (section 8), the
page image and heading still show, but there is no Read button: "This page is kept aside for
testing the model, so the demo does not read it."

**Step 2: read it (GPU).** A button: "Read this page with the model (about N s of your daily GPU
time)". The estimate is the number of lines divided by the measured rate (section 6). It is GPU
time only; waiting for a free GPU comes on top and is not charged. A folded "Advanced" panel
holds:
- the year, prefilled and editable (section 4.3);
- the publisher style (the 17 trained tokens; default automatic; hint: "has little effect");
- an indent override, for books whose run-over lines defeat the calibration (section 5). A
  published New York volume uses its own setting, so the override matters only for other books.

**While it works.** A live list of the steps, each with its elapsed time: find the book, page
image, IA's OCR for this page, assemble lines, wait for a GPU, read N lines, check against the
print and assemble records. Records appear after each batch of 64 lines (section 4.7).

**The result.**
- A summary first, for example: "Read 150 entries on page 53, in 21 s. 3 continue the entry
  above. The guard put 9 words back to the print."
- The page with an outline for each record, next to the records table. Only the record in focus
  (hovered, or chosen with the table's "on page" button) shows its number. Dense pages hold up to
  941 records, and numbering all of them is unreadable.
- Table columns: number, name as printed (a carried surname shown as carried), occupation,
  employer, address, home address, spouse, flags, and the printed line. Columns that are empty
  on the page are hidden. Everything the model wrote is shown as plain text, never as HTML or
  markdown.
- A list of "Lines not read", each with the filter that cut it, drawn dashed on the page. The
  release review found the `banner` filter silently dropping about 1,200 Durham entries
  (`cde-split/RELEASE_REVIEW_2026-12-10.md:48-50`), so what was cut must be visible.
- Downloads: a CSV of the records, and a JSON run record.
  - The JSON holds the item, leaf, printed page, the year and publisher sent, the adapter
    revision, the code commit, the OCR file used and the SHA-256 of its slice, the line settings
    and where they came from (indent threshold, ditto marks, the `banner` decision, the digit
    fix), the batch size, step timings, lines per second, whether the read was cut short,
    records, lines not read, and the guard's audit.
  - In the CSV, a cell that starts with `=`, `+`, `-` or `@` gets a leading apostrophe, so a
    spreadsheet does not run it as a formula (`- 44 Philip` is a real line). The JSON keeps the
    text unchanged.

**Deep links.** `?ia=<identifier>&leaf=<L>`, plus `year=` and `pub=` only when overridden, and
`rec=<x>,<y>` (the box's top-left corner) for one record. Never use `page`, `deep_link`, `view`,
`ui`, `__theme` or `__sign`: Gradio reads those itself, and `?page=3` makes the whole app answer
500 (memory note `gradio-reserved-query-keys`, measured 2026-12-12). Opening a deep link shows the
page and any published records but never starts a GPU run.

**Errors, in plain words, all raised before any GPU use:**
- not an archive.org link;
- no such item;
- not a scanned book;
- a link to the whole book rather than a page (offer a page-number box);
- a lending or restricted item;
- no OCR file this demo can read;
- page past the end ("this book has 528 leaves");
- printed page number not found;
- blank page;
- the year is not a four-digit year from 1700 to 1999;
- the Internet Archive did not answer in time.

**Errors from the GPU step.** Each one still writes the JSON run record, with any records already
finished:
- **Not enough daily GPU time left.** ZeroGPU checks the requested duration against what the
  visitor has left before the call starts. It refuses with "N s requested vs. M s left" and when
  the allowance resets (`spaces` 0.46.0, `zero/client.py:150-153`). Say this in plain words; the
  page and the published records still work.
- No GPU is free right now.
- The page needs more time than one GPU call allows (section 4.7).
- Any other failure on the GPU, such as running out of memory, a CUDA fault or the adapter
  failing to load: "The model run failed", with the step that failed.

## 4. What happens for each request

CPU and network steps 4.1–4.6 and 4.8–4.11 run outside the GPU function, so a failure there costs
the visitor no quota.

### 4.1 Parse the link

| Link form | Numbering it uses | Leaf |
|---|---|---|
| `archive.org/details/<id>` | none | ask for a page |
| `.../details/<id>/page/n<k>` (any trailing `/mode/1up`, `2up`, `thumb`) | BookReader index | `data[k].leafNum` (4.2) |
| `.../details/<id>/page/<label>`, e.g. `/page/53` | printed page label | the page whose `pageNum == label` (4.2) |
| `.../details/<id>/page/leaf<L>` | leaf | `L` |
| `.../details/<id>/<subPrefix>/page/...` (multi-book items) | as above, within that book | as above |
| `.../details/<id>#page/n<k>/mode/2up` (old fragment form) | BookReader index | as `n<k>` |
| `archive.org/stream/<id>/<file>#page/n<k>` | BookReader index | as `n<k>` |
| `?q=...` search-inside links | ignore the query; use the page | as above |
| `archive.org/download/<id>/page/leaf<L>_s2.jpg` | leaf | `L` |
| `archive.org/download/<id>/page/n<k>.jpg` | BookReader index (inferred) | as `n<k>` |
| `iiif.archive.org/iiif/<id>$<L>/...` (IIIF 2 or 3) | leaf | `L` |
| a bare identifier, with a leaf typed in Advanced | leaf | `L` |

Facts behind this table:
- **`n<k>` is not the leaf.** It counts only the leaves IA shows. Hearnes 1852 skips leaves 0,
  188, 189, 200 and 201, so n27 is leaf 28 and n200 is leaf 205. Durham 1907 skips leaf 0, so n119
  is leaf 120. Lakeside Chicago 1902 skips none, so n1317 is leaf 1317. All measured 2026-12-14/15
  from IA's BookReader data (4.2).
- **IA's BookReader accepts `leaf<N>`** (`parsePageString`, `leafNumToIndex` in IA's BookReader
  JavaScript, read 2026-12-14). Not tried live.
- **Leaf, IIIF canvas, `page/leaf<L>` image and hOCR pageindex entry are one numbering** (memory
  notes `ia-page-numbers-join` and `ia-page-image-routes`). The `page/n<k>` image route is not.
- **`leafNum - 1` is a known trap** (memory note `ia-page-numbers-join`).

**Safety.**
- Validate the identifier against IA's character set and cap its length, as the finder's
  `browse_read` does (`city-directory-hub/space/app.py:1152-1213`).
- Take only the identifier, the optional book prefix and the page part from the link. Refuse any
  host other than `archive.org`, `www.archive.org` and `iiif.archive.org`, and any `javascript:`
  or `data:` link, before fetching anything.
- Build every URL the Space fetches from constants plus the checked identifier and leaf. The one
  host taken from a response, the metadata's `server`, must match `ia<digits>.us.archive.org`.
  Follow redirects only within `archive.org`.

### 4.2 Resolve the book and the page

Three small requests, all cached per item:

1. `archive.org/metadata/<id>`: `server`, `dir`, `mediatype`, title, date, publisher, `ocr`,
   `ocr_parameters`, and the file list (which OCR files exist, and their names). Measured 0.31–6.55
   s.
2. BookReader's data: `https://<server>/BookReader/BookReaderJSIA.php?id=<id>&itemPath=<dir>&server=<server>&format=json&subPrefix=<prefix>&requestUri=/details/<id>`.
   - It lists every shown page in order with `leafNum`, and `pageNum` where IA has a printed
     number. Hearnes has `pageNum` on 66 of 584 pages, Durham on 337 of 354, Lakeside on none.
   - It also carries `isRestricted` and `lendingInfo`.
   - Measured on Hearnes 1852: 0.71 s, 203 KB.
   - It needs the right `server` and `itemPath`; without them it answered 404, measured.
3. `_hocr_pageindex.json.gz`: byte offsets for each leaf. Measured 2.3 s, 4–17 KB.

Resolving rules:
- `n<k>` takes `data[k].leafNum`.
- A printed label takes the page whose `pageNum` equals it.
  - Labels can restart: Hearnes's printed numbering goes back to 1 at leaf 513.
  - Where several pages share a label, list them and ask.
  - Where none has it, try `_page_numbers.json` (a `confidence: null` there means IA interpolated
    the number), else ask for the leaf.
- Refuse lending items (`lendingInfo.isLendingRequired`) and restricted items.
- Refuse items whose `mediatype` is not `texts`.
- If the leaf is on the held-out list (section 8), show the page with the held-out notice and no
  Read button.

### 4.3 Year, publisher tag and OCR engine

The model's input is `[publisher=<token>; year=<year>] <line>`
(`city-directory-model/src/citydir/prompt.py`).

- **Year.** Take a year from the title first, then the metadata `date`. IA's date can be a
  reprint's: Fergus' Chicago directory for 1839 has metadata date 1876 (measured). The year is
  shown and editable.
  - Accept only four digits from 1700 to 1999.
  - Outside 1786–1922, the years of the New York volumes the model learned from (the sidecars'
    year tags, measured), warn that the model has not seen books that early or late.
- **Publisher.** `tag_publisher` (`ia_volume_to_jsonl.py:1500`) maps a publisher to one of the
  17 trained tokens and falls back to `trow` for anything unknown (`fell_back`, :1536). The tag is
  inert: on Hearne 1852, three different tags changed no rows
  (`city-directory-pipeline/AGENTS.md:120-122`).
  - The model card suggests `[publisher=?; year=?]` for unknown publishers instead
    (`city-directory-hub/cards/model.md:124-127`). Use the pipeline's `trow` fallback, for
    consistency with how the records and the other-city gold editors were made, and show the tag
    in the UI.
- **OCR engine.**
  - The survey turns on a digit fix (`digit_s`) when the item's `ocr` field starts with "ABBYY
    FineReader 8" (`survey_harvest.derive`, `cdpipeline/survey/survey_harvest.py:584`). Take it
    from the metadata's `ocr` the same way. The release ingest CLI does not apply it
    (`ia_volume_to_jsonl.py:3227-3232`); the demo follows the survey, which made the records.
  - Microfilm: `micro_*` identifiers, or the catalog's scan type for New York volumes. Warn, and
    name the book-scan twin where one is known (e.g. `micro_IABROOKLYN_0034` and `1856BPL`).
  - Fraktur OCR: some microfilm was read with a Fraktur model; check `ocr_parameters`, as
    `cdpipeline/survey/survey_ocr_params.py` does.

### 4.4 Fetch the OCR for the page and its neighbours

**Fetch a window, not only the page.** Fetch the target leaf and a window of neighbours (section
5 says why) in **one** byte-range request. A window's leaves are contiguous in `_hocr.html`, so
its byte span is `index[first][2]` to `index[last][3]`. Held-out leaves may be in the window as
context (decided): they are never the target, and none of their lines is shown or sent to the
model (section 8).

Sizes measured from pageindex files, 2026-12-14:

| Item | One leaf | ±3 leaves | Whole `_hocr.html` |
|---|---|---|---|
| 1906BPL leaf 600 | 245 KB | 1.75 MB | 305 MB |
| 1857BPL leaf 200 | 128 KB | 0.80 MB | 61 MB |
| durhamncdirector1907hill leaf 120 | 66 KB | 0.39 MB | 18.6 MB |
| micro_IABROOKLYN_0028 leaf 146 | 4 KB | 0.15 MB | 8.7 MB |

**Timing.**
- One page by range: 4.3 s (170 KB, Doggett 1847, measured 2026-12-14, one try).
- A window: not yet timed (measurement M4, milestone 0). The `Item` docstring gives about 10 s a
  leaf for page-at-a-time ranges, which is why the window must be one request, not eleven.
- Largest whole file seen: 1,588 MB (Trow 1917, memory note `ia-page-numbers-join`).

**Why `Item._range_get` cannot be reused as it is** (:387-404, read at pipeline `d05732f`):
- When the server ignores the range and answers 200, it treats the body as the slice whenever the
  body is at most twice the requested span (:400-402). Then the whole file comes back as "the
  page": `hocr_lines` reads every page in it, and `page_dims` (:440) takes page 1's size, so every
  box is measured against the wrong page. An 11-leaf window on a small item can trigger this.
- It reads the whole body before it looks at the status, so a 1.5 GB answer is read in full.

**The demo's fetch.**
- Look at the status before reading. On 206, read the slice.
- On 200, read in chunks up to a cap (about 50 MB). If the whole file fits under the cap, cache it
  and cut the window out of it with the page index. If it passes the cap, stop, try once more,
  then fail with a plain message.
- Check every slice before parsing: the expected number of `ocr_page` divs, each with a page
  bbox. If the check fails, drop the cached page index, fetch once more, then fail with "no OCR
  file this demo can read".
- Use the finder's timeouts (15–20 s, one retry), not the ingest's stall timer.
- Files not named `<id>_`: `file_prefix` / `prefix_from_names` (:318-345) already handle them,
  e.g. `BD_1803_hocr.html` for `bd-1803`.

**Being a good guest of archive.org.** Each page view is 3–5 requests to archive.org, all from
the Space's region.
- At most one fetch at a time per visitor, and a small cap across the whole Space.
- A User-Agent that names the demo, not a person, e.g. "city-directory page demo (research)".
- Back off on 429 and 503, and say so in the status line.
- Cache per item (metadata, BookReader data, page index) and per page (slices) under a byte
  budget on the Space's disk, dropping the least recently used first. The disk is small and is
  lost on restart, so whole files go there only under the cap above.

**Items with hOCR but no page index.** Without `_hocr_pageindex.json.gz` the only way to one page
of `_hocr.html` is the whole file. Try BookReader's per-page text endpoint (below) first, and
refuse whole files over the cap. How common such items are is measurement M3 (milestone 0).

**Books with no hOCR file.** LakesideCityDirectoryOfChicago1902 has only `_abbyy.gz` (494 MB)
and `_djvu.xml` (331 MB), with no page index (measured). BookReader's text-selection endpoint
serves **one page of djvu.xml**:
`https://<server>/BookReader/BookReaderGetTextWrapper.php?path=<bookPath>_djvu.xml&mode=djvu_xml&page=<n>`.
- `n` is the BookReader index, not the leaf.
- Measured 3.5 s for 33 KB (Durham page 119).

How good is it, measured 2026-12-14:
- **Durham:** djvu page 119 against hOCR leaf 120 is identical: 65 lines, 393 words, the same text,
  boxes and confidences.
- **Lakeside:** djvu page 1317 against `abbyy_to_hocr.py`'s output for leaf 1317. That
  converter's output matches IA's own hOCR word for word on three other books, so it stands in
  for the hOCR Lakeside lacks. Both have 339 lines. Line boxes are equal on 338. Line text is
  equal when spaces are ignored on all 339, but 29 lines have extra spaces inside words
  ("Ha ls ted" for "Halsted"), and the djvu text carries no word confidences. (Leaf 1317 is one
  of the other-city gold pages, so from now on it is used only in offline tests; section 8.)
- **Conclusion:** djvu.xml is a usable fallback, one request per page, with a warning that some
  words may be split. Measure what the split words cost the model before relying on it.

### 4.5 Line assembly

`sweep()` (`ia_volume_to_jsonl.py:1829`) reads pages only through `page_lines(leaf)` and
`page_words(leaf)` (:283-300; the docstring says any object with those methods can stand in). So
the demo gives it a small object over the fetched window:
- Sweep the whole window.
- Keep the window's output in memory, both kept and dropped lines.
- Send only the target leaf's kept lines to the model.
- Keep the dropped lines. They feed "Lines not read" and the surname headers in 4.9.

**Settings: the volume's first, the window's second.** Four `sweep` settings depend on more than
one page (section 5). For a published New York volume the release has already decided them, so
the demo uses the release's values. For any other book it works them out from the window.

| Setting | `sweep` argument | Published New York volume | Any other book |
|---|---|---|---|
| Run-over (indent) threshold | `indent_ratio` | sidecar `harvest.filtered.wrap_calibration.indent_ratio` (all 186; the hand pins in `survey_harvest.WRAP_PINS` are already in it, marked `pinned`) | `calibrate_indent` (:811) over the window, or the Advanced override |
| Ditto marks | `confirmed_marks` | sidecar `ditto_marks` plus `ditto_confirmed` (68 volumes admit marks; 1906BPL has 8 confirmed) | the window's own gate |
| Keeping wide entry lines on one-column pages | a new option (below) | the page rule | the page rule |
| ABBYY-8 digit fix | `digit_s` | from the metadata's `ocr` (4.3) | the same |

The other arguments are fixed:
- `split_columns=True`, as the survey runs.
- `model_start_cap=None` and `col_widths=None`: both are for re-OCR'd lines, which the demo
  does not read.
- `neighbour_guard=False`: it is for the microfilm re-dump only.

The values go into a settings file shipped with the app, one row per published volume, generated
from the sidecars (section 7). The app never reads `nyc/survey/` while running. The heading and
the run record say which source was used.

**The release's settings came from the release's OCR.** On 153 of the 186 sidecars,
`harvest.filtered` was derived from the re-OCR'd dump, not from IA's hOCR (their
`wrap_calibration` carries `start_cap`, which only a re-OCR'd dump gets; measured 2026-12-15).
- The indent threshold should carry over. It is a ratio of positions, and the book-scan re-OCR
  kept IA's word boxes.
- The ditto marks may not. The re-OCR reads a printed `"` differently from IA's ABBYY.
  Passing the volume's marks as `confirmed_marks` skips only the share floor. The follower-ratio
  test still runs on IA's text (:1669-1673). So the demo's set approximates the release's rather
  than reproducing it. Measurement M1 says how much that matters.

**Keeping wide entry lines, decided on the page.** On a one-column page, `sweep` keeps lines
wider than the body when they read like entries (`one_column`). At the end it drops them all
again if the OCR ran lines across a gutter on at least 2% of the swept leaves
(`MERGED_SPLIT_SHARE`, :211, :1903-1913). Over a whole volume that is a real share. Over 11 leaves
it is a single leaf: one two-column ad page in the window would drop every wide entry on the
target page, the Durham failure from section 3.
- The demo decides on the target page instead: the rescue is off only if the target page itself
  had lines cut across a gutter.
- This is a new `sweep` option, off by default, so the pipeline's behaviour does not change. Its
  result goes in a new stats key, leaving `banner_rescue_off` meaning what it means now.
- The table marks the wide lines kept this way.
- The same rule applies to New York volumes too. The sidecars' gutter counts were taken on the
  re-OCR dump, whose lines are already cut per column, so they say little about IA's OCR.

What one page alone gets wrong, and what the window and these settings fix, is in section 5.

### 4.6 Is this a page of the listing?

The model makes a record of every line it is given, ads included
(`city-directory-pipeline/README.md`). So warn before the GPU when the page does not look like
the alphabetical listing.

**The rule** uses only the target page's hOCR lines:
- the share of lines with an entry pattern (`ENTRY_RX`,
  `cdpipeline/survey/survey_adleaves.py:103`) is at least 0.15;
- the commonest first letter of the lines' sort keys (`sort_keys`, `modal`,
  `cdpipeline/ingest/detect_listing_bounds.py:146-154`) holds at least 40% of them.

**Measured 2026-12-14** against the survey's own page labels:

| Volume | Listing pages that pass | Other pages that pass |
|---|---|---|
| 1856BPL | 455 of 478 (95%) | 0 of 157 (front matter, street guide, index, appendix, district pages, non-entry pages inside the listing) |
| 1906BPL | 931 of 1,165 (80%) | 0 of 75 (front and back matter, street guide, index, register, non-entry pages inside the listing) |

It never passed a non-listing page, but it misses 5–20% of real listing pages. So it **warns and
does not block**: "This page doesn't look like part of the alphabetical list of names. Read it
anyway?"
- Its answer goes in its own field, `page_looks_like_listing`, and never changes `usable` (4.9).
  Treating a missed listing page as non-entry would blank every record on it.
- It has been checked on New York only, and the warning says so.

### 4.7 The model, on the GPU

The model step uses the production code unchanged:
- `predict()` in `city-directory-model/eval/qwen_predict.py:52`: batched greedy generation, the
  training prompt, `enable_thinking=False`, both stop tokens, YAML target, `max_new_tokens` 128.
- The `citydir` package.
- These are what produced the released records (`hpc/35_volumes.sbatch:65` in the lab, run with
  `BATCH=64` in `venv-kernels`).

**Loading** (rewrite `_load_model`, :88):
- Load `AutoModelForImageTextToText` in bf16 on the CPU. The base must be that class, or the LoRA
  keys do not match and the adapter is silently skipped (:89-97).
- Add the adapter with `PeftModel.from_pretrained` from the mounted private repo
  `hadro/cde-4b-100k` (section 7).
- A volume mount follows the repo's latest commit, not a pinned revision (memory note
  `hf-hosting-constraints`). So at start-up check the adapter file's SHA-256 against the staged
  copy's (`a4a62d7f66ef…`, in `cde-split/build/v1/export.json`; revision `43320551`), and fail if
  it differs.
- Call `.eval().to('cuda')` at module level, as ZeroGPU requires.
- Do not use `device_map="auto"`. The current loader uses it on CUDA (:104-106), and under
  ZeroGPU's CUDA emulation that is inferred to be unsafe.
- At start-up, fail if the log reports missing adapter keys.

**Pins** (`data/kernel_test/out/venv-kernels.freeze.txt` in the lab): Python 3.12, torch 2.13.0,
transformers 5.14.1, peft 0.20.0, accelerate 1.14.0, flash-linear-attention 0.5.2, fla-core
0.5.2, einops 0.8.2. Gradio 6.31.0, as the finder uses.
- causal-conv1d is left out: it has no wheel for this torch/CUDA/Python, and no nvcc to build it
  (measured on the NYU kernel test).
- These are the versions every published number was measured on.

**One GPU call per page, read in batches inside it.**
- The GPU function is a generator. It reads the page's lines in batches of 64 and yields each
  batch's completions, so records appear as they finish. `spaces` supports generator functions
  (`zero/decorator.py:100`, `generator_function_wrapper`, version 0.46.0).
- One call per page, not one per batch. Each call waits in the queue and is checked against the
  visitor's quota separately, and a page split across calls could be left half read with no run
  record.
- The duration comes from a callable on the line count: a base plus lines divided by a rate with
  margin. With the L40S rate of 12.6 lines/s, `15 + n / 9` seconds gives 33 s for a median page and
  120 s for the largest. Set the real numbers from milestone 1.5's measured rate.
- What the requested duration does:
  - Quota is charged on the time used (the docs' `xlarge` example: "a 45s effective task duration
    consumes 90s").
  - But the request is checked against the visitor's remaining quota before the call starts
    (`zero/client.py:131-172`), and shorter requests queue sooner.
  - So ask for no more than the page needs. A visitor with 60 s left cannot run a call that asks
    for 120 s, even if it would take 40.
- The longest call allowed is set by the server. The client refuses a longer request as "larger
  than the maximum allowed" (`zero/client.py:133-138`). The docs give no figure: 120 s appears
  there only as an example value. Find the maximum at milestone 1.5. A page whose estimate is over
  it is read in two calls, or refused with the reason.
- Inside the call, stop starting batches when the elapsed time nears the duration. Return what is
  finished with `truncated: true`, and list the unread lines as "not read: the GPU time ran out".
- Log lines per second for each call. Below about 7 means fla is not active.
- Batch 64 is the size that was measured. Try 128 or 192 only after timing on ZeroGPU, each with a
  parity check.

**Memory (estimated** from the model config): about 50 MB of float32 recurrent state per sequence,
plus about 32 KB of KV cache per token. That is about 25 GB at batch 256 against ZeroGPU's 48 GB.
Never send a whole 600–900-line page as one batch.

### 4.8 The copy guard

`copy_guard.guard_record` (`cdpipeline/postprocess/copy_guard.py:321`) runs on the CPU after
each batch. It needs a vocabulary built from the window's lines (`build_vocab`, :135), not the
volume's. What a smaller vocabulary changes is measured in section 5: little. Its audit (the
field, the rule, what the model wrote, what was printed) goes into the run record and the
table's flags.

### 4.9 Record assembly

`assemble_records.assemble(ident, pairs)` (`cdpipeline/postprocess/assemble_records.py:458`)
runs without per-volume files:
- With no survey sidecar it uses empty settings (:461-462).
- `printed_pages` returns `{}` when there is no word dump (:181-190).
- `line_sources` returns `None`s (:257-262).

But without the sidecar some fields stop matching the release. So the demo passes in what the
release used, through new arguments that default to today's file reads, so the pipeline's
behaviour does not change:
- **`doc=`, the volume's settings.** `assemble` reads `non_entry_pages` (:464),
  `book_says.race_marker` and `book_says.star_meaning` (:465-467) from the sidecar. These decide
  `usable`, `race_designation_resolved` and `district`.
  - For a published New York volume, pass the settings row's copy of those fields, so the three
    columns match the release.
  - For any other book, pass nothing, and never build `non_entry_pages` from the listing check
    (4.6).
- **Neighbour lines with their geometry.** Roles come from `layout_roles` only when every line
  has a `page_size` (:469-470). One line without it makes every role `thin`, and `thin` passes
  the `usable` test (:552). So give the neighbour lines their real `page_size` and `bbox` from the
  window, paired with empty records, so the surname carries onto the page's opening ditto lines.
  This is how the measurement in section 5 ran.
- **The page's dropped header lines.** `dropped_headers` (:200) reads surname headers such as
  `ANDERSON` from `<OCR>/<id>_dropped.txt.gz`. Let it take the rows directly, and pass the
  window's dropped lines. Section 5 shows the headers are worth 8–17 points of surname agreement
  on two volumes.
- **`folios=`, printed page numbers,** from BookReader's `pageNum` or `_page_numbers.json`,
  instead of `printed_pages`.

Show only the target leaf's rows. The flags (`ditto_flags`, `role`, `usable`) become words in the
table (section 3).

**On other books, `usable` is the demo's reading, not the release flag.** Without the volume's
`non_entry_pages`, ad copy inside the listing can read as usable, and the column caption says so.
The release has the same limit inside its listing: 1876BPL leaf 376 (`STEVEDORES AND CARMEN OF
COAL…`, the ad-copy example in `city-directory-pipeline/AGENTS.md` §7) is inside the listing
(leaves 31–1056) and not among that volume's 33 non-entry pages. So its ad lines are `usable` in
the published records too (checked in the sidecar, 2026-12-15).

### 4.10 Display

Reuse the finder's parts (`city-directory-hub/space/app.py`, line numbers from hub `2553ce2`):

| Part | Where | Change |
|---|---|---|
| Page image chain: `page/leaf<L>_s2.jpg` (box scale 0.5), then `_s4` (0.25), then IIIF `pct:40` | `CROP_JS` :347-421, `leaf_page` :744-749 | An outline for every record in one `aria-hidden` layer; only the record in focus shows its number. Show the page in the results column, not only a dialog. Link to the full-size page (IIIF `pct:100`): at `_s2`, small type is hard to check against the reading. |
| Lazy line images with back-off | `LAZY_JS` :184-249 | Copy |
| Status live region, theme, contrast, focus, dialog | :496-507, :658-667, :81-88, :272-389 | Copy |
| Address-bar and copy-link handling inside HF's frame | `URL_JS` :509-557, `SHARE_JS` :559-642, `FRAME_JS` :644-656 | Keys become `ia`, `leaf`, `year`, `pub`, `rec` |
| Answer cache in front of a lock | `find_cached` :672-719 | Key on: identifier, leaf, year, publisher, adapter SHA-256, code commit, the OCR slice's SHA-256, batch size, indent threshold and mark set. The line text and the batch both move rows, and only the hash catches a stale page index. Never cache a held-out page. |
| CSV files with clean-up after a day | :1072-1102, :1796-1797 | Add the JSON run record; guard CSV cells against formulas (section 3) |

Facts the display relies on:
- **Box scale.** On a normal book scan, `page/leaf<L>_s2.jpg` is exactly half the hOCR page frame
  (Doggett 1847 leaf 57: 1303×2078 against 2605×4155, measured), so boxes scale by 0.5.
- **Check before drawing.** Compare the hOCR page box with the image size divided by the scale.
- **Turned and camera-frame scans** need IA's scandata crop and rotation (`cdpipeline/ingest/iiif_frame.py`,
  `region` :132, `to_camera` :114). Trow 1915 and 1917 are such scans, and 13.9% of New York lines
  are on turned pages (measured 2026-12-14). Map the boxes this way, or show the page without boxes and say why.
  Never place raw boxes on such a page. For New York, the list of such volumes ships in the
  settings file; for other books, the size check above finds them.
- **Dense pages need care for accessibility.** The outlines are for the mouse, in an
  `aria-hidden` layer. The table is the accessible equivalent: each row has an "on page" button
  that shows its box and number. Mark state by number and line style, never by colour alone.

### 4.11 New York volumes: the published records beside the live reading

**Lookup.** `WHERE volume = ? AND leaf = ?` on the finder's `records.parquet`, copied to local
disk at start-up as the finder does. Measured 0.01–0.06 s for one page.
- In hadro's account the data is the test Space's private dataset `hadro/cde-space-data`, mounted
  as a read-only volume. The owner's private repos mount without a token (memory note
  `hf-hosting-constraints`).
- It has held round-14 data since 2026-12-13 (memory note `browse-parity-2026-12-12`). Check it
  equals the public finder's `NYUEngelberg/nyc-directory-finder-data` before relying on it.
- After January, the per-volume records Parquets carry every column.
- Do not use `cde-split/build/v1`: it is 2026-11-10 data and still holds 4 dropped duplicate
  scans.

**When the page has no published records, say why.** The reasons come from the settings file
(section 7):
- held out for testing (section 8), in which case the demo does not read the page either;
- outside the listing (`listing.start_leaf`/`end_leaf`);
- a dropped duplicate scan (`volumes.csv`).

**Pairing live and published rows.**
- Published records give each line's place as `xywh`, its box on the IIIF canvas, made by
  `iiif_frame.xywh` (:144). On Trow 1915 and 1917 IIIF serves camera frames, so that box is
  turned and moved relative to the upright hOCR box (`region`, :132). They are the two largest
  volumes in the set (`iiif_frame.py`'s docstring; `results/iiif_frames.json` lists them).
- So: map each live box through the same `iiif_frame.xywh`, with that volume's scandata (fetched
  once and cached; 6.7 s, 757 KB). Then pair by overlap, then by text. On every other volume the
  mapping changes nothing.
- Never compare raw hOCR boxes with published `xywh`.

**Show where a difference comes from.** Two things differ at once: IA's OCR against the newer
OCR, and one page against the whole volume.
- Show the published `raw_line` beside the live printed line.
- Split the count: lines whose text differs (OCR), and records that differ on the same text
  (model or context). Then also report rows that are only published or only live.
- Mark differing fields, with the line image as the judge.
- Measured on Doggett 1847 leaf 57: IA reads "Boardman Wiiliaai, jr engineer, 221 Seventh"; the
  published record says "223 Seventh".
- Label the two columns: "IA's OCR, this page only" and "newer OCR, whole volume".

## 5. What one page loses against a whole volume (measured)

The pipeline was built for whole volumes. Line assembly takes four settings from more than one
page (4.5), and record assembly carries surnames across pages. The first two of those settings and
the carry were measured on 2026-12-14 with the release code, comparing one page, one page with
neighbours, and the whole volume. In these runs the whole volume worked out its own settings from
IA's hOCR; none of them used the sidecar's values.

**Line assembly.** The release ingest CLI was run on one leaf, on an 11-leaf window (±5), and on
the whole volume, comparing the target leaf's output by line box:

| Volume, leaf | One leaf | 11-leaf window | Whole volume |
|---|---|---|---|
| Smith Brooklyn 1856 (`1856BPL`) leaf 200 | indent rule falls back to the default 3.0 ("too few runovers to read a mode"): run-overs are not joined, 118 lines kept and 13 run-over fragments dropped as `short`; **102 lines differ** from the volume | 96 lines, identical to the volume | 96 lines (indent 1.5; the sidecar also says 1.5) |
| Brooklyn 1906 (`1906BPL`) leaf 606 | 159 lines; ditto marks normalized on 121 | 159 lines; 115 normalized | 159 lines; 117 normalized: **4 lines differ** from one leaf |
| Durham 1907 leaf 274 | default 3.0 indent | the same: still too few run-overs in 11 leaves | (cold test used `--indent-ratio 1.25`, which joins 2 more run-overs on this page, e.g. "Thomas, White Co (Inc) ... Charles C Thomas pres, C L Howard treas") |

So the window fixes the indent calibration where the book has enough run-overs, and changes
little elsewhere. New York volumes no longer depend on the window for it (4.5). Books like
Durham, with few run-overs, are not fixed by an 11-leaf window. Measurement M2 checks whether a
larger window calibrates; otherwise they need the Advanced override, or a better default for
one-column pages. **This is open.**

**Two more settings depend on more than one page:** the `banner` rescue, which over 11 leaves
turns on a single leaf (4.5), and the ABBYY-8 digit fix, which depends on the item's OCR engine
(4.3). The review also named `leaf_bands`. It is decided per leaf (:1737) from that page's ditto
lines, so it needs only the mark set.

**Record assembly and copy guard.** These ran on saved production predictions: 25 random listing
leaves per volume, each assembled alone and with context, compared field by field with
whole-volume assembly. "Headers" are the page's dropped surname headers (4.9). "Previous leaf" and
"±3" add those leaves' raw lines.

| Volume (lines per leaf) | Field | Page alone | + its headers | + previous leaf | ±3 leaves |
|---|---|---|---|---|---|
| 1906BPL (168) | name_resolved | 80.9% | 88.5% | 97.5% | 99.9% |
| | usable | 92.0% | 98.4% | 100% | 100% |
| Trow 1907 p3 (277) | name_resolved | 77.0% | 94.0% | 95.4% | 96.1% |
| | usable | 83.6% | 98.0% | 100% | 100% |
| Doggett 1845 (157, no ditto marks) | name_resolved | 99.9% | 99.9% | 99.9% | 99.9% |

The losses on a lone page are the ditto lines at the top of each page, which have no surname to
carry (flagged `orphan`), and headers that were not seen. Some fields agreed 100% in every mode:
`address_resolved`, `role`, `district` and `race_designation_resolved`. All of these runs had the
sidecar; without it, `district` and `race_designation_resolved` would differ on the volumes that
use them (4.9). `ditto_flags` moves with `name_resolved` (1906BPL: 87.8% alone, 99.6% with the
previous leaf), and so does `name_mark` (96.3% to 100%). Trow 1907 p3's remaining 4% are lines
where the volume run's carry differs for reasons inside the page; they were not chased.

**Copy guard, vocabulary from the page versus the volume.** The share of guarded fields that
differ:
- 1906BPL: 0.10% with the page's vocabulary, 0.07% at ±3, 0.03% at ±10.
- Doggett 1845: 0.78% with the page's vocabulary.

The guard loses little on one page.

**Ditto-mark switches.** `resolve_dittos` decides from a volume's shares which leading marks count
as dittos. On one page or a ±3 window, that set never matched the volume's exactly: 0 of 25 leaves
on Trow 1907 p3, 1906BPL and `micro_IABROOKLYN_0040`. The volume's list carries rare marks that
one page does not show, while the common mark was found on most pages. New York volumes now pass
the volume's marks in (4.5). What the remaining difference does to records is measurement M1.

**What the demo does with this.**
- For a published New York volume, take the settings from the volume (4.5); for any other book,
  from the window.
- Fetch ±5 leaves in one request (about 0.5–3 MB on the books above).
- Run line assembly over the window, and the guard and record assembly over the window, with the
  neighbours as raw lines.
- Send only the target page to the GPU.

The window costs network time only. Its fetch time is measurement M4 (one page took 4.3 s).

## 6. Hosting and cost

**ZeroGPU as it is now** (the docs page, fetched 2026-12-14 and again 2026-12-15, and the
`spaces` package source, 2026-12-15):
- **Hardware.** Half an NVIDIA RTX Pro 6000 Blackwell (48 GB, `large`, the default). The full card
  (`xlarge`) costs double quota.
- **Software.** Gradio only. torch 2.8.0–2.13.0, Python 3.12.12. No `torch.compile`.
- **Call length.** 60 s by default. Set it per call with `@spaces.GPU(duration=...)` or a callable;
  shorter durations get better queue priority.
  - The docs give no maximum: 120 s appears only as an example value.
  - The server has one, though. The `spaces` client refuses a longer request as "larger than the
    maximum allowed" (`zero/client.py:133-138`). Its value is found at milestone 1.5.
- **Generator functions** are supported (`zero/decorator.py:100`), so one call can hand back
  records as they finish.
- **Daily quota per visitor:** 2 minutes signed out, 5 for a free account, 40 for PRO and Team,
  60 for Enterprise. It resets 24 hours after first use. Quota is charged on the time used (the
  docs' `xlarge` example), but the requested duration is checked against what is left before the
  call (`zero/client.py:150-153`). Older notes said 3.5 and 25 minutes; the page now says 5 and 40.
- **Hosting limits.** A free personal account in good standing may host 2 ZeroGPU Spaces, PRO 10,
  and an organization needs Team or Enterprise. "Protected" visibility (code private, app public)
  needs PRO or Team, so here a Space is either public or private.

**GPU seconds per page (estimated** from the L40S kernel test: 5.08 s per batch of 64 lines with
flash-linear-attention, i.e. 12.6 lines/s; 7.6 lines/s without. Blackwell speed is unmeasured,
and an H200 was no faster than an L40S without the kernels):

| Page | Lines | With fla | Without |
|---|---|---|---|
| Fergus Chicago 1839, median page (IA OCR) | 53 | 4.6 s | 7.0 s |
| McElroy Philadelphia 1855, median | 118 | 9.7 s | 15.5 s |
| New York records, median page | 159 | 13.9 s | 20.9 s |
| Boston 1916, median | 181 | 14.8 s | 23.8 s |
| Lakeside Chicago 1902, median | 334 | 29.1 s | 43.9 s |
| New York, 99th percentile | 633 | 50.5 s | 83.3 s |
| New York, largest (Trow 1922/23 leaf 369) | 941 | 75.4 s | 123.8 s |

Line counts are measured: New York from the 15.5M published records (per page: median 159, p90
332, p99 633). Other cities are IA-OCR lines in the gold-other-cities worktree's line files.

**Pages a visitor can read per day,** for a median New York page with fla (without fla), before
any per-call overhead (not measured):
- signed out: about 8 (5);
- free account: about 20 (14);
- PRO: about 170 (115).

Cache every finished page, and read the example pages ahead of time, so examples and shared
links cost no quota.

**Cost to the project.** Hosting on ZeroGPU costs nothing; visitors' quotas pay for the GPU.
Paid fallbacks, from a web search on 2026-12-14 (not checked on the live pricing page):
- a dedicated L4 at $0.80 an hour;
- an L40S at $1.80 an hour;
- an organization needs Team ($20 per user per month) to create Gradio Spaces.

An always-on L4 is about $580 a month. With sleep after idle, a lightly used demo is tens of
dollars a month.

**Which account: hadro's personal account, decided 2026-12-15.**
- The Space takes hadro's second free ZeroGPU slot, private. `hadro/cde-finder-timing` holds the
  first, so a third ZeroGPU Space would mean deleting one, or PRO.
- hadro's default `hf` login (OAuth, personal account) can create and push it. The repo's `.env`
  token writes only to NYUEngelberg and cannot.
- The adapter (`hadro/cde-4b-100k`) and the published records (`hadro/cde-space-data`) are
  private repos in the same account, mounted as read-only volumes with no token.
- Owner testing on a private Space has a free account's 5 GPU-minutes a day: about 20 median
  pages, fewer while timing large ones (milestones 1.5 and 6).
- For January: either make this Space public, or move the demo to an organization Space through
  the HF contact who gave the finder its grant. Ask the contact before January if it should live
  under NYUEngelberg.

**Not as a hidden tab in the finder.**
- Its events stay callable through its API even when hidden (`app.py:1985-2001`).
- The model must stay private until January.
- Every demo fix would mean redeploying the announced public Space with torch added to its build,
  emptying its 16 GB answer cache.

**Corrections to the first estimate** (chat, 2026-12-14):
- This path needs no OCR on the GPU, so a page costs the model step only.
- A median page holds 159 lines, not 111. 111 was a per-volume ratio (records divided by listing
  leaves).
- The quotas are 2/5/40 minutes, not 2/3.5/25.

## 7. Where the code lives, and release rules

- **The one-page core goes in the lab first,** as `data_prep/one_page.py`. It covers link
  parsing, resolving, fetching the window, running `sweep`, the listing check, and assembling
  given predictions, and it is stdlib only. The lab is where the CLAUDE.md test rules and
  `tools/mutate.py` work. Give it a row in `cde-split/MANIFEST.tsv` mapping it to
  `city-directory-pipeline/cdpipeline/onepage.py`.
- **Pipeline changes, lab first.** They are:
  - the new `sweep` option for the page-level `banner` rule (4.5);
  - `assemble`'s `doc=` and `folios=` arguments (4.9);
  - `dropped_headers` taking rows (4.9).

  **They go into the release before it ships, about 8 January 2027** (decided 2026-12-15).
  - Each keeps today's default, gets self-test cases from real lines, and has `tools/mutate.py`
    run before and after.
  - **No-change check:** with the new options off, one release volume's lines and records come
    out byte-identical before and after. This is what makes them safe to add this late.
  - Port by the rules in `cde-split/NOTES_AFTER_WEEK1.md`: `check_manifest.py` first, imports
    through `cdpipeline.paths`, patch and apply, and never copy a lab file over a release file
    that is ahead.
  - **Look first:** PIPELINE #51 (model-only twins) changed `assemble_records.py` on 2026-12-15:
    lab `29de2a5`, and in the release on branch `fix51-model-only-twins` (`f61690e`, not merged
    that day). The `assemble` change builds on it. Release fix 6 (stable record ids) will change
    the same file, so ask hadro for the order.
  - They are a separate track from the demo (section 10, track P), so they can land in time.
  - The one-page core itself (`one_page.py`) stays in the lab until the demo is ready; the release
    does not need it.
- **The settings file,** `demo/settings.json`. It has one row per published volume:
  - `indent_ratio`, and the confirmed marks (`ditto_marks` plus `ditto_confirmed`);
  - `book_says.race_marker.value` and `book_says.star_meaning.value`;
  - `non_entry_pages`, and the listing's start and end leaf;
  - the held-out leaves (gold, adjacent, or the whole volume);
  - whether IIIF serves the volume's camera frames (from `results/iiif_frames.json`).

  It also lists the other-city gold leaves (section 8). A lab script, `data_prep/one_page_settings.py`,
  generates it from the sidecars at a stated pipeline commit; the appendix of the review sketches
  the reader. Regenerate it after any re-derive, because the sidecars change with each round. The
  app never reads `nyc/survey/` while running.
- **The Space app stays in the lab until January,** as `demo/`, with lab-only rows in
  `MANIFEST.tsv`. It vendors `cdpipeline` and `citydir` at pinned commits, copies the finder's UI
  pieces with a note of hub `2553ce2`, and is pushed to the personal Space with hadro's `hf`
  login. At the public release it moves into the hub with its own `[hub.demo]` target in
  `releases/v1.toml`. This leaves the release-owned hub untouched until then.
- **Nothing public before January** (decided).
  - `cde-split/RELEASE_PLAN.md:7-11` holds the code, model and data until the January 2027
    release, and allows private pushes.
  - The Space is private until then.
  - The adapter never goes into the Space repo. It is mounted read-only from the private
    `hadro/cde-4b-100k`, the source of the staged adapter (revision `43320551`), and checked by
    SHA-256 at start-up (4.7).
  - The published records are mounted from the private `hadro/cde-space-data` (4.11).
- **Examples and test pages** come only from directory pages already used in the project's docs
  and gold work, and never from the held-out list (section 8).
- **This plan and its review** are lab-only files, with `lab-only` rows in `MANIFEST.tsv`.

## 8. How we know it works

**Tests, by the lab's CLAUDE.md rules.**
- Every new function gets `--self-test` cases taken from real pages, not invented ones.
- Run `python3 tools/mutate.py data_prep/one_page.py` before and after each change. Each survivor
  gets a test case or a one-line reason. The same goes for the pipeline changes in section 7.

Cases, all from the pages measured above:

| Area | Cases |
|---|---|
| Link parsing | The links in appendix A, using saved copies of BookReader data and page indexes, so the tests run offline |
| Fetch | Against a local `http.server`: a 200 with a body under twice the span gives exactly the leaf's slice; a 200 over the cap stops; a 206 passes unchanged; a slice holding two `ocr_page` divs is fetched again and then refused |
| Settings | The generated row for 1856BPL has indent 1.5 and no marks; Doggett 1845 has 1.75 (pinned); 1906BPL has 3.0 and its 5 marks plus 8 confirmed |
| Lines | 1856BPL leaf 200 within its window, with the volume's settings, gives the 96 lines the whole volume gives. Alone, with no settings, it gives the default-indent warning. Durham leaf 274 warns about too few run-overs. |
| Wide lines | A stub of 11 leaves, one with a merged column, and a target page carrying `Passiglia Jos barber h 708 DeKalb av` (the real line quoted at `ia_volume_to_jsonl.py:1410`): the line is kept, and the page's rescue is not off |
| Assembly | 1906BPL leaf 86 (Betts): the opening ditto lines take "Betts" only when the previous leaf is supplied. On an Eastern District leaf, `district` is `Eastern` with `doc=` passed. 1876BPL leaf 376's ad lines are `usable`, as in the published records |
| Pairing | Trow 1915 leaf 470: the live box `(1112, 140, 1870, 250)` maps to `4534,1545,110,758` (the case in `iiif_frame._self_test`, :156) and pairs with the published row; the raw box pairs with nothing |
| Listing check | One listing page and one street-guide page from 1906BPL |
| djvu fallback | Durham page 119 equals hOCR leaf 120. Lakeside page 1317 parses to 339 lines (offline only: it is a gold page). |
| Held out | 1906BPL leaf 65 (gold) gets no Read button; leaf 611 (adjacent) stays in leaf 606's window as context, and none of its lines appears in the output |
| Output | The CSV cell for `- 44 Philip` gets its apostrophe; a year of 1066 is refused; model output with `<b>` shows as text |

**One page against the whole volume, as a harness.** Turn the section 5 measurements into a
script over 25 random listing leaves per volume, run after every change. The section 5 scripts
are kept in the lab's git-ignored `data/ia_page_demo_research/` (its README says which does what).
- **Lines** (CPU): 1856BPL, 1906BPL, Trow 1907 p3, Doggett 1845 and `micro_IABROOKLYN_0040`, plus
  Durham 1907 and the other-city books reported apart. The reference is the whole volume run
  through the same code on IA's hOCR **with the same settings**, so the harness measures page
  context and nothing else. The lab's IA word dumps (`data/survey_ocr/<id>_words.ia.jsonl.gz`,
  read through `survey_harvest.WordDump`, which stands in for `Item`) give both sides offline;
  the live fetch is tested separately.
- **Records** (CPU): 1906BPL, Trow 1907 p3 and Doggett 1845, on saved production predictions, so
  the model is held fixed. Use the prediction folders the current records came from, and
  re-measure the section 5 baselines on them first: section 5 read older folders (the research
  README lists them).
- The published records also differ by OCR; that difference is for the display (4.11), not for
  the harness.

**End to end on gold.**
- `cdpipeline/qa/ia_panel.py` already pairs gold rows with the lines the pipeline makes from IA's
  OCR. On the 17 book-scan sets (2,062 lines) that scored 55.2 whole-row exact with whole-volume
  context. One point is about 21 lines; a set holds about 120, and sets range from 50.0 to 88.0.
- Run the demo's one-page path over the same gold pages, offline. The gap is the cost of seeing
  one page.
- Before trusting the gap:
  - re-run the whole-volume baseline with today's code, or code changes since 55.2 was measured
    will show up as page cost;
  - measure the noise: run the whole-volume path twice with the batches in a different order,
    because the batch mix can move a few rows. If the noise is not well under 1 point, bring the
    numbers to hadro instead of applying the bar.

**The acceptance bars** (agreed with hadro 2026-12-15, to be revised as evidence comes in). They
are the evidence for going public in January, and they run as regression checks during the
build. A miss does not stop the build: it means finding out why before going public.

| Check | Bar | How it is measured | Milestone |
|---|---|---|---|
| Lines, New York | at least 95% of sampled leaves identical, **and** at least 99% of all sampled lines identical | the lines harness | 2 |
| Lines, other books | reported, no bar (Durham-type books are known to fail) | the lines harness on Durham and the other-city books | 2 |
| Long entries (`banner`) | no number: read every leaf where the page rule and the volume rule disagree, and check that each wide line kept is one entry, not two run together | the lines harness | 2 |
| Surnames, 1906BPL | `name_resolved` at least 99.5% | the records harness | 3 |
| Surnames, Trow 1907 p3 | at least 96.1%, and read the remaining ~4% once: it is a carry bug on one side or the other | the records harness | 3 |
| `district`, race | 100% (copied from the volume's settings, so anything less is a bug) | the records harness, with `doc=` | 3 |
| `usable` | at least 99.5% | the records harness | 3 |
| Model on the new GPU | at least 99% of lines identical to the L40S predictions, every difference read | about 200 panel lines against `data/kernel_test` | 4 |
| Speed | median New York page under about 15 s of GPU (the rate with fla; about 8 pages a day signed out) | lines per second, logged per call on the Space | 6 |
| Gold, New York | within 1 point of the fresh whole-volume baseline overall, and no set more than 5 points (about 6 lines) worse | the end-to-end run above | 7 |
| Gold, other cities | reported, no bar | the 12 pages, once labelled | 7 |

If fla does not work on ZeroGPU's GPU, a median page takes about 21 s (about 5 pages a day signed
out). That is a choice for hadro then, not a silent failure of the speed bar.
- **Other cities:** the gold-other-cities worktree has editors for Fergus Chicago 1839, McElroy
  Philadelphia 1855, Boston 1916 and Lakeside Chicago 1902, three pages each. They were not yet
  labelled on 2026-12-14. Once labelled, they give the first end-to-end score on unseen cities,
  through the demo's own core code, run offline.
- Minneapolis 1900's gold is from DirCity, not IA pages, so it cannot run through the demo.

**Held-out pages: the demo does not read them** (decided 2026-12-15).
- **The list:**
  - for the 26 New York volumes with `harvest.eval_holdout`, its `gold_leaves` and
    `adjacent_leaves`, and all of 1897BPL (`whole_volume`);
  - for the other-city gold, the 12 pages in the gold-other-cities editors, each with the leaf on
    either side, like the New York rule: Fergus 1839 leaves 21, 32, 36; McElroy 1855 leaves 156,
    282, 601; Boston 1916 leaves 323, 550, 1483; Lakeside 1902 leaves 655, 1317, 1581;
  - any new gold set built from IA pages adds its leaves.
- **On the Space**, such a page is shown but never read, never cached, and never used as an
  example. It may be a neighbour in another page's window, as unseen context (decided
  2026-12-15). Its published-records panel says "held out for
  testing", as the finder's README promises (`space/README.md:150`).
- **Offline**, the acceptance run (milestone 7) does run the core over gold pages. That is how the
  score is measured, and its output never goes to the Space.
- None of the New York pages named in this plan is held out (checked 2026-12-15). Two windows hold
  held-out leaves as context: 1906BPL leaf 606 (leaf 611) and 1876BPL leaf 376 (leaves 372–374).
- Because neighbours may be held out, the offline acceptance run sees the same context around a
  gold page as the whole-volume run does, which keeps that comparison clean.

**Smoke tests on the Space.**
- The model card's line, `[publisher=trow; year=1906] Breeze Geo paper 62 Duane h 430 W 57th`,
  must give its card answer; any reasoning text means a broken template.
- A `known_pages.py`, like the finder's `known_answers.py`: Doggett 1847 leaf 57 resolves from
  `/page/53`, has 170 hOCR lines, and its line "Board James D. flour, 210 Washington, h. 155
  Franklin" parses to those four fields.
- Example pages: none from the held-out list. For a dense "hard" example, choose a Lakeside page
  at least 6 leaves from 655, 1317 and 1581 at milestone 1, so that its ±5 window is whole.
- Log lines per second for each GPU call. Below about 7 means fla is not active.

**Parity of the model stack** goes off the Space, on NYU or an HF Job, with the same pins: about
200 panel lines against `data/kernel_test` in the lab. Owner testing on the private Space has a
free account's 5 GPU-minutes a day.

## 9. Risks and traps

| Risk | Evidence | What we do |
|---|---|---|
| The wrong page is read | `n<k>` is not the leaf (Hearnes n27 is leaf 28; Durham n119 is leaf 120) | Resolve through BookReader data. Show the page before any GPU use. Links carry the leaf. |
| A 200 answer is taken as the page | `_range_get` returns the whole body as the slice when it is at most twice the span (:400-402), and reads any body in full; Trow 1917 hOCR is 1,588 MB | Look at the status first; read 200s in chunks up to a cap; check every slice (4.4) |
| IA is slow or down | Small files took 0.3–8.3 s; IIIF failed 6 of 24 whole-page requests at 30 s (2026-11-25) | Timeouts with one retry, per-item caches, leaf-route images first. The page view still works without the parse. |
| The Space is a burden on archive.org | 3–5 requests per page view, from one region | A fetch cap, a named User-Agent, back-off on 429 and 503, a byte-budget cache (4.4) |
| No hOCR file, or no page index | Lakeside 1902 (measured); items without a page index not yet counted (M3) | One-page djvu.xml (4.4). Warn that words may be split. Refuse whole files over the cap. |
| One page lacks volume context | Section 5 | New York volumes: the release's settings (4.5). Others: ±5 leaves. Both: headers and the neighbours' raw lines |
| The release's mark set does not fit IA's text | 153 of 186 sidecars were derived on the re-OCR | Marks passed as confirmed, so the follower test still runs on IA's text; M1 measures |
| One merged-column leaf drops the page's wide entries | `MERGED_SPLIT_SHARE` is 2%: one leaf in 11 (:211, :1903) | Decide the rescue on the target page (4.5) |
| Indent calibration fails on books with few run-overs | Durham 1907, even with 11 leaves | M2 tries larger windows; an indent override in Advanced. A better one-column default is open. |
| `usable` read as the release flag | No sidecar means no non-entry pages (:464); one neighbour without `page_size` makes every role `thin` (:469) | `doc=` for New York; neighbours keep their geometry; a caption on other books (4.9) |
| Not a listing page | The model makes a record of every line | Single-page check (4.6); warn, not block; never feeds `usable` |
| Poor OCR on microfilm | 3–40% of lines exact | Warn, and name the book-scan twin |
| Fraktur OCR on some microfilm | `ocr_parameters` | Warn |
| Not English, or not Latin script | The model learned from US English directories | A warning, not a refusal (section 1) |
| A page asks for more GPU time than allowed, or than the visitor has left | Up to 941 lines: about 75 s with fla, 124 s without; the request is checked against remaining quota; the server's maximum is unknown | One generator call sized to the page; stop between batches and mark the rest "not read"; find the maximum at milestone 1.5 (4.7) |
| fla does not work on Blackwell in ZeroGPU | Only L40S parity exists; no `torch.compile` | Milestone 1.5 times the first and second calls. Without fla the rate is about 7.6 lines/s. |
| The adapter silently does not load, or changes | Wrong model class or missing keys (`qwen_predict.py:89-97`); mounts follow the latest commit | Fail start-up on missing keys or a different SHA-256; check the known answer |
| The model goes public before January | `RELEASE_PLAN.md:7-11` | Private Space in hadro's account; the adapter mounted from a private repo, never committed |
| A held-out page is read | Decision 4 | The held-out list in the settings file; no Read button; never cached or an example; context only in other pages' windows (section 8) |
| The pipeline changes alter the release | They land weeks before it ships | Off by default; the no-change check on a release volume (section 7) |
| Boxes land wrong on camera-frame or turned scans | Trow 1915/1917; 13.9% of New York lines are on turned pages | Check page size against the image. Map through scandata, or show no boxes and say why. |
| Live and published rows mispair on camera-frame volumes | Published `xywh` is in the camera frame there (`iiif_frame.xywh`) | Map live boxes through the same function before pairing (4.11) |
| Lines the filters drop vanish | `banner` dropped about 1,200 Durham entries | "Lines not read" list with reasons and dashed boxes |
| The year in IA's metadata is wrong | Fergus 1839 has date 1876 | Title year first; editable; four digits from 1700 to 1999 |
| A cached reading is stale | A key of identifier and leaf misses a changed OCR file or batch | Key on the OCR slice's hash, batch size and line settings too (4.10) |
| Untrusted input | Links, model output, CSV | Parse only the identifier and page, rebuild URLs; plain-text rendering; the CSV formula guard |
| Shared links break | Gradio reserved keys; record ids are positional | Keys `ia`, `leaf`, `year`, `pub`, `rec`; `rec` is a box corner, not a line number |
| The same page is read twice at once | The finder's overlapping-search bug | Cache in front of a lock, as `find_cached` does |
| Multi-book items | `micro_IABROOKLYN_0028` holds two books, `<id>` and `<id> 0. Prologue` | Carry the book's `subPrefix` from the link or BookReader data |

## 10. Build order

Each milestone is small and ends with a check. The review item each one answers is in brackets
(appendix D).

**Track P, the pipeline changes, before the release (about 8 January 2027)** [C2, C3, C4].
It runs ahead of the demo's milestones, because the release date is fixed and the demo's is not.
- P1. The `sweep` option for the page-level `banner` rule, in the lab, with the wide-line
  self-test (section 8).
- P2. `assemble`'s `doc=` and `folios=` arguments and `dropped_headers` taking rows, in the lab,
  on top of PIPELINE #51 (lab `29de2a5`), in the order hadro sets with release fix 6 (section 7).
- P3. The no-change check, then the port to `city-directory-pipeline` by the NOTES_AFTER_WEEK1
  rules, pushed privately.

*Check:* self-tests and `tools/mutate.py` clean or explained; one release volume byte-identical
with the options off; `check_manifest.py` clean. Milestones 2 and 3 then use these options rather
than build them.

0. **Four measurements** (laptop, CPU and network, about an hour each) [M1–M4].
   - **M1, what the window's mark set costs.** On 25 leaves each of 1906BPL and Trow 1907 p3,
     count lines whose leading token is normalized under the window's own marks and not under the
     volume's (passed as confirmed), or the reverse. Under 0.1% of lines is no concern. Around 0.5%
     means the model reads different text from what the release read.
   - **M2, how big a window the indent needs.** Durham 1907: `calibrate_indent` over ±5, ±15, ±25
     and ±50 leaves, reporting the threshold, `calibrated` and the run-over pairs. If 25 or 50
     calibrates, books outside New York fetch a larger window for calibration only.
   - **M3, items with hOCR but no page index.** Count them in a sample of the catalog and of other
     cities' directories, and time BookReader's text endpoint on one.
   - **M4, window fetch time.** The ±5 window in one range request on the five section-5 volumes.

   *Check:* the four results are written into sections 4.4, 4.5 and 5.
1. **Link to leaf, offline** (laptop, no GPU). Link parsing and resolving, tested on saved
   BookReader data, page indexes and `_page_numbers.json` for the appendix A items; the held-out
   check; the URL and host rules (4.1).
   *Check:* every appendix A link resolves to its leaf; held-out leaves are flagged;
   `tools/mutate.py` is clean or each survivor is explained.
1.5. **GPU smoke test on the personal Space** [O2]. Create the private ZeroGPU Space in hadro's
   second slot, mount the adapter, and install the pinned stack. At start-up, print the
   adapter-keys check and the SHA-256 check. Read 20 lines, the model card's line among them,
   twice, and log lines per second for each call. Request a long duration (e.g. 180 s) once, to
   find the server's maximum.
   *Check:* the card answer comes back; removing the adapter mount fails start-up; the first and
   second calls' rates are recorded (the first is not the steady rate); fla is active or not; the
   maximum duration is known. These four unknowns decide later design: fla on Blackwell, the
   pinned stack building, batch 64 fitting in 48 GB, and the first call's load time.
2. **Page and window to lines** (laptop, network) [C1, C2, C5]. The settings file and its
   generator; fetching the window in one range request with the new fetch rules; `sweep` with the
   volume's or the window's settings and the page-level `banner` option; kept and dropped lines;
   the djvu fallback.
   *Check:* 1856BPL leaf 200 gives the whole volume's 96 lines; Durham leaf 274 shows the indent
   warning; a non-gold Lakeside page parses; the fetch and wide-line self-tests pass; the lines
   harness meets the section 8 line bars, and every `banner` disagreement has been read.
3. **Guard and assembly from saved predictions** (laptop) [C3, C4]. `assemble` with `doc=`,
   `folios=` and the dropped rows, on New York pages that have production predictions, with the
   window.
   *Check:* the harness meets the bars chosen in section 8; the `district` and `usable` cases pass.
4. **Model stack parity** (NYU or an HF Job). The new loader with the pinned stack on about 200
   panel lines. Milestone 1.5 shows the stack runs; this shows it reads the same.
   *Check:* the model bar in section 8 (at least 99% of lines identical to the `data/kernel_test`
   predictions, every difference read); the adapter-keys check fails
   when the adapter is removed.
5. **The app, locally** (CPU, predictions from a cache or a stub) [U1, U2, U3, S1, O4]. Both
   steps, outlines and focus numbers, table, lines not read, downloads, deep links, errors,
   the held-out notice and the published-records panel with the OCR/context split.
   *Check:* `known_pages.py` passes; the deep-link keys round-trip in a self-test; the output
   self-tests pass; keyboard and contrast checks as for the finder.
6. **The private ZeroGPU Space** (the same Space as 1.5) [O1, O3, U4]. One generator call per
   page, the fetch cap and cache budget, the full cache key, the example pages pre-read.
   *Check:* 3–4 pages timed (first and second call, lines per second, fla active); the quota
   refusal seen; a forced short duration returns partial records with `truncated: true`; spread
   over days for the 5-minute quota.
7. **Acceptance on gold** (offline). The demo's core over the ia_panel gold pages, and the
   other-city gold once labelled.
   *Check:* the numbers go to hadro against the section 8 bars.
8. **Public, at hadro's go,** with the January 2027 release and not before (decided).

## 11. Decisions for hadro

**Decided 2026-12-15:**
1. **Where the Space lives:** hadro's personal account, second ZeroGPU slot, private.
2. **The adapter's home:** private in the same account, mounted from `hadro/cde-4b-100k`.
3. **When it goes public:** not before the January 2027 release.
4. **Held-out gold pages:** the demo does not read them. Section 8 says how far that goes.
5. **Held-out leaves as neighbours:** allowed, as unseen context in another page's window.
6. **The pipeline changes** in section 7: into the release before it ships, about 8 January 2027
   (section 10, track P).
7. **The acceptance bars:** the table in section 8, to be revised as evidence comes in.

Nothing in this section is open. What still needs hadro during the build (the #51 choice, creating
the Space, sending the NYU runbook, every push) is listed in `docs/IA_PAGE_DEMO_HANDOFF.md`.

## 12. Later

- **Uploads.** Tesseract for boxes plus LightOnOCR-3 on half-column tiles, then
  `reocr_pair.pair_tile`. That roughly doubles the GPU time per page and has never run on one
  page.
- **Re-OCR of an IA page with LightOnOCR-3,** keeping IA's word boxes as the book-scan re-OCR did.
  It is worth about 12 points on New York book scans.
- **An MCP tool** for the read step, as the finder has `find_address`. Calls would use the
  caller's ZeroGPU quota.
- **A better one-column indent default** (the Durham case).
- **Reading a page in parts** for a visitor whose remaining quota is too small for the whole page.
- **Several pages or a page range,** within quota limits.
- **For the public release:** move the app into the hub, and decide between this personal Space
  and an organization Space.

---

## Appendix A: test links

Checked from IA's BookReader data or page numbers on 2026-12-14 and 2026-12-15:

| Link | Expected | Source |
|---|---|---|
| `archive.org/details/hearnesbrooklync1852unse/page/n27` | leaf 28 | BookReader data, live 2026-12-15 |
| `.../hearnesbrooklync1852unse/page/n140` | leaf 141 | same |
| `.../hearnesbrooklync1852unse/page/n200` | leaf 205 | same |
| `archive.org/details/durhamncdirector1907hill/page/n119` | leaf 120 (printed 118) | BookReader data, 2026-12-14 |
| `.../durhamncdirector1907hill/page/268` | leaf 274 | same (`pageNum` 268) |
| `archive.org/details/LakesideCityDirectoryOfChicago1902/page/n1317` | leaf 1317; no hOCR, so djvu.xml; **a gold page, so held out:** offline tests only | same; metadata file list |
| `archive.org/details/doggettsnewyorkc1847dogg/page/53` | leaf 57 | `_page_numbers.json`, 2026-12-14 |
| `archive.org/details/LakesideCityDirectoryOfChicago1902` | asks for a page | rule |
| `iiif.archive.org/iiif/1906BPL$606/full/pct:40/0/default.jpg` | leaf 606 | rule (IIIF canvas = leaf) |
| `archive.org/download/1857BPL/page/leaf200_s2.jpg` | leaf 200 | rule |
| `bd-1803` pages | files named `BD_1803_hocr.html`, found from the file list | `prefix_from_names` self-test |

Before milestone 1 is done, add a `/stream/...#page/n<k>` link and a multi-book (`subPrefix`)
link, both checked live, and a Lakeside page that is not held out.

## Appendix B: measured timings and sizes

| What | Result | When |
|---|---|---|
| Metadata API | 0.31 s (Lakeside), 6.55 s (Fergus) | 2026-12-14 |
| BookReader data | 0.71 s, 203 KB (Hearnes) | 2026-12-15 |
| `_hocr_pageindex.json.gz` | 2.3 s, 6.8 KB | 2026-12-14 |
| One hOCR page by range | 4.3 s, 170 KB (302 redirect, then 206) | 2026-12-14 |
| One djvu.xml page (BookReader endpoint) | 3.5 s, 33 KB (Durham) | 2026-12-15 |
| `page/leaf57_s2.jpg` | 2.1 s, 523 KB | 2026-12-14 |
| `_page_numbers.json` | 8.3 s, 88 KB | 2026-12-14 |
| `_scandata.xml` | 6.7 s, 757 KB | 2026-12-14 |
| Published records for one page (DuckDB, local) | 0.01–0.06 s | 2026-12-14 |
| 4B decode, L40S, batch 64 | 12.6 lines/s with fla, 7.6 without | NYU job 20524162 (October) |

## Appendix C: sources

- [ZeroGPU docs](https://huggingface.co/docs/hub/spaces-zerogpu) (fetched 2026-12-14 and
  2026-12-15)
- The `spaces` package 0.46.0 from PyPI (read 2026-12-15): `zero/decorator.py` (generator
  support), `zero/client.py` (the quota check and the maximum-duration refusal)
- [Spaces GPU hardware](https://huggingface.co/docs/hub/spaces-gpus) and
  [HF pricing](https://huggingface.co/pricing) (search results, 2026-12-14)
- IA: `archive.org/metadata/<id>`, BookReader's `BookReaderJSIA.php` and
  `BookReaderGetTextWrapper.php`, `_hocr_pageindex.json.gz`
- Lab docs: `docs/PIPELINE.md` (kernel test, re-OCR), `docs/BOOKSCAN_HANDOFF.md` (rates),
  `docs/IA_PAGE_DEMO_REVIEW.md` (the review)
- Release: `cde-split/RELEASE_PLAN.md`, `RELEASE_REVIEW_2026-12-10.md`, `NOTES_AFTER_WEEK1.md`

## Appendix D: the review, item by item

`docs/IA_PAGE_DEMO_REVIEW.md` (2026-12-15) reviewed the first version of this plan. Each claim it
marks as verified was checked again in the code, the sidecars or the `spaces` source before being
taken. Some of its line numbers are a line or two off; this plan cites the lines as read.

| Item | What this plan did | Where |
|---|---|---|
| C1, volume settings from the sidecar | Taken, with a correction: 153 of 186 sidecars were derived on the re-OCR, so passing the marks as confirmed approximates the release's set and does not reproduce it. The hand pins are already in the sidecar. Its 117-normalization check is dropped: 117 came from the CLI's own gate on IA's hOCR, not from the volume's settings | 4.5, 5, 8 |
| C2, the `banner` rescue over a window | Taken: decided on the target page. Unlike the review, the page rule applies to New York volumes too, because the sidecars' gutter counts were taken on the re-OCR dump | 4.5, 8 |
| C3, `usable` without the sidecar | Taken: `doc=`, neighbours keep their geometry, listing check kept out of `usable`, caption | 4.6, 4.9 |
| C4, `book_says` | Taken, through `doc=` and the settings file | 4.9, 7 |
| C5, a 200 taken as the slice | Taken, with the self-tests | 4.4, 8 |
| C6, pairing on camera frames | Taken, as one rule: map the live box through `iiif_frame.xywh`, then pair by overlap, then text | 4.11, 8 |
| O1, call length | The structure is taken: one generator call per page, truncation marked. The premise is corrected: the docs set no 120 s ceiling (120 is an example). The server does have a maximum, value unknown, and the `spaces` source shows the requested duration is checked against remaining quota | 4.7, 6 |
| O2, an early GPU smoke test | Taken as milestone 1.5 | 10 |
| O3, archive.org load, disk, no page index | Taken; M3 counts the no-index items | 4.4, 10 |
| O4, GPU errors | Taken | 3 |
| U1, which directories | Taken | 1, 3 |
| U2, two differences at once | Taken | 4.11 |
| U3, too many numbered boxes | Taken | 3, 4.10 |
| U4, cache key | Taken. Its suggestion to read held-out pages without caching them is replaced by decision 4 | 4.10, 8 |
| S1, small safety items | Taken. The year range is 1700–1999 with a warning outside 1786–1922, not 1780–1935, so later books from other cities are not refused | 3, 4.1, 4.3 |
| M1–M4 | Taken as milestone 0 | 10 |

Found while checking the review, and not in it:
- The ABBYY-8 digit fix (`digit_s`) is a fourth setting, which the survey applies and the release
  ingest CLI does not.
- Lakeside leaf 1317, used in the first version as a test link, is an other-city gold page.
- `leaf_bands` is decided per leaf, so it is not a volume setting.
- Volume mounts are unpinned, so the adapter is checked by SHA-256.
