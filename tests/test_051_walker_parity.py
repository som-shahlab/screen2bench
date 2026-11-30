"""The golden walker resolves and acts as Playwright locators and real key events do, so a GREEN walk means
the task replays and a RED is a real fault. Each case below fails on 0.50.0 and passes here, except the poller cap,
which guards the sliding settle window (it fails only when the cap is removed)."""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "validate-benchmark" / "scripts"))
import walk_golden as wg  # noqa: E402
from timing_budget import SLACK  # noqa: E402

CHAIN = """<!doctype html><body><div id=app><button id=save>Save</button><button id=close>Close record</button></div><script>
window.done = false; window.ready = true;
document.getElementById('close').onclick = () => { if (window.ready) window.done = true; };
document.getElementById('save').onclick = () => {
  window.ready = false;   // the app ignores clicks until its next view is drawn
  fetch('/act', {method: 'POST'}).then((r) => r.json()).then(() => {
    history.pushState({}, '', '/view');
    return fetch('/view', {method: 'POST'}).then((r) => r.json());
  }).then(() => {
    document.getElementById('app').innerHTML = '<button id=close2>Close record</button>';
    document.getElementById('close2').onclick = () => { fetch('/close', {method: 'POST'}); window.done = true; };
  });
};
</script>"""

POLLER = """<!doctype html><body><button id=go>Start</button><p id=n>0</p><script>
let n = 0;
const poll = () => fetch('/poll').then((r) => r.text()).then(() => { n++; poll(); });
document.getElementById('go').onclick = () => fetch('/act', {method: 'POST'}).then((r) => r.json()).then(poll);
</script>"""

DELAY = {'/act': 0.1, '/view': 0.3, '/poll': 0.03}


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self):
        path = self.path.split('?')[0]
        time.sleep(DELAY.get(path, 0))
        body = (CHAIN if path in ('/', '/view') and self.command == 'GET' else POLLER if path == '/poller'
                else json.dumps({'ok': True})).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html' if body.startswith(b'<!') else 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _send


