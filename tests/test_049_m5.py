"""One control per label. A step's target is also counted with the copies scrolled out of view inside a
scrolling panel, which an agent sees once it scrolls there (narrower than the accessibility tree: transparent, clipped
or off-canvas copies are not counted).

(i)   two same-label buttons in one scrollable dialog, one scrolled out, golden nth 0 = the visible one: ambiguous
      (the base walker passed it); the same with no nth, and with fields;
(ii)  a same-label twin that is display:none, inside a closed <dialog>, in a hidden tab panel, aria-hidden, inert or
      [hidden]: no finding;
(iii) every golden in tests/fixtures and the zoo apps the suite walks: no step newly ambiguous."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'bench-clone' / 'skills' / 'validate-benchmark' / 'scripts'))
sys.path.insert(0, str(HERE))
import walk_golden as wg  # noqa: E402

CFG = {'zoom': 1, 'min_target_px': 16}

# a dialog whose body scrolls: the first "Apply" sits off the bottom of the scrolled body, the second is in view
SCROLLED = """<!doctype html><html><body><div role="dialog" aria-label="Edit" style="position:fixed;top:40px;left:40px;width:400px">
<div id="body" style="height:200px;overflow:auto">
  <div style="height:120px">Top of form</div>
  <label>Reason <input aria-label="Reason"></label>
  <div style="height:900px">Long section</div>
  <button onclick="document.body.dataset.hit='low'">Apply</button>
  <label>Reason <input aria-label="Reason"></label>
</div>
<button onclick="document.body.dataset.hit='top'" style="display:block">Apply</button>
</div><script>document.getElementById('body').scrollTop = 0;</script></body></html>"""


@pytest.fixture(scope='module')
def browser():
    pw, b = wg.open_browser()
    yield b
    b.close()
    pw.stop()


def _resolve(browser, html, step):
    page = wg.new_page(browser, {'viewport': [800, 600]})
    try:
        page.set_content(html)
        loc, why = wg.resolve(page, step)
        return (None if loc is None else loc.evaluate('e => e.outerHTML.slice(0, 60)'), why)
    finally:
        page.context.close()


@pytest.mark.parametrize('step', [{'click': 'Apply', 'nth': 0}, {'click': 'Apply'}])
def test_i_scrolled_out_twin_is_ambiguous(browser, step):
    loc, why = _resolve(browser, SCROLLED, step)
    assert loc is None and why.startswith('ambiguous'), (loc, why)
    assert 'share this label' in why and 'off-screen' in why, why


def test_i_scrolled_out_field_twin_is_ambiguous(browser):
    loc, why = _resolve(browser, SCROLLED, {'fill': 'Reason'})
    assert loc is None and why.startswith('ambiguous') and 'off-screen' in why, why


def test_i_nth_picking_the_same_element_under_both_counts_is_accepted(browser):
    # both "Apply" buttons in view: nth 1 is the second under either count
    html = '<!doctype html><body><button>Apply</button><button>Apply</button></body>'
    loc, why = _resolve(browser, html, {'click': 'Apply', 'nth': 1})
    assert loc is not None and why is None, why


OFF = '<div style="height:100px;overflow:auto"><div style="height:1500px"></div>{}</div>'
HIDDEN_TWINS = {
    'display-none': '<button style="display:none">Apply</button>',
    'closed-dialog': '<dialog><button>Apply</button></dialog>',
    'hidden-tab-panel': '<div role="tablist"><button role="tab">One</button></div><div role="tabpanel" hidden><button>Apply</button></div>',
    # scrolled out of a scroll box (so the base walker does not count it either), and hidden from the tree
    'aria-hidden': OFF.format('<div aria-hidden="true"><button>Apply</button></div>'),
    # inert is not here: a locator still counts an inert copy as visible and enabled (0.51, test_051_walker_parity)
    'hidden-attr': '<button hidden>Apply</button>',
    'template': '<template><button>Apply</button></template>',
    'closed-select-option': '<select aria-label="Pick"><option>One</option><option>Apply</option></select>',
}


@pytest.mark.parametrize('twin', sorted(HIDDEN_TWINS))
def test_ii_twin_not_in_the_accessibility_tree_is_no_finding(browser, twin):
    html = f'<!doctype html><body>{HIDDEN_TWINS[twin]}<button>Apply</button></body>'
    loc, why = _resolve(browser, html, {'click': 'Apply'})
    assert loc is not None and why is None, (twin, why)


def test_iii_no_fixture_golden_step_is_newly_ambiguous(browser):
    """Every golden step of the zoo apps (tests/fixtures/zoo, zoo_dynamic_app) resolves as before: the walk passes."""
    import json

    from bench_common import Env
    import test_049_m1 as m1
    import test_clean_dynamic as tcd
    from zoo_dynamic_app import make_server, url
    zoo_cfg = json.loads((HERE / 'fixtures' / 'zoo-clone' / 'config.json').read_text())
    zoo_tasks = [json.loads(p.read_text()) for p in sorted((HERE / 'fixtures' / 'zoo-clone' / 'tasks').glob('*.json'))]
    dyn_tasks = list(tcd.CLEAN) + list(tcd.DEFECT.values())
    srv = make_server()
    found = []
    try:
        with m1._zoo() as zbase:
            for base, cfg0, tasks in ((zbase, zoo_cfg, zoo_tasks), (url(srv), {'viewport': [1280, 720]}, dyn_tasks)):
                cfg = {**cfg0, 'base_url': base, 'agent_actions': []}
                for t in tasks:
                    res, _ = wg.run_walk(browser, cfg, Env(base), t, t.get('golden') or [], keep_going=True)
                    found += [f'{t["id"]}: {f}' for f in res['failures'] if 'ambiguous' in f]
    finally:
        srv.shutdown()
    assert not found, found


# a split view. The left panel scrolls (50 rows, each with its own "Open", scrolled to row 30) and the
# right pane has one more "Open". The copies are not all in one panel, so nth counts the copies on screen (0.48):
# the scrolled-out rows share the target row's own panel (or, for the right pane, lie outside its container), so
# each nth names one control and the count mismatch is a WARN, never the finding
SPLIT = ''.join(f'<div style="height:40px">Pt {i} <button onclick="document.body.dataset.hit=\'{i}\'">Open</button></div>' for i in range(50))
SPLIT = f"""<!doctype html><body style="margin:0"><div style="display:flex;height:100vh">
<div id="L" style="width:300px;overflow:auto">{SPLIT}</div>
<div style="flex:1"><button onclick="document.body.dataset.hit='R'">Open</button></div></div>
<script>document.getElementById('L').scrollTop = 1200;</script></body>"""


def test_p1_split_view_rows_are_named_by_on_screen_nth(browser):
    page = wg.new_page(browser, {'viewport': [800, 600]})
    try:
        page.set_content(SPLIT)
        page.wait_for_timeout(100)
        got = []
        for nth in range(16):
            loc, why = wg.resolve(page, {'click': 'Open', 'nth': nth})
            assert loc is not None and why is None, (nth, why)
            got.append(loc.evaluate("e => e.getAttribute('onclick').split(\"'\")[1]"))
            assert 'scrolled out of view' in (getattr(loc, '_wg_warn', '') or ''), (nth, getattr(loc, '_wg_warn', None))
        assert got == [str(i) for i in range(30, 45)] + ['R'], got
        res = wg.do_step(page, {'click': 'Open', 'nth': 15}, {'agent_actions': []})   # the walker's own click
        assert res['ok'] and page.evaluate('() => document.body.dataset.hit') == 'R' and res.get('warn'), res
    finally:
        page.context.close()
