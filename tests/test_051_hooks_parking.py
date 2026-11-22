"""A task moves out only for its own VALIDITY RED. An environment check (V10/V11) or a RED every
task shares is one app fault, fixed once, and moves nothing; no move leaves a recorded workflow without a GREEN task;
a workflow with no GREEN task keeps its tasks and STATUS.md says so; the task hold names that shortfall first."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_051_hooks_freshness import V, _log, build_hold, git, project  # noqa: E402

V11 = ("a reset after the golden replay differs from a fresh reset at ['x.y', 'x.z', 'x.w', 'x.v']: reset must "
       "replace all state (records, logs, drafts, preferences)")


def _ws(tmp_path, tasks):
    r, _ = project(tmp_path, tasks)
    return r, f"build: {git(r, 'rev-parse', 'HEAD')}"


def _moved(r):
    d = r / "clone" / "private" / "drafts"
    return sorted(p.name for p in d.glob("*.json")) if d.is_dir() else []


def test_one_shared_v11_red_at_the_rooms_end_moves_no_task(tmp_path):
    ids = ["t1", "t2", "t3", "t4"]
    r, line = _ws(tmp_path, {"t1": "w1", "t2": "w1", "t3": "w2", "t4": "w2"})
    _log(r, line, [f"RED {t} V11: {V11}{V}" for t in ids], ids, "check_tasks-20261115T100000Z-1.log")
    note, moved = build_hold._park(r, "the room's end")
    assert moved == 0 and _moved(r) == []
    assert "one app fault reds 4 task(s) (V11:" in note and "fix it once" in note
    assert "UNVERIFIED: one app fault kept" in (r / "STATUS.md").read_text()


def test_a_red_every_task_shares_moves_nothing_and_a_task_own_red_still_moves(tmp_path):
    ids = ["t1", "t2", "t3"]
    r, line = _ws(tmp_path, {"t1": "w1", "t2": "w1", "t3": "w1"})
    same = "the golden replay does not pass (['step 3 click Save: no visible control'])"
    rows = [f"RED {t} V2: {same}{V}" for t in ids] + [f"RED t1 V5: a run that skips step 2 still passes{V}"]
    _log(r, line, rows, ids, "check_tasks-20261115T100000Z-1.log")
    note, moved = build_hold._park(r, "the room's end")
    assert moved == 0 and "one app fault reds 3 task(s) (V2:" in note   # t1's own RED: no GREEN task in w1


def test_never_below_one_green_task_per_workflow(tmp_path):
    ids = ["a1", "a2", "b1", "b2"]
    r, line = _ws(tmp_path, {"a1": "wa", "a2": "wa", "b1": "wb", "b2": "wb"})
    _log(r, line, [f"RED a1 V5: skips step 2 and passes{V}",
                   f"RED b1 V3: the reset state already passes{V}", f"RED b2 V8: a wrong record passes{V}"],
         ids, "check_tasks-20261115T100000Z-1.log")
    note, moved = build_hold._park(r, "the room's end")
    assert _moved(r) == ["a1.red.json"] and moved == 1   # wa keeps a2 GREEN; wb has no GREEN task: both stay
    st = (r / "STATUS.md").read_text()
    assert "workflow(s) with no GREEN task: wb" in st and "b1" in st and "b2" in st


def test_the_task_hold_names_the_shortfall_and_the_shared_fault_first(tmp_path):
    ids = ["a1", "a2"]
    r, line = _ws(tmp_path, {"a1": "wa", "a2": "wa"})
    _log(r, line, [f"RED a1 V11: {V11}{V}", f"RED a2 V11: {V11}{V}"], ids, "check_tasks-20261115T100000Z-1.log")
    short = build_hold.shortfall_text(r)
    assert short.startswith("workflow wa has no GREEN task: repair a1 first") and "--repair" in short
    assert build_hold.shared_text(r).startswith("one app fault reds 2 task(s) (V11:")
