"""0.52.4: the task critic reaches the lead. Stored builds ran it once in ten: only the one-off task guide and the
work list at stops named it, while the lead acts on Next and on the spawn lines scripts print. Each agent the plugin
ships must be spawned from one of those two channels."""
import json
import os
import re
import sys
import time
from pathlib import Path

import pytest

P = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(P / "hooks"))
sys.path.insert(0, str(P / "skills" / "clone-from-videos" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True
import worklist  # noqa: E402
from test_0523_task_units import _proj  # noqa: E402


def _task(r, name, wf="wf-a"):
    (r / "clone" / "tasks" / f"{name}.json").write_text(json.dumps({"workflow": wf}))


def _returned(r):
    """0.53.2: every recorded workflow's task unit has returned its report (the set is built)."""
    rep = r / "clone" / "notes" / "reports"
    rep.mkdir(parents=True, exist_ok=True)
    for k in range(len(worklist.workflows(r))):
        (rep / f"task-{k + 1}.md").write_text("done\n")


def test_the_critic_is_due_for_every_task_until_one_reviews_them_then_for_new_tasks(tmp_path):
    r = _proj(tmp_path)
    assert worklist.task_critic_due(r) == []                              # no task: nothing to review
    _task(r, "a-1"), _task(r, "b-1", "wf-b")
    assert worklist.task_critic_due(r) == []                              # 0.53.2: units still writing the set
    _returned(r)
    assert sorted(worklist.task_critic_due(r)) == ["a-1", "b-1"]
    rev = r / "clone" / "private" / "review"
    rev.mkdir(parents=True)
    (rev / "tasks.critic.md").write_text("GREEN a-1\nGREEN b-1\n")
    assert worklist.task_critic_due(r) == []
    _task(r, "a-2")
    assert worklist.task_critic_due(r) == ["a-2"]


def test_a_critic_briefed_but_never_spawned_stays_due_and_a_spawned_one_is_not_due_until_its_ttl(tmp_path):
    """c14 (0.52.5): leads passed over the critic's spawn line once, and the brief's own time kept it out of the next
    three --task-units printouts, so no build ran it. Only a launch agent_guard saw counts."""
    import holds
    r = _proj(tmp_path)
    _task(r, "a-1")
    _returned(r)
    brief = r / "clone" / "private" / "fanout" / "task-critic.md"
    brief.parent.mkdir(parents=True)
    brief.write_text("x")
    assert worklist.task_critic_due(r) == ["a-1"]                         # printed, never spawned: still due
    holds.note_agent(r, "task-critic")
    assert worklist.task_critic_due(r) == []                              # launched: reviewing
    holds.update(r, "spawned:task-critic", lambda _: time.time() - worklist.CRITIC_BRIEF_TTL - 5)
    assert worklist.task_critic_due(r) == ["a-1"]                         # launched long ago, no review file


def test_task_units_print_the_critic_spawn_line_only_once_every_unit_has_returned(tmp_path, capsys):
    """0.53.2 (user 11-21): the critic reviews the set once, after it is built, not beside the units writing it."""
    import fanout
    import holds
    r = _proj(tmp_path)
    _task(r, "a-1")
    assert fanout.main([str(r), "--task-units"]) == 0
    out = capsys.readouterr().out
    assert "--claim task-" in out and "run_in_background: true" in out
    assert "bench-clone:task-critic" not in out                          # units to start: no critic yet
    _returned(r)
    assert fanout.main([str(r), "--task-units"]) == 0
    assert "subagent_type bench-clone:task-critic" in capsys.readouterr().out
    b = (r / "clone" / "private" / "fanout" / "task-critic.md").read_text()
    assert str(P) in b and "a-1" in b and "tasks.critic.md" in b
    assert fanout.main([str(r), "--task-units"]) == 0                     # printed but not spawned: printed again
    assert "subagent_type bench-clone:task-critic" in capsys.readouterr().out
    holds.note_agent(r, "task-critic")                                    # agent_guard saw the launch
    assert fanout.main([str(r), "--task-units"]) == 0
    assert "task-critic" not in capsys.readouterr().out


@pytest.mark.parametrize("budget,due", [
    ({"spent_usd": 11.9, "cap_usd": 15, "minutes": 60, "cap_min": 180}, False),   # under 80% of spend (12.0)
    ({"spent_usd": 12.1, "cap_usd": 15, "minutes": 60, "cap_min": 180}, True),
    ({"spent_usd": 3.0, "cap_usd": 15, "minutes": 144, "cap_min": 180}, True),    # 80% of the wall cap
    ({"spent_usd": 3.0, "cap_usd": 15, "minutes": 140, "cap_min": 180}, False),
])
def test_a_unit_that_never_returns_cannot_keep_the_critic_out_past_the_late_point(tmp_path, budget, due):
    r = _proj(tmp_path)
    _task(r, "a-1")
    (r / ".budget.json").write_text(json.dumps(budget))
    assert worklist.task_critic_due(r) == (["a-1"] if due else [])


def test_task_critic_flag_refuses_with_no_task_and_briefs_with_one(tmp_path, capsys):
    import fanout
    r = _proj(tmp_path)
    assert fanout.main([str(r), "--task-critic"]) == 2
    _task(r, "a-1")
    assert fanout.main([str(r), "--task-critic"]) == 0
    assert "still writing tasks" in (out := capsys.readouterr().out) and "subagent_type" not in out
    _returned(r)
    assert fanout.main([str(r), "--task-critic"]) == 0
    assert "subagent_type bench-clone:task-critic" in capsys.readouterr().out


def test_a_re_run_launched_after_the_report_is_writing_again_and_an_app_commit_does_not_reopen_the_set(tmp_path):
    """REVIEW_0532 P1-1/P1-2: the set is built when every unit is back; a re-run launch after the report re-opens it,
    a later app commit does not; a unit launched long ago with no report counts as gone."""
    import holds
    r = _proj(tmp_path)
    _task(r, "a-1")
    _returned(r)
    assert worklist.tasks_built(r)
    holds.update(r, "spawned:unit:task-2", lambda _: time.time() + 120)   # re-run launched after the report
    assert not worklist.tasks_built(r)
    holds.update(r, "spawned:unit:task-2", lambda _: time.time() - worklist.UNIT_STALE_S - 5)
    (r / "clone" / "notes" / "reports" / "task-2.md").unlink()
    assert worklist.tasks_built(r)                                      # launched long ago, never reported: gone


def test_next_names_the_critic_after_the_unit_items_once_a_task_replays(tmp_path):
    import scoreboard as sb
    from test_post_check_block import _d
    d = _d(tmp_path, critic_due=2)
    its = [c[2] for c in sb._ranked(d)]
    assert "taskcritic" in its and its.index("W2") < its.index("taskcritic")
    text = next(c[4] for c in sb._ranked(d) if c[2] == "taskcritic")
    assert "--task-critic" in text and "in the background" in text
    d = _d(tmp_path, critic_due=2, flows=[{"n": 1, "task": True, "golden": "RED", "evals": "-"}])
    assert "taskcritic" not in [c[2] for c in sb._ranked(d)]            # no golden replays yet
    assert "taskcritic" not in [c[2] for c in sb._ranked(_d(tmp_path, critic_due=0))]


# the episode auditor audits agent episodes, which a build never runs (validate-benchmark's episode step spawns it)
NOT_A_BUILD_AGENT = {"auditor"}


@pytest.mark.parametrize("agent", sorted(p.stem for p in (P / "agents").glob("*.md")))
def test_every_shipped_agent_has_a_spawn_line_a_script_or_next_prints(agent):
    if agent in NOT_A_BUILD_AGENT:
        text = "\n".join(p.read_text() for p in (P / "skills" / "validate-benchmark").rglob("*") if p.is_file()
                         and p.suffix in (".md", ".py"))
        assert f"bench-clone:{agent}" in text
        return
    code = "\n".join(p.read_text() for p in list((P / "hooks").glob("*.py"))
                     + list((P / "skills").glob("*/scripts/*.py")))
    assert re.search(rf"subagent_type[ =:]*\(?[\"']?bench-clone:{re.escape(agent)}\b", code), (
        f"{agent}: no script or Next line prints its spawn; a lead passes over an agent only a guide names")


def test_pending_seed_asks_are_never_re_run_by_an_app_commit(tmp_path):
    """REVIEW_0524t P1-1: a unit with one task that asked for seed rows re-runs on the seed commit only."""
    import subprocess
    r = _proj(tmp_path)
    _task(r, "a-1")
    for c in (["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        subprocess.run(["git", "-C", str(r), *c], check=True)
    rep = r / "clone" / "notes" / "reports" / "task-1.md"
    rep.parent.mkdir(parents=True)
    rep.write_text('done\n- seed: claims {"n": 1}\n')
    old = time.time() - 600
    os.utime(rep, (old, old))
    (r / "app").mkdir()
    (r / "app" / "x.py").write_text("x = 1\n")
    subprocess.run(["git", "-C", str(r), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(r), "commit", "-qm", "app"], check=True)
    assert worklist.unit_ran(r, 0) and worklist.open_asks(r, 0) == 1


def test_the_first_pass_stops_leading_next_once_tasks_are_due(tmp_path, monkeypatch):
    """Two of three stored PA builds kept the first-pass item on top of Next to the end (frames read inside units),
    hiding the task work and the task critic below it."""
    import holds
    import opening
    import scoreboard as sb
    monkeypatch.setattr(opening, "first_pass_open", lambda root: False)
    monkeypatch.setattr(opening, "unbuilt_types", lambda root: [])
    monkeypatch.setattr(opening, "unread_key_frames", lambda root: {"T01": ["clone/frames/a.png"]})
    import look_guard
    monkeypatch.setattr(look_guard, "brief_types", lambda root: {"T01": True})
    monkeypatch.setattr(holds, "tasks_due", lambda root, m, b: False)
    assert (sb.first_pass(tmp_path) or {}).get("frames") == 1                # before tasks are due it leads
    monkeypatch.setattr(holds, "tasks_due", lambda root, m, b: True)
    assert sb.first_pass(tmp_path) is None


def test_a_compacted_session_gets_its_last_next_and_the_task_agents_back(tmp_path):
    """The compact re-injection carried the playbook, card and work list but no Next line, and its agent roster
    left out the task-builder and the task critic."""
    import holds
    import session_context as sc
    for a in ("task-builder", "task-critic", "--task-units", "--task-critic"):
        assert a in sc.AGENTS_LINE
    assert sc.last_next(tmp_path) == ""
    holds.note_next_text(tmp_path, "Next: run the task critic")
    out = sc.last_next(tmp_path)
    assert "Next: run the task critic" in out and "min before" in out


def _stop(r, unit_line: str, final: str | None, held: bool = False):
    """Run the SubagentStop hook on a subagent transcript whose Read of its brief shows unit_line, ending in final."""
    import subprocess
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "fanout"}))   # what makes r a clone root
    tp = r.parent / "agent.jsonl"
    lines = [{"type": "user", "message": {"content": "Read the brief and do exactly what it says"}},
             {"type": "user", "message": {"content": [{"type": "tool_result", "content": f"     1\t{unit_line}\n"}]}}]
    if final is not None:
        lines.append({"type": "assistant", "message": {"content": [{"type": "text", "text": final}]}})
    tp.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    inp = json.dumps({"hook_event_name": "SubagentStop", "cwd": str(r), "transcript_path": str(r.parent / "lead.jsonl"),
                      "agent_transcript_path": str(tp), "agent_id": "a1", "stop_hook_active": False})
    p = subprocess.run([sys.executable, str(P / "hooks" / "subagent_stop.py")], input=inp, capture_output=True,
                       text=True, timeout=60)
    if held:
        assert p.returncode == 0 and json.loads(p.stdout)["decision"] == "block", (p.stdout, p.stderr)
        return json.loads(p.stdout)["reason"]
    assert p.returncode == 0 and not p.stdout.strip(), (p.stdout, p.stderr)   # never a hold: the stop goes through


def test_a_task_unit_that_wrote_no_report_returns_with_its_final_message_as_the_report(tmp_path):
    """c13: units declined the report as a ".md file" their system prompt forbids, so the work list never saw them
    return and spawned the workflow's unit 8 times for one task. The stop hook now saves the final message."""
    r = _proj(tmp_path)
    _task(r, "a-1")
    (r / "clone" / "private" / "fanout").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "private" / "fanout" / "task-1.md").write_text("brief")
    assert not worklist.unit_ran(r, 0)
    _stop(r, "bench-clone unit: task-1", '{"status": "partial", "questions": ["x"]}\nseed: claims {"id": 1}')
    rep = r / "clone" / "notes" / "reports" / "task-1.md"
    assert rep.is_file() and '"status": "partial"' in rep.read_text()
    assert worklist.seed_asks(r, 0) == 1                                  # its seed asks reach the lead
    assert worklist.unit_ran(r, 0)


