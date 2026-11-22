"""Planted-defect tests for sweep_controls' disabled-control evidence and role/name checks.

Builds greyed four controls the original app has active, citing "unrecorded click" as the reason. Each test serves a
patched copy of the defect zoo (tests/fixtures/zoo, never modified) and runs the real script from a temp clone project.

    python3 -m pytest -q tests/test_sweep_evidence.py
"""
from __future__ import annotations

import json
import re

import fonts  # tests/fonts.py: a TrueType font on macOS and Linux
import pytest

from test_check_scripts import dev_task, needs_zoo, project, result, run, serve, zoo_copy

import check_ui_text  # noqa: E402  (scripts dir is on sys.path via test_check_scripts)
import frame_evidence  # noqa: E402

NAV = '      <a href="/settings" data-nav id="nav-settings">Settings</a>\n'
NO_EVIDENCE = "disabled without evidence: a recording frame or a user answer must show it disabled"
NO_ROLE = "clickable without role/name: agents and replay that find controls by role and name cannot reach it"


def _nav(extra: str) -> dict:
    return {"app/index.html": [(NAV, NAV + extra)]}


@needs_zoo
def test_disabled_control_needs_evidence(tmp_path):
    zoo = zoo_copy(tmp_path, _nav('      <button type="button" id="btn-archive" disabled style="opacity:.4">Archive</button>\n'))
    root = project(tmp_path, [dev_task("zoo-easy-1")])
    dj = root / "clone" / "disabled.json"
    with serve(zoo) as base:
        rc0, out0 = run("sweep_controls.py", root, base, "--route", "/settings")  # no disabled.json
        dj.write_text(json.dumps({"/settings": {"Archive": {"evidence": "looks greyed to me"}}}))
        rc1, out1 = run("sweep_controls.py", root, base, "--route", "/settings", "--control", "Archive")
        dj.write_text(json.dumps({"/settings": {"Archive": {"evidence": "frame v2_t81200.jpg"}}}))
        rc2, out2 = run("sweep_controls.py", root, base, "--route", "/settings")
    # fires: UNCITED row, counted, RESULT RED (a builder may not disable what the recording shows enabled)
    assert rc0 != 0 and f"clean         UNCITED   Archive  ({NO_EVIDENCE} [" in out0, out0
    assert "disabled without evidence: 1 of 1 disabled (clone/disabled.json absent or empty)" in out0, out0
    assert result(out0).startswith("RESULT: RED"), out0
    # an entry whose evidence is neither a frame nor a user answer does not count
    assert rc1 != 0 and "has evidence 'looks greyed to me'" in out1 and "1 of 1 disabled" in out1, out1
    # cited: DISABLED (OK), no WARN
    assert rc2 == 0 and "clean         DISABLED  Archive" in out2 and NO_EVIDENCE not in out2, out2
    assert "disabled without evidence: 0 of 1 disabled (clone/disabled.json)" in out2, out2
    assert "WARN" not in result(out2), out2


@needs_zoo
def test_clickable_needs_role_and_name(tmp_path):
    zoo = zoo_copy(tmp_path, _nav(
        '      <div id="div-open" style="cursor:pointer;padding:4px" onclick="this.textContent=\'Opened\'">Open</div>\n'
        '      <button type="button" id="btn-real" onclick="this.textContent=\'Done\'">Real</button>\n'))
    root = project(tmp_path, [dev_task("zoo-easy-1")])
    with serve(zoo) as base:
        rc, out = run("sweep_controls.py", root, base, "--route", "/settings")
    assert rc == 0 and result(out).startswith("RESULT: GREEN"), out
    # fires on the role-less div (its click still answers; the WARN is a separate row)
    assert "clean         ANSWERED  Open" in out, out
    assert f"clean         WARN      Open  ({NO_ROLE} (role generic, name 'Open')" in out, out
    # a real <button> answers and gets no role/name row
    assert "clean         ANSWERED  Real" in out, out
    assert not any(NO_ROLE in line and " Real " in line for line in out.splitlines()), out
    assert "clickable without role/name: 1" in out, out


