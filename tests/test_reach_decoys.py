"""reach.py's decoy-navigation probe: 3+ differently named nav items that all open one URL (a top nav of dead links)."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
pw_api = pytest.importorskip("playwright.sync_api")
import reach  # noqa: E402


@pytest.fixture(scope="module")
def browser():
    with pw_api.sync_playwright() as pw:
        b = pw.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    pg = browser.new_page()
    yield pg
    pg.close()


@pytest.mark.parametrize("nav,n", [
    ('<a href="/">Home</a><a href="/">Reporting</a><a href="/">Schedule</a><a href="/">Referrals</a>', 1),  # a top nav whose items all go home
    ('<a href="/">Home</a><a href="/schedule">Schedule</a><a href="/referrals">Referrals</a><a href="/r">Reports</a>', 0),
    ('<a href="#">Reporting</a><a href="#">Schedule</a><a href="#">Referrals</a>', 0),  # no URL: not judged
    ('<a href="/">Home</a><a href="/">Dashboard</a><a href="/">Worklist</a>', 0),  # home-like names share the start page
    ('<a href="/" class="brand">Acme EHR</a><a href="/">Worklist</a><a href="/">Back to list</a>', 0),  # logo, back
    ('<a href="/"><img alt="">Acme EHR</a><a href="/">Worklist</a><a href="/">Reporting</a>', 0),
])
def test_decoy_navigation_groups_three_names_on_one_url(page, nav, n):
    page.set_content(f"<base href='http://x.test/'><nav>{nav}</nav><table><tr><td><a href='/'>a</a></td></tr></table>")
    assert len(page.evaluate(reach.DECOYS)) == n


TABS = """<nav role="tablist"><a href="/patient/P1">Summary</a><a href="/patient/P1">Orders</a>
<a href="/patient/P1">Notes</a></nav><main id="m">Summary panel</main><script>
for (const a of document.querySelectorAll('nav a')) a.addEventListener('click', e => {
  e.preventDefault(); document.getElementById('m').textContent = a.textContent + ' panel'; });</script>"""
DEAD = '<nav><a href="/">Reporting</a><a href="/">Schedule</a><a href="/">Referrals</a></nav><main>Worklist 12:0{n}</main>'


@pytest.mark.parametrize("html,url,same", [
    (DEAD, "/patient/P1", 3),   # every click opens the worklist (its clock aside)
    (TABS, "/patient/P1", 1),   # in-page tabs under the record's href: each click draws its own panel
], ids=["dead-nav", "in-page-tabs"])
def test_same_screen_clicks_each_nav_item_before_calling_it_a_decoy(page, html, url, same):
    hits = iter(range(100))
    page.route("http://x.test/**",
               lambda r: r.fulfill(content_type="text/html", body=html.replace("{n}", str(next(hits)))))
    page.goto("http://x.test" + url)
    names = next(iter(page.evaluate(reach.DECOYS).values()))
    assert len(reach.same_screen(page, "http://x.test" + url, names)) == same


COVERED = """<main><button onclick="location.href='/next'">Open queue</button></main>
<div style="position:fixed;inset:0;background:transparent"></div>"""


@pytest.mark.parametrize("cover,logged", [(True, True), (False, False)], ids=["covered", "clickable"])
def test_a_control_click_that_fails_is_logged_not_read_as_reaching_nothing(page, monkeypatch, cover, logged):
    """A click that raises is reported, so a crash never reads the same as "nothing links there"."""
    html = COVERED if cover else COVERED.split("<div")[0]
    page.route("http://x.test/**", lambda r: r.fulfill(content_type="text/html", body=html))
    monkeypatch.setattr(reach, "reset", lambda base: None)
    log: list[str] = []
    reach._explore("http://x.test", page, set(), ["http://x.test/"], set(), {}, {}, {}, log, [], {})
    assert any("control click(s) failed (TimeoutError x1)" in ln for ln in log) is logged, log


# ---------------------------------------------------------------- the reach walk's wall timeout
CHAIN = 60  # pages /p/aa -> /p/ab -> ... : more than MAX_PAGES, so only the timeout can stop the walk early


def page_name(n: int) -> str:  # letters only: a digit would make every page one route shape (/p/:id)
    return chr(97 + n // 26) + chr(97 + n % 26)


@pytest.fixture
def chain_app():
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            here = self.path.rsplit("/", 1)[-1]
            n = 0 if self.path in ("/", "") else (ord(here[0]) - 97) * 26 + ord(here[1]) - 97 + 1
            body = f"<html><body><a href='/p/{page_name(n)}'>next</a></body></html>".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.mark.parametrize("sid,route,timeout,stops", [
    ("s003", "/p/ad", 300, False),                    # in reach: walked and reached
    ("s059", f"/p/{page_name(CHAIN - 1)}", 2, True),  # breach: a 60-page app, 2 s: stops at the timeout, WARN not RED
])
def test_reach_stops_at_its_wall_timeout_and_an_uncrawled_screen_is_a_warn(tmp_path, chain_app, sid, route, timeout,
                                                                          stops):
    import subprocess
    import time
    (tmp_path / "clone" / "trace").mkdir(parents=True)
    (tmp_path / "clone" / "trace" / "screens.md").write_text(f"s001 | / | start\n{sid} | {route} | deep\n")
    t = time.time()
    r = subprocess.run([sys.executable, reach.__file__, str(tmp_path), "--base-url", chain_app, "--timeout",
                        str(timeout)], capture_output=True, text=True, timeout=600)
    took, out = time.time() - t, r.stdout
    log = next((tmp_path / "clone" / "evidence").glob("reach-*.log")).read_text()
    assert r.returncode == 0 and "RESULT: GREEN" in out, out
    if stops:
        assert "time limit: stopped after" in log and f"WARN {sid} {route}: not walked (time)" in out, out
        assert took < timeout + 30 and "page limit" not in log, (took, log)
    else:
        assert "time limit" not in log and "reach: 2/2" in out, out


@pytest.mark.parametrize("timed,want", [(False, "RED type"), (True, "WARN type")])
def test_a_type_the_crawl_never_got_to_is_red_only_when_the_crawl_was_not_cut_short(tmp_path, monkeypatch, timed, want):
    (tmp_path / "clone" / "trace").mkdir(parents=True)
    (tmp_path / "clone" / "trace" / "screens.md").write_text("s001 | / | start\ns002 | /deep | deep\n")
    monkeypatch.setattr(reach, "types_of", lambda root: {"deep": {"screens": ["s002"], "workflow": True}})

    def fake_crawl(base, routes, fills, log, inview, below, decoys, wall_s=reach.WALL_S, states=None, **_):
        log += ["time limit: stopped after 1 page(s); 1 queued page(s) not walked"] if timed else []
        inview.add(reach.shape(base + "/"))
        return {"/"}
    monkeypatch.setattr(reach, "crawl", fake_crawl)
    monkeypatch.setattr(reach, "render_listed", lambda *a, **k: ([], {}))  # no browser here
    out: list[str] = []
    code = reach._check(tmp_path, "http://x.test", out, [], 5)
    assert any(ln.startswith(want) for ln in out) and code == (0 if timed else 1), out


# ---------------------------------------------------------------- agent rows and dialog children
LIST = """<ul>""" + "".join(f'<li><a href="/{w}">{w}</a></li>' for w in ("first", "second", "third", "fourth")) + \
    """</ul><button onclick="document.getElementById('d').style.display='block'">New fax</button>
