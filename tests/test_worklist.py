"""Work list (hooks/worklist.py): its place on the session card survives both cuts, and the advisory
line flags a goal that states an eval's expected value (typed inputs exempt)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1] / "bench-clone" / "hooks"
sys.path.insert(0, str(HOOKS))
import session_context  # noqa: E402
import worklist  # noqa: E402


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "ws"
    (r / "clone" / "private").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo", "budget_min": 120}))
    (r / "clone" / "private" / "brief.md").write_text("".join(f"- T{k:02d} · workflow · 1 screen(s) · x\n"
                                                              for k in range(1, 26)))
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    return r


def test_the_work_list_survives_the_40_line_cut(root):
    (root / "clone" / "NOW.md").write_text("State: PAUSED\n## Status\n" + "".join(f"- line {k}\n" for k in range(80)))
    card = session_context.card(root, "startup")
    assert len(card.splitlines()) <= session_context.MAX_LINES
    assert "Work list" in card and "[ ] 2a" in card and "[ ] 4 hard gates" in card


def test_the_work_list_survives_the_11500_character_cut(root):
    (root / "clone" / "private" / "layout.md").write_text("x" * 50_000)
    card = session_context.card(root, "compact")
    assert len(card) <= session_context.MAX_SOLO_CHARS
    assert "Work list" in card and "[ ] 4 hard gates" in card  # a solo card carries no playbook (rules_card does)


@pytest.mark.parametrize("goal,golden,flag", [
    ("Open the request for the record and approve it.", [], True),     # the decision is in the goal
    ("Open the request for the record and decide it.", [], False),
    ("Open the request and type approve as the note.", [{"fill": "Note", "text": "approve"}], False),   # typed
])
def test_c3_flags_a_goal_that_states_the_decision(goal, golden, flag):
    t = {"goal": goal, "golden": golden, "evals": [
        {"type": "jmespath", "query": "requests[0].status", "expected_value": "Approve"},
        {"type": "jmespath", "query": "requests[0].saved", "expected_value": True}]}
    assert (worklist.decision_in_goal(t) == [0]) is flag


def test_c3_keeps_the_task_item_open_until_the_goal_stops_dictating(root):
    """A goal that states its eval's answer is a dictated task, a rule break, so it keeps item 3 open (an advisory
    line alone is easy to ignore)."""
    (root / "clone" / "tasks").mkdir(parents=True)
    f = root / "clone" / "tasks" / "t1.json"
    f.write_text(json.dumps({"goal": "Deny the request.", "evals": [{"type": "jmespath", "query": "s", "expected_value": "deny"}]}))
    it3 = next(i for i in worklist.items(root) if i["n"] == "3")
    assert not it3["done"] and "t1 eval(s) 0" in it3["detail"] and len(worklist.items(root)) == 6
    f.write_text(json.dumps({"goal": "Decide the request.", "evals": [{"type": "jmespath", "query": "s", "expected_value": "deny"}]}))
    it3 = next(i for i in worklist.items(root) if i["n"] == "3")
    assert "goal states" not in it3["detail"]


@pytest.mark.parametrize("golden,evals,says", [
    ([{"click": "x"}] * 5, [], None),                                           # no length window
    ([{"click": "x"}] * 120, [], None),
    ([{"click": "x"}] * 3 + [{"fill": "Note", "text": "five words is not free"}], [], None),
    ([{"click": "x"}] * 3 + [{"fill": "Note", "text": "a reason long enough to grade"}], [], "no llm_judge rubric"),
    ([{"click": "x"}] * 3 + [{"fill": "Note", "text": "a reason long enough to grade"}],
     [{"type": "llm_judge", "rubric": "r", "points": 1}], None),
    ([{"click": "x"}] * 3 + [{"fill": "Id", "text": "AB-1234567890123456789012"}], [], None),  # one long word
])
def test_item_3_holds_the_free_text_rule(root, golden, evals, says):
    """Free text (V9: 6 or more words) needs an llm_judge rubric; the length of a task is check_tasks V15."""
    (root / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "tasks" / "t1.json").write_text(json.dumps({"goal": "Decide the request.", "golden": golden,
                                                                   "evals": evals}))
    got = worklist.task_breaks(root, 1)
    assert (says in got) if says else got == ""


def test_single_task_results_and_long_replays_show_on_the_validator_line(root):
    """validate-<id>.txt never reached the work list; a long task's replay time is shown, never capped."""
    (root / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "tasks" / "t1.json").write_text(json.dumps({"goal": "g", "golden": [{"click": "x"}] * 45}))
    ev = root / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / "validate-t1.txt").write_text("== t1: exit 0 in 900s\ntasks valid 1/1\nEXIT 0 HEAD abc1234 DIRTY 0\n")
    line = worklist.checker_info(root)
    assert "single-task runs: t1 VALID" in line and "t1 ~23 min" in line


