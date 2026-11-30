"""agent_view.py on small synthetic pages (Playwright, no server): each check fires on the defect it was
written for and stays quiet on the fixed page."""
from __future__ import annotations

import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bench-clone" / "skills" / "validate-benchmark" / "scripts"))
pw_api = pytest.importorskip("playwright.sync_api")

import agent_view  # noqa: E402

CFG = {"viewport": [1280, 720], "zoom": 1.0, "min_target_px": 16}


@pytest.fixture(scope="module")
def browser():
    with pw_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def page_with(browser, html):
    pg = browser.new_context(viewport={"width": 1280, "height": 720}).new_page()
    pg.set_content(html)
    return pg


def worklist(target_row, search=""):
    rows = "".join(f"<tr><td><button>{'Open TARGET-7' if k == target_row else f'Open C{k:03d}'}</button></td>"
                   f"<td>{'TARGET-7' if k == target_row else f'C{k:03d}'}</td></tr>" for k in range(1, 51))
    return (f"<div style='height:110px'>{search}</div><div id=wrap style='height:580px;overflow:auto'>"
            f"<table style='border-collapse:collapse'><tbody id=tb>{rows}</tbody></table></div>"
            "<style>td{height:24px;padding:0}button{height:22px}</style>")


SEARCH_JS = ("<input type=search aria-label='Search' onkeydown=\"if(event.key==='Enter'){for(const r of "
             "document.querySelectorAll('#tb tr'))r.style.display=r.innerText.includes(this.value)?'':'none'}\">")


def test_a_list_row_out_of_view_at_both_ends_of_its_panel_is_red(browser):
    """A target at row 26 of 50 in a nested panel is out of view at both the top and the bottom of the panel."""
    task = {"id": "t", "golden": [{"click": "Open TARGET-7"}]}
    for row, search, n_red, n_warn in ((26, "", 1, 0), (26, SEARCH_JS, 0, 1), (3, "", 0, 0), (49, "", 0, 0)):
        av = agent_view.AgentView(task, CFG)
        pg = page_with(browser, worklist(row, search))
        av.observe(pg, 0)
        assert (len(av.findable), len(av.warns)) == (n_red, n_warn), (row, bool(search), av.findable, av.warns)
        pg.context.close()


FIELDS = "".join(f"<div style='margin:8px'><label for=f{k}>Field {k}</label> <input id=f{k}></div>" for k in range(1, 31))
FOLD_PANEL = ("<h1>Chart</h1><div style='height:900px'>summary</div><h2>Documents</h2>"
              "<div style='height:200px;overflow:auto;border:1px solid'>"
              + "".join(f"<p>Letter {c}</p>" for c in "ABCDEFGH") + "<button>Attach letter</button></div>"
              "<div style='height:400px'></div>")
SCROLLS = "() => [scrollX, scrollY, ...[...document.querySelectorAll('div')].map(d => d.scrollTop)]"


@pytest.mark.parametrize("html,setup,step", [
    # a field mid-way down a scrollable prior-auth dialog body: a page-sized step of the panel shows it
    (f"<div role=dialog style='position:fixed;top:60px;left:200px;width:600px'><h2>Request</h2>"
     f"<div style='height:420px;overflow:auto'>{FIELDS}</div></div>", "", {"fill": "Field 15", "text": "x"}),
    # row 26 of a 50-row list, where the panel is scrolled now (the step before left it there)
    (worklist(26), "() => { wrap.scrollTop = 25 * 24 - 100; }", {"click": "Open TARGET-7"}),
    # the bottom of a nested panel that sits below the page fold: the page is scrolled to the panel first
    (FOLD_PANEL, "", {"click": "Attach letter"}),
    # a page scrolled sideways keeps its horizontal scroll (the probe used to reset it to 0)
    ("<div style='width:3000px;height:10px'></div><button style='margin-left:1500px'>Wide</button>",
     "() => window.scrollTo(1200, 0)", {"click": "Wide"}),
], ids=["modal-form-mid-panel", "current-scroll", "panel-below-fold", "horizontal-scroll"])
def test_targets_an_agent_scroll_reaches_are_findable_and_the_scroll_is_left_as_it_was(browser, html, setup, step):
    pg = page_with(browser, html)
    if setup:
        pg.evaluate(setup)
    before = pg.evaluate(SCROLLS)
    av = agent_view.AgentView({"id": "t", "golden": [step]}, CFG)
    av.observe(pg, 0)
    assert (av.findable, av.warns) == ([], []), (av.findable, av.warns)
    assert pg.evaluate(SCROLLS) == before
    pg.context.close()


