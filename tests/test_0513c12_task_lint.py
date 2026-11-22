"""task_lint (0.51.3-clean2.12): a clean HAB-hard-style task is GREEN, each rule fires on exactly one planted defect,
TL8 never fires on the same template for another record with another answer or on empty goldens, and the CLI writes
clone/evidence/task_lint/task_lint.txt ending in a RESULT line, exits 1 on RED and never prints eval values. check_tasks
V1 accepts the hidden metadata and V19's floor is 15."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import test_check_scripts  # noqa: E402,F401  (puts the scripts dir on sys.path)
import check_tasks  # noqa: E402
import task_lint as tl  # noqa: E402


def clean(rec: str = 'ACC-2041', answer: str = 'Waived', tid: str = 'fine-dispute-1') -> dict:
    """A generic library-desk task in the HAB hard shape: short goal naming the record and the job, 16 counted golden
    actions, one points-3 decision, a negative check, full hidden metadata."""
    golden = [{'click': 'Members'}, {'fill': 'Search members', 'text': rec}, {'key': 'Enter'}, {'click': rec},
              {'click': 'Account History'}, {'scroll': 400}, {'click': 'Loan L-7731'}, {'click': 'Return Log'},
              {'click': 'Back to Account'}, {'click': 'Fines'}, {'click': 'Dispute D-118'},
              {'select': 'Resolution', 'option': answer}, {'fill': 'Resolution note', 'text': 'Return scanned on time'},
              {'click': 'Save Resolution'}, {'click': 'Close Dispute'}, {'click': 'Confirm'}, {'click': 'Done'}]
    return {
        'id': tid, 'start': '/', 'max_steps': 60, 'golden': golden,
        'goal': f'Resolve the open fine dispute on member account {rec} and close it with the outcome its account '
                'history supports.',
        'step_by_step': ['Open Members and search the account number', 'Read the return log of the disputed loan',
                         'Set the resolution on the dispute and save it', 'Close the dispute and confirm'],
        'evals': [
            {'type': 'jmespath', 'query': f"disputes[?account=='{rec}'].resolution | [0]", 'expected_value': answer,
             'points': 3, 'description': 'the decision'},
            {'type': 'jmespath', 'query': f"disputes[?account=='{rec}'].status | [0]", 'expected_value': 'closed',
             'points': 2, 'description': 'dispute closed'},
            {'type': 'jmespath', 'query': "length(disputes[?status=='closed'])", 'expected_value': 1, 'points': 2,
             'description': 'no other dispute is closed'},
            {'type': 'jmespath', 'query': f"disputes[?account=='{rec}'].note | [0]", 'contains_value': 'on time',
             'points': 2, 'description': 'note gives the reason'},
            {'type': 'jmespath', 'query': 'signals.viewed.return_log', 'expected_value': True, 'points': 1,
             'description': 'return log viewed'},
        ],
        'metadata': {
            'settled_outcome': f'{answer} fine, dispute closed',
            'outcome_basis': 'the return log shows the item scanned back before its due date',
            'what_makes_it_hard': 'the return date sits only in the loan return log, two screens from the fine',
            'deciding_facts': ['due date on the loan', 'scan-in date in the return log'],
            'options': ['Waived', 'Upheld', 'Reduced'],
        },
    }


def run(*tasks) -> dict:
    return tl.lint([(t['id'], t, None) for t in tasks])


def rules(res, tid, verdict=None) -> set:
    return {r for r, v, _ in res[tid] if verdict is None or v == verdict}


def one(mut, tid='fine-dispute-1') -> dict:
    t = clean()
    mut(t)
    return run(t)[tid]


def test_clean_hard_task_is_green():
    res = run(clean())
    assert res['fine-dispute-1'] == [] and tl.verdict(res['fine-dispute-1']) == 'GREEN'
    assert check_tasks.counted_actions(clean()) == 16


# ---------------------------------------------------------------- one planted defect per rule

def _short(t):   # 14 counted golden actions, scrolls added do not count
    t['golden'] = [s for s in t['golden'] if not s.get('click') in ('Done', 'Back to Account')] + [{'scroll': 1}] * 5


def _walk(t):
    t['goal'] = 'Click the Fines tab for account ACC-2041 and press the Close Dispute button.'


def _walk_one(t):
    t['goal'] = 'Resolve the fine dispute on member account ACC-2041 from its history tab.'


def _long_red(t):
    t['goal'] = 'Resolve the fine dispute on member account ACC-2041 ' + 'with care ' * 62


def _long_warn(t):
    t['goal'] = 'Resolve the fine dispute on member account ACC-2041 ' + 'with care ' * 47


def _sentences(t):     # 9 sentences
    t['goal'] = 'Resolve dispute ACC-2041. ' + 'Be careful. ' * 8


def _sentences_warn(t):  # 8 sentences: real HAB hard goals run to 8
    t['goal'] = 'Resolve dispute ACC-2041. ' + 'Be careful. ' * 7


def _walk_open_set(t):
    t['goal'] = 'For member account ACC-2041, open the Fines section, set Resolution to the right value and save it.'


def _walk_field(t):
    t['goal'] = 'For member account ACC-2041, go to the Fines tab, fill the Resolution field and save it.'


def _quoted_run(t):
    t['goal'] += ' Add the note "return scanned back before the due date" to it.'


def _tab_padding(t):   # 14 real actions plus Tab / Shift+Tab presses, which do not count
    _short(t)
    t['golden'] += [{'key': 'Tab'}] * 3 + [{'key': 'Shift+Tab'}]


def _bool_decision(t):   # the decision as a true/false comparison: the literal is the answer
    t['evals'][0].update(query="disputes[?account=='ACC-2041'].resolution | [0] == 'Waived'", expected_value=True)


def _flag_decision(t):   # a bare flag (as HAB writes them): the option settled_outcome names is the answer
    t['evals'][0].update(query="disputes[?account=='ACC-2041'].waived | [0]", expected_value=True)


def _flag_answer_given(t):
    _flag_decision(t)
    _answer_given(t)


def _count_decision(t):   # neither a string option nor a flag
    t['evals'][0].update(query="length(disputes[?account=='ACC-2041'].holds)", expected_value=0)


def _bool_answer_given(t):
    _bool_decision(t)
    _answer_given(t)


def _decision_not_an_option(t):
    t['evals'][0]['expected_value'] = 'Forgiven'


def _no_decision(t):
    t['evals'][0]['points'] = 2


def _two_decisions(t):
    t['evals'][1]['points'] = 3


def _answer_given(t):
    t['goal'] = 'Mark the fine on member account ACC-2041 as waived and close the dispute.'


def _answer_given_list(t):
    t['evals'][0]['expected_value'] = ['Upheld', 'Waived']
    t['goal'] = 'Close the dispute on account ACC-2041; the fine is waived per history.'


def _options_listed(t):
    # the decision is an on-screen choice (a click), so its options are visible: the goal never lists them
    t['golden'] = [{'click': s['option']} if 'select' in s else s for s in t['golden']]
    t['goal'] = 'Decide whether the fine on account ACC-2041 is upheld or reduced, and close the dispute.'


def _options_native(t):
    # a native select too: its control is built as the recording shows it opened, never listed in the goal
    t['goal'] = 'Decide whether the fine on account ACC-2041 is upheld or reduced, and close the dispute.'


def _choices_announced(t):   # names none of metadata.options, yet announces a list of choices
    t['golden'] = [{'click': s['option']} if 'select' in s else s for s in t['golden']]
    t['goal'] = ('Resolve the open fine dispute on member account ACC-2041. The choices are: Escalate to Branch; Refer '
                 'to Collections; Hold for Review; Send Letter. Close it.')


RUBRICS = [{'type': 'llm_judge', 'rubric': 'The note states when the item came back', 'points': 1},
           {'type': 'llm_judge', 'rubric': 'The note states why the fine is waived', 'points': 1}]


def _note_dictated(t):
    t['evals'][3]['contains_value'] = '03/02/2026'   # TL22: the note's copied fact is checked
    t['golden'][12] = {'fill': 'Resolution note', 'text': 'Loan L-7731 was scanned in on 03/02/2026 before its due date'}
    t['evals'] += RUBRICS
    t['goal'] += ' Note that loan L-7731 was scanned in on 03/02/2026 before its due date.'


def _note_values_given(t):
    t['evals'][3]['contains_value'] = '03/02/2026'   # TL22: the note's copied fact is checked
    t['golden'][12] = {'fill': 'Resolution note', 'text': 'Scanned in 03/02/2026, two days before the due date 03/04/2026'}
    t['evals'] += RUBRICS
    t['goal'] += ' The scan-in was 03/02/2026 and the due date 03/04/2026.'


def _note_cites_opened_id(t):   # the dispute the golden opens is named, so only the date counts
    t['evals'][3]['contains_value'] = '03/02/2026'   # TL22: the note's copied fact is checked
    t['golden'][12] = {'fill': 'Resolution note', 'text': 'Dispute D-118 reviewed against the scan-in of 03/02/2026'}
    t['evals'] += RUBRICS
    t['goal'] += ' The dispute is D-118; the scan-in was 03/02/2026.'


def _rule_given(t):
    t['goal'] = ('Resolve the open fine dispute on member account ACC-2041: waive it only if the item came back on time, '
                 'and close it.')


def _checklist(t):
    t['goal'] = ('Resolve the open fine dispute on member account ACC-2041. Review the loan, the return log, the hold '
                 'history, the fee schedule and the branch calendar, and close it.')


def _note_facts(t):
    t['goal'] += ' Leave a note that cites the loan number, the due date and the scan-in date.'


def _short_quote(t):
    t['goal'] += ' Title the note "Dispute reviewed today".'


def _facts_given(t):
    t['metadata']['deciding_facts'] = ['due date 03/04/2026 on loan L-7731', 'scan-in date 03/02/2026 in the return log']
    t['goal'] += ' The loan was due 03/04/2026 and scanned in 03/02/2026.'


def _options_pattern(t):
    del t['metadata']['options']
    t['goal'] = 'Decide if the fine on account ACC-2041 stands, drops, or halves, and close the dispute.'


def _no_facts(t):
    del t['metadata']['deciding_facts']


def _one_fact(t):
    t['metadata']['deciding_facts'] = ['due date on the loan']


def _blank_rationale(t):
    t['metadata']['outcome_basis'] = '  '


def _blank_rationale_placeholder(t):
    t['metadata']['outcome_basis'] = 'x'


def _what_makes_it_hard_tbd(t):
    t['metadata']['what_makes_it_hard'] = 'TBD: fill me in'


def _facts_placeholder(t):
    t['metadata']['deciding_facts'] = ['x', 'y']


def _no_options(t):
    del t['metadata']['options']


def _one_option(t):
    t['metadata']['options'] = ['Waived']


def _no_negative(t):
    del t['evals'][2]


def _trap_only(t):     # a != on the task's own record is the trap check, not a collateral check
    t['evals'][2] = {'type': 'jmespath', 'query': "disputes[?account=='ACC-2041'].resolution | [0] != 'Upheld'",
                     'expected_value': True, 'points': 1, 'description': 'not upheld (usual route); nothing else'}


def _golden_deletes(t):  # no removal verb in the goal, but the golden path deletes something
    t['goal'] = 'Resolve the open fine dispute on member account ACC-2041 with the outcome its account history supports.'
    t['golden'][-3] = {'click': 'Delete Hold'}
    del t['evals'][2]


def _view_padding(t):
    t['evals'] += [{'type': 'jmespath', 'query': f'signals.viewed.p{i}', 'expected_value': True, 'points': 2,
                    'description': 'page viewed'} for i in range(3)]


def _leak(t):
    t['goal'] = 'For account ACC-2041, read the return log of the disputed loan and resolve the dispute.'


@pytest.mark.parametrize('mut,rule,verdict', [
    (_short, 'TL1', 'WARN'), (_tab_padding, 'TL1', 'WARN'),
    (_walk, 'TL2', 'RED'), (_walk_open_set, 'TL2', 'RED'), (_walk_field, 'TL2', 'RED'), (_walk_one, 'TL2', 'WARN'),
    (_long_red, 'TL2', 'RED'), (_long_warn, 'TL2', 'WARN'), (_sentences, 'TL2', 'RED'),
    (_sentences_warn, 'TL2', 'WARN'), (_quoted_run, 'TL2', 'RED'),
    (_no_decision, 'TL3', 'RED'), (_two_decisions, 'TL3', 'RED'), (_answer_given, 'TL3', 'RED'),
    (_answer_given_list, 'TL3', 'RED'), (_count_decision, 'TL3', 'RED'), (_bool_answer_given, 'TL3', 'RED'),
    (_flag_answer_given, 'TL3', 'RED'),
    (_decision_not_an_option, 'TL3', 'RED'),
    (_options_listed, 'TL4', 'RED'), (_options_native, 'TL4', 'RED'), (_choices_announced, 'TL4', 'RED'),
    (_rule_given, 'TL18', 'RED'), (_checklist, 'TL19', 'RED'), (_note_facts, 'TL20', 'RED'),
    (_short_quote, 'TL2', 'WARN'),
    (_note_dictated, 'TL16', 'RED'), (_note_values_given, 'TL16', 'RED'),
    (_note_cites_opened_id, 'TL16', 'WARN'), (_facts_given, 'TL17', 'RED'),
    (_no_facts, 'TL5', 'RED'), (_one_fact, 'TL5', 'RED'), (_blank_rationale, 'TL5', 'WARN'),
    (_blank_rationale_placeholder, 'TL5', 'WARN'), (_what_makes_it_hard_tbd, 'TL5', 'WARN'), (_facts_placeholder, 'TL5', 'RED'),
    (_no_options, 'TL5', 'RED'), (_one_option, 'TL5', 'RED'),
    (_no_negative, 'TL6', 'RED'), (_trap_only, 'TL6', 'RED'), (_golden_deletes, 'TL6', 'RED'),
    (_view_padding, 'TL7', 'WARN'), (_leak, 'TL9', 'WARN'),
])
def test_each_rule_fires_on_its_defect(mut, rule, verdict):
    fs = one(mut)
    assert {(r, v) for r, v, _ in fs} == {(rule, verdict)}, fs


def test_without_options_a_listing_goal_warns_beside_the_tl5_red():
    assert {(r, v) for r, v, _ in one(_options_pattern)} == {('TL4', 'WARN'), ('TL5', 'RED')}


@pytest.mark.parametrize('mut', [_bool_decision, _flag_decision])
def test_a_true_false_decision_with_options_and_no_leak_is_green(mut):
    assert one(mut) == []


@pytest.mark.parametrize('mut', [_bool_answer_given, _flag_answer_given])
def test_a_true_false_answer_in_the_goal_is_named_without_its_value(mut):
    msgs = ' '.join(m for _, _, m in one(mut))
    assert 'appears in the goal' in msgs and 'Waived' not in msgs and 'waived' not in msgs


def test_tl6_needs_a_removal_or_dispatch_in_the_goal_or_golden():
    t = clean()
    del t['evals'][2]
    t['goal'] = 'Resolve the open fine dispute on member account ACC-2041 with the outcome its account history supports.'
    assert run(t)['fine-dispute-1'] == []   # its golden clicks Close Dispute: a dialog close is not a removal


@pytest.mark.parametrize('query', ["length(disputes[?account!='ACC-2041' && status=='closed'])",
                                   "disputes[?account!='ACC-2041'].resolution"])
def test_tl6_a_check_on_other_records_passes(query):
    t = clean()
    t['evals'][2]['query'] = query
    assert run(t)['fine-dispute-1'] == []


# ---------------------------------------------------------------- TL8 copies

def test_same_record_is_a_copy():
    a, b = clean(tid='a'), clean(answer='Upheld', tid='b')
    b['goal'] = 'Settle the dispute for ACC-2041.'
    b['golden'] = b['golden'][::-1]
    res = run(b, a)
    assert rules(res, 'a') == set() and rules(res, 'b', 'RED') == {'TL8'}
    assert 'copy of an earlier task (a: same record)' in res['b'][0][2]


def test_same_work_and_answer_on_another_record_is_a_copy():
    # 0.53.2: a workflow keeps up to 3 flow tasks with the recorded result; the 4th and later are copies
    res = run(clean(tid='a'), clean(rec='ACC-3310', tid='b'), clean(rec='ACC-4502', tid='c'),
              clean(rec='ACC-5120', tid='d'), clean(rec='ACC-6230', tid='e'))
    assert rules(res, 'a') == rules(res, 'b') == rules(res, 'c') == set() and rules(res, 'd') == rules(res, 'e') == {'TL8'}
    assert all('(a: same work and same answer' in res[k][0][2] for k in ('d', 'e'))


def test_same_template_on_another_record_with_another_answer_is_not_a_copy():
    res = run(clean(tid='a'), clean(rec='ACC-3310', answer='Upheld', tid='b'))
    assert res == {'a': [], 'b': []}


def test_empty_goldens_are_never_the_same_work():
    a, b = clean(rec='ACC-3310', tid='a'), clean(rec='ACC-4502', tid='b')
    a['golden'] = b['golden'] = []
    res = run(a, b)
    assert 'TL8' not in rules(res, 'a') | rules(res, 'b') and rules(res, 'b') == {'TL1'}


@pytest.mark.parametrize('query', ["disputes[?state=='open'].resolution | [0]",
                                   "disputes[?status=='In review' && account=='{rec}'].resolution | [0]",
                                   "disputes[?status=='On hold - review'].resolution | [0]"])
def test_a_field_name_or_status_literal_is_not_a_record(query):
    a, b = clean(rec='ACC-3310', tid='a'), clean(rec='ACC-4502', answer='Upheld', tid='b')
    for t, rec in ((a, 'ACC-3310'), (b, 'ACC-4502')):
        t['evals'][0]['query'] = query.format(rec=rec)
    res = run(a, b)   # no copy; a decision read with no record filter is TL21's defect
    want = set() if '{rec}' in query else {'TL21'}
    assert rules(res, 'a') == rules(res, 'b') == want, res


def test_bool_decisions_with_different_answers_are_not_copies():
    a, b = clean(rec='ACC-3310', tid='a'), clean(rec='ACC-4502', answer='Upheld', tid='b')
    for t, rec, ans in ((a, 'ACC-3310', 'Waived'), (b, 'ACC-4502', 'Upheld')):
        t['evals'][0].update(query=f"disputes[?account=='{rec}'].resolution | [0] == '{ans}'", expected_value=True)
    assert run(a, b) == {'a': [], 'b': []}
    c, d = clean(rec='ACC-5120', tid='c'), clean(rec='ACC-6230', tid='d')
    for t in (a, b, c, d):   # the same flag with the same value on the same work: 3 flow tasks, then a copy
        t['evals'][0].update(query=f"disputes[?account=='{t['id']}'].waived | [0]", expected_value=True)
        t['goal'] = 'Resolve the open fine dispute on this member account and close it as its history supports.'
    assert 'TL8' not in rules(run(a, b, c), 'c')
    res = run(a, b, c, d)
    assert rules(res, 'd') == {'TL8'} and 'TL8' not in rules(res, 'a') | rules(res, 'b') | rules(res, 'c')
    assert any('at most 3 flow tasks' in m for r, _, m in res['d'] if r == 'TL8')


def test_two_tasks_on_the_same_record_stay_copies():
    a, b = clean(rec='ACC-3310', tid='a'), clean(rec='ACC-3310', answer='Upheld', tid='b')
    assert 'TL8' in rules(run(a, b), 'b')


# ---------------------------------------------------------------- CLI, evidence, check_tasks

def _project(tmp_path, *tasks) -> Path:
    d = tmp_path / 'clone' / 'tasks'
    d.mkdir(parents=True)
    for t in tasks:
        (d / f'{t["id"]}.json').write_text(json.dumps(t))
    return tmp_path


def test_cli_green_and_red_write_evidence_and_never_print_values(tmp_path, capsys):
    root = _project(tmp_path, clean(tid='a'))
    assert tl.main([str(root)]) == 0
    ev = (root / 'clone' / 'evidence' / 'task_lint' / 'task_lint.txt').read_text().splitlines()
    assert ev[0] == 'GREEN a' and ev[-1].startswith('RESULT: GREEN')
    bad = clean(tid='b')
    _answer_given(bad)
    (root / 'clone' / 'tasks' / 'b.json').write_text(json.dumps(bad))
    capsys.readouterr()
    assert tl.main([str(root), '--task', 'b']) == 1
    out = capsys.readouterr().out
    assert out.startswith('RED b | RED TL3') and 'Waived' not in out and 'waived' not in out
    ev = (root / 'clone' / 'evidence' / 'task_lint' / 'task_lint.txt').read_text().splitlines()
    assert ev[-1].startswith('RESULT: GREEN')   # c212: a --task run never writes the set's log
    assert tl.main([str(root)]) == 1
    ev = (root / 'clone' / 'evidence' / 'task_lint' / 'task_lint.txt').read_text().splitlines()
    assert ev[-1].startswith('RESULT: RED')
    capsys.readouterr()
    assert tl.main([str(root), '--json']) == 1
    data = json.loads(capsys.readouterr().out)
    assert data['result'] == 'RED' and [t['verdict'] for t in data['tasks']] == ['GREEN', 'RED']


def test_cli_tasks_dir(tmp_path, capsys):
    d = tmp_path / 'ws' / 'tasks'
    d.mkdir(parents=True)
    (d / 'a.json').write_text(json.dumps(clean(tid='a')))
    (d / 'x.json').write_text('{not json')
    assert tl.main([str(tmp_path / 'out'), '--tasks-dir', str(d)]) == 1
    assert 'RED x | RED TL0' in capsys.readouterr().out
    # c212: tasks read from elsewhere are not the project's set, so its log (worklist item 3) is not written
    assert not (tmp_path / 'out' / 'clone' / 'evidence' / 'task_lint' / 'task_lint.txt').exists()


def test_check_tasks_accepts_metadata_and_floor_is_15():
    t = copy.deepcopy(clean())
    red, warn = check_tasks.schema_findings(t, t['id'])
    assert not [m for m in red + warn if 'metadata' in m]
    t['metadata'] = 'x'
    assert any('"metadata"' in m for m in check_tasks.schema_findings(t, t['id'])[0])
    assert check_tasks.MIN_ACTIONS == 15 and check_tasks.NAMES['V19'] == 'length 15-80'


def test_sequencing_words_alone_are_prose_not_a_walk():
    t = clean()
    t['goal'] = ('First resolve the open fine dispute on member account ACC-2041, then close it, and finally confirm '
                 'nothing else changed.')
    assert 'TL2' not in rules(run(t), 'fine-dispute-1')
