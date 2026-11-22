"""compare_sheet reports a screen whose page throws, overflows its stack or draws nothing while it is shot.

A screen can render nothing because of a JS error (a view chain that renders itself forever) and builders dismissed it
as a low look score. The shots below are real: a local server and the real browser compare_sheet uses."""
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import compare_sheet  # noqa: E402

pytest.importorskip("playwright.sync_api")

PAGES = {
    # an uncaught recursion in the render chain: the body stays empty and the page throws RangeError
    "/loop": "<html><body><div id=app></div><script>function view(n){ return view(n + 1) + '<b>x</b>' }"
             "document.getElementById('app').innerHTML = view(0)</script></body></html>",
    # the same recursion caught by an error boundary that logs it, as React does: only the console shows it
    "/caught": "<html><body><div id=app></div><script>function view(n){ return view(n + 1) }"
               "try { view(0) } catch (e) { console.error(e) }</script></body></html>",
    # an empty body: no text, no image, no control
    "/blank": "<html><body><div id=app></div><div style='height:40px'></div></body></html>",
    # a normal screen; its console errors (a missing image, a logged message) are not faults
    "/ok": "<html><body><h1>Worklist</h1><table><tr><td>Row 1</td></tr></table><img src='/missing.png' "
           "width=10 height=10><script>console.error('analytics offline')</script></body></html>",
    # drawn screens the DOM check alone reads as empty: text inside a shadow root, a screen drawn only
    # with CSS, text drawn by ::before, an icon link named only by aria-label
    "/shadow": "<html><body><x-screen></x-screen><script>customElements.define('x-screen', class extends HTMLElement {"
               "connectedCallback(){ this.attachShadow({mode:'open'}).innerHTML = '<h1>Worklist</h1><table><tr><td>"
               "Row 1</td></tr></table>' } })</script></body></html>",
    "/cssonly": "<html><body><div style='width:600px;height:300px;background:linear-gradient(#036,#9cf)'></div>"
                "</body></html>",
    "/pseudo": "<html><head><style>#t::before{content:'Worklist';font:32px sans-serif}</style></head><body>"
               "<div id=t></div></body></html>",
    "/emptytext": "<html><body><a href='#' aria-label='Home' style='display:block;width:48px;height:48px;"
                  "background:#036'></a></body></html>",
    # a drawn screen whose background fetch rejects after it drew: RED, but not "blank"
    "/rej": "<html><body><h1>Worklist</h1><script>fetch('/api/nope').then(r => r.json())</script></body></html>",
}


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, kind="text/html"):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        page = PAGES.get(self.path.split("?")[0])
        self._send(200, page) if page else self._send(404, "not found", "text/plain")

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self._send(200, "{}", "application/json")


@pytest.fixture(scope="module")
def base():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = ThreadingHTTPServer(("127.0.0.1", port), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}"
    srv.shutdown()
    srv.server_close()


def _faults(base, tmp_path, route, sid="s005"):
    items = [(sid, route)]
    shots = compare_sheet.shoot(base, items, tmp_path)
    assert isinstance(shots[sid], dict), shots  # the screen opened and was shot
    return compare_sheet.page_faults(tmp_path, items, shots)


@pytest.mark.parametrize("route", ["/loop", "/caught"])
def test_a_screen_whose_render_recurses_forever_gets_a_red_line_naming_it_and_the_error(base, tmp_path, route):
    lines = _faults(base, tmp_path, route)
    assert len(lines) == 1, lines
    assert lines[0].startswith(f"RED s005 {route}: the page "), lines
    assert "Maximum call stack" in lines[0], lines
    assert "Owner: the lead" in lines[0] and "--screens s005 --pair" in lines[0], lines


def test_a_screen_that_draws_an_empty_body_gets_a_red_line(base, tmp_path):
    lines = _faults(base, tmp_path, "/blank", "s007")
    assert len(lines) == 1 and lines[0].startswith("RED s007 /blank: the page drew an empty body"), lines


@pytest.mark.parametrize("route", ["/ok", "/shadow", "/cssonly", "/pseudo", "/emptytext"])
def test_a_drawn_screen_gets_no_new_line_even_with_console_noise(base, tmp_path, route):
    assert _faults(base, tmp_path, route) == []


def test_a_drawn_screen_that_throws_later_gets_a_red_line_that_does_not_call_it_blank(base, tmp_path):
    lines = _faults(base, tmp_path, "/rej")
    assert len(lines) == 1 and lines[0].startswith("RED s005 /rej: the page threw an uncaught error after drawing"), lines
    assert "blank" not in lines[0] and "fetch of a route the server does not serve" in lines[0], lines


def test_shoot_and_score_prints_the_red_line(tmp_path, monkeypatch, capsys):
    """The wiring: removing the page_faults print in _shoot_and_score must fail this."""
    from types import SimpleNamespace  # noqa: PLC0415
    fault = {"png": None, "text": "", "elements": 0, "blank": True, "thrown": ["RangeError: Maximum call stack size "
                                                                              "exceeded"], "console_errors": []}
    monkeypatch.setattr(compare_sheet, "free_port", lambda cfg: 1)
    monkeypatch.setattr(compare_sheet, "wait_up", lambda base, srv: True)
    monkeypatch.setattr(compare_sheet, "shoot", lambda base, items, out, root=None: {"s005": fault})
    monkeypatch.setattr(compare_sheet, "pair", lambda root, items, shots: [])
    rc = compare_sheet._shoot_and_score(tmp_path, SimpleNamespace(pair=True), {}, {"start": "true"},
                                        [("s005", "/loop")], {"s005"}, tmp_path)
    out = capsys.readouterr().out
    assert rc == 0 and "RED s005 /loop: the page threw" in out and "Maximum call stack" in out, out


def test_the_red_line_names_the_fanout_unit_that_owns_the_screen(tmp_path, monkeypatch):
    (tmp_path / "clone" / "private" / "fanout").mkdir(parents=True)
    (tmp_path / "clone" / "private" / "fanout" / "groups.json").write_text('{"g1": ["T01"], "g2": ["T02"]}')
    import fanout  # noqa: PLC0415
    monkeypatch.setattr(fanout, "types_of", lambda root: {"T01": {"workflow": True, "screens": ["s002"]},
                                                          "T02": {"workflow": False, "screens": ["s005"]}})
    shots = {"s005": {"png": None, "text": "", "elements": 0, "blank": True, "thrown": [], "console_errors": []}}
    lines = compare_sheet.page_faults(tmp_path, [("s005", "/x")], shots)
    assert "Owner: app/screens/g2.js (units build-g2 and fix-g2)" in lines[0], lines