<div id="d" role="dialog" style="display:none">Send fax <a href="/sent">Sent</a></div>"""


def test_crawl_records_dialog_children_and_counts_every_row_on_the_first_screen_as_agent_reachable(page, monkeypatch):
    """Any row on the first 1280x720 screen counts, not only the first 3."""
    page.route("http://x.test/**", lambda r: r.fulfill(content_type="text/html", body=LIST))
    monkeypatch.setattr(reach, "reset", lambda base: None)
    monkeypatch.setattr(reach, "MAX_PAGES", 1)
    states, edges = [], set()
    reach._explore("http://x.test", page, set(), ["http://x.test/"], set(), {}, {}, {}, [], [], set(),
                   states=states, agent_edges=edges)
    assert [s["kind"] for s in states] == ["page", "dialog"] and "Send fax" in states[1]["text"]
    assert ("/", "/third") in edges and ("/", "/fourth") in edges and ("/", "/sent") in edges


# ---------------------------------------------------------------- rows a scroll box hides as loaded
WORDS = ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet")
BOXED = ('<div style="height:60px;overflow-y:auto"><ul style="margin:0">'
         + "".join(f'<li style="height:20px"><a href="/{w}">{w}</a></li>' for w in WORDS) + "</ul></div>")


def test_a_row_a_scroll_box_hides_as_loaded_is_not_in_view(page, monkeypatch):
    """Rows a scroll box hides are out of view: rows 22-24 inside a 400 px scroll box have r.top < 720 yet are not shown."""
    page.route("http://x.test/**", lambda r: r.fulfill(content_type="text/html", body=BOXED))
    monkeypatch.setattr(reach, "reset", lambda base: None)
    monkeypatch.setattr(reach, "MAX_PAGES", 1)
    edges = set()
    reach._explore("http://x.test", page, set(), ["http://x.test/"], set(), {}, {}, {}, [], [], set(),
                   states=[], agent_edges=edges)
    assert ("/", "/alpha") in edges and ("/", "/charlie") in edges  # rows 0-2 show in the 60 px box
    assert ("/", "/foxtrot") not in edges and ("/", "/juliet") not in edges  # rows 5, 9 are scrolled out of it


def test_the_decoy_message_never_suggests_removing_a_recorded_control():
    """The decoy message never offers 'or leave the control out', which can lead a builder to cut a recorded top bar."""
    src = (HERE.parent / "bench-clone" / "skills" / "clone-from-videos" / "scripts" / "reach.py").read_text()
    i = src.index("RED decoy navigation")
    msg = src[i:i + 900]
    assert "leave the control out" not in msg and "Never remove a recorded control" in msg


@pytest.mark.parametrize("body,href", [  # R38d: content that escapes an overflow box shows on the first screen
    ('<div style="height:100px;overflow:auto"><p>Orders</p><a href="/fab" style="position:fixed;bottom:20px;'
     'right:20px">New order</a></div>', "/fab"),
    ('<main style="margin-top:56px;height:calc(100vh - 56px);overflow:auto"><header style="position:fixed;top:0;'
     'left:0;right:0;height:56px"><a href="/inbox">Inbox</a></header><p>content</p></main>', "/inbox"),
    ('<div style="position:relative"><div style="overflow:hidden;height:40px">x<a href="/absesc" '
     'style="position:absolute;top:100px;left:10px">Open</a></div></div>', "/absesc"),
    ('<div style="height:30px;overflow:hidden">bar<dialog id=d><a href="/dlg">Continue</a></dialog></div>'
     '<script>d.showModal()</script>', "/dlg"),
    ('<div style="display:contents;overflow:hidden"><a href="/contents">Patients</a></div>', "/contents"),
    ('<div style="height:100px;overflow:auto"><p>x</p><a href="/svgfab" style="position:fixed;bottom:20px;right:20px;'
     'display:block;width:40px;height:40px"><svg width="40" height="40"><circle cx="20" cy="20" r="18"/></svg></a>'
     '</div>', "/svgfab"),  # R38e: the hit lands on the icon inside the link (el.contains)
    ('<div style="position:relative"><div style="overflow:hidden;height:40px">x<a href="/tall" style="position:absolute;'
     'top:600px;left:10px;display:block;height:300px">Menu</a></div></div>', "/tall"),  # centre past 720: top-left shows
])
def test_content_that_escapes_an_overflow_box_counts_in_view(page, monkeypatch, body, href):
    page.route("http://x.test/**", lambda r: r.fulfill(content_type="text/html", body='<body style="margin:0">' + body))
    monkeypatch.setattr(reach, "reset", lambda base: None)
    monkeypatch.setattr(reach, "MAX_PAGES", 1)
    edges = set()
    reach._explore("http://x.test", page, set(), ["http://x.test/"], set(), {}, {}, {}, [], [], set(),
                   states=[], agent_edges=edges)
    assert ("/", href) in edges


# ---------------------------------------------------------------- controls a click reveals; a formless sign-in
def explore(page, monkeypatch, body):
    page.route("http://x.test/**", lambda r: r.fulfill(content_type="text/html", body='<body style="margin:0">' + body))
    monkeypatch.setattr(reach, "reset", lambda base: None)
    monkeypatch.setattr(reach, "MAX_PAGES", 1)
    seen, edges, log = {"/"}, set(), []
    reach._explore("http://x.test", page, seen, ["http://x.test/"], set(), {}, {}, {}, log, [], set(),
                   states=[], agent_edges=edges)
    return seen, edges, log


def card(top: int = 0, own: str = "") -> str:
    """Three names; each draws its record's card (at `top`) whose button opens that record (a worklist)."""
    return own + "".join(f'<p><a href="#" class="n" data-r="{w}">{w}</a></p>' for w in ("ann", "bea", "cyd")) + \
        f"""<div id="card" style="position:absolute;top:{top}px"></div><script>
for (const a of document.querySelectorAll('a.n')) a.addEventListener('click', e => {{
  e.preventDefault();
  document.getElementById('card').innerHTML = a.textContent + ' <button id="v">View</button>';
  document.getElementById('v').addEventListener('click', () => history.pushState({{}}, '', '/rec/' + a.dataset.r));
}});</script>"""


SIGNIN = """<div><label>User<input id="u"></label><label>Password<input id="p" type="password"></label>
<button id="go">Sign in</button><span id="err"></span></div><script>
document.getElementById('go').addEventListener('click', () => {
  if (document.getElementById('u').value && document.getElementById('p').value) history.pushState({}, '', '/queue');
  else document.getElementById('err').textContent = 'Enter your user ID and password';
});</script>"""
FILTER = """<input id="q" placeholder="Search"><div>Confirm with password <input type="password"></div>""" + \
    "".join(f'<div class="row" style="cursor:pointer" data-r="{w}">{w}</div>' for w in ("ann", "bea")) + """<script>
const q = document.getElementById('q');
q.addEventListener('input', () => { for (const r of document.querySelectorAll('.row'))
  r.style.display = r.textContent.includes(q.value) ? '' : 'none'; });
for (const r of document.querySelectorAll('.row')) r.addEventListener('click', () => history.pushState({}, '', '/rec/' + r.dataset.r));
</script>"""
SCROLL = """<div style="height:2000px;position:relative"><button style="position:absolute;top:1600px">Print</button>
<p style="position:absolute;top:600px"><a href="#" id="n">ann</a></p><div id="card" style="position:absolute;top:900px">
</div></div><script>document.getElementById('n').addEventListener('click', e => { e.preventDefault();
  document.getElementById('card').innerHTML = '<button id="v">View</button>';
  document.getElementById('v').addEventListener('click', () => history.pushState({}, '', '/record')); });</script>"""
PANEL = """<button id="t">History</button><div id="h"></div><script>
document.getElementById('t').addEventListener('click', () => { document.getElementById('h').innerHTML =
  Array.from({length: 14}, (_, k) => `<button>Event ${String.fromCharCode(65 + k)}</button>`).join(''); });
</script>"""


@pytest.mark.parametrize("body,reached,agent", [
    (card(), {"/rec/ann", "/rec/bea", "/rec/cyd"}, True),  # each name's card opens its own record
    (card(900), {"/rec/ann"}, False),                      # the card's button is below the first screen as loaded
    (SCROLL, {"/record"}, False),  # a click that scrolled the page first does not move the fold
    (card(own="<button>View</button>"), {"/rec/ann"}, True),  # a page's own same-text button does not hide it
    (PANEL + card(), {"/rec/ann", "/rec/bea", "/rec/cyd"}, True),  # a 14-button panel first: cards still replayed
    (SIGNIN, {"/queue"}, True),     # a payer sign-in built without a <form> gets text in its fields
    (FILTER, {"/rec/ann", "/rec/bea"}, True),  # a password field elsewhere: rows are clicked with the search left empty
], ids=["card", "card-below-fold", "fold-after-scroll", "same-text-as-page", "busy-panel-first", "formless-sign-in",
        "no-fill-off-sign-in"])
def test_a_control_a_click_reveals_is_followed_once_per_revealing_click(page, monkeypatch, body, reached, agent):
    seen, edges, log = explore(page, monkeypatch, body)
    assert reached <= seen and all((("/", u) in edges) == agent for u in reached), (sorted(seen), log)


@pytest.mark.parametrize("inner,wire", [
    ('<a href="/record">Open</a>', ""),
    ('<button id="v">Open</button>', "document.getElementById('v').onclick = () => history.pushState({}, '', '/record');"),
], ids=["link", "button"])
def test_a_card_a_below_the_fold_control_drew_is_not_credited_to_a_later_in_view_click(page, monkeypatch, inner, wire):
    """The card stays up, and a later in-view no-op click changed nothing itself."""
    body = f"""<div style="height:2000px;position:relative"><div id="card" style="position:absolute;top:100px"></div>
<p style="position:absolute;top:1200px"><a href="#" id="n">ann</a></p>
<button style="position:absolute;top:300px">Print</button></div><script>
document.getElementById('n').addEventListener('click', e => {{ e.preventDefault();
  document.getElementById('card').innerHTML = '{inner}'; {wire} }});</script>"""
    seen, edges, log = explore(page, monkeypatch, body)
    assert "/record" in seen and ("/", "/record") not in edges, (sorted(seen), log)


@pytest.mark.parametrize("route,seen,hit", [
    ("/patient/R03/referral", {"/patient/P001/referral"}, True),  # another record's same screen
    ("/#/queue", {"/"}, False),                                   # a hash route is not the bare start page
    ("/#/patient/R01", {"/#/patient/P002"}, True),
    ("/worklist?view=denied", {"/worklist"}, False),              # a query tab is not its bare page
    ("/worklist?id=R07", {"/worklist?id=P01"}, True),
], ids=["record", "hash", "hash-record", "query", "query-record"])
def test_a_listed_route_matches_by_record_shape_keeping_query_and_hash(route, seen, hit):
    keys = {reach.route_key("http://x" + u) for u in seen}
    assert (reach.route_key("http://x" + route) in keys) == hit


# ---------------------------------------------------------------- reveals: alike pointer rows, per-route replays and the reveal budget
def explore_pages(page, monkeypatch, pages: dict[str, str], max_pages: int = 1):
    """pages: {path: body}; any other path gets the '/' body."""
    from urllib.parse import urlsplit
    page.route("http://x.test/**", lambda r: r.fulfill(content_type="text/html", body='<body style="margin:0">' +
                                                         pages.get(urlsplit(r.request.url).path, pages["/"])))
    monkeypatch.setattr(reach, "reset", lambda base: None)
    monkeypatch.setattr(reach, "MAX_PAGES", max_pages)
    seen, edges, log, states = {"/"}, set(), [], []
    t0 = time.time()
    reach._explore("http://x.test", page, seen, ["http://x.test/"], set(), {}, {}, {}, log, [], set(),
                   states=states, agent_edges=edges)
    return seen, edges, log, states, time.time() - t0


FIXED = """<div style="height:3000px;position:relative"><button id="far" style="position:absolute;top:1600px">Refresh
</button></div><div id="bar" style="position:fixed;bottom:0;left:0;height:40px"><button id="new">New request</button>
</div><script>
function wire() {
  document.getElementById('far').onclick = () => { document.getElementById('bar').innerHTML =
    '<button id="new">New request</button>'; wire(); };
  document.getElementById('new').onclick = () => history.pushState({}, '', '/new');
}
wire();</script>"""
NEXT = """<input id="q" placeholder="Search"><div>Confirm with password <input type="password"></div>
<button>Next</button>""" + "".join(f'<div class="row" style="cursor:pointer" data-r="{w}">{w}</div>'
                                   for w in ("ann", "bea")) + """<script>
const q = document.getElementById('q');
q.addEventListener('input', () => { for (const r of document.querySelectorAll('.row'))
  r.style.display = r.textContent.includes(q.value) ? '' : 'none'; });
for (const r of document.querySelectorAll('.row')) r.addEventListener('click', () => history.pushState({}, '', '/rec/' + r.dataset.r));
</script>"""
RERENDER = """<div id="app"></div><script>
let who = '';
function draw() {
  document.getElementById('app').innerHTML = '<div id="card">' + (who ? who + ' <button class="cv">View</button>' : '') +
    '</div><p><a href="#" class="n">ann</a></p><footer style="margin-top:20px"><button class="own">View</button></footer>';
  for (const a of document.querySelectorAll('a.n')) a.onclick = e => { e.preventDefault(); who = a.textContent; draw(); };
  for (const b of document.querySelectorAll('.cv')) b.onclick = () => history.pushState({}, '', '/record');
  for (const b of document.querySelectorAll('.own')) b.onclick = () => history.pushState({}, '', '/help');
}
draw();</script>"""


