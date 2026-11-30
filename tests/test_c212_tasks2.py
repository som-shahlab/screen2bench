"""c212 task system v2: no task cap, an anchor task per recorded workflow, copy-aware planning (anchor, option,
lookup), the --ship check (static + task_lint + one golden replay on one server, foreground-safe, never the full
check), task-builders by default, graded lookups, seed appends spread over screens, minutes left on the scoreboard.
Synthetic projects only; nothing from any recording is used or printed."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
HOOKS = PLUGIN / "hooks"
SCRIPTS = PLUGIN / "skills" / "validate-benchmark" / "scripts"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(SCRIPTS))

from test_look_guard import env, root  # noqa: E402,F401  (fixtures)

SKILL = PLUGIN / "skills" / "write-tasks" / "SKILL.md"
EXAMPLES = PLUGIN / "skills" / "write-tasks" / "references" / "examples.md"
BUILDER = PLUGIN / "agents" / "task-builder.md"
CRITIC = PLUGIN / "agents" / "task-critic.md"
CFV = PLUGIN / "skills" / "clone-from-videos" / "SKILL.md"
STAGE3 = PLUGIN / "skills" / "clone-from-videos" / "references" / "stage-3.md"
STAGE1 = PLUGIN / "skills" / "clone-from-videos" / "references" / "stage-1.md"


def tasks_guide() -> str:
    import guides
    return guides.TASKS


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def step8() -> str:
    return next(ln for ln in CFV.read_text().splitlines() if ln.startswith("8. "))


# ---------------------------------------------------------------- 1: no task cap
CAPS = ("at most 6 in a build", "at most 2 per recorded workflow", "at most 6 in all", "at most 6 tasks",
        "up to 6 distinct", "more are not scored")


def test_no_fixed_task_cap_survives_in_any_text_a_model_reads():
    texts = [p.read_text() for p in PLUGIN.rglob("*.md")] + [tasks_guide()]
    for t in texts:
        low = flat(t).lower()
        for c in CAPS:
            assert c not in low, c
    for t in (SKILL.read_text(), tasks_guide()):   # 0.53.2: 1-3 flow tasks per workflow, novel tasks uncapped
        assert "no cap on novel tasks" in flat(t).lower()


# ---------------------------------------------------------------- 2: anchor first
@pytest.mark.parametrize("path", [SKILL, EXAMPLES, BUILDER, CRITIC, CFV, STAGE3, None])
def test_every_task_text_puts_the_anchor_with_the_recorded_result_first(path):
    t = flat(path.read_text() if path else tasks_guide()).lower()
    assert "anchor" in t
    assert re.search(r"(decision and side effects|recorded result|the recording shows)", t)


def test_flow_tasks_keep_the_recorded_result_and_novel_tasks_are_other_work():
    """0.53.2 two tracks: another result on the recorded path (a trap or an option sweep) is no flow task; an exception
    path the recordings show on another record is novel work."""
    for t in (flat(SKILL.read_text()), flat(tasks_guide())):
        assert "up to 2 more on records whose facts lead to the recorded result" in t
        assert "never the same path with only the option changed" in t or "never the same path with another option" in t
    assert "anchor differs from the recording" in flat(CRITIC.read_text())


# ---------------------------------------------------------------- 3: copy-aware planning
def test_the_plan_lists_kind_record_facts_and_answer_and_copies_count_once():
    for t in (flat(SKILL.read_text()), flat(tasks_guide())):
        assert "track (flow or novel)" in t and "expected answer" in t and "the table rows it covers" in t
        assert "one task per other option" not in t and "kind (anchor, option or lookup)" not in t


# ---------------------------------------------------------------- 5: builders by default
def test_builders_are_the_default_and_the_lead_writes_only_after_two_failures():
    s = flat(SKILL.read_text())
    assert "Without the Agent tool, write each task yourself" not in s
    assert "write that task yourself" in s and "write that task yourself" in flat(tasks_guide())
    assert "at most 3 running at a time" in s and "names.py" in s


# ---------------------------------------------------------------- 6 + 8: graded lookups, seed appends
@pytest.mark.parametrize("path", [SKILL, BUILDER, None])
def test_each_deciding_fact_screen_gets_a_one_point_view_eval(path):
    t = flat(path.read_text() if path else tasks_guide())
    assert "is checked (1 point) only where that screen shows a deciding fact" in t


@pytest.mark.parametrize("path", [SKILL, BUILDER, None])
def test_an_appended_record_spreads_its_facts_over_screens_after_the_recorded_rows(path):
    t = flat(path.read_text() if path else tasks_guide())
    assert "2-3" in t and re.search(r"after the recorded rows", t) and "first screen" in t


# ---------------------------------------------------------------- 9: clone-from-videos step 8
def test_step_8_agrees_with_the_task_standard():
    s = step8()
    assert "quotes each typed phrase" not in s and "quick_check.py --fast" not in s
    assert "follow the task standard" in s and "--ship" in s and "anchor" in s
    assert "quick_check.py . --fast" not in next(ln for ln in STAGE1.read_text().splitlines()
                                                  if "anchor task per recorded workflow" in ln)


# ---------------------------------------------------------------- 4: --ship
def test_skill_step_3_ships_on_ship_and_proves_with_the_full_check_in_the_background():
    s = flat(SKILL.read_text())
    assert "--task <id> --ship" in s and "Neither `--ship` nor `--quick` is the task check" in s
    assert "Only a VALIDITY RED" in s and "A task whose golden replays is never moved out" in s
    assert "a TL1 RED is not" not in s and "fix each RED it lists or move that task out" not in s
    assert "--ship" in tasks_guide() and "Neither --ship nor --quick is the task check" in tasks_guide()


@pytest.mark.parametrize("cmd", ["python3 /p/scripts/check_tasks.py . --ship",
                                 "python3 /p/scripts/check_tasks.py --ship --task t1 t2 2>&1 | tail -20"])
def test_the_ship_check_may_run_in_the_foreground(root, monkeypatch, cmd):
    import guard
    monkeypatch.setattr(guard, "default_timeout_ms", lambda: 600000)
    monkeypatch.setattr(guard, "_past_finish", lambda d: False)
    data = {"cwd": str(root)}
    assert guard.long_script_refusal("python3 /p/scripts/check_tasks.py .", {}, data)   # the full check: background
    assert guard.long_script_refusal(cmd, {}, data) is None


def _ship_log(r: Path) -> Path:
    import check_tasks as ct
    ev = r / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    p = ev / "check_tasks-20261121T000000Z-1.log"
    p.write_text(f"check_tasks: 1 task(s)\n{ct.SHIP_MARK}\ncheck_tasks started 1\ncheck_tasks ids: t1\n"
                 "build: abcdef1\nRESULT: GREEN\n")
    return p


def test_a_ship_log_is_never_the_full_task_check(tmp_path):
    import build_hold
    import check_tasks as ct
    import holds
    import worklist
    assert ct.SHIP_MARK.startswith(worklist.SHIP_MARK)
    (tmp_path / "clone" / "tasks").mkdir(parents=True)
    (tmp_path / "clone" / "tasks" / "t1.json").write_text("{}")
    _ship_log(tmp_path)
    assert worklist.full_check_logs(tmp_path, 1) == []
    assert build_hold._task_logs(tmp_path) == []
    assert not holds.TASK_CHECK_CMD.search("python3 check_tasks.py --ship")
    assert holds.TASK_CHECK_CMD.search("python3 check_tasks.py")


def test_check_tasks_ship_runs_static_lint_and_one_golden_replay_only(tmp_path, monkeypatch, capsys):
    import check_tasks as ct
    from test_clean_check_tasks import make_task, project
    calls = []

    def ship(root, tasks, log, base, served):
        calls.append([t["id"] for t in tasks])
        return [{"check": "V2", "verdict": "GREEN", "task": t["id"], "msg": "golden replay passes every eval"}
                for t in tasks]

    def no_variants(*a, **k):
        raise AssertionError("--ship must not run the variant replays")
    monkeypatch.setattr(ct, "ship_findings", ship)
    monkeypatch.setattr(ct, "dynamic_findings", no_variants)
    monkeypatch.chdir(project(tmp_path, [make_task("clean-1"), make_task("clean-2")]))
    ct.main(["--ship", "--task", "clean-1"])
    out = capsys.readouterr().out
    assert calls == [["clean-1"]]
    assert ct.SHIP_MARK in out and "V2 reference solution: 0 RED, 0 WARN, 1 GREEN" in out
    assert re.search(r"(?m)^TL task_lint: \d+ RED", out)      # task_lint ran for the named task
    log = sorted((tmp_path / "clone" / "evidence").glob("check_tasks-*.log"))[-1].read_text()
    assert log.splitlines()[1] == ct.SHIP_MARK   # on its second line, inside the work list's head read
    with pytest.raises(SystemExit):
        ct.main(["--ship", "--quick"])


# ---------------------------------------------------------------- 7: minutes left
def test_the_scoreboard_prints_the_minutes_left(tmp_path, monkeypatch):
    import scoreboard as sb
    import stage
    from test_scoreboard import board, mkproj
    r = mkproj(tmp_path)
    (r / "clone" / "private" / "request.txt").write_text("Build it. You have 2 hours.")
    monkeypatch.setattr(stage, "minutes", lambda root: 34.4)
    left = sb.room_min(r)
    assert left is not None
    out = board(r)
    assert f"Left: {left:.0f} minutes before the finish (FINISH NOW)" in out
    assert "Time: minute 34" in out   # what it printed before stays


# ================================================================ second batch: audit fixes and gap items
TASKS_MD = PLUGIN / "skills" / "build-environment" / "references" / "tasks.md"
LINT = SCRIPTS / "task_lint.py"


def _free_text_task(rubrics: int) -> dict:
    golden = [{"click": f"Step {k}"} for k in range(16)] + [{"fill": "Note", "text": "the item came back late and opened"}]
    return {"id": "t-free", "goal": "x", "golden": golden,
            "evals": [{"type": "jmespath", "query": "a", "expected_value": "b", "points": 3}]
            + [{"type": "llm_judge", "rubric": f"fact {k}", "points": 1} for k in range(rubrics)]}


@pytest.mark.parametrize("n,red", [(0, True), (1, True), (2, False), (3, False)])
def test_tl10_free_text_needs_a_rubric_per_element(n, red):
    import task_lint
    got = [f for f in task_lint.tl10(_free_text_task(n)) if f[0] == "TL10"]
    assert bool(got) == red and all(v == "RED" for _, v, _ in got)
    plain = _free_text_task(0)
    plain["golden"][-1]["text"] = "TRK-0142"          # a value, not free text: no rubric needed
    assert task_lint.tl10(plain) == []


@pytest.mark.parametrize("path", [SKILL, BUILDER, EXAMPLES, None])
def test_the_rubric_rule_is_one_per_element_never_one_catch_all(path):
    t = flat(path.read_text() if path else tasks_guide())
    assert ("one rubric per element" in t or "catch-all rubric" in t) and "each deciding fact it names" in t


def test_a_single_task_lint_run_never_overwrites_the_set_log(tmp_path, monkeypatch, capsys):
    import task_lint
    import worklist
    (tmp_path / "clone" / "tasks").mkdir(parents=True)
    for x in ("a", "b"):
        (tmp_path / "clone" / "tasks" / f"{x}.json").write_text('{"id": "%s"}' % x)
    monkeypatch.setattr(task_lint, "lint", lambda rows: {"a": [("TL1", "RED", "short")], "b": []})
    assert task_lint.main([str(tmp_path)]) == 1                        # the set: RED, written
    assert task_lint.main([str(tmp_path), "--task", "b"]) == 0          # one task: GREEN, never the set's log
    log = (tmp_path / "clone" / "evidence" / "task_lint" / "task_lint.txt").read_text()
    assert "RESULT: RED" in log
    assert worklist.task_lint_info(tmp_path) is not None               # item 3 stays open


HEALTH = re.compile(r"denial|prior.?auth|\bdme\b|\bfax|payer|remittance|authoriz|patient|clinical|referral|"
                    r"claim|coverage|diagnos|prescri", re.I)


def test_examples_use_a_domain_no_build_records():
    t = EXAMPLES.read_text()
    assert not HEALTH.search(t), HEALTH.search(t).group(0)
    assert "anchor" in t.lower() and "Goal rewrites" in t and "## Checks" in t
    assert not HEALTH.search(SKILL.read_text())


@pytest.mark.parametrize("path", [SKILL, STAGE3, TASKS_MD, LINT, None])
def test_no_benchmark_shape_number_the_prompt_does_not_state(path):
    t = flat(path.read_text() if path else tasks_guide())
    for n in ("40-80", "15-25", "aim for 20+"):
        assert n not in t, n


def test_the_guide_names_no_scored_column():
    t = tasks_guide()
    assert "half the score" not in t and "column" not in t
    assert "column" not in SKILL.read_text()


def test_the_critic_judges_a_blind_pick_after_the_anchor_and_a_wrong_decision_only_costs_its_points():
    """The anchor's answer is the recorded one, so a blind pick equal to it is no leak. 0.53.2 (user 11-21): no weight
    rule on top of the rubric: a wrong decision loses the decision's points, the other evals score on their own."""
    c = flat(CRITIC.read_text())
    assert "In a novel task, a blind pick equal to the expected answer" in c and "a flow task repeats the recorded result" in c
    assert "usual answer passes" not in c and "60% or more (give the score" not in c
    s = flat(SKILL.read_text())
    assert "scores under 60%" not in s and "a wrong decision loses the decision's points" in s