def test_a_report_the_unit_wrote_itself_is_kept_and_no_message_writes_nothing(tmp_path):
    r = _proj(tmp_path)
    _task(r, "a-1"), _task(r, "a-2")   # a workflow with two tasks: no thin-unit hold here
    brief = r / "clone" / "private" / "fanout" / "task-1.md"
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text("brief")
    rep = r / "clone" / "notes" / "reports" / "task-1.md"
    rep.parent.mkdir(parents=True, exist_ok=True)
    rep.write_text("own report\n")
    _stop(r, "bench-clone unit: task-1", "final words")
    assert rep.read_text() == "own report\n"
    rep.unlink()
    _stop(r, "bench-clone unit: task-1", None)
    assert not rep.exists()
    _stop(r, "bench-clone unit: build-g1", "final words")                # another unit: no task report
    assert not rep.exists()


def test_a_report_older_than_the_units_brief_is_replaced_by_its_final_message(tmp_path):
    r = _proj(tmp_path)
    rep = r / "clone" / "notes" / "reports" / "task-1.md"
    rep.parent.mkdir(parents=True, exist_ok=True)
    rep.write_text("first run\n")
    old = time.time() - 600
    os.utime(rep, (old, old))
    brief = r / "clone" / "private" / "fanout" / "task-1.md"
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text("rerun brief")
    _stop(r, "bench-clone unit: task-1", "second run words", held=True)   # no task and no seed ask: held once
    _stop(r, "bench-clone unit: task-1", "second run words")
    assert "second run words" in rep.read_text()


