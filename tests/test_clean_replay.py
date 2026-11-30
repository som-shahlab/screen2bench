"""Golden-step replay on a tiny local zoo app: real input at 1280x720, exact accessible names over all roles,
ambiguous names refused, invisible or disabled targets never clicked, no force and no script-dispatched events."""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / 'bench-clone' / 'skills' / 'validate-benchmark' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import walk_golden as wg  # noqa: E402
from timing_budget import SLACK  # noqa: E402
from bench_common import Env  # noqa: E402

SEED = {'fax': '', 'status': 'new', 'sent': False, 'query': '', 'ghost': False, 'locked': False, 'opened': 0}

HOME = """<!doctype html><html><head><title>Zoo</title></head><body>
<h1>Zoo orders</h1>
<nav><a href="/order">Order R2</a></nav>
<label for="fax">Fax number</label><input id="fax">
<label for="st">Status</label><select id="st"><option value="new">New</option><option value="sent">Sent</option><option value="held">Held</option></select>
<label for="q">Search</label><input id="q">
<button id="send">Send</button>
<button id="o1">Open</button><button id="o2">Open</button>
<button id="ghost" style="visibility:hidden">Ghost</button>
<div role="button" id="lock" aria-disabled="true" tabindex="0">Lock</div>
<button id="off" disabled>Archive</button>
<p id="msg"></p>
<script>
const post = (o) => fetch('/api/update', {method: 'POST', body: JSON.stringify(o)});
fax.addEventListener('change', () => post({fax: fax.value}));
st.addEventListener('change', () => post({status: st.value}));
q.addEventListener('keydown', (e) => { if (e.key === 'Enter') post({query: q.value}).then(() => { msg.textContent = 'searched'; }); });
send.addEventListener('click', () => post({sent: true, fax: fax.value}));
ghost.addEventListener('click', () => post({ghost: true}));
lock.addEventListener('click', () => post({locked: true}));
o1.addEventListener('click', () => post({opened: 1}));
o2.addEventListener('click', () => post({opened: 2}));
</script></body></html>"""

POLL = """<!doctype html><html><head><title>Poll</title></head><body><h1>Inbox</h1><p id="n">0</p>
<button id="save">Save draft</button>
<script>
let n = 0;
setTimeout(function poll() { fetch('/__bench/health').then(() => { n += 1; document.getElementById('n').textContent = n; setTimeout(poll, 1000); }); }, 1000);
setTimeout(function tick() { setTimeout(tick, 1000); }, 1000);
setInterval(() => fetch('/__bench/health'), 1000);
save.addEventListener('click', () => setTimeout(() => fetch('/api/update', {method: 'POST', body: JSON.stringify({saved: true})}), 600));
</script></body></html>"""

DEBOUNCE = """<!doctype html><html><head><title>Draft</title></head><body><button id="b">Save note</button>
<script>
// lodash-style trailing debounce: when a call arrives during the wait, the timer re-arms from inside its own callback
function debounce(fn, wait) {
  let timer = null, last = 0;
  const expired = () => { const since = Date.now() - last; if (since < wait) { timer = setTimeout(expired, wait - since); } else { timer = null; fn(); } };
  return () => { last = Date.now(); if (timer === null) timer = setTimeout(expired, wait); };
}
const save = debounce(() => fetch('/api/update', {method: 'POST', body: JSON.stringify({noted: true})}), 500);
b.addEventListener('click', () => { save(); setTimeout(save, 300); });
setTimeout(function poll() { fetch('/__bench/health').then(() => setTimeout(poll, 1000)); }, 200);
</script></body></html>"""

ORDER = """<!doctype html><html><head><title>Order</title></head><body><h1>Order detail</h1>
<a href="/">Back</a></body></html>"""


