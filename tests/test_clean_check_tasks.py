"""check_tasks static checks (V1, V9, V13, V14, V15), CLI output, exit code, and the hand-off to
walk_golden.check_counterexamples for the replay checks."""
from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import types

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / 'bench-clone' / 'skills' / 'validate-benchmark' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import check_tasks as ct  # noqa: E402


@pytest.fixture(autouse=True)
def _no_lint(request, monkeypatch):
    """task_lint runs inside the ship and full checks (0.52) and has its own tests; these fixtures are minimal tasks
    built to test one other check each, so lint is stubbed here unless a test is marked `lint`."""
    if "lint" not in request.keywords:
        monkeypatch.setattr(ct, "lint_findings", lambda root, ids: [])

SEED = {'orders': [{'id': 'R2', 'status': 'new', 'fax': '555-0142', 'note': ''},
                   {'id': 'R3', 'status': 'new', 'fax': '555-0177', 'note': ''}]}
NOTE = 'Please send the urgent fax today thanks'


def make_task(tid: str = 'clean-1', clicks: int = 17, extra: list | None = None) -> dict:
    """A clean task: 3 named steps plus `clicks` numbered clicks (20 counted actions by default)."""
    golden = [{'click': 'Orders'}, {'click': 'R2'}, {'fill': 'Note', 'text': NOTE}]  # no role key (use nth)
    golden += [{'click': f'Step {k}'} for k in range(1, clicks + 1)]
    golden += extra or []
    lines = [f'On the page, use "{s.get("click") or s.get("fill") or s.get("hover")}".' for s in golden
             if isinstance(s, dict) and any(k in s for k in ('click', 'fill', 'hover'))]
    return {'id': tid, 'goal': 'Open order R2 (fax: 555-0142) and save a note that includes urgent fax.',
            'start': '/', 'seed': 0, 'max_steps': 200, 'origin': 'create', 'step_by_step': lines,
            'golden': golden,
            'evals': [{'type': 'jmespath', 'query': "orders[?id=='R2'].status | [0]", 'expected_value': 'sent',
                       'description': 'R2 sent', 'category': 'action'},
                      {'type': 'jmespath', 'query': "contains(norm(orders[?id=='R2'].note | [0]), 'urgent fax')",
                       'expected_value': True, 'description': 'note phrase', 'category': 'note'}]}


def project(tmp_path: Path, tasks: list[dict], seed=SEED) -> Path:
    (tmp_path / 'clone' / 'tasks').mkdir(parents=True)
    (tmp_path / 'clone' / 'config.json').write_text(json.dumps({'base_url': 'http://127.0.0.1:9'}))
    if seed is not None:
        (tmp_path / 'data').mkdir()
        (tmp_path / 'data' / 'seed.json').write_text(json.dumps(seed))
    for t in tasks:
        (tmp_path / 'clone' / 'tasks' / f'{t["id"]}.json').write_text(json.dumps(t))
    return tmp_path


def run(tmp_path, monkeypatch, capsys, tasks, args=('--quick',), seed=SEED):
    monkeypatch.chdir(project(tmp_path, tasks, seed))
    rc = ct.main(list(args))
    return rc, capsys.readouterr().out


def summary(out: str) -> dict[str, tuple[int, int, int]]:
    return {m.group(1): tuple(map(int, m.group(2, 3, 4)))
            for m in re.finditer(r'(?m)^(V\d+c?|A\d+|E\d+a?) [a-z ]+: (\d+) RED, (\d+) WARN, (\d+) GREEN$', out)}


def flagged(out: str) -> set[tuple[str, str]]:
    """(verdict, check) pairs of the RED and WARN finding lines."""
    return {(m.group(1), m.group(2)) for m in re.finditer(r'(?m)^(RED|WARN) \S+ (V\d+c?|A\d+|E\d+a?|replay):', out)}


# ---------------------------------------------------------------- clean and one defect per check

