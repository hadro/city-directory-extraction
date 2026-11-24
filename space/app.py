"""
A Gradio page over space/search.py: every line in the city directories that may give an
address, OCR misreadings included, each with its line image from the Internet Archive. "Search
where I'm standing" takes the phone's location to the building in front of it (space/here.py). A
second tab, Browse (space/browse.py), searches every text column and narrows by facets.

    uv run --with-requirements space/requirements.txt python space/app.py     # http://127.0.0.1:7860

RECORDS_PARQUET names the records file (default: a records.parquet beside this file, as on the
test Space, else data/space/records.parquet, which space/build_parquet.py makes).
"""
from __future__ import annotations

import collections
import csv
import html
import json
import os
import re
import shutil
import tempfile
import time
import urllib.parse
from pathlib import Path

import gradio as gr

import browse
import eras
import here
import where
from search import PLACES, TRACE_YEARS, Records, fa, index_path, split_place

HERE = Path(__file__).resolve().parent
# deployed, the records sit beside this file; in the repo, build_parquet.py's output
PARQUET = os.environ.get("RECORDS_PARQUET") or str(
    HERE / "records.parquet" if (HERE / "records.parquet").exists()
    else HERE.parent / "data" / "space" / "records.parquet")
# RECORDS_COPY_TO: copy the records and both indexes there first and read the copies. On the test
# Space the data is a dataset mounted over the network, where every search's first read of its
# part of an index took 4-5 s (~1 s once read).
if os.environ.get("RECORDS_COPY_TO"):
    t = time.time()
    dest = Path(os.environ["RECORDS_COPY_TO"])
    dest.mkdir(parents=True, exist_ok=True)
    for src in (Path(PARQUET), index_path(PARQUET), browse.terms_path(PARQUET),
                Path(PARQUET).with_name("crosswalk.csv")):
        if src.exists():
            shutil.copyfile(src, dest / src.name)
    PARQUET = str(dest / Path(PARQUET).name)
    print(f"records and indexes copied to {dest} in {time.time() - t:.0f} s", flush=True)
# renumbered streets' old numbers (eras.py), from addresses/export_crosswalk.py; {} without the file
CROSSWALK = eras.load(Path(PARQUET).with_name("crosswalk.csv"))
NEAR_SHOWN = 300
# each grade (fa.GRADES) as the page names it, and what it means
NAMES = {"exact": "At this address", "street": "Street name misread",
         "number": "House number misread", "wrapped": "Split over two lines",
         "near": "Maybe: one digit off"}
ABOUT = {
    "exact": "The number and street as you typed them.",
    "street": "The right number, with the street name misread in the scanned text "
              "(Frankiin for Franklin) or split in two.",
    "number": "The right street, with the number misread as look-alike characters (I46 or hl46 "
              "for 146).",
    "wrapped": "The number at the end of one printed line, the street at the start of the next.",
    "near": "One digit off (154 or 165 for 155). Most are real neighbours. Those marked “same "
            "person here other years” or “same surname here other years” are the likeliest "
            "misreadings.",
}
# a flag (fa.flag_of) as the page shows it; the CSV keeps the flag itself
FLAGS = {"SAME NAME": "same person here other years", "SURNAME": "same surname here other years"}
SHOWN_PLACE = {"Elsewhere": "Outside NYC"}      # search.PLACES as the page names them
CSS = """
#result h2, #today h2 { font-size: 1.3rem; margin: 20px 0 4px; }
#result h3, #today h3 { font-size: 1.1rem; margin: 16px 0 4px; }
#result h4 { font-size: 1rem; margin: 12px 0 4px; }
/* Gradio's own focus styles are invisible on the primary button and checked boxes (WCAG 2.4.7) */
:focus-visible { outline: 3px solid #1d4ed8 !important; outline-offset: 2px; }
.dark :focus-visible { outline-color: #93c5fd !important; }
/* THEME's accent is one colour for both modes; the selected tab's text needs a lighter one in dark */
.dark button[role="tab"].selected { color: #fb923c !important; }
.note { border-left: 4px solid #c2410c; background: var(--background-fill-secondary);
        padding: 8px 12px; margin: 8px 0 12px; }
.hits { width: 100%; border-collapse: collapse; font-size: 14px; }
.hits td { border-top: 1px solid var(--border-color-primary); padding: 6px 8px; vertical-align: top; }
.hits td.y { white-space: nowrap; width: 1%; }
.hits img { height: 32px; width: auto; max-width: 100%; object-fit: contain;
            object-position: left; display: block; background: #fff; }
.hits .name { font-weight: 600; margin-bottom: 3px; }
.hits .raw { font-family: var(--font-mono); font-size: 13px; margin-top: 2px; }
.hits .meta { color: var(--body-text-color-subdued); font-size: 12px; }
.flag { font-size: 11px; font-weight: 600; padding: 1px 6px; border-radius: 8px;
        border: 1px solid var(--border-color-primary); white-space: nowrap; }
.flag.look { border-color: #b45309; color: #b45309; }
.dark .flag.look { border-color: #fbbf24; color: #fbbf24; }
/* an old group's grade (eras.GRADES); darker in light mode for 4.5:1 at 11px */
.flag.likely { border-color: #15803d; color: #15803d; }
.flag.rough { border-color: #b45309; color: #b45309; }
.dark .flag.likely { border-color: #4ade80; color: #4ade80; }
.dark .flag.rough { border-color: #fbbf24; color: #fbbf24; }
.terms { color: var(--body-text-color-subdued); font-size: 13px; }
details.aside { margin: 4px 0 12px 16px; color: var(--body-text-color-subdued); }
.where { display: flex; flex-wrap: wrap; gap: 16px; }
.where > div { flex: 1 1 320px; min-width: 0; }
.where iframe { width: 100%; height: 260px; border: 1px solid var(--border-color-primary); }
.hits mark { background: #fde68a; color: #111; padding: 0 1px; }
.here { border: 1px solid var(--border-color-primary); border-radius: 8px; padding: 6px 12px;
        background: var(--background-fill-secondary); }
.here p { margin: 4px 0; }
"""
# "Search where I'm standing": the phone's location, as JSON for where_am_i, or why there is none.
# A page inside another (the Space's page on huggingface.co holds the app in an iframe) may only
# ask where the outer page allows it, so `framed` and the app's own address go along, for a link
# to open it on its own.
GEO_JS = """
() => new Promise(resolve => {
  const done = o => resolve(JSON.stringify(Object.assign(o, {
    framed: window.top !== window.self, href: location.href, t: Date.now()})));
  if (!window.isSecureContext) return done({error: 'insecure'});
  if (!navigator.geolocation) return done({error: 'unsupported'});
  navigator.geolocation.getCurrentPosition(
    p => done({lat: p.coords.latitude, lon: p.coords.longitude, acc: p.coords.accuracy}),
    e => done({error: ['', 'denied', 'unavailable', 'timeout'][e.code] || 'unavailable',
               message: e.message}),
    {enableHighAccuracy: true, timeout: 20000, maximumAge: 30000});
})
"""
LOT_M = 8              # about a city lot's frontage (25 ft): a fix wider than this may be next door
BUILT = {"PLUTO": "Year built from NYC property records; often an estimate for old buildings.",
         "footprints": "Year built from the city's building footprints; often an estimate for "
                       "old buildings."}
BEFORE = ("Listings from before then were about an earlier building here, or somewhere else if "
          "the street was renumbered.")


def year_built(b: dict) -> tuple:
    """(year, source): PLUTO's year for the lot, else the footprint's (a condominium, filed in
    PLUTO under another lot); (0, "") with neither."""
    if (b["pluto"] or {}).get("year"):
        return b["pluto"]["year"], "PLUTO"
    return (b["footprint_year"], "footprints") if b.get("footprint_year") else (0, "")


def how_far(b: dict) -> str:
    """'at it', '8 m from its wall', or '27 m from its address' (no footprint)."""
    if b.get("walls"):
        return "at it" if b["metres"] < 1 else f'{b["metres"]} m from its wall'
    return f'{b["metres"]} m from its address'