def make_server():
    state = {'s': json.loads(json.dumps(SEED))}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype='application/json'):
            data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            n = int(self.headers.get('Content-Length') or 0)
            return json.loads(self.rfile.read(n) or b'{}') if n else {}

        def do_GET(self):
            if self.path == '/__bench/state':
                return self._send(200, state['s'])
            if self.path == '/__bench/health':
                return self._send(200, {'ok': True})
            if self.path in ('/', '/order', '/poll', '/debounce'):
                return self._send(200, {'/': HOME, '/order': ORDER, '/poll': POLL, '/debounce': DEBOUNCE}[self.path], 'text/html')
            self._send(404, {'error': 'not found'})

        def do_POST(self):
            body = self._body()
            if self.path == '/__bench/reset':
                state['s'] = json.loads(json.dumps(SEED))
                return self._send(200, {'ok': True})
            if self.path == '/__bench/clock':
                return self._send(200, {'ok': True})
            if self.path == '/api/update':
                state['s'].update(body)
                return self._send(200, {'ok': True})
            self._send(404, {'error': 'not found'})

    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture(scope='module')
def zoo():
    srv = make_server()
    base = f'http://127.0.0.1:{srv.server_address[1]}'
    cfg = {'base_url': base, 'viewport': [1280, 720], 'zoom': 1.0, 'agent_actions': []}
    try:
        pw, browser = wg.open_browser()
    except Exception as e:  # browser binaries missing on this machine
        srv.shutdown()
        pytest.skip(f'chromium unavailable: {e}')
    yield cfg, Env(base), browser
    browser.close()
    pw.stop()
    srv.shutdown()


@pytest.fixture
def page(zoo):
    cfg, env, browser = zoo
    env.reset(0)
    p = wg.new_page(browser, cfg)
    wg.open_path(p, cfg, '/')
    yield p
    p.context.close()


def test_viewport_is_1280x720(page):
    assert page.viewport_size == {'width': 1280, 'height': 720}


def test_golden_steps_replay_with_real_input(zoo):
    cfg, env, browser = zoo
    task = {'id': 'zoo-1', 'seed': 0, 'start': '/', 'evals': [
        {'type': 'jmespath', 'query': 'fax', 'expected_value': '555-0142'},
        {'type': 'jmespath', 'query': 'status', 'expected_value': 'held'},
        {'type': 'jmespath', 'query': 'query', 'expected_value': 'R2'},
        {'type': 'jmespath', 'query': 'sent', 'expected_value': True}]}
    steps = [{'fill': 'Fax number', 'text': '555-0142'}, {'select': 'Status', 'option': 'Held'},
             {'fill': 'Search', 'text': 'R2'}, {'key': 'Enter'}, {'click': 'Send', 'role': 'button'}]
    res, ev = wg.run_walk(browser, cfg, env, task, steps)
    assert res['ok'], res['failures']
    assert ev['score'] == 1.0, ev
    assert [s['ok'] for s in res['steps']] == [True] * 5
    assert res['steps'][1]['native'] is True
    click = res['steps'][4]
    assert click['hit'] == 'self' and click['box'] and click['box'][2] > 0


def test_click_link_navigates(page, zoo):
    r = wg.do_step(page, {'click': 'Order R2'}, zoo[0])
    assert r['ok'], r
    assert page.url.endswith('/order')


def test_ambiguous_name_is_reported_and_nth_picks_one(page, zoo):
    cfg, env, _ = zoo
    r = wg.do_step(page, {'click': 'Open'}, cfg, wait_ms=500)
    assert not r['ok'] and 'ambiguous' in r['error']
    assert env.state()['opened'] == 0
    r = wg.do_step(page, {'click': 'Open', 'nth': 1}, cfg, wait_ms=500)
    assert r['ok'], r
    assert env.state()['opened'] == 2


def test_role_does_not_hide_a_same_named_element(page, zoo):
    # Matches count over all controls; a role key alone does not make shared text unambiguous.
    page.evaluate("() => { const a = document.createElement('a'); a.href = '#'; a.textContent = 'Send'; document.body.prepend(a); }")
    r = wg.do_step(page, {'click': 'Send', 'role': 'button'}, zoo[0], wait_ms=500)
    assert not r['ok'] and 'ambiguous' in r['error']


