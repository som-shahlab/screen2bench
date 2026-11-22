"""0.51.3: the fresh-context agents are asked for. In three stored builds no critic ran: one unread key frame kept the
first pass from opening, so the review never armed, the DONE hold never named it, and nothing on the card or after a
compaction named the agents. Synthetic clones only (test_look_guard's fixture)."""
import json
import sys
from pathlib import Path

import pytest

from test_look_guard import HOOKS, env, root, run  # noqa: F401  (fixtures)

sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(Path(HOOKS).parent / "skills" / "clone-from-videos" / "scripts"))
import holds  # noqa: E402
import opening  # noqa: E402
import scoreboard  # noqa: E402
import session_context  # noqa: E402
import worklist  # noqa: E402


def every_type_coded(root):
    (root / "app" / "app.js").write_text("// T01\n// T02\n")


def test_the_review_arms_once_every_type_has_code_with_a_key_frame_unread(root, monkeypatch):
    monkeypatch.setattr(holds, "past_finish", lambda *a, **k: None)
    assert opening.unread_key_frames(root)                           # the frames were never read
    assert not opening.review_due(root) and not scoreboard.review_open(root)   # T02 has no code yet
    every_type_coded(root)
    assert opening.review_due(root) and scoreboard.review_open(root)
    for cmd in ("python3 reach.py .", "python3 /p/scripts/fanout.py . --fix", "python3 quick_check.py ."):
        msg = opening.review_refusal(cmd, root)
        assert msg and "bench-clone:critic" in msg and "review_pairs.py" in msg, cmd
    for cmd in ("python3 quick_check.py . --fast", "python3 fanout.py .", "python3 fanout.py . --tasks"):
        assert opening.review_refusal(cmd, root) is None, cmd


@pytest.mark.parametrize("cost,held", [(7.9, True), (8.0, False)])
def test_the_review_lets_go_only_late_in_the_spend(root, cost, held):
    """The critics run in the background; the hold lets go at REVIEW_SPEND of the cap (0.51.2 had every type coded at
    about 64% of its cap, past the old 50% line)."""
    every_type_coded(root)
    (root / ".budget.json").write_text(json.dumps({"spent_usd": cost, "cap_usd": 10.0}))
    assert bool(opening.review_refusal("python3 reach.py .", root)) is held


def test_launched_agents_are_counted_and_shown_as_item_5(root, env):
    every_type_coded(root)
    it = worklist.reviews(root, has_tasks=True)
    assert not it["done"] and "DUE now" in it["detail"] and "task-critic" in it["detail"]
    calls = [("bench-clone:critic", "critic group A"), ("general-purpose", "critic group B"),
             ("bench-clone:verifier", "verify tasks"), ("bench-clone:phi-reviewer", "privacy"),
             ("bench-clone:task-critic", "task review"),
             ("general-purpose", "explore")]
    for kind, desc in calls:
        out = run("agent_guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Agent", "cwd": str(root),
                                     "tool_input": {"subagent_type": kind, "description": desc, "prompt": "x",
                                                    "run_in_background": True}}, env)
        assert out[0] == 0, out
    assert holds.agents_run(root) == {"critic": 2, "verifier": 1, "phi-reviewer": 1, "task-critic": 1}
    assert "phi-reviewer): 1 run" in worklist.reviews(root, has_tasks=True)["detail"]
    d = root / "clone" / "private" / "review"
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.md").write_text("# Review\n\n## Group A\n- s001\n")
    (d / "diffs_A.md").write_text("- [ ] x\n")
    assert worklist.reviews(root, has_tasks=True)["done"]


def test_a_foreground_phi_reviewer_is_refused_and_not_counted(root, env):
    code, _ = run("agent_guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Agent", "cwd": str(root),
                                     "tool_input": {"subagent_type": "bench-clone:phi-reviewer", "prompt": "x",
                                                    "run_in_background": False}}, env)
    assert code == 2 and holds.agents_run(root) == {}


def test_the_card_names_the_agents_and_item_5(root):
    every_type_coded(root)
    text = session_context.card(root, "compact")
    for kind in ("bench-clone:critic", "bench-clone:verifier", "bench-clone:phi-reviewer"):
        assert kind in text, kind
    assert "5 fresh-context reviews" in text


def test_no_fix_pass_nudge_while_the_review_is_due(root):
    """The lane line would send the lead to fanout.py --fix, which waits for the review: each refused --fix would spend
    one of the review's escape refusals, so the line stays quiet until the critics ran."""
    import post_tool
    every_type_coded(root)
    assert opening.review_due(root) and post_tool.lane_line(root, {}, None) == ""


def test_the_privacy_reviewer_is_due_once_the_fidelity_review_closes(root):
    """Asked for at the review's close, not at DONE: the finish line lifts the DONE hold, and a stored build that ran to
    it never launched the privacy reviewer."""
    every_type_coded(root)
    assert "once the fidelity review closes" in worklist.reviews(root, has_tasks=True)["detail"]
    d = root / "clone" / "private" / "review"
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.md").write_text("# Review\n\n## Group A\n- s001\n")
    (d / "diffs_A.md").write_text("- [ ] x\n")
    det = worklist.reviews(root, has_tasks=True)["detail"]
    assert "DUE now (the fidelity review is closed)" in det and "bench-clone:phi-reviewer" in det, det


def test_the_task_brief_prints_the_privacy_reviewer_spawn_line_once_the_review_closes(root, capsys):
    """A lead acts on a script's spawn line (the verifier, from fanout.py --tasks, ran in every stored build) and passed
    over the privacy reviewer when it was one clause of the work list: --tasks prints its spawn line too, once the
    fidelity review has closed and none has run; --phi-review prints it alone."""
    import subprocess
    import fanout
    every_type_coded(root)
    g = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    if not (root / ".git").exists():
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "app"], cwd=root, check=True)
    subprocess.run(["git", "-c", "commit.gpgsign=false", "commit", "-qm", "x"], cwd=root, check=True, env={**__import__("os").environ, **g})
    assert fanout.main([str(root), "--tasks"]) == 0
    assert "phi-reviewer" not in capsys.readouterr().out                 # the review has not closed
    d = root / "clone" / "private" / "review"
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.md").write_text("# Review\n\n## Group A\n- s001\n")
    (d / "diffs_A.md").write_text("- [ ] x\n")
    assert fanout.main([str(root), "--tasks"]) == 0
    out = capsys.readouterr().out
    assert "subagent_type bench-clone:verifier" in out
    assert "also spawn ONE Agent: subagent_type bench-clone:phi-reviewer, run_in_background: true" in out, out
    brief = (root / "clone" / "private" / "fanout" / "phi-review.md").read_text()
    assert "export dir" in brief and "/clone/evidence/phi-review-" in brief and "/clone/private/" not in brief
    # a helper's shell runs read-only git only (guard.py): the script made the export, the brief asks for none
    assert "git archive" not in brief and "tar -x" not in brief and "mkdir" not in brief, brief
    exp = next((root / "clone" / "evidence").glob("export-*"))
    assert (exp / "app" / "app.js").is_file() and not (exp / ".git").exists()
    assert "fanout.py . --phi-review" in worklist.reviews(root, has_tasks=True)["detail"]
    holds.update(root, "agents_run", lambda _: {"critic": 1, "verifier": 1, "phi-reviewer": 1})
    assert fanout.main([str(root), "--tasks"]) == 0
    assert "phi-reviewer" not in capsys.readouterr().out                 # one already ran
    assert fanout.main([str(root), "--phi-review"]) == 0
    assert "Spawn ONE Agent: subagent_type bench-clone:phi-reviewer" in capsys.readouterr().out
