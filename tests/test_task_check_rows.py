"""check_tasks rows: the workflow field (A14) and flow_tasks without a count fallback, twins (A13), the V19 remedy,
padding (A15), the V5 remedy, and the RED class table (VALIDITY / BAR)."""
import os
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(BC / "skills" / "validate-benchmark" / "scripts"))
sys.path.insert(0, str(BC / "hooks"))
import check_tasks as ct  # noqa: E402
import worklist  # noqa: E402

# BENCH_CLONE_ARCHIVE: a directory of archived builds (build-a, build-b, build-c, each with its ws/); the tests
# that read one skip when the variable is unset or the build is missing.
ARCHIVE = Path(os.environ.get("BENCH_CLONE_ARCHIVE") or "/nonexistent")
FLOWS = ["wf-intake", "wf-submit"]


def _task(tid="t1", workflow="wf-intake", evals=None, golden=None):
    t = {"id": tid, "goal": "g", "start": "/", "max_steps": 400, "step_by_step": ["s"],
         "golden": golden or [{"click": f"b{i}"} for i in range(20)],
         "evals": evals if evals is not None else [{"type": "jmespath", "query": "a", "expected_value": 1,
                                                    "description": "d"}]}
    if workflow is not None:
        t["workflow"] = workflow
    return t


def _project(tmp_path, tasks, flows=FLOWS):
    (tmp_path / "clone" / "tasks").mkdir(parents=True)
    (tmp_path / "clone" / "private").mkdir(parents=True)
    (tmp_path / "clone" / "private" / "goals.json").write_text(json.dumps({f: "stub" for f in flows}))
    for t in tasks:
        (tmp_path / "clone" / "tasks" / f"{t['id']}.json").write_text(json.dumps(t))
    return tmp_path


# ---------------------------------------------------------------- the workflow field (A14) and flow_tasks

@pytest.mark.parametrize("wf,red", [(None, "no \"workflow\" field"), ("", "no \"workflow\" field"),
                                    ("wf-other", "not a recorded workflow"), ("wf-intake", None), ("intake", None),
                                    ("WF-Submit", None)])
def test_workflow_field_is_required_and_must_name_a_recorded_workflow(wf, red):
    got = ct.check_workflow(_task(workflow=wf), FLOWS)
    if red is None:
        assert got == []
    else:
        assert len(got) == 1 and red in got[0] and "wf-intake, wf-submit" in got[0]
        assert ct.red_class("A14", got[0]) == ct.BAR


def test_static_findings_red_a_task_without_workflow(tmp_path):
    root = _project(tmp_path, [_task("a", None), _task("b", "wf-submit")])
    rows = ct.load_task_files(root, None)
    found, _ = ct.static_findings(root, rows)
    v21 = [(f["task"], f["verdict"]) for f in found if f["check"] == "A14"]
    assert v21 == [("a", "RED")]


def test_no_recorded_workflow_leaves_the_field_unchecked(tmp_path):
    root = _project(tmp_path, [_task("a", None)], flows=[])
    found, _ = ct.static_findings(root, ct.load_task_files(root, None))
    assert not [f for f in found if f["check"] == "A14"]


@pytest.mark.parametrize("named,cover", [
    ([None, None], [None, None]),                       # no field covers nothing (the count fallback is gone)
    ([None, "wf-submit"], [None, 1]),
    (["intake", "wf-intake"], [0, None]),               # two tasks of one workflow never cover the other
    (["wf-intak", "wf-submit"], [None, 1]),             # a misspelt name covers nothing
    (["wf-submit", "wf-intake"], [1, 0]),
])
def test_flow_tasks_matches_by_name_only(named, cover):
    assert worklist.flow_tasks(FLOWS, named) == cover


def test_unknown_workflows_names_a_task_without_the_field(tmp_path):
    root = _project(tmp_path, [_task("a", None), _task("b", "wf-nope"), _task("c", "wf-intake")])
    odd = worklist.unknown_workflows(FLOWS, worklist.task_files(root))
    assert odd == ["task a names no workflow", "task b names workflow wf-nope"]


def _copy_build(tmp_path, build):
    ws = ARCHIVE / build / "ws"
    if not (ws / "clone" / "tasks").is_dir():
        pytest.skip(f"BENCH_CLONE_ARCHIVE not set or the archived build is missing ({build})")
    dst = tmp_path / "ws"
    shutil.copytree(ws / "clone" / "tasks", dst / "clone" / "tasks")
    shutil.copytree(ws / "clone" / "private", dst / "clone" / "private",
                    ignore=shutil.ignore_patterns("compare", "fanout", "review", "*.png", "*.jpg"))
    return dst