def test_clean_task_is_green_everywhere(tmp_path, monkeypatch, capsys):
    rc, out = run(tmp_path, monkeypatch, capsys, [make_task()])
    assert rc == 0
    assert summary(out) == {c: (0, 0, 1) for c in ('V1', 'V9', 'V13', 'V14', 'V15', 'V17', 'A13', 'A14')}  # V17, A13 and A14 are static too
    assert flagged(out) == set()
    assert 'RESULT: GREEN' in out


def _defect(name: str) -> dict:
    t = make_task(f'bad-{name}')
    if name == 'V1':
        t['golden'][5] = {'click': 'Step 3', 'button': 'left'}
    elif name == 'V9':
        t['evals'] = t['evals'][:1]
    elif name == 'V13':
        t['step_by_step'][0], t['step_by_step'][1] = t['step_by_step'][1], t['step_by_step'][0]
    elif name == 'V14':
        t['goal'] = t['goal'].replace('555-0142', '555-0199')
    return t


@pytest.mark.parametrize('check,verdict', [('V1', 'RED'), ('V9', 'WARN'), ('V13', 'WARN'), ('V14', 'WARN')])
def test_each_defect_flags_only_its_check(tmp_path, monkeypatch, capsys, check, verdict):
    rc, out = run(tmp_path, monkeypatch, capsys, [_defect(check)])
    assert flagged(out) == {(verdict, check)}
    s = summary(out)
    for c, counts in s.items():
        want = ((1, 0, 0) if verdict == 'RED' else (0, 1, 0)) if c == check else (0, 0, 1)
        assert counts == want, (c, counts)
    assert rc == (1 if verdict == 'RED' else 0)


def test_v1_step_cap_and_unknown_step_key():
    t = make_task()
    t['max_steps'] = 2 * len(t['golden']) - 1
    t['golden'].append({'wait': 500})
    msgs = ct.check_schema(t, t['id'])
    assert any('max_steps' in m for m in msgs)
    assert any('no action key' in m and 'wait' in m for m in msgs)
    assert ct.check_schema(make_task(), 'other-name') and 'differs from the file name' in ct.check_schema(make_task(), 'x')[0]


def test_v1_eval_shape():
    t = make_task()
    t['evals'] += [{'type': 'jmespath', 'query': 'orders[?', 'expected_value': 1, 'description': 'd'},
                   {'type': 'jmespath', 'query': 'a', 'expected_value': 1, 'contains_value': 'x', 'description': 'd'},
                   {'type': 'llm_judge', 'rubric': ''}, {'type': 'regex'}]
    msgs = ct.check_schema(t, t['id'])
    assert len(msgs) == 4


def test_v9_rubric_naming_the_text_counts():
    t = make_task()
    t['evals'] = t['evals'][:1] + [{'type': 'llm_judge', 'rubric': 'The note asks for the urgent fax.', 'points': 1}]
    assert ct.check_free_text(t) == []
    t['evals'][1]['rubric'] = 'The answer is good.'
    assert len(ct.check_free_text(t)) == 1


def test_v9_phrase_must_be_in_goal():
    t = make_task()
    t['goal'] = 'Open order R2 and save a note.'
    assert len(ct.check_free_text(t)) == 1
    t['evals'][1] = {'type': 'jmespath', 'query': 'orders[0].note', 'contains_value': 'save a note'}
    t['golden'][2]['text'] = 'I will save a note for this order now'
    assert ct.check_free_text(t) == []


def test_v14_no_seed_is_warn(tmp_path, monkeypatch, capsys):
    rc, out = run(tmp_path, monkeypatch, capsys, [make_task()], seed=None)
    assert flagged(out) == {('WARN', 'V14')} and rc == 0


# ---------------------------------------------------------------- V15 end to end

def test_v15_has_no_length_window():
    """V15 is "a created task runs its recorded workflow end to end"; it counts no golden actions. The 15-80 window
    is V19 (the task bar), a separate static check (tests/test_task_length_window.py)."""
    assert not hasattr(ct, 'MIN_GOLDEN') and not hasattr(ct, 'MAX_GOLDEN')
    assert (ct.MIN_ACTIONS, ct.MAX_ACTIONS) == (15, 80) and 'V19' in ct.STATIC and 'V15' not in ct.STATIC
    for clicks in (2, 16, 78, 120):
        t = make_task(clicks=clicks)
        assert not [f for f in ct.static_findings(Path('.'), [(t['id'], t, None)])[0] if f['check'] == 'V15']