class _Server(BaseHTTPRequestHandler):
    html, writes = "", []

    def do_GET(self):  # noqa: N802
        body = _Server.html.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802
        _Server.writes.append(self.path)
        self.send_response(204)
        self.end_headers()

    def log_message(self, *a):
        pass


def test_the_search_probe_never_writes_to_the_walked_env(browser):
    """The probe runs in a copy of the page: a search that POSTs (an input named Filter inside a form that saves) is
    blocked there, so the env sees no write, and the check WARNs instead of judging a search it could not run."""
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Server)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    _Server.html = worklist(26, "<input type=search aria-label='Search' onkeydown=\"if(event.key==='Enter')"
                                "fetch('/api/save',{method:'POST'})\">")
    _Server.writes = []
    try:
        pg = browser.new_context(viewport={"width": 1280, "height": 720}).new_page()
        pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/")
        av = agent_view.AgentView({"id": "t", "golden": [{"click": "Open TARGET-7"}]}, CFG)
        av.observe(pg, 0)
        assert (len(av.findable), len(av.warns), _Server.writes) == (0, 1, []), (av.findable, av.warns, _Server.writes)
        assert "could not tell" in av.warns[0]
        pg.context.close()
    finally:
        srv.shutdown()


HOVER_MENU = ("<style>.menu{position:relative;display:inline-block;margin:200px}"
              ".dd{display:none;position:absolute;top:100%;left:0;background:#eee}"
              ".menu:hover .dd{display:block} .dd button{display:block;width:160px}</style>"
              "<div class=menu><button>Columns</button><div class=dd>"
              "<button onclick=\"this.textContent='Show MRN on'\">Show MRN</button><button>Show DOB</button></div></div>")


@pytest.mark.parametrize("opener", ["hover", "click"])
def test_the_screenshot_leaves_a_menu_held_open_by_hover_open(browser, opener):
    """Parking the pointer closed a CSS hover menu, so a second click in it failed: no parking after a golden hover
    step (no navigation since) or while a hover rule shows content."""
    golden = [{opener: "Columns"}, {"click": "Show MRN"}, {"click": "Show DOB"}]
    pg = page_with(browser, HOVER_MENU)
    av = agent_view.AgentView({"id": "t", "golden": golden}, CFG)
    av.observe(pg, 0)
    getattr(pg.get_by_role("button", name="Columns"), opener)()
    av.observe(pg, 1)
    pg.get_by_role("button", name="Show MRN").click()
    av.observe(pg, 2)
    assert pg.get_by_role("button", name="Show DOB").is_visible()
    pg.context.close()


def test_a_state_change_that_lands_on_an_identical_screen_is_red(browser):
    """Send with Hold closes the dialog onto a pixel-identical chart."""
    html = "<h1>Chart</h1><button onclick=\"document.getElementById('d').style.display='block'\">Fax</button>" \
           "<div id=d style='display:none'><button onclick=\"document.getElementById('d').style.display='none';" \
           "document.getElementById('m').innerText=window.SHOW||''\">Send</button></div><p id=m></p>"
    task = {"id": "t", "golden": [{"click": "Fax"}, {"click": "Send"}]}
    for show, n in (("", 1), ("Fax held for preview", 0)):
        pg = page_with(browser, html.replace("window.SHOW||''", repr(show)))
        av = agent_view.AgentView(task, CFG)
        av.observe(pg, 0)
        pg.get_by_role("button", name="Fax").click()
        av.observe(pg, 1)
        pg.get_by_role("button", name="Send").click()
        av.observe(pg, 2)
        snaps = [{"faxes": []}, {"faxes": [{"hold": True}]}]
        red = av.problems({"faxes": []}, snaps)
        assert sum("identical to one before" in r for r in red) == n, (show, red)
        pg.context.close()


def test_log_like_state_is_not_a_change():
    assert agent_view._changed({"visitCount": 1, "ui": {"tab": "a"}, "auditLog": [], "updatedAt": "1"},
                               {"visitCount": 2, "ui": {"tab": "b"}, "auditLog": [1], "updatedAt": "2"}) == []
    assert agent_view._changed({"faxes": []}, {"faxes": [{"to": "x"}]}) == [("faxes",)]
    # a clinical key that only contains a log word is state
    real = ("reviews", "visits", "medicalHistory", "appointmentTime", "previewHold")
    assert sorted(agent_view._changed({k: 0 for k in real}, {k: 1 for k in real})) == sorted((k,) for k in real)


