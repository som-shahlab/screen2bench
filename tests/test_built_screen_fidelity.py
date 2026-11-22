"""Built-screen fidelity: built = rendered where an agent clicks to, the shell gate, a second application with the
workflow, dialogs as overlays and the workflow record in the first rows."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import brief  # noqa: E402
import built  # noqa: E402
import layout_gate  # noqa: E402
import seed_check  # noqa: E402

STR = {"T01": {"alpha one", "beta two", "gamma three", "delta four"}}


def st(shape, text, kind="page", agent=True):
    return {"shape": shape, "text": text, "kind": kind, "agent": agent}


@pytest.mark.parametrize("states,dialogs,want", [
    ([st("/a", "Alpha one Beta two")], set(), (True, 0.5, False)),                    # 50% renders: built
    ([st("/a", "Alpha one")], set(), (False, 0.25, False)),                           # under 50%
    ([st("/a", "Alpha one"), st("/a", "beta two", "tab")], set(), (False, 0.25, False)),  # states apart
    ([st("/a", "Alpha one"), st("/a", "alpha one beta two", "tab")], set(), (True, 0.5, False)),  # one tab draws it
    ([st("/a", "Alpha one"), st("/b", "beta two")], set(), (False, 0.25, False)),     # spread over two routes
    ([st("/a", "Alpha one Beta two", agent=False)], set(), (False, 0.0, False)),      # only row 4 / below the fold
    ([st("/a", "x"), st("/a", "alpha one beta two", "dialog")], {"T01"}, (True, 0.5, False)),  # overlay: built
    ([st("/a/view", "alpha one beta two gamma three")], {"T01"}, (False, 0.0, True)),  # dialog built as a route
], ids=["half", "under", "tab-child-apart", "tab-child-whole", "two-routes", "not-agent", "dialog-overlay", "dialog-as-route"])
def test_built_needs_half_the_strings_at_one_agent_route(states, dialogs, want):
    v = built.judge(STR, states, dialogs)["T01"]
    assert (v["built"], v["share"], v["as_route"]) == want


def test_type_strings_drop_shared_chrome_short_digits_and_a_dialogs_parent():
    ui = ["Header", "Nav", "Home"]
    screens = [{"id": f"s{i:03d}", "ui": ui + [f"own{chr(97 + i)} label"]} for i in range(4)]
    screens[1]["ui"] += ["ab", "Row 12", "Fax cover"]
    screens[2]["ui"] = screens[1]["ui"] + ["Send fax"]
    types = {"T1": {"screens": ["s001"]}, "T2": {"screens": ["s002"], "dialog": "s001"}}
    got = built.type_strings(screens, types)
    assert got == {"T1": {"ownb label", "fax cover"}, "T2": {"send fax"}}


def test_written_verdict_has_the_schema_holds_read(tmp_path):
    v = built.judge({"T01": {"alpha one"}, "T02": {"zeta"}}, [st("/", "alpha one")])
    doc = json.loads(built.write(tmp_path, v, "abc123").read_text())
    assert doc == {"head": "abc123", "all_built": False, "timed": False, "rendered": [],
                   "types": {"T01": {"built": True, "share": 1.0}, "T02": {"built": False, "share": 0.0}}}
    assert (tmp_path / "clone" / "evidence" / "built-abc123.json").is_file()


def test_states_of_one_shape_never_pool_across_records():
    # two records' pages under one route shape each draw a quarter; no single page draws half
    v = built.judge(STR, [st("/p/:id/tab", "alpha one"), st("/p/:id/tab", "beta two")])["T01"]
    assert (v["built"], v["share"]) == (False, 0.25)


@pytest.mark.parametrize("drawn,skip,want", [
    ({"s1": "Coverage plan Group number Subscriber name Payer phone"}, set(), {"s1": 1.0}),   # full tab
    ({"s1": "Coverage plan"}, set(), {"s1": 0.25}),                                           # empty shell
    ({"s1": "Coverage plan", "s2": "anything"}, {"s1"}, {}),                                    # dialog screen: skipped
    ({"s1": ["Coverage plan", "Coverage plan Group number Subscriber name"]}, set(), {"s1": 0.75}),  # in-page tab: best state
], ids=["full", "shell", "dialog-skipped", "route-states-best"])
def test_screen_shares_measure_each_listed_screen_at_its_own_route(drawn, skip, want):
    sstr = {"s1": {"coverage plan", "group number", "subscriber name", "payer phone"}, "s2": set()}
    assert built.screen_shares(sstr, drawn, skip) == want


def test_screen_strings_drop_shared_chrome():
    ui = ["Header", "Nav", "Home"]
    screens = [{"id": f"s{i}", "ui": ui + [f"own{chr(97 + i)} label", "Row 12"]} for i in range(4)]
    assert built.screen_strings(screens) == {f"s{i}": {f"own{chr(97 + i)} label"} for i in range(4)}


def test_written_verdict_records_thin_screens_and_rendered_types(tmp_path):
    v = {"T01": {"built": False, "share": 0.6, "thin": ["s009"]}, "T02": {"built": True, "share": 0.8}}
    doc = json.loads(built.write(tmp_path, v, "abc", rendered={"T01"}).read_text())
    assert doc["types"]["T01"] == {"built": False, "share": 0.6, "thin": ["s009"]}
    assert doc["rendered"] == ["T01"] and doc["all_built"] is False


# ---------------------------------------------------------------- brief: ordering and the dialog flag
CHROME = ["Main header", "Patients", "Schedule", "Reports"]


def test_brief_flags_overlays_and_pulls_the_second_apps_tour_screens_into_the_workflow():
    page = {"id": "s001", "ui": CHROME + ["Orders", "Status", "Supplier"]}
    dialog = {"id": "s002", "ui": CHROME + ["Orders", "Status", "Supplier", "Report viewer", "Print", "Close"]}
    other = {"id": "s003", "ui": CHROME + ["Something else", "Totally"]}
    portal = {"id": "s004", "ui": ["Fax portal", "Inbox", "New fax"]}
    portal_tour = {"id": "s005", "ui": ["Fax portal", "Inbox", "Sent items"]}
    unrelated = {"id": "s006", "ui": ["Login page"]}
    screens = [page, dialog, other, portal, portal_tour, unrelated]
    tl = {"wf": [(0, 1, "s001"), (1, 2, "s002"), (2, 3, "s004")], "tour": [(0, 1, "s003"), (1, 2, "s005")]}
    assert brief.dialog_parents(screens, set(CHROME), tl) == {"s002": "s001"}
    assert brief.second_app(screens, set(CHROME), ["s001", "s002", "s004"]) == ["s005"]


def test_recorded_types_read_the_dialog_flag(tmp_path):
    d = tmp_path / "clone" / "private" / "brief"
    d.mkdir(parents=True)
    (d / "T01.md").write_text("### s001 · workflow · T01 · x · key frames v/f\n")
    (d / "T02.md").write_text("### s002 · secondary · T02 · x · dialog over s001 · key frames v/f\n")
    got = brief.recorded_types(tmp_path)
    assert got["T01"]["dialog"] is None and got["T02"] == {"screens": ["s002"], "workflow": False, "dialog": "s001"}


# ---------------------------------------------------------------- shell gate
def frame(path: Path, header: str, nav: str) -> Path:
    im = Image.new("RGB", (1280, 720), "white")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 1280, 100), fill=header)
    d.rectangle((0, 100, 220, 720), fill=nav)
    for y in range(140, 700, 40):
        d.text((20, y), "Menu item", fill="white")
        d.line((300, y, 1200, y), fill="black")
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    return path


def project(tmp_path: Path, clone_header: str, paste: bool = False) -> Path:
    rec = frame(tmp_path / "clone" / "frames" / "v" / "f.jpg", "#1f4e79", "#2e75b6")
    d = tmp_path / "clone" / "private"
    (d / "brief").mkdir(parents=True)
    (d / "brief" / "T01.md").write_text("### s001 · workflow · T01 · x · key frames v/f\n")
    (d / "compare").mkdir()
    (d / "compare" / "scores.json").write_text(json.dumps({"s001": {"look": 0.5}}))
    frame(d / "compare" / "clone_s001.png", clone_header, "#2e75b6" if clone_header != "white" else "white")
    if paste:
        (tmp_path / "app").mkdir()
        Image.open(rec).save(tmp_path / "app" / "bg.png")
    return tmp_path


@pytest.mark.parametrize("header,paste,ok", [
    ("#1f4e79", False, True),   # the recorded shell drawn
    ("white", False, False),    # a white shell
    ("#1f4e79", True, False),   # a recorded frame pasted into app/
], ids=["shell", "white-shell", "pasted-frame"])
def test_layout_ok_scores_the_shell_regions_and_refuses_pasted_frames(tmp_path, header, paste, ok):
    got, why = layout_gate.layout_ok(project(tmp_path, header, paste))
    assert got is ok, why


def test_layout_ok_without_a_shell_compare_says_to_run_it(tmp_path):
    ok, why = layout_gate.layout_ok(tmp_path)
    assert not ok and "compare_sheet.py" in why


# ---------------------------------------------------------------- workflow record in the first rows
def test_seed_no_longer_reds_a_workflow_record_below_row_3():
    """There is no row-position RED: it would push a build to reorder recorded data."""
    assert not hasattr(seed_check, "workflow_rows")


def test_seed_check_reads_golden_paths_from_the_project(tmp_path):
    (tmp_path / "clone" / "tasks").mkdir(parents=True)
    (tmp_path / "clone" / "tasks" / "t1.json").write_text(json.dumps({"golden": [{"goto": "/order/ORD005"}]}))
    assert seed_check.golden_ids(tmp_path) == [json.dumps({"goto": "/order/ORD005"})]
