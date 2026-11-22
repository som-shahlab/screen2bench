"""fix-DC: a recorded control left inert because no frame shows its click.

The shape: a form's primary `type=button` with no handler whose label names a screen the clone builds, and a
link-blue value in a label/value pair whose field names it. The sweep never reported the value (not a control; as a
14 px `<a href="#">` it is SMALL before any click), the builder never ran the sweep, and the RED said "wire it to what
its recording shows it doing", read as "no recorded click: leave it". dead_controls --inert (quick_check, --fast too)
must RED the button with the screen to open, WARN the value, and flag nothing else: titles, markers, crumbs, chips,
selected items, a control naming its own screen or '/', a control no frame shows, words split over two screens.md
lines, and buttons wired through an input value, confirm, window.open or print.

    python3 -m pytest -q tests/test_0480_fixDC.py
"""
from __future__ import annotations

import contextlib
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from test_check_scripts import _free_port, result, run

BLUE = "color:#1f6fb4"
GREEN_BTN = "background:#2e7d32;color:#fff"
PATH = "/case/p-ab/details"
PAGE = f"""<!doctype html><html><body style="color:#222;font:14px sans-serif">
<aside>
  <div>Carrier</div><span style="{BLUE}">Unit Mutual</span>
  <header><div>Carrier</div><span class="card-title" style="{BLUE}">Head Mutual</span></header>
  <div class="crumbs"><div>Carrier</div><span style="{BLUE}">Crumb Mutual</span></div>
  <ul><li class="active"><div>Carrier</div><span style="{BLUE}">Item Mutual</span></li></ul>
  <table><tr><td><div>Carrier</div><span style="{BLUE}">Cell Mutual</span></td></tr></table>
  <div>Carrier</div><span style="{BLUE};font-weight:700">Bold Mutual</span>
  <div>Carrier</div><span style="{BLUE};background:#dde">Chip Mutual</span>
</aside>
<main>
  <form onsubmit="event.preventDefault()">
    <input name="n" value="1">
    <button type="button" style="{GREEN_BTN}">Send to Carrier</button>
    <button type="button" style="{GREEN_BTN}">Case</button>
    <button type="button" style="{GREEN_BTN}">Archive</button>
    <button type="button" style="{GREEN_BTN}">Ledger Gateway</button>
    <button type="button" style="{GREEN_BTN}" onclick="this.form.n.value='2'">Gateway</button>
    <button type="button" style="{GREEN_BTN}" onclick="if (confirm('x')) this.remove()">Carrier Gateway</button>
    <button type="button" style="{GREEN_BTN}" onclick="window.open('/gateway')">Gateway Sign</button>
    <button type="button" style="{GREEN_BTN}" onclick="print()">Sign</button>
  </form>
</main></body></html>"""
SERVER = """import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
PAGE, PATH = open(sys.argv[2], "rb").read(), sys.argv[3]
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
        if self.path.startswith("/__bench/"):
            return self._send(b'{"app": "page"}' if "health" in self.path else b"{}")
        self._send(PAGE if self.path.split("?")[0] == PATH else b"<p>other</p>", "text/html")
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self._send(b'{"ok": true}')
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""
SCREENS = f"""# Recorded screens
s001 | / | Case list
s002 | {PATH} | Case details form with the carrier block
s003 | /gateway | Carrier gateway sign-in
s004 | /gateway | Ledger shown after sign-in
s005 | /archive | Archive of closed files
"""
# 'Archive' (it names /archive) is in no frame: the clone's own button, the sweep's to report
OCR = {"frame_a": "Carrier Send to Carrier Case Ledger Gateway Carrier Gateway Gateway Sign Sign Case list"}
SRC = ("bench.screen({ path: '/gateway', title: 'Carrier Gateway', render() {} });\n"
       "bench.screen({ path: '/case/:cid/details', title: 'Case Details', render() {} });\n"
       "bench.screen({ path: '/', title: 'Case List', render() {} });\n")


@contextlib.contextmanager
def _served(tmp_path, page=PAGE):
    (tmp_path / "server.py").write_text(SERVER)
    (tmp_path / "page.html").write_text(page)
    port = _free_port()
    proc = subprocess.Popen([sys.executable, str(tmp_path / "server.py"), str(port), str(tmp_path / "page.html"), PATH])
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            with contextlib.suppress(OSError):
                urllib.request.urlopen(base + "/__bench/health", timeout=1)
                break
            time.sleep(0.1)
        yield base
    finally:
        proc.kill()  # our own PID only
        proc.wait()


def _project(tmp_path, base, ocr=OCR):
    root = tmp_path / "proj"
    for d in ("clone/tasks", "clone/trace", "clone/frames/v1", "app/screens"):
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "clone" / "config.json").write_text(json.dumps({"base_url": base, "routes": ["/"]}))
    (root / "clone" / "trace" / "screens.md").write_text(SCREENS)
    (root / "clone" / "frames" / "v1" / "ocr.json").write_text(json.dumps(ocr))
    (root / "app" / "screens" / "g1.js").write_text(SRC)
    return root


def test_inert_primary_button_is_red_value_warn_and_nothing_else_is_flagged(tmp_path):
    with _served(tmp_path) as base:
        rc, out = run("dead_controls.py", _project(tmp_path, base), base, "--inert")
    reds = [ln for ln in out.splitlines() if ln.startswith("RED ")]
    warns = [ln for ln in out.splitlines() if ln.startswith("WARN ")]
    assert rc != 0 and result(out).startswith("RESULT: RED"), out
    # the form's primary type=button with no handler: the one RED, naming the built screen; never "remove"
    assert len(reds) == 1 and "'Send to Carrier'" in reds[0] and "/gateway (s003, s004)" in reds[0], out
    assert "never remove or restyle" in reds[0] and "never invent a screen" in reds[0], reds
    # the link-blue values whose field label names the screen, plain or bold: WARN only, the recording decides
    assert len(warns) == 2 and "'Unit Mutual'" in warns[0] and "field 'Carrier'" in warns[0], out
    assert "'Bold Mutual'" in warns[1], warns
    assert all("if it is plain coloured text in the original, leave it" in w for w in warns), warns
    # wired (input value, confirm, window.open, print), own screen or '/', unrecorded, split words: never flagged
    for name in ("'Gateway'", "'Carrier Gateway'", "'Gateway Sign'", "'Sign'", "'Case'", "'Archive'", "Ledger Gateway",
                 "Head Mutual", "Crumb Mutual", "Item Mutual", "Cell Mutual", "Chip Mutual"):
        assert name not in out, (name, out)


def test_a_value_naming_nothing_and_no_recordings_flag_nothing(tmp_path):
    page = PAGE.replace("<div>Carrier</div>", "<div>Quarter</div>").replace(">Send to Carrier<", ">Send it<")
    with _served(tmp_path, page) as base:
        rc, out = run("dead_controls.py", _project(tmp_path, base), base, "--inert")
        rc2, out2 = run("dead_controls.py", _project(tmp_path, base, {}), base, "--inert")
    assert rc == 0 and "RED " not in out and "Unit Mutual" not in out, out
    assert rc2 == 0 and "nothing to probe" in out2, out2


def test_sweep_red_wording_gives_an_unrecorded_click_a_target():
    import dead_controls
    red, warn = dead_controls.judge([{"label": "SILENT", "route": "/x", "state": "clean", "control": "Send"}], "send")
    assert red and "when no frame shows its click" in red[0] and "never leaving it without action" in red[0], red
    assert "never invent a screen" in red[0] and not warn, red


def test_shape_and_screen_key_fold_records_slugs_params_and_aliases():
    import re

    import dead_controls as dc
    assert dc.shape("/patient/p07/general#x") == dc.shape("/patient/p-smith/general") == "/patient/:id/general"
    assert dc.shape("/patient/:pid/general") == "/patient/:id/general"
    src = [(re.compile("^/$"), "Worklist"), (re.compile("^/worklist$"), "Worklist")]
    assert dc.screen_key("/", src) == dc.screen_key("/worklist", src)


# ---------------------------------------------------------------- the channel: quick_check runs it, --fast too
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))


def test_quick_check_inert_step_surfaces_red_and_turns_a_crash_or_timeout_into_warn(monkeypatch, tmp_path):
    import quick_check
    calls = []

    def fake(out, rc=0, exc=None):
        def f(cmd, **kw):
            calls.append(cmd)
            if exc:
                raise exc
            return subprocess.CompletedProcess(cmd, rc, out, "")
        return f
    monkeypatch.setattr(quick_check.subprocess, "run", fake("RED /f: the form's primary button 'X' is recorded\n"
                                                             "RESULT: RED — 1 problem(s)\n", 1))
    v, lines = quick_check.inert_step(tmp_path, "http://127.0.0.1:9")
    assert "--inert" in calls[-1] and str(calls[-1][1]).endswith("dead_controls.py"), calls
    assert v == "RED" and any(ln.startswith("inert: RED /f:") for ln in lines), lines
    monkeypatch.setattr(quick_check.subprocess, "run", fake("Traceback: boom\n", 1))
    assert quick_check.inert_step(tmp_path, "http://127.0.0.1:9")[0] == "WARN"
    monkeypatch.setattr(quick_check.subprocess, "run", fake("", exc=subprocess.TimeoutExpired("x", 1)))
    assert quick_check.inert_step(tmp_path, "http://127.0.0.1:9")[0] == "WARN"


def test_quick_check_fast_runs_the_inert_step(tmp_path):
    """End to end: a scaffolded clone's quick_check --fast records an inert step in its evidence."""
    from test_quick_check import free_port, scaffolded
    port = free_port()
    root = scaffolded(tmp_path, port)
    r = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills"
                        / "clone-from-videos" / "scripts" / "quick_check.py"), str(root), "--fast", "--port", str(port)],
                       capture_output=True, text=True, timeout=300)
    ev = sorted((root / "clone" / "evidence").glob("quick-*-fast*.json"))
    assert ev, r.stdout + r.stderr
    assert "inert" in json.loads(ev[-1].read_text())["steps"], r.stdout


def test_a_hung_click_ends_at_the_time_box_as_a_warn(tmp_path):
    """The watchdog: a click that never returns (an endless loop) stops at --timeout + 10 s, WARN, exit 0."""
    page = PAGE.replace('<button type="button" style="' + GREEN_BTN + '">Send to Carrier</button>',
                        '<button type="button" style="' + GREEN_BTN + '" onclick="for(;;){}">Send to Carrier</button>')
    with _served(tmp_path, page) as base:
        t = time.time()
        rc, out = run("dead_controls.py", _project(tmp_path, base), base, "--inert", "--timeout", "3", timeout=90)
        secs = time.time() - t
    assert rc == 0 and "WARN not probed (time)" in out and "RED " not in out, out
    assert secs < 40, secs
