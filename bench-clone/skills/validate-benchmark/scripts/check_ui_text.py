"""Check that the clone's interface text comes from the recordings: every UI string must appear in some frame.

Usage: python3 check_ui_text.py [--no-golden] [--headed] [--base-url URL]   (run from your project dir)

Screens: every route in config `routes` (fresh env.start at the config clock), plus every screen a task's golden
path passes through (dialogs, tabs, the screens after each step), unless --no-golden.
UI strings: the visible text of buttons, links, tabs, menu items, column headers, headings, labels, legends and
placeholders, one string per line of text. Data is masked: state values, numbers, dates and times are removed from
each string and the interface words left are matched, in order, in one frame ("Date of Service: 2/20/2026" as "Date
of Service"; "Page 1 of 3" as "Page ... of"); a string equal to a state value, or with nothing left, is data and is
not checked (listed in the log as "masked as data", so a masked label can be reviewed). Icon-only controls have no visible text
and are not checked.
Frames: clone/frames/<video>/index.json from extract_frames.py. Each frame is read once by OCR (Apple Vision on
macOS, else the tesseract binary) and cached in clone/frames/<video>/ocr.json.
Match: the string's words appear in order, adjacent, in one frame's OCR text (case and punctuation ignored; a word
of 5+ letters may differ by one character, 9+ by two, for OCR noise).
Each string found in no frame and not named in clone/UNRECORDED.md is a WARN: the clone shows text the recordings
never did (an invented control, a renamed tab, a made-up column). Either fix it to the recorded wording or, when the
recordings never show that screen, ask the user and list the string in clone/UNRECORDED.md with the question.
WARN only, not RED, until it has had a false-positive run on real builds. Frames and OCR are local (gitignored), so
run this where the recordings were traced; with no frames the result is ERROR.
Recorded values: for each select, combobox, menu button and tab list on a screen of clone/trace/screens.md, every
frame of that screen is read (OCR line boxes, scaled to the viewport) at the control's box. Words shown there that are
none of the control's options (native options, its listbox/menu, also once opened) nor clone text at that spot are a
recorded value the clone lacks ("Closed" in a filter whose only option is "Open"): WARN, and RED on a task's
start screen. A frame counts only when 2 of the 6 nearest clone texts sit within 40 px of the same place in it (same
view, nothing covering it); words with digits and controls whose options are all state values (data pickers) are
skipped. Needs screens.md and frames; otherwise not checked (logged).
Cannot see: layout, colour, enabled state, or other text the recordings show that the clone lacks.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import (RECT_SCALE_JS, BenchError, Env, Log, build_note, die, find_root, load_config,  # noqa: E402
                          load_tasks, task_clock)
from walk_golden import do_step, new_page, open_browser, open_path  # noqa: E402

UI_JS = """() => {
  const vis = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity !== 0; };
  const sel = 'button, a[href], [role=button], [role=link], [role=tab], [role=menuitem], th, [role=columnheader], '
            + 'h1, h2, h3, h4, h5, h6, [role=heading], label, legend';
  const out = [];
  for (const el of document.querySelectorAll(sel)) if (vis(el)) {
    const kind = el.getAttribute('role') || el.tagName.toLowerCase();
    for (const line of (el.innerText || '').split('\\n')) if (line.trim()) out.push([kind, line.trim()]);
  }
  for (const el of document.querySelectorAll('input[placeholder], textarea[placeholder]'))
    if (vis(el) && el.placeholder.trim()) out.push(['placeholder', el.placeholder.trim()]);
  return out;
}"""
VALUES_JS = """() => {
  const vis = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity !== 0; };
  const t = el => (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
  const box = el => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
  const sel = 'select, [role=combobox], [aria-haspopup]:not([aria-haspopup=false]), [role=tablist], [role=menubar]';
  const ctl = [...document.querySelectorAll(sel)].filter(vis).filter(el => !el.parentElement.closest(sel));
  window.__bcValues = ctl;
  const opts = el => {
    const out = el.tagName === 'SELECT' ? [...el.options].map(o => o.text) : [];
    const ids = (el.getAttribute('aria-controls') || el.getAttribute('aria-owns') || '').split(/\\s+/).filter(Boolean);
    const pools = [el, ...ids.map(i => document.getElementById(i)).filter(Boolean), el.parentElement];
    for (const p of pools) for (const o of p.querySelectorAll('option,[role=option],[role=tab],[role=menuitem],' +
        '[role=menuitemradio],[role=menuitemcheckbox],[role=listbox] li,[role=menu] li')) out.push(t(o));
    if (el.getAttribute('role') === 'tablist' || el.getAttribute('role') === 'menubar') out.push(t(el));
    return out.filter(Boolean);
  };
  const texts = [];
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) {
    const s = n.textContent.replace(/\\s+/g, ' ').trim();
    if (!s || !n.parentElement || !vis(n.parentElement)) continue;
    const rg = document.createRange(); rg.selectNodeContents(n); const r = rg.getBoundingClientRect();
    if (r.width > 0) texts.push([s, [r.left, r.top, r.right, r.bottom]]);
  }
  return {controls: ctl.map((el, i) => ({i, name: el.getAttribute('aria-label') || t(el).slice(0, 40) || el.tagName.toLowerCase(),
    box: box(el), text: t(el), options: opts(el)})), texts};
}"""
OPENED_JS = """i => { const el = window.__bcValues[i]; el.click(); return null; }"""
SHOWN_JS = """() => [...document.querySelectorAll('option,[role=option],[role=menuitem],[role=menuitemradio],'
  + '[role=menuitemcheckbox],[role=listbox] li,[role=menu] li')].filter(e => e.getBoundingClientRect().width > 0)
  .map(e => (e.innerText || e.textContent || '').replace(/\\s+/g, ' ').trim()).filter(Boolean)"""
MAX_LEN = 60  # longer lines are content (a card's text), not interface labels
_DATE = re.compile(r"^(\d{1,4}[/-]\d{1,2}([/-]\d{1,4})?|\d{1,2}:\d{2}( ?[ap]m)?|"
                   # a day or month name, full or abbreviated, not any word that starts like one ("decline", "monitor")
                   r"mon(day)?|tues?(day)?|wed(nesday)?|thu(rs?)?(day)?|fri(day)?|sat(urday)?|sun(day)?|"
                   r"jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sept?(ember)?|oct(ober)?|"
                   r"nov(ember)?|dec(ember)?)$")


# ---------------------------------------------------------------- text helpers
def words(s) -> list[str]:
    return re.findall(r"[0-9a-z]+", str(s).lower())


def ledger_entries(md: str) -> set[str]:
    """The strings clone/UNRECORDED.md records, as word strings: each table cell, each `backticked` or "quoted" span,
    and each line's text before its first ":" or dash. Reading the file as one word stream let any short string
    that occurs in a question or answer ("Yes", "Fax", "User") count as recorded."""
    out = set()
    for line in md.splitlines():
        parts = line.split("|") if line.strip().startswith("|") else []
        parts += [x for pair in re.findall(r"`([^`]+)`|\"([^\"]+)\"", line) for x in pair if x]
        parts.append(re.split(r":| [-\u2013\u2014] ", line.lstrip("-*+ "), maxsplit=1)[0])
        out |= {" ".join(words(p)) for p in parts if words(p)}
    return out


def _near(a: str, b: str) -> bool:
    """a == b, or within the OCR edit allowance (1 edit for 5+ letters, 2 for 9+)."""
    if a == b:
        return True
    k = 2 if len(a) >= 9 else 1 if len(a) >= 5 else 0
    if not k or abs(len(a) - len(b)) > k:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        if min(cur) > k:
            return False
        prev = cur
    return prev[-1] <= k


class FrameText:
    """The OCR word sequence of every frame, with a fuzzy in-order phrase search."""

    def __init__(self, texts: dict[str, str]):
        self.frames = {f: words(t) for f, t in texts.items()}
        self.vocab = {w for ws in self.frames.values() for w in ws}
        self._cand: dict[str, set] = {}

    def _ok(self, w: str) -> set:
        if w not in self._cand:
            self._cand[w] = {v for v in self.vocab if _near(w, v)}
        return self._cand[w]

    def find(self, s) -> str | None:
        """The first frame whose OCR contains the string's words in order and adjacent, else None. A list of segments
        must appear in that order in one frame, each segment's words adjacent, with up to 8 words between segments
        (where data was removed)."""
        segs = [words(x) for x in ([s] if isinstance(s, str) else s)]
        segs = [g for g in segs if g]
        if not segs:
            return None
        cands = [[self._ok(w) for w in g] for g in segs]
        if not all(all(c) for c in cands):
            return None
        for f, fw in self.frames.items():
            if self._seq(fw, cands, 0, 0, None):
                return f
        return None

    def _seq(self, fw, cands, k, start, limit) -> bool:
        if k == len(cands):
            return True
        g = cands[k]
        end = len(fw) - len(g) + 1 if limit is None else min(len(fw) - len(g) + 1, limit)
        for i in range(start, end):
            if all(fw[i + j] in g[j] for j in range(len(g))):
                nxt = i + len(g)
                if self._seq(fw, cands, k + 1, nxt, nxt + 9):
                    return True
        return False


# ---------------------------------------------------------------- data mask
def state_strings(x, out: set | None = None) -> set:
    """Every string/number scalar in a state, as a normalised word string."""
    out = set() if out is None else out
    if isinstance(x, dict):
        for v in x.values():
            state_strings(v, out)
    elif isinstance(x, list):
        for v in x:
            state_strings(v, out)
    elif isinstance(x, (str, int, float)) and not isinstance(x, bool):
        w = " ".join(words(x))
        if w:
            out.add(w)
    return out


def _datum(x: str) -> bool:
    return any(c.isdigit() for c in x) or bool(_DATE.match(x)) or x in ("am", "pm")


def ui_part(s: str, data: set) -> list[str]:
    """The interface segments of a string: a string equal to a state value is all data ([]); otherwise remove the
    state values it contains that are specific enough to be data (2+ words, or with a digit; longest first, whole
    words), then any word with a digit, month and day names and am/pm. What is left, split where something was
    removed, are the segments to find ("Page 1 of 3" -> ["page", "of"], "Date of Service: 2/20/2026" ->
    ["date of service"]). [] when no segment has a word of 3+ letters."""
    w = " ".join(words(s))
    if w in data:
        return []
    w = f" {w} "
    for d in sorted((d for d in data if len(d) <= 2 * MAX_LEN and (" " in d or any(c.isdigit() for c in d))
                     and f" {d} " in w), key=len, reverse=True):
        w = w.replace(f" {d} ", " | ")
    segs, cur = [], []
    for x in w.split():
        if x == "|" or _datum(x):
            segs, cur = segs + ([" ".join(cur)] if cur else []), []
        else:
            cur.append(x)
    segs += [" ".join(cur)] if cur else []
    return segs if any(len(x) > 2 for g in segs for x in g.split()) else []


def is_data(s: str, data: set) -> bool:
    return not ui_part(s, data)


# ---------------------------------------------------------------- OCR
def _vision():
    try:
        import Quartz  # noqa: F401
        import Vision  # noqa: F401
        from Foundation import NSURL  # noqa: F401
        return "vision"
    except Exception:  # noqa: BLE001
        return None


def ocr_backend() -> str | None:
    return _vision() or ("tesseract" if shutil.which("tesseract") else None)


def ocr(path: Path, backend: str) -> str:
    if backend == "tesseract":
        from frame_evidence import rows_text, tesseract_boxes
        return rows_text(tesseract_boxes(path))
    import Quartz
    import Vision
    from Foundation import NSURL
    src = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(path.resolve())), None)
    img = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(False)
    Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(img, None).performRequests_error_([req], None)
    return "\n".join(str(c[0].string()) for o in (req.results() or []) if (c := o.topCandidates_(1)) and len(c))


def frame_texts(root: Path, log, frames_dir: Path | None = None) -> dict[str, str]:
    """{video/frame: OCR text} for every extracted frame (under frames_dir, default clone/frames), OCR'd once and
    cached per video."""
    vids = sorted(p.parent for p in (frames_dir or root / "clone" / "frames").glob("*/index.json"))
    if not vids:
        raise BenchError("no clone/frames/<video>/index.json: run trace-recordings' extract_frames.py first (frames are "
                         "gitignored, so run this check where the recordings were traced)")
    backend, out = ocr_backend(), {}
    for v in vids:
        cache_p = v / "ocr.json"
        cache = json.loads(cache_p.read_text()) if cache_p.exists() else {}
        names = [e["frame"] for e in json.loads((v / "index.json").read_text())]
        todo = [n for n in names if n not in cache]
        if todo and not backend:
            raise BenchError("no OCR: needs Apple Vision (macOS, pyobjc-framework-Vision) or the tesseract binary")
        for n in todo:
            img = next((v / f"{n}{x}" for x in (".jpg", ".png") if (v / f"{n}{x}").exists()), None)
            cache[n] = ocr(img, backend) if img else ""
        if todo:
            cache_p.write_text(json.dumps(cache, indent=0))
        log(f"frames {v.name}: {len(names)} ({len(todo)} newly OCR'd{f' with {backend}' if todo else ''})")
        out.update({f"{v.name}/{n}": cache[n] for n in names})
    return out


# ---------------------------------------------------------------- collect
def collect(browser, cfg: dict, env: Env, tasks: list[dict], golden: bool, log) -> tuple[dict, set]:
    """({string: (kind, first place seen)}, data strings from every state visited)."""
    seen, data = {}, set()

    def grab(page, where: str):
        for kind, s in page.evaluate(UI_JS):
            if len(s) <= MAX_LEN and s not in seen:
                seen[s] = (kind, where)

    page = new_page(browser, cfg)
    try:
        for r in cfg.get("routes") or ["/"]:
            env.start(0, None, task_clock(cfg))
            data |= state_strings(env.state())
            try:
                open_path(page, cfg, r)
            except Exception as e:  # noqa: BLE001 — check_env.py owns broken routes; keep collecting the rest
                log(f"route {r}: did not load ({type(e).__name__}: {str(e).splitlines()[0][:120]}); not collected")
                continue
            grab(page, f"route {r}")
    finally:
        page.context.close()
    for t in tasks if golden else []:
        page = new_page(browser, cfg)
        try:
            env.start(int(t.get("seed", 0)), t["id"], task_clock(cfg, t))
            data |= state_strings(env.state())
            try:
                open_path(page, cfg, t.get("start", "/"))
            except Exception as e:  # noqa: BLE001
                log(f"{t['id']}: start page did not load ({type(e).__name__}); not collected")
                continue
            grab(page, f"{t['id']} start")
            for i, step in enumerate(t.get("golden") or [], 1):
                try:
                    r = do_step(page, step, cfg)
                except Exception as e:  # noqa: BLE001
                    r = {"ok": False, "error": str(e).splitlines()[0][:120]}
                if not r["ok"]:
                    log(f"{t['id']}: golden step {i} failed ({r['error']}); later screens not collected "
                        "(walk_golden.py names the cause)")
                    break
                grab(page, f"{t['id']} after step {i}")
            data |= state_strings(env.state())
        finally:
            page.context.close()
    return seen, data


# ---------------------------------------------------------------- recorded values
def _ctr(b):
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def _overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def missing_values(ctl: dict, texts: list, frame_boxes: list) -> list[str]:
    """Recorded value words at the control's box in one frame that the clone does not offer there, as the OCR lines
    that show them; [] when the frame is not this view (fewer than 2 of the 6 nearest clone texts within 40 px of the
    same place) or shows nothing new there. Boxes are (x0, y0, x1, y1) screen px at the viewport."""
    from frame_evidence import locate
    bx = ctl["box"]
    own = {" ".join(words(o)) for o in ctl["options"] + [ctl["text"]]}
    cx, cy = _ctr(bx)
    near = sorted((tb for tb in texts if not _overlaps(tb[1], bx) and " ".join(words(tb[0])) not in own
                   and len(words(tb[0])) and abs(_ctr(tb[1])[0] - cx) + abs(_ctr(tb[1])[1] - cy) < 400),
                  key=lambda tb: abs(_ctr(tb[1])[0] - cx) + abs(_ctr(tb[1])[1] - cy))[:6]
    if not near:
        return []
    hits = sum(any(abs(_ctr(h)[0] - _ctr(b)[0]) <= 40 and abs(_ctr(h)[1] - _ctr(b)[1]) <= 40 for h in locate(frame_boxes, t))
               for t, b in near)
    if hits < min(2, len(near)):
        return []
    inside = [(t, b) for t, b in frame_boxes if bx[0] - 4 <= _ctr(b)[0] <= bx[2] + 4 and bx[1] - 4 <= _ctr(b)[1] <= bx[3] + 4]
    allowed = {w for o in ctl["options"] + [ctl["text"]] for w in words(o)}
    allowed |= {w for t, b in texts for w in words(t) if any(_overlaps(b, ib) for _, ib in inside)}
    out = []
    for t, _ in inside:
        new = [w for w in words(t) if len(w) > 2 and not any(c.isdigit() for c in w)
               and not any(_near(w, a) for a in allowed)]
        if new:  # a state value counts: a filter's value is often also a status
            out.append(t.strip())
    return out


def value_check(browser, cfg: dict, env: Env, root: Path, log) -> tuple[list[str], list[str]]:
    """(WARN lines, RED lines): recorded values of selects, filters, tab lists and menus the clone does not offer."""
    import fidelity  # lazy: fidelity imports this module
    screens = [sc for sc in fidelity.read_screens(root) if "{" not in sc["route"] and ":" not in sc["route"]]
    if not screens:
        log("recorded values: not checked (no clone/trace/screens.md screens)")
        return [], []
    traces = fidelity.trace_lines(root)
    starts = {}
    try:
        tasks = load_tasks(root, None)
    except BenchError as e:
        log(f"recorded values: task start screens not checked ({e})")
        tasks = []
    for t in tasks:
        starts.setdefault(t.get("start", "/"), []).append(t)
    vw, vh = cfg["viewport"]
    cache, warns, reds, n_ctl, n_fr = {}, [], [], 0, 0
    for sc in screens:
        frames = [f for f in fidelity.route_frames(sc, traces) if find_frame_path(root, f)]
        boxes = []
        for f in frames:
            try:
                boxes.append((f, fidelity.scaled_boxes(find_frame_path(root, f), vw, vh, cache)[1]))
            except Exception as e:  # noqa: BLE001 — no OCR engine and no cache: say so, keep going
                log(f"recorded values: frame {f} not read ({type(e).__name__}: {str(e)[:80]})")
        if not boxes:
            continue
        n_fr += len(boxes)
        states = [(None, f"route {sc['route']}", 0, None)] + \
            [(t, f"{t['id']} start", int(t.get("seed", 0)), t["id"]) for t in starts.get(sc["route"], [])]
        for task, where, seed, tid in states:
            env.start(seed, tid, task_clock(cfg, task))
            data = state_strings(env.state())
            page = new_page(browser, cfg)
            try:
                open_path(page, cfg, sc["route"])
                z = page.evaluate(f"z => ({RECT_SCALE_JS})(z)", float(cfg.get("zoom") or 1))
                got = page.evaluate(VALUES_JS)
                for c in got["controls"]:  # the options a click shows (a listbox built only when opened)
                    try:
                        page.evaluate(OPENED_JS, c["i"])
                        page.wait_for_timeout(150)
                        c["options"] += page.evaluate(SHOWN_JS)
                        open_path(page, cfg, sc["route"])
                        page.evaluate(VALUES_JS)
                    except Exception:  # noqa: BLE001 — a control that cannot be opened keeps its DOM options
                        pass
            except Exception as e:  # noqa: BLE001
                log(f"recorded values: {where} did not load ({type(e).__name__}); not checked")
                continue
            finally:
                page.context.close()
            sz = lambda b: [v * z for v in b]  # noqa: E731
            texts = [(t, sz(b)) for t, b in got["texts"]]
            for c in got["controls"]:
                if c["options"] and all(" ".join(words(o)) in data for o in c["options"] if words(o)):
                    continue  # a data picker (patients, payers): its recorded values are real people, not options
                n_ctl += 1
                c = {**c, "box": sz(c["box"])}
                seen = set()
                for f, fb in boxes:
                    for v in missing_values(c, texts, fb):
                        if v not in seen:
                            seen.add(v)
                            msg = (f"{where}: {c['name']!r} shows {v!r} in frame {f}, but the clone offers no such value "
                                   f"there (options: {', '.join(dict.fromkeys(c['options']))[:120] or 'none'})")
                            (reds if task else warns).append(msg)
    log(f"recorded values: {n_ctl} control(s) checked against {n_fr} frame(s): {len(warns)} WARN, {len(reds)} RED")
    return warns, reds


def find_frame_path(root: Path, f: str):
    from frame_evidence import find_frame
    return find_frame(root, f)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--no-golden", action="store_true", help="routes only, skip the golden-path screens")
    ap.add_argument("--headed", action="store_true", help="show the browser")
    ap.add_argument("--base-url", help="override config base_url")
    a = ap.parse_args()
    try:
        root = find_root()
        cfg = load_config(root)
        if a.base_url:
            cfg["base_url"] = a.base_url
        tasks = [] if a.no_golden else load_tasks(root, None)
        env = Env(cfg["base_url"])
        health = env.health()
    except BenchError as e:
        die(str(e))
    log = Log(root, "check_ui_text")
    log(build_note(root, health))
    try:
        ft = FrameText(frame_texts(root, log))
    except BenchError as e:
        die(str(e))
    ledger_p = root / "clone" / "UNRECORDED.md"
    ledger = ledger_entries(ledger_p.read_text()) if ledger_p.exists() else set()
    pw, browser = open_browser(a.headed)
    try:
        seen, data = collect(browser, cfg, env, tasks, not a.no_golden, log)
        vwarn, vred = value_check(browser, cfg, env, root, log)
    except BenchError as e:
        die(str(e))
    finally:
        browser.close()
        pw.stop()
    ui = {s: v for s, v in seen.items() if ui_part(s, data)}
    masked = sorted(set(seen) - set(ui))
    log(f"masked as data ({len(masked)}): " + "; ".join(repr(m) for m in masked[:60]) + (" ..." if len(masked) > 60 else ""))
    found, ledgered, warns = 0, 0, []
    for s, (kind, where) in sorted(ui.items(), key=lambda kv: kv[1][1]):
        if ft.find(ui_part(s, data)):  # "Date of Service: 2/20/2026 9:00 AM" is matched as "date of service"
            found += 1
        elif " ".join(words(s)) in ledger:  # a ledger entry is this whole string
            ledgered += 1
        else:
            warns.append(f"{where}: {kind} {s!r} appears in no recording frame and not in clone/UNRECORDED.md")
    log(f"ui strings: {len(seen)} collected, {len(seen) - len(ui)} masked as data, {len(ui)} checked: {found} in a "
        f"frame, {ledgered} in UNRECORDED.md, {len(warns)} WARN")
    for w in warns + vwarn:
        log(f"WARN {w}")
    return log.finish(vred, f"{len(ui)} UI string(s) checked against {len(ft.frames)} frame(s): {found} found, "
                            f"{ledgered} ledgered, {len(warns) + len(vwarn)} WARN")


if __name__ == "__main__":
    sys.exit(main())