# Where the address is today, below each map: the reason the map comes with no claim about the
# line's own building
TODAY = ("Streets have been renumbered and renamed since these directories were printed, so an "
         "old listing may be for a different building or block.")

# Line images ask IA's image server for nothing until they are on screen. An image carries its
# URL in data-src; this sets src once the image is within 200px of the viewport, at most
# IMG_AT_ONCE at a time. An image in a closed <details> is not rendered, so it never intersects
# and is never fetched until the section is opened. A request IA leaves hanging (it can take
# ~60 s to fail) frees its slot after 15 s. gr.HTML's output runs no scripts, so this goes in the
# page head and watches for result rows as they arrive.
IMG_AT_ONCE = 4
LAZY_JS = """
<script>
(() => {
  const MAX = %d; let busy = 0; const queue = [];
  const pump = () => {
    while (busy < MAX && queue.length) {
      const img = queue.shift();
      if (!img.isConnected || img.getAttribute('src')) continue;
      busy++;
      let freed = false;
      const free = () => { if (!freed) { freed = true; busy--; pump(); } };
      img.addEventListener('load', free, {once: true});
      img.onerror = () => {         // one fallback size, in the same slot
        if (img.dataset.fallback && img.getAttribute('src') !== img.dataset.fallback) {
          img.src = img.dataset.fallback;
        } else { img.onerror = null; free(); }
      };
      setTimeout(free, 15000);
      img.src = img.dataset.src;
    }
  };
  const io = new IntersectionObserver(entries => {
    for (const e of entries) if (e.isIntersecting) { io.unobserve(e.target); queue.push(e.target); }
    pump();
  }, {rootMargin: '200px 0px'});
  const watch = root => {
    if (root.nodeType !== 1) return;
    const imgs = root.matches('img[data-src]') ? [root] : root.querySelectorAll('img[data-src]');
    for (const img of imgs) if (!img.dataset.watched) { img.dataset.watched = '1'; io.observe(img); }
  };
  new MutationObserver(ms => { for (const m of ms) m.addedNodes.forEach(watch); })
    .observe(document.documentElement, {childList: true, subtree: true});
})();
</script>
""" % IMG_AT_ONCE

# The Browse tab's line images, as browse.db's Datasette draws them (browse/plugins/
# records_cells.py): none is fetched until asked for, a row's with its `show` (which then reads
# `hide`), or every row's with the "Show all line images" button above the results, which stays
# on for the next pages until it is pressed again. `open` is the line at full size; `page` shows
# the line's whole page in an overlay with the line's box drawn on it, walking IA's sizes as
# records_cells' viewer does (IA fails a given size at random). A shown image is an
# <img data-src>, so LAZY_JS fetches it, within its limit.
CROP_JS = """
<style>
/* !important: Gradio's own button styles would make these large grey buttons */
.crop-links button { font: inherit !important; color: var(--link-text-color, #2563eb) !important;
                     background: none !important; border: 0 !important; padding: 0 !important;
                     margin: 0 !important; min-width: 0 !important; height: auto !important;
                     box-shadow: none !important; cursor: pointer; text-decoration: underline; }
button.crop-all { font-size: 13px !important; font-weight: 400 !important; padding: 2px 10px !important;
                  margin-left: 12px !important; min-width: 0 !important; height: auto !important;
                  border: 1px solid var(--border-color-primary) !important; border-radius: 6px !important;
                  background: var(--background-fill-secondary) !important; box-shadow: none !important;
                  color: var(--body-text-color) !important; cursor: pointer; }
/* a <dialog> opened with showModal(): focus, a focus trap and Escape come with it */
.pageview { position: fixed; inset: 0; z-index: 1000; background: rgba(0, 0, 0, .55);
            display: flex; justify-content: center; padding: 24px; margin: 0; border: 0;
            width: 100%; height: 100%; max-width: none; max-height: none; box-sizing: border-box; }
.pageview::backdrop { background: transparent; }
.pv-panel { background: var(--background-fill-primary, #fff); color: var(--body-text-color, #222);
            border-radius: 8px; display: flex; flex-direction: column; width: 1100px;
            max-width: 100%; overflow: hidden; }
.pv-head { padding: 10px 14px; border-bottom: 1px solid var(--border-color-primary, #ddd); }
.pv-head .pv-line { font-family: var(--font-mono, monospace); margin-top: 4px; }
.pv-head .pv-status { color: #b45309; font-size: 13px; }
.pv-close { float: right; cursor: pointer; font-size: 13px; padding: 2px 10px; }
.pv-scroll { overflow: auto; flex: 1; padding: 12px; background: #888; }
.pv-page { position: relative; display: inline-block; }
.pv-page img { display: block; max-width: none !important; height: auto; }
.pv-mark { position: absolute; display: none; border: 2px solid #d4002a; box-sizing: border-box;
           background: rgba(255, 220, 0, .25); pointer-events: none; }
.pv-direct { padding: 6px 14px; font-size: 13px; color: var(--body-text-color-subdued, #666); }
</style>
<script>
(() => {
  let all = false;
  const label = b => { b.textContent = all ? 'Hide line images' : 'Show all line images'; };
  const show = row => {
    const slot = row.querySelector('.crop-slot');
    if (!slot || slot.querySelector('img')) return;
    const a = document.createElement('a'), img = document.createElement('img');
    a.href = row.dataset.big; a.target = '_blank'; a.rel = 'noopener';
    img.alt = 'line image'; img.dataset.src = row.dataset.thumb; img.dataset.fallback = row.dataset.big;
    a.appendChild(img); slot.replaceChildren(a);
    row.querySelector('.crop-show').textContent = 'hide';
  };
  const hide = row => {
    row.querySelector('.crop-slot').replaceChildren();
    row.querySelector('.crop-show').textContent = 'show';
  };
  // new results: every row shown if "show all" is on, and the button saying which it is
  new MutationObserver(ms => {
    for (const m of ms) for (const n of m.addedNodes) {
      if (n.nodeType !== 1) continue;
      if (all) n.querySelectorAll('tr.line-crop').forEach(show);
      n.querySelectorAll('button.crop-all').forEach(label);
      if (n.matches('button.crop-all')) label(n);
    }
  }).observe(document.documentElement, {childList: true, subtree: true});

  const PCTS = [40, 45, 35, 50, 30], TRY_MS = 10000;
  let ov = null, timer = null;
  const close = () => { if (ov) ov.close(); };
  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  };
  const page = (row, opener) => {
    close();
    const P = JSON.parse(row.dataset.page);
    const title = P.label || P.rid;
    ov = el('dialog', 'pageview');
    ov.setAttribute('aria-label', 'The page, from ' + title);
    const panel = el('div', 'pv-panel'), head = el('div', 'pv-head');
    const shut = el('button', 'pv-close', 'Close ✕'); shut.type = 'button'; shut.onclick = close;
    const status = el('div', 'pv-status'); status.setAttribute('role', 'status');
    head.append(shut, el('div', '', title), el('div', 'pv-line', P.raw), status);
    const scroll = el('div', 'pv-scroll'), pg = el('div', 'pv-page');
    const img = el('img'), mark = el('div', 'pv-mark');
    img.alt = 'The page from ' + title + ', this line outlined'; pg.append(img, mark); scroll.append(pg);
    const direct = el('div', 'pv-direct', 'Page not loading? Open the image directly: ');
    const turned = P.rot === '90' || P.rot === '270';
    [['1400 px', turned ? ',1400' : '1400,'], ['1200 px', turned ? ',1200' : '1200,'],
     ['full size', 'max']].forEach(([t, s], i) => {
      const a = el('a', '', t); a.href = P.base + '/full/' + s + '/' + P.rot + '/default.jpg';
      a.target = '_blank'; a.rel = 'noopener';
      if (i) direct.append(' · ');
      direct.append(a);
    });
    panel.append(head, scroll, direct); ov.append(panel);
    ov.addEventListener('click', e => { if (e.target === ov) close(); });
    // closed by its button, Escape or a click outside the panel: gone, and focus back where it was
    const back = opener || document.activeElement, d = ov;    // 'close' fires later: this dialog
    d.addEventListener('close', () => {
      d.remove();
      if (ov === d) { clearTimeout(timer); ov = null; }
      if (back && back.isConnected) back.focus();
    });
    document.body.append(ov);
    ov.showModal();
    let k = 0;
    const place = pct => {
      if (P.rot !== '0' || !P.box) return;      // a turned page: no box (its frame differs)
      const s = pct / 100, b = P.box;
      mark.style.left = b[0] * s - 4 + 'px'; mark.style.top = b[1] * s - 4 + 'px';
      mark.style.width = b[2] * s + 8 + 'px'; mark.style.height = b[3] * s + 8 + 'px';
      mark.style.display = 'block';
      mark.scrollIntoView({block: 'center', inline: 'center'});
    };
    const next = () => {
      clearTimeout(timer);
      if (k >= PCTS.length) {
        status.textContent = "The page didn't load at any size. Try the links below.";
        return;
      }
      const pct = PCTS[k++];
      status.textContent = 'loading the page at ' + pct + '%' + (k > 1 ? ' (the last size failed)' : '') + '…';
      img.onload = () => { clearTimeout(timer); status.textContent = ''; place(pct); };
      img.onerror = next;
      timer = setTimeout(next, TRY_MS);
      img.src = P.base + '/full/pct:' + pct + '/' + P.rot + '/default.jpg';
    };
    next();
  };

  document.addEventListener('click', e => {
    const b = e.target.closest && e.target.closest('.crop-show, .crop-page, .crop-all');
    if (!b) return;
    if (b.matches('.crop-all')) {
      all = !all;
      document.querySelectorAll('tr.line-crop').forEach(all ? show : hide);
      document.querySelectorAll('button.crop-all').forEach(label);
      return;
    }
    // the finder's rows carry data-page too, without the show/hide slot
    if (b.matches('.crop-page')) return page(b.closest('[data-page]'), b);
    const row = b.closest('tr.line-crop');
    if (row.querySelector('.crop-slot img')) hide(row);
    else show(row);
  });
})();
</script>
"""
# A too-wide bracket's link (group_html) types its range into the address box, as a typed address
# that eras.py reads, and presses Search.
ERA_JS = """
<script>
document.addEventListener('click', e => {
  const a = e.target.closest && e.target.closest('a.era-run');
  if (!a) return;
  e.preventDefault();
  const box = document.querySelector('#address textarea, #address input');
  box.value = a.dataset.address;
  box.dispatchEvent(new Event('input', {bubbles: true}));
  document.querySelector('#go').click();
});
</script>
"""
# GoatCounter (goatcounter.com: no cookies, nothing personal) when GOATCOUNTER_CODE names a site
# (the "code" in https://code.goatcounter.com; unset, nothing loads): the page view, and an event
# per search by its kind, never what was typed. allow_frame: the Space's page holds the app in an
# iframe, which count.js skips by default; it never counts localhost.
GOAT = os.environ.get("GOATCOUNTER_CODE", "")
GOAT_JS = """
<script data-goatcounter="https://%s.goatcounter.com/count" data-goatcounter-settings='{"allow_frame": true}'
        async src="//gc.zgo.at/count.js"></script>
<script>
(() => {
  const count = path => { try { window.goatcounter.count({path, title: path, event: true}); } catch (e) {} };
  const hit = (e, sel) => e.target.closest && e.target.closest(sel);
  document.addEventListener('click', e => {
    const b = hit(e, '#go, #locate, #b-go');
    if (b) count({go: 'search', locate: 'search-here', 'b-go': 'browse-search'}[b.id]);
  });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Enter' || e.shiftKey) return;
    if (hit(e, '#address')) count('search');
    else if (hit(e, '#b-query')) count('browse-search');
  });
})();
</script>
""" % GOAT if re.fullmatch(r"[a-z0-9-]+", GOAT) else ""
# The status line's block (the answer's first sentence) as a live region, so a screen reader
# reads each search's answer: gr.HTML takes no ARIA attributes, and the block must be one before
# its text changes.
STATUS_JS = """
<script>
new MutationObserver(() => {
  const s = document.getElementById('status');
  if (s && !s.hasAttribute('role')) s.setAttribute('role', 'status');
}).observe(document.documentElement, {childList: true, subtree: true});
</script>
"""
HEAD = LAZY_JS + CROP_JS + ERA_JS + STATUS_JS + GOAT_JS
# Gradio's default with AA contrast in light mode (WCAG 1.4.3): its grey helper text is about
# 2:1 and white on its orange 2.8:1. Dark mode passes as it is, but for the button.
THEME = gr.themes.Default().set(
    body_text_color_subdued="*neutral_600", input_placeholder_color="*neutral_500",
    color_accent="*primary_700",
    button_primary_background_fill="*primary_700", button_primary_background_fill_hover="*primary_800",
    button_primary_background_fill_dark="*primary_700",
    button_primary_background_fill_hover_dark="*primary_800")