# ---------------------------------------------------------------- a cited frame must show the control greyed
def _frame(root, items) -> None:
    """A synthetic recording frame with one text line per (label, colour)."""
    from PIL import Image, ImageDraw
    d = root / "clone" / "frames" / "v2"
    d.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (1280, 720), "white")
    dr = ImageDraw.Draw(im)
    font = fonts.font(22)
    for i, (text, colour) in enumerate(items):
        dr.text((60, 60 + 60 * i), text, fill=colour, font=font)
    im.save(d / "v2_t81200.jpg", quality=92)


needs_ocr = pytest.mark.skipif(check_ui_text.ocr_backend() is None, reason="no OCR engine (Vision or tesseract)")
PAGE = [("Worklist", "black"), ("Chart Review", "black"), ("Orders", "black"), ("Refresh", "black")]


@needs_ocr
def test_frame_contrast_classifier(tmp_path):
    _frame(tmp_path, PAGE + [("Send Fax", "black"), ("Archive", "#c8c8c8")])
    assert frame_evidence.verify_disabled(tmp_path, "frame v2_t81200.jpg", "Archive") is None  # greyed: holds
    why = frame_evidence.verify_disabled(tmp_path, "frame v2_t81200.jpg", "Send Fax")
    assert why and "at normal contrast" in why and "looks enabled there" in why, why
    assert "does not show 'Export'" in frame_evidence.verify_disabled(tmp_path, "frame v2_t81200.jpg", "Export")
    assert "is not in clone/frames" in frame_evidence.verify_disabled(tmp_path, "frame v2_t99999.jpg", "Export")
    assert frame_evidence.verify_disabled(tmp_path / "nowhere", "frame v2_t81200.jpg", "Send Fax") is None  # no frames


@needs_zoo
@needs_ocr
def test_cited_frame_showing_control_enabled_warns(tmp_path):
    zoo = zoo_copy(tmp_path, _nav('      <button type="button" id="btn-archive" disabled style="opacity:.4">Archive</button>\n'))
    root = project(tmp_path, [dev_task("zoo-easy-1")])
    (root / "clone" / "disabled.json").write_text(
        json.dumps({"/settings": {"Archive": {"evidence": "frame v2_t81200.jpg"}}}))
    _frame(root, PAGE + [("Archive", "black")])  # planted: the cited frame shows Archive at full contrast
    with serve(zoo) as base:
        rc, out = run("sweep_controls.py", root, base, "--route", "/settings")
        assert rc != 0 and "clean         UNCITED   Archive  (disabled, but its evidence does not hold: cited frame " \
                            "v2_t81200.jpg shows 'Archive' at normal contrast" in out, out
        assert "disabled without evidence: 0 of 1 disabled (clone/disabled.json); cited frame does not hold: 1" in out, out
        _frame(root, PAGE + [("Archive", "#c8c8c8")])  # the frame really shows it greyed: DISABLED, no WARN
        rc, out = run("sweep_controls.py", root, base, "--route", "/settings")
    assert rc == 0 and "clean         DISABLED  Archive" in out and "WARN" not in result(out), out


TOOLS = (
    '      <button type="button" id="btn-tools" onclick="document.getElementById(\'tools-dlg\').hidden=false">Tools'
    '</button>\n'
    '      <div id="tools-dlg" role="dialog" aria-modal="true" aria-label="Tools" hidden '
    'style="position:fixed;top:80px;left:80px;z-index:10;background:#fff;border:1px solid;padding:12px">\n'
    '        <div role="tablist"><button role="tab" type="button" aria-selected="true" onclick="document.getElementById(\'att-panel\').hidden=true;'
    'this.textContent=\'General \u2713\'">General</button>'
    ''
    '<button role="tab" type="button" onclick="document.getElementById(\'att-panel\').hidden=false;'
    'this.setAttribute(\'aria-selected\',\'true\')">Attachments</button></div>\n'
    '        <div id="att-panel" hidden><button type="button" disabled style="opacity:.4">Scan</button></div>\n'
    '        <p>Tool settings</p><button type="button" onclick="document.getElementById(\'tools-dlg\').hidden=true">Close</button>\n'
    '      </div>\n')


