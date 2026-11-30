#!/usr/bin/env python3
"""reach.py PROJECT --base-url URL: which screens listed in clone/trace/screens.md a user can reach by clicking.

An agent tested on the clone, like the user in the recording, opens the start page and clicks: a screen it can only
reach by typing its URL does not exist for it, and neither does a nav item, tab or row that goes nowhere. From `/`
(the state reset through /__bench/reset), this follows every visible link (to its href) and clicks every visible tab, menu item, row and other clickable
element on each page it reaches (a form's buttons after text in its text fields, so a sign-in opens), follows each click that changes the URL, and stops at MAX_PAGES pages. A listed route
counts as reached when a click lands on it (path, query and hash; trailing slash ignored). Of the pages that differ only in a record id, two are explored
plus those of the records the listed screens use; the next page explored is a listed one or one on the path into an
unreached listed route, then any page of a route shape not explored yet, then the other listed ones, then one of a
record with unreached listed screens, then one of the route shape explored least, so neither a long worklist nor the
many tab pages of the records the listed screens use spend the budget before a deeper listed screen. A sign-in form gets the text the tasks'
golden paths type into fields of the same label (else `reach`) in each field, then its sign-in button. A page that sends a
signed-out visitor to a sign-in page (the state reset before every page signs the visitor out) is signed into and
opened again. Every page explored, each sign-in and a page-limit stop go to clone/evidence/reach-*.log.

Prints `reach: <n>/<m> listed screens reachable by clicking from /`, then one line per screen that is not, and
`RESULT: RED` when 3+ nav items with different names (home-like names aside) all open one URL, or when a recorded
screen type (the brief's types) has no listed screen a click reaches, or no screens.md
line at all: a missing screen is worse than an imperfect one (no agent can
use it), or when only a control below the first viewport (as loaded; a form's buttons
excepted; the click point top + min(h/2, 12), near the control's top edge) opens a listed screen and the recording shows
that control above the fold in a frame of its screen (recorded_fold; else a WARN, fold_reason): an agent
works from the screenshot it is shown and does not see it. Each listed screen gets a visibility class from
one per-URL search (visibility()), written to built-<sha>.json under "visibility", and the last line is
`RED Fix first: (1) ... (2) ... (3) ...`: the screens whose one recording-faithful fix makes the most recorded types
visible. Otherwise `RESULT: GREEN`, with a WARN line per other
screen no click reaches. The reach walk stops after --timeout seconds (default WALL_S, 7 min): then every
listed screen it did not reach is a WARN "not walked (time)", and only what it walked can be RED; the fold check
still runs over the pages it walked (its findings WARN), and `WARN reach timed out after N pages` says the results
cover only those pages: the next reach run (at a stage's end) takes --timeout 600, in the background. 600 s keeps
the walk under LOCK_WAIT_S (720 s), so a reach, quick_check or compare_sheet waiting on its lock still gets a verdict."""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

# The page cap does not bind before the wall time (WALL_S): a walk cut at a low page cap leaves pages
# queued, and screens an agent could reach read as unreached. The walk runs in the foreground; WALL_S
# bounds it.
MAX_PAGES = 400
# A walk whose server or browser died part-way is a partial walk, read like a timed one: a page it could not open is
# not walked, never unreachable (c22 PA and DME: a server restarted mid-walk logged 32 and 43 pages "did not open", and
# their types were held as unbuilt until the next walk). LOST_RUN failed opens in a row with the server up are checked
# against / before the walk is called lost.
LOST = "server lost:"
PARTIAL = ("time limit:", LOST)
LOST_RUN = 3
# an agent sees what the first 1280x720 screen shows: any row there counts, not only the first 3
TEXT_CAP = 20000  # characters of page text kept per walk state
BODY_TEXT = "() => document.body ? document.body.innerText : ''"
# an overlay a click opened while the URL stayed (a recorded dialog is built so, never as its own route)
DIALOG = """() => [...document.querySelectorAll('[role=dialog], [role=alertdialog], [aria-modal=true], dialog[open]')]
  .some(el => { const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
                return r.width > 1 && r.height > 1 && cs.visibility !== 'hidden' && cs.display !== 'none'; })"""
DIALOG_LINKS = """() => [...document.querySelectorAll(':is([role=dialog], [role=alertdialog], [aria-modal=true], dialog[open]) a[href]')]
  .map(a => a.href).filter(h => h && !h.includes('#') && !h.startsWith('javascript:'))"""
MAX_CLICKS = 200  # per page, so a long list's controls are all clicked
# a control a click reveals (a card that opens at the same URL, whose own button opens the record) is
# clicked too, one level deep. What a click revealed, and where it sits, is read only in a
# replay from a fresh load (a scrolled or carried-over page misplaces it); one replay per revealed
# control per route shape and parent row (the first 3 rows: each row's card opens its own record), links by href
REVEAL_CLICKS = 40  # replays per page
REVEAL_S = 36  # seconds of replays per page; all reveals together get at most a quarter of the wall time
# a control's key: its signature and its structural path (tag and id of each box up to the nearest box with a stable
# id), so a card's own button never matches a same-text button the page drew elsewhere. Classes are left out
# (a selected row or a split list box changes them) and so are generated ids (React useId ":r1:")
SIGS = """(attr) => (window['__reach_sig_' + attr] || []).map((s, k) => s + '@' +
  ((window['__reach_path_' + attr] || [])[k] || ''))"""
