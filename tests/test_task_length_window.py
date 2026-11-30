"""Task bar: V19 length window (15 to 80 golden actions; scroll, hover and wait not counted)."""
import sys
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(BC / "skills" / "validate-benchmark" / "scripts"))
import check_tasks as ct  # noqa: E402


def _task(n_clicks, n_scrolls=0, extra=None):
    gold = [{"click": f"b{i}"} for i in range(n_clicks)] + [{"scroll": 300}] * n_scrolls + (extra or [])
    return {"id": "t", "goal": "g", "start": "/", "max_steps": 400, "step_by_step": ["s"], "golden": gold,
            "evals": [{"type": "jmespath", "query": "a", "expected_value": 1, "description": "d"}]}


@pytest.mark.parametrize("n,red", [(14, True), (15, False), (50, False), (80, False), (81, True), (1, True)])
def test_length_window_edges(n, red):
    assert bool(ct.check_length(_task(n))) is red


def test_uncounted_steps_do_not_reach_the_floor():
    # 13 golden entries with 3 scrolls count 10, and 30 scrolls never make a short task long
    assert ct.counted_actions(_task(10, 3)) == 10
    assert ct.check_length(_task(10, 30))
    assert ct.check_length(_task(14, extra=[{"hover": "x"}, {"wait": 1}]))


def test_fill_select_key_each_count_one():
    t = _task(12, extra=[{"fill": "f", "text": "x"}, {"select": "s", "option": "o"}, {"key": "Enter"}])
    assert ct.counted_actions(t) == 15 and not ct.check_length(t)


@pytest.mark.parametrize("golden", [None, [], "x"])
def test_no_golden_is_left_to_v1(golden):
    t = _task(1)
    t["golden"] = golden
    assert ct.check_length(t) == []


def test_static_findings_report_v19_warn_and_keep_the_task_replayable():
    found, fit = ct.static_findings(Path("/nonexistent"), [("t", _task(9), None)])
    v19 = [f for f in found if f["check"] == "V19"]
    # length is advice (a WARN row), never a RED that holds the build
    assert [f["verdict"] for f in v19] == ["WARN"] and "15 to 80" in v19[0]["msg"]
    assert [t["id"] for t in fit] == ["t"]   # a short task still replays, so its other checks are reported too


def test_v19_is_listed_and_named():
    assert "V19" in ct.STATIC and "V19" in ct.ORDER and ct.NAMES["V19"] == "length 15-80"


def test_a_proven_port_keeps_its_length(monkeypatch):
    monkeypatch.setattr(ct, "task_modes", lambda root, cfg, fit: {"t": (True,)})
    rows = [{"check": "V19", "verdict": "RED", "task": "t", "msg": "m"},
            {"check": "V1", "verdict": "RED", "task": "t", "msg": "m"}]
    out = ct.port_lenient(Path("/x"), {}, [{"id": "t"}], rows)
    assert [r["verdict"] for r in out] == ["WARN", "RED"]


# replay servers take ports from the request's slot (a sandbox denies every other loopback port)
import socket  # noqa: E402

import walk_golden as wg  # noqa: E402


def _free_block(n):
    """n consecutive free ports, found by binding (the test owns no fixed port)."""
    for lo in range(42000, 43000, n + 2):
        ok = True
        for p in range(lo, lo + n):
            with socket.socket() as s:
                try:
                    s.bind(("127.0.0.1", p))
                except OSError:
                    ok = False
                    break
        if ok:
            return lo
    pytest.skip("no free port block")


@pytest.fixture(autouse=True)
def _release_leases():
    yield
    import port_lease
    for p in list(port_lease._HELD):
        port_lease.release(p)


def test_replay_ports_come_from_the_range_and_skip_main_and_base_url():
    lo = _free_block(6)
    cfg = {"ports": {"main": lo, "range": [lo, lo + 5]}, "base_url": f"http://127.0.0.1:{lo + 1}"}
    assert wg._replay_ports(cfg, 3) == [lo + 2, lo + 3, lo + 4]


def test_replay_ports_skip_a_busy_port_and_stop_at_the_range_end():
    lo = _free_block(4)
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", lo + 1))
        busy.listen()
        assert wg._replay_ports({"ports": {"range": [lo, lo + 3]}}, 9) == [lo, lo + 2, lo + 3]


@pytest.mark.parametrize("cfg", [{}, {"ports": {}}, {"ports": {"range": [1]}}, {"ports": {"range": ["a", "b"]}},
                                 {"ports": "x"}])
def test_no_usable_range_keeps_any_free_port(cfg):
    assert wg._replay_ports(cfg, 2) is None


def test_v16_red_text_no_longer_sends_the_model_to_server_cmd_first():
    src = Path(wg.__file__).read_text()
    assert "Fix server_cmd in clone/config.json" not in src and "outside clone/config.json ports.range" in src