@pytest.mark.parametrize("logs,want", [
    ([], []),
    (["RESULT: GREEN — 80 UI string(s) checked against 286 frame(s): 32 found, 0 ledgered, 48 WARN"], ["48 of 80"]),
    (["RESULT: GREEN — 80 UI string(s) checked against 286 frame(s): 32 found, 0 ledgered, 48 WARN",
      "RESULT: GREEN — 80 UI string(s) checked against 286 frame(s): 80 found, 0 ledgered, 0 WARN"], []),  # latest wins
])
def test_the_advisory_line_shows_the_latest_invented_text_count(tmp_path, logs, want):
    ev = tmp_path / "clone" / "evidence"
    ev.mkdir(parents=True)
    for k, text in enumerate(logs):
        (ev / f"check_ui_text-20261111T0{k}0000Z-1.log").write_text(text + "\n")
    got = worklist.advisory(tmp_path)
    assert all(any(w in a for a in got) for w in want) and bool(got) is bool(want)


@pytest.mark.parametrize("named", [range(1, 26), range(1, 25)])
def test_2a_never_closes_by_naming_types_not_built(root, named):
    """Not built is a record, never an exit: naming types Not built never closes 2a. DONE with UNVERIFIED, not the
    Not built list, is how a build ends with types open."""
    (root / "STATUS.md").write_text("State: ACTIVE\n" + "".join(f"Not built: T{k:02d} scroll state\n" for k in named))
    item = next(i for i in worklist.items(root) if i["n"] == "2a")
    assert item["done"] is False and "open:" in item["detail"]


@pytest.mark.parametrize("crawl,marked,says", [
    (None, False, "(no `// T01` marker)"),
    ({"T01": {"built": False, "share": 0.2}}, True, "found 20% of its recorded text; it needs half)"),
    ({"T01": {"built": False, "share": 0.0}}, False, "found 0% of its recorded text; it needs half); no `// T01`"),
])
def test_an_open_type_says_why_it_is_open_and_how_it_closes(root, monkeypatch, crawl, marked, says):
    monkeypatch.setattr(worklist.holds, "built", lambda r: None if crawl is None else {"types": crawl})
    monkeypatch.setattr(worklist.holds, "markers", lambda r: {"T01"} if marked else set())
    why = worklist._why(root, ["T01"])
    assert says in why and "Each closes when it is built from its frames" in why and "Not built:" not in why


@pytest.mark.parametrize("status,want", [
    ("Not built: T01 T02 only a scroll state\n", {"T01", "T02"}),
    ("## Not built\n- T01 a print view\n- T02\n## Open questions\n- T03 which order\n", {"T01"}),  # reason required
    ("Notes: T01 is not built yet\n", set()),                                   # the phrase starts the line
    ("Not built: T16 the letter for a second record\nNot built: T09 viewer layout differs\n", {"T09"}),
])
def test_not_built_reads_a_line_or_a_section_and_needs_a_reason(root, status, want):
    """Not built is read from a `Not built:` line or a `## Not built` section, and each entry needs a reason."""
    (root / "STATUS.md").write_text(status)
    assert worklist.not_built(root) == want


@pytest.mark.parametrize("open_,offers", [({"2a"}, True), ({"2a", "3"}, False), ({"4"}, False)])
def test_the_reminder_offers_done_only_once_the_tasks_and_gates_are_closed(root, monkeypatch, open_, offers):
    """The reminder offers DONE only once the task and gate items are closed; DONE with them open could ship no
    tasks."""
    its = [{"n": n, "title": n, "done": n not in open_, "detail": ""} for n in ("1", "2a", "3", "2b", "4")]
    monkeypatch.setattr(worklist, "items", lambda r: its)
    assert ("write State: DONE now" in worklist.reminder(root)) is offers


