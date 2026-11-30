"""walk_golden: replay each task's golden path with real input and check the task.

Per task: the reference solution passes (V2), the reset state and a navigate-only replay fail (V3), every target is
unambiguous (V6), every typed or selected value has a visible source (V12), and wrong end states built from the golden
run score below 1.0. Wrong-answer kinds: prefix (the state a golden prefix left), dropped (an item the golden added,
removed), value (a written value changed), foreign (the change made to another record), duplicate (an added item added
twice: WARN, a superset), flag (another task's value for the same field). check_counterexamples replays the variants
(V4, V4c, V5, V7) and checks V8, V10, V11 and V16.
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import itertools
import json
import os
import re
import shlex
import subprocess
import time
from collections import Counter
import sys
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0, str(Path(__file__).parent))
import milestones
from agent_view import AgentView
from bench_common import diff_keys, build_note, tree_build_note, EXTRA_ACTIONS, RECT_SCALE_JS, BenchError, Env, Log, _search, die, evaluate, find_root, load_config, load_tasks, state_hash, task_clock, task_modes
BUDGET_RATIO = 0.8
STEP_CAP_RATIO = 2
KEY_SETTLE_MS = 0
KEY_READY_MS = 500
SETTLE_BUDGET_MS = 5000
TARGET_WAIT_MS = 5000
NAV_ROLES = ('link', 'tab')
FIELD_ROLES = ('textbox', 'searchbox', 'combobox', 'spinbutton')
_PROBE = r"""async (el) => {
  // CSS zoom: where element rects are pre-zoom (Chromium before currentCSSZoom), scale them into the mouse space
  let s = 1;
  if (!('currentCSSZoom' in el)) for (let n = el; n && n.nodeType === 1; n = n.parentElement) s *= parseFloat(getComputedStyle(n).zoom) || 1;
  const rect = () => { const b = el.getBoundingClientRect(); return [b.left * s, b.top * s, b.width * s, b.height * s]; };
  const a = rect();
  await new Promise((r) => requestAnimationFrame(() => r()));
  const box = rect().map((v) => Math.round(v * 10) / 10), stable = a.every((v, i) => Math.abs(v - box[i]) < 0.5);
  const cx = box[0] + box[2] / 2, cy = box[1] + box[3] / 2, off = cx < 0 || cy < 0 || cx >= innerWidth || cy >= innerHeight;
  const h = off ? null : document.elementFromPoint(cx, cy);
  if (h && (h === el || el.contains(h) || h.control === el || (el.labels && [...el.labels].includes(h)))) return ['self', box, stable, off];
  // name what covers the target so a builder can search for it: <tag#id.class 'visible text'>
  const txt = h ? (h.innerText || h.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 30) : '';
  const desc = h ? '<' + h.tagName.toLowerCase() + (h.id ? '#' + h.id : '') + [...(h.classList || [])].map((c) => '.' + c).join('') + (txt ? " '" + txt + "'" : '') + '>' : null;
  return [desc, box, stable, off];
}"""
# A native input, textarea or select is off when :disabled (itself or a disabled fieldset) or marked aria-disabled
# itself; an aria-disabled wrapper and aria-readonly do not stop keyboard input into it (Chromium types into it and
# reports it enabled), so they count only on a non-native field (contenteditable, role=textbox), which has nothing else
# to say it is off. A native field is read-only by its readOnly property.
_OFF_JS = """const nat = ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.tagName);
  if (e.matches(':disabled') || (nat ? e.getAttribute('aria-disabled') === 'true' : !!e.closest('[aria-disabled=true]'))) return 'disabled';
  const ro = nat ? e.readOnly : e.getAttribute('aria-readonly') === 'true';"""
_USABLE = "(e) => { " + _OFF_JS + " return ro ? 'read-only' : 'ok'; }"
_OFFSCREEN = '(el, zoom) => { const s = ' + RECT_SCALE_JS + '(zoom), r = el.getBoundingClientRect(); return r.top < 0 || r.left < 0 || r.bottom * s > innerHeight || r.right * s > innerWidth; }'

VIEW_WORDS = frozenset({'viewed', 'views', 'pageviews', 'opened', 'recent', 'recently', 'visited'})   # not seen (seen_by: a provider)
VIEW_ONLY_FIX = (', or, since the step only records a page read, stop recording page reads in the app: a page read '
                 'is never saved state (formats.md); every task whose golden opens that page fails this check')


def _path_words(path: str) -> list[str]:
    """Words of a state path: snake_case and camelCase split, indexes dropped (lastViewedAt -> last, viewed, at)."""
    return [w.lower() for w in re.findall(r'[A-Z]?[a-z]+|[A-Z]+(?![a-z])', str(path))]


def view_only(keys) -> bool:
    """Whether every changed path is a page-read record: a path word in VIEW_WORDS (signals.viewed, lastViewedAt,
    recentlyOpened, page_views). Not view_mode, review_status, seen_by, a visit record or visit_type."""
    return bool(keys) and all(VIEW_WORDS & set(_path_words(k)) for k in keys)


def step_desc(step: dict) -> str:
    for k in ('click', 'fill', 'select', 'key', 'hover', 'drag', 'scroll'):
        if k in step:
            return f'{k} {step[k]!r}' + (f' ({step["role"]})' if step.get('role') else '')
    return json.dumps(step)

def gestures(steps: list[dict]) -> int:
    """Golden actions as an agent spends them against max_steps (V1): a select or a fill is two
    (open the list, then pick; click the field, then type); every other action is one."""
    return sum((2 if 'select' in s or 'fill' in s else 1 for s in steps))

def open_browser(headed: bool=False):
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    return (pw, pw.chromium.launch(headless=not headed))

def new_page(browser, cfg: dict):
    vw, vh = cfg['viewport']
    page = browser.new_context(viewport={'width': int(vw), 'height': int(vh)}, device_scale_factor=1).new_page()
    track_requests(page)
    return page

def track_requests(page) -> None:
    page._inflight = set()
    page._unread = {}   # fetch request -> when its sized reply arrived, until the page reads the body

    def responded(r) -> None:
        h = r.headers
        if 'content-length' in h or h.get('content-type', '').startswith('text/event-stream'):
            page._inflight.discard(r.request)
        try:
            q = r.request
            if (q.resource_type == 'fetch' and q.method != 'HEAD' and r.status not in (204, 304)
                    and int(h.get('content-length') or 0) > 0 and not h.get('content-type', '').startswith('text/event-stream')):
                page._unread[q] = time.monotonic()
        except (ValueError, TypeError, AttributeError):
            pass

    def ended(r) -> None:
        page._inflight.discard(r)
        page._unread.pop(r, None)
    page.on('request', lambda r: page._inflight.add(r))
    page.on('response', responded)
    for ev in ('requestfinished', 'requestfailed'):
        page.on(ev, ended)


def unread_replies(page, horizon_ms: int | None = None) -> list[str]:
    """'METHOD /path' of each fetch whose sized reply arrived but whose body the page has not read horizon_ms later,
    waiting at most that long for the newest. Chromium ends a request (requestfinished) only once the page
    reads the body. A save that never reads the reply misses a failed save (check r.ok, read the body), and the
    request stays open, so a page that waits for the network to go idle never gets there. Streams, beacons, xhr,
    replies with no length, 204/304 and HEAD are never listed."""
    unread = getattr(page, '_unread', None)
    if not unread:
        return []
    horizon_ms = TIMER_HORIZON_MS if horizon_ms is None else horizon_ms
    end = max(unread.values()) + horizon_ms / 1000
    while unread and time.monotonic() < end:
        page.wait_for_timeout(100)
    now = time.monotonic()
    return sorted({f"{q.method} {urlsplit(q.url).path}" for q, t in list(unread.items()) if now - t >= horizon_ms / 1000})
_DOM_SIG = "async () => {\n  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 0))));\n  if (!document.body) return null;\n  let sc = 0;\n  for (const el of document.getElementsByTagName('*')) if (el.scrollTop || el.scrollLeft) sc += el.scrollTop + 7 * el.scrollLeft;\n  return [document.body.innerText.length, document.getElementsByTagName('*').length, scrollX, scrollY, sc];\n}"

QUIET_MS = 50
TIMER_HORIZON_MS = 2000
ACTION_REQ_MS = 50
CHAIN_CAP_MS = 4000   # a chain of requests, each started by a handler of the one before, is waited on this long at most
POLL_MS = 10
DRAG_STEPS = 12
SCROLL_KEYS = ('End', 'Home', 'PageDown', 'PageUp', 'ArrowDown', 'ArrowUp', 'Space', ' ')
SCROLL_SETTLE_MS = 200   # an agent sees a wheel scroll's result in its next screenshot, never sooner than this
MIN_BOX_PX = 2
SEGMENTED = ('date', 'time', 'month', 'week', 'datetime-local')
_ACTIVITY = """() => {
  if (window.__wg) return;
  // ctx: null outside any timer callback; {act: epoch} inside a timer the action scheduled; 'timer' inside any other
  const wg = window.__wg = {epoch: 0, ctx: null, inAction: false, timers: new Map(), pend: {}, starts: {}, horizon: 0, last: performance.now()};
  const st = window.setTimeout.bind(window), ct = window.clearTimeout.bind(window), pthen = Promise.prototype.then;
  // the action's own handlers (and their microtasks) run between a user event and the next task
  const mark = () => { if (!wg.inAction) { wg.inAction = true; st(() => { wg.inAction = false; }, 0); } };
  for (const t of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click', 'dblclick', 'keydown', 'keypress', 'keyup',
                   'beforeinput', 'input', 'change', 'submit', 'dragstart', 'dragend', 'drop', 'wheel'])
    window.addEventListener(t, mark, true);
  const owner = () => wg.ctx === null ? (wg.inAction ? wg.epoch : null) : (typeof wg.ctx === 'object' ? wg.ctx.act : null);
  window.setTimeout = function (fn, ms, ...args) {
    if (typeof fn !== 'function') return st(fn, ms, ...args);
    // the action's own timers: scheduled by its handlers, or chained from one of its timers while the chain stays
    // inside the horizon measured from the action (a debounce re-arming itself); a timer set by a poller never is
    const epoch = owner(), due = performance.now() + (Number(ms) || 0);
    const own = epoch !== null && (wg.ctx === null || due <= (wg.starts[epoch] || 0) + wg.horizon);
    let id;
    const run = function () {
      wg.timers.delete(id); wg.last = performance.now();
      const prev = wg.ctx; wg.ctx = own ? {act: epoch} : 'timer';
      try { return fn.apply(this, args); } finally { wg.ctx = prev; }
    };
    id = st(run, ms);
    if (own) wg.timers.set(id, {epoch, due});
    return id;
  };
  window.clearTimeout = function (id) { wg.timers.delete(id); return ct(id); };
  const track = (ep) => { wg.pend[ep] = (wg.pend[ep] || 0) + 1; return () => { wg.pend[ep]--; wg.last = performance.now(); }; };
  if (window.fetch) {
    const of = window.fetch;
    window.fetch = function (...a) {
      const ep = owner(), p = of.apply(this, a);
      if (ep !== null) { const done = track(ep); pthen.call(p, done, done); }
      return p;
    };
  }
  if (window.XMLHttpRequest) {
    const send = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send = function (...a) {
      const ep = owner();
      if (ep !== null) this.addEventListener('loadend', track(ep), {once: true});
      return send.apply(this, a);
    };
  }
  new MutationObserver(() => { wg.last = performance.now(); }).observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
}"""
_QUIET = """([epoch, horizon, touch]) => {
  const w = window.__wg;
  if (!w) return null;
  const now = performance.now();
  if (touch) w.last = now;
  let own = w.pend[epoch] || 0;
  for (const t of w.timers.values()) if (t.epoch === epoch && t.due <= (w.starts[epoch] || 0) + horizon) own++;
  return [own, now - w.last];
}"""


def _arm(page) -> int | None:
    """Start an action epoch. Its own effects: one-shot timers its handlers schedule, and requests those handlers or
    timers send (pollers, setInterval and timers scheduled inside timer callbacks are not its effects)."""
    try:
        if not getattr(page, '_wg_armed', False):
            page.add_init_script('(' + _ACTIVITY + ')()')
            page._wg_seen, page._wg_end = ({}, {})
            page.on('request', lambda r: page._wg_seen.__setitem__(r, time.monotonic()))
            # when each request's reply arrived and when its body was read: a handler of that reply runs then
            page.on('response', lambda r: page._wg_end.__setitem__(r.request, time.monotonic()))
            for ev in ('requestfinished', 'requestfailed'):
                page.on(ev, lambda r: page._wg_end.__setitem__(r, time.monotonic()))
            page._wg_armed = True
        page._wg_t0 = time.monotonic()
        return page.evaluate('(h) => { (' + _ACTIVITY + ')(); const w = window.__wg, e = ++w.epoch; w.last = w.starts[e] = performance.now(); w.horizon = h; return e; }', TIMER_HORIZON_MS)
    except Exception:
        return None


def settle(page, budget_ms: int=SETTLE_BUDGET_MS, min_ms: int=0, epoch: int | None=None, ignore: set | None=None) -> None:
    """Wait, at most budget_ms, for the action's effect: its own timers (due within TIMER_HORIZON_MS) have run, no
    request it caused is in flight, and the DOM has not changed for QUIET_MS since the action returned. A request it
    caused starts within ACTION_REQ_MS after the action, or within ACTION_REQ_MS after the reply to one it caused (a
    handler of that reply sent it: a save that navigates and then loads the next view), for at most CHAIN_CAP_MS after
    the action (a poller re-arming on each reply is not waited on past that). Without an epoch (a page load), every
    request in flight is waited on."""
    t0, ignore = (time.monotonic(), ignore or set())
    touch, seen, ends = (epoch is not None, getattr(page, '_wg_seen', {}), getattr(page, '_wg_end', {}))
    since, until = (getattr(page, '_wg_t0', t0), t0 + ACTION_REQ_MS / 1000)
    cap = since + CHAIN_CAP_MS / 1000
    while True:
        try:
            q = page.evaluate(_QUIET, [epoch, min(budget_ms, TIMER_HORIZON_MS), touch])
            touch = False
            if q is None:
                page.evaluate(_ACTIVITY)
        except Exception:
            q = None
        waited = (time.monotonic() - t0) * 1000
        live = [r for r in list(getattr(page, '_inflight', ()) or ()) if r not in ignore]
        if epoch is not None:
            for r, at in list(seen.items()):   # the window slides past each reply to a request the action caused
                if since <= at <= until and r in ends:
                    until = min(cap, max(until, ends[r] + ACTION_REQ_MS / 1000))
            live = [r for r in live if since <= seen.get(r, 0) <= until]
        opened = epoch is None or time.monotonic() >= until   # a request a reply's handler sends may come late
        if q is not None and q[0] == 0 and q[1] >= QUIET_MS and (not live) and opened and (waited >= min_ms):
            break
        if waited >= budget_ms:
            break
        page.wait_for_timeout(POLL_MS)
    for r in [r for r in seen if r not in getattr(page, '_inflight', ())]:
        seen.pop(r, None)
        ends.pop(r, None)

def open_path(page, cfg: dict, path: str) -> None:
    page.goto(cfg['base_url'].rstrip('/') + path, wait_until='load')
    settle(page)
# a label's text without the text of the control it wraps: a browser names a <select> inside its <label> by the
# label's words only, never by its own option list (accname: a control does not name itself). The control's text is
# cut where it stands on lines of its own (innerText sets a select's options apart by line breaks), so a label word
# that is also an option's text stays.
_OWN_LESS = r"""
  const ownLess = (l, e) => {
    const t = l.innerText || '', o = e.innerText || '';
    if (!o || !l.contains(e)) return t;
    for (let i = t.lastIndexOf(o); i >= 0; i = i ? t.lastIndexOf(o, i - 1) : -1) {
      if ((i === 0 || t[i - 1] === '\n') && (i + o.length === t.length || t[i + o.length] === '\n')) return t.slice(0, i) + ' ' + t.slice(i + o.length);
    }
    return t.replace(o, ' ');
  };
