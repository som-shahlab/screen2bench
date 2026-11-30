"""Planted-bug tests for the check scripts (sweep_controls, walk_golden, check_env).

Each integration test serves a copy of the defect zoo (tests/fixtures/zoo, never modified) on a free port,
runs the real script from a temporary clone project, and kills only its own server PID.

    python3 -m pytest -q tests/test_check_scripts.py
"""
from __future__ import annotations

import contextlib
import copy
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
S = HERE.parent / "bench-clone" / "skills" / "validate-benchmark" / "scripts"
ZOO = HERE / "fixtures" / "zoo"  # the defect zoo app
DEV = HERE / "fixtures" / "zoo-clone"  # its clone config and tasks
sys.path.insert(0, str(S))

import sweep_controls  # noqa: E402
import walk_golden  # noqa: E402
from bench_common import evaluate, task_modes  # noqa: E402
from timing_budget import SLACK  # noqa: E402

needs_zoo = pytest.mark.skipif(not (ZOO / "server.py").exists() or not DEV.exists(), reason="zoo fixture missing")


# ---------------------------------------------------------------- fixtures
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def zoo_copy(tmp: Path, patches: dict[str, list[tuple[str, str]]] | None = None) -> Path:
    """A copy of the zoo with exact-string patches applied ({relative file: [(old, new), ...]})."""
    dst = tmp / "zoo"
    shutil.copytree(ZOO, dst, ignore=shutil.ignore_patterns("__pycache__", "clone", "fixtures"))
    for rel, reps in (patches or {}).items():
        p = dst / rel
        text = p.read_text()
        for old, new in reps:
            assert text.count(old) == 1, f"patch anchor not unique in {rel}: {old!r}"
            text = text.replace(old, new)
        p.write_text(text)
    return dst


@contextlib.contextmanager
def serve(zoo: Path, defects: str = "", env: dict | None = None):
    port = _free_port()
    proc = subprocess.Popen([sys.executable, str(zoo / "server.py"), "--port", str(port), "--defects", defects],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, **(env or {})})
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base + "/__bench/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("zoo server did not start")
        yield base
    finally:
        proc.kill()  # our own PID only
        proc.wait()


def dev_task(tid: str) -> dict:
    return json.loads((DEV / "tasks" / f"{tid}.json").read_text())


def project(tmp: Path, tasks: list[dict], **cfg) -> Path:
    root = tmp / "proj"
    (root / "clone" / "tasks").mkdir(parents=True)
    conf = {**json.loads((DEV / "config.json").read_text()), **cfg}
    (root / "clone" / "config.json").write_text(json.dumps(conf))
    for t in tasks:
        (root / "clone" / "tasks" / f"{t['id']}.json").write_text(json.dumps(t))
    return root


def run(script: str, root: Path, base: str, *args: str, timeout: int = 300) -> tuple[int, str]:
    env = dict(os.environ)
    p = subprocess.run([sys.executable, str(S / script), "--base-url", base, *args], cwd=root,
                       capture_output=True, text=True, timeout=timeout, env=env)
    return p.returncode, p.stdout + p.stderr


def result(out: str) -> str:
    return next(line for line in out.splitlines() if line.startswith("RESULT:"))


# ---------------------------------------------------------------- unit: offline wrong-answer states


def test_stub_pattern_matches_not_included():
    assert sweep_controls.STUB_RE.search("This module is not included in your plan")
    assert sweep_controls.STUB_RE.search("You do not have rights to this feature")


def test_settle_cap_from_latency(monkeypatch):
    class _Fake(sweep_controls.Sweep):
        def __init__(self, cfg):  # only the settle-cap lines of the real __init__
            lat = cfg.get("latency_ms")
            self.wait_s = float(lat) / 1000 if lat else sweep_controls.WAIT_S
    assert _Fake({}).wait_s == 1.5
    assert _Fake({"latency_ms": 2500}).wait_s == 2.5
    src = (S / "sweep_controls.py").read_text()
    assert 'self.wait_s = float(lat) / 1000 if lat else WAIT_S' in src  # the fake mirrors the real line