@pytest.mark.parametrize('ids,args,shown', [(('a-1',), (), True), (('a-1', 'a-2'), ('--task', 'a-1'), False),
                                            (('a-1',), ('--task', 'a-1'), True)])   # 0.52: a --task run of every task is the full set
def test_v15_is_the_workflow_coverage_warn_on_the_full_set(tmp_path, monkeypatch, capsys, ids, args, shown):
    import task_rules
    monkeypatch.setattr(task_rules, 'workflow_coverage', lambda root, fit, ported: [('a-1', 'stops at recorded step 3 of 6')])
    rc, out = run(tmp_path, monkeypatch, capsys, [make_task(i) for i in ids], args=('--quick',) + args)
    assert (('WARN', 'V15') in {(m.group(1), m.group(2)) for m in re.finditer(r'(?m)^(WARN) \S+ (V15):', out)}) is shown
    assert ('V15' in summary(out)) is shown and rc == 0


def test_counted_actions_skip_scroll_hover_wait():
    t = make_task(clicks=16, extra=[{'scroll': 400}, {'hover': 'Help'}, {'wait': 1}, {'key': 'Enter'}])
    assert len(t['golden']) == 23 and ct.counted_actions(t) == 20


# ---------------------------------------------------------------- CLI format, exit code, dynamic hand-off

def test_cli_output_format_and_exit_code(tmp_path):
    root = project(tmp_path, [make_task('a-1'), _defect('V1')])
    r = subprocess.run([sys.executable, str(SCRIPTS / 'check_tasks.py'), '--quick'], cwd=root,
                       capture_output=True, text=True, timeout=60)
    lines = r.stdout.splitlines()
    assert lines[0] == 'check_tasks: 2 task(s)'
    assert [ln.split()[0] for ln in lines[1:6]] == ['V1', 'V9', 'V13', 'V14', 'V15']
    assert not any('length floor' in ln for ln in lines)
    assert any(ln.startswith('replays: skipped (--no-') for ln in lines)
    assert any(ln.startswith('RED bad-V1 V1:') for ln in lines)
    assert r.returncode == 1
    logs = list((root / 'clone' / 'evidence').glob('check_tasks-*.log'))
    assert len(logs) == 1 and re.fullmatch(r'check_tasks-\d{8}T\d{6}Z-\d+\.log', logs[0].name)
    text = logs[0].read_text()
    assert text.startswith('check_tasks: 2 task(s)\n') and 'RESULT: RED' in text.splitlines()[-1]
    ok = subprocess.run([sys.executable, str(SCRIPTS / 'check_tasks.py'), '--quick', '--task', 'a-1'], cwd=root,
                        capture_output=True, text=True, timeout=60)
    assert ok.returncode == 0 and ok.stdout.splitlines()[0] == 'check_tasks: 1 task(s)'


def test_quick_and_old_flag_skip_the_dynamic_call(tmp_path, monkeypatch, capsys):
    import walk_golden
    calls = []
    monkeypatch.setattr(walk_golden, 'check_counterexamples', lambda *a, **k: calls.append(a) or [])
    for flag in ('--quick', '--no-replays'):
        rc, out = run(tmp_path / flag, monkeypatch, capsys, [make_task()], args=(flag,))
        assert rc == 0
    assert calls == []


def test_not_implemented_in_full_run_is_one_red(tmp_path, monkeypatch, capsys):
    import walk_golden

    def stub(root, tasks, log):
        raise NotImplementedError('U3')
    monkeypatch.setattr(walk_golden, 'check_counterexamples', stub)
    rc, out = run(tmp_path, monkeypatch, capsys, [make_task()], args=())
    reds = [ln for ln in out.splitlines() if ln.startswith('RED ')]
    assert len(reds) == 1 and 'dynamic checks not run: the full task check is incomplete' in reds[0]
    assert rc == 1 and 'RESULT: GREEN' not in out
    assert list((tmp_path / 'clone' / 'evidence').glob('check_tasks-*.log'))


