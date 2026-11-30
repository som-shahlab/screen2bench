"""The lead writes no app file before build-shell commits, the survey card leaves the
full-size frames to the units, a long plugin script in the foreground is refused (C4), and no wakeup after DONE.

Synthetic clones only (test_look_guard's fixture); nothing from any recording is used or printed."""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_look_guard import HOOKS, PLUGIN, env, root, run  # noqa: F401  (fixtures)

sys.path.insert(0, str(HOOKS))
import holds  # noqa: E402
import opening  # noqa: E402


def git(r, *a):
    return subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", *a], cwd=r, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def lead(root):
    """The test_look_guard clone as a git repo, survey open, no shell unit yet."""
    git(root, "init", "-q")
    git(root, "commit", "-q", "--allow-empty", "-m", "init")
    holds.update(root, "open:survey", lambda _: "all read")
    holds.update(root, "shell_unit", lambda _: None)
    holds.update(root, "open:shell", lambda _: None)   # test_look_guard's clone starts past build-shell
    return root


def shell(root, *ends):
    holds.update(root, "shell_unit", lambda _: {"ends": list(ends)})


def claim(root, name="build-shell", age=0):
    d = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(f"{int(time.time() - age)}\n{root}/server.py\n")


def tool(root, env, path, name="Write", agent=None, **ti):
    key = "notebook_path" if name == "NotebookEdit" else "file_path"
    ti = {key: str(root / path), **({"content": "x = 1\n"} if name == "Write" else {}), **ti}
    return run("look_guard.py", {"hook_event_name": "PreToolUse", "tool_name": name, "cwd": str(root),
                                 "tool_input": ti, **({"agent_id": agent} if agent else {})}, env)


def bash(root, env, cmd, agent=None, **ti):
    return run("guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(root),
                            "tool_input": {"command": cmd, **ti}, **({"agent_id": agent} if agent else {})}, env)


APP = [("seed.py", "Write", {}), ("server.py", "Edit", {"old_string": "a", "new_string": "b"}),
       ("actions/ehr.py", "Write", {}), ("data/seed.json", "Write", {}), ("app/app.css", "Write", {}),
       ("app/screens/g1.js", "Write", {}), ("static/n.ipynb", "NotebookEdit", {"new_source": "x"})]


# ---------------------------------------------------------------- C1/C2: the lead's app writes wait for build-shell
@pytest.mark.parametrize("path,name,ti", APP)
def test_the_leads_app_write_before_build_shell_commits_is_refused(lead, env, path, name, ti):
    code, err = tool(lead, env, path, name, **ti)
    assert code == 2 and "before unit build-shell has committed" in err and "stage-1 notes" in err, err
    assert "fanout.py" in err


def test_the_refusal_while_build_shell_runs_says_it_is_writing_them(lead, env):
    claim(lead)
    code, err = tool(lead, env, "seed.py")
    assert code == 2 and "while unit build-shell writes the shell and the seed" in err, err


@pytest.mark.parametrize("path", ["clone/private/layout.md", "clone/trace/screens.md", "clone/notes/plan.md",
                                  "tasks/t1.json", "STATUS.md", "PLAN.md", "clone/evidence/x.log"])
def test_the_leads_notes_tasks_and_evidence_are_never_held(lead, env, path):
    assert tool(lead, env, path)[0] == 0


@pytest.mark.parametrize("path,name,ti", APP[:3])
def test_a_unit_is_never_held_by_it(lead, env, path, name, ti):
    claim(lead)
    code, err = tool(lead, env, path, name, agent="a1", **ti)
    assert "build-shell has committed" not in err and "while unit build-shell" not in err


@pytest.mark.parametrize("ends,held", [(["green"], False), (["red", "none"], False), (["red", "checking"], False),
                                       (["red"], True), ([], True)])
def test_it_opens_once_build_shell_passed_or_failed_twice(lead, env, ends, held):
    """Done (its stop passed) opens it; two failed shell units hand the shell to the lead (fanout's fallback)."""
    shell(lead, *ends)
    assert (tool(lead, env, "seed.py")[0] == 2) is held


def test_screen_unit_commits_from_an_older_build_open_it(lead, env):
    git(lead, "commit", "-q", "--allow-empty", "-m", "unit:build-g1")
    assert tool(lead, env, "server.py", "Edit", old_string="a", new_string="b")[0] == 0


@pytest.mark.parametrize("cmd", ["sed -i '' 's/a/b/' server.py", "cat > seed.py <<'EOF'\nx = 1\nEOF",
                                 "echo x > actions/payer.py"])
def test_a_bash_write_to_an_app_file_is_held_too(lead, env, cmd):
    (lead / "server.py").write_text("a\n")
    (lead / "actions").mkdir()
    code, err = bash(lead, env, cmd)
    assert code == 2 and "build-shell" in err, err