def test_archived_build_tasks_are_red_on_the_workflow_field(tmp_path):
    """A recorded build's 2 tasks carry no workflow field: both RED, and the work list covers no workflow."""
    root = _copy_build(tmp_path, "build-b")
    flows = worklist.workflows(root)
    assert len(flows) == 2
    found, _ = ct.static_findings(root, ct.load_task_files(root, None))
    v21 = [f for f in found if f["check"] == "A14"]
    assert len(v21) == 2 and all(f["verdict"] == "RED" and ", ".join(flows) in f["msg"] for f in v21)
    files = worklist.task_files(root)
    assert worklist.flow_tasks(flows, [worklist.task_workflow(f) for f in files]) == [None, None]


# ---------------------------------------------------------------- twins (A13)

def _pa(tid, member, determination="not required", code="72148", payer="Aetna", urgency="standard", wf="wf-intake"):
    ev = [
        {"type": "jmespath", "query": f"notes[?member_id=='{member}'] | [0].determination",
         "expected_value": determination, "description": "d"},
        {"type": "jmespath", "query": f"requests[?member_id=='{member}'] | [0].cpt", "expected_value": code,
         "description": "c"},
        {"type": "jmespath", "query": f"requests[?member_id=='{member}'] | [0].payer", "expected_value": payer,
         "description": "p"},
        {"type": "jmespath", "query": f"requests[?member_id=='{member}'] | [0].urgency", "expected_value": urgency,
         "description": "u"},
        {"type": "jmespath", "query": f"requests[?member_id=='{member}'] | [0].patient_name",
         "expected_value": f"Name {member}", "description": "n"},
        {"type": "llm_judge", "rubric": f"The note for Name {member} says prior authorization is {determination}."},
    ]
    return _task(tid, wf, ev)


def _state(member, code="72148", payer="Aetna"):
    """The task's reset state: the record holds the member, its code and its payer (copied, never decided)."""
    return {"requests": [{"member_id": member, "patient_name": f"Name {member}", "cpt": code, "payer": payer}]}


@pytest.mark.parametrize("b,state_b,twin", [
    (_pa("b", "M2"), _state("M2"), True),                                    # another member alone: twins
    (_pa("b", "M2", determination="required"), _state("M2"), False),        # the determination is decided
    (_pa("b", "M2", urgency="urgent"), _state("M2"), False),                # so is the urgency
    (_pa("b", "M2", code="70553"), _state("M2", code="70553"), True),       # a code copied from the record is not
    (_pa("b", "M2", payer="Cigna"), _state("M2", payer="Cigna"), True),     # nor a payer copied from the record
    (_pa("b", "M2", wf="wf-submit"), _state("M2"), False),                  # another workflow is no twin
])
def test_twins_are_equal_decided_values_in_one_workflow(b, state_b, twin):
    # a workflow keeps up to 3 flow tasks with the recorded result (standard item 1): b makes a 4th twin or none
    tasks = [_pa("a", "M1"), b, _pa("c", "M3"), _pa("d", "M4")]
    got = ct.check_twins(tasks, {"a": _state("M1"), "b": state_b, "c": _state("M3"), "d": _state("M4")})
    assert (set(got) == {"d"}) is twin and (got == {}) is (not twin)
    if twin:
        assert "same decided values" in got["d"][0] and ct.red_class("A13", got["d"][0]) == ct.BAR
        assert "at most 3 flow tasks" in got["d"][0]


def test_flow_labelled_tasks_are_kept_first_among_twins():
    tasks = [_pa(t, m) for t, m in (("a", "M1"), ("b", "M2"), ("c", "M3"), ("wf-d", "M4"))]
    tasks[0]["metadata"] = {"track": "novel"}
    for t in tasks[1:3]:
        t["metadata"] = {"track": "flow"}
    got = ct.check_twins(tasks)
    assert set(got) == {"a"}   # flow-labelled first, then the anchor-style id; the unlabelled-as-flow one is the extra


def test_decided_values_drop_values_copied_from_the_reset_state():
    t = _pa("a", "M1")
    assert ct.decided_values(t, _state("M1")) == frozenset({"not required", "standard"})
    # a contains() decision lives in the query literal; true alone would make opposite decisions twins
    c = _task(evals=[{"type": "jmespath", "query": "contains(notes[0].text, 'PA not required')",
                      "expected_value": True, "description": "d"}])
    assert ct.decided_values(c, {}) == frozenset({"pa not required", "true"})


