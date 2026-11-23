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
ABOUT = {
    "exact": "The number and the street as asked.",
    "street": "The number as asked; the street misspelled or split by the OCR.",
    "number": "The number in look-alike characters (I46, hl46).",
    "wrapped": "The number at the end of a line, the street at the start of the next.",
    "near": "One digit off. Mostly real neighbours: the ones flagged SAME NAME or SURNAME have "
            "that person, or surname, at the exact address in another year, and are the "
            "likeliest misreadings.",
}
CSS = """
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
.flag.look { border-color: #d97706; color: #d97706; }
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
BUILT = {"PLUTO": "The year is PLUTO's (NYC Planning), the lot's, and for an old building often "
                  "approximate.",
         "footprints": "The year is the city's building footprints', for an old building often "
                       "approximate."}
BEFORE = ("A line from before it was about an earlier building here or, where the street was "
          "renumbered, on another lot.")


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
TODAY = ("Where this address is today, from NYC GeoSearch. Streets were renumbered, renamed and "
         "cut through over the years these directories cover, so for an older line it may not be "
         "the same building, or even the same block.")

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
.pageview { position: fixed; inset: 0; z-index: 1000; background: rgba(0, 0, 0, .55);
            display: flex; justify-content: center; padding: 24px; }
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
  const close = () => { clearTimeout(timer); if (ov) { ov.remove(); ov = null; } };
  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  };
  const page = row => {
    close();
    const P = JSON.parse(row.dataset.page);
    ov = el('div', 'pageview');
    const panel = el('div', 'pv-panel'), head = el('div', 'pv-head');
    const shut = el('button', 'pv-close', 'Close ✕'); shut.type = 'button'; shut.onclick = close;
    const status = el('div', 'pv-status');
    head.append(shut, el('div', '', P.rid), el('div', 'pv-line', P.raw), status);
    const scroll = el('div', 'pv-scroll'), pg = el('div', 'pv-page');
    const img = el('img'), mark = el('div', 'pv-mark');
    img.alt = 'the page'; pg.append(img, mark); scroll.append(pg);
    const direct = el('div', 'pv-direct', "IA's image server fails some requests; straight to the image: ");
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
    document.body.append(ov);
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
        status.textContent = 'IA did not return the page at any size; try the links below.';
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

  document.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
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
    if (b.matches('.crop-page')) return page(b.closest('[data-page]'));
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
HEAD = LAZY_JS + CROP_JS + ERA_JS + GOAT_JS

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
    return (f'<a href="{context}" target="_blank">context</a> · <span class="crop-links"><button '
            f'type="button" class="crop-page" title="the whole page, this line outlined">page'
            f'</button></span>')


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
                       "rid": h["record_id"], "raw": h["raw_line"] or ""})


def row_html(h: dict, show_grade: bool = False) -> str:
    e = html.escape
    flag = h.get("flag") or ""
    badge = (f' <span class="flag{" look" if flag in ("SAME NAME", "SURNAME") else ""}">{e(flag)}</span>'
             if flag and not flag.startswith("OTHER STREET") else "")
    if flag.startswith("OTHER STREET"):
        badge = f' <span class="flag">{e(flag[len("OTHER STREET "):].strip("()"))}</span>'
    if h.get("place"):     # how it was decided: the line's marker, or the directory's own place
        why = (f"marked {h['marker']}" if h["marker"] else
               "no marker, and only the Bronx has this street today (NYC's street centerline)"
               if h.get("place_by") == "street" else "no marker: the directory's own place")
        label = h["place"] + (f" · {h['marker']}" if h["marker"] else "")
        badge = f' <span class="flag" title="{e(why)}">{e(label)}</span>' + badge
    grade = f'<span class="flag">{e(h["grade"])}</span> ' if show_grade and h.get("grade") else ""
    img = ""
    if h.get("crop") and not h.get("standin_box"):  # LAZY_JS sets src once on screen, fallback on error
        img = (f'<img data-src="{e(resize(h["crop"], ",64", "64,"))}" '
               f'data-fallback="{e(resize(h["crop"], "max", "max"))}" alt="line image">')
    name = h.get("name_resolved") or "(no name read)"
    occ = f' <span class="meta">{e(h["occupation_role"])}</span>' if h.get("occupation_role") else ""
    view = page_view(h)
    row = f'<tr data-page="{e(view)}">' if view else "<tr>"
    return (f'{row}<td class="y">{h["year"] or ""}</td><td><div class="name">{e(name)}{occ}</div>{img}'
            f'<div class="raw">{e(h["raw_line"] or "")}</div>'
            f'<div class="meta">{grade}{e(h.get("label") or h["volume"])} · {e(h["record_id"])} · '
            f'{STANDIN_NOTE + PAGE_ONLY if h.get("standin_box") and view else links(h.get("crop"))}'
            f'{badge}</div></td></tr>')


def lines_html(shown_hits: list) -> list:
    """The lines of one search, by grade, then the other streets' (the whole page of an ordinary
    search, a group of a renumbered street's)."""
    e = html.escape
    other = [h for h in shown_hits if h["flag"].startswith("OTHER STREET")]
    hits = [h for h in shown_hits if not h["flag"].startswith("OTHER STREET")]
    out = []
    if not hits:
        out.append("<p>Nothing at this address. Try a larger spelling distance, or drop the street "
                   "type" + (", or see the same number on another street below" if other else "")
                   + ".</p>")
    for g in fa.GRADES:
        rows = [h for h in hits if h["grade"] == g]
        if not rows:
            continue
        if g == "near":
            rows.sort(key=lambda h: h["flag"] not in ("SAME NAME", "SURNAME"))
            shown = rows[:NEAR_SHOWN]
            more = f" (first {NEAR_SHOWN}, flagged first)" if len(rows) > NEAR_SHOWN else ""
            out.append(f'<details><summary><b>near: {len(rows):,}</b>{more}. {e(ABOUT[g])}</summary>'
                       f'<table class="hits">{"".join(row_html(h) for h in shown)}</table></details>')
        else:
            out.append(f'<h3>{g}: {len(rows):,}</h3><p class="terms">{e(ABOUT[g])}</p>'
                       f'<table class="hits">{"".join(row_html(h) for h in rows)}</table>')
    if other:
        other.sort(key=lambda h: (fa.GRADES.index(h["grade"]), h["year"] or 0))
        shown = other[:NEAR_SHOWN]
        out.append(f'<details{" open" if not hits else ""}><summary><b>Another street: '
                   f'{len(other):,}</b>. The same number and name with another direction or type '
                   f'(E 110th for W 110th, Park av for Park pl), or a street the directories '
                   f'print in its own right a letter or two off (Frost for Front): most likely a '
                   f'different street, though a common misreading lands here too (Malden for '
                   f'Maiden).</summary><table class="hits">'
                   f'{"".join(row_html(h, True) for h in shown)}</table></details>')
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
        out.append(f'<p class="terms">The old number can only be narrowed down to somewhere '
                   f'from {lo} to {hi}, too many to search automatically. '
                   f'<a href="#" class="era-run" data-address="{e(g["link"])}">Search all of '
                   f'{lo}-{hi}</a> ({(hi - lo) // 2 + 1} numbers on this side of the street; it '
                   f'takes a few seconds).</p>')
    else:
        out += lines_html([h for h in g["hits"] if h["place"] in places])
    return "".join(out)