"""


_FIND = r"""(els, [name, mode, minPx]) => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const ROLES = new Set(['button', 'link', 'tab', 'menuitem', 'menuitemcheckbox', 'menuitemradio', 'option', 'checkbox', 'radio',
                         'switch', 'treeitem', 'gridcell', 'row', 'combobox', 'listbox', 'textbox', 'searchbox', 'spinbutton', 'slider']);
  const FIELD = new Set(['textbox', 'searchbox', 'combobox', 'spinbutton', 'listbox', 'slider']);
  const role = (e) => {
    const r = (e.getAttribute('role') || '').trim().split(/\s+/)[0];
    if (r) return r;
    const t = e.tagName, ty = typeof e.type === 'string' ? e.type.toLowerCase() : '';  // a form's .type can be its field named "type"
    if (t === 'A' && e.hasAttribute('href')) return 'link';
    if (t === 'BUTTON' || t === 'SUMMARY' || (t === 'INPUT' && ['button', 'submit', 'reset', 'image'].includes(ty))) return 'button';
    if (t === 'INPUT') return {checkbox: 'checkbox', radio: 'radio', search: 'searchbox', number: 'spinbutton', range: 'slider'}[ty] || 'textbox';
    if (t === 'SELECT') return e.multiple || e.size > 1 ? 'listbox' : 'combobox';
    if (t === 'TEXTAREA') return 'textbox';
    if (t === 'OPTION') return 'option';
    if (e.isContentEditable && (!e.parentElement || !e.parentElement.isContentEditable)) return 'textbox';
    return '';
  };
  const tiny = (cs) => {
    const m = /^rect\((.*)\)$/.exec(cs.clip || '');
    if (m) {
      const v = m[1].split(/[ ,]+/).map((x) => x === 'auto' ? NaN : parseFloat(x));
      if ((!isNaN(v[1]) && !isNaN(v[3]) && v[1] - v[3] <= 1) || (!isNaN(v[0]) && !isNaN(v[2]) && v[2] - v[0] <= 1)) return true;
    }
    return /^(inset\(\s*50%|circle\(\s*0(px|%)?[\s)]|ellipse\(\s*0(px|%)?[\s)])/.test(cs.clipPath || '');
  };
  const seen = (e) => {
    const r = e.getBoundingClientRect(), de = document.documentElement;
    if (r.width < minPx || r.height < minPx) return false;
    const W = Math.max(de.scrollWidth, de.clientWidth), H = Math.max(de.scrollHeight, de.clientHeight);
    if (r.right + scrollX <= 0 || r.bottom + scrollY <= 0 || r.left + scrollX >= W || r.top + scrollY >= H) return false;
    const own = getComputedStyle(e);
    if (own.visibility !== 'visible') return false;
    for (let n = e; n && n.nodeType === 1; n = n.parentElement) {
      const cs = n === e ? own : getComputedStyle(n);
      if (parseFloat(cs.opacity) === 0 || tiny(cs)) return false;
    }
    return true;
  };
  // a copy hidden only visually (opacity 0, moved off-canvas, clipped as sr-only): it is in the accessibility tree,
  // and a Playwright locator counts it as visible (a non-empty box, not visibility:hidden). Out of play only under
  // display:none, [hidden], aria-hidden, visibility:hidden or a closed <dialog>, or an option of a <select>. An inert
  // copy is still in play: a locator counts it as visible and enabled
  const present = (e) => {
    if (e.closest('[hidden], [aria-hidden="true"], dialog:not([open])') || e.tagName === 'OPTION' || e.closest('select')) return false;
    if (e.checkVisibility ? !e.checkVisibility({visibilityProperty: true}) : !e.getClientRects().length) return false;
    const r = e.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility === 'visible';
  };
  // a match scrolled out of view inside a scrolling panel (a dialog body, a list) that the panel's own scrolling
  // reaches: an agent sees it there after scrolling the panel. The count is the visible matches plus these. Copies
  // hidden only visually are counted apart (ghost). Never counted as scrolled out of view: one under display:none,
  // [hidden], aria-hidden or a closed <dialog>, an option of a closed <select>, one under the size floor (<template>
  // content is not in the document), and an inert copy (no agent reaches it by scrolling; a locator still counts it,
  // so present() keeps it in play and it counts as a copy hidden only visually, a twin)
  // the nearest scrolling panel holding e (not the page itself), or null
  const box = (e) => {
    for (let c = e.parentElement; c && c !== document.body && c !== document.documentElement; c = c.parentElement) {
      const cs = getComputedStyle(c);
      if (/(auto|scroll)/.test(cs.overflowY + ' ' + cs.overflowX)) return c;
    }
    return null;
  };
  const scrolledOut = (e) => {
    if (e.closest('[hidden], [aria-hidden="true"], [inert], dialog:not([open])') || e.tagName === 'OPTION' || e.closest('select')) return false;
    if (e.checkVisibility ? !e.checkVisibility({visibilityProperty: true}) : !e.getClientRects().length) return false;
    const c = box(e);
    if (!c) return false;
    const r = e.getBoundingClientRect(), cr = c.getBoundingClientRect();
    if (r.width < minPx || r.height < minPx || getComputedStyle(e).visibility !== 'visible') return false;
    const y = r.top - cr.top + c.scrollTop, x = r.left - cr.left + c.scrollLeft;
    if (y + r.height <= 0 || y >= c.scrollHeight || x + r.width <= 0 || x >= c.scrollWidth) return false;
    for (let n = e; n && n.nodeType === 1; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (parseFloat(cs.opacity) === 0 || tiny(cs)) return false;
    }
    return true;
  };
  const byIds = (e, attr) => norm((e.getAttribute(attr) || '').split(/\s+/).map((id) => { const x = id && document.getElementById(id); return x ? x.innerText || x.textContent : ''; }).join(' '));
  const accName = (e) => byIds(e, 'aria-labelledby') || norm(e.getAttribute('aria-label')) || norm(e.getAttribute('title'))
    || norm([...e.querySelectorAll('img[alt],[aria-label],svg title')].map((x) => x.getAttribute('alt') || x.getAttribute('aria-label') || x.textContent).join(' '));
  const text = (e) => e.tagName === 'INPUT' ? (['button', 'submit', 'reset'].includes((e.type || '').toLowerCase()) ? norm(e.value) : '') : norm(e.innerText);
  // the text without its aria-hidden parts (a decorative glyph marked aria-hidden is not in the accessible name)
  const shown = (e, t) => {
    let s = t;
    for (const h of e.querySelectorAll('[aria-hidden="true"]')) s = s.replace(norm(h.innerText || h.textContent), ' ');
    return norm(s);
  };
  const pointerOwn = (e) => getComputedStyle(e).cursor === 'pointer' && !(e.parentElement && getComputedStyle(e.parentElement).cursor === 'pointer');
  const control = (e, r) => {
    if (e.tagName === 'LABEL') return labelable(e.control);
    return ROLES.has(r) || e.hasAttribute('onclick') || !!e.onclick || e.hasAttribute('tabindex') || e.getAttribute('draggable') === 'true' || pointerOwn(e);
  };
  const field = (e, r) => FIELD.has(r) && !(e.tagName === 'INPUT' && ['button', 'submit', 'reset', 'image', 'hidden', 'checkbox', 'radio', 'file'].includes((e.type || '').toLowerCase()))
    || (e.tagName === 'BUTTON' && e.getAttribute('aria-haspopup') === 'listbox');
  const labelable = (c) => !!c && (['TEXTAREA', 'SELECT'].includes(c.tagName) || (c.tagName === 'INPUT' && (c.type || '').toLowerCase() !== 'hidden'));
""" + _OWN_LESS + r"""  // a field's accessible name, as a browser and an eval read it: aria-labelledby, else aria-label, else its <label>s
  // (an aria-labelledby counts when at least one of its ids names an element, even an empty one; one whose ids all
  // miss is ignored, as accname specifies: at least one valid IDREF)
  const refs = (e) => (e.getAttribute('aria-labelledby') || '').split(/\s+/).some((id) => id && document.getElementById(id));
  // with no label, the name falls back as accname does: the title, then the placeholder
  const fieldName = (e) => refs(e) ? byIds(e, 'aria-labelledby') : norm(e.getAttribute('aria-label')) || norm([...(e.labels || [])].map((l) => ownLess(l, e)).join(' '))
    || norm(e.getAttribute('title')) || norm(e.getAttribute('placeholder'));
  // a by-label lookup also finds an element that is not a field but carries the name by aria-labelledby or aria-label
  const ariaName = (e) => refs(e) ? byIds(e, 'aria-labelledby') : norm(e.getAttribute('aria-label'));
  const usable = """ + _USABLE + r""";
  // a label and its form control are one match (clicking either acts on the control)
  const unitOf = (e) => e.tagName === 'LABEL' && e.control ? e.control : e;
  const CONTENT = new Set(['button', 'link', 'tab', 'menuitem', 'menuitemcheckbox', 'menuitemradio', 'option', 'checkbox', 'radio', 'switch', 'treeitem', 'gridcell', 'row', '']);
  // the accessible-name reading: aria-labelledby, aria-label, <label>, button value, content, title
  const accFull = (e, r, t) => byIds(e, 'aria-labelledby') || norm(e.getAttribute('aria-label'))
    || (labelable(e) ? norm([...(e.labels || [])].map((l) => ownLess(l, e)).join(' ')) : '')
    || (e.tagName === 'INPUT' ? (['button', 'submit', 'reset'].includes((e.type || '').toLowerCase()) ? norm(e.value) : '')
        : CONTENT.has(r) ? ((t && shown(e, t)) || accName(e)) : '') || norm(e.getAttribute('title'));
  const units = (hits) => {
    const inner = hits.filter((h) => !hits.some((o) => o !== h && unitOf(o.e) !== unitOf(h.e) && h.e.contains(o.e)));
    const seenU = new Map();
    for (const h of inner) if (!seenU.has(unitOf(h.e))) seenU.set(unitOf(h.e), h);
    return [...seenU.values()].map((h) => { const u = unitOf(h.e); return [h.k, usable(u), u === h.e ? h.r : role(u), els.indexOf(u)]; });
  };
  const hits = [], acc = [], ax = [], ghost = [], named = [];   // ax: the visible matches plus those scrolled out of view
  els.forEach((e, k) => {
    const r = role(e);
    if (mode === 'any') {
      if (norm(e.innerText) !== name) return;
    } else if (mode === 'field') {
      if (!field(e, r)) {
        if (ariaName(e) === name && present(e)) named.push({k, e, r});
        return;
      }
      if (fieldName(e) !== name) return;
    } else {
      if (!control(e, r)) return;
      const t = text(e), lit = t ? (t === name || shown(e, t) === name) : accName(e) === name;
      const an = e.tagName !== 'LABEL' && accFull(e, r, t) === name;
      if (!(lit || an)) return;
      const on = seen(e), out = !on && scrolledOut(e);
      if (lit && (on || out)) ax.push({k, e, r});
      if (!on && !out && present(e)) ghost.push({k, e, r});
      if (!on) return;
      if (lit) hits.push({k, e, r});
      if (an) acc.push({k, e, r});
      return;
    }
    const on = seen(e), out = !on && scrolledOut(e);
    if (on || out) ax.push({k, e, r});
    else if (mode === 'field' && present(e)) ghost.push({k, e, r});
    if (on) hits.push({k, e, r});
  });
  // a copy hidden only visually counts unless it is the same control as a match (a visually hidden native checkbox
  // whose visible <label> is the match) or holds one
  // A click target is looked up by role in the order button, link, menu item, tab, then by label and text, and the first
  // kind with a visible match wins: a hidden copy counts only when its kind comes no later than the visible match's
  const units0 = new Set([...hits, ...ax].map((h) => unitOf(h.e)));
  const ORDER = ['button', 'link', 'menuitem', 'tab'];
  const rank = (e) => { const i = ORDER.indexOf(role(unitOf(e))); return i < 0 ? ORDER.length : i; };
  const first = Math.min(...[...hits, ...ax].map((h) => rank(h.e)));
  const ghosts = ghost.filter((g) => !units0.has(unitOf(g.e)) && ![...hits, ...ax].some((h) => g.e.contains(h.e) || h.e.contains(g.e))
    && (mode !== 'pointer' || rank(g.e) <= first));
  const ghostDesc = ghosts.map((g) => {
    const cs = getComputedStyle(g.e);
    let why = 'moved off-canvas';
    for (let n = g.e; n && n.nodeType === 1; n = n.parentElement) {
      const c = n === g.e ? cs : getComputedStyle(n);
      if (parseFloat(c.opacity) === 0) { why = 'at opacity 0'; break; }
      if (tiny(c)) { why = 'clipped (sr-only)'; break; }
    }
    return '<' + g.e.tagName.toLowerCase() + '> ' + why;
  });
  // an element that holds the field or that the field holds (a form, fieldset or group named like it) is the same match
  const namedDesc = named.filter((n) => ![...hits, ...ax].some((h) => n.e.contains(h.e) || h.e.contains(n.e))).map((n) => '<' + n.e.tagName.toLowerCase() + '>');
  const inner = (hs) => hs.filter((h) => !hs.some((o) => o !== h && h.e.contains(o.e)));
  // every counted copy in one scrolling panel (a long form with its Save at the top and the bottom)
  const panes = new Set(inner(ax).map((h) => box(h.e)));
  const oneBox = panes.size === 1 && !panes.has(null);
  if (mode !== 'pointer') return {lit: inner(hits).map((h) => [h.k, usable(h.e), h.r]), ax: inner(ax).map((h) => h.k), oneBox, ghost: ghostDesc, named: namedDesc};
  return {lit: units(hits), acc: units(acc), ax: units(ax).map((h) => h[3]), oneBox, ghost: ghostDesc};
}"""


# is a copy scrolled out of view (indices in out) inside the target's own container, its nearest dialog or
# else its nearest scrolling panel, in a scrolling panel other than the target's own?
_TWIN_IN_CONTAINER = r"""(els, [t, out]) => {
  const box = (e) => {
    for (let c = e.parentElement; c && c !== document.body && c !== document.documentElement; c = c.parentElement) {
      const cs = getComputedStyle(c);
      if (/(auto|scroll)/.test(cs.overflowY + ' ' + cs.overflowX)) return c;
    }
    return null;
  };
  const T = els[t], own = box(T);
  const C = T.closest('dialog, [role="dialog"], [role="alertdialog"], [aria-modal="true"]') || own;
  return !!C && out.some((k) => els[k] && C.contains(els[k]) && box(els[k]) !== own);
}"""


def _usable(loc) -> str:
    """'ok', 'disabled' or 'read-only', in one round trip."""
    try:
        return loc.evaluate(_USABLE)
    except Exception:
        return 'disabled'


def _enabled(loc) -> bool:
    return _usable(loc) == 'ok'


def _mode(step: dict) -> str:
    return 'any' if step.get('_drop') else 'field' if ('fill' in step or 'select' in step) else 'pointer'


def _candidates(page, step: dict, name: str) -> list:
    """The visible matches for a step, one locator per element, in document order (disabled ones included):
    click/hover/drag: controls whose exact visible text is `name`, or, for a control with no visible text, whose exact
    accessible name is; fill/select: fields whose accessible name is `name` (aria-labelledby, else aria-label, else
    the text of its <label>s), the name agents and evals find it by: a <label> an aria-label overrides does not count.
    When one match contains another, only the innermost counts."""
    every = page.locator('body *')
    out = _Hits()
    try:
        found = every.evaluate_all(_FIND, [name, _mode(step), MIN_BOX_PX])
    except Exception as e:  # a page mid-navigation clears on the next poll; anything else is reported, not read as "absent"
        out.error = (str(e).strip().splitlines() or [type(e).__name__])[0][:200]
        return out
    out.acc, out.ax, out.one_box = (found.get('acc'), found['ax'], bool(found.get('oneBox')))
    out.ghost, out.named = (found.get('ghost') or [], found.get('named') or [])
    found = found['lit']
    for h in found:
        loc = every.nth(h[0])
        loc._wg_state, loc._wg_role, loc._wg_unit = (h[1], h[2], h[3] if len(h) > 3 else h[0])
        out.append(loc)
    return out


class _Hits(list):
    """Visible matches in document order (the literal reading); `.acc` holds the accessible-name reading's matches
    as [index, state, role, unit] for click targets."""
    acc: list | None = None
    ax: list | None = None      # the element (unit) index of each visible match and each copy scrolled out of view in a panel
    one_box: bool = False       # every copy in ax sits in one scrolling panel: nth then counts ax
    error: str | None = None
    ghost: list = []            # copies hidden only visually (opacity 0, off-canvas, sr-only): '<tag> why'
    named: list = []            # field steps: other elements carrying the field's name by aria-label(ledby): '<tag>'


# V6 readings of a click target: text (rendered or accessible name) x disabled controls (counted
# or not) x grouping by control kind (no or yes). The first is the literal reading the walker acts on.
READINGS = tuple(itertools.product(('rendered text', 'accessible name'), (True, False), (False, True)))


def _pick(hits: list, nth: int | None, disabled: bool, grouped: bool):
    """(unit, None) when one reading resolves the step to one element, else (None, what it found)."""
    pool = hits if disabled else [h for h in hits if h[1] != 'disabled']
    if not pool:
        return (None, 'no match')
    if nth is None:
        return (pool[0][3], None) if len(pool) == 1 else (None, f'{len(pool)} matches')
    if not grouped:
        return (pool[nth][3], None) if nth < len(pool) else (None, f'nth {nth} but {len(pool)} match(es)')
    kinds: dict = {}
    for h in pool:
        kinds.setdefault(h[2] or 'no role', []).append(h)
    picks = [(k, g[nth]) for k, g in kinds.items() if nth < len(g)]
    if len(picks) == 1:
        return (picks[0][1][3], None)
    return (None, f'nth {nth} picks {len(picks)} element(s) across kinds {sorted(kinds)}')


def _readings_disagree(every: list, acc: list, nth: int | None) -> list[str]:
    lit = [[i, c._wg_state, c._wg_role, c._wg_unit] for i, c in enumerate(every)]
    want, bad = (_pick(lit, nth, True, False)[0], [])
    for text, disabled, grouped in READINGS[1:]:
        unit, why = _pick(lit if text == 'rendered text' else acc, nth, disabled, grouped)
        if unit != want:
            bad.append(f'{text}, disabled {"counted" if disabled else "not counted"}, {"grouped by kind" if grouped else "no grouping"}: {why or "another element"}')
    return bad


def _step_target(step: dict) -> tuple[str, str | None, int | None]:
    key = next((k for k in ('click', 'fill', 'select', 'hover', 'drag') if k in step))
    return (str(step[key]), step.get('role'), int(step['nth']) if 'nth' in step else None)


def resolve(page, step: dict):
    """One look at the page: (locator, None) for the element the step names, or (None, reason)."""
    name, _, nth = _step_target(step)
    every = _candidates(page, step, name)
    pool = every  # V1/V6: a role key is outside the vocabulary and never narrows the match
    what = 'field labelled' if _mode(step) == 'field' else 'control showing'
    if pool and every.named:
        return (None, f'ambiguous: a {every.named[0]} elsewhere carries the field\'s name {name!r} by aria-label or aria-labelledby, and a lookup by label finds it as well as the field ({len(pool) + len(every.named)} matches). Drop that element\'s aria-label (or aria-labelledby) or give it another name')
    if pool and every.ghost:
        return (None, f'{HIDDEN_TWIN}: {len(pool) + len(every.ghost)} {what} {name!r}, {len(every.ghost)} of them hidden only visually ({", ".join(every.ghost[:3])}). Such a copy stays in the accessibility tree and a locator counts it: take it out of the tree (display:none or the hidden attribute; inert is not enough, a locator still counts an inert copy) or remove it, or rename it')
    if len(every) > 1 and nth is None:
        on = [c for c in every if c._wg_state != 'disabled']
        if len(on) == 1 and len(every.ax or []) <= len(every):
            # a disabled control is not actionable: the one enabled control is the target (Playwright's actionability)
            hit = on[0]
            hit._wg_warn = (f'{len(every)} {what} {name!r}, {len(every) - 1} of them disabled; the step resolves to the one enabled control. '
                            'If an agent could mistake the disabled one for it, give it other text')
            return (hit, None)
        return (None, f'ambiguous: {len(every)} visible matches for {what} {name!r}. An agent cannot tell which one is meant: give each its own text or label, or add "nth" (0-based, document order) to the step')
    ax = every.ax or []
    if pool and len(ax) > 1:
        # a step's label is counted with its copies scrolled out of view inside a scrolling panel. Two counted
        # copies and no nth is ambiguous. When every copy sits in one scrolling panel (a long form with
        # Save at its top and its bottom), nth counts those copies in document order, so one nth names one control
        # whether or not it is in view (the bottom Save is nth 1 before and after scrolling); otherwise (a footer
        # button beside a twin scrolled out of a panel) nth must pick the same element under both counts
        why = None
        if nth is None:
            why = 'and the step has no "nth"'
        elif every.one_box and nth >= len(ax):
            return (None, f'"nth": {nth} but only {len(ax)} {what} {name!r}, counting the copies scrolled out of view inside the scrolling panel')
        elif every.one_box:
            k = next((i for i, c in enumerate(pool) if c._wg_unit == ax[nth]), None)
            if k is None:   # that copy is scrolled out of view: the action scrolls it in, as an agent would
                hit = page.locator('body *').nth(ax[nth])
                hit._wg_state, hit._wg_role, hit._wg_unit = (None, None, ax[nth])
                # a golden author's nth 0 often means the copy on screen: say so when one is (WARN, the pick stands)
                j = next((i for i, u in enumerate(ax) if pool and u == pool[0]._wg_unit), None)
                if j is not None:
                    hit._wg_warn = f'nth {nth} picks the copy scrolled out of view (copy {nth + 1} of {len(ax)} in page order), not the one on screen; if you meant the one on screen, use nth {j}'
                return (hit, None)
            nth = k   # the visible match it names; the readings below index the visible matches
        elif nth < len(pool) and (nth >= len(ax) or ax[nth] != pool[nth]._wg_unit):
            why = f'and "nth": {nth} picks another element when they are counted'
        if why and not every.one_box and (nth or 0) < len(pool):
            # copies in more than one panel: nth counts the copies on screen (0.48). The finding stands only for a
            # copy scrolled out of view inside the target's own container (its dialog, or else its scrolling panel)
            # in a scrolled part the target is not in (a footer button beside a twin scrolled out of the dialog's
            # body); copies in the target's own scrolling list or outside its container are a WARN
            hit = pool[nth or 0]
            out = [u for u in ax if u not in {c._wg_unit for c in pool}]
            try:
                near = page.locator('body *').evaluate_all(_TWIN_IN_CONTAINER, [hit._wg_unit, out])
            except Exception:  # noqa: BLE001 - a page mid-navigation: keep the finding, the wait polls again
                near = True
            if not near:
                hit._wg_warn = (f'{len(ax)} {what} {name!r} counting the copies scrolled out of view in another panel; '
                                f'{"nth " + str(nth) if nth is not None else "this step"} counts only the copies on screen. '
                                'If an agent acts on the wrong one, give each control its own visible text')
                why = None
        if why:
            return (None, f'ambiguous: two controls share this label: {len(ax)} {what} {name!r} counting the copies scrolled out of view inside a scrolling panel, which an agent sees once it scrolls there, {why}. Give each its own visible text, or add an nth that picks the same control whether or not off-screen copies are counted')
    if pool and (nth or 0) < len(pool):
        hit = pool[nth or 0]
        if 'click' in step and every.acc is not None and hit._wg_state == 'ok':
            bad = _readings_disagree(every, every.acc, nth)
            if bad:
                return (None, f'ambiguous across readings: {name!r}' + (f' with nth {nth}' if nth is not None else '') + f' is one element when read literally (rendered text, disabled counted, no grouping) but not under {len(bad)} other reading(s): ' + '; '.join(bad[:3]) + '. Give the target a text no other visible control shares (as rendered and as accessible name), or make its twins agree: same text and name, same kind, all enabled')
        return (hit, None)
    if pool:
        return (None, f'"nth": {nth} but only {len(pool)} visible {what} {name!r}')
    if every.error:
        return (None, f'{WALKER_FAULT} while looking for {what} {name!r} ({every.error}). This is a fault in the check, not evidence that the control is missing: do not change the app for this step')
    return (None, f'no visible {what} {name!r}: an agent cannot see it. Check the exact visible text (or label), or that an earlier step opens the screen it is on')


HIDDEN_TWIN = 'a copy hidden only visually shares this name'


# a visible control whose text is the step's name plus leading or trailing symbols (an arrow glyph): the text it reads
_GLYPH = r"""(els, [name, minPx]) => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const bare = (s) => norm(s).replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, '');
  const want = bare(name);
  if (!want) return null;
  for (const e of els) {
    const t = norm(e.tagName === 'INPUT' ? e.value : e.innerText);
    if (!t || t === name || bare(t) !== want) continue;
    if ([...e.children].some((c) => norm(c.innerText) === t)) continue;   // the innermost element only
    const b = e.getBoundingClientRect();
    if (b.width < minPx || b.height < minPx || getComputedStyle(e).visibility !== 'visible') continue;
    return t;
  }
  return null;
}"""


def _glyph_hint(page, step: dict, why: str) -> str:
    """why, plus the rendered text of a visible control that reads the step's name with a leading or trailing symbol."""
    if _mode(step) != 'pointer' or not why.startswith('no visible control showing'):
        return why
    try:
        got = page.locator('body *').evaluate_all(_GLYPH, [_step_target(step)[0], MIN_BOX_PX])
    except Exception:  # noqa: BLE001 - a hint that cannot be read leaves the miss as it is
        return why
    if not got:
        return why
    return why + (f'. A visible control reads {got!r} ({len(got)} chars), the name with a leading or trailing symbol: '
                  'name it in the step exactly as rendered, or drop the glyph from the control (or mark the glyph '
                  'aria-hidden, which takes it out of the accessible name)')


# the accessible names of the visible fields, and each <label> text an aria-labelledby or aria-label overrides,
# read once when a field step misses
_FIELD_NAMES = r"""(els, minPx) => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const FIELD = new Set(['textbox', 'searchbox', 'combobox', 'spinbutton', 'listbox', 'slider']);
  const SKIP = ['button', 'submit', 'reset', 'image', 'hidden', 'checkbox', 'radio', 'file'];
  const isField = (e) => {
    const r = (e.getAttribute('role') || '').trim().split(/\s+/)[0];
    if (e.tagName === 'BUTTON' && e.getAttribute('aria-haspopup') === 'listbox') return true;
    if (r) return FIELD.has(r);
    if (e.tagName === 'INPUT') return !SKIP.includes((e.type || '').toLowerCase());
    return e.tagName === 'SELECT' || e.tagName === 'TEXTAREA';
  };
  const byIds = (e) => norm((e.getAttribute('aria-labelledby') || '').split(/\s+/).map((id) => { const x = id && document.getElementById(id); return x ? x.innerText || x.textContent : ''; }).join(' '));
""" + _OWN_LESS + r"""  const out = [], shadow = [];
  for (const e of els) {
    if (!isField(e)) continue;
    const b = e.getBoundingClientRect();
    if (b.width < minPx || b.height < minPx || getComputedStyle(e).visibility !== 'visible') continue;
    const label = norm([...(e.labels || [])].map((l) => ownLess(l, e)).join(' '));
    const refs = (e.getAttribute('aria-labelledby') || '').split(/\s+/).some((id) => id && document.getElementById(id));
    const aria = norm(e.getAttribute('aria-label'));
    const acc = refs ? byIds(e) : aria || label || norm(e.getAttribute('title')) || norm(e.getAttribute('placeholder'));
    if (acc && !out.includes(acc)) out.push(acc);
    if (label && label !== acc) shadow.push([label, acc, refs ? 'aria-labelledby' : 'aria-label']);
  }
  return {names: out, shadow};
}"""


def _name_key(s: str) -> str:
    """A field name with case, runs of spaces and a trailing colon set aside."""
    return ' '.join(re.sub(r'\s*:\s*$', '', str(s).strip()).casefold().split())


def field_name_hint(name: str, names: list[str]) -> str:
    """The remedy for a missed field from the names the page shows. A name equal to the golden's once case,
    spacing and a trailing colon are set aside is the field: when only the colon differs, the control needs an
    aria-label without it; otherwise the two must be made identical, case included. A label holding the golden's
    words among other text (a wrapping label) is the field's name as rendered: the golden names the field by that full
    text (an aria-label that differs from the visible label gives agents two names for one field). Nothing near: ''."""
    want = _name_key(name)
    near = [n for n in names if n != name and _name_key(n) == want]
    if near:
        colon = [n for n in near if re.sub(r'\s*:\s*$', '', n.strip()) == name]
        if colon:
            return (f'. The page labels it {colon[0]!r}: give the control aria-label {name!r}, its visible label '
                    'without the colon: agents and evals find a field by that exact name')
        return (f'. The page has {near[0]!r}; the golden says {name!r}: make them identical, case included (change the '
                'golden step or the label): agents and evals find a field by its exact name')
    word = re.compile(r'(?<![a-z0-9])' + re.escape(want) + r'(?![a-z0-9])') if want else None
    wrap = [n for n in names if word is not None and word.search(_name_key(n))]
    if wrap:
        return (f'. A visible field is labelled {wrap[0]!r}, which holds {name!r} among other text: name the field in '
                f'the golden by its full label text as rendered ({wrap[0]!r}), so the name the golden uses is the one an '
                'agent reads on screen; do not add an aria-label that differs from the visible label')
    return ''


def _field_miss_hint(page, step: dict, why: str) -> str:
    """why, plus field_name_hint for a field step that found no field (read once, at the end of the wait)."""
    if _mode(step) != 'field' or not why.startswith('no visible field labelled'):
        return why
    try:
        found = page.locator('body *').evaluate_all(_FIELD_NAMES, MIN_BOX_PX) or {}
    except Exception:  # noqa: BLE001 - a hint that cannot be read leaves the miss as it is
        return why
    name = _step_target(step)[0]
    for label, acc, attr in found.get('shadow') or []:
        if _name_key(label) == _name_key(name):
            named = (f'names it {acc!r}' if acc else 'points at an element with no text, so its name is empty')
            return why + (f'. A field shows the label {label!r}, but its {attr} {named}, and agents and evals find a '
                          f'field by that name, not by the label it overrides: remove the {attr} (or make it equal the '
                          'label text), then name the field in this step exactly as its label reads')
    return why + field_name_hint(name, [str(n) for n in found.get('names') or []])


# the accessible name of a visible native <select> one of whose options shows the step's name (a click on option text)
_OPTION_OF = r"""([name, minPx]) => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
""" + _OWN_LESS + r"""  for (const s of document.querySelectorAll('select')) {
    const b = s.getBoundingClientRect();
    if (b.width < minPx || b.height < minPx || getComputedStyle(s).visibility !== 'visible') continue;
    if (![...s.options].some((o) => norm(o.label) === name)) continue;
    const ids = (s.getAttribute('aria-labelledby') || '').split(/\s+/).map((id) => id && document.getElementById(id)).filter(Boolean);
    return norm(ids.length ? ids.map((x) => x.innerText || x.textContent).join(' ')
      : s.getAttribute('aria-label') || [...(s.labels || [])].map((l) => ownLess(l, s)).join(' ') || s.getAttribute('title'));
  }
  return null;
}"""

APP_SOURCE = ('*.js', '*.jsx', '*.ts', '*.tsx', '*.html', '*.vue', '*.svelte')


def _source_files(root: Path, name: str) -> list[str]:
    """The app files (under app/) that hold `name` whole: as a text node, a string literal or an attribute value."""
    words = [re.escape(w) for w in name.split()]
    if not words:
        return []
    pat = re.compile('[>"\'`]\\s*' + '\\s+'.join(words) + '\\s*[<"\'`]')
    hits = []
    for g in APP_SOURCE:
        for f in sorted((root / 'app').rglob(g)):
            if 'node_modules' in f.parts:
                continue
            try:
                if pat.search(f.read_text(errors='replace')):
                    hits.append(str(f.relative_to(root)))
            except OSError:
                continue
    return hits


# a visible checkbox, radio or native <select> whose label or accessible name is the step's name: [tag, type]
_BOX_NAMED = r"""([name, minPx]) => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
""" + _OWN_LESS + r"""  for (const e of document.querySelectorAll('input[type=checkbox], input[type=radio], select')) {
    const b = e.getBoundingClientRect();
    if (b.width < minPx || b.height < minPx || getComputedStyle(e).visibility !== 'visible') continue;
    const ids = (e.getAttribute('aria-labelledby') || '').split(/\s+/).map((id) => id && document.getElementById(id)).filter(Boolean);
    const acc = norm(ids.length ? ids.map((x) => x.innerText || x.textContent).join(' ')
      : e.getAttribute('aria-label') || [...(e.labels || [])].map((l) => ownLess(l, e)).join(' ') || e.getAttribute('title'));
    if (acc === name) return [e.tagName, (e.type || '').toLowerCase()];
  }
  return null;
}"""

# the miss as locate() words it when no hint is appended (resolve's last line)
BARE_MISS = 'or that an earlier step opens the screen it is on'

# [x, y, dy, dx] when the element is scrolled out of its nearest scrolling ancestor's view: the panel's centre, and how
# far past the panel's edge it lies, signed (dy > 0 below, < 0 above; dx > 0 right, < 0 left; 0 on an axis where it
# overlaps the view); else null
_PANEL_OUT = r"""(e) => {
  for (let c = e.parentElement; c && c !== document.body && c !== document.documentElement; c = c.parentElement) {
    const cs = getComputedStyle(c);
    if (!/(auto|scroll)/.test(cs.overflowY + ' ' + cs.overflowX)) continue;
    const r = e.getBoundingClientRect(), p = c.getBoundingClientRect();
    if (r.bottom > p.top && r.top < p.bottom && r.right > p.left && r.left < p.right) return null;
    const dy = r.top >= p.bottom ? r.top - p.bottom : r.bottom <= p.top ? r.bottom - p.top : 0;
    const dx = r.left >= p.right ? r.left - p.right : r.right <= p.left ? r.right - p.left : 0;
    return [Math.round(p.left + p.width / 2), Math.round(p.top + p.height / 2), Math.round(dy), Math.round(dx)];
  }
  return null;
}"""

SCROLL_STEP_MAX = 600   # px one suggested scroll step wheels; a longer way is that step repeated
SCROLL_MARGIN = 40      # px past the edge, so the whole control comes into the panel's view