@pytest.mark.parametrize("unit,rel", [("taskcritic", "clone/private/review/tasks.critic.md"),
                                      ("verify-tasks", "clone/notes/reports/verify-tasks.md")])
def test_the_task_critic_or_verifier_that_wrote_no_file_gets_its_final_message_saved(tmp_path, unit, rel):
    r = _proj(tmp_path)
    _task(r, "a-1")
    _stop(r, f"bench-clone unit: {unit}", "a-1 GREEN: decision eval fails every other option")
    assert "a-1 GREEN" in (r / rel).read_text()


def test_task_and_critic_briefs_open_with_the_unit_line_the_stop_hook_reads(tmp_path, capsys):
    import fanout
    import subagent_stop
    r = _proj(tmp_path)
    assert fanout.main([str(r), "--task-units"]) == 0
    capsys.readouterr()
    fo = r / "clone" / "private" / "fanout"
    tp = tmp_path / "t.jsonl"
    for name, unit in (("task-1.md", "task-1"), ("task-critic.md", "taskcritic")):
        if name == "task-critic.md":
            _task(r, "a-1")
            _returned(r)   # 0.53.2: the critic brief is printed only once every task unit has returned
            fanout.main([str(r), "--task-critic"])
            capsys.readouterr()
        text = (fo / name).read_text()
        assert text.splitlines()[0] == f"bench-clone unit: {unit}"
        tp.write_text(json.dumps({"type": "user", "message": {"content": text}}) + "\n")
        assert subagent_stop.unit_name(str(tp)) == unit
    assert "required output that a hook reads" in (fo / "task-1.md").read_text()
    assert fanout.main([str(r), "--tasks"]) in (0, 2)
    assert (fo / "verify-tasks.md").read_text().splitlines()[0] == "bench-clone unit: verify-tasks"


