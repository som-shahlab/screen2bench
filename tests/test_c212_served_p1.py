"""Fire tests for served_scan's reading (review of c212-privacy, P1-1..P1-4): a recorded identifier that only a served
page assembles is RED wherever the page keeps it (a hidden modal, a closed <details>, an alt attribute, an iframe, a
hash route, a data-href row, the page's own URL, a linked CSV); a linked document nothing reads is a WARN, never RED;
past the page cap or the time budget the unread linked routes are a WARN naming them (deid_scan --rendered alone; the
gate ignores the env overrides); a reset happens only when the state changed. The identifier is a personal-data term; no file holds it whole. Ports 9741-9744 only; one Chromium at a time."""
from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_release_scripts import SCRIPTS, git, make_project  # noqa: E402

pytest.importorskip("playwright.sync_api")
SERVED = SCRIPTS / "served_scan.py"
PORTS = [9741, 9744]
CLAIM = "QZV2025004417"
STATE = {"prefix": "QZV", "year": 2025, "idx": 4417}
SERVER = r'''import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
SITE = json.load(open("site.json"))
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, body, ctype="application/json"):
        body = body if isinstance(body, bytes) else body.encode()
        self.send_response(200); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/__bench/state": self._send(json.dumps(SITE["state"]))
        elif path.startswith("/__bench/"): self._send('{"ok": true}')
        elif path in SITE["pages"]: self._send(SITE["pages"][path][1], SITE["pages"][path][0])
        else: self._send("<!doctype html><p>record</p>", "text/html")
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/__bench/reset": open("resets.txt", "a").write("r\n")
        self._send('{"ok": true}')
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''
ID_JS = "const id = s.prefix + s.year + String(s.idx).padStart(6, '0');"


def html(body: str, js: str = "") -> list[str]:
    """A page whose script builds the identifier from /__bench/state, then runs js with it."""
    script = (f"<script>fetch('/__bench/state').then(r => r.json()).then(s => {{ {ID_JS} {js} }});</script>"
              if js else "")
    return ["text/html", f"<!doctype html><html><body>{body}{script}</body></html>"]


@pytest.fixture(autouse=True)
def ports_free():
    if any(socket.socket().connect_ex(("127.0.0.1", p)) == 0 for p in range(PORTS[0], PORTS[1] + 1)):
        pytest.skip("ports 9741-9744 busy")


def project(tmp_path: Path, pages: dict, routes=("/",)) -> Path:
    proj = make_project(tmp_path / "p", {"routes": list(routes), "ports": {"range": PORTS}})
    (proj / "clone" / "personal_data.txt").write_text(f"Zorblax Quintavel\n{CLAIM}\n")
    (proj / "server.py").write_text(SERVER)
    (proj / "site.json").write_text(json.dumps({"state": STATE, "pages": pages}))
    (proj / "CONTRACT.json").write_text(json.dumps({"start": "python3 server.py"}))
    git(proj, "add", "server.py", "site.json", "CONTRACT.json")
    git(proj, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "app")
    return proj


def scan(proj: Path, **env) -> subprocess.CompletedProcess:
    import os
    r = subprocess.run([sys.executable, str(SERVED)], cwd=proj, capture_output=True, text=True, timeout=300,
                       env={**os.environ, **env})
    for frag in (CLAIM, "2025004417", "004417"):
        assert frag not in r.stdout + r.stderr
    return r


@pytest.mark.parametrize("pages,place", [
    ({"/": html("<div id=m style='display:none'></div>", "document.getElementById('m').textContent = id;")}, "/"),
    ({"/": html("<details><summary>More</summary><p id=m></p></details>",
                "document.getElementById('m').textContent = id;")}, "/"),
    ({"/": html("<img id=m src='data:,'>", "document.getElementById('m').setAttribute('alt', id);")}, "/"),
    ({"/": html("<iframe src='/inner'></iframe>"),
      "/inner": html("<p id=m></p>", "document.getElementById('m').textContent = id;")}, "/"),
    ({"/": html("<a href='#/claims'>Claims</a><p id=m></p>",
                "if (location.hash === '#/claims') document.getElementById('m').textContent = id;")}, "/#/claims"),
    ({"/": html("<table><tr data-href='/detail'><td>open</td></tr></table>"),
      "/detail": html("<p id=m></p>", "document.getElementById('m').textContent = id;")}, "/detail"),
    ({"/": html("<a id=a>Claim</a>", "document.getElementById('a').href = '/c/' + id;")}, "/c/***"),   # page URL
    ({"/": html("<a href='/export.csv'>Export</a>"),
      "/export.csv": ["text/csv", "claim,amount\n" + "QZV" + "2025004417" + ",12\n"]}, "/export.csv"),
], ids=["hidden-modal", "closed-details", "alt-attr", "iframe", "hash-route", "data-href-row", "url", "csv-link"])
def test_an_identifier_a_page_keeps_out_of_sight_is_red(tmp_path, pages, place):
    proj = project(tmp_path, pages)
    r = scan(proj)
    assert r.returncode == 1 and re.search(rf"^RED rendered {re.escape(place)} \(seed 0\):\d+: personal-data term #2$",
                                           r.stdout, re.M), r.stdout


def test_a_clean_page_set_is_green_and_resets_only_when_the_state_changed(tmp_path):
    proj = project(tmp_path, {"/": html("<p>queue</p>"), "/a": html("<p>a</p>"), "/b": html("<p>b</p>")},
                   routes=("/", "/a", "/b"))
    r = scan(proj)
    assert r.returncode == 0 and "RESULT: GREEN" in r.stdout, r.stdout
    assert (proj / "resets.txt").read_text().count("r") == 1   # three pages at seed 0, the state never changed


def test_a_linked_document_nothing_reads_is_a_warn_never_red(tmp_path):
    proj = project(tmp_path, {"/": html("<a href='/scan.pdf'>Scan</a> <a href='/logo.bin'>x</a>"),
                              "/scan.pdf": ["application/pdf", "not a real pdf"],
                              "/logo.bin": ["application/octet-stream", "\u0000\u0001binary"]})
    r = scan(proj)
    assert r.returncode == 0 and "RESULT: GREEN" in r.stdout, r.stdout
    assert re.search(r"^WARN rendered: unscanned document /logo\.bin \(seed 0\)", r.stdout, re.M), r.stdout


def deid_rendered(proj: Path, **env) -> subprocess.CompletedProcess:
    import os
    return subprocess.run([sys.executable, str(SCRIPTS / "deid_scan.py"), "--rendered"], cwd=proj, capture_output=True,
                          text=True, timeout=300, env={**os.environ, **env})


def test_past_the_crawl_cap_the_unread_routes_are_a_warn_naming_them(tmp_path):
    proj = project(tmp_path, {"/": html("<a href='/a'>a</a><a href='/b'>b</a><a href='/c'>c</a>")})
    r = deid_rendered(proj, BENCH_RENDER_PAGE_MAX="1")
    assert r.returncode == 0, r.stdout
    assert "WARN rendered: page cap 1 reached: 2 linked route(s) not read: /b, /c" in r.stdout, r.stdout
    g = subprocess.run(["bash", str(SCRIPTS / "privacy_gate.sh"), str(proj)], cwd=proj, capture_output=True,
                       text=True, timeout=300, env={**__import__("os").environ, "BENCH_RENDER_PAGE_MAX": "1"})
    assert "rendered_text: GREEN" in g.stdout and "page cap" not in g.stdout, g.stdout   # the gate reads them all


def test_the_time_budget_is_honoured_and_names_what_it_skipped(tmp_path):
    proj = project(tmp_path, {"/": html("<p>queue</p>")}, routes=("/", "/a"))
    t0 = time.time()
    r = deid_rendered(proj, BENCH_RENDER_BUDGET_S="0")
    assert time.time() - t0 < 60 and r.returncode == 0, r.stdout   # alone, a gap is a WARN
    assert "WARN rendered text not scanned: time budget 0 s reached: 2 start page(s) not read: /, /a" in r.stdout, \
        r.stdout


def test_ids_a_page_builds_on_the_recorded_numbering_scheme_are_red(tmp_path):
    """0.52.3 (PRIV_GAP_AUDIT G1a: 17 short ids in 7 builds were served only, built at run time; carry_over reads files
    only): served pages get carry_over's short-id scheme test. The location never shows the id."""
    js = ("document.getElementById('m').textContent = ['QXR', 'QXR'].map((p, i) => p + '-' + String(i + 1)"
          ".padStart(3, '0')).join(' ');")
    proj = project(tmp_path, {"/": html("<p id=m></p>", js)})
    v = proj / "clone" / "frames" / "rec1"
    v.mkdir(parents=True)
    fr = {"rec1_t00000": "Ref QXR-014 open", "rec1_t00001": "Ref QXR-027 closed"}
    (v / "index.json").write_text(json.dumps([{"frame": f, "t": float(i)} for i, f in enumerate(fr)]))
    (v / "ocr.json").write_text(json.dumps(fr))
    r = scan(proj)
    out = r.stdout + r.stderr
    assert r.returncode == 1 and re.search(r"rendered / .*recorded id scheme reused \(2 id\(s\)", out), out
    assert "QXR-001" not in out and "QXR-002" not in out