GROUPS = "(attr) => window['__reach_grp_' + attr] || []"
LABS = "(attr) => window['__reach_lab_' + attr] || []"  # an icon's sprite, file or class name; labels only
ROWS = "(attr) => window['__reach_row_' + attr] || []"  # per control [its list's key, its row's place] or null
# the walk budget: the pages a list's first rows open are always explored; a later row's page only when it is the
# first or second of its route shape (a later row opens the same screens with another record)
FIRST_ROWS = 3
# the controls a click added: per key (signature and path), the instances beyond the count before the click that
# carried no pre-click tag; when a re-render left no tag to tell them apart, the instances whose path with the boxes'
# first classes grew in number (an id-less card's button), else every instance of that key; never the clicked
# control
NEW_KIDS = """() => {
  const keys = (a, p) => (window['__reach_sig_' + a] || []).map((s, k) => s + '@' + ((window['__reach_' + p + '_' + a] || [])[k] || ''));
  const pre = keys('data-pre', 'path'), now = keys('data-reach2', 'path');
  const cnow = keys('data-reach2', 'cpath'), cbefore = {};
  for (const x of keys('data-pre', 'cpath')) cbefore[x] = (cbefore[x] || 0) + 1;
  const before = {};
  for (const x of pre) before[x] = (before[x] || 0) + 1;
  const by = {};
  document.querySelectorAll('[data-reach2]').forEach(e => {
    if (e.hasAttribute('data-reach-parent')) return;  // the clicked control itself (an accordion's own label)
    const k = +e.getAttribute('data-reach2');
    (by[now[k]] = by[now[k]] || []).push([k, e.hasAttribute('data-pre')]);
  });
  const out = [];
  for (const [sig, list] of Object.entries(by)) {
    const extra = list.length - (before[sig] || 0);
    if (extra <= 0) continue;
    list.sort((a, b) => a[0] - b[0]);
    const fresh = list.filter(([, had]) => !had).map(([k]) => k);
    // a full re-render keeps no pre-click tag, and no position tells the page's own control from the added one (a
    // tall card shifts the page's own): then every instance, each pressed on its own replay
    if (fresh.length >= extra && fresh.length < list.length) { out.push(...fresh.slice(-extra)); continue; }
    // an id-less card's button shares the class-free key with the page's own; the boxes' first classes
    // still tell them apart: only the instances whose class path has more instances than before the click
    const more = {};
    for (const [k] of list) more[cnow[k]] = (more[cnow[k]] || 0) + 1;
    const grown = list.filter(([k]) => more[cnow[k]] > (cbefore[cnow[k]] || 0)).map(([k]) => k);
    out.push(...(grown.length && grown.length < list.length ? grown : list.map(([k]) => k)));
  }
  return out.sort((a, b) => a - b);
}"""
# marks the smallest box holding both the clicked control and the visible password field
SCOPE = """(sel) => {
  document.querySelectorAll('[data-reach-scope]').forEach(e => e.removeAttribute('data-reach-scope'));
  const el = document.querySelector(sel);
  const pw = [...document.querySelectorAll('input[type=password]')].find(p => {
    const r = p.getBoundingClientRect(); return r.width > 1 && r.height > 1; });
  let a = el;
  while (a && pw && !a.contains(pw)) a = a.parentElement;
  if (!a || !pw) return false;
  // a sign-in box: at most 3 fields and none a search or filter (never type into a live search)
  const fields = [...a.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]), textarea, select')];
  if (fields.length > 3 || fields.some(f => f.type === 'search' ||
      /search|filter|find/i.test((f.placeholder || '') + ' ' + (f.getAttribute('aria-label') || '') + ' ' + f.name + ' ' + f.id)))
    return false;
  a.setAttribute('data-reach-scope', '1');
  return true;
}"""
# the walk stops after this many seconds (--timeout); a screen the walk did not get to is a WARN
# "not walked (time)", never a RED the build chases. The default keeps reach, with browser start and the
# post-walk checks, under the 10-minute cap on one foreground Bash call (quick_check passes a smaller one)
WALL_S = 420
ROW = re.compile(r"^\s*(s\d{3})\s*\|\s*(\S+)\s*\|")
CANDIDATES = """(attr) => {
  const ICON_UTIL = /^([a-z0-9-]+:)*(-?(h|w|size|min-h|min-w|max-h|max-w|text|fill|stroke|bg|border|rounded|shrink|grow|inline|block|flex|cursor|opacity|transition|duration|ease|m|mx|my|mt|mb|ml|mr|p|px|py|pt|pb|pl|pr|gap|leading|font|shadow|ring|outline|z|align|translate|rotate|scale)(-.*)?|icon|active|selected|current|on|open|is-.*|has-.*)$/;
  attr = attr || 'data-reach';
  document.querySelectorAll('[' + attr + ']').forEach(e => e.removeAttribute(attr));  // no stale tag matches
  // as loaded: the window at its top (a click may have scrolled it), so the fold is the first screen's and a fixed or
  // sticky bar sits where an agent sees it. page.click scrolls a target into view itself.
  // An app shell's panes go back to where the page first drew them (a click's scroll leaks; a log the
  // app opens at its latest entry stays there). After a revealing click its panes are read as the app left them (it may
  // scroll its card into view); a parent the click scrolled a pane to is below the fold itself
  const all = document.body ? [...document.body.querySelectorAll('*')] : [];
  const stable = id => id && !/^([:\u00ab_]r|radix-|headlessui-|mui-|react-)/i.test(id);
  const path = (el, cls) => { const p = [];
    for (let a = el; a && a !== document.body; a = a.parentElement) {
      const id = stable(a.id) ? a.id.replace(/\\d+/g, '#') : '';
      p.push(a.tagName + (id ? '#' + id : '') + (cls && a.classList[0] ? '.' + a.classList[0].replace(/\\d+/g, '#') : ''));
      if (id) break;
    }
    return p.join('<'); };
  window.scrollTo({top: 0, left: 0, behavior: 'instant'});
  if (attr !== 'data-reach2') {
    // each pane back to its own offset on load (two id-less panes share a path, so a path key gave a list the
    // offset of the thread beside it). A pane the app redrew (its loaded box is gone) takes the offset by path, only
    // when its path was unique on load and one live scroll box has it
    if (!window.__reach_scroll0) {
      const s = all.filter(e => e.scrollTop || e.scrollLeft), n = {};
      for (const e of s) n[path(e)] = (n[path(e)] || 0) + 1;
      window.__reach_scroll0 = new Map(s.map(e => [e, [e.scrollTop, e.scrollLeft]]));
      window.__reach_scroll0p = s.filter(e => n[path(e)] === 1).map(e => [path(e), e]);
    }
    const s0 = window.__reach_scroll0, redrawn = new Map();
    const gone = window.__reach_scroll0p.filter(([, e]) => !e.isConnected);
    if (gone.length) {
      const live = {};
      for (const el of all) if ((el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1) &&
                                /auto|scroll/.test(getComputedStyle(el).overflow)) (live[path(el)] ||= []).push(el);
      for (const [p, e] of gone) if ((live[p] || []).length === 1) redrawn.set(live[p][0], s0.get(e));
    }
    for (const el of all) {
      if (!el.scrollTop && !el.scrollLeft && !s0.size) continue;
      const [st, sl] = s0.get(el) || redrawn.get(el) || [0, 0];
      if (el.scrollTop !== st || el.scrollLeft !== sl) { el.scrollTop = st; el.scrollLeft = sl; }
    }
  }
  const sigs = [], labs = [], pos = [], paths = [], cpaths = [], grps = [], rws = [], out = [];
  // first rows: a control in a row of a repeated row structure (table rows with cells, alike list items, a
  // column of alike pointer rows) gets [its list's key, the row's place among the alike rows]; anything else (a nav,
  // menu or tab list, a line of tiles, a link outside any list) null
  const NAVLIKE = 'nav, header, [role=navigation], [role=menubar], [role=menu], [role=tablist], [role=tree], [role=listbox]';
  // a state class (the selected row's "sel", "active") never splits a list: a clicked row the app marks "sel" would
  // otherwise read as row 1 of a one-row list, and a link only that row carries would pass as a first-row link
  const STATE_CLS = /^(sel|selected|active|current|on|open|checked|focus(ed)?|hover(ed)?|highlight(ed)?|is-.*|has-.*)$/i;
  const cls0 = el => [...el.classList].find(c => !STATE_CLS.test(c)) || '';
  const alike = (c, r) => c.tagName === r.tagName && cls0(c) === cls0(r) &&
    (c.tagName !== 'TR' || !!c.querySelector('td'));
  const sel = 'a, [role=tab], [role=link], [role=menuitem], [role=treeitem], [data-nav], [onclick], tr, li, td, ' +
              'button, summary, [tabindex]';
  const found = [...document.querySelectorAll(sel)].map(el => [el, -1, null]);
  // an element drawn clickable (pointer cursor, its parent not), as an agent reading the screenshot clicks it: a worklist row built from <div>s with a click listener. After every control the selector
  // finds, so their order and the click caps stay as they were. Only shown ones (not a closed menu's
  // items). Alike elements (tag and first class, and their parent's: wrapped and status-styled rows) in one
  // box (the nearest box holding another of them: two worklists are two groups) form a group; each keeps its
  // place, which counts as a row's place, and the group says whether it lies in a line (a tab strip, tiles, a row's
  // icons) or a column (a list). Which are clicked is decided by what earlier ones opened (_explore), not by layout
  const pointer = el => getComputedStyle(el).cursor === 'pointer' &&
    !(el.parentElement && getComputedStyle(el.parentElement).cursor === 'pointer');
  const shown = el => { const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return r.width >= 2 && r.height >= 2 && r.bottom >= 0 && r.right >= 0 && cs.visibility !== 'hidden' &&
      cs.display !== 'none'; };
  const kind = el => el ? el.tagName + '.' + cls0(el) : '';
  const pts = all.filter(el => !el.matches(sel) && pointer(el) && shown(el));
  const byKind = {};
  for (const el of pts) (byKind[kind(el) + '<' + kind(el.parentElement)] ||= []).push(el);
  const boxes = new Map(), gid = new Map(), gbox = new Map(), ginfo = new Map(), tops = {};
  for (const [g, els] of Object.entries(byKind)) {
    const n = new Map();  // members under each box: one walk per member, linear in the page
    for (const el of els) for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) n.set(a, (n.get(a) || 0) + 1);
    for (const el of els) {
      let a = el.parentElement;
      while (a && a !== document.body && (n.get(a) || 0) < 2) a = a.parentElement;
      if (!boxes.has(a)) boxes.set(a, boxes.size);
      const id = g + '#' + boxes.get(a);
      gid.set(el, [g, id]);
      gbox.set(el, a);
      (tops[id] ||= []).push(Math.round(el.getBoundingClientRect().top));
    }
  }
  const place = {};
  for (const el of pts) {
    const [g, id] = gid.get(el), k = place[id] = (place[id] ?? -1) + 1;
    found.push([el, k, [g, id, k, new Set(tops[id]).size < tops[id].length]]);  // [kind, group, place, in a line]
    ginfo.set(el, found[found.length - 1][2]);
  }
  let i = 0;
  for (const [el, run, grp] of found) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2 || r.bottom < 0 || r.right < 0) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none') continue;
    const tag = el.tagName.toLowerCase();
    if ((tag === 'tr' || tag === 'li' || tag === 'td') && cs.cursor !== 'pointer' && !el.onclick) continue;
    el.setAttribute(attr, String(i));
    // an icon-only control is told by its aria-label, title, or the icon it draws: the control
    // itself when it is the svg/img/i, else one inside it; an inline svg by its whole drawing (the same on every row
    // and untouched by selection styling), other icons by sprite, file or naming classes
    const ic = (el.innerText || '').trim() ? null : (el.matches('svg, img, i') ? el : el.querySelector('svg, img, i'));
    const use = ic && ic.querySelector('use');
    // the whole drawing, hashed to letters (a first path is shared by an icon family or a bounding-box reset)
    const geo = ic ? [...ic.querySelectorAll('path, circle, rect, line, polyline, polygon, ellipse')].map(s => s.tagName +
      ['d', 'points', 'cx', 'cy', 'r', 'x', 'y', 'width', 'height', 'x1', 'y1', 'x2', 'y2', 'rx', 'ry']
        .map(a => s.getAttribute(a) || '').join(',')).join(';') : '';
    let hh = 5381;
    for (let q = 0; q < geo.length; q++) hh = ((hh * 33) ^ geo.charCodeAt(q)) >>> 0;
    const pd = geo && 'svg:' + hh.toString(26).replace(/[0-9]/g, c => 'qrstuvwxyz'[c]);
    const nm = s => (s || '').trim().replace(/\\d+/g, '#').replace(/\\s+/g, ' ').slice(0, 60);
    const alt = ic && ic.getAttribute('alt');  // a generic alt ("icon", "image") names no icon: its file does
    const said = el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || el.value ||
      (ic && (ic.getAttribute('aria-label') || ic.getAttribute('title') ||
              (!/^\\s*(icon|image|img|logo|picture)?\\s*$/i.test(alt || '') && alt))) || '';
    sigs.push(tag + '|' + (el.getAttribute('href') || '') + '|' + nm(said));
    // a sprite, file or class name may carry the state (icon-white.svg on the selected row): it labels a
    // group member, never the key a re-rendered control is found by (a drawing's hash is geometry, so it may key)
    labs.push(said || !ic ? '' : nm(pd || (use && (use.getAttribute('href') || use.getAttribute('xlink:href'))) ||
      (ic.getAttribute('src') || '').split('/').pop() ||
      String(ic.getAttribute('class') || '').split(/\\s+/).filter(c => c && !ICON_UTIL.test(c)).join(' ')));
    pos.push(Math.round(r.top) + ',' + Math.round(r.left));
    paths.push(path(el));
    cpaths.push(path(el, true));
    grps.push(grp);
    const h = tag === 'a' ? el.getAttribute('href') : null;  // a plain link goes where its href says: no click needed
    const row = el.closest('tr, li');  // its row's place in its list (an agent opens the first 3 rows)
    const nth = row ? [...row.parentElement.children].filter(c => c.tagName === row.tagName).indexOf(row) : run;
    let pr = el;  // the pointer-drawn row holding it (a link inside a clickable <div> row), if any
    while (pr && !row && !ginfo.has(pr)) pr = pr.parentElement;
    const pg = pr && !row ? ginfo.get(pr) : null;
    rws.push(el.closest(NAVLIKE) ? null : row ? (!alike(row, row) ? null :
               [kind(row) + '@' + path(row.parentElement), [...row.parentElement.children].filter(c => alike(c, row)).indexOf(row)]) :
             pg && !pg[3] ? [pg[0] + '@' + path(gbox.get(pr)), pg[2]] : null);
    // rows inside a scroll box that the first screen never shows must not count as in view because r.top < 720: an element a scrolling or clipping ancestor hides as loaded is below the fold too
    // The ancestor walk only nominates; a hit test decides, since fixed, positioned, modal and display:contents content
    // escapes an overflow box: hidden only when neither its centre nor its top-left corner shows the element
    let clipped = false;
    for (let a = el.parentElement; r.top < innerHeight && a && a !== document.body && !clipped; a = a.parentElement) {
      const s = getComputedStyle(a);
      if (s.overflowY === 'visible' && s.overflowX === 'visible') continue;
      const ar = a.getBoundingClientRect();
      clipped = r.top >= ar.bottom - 1 || r.bottom <= ar.top + 1 || r.left >= ar.right - 1 || r.right <= ar.left + 1;
    }
    if (clipped) {
      const shows = (x, y) => { const hit = document.elementFromPoint(x, y); return !!hit && (el === hit || el.contains(hit)); };
      clipped = !shows(r.left + r.width / 2, r.top + r.height / 2) && !shows(r.left + 2, r.top + 2);
    }
    out.push([i++, h && !h.startsWith('#') && !h.startsWith('javascript:') && !el.onclick ? el.href : null,
              // a control whose click point (top + min(h/2, 12)) is past the first screen is below the fold:
              // an agent shown the first screen does not see it
              !!el.closest('form'), r.top + Math.min(r.height / 2, 12) >= innerHeight || clipped, Math.round(r.top), nth]);
  }
  window['__reach_pos_' + attr] = pos;
  window['__reach_sig_' + attr] = sigs;
  window['__reach_lab_' + attr] = labs;
  window['__reach_path_' + attr] = paths;
  window['__reach_cpath_' + attr] = cpaths;
  window['__reach_grp_' + attr] = grps;
  window['__reach_row_' + attr] = rws;
  return out;
}"""


def norm(url: str) -> str:
    u = urlsplit(url)
    path = u.path.rstrip("/") or "/"
    return path + (f"?{u.query}" if u.query else "") + (f"#{u.fragment}" if u.fragment else "")


def _said(sig: str) -> str:
    """The words a control's signature (`tag|href|words@path`) carries: what an agent reads on it."""
    return (sig or "").split("|", 2)[-1].rsplit("@", 1)[0].strip() if "|" in (sig or "") else ""


def listed(root: Path) -> list[tuple[str, str]]:
    f = root / "clone" / "trace" / "screens.md"
    if not f.is_file():
        return []
    return [(m.group(1), m.group(2)) for m in map(ROW.match, f.read_text().splitlines()) if m]


def types_of(root: Path) -> dict[str, dict]:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from brief import recorded_types  # noqa: PLC0415
    return recorded_types(root)


def workflow_ids(root: Path) -> set[str]:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from brief import screens_of, workflow_videos  # noqa: PLC0415
    wf = set(workflow_videos(root))
    return {s["id"] for s in screens_of(root) if wf & set(s["seen_in"])}


def lost(base: str, page, fails: int) -> str:
    """Why the walk cannot go on, or "": the server stopped answering /__bench/health, or LOST_RUN pages in a row
    failed and / no longer opens either (the browser died)."""
    try:
        urllib.request.urlopen(base + "/__bench/health", timeout=5).read()
    except urllib.error.HTTPError:
        pass  # it answered: up
    except OSError:
        return f"the server at {base} stopped answering /__bench/health (stopped or restarted mid-walk)"
    if fails < LOST_RUN:
        return ""
    try:
        page.goto(base + "/", timeout=15000)
        page.evaluate("1")
    except Exception as e:  # noqa: BLE001 - a browser that cannot open / any more walks nothing
        return f"{fails} pages in a row did not open and neither does / ({type(e).__name__}: the browser failed)"
    return ""


