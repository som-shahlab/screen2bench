from __future__ import annotations
import hashlib
import re
SEARCH_NAME = re.compile('search|find|filter|look ?up', re.I)
_LOG_LAST = {'log', 'logs', 'audit', 'trail', 'toast', 'toasts', 'clock', 'seen', 'opened', 'at', 'timestamp'}
_LOG_FIRST = {'ui', 'now', 'focus', 'focused', 'session', 'toast', 'toasts', 'last', 'audit', 'clock'}
_LOG_HISTORY = {'history', 'nav', 'navigation', 'view', 'page', 'browse', 'search', 'access', 'route', 'visit'}

def _loglike(key) -> bool:
    p = [w.lower() for w in re.findall('[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\\d+', str(key))]
    return bool(p) and (p[-1] in _LOG_LAST or p[0] in _LOG_FIRST or (p[-1] == 'history' and p[0] in _LOG_HISTORY) or (p in (['events'], ['activity'])) or (p[-1] in ('count', 'counts', 'views') and p[0] in ('visit', 'view', 'page', 'open')))
_FINDABLE = "(el, worked) => {\n  const isScroll = n => { const s = getComputedStyle(n);\n    return /(auto|scroll)/.test(s.overflowY) && n.scrollHeight > n.clientHeight + 2; };\n  let c = el.parentElement;\n  while (c && c !== document.body && c !== document.documentElement && !isScroll(c)) c = c.parentElement;\n  const nested = !!(c && c !== document.body && c !== document.documentElement);\n  const C = nested ? c : (document.scrollingElement || document.documentElement);\n  const rowEl = el.closest('tr,li,[role=row],[role=option],[role=listitem]');\n  const sib = rowEl && rowEl.parentElement ? [...rowEl.parentElement.children].filter(x => x.tagName === rowEl.tagName) : [];\n  const rowLike = sib.length >= 10;\n  const ch = nested ? C.clientHeight : innerHeight, max = Math.max(0, C.scrollHeight - C.clientHeight);\n  const orig = C.scrollTop, winX = scrollX, winY = scrollY;\n  // where an agent's scroll lands: where it is now, the top, the bottom, and (not a row of a list) page-sized steps.\n  // A control on the page itself (no scrolling panel, not a list row) counts only where the page now sits: agents and\n  // automated reach checks do not scroll a page to look for an action they cannot see\n  // A field, and any control on a page where the golden path has already filled or picked a field, is exempt: agents\n  // scroll a form they are working in. Judged by the target and the path, never by a wrapper tag (SPA forms\n  // rarely use <form>, and wrapping a page in <form> or role=dialog exempted its below-fold primary action)\n  const inForm = worked || el.matches('input,textarea,select,[role=combobox],[role=textbox],[role=searchbox],[role=spinbutton]');\n  const pageCtl = !nested && !rowLike && !inForm;\n  const offs = pageCtl ? [orig] : [orig, 0, max];\n  if (!rowLike && !pageCtl) for (let o = 0.8 * ch; o < max; o += 0.8 * ch) offs.push(Math.round(o));\n  // a nested panel as the page now sits, and with the page scrolled to the panel's top or its bottom\n  const wins = [winY];\n  if (nested) { const pr = C.getBoundingClientRect(); wins.push(winY + pr.top, winY + pr.bottom - innerHeight); }\n  const vis = () => {\n    const r = el.getBoundingClientRect();\n    if (!r.width || !r.height) return false;\n    const cr = nested ? C.getBoundingClientRect() : {top: 0, bottom: innerHeight};\n    const top = Math.max(cr.top, 0), bot = Math.min(cr.bottom, innerHeight);\n    // visible = at least half of its height and width on screen (a sliver at the fold is not a control an agent sees)\n    const vh = Math.min(r.bottom, bot) - Math.max(r.top, top), vw = Math.min(r.right, innerWidth) - Math.max(r.left, 0);\n    if (vh < r.height / 2 || vw < r.width / 2) return false;\n    // hit-test the centre of the part that is on screen (the element's own centre may sit on the fold line)\n    const cx = (Math.max(r.left, 0) + Math.min(r.right, innerWidth)) / 2, cy = (Math.max(r.top, top) + Math.min(r.bottom, bot)) / 2;\n    const h = document.elementFromPoint(cx, cy);\n    return !!h && (h === el || el.contains(h) || h.contains(el) || h.control === el);\n  };\n  let ok = false;\n  scan: for (const w of wins) {\n    window.scrollTo({left: winX, top: Math.max(0, w), behavior: 'instant'});\n    for (const o of offs) { C.scrollTo({top: o, behavior: 'instant'}); if (vis()) { ok = true; break scan; } }\n  }\n  C.scrollTo({top: orig, behavior: 'instant'});\n  window.scrollTo({left: winX, top: winY, behavior: 'instant'});\n  // a word only the target's row (or the target) holds, for a search probe\n  let token = null;\n  if (!ok) {\n    const own = (rowEl || el).innerText || '';\n    const rows = sib.length ? sib : [];\n    const words = [...new Set((own.match(/[A-Za-z0-9][A-Za-z0-9-]{3,}/g) || []))];\n    let best = null, bestN = 1e9;\n    for (const w of words) {\n      const n = rows.filter(r => (r.innerText || '').includes(w)).length;\n      if (n < bestN || (n === bestN && w.length > (best || '').length)) { best = w; bestN = n; }\n    }\n    token = best;\n  }\n  return {ok, nested, rowLike, pageCtl, inForm, max: Math.round(max), row: rowEl ? sib.indexOf(rowEl) + 1 : 0, rows: sib.length, token};\n}"
_SEARCH = "(rx) => {\n  const re = new RegExp(rx, 'i');\n  const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0 && !n.disabled; };\n  return [...document.querySelectorAll('input:not([type]),input[type=search],input[type=text]')].filter(vis)\n    .filter(n => re.test([n.getAttribute('aria-label'), n.placeholder, n.name, n.id, n.type === 'search' ? 'search' : '',\n                          n.labels && n.labels[0] ? n.labels[0].innerText : ''].join(' ')))\n    .map((n, i) => { n.setAttribute('data-av-search', String(i)); return i; });\n}"
_SHOWN = "(tok) => [...document.querySelectorAll('tr,li,[role=row],[role=option],[role=listitem],a,button')].some(n => {\n  if (!(n.innerText || '').includes(tok)) return false;\n  const r = n.getBoundingClientRect();\n  return r.width > 0 && r.height > 0 && r.top >= 0 && r.bottom <= innerHeight;\n})"
_REQUIRED = '(el) => {\n  // a checkbox, radio, switch, option or tab click picks a value (a draft may autosave): it submits nothing\n  const ctl = el.control || el, role = (ctl.getAttribute(\'role\') || \'\').toLowerCase();\n  if ([\'checkbox\', \'radio\', \'switch\', \'option\', \'tab\', \'menuitemcheckbox\', \'menuitemradio\'].includes(role)\n      || [\'checkbox\', \'radio\'].includes(ctl.type) || ctl.tagName === \'OPTION\') return [];\n  // the click\'s own group: its form or dialog, else its fieldset or section; a field inside another form or dialog\n  // within that group belongs to that one (a note editor beside a request form)\n  const FORM = \'form,[role=dialog],dialog,[aria-modal=true]\';\n  const own = el.closest(FORM), scope = own || el.closest(\'fieldset,section\');\n  if (!scope) return [];\n  const out = [];\n  for (const f of scope.querySelectorAll(\'input,select,textarea\')) {\n    if (f.closest(FORM) !== own) continue;\n    if ([\'hidden\', \'checkbox\', \'radio\', \'button\', \'submit\', \'reset\', \'file\'].includes(f.type) || f.disabled || f.readOnly) continue;\n    const r = f.getBoundingClientRect();\n    if (!r.width || !r.height) continue;\n    let lab = (f.labels && f.labels[0] && f.labels[0].innerText) || f.getAttribute(\'aria-label\') || \'\';\n    if (!lab) { const p = f.closest(\'label,td,th,p,li,div\'); const t = p ? (p.innerText || \'\').trim() : \'\';\n                if (t.length <= 40) lab = t; }\n    lab = lab.trim();\n    // what an agent sees: a leading or trailing mark in the label\'s text, or one its ::before/::after paints ("Date\n    // required" is a name, not a mark); the bare required attribute shows nothing until the form\'s own submit is\n    // pressed (a type=button beside the form never shows it)\n    const lb = f.labels && f.labels[0];\n    const painted = lb && [\'::before\', \'::after\'].some((ps) => /^["\']?\\s*(\\*|\\(required\\))\\s*["\']?$/i.test(getComputedStyle(lb, ps).content || \'\'));\n    const submits = el.form === f.form && f.form && (el.type === \'submit\' || el.type === \'image\');\n    const req = /^\\*|\\*\\s*:?$|^\\(required\\)|\\(required\\)\\s*:?$/i.test(lab) || painted || (f.required && submits);\n    const val = f.tagName === \'SELECT\' ? (f.selectedOptions[0] ? f.selectedOptions[0].value : \'\') : f.value;\n    if (req && !String(val || \'\').trim()) out.push(lab.replace(/\\s+/g, \' \').slice(0, 40) || f.name || f.id || f.tagName.toLowerCase());\n  }\n  return out.slice(0, 5);\n}'
_HOVERED = "() => {\n  const SHOWS = /(^|;)\\s*(display|visibility|opacity|max-height|pointer-events)\\s*:/;\n  const held = (rules) => { for (const r of rules) { try {\n      if (r.cssRules && r.cssRules.length && held(r.cssRules)) return true;\n      if (!r.selectorText || !r.selectorText.includes(':hover') || !SHOWS.test(r.style.cssText)) continue;\n      for (const sel of r.selectorText.split(',')) {\n        const parts = sel.trim().split(/\\s*[\\s>+~]\\s*/);\n        if (parts.slice(0, -1).some(p => p.includes(':hover')) && document.querySelector(sel)) return true;\n      } } catch (e) {} }\n    return false; };\n  for (const s of document.styleSheets) { try { if (held(s.cssRules)) return 'held'; } catch (e) {} }\n  const h = [...document.querySelectorAll(':hover')].pop();\n  if (!h || h === document.documentElement || h === document.body) return null;\n  const r = h.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }"
_SCREEN = "() => {\n  if (!document.body) return [[], '', ''];\n  const lines = document.body.innerText.split('\\n').map(x => x.trim()).filter(Boolean);\n  const els = [], lean = [];\n  for (const n of document.body.getElementsByTagName('*')) {\n    const r = n.getBoundingClientRect();\n    if (!r.width || !r.height || (n.checkVisibility && !n.checkVisibility({opacityProperty: true, visibilityProperty: true}))) continue;\n    els.push(n.tagName + [...n.attributes].map(a => ' ' + a.name + '=' + a.value).join('')\n             + (typeof n.value === 'string' ? ' value=' + n.value : '') + (n.checked ? ' checked' : ''));\n    // lean: no disabled flags, no field values. A Send that only enables the next button or empties its note box\n    // shows the agent no result; a picked phone number filling a field is a result\n    const field = /^(INPUT|TEXTAREA|SELECT)$/.test(n.tagName);\n    lean.push(n.tagName + [...n.attributes].filter(a => !/^(aria-)?disabled$/.test(a.name) && !(field && a.name === 'value'))\n              .map(a => ' ' + a.name + '=' + a.value).join('') + (n.checked ? ' checked' : ''));\n  }\n  return [lines, els.join('\\n'), lean.join('\\n')];\n}"
_ENTRY = "el => {\n  const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };\n  let best = [];\n  for (const p of document.querySelectorAll('tbody, table, ul, ol, [role=rowgroup], [role=grid], [role=table], [role=list]')) {\n    const rows = [...p.children].filter(c => /^(TR|LI)$/.test(c.tagName) || c.getAttribute('role') === 'row'\n                                              || c.getAttribute('role') === 'listitem').filter(vis);\n    if (rows.length > best.length) best = rows;\n  }\n  if (best.length < 3) return {list: false};\n  const inRow = best.some(r => r.contains(el));\n  const live = r => getComputedStyle(r).cursor === 'pointer' || r.onclick || /^(link|button)$/.test(r.getAttribute('role') || '')\n                    || r.querySelector('a[href], button, [role=button], [role=link], [onclick]');\n  return {list: true, inRow, rowOpens: best.slice(0, 3).some(live)};\n}"
_LINKISH = "() => {\n  const vis = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.top < innerHeight; };\n  let best = [];\n  for (const p of document.querySelectorAll('tbody, table, ul, ol, [role=rowgroup], [role=grid], [role=table], [role=list]')) {\n    const rows = [...p.children].filter(c => /^(TR|LI)$/.test(c.tagName) || c.getAttribute('role') === 'row'\n                                              || c.getAttribute('role') === 'listitem').filter(vis);\n    if (rows.length > best.length) best = rows;\n  }\n  if (best.length < 3) return [];\n  const out = [];\n  best.slice(0, 3).forEach((row, ri) => {\n    for (const el of row.querySelectorAll('*')) {\n      if (!vis(el) || ![...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;\n      if (el.closest('a[href], button, input, select, textarea, label, [role=button], [role=link], [role=checkbox], [onclick]')) continue;\n      const cs = getComputedStyle(el), up = getComputedStyle(el.parentElement);\n      const own = cs.cursor === 'pointer' && up.cursor !== 'pointer';\n      if (own || /underline/.test(cs.textDecorationLine) || /(^|[-_ ])(link|lnk)([-_ ]|$)/i.test(el.className || '')) {\n        el.setAttribute('data-av-link', String(ri));\n        out.push(ri);\n        break;\n      }\n    }\n  });\n  return out;\n}"
_INVIEW = "() => {\n  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), out = [];\n  for (let n = w.nextNode(); n; n = w.nextNode()) {\n    const t = n.textContent.trim();\n    if (!t) continue;\n    const r = document.createRange(); r.selectNodeContents(n);\n    const b = r.getBoundingClientRect();\n    if (b.width > 0 && b.height > 0 && b.bottom > 0 && b.top < innerHeight) out.push(t);\n  }\n  return location.href + '\\n' + out.join('\\n');\n}"

