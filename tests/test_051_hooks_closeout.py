"""Close-out. Fire-tested on the Claude Code CLI (headless `claude -p`, subscription,
CLAUDE_CODE_STOP_HOOK_BLOCK_CAP=4, a Stop hook that always blocks): with a Bash call between blocks 12 blocks were
held, with a Read call 9 (both until the hook stopped blocking); with no tool call the 5th block was overridden and the
session ended. So a Bash or Read call restarts the CLI's row, and stop_nudge's count restarts on the same calls
(post_tool), staying at or ahead of the CLI's row. Replaying 0.49.1's stop sequence (minute, tool calls, Bash/Read
calls before each block; masked) gives no reserved close-out before the room's end; a run of no-tool blocks still gets
it at block CAP-1, before the CLI overrides. Also: --repair named at the first RED task check log, a running unit lets
the reserved stop through, a DONE write says to stop wakeups, and a no-timeout Bash wait is a foreground wait when
BASH_DEFAULT_TIMEOUT_MS is over 2 minutes."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1] / "bench-clone" / "hooks"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_hold  # noqa: E402
import holds  # noqa: E402
import post_tool  # noqa: E402
import stop_nudge  # noqa: E402
from test_051_hooks_freshness import V, _log, git, project  # noqa: E402

# 0.49.1, every Stop-hook block of the session: minute:tool calls before it:Bash or Read calls among them
SEQ_0491 = ("14.2:90:68 14.3:2:2 15.6:7:7 15.8:3:2 17.2:11:9 23.4:61:52 24.4:13:13 24.7:3:2 25.8:19:18 25.8:0:0 "
            "27.2:5:5 27.2:0:0 29.5:19:18 29.6:1:1 30.6:10:9 39.4:45:45 40.3:12:6 40.3:0:0 43.0:2:1 43.5:4:4 43.6:0:0 "
            "44.1:6:5 88.0:134:122 89.7:8:6 89.9:2:1 90.1:5:2 91.2:8:8 91.5:2:2 93.9:61:60 98.3:48:46 98.7:5:5 "
            "98.7:0:0 99.0:2:2 99.2:1:1 99.2:0:0 99.3:0:0 99.3:0:0 99.5:1:1 99.5:0:0 99.6:0:0 99.6:0:0 99.7:0:0 "
            "99.8:1:1 99.8:0:0 99.9:0:0 100.2:7:7 100.2:0:0 100.5:3:3 100.6:0:0 100.6:0:0")
CAP = 30   # the build's CLAUDE_CODE_STOP_HOOK_BLOCK_CAP
ROOM_END_MIN = 112   # 0.49.1: cap 120 - ROOM_END_MIN 8


@pytest.fixture
def solo(tmp_path, monkeypatch):
    r, _ = project(tmp_path, {"t1": "w1"})
    calls = []

    def closeout(root, data, again=False, reserved=False):
        calls.append(reserved)
        return "CLOSE OUT" if reserved else ""
    monkeypatch.setattr(stop_nudge, "_solo_stop", lambda root, data: "held: the next item")
    monkeypatch.setattr(build_hold, "closeout_stop", closeout)
    monkeypatch.setattr(build_hold, "block_cap", lambda: CAP)
    monkeypatch.setattr(build_hold, "check_running", lambda data: False)
    monkeypatch.setattr(holds, "goal", lambda root, transcript="": "")
    return r, calls


WALKS = {"clock": 0, "timeouts": 0}   # the last _replay's freshness clock checks and budget overruns


def _replay(r, seq, data=None):
    """[(minute, hook text, hook count, CLI row)] per block; the CLI's row restarts on any tool call. Each stop is a
    fresh hook process (hooks.json runs `python3 stop_nudge.py`), so each gets its own freshness budget; a walk that
    still runs past it fails the replay, so a hold's absence is never the budget running out."""
    out, row = [], 0
    key = f"{stop_nudge.STOP_BLOCKS}:{holds.segment(r)}"
    WALKS.update(clock=0, timeouts=0)
    real = build_hold._verdicts_clock

    def clock():
        WALKS["clock"] += 1
        try:
            real()
        except build_hold.VerdictsTimeout:
            WALKS["timeouts"] += 1
            raise
    build_hold._verdicts_clock = clock
    try:
        for ev in seq.split():
            m, n, br = ev.split(":")
            for _ in range(int(br)):
                stop_nudge.tool_call(r, "Bash")
            for _ in range(int(n) - int(br)):
                stop_nudge.tool_call(r, "Agent")   # untested tools never restart this count
            row = 0 if int(n) else row
            build_hold._VERDICTS_T0.clear()   # a new hook process: its own budget
            text = stop_nudge.solo_stop(r, data or {"transcript_path": ""})
            row = row + 1 if text else 0
            out.append((float(m), text, holds.count(r, key), row))
    finally:
        build_hold._verdicts_clock = real
    assert WALKS["timeouts"] == 0, WALKS
    return out