def render(res: dict, places: list, narrow: bool = True) -> str:
    e = html.escape
    hidden = collections.Counter(h["place"] for h in res["hits"] if h["place"] not in places)
    shown_hits = [h for h in res["hits"] if h["place"] in places]
    other = [h for h in shown_hits if h["flag"].startswith("OTHER STREET")]
    hits = [h for h in shown_hits if not h["flag"].startswith("OTHER STREET")]
    counts = {g: sum(h["grade"] == g for h in hits) for g in fa.GRADES}
    out = [f'<p><b>{len(hits):,} lines</b> in {res["seconds"]:.1f} s, from '
           f'{res["candidates"]:,} holding a spelling below. '
           + " · ".join(f"{g} {n:,}" for g, n in counts.items() if n)
           + (f" · another street {len(other):,}" if other else "")
           + (" · not shown, in " + ", ".join(f"{p} {n:,}" for p, n in hidden.items()) if hidden else "")
           + "</p>",
           '<p class="terms">Street spellings searched: '
           + e(", ".join(f"{t} ({n:,})" for t, n in res["streets"][:30]))
           + (" …" if len(res["streets"]) > 30 else "")
           + ("<br>Not searched, common enough to be another street: "
              + e(", ".join(f"{t} ({n:,})" for t, n in res["dropped"])) if res["dropped"] else "")
           + "<br>Number forms: " + e(", ".join(f"{t} ({n:,})" for t, n in res["numbers"])) + "</p>"]
    if res.get("note"):
        out.append(f'<p class="terms">{e(res["note"])}</p>')
    if "groups" in res:
        out += [group_html(g, places) for g in res["groups"]]
    else:
        out += lines_html(shown_hits)
    names = {" ".join(fa.name_of(h)) for h in hits}      # residents found in the places shown
    people = {n: rows for n, rows in res["people"].items() if n in names}
    if people:
        out.append("<h3>The residents, in every volume</h3><p class='terms'>A year whose line "
                   "reads another address, or is missing, may be a misreading."
                   + (f" Narrowed: a line whose home is in another place than the person's lines "
                      f"at the address, or more than {TRACE_YEARS} years from them, is probably a "
                      f"namesake and is set aside below each person." if narrow else "")
                   + "</p>")
        for name, rows in people.items():
            kept = [p for p in rows if not (narrow and p["left_out"])]
            out_rows = [p for p in rows if narrow and p["left_out"]]
            out.append(f'<details open><summary><b>{e(name.title())}</b>: {len(kept)} lines'
                       + (f" ({len(out_rows)} set aside)" if out_rows else "") + '</summary>'
                       f'<table class="hits">{"".join(row_html(p, True) for p in kept)}</table>')
            if out_rows:
                out.append(f'<details class="aside"><summary>{len(out_rows)} set aside, probably '
                           f'namesakes</summary><table class="hits">'
                           f'{"".join(row_html(dict(p, flag="SET ASIDE: " + p["left_out"]), True) for p in out_rows)}'
                           f'</table></details>')
            out.append("</details>")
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
        head = f'<p><b>{e(named)}, {e(w["place"])}, today</b></p>'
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
                       f'<p class="terms">{e(TODAY)} '
                       f'<a href="{e(big)}" target="_blank">Larger map ↗</a>{sv}</p></div>')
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
    return f'<div class="where">{"".join(out)}</div>' if out else ""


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


