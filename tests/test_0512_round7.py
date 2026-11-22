"""0.51.2: a radio's drop anchors only on the field's choose line; a later line that only
names the field word ("Save decision", "send the decision") is no anchor, so the drop starts at the task's start (J1-J3).
A written step_by_step line with the provenance of the replaced draft's choose line is that choice's line: it
anchors the drop and never ends it or lists a click (H6, H7). Synthetic labels only."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_051_s3_golden_names import _draft, _packets, _stub  # noqa: E402

# the eval compares a code, the draft recorded "Deny" in Decision, the live radio reads "Denied"
CODE = [{"type": "jmespath", "query": "requests[0].decision", "expected_value": "denied_nmn"}]
SCREENS = {"s001": ["Worklist", "Open request"],
           "s002": ["Decision", "Denied", "Approve", "Attach note", "Send to payer", "Decision letter",
                    "Save decision"]}
O, DN, AT, SE, DL, SD = ({"click": x} for x in ["Open request", "Denied", "Attach note", "Send to payer",
                                                "Decision letter", "Save decision"])
OPEN, CH = "On s001: open s002.", "On s002: choose 'Deny' in Decision."
CLICK_AT, CLICK_SE = "On s002: click Attach note.", "On s002: click Send to payer."
HEAD = "## Golden steps that act on or leave your screens"
# name: (golden, step_by_step, its provenance or None, seams the s002 brief must list)
CASES = {
    "J1": ([O, DN, AT, SD], [OPEN, "On s002: mark the request denied.", CLICK_AT, "On s002: click Save decision."],
           None, [AT, SD]),
    "J2": ([O, DN, AT, DL, SE], [OPEN, "On s002: mark it as denied.", CLICK_AT, "On s002: click Decision letter.",
                                 CLICK_SE], None, [AT, SE]),
    "J3": ([O, DN, AT, SE], [OPEN, CLICK_AT, "On s002: send the decision to the payer.", CLICK_SE], None, [AT, SE]),
    # the draft's choose line is recorded step 7; the written line from it names the live option in click form
    "H6": ([O, DN, AT, SE], [OPEN, "On s002: click Denied.", CLICK_AT, CLICK_SE], [5, 7, 8, 9], [AT, SE]),
    "H7": ([O, AT, DN, SE], [OPEN, CLICK_AT, "On s002: click Denied.", CLICK_SE], [5, 6, 7, 9], [AT, SE]),
}


def _brief(tmp_path, golden, sbs, prov, unit):
    import fanout
    task = {"id": "visit-1", "workflow": "wf-visit", "start": "/", "golden": golden, "step_by_step": sbs,
            "evals": CODE}
    if prov:
        task["provenance"] = prov
    types = _packets(tmp_path, SCREENS, [task])
    _draft(tmp_path, "wf-visit.json", {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO", "golden": golden,
                                       "step_by_step": [OPEN, CH], "provenance": [5, 7],
                                       "evals": [_stub("Decision", "Deny")]})
    raw = fanout.brief(tmp_path, "u-pa", [unit], types, {}, {"s001": "/", "s002": "/pa"}, 9101, False)
    return raw.split(HEAD, 1)[1].split("\n## ")[0] if HEAD in raw else ""


@pytest.mark.parametrize("name", list(CASES))
def test_the_live_option_of_a_carried_radio_never_shows_and_the_seams_named_in_click_form_stay(tmp_path, name):
    golden, sbs, prov, seams = CASES[name]
    body = _brief(tmp_path, golden, sbs, prov, "T1")
    assert '"Denied"' not in body, body
    for s in seams:
        assert f'- click "{s["click"]}" (visit-1 step {golden.index(s) + 1})' in body, body


@pytest.mark.parametrize("name", ["H6", "H7"])
def test_the_line_written_from_the_draft_choose_line_anchors_the_drop_so_the_list_screen_keeps_its_seam(tmp_path,
                                                                                                         name):
    """H6/H7: the choice's line is the one carrying the draft choose line's provenance, so the drop starts after the
    step the line before it names (here in click form), and the list screen's brief keeps Open request."""
    golden, sbs, prov, _ = CASES[name]
    sbs = ["On s001: click Open request."] + sbs[1:]
    assert '- click "Open request" (visit-1 step 1)' in _brief(tmp_path, golden, sbs, prov, "T0")
