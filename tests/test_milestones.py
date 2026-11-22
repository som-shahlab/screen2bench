"""Milestones (milestones.py, walk_golden.py's firing rules, run_episode.py's per-step record): unit rules, then the
zoo fixture end to end (a correct task GREEN; planted early, late and undone milestones RED; a scripted golden
episode reaches every milestone and the report counts it).

    python3 -m pytest -q tests/test_milestones.py
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys

from test_check_scripts import S, needs_zoo, project, result, run, serve, ZOO, dev_task

sys.path.insert(0, str(S))
import milestones as M  # noqa: E402

ZOO_MS = [
    {"name": "Open referral R2", "kind": "path", "done_when": [{"text": "Referral R2", "in": "h1"}]},
    {"name": "Open the fax form", "kind": "path", "done_when": [{"text": "Send fax", "in": "[role=dialog]"}]},
    {"name": "Enter the number on file", "kind": "path", "done_when": [{"field": "Fax number", "value": "555-0168"}]},
    {"name": "Send the fax", "kind": "outcome", "done_when": [{"eval": 0}, {"eval": 1}]},
]
ZOO_MARKS = {1: "Open referral R2", 2: "Open the fax form", 4: "Enter the number on file", 5: "Send the fax"}


def zoo_ms_task(tid: str = "zoo-easy-1", ms=None, marks=None) -> dict:
    t = dev_task("zoo-easy-1")
    t["id"], t["milestones"] = tid, copy.deepcopy(ms if ms is not None else ZOO_MS)
    for st in t["golden"]:   # references/tasks.md: no "role" key in a golden step
        st.pop("role", None)
    for i, name in (marks if marks is not None else ZOO_MARKS).items():
        t["golden"][i - 1]["milestone"] = name
    return t


# ---------------------------------------------------------------- unit
def test_reached_is_ordered_and_tolerates_shortcuts():
    # m0 holds at 1; m1 held only before m0 (a revisited screen) and again at 3; m2 never; m3 at 4
    v = [[0, 1, 0, 0], [1, 0, 0, 0], [1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 1]]
    assert M.reached([[bool(x) for x in r] for r in v]) == [1, 3, None, 4]


def test_schema_marks_kinds_and_counts():
    t = zoo_ms_task()
    assert M.schema_problems(t) == ([], [])
    bad = zoo_ms_task(marks={1: "Open the fax form", 2: "Open referral R2", 4: "Enter the number on file",
                             5: "Send the fax"})
    assert any("must name every milestone once, in order" in r for r in M.schema_problems(bad)[0])
    unfinished = zoo_ms_task(marks={1: "Open referral R2", 2: "Open the fax form", 3: "Enter the number on file",
                                    4: "Send the fax"})
    assert any("last golden step must carry" in r for r in M.schema_problems(unfinished)[0])
    ms = copy.deepcopy(ZOO_MS)
    ms[3]["done_when"] = [{"url": "/referral/R2"}]
    ms[0]["done_when"] = [{"text": "Referral R2"}]
    ms[1]["done_when"] = [{"eval": 9}]
    red, warn = M.schema_problems(zoo_ms_task(ms=ms))
    assert any("outcome milestone needs an eval or state" in r for r in red), red
    assert any("eval index 9" in r for r in red), red
    assert any("without \"in\"" in w for w in warn), warn
    one = zoo_ms_task(ms=ZOO_MS[3:], marks={5: "Send the fax"})
    assert any("need 2 to 20" in r for r in M.schema_problems(one)[0])
    assert M.schema_problems(dev_task("zoo-easy-1"), {"milestones": "required"})[0]


def test_firing_rules():
    t = zoo_ms_task()
    T, F = True, False
    good = [[F, F, F, F], [T, F, F, F], [T, T, F, F], [T, T, F, F], [T, T, T, F], [T, F, F, T]]
    assert M.firing_problems(t, good) == []
    early = copy.deepcopy(good)
    early[1][1] = True  # the fax form "holds" already on the referral page
    assert any("before its last golden step 2" in r for r in M.firing_problems(t, early))
    late = copy.deepcopy(good)
    late[4][2] = False  # the number shows only after Send
    late[5][2] = True
    assert any("holds only at step 5" in r for r in M.firing_problems(t, late))
    undone = copy.deepcopy(good)
    undone.append([F, F, F, F])  # an extra observation where the fax was undone
    assert any("outcome stops holding at step 6" in r for r in M.firing_problems(t, undone))
    pre = copy.deepcopy(good)
    pre[0][3] = True
    assert any("holds on the start page" in r for r in M.firing_problems(t, pre))


def test_conditions():
    task = {"evals": [{"type": "jmespath", "query": "a", "expected_value": 1}]}
    obs = {"state": {"a": 1, "xs": ["p", "q"]}, "url": "http://h/referral/R2", "text": {"h1": "Referral R2"},
           "field": {"Fax": "555"}}
    ok = [{"eval": 0}, {"state": "xs", "contains_value": "q"}, {"state": "a", "expected_value": 1},
          {"field": "Fax", "value": "555"}, {"text": "R2", "in": "h1"}, {"url": "/referral/"}, {"url_re": r"R\d$"}]
    assert all(M.cond_holds(c, obs, task) for c in ok)
    no = [{"eval": 1}, {"state": "xs", "contains_value": "z"}, {"field": "Fax", "value": "556"},
          {"text": "R2", "in": "h2"}, {"url": "/fax"}, {"bogus": 1}]
    assert not any(M.cond_holds(c, obs, task) for c in no)
    assert not M.cond_holds({"eval": 0}, {**obs, "state": None}, task)


def test_recorded_times_from_trace_anchors(tmp_path):
    t = zoo_ms_task()
    (tmp_path / "clone" / "trace").mkdir(parents=True)
    lines = [{"t": 0.0, "frame": "f0"}, {"t": 2.0, "frame": "f1"}, {"t": 5.0, "frame": "f2", "source": "inferred"},
             {"t": 9.0, "frame": "f3"}, {"t": 12.5, "frame": "f4"}, {"t": 14.0, "frame": "f5"}]
    (tmp_path / "clone" / "trace" / "v.jsonl").write_text("\n".join(json.dumps(x) for x in lines))
    for m, f in zip(t["milestones"], ("f0", "f1", "f2", "f4")):
        m["trace"] = {"video": "v", "frame": f}
    rec = M.recorded_times(tmp_path, t)
    assert rec["segments"] == [2.0, 3.0, 4.0, 5.0] and rec["total_s"] == 14.0 and rec["inferred"] == [3], rec
    t["milestones"][2]["trace"]["frame"] = "nope"
    rec = M.recorded_times(tmp_path, t)
    assert rec["segments"][2] is None and rec["segments"][3] is None and rec["total_s"] is None
    assert any("'nope' is not a line" in p for p in rec["problems"])


def test_summary_and_totals_never_pool_solved_with_failed():
    t = zoo_ms_task()
    T, F = True, False
    full = {"task": t["id"], "model": "m", "arm": "a", "rep": 1, "score": 1.0, "stop_reason": "done",
            "steps": [{"action": {"type": "click"}}] * 6 + [{"action": {"type": "done"}}], "model_s": 30.0,
            "usage": {"cost_usd": 0.01},
            "milestones": {"hash": M.ms_hash(t), "vectors": [[F] * 4, [T, F, F, F], [T, T, F, F], [T, T, T, F],
                                                              [T, F, F, T]], "t": [0, 1, 2, 3, 4]}}
    fail = copy.deepcopy(full)
    fail.update(score=0.0, rep=2, stop_reason="max_steps")
    fail["milestones"]["vectors"] = [[F] * 4, [T, F, F, F], [T, F, F, F]]
    s1, s2 = M.episode_summary(t, full), M.episode_summary(t, fail)
    assert s1["outcomes_held"] == 1 and s1["first_missed"] is None and s1["agent_steps"] == 6
    assert s1["golden_actions"] == 6 and not s1["stale"]
    assert s2["first_missed"] == "Open the fax form" and s2["outcomes_held"] == 0
    [tot] = M.totals([s1, s2])
    assert tot["solved"] == 1 and tot["failed_outcomes_held"] == 0.0 and tot["censored"] == 1
    assert tot["solved_step_ratio_iqr"] == [1.0, 1.0, 1.0]  # the failed episode's steps are not in the ratio
    assert tot["first_missed"] == [("zoo-easy-1: Open the fax form", 1)]
    t2 = copy.deepcopy(t)
    t2["milestones"][0]["name"] = "renamed"
    assert M.episode_summary(t2, full)["stale"]


# ---------------------------------------------------------------- zoo end to end
@needs_zoo
def test_walk_golden_milestones_on_the_zoo(tmp_path):
    ms_early = copy.deepcopy(ZOO_MS)
    ms_early[1]["done_when"] = [{"text": "Referral R2", "in": "h1"}]  # true on the referral page: before step 2
    ms_late = copy.deepcopy(ZOO_MS)
    ms_late[0]["done_when"] = [{"eval": 0}]
    ms_late[0]["kind"] = "outcome"  # "opened" checked by the sent status: only true after step 5
    tasks = [zoo_ms_task(), zoo_ms_task("ms-early", ms=ms_early), zoo_ms_task("ms-late", ms=ms_late)]
    root = project(tmp_path, tasks)
    with serve(ZOO) as base:
        rc, out = run("walk_golden.py", root, base, "--no-wrong")
    reds = [ln for ln in out.splitlines() if ln.startswith("RED ")]
    assert "zoo-easy-1 milestones: 'Open referral R2' step 1, 'Open the fax form' step 2, 'Enter the number on " \
           "file' step 4, 'Send the fax' step 5" in out, out
    # the three tasks share one golden path, so V8 (independence) is RED on each: not a milestone finding
    assert not any(r.startswith("RED zoo-easy-1") and " V8" not in r for r in reds), reds
    assert any(r.startswith("RED ms-early milestone 2 'Open the fax form': holds at step 1, before") for r in reds), reds
    assert any(r.startswith("RED ms-late milestone 1 'Open referral R2': holds only at step 5") for r in reds), reds
    assert rc == 1


@needs_zoo
def test_scripted_golden_episode_reaches_every_milestone(tmp_path):
    root = project(tmp_path, [zoo_ms_task()], recordings_by="script")
    with serve(ZOO) as base:
        rc, out = run("run_episode.py", root, base, "zoo-easy-1", "--model", "scripted:golden", "--arm", "g")
    assert rc == 0, out
    traj = json.loads((root / "clone" / "runs" / "zoo-easy-1__g__1" / "trajectory.json").read_text())
    rec = traj["milestones"]
    assert traj["score"] == 1.0 and rec["errors"] == 0 and len(rec["vectors"]) == len(traj["steps"]) + 1, rec
    assert M.reached(rec["vectors"]) == [1, 2, 4, 5], rec
    assert rec["vectors"][-1][3] and all(s.get("t") is not None and "model_s" in s for s in traj["steps"])
    p = subprocess.run([sys.executable, str(S / "milestones.py"), "report"], cwd=root, capture_output=True,
                       text=True, timeout=120)
    assert p.returncode == 0 and result(p.stdout).startswith("RESULT: GREEN"), p.stdout + p.stderr
    assert "outcomes held 1/1" in p.stdout and "TOTAL scripted:golden [g]: solved 1/1" in p.stdout, p.stdout
    assert "scripted recording" in p.stdout, p.stdout
    rep = json.loads((root / "clone" / "evidence" / "milestone_report.json").read_text())
    s = rep["episodes"][0]
    assert s["agent_steps"] == s["golden_actions"] - 1, s  # the zoo golden clicks the field before its fill
    pc = subprocess.run([sys.executable, str(S / "milestones.py"), "check"], cwd=root, capture_output=True,
                        text=True, timeout=60)
    assert pc.returncode == 0 and "1/1 task(s) with milestones" in pc.stdout, pc.stdout + pc.stderr


def test_one_step_can_end_several_milestones():
    # the referral page shows R2's heading and its Send fax button at once: both end at step 1
    ms = copy.deepcopy(ZOO_MS)
    ms[1] = {"name": "See the Send fax control", "kind": "path",
             "done_when": [{"text": "Send fax", "in": "main"}]}
    t = zoo_ms_task(ms=ms, marks={1: ["Open referral R2", "See the Send fax control"], 4: "Enter the number on file",
                                  5: "Send the fax"})
    assert M.schema_problems(t) == ([], [])
    assert M.marks(t) == {"Open referral R2": 1, "See the Send fax control": 1, "Enter the number on file": 4,
                          "Send the fax": 5}
    T, F = True, False
    vecs = [[F, F, F, F], [T, T, F, F], [T, T, F, F], [T, T, F, F], [T, T, T, F], [T, T, F, T]]
    assert M.firing_problems(t, vecs) == []
    swapped = zoo_ms_task(ms=ms, marks={1: ["See the Send fax control", "Open referral R2"],
                                        4: "Enter the number on file", 5: "Send the fax"})
    assert any("in order" in r for r in M.schema_problems(swapped)[0])
