"""A saved counterexample is a run: its golden steps replay and the evals read that end state (a file
with no final_state was scored on {} before, so every correct alternate run was RED and every wrong one GREEN unchecked).
The case/spacing variant (V7) and length (V19) are WARN rows that never hold a build. An unread reply that every task's
golden meets is one environment-wide V18 row, which parks nothing."""
import json
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_clean_dynamic import DEFECT, Log, project, verdicts  # noqa: E402
from zoo_dynamic_app import make_server, url  # noqa: E402

import check_tasks as ct  # noqa: E402
import walk_golden as wg  # noqa: E402

V4T, V7T = DEFECT['v4'], DEFECT['v7']
RIGHT = [{'click': 'Open', 'nth': 0}, {'fill': 'Phone', 'text': '555-0177'}, {'fill': 'Contact', 'text': 'Rae Sun'},
         {'click': 'Save'}]                                   # the same task done in another order
WRONG = [{'click': 'Open', 'nth': 0}, {'fill': 'Contact', 'text': 'Rae Moon'}, {'click': 'Save'}]
CX = {
    'a-pass-order': {'golden': RIGHT, 'expect': 'pass'},      # correct, another order: V7 GREEN
    'b-pass-wrong': {'golden': WRONG, 'expect': 'pass'},      # really fails an eval: V7 RED
    'c-fail-wrong': {'golden': WRONG, 'expect': 'fail'},      # a wrong run the evals catch: V4 GREEN
    'd-fail-right': {'golden': RIGHT, 'expect': 'fail'},      # saved as wrong but every eval holds: V4 RED
    'e-broken': {'golden': [{'click': 'No Such Control'}], 'expect': 'pass'},   # cannot replay: V16 WARN
    'h-empty-state-golden': {'final_state': {}, 'golden': RIGHT, 'expect': 'fail'},   # golden wins over final_state: V4 RED
    'i-empty-state-only': {'final_state': {}, 'expect': 'fail'},   # nothing to score: V16 WARN, never a V4 GREEN
}


@pytest.fixture(scope='module')
def cx_run():
    srv = make_server()
    with tempfile.TemporaryDirectory(prefix='bar-') as d:
        root = project(Path(d), [V4T, V7T], [url(srv)], variant_budget_s=0.001)
        cxd = root / 'clone' / 'counterexamples'
        cxd.mkdir(parents=True)
        for name, cx in CX.items():
            (cxd / f'{name}.json').write_text(json.dumps({'task': V4T['id'], 'why': name, **cx}))
        for name, text in (('f-case-space', 'IVO  moss'), ('g-real-value', 'Ivo Mass')):
            golden = [dict(x) for x in V7T['golden']]
            golden[1]['text'] = text
            (cxd / f'{name}.json').write_text(json.dumps({'task': V7T['id'], 'golden': golden, 'expect': 'pass', 'why': name}))
        rows = wg.check_counterexamples(root, [V4T, V7T], Log())
    srv.shutdown()
    return rows


def _cx(rows, name):
    return [(r['check'], r['verdict']) for r in rows if f'{name}.json' in r['msg']]


@pytest.mark.parametrize('name,want', [('a-pass-order', ('V7', 'GREEN')), ('b-pass-wrong', ('V7', 'RED')),
                                       ('c-fail-wrong', ('V4', 'GREEN')), ('d-fail-right', ('V4', 'RED')),
                                       ('e-broken', ('V16', 'WARN')),
                                       ('h-empty-state-golden', ('V4', 'RED')), ('i-empty-state-only', ('V16', 'WARN'))])
def test_a_saved_counterexample_replays_its_golden_steps(cx_run, name, want):
    assert _cx(cx_run, name) == [want], [r for r in cx_run if name in r['msg']]


def test_a_counterexample_that_cannot_replay_is_not_checked(cx_run):
    (r,) = [r for r in cx_run if 'e-broken.json' in r['msg']]
    assert 'not checked' in r['msg'] and 'fix the evals' not in r['msg']


def test_a_counterexample_the_app_refuses_says_so_and_stays_a_warn(cx_run):
    (r,) = [r for r in cx_run if 'e-broken.json' in r['msg']]
    assert r['verdict'] == 'WARN' and 'the app refused step 1' in r['msg']
    assert 'if this alternative is correct, the app is wrong' in r['msg']


class _FakePool:
    def __init__(self, res, error=None):
        self.res, self.error = (res, error)

    def submit(self, job, key=None):
        job.res, job.error = (self.res, self.error)
        return job

    def wait(self, job):
        pass


@pytest.mark.parametrize('res,error', [({'ok': False, 'infra': True, 'failures': ['step 1 click: TargetClosedError']}, None),
                                       (None, 'worker died')])