@needs_zoo
def test_controls_behind_a_dialog_tab_are_swept(tmp_path):
    # a dialog tab (like a New Fax dialog's Attachments tab) can hide greyed tools no other swept state reaches
    zoo = zoo_copy(tmp_path, _nav(TOOLS))
    root = project(tmp_path, [dev_task("zoo-easy-1")])
    with serve(zoo) as base:
        rc, out = run("sweep_controls.py", root, base, "--route", "/settings")
        (root / "clone" / "disabled.json").write_text(json.dumps(
            {"/settings": {"Tools > Attachments > Scan": {"evidence": "user: greyed until a scanner is set up"}}}))
        rc2, out2 = run("sweep_controls.py", root, base, "--route", "/settings", "--control", "Tools > Attachments > Scan")
    assert rc != 0 and f"dialog tab    UNCITED   Tools > Attachments > Scan  ({NO_EVIDENCE}" in out, out
    assert "EMPTY" not in out, out  # the dialog shows text; the Attachments panel shows a (greyed) button
    assert rc2 == 0 and "dialog tab    DISABLED  Tools > Attachments > Scan" in out2 and NO_EVIDENCE not in out2, out2


MORE = (
    '      <button type="button" id="btn-more" onclick="document.getElementById(\'more-menu\').hidden=false">More'
    '</button>\n'
    '      <div id="more-menu" role="menu" hidden style="position:fixed;top:60px;left:300px;z-index:10;background:#fff">'
    '<button role="menuitem" type="button" onclick="document.getElementById(\'more-menu\').hidden=true;'
    'document.getElementById(\'cc-dlg\').hidden=false">Contacts</button></div>\n'
    '      <div id="cc-dlg" role="dialog" aria-modal="true" aria-label="Contacts" hidden '
    'style="position:fixed;top:120px;left:300px;z-index:11;background:#fff;border:1px solid;padding:12px">'
    '<button type="button" disabled style="opacity:.4">Add PCP</button>'
    '<button type="button" onclick="document.getElementById(\'cc-dlg\').hidden=true">Close</button></div>\n')


@needs_zoo
def test_dialog_opened_from_a_menu_is_swept(tmp_path):
    # a menu item (like Actions > CC Results) can open a dialog whose greyed buttons no other state reaches
    zoo = zoo_copy(tmp_path, _nav(MORE))
    root = project(tmp_path, [dev_task("zoo-easy-1")])
    with serve(zoo) as base:
        rc, out = run("sweep_controls.py", root, base, "--route", "/settings")
    assert rc != 0 and re.search(rf"dialog in menu\s+UNCITED\s+More > Contacts > Add PCP  \({re.escape(NO_EVIDENCE)}", out), out


@needs_zoo
def test_disabled_but_painted_live_warns(tmp_path):
    # A lab build: Block A2 was drawn bright blue like its enabled neighbours but carried aria-disabled, so an agent
    # sees a live control that does nothing; a citation cannot clear it, only greying it (or enabling it) can
    zoo = zoo_copy(tmp_path, _nav('      <button type="button" id="btn-a2" aria-disabled="true">Block A2</button>\n'
                                  '      <button type="button" class="tab active" aria-disabled="true">Current View</button>\n'
                                  '      <style>#btn-go[disabled]{background:#5f676d;color:#fff;border-color:#5f676d}</style>'
                                  '<button type="button" id="btn-go" class="primary" disabled>Go</button>\n'
                                  '      <div style="background:#d4e9f4;padding:8px">' + ''.join(
                                      f'<button type="button" style="background:transparent;border:0;color:#4a7fa8" '
                                      f'onclick="this.textContent=\'Done {i}\'">Link {i}</button>' for i in range(5)) +
                                  '<button type="button" style="background:#a3abb0;color:#fff;border-color:#a3abb0" '
                                  'aria-disabled="true">Clear</button></div>\n'))
    root = project(tmp_path, [dev_task("zoo-easy-1")])
    (root / "clone" / "disabled.json").write_text(json.dumps({"/settings": {"Block A2": {"evidence": "user: no block yet"}}}))
    with serve(zoo) as base:
        rc, out = run("sweep_controls.py", root, base, "--route", "/settings")
    assert re.search(r"clean\s+WARN\s+Block A2  \(marked disabled, but painted like the enabled controls "
                     r"next to it \(contrast \d+ vs \d+\)", out), out
    assert "painted like an enabled control: 1" in out, out
    # greyed by a washed-out fill whose white text still contrasts (B1 "Clear from Worklist"): its own disabled
    # styling changes its fill, so it is greyed; and the selected tab is highlighted on purpose. Neither gets the
    # paint WARN, only the usual missing-evidence RED
    assert re.search(rf"clean\s+UNCITED\s+Current View  \({re.escape(NO_EVIDENCE)}", out), out
    assert re.search(rf"clean\s+UNCITED\s+Go  \({re.escape(NO_EVIDENCE)}", out), out
    # greyed by a missing class (inline style here), invisible to the attribute toggle, among faint header links as
    # on B3 (so the ink ratio alone reads it live): the grey-fill rule
    assert re.search(rf"clean\s+UNCITED\s+Clear  \({re.escape(NO_EVIDENCE)}", out), out