@pytest.mark.parametrize("body,url,agent", [
    (FIXED, "/new", True),          # a fixed toolbar re-drawn after a click scrolled the page is still in view
    (NEXT, "/rec/ann", True),       # "Next" is no sign-in: the search box stays empty and the rows stay
    (NEXT, "/rec/bea", True),
    (RERENDER, "/record", True),    # a full re-render: the card's button, not the page's own same-text one
], ids=["fixed-bar-after-scroll", "pager-next-row-1", "pager-next-row-2", "rerender"])
def test_reveal_rework_2_reaches_what_an_agent_reaches(page, monkeypatch, body, url, agent):
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": body})
    assert url in seen and (("/", url) in edges) == agent, (sorted(seen), log)


def test_alike_pointer_rows_are_clicked_three_and_never_push_later_controls_past_the_cap(page, monkeypatch):
    """70 <div> rows drawn clickable come after the selector's controls; the list stops once 3 rows in a row
    opened nothing new (the first opens a record screen, the next 3 the same screen of other records)."""
    rows = "".join(f'<div class="row" style="cursor:pointer" data-r="r{k:02d}">Row {k}</div>' for k in range(70))
    body = rows + """<div role="tablist"><button id="tb">Notes</button></div><div id="pn"></div><script>
for (const r of document.querySelectorAll('.row')) r.addEventListener('click', () => history.pushState({}, '', '/rec/' + r.dataset.r));
document.getElementById('tb').addEventListener('click', () => { document.getElementById('pn').innerHTML =
  '<a href="/notes">All notes</a>'; });</script>"""
    seen, edges, log, states, dt = explore_pages(page, monkeypatch, {"/": body})
    assert "/notes" in seen and {u for u in seen if u.startswith("/rec/")} == {f"/rec/r0{k}" for k in range(4)}, log
    portal = '<nav><a href="/a">A</a></nav><main>' + rows + '</main><div role="dialog" style="position:fixed;top:100px">' \
        'Note <button id="x">Close</button></div>'
    page.set_content('<body style="margin:0">' + portal)
    page.evaluate(reach.CANDIDATES)
    assert page.evaluate("() => +document.getElementById('x').getAttribute('data-reach')") < 5  # state_check caps 40


def test_a_control_is_replayed_once_per_route_shape_and_reveals_keep_to_their_budget(page, monkeypatch):
    """Three record pages with six tabs each replay the tabs on the first page only."""
    tabs = "".join(f'<button class="t">Tab {c}</button>' for c in "ABCDEF") + """<div id="p"></div><script>
for (const t of document.querySelectorAll('.t')) t.onclick = () => { document.getElementById('p').innerHTML =
  '<button>Action for ' + t.textContent + '</button>'; };</script>"""
    hub = '<a href="/rec/a1">a1</a> <a href="/rec/b2">b2</a> <a href="/rec/c3">c3</a>'
    monkeypatch.setattr(reach, "REVEAL_S", 600)  # once per shape, not timing: a loaded suite can outrun the 20 s budget
    seen, edges, log, states, dt = explore_pages(page, monkeypatch, {"/": hub, "/rec/a1": tabs, "/rec/b2": tabs,
                                                                     "/rec/c3": tabs}, max_pages=3)
    assert [ln for ln in log if "reveal replay" in ln] == ["page /rec/a1: 6 reveal replay(s)"], log


@pytest.mark.parametrize("listed,low", [("/rec/P01", True), ("/rec/R03", True)], ids=["exact", "other-record"])
def test_a_screen_reached_only_from_below_the_fold_is_reported_however_its_route_matched(tmp_path, monkeypatch, listed, low):
    """A listed record route matched through another record keeps the below-the-fold check."""
    (tmp_path / "clone" / "trace").mkdir(parents=True)
    (tmp_path / "clone" / "trace" / "screens.md").write_text(f"s001 | / | start\ns002 | {listed} | record\n")
    monkeypatch.setattr(reach, "types_of", lambda root: {"rec": {"screens": ["s002"], "workflow": True}})
    monkeypatch.setattr(reach, "_built", lambda *a, **k: False)

    def fake_crawl(base, routes, fills, log, inview, below, decoys, wall_s=reach.WALL_S, states=None, **_):
        inview.add(reach.shape(base + "/"))
        below[reach.shape(base + "/rec/P01")] = ("/", 1900)
        reach.VIS_EDGES.append(("/", "/rec/P01", True, 0, 1900, "Record", False))   # per-URL edges
        return {"/", "/rec/P01"}
    monkeypatch.setattr(reach, "crawl", fake_crawl)
    monkeypatch.setattr(reach, "render_listed", lambda *a, **k: ([], {}))  # no browser here
    out: list[str] = []
    reach._check(tmp_path, "http://x.test", out, [], 5)
    # still reported, whatever way the route matched; with no recording that shows the entry on the
    # first screen it is a WARN (a RED would push a layout change the recording does not support)
    fold = [ln for ln in out if "below the fold" in ln or "only after scrolling" in ln or "no recorded" in ln]
    assert fold and all(not ln.startswith("RED") for ln in fold), out


@pytest.mark.parametrize("name,typed", [("Sign in", True), ("Log In", True), ("Submit", True), ("Next", False),
                                       ("Continue", False), ("Assign", False), ("Audit log", False),
                                       ("Sign order", False)])
def test_only_a_sign_in_name_types_into_a_formless_box(name, typed):
    assert bool(reach.SIGN_IN_NAME.match(name)) == typed


@pytest.mark.parametrize("a,b,same", [("/wizard/step1", "/wizard/step3", False), ("/api/v1/x", "/api/v2/x", False),
                                      ("/codes?tab=icd10", "/codes?tab=cpt4", False), ("/p/P01/x", "/p/R3/x", True)])
def test_a_numbered_step_version_or_code_tab_is_no_record_id(a, b, same):
    assert (reach.route_key("http://x" + a) == reach.route_key("http://x" + b)) == same


# ---------------------------------------------------------------- reveals: pointer-drawn rows and tiles, the reveal time budget
def rows_of(cls: str, n: int, wrap: str = "") -> str:
    """n full-width <div> rows drawn clickable, each opening its record; `cls` may vary per row (status styles)."""
    one = '<div class="row {s}" style="cursor:pointer" data-r="{k}">Row {k}</div>'
    body = "".join((f'<div class="{wrap}">' if wrap else "") + one.format(s=cls.split()[k % len(cls.split())] if cls
                                                                         else "", k=f"r{k:02d}")
                   + ("</div>" if wrap else "") for k in range(n))
    return body + """<script>for (const r of document.querySelectorAll('.row')) r.addEventListener('click', () =>
  history.pushState({}, '', '/rec/' + r.dataset.r));</script>"""


TILES = "".join(f'<div class="tile" style="cursor:pointer;width:200px;height:80px;display:inline-block" data-r="{w}">{w}'
                "</div>" for w in ("auth", "denials", "fax", "reports", "eligibility", "settings")) + """<script>
for (const t of document.querySelectorAll('.tile')) t.addEventListener('click', () =>
  history.pushState({}, '', '/' + t.dataset.r));</script>"""
CLAIMS = "".join(f'<p><a href="#" class="n" data-c="{c}" data-s="{s}">CLM-{c}</a></p>'
                 for c, s in (("1001", "paid"), ("1002", "denied"), ("1003", "paid"))) + """<div id="card"></div><script>
for (const a of document.querySelectorAll('a.n')) a.addEventListener('click', e => { e.preventDefault();
  const c = a.dataset.c, d = a.dataset.s === 'denied';
  document.getElementById('card').innerHTML = 'Claim ' + c + ' <button id="v">' + (d ? 'Appeal' : 'View') + '</button>';
  document.getElementById('v').addEventListener('click', () => history.pushState({}, '', (d ? '/appeal/' : '/claim/') + c));
});</script>"""
TALL = RERENDER.replace("(who ? who + ' <button class=\"cv\">View</button>' : '')",
                        "(who ? '<div style=\"height:200px\">' + who + '</div><button class=\"cv\">View</button>' : '')")
SHELL = """<div id="main" style="height:720px;overflow:auto"><div id="in"></div></div><script>
function draw() { document.getElementById('in').innerHTML = '<div style="height:3000px;position:relative">' +
  '<button id="far" style="position:absolute;top:1600px">Refresh</button>' +
  '<button id="deep" style="position:absolute;top:1700px">Open</button></div>';
  document.getElementById('far').onclick = draw;
  document.getElementById('deep').onclick = () => history.pushState({}, '', '/deep'); }
draw();</script>"""


@pytest.mark.parametrize("body,want,count", [
    (rows_of("", 70, wrap="wrap"), {f"/rec/r0{k}" for k in range(4)}, 4),       # rows each in a wrapper: one group
    (rows_of("ok denied pending", 30), {f"/rec/r0{k}" for k in range(4)}, 4),   # status-styled rows: one group
    (TILES, {"/auth", "/denials", "/fax", "/reports", "/eligibility", "/settings"}, 6),  # tiles are not rows: all
], ids=["wrapped-rows", "status-rows", "tiles"])
def test_pointer_drawn_rows_stop_once_three_open_nothing_new_and_tiles_are_all_clicked(page, monkeypatch, body, want, count):
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": body})
    assert want <= seen and len(seen - {"/"}) == count, (sorted(seen), log)


@pytest.mark.parametrize("body,url,agent", [
    (CLAIMS, "/appeal/1002", True),   # rows whose names differ only in digits each get their card replayed
    (TALL, "/record", True),          # a tall card drawn above the page's own same-text button after a re-render
    (SHELL, "/deep", False),          # an app shell's scrolled pane: the fold is the pane's as loaded
], ids=["claim-rows", "tall-rerender", "app-shell-pane"])
def test_reveal_rework_3_reaches_what_an_agent_reaches(page, monkeypatch, body, url, agent):
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": body})
    edge = ("/", url) in edges or ("/", reach.route_key("http://x.test" + url)) in edges  # edges keep record shapes
    assert url in seen and edge == agent, (sorted(seen), log)