def test_tasks_md_agrees_with_the_task_standard():
    t = flat(TASKS_MD.read_text())
    assert "every structured value given in the goal" not in t
    assert "Name, in the goal, every field an eval reads" not in t
    assert "A **verifier** (who never saw the builder's notes) writes the goal" not in t
    assert "the goal never names the field" in t


def test_a_red_task_is_parked_never_deleted():
    s = flat(SKILL.read_text())
    assert "A task that is still RED does not ship" not in s
    assert "parks a task: the close-out moves it to `clone/private/drafts/<id>.red.json` (never deleted" in s


def _twin(tid, golden):
    return {"id": tid, "workflow": "W1", "golden": golden,
            "evals": [{"type": "jmespath", "query": f"items[?id=='{tid.upper()}-1'].resolution | [0]",
                       "expected_value": "Refund"}]}


def test_the_same_decision_through_other_lookups_is_no_twin():
    import check_tasks as ct
    a = [{"click": "Queue"}, {"click": "Open"}, {"click": "Order"}, {"click": "Tracking"}, {"select": "Resolution", "option": "Refund"}, {"click": "Save"}]
    b = [{"click": "Queue"}, {"click": "Open"}, {"click": "Photos"}, {"click": "Damage report"}, {"click": "History"},
         {"click": "Carrier"}, {"select": "Resolution", "option": "Refund"}, {"click": "Save"}]
    many = [_twin(t, list(a)) for t in ("c", "d", "e")]
    assert ct.check_twins([_twin("a", a), _twin("b", b)] + many[:2]) == {}   # a lookup task, and 3 flow tasks: allowed
    assert set(ct.check_twins([_twin("a", a)] + many)) == {"e"}   # a 4th through the same lookups: a twin


