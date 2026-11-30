"""The walker re-finds a control the app re-rendered between finding it and acting on it, and a golden step
that throws the same error on three walks is one blocking V2 row naming the step (it holds the build and never parks).

(i)   a list re-rendered between resolve and fill: the fill lands in the field the step names (the base walker threw); a
      re-render that leaves the label on two fields fails the step as ambiguous (never fills the old position), and a
      node the app inserts before the action does not move the re-found element (it is pinned as a handle);
(ii)  a step that throws on every walk (a misspelt key): exactly one V2 RED naming the step and the error, class BAR
      (holds the build), nothing the park reader takes; a time-out or a browser that went away keeps its rerun class;
(iii) every golden in tests/fixtures and the zoo apps the suite walks: the element each step finds and the element
      it leaves focused are the same under the base walker (git e7b6687) and this one."""
from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SCRIPTS = REPO / 'bench-clone' / 'skills' / 'validate-benchmark' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / 'bench-clone' / 'hooks'))
import walk_golden as wg  # noqa: E402
from bench_common import Env  # noqa: E402

BASE_COMMIT = 'e7b6687'   # the walker before the re-find change
WG_REL = 'bench-clone/skills/verify-benchmark/scripts/walk_golden.py'   # its path at BASE_COMMIT


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def page_server(html: str):
    """One page at / plus the environment contract (/__bench/*), state {'count': <last saved>}."""
    st = {'count': ''}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body, ctype='application/json'):
            data = (body if isinstance(body, str) else json.dumps(body)).encode()
            self.send_response(200)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == '/__bench/state':
                return self._send(dict(st))
            if self.path == '/__bench/health':
                return self._send({'ok': True})
            return self._send(html, 'text/html')

        def do_POST(self):
            n = int(self.headers.get('Content-Length') or 0)
            body = json.loads(self.rfile.read(n) or b'{}') if n else {}
            if self.path == '/__bench/reset':
                st['count'] = ''
            elif self.path == '/api/save':
                st['count'] = body.get('count', '')
            self._send({'ok': True})

    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# ---------------------------------------------------------------- (i) a list re-rendered between resolve and fill

# focusing a field (the walker's click on it, before the fill) re-renders the list once with a row added on top: every
# element below moves two places in document order, so the base walker's fallback locator (body * nth k) is now an <li>
RERENDER = """<!doctype html><html><body><ul id="list"></ul>
<script>
let n = 0;
function render(extra) {
  list.innerHTML = (extra ? '<li><span>Row added</span></li>' : '')
    + ['First', 'Second', 'Third'].map((nm) => `<li><span>${nm} row</span> <input aria-label="${nm}"></li>`).join('');
  list.querySelectorAll('input').forEach((i) => i.addEventListener('focus', () => { if (!n++) render(true); }));
}
render(false);
</script></body></html>"""


def test_i_fill_after_list_rerender_lands_in_the_named_field():
    srv = page_server(RERENDER)
    pw, browser = wg.open_browser()
    try:
        page = wg.new_page(browser, {'viewport': [800, 600]})
        page.goto(f'http://127.0.0.1:{srv.server_address[1]}/')
        out = wg.do_step(page, {'fill': 'Second', 'text': 'hello'}, {'zoom': 1, 'min_target_px': 16})
        vals = page.evaluate("() => [...document.querySelectorAll('input')].map((i) => [i.getAttribute('aria-label'), i.value])")
        rows = page.evaluate("() => document.querySelectorAll('li').length")
    finally:
        browser.close()
        pw.stop()
        srv.shutdown()
    assert rows == 4, 'the fixture did not re-render'
    assert out['ok'], out
    assert vals == [['First', ''], ['Second', 'hello'], ['Third', '']], vals


# the re-render puts a second field labelled "Second" on top: the re-found step is ambiguous. The fill must fail the
# step with that reason, never type into whatever now sits at the old position (the base walker typed into "First")
TWIN = RERENDER.replace("'<li><span>Row added</span></li>'", '\'<li><span>Copy</span><input aria-label="Second"></li>\'')


def test_i_rerender_that_makes_the_label_ambiguous_fails_the_step_and_fills_nothing():
    assert TWIN != RERENDER
    srv = page_server(TWIN)
    pw, browser = wg.open_browser()
    try:
        page = wg.new_page(browser, {'viewport': [800, 600]})
        page.goto(f'http://127.0.0.1:{srv.server_address[1]}/')
        out = wg.do_step(page, {'fill': 'Second', 'text': 'hello'}, {'zoom': 1, 'min_target_px': 16}, wait_ms=1500)
        vals = page.evaluate("() => [...document.querySelectorAll('input')].map((i) => [i.getAttribute('aria-label'), i.value])")
    finally:
        browser.close()
        pw.stop()
        srv.shutdown()
    assert len(vals) == 4, 'the fixture did not re-render'
    assert not out['ok'] and 'ambiguous' in (out.get('error') or ''), out
    assert 're-rendered' in out['error'] and 'Second' in out['error'], out
    assert all(v == '' for _, v in vals), vals