def test_the_reveal_budget_is_seconds_spent_not_a_deadline(page, monkeypatch):
    """A worklist explored after a slow start page still gets its reveals within a 30 s walk."""
    slow = '<a href="/list">Worklist</a>' + "".join(f"<button>Noop {k}</button>" for k in range(30))
    from urllib.parse import urlsplit
    pages = {"/": slow, "/list": card()}
    page.route("http://x.test/**", lambda r: r.fulfill(content_type="text/html", body='<body style="margin:0">' +
                                                         pages.get(urlsplit(r.request.url).path, pages["/"])))
    monkeypatch.setattr(reach, "reset", lambda base: None)
    monkeypatch.setattr(reach, "MAX_PAGES", 2)
    seen, log = {"/"}, []
    reach._explore("http://x.test", page, seen, ["http://x.test/"], set(), {}, {}, {}, log, [], set(),
                   until=time.time() + 30, states=[], agent_edges=set())
    assert {"/rec/ann", "/rec/bea", "/rec/cyd"} <= seen, log


@pytest.mark.parametrize("a,b", [("/wizard?step=1", "/wizard?step=3"), ("/#/wizard/step/1", "/#/wizard/step/2")])
def test_a_number_after_a_step_word_is_no_record_id(a, b):
    assert reach.route_key("http://x" + a) != reach.route_key("http://x" + b)


def test_tall_card_fixture_differs_from_rerender():
    assert TALL != RERENDER


# ---------------------------------------------------------------- reveals: areas and cards, same-text controls, scrolled panes
PUSH = """<script>for (const r of document.querySelectorAll('[data-go]')) r.addEventListener('click', () =>
  history.pushState({}, '', r.dataset.go));</script>"""


def go_rows(cls: str, gos: list[str], style: str = "padding:4px") -> str:
    return "".join(f'<div class="{cls}" style="cursor:pointer;{style}" data-go="{g}">Item {g.strip("/")}</div>'
                   for g in gos)


TWO_LISTS = ('<h2>Claims</h2><div class="list">' + go_rows("row", [f"/claim/c{k}" for k in range(4)]) +
             '</div><h2>Authorizations</h2><div class="list">' + go_rows("row", [f"/auth/a{k}" for k in range(3)]) +
             "</div>" + PUSH)
AREAS = ["/auth", "/denials", "/fax", "/eligibility", "/reports", "/settings", "/users", "/billing", "/codes", "/help"]
PANELS = "".join(f'<div class="col">{go_rows("card", [a], "padding:20px")}</div>' for a in AREAS[:5]) + PUSH
CLOSED_MENU = ('<div style="display:none">' + go_rows("mi", [f"/menu/m{k}" for k in range(15)]) + "</div><main>" +
               go_rows("tile", ["/areax", "/areay", "/areaz"], "display:inline-block;width:200px") + "</main>" + PUSH)
BIG_MENU = go_rows("tile", AREAS, "display:inline-block;width:110px") + PUSH
CARD_BELOW_OWN = """<div id="app"></div><script>
let who = '';
function draw() {
  let h = '';
  for (const n of ['ann', 'bea', 'cyd']) h += '<p><a href="#" class="n">' + n + '</a></p>';
  for (let k = 0; k < 5; k++) h += '<div><button class="own">Open</button></div>';
  h += '<div id="card">' + (who ? who + ' <button class="cv">Open</button>' : '') + '</div>';
  document.getElementById('app').innerHTML = h;
  for (const a of document.querySelectorAll('a.n')) a.onclick = e => { e.preventDefault(); who = a.textContent; draw(); };
  for (const b of document.querySelectorAll('.cv')) b.onclick = () =>
    history.pushState({}, '', (who === 'cyd' ? '/appeal/' : '/chart/') + who);
  for (const b of document.querySelectorAll('.own')) b.onclick = () => history.pushState({}, '', '/help');
}
draw();</script>"""
RECENT = """<div id="app"></div><script>
let sel = '';
const rows = [['1001', 'paid'], ['1002', 'denied'], ['1003', 'paid']];
function draw() {
  let h = sel ? '<div>Recent: <a href="#" class="rc">CLM-' + sel + '</a></div>' : '<div>Recent: none</div>';
  for (const [c, s] of rows) h += '<p><a href="#" class="n" data-c="' + c + '">CLM-' + c + '</a></p>';
  const d = rows.find(r => r[0] === sel);
  h += '<div id="card">' + (sel ? 'Claim ' + sel + ' <button id="v">' + (d[1] === 'denied' ? 'Appeal' : 'View') +
       '</button>' : '') + '</div>';
  document.getElementById('app').innerHTML = h;
  for (const a of document.querySelectorAll('a.n')) a.onclick = e => { e.preventDefault(); sel = a.dataset.c; draw(); };
  const v = document.getElementById('v');
  if (v) v.onclick = () => history.pushState({}, '', (v.textContent === 'Appeal' ? '/appeal/' : '/claim/') + sel);
}
draw();</script>"""


@pytest.mark.parametrize("body,want", [
    (TWO_LISTS, {f"/auth/a{k}" for k in range(3)}),             # two worklists sharing a row class: two groups
    (PANELS, set(AREAS[:5])),                                    # stacked full-width area panels are no list
    (CLOSED_MENU, {"/areax", "/areay", "/areaz"}),               # a closed menu's items take no place
    (BIG_MENU, set(AREAS)),                                      # 10 tiles opening 10 areas: a menu, clicked whole
    (CARD_BELOW_OWN, {"/chart/ann", "/chart/bea", "/appeal/cyd"}),  # a re-rendered card's button, not the page's
    (RECENT, {"/claim/1001", "/appeal/1002", "/claim/1003"}),    # a click adds a same-text link above the rows
], ids=["two-lists", "area-panels", "closed-menu", "big-menu", "card-below-own", "recent-strip"])
def test_every_area_and_every_card_an_agent_opens_is_reached(page, monkeypatch, body, want):
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": body})
    assert want <= seen, (sorted(seen), log)


def test_a_page_s_own_same_text_controls_cost_no_reveal_replays(page, monkeypatch):
    """One replay per name, not one per name and per same-text button the page has."""
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": CARD_BELOW_OWN})
    assert "page /: 3 reveal replay(s)" in log, log


LOAD_SCROLL = """<div id="main" style="height:600px;overflow:auto"><div style="height:3000px;position:relative">
<button id="v" style="position:absolute;top:2800px">Open latest</button></div></div><script>
document.getElementById('v').onclick = () => history.pushState({}, '', '/latest');
document.getElementById('main').scrollTop = 2600;</script>"""
SHELL_SCROLL = """<div id="main" style="height:720px;overflow:auto"><div style="height:3000px;position:relative">
<p style="position:absolute;top:100px"><a href="#" id="n">ann</a></p>
<div id="card" style="position:absolute;top:1400px"></div></div></div><script>
document.getElementById('n').addEventListener('click', e => { e.preventDefault();
  const c = document.getElementById('card');
  c.innerHTML = '<button id="v">View</button>';
  document.getElementById('v').onclick = () => history.pushState({}, '', '/record');
  c.scrollIntoView(); });</script>"""


@pytest.mark.parametrize("body,url", [(LOAD_SCROLL, "/latest"), (SHELL_SCROLL, "/record")],
                         ids=["scrolled-on-load", "card-scrolled-into-view"])
def test_a_pane_the_app_scrolled_is_read_where_the_app_left_it(page, monkeypatch, body, url):
    """A log opened at its latest entry, and a card the app scrolls into view, are on the agent's screen."""
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": body})
    assert url in seen and ("/", url) in edges, (sorted(seen), sorted(edges), log)


NARROW = "".join(f'<div class="pt" style="cursor:pointer;width:300px" data-n="{chr(97 + k)}x">Patient {chr(97 + k)}x</div>'
                 for k in range(20))
NARROW = f'<div style="display:flex"><aside style="width:300px">{NARROW}</aside><main id="d"></main></div>' + """<script>
for (const r of document.querySelectorAll('.pt')) r.addEventListener('click', () => {
  document.getElementById('d').innerHTML = r.textContent + ' <button id="o">Open chart</button>';
  document.getElementById('o').onclick = () => history.pushState({}, '', '/chart/' + r.dataset.n); });</script>"""


def test_a_narrow_list_of_records_is_opened_like_any_list(page, monkeypatch):
    """A 300 px sidebar of 20 patients: its first 3 rows, each one reveal parent, as an agent opens a list."""
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": NARROW})
    assert {"/chart/ax", "/chart/bx", "/chart/cx"} == {u for u in seen if u.startswith("/chart/")}, (sorted(seen), log)
    assert "page /: 3 reveal replay(s)" in log, log


@pytest.mark.parametrize("a,b", [("/worklist?page=3", "/worklist?page=1"), ("/inbox/page/4", "/inbox/page/2"),
                                 ("/inbox/page4", "/inbox/page2")])
def test_a_page_number_is_a_view_of_one_screen(a, b):
    assert reach.route_key("http://x" + a) == reach.route_key("http://x" + b)


# ---------------------------------------------------------------- reveals: menus, span-drawn tabs, a list's further rows
def go_rows5(cls, gos, style="padding:4px", label=None):
    return "".join(f'<div class="{cls}" style="cursor:pointer;{style}" data-go="{g}">{(label or (lambda x: x.strip("/").split("/")[-1].title()))(g)}</div>'
                   for g in gos)

TABS5 = ["summary", "chartreview", "results", "notes", "meds", "orders", "problems", "allergies", "vitals", "immunizations"]
CHART = ('<div style="display:flex"><aside style="width:220px">' +
         go_rows5("tab", [f"/patient/P1/{t}" for t in TABS5]) + '</aside><main>Chart</main></div>' + PUSH)

AREAS5 = ["claims", "auths", "eligibility", "remits", "appeals", "referrals", "documents", "messages", "reports", "settings"]
PORTAL = '<nav style="width:240px">' + go_rows5("nav-item", [f"/portal/{a}" for a in AREAS5]) + "</nav>" + PUSH