@pytest.fixture(scope="module")
def server():
    srv = ThreadingHTTPServer(('127.0.0.1', 0), _H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f'http://127.0.0.1:{srv.server_address[1]}'
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context(viewport={'width': 1000, 'height': 700})
    pg = ctx.new_page()
    wg.track_requests(pg)
    yield pg
    ctx.close()


CFG = {'viewport': (1000, 700)}


def step(page, s):
    return wg.do_step(page, s, CFG, wait_ms=600)


# 1. settle: a request sent by a handler of the action's own reply is the action's effect
def test_settle_waits_for_a_chained_request_and_rerender(page, server):
    page.goto(server + '/', wait_until='load')
    wg.settle(page)
    assert step(page, {'click': 'Save'})['ok']
    r = step(page, {'click': 'Close record'})
    assert r['ok'], r
    assert page.evaluate('window.done') is True, 'the click landed on the view the app was replacing'


def test_settle_cap_holds_against_a_poller_started_by_a_reply(page, server):
    page.goto(server + '/poller', wait_until='load')
    wg.settle(page)
    h = page.locator('#go')
    box = h.bounding_box()
    epoch = wg._arm(page)
    page.mouse.click(box['x'] + 5, box['y'] + 5)
    t0 = time.monotonic()
    wg.settle(page, budget_ms=8000, epoch=epoch, ignore=set())
    took = time.monotonic() - t0
    # the chain is followed (each poll is sent by the reply handler of the one before) up to the 4 s cap, not past it
    assert 3.5 <= took < 4.0 + 0.6 * SLACK, f'settle waited {took:.2f} s on a poller'   # cap 4 s, budget 8 s
    assert page.evaluate('n') > 3   # the poller did run (the chain was followed, then cut)


# 2. copies hidden only visually are in the accessibility tree and a locator counts them
@pytest.mark.parametrize('hide', ['opacity:0', 'position:absolute;left:-9999px',
                                  'position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)'])
def test_visually_hidden_twin_is_ambiguous(page, hide):
    page.set_content(f'<button>Save</button><button style="{hide}">Save</button>')
    loc, why = wg.locate(page, {'click': 'Save'}, {}, wait_ms=100)
    assert loc is None and wg.HIDDEN_TWIN in why and 'display:none' in why, why
    seen = sum(x.is_visible() for x in page.get_by_role('button', name='Save', exact=True).all())
    assert seen == 2   # Playwright's own visibility agrees


@pytest.mark.parametrize('html', [
    '<button>Save</button><button style="display:none">Save</button>',
    '<button>Save</button><button hidden>Save</button>',
    '<button>Save</button><button style="visibility:hidden">Save</button>',
])
def test_out_of_tree_copies_are_not_twins(page, html):
    page.set_content(html)
    loc, why = wg.locate(page, {'click': 'Save'}, {}, wait_ms=100)
    assert loc is not None, why


def test_inert_copy_is_still_a_twin(page):
    # inert does not take a copy out of a locator's count: it stays visible and enabled
    page.set_content('<button>Save</button><div inert><button style="opacity:0">Save</button></div>')
    loc, why = wg.locate(page, {'click': 'Save'}, {}, wait_ms=100)
    assert loc is None and wg.HIDDEN_TWIN in why and 'inert is not enough' in why, why
    found = page.get_by_role('button', name='Save', exact=True).all()
    assert [(x.is_visible(), x.is_enabled()) for x in found] == [(True, True), (True, True)]


@pytest.mark.parametrize('ghost', ['<a href="#" style="opacity:0">Save</a>',
                                   '<div style="opacity:0;cursor:pointer" onclick="1">Save</div>'])
def test_hidden_copy_of_a_later_kind_is_not_a_twin(page, ghost):
    # a by-role lookup finds the visible button first; a hidden link or clickable box of the same name is never reached
    page.set_content(f'<button onclick="window.hit = 1">Save</button>{ghost}')
    r = step(page, {'click': 'Save'})
    assert r['ok'], r
    assert page.evaluate('window.hit') == 1


def test_hidden_button_behind_a_visible_box_is_a_twin(page):
    # the lookup reaches buttons before a clickable box's text, so the hidden button is found first: a twin
    page.set_content('<div style="cursor:pointer" onclick="1">Save</div><button style="opacity:0">Save</button>')
    loc, why = wg.locate(page, {'click': 'Save'}, {}, wait_ms=100)
    assert loc is None and wg.HIDDEN_TWIN in why, why


@pytest.mark.parametrize('html', [
    # a visually hidden native checkbox whose visible label is the control: one control, not a twin
    '<input type=checkbox id=c style="opacity:0;position:absolute"><label for=c>Remember me</label>',
    '<label><input type=checkbox style="opacity:0;position:absolute">Remember me</label>',
])
def test_visually_hidden_input_of_a_visible_label_is_not_a_twin(page, html):
    page.set_content(html)
    assert wg._candidates(page, {'click': 'Remember me'}, 'Remember me').ghost == []


# 3. select by the option's visible label only
def test_select_by_value_is_red_naming_the_label(page):
    page.set_content('<label for=s>Kind</label><select id=s><option value="">-</option><option value="b2">Beta</option></select>')
    r = step(page, {'select': 'Kind', 'option': 'b2'})
    assert not r['ok'] and "'Beta'" in r['error'] and 'text it shows' in r['error'], r
    assert step(page, {'select': 'Kind', 'option': 'Beta'})['ok']


# 4. typing sends key events; a field that changes the text is a WARN: an agent typing the same keys gets the same
# value (a phone or date mask), and a filter that breaks the task fails the golden's own end-state check
PHONE = ('<label for=f>Code</label><input id=f oninput="let d=this.value.replace(/\\D/g,\'\');'
         'this.value=d.length>6?`(${d.slice(0,3)}) ${d.slice(3,6)}-${d.slice(6)}`:d">')


@pytest.mark.parametrize('html, text', [
    ('<label for=f>Code</label><input id=f onkeydown="if (/[0-9]/.test(event.key)) event.preventDefault()">', 'ab12'),
    ('<label for=f>Code</label><input id=f maxlength=4>', 'abcdefg'),
    ('<label for=f>Code</label><input id=f oninput="this.value = this.value.toUpperCase()">', 'abc'),
    (PHONE, '5551234567'),
])
def test_field_that_changes_typed_text_is_a_warn(page, html, text):
    page.set_content(html)
    r = step(page, {'fill': 'Code', 'text': text})
    assert r['ok'] and 'the field changed the typed text' in r.get('warn', ''), r


def test_nbsp_in_an_editable_box_reads_as_a_space(page):
    page.set_content('<div contenteditable aria-label="Code" role="textbox"></div>')
    r = step(page, {'fill': 'Code', 'text': 'a  b'})
    assert r['ok'] and 'changed the typed text' not in r.get('warn', ''), r
    assert '\xa0' in page.inner_text('[role=textbox]')   # the browser keeps one of the two spaces as a no-break space


def test_typing_replaces_a_prefilled_value_on_this_platform(page):
    page.set_content('<label for=f>Name</label><input id=f value="old text"><label for=t>Note</label>'
                     '<textarea id=t>old</textarea><script>window.keys = 0;'
                     'document.addEventListener("keydown", (e) => { if (e.key.length === 1) window.keys++; })</script>')
    assert step(page, {'fill': 'Name', 'text': 'new'})['ok']
    assert step(page, {'fill': 'Note', 'text': 'line'})['ok']
    assert page.input_value('#f') == 'new' and page.input_value('#t') == 'line'
    assert page.evaluate('window.keys') == 7   # one key event per character


# 5. a native date/time field does not take its text typed as is
@pytest.mark.parametrize('kind, text', [('date', '2026-01-02'), ('time', '09:30'), ('datetime-local', '2026-01-02T09:30')])
def test_native_date_time_fill_is_red(page, kind, text):
    page.set_content(f'<label for=d>When</label><input id=d type={kind}>')
    r = step(page, {'fill': 'When', 'text': text})
    assert not r['ok'] and 'use a text field that takes the golden text as typed' in r['error'], r


# 6. a non-field element carrying the field's name is found by a by-label lookup too
def test_non_field_sharing_the_field_name_is_ambiguous(page):
    page.set_content('<section aria-label="Notes"><p>x</p></section><label for=f>Notes</label><input id=f>')
    loc, why = wg.locate(page, {'fill': 'Notes', 'text': 'a'}, {}, wait_ms=100)
    assert loc is None and why.startswith('ambiguous') and '<section>' in why, why
    assert page.get_by_label('Notes', exact=True).count() == 2


@pytest.mark.parametrize('html, name', [
    ('<div role="group" aria-label="Phone"><input aria-label="Phone"></div>', 'Phone'),
    ('<fieldset aria-labelledby="h"><legend id=h>Notes</legend><textarea aria-labelledby="h"></textarea></fieldset>', 'Notes'),
    ('<form aria-label="Search"><input type=search aria-label="Search"></form>', 'Search'),
])
def test_named_wrapper_around_the_field_is_not_a_second_match(page, html, name):
    # a lookup by label that finds both an element and an element it holds keeps the inner one
    page.set_content(html)
    loc, why = wg.locate(page, {'fill': name, 'text': 'a'}, {}, wait_ms=100)
    assert loc is not None, why


# 7. one enabled control among disabled twins, no nth: it is the target (WARN)
def test_one_enabled_among_disabled_twins_resolves_with_warn(page):
    page.set_content('<button disabled>Save</button><button onclick="window.hit = 1">Save</button>')
    r = step(page, {'click': 'Save'})
    assert r['ok'] and 'disabled' in r.get('warn', ''), r
    assert page.evaluate('window.hit') == 1
    page.set_content('<button disabled>Save</button><button>Save</button>')
    assert not step(page, {'click': 'Save', 'nth': 0})['ok']   # a step with nth keeps its own pick


def test_two_enabled_among_a_disabled_twin_stay_ambiguous(page):
    page.set_content('<button disabled>Save</button><button>Save</button><button>Save</button>')
    loc, why = wg.locate(page, {'click': 'Save'}, {}, wait_ms=100)
    assert loc is None and why.startswith('ambiguous: 3 visible matches'), why


# 8. a field with no label is named by its title, then its placeholder
@pytest.mark.parametrize('html, name, found', [
    ('<input placeholder="Search members">', 'Search members', True),
    ('<input title="Member number">', 'Member number', True),
    ('<input title="Member number" placeholder="e.g. 12">', 'Member number', True),
    ('<label for=f>Member</label><input id=f placeholder="e.g. 12">', 'e.g. 12', False),
])
def test_field_name_falls_back_to_title_then_placeholder(page, html, name, found):
    page.set_content(html)
    loc, why = wg.locate(page, {'fill': name, 'text': 'a'}, {}, wait_ms=100)
    assert (loc is not None) == found, why


# 9. a miss names a control that reads the name with a leading or trailing glyph
def test_glyph_miss_hint(page):
    page.set_content('<a href="#x">→ View details</a>')
    loc, why = wg.locate(page, {'click': 'View details'}, {}, wait_ms=100)
    assert loc is None and '14 chars' in why and 'aria-hidden' in why, why


def test_aria_hidden_glyph_is_not_part_of_the_name(page):
    page.set_content('<a href="#x"><span aria-hidden="true">→</span> View details</a>')
    loc, why = wg.locate(page, {'click': 'View details'}, {}, wait_ms=100)
    assert loc is not None, why
    assert page.get_by_role('link', name='View details', exact=True).count() == 1


# 10. replays run only on a server that serves the working tree, and the log names the build each replay ran on
SERVER_PY = '''import json, os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def do_GET(self):
        b = json.dumps({"contract": "1", "sha": os.environ.get("BUILD_SHA", "dev")}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), H).serve_forever()
'''


def _health_server(sha):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            b = json.dumps({'contract': '1', 'sha': sha}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(b)))
            self.end_headers()
            self.wfile.write(b)
    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f'http://127.0.0.1:{srv.server_address[1]}'


