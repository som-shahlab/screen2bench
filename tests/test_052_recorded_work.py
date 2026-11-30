"""0.52 T1-2/T1-3: an attach step the recording shows becomes a draft step, and a created task that drops it is RED
(V15b); fewer fields than the recording fills is a WARN. The waiver lives in clone/private (never shipped)."""
import sys

import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "bench-clone" / "skills"
sys.path.insert(0, str(ROOT / "clone-from-videos" / "scripts"))
sys.path.insert(0, str(ROOT / "validate-benchmark" / "scripts"))
import draft_tasks as dt  # noqa: E402
import task_rules as tr  # noqa: E402

STEPS = """# Flow A (workflow recording): its steps in order
1. t=0s · Worklist · - · starts on Worklist
2. t=3s · Form · - · opened Form
3. t=5s · Form · Code · Code got a code
4. t=7s · Form · Reason · Reason got the option or text 'Routine'
5. t=8s · Form · Search · Search got a name
6. t=9s · Form · - · a dialog or panel appeared 'Attach Document'
7. t=12s · Form · - · a dialog or panel closed
"""


def proj(tmp_path, steps=STEPS):
    d = tmp_path / "clone" / "private" / "steps"
    d.mkdir(parents=True)
    (d / "Flow A.md").write_text(steps)
    return tmp_path


def task(golden, sbs=()):
    return {"id": "wf-flow-a-1", "golden": golden, "step_by_step": list(sbs)}


FILLED = [{"fill": "#code", "text": "x"}, {"select": "#reason", "option": "Routine"}]


def test_draft_turns_an_attach_dialog_into_an_attach_step_with_an_eval_stub():
    _, _, steps = dt.parse(STEPS)
    g, ev, text = dt.action(steps[5], "Form")
    assert "attaches the document" in g["todo"] and ev and "attached" in ev["query"] and "attach" in text
    g2, ev2, _ = dt.action(dict(steps[5], what="a dialog or panel appeared 'Edit Note'"), "Form")
    assert "attaches" not in g2["todo"] and ev2 is None   # any other dialog: unchanged


def test_task_that_drops_the_recorded_attach_is_red(tmp_path):
    root = proj(tmp_path)
    out = tr.recorded_work(root, [task(FILLED + [{"click": "text=Save"}])], set())
    assert [v for _, v, _ in out] == ["RED"] and "attach" in out[0][2]


def test_attach_step_or_line_clears_it_and_query_box_is_not_a_field(tmp_path):
    root = proj(tmp_path)
    assert tr.recorded_work(root, [task(FILLED + [{"click": "button:has-text('Attach')"}])], set()) == []
    assert tr.recorded_work(root, [task(FILLED + [{"click": "#b1"}], ["Upload the referral letter."])], set()) == []


def test_waiver_needs_a_reason_and_names_the_task(tmp_path):
    root = proj(tmp_path)
    w = root / tr.NOT_IN_TASK
    w.write_text("wf-flow-a-1: attach: no\n")                       # too short: still RED
    assert [v for _, v, _ in tr.recorded_work(root, [task(FILLED)], set())] == ["RED"]
    w.write_text("wf-flow-a-2: attach: the clone has no attach control\n")   # another task: still RED
    assert [v for _, v, _ in tr.recorded_work(root, [task(FILLED)], set())] == ["RED"]
    w.write_text("wf-flow-a-1: attach: the clone has no attach control\n")
    assert tr.recorded_work(root, [task(FILLED)], set()) == []


def test_fewer_fields_than_recorded_is_warn_never_red_and_ports_are_skipped(tmp_path):
    root = proj(tmp_path)
    out = tr.recorded_work(root, [task([{"fill": "#code", "text": "x"}, {"click": "text=Attach"}])], set())
    assert [v for _, v, _ in out] == ["WARN"] and "1 field" in out[0][2] and "2 labelled" in out[0][2]
    assert tr.recorded_work(root, [task([])], {"wf-flow-a-1"}) == []


def test_no_attach_in_the_recording_no_red(tmp_path):
    root = proj(tmp_path, STEPS.replace("'Attach Document'", "'Edit Note'"))
    assert tr.recorded_work(root, [task(FILLED)], set()) == []


def test_only_the_click_target_typed_text_or_line_counts_as_attaching(tmp_path):
    root = proj(tmp_path)
    out = tr.recorded_work(root, [task(FILLED + [{"click": "#b1", "name": "attachments tab"}])], set())
    assert [v for _, v, _ in out] == ["RED"] and "3 or more words" in out[0][2]


def test_a_longer_workflow_stub_owns_its_tasks(tmp_path):
    root = proj(tmp_path)
    (root / "clone" / "private" / "steps" / "Flow A 2.md").write_text(STEPS.replace("'Attach Document'", "'Edit Note'"))
    other = dict(task(FILLED), id="wf-flow-a-2-1")   # belongs to Flow A 2 (no attach), not to Flow A
    assert tr.recorded_work(root, [other], set()) == []
    assert [v for _, v, _ in tr.recorded_work(root, [task(FILLED)], set())] == ["RED"]


def test_one_attach_vocabulary():
    assert dt.ATTACH.pattern == tr._ATTACH.pattern


@pytest.mark.parametrize("click,verdict", [
    ("#attachments-tab", ["RED"]), (".upload-area", ["RED"]), ("[data-attach]", ["RED"]),
    ("text=Attach", []), ("button:has-text('Upload')", []),
])
def test_a_bare_selector_names_no_attach(tmp_path, click, verdict):
    root = proj(tmp_path)
    assert [v for _, v, _ in tr.recorded_work(root, [task(FILLED + [{"click": click}])], set())] == verdict
