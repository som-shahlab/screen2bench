"""Click every visible control in every UI state and label what happened.

    python3 sweep_controls.py [--route R ...] [--base-url URL]        (default routes: config.routes)
        [--seed N ...]          sweep each route once per seed (default: the first task's seed)
        [--task-start ID ...]   reset to that task's seed + id + clock and sweep its start page, then each state
                                along its golden path that shows controls no swept state showed
        [--no-waypoints]        with --task-start: the start pages only
        [--control NAME]        only that control (an overlay control: "Opener > Name", as printed)

Every check starts from a fresh env.start + route load (+ opening the overlay, for overlay states), clicks the
control's centre with the mouse at SCREEN coordinates (rects converted for the browser's zoom model), waits <= the settle cap (config
latency_ms / 1000 when set, else 1.5 s) and labels the result:
  ANSWERED  screenshot changed AND the DOM / URL / input values / contract state changed
  SILENT    nothing visible changed (also: dialog stayed open after typing + Cancel/Close, Back did not return)
  STUB      new text like "You do not have rights" / "not available" / "not included" / "coming soon" that no
            recording frame shows (a message a frame shows is the original's own: ANSWERED)
  EMPTY     a tab or opened overlay shows only headings, tabs, Close and its own name; clone/empty.json may cite a
            frame showing it empty (same format as disabled.json)
  UNCITED   disabled / aria-disabled with no evidence in clone/disabled.json, or evidence that does not hold
  COVERED   elementFromPoint(centre) is another element      SMALL  min(w, h) < min_target_px screen px (or its <label>'s)
  ERROR     console error or page error during the click      DISABLED  disabled / aria-disabled, cited in disabled.json (OK)
  SELF      link to exactly the current URL or an in-page anchor / already-selected radio, option or tab, a no-op click on the item marked selected, or one that pushes the URL already shown (OK)
  WARN      native <select> (its option list never shows in a screenshot), or Esc leaves an overlay open (OK); a
            cited disabled control painted live; a control without an ARIA role or accessible name
  DEAD      a text field took focus at its centre, but a click elsewhere in its visible box (a painted wrapper or cap
            within 40 px of the input, e.g. a search icon) leaves it unfocused: <= 4 points per field, from blurred
  NAMED     its aria-label differs from its own visible text or <label> text (case, spacing, a trailing ':' and a lone
            required '*' aside): one control read by two names; an icon-only control (no text, or only a glyph such as
            'x' or an arrow) is named by its aria-label and never flagged
States: clean (route as loaded); dialog/menu (inside each overlay a clean click opened); "dialog tab" (the controls
a tab inside an overlay adds, printed "Opener > Tab > Name"); "dialog in menu" (the overlay an item inside an
overlay opens, e.g. a menu item's dialog, "Opener > Item > Name"); typed_cancel (type in every
textbox of a dialog, then Cancel/Close must close it); esc; back (browser Back after a click that navigated).
Start states (route x seed / task start) with the same route and the same set of visible controls are swept once.
clone/disabled.json cites why each disabled control is disabled: {"<route>": {"<name>": {"evidence": "frame <video>_t<ms>.jpg"
| "user: <answer>"}}} (route as swept, e.g. "/settings", or with its tag, "/ [task <id>]"; name as printed, an overlay
control as "Opener > Name" or just "Name"). A disabled control with no entry is UNCITED "disabled without evidence".
Where clone/frames exists, a cited frame must be there, show the control's name (OCR) and show it faint next to the
frame's other text (frame_evidence.py, no model); otherwise UNCITED "disabled, but its evidence does not hold". The same
contrast rule runs on the clone's own screenshot first: a disabled control painted at the contrast of the enabled
controls next to it is WARN "marked disabled, but painted like the enabled controls next to it" (agents see pixels).
RED on SILENT, STUB, EMPTY, UNCITED, COVERED, SMALL, ERROR, DEAD, NAMED. Rows: clone/evidence/sweep-<utc>/<route-slug>.csv + PNGs of non-OK rows.
Common fixes: SILENT -> wire the control to the screen the recording shows; when no frame shows its click, its control
type's expected behaviour (a form's primary button posts its form, and opens the recorded screen its label names when
the action leads there; text the recording shows clicked, or draws as a link and that names a recorded screen, opens it),
never left without action (a control no recording shows: remove it);
STUB -> build the real screen, never a "no rights" toast; COVERED -> remove the overlapping element or fix zoom
(layout vs painted px); SMALL -> enlarge the hit area; ERROR -> fix the console/page error shown in the detail; DEAD -> make the whole box
focus the input (a <label for> wrapper, or mousedown on the box focuses it and prevents the blur); NAMED -> remove the
aria-label or make it equal the visible text.
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import hashlib
import io
import itertools
import json
import re
import sys
import time
import traceback
import unicodedata
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import (RECT_SCALE_JS, BenchError, Env, Log, build_note, die, find_root, load_config,  # noqa: E402
                          load_tasks, state_hash, task_clock)
from frame_evidence import GREY_RATIO, verify_disabled  # noqa: E402

RED_LABELS = {"SILENT", "STUB", "COVERED", "SMALL", "ERROR", "DEAD", "UNCITED", "EMPTY", "NAMED"}
# Controls whose job may already be done in the swept state: Refresh on unchanged data, Select All with all selected,
# Restore with nothing edited, a search with an empty query (12 such SILENT rows in one build, all working). A working
# one changes nothing there either, so "no change" is a WARN for them, not a RED.
IDEMPOTENT_RE = re.compile(r"\b(refresh|reload|restore|revert|(un|de)?select all)\b|\b(search|find)$|^clear( all| filters)?$", re.I)
OK_LABELS = {"ANSWERED", "DISABLED", "SELF"}
# roles agents and replay find controls by (implicit roles count: <button>, <a href>, <input>, <select>, <summary>)
ARIA_ROLES = {"button", "link", "tab", "menuitem", "menuitemcheckbox", "menuitemradio", "checkbox", "radio", "option",
              "combobox", "listbox", "textbox", "searchbox", "spinbutton", "slider", "switch", "treeitem"}
EVIDENCE_RE = re.compile(r"^(frame \S+_t\d+\.jpg|user: \S.*)$")
NO_EVIDENCE = "disabled without evidence: a recording frame or a user answer must show it disabled"
NO_CONTENT = "opened a panel with no content (only headings, tabs or Close)"
PAINTED_LIVE = "marked disabled, but painted like the enabled controls next to it"
NAMED_TWICE = "named twice: remove the aria-label or make it equal the visible text"
NO_ROLE = "clickable without role/name: agents and replay that find controls by role and name cannot reach it"
STUB_RE = re.compile(r"no(t)? (have )?(rights|access|permission)|not available|not included|coming soon|not implemented", re.I)
WAIT_S, POLL_S, STABLE_S = 1.5, 0.05, 0.15
FOCUS_S = 0.3  # a click in a field's box must focus its input within this
# A 400/409/422 answer to a fetch is the app validating input (it shows its own message), not a broken page.
BENIGN_CONSOLE = re.compile(r"Failed to load resource: the server responded with a status of 4(00|09|22)\b")

JS = r"""
(() => {
if (window.__bc) return;
const SEL = 'button,a[href],input:not([type=hidden]),select,textarea,summary,[role=button],[role=link],[role=tab],' +
  '[role=menuitem],[role=menuitemradio],[role=menuitemcheckbox],[role=checkbox],[role=radio],[role=combobox],' +
  '[role=textbox],[role=option],[role=switch],[onclick]';
const bc = window.__bc = {els: [], overlay: null, seen: null};
const visible = (el) => {
  const r = el.getBoundingClientRect(); if (r.width <= 0 || r.height <= 0) return false;
  const cs = getComputedStyle(el);
  if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0) return false;
  return !el.closest('[inert],[aria-hidden="true"],[hidden]');
};
const roleOf = (el) => {
  const r = el.getAttribute('role'); if (r) return r.split(' ')[0];
  const t = el.tagName.toLowerCase();
  if (t === 'a') return 'link'; if (t === 'button' || t === 'summary') return 'button';
  if (t === 'select') return el.multiple ? 'listbox' : 'combobox'; if (t === 'textarea') return 'textbox';
  if (t === 'input') {
    const ty = (el.type || 'text').toLowerCase();
    if (['button', 'submit', 'reset', 'image'].includes(ty)) return 'button';
    if (ty === 'checkbox' || ty === 'radio') return ty;
    return ty === 'range' ? 'slider' : 'textbox';
  }
  return 'generic';
};
const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
const nameOf = (el) => {
  let s = clean(el.getAttribute('aria-label')); if (s) return s.slice(0, 80);
  const lb = el.getAttribute('aria-labelledby');
  if (lb) { s = clean(lb.split(/\s+/).map((i) => document.getElementById(i)).filter(Boolean).map((e) => e.textContent).join(' ')); if (s) return s.slice(0, 80); }
  if (el.labels && el.labels.length) { s = clean([...el.labels].map((l) => l.textContent).join(' ')); if (s) return s.slice(0, 80); }
  if (!['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName)) { s = clean(el.innerText) || clean(el.textContent); if (s) return s.slice(0, 80); }
  return clean(el.getAttribute('title') || el.getAttribute('placeholder') || el.getAttribute('alt') || el.value || '').slice(0, 80);
};
// the control's own visible text (NAMED check): a field's <label> text, else its text; text inside an icon part
// (aria-hidden, svg, an icon/symbol class) and inside another control is not its own
const ICON = '[aria-hidden="true"],svg,[class*=icon],[class*=Icon],[class*=symbol],[class*=glyph]';
// text is visible when its element renders: no display:none/[hidden] ancestor, not visibility:hidden, not opacity 0
// on it or an ancestor (a display:contents element has no box of its own, so its nearest boxed ancestor decides)
const shown = (p) => {
  let q = p; while (q && getComputedStyle(q).display === 'contents') q = q.parentElement;
  if (!q) return false;
  if (q.checkVisibility) return q.checkVisibility({opacityProperty: true, visibilityProperty: true});
  for (let a = q; a; a = a.parentElement) { const cs = getComputedStyle(a); if (cs.display === 'none' || +cs.opacity === 0) return false; }
  return getComputedStyle(q).visibility !== 'hidden';
};
const textIn = (root, me) => {
  const out = [], w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) {
    const p = n.parentElement; if (!p || !clean(n.textContent)) continue;
    const ic = p.closest(ICON); if (ic && ic !== root && root.contains(ic)) continue;
    const ctl = p.closest('select,textarea,button,input'); if (ctl && ctl !== root && root.contains(ctl)) continue;
    if (me && me !== root && me.contains(p)) continue;
    if (!shown(p)) continue;
    out.push(n.textContent);
  }
  return clean(out.join(' '));
};
const ownText = (el) => {
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName)) {
    const ty = (el.type || '').toLowerCase();
    if (el.tagName === 'INPUT' && ['button', 'submit', 'reset'].includes(ty)) return clean(el.value);
    return clean([...(el.labels || [])].map((l) => textIn(l, el)).join(' '));
  }
  return textIn(el, null);
};
const desc = (el) => el ? {tag: el.tagName.toLowerCase(), id: el.id || '', cls: String(el.className || '').slice(0, 40)} : null;
bc.enumerate = (useOverlay) => {
  const root = useOverlay ? bc.overlay : document.body;
  if (!root || !root.isConnected) return null;
  const set = new Set(root.querySelectorAll(SEL));
  for (const el of root.querySelectorAll('*')) {
    if (set.has(el) || getComputedStyle(el).cursor !== 'pointer') continue;
    const p = el.parentElement; if (p && getComputedStyle(p).cursor === 'pointer') continue;
    set.add(el);
  }
  const els = [...set].filter((el) => visible(el) && !(el.parentElement && el.parentElement.closest(SEL) && set.has(el.parentElement.closest(SEL))));
  els.sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) ? -1 : 1);
  bc.els = els;
  const nth = {};
  // selected and clicking it cannot change anything: not an option of a multi-select (a click toggles it off), and
  // not one of several marked selected in one tab list or radio group (then which one is selected is the question)
  const selectedOne = (el) => {
    const on = (e) => ['aria-selected', 'aria-checked'].some((a) => e.getAttribute(a) === 'true');
    if (!on(el)) return false;
    const grp = el.closest('[role=listbox],[role=tablist],[role=radiogroup],[role=menu],[role=menubar],[role=grid],[role=tree]');
    if (!grp) return true;
    if (grp.getAttribute('aria-multiselectable') === 'true') return false;
    return [...grp.querySelectorAll('[aria-selected],[aria-checked]')].filter(on).length <= 1;
  };
  // marked as the chosen one of a set, so a click that changes nothing is right: aria-current, or a selected-looking
  // class (a selected note row marked "on", an attachment row "sel", a code row "cb-row-on") on the
  // only such control of its set. Not a
  // toggle (aria-pressed, switch, checkbox: its click must change something), not an option or menu item (a class
  // "active" there is the keyboard highlight), not one of several marked chips.
  const MARK = /(^(is-)?|-)(active|on|selected|current|sel)$/i, markCls = (e) => [...e.classList].some((c) => MARK.test(c));
  const markedOne = (el, role) => {
    if ((el.getAttribute('aria-current') || 'false') !== 'false') return true;
    if (!markCls(el) || el.hasAttribute('aria-pressed') ||
        ['switch', 'checkbox', 'option', 'menuitem', 'menuitemradio', 'menuitemcheckbox'].includes(role)) return false;
    // its set: the same tag sharing a class besides the marking one (rows with rows, chips with chips), in the nearest
    // ancestor that holds two of them
    const base = [...el.classList].filter((c) => !MARK.test(c));
    const peers = (a) => [...a.getElementsByTagName(el.tagName)].filter((e) => !base.length || base.some((c) => e.classList.contains(c)));
    let set = el.parentElement;
    while (set && set !== document.body && peers(set).length < 2) set = set.parentElement;
    return !set || peers(set).filter(markCls).length === 1;
  };
  bc.markedOne = markedOne;
  return els.map((el, i) => {
    const role = roleOf(el), name = nameOf(el), k = role + '|' + name; nth[k] = (nth[k] || 0);
    const r = el.getBoundingClientRect();
    // the click target: a checkbox's or radio's <label> text toggles it too, so its size is the larger of the two
    const hit = Math.max(...[r, ...[...(el.labels || [])].map((l) => l.getBoundingClientRect())]
      .map((b) => Math.min(b.width, b.height)));
    // the ARIA role: an <a> without href is generic, whatever roleOf calls it for the control key
    const aria = (el.tagName === 'A' && !el.hasAttribute('href') && !el.getAttribute('role')) ? 'generic' : role;
    return {i, role, name, aria, nth: nth[k]++, tag: el.tagName.toLowerCase(), x: r.left, y: r.top, w: r.width, h: r.height, hit,
      disabled: !!(el.disabled || el.getAttribute('aria-disabled') === 'true'), checked: !!el.checked,
      selected: selectedOne(el),
      current: ['aria-selected', 'aria-current', 'aria-pressed'].some((a) => (el.getAttribute(a) || 'false') !== 'false') ||
        [...el.classList].some((c) => /^(is-)?(active|on|selected|current|sel)$/i.test(c)),
      marked: markedOne(el, role),
      href: el.tagName === 'A' ? el.href : '', al: clean(el.getAttribute('aria-label')), own: ownText(el).slice(0, 120)};
  });
};
bc.scale = (zoom) => (RECT_SCALE)(zoom);
// EMPTY check: what a revealed panel shows besides headings, tabs, Close buttons and the clicked control's own name,
// inside rect r (layout px) or, with r null, inside the open overlay. Fields, images and tables count as content.
bc.content = (r, i) => {
  const me = bc.els[i], root = r ? document.body : bc.overlay;
  if (!root || !root.isConnected) return 'unknown';
  const own = clean(me ? (me.innerText || me.textContent) : '');
  const SKIP = 'h1,h2,h3,h4,h5,h6,[role=heading],[role=tab],[role=tablist],legend,caption';
  const CLOSE = /^(close|cancel|ok|done|back|x|×|✕|✖)$/i;
  const inR = (b) => !r || (b.width > 0 && b.right > r.x && b.left < r.x + r.w && b.bottom > r.y && b.top < r.y + r.h);
  const skip = (el) => !visible(el) || (me && me.contains(el)) || el.closest(SKIP) ||
    (() => { const c = el.closest('button,[role=button],a'); return !!c && CLOSE.test(clean(c.textContent)); })();
  const out = [];
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) {
    const t = clean(n.textContent), el = n.parentElement;
    if (!t || !el || t === own || skip(el)) continue;
    const rg = document.createRange(); rg.selectNodeContents(n);
    if (inR(rg.getBoundingClientRect())) out.push(t);
  }
  for (const el of root.querySelectorAll('input:not([type=hidden]),select,textarea,img,canvas,svg,table,iframe'))
    if (!skip(el) && inR(el.getBoundingClientRect()) && Math.min(el.getBoundingClientRect().width, el.getBoundingClientRect().height) >= 16)
      out.push('<' + el.tagName.toLowerCase() + '>');
  return out.join(' ');
};
bc.tabRects = (i) => [...document.querySelectorAll('[role=tab],[role=tablist]'), bc.els[i]].filter(Boolean)
  .map((e) => { const b = e.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; });