LAUNCH = dict(css=CSS, head=HEAD, theme=THEME, footer_links=["gradio", "settings"])

records = Records(PARQUET)
browser = browse.Browser(records, PARQUET)

try:
    import spaces       # on Hugging Face ZeroGPU, the one Gradio hardware a free account may use
except ImportError:
    spaces = None
if spaces:
    @spaces.GPU
    def _never_called():
        """ZeroGPU stops a Space with no GPU function ("No @spaces.GPU function detected during
        startup"); the search uses none, so this one is never called."""


def resize(url: str, upright: str, turned: str) -> str:
    """The crop at another IIIF size. browse/plugins/records_cells.py's rule: `full` (what
    `crop` holds) hangs on some lines for ~60 s while `,64` comes back in ~1 s, and the reverse on
    others, so ask `,64` (also the smallest download) and fall back to `max`. IIIF scales before
    it rotates, so a turned line is sized on its width."""
    parts = url.split("/")
    if len(parts) < 5 or parts[-1] != "default.jpg":
        return url
    parts[-3] = turned if parts[-2] in ("90", "270") else upright
    return "/".join(parts)


def links(crop: str) -> str:
    """`context` (the lines around) and `page`, CROP_JS's overlay of the page with the line boxed
    (the row carries page_view's data-page)."""
    m = re.match(r"(https://iiif\.archive\.org/iiif/[^/]+)/(\d+),(\d+),(\d+),(\d+)/", crop or "")
    if not m:
        return ""
    base, x, y, w, h = m.group(1), *map(int, m.groups()[1:])
    context = f"{base}/{x},{max(0, y - 3 * h)},{w},{7 * h}/full/0/default.jpg"
    return (f'<a href="{context}" target="_blank">nearby lines</a> · <span class="crop-links"><button '
            f'type="button" class="crop-page" title="the whole page, this line outlined">see on '
            f'page</button></span>')


# A line no OCR layer placed (line_source model-only) has a stand-in box, so its crop shows some
# other line: no line image, and the page without a box (PIPELINE #44: 88,835 usable lines)
STANDIN_NOTE = '<span title="The OCR placed no box for this line">no line image</span> · '
PAGE_ONLY = ('<span class="crop-links"><button type="button" class="crop-page" '
             'title="the whole page">page</button></span>')


def page_view(h: dict) -> str:
    """CROP_JS's data-page for a line with an IA crop: the page's IIIF base, its rotation and the
    line's box (none for a stand-in box); "" without one."""
    if not (h.get("crop") or "").startswith("https://iiif.archive.org/iiif/"):
        return ""
    parts = h["crop"].split("/")
    try:
        box = None if h.get("standin_box") else [int(v) for v in parts[-4].split(",")]
    except ValueError:
        box = None
    return json.dumps({"base": "/".join(parts[:-4]), "rot": parts[-2], "box": box,
                       "rid": h["record_id"], "label": directory(h) if h.get("label") else "",
                       "raw": h["raw_line"] or ""})


def directory(h: dict) -> str:
    """The directory's label. Trow's general directories from 1903 on are the only ones whose
    label names no borough; they cover Manhattan and the Bronx."""
    label = h.get("label") or h.get("volume") or ""
    return label if "(" in label or h.get("city") != "New York" else f"{label} (Manhattan and Bronx)"


def plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def table(rows: list, show_grade: bool = False) -> str:
    """Listings as rows; a layout table, so a screen reader doesn't read it as data."""
    return f'<table class="hits" role="presentation">{"".join(row_html(h, show_grade) for h in rows)}</table>'


def row_html(h: dict, show_grade: bool = False) -> str:
    e = html.escape
    flag = h.get("flag") or ""
    badge = (f' <span class="flag{" look" if flag in FLAGS else ""}">{e(FLAGS.get(flag, flag))}</span>'
             if flag and not flag.startswith("OTHER STREET") else "")
    if flag.startswith("OTHER STREET"):
        badge = f' <span class="flag">{e(flag[len("OTHER STREET "):].strip("()"))}</span>'
    if h.get("place"):     # how it was decided: the line's marker, or the directory's own place
        why = (f"marked {h['marker']}" if h["marker"] else
               "no marker, and only the Bronx has this street today (NYC's street centerline)"
               if h.get("place_by") == "street" else "no marker: the directory's own place")
        label = SHOWN_PLACE.get(h["place"], h["place"]) + (f" · {h['marker']}" if h["marker"] else "")
        badge = f' <span class="flag" title="{e(why)}">{e(label)}</span>' + badge
    grade = (f'<span class="flag">{e(NAMES[h["grade"]].lower())}</span> '
             if show_grade and h.get("grade") in NAMES else "")
    img = ""
    if h.get("crop") and not h.get("standin_box"):  # LAZY_JS sets src once on screen, fallback on error
        img = (f'<img data-src="{e(resize(h["crop"], ",64", "64,"))}" '
               f'data-fallback="{e(resize(h["crop"], "max", "max"))}" '
               f'alt="Scan of this line, {h["year"] or ""}">')
    name = h.get("name_resolved") or "(no name read)"
    occ = f' <span class="meta">{e(h["occupation_role"])}</span>' if h.get("occupation_role") else ""
    view = page_view(h)
    row = f'<tr data-page="{e(view)}">' if view else "<tr>"
    # the record id is in the CSV; a line with a stand-in box has no line image (STANDIN_NOTE)
    where = ("no line image · " + PAGE_ONLY.replace(">page<", ">see on page<")
             if h.get("standin_box") and view else links(h.get("crop")))
    return (f'{row}<td class="y">{h["year"] or ""}</td><td><div class="name">{e(name)}{occ}</div>{img}'
            f'<div class="raw">{e(h["raw_line"] or "")}</div>'
            f'<div class="meta">{grade}{e(directory(h))} · {where}{badge}</div></td></tr>')


def lines_html(shown_hits: list, level: int = 2, empty: str = "") -> list:
    """The lines of one search, by grade (split by borough where there are several), then the
    other streets' (the whole page of an ordinary search, a group of a renumbered street's, whose
    headings are a `level` lower). `empty`: what to say when nothing gives the address."""
    e = html.escape
    h1, h2 = f"h{level}", f"h{level + 1}"
    other = [h for h in shown_hits if h["flag"].startswith("OTHER STREET")]
    hits = [h for h in shown_hits if not h["flag"].startswith("OTHER STREET")]
    out = [f"<p>{e(empty)}</p>"] if empty and not hits else []
    for g in fa.GRADES:
        rows = [h for h in hits if h["grade"] == g]
        if not rows:
            continue
        out.append(f'<{h1}>{NAMES[g]} ({len(rows):,})</{h1}><p class="terms">{e(ABOUT[g])}</p>')
        if g == "near":
            rows.sort(key=lambda h: h["flag"] not in FLAGS)
            more = f" (the first {NEAR_SHOWN}, marked ones first)" if len(rows) > NEAR_SHOWN else ""
            out.append(f'<details><summary>Show them{more}</summary>{table(rows[:NEAR_SHOWN])}</details>')
            continue
        boroughs = [p for p in PLACES if any(h["place"] == p for h in rows)]
        if len(boroughs) < 2:
            out.append(table(rows))
            continue
        for p in boroughs:      # "155 Franklin": Franklin st in Manhattan, Franklin av in Brooklyn
            mine = [h for h in rows if h["place"] == p]
            out.append(f'<{h2}>{SHOWN_PLACE.get(p, p)} ({len(mine):,})</{h2}>{table(mine)}')
    if other:
        other.sort(key=lambda h: (fa.GRADES.index(h["grade"]), h["year"] or 0))
        out.append(f'<{h1}>Similar streets, probably not this address ({len(other):,})</{h1}>'
                   '<p class="terms">The same number on a street with a similar name: E 110th '
                   'for W 110th, Park av for Park pl, Frost for Front. Usually a different place, '
                   'but sometimes a misreading (Malden for Maiden).</p>'
                   f'<details{" open" if not hits else ""}><summary>Show them</summary>'
                   f'{table(other[:NEAR_SHOWN], True)}</details>')
    return out


def group_html(g: dict, places: list) -> str:
    """A group of a renumbered street (eras.py): its heading, what it rests on, and its lines, or
    for a bracket too wide to search the note and the link that runs the range."""
    e = html.escape
    label = eras.GRADES.get(g["grade"])
    chip = f' <span class="flag {"likely" if g["grade"] == "A" else "rough"}">{label}</span>' \
        if label else ""
    out = [f'<h2>{e(g["title"])}{chip}</h2>']
    if g["rests"]:
        out.append(f'<p class="terms">{e(g["rests"])}</p>')
    if g.get("link"):
        lo, hi = g["span"]
        out.append(f'<p class="terms">The old number was somewhere from {lo} to {hi}. '
                   f'<a href="#" class="era-run" data-address="{e(g["link"])}">Search all '
                   f'{(hi - lo) // 2 + 1} numbers on this side of the street</a> (takes a few '
                   f'seconds).</p>')
    else:
        out += lines_html([h for h in g["hits"] if h["place"] in places], 3,
                          "No listings under this number.")
    return "".join(out)


def summary(res: dict, places: list, mapped: bool) -> str:
    """The answer first, for the status line a screen reader reads out: how many listings give
    the address, over which years, and what else is below. `mapped`: a map follows the lines."""
    shown = [h for h in res["hits"] if h["place"] in places]
    other = sum(h["flag"].startswith("OTHER STREET") for h in shown)     # any grade, near too
    shown = [h for h in shown if not h["flag"].startswith("OTHER STREET")]
    main = [h for h in shown if h["grade"] != "near"]
    near = len(shown) - len(main)
    hidden = collections.Counter(h["place"] for h in res["hits"] if h["place"] not in places)
    years = sorted(h["year"] for h in main if h.get("year"))
    span = (f", {years[0]}–{years[-1]}" if years[0] != years[-1] else f", {years[0]}") if years else ""
    out = (f"<b>{plural(len(main), 'listing')} for {html.escape(res['address'])}</b>{span}."
           if main else f"<b>No listings for {html.escape(res['address'])}.</b>")
    below = [x for x in (near and f"{plural(near, 'possible misreading')} (one digit off)",
                         other and f"{other:,} on similar streets") if x]
    if below:
        out += f" {'Below them' if main else 'Below'}: {' and '.join(below)}."
    if not shown:
        out += (' Check the number, or try the street without “st” or “av”. Looser street '
                'matching, under Search options, finds more misspellings.')
    if hidden:
        out += (" Not shown: " + ", ".join(f"{n:,} in {SHOWN_PLACE.get(p, p)}" for p, n in hidden.items())
                + " (see Boroughs under Search options).")
    if mapped and shown:
        out += ' <a href="#today">Where it is today ↓</a>'
    return f"<p>{out}</p>"


def how_searched(res: dict) -> str:
    """The spellings and number forms the search tried, folded away below the lines."""
    e = html.escape
    return ('<details><summary>How we searched</summary><p class="terms">'
            f'Searched in {res["seconds"]:.1f} s, over the {res["candidates"]:,} lines that hold '
            'one of these street spellings (with how many lines hold each): '
            + e(", ".join(f"{t} ({n:,})" for t, n in res["streets"][:30]))
            + (" …" if len(res["streets"]) > 30 else "")
            + ("<br>Left out, common enough to be another street: "
               + e(", ".join(f"{t} ({n:,})" for t, n in res["dropped"])) if res["dropped"] else "")
            + "<br>House number forms tried: "
            + e(", ".join(f"{t} ({n:,})" for t, n in res["numbers"]) or "none") + "</p></details>")