def _scroll_remedy(name: str, out: list) -> str:
    """The remedy for a control scrolled out of its panel (out: _PANEL_OUT's [x, y, dy, dx]): a scroll step on the
    panel, signed by the side the control is on and sized to its distance (repeated past SCROLL_STEP_MAX px). A step
    wheels only vertically, so a control clipped only sideways gets the app fix instead."""
    x, y, dy, dx = out
    where = f'A control showing {name!r} is on this screen inside a scrolling panel, out of its view'
    if not dy:
        return (f'. {where} ({abs(dx)} px past its {"right" if dx > 0 else "left"} edge), and no step scrolls a panel '
                'sideways: an agent cannot bring it into view, so lay the panel out to show it without horizontal '
                'scrolling (wrap or widen it, as the recording shows), then replay')
    need = abs(dy) + SCROLL_MARGIN
    times = -(-need // SCROLL_STEP_MAX)
    amount = (-(-need // times)) * (1 if dy > 0 else -1)
    step = json.dumps({'scroll': amount, 'x': x, 'y': y})
    again = f', {times} times in a row' if times > 1 else ''
    side = 'below its bottom' if dy > 0 else 'above its top'
    return (f'. {where} ({abs(dy)} px {side} edge): an agent scrolls the panel first, so add a scroll step on it before '
            f'this step{again}, {step}, then replay')


# every short text a visible element could be found by: its visible text, aria-label, title, placeholder, alt, the
# text of its <label>s and of what aria-labelledby points at (names.py lists the ones the getters resolve)
PAGE_TEXTS = r"""(els) => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const out = new Set();
  const add = (s) => { s = norm(s); if (s && s.length <= 300) out.add(s); };
  for (const e of els) {
    const b = e.getBoundingClientRect();
    if (b.width < 1 || b.height < 1 || getComputedStyle(e).visibility !== 'visible') continue;
    add(e.innerText);
    for (const a of ['aria-label', 'title', 'placeholder', 'alt']) add(e.getAttribute(a));
    for (const l of e.labels || []) add(l.innerText);
    add((e.getAttribute('aria-labelledby') || '').split(/\s+/).map((id) => { const x = id && document.getElementById(id); return x ? x.innerText || x.textContent : ''; }).join(' '));
  }
  return [...out];
}"""


def _words(s: str) -> list[str]:
    return sorted(re.findall(r'\w+', s.casefold()))


def word_twin(name: str, texts) -> str | None:
    """The one text in `texts` holding exactly the words of `name` in another order, case or punctuation ('Family,
    Given' for 'Given Family', 'Auth/Cert' for 'Auth Cert', 'Notes:' for 'Notes'), else None: none, or two different
    such texts (which one the step means is then unknown)."""
    want, norm = _words(name), ' '.join(name.split())
    if not want:
        return None
    twins = {t for t in texts if t != norm and _words(t) == want}
    return twins.pop() if len(twins) == 1 else None


def twin_hint(twin: str) -> str:
    return (f'. The page shows these words as {twin!r} (a different order, case or punctuation): copy that, character '
            'for character')


def _miss_hint(page, step: dict, cfg: dict, why: str) -> str:
    """A step that finds nothing, with one diagnosis appended (the miss itself stays first, so a repair is routed by it):
    a fill naming a checkbox, radio or native <select> gets the step to write; a click naming the text of a native
    <select>'s option gets the select step; a bare miss (no glyph or label hint already given) whose text the page
    does not show gets the text the page shows with the same words in another order or punctuation, else the page it
    is on and the app file that draws the name, or that no app file holds it."""
    if not why.startswith(('no visible control showing', 'no visible field labelled')):
        return why
    name = _step_target(step)[0]
    want = ' '.join(name.split())
    try:
        if _mode(step) == 'field' and 'fill' in step and (box := page.evaluate(_BOX_NAMED, [want, 1])):
            return why + '. But ' + _wrong_fill(step, box[0], box[1])
        if _mode(step) == 'pointer' and (field := page.evaluate(_OPTION_OF, [want, MIN_BOX_PX])) is not None:
            pick = json.dumps({'select': field or '<the field label>', 'option': name}, ensure_ascii=False)
            return why + (f'. If the step means the option {name!r} of a native <select>: an agent picks it with one '
                          f'select step naming the field, {pick}, not a click on the option, whose list no screenshot '
                          'shows' + ('' if field else '; the select has no accessible name: give it a <label>'))
        if not why.endswith(BARE_MISS):
            return why   # a glyph or label hint already names the fix: one diagnosis per miss
        shown = [t for t in page.get_by_text(name, exact=True).all() if t.is_visible()]
        if shown:
            out = shown[0].evaluate(_PANEL_OUT)
            if out:
                return why + _scroll_remedy(name, out)
            return why   # the page shows the text: not a missing screen
        if twin := word_twin(name, page.locator('body *').evaluate_all(PAGE_TEXTS)):
            return why + twin_hint(twin)
    except Exception:  # noqa: BLE001 - a hint that cannot be read leaves the miss as it is
        return why
    try:
        root = Path(cfg['_root']) if cfg.get('_root') else find_root()
    except (BenchError, OSError):
        return why
    at = urlsplit(page.url).path or '/'
    files = _source_files(root, name)
    if files:
        return why + (f'. The page is at {at}; the name is drawn by {", ".join(files[:3])}, which is not showing it here: '
                      'an earlier step must open that screen (or state) with a visible control that works, never a '
                      'no-op or a hidden link with no text. If no control on this page leads there, the screen that '
                      'should is missing it')
    return why + (f'. The page is at {at}; no app source file holds the exact text {name!r} (it may come from seed data, '
                  'or differ from what the app draws by a glyph, a marker, a colon or case): list the names this page '
                  f'offers with names.py --route {at} and copy the step\'s name from it')


def locate(page, step: dict, cfg: dict, wait_ms: int=TARGET_WAIT_MS):
    """Return (locator, None) for the one enabled element the step names, or (None, reason); waits up to wait_ms."""
    t0 = time.monotonic()
    while True:
        loc, why = resolve(page, step)
        if loc is not None:
            state = getattr(loc, '_wg_state', None) or _usable(loc)
            if state == 'ok':
                return (loc, None)
            why = f'the element named {_step_target(step)[0]!r} is {state}: an agent cannot use it. Make it usable in the state the golden path reaches, or fix the step'
        elif why.startswith('ambiguous'):
            return (None, why)
        if (time.monotonic() - t0) * 1000 >= wait_ms:   # a copy hidden only visually may be fading out: polled till here
            return (None, _glyph_hint(page, step, _field_miss_hint(page, step, why)) if loc is None else why)
        page.wait_for_timeout(POLL_MS)


_INFO = '(el) => [el.tagName, el.tagName === "INPUT" ? (el.type || "text").toLowerCase() : "", el.tagName === "SELECT" ? [...el.options].map((o) => [o.label, o.value]) : null]'


def _act(h, loc, step: dict, name: str, *a, **kw) -> str | None:
    """Run a Playwright action on the resolved element: None when it ran. If the app re-rendered it meanwhile
    (detached), the step is resolved again by its own text or label (and nth) and the action runs once on the element
    found then, pinned as a handle: the locator found before names a position among the page's elements, which a
    re-rendered list may have moved, and so may any node the app inserts before the action. When the step no longer
    names one element (gone, or now ambiguous), that reason is the step's failure: it never acts on the old position."""
    try:
        getattr(h, name)(*a, **kw)
        return None
    except Exception as e:
        if 'not attached' not in str(e):
            raise
        wait = kw.get('timeout', TARGET_WAIT_MS)
        again, why = locate(loc.page, step, {}, wait)
        if again is None:
            return (f'the app re-rendered {_step_target(step)[0]!r} between finding it and acting on it, and the step '
                    f'no longer names one element: {why}')
        getattr(again.element_handle(timeout=wait), name)(*a, **kw)
        return None


# whether the element a fill or select acts on takes that input: Playwright waits for an editable field or an enabled
# option and then raises a timeout, which the walk would read as a fault of its own; the app's control is the cause
# (what is off and what is read-only: _OFF_JS)
_TAKES = """(e, [act, by, opt]) => {
  """ + _OFF_JS + """
  if (act === 'fill') {
    const box = ['checkbox', 'radio', 'file', 'button', 'submit', 'reset', 'image', 'hidden'];
    const text = e.tagName === 'TEXTAREA' || e.isContentEditable
      || (e.tagName === 'INPUT' && !box.includes((e.type || '').toLowerCase()));
    if (!text) return 'not a field that takes typed text';
    return ro ? 'read-only' : 'ok';
  }
  const o = [...(e.options || [])].find((x) => (by === 'label' ? x.label : x.value) === opt);
  return o && o.disabled ? `showing option ${JSON.stringify(opt)} disabled` : 'ok';
}"""


NOT_TEXT = 'not a field that takes typed text'


def _wrong_fill(step: dict, tag: str, kind: str) -> str:
    """A fill whose field takes no typed text: the step to write instead."""
    name = _step_target(step)[0]
    if tag == 'SELECT':
        want = json.dumps({'select': name, 'option': str(step.get('text', ''))}, ensure_ascii=False)
        return (f'the step fills {name!r}, a native <select>, which takes no typed text: pick its option with a select '
                f'step, {want}')
    if tag == 'INPUT' and kind in ('checkbox', 'radio'):
        return f'the step fills {name!r}, a {kind}, which takes no typed text: click it instead'
    return (f'the step fills {name!r}, which is a <{tag.lower()}> that takes no typed text: fill the text input itself, '
            'by its own label, not its wrapper; a custom list (a combobox or listbox drawn in the page) is a click on '
            'the control, then a click on the option')


def _takes(h, act: str, by: str | None = None, opt: str | None = None) -> str:
    """'ok', why the control does not take this fill or select, or '' when the page cannot be read (a fault)."""
    try:
        return h.evaluate(_TAKES, [act, by, opt])
    except Exception:  # noqa: BLE001 - an unreadable page is the walk's fault, never the app's
        return ''


def _unusable(step: dict, why: str) -> str:
    return (f'the element named {_step_target(step)[0]!r} is {why}: an agent cannot use it. Make it usable in the state '
            'the golden path reaches, or fix the step')


def _act_on_field(h, loc, step: dict, act: str, by, opt, *a, **kw) -> str | None:
    """_act for a fill or select: None when it ran; the golden failure when the control does not take the input
    (checked before, and again when the action raises, as a control may disable itself on the click before it). Any
    other raise (a crashed browser, a server gone) goes on up: walk() reads it as a fault of the check."""
    why = _takes(h, act, by, opt)
    if why and why != 'ok':
        return _unusable(step, why)
    try:
        return _act(h, loc, step, *a, **kw)
    except Exception:
        why = _takes(h, act, by, opt)
        if why and why != 'ok':
            return _unusable(step, why)
        raise
    return None


def _covered(h, wait_ms: int) -> tuple[str | None, list | None]:
    """Actionability before real mouse input: (None, box) once the target is in view, its box is the same across an
    animation frame (stable) and its centre receives the pointer; else (what covers it or why, box) after wait_ms.
    The box is in viewport (mouse) coordinates, corrected for CSS zoom."""
    t0, scrolled = (time.monotonic(), False)
    while True:
        hit, box, stable, off = h.evaluate(_PROBE)
        if off and not scrolled:
            h.scroll_into_view_if_needed(timeout=wait_ms)
            scrolled = True
            continue
        if hit == 'self' and stable:
            return (None, box)
        if (time.monotonic() - t0) * 1000 >= wait_ms:
            return ('its centre is outside the viewport' if off else hit or 'nothing at its centre' if hit != 'self' else 'it kept moving (not stable)', box)
        h.owner_frame().page.wait_for_timeout(POLL_MS)


def _centre(box: list) -> tuple[float, float]:
    return (box[0] + box[2] / 2, box[1] + box[3] / 2)


def _scroll_still(page, budget_ms: int=SETTLE_BUDGET_MS) -> None:
    """Wait until scroll positions stop changing between animation frames (smooth or scripted scrolling)."""
    t0, prev = (time.monotonic(), None)
    while (time.monotonic() - t0) * 1000 < budget_ms:
        try:
            sig = page.evaluate(_DOM_SIG)
        except Exception:
            sig = None
        if sig is not None and sig[2:] == (prev or [None])[2:]:
            return
        prev = sig


_PTR = """() => {
  const p = window.__wgp || (window.__wgp = {n: 0});
  if (!p.on) { p.on = true; addEventListener('mousemove', (e) => { p.x = e.clientX; p.y = e.clientY; p.n++; }, true); }
  return new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r([p.n, p.x, p.y]))));
}"""


def _pointer_still(page, at: tuple[float, float], budget_ms: int=SETTLE_BUDGET_MS) -> None:
    """Wait until real pointer input lands where it landed a moment before. A wheel scroll past the page's edge pulls
    the content elastically and springs it back on the compositor: the page's scroll offset reads the same throughout,
    but a click sent then lands tens of pixels off its target. The pointer is moved between `at` and a point 1 px away,
    and what the page receives for each is compared with what it received for the same point last time."""
    pts, last, agree = ([at, (at[0] + 1, at[1])], {}, 0)
    t0, n0 = (time.monotonic(), None)
    try:
        n0 = page.evaluate(_PTR)[0]
        i = 0
        while (time.monotonic() - t0) * 1000 < budget_ms:
            p = pts[i % 2]
            i += 1
            page.mouse.move(*p)
            n, x, y = page.evaluate(_PTR)
            if n == n0:   # no move arrived (nothing to read): do not hold the walk
                return
            n0, prev, last[p] = (n, last.get(p), (x, y))
            agree = agree + 1 if prev == (x, y) else 0
            if agree >= 2:
                return
    except Exception:
        return
    finally:
        try:
            page.mouse.move(*at)
        except Exception:
            pass


def _drag(page, a: list, b: list) -> None:
    page.mouse.move(*_centre(a))
    page.mouse.down()
    page.mouse.move(*_centre(b), steps=DRAG_STEPS)
    page.mouse.up()


def _host_key(key: str) -> str:
    parts = key.replace(' ', '').split('+')
    if sys.platform == 'darwin' and len(parts) == 2 and parts[0].lower() in ('control', 'ctrl') and (parts[1].lower() in ('a', 'c', 'v', 'x', 'z')):
        return 'Meta+' + parts[1].lower()
    return key


_TYPED = "(e) => e.isContentEditable ? (e.innerText || '').replace(/\\n$/, '') : (typeof e.value === 'string' ? e.value : null)"


def _fill_special(page, loc, kind: str, text: str, wait_ms: int, at: tuple[float, float]) -> str | None:
    """Real input for fields with no free-text entry. Returns an error, or None when the field shows `text`."""
    if kind == 'color':
        return 'a native color input opens a picker no agent can see in a screenshot and takes no typed value: use a text field or in-page swatches'
    if kind in SEGMENTED:
        return (f'a native {kind} input splits its value into segments, so {text!r} typed as text does not fill it: use a '
                'text field that takes the golden text as typed')
    if kind == 'range':
        lo, hi, st, _ = loc.evaluate('e => [e.min, e.max, e.step, e.value]')
        lo, st = (float(lo or 0), 1.0 if st in ('', 'any') else float(st))
        page.mouse.click(*at)
        page.keyboard.press('Home')
        for _ in range(max(0, round((float(text) - lo) / st))):
            page.keyboard.press('ArrowRight')
        return None if float(loc.input_value()) == float(text) else f'the slider stopped at {loc.input_value()}, not {text}'
    return None


def do_step(page, step: dict, cfg: dict, wait_ms: int=TARGET_WAIT_MS) -> dict:
    """Perform one golden step with real input: Playwright actionability checks on every action, the target's centre
    hit-tested first, never force, never a script-dispatched event (native <select> is the one exception, see NOTES)."""
    out = {'ok': False, 'box': None, 'hit': None, 'error': None, 'native': False}
    allowed = set(cfg.get('agent_actions') or [])
    extra = next((k for k in EXTRA_ACTIONS if k in step), None)
    if extra and extra not in allowed:
        out['error'] = f'"{extra}" is not in clone/config.json agent_actions: no agent could perform this step. Add it there, or walk the step with click/fill/select/key'
        return out
    ignore = set(getattr(page, '_inflight', ()) or ())
    if 'key' in step:
        t0 = time.monotonic()
        while (time.monotonic() - t0) * 1000 < KEY_READY_MS:
            try:
                if page.evaluate('() => !!document.activeElement && document.activeElement !== document.body'):
                    break
            except Exception:
                pass
            page.wait_for_timeout(POLL_MS)
        key = _host_key(str(step['key']))
        epoch = _arm(page)
        page.keyboard.press(key)
        settle(page, min_ms=KEY_SETTLE_MS, epoch=epoch, ignore=ignore)
        if key.split('+')[-1] in SCROLL_KEYS:
            _scroll_still(page)
        out['ok'] = True
        return out
    if 'scroll' in step:
        vw, vh = cfg.get('viewport') or (1280, 720)
        epoch = _arm(page)
        page.mouse.move(float(step.get('x', vw / 2)), float(step.get('y', vh / 2)))
        page.mouse.wheel(0, float(step['scroll']))
        settle(page, min_ms=SCROLL_SETTLE_MS, epoch=epoch, ignore=ignore)
        _scroll_still(page)
        _pointer_still(page, (float(step.get('x', vw / 2)), float(step.get('y', vh / 2))))
        out['ok'] = True
        return out
    if not any((k in step for k in ('click', 'fill', 'select', 'hover', 'drag'))):
        out['error'] = 'the step has no action key (click, fill, select, key, hover, drag, scroll): no harness could perform it'
        return out
    if 'select' in step:
        loc, why = resolve(page, step)
        if loc is not None:
            tag = loc.evaluate('e => e.tagName')
            if tag != 'SELECT':
                out['error'] = f'"select" is for a native <select> only and {step["select"]!r} is not one (it is a custom list): walk it with a click on the control, then a click on the option'
                return out
    loc, why = locate(page, step, cfg, wait_ms)
    if loc is None:
        out['error'] = _miss_hint(page, step, cfg, why)
        return out
    if getattr(loc, '_wg_warn', None):
        out['warn'] = loc._wg_warn
    h = loc.element_handle(timeout=wait_ms)
    tag, kind, options = h.evaluate(_INFO)
    cover, out['box'] = _covered(h, wait_ms)
    out['hit'] = cover or 'self'
    if cover:
        out['error'] = f'the target is covered by {cover}: an agent clicking it would hit that instead. Close or move what is on top first'
        return out
    if 'select' in step:
        opt = str(step.get('option', ''))
        if tag != 'SELECT':
            out['error'] = f'"select" is for a native <select> only and {step["select"]!r} is not one (it is a custom list): walk it with a click on the control, then a click on the option'
            return out
        # an agent picks an option by the text it shows: the label, never the value behind it
        by = 'label' if any((o[0] == opt for o in options)) else None
        if by is None:
            val = next((o[0] for o in options if o[1] == opt), None)
            out['error'] = (f'{step["select"]!r} shows no option {opt!r}: that is the value behind the option that reads {val!r}; an agent picks an option by the text it shows, so name it {val!r} in the step'
                            if val is not None else f'{step["select"]!r} has no option {opt!r}; its options are {[o[0] for o in options][:12]}')
            return out
        out['native'] = True
        epoch = _arm(page)
        err = _act_on_field(h, loc, step, 'select', by, opt, 'select_option', **{by: opt}, timeout=wait_ms)
        if err:
            out['error'] = err
            return out
    elif 'fill' in step:
        text = str(step.get('text', ''))
        epoch = _arm(page)
        why = _takes(h, 'fill')
        if why and why != 'ok':
            out['error'] = _wrong_fill(step, tag, kind) if why == NOT_TEXT else _unusable(step, why)
            return out
        if kind in SEGMENTED or kind in ('color', 'range'):
            err = _fill_special(page, h, kind, text, wait_ms, _centre(out['box']))
            if err:
                out['error'] = err
                return out
        else:
            # real typing: clear the field, then one key event per character, as an agent's keyboard sends them (a
            # select-all chord differs by platform: Control+A does not select all on macOS)
            page.mouse.click(*_centre(out['box']))
            err = _act_on_field(h, loc, step, 'fill', None, None, 'fill', '', timeout=wait_ms)
            if err:
                out['error'] = err
                return out
            # a field the app re-rendered in between was re-found and cleared (_act): the keys go to it, now focused
            cur = h if h.evaluate('e => e.isConnected') else page.evaluate_handle('() => document.activeElement').as_element()
            page.keyboard.type(text)
            got = cur.evaluate(_TYPED) if cur is not None else None
            if got is not None and got.replace('\xa0', ' ') != text.replace('\xa0', ' '):
                # an agent typing the same keys gets the same value (a phone or date mask, an autoformat): WARN only
                warn = (f'the field changed the typed text: typing {len(text)} chars left {len(got)} chars ({got!r}, not {text!r}). '
                        'A key filter, mask, maxlength or handler rewrote it: if the task needs the text as typed, the field must accept it, or the golden must type what the field keeps')
                out['warn'] = f'{out["warn"]}; {warn}' if out.get('warn') else warn
    elif 'hover' in step:
        epoch = _arm(page)
        page.mouse.move(*_centre(out['box']))
    elif 'drag' in step:
        to = {'click': step['to'], '_drop': True, **({'role': step['to_role']} if step.get('to_role') else {}), **({'nth': step['to_nth']} if 'to_nth' in step else {})}
        dst, why = locate(page, to, cfg, wait_ms)
        if dst is None:
            out['error'] = f'drag destination: {why}'
            return out
        dh = dst.element_handle(timeout=wait_ms)
        dcover, dbox = _covered(dh, wait_ms)
        if dcover:
            out['error'] = f'drag destination is covered by {dcover}: an agent dropping there would hit that instead'
            return out
        epoch = _arm(page)
        _drag(page, out['box'], dbox)
    else:
        epoch = _arm(page)
        page.mouse.click(*_centre(out['box']))
    settle(page, epoch=epoch, ignore=ignore)
    out['ok'] = True
    return out

def walk(page, cfg: dict, env: Env, task: dict, steps: list[dict], keep_going: bool=False, snapshots: list | None=None, observer=None) -> dict:
    env.start(int(task.get('seed', 0)), task['id'], task_clock(cfg, task))
    open_path(page, cfg, task.get('start', '/'))
    res = {'ok': True, 'failures': [], 'steps': [], 'final_state': None, 'warns': []}   # warns: WARNs that never stop the walk
    if observer:
        observer(page, 0)
    for i, step in enumerate(steps, 1):
        try:
            r = do_step(page, step, cfg)
        except Exception as e:
            r = {'ok': False, 'box': None, 'hit': None, 'error': f'{type(e).__name__}: {(str(e).splitlines() or [""])[0][:160]}'}
            res['infra'] = True   # the browser or driver raised; the step's outcome says nothing about the app
            res['raised'] = {'i': i, 'error': r['error']}
        if r.get('warn'):
            res['warns'].append(f'step {i} {step_desc(step)}: {r["warn"]}')
        res['steps'].append({'i': i, 'step': step, 'ok': r['ok'], 'box': r['box'], 'hit': r['hit'], 'url': page.url, 'native': bool(r.get('native'))})
        if snapshots is not None and r['ok']:
            snapshots.append(env.state())
        if observer and r['ok']:
            observer(page, i)
        if not r['ok']:
            res['ok'] = False
            res['failures'].append(f'step {i} {step_desc(step)}: {r["error"]} (at {page.url})')
            if WALKER_FAULT in str(r['error']):
                res['infra'] = True
            if not keep_going:
                break
    res['final_state'] = env.state()
    return res

def run_walk(browser, cfg, env, task, steps, keep_going=False, snapshots=None, observer=None, served: set | None=None, unread: bool=False) -> tuple[dict, dict]:
    page = new_page(browser, cfg)
    if served is not None:
        host = urlsplit(cfg['base_url']).netloc
        page.on('request', lambda r: served.add(urlsplit(r.url).path) if urlsplit(r.url).netloc == host else None)
    try:
        res = walk(page, cfg, env, task, steps, keep_going, snapshots, observer)
        if unread:
            res['unread'] = unread_replies(page)
    finally:
        page.context.close()
    return (res, evaluate(task, res['final_state'] or {}))
MILESTONE_WAIT_MS = SETTLE_BUDGET_MS

def milestone_observer(env: Env, task: dict, vecs: list):
    idx = {m['name']: k for k, m in enumerate(task.get('milestones') or [])}
    at = {i: [idx[n] for n in milestones.step_marks(s) if n in idx] for i, s in enumerate(task.get('golden') or [], 1)}

    def obs(page, k: int) -> None:
        waited, want = (0, at.get(k) or [])
        while True:
            v = milestones.vector(task, milestones.observe(page, env, task))
            if all((v[w] for w in want)) or waited >= MILESTONE_WAIT_MS:
                break
            page.wait_for_timeout(200)
            waited += 200
        vecs.append(v)
    return obs
ACTION_FLAG = 'changes_state'

def _passing(ev: dict) -> list[str]:
    return [r['desc'] for r in ev['evals'] if r['ok'] is True]

def _score(ev: dict) -> str:
    return 'n/a' if ev['score'] is None else f'{ev["score"]:.3f}'

def _lists(x, path=()):
    if isinstance(x, list):
        yield (path, x)
        for i, v in enumerate(x):
            yield from _lists(v, path + (i,))
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from _lists(v, path + (k,))

def _at(x, path):
    for k in path:
        try:
            x = x[k]
        except (KeyError, IndexError, TypeError):
            return None
    return x

def _fmt(path) -> str:
    return ''.join((f'[{k}]' if isinstance(k, int) else f'.{k}' for k in path)).lstrip('.') or '<root>'

def _wrong(v):
    if isinstance(v, bool):
        return not v
    if isinstance(v, (int, float)):
        return v + 1
    if isinstance(v, dict):
        return {k: _wrong(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_wrong(x) for x in v]
    return 'wrong-answer'


def _leaves(x, path=()):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from _leaves(v, path + (k,))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from _leaves(v, path + (i,))
    else:
        yield (path, x)

def _norm(v) -> str:
    return re.sub('[^a-z0-9]', '', str(v).lower())
LOG_KEYS = ('log', 'logs', 'history', 'audit', 'activity', 'events', 'searches', 'recent')

def _log_key(path):
    return next((k for k in path if isinstance(k, str) and (k.lower() in LOG_KEYS or k.lower().endswith(('log', 'logs', 'history')))), None)

def _unread_log(path, queries: str) -> bool:
    k = _log_key(path)
    return k is not None and (not re.search(f'(?<![A-Za-z0-9_]){re.escape(k)}(?![A-Za-z0-9_])', queries))

def _in_changed_record(path, floor, final) -> bool:
    for i, k in enumerate(path):
        if isinstance(k, int) and _at(final, path[:i + 1]) not in (_at(floor, path[:i]) or []):
            return True
    return False

NUMBER_TOKEN = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9-]|\.(?=[A-Za-z0-9]))*[0-9](?:[A-Za-z0-9-]|\.(?=[A-Za-z0-9]))*')   # a code keeps its '.' (L97.529)
UNSAVED_FIELD = re.compile(r'\b(?:search|filter|find|query|look ?up|pass(?:word|code)|pin|user ?(?:name|id)|log ?in|sign ?in)\b', re.I)   # typed, never saved


VACUOUS = re.compile(r'length\([^)]*\)\s*>\s*`?0`?|!=\s*(\'\'|`null`|null|`\"\"`)')


def changed_leaves(floor, final, queries: str='', path=()):
    if path and _unread_log(path, queries):
        return
    if isinstance(final, dict):
        base = floor if isinstance(floor, dict) else {}
        for k, v in final.items():
            yield from changed_leaves(base.get(k), v, queries, path + (k,))
    elif isinstance(final, list):
        base = floor if isinstance(floor, list) else []
        left = Counter((json.dumps(x, sort_keys=True) for x in base))
        for i, v in enumerate(final):
            key = json.dumps(v, sort_keys=True)
            if left[key]:
                left[key] -= 1
                continue
            same = base[i] if i < len(base) and isinstance(v, dict) and isinstance(base[i], dict) else None
            yield from changed_leaves(same, v, queries, path + (i,))
    elif final is not None and final != floor:
        yield (path, final)

def _jm(task: dict) -> list[dict]:
    return [e for e in task.get('evals') or [] if e.get('type') == 'jmespath']

def _reads(task: dict, a: dict, b: dict) -> bool:
    return any((_search(e.get('query', ''), a) != _search(e.get('query', ''), b) for e in _jm(task)))

def _contained(task: dict, a: dict, b: dict) -> list[str]:
    reads = [e for e in _jm(task) if _search(e.get('query', ''), a) != _search(e.get('query', ''), b)]
    ok = reads and all((isinstance(e.get('contains_value'), str) and isinstance((g := _search(e['query'], b)), str) and (e['contains_value'] in g) for e in reads))
    return [e['contains_value'] for e in reads] if ok else []

def _put(state, path, value) -> bool:
    parent = _at(state, path[:-1])
    k = path[-1]
    if isinstance(parent, dict) and isinstance(k, str):
        parent[k] = value
    elif isinstance(parent, list) and isinstance(k, int) and (k <= len(parent)):
        parent[k:k + 1] = [value]
    else:
        return False
    return True








CX_DIR = ('clone', 'counterexamples')




EVAL_TYPES = ('jmespath', 'llm_judge')



# ---- task checks ----
VOLATILE = re.compile(r'(?i)(time|date|stamp|_at$|[a-z]At$|^at$|^id$|_id$|[a-z]Id$|uuid|guid|token|nonce)')
_STAMP_VALUE = re.compile(r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}|^[0-9a-f]{8}-[0-9a-f]{4}-|^\d{10,13}(\.\d+)?$')
CHOICE_ROLES = ('radio', 'checkbox', 'option', 'switch', 'menuitemradio', 'menuitemcheckbox')
NOT_NAV_ROLES = ('button', 'menuitem') + CHOICE_ROLES
VARIANTS_MAX = 5          # V4, V4c: up to 5 other options, sibling choices, sibling records
WORKERS = 4               # V16: default 4 parallel workers
VARIANT_BUDGET_S = 180    # V16 per-task wall budget (measured, see NOTES)
FREE_WORDS = 6            # V9: a fill of 6 or more words is free text
# V2 says which kind of failure it is; the hooks move out of the shipped set only a task whose golden replay ran
# and failed on the app's behaviour (V2_FAILS), never one a fault in the check stopped (V2_INFRA, WALKER_FAULT)
V2_FAILS = 'the golden replay does not pass'
V2_INFRA = 'the golden replay could not run to its end'
WALKER_FAULT = 'the walker could not read the page'
DRAFT_KEYS = ('todo', 'hint', 'trace_step')


def _draft(task: dict) -> list[str]:
    """V17 draft material (check_tasks.check_draft, shared with the static check)."""
    from check_tasks import check_draft
    return check_draft(task)


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _written(floor, final, queries: str = ''):
    """changed_leaves, with records matched by their id (not position) and timestamps or generated ids left out: the
    values the golden path actually decided."""
    ident = _identity(floor)
    for path, v in changed_leaves(floor, final, queries):
        keys = [k for k in path if isinstance(k, str)]
        if keys and VOLATILE.search(keys[-1]):
            continue
        old = _at(floor, path)
        for lp, k in ident.items():
            n = len(lp)
            if len(path) > n + 1 and tuple(path[:n]) == lp and isinstance(path[n], int):
                rec = _at(final, path[:n + 1])
                twin = next((r for r in _at(floor, lp) if isinstance(r, dict) and isinstance(rec, dict) and r.get(k) == rec.get(k)), None)
                old = _at(twin, path[n + 1:]) if twin is not None else None
                break
        if _blank(v) and _blank(old):   # a field the save left empty and was empty before: nothing was decided
            continue
        if old != v:
            yield (path, v)


def wrong_states(task: dict, floor: dict, final: dict, snaps: list[dict]):
    """Wrong end states built from the golden run: (kind, what, state). Kinds: prefix (the state a golden prefix left),
    dropped (an item the golden added, removed), value (a value the golden wrote, changed)."""
    fh = state_hash(final)
    for i, s in enumerate(snaps[:-1], 1):
        if state_hash(s) != fh and state_hash(s) != state_hash(floor) and _reads(task, s, final):
            yield ('prefix', f'the state after golden step {i} of {len(snaps)}', s)
    q = ' '.join(e.get('query', '') for e in _jm(task))
    for path, lst in _lists(final):
        base = _at(floor, path)
        if not isinstance(base, list) or len(lst) <= len(base) or _unread_log(path + ('',), q):
            continue
        old = Counter(json.dumps(x, sort_keys=True) for x in base)
        for i, v in enumerate(lst):
            key = json.dumps(v, sort_keys=True)
            if old[key]:
                old[key] -= 1
                continue
            st = copy.deepcopy(final)
            del _at(st, path)[i]
            yield ('dropped', f'{_fmt(path + (i,))} (an item the golden added) removed', st)
    for path, v in _written(floor, final, q):
        st = copy.deepcopy(final)
        if _put(st, path, _alt(v, path, floor) if _flaglike(v, path, floor) else _wrong(v)):
            yield ('value', f'{_fmt(path)} = {_at(st, path)!r} instead of {v!r}', st)


def unread_fields(task: dict, floor: dict, final: dict) -> list[str]:
    """Values the golden wrote that no JMESPath eval reads: changing them keeps every eval's result."""
    q, out = ' '.join(e.get('query', '') for e in _jm(task)), []
    for path, v in _written(floor, final, q):
        st = copy.deepcopy(final)
        if _put(st, path, _wrong(v)) and not _reads(task, st, final):
            out.append(f'{_fmt(path)} = {v!r} is written by the golden path but no JMESPath eval reads it: a run that writes a wrong value there still scores 1.0. Add an eval that reads it')
    return out


def unseen_numbers(task: dict, floor: dict, seen: list[str]) -> list[str]:
    """V12: every value the agent types or selects appears in the goal, the reset state or a screen shown at or before
    that step (case, spaces and punctuation ignored: a phone stored as "(555) 0142" is the "555-0142" typed). A value
    holding digits needs a source for each token that holds one (a code, a reference, a phone), the words around them
    being the agent's own; one without digits needs a source as a whole. Free text (6+ words) is composed by the agent,
    so only its numbers of 4+ digits need a source."""
    known = _norm(task.get('goal') or '') + '\0' + '\0'.join(_norm(v) for _, v in _leaves(floor) if isinstance(v, (str, int, float)) and not isinstance(v, bool))
    out = []
    for i, s in enumerate(task.get('golden') or [], 1):
        val = s.get('text') if 'fill' in s else s.get('option') if 'select' in s else None
        if not isinstance(val, str) or not val.strip():
            continue
        before = '\0'.join(_norm(t) for t in seen[:i])
        if len(val.split()) >= FREE_WORDS:
            need = [t for t in NUMBER_TOKEN.findall(val) if sum(c.isdigit() for c in t) >= 4]
        elif any(c.isdigit() for c in val):
            need = NUMBER_TOKEN.findall(val)
        else:
            need = [val]
        for tok in need:
            n = _norm(tok)
            if n and n not in known and n not in before:
                out.append(f'grounding: golden step {i} {step_desc(s)} needs {tok!r}, which is not in the goal, the reset state or any screen shown up to that step: an agent cannot know it. State it in the goal or show it on a screen before the step')
                break
    return out

def dropped_fills(task: dict, floor: dict, final: dict) -> list[str]:
    """A golden fill whose text the saved state holds nowhere (case, spaces and punctuation ignored, or as the same
    digit groups in any order: a date stored in another format), on a walk that changed the state: the save that
    should hold it is missing, or the step does nothing. Search, filter and sign-in fields, a fill a later fill of the
    same field replaces, and text the reset state already holds (a lookup) are skipped."""
    if final == floor:
        return []
    vals = [str(v) for _, v in _leaves(final) if isinstance(v, (str, int, float)) and not isinstance(v, bool)]
    nvals = [_norm(v) for v in vals]
    groups = [sorted(re.findall(r'\d+', v)) for v in vals]
    floor_vals = {_norm(v) for _, v in _leaves(floor) if isinstance(v, (str, int)) and not isinstance(v, bool)}
    fills = [(i, st) for i, st in enumerate(task.get('golden') or [], 1) if 'fill' in st and isinstance(st.get('text'), str)]
    last = {(st['fill'], st.get('nth', 0)): i for i, st in fills}
    out = []
    for i, st in fills:
        nt = _norm(st['text'])
        if last[(st['fill'], st.get('nth', 0))] != i or len(nt) < 3 or UNSAVED_FIELD.search(str(st['fill'])) or nt in floor_vals:
            continue
        dg = sorted(re.findall(r'\d+', st['text']))
        if any(nt in v for v in nvals) or (dg and len(''.join(dg)) >= 4 and any(not (Counter(dg) - Counter(g)) for g in groups)):
            continue
        out.append(f'golden step {i} types {st["text"]!r} into {st["fill"]!r} but the saved state never holds it: save it, or drop the step if it changes nothing')
    return out

def unread_notes(task: dict, floor: dict, final: dict) -> list[str]:
    """Free text (6+ words) the golden saves that only a vacuous check reads and no llm_judge rubric covers."""
    if any(e.get('type') == 'llm_judge' for e in task.get('evals') or []):
        return []
    out = []
    for i, s in enumerate(task.get('golden') or [], 1):
        if 'fill' not in s or len(str(s.get('text', '')).split()) < FREE_WORDS:
            continue
        paths = [p for p, v in _leaves(final) if isinstance(v, str) and _norm(v) == _norm(s['text'])]
        for p in paths:
            st = copy.deepcopy(final)
            _put(st, p, _wrong(s['text']))
            readers = [e for e in _jm(task) if _search(e.get('query', ''), st) != _search(e.get('query', ''), final)]
            if not readers or all(VACUOUS.search(e.get('query', '')) for e in readers):
                out.append(f'free text {_fmt(p)} (golden step {i}) is checked only for being non-empty: any text passes. Add an llm_judge rubric naming what it must state, or a contains() eval on a phrase the goal gives')
    return out


def _perturb(s: str) -> str:
    """V4 fallback for other text: the text reversed; a palindrome gets its first letter or digit changed
    to another of the same kind."""
    r = s[::-1]
    if r != s:
        return r
    k = next((i for i, c in enumerate(s) if c.isalnum()), None)
    return s + 'x' if k is None else s[:k] + _other_char(s[k]) + s[k + 1:]


def _alt(v, path, state):
    """Another value of the same field in the seeded state: the same key in a sibling record of the same list."""
    for i, k in enumerate(path):
        if isinstance(k, int):
            lst, rest = _at(state, path[:i]), path[i + 1:]
            if isinstance(lst, list):
                for j, rec in enumerate(lst):
                    w = _at(rec, rest)
                    if j != k and w is not None and not isinstance(w, (dict, list)) and str(w).strip() and _norm(w) != _norm(v) and type(w) is type(v):
                        return w
    return _wrong(v)


def _identity(floor):
    """{list path: key} for every list of records in the reset state whose records all hold a distinct id-like key."""
    out = {}
    for path, lst in _lists(floor):
        if len(lst) < 2 or not all(isinstance(r, dict) for r in lst):
            continue
        for k in lst[0]:
            vals = [r.get(k) for r in lst]
            if ID_KEY.search(str(k)) and all(isinstance(x, (str, int)) for x in vals) and len(set(vals)) == len(vals):
                out[path] = k
                break
    return out


def _target(floor, changed, ident):
    """The record the golden changed: (list path, index, id) for the first changed leaf inside an identified list."""
    for path in changed:
        for lp, k in ident.items():
            if len(path) > len(lp) and tuple(path[:len(lp)]) == lp and isinstance(path[len(lp)], int):
                rec = _at(floor, path[:len(lp) + 1])
                if isinstance(rec, dict):
                    return (lp, path[len(lp)], rec.get(k))
    return None


def other_record_states(task: dict, floor: dict, final: dict, others: dict | None=None):
    """Wrong end states on other records: (kind, what, state). foreign: the golden's change made to a sibling record
    instead; duplicate: an item the golden added, added twice; flag: a value another task writes to the same field."""
    ident = _identity(floor)
    changed = [p for p, _ in changed_leaves(floor, final)]
    t = _target(floor, changed, ident)
    if t:
        lp, idx, _ = t
        recs_f, recs_0 = _at(final, lp), _at(floor, lp)
        if isinstance(recs_f, list) and isinstance(recs_0, list) and len(recs_f) == len(recs_0):
            for j in [j for j in range(len(recs_0)) if j != idx][:VARIANTS_MAX]:
                st = copy.deepcopy(floor)
                new = copy.deepcopy(recs_f[idx])
                kk = ident[lp]
                new[kk] = recs_0[j].get(kk)
                for key in recs_0[j]:
                    if key not in [p[len(lp) + 1] for p in changed if len(p) > len(lp) + 1 and p[len(lp)] == idx]:
                        new[key] = recs_0[j][key]
                _at(st, lp)[j] = new
                for p, v in changed_leaves(floor, final):
                    if not (len(p) > len(lp) and tuple(p[:len(lp)]) == lp):
                        _put(st, p, v)
                yield ('foreign', f'the change made to {_fmt(lp + (j,))} instead of {_fmt(lp + (idx,))}', st)
    q = ' '.join(e.get('query', '') for e in _jm(task))
    for path, lst in _lists(final):
        base = _at(floor, path)
        if isinstance(base, list) and len(lst) == len(base) + 1 and not _unread_log(path + ('',), q):
            st = copy.deepcopy(final)
            _at(st, path).append(copy.deepcopy(lst[-1]))
            yield ('duplicate', f'the item added at {_fmt(path)} added twice', st)
    for oid, (ofl, ofi) in (others or {}).items():
        mine = dict(_written(floor, final))
        for p, v in _written(ofl, ofi):
            if p in mine and mine[p] != v:
                st = copy.deepcopy(final)
                _put(st, p, v)
                yield ('flag', f'{_fmt(p)} = {v!r} (what task {oid} writes) instead of {mine[p]!r}', st)


def _flaglike(v, path, floor) -> bool:
    """A status-like value: a boolean, or a short string whose field takes few distinct values across sibling records."""
    if isinstance(v, bool):
        return True
    if not isinstance(v, str) or len(v) > 24:
        return False
    for i, k in enumerate(path):
        if isinstance(k, int) and isinstance(lst := _at(floor, path[:i]), list) and len(lst) > 1:
            vals = {json.dumps(_at(r, path[i + 1:])) for r in lst}
            return 1 < len(vals) < len(lst) or len(vals) <= 3
    return False


def _variants(s: str) -> list[str]:
    """V7 equivalent texts: upper-cased, doubled spaces, and both; only those that differ from s."""
    out = []
    for v in (s.upper(), s.replace(' ', '  '), s.upper().replace(' ', '  ')):
        if v != s and v not in out:
            out.append(v)
    return out


def _compared(task: dict, final: dict) -> list[tuple[int, tuple]]:
    """Golden fills (1-based step, stored path) whose stored value some JMESPath eval reads."""
    out = []
    for i, s in enumerate(task.get('golden') or [], 1):
        if 'fill' not in s or not str(s.get('text', '')).strip():
            continue
        for p, v in _leaves(final):
            if isinstance(v, str) and ' '.join(v.lower().split()) == ' '.join(str(s['text']).lower().split()):
                st = copy.deepcopy(final)
                if _put(st, p, _wrong(v)) and _reads(task, st, final):
                    out.append((i, p))
                    break
    return out


def _contains_reads(task: dict, final: dict, text: str) -> bool:
    """Whether a contains_value eval reads the stored value of this typed text: changing that value in the golden
    final state changes the eval's verdict (V4 near miss)."""
    cont = [e for e in _jm(task) if 'contains_value' in e]
    if not cont:
        return False
    want = ' '.join(text.lower().split())
    sub = {'evals': cont}
    for p, v in _leaves(final):
        if isinstance(v, str) and ' '.join(v.lower().split()) == want:
            st = copy.deepcopy(final)
            if _put(st, p, _wrong(v)):
                a = [r['ok'] for r in evaluate(sub, final)['evals']]
                b = [r['ok'] for r in evaluate(sub, st)['evals']]
                if a != b:
                    return True
    return False


def format_fails(task: dict, floor: dict, final: dict) -> list[str]:
    """State-level V7: the stored value of a compared fill, written another equivalent way, must still pass."""
    out = []
    for i, p in _compared(task, final):
        v = _at(final, p)
        for alt in _variants(v):
            st = copy.deepcopy(final)
            _put(st, p, alt)
            ev = evaluate(task, st)
            bad = [r['desc'] for r in ev['evals'] if r['ok'] is False]
            if bad:
                out.append(f'{_fmt(p)} saved as {alt!r} (golden step {i}, same text another way) fails {bad[:2]}: normalize the value when the app saves it (trim, one case, single spaces) and keep the eval exact; never loosen the eval, because a loose text eval also passes a wrong value')
                break
    return out


def _full(ev: dict) -> bool:
    return ev['score'] is not None and ev['score'] >= 1.0


def check_wrong(task, floor, final, snaps, log, others=None) -> tuple[list[str], list[str]]:
    """(red, warn): wrong end states (wrong_states, other_record_states) that still score 1.0. A wrong decision that loses
    only the decision's points is a rubric working as meant (user 11-21: no weight rule). An extra wrong item beside the
    right one is a superset: WARN (use equality if the goal says only)."""
    red, warn, seen = [], [], set()
    for kind, what, st in itertools.chain(wrong_states(task, floor, final, snaps), other_record_states(task, floor, final, others)):
        h = state_hash(st)
        if h in seen or h == state_hash(final):
            continue
        seen.add(h)
        ev = evaluate(task, st)
        if _full(ev):
            msg = f'wrong answer credited ({kind}): {what} still scores 1.0. Make an eval check that value, record or count'
            (warn if kind == 'duplicate' else red).append(msg)
    return red, warn


def _waiver(task, key, red) -> str | None:
    """A task's waiver reason for a check, or None. A blank waiver is RED: a waiver must say why."""
    if key not in task:
        return None
    why = task.get(key)
    if not isinstance(why, str) or not why.strip():
        red.append(f'"{key}" is blank: give the reason the check does not apply, or remove it')
        return None
    return why.strip()


def wrong_pass(task, floor, final, snaps, log, port: bool=False, others=None, warns=None) -> list[str]:
    """Wrong-answer checks on the golden end state. RED for an authored task, WARN for a proven port."""
    warns = warns if warns is not None else []
    red, out = [], []
    w = _waiver(task, 'wrong_answer_waiver', red)
    if w:
        log(f'{task["id"]} wrong answers: waived ({w})')
        cand_r, cand_w = [], []
    else:
        cand_r, cand_w = check_wrong(task, floor, final, snaps, log, others)
    u = _waiver(task, 'unread_waiver', red)
    unread = [] if u else unread_fields(task, floor, final)
    if u:
        log(f'{task["id"]} unread fields: waived ({u})')
    cand_w += dropped_fills(task, floor, final) + unread_notes(task, floor, final) + format_fails(task, floor, final)
    (cand_r if w else cand_w).extend(unread)   # WARN beside the wrong-value checks (they and the V4 replay RED it); RED when those are waived
    for m in cand_r:
        (warns if port else out).append(f'{task["id"]} {m}')
    for m in cand_w:
        warns.append(f'{task["id"]} {m}')
        log(f'WARN {task["id"]} {m}')
    return [f'{task["id"]} {m}' for m in red] + out


def unscored_evals(task: dict) -> list[str]:
    """Evals that can never score: an unknown type, or a JMESPath eval with no expected_value or contains_value."""
    out = []
    for i, e in enumerate(task.get('evals') or []):
        if not isinstance(e, dict) or e.get('type') not in EVAL_TYPES:
            out.append(f'eval {i} has type {e.get("type") if isinstance(e, dict) else e!r}: only {EVAL_TYPES} are scored')
        elif e['type'] == 'jmespath' and not ('expected_value' in e or 'contains_value' in e):
            out.append(f'eval {i} ({e.get("query")!r}) has no expected_value or contains_value, so it never passes')
        elif e['type'] == 'jmespath' and not str(e.get('query', '')).strip():
            out.append(f'eval {i} has no query')
    return out


_ROLE_JS = """(el) => { const r = (el.getAttribute('role') || '').trim().split(/\\s+/)[0]; if (r) return r;
  const t = el.tagName, ty = typeof el.type === 'string' ? el.type.toLowerCase() : '', c = t === 'LABEL' ? el.control : null;
  if (c) return c.type === 'radio' || c.type === 'checkbox' ? c.type : 'textbox';
  if (t === 'A' && el.hasAttribute('href')) return 'link';
  if (t === 'BUTTON' || t === 'SUMMARY' || (t === 'INPUT' && ['button', 'submit', 'reset', 'image'].includes(ty))) return 'button';
  if (t === 'INPUT') return {checkbox: 'checkbox', radio: 'radio'}[ty] || 'textbox';
  if (t === 'SELECT') return 'combobox'; if (t === 'OPTION') return 'option'; return ''; }"""
# The golden target's choice siblings (V4) and same-named controls in sibling records (V4c), in document order.
_KIN_JS = """(el, [roleJs, max]) => {
  const roleOf = eval(roleJs), norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
  const name = (e) => norm(e.tagName === 'INPUT' ? '' : e.innerText) || norm(e.getAttribute('aria-label')) || (e.labels && e.labels[0] ? norm(e.labels[0].innerText) : '');
  const role = roleOf(el), input = el.tagName === 'LABEL' && el.control ? el.control : el;
  const toggle = el.hasAttribute('aria-pressed');
  let choices = [];
  if (['radio', 'checkbox', 'option', 'switch', 'menuitemradio', 'menuitemcheckbox'].includes(role) || toggle) {
    let pool;
    if (input.type === 'radio' && input.name) pool = [...document.getElementsByName(input.name)];
    else {
      const box = input.closest('[role=radiogroup],[role=group],[role=listbox],[role=toolbar],[role=menu],fieldset') || (input.parentElement && input.parentElement.parentElement);
      pool = box ? [...box.querySelectorAll('*')].filter((x) => toggle ? x.hasAttribute('aria-pressed') : x.tagName !== 'LABEL' && roleOf(x) === roleOf(input)) : [];
    }
    choices = pool.filter((x) => x !== input && x !== el).map((x) => el.tagName === 'LABEL' && x.labels && x.labels[0] ? x.labels[0] : x).slice(0, max);
  }
  const nm = name(el); let rows = [];
  for (let c = el.parentElement; nm && c && c !== document.body; c = c.parentElement) {
    const p = c.parentElement; if (!p) break;
    const same = (x) => [...x.querySelectorAll(el.tagName)].find((y) => name(y) === nm);
    const sib = [...p.children].filter((x) => x !== c && x.tagName === c.tagName);
    const hits = sib.map(same).filter(Boolean);
    if (hits.length) { rows = hits.slice(0, max); break; }
  }
  return [role, choices, rows];
}"""
_PAGE_TEXT = "() => [document.body ? document.body.innerText : '', ...[...document.querySelectorAll('option')].map((o) => o.text), ...[...document.querySelectorAll('input,textarea')].map((i) => i.value || i.placeholder || '')].join('\\n')"


def _role_of(h) -> dict:
    """{'role': the element's role} for handle h, or {} when it cannot be read."""
    try:
        r = h.evaluate(_ROLE_JS)
    except Exception:
        return {}
    return {'role': r} if r else {}


def _as_step(page, h) -> dict | None:
    """A click step that resolves to the element behind handle h (with nth when its name is shared), or None."""
    try:
        name = h.evaluate("(e) => { const n = (s) => (s || '').replace(/\\s+/g, ' ').trim(); return n(e.tagName === 'INPUT' ? '' : e.innerText) || n(e.getAttribute('aria-label')) || (e.labels && e.labels[0] ? n(e.labels[0].innerText) : ''); }")
        if not name:
            return None
        cands = _candidates(page, {'click': name}, name)
        k = next((i for i, c in enumerate(cands) if c.evaluate('(e, t) => e === t || e.contains(t) || t.contains(e)', h)), None)
    except Exception:
        return None
    if k is None:
        return None
    return {'click': name, **({'nth': k} if len(cands) > 1 else {})}



_FIELD_JS = """(e) => ({type: (e.type || '').toLowerCase(), min: e.getAttribute('min'), max: e.getAttribute('max'),
  pattern: e.getAttribute('pattern'), maxlength: e.maxLength > -1 ? e.maxLength : null})"""

# V4 decision buttons: the other enabled buttons with another name in the button's nearest
# container (form, dialog, tr, or role form/dialog/row/region/main/complementary; else the nearest ancestor holding two
# or more enabled buttons, never body), ordered by closeness, then document order. null: no container.
_DECIDE_JS = """(el, max) => {
  const SEL = 'button, input[type=button], input[type=submit], input[type=reset], [role=button]';
  const plain = (x) => x.matches(SEL) && !x.hasAttribute('aria-pressed');
  const enabled = (x) => !x.matches(':disabled') && !x.closest('[aria-disabled=true]');
  const shown = (x) => { const r = x.getBoundingClientRect(); return r.width >= 2 && r.height >= 2 && getComputedStyle(x).visibility === 'visible'; };
  const nm = (x) => ((x.tagName === 'INPUT' ? x.value : x.innerText) || x.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
  if (!plain(el)) return null;
  const top = (c) => !c || c === document.body || c === document.documentElement;
  let box = el.parentElement && el.parentElement.closest('form, dialog, tr, [role=form], [role=dialog], [role=row], [role=region], [role=main], [role=complementary]');
  if (top(box)) {
    box = null;
    for (let c = el.parentElement; !top(c); c = c.parentElement)
      if ([...c.querySelectorAll(SEL)].filter((x) => plain(x) && enabled(x)).length >= 2) { box = c; break; }
  }
  if (!box) return null;
  const depth = (x) => { let d = 0; for (let n = x; n; n = n.parentElement) d++; return d; };
  const shared = (x) => { let a = x; while (a && !a.contains(el)) a = a.parentElement; return a ? depth(a) : 0; };
  const me = nm(el);
  const sib = [...box.querySelectorAll(SEL)].filter((x) => x !== el && plain(x) && enabled(x) && shown(x) && nm(x) && nm(x) !== me);
  return sib.map((x, i) => [x, shared(x), i]).sort((a, b) => b[1] - a[1] || a[2] - b[2]).slice(0, max).map((a) => a[0]);
}"""


def _prober(task: dict, info: list):
    """Observer for the probe walk: before each golden step, the target's role, select options, choice siblings,
    sibling-record controls, decision-button siblings and (for a fill) the field's type and limits; after each step,
    the URL and the visible text (for V12)."""
    steps = task.get('golden') or []

    def obs(page, k: int) -> None:
        rec = {'url': page.url, 'text': ''}
        try:
            rec['text'] = page.evaluate(_PAGE_TEXT)
        except Exception:
            pass
        if k < len(steps):
            s = steps[k]
            if any(a in s for a in ('click', 'select', 'fill')):
                try:
                    loc, _ = resolve(page, s)
                    if loc is not None:
                        if 'fill' in s:
                            rec['field'] = loc.evaluate(_FIELD_JS)
                        if 'select' in s:
                            rec['options'] = loc.evaluate('(e) => e.tagName === "SELECT" ? [...e.options].map((o) => o.label || o.text) : []')
                        rec['role'] = loc.evaluate(_ROLE_JS)
                        if 'click' in s:
                            rec['n_matches'] = len(_candidates(page, s, str(s['click'])))
                            arr = loc.evaluate_handle(_KIN_JS, [_ROLE_JS, VARIANTS_MAX])
                            props = arr.get_properties()
                            for key, idx in (('choices', '1'), ('rows', '2')):
                                hs = [x.as_element() for x in props[idx].get_properties().values()]
                                rec[key] = [st for st in (_as_step(page, h) for h in hs if h) if st and (st['click'], st.get('nth')) != (s['click'], s.get('nth'))]
                            if rec['role'] == 'button' and not rec['choices']:
                                dec = loc.evaluate_handle(_DECIDE_JS, VARIANTS_MAX)
                                if dec.evaluate('(x) => x === null'):
                                    rec['buttons'] = None
                                else:
                                    hs = [x.as_element() for x in dec.get_properties().values()]
                                    rec['buttons'] = [dict(st, **_role_of(h)) for h, st in ((h, _as_step(page, h)) for h in hs if h) if st]
                except Exception:
                    pass
        info.append(rec)
    return obs


OFF_VOCAB = ('role', 'hover', 'drag')       # V1: outside the request's golden vocabulary
COORD_KEYS = ('x', 'y', 'coords', 'coordinates', 'position', 'point', 'offset')


def _off_vocabulary(task: dict) -> list[str]:
    """V1: golden steps use click, fill, select, key, scroll plus nth. A role, hover, drag or
    coordinate key is RED (scroll keeps its own x/y amounts)."""
    out = []
    for i, st in enumerate(task.get('golden') or [], 1):
        if not isinstance(st, dict):
            continue
        keys = [k for k in st if k in OFF_VOCAB or (k in COORD_KEYS and not ('scroll' in st and k in ('x', 'y')))]
        if keys:
            out.append(f'golden step {i} {step_desc(st)} carries {keys}, outside the action vocabulary (click, fill, select, key, scroll, nth): a replayer may ignore or misread it. Name the target by its visible text and disambiguate with "nth" (0-based, document order)')
    return out



def _nav_index(task: dict, info: list) -> list[int]:
    """V3(b): 0-based indices of the golden actions whose target has role link or tab, or that open a page
    (never a fill, select, drag or a click on a button, menuitem or choice)."""
    out = []
    for i, s in enumerate(task.get('golden') or []):
        if any(a in s for a in ('fill', 'select', 'drag')):
            continue
        role = info[i].get('role') if i < len(info) else None  # the page's role, never a step's role key
        opened = i + 1 < len(info) and urlsplit(info[i + 1]['url'])[1:3] != urlsplit(info[i]['url'])[1:3]
        if role in NAV_ROLES or (opened and role not in NOT_NAV_ROLES):
            out.append(i)
    return out


NO_JMESPATH = ('has no JMESPath eval, so no wrong value could ever fail it and its replay checks prove nothing: add a '
               'JMESPath eval that reads what the task changes (an llm_judge rubric is checked for shape only)')

START_LIMIT_S = 60   # V16: a browser or server gets 60 s to start


def _nav_steps(task: dict, info: list) -> list[dict]:
    """The navigate-only replay's steps (V3)."""
    golden = task.get('golden') or []
    return [golden[i] for i in _nav_index(task, info)]


def _seen(info: list) -> list[str]:
    """seen[i] = text visible before golden step i+1."""
    return [r.get('text', '') for r in info]


def check_task(browser, cfg, env, task, log, wrong: bool=True, warns: list | None=None, port: bool=False, ctx: dict | None=None, served: set | None=None, visited: set | None=None, record: dict | None=None, contract_eval: str | None=None) -> list[str]:
    """The golden walk's checks for one task: V17 draft material and V1 vocabulary and step budgets (static), V2
    reference solution, V3 null agents, V12 grounding, plus unscored evals. Returns RED lines; fills
    ctx[task id] = (floor, final, snaps) for wrong_pass."""
    tid, golden = task['id'], task.get('golden') or []
    red = [f'{tid} V17 draft: {m}' for m in _draft(task)]
    if red:
        return red
    red += [f'{tid} {m}' for m in unscored_evals(task)]
    if not _jm(task):
        red.append(f'{tid} V2 {NO_JMESPATH}')
    env.start(int(task.get('seed', 0)), tid, task_clock(cfg, task))
    floor = env.state()
    if _full(evaluate(task, floor)):   # each eval the reset state passes: check_counterexamples, run beside this
        red.append(f'{tid} V3 empty state passes: the reset state already makes every eval hold, so doing nothing scores 1.0. Make an eval check what the task changes')
    red += [f'{tid} V1 {m}' for m in _off_vocabulary(task)]
    cap, n = task.get('max_steps'), gestures(golden)
    if isinstance(cap, int) and cap < STEP_CAP_RATIO * n:
        red.append(f'{tid} V1 step cap: max_steps {cap} is under {STEP_CAP_RATIO}x the {n} golden actions (a select or fill counts two: open the list, then pick; click the field, then type): an agent needs room beyond the shortest path; set max_steps to at least {STEP_CAP_RATIO * n}')
    if isinstance(cap, int) and n > BUDGET_RATIO * cap:
        red.append(f'{tid} over {BUDGET_RATIO:.0%} of cap: the golden path spends {n} of max_steps {cap} gestures (a select or fill counts two), leaving no room for a wrong turn; recompute the cap or shorten the path the way the recording does it')
    snaps, info, vecs = [], [], []
    mred, mwarn = milestones.schema_problems(task, cfg)   # tasks with "milestones" (milestones.py)
    red += mred
    for w in mwarn:
        log(f'WARN {w}')
    if warns is not None:
        warns += mwarn
    mobs = milestone_observer(env, task, vecs) if task.get('milestones') and not mred else None
    probe = _prober(task, info)
    obs = probe if mobs is None else (lambda page, k: (mobs(page, k), probe(page, k)))
    res, ev = run_walk(browser, cfg, env, task, golden, snapshots=snaps, observer=obs, served=served)
    final = res['final_state'] or {}
    if visited is not None:
        visited |= {route_shape(r['url']) for r in res['steps']} | {route_shape(r['url']) for r in info}
    if not res['ok']:
        red += [f'{tid} V2 {f}' for f in res['failures'][:3]]
    elif _jm(task) and not _full(ev):
        bad = [f"{r['desc']} (got {str(r['got'])[:60]!r})" for r in ev['evals'] if r['ok'] is False]
        red.append(f'{tid} V2 golden fails eval: the golden walk finished but {bad[:3]} do not hold; make the UI save what the eval reads')
    log(f'{tid} golden {"ok" if res["ok"] else "FAILED"} score {_score(ev)} ({len(golden)} actions)')
    if mobs and res['ok']:   # each milestone is first reached at the golden step that carries its mark
        got = milestones.reached(vecs)
        log(f'{tid} milestones: ' + ', '.join(f"{m['name']!r} step {'never' if g is None else g}" for m, g in zip(task['milestones'], got)))
        red += milestones.firing_problems(task, vecs)
    if contract_eval:
        try:
            r = subprocess.run(shlex.split(contract_eval) + [cfg['base_url']], capture_output=True, text=True)
            log(f'contract: {tid} {"PASS" if r.returncode == 0 else "FAIL"}')
        except OSError as e:
            log(f'contract: {tid} FAIL ({e})')
    red += [f'{tid} V12 {m}' for m in unseen_numbers(task, floor, _seen(info))]
    if res['ok']:
        nav = _nav_steps(task, info)
        nres, nev = run_walk(browser, cfg, env, task, nav)
        if _full(nev):
            red.append(f'{tid} V3 navigation-only passes: following only its {len(nav)} link/tab/page-opening actions makes every eval hold. Evals must check what the task changes, not where the agent ends up')
    if record is not None:
        record[tid] = {'ok': not red, 'final': state_hash(final)}
    if ctx is not None and wrong and res['ok']:
        ctx[tid] = (floor, final, snaps)
    return red


def _mask(state, paths):
    st = copy.deepcopy(state)
    for p in sorted(paths, key=len):
        if _at(st, p[:-1]) is not None:
            _put(st, p, None)
    return st


def _differ(a, b, path=()):
    """Leaf paths where two states differ (a list of another length counts as its own path)."""
    if isinstance(a, dict) and isinstance(b, dict):
        for k in set(a) | set(b):
            yield from _differ(a.get(k), b.get(k), path + (k,))
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            yield from _differ(x, y, path + (i,))
    elif a != b:
        yield path


def _restore(state: dict, src: dict, paths: list) -> dict:
    """A copy of `state` with the value `src` holds at each of `paths` put back."""
    st = copy.deepcopy(state)
    for p in paths:
        _put(st, p, copy.deepcopy(_at(src, p)))
    return st


def _replay_diff(task: dict, floor: dict, fin: dict, fin2: dict | None, ev: dict | None, snaps: list) -> dict:
    """V10 between the first golden walk (end state fin, its eval result ev, the state after each step in snaps) and
    another (end state fin2). diffs: the leaf paths that differ. missing: those fin2 leaves at the reset value where fin
    holds another, a write that did not land, whatever the key is called. hard: the missing paths a lost eval reads plus
    the paths that are not a timestamp or generated id. reads: the evals whose query still reads differently once the hard paths are put back,
    so only a timestamp or generated id tells them apart. lost: the evals fin passes and fin2 fails. land: the missing
    paths a lost eval reads. k: the golden step after which the last of them took its value."""
    out = {'diffs': [], 'missing': [], 'hard': [], 'reads': [], 'lost': [], 'land': [], 'k': None}
    if fin2 is None:
        return out
    diffs = list(_differ(fin, fin2))
    missing = [p for p in diffs if p and _at(fin2, p) == _at(floor, p) != _at(fin, p)]
    lost = _lost_evals(ev, evaluate(task, fin2))
    qs = [e.get('query', '') for e in _jm(task) if (e.get('description') or e.get('query')) in lost]
    land = [p for p in missing if any(_search(q, fin2) != _search(q, _restore(fin2, fin, [p])) for q in qs)]
    if not land and missing and any(_search(q, fin2) != _search(q, _restore(fin2, fin, missing)) for q in qs):
        land = list(missing)   # a lost eval reads several dropped writes together: no one alone changes it
    # a missing path a lost eval reads is hard whatever its name; a missing stamp no lost eval reads (a timer that
    # fired before one walk's read) is judged by its name like any other difference
    hard = land + [p for p in diffs if p not in land and not _volatile(p, _at(fin, p), _at(fin2, p))]
    back = _restore(fin2, fin, [p for p in hard if p])
    out.update(diffs=diffs, missing=missing, hard=hard, lost=lost, land=land,
               reads=[e.get('description') or e.get('query') for e in _jm(task) if _search(e.get('query', ''), fin) != _search(e.get('query', ''), back)],
               k=_landing_step(floor, snaps, land) if land else None)
    return out


def _v10_msg(task: dict, s: dict, floor: dict, snaps: list) -> tuple[str, str]:
    """V10 (verdict, message) from two golden walks when no third walk is run (s: _replay_diff)."""
    if not s['hard'] and not s['reads']:
        return ('GREEN', f'two golden replays agree ({len(s["diffs"])} timestamp/id field(s) excluded)')
    fmt = lambda ps: [_fmt(p) for p in ps[:4]]
    parts, gone = ([], [p for p in s['missing'] if p in s['hard']])
    if gone:
        k = _landing_step(floor, snaps, gone)
        who = f'step {k} {step_desc((task.get("golden") or [])[k - 1])}' if k else 'a golden step'
        parts.append(f'{who} did not land on the second golden replay ({fmt(gone)} stays at the reset value there): make the step write every time it is taken')
    differ = [p for p in s['hard'] if p not in gone]
    if differ:
        parts.append(f'the value differs between walks at {fmt(differ)}: compare something the task decides, or make the app write the same value')
    if s['reads']:
        parts.append(f'eval(s) {s["reads"][:3]} read a value that differs between two identical replays (a timestamp or generated id): compare something the task decides')
    return ('RED', '; '.join(parts))


def _v10_third(task: dict, s: dict, c, floor: dict, fin: dict, ev: dict | None, snaps: list) -> str:
    """The V10 RED message when the second walk fails an eval because golden step s['k'] did not land, counted with a
    third walk `c` (a finished job). One agreeing walk cannot tell a lost input from an app that drops the write now
    and then, so the verdict stays RED whatever the third walk shows."""
    k = s['k']
    what = f'step {k} {step_desc((task.get("golden") or [])[k - 1])}'
    eff = f'its effect at {[_fmt(p) for p in s["land"][:3]]}'
    fin3 = None if c.error else (c.res or {}).get('final_state')
    agree = False
    if fin3 is None:
        msg = (f'{what} did not land on the second golden replay ({eff} stays at the reset value there), so eval(s) {s["lost"][:3]} fail '
               f'there and hold on the first; a third replay, run to count how often, did not finish ({c.error or "it returned no end state"})')
    else:
        s3 = _replay_diff(task, floor, fin, fin3, ev, snaps)
        lost3, h3 = (s3['lost'], s3['hard'])
        n = 1 + bool(lost3)
        agree = not lost3 and not h3
        msg = (f'{what} did not land in {n} of 3 golden walks ({eff} stays at the reset value there), so eval(s) {s["lost"][:3]} fail on '
               + ('those walks' if n > 1 else 'that walk') + ' and hold on the first'
               + (f'; the third walk passes every eval but ends differently at {[_fmt(p) for p in h3[:3]]}' if h3 and not lost3 else ''))
    return (msg + '. Either the app drops the write some of the time (a race with its own timer, randomness), or the step\'s '
            'input arrived while the screen was still being replaced, which an agent acting as fast meets too. Make the step '
            'write every time it is taken, and let the screen take input as soon as it shows'
            + ('. Walks 1 and 3 agree: rerun the check once; if it passes twice, it was this host' if agree else ''))


def _lost_evals(ev: dict | None, ev2: dict | None) -> list:
    """Descriptions of the evals the first replay passes and the second fails."""
    if not ev or not ev2:
        return []
    ok = {r['i'] for r in ev['evals'] if r['ok'] is True}
    return [r['desc'] for r in ev2['evals'] if r['ok'] is False and r['i'] in ok]


def _landing_step(start: dict, snaps: list, paths: list) -> int | None:
    """The 1-based golden step after which the last of `paths` took the value the replay ends with (snaps: the state
    after each step), or None when no snapshot shows it."""
    k, prev = (None, start)
    for i, s in enumerate(snaps, 1):
        if any(_at(prev, p) != _at(s, p) for p in paths):
            k = i
        prev = s
    return k


def _volatile(path, a, b) -> bool:
    """A timestamp or generated id (V10 excludes only these)."""
    keys = [k for k in path if isinstance(k, str)]
    vals = [v for v in (a, b) if v is not None]
    return bool(keys and VOLATILE.search(keys[-1])) or (bool(vals) and all(isinstance(v, (str, int, float)) and not isinstance(v, bool) and _STAMP_VALUE.search(str(v)) for v in vals))


class _Pool:
    """Workers, each with its own Playwright, browser and server (V16). Jobs run in priority order (task,
    phase, state-changing first). Every wait is bounded: a browser that does not start in START_LIMIT_S leaves its
    worker out, and a job waited on gives up when no job has finished for `stall_s`."""

    def __init__(self, cfg: dict, urls: list[str], stall_s: float):
        import queue
        import threading
        self.q, self.cfg, self.threads, self.seq = (queue.PriorityQueue(), cfg, [], itertools.count())
        self.stall_s, self.last, self.errors, self.ready = (stall_s, time.monotonic(), {}, {})
        for u in urls:
            ev = threading.Event()
            t = threading.Thread(target=self._run, args=(u, ev), daemon=True)
            self.ready[u] = ev
            t.start()
            self.threads.append(t)
        t0 = time.monotonic()
        for u, ev in self.ready.items():
            ev.wait(max(0.0, START_LIMIT_S - (time.monotonic() - t0)))
            if not ev.is_set():
                self.errors.setdefault(u, f'the browser did not start within {START_LIMIT_S} s')
        self.alive = [u for u, ev in self.ready.items() if ev.is_set() and u not in self.errors]

    def _run(self, url: str, ready) -> None:
        pw = browser = None
        cfg, env = (dict(self.cfg, base_url=url), Env(url))
        try:
            try:
                pw, browser = open_browser()
            except Exception as e:
                self.errors[url] = f'the browser could not start ({type(e).__name__}: {str(e)[:160]})'
                return
            finally:
                ready.set()
            while True:
                _, _, job = self.q.get()
                if job is None:
                    return
                try:
                    job(browser, cfg, env)
                except Exception as e:  # recorded on the job; the worker keeps going
                    job.error = f'{type(e).__name__}: {str(e)[:160]}'
                finally:
                    self.last = time.monotonic()
                    job.done.set()
        finally:
            for f in ((browser.close if browser else None), (pw.stop if pw else None)):
                try:
                    f and f()
                except Exception:
                    pass

    def submit(self, job, key=(0,)):
        self.q.put((key, next(self.seq), job))
        return job

    def wait(self, job) -> None:
        while not job.done.wait(1.0):
            if not any(t.is_alive() for t in self.threads):
                job.error = job.error or 'no replay worker is left (its browser stopped)'
                return
            if time.monotonic() - self.last > self.stall_s:
                job.error = job.error or f'no replay finished for {self.stall_s:.0f} s (a replay hangs)'
                return

    def close(self):
        for _ in self.threads:
            self.q.put(((float('inf'),), next(self.seq), None))
        for t in self.threads:
            t.join(START_LIMIT_S)


class _Job:
    """One replay from reset. After it, reset again: the state must equal the reset state (V11). `at` is the 0-based
    golden step the variant changed (None for a V5 drop); `typed` is the text the changed fill must leave in its field."""

    def __init__(self, task, check, label, steps, prio=0, probe=False, budget=None, at=None, kind=None, alt=None, typed=None):
        import threading
        self.task, self.check, self.label, self.steps, self.prio = (task, check, label, steps, prio)
        self.probe, self.budget, self.done = (probe, budget, threading.Event())
        self.at, self.kind, self.alt, self.typed = (at, kind, alt, typed)
        self.res = self.ev = self.error = self.after = self.url = None
        self.info, self.snaps, self.skipped, self.unentered = ([], [], False, None)

    def _watch(self):
        """After the changed fill: the field must hold what was typed ("cannot be entered" otherwise, V4)."""
        step = self.steps[self.at]

        def obs(page, k: int) -> None:
            if k == self.at + 1:
                try:
                    loc, _ = resolve(page, step)
                    got = loc.input_value() if loc is not None else None
                    if got is not None and got != self.typed:
                        self.unentered = got
                except Exception:
                    pass
        return obs

    def __call__(self, browser, cfg, env):
        b = self.budget
        if b is not None:
            if b.get('began') is None:
                b['began'] = time.monotonic()
            if time.monotonic() - b['began'] > b['s']:
                self.skipped = True
                return
        self.url = cfg['base_url']
        obs = _prober(self.task, self.info) if self.probe else self._watch() if self.typed is not None else None
        self.res, self.ev = run_walk(browser, cfg, env, self.task, self.steps, snapshots=self.snaps if self.probe else None, observer=obs, unread=self.probe)
        env.start(int(self.task.get('seed', 0)), self.task['id'], task_clock(cfg, self.task))
        self.after = env.state()
        if b is not None:
            b['ended'] = max(b.get('ended') or 0, time.monotonic())

    def stopped_early(self) -> bool:
        """The replay stopped at or before its own changed step, or the changed field did not take the value: the
        variant was not run (V4: "could not be run")."""
        if self.unentered is not None:
            return True
        if self.at is None or not self.res or self.res['ok']:
            return False
        failed = next((s['i'] for s in self.res['steps'] if not s['ok']), None)
        return failed is not None and failed <= self.at + 1


STOP_KINDS = (('covered', r'is covered by'), ('ambiguous', r'\bambiguous'), ('not usable', r'cannot use it'),
              ('not found', r'no visible|no match|"nth": \d+ but only|nth \d+ picks'))


def stop_kind(res: dict | None) -> str:
    """The kind of do_step failure that stopped a replay: covered, ambiguous, not usable, not found, or failed."""
    fail = next(iter((res or {}).get('failures') or []), '')
    return next((k for k, pat in STOP_KINDS if re.search(pat, fail)), 'failed')


def retry_step(step: dict) -> dict:
    """A sibling decision click to try once more: the probe's role, pinned to its position (nth 0 when its name was
    the only one at probe time)."""
    return {**step, 'nth': int(step.get('nth', 0))}


def decision_pinned(task: dict) -> bool:
    """TL3's points-3 decision eval reads the decision field with one expected value (one string, one compared literal
    expected true, or a bare flag on a named field: no != or ordering comparison), so every other decision fails it."""
    from task_lint import decision_answer, decisions
    a = decision_answer(task)
    if a is None:
        return False
    if a[0] == 'flag':
        return not re.search(r'!=|[<>]', re.sub(r'\[\?[^\]]*\]', '', str(decisions(task)[0].get('query') or '')))
    return len(a[1]) == 1 and (a[0] == 'str' or a[2] is True)


def default_is_answer(task: dict, golden: list[dict], info: list, drops: dict) -> list[str]:
    """V5: a golden decision step (a select, or a click on one of several choices) whose left-out replay ends in the
    golden end state, while the option it picks is the decision eval's answer: the field already holds the answer
    before anyone chooses, so a run that never decides passes the decision eval."""
    from task_lint import decision_answer
    a = decision_answer(task)
    if a is None or a[0] == 'flag':
        return []
    want = {_norm(x) for x in a[1]} - {''}
    out = []
    for i, got in sorted(drops.items()):
        if got != 'same' or i >= len(golden):
            continue
        s, rec = golden[i], (info[i] if i < len(info) else {}) or {}
        v = s.get('option') if 'select' in s else s.get('click') if ('click' in s and (rec.get('choices') or rec.get('buttons'))) else None
        k = _norm(v) if v is not None else ''
        if k and any(k == w or (min(len(k), len(w)) >= 4 and (k.startswith(w) or w.startswith(k))) for w in want):
            out.append(f'golden step {i + 1} {step_desc(s)} left out still ends in the golden end state: the decision '
                       'field already holds the answer before the agent chooses, so a run that never decides passes the '
                       'decision eval. Start the field empty (a placeholder such as "Select...") or on no decision')
    return out


def _pts(e: dict) -> float:
    try:
        return float(e.get('points', 1))
    except (TypeError, ValueError):
        return 1.0


def flip_unrun(task: dict, label: str, kinds: list[str]) -> tuple[str, str]:
    """(verdict, msg) for a decision-button flip whose sibling click could not run, first try and retry."""
    how = f'the sibling click was {kinds[0]}' + (f', and {kinds[1]} on a retry with its role and nth' if len(kinds) > 1 else '')
    if decision_pinned(task):
        return ('WARN', f'{label}: could not be run ({how}), so the flip was not replayed; the points-3 decision eval '
                        'expects one value of the decision field, so any other decision fails it (proven statically)')
    return ('RED', f'decision flip unproven: {label} could not be run ({how}) and no points-3 eval expects one value of '
                   'the decision field. Make the other decision button clickable where the golden one is (its own text, '
                   'or an nth), or check the decision field with one expected value')


def _row(check, verdict, task, msg) -> dict:
    return {'check': check, 'verdict': verdict, 'task': task, 'msg': msg}


def v18_row(tid: str, unread: list[str]) -> dict:
    """V18 replies read, on the golden replay: GREEN, or a RED (class BAR: holds the build, never parks) naming the unread replies. Never a V2 RED:
    the close-out parks a task on a V2 RED, and this is an app-wide defect. A row for every passing golden replay, or
    check_tasks reports V18 "not run" for each clean task."""
    if not unread:
        return _row('V18', 'GREEN', tid, 'every fetch reply the golden replay got was read')
    names = unread if tid == '*' else unread[:3]   # the '*' row names every line: a --task run reads it back
    return _row('V18', 'RED', tid, f"the app never reads the reply of {', '.join(names)}: a failed save goes "
                "unnoticed (check r.ok and read the body, e.g. await r.json()), and the request stays open, so the page "
                "never reaches network idle: every scripted step then waits out its full settle time, which makes each "
                "replay of a long task about ten times slower and leaves this check less room to try wrong runs. Fix it "
                "in the app's fetch helper (one line), never by changing the task")



# V7 case/spacing: a WARN (never a hold on the build), for the variant and for a saved correct run alike
V7_NORM_REMEDY = ('an agent typing it in other case or spacing is right; compare the typed text with an exact '
                  'normalised-value eval, norm(<field>) == the normalised value (lower case, single spaces, trimmed), as '
                  'bench_common documents; never change the value the app stores or shows, and never loosen the eval (a '
                  'contains or partial text eval also passes a wrong value)')


def _as_golden_text(x, g):
    """x with every string that equals the golden end state's string at the same place apart from case and spacing
    replaced by the golden's; anything else (another value, another shape or list length) is left as it is."""
    if isinstance(x, str) and isinstance(g, str):
        return g if ' '.join(x.split()).lower() == ' '.join(g.split()).lower() else x
    if isinstance(x, dict) and isinstance(g, dict):
        return {k: _as_golden_text(v, g[k]) if k in g else v for k, v in x.items()}
    if isinstance(x, list) and isinstance(g, list) and len(x) == len(g):
        return [_as_golden_text(a, b) for a, b in zip(x, g)]
    return x


def case_space_only(t: dict, end: dict, gold: dict | None) -> bool:
    """True when the end state fails an eval only because a text differs from the golden end state's in case or
    spacing: with those texts as the golden has them, every eval holds."""
    if not isinstance(gold, dict) or not isinstance(end, dict):
        return False
    fixed = _as_golden_text(end, gold)
    return fixed != end and _full(evaluate(t, fixed))


def v18_rows(unread: dict[str, list[str]], app_wide: set | None = None) -> list[dict]:
    """V18 rows for {task id: unread reply lines of its passing golden replay}. A line left unread on the golden
    replay of every task (2 or more) is one fault in the app's fetch helper, so it is one environment-wide RED row
    (task '*'), not one per task; each task keeps its own row for the lines that are its own (GREEN when none is).
    app_wide: the lines the newest full check reported on its '*' row (build_hold.app_wide_unread), so a --task run,
    which sees one task, reports them as the '*' row too instead of as that task's own fault."""
    common = set.intersection(*(set(v) for v in unread.values())) if len(unread) >= 2 else set()
    common |= {u for v in unread.values() for u in v if u in (app_wide or ())}
    if not common:
        return [v18_row(tid, u) for tid, u in unread.items()]
    shared = list(dict.fromkeys(u for v in unread.values() for u in v if u in common))
    rows = [v18_row('*', shared)]
    for tid, u in unread.items():
        own = [x for x in u if x not in common]
        rows.append(v18_row(tid, own) if own else _row('V18', 'GREEN', tid, 'every fetch reply the golden replay got '
                    'was read, apart from the one every task leaves unread (reported once, task *)'))
    return rows

NUM_TEXT = re.compile(r'^([+-]?)(\d+)(?:\.(\d+))?$')


DATE_PATTERNS = (('ymd', re.compile(r'^(\d{4})-(\d{1,2})-(\d{1,2})$')), ('mdy', re.compile(r'^(\d{1,2})/(\d{1,2})/(\d{4})$')),
                 ('dmy', re.compile(r'^(\d{1,2})/(\d{1,2})/(\d{4})$')))


def _num_step(text: str, delta: int) -> str:
    sign, ip, fp = NUM_TEXT.match(text.strip()).groups()
    from decimal import Decimal
    v = Decimal(text.strip()) + delta
    d = len(fp or '')
    body = f'{abs(v):.{d}f}'
    ipart, _, frac = body.partition('.')
    if len(ip) > 1 and ip.startswith('0'):
        ipart = ipart.zfill(len(ip))
    return ('-' if v < 0 else '+' if sign == '+' else '') + ipart + ('.' + frac if d else '')


def _date_step(text: str, delta: int) -> str | None:
    import datetime as dt
    for kind, rx in DATE_PATTERNS:
        m = rx.match(text.strip())
        if not m:
            continue
        a, b, c = m.groups()
        y, mo, d = {'ymd': (a, b, c), 'mdy': (c, a, b), 'dmy': (c, b, a)}[kind]
        try:
            day = dt.date(int(y), int(mo), int(d)) + dt.timedelta(days=delta)
        except ValueError:
            continue  # not a date in this pattern: try the next (DD/MM after MM/DD)
        pad = lambda n, like: str(n).zfill(len(like))  # noqa: E731
        if kind == 'ymd':
            return f'{day.year:04d}-{pad(day.month, b)}-{pad(day.day, c)}'
        if kind == 'mdy':
            return f'{pad(day.month, a)}/{pad(day.day, b)}/{day.year:04d}'
        return f'{pad(day.day, a)}/{pad(day.month, b)}/{day.year:04d}'
    return None


def _enterable(v: str, field: dict | None) -> bool:
    """V4: a value cannot be entered when it breaks the field's min, max, pattern or maxlength."""
    f = field or {}
    if f.get('maxlength') is not None and len(v) > int(f['maxlength']):
        return False
    if f.get('pattern'):
        try:
            if not re.fullmatch(f['pattern'], v):
                return False
        except re.error:
            pass
    for k, ok in (('min', lambda x, lim: x >= lim), ('max', lambda x, lim: x <= lim)):
        lim = f.get(k)
        if lim in (None, ''):
            continue
        try:
            if NUM_TEXT.match(v.strip()) and not ok(float(v), float(lim)):
                return False
        except ValueError:
            pass
        if re.match(r'^\d{4}-\d{2}-\d{2}$', v) and re.match(r'^\d{4}-\d{2}-\d{2}$', str(lim)) and not ok(v, str(lim)):
            return False
    return True


def _other_char(c: str) -> str:
    if c.isdigit():
        return str((int(c) + 1) % 10)
    if c.isalpha() and c.isascii():
        base = 'a' if c.islower() else 'A'
        return chr(ord(base) + (ord(c.lower()) - ord('a') + 1) % 26)
    return 'x' if c.isalpha() else c


def _wrong_by_kind(text: str, field: dict | None) -> list[str]:
    """V4 wrong values, first choice first: a number plus one (minus one when plus one cannot be
    entered) keeping width, zero padding and decimals; a date one day later (earlier) in the same pattern; other text
    reversed, a palindrome with its first letter or digit changed to another of the same kind. A second entry is the
    fallback used when the first cannot be entered at replay time."""
    t = text.strip()
    kind = (field or {}).get('type')
    if NUM_TEXT.match(t) and kind != 'date':
        up, down = _num_step(t, 1), _num_step(t, -1)
    elif kind == 'date' or _date_step(t, 1):
        up, down = _date_step(t, 1), _date_step(t, -1)
        if up is None:
            return [_perturb(text)]
    else:
        return [_perturb(text)]
    first = [v for v in (up, down) if _enterable(v, field)]
    return first + [v for v in (up, down) if v not in first] if first else [up, down]


def _seed_alt(text: str, floor: dict, final: dict):
    """V4: another value of the same field in the seed (the same key in a sibling record), never the
    record's own reset value (that is the dropped step, V5's case)."""
    cand = [p for p, v in _written(floor, final) if _norm(v) == _norm(text)] or [p for p, v in _leaves(final) if _norm(v) == _norm(text)]
    for p in cand[:1]:
        ident = _identity(floor)
        own = None
        for lp, k in ident.items():
            n = len(lp)
            if len(p) > n + 1 and tuple(p[:n]) == lp and isinstance(p[n], int):
                rec = _at(final, p[:n + 1])
                twin = next((r for r in _at(floor, lp) if isinstance(r, dict) and isinstance(rec, dict) and r.get(k) == rec.get(k)), None)
                own = _at(twin, p[n + 1:]) if twin is not None else None
        for i, key in enumerate(p):
            if isinstance(key, int) and isinstance(lst := _at(floor, p[:i]), list):
                for j, r in enumerate(lst):
                    w = _at(r, p[i + 1:])
                    if w is None or isinstance(w, (dict, list, bool)) or not str(w).strip():
                        continue
                    if _norm(w) != _norm(text) and (own is None or _norm(w) != _norm(own)):
                        return str(w)
                break
    return None


def _composed(task: dict, step: dict, floor) -> bool:
    """A fill's text the agent composes: in neither the goal nor the reset state. A text the goal dictates or the
    record holds is a value to copy, so an eval must read it even when a rubric also grades the note."""
    norm = lambda x: ' '.join(str(x).lower().split())
    t = norm(step.get('text', ''))
    if not t or t in norm(task.get('goal', '')):
        return False
    leaves, todo = [], [floor]
    while todo:
        x = todo.pop()
        if isinstance(x, dict):
            todo += list(x.values())
        elif isinstance(x, list):
            todo += x
        elif x is not None:
            leaves.append(norm(x))
    return not any(t in leaf for leaf in leaves)


def _rubric_reads(task: dict, step: dict) -> bool:
    """V4/V9: a free-text fill (6+ words) whose V9 coverage comes from an llm_judge rubric."""
    from check_tasks import check_free_text
    if len(str(step.get('text', '')).split()) < FREE_WORDS:
        return False
    rub = [e for e in task.get('evals') or [] if isinstance(e, dict) and e.get('type') == 'llm_judge']
    return bool(rub) and check_free_text({'goal': task.get('goal', ''), 'golden': [step], 'evals': rub}) == []


CX_EXPECT = ('fail', 'pass')


ORDER_ROLES = ('button', 'checkbox', 'switch')   # A19: same-page controls whose order a correct run may change
CORRECT_MAX = 3                                  # A19: at most this many reordered pairs per task


def _correct_runs(task: dict, floor: dict, info: list) -> list[tuple[str, list[dict]]]:
    """A19: correct runs a strong author expects to pass. (a) Two adjacent golden clicks on controls of the same kind
    that were both on the page before the first of them, with the page unchanged between them, swapped: an eval that
    fails on it checks an order the work does not need. (b) Each free-text fill (6+ words) cut down to the words it
    copies from the goal, the reset state or a screen shown before it: an eval that fails on it reads a word only the
    agent composes. Each is (label, steps)."""
    golden = task.get('golden') or []
    out: list[tuple[str, list[dict]]] = []
    for k in range(len(golden) - 1):
        a, b = golden[k], golden[k + 1]
        if len([x for x in out if x[0].startswith('steps')]) >= CORRECT_MAX:
            break
        if not ('click' in a and 'click' in b) or k + 1 >= len(info):
            continue
        ra, rb = info[k], info[k + 1]
        if ra.get('role') not in ORDER_ROLES or ra.get('role') != rb.get('role') or ra.get('url') != rb.get('url'):
            continue
        sib = {(c['click'], c.get('nth') or 0) for c in (ra.get('choices') or []) + (ra.get('rows') or [])}
        if (a['click'], a.get('nth') or 0) == (b['click'], b.get('nth') or 0) or (b['click'], b.get('nth') or 0) not in sib:
            continue   # only two sibling controls of one container (an Add then its Save keeps its order)
        steps = [dict(x) for x in golden]
        steps[k], steps[k + 1] = steps[k + 1], steps[k]
        out.append((f'steps {k + 1} and {k + 2} ({a["click"]!r}, {b["click"]!r}) in the other order', steps))
    seen = _seen(info)
    known = ' '.join([_norm_words(task.get('goal') or '')] + [_norm_words(v) for _, v in _leaves(floor) if isinstance(v, str)])
    for i, st in enumerate(golden):
        t = st.get('text') if 'fill' in st else None
        if not isinstance(t, str) or len(t.split()) < FREE_WORDS or not _composed(task, st, floor):
            continue
        src = known + ' ' + ' '.join(_norm_words(x) for x in seen[:i + 1])
        vocab = set(src.split())
        kept = [w for w in t.split() if all(x in vocab for x in _norm_words(w).split())]   # '03/14/2026', 'PA-1', '#'
        if not kept or len(kept) == len(t.split()):
            continue
        steps = [dict(x) for x in golden]
        steps[i]['text'] = ' '.join(kept)
        out.append((f'the text at step {i + 1} cut to the {len(kept)} word(s) it copies from the goal, the record or a screen', steps))
    return out


GOAL_OPTIONS_RED = 3   # A20: on-screen options of one control the goal may not name (2 is a WARN: "approve or deny")


def _goal_options(task: dict, info: list) -> int:
    """A20: the most on-screen options of one golden click's control the goal names: the clicked control with its
    probed sibling choices or decision buttons (all drawn on the page, so the agent reads them there)."""
    g = ' ' + _norm_words(task.get('goal') or '') + ' '
    best = 0
    for i, s in enumerate(task.get('golden') or []):
        rec = info[i] if i < len(info) else {}
        sib = [c['click'] for c in (rec.get('choices') or []) + (rec.get('buttons') or []) if c.get('click')]
        if 'click' not in s or not sib:
            continue
        labels = {_norm_words(x) for x in [s['click']] + sib}
        best = max(best, sum(1 for lab in labels if len(lab) >= 3 and f' {lab} ' in g))
    return best


def _goal_hands_values(task: dict, info: list) -> int:
    """A21: values the golden types into a short field or picks from an on-page list, that an eval checks, which the
    goal states although a screen the walk showed at or before that step already shows them: the lookup the task rests
    on is done for the agent. Ids the evals filter on (the records the goal names), free text (a rubric grades it) and
    native selects (their list is off screen, so a dictated option is named) aside."""
    goal = ' ' + _norm_words(task.get('goal') or '') + ' '
    evals = [e for e in task.get('evals') or [] if isinstance(e, dict) and e.get('type') == 'jmespath']
    checked = ' ' + ' '.join(_norm_words(e[k]) for e in evals for k in ('expected_value', 'contains_value')
                             if isinstance(e.get(k), str)) + ' '
    ids = set()
    for e in evals:
        for f in re.findall(r'\[\?[^\]]*\]', str(e.get('query') or '')):
            ids |= {_norm_words(x) for grp in re.findall(r"'([^']*)'|\"([^\"]*)\"|`([^`]*)`", f) for x in grp if x}
    seen = [' ' + _norm_words(x) + ' ' for x in _seen(info)]
    told = set()
    for i, st in enumerate(task.get('golden') or []):
        rec = info[i] if i < len(info) else {}
        v = st.get('text') if 'fill' in st else st.get('option') if 'select' in st and not rec.get('options') else None
        if not isinstance(v, str) or len(v.split()) >= FREE_WORDS:
            continue
        x = _norm_words(v)
        if len(x.replace(' ', '')) >= 3 and x not in ids and f' {x} ' in goal and f' {x} ' in checked and \
                any(f' {x} ' in t for t in seen[:i + 1]):
            told.add(x)
    return len(told)


def _norm_words(v) -> str:
    return ' '.join(re.sub(r'[^\w]+', ' ', str(v).lower()).split())


def _variants_for(task: dict, final: dict, floor: dict, info: list, deltas: list) -> list[dict]:
    """V4 (fill, select, choice), V4c and V5 variants: {check, label, steps, prio, at, kind, alt, typed}. prio 0 for a
    step that changed saved state (V16: first). Decision-button variants are built later (they need V5's result)."""
    golden, out = task.get('golden') or [], []
    for i, s in enumerate(golden):
        prio = 0 if (deltas and i < len(deltas) and deltas[i]) else 1
        rec = info[i] if i < len(info) else {}

        def sub(new, i=i):
            return golden[:i] + [new] + golden[i + 1:]
        if 'fill' in s and str(s.get('text', '')):
            text = str(s['text'])
            alt = _seed_alt(text, floor, final)
            vals = [alt] if alt is not None else _wrong_by_kind(text, rec.get('field'))
            out.append({'check': 'V4', 'label': f'step {i + 1} fill {s["fill"]!r} with {vals[0]!r} instead of {text!r}', 'steps': sub(dict(s, text=vals[0])),
                        'prio': 0, 'at': i, 'kind': 'fill', 'typed': vals[0],
                        'alt': [(f'step {i + 1} fill {s["fill"]!r} with {v!r} instead of {text!r}', sub(dict(s, text=v)), v) for v in vals[1:]]})
            words = text.split()
            if 2 <= len(words) < FREE_WORDS and any(c.isalpha() for c in words[-1]) and _contains_reads(task, final, text):
                # an eval that compares a short typed value by part passes a near miss (the right first name,
                # a wrong surname) that the reversed text never tries; the same text with only its last word changed
                # does. Free text (FREE_WORDS+ words) is left alone: a contains() phrase covering it is V9's rule
                near = ' '.join(words[:-1] + [_perturb(words[-1])])
                if near not in (text, vals[0]):
                    out.append({'check': 'V4', 'label': f'step {i + 1} fill {s["fill"]!r} with the near miss {near!r} instead of {text!r}', 'steps': sub(dict(s, text=near)),
                                'prio': 0, 'at': i, 'kind': 'fill', 'typed': near, 'alt': []})
        elif 'select' in s:
            full = rec.get('options') or []
            # from the option right after the golden one, wrapping round: the nearest wrong pick is tried first
            k = full.index(s.get('option')) + 1 if s.get('option') in full else 0
            opts = list(dict.fromkeys(o for o in full[k:] + full[:k] if o and o != s.get('option')))[:VARIANTS_MAX]
            if not opts:
                out.append({'check': 'V4', 'label': f'step {i + 1} select {s["select"]!r}: no other option to try', 'steps': None})
            for o in opts:
                out.append({'check': 'V4', 'label': f'step {i + 1} select {o!r} instead of {s.get("option")!r} in {s["select"]!r}', 'steps': sub(dict(s, option=o)), 'prio': 0, 'at': i, 'kind': 'select'})
        elif 'click' in s:
            for c in rec.get('choices') or []:
                out.append({'check': 'V4', 'label': f'step {i + 1} click the choice {c["click"]!r}{" (nth %d)" % c["nth"] if "nth" in c else ""} instead of {s["click"]!r}', 'steps': sub(c), 'prio': 0, 'at': i, 'kind': 'choice'})
            for c in rec.get('rows') or []:
                out.append({'check': 'V4c', 'label': f'step {i + 1} click {c["click"]!r} in another record (nth {c.get("nth", 0)}) instead of the golden one', 'steps': sub(c), 'prio': prio, 'at': i, 'kind': 'record'})
            m = rec.get('n_matches') or 0
            if m > 1:
                # two or more controls share this name: a run that clicks the neighbouring one did other work, so an
                # eval must tell the two apart (it reads which item changed, not only how many)
                k = int(s.get('nth', 0))
                alt = k + 1 if k + 1 < m else k - 1
                tried = {(c['click'], c.get('nth', 0)) for c in (rec.get('choices') or []) + (rec.get('rows') or [])}
                if alt >= 0 and (s['click'], alt) not in tried:
                    out.append({'check': 'V4c', 'label': f'step {i + 1} click the neighbouring {s["click"]!r} (nth {alt}) instead of nth {k}', 'steps': sub(dict(s, nth=alt)), 'prio': prio, 'at': i, 'kind': 'record'})
        out.append({'check': 'V5', 'label': f'golden step {i + 1} {step_desc(s)} left out', 'steps': golden[:i] + golden[i + 1:], 'prio': prio, 'at': None, 'kind': 'drop', 'drop': i})
    return out


SERVER_START_S = START_LIMIT_S


def _replay_ports(cfg: dict, n: int, root='.') -> list[int] | None:
    """n free loopback ports for replay servers: from config ports.range (the request's port slot, the only ports a
    sandboxed build may connect to) minus the main port and the base_url port; None when no range is configured (then
    any free port, port 0). A port is free when it binds now. Fewer than n when the range runs out."""
    import socket
    from urllib.parse import urlparse
    ports = cfg.get('ports') if isinstance(cfg.get('ports'), dict) else {}
    rng = ports.get('range')
    if not (isinstance(rng, (list, tuple)) and len(rng) >= 2):
        return None
    try:
        lo, hi = int(rng[0]), int(rng[1])
    except (TypeError, ValueError):
        return None
    skip = {ports.get('main')}
    try:
        skip.add(urlparse(str(cfg.get('base_url') or '')).port)
    except ValueError:
        pass
    from port_lease import lease  # D2: one lease shared with every other check, held until this process exits
    return lease(root, [p for p in range(lo, hi + 1) if p not in skip], n)


def _spawn_servers(root: Path, cfg: dict, n: int, log, sha: str | None=None) -> tuple[list[str], list, str | None, bool]:
    """Start n more instances of the project's app (config server_cmd, default `python3 server.py --port {port}`, as
    fidpack and verify_sharded start it), each on a free loopback port with its own process and state. Returns (urls,
    processes, None, False). When one fails, the ones that started before it keep running: (their urls, their
    processes, why, True), so the caller replays on fewer servers. ([], [], why, False) when the project names no way to
    start its app."""
    import socket
    from fidpack import DEFAULT_SERVER, server_argv
    if not cfg.get('server_cmd') and not (root / DEFAULT_SERVER.split()[1]).is_file():
        return ([], [], f'no server_cmd in clone/config.json and no {DEFAULT_SERVER.split()[1]} in the project', False)
    if sha is None:   # the base server's build, when it serves the working tree; else the caller names HEAD
        try:
            sha = (Env(cfg['base_url'], timeout=3).health() or {}).get('sha')
        except BenchError:
            sha = None
    procs, urls, why = ([], [], None)
    logs = root / 'clone' / 'evidence'
    logs.mkdir(parents=True, exist_ok=True)
    slot = _replay_ports(cfg, n, root)   # a sandbox allows only the request's port range: an ephemeral port is unreachable
    if slot is not None and len(slot) < n:
        log(f'replay servers: {len(slot)} free port(s) in ports.range for {n} extra worker(s)')
        n = len(slot)
    for i in range(n):
        if slot is not None:
            port = slot[i]
        else:
            with socket.socket() as so:
                so.bind(('127.0.0.1', 0))
                port = so.getsockname()[1]
        argv = server_argv(root, port)
        try:
            with open(logs / f'replay-server-{port}.log', 'w') as out:
                pr = subprocess.Popen(argv, cwd=root, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                      env={**os.environ, **({'BUILD_SHA': str(sha)} if sha else {})})
        except OSError as e:
            why = f'`{shlex.join(argv)}` could not start ({e})'
            break
        procs.append(pr)
        _LIVE.append(pr)
        url, t0 = (f'http://127.0.0.1:{port}', time.monotonic())
        while True:
            if pr.poll() is not None:
                why = f'`{shlex.join(argv)}` exited with {pr.returncode} before answering (see clone/evidence/replay-server-{port}.log)'
                break
            try:
                Env(url, timeout=2).health()
                break
            except BenchError:
                if time.monotonic() - t0 > SERVER_START_S:
                    why = f'`{shlex.join(argv)}` did not answer /__bench/health in {SERVER_START_S} s'
                    break
                time.sleep(0.1)
        if why:
            break
        urls.append(url)
    if why:
        _stop_servers(procs[len(urls):])   # the one that failed
        procs = procs[:len(urls)]
        if urls:
            log(f'replay servers: started {len(urls)} of {n} on ports {[u.rsplit(":", 1)[1] for u in urls]} (pids {[p.pid for p in procs]}); then {why}')
        return (urls, procs, why, True)
    log(f'replay servers: started {len(procs)} more on ports {[u.rsplit(":", 1)[1] for u in urls]} (pids {[p.pid for p in procs]})')
    return (urls, procs, None, False)


def _workers(n: int) -> str:
    return 'one worker' if n == 1 else f'{n} workers'


_LIVE: list = []   # replay servers this process started and has not stopped


def stop_on_signal() -> None:
    """SIGTERM/SIGHUP: stop the replay servers this process started, then leave at once (raising into Playwright's
    event loop would leave them running)."""
    import signal

    def _bye(sig, _frame):
        _stop_servers(list(_LIVE))
        try:
            os.write(2, f'stopped by signal {sig}; replay servers stopped\n'.encode())
        except OSError:
            pass
        os._exit(143)
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _bye)


def _stop_servers(procs: list) -> None:
    """Stop the servers this run started: our own child processes, by PID."""
    for pr in procs:
        if pr.poll() is None:
            pr.terminate()
    for pr in procs:
        try:
            pr.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pr.kill()
            pr.wait()
        if pr in _LIVE:
            _LIVE.remove(pr)


DEAD = 'does not answer'   # _stale_base's word for a base server that is down, not merely on another commit


def _stale_base(root: Path, cfg: dict) -> str | None:
    """Why the base server cannot be replayed on: it does not answer, or it reports another commit than HEAD (a server
    started before later commits); else None. Either way the replays run on servers started from the working tree."""
    try:
        try:
            health = Env(cfg['base_url'], timeout=3).health()
        except BenchError:   # a slow live server under load is not dead: once more at the default timeout
            health = Env(cfg['base_url']).health()
        sha = str((health or {}).get('sha') or '').strip()
    except BenchError as e:
        return f'the server at {cfg["base_url"]} {DEAD} ({str(e)[:120]})'
    head = (_git_lines(root, 'rev-parse', 'HEAD') or [''])[0] if _git_lines(root, 'ls-files', '--', 'clone/config.json') else ''
    base = sha.split('+')[0]
    if not head or not base or base == 'dev' or (len(base) >= 7 and head.startswith(base)):
        return None
    return f'the server at {cfg["base_url"]} serves {sha}, not HEAD {head[:12]}'


def _serves_head(root: Path, shas) -> bool:
    """True when HEAD is known and every sha names it (the part before any '+')."""
    head = (_git_lines(root, 'rev-parse', 'HEAD') or [''])[0]
    bases = [str(x or '').split('+')[0] for x in shas]
    return bool(head) and bool(bases) and all(len(b) >= 7 and head.startswith(b) for b in bases)


def replay_builds(urls: list[str]) -> dict:
    """The build each replay server reports: {'servers': {url: sha or None}, 'build': the one sha, or 'mixed'/'unknown',
    'one': True when every server reports the same sha}."""
    got = {}
    for u in urls:
        try:
            got[u] = (Env(u, timeout=3).health() or {}).get('sha') or None
        except BenchError:
            got[u] = None
    shas = set(got.values())
    one = len(shas) == 1
    return {'servers': got, 'one': one, 'build': (next(iter(shas)) or 'unknown') if one else 'mixed'}


def check_counterexamples(root: Path, tasks: list[dict], log, base_url: str | None=None, walks: dict | None=None, served: dict | None=None, app_wide: set | None=None) -> list[dict]:
    """Replay checks: V2, V3, V4, V4c, V5, V7, V8, V10, V11, V16, plus saved counterexample
    files. One row per task and check that ran, GREEN rows included (NOTES "U3b contract"). walks, when given, gets
    walks[task id] = {'start': reset state, 'texts': text shown before each golden step, 'build': the sha the server
    that ran its golden replay reports} for the task-writing rules. served, when given, gets 'urls' (the servers every
    replay and every reset ran on) and 'working_tree' (True when each of them reports HEAD's sha)."""
    cfg = load_config(root)
    cfg['_root'] = str(root)   # the app files a missed step's hint reads
    shard = bool(base_url) and base_url.rstrip('/') != str(cfg['base_url']).rstrip('/')
    if base_url:
        cfg['base_url'] = base_url
    want = int(cfg.get('replay_workers') or WORKERS)
    rows: list[dict] = []
    urls, procs, solo = (list(cfg.get('replay_urls') or []) if not shard else [], [], None)
    # replay only on a server that serves the working tree: when the base server (the configured one, or a --base-url
    # such as a unit's or a validator's own server) does not answer or serves another commit, every replay runs on
    # servers started here from the working tree. A --base-url that serves HEAD is taken as given
    stale = None if urls else _stale_base(root, cfg)
    if served is not None:
        served.update(urls=[], working_tree=False)
    if stale and shard and DEAD in stale:   # the server named by --base-url went down: say so in the result
        rows.append(_row('V16', 'WARN', '*', f'{stale}: the server named by --base-url is down, so replays ran on servers started from the working tree; restart it if later checks use it'))
    if stale:
        log(f'replay servers: {stale}; replaying only on servers started from the working tree')
        head = (_git_lines(root, 'rev-parse', 'HEAD') or [''])[0] or None
        urls, procs, why, _ = _spawn_servers(root, cfg, want, log, sha=head)
        if not urls:
            rows.append(_row('V16', 'RED', '*', f'{stale}, and no replay server could start from the working tree ({why}), so no replay ran: replaying on a server that serves another build tests that build. Restart the server on HEAD, or set server_cmd (with {{port}}) in clone/config.json'))
            return rows
        if why:
            rows.append(_row('V16', 'WARN', '*', f'replays ran on {len(urls)} server(s) started from the working tree, not {want}: {why}. Read clone/evidence/replay-server-<port>.log'))
            log(f'WARN replay servers: {len(urls)} of {want}: {why}')
        cfg['base_url'] = urls[0]
    elif not urls:
        extra, procs, solo, broke = _spawn_servers(root, cfg, want - 1, log) if want > 1 else ([], [], None, False)
        urls = [cfg['base_url']] + extra
        if solo and broke:
            rows.append(_row('V16', 'RED', '*', f'a replay server could not start: {solo}. Read clone/evidence/replay-server-<port>.log first: a port outside clone/config.json ports.range is unreachable in a sandboxed build (no app edit fixes that), a server that crashed needs its own fix, and server_cmd (with {{port}}) is needed only when the app is not started by `python3 server.py --port {{port}}`; replays ran on {_workers(len(urls))}'))
        elif solo:
            rows += [_row('V16', 'WARN', t['id'], f'replays ran on {_workers(len(urls))}, not {want}: {solo}. Set server_cmd in clone/config.json (with {{port}}) or list replay_urls so variants run in parallel') for t in tasks]
        if solo:
            log(f'WARN replay servers: {_workers(len(urls))} only: {solo}')
    urls = urls[:want]
    builds = replay_builds(urls)
    if served is not None:
        served.update(urls=list(urls), working_tree=_serves_head(root, builds['servers'].values()))
    log(f'replay build: {builds["build"]} on {len(urls)} server(s)' + ('' if builds['one'] else f' (they differ: {builds["servers"]})'))
    budget_s = float(cfg.get('variant_budget_s') or VARIANT_BUDGET_S)
    t_start = time.monotonic()
    longest = max([len(t.get('golden') or []) for t in tasks] + [1])
    stall = START_LIMIT_S + longest * (TARGET_WAIT_MS + SETTLE_BUDGET_MS) / 1000
    pool = None
    try:
        pool = _Pool(cfg, urls, stall)
        for u, why in pool.errors.items():
            rows.append(_row('V16', 'RED', '*', f'replay worker for {u}: {why}. Install or repair Chromium for Playwright (`python3 -m playwright install chromium`); no replay ran there'))
        if not pool.alive:
            log('replay checks: no browser started, so no replay ran')
            return rows
        log(f'replay checks: {len(tasks)} task(s) on {len(pool.alive)} worker(s), variant budget {budget_s:.0f} s per task')
        order = {t['id']: k for k, t in enumerate(tasks)}
        g1 = {t['id']: pool.submit(_Job(t, 'V2', 'golden', t.get('golden') or [], probe=True), (0, order[t['id']])) for t in tasks if _jm(t)}
        g2 = {t['id']: pool.submit(_Job(t, 'V10', 'golden again', t.get('golden') or []), (0, order[t['id']])) for t in tasks if _jm(t)}
        for j in list(g1.values()) + list(g2.values()):
            pool.wait(j)
        floors, finals, later, unread, thirds = {}, {}, {}, {}, {}
        for t in tasks:
            tid = t['id']
            if not _jm(t):
                rows.append(_row('V2', 'RED', tid, f'the task {NO_JMESPATH}'))
                continue
            a, b = g1[tid], g2[tid]
            env0 = Env(urls[0])
            env0.start(int(t.get('seed', 0)), tid, task_clock(cfg, t))
            fl = env0.state()
            env0.start(int(t.get('seed', 0)), tid, task_clock(cfg, t))
            fl2 = env0.state()
            floors[tid] = fl
            if walks is not None:   # build: the sha the server that ran this golden replay reports
                walks[tid] = {'start': fl, 'texts': _seen(a.info) if a.res and a.res.get('ok') else None,
                              'build': builds['servers'].get(a.url or urls[0])}
            leak = [j.label for j in (a, b) if j.after is not None and state_hash(j.after) != state_hash(fl)]
            if state_hash(fl) != state_hash(fl2):
                rows.append(_row('V11', 'RED', tid, f'two resets give different states (at {diff_keys(fl, fl2)}): build the reset state only from the seed'))
            elif leak:
                d = diff_keys(fl, (a if a.label in leak else b).after)
                rows.append(_row('V11', 'RED', tid, f'a reset after the {leak[0]} replay differs from a fresh reset at {d}: reset must replace all state (records, logs, drafts, preferences)'))
            if _throws_alike(a, b):   # the same step throws the same error twice: one more walk
                c = pool.submit(_Job(t, 'V2', 'golden, third walk', t.get('golden') or [], probe=True), (0, order[tid]))
                pool.wait(c)
                if _throws_alike(a, c):
                    i, err = _throws_alike(a, c)
                    # a golden that never replays holds the build (BAR, as any V2_INFRA row): a broken step (a
                    # misspelt key) looks the same as a walker fault, and a task ships only with a passing golden
                    rows.append(_row('V2', 'RED', tid, f'{V2_INFRA}: step {i} {step_desc((t.get("golden") or [])[i - 1])} throws {err} on three golden walks in a row, so running the check again will not help. This step throws every walk: rewrite it with a unique label, or report a walker bug. The task is not parked for it, but the build is held until its golden replays; its variants were not run'))
                    continue
            rows += [_row('V2', 'WARN', tid, w) for w in (a.res or {}).get('warns') or []]
            if a.error or not a.res or not a.res['ok'] or not _full(a.ev):
                why = a.error or (a.res['failures'][:1] if a.res and not a.res['ok'] else [r['desc'] for r in (a.ev or {'evals': []})['evals'] if r['ok'] is False][:3])
                if a.error or not a.res or a.res.get('infra'):   # a fault in the check, not the app's behaviour
                    rows.append(_row('V2', 'RED', tid, f'{V2_INFRA} ({why}): a fault in the check, its browser or its server, not evidence about the task; run the check again'))
                else:
                    rows.append(_row('V2', 'RED', tid, f'{V2_FAILS} ({why}): fix the app or the golden path; its variants were not run'))
                continue
            rows.append(_row('V2', 'GREEN', tid, 'golden replay passes every eval'))
            unread[tid] = a.res.get('unread') or []
            # V12 on the same golden replay (the text shown before each step), so a full task check counts it
            rows += [_row('V12', 'RED', tid, m) for m in unseen_numbers(t, fl, _seen(a.info))]
            finals[tid] = a.res['final_state']
            fin2 = (b.res or {}).get('final_state')
            s10 = _replay_diff(t, fl, finals[tid], fin2, a.ev, a.snaps)
            if not b.error and s10['lost'] and s10['k']:
                # the second replay fails an eval the first passes and leaves a field golden step k writes at its reset
                # value: that step did not land there. It stays RED; a third replay, submitted now and waited on after
                # every task's, only counts how often
                thirds[tid] = (t, s10, pool.submit(_Job(t, 'V10', 'golden, third walk', t.get('golden') or []), (0, order[tid])))
            elif b.error or fin2 is None:
                rows.append(_row('V10', 'RED', tid, f'the second golden replay did not finish ({b.error}): determinism is unproven'))
            else:
                verdict, msg = _v10_msg(t, s10, fl, a.snaps)
                rows.append(_row('V10', verdict, tid, msg))
            later[tid] = {'mask': s10['diffs'], 'info': a.info, 'snaps': a.snaps}
            ev0 = evaluate(t, fl)
            if _full(ev0):
                rows.append(_row('V3', 'RED', tid, 'the reset state already makes every eval hold: an agent that does nothing scores 1.0. Make an eval check what the task changes'))
            else:
                # (references/formats.md "What the replay reds": the reset state must fail every eval): an eval
                # the reset state already passes credits an agent that does nothing with its points
                for r in ev0['evals']:
                    if r['ok'] is True:
                        rows.append(_row('V3', 'RED', tid, f"eval {r['i']} ({str(r['desc'])[:80]}) already holds on the reset state, so an agent that does nothing earns its points: make it check what the task changes, or join a not-changed check with an outcome the run produces (length(x) == `0` && <outcome>)"))
        for tid, (t, s10, c) in thirds.items():   # V10 third walks, all submitted before any is waited on
            pool.wait(c)
            rows.append(_row('V10', 'RED', tid, _v10_third(t, s10, c, floors[tid], finals[tid], g1[tid].ev, g1[tid].snaps)))
        rows += v18_rows(unread, app_wide)
        jobs: dict[str, list] = {}
        lates: dict[str, list] = {}   # A19 correct runs: judged after the decision buttons, outside the budget
        budgets: dict[str, dict] = {}
        for t in tasks:
            tid = t['id']
            if tid not in later:
                continue
            L, golden, k = later[tid], t.get('golden') or [], order[tid]
            deltas = _deltas(floors[tid], L['snaps']) or []
            core = [_Job(t, 'V3', 'navigate-only', _nav_steps(t, L['info']))]
            late = [_Job(t, 'A19', lab, steps) for lab, steps in _correct_runs(t, floors[tid], L['info'])]
            comp = _compared(t, finals[tid])
            if comp:
                steps = [dict(s) for s in golden]
                for i, _ in comp:
                    v = _variants(str(steps[i - 1]['text']))
                    if v:
                        steps[i - 1]['text'] = v[-1]
                core.append(_Job(t, 'V7', f'fills at steps {[i for i, _ in comp]} upper-cased with doubled spaces', steps))
            else:
                rows.append(_row('V7', 'GREEN', tid, 'no golden fill is compared by an eval'))
            b = budgets[tid] = {'s': budget_s, 'began': None}
            var = sorted(_variants_for(t, finals[tid], floors[tid], L['info'], deltas), key=lambda x: x.get('prio', 9))
            for v in var:
                if v['steps'] is None:
                    rows.append(_row(v['check'], 'WARN', tid, f'no variant could be built: {v["label"]}'))
            mk = lambda v: _Job(t, v['check'], v['label'], v['steps'], v['prio'], budget=b, at=v.get('at'), kind=v.get('kind'), alt=v.get('alt'), typed=v.get('typed'))  # noqa: E731
            jobs[tid] = [pool.submit(j, (1, k, 0)) for j in core] + [pool.submit(mk(v), (1, k, 1 + v['prio'])) for v in var if v['steps'] is not None]
            for j, v in zip(jobs[tid][len(core):], [v for v in var if v['steps'] is not None]):
                j.drop = v.get('drop')
            lates[tid] = [pool.submit(j, (1, k, 99)) for j in late]   # A19: after the budgeted variants, unbudgeted
        for tid, js in jobs.items():
            t = next(x for x in tasks if x['id'] == tid)
            L, golden = later[tid], t.get('golden') or []
            gold = _mask(finals[tid], L['mask'])
            found = {c: [] for c in ('V3', 'V4', 'V4c', 'V5', 'V7', 'A19')}
            named = _goal_options(t, L['info'])
            rows.append(_row('A20', 'RED' if named >= GOAL_OPTIONS_RED else 'WARN' if named == 2 else 'GREEN', tid,
                             f'the goal names {named} of the options one control shows on the page: the agent reads the '
                             'choices on the screen and decides; the goal names the record and the kind of review'
                             if named >= 2 else 'the goal names no on-screen option list'))
            handed = _goal_hands_values(t, L['info'])
            rows.append(_row('A21', 'RED' if handed >= 2 else 'WARN' if handed else 'GREEN', tid,
                             f'the goal states {handed} value(s) the agent enters that a screen already showed before '
                             'it enters them: the lookup is done for it. Name the record and the kind of review; the '
                             'agent finds each value on the screen' if handed else
                             'every value the agent enters that a screen shows is left for it to find'))
            n = {'run': 0, 'skip': 0, 'equiv': 0, 'err': 0, 'cnr': 0, 'a19': 0, 'a19x': 0}
            leak, drops = None, {}

            def judge(j):
                """Verdict for one finished variant; None when it is equivalent or was caught."""
                nonlocal leak
                pool.wait(j)
                if j.skipped:
                    n['skip'] += 1
                    return 'skip'
                if j.error or not j.res:
                    n['err'] += 1
                    found.setdefault(j.check, []).append(('WARN', f'{j.label}: the replay could not run ({j.error})'))
                    return 'error'
                if j.stopped_early() and j.alt:
                    lab, steps, typed = j.alt[0]
                    nxt = _Job(t, j.check, lab, steps, j.prio, budget=j.budget, at=j.at, kind=j.kind, alt=j.alt[1:], typed=typed)
                    nxt.drop = getattr(j, 'drop', None)
                    return judge(pool.submit(nxt, (0, order[tid])))
                n['run'] += j.budget is not None
                if j.after is not None and state_hash(j.after) != state_hash(floors[tid]) and leak is None:
                    leak = f'a reset after the replay "{j.label}" differs from a fresh reset at {diff_keys(floors[tid], j.after)}: reset must replace all state'
                if j.check == 'V3':
                    if _full(j.ev):
                        found['V3'].append(('RED', f'navigate-only replay ({len(j.steps)} link/tab/page-opening actions) makes every eval hold: an eval credits arriving on a page; check what the task changes'))
                    return 'done'
                if j.check == 'A19':
                    # a correct run that cannot replay to its end says nothing (the reorder may be impossible in the UI)
                    n['a19'] += 1
                    n['a19x'] += not (j.res.get('ok') and j.ev)
                    if j.res.get('ok') and j.ev and not _full(j.ev):
                        bad = [r['desc'] for r in j.ev['evals'] if r['ok'] is False]
                        found['A19'].append(('RED', f'a correct run fails ({j.label}): {bad[:3]}. Check the result the work leaves, not an order it does not need (where it does need one, the app keeps the later control disabled until the earlier step is done), and read only the facts a note copies, grading the rest by a rubric'))
                    return 'done'
                if j.check == 'V7':
                    if not _full(j.ev):
                        bad = [r['desc'] for r in j.ev['evals'] if r['ok'] is False]
                        # a WARN, never a hold on the build: no other check scores case or spacing, and the remedy is
                        # an eval rewrite, never a change to what the app stores or shows
                        found['V7'].append(('WARN', f'the same text another way ({j.label}) fails {bad[:3]}: {V7_NORM_REMEDY}'))
                    return 'done'
                if j.stopped_early():
                    if j.kind == 'button':
                        return flip(j)
                    n['cnr'] += 1
                    if j.kind == 'button-retry':
                        return 'cnr'
                    why = f'the field kept {j.unentered!r}' if j.unentered is not None else f'the replay stopped at step {next((s["i"] for s in j.res["steps"] if not s["ok"]), "?")}'
                    found[j.check].append(('WARN', f'{j.label}: could not be run ({why}, at or before the changed step), so it proves nothing; give the field a value an agent can enter, or check this case another way'))
                    return 'cnr'
                end = _mask(j.res['final_state'] or {}, L['mask'])
                if state_hash(end) == state_hash(gold):
                    n['equiv'] += 1
                    return 'same'
                if _full(j.ev):
                    soft = j.kind == 'fill' and _rubric_reads(t, golden[j.at]) and _composed(t, golden[j.at], floors[tid])
                    keys = diff_keys(gold, end, limit=3)
                    found[j.check].append(('WARN' if soft else 'RED', f'{j.label}: the end state differs from the golden one (at {keys}) and every eval still holds' + (' (a free-text fill an llm_judge rubric reads)' if soft else '') + '. Make an eval check that ' + {'V4': 'value or decision', 'V4c': 'the named record, not any record', 'V5': "step's saved effect"}[j.check] + (VIEW_ONLY_FIX if j.check == 'V5' and view_only(diff_keys(gold, end, limit=50)) else '')))
                return 'differs'

            def flip(j):
                """A decision-button flip that stopped at its changed step: retry the sibling once pinned to its role
                and nth; if that cannot run either, the flip is proven only by a decision eval with one expected value."""
                r = _Job(t, 'V4', f'{j.label} (retried with role and nth)', j.steps[:j.at] + [retry_step(j.steps[j.at])] + j.steps[j.at + 1:], j.prio, budget=j.budget, at=j.at, kind='button-retry')
                out = judge(pool.submit(r, (0, order[tid], 9)))
                if out != 'cnr':
                    return out
                found['V4'].append(flip_unrun(t, j.label, [stop_kind(j.res), stop_kind(r.res)]))
                return 'cnr'

            for j in js:
                out = judge(j)
                if j.check == 'V5':
                    drops[j.drop] = out
            found['V5'] += [('RED', m) for m in default_is_answer(t, golden, L['info'], drops)]
            # decision buttons (V4): after the other variants, for each golden button click whose drop changed
            # the end state; the same budget
            dec = []
            for i, s in enumerate(golden):
                rec = L['info'][i] if i < len(L['info']) else {}
                if 'click' not in s or 'buttons' not in rec:
                    continue
                got = drops.get(i)
                if got == 'error':
                    found['V4'].append(('WARN', f'step {i + 1} decision button {s["click"]!r}: not run, because its V5 drop could not replay'))
                elif got in ('skip', None):
                    k = max(1, len(rec['buttons'] or []))
                    n['skip'] += k
                    found['V4'].append(('WARN', f'step {i + 1} decision button {s["click"]!r}: not run, because its V5 drop was not run within the budget ({k} variant(s))'))
                elif got in ('differs', 'cnr'):
                    if not rec['buttons']:
                        found['V4'].append(('WARN', f'step {i + 1} {s["click"]!r}: decision button has no sibling ({"no container" if rec["buttons"] is None else "no other enabled button in its container"}), so no other decision was tried; check the eval names the decision'))
                    for c in rec['buttons'] or []:
                        dec.append(pool.submit(_Job(t, 'V4', f'step {i + 1} click the decision button {c["click"]!r}{" (nth %d)" % c["nth"] if "nth" in c else ""} instead of {s["click"]!r}', golden[:i] + [c] + golden[i + 1:], 0, budget=budgets[tid], at=i, kind='button'), (0, order[tid], 9)))
            for j in dec:
                judge(j)
            for j in lates.get(tid, []):   # last: waiting on them never delays a budgeted variant's submission
                judge(j)
            if leak and not any(r['check'] == 'V11' and r['task'] == tid for r in rows):
                rows.append(_row('V11', 'RED', tid, leak))
            for c, fs in found.items():
                if c == 'V7' and not fs and not any(r['check'] == 'V7' and r['task'] == tid for r in rows):
                    rows.append(_row('V7', 'GREEN', tid, 'the same text upper-cased with doubled spaces still passes'))
                elif fs:
                    reds = [f for f in fs if f[0] == 'RED']
                    rows += [_row(c, v, tid, m) for v, m in (reds[:5] + [f for f in fs if f[0] != 'RED'][:5])]
                elif c != 'V7':
                    rows.append(_row(c, 'GREEN', tid, {'V3': 'navigate-only replay fails an eval', 'A19': (f'{n["a19"] - n["a19x"]} correct run(s) (sibling steps reordered, notes cut to their copied facts) pass' + (f'; {n["a19x"]} could not replay to the end, so they prove nothing' if n['a19x'] else '') if n['a19'] else 'no sibling reorder or note cut applies')}.get(c, 'no wrong variant is credited')))
            bud = budgets[tid]
            took = (bud.get('ended') or 0) - (bud.get('began') or 0) if bud.get('began') and bud.get('ended') else 0.0
            total = n['run'] + n['skip']
            msg = f'{n["run"]} of {total} V4/V4c/V5 variant(s) run in budget, {took:.1f} s of {budget_s:.0f} s ({n["equiv"]} equivalent, skipped; {n["cnr"]} could not be run)'
            rows.append(_row('V16', 'RED', tid, f'{n["skip"]} variant(s) not run within the {budget_s:.0f} s budget, so the task is unproven: rerun with --task {tid} (it gets the whole budget) or raise variant_budget_s in clone/config.json; {msg}') if n['skip'] else _row('V16', 'GREEN', tid, msg))
            log(f'{tid} replays: {msg}; {n["skip"]} not run')
        for t in tasks:
            tid = t['id']
            if tid not in finals:
                continue
            if not any(r['check'] == 'V11' and r['task'] == tid for r in rows):
                rows.append(_row('V11', 'GREEN', tid, 'resets are exact, also after every replay'))
            if not any(r['check'] == 'V3' and r['task'] == tid for r in rows):
                rows.append(_row('V3', 'GREEN', tid, 'reset state and navigate-only replay fail an eval'))
            credit = [o for o, f in finals.items() if o != tid and _full(evaluate(t, f))]
            rows.append(_row('V8', 'RED', tid, f'the golden of {credit} makes every eval of this task hold: evals must check what only this task does') if credit else _row('V8', 'GREEN', tid, f'no other task\'s golden ({len(finals) - 1}) credits this task'))
        # saved counterexamples replay on the same pool, before it closes (a file with golden steps is a run)
        rows += _saved_counterexamples(root, tasks, pool, order, finals)
    finally:
        if pool is not None:
            pool.close()
        _stop_servers(procs)
        if procs:
            log(f'replay servers: stopped pids {[p.pid for p in procs]} (exit codes {[p.returncode for p in procs]})')
    log(f'replay checks: {time.monotonic() - t_start:.1f} s wall')
    return rows


# a raise that is a time-out or a browser that went away keeps its class (V2_INFRA RED: run the check again)
_GONE = ('has been closed', 'Target closed', 'Target crashed', 'Connection closed', 'disconnected', 'Browser closed')


def _throws_alike(*jobs) -> tuple[int, str] | None:
    """(step, error) when every job's golden walk raised the same error at the same step, neither a time-out nor a
    browser that went away; else None."""
    got = set()
    for j in jobs:
        r = (j.res or {}).get('raised') if not j.error else None
        if not r or 'Timeout' in r['error'].split(':')[0] or any(g in r['error'] for g in _GONE):
            return None
        got.add((r['i'], r['error']))
    return got.pop() if len(got) == 1 else None


def _saved_counterexamples(root: Path, tasks: list[dict], pool=None, order: dict | None = None,
                           finals: dict | None = None) -> list[dict]:
    """clone/counterexamples/*.json ({task, golden: [steps], expect: fail|pass, why}, as fanout.py and tasks.md
    say to write them) must get their verdict: a saved wrong run (fail) is a V4 row, a saved correct one (pass) a V7
    row. Its golden steps replay from reset on the pool, as every other replay does, and the evals read that end
    state; only a file with no golden that gives a non-empty final_state is evaluated as given (an empty or non-object
    final_state is not checked: {} would pass any expect-fail file). A file that cannot be read, has another
    expect value, names an unknown task, or whose replay cannot run (no pool, a step that cannot be taken, a worker
    fault) is a V16 WARN row "not checked", never a verdict; a step the app refused says so, since a correct
    alternative the app refuses is an app defect. A saved correct run that fails only because a typed text
    differs from the golden end state's (finals[task id]) in case or spacing is a V7 WARN, as the V7 variant is."""
    d, by, out = (root.joinpath(*CX_DIR), {t['id']: t for t in tasks}, [])
    todo = []
    for f in sorted(d.glob('*.json')) if d.is_dir() else []:
        try:
            cx = json.loads(f.read_text())
            if not isinstance(cx, dict):
                raise ValueError(f'it holds {type(cx).__name__}, not an object')
        except (OSError, ValueError) as e:
            out.append(_row('V16', 'WARN', f.name, f'saved counterexample {f.name} cannot be read ({str(e)[:100]}), so it was not checked: fix its JSON ({{task, golden, expect, why}})'))
            continue
        name = cx.get('task') if isinstance(cx.get('task'), str) and cx.get('task') else f.name
        t = by.get(cx.get('task'))
        if t is None:
            out.append(_row('V16', 'WARN', name, f'saved counterexample {f.name} names task {cx.get("task")!r}, which is not among the checked tasks, so it was not checked: fix the task id'))
            continue
        if cx.get('expect') not in CX_EXPECT:
            out.append(_row('V16', 'WARN', t['id'], f'saved counterexample {f.name} has expect {cx.get("expect")!r}; only "fail" or "pass" is defined, so it was not checked'))
            continue
        c = 'V4' if cx['expect'] == 'fail' else 'V7'
        has_golden = 'golden' in cx
        if not has_golden and isinstance(cx.get('final_state'), dict) and cx['final_state']:
            todo.append((f, cx, t, c, None))
        elif not has_golden and 'final_state' in cx:
            out.append(_row('V16', 'WARN', t['id'], f'saved counterexample {f.name} has an empty or non-object final_state and no golden steps, so it was not checked: write the run as golden steps ({{task, golden, expect, why}})'))
        elif not isinstance(cx.get('golden'), list) or not cx['golden'] or not all(isinstance(s, dict) for s in cx['golden']):
            out.append(_row('V16', 'WARN', t['id'], f'saved counterexample {f.name} has no golden steps (a list of UI actions), so it was not checked'))
        elif pool is None:
            out.append(_row('V16', 'WARN', t['id'], f'saved counterexample {f.name}: no replay worker ran, so its golden steps were not replayed and it was not checked'))
        else:
            job = pool.submit(_Job(t, c, f'saved counterexample {f.name}', cx['golden']), (2, (order or {}).get(t['id'], 0)))
            todo.append((f, cx, t, c, job))
    for f, cx, t, c, job in todo:
        if job is None:
            end = cx['final_state']
            ok = _full(evaluate(t, end))
        else:
            pool.wait(job)
            res = job.res or {}
            if job.error or not res or not res.get('ok') or job.ev is None:
                why = job.error or (res.get('failures') or ['it returned no end state'])[0]
                at = next((x['i'] for x in res.get('steps', []) if not x.get('ok')), None)
                if job.error or res.get('infra') or at is None:   # a fault in the check: says nothing about the app
                    out.append(_row('V16', 'WARN', t['id'], f'saved counterexample {f.name}: its golden steps could not be replayed to the end ({str(why)[:160]}), so it was not checked: write steps an agent can take on the app as it is'))
                else:
                    out.append(_row('V16', 'WARN', t['id'], f'saved counterexample {f.name}: the app refused step {at} ({str(why)[:160]}), so it was not checked: if this alternative is correct, the app is wrong (fix the app); otherwise write steps an agent can take on the app as it is'))
                continue
            end = res.get('final_state') or {}
            ok = _full(job.ev)
        good = ok == (cx['expect'] == 'pass')
        if not good and not ok and case_space_only(t, end, (finals or {}).get(t['id'])):
            out.append(_row('V7', 'WARN', t['id'], f'{f.name} ({str(cx.get("why", ""))[:80]}): expected pass, scored below 1.0 only because a typed text differs from the golden one in case or spacing: {V7_NORM_REMEDY}'))
            continue
        out.append(_row(c, 'GREEN' if good else 'RED', t['id'], f'{f.name} ({str(cx.get("why", ""))[:80]}): expected {cx["expect"]}, ' + ('got it' if good else f'scored {"1.0" if ok else "below 1.0"}: fix the evals')))
    return out


def route_shape(url: str) -> str:
    sp = urlsplit(url.replace('`', ''))
    path = sp.fragment if sp.fragment.startswith('/') else sp.path
    segs = ['*' if x.startswith(':') or re.search('\\d', x) else x for x in path.split('/') if x]
    return '/' + '/'.join(segs)
SCREEN_LINE = re.compile('^\\|?\\s*(s\\d{3}[a-z]?)\\s*\\|(.*)$')
STEP_LINE = re.compile('^\\d+\\.\\s*t=[^·]*·\\s*(s\\d{3}[a-z]?)\\b')

def screen_routes(text: str) -> dict[str, str]:
    out = {}
    for ln in text.splitlines():
        m = SCREEN_LINE.match(ln.strip())
        if not m:
            continue
        cells = [re.sub('\\([^)]*\\)', ' ', c).replace('`', ' ').strip() for c in m.group(2).split('|')]
        route = next((c.split()[0] for c in cells if c.startswith('/')), None)
        if route:
            out[m.group(1)] = route
    return out
ID_KEY = re.compile('(?:^|_)(?:id|slug)$|[a-z](?:Id|Slug)$|^pid$')
STEP_T = re.compile('^\\d+\\.\\s*t=([\\d.]+)s?\\s*·\\s*(s\\d{3}[a-z]?)\\b')

def seed_ids(root: Path) -> set[str]:
    try:
        seed = json.loads((root / 'data' / 'seed.json').read_text())
    except (OSError, ValueError):
        return set()
    out, todo = (set(), [seed])
    while todo:
        o = todo.pop()
        if isinstance(o, dict):
            if o and all((isinstance(v, dict) for v in o.values())) and any((ID_KEY.search(k) for v in o.values() for k in v)):
                out |= set(o)
            out |= {v for k, v in o.items() if isinstance(v, str) and ID_KEY.search(k)}
            todo += list(o.values())
        elif isinstance(o, list):
            todo += o
    return {x for x in out if 0 < len(x) <= 64 and '/' not in x}

def _unslug(shape: str, ids: set[str]) -> str:
    return '/'.join(('*' if x in ids else x for x in shape.split('/')))

def _covers(pat: str, shape: str, literals: set[str]) -> bool:
    p, s = (pat.split('/'), shape.split('/'))
    return len(p) == len(s) and all((a == b or (a == '*' and (b == '*' or b not in literals)) for a, b in zip(p, s)))

def golden_screens(root: Path, task_ids: set[str], steps: Path) -> set[str]:
    out: set[str] = set()
    for f in sorted((root / 'clone' / 'tasks').glob('*.json')):
        try:
            t = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(t, dict) or t.get('id') not in task_ids:
            continue
        ms = t.get('milestones') or []
        out |= set(re.findall('\\bs\\d{3}[a-z]?\\b', json.dumps([t.get('golden') or [], ms])))
        for m in ms:
            tr = m.get('trace') if isinstance(m, dict) else None
            fr = str(tr.get('frame', '')) if isinstance(tr, dict) else ''
            if not (fr.rpartition('_t')[2].isdigit() and (steps / f'{tr.get("video")}.md').is_file()):
                continue
            at = int(fr.rpartition('_t')[2]) / 10
            hits = [g for g in (STEP_T.match(ln.strip()) for ln in (steps / f'{tr["video"]}.md').read_text(errors='replace').splitlines()) if g]
            prior = [g.group(2) for g in hits if float(g.group(1)) <= at + 0.5]
            out |= set(prior[-1:])
    return out

def screen_coverage(root: Path, visited: dict[str, list | None], log) -> list[str]:
    sm, steps = (root / 'clone' / 'trace' / 'screens.md', root / 'clone' / 'private' / 'steps')
    if not sm.is_file() or not steps.is_dir():
        return []
    if any((v is None for v in visited.values())):
        log('screen coverage: skipped (a task has not been walked since this check began; run a full walk)')
        return []
    routes = screen_routes(sm.read_text(errors='replace'))
    ids = seed_ids(root)
    seen = {_unslug(v, ids) for vs in visited.values() for v in vs}
    pats = {sid: _unslug(route_shape(r), ids) for sid, r in routes.items()}
    literals = {x for p in pats.values() for x in p.split('/') if x and x != '*'}
    named = golden_screens(root, set(visited), steps)
    status = (root / 'STATUS.md').read_text(errors='replace') if (root / 'STATUS.md').is_file() else ''
    need: dict[str, str] = {}
    for f in sorted(steps.glob('*.md')):
        lines = f.read_text(errors='replace').splitlines()
        if not lines or '(workflow recording)' not in lines[0]:
            continue
        for ln in lines[1:]:
            m = STEP_LINE.match(ln.strip())
            if m and m.group(1) in routes:
                need.setdefault(m.group(1), f.stem)
    red = []
    for sid, video in need.items():
        if sid in named or any((_covers(pats[sid], v, literals) for v in seen)) or re.search(f'\\b{sid}\\b', status):
            continue
        red.append(f"coverage: screen {sid} ({routes[sid]}), which workflow {video} goes through, is on no task's golden path: recorded work there is untested. If the recording changes something there, its workflow's task walks through it and checks that change; otherwise leave it")
    log(f'screen coverage: {len(need)} built workflow screen(s), {len(need) - len(red)} on a golden path or named')
    return red
TOUCH = ('clone', 'evidence', 'walk_golden_touch.json')

def _deltas(start, snaps):
    try:
        from check_tasks import step_deltas
        return step_deltas(start, snaps)
    except Exception:
        return None
PASS = ('clone', 'evidence', 'golden_pass.json')
CHECKER = [Path(__file__).with_name(n) for n in ('walk_golden.py', 'agent_view.py', 'milestones.py', 'bench_common.py', 'check_tasks.py')]

def tree_hash(root: Path) -> str | None:
    files = _git_lines(root, 'ls-files', '-co', '--exclude-standard')
    if files is None:
        return None
    h = hashlib.sha256()
    for name, path in [(f, root / f) for f in sorted(set(files))] + [(f'<checker>/{p.name}', p) for p in CHECKER]:
        try:
            data = os.readlink(path).encode() if path.is_symlink() else path.read_bytes()
        except OSError:
            data = b'<unreadable>'
        h.update(name.encode() + b'\x00' + hashlib.sha256(data).digest())
    return h.hexdigest()

def load_pass(root: Path) -> dict:
    try:
        d = json.loads(root.joinpath(*PASS).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}

def _git_lines(root: Path, *args: str) -> list[str] | None:
    import subprocess
    try:
        r = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return [x for x in r.stdout.splitlines() if x.strip()] if r.returncode == 0 else None

def changed_files(root: Path, ref: str) -> list[str] | None:
    diff = _git_lines(root, 'diff', '--name-only', '--relative', ref, '--')
    new = _git_lines(root, 'ls-files', '--others', '--exclude-standard')
    return None if diff is None or new is None else sorted(set(diff) | set(new))

def tasks_touched(files: list[str], tasks: list[dict], served: dict[str, list[str]]) -> tuple[set[str], str]:
    ids = {t['id'] for t in tasks}
    out = {i for i in ids if i not in served}
    for f in files:
        name = f.rsplit('/', 1)[-1]
        if f == 'clone/config.json':
            return (ids, f'{f} changed')
        if f.startswith('clone/tasks/') and f.endswith('.json'):
            out |= {name[:-5]} & ids
        elif f.endswith('.md') or f.startswith(('clone/', 'tests/')):
            continue
        else:
            hit = {i for i, paths in served.items() if i in ids and any((p.rsplit('/', 1)[-1] == name for p in paths))}
            if not hit:
                return (ids, f'{f} was requested by no recorded golden walk (unsure)')
            out |= hit
    return (out, f'{len(files)} changed file(s)')

def load_touch(root: Path) -> dict:
    try:
        return json.loads(root.joinpath(*TOUCH).read_text())
    except (OSError, ValueError):
        return {}

def save_touch(root: Path, touch: dict) -> None:
    f = root.joinpath(*TOUCH)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(touch, indent=1, sort_keys=True))

