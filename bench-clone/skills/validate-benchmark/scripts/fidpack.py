#!/usr/bin/env python3
"""Fidelity regression pack: replay every saved step file against one frozen tree, in parallel, and diff every
screenshot / eval / step error against a baseline run of another tree.

Usage (from the clone project, or pass --project):
  run:   python3 fidpack.py run  [--project T] [--out O] [--workers 4] [--port 4950] [--only auditA,auditB] [--glob G[,G2] ...]
  diff:  python3 fidpack.py diff --base O1 --new O2 [--noise O1b]     -> O2/REPORT.md + one RESULT line
  serve: python3 fidpack.py serve [--project T] --port P              (exec the project's server; used by the shell tools)

Step files: JSON [[op, arg], ...] whose first op is reset(seed). Default globs: <project>/clone/evidence/steps/*/*.json
and .../steps/*/steps/*.json (one dir per audit; <audit>/x.json and <audit>/steps/x.json both belong to <audit>;
output dirs are named <audit>__<file stem>). Byte-identical files are replayed once, under their
first sorted name, so dir names stay stable across runs. Ops: reset(seed), viewport([w,h]), goto(path),
click/dbl/rclick/hover(text | exact=text | css=sel | any=label), xy/rxy([x,y]), move([x,y]), wheel([dy,x,y]),
drag([x1,y1,x2,y2]: press, 12-step move, release),
select(label), scrollto(label), type(text), focus(text: click unless a field has focus), key(name), wait(ms),
eval(js), shot(tag) (350 ms settle) / snap(tag) (no settle).

Server: clone/config.json "server_cmd" (a string, "{port}" substituted, run in the tree), default
`python3 server.py --port {port}`. Workers: one server (own port, port+k) + one Chromium each, step files dealt
longest-first, run serially per server (never two scripts against one server: reset/seed races). A port that
already has a listener is refused, never reused. A shot differs when any pixel channel moves by more than 8.

RESULT: run is GREEN when every file replayed (step errors are counted, not RED: the diff shows them);
diff is RED on any changed shot outside the noise set, new step error or eval change.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import glob
import json
import os
import shlex
import socket
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import BenchError, die, find_root  # noqa: E402

DEFAULT_SERVER = "python3 server.py --port {port}"


def config(tree: Path) -> dict:
    p = tree / "clone" / "config.json"
    return json.loads(p.read_text()) if p.exists() else {}


def server_argv(tree: Path, port: int) -> list[str]:
    cmd = config(tree).get("server_cmd") or DEFAULT_SERVER
    return [a.replace("{port}", str(port)) for a in shlex.split(cmd)]


def port_busy(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def audit_name(p: Path) -> str:
    """The audit a step file belongs to: a1/x.json and a1/steps/x.json are both a1."""
    return p.parent.parent.name if p.parent.name == "steps" else p.parent.name


def step_files(only: list[str] | None, patterns: list[str]) -> list[Path]:
    # each pattern may itself be a comma-separated list
    out, seen = [], set()
    for f in sorted({f for g in patterns for pat in g.split(",") if pat for f in glob.glob(pat)}):
        p = Path(f)
        if only and audit_name(p) not in only:
            continue
        try:
            raw = p.read_text(); d = json.loads(raw)
        except Exception:  # noqa: BLE001 — not a step file
            continue
        if raw in seen:
            continue
        seen.add(raw)
        if isinstance(d, list) and d and isinstance(d[0], list) and d[0] and d[0][0] == "reset":
            out.append(p.resolve())
    return out


def wait_port(port: int, srv: subprocess.Popen, timeout: float = 30) -> None:
    end = time.time() + timeout
    while time.time() < end:
        if srv.poll() is not None:
            raise BenchError(f"server on :{port} exited with {srv.returncode} before listening")
        if port_busy(port):
            return
        time.sleep(0.2)
    raise BenchError(f"server on :{port} did not start in {timeout:.0f} s")


def run_worker(tree: Path, port: int, files: list[Path], out: Path) -> list[dict]:
    from playwright.sync_api import sync_playwright
    if port_busy(port):
        raise BenchError(f"port {port} already has a listener: refusing (pick another --port)")
    base = f"http://127.0.0.1:{port}"
    vp = config(tree).get("viewport") or [1280, 720]
    with open(out / f"server-{port}.log", "w") as log:
        srv = subprocess.Popen(server_argv(tree, port), cwd=tree, stdout=log, stderr=subprocess.STDOUT)
    results = []
    try:
        wait_port(port, srv)
        with sync_playwright() as p:
            br = p.chromium.launch()
            for f in files:
                results.append(replay(br, base, f, out / f"{audit_name(f)}__{f.stem}", vp))
            br.close()
    finally:
        srv.terminate()
        try:
            srv.wait(10)
        except subprocess.TimeoutExpired:
            srv.kill()
    return results


def anyloc(page, t):
    # tracer labels are human descriptions: try role name, form label, exact text, then substring
    for cand in (page.get_by_role("button", name=t, exact=True), page.get_by_role("link", name=t, exact=True),
                 page.get_by_role("tab", name=t, exact=True), page.get_by_role("menuitem", name=t, exact=True),
                 page.get_by_role("option", name=t, exact=True), page.get_by_label(t, exact=True),
                 page.get_by_text(t, exact=True), page.get_by_label(t), page.get_by_text(t)):
        if cand.count():
            return cand.first
    raise LookupError(f"any= no match: {t[:80]}")


def loc(page, t):
    if t.startswith("any="):
        return anyloc(page, t[4:])
    if t.startswith("css="):
        return page.locator(t[4:]).first
    if t.startswith("exact="):
        return page.get_by_text(t[6:], exact=True).first
    return page.get_by_text(t).first


def focused_is_field(page) -> bool:
    return page.evaluate("() => { const e = document.activeElement; return !!e && (e.tagName === 'INPUT' || "
                         "e.tagName === 'TEXTAREA' || e.isContentEditable); }")


def exec_step(page, base: str, op: str, arg, od: Path) -> dict | None:
    """Perform one step; return a log record (shot / eval) or None; raise on failure."""
    if op == "reset":
        req = urllib.request.Request(base + "/__bench/reset", data=json.dumps({"seed": arg}).encode(),
                                     headers={"content-type": "application/json"})
        urllib.request.urlopen(req, timeout=20).read()
        if page.url == "about:blank":  # a file that starts with reset + shot expects the app open
            page.goto(base + "/"); page.wait_for_timeout(900)
    elif op == "viewport":  # the recorded browser's page area, in clone CSS px
        page.set_viewport_size({"width": int(arg[0]), "height": int(arg[1])})
    elif op == "goto":
        page.goto(base + arg); page.wait_for_timeout(500)
    elif op == "click":
        loc(page, arg).click()
    elif op == "focus":  # click the field unless a text field already has focus (recorded typing into the caret)
        if not focused_is_field(page):
            loc(page, arg).click()
    elif op == "dbl":
        loc(page, arg).dblclick()
    elif op == "rclick":
        loc(page, arg).click(button="right")
    elif op == "hover":
        loc(page, arg).hover()
    elif op == "xy":
        page.mouse.click(arg[0], arg[1])
    elif op == "rxy":
        page.mouse.click(arg[0], arg[1], button="right")
    elif op == "move":
        page.mouse.move(arg[0], arg[1])
    elif op == "drag":  # [x1, y1, x2, y2]: press, 12-step move, release (scrollbar thumb, text selection)
        page.mouse.move(arg[0], arg[1]); page.mouse.down(); page.mouse.move(arg[2], arg[3], steps=12); page.mouse.up()
    elif op == "wheel":
        page.mouse.move(arg[1], arg[2]); page.mouse.wheel(0, arg[0])
    elif op == "select":  # a recorded list/tab selection: click the named item
        loc(page, "any=" + arg).click()
    elif op == "scrollto":  # bring the named region into view, else wheel the page centre
        try:
            loc(page, "any=" + arg).scroll_into_view_if_needed()
        except Exception:
            vp = page.viewport_size or {"width": 1280, "height": 720}
            page.mouse.move(vp["width"] // 2, vp["height"] // 2); page.mouse.wheel(0, 300)
            raise
    elif op == "type":
        page.keyboard.type(arg, delay=30)
    elif op == "key":
        page.keyboard.press(arg)
    elif op == "wait":
        page.wait_for_timeout(arg)
    elif op == "eval":
        return {"eval": arg[:80], "r": page.evaluate(arg)}
    elif op in ("shot", "snap"):
        if op == "shot":
            page.wait_for_timeout(350)
        page.screenshot(path=str(od / f"{arg}.png"))
        return {"shot": arg, "url": page.url.replace(base, "")}
    else:
        raise ValueError(f"unknown op {op}")
    return None


def replay(br, base: str, f: Path, od: Path, vp: list[int]) -> dict:
    od.mkdir(parents=True, exist_ok=True)
    steps = json.loads(f.read_text())
    ctx = br.new_context(viewport={"width": int(vp[0]), "height": int(vp[1])})
    page = ctx.new_page()
    page.set_default_timeout(4000)

    log, t0 = [], time.time()
    for i, s in enumerate(steps):
        op, arg = s[0], (s[1] if len(s) == 2 else s[1:] if len(s) > 2 else None)  # ["wheel", dy, x, y] flat form too
        try:
            r = exec_step(page, base, op, arg, od)
            if r is not None:
                log.append({"i": i, **r})
        except Exception as e:  # noqa: BLE001 — keep going: one stale selector must not hide the rest of the script
            log.append({"i": i, "ERR": s, "e": str(e).splitlines()[0][:200]})
    ctx.close()
    rec = {"file": str(f), "dir": od.name, "secs": round(time.time() - t0, 1), "log": log}
    (od / "log.json").write_text(json.dumps(rec, indent=0, default=str))
    return rec


def project(a) -> Path:
    return Path(a.project).resolve() if a.project else find_root()


def cmd_run(a) -> int:
    tree = project(a)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = Path(a.out).resolve() if a.out else tree / "clone" / "evidence" / f"fidpack-{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    files = step_files(a.only.split(",") if a.only else None,
                       a.glob or [str(tree / "clone" / "evidence" / "steps" / "*" / "*.json"),
                                  str(tree / "clone" / "evidence" / "steps" / "*" / "steps" / "*.json")])
    if not files:
        die("no step files matched (pass --glob; a step file is [[op, arg], ...] starting with reset)")
    # deal longest-first (by step count) so workers finish together
    files.sort(key=lambda f: -len(json.loads(f.read_text())))
    buckets: list[list[Path]] = [[] for _ in range(a.workers)]
    loads = [0] * a.workers
    for f in files:
        k = loads.index(min(loads)); buckets[k].append(f); loads[k] += len(json.loads(f.read_text()))
    t0 = time.time()
    with ThreadPoolExecutor(a.workers) as ex:
        futs = [ex.submit(run_worker, tree, a.port + k, b, out) for k, b in enumerate(buckets) if b]
        try:
            recs = [r for fu in futs for r in fu.result()]
        except BenchError as e:
            die(str(e))
    shots = sum(1 for r in recs for e in r["log"] if "shot" in e)
    errs = sum(1 for r in recs for e in r["log"] if "ERR" in e)
    meta = {"tree": str(tree), "files": len(recs), "shots": shots, "step_errors": errs, "secs": round(time.time() - t0)}
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    print(f"RESULT: GREEN — fidpack run: {len(recs)} step files, {shots} shots, {errs} step errors in "
          f"{meta['secs']} s -> {out}")
    return 0


def img_diff(a: Path, b: Path):
    import numpy as np
    from PIL import Image
    x = np.asarray(Image.open(a).convert("RGB"), dtype=np.int16)
    y = np.asarray(Image.open(b).convert("RGB"), dtype=np.int16)
    if x.shape != y.shape:
        return 10**9, None
    m = (np.abs(x - y).max(axis=2) > 8)
    n = int(m.sum())
    if not n:
        return 0, None
    ys, xs = np.nonzero(m)
    return n, [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]


def load_logs(d: Path) -> dict:
    out = {}
    for lj in d.glob("*/log.json"):
        rec = json.loads(lj.read_text())
        out[rec["dir"]] = rec
    return out


def cmd_diff(a) -> int:
    base, new = Path(a.base), Path(a.new)
    noise = Path(a.noise) if a.noise else None
    bl, nl = load_logs(base), load_logs(new)
    if not bl or not nl:
        die(f"no replays in {base if not bl else new} (expected <dir>/log.json from fidpack.py run)")
    rows, evals, errs, missing = [], [], [], []
    noisy = set()
    if noise:  # a second run of the base tree: shots that differ between two runs of one tree are noise
        for png in noise.glob("*/*.png"):
            ref = base / png.parent.name / png.name
            if ref.exists() and img_diff(ref, png)[0]:
                noisy.add(f"{png.parent.name}/{png.name}")
    for d, rec in sorted(nl.items()):
        brec = bl.get(d)
        if not brec:
            continue
        for png in sorted((new / d).glob("*.png")):
            ref = base / d / png.name
            key = f"{d}/{png.name}"
            if not ref.exists():
                missing.append(("new-only", key)); continue
            n, box = img_diff(ref, png)
            if n:
                rows.append((n, key, box, key in noisy))
        bev = {(e["i"]): e.get("r") for e in brec["log"] if "eval" in e}
        for e in rec["log"]:
            if "eval" in e and e["i"] in bev and bev[e["i"]] != e.get("r"):
                evals.append((d, e["i"], e["eval"], bev[e["i"]], e.get("r")))
        berr = {e["i"] for e in brec["log"] if "ERR" in e}
        for e in rec["log"]:
            if "ERR" in e and e["i"] not in berr:
                errs.append((d, e["i"], e["ERR"], e["e"]))
    real = sorted([r for r in rows if not r[3]], reverse=True)
    lines = [f"# FIDPACK diff\nbase {base}\nnew  {new}\nnoise {noise}\n",
             f"## Changed shots ({len(real)} real, {len(rows) - len(real)} in noise set)\n"]
    lines += [f"- {k}  {n} px  bbox {box}" for n, k, box, _ in real]
    lines += [f"\n## New step errors ({len(errs)})\n"] + [f"- {d} step {i} {s}: {e}" for d, i, s, e in errs]
    lines += [f"\n## Eval changes ({len(evals)})\n"] + [f"- {d} step {i} `{js}`: {b!r} -> {n!r}"[:400] for d, i, js, b, n in evals]
    lines += [f"\n## Shots only in new ({len(missing)})\n"] + [f"- {k}" for _, k in missing]
    (new / "REPORT.md").write_text("\n".join(lines) + "\n")
    summary = (f"fidpack diff: {len(real)} changed shots ({len(rows) - len(real)} noise), {len(errs)} new step errors, "
               f"{len(evals)} eval changes -> {new / 'REPORT.md'}")
    red = real or errs or evals
    print(f"RESULT: {'RED' if red else 'GREEN'} — {summary}")
    return 1 if red else 0


def cmd_serve(a) -> int:
    tree = project(a)
    if port_busy(a.port):
        die(f"port {a.port} already has a listener: refusing")
    os.chdir(tree)
    argv = server_argv(tree, a.port)
    os.execvp(argv[0], argv)  # same PID as the caller's background job, so it can be checked and killed by PID


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="replay step files against one tree")
    r.add_argument("--project", help="tree to serve (default: the clone project above the cwd)")
    r.add_argument("--out", help="output dir (default <project>/clone/evidence/fidpack-<utc>)")
    r.add_argument("--workers", type=int, default=4); r.add_argument("--port", type=int, default=4950)
    r.add_argument("--only", help="comma-separated audit names")
    r.add_argument("--glob", action="append", help="step-file glob(s), comma-separated, repeatable "
                   "(default <project>/clone/evidence/steps/*/*.json and steps/*/steps/*.json)")
    d = sub.add_parser("diff", help="compare two runs"); d.add_argument("--base", required=True)
    d.add_argument("--new", required=True); d.add_argument("--noise", help="a second run of the base tree")
    s = sub.add_parser("serve", help="exec the project's server on --port")
    s.add_argument("--project"); s.add_argument("--port", type=int, required=True)
    a = ap.parse_args()
    try:
        return {"run": cmd_run, "diff": cmd_diff, "serve": cmd_serve}[a.cmd](a)
    except BenchError as e:
        die(str(e))
        return 2


if __name__ == "__main__":
    sys.exit(main())
