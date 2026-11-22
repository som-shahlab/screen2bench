"""compare_sheet survives a ':' that is no :param segment, accepts a resolved record page
only when it is neither the app's not-found page nor a redirect to another screen, takes record ids only from the
named collection's id fields, and tries a capped number of reach URLs. Synthetic values only."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))

def _serve(routes: dict, state: dict):
    """A stub app: /__bench/reset, /__bench/state, and routes {path: (status, html) | ("redirect", path)}; anything
    else is a 404 "Page not found" page (the app's own not-found screen)."""
    import threading  # noqa: PLC0415
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: PLC0415

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _send(self, code: int, body: str, ctype="text/html", loc=None):
            b = body.encode()
            self.send_response(code)
            if loc:
                self.send_header("Location", loc)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self._send(200, "{}", "application/json")

        def do_GET(self):
            if self.path == "/__bench/state":
                return self._send(200, json.dumps(state), "application/json")
            r = routes.get(self.path.split("?")[0])
            if r and r[0] == "redirect":
                return self._send(302, "", loc=r[1])
            if r:
                return self._send(*r)
            return self._send(404, "<html><body><h1>Page not found</h1><a href='/'>Home</a></body></html>")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


@pytest.fixture
def app():
    srvs = []

    def make(routes, state):
        srv, base = _serve(routes, state)
        srvs.append(srv)
        return base
    yield make
    for s in srvs:
        s.shutdown()
        s.server_close()


def _page(t: str) -> tuple[int, str]:
    return 200, f"<html><body><h1>{t}</h1><p>Status open</p></body></html>"


def test_a_colon_outside_a_param_segment_neither_crashes_the_sheet_nor_loses_other_screens(tmp_path, app):
    import compare_sheet  # noqa: PLC0415
    pytest.importorskip("playwright.sync_api")
    base = app({"/calendar": _page("Calendar"), "/records/R7": _page("Record R7")}, {"records": [{"id": "R7"}]})
    assert compare_sheet.param_urls(base, "/calendar?at=10:30", None)[1] == []  # old: ValueError
    shots = compare_sheet.shoot(base, [("s1", "/calendar?at=10:30"), ("s2", "http://127.0.0.1:9/x"),
                                       ("s3", "/records/:id")], tmp_path, tmp_path)
    assert isinstance(shots["s1"], dict) and "Calendar" in shots["s1"]["text"]  # a concrete URL is shot
    assert isinstance(shots["s2"], str)  # its own refusal
    assert isinstance(shots["s3"], dict) and shots["s3"]["url"] == "/records/R7"


def test_a_param_route_skips_a_not_found_page_and_a_redirect_to_another_screen(tmp_path, app):
    import compare_sheet  # noqa: PLC0415
    pytest.importorskip("playwright.sync_api")
    base = app({"/records": _page("All records"), "/records/R2": ("redirect", "/records"),
                "/records/R7": _page("Record R7")},
               {"records": [{"id": "R1"}, {"id": "R2"}, {"id": "R7"}]})  # R1: the app's 404 page
    shot = compare_sheet.shoot(base, [("s3", "/records/:id")], tmp_path, tmp_path)["s3"]
    assert isinstance(shot, dict), shot
    assert shot["url"] == "/records/R7"  # old: /records/R1 (a non-blank "Page not found")


def test_record_ids_come_only_from_the_named_collections_id_fields(app):
    import compare_sheet  # noqa: PLC0415
    state = {"patients": [{"phone_number": "6505550100", "dob": "1990-01-02"}], "orders": [],
             "visits": [{"visit_date": "2024-03-04", "visit_no": "V1", "id": "V9"}]}
    base = app({}, state)
    seen, filled, why = compare_sheet.param_urls(base, "/orders/:id", None)
    assert filled == [] and "orders" in why and "6505550100" not in why  # old: ['/orders/6505550100']
    assert compare_sheet.param_urls(base, "/visits/:id", None)[1] == ["/visits/V9"]
    assert compare_sheet.state_ids(state, "patients") == []  # a phone and a date are no record ids


def test_the_reach_urls_tried_for_one_route_are_capped(tmp_path, app):
    import compare_sheet  # noqa: PLC0415
    base = app({}, {})
    ev = tmp_path / "clone" / "evidence"
    ev.mkdir(parents=True)
    new = ", ".join(f"/records/R{i}" for i in range(20))
    (ev / "reach-20261114T000000Z-1.log").write_text(f"page 1 /: 20 links; new: {new}\n")
    seen, _, _ = compare_sheet.param_urls(base, "/records/:id", tmp_path)
    assert seen == [f"/records/R{i}" for i in range(5)]
