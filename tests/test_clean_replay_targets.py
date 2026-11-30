"""Replay behaviour: labels are click targets and count as one match with their control;
a role key never narrows a match; a click step must resolve to the same element under every reading of the
request's words; a select or fill costs two gestures; a covered target names what covers it; check_task reports keys outside the vocabulary and both step budgets."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / 'bench-clone' / 'skills' / 'validate-benchmark' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import walk_golden as wg  # noqa: E402

CFG = {'base_url': 'about:blank', 'viewport': [1280, 720], 'zoom': 1.0, 'agent_actions': []}


@pytest.fixture(scope='module')
def browser():
    try:
        pw, br = wg.open_browser()
    except Exception as e:
        pytest.skip(f'chromium unavailable: {e}')
    yield br
    br.close()
    pw.stop()


@pytest.fixture
def page(browser):
    p = wg.new_page(browser, CFG)
    yield p
    p.context.close()


def put(page, html):
    page.set_content(html)
    wg.settle(page)


# 1. labels are click targets

def test_click_textbox_label_focuses_it_then_fill_types(page):
    put(page, '<label for="n">Note</label><input id="n"><label for="c">City</label><input id="c">')
    r = wg.do_step(page, {'click': 'Note'}, CFG)
    assert r['ok'], r
    assert page.evaluate('document.activeElement.id') == 'n'
    assert wg.do_step(page, {'fill': 'Note', 'text': 'call back'}, CFG)['ok']
    assert page.evaluate('n.value') == 'call back'


def test_click_radio_label_selects_it(page):
    put(page, '<input type="radio" name="s" id="g" checked><label for="g">Ground</label>'
              '<input type="radio" name="s" id="a"><label for="a">Air</label>')
    assert wg.do_step(page, {'click': 'Air'}, CFG)['ok']
    assert page.evaluate('a.checked') is True and page.evaluate('g.checked') is False


def test_click_checkbox_label_checks_it_wrapped_or_for(page):
    put(page, '<label><input type="checkbox" id="x"> Gift wrap</label><input type="checkbox" id="y"><label for="y">Rush</label>')
    assert wg.do_step(page, {'click': 'Gift wrap'}, CFG)['ok'] and page.evaluate('x.checked') is True
    assert wg.do_step(page, {'click': 'Rush'}, CFG)['ok'] and page.evaluate('y.checked') is True


def test_label_and_its_control_are_one_match(page):
    # the control's accessible name is also its label text: still one match, under every reading
    put(page, '<label for="f">Fax</label><input id="f" aria-label="Fax">')
    loc, why = wg.resolve(page, {'click': 'Fax'})
    assert loc is not None, why


def test_label_text_shared_with_a_button_is_ambiguous(page):
    put(page, '<label for="n">Notes</label><input id="n"><button>Notes</button>')
    r = wg.do_step(page, {'click': 'Notes'}, CFG, wait_ms=300)
    assert not r['ok'] and r['error'].startswith('ambiguous: 2 visible matches'), r


# 2. a role key never narrows

def test_role_key_is_ignored(page):
    put(page, '<a href="#">Send</a><button onclick="window.s=1">Send</button>')
    r = wg.do_step(page, {'click': 'Send', 'role': 'button'}, CFG, wait_ms=300)
    assert not r['ok'] and 'ambiguous' in r['error']


# 3. reading independence

def test_disabled_twin_before_target_fails_with_nth(page):
    put(page, '<button disabled>Open</button><button onclick="window.o=1">Open</button>')
    r = wg.do_step(page, {'click': 'Open', 'nth': 1}, CFG, wait_ms=300)
    assert not r['ok'] and r['error'].startswith('ambiguous across readings') and 'disabled not counted' in r['error'], r
    assert page.evaluate('window.o') is None


def test_accessible_name_differs_from_text_while_twin_shows_it_fails(page):
    put(page, '<button aria-label="Close" onclick="window.x=1">X</button><button onclick="window.c=1">Close</button>')
    r = wg.do_step(page, {'click': 'Close'}, CFG, wait_ms=300)
    assert not r['ok'] and 'accessible name' in r['error'], r
    assert page.evaluate('window.c') is None


def test_same_kind_view_links_with_nth_pass(page):
    put(page, '<ul>' + ''.join(f'<li>Row {i} <a href="#" onclick="window.v={i}">View</a></li>' for i in range(4)) + '</ul>')
    r = wg.do_step(page, {'click': 'View', 'nth': 2}, CFG)
    assert r['ok'], r
    assert page.evaluate('window.v') == 2


@pytest.mark.parametrize('nth', [0, 1])
def test_link_and_button_sharing_text_with_nth_fail(page, nth):
    put(page, '<a href="#" onclick="window.l=1">Export</a><button onclick="window.b=1">Export</button>')
    r = wg.do_step(page, {'click': 'Export', 'nth': nth}, CFG, wait_ms=300)
    assert not r['ok'] and 'grouped by kind' in r['error'], r


def test_waiting_for_a_disabled_target_is_not_a_reading_failure(page):
    put(page, '<button id="b" disabled onclick="window.s=1">Save</button><script>setTimeout(() => b.disabled = false, 300)</script>')
    r = wg.do_step(page, {'click': 'Save'}, CFG, wait_ms=3000)
    assert r['ok'] and page.evaluate('window.s') == 1, r


# 4. gestures

def test_gestures_count_select_and_fill_as_two_and_everything_else_one():
    steps = [{'click': 'a'}, {'fill': 'b', 'text': 'x y'}, {'key': 'Enter'}, {'select': 's', 'option': 'o'}, {'scroll': 200}]
    assert wg.gestures(steps) == 7   # a fill is two as well


def test_step_cap_counts_fill_as_two(monkeypatch):
    golden = [{'fill': 'F', 'text': 'x'}] * 5 + [{'click': 'Go'}] * 5   # 15 gestures
    assert any('V1 step cap' in r for r in _static_reds(_task(golden, 29), monkeypatch))
    assert not any('V1 step cap' in r for r in _static_reds(_task(golden, 30), monkeypatch))


# a covered target names what covers it so a builder can search for it

def test_covered_target_names_the_covering_element(page):
    put(page, '<button onclick="window.b=1">Pay</button>'
              '<div id="veil" class="shield dim" style="position:fixed;inset:0;background:rgba(0,0,0,.3)">Loading, please wait for the server</div>')
    r = wg.do_step(page, {'click': 'Pay'}, CFG, wait_ms=300)
    assert not r['ok'] and "covered by <div#veil.shield.dim 'Loading, please wait for the s'>" in r['error'], r
    assert page.evaluate('window.b') is None


def test_covered_by_an_element_without_id_or_text(page):
    put(page, '<button>Pay</button><span class="shield" style="position:fixed;inset:0"></span>')
    r = wg.do_step(page, {'click': 'Pay'}, CFG, wait_ms=300)
    assert not r['ok'] and 'covered by <span.shield>' in r['error'], r


# 2 and 6. check_task static checks (no browser needed: the task is RED before any replay matters)

class Log(list):
    def __call__(self, m=''):
        self.append(m)


class FakeEnv:
    def start(self, *a):
        pass

    def state(self):
        return {'done': False}


def _static_reds(task, monkeypatch):
    monkeypatch.setattr(wg, 'run_walk', lambda *a, **k: ({'ok': False, 'failures': ['not walked'], 'steps': [], 'final_state': {}},
                                                         {'score': 0.0, 'evals': []}))
    return wg.check_task(None, {'base_url': 'about:blank'}, FakeEnv(), task, Log())


def _task(golden, max_steps):
    return {'id': 't', 'goal': 'g', 'start': '/', 'max_steps': max_steps, 'golden': golden,
            'evals': [{'type': 'jmespath', 'query': 'done', 'expected_value': True}]}


@pytest.mark.parametrize('extra', [{'role': 'button'}, {'hover': 'Help'}, {'drag': 'Card', 'to': 'Done'}, {'x': 10, 'y': 20}, {'position': [1, 2]}])
def test_off_vocabulary_keys_are_red(monkeypatch, extra):
    red = _static_reds(_task([{'click': 'Go', **extra}], 40), monkeypatch)
    assert any('V1' in r and 'outside the action vocabulary' in r and 'nth' in r for r in red), red


def test_scroll_amounts_are_not_coordinates(monkeypatch):
    red = _static_reds(_task([{'scroll': 1, 'x': 0, 'y': 300}], 40), monkeypatch)
    assert not any('vocabulary' in r for r in red), red


def test_step_cap_counts_select_as_two(monkeypatch):
    golden = [{'select': 'S', 'option': 'o'}] * 5 + [{'click': 'Go'}] * 5   # 15 gestures
    red = _static_reds(_task(golden, 29), monkeypatch)
    assert any('V1 step cap' in r for r in red), red
    assert not any('V1 step cap' in r for r in _static_reds(_task(golden, 30), monkeypatch))


def test_eighty_percent_rule_is_its_own_message(monkeypatch):
    golden = [{'click': 'Go'}] * 10
    red = _static_reds(_task(golden, 12), monkeypatch)   # 10 > 0.8 * 12 and 12 < 20
    assert any('over 80% of cap' in r for r in red) and any('V1 step cap' in r for r in red), red
    red = _static_reds(_task(golden, 20), monkeypatch)
    assert not any('of cap' in r or 'step cap' in r for r in red), red