@needs_zoo
def test_already_selected_option_is_self(tmp_path):
    # A lab build: the Assign dialog preselects the current pathologist; clicking that row again rightly changes
    # nothing visible, which read as SILENT (a false RED). Another row still has to answer.
    zoo = zoo_copy(tmp_path, _nav(
        '      <ul role="listbox" aria-label="Users"><li role="option" aria-selected="true" '
        'onclick="this.dataset.n=1">Vance</li><li role="option" aria-selected="false" '
        'onclick="this.parentNode.firstChild.setAttribute(\'aria-selected\',\'false\');this.setAttribute(\'aria-selected\',\'true\');'
        'this.style.background=\'#123\';this.style.color=\'#fff\'">Reyes</li></ul>\n'
        # a multi-select option and two tabs that both claim selected: clicking can change something (review finding)
        '      <ul role="listbox" aria-multiselectable="true" aria-label="Tags"><li role="option" aria-selected="true" '
        'onclick="this.setAttribute(\'aria-selected\',\'false\');this.style.background=\'#123\';this.style.color=\'#fff\'">Tag A</li></ul>\n'
        '      <div role="tablist">' + ''.join(f'<button role="tab" aria-selected="true" onclick="this.textContent=\'Shown {t}\'">'
                                           f'Tab {t}</button>' for t in "XY") + '</div>\n'))
    root = project(tmp_path, [dev_task("zoo-easy-1")])
    with serve(zoo) as base:
        rc, out = run("sweep_controls.py", root, base, "--route", "/settings")
    assert rc == 0 and re.search(r"clean\s+SELF\s+Vance", out) and re.search(r"clean\s+ANSWERED\s+Reyes", out), out
    assert re.search(r"clean\s+ANSWERED\s+Tag A", out) and re.search(r"clean\s+ANSWERED\s+Tab X", out), out


@needs_zoo
def test_waypoint_reaches_a_control_only_a_task_shows(tmp_path):
    """A control greyed only in a state a task creates (Case Results greyed in a NEW case) is in no
    start state: the sweep reaches it by replaying the golden path up to the step that first shows it."""
    notes = "${r.notes.length ? `<ul class=\"notes\">"
    zoo = zoo_copy(tmp_path, {"app/app.js": [(notes, "${r.notes.length ? `<button type=\"button\" disabled "
                                                      "style=\"opacity:.4\">Delete note</button><ul class=\"notes\">")]})
    root = project(tmp_path, [dev_task("zoo-medium-1")])
    with serve(zoo) as base:
        rc, out = run("sweep_controls.py", root, base, "--task-start", "zoo-medium-1")
        rc0, out0 = run("sweep_controls.py", root, base, "--task-start", "zoo-medium-1", "--no-waypoints")
    # step 4 (Save note) first shows it; R3's page (step 1) is swept once, not again at step 4
    assert rc != 0 and "== / [task zoo-medium-1 step 4]  (1 checks)" in out, out
    assert f"clean         UNCITED   Delete note  ({NO_EVIDENCE} [" in out, out
    assert "== / [task zoo-medium-1 step 1]" in out and "waypoints: 2 states inside 1 tasks'" in out, out
    assert "step 5]" not in out, out  # the Send fax dialog was swept as an overlay at step 1
    assert "1 problem(s)" in result(out), out
    assert rc0 == 0 and "Delete note" not in out0 and "waypoints:" not in out0, out0