def test_a_clone_without_brief_types_is_not_held_by_write_or_bash(lead, env):
    """fanout.py cannot run before the brief has types, so the hold would only open by its escape."""
    (lead / "clone" / "private" / "brief.md").write_text("# no types yet\n")
    assert tool(lead, env, "server.py", "Edit", old_string="a", new_string="b")[0] == 0
    assert tool(lead, env, "seed.py")[0] == 0


def test_a_clone_note_never_reads_the_finish_clock(lead, monkeypatch):
    """The cheap checks run first: a write to a note or to an open hold never reads the spend file."""
    def boom(*a, **k):
        raise AssertionError("past_finish read")
    monkeypatch.setattr(holds, "past_finish", boom)
    assert opening.shell_refusal(lead, lead / "clone" / "notes" / "n.md") is None
    holds.update(lead, "open:shell", lambda _: "build-shell done")
    assert opening.shell_refusal(lead, lead / "server.py") is None


def test_not_in_an_interactive_build_and_it_escapes(lead, env, monkeypatch):
    (lead / "clone" / "config.json").write_text(json.dumps({"build_mode": "interactive"}))
    assert tool(lead, env, "seed.py")[0] == 0
    (lead / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    holds.update(lead, "refusal:shell", lambda _: {"at": 0, "n": opening.ESCAPE})
    assert tool(lead, env, "seed.py")[0] == 0   # past ESCAPE refusals the hold opens for good
    assert tool(lead, env, "server.py", "Edit", old_string="a", new_string="b")[0] == 0


def test_skill_and_stage1_state_the_rule_the_hook_holds():
    skill = (PLUGIN / "skills" / "clone-from-videos" / "SKILL.md").read_text()
    stage1 = (PLUGIN / "skills" / "clone-from-videos" / "references" / "stage-1.md").read_text()
    for text in (skill, stage1):
        assert "a hook refuses your" in text and "until build-shell has" in text
    assert "you write the shell and seed only when fanout.py says that unit failed\ntwice" not in skill


# ---------------------------------------------------------------- lead context: the units read the frames
def test_the_survey_card_lists_the_sheets_and_leaves_the_frames_to_the_units(root):
    lines = opening.card_lines(root, full=True)
    survey = next(ln for ln in lines if ln.startswith("SURVEY NOW"))
    assert "sheet_1.jpg" in survey and "types_01.jpg" in survey and "v1/f1.jpg" not in survey
    assert any("the units read them" in ln for ln in lines)
    order = next(ln for ln in lines if ln.startswith("ORDER"))
    assert "you write the shell" not in order and "build-shell" in order


# ---------------------------------------------------------------- C4: long scripts in the foreground
CHECK_ENV = "cd {root} && python3 /p/bench-clone/skills/validate-benchmark/scripts/check_env.py ."


@pytest.fixture
def long_env(env):
    return {**env, "BASH_DEFAULT_TIMEOUT_MS": "600000"}


@pytest.mark.parametrize("cmd,ti", [
    (CHECK_ENV, {}),                                                   # the smoke's call: no timeout, 10-min default
    ("python3 /p/scripts/check_tasks.py .", {}),
    ("python3 /p/scripts/sweep_controls.py . --base-url http://127.0.0.1:9", {}),
    ("python3 /p/scripts/gates.py .", {"timeout": 600000}),
    ("python3 /p/scripts/walk_golden.py . --task t1 t2", {}),
])
def test_a_long_script_in_the_foreground_is_refused(root, long_env, cmd, ti):
    code, err = bash(root, long_env, cmd.format(root=root), **ti)
    assert code == 2 and "run it with run_in_background and wait for the notification" in err.lower(), err


@pytest.mark.parametrize("cmd,ti,agent", [
    (CHECK_ENV, {"run_in_background": True}, None),
    (CHECK_ENV, {"timeout": 120000}, None),
    (CHECK_ENV, {}, "a1"),                                             # a unit waits on its own check
    ("python3 /p/scripts/check_env.py --help", {}, None),
    ("python3 /p/scripts/check_tasks.py . --short --task t1", {}, None),
    ("python3 /p/scripts/check_tasks.py . --task t1 2>&1 | tail -20", {}, None),   # redirections and a path (s3 r4)
    ("python3 /p/scripts/check_tasks.py . --task t1 > log", {}, None),
    ("python3 /p/scripts/check_tasks.py --task=t1 .", {}, None),
    ("grep -n check_env.py STATUS.md", {}, None),
])
def test_quick_modes_background_and_units_pass(root, long_env, cmd, ti, agent):
    code, err = bash(root, long_env, cmd.format(root=root), agent=agent, **ti)
    assert "run_in_background and wait" not in err, err


def test_a_monitor_shaped_call_streaming_a_long_script_passes(root, long_env):
    """Monitor's PreToolUse arrives as Bash with no timeout and no run_in_background: it streams in the background."""
    code, err = run("guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Monitor", "cwd": str(root),
                                 "tool_input": {"command": "python3 /p/scripts/check_tasks.py . 2>&1 | tail -5"}},
                    long_env)
    assert "run_in_background and wait" not in err, err