def reset(base: str) -> None:
    try:
        req = urllib.request.Request(base + "/__bench/reset", data=json.dumps({"task_id": None, "seed": 0}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10).read()
    except OSError:
        pass


def goto(page, url: str) -> None:
    """Open url and let a client-rendered page fetch its state and draw (the template renders after load)."""
    same_doc = "#" in url and page.url.split("#")[0] == url.split("#")[0]
    page.goto(url, wait_until="load")
    if same_doc:  # a hash-only move keeps the document: reload, so every visit starts from a fresh load
        page.reload(wait_until="load")
    try:
        page.wait_for_load_state("networkidle", timeout=3000)
    except Exception:  # noqa: BLE001 - a page that keeps polling never idles: take it as drawn
        pass


# a numbered part that names a step, version or code system, not a record (a page number is a view of one screen and
# matches any page of it; step1 is not step3); a number
# after such a word (/step/2, ?step=2) is one too. Form codes (cms1500, ub04) still read as ids: a known limit
STEPLIKE = re.compile(r"^(step|v|version|tab|part|phase|stage|icd|cpt|hcpcs)-?\d+$", re.I)
STEPWORD = re.compile(r"^(step|version|tab|part|phase|stage)$", re.I)


def route_key(url: str) -> str:
    """A listed route matched by its record shape: path, query and hash, each id-like part (a digit, or a `:param`)
    as :id. A record's screen counts as reached when a click opens the same screen of another record, and a hash or
    query route never matches a bare path"""
    u = urlsplit(url)
    def parts(segs: list[str]) -> str:
        return "/".join(":id" if x.startswith(":") or (re.search(r"\d", x) and not STEPLIKE.match(x) and not
                                                       (k and STEPWORD.match(segs[k - 1]))) else x
                        for k, x in enumerate(segs))
    q = "&".join(k + ("=:id" if re.search(r"\d", v) and not STEPLIKE.match(v) and not STEPWORD.match(k) else
                      (f"={v}" if v else "")) for k, _, v in (kv.partition("=") for kv in u.query.split("&"))) \
        if u.query else ""
    f = parts(u.fragment.split("/")) if u.fragment else ""
    return parts((u.path.rstrip("/") or "/").split("/")) + (f"?{q}" if q else "") + (f"#{f}" if f else "")


def shape(url: str) -> str:
    """A route with each id-like segment (one holding a digit) as `:id`: /patient/P002/orders -> /patient/:id/orders."""
    return "/".join(":id" if re.search(r"\d", seg) else seg for seg in urlsplit(url).path.split("/"))


def segs(url: str) -> list[str]:
    return [x for x in urlsplit(url).path.split("/") if x]


def rank(url: str, j: int, routes: list[str], seen: set[str], done: dict[str, int]) -> tuple:
    """Which queued page to explore next (smallest first): a page on a listed route, or on the path into one no click
    has reached yet (a record's page before the form it opens), of a route shape not explored yet; then any page of a route shape
    not explored yet; then the other listed and path pages; then a page of a record whose listed screens are not all
    reached, sharing the most leading path segments with one; then the page of the route shape explored least. Ties:
    the first queued. A record's twin of a shape already explored waits behind every shape not explored yet, so the
    sibling tab pages of many records cannot spend the page budget while a page that leads to other listed screen types
    stays queued."""
    me, mine = segs(url), ids(url)
    todo = [segs(r) for r in routes if norm(r) not in seen]
    fresh = not done.get(shape(url))
    if norm(url) in {norm(r) for r in routes} or any(len(me) <= len(t) and t[:len(me)] == me for t in todo):
        return (0 if fresh else 2, 0, j)
    if fresh:
        return (1, 0, j)
    near = [next((k for k, (a, b) in enumerate(zip(me, t)) if a != b), min(len(me), len(t)))
            for r, t in zip([r for r in routes if norm(r) not in seen], todo) if mine & ids(r)]
    if near:
        return (3, -max(near), j)
    return (4, done.get(shape(url), 0), j)


def ids(url: str) -> set[str]:
    return {seg for seg in urlsplit(url).path.split("/") if re.search(r"\d", seg)}


FIELDS = ("input:not([type]), input[type=text], input[type=email], input[type=password], input[type=search], "
          "input[type=tel], input[type=number], textarea")
NAMES = """el => [el.getAttribute('aria-label'), ...[...(el.labels || [])].map((l) => l.innerText), el.placeholder,
                 el.name, el.id].filter(Boolean).map((s) => s.trim().toLowerCase())"""
SIGN_IN = re.compile(r"sign|log|submit|continue|enter|next|\bgo\b", re.I)
# a formless control typed for only when its whole name is a sign-in (not "Next", "Assign", "Audit log")
SIGN_IN_NAME = re.compile(r"\s*(sign\s*(in|on)|log\s*(in|on)|submit|enter)\s*(\W.*)?$", re.I)


def golden_fills(root: Path | None) -> dict[str, str]:
    """{field label (lower case): the text a golden path types into it}, first task by file name first: a sign-in that
    checks its password (one build) opens to the text the tasks type, as it opens to an agent given the task."""
    out: dict[str, str] = {}
    for f in sorted((root / "clone" / "tasks").glob("*.json")) if root else []:
        try:
            steps = json.loads(f.read_text()).get("golden") or []
        except (OSError, ValueError, AttributeError):
            continue
        for st in steps:
            if isinstance(st, dict) and isinstance(st.get("fill"), str) and isinstance(st.get("text"), str) and st["text"]:
                out.setdefault(st["fill"].strip().lower(), st["text"])
    return out


# the sign-in pages this walk typed into (reach types the tasks' own text into a sign-in, as an agent does)
SIGN_INS: set[str] = set()
# the walk's per-URL edges (_explore's vis_edges), read by _check's visibility class (a module list like
# SIGN_INS, so the walk function's signature stays as callers and test doubles know it)
VIS_EDGES: list[tuple] = []


def fill_form(page, form, fills: dict[str, str] | None = None) -> None:
    """Type into a form's visible text fields, as an agent types into a sign-in form (an earlier build put a second
    site behind one, and reach, which never typed, could not end GREEN): a field a golden path fills by the same label
    gets that text, any other empty field `reach`. A form holding a password field is noted in SIGN_INS. Returns True
    when it was such a sign-in (the click after it may need the typing: the visibility class's gated edges)."""
    signin = False
    try:
        if form.locator("input[type=password]").count():
            SIGN_INS.add(norm(page.url))
            signin = True
    except Exception:  # noqa: BLE001 - re-rendered away: nothing to note
        pass
    for f in form.locator(FIELDS).all():
        try:
            if not f.is_visible():
                continue
            known = next((fills[n] for n in f.evaluate(NAMES) if n in (fills or {})), None)
            if known is not None and f.input_value() != known:
                f.fill(known)
            elif known is None and not f.input_value():
                f.fill("reach")
        except Exception:  # noqa: BLE001 - a field that re-renders away is left as it is
            continue
    return signin


def has_password(page) -> bool:
    try:
        return any(f.is_visible() for f in page.locator("input[type=password]").all())
    except Exception:  # noqa: BLE001 - a page mid-navigation has no field yet
        return False


def sign_in(page, fills: dict[str, str] | None = None, typed: bool = True) -> bool:
    """Fill the form around the visible password field (fill_form; not with typed=False) and click its sign-in button
    (the first whose text reads sign/log/submit/continue/next, else its first button; Enter when it has none). True
    when no password field shows after: the sign-in went through."""
    try:
        pw = next(f for f in page.locator("input[type=password]").all() if f.is_visible())
        form = pw.locator("xpath=ancestor::form[1]")
        scope = form if form.count() else page.locator("body")
        if typed:
            fill_form(page, scope, fills)
        buttons = [b for b in scope.locator("button, input[type=submit], [role=button]").all() if b.is_visible()]
        name = lambda b: b.inner_text() or b.get_attribute("value") or b.get_attribute("aria-label") or ""  # noqa: E731
        go = next((b for b in buttons if SIGN_IN.search(name(b))), buttons[0] if buttons else None)
        if go is None:
            pw.press("Enter")
        else:
            go.click(timeout=1000, no_wait_after=True)
        try:
            page.wait_for_load_state("networkidle", timeout=3000)
        except Exception:  # noqa: BLE001 - a polling page never idles
            pass
        page.wait_for_timeout(250)
    except Exception:  # noqa: BLE001 - no password field after all, or its button is covered
        return False
    return not has_password(page)


def fill_sign_in(page, sel: str, fills: dict[str, str] | None = None) -> bool:
    """A sign-in built without a <form>. When the control is a sign-in button and a password
    field shows, the fields of the smallest box holding both get text, as sign_in types them; a page's other fields (a
    live search) never do."""
    try:
        loc = page.locator(sel)
        name = loc.inner_text(timeout=500) or loc.get_attribute("value") or loc.get_attribute("aria-label") or ""
        if SIGN_IN_NAME.match(name) and has_password(page) and page.evaluate(SCOPE, sel):
            fill_form(page, page.locator("[data-reach-scope]"), fills)
            SIGN_INS.add(norm(page.url))
            return True
    except Exception:  # noqa: BLE001 - re-rendered away: clicked as it is
        pass
    return False


def visit(page, url: str, fills: dict[str, str] | None = None, log: list[str] | None = None) -> None:
    """goto, and when the page sends the visitor to a sign-in page instead (a page that the reset signs the visitor
    out of), sign in there and open the page again."""
    goto(page, url)
    if norm(page.url) != norm(url) and has_password(page):
        at = norm(page.url)
        ok = sign_in(page, fills)
        if log is not None:
            log.append(f"sign-in: {norm(url)} sent to the sign-in at {at}: {'signed in' if ok else 'sign-in FAILED'}")
        goto(page, url)


def crawl(base: str, routes: list[str] = (), fills: dict[str, str] | None = None,
          log: list[str] | None = None, inview: set[str] | None = None,
          below: dict[str, tuple[str, int]] | None = None, decoys: dict[str, set] | None = None,
          wall_s: float = WALL_S, states: list[dict] | None = None) -> set[str]:
    """A worklist links every patient: following fifteen copies of one page would spend the page budget before the
    seeded patient's deeper screens. So a page is queued when it is the first or second of its route shape, or when
    it carries an id a listed screen uses (the seeded record), and the next page explored is the first queued one of
    the listed screens first, a route shape not explored yet before a record's twin of one that was (rank; first-in-first-out once spent the 40 pages on other records' tabs and never
    opened the one page that led to a form); every page a click lands on still counts as reached. `log` gets
    one line per page; `inview` gets each route shape reached from / through controls above the fold as loaded only
    (a form's count as in view): a page opened from below the fold and its tabs back to itself do not count; `below`
    gets, per route shape first opened from below the fold, the page and the control's y that opened it. `states`
    gets each explored page's text and each one-click child's (a click that changed the text while the URL
    stayed: kind "dialog" when an overlay opened, else "tab"), marked `agent` when an agent reaches it from / by
    clicks on controls and rows on the first 1280x720 screen (built.py rates those)."""
    from playwright.sync_api import sync_playwright  # noqa: PLC0415
    log = [] if log is None else log
    inview, edges, agent_edges = (set() if inview is None else inview), set(), set()
    states = [] if states is None else states
    below = {} if below is None else below
    seen, queue = {norm(base + "/")}, [base + "/"]
    wanted = set().union(*[ids(r) for r in routes] or [set()])
    shapes: dict[str, int] = {}
    done: dict[str, int] = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.set_default_timeout(1500)
        try:
            _explore(base, page, seen, queue, wanted, shapes, done, fills, log, [base + r for r in routes], edges,
                     below, decoys, time.time() + wall_s, states, agent_edges, None, VIS_EDGES)
        except Exception as e:  # noqa: BLE001 - what was reached so far still counts, and the log says why it stopped
            log.append(f"walk stopped: {type(e).__name__}: {str(e).splitlines()[0][:160] if str(e) else ''}")
        browser.close()
    todo = [shape(base + "/")]
    while todo:  # by route shape: a record's twin opened in view stands in for one the page budget left unexplored
        if (at := todo.pop()) not in inview:
            inview.add(at)
            todo += [b for a, b in edges if a == at]
    agent, todo = set(), [shape(base + "/")]
    while todo:  # the route shapes an agent clicks to from /, through in-view controls only
        if (at := todo.pop()) not in agent:
            agent.add(at)
            todo += [b for a, b in agent_edges if a == at]
    for st in states:
        st["agent"] = st["shape"] in agent and st.pop("via_agent", True)
    grew = True
    while grew:  # a screen opened in view from a hidden page is hidden by that page's below-the-fold control
        grew = False
        for a, b in edges:
            if a in below and b not in below and b not in inview:
                below[b], grew = below[a], True
    if queue and not any(ln.startswith(PARTIAL) for ln in log):
        log.append(f"page limit: MAX_PAGES={MAX_PAGES} pages explored; {len(queue)} queued page(s) never opened, so "
                   f"links only they carry were not followed: " + ", ".join(norm(u) for u in queue))  # all of them
    reset(base)
    return seen


# the visibility class of each listed screen, from ONE per-URL search from / over the walk's edges, each annotated
# below the fold or not. A screen is `visible` when a path reaches it through controls an agent sees on the first
# screen (the brief's 1280x720 viewport, as loaded); else `below the fold` when it needs a control below it. It is per
# URL, not per route shape: a link below the fold on one record's page and above it on another's is not visible.
PARTS = ("fold",)
CLASS = {"fold": "below the fold"}
STEP = re.compile(r"^\s*\d+\.\s*t=[^·]*·\s*(s\d{3})\s*·")


def _ok(e, allow) -> bool:
    _, _, hidden, k, gate = e[:5]
    return not hidden or "fold" in allow


def reach_set(start: str, edges, allow=()) -> set[str]:
    """The URLs a path from start reaches over edges (a, b, below the fold, row place, gated, ...) that `allow`
    permits."""
    out: dict[str, list[str]] = {}
    for e in edges:
        if _ok(e, allow):
            out.setdefault(e[0], []).append(e[1])
    seen, todo = {start}, [start]
    while todo:
        for b in out.get(todo.pop(), ()):
            if b not in seen:
                seen.add(b)
                todo.append(b)
    return seen


def _hits(route: str, urls: set[str]) -> bool:
    k = route_key("http://x" + route)
    return norm("http://x" + route) in urls or any(route_key("http://x" + u) == k for u in urls)


def _subsets():
    from itertools import combinations  # noqa: PLC0415
    return [()] + [c for n in (1, 2, 3) for c in combinations(PARTS, n)]


# Words too common in an interface to place one control by: a label made only of these (or of one word) matches only a
# recorded item whose whole text is that label, never loosely, so a stray "New" or "Save" on the screen never tells a
# builder to move an entry.
COMMON_UI = frozenset("""a add all an and apply back cancel close continue create delete details done edit export filter
for go help home in info list menu more new next no of ok on open or print refresh remove reset save search see select
send settings show submit the to update upload view yes""".split())
FOLD_Y = 720  # the first screen's height (a sanity bound: packet frames are 1280x720, so the "as loaded" test decides)
LOOSE_EXTRA = 2  # a loose match: the recorded item holds at most this many words beyond the label's
LOADED_S = 0.5  # without readable frames, only a frame this close to a visit's start shows the screen as loaded
VISIT_PAD = 1.0  # a frame this far outside a seen_in interval still belongs to that visit (interval ends are rounded)
STRIP_Y = 120  # the top strip (app bar, header) compared with the visit's opening frame
STRIP_TOL = 4.0  # mean grey difference (0-255) above which the top strip differs: scrolled or another view
SHIFT_MAX = 400  # the vertical scroll searched for, in px; at least 200 px of the frame stay compared
VID_T = re.compile(r"^(?:.*/)?([^/]+)_t(\d+)$")


def _frame_files(root: Path, video: str, cache: dict) -> dict[float, Path]:
    if video not in cache:
        out = {}
        for f in (root / "clone" / "frames" / video).glob(f"{video}_t*.jpg"):
            m = re.search(r"_t(\d+)\.jpg$", f.name)
            if m:
                out[int(m.group(1)) / 10] = f
        cache[video] = out
    return cache[video]


def same_view(a: Path, b: Path) -> bool | None:
    """Whether frame b shows the page the way frame a does, unscrolled: the top strip (y 0-STRIP_Y) matches, and no
    upward shift of b's content (0-SHIFT_MAX px, the page scrolled down, even under a header that stays put) fits a
    better than none. None when either image cannot be read."""
    try:
        import numpy as np  # noqa: PLC0415
        from PIL import Image  # noqa: PLC0415
        A, B = (np.asarray(Image.open(x).convert("L").resize((160, 360)), dtype=np.float32) for x in (a, b))
    except Exception:  # noqa: BLE001
        return None
    h = STRIP_Y // 2
    if float(np.abs(A[:h] - B[:h]).mean()) > STRIP_TOL:
        return False
    diffs = [float(np.abs(B[h:360 - dy] - A[h + dy:]).mean()) for dy in range(SHIFT_MAX // 2)]
    return min(range(len(diffs)), key=diffs.__getitem__) <= 1  # the best fit is no shift (2 px of resampling slack)


def as_loaded(root: Path, pk: dict, frame: str, cache: dict | None = None) -> bool:
    """Whether a packet frame shows its screen as loaded, before any scroll. The visit is the packet's seen_in
    interval of the frame's video that holds the frame's time; its opening frame is the first frame file of that visit
    (clone/frames/<video>/). The frame shows the screen as loaded when it is that opening frame, or when its pixels
    match it (same_view: same top strip and no vertical shift). Without readable frames, only a frame within LOADED_S
    of the visit's start counts. A frame of no visit never counts."""
    cache = {} if cache is None else cache
    m = VID_T.match(str(frame or ""))
    if not m:
        return False
    video, t = m.group(1), int(m.group(2)) / 10
    starts = [float(s) for s, e in (pk.get("seen_in") or {}).get(video) or []
              if float(s) - VISIT_PAD <= t <= float(e) + VISIT_PAD]
    if not starts:
        return False
    s = max(starts)
    files = _frame_files(root, video, cache)
    opening = min((x for x in files if s - VISIT_PAD <= x <= t), default=None)
    if opening == t:
        return True
    same = same_view(files[opening], files[t]) if opening is not None and t in files else None
    return abs(t - s) <= LOADED_S if same is None else same


def recorded_fold(root: Path | None, sid: str, label: str, preds: list[str] | None = None) -> tuple[str, int | None]:
    """Where the recording shows the control that opens `sid`, by its label, on its screen as loaded: ("above", y)
    when a recorded ui item of the entry's screen matches it at y < FOLD_Y on a frame that shows that screen as loaded
    (as_loaded: the visit's opening frame, or one with the same top strip and no scroll; y = the smallest such top),
    ("later", None) when it matches only on scrolled or later views, or lower, ("none", None) when nothing matches or
    there is no label. The entry's screen is each screen the steps show just before `sid` opens
    (clone/private/steps/*.md); only when the steps give none, each listed screen of the page holding the clone's
    control (`preds`). A match: every word of the label occurs in one recorded ui item (kind "ui", never data) of at
    most LOOSE_EXTRA words more, in any order (a built label may word the recorded one a little differently, so the exact
    phrase misses); case and punctuation are dropped, digits only when the label has none ("Step 2" never matches
    "Step 1"). A label of one word, or of COMMON_UI words only, matches only an item whose whole text is that label.
    A match on a scrolled frame never counts as above: the user scrolled to it."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from built import norm as tnorm  # noqa: PLC0415
    digits = bool(re.search(r"\d", tnorm(label)))
    words = lambda x: (tnorm(x) if digits else re.sub(r"\d+", " ", tnorm(x))).split()  # noqa: E731
    lab = words(label)
    if root is None or len(" ".join(lab)) < 3:
        return ("none", None)
    loose = len(set(lab)) >= 2 and any(w not in COMMON_UI for w in lab)
    found: list[str] = []
    for f in sorted((root / "clone" / "private" / "steps").glob("*.md")):
        prev = None
        for ln in f.read_text(errors="replace").splitlines():
            m = STEP.match(ln)
            if not m:
                continue
            if m.group(1) == sid and prev and prev != sid and prev not in found:
                found.append(prev)
            prev = m.group(1)
    ys: list[int] = []
    later = False
    cache: dict = {}
    for p in found or list(dict.fromkeys(preds or [])):
        try:
            pk = json.loads((root / "clone" / "private" / "packets" / p / "packet.json").read_text())
        except (OSError, ValueError):
            continue
        for c in pk.get("checklist") or []:
            if not (isinstance(c, dict) and isinstance(c.get("text"), str) and c.get("kind") == "ui"):
                continue
            w = words(c["text"])
            if not ((set(lab) <= set(w) and len(w) <= len(lab) + LOOSE_EXTRA) if loose else w == lab):
                continue
            box = c.get("box") or []
            y = box[1] if len(box) > 1 and isinstance(box[1], (int, float)) else None
            if y is not None and y < FOLD_Y and as_loaded(root, pk, c.get("frame"), cache):
                ys.append(int(y))
            else:
                later = True
    if ys:
        return ("above", min(ys))
    return ("later", None) if later else ("none", None)


def visibility(rows: list[tuple[str, str]], types: dict[str, dict], edges: list[tuple], start: str = "/",
               redirects: dict[str, dict] | None = None, typed_only=(), root: Path | None = None,
               dialogs: set[str] = frozenset()) -> dict:
    """The visibility class: {"screens": {sid: {"class", "needs", "route"[, "entry"]}}, "fix_first": [...]} from the walk's edges
    (page, page opened, below the fold, row place, y, label, typed at a sign-in). Fix first ranks the not-visible
    listed screens (one entry per route) by how many recorded types their one merged fix makes visible: the fold part
    clears the entries into the screen. Ties: a workflow type first, then the fewest parts. Only recording-faithful
    remedies; a fold part whose entry the recording itself does not show above the fold is WARN, and a screen
    whose fix is nothing but such a fold part is never Fix first."""
    redirects = redirects or {}
    gates = {norm("http://x" + u) if "://" not in u else norm(u) for u in typed_only}
    gate_keys = {route_key("http://x" + u) for u in gates}
    E = [(a, b, h, k, bool(t) and (a in gates or route_key("http://x" + a) in gate_keys), y, lab)
         for a, b, h, k, y, lab, t in edges]
    sets = {S: reach_set(start, E, S) for S in _subsets()}
    tof = {sid: t for t, v in types.items() for sid in v["screens"]}
    out: dict[str, dict] = {}
    for sid, r in rows:
        if sid in dialogs:
            continue
        needs = next((list(S) for S in _subsets() if _hits(r, sets[S])), None)
        cls = "unreached" if needs is None else "visible" if not needs else \
            CLASS["fold"]
        out[sid] = {"class": cls, "needs": needs or [], "route": r}
    visible_types = {t for t, v in types.items() if any(out.get(s, {}).get("class") == "visible" for s in v["screens"])}

    def entry_of(r: str):  # the hidden control into the route, on a page a click reaches if any (smallest y)
        k = route_key("http://x" + r)
        into = [e for e in E if route_key("http://x" + e[1]) == k and e[2]]
        return min(into, key=lambda e: (e[0] not in sets[("fold",)],
                                        e[5] if isinstance(e[5], int) else 10 ** 6), default=None)
    groups: dict[str, list[str]] = {}
    for sid, v in out.items():
        if v["class"] != "visible":
            groups.setdefault(route_key("http://x" + v["route"]), []).append(sid)
    sign_in_of = {}  # listed route -> the sign-in route its direct render was sent to
    for r0, d in redirects.items():
        if isinstance(d, dict) and d.get("sign_in"):
            sign_in_of[route_key("http://x" + r0)] = route_key("http://x" + d["to"])
    items = []
    for rk, sids in groups.items():
        r = out[sids[0]]["route"]
        needs = list(dict.fromkeys(x for s in sids for x in out[s]["needs"]))
        needs = [x for x in PARTS if x in needs]
        behind = sorted({tof[s] for s, v in out.items() if s in tof and tof[s] not in visible_types
                         and sign_in_of.get(route_key("http://x" + v["route"])) == rk})
        if not needs and not behind:
            continue  # unreached and nothing sent to it: the build-it lines cover it
        parts, fold = [], None
        F = list(E)
        if "fold" in needs:
            ent = entry_of(r)
            if ent is not None:
                status, ry = recorded_fold(root, sids[0], ent[6] or "",
                                           [s for s, rr in rows if route_key("http://x" + rr) ==
                                            route_key("http://x" + ent[0])])
                fold = {"page": ent[0], "y": ent[5], "label": ent[6], "recorded": status, "recorded_y": ry}
                parts.append("fold")
            F = [(a, b, False if route_key("http://x" + b) == rk else h, k, g, y, lab) for a, b, h, k, g, y, lab in F]
        now = reach_set(start, F)
        made = {t for t, v in types.items() if t not in visible_types and any(
            s in out and _hits(out[s]["route"], now) for s in v["screens"])}
        made |= set(behind)
        own = {tof[s] for s in sids if s in tof}
        if not made:
            made = own - visible_types  # a chain (its way in needs another fix first): it counts itself
        red = [x for x in parts if x != "fold"] + (["fold"] if fold and fold["recorded"] == "above" else [])
        wf = any(types.get(t, {}).get("workflow") for t in own)
        items.append({"sids": sorted(sids), "route": r, "types": sorted(made), "n": len(made), "parts": parts,
                      "fold": fold, "workflow": bool(wf), "red": bool(red)})
    items.sort(key=lambda x: (-x["n"], not x["workflow"], len(x["parts"]), x["sids"]))
    for it in items:
        it["line"] = fix_line(it)
    return {"screens": out, "fix_first": [it for it in items if it["red"]][:3], "items": items}


# a recorded entry below the fold stays there; the screen is reached faithfully through a control the recording
# shows on load that points at it (a label naming it, the primary button of the form it completes), which a build may
# leave inert when the recording never shows it clicked. Never a move.
ENTRY_HINT = ("if a control the recording shows on the first screen of this page or an earlier one names this screen, "
              "or is the primary button of the form this screen completes, give that control its expected action: "
              "open this screen")


def fold_reason(f: dict) -> str:
    """Why a below-the-fold entry is not moved, and what the builder does instead; one wording for the WARN line and
    the Fix-first line. "later": the recording shows the control only after a scroll, or below the first screen, so
    the clone keeps it there; "none": no frame of the screen as loaded shows the label, so the entry stays unless
    the builder finds one that does (a frame after a scroll never counts). Both add ENTRY_HINT: the way in that
    keeps the recorded entry where it is."""
    if f.get("recorded") == "later":
        return ("the recording shows that control only after a scroll or below the first 720 px of its screen as "
                "loaded: keep it where the recording has it, and give the golden path the scroll step the recording "
                "shows; " + ENTRY_HINT)
    return ("the recording does not show this label's position as the screen loads: leave the entry where it is unless "
            "a frame of that screen as loaded (its header in place, before any scroll) shows it within the first 720 "
            "px; if the user scrolls to it, keep it and give the golden path a scroll step; " + ENTRY_HINT)


def fix_line(it: dict) -> str:
    """One recording-faithful remedy for one screen's merged fix: never a row reorder, never an entry the recording
    lacks."""
    do = []
    f = it.get("fold")
    if f and f["recorded"] == "above":
        do.append(f"move the recorded entry above the fold: the recording shows its control"
                  f"{' (' + repr(f['label'][:40]) + ')' if f.get('label') else ''} at y≈{f['recorded_y']} on its screen as "
                  f"loaded (before any scroll), the clone at y={f['y']} on {f['page']}, below the first 720 px")
    elif f:
        do.append(f"(WARN: its control at y={f['y']} on {f['page']} sits below the fold, and {fold_reason(f)})")
    return (f"{'RED' if it['red'] else 'WARN'} {', '.join(it['sids'])} at {it['route']}: one fix makes {it['n']} recorded "
            f"type(s) visible ({', '.join(it['types']) or '-'}): " + "; ".join(do))


RENDER_S = 150  # seconds for the direct render of the listed routes
RENDER_FRAC = 0.3  # the render runs inside the walk's wall time (at most this share), never on top of it
ROUTE_S = 15  # a route's reset and visit; none starts with less than this left
# what a form draws that innerText leaves out (placeholders, typed values, <input type=button> labels)
FORM_TEXT = """() => [...document.querySelectorAll('input:not([type=hidden]):not([type=password]), textarea')]
  .map(f => [f.placeholder || '', ['button', 'submit', 'reset'].includes(f.type) ? f.value : ''].join(' ')).join(' ')"""


def render_listed(base: str, rows: list[tuple[str, str]], fills: dict[str, str] | None = None,
                  log: list[str] | None = None, wall_s: float = RENDER_S,
                  redirects: dict[str, dict] | None = None) -> tuple[list[dict], dict[str, str]]:
    """Open each listed route directly after a reset (signing in when a page sends a signed-out visitor to a
    sign-in page) and keep its page text as a state, so built.py rates what every listed screen draws even when the
    click walk ran out of time (an unexplored tab would otherwise read only as a WARN). Whether a click reaches the
    route is still the walk's test. Returns (states, {sid: the text its listed
    route drew}); a route that ends on another URL is judged by what that URL draws (a redirect is no pass).
    `redirects` gets {listed route (norm): {"to": the page it ended on, "sign_in": that page shows a password field}}
    (a route sent to a sign-in counts toward that sign-in's entry in the Fix-first ranking)."""
    log = [] if log is None else log
    redirects = {} if redirects is None else redirects
    states: list[dict] = []
    done: dict[str, str] = {}
    by_route: dict[str, list[str]] = {}
    for sid, route in rows:
        by_route.setdefault(route, []).append(sid)
    until = time.time() + wall_s
    try:
        _render(base, by_route, fills, log, wall_s, until, states, done, redirects)
    except Exception as e:  # noqa: BLE001 - no browser means no render; the walk still runs and checks
        log.append(f"render: skipped ({type(e).__name__})")
    try:
        reset(base)
    except Exception:  # noqa: BLE001 - the walk resets again before it starts
        pass
    return states, done


def _render(base, by_route, fills, log, wall_s, until, states, done, redirects=None) -> None:
    from playwright.sync_api import sync_playwright  # noqa: PLC0415
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.set_default_timeout(3000)
        for k, (route, sids) in enumerate(by_route.items()):
            if time.time() > until - ROUTE_S:
                log.append(f"render: time limit ({wall_s:.0f}s), {len(by_route) - k} route(s) left")
                break
            url = base + route
            try:
                reset(base)
                visit(page, url, fills, log)
                if norm(page.url) != norm(url):
                    log.append(f"render: {norm(url)} opened {norm(page.url)}: judged by what that page draws")
                    if redirects is not None:
                        redirects[norm(url)] = {"to": norm(page.url), "sign_in": has_password(page)}
                text = ((page.evaluate(BODY_TEXT) or "") + "\n" + (page.evaluate(FORM_TEXT) or ""))[:TEXT_CAP]
            except Exception as e:  # noqa: BLE001 - one broken route never stops the others
                log.append(f"render: {norm(url)} failed: {type(e).__name__}")
                continue
            # a URL opened directly is no click from /: the state feeds the per-screen shares only
            states.append({"shape": shape(page.url), "text": text, "kind": "page", "agent": False, "direct": True})
            done.update({sid: text for sid in sids})
        browser.close()


# nav items with different names that all open one URL (Reporting, Schedule, Referrals... all href="/"):
# an agent sent to Referrals clicks it, lands on the worklist and is lost. Home-like names may share the start page, and
# so may a logo (an image, a brand class, or the page title's words) and a back link. This only finds candidates: an
# in-page tab can carry its record's href and draw its own panel on click, so same_screen clicks each name to confirm.
NAV_LINKS = ("nav a[href], header a[href], [role=navigation] a[href], [role=menubar] a[href], "
             "[role=tablist] a[href]")
NAV_JS = r"""const navName = a => (a.innerText || a.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ');
  const navLinks = () => [...document.querySelectorAll('%s')].filter(a => {
    const raw = a.getAttribute('href') || '', r = a.getBoundingClientRect();
    return raw && raw !== '#' && !raw.startsWith('javascript:') && r.width && r.height;
  });""" % NAV_LINKS
DECOYS = r"""() => {
  %s
  const out = {}, title = (document.title || '').toLowerCase();
  for (const a of navLinks()) {
    const name = navName(a);
    if (!name || name.length > 40 || /^(home|main|dashboard|start)$/i.test(name)) continue;
    if (/^(back|return)\b|^[←‹<]/i.test(name) || a.querySelector('img, svg') ||
        /logo|brand/i.test((a.getAttribute('class') || '') + ' ' + a.id) || title.includes(name.toLowerCase()))
      continue;
    (out[a.href] = out[a.href] || []).includes(name) || out[a.href].push(name);
  }
  return Object.fromEntries(Object.entries(out).filter(([, v]) => v.length >= 3));
}""" % NAV_JS
# marks the first nav link with this name for page.click: a real click, hit-tested like an agent's
TAG_NAV = r"""(name) => {
  %s
  document.querySelectorAll('[data-decoy]').forEach(e => e.removeAttribute('data-decoy'));
  const a = navLinks().find(x => navName(x) === name);
  if (a) a.setAttribute('data-decoy', '1');
  return !!a;
}""" % NAV_JS


def same_screen(page, url: str, names, fills: dict[str, str] | None = None, log: list[str] | None = None) -> set[str]:
    """The names, of nav items sharing one href on url, whose click (each from a fresh load of url) lands on one and the
    same screen: the URL and the visible text (digits aside: a clock). A tab that draws its own panel lands
    elsewhere."""
    by: dict[tuple[str, str], set[str]] = {}
    for name in sorted(names):
        try:
            visit(page, url, fills, log)
            if not page.evaluate(TAG_NAV, name):
                continue
            page.click("[data-decoy]", timeout=1000, no_wait_after=True)
            page.wait_for_timeout(250)
            try:
                page.wait_for_load_state("networkidle", timeout=2000)
            except Exception:  # noqa: BLE001 - a polling page never idles
                pass
            text = re.sub(r"\d+", "#", page.evaluate("() => document.body ? document.body.innerText : ''"))
            by.setdefault((norm(page.url), text), set()).add(name)
        except Exception:  # noqa: BLE001 - covered or re-rendered away: not judged
            continue
    return max(by.values(), key=len, default=set())


# what a click opened, for telling a list from a menu: where it went, or which kinds of element the page
# shows after an in-page change (one record's card looks like the next one's; a different panel does not)
SKELETON = """() => { const s = new Set();
  // a spinner or toast that comes and goes is no view of its own
  const away = '[role=status], [role=alert], [role=progressbar], [aria-live], [aria-busy=true]';
  for (const e of document.body ? document.body.querySelectorAll('*') : [])
    if (e.getClientRects().length && !e.closest(away))
      s.add(e.tagName + '.' + (e.classList[0] || '').replace(/\\d+/g, '#'));
  return [...s].sort().join(' '); }"""
# a click that failed because a backdrop over the whole viewport took it (an overlay Escape does not close): what
# lies under the click point covers 90% of the viewport and does not hold the control (a toast in
# a corner is no backdrop, and once it fades the next control clicks)
BACKDROP = """(sel) => { const t = document.querySelector(sel); if (!t) return false;
  const r = t.getBoundingClientRect(), x = Math.min(Math.max(r.left + r.width / 2, 0), innerWidth - 1),
        y = Math.min(Math.max(r.top + r.height / 2, 0), innerHeight - 1);
  for (let a = document.elementFromPoint(x, y); a && a !== document.body && a !== document.documentElement;
       a = a.parentElement) {
    if (a.contains(t)) return false;
    if (getComputedStyle(a).pointerEvents === 'none') continue;  // a click-through layer takes no click
    const b = a.getBoundingClientRect();
    if (b.width >= innerWidth * 0.9 && b.height >= innerHeight * 0.9) return true;
  }
  return false; }"""
STALE = 3  # alike controls in a row that opened nothing new end a long list, or a kind's later groups
BIG_GROUP = 8  # a group of up to this many alike controls (a menu, a short queue, an actions rail) is clicked whole
LINE_NEW = 12  # in-page changes a line's new-label members count as new, whatever they show (no tab strip has more)


def _outcome(page, url: str, strip: bool, pre: str):
    """What a group member's click opened: a route shape, nothing (the page text did not change), an in-page view, or
    None: always new, for an in-page change by a member of a tab strip (a tab never ends the strip)."""
    if norm(page.url) != norm(url):
        return "go " + route_key(page.url)
    if page.evaluate(BODY_TEXT) == pre:
        return "in nothing"  # an inert grid cell or tile
    return None if strip else "in " + page.evaluate(SKELETON)


def _nth(sigs: list[str], sig: str, occ: int) -> int:
    """Index of the occ-th control with this signature, -1 when there are fewer."""
    hits = [k for k, x in enumerate(sigs) if x == sig]
    return hits[occ] if occ < len(hits) else -1


def _open(base, page, url, i, psig, occ, fills, log):
    """From a fresh load (scroll at the top): the revealing click again, the parent found by its signature. Returns the
    controls it added as [(k, href, in_form, low, y, sig, occurrence)], else None (the click now leaves the page or is gone)."""
    reset(base)
    visit(page, url, fills, log)
    page.evaluate("() => scrollTo(0, 0)")
    page.evaluate(CANDIDATES)
    j = _nth(page.evaluate(SIGS, "data-reach"), psig, occ)  # rows differing only in digits
    if j < 0:
        return None
    page.evaluate(CANDIDATES, "data-pre")
    page.evaluate("(j) => document.querySelector(`[data-reach='${j}']`).setAttribute('data-reach-parent', '1')", j)
    page.click(f"[data-reach='{j}']", timeout=1000, no_wait_after=True)
    page.wait_for_timeout(250)
    if norm(page.url) != norm(url):
        return None
    kids = page.evaluate(CANDIDATES, "data-reach2")
    ks = page.evaluate(SIGS, "data-reach2")
    return [(*kids[k][:5], ks[k], ks[:k].count(ks[k])) for k in page.evaluate(NEW_KIDS) if k < len(kids)]


def _press(page, url, parent, kid, fills, landed, states, agent_edges) -> bool:
    """Clicks a revealed control on the live revealed state (its form's fields, or a formless sign-in's, typed first)
    and records where it lands. False when the click did not go through."""
    k, _, k_form, k_low, k_y = kid[:5]
    hidden = parent[2] or (k_low and not k_form)
    sel = f"[data-reach2='{k}']"
    try:
        if k_form:
            typed = fill_form(page, page.locator(sel).locator("xpath=ancestor::form[1]"), fills)
        else:
            typed = fill_sign_in(page, sel, fills)
        before = page.evaluate(BODY_TEXT)
        page.click(sel, timeout=1000, no_wait_after=True)
        page.wait_for_timeout(250)
    except Exception:  # noqa: BLE001 - covered or re-rendered away: not reachable this way
        return False
    landed.append((page.url, hidden, parent[3] if parent[2] else k_y, None,  # the y an agent must reach
                   _said(parent[1]) if parent[2] else _said(kid[5]), typed))
    if not hidden:
        agent_edges.add((shape(url), shape(page.url)))
    if norm(page.url) == norm(url):
        try:
            now_text = page.evaluate(BODY_TEXT)
            if now_text != before:
                states.append({"shape": shape(url), "kind": "dialog" if page.evaluate(DIALOG) else "tab",
                               "text": now_text[:TEXT_CAP], "via_agent": not hidden})
        except Exception:  # noqa: BLE001 - re-rendered mid-read: this child is not recorded
            pass
    page.keyboard.press("Escape")
    return True


def _reveal(base, page, url, parents, fills, log, landed, states, agent_edges, until, tried, budget) -> None:
    """Follows the controls each in-place click revealed (a summary card's button, a menu's item), read in a replay
    from a fresh load: a link by its href, any other control by a click, once per (route shape, revealing control,
    revealed control). First one replay per revealing click (its first revealed control clicked live), then the rest,
    so one busy panel cannot spend the page's REVEAL_CLICKS replays or REVEAL_S seconds before a card's button.
    Rows a click reveals are left to the page that lists them."""
    t0, n, later, cost = time.time(), [0], [], [0.0]

    def spent() -> bool:  # the next replay must fit, at its measured cost, in the page's and the walk's budgets
        nxt = time.time() + cost[0] / max(n[0], 1)
        return n[0] >= REVEAL_CLICKS or nxt > until or nxt - t0 > min(REVEAL_S, budget[0])

    def opened(parent) -> list:
        n[0] += 1
        t = time.time()
        try:
            return _open(base, page, url, parent[0], parent[1], parent[5], fills, log) or []
        except Exception:  # noqa: BLE001 - covered or re-rendered away
            return []
        finally:
            cost[0] += time.time() - t
    for parent in parents:
        if spent():
            break
        if (shape(url), parent[1], parent[5]) in tried:  # replayed on a page of this shape already
            continue
        tried.add((shape(url), parent[1], parent[5]))
        live = True
        for kid in opened(parent):
            key = (shape(url), parent[1], parent[5], kid[5], kid[6])
            if key in tried or kid[5].split("|")[0] in ("tr", "li", "td"):
                continue
            if kid[1]:  # a revealed link goes where its href says
                tried.add(key)
                hidden = parent[2] or (kid[3] and not kid[2])
                landed.append((kid[1], hidden, parent[3] if parent[2] else kid[4], None,
                               _said(parent[1]) if parent[2] else _said(kid[5]), False))
                if not hidden:
                    agent_edges.add((shape(url), shape(kid[1])))
            elif live:
                live = False
                if _press(page, url, parent, kid, fills, landed, states, agent_edges):
                    tried.add(key)  # only a click that went through uses up the control
            else:
                later.append((parent, kid, key))
    for parent, kid, key in later:
        if spent():
            break
        if key in tried:
            continue
        hit = [x for x in opened(parent) if x[5:7] == kid[5:7]]
        if hit and _press(page, url, parent, hit[0], fills, landed, states, agent_edges):
            tried.add(key)
    budget[0] -= time.time() - t0
    if n[0]:
        log.append(f"page {norm(url)}: {n[0]} reveal replay(s)")


def _explore(base, page, seen, queue, wanted, shapes, done, fills, log, routes, edges, below=None,
             decoys=None, until: float = float("inf"), states=None, agent_edges=None, row_edges=None,
             vis_edges=None) -> None:
    """row_edges gets (page, URL a control on it opened, the row place it needed): a record list's row place
    (ROWS) when the first rows of that list open pages of the same route shape, else -1 (no row needed).
    vis_edges gets one edge per control that opened a page: (page, page it opened, below the fold, row place, y,
    the control's label, typed at a sign-in first), the per-URL graph the visibility class searches."""
    below = {} if below is None else below
    states = [] if states is None else states
    agent_edges = set() if agent_edges is None else agent_edges
    decoys = {} if decoys is None else decoys
    explored, judged, tried, nfail = 0, set(), set(), 0
    budget = [(until - time.time()) / 4]  # reveals spend at most a quarter of the wall time, counted in seconds
    while queue and explored < MAX_PAGES:
        if time.time() > until:
            log.append(f"time limit: stopped after {explored} page(s); {len(queue)} queued page(s) not walked")
            return
        k = min(range(len(queue)), key=lambda j: rank(queue[j], j, routes, seen, done))
        url = queue.pop(k)
        done[shape(url)] = done.get(shape(url), 0) + 1
        explored += 1
        reset(base)
        try:
            visit(page, url, fills, log)
            shared = page.evaluate(DECOYS)
            cands = page.evaluate(CANDIDATES)
            rows0 = page.evaluate(ROWS, "data-reach")
            text0 = page.evaluate(BODY_TEXT)
            states.append({"shape": shape(url), "kind": "page", "text": text0[:TEXT_CAP]})
        except Exception as e:  # noqa: BLE001 - a page that fails to load reaches nothing
            log.append(f"page {explored} {norm(url)}: did not open ({type(e).__name__})")
            nfail += 1
            if why := lost(base, page, nfail):
                log.append(f"{LOST} stopped after {explored - nfail} page(s); {why}; {len(queue) + nfail} page(s) "
                           "not walked")
                return
            continue
        nfail = 0
        labs = page.evaluate(LABS, "data-reach")
        keys0 = page.evaluate(SIGS, "data-reach")

        def opener(i: int) -> str:  # the words (else the icon's name) an agent reads on control i
            return (_said(keys0[i]) if i < len(keys0) else "") or (labs[i] if i < len(labs) else "")
        landed = [(h, low and not form, y, rows0[i] if i < len(rows0) else None, opener(i), False)
                  for i, h, form, low, y, _r in cands if h]
        agent_edges.update((shape(url), shape(h)) for _, h, form, low, y, row in cands
                           if h and (not low or form))
        failed: dict[str, int] = {}
        parents: list[tuple] = []  # a click that changed the page in place: (i, its key, low, y, row, occurrence)
        # each control is found by its key and occurrence as first tagged: a re-render (a "recent" strip the click
        # added above the rows) shifts every index after it
        grps = page.evaluate(GROUPS, "data-reach")
        sigs = keys0

        def label(i: int) -> str:  # a member's label: its key's signature and icon name, else its place in the group
            lb = (keys0[i].split("@")[0] if i < len(keys0) else "") + (labs[i] if i < len(labs) else "")
            return lb + f"#{grps[i][2]}" if lb.endswith("|") else lb
        # a later group is a tab strip only when most of its members carry labels no earlier group of its kind
        # showed: a tab strip's labels are new, a worklist row repeats an earlier row's payer, status or assignee
        members: dict[str, tuple] = {}  # group -> (kind, its members' labels), groups in tagging order
        for k2, x in enumerate(grps):
            if x:
                members.setdefault(x[1], (x[0], []))[1].append(label(k2))
        shown_k: dict[str, set] = {}
        mostly_new: dict[str, bool] = {}
        for g2, (kd2, ls) in members.items():
            mostly_new[g2] = 2 * sum(x not in shown_k.get(kd2, ()) for x in ls) > len(ls)
            shown_k.setdefault(kd2, set()).update(ls)
        # pointer groups. A group of up to BIG_GROUP members (a menu, a short mixed queue, an actions rail) is clicked
        # whole; a longer one stops once STALE members in a row opened nothing new for their kind (a list of
        # records: its first rows, as an agent opens them). A later group of a kind (the next row's icons, the next
        # widget's links) is clicked until STALE clicks in a row opened nothing new, counted apart for labels an earlier
        # group showed (one count per kind: row 2's View/Edit/Print end them, a widget's "View all" opening another
        # area does not) and for labels not shown before (one count per place in the group: a column of
        # names ends its own, never a denied row's Appeal icon). Two clicks in a row that a backdrop
        # took end a group
        size = Counter(x[1] for x in grps if x)
        opened: dict[str, set] = {}   # kind -> outcomes its members gave
        stale: dict[str, int] = {}    # group -> members in a row that gave nothing new
        fails: dict[str, int] = {}    # group -> clicks in a row a backdrop took
        strip_n: dict[str, int] = {}  # group -> in-page changes counted new as a tab strip's (LINE_NEW)
        strip_k: dict[str, int] = {}  # kind -> its later groups' in-page changes counted new (rows of 2-4 cells)
        first_g: dict[str, str] = {}  # kind -> its first group
        home: dict[tuple, str] = {}   # (kind, label) -> the group whose click first went through with it
        runs: dict = {}               # kind (shown labels) or (kind, place) (new labels) -> later clicks in a row
        slots, left, cut = 0, 0, 0
        for i, h, in_form, low, y, row in cands:
            grp = grps[i] if i < len(grps) else None
            key = keys0[i] if i < len(keys0) else ""
            if grp:
                kd, g, line = grp[0], grp[1], grp[3]
                later = first_g.setdefault(kd, g) != g
                lb = label(i)
                run = kd if home.get((kd, lb), g) != g else (kd, grp[2])
                if fails.get(g, 0) >= 2 or (size[g] > BIG_GROUP and stale.get(g, 0) >= STALE) or \
                        (later and runs.get(run, 0) >= STALE):
                    cut += 1
                    continue
            if slots >= MAX_CLICKS:
                left += 1
                continue
            slots += 1
            if h or time.time() > until:
                continue
            occ = keys0[:i].count(key)
            rw = rows0[i] if i < len(rows0) else None
            try:
                j = _nth(sigs, key, occ)  # where it sits in the latest tagging
                fresh = None
                if norm(page.url) != norm(url):  # a click left the page: back to it as first tagged (an earlier
                    reset(base)                  # click may have changed what the page lists, and so its indices)
                    visit(page, url, fills, log)
                    fresh = page.evaluate(CANDIDATES)
                elif j < 0 or not page.locator(f"[data-reach='{j}']").count():  # re-rendered: tag it again
                    fresh = page.evaluate(CANDIDATES)
                if fresh is not None:  # what is clicked is what this tagging shows: its own fold, y and form
                    sigs = page.evaluate(SIGS, "data-reach")
                    j = _nth(sigs, key, occ)
                    if j < 0 or j >= len(fresh) or fresh[j][1]:
                        continue
                    _, _, in_form, low, y, row = fresh[j]
                    rw = (page.evaluate(ROWS, "data-reach")[j:j + 1] or [None])[0]
                sel = f"[data-reach='{j}']"
                if in_form:  # a sign-in or search form: its text fields get text first
                    typed = fill_form(page, page.locator(sel).locator("xpath=ancestor::form[1]"), fills)
                else:
                    typed = fill_sign_in(page, sel, fills)
                pre = page.evaluate(BODY_TEXT)
                page.click(sel, timeout=1000, no_wait_after=True)
                page.wait_for_timeout(250)
            except Exception as e:  # noqa: BLE001 - hidden after a re-render, or covered: not reachable this way. The
                failed[type(e).__name__] = failed.get(type(e).__name__, 0) + 1  # log says how many, so a crash is not
                if grp:                                                          # read as "nothing links there"
                    try:
                        behind = page.evaluate(BACKDROP, f"[data-reach='{j}']")
                    except Exception:  # noqa: BLE001 - gone with a re-render: no backdrop
                        behind = False
                    fails[g] = fails.get(g, 0) + 1 if behind else 0
                    stale[g] = stale.get(g, 0) + 1  # a cover that is no backdrop still ends a long list
                continue
            if grp:
                fails[g] = 0
                try:
                    # a line's member with a label no earlier group showed is a tab (a later row's
                    # repeated icons are not), for up to LINE_NEW in-page changes per group
                    strip = line and run != kd and strip_n.get(g, 0) < LINE_NEW and \
                        not (later and (strip_k.get(kd, 0) >= LINE_NEW or (size[g] <= BIG_GROUP and not mostly_new.get(g, True))))
                    out = _outcome(page, url, strip, pre)
                    if out is None:
                        strip_n[g] = strip_n.get(g, 0) + 1
                        if later:
                            strip_k[kd] = strip_k.get(kd, 0) + 1
                except Exception:  # noqa: BLE001 - re-rendered mid-read: no outcome either way
                    out = ""
                if out != "":
                    new = out is None or out not in opened.setdefault(kd, set())
                    if out and new:
                        opened[kd].add(out)
                    stale[g] = 0 if new else stale.get(g, 0) + 1
                    home.setdefault((kd, lb), g)
                    if later:
                        runs[run] = 0 if new else runs.get(run, 0) + 1
            landed.append((page.url, low and not in_form, y, rw, opener(i), typed))  # a long form's submit: not counted
            seen_by_agent = not low or in_form
            if seen_by_agent:
                agent_edges.add((shape(url), shape(page.url)))
            if norm(page.url) == norm(url):  # a tab or dialog this click drew over the page
                try:
                    now_text = page.evaluate(BODY_TEXT)
                    if now_text != text0:
                        kind = "dialog" if page.evaluate(DIALOG) else "tab"
                        states.append({"shape": shape(url), "kind": kind, "text": now_text[:TEXT_CAP],
                                       "via_agent": seen_by_agent})
                        if kind == "dialog":  # what the dialog links to is followed like any link
                            landed += [(h, low and not in_form, y, rw, opener(i), False)
                                       for h in page.evaluate(DIALOG_LINKS)]
                            if seen_by_agent:
                                agent_edges.update((shape(url), shape(h)) for h in page.evaluate(DIALOG_LINKS))
                    # changed by THIS click; a replay finds it as first tagged, from a fresh load
                    if now_text != pre and row < 3 and key and sum(keys0[x] == key and labs[x:x + 1] == labs[i:i + 1]
                                                              for x in range(i)) < 3:  # first 3 of a key and icon name
                        parents.append((i, key, low and not in_form, y, row, occ))
                except Exception:  # noqa: BLE001 - re-rendered mid-read: this child is not recorded
                    pass
            page.keyboard.press("Escape")
        _reveal(base, page, url, parents, fills, log, landed, states, agent_edges, until, tried, budget)
        if cut:
            log.append(f"page {explored} {norm(url)}: {cut} alike control(s) not clicked: alike ones before them opened "
                       "nothing new, or a backdrop took their clicks (a list's further rows, the next rows' icons)")
        if left:
            log.append(f"page {explored} {norm(url)}: {left} control(s) past MAX_CLICKS={MAX_CLICKS} not clicked")
        if failed:
            log.append(f"page {explored} {norm(url)}: {sum(failed.values())} control click(s) failed ("
                       + ", ".join(f"{k} x{v}" for k, v in sorted(failed.items())) + "): what they open is unchecked")
        for href, names in shared.items():  # every page repeats its header: each group is clicked through once
            if (norm(href), frozenset(names)) in judged:
                continue
            judged.add((norm(href), frozenset(names)))
            same = same_screen(page, url, names, fills, log)
            log.append(f"decoy check {norm(url)}: {len(names)} nav items open {norm(href)}, {len(same)} land on one "
                       f"screen")
            if len(same) >= 3:
                decoys.setdefault(norm(href), set()).update(same)
        new = []
        edges.update((shape(url), shape(now)) for now, low, *_ in landed if not low)
        for now, low, y, *_ in landed:
            if low and urlsplit(now).netloc == urlsplit(base).netloc:
                below.setdefault(shape(now), (norm(url), y))
        # a row at FIRST_ROWS or later counts as a row only when its list's first rows open pages of the same
        # route shape (a list of records); a nav item, tab or tile in a longer list never does
        first: dict[str, set] = {}
        for now, _, _, rw, *_ in landed:
            if rw and rw[1] < FIRST_ROWS:
                first.setdefault(rw[0], set()).add(route_key(now))
        need: dict[str, int] = {}
        for now, low, y, rw, lab, typed in landed:
            if urlsplit(now).netloc != urlsplit(base).netloc:
                continue
            k = rw[1] if rw and (rw[1] < FIRST_ROWS or route_key(now) in first.get(rw[0], ())) else -1
            need[norm(now)] = min(need.get(norm(now), k), k)
            if vis_edges is not None and norm(now) != norm(url):
                vis_edges.append((norm(url), norm(now), bool(low), k, y, lab, bool(typed)))
        if row_edges is not None:
            row_edges.extend((norm(url), u, k) for u, k in need.items() if u != norm(url))
        for now, *_ in landed:
            if urlsplit(now).netloc == urlsplit(base).netloc and norm(now) not in seen:
                seen.add(norm(now))
                new.append(norm(now))
                shapes[shape(now)] = shapes.get(shape(now), 0) + 1
                # every page a list's first rows open is explored, so a screen only a later row reaches is
                # told from one the third row reaches too
                if shapes[shape(now)] <= 2 or ids(now) & wanted or 0 <= need[norm(now)] < FIRST_ROWS:
                    queue.append(now)
        log.append(f"page {explored} {norm(url)}: {len(cands)} links and controls; new: {', '.join(new) or '-'}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project")
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--timeout", type=float, default=WALL_S, help=f"reach walk wall time in seconds (default {WALL_S})")
    ap.add_argument("--again", action="store_true", help="walk even when the files are those of the last walk")
    ap.add_argument("--skip-if-running", action="store_true",
                    help="exit at once when another reach walk of this project is running (default: wait for it)")
    a = ap.parse_args(argv)
    root, base = Path(a.project).resolve(), a.base_url.rstrip("/")
    lock = single_flight(root, wait=not a.skip_if_running)
    if lock is None:
        print("reach: another reach walk of this project is running; this one is skipped ("
              + ("--skip-if-running" if a.skip_if_running else f"still held after {LOCK_WAIT_S:.0f} s of waiting")
              + "). Read that walk's clone/evidence/built-<sha>.json and reach log when it lands.")
        return 0
    try:
        return _main(root, base, a)
    finally:
        if OWN:
            import walk_golden  # noqa: PLC0415
            walk_golden._stop_servers(OWN)
        lock.close()


OWN: list = []   # the walk's own server process(es), stopped on every exit (signal handler included)


def own_server(root: Path, base: str) -> tuple[str, list]:
    """(url, processes) of a server of the walk's own, started from the working tree on a free port the way check_tasks
    starts its replay servers, so a build that restarts its server mid-walk cannot cut the walk (c22 PA: the lead
    restarted the server it shared with a running walk); (base, []) when none starts, and the walk uses --base-url."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "validate-benchmark" / "scripts"))
    t0 = time.time()
    try:
        import subprocess  # noqa: PLC0415
        import walk_golden  # noqa: PLC0415
        walk_golden.stop_on_signal()   # SIGTERM/SIGHUP stop the server too (check_tasks does the same)
        cfg = {**walk_golden.load_config(root), "base_url": base}
        sha = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        urls, procs, why, _ = walk_golden._spawn_servers(root, cfg, 1, lambda m: None, sha=sha or None)
        OWN.extend(procs)
    except BaseException as e:  # noqa: BLE001 - no config or no server command: walk the given server
        try:
            import walk_golden  # noqa: PLC0415
            walk_golden._stop_servers(list(walk_golden._LIVE))
        except Exception:  # noqa: BLE001
            pass
        if not isinstance(e, Exception):
            raise
        urls, procs, why = [], [], f"{type(e).__name__}: {str(e)[:120]}"
    if urls:
        print(f"reach: walking a server of its own at {urls[0]} (started from the working tree)", flush=True)
        return urls[0], procs
    print(f"reach: no server of its own ({why}; {time.time() - t0:.0f} s); walking {base}", flush=True)
    return base, procs


LOCK = ("clone", "private", "reach.lock")
LOCK_WAIT_S = WALL_S + 300   # a holder past its own wall time plus a browser's start and close is stuck: skip, do not hang


def single_flight(root: Path, wait: bool = True):
    """One reach walk per project at a time. Background walks run once per commit that changed
    navigation and can each take minutes and a browser; stacked, they ran the machine past its memory ceiling. Takes
    the project's flock (clone/private/reach.lock; the kernel drops it when its holder exits, so it never goes stale)
    and returns its file. Held by another walk: waits for it (then the same files reuse that walk's result through
    same_run) for at most LOCK_WAIT_S, else (or with wait False) returns None. a full compare_sheet takes
    the same lock around its shots and walk; a per-screen compare shoots beside a walk."""
    import fcntl  # noqa: PLC0415
    p = root.joinpath(*LOCK)
    p.parent.mkdir(parents=True, exist_ok=True)
    fh = open(p, "a+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.seek(0)
        holder = fh.read().strip() or "?"
        if not wait:
            fh.close()
            return None
        print(f"reach: another reach walk of this project is running (pid {holder}); waiting for it to end", flush=True)
        end = time.time() + LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() >= end:
                    fh.close()
                    return None
                time.sleep(min(1.0, max(end - time.time(), 0.05)))
    fh.seek(0)
    fh.truncate()
    fh.write(f"{os.getpid()}\n")
    fh.flush()
    return fh


def _main(root: Path, base: str, a, walk_base: str | None = None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import same_run  # noqa: PLC0415
    # the tasks are read only for the text their golden paths type (golden_fills, keyed instead) and the
    # --timeout is no part of what a whole walk finds: a tasks-only commit, or another caller's timeout, reuses the walk.
    # A walk the time limit cut is reused only for a timeout no longer than its own
    k = reuse_key(root, base)
    if not a.again and (d := same_run.load(root, "reach", k)) and a.timeout <= float(d.get("timed") or "inf"):
        print("\n".join(x for x in d["lines"] if not x.startswith("RED Fix first:")))
        print(same_run.note("reach", d))
        _restore_built(root, d.get("built"))
        if d.get("fix_first"):
            print(d["fix_first"])
        return int(d["rc"])
    out: list[str] = []
    crawl_log: list[str] = []
    walk_base = walk_base or own_server(root, base)[0]   # started only when the walk runs (a reused result starts none)
    try:
        FIX_FIRST.clear()
        rc = _check(root, walk_base, out, crawl_log, a.timeout)
        if crawl_log and not any(ln.startswith(("reach stopped", "walk stopped", LOST)) for ln in crawl_log):  # whole
            timed = any(ln.startswith("time limit:") for ln in crawl_log)
            same_run.save(root, "reach", k, rc, out, built=_built_doc(root), fix_first=FIX_FIRST[0] if FIX_FIRST else "",
                          **({"timed": a.timeout} if timed else {}))
        return rc
    except Exception as e:
        crawl_log.append(f"reach stopped: {type(e).__name__}: {str(e)[:160]}")
        raise
    finally:  # always: a build that finds no reach log cannot tell why a screen went unreached (k17 DME)
        stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        lf = root / "clone" / "evidence" / f"reach-{stamp}-{os.getpid()}.log"
        try:
            lf.parent.mkdir(parents=True, exist_ok=True)
            # the Fix-first line goes in the log too: scoreboard.fix_first reads it from the newest reach log
            lf.write_text("\n".join(out + FIX_FIRST[:1] + ["", "reach walk (after a reset, every page):"] + crawl_log) + "\n")
            print(f"log: {lf.relative_to(root)}")
        except OSError as e:
            print(f"log: not written ({e})")
        if FIX_FIRST:  # the last line of reach's output
            print(FIX_FIRST[0], flush=True)


def reuse_key(root: Path, base: str) -> str | None:
    """What a walk's result depends on: the files git sees but the tasks, the text the tasks' golden paths type at
    a sign-in, the base URL and the checker's code (never --timeout)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import same_run  # noqa: PLC0415
    return same_run.key(root, "reach", [base, sorted(golden_fills(root).items())],
                        [Path(__file__).resolve(), Path(__file__).with_name("built.py")], exclude=("clone/tasks/",))


def _built_doc(root: Path) -> dict | None:
    import built  # noqa: PLC0415
    try:
        return json.loads((root / "clone" / "evidence" / f"built-{built.head(root)}.json").read_text())
    except (OSError, ValueError):
        return None


def _restore_built(root: Path, doc) -> None:
    """A reused walk on a clean tree (notes aside) whose HEAD has no built- verdict yet (a notes-only commit since)
    gets the stored one for HEAD: the files are the walked ones, so the build hold reads it as this commit's walk."""
    import subprocess  # noqa: PLC0415
    import built  # noqa: PLC0415
    import stage  # noqa: PLC0415
    if not isinstance(doc, dict) or not isinstance(doc.get("types"), dict):
        return
    st = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=normal"],
                        capture_output=True, text=True).stdout
    # untracked files are in the reuse key, so they are the walked ones too (else hold and reuse loop)
    if any(ln.strip() and not ln.startswith("??") and not ln.endswith(".pyc") and not stage.NOTES.search(ln[3:])
           for ln in st.splitlines()):
        return
    sha = built.head(root)
    p = root / "clone" / "evidence" / f"built-{sha}.json"
    if sha and not p.is_file():
        p.write_text(json.dumps({**doc, "head": sha}, indent=1) + "\n")


def _built(root: Path, types: dict, states: list[dict], timed: str, say, wall_s: float,
           drawn: dict[str, list[str]] | None = None, sha: str | None = None) -> bool:
    """Built = rendered where an agent clicks to (built.py); writes clone/evidence/built-<HEAD>.json.
    True when a type is RED: not built (a WARN when the walk timed out), or a recorded dialog built as its own route."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import built  # noqa: PLC0415
    from brief import screens_of  # noqa: PLC0415
    try:
        screens = screens_of(root)
    except Exception:  # noqa: BLE001 - no packets: no recorded strings to check against
        screens = []
    dialogs = {t for t, v in types.items() if v.get("dialog")}
    verdict = built.judge(built.type_strings(screens, types), states, dialogs)
    drawn = drawn or {}
    dlg_screens = {sid for t in dialogs for sid in types[t]["screens"]}
    shares = built.screen_shares(built.screen_strings(screens), drawn, dlg_screens)
    route_of = dict(listed(root))
    for t, v in verdict.items():  # every listed screen of a type draws its own strings at its own route
        thin = sorted(sid for sid in types[t]["screens"] if shares.get(sid, 1.0) < built.SCREEN_SHARE)
        if thin:
            v["built"], v["thin"] = False, thin
    seen = {t for t, v in types.items() if set(v["screens"]) & set(drawn)}  # drawn by the direct render
    f = built.write(root, verdict, sha=sha, timed=bool(timed), rendered=seen)
    n = sum(v["built"] for v in verdict.values())
    say(f"built: {n}/{len(verdict)} recorded screen types render >= {built.BUILT_SHARE:.0%} of their recorded strings "
        f"where a click from / reaches, with each listed screen drawing >= {built.SCREEN_SHARE:.0%} of its own "
        f"recorded strings at its listed route ({f.relative_to(root)})")
    for sid in sorted(sid for sid, x in shares.items() if x < built.SCREEN_SHARE):
        say(f"RED screen {sid} at {route_of.get(sid, '?')} draws {shares[sid]:.0%} of its own recorded strings "
            f"(needs {built.SCREEN_SHARE:.0%}) there or in any state a click on that route opens: the recording "
            f"shows it as a screen of its own, so draw its sections, tables, columns and labels "
            f"(clone/private/packets/{sid}/ and its full-size frames) where the recording opens it. If the recording "
            f"opens it at a different URL from the screens listed on the same route, give it that route in "
            f"clone/trace/screens.md and link it where the recording does; never leave a tab the recording shows as "
            f"an empty shell")
    red = False
    for t, v in sorted(verdict.items()):
        sids = ", ".join(types[t]["screens"])
        if v["as_route"]:
            red = True
            say(f"RED type {t} ({sids}) is a recorded dialog built as its own route: open it as an overlay on the "
                f"page it opens over ({types[t]['dialog']}), with the URL unchanged, as the recording shows it")
        elif not v["built"]:
            if v.get("thin"):
                red = True
                say(f"RED type {t} ({sids}) not built: listed screen(s) {', '.join(v['thin'])} draw too little of "
                    f"their own recorded strings at their routes (the RED screen lines say which)")
                continue
            crawled = {st.get("shape") for st in states if st.get("agent")}
            if timed and not {shape(route_of.get(sid, "")) for sid in types[t]["screens"] if route_of.get(sid)} & crawled:
                # no click reached its listed route before the walk ran out of time: not walked,
                # so a WARN; a route the walk reached that draws too little is RED, timed or not
                say(f"WARN type {t} ({sids}) not built or not walked (time): {v['share']:.0%} of its strings seen")
                continue
            red = True
            say(f"RED type {t} ({sids}) not built: its best page shows {v['share']:.0%} of its recorded interface "
                f"strings (needs {built.BUILT_SHARE:.0%} on one page a click from / reaches, rows and controls on the "
                f"first 1280x720 screen); "
                f"build it from clone/private/brief/{t}.md and its full-size frames, linked where the recording opens it")
    return red


def _check(root: Path, base: str, out: list[str], crawl_log: list[str], wall_s: float = WALL_S) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import built  # noqa: PLC0415
    head0 = built.head(root)  # credit the files as they were when the walk started, not a later commit
    def say(line: str) -> None:
        print(line, flush=True)
        out.append(line)
    SIGN_INS.clear()
    rows = listed(root)
    if not rows:
        say("reach: no clone/trace/screens.md rows (`s002 | /route | description`): nothing to check")
        say("RESULT: RED")
        return 1
    inview: set[str] = set()
    below: dict[str, tuple[str, int]] = {}
    decoys: dict[str, set] = {}
    states: list[dict] = []
    types = types_of(root)
    if not types:  # no written brief: each workflow screen must be reached
        types = {sid: {"screens": [sid], "workflow": True} for sid in workflow_ids(root)}
    # dialogs open over their parent (never a page of their own) and the walk checks them; the render runs
    # first, inside the wall time, so the walk gets what is left and reach stays under the 10-minute Bash cap
    dlg = {sid for v in types.values() if v.get("dialog") for sid in v["screens"]}
    t0 = time.time()
    redirects: dict[str, dict] = {}
    rstates, drawn = render_listed(base, [(sid, r) for sid, r in rows if sid not in dlg], golden_fills(root),
                                   crawl_log, min(RENDER_S, RENDER_FRAC * wall_s), redirects)
    VIS_EDGES.clear()
    seen = crawl(base, [route for _, route in rows], golden_fills(root), crawl_log, inview, below, decoys,
                 max(wall_s - (time.time() - t0), ROUTE_S), states)
    vis_edges = list(VIS_EDGES)
    timed = next((ln for ln in crawl_log if ln.startswith(PARTIAL)), "")
    # a screen that is a state of its listed route (an in-page tab, a wizard step) is judged at its best:
    # the direct render or any state the walk drew at that route's shape
    at = {sid: shape(base + r) for sid, r in rows}
    texts = {sid: [t] + [st["text"] for st in states if st.get("agent") and st.get("shape") == at[sid]]
             for sid, t in drawn.items()}
    keys = {route_key(u) for u in seen}  # the same rule as compare_sheet's
    hit = lambda route: norm(base + route) in seen or route_key(base + route) in keys  # noqa: E731
    missing = [(sid, route) for sid, route in rows if not hit(route)]
    say(f"reach: {len(rows) - len(missing)}/{len(rows)} listed screens reachable by clicking from /")
    reached = {sid for sid, route in rows if hit(route)}
    listed_ids = {sid for sid, _ in rows}

    red = False
    for t, v in types.items():
        if not set(v["screens"]) & reached:
            if timed and set(v["screens"]) & listed_ids:  # not walked is not unreachable
                say(f"WARN type {t} ({', '.join(v['screens'])}) not walked (time): the walk stopped "
                    + (f"after {wall_s:.0f}s" if timed.startswith("time limit:") else "when its server or browser failed")
                    + " before reaching it")
                continue
            red = True
            how = ("has no line in clone/trace/screens.md" if not set(v["screens"]) & listed_ids else
                   "has no listed screen a click from / reaches")
            say(f"RED type {t} ({', '.join(v['screens'])}) {how}: build it and link it where the recording does; if a "
                f"click already opens it, make that click set its route")
    red |= _built(root, types, states + rstates, timed, say, wall_s, texts, sha=head0)
    in_red = {sid for v in types.values() if not set(v["screens"]) & reached for sid in v["screens"]}
    for sid, route in missing:
        if timed:
            say(f"WARN {sid} {route}: not walked (time)")
        elif sid not in in_red:
            say(f"WARN {sid} {route}: no click from / reaches it; link it where the recording does")
    # a control the recording shows on the first screen can sit far below the fold in the clone (under a long
    # table); reach's click scrolls to it, so this is checked separately.
    # judged per URL (visibility), with the recorded fold: RED only when the recording shows the opening
    # control above the fold in a frame of its screen, else WARN (fold_reason)
    # a timed walk runs the same check over the pages it reached; what it finds there is a WARN (a page it did not
    # reach may open the screen in view), and its classes and Fix first stay out of built-<sha>.json
    vis = visibility(rows, types, vis_edges, "/", redirects, (), root, dlg)
    if timed:
        vis = {**vis, "screens": {}, "fix_first": [], "timed": True}
    for it in sorted(vis["items"], key=lambda x: x["sids"]):
        f = it.get("fold")
        if not f or not any(s in reached for s in it["sids"]):
            continue
        sids = ", ".join(it["sids"])
        cut = (" (the walk timed out: a page it did not reach may open this screen in view; a whole walk "
               "confirms it)") if timed else ""
        if f["recorded"] == "above":
            red |= not timed
            act = (f"The walk timed out, so a page it did not reach may open this screen in view: a whole walk confirms "
                   f"whether it opens only from {f['page']} before you move the entry") if timed else \
                "Move the recorded entry above the fold, where the recording shows it"
            say(f"{'WARN' if timed else 'RED'} below the fold: {sids} open only from {f['page']} through a control at "
                f"y={f['y']} (below the first "
                f"720 px as loaded, or inside a scroll box that hides it until scrolled, where an agent working from the "
                f"screenshot does not see it): the recording shows it at y≈{f['recorded_y']} on that screen as loaded, the clone "
                f"at y={f['y']}. {act}")
        else:
            say(f"WARN below the fold: {sids} open only from {f['page']} through a control at y={f['y']}, and "
                f"{fold_reason(f)}{cut}")
    def list_name(u: str) -> str:
        return next((sid for sid, r in rows if norm(base + r) == u), None) or \
            next((sid for sid, r in rows if route_key(base + r) == route_key(u)), None) or f"the list at {route_key(u)}"
    for href, names in sorted(decoys.items()):
        red = True
        say(f"RED decoy navigation: {len(names)} nav items ({', '.join(sorted(names))}) all open {href}, and clicking "
            f"each lands on the same screen: an agent sent to one of them lands somewhere else and is lost. Link each "
            f"to the screen it names; for one whose screen is not built, build a minimal screen with the recorded title and "
            f"the content the recording shows (one the recording never opens gets a page with its title and an empty "
            f"state). Never remove a recorded control to clear this check: the recording shows it, so the clone keeps "
            f"it (cutting recorded controls to clear this line removes screens agents need)")
    if timed:
        n = re.search(r"stopped after (\d+) page", timed)
        pages = n.group(1) if n else "?"
        if timed.startswith(LOST):
            say(f"WARN reach walk cut after {pages} page{'' if pages == '1' else 's'}: its server or browser failed, so "
                "results cover only those pages and nothing it did not open counts as unreached. Run reach again in "
                "the background (Bash run_in_background: true) and keep building")
        else:
            say(f"WARN reach timed out after {pages} page{'' if pages == '1' else 's'}: results cover only those pages. "
                f"Give the next reach run (at the next stage's end, when the check pace allows) --timeout 600, in the "
                f"background (Bash run_in_background: true), and keep building")
        say(f"WARN {timed} (--timeout {wall_s:.0f}s)")  # whole lines
    if any(ln.startswith("page limit:") for ln in crawl_log):
        say(f"WARN {next(ln for ln in crawl_log if ln.startswith('page limit:'))}")
    if red:  # builds read this script to learn how it decides
        say("reach: from / after a reset it follows every link and clicks every tab, row and button (a form's after "
            "text in its fields; a sign-in page a signed-out page sends it to is signed into); a screen counts when a "
            "click lands on its screens.md route (path, query, hash). A screen a click opens while the URL stays the same "
            "counts as unreached: give the control an href or call history.pushState with the route, and make the route "
            "open that screen when loaded directly. A screen whose every opening control sits below the first 720 px "
            "as loaded counts as hidden: an agent working from the screenshot does not see it. A sign-in it typed into is "
            "tried again with a click alone: an agent may never type there")
    say(f"RESULT: {'RED' if red else 'GREEN'}")
    try:  # the visibility class and Fix first go to built-<sha>.json under "visibility" (scoreboard and post_tool read it)
        built.merge(root, head0, "visibility", {
            "screens": vis["screens"], "fix_first": [{k: v for k, v in it.items()} for it in vis["fix_first"]],
            "fix_first_line": fix_first_line(vis), **({"timed": True} if vis.get("timed") else {})})
    except OSError:
        pass
    FIX_FIRST[:] = [fix_first_line(vis)] if vis["fix_first"] else []
    return 1 if red else 0


FIX_FIRST: list[str] = []  # the "Fix first:" line this run printed last (_main prints it after the log line)


def fix_first_line(vis: dict) -> str:
    """The last line of reach's output: the top 3 screens to fix first, each one merged recording-faithful fix."""
    its = vis.get("fix_first") or []
    if not its:
        return ""
    return "RED Fix first: " + " ".join(f"({n}) {it['line'].removeprefix('RED ')}" for n, it in enumerate(its, 1))


if __name__ == "__main__":
    sys.exit(main())