def _probe_links(page) -> list[int]:
    from walk_golden import settle, track_requests
    browser = page.context.browser
    if browser is None or not page.evaluate(_LINKISH):
        return []
    ctx = browser.new_context(viewport=page.viewport_size, device_scale_factor=1, storage_state=page.context.storage_state())
    ctx.route('**/*', lambda r: r.continue_() if r.request.method in ('GET', 'HEAD', 'OPTIONS') else r.abort())
    dead = []
    try:
        for ri in range(3):
            probe = ctx.new_page()
            track_requests(probe)
            if page.url.startswith('http'):
                probe.goto(page.url)
            else:
                probe.set_content(page.content())
            settle(probe)
            if ri in probe.evaluate(_LINKISH):
                cell = probe.locator(f"[data-av-link='{ri}']").first
                before = probe.evaluate(_INVIEW)
                cell.click(timeout=3000)
                settle(probe)
                if len(probe.context.pages) == 1 and probe.evaluate(_INVIEW) == before:
                    dead.append(ri)
            probe.close()
    except Exception:
        return []
    finally:
        ctx.close()
    return dead
_LINKS_SEEN: set = set()

def _target(page, step: dict, cfg: dict):
    from walk_golden import resolve
    if not any((k in step for k in ('click', 'fill', 'select'))):
        return None
    try:
        return resolve(page, step)[0]
    except Exception:
        return None