@pytest.mark.parametrize("opened,shown", [(False, True), (True, False)])
def test_the_advisory_says_when_no_compare_sheet_was_opened(root, opened, shown):
    """Compare sheets written but never opened are named in the advisory, so the build looks at its own screens."""
    cmp_ = root / "clone" / "private" / "compare"
    cmp_.mkdir(parents=True)
    for k in (1, 2):
        (cmp_ / f"sheet_{k:02d}.jpg").write_bytes(b"x")
    if opened:
        worklist.look_guard.log_read(root, str(cmp_ / "sheet_02.jpg"), str(root))
    assert any("compare sheet(s) written, 0 opened" in a for a in worklist.advisory(root)) is shown


def test_a_type_named_not_built_for_a_seeding_reason_stays_open_and_says_seed_it(root, monkeypatch):
    """A type named Not built because its record is not seeded stays open and says to seed that record."""
    monkeypatch.setattr(worklist.holds, "type_status", lambda r, ts: {t: "built" for t in ts})
    (root / "STATUS.md").write_text("State: ACTIVE\nNot built: T02 same template as T01, not seeded\n")
    assert worklist.seed_named(root) == {"T02"} and worklist.not_built(root) == {"T01"}
    why = worklist._why(root, ["T02"])
    assert "seed that record" in why and "`// T02`" in why


@pytest.mark.parametrize("status,unbuilt,seeds", [
    ("Not built: T02 same template as T01, not seeded\n", set(), {"T02"}),
    ("Not built: T02 the letter for a second record, same layout as T01\n", {"T01"}, set()),
    ("Not built: T02 not yet seeded\n", set(), {"T02"}),
    ("Not built: T02 print view only\n", set(), set()),
])
def test_seed_named_needs_a_seeding_reason_and_a_built_template(root, monkeypatch, status, unbuilt, seeds):
    monkeypatch.setattr(worklist.holds, "type_status", lambda r, ts: {t: "unbuilt" if t in unbuilt else "built" for t in ts})
    (root / "STATUS.md").write_text(status)
    assert worklist.seed_named(root) == seeds
    assert seeds.isdisjoint(worklist.not_built(root))


def test_task_check_info_names_a_check_that_did_not_test_this_build_and_a_red_one(tmp_path):
    """A full check that tested an earlier build is named, judged by the log's build sha, not file times; a --task
    run (fewer tasks than clone/tasks) is not the full check. Only shipped
    files changed since that build count, so a notes-only commit or a dirty STATUS.md never re-stales it."""
    import subprocess

    def git(*a):
        return subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", *a], cwd=tmp_path,
                              capture_output=True, text=True).stdout.strip()
    t = tmp_path / "clone" / "tasks"
    t.mkdir(parents=True)
    (t / "a.json").write_text("{}")
    (tmp_path / "server.py").write_text("x")
    (tmp_path / "STATUS.md").write_text("s")
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "x")
    head = git("rev-parse", "HEAD")
    assert "has not run on these tasks" in worklist.task_check_info(tmp_path)
    ev = tmp_path / "clone" / "evidence"
    ev.mkdir()
    log = ev / "check_tasks-20261111T000000Z-1.log"

    def info(build, result="GREEN"):
        log.write_text(f"{build}\ncheck_tasks: 1 task(s) against http://x\nRESULT: {result}\n")
        return worklist.task_check_info(tmp_path)
    assert info(f"build: {head}") == ""                                       # full 40-char sha
    assert info(f"build: {head[:12]}+dirty (uncommitted changes)") == ""      # a dirty note at server start
    assert info(f"WARN build: the server serves {head[:12]} but HEAD is 1234567") == ""
    (tmp_path / "STATUS.md").write_text("t")                                  # a dirty note now
    assert info(f"build: {head[:12]}") == ""
    git("commit", "-qam", "notes")                                            # a notes-only commit moves HEAD
    assert info(f"build: {head[:12]}") == ""
    (tmp_path / "server.py").write_text("y")                                  # an uncommitted shipped change:
    assert "uncommitted changes (server.py): commit them" in info(f"build: {head[:12]}+dirty")  # a re-run cannot clear
    git("commit", "-qam", "app")                                              # the same change committed
    assert "tested an older build (server.py changed since): restart" in info(f"build: {head[:12]}")
    assert "not a commit here" in info(f"build: {'0' * 12}")
    head = git("rev-parse", "HEAD")
    assert info(f"build: {head[:12]}") == ""
    git("mv", "server.py", "clone/evidence/server.md")                        # a rename hides no shipped change
    git("commit", "-qm", "mv")
    assert "server.py" in info(f"build: {head[:12]}")
    git("mv", "clone/evidence/server.md", "server.py")
    git("commit", "-qm", "back")
    head = git("rev-parse", "HEAD")
    (ev / "check_tasks-zzz.log").write_text(f"build: {'0' * 12}\ncheck_tasks: 1 task(s) against http://x\n")
    assert info(f"build: {head[:12]}") == ""                                  # a stray log name never wins
    red3 = info(f"build: {head[:12]}", "RED \u2014 3 problem(s); x")
    assert "is RED (3 problem(s))" in red3
    assert f"fanout.py {tmp_path} --repair` and spawn the units it prints (at FINISH NOW fix them yourself)" in red3
    assert "is RED (2 problem(s))" in info("WARN build: the server reports no build sha (dev), so ...",
                                           "RED \u2014 2 problem(s)")      # no sha: the RED still shows
    (t / "b.json").write_text("{}")  # 2 tasks now: the 1-task log is a subset run
    assert "has not run on these tasks" in worklist.task_check_info(tmp_path)


