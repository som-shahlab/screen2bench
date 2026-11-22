"""Recorded controls on golden-path screens that do nothing: sweep_controls on every task's start page and the
states along its golden path, time-boxed, then RED for each SILENT control whose name a recording frame shows.

Usage: python3 dead_controls.py [--base-url URL] [--timeout S] [--task ID ...] [--waypoints]   (from your project dir)
       python3 dead_controls.py --inert [--base-url URL] [--timeout S]       (quick_check runs this, --fast too)
One task per distinct start page and seed is swept (its start screen); --waypoints adds the states inside golden
paths.

--inert is the quick probe of the recorded control builders leave inert when no frame shows it clicked: a form's
primary button (type=submit, or a filled colour) whose label names another screen the clone builds, and a link-drawn
value in a label/value pair whose field names one. Before any click, a control must be recorded (its name, or a
value's field label, in a frame's OCR) and name a built screen (all its naming words in one screens.md line or one
bench.screen title, never the screen it sits on); only those are clicked, on one page per screen type. A click is an
answer when the URL, text, an input's value or the contract state changes, or when it calls confirm, alert, prompt,
window.open or print. RED only for a form's primary button; a link-drawn value is WARN; a hang or load error is WARN.

An agent that clicks a control the recording shows and sees nothing happen stops or loops. A SILENT control the
recordings never show is WARN (the clone's own extra, which stage 2 should not have built). The sweep stops after
--timeout seconds (default 180); the states it did not reach are a WARN "not swept (time)", never a RED.
Rows: the sweep's own clone/evidence/sweep-<utc>/*.csv.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import BenchError, Log, die, find_root, load_tasks  # noqa: E402

TIMEOUT_S = 180
INERT_TIMEOUT_S = 60
# words that say what a control does or where it sits, not which screen it opens ("Submit to X" names X)
STOP = set("""with from into this that these those your their page pages screen screens view form forms list lists
record records shows show shown showing scrolled first last after before open opens submit submits save send cancel edit
close back next enter empty dialog rows table just more less here there what which when where only also each every
item items field fields tab tabs panel section details detail new add update delete remove click""".split())
# a search, filter or clear button with nothing typed changes nothing in a working app either
QUERY_RE = re.compile(r"\b(search|find|filter|look ?up|refresh|reload|clear|reset|go)\b", re.I)
LINK_HUE = 60  # blue minus max(red, green): link blue #0645ad = 168, #1f6fb4 = 69; navy text #1f2937 = 16


def recorded_names(root: Path) -> str:
    """Every recording frame's OCR text, lower-cased and whitespace-collapsed, one frame per line ('' without
    recordings)."""
    out = []
    for f in sorted((root / "clone" / "frames").glob("*/ocr.json")):
        try:
            d = json.loads(f.read_text())
        except ValueError:
            continue
        out += [" ".join(str(v).lower().split()) for v in (d.values() if isinstance(d, dict) else [])]
    return "\n".join(out)


def shown(name: str, ocr: str) -> bool:
    """The control's own name (the last part of "Opener > Name") is in a recording frame, as whole words."""
    n = " ".join(str(name).split(">")[-1].lower().split())
    return len(n) >= 2 and bool(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", ocr))


def judge(rows: list[dict], ocr: str) -> tuple[list[str], list[str]]:
    """(RED, WARN) from sweep rows: a SILENT control a frame shows is RED, one no frame shows is WARN."""
    red, warn, seen = [], [], set()
    for r in rows:
        if r.get("label") != "SILENT":
            continue
        key = (r.get("route", ""), r.get("control", ""))
        if key in seen:
            continue
        seen.add(key)
        where = f"{r.get('route', '')} ({r.get('state', '')})"
        if ocr and shown(r.get("control", ""), ocr):
            red.append(f"{where}: the recorded control {r.get('control', '')!r} does nothing when clicked: wire it to "
                       "what its recording shows it doing; when no frame shows its click, give it its control type's "
                       "expected behaviour toward what the recording shows (a form's primary button: post the form and "
                       "open the recorded screen its label names when the action leads there; text the recording "
                       "shows clicked, or draws as a link and that names a recorded screen: open that screen; a tab: "
                       "its panel), never leaving it without action, removing or restyling it; with no "
                       "plausible recorded target, ask in your report's questions and never invent a screen (a control "
                       "the original shows disabled: mark it disabled and cite the frame in clone/disabled.json)")
        else:
            warn.append(f"{where}: {r.get('control', '')!r} does nothing and no recording frame shows it: remove it")
    return red, warn


def sweep(root: Path, base_url: str | None, task_ids: list[str], timeout: float,
          waypoints: bool = False) -> tuple[list[dict], bool]:
    """(rows, finished): run sweep_controls on the tasks' start pages and golden waypoints for at most timeout s;
    rows are read from the CSVs it wrote, a partial sweep's included."""
    t0 = time.time()
    cmd = [sys.executable, str(Path(__file__).with_name("sweep_controls.py"))]
    for t in task_ids:
        cmd += ["--task-start", t]
    if base_url:
        cmd += ["--base-url", base_url]
    if not waypoints:
        cmd += ["--no-waypoints"]
    try:
        subprocess.run(cmd, cwd=root, timeout=timeout, capture_output=True, text=True)
        done = True
    except subprocess.TimeoutExpired:
        done = False
    rows = []
    for d in sorted((root / "clone" / "evidence").glob("sweep-*")):
        if d.is_dir() and d.stat().st_mtime >= t0 - 1:
            for f in sorted(d.glob("*.csv")):
                with f.open(newline="") as fh:
                    rows += list(csv.DictReader(fh))
    return rows, done


# ---------------------------------------------------------------- --inert: a form's primary button, a link-drawn value
INERT_JS = r"""
(hue) => {
  const CTRL = 'button,a[href],input,select,textarea,summary,[role],[onclick],[tabindex]';
  // titles, markers, crumbs, chips, selected or current items and nav are never a value in a label/value pair
  const NOT_VALUE = 'h1,h2,h3,h4,h5,h6,th,td,li,label,legend,caption,thead,header,nav,[aria-current],' +
    '[aria-selected="true"],.active,.selected,.current,[role=tablist],[class*=crumb],[class*=title],[class*=head],' +
    '[class*=chip],[class*=badge],[class*=tag]';
  const realHref = (a) => { const h = (a.getAttribute('href') || '').trim(); return h && h !== '#' && !/^javascript:/i.test(h); };
  const vis = (el) => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && parseFloat(cs.opacity) !== 0
      && !el.closest('[inert],[aria-hidden="true"],[hidden]'); };
  const rgba = (c) => (c.match(/\d+(\.\d+)?/g) || [0, 0, 0, 0]).map(Number);
  const blue = (c) => { const [r, g, b] = rgba(c); return b - Math.max(r, g) >= hue; };
  const filled = (c) => { const [r, g, b, a] = rgba(c); return (a === undefined || a > 0.5) && Math.max(r, g, b) - Math.min(r, g, b) >= 40; };
  const clear = (c) => { const v = rgba(c); return v.length > 3 && v[3] === 0; };
  const own = (el) => [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(' ').replace(/\s+/g, ' ').trim();
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const body = getComputedStyle(document.body);
  const out = [];
  document.querySelectorAll('form button, form input[type=submit]').forEach((el) => {
    if (!vis(el) || el.disabled || el.getAttribute('aria-disabled') === 'true') return;
    const ty = (el.getAttribute('type') || 'submit').toLowerCase();
    if (ty === 'reset' || !(ty === 'submit' || filled(getComputedStyle(el).backgroundColor))) return;  // primary only
    out.push({el, kind: 'form', name: clean(el.innerText || el.value || el.getAttribute('aria-label')), label: ''});
  });
  for (const el of document.body.querySelectorAll('span,a,dd,div,p,b,strong,em')) {
    if (!vis(el)) continue;
    const a = el.tagName === 'A';
    if (a && realHref(el)) continue;
    const txt = a ? clean(el.innerText) : own(el);
    if (!txt || txt.split(' ').length > 6 || !/[A-Za-z]/.test(txt)) continue;
    const cs = getComputedStyle(el);
    // bold is no exclusion: a record's link value is drawn bold as often as plain, and a bold one with no handler
    // hides the screen it opens; titles are caught by size, NOT_VALUE and the label/value pair
    if (!blue(cs.color) || cs.color === body.color) continue;
    if (parseFloat(cs.fontSize) > parseFloat(body.fontSize) + 1 || !clear(cs.backgroundColor)) continue;  // titles, chips
    if (!a && (el.matches(CTRL) || el.closest(CTRL) || cs.cursor === 'pointer')) continue;  // a control: the sweep's
    if ((a && el.parentElement && el.parentElement.closest(CTRL)) || el.closest(NOT_VALUE)) continue;
    // a value in a label/value pair: its previous sibling (or its parent's) is a short, plain field label
    const prev = el.previousElementSibling || (el.parentElement && el.parentElement.previousElementSibling);
    const label = prev && !prev.closest(NOT_VALUE + ',' + CTRL) ? clean(prev.innerText) : '';
    if (!label || label.split(' ').length > 4 || blue(getComputedStyle(prev).color)) continue;
    out.push({el, kind: 'link', name: txt, label});
  }
  window.__inert = out.map((o) => o.el);
  return out.map((o, i) => ({i, kind: o.kind, name: o.name.slice(0, 80), label: o.label.slice(0, 40)}));
}
"""
# a click that only asks (confirm), tells (alert), opens a window or prints is wired: each call is counted
STUBS_JS = """(() => { window.__inertCalls = 0;
  for (const f of ['confirm', 'alert', 'prompt', 'open', 'print']) window[f] = () => { window.__inertCalls++; return null; };
})();"""
SNAP_JS = ("() => [location.pathname + location.search + (location.hash.length > 1 ? location.hash : ''), "
           "document.body.innerText, document.body.innerHTML.length, window.__inertCalls || 0, "
           "[...document.querySelectorAll('input,select,textarea')].map((e) => e.value + ':' + e.checked).join('|')]")


def words(text: str) -> set[str]:
    """Naming words, plural folded ('authorizations' = 'authorization')."""
    return {w[:-1] if w.endswith("s") and not w.endswith("ss") else w
            for w in re.findall(r"[a-z]{4,}", str(text).lower()) if w not in STOP}


def shape(route: str) -> str:
    """'/patient/p07/general#x' -> '/patient/:id/general': a segment with a digit, a slug ('p-name') or a ':param'
    is a record id."""
    path = route.split("#")[0].split("?")[0]
    return "/".join(":id" if re.search(r"\d|^:|^[a-z]{1,3}[-_]\w", seg) else seg for seg in path.split("/")) or "/"


def source_screens(root: Path) -> list[tuple[re.Pattern, str]]:
    """(path pattern, title) of every bench.screen({path, title}) in app/, in file order."""
    out = []
    for f in sorted((root / "app").rglob("*.js")) if (root / "app").is_dir() else []:
        try:
            src = f.read_text(errors="replace")
        except OSError:
            continue
        for m in re.finditer(r"path:\s*['\"`]([^'\"`]+)['\"`][^}]{0,200}?title:\s*['\"`]([^'\"`]+)['\"`]", src):
            out.append((re.compile("^" + re.sub(r":\w+", "[^/]+", m[1]) + "$"), m[2]))
    return out


def screen_key(route: str, src: list[tuple[re.Pattern, str]]) -> str:
    """One key per screen type: the title of the first bench.screen whose path matches (so '/' and an alias route with
    the same title are one screen), else the route's shape."""
    path = route.split("#")[0].split("?")[0] or "/"
    return next((f"title:{t}" for rx, t in src if rx.match(path)), shape(path))


def screen_targets(root: Path) -> list[dict]:
    """The screens the clone builds, one per screen type: its first screens.md route, ids, and names = one word set per
    screens.md line or bench.screen title (words from different lines never combine into a name)."""
    src, out = source_screens(root), {}
    p = root / "clone" / "trace" / "screens.md"
    for ln in (p.read_text().splitlines() if p.is_file() else []):
        parts = [x.strip() for x in ln.split("|")]
        if len(parts) >= 3 and parts[1].startswith("/"):
            route = parts[1].split("#")[0]
            t = out.setdefault(screen_key(route, src), {"route": route, "ids": [], "names": []})
            t["ids"].append(parts[0])
            t["names"].append(words(parts[2]))
    for rx, title in src:
        for k, t in out.items():
            if rx.match(t["route"].split("?")[0]):
                t["names"].append(words(title))
                break
    return [{"key": k, **v} for k, v in out.items()]


def targets_for(c: dict, here: str, screens: list[dict], src) -> list[dict]:
    """Built screens a control names, most specific first: every naming word of its own text (a form button) or of its
    field label (a link-drawn value: the value is the record's data) is in one screens.md line or one title. Never the
    screen it sits on, and never '/', the start page every screen's chrome already reaches."""
    w = words(c.get("label") if c["kind"] == "link" else c.get("name", ""))
    if not w:
        return []
    here_key = screen_key(here, src)
    hits = [(max(len(w) / len(n) for n in t["names"] if n and w <= n), i, t) for i, t in enumerate(screens)
            if t["key"] != here_key and t["route"].split("?")[0] != "/" and any(n and w <= n for n in t["names"])]
    return [t for _, _, t in sorted(hits, key=lambda x: (-x[0], x[1]))[:3]]


def recorded(c: dict, ocr: str) -> bool:
    """A form button's own name, or a link-drawn value's field label, is in a recording frame."""
    return bool(ocr) and shown(c.get("label") if c["kind"] == "link" else c.get("name", ""), ocr)


def probe_inert(root: Path, base: str, timeout: float, ocr: str, screens: list[dict],
                log=print) -> tuple[list[dict], list[str]]:
    """(inert controls with their targets, WARN lines): one page per screens.md screen type; only a recorded control
    that names a built screen is clicked, and the page is reloaded only after a click that changed something. A
    watchdog ends the run at the time box (a hung click included) with a WARN, never a RED."""
    import os  # noqa: PLC0415
    import threading  # noqa: PLC0415
    from playwright.sync_api import sync_playwright  # noqa: PLC0415
    from bench_common import Env, load_config, state_hash  # noqa: PLC0415
    cfg = load_config(root)
    vw, vh = (cfg.get("viewport") or [1280, 720])[:2]
    env, clock, src = Env(base), cfg.get("clock") or "2026-01-01T09:00:00Z", source_screens(root)
    routes = [t["route"] for t in screens if t["ids"] and ":" not in t["route"]]
    dead, warn, seen, t0 = [], [], set(), time.time()

    def bark():  # the time box holds inside a hung evaluate too
        log(f"WARN not probed (time): the probe stopped after {timeout:.0f} s")
        log("RESULT: GREEN — inert probe stopped at its time box (WARN)")
        sys.stdout.flush()
        os._exit(0)
    dog = threading.Timer(timeout + 10, bark)
    dog.daemon = True
    dog.start()
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        try:
            for route in routes:
                if time.time() - t0 > timeout:
                    warn.append(f"not probed (time): {route}")
                    continue
                ctx = None
                try:
                    def load():
                        nonlocal ctx
                        if ctx:
                            ctx.close()
                        env.start(0, None, clock)
                        ctx = br.new_context(viewport={"width": vw, "height": vh})
                        ctx.add_init_script(STUBS_JS)
                        ctx.set_default_timeout(10000)
                        pg = ctx.new_page()
                        pg.goto(base.rstrip("/") + route, wait_until="load")
                        pg.wait_for_timeout(300)
                        return pg, pg.evaluate(INERT_JS, LINK_HUE)
                    pg, cands = load()
                    want = []
                    for c in cands:
                        # a value in the shared chrome repeats on every screen: once; a form button once per screen
                        k = ("link", c["name"], c["label"]) if c["kind"] == "link" else \
                            (screen_key(route, src), c["kind"], c["name"])
                        if k in seen or not recorded(c, ocr) or (c["kind"] == "form" and QUERY_RE.search(c["name"])):
                            continue
                        if tg := targets_for(c, route, screens, src):
                            seen.add(k)
                            want.append({**c, "targets": tg})
                    for c in want:
                        if time.time() - t0 > timeout:
                            warn.append(f"not probed (time): {route}")
                            break
                        now = pg.evaluate(INERT_JS, LINK_HUE)
                        i = next((x["i"] for x in now if (x["kind"], x["name"]) == (c["kind"], c["name"])), None)
                        if i is None:
                            continue
                        before, st0 = pg.evaluate(SNAP_JS), state_hash(env.state())
                        pg.evaluate("i => window.__inert[i].click()", i)
                        changed = False
                        for _ in range(10):
                            pg.wait_for_timeout(100)
                            if pg.evaluate(SNAP_JS) != before:
                                changed = True
                                break
                        if changed or state_hash(env.state()) != st0:
                            pg, _ = load()  # the next candidate starts from the route as loaded
                        else:
                            dead.append({**c, "route": route})
                except Exception as e:  # noqa: BLE001 - a load or click error is the sweep's to report
                    warn.append(f"not probed (error): {route}: {str(e).splitlines()[0][:120]}")
                finally:
                    if ctx:
                        ctx.close()
        finally:
            br.close()
            dog.cancel()
    return dead, warn


def judge_inert(dead: list[dict]) -> tuple[list[str], list[str]]:
    """(RED, WARN): an inert recorded form primary button that names a built screen is RED; an inert link-drawn value
    whose field names one is WARN (coloured text is not always a link in the original)."""
    red, warn = [], []
    for c in dead:
        names = "; ".join(f"{t['route']} ({', '.join(t['ids'][:2])})" for t in c["targets"])
        if c["kind"] == "form":
            red.append(f"{c['route']}: the form's primary button {c['name']!r} is recorded and does nothing when "
                       f"clicked, and its label names a screen the clone builds: {names}. Give it what the original "
                       "does: post the form (with the recorded confirmation, if a frame shows one), and open that "
                       "screen when this action leads there. A control the recordings show enabled works even when no "
                       "frame shows it clicked. Keep its place and look; never remove or restyle it. If no listed "
                       "screen fits, ask in your report's questions; never invent a screen")
        else:
            warn.append(f"{c['route']}: the value {c['name']!r} of the field {c['label']!r} is drawn in link colour, "
                        f"does nothing when clicked, and its field names a screen the clone builds: {names}. If the "
                        "recording shows it clicked, or draws it as a link, open that screen; if it is plain coloured "
                        "text in the original, leave it")
    return red, warn


def run_inert(root: Path, base: str | None, timeout: float) -> int:
    log = Log(root, "dead_controls")
    from bench_common import load_config  # noqa: PLC0415
    base = base or load_config(root)["base_url"]
    screens = screen_targets(root)
    ocr = recorded_names(root)
    if not any(t["ids"] for t in screens) or not ocr:
        log("WARN nothing to probe: needs clone/trace/screens.md routes and recording frames (clone/frames/*/ocr.json)")
        return log.finish([], "0 screens")
    dead, warn = probe_inert(root, base, timeout, ocr, screens, log)
    red, w2 = judge_inert(dead)
    for w in w2 + warn:
        log(f"WARN {w}")
    return log.finish(red, f"{len(dead)} inert recorded control(s) naming a built screen, none a form's primary "
                           f"button; {len(w2 + warn)} WARN")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base-url", help="override config base_url")
    ap.add_argument("--timeout", type=float, default=TIMEOUT_S, help=f"sweep time box in seconds (default {TIMEOUT_S})")
    ap.add_argument("--task", nargs="+", help="task id(s); default every task with a golden path")
    ap.add_argument("--waypoints", action="store_true", help="also the states inside the golden paths (slower)")
    ap.add_argument("--inert", action="store_true", help="the quick probe of form buttons and link-coloured text on "
                    "every screens.md route (see the top of this file)")
    a = ap.parse_args()
    if a.inert:
        try:
            return run_inert(find_root(), a.base_url, a.timeout if a.timeout != TIMEOUT_S else INERT_TIMEOUT_S)
        except BenchError as e:
            die(str(e))
    try:
        root = find_root()
        tasks = [t for t in load_tasks(root, a.task) if t.get("golden")]
        # one task per start page and seed first: the screens every golden path passes, in the time box
        starts = {(t.get("start", "/"), t.get("seed", 0)): t["id"] for t in reversed(tasks)}
        ids = list(starts.values())[::-1]
    except BenchError as e:
        die(str(e))
    log = Log(root, "dead_controls")
    ocr = recorded_names(root)
    rows, done = sweep(root, a.base_url, ids, a.timeout, a.waypoints)
    red, warn = judge(rows, ocr)
    if not done:
        warn.append(f"not swept (time): the sweep stopped after {a.timeout:.0f} s; only the states it reached count")
    if not ocr:
        warn.append("no recording frames (clone/frames/*/ocr.json): every SILENT control is WARN")
    for w in warn:
        log(f"WARN {w}")
    return log.finish(red, f"{len(ids)} start page(s), {len(rows)} control check(s), "
                           f"{sum(r.get('label') == 'SILENT' for r in rows)} SILENT, {len(warn)} WARN")


if __name__ == "__main__":
    sys.exit(main())
