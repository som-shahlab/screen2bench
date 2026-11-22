"""When the second golden replay misses a field a golden step writes and so fails an eval the first
passes, V10 stays RED whatever a third replay shows; the third replay only counts how often the step did not land. An
eval that fails only because it reads a generated id or timestamp keeps the message that says so and blames no step."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_clean_dynamic import Log, jm, project, q, small, verdicts, wg  # noqa: E402
from zoo_dynamic_app import make_server, url  # noqa: E402

STEPS = [{'click': 'Open', 'nth': 4}, {'fill': 'Zip', 'text': '4455'}, {'click': 'Save'}]


def v10(task, **srv):
    s = make_server(**srv)
    try:
        with tempfile.TemporaryDirectory(prefix='v10-') as d:
            rows = wg.check_counterexamples(project(Path(d), [task], [url(s)]), [task], Log())
    finally:
        s.shutdown()
    assert verdicts(rows).get((task['id'], 'V2')) == 'GREEN', rows
    got = [r for r in rows if r['check'] == 'V10']
    assert len(got) == 1, got
    return got[0]


@pytest.mark.parametrize('drop,n', [(frozenset({2}), 1), (frozenset({2, 3}), 2)])
def test_a_save_the_app_drops_now_and_then_stays_red(drop, n):
    """Saves are counted across walks: walk 1 lands, walk 2 is dropped, walk 3 lands (drop {2}) or is dropped too."""
    t = small('v10-drop', STEPS, [jm(q('A5', 'zip'), '4455')], 'Set order A5 zip to "4455" and save.')
    r = v10(t, drop=drop)
    assert r['verdict'] == 'RED', r
    assert f'step 3 ' in r['msg'] and f'did not land in {n} of 3 golden walks' in r['msg'], r['msg']
    assert 'zip' in r['msg'] and 'two of three' not in r['msg'], r['msg']


def test_an_eval_on_a_generated_id_keeps_its_message_and_blames_no_step():
    """Each save sets rev_id from a counter: walk 1 writes r-1, walk 2 r-2, so the eval holds on the first only."""
    t = small('v10-rev', STEPS, [jm(q('A5', 'rev_id'), 'r-1')], 'Set order A5 zip to "4455" and save.')
    r = v10(t, rev=True)
    assert r['verdict'] == 'RED', r
    assert 'compare something the task decides' in r['msg'], r['msg']
    assert 'did not land' not in r['msg'] and 'step 3' not in r['msg'], r['msg']


DOS, PAYER = ('service_date',), ('payer_id',)
WRITE2 = [{'fill': 'Date', 'text': '2026-01-02'}, {'fill': 'Payer', 'text': 'P7'}, {'click': 'Save'}]


def flat(tid, steps, evals):
    return {'id': tid, 'goal': 'g', 'start': '/', 'seed': 0, 'golden': steps,
            'evals': [{'type': 'jmespath', 'query': qq, 'expected_value': v, 'description': d} for d, qq, v in evals]}


def walk(c_final=None, error=None):
    from types import SimpleNamespace
    return SimpleNamespace(error=error, res=None if c_final is None else {'final_state': c_final})


def p1():
    t = flat('v10c-p1', WRITE2, [('dos', 'service_date', '2026-01-02'), ('payer', 'payer_id', 'P7')])
    fl = {'service_date': '', 'payer_id': ''}
    fin = {'service_date': '2026-01-02', 'payer_id': 'P7'}
    snaps = [fl, fl, fin]
    ev = wg.evaluate(t, fin)
    return t, fl, fin, snaps, ev, wg._replay_diff(t, fl, fin, dict(fl), ev, snaps)


def test_a_dropped_write_to_a_date_or_id_named_field_blames_the_step_that_writes_it():
    """Walk 2 ends at the reset value; the fields are named like a timestamp and an id but the task decides them."""
    t, fl, fin, snaps, ev, s = p1()
    assert sorted(s['missing']) == [PAYER, DOS] and sorted(s['land']) == [PAYER, DOS] and s['k'] == 3, s
    assert set(s['hard']) >= {DOS, PAYER} and s['lost'] == ['dos', 'payer'], s
    msg = wg._v10_third(t, s, walk(fin), fl, fin, ev, snaps)
    assert 'step 3 ' in msg and 'did not land in 1 of 3' in msg, msg
    assert 'timestamp or generated id' not in msg and 'compare something the task decides' not in msg, msg


def test_a_date_written_in_both_walks_with_different_values_stays_volatile():
    t = flat('v10c-vol', WRITE2[:1] + WRITE2[2:], [('dos', 'service_date', '2026-01-02T10:00')])
    fl, fin, fin2 = {'service_date': ''}, {'service_date': '2026-01-02T10:00'}, {'service_date': '2026-01-02T10:01'}
    s = wg._replay_diff(t, fl, fin, fin2, wg.evaluate(t, fin), [fl, fin])
    assert s['missing'] == [] and s['hard'] == [] and s['k'] is None and s['lost'] == ['dos'], s
    verdict, msg = wg._v10_msg(t, s, fl, [fl, fin])
    assert verdict == 'RED' and 'timestamp or generated id' in msg and 'did not land' not in msg, msg


def test_the_step_blamed_is_the_one_that_writes_what_the_lost_eval_reads():
    """A is graded and written at step 1; b is an ungraded random value written at step 2."""
    t = flat('v10c-ab', [{'fill': 'A', 'text': '1'}, {'click': 'Roll'}], [('a', 'a', 1)])
    fl, fin = {'a': '', 'b': ''}, {'a': 1, 'b': 2}
    snaps = [{'a': 1, 'b': ''}, fin]
    ev = wg.evaluate(t, fin)
    s = wg._replay_diff(t, fl, fin, {'a': '', 'b': 3}, ev, snaps)
    assert s['land'] == [('a',)] and s['k'] == 1, s
    msg = wg._v10_third(t, s, walk(fin), fl, fin, ev, snaps)
    assert 'step 1 ' in msg and 'step 2' not in msg, msg


def test_a_value_written_differently_in_each_walk_is_not_called_a_step_that_did_not_land():
    """A generated confirmation number the eval reads, a clock-text field and a list the walks order differently."""
    t = flat('v10c-conf', [{'click': 'Submit'}], [('conf', 'conf', 'CNF-0001')])
    fl = {'conf': '', 'last_saved': '', 'tags': []}
    fin = {'conf': 'CNF-0001', 'last_saved': '1:58 PM', 'tags': [1, 2]}
    fin2 = {'conf': 'CNF-0002', 'last_saved': '1:59 PM', 'tags': [2, 1]}
    s = wg._replay_diff(t, fl, fin, fin2, wg.evaluate(t, fin), [fin])
    assert s['missing'] == [] and s['k'] is None and s['lost'] == ['conf'], s
    verdict, msg = wg._v10_msg(t, s, fl, [fin])
    assert verdict == 'RED' and 'did not land' not in msg and 'missing' not in msg, msg
    assert 'the value differs between walks' in msg and 'compare something the task decides, or make the app write the same value' in msg, msg
    assert 'timestamp or generated id' not in msg, msg


def test_two_walks_that_agree_but_for_a_timestamp_are_green():
    t = flat('v10c-ok', [{'click': 'Save'}], [('zip', 'zip', '9')])
    fl, fin, fin2 = {'zip': '', 'saved_at': None}, {'zip': '9', 'saved_at': '1.0'}, {'zip': '9', 'saved_at': '2.0'}
    s = wg._replay_diff(t, fl, fin, fin2, wg.evaluate(t, fin), [fin])
    assert wg._v10_msg(t, s, fl, [fin])[0] == 'GREEN', s


@pytest.mark.parametrize('third,has,lacks', [
    (walk(error='stalled'), ['did not finish', 'stalled'], ['of 3 golden walks', 'rerun the check once']),
    (walk(None), ['did not finish', 'returned no end state'], ['rerun the check once']),
    (walk('fin'), ['did not land in 1 of 3', 'rerun the check once; if it passes twice, it was this host'], ['ends differently']),
    (walk('fin+note'), ['did not land in 1 of 3', 'the third walk passes every eval but ends differently at', 'note'], ['rerun the check once']),
    (walk('floor'), ['did not land in 2 of 3'], ['rerun the check once', 'ends differently']),
])
def test_the_third_walk_counts_and_says_when_to_rerun(third, has, lacks):
    t, fl, fin, snaps, ev, s = p1()
    if third.res is not None:
        third.res['final_state'] = {'fin': fin, 'fin+note': dict(fin, note='x'), 'floor': dict(fl)}[third.res['final_state']]
    msg = wg._v10_third(t, s, third, fl, fin, ev, snaps)
    assert all(h in msg for h in has) and not any(x in msg for x in lacks), msg


def test_every_third_walk_is_submitted_before_any_is_waited_on(monkeypatch):
    """Two tasks whose second walk drops the save (one worker: walks run t1, t1 again, t2, t2 again)."""
    seen = []
    sub, wait = wg._Pool.submit, wg._Pool.wait
    monkeypatch.setattr(wg._Pool, 'submit', lambda self, job, key=(0,): seen.append(('submit', job.label)) or sub(self, job, key))
    monkeypatch.setattr(wg._Pool, 'wait', lambda self, job: seen.append(('wait', job.label)) or wait(self, job))
    tasks = [small(f'v10-two-{i}', STEPS, [jm(q('A5', 'zip'), '4455')], 'Set order A5 zip to "4455" and save.') for i in (1, 2)]
    s = make_server(drop=frozenset({2, 4}))
    try:
        with tempfile.TemporaryDirectory(prefix='v10-') as d:
            rows = wg.check_counterexamples(project(Path(d), tasks, [url(s)]), tasks, Log())
    finally:
        s.shutdown()
    assert [r['verdict'] for r in rows if r['check'] == 'V10'] == ['RED', 'RED'], rows
    third = [i for i, (_, label) in enumerate(seen) if label == 'golden, third walk']
    assert len(third) == 4, seen
    assert [seen[i][0] for i in third] == ['submit', 'submit', 'wait', 'wait'], seen


def test_a_stamp_only_one_walk_has_and_no_eval_reads_stays_green():
    # a timer or debounce stamp that fired before walk 1 read its end state but not before walk 2's is
    # missing on walk 2; no eval reads it and none is lost, so it is no dropped write and must not hold the build
    t = flat('v10c-stamp', [{'click': 'Save'}], [('zip', 'zip', '9')])
    fl, fin, fin2 = {'zip': '', 'saved_at': ''}, {'zip': '9', 'saved_at': '12:00'}, {'zip': '9', 'saved_at': ''}
    s = wg._replay_diff(t, fl, fin, fin2, wg.evaluate(t, fin), [fl, fin])
    assert wg._v10_msg(t, s, fl, [fl, fin])[0] == 'GREEN', s


def test_an_eval_joining_two_dropped_date_and_id_writes_blames_the_step():
    # putting back either dropped field alone reads the same, so the pair must count together
    t = flat('v10c-join', WRITE2, [('both', 'service_date && payer_id', 'P7')])
    fl = {'service_date': '', 'payer_id': ''}
    fin = {'service_date': '2026-01-02', 'payer_id': 'P7'}
    snaps = [{'service_date': '2026-01-02', 'payer_id': ''}, fin, fin]
    s = wg._replay_diff(t, fl, fin, dict(fl), wg.evaluate(t, fin), snaps)
    assert sorted(s['land']) == sorted([DOS, PAYER]), s
    verdict, msg = wg._v10_msg(t, s, fl, snaps)
    assert verdict == 'RED' and 'did not land' in msg and 'generated id' not in msg, msg
