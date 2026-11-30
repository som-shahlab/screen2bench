"""Replay behaviour: CSS zoom, smooth-scroll keys, drag, select failures, the click/label interface, and the
ambiguity message."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / 'bench-clone' / 'skills' / 'validate-benchmark' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import walk_golden as wg  # noqa: E402
from timing_budget import SLACK  # noqa: E402

CFG = {'base_url': 'about:blank', 'viewport': [1280, 720], 'zoom': 1.0, 'agent_actions': ['drag', 'hover']}

DRAGS = """
<div id="card" tabindex="0" style="width:120px;height:40px;background:#cde">Card</div>
<div id="zone" style="width:200px;height:80px;margin-top:20px;background:#eee">Done</div>
<div id="file" draggable="true" style="width:120px;height:40px;margin-top:20px;background:#dec">File</div>
<div id="bin" style="width:200px;height:80px;margin-top:20px;background:#eee">Archive bin</div>
<script>
window.moves = 0;
card.addEventListener('pointerdown', () => { window.dragging = true; });
document.addEventListener('pointermove', () => { if (window.dragging) window.moves++; });
document.addEventListener('pointerup', (e) => {
  if (window.dragging && document.elementFromPoint(e.clientX, e.clientY) === zone) window.dropped = 'pointer';
  window.dragging = false; });
bin.addEventListener('dragover', (e) => e.preventDefault());
bin.addEventListener('drop', (e) => { e.preventDefault(); window.dropped5 = true; });
</script>"""

ZOOM = """<style>html{zoom:0.711}</style>
<label for="note">Patient note</label><input id="note">
<button onclick="window.saved = note.value">Save</button>
<ul><li><a href="#" onclick="window.opened=0">Open</a></li><li><a href="#" onclick="window.opened=1">Open</a></li>
<li><a href="#" onclick="window.opened=2">Open</a></li></ul>
<button onclick="window.behind=1">Behind</button>
<div style="position:fixed;left:0;top:0;width:100%;height:0;background:rgba(0,0,0,.4)" id="bar"></div>
""" + DRAGS + """<div style="height:1600px"></div><button onclick="window.far=1">Far down</button>"""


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


def test_css_zoom_form_list_drag_and_scroll_replay(page):
    put(page, ZOOM)
    steps = [{'fill': 'Patient note', 'text': 'stable'}, {'click': 'Save'}, {'click': 'Open', 'nth': 2},
             {'drag': 'Card', 'to': 'Done'}, {'drag': 'File', 'to': 'Archive bin'}, {'click': 'Far down'}]
    for s in steps:
        r = wg.do_step(page, s, CFG)
        assert r['ok'], (s, r)
    got = page.evaluate('[window.saved, window.opened, window.dropped, window.dropped5, window.far]')
    assert got == ['stable', 2, 'pointer', True, 1]


def test_css_zoom_covered_target_still_fails(page):
    put(page, ZOOM)
    page.evaluate("() => { bar.style.height = '100%'; }")
    r = wg.do_step(page, {'click': 'Behind'}, CFG, wait_ms=300)
    assert not r['ok'] and 'covered' in r['error'] and page.evaluate('window.behind') is None


def test_drag_moves_in_several_steps(page):
    put(page, DRAGS)
    r = wg.do_step(page, {'drag': 'Card', 'to': 'Done'}, CFG)
    assert r['ok'], r
    assert page.evaluate('window.dropped') == 'pointer' and page.evaluate('window.moves') >= 5


@pytest.mark.parametrize('how', ['css', 'js'])
def test_scroll_key_returns_after_scrolling_stops(page, how):
    style = '<style>html{scroll-behavior:smooth}</style>' if how == 'css' else ''
    script = '' if how == 'css' else """<script>
document.addEventListener('keydown', (e) => { if (e.key !== 'End') return; e.preventDefault();
  const y0 = scrollY, y1 = document.documentElement.scrollHeight - innerHeight, t0 = performance.now();
  const step = (t) => { const k = Math.min(1, (t - t0) / 400); scrollTo(0, y0 + (y1 - y0) * k); if (k < 1) requestAnimationFrame(step); };
  requestAnimationFrame(step); });</script>"""
    put(page, style + '<div style="height:5000px">tall</div>' + script)
    r = wg.do_step(page, {'key': 'End'}, CFG)
    assert r['ok'], r
    y, end = page.evaluate('[scrollY, document.documentElement.scrollHeight - innerHeight]')
    assert abs(y - end) <= 1, f'step returned at scrollY {y}, scrolling ends at {end}'


def test_select_on_custom_listbox_fails_at_once(page):
    put(page, '<span id="l">Priority</span><button aria-haspopup="listbox" aria-labelledby="l">Normal</button>'
              '<ul role="listbox" hidden><li role="option">High</li></ul>')
    t0 = time.monotonic()
    r = wg.do_step(page, {'select': 'Priority', 'option': 'High'}, CFG)
    assert not r['ok'] and 'native <select> only' in r['error'] and 'click' in r['error']
    assert time.monotonic() - t0 < 1 * SLACK


def test_native_select_unknown_option_fails_at_once_naming_options(page):
    put(page, '<label for="s">Status</label><select id="s"><option>New</option><option>Held</option></select>')
    t0 = time.monotonic()
    r = wg.do_step(page, {'select': 'Status', 'option': 'Closed'}, CFG)
    assert not r['ok'] and "'New'" in r['error'] and "'Held'" in r['error']
    assert time.monotonic() - t0 < 1 * SLACK


def test_click_by_visible_text_nth_counts_disabled_and_ambiguity_message(page):
    put(page, '<button disabled>Open</button><button onclick="window.o=1">Open</button><h2>Open</h2>')
    r = wg.do_step(page, {'click': 'Open'}, CFG, wait_ms=300)
    # a disabled control is not actionable: the one enabled control is the target, with a WARN
    assert r['ok'] and 'disabled' in r.get('warn', '') and page.evaluate('window.o') == 1, r
    page.evaluate('window.o = undefined')
    # reading independence: with disabled controls not counted, nth 1 names nothing, so the step fails
    r = wg.do_step(page, {'click': 'Open', 'nth': 1}, CFG, wait_ms=300)
    assert not r['ok'] and r['error'].startswith('ambiguous across readings') and page.evaluate('window.o') is None
    r = wg.do_step(page, {'click': 'Open', 'nth': 0}, CFG, wait_ms=300)
    assert not r['ok'] and 'disabled' in r['error']


@pytest.mark.parametrize('html', ['<label for="f">Member ID</label><input id="f">', '<input id="f" aria-label="Member ID">',
                                  '<span id="lb">Member ID</span><input id="f" aria-labelledby="lb">'])
def test_fill_resolves_by_label(page, html):
    put(page, html)
    r = wg.do_step(page, {'fill': 'Member ID', 'text': 'A-17'}, CFG)
    assert r['ok'], r
    assert page.evaluate('f.value') == 'A-17'