// paint_check: render control i as if enabled (on=false) or restore it (on=true), to see what its disabled styling does
bc.disabledAttrs = (i, on) => {
  const el = bc.els[i];
  if (!on) { el.__bcSaved = [el.hasAttribute('disabled'), el.getAttribute('aria-disabled')];
             el.removeAttribute('disabled'); el.removeAttribute('aria-disabled'); }
  else if (el.__bcSaved) { const [d, a] = el.__bcSaved; if (d) el.setAttribute('disabled', ''); if (a !== null) el.setAttribute('aria-disabled', a); }
  void el.offsetWidth;
};
bc.probe = (i, zoom) => {
  const el = bc.els[i], s = bc.scale(zoom), r = el.getBoundingClientRect();
  if (r.top < 0 || r.left < 0 || r.bottom * s > innerHeight || r.right * s > innerWidth) el.scrollIntoView({block: 'center', inline: 'center'});
  const aim = () => {  // a link wrapped onto two lines has two boxes, and its bounding box's centre falls between them: aim at the larger
    const rs = [...el.getClientRects()].filter((b) => b.width > 0 && b.height > 0);
    const t = rs.length > 1 ? rs.reduce((a, b) => (b.width * b.height > a.width * a.height ? b : a)) : el.getBoundingClientRect();
    const x = t.left + t.width / 2, y = t.top + t.height / 2, hit = document.elementFromPoint(x * s, y * s);
    // a scrolling panel clips the centre (a row below the panel's fold): the panel scrolls, as an agent scrolls it
    let clip = false;
    for (let a = el.parentElement; a && a !== document.body && !clip; a = a.parentElement) {
      const b = a.getBoundingClientRect();
      clip = /auto|scroll|hidden/.test(getComputedStyle(a).overflow) && (x < b.left || x > b.right || y < b.top || y > b.bottom);
    }
    return [x * s, y * s, hit, hit && (hit === el || el.contains(hit) || (hit.tagName === 'LABEL' && hit.control === el)), clip];
  };
  let [cx, cy, hit, ok, clip] = aim();
  if (!ok && clip) { el.scrollIntoView({block: 'center', inline: 'center'}); [cx, cy, hit, ok] = aim(); }
  // "already selected" is read here, at the click, for the control or the row it sits in (a code link inside
  // the selected code row): the app may mark that row after the list was read
  let marked = false;
  for (let a = el, k = 0; a && a !== document.body && k < 4 && !marked; a = a.parentElement, k++) marked = bc.markedOne(a, roleOf(a));
  return {sx: cx, sy: cy, covered: !ok, cover: ok ? null : desc(hit), marked};
};
bc.focusedIs = (i) => document.activeElement === bc.els[i];
bc.blur = () => document.activeElement && document.activeElement.blur && document.activeElement.blur();
const filled = (el) => { const cs = getComputedStyle(el);
  return cs.backgroundImage !== 'none' || !/^(transparent|rgba\(.*,\s*0\))$/.test(cs.backgroundColor); };
