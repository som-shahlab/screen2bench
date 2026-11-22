"""compare_sheet resolves a `:param` route before refusing it (a reach-seen URL of the same shape, else record
ids from /__bench/state), and refuses only when both fail, naming what it tried."""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import compare_sheet  # noqa: E402

pytest.importorskip("playwright.sync_api")


def _app(state: dict, good: set[str]):
    """/__bench/reset, /__bench/state, and /records/<id> drawing a page only for ids in `good`."""
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _send(self, body: str, ctype="text/html"):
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
            if self.path == "/__bench/state":
                return self._send(json.dumps(state), "application/json")
            rid = self.path.rstrip("/").rsplit("/", 1)[-1]
            if self.path.startswith("/records/") and rid in good:
                return self._send(f"<html><body><h1>Record {rid}</h1><p>Status open</p></body></html>")
            return self._send("<html><body></body></html>")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def served():
    srvs = []

    def make(state, good):
        s = _app(state, good)
        srvs.append(s)
        return f"http://127.0.0.1:{s.server_address[1]}"
    yield make
    for s in srvs:
        s.shutdown()
        s.server_close()


def test_a_param_route_is_shot_with_a_seeded_record_id(tmp_path, served):
    # the first id draws nothing (a stale record): the next one is tried until a page renders
    base = served({"records": [{"id": "R1"}, {"id": "R7"}], "users": [{"id": "U1"}]}, {"R7"})
    shots = compare_sheet.shoot(base, [("s002", "/records/:id")], tmp_path, tmp_path)
    assert isinstance(shots["s002"], dict), shots["s002"]
    assert shots["s002"]["url"] == "/records/R7"
    assert "Record R7" in shots["s002"]["text"]


def test_a_param_route_takes_the_url_the_reach_walk_saw(tmp_path, served):
    base = served({}, {"R9"})
    ev = tmp_path / "clone" / "evidence"
    ev.mkdir(parents=True)
    (ev / "reach-20261114T000000Z-1.log").write_text(
        "reach walk (after a reset, every page):\npage 1 /: 3 links and controls; new: /records/R9, /help\n")
    shots = compare_sheet.shoot(base, [("s002", "/records/:id")], tmp_path, tmp_path)
    assert isinstance(shots["s002"], dict), shots["s002"]
    assert shots["s002"]["url"] == "/records/R9"


def test_an_unresolvable_param_route_is_refused_naming_both_attempts(tmp_path, served):
    base = served({"records": [{"id": "R1"}]}, set())
    shots = compare_sheet.shoot(base, [("s002", "/records/:id")], tmp_path, tmp_path)
    msg = shots["s002"]
    assert isinstance(msg, str)
    assert "reach walk" in msg and "/__bench/state" in msg and "R1" in msg


def test_quick_check_warns_on_a_param_route_it_cannot_resolve():
    import quick_check  # noqa: PLC0415
    shots = {"s002": compare_sheet.PARAM_REFUSED + " ...", "s003": {"png": None}}
    lines = quick_check.param_warnings([("s002", "/records/:id"), ("s003", "/")], shots)
    assert len(lines) == 1 and lines[0].startswith("look: WARN s002 /records/:id")