def test_the_standard_says_another_records_answer_comes_from_its_screen_facts_not_a_recorded_decision():
    """c13: units stopped at the anchor ("only one record's decision is recorded; another answer would be invented").
    The standard every unit gets says a screen fact settles another record's answer, and a missing fact is a seed ask."""
    import guides
    t = " ".join(guides.TASK_STANDARD.split())
    assert "the recordings need not show that record decided" in t
    assert "ask for it in a seed row, never stop at the anchor" in t


@pytest.mark.parametrize("unit", ["fix-g3", "build-g2", "privacy", "repair-s020"])
def test_every_fanout_unit_that_stops_without_its_report_gets_its_final_message_saved(tmp_path, unit):
    """c14 (0.52.5): builder units declined their report as a "report .md" too (B19 had covered only task units, the
    critic and the validator). Any unit with a fanout brief that stops for good gets its final message saved."""
    r = _proj(tmp_path)
    (r / "clone" / "private" / "fanout").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "private" / "fanout" / f"{unit}.md").write_text("brief")
    _stop(r, f"bench-clone unit: {unit}", '{"status": "done", "sha": "abc1234"}')
    rep = r / "clone" / "notes" / "reports" / f"{unit}.md"
    assert rep.is_file() and '"status": "done"' in rep.read_text()


