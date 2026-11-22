"""Fire tests for the served-page privacy scan (served_scan.py, privacy_gate's rendered_text step), brand drafting and
the privacy guide. Each guard is watched to fire on a deliberate leak, and to stay GREEN on a clean case:
- a recorded identifier nobody listed (carry_over's frame matching), assembled by JS on a page reached only by a link,
  is RED on the served page while every file scan is GREEN;
- a brand drafted from the recordings (prep's pd_draft.json -> clone/private/brands.txt; the plugin ships no names),
  organisation or vendor, assembled on a served page is RED; the drafted one in a shipped file is RED for brand_scan too;
- a server that does not start is RED (never GREEN on unread pages);
- the privacy guide reaches the main thread once, at its first app write.
Matched values are never printed. Fixture values are invented. Ports 9741-9744 only; one Chromium at a time."""
from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_release_scripts import SCRIPTS, git, make_project  # noqa: E402

pytest.importorskip("playwright.sync_api")
SERVED = SCRIPTS / "served_scan.py"
BRAND = SCRIPTS / "brand_scan.py"
GATE = SCRIPTS / "privacy_gate.sh"
PORTS = [9741, 9744]
CLAIM = "QZV2025004417"          # the "recorded" claim number: the frames show it, nobody listed it
SERVER = r'''import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
SITE = json.load(open("site.json"))
HOME = b"<!doctype html><html><body><h1>Work queue</h1><a href='/claims'>Claims</a></body></html>"
CLAIMS = b"""<!doctype html><html><body><table id=wq></table><p id=org></p><script>
fetch('/__bench/state').then(r => r.json()).then(s => {
  for (const r of s.rows) document.getElementById('wq').insertAdjacentHTML('beforeend',
    '<tr><td>' + s.prefix + s.year + String(r.idx).padStart(6, '0') + '</td></tr>');
  document.getElementById('org').textContent = s.org.join('');
});</script></body></html>"""
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, body, ctype="application/json"):
        self.send_response(200); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path == "/__bench/state": self._send(json.dumps(SITE).encode())
        elif self.path.startswith("/__bench/"): self._send(b'{"ok": true}')
        elif self.path.startswith("/claims"): self._send(CLAIMS, "text/html")
        else: self._send(HOME, "text/html")
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0)); self._send(b'{"ok": true}')
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''
CLEAN = {"prefix": "QZV", "year": 2025, "rows": [{"idx": 12}], "org": ["North", "wind Mutual"]}


@pytest.fixture(autouse=True)
def ports_free():
    if any(socket.socket().connect_ex(("127.0.0.1", p)) == 0 for p in range(PORTS[0], PORTS[1] + 1)):
        pytest.skip("ports 9741-9744 busy")


def project(tmp_path: Path, site: dict, start: str = "python3 server.py") -> Path:
    proj = make_project(tmp_path / "p", {"routes": ["/"], "ports": {"range": PORTS}})
    (proj / ".gitignore").write_text("clone/evidence/\nclone/runs/\nclone/personal_data.txt\nclone/private/\n"
                                     "clone/frames/\nclone/.cache/\n")
    fr = proj / "clone" / "frames" / "v1"
    fr.mkdir(parents=True)
    (fr / "index.json").write_text(json.dumps([{"frame": "f001"}]))
    (fr / "ocr.json").write_text(json.dumps({"f001": f"Claims work queue\nClaim: {CLAIM}\nMember ID: {CLAIM}\n"}))
    (proj / "clone" / "private").mkdir(exist_ok=True)
    (proj / "clone" / "private" / "pd_draft.json").write_text(json.dumps(
        {"Zentrova Mutual": {"category": "organisations", "frames": 3, "first_frame": "v1/f001", "review": False},
         "Northwind Health Plan": {"category": "vendors and products", "frames": 2, "first_frame": "v1/f001",
                                   "review": False}}))
    (proj / "server.py").write_text(SERVER)
    (proj / "site.json").write_text(json.dumps(site))
    (proj / "CONTRACT.json").write_text(json.dumps({"start": start}))
    git(proj, "add", "-A")
    git(proj, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "app")
    return proj


def run(proj: Path, *cmd) -> subprocess.CompletedProcess:
    return subprocess.run(list(cmd), cwd=proj, capture_output=True, text=True, timeout=300)


def no_leak(out: str) -> None:
    low = out.lower()
    for frag in (CLAIM.lower(), "2025004417", "004417", "zentrova", "northwind health"):
        assert frag not in low


@pytest.mark.parametrize("leak,want", [
    ({"rows": [{"idx": 4417}]}, r"^RED rendered /claims \(seed 0\):\d+: .+ also in recording v1/f001$"),
    ({"org": ["Zen", "trova ", "Mutual"]}, r"^RED rendered /claims \(seed 0\):\d+ brand$"),   # drafted from frames
    ({"org": ["North", "wind Health ", "Plan"]}, r"^RED rendered /claims \(seed 0\):\d+ brand$"),  # drafted vendor
    ({}, None),                                                                              # clean
])
def test_a_value_only_a_served_page_assembles_is_red_and_a_clean_clone_is_green(tmp_path, leak, want):
    proj = project(tmp_path, {**CLEAN, **leak})
    r = run(proj, sys.executable, str(SERVED))
    out = r.stdout + r.stderr
    if want:
        assert r.returncode == 1 and re.search(want, out, re.M), out
        assert "/claims" in out   # reached by its link only: config routes list "/" alone
    else:
        assert r.returncode == 0 and "RESULT: GREEN" in out and "carry_over on, brands on" in out, out
    no_leak(out)
    drafted = (proj / "clone" / "private" / "brands.txt").read_text().splitlines()
    assert {"Zentrova Mutual", "Northwind Health Plan"} <= set(drafted)   # from prep's pd_draft.json, never shipped


def test_the_gate_is_red_on_a_served_leak_the_file_scans_cannot_see(tmp_path):
    proj = project(tmp_path, {**CLEAN, "rows": [{"idx": 4417}]})
    r = run(proj, "bash", str(GATE), str(proj))
    assert "carry_over: GREEN" in r.stdout and "deid_scan: GREEN" in r.stdout, r.stdout   # no file holds it whole
    assert "rendered_text: RED" in r.stdout and "gate: RED" in r.stdout and r.returncode == 1, r.stdout
    no_leak(r.stdout + r.stderr)


def test_a_server_that_does_not_start_is_red(tmp_path):
    proj = project(tmp_path, CLEAN, start="false")
    r = run(proj, sys.executable, str(SERVED))
    assert r.returncode == 1 and "RED rendered text not scanned: clone not running" in r.stdout, r.stdout


def test_a_drafted_brand_in_a_shipped_file_stays_red_when_kept_and_a_private_drop_clears_it(tmp_path):
    proj = project(tmp_path, CLEAN, start="false")
    ocr = proj / "clone" / "frames" / "v1" / "ocr.json"   # a drop counts only for a label the frames show
    ocr.write_text(json.dumps({"f001": json.loads(ocr.read_text())["f001"] + "Zentrova Mutual\n"}))
    (proj / "app").mkdir()
    (proj / "app" / "seed.js").write_text("const payer = 'Zentrova Mutual';\n")
    git(proj, "add", "-A")
    git(proj, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "seed")
    r = run(proj, sys.executable, str(BRAND))
    assert r.returncode == 1 and "RED app/seed.js:1 brand" in r.stdout, r.stdout
    no_leak(r.stdout)
    (proj / "clone" / "carry_over_allow.txt").write_text("Zentrova Mutual  # the recorded app's own header text\n")
    r = run(proj, sys.executable, str(BRAND))
    assert r.returncode == 1 and "RED app/seed.js:1 brand" in r.stdout, r.stdout   # the keep list ships: still RED
    bt = proj / "clone" / "private" / "brands.txt"
    bt.write_text(bt.read_text().replace("\nZentrova Mutual\n", "\n#- Zentrova Mutual\n"))
    r = run(proj, sys.executable, str(BRAND))
    assert r.returncode == 0 and "RESULT: GREEN" in r.stdout and "WARN brand drop honoured" in r.stdout, r.stdout
    assert "#- Zentrova Mutual" in bt.read_text() and "\nZentrova Mutual\n" not in bt.read_text()   # not re-drafted


def test_the_privacy_guide_reaches_the_main_thread_once_at_its_first_app_write(tmp_path):
    from test_tasks_guide_timing import Clone, _post, guides  # noqa: PLC0415
    c = Clone(tmp_path, ago=10)
    write = {"file_path": str(c.root / "app" / "b.js"), "content": "x"}
    head = guides.PRIVACY[:40]
    assert head not in _post(c, ti=write, agent="sub-1")[1]   # a subagent's write never uses it up
    ctx = _post(c, ti=write)[1]
    assert head in ctx and "privacy_gate.sh" in ctx and "{gate}" not in ctx
    assert head not in _post(c, ti=write)[1]                  # once per build