INPAGE = ('<div id="tabs">' + "".join(f'<span class="t" style="cursor:pointer;padding:6px" data-t="{t}">{t.title()}</span>'
                                      for t in TABS5) + '</div><div id="panel">Summary panel</div><script>'
          "for (const s of document.querySelectorAll('.t')) s.onclick = () => {"
          " document.getElementById('panel').innerHTML = s.dataset.t.toUpperCase() + ' PANEL TEXT for ' + s.dataset.t +"
          " ' <button id=\"o\">Open ' + s.dataset.t + '</button>';"
          " document.getElementById('o').onclick = () => history.pushState({}, '', '/detail/' + s.dataset.t); };</script>")

ICON_ROWS = 30
ICONS = ("<table>" + "".join(
    f'<tr><td>CLM-{1000 + k}</td><td><span class="ic" style="cursor:pointer;padding:2px" data-go="/claim/{1000 + k}/view">V</span>'
    f'<span class="ic" style="cursor:pointer;padding:2px" data-go="/claim/{1000 + k}/edit">E</span>'
    f'<span class="ic" style="cursor:pointer;padding:2px" data-go="/claim/{1000 + k}/print">P</span></td></tr>'
    for k in range(ICON_ROWS)) + "</table>" + PUSH)

WL = ('<div class="wl">' + '<div class="r" style="cursor:pointer;padding:4px">CLM-1000 (open)</div>' +
      go_rows5("r", [f"/claim/{1001 + k}" for k in range(39)], label=lambda g: "CLM-" + g.split("/")[-1]) + "</div>" + PUSH)

SPLIT = """<div id="app"></div><script>
let who = '';
function draw() {
  let h = '<div class="' + (who ? 'split' : 'full') + ' wl">';
  for (const n of ['ann', 'bea', 'cyd', 'dee']) h += '<div class="row" style="cursor:pointer;padding:4px" data-n="' + n + '">' + n + '</div>';
  h += '</div><div id="card">' + (who ? who + ' <button id="v">Open chart</button>' : '') + '</div>';
  document.getElementById('app').innerHTML = h;
  for (const r of document.querySelectorAll('.row')) r.onclick = () => { who = r.dataset.n; draw(); };
  const v = document.getElementById('v');
  if (v) v.onclick = () => history.pushState({}, '', '/chart/' + who);
}
draw();</script>"""

USEID = """<div id="app"></div><script>
let who = '', seq = 8;
function draw() {
  let h = '<section id=":r' + (seq++).toString(32) + ':">';
  for (const n of ['ann', 'bea', 'cyd', 'dee']) h += '<p><a href="#" class="n" data-n="' + n + '">' + n + '</a></p>';
  h += '</section><div id="card">' + (who ? who + ' <button id="v">Open chart</button>' : '') + '</div>';
  document.getElementById('app').innerHTML = h;
  for (const r of document.querySelectorAll('a.n')) r.onclick = e => { e.preventDefault(); who = r.dataset.n; draw(); };
  const v = document.getElementById('v');
  if (v) v.onclick = () => history.pushState({}, '', '/chart/' + who);
}
draw();</script>"""

REDRAW_LOG = """<div id="app"></div><script>
let f = 'all';
function draw() {
  document.getElementById('app').innerHTML = '<button class="f">All</button><button class="f">Mine</button>' +
    '<div id="main" style="height:600px;overflow:auto"><div style="height:3000px;position:relative">' +
    '<button id="v" style="position:absolute;top:2800px">Open latest</button></div></div>';
  for (const b of document.querySelectorAll('.f')) b.onclick = () => { f = b.textContent; draw(); };
  document.getElementById('v').onclick = () => history.pushState({}, '', '/latest');
  document.getElementById('main').scrollTop = 2600;
}
draw();</script>"""
FLIP5 = """<div id="app"></div><script>
let sel = '';
const rows = [['1001', 'paid'], ['1002', 'denied'], ['1003', 'paid']];
function draw() {
  let h = '';
  for (const [c, s] of rows) h += '<p><a href="#" class="' + (c === sel ? 'sel n' : 'n') + '" data-c="' + c + '">CLM-' + c + '</a></p>';
  const d = rows.find(r => r[0] === sel);
  h += '<div id="card">' + (sel ? 'Claim ' + sel + ' <button id="v">' + (d[1] === 'denied' ? 'Appeal' : 'View') + '</button>' : '') + '</div>';
  document.getElementById('app').innerHTML = h;
  for (const a of document.querySelectorAll('a.n')) a.onclick = e => { e.preventDefault(); sel = a.dataset.c; draw(); };
  const v = document.getElementById('v');
  if (v) v.onclick = () => history.pushState({}, '', (v.textContent === 'Appeal' ? '/appeal/' : '/claim/') + sel);
}
draw();</script>"""


@pytest.mark.parametrize("body,want", [
    (CHART, {f"/patient/P1/{t}" for t in TABS5}),          # 10 chart tabs under one record: a menu
    (PORTAL, {f"/portal/{a}" for a in AREAS5}),            # 10 portal areas under one prefix: a menu
    (SPLIT, {"/chart/ann", "/chart/bea", "/chart/cyd"}),   # the list box's class flips on selection
    (USEID, {"/chart/ann", "/chart/bea", "/chart/cyd", "/chart/dee"}),  # a generated wrapper id
    (FLIP5, {"/claim/1001", "/appeal/1002", "/claim/1003"}),  # the selected row's class changes first
], ids=["chart-tabs", "portal-areas", "class-flip", "use-id", "selected-class"])
def test_menus_are_clicked_whole_and_records_are_found_again_after_a_redraw(page, monkeypatch, body, want):
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": body})
    assert want <= seen, (sorted(seen), log)


def test_in_page_tabs_drawn_as_spans_each_record_their_panel(page, monkeypatch):
    """10 pointer tabs that all stay on the page: a strip, every panel read."""
    seen, edges, log, states, _ = explore_pages(page, monkeypatch, {"/": INPAGE})
    assert all(any(f"{t.upper()} PANEL TEXT" in s["text"] for s in states) for t in TABS5), log


@pytest.mark.parametrize("body,most", [(ICONS, 8), (WL, 6)], ids=["row-icons", "noop-first-row"])
def test_a_list_s_further_rows_cost_no_clicks(page, monkeypatch, body, most):
    """30 rows of 3 action icons, and a 40-row list whose first row stays on the page."""
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": body})
    assert 1 <= sum(u.startswith("/claim/") for u in seen) <= most and any("not clicked" in ln for ln in log), log


def test_a_redrawn_pane_keeps_the_scroll_the_app_gave_it_on_load(page, monkeypatch):
    """The shell redraws (a filter click) and scrolls its log to the latest entry again."""
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": REDRAW_LOG})
    assert "/latest" in seen and ("/", "/latest") in edges, (sorted(edges), log)


# ---------------------------------------------------------------- reveals: short groups, repeated row icons, activity panels
def icon_table(denied: set[int], n: int = 12) -> str:
    """Claim rows of pointer-drawn View/Edit/Print icons; only denied rows add an Appeal icon."""
    rows = "".join(
        f"<tr><td>CLM-{1000 + k}</td><td>{'denied' if k in denied else 'paid'}</td><td>" + "".join(
            f'<span class="ic" style="cursor:pointer;padding:2px;display:inline-block" data-go="/claim/{1000 + k}/{a}">'
            f"{a[0].upper()}</span>" for a in ["view", "edit", "print"] + (["appeal"] if k in denied else []))
        + "</td></tr>" for k in range(n))
    return "<table>" + rows + "</table>" + PUSH


def queue6(types: list[str]) -> str:
    return '<div class="wq">' + "".join(
        f'<div class="row" style="cursor:pointer;padding:6px" data-go="/{t}/{t[0].upper()}{100 + k}">{t} {100 + k}</div>'
        for k, t in enumerate(types)) + "</div>" + PUSH


ACTS6 = ["Medications", "Allergies", "Problems", "Immunizations", "Orders", "Results"]
ACTIVITIES = ('<div style="display:flex"><aside style="width:200px">' + "".join(
    f'<div class="act" style="cursor:pointer;padding:6px" data-a="{a}">{a}</div>' for a in ACTS6) +
    '</aside><main id="m"><h2 class="ttl">Summary</h2></main></div><script>'
    "for (const d of document.querySelectorAll('.act')) d.onclick = () => {"
    " document.getElementById('m').innerHTML = '<h2 class=\"ttl\">' + d.dataset.a + '</h2><table class=\"grid\"><tr><td>'"
    " + d.dataset.a.toUpperCase() + ' ROW</td></tr></table>'; };</script>")
RAIL = ('<div style="display:flex"><main style="width:900px"><h1>Claim</h1></main><aside style="width:260px">' + "".join(
    f'<div class="action" style="cursor:pointer;padding:6px" data-a="{a}">{a}</div>'
    for a in ("Edit demographics", "Add note", "Add attachment", "Reassign")) +
    '<div class="action" style="cursor:pointer;padding:6px" data-go="/appeal/1002">Start appeal</div></aside></div>'
    '<div id="dlg"></div><script>'
    "for (const d of document.querySelectorAll('.action')) d.onclick = () => {"
    " if (d.dataset.go) { history.pushState({}, '', d.dataset.go); return; }"
    " document.getElementById('dlg').innerHTML = '<div role=\"dialog\" class=\"modal\" style=\"position:fixed;top:100px;"
    "left:300px;background:#fff\"><h2 class=\"mt\">' + d.dataset.a + '</h2><button type=\"button\" class=\"b\">Save</button>"
    "</div>'; };"
    "document.addEventListener('keydown', e => { if (e.key === 'Escape') document.getElementById('dlg').innerHTML = ''; });"
    "</script>")


@pytest.mark.parametrize("body,want", [
    (icon_table({1}), {"/claim/1001/appeal"}),               # a denied row's own Appeal icon, row 2
    (icon_table({4, 8}), {"/claim/1004/appeal"}),            # first denied row past the first rows
    (queue6(["referral"] * 4 + ["auth", "denial"]), {"/auth/A104", "/denial/D105"}),  # a short mixed queue
    (RAIL, {"/appeal/1002"}),                                # an actions rail: 4 alike dialogs, then a screen
], ids=["appeal-row-2", "appeal-row-5", "mixed-queue", "actions-rail"])
def test_a_short_group_is_clicked_whole_and_a_later_row_s_own_action_is_clicked(page, monkeypatch, body, want):
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": body})
    assert want <= seen, (sorted(seen), log)


