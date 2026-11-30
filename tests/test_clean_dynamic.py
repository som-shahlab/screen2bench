"""U3a dynamic task checks on a zoo app (stdlib http.server, JSON state): each planted defect is RED on its own check,
clean 25-action tasks are GREEN on every check, and draft material in a task file is RED before any replay."""
from __future__ import annotations

import copy
import json
import re
import shlex
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / 'bench-clone' / 'skills' / 'validate-benchmark' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import walk_golden as wg  # noqa: E402
from bench_common import Env  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from zoo_dynamic_app import IDS, make_server, url  # noqa: E402
from timing_budget import SLACK  # noqa: E402

APP = Path(__file__).resolve().with_name('zoo_dynamic_app.py')


def q(rid, field):
    return f"orders[?id=='{rid}'] | [0].{field}"


VALUES = {'note': 'Rush order {r}', 'contact': 'Kim Lee {r}', 'phone': '555-09{n}', 'city': 'Oak Bay {r}', 'zip': '9{n}12'}


def edit(rid, alive, k, pri, ship):
    vals = {f: v.format(r=rid, n=f'{k}{IDS.index(rid)}') for f, v in VALUES.items()}
    steps = [{'click': 'Open', 'nth': alive.index(rid)}]
    steps += [{'fill': f.capitalize(), 'text': vals[f]} for f in VALUES]
    steps += [{'select': 'Priority', 'option': pri}, {'click': ship}, {'click': 'Save'}, {'click': 'Back'}]
    evals = [{'type': 'jmespath', 'query': f'norm({q(rid, f)})', 'expected_value': ' '.join(v.lower().split())} for f, v in vals.items()]
    evals += [{'type': 'jmespath', 'query': q(rid, 'priority'), 'expected_value': pri.lower()},
              {'type': 'jmespath', 'query': q(rid, 'shipping'), 'expected_value': ship.lower()}]
    goal = f'For order {rid} set ' + ', '.join(f'{f} to "{v}"' for f, v in vals.items()) + f', priority {pri}, shipping {ship}, and save.'
    return steps, evals, goal


def clean_task(k, a, b, dele, appr):
    """25 golden actions: edit two orders (10 each), delete one, approve one, visit the archive."""
    alive = list(IDS)
    s1, e1, g1 = edit(a, alive, k, 'High', 'Air')
    s2, e2, g2 = edit(b, alive, k, 'Low', 'Air')
    steps = s1 + s2 + [{'click': 'Delete', 'nth': alive.index(dele)}]
    alive.remove(dele)
    steps += [{'click': 'Open', 'nth': alive.index(appr)}, {'click': 'Approve'}, {'click': 'Back'}, {'click': 'Archive'}]
    evals = e1 + e2 + [{'type': 'jmespath', 'query': f"length(orders[?id=='{dele}'])", 'expected_value': 0},
                       {'type': 'jmespath', 'query': q(appr, 'status'), 'expected_value': 'approved'},
                       # the archive visit is logged: an eval reads it, or leaving it out would pass every eval
                       {'type': 'jmespath', 'query': "contains(activity, 'viewed archive')", 'expected_value': True}]
    goal = f'{g1} {g2} Delete order {dele}. Approve order {appr}. Then review the archive.'
    assert len(steps) == 25
    return {'id': f'clean-{k}', 'goal': goal, 'start': '/', 'max_steps': 80, 'seed': 0, 'golden': steps, 'evals': evals}


CLEAN = [clean_task(1, 'A2', 'A3', 'A5', 'A1'), clean_task(2, 'A1', 'A4', 'A3', 'A2'), clean_task(3, 'A3', 'A5', 'A1', 'A4')]


def jm(query, value):
    return {'type': 'jmespath', 'query': query, 'expected_value': value}


def small(tid, steps, evals, goal):
    return {'id': tid, 'goal': goal, 'start': '/', 'max_steps': 40, 'seed': 0, 'golden': steps, 'evals': evals}


