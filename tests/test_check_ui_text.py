"""Planted-defect tests for check_ui_text.py: a control whose text no recording frame shows is a WARN, and an
UNRECORDED.md entry clears it. Frames are given as a pre-filled OCR cache, so no OCR engine is needed."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from test_check_scripts import dev_task, needs_zoo, project, result, run, serve, zoo_copy  # noqa: E402

import check_ui_text  # noqa: E402  (scripts dir is on sys.path via test_check_scripts)

TASKS = ("zoo-easy-1", "zoo-easy-2", "zoo-medium-1")
WARN = re.compile(r"^WARN .*?: \S+ '(.*)' appears in no recording frame", re.M)


def _frames(root: Path, text: str) -> None:
    v = root / "clone" / "frames" / "rec1"
    v.mkdir(parents=True)
    (v / "index.json").write_text(json.dumps([{"frame": "rec1_t00000", "t": 0.0}]))
    (v / "ocr.json").write_text(json.dumps({"rec1_t00000": text}))


def test_phrase_match_and_data_mask():
    ft = check_ui_text.FrameText({"a": "Worklist  Chart Review\nNew Fax  Send Fax", "b": "Demographcs Results"})
    assert ft.find("Chart Review") == "a" and ft.find("send fax") == "a"
    assert ft.find("Demographics") == "b"  # one OCR slip in a 12-letter word
    assert ft.find("Fax Review") is None and ft.find("Export to CSV") is None  # words must be adjacent, in order
    data = check_ui_text.state_strings({"p": [{"name": "Quill, Wilhelmina", "age": 77}]})
    for s in ("Quill, Wilhelmina", "Quill, Wilhelmina (77)", "02/20/2026", "Feb 20, 2026 9:00"):
        assert check_ui_text.is_data(s, data), s
    for s in ("Orders", "Quill, Wilhelmina - Orders"):
        assert not check_ui_text.is_data(s, data), s
    # data removed mid-string leaves ordered segments (review finding: "Page 1 of 3" never matched "page 2 of 5")
    data |= check_ui_text.state_strings({"cat": "notes"})
    assert check_ui_text.ui_part("Page 1 of 3", data) == ["page", "of"]
    assert check_ui_text.ui_part("Add Notes", data) == ["add notes"]  # a one-word state value does not cut a label
    # day and month names are data; words that only start like one are labels (review finding: "Decline" was cut)
    assert check_ui_text.ui_part("Decline", data) == ["decline"] and check_ui_text.ui_part("Monitoring", data)
    assert check_ui_text.ui_part("Due Monday, March 2", data) == ["due"]


def test_ledger_entries_are_whole_strings():
    """UNRECORDED.md records strings, not a bag of words: a short label that occurs only in a question or answer is
    not recorded (review finding: "Yes", "Fax" and "User" all counted)."""
    led = check_ui_text.ledger_entries("| detail | Transmit fax | asked user 11-04: yes |\n"
                                       "- `Send to payer` asked: Fax or portal? Answer: portal\n"
                                       "Review queue - user said keep it\n")
    assert {"transmit fax", "send to payer", "review queue"} <= led
    assert not {"yes", "fax", "user", "portal"} & led
    ft2 = check_ui_text.FrameText({"a": "Showing page 2 of 5", "b": "Add Note"})
    assert ft2.find(["page", "of"]) == "a" and ft2.find(["of", "page"]) is None
    assert ft2.find(["add notes"]) == "b"  # one OCR edit in a 5-letter word


@needs_zoo
def test_invented_label_warns_and_ledger_clears(tmp_path):
    tasks = [dev_task(t) for t in TASKS]
    # 1. the recording shows every string the clean zoo shows: GREEN, 0 WARN
    clean = project(tmp_path / "clean", tasks)
    _frames(clean, "")
    with serve(zoo_copy(tmp_path / "clean")) as base:
        rc, out = run("check_ui_text.py", clean, base)
        shown = WARN.findall(out)
        assert rc == 0 and shown and "Send fax" in shown, out  # empty recording: everything is unrecorded
        # a label equal to a state value some golden path stores (the "Compact" setting) is masked as data in a
        # golden run but checked in a routes-only run: the recording must cover both
        shown += [s for s in WARN.findall(run("check_ui_text.py", clean, base, "--no-golden")[1]) if s not in shown]
        (clean / "clone" / "frames" / "rec1" / "ocr.json").write_text(json.dumps({"rec1_t00000": "\n".join(shown)}))
        rc, out = run("check_ui_text.py", clean, base)
    assert rc == 0 and result(out).startswith("RESULT: GREEN") and ", 0 WARN" in result(out), out

    # 2. planted: the builder renamed the recorded "Send fax" button
    planted = project(tmp_path / "planted", tasks)
    _frames(planted, "\n".join(shown))
    zoo = zoo_copy(tmp_path / "planted", {"app/app.js": [
        ('data-bench-id="send">Send fax</button>', 'data-bench-id="send">Transmit fax</button>')]})
    with serve(zoo) as base:
        rc, out = run("check_ui_text.py", planted, base, "--no-golden")
        assert rc == 0 and WARN.findall(out) == ["Transmit fax"], out  # WARN, not RED, until the FP run
        # 3. the user confirmed the wording off-recording: the ledger entry clears it
        (planted / "clone" / "UNRECORDED.md").write_text("| detail | Transmit fax | asked user 11-04: yes |\n")
        rc, out = run("check_ui_text.py", planted, base, "--no-golden")
    assert WARN.findall(out) == [] and "1 in UNRECORDED.md, 0 WARN" in out, out


def test_no_frames_is_error(tmp_path):
    root = project(tmp_path, [])
    with serve(zoo_copy(tmp_path)) as base:
        rc, out = run("check_ui_text.py", root, base)
    assert rc == 2 and result(out).startswith("RESULT: ERROR — no clone/frames/"), out


# ---------------------------------------------------------------- recorded control values
FILTER = ('      <div style="position:fixed;top:400px;left:100px;width:600px;height:80px;background:#fff;color:#000;'
          'font:16px sans-serif"><span style="position:absolute;left:0;top:2px">Item List</span>'
          '<select aria-label="List filter" style="position:absolute;left:120px;top:0;width:160px;height:24px">'
          '<option>All Items</option></select><span style="position:absolute;left:300px;top:2px">Show</span>'
          '<span style="position:absolute;left:0;top:42px">Sort by</span></div>\n')
NAV = '      <a href="/settings" data-nav id="nav-settings">Settings</a>\n'


def _recording(root: Path, value: str) -> None:
    """screens.md maps /settings to one frame whose OCR boxes put the labels where the clone draws them and `value`
    in the filter's box (a pre-filled OCR box cache: no OCR engine needed)."""
    from PIL import Image
    v = root / "clone" / "frames" / "rec1"
    v.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1280, 720), "white").save(v / "rec1_t00000.png")
    (v / "index.json").write_text(json.dumps([{"frame": "rec1_t00000", "t": 0.0}]))
    (v / "ocr.json").write_text(json.dumps({"rec1_t00000": f"Item List {value} Show\nSort by"}))
    (v / "ocr_boxes.json").write_text(json.dumps({"rec1_t00000.png": [
        ["Item List", [100, 402, 186, 420]], [value, [226, 403, 300, 420]], ["Show", [400, 402, 440, 420]],
        ["Sort by", [100, 442, 150, 460]]]}))
    (root / "clone" / "trace").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "trace" / "screens.md").write_text("| s1 | /settings | rec1_t00000 | settings |\n")