def test_a_later_row_s_repeated_icons_cost_three_clicks(page, monkeypatch):
    """Row 2's View/Edit/Print open nothing new, which ends the repeated labels; rows 3-12 cost no
    clicks, and the first denied row's Appeal is clicked once."""
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": icon_table({4, 8})})
    assert sum(u.startswith("/claim/") for u in seen) == 7 and "/claim/1004/appeal" in seen and \
        any("not clicked" in ln for ln in log), (sorted(seen), log)


def test_six_activities_with_one_panel_component_each_record_their_panel(page, monkeypatch):
    """A vertical activity list of 6 whose panels share one component: every panel is read."""
    seen, edges, log, states, _ = explore_pages(page, monkeypatch, {"/": ACTIVITIES})
    assert all(any(a.upper() + " ROW" in s["text"] for s in states) for a in ACTS6), log


TWO_PANES = ('<div style="display:flex"><div class="pane list" style="height:600px;width:400px;overflow:auto">'
             '<a href="/compose" style="display:block;height:30px">Compose</a>' + "".join(
                 f'<p style="margin:0;height:30px"><a href="/msg/m{k:02d}">Message {k}</a></p>' for k in range(40)) +
             '</div><div class="pane thread" style="height:600px;width:700px;overflow:auto">' + "".join(
                 f'<p style="margin:0;height:40px">entry {k}</p>' for k in range(80)) + "</div></div>"
             "<script>document.querySelector('.thread').scrollTop = 99999;</script>")


def test_a_pane_keeps_its_own_scroll_when_a_sibling_pane_shares_its_path(page, monkeypatch):
    """The thread pane is scrolled to its latest entry on load; the list beside it stays at its top."""
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": TWO_PANES})
    assert "/compose" in seen and ("/", "/compose") in edges, (sorted(edges), log)


def test_an_id_less_card_s_button_is_told_from_the_page_s_own_by_class(page, monkeypatch):
    """The card-below-own page with the card's box id-less: each name's card button, no own button replayed."""
    body = CARD_BELOW_OWN.replace('<div id="card">', '<div class="card">')
    assert body != CARD_BELOW_OWN
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": body})
    assert {"/chart/ann", "/chart/bea", "/appeal/cyd"} <= seen and "page /: 3 reveal replay(s)" in log, (sorted(seen), log)


BOARD = ('<div class="board">' + "".join(
    f'<div class="bed" style="cursor:pointer;display:inline-block;width:110px;height:50px" data-b="b{k:02d}">Bed {k}</div>'
    for k in range(70)) + '</div><div id="detail"></div><div class="quick">' + "".join(
    f'<div class="ql" style="cursor:pointer;padding:4px" data-go="/{a}">{a}</div>' for a in ("transfers", "discharges", "census"))
    + "</div><script>for (const t of document.querySelectorAll('.bed')) t.onclick = () => {"
    " document.getElementById('detail').textContent = 'Detail for ' + t.dataset.b; };</script>" + PUSH)
SLOTS = ('<div class="week" style="display:grid;grid-template-columns:repeat(7,150px)">' +
         '<div class="slot" style="cursor:pointer;height:24px;border:1px solid #ddd"></div>' * 140 + '</div><div class="side">'
         + "".join(f'<div class="ql" style="cursor:pointer" data-go="/{a}">{a}</div>' for a in ("waitlist", "providers"))
         + "</div>" + PUSH)


@pytest.mark.parametrize("body,want", [
    (BOARD, {"/transfers", "/discharges", "/census"}),   # 70 tiles each drawing a detail line
    (SLOTS, {"/waitlist", "/providers"}),                # 140 slots whose click does nothing
], ids=["bed-board", "inert-slots"])
def test_a_big_grid_of_tiles_leaves_clicks_for_the_controls_after_it(page, monkeypatch, body, want):
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": body})
    assert want <= seen and not any("MAX_CLICKS" in ln for ln in log), (sorted(seen), log)


def test_two_failed_clicks_in_a_row_end_a_group(page, monkeypatch):
    """A preview overlay that Escape does not close intercepts every later row's click."""
    rows = "".join(f'<div class="row" style="cursor:pointer;padding:6px" data-n="p{k:02d}">Patient {k}</div>' for k in range(30))
    body = ('<div class="wl">' + rows + '</div><div id="ov"></div><script>'
            "for (const r of document.querySelectorAll('.row')) r.onclick = () => {"
            " document.getElementById('ov').innerHTML = '<div style=\"position:fixed;inset:0;background:rgba(0,0,0,.3)\">"
            "Preview</div>'; };</script>")
    seen, edges, log, _, secs = explore_pages(page, monkeypatch, {"/": body})
    assert any("x2)" in ln for ln in log if "failed" in ln) and secs < 15, log


# ---------------------------------------------------------------- reveals: repeated labels in later groups, the live-region skeleton
WIDGETS = ('<div class="dash" style="display:flex;gap:20px">' + "".join(
    f'<div class="card"><h3>{a.title()}</h3><div class="acts">'
    f'<span class="lnk" style="cursor:pointer" data-go="/{a}">View all</span> '
    f'<span class="lnk" style="cursor:pointer" data-go="/{a}/new">Add</span></div></div>'
    for a in ("referrals", "auths", "denials")) + "</div>" + PUSH)
SECTIONS = ('<div class="side" style="width:220px">' + "".join(
    f'<div class="section"><b>{s.title()}</b>' + "".join(
        f'<div class="nav-item" style="cursor:pointer;padding:4px 12px" data-go="/{s}/{it.lower()}">{it}</div>'
        for it in items) + "</div>"
    for s, items in [("patients", ["Search", "Recent"]), ("referrals", ["Overview", "Queue", "New"]),
                     ("denials", ["Overview", "Queue", "Appeals"])]) + "</div>" + PUSH)


def open_rows(types: list[str]) -> str:
    """Rows whose own Open goes to the record's screen by row type, beside a Print."""
    return "<table>" + "".join(
        f'<tr><td>{t} {100 + k}</td><td><span class="act" style="cursor:pointer" data-go="/{t}/{100 + k}">Open</span> '
        f'<span class="act" style="cursor:pointer" data-go="/print/{100 + k}">Print</span></td></tr>'
        for k, t in enumerate(types)) + "</table>" + PUSH


def titled_icons(denied: set[int], n: int = 12) -> str:
    """Icon-only actions (a title, no text): View/Edit/Print on every row, Appeal on denied rows."""
    return "<table>" + "".join(
        f"<tr><td>CLM-{1000 + k}</td><td>" + "".join(
            f'<span class="ic" title="{a}" style="cursor:pointer;display:inline-block;width:16px;height:16px;'
            f'background:#888;margin:2px" data-go="/claim/{1000 + k}/{a}"></span>'
            for a in ["view", "edit", "print"] + (["appeal"] if k in denied else [])) + "</td></tr>"
        for k in range(n)) + "</table>" + PUSH


def name_rows(denied: set[int]) -> str:
    """Div-grid rows whose name cell and action cells share one class: one kind."""
    return ("<style>.cp{cursor:pointer}</style><div class='list'>" + "".join(
        f'<div class="flex" style="display:flex;gap:12px"><span class="cp" data-go="/patient/{2000 + k}">Name {chr(65 + k)}x'
        "</span>" + "".join(f'<span class="cp" data-go="/claim/{2000 + k}/{a}">{a}</span>'
                            for a in ["view", "print"] + (["appeal"] if k in denied else [])) + "</div>"
        for k in range(10)) + "</div>" + PUSH)


TOAST_RAIL = ('<div style="height:560px">record body</div><div class="rail" style="position:fixed;right:10px;bottom:10px;'
              'width:220px">' + "".join(f'<div class="ra" style="cursor:pointer;padding:6px" data-go="{g}">{t}</div>'
                                         for t, g in [("Save draft", ""), ("Start appeal", "/appeal/7"),
                                                      ("Request records", "/records/7"), ("Peer to peer", "/p2p/7"),
                                                      ("Write off", "/writeoff/7"), ("Resubmit", "/resubmit/7")])
              + '</div><div id="toast" style="display:none;position:fixed;right:0;bottom:0;width:300px;height:260px;'
              'background:#333;z-index:9">Draft saved</div><script>'
              "for (const r of document.querySelectorAll('.ra')) r.addEventListener('click', () => {"
              " if (r.dataset.go) history.pushState({}, '', r.dataset.go);"
              " else { const t = document.getElementById('toast'); t.style.display = 'block';"
              " setTimeout(() => t.style.display = 'none', 4000); } });</script>")


@pytest.mark.parametrize("body,want", [
    (WIDGETS, {f"/{a}{s}" for a in ("referrals", "auths", "denials") for s in ("", "/new")}),  # "View all" each
    (SECTIONS, {"/denials/overview", "/denials/queue", "/denials/appeals"}),  # a section's own Overview/Queue
    (open_rows(["referral", "auth", "denial"] + ["referral"] * 9), {"/auth/101", "/denial/102"}),  # Open by type
    (titled_icons({4}), {"/claim/1004/appeal"}),           # an icon-only Appeal, row 5
    (name_rows({5}), {"/claim/2005/appeal"}),              # names share the icons' kind; Appeal on row 6
    (TOAST_RAIL, {"/writeoff/7", "/resubmit/7"}),          # a toast over the rail ends nothing
], ids=["widgets", "sections", "open-by-type", "icon-only", "names-and-icons", "toast"])
def test_a_later_group_s_repeated_label_still_opens_what_is_new(page, monkeypatch, body, want):
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": body})
    assert want <= seen, (sorted(seen), log)


def test_the_skeleton_skips_live_regions_in_linear_time(page):
    """1,500 status pills on a 30k-element page. Linearity, not wall clock (a loaded suite can miss 1.0 s):
    5x the rows may cost at most 10x the time (linear measured 4-6x, a per-element scan of the live regions 18x),
    each size timed at its best of 5, under a generous ceiling."""
    def secs(n: int) -> float:
        page.set_content("<div>" + "".join(f'<div class="r"><span class="c">x</span><span>y</span><i>i</i>' +
                                            ('<span role="status">ok</span>' if k % 5 == 0 else "") + "</div>"
                                            for k in range(n)) + "</div>")
        best = float("inf")
        for _ in range(5):
            t = time.perf_counter()
            page.evaluate(reach.SKELETON)
            best = min(best, time.perf_counter() - t)
        return best
    small, big = secs(1500), secs(7500)
    assert big < 10 * max(small, 0.005) and big < 5.0, (small, big)


