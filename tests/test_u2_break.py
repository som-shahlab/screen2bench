"""Adversarial repros for walk_golden U2 (do_step/locate/settle/_candidates)."""
from __future__ import annotations
import sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / 'bench-clone' / 'skills' / 'validate-benchmark' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import walk_golden as wg  # noqa: E402

PAGES: dict[str, str] = {}

def P(body):
    return f'<!doctype html><html><head><title>t</title></head><body>{body}</body></html>'

PAGES['/overlay_select'] = P("""
<label for=st>Status</label><select id=st onchange="window.v=st.value"><option>New</option><option>Held</option></select>
<div id=ov style="position:fixed;inset:0;background:rgba(0,0,0,.5)">modal overlay</div>""")
PAGES['/date'] = P("""<label for=d>Due</label><input id=d type=date>
<script>window.tr=[];d.addEventListener('input',e=>tr.push(e.isTrusted));d.addEventListener('change',e=>tr.push(e.isTrusted));</script>""")
PAGES['/sel_trusted'] = P("""<label for=s>Kind</label><select id=s><option>A</option><option>B</option></select>
<script>window.tr=[];s.addEventListener('change',e=>tr.push(e.isTrusted));</script>""")
PAGES['/debounce'] = P("""<button id=b>Save</button><script>window.saved=false;
b.addEventListener('click',()=>setTimeout(()=>{saved=true; fetch('/x')},window.D||300));</script>""")
PAGES['/opacity_dup'] = P("""<button>Open</button><div style="opacity:0;pointer-events:none"><button>Open</button></div>""")
PAGES['/offscreen_dup'] = P("""<button>Open</button><nav style="position:fixed;left:0;top:0;transform:translateX(-200%)"><a href="#">Open</a></nav>""")
PAGES['/sronly_dup'] = P("""<button>Open</button><a href="#" style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)">Open</a>""")
PAGES['/div_dup'] = P("""<button id=b onclick="window.c='button'">Send</button><div onclick="window.c='div'" style="cursor:pointer">Send</div>""")
PAGES['/aria_vs_text'] = P("""<button aria-label="Close" onclick="window.c=1">X</button>""")
PAGES['/nth'] = P("""<button>Open</button><button>Open</button>""")
PAGES['/readonly'] = P("""<label for=r>Ref</label><input id=r readonly value=abc>""")
PAGES['/iframe'] = P("""<iframe srcdoc="<button>Go</button>"></iframe>""")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = PAGES.get(self.path, '{}').encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope='module')
def env():
    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cfg = {'base_url': f'http://127.0.0.1:{srv.server_address[1]}', 'viewport': [1280, 720], 'agent_actions': []}
    pw, br = wg.open_browser()
    yield cfg, br
    br.close(); pw.stop(); srv.shutdown()


def go(env, path):
    cfg, br = env
    p = wg.new_page(br, cfg)
    wg.open_path(p, cfg, path)
    return cfg, p


def test_select_under_modal_overlay_counts_as_success(env):
    cfg, p = go(env, '/overlay_select')
    r = wg.do_step(p, {'select': 'Status', 'option': 'Held'}, cfg, wait_ms=800)
    print(r, p.evaluate('window.v'))
    assert not r['ok'], f'select through a covering modal reported ok: {r}'


def test_date_fill_is_js_value_set(env):
    cfg, p = go(env, '/date')
    r = wg.do_step(p, {'fill': 'Due', 'text': '2026-11-13'}, cfg)
    tr = p.evaluate('window.tr')
    print(r, tr)
    # a native date field does not take its stored text typed as is: RED, and never a script-set value
    assert not r['ok'] and 'use a text field' in r['error'], r
    assert not tr and p.evaluate("document.getElementById('d').value") == '', f'date field was set by script: {tr}'


