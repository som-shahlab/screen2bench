"""A wheel scroll past the page's edge pulls the content elastically and springs it back on the compositor
(macOS Chromium). The page's scroll offset reads the same throughout, so a click sent right after lands tens of pixels
off its target and is lost. The walker waits until real pointer input lands where it did a moment before. The case
fails without the fix on macOS; on a platform with no elastic overscroll it passes either way. Also: when the second golden
replay fails an eval the first passes, V10 names the step that did not land."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "validate-benchmark" / "scripts"))
import walk_golden as wg  # noqa: E402

PAGE = """<!doctype html><body style="margin:0"><header style="height:44px;background:#ddd">
<input type=search aria-label=Search style="width:100%;height:40px"></header>
<button id=c style="height:30px;margin-left:300px">Clear</button><div style="height:3000px"></div><script>
window.done = false; document.getElementById('c').onclick = () => { window.done = true; };</script>"""

CFG = {'viewport': (1000, 700)}


@pytest.fixture(scope="module")
def browser():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.mark.parametrize('start', [0, 400, 0, 400])
def test_click_after_a_wheel_past_the_top_lands(browser, start):
    ctx = browser.new_context(viewport={'width': 1000, 'height': 700})
    try:
        page = ctx.new_page()
        wg.track_requests(page)
        page.set_content(PAGE)
        page.evaluate(f'scrollTo(0, {start})')   # as an app's navigate() does before the golden scrolls up
        wg.settle(page)
        assert wg.do_step(page, {'scroll': -3000}, CFG)['ok']
        r = wg.do_step(page, {'click': 'Clear'}, CFG, wait_ms=600)
        assert r['ok'], r
        assert page.evaluate('window.done') is True, 'the click after the scroll landed off its target'
    finally:
        ctx.close()


@pytest.mark.parametrize('start', [0, 400])
def test_pointer_lands_on_target_once_a_wheel_past_the_top_returns(browser, start):
    """Once the scroll step returns, pointer input lands within 1 px of where it is sent. With the 200 ms floor alone, or
    a guard that returns at its first reading, it lands 3 to 8 px off while the content springs back (macOS)."""
    ctx = browser.new_context(viewport={'width': 1000, 'height': 700})
    try:
        page = ctx.new_page()
        wg.track_requests(page)
        page.set_content('<!doctype html><body style="margin:0"><div style="height:3000px"></div><script>window.got = [];'
                         "addEventListener('mousemove', (e) => window.got.push(e.clientY), true);</script>")
        page.evaluate(f'scrollTo(0, {start})')
        wg.settle(page)
        assert wg.do_step(page, {'scroll': -3000}, CFG)['ok']
        page.evaluate('window.got = []')
        page.mouse.move(300, 360)
        got = page.evaluate('() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(window.got))))')
        assert got and abs(got[-1] - 360) <= 1, got
    finally:
        ctx.close()


def test_pointer_still_returns_on_a_page_with_no_moves(browser):
    ctx = browser.new_context(viewport={'width': 400, 'height': 300})
    try:
        page = ctx.new_page()
        page.set_content('<p>x</p>')
        wg._pointer_still(page, (100, 100), budget_ms=2000)   # returns, does not raise
    finally:
        ctx.close()


def test_lost_evals_lists_only_evals_the_first_replay_passes():
    a = {'evals': [{'i': 0, 'ok': True, 'desc': 'a'}, {'i': 1, 'ok': False, 'desc': 'b'}, {'i': 2, 'ok': True, 'desc': 'c'}]}
    b = {'evals': [{'i': 0, 'ok': True, 'desc': 'a'}, {'i': 1, 'ok': False, 'desc': 'b'}, {'i': 2, 'ok': False, 'desc': 'c'}]}
    assert wg._lost_evals(a, b) == ['c']
    assert wg._lost_evals(a, None) == []


def test_landing_step_names_the_step_that_set_the_leaf_last():
    start = {'r': {'active': True, 'n': 0}}
    snaps = [{'r': {'active': True, 'n': 1}}, {'r': {'active': True, 'n': 1}}, {'r': {'active': False, 'n': 1}},
             {'r': {'active': False, 'n': 1}}]
    assert wg._landing_step(start, snaps, [('r', 'active')]) == 3
    assert wg._landing_step(start, snaps, [('r', 'missing')]) is None
