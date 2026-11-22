"""Check the environment is deterministic, free of answer leaks, and renders clean.

Usage: python3 check_env.py [--route R ...] [--base-url URL]     (run from your project dir)
  --route limits the render and debug-param checks to those routes and skips the golden walks (a builder's
  quick check); the full run is the gate. Every route's screenshot is saved for comparison with its frames.

  determinism   env.start (clock, reset, clock) x3 gives the same state_hash; moving the clock away and back gives
                it again; for each distinct task seed with a golden path, walk that path then start again: the hash
                must equal the one before the walk. A different seed giving the same hash is a warning only.
  source scan   files matching config.source_globs (relative to the project dir) must not read the wall clock or
                unseeded randomness (Date.now, new Date(), Math.random, performance.now, crypto.randomUUID,
                time.time, datetime.now/utcnow, date.today, uuid4, random.*). Comments are ignored.
  debug params  appending each config.debug_params entry (e.g. "prefill=1") to every route must not change the
                visible text, input values, or hidden-element text.
  render        every config.routes page at the viewport: no NaN / undefined / Invalid Date / [object Object] text,
                no console errors or page errors, no horizontal overflow, no repeated data-testid/data-bench-id.
  load time     each route's first load (goto + settle) is timed cold (fresh browser context) and warm (reload in
                the same context). With config.load_budget_ms set, a route over budget is re-timed alone after
                all other checks and is RED only if the re-check is over budget too; unset, timings are info only.

Common REDs and fixes:
  "hash differs" / "after walking"   reset must rebuild state from the seed alone (no time.time(), nothing kept
                                     from the previous episode); the keys named are where it differs.
  "wall-clock/random in f:n"         read time from the contract clock and randomness from the seeded RNG.
  "debug param ... changes"          remove capture/prefill/debug URL handling from the build: it leaks answers.
  "duplicate data-..."               every bench id must be unique on its page.
  "load ... over budget"             take a performance trace of that route first; fix what it shows.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import (build_note, BenchError, Env, Log, die, diff_keys, find_root, load_config, load_tasks,  # noqa: E402
                          state_hash, task_clock)
from walk_golden import new_page, open_browser, open_path, walk  # noqa: E402

OTHER_ISO = "2026-03-02T15:30:00Z"
NONDET = re.compile(
    r"Date\.now\(|new Date\(\s*\)|(?<![\w.])Date\(\s*\)|Math\.random\(|performance\.now\(|crypto\.randomUUID\("
    r"|crypto\.getRandomValues\(|\btime\.time\(\)|datetime\.(?:utc)?now\(|\butcnow\(|\bdate\.today\("
    r"|\buuid[14]\(|(?<![\w.])random\.(?:random|randint|randrange|choice|choices|shuffle|sample|uniform)\(")
_BLOCK = re.compile(r"/\*.*?\*/|<!--.*?-->|\"\"\".*?\"\"\"", re.S)
BAD_TEXT = re.compile(r"\bNaN\b|\bundefined\b|Invalid Date|\[object Object\]")
NOT_FOUND, NOT_FOUND_LINK = "Page not found", "Back to home"   # app-template app.js fallback, verbatim
# Visible text, every input value, and hidden elements' text: a leak in any of them reaches an agent.
_SNAP = """() => ({
  text: document.body.innerText,
  values: [...document.querySelectorAll('input, textarea, select')].map(e => (e.id || e.name || e.tagName) + '='
    + (e.type === 'checkbox' || e.type === 'radio' ? e.checked : e.value)),
  hidden: [...document.querySelectorAll('body *')].filter(e => e.tagName !== 'SCRIPT' && e.tagName !== 'STYLE'
    && !e.getClientRects().length && e.textContent.trim()).map(e => e.textContent.trim().slice(0, 120)),
  dups: ['data-bench-id', 'data-testid'].flatMap(a => {
    const seen = {};
    document.querySelectorAll('[' + a + ']').forEach(e => { const v = e.getAttribute(a); seen[v] = (seen[v] || 0) + 1; });
    return Object.entries(seen).filter(([, n]) => n > 1).map(([v, n]) => a + '=' + v + ' (x' + n + ')');
  }),
  overflow: [document.documentElement.scrollWidth, document.documentElement.clientWidth],
})"""


def scan_sources(root: Path, globs: list[str]) -> list[str]:
    hits = []
    for pat in globs:
        for p in sorted(root.glob(pat)):
            if not p.is_file():
                continue
            text = _BLOCK.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), p.read_text(errors="replace"))
            for n, line in enumerate(text.splitlines(), 1):
                code = line.split("#")[0] if p.suffix == ".py" else re.split(r"(?<!:)//", line)[0]
                m = NONDET.search(code)
                if m:
                    hits.append(f"{p.relative_to(root)}:{n}: {m.group(0)} in `{line.strip()[:100]}`")
    return hits


def determinism(browser, cfg, env, tasks, log, walks: bool = True) -> list[str]:
    red = []
    t0 = tasks[0] if tasks else {"id": None, "seed": 0}
    seed, clock = int(t0.get("seed", 0)), task_clock(cfg, t0)

    def snap(task):
        env.start(int(task.get("seed", 0)), task["id"], task_clock(cfg, task))
        st = env.state()
        return state_hash(st), st

    runs = [snap(t0) for _ in range(3)]
    h0, s0 = runs[0]
    log(f"start(seed={seed}) x3: {[h[:12] for h, _ in runs]}")
    for k, (h, st) in enumerate(runs[1:], 2):
        if h != h0:
            red.append(f"state hash differs across starts: #{k} vs #1 at {diff_keys(s0, st)}")
    env.clock(OTHER_ISO)
    env.clock(clock)
    h, st = snap(t0)
    log(f"clock {OTHER_ISO} -> {clock}, start: {h[:12]}")
    if h != h0:
        red.append(f"clock round-trip changes the started state at {diff_keys(s0, st)}")
    walkers: dict[int, dict] = {}
    for t in tasks if walks else []:
        if t.get("golden"):
            walkers.setdefault(int(t.get("seed", 0)), t)
    if not walkers:
        log("warning: no task with a golden path; walk+start skipped")
    for sd, t in sorted(walkers.items()):
        hb, sb = snap(t)
        page = new_page(browser, cfg)
        try:
            res = walk(page, cfg, env, t, t["golden"])
        finally:
            page.context.close()
        log(f"walked {t['id']}: {'ok' if res['ok'] else 'FAILED: ' + '; '.join(res['failures'])}")
        if state_hash(res["final_state"]) == hb:
            log(f"  warning: walking {t['id']} did not change the state; walk+start proves nothing")
        h, st = snap(t)
        log(f"walk {t['id']} then start(seed={sd}): {h[:12]} (before walk {hb[:12]})")
        if h != hb:
            red.append(f"start after walking {t['id']} differs from start before it at {diff_keys(sb, st)} "
                       "(reset leaks the previous episode)")
    env.start(seed + 1, None, clock)
    if state_hash(env.state()) == h0:
        log(f"  warning: seed {seed + 1} gives the same state as seed {seed}; the seed may be ignored")
    snap(t0)  # leave the app at the canonical seed
    return red


def load(browser, cfg, env, seed, clock, path, shot: Path | None = None,
         timing: dict | None = None) -> tuple[dict, list[str]]:
    """Fresh start, open path; (DOM snapshot, console/page errors). Saves a viewport screenshot to `shot`.
    With `timing`, sets timing["cold"] (this first load) and timing["warm"] (a reload in the same context), in ms;
    the snapshot and errors are the cold load's."""
    env.start(seed, None, clock)
    page = new_page(browser, cfg)
    errs: list[str] = []
    page.on("console", lambda m: errs.append(f"console.error: {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: errs.append(f"pageerror: {e}"))
    try:
        t0 = time.monotonic()
        open_path(page, cfg, path)
        if timing is not None:
            timing["cold"] = (time.monotonic() - t0) * 1000
        if shot:
            page.screenshot(path=str(shot))
        snap, cold_errs = page.evaluate(_SNAP), list(errs)  # the handlers keep appending to `errs`
        if timing is not None:
            t0 = time.monotonic()
            open_path(page, cfg, path)
            timing["warm"] = (time.monotonic() - t0) * 1000
        return snap, cold_errs
    finally:
        page.context.close()


def _timing(t: dict) -> str:
    return f"cold {t['cold']:.0f} ms, warm {t['warm']:.0f} ms"


def load_recheck(browser, cfg, env, tasks, log, over: list[str]) -> list[str]:
    """Re-time each over-budget route alone (nothing else loading); RED only if it is over budget again."""
    if not over:
        return []
    red, budget = [], float(cfg["load_budget_ms"])
    t0 = tasks[0] if tasks else {"seed": 0}
    for route in over:
        t: dict = {}
        load(browser, cfg, env, int(t0.get("seed", 0)), task_clock(cfg, t0), route, timing=t)
        worst = max(t.values())
        log(f"route {route}: load re-check alone: {_timing(t)} "
            f"({'over' if worst > budget else 'within'} budget {budget:g} ms)")
        if worst > budget:
            red.append(f"route {route}: load over budget {budget:g} ms on re-check alone ({_timing(t)})")
    return red


def snap_diff(a: dict, b: dict) -> str | None:
    for k, label in (("text", "visible text"), ("values", "input values"), ("hidden", "hidden-element text")):
        if a[k] != b[k]:
            la, lb = (a[k], b[k]) if isinstance(a[k], list) else (a[k].splitlines(), b[k].splitlines())
            return f"{label} differs (new: {[x for x in lb if x not in la][:3]!r})"
    return None


def start_first(routes: list[str]) -> list[str]:
    """The configured routes with / first and always present: every agent starts there."""
    return ["/"] + [r for r in routes if r != "/"]


def routes_check(browser, cfg, env, tasks, log, routes: list[str], shots: Path,
                 over: list[str] | None = None) -> list[str]:
    """Render + debug-param checks; routes whose load time is over config.load_budget_ms are appended to `over`."""
    red, budget = [], cfg.get("load_budget_ms")
    shots.mkdir(parents=True, exist_ok=True)
    t0 = tasks[0] if tasks else {"seed": 0}
    seed, clock = int(t0.get("seed", 0)), task_clock(cfg, t0)
    for route in routes:
        slug = re.sub(r"[^\w-]+", "_", route.strip("/")) or "root"
        t: dict = {}
        plain, errs = load(browser, cfg, env, seed, clock, route, shots / f"{slug}.png", timing=t)
        if budget and max(t.values()) > float(budget):
            log(f"route {route}: load {_timing(t)} over budget {float(budget):g} ms; re-checked alone at the end")
            if over is not None:
                over.append(route)
        else:
            log(f"route {route}: load {_timing(t)}" + (f" (budget {float(budget):g} ms)" if budget else " (info)"))
        bad = []
        for m in BAD_TEXT.finditer(plain["text"]):
            line = plain["text"][plain["text"].rfind("\n", 0, m.start()) + 1:].split("\n", 1)[0].strip()
            bad.append(f"text {m.group(0)!r} in {line[:80]!r}")
        bad = list(dict.fromkeys(bad)) + [e[:200] for e in errs]
        if NOT_FOUND in plain["text"] and NOT_FOUND_LINK in plain["text"]:
            bad.append("the router's fallback page (no screen registers this path): register a screen at it; at / that "
                       "is the recorded start screen, since every agent starts there")
        sw, cw = plain["overflow"]
        if sw > cw + 1:
            bad.append(f"horizontal overflow (scrollWidth {sw} > clientWidth {cw})")
        bad += [f"duplicate {d}" for d in plain["dups"]]
        log(f"route {route}: {'ok' if not bad else str(len(bad)) + ' problem(s)'}")
        red += [f"route {route}: {b}" for b in bad]
        for prm in cfg.get("debug_params") or []:
            got, _ = load(browser, cfg, env, seed, clock, route + ("&" if "?" in route else "?") + prm)
            d = snap_diff(plain, got)
            log(f"route {route} ?{prm}: {d or 'identical'}")
            if d:
                red.append(f"debug param '{prm}' changes route {route}: {d}")
    return red


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base-url", help="override config base_url")
    ap.add_argument("--route", action="append", help="check only this route (repeatable); skips golden walks")
    a = ap.parse_args()
    try:
        root = find_root()
        cfg = load_config(root)
        if a.base_url:
            cfg["base_url"] = a.base_url
        tasks = load_tasks(root)
        env = Env(cfg["base_url"])
        health = env.health()
    except BenchError as e:
        die(str(e))
    log, red = Log(root, "check_env"), []
    log(build_note(root, health))
    log(f"check_env against {cfg['base_url']}: {len(tasks)} task(s), {len(cfg['routes'])} route(s), "
        f"{len(cfg.get('debug_params') or [])} debug param(s)")
    pw, browser = open_browser()
    try:
        # the start page is always rendered: every agent begins at /, so / showing the router's fallback
        # leaves every screen unreachable however well each route renders
        routes = a.route or start_first(cfg["routes"])
        shots = root / "clone" / "evidence" / f"routes-{_dt.datetime.now(_dt.timezone.utc):%Y%m%dT%H%M%SZ}-{os.getpid()}"
        red += determinism(browser, cfg, env, tasks, log, walks=not a.route)
        over: list[str] = []
        red += routes_check(browser, cfg, env, tasks, log, routes, shots, over)
        log(f"route screenshots: {shots.relative_to(root)}")
        red += load_recheck(browser, cfg, env, tasks, log, over)
    except BenchError as e:
        die(str(e))
    finally:
        browser.close()
        pw.stop()
    hits = scan_sources(root, cfg.get("source_globs") or [])
    log(f"source scan: {len(hits)} wall-clock/random call(s) in {len(cfg.get('source_globs') or [])} glob(s)")
    red += [f"wall-clock/random in {h}" for h in hits]
    return log.finish(red, f"state stable across starts, clock round-trip{'' if a.route else ' and walks'}; {len(routes)} route(s) "
                           "render clean with inert debug params"
                           + (f"; first loads within {float(cfg['load_budget_ms']):g} ms" if cfg.get("load_budget_ms") else "")
                           + "; sources clean")


if __name__ == "__main__":
    sys.exit(main())