def test_a_subagent_with_no_fanout_brief_gets_no_report(tmp_path):
    r = _proj(tmp_path)
    _stop(r, "bench-clone unit: fix-g9", '{"status": "done"}')
    assert not (r / "clone" / "notes" / "reports" / "fix-g9.md").exists()


def test_a_task_unit_that_leaves_its_workflow_thin_with_no_seed_ask_is_held_once(tmp_path):
    """c14 (0.52.5): a unit found no seeded record leading to the other option and asked "tell me if you want that row
    drafted" with `seed: none`: the lead saw no ask and the workflow shipped its anchor alone. Held once, then let go."""
    r = _proj(tmp_path)
    _task(r, "a-1")
    (r / "clone" / "private" / "fanout").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "private" / "fanout" / "task-1.md").write_text("brief")
    msg = '{"status": "partial", "questions": ["tell me if you want that row drafted"]}\nseed: none'
    why = _stop(r, "bench-clone unit: task-1", msg, held=True)
    assert "`seed:" in why and "once" in why and "workflow 1 has 1 task" in why
    assert not (r / "clone" / "notes" / "reports" / "task-1.md").exists()   # held: no report yet
    _stop(r, "bench-clone unit: task-1", msg)                                 # the second stop goes through
    assert (r / "clone" / "notes" / "reports" / "task-1.md").is_file()


@pytest.mark.parametrize("case", ["seed_ask", "two_tasks", "repair_unit"])
def test_no_thin_hold_when_the_unit_asked_wrote_a_second_task_or_repairs_one(tmp_path, case):
    r = _proj(tmp_path)
    _task(r, "a-1")
    if case == "two_tasks":
        _task(r, "a-2")
    unit = "task-a-1" if case == "repair_unit" else "task-1"
    (r / "clone" / "private" / "fanout").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "private" / "fanout" / f"{unit}.md").write_text("brief")
    msg = 'done\nseed: claims {"id": 9}' if case == "seed_ask" else "done"
    _stop(r, f"bench-clone unit: {unit}", msg)


def test_agent_guard_records_the_task_critic_launch_time_the_work_list_reads(tmp_path):
    import agent_guard
    import holds
    r = _proj(tmp_path)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "fanout"}))
    _task(r, "a-1")
    assert holds.spawned_at(r, "task-critic") == 0.0
    agent_guard._note({"cwd": str(r)}, "bench-clone:task-critic", {"description": "task-critic"})
    assert time.time() - holds.spawned_at(r, "task-critic") < 5
    assert worklist.task_critic_due(r) == []
