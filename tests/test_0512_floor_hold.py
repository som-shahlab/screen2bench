"""0.51.2 workflow-floor hold: a recorded workflow whose tasks have no GREEN one holds the stop and the State: DONE write
while early_room lasts and no repair unit is claimed for its REDs since its newest RED task check; the hold names
`fanout.py --repair`. It answers only blocks 1 to CAP-2: stop_nudge's reserved block (CAP-1) is the close-out it was
in an earlier draft. It lets go at the finish clock, once early_room ends, after REPAIR_FAILS ended repair
claims, with a person present (not solo), when a live or newer repair claim covers the workflow, once State: DONE is
written or the close-out given, while a unit runs, and for a RED every task shares (one app fault)."""
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_051_hooks_closeout import CAP, SEQ_0491, WALKS, _replay  # noqa: E402
from test_051_hooks_freshness import V, _log, build_hold, git, project  # noqa: E402
import holds  # noqa: E402
import stop_nudge  # noqa: E402

RED2 = "the golden replay does not pass (step 2)"


def _spend(r, minutes=20.0, cap_min=120.0, spent=1.0, cap_usd=10.0):
    (r / holds.BUDGET_FILE).write_text(json.dumps({"spent_usd": spent, "cap_usd": cap_usd, "minutes": minutes,
                                                   "cap_min": cap_min}))   # no resumes stated, as 0.49.1's launcher


def _ws(tmp_path, green_in_w=False):
    """Two workflows: w1 (t1, t2) both VALIDITY RED; w2 (t3, t4) with t3 GREEN. green_in_w: t2 GREEN too."""
    r, head = project(tmp_path, {"t1": "w1", "t2": "w1", "t3": "w2", "t4": "w2"})
    ids = ["t1", "t2", "t3", "t4"]
    rows = [f"RED t1 V2: {RED2}{V}", f"RED t4 V2: {RED2}{V}"] + ([] if green_in_w else [f"RED t2 V5: skips{V}"])
    _log(r, f"build: {head}", rows, ids, "check_tasks-20261115T100000Z-1.log")
    _spend(r)
    return r


def _claims_dir(r):
    d = Path(git(r, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _repair_claim(r, unit, task, name=None, age=0.0):
    fan = r / "clone" / "private" / "fanout"
    fan.mkdir(parents=True, exist_ok=True)
    (fan / f"{unit}.md").write_text(f"# Unit {unit} (golden repair) in {r}\n")
    (_claims_dir(r) / (name or unit)).write_text(f"{time.time() - age}\nclone/tasks/{task}.json\n")


def test_a_workflow_with_no_green_task_holds_the_stop_and_done(tmp_path):
    r = _ws(tmp_path)
    rows = build_hold.floor_open(r)
    assert [(w, ids) for w, ids, _ in rows] == [("w1", ["t1", "t2"])]   # w2 has t3 GREEN: not held
    stop = build_hold.floor_stop(r, {"transcript_path": ""})
    assert "workflow w1 has no GREEN task" in stop and "fanout.py" in stop and "--repair" in stop
    done = build_hold.done_refusal(r)
    assert done and "workflow w1 has no GREEN task" in done and "--repair" in done


def test_the_stop_hold_is_capped_per_check_and_segment(tmp_path):
    r = _ws(tmp_path)
    got = [build_hold.floor_stop(r, {"transcript_path": ""}) for _ in range(build_hold.FLOOR_STOP_CAP + 2)]
    assert all(got[:build_hold.FLOOR_STOP_CAP]) and not any(got[build_hold.FLOOR_STOP_CAP:])


def test_a_workflow_with_a_green_task_is_not_held(tmp_path):
    r = _ws(tmp_path, green_in_w=True)
    assert build_hold.floor_open(r) == []


@pytest.mark.parametrize("kind", ["live task unit", "newer released claim"])
def test_a_repair_claim_since_the_newest_red_check_lifts_it(tmp_path, kind):
    r = _ws(tmp_path)
    if kind == "live task unit":
        _repair_claim(r, "task-t2", "t2", age=30)   # claimed before the newest RED check, still live (TTL)
    else:
        _repair_claim(r, "task-t1", "t1", name=".released-task-t1", age=-5)   # ended after the log started
    assert build_hold.floor_open(r) == []
    assert build_hold.floor_stop(r, {"transcript_path": ""}) == ""


def test_the_first_task_units_claims_never_count_as_repair(tmp_path):
    r = _ws(tmp_path)
    fan = r / "clone" / "private" / "fanout"
    fan.mkdir(parents=True)
    (fan / "task-w1.md").write_text("# Unit task-w1 (tasks) in x\n")
    (_claims_dir(r) / "task-w1").write_text(f"{time.time()}\nclone/tasks/t1.json\nclone/tasks/t2.json\n")
    assert [w for w, *_ in build_hold.floor_open(r)] == ["w1"]


def test_it_lets_go_after_two_failed_repair_claims(tmp_path):
    r = _ws(tmp_path)
    _repair_claim(r, "task-t1", "t1", name=".released-task-t1", age=600)   # ended before the newest RED check
    assert [w for w, *_ in build_hold.floor_open(r)] == ["w1"]             # 1 failed: still held
    _repair_claim(r, "task-t1", "t1", name=".released-task-t1", age=300)   # a second repair of it, also RED after
    assert build_hold.floor_open(r) == []                                  # REPAIR_FAILS = 2: let go
    assert build_hold.floor_stop(r, {"transcript_path": ""}) == ""


@pytest.mark.parametrize("why", ["finish clock", "early room over", "person present", "no budget file"])
def test_it_lets_go_at_the_finish_clock_late_or_with_a_person(tmp_path, monkeypatch, why):
    r = _ws(tmp_path)
    if why == "finish clock":
        monkeypatch.setattr(holds, "past_finish", lambda root, transcript="": (110.0, 120.0))
    elif why == "early room over":
        _spend(r, minutes=0.91 * 120)
    elif why == "person present":
        (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "interactive"}))
    else:
        (r / holds.BUDGET_FILE).unlink()
    assert build_hold.floor_open(r) == []
    assert build_hold.floor_stop(r, {"transcript_path": ""}) == ""