def test_without_a_state_member_keys_mark_the_copied_values():
    assert ct.decided_values(_pa("a", "M1")) == frozenset({"not required", "72148", "aetna", "standard"})


def test_twins_red_in_a_task_run_against_the_whole_set(tmp_path):
    root = _project(tmp_path, [_pa(t, f"M{i}") for i, t in enumerate("abcd")])
    found, _ = ct.static_findings(root, ct.load_task_files(root, ["d"]))
    assert [(f["task"], f["verdict"]) for f in found if f["check"] == "A13"] == [("d", "RED")]
    found, _ = ct.static_findings(root, ct.load_task_files(root, ["a"]))
    assert [f for f in found if f["check"] == "A13" and f["verdict"] == "RED"] == []   # a kept flow task is never REDed for a later copy


def test_member_values_from_state_keys():
    state = {"patients": [{"id": "P9", "full_name": "Some Body", "plan": "Gold"}]}
    t = _task(evals=[{"type": "jmespath", "query": "x.y", "expected_value": "Some Body", "description": "d"},
                     {"type": "jmespath", "query": "x.z", "expected_value": "Gold", "description": "d"}])
    mem = ct.member_values(t, state)
    assert "some body" in mem and "gold" not in mem


# ---------------------------------------------------------------- the V19 and V5 remedies

def test_v19_remedy_is_recorded_work_and_bar():
    msg = ct.check_length(_task(golden=[{"click": "x"}] * 9))[0]
    # recorded work only: the remedy never asks for reads no recording shows
    assert "carry the case on with the next recorded workflow" in msg and "never add re-reads" in msg.lower()
    assert ct.red_class("V19", msg) is None   # length is a WARN row, never a class that holds the build


def test_v5_red_says_grade_it(monkeypatch):
    import walk_golden
    monkeypatch.setattr(walk_golden, "check_counterexamples", lambda root, tasks, log: [
        {"check": "V5", "verdict": "RED", "task": "t1", "msg": "golden step 3 left out: every eval still holds"},
        {"check": "V5", "verdict": "WARN", "task": "t1", "msg": "w"}])
    rows, ran = ct.dynamic_findings(Path("/x"), [_task()], print, {})
    v5 = [r for r in rows if r["check"] == "V5"]
    assert ran and "Grade it" in v5[0]["msg"] and "Grade it" not in v5[1]["msg"]
    assert "stop writing" not in v5[0]["msg"].lower()


# ---------------------------------------------------------------- padding (A15)

def _info(urls, texts):
    return [{"url": u, "text": t} for u, t in zip(urls, texts)]


def test_padding_rules_a_to_d():
    golden = [{"click": "Open"},                 # 0 (d): next target "Note" absent from the text before it
              {"fill": "Note", "text": "kept value"},   # 1 (c): its value is in the save's delta
              {"click": "Spin"},                 # 2 padding
              {"click": "Spin"},                 # 3 padding
              {"click": "Go"},                   # 4 (b): URL changes
              {"scroll": 300},                   # 5 not counted
              {"click": "Spin"},                 # 6 padding
              {"click": "Save"}]                 # 7 (a): persistent delta
    page = "Open Spin Go Save"
    info = _info(["/a"] * 5 + ["/b"] * 4, [page, page + " Note", page + " Note", page + " Note", page + " Note",
                                           page, page, page, page])
    deltas = [[], [], [], [], [], [], [], ["notes[0].text"]]
    final = {"notes": [{"text": "kept value"}]}
    assert ct.padding_steps({"golden": golden}, info, deltas, final) == [2, 3, 6]
    (v, msg), = ct.padding_findings({"golden": golden}, [2, 3, 6], {i: ct.HELD for i in (2, 3, 6)})
    assert v == "RED" and "3 golden step(s) change nothing" in msg and ct.red_class("A15", msg) == ct.BAR


@pytest.mark.parametrize("pads,want", [([], []), ([1], ["WARN"]), ([1, 2], ["WARN"]), ([1, 2, 3], ["RED"]),
                                       (None, ["WARN"])])
def test_padding_counts(pads, want):
    """Counts over candidates whose drop replay held every eval (test_padding_and_field_hints covers the others)."""
    golden = [{"click": f"b{i}"} for i in range(5)]
    assert [v for v, _ in ct.padding_findings({"golden": golden}, pads, {i: ct.HELD for i in pads or []})] == want