def render(res: dict, places: list, narrow: bool = True) -> str:
    e = html.escape
    shown_hits = [h for h in res["hits"] if h["place"] in places]
    hits = [h for h in shown_hits if not h["flag"].startswith("OTHER STREET")]
    out = [f'<p class="note">{e(res["note"])}</p>'] if res.get("note") else []
    if "groups" in res:
        out += [group_html(g, places) for g in res["groups"]]
    else:
        out += lines_html(shown_hits)
    names = {" ".join(fa.name_of(h)) for h in hits}      # residents found in the places shown
    people = {n: rows for n, rows in res["people"].items() if n in names}
    if people:
        out.append("<h2>The same people in other years</h2><p class='terms'>Each person found at "
                   "this address, in every directory that lists them. A different address or a "
                   "gap may be a scanning error."
                   + (f" Listings in another borough, or more than {TRACE_YEARS} years from this "
                      f"address, are probably someone else with the same name; they are folded "
                      f"away under each person." if narrow else "")
                   + "</p>")
        for name, rows in people.items():
            kept = [p for p in rows if not (narrow and p["left_out"])]
            out_rows = [p for p in rows if narrow and p["left_out"]]
            out.append(f'<h3>{e(name.title())}: {plural(len(kept), "listing")}'
                       + (f" ({len(out_rows)} probably someone else)" if out_rows else "") + '</h3>'
                       + table(kept, True))
            if out_rows:
                out.append(f'<details class="aside"><summary>{plural(len(out_rows), "listing")} '
                           f'probably for someone else with the same name</summary>'
                           + table([dict(p, flag=f"probably someone else ({p['left_out']})")
                                    for p in out_rows], True) + '</details>')
    out.append(how_searched(res))
    return "".join(out)


def osm_search(text: str) -> str:
    return "https://www.openstreetmap.org/search?query=" + urllib.parse.quote(text)


def where_html(res: dict | None, places: list) -> str:
    """A map of the address today for each borough it is found in, or why there is none."""
    if not res:
        return ""
    e = html.escape
    out = []
    for w in where.locate(res, res.get("places") or places or []):
        named = w["label"].split(",")[0].title() if "lat" in w else w["query"]   # GeoSearch's own
        head = f'<h3>{e(named)}, {e(w["place"])}</h3>'
        if "error" in w:
            out.append(f'<div>{head}<p class="terms">NYC GeoSearch did not answer. '
                       f'<a href="{osm_search(w["query"] + ", " + w["place"])}" target="_blank">'
                       f'Search OpenStreetMap ↗</a></p></div>')
        elif "lat" in w:
            lat, lon = w["lat"], w["lon"]
            bbox = ",".join(f"{v:.6f}"
                            for v in (lon - 0.004, lat - 0.003, lon + 0.004, lat + 0.003))
            embed = (f"https://www.openstreetmap.org/export/embed.html?bbox={bbox}"
                     f"&layer=mapnik&marker={lat},{lon}")
            big = f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=18/{lat}/{lon}"
            sv = w.get("street_view")
            sv = (f' · <a href="{e(sv["url"])}" target="_blank">Street View'
                  f'{" (" + e(sv["date"]) + ")" if sv["date"] else ""} ↗</a>' if sv else "")
            out.append(f'<div>{head}<iframe src="{e(embed)}" loading="lazy" '
                       f'title="{e(w["label"])} on OpenStreetMap"></iframe>'
                       f'<p class="terms"><a href="{e(big)}" target="_blank">Larger map ↗</a>{sv}</p></div>')
        elif w["streets"]:
            out.append(f'<div>{head}<p class="terms">{e(w["place"])} has more than one street by '
                       f'that name today, and the lines found don\'t say which: '
                       + ", ".join(f'<a href="{osm_search(s)}" target="_blank">'
                                   f'{e(s.split(",")[0].title())}</a>' for s in w["streets"])
                       + '.</p></div>')
        elif w["street_today"]:
            number, street = w["query"].split(" ", 1)
            near = w.get("nearest")
            close = (f'The nearest number on its side is <a href="https://www.openstreetmap.org/?mlat='
                     f'{near["lat"]}&mlon={near["lon"]}#map=18/{near["lat"]}/{near["lon"]}" '
                     f'target="_blank">{e(near["label"].split(",")[0].title())} ↗</a>. '
                     if near else "")
            out.append(f'<div>{head}<p class="terms">{e(street)} is in {e(w["place"])} today, but '
                       f'has no number {e(number)}: the lot may have been joined to a '
                       f'neighbour\'s. {close}<a href="{osm_search(w["query"] + ", " + w["place"])}" '
                       f'target="_blank">Search OpenStreetMap ↗</a></p></div>')
        else:
            out.append(f'<div>{head}<p class="terms">No such address in {e(w["place"])} today: the '
                       f'street may have been renamed or renumbered, or be gone. '
                       f'<a href="{osm_search(w["query"] + ", " + w["place"])}" target="_blank">'
                       f'Search OpenStreetMap ↗</a></p></div>')
    return (f'<h2>Where it is today</h2><p class="terms">{e(TODAY)}</p>'
            f'<div class="where">{"".join(out)}</div>') if out else ""


MATCH_COLUMNS = ["grade", "flag", "place", "place_marker", "year", "directory", "volume",
                 "record_id", "name_resolved", "occupation_role", "matched", "raw_line",
                 "address_resolved", "home_address_resolved", "line_image", "page_image"]
# a search of a renumbered street (eras.py): the address a line was found as, and the mapping's grade
ERA_COLUMNS = ["searched_as", "era", "crosswalk_grade"]
TRACE_COLUMNS = ["traced_name", "year", "directory", "volume", "record_id", "gives_address",
                 "left_out", "place", "place_marker", "name_resolved", "occupation_role",
                 "raw_line", "address_resolved", "home_address_resolved", "line_image",
                 "page_image"]


def page_image(crop: str) -> str:
    m = re.match(r"(https://iiif\.archive\.org/iiif/[^/]+)/", crop or "")
    return f"{m.group(1)}/full/1200,/0/default.jpg" if m else ""


def line_image(h: dict) -> str | None:
    """The line's crop for a CSV, none where its box is a stand-in (STANDIN_NOTE)."""
    return None if h.get("standin_box") else h.get("crop")


def write_csv(address: str, kind: str, columns: list, rows: list) -> str:
    """A CSV of `rows` in a fresh temporary folder (Gradio serves it from there), named after
    the search: 155-franklin_matches.csv."""
    slug = re.sub(r"[^a-z0-9]+", "-", address.lower()).strip("-")
    path = Path(tempfile.mkdtemp(prefix="address-")) / f"{slug}_{kind}.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return str(path)


def exports(res: dict, places: list) -> tuple:
    """The matches shown (the place filter applied) and the resident trace, as CSV paths."""
    shown = [h for h in res["hits"] if h["place"] in places]
    matches = [dict(h, place_marker=h["marker"], directory=h.get("label"), matched=h["how"],
                    line_image=line_image(h), page_image=page_image(h.get("crop")),
                    crosswalk_grade=eras.GRADES.get(h.get("crosswalk_grade"), ""))   # the page's label
               for h in shown]
    names = {" ".join(fa.name_of(h)) for h in shown if h["grade"] != "near"}
    # every traced line, the set-aside ones too: `left_out` says why, so a reader can filter
    trace = [dict(p, traced_name=name, directory=p.get("label"), gives_address=p["grade"] or "no",
                  place_marker=p["marker"], line_image=line_image(p),
                  page_image=page_image(p.get("crop")))
             for name, rows in res["people"].items() if name in names for p in rows]
    columns = MATCH_COLUMNS + (ERA_COLUMNS if "groups" in res else [])
    return (write_csv(res["address"], "matches", columns, matches) if matches else None,
            write_csv(res["address"], "residents", TRACE_COLUMNS, trace) if trace else None)


BAD_ADDRESS = "<p><b>Start with a house number, then the street: for example, 155 Franklin st.</b></p>"