@pytest.mark.parametrize('name,key', [('Ghost', 'ghost'), ('Lock', 'locked'), ('Archive', None)])
def test_invisible_or_disabled_target_is_not_clicked(page, zoo, name, key):
    cfg, env, _ = zoo
    t0 = time.monotonic()
    r = wg.do_step(page, {'click': name}, cfg, wait_ms=600)
    assert not r['ok']
    assert ('disabled' in r['error']) if name != 'Ghost' else ('no visible' in r['error'])
    assert time.monotonic() - t0 < 5
    if key:
        assert env.state()[key] is False


def test_extra_action_needs_config(page, zoo):
    r = wg.do_step(page, {'hover': 'Send'}, zoo[0])
    assert not r['ok'] and 'agent_actions' in r['error']
    r = wg.do_step(page, {'hover': 'Send'}, {**zoo[0], 'agent_actions': ['hover']})
    assert r['ok'], r


def test_no_force_and_no_script_dispatch(page, zoo, monkeypatch):
    from playwright.sync_api import ElementHandle, Locator, Page
    calls = []
    for cls in (Locator, Page, ElementHandle):
        for meth in ('click', 'fill', 'hover', 'select_option', 'drag_to', 'tap', 'check', 'set_checked'):
            if hasattr(cls, meth):
                orig = getattr(cls, meth)

                def spy(self, *a, _orig=orig, _m=meth, **kw):
                    calls.append((_m, kw))
                    return _orig(self, *a, **kw)
                monkeypatch.setattr(cls, meth, spy)
        monkeypatch.setattr(cls, 'dispatch_event', lambda *a, **k: pytest.fail('dispatch_event used'))
    for step in ({'fill': 'Fax number', 'text': '1'}, {'select': 'Status', 'option': 'Sent'}, {'click': 'Send'}):
        assert wg.do_step(page, step, zoo[0])['ok']
    assert calls and all(('force' not in kw and 'no_wait_after' not in kw) for _, kw in calls)
    src = (SCRIPTS / 'walk_golden.py').read_text()
    assert not re.search(r'force\s*=|dispatch_event|dispatchEvent|\.click\(\)\s*[;}]|new (Mouse|Keyboard|Input)Event', src)


def test_gestures_count_fill_and_select_as_two():
    # V1: click the field, then type; open the list, then pick
    assert wg.gestures([{'click': 'a'}, {'fill': 'b', 'text': 'x'}, {'key': 'Enter'}, {'select': 's', 'option': 'o'}]) == 6


@pytest.mark.parametrize('kind,text', [('range', '7')])
def test_special_inputs_take_real_keyboard_input(page, zoo, kind, text):
    page.set_content(f'<label for=f>Field</label><input id=f type={kind} min=0 max=10>'
                     "<script>window.tr=[];f.addEventListener('input',e=>tr.push(e.isTrusted));</script>")
    r = wg.do_step(page, {'fill': 'Field', 'text': text}, zoo[0])
    assert r['ok'], r
    assert page.evaluate('f.value') == text
    assert page.evaluate('tr') and all(page.evaluate('tr'))


@pytest.mark.parametrize('kind,text', [('date', '2026-11-13'), ('time', '14:30'), ('month', '2026-11'), ('week', '2026-W46'),
                                       ('datetime-local', '2026-11-13T09:05')])
def test_segmented_native_inputs_refuse_typed_text(page, zoo, kind, text):
    # a native date/time field splits its value into segments: keyboard typing of the stored text does not fill it
    page.set_content(f'<label for=f>Field</label><input id=f type={kind}>')
    r = wg.do_step(page, {'fill': 'Field', 'text': text}, zoo[0])
    assert not r['ok'] and 'use a text field that takes the golden text as typed' in r['error'], r
    assert page.evaluate('f.value') == ''


def test_color_input_is_refused(page, zoo):
    page.set_content('<label for=f>Tint</label><input id=f type=color>')
    r = wg.do_step(page, {'fill': 'Tint', 'text': '#ff0000'}, zoo[0])
    assert not r['ok'] and 'color' in r['error']