def test_an_exact_match_of_hidden_free_text_of_any_length_is_red():
    import task_rules as tr
    t = {"id": "t1", "goal": "Work return RT-1 and leave a note.", "golden": [{"fill": "Return note", "text": "Late, opened"}],
         "evals": [{"type": "jmespath", "query": "returns[?id=='RT-1'].note | [0]", "expected_value": "Late, opened"}]}
    assert tr.hidden_text(t, {"returns": [{"id": "RT-1", "note": ""}]}, ["queue"])
    t["goal"] += " The note reads: Late, opened."                       # given by the goal: grounded
    assert not tr.hidden_text(t, {"returns": [{"id": "RT-1", "note": ""}]}, ["queue"])


# ================================================================ c212 part 3: leak gate, lint never parks, orchestration
AGENTS = sorted((PLUGIN / "agents").glob("*.md"))
TEXT_FILES = [f for f in PLUGIN.rglob("*") if f.is_file() and f.suffix in (".md", ".py", ".json", ".txt", ".sh")]


def test_hidden_metadata_keys_are_settled_outcome_and_outcome_basis_everywhere():
    old = [str(f.relative_to(PLUGIN)) for f in TEXT_FILES
           if "expected_outcome" in f.read_text(errors="ignore") or "decision_rationale" in f.read_text(errors="ignore")]
    assert old == []
    import task_lint
    t = {"metadata": {"outcome_basis": "x" * 20, "what_makes_it_hard": "y" * 20,
                      "deciding_facts": ["a on screen one", "b on screen two"], "options": ["p", "q"]}}
    assert any("settled_outcome" in row[-1] for row in task_lint.tl5(t))


