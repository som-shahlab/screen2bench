"""Tasks guide timing and the post-commit scoreboard:
- post_tool's TASKS_FRAC stays, as information only: past it the tasks guide arrives early, and nothing is refused,
  blocked or stopped because of the clock;
- the PostToolUse hook shows the scoreboard's 10-line form after a commit that touches app/, data or the task files,
  once per commit, under the 10,000-character hook limit and with no DONE marker line.
The hooks run as subprocesses on test_holds' synthetic solo clone (HOME and caches in tmp)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_holds import HOOKS, Clone, git, holds  # noqa: E402

sys.path.insert(0, str(HOOKS))
import guides  # noqa: E402
import post_tool  # noqa: E402

TASKS_HEAD = guides.TASKS[:40]


def _post(c, tool="Write", ti=None, agent=None):
    payload = {"hook_event_name": "PostToolUse", "cwd": str(c.root), "tool_name": tool,
               "transcript_path": str(c.tr), "tool_input": ti or {}}
    if agent:
        payload["agent_id"] = agent
    out = c.run("post_tool.py", payload)
    return out, (json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else "")


def _guard(c, tool, ti):
    import subprocess  # noqa: PLC0415
    p = subprocess.run([sys.executable, str(HOOKS / "guard.py")], capture_output=True, text=True, env=c.env, timeout=30,
                       input=json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(c.root),
                                         "transcript_path": str(c.tr), "tool_input": ti}))
    return p.returncode


# ---------------------------------------------------------------- TASKS_FRAC: information only
@pytest.mark.parametrize("ago,guide", [(10, False), (50, True)])   # 45 = TASKS_FRAC of 120
def test_tasks_frac_brings_the_tasks_guide_early_and_refuses_nothing(tmp_path, ago, guide):
    c = Clone(tmp_path, ago=ago)
    write = {"file_path": str(c.root / "app" / "b.js"), "content": "x"}
    assert _guard(c, "Write", write) == 0                         # an app write is never refused, at any minute
    out, ctx = _post(c, ti=write)
    assert (TASKS_HEAD in ctx) is guide                           # the guide: information, delivered as context
    assert "decision" not in (json.loads(out) if out else {})     # PostToolUse never blocks
    stop = c.stop()
    assert "work-list item(s) are open" in stop and "wrap-up" not in stop and "minute" not in stop.lower()
    assert c.stop() == ""                                         # past TASKS_FRAC the stop goes through as before


def test_tasks_frac_is_read_only_by_the_tasks_guide():
    src = {f.name: f.read_text() for f in HOOKS.glob("*.py")}
    users = sorted(n for n, s in src.items() if "TASKS_FRAC" in s)
    assert users == ["post_tool.py"] and post_tool.TASKS_FRAC == 0.375
    body = src["post_tool.py"]
    assert body.count("_tasks_due(") == 2   # its definition and the one call that brings the tasks guide


# ---------------------------------------------------------------- the scoreboard after an app commit
def _commit(c, path, text, msg="x"):
    p = c.root / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    git(c.root, "add", "-A")
    git(c.root, "commit", "-qm", msg)


def test_an_app_commit_shows_the_scoreboard_once_and_other_commits_do_not(tmp_path):
    c = Clone(tmp_path, ago=20)
    bash = {"command": "bash commit_units.sh screens app"}
    assert "Scoreboard (HEAD" not in _post(c, "Bash", bash)[1]          # the first HEAD seen is only recorded
    _commit(c, "app/app.js", "// T01\n")
    out, ctx = _post(c, "Bash", bash)
    assert "the scoreboard after this commit" in ctx and "Scoreboard (HEAD " in ctx and "\nNext: " in ctx
    assert len(out) < 10_000 and "decision" not in json.loads(out)
    assert not [ln for ln in ctx.splitlines() if holds.DONE_RE.match(ln) or holds.NEAR_DONE_RE.match(ln)]
    board = ctx.split("\n", 1)[1].splitlines()
    assert len(board) <= post_tool.BOARD_LINES + 1                       # the 10-line form plus its Next line
    assert "Scoreboard (HEAD" not in _post(c, "Bash", bash)[1]          # once per commit
    _commit(c, "README.md", "notes\n")                                   # a notes commit: no app, data or task change
    assert "Scoreboard (HEAD" not in _post(c, "Bash", bash)[1]
    _commit(c, "clone/tasks/wf-1.json", "{}\n")                          # a task file: shown
    assert "Scoreboard (HEAD" in _post(c, "Bash", bash)[1]
    _commit(c, "data/seed.json", "[]\n")                                 # seed data: shown, as one line when
    seen = _post(c, "Bash", bash)[1]
    assert "the scoreboard after this commit" in seen and "scoreboard unchanged since the last one" in seen


def test_the_commit_scoreboard_is_main_thread_and_bash_only(tmp_path):
    c = Clone(tmp_path, ago=20)
    bash = {"command": "git commit -qam x"}
    _post(c, "Bash", bash)
    _commit(c, "app/app.js", "// T01\n")
    assert "Scoreboard (HEAD" not in _post(c, "Bash", bash, agent="sub-1")[1]   # a subagent's commit: not shown to it
    assert "Scoreboard (HEAD" not in _post(c, "Read", {"file_path": str(c.root / "STATUS.md")})[1]
    assert "Scoreboard (HEAD" in _post(c, "Bash", bash)[1]                       # the main thread's next Bash call