DEFECT = {
    # V4: the phone the golden types is never read
    'v4': small('d-v4', [{'click': 'Open', 'nth': 0}, {'fill': 'Contact', 'text': 'Rae Sun'}, {'fill': 'Phone', 'text': '555-0177'},
                         {'click': 'Save'}], [jm(f'norm({q("A1", "contact")})', 'rae sun')],
                'Set order A1 contact to "Rae Sun" and phone to "555-0177", then save.'),
    # V4c: "any row deleted" instead of the named row
    'v4c': small('d-v4c', [{'click': 'Delete', 'nth': 2}], [jm('length(orders)', 4)], 'Delete order A3.'),
    # V5: only the final screen is checked, so a skipped Save still passes
    'v5': small('d-v5', [{'click': 'Open', 'nth': 1}, {'fill': 'City', 'text': 'Elm Port'}, {'click': 'Save'}, {'click': 'Done'}],
                [jm('screen', 'done')], 'Set order A2 city to "Elm Port", save, and press Done.'),
    # V7: case-sensitive comparison of typed text
    'v7': small('d-v7', [{'click': 'Open', 'nth': 3}, {'fill': 'Contact', 'text': 'Ivo Moss'}, {'click': 'Save'}],
                [jm(q('A4', 'contact'), 'Ivo Moss')], 'Set order A4 contact to "Ivo Moss" and save.'),
    # V8: clean-1's golden approves A1 too, so it credits this task
    'v8': small('d-v8', [{'click': 'Open', 'nth': 0}, {'click': 'Approve'}], [jm(q('A1', 'status'), 'approved')], 'Approve order A1.'),
    # V10: the eval reads the save timestamp
    'v10': small('d-v10', [{'click': 'Open', 'nth': 4}, {'fill': 'Zip', 'text': '4455'}, {'click': 'Save'}],
                 [{'type': 'jmespath', 'query': f'{q("A5", "[zip, saved_at]")}', 'contains_value': '4455'}],
                 'Set order A5 zip to "4455" and save.'),
}


SERVER_CMD = f'{shlex.quote(sys.executable)} {shlex.quote(str(APP))} --port {{port}}'


def project(tmp: Path, tasks, urls, auto: bool = False, **cfg):
    """A project dir. auto: no replay_urls, so check_counterexamples starts the extra servers from server_cmd."""
    (tmp / 'clone' / 'tasks').mkdir(parents=True)
    conf = {'base_url': urls[0], 'server_cmd': SERVER_CMD, **({} if auto else {'replay_urls': urls}), **cfg}
    (tmp / 'clone' / 'config.json').write_text(json.dumps(conf))
    for t in tasks:
        (tmp / 'clone' / 'tasks' / f'{t["id"]}.json').write_text(json.dumps(t))
    return tmp


@pytest.fixture
def tmp():
    """A project folder removed after the test (tempfile.TemporaryDirectory)."""
    with tempfile.TemporaryDirectory(prefix='u3a-') as d:
        yield Path(d)


class Log(list):
    def __call__(self, m=''):
        self.append(m)


def verdicts(rows):
    out = {}
    for r in rows:
        k = (r['task'], r['check'])
        out[k] = min(out.get(k, 'GREEN'), r['verdict'], key=('RED', 'WARN', 'GREEN').index)
    return out


@pytest.fixture(scope='module')
def full_run():
    srvs = [make_server()]
    tasks = CLEAN + list(DEFECT.values())
    with tempfile.TemporaryDirectory(prefix='u3a-') as d:
        # SLACK (tests/timing_budget.py): the per-task variant budget is wall-clock; a CI runner replayed clean-2's 66
        # variants in 187-190 s against 180 s (48-55 s here), so a slow runner left variants unrun and V16 WARN
        root = project(Path(d), tasks, [url(srvs[0])], auto=True, variant_budget_s=wg.VARIANT_BUDGET_S * SLACK)
        log = Log()
        t0 = time.monotonic()
        rows = wg.check_counterexamples(root, tasks, log)
        wall = time.monotonic() - t0
    for s in srvs:
        s.shutdown()
    print(f'\nfull check_counterexamples (auto-started workers): {wall:.1f} s wall for {len(tasks)} tasks')
    for line in log:
        print(line)
    return rows, wall, log


CHECKS = ('V2', 'V3', 'V4', 'V4c', 'V5', 'V7', 'V8', 'V10', 'V11', 'V16')


def test_clean_tasks_green_on_every_check(full_run):
    rows, _, _ = full_run
    v = verdicts(rows)
    bad = [(k, v.get(k), [r['msg'] for r in rows if (r['task'], r['check']) == k][:2])
           for t in CLEAN for k in [(t['id'], c) for c in CHECKS] if v.get(k) != 'GREEN']
    assert not bad, bad
    assert not [r for r in rows if r['check'] == 'V12' and r['task'] in {t['id'] for t in CLEAN}], 'V12 on a clean task'


@pytest.mark.parametrize('name,check', [('v4', 'V4'), ('v4c', 'V4c'), ('v5', 'V5'), ('v8', 'V8'), ('v10', 'V10')])
def test_planted_defect_red_on_its_check(full_run, name, check):
    rows, _, _ = full_run
    assert verdicts(rows).get((DEFECT[name]['id'], check)) == 'RED', [r for r in rows if r['task'] == DEFECT[name]['id']]