# ---------------------------------------------------------------- reveals: tab strips, drawn icons on later rows, click-through toasters
CHART_TABS = ["Summary", "Encounters", "Notes", "Labs", "Imaging", "Meds", "Problems", "Allergies", "Vitals", "Orders",
              "Referrals", "Letters", "Media", "Flowsheets", "Immunizations"]


def tab_strip(names: list[str], sid: int) -> str:
    """Pointer-div tabs (no role) whose panels share one component and swap in the page."""
    return (f'<div class="tabs" style="display:flex;gap:4px">' + "".join(
        f'<div class="tab" style="cursor:pointer;padding:6px" data-s="{sid}" data-t="{t}">{t}</div>' for t in names) +
        f'</div><div class="panel" id="p{sid}"><h4 class="ph">{names[0]}</h4><table class="grid"><tr class="gr">'
        f'<td class="gc">{names[0]} row a</td></tr></table></div>')


TAB_JS = ("<script>for (const t of document.querySelectorAll('.tab')) t.addEventListener('click', () => {"
          " const p = document.getElementById('p' + t.dataset.s); if (!p) return;"
          " p.innerHTML = '<h4 class=\"ph\">' + t.dataset.t + '</h4><table class=\"grid\">' + [1, 2, 3].map(k =>"
          " '<tr class=\"gr\"><td class=\"gc\">' + t.dataset.t + ' row ' + k + '</td></tr>').join('') + '</table>'; });"
          "</script>")


@pytest.mark.parametrize("body,want", [
    (tab_strip(CHART_TABS[:13], 1), CHART_TABS[1:13]),                                       # 13 tabs, one group
    (tab_strip(["Home", "Worklist", "Reports"], 9) + tab_strip(CHART_TABS[:10], 2), CHART_TABS[1:10]),  # a later group
    (tab_strip(CHART_TABS[:9], 4) + tab_strip(CHART_TABS[6:15], 5), CHART_TABS[1:9] + CHART_TABS[7:15]),  # two strips
], ids=["13-tabs", "strip-after-switcher", "two-strips-one-kind"])
def test_every_tab_panel_of_a_strip_is_recorded(page, monkeypatch, body, want):
    """Tab panels drawn from one component are each a recorded state, whatever the strip's size or place."""
    seen, edges, log, states, _ = explore_pages(page, monkeypatch, {"/": body + TAB_JS})
    text = " ".join(s["text"] for s in states)
    assert all(f"{t} row 1" in text for t in want), log


ICON_D = {"view": "M2 12s3-7 10-7 10 7 10 7", "edit": "M16 3l5 5L8 21H3v-5z", "print": "M6 9V2h12v7M6 18H4",
          "appeal": "M14 13l-7.5 7.5a2.1 2.1 0 0 1-3-3L11 10"}


def drawn_icons(style: str, denied: set[int], first: bool = False, n: int = 12) -> str:
    """Claim rows of drawn icons with no text or title: heroicon style (a span around svg.h-5.w-5) or the svg as the
    control itself (lucide-react onClick); only denied rows add an Appeal icon, first or last."""
    rows = ""
    for k in range(n):
        acts = ["view", "edit", "print"]
        if k in denied:
            acts = ["appeal"] + acts if first else acts + ["appeal"]
        ic = ""
        for a in acts:
            svg = (f'<svg class="{"h-5 w-5" if style == "hero" else f"lucide lucide-{a} h-4 w-4"}" width="16" height="16" '
                   f'viewBox="0 0 24 24"{" style=cursor:pointer data-go=/claim/%d/%s" % (1000 + k, a) if style == "self" else ""}>'
                   f'<path d="{ICON_D[a]}" stroke="#555" fill="none"/></svg>')
            ic += svg if style == "self" else (f'<span class="act" style="cursor:pointer;margin:2px" '
                                               f'data-go="/claim/{1000 + k}/{a}">{svg}</span>')
        rows += f"<tr><td>CLM-{1000 + k}</td><td>{ic}</td></tr>"
    return "<table>" + rows + "</table>" + PUSH


@pytest.mark.parametrize("body", [drawn_icons("hero", {4}), drawn_icons("self", {4}, first=True)],
                         ids=["generic-class-icons", "svg-is-the-control-appeal-first"])
def test_a_drawn_appeal_icon_on_a_later_row_is_clicked(page, monkeypatch, body):
    """An icon told by its drawing, not by sizing classes nor its place in the row."""
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": body})
    assert "/claim/1004/appeal" in seen, (sorted(seen), log)


TOASTER_RAIL = TOAST_RAIL.replace(
    '<div id="toast" style="display:none;position:fixed;right:0;bottom:0;width:300px;height:260px;background:#333;z-index:9">'
    'Draft saved</div>',
    '<div style="position:fixed;inset:16px;z-index:9999;pointer-events:none"><div style="position:absolute;right:0;bottom:0">'
    '<div id="toast" style="display:none;pointer-events:auto;width:300px;height:250px;background:#333">Draft saved</div>'
    '</div></div>')


def test_a_click_through_toaster_is_no_backdrop(page, monkeypatch):
    """React-hot-toast's container covers the viewport with pointer-events none; it ends no group."""
    assert TOASTER_RAIL != TOAST_RAIL
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": TOASTER_RAIL})
    assert "/resubmit/7" in seen and not any("not clicked" in ln for ln in log), (sorted(seen), log)


def test_a_slide_over_that_covers_the_rows_ends_the_list_quickly(page, monkeypatch):
    """A non-modal slide-over Escape does not close takes every later row's click; it costs a few seconds."""
    rows = "".join(f'<div class="row" style="cursor:pointer;padding:4px" data-k="{k}">Referral {500 + k} pending</div>'
                   for k in range(30))
    body = ('<nav style="position:fixed;left:0;top:0;width:240px;height:100%"><a href="/inbox">Inbox</a></nav>'
            '<main style="margin-left:240px"><div class="list">' + rows + '</div></main><div id="cov" style="display:none;'
            'position:fixed;right:0;top:0;bottom:0;width:620px;background:#fff;z-index:5"><h3 id="covt"></h3></div>'
            "<script>for (const r of document.querySelectorAll('.row')) r.addEventListener('click', () => {"
            " document.getElementById('cov').style.display = 'block';"
            " document.getElementById('covt').textContent = 'Referral ' + (500 + +r.dataset.k); });</script>")
    seen, edges, log, _, secs = explore_pages(page, monkeypatch, {"/": body})
    assert "/inbox" in seen and secs < 15, (sorted(seen), log, secs)


# ---------------------------------------------------------------- reveals: icons alike in their drawing, split-view worklists, selected-row icons
FILE_OUT = "M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"
BBOX = "M0 0h24v24H0z"
FAMILY = {  # View's and Appeal's drawings start alike: a shared first path, or first paths equal once digits go
    "lucide-file": {"view": [FILE_OUT, "M14 2v4a2 2 0 0 0 2 2h4", "M16 13H8", "M16 17H8"],
                    "appeal": [FILE_OUT, "M14 2v4a2 2 0 0 0 2 2h4", "M10.4 12.6a2 2 0 1 1 3 3L8 21l-4 1 1-4Z"]},
    "bbox": {"view": [BBOX, "M12 4.5C7 4.5 2.73 7.61 1 12c1.73 4.39 6 7.5 11 7.5s9.27-3.11 11-7.5"],
             "appeal": [BBOX, "M1 21h12v2H1zM5.245 8.07l2.83-2.827 14.14 14.142-2.828 2.828z"]},
    "digits": {"view": ["M3 6h18", "M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"], "appeal": ["M5 12h14", "M12 5v14"]},
}


def claim_icons(icon, first: bool = False, n: int = 12, denied: int = 4) -> str:
    """Claim rows of span-wrapped icon-only actions (no text, no title): View, Edit and Print on every row, Appeal on
    the denied row only, first or last; icon(action) draws one."""
    rows = ""
    for k in range(n):
        acts = ["view", "edit", "print"]
        if k == denied:
            acts = ["appeal"] + acts if first else acts + ["appeal"]
        rows += f"<tr><td>CLM-{1000 + k}</td><td>" + "".join(
            f'<span class="act" style="cursor:pointer;margin:2px;display:inline-block" data-go="/claim/{1000 + k}/{a}">'
            f"{icon(a)}</span>" for a in acts) + "</td></tr>"
    return "<table>" + rows + "</table>" + PUSH


def family_svg(fam: str):
    """react-icons Md and tabler draw a bounding-box path first in every icon; lucide's file-* share the page outline."""
    lead = [BBOX] if fam == "bbox" else []
    d = {"edit": lead + ["M16 3l5 5L8 21H3v-5z"], "print": lead + ["M6 9V2h12v7M6 18H4"], **FAMILY[fam]}
    return lambda a: ('<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#555">' +
                      "".join(f'<path d="{p}"/>' for p in d[a]) + "</svg>")


NAMED = {"view": "eye", "edit": "pen", "print": "printer", "appeal": "gavel"}
FONT_ICON = lambda a: (f'<i class="icon icon-{NAMED[a]}" style="display:inline-block;width:16px;height:16px;'  # noqa: E731
                       'background:#999"></i>')
IMG_ICON = lambda a: (f'<img src="/icons/{NAMED[a]}.svg" alt="icon" width="16" height="16" '  # noqa: E731
                      'style="background:#999">')


@pytest.mark.parametrize("body", [
    claim_icons(family_svg("lucide-file"), first=True),  # lucide file-text / file-pen: one page outline first
    claim_icons(family_svg("bbox")),                     # react-icons Md, tabler: the same bbox path first in every icon
    claim_icons(family_svg("digits")),                   # trash-2 "M3 6h18" and plus "M5 12h14": alike once digits go
    claim_icons(FONT_ICON, first=True),                  # IcoMoon / Fontello <i class="icon icon-gavel">
    claim_icons(IMG_ICON),                               # <img alt="icon">: the file names the icon
], ids=["shared-first-path", "bbox-first-path", "digit-alike-paths", "icon-font-class", "img-generic-alt"])
def test_an_appeal_icon_alike_in_start_or_generic_name_on_a_later_row_is_clicked(page, monkeypatch, body):
    """An icon is told by its whole drawing, its icon-<name> class or its file, never by a first path
    an icon family shares, an `icon` class or a generic alt."""
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": body})
    assert "/claim/1004/appeal" in seen, (sorted(seen), log)