def test_dynamic_rows_feed_summary_and_exit(tmp_path, monkeypatch, capsys):
    import walk_golden
    seen = {}

    def fake(root, tasks, log, base_url=None):
        seen['ids'], seen['base'] = [t['id'] for t in tasks], base_url
        rows = [{'check': c, 'verdict': 'GREEN', 'task': 'clean-1', 'msg': ''} for c in ct.DYNAMIC if c != 'V4']
        return rows + ['V4 RED clean-1: a run with another fax number still ends the task as done']
    monkeypatch.setattr(walk_golden, 'check_counterexamples', fake)
    rc, out = run(tmp_path, monkeypatch, capsys, [make_task()], args=('--base-url', 'http://127.0.0.1:9'))
    assert seen == {'ids': ['clean-1'], 'base': 'http://127.0.0.1:9'}
    s = summary(out)
    assert s['V4'] == (1, 0, 0) and all(s[c] == (0, 0, 1) for c in ct.DYNAMIC if c != 'V4')
    assert flagged(out) == {('RED', 'V4')} and rc == 1


def test_missing_dynamic_rows_are_warn_not_pass(tmp_path, monkeypatch, capsys):
    import walk_golden
    monkeypatch.setattr(walk_golden, 'check_counterexamples', lambda root, tasks, log: [])
    rc, out = run(tmp_path, monkeypatch, capsys, [make_task()], args=())
    assert {c for v, c in flagged(out)} == set(ct.DYNAMIC) and rc == 0


def test_step_deltas():
    start = {'a': 1, 'b': {'c': [1, 2]}}
    snaps = [{'a': 1, 'b': {'c': [1, 3]}}, {'a': 2, 'b': {'c': [1, 3]}, 'd': 'x'}]
    assert ct.step_deltas(start, snaps) == [['b.c[1]'], ['a', 'd']]
    assert ct.step_deltas(start, []) == []


# ---------------------------------------------------------------- review round: boundary cases

def fake_wg(monkeypatch, fn):
    m = types.ModuleType('walk_golden')
    m.check_counterexamples = fn
    monkeypatch.setitem(sys.modules, 'walk_golden', m)


@pytest.mark.parametrize('step', [{'click': 'A', 'fill': 'B', 'text': 'x'}, {'click': 'A', 'foo': 1}, {'wait': 500},
                                  {'fill': 'A'}, {'click': ''}, 'click A', {'click': 'A', 'nth': -1}])
def test_v1_bad_step_red(step):
    assert ct.check_schema(make_task(extra=[step]), 'clean-1')


def test_v1_misspelt_keys_red_other_unknown_warn():
    t = make_task()
    t['step_by_steps'] = t.pop('step_by_step')
    t['expectd_answer'] = 'x'
    t['evals'][0]['expected_valu'] = 'oops'
    t['reviewer_comment'] = 'later'
    red, warn = ct.schema_findings(t, 'clean-1')
    assert sum('misspelling of "step_by_step"' in m for m in red) == 1
    assert sum('misspelling of "expected_answer"' in m for m in red) == 1
    assert sum('misspelling of "expected_value"' in m for m in red) == 1
    assert len(warn) == 1 and 'reviewer_comment' in warn[0]


def test_v1_unknown_key_is_warn_in_cli(tmp_path, monkeypatch, capsys):
    t = make_task()
    t['reviewer_comment'] = 'later'
    rc, out = run(tmp_path, monkeypatch, capsys, [t])
    assert flagged(out) == {('WARN', 'V1')} and summary(out)['V1'] == (0, 1, 0) and rc == 0


def test_v9_rubric_sharing_one_word_is_not_coverage():
    t = make_task()
    t['golden'][2]['text'] = 'Patient needs follow up visit in two weeks'
    t['evals'] = t['evals'][:1] + [{'type': 'llm_judge', 'rubric': 'The patient record shows status sent.'}]
    assert len(ct.check_free_text(t)) == 1
    t['evals'][1]['rubric'] = 'The Note asks for a follow-up visit.'
    assert ct.check_free_text(t) == []


