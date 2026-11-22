"""A task with no workflow is a parking bucket of its own and keys use check_tasks' wf_key;
a commit during a check never earns the later commit a clean build line; PARK_VALIDITY switches task moves off; a
running unit lets the reserved stop through only before the finish clock; a server-readiness poll is no wait."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_051_hooks_closeout import CAP, HOOKS, solo  # noqa: E402,F401  (fixture)
from test_051_hooks_freshness import V, _log, _Stale, bench_common, build_hold, check_tasks, git, project  # noqa: E402
import holds  # noqa: E402
import stop_nudge  # noqa: E402


def _moved(r):
    d = r / "clone" / "private" / "drafts"
    return sorted(p.name for p in d.glob("*.json")) if d.is_dir() else []


def _head_line(r):
    return f"build: {git(r, 'rev-parse', 'HEAD')}"


def test_tasks_with_no_workflow_never_cover_each_other(tmp_path):
    r, _ = project(tmp_path, {"t1": "", "t3": "  "})
    _log(r, _head_line(r), [f"RED t3 V2: the golden replay does not pass (step 4){V}"], ["t1", "t3"],
         "check_tasks-20261115T100000Z-1.log")
    note, moved = build_hold._park(r, "the room's end")
    assert moved == 0 and _moved(r) == [] and "t3 (no workflow named)" in note


def test_workflow_keys_are_check_tasks_keys(tmp_path):
    r, _ = project(tmp_path, {"t1": "WF-Intake ", "t2": "intake"})
    _log(r, _head_line(r), [f"RED t2 V5: a run that skips step 2 still passes{V}"], ["t1", "t2"],
         "check_tasks-20261115T100000Z-1.log")
    assert build_hold._park(r, "the room's end")[1] == 1 and _moved(r) == ["t2.red.json"]
    assert check_tasks._wf_key is bench_common.wf_key


def test_a_commit_during_the_check_never_earns_the_later_commit_a_clean_line(tmp_path, monkeypatch):
    r, first = project(tmp_path, {"t1": "w"})
    _Stale.sha = first
    monkeypatch.setattr(check_tasks, "Env", _Stale)
    start = bench_common.build_snapshot(r)
    assert check_tasks.tested_build(r, "http://x", True, {"working_tree": True}, start) == f"build: {first[:12]}"
    (r / "app.js").write_text("edited while the replays ran")
    git(r, "commit", "-qam", "c2")
    line = check_tasks.tested_build(r, "http://x", True, {"working_tree": True}, start)
    assert line == f"build: {first[:12]}" + bench_common.DIRTY_NOTE and bench_common.clean_build(line) is None
    start2 = bench_common.build_snapshot(r)
    (r / "app.js").write_text("uncommitted edit during the check")
    assert bench_common.clean_build(check_tasks.tested_build(r, "http://x", True, {"working_tree": True}, start2)) is None


@pytest.mark.parametrize("on", [True, False])
def test_park_validity_switch(tmp_path, monkeypatch, on):
    monkeypatch.setattr(build_hold, "PARK_VALIDITY", on)
    r, _ = project(tmp_path, {"t1": "w", "t2": "w"})
    _log(r, _head_line(r), [f"RED t2 V5: a run that skips step 2 still passes{V}"], ["t1", "t2"],
         "check_tasks-20261115T100000Z-1.log")
    note, moved = build_hold._park(r, "the room's end")
    assert (moved, _moved(r)) == ((1, ["t2.red.json"]) if on else (0, []))
    assert on or "parking off" in (r / "STATUS.md").read_text()


def test_a_running_unit_past_the_finish_clock_gets_the_close_out(solo, monkeypatch):
    r, calls = solo
    unit = {"background_tasks": [{"type": "local_agent", "status": "running"}], "transcript_path": ""}
    holds.update(r, f"{stop_nudge.STOP_BLOCKS}:{holds.segment(r)}", lambda _: CAP - 2)
    monkeypatch.setattr(holds, "past_finish", lambda root, transcript="": (110.0, 120.0))
    assert stop_nudge.solo_stop(r, unit).startswith("CLOSE OUT") and calls == [True]


POLLS = ["until curl -sf http://127.0.0.1:3002/health; do sleep 1; done",
         "nohup python3 server.py --port 9012 > clone/.server.log 2>&1 &\nuntil curl -s localhost:9012 >/dev/null; do sleep 0.5; done"]


@pytest.mark.parametrize("cmd,blocked", [(c, False) for c in POLLS] + [("sleep 30; tail -3 x.log", True)])
def test_a_readiness_poll_is_no_wait_under_a_long_default(tmp_path, cmd, blocked):
    r, _ = project(tmp_path, {"t1": "w"})
    data = {"tool_name": "Bash", "cwd": str(r), "tool_input": {"command": cmd, "description": "d"}}
    env = {**os.environ, "BASH_DEFAULT_TIMEOUT_MS": "600000"}
    rc = subprocess.run([sys.executable, str(HOOKS / "guard.py")], input=json.dumps(data), capture_output=True,
                        text=True, env=env).returncode
    assert (rc == 2) == blocked