def test_0491_stop_sequence_gets_no_close_out_before_the_rooms_end(solo):
    r, calls = solo
    got = _replay(r, SEQ_0491)
    assert all(t for _, t, _, _ in got)                                # every stop held, none passed
    assert not any(calls), [m for (m, *_), c in zip(got, calls) if c]   # 0.50: reserved at minute 100.6 (block 28)
    assert max(m for m, *_ in got) < ROOM_END_MIN
    assert all(n >= row for _, _, n, row in got)                       # the count never falls behind the CLI's row


def test_a_run_of_no_tool_blocks_still_closes_out_before_the_cli_overrides(solo):
    r, calls = solo
    got = _replay(r, "1.0:3:3 " + " ".join(["2.0:0:0"] * CAP))
    first = next(i for i, (_, t, _, _) in enumerate(got) if t.startswith("CLOSE OUT"))
    assert first == CAP - 2 and got[first][3] < CAP     # block CAP-1, while the CLI still honours blocks


def test_untested_tools_keep_the_count(solo):
    r, _ = solo
    got = _replay(r, "1.0:0:0 1.1:0:0 1.2:4:0")   # only Edit/Agent-like calls: the count keeps running ahead
    assert [n for *_, n, _ in got] == [1, 2, 3]


def test_a_running_unit_lets_the_reserved_stop_through(solo):
    r, calls = solo
    unit = {"background_tasks": [{"type": "local_agent", "status": "running", "description": "task-wf-1 repair"}],
            "transcript_path": ""}
    holds.update(r, f"{stop_nudge.STOP_BLOCKS}:{holds.segment(r)}", lambda _: CAP - 2)
    assert stop_nudge.solo_stop(r, unit) == "" and not calls


def test_post_tool_restarts_the_count_on_a_main_thread_bash_call(solo, monkeypatch):
    r, _ = solo
    key = f"{stop_nudge.STOP_BLOCKS}:{holds.segment(r)}"
    holds.update(r, key, lambda _: 7)
    data = {"tool_name": "Bash", "hook_event_name": "PostToolUse", "cwd": str(r), "tool_input": {"command": "ls"}}
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(json.dumps(data)))
    post_tool.main()
    assert holds.count(r, key) == 0


def test_repair_is_named_at_the_first_red_task_check_log(tmp_path):
    r, head = project(tmp_path, {"t1": "w1", "t2": "w1", "t3": "w2", "t4": "w2"})
    ids = ["t1", "t2", "t3", "t4"]
    v11 = "a reset after the golden replay differs from a fresh reset at ['x.y']: reset must replace all state"
    _log(r, f"build: {head}", [f"RED {t} V11: {v11}{V}" for t in ids], ids, "check_tasks-20261115T100000Z-1.log")
    bash = {"tool_name": "Bash", "tool_input": {"command": "git status"}}
    line = post_tool.repair_line(r, bash)
    assert "fanout.py" in line and "--repair" in line and "t1, t2, t3, t4" in line
    assert "one app fault reds 4 task(s) (V11:" in line and "5x" in line
    assert post_tool.repair_line(r, bash) == ""   # once per log


