"""A15 padding reads the V5 drop result, the A8 field-miss hint names the field the page has, one wording on taking a
golden step out, A13 drops only the task's own record, worklist item 3 with no recorded workflow, and the same_run key
covers the newer modules."""
import json
import sys
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(BC / "skills" / "validate-benchmark" / "scripts"))
sys.path.insert(0, str(BC / "hooks"))
import check_tasks as ct  # noqa: E402
import walk_golden  # noqa: E402
import worklist  # noqa: E402


def _task(tid="t1", golden=None, evals=None, workflow="wf-a"):
    t = {"id": tid, "goal": "g", "start": "/", "max_steps": 400, "step_by_step": ["s"],
         "golden": golden or [{"click": f"b{i}"} for i in range(5)],
         "evals": evals if evals is not None else [{"type": "jmespath", "query": "a", "expected_value": 1}]}
    if workflow:
        t["workflow"] = workflow
    return t


# ---------------------------------------------------------------- A15 reads the drop result

# three selects the app stores as codes and a date it reformats, then Save; each value graded
FORM = [{"select": "Priority", "option": "Urgent"}, {"select": "Place", "option": "Outpatient"},
        {"select": "Kind", "option": "Initial"}, {"fill": "Date", "text": "11/20/2026"}, {"click": "Save"}]


def _form_pads():
    task = _task(golden=FORM, evals=[{"type": "jmespath", "query": f"r[0].{k}", "expected_value": v}
                                     for k, v in (("p", "URG"), ("pos", "22"), ("k", "INIT"), ("d", "2026-11-20"))])
    info = [{"url": "/req", "text": "Priority Place Kind Date Save"} for _ in range(6)]
    deltas = [[], [], [], [], ["r[0].d", "r[0].k", "r[0].p", "r[0].pos"]]
    final = {"r": [{"p": "URG", "pos": "22", "k": "INIT", "d": "2026-11-20"}]}
    return task, ct.padding_steps(task, info, deltas, final)


@pytest.mark.parametrize("outcome,want", [
    (ct.KILLED, []),                 # every drop failed an eval: graded, so not padding
    (None, ["WARN"]),                # no drop ran: not proven
    (ct.HELD, ["RED"]),              # every drop ran and every eval held: padding
])
def test_stored_code_steps_are_padding_only_when_their_drop_holds(outcome, want):
    task, pads = _form_pads()
    assert pads == [0, 1, 2, 3]                    # rule (c) cannot see a stored code: all four are candidates
    drops = {i: outcome for i in pads} if outcome else {}
    got = ct.padding_findings(task, pads, drops)
    assert [v for v, _ in got] == want
    for _, m in got:
        assert ct.STEP_REMEDY in m and "take it out" not in m


def test_mixed_drop_results_split_red_and_warn():
    golden = [{"click": f"b{i}"} for i in range(6)]
    drops = {0: ct.HELD, 1: ct.HELD, 2: ct.HELD, 3: ct.KILLED}           # 4 and 5 not run
    got = ct.padding_findings({"golden": golden}, [0, 1, 2, 3, 4, 5], drops)
    assert [v for v, _ in got] == ["RED", "WARN"]
    assert got[0][1].startswith("3 golden step(s) change nothing: 1 ") and got[1][1].startswith("2 golden step(s) may")


class _Res:
    """What a finished V5 drop job holds, for the stub replay below."""


def _stub_replay(outcomes):
    """A check_counterexamples stand-in that builds its V5 drop jobs through walk_golden._Job (as the real one does)
    and finishes them with the given outcome per step: 'held' (score 1.0), 'killed' (score 0.5), 'skip' (budget)."""
    def run(root, tasks, log):
        t = tasks[0]
        n = len(t["golden"])
        info = [{"url": "/a", "text": " ".join(s["click"] for s in t["golden"])} for _ in range(n + 1)]
        deltas = [[] for _ in range(n - 1)] + [["rec.saved"]]
        var = walk_golden._variants_for(t, {"rec": {"saved": True}}, {}, info, deltas)
        for v in var:
            j = walk_golden._Job(t, "V5", f"golden step {v['drop'] + 1} x left out", [], v["prio"], kind="drop")
            j.drop = v["drop"]
            o = outcomes.get(v["drop"], "skip")
            if o == "skip":
                j.skipped = True
            else:
                j.res, j.ev = {"ok": True}, {"score": 1.0 if o == "held" else 0.5}
        return []
    return run