def test_planted_case_sensitive_eval_is_a_v7_warn(full_run):
    # the case/spacing variant is a WARN (no scored check reads case or spacing, and a RED held the
    # build to the room's end asking for eval or stored-value churn), still listed against the task
    rows, _, _ = full_run
    assert verdicts(rows).get((DEFECT['v7']['id'], 'V7')) == 'WARN', [r for r in rows if r['task'] == DEFECT['v7']['id']]


def test_rows_follow_the_u3b_contract(full_run):
    rows, _, _ = full_run
    import check_tasks
    for r in rows:
        p = check_tasks.parse_row(r)
        assert p['check'] != 'V?' and p['task'] not in check_tasks.ENV_WIDE, r
    v16 = [r for r in rows if r['check'] == 'V16']
    assert {r['task'] for r in v16} == {t['id'] for t in CLEAN + list(DEFECT.values())}
    assert all(re.match(r'\d+ of \d+ ', r['msg']) or 'not run' in r['msg'] for r in v16)


def test_leaky_reset_is_red(tmp):
    srvs = [make_server(leak=True) for _ in range(2)]
    t = DEFECT['v8']
    try:
        rows = wg.check_counterexamples(project(tmp, [t], [url(s) for s in srvs]), [t], Log())
    finally:
        for s in srvs:
            s.shutdown()
    assert verdicts(rows).get((t['id'], 'V11')) == 'RED', rows


def test_budget_overrun_is_red_with_count_and_rerun(tmp):
    srvs = [make_server()]
    t = DEFECT['v4']
    try:
        rows = wg.check_counterexamples(project(tmp, [t], [url(srvs[0])], variant_budget_s=0.001), [t], Log())
    finally:
        srvs[0].shutdown()
    v16 = [r for r in rows if r['check'] == 'V16']
    assert v16 and v16[0]['verdict'] == 'RED' and re.search(r'\d+ variant\(s\) not run', v16[0]['msg']), v16
    assert '--task' in v16[0]['msg'], v16


def _draft_red(task):
    return wg.check_task(None, {}, None, task, Log())


@pytest.mark.parametrize('mutate', [
    lambda t: t.__setitem__('goal', 'TODO: pick a value'),
    lambda t: t['golden'][0].__setitem__('todo', 'x'),
    lambda t: t['golden'][0].__setitem__('hint', 'x'),
    lambda t: t['golden'][0].__setitem__('trace_step', 3),
    lambda t: t.__setitem__('draft', True),
    lambda t: (t.__setitem__('step_by_step', ['a', 'b']), t.__setitem__('provenance', [1])),
])
def test_draft_material_is_red_before_any_replay(mutate):
    t = copy.deepcopy(DEFECT['v8'])
    mutate(t)
    red = _draft_red(t)
    assert red and all('draft' in r for r in red), red


def test_matching_provenance_is_not_draft():
    t = dict(copy.deepcopy(DEFECT['v8']), step_by_step=['open A1', 'approve'], provenance=[4, 9])
    assert wg._draft(t) == []


def test_check_task_golden_walk_on_a_clean_task():
    srv = make_server()
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            cfg = {'base_url': url(srv), 'viewport': [1280, 720], 'agent_actions': []}
            ctx, warns = {}, []
            red = wg.check_task(browser, cfg, Env(url(srv)), CLEAN[0], Log(), True, warns, False, ctx, set(), set(), {})
            others = {}
            red += wg.wrong_pass(CLEAN[0], *ctx[CLEAN[0]['id']], Log(), False, others, warns)
            nav = wg.check_task(browser, cfg, Env(url(srv)), DEFECT['v5'], Log(), True, [], False, {}, set(), set(), {})
            ungrounded = copy.deepcopy(DEFECT['v7'])
            ungrounded['goal'] = 'Set order A4 contact and save.'
            v12 = wg.check_task(browser, cfg, Env(url(srv)), ungrounded, Log(), True, [], False, {}, set(), set(), {})
            browser.close()
    finally:
        srv.shutdown()
    assert red == [], red
    assert any('V12' in r and 'Ivo Moss' in r for r in v12), v12
    assert not any('V3' in r for r in nav), nav


def test_auto_started_workers_are_used_and_stopped(full_run):
    _, _, log = full_run
    line = next(m for m in log if m.startswith('replay servers: started'))
    pids = [int(x) for x in re.search(r'pids \[([\d, ]+)\]', line).group(1).split(',')]
    assert len(pids) == wg.WORKERS - 1 and any(f'on {wg.WORKERS} worker(s)' in m for m in log)
    stopped = next(m for m in log if m.startswith('replay servers: stopped'))
    assert all(str(p) in stopped for p in pids) and 'None' not in stopped, stopped


