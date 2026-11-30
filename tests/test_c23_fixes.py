"""c23 fixes found by auditing round c22 (c22-plugin-pa-1, -dme-1):

1. compare_sheet reads /__bench/state with the contract's `X-Bench: 1` header, as the template server requires
   (without it every `:param` route the reach walk had not opened was shot as "does not open").
2. holds.type_strings reads brief.py's measured labels whole: a label over 60 characters or one holding an apostrophe
   no longer pairs one label's closing quote with the next label's opening quote, which made the colour text between
   two labels a "recorded string" (c22 PA T18: all of them, so the type never counted as written and the fidelity
   review never armed).
3. reach: a walk whose server dies part-way is a partial walk (`server lost:`), never one that found every unopened page
   unreachable; and reach walks a server of its own, so a build restarting its server cannot cut the walk.
"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(ROOT / "skills" / "clone-from-videos" / "scripts"))
sys.path.insert(0, str(ROOT / "hooks"))
sys.path.insert(0, str(ROOT / "skills" / "validate-benchmark" / "scripts"))
import compare_sheet  # noqa: E402
import holds  # noqa: E402
import reach  # noqa: E402
import walk_golden  # noqa: E402


def _serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_compare_sheet_reads_state_with_the_contract_header():
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_GET(self):
            if self.path == "/__bench/state" and self.headers.get("X-Bench") == "1":
                b = json.dumps({"patients": [{"id": "p7"}]}).encode()
                self.send_response(200)
            else:  # the template server: no header, no state
                b = b'{"error": "not found"}'
                self.send_response(404)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
    srv, base = _serve(H)
    try:
        seen, tried, why = compare_sheet.param_urls(base, "/patients/:id", None)
    finally:
        srv.shutdown()
        srv.server_close()
    assert why == "" and "/patients/p7" in tried, (tried, why)


BRIEF = ("# T18: one screen type\n\nMeasured on its frame at 1280x720 (use these px and hex values): each label as "
         "recorded, largest first (text colour on background, CSS font-size): "
         "'- Fluorescein angiography demonstrating active neovascular membrane in the left eye' #191b1f on #fbfcfd 14px; "
         "'Relevant medical history:' #16181b on #fbfcfd 18px; "
         "'Patient's chart summary' #171a1d on #fbfcfd 14px; "
         "'Supporting documentation:' #1a1d1f on #fcfdfe 15px\n\nHeader shows 'Letter of Medical Necessity' at top.\n")


def test_type_strings_reads_measured_labels_whole(tmp_path):
    b = tmp_path / "clone" / "private" / "brief"
    b.mkdir(parents=True)
    (b / "T18.md").write_text(BRIEF)
    got = holds.type_strings(tmp_path, "T18")
    assert not [s for s in got if " on #" in s], got  # no colour text between two labels
    assert {"relevant medical history:", "patient's chart summary", "supporting documentation:",
            "letter of medical necessity"} <= set(got), got
    assert not [s for s in got if "fluorescein" in s], got  # a label over 60 characters is a body line: not held


WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet"]


def _dying_app(after: int):
    """/ links ten pages; the server stops answering after `after` page loads (a restart part-way through a walk)."""
    hits = {"n": 0}
    box = {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _send(self, body, ctype="text/html"):
            b = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self._send("{}", "application/json")

        def do_GET(self):
            if self.path.startswith("/__bench/"):
                return self._send("{}", "application/json")
            if self.path == "/favicon.ico":
                self.send_response(404)
                self.end_headers()
                return
            hits["n"] += 1
            if hits["n"] == after:
                threading.Thread(target=lambda: (box["srv"].shutdown(), box["srv"].server_close()), daemon=True).start()
            links = "".join(f'<a href="/{w}">{w}</a> ' for w in WORDS) if self.path == "/" else ""
            self._send(f"<html><body><h1>{self.path}</h1>{links}</body></html>")
    srv, base = _serve(H)
    box["srv"] = srv
    return base


def test_a_walk_whose_server_dies_is_partial_not_unreachable():
    pytest.importorskip("playwright.sync_api")
    log: list[str] = []
    reach.crawl(_dying_app(after=3), log=log, wall_s=60)
    lost = [ln for ln in log if ln.startswith(reach.LOST)]
    assert lost, log
    assert "stopped answering" in lost[0], lost[0]
    assert sum("did not open" in ln for ln in log) <= reach.LOST_RUN, log  # stops at once, never logs the rest
    assert not [ln for ln in log if ln.startswith("page limit:")], log  # a cut walk is no page-limit walk


def test_a_lost_walk_is_read_as_partial():
    assert any("server lost: stopped after 2 page(s)".startswith(p) for p in reach.PARTIAL)


def test_lost_names_a_server_that_stopped_answering():
    assert reach.lost("http://127.0.0.1:9", None, 1).startswith("the server at")


class _DeadBrowserPage:
    def goto(self, url, timeout=None):
        raise RuntimeError("browser closed")


def test_lost_names_the_browser_after_lost_run_failed_opens():
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_GET(self):  # /__bench/health answers: the server is up
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")
    srv, base = _serve(H)
    try:
        assert reach.lost(base, _DeadBrowserPage(), reach.LOST_RUN - 1) == ""  # fewer failures in a row: walk on
        why = reach.lost(base, _DeadBrowserPage(), reach.LOST_RUN)
    finally:
        srv.shutdown()
        srv.server_close()
    assert why.startswith(f"{reach.LOST_RUN} pages in a row did not open") and "the browser failed" in why, why


def test_reach_walks_a_server_of_its_own(tmp_path, monkeypatch):
    monkeypatch.setattr(walk_golden, "stop_on_signal", lambda: None)  # keep pytest's own SIGTERM/SIGHUP handlers
    (tmp_path / "clone").mkdir()
    (tmp_path / "clone" / "config.json").write_text(json.dumps({"base_url": "http://127.0.0.1:9"}))
    (tmp_path / "server.py").write_text(
        "import sys, json\nfrom http.server import BaseHTTPRequestHandler, HTTPServer\n"
        "class H(BaseHTTPRequestHandler):\n"
        "    def log_message(self, *a): pass\n"
        "    def do_GET(self):\n"
        "        b = json.dumps({'contract': '1', 'sha': 'x'}).encode()\n"
        "        self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers()\n"
        "        self.wfile.write(b)\n"
        "HTTPServer(('127.0.0.1', int(sys.argv[sys.argv.index('--port') + 1])), H).serve_forever()\n")
    url, procs = reach.own_server(tmp_path, "http://127.0.0.1:9")
    try:
        assert procs and url != "http://127.0.0.1:9", url
    finally:
        walk_golden._stop_servers(procs)