class _InsertsBeforeAction:
    """The re-found locator, with the app inserting a node at the top of <body> after the walker found the element and
    before the action runs (a toast): a positional locator (body * nth k) then names another element."""
    def __init__(self, loc):
        self.loc, self.done = (loc, False)

    def _insert(self):
        if not self.done:
            self.done = True
            self.loc.page.evaluate("() => { const d = document.createElement('div'); d.textContent = 'Saved draft'; document.body.prepend(d); }")

    def element_handle(self, *a, **kw):
        h = self.loc.element_handle(*a, **kw)
        self._insert()
        return h

    def __getattr__(self, name):
        self._insert()
        return getattr(self.loc, name)


def test_i_the_refound_element_is_pinned_against_a_node_inserted_before_the_action(monkeypatch):
    calls, orig = ([], wg.locate)

    def spy(page, step, *a, **kw):
        loc, why = orig(page, step, *a, **kw)
        calls.append(step)
        return (_InsertsBeforeAction(loc) if len(calls) == 2 and loc is not None else loc, why)
    monkeypatch.setattr(wg, 'locate', spy)
    srv = page_server(RERENDER)
    pw, browser = wg.open_browser()
    try:
        page = wg.new_page(browser, {'viewport': [800, 600]})
        page.goto(f'http://127.0.0.1:{srv.server_address[1]}/')
        out = wg.do_step(page, {'fill': 'Second', 'text': 'hello'}, {'zoom': 1, 'min_target_px': 16}, wait_ms=1500)
        vals = page.evaluate("() => [...document.querySelectorAll('input')].map((i) => [i.getAttribute('aria-label'), i.value])")
        toast = page.evaluate("() => document.body.firstElementChild.textContent")
    finally:
        browser.close()
        pw.stop()
        srv.shutdown()
    assert len(calls) == 2 and toast == 'Saved draft', 'the step was not re-found, or nothing was inserted'
    assert out['ok'], out
    assert vals == [['First', ''], ['Second', 'hello'], ['Third', '']], vals


# ---------------------------------------------------------------- (ii) a step that throws on every walk

# a solvable task whose golden has a misspelt key name: Playwright raises "Unknown key" on every walk (not a time-out);
# the same raise as a walker fault, and a task must never ship without a passing golden
NUMBER = """<!doctype html><html><body><label for="c">Count</label><input id="c">
<button id="s">Save</button><p id="m"></p>
<script>s.addEventListener('click', () => fetch('/api/save', {method: 'POST', body: JSON.stringify({count: c.value})})
  .then((r) => r.json()).then(() => { m.textContent = 'Saved'; }));</script></body></html>"""


class Log(list):
    def __call__(self, m=''):
        self.append(m)


def test_ii_step_throwing_every_walk_is_one_blocking_row_never_parked():
    import build_hold
    import check_tasks
    srv = page_server(NUMBER)
    base = f'http://127.0.0.1:{srv.server_address[1]}'
    task = {'id': 'throws-thrice', 'goal': 'Set the count to 3 and save.', 'start': '/', 'max_steps': 20, 'seed': 0,
            'golden': [{'fill': 'Count', 'text': '3'}, {'key': 'Entr'}, {'click': 'Save'}],
            'evals': [{'type': 'jmespath', 'query': 'count', 'expected_value': '3'}]}
    try:
        with tempfile.TemporaryDirectory(prefix='walker-') as d:
            root = Path(d)
            (root / 'clone' / 'tasks').mkdir(parents=True)
            (root / 'clone' / 'config.json').write_text(json.dumps(
                {'base_url': base, 'replay_urls': [base], 'replay_workers': 1, 'viewport': [800, 600]}))
            (root / 'clone' / 'tasks' / 'throws-thrice.json').write_text(json.dumps(task))
            rows = wg.check_counterexamples(root, [task], Log())
    finally:
        srv.shutdown()
    mine = [r for r in rows if r['task'] == 'throws-thrice']
    reds = [r for r in mine if r['verdict'] == 'RED']
    assert len(reds) == 1 and reds[0]['check'] == 'V2', mine
    msg = reds[0]['msg']
    assert 'step 2' in msg and "key 'Entr'" in msg and 'Unknown key' in msg, msg   # the step and the error are named
    assert 'throws every walk: rewrite it with a unique label, or report a walker bug' in msg, msg
    assert check_tasks.red_class('V2', msg) == check_tasks.BAR, msg               # holds the build, never parks
    assert not [r for r in mine if r['verdict'] == 'WARN'], mine
    text = '\n'.join(f'{r["verdict"]} {check_tasks._line(r)}' for r in mine)
    assert not build_hold.PARK_RE.findall(text) and not build_hold.LEGACY_RE.findall(text), text