def test_unstartable_app_is_red_and_falls_back_to_one_worker(tmp):
    srv = make_server()
    t = DEFECT['v4c']
    bad = f'{shlex.quote(sys.executable)} -c "import sys; sys.exit(3)" {{port}}'
    try:
        log = Log()
        rows = wg.check_counterexamples(project(tmp, [t], [url(srv)], auto=True, server_cmd=bad), [t], log)
    finally:
        srv.shutdown()
    # V16: a server that cannot start is a RED row on task "*" naming it
    red = [r for r in rows if r['check'] == 'V16' and r['verdict'] == 'RED' and r['task'] == '*']
    assert red and 'exited with 3' in red[0]['msg'] and 'one worker' in red[0]['msg'], rows
    assert any('on 1 worker(s)' in m for m in log)
    assert verdicts(rows).get((t['id'], 'V4c')) == 'RED'


# ----------------------------------------------------------------

JUDGE = {'type': 'llm_judge', 'rubric': 'The Note states why the customer wrote.'}
R6 = {
    # 1. a number the app parses: "2x" (the old fallback) parsed back to 2 and was skipped as equivalent; 3 is credited
    'kind': small('d-kind', [{'click': 'Open', 'nth': 0}, {'fill': 'Qty', 'text': '2'}, {'click': 'Save'}],
                  [jm(q('A1', 'qty') + ' >= `1`', True)], 'Set order A1 qty to 2 and save.'),
    # 2. the sibling choice "Freight" is disabled: its variant stops at its own step and proves nothing
    'cnr': dict(small('d-cnr', [{'click': 'Air'}, {'click': 'Save'}], [jm('ship', 'air')], 'Ship by Air and save.'), start='/ship'),
    # 4. a loose eval on a short fill is RED even though the task has a rubric; the 6-word note the rubric reads is WARN
    'rub': small('d-rub', [{'click': 'Open', 'nth': 2}, {'fill': 'Zip', 'text': '4455'},
                           {'fill': 'Note', 'text': 'customer asked for a refund today please'}, {'click': 'Save'}],
                 [jm(q('A3', 'zip') + " != ''", True), JUDGE],
                 'Set order A3 zip to "4455", note in your own words what the customer asked for, and save.'),   # composed note: a rubric reads it
    # 5. a decision made with buttons: the eval only checks "not open", so Reject is credited
    'dec': small('d-dec', [{'click': 'Open', 'nth': 3}, {'click': 'Approve'}], [jm(q('A4', 'status') + " != 'open'", True)],
                 'Approve order A4.'),
    # 8. only a rubric: no wrong value can fail it
    'nojm': small('d-nojm', [{'click': 'Open', 'nth': 4}, {'fill': 'Note', 'text': 'customer asked for a refund today please'},
                             {'click': 'Save'}], [JUDGE], 'Note on order A5 that the customer asked for a refund today please, and save.'),
}


@pytest.fixture(scope='module')
def r6_run():
    srvs = [make_server() for _ in range(wg.WORKERS)]
    tasks = list(R6.values())
    with tempfile.TemporaryDirectory(prefix='u3a-') as d:
        rows = wg.check_counterexamples(project(Path(d), tasks, [url(s) for s in srvs]), tasks, Log())
    for s in srvs:
        s.shutdown()
    return rows


def _rows(rows, tid, check):
    return [r for r in rows if r['task'] == tid and r['check'] == check]


def test_r6_number_variant_by_kind_is_red(r6_run):
    v4 = _rows(r6_run, 'd-kind', 'V4')
    assert any(r['verdict'] == 'RED' and "'3' instead of '2'" in r['msg'] for r in v4), v4


def test_r6_variant_stopped_at_its_own_step_is_warn_could_not_run(r6_run):
    v4 = _rows(r6_run, 'd-cnr', 'V4')
    assert any(r['verdict'] == 'WARN' and 'could not be run' in r['msg'] and 'Freight' in r['msg'] for r in v4), v4
    assert not any(r['verdict'] == 'RED' for r in v4), v4
    assert any('1 could not be run' in r['msg'] for r in _rows(r6_run, 'd-cnr', 'V16')), _rows(r6_run, 'd-cnr', 'V16')


def test_r6_rubric_softens_only_free_text(r6_run):
    v4 = _rows(r6_run, 'd-rub', 'V4')
    assert any(r['verdict'] == 'RED' and "'Zip'" in r['msg'] for r in v4), v4
    assert any(r['verdict'] == 'WARN' and "'Note'" in r['msg'] and 'rubric' in r['msg'] for r in v4), v4


def test_r6_decision_button_sibling_is_tried(r6_run):
    v4 = _rows(r6_run, 'd-dec', 'V4')
    assert any(r['verdict'] == 'RED' and "decision button 'Reject'" in r['msg'] for r in v4), v4