def test_a_counterexample_stopped_by_a_fault_in_the_check_is_not_blamed_on_the_app(tmp_path, res, error):
    d = tmp_path / 'clone' / 'counterexamples'
    d.mkdir(parents=True)
    (d / 'cx.json').write_text(json.dumps({'task': V4T['id'], 'golden': RIGHT, 'expect': 'pass'}))
    (r,) = wg._saved_counterexamples(tmp_path, [V4T], _FakePool(res, error))
    assert (r['check'], r['verdict']) == ('V16', 'WARN') and 'not checked' in r['msg']
    assert 'app refused' not in r['msg'] and 'the app is wrong' not in r['msg'], r


@pytest.mark.parametrize('state', [{}, [], 'x', None])
def test_an_empty_or_non_object_final_state_with_no_golden_is_not_checked(tmp_path, state):
    d = tmp_path / 'clone' / 'counterexamples'
    d.mkdir(parents=True)
    (d / 'cx.json').write_text(json.dumps({'task': V4T['id'], 'final_state': state, 'expect': 'fail'}))
    (r,) = wg._saved_counterexamples(tmp_path, [V4T])
    assert (r['check'], r['verdict']) == ('V16', 'WARN') and 'not checked' in r['msg'], r


def test_the_counterexample_format_in_the_guidance_is_a_replayed_golden():
    bc = Path(__file__).resolve().parents[1] / 'bench-clone'
    checks = (bc / 'skills' / 'validate-benchmark' / 'references' / 'checks.md').read_text()
    (row,) = [ln for ln in checks.splitlines() if ln.startswith('| counterexample |')]
    assert '{task, golden, expect, why}' in row and 'final_state' not in row.split('golden')[0], row
    for p in bc.rglob('*.md'):
        assert '`task`, `final_state`' not in p.read_text(), p   # the format leads with golden steps


def test_a_counterexample_with_no_replay_worker_is_a_warn_never_a_verdict(tmp_path):
    d = tmp_path / 'clone' / 'counterexamples'
    d.mkdir(parents=True)
    (d / 'cx.json').write_text(json.dumps({'task': V4T['id'], 'golden': RIGHT, 'expect': 'pass'}))
    (d / 'cy.json').write_text(json.dumps({'task': V4T['id'], 'expect': 'fail'}))
    rows = wg._saved_counterexamples(tmp_path, [V4T])
    assert [(r['check'], r['verdict']) for r in rows] == [('V16', 'WARN')] * 2, rows
    assert all('not checked' in r['msg'] for r in rows)


def test_the_case_and_spacing_variant_is_a_warn_with_a_normalised_eval_remedy(cx_run):
    v7 = [r for r in cx_run if r['task'] == V7T['id'] and r['check'] == 'V7' and '.json' not in r['msg']]
    assert [r['verdict'] for r in v7] == ['WARN'], v7
    assert 'norm(' in v7[0]['msg'] and 'never change the value the app stores' in v7[0]['msg']
    assert 'normalize the value when the app saves' not in v7[0]['msg']
    assert verdicts(cx_run).get((V4T['id'], 'V7')) == 'RED'   # the saved correct run the evals fail stays RED


# ---------------------------------------------------------------- V19: advice, never a hold

def _short(tid='ok', n=9):
    return {'id': tid, 'goal': 'g', 'start': '/', 'max_steps': 400, 'step_by_step': ['s'],
            'golden': [{'click': f'b{i}'} for i in range(n)],
            'evals': [{'type': 'jmespath', 'query': 'a', 'expected_value': 1, 'description': 'd'}]}


def test_length_is_a_warn_row_with_no_class():
    found, _ = ct.static_findings(Path('/nonexistent'), [('ok', _short(), None)])
    v19 = [f for f in found if f['check'] == 'V19']
    assert [f['verdict'] for f in v19] == ['WARN'] and 'V19' not in ct.RED_CLASS
    assert ct.red_class('V19', v19[0]['msg']) is None


def test_a_task_that_replays_is_never_asked_to_be_rewritten_for_its_length():
    found, fit = ct.static_findings(Path('/nonexistent'), [('ok', _short(), None)])
    rows = found + [{'check': 'V2', 'verdict': 'GREEN', 'task': 'ok', 'msg': 'm'},
                    {'check': 'V16', 'verdict': 'GREEN', 'task': 'ok', 'msg': 'm'},
                    {'check': 'V7', 'verdict': 'RED', 'task': 'ok', 'msg': 'a saved correct run fails'}]
    (v19,) = [f for f in ct.length_after_replay(rows, fit, None, ct.passed_replay(rows)) if f['check'] == 'V19']
    assert v19['verdict'] == 'WARN' and 'leave it exactly as it is' in v19['msg']
    assert 'whole recorded workflow' in v19['msg'] and 'Extend it' not in v19['msg']


