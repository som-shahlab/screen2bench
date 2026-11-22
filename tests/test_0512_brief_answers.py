"""0.51.2: a screen unit's brief never names the option a task picks, for written tasks as well as drafts.
The answer filter and the choice-click rule run for every task, and a draft replaced by a written task of its
workflow (moved, or a task unit's <key>-1.json) hands its recorded choices to it, so an eval comparing a stored code
rather than the option's label still keeps the option out. The clicks after a choice-field click are the
choice's up to one a non-choice step_by_step line names. Each answer source and the workflow key are pinned.
A stub's trace_step number never enters the answers. Synthetic packets only; asserts never print brief text
beyond the fixture's own words."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_051_s3_golden_names import _draft, _packets, _section, _stub  # noqa: E402
from test_051_fanout_shell import proj, run  # noqa: E402,F401  (proj: fixture)

ROUTES = {"s001": "/", "s002": "/pa"}
SBS = ["On s001: open s002.", "On s002: choose 'Deny' in Decision.", "On s002: submit."]
GOLDEN = [{"click": "Open request"}, {"click": "Decision"}, {"click": "Deny"}, {"click": "Submit"}]
CODE_EVAL = [{"type": "jmespath", "query": "requests[0].decision", "expected_value": "denied_nmn"}]  # a code, not a label


def _brief(root, screens, tasks=()):
    import fanout
    types = _packets(root, screens, list(tasks))
    return _section(fanout.brief(root, "u-pa", ["T1"], types, {}, ROUTES, 9101, False))


S = {"s001": ["Worklist", "Open request"], "s002": ["Decision", "Deny", "Approve", "Submit"]}


@pytest.mark.parametrize("task,draft", [
    ({"id": "wf-visit", "workflow": "wf-visit"}, False),   # the draft moved to clone/tasks/
    ({"id": "visit-1", "workflow": "wf-visit"}, True),     # a task unit's <key>-1.json, the draft still in drafts/
])
def test_a_written_tasks_option_stays_out_when_its_eval_compares_a_code(tmp_path, task, draft):
    t = dict(task, start="/", golden=GOLDEN, step_by_step=SBS, evals=CODE_EVAL)
    if draft:
        _draft(tmp_path, "wf-visit.json", {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO",
                                           "golden": GOLDEN, "step_by_step": SBS, "evals": [_stub("Decision", "Deny")]})
    body = _brief(tmp_path, S, [t])
    assert '"Deny"' not in body and f'- click "Submit" ({task["id"]} step 4)' in body, body


def test_a_task_units_file_without_the_choice_line_gets_the_drafts_choices(tmp_path):
    # the task unit rewrote step_by_step without the choose line; the draft it replaced still records the choice
    t = {"id": "visit-1", "workflow": "visit", "start": "/", "golden": GOLDEN, "evals": CODE_EVAL,
         "step_by_step": ["On s001: open s002.", "On s002: decide.", "On s002: submit."]}
    _draft(tmp_path, "wf-visit.json", {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO", "golden": GOLDEN,
                                       "step_by_step": SBS, "evals": [_stub("Decision", "Deny")]})
    body = _brief(tmp_path, S, [t])
    assert '"Deny"' not in body and '- click "Submit" (visit-1 step 4)' in body, body


def test_an_option_after_a_show_more_click_in_other_wording_stays_out(tmp_path):
    # the option is not the very next click and its live wording differs from the recorded one
    golden = [{"click": "Open request"}, {"click": "Decision"}, {"click": "Show more"},
              {"click": "Not medically necessary"}, {"click": "Submit"}]
    _draft(tmp_path, "wf-visit.json", {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO", "golden": golden,
                                       "step_by_step": SBS, "evals": [_stub("Decision", "Denial")]})
    s = {"s001": S["s001"], "s002": ["Decision", "Show more", "Not medically necessary", "Submit"]}
    body = _brief(tmp_path, s)
    assert "medically" not in body and "Show more" not in body and '- click "Submit" (draft wf-visit step 5)' in body, body


@pytest.mark.parametrize("source", ["why", "placeholder", "select"])
def test_each_answer_source_alone_keeps_the_option_out(tmp_path, source):
    bare = [{"click": "Open request"}, {"click": "Deny"}, {"click": "Submit"}]   # no field click: no choice-click rule
    if source == "why":
        golden, ev = bare, [_stub("Decision", "Deny")]
    elif source == "placeholder":
        golden, ev = bare + [{"todo": "x", "hint": "choose", "field": "Decision", "option": "Deny"}], []
    else:
        golden, ev = [{"click": "Open request"}, {"select": "Decision", "option": "Deny"}, {"click": "Deny"},
                      {"click": "Submit"}], []
    _draft(tmp_path, "wf-visit.json", {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO", "golden": golden,
                                       "step_by_step": ["On s001: open s002.", "On s002: submit."], "evals": ev})
    body = _brief(tmp_path, S)
    assert '"Deny"' not in body and "Submit" in body, body


@pytest.mark.parametrize("wf", ["visit", "Visit_Flow", "WF-Visit-Flow"])
def test_the_workflow_key_matches_a_raw_name_and_its_draft_slug(tmp_path, wf):
    draft_wf = "wf-visit" if wf == "visit" else "wf-visit-flow"
    t = {"id": "visit-1", "workflow": wf, "start": "/pa", "golden": [{"click": "Decision"}, {"click": "Submit"}]}
    _draft(tmp_path, f"{draft_wf}.json", {"id": draft_wf, "workflow": draft_wf, "start": "TODO",
                                          "golden": [{"click": "Decision"}, {"click": "Submit"}]})
    body = _brief(tmp_path, {"s001": ["Worklist"], "s002": ["Decision", "Submit"]}, [t])
    assert "visit-1 step 2" in body and "draft" not in body, body


def test_a_stub_trace_step_number_never_drops_a_number_named_click(tmp_path):
    # the stub's trace_step 3 is bookkeeping, not an answer; a pagination click named 3 stays
    golden = [{"click": "Open request"}, {"click": "3"}, {"click": "Submit"}]
    _draft(tmp_path, "wf-visit.json", {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO", "golden": golden,
                                       "step_by_step": ["On s001: open s002.", "On s002: page 3.", "On s002: submit."],
                                       "evals": [_stub("Decision", "Deny")]})
    body = _brief(tmp_path, {"s001": S["s001"], "s002": ["3", "Submit"]})
    assert '- click "3" (draft wf-visit step 2)' in body, body


def test_the_shell_brief_lists_the_frame_the_survey_hold_waits_on(proj, capsys):
    """the survey hold takes each workflow type's full-size frame from brief/<type>.md
    (look_guard.type_frames) and the shell brief took it from packets/index.json; here the two differ, and the brief
    must list the hold's frame, so build-shell's Reads clear the hold."""
    import look_guard
    r = proj
    other = r / "clone" / "frames" / "v1" / "v1_t1999.jpg"   # a later key frame of s001, first in its brief file
    other.write_bytes(b"jpg")
    (r / "clone" / "private" / "brief" / "T01.md").write_text(
        "# T01: one screen type, 1 recorded screen(s): s001\n### s001 · key frames v1/v1_t1999, v1/v1_t1000\n")
    run(r, capsys)
    b = (r / "clone" / "private" / "fanout" / "build-shell.md").read_text()
    assert f"  - T01: {other}" in b and f"  - T01: {r / 'clone/frames/v1/v1_t1000.jpg'}" not in b
    assert other in look_guard.gate_paths(r)