def test_no_observation_is_never_padding():
    golden = [{"click": "a"}, {"click": "b"}]
    assert ct.padding_steps({"golden": golden}, [], [[], []]) == []


def test_padding_hook_reports_v22_and_runs_padding_drops_first(monkeypatch):
    """The hook wraps walk_golden._variants_for for the run: a padded task is RED, its drops go to prio 0, and the
    original function is back afterwards."""
    import walk_golden
    golden = [{"click": f"Spin{i}"} for i in range(4)] + [{"click": "Save"}]
    task = _task(golden=golden)
    page = " ".join(s["click"] for s in golden)
    info = _info(["/a"] * 6, [page] * 6)
    deltas = [[], [], [], [], ["x"]]
    seen = {}

    def stub(task, final, floor, info, deltas):
        return [{"check": "V5", "kind": "drop", "drop": i, "prio": 1, "steps": []} for i in range(len(golden))]

    def fake(root, tasks, log):
        seen["var"] = walk_golden._variants_for(tasks[0], {"x": 1}, {}, info, deltas)
        # A15 is RED only on drops that ran with every eval holding (here: V5 RED rows naming them)
        return [{"check": "V5", "verdict": "RED", "task": tasks[0]["id"], "msg": f"golden step {i} x left out: y"}
                for i in range(1, 5)]
    monkeypatch.setattr(walk_golden, "_variants_for", stub)
    monkeypatch.setattr(walk_golden, "check_counterexamples", fake)
    rows, ran = ct.dynamic_findings(Path("/x"), [task], print, {})
    v22 = [r for r in rows if r["check"] == "A15"]
    assert ran and [r["verdict"] for r in v22] == ["RED"] and "4 golden step(s)" in v22[0]["msg"]
    assert [v["prio"] for v in seen["var"]] == [0, 0, 0, 0, 1]
    assert walk_golden._variants_for is stub


def test_graded_long_task_has_no_padding():
    """A 20-step form task (open, 18 fills, save): every fill's value is kept by the save, so no padding."""
    golden = [{"click": "New"}] + [{"fill": f"F{i}", "text": f"v{i}"} for i in range(18)] + [{"click": "Save"}]
    page = "New Save " + " ".join(f"F{i}" for i in range(18))
    info = _info(["/a"] * 21, ["New Save"] + [page] * 20)
    deltas = [[] for _ in range(19)] + [[f"rec.f{i}" for i in range(18)]]
    final = {"rec": {f"f{i}": f"v{i}" for i in range(18)}}
    assert ct.padding_steps({"golden": golden}, info, deltas, final) == []


# ---------------------------------------------------------------- RED classes

@pytest.mark.parametrize("check,msg,cls", [
    ("V2", "the golden replay does not pass (x): fix it", ct.VALIDITY),
    ("V2", "the golden replay could not run to its end (x)", ct.BAR),
    ("V2", "the walker could not read the page while looking", ct.BAR),
    ("V3", "m", ct.VALIDITY), ("V4", "step 2 fill x", ct.BAR), ("V4c", "m", ct.BAR), ("V3", "eval 1 (x) already holds on the reset state", ct.BAR), ("V3", "navigate-only replay (2) makes every eval hold", ct.BAR),
    ("V5", "m", ct.BAR), ("V1", "max_steps 10 is under 2x the 9 golden actions", ct.BAR), ("V1", "max_steps 8 is below the 9 golden actions themselves", ct.VALIDITY),
    ("V1", "golden step 2 (click) carries role, outside the action vocabulary", ct.BAR),
    ("V8", "m", ct.BAR), ("V11", "m", ct.VALIDITY), ("V10", "m", ct.VALIDITY),
    ("V7", "m", ct.BAR), ("V19", "m", None),   # V19 is only ever a WARN row
    ("A13", "m", ct.BAR), ("A14", "m", ct.BAR), ("A15", "m", ct.BAR),
    ("rules", "m", ct.BAR), ("V16", "m", None), ("replay", "m", None),
])
def test_red_class_table(check, msg, cls):
    assert ct.red_class(check, msg) == cls