def test_a_task_whose_golden_replays_but_whose_variants_ran_out_of_budget_is_left_as_it_is():
    found, fit = ct.static_findings(Path('/nonexistent'), [('ok', _short(), None)])
    rows = found + [{'check': 'V2', 'verdict': 'GREEN', 'task': 'ok', 'msg': 'm'},
                    {'check': 'V16', 'verdict': 'WARN', 'task': 'ok', 'msg': 'variants ran out of budget'}]
    (v19,) = [f for f in ct.length_after_replay(rows, fit, None, ct.passed_replay(rows)) if f['check'] == 'V19']
    assert v19['verdict'] == 'WARN' and 'leave it exactly as it is' in v19['msg'] and 'Extend it' not in v19['msg']


# ---------------------------------------------------------------- V18: one app fault, one row

def test_an_unread_reply_every_task_meets_is_one_environment_wide_row():
    put = 'PUT /api/state'
    rows = wg.v18_rows({'t1': [put], 't2': [put, 'POST /api/x'], 't3': [put]})
    star = [r for r in rows if r['task'] == '*']
    assert [(r['check'], r['verdict']) for r in star] == [('V18', 'RED')] and put in star[0]['msg']
    own = {r['task']: r['verdict'] for r in rows if r['task'] != '*'}
    assert own == {'t1': 'GREEN', 't2': 'RED', 't3': 'GREEN'}
    assert put not in next(r['msg'] for r in rows if r['task'] == 't2')
    # one task, or lines not shared by every task: per-task rows as before
    assert [r['task'] for r in wg.v18_rows({'t1': [put]})] == ['t1']
    assert [r['task'] for r in wg.v18_rows({'t1': [put], 't2': ['POST /api/x'], 't3': []})] == ['t1', 't2', 't3']


def test_the_environment_wide_v18_row_is_kept_by_check_tasks_and_bar():
    row = wg.v18_rows({'t1': ['PUT /api/state'], 't2': ['PUT /api/state']})[0]
    p = ct.parse_row(row)
    assert (p['check'], p['verdict'], p['task']) == ('V18', 'RED', '*')
    assert ct._line(p).startswith('* V18: ') and ct._line(p).endswith('[' + ct.CLASS_NOTE[ct.BAR] + ']')


def test_the_environment_wide_v18_row_parks_nothing_and_is_no_shared_validity_fault(tmp_path):
    from test_051_hooks_freshness import V, _log, build_hold, git
    from test_051_hooks_freshness import project as hooks_project
    r, _ = hooks_project(tmp_path, {'a1': 'wa', 'a2': 'wa'})
    line = f"build: {git(r, 'rev-parse', 'HEAD')}"
    star = ct._line(ct.parse_row(wg.v18_rows({'a1': ['PUT /api/state'], 'a2': ['PUT /api/state']})[0]))
    _log(r, line, [f'RED {star}', f'RED a1 V5: skips step 2 and passes{V}'], ['a1', 'a2'],
         'check_tasks-20261115T100000Z-1.log')
    note, moved = build_hold._park(r, "the room's end")
    assert moved == 1 and build_hold.shared_text(r) == ''   # a1 moves for its own V5; a2 stays; '*' is no task
    assert sorted(p.name for p in (r / 'clone' / 'tasks').glob('*.json')) == ['a2.json']


PUT, POST = ('PUT /api/state', 'POST /api/x')


def _full_and_task_logs(tmp_path, star=True):
    """A full check (a1, a2, a3) whose '*' V18 row names PUT; returns (root, files)."""
    from test_051_hooks_freshness import _log, git
    from test_051_hooks_freshness import project as hooks_project
    r, _ = hooks_project(tmp_path, {'a1': 'wa', 'a2': 'wb', 'a3': 'wc'})
    line = f"build: {git(r, 'rev-parse', 'HEAD')}"
    unread = {'a1': [PUT], 'a2': [PUT], 'a3': [PUT, POST]} if star else {'a1': [], 'a2': [], 'a3': [POST]}
    rows = [('RED ' if x['verdict'] == 'RED' else 'GREEN ') + ct._line(ct.parse_row(x)) for x in wg.v18_rows(unread)]
    _log(r, line, rows, ['a1', 'a2', 'a3'], 'check_tasks-20261115T100000Z-1.log')
    return r, line


def test_a_task_run_reports_the_reply_the_full_check_found_app_wide_as_the_environment_wide_row(tmp_path):
    from test_051_hooks_freshness import build_hold
    r, _ = _full_and_task_logs(tmp_path)
    wide = build_hold.app_wide_unread(r, ['a1', 'a2', 'a3'])
    assert wide == {PUT}
    rows = wg.v18_rows({'a1': [PUT]}, app_wide=wide)   # check_tasks --task a1
    assert [(x['task'], x['verdict']) for x in rows] == [('*', 'RED'), ('a1', 'GREEN')], rows
    assert ct.red_class('V18', rows[0]['msg']) == ct.BAR
    rows = wg.v18_rows({'a3': [PUT, POST]}, app_wide=wide)   # its own reply stays its own row
    assert [(x['task'], x['verdict']) for x in rows] == [('*', 'RED'), ('a3', 'RED')]
    assert POST in rows[1]['msg'] and PUT not in rows[1]['msg'] and PUT in rows[0]['msg']
    assert [x['task'] for x in wg.v18_rows({'a1': [PUT]}, app_wide=set())] == ['a1']   # no full log: as before