@pytest.mark.parametrize("outcomes,want", [
    ({0: "held", 1: "held", 2: "held"}, ["RED"]),
    ({0: "killed", 1: "killed", 2: "killed"}, ["GREEN"]),
    ({}, ["WARN"]),
    ({0: "held", 1: "killed"}, ["WARN", "WARN"]),       # one proven (WARN under 3), one not run
])
def test_dynamic_findings_reads_the_drop_jobs(monkeypatch, outcomes, want):
    golden = [{"click": f"Spin{i}"} for i in range(3)] + [{"click": "Save"}]

    def variants(task, final, floor, info, deltas):
        return [{"check": "V5", "kind": "drop", "drop": i, "prio": 1, "steps": []} for i in range(len(golden))]
    monkeypatch.setattr(walk_golden, "_variants_for", variants)
    monkeypatch.setattr(walk_golden, "check_counterexamples", _stub_replay(outcomes))
    orig_job = walk_golden._Job
    rows, ran = ct.dynamic_findings(Path("/x"), [_task(golden=golden)], print, {})
    assert ran and [r["verdict"] for r in rows if r["check"] == "A15"] == want
    assert walk_golden._Job is orig_job and walk_golden._variants_for is variants      # both restored


def test_a_v5_red_row_counts_as_a_held_drop(monkeypatch):
    """A walk that reports only rows: a V5 RED naming the step is a drop that ran with every eval holding."""
    golden = [{"click": f"Spin{i}"} for i in range(3)] + [{"click": "Save"}]

    def variants(task, final, floor, info, deltas):
        return [{"check": "V5", "kind": "drop", "drop": i, "prio": 1, "steps": []} for i in range(len(golden))]

    def run(root, tasks, log):
        t = tasks[0]
        info = [{"url": "/a", "text": "Spin0 Spin1 Spin2 Save"}] * 5
        walk_golden._variants_for(t, {"x": 1}, {}, info, [[], [], [], ["x"]])
        return [{"check": "V5", "verdict": "RED", "task": t["id"], "msg": f"golden step {i} click 'Spin' left out: "
                 "the end state differs and every eval still holds"} for i in (1, 2, 3)]
    monkeypatch.setattr(walk_golden, "_variants_for", variants)
    monkeypatch.setattr(walk_golden, "check_counterexamples", run)
    rows, _ = ct.dynamic_findings(Path("/x"), [_task(golden=golden)], print, {})
    assert [r["verdict"] for r in rows if r["check"] == "A15"] == ["RED"]


# ---------------------------------------------------------------- one wording on taking a golden step out

def test_v5_and_v22_say_the_same_thing_about_removing_a_step(monkeypatch):
    golden = [{"click": f"Spin{i}"} for i in range(3)] + [{"click": "Save"}]

    def variants(task, final, floor, info, deltas):
        return [{"check": "V5", "kind": "drop", "drop": i, "prio": 1, "steps": []} for i in range(len(golden))]
    monkeypatch.setattr(walk_golden, "_variants_for", variants)

    def run(root, tasks, log):
        _stub_replay({0: "held", 1: "held", 2: "held"})(root, tasks, log)
        return [{"check": "V5", "verdict": "RED", "task": "t1", "msg": "golden step 1 click 'Spin0' left out: x"}]
    monkeypatch.setattr(walk_golden, "check_counterexamples", run)
    rows, _ = ct.dynamic_findings(Path("/x"), [_task(golden=golden)], print, {})
    reds = {r["check"]: ct._line(r) for r in rows if r["verdict"] == "RED"}
    assert set(reds) == {"V5", "A15"}
    for line in reds.values():
        assert ct.STEP_REMEDY in line
        assert "Never remove" not in line and "take it out" not in line and "or drop the step" not in line