const painted = (el) => { const cs = getComputedStyle(el);
  return filled(el) ||
    ['Top', 'Right', 'Bottom', 'Left'].some((d) => parseFloat(cs['border' + d + 'Width']) > 0 && cs['border' + d + 'Style'] !== 'none'); };
// The field's visible box: the closest painted ancestor that contains the input and is <= 40 screen px larger each way;
// with none, the outermost such ancestor (a flex group of a painted cap + the input). Returns <= 4 points inside the box
// but outside the input (left/right caps, top/bottom padding) that paint as part of the box and are no other control.
bc.fieldPoints = (i, zoom) => {
  const el = bc.els[i], s = bc.scale(zoom), r = el.getBoundingClientRect();
  let box = null;
  for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
    const b = a.getBoundingClientRect();
    if (b.left > r.left + 0.5 || b.top > r.top + 0.5 || b.right < r.right - 0.5 || b.bottom < r.bottom - 0.5 ||
        (b.width - r.width) * s > 40 || (b.height - r.height) * s > 40) break;
    box = a;
    if (painted(a)) break;
  }
  if (!box) return null;
  const b = box.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2, pts = [];
  for (const [where, x, y, gap] of [['left', (b.left + r.left) / 2, cy, r.left - b.left], ['right', (r.right + b.right) / 2, cy, b.right - r.right],
                                    ['top', cx, (b.top + r.top) / 2, r.top - b.top], ['bottom', cx, (r.bottom + b.bottom) / 2, b.bottom - r.bottom]]) {
    if (gap * s < 3) continue;
    const hit = document.elementFromPoint(x * s, y * s);
    if (!hit || hit === el || !box.contains(hit)) continue;
    const ctl = hit.closest(SEL);
    if ((ctl && ctl !== el && !ctl.contains(el)) || bc.els.some((c) => c !== el && !c.contains(el) && c.contains(hit))) continue;
    let p = hit; while (p !== box && !painted(p)) p = p.parentElement;
    if (!painted(p)) continue;
    // an input that draws its own border is its own box: beside it only a separate filled piece (an icon cap) is the
    // field's, not a wrapper's own padding, ruled (a textarea in a section with a bottom rule) or filled
    // (a textarea in a white dialog body)
    if (painted(el) && (p === box || !filled(p))) continue;
    pts.push({where, sx: x * s, sy: y * s, hit: desc(hit)});
  }
  const sel = el.id ? '#' + el.id : el.tagName.toLowerCase() + [...el.classList].map((c) => '.' + c).join('');
  return {sel, pts};
};
bc.sig = () => ({url: location.href, text: document.body.innerText, html: document.body.outerHTML,
  vals: [...document.querySelectorAll('input,textarea,select')].map((e) => (e.type === 'checkbox' || e.type === 'radio') ? String(e.checked) : e.value).join('\u0001')});
bc.mark = () => { bc.seen = new WeakSet([...document.querySelectorAll('*')].filter(visible)); };
bc.findOverlay = () => {
  if (!bc.seen) return null;  // a step loaded a new document after the mark: nothing on it was seen before
  const cands = [...document.querySelectorAll('*')].filter((el) => {
    if (bc.seen.has(el) || !visible(el)) return false;
    const cs = getComputedStyle(el);
    return ['dialog', 'alertdialog', 'menu', 'listbox'].includes(el.getAttribute('role')) || el.getAttribute('aria-modal') === 'true' ||
      ((cs.position === 'fixed' || cs.position === 'absolute') && (parseInt(cs.zIndex) || 0) > 0);
  }).filter((el) => [...el.querySelectorAll(SEL)].some(visible));
  const outer = cands.filter((el) => !cands.some((o) => o !== el && o.contains(el)));
  if (!outer.length) return null;
  bc.overlay = outer[0];
  const roled = bc.overlay.matches('[role]') ? bc.overlay : bc.overlay.querySelector('[role=dialog],[role=alertdialog],[role=menu],[role=listbox]');
  const role = roled ? roled.getAttribute('role') : 'overlay';
  return {kind: ['menu', 'listbox'].includes(role) ? 'menu' : 'dialog', role};
};
bc.overlayOpen = () => !!(bc.overlay && bc.overlay.isConnected && visible(bc.overlay));
// a modal an earlier step opened, still up: later states are inside it (a menu or a plain fixed panel is not carried)
const MODAL = '[aria-modal=true],[role=dialog],[role=alertdialog]';
// Before a step: an open modal is the overlay unless the step opens a new one. Open = its centre is on screen and hit
// by a click there (a closed drawer moved off screen or a wrapper at opacity 0 still passes visible()); it widens only
// to fixed/absolute wrappers that hold no control of their own (a shade), never to an app shell.
bc.carryModal = (zoom) => {
  const s = bc.scale(zoom);
  const open = (m) => {
    for (let a = m; a; a = a.parentElement) if (parseFloat(getComputedStyle(a).opacity) === 0) return false;
    const r = m.getBoundingClientRect(), x = (r.left + r.width / 2) * s, y = (r.top + r.height / 2) * s;
    if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return false;
    const hit = document.elementFromPoint(x, y);
    return !!hit && m.contains(hit);
  };
  const m = [...document.querySelectorAll(MODAL)].filter((e) => visible(e) && open(e)).pop();
  if (!m) return;
  bc.overlay = m;
  for (let a = m.parentElement; a && a !== document.body; a = a.parentElement) {
    if ([...a.querySelectorAll(SEL)].some((c) => !m.contains(c) && visible(c))) break;
    const cs = getComputedStyle(a);
    if ((cs.position === 'fixed' || cs.position === 'absolute') && (parseInt(cs.zIndex) || 0) > 0) bc.overlay = a;
  }
};
bc.modalOpen = () => bc.overlayOpen() && (bc.overlay.matches(MODAL) || !!bc.overlay.querySelector(MODAL));
// a modal open on load blocks the page when a control outside it can't be hit (a docked panel with role=dialog doesn't)
bc.blocks = (zoom) => { const s = bc.scale(zoom);
  return bc.modalOpen() && [...document.querySelectorAll(SEL)].some((c) => {
    if (bc.overlay.contains(c) || !visible(c)) return false;
    const r = c.getBoundingClientRect(), x = (r.left + r.width / 2) * s, y = (r.top + r.height / 2) * s;
    if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return false;
    const h = document.elementFromPoint(x, y);
    return !h || !(h === c || c.contains(h));
  }); };
})()
"""
JS = JS.replace("(RECT_SCALE)", RECT_SCALE_JS)

# Installed before the app's scripts: the one-shot setTimeout timers (0.2-10 s) not armed by another timer, so a check
# can wait out a toast an earlier step left on screen ("Downloaded ..." toasts from the golden path's Download steps
# vanished during the next check, so a click that changed nothing read as ANSWERED, or under load as SILENT). Timers a
# timer callback arms (polling, tickers) are left out, or a poller would hold every check at the cap.
TIMERS_JS = r"""(() => {
  if (window.__bcTimers) return;
  const due = new Map(), fired = new Map(), st = window.setTimeout, ct = window.clearTimeout, ci = window.clearInterval;
  let inTimer = 0, input = -1;
  for (const ev of ['pointerdown', 'keydown', 'input']) window.addEventListener(ev, () => { input = performance.now(); }, true);
  window.__bcTimers = due;
  window.setTimeout = function (fn, ms, ...a) {
    if (typeof fn !== 'function') return st.call(window, fn, ms, ...a);
    const key = String(fn).slice(0, 400) + '|' + ms;
    let id;
    id = st.call(window, function () { due.delete(id); fired.set(key, performance.now()); inTimer++; try { return fn.apply(this, arguments); } finally { inTimer--; } }, ms, ...a);
    const d = Number(ms) || 0;
    // a poller that re-arms after an await (outside its callback): the same code and delay again with no user input
    // since it last fired; a toast armed again by the next click is still waited for
    const poll = fired.has(key) && fired.get(key) >= input;
    if (!inTimer && !poll && d >= 200 && d <= 10000) due.set(id, performance.now() + d);
    return id;
  };
  window.clearTimeout = function (id) { due.delete(id); return ct.call(window, id); };
  window.clearInterval = function (id) { due.delete(id); return ci.call(window, id); };  // ids are shared
})();"""
TIMER_CAP_S = 10.0
# Counts history.pushState calls to the URL already shown: an app's own "go to this screen" when it is open (a
# lab app's activity buttons), which changes nothing, like a link to the current page (replaceState is left out: apps use it to
# tweak history state in place).
PUSH_JS = r"""(() => {
  if (window.__bcSamePush !== undefined) return;
  window.__bcSamePush = 0;
  const push = history.pushState;
  history.pushState = function (st, title, url) {
    try { if (url != null && new URL(url, location.href).href === location.href) window.__bcSamePush++; } catch (e) { /* bad URL */ }
    return push.apply(this, arguments);
  };
})();"""


def sig(page) -> dict:
    for n in range(3):  # a click or Back that loads a new document destroys the old one's context: read the new one
        try:
            page.evaluate(JS)
            s = page.evaluate("window.__bc.sig()")
            break
        except Exception as e:
            if n == 2 or "context was destroyed" not in str(e):
                raise
            page.wait_for_load_state()
    # screenshot(caret="hide") leaves style="" on every input; a re-render drops it again (re-clicking the
    # selected note rebuilt the editor and read as "DOM changed but nothing visible"), so an empty style is no change
    s["html"] = hashlib.sha256(s["html"].replace(' style=""', "").encode()).hexdigest()
    return s


def settle(page, before: dict | None = None, wait_s: float = WAIT_S) -> dict:
    """Poll the DOM signature: return once it changed (vs `before`) and held still for STABLE_S, or at wait_s."""
    t0, last, still = time.monotonic(), sig(page), time.monotonic()
    while time.monotonic() - t0 < wait_s:
        time.sleep(POLL_S)
        cur = sig(page)
        if cur != last:
            last, still = cur, time.monotonic()
        elif time.monotonic() - still >= STABLE_S and (before is None or cur != before):
            break
    return last


def _path(url: str) -> str:
    return urlsplit(url).path or "/"


def _shape(url: str, ids=frozenset()) -> str:
    """The path with every segment that holds a digit or is an entity id of the contract state generic
    (/calendar/event/ev7 -> /calendar/event/:id, /patient/chen-linda/orders -> /patient/:id/orders): the coverage key
    of a waypoint, so a control on one entity's page is not swept again on each sibling's (without it, one control on an
    entity page is swept and reported once per task, and apps that name records by slug re-sweep every record)."""
    return "/".join(":id" if any(ch.isdigit() for ch in seg) or unquote(seg) in ids else seg
                    for seg in _path(url).split("/")) or "/"


def _ids(state) -> set:
    """The string values of every id, slug and *_id key in a contract state that look like an entity id (a digit, '-'
    or '_' in them: chen-linda, patterson_margaret, ev7), the ids a URL may carry. A plain word ("inbox", "notes" as a
    folder id) is left out: it is also a page's own path segment, and hiding it would merge different screens."""
    out, todo = set(), [state]
    while todo:
        o = todo.pop()
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, str) and len(v) > 1 and (k in ("id", "slug") or k.endswith("_id")) and \
                        re.search(r"[0-9_-]", v):
                    out.add(v)
                todo.append(v)
        elif isinstance(o, list):
            todo.extend(o)
    return out


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_") or "root"