@needs_zoo
def test_recorded_filter_value_missing_from_clone(tmp_path):
    # the recording switches a list filter to a value the clone never offers
    start = {**dev_task("zoo-easy-1"), "start": "/settings"}
    clean, planted, at_start = (project(tmp_path / n, [t]) for n, t in
                                (("clean", dev_task("zoo-easy-1")), ("planted", dev_task("zoo-easy-1")), ("start", start)))
    _recording(clean, "All Items")
    for r in (planted, at_start):
        _recording(r, "Archived")
    zoo = zoo_copy(tmp_path, {"app/index.html": [(NAV, NAV + FILTER)]})
    with serve(zoo) as base:
        rc0, out0 = run("check_ui_text.py", clean, base, "--no-golden")
        rc1, out1 = run("check_ui_text.py", planted, base, "--no-golden")
        rc2, out2 = run("check_ui_text.py", at_start, base, "--no-golden")
    assert rc0 == 0 and "recorded values: 1 control(s) checked against 1 frame(s): 0 WARN, 0 RED" in out0, out0
    assert rc1 == 0 and "WARN route /settings: 'List filter' shows 'Archived' in frame rec1_t00000" in out1, out1
    assert "recorded values: 1 control(s) checked against 1 frame(s): 1 WARN, 0 RED" in out1, out1
    # on a task's start screen the missing value is RED
    assert rc2 != 0 and "RED zoo-easy-1 start: 'List filter' shows 'Archived' in frame rec1_t00000" in out2, out2


def test_missing_values_needs_the_same_view():
    ctl = {"box": [220, 400, 380, 424], "text": "All Items", "options": ["All Items"]}
    texts = [("Item List", [100, 402, 186, 420]), ("Show", [400, 402, 440, 420]), ("Sort by", [100, 442, 160, 460])]
    frame = [("Item List", (100, 402, 186, 420)), ("Archived", (226, 403, 290, 420)), ("Show", (400, 402, 440, 420))]
    assert check_ui_text.missing_values(ctl, texts, frame) == ["Archived"]
    # a frame of another view (a dialog over it, labels elsewhere) is not read
    moved = [(t, (b[0] + 300, b[1] + 200, b[2] + 300, b[3] + 200)) for t, b in frame if t != "Archived"] + [frame[1]]
    assert check_ui_text.missing_values(ctl, texts, moved) == []
    # an OCR slip of a real option and a date are not missing values
    for v in ("Al Items", "12/04/2026"):
        f = [frame[0], (v, frame[1][1]), frame[2]]
        assert check_ui_text.missing_values(ctl, texts, f) == [], v