def select_changed(root: Path, tasks: list[dict], ref: str | None, log) -> list[dict]:
    touch = load_touch(root)
    served = {i: r.get('served', []) for i, r in touch.items()}
    pick: set[str] = set()
    refs = {ref} if ref else {r.get('sha') for i, r in touch.items() if r.get('ok') and r.get('sha') and (not r.get('dirty'))}
    for t in tasks:
        r = touch.get(t['id']) or {}
        if not ref and (not (r.get('ok') and r.get('sha') and (not r.get('dirty')))):
            pick.add(t['id'])
    for rf in sorted((x for x in refs if x)):
        files = changed_files(root, rf)
        scope = [t for t in tasks if ref or (touch.get(t['id']) or {}).get('sha') == rf]
        if files is None:
            log(f'--changed: git cannot diff against {rf}: every task in its scope is re-walked')
            pick |= {t['id'] for t in scope}
            continue
        ids, why = tasks_touched(files, scope, served)
        log(f'--changed since {rf[:12]}: {why}; re-walk {sorted(ids)}')
        pick |= ids
    return [t for t in tasks if t['id'] in pick]

def golden_only(cfg: dict, env: Env, tasks: list[dict], headed: bool=False) -> int:
    bad = 0
    pw, browser = open_browser(headed)
    try:
        for t in tasks:
            res, ev = run_walk(browser, cfg, env, t, t.get('golden') or [])
            ok = res['ok'] and (ev['score'] is None or ev['score'] >= 1.0)
            bad += not ok
            for w in res.get('warns') or []:
                print(f'WARN {t["id"]} V2: {w}')
            fails = [r['desc'] for r in ev['evals'] if r['ok'] is False]
            print(f'{t["id"]} golden {("ok" if res["ok"] else "FAILED")} score {_score(ev)}' + (f' failing: {fails}' if fails else '') + ('' if res['ok'] else f' {res["failures"][:2]}'))
    except BenchError as e:
        die(str(e))
    finally:
        browser.close()
        pw.stop()
    return 1 if bad else 0

