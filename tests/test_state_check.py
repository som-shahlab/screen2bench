"""state_check.py: recorded states of a listed screen the clone cannot show, the kind reach passes: the New Fax
dialog's Attachments tab built as a heading, the notes editor opening on "Edit Note" with the recorded "My Note" an
inert span, and the fax list behind the New Fax dialog reachable only after a send.
Invented frames and app below, no recording."""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
SCRIPTS = PLUGIN / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import state_check  # noqa: E402

GREY, LIGHT, WHITE, TEXT, BLUE = (200, 205, 210), (242, 246, 247), (255, 255, 255), (40, 44, 48), (58, 83, 159)


def frame(root: Path, stem: str, labels: list) -> str:
    """Draw a 1280x720 key frame of labels (text, x0, y0, fill or None, ink) with its OCR boxes; returns its path."""
    d = root / "clone" / "frames" / "S2_wf"
    d.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (1280, 720), WHITE)
    g = ImageDraw.Draw(im)
    boxes = []
    for text, x0, y0, fill, ink in labels:
        x1, y1 = x0 + 9 * len(text), y0 + 12
        if fill:
            g.rectangle([x0 - 10, y0 - 9, x1 + 10, y1 + 9], fill=fill)
        for y in range(y0 + 2, y1 - 1, 3):  # strokes for the glyphs
            g.line([x0, y, x1, y], fill=ink)
        boxes.append([text, x0, y0, x1, y1])
    im.save(d / f"{stem}.jpg", quality=95, subsampling=0)  # 1 px strokes keep their colour
    f = d / "ocr_words.json"
    data = json.loads(f.read_text()) if f.is_file() else {"version": 1, "engine": "test", "frames": {}}
    data["frames"][stem] = boxes
    f.write_text(json.dumps(data))
    return f"clone/frames/S2_wf/{stem}.jpg"


def row(texts, y, sel=None, gap=30, fill=GREY, sel_fill=LIGHT, ink=TEXT, sel_ink=TEXT, x=300):
    out = []
    for t in texts:
        out.append((t, x, y, (sel_fill if t == sel else fill) if fill else None, sel_ink if t == sel else ink))
        x += 9 * len(t) + gap
    return out


def column(texts, x, y, sel=None, pitch=28):
    gaps = pitch if isinstance(pitch, list) else [pitch] * len(texts)
    return [(t, x, y + sum(gaps[:i]), LIGHT if t == sel else None, TEXT) for i, t in enumerate(texts)]


@pytest.mark.parametrize("labels,want", [
    (row(["Main", "Cover Sheet", "Attachments", "More Options"], 100, sel="Attachments"),  # a lighter tab
     [(["Main", "Cover Sheet", "Attachments", "More Options"], "Attachments")]),
    (row(["Edit Note", "My Note"], 300, sel="My Note", gap=18, fill=None, sel_ink=BLUE),  # coloured ink of two
     [(["Edit Note", "My Note"], "My Note")]),
    (row(["Cancel", "Send Fax"], 600, sel="Send Fax", gap=76), []),  # a dialog's buttons: too far apart for tabs
    (row(["Summary", "Orders", "Results"], 100), []),  # tabs, none drawn selected
    (row(["EMR", "Storyboard", "In Basket", "Patient"], 100, sel="EMR", fill=None, sel_ink=BLUE), []),  # a logo's
    # coloured ink in a long nav row is not a selected tab (a bold "EMR" beside the filled "Patient" tab)
    (column(["General", "Procedures", "Diagnoses", "Services"], 170, 136, sel="Diagnoses"),  # a side list
     [(["General", "Procedures", "Diagnoses", "Services"], "Diagnoses")]),
    (column(["Surgery", "Cardiology", "Surgery", "Neurology"], 170, 136, sel="Cardiology"), []),  # a table column
    (column(["Pending", "Primary", "Routine"], 170, 136, sel="Primary", pitch=[28, 60, 28]), []),  # label/value
])
def test_strips_find_the_selected_label_of_a_tab_row_or_side_list(tmp_path, labels, want):
    kf = frame(tmp_path, "S2_wf_t001", labels)
    assert state_check.strips(tmp_path, kf, []) == want


