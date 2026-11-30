"""With every same-label copy in one scrolling panel, a step's nth counts the copies in page order
(in view and scrolled out). A golden author's `nth 0` often means the copy on screen; when nth picks a copy scrolled
out of view while another copy is on screen, the walk prints one WARN naming the on-screen copy's nth. It never holds
and never changes which element is acted on.

(i)   two same-label buttons in a scrolling panel, the first scrolled out above, golden nth 0 -> exactly one WARN
      naming nth 1, and the click still hits the first copy;
(ii)  nth 1 picking the on-screen copy -> no WARN;
(iii) every copy on screen -> no WARN."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'bench-clone' / 'skills' / 'validate-benchmark' / 'scripts'))
sys.path.insert(0, str(HERE))
import walk_golden as wg  # noqa: E402
from bench_common import Env  # noqa: E402
from test_049_m1 import Log, page_server  # noqa: E402

SAVE = "(e) => fetch('/api/save', {method: 'POST', body: JSON.stringify({count: e})})"
# a long form in a scrolling panel, opened scrolled to its bottom: the first "Apply" is scrolled out above
LONG = f"""<!doctype html><html><body style="margin:0"><header style="height:50px">Placeholder record</header>
<main id="m" style="position:fixed;top:50px;bottom:0;left:0;right:0;overflow-y:auto">
  <button type="button" onclick="({SAVE})('first')">Apply</button>
  <div style="height:2400px">Placeholder fields</div>
  <button type="button" onclick="({SAVE})('second')">Apply</button>
</main><script>m.scrollTop = m.scrollHeight;</script></body></html>"""
# both copies in view inside the same panel
SHORT = f"""<!doctype html><html><body style="margin:0">
<main id="m" style="height:300px;overflow-y:auto">
  <button type="button" onclick="({SAVE})('first')">Apply</button>
  <div style="height:100px">Placeholder fields</div>
  <button type="button" onclick="({SAVE})('second')">Apply</button>
</main></body></html>"""

CASES = {
    'i-nth0-picks-scrolled-out': (LONG, 0, 'first', 1),
    'ii-nth1-picks-on-screen': (LONG, 1, 'second', None),
    'iii-all-on-screen': (SHORT, 0, 'first', None),
}


@pytest.mark.parametrize('case', sorted(CASES))
def test_nth_picking_an_off_screen_copy_over_an_on_screen_one_warns(case):
    import check_tasks
    html, nth, hits, use = CASES[case]
    task = {'id': 'nth-warn', 'goal': 'Apply the placeholder change.', 'start': '/', 'max_steps': 20, 'seed': 0,
            'golden': [{'click': 'Apply', 'nth': nth}],
            'evals': [{'type': 'jmespath', 'query': 'count', 'expected_value': hits}]}
    srv = page_server(html)
    base = f'http://127.0.0.1:{srv.server_address[1]}'
    cfg = {'base_url': base, 'replay_urls': [base], 'replay_workers': 1, 'viewport': [800, 600]}
    try:
        pw, browser = wg.open_browser()
        try:   # the walk output (walk_golden's own walk)
            res, ev = wg.run_walk(browser, {**cfg, 'agent_actions': []}, Env(base), task, task['golden'])
        finally:
            browser.close()
            pw.stop()
        with tempfile.TemporaryDirectory(prefix='nthwarn-') as d:   # the replay rows check_tasks prints per task
            root = Path(d)
            (root / 'clone' / 'tasks').mkdir(parents=True)
            (root / 'clone' / 'config.json').write_text(json.dumps(cfg))
            (root / 'clone' / 'tasks' / 'nth-warn.json').write_text(json.dumps(task))
            rows = wg.check_counterexamples(root, [task], Log())
    finally:
        srv.shutdown()
    assert res['ok'] and wg._full(ev), (res, ev)   # the action hits the copy nth names, as before
    warns = [r for r in rows if r['task'] == 'nth-warn' and r['check'] == 'V2' and r['verdict'] == 'WARN']
    assert not [r for r in rows if r['task'] == 'nth-warn' and r['verdict'] == 'RED'], rows
    assert 'nth-warn' in check_tasks.passed_replay(rows), rows   # a WARN never takes the task out of the replayed set
    if use is None:
        assert res['warns'] == [] and not warns, (res['warns'], warns)   # the walk reports its WARNs: none here
        return
    want = (f"step 1 click 'Apply': nth {nth} picks the copy scrolled out of view (copy {nth + 1} of 2 in page order), "
            f'not the one on screen; if you meant the one on screen, use nth {use}')
    assert res['warns'] == [want], res['warns']
    assert len(warns) == 1 and warns[0]['msg'] == want, warns
    assert f'WARN {check_tasks._line(warns[0])}' == f'WARN nth-warn V2: {want}'
