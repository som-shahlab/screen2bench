"""0.51.2. A radio's drop anchors on the earliest of its choose (or provenance) line and
any earlier line naming the field word: a choose line written after a click that follows the option must not move the
drop past the option. Shapes through the real fanout.brief. Synthetic labels only."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_051_s3_golden_names import _draft, _packets, _section, _stub  # noqa: E402

CODE = [{"type": "jmespath", "query": "requests[0].decision", "expected_value": "denied_nmn"}]
SCREENS = {"s001": ["Worklist", "Open request"],
           "s002": ["Decision", "Denied", "Approve", "Attach note", "Send to payer", "Decision letter",
                    "Save decision", "Show more"]}
O, DN, AT, SE, DL, SD = ({"click": x} for x in ["Open request", "Denied", "Attach note", "Send to payer",
                                                "Decision letter", "Save decision"])
CH = "On s002: choose 'Deny' in Decision."
OPEN, OPENC = "On s001: open s002.", "On s001: click Open request."
CA, CS = "On s002: click Attach note.", "On s002: click Send to payer."
PICK = "On s002: pick the decision."
DRAFT = ([OPEN, CH], [5, 7])
# name: (golden, step_by_step, provenance or None, draft (step_by_step, provenance) or None)
CASES = {
    "fieldword_then_late_choose": ([O, DN, DL, SE], [OPENC, "On s002: click Decision letter.", CH, CS], None, None),
    "pick_click_late_choose": ([O, DN, AT, SE], [OPENC, PICK, CA, CH, CS], None, None),
    "pick_click_late_choose_carried": ([O, DN, AT, SE], [OPENC, PICK, CA, CH, CS], None, DRAFT),
    "savedec_then_choose": ([O, DN, SD, AT, SE], [OPENC, "On s002: click Save decision.", CA, CH, CS], None, None),
    "shifted_pick_late": ([O, DN, AT, SE], [OPENC, PICK, CA, CS], [5, 6, 8, 7], DRAFT),
}


def _listed(tmp_path, golden, sbs, prov, dr, unit):
    import fanout
    task = {"id": "visit-1", "workflow": "wf-visit", "start": "/", "golden": golden, "step_by_step": sbs,
            "evals": CODE}
    if prov is not None:
        task["provenance"] = prov
    types = _packets(tmp_path, SCREENS, [task])
    if dr:
        d = {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO", "golden": golden, "step_by_step": dr[0],
             "evals": [_stub("Decision", "Deny")]}
        if dr[1] is not None:
            d["provenance"] = dr[1]
        _draft(tmp_path, "wf-visit.json", d)
    raw = fanout.brief(tmp_path, "u-pa", [unit], types, {}, {"s001": "/", "s002": "/pa"}, 9101, False)
    return _section(raw) if "## Golden steps that act on" in raw else ""


@pytest.mark.parametrize("unit", ["T0", "T1"])
@pytest.mark.parametrize("name", list(CASES))
def test_a_late_choose_line_never_lists_the_option(tmp_path, name, unit):
    body = _listed(tmp_path, *CASES[name], unit)
    assert '"Denied"' not in body and '"Approve"' not in body, body
