"""c212 control-loop efficiency:
1. while the lead's own helpers run, a held stop is ONE line unless something changed since the last full text
   (an agent finished, the open gaps changed, or HELPERS_FULL_S passed); whether a stop is held never changes;
2. the tasks guide and the task ranking start once every first-pass screen builder unit has reported;
3. agents/builder.md opens with the commit command and the rules behind most helper refusals;
4. a paced full check is refused with the cached last result and its age."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_build_hold import SCORE, commit, root, stop  # noqa: E402,F401
from test_goal_paragraph_and_holds import _claim, _release  # noqa: E402

HOOKS = Path(__file__).resolve().parents[1] / "bench-clone" / "hooks"
sys.path.insert(0, str(HOOKS))
import build_hold  # noqa: E402
import holds  # noqa: E402
import stop_nudge  # noqa: E402

AGENT = lambda i: {"id": f"a{i}", "type": "subagent", "status": "running"}  # noqa: E731


def _run(r, bg):
    """One stop after the lead did some work (a main-thread tool call): these tests are about the held text's form.
    A stop right after a 0-tool reply with a helper live goes through (0.53.1 idle_wait, test_build_hold)."""
    stop_nudge.tool_call(r, "Bash")
    return stop_nudge.solo_stop(r, {"transcript_path": "", "background_tasks": bg})


# ---------------------------------------------------------------- 1. short holds while helpers run
def test_while_helpers_run_a_new_commit_gets_one_line_not_the_scoreboard(root):
    bg = [AGENT(1), AGENT(2)]
    first = _run(root, bg)
    assert first.startswith(SCORE)                                # the first full scoreboard
    sizes = [len(first)]
    for i in range(4):                                            # helper commits move HEAD: each stop is still held
        (root / f"f{i}.txt").write_text("x")
        commit(root)
        held = _run(root, bg)
        assert held, "a held stop stays held"
        assert "\n" not in held and "2 helper(s) still running" in held and "(a1, a2)" in held
        assert holds.GOAL_CORE not in held
        sizes.append(len(held))
        _run(root, bg)                                            # the builder hold path on the same commit
    assert max(sizes[1:]) < 200 < sizes[0]


def test_an_agent_finishing_or_the_clock_brings_the_full_scoreboard_back(root, monkeypatch):
    bg = [AGENT(1), AGENT(2)]
    assert _run(root, bg).startswith(SCORE)
    commit(root)
    assert "still running" in _run(root, bg)
    commit(root)
    assert _run(root, [AGENT(2)]).startswith(SCORE)              # a1 finished: full
    commit(root)
    assert "still running" in _run(root, [AGENT(2)])
    t = time.time() + build_hold.HELPERS_FULL_S + 1
    monkeypatch.setattr(build_hold.time, "time", lambda: t)
    commit(root)
    assert _run(root, [AGENT(2)]).startswith(SCORE)              # the minute bucket: full again


def test_with_no_helper_running_every_scoreboard_is_full(root):
    assert stop(root).startswith(SCORE)
    for _ in range(3):
        commit(root)
        assert stop(root).startswith(SCORE)


def test_the_builder_hold_text_is_short_after_a_spawn_and_full_after_a_finish(root):
    stop(root)
    _claim(root, "build-g1")
    full = stop(root)
    assert "builders are running (build-g1)" in full and holds.GOAL_CORE in full
    _claim(root, "fix-g2")                                        # a spawn: the lead started it, one line
    short = stop(root)
    assert "builders are running (build-g1, fix-g2)" in short and "\n" not in short and len(short) < 200
    assert stop(root) == ""                                       # same set: through, as before
    _release(root, "build-g1")                                    # a finish: the full text
    assert "start task-builders as the task guide" in stop(root)


# ---------------------------------------------------------------- 2. tasks start when the screen fan-out ends
def _tasks_guide_after_write(c):
    import guides  # noqa: PLC0415
    ti = {"file_path": str(c.root / "app" / "b.js"), "content": "x"}
    out = c.run("post_tool.py", {"hook_event_name": "PostToolUse", "cwd": str(c.root), "tool_name": "Write",
                                 "transcript_path": str(c.tr), "tool_input": ti})
    ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""
    return guides.TASKS[:40] in ctx


def _released(r, unit):
    p = _claim(r, unit)
    p.replace(p.with_name(f".released-{unit}"))


def test_the_tasks_guide_comes_while_screen_units_run_and_tasks_rank_once_workflow_units_are_final(tmp_path):
    from test_holds import Clone  # noqa: PLC0415
    c = Clone(tmp_path, ago=10)                                   # minute 10 of 120: before TASKS_FRAC and tasks_due
    brief = c.root / "clone" / "private" / "brief.md"
    brief.write_text(brief.read_text() + "- T04 · secondary · 1 screen(s) · x\n")
    fan = c.root / "clone" / "private" / "fanout"
    fan.mkdir(parents=True)
    (fan / "groups.json").write_text(json.dumps({"g1": ["T01"], "g2": ["T02", "T03"], "g3": ["T04"]}))
    _released(c.root, "build-shell")
    assert not _tasks_guide_after_write(c)                        # no screen unit spawned yet
    for g in ("g1", "g2", "g3"):
        _claim(c.root, f"build-{g}")
    assert _tasks_guide_after_write(c)                            # the screen units run: plan the tasks now
    assert not _tasks_guide_after_write(c)                        # once
    assert not holds.tasks_due(c.root, 10.0, 120.0)
    _released(c.root, "build-g1")
    assert not holds.tasks_due(c.root, 10.0, 120.0)               # g2 owns workflow screens and still runs
    _released(c.root, "build-g2")                                 # every workflow-owning unit is --final
    assert holds.tasks_due(c.root, 10.0, 120.0)                   # task items rank right after the lead; g3 may run


def test_one_task_start_sentence_everywhere():
    import guides  # noqa: PLC0415
    import opening  # noqa: PLC0415
    assert guides.TASK_START == opening.TASK_START and guides.TASK_START in guides.TASKS
    plugin = HOOKS.parent
    for md in ("skills/clone-from-videos/SKILL.md", "skills/write-tasks/SKILL.md"):
        assert opening.TASK_START in (plugin / md).read_text(), md
    assert "once the fidelity critics have reported" not in guides.TASKS


def test_a_unit_that_committed_and_whose_claim_expired_counts_as_reported(tmp_path):
    from test_holds import Clone, git  # noqa: PLC0415
    import opening  # noqa: PLC0415
    c = Clone(tmp_path, ago=10)
    fan = c.root / "clone" / "private" / "fanout"
    fan.mkdir(parents=True)
    (fan / "groups.json").write_text(json.dumps({"g1": ["T01"]}))
    assert not opening.fanout_done(c.root)                        # no commit, no claim: not spawned yet
    (c.root / "app" / "g1.js").write_text("// T01\n")
    git(c.root, "add", "-A")
    git(c.root, "commit", "-qm", "unit:build-g1")
    assert opening.fanout_done(c.root)
    _claim(c.root, "build-g1")                                    # a live claim again: a running unit
    assert not opening.fanout_done(c.root)


def test_a_group_whose_unit_died_unclaimed_or_was_taken_over_by_a_fix_unit_counts(tmp_path):
    from test_holds import Clone, git  # noqa: PLC0415
    import opening  # noqa: PLC0415
    c = Clone(tmp_path, ago=10)
    fan = c.root / "clone" / "private" / "fanout"
    fan.mkdir(parents=True)
    (fan / "groups.json").write_text(json.dumps({"g1": ["T01"], "g2": ["T02"]}))
    (fan / "build-g2.md").write_text("brief\n")
    _released(c.root, "build-g1")
    assert not opening.fanout_done(c.root)                        # g2: a fresh brief, no commit, no claim
    old = time.time() - opening.CLAIMS_TTL - 60
    os.utime(fan / "build-g2.md", (old, old))
    assert opening.fanout_done(c.root)                            # its unit died unclaimed past the TTL
    os.utime(fan / "build-g2.md", None)
    git(c.root, "commit", "-q", "--allow-empty", "-m", "unit:fix-g2")
    assert opening.fanout_done(c.root)                            # a fix unit took the group over


# ---------------------------------------------------------------- 3. builder.md: the refused rules first
def test_builder_md_opens_with_the_commit_command_and_the_most_refused_rules():
    md = (HOOKS.parent / "agents" / "builder.md").read_text()
    body = md.split("---", 2)[2].strip().splitlines()
    top = "\n".join(body[:8])
    for say in ("commit_units.sh <unit-id> <owned paths>", "Never run `git add`, `git commit`",
                "Don't delete files (move them aside with `mv` into `.trash/`)", "plugin's program source"):
        assert say in top, say
        assert md.count(say) == 1, say                            # moved, not copied
    assert "## Rules" in md and "Write only your files" in md     # the rest of the guidance stays


# ---------------------------------------------------------------- 4. CHECK PACE carries the cached result
def test_a_paced_check_is_refused_with_its_cached_last_result_and_age(tmp_path, monkeypatch):
    import opening  # noqa: PLC0415
    r = tmp_path / "ws"
    (r / "clone" / "evidence").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    t = [time.time()]
    monkeypatch.setattr(opening, "_now", lambda: t[0])
    assert opening.pace_refusal("python3 quick_check.py .", r) is None   # the first full check runs
    t[0] += 60
    none_yet = opening.pace_refusal("python3 quick_check.py .", r)
    assert "CHECK PACE" in none_yet and "No full result is on disk yet" in none_yet
    q = r / "clone" / "evidence" / "quick-abc1234.txt"
    q.write_text("walk_golden: GREEN\nRED seed: 2 rows open\nRESULT: RED head abc1234\n")
    (r / "clone" / "evidence" / "quick-abc1234-fast.txt").write_text("RESULT: GREEN head abc1234\n")
    os.utime(q, (t[0] - 180, t[0] - 180))
    t[0] += 60
    got = opening.pace_refusal("python3 quick_check.py .", r)
    assert "CHECK PACE" in got and "quick-abc1234.txt, 4 min old" in got
    assert "RED seed: 2 rows open" in got and "RESULT: RED head abc1234" in got and "do not re-run it" in got
    assert "walk_golden: GREEN" not in got                        # only its result lines
    (r / "clone" / "evidence" / "reach-1.log").write_text("RED s003 unreached\nRESULT: RED\n")
    t[0] += 60
    assert "reach-1.log" in opening.pace_refusal("python3 reach.py .", r)   # a reach walk: the newest reach log


# ---------------------------------------------------------------- task lane: a task-builder holds it (REVIEW item 1)
def test_a_spawned_task_builder_keeps_the_task_lane_from_reading_idle(tmp_path, monkeypatch):
    import post_tool  # noqa: PLC0415
    import opening  # noqa: PLC0415
    from test_post_check_block import FakeSB  # noqa: PLC0415
    r = tmp_path / "ws"
    (r / "clone" / "evidence").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    monkeypatch.setattr(opening, "live_claims", lambda root: {})
    flows = {"flows": [{"task": True}, {"task": False}]}
    assert post_tool.task_lane_line(r, flows, FakeSB(room=40.0), {}).startswith("RED task lane idle")
    call = {"hook_event_name": "PreToolUse", "tool_name": "Agent", "cwd": str(r),
            "tool_input": {"subagent_type": "bench-clone:task-builder", "run_in_background": True,
                           "description": "task wf-1", "prompt": "plan entry"}}
    env = {**os.environ, "HOME": str(tmp_path / "home")}
    env.pop("CLAUDE_PROJECT_DIR", None)
    subprocess.run([sys.executable, str(HOOKS / "agent_guard.py")], input=json.dumps(call), text=True,
                   capture_output=True, env=env, timeout=30)
    assert holds.task_builders_recent(r) == 1
    assert post_tool.task_lane_line(r, flows, FakeSB(room=40.0), {}) == ""   # no second writer on that workflow
    old = time.time() - holds.TASK_BUILDER_LIVE_S - 1
    holds.update(r, "task_builders", lambda _: [old])
    assert post_tool.task_lane_line(r, flows, FakeSB(room=40.0), {}).startswith("RED task lane idle")


# ---------------------------------------------------------------- 1b. repeat holds on one commit are one line (REVIEW item 2)
def _next_of(x):
    return next((ln for ln in x.splitlines() if ln.startswith("Next:")), "")


def test_repeat_holds_on_one_commit_are_the_next_line_and_one_sentence(root):
    first = stop(root)
    assert first.startswith(SCORE) and holds.GOAL_CORE in first   # the first full held stop on this commit
    held = [stop(root) for _ in range(4)]
    assert all(held), "every hold stays a hold"
    same = [x for x, prev in zip(held, [first] + held) if _next_of(x) == _next_of(prev)]
    assert same and all(x.startswith(build_hold.CONT_SHORT) and len(x) < len(first) // 2 and holds.GOAL_CORE not in x
                        and "\nNext: " in x for x in same)
    commit(root)
    assert stop(root).startswith(SCORE)                           # a new commit: the full text again