def test_v9_contains_phrase_needs_two_words_and_the_field():
    t = make_task()
    t['evals'][1]['query'] = "contains(orders[?id=='R2'].status | [0], 'fax')"
    assert len(ct.check_free_text(t)) == 1
    t['evals'][1]['query'] = "contains(orders[?id=='R2'].status | [0], 'urgent fax')"
    assert len(ct.check_free_text(t)) == 1
    t['evals'][1]['query'] = "contains(orders[?id=='R2'].memo | [0], 'urgent fax')"
    assert ct.check_free_text(t, writes={3: ['memo']}) == []


def test_v13_target_matches_whole_words_only():
    t = make_task()
    t['golden'].append({'click': 'OK'})
    t['step_by_step'].append('Look at the summary.')
    assert len(ct.check_alignment(t)) == 1
    t['step_by_step'][-1] = 'Press ok.'
    assert ct.check_alignment(t) == []


def test_v14_numbers_compare_as_whole_tokens():
    seed = {'orders': [{'id': 'R2', 'amount': '1000'}]}
    assert ct.check_consistency({'goal': 'Open order R2 (amount: 100) and pay it.'}, seed)
    assert ct.check_consistency({'goal': 'Open order R2 (amount: $1,000) and pay it.'}, seed) == []


def test_v14_change_instruction_is_not_a_claim():
    seed = {'orders': [{'id': 'R2', 'status': 'new'}]}
    assert ct.check_consistency({'goal': 'Change the status of R2 to sent.'}, seed) == []


def test_v14_reads_dict_keyed_records():
    seed = {'orders': {'R2': {'fax': '555-0142'}}}
    assert ct.check_consistency({'goal': 'Open order R2 (fax: 555-9999).'}, seed)
    assert ct.check_consistency({'goal': 'Open order R2 (fax: 555-0142).'}, seed) == []


def test_v14_each_clause_binds_its_own_record():
    seed = {'o': [{'id': 'R2', 'status': 'approved'}, {'id': 'R3', 'status': 'denied'}]}
    assert ct.check_consistency({'goal': 'R2 status is approved; R3 status is denied.'}, seed) == []
    assert len(ct.check_consistency({'goal': 'R2 status is denied. R3 status is denied.'}, seed)) == 1


def test_envwide_rows_count_only_for_v10_v11(tmp_path, monkeypatch, capsys):
    fake_wg(monkeypatch, lambda root, tasks, log: [f'{c} GREEN *: ok' for c in ct.DYNAMIC])
    rc, out = run(tmp_path, monkeypatch, capsys, [make_task()], args=())
    s = summary(out)
    assert s['V10'] == (0, 0, 1) and s['V11'] == (0, 0, 1)
    for c in set(ct.DYNAMIC) - {'V10', 'V11'}:
        assert s[c] == (1, 1, 0), (c, s[c])
    reds = [ln for ln in out.splitlines() if ln.startswith('RED ')]
    assert sum('per-task check returned no task' in ln for ln in reds) == len(ct.DYNAMIC) - 2 and rc == 1


def test_dict_row_without_task_key_is_envwide(tmp_path, monkeypatch, capsys):
    rows = [{'check': c, 'verdict': 'GREEN'} for c in ('V10', 'V11')]
    rows += [{'check': c, 'verdict': 'GREEN', 'task': 'clean-1'} for c in set(ct.DYNAMIC) - {'V10', 'V11'}]
    fake_wg(monkeypatch, lambda root, tasks, log: rows)
    rc, out = run(tmp_path, monkeypatch, capsys, [make_task()], args=())
    assert rc == 0 and 'not run' not in out and all(summary(out)[c] == (0, 0, 1) for c in ct.DYNAMIC)


def test_malformed_rows_are_red(tmp_path, monkeypatch, capsys):
    fake_wg(monkeypatch, lambda root, tasks, log: ['garbage', {'check': 'V4', 'verdict': 'ok', 'task': 'clean-1'}])
    rc, out = run(tmp_path, monkeypatch, capsys, [make_task()], args=())
    assert rc == 1 and out.count('RED * V?:') == 2