def test_red_lines_end_with_their_class_and_keep_the_park_shape():
    line = ct._line({"check": "V2", "verdict": "RED", "task": "t1",
                     "msg": "the golden replay does not pass (x): fix the app"})
    assert line.endswith("[" + ct.CLASS_NOTE[ct.VALIDITY] + "]")
    import build_hold
    assert build_hold.PARK_RE.search("RED " + line)
    assert "[" not in ct._line({"check": "V2", "verdict": "WARN", "task": "t1", "msg": "m"})
    # V19 left RED_CLASS; any BAR check keeps its class note
    assert ct._line({"check": "A15", "verdict": "RED", "task": "t1", "msg": "m"}).endswith(
        "[" + ct.CLASS_NOTE[ct.BAR] + "]")


@pytest.mark.parametrize("max_steps,want", [(5, "VALIDITY"), (15, "BAR"), (25, None)])
def test_max_steps_parks_only_below_the_golden_actions(max_steps, want):
    """Below the golden actions a task cannot be done in its budget, so it parks (VALIDITY); between 1x and
    the 2x room rule it holds the build (BAR) without parking the task."""
    t = {"id": "t", "goal": "g", "start": "/", "max_steps": max_steps, "golden": [{"click": "a"}] * 10,
         "evals": [{"type": "jmespath", "query": "a", "expected_value": "b"}]}
    got = [ct.red_class("V1", m) for m in ct.schema_findings(t, "t")[0] if "max_steps" in m]
    assert got == ([] if want is None else [getattr(ct, want)])


# ---------------------------------------------------------------- 0.53.2 advice rows (no scored column)

@pytest.mark.parametrize("row,advice", [
    ({"check": "A15", "verdict": "RED", "task": "t", "msg": "padding"}, True),
    ({"check": "A14", "verdict": "RED", "task": "t", "msg": "no workflow field"}, True),
    ({"check": "V18", "verdict": "RED", "task": "t", "msg": "replies"}, True),
    ({"check": "V16", "verdict": "RED", "task": "t", "msg": "2 variant(s) not run within the 300 s budget"}, True),
    ({"check": "V16", "verdict": "RED", "task": "*", "msg": "no replay server could start, so no replay ran"}, False),
    ({"check": "V5", "verdict": "RED", "task": "t", "msg": "golden step 3 left out: every eval still holds"}, False),
    ({"check": "A13", "verdict": "RED", "task": "t", "msg": "twin"}, False),
    ({"check": "A15", "verdict": "WARN", "task": "t", "msg": "padding"}, False),
    ({"check": "A15", "verdict": "RED", "task": "*", "msg": "per-task check returned no task (row 'x')"}, False),
])
def test_advice_rows_turn_warn_and_validity_rows_stay_red(row, advice):
    assert ct.advice_row(row) is advice
    got = ct.advice_only([row])[0]
    if advice:
        assert got["verdict"] == "WARN" and got["msg"].endswith("(advice: the task stays checkable)")
    else:
        assert got == row


def test_walk_golden_holds_only_on_non_advice_reds():
    import inspect
    import walk_golden
    src = inspect.getsource(walk_golden)
    assert "advice_row" in src and "not advice_row(r)" in src


@pytest.mark.parametrize("paths,view", [
    (["claims[3].viewed[1]"], True), (["signals.viewed./a", "lastViewedAt"], True), (["recentlyOpened[0]"], True),
    (["page_views"], True), (["claims[0].review_status"], False), (["visits[2].status"], False),
    (["visit_type"], False), (["view_mode"], False), (["seen_by"], False), (["a.viewed", "a.status"], False), ([], False),
])
def test_v5_names_the_app_fix_only_when_every_changed_path_is_a_page_read(paths, view):
    import walk_golden
    assert walk_golden.view_only(paths) is view


def test_a_view_only_v5_row_gets_no_never_change_the_app_remedy(monkeypatch):
    import walk_golden
    base = "golden step 3 click X left out: the end state differs from the golden one and every eval still holds"
    monkeypatch.setattr(walk_golden, "check_counterexamples", lambda root, tasks, log: [
        {"check": "V5", "verdict": "RED", "task": "t1", "msg": base + walk_golden.VIEW_ONLY_FIX},
        {"check": "V5", "verdict": "RED", "task": "t1", "msg": base}])
    rows, ran = ct.dynamic_findings(Path("/x"), [_task()], print, {})
    v5 = [r["msg"] for r in rows if r["check"] == "V5"]
    assert ran and len(v5) == 2
    assert "never change the app" not in v5[0] and "stop recording page reads in the app" in v5[0]
    assert "never change the app" in v5[1]