def test_select_native_is_the_documented_exception(env):
    # select_option is the one accepted script-set value: a headless browser never paints a native <select> popup.
    # It still runs only after the hit test (test_select_under_modal_overlay_counts_as_success) passes.
    cfg, p = go(env, '/sel_trusted')
    r = wg.do_step(p, {'select': 'Kind', 'option': 'B'}, cfg)
    assert r['ok'] and r['native'] and p.evaluate('s.value') == 'B'


def test_settle_returns_before_delayed_save(env):
    cfg, p = go(env, '/debounce')
    r = wg.do_step(p, {'click': 'Save'}, cfg)
    saved = p.evaluate('window.saved')
    print(r, saved)
    assert saved, 'do_step returned (settled) before the 300 ms deferred save ran'


@pytest.mark.parametrize('path', ['/opacity_dup', '/offscreen_dup', '/sronly_dup'])
def test_invisible_duplicate_makes_unique_name_ambiguous(env, path):
    cfg, p = go(env, path)
    r = wg.do_step(p, {'click': 'Open', 'role': 'button'}, cfg, wait_ms=500)
    print(path, r)
    if path == '/opacity_dup':
        # a copy hidden only visually stays in the accessibility tree and a Playwright locator counts it as visible
        assert not r['ok'] and wg.HIDDEN_TWIN in r['error'], f'{path}: a visually hidden twin was not counted: {r}'
    else:
        # 0.51: the hidden copy is a link and the visible control a button; a by-role lookup reaches buttons first, so
        # the link is never reached and is not a twin (same-kind offscreen/sr-only twins: test_051_walker_parity)
        assert r['ok'], f'{path}: a hidden copy of a later kind was counted: {r}'


def test_norole_duplicate_ignored(env):
    cfg, p = go(env, '/div_dup')
    r = wg.do_step(p, {'click': 'Send'}, cfg, wait_ms=500)
    print(r, p.evaluate('window.c'))
    assert not r['ok'], 'two visible "Send" controls (button + clickable div) accepted as unique'


def test_visible_text_used_when_accessible_name_differs(env):
    cfg, p = go(env, '/aria_vs_text')
    # V6 reading independence: its accessible name is "Close", so a
    # replayer reading names finds no "X"; the step fails under that reading and says so.
    r = wg.do_step(p, {'click': 'X'}, cfg, wait_ms=500)
    assert not r['ok'] and 'accessible name' in r['error'] and p.evaluate('window.c') is None, r


def test_fill_on_readonly_fails(env):
    cfg, p = go(env, '/readonly')
    r = wg.do_step(p, {'fill': 'Ref', 'text': 'x'}, cfg, wait_ms=500)
    assert not r['ok'] and 'read-only' in r['error'] and p.evaluate('r.value') == 'abc'


def test_iframe_target(env):
    cfg, p = go(env, '/iframe')
    r = wg.do_step(p, {'click': 'Go'}, cfg, wait_ms=500)
    assert not r['ok'] and 'no visible' in r['error']


def test_agent_view_target_with_nth(env):
    from agent_view import _target
    cfg, p = go(env, '/nth')
    el1 = _target(p, {'click': 'Open', 'nth': 1}, cfg)
    el_amb = _target(p, {'click': 'Open'}, cfg)
    r = wg.do_step(p, {'click': 'Open', 'nth': 1}, cfg)
    print('nth1', el1, 'no-nth', el_amb, 'do_step', r['ok'])
    assert el1 is not None, 'agent_view._target returns None for an nth step do_step accepts'
    assert el_amb is None, 'agent_view._target returns an element for an ambiguous name'


@pytest.mark.parametrize('delay', [600, 1500])
def test_settle_delay_bound(env, delay):
    import time
    cfg, p = go(env, '/debounce')
    p.evaluate(f'window.D={delay}')
    t0 = time.monotonic()
    r = wg.do_step(p, {'click': 'Save'}, cfg)
    dt = time.monotonic() - t0
    saved = p.evaluate('window.saved')
    print(delay, round(dt, 3), saved)
    assert saved, f'settled after {dt:.2f}s, before the {delay} ms deferred save'
