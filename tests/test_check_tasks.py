"""The task-writing rules (scripts/task_rules.py): grounding, goal contradictions and detours, hidden choices, the
repeat note."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import test_check_scripts  # noqa: E402,F401  (puts the scripts dir on sys.path)
import task_rules  # noqa: E402  (the task-writing rules)


def test_grounded_matching():
    assert task_rules.grounded("Patient  prefers MORNING", "add a note saying patient prefers morning appointments")
    assert task_rules.grounded("555-0168", "Fax on file\n(555) 0168")  # digits: punctuation stripped
    assert not task_rules.grounded("555-0168", "fax 555-0112")
    assert not task_rules.grounded("Urgent", "fax it to the number on file")  # no digits: no stripping
    # digits are not joined across table cells or lines (review finding); inside one cell they still match
    assert not task_rules.grounded("1250", "Qty\t12\t50") and not task_rules.grounded("555-0168", "555\n0168")
    assert task_rules.grounded("", "anything")
    # dates (calendar build false positives: goal "April 1st of 2026", golden types 2026-04-01)
    assert task_rules.grounded("2026-04-01", "add my meeting with Dennis on April 1st of 2026")
    assert task_rules.grounded("2025-12-14", "Christmas shopping on December 14th (2025)")
    assert task_rules.grounded("2026-04-01", "the 1st of April 2026") and task_rules.grounded("2026-04-01", "4/1/2026")
    assert not task_rules.grounded("2026-04-01", "April 1st of 2027")
    assert not task_rules.grounded("2026-04-01", "May 1, 2026 and April 3 2026")


def test_backtick_literals_are_compared_values():
    t = {"evals": [{"type": "jmespath", "query": "claims[?id==`\"CLM-104\"`] | [0].status", "expected_value": "denied"}]}
    assert set(task_rules.compared_values(t)) == {"CLM-104", "denied"}


def test_short_number_inside_a_phrase_is_compared():
    """A bare 1-2 digit number matches anything and is dropped; a phrase that holds one is a real value (review
    finding: "approved for 12 visits" was dropped for having 2 digits)."""
    t = {"evals": [{"type": "jmespath", "query": "notes[0].text", "contains_value": "approved for 12 visits"},
                   {"type": "jmespath", "query": "count", "expected_value": 12},
                   {"type": "jmespath", "query": "bed", "expected_value": "A12"}]}
    assert set(task_rules.compared_values(t)) == {"approved for 12 visits"}


def test_query_literal_kinds_review_cases():
    k = task_rules._query_literals
    # one ID searched in two fields is still required (not a synonym rubric)
    assert k("n[?contains(text,'CLM-55501') || contains(fax,'CLM-55501')]") == [("CLM-55501", "part")] * 2
    # an escaped quote, or an apostrophe in a backtick literal, must not swallow the next literal
    assert k("x[?contains(n,'O\\'Brien') && contains(n,'CLM-12345')]") == [("O'Brien", "part"), ("CLM-12345", "part")]
    assert k("x[?contains(n, `\"O'Brien\"`) && contains(n,'CLM-12345')]") == [("CLM-12345", "part")]
    # a nested call as contains()'s first argument still reads as a synonym rubric
    assert k("x[?contains(to_string(t),'denied') || contains(to_string(t),'rejected')]") == [
        ("denied", "keyword"), ("rejected", "keyword")]


def _rec_state(lat="OU", sex="F", lat2=None):
    pts = {f"pt-{k:02d}": {"name": f"Person {k}", "sex": "M" if k % 2 else "F",
                          "auth": {"status": "Pending", "lat": ["OD", "OS", "OU"][k % 3]}} for k in range(1, 7)}
    pts["pt-05"]["auth"]["lat"], pts["pt-05"]["sex"] = lat, sex
    if lat2:
        pts["pt-05"]["orders"] = [{"lat": lat2}]
    return {"patients": pts}


def _goal_task(goal, query='patients."pt-05".auth.status', golden=()):
    return {"id": "t-auth", "goal": goal, "golden": list(golden),
            "evals": [{"type": "jmespath", "query": query, "expected_value": "Approved"}]}


def test_goal_laterality_against_the_records_code_is_red():
    """A goal that says "right eye" while the task's authorization holds the code for both eyes stops a careful
    agent. The goal's word is compared with the record's code, on the record the evals name."""
    red, _ = task_rules.goal_contradictions(_goal_task("Request the injection for the right eye."), _rec_state("OU"))
    assert len(red) == 1 and "laterality" in red[0] and "'lat'" in red[0], red
    for goal in ("Request the injection for both eyes.", "Request the bilateral injection.",
                 "Request the injection; do it right away for the patient."):  # agrees, or "right" not a side
        assert task_rules.goal_contradictions(_goal_task(goal), _rec_state("OU"))[0] == [], goal
    assert task_rules.goal_contradictions(_goal_task("Request it for the right eye."), _rec_state("Right eye (OD)"))[0] == []


def test_goal_qualifier_skips_records_holding_several_classes_and_unnamed_records():
    """A record with orders for both sides cannot contradict a goal about one of them; a goal whose evals name no
    record is not checked against any."""
    t = _goal_task("Request the injection for the right eye.")
    assert task_rules.goal_contradictions(t, _rec_state("OU", lat2="OD"))[0] == []
    t2 = _goal_task("Request the injection for the right eye.", query="length(payer.requests)")
    assert task_rules.goal_contradictions(t2, _rec_state("OU")) == ([], [])


def test_goal_listing_a_selects_options_is_not_a_contradiction():
    """A decision picked from a native <select> lists every option in the goal (stage 3), so the options the golden
    does not pick are the choice set, not facts the goal states about the record; another categorical field still WARNs."""
    st = _rec_state()
    for k, (d, plan) in enumerate([("Open", "HMO"), ("Appeal", "PPO"), ("Write off", "EPO"), ("Resubmit", "HMO"),
                                   ("Open", "PPO"), ("Open", "HMO")], 1):
        st["patients"][f"pt-{k:02d}"]["auth"].update(disposition=d, plan=plan)
    goal = "Review the denial and pick its disposition: Appeal, Write off or Resubmit."
    pick = [{"select": "Disposition", "option": "Appeal"}]
    assert task_rules.goal_contradictions(_goal_task(goal, golden=pick), st)[1] == []
    assert len(task_rules.goal_contradictions(_goal_task(goal), st)[1]) == 3       # no select step: each option WARNs
    w = task_rules.goal_contradictions(_goal_task(goal + " The plan is EPO.", golden=pick), st)[1]
    assert len(w) == 1 and "'plan'" in w[0], w
    # a goal that states another value of the picked option's field (no listed choice set) still WARNs
    w = task_rules.goal_contradictions(_goal_task("The denial is in Resubmit status; review it.",
                                                  golden=[{"select": "Disposition", "option": "Open"}]), st)[1]
    assert len(w) == 1 and "'disposition'" in w[0], w


def _au(patient=None, **auth):
    st = {"auths": [{"id": "au-1", "status": "draft", **auth}]}
    if patient is not None:
        st["auths"][0]["patient"], st["patients"] = "pt-1", [{"id": "pt-1", **patient}]
    return st


@pytest.mark.parametrize("goal,state,red,warn", [
    ("Send the referral for the female patient.", _rec_state(sex="M"), 1, 0),
    ("Send her referral to the payer.", _rec_state(sex="M"), 0, 1),  # a pronoun may mean someone else: WARN
    ("Send her referral to the payer.", _rec_state(sex="F"), 0, 0),
    # only a field whose key names the qualifier is one: a middle initial, a provider's initial, a marital status
    ("Submit the prior auth au-1 for her knee MRI.", _au({"name": "Jane M Doe", "sex": "F"}), 0, 0),
    ("Submit auth au-1 for the left knee arthroscopy.", _au(laterality="Left", provider="Dr. Ana R Patel"), 0, 0),
    ("Submit au-1 for her.", _au({"sex": "F", "maritalStatus": "M"}), 0, 0),
    ("Submit auth au-1 for the woman's right knee.", _au({"sex": "F"}, procedureSide="L"), 1, 0),
    # the subscriber's pronoun, respiratory therapy, a UI side panel: never RED
    ("Submit auth au-1 using the member ID from the subscriber's card; he is the policy holder.", _au({"sex": "F"}), 0, 1),
    ("Submit the RT referral au-1.", _au(laterality="Left"), 0, 1),
    ("Open au-1 from the right side panel and submit it.", _au(laterality="L"), 0, 0),
])
def test_goal_qualifier_red_only_on_a_qualifier_field_and_a_stated_word(goal, state, red, warn):
    task = _goal_task(goal, **({"query": "auths[?id=='au-1'].status | [0]"} if "auths" in state else {}))
    got_red, got_warn = task_rules.goal_contradictions(task, state)
    assert (len(got_red), len([w for w in got_warn if "states" in w])) == (red, warn), (got_red, got_warn)


def test_goal_forbidding_the_verb_of_a_pressed_control_warns():
    """A goal that says "do not send" when the only control is Send Fax (with a hold box) makes the agent refuse."""
    t = {"id": "t-hold", "goal": "Queue the fax for preview; do not send it yet.",
         "golden": [{"click": "Hold for preview"}, {"click": "Send Fax"}]}
    assert len(task_rules.goal_style(t)) == 1
    t["goal"] = "Queue the fax on hold for preview."
    assert task_rules.goal_style(t) == []


@pytest.mark.parametrize("goal,n", [
    ("Open the patient, go to Authorization Details, then Cancel, and submit the request.", 1),  # a Cancel the goal names, then submit
    ("Open the patient and close the referral as complete.", 0),
    ("Submit the request, then return to the worklist.", 0),
    ("Open the fax window and close the dialog, then send the packet.", 1),
    ("Open the authorization, then cancel.", 1),
    ("Open the claim and go back, then submit the appeal.", 1),
    # cancelling or returning to do work is the task, not a detour
    ("Find the duplicate appointment and cancel it.", 0),
    ("If the payer denied the request, cancel the scheduled surgery.", 0),
    ("Open the referral, and cancel the duplicate order.", 0),
    ("Review the claim, then go back to the worklist and mark it complete.", 0),
    ("Close the case once the appeal is filed.", 0),
    # a close after work the goal names follows a visible change: WARN, not RED
    ("Approve the pending order, then close the dialog.", -1),
    ("Send the fax to the payer and close the window.", -1),
    ("Record the denial reason, save, and close the panel.", -1),
    ("Submit the appeal; if the portal asks to resubmit, cancel.", -1),
])
def test_goal_scripting_a_cancel_or_close_detour_is_red(goal, n):
    red, warn = task_rules.goal_detours({"id": "t", "goal": goal})
    assert (len(red), len(warn)) == ((n, 0) if n >= 0 else (0, 1))


@pytest.mark.parametrize("goal,golden,n", [
    ("Set the disposition that fits this denial and submit.", [{"select": "Disposition", "option": "Write off"}], 1),
    ("Set the disposition to write off and submit.", [{"select": "Disposition", "option": "Write off"}], 0),
    ("Set the disposition to WRITE  OFF.", [{"select": "Disposition", "option": "Write off"}], 0),
    ("Pick the right payer.", [{"click": "Payer"}, {"click": "Aetna", "role": "option"}], 0),
    ("Choose both.", [{"select": "A", "option": "x1"}, {"select": "B", "option": "y2"}], 2),
])
def test_hidden_choices_native_select_option_not_in_goal(goal, golden, n):
    assert len(task_rules.hidden_choices({"id": "t", "goal": goal, "golden": golden})) == n
    # a walk that found the step on an in-page list (not native) lets the agent make the choice it shows
    assert task_rules.hidden_choices({"id": "t", "goal": goal, "golden": golden}, native=set()) == []
    assert len(task_rules.hidden_choices({"id": "t", "goal": goal, "golden": golden},
                                          native=set(range(1, len(golden) + 1)))) == n


@pytest.mark.parametrize("runs,said", [
    ([["a", "b"], ["b", "a"]], True),      # the same REDs, any order
    ([["a"], ["a", "b"]], False),          # a new RED
    ([[], []], False),                     # GREEN twice
    ([["a"]], False),                      # first run
])
def test_same_reds_as_last_run_say_stop_rerunning(tmp_path, runs, said):
    """The same REDs twice in a row get one next: line, nothing else."""
    notes = [task_rules.repeat_note(tmp_path, r) for r in runs]
    assert bool(notes[-1]) is said and not any(notes[:-1])
    assert not said or "UNVERIFIED" in notes[-1]


# ---------------------------------------------------------------- skipped-step runs
_S0 = {"items": [{"id": "A", "to": None, "status": "open"}], "log": [], "ui": {"tab": "list"}}


# ---------------------------------------------------------------- a click that only records a view