def test_the_task_critic_description_uses_no_scorer_word():
    head = CRITIC.read_text().split("---")[1]
    assert not re.search(r"(?i)\b(judges?|scorer|grader|validator|crawl)", head)


def test_task_lint_helpers_are_rewritten():
    import task_lint
    for gone in ("_options", "_golden_removes", "_grams"):
        assert not hasattr(task_lint, gone)
    assert task_lint.word_runs("a b c d e f g".split()) and task_lint.option_list({"metadata": {"options": ["p"]}})


def test_a_task_lint_red_never_parks_a_task():
    import build_hold
    import check_tasks
    assert check_tasks.red_class("TL", "TL1 golden has 9 counted actions") == check_tasks.BAR
    row = "RED " + check_tasks._line({"task": "t1", "check": "TL", "msg": "TL1 golden has 9 counted actions",
                                       "verdict": "RED"})
    assert "[BAR:" in row and not build_hold.PARK_RE.findall(row)
    s = flat(SKILL.read_text())
    assert "its REDs (the answer or the options in the goal" in s
    assert "A task whose golden replays is never moved out" in s
    import task_lint
    assert "hard benchmark" not in (task_lint.__doc__ or "")


@pytest.mark.parametrize("path", AGENTS, ids=lambda p: p.stem)
def test_no_agent_brief_relies_on_a_plugin_variable(path):
    assert "${CLAUDE_PLUGIN_ROOT}" not in path.read_text()