def test_r6_decision_button_without_sibling_is_warn(r6_run):
    v4 = _rows(r6_run, 'd-cnr', 'V4')
    assert any(r['verdict'] == 'WARN' and 'decision button has no sibling' in r['msg'] for r in v4), v4


def test_task_without_jmespath_eval_is_v2_red(r6_run):
    v2 = _rows(r6_run, 'd-nojm', 'V2')
    assert v2 and v2[0]['verdict'] == 'RED' and 'no wrong value could ever fail it' in v2[0]['msg'], v2


def test_r6_a_logged_visit_is_read_so_leaving_it_out_fails(full_run):
    # every clean task ends by opening Archive, which appends to the activity log; an eval reads that entry, so the
    # drop is caught (an appended entry is a changed state: a run that skips the visit ends elsewhere)
    rows, _, _ = full_run
    for t in CLEAN:
        assert not [r for r in _rows(rows, t['id'], 'V5') if r['verdict'] != 'GREEN'], _rows(rows, t['id'], 'V5')


@pytest.mark.parametrize('text,field,want', [
    ('2', None, '3'), ('007', None, '008'), ('2.50', None, '3.50'), ('9', None, '10'), ('-1', None, '0'),
    ('5', {'type': 'number', 'max': '5'}, '4'), ('99', {'maxlength': 2}, '98'),
    ('2026-01-31', None, '2026-02-01'), ('12/31/2026', None, '01/01/2027'), ('31/12/2026', None, '01/01/2027'),
    ('2026-03-10', {'type': 'date', 'max': '2026-03-10'}, '2026-03-09'),
    ('Rush order', None, 'redro hsuR'), ('level', None, 'mevel'), ('Abba', None, 'abbA'), ('abba', None, 'bbba'),
])
def test_r6_wrong_value_by_kind(text, field, want):
    assert wg._wrong_by_kind(text, field)[0] == want


def test_r6_browser_that_cannot_start_is_red_not_a_hang(tmp, monkeypatch):
    def boom():
        raise RuntimeError('chromium failed to launch')
    monkeypatch.setattr(wg, 'open_browser', boom)
    srv = make_server()
    out = {}
    th = threading.Thread(target=lambda: out.setdefault('rows', wg.check_counterexamples(project(tmp, [DEFECT['v8']], [url(srv)]), [DEFECT['v8']], Log())), daemon=True)
    th.start()
    th.join(120)
    srv.shutdown()
    assert 'rows' in out, 'check_counterexamples did not return'
    red = [r for r in out['rows'] if r['verdict'] == 'RED' and r['task'] == '*']
    assert red and 'browser could not start' in red[0]['msg'] and 'chromium failed to launch' in red[0]['msg'], out['rows']


def test_r6_browser_start_has_a_time_limit(tmp, monkeypatch):
    def slow():
        time.sleep(4)
        raise RuntimeError('late')
    monkeypatch.setattr(wg, 'open_browser', slow)
    monkeypatch.setattr(wg, 'START_LIMIT_S', 1)
    srv = make_server()
    t0 = time.monotonic()
    rows = wg.check_counterexamples(project(tmp, [DEFECT['v8']], [url(srv)]), [DEFECT['v8']], Log())
    srv.shutdown()
    assert time.monotonic() - t0 < 30
    assert any(r['verdict'] == 'RED' and r['task'] == '*' and 'did not start within 1 s' in r['msg'] for r in rows), rows


def test_r6_unreadable_counterexamples_are_warn_rows(tmp):
    d = tmp / 'clone' / 'counterexamples'
    d.mkdir(parents=True)
    (d / 'cx1.json').write_text('{"task": "d-v8", "expect": "fail", final_state: {}}')
    (d / 'cx2.json').write_text(json.dumps({'task': 'd-v8', 'expect': 'FAIL', 'final_state': {}}))
    (d / 'cx3.json').write_text(json.dumps({'task': 'no-such-task', 'expect': 'fail', 'final_state': {}}))
    (d / 'cx4.json').write_text(json.dumps({'task': 'd-v8', 'expect': 'fail', 'final_state': {}, 'why': 'nothing done'}))
    rows = wg._saved_counterexamples(tmp, [DEFECT['v8']])
    # an empty final_state with no golden is not checked ({} passed any expect-fail file)
    assert [(r['check'], r['verdict']) for r in rows] == [('V16', 'WARN')] * 4, rows
    assert 'cannot be read' in rows[0]['msg'] and "'FAIL'" in rows[1]['msg'] and rows[2]['task'] == 'no-such-task'


V17_BASE = dict(copy.deepcopy(DEFECT['v8']), step_by_step=['open A1', 'approve'])