def load_disabled(root: Path, name: str = "disabled.json") -> dict:
    """clone/<name> ({} when absent): {"<route>": {"<name>": {"evidence": "frame ..." | "user: ..."}}}. disabled.json
    cites disabled controls, empty.json panels the recording shows empty."""
    p = root / "clone" / name
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text())
    except ValueError as e:
        raise BenchError(f"clone/{name} is not valid JSON: {e}") from e
    if not isinstance(d, dict) or not all(isinstance(v, dict) for v in d.values()):
        raise BenchError(f'clone/{name} must be {{"<route>": {{"<name>": {{"evidence": "..."}}}}}}')
    return d


def role_name_warn(row: dict) -> dict | None:
    """A WARN row for a checked control with no ARIA role in ARIA_ROLES or an empty accessible name."""
    if "aria" not in row or (row["aria"] in ARIA_ROLES and row["control"]):
        return None
    return {**row, "label": "WARN", "detail": f"{NO_ROLE} (role {row['aria']}, name {row['control']!r})"}


def _name_norm(s: str) -> str:
    """A name as compared by name_split: case and spacing folded, a trailing ':' and a lone required '*' dropped."""
    s = re.sub(r"\s+", " ", s or "").strip().lower()
    return re.sub(r"^[\s*]+|[\s:*]+$", "", s)


def icon_only(text: str) -> bool:
    """No own text, or only symbols: a glyph (x, ×, an arrow, '+', '...') names nothing, so an aria-label names it."""
    t = _name_norm(text).replace(" ", "")
    return len(t) <= 1 or not any(unicodedata.category(ch)[0] in "LN" for ch in t)


def name_split(row: dict) -> dict | None:
    """A NAMED row (RED) for a control whose aria-label differs from its own visible text or <label> text: agents and
    golden steps read one name, the accessibility tree the other, and a step written against one misses the control.
    Icon-only controls (icon_only text) are named by their aria-label alone and are never flagged."""
    al, own = row.get("al") or "", row.get("own") or ""
    if not al or icon_only(own) or _name_norm(al) == _name_norm(own):
        return None
    return {**row, "label": "NAMED", "detail": f"{NAMED_TWICE}: aria-label {al[:60]!r} vs visible {own[:60]!r}"}


def name_rows(row: dict) -> list[dict]:
    """The extra rows a checked control adds: role/name WARN and the NAMED split."""
    return [w for w in (role_name_warn(row), name_split(row)) if w]


def self_link(page, href: str) -> bool:
    """A link is SELF only when following it cannot change anything: its URL is the current URL exactly, or it is
    an in-page anchor (same URL up to a fragment that names an element on the page). Comparing URLs without their
    fragments called href="#" (a dead link) and hash-routed links (#/a vs #/b, different screens) SELF, a false GREEN."""
    if href == page.url:
        return True
    base, _, frag = href.partition("#")
    return (base == page.url.split("#")[0] and bool(frag) and not frag.startswith(("/", "!"))
            and page.evaluate("f => !!document.getElementById(f)", frag))