CHROME = [("FaxDesk", 20, 10), ("File", 20, 40), ("Edit", 70, 40), ("Tools", 120, 40), ("New Fax", 20, 70),
          ("Delete", 100, 70), ("Refresh", 1150, 70), ("Main folder", 20, 200), ("Trash", 20, 230),
          ("Workflows", 20, 260)]
DIALOG = [("New Fax dialog", 320, 90), ("Recipient name", 330, 200), ("Fax number", 330, 240),
          ("Voice number", 330, 280), ("Company", 330, 320), ("City", 330, 360), ("Send Fax", 800, 600),
          ("Cancel", 700, 600)]
LIST = [("Forward to Fax", 330, 120), ("Route to User", 500, 120), ("Recipient", 330, 200), ("Date Time", 600, 200),
        ("Status", 800, 200)]


def boxes(ws):
    return [(t, [x, y, x + 9 * len(t), y + 12]) for t, x, y in ws]


@pytest.mark.parametrize("a,b,want", [
    (CHROME + DIALOG, CHROME + LIST, "route"),  # the route draws a dialog over the list
    (CHROME + LIST, CHROME + DIALOG, "other"),  # the recording opens the dialog over the route's list
    (CHROME + DIALOG, CHROME + DIALOG[2:4] + [("Pages", 330, 450), ("Native", 600, 450), ("Description", 330, 500)],
     None),  # a panel swapped inside the screen: fields kept in place inside the changed box
    (DIALOG, LIST, None),  # nothing kept in place: another page
])
def test_overlay_tells_a_dialog_over_its_window_from_a_panel_swap_or_another_page(a, b, want):
    got = state_check.overlay(boxes(a), boxes(b))
    assert (got[0] if got else None) == want


def test_a_build_without_prep_packets_is_not_applicable(tmp_path, capsys):
    assert state_check.main([str(tmp_path), "--base-url", "http://127.0.0.1:9"]) == 0
    assert "not applicable" in capsys.readouterr().out


def free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def screen(root, sid, path, html, script=""):
    (root / "app" / "screens" / f"{sid}.js").write_text(
        f"bench.screen({{id: '{sid}', path: '{path}', title: '{sid}', render(root) {{ root.innerHTML = '{html}';"
        f" {script} }}}});\n")


def chrome_html():
    return "".join(f"<div>{t}</div>" for t, _, _ in CHROME)


