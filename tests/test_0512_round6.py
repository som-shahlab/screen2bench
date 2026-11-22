"""0.51.2: a screen brief never names the option a task chooses, when a step_by_step
line names the choice field (L3), names the option word in a descriptive line (L2, L4), or the choice has no field
click (N, radios); seams a line names in click form stay listed. One freshness budget per hook process, checked inside the per-log walk. A blobs line entry whose stem holds a space or an "=" still parses."""
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_051_s3_golden_names import _draft, _packets, _section, _stub  # noqa: E402
from test_0512_round3 import _check_log, _real  # noqa: E402
from test_051_hooks_freshness import build_hold, git, project  # noqa: E402

# synthetic: the eval compares a code, the draft recorded "Deny", the live option reads "Denied"
CODE = [{"type": "jmespath", "query": "requests[0].decision", "expected_value": "denied_nmn"}]
SCREENS = {"s001": ["Worklist", "Open request"],
           "s002": ["Decision", "Denied", "Approve", "Show more", "Attach note", "Send to payer"]}
O, D, SM, DN, AT, SE = ({"click": x} for x in ["Open request", "Decision", "Show more", "Denied", "Attach note",
                                               "Send to payer"])
OPEN, CH = "On s001: open s002.", "On s002: choose 'Deny' in Decision."
CLICK_AT, CLICK_SE = "On s002: click Attach note.", "On s002: click Send to payer."
WHY = "On s002: attach a note saying why it is denied."
PICK = "On s002: pick the decision."
# name: (golden, step_by_step, draft carried, seams the brief must list)
CASES = {
    "L3": ([O, D, DN, AT, SE], [OPEN, "On s002: set Decision to Denied.", CLICK_AT, CLICK_SE], True, [AT, SE]),
    "L3_one_named": ([O, D, DN, AT, SE], [OPEN, "On s002: set Decision to Denied.", WHY, CLICK_SE], True, [SE]),
    "L2": ([O, D, DN, AT, SE], [OPEN, PICK, WHY, CLICK_SE], True, [SE]),
    "L2_named": ([O, D, DN, AT, SE], [OPEN, PICK, "On s002: click Attach note, then say why it is denied.", CLICK_SE],
                 True, [AT, SE]),
    "L4": ([O, D, SM, DN, AT, SE], [OPEN, PICK, WHY, CLICK_SE], True, [SE]),
    "L4_named": ([O, D, SM, DN, AT, SE], [OPEN, PICK, "On s002: press 'Attach note' to say why it is denied.",
                                          CLICK_SE], True, [AT, SE]),
    "L4_select_names_option": ([O, D, SM, DN, AT, SE], [OPEN, "On s002: select Denied.", CLICK_AT, CLICK_SE], True,
                               [AT, SE]),
    "N": ([O, DN, AT, SE], [OPEN, CH, CLICK_AT, CLICK_SE], False, [AT, SE]),
    "N_previous_line_names_its_step": ([O, DN, AT, SE], ["On s001: click Open request.", CH, CLICK_AT, CLICK_SE],
                                       False, [AT, SE]),
    "N_seam_before_the_radio": ([O, AT, DN, SE], [OPEN, CLICK_AT, CH, CLICK_SE], False, [AT, SE]),
    # the line before the choice names a later seam as a bare word: no anchor there, the drop starts at the start
    "N_previous_line_names_a_later_seam": ([O, DN, AT, SE], [OPEN, "On s002: read it all, then send to payer.", CH,
                                                             CLICK_AT, CLICK_SE], False, [AT, SE]),
}


def _brief(tmp_path, golden, sbs, carried, unit):
    import fanout
    types = _packets(tmp_path, SCREENS, [{"id": "visit-1", "workflow": "wf-visit", "start": "/", "golden": golden,
                                          "step_by_step": sbs, "evals": CODE}])
    if carried:   # the draft the written task replaced: its recorded choice is "Deny" in Decision
        _draft(tmp_path, "wf-visit.json", {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO",
                                           "golden": golden, "step_by_step": [CH], "evals": [_stub("Decision", "Deny")]})
    return _section(fanout.brief(tmp_path, "u-pa", [unit], types, {}, {"s001": "/", "s002": "/pa"}, 9101, False))