def test_task_check_info_in_a_project_nested_in_a_repo_and_outside_git(tmp_path):
    """paths are relative to the project, not the repo top; no git means no staleness, RED only."""
    import subprocess

    def git(*a):
        return subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", *a], cwd=tmp_path,
                              capture_output=True, text=True).stdout.strip()
    root = tmp_path / "proj"
    (root / "clone" / "tasks").mkdir(parents=True)
    (root / "clone" / "tasks" / "a.json").write_text("{}")
    ev = root / "clone" / "evidence"
    ev.mkdir()
    log = ev / "check_tasks-20261111T000000Z-1.log"
    log.write_text(f"build: {'a' * 12}\ncheck_tasks: 1 task(s) against http://x\nRESULT: RED \u2014 1 problem(s)\n")
    if subprocess.run(["git", "rev-parse"], cwd=tmp_path, capture_output=True).returncode != 0:
        assert "is RED (1 problem(s))" in worklist.task_check_info(root)    # outside git: RED only
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "x")
    log.write_text(f"build: {git('rev-parse', 'HEAD')[:12]}\ncheck_tasks: 1 task(s) against http://x\n"
                   "RESULT: GREEN \u2014 1 task(s)\n")                       # no RESULT line = not finished
    git("add", ".")
    git("commit", "-qm", "evidence")                                          # proj/clone/evidence, relative
    assert worklist.task_check_info(root) == ""


@pytest.mark.parametrize("line,unbuilt,seeds", [
    ("Not built: T02 T03 second-record letters, not seeded\n", set(), {"T02", "T03"}),       # grouped line
    ("Not built: T02 same template as T01, not seeded\n", {"T01"}, set()),                     # template unbuilt
    ("Not built: T02 same template as T01, not seeded\n", set(), {"T02"}),
    ("Not built: T02 second record of T01\n", {"T01"}, set()),
])
def test_seed_lines_keep_every_id_but_the_template(root, monkeypatch, line, unbuilt, seeds):
    monkeypatch.setattr(worklist.holds, "type_status", lambda r, ts: {t: "unbuilt" if t in unbuilt else "built" for t in ts})
    (root / "STATUS.md").write_text(line)
    assert worklist.seed_named(root) == seeds