def test_the_tasks_guide_hands_builders_the_plugin_directory():
    g = tasks_guide()
    assert str(PLUGIN.resolve()) in g and "{plugin}" not in g
    assert "plugin directory" in flat(SKILL.read_text())


def test_the_team_table_lists_task_builder_and_task_critic():
    rows = [ln for ln in CFV.read_text().splitlines() if ln.startswith("|")]
    assert any("bench-clone:task-builder" in r for r in rows) and any("bench-clone:task-critic" in r for r in rows)
    assert "task moves to `clone/tasks/`" not in flat(CFV.read_text())


def test_task_builders_run_three_at_a_time_with_room_for_a_workflow_of_tasks():
    assert re.search(r"(?m)^maxTurns: 150$", BUILDER.read_text())
    for t in (flat(SKILL.read_text()), flat(tasks_guide()), flat(STAGE3.read_text()), step8()):
        assert "at most 3" in t and not re.search(r"at most 2 (running )?at a time|\(2 at a time\)", t)


def test_task_builders_return_seed_rows_and_never_write_the_seed():
    b = flat(BUILDER.read_text())
    assert "never write `data/seed.json`" in b.lower() and "seed rows to append" in b
    assert "if the plan says so, the appended seed rows" not in b
    for t in (flat(SKILL.read_text()), flat(tasks_guide())):
        assert "builders never write the seed" in t.lower()


def test_the_lead_runs_the_full_task_check_in_the_background():
    s, g = flat(SKILL.read_text()), flat(tasks_guide())
    assert "run the full `check_tasks.py` in the background" in s
    assert "run the full `python3" in g and "in the background and fix each RED in its task" in g


def test_v5_step_no_eval_catches_is_fixed_before_a_builder_returns_and_first_at_the_finish():
    """c212 round: the dme task shipped with a golden step that can be left out with every eval passing (its own full
    check said V5 RED; the builder ran only --ship). The builder runs the full one-task check and returns only when
    V5 is clear; the lead's guide and the skill fix V5 first."""
    b = flat((PLUGIN / "agents" / "task-builder.md").read_text())
    assert "if your turns allow" not in b
    assert "check_tasks.py --task <id>` in the foreground" in b
    assert "Go to the next task only when it shows no RED (task_lint runs inside it; its length line is a WARN)" in b
    assert "add the eval that tells the wrong run apart" in b
    for t in (flat(SKILL.read_text()), flat(tasks_guide())):
        assert "any step that saves something left out" in t and "Fix each RED in its task" in t.replace("fix each RED", "Fix each RED"), t[:80]