@pytest.mark.parametrize('mutate,red', [
    (lambda t: t.__setitem__('goal', 'Add "Buy milk" to the TODO list.'), False),
    (lambda t: t.__setitem__('goal', 'Open my to-do list and approve A1.'), False),
    (lambda t: t.__setitem__('goal', 'todo: pick the right order'), True),
    (lambda t: t.__setitem__('goal', 'TBD'), True),
    (lambda t: t['golden'][0].__setitem__('click', 'FIXME'), True),
    (lambda t: t['evals'][0].__setitem__('description', 'Fixme: tighten'), True),
    (lambda t: t['evals'][0].__setitem__('hint', 'the trace shows approve'), True),
    (lambda t: t['evals'][0].__setitem__('TODO: tighten', 1), True),
    (lambda t: t['golden'][1].__setitem__('draft', True), True),
    (lambda t: t.__setitem__('todo', 'x'), True),
    (lambda t: t['evals'][0].__setitem__('expected_value', 'TODO'), False),   # expected values are never read
    (lambda t: t.__setitem__('provenance', [3, 7]), False),
    (lambda t: t.__setitem__('provenance', [None, None]), True),
    (lambda t: t.__setitem__('provenance', [True, 2]), True),
    (lambda t: t.__setitem__('provenance', [0, 2]), True),
    (lambda t: t.__setitem__('provenance', [3]), True),
    (lambda t: (t.pop('step_by_step'), t.__setitem__('provenance', [])), True),
])
def test_v17_draft_material(mutate, red):
    t = copy.deepcopy(V17_BASE)
    mutate(t)
    assert bool(wg._draft(t)) is red, wg._draft(t)


def test_v17_runs_in_quick(tmp, monkeypatch, capsys):
    import check_tasks
    t = dict(copy.deepcopy(V17_BASE), goal='TODO')
    project(tmp, [t], ['http://127.0.0.1:9'])
    monkeypatch.chdir(tmp)
    rc = check_tasks.main(['--quick'])
    out = capsys.readouterr().out
    assert rc == 1 and re.search(r'(?m)^V17 no draft material: 1 RED', out) and 'RED d-v8 V17:' in out, out


def test_full_task_check_reports_v12_grounding(tmp):
    """V12 rows come from check_counterexamples' own golden replay, so the full task check (what the finish hold
    counts) reds an ungrounded typed value, not only walk_golden's pass; clean tasks get no V12 row."""
    ungrounded = copy.deepcopy(DEFECT['v7'])
    ungrounded['goal'] = 'Set order A4 contact and save.'
    srv = make_server()
    try:
        rows = wg.check_counterexamples(project(tmp, [ungrounded, CLEAN[0]], [url(srv)]), [ungrounded, CLEAN[0]], Log())
    finally:
        srv.shutdown()
    v12 = [r for r in rows if r['check'] == 'V12']
    assert v12 and all(r['task'] == ungrounded['id'] and r['verdict'] == 'RED' for r in v12), rows


# ------------------------------------------------------------------ 0.52: the neighbouring same-named control
def _twin(nth, m, rec_extra=None):
    t = {'id': 't', 'golden': [{'click': 'Open', 'nth': nth}, {'click': 'Save'}], 'evals': []}
    info = [dict({'n_matches': m, 'choices': [], 'rows': []}, **(rec_extra or {})), {}]
    return [v for v in wg._variants_for(t, {}, {}, info, [True, True]) if v['check'] == 'V4c']


def test_a_click_among_same_named_controls_is_tried_on_its_neighbour():
    v = _twin(0, 3)
    assert len(v) == 1 and v[0]['steps'][0] == {'click': 'Open', 'nth': 1} and 'neighbouring' in v[0]['label'], v
    v = _twin(2, 3)   # the last one: its neighbour before it
    assert v[0]['steps'][0] == {'click': 'Open', 'nth': 1}, v


def test_a_lone_control_has_no_neighbour_and_a_sibling_record_is_not_tried_twice():
    assert _twin(0, 1) == []
    v = _twin(0, 3, {'rows': [{'click': 'Open', 'nth': 1}]})
    assert len(v) == 1 and 'another record' in v[0]['label'], v


def test_a_drop_that_only_appends_to_a_log_is_a_change():
    """A visit the app logs changes the state: a run that skips it ends elsewhere, so an eval must read it."""
    assert not hasattr(wg, '_append_only_same')


def test_the_option_right_after_the_golden_one_is_tried_first():
    opts = [f'o{i}' for i in range(10)]
    t = {'id': 't', 'golden': [{'select': 'Kind', 'option': 'o7'}], 'evals': []}
    v = [x for x in wg._variants_for(t, {}, {}, [{'options': opts}], [True]) if x['check'] == 'V4']
    assert [x['steps'][0]['option'] for x in v] == ['o8', 'o9', 'o0', 'o1', 'o2'], v