def search(address: str, dist: int, people: bool, places: list, narrow: bool = True):
    """The status line, the results page, then the two downloads (each hidden when there is
    nothing in it), then the result for the map to be drawn from."""
    hide = gr.DownloadButton(visible=False)
    if not (address or "").strip():
        return "", "", hide, hide, None
    # a place typed after the street ("229 B'way N.Y.") narrows the places, not the street
    address, named = split_place(address.strip())
    said = ""
    if named:
        places = [p for p in (places or []) if p in named] or named
        said = (f'<p class="terms">Searched {html.escape(address)} in {" and ".join(places)}, the '
                f'place typed after it.</p>')
    try:
        # Brooklyn's old numbers only where Brooklyn is searched (eras.py: None where it has none)
        plan = eras.forms(CROSSWALK, address.strip()) if CROSSWALK and "Brooklyn" in (places or []) \
            else None
        res = records.find_eras(address.strip(), int(dist), people, plan)
    except SystemExit:                     # find_address.parse: no house number, or no street
        return BAD_ADDRESS, "", hide, hide, None
    matches, trace = exports(res, places or [])
    mapped = not (plan and plan.get("range"))      # a typed range has no address to put on a map
    return (summary(res, places or [], mapped), said + render(res, places or [], narrow),
            gr.DownloadButton(value=matches, visible=bool(matches)),
            gr.DownloadButton(value=trace, visible=bool(trace)),
            {"address": res["address"], "places": places, "hits": [
                {k: h.get(k) for k in ("place", "grade", "flag", "how", "year", *fa.FIELDS)}
                for h in res["hits"]]} if mapped else None)


def location_error(p: dict) -> str:
    """Why the page has no location, as the note's HTML. Inside another page that does not pass
    the permission on, Chromium says "disabled in this document by permissions policy" (a person
    saying no is "User denied Geolocation"); other browsers may not say, so a page in a frame
    offers the link whenever it was refused."""
    e = html.escape
    href = p.get("href") or ""
    link = (f'<a href="{e(href)}" target="_blank">open the finder on its own</a>'
            if re.match(r"https://|http://(127\.0\.0\.1|localhost)[:/]", href) else "")
    if p.get("error") == "denied" and "policy" in (p.get("message") or "").lower():
        return ("The page this finder sits in doesn't let it ask for your location"
                + (f": {link} and try there." if link else "."))
    why = {
        "insecure": "This page can ask for your location only over https.",
        "unsupported": "This browser can't share its location.",
        "unavailable": "Your phone couldn't tell where you are. Outdoors, or in a moment, it may.",
        "timeout": "Your phone took too long to find where you are. Try again; outdoors it is "
                   "quicker.",
    }.get(p.get("error"), "The browser didn't share your location. If you said no by mistake, "
                          "allow location for this site in the browser's settings and try again.")
    if p.get("error") == "denied" and p.get("framed") and link:
        why += f" If it never asked, the page this one sits in may not let it: {link} and try there."
    return why


def building_choices(near: dict) -> list:
    """The buildings, for the picker: ("10 m · 649 Classon av (+4 more) · built 1930", key)."""
    out = []
    for b in near["buildings"]:
        year = year_built(b)[0]
        more = len(b["addresses"]) - 1
        out.append((("here" if b.get("walls") and b["metres"] < 1 else f'{b["metres"]} m')
                    + f' · {b["first"]}' + (f' (+{more} more)' if more else "")
                    + (f' · built {year}' + ("?" if year in here.ESTIMATED else "")
                       if year else ""), b["key"]))
    return out


def building(near: dict | None, key: str | None) -> dict | None:
    return next((b for b in (near or {}).get("buildings", []) if b["key"] == key), None)


def addresses_radio(b: dict):
    """The building's addresses, when it has more than one (a corner, a large building)."""
    return gr.Radio(choices=b["addresses"], value=b["first"], visible=len(b["addresses"]) > 1)


def where_am_i(loc: str):
    """From the page's location (GEO_JS's JSON): the buildings near it, the two pickers, the
    note above the lines, and the address to search with its borough. With no building, the
    note says why and the address is emptied, so nothing is searched."""
    off = (gr.Radio(visible=False), gr.Radio(visible=False))
    try:
        p = json.loads(loc or "{}")
    except ValueError:
        p = {"error": "unavailable"}
    if "lat" not in p:
        return {"error": location_error(p)}, *off, "", gr.skip()
    try:
        near = here.nearby(float(p["lat"]), float(p["lon"]), records.street_lines)
    except (OSError, ValueError, KeyError):
        return {"error": "NYC GeoSearch, the city's address lookup, did not answer. Try again in "
                         "a moment, or type the address."}, *off, "", gr.skip()
    near["acc"] = p.get("acc")
    if not near["buildings"]:
        borough = near["borough"]
        why = ("NYC GeoSearch finds no New York City address near you." if not borough else
               f"NYC GeoSearch puts you in {html.escape(borough)}." if borough not in here.COVERED
               else "There is no numbered building near you to search (a park, or a block "
                    "without one).")
        return {"error": why + " These directories cover Manhattan and Brooklyn."}, *off, "", \
            gr.skip()
    b = near["buildings"][0]
    return (near, gr.Radio(choices=building_choices(near), value=b["key"], visible=True),
            addresses_radio(b), b["first"], [b["borough"]])


def fill_lots(near: dict | None, key: str | None):
    """PLUTO's part, when it was too slow for where_am_i (here.LOTS_WAIT): asked again beside the
    search, then the picker's years. Nothing to do otherwise."""
    if not near or not near.get("lots_pending"):
        return gr.skip(), gr.skip()
    here.with_lots(near)
    return near, gr.Radio(choices=building_choices(near), value=key)


def pick_building(key: str, near: dict):
    """Another building from the list: its addresses, and the first to search."""
    b = building(near, key)
    if not b:
        return gr.skip(), gr.skip(), gr.skip()
    return addresses_radio(b), b["first"], [b["borough"]]


def here_html(near: dict | None, key: str | None, found: dict | None) -> str:
    """The note above the lines, after a located search: the building, how far, when PLUTO says
    it went up, and how many of the lines found are from before that."""
    if not near:
        return ""
    if near.get("error"):
        return f'<div class="here"><p>{near["error"]}</p></div>'     # written above, escaped
    b = building(near, key)
    if not b:
        return ""
    e = html.escape
    acc, lot = near.get("acc"), b["pluto"]
    year, source = year_built(b)
    far = how_far(b)
    out = [f'<p><b>{e(b["first"])}, {e(b["borough"])}</b>: '
           + ("you're at it" if far == "at it" else f"about {far}")
           + (f" (your location is accurate to about {round(acc)} m)" if acc else "") + "</p>"]
    if acc and acc > LOT_M * 2:          # a lot is about LOT_M wide
        out.append('<p class="terms">Your location may be off by a few buildings. If this isn\'t '
                   'the one in front of you, pick it from the list.</p>')
    if near.get("lots_pending") and not year:
        facts = "Looking up when it was built…"
    elif not lot and not year:
        facts = "No year built on record for this lot."
    elif lot and not lot["floors"] and not year:
        facts = "City records list no building on this lot."
    else:
        lot = lot or {"floors": 0, "landmark": "", "district": ""}
        bits = [(f"Built {year}" + (", likely an estimate" if year in here.ESTIMATED else ""))
                if year else "Year built not known",
                f'{lot["floors"]} floor{"s" if lot["floors"] != 1 else ""}' if lot["floors"] else "",
                lot["landmark"].capitalize(), lot["district"]]
        facts = " · ".join(e(x) for x in bits if x) + "."
    out.append(f"<p>{facts}</p>")
    if year in here.ESTIMATED:                   # says little: no count, no "earlier building"
        lots, beside = here.ESTIMATED[year]
        out.append(f'<p class="terms">City records give {year} to {lots:,} lots in Manhattan and '
                   f'Brooklyn, against about {beside:,} for each year around it, so it often '
                   f'stands in for an unknown date'
                   + (' and means “1899 or earlier”' if year == 1899 else "")
                   + '. This building may be decades older.</p>')
        return f'<div class="here">{"".join(out)}</div>'
    if year and found and found["address"] in b["addresses"]:
        hits = [h for h in found["hits"] if h["place"] == b["borough"] and h["grade"] != "near"
                and not (h["flag"] or "").startswith("OTHER STREET")]
        before = sum(1 for h in hits if h.get("year") and h["year"] < year)
        if hits:
            out.append("<p>" + (
                f"All {len(hits):,} listings found are from before {year}." if before == len(hits)
                else f"{before:,} of the {len(hits):,} listings found are from before {year}."
                if before else f"All {len(hits):,} listings found are from {year} or later.")
                + "</p>")
    out.append(f'<p class="terms">{e(BUILT[source])} {e(BEFORE)}</p>' if year else "")
    return f'<div class="here">{"".join(out)}</div>'