def test_a_workflow_type_kept_open_to_seed_is_listed_under_2b_so_2a_closes(root, monkeypatch):
    """The finish guide is gated on 2a."""
    its = worklist.items(root)
    wf = [t for t in ("T01", "T02", "T03") if any(t in i["detail"] for i in its if i["n"] == "2a")]
    assert wf, "fixture has workflow types in 2a"
    monkeypatch.setattr(worklist.holds, "type_status",
                        lambda r, ts: {t: ("unbuilt" if t == wf[0] else "built") for t in ts})
    (root / "STATUS.md").write_text(f"Not built: {wf[0]} a second record, not seeded\n")
    its = {i["n"]: i for i in worklist.items(root)}
    assert its["2a"]["done"] and "1 to seed (under 2b)" in its["2a"]["detail"]
    assert not its["2b"]["done"] and "seed that record" in its["2b"]["detail"]


def _its(item3, item4):
    return [{"n": "2a", "title": "t", "done": False, "detail": "d"}, {"n": "3", "title": "t", "detail": "d", **item3},
            {"n": "4", "title": "t", "detail": "d", **item4}]


@pytest.mark.parametrize("item3,item4,mins,offers", [
    ({"done": False, "tasks": True}, {"done": True}, [30, 61, 110], [False] * 3),        # no half-time offer
    ({"done": True, "tasks": True}, {"done": True}, [30, 59, 61], [True, True, True]),   # items 3 and 4 done: offered
    ({"done": False, "tasks": False}, {"done": True}, [70, 80, 90], [False] * 3),        # no task / a task break
    ({"done": False, "tasks": True}, {"done": False}, [70, 80, 90], [False] * 3),        # gates open
    ({"done": False, "tasks": True}, {"done": True}, [None] * 3, [False] * 3),           # no clock: no third-reminder offer
])
def test_the_done_offer_comes_only_when_items_3_and_4_are_done_never_from_the_clock(root, monkeypatch, item3, item4,
                                                                                    mins, offers):
    """DONE is offered only when items 3 and 4 are done, never from half the stated time or the third reminder: an
    offer from the clock with item 3 open would be a time-based exit. DONE is still never refused."""
    monkeypatch.setattr(worklist, "items", lambda r: _its(item3, item4))
    heads = iter(f"{i:040x}" for i in range(1, 10))
    monkeypatch.setattr(worklist, "_git", lambda r, *a: (0, next(heads)) if a[:1] == ("rev-parse",) else (0, "app/x.js"))
    clock = iter(mins)
    monkeypatch.setattr(worklist.holds, "elapsed", lambda r, t="": next(clock))
    monkeypatch.setattr(worklist.holds, "solo_budget", lambda r: 120.0 if mins[0] is not None else None)
    got = []
    for _ in offers:
        txt = worklist.reminder(root)
        assert txt, "a commit that changed app/ brings the reminder back"
        got.append("If you consider the build done" in txt)
        assert got[-1] or "Go on with the first open item" in txt
    assert got == offers


def test_the_done_path_opening_without_a_commit_shows_the_reminder_once(root, monkeypatch):
    """The gates turn GREEN after the commit that brought the last reminder; no new commit follows."""
    state = {"g": False}
    monkeypatch.setattr(worklist, "items", lambda r: _its({"done": True, "tasks": True}, {"done": state["g"]}))
    monkeypatch.setattr(worklist, "_git", lambda r, *a: (0, "a" * 40) if a[:1] == ("rev-parse",) else (0, ""))
    monkeypatch.setattr(worklist.holds, "elapsed", lambda r, t="": 90.0)
    monkeypatch.setattr(worklist.holds, "solo_budget", lambda r: 120.0)
    assert "Go on with the first open item" in worklist.reminder(root)
    assert worklist.reminder(root) == ""           # same HEAD, nothing new
    state["g"] = True                              # gates GREEN, no commit
    assert "If you consider the build done" in worklist.reminder(root)
    assert worklist.reminder(root) == ""           # shown once