# calls among them (from its stream, masked: counts only)
SEQ_SMOKE1 = ("7.5:65:53 12.5:14:14 12.9:6:2 12.9:1:0 13.8:4:4 14.8:8:8 15.1:1:1 15.2:0:0 15.3:0:0 15.8:8:8 15.9:0:0 "
              "16.2:4:2 16.9:3:3 17.9:6:5 18.0:0:0 18.1:1:0 18.1:0:0 18.2:2:1 18.9:4:4 19.1:1:1 21.8:5:4 21.9:1:1 "
              "22.0:1:1 22.2:2:2")
SEQ_NO_TOOL = "1.0:3:3 " + " ".join(["2.0:0:0"] * 30)   # a 30-block no-tool chain
CLOSE = "bench-clone: this stop would end the run with no State: DONE line"


@pytest.mark.parametrize("cap", [4, CAP])   # 4: the CLI cap the row behaviour was fire-tested at; 30: the launchers'
@pytest.mark.parametrize("seq", [SEQ_0491, SEQ_SMOKE1, SEQ_NO_TOOL], ids=["0.49.1", "smoke-1", "no-tool-30"])
def test_every_block_cap_minus_1_is_the_close_out_with_the_floor_case_open(tmp_path, monkeypatch, seq, cap):
    """Fire test, unstubbed: the real floor hold, close-out and ordinary holds on a workspace with a
    0-GREEN workflow, early room and no resume. At every block the CLI's row reaches CAP-1 the text is the close-out;
    the floor hold answers only earlier blocks; the hook's count never falls behind the CLI's row."""
    monkeypatch.setenv("CLAUDE_CODE_STOP_HOOK_BLOCK_CAP", str(cap))
    r = _ws(tmp_path)
    assert build_hold.floor_open(r)                     # the case is open
    got = _replay(r, seq)
    assert WALKS["clock"] and not WALKS["timeouts"], WALKS   # the stops walked, each inside its own budget
    assert all(n >= row for _, _, n, row in got)       # the count never falls behind the CLI's row
    at = [t for _, t, _, row in got if row == cap - 1]
    assert all(t.startswith(CLOSE) for t in at)
    hold = "Do not repair these goldens yourself"      # floor_text's own sentence
    assert not any(hold in t for _, t, _, row in got if row >= cap - 1)
    assert any(hold in t for _, t, _, _ in got)        # the hold did fire, before the reserved block
    if seq == SEQ_NO_TOOL or cap == 4:
        assert at                                       # the sequence reaches block CAP-1: the check above bites


def test_after_state_done_the_floor_hold_never_holds_again(tmp_path, monkeypatch):
    """after a close-out the lead writes State: DONE / Complete: no; its next stops are never held
    with the --repair text (the close-out said 'then stop')."""
    monkeypatch.setenv("CLAUDE_CODE_STOP_HOOK_BLOCK_CAP", "8")
    r = _ws(tmp_path)
    holds.bump(r, f"{build_hold.CLOSEOUT_KEY}:{holds.segment(r)}")
    (r / "STATUS.md").write_text("State: DONE\nComplete: no\n")
    assert build_hold.floor_open(r) == []
    got = [stop_nudge.solo_stop(r, {"transcript_path": ""}) for _ in range(7)]
    assert not any("--repair" in t for t in got)


def test_a_closeout_given_alone_lifts_the_floor_hold(tmp_path):
    r = _ws(tmp_path)
    holds.bump(r, f"{build_hold.CLOSEOUT_KEY}:{holds.segment(r)}")
    assert build_hold.floor_open(r) == [] and build_hold.floor_stop(r, {"transcript_path": ""}) == ""


@pytest.mark.parametrize("kind", ["same RED on every task", "environment check"])
def test_a_red_every_task_shares_is_one_app_fault_and_holds_nothing(tmp_path, kind):
    """every golden fails at the same step with the same text: the lead fixes it once, so no
    workflow is 'no GREEN' and no per-task repair fan-out is forced; an environment check never counts either."""
    r, head = project(tmp_path, {"t1": "w1", "t2": "w1", "t3": "w2", "t4": "w2"})
    ids = ["t1", "t2", "t3", "t4"]
    rows = ([f"RED {t} V2: {RED2}{V}" for t in ids] if kind.startswith("same")
            else [f"RED t1 V11: a reset differs at x{V}", f"RED t2 V11: a reset differs at y{V}"])
    _log(r, f"build: {head}", rows, ids, "check_tasks-20261115T100000Z-1.log")
    _spend(r)
    assert build_hold.floor_open(r) == []


def test_no_floor_hold_while_a_unit_runs(tmp_path):
    """--repair skips files a live unit owns, so a hold while one runs is a turn with nothing to do."""
    r = _ws(tmp_path)
    unit = {"background_tasks": [{"type": "local_agent", "status": "running", "description": "build-s002"}],
            "transcript_path": ""}
    assert build_hold.floor_stop(r, unit) == "" and build_hold.floor_stop(r, {"transcript_path": ""})