def test_settle_does_not_wait_on_an_unread_fetch_body():
    """A page that fetches and never reads the body (a loading overlay: fetch('/api/wait').then(done)) gets a
    response but no requestfinished from Chromium (seen with a JSON response); walk_golden's and run_episode's settle
    must still return after the overlay, not at their 4 s / 5 s caps."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading

    page_html = (b"<button onclick=\"fetch('/wait').then(() => document.body.dataset.done = 1)\">Go</button>"
                 b"<button onclick=\"fetch('/stream').then((r) => r.text()).then((t) => document.body.dataset.got = t)\">"
                 b"Stream</button>")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/stream":  # headers now, the body (no Content-Length) 1.2 s later, like a streamed render
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.flush()
                time.sleep(1.2)
                self.wfile.write(b"streamed")
                return
            body = b'{"ok": true}' if self.path == "/wait" else page_html
            if self.path == "/wait":
                time.sleep(0.3)
            self.send_response(200)
            self.send_header("Content-Type", "application/json" if self.path == "/wait" else "text/html")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    pw, browser = walk_golden.open_browser()
    try:
        page = walk_golden.new_page(browser, {"viewport": [400, 200]})
        page.goto(f"http://127.0.0.1:{srv.server_address[1]}/")
        t0 = time.monotonic()
        assert walk_golden.do_step(page, {"click": "Go"}, {"zoom": 1, "min_target_px": 16})["ok"]
        took = time.monotonic() - t0
        assert page.get_attribute("body", "data-done") == "1" and took < 2.5 * SLACK, f"step took {took:.2f}s"
        import run_episode  # the agent harness waits on the same tracker before each screenshot
        page.evaluate("document.body.dataset.done = ''; document.querySelector('button').click()")
        t0 = time.monotonic()
        run_episode.settle(page, page._inflight)
        took = time.monotonic() - t0
        assert page.get_attribute("body", "data-done") == "1" and took < 2.5 * SLACK, f"episode settle took {took:.2f}s"
        # a body streamed after its headers is waited for (leaving at the response read the page before the result)
        assert walk_golden.do_step(page, {"click": "Stream"}, {"zoom": 1, "min_target_px": 16})["ok"]
        assert page.get_attribute("body", "data-got") == "streamed"
    finally:
        browser.close()
        pw.stop()
        srv.shutdown()


def test_key_step_waits_for_a_late_animated_scroll():
    """Chromium animates a keyboard scroll, and under background CPU priority it started ~230 ms after the key
    (calendar/bank builds: the next link was measured off-screen on every task). Here End starts a smooth scroll
    after 250 ms; the step must return with the page at the bottom, so the next control is measured where it is."""
    pw, browser = walk_golden.open_browser()
    try:
        page = walk_golden.new_page(browser, {"viewport": [400, 200]})
        page.set_content("<div style='height:3000px'></div><a href='#x'>Bottom</a><script>addEventListener('keydown', "
                         "(e) => { if (e.key === 'End') { e.preventDefault(); setTimeout(() => scrollTo({top: 1e5, "
                         "behavior: 'smooth'}), 250); } });</script>")
        assert walk_golden.do_step(page, {"key": "End"}, {"zoom": 1, "min_target_px": 16})["ok"]
        assert page.evaluate("scrollY + innerHeight >= document.documentElement.scrollHeight - 1"), page.evaluate("scrollY")
        assert walk_golden.do_step(page, {"click": "Bottom", "role": "link"}, {"zoom": 1, "min_target_px": 16})["ok"]
    finally:
        browser.close()
        pw.stop()


# ---------------------------------------------------------------- walk_golden: planted eval holes


# ---------------------------------------------------------------- offline: wrong values, formats, counterexamples


def test_record_rekeyed_into_a_mirrored_per_parent_list_is_no_flag():
    # each record has its own list; this task adds to A's, another task to B's. B's addition re-keyed lands in a
    # list of the same shape (recs[*].faxes) this task already adds to: a superset (WARN), not a forbidden action
    floor = {"recs": [{"id": "A", "faxes": []}, {"id": "B", "faxes": []}]}
    mine, other = copy.deepcopy(floor), copy.deepcopy(floor)
    mine["recs"][0]["faxes"].append({"rec": "A", "to": "555-0101"})
    other["recs"][1]["faxes"].append({"rec": "B", "to": "555-0102"})
    t = {"id": "t", "evals": [{"type": "jmespath", "query": "recs[?id=='A'] | [0].faxes",
                               "expected_value": [{"rec": "A", "to": "555-0101"}]}]}
    assert evaluate(t, mine)["score"] == 1.0
    assert not [d for k, d, st in walk_golden.other_record_states(t, floor, mine, {"o": (floor, other)})
                if "added here too" in d and evaluate(t, st)["score"] == 1.0]


def test_task_modes(tmp_path):
    ev = [{"type": "jmespath", "query": "a", "expected_value": 1}]
    (tmp_path / "in" / "sub").mkdir(parents=True)
    (tmp_path / "in" / "sub" / "p.json").write_text(json.dumps({"id": "p", "goal": "g", "evals": ev}))
    (tmp_path / "in" / "q.json").write_text(json.dumps({"id": "q", "goal": "g"}))
    tasks = [{"id": i, "origin": "port", "evals": ev} for i in ("p", "q", "r")] + [{"id": "c", "evals": ev},
             {"id": "p2", "origin": "port", "evals": ev + ev}]
    (tmp_path / "in" / "p2.json").write_text(json.dumps({"id": "p2", "evals": ev}))
    m = task_modes(tmp_path, {"task_source": "in"}, tasks)
    assert m["p"][0] and not any(m[i][0] for i in ("q", "r", "c", "p2")), m
    assert "inferred authored: no input evals" in m["q"][1] and "no input task" in m["r"][1] and "differ" in m["p2"][1]
    assert m["c"][1] == ""  # declared create, nothing to report
    assert not task_modes(tmp_path, {}, tasks)["p"][0]  # no task_source: nothing is proven
    # a build-level "mode": "port" over goals-only inputs is authored; equal input evals are a port whatever is declared
    m = task_modes(tmp_path, {"task_source": "in", "mode": "port"}, [{"id": "q", "evals": ev}, {"id": "p", "evals": ev}])
    assert m["q"] == (False, "mode declared port, inferred authored: no input evals in q.json") and m["p"][0]


def test_tasks_touched():
    tasks = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
    served = {"a": ["/assets/app.js", "/assets/orders.js"], "b": ["/assets/app.js", "/assets/fax.js"], "c": []}
    tt = walk_golden.tasks_touched
    assert tt(["app/screens/fax.js", "NOTES.md", "clone/NOW.md"], tasks, served)[0] == {"b"}
    assert tt(["clone/tasks/a.json"], tasks, served)[0] == {"a"}
    assert tt(["app/app.js"], tasks, served)[0] == {"a", "b"}
    ids, why = tt(["server.py"], tasks, served)  # requested by no walk: unsure, all
    assert ids == {"a", "b", "c"} and "unsure" in why
    assert tt(["clone/config.json"], tasks, served)[0] == {"a", "b", "c"}
    assert tt([], tasks, {"a": []})[0] == {"b", "c"}  # never walked: re-walked


# ---------------------------------------------------------------- sweep_controls: task-start states
TASK_START_PATCH = {
    "server.py": [("                    store.reset(int(body.get(\"seed\", 0)))\n",
                   "                    store.reset(int(body.get(\"seed\", 0)))\n"
                   "                    store.state[\"task_id\"] = body.get(\"task_id\")\n")],
    # a dead control that only renders once the app was reset for a task
    "app/app.js": [("    <h1>Worklist</h1>\n",
                    "    <h1>Worklist</h1>${state.task_id ? '<button type=\"button\" id=\"btn-dismiss\">Dismiss</button>' : ''}\n")],
}


def test_sweep_task_start_catches_silent_control(tmp_path):
    zoo = zoo_copy(tmp_path, TASK_START_PATCH)
    root = project(tmp_path, [dev_task("zoo-easy-1"), dev_task("zoo-easy-2")])
    with serve(zoo) as base:
        rc0, out0 = run("sweep_controls.py", root, base, "--route", "/")
        rc1, out1 = run("sweep_controls.py", root, base, "--task-start", "zoo-easy-1", "--task-start", "zoo-easy-2")
        rc2, out2 = run("sweep_controls.py", root, base, "--task-start", "zoo-easy-1", "--control", "Dismiss")
    assert rc0 == 0 and "Dismiss" not in out0, out0  # the default sweep never sees it
    assert rc1 == 1 and "RED / [task zoo-easy-1] [clean] 'Dismiss' SILENT" in out1, out1
    # both tasks start at / with seed 7 and show the same controls: the second state is swept once, not twice
    assert "start states: 1 swept, 1 skipped as duplicates" in out1, out1
    checks = [line for line in out2.splitlines() if line.startswith("clean ")]
    assert rc2 == 1 and len(checks) == 1 and "Dismiss" in checks[0], out2


# ---------------------------------------------------------------- sweep_controls: dead zones in a field's box
# A lab build: the header search's painted ⌕ cap sat beside its input and a click on it neither focused nor kept
# focus; a GUI agent clicked it 20 times in one episode. Here one cap is dead (a span) and one is live (a <label>).
FIELD_PAGE = """<!doctype html><html><head><style>
  .box { display: inline-flex; align-items: center; height: 24px; margin: 40px; }
  .cap { width: 32px; height: 24px; background: #3aa0e8; color: #fff; text-align: center; }
  input { width: 120px; height: 20px; border: 1px solid #888; }
</style></head><body>
  <span class="box"><span class="cap" aria-hidden="true">&#8981;</span><input id="dead" aria-label="Dead"></span>
  <label class="box"><span class="cap" aria-hidden="true">&#8981;</span><input id="live" aria-label="Live"></label>
  <div style="display:flex;flex-direction:column;border-bottom:1px solid #ccc;width:300px">
    <textarea aria-label="Notes" style="margin:0 6px 6px;border:1px solid #888"></textarea></div>
  <div style="background:#fff;padding:10px 14px;width:274px">
    <textarea aria-label="Comments" style="width:270px;border:1px solid #888"></textarea></div>
</body></html>"""
PAGE_SERVER = """import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
PAGE = open(sys.argv[2], "rb").read()
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def _send(self, body, ctype="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path == "/__bench/health":
            return self._send(b'{"app": "page"}')
        if self.path == "/__bench/state":
            return self._send(b"{}")
        self._send(PAGE, "text/html")
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self._send(b'{"ok": true}')
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""


def sweep_page(tmp_path: Path, html: str, tasks: tuple = (), args: tuple = ("--route", "/"),
               server: str = PAGE_SERVER) -> tuple[int, str]:
    """Serve one static page on a free port and sweep it (route / by default)."""
    (tmp_path / "server.py").write_text(server)
    (tmp_path / "page.html").write_text(html)
    port = _free_port()
    proc = subprocess.Popen([sys.executable, str(tmp_path / "server.py"), str(port), str(tmp_path / "page.html")])
    base = f"http://127.0.0.1:{port}"
    root = tmp_path / "proj"
    (root / "clone" / "tasks").mkdir(parents=True)
    (root / "clone" / "config.json").write_text(json.dumps({"base_url": base, "routes": ["/"]}))
    for t in tasks:
        (root / "clone" / "tasks" / f"{t['id']}.json").write_text(json.dumps(t))
    try:
        for _ in range(100):
            with contextlib.suppress(OSError):
                urllib.request.urlopen(base + "/__bench/health", timeout=1)
                break
            time.sleep(0.1)
        return run("sweep_controls.py", root, base, *args)
    finally:
        proc.kill()  # our own PID only
        proc.wait()


def test_sweep_field_dead_zone(tmp_path):
    rc, out = sweep_page(tmp_path, FIELD_PAGE)
    assert rc == 1, out
    assert "RED / [clean] 'Dead' DEAD #dead not focused by a click in its box at left " in out, out
    assert "<span id='' class='cap'>" in out, out
    assert "clean         ANSWERED  Live  (focus; #live box: 1 point(s) focus)" in out, out
    # A held-out lab build's Case Results: a bordered textarea in a section ruled off by a bottom border; the section's padding
    # beside it is not the field's box
    assert "clean         ANSWERED  Notes  (focus)" in out, out
    # A held-out coding build's Notes dialog: a bordered textarea in a filled dialog body; the body's padding is not
    # the field's box either
    assert "clean         ANSWERED  Comments  (focus)" in out, out
    assert "RESULT: RED — 1 problem(s)" in result(out), out


# waypoint states: a toast an earlier step left (removed by a timer) must not vanish during the next check, and the
# caret-hiding screenshot must not leave style="" on every input, or clicks that change nothing read as ANSWERED or as
# "DOM changed but nothing visible". Here: a toast on load, an input, a tab selected by its class alone, and a dead button.
NOOP_PAGE = """<!doctype html><html><head><style>.sel, .cb-row-on, .cb-land { background: #acf; }</style></head><body>
  <div id="pane"></div>
  <button>Dead</button>
  <button class="row on" style="background:#acf">Note 1</button>
  <button class="on" aria-pressed="true">Mute</button>
  <button>Refresh</button> <button>Select All</button> <button aria-label="Run category search">Q</button>
  <button onclick="history.pushState({}, '', location.pathname)">Case Inquiry</button>
  <button onclick="history.pushState({}, '', '/other')">Other Screen</button>
  <div class="cb-row cb-row-on cb-land"><span class="cb-codecol"><a class="cb-tcode" href="#">Other fracture</a></span></div>
  <div class="cb-row"><span class="cb-codecol"><a class="cb-tcode" href="#">Unspecified fracture</a></span></div>
  <div id="toast" style="padding:20px;background:#333;color:#fff">Saved</div>
  <script>  // every click re-renders the pane, input included (B2's notes screen): fresh inputs carry no caret style=""
    const render = (sel) => {
      pane.innerHTML = '<input aria-label="Search">' + ['Tab A', 'Tab B'].map((t) =>
        `<button class="tab${t === sel ? ' sel' : ''}">${t}</button>`).join('');
      pane.querySelectorAll('.tab').forEach((b) => b.onclick = () => render(b.textContent));
    };
    render('Tab A');
    // a held-out coding build: a code link inside a row selects that row; in the selected row it only drops "cb-land"
    document.querySelectorAll('.cb-row').forEach((r) => r.onclick = (e) => { e.preventDefault();
      document.querySelectorAll('.cb-row-on').forEach((o) => o.classList.remove('cb-row-on', 'cb-land'));
      r.classList.add('cb-row-on');
    });
    setTimeout(() => document.getElementById('toast').remove(), 1200);
  </script>
</body></html>"""


def test_sweep_noop_click_is_not_masked_by_a_toast_or_the_caret(tmp_path):
    rc, out = sweep_page(tmp_path, NOOP_PAGE)
    assert "clean         SELF      Tab A  (already selected)" in out, out
    assert "clean         ANSWERED  Tab B" in out, out
    assert "RED / [clean] 'Dead' SILENT no change" in out, out
    assert "clean         SELF      Note 1  (already selected)" in out, out  # a selected note row: class "on"
    assert "RED / [clean] 'Mute' SILENT no change" in out, out  # a pressed toggle must change something
    assert "clean         SELF      Other fracture  (already selected)" in out, out  # class "cb-row-on", DOM-only change
    assert "clean         ANSWERED  Unspecified fracture" in out, out
    # A held-out lab build: Refresh on unchanged data, Select All with all selected, an empty search: a working
    # one changes nothing either, so no change there is a WARN, not a RED
    for done in ("Refresh", "Select All", "Run category search"):
        assert f"clean         WARN      {done}  (no change: fine only if there was nothing to " in out, out
    # The held-out lab build: an activity button navigates to its own screen, already open (pushState to the same URL): SELF,
    # as a link to the current page is; a push elsewhere is not
    assert "clean         SELF      Case Inquiry  (opens the screen already shown)" in out, out
    assert "clean         ANSWERED  Other Screen  (url)" in out, out
    assert rc == 1 and "RESULT: RED — 2 problem(s)" in result(out), out


# A build's task: step 13 opens the modal New Fax dialog, step 14 fills its To field. The waypoint after step 14 marked
# the page before that step only, so the still-open dialog was not "the overlay" and the page controls under its shade
# were swept: 4 false COVERED REDs. Here the fill also reveals a page control behind the shade.
MODAL_PAGE = """<!doctype html><html><body>
  <button id="new">New Fax</button> <button id="other">Other</button> <span id="pend"></span>
  <script>
    other.onclick = () => { other.textContent = 'Other (clicked)'; };
    document.getElementById('new').onclick = () => {
      document.body.insertAdjacentHTML('beforeend', '<div id="shade" style="position:fixed;inset:0;background:rgba(0,0,0,.4);z-index:5"></div>' +
        '<div id="dlg" role="dialog" aria-modal="true" aria-label="New Fax" style="position:fixed;top:120px;left:120px;' +
        'width:360px;height:160px;padding:16px;background:#fff;z-index:6"><input aria-label="To"> <button id="close">Close</button></div>');
      const to = document.querySelector('[aria-label=To]');
      to.oninput = () => {
        if (pend.firstChild) return;
        pend.innerHTML = '<button>Pending</button>';
        to.insertAdjacentHTML('afterend', ' <button id="clear">Clear</button>');
        document.getElementById('clear').onclick = () => { to.value = ''; to.style.background = '#fe8'; };
      };
      document.getElementById('close').onclick = () => { dlg.remove(); shade.remove(); };
    };
  </script>
</body></html>"""
MODAL_TASK = {"id": "modal-1", "goal": "Fax it.", "start": "/", "seed": 0, "tier": "easy", "max_steps": 5,
              "golden": [{"click": "New Fax", "role": "button"}, {"click": "To", "role": "textbox"},
                         {"fill": "To", "text": "555-0100"}]}


def test_sweep_waypoint_keeps_a_modal_an_earlier_step_opened(tmp_path):
    rc, out = sweep_page(tmp_path, MODAL_PAGE, (MODAL_TASK,), ("--task-start", "modal-1"))
    assert "[task modal-1 step 3]" in out and "Clear" in out, out  # the waypoint after the fill was swept
    assert "COVERED" not in out and "Pending" not in out, out  # in the dialog, not the page under its shade
    assert rc == 0, out


# Each case below was reproduced on a test page before the fix.
def test_timer_wait_skips_pollers_but_not_a_toast_armed_again_by_a_click():
    """A poller that re-arms after an await (outside its timer callback) is not waited for on every check; a toast
    armed again by the next click is; clearInterval on a timeout id (ids are shared) forgets it."""
    import sweep_controls
    pw, browser = walk_golden.open_browser()
    try:
        ctx = browser.new_context()
        ctx.add_init_script(sweep_controls.TIMERS_JS)
        page = ctx.new_page()  # served, not set_content: document.open() drops the window's input listeners
        page.route("http://t.test/", lambda r: r.fulfill(content_type="text/html", body="""<button id="b"
          onclick="setTimeout(() => {}, 3000)">Toast</button><script>
          async function poll() { await null; setTimeout(poll, 400); } setTimeout(poll, 400);
          const t = setTimeout(() => {}, 5000); clearInterval(t);</script>"""))
        page.goto("http://t.test/")
        pending = "() => [...window.__bcTimers.values()].filter((t) => t > performance.now()).length"
        page.wait_for_timeout(1500)  # the poller fired and re-armed 3 times
        assert page.evaluate(pending) == 0
        page.click("#b")
        page.wait_for_timeout(3100)
        page.click("#b")  # the same toast code again, after a click: waited for
        assert page.evaluate(pending) == 1
    finally:
        browser.close()
        pw.stop()


MARK_PAGE = """<!doctype html><html><head><style>.on, .active { background: #acf; }</style></head><body>
  <div><button class="chip on">Chip A</button> <button class="chip on">Chip B</button></div>
  <ul role="listbox" aria-label="Suggestions"><li role="option" class="active" tabindex="0">Opt 1</li></ul>
  <div><button class="row on">Note 1</button> <button class="row">Note 2</button></div>
  <script>document.querySelectorAll('.row').forEach((b) => b.onclick = () =>
    document.querySelectorAll('.row').forEach((r) => r.classList.toggle('on', r === b)));</script>
</body></html>"""


def test_sweep_marked_is_one_of_a_set_not_a_chip_or_option(tmp_path):
    rc, out = sweep_page(tmp_path, MARK_PAGE)
    assert "clean         SELF      Note 1  (already selected)" in out, out
    for dead in ("Chip A", "Chip B", "Opt 1"):  # two marked chips; an option's "active" is a keyboard highlight
        assert f"RED / [clean] '{dead}' SILENT no change" in out, out
    assert rc == 1 and "RESULT: RED — 3 problem(s)" in result(out), out


# A held-out coding build: View > Text Display Size kept its pick in localStorage, which the server reset does not
# clear, so after the check of one size every later check looked for a "✓ Medium" that now read "Medium" (ERROR on
# all 17 routes); its Preferences checkboxes are 13 px inside a <label>, whose whole text is the click target; and a
# codebook link wrapped onto two lines read COVERED, as its box's centre falls between the two pieces.
PREFS_PAGE = """<!doctype html><html><head><meta charset="utf-8"></head><body><div id="bar"></div><span id="out"></span>
  <label><input type="checkbox"> Keyword Recognition</label> <input type="checkbox" aria-label="Bare">
  <p style="width:200px;font:16px monospace">aaaaaaaaaaaaa <a href="#" onclick="out.textContent='wrapped'; return false">Alpha Beta</a>
    bbb</p>
  <script>
  const draw = () => { const m = localStorage.getItem('m') || 'A';
    bar.innerHTML = ['B', 'A'].map((v) => `<button data-v="${v}">${v === m ? '✓ ' : ''}Mode ${v}</button>`).join(' ');
    bar.querySelectorAll('button').forEach((b) => b.onclick = () => {
      localStorage.setItem('m', b.dataset.v); out.textContent = 'set ' + b.dataset.v; draw(); }); };
  draw();
  </script></body></html>"""


def test_sweep_checks_start_with_no_storage_and_target_a_label_or_wrapped_link(tmp_path):
    rc, out = sweep_page(tmp_path, PREFS_PAGE)
    for live in ("Mode B", "✓ Mode A", "Keyword Recognition", "Alpha Beta"):
        assert f"clean         ANSWERED  {live}" in out, out
    assert "RED / [clean] 'Bare' SMALL 13x13 screen px < 16" in out, out
    assert rc == 1 and "RESULT: RED — 1 problem(s)" in result(out), out


WAY_PAGE = """<!doctype html><html><body><script>
  const two = location.pathname === '/two';
  document.body.innerHTML = two ? '<h1>Two</button></h1><button id="x">Mark two</button>'
    : '<a href="/two">Next page</a> <button id="a">Archive</button> <input aria-label="Name"> <span id="out"></span>' +
      '<aside role="dialog" aria-label="Drawer" style="position:fixed;top:0;right:0;width:200px;height:100%;' +
      'transform:translateX(100%);background:#eee;z-index:9"><button>Close drawer</button></aside>';
  if (two) x.onclick = () => { x.textContent = 'Marked'; };
  else {
    a.onclick = () => { out.innerHTML = '<span id="snack">Archived <button id="u">Undo</button></span>';
      setTimeout(() => snack.remove(), 1500); };
    document.querySelector('input').oninput = () => { if (!document.getElementById('s')) {
      out.insertAdjacentHTML('afterend', '<button id="s">Save</button>'); s.onclick = () => { s.textContent = 'Saved'; }; } };
  }
</script></body></html>"""


def test_sweep_waypoints_survive_a_page_load_a_toast_and_a_closed_drawer(tmp_path):
    """Three review cases in one replay: a closed off-screen drawer is not taken for an open modal (the page's new
    Save button is swept, not hidden behind it); a timer-removed Undo is not listed then missed; a last step that loads
    a new document does not crash the overlay lookup."""
    tasks = ({"id": "w-1", "goal": "g", "start": "/", "seed": 0, "tier": "easy", "max_steps": 5,
              "golden": [{"click": "Name", "role": "textbox"}, {"fill": "Name", "text": "x"}]},
             {"id": "w-2", "goal": "g", "start": "/", "seed": 0, "tier": "easy", "max_steps": 5,
              "golden": [{"click": "Archive", "role": "button"}]},
             {"id": "w-3", "goal": "g", "start": "/", "seed": 0, "tier": "easy", "max_steps": 5,
              "golden": [{"click": "Next page", "role": "link"}]})
    rc, out = sweep_page(tmp_path, WAY_PAGE, tasks, ("--task-start", "w-1", "--task-start", "w-2", "--task-start", "w-3"))
    assert "[task w-1 step 2]" in out and "ANSWERED  Save" in out, out
    assert "[task w-3 step 1]" in out and "Mark two" in out, out
    assert "control not found" not in out and "TypeError" not in out and "Undo" not in out, out


# ---------------------------------------------------------------- check_env: load budget
DELAY_PATCH = {"server.py": [(
    "            if path.startswith(\"/assets/\") and path[8:] in ASSETS:\n",
    "            if path == \"/assets/app.js\" and int(os.environ.get(\"ZOO_DELAY_MS\", 0)) and \\\n"
    "                    _DELAYS[0] < int(os.environ.get(\"ZOO_DELAY_TIMES\", 10 ** 6)):\n"
    "                _DELAYS[0] += 1\n"
    "                time.sleep(int(os.environ[\"ZOO_DELAY_MS\"]) / 1000)\n"
    "            if path.startswith(\"/assets/\") and path[8:] in ASSETS:\n"),
    ("_BLOCK_JS = ", "_DELAYS = [0]\n_BLOCK_JS = ")]}


def test_check_env_load_budget(tmp_path):
    zoo = zoo_copy(tmp_path, DELAY_PATCH)
    root = project(tmp_path, [dev_task("zoo-easy-1")], debug_params=[], load_budget_ms=2000)
    info = project(tmp_path / "info", [dev_task("zoo-easy-1")], debug_params=[])
    with serve(zoo, env={"ZOO_DELAY_MS": "3000"}) as base:
        rc, out = run("check_env.py", root, base, "--route", "/")
        rc_i, out_i = run("check_env.py", info, base, "--route", "/")
    assert rc == 1 and "RED route /: load over budget 2000 ms on re-check alone" in out, out
    assert rc_i == 0 and "route /: load cold" in out_i and "(info)" in out_i, out_i  # no budget: info only
    with serve(zoo, env={"ZOO_DELAY_MS": "3000", "ZOO_DELAY_TIMES": "1"}) as base:  # one slow load = noise
        rc_n, out_n = run("check_env.py", root, base, "--route", "/")
    assert "over budget 2000 ms; re-checked alone at the end" in out_n, out_n
    assert rc_n == 0 and "re-check alone: " in out_n and "(within budget 2000 ms)" in out_n, out_n
    assert "first loads within 2000 ms" in result(out_n), out_n


# ---------------------------------------------------------------- check_env: the reset check must fire
@needs_zoo
@pytest.mark.parametrize("defect, want", [
    ("wallclock", "RED state hash differs across starts"),  # reset stores time.time(): two resets differ
    ("seed_leak", "(reset leaks the previous episode)"),  # reset keeps the walked episode's fax log and notes
    ("", None),  # the clean zoo passes
])
def test_check_env_reset_fires(tmp_path, defect, want):
    root = project(tmp_path, [dev_task("zoo-easy-1")], debug_params=[])
    with serve(zoo_copy(tmp_path), defect) as base:
        rc, out = run("check_env.py", root, base)
    if want:
        assert rc == 1 and want in out, out
    else:
        assert rc == 0 and "RESULT: GREEN" in out, out


def test_check_env_source_scan_flags_clock_and_randomness_not_comments(tmp_path):
    import check_env
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "a.js").write_text("// Math.random() in a comment\n/* Date.now() */\nconst id = Math.random();\n"
                                           "const url = 'https://x.test/a'; // ok\n")
    (tmp_path / "app" / "b.py").write_text("# time.time() in a comment\nstamp = time.time()\n")
    hits = check_env.scan_sources(tmp_path, ["app/*.js", "app/*.py"])
    assert [h.split(": ")[0] for h in hits] == ["app/a.js:3", "app/b.py:2"], hits


# ---------------------------------------------------------------- CSS zoom: both Chromium zoom models
# Chromium < 128 reports getBoundingClientRect in unzoomed layout px; >= 128 (standardized CSS zoom) reports zoomed
# px. elementFromPoint and mouse clicks use screen px in both. Mixing the models (one for the click, the other for the
# hit test) makes a clean app at zoom 0.711 RED on either browser (COVERED / SILENT / too small).


# ---------------------------------------------------------------- sweep_controls: a start state that crashes
# A lab build: an opener missing on re-open raised RuntimeError and the sweep died with a traceback and no RESULT
# line (the CI summary showed a blank sweep). Now that start state is an ERROR row and the other routes are swept.
def test_sweep_crashed_start_state_is_a_red_row(tmp_path):
    server = PAGE_SERVER.replace('    def do_GET(self):\n', '    def do_GET(self):\n'
                                 '        if self.path.startswith("/boom"):\n'
                                 '            self.close_connection = True\n'
                                 '            return\n', 1)
    assert "/boom" in server
    (tmp_path / "server.py").write_text(server)
    (tmp_path / "page.html").write_text(FIELD_PAGE)
    port = _free_port()
    proc = subprocess.Popen([sys.executable, str(tmp_path / "server.py"), str(port), str(tmp_path / "page.html")])
    base = f"http://127.0.0.1:{port}"
    root = tmp_path / "proj"
    (root / "clone" / "tasks").mkdir(parents=True)
    (root / "clone" / "config.json").write_text(json.dumps({"base_url": base, "routes": ["/boom", "/"]}))
    try:
        for _ in range(100):
            with contextlib.suppress(OSError):
                urllib.request.urlopen(base + "/__bench/health", timeout=1)
                break
            time.sleep(0.1)
        rc, out = run("sweep_controls.py", root, base)
    finally:
        proc.kill()  # our own PID only
        proc.wait()
    assert rc == 1 and result(out).startswith("RESULT: RED"), out
    assert "RED /boom [sweep] '(start state)' ERROR " in out, out
    assert "clean         ANSWERED  Live  (focus" in out, out  # the next route was still swept


# A loaded machine painted a control after the check's setup had settled: "control not found after setup" (ERROR) for a
# control the listing had found. Here every load after the first paints the button after a 1.5 s request.
LATE_SERVER = PAGE_SERVER.replace("import json, sys", "import json, sys, time").replace(
    'self._send(PAGE, "text/html")', 'H.n = getattr(H, "n", 0) + (self.path == "/"); time.sleep(1.5 * (self.path == "/slow")); '
    'self._send(PAGE.replace(b"__N__", str(H.n).encode()), "text/html")')
LATE_PAGE = """<!doctype html><html><body><div id="out"></div><script>
  const paint = () => { out.innerHTML = '<button onclick="this.textContent = \\'Late (done)\\'">Late</button>'; };
  if (__N__ === 1) paint(); else fetch('/slow').then(paint);
</script></body></html>"""


def test_sweep_waits_for_a_control_that_paints_late_after_setup(tmp_path):
    rc, out = sweep_page(tmp_path, LATE_PAGE, server=LATE_SERVER)
    assert "clean         ANSWERED  Late" in out and "not found after setup" not in out, out


# A list in a scrolling panel: a row below the panel's fold is inside the window but clipped by the panel, so the
# click point hit the panel (false COVERED). An agent scrolls the panel; the sweep scrolls it into view the same way.
CLIP_PAGE = """<!doctype html><html><body>
  <div id="list" style="height:120px;overflow:auto;border:1px solid #888">
    <div style="height:400px">Rows</div><button onclick="this.textContent = 'Row 9 (open)'">Row 9</button></div>
</body></html>"""
# A modal open on load (a session notice) covers the page: only its controls can be clicked, as for a waypoint whose
# step left a modal open
MODAL_ON_LOAD = """<!doctype html><html><body>
  <button onclick="this.textContent = 'Under (clicked)'">Under</button>
  <div style="position:fixed;inset:0;background:rgba(0,0,0,.4);z-index:5"></div>
  <div role="dialog" aria-modal="true" aria-label="Notice" style="position:fixed;top:100px;left:100px;width:300px;
    height:120px;padding:16px;background:#fff;z-index:6"><button onclick="this.textContent = 'Details (shown)'">Details</button></div>
</body></html>"""


DOCKED_PANEL = """<!doctype html><html><body>
  <button onclick="this.textContent = 'Page (clicked)'">Page</button>
  <aside role="dialog" aria-label="Help" style="position:fixed;right:0;top:0;width:200px;height:100%;background:#eee">
    <button onclick="this.textContent = 'Tip (shown)'">Tip</button></aside>
</body></html>"""


@pytest.mark.parametrize("html, want, absent", [
    (CLIP_PAGE, "clean         ANSWERED  Row 9", "COVERED"),
    (MODAL_ON_LOAD, "clean         ANSWERED  Details", "Under"),
    (DOCKED_PANEL, "clean         ANSWERED  Page", "COVERED"),  # a panel that blocks nothing: the page is swept too
], ids=["clipped-by-scroller", "modal-on-load", "docked-panel-blocks-nothing"])
def test_sweep_clicks_what_an_agent_can_reach(tmp_path, html, want, absent):
    rc, out = sweep_page(tmp_path, html)
    assert want in out and absent not in out, out


# Back reloads the page: its load toast is up again for 1.2 s (the check had waited it out before the click), so the
# text differed and Back read SILENT with no hint why; a page that really comes back different names the first line
BACK_TOAST = """<!doctype html><html><body><a href="/other">Go</a><div id="t">Loaded</div><script>
  addEventListener('unload', () => {});  // no back-forward cache: Back reloads, as most apps' state does
  setTimeout(() => t.remove(), 1200);</script></body></html>"""
BACK_CHANGED = """<!doctype html><html><body><a href="/other">Go</a><p id="v"></p><script>
  addEventListener('unload', () => {});
  const n = +(sessionStorage.n || 0) + 1; sessionStorage.n = n; v.textContent = 'Visit ' + n;</script></body></html>"""


@pytest.mark.parametrize("html, want", [
    (BACK_TOAST, "back          ANSWERED  Go"),
    (BACK_CHANGED, "first difference: 'Visit "),
], ids=["load-toast-waited-out", "difference-named"])
def test_sweep_back_check(tmp_path, html, want):
    rc, out = sweep_page(tmp_path, html)
    assert want in out, out


@pytest.mark.parametrize("args, warned", [(("--route", "/"), True), (("--route", "/", "--no-waypoints"), False)],
                         ids=["route-warns", "explicit-no-waypoints"])
def test_sweep_route_says_it_skips_task_states(tmp_path, args, warned):
    rc, out = sweep_page(tmp_path, "<!doctype html><html><body><p>Empty</p></body></html>", (), args)
    assert ("WARN --route sweeps start states only" in out) == warned, out


@pytest.mark.parametrize("query,expected,ok", [
    ("notes[?contains(norm(body), 'hold for auth')] | length(@)", 1, True),   # any case, any spacing
    ("notes[?contains(body, 'hold for auth')] | length(@)", 1, False),        # exact stays exact
    ("lower(notes[0].subject)", "fax sent", True),
    ("lower(count)", None, True),                                             # not a string: None, never a crash
])
def test_evals_can_normalise_typed_text_with_lower_and_norm(query, expected, ok):
    state = {"count": 3, "notes": [{"subject": "Fax SENT", "body": "  Hold   for AUTH "}]}
    task = {"evals": [{"type": "jmespath", "query": query, "expected_value": expected}]}
    assert (evaluate(task, state)["score"] == 1.0) == ok


# a golden that types the recording's reference number, which the clone's payer never shows, and a required field
# the form drops on submit.
@pytest.mark.parametrize("text, seen, goal, floor, flagged", [
    ("Submitted, ref PA-2026-77341", "Reference PA-2026-00012 issued", "", {}, True),   # never shown
    ("Submitted, ref PA-2026-00012", "Reference PA-2026-00012 issued", "", {}, False),  # shown before
    ("Submitted, ref PA-2026-00012", "Request form", "", {}, True),  # shown only after the step types it
    ("Fax sent to 555-0142", "Request form", "", {"sup": {"fax": "(555) 0142"}}, False),  # in the data
    ("Ref 88123 per call", "Request form", "Note reference 88123 from the call", {}, False),  # in the goal
    ("Code L97.529 noted", "Request form", "", {}, True),  # a code typed from nowhere (V12: every value needs a source)
    ("Code L97.529 noted", "Dx L97.529 on file", "", {}, False),  # the code shown before: the words around it are the agent's
])
def test_unseen_numbers(text, seen, goal, floor, flagged):
    task = {"goal": goal, "golden": [{"click": "Open"}, {"fill": "Content", "text": text}]}
    # seen[k] = page text after step k: the start page, after the click (what the fill step can read), after the fill
    seen = ["Home", seen, "Saved: " + text]
    assert bool(walk_golden.unseen_numbers(task, floor, seen)) == flagged


@pytest.mark.parametrize("fill, text, final_extra, flagged", [
    ("* Clinical Indication", "Progressive knee pain despite therapy", {}, True),  # dropped on submit
    ("* Clinical Indication", "Progressive knee pain despite therapy",
     {"indication": "progressive knee pain despite therapy."}, False),  # stored (case, punctuation)
    ("Date of service", "11/09/2026", {"dos": "2026-11-09"}, False),  # same digit groups, other format
    ("User ID", "jdoe42", {}, False),  # sign-in field
    ("Search patients", "Lopez", {}, False),  # search box
])
def test_dropped_fills(fill, text, final_extra, flagged):
    floor = {"subs": []}
    final = {"subs": [{"cpt": "27447", **final_extra}]}
    task = {"golden": [{"fill": fill, "text": text}, {"click": "Submit"}]}
    assert bool(walk_golden.dropped_fills(task, floor, final)) == flagged


def test_dropped_fills_skips_an_overwritten_fill_and_an_unchanged_state():
    task = {"golden": [{"fill": "Note", "text": "first draft text"}, {"fill": "Note", "text": "final text kept"}]}
    assert walk_golden.dropped_fills(task, {"n": []}, {"n": [{"t": "final text kept"}]}) == []
    assert walk_golden.dropped_fills(task, {"n": []}, {"n": []}) == []
