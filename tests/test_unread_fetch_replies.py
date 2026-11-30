"""A fetch whose reply carries Cache-Control: no-store and that the page never reads stays open in Chromium
(requestfinished never fires; the same reply without no-store finishes unread), so a page that waits
for network idle never settles. A build's server may send no-store on every reply. walk_golden lists it (V18 WARN),
nothing else."""
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(BC / "skills" / "validate-benchmark" / "scripts"))
import walk_golden  # noqa: E402

PAGE = b"""<!doctype html><body>
<button id=unread onclick="fetch('/api/state',{method:'PUT',body:'x'})">u</button>
<button id=read onclick="fetch('/api/read',{method:'PUT',body:'x'}).then(r=>r.json())">r</button>
<button id=nolen onclick="fetch('/api/chunked',{method:'PUT',body:'x'})">c</button>
<button id=empty onclick="fetch('/api/empty',{method:'POST',body:'x'})">e</button>
<button id=head onclick="fetch('/api/head',{method:'HEAD'})">h</button>
<button id=beacon onclick="navigator.sendBeacon('/api/beacon','x')">b</button>
<button id=keep onclick="fetch('/api/keep',{method:'POST',body:'x',keepalive:true})">k</button>
<button id=xhr onclick="var x=new XMLHttpRequest();x.open('PUT','/api/xhr');x.send('x')">x</button>
</body>"""
BODY = b'{"ok": true, "pad": "' + b"y" * 2000 + b'"}'


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _reply(self, code=200, body=BODY, length=True, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if length:
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")   # as a build's server may send on every reply
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _drain(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            self.rfile.read(n)

    def do_GET(self):
        self._reply(body=PAGE, ctype="text/html") if self.path == "/" else self._reply()

    def do_HEAD(self):
        self._reply()

    def do_PUT(self):
        self._drain()
        if self.path == "/api/chunked":
            self.close_connection = True
            return self._reply(length=False)
        self._reply()

    def do_POST(self):
        self._drain()
        self._reply(204, b"") if self.path == "/api/empty" else self._reply()


@pytest.fixture(scope="module")
def page():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    pw, browser = walk_golden.open_browser()
    pg = walk_golden.new_page(browser, {"viewport": [800, 600]})
    pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/")
    yield pg
    browser.close()
    pw.stop()
    srv.shutdown()


def test_only_the_unread_sized_fetch_reply_is_listed(page):
    for b in ("read", "nolen", "empty", "head", "beacon", "keep", "xhr", "unread"):
        page.click(f"#{b}")
    page.wait_for_timeout(300)
    # a keepalive fetch left unread holds the network open the same way (Playwright cannot tell it apart), so it is
    # listed too; beacons, xhr, no-length, 204, HEAD and read replies are not
    assert walk_golden.unread_replies(page, horizon_ms=1500) == ["POST /api/keep", "PUT /api/state"]


def test_a_page_that_reads_every_reply_lists_nothing(page):
    page.reload()
    page._unread.clear()
    page.click("#read")
    page.wait_for_timeout(300)
    assert walk_golden.unread_replies(page, horizon_ms=500) == []


def test_every_passing_golden_replay_gets_a_v18_row():
    """With no row for a clean task, check_tasks reports V18 "not run ... not passed" for it."""
    assert walk_golden.v18_row("t1", [])["verdict"] == "GREEN"
    w = walk_golden.v18_row("t1", ["PUT /api/state"])
    # an unread reply keeps the network busy, so a replay that settles on network idle waits ~10 s per step:
    # a RED that holds the build (BAR) and never parks the task
    assert w["verdict"] == "RED" and w["check"] == "V18" and "PUT /api/state" in w["msg"]
    import check_tasks
    assert check_tasks.red_class("V18", w["msg"]) == check_tasks.BAR and "never by changing the task" in w["msg"]
    src = Path(walk_golden.__file__).read_text()
    # emitted for every passing golden replay; collected per task, then v18_rows makes a line every task
    # leaves unread one environment-wide row (task '*')
    assert "unread[tid] = a.res.get('unread') or []" in src and "rows += v18_rows(unread, app_wide)" in src


def test_check_tasks_reports_no_v18_not_run_for_a_clean_task(monkeypatch, tmp_path):
    """Through check_tasks: a clean golden replay's v18_row covers the task, so dynamic_findings adds
    no "not run ... not passed" WARN for V18."""
    import check_tasks
    tasks = [{"id": "t1"}, {"id": "t2"}]

    def fake(root, ts, log, **kw):
        rows = [{"check": c, "verdict": "GREEN", "task": t["id"], "msg": "ok"}
                for c in check_tasks.DYNAMIC if c != "V18" for t in ts]
        return rows + [walk_golden.v18_row(t["id"], []) for t in ts]
    monkeypatch.setattr(walk_golden, "check_counterexamples", fake)
    rows, ran = check_tasks.dynamic_findings(tmp_path, tasks, None, {})
    v18 = [r for r in rows if r["check"] == "V18"]
    assert ran and len(v18) == 2 and all(r["verdict"] == "GREEN" for r in v18), v18
