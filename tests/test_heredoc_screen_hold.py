"""A Bash heredoc into a shared app file is assessed on the code it writes, not on the file as it was (a whole UI
can go into app/app.js through heredocs while the file on disk still holds only the shell)."""
from test_fanout_hold_shared_file import look_guard, proj, ui  # noqa: F401  (fixture: solo build, 4 types, shell app.js)
import sys as _s
from pathlib import Path as _P
_s.path.insert(0, str(_P(__file__).resolve().parents[1] / "bench-clone/skills/clone-from-videos/scripts"))




def _cmd(proj, op, body):
    return f"cat {op} {proj / 'app' / 'app.js'} <<'EOF'\n{body}\nEOF"


import pytest  # noqa: E402


@pytest.mark.parametrize("op", [">", ">>"])
def test_heredoc_with_two_types_of_screen_code_is_refused(proj, op):
    why = look_guard.bash_refusal(_cmd(proj, op, ui(1, 2)), str(proj), proj)
    assert why and "T01, T02" in why


@pytest.mark.parametrize("body", ["function render() { return route(); }", None])
def test_heredoc_with_shell_or_one_type_stays_open(proj, body):
    assert look_guard.bash_refusal(_cmd(proj, ">", body or ui(1)), str(proj), proj) is None


def test_builder_heredoc_allowed_and_bodies_parsed(proj):
    assert look_guard.bash_refusal(_cmd(proj, ">", ui(1, 2)), str(proj), proj, subagent=True) is None
    assert look_guard.heredoc_bodies("cat > a <<'X'\nl1\nl2\nX\necho hi <<-Y\nz\nY") == ["l1\nl2", "z"]


def test_b8_first_task_waits_for_screens_md(proj):
    t = proj / "clone" / "tasks" / "a.json"
    t.parent.mkdir(parents=True, exist_ok=True)
    why = look_guard.tool_refusal("Write", {"file_path": str(t), "content": "{}"}, str(proj), proj)
    assert why and "screens.md" in why
    assert look_guard.bash_refusal(f"cat > {t} <<'EOF'\n{{}}\nEOF", str(proj), proj)
    sm = proj / "clone" / "trace" / "screens.md"
    sm.parent.mkdir(parents=True)
    sm.write_text("s001 | / | start\n")
    assert look_guard.tool_refusal("Write", {"file_path": str(t), "content": "{}"}, str(proj), proj) is None
    sm.unlink()
    t.write_text("{}")  # an existing task stays editable
    assert look_guard.tool_refusal("Write", {"file_path": str(t), "content": "{}"}, str(proj), proj) is None


def test_fix_brief_carries_scoreboard_items_and_round_semantics(tmp_path):
    import fanout  # noqa: PLC0415
    types = {"T01": {"screens": ["s001"], "workflow": True}}
    fix = fanout.brief(tmp_path, "fix-g1", ["T01"], types, {}, {"s001": "/"}, 9120, True)
    build = fanout.brief(tmp_path, "build-g1", ["T01"], types, {}, {"s001": "/"}, 9120, False)
    assert "scoreboard.py" in fix and "Fix first" in fix and "never reorder recorded rows" in fix
    assert "earlier `fix-g1` round do not mean this one is done" in fix and "return status done with it" not in fix
    assert "return status done with it" in build and "scoreboard.py" not in build


def test_task_units_one_brief_per_workflow_without_a_task(tmp_path, capsys):
    import json as _j
    import subprocess as _sp
    import fanout  # noqa: PLC0415
    r = tmp_path / "ws"
    (r / "clone" / "private" / "steps").mkdir(parents=True)
    (r / "clone" / "tasks").mkdir(parents=True)
    (r / "clone" / "private" / "goals.json").write_text(_j.dumps({"wf-a": "x", "wf-b": "y"}))
    (r / "clone" / "private" / "steps" / "S2_a.md").write_text("# workflow recording\n")
    (r / "clone" / "tasks" / "a-1.json").write_text(_j.dumps({"workflow": "wf-a"}))
    _sp.run(["git", "init", "-q", str(r)], check=True)
    # 0.52.1: a task the lead wrote does not stand in for the workflow's unit; only the unit's report does
    assert fanout.main([str(r), "--task-units"]) == 0
    out = capsys.readouterr().out
    assert "task-1: workflow 1" in out and "task-2: workflow 2" in out
    a = (r / "clone" / "private" / "fanout" / "task-1.md").read_text()
    assert "Already written for this workflow (not yours: keep them, never copy them): a-1.json." in a
    assert "a-2.json to a-8.json" in a   # the written file is not the unit's
    rep = r / "clone" / "notes" / "reports"
    rep.mkdir(parents=True)
    (rep / "task-1.md").write_text("done\n")
    assert fanout.main([str(r), "--task-units"]) == 0
    out = capsys.readouterr().out
    assert "task-1: skipped" in out and "task-2: workflow 2" in out and "--claim task-2" in out
    b = (r / "clone" / "private" / "fanout" / "task-2.md").read_text()
    assert "`wf-b`" in b and "b-1.json" in b and "check_tasks.py --task" in b and "S2_a.md" in b
    assert "The task standard (verbatim)" in b  # the lead's task rules, verbatim
    # 0.52.3: a further task first uses a seeded row that fits; else it asks with `seed:` lines and the unit re-runs
    assert "look in data/ for a seeded row" in b and "starting `seed:`" in b and "once the lead commits it" not in b
    assert "--final task-2" in b and "FINISH NOW" in b
