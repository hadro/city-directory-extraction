---
title: City Directory Address Finder
colorFrom: gray
colorTo: blue
sdk: gradio
sdk_version: 6.31.0
python_version: "3.12"
app_file: app.py
pinned: false
---

# space/ — the address finder as a Hugging Face Space

`browse/find_address.py`'s search as a web page: every line that may give an address, OCR
misreadings included, each with its line image from the Internet Archive. It runs on DuckDB over
the records Parquet and a word index beside it, with no SQLite. At 15.5M rows (2026-11-04, all
three tiers), on the laptop held to 2 threads (the free CPU tier's count, the tier first planned for; it now needs PRO, "Hardware" below): it starts in ~8 s and
2.7 GB (the records go into memory, compacted: "Memory" below), and a search with the resident
trace takes 0.9-1.9 s ("100
5th av", 23,633 hits, 3.1 s). The full scan it replaced took 9-14 s on 8 threads (PIPELINE #39).
`browse/find_address.py` runs this same search, reading the file instead of loading it (~3 s for
one search).

A second tab, **Browse** (`browse.py`, 2026-11-07), is a faceted browser over all the lines: what
browse.db's Datasette does, on the same DuckDB table, as a prototype for a hosted data browser
(Datasette needs a Docker Space, which needs a paid plan). See "The Browse tab" below.

## Running it locally

```bash
uv run space/build_parquet.py        # data/browse.db -> data/space/records.parquet (~4 min, ~560 MB)
                                     #   + records.words.parquet (~1 min, ~143 MB)
                                     #   + records.terms.parquet (~1 min, ~146 MB)
uv run --with-requirements space/requirements.txt python space/app.py
open http://127.0.0.1:7860
```

`build_parquet.py` makes a stand-in for the release: only the columns the app reads, the
`eval_holdout` rows dropped, ordered by year, volume, leaf and line. Then it writes the two word
indexes beside it (`--index-only` writes just those, for a Parquet that is already there). Rebuild both
after `browse/build_db.py` picks up new records. `RECORDS_PARQUET` points the app at another file;
`PORT` changes the port.

**The word index.** `records.words.parquet` lists every word of `raw_line`, `address_resolved` and
`home_address_resolved` (lowercased, split on anything but a-z and 0-9) with the row numbers holding
it, sorted by word, so a search reads only the row groups of its own words. It is stamped with the
records' row count and a fingerprint of their record ids in order. An index that is missing or
stamped for other records is rebuilt in memory at start-up, with a warning; that takes about a
minute on 8 threads and several on 2, so ship it beside the records. A search takes the rows
holding a street spelling or a number form that also hold a word reading as the number or one
digit off (every grade needs one). Of those it grades only the ones where such a token is followed,
within a few tokens, by a piece of the street word (`address_shape` in `search.py`). A line that
may wrap the address (a near number among its last two tokens) is read on into its next line only
when the two lines together have that shape. Both shape tests run in DuckDB, as RE2 patterns
translated from the Python ones (`re2`), so the rest never reach Python. All of these are
conditions every match meets, so the hits are the same as a full scan's: checked on 17 addresses
against the scanning version on 2026-11-04, and on 40 after the shape tests moved into DuckDB. The word counts behind `other_streets` are now rows
holding the word, the same count the CLI uses (`fts5vocab`'s `doc`), not occurrences. On one of the
17 that dropped one more spelling as another street: a Brooklyn address lost two `near` lines on
Ferns.

The files:

- **`search.py`:** the DuckDB search. It grades lines with `find_address`'s own readers, so the
  script and the page agree. Run it directly to test without the page:
  `uv run --with duckdb==2.0.0 python space/search.py data/space/records.parquet "45 Fulton"`.
- **`app.py`:** the Gradio page, both tabs.
- **`browse.py`:** the Browse tab's queries. Run it directly to time searches without the page:
  `uv run --with duckdb==2.0.0 python space/browse.py data/space/records.parquet "smith grocer"`.
- **`build_parquet.py`:** the local stand-in above.
- **`timing_start.py`:** the test Space's start-up script, which runs the timing before the app
  ("The test Space" below).
- **`where.py`:** where the address is today (below). Run it directly to test one borough:
  `uv run --with duckdb==2.0.0 python space/where.py "155 Franklin av" Brooklyn`.
- **`eras.py`:** a renumbered street's old numbers (below). `uv run --with duckdb==2.0.0 python
  space/eras.py` runs its asserts.
- **`check_eras.py`:** the headless-Chrome cases for it (below).
- **`here.py`:** the buildings where you're standing (below). Run it directly with a point:
  `uv run --with duckdb==2.0.0 python space/here.py 40.78002 -73.97748`.

**Where an address is.** The "Boroughs" boxes under "Search options" (Manhattan, Brooklyn, Bronx,
Outside NYC, which is `Elsewhere` in the code and the CSV) filter
on each line's own place, not its directory's. A marker printed right after the matched street
decides it: Trow's prints Brooklyn homes as "h 217 Berkeley pl Bklyn", and Brooklyn's
directories print New York addresses as "107 Fulton, N. Y." or "Mhtn" (`MARKERS` in `search.py`,
with OCR forms such as Eklyn and Mhta). A marker further along the line belongs to another
address in it ("683 B'way Mhtn h 106 Berkeley pl"), so it doesn't count. Without a marker, an
address takes its directory's city: Brooklyn or Williamsburgh for theirs, Manhattan for New
York's, which before 1898 was the City of New York. Each line's badge says which way it was
decided. Where a directory left the marker out, or the OCR lost it, the line goes to the
directory's city: 2 Trow's lines for one Brooklyn street show as Manhattan.
"45 Fulton" splits 2,318 Brooklyn / 1,711 Manhattan / 15 elsewhere.

**The Bronx.** The West Bronx joined the city in 1874 and the East Bronx in 1895, and Trow's lists
their people unmarked, so a New York directory's line went to Manhattan whatever its street. From
1874, such a line (or one marked only "N. Y.") goes to the Bronx when the street's house numbers
there reach its number today and Manhattan's do not (`boroughs.py`, from NYC's street centerline:
`streets_mn_bx.csv`; Third av at 2900 is the Bronx's, at 1200 Manhattan's; Courtlandt av is the
Bronx's only). A street renamed or gone since decides nothing, nor does a number past today's
range. In a sample of 300,000 Trow lines, 6.8% of the 1900s addresses went to the Bronx, 9.5% of
the 1910s, 13.2% of 1922's (PIPELINE #46). A place typed after the street ("229 B'way N.Y.",
"62 Euclid av Bklyn") picks the places to show; "N. Y." means Manhattan and the Bronx.

**Downloads.** After a search, "Download the matches" gives every line found as a CSV, near
misses included (the page shows at most 300 of those), with the place filter applied: grade,
flag, place and its marker, directory, record id, resolved name and occupation, the line, its
resolved addresses, and the line and page image URLs. With "Also show other years for the people
found" ticked (the resident trace),
"Download the resident trace" gives each traced person's line in every volume, and whether it
gives the address (`gives_address`: its grade, or `no`).

**Namesakes in the trace.** The trace matches on the resolved name alone, so a common one gathers
namesakes: "Williams William" at 155 Franklin brings 141 lines, every William Williams from 1798
on. "Hide people who are probably someone else with the same name" (under "Search options", on
by default) moves a traced line that does not give the
address under its person, closed, when its HOME is in another place than all of the person's
lines at the address (the part after its last `h`, read for a marker as above, a marker before
a street word being a street: "N Y av" and "Jamaica av" are Brooklyn's), or it is more than
`TRACE_YEARS` (10) from all of them. Williams William keeps 17, Donovan John J 25 of 103. The
CSV keeps every line, with `left_out` saying why ("in Manhattan", "elsewhere", "28 years from
the address") and the line's `place`. What it cannot tell: a namesake in the same borough and
years ("Keiser August mechanic h 1096 Halsey" beside the optician at 62 Euclid av), which only
the occupation or the home could separate.

**Being kind to IA's image server.** A line image is fetched only when its row is on screen (within
200 px), so nothing in a closed section is requested until it's opened. At most 4 requests are in
flight (`IMG_AT_ONCE` in `app.py`). An image asks for `,64` (64 px high, the smallest useful
download) and falls back to `max` once, the size rule of `browse/plugins/records_cells.py`. A
request IA leaves hanging frees its slot after 15 s. The "nearby lines" link and the page overlay (the
Browse tab's, with the line's box drawn on the page) fetch only when clicked. Measured in headless Chrome on 2026-11-01: no image in a closed section was requested,
and none from a previous search. IA took 10–25 s an image that day, so rows fill in slowly.

**Plain words and accessibility** (2026-11-22, WCAG 2.2 AA, checked in headless Chrome). The page
answers first: a status line ("107 listings for 155 Franklin, 1835–1912. Below them: …"), then
the listings by plain-named grade (`NAMES`, `ABOUT` in `app.py`; "At this address" is `exact`),
split by borough where there are several, then the map. The spellings tried sit under "How we
searched"; record ids are in the CSV only. What keeps it AA:
- `THEME`: Gradio's grey helper text (about 2:1) and white on its orange (2.8:1) fail AA in light
  mode, so the subdued text is neutral-600 and the primary orange 700. 0 contrast failures after,
  light and dark, against 857 text elements before on "155 Franklin".
- A focus outline on everything (`:focus-visible` in `CSS`): Gradio's is invisible on the primary
  button and on checked boxes.
- `#status` is a live region (`STATUS_JS`): a screen reader hears "Searching…" and then the
  answer, or the address error. The search's progress timer is kept out of it
  (`show_progress_on=result`), else it reads "processing | 0.4s" ten times a second. Gradio's own
  announcer still says "common.complete", an untranslated label of its own.
- The page overlay is a `<dialog>` opened with `showModal()`: focus goes to its Close button,
  stays inside, and returns to the "see on page" button on close (Escape, Close, or a click
  outside). The Browse tab shares it.

**Analytics.** With `GOATCOUNTER_CODE` set (a Space variable: the `code` of
`https://code.goatcounter.com`), the page loads GoatCounter, which keeps no cookies and nothing
personal: the page view, and an event per search by its kind (`search`, `search-here`,
`browse-search`), never the address or words typed, nor the location. Unset, nothing loads.

**Lines with no image.** A line no OCR layer placed (`line_source` model-only in browse.db, the
Parquet's `standin_box`: 190,999 lines, 88,835 usable) has a stand-in box, so its crop shows some
other line. Such a line shows "no line image" and a page link without a box, and its CSVs leave
`line_image` blank (PIPELINE #44).

**Memory.** The records sit in DuckDB in memory, compacted by `search.compact_table`: short text
of few values (volume, city, borough, publisher, role, scan, label) as ENUMs, and `record_id`,
`crop` and `label`'s text rebuilt when read (VIRTUAL columns), every value the same as the
file's. 2,674 MB, from 5,773; with the Browse tab 2.7 GB. The memory stays flat under use: 200
searches and Browse queries moved DuckDB's count by 0 MB (2026-11-21). A `memory_limit` of 3 GB
held the old table to 3.6 GB but made searches 3-4x slower, and DuckDB's in-memory COMPRESS
saved nothing; neither is used.

**Where it is today.** After the lines come up, `where.py` puts a map of the address as it is
today above them, one per borough with lines found (Manhattan, Brooklyn, Bronx; not "Elsewhere"). The
point comes from NYC GeoSearch (NYC Planning Labs, open data, no key), and the map is an
OpenStreetMap embed. Each map carries the caveat that streets were renumbered, renamed and cut
through, so an old line's building may not be the one pinned. A map is pinned only when
GeoSearch has ONE street today with the borough, the number, the street's name and its type. The
type is the one asked, or else the one the lines found print most often. Otherwise the page says
why there is no pin:
- "155 Franklin" in Brooklyn's lines is Franklin av, and pins there, though Brooklyn also has a
  Franklin st.
- "131 110th st" is East or West, so there's no pin, and both are listed.
- Brooklyn's 45 Fulton is not there today: GeoSearch answers 415 Fulton and Manhattan's 45
  Fulton, which is why its own `match_type` is not trusted.
- 294 Court st: the street is there today but the number is not (292 and 296 are), so the page
  says so and links the nearest number on the same side, looking up to 6 either way.

With `GOOGLE_MAPS_API_KEY` set (on the Space, a secret), each pin also gets a "Street View ↗"
link. It appears only when Google's metadata request, which is free, finds Google's own outdoor
panorama within 50 m, and the link opens it turned toward the address. It is a link, not an
embed, because Google's Maps Platform terms restrict its content beside a non-Google map; check
those terms before embedding it. The key never reaches the page. Without a key there is no link.
Restrict the key to the Street View Static API, and give it no website (HTTP referrer)
restriction: the request comes from the Python server, which sends no referrer, so it would be
refused. Answers are cached for the server's lifetime, and a GeoSearch failure is not cached.

Locally, the key goes in `.env` at the repo root (git ignores it) as
`GOOGLE_MAPS_API_KEY=...`, and uv passes it in:

```bash
uv run --env-file .env --with-requirements space/requirements.txt python space/app.py
uv run --env-file .env --with duckdb==2.0.0 python space/where.py "155 Franklin av" Brooklyn
```

The second prints the point and, on its second line, the Street View link: `None` means Google
has no panorama of its own within 50 m, and `no GOOGLE_MAPS_API_KEY` means the key wasn't read.
As of 2026-11-04 the check had been tested only against mocked metadata answers (Google's own
panorama 29 m off, linked with heading 30°; a user's photosphere, one ~110 m off, and
ZERO_RESULTS, none linked), never against Google itself. On 2026-11-05 it worked against Google
on the test Space (key as a Space secret): "155 Franklin" gave a Street View link for each pin,
Manhattan's Franklin St (heading 188°) and Brooklyn's Franklin Av (97°), with no key in the page.

**Where you're standing** (`here.py`, 2026-11-14). "Search where I'm standing", at the top of
the finder, asks the browser for its location and searches the building in front of it.
- **The buildings.** GeoSearch's reverse lookup (`/v2/reverse`, the same service, no key) answers
  the 40 address points nearest a point, each with its building (BIN) and lot (BBL) from the
  city's Property Address Directory, which lists every address of a building: 11 Wall st's is
  9-21 Wall st, 2-6 Broad st and 6 New st. They are grouped by building. A placeholder BIN
  (1000000, 3000000: no building) groups by lot. A big building can take all 40 points, so when an
  answer holds fewer than 6 buildings, four more points 35 m away are asked too.
- **Nearest by its walls.** The buildings are ranked by the distance to their nearest wall, from
  the city's building footprints (NYC Open Data `5zhs-2jue`, no key, asked by BIN in one request):
  an address point can be far from a big building's wall. At Wall and Broad, 11 Wall st's address
  point is 31 m off and 23 New st's 56 m (4th), while their walls are 8 m and 6 m away (1st);
  near Times Square 1540 Broadway goes from 58 m to 14 m. Inside a footprint is 0 m ("you're at
  it"). A building with no footprint (a placeholder BIN, a new building) keeps its address point's
  distance, and the note says which it is. The footprints' `within_circle` is not used: it leaves
  out a building reaching past the circle (none within 80 m of Times Square). They hold today's
  buildings only (14 of 1.08M are demolitions), so they say nothing of the ones before.
- **Which name.** The directory lists other names for an address: old ones (340 Lenox av beside
  Malcolm X Blvd, 836 6 Avenue beside Avenue of the Americas), spellings (Mac Donough, Mc Donough,
  Macdonough), short forms (B'way). Names given after 1922 are dropped (`CO_NAMES`). Spellings of
  one street (one letter apart, words joined) are one, under the spelling whose street word the
  directories print most (`Records.street_lines`, from the word index). Other names at one number
  are kept: 649 Classon av is also 649 Union pl. Numbered streets as the lines print them: WEST 76
  STREET is W 76th st.
- **The page.** The nearest building is searched at once, with its address in the box and the
  places set to its borough. Below the note, the six nearest buildings ("17 m · 649 Classon av (+4
  more) · built 1930") and the chosen one's addresses can be tapped for another. A phone's fix is
  often 5-15 m outdoors and worse among tall buildings, while a lot is about 8 m wide; the note
  says so when the fix is over 16 m. A typed address forgets the location and sets the places back
  to all three. The places now search on `.input`, not `.change`, so a located search setting them
  does not search twice.
- **When it was built.** PLUTO (NYC Planning's tax-lot data, NYC Open Data `64uk-42ks`, no key),
  one request for all six lots: year built, floors, landmark status, historic district. After the
  search the note counts the lines found from before that year ("17 of the 24 lines found are
  from before 1901"). The year is the lot's (its main building's where there are several) and
  approximate for many old buildings. A condominium is filed under another lot, so it has none
  (the footprint's year is shown then, where it has one), and a vacant lot says so. The footprints
  give a year per building, the same as PLUTO's for all but 2 of ~25 checked (the Stock
  Exchange's two: 1901 in PLUTO, 1904 there); PLUTO's is the one shown. 21% of Brooklyn's lots
  have more than one building (6% of Manhattan's), mostly, it seems, a rear garage or shed.
- **Years that are estimates.** Many of PLUTO's years are filled in, not known: 1899 holds 16,745
  of Manhattan's and Brooklyn's lots and 1898 434; 1931 17,996 and 1932 400. Every year with 1,000+
  lots and over 4 times the years around it is in `here.ESTIMATED`: 1899, 1900, 1901, 1905, then
  every fifth year to 1970, and 1931. Only 8,103 lots have a year before 1880, so 1899 reads as "1899
  or earlier". Found at 462 Court st (hadro's photo, 2026-11-14): an older-looking rowhouse of 3
  floors with stone lintels and a bracketed cornice, "1931" with no alteration on record, like the
  five lots beside it, while 35 of the block's 60 lots are "1899". Such a year is shown as "Built 1931,
  likely an estimate" ("built 1931?" in the list), with the counts, and the note neither counts
  the lines before it nor calls them an earlier building's. The six "1931" lots are the block's
  row with shops below (tax classes S1, S2); the year may be when the row was re-recorded, but
  nothing on record says so.
- **Not waiting on NYC Open Data.** It answers a query it has not seen in ~0.3 s, but about one in
  three took 3-6 s on 2026-11-14 (whatever the form of the query), and one it has seen in ~0.25 s.
  So the footprints get 2.5 s (else the buildings rank by address point) and PLUTO 1.5 s from
  when both are asked. Without PLUTO by then, the lines are searched at once (the nearest address
  first, not PLUTO's), and PLUTO is asked the same query again beside the search (`fill_lots`),
  then the note and the list get its years.
- **Privacy.** Nothing is asked until the button is pressed. The location goes from the browser to
  the Space, and from there to GeoSearch; nothing logs or keeps it.
- **Inside the Space's page.** A browser lets a page in an iframe ask for the location only when
  the outer page allows it (`allow="geolocation"`), and on huggingface.co the app is in an iframe.
  Hugging Face's iframe allows it: its `allow` list holds `geolocation` (2026-11-14, read from a
  public Space's page; a private Space's page answers an API token 401, it wants a browser login).
  Where a page refuses it, Chromium says "disabled in this document by permissions policy" (a
  person's no is "User denied Geolocation"), and the note links to the app on its own page (its
  hf.space address), where it can ask.
- **Timing and checks**, 2026-11-14, in headless Chromium at an iPhone 13's size with a simulated
  location, against the live GeoSearch, footprints and PLUTO over a made-up records file: tap to
  lines and the full note 1.4-2.2 s (Upper West Side, Lenox av, a Brooklyn corner), 2.4 s at Wall
  st (the four more points); with PLUTO made always late, the same, its part arriving after.
  Also checked:
  Queens and Jersey City (the note says the directories cover Manhattan and Brooklyn), a refusal,
  the app in a cross-origin iframe without `allow="geolocation"`, tapping another building and
  another address, and a typed search after a located one. On the test Space since 2026-11-14
  (below), built and running; not yet tried there or on a phone.
- **Not handled.** The finder's address reader takes "Avenue B" as the street "avenue", so
  Manhattan's lettered avenues and Brooklyn's (Avenue J) search badly, typed or located. Renamings
  within the directories' years (Columbus av was 9th av until 1890) are only there when the
  city's address list kept the old name; the address box can be edited.

The page and the script give the same lines: since 2026-11-04 the script runs this search over
the same Parquet. So neither shows a held-out row, such as line 1906BPL:1193:111
(an `adjacent` holdout), which the script found when it read browse.db.

## Old numbers on renumbered streets (2026-11-15; on the test Space since 2026-11-22, not public)

Brooklyn renumbered most streets between its 1871 and 1875 directories (docs/RENUMBERING_PLAN.md),
so "465 Court st" before the change was about 643-651. For a Brooklyn address inside a fitted chain
the finder also searches the old numbers, each form only in its own years, and shows GROUPS under
a note that the street was likely renumbered between the two directories: "Listed as 465 Court
st, 1875 and later" and "Listed as 643-651 Court st, 1871 and earlier", the old one with a label
for its grade and a line in plain words on what it rests on (A, "likely match": an anchor's own
number or anchors within 10 on both sides, counted as residents who stayed put and street-guide
corners; B, "rough estimate": a wider bracket, with the nearest anchors; C, past a chain's end,
gives no numbers, only a note that there is not enough evidence). Brooklyn 1871-75 only. The
wording (eras.INTRO, NOTE, GRADES, rests_on) was rewritten for general readers 2026-11-19.

- **Data.** `crosswalk.csv` beside the records (`uv run --with duckdb==2.0.0 python
  addresses/export_crosswalk.py`, from `data/addresses/anchors.parquet`; 8,225 anchors, 344 KB).
  Without it the finder is as it was. A Space takes `eras.py`, `crosswalk.csv` and `addresses/fit.py`
  (stdlib only, imported by `eras.py` as `search.py` imports `find_address.py`); `RECORDS_COPY_TO`
  copies the CSV with the records.
- **Renamed and merged streets (2026-11-16).** `crosswalk.csv`'s `street` is the registry's id
  (addresses/registry.py), not always a key as printed; its last two columns say the rest. `old_street`
  is the key a chain's old numbers were printed under: a group is titled with it and searched on it
  ("Listed as 1173 Fulton av, 1871 and earlier" for a Fulton st address; Atlantic av's old numbers are on
  "Atlantic" and on "Atlantic av", two searches; one Baltic or Warren number was two houses, so one
  group per half, "Listed as 13 E Baltic st" and "Listed as 13 W Baltic st"). `keys` is the id's other printed keys
  (`registry.keys` in the later year, USED merges): a typed "Elliott pl" or "Atlantic" reaches "s
  elliott pl" or "atlantic av" through it, and a typed "E Baltic st, 1871 and earlier" range (a bracket
  link's form) through "e baltic". Nothing from addresses/ is read at run time. A file without the
  columns reads as before. A typed "13 E Baltic st" is the old form of a half, not a new number: no
  groups, as before. In the "1875 and later" group a Brooklyn line printed "E. Baltic" or "W. Baltic" (or "S.
  Elliott pl" for a typed "Elliott pl") is not flagged another street: after 1875 it is the same
  number on the one run (Hirsh 303 E. Baltic 1875, 303 Baltic 1876-78; Schilling 247 Baltic 1878-83,
  247 W. Baltic 1880; Burke 154 W. Baltic = 154 Baltic 1884; about 35 lines of E./W. 1875-89 against
  ~700 plain a directory). Fulton av and the other type renamings are left alone: not measured
  ("985 Fulton" after 1875 is printed bare, never "985 Fulton av", but that is one number).
- **Which forms.** `eras.forms`: per chain of the street, `fit.graded(chain, number, 1)`. A or B gives
  a bracket of old numbers, searched on the old side the chain is for, at most 5
  either side of its middle; a bracket wider than `WIDE` (20) is a note with a link, which types
  "644-696 Court st, 1871 and earlier" into the box (a range address, every other number, the old
  years; the older form ", before 1871-75" still reads). Two chains reaching one new number are two groups. Only when Brooklyn is among the places.
- **Years.** An old number is searched with `years=(None, 1871)` in SQL (`find(years=...)`), and its
  lines kept only where they are Brooklyn's (the marker rule). The new number is searched as
  before and Brooklyn's lines before 1875 dropped after grading, because "place" is decided from the
  marker in the line, which SQL cannot see; a Manhattan "100 Fulton st" keeps every year.
- **One search for the numbers.** `Records.find_numbers` searches several numbers of one street
  together, and `find_eras` hands it every old number of the plan at once: the street's spellings,
  the vocabulary's number forms and the read of each wrap candidate's next line (a join over all
  the records) are done once, not once per number; each number is still graded on its own, so the
  lines are the same as one `find` per number (checked 2026-11-16 on 465 Court st, 294 Court st,
  43 Atlantic av and the typed range 644-696: every line, grade, flag and place identical, and 31
  plain searches identical to the version before). Two-era 465 Court st went 2.3 s -> 1.1 s, the
  27-number range 3.4 -> 1.2 s, with one era 0.4-0.6 s; 43 Atlantic av 5.8 -> 4.0 s (one era 1.0):
  what is left there is Python grading 3,000-4,000 lines a number, `find_address`'s readers.
- **Street key.** `eras.street_key(fa.parse(...))` gives addresses/streets.py's key ("court",
  "myrtle av", "5 av", "n 2", "broadway" for B'way); `eras.py`'s asserts compare it with
  `streets.read` on 24 typed forms. A bare name is the st: "155 Franklin" is "franklin", which is
  not Franklin av, so a crosswalk with no Franklin st gives it no old numbers (it did take the av
  until 2026-11-16). Brooklyn's records print an avenue with its type (Myrtle av 95%, Bedford av
  96%, Gates, Putnam, Hudson 99%); where a bare name is common it is a st of its own (Union,
  Washington, Columbia, Boerum st). A district typed after the street ("56 Bedford av, E. D.") is
  read and keys "bedford av (e.d.)", another street than its namesake, as events.py keys it; the
  crosswalk has no such street yet (none has a chain), so it gives no groups. Fails: a place
  typed after the street, a half number.
- **Downloads.** The matches CSV gains `searched_as`, `era`, `crosswalk_grade` when there are groups
  (`crosswalk_grade` as the page labels it, "likely match" or "rough estimate"; empty for the new
  number's lines and a typed range).
- **Checks.** `eras.py` (asserts), `addresses/fit.py --self-test`, and `check_eras.py` against a
  server of your own (465/462/294 Court st, 181 Bridge st, 677 Myrtle av, 43 Atlantic av, 155
  Franklin (no groups: a st), the range link, and the renamed streets: 11 and 985 Fulton st, 13
  Atlantic av, 146 and 271 Baltic st, 49 Elliott pl and 49 S Elliott pl, each with a person's line
  before and after in the open; 62 Euclid av and 1 Wall st print what the page printed before, apart from the
  order of equally common spellings).

## The Browse tab

A prototype, 2026-11-07, of a hosted stand-in for browse.db's Datasette: search every text column,
narrow by year, usable lines (on by default) and facets with counts, page through, download a CSV. It reads the
finder's table `r` (the records in memory), so it costs no second copy of the data.

- **Search.** Every word must be in the line, in any of the `fts` columns of
  `browse/sources.toml` (`TERM_COLS`: the line, resolved name, occupation, employer, both
  addresses, spouse), or in the one picked under "Search in". `groc*` is any word starting `groc`
  (at most 300 of them, the commonest first). "1 letter off" or "2 letters off" takes every word
  within that many edits, for the OCR's misreadings: `petzholt` at 1 also finds petzhold,
  petzholdt, betzholt and petzolt. Words under 4 letters and numbers are always exact. The page
  lists the spellings searched and marks them in the lines.
- **Its index** is `records.terms.parquet`: every word of `TERM_COLS` with the rows holding it,
  sorted by word and stamped like the finder's. It is separate from the finder's
  `records.words.parquet`, which covers only the three address columns, because the finder's word
  counts decide which spellings are another street. If it is missing, it is built in memory at
  start-up with a warning.
- **Facets** (`FACETS` in `browse.py`): decade (shown as its years, 1850–1859), then the
  directory's city, publisher and directory, a chain in which each narrows the next one's list
  (Trow leaves Trow's volumes), then occupation (the 100 commonest; any other can be typed),
  line position, scan. Line position is `role`, where the line sits in its column from its box
  alone (`layout_roles`): starts an entry, continues the entry above, or other (headings, ads);
  `ROLES` in `app.py` words them, and a row is flagged unless it starts an entry. Each facet's
  counts are taken under every other choice but its own, so choosing one value leaves the others
  in the list to add. Values within a facet are OR, facets are AND.
- **Line images**, as browse.db's Datasette draws them (`browse/plugins/records_cells.py`): none
  is fetched until asked for. A row's `show` loads its image (and then reads `hide`), `open` is
  the line at full size, and `page` opens the line's whole page in an overlay with its box drawn
  on it, trying IA's sizes in turn as Datasette's page viewer does (Escape or a click outside
  closes it). "Show all line images" above the results shows every row's, and stays on for the
  next pages until pressed again. A shown image is fetched by `LAZY_JS`, so still at most 4 at a
  time and only on screen. All in `CROP_JS` in `app.py`; the finder tab still shows its images
  without a click. Checked in headless Chromium on 2026-11-08: no request to IA before a click.
- **Order**: the directories' own (year, volume, leaf, line), newest first, or name A-Z. 50 lines
  a page. The CSV is the first 50,000 lines of the search, with the line and page image URLs.
- **Timing**, on the laptop held to 2 threads over 15,497,151 lines (2026-11-07): start-up
  9.6 s for the records plus 2.0 s for the browser (its word list and the unfiltered counts),
  2.0 GB in all. A first search with every facet's counts: "grocer" 0.28 s, "john" (1.2M lines)
  0.59 s, "lawyer" in occupation 0.99 s, "smith" sorted by name 1.1 s, a volume or a decade
  ~0.15 s. Any later page or the same search again: ~0.02 s (the counts of the last 64 searches
  are kept). Through the page, from a headless browser: "smith grocer" 1.7 s, then the 1850 decade
  0.4 s and the next page 0.2 s.
- **Not done yet:** a link to a search (Datasette's URLs), phrase search, `race_designation_resolved`
  (left out until the release decides on it), and the model's own (unresolved) fields. The facet
  counts show when a facet's list is opened, not beside it.

## Putting it on Hugging Face (tested in a private Space; nothing public yet)

1. **The data.** The release Parquet, once it's up. The app reads these columns: `record_id`,
   `volume`, `leaf`, `line`, `year`, `label`, `usable`, `name_resolved`, `occupation_role`,
   `raw_line`, `address_resolved`, `home_address_resolved`, `crop`, and for the Browse tab
   `publisher`, `role`, `scan`, `employer`, `spouse_name`, `printed_page` (a facet or column
   the file lacks is left out of the tab). If the release lacks `line`
   or `label`, derive them: `line` from `record_id`, `label` from the volumes table. Download the
   files to the Space's disk at startup (`huggingface_hub.snapshot_download`) rather than reading
   `hf://` paths: the records go into memory, and every search reads the word index. Ship
   `records.words.parquet` and `records.terms.parquet` beside the records, built with
   `build_parquet.py --index-only --out <the release Parquet>`. It is tied to that file's rows and their order, so rebuild it whenever
   the release changes. The index names one file; a release in several files needs one index
   built over them in the order `read_parquet` reads them.
2. **The code.** A Space repo holding `app.py`, `search.py`, `browse.py`, `where.py`, `here.py`, `requirements.txt`,
   this README (its header is the Space config), and a copy of `browse/find_address.py`, and for the old numbers `eras.py`, `addresses/fit.py` and
   `crosswalk.csv`.
   `search.py` imports that copy when it's beside it. Set `GOOGLE_MAPS_API_KEY` as a Space
   secret for the Street View links ("Where it is today" above).
3. **Hardware.** ZeroGPU, the one Gradio hardware a free account may use (up to 2 Spaces; the free
   CPU tier now needs PRO: creating a cpu-basic Gradio Space answers 402). Timed there on
   2026-11-05 in a private Space, `hadro/cde-finder-timing`, with the code and both Parquets in
   the Space repo (724 MB, accepted). The container had a 16-CPU quota and 104 GB: start-up 2.7 s;
   a search with the trace 0.4-1.9 s ("1 Wall st", "100 5th av" ~4 s), and 0.7-3.3 s (5-6 s)
   through the page from outside. Held to 2 threads it is slower than the laptop's 2. The header's
   `python_version: "3.12"` matters: the image's default 3.10 has no duckdb 2.0.0. So does the
   never-called `@spaces.GPU` function in `app.py`: without one ZeroGPU stops the Space once it
   has started ("No @spaces.GPU function detected during startup", tried). Hosting a
   CPU-only app on ZeroGPU may be outside that program's intent; HF says nothing either way.
4. **Before it goes public:** the Space's name, namespace, visibility and data source are
   hadro's to decide, with the release (the memory's release-open-decisions; ask before any
   public upload). The data cannot sit in the Space repo: it is capped at 1 GB, history included
   (tried 2026-11-07, "Storage limit reached for this space (Max: 1 GB)"), and the code plus the
   three Parquets is ~890 MB. Mount a dataset repo as a volume instead, as the test Space does
   (below): no token needed, even for a private dataset of the same owner. Use `app.py` as the
   app_file, not `timing_start.py`.

### The test Space: hadro/cde-finder-timing

Private, on ZeroGPU, made 2026-11-05 to time the finder (PIPELINE #39). hadro: keep it for now,
it may be overwritten later. It sleeps after 48 h without visitors and wakes on the next visit.

**What is on it** (since 2026-11-07; Space history squashed that day, see below):
- Since 2026-11-22 (Space commit d15c12d): every code file from 9746b94, the renumbering groups
  included: `app.py`, `search.py`, `browse.py`, `where.py`, `here.py`, `eras.py`, `boroughs.py`
  with `streets_mn_bx.csv`, and copies of `addresses/fit.py` and `browse/find_address.py`. The
  Space's own README (a private note) was not replaced. Running 31 s after the push; "294 Court
  st", "600 Court st" and "151 Harrison st" checked through `gradio_client`.
- Since 2026-11-14 (Space commit dce3f32): `app.py`, `search.py` and `here.py` from c4da8a6, the
  location search. Before it, checked against the repo: `app.py` and `browse.py` were fc53696's,
  `search.py` 83c8cce's, `where.py` 3fe99b1's, `find_address.py` 82769e8's, and the last four
  were unchanged since, so they stayed. Built and running 98 s after the push.
- Before that, `app.py`, `search.py`, `browse.py` and `where.py` from c52e1fb plus the
  RECORDS_COPY_TO change (the commit after it). The README header says `app_file: app.py`,
  `python_version: "3.12"`, `sdk_version: 6.31.0`.
- `find_address.py` (from `browse/`) and `requirements.txt`.
- `start.py` and `finder_timing.py`, from the 2026-11-05 timing, kept but not run.
- The secret `GOOGLE_MAPS_API_KEY`, added by hadro. Adding a secret restarts the Space; no
  rebuild is needed, and the Street View links worked.
- The variables `RECORDS_PARQUET=/data/records.parquet` and `RECORDS_COPY_TO=/tmp/records`.
- A volume: the private dataset `hadro/cde-space-data`, mounted read-only at `/data`
  (`HfApi().set_space_volumes`, a `Volume(type='dataset', ...)`). `get_space_runtime().volumes`
  reads None, but the mount works.

**Its data** since 2026-11-22 (dataset commit ccf38b0) is the four files of `data/space/` as
built 2026-11-21: the records with #42-#46 (15,497,151 rows, 14,376,880 usable, the same counts
as the public finder's bfaa08f), their two indexes, and `crosswalk.csv`. The three Parquets'
sha256 were checked against the local files after the upload. Before it, the 2026-11-07 build:
the three files of `data/space/` as `build_parquet.py` wrote them then
(83c8cce), in the dataset `hadro/cde-space-data`:
- 15,497,151 lines from 152 volumes, 1786-1922, with 14,176,765 of them usable.
- That is every row of browse.db except the `eval_holdout` ones. After #41, browse.db has
  15,776,206 rows, 279,055 of them held out.
- 1897BPL is the one volume missing: all 259,714 of its lines are held out. About 19,000 more
  held-out lines are spread over other volumes.
- The three volumes browse.db had twice are in it once (`ROOTS_NEWEST_FIRST`).
- Rebuild the files with `build_parquet.py` after the next `build_db.py` run, then upload them
  to the dataset (`upload_folder(repo_id='hadro/cde-space-data', repo_type='dataset', ...)`) and
  restart the Space.

**Why the data is in a dataset** (2026-11-07). The rebuilt Parquets (~890 MB) would not go into
the Space repo, which held the old ones (724 MB). The 1 GB cap counts history; an upload is
checked against what is stored now plus its own size, before it replaces anything; and the
storage figure (`space_info(...).used_storage`) had not dropped 10 minutes after the old files
were deleted and the history squashed. Read straight from the mount, each search's first read of
its part of an index took 4-5 s (the first search after start-up 15 s), so `RECORDS_COPY_TO`
copies the three files to the Space's own disk at start-up: 4 s.

**Timed there on 2026-11-07**, through `gradio_client`, server time (wall clock adds ~0.3-1 s):
the finder with the trace 0.4-1.1 s ("45 Fulton" 1.6 s, "1 Wall st" 3.9 s, as before); Browse,
a first search right after start-up, 0.1-0.2 s ("grocer", "smith john", "john", "baker*").

**To change it**, stage the files in one folder (data files can be hard links) and upload
them with the library. `hf upload` re-creates the repo without the ZeroGPU flavour and
gets 402:

```bash
uv run --with huggingface_hub python -c "
from huggingface_hub import HfApi
HfApi().upload_folder(repo_id='hadro/cde-finder-timing', repo_type='space', folder_path='<staging>',
                      commit_message='...')"
```

A single file goes up with `upload_file(path_or_fileobj=..., path_in_repo=...)`. A push rebuilds
and restarts the Space, in under a minute on 2026-11-07.

**To watch it:**
- `HfApi().space_info('hadro/cde-finder-timing').runtime` gives the `stage` (BUILDING,
  APP_STARTING, RUNNING_APP_STARTING, RUNNING, BUILD_ERROR, RUNTIME_ERROR) and `raw['errorMessage']`.
- The logs are server-sent events; strip the `data: ` prefix and read each line's JSON `data`.
  `curl -s -N -m 25 -H "Authorization: Bearer $(hf auth token)"` against
  `https://huggingface.co/api/spaces/hadro/cde-finder-timing/logs/run` (or `/logs/build`)
  returns them. If `hf auth token` is missing, use `huggingface_hub.get_token()`.
- `app.py` prints the copy's time to the run log ("records and indexes copied to ...").
- Two pieces of noise after launch are harmless: the asyncio tracebacks ending in "Invalid file
  descriptor: -1", and "GRADIO_HOT_RELOAD: Launching demo not found in __main__".

**To time it from outside**, use `gradio_client` with hadro's token:
- `Client('hadro/cde-finder-timing', token=get_token())`.
- `predict(address, 2, people, ['Manhattan', 'Brooklyn', 'Elsewhere'], True,
  api_name='/search')` returns the page, the two downloads and the found state.
- `predict(places, api_name='/where_html')` on the same client then gives the map and the Street
  View links.
- The Browse tab's handlers are lambdas, so Gradio numbers them: `predict(query, in_col, dist,
  year_from, year_to, usable, sort, *([],) * 7, api_name='/lambda_23')` runs a search from its
  first page (`view_api()` lists the rest).