def marked(text: str, marks: set) -> str:
    """The text escaped, each whitespace token holding a word searched for in <mark>."""
    return "".join(f"<mark>{html.escape(t)}</mark>" if marks & set(re.findall(r"[a-z0-9]+", t.lower()))
                   else html.escape(t) for t in re.split(r"(\s+)", text or ""))


def browse_row(h: dict, marks: set) -> str:
    e = html.escape
    name = marked(h.get("name_resolved") or "", marks) or "(no name read)"
    occ = " ".join(x for x in (h.get("occupation_role"), h.get("employer") and f"({h['employer']})") if x)
    occ = f' <span class="meta">{marked(occ, marks)}</span>' if occ else ""
    where_ = " · ".join(x for x in (marked(h.get("address_resolved"), marks),
                                    h.get("home_address_resolved")
                                    and "h " + marked(h["home_address_resolved"], marks)) if x)
    spouse = f' · spouse {marked(h["spouse_name"], marks)}' if h.get("spouse_name") else ""
    # the line image only when asked for (CROP_JS): the row carries its URLs, the slot takes it
    row, crop = "<tr>", ""
    view = page_view(h)
    if view and h.get("standin_box"):
        row, crop = f'<tr data-page="{e(view)}">', " · " + STANDIN_NOTE + PAGE_ONLY
    elif view:
        big = resize(h["crop"], "max", "max")
        row = (f'<tr class="line-crop" data-thumb="{e(resize(h["crop"], ",64", "64,"))}" '
               f'data-big="{e(big)}" data-page="{e(view)}">')
        crop = (' · <span class="crop-links">line image: <button type="button" class="crop-show">'
                f'show</button> · <a href="{e(big)}" target="_blank" rel="noopener">open</a> · '
                '<button type="button" class="crop-page" title="the whole page, this line '
                'outlined">page</button></span>')
    page = f'p. {h["printed_page"]} · ' if h.get("printed_page") else ""
    flags = " ".join(f'<span class="flag">{e(x)}</span>' for x in
                     (ROLE_FLAG.get(h.get("role"), ""), "not usable" if h.get("usable") == 0 else "") if x)
    return (f'{row}<td class="y">{h["year"] or ""}</td><td><div class="name">{name}{occ}</div>'
            + (f'<div class="meta">{where_}{spouse}</div>' if where_ or spouse else "")
            + f'<div class="crop-slot"></div><div class="raw">{marked(h["raw_line"], marks)}</div>'
            f'<div class="meta">{e(browser.labels.get(h["volume"], (h["volume"],))[0])} · {page}'
            f'{e(h["record_id"])}{crop} {flags}</div></td></tr>')


def browse_html(res: dict) -> str:
    e = html.escape
    marks = {t for terms in res["spellings"] for t, _ in terms}
    pages = f' · page {res["page"] + 1:,} of {res["pages"]:,}' if res["pages"] > 1 else ""
    toggle = ('<button type="button" class="crop-all">Show all line images</button>'
              if any(h.get("crop") and not h.get("standin_box") for h in res["rows"]) else "")
    out = [f'<p><b>{res["total"]:,} lines</b>{pages} · {res["seconds"]:.1f} s{toggle}</p>']
    if res["spellings"] and any(len(t) != 1 for t in res["spellings"]):
        out.append('<p class="terms">Words searched: ' + "; ".join(
            ", ".join(f"{e(t)} ({n:,})" for t, n in terms[:12]) + (" …" if len(terms) > 12 else "")
            if terms else "(no such word)" for terms in res["spellings"]) + "</p>")
    if not res["total"]:
        out.append("<p>Nothing found. Try another spelling, a word* for any ending, fewer words, "
                   "or fewer facets.</p>")
    out.append(f'<table class="hits">{"".join(browse_row(h, marks) for h in res["rows"])}</table>')
    return "".join(out)


# `role` is where the line sits in its column, from its box alone (layout_roles in
# eval/volume_run_report.py): what each value means, in the facet and on a row
ROLES = {"start": "starts an entry (at the column's margin)",
         "runover": "continues the entry above (indented)",
         "other": "other: headings, ads, lines off the margins",
         "thin": "too few lines on the page to tell"}
ROLE_FLAG = {"runover": "continues the entry above", "other": "heading, ad or other",
             "thin": "position unknown"}


def facet_value(f: str, v: str) -> str:
    if f == "volume":
        return browser.labels.get(v, (v,))[0]
    if f == "decade" and v.isdigit():
        return f"{v}–{int(v) + 9}"
    if f == "role":
        return ROLES.get(v, v)
    return v


def facet_choices(f: str, counts: list) -> list:
    return [(f"{facet_value(f, v) if v else '(blank)'} ({n:,})", v) for v, n in counts]


def browse_args(query, in_col, dist, y0, y1, usable, sort, *chosen):
    return dict(query=query, in_col=in_col, dist=int(dist or 0),
                chosen=dict(zip(browser.facets, chosen)), years=(y0, y1), usable=usable, sort=sort)


def browse_run(page, *args):
    """The results, the page number, each facet's choices with counts, and Previous/Next."""
    res = browser.browse(page=max(0, int(page or 0)), **browse_args(*args))
    chosen = args[7:]
    return (browse_html(res), res["page"],
            *[gr.Dropdown(choices=facet_choices(f, res["facets"][f]), value=v)
              for f, v in zip(browser.facets, chosen)],
            gr.Button(interactive=res["page"] > 0),
            gr.Button(interactive=res["page"] + 1 < res["pages"]))


def browse_csv(*args):
    rows = browser.export(**browse_args(*args))
    if not rows:
        return gr.File(visible=False)
    rows = [dict(h, label=browser.labels.get(h["volume"], ("",))[0], line_image=line_image(h),
                 page_image=page_image(h.get("crop"))) for h in rows]
    cols = [c for c in rows[0] if c != "crop"]
    return gr.File(value=write_csv(args[0] or "all", "lines", cols, rows), visible=True)


