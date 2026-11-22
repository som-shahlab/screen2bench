"""Honest reach on a time-out (reach.py).

A walk cut by --timeout still runs the fold (visibility) check over the pages it reached, so a screen opened only
from below the fold on a walked page is reported, as a WARN (a page the walk never reached may open it in view), and
the run prints `WARN reach timed out after N pages: results cover only those pages`. A timed walk that skipped the
check would print neither line.
"""
from __future__ import annotations

import http.server
import json
import sys
import threading
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import reach  # noqa: E402

TIMED_OUT = "WARN reach timed out after "


def _name(n: int) -> str:  # letters only, so every chain page is its own route shape
    return chr(97 + n // 26) + chr(97 + n % 26)


@pytest.fixture
def fold_app():
    """/ links a 200-page chain at the top (so a tiny timeout cuts the walk) and /deep only at y~2000, below the
    first 720 px."""
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path in ("/", ""):
                body = ("<a href='/p/aa'>next</a><div style='height:2000px'>long content</div>"
                        "<a href='/deep'>Deep screen</a>")
            elif self.path == "/deep":
                body = "<h1>Deep screen</h1>"
            else:
                here = self.path.rsplit("/", 1)[-1]
                n = (ord(here[0]) - 97) * 26 + ord(here[1]) - 97 + 1
                body = f"<a href='/p/{_name(n)}'>next</a>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(f"<html><body>{body}</body></html>".encode())

        def do_POST(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_a_timed_walk_still_reports_a_below_the_fold_entry_and_says_it_timed_out(tmp_path, fold_app, monkeypatch):
    (tmp_path / "clone" / "trace").mkdir(parents=True)
    (tmp_path / "clone" / "trace" / "screens.md").write_text("s001 | / | start\ns002 | /deep | deep\n")
    monkeypatch.setattr(reach, "ROUTE_S", 2)   # the forced tiny timeout: the walk gets 2 s, not the 15 s floor
    out: list[str] = []
    log: list[str] = []
    code = reach._check(tmp_path, fold_app, out, log, 2)
    assert any(ln.startswith("time limit: stopped after") for ln in log), log
    fold = [ln for ln in out if "below the fold: s002 open only from /" in ln]
    assert fold and all(ln.startswith("WARN") for ln in fold), out
    assert any(ln.startswith(TIMED_OUT) and "results cover only those pages" in ln and "--timeout" in ln
               for ln in out), out
    assert code == 0 and "RESULT: GREEN" in out, out   # a WARN, never a RED or a hold


def test_a_timed_walk_never_turns_a_recorded_above_fold_entry_into_a_red(tmp_path, monkeypatch):
    """Even where the recording shows the entry above the fold (RED on a whole walk), a timed walk only WARNs and
    writes no Fix first or classes: a page it did not reach may open the screen in view."""
    (tmp_path / "clone" / "trace").mkdir(parents=True)
    (tmp_path / "clone" / "trace" / "screens.md").write_text("s001 | / | start\ns025 | /portal | portal\n")
    monkeypatch.setattr(reach, "types_of", lambda root: {"T11": {"screens": ["s025"], "workflow": True}})
    monkeypatch.setattr(reach, "_built", lambda *a, **k: False)
    monkeypatch.setattr(reach, "render_listed", lambda *a, **k: ([], {}))
    monkeypatch.setattr(reach, "recorded_fold", lambda *a, **k: ("above", 310))

    def fake_crawl(base, routes, fills, log, inview, below, decoys, wall_s=reach.WALL_S, states=None, **_):
        log.append("time limit: stopped after 3 page(s); 9 queued page(s) not walked")
        inview.add(reach.shape(base + "/"))
        reach.VIS_EDGES.append(("/", "/portal", True, -1, 1900, "Open payer portal", False))
        return {"/", "/portal"}
    monkeypatch.setattr(reach, "crawl", fake_crawl)
    out: list[str] = []
    code = reach._check(tmp_path, "http://x.test", out, [], 5)
    fold = [ln for ln in out if "below the fold: s025 open only from /" in ln]
    assert fold and all(ln.startswith("WARN") and "Move the recorded entry" not in ln for ln in fold), out
    assert any(ln.startswith(TIMED_OUT + "3 pages: results cover only those pages") for ln in out), out
    assert code == 0 and not reach.FIX_FIRST, out
    doc = json.loads(next((tmp_path / "clone" / "evidence").glob("built-*.json")).read_text())
    assert doc["visibility"] == {"screens": {}, "fix_first": [], "fix_first_line": "", "timed": True}, doc