class Sweep:
    disabled: dict = {}  # clone/disabled.json
    empty: dict = {}  # clone/empty.json: panels a recording frame (or the user) shows empty
    root: Path | None = None  # project root: a cited frame is checked against clone/frames when present

    def __init__(self, cfg: dict, base: str, seed: int, out: Path):
        from playwright.sync_api import sync_playwright
        self.env, self.base, self.seed, self.clock, self.out = Env(base), base.rstrip("/"), seed, cfg["clock"], out
        self.task_id, self.only, self.tag = None, None, ""  # per start state / --control / file-name tag
        # a mid-task state: the golden steps replayed after every reset, and whether the last one left an overlay open
        self.cfg, self.prefix, self.base_overlay = cfg, [], False
        self.covered: set = set()  # (URL path shape, role, name, disabled) of every control a state swept so far showed
        self.ids: set = set()  # entity ids in the contract state after each task's reset: URL segments _shape hides
        self.ids_from: set = set()  # the (seed, task) resets they were read from
        lat = cfg.get("latency_ms")
        self.wait_s = float(lat) / 1000 if lat else WAIT_S  # settle cap: the recorded latency, if approved
        self.load_s = max(1.0, self.wait_s) if lat else 1.0
        self.zoom, self.min_px = float(cfg["zoom"] or 1), float(cfg["min_target_px"])
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch()
        vw, vh = cfg["viewport"]
        self.viewport = {"width": vw, "height": vh}
        self.ctx = self.new_context()

    def reset(self) -> None:
        self.env.start(self.seed, self.task_id, self.clock)
        if (self.seed, self.task_id) not in self.ids_from:
            self.ids_from.add((self.seed, self.task_id))
            try:
                self.ids |= _ids(self.env.state())
            except BenchError:  # a contract hiccup must not stop the sweep; a sibling page is then swept again
                pass

    def new_context(self):
        ctx = self.browser.new_context(viewport=self.viewport)
        ctx.add_init_script(TIMERS_JS)
        ctx.add_init_script(PUSH_JS)
        return ctx

    def new_page(self):
        """A page in a new browser context: storage an earlier check wrote (a preference kept in localStorage) is
        gone, as the server state the reset cleared is, and as it is for an agent's episode."""
        self.ctx.close()
        self.ctx = self.new_context()
        return self.ctx.new_page()

    def quiet(self, page) -> None:
        """Wait out the one-shot timers still pending (a toast's removal), then settle, so the check starts from a
        screen that changes only when the control is clicked."""
        left = page.evaluate("() => Math.max(0, ...[...(window.__bcTimers || new Map()).values()]"
                             ".map((t) => t - performance.now()))")
        if left > 0:
            page.wait_for_timeout(min(left, TIMER_CAP_S * 1000) + 50)
            settle(page, wait_s=self.wait_s)

    def close(self):
        self.browser.close()
        self.pw.stop()

    def fresh_browser(self):
        """A new browser per start state: one Chromium driven through ~1,500 pages in a 15-task run ends with
        'Unable to capture screenshot' (measured 2026-10-06; the same starts pass when swept alone)."""
        self.browser.close()
        self.browser = self.pw.chromium.launch()
        self.ctx = self.new_context()

    def open(self, route: str, opener: tuple | None = None, tab: tuple | None = None):
        """Fresh env.start + route load; with an opener, click it and require an overlay; with a tab, then click
        that control inside the overlay: a tab (its panel's controls are a state of their own) or an item that opens
        an overlay of its own (a menu item's dialog), which then becomes the overlay swept. Returns the page."""
        self.reset()
        page = self.new_page()
        page.errors = []  # type: ignore[attr-defined]
        page.on("console", lambda m: m.type == "error" and not BENIGN_CONSOLE.search(m.text)
                and page.errors.append(f"console: {m.text}"))
        page.on("pageerror", lambda e: page.errors.append(f"pageerror: {e}"))
        page.goto(self.base + route)
        settle(page, wait_s=self.load_s)
        if self.prefix:
            self.replay(page, self.prefix)
        elif self.base_overlay:  # a modal open on load (start_keys): it is the overlay swept
            page.evaluate(JS)
            page.evaluate("z => window.__bc.carryModal(z)", self.zoom)
        if opener:
            c = self.find(page, opener, False, wait_s=5)
            page.evaluate("window.__bc.mark()")
            if c:
                before = sig(page)  # taken BEFORE the click, so settle can return as soon as the overlay is up
                self.click(page, c)
                settle(page, before, self.wait_s)
            if not c or not page.evaluate("window.__bc.findOverlay()"):
                page.close()
                raise RuntimeError(f"opener {opener[1]!r} " + ("did not open its overlay" if c else "not found"))
            if tab:
                t = self.find(page, tab, True)
                if not t:
                    page.close()
                    raise RuntimeError(f"tab {opener[1]} > {tab[1]!r} not found in its overlay")
                before = sig(page)
                page.evaluate("window.__bc.mark()")
                self.click(page, t)
                settle(page, before, self.wait_s)
                page.evaluate("window.__bc.findOverlay()")  # a new overlay replaces the old one; none: unchanged
        self.quiet(page)
        return page

    def replay(self, page, steps: list[dict]) -> bool:
        """Perform golden steps with walk_golden's own step executor (the agent's gestures). Marks the page before the
        last step, so findOverlay() afterwards finds an overlay that step opened; a modal already open before it stays
        the overlay while it is up (a task-easy-1 build: step 13 opens a form dialog, step 14 fills it, and the page under the
        dialog's shade was swept: 4 false COVERED). Returns whether an overlay is open; raises RuntimeError if a step
        fails (walk_golden reports that failure itself)."""
        from walk_golden import do_step, track_requests
        if not hasattr(page, "_inflight"):  # walk_golden.settle waits on open requests
            track_requests(page)
        for n, st in enumerate(steps, 1):
            if n == len(steps):
                page.evaluate(JS)  # here, not once at the top: an earlier step may have loaded a new document
                page.evaluate("z => { window.__bc.carryModal(z); window.__bc.mark(); }", self.zoom)
            r = do_step(page, st, self.cfg)
            if not r["ok"]:
                raise RuntimeError(f"golden step {n} failed: {r.get('error')}")
        settle(page, wait_s=self.wait_s)
        page.evaluate(JS)
        return page.evaluate("!!(window.__bc.findOverlay() || window.__bc.modalOpen())")

    def waypoint(self, task: dict, after: int) -> tuple[int, list[tuple], bool] | None:
        """The next state inside a task: replay its golden path from a reset and, after each step past `after`, list
        the visible controls. The first step whose state shows a control no swept state showed (self.covered, keyed by
        URL path, role, name and disabled, so a control greyed only in a new record counts as new) is returned as
        (steps to replay, its new control keys, overlay open); None when no later step shows one. Called again after
        that state is swept, so the overlays it opened count as covered and a screen is swept once."""
        golden = task.get("golden") or []
        self.reset()
        page = self.new_page()
        try:
            page.goto(self.base + task.get("start", "/"))
            settle(page, wait_s=self.load_s)
            if after:
                self.replay(page, golden[:after])
            for i in range(after + 1, len(golden) + 1):
                try:
                    ov = self.replay(page, golden[i - 1:i])
                except RuntimeError:
                    return None  # walk_golden reports a broken golden path; the states before it were swept
                self.quiet(page)  # as open() does before a check: a control a timer removes (an Undo toast) is not listed
                cs = self.enumerate(page, ov) or []
                path = _shape(page.url, self.ids)
                new = [c for c in cs if (path, c["role"], c["name"], c["disabled"]) not in self.covered]
                self.covered.update((path, c["role"], c["name"], c["disabled"]) for c in cs)
                if new:
                    return i, [(c["role"], c["name"], c["nth"]) for c in new], ov
            return None
        finally:
            page.close()

    def enumerate(self, page, in_overlay: bool) -> list[dict]:
        page.evaluate(JS)
        return page.evaluate("o => window.__bc.enumerate(o)", in_overlay) or []

    def find(self, page, key: tuple, in_overlay: bool, wait_s: float = 0):
        """The control with this key; for up to wait_s while it is missing (a loaded machine paints late)."""
        t_end = time.monotonic() + wait_s
        while not (c := next((c for c in self.enumerate(page, in_overlay)
                              if (c["role"], c["name"], c["nth"]) == key), None)) and time.monotonic() < t_end:
            page.wait_for_timeout(250)
        return c

    def probe(self, page, c: dict) -> dict:
        return page.evaluate("([i, z]) => window.__bc.probe(i, z)", [c["i"], self.zoom])

    def click(self, page, c: dict) -> None:
        pr = self.probe(page, c)
        page.mouse.click(pr["sx"], pr["sy"])

    def state_hash(self) -> str:
        try:
            return state_hash(self.env.state())
        except BenchError:  # a contract hiccup must not mask the UI verdict
            return ""

    def shot(self, row: dict, page) -> dict:
        if row["label"] not in OK_LABELS:
            self.out.mkdir(parents=True, exist_ok=True)
            p = self.out / f"{_slug(self.tag + row['route'] + '__' + row['state'] + '__' + row['control'])[:90]}.png"
            page.screenshot(path=str(p))
            row["detail"] = (row["detail"] + f" [{p.name}]").strip()
        return row

    def evidence(self, route: str, name: str, opener: tuple | None, tab: tuple | None = None,
                 table: dict | None = None, missing: str = NO_EVIDENCE) -> str | None:
        """None when clone/disabled.json (or `table`) cites a frame or a user answer for this control, else why not.
        A disabled.json frame must show the control greyed; an empty.json frame must show its name."""
        names = [name] + ([f"{opener[1]} > {name}"] if opener else []) + ([f"{opener[1]} > {tab[1]} > {name}"] if tab else [])
        for scr in dict.fromkeys([route, f"{route}{self.tag}".strip()]):
            for n in names:
                e = ((self.disabled if table is None else table).get(scr) or {}).get(n)
                if e is not None:
                    ev = e.get("evidence") if isinstance(e, dict) else None
                    if not (isinstance(ev, str) and EVIDENCE_RE.match(ev)):
                        return f'{missing} (entry {scr!r} > {n!r} has evidence {ev!r}, not "frame <video>_t<ms>.jpg" or "user: <answer>")'
                    if not ev.startswith("frame "):
                        return None
                    return self.frame_check(ev, n) if table is None else self.shown_check(ev, n)
        return missing

    def shown_check(self, ev: str, name: str) -> str | None:
        """None if the cited frame exists and OCR finds the control's name in it (or frames are absent here)."""
        from frame_evidence import _words, find_frame, locate, ocr_boxes
        if not (self.root and (self.root / "clone" / "frames").is_dir()):
            return None
        f = ev.removeprefix("frame ").strip()
        path = find_frame(self.root, f)
        if path is None:
            return f"its evidence does not hold: cited frame {f!r} is not in clone/frames"
        try:
            hit = locate([(t, b) for t, b in ocr_boxes(path) if _words(t)], name.split(" > ")[-1])
        except Exception as e:  # noqa: BLE001 — no OCR engine: say so, do not crash the sweep
            return f"could not check the cited frame: {e}"
        return None if hit else f"its evidence does not hold: cited frame {path.name} does not show {name.split(' > ')[-1]!r}"

    def recorded(self, text: str) -> str | None:
        """The recording frame whose OCR shows this line of text (the original app's own message), else None."""
        if "_ft" not in self.__dict__:
            self._ft = None
            if self.root and any((self.root / "clone" / "frames").glob("*/index.json")):
                from check_ui_text import FrameText, frame_texts
                try:
                    self._ft = FrameText(frame_texts(self.root, lambda m: None))
                except BenchError:
                    pass
        return self._ft.find(text) if self._ft else None

    def empty_check(self, page, c: dict, h0: bytes, h1: bytes, overlay: bool) -> str | None:
        """NO_CONTENT when a tab or opened overlay reveals nothing but headings, tabs, Close buttons and its own name:
        an opened overlay is read whole; a tab, inside the region its click repainted (tab strip masked out)."""
        if overlay:
            got = page.evaluate("([r, i]) => window.__bc.content(r, i)", [None, c["i"]])
        else:
            import numpy as np
            from PIL import Image
            a, b = (np.asarray(Image.open(io.BytesIO(h)).convert("RGB"), dtype=int) for h in (h0, h1))
            if a.shape != b.shape:
                return None
            mask = np.abs(a - b).max(axis=2) > 24
            z = page.evaluate("z => window.__bc.scale(z)", self.zoom)
            for x0, y0, x1, y1 in page.evaluate("i => window.__bc.tabRects(i)", c["i"]):
                mask[max(0, int(y0 * z) - 2):int(y1 * z) + 3, max(0, int(x0 * z) - 2):int(x1 * z) + 3] = False
            ys, xs = np.nonzero(mask)
            if len(xs) < 50:
                return None  # nothing but the tab strip repainted: no panel to check
            r = {"x": xs.min() / z, "y": ys.min() / z, "w": (xs.max() - xs.min() + 1) / z, "h": (ys.max() - ys.min() + 1) / z}
            got = page.evaluate("([r, i]) => window.__bc.content(r, i)", [r, c["i"]])
        return None if re.search(r"[A-Za-z0-9]{2}|<", got or "") else NO_CONTENT

    def frame_check(self, ev: str, name: str) -> str | None:
        """None if the cited frame shows the control greyed (or frames are absent here), else why not; cached."""
        cache = self.__dict__.setdefault("_frame_cache", {})
        if (ev, name) not in cache:
            try:
                why = verify_disabled(self.root, ev, name) if self.root else None
            except Exception as e:  # noqa: BLE001 — no OCR engine, unreadable image: say so, do not crash the sweep
                why = f"could not check the cited frame: {e}"
            cache[(ev, name)] = f"disabled, but its evidence does not hold: {why}" if why else None
        return cache[(ev, name)]

    @staticmethod
    def ink(rgb, box) -> float:
        """Ink contrast of a control's box: the largest per-channel distance from the background (median) to its 1st or
        99th percentile pixel, so dark text on light, light text on a fill and padded boxes all measure their glyphs."""
        import numpy as np
        x0, y0, x1, y1 = (int(round(v)) for v in box)
        a = rgb[max(0, y0):max(y0 + 1, y1), max(0, x0):max(x0 + 1, x1)].reshape(-1, 3)
        if a.size == 0:
            return 0.0
        bg = np.median(a, axis=0)
        return float(max(np.max(bg - np.percentile(a, 1, axis=0)), np.max(np.percentile(a, 99, axis=0) - bg)))

    def paint_check(self, page, key: tuple, in_overlay: bool) -> str | None:
        """None when a disabled control is painted faint (frame_evidence's rule on the clone's own pixels: ink contrast
        under GREY_RATIO of the median of the 6 nearest enabled controls), else why not. Selected/current controls
        (aria-selected/current/pressed, or an active/on/selected/current class) are exempt. Also None when its own
        disabled styling greys it (removing disabled/aria-disabled raises its ink by 25%+ or changes its fill colour), or
        it has the greyed primary-button look (light text on a mid-grey colourless fill most neighbours do not share; one build greys by a
        missing class). An agent sees pixels, not
        aria-disabled: a control that looks live and does nothing is a dead control to it."""
        try:
            import numpy as np
            from PIL import Image
        except ImportError:
            return None
        c = self.find(page, key, in_overlay)
        self.probe(page, c)  # scrolls it into view
        cs = self.enumerate(page, in_overlay)
        me = next((x for x in cs if (x["role"], x["name"], x["nth"]) == key), None)
        if me is None or me["current"]:
            return None  # the selected tab / current view: highlighted on purpose, and clicking it rightly does nothing
        z = page.evaluate("z => window.__bc.scale(z)", self.zoom)
        vw, vh = self.viewport["width"], self.viewport["height"]
        box = lambda x: (x["x"] * z, x["y"] * z, (x["x"] + x["w"]) * z, (x["y"] + x["h"]) * z)  # noqa: E731
        inside = lambda b: b[0] >= 0 and b[1] >= 0 and b[2] <= vw and b[3] <= vh and b[2] - b[0] >= 4 and b[3] - b[1] >= 4  # noqa: E731
        mb = box(me)
        if not inside(mb):
            return None
        cx, cy = (mb[0] + mb[2]) / 2, (mb[1] + mb[3]) / 2
        near = sorted((b for x in cs if not x["disabled"] and x is not me and inside(b := box(x))
                       and not (b[0] <= mb[0] and b[1] <= mb[1] and b[2] >= mb[2] and b[3] >= mb[3])
                       and not (mb[0] <= b[0] and mb[1] <= b[1] and mb[2] >= b[2] and mb[3] >= b[3])),
                      key=lambda b: ((b[0] + b[2]) / 2 - cx) ** 2 + ((b[1] + b[3]) / 2 - cy) ** 2)[:6]
        if len(near) < 3:
            return None  # too few enabled controls nearby to compare against: accept
        shot = lambda: np.asarray(Image.open(io.BytesIO(page.screenshot())).convert("RGB"), dtype=float)  # noqa: E731
        rgb = shot()
        ref, mine = float(np.median([self.ink(rgb, b) for b in near])), self.ink(rgb, mb)
        if ref < 24 or mine < GREY_RATIO * ref:
            return None  # greyed, or its neighbours paint no measurable text to compare against
        x0, y0, x1, y1 = (int(round(v)) for v in mb)
        px = rgb[y0:y1, x0:x1].reshape(-1, 3)
        bg = np.median(px, 0)
        fill = lambda b: np.median(rgb[int(round(b[1])):int(round(b[3])), int(round(b[0])):int(round(b[2]))].reshape(-1, 3), 0)  # noqa: E731
        if (np.ptp(bg) < 20 and 110 <= bg.mean() <= 200 and np.max(np.percentile(px, 99, 0) - bg) >= 40
                and 2 * sum(np.abs(fill(b) - bg).max() < 20 for b in near) < len(near)):
            # the greyed primary-button look: light text on a mid-grey, colourless fill that most of its enabled
            # neighbours do not share (a toolbar of grey secondary buttons is that app's live look, not a greyed one)
            return None
        # its own enabled rendering: disabled styling that fades its ink or changes its fill (a grey or washed-out
        # button whose white text still contrasts) greys it, whatever its neighbours look like
        page.evaluate("([i, on]) => window.__bc.disabledAttrs(i, on)", [me["i"], False])
        try:
            page.wait_for_timeout(250)  # let a CSS transition on the disabled styling finish
            live = shot()
        finally:
            page.evaluate("([i, on]) => window.__bc.disabledAttrs(i, on)", [me["i"], True])
        fill = float(np.max(np.abs(np.median(live[y0:y1, x0:x1].reshape(-1, 3), 0) - np.median(rgb[y0:y1, x0:x1].reshape(-1, 3), 0))))
        if mine < 0.8 * self.ink(live, mb) or fill > 24:
            return None
        return (f"{PAINTED_LIVE} (contrast {mine:.0f} vs {ref:.0f}): an agent sees a live control that does nothing; "
                "paint it greyed the way the recording does, or enable it")

    def check(self, route: str, state: str, key: tuple, opener: tuple | None = None, tab: tuple | None = None) -> dict:
        """One control in one state on a fresh page. In the clean state a click that navigated is followed by
        browser Back, and row["back"] holds the back-state row (Back must restore the route's URL and text)."""
        page = self.open(route, opener, tab)
        row = {"route": route, "state": state, "control": key[1], "role": key[0], "box": "", "label": "",
               "detail": "", "opens": None}
        ov = opener is not None or self.base_overlay
        try:
            c = self.find(page, key, ov, wait_s=5)
            if not c:
                row.update(label="ERROR", detail="control not found after setup")
                return self.shot(row, page)
            z = page.evaluate("z => window.__bc.scale(z)", self.zoom)  # rect units -> screen px
            row["box"] = f"{c['x'] * z:.0f},{c['y'] * z:.0f},{c['w'] * z:.0f}x{c['h'] * z:.0f}"
            row["aria"] = c["aria"]  # role_name_warn reads it
            row["al"], row["own"] = c.get("al", ""), c.get("own", "")  # name_split reads them
            if c["disabled"]:
                why = self.evidence(route, key[1], opener, tab)
                if why and "could not check the cited frame" not in why:
                    # RED, not WARN: as a WARN, builds disabled controls the original has enabled
                    return self.shot({**row, "label": "UNCITED", "detail": why}, page)
                why = why or self.paint_check(page, key, ov)
                return self.shot({**row, "label": "WARN", "detail": why}, page) if why else {**row, "label": "DISABLED"}
            if c["hit"] * z < self.min_px:
                row.update(label="SMALL", detail=f"{c['w'] * z:.0f}x{c['h'] * z:.0f} screen px < {self.min_px:g}")
                return self.shot(row, page)
            if (c["role"] == "link" and self_link(page, c["href"])) or (
                    c["role"] in ("radio", "option", "tab", "menuitemradio") and (c["checked"] or c["selected"])):
                return {**row, "label": "SELF", "detail": "link to current page" if c["role"] == "link" else "already selected"}
            if c["tag"] == "select":  # measured: headless screenshots never show a native <select>'s option list
                return self.shot({**row, "label": "WARN", "detail": "native <select>: options invisible in screenshots; "
                                  "use a DOM listbox unless the original app also uses a native select"}, page)
            h0 = page.screenshot(caret="hide")
            before, st0, n_err = sig(page), self.state_hash(), len(page.errors)
            push0 = page.evaluate("window.__bcSamePush || 0")
            page.evaluate("window.__bc.mark()")
            pr = self.probe(page, c)
            if pr["covered"]:
                cv = pr["cover"] or {}
                row.update(label="COVERED", detail=f"centre hits <{cv.get('tag')} id={cv.get('id')!r} class={cv.get('cls')!r}>")
                return self.shot(row, page)
            page.mouse.click(pr["sx"], pr["sy"])
            if c["role"] in ("textbox", "combobox") and page.evaluate("i => window.__bc.focusedIs(i)", c["i"]):
                return self.field_check(page, c, {**row, "label": "ANSWERED", "detail": "focus"})
            after = settle(page, before, self.wait_s)
            h1, st1 = page.screenshot(caret="hide"), self.state_hash()
            new_text = after["text"].replace(before["text"], "") if before["text"] in after["text"] else after["text"]
            errs = page.errors[n_err:]
            dom_changed = any(after[k] != before[k] for k in ("url", "text", "html", "vals")) or st1 != st0
            nav = after["url"] != before["url"]
            if not nav:
                row["opens"] = page.evaluate("window.__bc.findOverlay()")
            elif state == "clean":
                page.go_back()
                settle(page, None, self.wait_s)
                self.quiet(page)  # as before the click: a load toast's timer is waited out
                ret = sig(page)
                # a control that changed contract state (Next Patient, Delete) can't come back to the old text: route only
                ok = _path(ret["url"]) == _path(before["url"]) and (ret["text"] == before["text"] or st1 != st0)
                diff = next(((a, b) for a, b in itertools.zip_longest(before["text"].splitlines(), ret["text"].splitlines(),
                                                                     fillvalue="") if a != b), None)
                where = f"at {_path(ret['url'])}" if _path(ret["url"]) != _path(before["url"]) else \
                    f"first difference: {diff[0][:60]!r} -> {diff[1][:60]!r}" if diff else "same text"
                row["back"] = self.shot({**row, "state": "back", "label": "ANSWERED" if ok else "SILENT", "detail":
                                         "" if ok else f"Back did not return to {route} ({where})"}, page)
            if errs:
                row.update(label="ERROR", detail="; ".join(errs)[:200])
            elif (m := STUB_RE.search(new_text)) and not STUB_RE.search(before["text"]):
                line = next((ln for ln in new_text.splitlines() if m.group(0) in ln), m.group(0)).strip()
                fr = self.recorded(line)  # the original app's own message, seen in a recording frame: faithful
                row.update(label="ANSWERED", detail=f"recorded message {line[:60]!r} (frame {fr})") if fr else \
                    row.update(label="STUB", detail=m.group(0))
            elif h1 != h0 and dom_changed:
                row.update(label="ANSWERED", detail="url" if nav else "")
                if not nav and (c["role"] == "tab" or row["opens"]):
                    why = self.empty_check(page, c, h0, h1, bool(row["opens"]))
                    why = why and self.evidence(route, key[1], opener, tab, self.empty, why)
                    if why and "could not check the cited frame" not in why:
                        row.update(label="EMPTY", detail=why)
            elif c["marked"] or pr.get("marked"):  # a row or tab marked selected by its class alone: a no-op is right, and so is a change
                # nobody can see (a code link in the selected row swaps "cb-row-on cb-land" for "cb-row-on")
                row.update(label="SELF", detail="already selected")
            elif not dom_changed and not nav and page.evaluate("window.__bcSamePush || 0") > push0:
                row.update(label="SELF", detail="opens the screen already shown")
            elif not dom_changed and IDEMPOTENT_RE.search(re.sub(r"^\W+|\W+$", "", key[1])):
                row.update(label="WARN", detail="no change: fine only if there was nothing to refresh, select, restore "
                           "or find; check it acts when there is")
            else:
                row.update(label="SILENT", detail="DOM changed but nothing visible" if dom_changed else "no change")
            return self.shot(row, page)
        finally:
            page.close()

    def field_check(self, page, c: dict, row: dict) -> dict:
        """After the centre click focused a text field: blur, click <= 4 points of its visible box outside the input
        (bc.fieldPoints), and require the input focused after each. A dead point turns the row DEAD."""
        f = page.evaluate("([i, z]) => window.__bc.fieldPoints(i, z)", [c["i"], self.zoom])
        if not f or not f["pts"]:
            return row
        dead = []
        for p in f["pts"]:
            page.evaluate("window.__bc.blur()")
            page.mouse.click(p["sx"], p["sy"])
            t0 = time.monotonic()
            while not page.evaluate("i => window.__bc.focusedIs(i)", c["i"]):
                if time.monotonic() - t0 > FOCUS_S:
                    h = p["hit"]
                    dead.append(f"{p['where']} ({p['sx']:.0f},{p['sy']:.0f}) on <{h['tag']} id={h['id']!r} class={h['cls']!r}>")
                    break
                time.sleep(POLL_S)
        if not dead:
            return {**row, "detail": f"focus; {f['sel']} box: {len(f['pts'])} point(s) focus"}
        return self.shot({**row, "label": "DEAD", "detail": f"{f['sel']} not focused by a click in its box at " + "; ".join(dead)}, page)

    def overlay_check(self, route: str, state: str, opener: tuple) -> dict:
        """typed_cancel: type into every textbox, click Cancel/Close, the dialog must close. esc: Esc should close it."""
        row = {"route": route, "state": state, "control": opener[1], "role": opener[0], "box": "",
               "label": "ANSWERED", "detail": "closed"}
        page = self.open(route, opener)
        try:
            if state == "esc":
                before = sig(page)
                page.keyboard.press("Escape")
            else:
                for t in [i for i in self.enumerate(page, True) if i["role"] == "textbox"]:
                    self.click(page, t)
                    page.keyboard.type("sweep")
                closer = next((i for i in self.enumerate(page, True) if re.search(r"cancel|close", i["name"], re.I)), None)
                if not closer:
                    return {**row, "label": "SKIP", "detail": "no Cancel/Close control"}
                row["control"] = f"{opener[1]} > {closer['name']}"
                before = sig(page)
                self.click(page, closer)
            settle(page, before, self.wait_s)
            if page.evaluate("window.__bc.overlayOpen()"):
                row.update(label="WARN", detail="Esc left the overlay open") if state == "esc" else \
                    row.update(label="SILENT", detail="dialog stayed open after typing + Cancel/Close")
            return self.shot(row, page)
        finally:
            page.close()

    def wanted(self, name: str, opener: bool = False) -> bool:
        """--control filter: the row's printed control name (an opener also matches "Opener > ...")."""
        return self.only is None or self.only == name or (opener and self.only.startswith(name + " > "))

    def start_keys(self, route: str) -> list[tuple]:
        """The route's controls on load; when a modal open on load blocks the page, its controls only (base_overlay)."""
        self.base_overlay = False
        page = self.open(route)
        page.evaluate(JS)
        self.base_overlay = page.evaluate("z => { window.__bc.carryModal(z); return window.__bc.blocks(z); }", self.zoom)
        cs = self.enumerate(page, self.base_overlay) or []
        self.covered.update((_shape(page.url, self.ids), c["role"], c["name"], c["disabled"]) for c in cs)
        keys = [(c["role"], c["name"], c["nth"]) for c in cs]
        # visible text joins the duplicate key, so seeds with different data are both swept
        self.start_text = hashlib.sha1(page.evaluate("document.body.innerText").encode()).hexdigest()
        page.close()
        return keys

    def route(self, route: str, keys: list[tuple] | None = None) -> list[dict]:
        keys = [k for k in (self.start_keys(route) if keys is None else keys) if self.wanted(k[1], True)]
        clean = [self.check(route, "clean", k) for k in keys]
        rows = list(clean) + [w for r in clean for w in name_rows(r)]
        for r, k in zip(clean, keys):
            if not r.get("opens") or self.only == k[1]:
                continue
            opener, kind = k, r["opens"]["kind"]
            try:
                page = self.open(route, opener)
                ics = self.enumerate(page, True) or []
                self.covered.update((_shape(page.url, self.ids), c["role"], c["name"], c["disabled"]) for c in ics)
                inner = [(c["role"], c["name"], c["nth"]) for c in ics]
                page.close()
                tabs = []
                for ik in [ik for ik in inner if self.wanted(f"{opener[1]} > {ik[1]}", ik[0] == "tab")]:
                    ir = self.check(route, kind, ik, opener)
                    rows += [{**r, "control": f"{opener[1]} > {r['control']}"} for r in (ir, *name_rows(ir))]
                    if ir["label"] == "ANSWERED" and (ik[0] == "tab" or ir.get("opens")):
                        tabs.append((ik, f"{kind} tab" if ik[0] == "tab" else f"{ir['opens']['kind']} in {kind}"))
                # a tab inside the overlay shows a panel of its own, and an item may open an overlay of its own:
                # sweep the controls they add (a dialog's second tab can hide controls of its own;
                # a menu item can open a dialog whose buttons no other state reaches)
                for tk, nstate in tabs:
                    try:
                        page = self.open(route, opener, tk)
                    except RuntimeError as e:
                        rows.append({"route": route, "state": nstate, "control": f"{opener[1]} > {tk[1]}", "role": tk[0],
                                     "box": "", "label": "ERROR", "detail": str(e)})
                        continue
                    acs = self.enumerate(page, True) or []
                    self.covered.update((_shape(page.url, self.ids), c["role"], c["name"], c["disabled"]) for c in acs)
                    added = [(c["role"], c["name"], c["nth"]) for c in acs]
                    page.close()
                    for nk in [k for k in added if k not in inner and k[0] != "tab" and self.wanted(f"{opener[1]} > {tk[1]} > {k[1]}")]:
                        nr = self.check(route, nstate, nk, opener, tk)
                        rows += [{**r, "control": f"{opener[1]} > {tk[1]} > {r['control']}"}
                                 for r in (nr, *name_rows(nr))]
            except RuntimeError as e:
                rows.append({"route": route, "state": kind, "control": opener[1], "role": opener[0], "box": "",
                             "label": "ERROR", "detail": str(e)})
            if kind == "dialog":
                tc = self.overlay_check(route, "typed_cancel", opener)
                rows += [tc] if self.wanted(tc["control"]) else []
            if self.only is None:
                rows.append(self.overlay_check(route, "esc", opener))
        return rows + [r["back"] for r in clean if r.get("back")]