@pytest.mark.parametrize("name", list(CASES))
def test_a_screen_brief_never_names_the_chosen_option_and_lists_the_seams_named_in_click_form(tmp_path, name):
    golden, sbs, carried, seams = CASES[name]
    body = _brief(tmp_path, golden, sbs, carried, "T1")
    assert '"Denied"' not in body, body
    for s in seams:
        assert f'- click "{s["click"]}" (visit-1 step {golden.index(s) + 1})' in body, body


def test_a_radio_choice_drops_from_the_step_its_previous_line_names_and_keeps_that_step(tmp_path):
    """N with the step before the choice named: the option is left out of the choice screen's brief, and the drop
    starts after that step, so the list screen's brief keeps it."""
    golden, sbs, carried, _ = CASES["N_previous_line_names_its_step"]
    assert '"Denied"' not in _brief(tmp_path / "a", golden, sbs, carried, "T1")
    assert '- click "Open request" (visit-1 step 1)' in _brief(tmp_path / "b", golden, sbs, carried, "T0")



def test_a_second_freshness_walk_in_the_same_hook_process_shares_the_first_ones_budget(tmp_path, monkeypatch):
    """done_stop can walk twice (_park, then shared_text and shortfall_text); each walk had its own
    2 s, so one stop could spend 2 x 2.8 s. Now the second walk times out when the first spent the budget."""
    r, _head, _rows = _real(tmp_path)
    tasks = sorted((r / "clone" / "tasks").glob("*.json"))
    build_hold._verdicts(r, tasks)                     # the first walk starts the process's clock
    t = time.monotonic() + build_hold.VERDICTS_BUDGET_S + 0.1
    monkeypatch.setattr(build_hold.time, "monotonic", lambda: t)
    with pytest.raises(build_hold.VerdictsTimeout):
        build_hold._verdicts(r, tasks)
    assert build_hold.shared_text(r) == "" and build_hold.floor_open(r) == []   # its callers still fail soft


def test_the_budget_is_checked_inside_one_tasks_walk_over_its_logs(tmp_path, monkeypatch):
    """the budget was read only between tasks, so one task's scan of 15 logs ran unchecked."""
    r, head = project(tmp_path, {"t1": "w1"})
    now = int(time.time())
    for j in range(6):   # newest first, each stale (the task changed after the check read it): the walk reads all
        _check_log(r, f"build: {head}", [], ["t1"], f"check_tasks-20261115T10{j:02d}00Z-1.log", now - 600 + j)
    (r / "clone" / "tasks" / "t1.json").write_text('{"id": "t1", "workflow": "w1", "goal": "changed"}')
    clock = [1000.0]

    def tick():
        clock[0] += 0.5   # each read of the clock is half a second of walking
        return clock[0]
    monkeypatch.setattr(build_hold.time, "monotonic", tick)
    with pytest.raises(build_hold.VerdictsTimeout):
        build_hold._verdicts(r, [r / "clone" / "tasks" / "t1.json"])



@pytest.mark.parametrize("stem", ["t one", "t=1", "a=b c"])
def test_a_task_whose_stem_holds_a_space_or_an_equals_sign_reads_fresh(tmp_path, stem):
    """the line was split on whitespace and on the first "=", so such a stem never matched."""
    r, head = project(tmp_path, {stem: "w1", "t2": "w1"})
    _check_log(r, f"build: {head}", [], [stem, "t2"], "check_tasks-20261115T100000Z-1.log", int(time.time()) - 60)
    text = next((r / "clone" / "evidence").glob("check_tasks-*.log")).read_text()
    assert build_hold._task_fresh(r, text, r / "clone" / "tasks" / f"{stem}.json") == ""
    (r / "clone" / "tasks" / f"{stem}.json").write_text("{}")
    assert build_hold._task_fresh(r, text, r / "clone" / "tasks" / f"{stem}.json") != ""   # changed bytes: stale
    assert git(r, "status", "--porcelain")   # the change is in the tree (not a no-op)