def _claim(r, unit, *paths):
    import time as _t
    d = Path(git(r, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    d.mkdir(parents=True, exist_ok=True)
    (d / unit).write_text(f"{int(_t.time())}\n" + "\n".join(str(x) for x in paths) + "\n")


RED_T1 = "RED t1 V2: the golden replay does not pass (step 2)"


def test_repair_is_not_named_for_a_units_dirty_in_loop_task_check(tmp_path):
    # a unit's --task check in the shared checkout while another unit has an uncommitted edit is
    # stale; fanout --repair would print no unit for it and its step 3 says to wait, so no --repair line
    import bench_common
    import fanout
    r, head = project(tmp_path, {"t1": "w", "t2": "w"})
    (r / "app.js").write_text("another unit's screen, mid-edit")
    line = bench_common.build_note(r, {"sha": head})
    assert bench_common.clean_build(line) is None
    _log(r, line, [RED_T1 + V], ["t1"], "check_tasks-20261115T100000Z-1.log")
    assert post_tool.repair_line(r, {"tool_name": "Bash"}) == ""
    _, fresh, stale = fanout.failing_goldens(r, fanout.task_files_by_id(r))
    assert not fresh and [i["id"] for i in stale] == ["t1"]


@pytest.mark.parametrize("owner", ["task", "fix"])
def test_repair_is_not_named_for_a_task_a_live_unit_is_repairing(tmp_path, owner):
    r, head = project(tmp_path, {"t1": "w", "t2": "w"})
    if owner == "task":
        _claim(r, "task-t1", r / "clone" / "tasks" / "t1.json")
    else:
        (r / "clone" / "private" / "fanout").mkdir(parents=True)
        (r / "clone" / "private" / "fanout" / "fix-g1.md").write_text("# Unit fix-g1\n- task `t1`: step 2 fails\n")
        _claim(r, "fix-g1", r / "app" / "screens" / "g1.js")
    _log(r, f"build: {head}", [RED_T1 + V, "RED t2 V2: the golden replay does not pass (step 3)" + V], ["t1", "t2"],
         "check_tasks-20261115T100000Z-1.log")
    line = post_tool.repair_line(r, {"tool_name": "Bash"})
    assert "--repair" in line and "RED on 1 task(s) (t2)." in line   # only the task --repair gives a unit


def test_a_done_write_says_to_stop_pending_wakeups(tmp_path):
    r, _ = project(tmp_path, {"t1": "w1"})
    (r / "STATUS.md").write_text("# Status\nState: DONE\nComplete: yes\n")
    data = {"tool_name": "Edit", "tool_input": {"file_path": str(r / "STATUS.md")}}
    assert "Stop any wakeup" in post_tool.done_write_line(r, data)
    (r / "STATUS.md").write_text("# Status\nState: BUILDING\n")
    assert post_tool.done_write_line(r, data) == ""


def test_the_done_hold_says_the_rooms_end_is_not_a_wait_target():
    src = (HOOKS / "build_hold.py").read_text()
    assert "The room's end is not a time to wait " in src and "for: until then each minute is for the fix" in src


# 0.49.1's foreground waits sent with no `timeout` (BASH_DEFAULT_TIMEOUT_MS=600000 in that run), masked
WAITS_0491 = ["sleep 60; cd ws; python3 -c 'print(1)'",
              "nohup python3 check_tasks.py --task a b > clone/evidence/x.log 2>&1 &\nsleep 150; tail -5 clone/evidence/x.log",
              "cd ws; sleep 300; tail -4 clone/evidence/reach-head.log; git log --oneline | head -3",
              "cd ws; bash commit_units.sh lead STATUS.md | tail -1; nohup python3 gates.py ws > g.log 2>&1 &\nsleep 240; tail -15 g.log",
              "sleep 500; cd ws; git log --oneline | head -3; date +%H:%M"]


@pytest.mark.parametrize("cmd", WAITS_0491)
@pytest.mark.parametrize("default_ms,blocked", [("600000", True), ("", False), ("120000", False)])
def test_a_no_timeout_bash_wait_is_foreground_under_a_long_default(tmp_path, cmd, default_ms, blocked):
    r, _ = project(tmp_path, {"t1": "w1"})
    data = {"tool_name": "Bash", "cwd": str(r), "tool_input": {"command": cmd, "description": "d"}}
    env = {k: v for k, v in __import__("os").environ.items() if k != "BASH_DEFAULT_TIMEOUT_MS"}
    if default_ms:
        env["BASH_DEFAULT_TIMEOUT_MS"] = default_ms
    rc = subprocess.run([sys.executable, str(HOOKS / "guard.py")], input=json.dumps(data), capture_output=True,
                        text=True, env=env).returncode
    assert (rc == 2) == blocked


@pytest.mark.parametrize("live", ["fix-g1", "build-g1"])
def test_the_repair_line_and_repair_agree_on_owned_tasks(tmp_path, monkeypatch, capsys, live):
    # fix-g1 (its brief names only t1), or build-g1, is live; t3's step fails on a label recorded
    # on g1's screen, so --repair routes it to fix-g1 and skips it: the line must not name t3. fix-g2's live brief
    # names t2, whose default unit is task-t2: --repair must not spawn task-t2, which the line treats as owned. t4
    # is nobody's: both name it.
    import fanout
    r, head = project(tmp_path, {"t1": "w", "t2": "w", "t3": "w", "t4": "w"})
    fan = r / "clone" / "private" / "fanout"
    fan.mkdir(parents=True)
    if live == "fix-g1":
        (fan / "fix-g1.md").write_text("# Unit fix-g1\n- task `t1`: step 2 fails\n")
    _claim(r, live, r / "app" / "screens" / "g1.js")
    (fan / "fix-g2.md").write_text("# Unit fix-g2\n- task `t2`: step 2 fails\n")
    _claim(r, "fix-g2", r / "app" / "screens" / "g2.js")
    monkeypatch.setattr(fanout, "app_owner", lambda root, label, path, *a, **k: ("g1", ["s001"])
                        if label == "Save g1" else None)
    rows = [f"RED {t} V2: the golden replay does not pass ([\"step 2 click 'Save g1': no visible control showing "
            "'Save g1': none (at http://127.0.0.1:1/pa)\"]): fix the app or the golden path" + V for t in ("t1", "t3")]
    rows += [f"RED {t} V2: the golden replay does not pass (step 3)" + V for t in ("t2", "t4")]
    _log(r, f"build: {head}", rows, ["t1", "t2", "t3", "t4"], "check_tasks-20261115T100000Z-1.log")
    _, fresh, _ = fanout.failing_goldens(r, fanout.task_files_by_id(r))
    assert {i["id"]: i["label"] for i in fresh}["t3"] == "Save g1"   # the routing input is real
    line = post_tool.repair_line(r, {"tool_name": "Bash"})
    assert "RED on 1 task(s) (t4)." in line
    assert fanout.main([str(r), "--repair"]) == 0
    out = capsys.readouterr().out
    assert "--claim task-t4" in out
    assert "--claim fix-g1" not in out and "--claim task-t2" not in out and "--claim task-t3" not in out


def test_a_look_fix_brief_listing_the_tasks_its_screens_serve_owns_none_of_them(tmp_path, monkeypatch, capsys):
    # a --fix (look) unit's brief lists every task its screens serve; a task-file fault in one of them never
    # touches that unit's files, so --repair must still give it a task unit and the line must name it
    import fanout
    r, head = project(tmp_path, {"t1": "w", "t2": "w"})
    fan = r / "clone" / "private" / "fanout"
    fan.mkdir(parents=True)
    (fan / "fix-g1.md").write_text("# Unit fix-g1\nYour screens serve task(s) t1, t2.\n")
    _claim(r, "fix-g1", r / "app" / "screens" / "g1.js")
    monkeypatch.setattr(fanout, "app_owner", lambda *a, **k: None)
    _log(r, f"build: {head}", ["RED t2 V2: the golden replay does not pass (step 3)" + V], ["t1", "t2"],
         "check_tasks-20261115T100000Z-1.log")
    assert "RED on 1 task(s) (t2)." in post_tool.repair_line(r, {"tool_name": "Bash"})
    assert fanout.main([str(r), "--repair"]) == 0
    assert "--claim task-t2" in capsys.readouterr().out