def test_only_the_newest_full_check_decides_what_is_app_wide(tmp_path):
    from test_051_hooks_freshness import _log, build_hold
    r, line = _full_and_task_logs(tmp_path)
    _log(r, line, [f'RED a1 V18: the app never reads the reply of {PUT}: x'], ['a1'],
         'check_tasks-20261115T110000Z-2.log')   # a newer --task log is no full check
    assert build_hold.app_wide_unread(r, ['a1', 'a2', 'a3']) == {PUT}
    _log(r, line, ['GREEN a1 V18: m'], ['a1', 'a2', 'a3'], 'check_tasks-20261115T120000Z-3.log')   # fixed since
    assert build_hold.app_wide_unread(r, ['a1', 'a2', 'a3']) == set()
    (tmp_path / 'other').mkdir()
    r2, _ = _full_and_task_logs(tmp_path / 'other', star=False)
    assert build_hold.app_wide_unread(r2, ['a1', 'a2', 'a3']) == set()


def test_check_tasks_passes_the_app_wide_replies_to_a_task_run_only(tmp_path, monkeypatch):
    r, _ = _full_and_task_logs(tmp_path)
    got = {}

    def fake(root, tasks, log, base_url=None, walks=None, served=None, app_wide=None):
        got['app_wide'] = app_wide
        return []
    monkeypatch.setattr(wg, 'check_counterexamples', fake)
    monkeypatch.chdir(r)
    ct.main(['--task', 'a1', '--again'])
    assert got['app_wide'] == {PUT}


def test_repair_never_makes_a_task_unit_for_the_app_wide_reply(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bench-clone' / 'skills' / 'clone-from-videos' / 'scripts'))
    import fanout
    from test_051_hooks_freshness import _log
    r, line = _full_and_task_logs(tmp_path)
    put_row = ct._line(ct.parse_row(wg.v18_row('a1', [PUT])))   # an old or fallback --task log: a per-task row
    _log(r, line, [f'RED {put_row}'], ['a1'], 'check_tasks-20261115T110000Z-2.log')
    post_row = ct._line(ct.parse_row(wg.v18_row('a2', [POST])))   # a reply only a2 leaves unread is a2's own
    _log(r, line, [f'RED {post_row}'], ['a2'], 'check_tasks-20261115T110001Z-3.log')
    _, fresh, stale = fanout.failing_goldens(r, fanout.task_files_by_id(r))
    ids = sorted(it['id'] for it in fresh + stale)
    assert ids == ['a2', 'a3'], (fresh, stale)   # a3: its own POST row in the full check
    units, _ = fanout.repair_route(r, fresh + stale, fanout.task_files_by_id(r), {})
    assert not [u for u in units if u.endswith('a1') or u == 'task-*'], units


def test_v18_red_alone_still_holds_the_build_as_bar():
    rows = [ct.parse_row(r) for r in wg.v18_rows({'t1': ['PUT /api/state'], 't2': ['PUT /api/state']})]
    assert [f for f in rows if f['verdict'] == 'RED'] and ct.red_class('V18', rows[0]['msg']) == ct.BAR


def test_the_guidance_names_the_save_helper_and_the_goal_fields():
    bc = Path(__file__).resolve().parents[1] / 'bench-clone' / 'skills'
    fmt = (bc / 'clone-from-videos' / 'references' / 'formats.md').read_text()
    tasks = (bc / 'build-environment' / 'references' / 'tasks.md').read_text()
    assert "Keep the template's save helper" in fmt and 'bare\n  `fetch`' in fmt
    # c212: the goal never names a field (write-tasks property 2); a value to type must fit only one field
    assert 'the goal never names the field, screen or control' in tasks


def test_a_saved_correct_run_that_differs_only_in_case_or_spacing_is_a_warn(cx_run):
    # lead decision: the same class as the V7 variant (never holds DONE), with the same norm() remedy
    (r,) = [r for r in cx_run if 'f-case-space.json' in r['msg']]
    assert (r['check'], r['verdict']) == ('V7', 'WARN') and 'norm(' in r['msg'], r


def test_a_saved_correct_run_with_another_real_value_stays_red(cx_run):
    (r,) = [r for r in cx_run if 'g-real-value.json' in r['msg']]
    assert (r['check'], r['verdict']) == ('V7', 'RED'), r