def test_visible_text_wins_and_icon_buttons_use_their_name(page, zoo):
    # The task interface: a click names the control's visible text; a control with no visible text falls back to its
    # exact accessible name.
    page.set_content('<button aria-label="Close" onclick="window.c=1">X</button>'
                     '<button aria-label="Settings" onclick="window.d=1"><svg width="16" height="16"><rect width="16" height="16"/></svg></button>')
    assert not wg.do_step(page, {'click': 'Close'}, zoo[0], wait_ms=300)['ok']
    # reading independence: "X" is not its accessible name ("Close"), so no reading-independent click names it
    r = wg.do_step(page, {'click': 'X'}, zoo[0], wait_ms=300)
    assert not r['ok'] and 'accessible name' in r['error'] and page.evaluate('window.c') is None
    assert wg.do_step(page, {'click': 'Settings'}, zoo[0])['ok'] and page.evaluate('window.d') == 1


def test_pollers_do_not_block_a_debounced_save(page, zoo):
    cfg, env, _ = zoo
    wg.open_path(page, cfg, '/poll')
    page.wait_for_timeout(1200)  # let the pollers start
    t0 = time.monotonic()
    r = wg.do_step(page, {'click': 'Save draft'}, cfg)
    dt = time.monotonic() - t0
    print(f'poller page step: {dt * 1000:.0f} ms')
    assert r['ok'], r
    assert env.state().get('saved') is True, 'the 600 ms debounced save had not run when the step returned'
    assert dt < 1.0 * SLACK, f'step took {dt:.2f}s: a poller held it'


def test_settle_follows_a_debounce_that_rearms_itself(page, zoo):
    # The save fires about 800 ms after the click, from a timer the debounce re-armed inside its own callback.
    cfg, env, _ = zoo
    wg.open_path(page, cfg, '/debounce')
    t0 = time.monotonic()
    r = wg.do_step(page, {'click': 'Save note'}, cfg)
    dt = time.monotonic() - t0
    print(f'debounce step: {dt * 1000:.0f} ms')
    assert r['ok'], r
    assert env.state().get('noted') is True, 'the re-armed debounced save had not finished when the step returned'
    assert dt < wg.TIMER_HORIZON_MS / 1000 + 0.5 * SLACK


def test_forty_step_golden_is_fast_when_nothing_is_pending(page, zoo):
    # Speed budget: a task has 20 to 80 golden steps, so per-step overhead multiplies. settle returns once the page is
    # quiet (no request started by the step in flight, no DOM change for QUIET_MS); it never sleeps a fixed time.
    import statistics
    cfg, env, _ = zoo
    opts = ['Held', 'Sent', 'New']
    steps = []
    for i in range(8):
        steps += [{'fill': 'Fax number', 'text': f'555-01{i:02d}'}, {'select': 'Status', 'option': opts[i % 3]},
                  {'fill': 'Search', 'text': f'R{i}'}, {'key': 'Enter'}, {'click': 'Send', 'role': 'button'}]
    assert len(steps) == 40
    times = []
    for s in steps:
        t0 = time.monotonic()
        r = wg.do_step(page, s, cfg)
        times.append((time.monotonic() - t0) * 1000)
        assert r['ok'], (s, r)
    med, total = statistics.median(times), sum(times)
    p95 = sorted(times)[int(0.95 * len(times)) - 1]
    print(f'40-step golden: median {med:.0f} ms/step, p95 {p95:.0f} ms, total {total / 1000:.2f} s')
    st = env.state()
    assert st['fax'] == '555-0107' and st['status'] == opts[7 % 3].lower() and st['query'] == 'R7' and st['sent'] is True
    assert med < 300 * SLACK, f'median {med:.0f} ms per step'   # SLACK: tests/timing_budget.py
    assert total <= 15000 * SLACK, f'total {total:.0f} ms for 40 steps'