def test_a_task_rule_break_keeps_the_dictated_only_flag_off(root, monkeypatch):
    """A task under 8 actions or free text without a rubric is cheap to fix; only dictated() is relaxed."""
    monkeypatch.setattr(worklist, "workflows", lambda r: ["w1"])
    (root / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    for x in "ab":   # a task covers a workflow only by naming it in `workflow`
        (root / "clone" / "tasks" / f"{x}.json").write_text(json.dumps({"id": x, "workflow": "w1"}))
    monkeypatch.setattr(worklist, "task_files", lambda r: [r / "clone" / "tasks" / f"{x}.json" for x in "ab"])
    monkeypatch.setattr(worklist, "dictated", lambda r: "")
    monkeypatch.setattr(worklist, "task_breaks", lambda r, n: "")
    monkeypatch.setattr(worklist, "task_lint_info", lambda r: None)   # task_lint GREEN on the current tasks
    monkeypatch.setattr(worklist, "unit_ran", lambda r, k: True)      # 0.52.1: the workflow's task unit returned
    i3 = {i["n"]: i for i in worklist.items(root)}["3"]
    assert i3["done"] and i3["tasks"]                      # every workflow covered, task_lint GREEN, no rule open
    monkeypatch.setattr(worklist, "dictated", lambda r: "goal states the expected value")
    i3 = {i["n"]: i for i in worklist.items(root)}["3"]
    assert not i3["done"] and i3["tasks"]                  # dictated() alone: the flag stays on
    monkeypatch.setattr(worklist, "task_breaks", lambda r, n: "a task under 8 golden actions")
    i3 = {i["n"]: i for i in worklist.items(root)}["3"]
    assert not i3["done"] and not i3["tasks"]


@pytest.mark.parametrize("minute", [20.0, 90.0, None])
def test_the_done_path_opening_without_a_commit_is_the_same_at_any_minute(root, monkeypatch, minute):
    """A gates-only flip is not held back before half the stated time; with no clock rule, items 3 and 4
    done show the reminder once at any minute (DONE is offered only when they are done, so this is no early exit)."""
    state = {"g": False}
    monkeypatch.setattr(worklist, "items", lambda r: _its({"done": True, "tasks": True}, {"done": state["g"]}))
    monkeypatch.setattr(worklist, "_git", lambda r, *a: (0, "b" * 40) if a[:1] == ("rev-parse",) else (0, ""))
    monkeypatch.setattr(worklist.holds, "elapsed", lambda r, t="": minute)
    monkeypatch.setattr(worklist.holds, "solo_budget", lambda r: 120.0)
    assert "Go on with the first open item" in worklist.reminder(root)
    state["g"] = True                              # gates GREEN, no commit
    assert "If you consider the build done" in worklist.reminder(root)
    assert worklist.reminder(root) == ""           # shown once



def test_item_3_names_a_task_that_stops_before_its_workflows_end(root):
    """A created task that stops partway through its recorded workflow keeps item 3 open (check_tasks V15)."""
    d = root / "clone" / "private" / "steps"
    d.mkdir(parents=True, exist_ok=True)
    (d / "S2_workflow_1.md").write_text("# S2_workflow_1 (workflow recording): steps\n"
                                        "1. t=0s · S2 · Open · opened\n2. t=1s · S2 · Submit · opened\n")
    (root / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    f = root / "clone" / "tasks" / "wf-s2-workflow-1-a.json"
    f.write_text(json.dumps({"id": "wf-s2-workflow-1-a", "goal": "g", "golden": [{"click": "Open"}], "evals": []}))
    assert "stops before its recorded workflow's end: wf-s2-workflow-1-a" in worklist.task_breaks(root, 1)
    f.write_text(json.dumps({"id": "wf-s2-workflow-1-a", "goal": "g", "origin": "port",
                             "golden": [{"click": "Open"}], "evals": []}))
    assert worklist.task_breaks(root, 1) == ""                                    # a port keeps its upstream length
    f.write_text(json.dumps({"id": "wf-s2-workflow-1-a", "goal": "g",
                             "golden": [{"click": "Open"}, {"click": "Submit"}], "evals": []}))
    assert worklist.task_breaks(root, 1) == ""


@pytest.mark.parametrize("covered, phase", [(False, "tasks"), (True, "finish")])
def test_phase_is_tasks_only_while_a_workflow_has_no_task(covered, phase):
    """Once every recorded workflow has a task, an open item 3 (task_lint) no longer holds the tasks phase: a resume
    gets the finish guide, whose first step is the open screen types."""
    its = [{"n": "1", "done": True}, {"n": "2a", "done": True},
           {"n": "3", "done": False, "covered": covered}, {"n": "2b", "done": False}]
    assert worklist.phase(its) == phase