def test_hash_link_is_not_self(tmp_path):
    """href="#" (a dead link) shares the page's URL up to the fragment; comparing URLs without fragments called it
    SELF and never clicked it (review finding). Only an exact URL or an in-page anchor to an existing id is SELF."""
    zoo = zoo_copy(tmp_path, {"app/app.js": [("<h1>Worklist</h1>",
                                              "<h1 id=\"top\">Worklist</h1><a href=\"#\">Help</a> <a href=\"#top\">Top</a>")]})
    root = project(tmp_path, [dev_task("zoo-easy-1")])
    with serve(zoo) as base:
        outs = {c: run("sweep_controls.py", root, base, "--route", "/", "--control", c)[1] for c in ("Help", "Top")}
    rows = {c: next(line for line in o.splitlines() if line.startswith("clean ")) for c, o in outs.items()}
    assert rows["Help"].split()[1] != "SELF", outs["Help"]
    assert rows["Top"].split()[1] == "SELF" and "link to current page" in rows["Top"], outs["Top"]


def test_grey_toolbar_button_painted_like_its_neighbours_warns(tmp_path):
    """A toolbar of grey secondary buttons (Bootstrap btn-secondary): grey is the live look there, so a disabled one
    painted the same is painted live. The greyed-primary rule (mid-grey fill) exempted it (review finding); it now
    exempts only a grey fill most enabled neighbours do not share."""
    btn = 'style="background:#6c757d;color:#fff;border:0;padding:6px 10px;margin:2px"'
    bar = "<div>" + "".join(f"<button type=\\\"button\\\" {btn} onclick=\\\"this.textContent='Did {i}'\\\">Tool {i}</button>"
                            for i in range(4)) + f"<button type=\\\"button\\\" {btn} aria-disabled=\\\"true\\\">Archive</button></div>"
    zoo = zoo_copy(tmp_path, {"app/app.js": [("<h1>Settings</h1>", "<h1>Settings</h1>" + bar)]})
    root = project(tmp_path, [dev_task("zoo-easy-1")])
    (root / "clone" / "disabled.json").write_text(json.dumps({"/settings": {"Archive": {"evidence": "user: archived"}}}))
    with serve(zoo) as base:
        rc, out = run("sweep_controls.py", root, base, "--route", "/settings")
    assert re.search(r"clean\s+WARN\s+Archive  \(marked disabled, but painted like the enabled controls", out), out
    assert "painted like an enabled control: 1" in out and result(out).startswith("RESULT: GREEN"), out


def test_waypoint_shape_hides_entity_ids_from_the_state():
    import sweep_controls
    ids = sweep_controls._ids({"patients": [{"id": "chen-linda", "insurance": [{"member_id": "BSC147"}]},
                                            {"id": "patterson_margaret", "tab": "orders"}], "ui": {"mode": "x"}})
    assert ids == {"chen-linda", "patterson_margaret", "BSC147"}
    shape = lambda u: sweep_controls._shape("http://h" + u, ids)  # noqa: E731
    assert shape("/patient/chen-linda/orders") == shape("/patient/patterson_margaret/orders") == "/patient/:id/orders"
    assert shape("/patient/chen-linda/notes") == "/patient/:id/notes"  # another screen of the same entity stays apart
    assert shape("/calendar/event/E3") == "/calendar/event/:id"
    # a plain-word id (a folder "inbox", a tab "notes") is also a page's own path segment: never hidden
    words = sweep_controls._ids({"folders": [{"id": "inbox"}, {"id": "notes"}], "patients": [{"id": "chen-linda"}]})
    assert words == {"chen-linda"}
    assert sweep_controls._shape("http://h/inbox", words) == "/inbox"
    assert sweep_controls._shape("http://h/patient/chen-linda/notes", words) == "/patient/:id/notes"


@needs_zoo
def test_waypoint_sibling_entity_page_is_swept_once(tmp_path):
    """Two tasks open sibling referrals (R2, R3) whose pages show the same controls: the second is not a new state
    (G2: one "Event Link" was swept and reported on 6 tasks' event pages). The coverage key makes digit segments
    generic."""
    root = project(tmp_path, [dev_task("zoo-easy-1"), dev_task("zoo-medium-1")])
    with serve(zoo_copy(tmp_path)) as base:
        rc, out = run("sweep_controls.py", root, base, "--task-start", "zoo-easy-1", "--task-start", "zoo-medium-1")
    assert rc == 0 and "[task zoo-easy-1 step 1]" in out, out
    assert "[task zoo-medium-1 step 1]" not in out, out


