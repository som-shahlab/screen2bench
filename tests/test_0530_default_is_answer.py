"""0.53.0 (O17): a decision control whose reset value already is the answer lets a run that never chooses pass the
decision eval. V5 replays the golden with each step left out; a decision step whose left-out replay ends in the
golden end state used to count as 'equivalent' and pass silently. default_is_answer makes it RED."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "validate-benchmark" / "scripts"))
sys.dont_write_bytecode = True
import walk_golden as wg  # noqa: E402

TASK = {"id": "t", "evals": [
    {"type": "jmespath", "query": "case.decision", "expected_value": "approve", "points": 3, "description": "decision"},
    {"type": "jmespath", "query": "case.note", "expected_value": "x", "points": 1, "description": "note"}]}
SELECT = {"select": "Decision", "option": "Approve"}
RADIO = {"click": "Approve"}
SUBMIT = {"click": "Submit"}


@pytest.mark.parametrize("golden,info,drops,reds", [
    ([SELECT, SUBMIT], [{}, {}], {0: "same", 1: "differs"}, 1),                   # select default == answer: RED
    ([RADIO, SUBMIT], [{"choices": [{"click": "Deny"}]}, {}], {0: "same"}, 1),     # radio default == answer: RED
    ([SELECT, SUBMIT], [{}, {}], {0: "differs"}, 0),                               # the choice changes state: fine
    ([SELECT, SUBMIT], [{}, {}], {0: "skip"}, 0),                                  # not run: no claim
    ([{"select": "Priority", "option": "Normal"}, SUBMIT], [{}, {}], {0: "same"}, 0),  # no-op on a non-answer value
    ([SUBMIT], [{}], {0: "same"}, 0),                                              # a plain click (no choices)
    ([{"select": "Decision", "option": "Approved"}], [{}], {0: "same"}, 1),        # label vs stored value form
    ([{"select": "Decision", "option": "App"}], [{}], {0: "same"}, 0),             # too short to call a prefix
])
def test_default_is_answer(golden, info, drops, reds):
    assert len(wg.default_is_answer(TASK, golden, info, drops)) == reds


def test_flag_and_no_decision_tasks_are_left_alone():
    flag = {"id": "f", "evals": [{"type": "jmespath", "query": "case.approved", "expected_value": True, "points": 3,
                                  "description": "d"}]}
    none = {"id": "n", "evals": [{"type": "jmespath", "query": "case.note", "expected_value": "x", "points": 1}]}
    for t in (flag, none):
        assert wg.default_is_answer(t, [SELECT], [{}], {0: "same"}) == []


def test_wired_into_the_v5_judging_loop():
    src = Path(wg.__file__).read_text()
    assert "found['V5'] += [('RED', m) for m in default_is_answer(t, golden, L['info'], drops)]" in src


# ---------------------------------------------------------------- fire test on the real replay (zoo app, browser)

def _zoo_task(tid, option, answer):
    rid = 'A2'
    q = f"orders[?id=='{rid}'] | [0]"
    return {'id': tid, 'goal': f'Open order {rid}, set the note to "Check {tid}", set the priority the case calls for, and save.',
            'golden': [{'click': 'Open', 'nth': 1}, {'fill': 'Note', 'text': f'Check {tid}'},
                       {'select': 'Priority', 'option': option}, {'click': 'Save'}, {'click': 'Back'}],
            'evals': [{'type': 'jmespath', 'query': f"{q}.note", 'expected_value': f'Check {tid}', 'points': 1, 'description': 'note'},
                      {'type': 'jmespath', 'query': f"({q}.saved_at != `null`) && ({q}.priority == '{answer}')", 'expected_value': True,
                       'points': 3, 'description': 'decision'}]}


def test_the_real_replay_fires_on_a_default_answer_and_not_on_a_chosen_one():
    """The decision eval fails on the reset state (saved_at is null), so V3 is GREEN; only leaving out the select step
    shows that the control's reset value ('normal') already is the answer."""
    import tempfile
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_clean_dynamic import Log, project, verdicts  # noqa: PLC0415
    from zoo_dynamic_app import make_server, url  # noqa: PLC0415
    bad, good = _zoo_task('dflt', 'Normal', 'normal'), _zoo_task('chosen', 'High', 'high')
    srv = make_server()
    try:
        with tempfile.TemporaryDirectory(prefix='o17-') as d:
            rows = wg.check_counterexamples(project(Path(d), [bad, good], [url(srv)], auto=True), [bad, good], Log())
    finally:
        srv.shutdown()
    v5 = lambda t: [r for r in rows if r['task'] == t and r['check'] == 'V5']  # noqa: E731
    assert verdicts(rows).get(('dflt', 'V3')) == 'GREEN', [r for r in rows if r['task'] == 'dflt']
    assert any(r['verdict'] == 'RED' and 'already holds the answer' in r['msg'] for r in v5('dflt')), v5('dflt')
    assert not any('already holds the answer' in r['msg'] for r in v5('chosen')), v5('chosen')
