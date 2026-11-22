"""The app template records page views as booleans, reads every reply, and never sends eval-only keys."""
import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

TEMPLATE = Path(__file__).resolve().parents[1] / "bench-clone/skills/build-environment/assets/app-template"


def _port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server():
    port = _port()
    p = subprocess.Popen([sys.executable, str(TEMPLATE / "server.py"), "--port", str(port)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/__bench/health", timeout=1)
            break
        except OSError:
            time.sleep(0.05)
    yield base
    p.terminate()
    p.wait(5)


def _post(base, path, body):
    req = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _state(base):
    req = urllib.request.Request(base + "/__bench/state", headers={"X-Bench": "1"})
    return json.loads(urllib.request.urlopen(req, timeout=5).read())


def test_view_records_boolean_and_reset_clears(server):
    _post(server, "/__bench/reset", {"seed": 0})
    assert "signals" not in _state(server)
    code, page = _post(server, "/api/act", {"type": "view", "route": "/item/I1"})
    assert code == 200 and page["signals"]["viewed"] == {"/item/I1": True}
    _post(server, "/api/act", {"type": "view", "route": "/item/I1"})  # idempotent
    assert _state(server)["signals"]["viewed"] == {"/item/I1": True}
    _post(server, "/__bench/reset", {"seed": 0})
    assert "signals" not in _state(server)


@pytest.mark.parametrize("route", [None, "item/I1", 3])
def test_bad_view_route_is_400(server, route):
    code, reply = _post(server, "/api/act", {"type": "view", "route": route})
    assert code == 400 and "bad view route" in reply["error"]


def test_act_reply_hides_grader_keys(server, monkeypatch):
    sys.path.insert(0, str(TEMPLATE))
    try:
        import server as srv  # noqa: PLC0415
    finally:
        sys.path.pop(0)
    store = srv.Store()
    store.state["_answer"] = "x"
    assert "_answer" in store.act({"type": "view", "route": "/a"})  # the store keeps it for the evals
    assert "_answer" not in srv.public(store.act({"type": "view", "route": "/a"}))
    src = (TEMPLATE / "server.py").read_text()
    assert "self._json(public(store.act(body)))" in src


def test_app_js_reads_every_reply_and_records_no_page_view_by_itself():
    """c14 denials: every task failed the scorer's E5 because opening a side page wrote a view no eval read. A page
    shown records nothing; only a control opening a graded read posts a view."""
    js = (TEMPLATE / "app/app.js").read_text()
    assert "if (r.ok) bench.state = await r.json();" not in js
    assert "await r.json().catch(() => null)" in js
    render = js[js.index("async function render()"):js.index("function load(")]
    assert "bench.act" not in render and "fetch('/api/state')" in render
    assert "type: 'view'" not in js and "a page read is never saved state" in js