def _changed(a, b, path=(), queries: str='') -> list[tuple]:
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in set(a) | set(b):
            if not _loglike(k) or re.search(f'(?<![A-Za-z0-9_]){re.escape(str(k))}(?![A-Za-z0-9_])', queries):
                out += _changed(a.get(k), b.get(k), path + (k,), queries)
        return out
    if isinstance(a, list) and isinstance(b, list) and (len(a) == len(b)):
        return [p for i, (x, y) in enumerate(zip(a, b)) for p in _changed(x, y, path + (i,), queries)]
    return [] if a == b else [path]

def _probe_search(page, token: str) -> tuple[bool, bool]:
    from walk_golden import settle, track_requests
    browser = page.context.browser
    if browser is None:
        return (False, True)
    ctx = browser.new_context(viewport=page.viewport_size, device_scale_factor=1, storage_state=page.context.storage_state())
    blocked: list[str] = []

    def gate(route) -> None:
        if route.request.method in ('GET', 'HEAD', 'OPTIONS'):
            route.continue_()
        else:
            blocked.append(route.request.method)
            route.abort()
    try:
        probe = ctx.new_page()
        probe.route('**/*', gate)
        track_requests(probe)
        if page.url.startswith('http'):
            probe.goto(page.url)
        else:
            probe.set_content(page.content())
        settle(probe)
        for idx in probe.evaluate(_SEARCH, SEARCH_NAME.pattern):
            box = probe.locator(f"[data-av-search='{idx}']").bounding_box()
            if not box:
                continue
            probe.mouse.click(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
            probe.keyboard.type(token)
            probe.keyboard.press('Enter')
            settle(probe)
            if probe.evaluate(_SHOWN, token):
                return (True, False)
    except Exception:
        pass
    finally:
        ctx.close()
    return (False, bool(blocked))
_ROWS_SEEN: dict = {}

def _row_entry(label: str, root=None) -> str:
    words = re.findall('\\w+', label.lower())
    if not words:
        return ''
    import json
    from bench_common import BenchError, find_root
    try:
        root = root or find_root()
    except BenchError:
        return ''
    if str(root) not in _ROWS_SEEN:
        frames = {}
        for f in sorted(root.joinpath('clone', 'frames').glob('*/ocr_words.json')):
            try:
                frames.update((json.loads(f.read_text()) or {}).get('frames') or {})
            except (ValueError, AttributeError):
                continue
        _ROWS_SEEN[str(root)] = frames
    if not _ROWS_SEEN[str(root)]:
        return ''
    seen = False
    for ws in _ROWS_SEEN[str(root)].values():
        toks = [(re.sub('\\W', '', str(w[0]).lower()), w[2]) for w in ws if isinstance(w, list) and len(w) >= 5]
        ys = {y for n, (t, y) in enumerate(toks) if [x[0] for x in toks[n:n + len(words)]] == words and all((abs(x[1] - y) <= 6 for x in toks[n:n + len(words)]))}
        if len({round(y / 12) for y in ys}) >= 3:
            return 'row'
        seen = seen or bool(ys)
    return '' if seen else 'absent'

class AgentView:

    def __init__(self, task: dict, cfg: dict):
        self.task, self.cfg = (task, cfg)
        self.golden = task.get('golden') or []
        self.queries = ' '.join((str(e.get('query') or '') for e in task.get('evals') or [] if e.get('type') == 'jmespath'))
        self.shots: dict[int, str] = {}
        self.texts: dict[int, tuple] = {}
        self.lean: dict[int, tuple] = {}
        self.urls: dict[int, str] = {}
        self.findable: list[str] = []
        self.warns: list[str] = []
        self.required: dict[int, list[str]] = {}
        self._fold_seen: set = set()
        self.links: list[str] = []
        self.entry: dict[int, dict] = {}
        self.geometry = float(cfg.get('zoom') or 1) == 1.0

    def observe(self, page, k: int) -> None:
        try:
            self.urls[k] = page.url
            self.shots[k] = hashlib.sha1(self._shot(page, k)).hexdigest()
            from walk_golden import route_shape
            lines, els, lean = page.evaluate(_SCREEN)
            self.texts[k] = (route_shape(page.url), tuple(lines), hashlib.sha1(els.encode()).hexdigest())
            self.lean[k] = (route_shape(page.url), tuple(lines), hashlib.sha1(lean.encode()).hexdigest())
        except Exception:
            pass
        if k >= len(self.golden):
            return
        step = self.golden[k]
        try:
            el = _target(page, step, self.cfg)
            if el is None:
                return
            if 'click' in step:
                self.required[k + 1] = el.evaluate(_REQUIRED)
                e = el.evaluate(_ENTRY)
                if e.get('list'):
                    self.entry[k + 1] = e
                    self._links(page, k + 1)
            if self.geometry and any((s in step for s in ('click', 'fill', 'select'))):
                f = el.evaluate(_FINDABLE, self._worked(page, k))
                if not f['ok']:
                    self._unfindable(page, k + 1, step, f)
        except Exception as e:
            from walk_golden import step_desc
            self.warns.append(f'{self.task["id"]}: step {k + 1} {step_desc(step)}: the agent-view probe could not run ({type(e).__name__}); its findability is unchecked')

    def _links(self, page, i: int) -> None:
        from walk_golden import route_shape
        key = route_shape(page.url) if page.url.startswith('http') else page.url + str(hash(page.content()))
        if key in _LINKS_SEEN:
            return
        _LINKS_SEEN.add(key)
        dead = _probe_links(page)
        if dead:
            self.links.append(f"{self.task['id']}: before step {i}, the list's rows {', '.join((str(r + 1) for r in dead))} each hold a cell that looks like a link (underline, pointer cursor or link class) and opens nothing: clicking it leaves the URL and the screen in view as they were. Make it open what the recording's row opens (an href, or a click handler that sets the route), or style it as plain text")

    def _worked(self, page, k: int) -> bool:
        for s in range(k - 1, -1, -1):
            if self.urls.get(s, page.url) != page.url:
                return False
            if any((a in self.golden[s] for a in ('fill', 'select'))):
                return True
        return False

    def _hover_open(self, page, k: int) -> bool:
        for s in range(k, 0, -1):
            if s <= len(self.golden) and 'hover' in self.golden[s - 1]:
                return True
            if self.urls.get(s - 1, page.url) != page.url:
                return False
        return False

    def _shot(self, page, k: int) -> bytes:
        back = 'held' if self._hover_open(page, k) else page.evaluate(_HOVERED)
        if back == 'held':
            return page.screenshot(caret='hide', animations='disabled')
        page.mouse.move(0, 0)
        try:
            return page.screenshot(caret='hide', animations='disabled')
        finally:
            if back:
                page.mouse.move(*back)

    def _unfindable(self, page, i: int, step: dict, f: dict) -> None:
        from walk_golden import step_desc
        where = (f'row {f["row"]} of {f["rows"]}' if f['rowLike'] else '') + (' in a scrolling panel' if f['nested'] else '')
        found, unsure = _probe_search(page, f['token']) if f.get('token') and (not f.get('pageCtl')) else (False, False)
        if f.get('pageCtl'):
            from walk_golden import route_shape
            key = (route_shape(page.url), step_desc(step))
            if key in self._fold_seen:
                return
            self._fold_seen.add(key)
            msg = f'{self.task["id"]}: step {i} {step_desc(step)}: the target is below the fold of the page and no golden step scrolls to it; an agent sees one 1280x720 screenshot and does not scroll a page to look for an action. Put the control where its recording shows it (often in the row itself; frame_spec.py measures the screen), or, if the recording scrolls there, add {{"scroll": dy}} before this step'
        else:
            msg = f"{self.task['id']}: step {i} {step_desc(step)}: the target ({where.strip() or 'on this page'}) is out of view wherever an agent's scroll lands (where it is now, the top, the bottom" + ('' if f['rowLike'] else ', page-sized steps') + ')'
        if found:
            self.warns.append(msg + "; the page's search finds it: make the golden path use that search, as an agent would")
        elif unsure:
            self.warns.append(msg + '; the search probe could not tell (its search sent a request the probe blocked to keep the env untouched): make the golden path use the search, or put the record in the first screenful of its list')
        else:
            self.findable.append(msg + ", and no search box on the page finds it: put the task's record in the first screenful of its list (as the recording's list shows it), or make the list's search or filter work")

    def problems(self, start_state: dict, snaps: list[dict]) -> list[str]:
        from walk_golden import step_desc
        red = list(self.findable) + self.links + self._entries()
        prev = start_state or {}
        for i, st in enumerate(snaps, 1):
            if not _changed(prev, st, queries=self.queries):
                continue
            step = self.golden[i - 1] if i <= len(self.golden) else {}
            if self._same_screen(i):
                red.append(f"{self.task['id']}: step {i} {step_desc(step)} changes the state but the screen after it is identical to one before it: show the result where the recording does (a status, a new row, a confirmation, the record's updated field); an agent that sees no change stops or repeats")
            if self.required.get(i):
                red.append(f"{self.task['id']}: step {i} {step_desc(step)} submits with field(s) marked required left empty: {', '.join((repr(x) for x in self.required[i]))}: an agent stops at a blank required field. Fill it in the golden path (and give its value in the goal or on screen), or drop the required mark when the recording's form does not require it")
            prev = st
        red += self._cycles(start_state or {}, snaps)
        return red

    def _entries(self) -> list[str]:
        from walk_golden import route_shape, step_desc
        out = []
        stars = {k: route_shape(u).count('*') for k, u in self.urls.items()}
        for i, e in sorted(self.entry.items()):
            step = self.golden[i - 1]
            if e['inRow']:
                continue
            selects = any((self.entry.get(j, {}).get('inRow') and j in stars and (stars[j] == stars.get(j - 1)) and (route_shape(self.urls[j]) == route_shape(self.urls.get(i - 1, ''))) for j in range(1, i)))
            moved = i in stars and i - 1 in stars and (stars[i] > stars[i - 1])
            how = _row_entry(step['click']) if moved and (selects or not e['rowOpens']) and isinstance(step.get('click'), str) else ''
            if how == 'absent':
                self.warns.append(f"{self.task['id']}: step {i} {step_desc(step)} opens the record from outside the list's rows, no row opens it, and no recorded frame shows that control: check by eye how the recording opens a record (a row, the row's own link or button, or this control drawn as an icon)")
            elif how:
                out.append(f"{self.task['id']}: step {i} {step_desc(step)} opens the record from outside the list's rows, and no row opens it; the recording shows that control in each row: open the record from its row (a clickable row, or the row's own link or button) as the recording does")
        return out

    def _same_screen(self, i: int) -> bool:
        return any((self._same(i, j, self.lean) for j in range(i)))

    def _same(self, i: int, j: int, texts: dict | None=None) -> bool:
        if self.shots.get(i) and self.shots.get(j) == self.shots[i]:
            return True
        step = self.golden[i - 1] if 0 < i <= len(self.golden) else {}
        if 'click' not in step or str(step.get('role', '')).lower() in ('checkbox', 'radio', 'switch', 'option'):
            return False
        texts = self.texts if texts is None else texts
        t = texts.get(i)
        return bool(t and t[1]) and texts.get(j) == t

    def _cycles(self, start_state: dict, snaps: list[dict]) -> list[str]:
        from walk_golden import step_desc
        goal = ' '.join(str(self.task.get('goal', '')).lower().split())
        states = [start_state] + list(snaps)
        out = []
        for i in range(1, len(states)):
            for j in range(i - 1, -1, -1):
                if not self._same(i, j):
                    continue
                if not any((not self._same(k, j) for k in range(j + 1, i))):
                    continue
                if any((_changed(states[j], states[k], queries=self.queries) for k in range(j + 1, i + 1))):
                    break
                last = self.golden[i - 1] if i <= len(self.golden) else {}
                label = ' '.join(last['click'].lower().split()) if isinstance(last.get('click'), str) else ''
                if len(label) >= 4 and str(last.get('role', '')).lower() not in ('textbox', 'combobox', 'searchbox', 'spinbutton') and re.search(f'(?<!\\w){re.escape(label)}(?!\\w)', goal):
                    out.append(f'{self.task["id"]}: steps {j + 1}-{i} ({", ".join((step_desc(s) for s in self.golden[j:i]))}) return to the same screen and change nothing, and the goal asks for them: once done, the screen looks as if they never were, so an agent repeats them. Drop that navigation from the goal (name the outcome and the facts), or let it leave a visible, checked trace')
                break
        return out