def test_a_submit_with_a_blank_required_field_in_its_own_form_is_red(browser):
    """A blank '*Servicing Provider' in the request form stops an agent; a note editor's own required field beside the
    request form is not the request's."""
    html = ("<form><label for=a>*Servicing Provider:</label><input id=a><label for=b>Code</label><input id=b value=x>"
            "<button type=button>Submit</button></form>"
            "<form><label for=c>Content</label><textarea id=c required></textarea><button type=button>Save</button></form>")
    task = {"id": "t", "golden": [{"click": "Submit"}]}
    pg = page_with(browser, html)
    av = agent_view.AgentView(task, CFG)
    av.observe(pg, 0)
    av.shots.clear()  # compare only the required-field line
    red = av.problems({"r": 0}, [{"r": 1}])
    assert len(red) == 1 and "Servicing Provider" in red[0] and "Content" not in red[0], red
    pg.fill("#a", "Dr X")
    av2 = agent_view.AgentView(task, CFG)
    av2.observe(pg, 0)
    av2.shots.clear()
    assert av2.problems({"r": 0}, [{"r": 1}]) == []
    pg.context.close()


SUBMIT = {"click": "Submit to Payer"}


@pytest.mark.parametrize("html,step,n", [
    # a bare required attribute shows nothing beside a type=button that does not submit the form
    ("<form><label>Subject <input required></label><button type=button>Submit to Payer</button></form>", SUBMIT, 0),
    # a mark painted by the label's ::after is what the agent sees
    ("<style>label.r::after{content:' *'}</style><form><label class=r>Provider <input></label>"
     "<button type=button>Submit to Payer</button></form>", SUBMIT, 1),
    # "required" inside a label is a name, not a mark
    ("<form><label for=a>Date required</label><input id=a><button type=button>Submit to Payer</button></form>",
     SUBMIT, 0),
    # a row action beside a div panel's field: no form, dialog, fieldset or section holds both
    ("<div><div><label for=d>*Dose</label><input id=d></div><table><tr><td>Order 1</td><td>"
     "<button>Submit to Payer</button></td></tr></table></div>", SUBMIT, 0),
    # ... but a section does
    ("<section><label for=d>*Dose</label><input id=d><button>Submit to Payer</button></section>", SUBMIT, 1),
    # a checkbox in a form that autosaves submits nothing
    ("<form><label for=p>*Provider</label><input id=p><label><input type=checkbox> Urgent</label></form>",
     {"click": "Urgent", "role": "checkbox"}, 0),
], ids=["bare-attribute", "painted-mark", "required-in-name", "div-panel", "section", "checkbox"])
def test_required_counts_only_marks_an_agent_can_see(browser, html, step, n):
    task = {"id": "t", "golden": [step]}
    pg = page_with(browser, html)
    av = agent_view.AgentView(task, CFG)
    av.observe(pg, 0)
    av.shots.clear()
    assert len(av.problems({"r": 0}, [{"r": 1}])) == n
    pg.context.close()


@pytest.mark.parametrize("opener,closer,goal,n", [
    ("Authorization Details", "Cancel", "Open Authorization Details, then Cancel, then submit the request.", 1),
    ("Authorization Details", "Cancel", "Submit the request.", 0),
    # the goal names the opener only: the closing step is the agent's own way back
    ("Authorization Details", "Cancel", "Open Authorization Details and submit the request.", 0),
    # "review" holds "view" and "closed" holds "close", as letters, not words
    ("View", "Close", "Review the denial letter; the case is closed once the appeal reason is recorded.", 0),
])
def test_a_round_trip_the_goal_names_is_red(browser, opener, closer, goal, n):
    html = (f"<div id=a><button onclick=\"a.style.display='none';b.style.display='block'\">{opener}</button></div>"
            f"<div id=b style='display:none'><button onclick=\"b.style.display='none';a.style.display='block'\">{closer}"
            "</button></div>")
    task = {"id": "t", "goal": goal, "golden": [{"click": opener}, {"click": closer}]}
    pg = page_with(browser, html)
    av = agent_view.AgentView(task, CFG)
    av.observe(pg, 0)
    pg.get_by_role("button", name=opener).click()
    av.observe(pg, 1)
    pg.get_by_role("button", name=closer).click()
    av.observe(pg, 2)
    red = av.problems({"x": 0}, [{"x": 0}, {"x": 0}])
    assert sum("return to the same screen" in r for r in red) == n, (goal, red)
    pg.context.close()


