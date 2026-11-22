"""One reach walk per project at a time. A second walk on the same project waits for the first
(then reuses its result when the files are the same) or, with --skip-if-running, exits at once; it never stacks a
second browser (stacked background walks can run memory past the machine's ceiling)."""
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import reach  # noqa: E402

HOLD = textwrap.dedent("""
    import fcntl, os, sys, time
    fh = open(sys.argv[1], "a+")
    fcntl.flock(fh, fcntl.LOCK_EX)
    fh.seek(0); fh.truncate(); fh.write(f"{os.getpid()}\\n"); fh.flush()
    print("held", flush=True)
    time.sleep(float(sys.argv[2]))
""")


@pytest.fixture
def proj(tmp_path, monkeypatch):
    r = tmp_path / "ws"
    (r / "clone" / "private").mkdir(parents=True)
    calls = []
    monkeypatch.setattr(reach, "_check", lambda root, base, out, log, t: calls.append(time.time()) or 0)
    return r, calls


def holder(r, seconds):
    p = subprocess.Popen([sys.executable, "-c", HOLD, str(r.joinpath(*reach.LOCK)), str(seconds)],
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "held"
    return p


def test_a_second_crawl_with_skip_if_running_exits_at_once_without_crawling(proj, capsys):
    r, calls = proj
    p = holder(r, 5)
    try:
        t0 = time.time()
        assert reach.main([str(r), "--base-url", "http://127.0.0.1:9", "--again", "--skip-if-running"]) == 0
        assert time.time() - t0 < 2 and calls == []
        assert "another reach walk of this project is running; this one is skipped" in capsys.readouterr().out
    finally:
        p.kill()
        p.wait()


def test_a_second_crawl_waits_for_the_first_then_runs(proj, capsys):
    r, calls = proj
    p = holder(r, 1.5)
    t0 = time.time()
    assert reach.main([str(r), "--base-url", "http://127.0.0.1:9", "--again"]) == 0
    p.wait()
    assert len(calls) == 1 and calls[0] - t0 >= 1.0
    out = capsys.readouterr().out
    assert f"(pid {p.pid}); waiting for it to end" in out


def test_with_no_other_crawl_it_runs_at_once_and_frees_the_lock(proj):
    r, calls = proj
    assert reach.main([str(r), "--base-url", "http://127.0.0.1:9", "--again"]) == 0
    assert len(calls) == 1
    fh = reach.single_flight(r, wait=False)   # released when main returned
    assert fh is not None
    assert reach.single_flight(r, wait=False) is None   # and held while this one has it
    fh.close()


@pytest.mark.parametrize("screens,code,ran", [("s001", 0, [1]), ("", 1, [])])
def test_a_per_screen_compare_shoots_beside_a_crawl_and_a_full_one_waits(proj, capsys, monkeypatch, screens, code, ran):
    """Walks run in the background; a per-screen compare shoots beside one at once, a full compare (it walks too)
    still waits for the walk lock, so two walks never stack."""
    import json
    import compare_sheet
    r, calls = proj
    monkeypatch.setattr(reach, "LOCK_WAIT_S", 0.6)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    (r / "CONTRACT.json").write_text(json.dumps({"start": "false"}))
    monkeypatch.setattr(compare_sheet, "screens", lambda root: [("s001", "/")])
    monkeypatch.setattr(compare_sheet, "_shoot_and_score", lambda *a: calls.append(1) or 0)
    p = holder(r, 6)
    try:
        t0 = time.time()
        assert compare_sheet.main([str(r)] + (["--screens", screens] if screens else [])) == code
        assert time.time() - t0 < 3 and calls == ran
        assert ("beside it" if screens else "skipped") in capsys.readouterr().out
    finally:
        p.kill()
        p.wait()


def test_two_compares_never_run_at_once(proj, monkeypatch):
    """Two compares share a port pick and scores.json; they queue on the compare lock."""
    import fcntl
    import json
    import compare_sheet
    r, calls = proj
    monkeypatch.setattr(reach, "LOCK_WAIT_S", 0.6)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    (r / "CONTRACT.json").write_text(json.dumps({"start": "false"}))
    monkeypatch.setattr(compare_sheet, "screens", lambda root: [("s001", "/")])
    monkeypatch.setattr(compare_sheet, "_shoot_and_score", lambda *a: calls.append(1) or 0)
    out = r / "clone" / "private" / "compare"
    out.mkdir(parents=True, exist_ok=True)
    with open(out / ".compare.lock", "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        assert compare_sheet.main([str(r), "--screens", "s001"]) == 1 and calls == []
    assert compare_sheet.main([str(r), "--screens", "s001"]) == 0 and calls == [1]


@pytest.mark.parametrize("tool", ["reach", "compare_sheet"])
def test_a_wait_on_a_held_lock_times_out_with_a_clear_skip_line(proj, capsys, monkeypatch, tool):
    """A walk stuck holding the lock must not hang every later walk for good, and compare_sheet's shots and walk must
    not take a second browser beside a running walk: both wait at most LOCK_WAIT_S on the one project lock."""
    import json
    import compare_sheet
    r, calls = proj
    monkeypatch.setattr(reach, "LOCK_WAIT_S", 0.6)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    (r / "CONTRACT.json").write_text(json.dumps({"start": "false"}))
    monkeypatch.setattr(compare_sheet, "screens", lambda root: [("s001", "/")])
    monkeypatch.setattr(compare_sheet, "_shoot_and_score", lambda *a: calls.append(1) or 0)
    p = holder(r, 6)
    try:
        t0 = time.time()
        if tool == "reach":
            assert reach.main([str(r), "--base-url", "http://127.0.0.1:9", "--again"]) == 0
        else:
            assert compare_sheet.main([str(r)]) == 1
        assert time.time() - t0 < 3 and calls == []
        assert "skipped" in capsys.readouterr().out
    finally:
        p.kill()
        p.wait()
    if tool == "compare_sheet":
        assert compare_sheet.main([str(r)]) == 0 and calls == [1]   # free again: it runs