def main() -> int:
    stop_on_signal()
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--task', nargs='+', help='task id(s); default all')
    ap.add_argument('--headed', action='store_true', help='show the browser')
    ap.add_argument('--base-url', help='override config base_url')
    ap.add_argument('--no-wrong', action='store_true', help='skip the wrong-answer scoring')
    ap.add_argument('--golden-only', action='store_true', help="reset, walk each task's golden path by clicks and stop: the app is left in the golden final state (no floor, navigate-only or wrong-answer walks); exit 1 if a walk fails or an eval fails")
    ap.add_argument('--changed', nargs='?', const='', metavar='REF', help="re-walk only tasks touching files changed since REF (default: each task's last GREEN walk)")
    ap.add_argument('--contract-eval', metavar='CMD', help='after each golden walk, run `CMD <base-url>` and print `contract: <id> PASS|FAIL`')
    a = ap.parse_args()
    try:
        root = find_root()
        cfg = load_config(root)
        cfg['_root'] = str(root)
        if a.base_url:
            cfg['base_url'] = a.base_url
        tasks = load_tasks(root, a.task)
    except BenchError as e:
        die(str(e))
    log, red, warns = (Log(root, 'walk_golden'), [], [])
    own = []   # a server this run started from the working tree, when the base one is dead or serves another commit
    # --golden-only leaves the app in the golden final state on the server named, so that server is taken as given
    stale = None if a.golden_only else _stale_base(root, cfg)
    if stale and a.base_url and DEAD in stale:
        log(f'WARN * V16: {stale}: the server named by --base-url is down, so replays ran on a server started from the working tree')
    if stale:
        log(f'replay servers: {stale}; replaying only on a server started from the working tree')
        urls, own, why, _ = _spawn_servers(root, cfg, 1, log, sha=(_git_lines(root, 'rev-parse', 'HEAD') or [''])[0] or None)
        if not urls:
            log.finish([f'* V16: {stale}, and no server could start from the working tree ({why}), so no replay ran. Restart the server on HEAD, or set server_cmd (with {{port}}) in clone/config.json'], 'no replay ran')
            return 1
        cfg['base_url'] = urls[0]
    try:
        env = Env(cfg['base_url'])
        health = env.health()
    except BenchError as e:
        _stop_servers(own)
        die(str(e))
    try:
        return _main_walk(a, root, cfg, env, health, tasks, log, red, warns)
    finally:
        _stop_servers(own)