# ---------------------------------------------------------------- empty panels and the original's own stub messages
TABS = ('      <div style="position:fixed;top:520px;left:700px;width:360px;background:#fff;color:#000"><div role="tablist"><button role="tab" type="button" aria-selected="true" onclick="pick(this, \'Overview text here\')">Overview</button>'
        '<button role="tab" type="button" onclick="pick(this, \'\')">Details</button>'
        '<button role="tab" type="button" onclick="pick(this, \'Entry one\')">History</button></div>\n'
        '      <div role="tabpanel" style="padding:8px"><h3 id="tp-h">Overview</h3><p id="tp-b">Overview text here</p></div>\n'
        '      <script>function pick(t, b) { document.querySelectorAll("[role=tab]").forEach((x) => '
        'x.setAttribute("aria-selected", String(x === t))); document.getElementById("tp-h").textContent = t.textContent; '
        'document.getElementById("tp-b").textContent = b; }</script></div>\n'
        '      <button type="button" onclick="document.getElementById(\'dlg-e\').hidden=false">Options</button>\n'
        '      <div id="dlg-e" role="dialog" aria-modal="true" hidden style="position:fixed;top:160px;left:300px;'
        'z-index:10;background:#fff;border:1px solid;padding:12px"><h2>Options</h2><button type="button" '
        'onclick="document.getElementById(\'dlg-e\').hidden=true">Close</button></div>\n')


@needs_zoo
def test_tab_or_dialog_with_no_content_is_empty(tmp_path):
    # plugin builds: tabs and dialogs that opened an empty panel passed as ANSWERED
    zoo = zoo_copy(tmp_path, _nav(TABS))
    root = project(tmp_path, [dev_task("zoo-easy-1")])
    with serve(zoo) as base:
        rc, out = run("sweep_controls.py", root, base, "--route", "/settings")
        (root / "clone" / "empty.json").write_text(json.dumps(
            {"/settings": {"Details": {"evidence": "user: recorded empty"}, "Options": {"evidence": "user: empty"}}}))
        rc2, out2 = run("sweep_controls.py", root, base, "--route", "/settings")
    # fires on the empty tab and the empty dialog; RED
    assert rc != 0 and re.search(r"clean\s+EMPTY\s+Details  \(opened a panel with no content", out), out
    assert re.search(r"clean\s+EMPTY\s+Options  \(opened a panel with no content", out), out
    # clean: a tab whose panel has text answers; the cited empty panels are ANSWERED
    assert re.search(r"clean\s+ANSWERED\s+History", out), out
    assert re.search(r"clean\s+ANSWERED\s+Details", out2) and re.search(r"clean\s+ANSWERED\s+Options", out2), out2
    assert "EMPTY" not in out2, out2


STUB_BTN = ('      <button type="button" onclick="document.getElementById(\'st\').textContent=\'Export not '
            'available for this record\'">Export</button><span id="st"></span>\n')


@needs_zoo
def test_recorded_stub_message_is_not_stub(tmp_path):
    # the original app answers Export with its own "not available" message: a faithful copy is no STUB
    zoo = zoo_copy(tmp_path, _nav(STUB_BTN))
    root = project(tmp_path, [dev_task("zoo-easy-1")])
    with serve(zoo) as base:
        rc, out = run("sweep_controls.py", root, base, "--route", "/settings", "--control", "Export")
        v = root / "clone" / "frames" / "rec1"
        v.mkdir(parents=True)
        (v / "index.json").write_text(json.dumps([{"frame": "rec1_t00000", "t": 0.0}]))
        (v / "ocr.json").write_text(json.dumps({"rec1_t00000": "Inbox\nExport not available for this record"}))
        rc2, out2 = run("sweep_controls.py", root, base, "--route", "/settings", "--control", "Export")
        (v / "ocr.json").write_text(json.dumps({"rec1_t00000": "Inbox\nExport complete"}))
        rc3, out3 = run("sweep_controls.py", root, base, "--route", "/settings", "--control", "Export")
    assert rc != 0 and re.search(r"clean\s+STUB\s+Export", out), out  # no recording: a stub
    assert rc2 == 0 and re.search(r"clean\s+ANSWERED\s+Export  \(recorded message 'Export not available for "
                                  r"this record' \(frame rec1/rec1_t00000\)", out2), out2
    assert rc3 != 0 and re.search(r"clean\s+STUB\s+Export", out3), out3  # the recording shows another message
