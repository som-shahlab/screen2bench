"""task_lint 0.52 eval soundness: the metadata key is what_makes_it_hard; TL11 duplicate evals (RED), TL12 empty
expectations (RED), TL13 an order dictated by the goal (WARN), TL14 contains() on words the agent composes (WARN),
TL15 more than 15 jmespath evals (WARN), TL21 a list item read by position (RED), TL22 an unchecked typed value (RED),
TL23 evals differing only by list position (WARN). Each rule fires alone on its planted defect of the clean task."""
from __future__ import annotations

import inspect

import pytest

from test_0513c12_task_lint import RUBRICS, clean, one, run, tl  # noqa: F401  (sets sys.path for the scripts)


def pairs(fs) -> set:
    return {(r, v) for r, v, _ in fs}


# ---------------------------------------------------------------- metadata key rename

def test_the_hard_part_is_recorded_as_what_makes_it_hard():
    assert run(clean())['fine-dispute-1'] == []
    assert 'hard_element' not in inspect.getsource(tl)


def test_the_old_key_alone_no_longer_counts():
    def old_key(t):
        t['metadata']['hard_element'] = t['metadata'].pop('what_makes_it_hard')
    fs = one(old_key)
    assert pairs(fs) == {('TL5', 'WARN')} and 'what_makes_it_hard' in fs[0][2]   # 0.53.2: prose fields are advice


# ---------------------------------------------------------------- TL11 duplicate eval

def _dup_expected(t):   # the same query (other spacing) and the same expected value
    e = dict(t['evals'][1])
    e['query'] = e['query'].replace('|', '  |  ').replace('==', ' == ')
    t['evals'].append(e)


def _dup_contains(t):
    t['evals'].append(dict(t['evals'][3], points=1, description='note again'))


@pytest.mark.parametrize('mut', [_dup_expected, _dup_contains])
def test_tl11_a_repeated_eval_is_advice(mut):
    fs = one(mut)
    assert pairs(fs) == {('TL11', 'WARN')} and '(advice: the task stays checkable)' in fs[0][2], fs
    assert 'one eval per fact' in fs[0][2] and 'closed' not in fs[0][2] and 'on time' not in fs[0][2]


def test_tl11_same_query_other_expectation_is_not_a_duplicate():
    def other(t):
        t['evals'].append(dict(t['evals'][1], expected_value='open'))
    assert one(other) == []


def test_tl11_a_space_inside_a_literal_still_matters():
    def other(t):
        t['evals'].append(dict(t['evals'][1], query=t['evals'][1]['query'].replace('ACC-2041', 'ACC- 2041')))
    assert one(other) == []


# ---------------------------------------------------------------- TL12 empty expectation

@pytest.mark.parametrize('empty', [None, '', [], {}])
def test_tl12_an_empty_expected_value_is_advice(empty):
    def mut(t):
        t['evals'][1]['expected_value'] = empty
    fs = one(mut)
    assert pairs(fs) == {('TL12', 'WARN')} and '(advice: the task stays checkable)' in fs[0][2], fs
    assert 'the value it leaves' in fs[0][2]


@pytest.mark.parametrize('value', [0, False])
def test_tl12_zero_and_false_are_real_values(value):
    def mut(t):
        t['evals'][1]['expected_value'] = value
    assert one(mut) == []


def test_tl12_a_contains_only_eval_has_no_expected_value_to_judge():
    assert 'expected_value' not in clean()['evals'][3] and run(clean())['fine-dispute-1'] == []


# ---------------------------------------------------------------- TL13 order in the goal

@pytest.mark.parametrize('tail', [' Work the holds in the order they were placed.', ' Clear them In This Order.',
                                  ' Handle the holds in that order.', ' Take the holds one by one in date order.'])
def test_tl13_an_order_in_the_goal_warns(tail):
    def mut(t):
        t['goal'] += tail
    fs = one(mut)
    assert pairs(fs) == {('TL13', 'WARN')}, fs
    assert 'enforces that order' in fs[0][2]


def test_tl13_order_as_a_noun_is_fine():
    def mut(t):
        t['goal'] += ' The loan order is on the account.'
    assert one(mut) == []


# ---------------------------------------------------------------- TL14 contains on composed words

def _free_text(t, contains='two days before'):
    t['golden'][12] = {'fill': 'Resolution note', 'text': 'Return scanned back two days before the due date'}
    t['evals'][3]['contains_value'] = contains
    t['evals'] += [{'type': 'llm_judge', 'rubric': 'The note names the scan-in date.', 'points': 1},
                   {'type': 'llm_judge', 'rubric': 'The note says why the fine is set aside.', 'points': 1}]


def test_tl14_contains_on_words_only_the_agent_composes_warns():
    fs = one(_free_text)
    assert pairs(fs) == {('TL14', 'WARN')}, fs
    assert 'copied facts' in fs[0][2] and 'two days' not in fs[0][2]