# ---------------------------------------------------------------- the field-miss hint

@pytest.mark.parametrize("names,kind", [
    (["Dyn 7 Review notes:", "Review Notes"], "case"),    # wrapping label + case-off aria-label
    (["Review notes:"], "colon"),                         # only the colon differs
    (["Dyn 7 Review notes:"], "wrap"),                    # wrapping label, no aria-label
    (["Something else"], "none"),
])
def test_field_hint_names_what_differs(names, kind):
    h = walk_golden.field_name_hint("Review notes", names)
    got = ("case" if "identical, case included" in h else "colon" if "without the colon" in h
           else "wrap" if "among other text" in h else "none" if h == "" else "?")
    assert got == kind
    if kind != "colon":
        assert "without the colon" not in h       # the colon remedy only when the colon is the difference
    if kind == "wrap":   # the golden takes the label as rendered; no aria-label that differs from the visible label
        assert "full label text as rendered ('Dyn 7 Review notes:')" in h and "give that control aria-label" not in h


@pytest.fixture(scope="module")
def page():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        yield pg
        b.close()


def test_a_missed_field_reads_the_page_names_once(page):
    """A textarea inside a label holding a dynamic prefix span and the words with a colon,
    and an aria-label equal to the golden's name but for case. The miss names the aria-label, not the colon."""
    page.set_content('<label><span>Case 12</span> <span>Review notes:</span>'
                     '<textarea aria-label="Review Notes"></textarea></label>')
    loc, why = walk_golden.locate(page, {"fill": "Review notes", "text": "x"}, {}, wait_ms=50)
    assert loc is None and why.startswith("no visible field labelled 'Review notes'")
    assert "The page has 'Review Notes'; the golden says 'Review notes': make them identical, case included" in why
    assert "without the colon" not in why
    page.set_content('<label for="f">Review notes:</label><input id="f">')
    _, why = walk_golden.locate(page, {"fill": "Review notes", "text": "x"}, {}, wait_ms=50)
    assert "The page labels it 'Review notes:': give the control aria-label 'Review notes'" in why
    page.set_content('<button>Go</button>')
    _, why = walk_golden.locate(page, {"click": "Stop"}, {}, wait_ms=50)
    assert why.startswith("no visible control showing 'Stop'") and "aria-label" not in why


# ---------------------------------------------------------------- A13 reads the task's own record

RESET = {"members": [{"member_id": "M1", "name": "P one"}, {"member_id": "M2", "name": "P two"}],
         "auths": [{"member_id": "M9", "status": "approved"}, {"member_id": "M8", "status": "denied"}]}


def _auth(tid, dec, mid, flag=True):
    ev = [{"type": "jmespath", "query": f"auths[?member_id=='{mid}'] | [0].status", "expected_value": dec}]
    if flag:
        ev.append({"type": "jmespath", "query": "signals.viewed.chart", "expected_value": True})
    return _task(tid, evals=ev)


@pytest.mark.parametrize("a,b,twin", [
    (_auth("t1", "approved", "M1"), _auth("t2", "denied", "M2"), False),               # different decisions on other records: not a twin
    (_auth("t3", "approved", "M1", False), _auth("t4", "approved", "M2", False), True),  # same decision on other records: a twin
])
def test_decision_words_on_other_records_stay_decided(a, b, twin):
    # two more of a's kind: a workflow keeps up to 3 flow tasks with one result, so b is the 4th twin or none
    more = [_auth(f"{a['id']}x{k}", a["evals"][0]["expected_value"], f"M{k + 5}", len(a["evals"]) > 1) for k in (1, 2)]
    tasks = [a, b] + more
    got = ct.check_twins(tasks, {t["id"]: RESET for t in tasks})
    assert bool(got) is twin


