"""The close-out (task-check DONE) hold says what lifts it. While the run has room it never offers "list each under
UNVERIFIED" (listing does not lift it then) and names the room's end; past the room, today's wording. A DONE refusal
with the same open items as the one before gets a one-line Stop-hook reply, and the full GOAL text at most once per
15 minutes or when the items change."""
import subprocess
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1] / "bench-clone" / "hooks"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_hold  # noqa: E402
import holds  # noqa: E402
import stop_nudge  # noqa: E402
import worklist  # noqa: E402
from test_build_hold import _spend, _task, commit, root  # noqa: E402,F401  (the solo-build fixture)

ESCAPE = "list each under UNVERIFIED"


def red_log(r, n=2):
    sha = subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    ev = r / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / "check_tasks-20261112T090000Z-1.log").write_text(
        f"check_tasks: 1 task(s)\nbuild: {sha}\nRESULT: RED - {n} problem(s); first: t1\n")


def test_room_open_the_hold_offers_no_unverified_escape_and_names_what_lifts_it(root, monkeypatch):
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    _task(root, 20)
    red_log(root)
    _spend(root, 2.0, 20)   # $2 of $9, minute 20 of 100: the room is open
    assert build_hold.room_state(root)[0]
    info = worklist.task_check_info(root)
    assert ESCAPE not in info and "the room's end (minute 92" in info
    why = build_hold.done_refusal(root)
    assert why and ESCAPE not in why
    assert "This hold lifts when the check is GREEN on HEAD, or at the room's end (minute 92" in why


def test_room_ended_keeps_todays_wording(root, monkeypatch):
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    _task(root, 20)
    red_log(root)   # no budget file: no room, the counted hold
    assert not build_hold.room_state(root)[0]
    assert worklist.task_check_info(root).endswith("(at FINISH NOW fix them yourself), or list each under UNVERIFIED")
    why = build_hold.done_refusal(root)
    assert why and "This is refusal 1 of" in why and ESCAPE not in why   # the counted hold strips it, as before


def _stop(root):
    return stop_nudge.solo_stop(root, {"transcript_path": "", "cwd": str(root)})


def test_two_identical_refusals_get_a_one_line_stop_reply(root, monkeypatch):
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    _task(root, 20)
    red_log(root)
    _spend(root, 2.0, 20)
    now = [1000.0]
    monkeypatch.setattr("time.time", lambda: now[0])
    first = build_hold.done_refusal(root)
    assert holds.GOAL_CORE in first
    full = "bench-clone: before you stop, the scoreboard ... (the ordinary stop text)"
    monkeypatch.setattr(build_hold, "gap_stop", lambda r, t, **k: full)
    assert _stop(root).startswith(full)            # a first refusal: the ordinary stop text, with the GOAL
    now[0] += 60
    second = build_hold.done_refusal(root)
    assert second and holds.GOAL_CORE not in second   # the GOAL was printed a minute ago
    reply = _stop(root)
    assert "\n" not in reply
    assert reply.startswith("DONE still waits on the same 2 item(s) until the room's end at minute 92")
    assert reply.endswith(": work on the last task check on this build is RED (2 problem(s))")
    now[0] += build_hold.GOAL_EVERY_S
    assert holds.GOAL_CORE in build_hold.done_refusal(root)   # 15 minutes on, the GOAL once more
    commit(root, "a fix")                                      # a commit: the ordinary stop text again
    assert _stop(root).startswith(full)


def test_changed_items_get_the_full_text(root, monkeypatch):
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    _task(root, 20)
    red_log(root, 3)
    _spend(root, 2.0, 20)
    now = [1000.0]
    monkeypatch.setattr("time.time", lambda: now[0])
    build_hold.done_refusal(root)
    now[0] += 60
    red_log(root, 1)   # the same HEAD, a new check with other items
    again = build_hold.done_refusal(root)
    assert holds.GOAL_CORE in again and "RED (1 problem(s))" in again
    assert build_hold.repeat_line(root) == ""
    monkeypatch.setattr(build_hold, "gap_stop", lambda r, t, **k: "the ordinary stop text")
    assert _stop(root).startswith("the ordinary stop text")


def _head(r):
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=r, capture_output=True, text=True).stdout.strip()


def test_a_board_the_repeat_line_replaces_is_not_recorded_as_shown(root):
    import post_tool
    (root / "app").mkdir()
    (root / "app" / "a.js").write_text("// T01\n")
    commit(root)
    post_tool.commit_board(root, {"tool_name": "Bash"})
    line = build_hold.REPEAT_HEAD + " 1 item(s) until it is fixed: work on x"
    holds.update(root, build_hold.REFUSED, lambda _: {"head": _head(root), "items": ["x"], "repeat": True,
                                                      "line": line, "at": 0,
                                                      "board": build_hold._board_print(root)})
    seen = holds.get(root, holds.BOARD_KEY)
    out = stop_nudge._solo_stop(root, {"transcript_path": ""})
    assert out == line   # the repeat line answers the stop
    assert holds.get(root, "gap_stop") is None and holds.get(root, holds.BOARD_KEY) == seen
    holds.update(root, build_hold.REFUSED, lambda _: None)
    assert "Scoreboard (HEAD " in build_hold.gap_stop(root)   # the board the lead never saw comes at the next stop


def test_the_repeat_line_lapses_when_the_open_items_change_on_the_same_head(root, monkeypatch):
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    _task(root, 20)
    red_log(root)
    _spend(root, 2.0, 20)
    now = [1000.0]
    monkeypatch.setattr("time.time", lambda: now[0])
    build_hold.done_refusal(root)
    now[0] += 60
    build_hold.done_refusal(root)
    assert build_hold.repeat_line(root).startswith(build_hold.REPEAT_HEAD)
    now[0] += 60
    red_log(root, 1)   # a new check on the same HEAD, no DONE write since: the items the line names are stale
    assert build_hold.repeat_line(root) == ""
