"""deid_scan --rendered (privacy_gate.sh rendered_text): a screen that builds a recorded identifier from parts no file
holds whole (a prefix + a record's sequence number) is RED at its rendered place, never echoing the value; a clean
clone is GREEN. The scan starts the project's own server on a leased port and stops it, never resetting the server at
config.base_url; a gap is a WARN standalone and RED for the DONE gate (gates.py sets BENCH_RENDER_REQUIRED=1); the
privacy gate's own rendered_text step (served_scan.py) is RED on any gap.
Fixture values are invented."""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_release_scripts import SCRIPTS, git, make_project  # noqa: E402

pytest.importorskip("playwright.sync_api")
DEID = SCRIPTS / "deid_scan.py"
GATE = SCRIPTS / "privacy_gate.sh"
GATES = SCRIPTS.parents[1] / "clone-from-videos" / "scripts" / "gates.py"
CLAIM = "QZV2025004417"   # the "recorded" claim number; the page builds it as prefix + year + zero-padded idx
SERVER = r'''import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
PAGE = b"""<!doctype html><html><body><table id=wq></table><script>
fetch('/__bench/state').then(r => r.json()).then(s => {
  for (const r of s.rows) document.getElementById('wq').insertAdjacentHTML('beforeend',
    '<tr><td>' + s.prefix + s.year + String(r.idx).padStart(6, '0') + '</td></tr>');
});</script></body></html>"""
STATE = {"prefix": "QZV", "year": 2025, "rows": [{"idx": 4417}, {"idx": 12}]}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, body, ctype="application/json"):
        self.send_response(200); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path == "/__bench/state": self._send(json.dumps(STATE).encode())
        elif self.path.startswith("/__bench/"): self._send(b'{"ok": true}')
        else: self._send(PAGE, "text/html")
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0)); self._send(b'{"ok": true}')
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''


def free_range(n: int = 4) -> list[int]:
    """n consecutive ports nothing listens on (outside the 17170-17230 lanes)."""
    for lo in range(23400, 23800, n):
        if all(socket.socket().connect_ex(("127.0.0.1", p)) != 0 for p in range(lo, lo + n)):
            return [lo, lo + n - 1]
    pytest.skip("no free port range")


@pytest.fixture
def shared():
    """A server at config.base_url that another check is using: the scan must never reset it."""
    hits = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            hits.append(("GET", self.path))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def do_POST(self):
            hits.append(("POST", self.path))
            self.do_GET()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", hits
    srv.shutdown()
    srv.server_close()


def project(tmp_path: Path, base_url: str, terms: str, start: str = "python3 server.py") -> Path:
    proj = make_project(tmp_path / "p", {"base_url": base_url, "routes": ["/"], "ports": {"range": free_range()}})
    (proj / "clone" / "personal_data.txt").write_text(terms)
    (proj / "server.py").write_text(SERVER)
    (proj / "CONTRACT.json").write_text(json.dumps({"start": start}))
    git(proj, "add", "server.py", "CONTRACT.json")
    git(proj, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "app")
    return proj


def scan(proj: Path, required: bool = False) -> subprocess.CompletedProcess:
    env = {**os.environ, "BENCH_RENDER_REQUIRED": "1" if required else "0"}
    return subprocess.run([sys.executable, str(DEID), "--rendered"], cwd=proj, capture_output=True, text=True,
                          timeout=180, env=env)


def no_leak(out: str) -> None:
    for frag in (CLAIM, CLAIM[3:], "004417"):
        assert frag not in out


@pytest.mark.parametrize("terms,red", [(f"Zorblax Quintavel\n{CLAIM}\n", True), ("Zorblax Quintavel\n", False)])
def test_rendered_identifier_built_from_parts_is_red_on_its_own_server(tmp_path, shared, terms, red):
    base, hits = shared
    proj = project(tmp_path, base, terms)
    assert CLAIM not in SERVER   # no file or raw HTML holds the value whole: only the rendered page does
    r = scan(proj)
    out = r.stdout + r.stderr
    if red:
        assert r.returncode == 1 and re.search(r"^RED rendered / \(seed 0\):\d+: personal-data term #2$", out, re.M), out
    else:
        assert r.returncode == 0 and "RESULT: GREEN" in out and "scanned 2 file(s)/page(s)" in out, out
    no_leak(out)
    assert hits == []   # the server at config.base_url was never reset nor read
    port = int(re.search(r"own server started at http://127\.0\.0\.1:(\d+)", out).group(1))
    lo, hi = json.loads((proj / "clone" / "config.json").read_text())["ports"]["range"]
    assert lo <= port <= hi and socket.socket().connect_ex(("127.0.0.1", port)) != 0   # leased, then stopped


@pytest.mark.parametrize("required", [False, True])
def test_a_server_that_does_not_start_is_warn_standalone_and_red_for_done(tmp_path, required):
    proj = project(tmp_path, "http://127.0.0.1:9", f"{CLAIM}\n", start="false")
    r = scan(proj, required)
    if required:
        assert r.returncode == 1 and "RED rendered text not scanned: clone not running" in r.stdout, r.stdout
    else:
        assert r.returncode == 0 and "WARN rendered text not scanned: clone not running" in r.stdout, r.stdout
        g = subprocess.run(["bash", str(GATE), str(proj)], cwd=proj, capture_output=True, text=True, timeout=300)
        # the gate's rendered_text step (served_scan) is never GREEN on pages it could not read
        assert "rendered_text: RED" in g.stdout and "    RED rendered text not scanned: clone not running" in g.stdout, \
            g.stdout
        assert g.returncode == 1 and "gate: RED" in g.stdout


@pytest.mark.parametrize("start,why", [("python3 server.py", "rendered / (seed 0)"),
                                       ("false", "rendered text not scanned: clone not running")])
def test_done_gate_scans_its_own_server_and_is_red_without_one(tmp_path, shared, start, why):
    base, hits = shared
    proj = project(tmp_path, base, f"Zorblax Quintavel\n{CLAIM}\n", start=start)
    r = subprocess.run([sys.executable, str(GATES), str(proj)], cwd=proj, capture_output=True, text=True, timeout=600)
    steps = json.loads(next((proj / "clone" / "evidence").glob("gates-*.json")).read_text())["steps"]
    pg = steps["privacy_gate"]
    assert pg["verdict"] == "RED" and any(why in ln for ln in pg["lines"]), r.stdout
    no_leak(r.stdout + r.stderr)
    assert hits == []


def test_a_lost_port_race_is_retried_once_on_another_port(tmp_path):
    """The first start loses its port (another build's server took it): the scan leases a second port and scans."""
    proj = project(tmp_path, "http://127.0.0.1:9", f"Zorblax Quintavel\n{CLAIM}\n", start="sh flaky.sh")
    (proj / "flaky.sh").write_text('[ -f .tried ] || { touch .tried; exit 1; }\nexec python3 server.py "$1"\n')
    r = scan(proj, required=True)
    out = r.stdout + r.stderr
    assert (proj / ".tried").exists() and "rendered / (seed 0)" in out and "not scanned" not in out, out
    lo, _ = json.loads((proj / "clone" / "config.json").read_text())["ports"]["range"]
    assert f"own server started at http://127.0.0.1:{lo + 1}" in out   # the first leased port stays held
    no_leak(out)


def test_a_killed_scan_stops_its_server(tmp_path):
    """SIGTERM to deid_scan (a Bash timeout, a killed gates.py) stops the server it started: no orphan."""
    import signal
    import time
    proj = project(tmp_path, "http://127.0.0.1:9", "Zorblax Quintavel\n",
                   start="sh -c 'echo $$ > srv.pid; exec python3 server.py \"$0\"'")
    (proj / "server.py").write_text(SERVER.replace("ThreadingHTTPServer((", "import time; time.sleep(1); "
                                                   "ThreadingHTTPServer(("))   # killed while it starts
    p = subprocess.Popen([sys.executable, str(DEID), "--rendered"], cwd=proj, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    end = time.time() + 30
    while not (proj / "srv.pid").exists() and time.time() < end:
        time.sleep(0.1)
    pid = int((proj / "srv.pid").read_text())
    p.send_signal(signal.SIGTERM)
    p.wait(timeout=30)
    time.sleep(0.5)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