def test_tl14_a_contains_on_words_the_goal_gives_is_fine():
    def mut(t):
        _free_text(t, contains='account history')
        t['golden'][12]['text'] = 'Return scanned back early per the account history log'
    assert one(mut) == []


def test_tl14_needs_a_rubric_task():
    def mut(t):
        _free_text(t)
        t['evals'] = [e for e in t['evals'] if e['type'] != 'llm_judge']
    assert 'TL14' not in {r for r, _, _ in one(mut)}


# ---------------------------------------------------------------- TL15 many evals

def _extra(n):
    def mut(t):
        t['evals'] += [{'type': 'jmespath', 'query': f"disputes[?account=='ACC-2041'].f{i} | [0]",
                        'expected_value': f'v{i}', 'points': 1, 'description': 'a field'} for i in range(n)]
    return mut


def test_tl15_more_than_15_jmespath_evals_warns():
    assert len(clean()['evals']) + 11 == 16
    fs = one(_extra(11))
    assert pairs(fs) == {('TL15', 'WARN')}, fs
    assert 'each eval is one change the agent makes' in fs[0][2]


def test_tl15_15_evals_are_fine():
    assert one(_extra(10)) == []


# ---------------------------------------------------------------- TL21 a record read by its position

@pytest.mark.parametrize('query', ['disputes[0].status', 'disputes[-1].status', 'disputes | [2].status',
                                   "disputes[?status=='closed'].status | [0]"])
def test_tl21_a_list_item_read_by_position_is_advice(query):
    def by_pos(t):
        t['evals'][1]['query'] = query
    fs = one(by_pos)
    assert pairs(fs) == {('TL21', 'WARN')} and '(advice: the task stays checkable)' in fs[0][2], fs
    assert "record key" in fs[0][2] and 'closed' not in fs[0][2]


@pytest.mark.parametrize('query,count', [('disputes[-1].status', 'length(disputes)'),
                                         ('disputes[-1].status', 'length( disputes )'),   # a count pairs with it
                                         ("disputes[?account=='acct_jones'].status | [0]", None)])   # a slug id
def test_tl21_a_counted_collection_or_a_record_filter_is_fine(query, count):
    def by_pos(t):
        t['evals'][1]['query'] = query
        if count:
            t['evals'].append({'type': 'jmespath', 'query': count, 'expected_value': 3, 'points': 1,
                               'description': 'no dispute added or removed'})
    assert one(by_pos) == []


# ---------------------------------------------------------------- TL22 every typed value is checked

def _code(t, *evals, fill=('Waiver code', 'WV-22')):
    t['golden'].insert(12, {'fill': fill[0], 'text': fill[1]})
    t['evals'] += list(evals)


@pytest.mark.parametrize('mut', [
    lambda t: _code(t),                                         # a short typed value nothing reads
    lambda t: t['evals'].pop(3),                                # the short note's contains check dropped
    lambda t: (t['golden'].__setitem__(12, {'fill': 'Resolution note', 'text': 'Return scanned in two days before the due date'}),
               t['evals'].pop(3), t['evals'].extend(RUBRICS)),   # a long note only rubrics read
])
def test_tl22_an_unchecked_typed_value_is_red(mut):
    fs = one(mut)
    assert pairs(fs) == {('TL22', 'RED')}, fs
    assert 'WV-22' not in fs[0][2] and 'on time' not in fs[0][2]


@pytest.mark.parametrize('mut', [
    lambda t: _code(t, {'type': 'jmespath', 'query': "disputes[?account=='ACC-2041'].code | [0]",
                        'expected_value': 'wv-22', 'points': 1, 'description': 'code saved'}),
    lambda t: _code(t, {'type': 'jmespath', 'query': "disputes[?account=='ACC-2041'].code | [0] == 'WV-22'",
                        'expected_value': True, 'points': 1, 'description': 'code saved'}),
    lambda t: _code(t, {'type': 'jmespath', 'query': "contains(disputes[?account=='ACC-2041'].codes | [0], 'WV-22')",
                        'expected_value': True, 'points': 1, 'description': 'code saved'}),
    lambda t: _code(t, {'type': 'jmespath', 'query': "disputes[?account=='ACC-2041'].days | [0]",
                        'expected_value': 22, 'points': 1, 'description': 'days saved'}, fill=('Days waived', '22')),
    lambda t: t['golden'].insert(1, {'fill': 'Password', 'text': 'desk-pass'}),   # a sign-in box changes nothing
    lambda t: t['golden'].insert(1, {'fill': 'Filter loans', 'text': 'L-7731'}),
])
def test_tl22_a_checked_or_non_saving_fill_is_fine(mut):
    assert one(mut) == []


# ---------------------------------------------------------------- TL23 evals that differ only by list position

def test_tl23_the_same_query_at_another_position_warns():
    def again(t):
        t['evals'].append(dict(t['evals'][1], query=t['evals'][1]['query'].replace('[0]', '[-1]')))
    fs = one(again)
    assert pairs(fs) == {('TL23', 'WARN')}, fs
