"""Cross-file coherence of the task system: every text an agent sees about tasks says the same thing.

Why this file exists: two live builds lost their task columns to texts that disagreed, and no test read both texts
(0.51.4: write-tasks step 3 parked a task for a length RED while the TASKS guide said length never parks; 0.51.5: the
task-builder returned after --ship "if your turns allow", so a step no eval caught shipped). Single-phrase pins in
other tests never compared files. Here each rule is checked across EVERY delivered text at once:
  1. STALE: a phrase that states a retired rule must appear nowhere an agent can read it;
  2. ONE PLACE: a fact the code owns (where parked tasks go) is stated the way the code does it, everywhere.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(PLUGIN / "hooks"))


def delivered() -> dict[str, str]:
    """Every text an agent can be shown: skills, references, agent briefs, and hook source (guide and refusal
    strings live there). Script sources are left out: their docstrings talk to maintainers, not agents."""
    out = {}
    for p in sorted(PLUGIN.rglob("*.md")):
        out[str(p.relative_to(PLUGIN))] = p.read_text()
    for p in sorted((PLUGIN / "hooks").glob("*.py")):
        out[str(p.relative_to(PLUGIN))] = literals(p)
    return out


def literals(path: Path) -> str:
    """The string literals of a hook module, docstrings left out: the texts a hook can print. Comments and
    docstrings explain retired rules to maintainers and are never shown to an agent."""
    tree = ast.parse(path.read_text())
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(getattr(first, "value", None), ast.Constant):
                docs.add(id(first.value))
    return "\n".join(n.value for n in ast.walk(tree)
                     if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs)


def flat(t: str) -> str:
    return " ".join(t.split())


# (phrase, why it is retired). Matched case-insensitively on whitespace-flattened text.
STALE = [
    ("clone/private/parked", "the close-out parks into clone/private/drafts/<id>.red.json (build_hold._park)"),
    ("clone/private/held", "no such folder: parked tasks go to clone/private/drafts/<id>.red.json"),
    ("fix each RED it lists or move that task out", "0.51.4 bug: only a VALIDITY RED parks a task"),
    ("a TL1 RED is not", "0.51.4 wording that let a length RED move a task out"),
    ("if your turns allow", "0.51.5 bug: the builder's full one-task check is required (V5)"),
    ("half the score", "scorer knowledge in the arm text"),
    ("45 minutes in", "retired task trigger: TASK_START owns when tasks start"),
    ("task phase keeps its time box", "no length given: sessions read it as 'time is up' at minute 3"),
    ("at most 2 per workflow", "retired cap (coverage, not a cap)"),
    ("at most 6 tasks", "retired cap (coverage, not a cap)"),
    ("one task per option", "retired task inventory"),
    ("Show the user the task list (id, tier, goal, number of evals) for approval",
     "a solo build has nobody to ask"),
    ("one verifier per flow writes the goals", "a fourth task-authoring path; task-builders write tasks"),
    ("write-evals", "a verifier never writes a task: task-builders do (one authoring path)"),
    ("full-size task", "length is the work's own (standard item 6), never a size gate"),
    ("so they do not count", "a short task whose golden replays counts and stays"),
    ("task_lint GREEN (", "task_lint findings are advice; DONE needs the full task check, not lint"),
    ("DUE once task_lint is GREEN", "the critic is due once the goldens replay"),
    ("move a task out of clone/tasks", "only a VALIDITY RED parks a task, and the close-out does it"),
    ("out of clone/tasks: a run with a wrong input", "the 0.51.x close-out text that moved BAR-RED tasks out"),
    ("a wrong run passes, or its", "a wrong run that passes is BAR (fix it), not a validity failure"),
    ("5+ evals", "no eval count to reach: one eval per saved change (standard item 3)"),
    ("at least 15 counted actions", "length is an outcome (standard item 6)"),
    ("The model to follow is the hard tier of an established", "points at one external benchmark"),
    ("count once (TL8)", "a copy is not counted once: its checks can pass on the other's state (standard item 7)"),
    ("then move the draft to `clone/tasks/`", "drafts are plan inputs; task-builders write tasks"),
]


@pytest.mark.parametrize("phrase,why", STALE, ids=[s[0][:40] for s in STALE])
def test_no_delivered_text_states_a_retired_task_rule(phrase, why):
    hits = [f for f, t in delivered().items() if phrase.lower() in flat(t).lower()]
    assert not hits, f"{phrase!r} ({why}) still in: {hits}"


def test_the_park_destination_named_in_text_is_the_one_the_close_out_uses():
    src = (PLUGIN / "hooks" / "build_hold.py").read_text()
    assert 'drafts / f"{p.stem}.red.json"' in src, "close-out park destination changed: update this test and texts"
    named = {f: re.findall(r"clone/private/(\w+)/(?:<id>|\S*)\.?(?:red)?", flat(t))
             for f, t in delivered().items() if re.search(r"\bpark", t, re.I)}
    wrong = {f: sorted(set(v) - {"drafts", "review", "fanout", "brief", "compare"}) for f, v in named.items()}
    wrong = {f: v for f, v in wrong.items() if v}
    assert not wrong, f"texts that talk about parking name another folder: {wrong}"
    skill = flat((PLUGIN / "skills" / "write-tasks" / "SKILL.md").read_text())
    assert "clone/private/drafts/<id>.red.json" in skill


# ------------------------------------------------------------------ one task standard, everywhere
STANDARD_TEXTS = ("skills/write-tasks/SKILL.md", "agents/task-builder.md", "agents/task-critic.md",
                  "skills/clone-from-videos/references/stage-3.md")


@pytest.mark.parametrize("rel", STANDARD_TEXTS)
def test_every_task_text_carries_the_one_task_standard_verbatim(rel):
    import guides
    assert flat(guides.TASK_STANDARD) in flat((PLUGIN / rel).read_text()), f"{rel} lacks the task standard verbatim"


def test_the_lead_guide_and_the_task_units_carry_the_standard():
    import guides
    assert guides.TASK_STANDARD in guides.TASKS
    src = (PLUGIN / "skills" / "clone-from-videos" / "scripts" / "fanout.py").read_text()
    assert "guides.TASK_STANDARD" in src and "guides.TASKS, " not in src, "task units must get the standard, not the lead's guide"


def test_task_units_and_task_repairs_are_spawned_as_task_builders():
    src = (PLUGIN / "skills" / "clone-from-videos" / "scripts" / "fanout.py").read_text()
    i = src.index("def task_units(")
    seg = src[i:src.index("V2_RED = re.compile", i)]
    assert "subagent_type bench-clone:task-builder" in seg and "subagent_type bench-clone:builder" not in seg
    j = src.index("def repair_units(")
    rep = src[j:src.index("\n\ndef ", j + 10)]
    assert 'unit_type[unit] = "task-builder"' in rep and "subagent_type bench-clone:{unit_type.get(unit, 'builder')}" in rep


def test_the_standard_states_the_soundness_rules_an_author_must_meet():
    """Each rule the full task check enforces is stated to the author in the standard, in plain words."""
    import guides
    t = flat(guides.TASK_STANDARD)
    for phrase in ("any step that saves something left out", "Any other text typed", "any other option picked",
                   "the same control on another row clicked", "No other task's finished state passes",
                   "only on words copied from the goal or the record", "every eval has a description",
                   "step_by_step is the golden in plain words", "a faithful task that stays shorter ships",
                   "never fewer", "already shows the answer", "are not copies", "one eval checks that copy against the generated value",
                   "never names a screen, tab, button or field", "no order the work does not need",
                   "the other records the work could touch are unchanged, joined to this record having changed",
                   "no two evals on one fact", "every eval can be failed by the agent's own action",
                   "naming the deciding fact that makes its expected value right", "checked for presence only",
                   "a control whose choices the screen shows"):
        assert phrase in t, phrase


def test_no_text_tells_the_lead_to_move_a_task_whose_golden_replays():
    """Only VALIDITY parks (check_tasks.RED_CLASS); every hook text that talks about moving a task says so."""
    import holds
    fin = flat(holds.finish_text(90, 100))
    assert "out of clone/tasks:" not in fin and "stays in clone/tasks" in fin


# ------------------------------------------------------------------ 0.52: the plain-words parts are required
def _ct():
    sys.path.insert(0, str(PLUGIN / "skills" / "verify-benchmark" / "scripts"))
    import check_tasks
    return check_tasks


def _task(**kw):
    t = {"id": "t", "goal": "g", "start": "/", "max_steps": 10, "step_by_step": ["Open the record"],
         "golden": [{"click": "Open"}], "evals": [{"type": "jmespath", "query": "a", "expected_value": 1,
                                                   "description": "a is set"}]}
    t.update(kw)
    return {k: v for k, v in t.items() if v is not None}


@pytest.mark.parametrize("kw,needle", [
    ({"step_by_step": None}, 'missing key "step_by_step"'),
    ({"step_by_step": []}, '"step_by_step" is empty'),
    ({"step_by_step": ["  "]}, '"step_by_step" is empty'),
    ({"evals": [{"type": "jmespath", "query": "a", "expected_value": 1}]}, "has no description"),
    ({"evals": [{"type": "jmespath", "query": "a", "expected_value": 1, "description": " "}]}, "has no description"),
])
def test_missing_plain_words_parts_are_red_and_fixed_never_parked(kw, needle):
    ct = _ct()
    red, _ = ct.schema_findings(_task(**kw), "t")
    hit = [m for m in red if needle in m]
    assert hit, red
    assert ct.red_class("V1", hit[0]) == ct.BAR


def test_a_complete_task_has_no_schema_red():
    red, _ = _ct().schema_findings(_task(), "t")
    assert not red, red


# ------------------------------------------------------------------ 0.52: lint is part of every task check
def test_task_lint_runs_in_the_ship_and_full_checks_and_its_reds_hold_the_bar():
    """task_lint carries the answer-in-goal, options, walk-through, unchecked-removal, look-share and copy rules: the
    full check (the DONE bar) must run it, not only --ship."""
    src = (PLUGIN / "skills" / "verify-benchmark" / "scripts" / "check_tasks.py").read_text()
    i = src.index("live = {t['id'] for t in fit}")
    assert src.index("if a.ship:", i) > src.index("lint_findings(root", i), "lint must run before the mode split"
    ct = _ct()
    assert ct.red_class("TL", "TL3 the decision's answer appears in the goal") == ct.BAR


def test_wrong_runs_left_unrun_by_the_budget_hold_the_task():
    src = (PLUGIN / "skills" / "verify-benchmark" / "scripts" / "walk_golden.py").read_text()
    assert "_row('V16', 'RED', tid, f'{n[\"skip\"]} variant(s) not run within" in src
    ct = _ct()
    assert ct.red_class("V16", "3 variant(s) not run within the 180 s budget, so the task is unproven") == ct.BAR


# ------------------------------------------------------------------ 0.52: the task set never ends empty
def test_done_is_held_while_a_commit_emptied_clone_tasks(tmp_path):
    """Fire test: c12 lost a whole build's tasks to a lead that moved them out to clear a RED. With every task file
    removed by a commit, DONE is refused with the restore command; with one task back, the guard is silent."""
    import subprocess
    import build_hold
    g = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)  # noqa: E731
    g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
    (tmp_path / "clone" / "tasks").mkdir(parents=True)
    (tmp_path / "clone" / "tasks" / "a.json").write_text("{}")
    g("add", "-A"); g("commit", "-qm", "task")
    assert build_hold.tasks_emptied(tmp_path) is None
    g("rm", "-q", "clone/tasks/a.json"); g("commit", "-qm", "remove held task")
    msg = build_hold.tasks_emptied(tmp_path)
    assert msg and "git checkout" in msg and "never removed to clear a privacy" in msg
    (tmp_path / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    (tmp_path / "clone" / "tasks" / "b.json").write_text("{}")
    assert build_hold.tasks_emptied(tmp_path) is None


def test_a_fresh_build_with_no_task_yet_is_not_held(tmp_path):
    import build_hold
    assert build_hold.tasks_emptied(tmp_path) is None


def test_an_uncommitted_removal_is_held_and_a_removed_placeholder_is_not(tmp_path):
    import subprocess
    import build_hold
    g = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)  # noqa: E731
    g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
    (tmp_path / "clone" / "tasks").mkdir(parents=True)
    (tmp_path / "clone" / "tasks" / ".gitkeep").write_text("")
    g("add", "-A"); g("commit", "-qm", "dir")
    g("rm", "-q", "clone/tasks/.gitkeep"); g("commit", "-qm", "no placeholder")
    assert build_hold.tasks_emptied(tmp_path) is None          # never had a task: nothing to restore
    (tmp_path / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    (tmp_path / "clone" / "tasks" / "a.json").write_text("{}")
    g("add", "-A"); g("commit", "-qm", "task")
    (tmp_path / "clone" / "tasks" / "a.json").rename(tmp_path / "held.json")   # moved out, not committed
    msg = build_hold.tasks_emptied(tmp_path)
    assert msg and "git checkout HEAD -- clone/tasks" in msg


def test_the_privacy_guide_says_a_red_is_never_cleared_by_removing_a_task():
    import guides
    assert "never by removing or moving a task out of clone/tasks" in flat(guides.PRIVACY)


def test_a_task_written_after_the_critic_reviewed_the_set_makes_the_critic_due_again(tmp_path):
    import worklist
    (tmp_path / "clone" / "tasks").mkdir(parents=True)
    (tmp_path / "clone" / "private" / "review").mkdir(parents=True)
    (tmp_path / "clone" / "tasks" / "wf1-1.json").write_text("{}")
    (tmp_path / "clone" / "private" / "review" / "tasks.critic.md").write_text("GREEN wf1-1\n")
    assert worklist.unreviewed_tasks(tmp_path) == []
    (tmp_path / "clone" / "tasks" / "wf1-2.json").write_text("{}")
    assert worklist.unreviewed_tasks(tmp_path) == ["wf1-2"]


def test_the_standard_comes_back_after_a_compaction_in_any_phase(tmp_path, monkeypatch):
    """Option tasks, repairs and critic fixes run in the fidelity and finish phases, whose guides carry no standard:
    once the task guide was shown, a compaction re-shows the standard with whatever guide the phase has."""
    import json as _json
    import guides
    import holds
    import session_context
    import worklist
    (tmp_path / "clone").mkdir()
    (tmp_path / "clone" / "config.json").write_text(_json.dumps({"build_mode": "solo"}))
    monkeypatch.setattr(worklist, "items", lambda root: [{"n": "1"}])
    monkeypatch.setattr(worklist, "render", lambda root, its: "work list")
    monkeypatch.setattr(worklist, "phase", lambda its: "finish")
    monkeypatch.setattr(guides, "text", lambda name, root: f"{name} guide")
    monkeypatch.setattr(holds, "finish_due", lambda root: None)
    monkeypatch.setattr(guides, "shown", lambda root, name: name == "tasks")
    _, g = session_context.work(tmp_path, "compact")
    assert guides.TASK_STANDARD in "\n".join(g)
    monkeypatch.setattr(guides, "shown", lambda root, name: False)
    _, g = session_context.work(tmp_path, "compact")
    assert guides.TASK_STANDARD not in "\n".join(g)