def replays_note(lines: list, top: int, note: str | None) -> None:
    """The golden walks ran on the build lines[top] names and the replays on `note` (servers from the working tree):
    a line under it says so, and a clean top line becomes a WARN, so no reader (clean_build, validation_report)
    cites a mixed log for either build. A WARN top line stays as it is."""
    if not note or note == lines[top]:
        return
    if lines[top].startswith('build: '):
        lines[top] = (f'WARN build: the golden walks ran on {lines[top][len("build: "):]}, the replays on another '
                      'build (below): walk again on one build before citing this log')
    lines.insert(top + 1, f'replays ran on: {note}')


def _main_walk(a, root, cfg, env, health, tasks, log, red, warns) -> int:
    top = len(log.lines)   # the build line; replaced below when the replays ran on another build
    log(build_note(root, health))
    every = tasks
    if a.changed is not None:
        tasks = select_changed(root, tasks, a.changed or None, log)
    log('scope: full' if a.task is None and a.changed is None else f'scope: subset ({len(tasks)} of {len(load_tasks(root))} task(s); a full walk is required before DONE)')
    log(f'walk_golden: {len(tasks)} task(s) against {cfg["base_url"]} at {cfg["viewport"]} zoom {cfg["zoom"]}')
    modes = task_modes(root, cfg, every)
    for t in tasks:
        if modes[t['id']][1]:
            log(f'{t["id"]} mode: {modes[t["id"]][1]}')
    if a.golden_only:
        return golden_only(cfg, env, tasks, a.headed)
    tree, prev = (tree_hash(root), load_pass(root))
    if a.task is None and a.changed is None and tree and (prev.get('tree') == tree) and prev.get('green') and (prev.get('wrong') == (not a.no_wrong)):
        if a.contract_eval is not None:
            for t in tasks:
                log(f'contract: {t["id"]} PASS (cached)')
        log(f'cached: no project file and no checker file changed since the GREEN full walk at {str(prev.get("head", "?"))[:7]}; nothing replayed')
        return log.finish([], f'{len(tasks)} task(s), unchanged since their GREEN full walk')
    ctx, served, visited, per_task, record = ({}, {}, {}, {}, {})
    head = (_git_lines(root, 'rev-parse', 'HEAD') or [''])[0]
    dirty = bool(_git_lines(root, 'status', '--porcelain', '--untracked-files=no', '--', '.'))
    pw, browser = open_browser(a.headed)
    try:
        for t in tasks:
            served[t['id']], visited[t['id']] = (set(), set())
            per_task[t['id']] = check_task(browser, cfg, env, t, log, not a.no_wrong, warns, modes[t['id']][0], ctx, served[t['id']], visited[t['id']], record, a.contract_eval)
    except BenchError as e:
        die(str(e))
    finally:
        browser.close()
        pw.stop()
    finals = {i: (fl, fi) for i, (fl, fi, _) in ctx.items()}
    for t in tasks:
        if t['id'] in ctx:
            others = {i: v for i, v in finals.items() if i != t['id']}
            per_task[t['id']] += wrong_pass(t, *ctx[t['id']], log, modes[t['id']][0], others, warns)
        red += per_task[t['id']]
    from check_tasks import advice_row
    srv: dict = {}
    rows = check_counterexamples(root, every if a.changed is not None else tasks, log, base_url=cfg['base_url'], served=srv)
    if srv.get('working_tree') and cfg['base_url'] not in (srv.get('urls') or []):
        # the replays moved to servers started from the working tree (the base server went stale during the walk,
        # e.g. a unit committed): the log says where they ran, and is never citable for one build
        replays_note(log.lines, top, tree_build_note(root))
    for r in rows:
        if r['check'] == 'V12':
            continue   # check_task above already reported grounding for these tasks
        if r['verdict'] == 'RED' and not advice_row(r):   # 0.53.2: check_tasks' advice rows are WARN here too
            red.append(f"{r['task']} {r['check']}: {r['msg']}")
        elif r['verdict'] in ('WARN', 'RED'):
            log(f"WARN {r['task']} {r['check']}: {r['msg']}" + (' (advice: the task stays checkable)' if r['verdict'] == 'RED' else ''))
    touch = load_touch(root)
    for t in tasks:
        touch[t['id']] = {'ok': not per_task[t['id']], 'sha': head, 'dirty': dirty, 'served': sorted(served[t['id']]), 'visited': sorted(visited[t['id']])}
    save_touch(root, touch)
    if tree:
        kept = prev.get('tasks', {}) if prev.get('tree') == tree else {}
        kept.update({i: dict(r, tree=tree) for i, r in record.items()})
        full = a.task is None and a.changed is None
        green = not red if full else bool(prev.get('green')) and prev.get('tree') == tree
        root.joinpath(*PASS).write_text(json.dumps({'tree': tree, 'head': head, 'green': green and (not red), 'wrong': not a.no_wrong, 'tasks': kept}))
    if any((not touch.get(t['id'], {}).get('ok', True) for t in every)):
        log("screen coverage: pending (a task's golden walk is RED; fix it and walk again)")
    else:
        for w in screen_coverage(root, {t['id']: touch.get(t['id'], {}).get('visited') for t in every}, log):
            log(f'WARN {w}')
    return log.finish(red, f'{len(tasks)} task(s): empty floor and navigate-only fail, golden walks by clicks pass every eval within {BUDGET_RATIO:.0%} of max_steps' + ('' if a.no_wrong else '; no wrong answer credited') + (f'; {len(warns)} WARN (wrong answers credited: superset, or port task; equivalent formats rejected)' if warns else ''))
if __name__ == '__main__':
    sys.exit(main())