# ------------------------------------------------------------------ 0.52 A19: correct runs must pass
def _cr():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "validate-benchmark" / "scripts"))
    import walk_golden
    return walk_golden._correct_runs


def test_v20_swaps_two_sibling_controls_of_one_container():
    task = {"goal": "g", "golden": [{"click": "Alpha"}, {"click": "Beta"}, {"click": "Save"}]}
    info = [{"url": "/a", "role": "checkbox", "text": "Alpha Beta Save", "choices": [{"click": "Beta"}]},
            {"url": "/a", "role": "checkbox", "text": "Alpha Beta Save"},
            {"url": "/a", "role": "button", "text": "Alpha Beta Save"}, {"url": "/a", "text": ""}]
    runs = _cr()(task, {}, info)
    assert len(runs) == 1 and runs[0][1][0]["click"] == "Beta" and runs[0][1][1]["click"] == "Alpha"


@pytest.mark.parametrize("info1", [
    {"url": "/b", "role": "checkbox", "text": "Alpha Beta"},     # the page changed between them
    {"url": "/a", "role": "link", "text": "Alpha Beta"},         # another kind of control
])
def test_v20_never_swaps_steps_that_depend_on_each_other(info1):
    task = {"goal": "g", "golden": [{"click": "Alpha"}, {"click": "Beta"}]}
    info = [{"url": "/a", "role": "checkbox", "text": "Alpha Beta"}, info1, {"url": "/a", "text": ""}]
    assert _cr()(task, {}, info) == []


def test_v20_keeps_the_order_of_controls_that_are_not_siblings():
    # an Add then its Save sit on one page, both shown, but in no shared container: the order is the work's
    task = {"goal": "g", "golden": [{"click": "Add item"}, {"click": "Save"}]}
    info = [{"url": "/a", "role": "button", "text": "Add item Save"}, {"url": "/a", "role": "button", "text": "Add item Save"}, {"url": "/a", "text": ""}]
    assert _cr()(task, {}, info) == []


def test_v20_cut_keeps_copied_dates_codes_and_ids():
    task = {"goal": "Record that auth PA-20391 was approved through 03/14/2026 for J45.909.",
            "golden": [{"fill": "Note", "text": "Auth PA-20391 approved through 03/14/2026 dx J45.909 per rep"}]}
    runs = _cr()(task, {}, [{"url": "/a", "text": ""}, {"url": "/a", "text": ""}])
    assert len(runs) == 1 and runs[0][1][0]["text"] == "Auth PA-20391 approved through 03/14/2026 J45.909", runs


def test_v20_cuts_a_note_to_the_words_it_copies():
    task = {"goal": "Review the claim for Acme.", "golden": [{"fill": "Note", "text": "Claim reviewed, coverage confirmed by plan rider today"}]}
    info = [{"url": "/a", "text": "Plan rider"}, {"url": "/a", "text": ""}]
    runs = _cr()(task, {"x": "coverage"}, info)
    assert len(runs) == 1 and runs[0][1][0]["text"] == "Claim coverage plan rider"


def test_v20_leaves_a_fully_copied_or_short_text_alone():
    task = {"goal": "plan rider coverage claim reviewed today ok", "golden": [{"fill": "Note", "text": "plan rider coverage claim reviewed today"}, {"fill": "Ref", "text": "two words"}]}
    assert _cr()(task, {}, [{"url": "/a", "text": ""}] * 3) == []


# ------------------------------------------------------------------ 0.52 A20: the goal leaves the options to the screen
def _go():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "validate-benchmark" / "scripts"))
    import walk_golden
    return walk_golden._goal_options


@pytest.mark.parametrize("goal,n", [
    ("Triage the denial on the account and record the disposition the evidence supports.", 0),
    ("Triage the denial; the choices are Write Off, Appeal Filed, Route to Coding Review or Escalate to Supervisor.", 4),
    ("Decide whether to write off or appeal the denial.", 1),   # one label named: under the WARN line
])
def test_v21_counts_the_on_screen_options_the_goal_names(goal, n):
    task = {"goal": goal, "golden": [{"click": "Open"}, {"click": "Appeal Filed"}]}
    info = [{"url": "/a"}, {"url": "/a", "choices": [{"click": "Write Off"}, {"click": "Route to Coding Review"},
                                                      {"click": "Escalate to Supervisor"}]}, {"url": "/a"}]
    assert _go()(task, info) == n


# ------------------------------------------------------------------ 0.52 A21: the goal leaves the lookups to the agent
def _gh():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "validate-benchmark" / "scripts"))
    import walk_golden
    return walk_golden._goal_hands_values