class _J:
    def __init__(self, i, err, error=None):
        self.res, self.error = ({'raised': {'i': i, 'error': err}}, error)


@pytest.mark.parametrize('jobs,want', [
    ([_J(2, 'Error: boom'), _J(2, 'Error: boom')], (2, 'Error: boom')),
    ([_J(2, 'Error: boom'), _J(3, 'Error: boom')], None),        # another step
    ([_J(2, 'Error: boom'), _J(2, 'Error: bang')], None),        # another error
    ([_J(2, 'TimeoutError: Timeout 5000ms exceeded'), _J(2, 'TimeoutError: Timeout 5000ms exceeded')], None),
    ([_J(2, 'Error: Target page, context or browser has been closed')] * 2, None),
    ([_J(2, 'Error: Protocol error (Runtime.callFunctionOn): Target closed.')] * 2, None),   # older Playwright
    ([_J(2, 'Error: Connection closed')] * 2, None),                                         # the driver pipe
    ([_J(2, 'Error: boom'), _J(2, 'Error: boom', error='no replay worker is left')], None),
])
def test_ii_only_the_same_non_timeout_throw_counts(jobs, want):
    assert wg._throws_alike(*jobs) == want


# ---------------------------------------------------------------- (iii) the same element choice before and after

def _old_walker():
    try:
        src = subprocess.run(['git', '-C', str(REPO), 'show', f'{BASE_COMMIT}:{WG_REL}'], capture_output=True,
                             text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip(f'git object {BASE_COMMIT} (the base walker) is not available')
    d = tempfile.mkdtemp(prefix='walker-base-')
    p = Path(d) / 'walk_golden_base.py'
    p.write_text(src)
    spec = importlib.util.spec_from_file_location('walk_golden_base', p)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except SyntaxError:   # the base walker's f-strings nest quotes, which only Python 3.12+ parses
        pytest.skip(f'the base walker ({BASE_COMMIT}) needs Python 3.12+ to parse')
    return mod


_DESC = """(e) => e ? [e.tagName, (e.getAttribute('aria-label') || e.innerText || e.value || '').trim().slice(0, 40),
  [...document.querySelectorAll('body *')].indexOf(e)] : null"""


def _choices(mod, browser, cfg, env, task) -> list:
    """Per golden step: the element locate() found and the element focused after the step (text + index)."""
    rec, orig = ([], mod.locate)

    def spy(page, step, *a, **kw):
        loc, why = orig(page, step, *a, **kw)
        rec.append(('found', json.dumps(step, sort_keys=True), loc.evaluate(_DESC) if loc is not None else why))
        return (loc, why)

    def obs(page, k):
        rec.append(('after', k, page.evaluate(f'() => ({_DESC})(document.activeElement)')))
    mod.locate = spy
    try:
        res, _ = mod.run_walk(browser, cfg, env, task, task.get('golden') or [], keep_going=True, observer=obs)
    finally:
        mod.locate = orig
    return [rec, [s['ok'] for s in res['steps']]]


@contextlib.contextmanager
def _zoo():
    port = _free_port()
    proc = subprocess.Popen([sys.executable, str(HERE / 'fixtures' / 'zoo' / 'server.py'), '--port', str(port), '--defects', ''],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=dict(os.environ))
    base = f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base + '/__bench/health', timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError('zoo server did not start')
        yield base
    finally:
        proc.kill()   # our own PID only
        proc.wait()


def test_iii_every_fixture_golden_picks_the_same_elements_before_and_after():
    old = _old_walker()
    import test_clean_dynamic as tcd
    from zoo_dynamic_app import make_server, url
    zoo_cfg = json.loads((HERE / 'fixtures' / 'zoo-clone' / 'config.json').read_text())
    zoo_tasks = [json.loads(p.read_text()) for p in sorted((HERE / 'fixtures' / 'zoo-clone' / 'tasks').glob('*.json'))]
    dyn_tasks = list(tcd.CLEAN) + list(tcd.DEFECT.values())
    assert zoo_tasks and dyn_tasks
    pw, browser = wg.open_browser()
    srv = make_server()
    diffs, walked = [], 0
    try:
        with _zoo() as zbase:
            for base, cfg0, tasks in ((zbase, zoo_cfg, zoo_tasks), (url(srv), {'viewport': [1280, 720]}, dyn_tasks)):
                cfg = {**cfg0, 'base_url': base, 'agent_actions': []}
                for t in tasks:
                    before = _choices(old, browser, cfg, Env(base), t)
                    after = _choices(wg, browser, cfg, Env(base), t)
                    walked += len(t.get('golden') or [])
                    if before != after:
                        diffs.append((t['id'], before, after))
    finally:
        browser.close()
        pw.stop()
        srv.shutdown()
    assert walked > 50
    assert not diffs, diffs[:1]