SPLIT_NAMES = [a + " " + b for a in ("Ash", "Bay", "Cy", "Dex", "Eli") for b in ("Lane", "Moss", "Ford", "Hale", "Cole")]
SPLIT_VIEW = ('<div class="list">' + "".join(
    '<div class="row" style="display:flex;gap:10px">' + "".join(
        f'<span class="cell" style="cursor:pointer" data-n="{n}">{t}</span>'
        for t in (n, f"Payer {'ABCDEF'[k % 6]}", ["knee MRI auth", "sleep study", "CT abdomen", "PT eval", "echo"][k % 5] +
                  f" {k}", ["Unassigned", "Me", "Team"][k % 3])) + "</div>" for k, n in enumerate(SPLIT_NAMES)) +
    '</div><div id="pane"><h3>No selection</h3></div><script>'
    "for (const e of document.querySelectorAll('[data-n]')) e.addEventListener('click', () => {"
    " document.getElementById('pane').innerHTML = '<h3>PREVIEW: ' + e.dataset.n + '</h3><p>Coverage active</p>'; });"
    "</script>")


def test_a_split_view_worklist_stops_after_its_first_rows(page, monkeypatch):
    """25 rows of 4 pointer cells (name, payer, reason, assignee), every cell opening the row's preview in
    one pane at the same URL. A later row is a tab strip only while most of its labels are new (rework 7: 25 clicks,
    rework 8: 51, n9fix's kind-wide budget alone: 43, both rules: 32)."""
    clicks, real = [0], page.click

    def counted(*a, **k):
        clicks[0] += 1
        return real(*a, **k)
    monkeypatch.setattr(page, "click", counted)
    seen, edges, log, states, _ = explore_pages(page, monkeypatch, {"/": SPLIT_VIEW})
    assert clicks[0] <= 35 and any("not clicked" in ln for ln in log), (clicks[0], log)


STATE_FILES = """<table><tbody id="t"></tbody></table><div id="pane"></div><script>
const DENIED = 3, N = 8; let sel = -1;
function icon(name, k) { return '<button class="ib" data-go="/claim/' + (1000 + k) + '/' + name + '"><img alt="" width="16" ' +
  'height="16" src="/icons/' + ({view: 'eye', edit: 'pen', appeal: 'gavel'})[name] + (k === sel ? '-white' : '-gray') + '.svg"></button>'; }
function rowHtml(k) { return '<tr class="r" style="cursor:pointer" data-k="' + k + '"><td>CLM-' + (1000 + k) + '</td><td>' +
  (k === DENIED ? 'denied' : 'paid') + '</td><td>' + (k === DENIED ? icon('appeal', k) : '') + icon('view', k) + icon('edit', k) +
  '</td></tr>'; }
function draw() {
  document.getElementById('t').innerHTML = [...Array(N).keys()].map(rowHtml).join('');
  for (const b of document.querySelectorAll('[data-go]')) b.onclick = e => { e.stopPropagation(); history.pushState({}, '', b.dataset.go); };
  for (const r of document.querySelectorAll('tr.r')) r.onclick = () => select(+r.dataset.k);
}
function select(k) {
  sel = k;
  draw();
  document.getElementById('pane').innerHTML = '<h3>Claim ' + (1000 + k) + '</h3><div class="go" style="cursor:pointer">Start review</div>';
  document.querySelector('#pane .go').onclick = () => history.pushState({}, '', '/review/' + (1000 + k));
}
draw();</script>"""


def test_an_icon_file_named_for_the_selected_row_does_not_lose_the_next_rows_buttons(page, monkeypatch):
    """A row click remounts the table and the selected row's icons become gavel-white.svg: the file name
    labels the icon but never keys it, so every later button is still found by its place among its alikes."""
    seen, edges, log, _, _ = explore_pages(page, monkeypatch, {"/": STATE_FILES})
    assert "/claim/1003/appeal" in seen, (sorted(seen), log)


# ---------------------------------------------------------------- record twins never starve a listed screen
TAB_NAMES = ("orders", "notes", "meds", "labs", "vitals", "care", "billing")


def many_records(path: str, n: int) -> str:
    """An invented worklist of n records, each record page linking 7 sibling tab pages, and a hub page (no listed
    route, no record) that is the only way to the listed /submit."""
    parts = [x for x in path.split("/") if x]
    if not parts:
        return "".join(f'<a href="/r/R{k}">Record {k}</a><br>' for k in range(1, n + 1)) + '<a href="/hub">Portal</a>'
    if parts == ["hub"]:
        return '<a href="/submit">Submit a request</a>'
    if parts[0] == "r":
        return "".join(f'<a href="/r/{parts[1]}/{t}">{t}</a> ' for t in TAB_NAMES) + f"<h1>{'/'.join(parts[2:])}</h1>"
    return "<h1>page</h1>"


@pytest.mark.parametrize("listed_n,records", [(3, 3), (8, 20)])
def test_tab_pages_of_listed_records_do_not_spend_the_budget_before_a_listed_screen(page, monkeypatch, listed_n, records):
    """Listed screens on 6 records, each record's page linking 7 tab pages, and a listed screen per record that no click
    opens must not keep all of a record's tabs ahead of the portal's home, the only way to two listed screen types, until
    the 40 pages run out on record twins: a route shape not explored yet goes before a twin of one that was."""
    from urllib.parse import urlsplit
    page.route("http://x.test/**", lambda r: r.fulfill(content_type="text/html",
                                                         body=many_records(urlsplit(r.request.url).path, records)))
    monkeypatch.setattr(reach, "reset", lambda base: None)
    monkeypatch.setattr(reach, "MAX_PAGES", 12)
    routes = ["http://x.test" + r for k in range(1, listed_n + 1) for r in (f"/r/R{k}", f"/r/R{k}/doc")]
    routes += ["http://x.test/", "http://x.test/submit"]
    wanted = set().union(*[reach.ids(r) for r in routes])
    seen, log = {"/"}, []
    reach._explore("http://x.test", page, seen, ["http://x.test/"], wanted, {}, {}, {}, log, routes, set())
    assert "/submit" in seen, log
    assert sum(ln.startswith("page ") and " /r/" in ln and "links and controls" in ln for ln in log) < 12, log


def test_the_direct_render_fails_open_when_no_browser_starts(monkeypatch):
    """A render that cannot start a browser logs and returns nothing; the walk still runs and reports."""
    def boom(*a, **k):
        raise RuntimeError("browser gone")
    monkeypatch.setattr(reach, "_render", boom)
    monkeypatch.setattr(reach, "reset", lambda base: None)
    log: list[str] = []
    assert reach.render_listed("http://x.test", [("s002", "/a")], None, log, 5) == ([], {})
    assert log == ["render: skipped (RuntimeError)"]


# ---------------------------------------------------------------- reachable only through a list's later rows
def row_of(page, body: str, target: str):
    page.set_content(f"<base href='http://x.test/'><body style='margin:0'>{body}</body>")
    cands = page.evaluate(reach.CANDIDATES)
    rows = page.evaluate(reach.ROWS, "data-reach")
    return next(rows[i] for i, h, *_ in cands if h and h.endswith(target))


TR = "<table><thead><tr><th>Name</th></tr></thead><tbody>{}</tbody></table>"
TR_HEAD = "<table><tr><th>Name</th></tr>{}</table>"  # a header row without thead is no row
DIVS = "<div>{}</div>"


@pytest.mark.parametrize("body,target,place", [
    (TR.format("".join(f"<tr><td><a href='/rec/P{n:02}'>r</a></td></tr>" for n in range(6))), "/rec/P04", 4),
    (TR_HEAD.format("".join(f"<tr><td><a href='/rec/P{n:02}'>r</a></td></tr>" for n in range(6))), "/rec/P04", 4),
    ("<ul>" + "".join(f"<li><a href='/rec/P{n:02}'>r</a></li>" for n in range(6)) + "</ul>", "/rec/P05", 5),
    (DIVS.format("".join(f"<div class='row' style='cursor:pointer;height:20px'><a href='/rec/P{n:02}'>r</a></div>"
                         for n in range(6))), "/rec/P05", 5),  # a link inside a clickable <div> row
    (DIVS.format("".join(f"<div class='t' style='cursor:pointer;display:inline-block;width:90px'>"
                         f"<a href='/rec/P{n:02}'>r</a></div>" for n in range(6))), "/rec/P05", None),  # tiles in a line
    ("<nav><ul>" + "".join(f"<li><a href='/a{w}'>{w}</a></li>" for w in "bcdefg") + "</ul></nav>", "/ag", None),
    ("<ul role='tablist'>" + "".join(f"<li><a href='/t{w}'>{w}</a></li>" for w in "bcdefg") + "</ul>", "/tg", None),
    ("<p><a href='/payer'>Payer portal</a></p>", "/payer", None),  # a link in no list is never a row
    # a click on a row marks it "sel"; a state class never makes it a one-row list of its own
    (TR.format("".join(f"<tr class='{'sel' if n == 4 else ''}'><td><a href='/rec/P{n:02}'>r</a></td></tr>"
                       for n in range(6))), "/rec/P04", 4),
    ("<ul>" + "".join(f"<li class='{'active item' if n == 5 else 'item'}'><a href='/rec/P{n:02}'>r</a></li>"
                      for n in range(6)) + "</ul>", "/rec/P05", 5),
], ids=["tbody", "header-row", "list-items", "pointer-row-link", "tile-line", "nav-list", "tab-list", "no-list",
        "selected-row", "active-item"])
def test_only_rows_of_a_repeated_row_structure_get_a_row_place(page, body, target, place):
    got = row_of(page, body, target)
    assert (got[1] if got else None) == place, got


# ---------------------------------------------------------------- the crawl notes each sign-in it types into


def test_the_crawl_notes_each_sign_in_it_types_into(page, monkeypatch):
    reach.SIGN_INS.clear()
    explore(page, monkeypatch, SIGNIN)
    assert reach.SIGN_INS == {reach.norm("http://x.test/")}
    reach.SIGN_INS.clear()
    explore(page, monkeypatch, card())
    assert not reach.SIGN_INS  # no password field: nothing noted