@pytest.fixture
def project(tmp_path):
    import subprocess
    old, base = _health_server('0123456789ab')   # a server left running on an early commit
    (tmp_path / 'clone').mkdir()
    (tmp_path / 'clone' / 'config.json').write_text(json.dumps({'base_url': base, 'replay_workers': 2, 'viewport': [800, 600]}))
    (tmp_path / 'server.py').write_text(SERVER_PY)
    g = lambda *a: subprocess.run(['git', *a], cwd=tmp_path, check=True, capture_output=True, text=True).stdout.strip()  # noqa: E731
    g('init', '-q')
    g('add', '-A')
    g('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'x')
    yield tmp_path, base, g('rev-parse', 'HEAD')
    old.shutdown()


def _spy_spawns(monkeypatch):
    started = []
    real = wg._spawn_servers

    def spy(*a, **k):
        out = real(*a, **k)
        started.extend(out[1])
        return out
    monkeypatch.setattr(wg, '_spawn_servers', spy)
    return started


def test_stale_base_server_is_not_replayed_on(project, monkeypatch):
    root, base, head = project
    lines = []
    served = {}
    started = _spy_spawns(monkeypatch)
    rows = wg.check_counterexamples(root, [], lines.append, served=served)
    assert len(started) == 2 and all(p.poll() is not None for p in started) and wg._LIVE == [], started   # all stopped
    assert not [r for r in rows if r['verdict'] == 'RED'], rows
    assert served['working_tree'] is True and len(served['urls']) == 2 and base not in served['urls'], served
    text = '\n'.join(lines)
    assert 'replaying only on servers started from the working tree' in text, text
    assert f'replay build: {head} on 2 server(s)' in text, text
    assert base not in text.split('replay build:')[1]


def test_explicit_base_url_on_head_is_taken_as_given(project):
    # 0.51.1: an explicit --base-url on another commit is stale like the configured one (test_051_s2_fixes)
    root, _, head = project
    unit, url = _health_server(head)   # a unit's own server, started on its HEAD
    try:
        lines = []
        served = {}
        wg.check_counterexamples(root, [], lines.append, base_url=url, served=served)
        assert served['working_tree'] is True and served['urls'][0] == url, served
        text = '\n'.join(lines)
        assert 'replaying only on servers' not in text and f'replay build: {head} on 2 server(s)' in text, text
    finally:
        unit.shutdown()


def test_stale_base_and_one_failed_spawn_replay_on_the_servers_that_started(project, monkeypatch):
    # the second server started from the working tree crashes; the first keeps running and replays run on it
    root, base, head = project
    cfg = json.loads((root / 'clone' / 'config.json').read_text())
    (root / 'clone' / 'config.json').write_text(json.dumps({**cfg, 'replay_workers': 3}))
    (root / 'server.py').write_text('import os, sys\nm = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spawned")\n'
                                    'if os.path.exists(m):\n    sys.exit(3)\nopen(m, "w").close()\n' + SERVER_PY)
    lines = []
    served = {}
    started = _spy_spawns(monkeypatch)
    rows = wg.check_counterexamples(root, [], lines.append, served=served)
    assert not [r for r in rows if r['verdict'] == 'RED'], rows
    warn = [r for r in rows if r['check'] == 'V16' and r['verdict'] == 'WARN']
    assert warn and 'replays ran on 1 server(s) started from the working tree, not 3' in warn[0]['msg'] and 'exited with 3' in warn[0]['msg'], rows
    assert served['working_tree'] is True and served['urls'] and base not in served['urls'], served
    assert f'replay build: {head} on 1 server(s)' in '\n'.join(lines)
    assert len(started) == 1 and all(p.poll() is not None for p in started) and wg._LIVE == [], started