@pytest.mark.parametrize("cmd", ["until curl -sf http://127.0.0.1:9/; do sleep 1; done; python3 /p/scripts/check_tasks.py .",
                                 "curl -sf http://127.0.0.1:9/ && python3 /p/scripts/check_env.py ."])
def test_a_health_poll_in_front_of_a_long_script_does_not_open_the_foreground(root, long_env, cmd):
    """A Bash call with no timeout under a long session default is judged by that default, whatever precedes it."""
    code, err = bash(root, long_env, cmd)
    assert code == 2 and "run_in_background and wait" in err, err


@pytest.mark.parametrize("cmd", ["python3 /p/scripts/check_env.py .", "python3 /p/scripts/gates.py .",
                                 "python3 /p/scripts/check_tasks.py ."])
def test_past_the_finish_clock_every_long_script_runs_in_the_foreground(root, monkeypatch, cmd):
    import guard
    monkeypatch.setattr(guard, "default_timeout_ms", lambda: 600000)
    data = {"cwd": str(root)}
    assert guard.long_script_refusal(cmd, {}, data)                      # before the close-out: refused
    monkeypatch.setattr(guard, "_past_finish", lambda d: True)
    assert guard.long_script_refusal(cmd, {}, data) is None


@pytest.mark.parametrize("cmd,hit", [("git commit -qm gates .", False), ("echo -m check_env", False),
                                     ("python3 -m gates .", True), ("python3 -u -m check_env .", True)])
def test_the_dash_m_form_needs_a_python_interpreter(cmd, hit):
    import guard
    assert bool(guard.LONG_SCRIPT.search(cmd)) is hit


def test_with_the_2_minute_default_a_call_with_no_timeout_passes(root, env):
    assert "run_in_background and wait" not in bash(root, env, CHECK_ENV.format(root=root))[1]


# ---------------------------------------------------------------- no wakeup after DONE
def clocked(root, tmp_path, budget=True, mode="solo"):
    """A build with a stated budget and a clock (a transcript whose first entry is 5 minutes old)."""
    (root / "clone" / "config.json").write_text(json.dumps({"build_mode": mode, **({"budget_min": 120} if budget else {})}))
    tr = tmp_path / "t.jsonl"
    tr.write_text(json.dumps({"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 300))}) + "\n")
    return str(tr)


@pytest.mark.parametrize("mode,budget,agent,refused", [
    ("solo", True, None, True),
    ("solo", True, "a1", False),           # a unit's own wakeup is not the lead's
    ("solo", False, None, False),          # no stated budget: no unattended clock (wait_refusal's gate)
    ("interactive", True, None, False),    # a user may ask for a cron or a loop on a finished clone
])
def test_a_wakeup_after_done_is_refused_only_in_an_unattended_solo_build(root, tmp_path, mode, budget, agent, refused):
    import guard
    tr = clocked(root, tmp_path, budget, mode)
    data = {"tool_name": "ScheduleWakeup", "cwd": str(root), "transcript_path": tr, **({"agent_id": agent} if agent else {})}
    assert guard.done_wakeup_refusal(data) is None
    (root / "STATUS.md").write_text("# Status\nState: DONE\n")
    assert (guard.done_wakeup_refusal(data) == guard.DONE_WAKE_WHY) is refused


@pytest.mark.parametrize("name", ["ScheduleWakeup", "CronCreate"])
def test_an_interactive_build_with_done_may_schedule(root, env, tmp_path, name):
    tr = clocked(root, tmp_path, mode="interactive")
    (root / "STATUS.md").write_text("# Status\nState: DONE\n")
    payload = {"hook_event_name": "PreToolUse", "tool_name": name, "cwd": str(root), "transcript_path": tr,
               "tool_input": {"cron": "0 * * * *", "prompt": "check in"}}
    assert run("guard.py", payload, env) == (0, "")


def test_hooks_json_sends_wakeups_to_the_guard():
    pre = {e["matcher"]: e["hooks"][0]["command"] for e in
           json.loads((HOOKS / "hooks.json").read_text())["hooks"]["PreToolUse"]}
    m = next(k for k, v in pre.items() if "guard.py" in v and "look_guard" not in v and "read_guard" not in v
             and "agent_guard" not in v)
    assert {"ScheduleWakeup", "CronCreate"} <= set(m.split("|"))


def test_the_lead_fidelity_guide_leaves_full_size_frames_to_the_units():
    """The FIDELITY guide reaches the lead only (main thread); 0.51.1 has the lead read sheets and trace notes and the
    units read their types' full-size frames. A guide telling the lead to read every type's frames undoes that."""
    import guides
    text = guides.FIDELITY.lower()
    assert "then each type's full-size frames" not in text
    assert "for the units that build each type" in text and "trace notes" in text