@pytest.mark.parametrize("variant", ["broken", "fixed", "partial"])
def test_state_check_reds_each_recorded_state_the_clone_cannot_show_and_clears_once_built(tmp_path, capsys, variant):
    """Broken: Attachments a heading, Cancel leaves the fax app, the editor opens on Edit Note with My
    Note inert. Fixed: Attachments a tab that swaps the panel, Cancel returns to the fax list, the editor opens on
    My Note. The fire test and its clean twin. Partial: Cancel returns to a fax list missing most of its
    recorded labels (a WARN, the state is reachable) and the selected editor tab carries its sibling's label with the
    recorded one a heading (RED: relabel it)."""
    fixed = variant != "broken"
    port = free_port()
    root = tmp_path
    (root / "clone").mkdir()
    (root / "clone" / "config.json").write_text(json.dumps({"base_url": f"http://127.0.0.1:{port}"}))
    scaffold = SCRIPTS / "scaffold.py"
    assert subprocess.run([sys.executable, str(scaffold), str(root)], cwd=root, capture_output=True).returncode == 0
    tabs = ["Main", "Cover Sheet", "Attachments", "More Options"]
    chrome = [(t, x, y, None, TEXT) for t, x, y in CHROME]
    dialog = [(t, x, y, None, TEXT) for t, x, y in DIALOG]
    k1 = frame(root, "S2_wf_t001", chrome + dialog + row(tabs, 130, sel="Main", x=330))
    k2 = frame(root, "S2_wf_t002", chrome + dialog[:1] + row(tabs, 130, sel="Attachments", x=330)
               + [(t, 330, 200 + 40 * i, None, TEXT) for i, t in enumerate(["Description", "Native", "Pages"])])
    k3 = frame(root, "S2_wf_t003", chrome + [(t, x, y, None, TEXT) for t, x, y in LIST])
    k4 = frame(root, "S2_wf_t004", row(["Edit Note", "My Note"], 300, sel="My Note", gap=18, fill=None,
                                       sel_ink=BLUE, x=900) + [("Subject", 900, 360, None, TEXT)])
    for sid, states in (("s021", [("s021.1", 7, k1), ("s021.2", 4, k2), ("s021.3", 2, k3)]),
                        ("s009", [("s009.1", 3, k4)])):
        (root / "clone" / "private" / "packets" / sid).mkdir(parents=True)
        (root / "clone" / "private" / "packets" / sid / "packet.json").write_text(json.dumps(
            {"id": sid, "states": [{"id": i, "frames": n, "key_frame": k} for i, n, k in states]}))
    (root / "clone" / "trace").mkdir()
    (root / "clone" / "trace" / "screens.md").write_text("s001 | / | home\ns009 | /notes | editor\n"
                                                         "s021 | /fax/new | new fax\n")
    tab_html = "".join(f"<button class=\\\"tab\\\">{t}</button>" if fixed or t != "Attachments" else f"<b>{t}</b>"
                       for t in tabs)
    body = "".join(f"<div>{t}</div>" for t, _, _ in DIALOG if t not in ("Send Fax", "Cancel"))
    swap = (" root.querySelectorAll('.tab').forEach((b) => b.addEventListener('click', () => {"
            " root.querySelector('#body').innerHTML = b.textContent === 'Attachments' ?"
            " '<div>Description</div><div>Native</div><div>Pages</div>' : ''; }));")
    screen(root, "faxnew", "/fax/new",
           chrome_html() + f"<div id=\\\"dlg\\\">{tab_html}<div id=\\\"body\\\">{body}</div>"
           "<button id=\\\"send\\\">Send Fax</button><button id=\\\"cancel\\\">Cancel</button></div>",
           swap + f" root.querySelector('#cancel').addEventListener('click', () => bench.navigate("
           f"'{'/fax' if fixed else '/'}'));")
    screen(root, "fax", "/fax", chrome_html() + "".join(f"<div>{t}</div>" for t, _, _ in
                                                        (LIST[:2] if variant == "partial" else LIST)))
    on, off = ("My Note", "Edit Note") if fixed else ("Edit Note", "My Note")
    notes = (f"<div><span class=\\\"on\\\">{on}</span><span>{off}</span></div>" if variant != "partial" else
             "<div><span>Edit Note</span><span class=\\\"on\\\">Edit Note</span></div><h2>My Note</h2>")
    screen(root, "notes", "/notes", notes + "<div>Subject</div>")
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(port)], cwd=root,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/__bench/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        rc = state_check.main([str(root), "--base-url", base])
        out = capsys.readouterr().out
        if variant == "fixed":
            assert rc == 0 and "RED" not in out and "WARN" not in out and "RESULT: GREEN" in out, out
        elif variant == "partial":
            reds = [ln for ln in out.splitlines() if ln.startswith("RED ")]
            assert rc == 1 and reds == ["RED tab s009 s009.1: recorded with the 'My Note' tab selected; on /notes the "
                                        "selected tab reads 'Edit Note': relabel it 'My Note'"], out
            assert ("WARN window s021 s021.3: reached but incomplete: a click or Escape closes the dialog onto its "
                    "window, but 3 of its 5 recorded labels are missing ('Recipient', 'Date Time', 'Status')") in out, out
        else:
            assert rc == 1 and "RESULT: RED" in out, out
            assert "RED tab s021 s021.2: the recording switches to the 'Attachments' tab" in out, out
            assert "on /fax/new it is a <b> a click does not change" in out, out
            assert "RED window s021 s021.3:" in out and "make Cancel/close return to it" in out, out
            assert "RED tab s009 s009.1: recorded with the 'My Note' tab selected" in out, out
            assert "/notes opens on 'Edit Note'" in out, out
            reds = [ln for ln in out.splitlines() if ln.startswith("RED ")]
            assert len(reds) == 3, out  # the Main tab the route opens on is not flagged
            assert all(len(f"states: {ln}") <= 240 for ln in reds), reds  # quick_check shows 240 characters a line
    finally:
        srv.terminate()
        srv.wait(5)