with gr.Blocks(title="City directories") as demo:
    with gr.Tab("Address finder"):
        gr.Markdown(
            "# Who lived here? New York City directories, 1786–1923\n"
            "Type a New York or Brooklyn address to see who lived or worked there between 1786 "
            f"and 1923. Results come from {records.volumes} city directories: yearly books listing "
            "residents with their jobs and addresses. Each listing shows the scanned line so you "
            "can check it.")
        with gr.Accordion("How to read a listing", open=False):
            gr.Markdown(
                "**Board James D. flour st. 210 Washington h. 155 Franklin** means James D. Board, "
                "flour store at 210 Washington Street, home at 155 Franklin Street.\n\n"
                "- Names are printed surname first.\n"
                "- A \" or — at the start of a line means the same surname as the line above; the "
                "finder fills the name in.\n"
                "- Common abbreviations: h. home · b. boards (lodges) · r. rear · wid. widow · "
                "clk. clerk · lab. laborer.\n"
                "- \"st\" is usually left off: 155 Franklin means Franklin Street.\n"
                "- The text under each scan was read by a computer and can be wrong. The scan is "
                "the source.")
        # On a phone in Manhattan or Brooklyn: the building in front of you (here.py)
        locate = gr.Button("Search where I'm standing", elem_id="locate")
        gr.HTML('<p class="terms">Uses your location to find the building in front of you and '
                'search its address. Your location isn\'t saved.</p>')
        here_box = gr.HTML()
        b_pick = gr.Radio(label="Buildings near you, nearest first", visible=False,
                          info="Your phone's fix can be off by a building or two.")
        a_pick = gr.Radio(label="This building's addresses", visible=False,
                          info="A corner or a large building has several; a line may give any.")
        loc = gr.Textbox(visible="hidden")      # GEO_JS's answer
        near = gr.State()
        # one under the other: side by side, Gradio squeezes the checkbox to a word a line on a phone
        address = gr.Textbox(label="Address", placeholder="155 Franklin", elem_id="address",
                             info="A house number and a street, like 155 Franklin st or 62 Euclid av")
        people = gr.Checkbox(label="Also show other years for the people found", value=False)
        # each applies at the next search; changing one doesn't search again
        with gr.Accordion("Search options", open=False):
            dist = gr.Radio([("Strict", 1), ("Normal", 2), ("Loose", 3)], value=2,
                            label="Street name matching",
                            info="Looser finds more scanning errors, and more wrong streets.")
            places = gr.CheckboxGroup(
                [(SHOWN_PLACE.get(p, p), p) for p in PLACES], value=PLACES, label="Boroughs",
                info="Old directories mark Brooklyn addresses “Bklyn” and New York ones “N.Y.” "
                     "Before 1898, New York meant Manhattan (and from 1874 the western Bronx).")
            narrow = gr.Checkbox(label="Hide people who are probably someone else with the same "
                                       "name", value=True,
                                 info=f"With other years shown: listings in another borough, or "
                                      f"more than {TRACE_YEARS} years from this address, are "
                                      f"folded away under each person.")
        go = gr.Button("Search", variant="primary", elem_id="go")
        # 155 Franklin: 20 lines 1845-1912, and Petzholt's laundry at 165 in 1906, 155 after.
        # 62 Euclid av: "Euelid" (1912), and Keiser August at "02 Euclid av" (1906), 62 elsewhere.
        gr.Examples([["155 Franklin"], ["62 Euclid av"], ["269 Broadway"]], inputs=[address])
        status = gr.HTML(elem_id="status")      # STATUS_JS makes it a live region
        with gr.Row():
            get_matches = gr.DownloadButton("Download the matches (CSV)", visible=False, size="sm")
            get_trace = gr.DownloadButton("Download the resident trace (CSV)", visible=False, size="sm")
        found = gr.State()
        result = gr.HTML(elem_id="result")
        today = gr.HTML(elem_id="today")       # from GeoSearch after the lines, so it never holds them up
        # Clear first: gr.HTML patches the old DOM node by node, so a new search would reuse the
        # old <img> elements, which keep showing the old line until IA serves the new one
        hidden = (gr.DownloadButton(visible=False), gr.DownloadButton(visible=False))

        def searched(event):
            """The search's steps after `event`: the building's note (when located), clear, the
            lines, the map, the note again with the lines counted."""
            # Gradio's timer ("processing | 0.4s") goes on the lines, not in the live status line
            return event.then(here_html, [near, b_pick, found], here_box).then(
                lambda: ("<p>Searching…</p>", "", *hidden, ""), None,
                [status, result, get_matches, get_trace, today], show_progress_on=result).then(
                search, [address, dist, people, places, narrow],
                [status, result, get_matches, get_trace, found], show_progress_on=result).then(
                where_html, [found, places], today).then(
                here_html, [near, b_pick, found], here_box)
        # A typed address forgets the location, and the borough it set the places to
        forget = lambda n: (None, gr.Radio(visible=False), gr.Radio(visible=False),  # noqa: E731
                            PLACES if n and not n.get("error") else gr.skip())
        for trigger in (go.click, address.submit):
            searched(trigger(forget, near, [near, b_pick, a_pick, places]))
        located = locate.click(None, None, loc, js=GEO_JS).then(
            where_am_i, loc, [near, b_pick, a_pick, address, places])
        searched(located)
        # beside the search, not before it: PLUTO, when it was slow; the note again when it's in
        located.then(fill_lots, [near, b_pick], [near, b_pick]).then(
            here_html, [near, b_pick, found], here_box)
        searched(b_pick.input(pick_building, [b_pick, near], [a_pick, address, places]))
        searched(a_pick.input(lambda a: a, a_pick, address))

    with gr.Tab("Browse"):
        gr.Markdown(
            "## Browse the lines\n"
            f"All {records.rows:,} lines, in the directories' own order. Search any column, "
            "narrow by year and by the facets (each shows how many lines it would leave), and page "
            "through. End a word with `*` for any ending: `groc*`. A line is *usable* when it "
            "reads as a directory entry with a name.")
        with gr.Row():
            b_query = gr.Textbox(label="Search", placeholder="smith grocer", scale=3,
                                 info="Every word must be in the line.", elem_id="b-query")
            b_in = gr.Dropdown(list(browser.in_columns), value="any column", label="Search in",
                               scale=1)
            b_dist = gr.Radio([("exact", 0), ("1 letter off", 1), ("2 letters off", 2)], value=0,
                              label="Spelling", info="Off by a letter or two, for the OCR's "
                                                     "misreadings (words of 4 letters or more)",
                              scale=2)
        with gr.Row():
            b_y0 = gr.Number(label="From year", info="0: any", precision=0)
            b_y1 = gr.Number(label="To year", info="0: any", precision=0)
            b_usable = gr.Checkbox(label="Usable lines only", value=True)
            b_sort = gr.Dropdown(list(browse.SORTS), value="directory order", label="Order")
        with gr.Row():
            b_go = gr.Button("Search", variant="primary", elem_id="b-go")
            b_clear = gr.Button("Clear")
        start = browser.browse(usable=True)      # the facets' first counts, as b_usable starts
        with gr.Row():
            with gr.Column(scale=1, min_width=260):
                b_facets = [gr.Dropdown(choices=facet_choices(f, start["facets"][f]), value=[],
                                        multiselect=True, label=label,
                                        allow_custom_value=f == "occupation")
                            for f, (label, *_) in browser.facets.items()]
            with gr.Column(scale=3):
                b_result = gr.HTML()
                with gr.Row():
                    b_prev = gr.Button("← Previous", size="sm", interactive=False)
                    b_next = gr.Button("Next →", size="sm")
                    b_get = gr.Button(f"Download these lines (CSV, the first "
                                      f"{browse.CSV_MAX:,})", size="sm")
                b_file = gr.File(visible=False, label="CSV")
        b_page = gr.State(0)
        b_inputs = [b_query, b_in, b_dist, b_y0, b_y1, b_usable, b_sort, *b_facets]
        b_outputs = [b_result, b_page, *b_facets, b_prev, b_next]
        searching = lambda: ('<p class="terms">Searching…</p>', gr.File(visible=False))  # noqa: E731
        # a facet's .input, not .change: browse_run sets each facet's choices, which would fire
        # .change again
        for trigger in (b_go.click, b_query.submit, b_y0.submit, b_y1.submit, b_in.input,
                        b_dist.input, b_usable.input, b_sort.input,
                        *(f.input for f in b_facets)):
            trigger(searching, None, [b_result, b_file]).then(
                lambda *a: browse_run(0, *a), b_inputs, b_outputs)
        for button, step in ((b_prev, -1), (b_next, 1)):
            button.click(searching, None, [b_result, b_file]).then(
                lambda page, *a, step=step: browse_run(page + step, *a), [b_page, *b_inputs],
                b_outputs)
        b_clear.click(lambda: ("", "any column", 0, None, None, True, "directory order",
                               *([[]] * len(b_facets))), None, b_inputs).then(
            lambda *a: browse_run(0, *a), b_inputs, b_outputs)
        b_get.click(browse_csv, b_inputs, b_file)
        demo.load(lambda *a: browse_run(0, *a), b_inputs, b_outputs)

if __name__ == "__main__":
    # A Space sets GRADIO_SERVER_NAME=0.0.0.0; an explicit 127.0.0.1 would override it
    demo.launch(server_name=os.environ.get("GRADIO_SERVER_NAME", "127.0.0.1"),
                server_port=int(os.environ.get("PORT", 7860)), **LAUNCH)