def test_own_record_values_are_copied():
    t = _task(evals=[{"type": "jmespath", "query": "reqs[?member_id=='M1'] | [0].cpt", "expected_value": "72148"},
                     {"type": "jmespath", "query": "reqs[?member_id=='M1'] | [0].det", "expected_value": "denied"}])
    state = {"reqs": [{"member_id": "M1", "cpt": "72148"}, {"member_id": "M2", "cpt": "1", "det": "denied"}]}
    assert ct.decided_values(t, state) == frozenset({"denied"})


def _seedpy_project(tmp_path, tasks):
    """A data/seed.py build (no data/seed.json)."""
    (tmp_path / "clone" / "tasks").mkdir(parents=True)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "seed.py").write_text("def build(seed, today):\n    return {}\n")
    for t in tasks:
        (tmp_path / "clone" / "tasks" / f"{t['id']}.json").write_text(json.dumps(t))
    return tmp_path


def test_task_run_borrows_a_replayed_reset_state_by_seed(tmp_path):
    """--task on a seed.py build: the twin not walked reads the walked task's reset state (same seed), so record
    values copied into its evals drop out and the twins match."""
    def pa(tid, mid, name):
        return _task(tid, evals=[
            {"type": "jmespath", "query": f"auths[?member_id=='{mid}'] | [0].status", "expected_value": "approved"},
            {"type": "jmespath", "query": "notes[0].who", "expected_value": name}])
    names = {"a": ("M1", "Ann A"), "b": ("M2", "Bob B"), "c": ("M3", "Cy C"), "d": ("M4", "Di D")}
    state = {"members": [{"member_id": m, "full": n} for m, n in names.values()]}
    root = _seedpy_project(tmp_path, [pa(t, m, n) for t, (m, n) in names.items()])
    rows = ct.load_task_files(root, ["a"])
    assert ct.twin_map(root, rows, None) == {}                          # evals alone: names kept, no twin seen
    assert set(ct.twin_map(root, rows, None, {"a": state})) == {"d"}   # 3 flow tasks kept, the 4th is the twin


def test_static_run_without_a_state_warns_v20(tmp_path):
    root = _seedpy_project(tmp_path, [_auth("t1", "approved", "M1")])
    found, _ = ct.static_findings(root, ct.load_task_files(root, None))
    v20 = [f for f in found if f["check"] == "A13"]
    assert [f["verdict"] for f in v20] == ["WARN"] and "evals alone" in v20[0]["msg"]


# ---------------------------------------------------------------- worklist item 3, same_run key

def test_no_recorded_workflow_flags_no_task(tmp_path, monkeypatch):
    monkeypatch.setattr(worklist.look_guard, "brief_types", lambda r: {"T01": True})
    monkeypatch.setattr(worklist, "workflows", lambda r: [])
    files = []
    for x in ("t1", "t2"):
        f = tmp_path / f"{x}.json"
        f.write_text(json.dumps({"id": x, "golden": [], "evals": []}))
        files.append(f)
    monkeypatch.setattr(worklist, "task_files", lambda r: files)
    monkeypatch.setattr(worklist, "dictated", lambda r: "")
    monkeypatch.setattr(worklist, "task_breaks", lambda r, n: "")
    monkeypatch.setattr(worklist, "task_lint_info", lambda r: None)   # a fresh GREEN task_lint log (item 3 needs one)
    i3 = {i["n"]: i for i in worklist.items(tmp_path)}["3"]
    assert "names no workflow" not in i3["detail"] and i3["done"]


def test_reuse_key_covers_the_new_modules(tmp_path, monkeypatch):
    sys.path.insert(0, str(BC / "skills" / "clone-from-videos" / "scripts"))
    import same_run
    seen = {}
    monkeypatch.setattr(same_run, "key", lambda root, name, args, code, **kw: seen.setdefault("code", code))

    class A:
        task, quick = None, False
    ct._reuse(tmp_path, A, "http://x", "b")
    names = {p.name for p in seen["code"]}
    assert {"task_rules.py", "port_lease.py", "worklist.py"} <= names
    # a module not written yet hashes as <none> (same_run.key), so its arrival still changes the key
    assert (BC / "hooks" / "worklist.py") in seen["code"]