@pytest.mark.parametrize('ret', [True, 'V4 GREEN clean-1: ok', None, {'V4': 'GREEN'}])
def test_non_list_return_is_one_red(tmp_path, monkeypatch, capsys, ret):
    fake_wg(monkeypatch, lambda root, tasks, log: ret)
    rc, out = run(tmp_path, monkeypatch, capsys, [make_task()], args=())
    reds = [ln for ln in out.splitlines() if ln.startswith('RED ')]
    assert rc == 1 and len(reds) == 1 and f'returned {type(ret).__name__}, not a list' in reds[0]
    assert list((tmp_path / 'clone' / 'evidence').glob('check_tasks-*.log'))


@pytest.mark.parametrize('exc', [SystemExit(2), RuntimeError('boom')])
def test_crash_or_exit_in_walk_golden_is_one_red(tmp_path, monkeypatch, capsys, exc):
    def f(root, tasks, log):
        raise exc
    fake_wg(monkeypatch, f)
    rc, out = run(tmp_path, monkeypatch, capsys, [make_task()], args=())
    reds = [ln for ln in out.splitlines() if ln.startswith('RED ')]
    assert rc == 1 and len(reds) == 1 and type(exc).__name__ in reds[0]
    assert list((tmp_path / 'clone' / 'evidence').glob('check_tasks-*.log'))


def test_keyboard_interrupt_is_not_swallowed(tmp_path, monkeypatch, capsys):
    def f(root, tasks, log):
        raise KeyboardInterrupt
    fake_wg(monkeypatch, f)
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, monkeypatch, capsys, [make_task()], args=())


@pytest.mark.parametrize('where,key,red', [
    ('task', 'expectd_answer', True), ('task', 'goals', True),   # 5+ chars, within 2 edits (of evals)
    ('task', 'seeed', False), ('task', 'tierr', False),            # 5 chars next to a 4-char key
    ('task', 'tiar', True), ('task', 'goaf', True),                # 3-4 chars, 1 edit
    ('task', 'gaol', False),                                       # 3-4 chars, 2 edits
    ('task', 'ab', False), ('task', 'ix', False),                  # under 3 chars: never a misspelling
    ('eval', 'tipe', True), ('eval', 'qery', False)])              # 4 chars next to the 5-char query
def test_v1_typo_rule_by_key_length(where, key, red):
    t = make_task()
    (t if where == 'task' else t['evals'][0])[key] = 'x'
    reds, warns = ct.schema_findings(t, 'clean-1')
    assert (sum('likely a misspelling' in m for m in reds) == 1) is red
    assert (len(warns) == 1) is (not red)


# ---------------------------------------------------------------- V1 matches walk_golden

@pytest.mark.parametrize('step', [{'click': 'Orders', 'role': 'link'}, {'hover': 'Help'}, {'drag': 'Card', 'to': 'Done'},
                                  {'click': 'Go', 'x': 10, 'y': 20}, {'click': 'Go', 'position': [1, 2]}])
def test_v1_keys_outside_the_vocabulary_are_red_with_nth_advice(step):
    msgs = ct.check_schema(make_task(extra=[step]), 'clean-1')
    assert any('outside the action vocabulary' in m and '"nth"' in m for m in msgs), msgs


def test_v1_scroll_amounts_are_allowed():
    assert ct.check_schema(make_task(extra=[{'scroll': 100, 'x': 0, 'y': 100}]), 'clean-1') == []


def test_v1_step_cap_counts_a_select_as_two():
    t = make_task(extra=[{'select': 'Status', 'option': 'Sent'}] * 3)   # 23 steps, 27 gestures (fill and select count two)
    t['max_steps'] = 53
    assert any('max_steps 53' in m and 'select or fill counting two' in m for m in ct.check_schema(t, 'clean-1'))
    t['max_steps'] = 54
    assert ct.check_schema(t, 'clean-1') == []


def test_v1_provenance_is_a_task_level_key():
    t = make_task()
    t['provenance'] = list(range(1, len(t['step_by_step']) + 1))
    red, warn = ct.schema_findings(t, 'clean-1')
    assert red == [] and warn == [] and ct.check_draft(t) == []