def write_csv(p: Path, rows: list[dict]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["route", "state", "control", "role", "box", "label", "detail"],
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--route", action="append", help="route to sweep (repeatable; default config.routes)")
    ap.add_argument("--base-url", help="override config.base_url")
    ap.add_argument("--seed", type=int, action="append", help="seed to sweep at (repeatable; default first task seed)")
    ap.add_argument("--task-start", action="append", metavar="TASK_ID",
                    help="reset to this task (seed, id, clock) and sweep its start page only (repeatable)")
    ap.add_argument("--control", help="sweep only this control (as printed, e.g. 'Save > Cancel')")
    ap.add_argument("--no-waypoints", action="store_true",
                    help="skip the states inside tasks (golden-path waypoints that show a control no start state shows)")
    args = ap.parse_args()
    try:
        root = find_root()
        cfg = load_config(root)
        base = args.base_url or cfg["base_url"]
        seed = next((t["seed"] for t in load_tasks(root) if isinstance(t.get("seed"), int)), 7)
        # start states: (route, seed, task_id, clock, tag); the default is every route at the first task's seed
        starts = [(t.get("start", "/"), int(t.get("seed", seed)), t["id"], task_clock(cfg, t), f" [task {t['id']}]")
                  for t in (load_tasks(root, args.task_start) if args.task_start else [])]
        seeds = args.seed or [seed]
        if args.route or not args.task_start:
            starts += [(r, sd, None, cfg["clock"], "" if sd == seed and not args.seed else f" [seed {sd}]")
                       for sd in seeds for r in args.route or cfg["routes"]]
        # mid-task states: every task (a full sweep) or the --task-start tasks; a --route subset has none
        wp_tasks = [] if (args.route or args.no_waypoints) else \
            [t for t in load_tasks(root, args.task_start) if t.get("golden")]
        disabled = load_disabled(root)
        empty = load_disabled(root, "empty.json")
        health = Env(base).health()
    except BenchError as e:
        die(str(e))
    log = Log(root, "sweep")
    log(build_note(root, health))
    # validation_report counts only a full sweep (every config route, every control) as the sweep of a build
    log("scope: full (every config route)" if not (args.route or args.control or args.task_start) else
        f"scope: subset (route {args.route or '-'}, control {args.control or '-'}, task starts {args.task_start or '-'})")
    if args.route and not args.no_waypoints:
        log("WARN --route sweeps start states only, no states inside tasks (golden-path waypoints): run without "
            "--route, or with --task-start, to sweep those")
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = root / "clone" / "evidence" / f"sweep-{stamp}"
    sw, rows, t0 = Sweep(cfg, base, seed, out), [], time.monotonic()
    sw.only, sw.disabled, sw.root, seen, dups = args.control, disabled, root, {}, []
    sw.empty = empty
    n_wp = 0

    def emit(route: str, rr: list[dict]) -> None:
        for r in rr:
            r["route"] += sw.tag
        write_csv(out / f"{_slug(route + sw.tag)}.csv", rr)
        log(f"\n== {route}{sw.tag}  ({len(rr)} checks)")
        log(f"{'state':13} {'label':9} control  (detail)")
        for r in rr:
            log(f"{r['state']:13} {r['label']:9} {r['control']}" + (f"  ({r['detail']})" if r["detail"] else ""))
        rows.extend(rr)

    def err_row(route: str, what: str, e: Exception) -> list[dict]:
        tb = [f for f in traceback.extract_tb(e.__traceback__) if f.filename == __file__]
        at = f" (at sweep_controls.py:{tb[-1].lineno} {tb[-1].name})" if tb else ""
        return [{"route": route, "state": "sweep", "control": what, "role": "", "box": "",
                 "label": "ERROR", "detail": f"{type(e).__name__}: {str(e)[:300]}{at}"}]

    try:
        for n, (route, sw.seed, sw.task_id, sw.clock, sw.tag) in enumerate(starts):
            if n:
                sw.fresh_browser()
            # one broken start state (opener gone, page crash) is a RED row, not a dead sweep with no RESULT line;
            # the next start gets a fresh browser anyway
            try:
                keys = sw.start_keys(route)
                key = (route, sw.start_text, tuple(sorted({"|".join(map(str, k)) for k in keys})))  # route+text+controls
                if key in seen:
                    dups.append(f"{route}{sw.tag} = {route}{seen[key]}")
                    continue
                seen[key] = sw.tag
                if sw.base_overlay:  # a modal open on load: sweep its controls in place, as a waypoint's
                    rr = [sw.check(route, "clean", k) for k in keys if sw.wanted(k[1], True)]
                    rr += [w for r in list(rr) for w in name_rows(r)]
                else:
                    rr = sw.route(route, keys)
            except Exception as e:
                seen.setdefault((route, sw.tag, "error"), sw.tag)
                rr = err_row(route, "(start state)", e)
            emit(route, rr)
        # states inside tasks: a golden step that shows a control no swept state showed (a new record's greyed tools)
        # is swept from a reset + the golden steps up to it; its controls only, overlays included
        for t in wp_tasks:
            route = t.get("start", "/")
            sw.seed, sw.task_id, sw.clock = int(t.get("seed", seed)), t["id"], task_clock(cfg, t)
            i = 0
            while True:
                sw.prefix, sw.base_overlay, sw.tag = [], False, f" [task {t['id']}]"
                sw.fresh_browser()
                try:
                    wp = sw.waypoint(t, i)
                except Exception as e:
                    emit(route, err_row(route, f"(golden waypoint after step {i})", e))
                    break
                if wp is None:
                    break
                i, keys, ov = wp
                keys = [k for k in keys if sw.wanted(k[1], True)]
                if not keys:
                    continue
                sw.tag, sw.prefix, sw.base_overlay = f" [task {t['id']} step {i}]", t["golden"][:i], ov
                sw.fresh_browser()
                try:
                    if ov:  # the step left an overlay open: sweep its new controls in place
                        rr = [sw.check(route, "clean", k) for k in keys]
                        rr += [w for r in list(rr) for w in name_rows(r)]
                    else:
                        rr = sw.route(route, keys)
                except Exception as e:
                    rr = err_row(route, "(waypoint)", e)
                emit(route, rr)
                n_wp += 1
            sw.prefix, sw.base_overlay = [], False
    except BenchError as e:
        die(str(e))
    finally:
        sw.close()
    if len(starts) > len(seen) or args.task_start or args.seed:
        log(f"\nstart states: {len(seen)} swept, {len(dups)} skipped as duplicates (same route, visible text and controls)"
            + (f": {'; '.join(dups)}" if dups else ""))
    if wp_tasks:
        log(f"waypoints: {n_wp} states inside {len(wp_tasks)} tasks' golden paths showed controls no start state showed")
    if args.control and not rows:
        die(f"no control {args.control!r} in the swept states")
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["label"]] = counts.get(r["label"], 0) + 1
    bad_ev = "disabled, but its evidence does not hold"
    n_dis = sum(r["label"] == "DISABLED" or r["detail"].startswith((NO_EVIDENCE, bad_ev, PAINTED_LIVE)) for r in rows)
    log(f"\ndisabled without evidence: {sum(r['detail'].startswith(NO_EVIDENCE) for r in rows)} of {n_dis} disabled "
        f"(clone/disabled.json{'' if sw.disabled else ' absent or empty'}); cited frame does not hold: "
        f"{sum(r['detail'].startswith(bad_ev) for r in rows)}; painted like an enabled control: "
        f"{sum(r['detail'].startswith(PAINTED_LIVE) for r in rows)}")
    log(f"clickable without role/name: {sum(r['detail'].startswith(NO_ROLE) for r in rows)}; named twice: "
        f"{sum(r['label'] == 'NAMED' for r in rows)}")
    log("\ntotals: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())) + f"  rows: {out.relative_to(root)}")
    red = [f"{r['route']} [{r['state']}] {r['control']!r} {r['label']} {r['detail']}".strip()
           for r in rows if r["label"] in RED_LABELS]
    warn = counts.get("WARN", 0)
    return log.finish(red, f"{len(rows)} checks in {time.monotonic() - t0:.0f}s, every control answered "
                      f"(or DISABLED/SELF){f'; {warn} WARN' if warn else ''}")


if __name__ == "__main__":
    sys.exit(main())