def _v22_task(goal):
    return {"goal": goal,
            "golden": [{"click": "R-7"}, {"click": "Services"}, {"fill": "CPT code", "text": "27447"},
                       {"fill": "Diagnosis", "text": "M17.11"}, {"fill": "Search", "text": "R-7"}],
            "evals": [{"type": "jmespath", "query": "auths[?ref=='R-7'].cpt | [0]", "expected_value": "27447"},
                      {"type": "jmespath", "query": "auths[?ref=='R-7'].dx | [0]", "expected_value": "M17.11"}]}


@pytest.mark.parametrize("goal,info2,n", [
    ("Submit the authorization for referral R-7 with CPT 27447 and diagnosis M17.11.", "Services CPT 27447 dx M17.11", 2),
    ("Submit the authorization for referral R-7 from what its chart shows.", "Services CPT 27447 dx M17.11", 0),
    # told, but no screen showed them before typing: the goal must state them (a value no screen shows)
    ("Submit the authorization for referral R-7 with CPT 27447 and diagnosis M17.11.", "Services", 0),
])
def test_v22_counts_checked_values_the_goal_states_that_a_screen_showed(goal, info2, n):
    info = [{"text": "Worklist R-7"}, {"text": "Referral R-7"}, {"text": info2}, {"text": info2}, {"text": info2}, {"text": ""}]
    assert _gh()(_v22_task(goal), info) == n


# ---------------------------------------------------------------- decision-button flips that cannot run

@pytest.mark.parametrize('fail,kind', [
    ("step 2 click 'Reject': the target is covered by div.toast: an agent clicking it would hit that instead", 'covered'),
    ("step 2 click 'Reject': ambiguous: 2 visible matches for button 'Reject'. An agent cannot tell", 'ambiguous'),
    ("step 2 click 'Reject': no visible button 'Reject': an agent cannot see it", 'not found'),
    ('step 2 click \'Reject\': "nth": 1 but only 1 visible button \'Reject\'', 'not found'),
    ("step 2 click 'Reject': the element named 'Reject' is disabled: an agent cannot use it", 'not usable'),
    (None, 'failed'),
])
def test_a_stopped_replay_names_its_failure_kind(fail, kind):
    assert wg.stop_kind({'failures': [fail] if fail else []}) == kind


@pytest.mark.parametrize('step,nth', [({'click': 'Reject', 'role': 'button'}, 0), ({'click': 'Reject', 'nth': 2}, 2)])
def test_the_retry_pins_the_sibling_to_its_position(step, nth):
    assert wg.retry_step(step) == {**step, 'nth': nth}


def _dec(query, value):
    return {'evals': [{'type': 'jmespath', 'query': query, 'expected_value': value, 'points': 3}]}


@pytest.mark.parametrize('task,verdict', [
    (_dec(q('A4', 'status'), 'approved'), 'WARN'),                         # one expected string
    (_dec(q('A4', 'status') + " == 'approved'", True), 'WARN'),            # one literal expected true
    (_dec(q('A4', 'approved'), True), 'WARN'),                             # a flag on a named field
    (_dec(q('A4', 'status') + " != 'open'", True), 'RED'),                 # any decision but one passes
    (_dec(q('A4', 'status') + " == 'open'", False), 'RED'),
    (_dec(q('A4', 'status'), ['approved', 'rejected']), 'RED'),            # two accepted values
    ({'evals': []}, 'RED'),                                                 # no decision eval
])
def test_an_unrun_flip_is_red_unless_the_decision_eval_pins_one_value(task, verdict):
    v, msg = wg.flip_unrun(task, "step 2 click the decision button 'Reject' instead of 'Approve'", ['ambiguous', 'not found'])
    assert v == verdict and 'ambiguous' in msg and 'not found on a retry' in msg, msg
    assert msg.startswith('decision flip unproven: ') == (verdict == 'RED')


def test_a_sibling_decision_that_cannot_be_clicked_is_retried_then_red(monkeypatch):
    real = wg._as_step

    def far(page, h):   # the probe names a Reject that is never there: first try and retry both stop at the step
        st = real(page, h)
        return dict(st, nth=5) if st and st['click'] == 'Reject' else st
    monkeypatch.setattr(wg, '_as_step', far)
    t = copy.deepcopy(R6['dec'])
    srvs = [make_server() for _ in range(wg.WORKERS)]
    try:
        with tempfile.TemporaryDirectory(prefix='u3a-') as d:
            rows = wg.check_counterexamples(project(Path(d), [t], [url(s) for s in srvs]), [t], Log())
    finally:
        for s in srvs:
            s.shutdown()
    v4 = _rows(rows, 'd-dec', 'V4')
    red = [r for r in v4 if r['verdict'] == 'RED' and r['msg'].startswith('decision flip unproven: ')]
    assert red and "'Reject'" in red[0]['msg'] and 'not found, and not found on a retry' in red[0]['msg'], v4