@pytest.mark.parametrize("change,role,n", [
    # back on the chart summary already seen, only a ticking canvas clock differs in pixels
    ("", "button", 1),
    # a persisted checkbox shows its new state in pixels only, so the text check never decides it
    ("", "checkbox", 0),
    # a recoloured status, a reorder (a card moved between columns) and a toggled icon are on screen
    ("c.style.color='rgb(200,0,0)'", "button", 0),
    ("l.append(l.firstElementChild)", "button", 0),
    ("s.className='on'", "button", 0),
])
def test_same_route_and_same_text_after_a_state_change_is_red(browser, change, role, n):
    html = ("<canvas id=k width=20 height=20></canvas><script>let t=0;setInterval(()=>{const x=k.getContext('2d');"
            "x.fillStyle='rgb('+(t++%256)+',0,0)';x.fillRect(0,0,20,20)},16)</script>"
            "<style>.on{color:gold}</style><p id=c>Summary</p><ul id=l><li>Referral A</li><li>Referral B</li></ul>"
            f"<span id=s>&#9733;</span><button onclick=\"{change}\">Go</button>")
    task = {"id": "t", "golden": [{"click": "Go", "role": role}]}
    pg = page_with(browser, html)
    av = agent_view.AgentView(task, CFG)
    av.observe(pg, 0)
    pg.get_by_role("button", name="Go").click()
    av.observe(pg, 1)
    assert av.shots[0] != av.shots[1]  # the pixels differ: the text-and-elements comparison decides
    assert sum("identical to one before" in r for r in av.problems({"x": 0}, [{"x": 1}])) == n
    pg.context.close()


# Fold rule: a control on the page itself counts only where the page sits (agents do not scroll a page to look
# for an action, so a chart opened only from below the fold goes unreached)
CHART_LINK = "<div style='height:{top}px'>list</div><button style='height:{h}px'>Open chart</button><div style='height:900px'></div>"


@pytest.mark.parametrize("top,h,form,n_red", [
    (900, 24, False, 1),   # below the fold: RED
    (300, 24, False, 0),   # in the first screenful: quiet
    (716, 24, False, 1),   # a 4 px sliver at the fold is not visible
    (708, 24, False, 0),   # half or more on screen: visible
    (900, 24, True, 1),    # a <form> wrapper alone exempts nothing (wrapping a page must not dodge the rule)
], ids=["below-fold", "first-screen", "sliver-4px", "half-visible", "form-wrapper"])
def test_a_page_control_below_the_fold_is_red_unless_visible(browser, top, h, form, n_red):
    html = CHART_LINK.format(top=top, h=h)
    if form:
        html = f"<form role=form>{html}</form>"
    pg = page_with(browser, f"<style>body{{margin:0}}button{{display:block}}</style>{html}")
    av = agent_view.AgentView({"id": "t", "golden": [{"click": "Open chart"}]}, CFG)
    av.observe(pg, 0)
    assert len(av.findable) == n_red, av.findable
    if n_red:
        assert "below the fold of the page" in av.findable[0]
    pg.context.close()


FORM = ("<style>body{margin:0}input,button{display:block}</style><label>Note <input aria-label=Note></label>"
        "<div style='height:900px'></div><label>Code <input aria-label=Code></label><button>Submit</button>")


@pytest.mark.parametrize("golden,k,n_red", [
    ([{"click": "Submit"}], 0, 1),                                    # nothing filled: a below-fold action is RED
    ([{"fill": "Note", "text": "x"}, {"click": "Submit"}], 1, 0),     # filling the form: agents scroll it
    ([{"fill": "Code", "text": "x"}], 0, 0),                          # a field is exempt itself
    ([{"scroll": 900}, {"click": "Submit"}], 1, 0),                   # the advertised escape: scroll, then click
], ids=["unfilled-action", "after-a-fill", "a-field", "golden-scroll"])
def test_the_fold_rule_exempts_fields_and_a_form_being_filled(browser, golden, k, n_red):
    pg = page_with(browser, FORM)
    av = agent_view.AgentView({"id": "t", "golden": golden}, CFG)
    for j in range(k):
        av.observe(pg, j)
        if "scroll" in golden[j]:
            pg.mouse.move(640, 360)
            pg.mouse.wheel(0, golden[j]["scroll"])
            pg.wait_for_timeout(100)
    av.observe(pg, k)
    assert len(av.findable) == n_red, av.findable
    pg.context.close()


def test_one_fold_finding_per_control_not_per_step(browser):
    pg = page_with(browser, FORM)
    av = agent_view.AgentView({"id": "t", "golden": [{"click": "Submit"}, {"click": "Submit"}]}, CFG)
    av.observe(pg, 0)
    av.observe(pg, 1)
    assert len(av.findable) == 1, av.findable
    pg.context.close()