def search(address: str, dist: int, people: bool, places: list, narrow: bool = True):
    """The results page, then the two downloads (each hidden when there is nothing in it), then
    the result for the map to be drawn from."""
    hide = gr.DownloadButton(visible=False)
    if not (address or "").strip():
        return "", hide, hide, None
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
    except SystemExit as err:                     # find_address.parse's message for a bad address
        return f"<p>{html.escape(str(err))}</p>", hide, hide, None
    matches, trace = exports(res, places or [])
    return (said + render(res, places or [], narrow),
            gr.DownloadButton(value=matches, visible=bool(matches)),
            gr.DownloadButton(value=trace, visible=bool(trace)),
            # a typed range has no address to put on a map
            None if plan and plan.get("range") else {"address": res["address"], "places": places, "hits": [
                {k: h.get(k) for k in ("place", "grade", "flag", "how", "year", *fa.FIELDS)}
                for h in res["hits"]]})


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
           + (f" (your phone's fix: ±{round(acc)} m)" if acc else "") + "</p>"]
    if acc and acc > LOT_M * 2:
        out.append(f'<p class="terms">A fix of ±{round(acc)} m spans several buildings (a lot is '
                   f'about {LOT_M} m wide). If this isn\'t the one in front of you, pick it from '
                   f'the list.</p>')
    if near.get("lots_pending") and not year:
        facts = "Looking up when it was built…"
    elif not lot and not year:
        facts = "PLUTO has no year for this lot (a condominium is filed there under another lot)."
    elif lot and not lot["floors"] and not year:
        facts = "PLUTO lists no building on this lot."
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
        out.append(f'<p class="terms">The city\'s tax-lot data gives {year} to {lots:,} lots in '
                   f'Manhattan and Brooklyn, against about {beside:,} for each year around it: a '
                   f'year filled in where the real one isn\'t recorded'
                   + (', standing for "1899 or earlier"' if year == 1899 else "")
                   + '. The building may be decades older, so it doesn\'t tell which lines were '
                     'about it.</p>')
        return f'<div class="here">{"".join(out)}</div>'
    if year and found and found["address"] in b["addresses"]:
        hits = [h for h in found["hits"] if h["place"] == b["borough"] and h["grade"] != "near"
                and not (h["flag"] or "").startswith("OTHER STREET")]
        before = sum(1 for h in hits if h.get("year") and h["year"] < year)
        if hits:
            out.append("<p>" + (
                f"All {len(hits):,} lines found are from before {year}." if before == len(hits)
                else f"{before:,} of the {len(hits):,} lines found are from before {year}."
                if before else f"All {len(hits):,} lines found are from {year} or later.")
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
            "## City directory address finder\n"
            f"Every line in {records.volumes} New York and Brooklyn city directories "
            f"({records.rows:,} lines) that may give an address, including the ones the OCR misread: "
            "a misspelled street, a number in look-alike characters, or an address split across "
            "two lines. Each line shows its image from the Internet Archive scan, to check against.")
        # On a phone in Manhattan or Brooklyn: the building in front of you (here.py)
        locate = gr.Button("📍 Search where I'm standing", elem_id="locate")
        gr.HTML('<p class="terms">Asks your browser for your location, finds the nearest '
                'buildings with NYC GeoSearch (the city\'s address lookup), and searches the '
                'nearest one. This page keeps nothing.</p>')
        here_box = gr.HTML()
        b_pick = gr.Radio(label="Buildings near you, nearest first", visible=False,
                          info="Your phone's fix can be off by a building or two.")
        a_pick = gr.Radio(label="This building's addresses", visible=False,
                          info="A corner or a large building has several; a line may give any.")
        loc = gr.Textbox(visible="hidden")      # GEO_JS's answer
        near = gr.State()
        with gr.Row():
            address = gr.Textbox(label="Address", placeholder="155 Franklin", scale=3,
                                 elem_id="address")
            dist = gr.Slider(1, 3, value=2, step=1, label="Street spelling distance", scale=1)
            with gr.Column(scale=1, min_width=160):
                people = gr.Checkbox(label="Trace the residents", value=False)
                narrow = gr.Checkbox(label=f"Set aside likely namesakes (another place, or "
                                           f"over {TRACE_YEARS} years away)", value=True)
        places = gr.CheckboxGroup(
            PLACES, value=PLACES, label="Where the address is",
            info="A place printed after the address decides (Bklyn, Mhtn, N. Y., N J); without one, "
                 "it is the directory's own city. Trow's lists Brooklyn homes marked Bklyn; Brooklyn's "
                 "directories mark New York addresses N. Y. or Mhtn. Before 1898 \"Manhattan\" is the "
                 "City of New York. A New York directory's line on a street only the Bronx has today "
                 "is the Bronx's, from 1874. A place typed after the street (N.Y., Bklyn) picks it.")
        go = gr.Button("Search", variant="primary", elem_id="go")
        # 155 Franklin: 20 lines 1845-1912, and Petzholt's laundry at 165 in 1906, 155 after.
        # 62 Euclid av: "Euelid" (1912), and Keiser August at "02 Euclid av" (1906), 62 elsewhere.
        gr.Examples([["155 Franklin"], ["62 Euclid av"], ["269 Broadway"]], inputs=[address])
        with gr.Row():
            get_matches = gr.DownloadButton("Download the matches (CSV)", visible=False, size="sm")
            get_trace = gr.DownloadButton("Download the resident trace (CSV)", visible=False, size="sm")
        found = gr.State()
        today = gr.HTML()       # after the lines, from GeoSearch, so it never holds them up
        result = gr.HTML(elem_id="result")
        # Clear first: gr.HTML patches the old DOM node by node, so a new search would reuse the
        # old <img> elements, which keep showing the old line until IA serves the new one
        hidden = (gr.DownloadButton(visible=False), gr.DownloadButton(visible=False))

        def searched(event):
            """The search's steps after `event`: the building's note (when located), clear, the
            lines, the map, the note again with the lines counted."""
            return event.then(here_html, [near, b_pick, found], here_box).then(
                lambda: ('<p class="terms">Searching…</p>', *hidden, ""), None,
                [result, get_matches, get_trace, today]).then(
                search, [address, dist, people, places, narrow],
                [result, get_matches, get_trace, found]).then(
                where_html, [found, places], today).then(
                here_html, [near, b_pick, found], here_box)
        # A typed address forgets the location, and the borough it set the places to. `places.input`,
        # not `.change`: a located search sets the places, and must not search again for it.
        forget = lambda n: (None, gr.Radio(visible=False), gr.Radio(visible=False),  # noqa: E731
                            PLACES if n and not n.get("error") else gr.skip())
        for trigger in (go.click, address.submit):
            searched(trigger(forget, near, [near, b_pick, a_pick, places]))
        for trigger in (places.input, narrow.change):
            searched(trigger(lambda: None, None, None))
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
    demo.launch(server_name=os.environ.get("GRADIO_SERVER_NAME", "127.0.0.1"), server_port=int(os.environ.get("PORT", 7860)), css=CSS,
                head=HEAD)
