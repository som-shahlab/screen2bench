"""Golden replay misses (V2) get a cause and a fix, not a rerun.
1. names.py lists a live page's names as the episode runner's getters resolve them (a glyph, a required marker and an
   aria-label override change the name a step must use).
2. A click on a native <option> and a fill on something that takes no typed text are named REDs with the step to write.
3. A step that finds nothing names the page it is on and the app file that holds its text (or that none does); a
   screen unit's brief lists the golden steps that act on or leave its screens.
Each case fails without the fix."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent / "bench-clone"
VB = PLUGIN / "skills" / "verify-benchmark" / "scripts"
sys.path.insert(0, str(VB))
sys.path.insert(0, str(PLUGIN / "skills" / "clone-from-videos" / "scripts"))
import walk_golden as wg  # noqa: E402
from test_check_scripts import ZOO, needs_zoo, serve, zoo_copy  # noqa: E402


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


# 1. names.py
def test_names_are_the_ones_the_episode_runner_resolves(page):
    import names
    page.set_content('<a href="#r">→ Open record</a>'
                     '<label for=r>* Reason:</label><select id=r aria-label="Reason"><option>A</option></select>'
                     '<label for=n>Note</label><input id=n>'
                     '<p>Plain words</p><button>Save</button><button>Save</button>')
    rows = {(r['step'], r['name']): r for r in names.list_names(page)}
    assert ('click', '→ Open record') in rows and ('click', 'Open record') not in rows
    assert rows[('select', 'Reason')]['usable'] and not any(n == '* Reason:' and r['usable'] for (_, n), r in rows.items())
    assert ('fill', 'Note') in rows and rows[('fill', 'Note')]['walker'] == 'ok'
    assert ('click', 'Plain words') not in rows             # text nothing acts on
    assert rows[('click', 'Save')]['matches'] == 2           # twins: the row says so


@needs_zoo
def test_names_cli_on_the_zoo_lists_the_golden_first_step(tmp_path):
    zoo = zoo_copy(tmp_path)
    gold = json.loads((ZOO / "clone" / "golden" / "zoo-easy-1.json").read_text())["steps"][0]
    with serve(zoo) as base:
        r = subprocess.run([sys.executable, str(VB / "names.py"), "--base-url", base, "--route", "/", "--json"],
                           capture_output=True, text=True, timeout=120, cwd=tmp_path)
    assert r.returncode == 0, r.stdout[-600:] + r.stderr[-600:]
    rows = json.loads(r.stdout)["names"]
    assert any(x["step"] == "click" and x["name"] == gold["click"] and x["walker"] == "ok" for x in rows)


# 2. wrong control type
def test_click_on_a_native_option_names_the_select_step(page):
    page.set_content('<label for=s>Status</label><select id=s><option>Open</option><option>Closed</option></select>')
    r = wg.do_step(page, {'click': 'Closed'}, CFG, wait_ms=300)
    assert not r['ok'] and '"select": "Status"' in r['error'] and '"option": "Closed"' in r['error'], r
    assert r['error'].startswith("no visible control showing 'Closed'"), r['error']   # fanout routes a repair by it


@pytest.mark.parametrize('html,fix', [
    ('<label for=s>Status</label><select id=s><option>Open</option></select>', 'a select step'),
    ('<div role=combobox aria-label="Status" tabindex=0>Open</div>', 'not its wrapper'),
])
def test_fill_on_a_control_that_takes_no_text_names_the_fix(page, html, fix):
    page.set_content(html)
    r = wg.do_step(page, {'fill': 'Status', 'text': 'x'}, CFG, wait_ms=300)
    assert not r['ok'] and fix in r['error'] and 'fault in the check' not in r['error'], r


# 3. where the missing name lives
def _app(tmp_path: Path, text: str) -> Path:
    (tmp_path / "app" / "screens").mkdir(parents=True)
    (tmp_path / "app" / "screens" / "record.js").write_text(f"bench.screen({{render: () => `<button>{text}</button>`}})\n")
    return tmp_path


@pytest.mark.parametrize('src,want', [('Open full record', 'app/screens/record.js'),
                                      ('Something else', 'no app source file holds')])
def test_miss_names_the_route_and_the_file_with_the_text(page, tmp_path, src, want):
    root = _app(tmp_path, src)
    page.set_content('<a href="#x">Worklist</a>')
    r = wg.do_step(page, {'click': 'Open full record'}, {**CFG, '_root': str(root)}, wait_ms=300)
    assert not r['ok'] and r['error'].startswith('no visible control showing') and want in r['error'], r['error']
    assert 'The page is at' in r['error'], r['error']


def test_brief_lists_only_steps_on_labels_its_screens_alone_draw_and_no_next_step_names(tmp_path):
    import fanout
    root = tmp_path
    for sid, rows in (("s001", ["Worklist", "Save", "Patient list", "Open full record"]), ("s002", ["Worklist", "Save", "Coverage"])):
        (root / "clone" / "private" / "packets" / sid).mkdir(parents=True)
        (root / "clone" / "private" / "packets" / sid / "checklist.txt").write_text(
            "".join(f"[10,{10 * i}] {r}\n" for i, r in enumerate(rows)))
    (root / "clone" / "tasks").mkdir(parents=True)
    (root / "clone" / "tasks" / "t1.json").write_text(json.dumps({"id": "t1", "start": "/c", "golden": [
        {"click": "Worklist"}, {"click": "Open full record"}, {"click": "Coverage"},
        {"select": "Decision", "option": "Deny"}, {"click": "Save"}]}))
    types = {"T01": {"workflow": True, "screens": ["s001"]}, "T02": {"workflow": True, "screens": ["s002"]}}
    text = fanout.brief(root, "u-list", ["T01"], types, {}, {"s001": "/", "s002": "/c"}, 9100, False)
    sec = text.split("## Golden steps that act on or leave your screens", 1)
    assert len(sec) == 2, text[-800:]
    body = sec[1].split("\n## ")[0]
    assert '- click "Open full record" (t1 step 2); the step after it acts on another screen or state' in body
    s002 = fanout.brief(root, "u-cov", ["T02"], types, {}, {"s001": "/", "s002": "/c"}, 9101, False)
    assert '- click "Save" (t1 step 5)' in s002.split("## Golden steps that act on or leave your screens", 1)[1]
    assert "no-op" in body and "sibling" in body
    # shared nav and next-step targets; a Save after an unrecorded field is ambiguous and may reach both screens
    for leak in ('"Worklist"', "Coverage", "Deny", "Decision"):
        assert leak not in body, leak


@pytest.mark.parametrize('kind', ['checkbox', 'radio'])
def test_fill_on_a_checkbox_or_radio_says_click_not_navigate(page, tmp_path, kind):
    root = _app(tmp_path, 'Urgent')
    page.set_content(f'<label for=c>Urgent</label><input type={kind} id=c>')
    r = wg.do_step(page, {'fill': 'Urgent', 'text': 'x'}, {**CFG, '_root': str(root)}, wait_ms=300)
    assert not r['ok'] and 'click it instead' in r['error'] and 'drawn by' not in r['error'], r['error']


def test_glyph_hint_is_the_only_diagnosis(page, tmp_path):
    root = _app(tmp_path, 'Open record')
    page.set_content('<a href="#x"><span>→</span> Open record</a>')
    r = wg.do_step(page, {'click': 'Open record'}, {**CFG, '_root': str(root)}, wait_ms=300)
    assert not r['ok'] and 'leading or trailing symbol' in r['error'], r['error']
    assert 'drawn by' not in r['error'] and 'earlier step must open' not in r['error'], r['error']


def test_names_lists_an_aria_label_override_as_not_usable_with_both_names(page):
    import names
    page.set_content('<button aria-label="Submit request">Submit</button>')
    rows = names.list_names(page)
    over = [r for r in rows if r['name'] == 'Submit request']
    assert over and over[0]['visible'] == 'Submit' and not over[0]['usable'], rows
    assert 'remove the aria-label' in over[0]['walker'] and not any(r['usable'] for r in rows), rows


def test_names_keeps_an_icon_font_button_the_walker_resolves(page):
    import names
    page.set_content('<style>.ic::before{content:"+ "}</style><button class=ic id=b>Add</button>'
                     '<script>document.getElementById("b").addEventListener("click", () => {})</script>')
    rows = [r for r in names.list_names(page) if r['name'] == 'Add' and r['step'] == 'click']
    assert rows and rows[0]['usable'], names.list_names(page)


def test_names_lists_range_fill_and_long_names(page):
    import names
    long = 'Open the full referral document for this record ' * 2
    page.set_content(f'<label for=v>Volume</label><input id=v type=range><a href="#d">{long.strip()}</a>')
    rows = {(r['step'], r['name']) for r in names.list_names(page) if r['usable']}
    assert ('fill', 'Volume') in rows and ('click', long.strip()) in rows, rows


def test_counterexamples_hint_reads_the_project_root(tmp_path, monkeypatch):
    (tmp_path / "clone").mkdir()
    (tmp_path / "clone" / "config.json").write_text(json.dumps({"base_url": "http://127.0.0.1:9"}))
    seen = {}

    class Stop(Exception):
        pass

    def spy(root, cfg):
        seen.update(cfg)
        raise Stop
    monkeypatch.setattr(wg, "_stale_base", spy)
    with pytest.raises(Stop):
        wg.check_counterexamples(tmp_path, [], lambda *a, **k: None)
    assert seen.get('_root') == str(tmp_path)


def _packets(root, screens: dict, tasks: list):
    for sid, rows in screens.items():
        (root / "clone" / "private" / "packets" / sid).mkdir(parents=True)
        (root / "clone" / "private" / "packets" / sid / "checklist.txt").write_text(
            "".join(f"[10,{10 * i}] {r}\n" for i, r in enumerate(rows)))
    (root / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    for t in tasks:
        (root / "clone" / "tasks" / f"{t['id']}.json").write_text(json.dumps(t))
    return {f"T{i}": {"workflow": True, "screens": [sid]} for i, sid in enumerate(screens)}


def _section(text: str) -> str:
    return text.split("## Golden steps that act on or leave your screens", 1)[1].split("\n## ")[0]


def test_brief_keeps_a_seam_whose_label_the_next_screen_repeats(tmp_path):
    import fanout
    types = _packets(tmp_path, {"s001": ["Worklist", "Prior auth request", "Patient list"],
                                "s002": ["Worklist", "Prior auth request", "Decision", "Submit"]},
                     [{"id": "t1", "start": "/", "golden": [{"click": "Prior auth request"},
                                                            {"select": "Decision", "option": "Deny"},
                                                            {"fill": "Note:", "text": "x"}, {"click": "Submit"}]}])
    routes = {"s001": "/", "s002": "/pa"}
    body = _section(fanout.brief(tmp_path, "u-list", ["T0"], types, {}, routes, 9100, False))
    assert '- click "Prior auth request" (t1 step 1); the step after it acts on another screen or state' in body
    assert "Submit" not in body and "Deny" not in body
    other = _section(fanout.brief(tmp_path, "u-pa", ["T1"], types, {}, routes, 9101, False))
    assert '- click "Submit" (t1 step 4)' in other and "Prior auth request" not in other
    assert '- select "Decision" (t1 step 2)\n' in other + "\n"   # a select never "leads to another screen"


def test_brief_dedupes_steps_and_puts_seams_before_the_cap(tmp_path):
    import fanout
    rows = [f"Item {k}" for k in range(50)] + ["Go on"]
    golden = [{"click": r} for r in rows[:50]] + [{"click": "Go on"}, {"click": "Elsewhere"}]
    types = _packets(tmp_path, {"s001": rows, "s002": ["Elsewhere"]},
                     [{"id": "t1", "golden": golden}, {"id": "t2", "golden": golden}])
    body = _section(fanout.brief(tmp_path, "u-list", ["T0"], types, {}, {"s001": "/", "s002": "/e"}, 9100, False))
    lines = [ln for ln in body.splitlines() if ln.startswith("- ")]
    assert lines[0].startswith('- click "Go on" (t1 step 51, t2 step 51); the step after it acts on another'), lines[:2]
    assert sum('"Item 0"' in ln for ln in lines) == 1 and "and 11 more" in lines[-1], lines[-2:]


def test_names_skips_text_inside_a_negative_tabindex_container(page):
    import names
    page.set_content('<div role=dialog tabindex=-1><p>Summary text</p><button>Close panel</button></div>')
    rows = {(r['step'], r['name']) for r in names.list_names(page)}
    assert ('click', 'Summary text') not in rows and ('click', 'Close panel') in rows, rows


def test_tasks_md_limits_the_aria_label_rule_to_what_the_replay_rejects():
    text = (PLUGIN / "skills" / "build-environment" / "references" / "tasks.md").read_text()
    assert "so that the replay does not find it by either" in text


def test_brief_save_stays_on_the_screen_a_leading_click_opens(tmp_path):
    import fanout
    types = _packets(tmp_path, {"s001": ["Worklist", "Open request", "Save"], "s002": ["Worklist", "Decision", "Save"]},
                     [{"id": "t1", "start": "/", "golden": [{"click": "Open request"}, {"fill": "Note:", "text": "x"},
                                                            {"click": "Save"}]}])
    routes = {"s001": "/", "s002": "/r"}
    first = _section(fanout.brief(tmp_path, "u-list", ["T0"], types, {}, routes, 9100, False))
    assert '"Open request"' in first, first   # an ambiguous Save may be told to both screens; the owner must be
    second = _section(fanout.brief(tmp_path, "u-req", ["T1"], types, {}, routes, 9101, False))
    assert '- click "Save" (t1 step 3)' in second, second


@pytest.mark.parametrize("ev", [{"type": "jmespath", "query": "requests[0].decision == 'Deny'", "expected_value": True},
                                {"type": "jmespath", "query": "requests[0].decision", "expected_value": "Deny"}])
def test_brief_never_carries_the_option_a_task_picks(tmp_path, ev):
    import fanout
    types = _packets(tmp_path, {"s001": ["Open"], "s002": ["Decision", "Approve", "Deny", "Submit"]},
                     [{"id": "t1", "start": "/", "evals": [ev], "golden": [
                         {"click": "Open"}, {"click": "Decision"}, {"click": "Deny"}, {"click": "Submit"}]}])
    body = _section(fanout.brief(tmp_path, "u-pa", ["T1"], types, {}, {"s001": "/", "s002": "/pa"}, 9101, False))
    assert "Deny" not in body and '- click "Submit" (t1 step 4)' in body, body


def test_tasks_md_says_briefs_quote_goldens_drafted_at_intake():
    text = (PLUGIN / "skills" / "build-environment" / "references" / "tasks.md").read_text()
    assert "the screen briefs quote them" in text


def test_shell_stop_seed_files_skip_the_leads_notes(tmp_path):
    sys.path.insert(0, str(PLUGIN / "hooks"))
    import subagent_stop
    (tmp_path / "seed_notes.md").write_text("notes\n")
    (tmp_path / "make_seed.py").write_text("x = 1\n")
    (tmp_path / "server.py").write_text("")
    got = {f.name for f in subagent_stop.seed_files(tmp_path)}
    assert "make_seed.py" in got and "seed_notes.md" not in got, got


@pytest.mark.parametrize("body,want", [("{not json", "data/seed.json is not valid JSON"),
                                       ('{"items": [], "today": {"x": 1}}', "which the server sets itself")])
def test_template_seed_errors_name_the_file_and_refuse_reserved_keys(tmp_path, body, want):
    import importlib.util
    import shutil
    shutil.copy(PLUGIN / "skills" / "build-environment" / "assets" / "app-template" / "server.py", tmp_path / "server.py")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "seed.json").write_text(body)
    spec = importlib.util.spec_from_file_location("tmpl_server_r4", tmp_path / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with pytest.raises(ValueError, match=want):
        mod.seeded_state(0, "2026-01-01")


def test_brief_tells_the_owner_when_a_tab_click_is_followed_by_an_unrecorded_field(tmp_path):
    import fanout
    types = _packets(tmp_path, {"s001": ["Worklist", "Notes tab", "Save"], "s002": ["Worklist", "Other", "Save"]},
                     [{"id": "t1", "start": "/", "golden": [{"click": "Notes tab"}, {"fill": "Note:", "text": "x"},
                                                            {"click": "Save"}]}])
    first = _section(fanout.brief(tmp_path, "u-list", ["T0"], types, {}, {"s001": "/", "s002": "/o"}, 9100, False))
    assert '- click "Save" (t1 step 3)' in first, first


@pytest.mark.parametrize("ev,option", [
    ({"type": "jmespath", "query": "requests[0].units", "expected_value": 2}, "2"),
    ({"type": "jmespath", "query": "requests[0].reason", "contains_value": "Deny"}, "Deny - not necessary"),
])
def test_brief_keeps_out_numeric_and_contained_answers(tmp_path, ev, option):
    import fanout
    types = _packets(tmp_path, {"s001": ["Open"], "s002": ["Units", option, "Submit"]},
                     [{"id": "t1", "start": "/", "evals": [ev], "golden": [
                         {"click": "Open"}, {"click": "Units"}, {"click": option}, {"click": "Submit"}]}])
    body = _section(fanout.brief(tmp_path, "u-pa", ["T1"], types, {}, {"s001": "/", "s002": "/pa"}, 9101, False))
    assert json.dumps(option) not in body and '- click "Submit" (t1 step 4)' in body, body


def test_template_overwrites_a_scalar_reserved_key(tmp_path):
    import importlib.util
    import shutil
    shutil.copy(PLUGIN / "skills" / "build-environment" / "assets" / "app-template" / "server.py", tmp_path / "server.py")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "seed.json").write_text('{"items": [], "today": "x", "seed": 9}')
    spec = importlib.util.spec_from_file_location("tmpl_server_r5", tmp_path / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    st = mod.seeded_state(0, "2026-01-01")
    assert st["today"] == "2026-01-01" and st["seed"] == 0


@pytest.mark.parametrize("fname", ["seed.tsv", "seed.sql", "seed_rows.txt", "Seed.JSON"])
def test_shell_stop_seed_files_cover_more_suffixes_in_any_case(tmp_path, fname):
    sys.path.insert(0, str(PLUGIN / "hooks"))
    import subagent_stop
    (tmp_path / fname).write_text("x\n")
    (tmp_path / "server.py").write_text("")
    assert fname in {f.name for f in subagent_stop.seed_files(tmp_path)}


def test_first_fanout_brief_quotes_the_golden_drafts_without_values_or_personal_terms(tmp_path):
    import fanout
    types = _packets(tmp_path, {"s001": ["Worklist", "Open request", "Roe, Jan"], "s002": ["Decision", "Note", "Submit"]},
                     [])
    (tmp_path / "clone" / "config.json").write_text(json.dumps({"base_url": "http://127.0.0.1:1",
                                                                "personal_data_file": "terms.txt"}))
    (tmp_path / "terms.txt").write_text("Roe\n")
    drafts = tmp_path / "clone" / "private" / "drafts"
    drafts.mkdir(parents=True)
    (drafts / "wf-roe-visit.json").write_text(json.dumps({
        "id": "wf-roe-visit", "draft": True, "start": "TODO: the route of s001", "evals": [], "golden": [
            {"click": "Roe, Jan"}, {"todo": "the control on s001 that opens s002", "hint": "click", "trace_step": 2},
            {"todo": "enter free text in Note", "hint": "fill", "field": "Note", "trace_step": 3},
            {"todo": "choose 'Deny' in Decision", "hint": "select only for a native <select>", "field": "Decision",
             "option": "Deny", "trace_step": 4},
            {"click": "Submit"}]}))
    routes = {"s001": "/", "s002": "/pa"}
    body = _section(fanout.brief(tmp_path, "u-pa", ["T1"], types, {}, routes, 9101, False))
    for line in ('- fill "Note" (draft wf-***-visit step 3)', '- choose in "Decision" (draft wf-***-visit step 4)',
                 '- click "Submit" (draft wf-***-visit step 5)'):
        assert line in body, body
    assert "Deny" not in body and "roe" not in body.lower(), body
    first = fanout.brief(tmp_path, "u-list", ["T0"], types, {}, routes, 9100, False)
    assert "## Golden steps" not in first or "Roe" not in _section(first), _section(first)   # a personal term: dropped


def test_brief_never_tells_save_to_the_other_screen_when_the_walk_position_is_known(tmp_path):
    import fanout
    types = _packets(tmp_path, {"s001": ["Worklist", "Open request", "Save"], "s002": ["Worklist", "Decision", "Save"]},
                     [{"id": "t1", "start": "/r", "golden": [{"click": "Decision"}, {"click": "Save"}]}])
    routes = {"s001": "/", "s002": "/r"}
    first = fanout.brief(tmp_path, "u-list", ["T0"], types, {}, routes, 9100, False)
    assert "## Golden steps" not in first, _section(first)
    second = _section(fanout.brief(tmp_path, "u-req", ["T1"], types, {}, routes, 9101, False))
    assert '- click "Save" (t1 step 2)' in second, second


PANEL = ('<div style="position:fixed;left:0;top:0;width:900px;height:690px">'
         '<div style="overflow:auto;height:500px;border:1px solid"><div style="height:800px">Top</div>'
         '<button>Far button</button></div></div>')


def test_miss_on_a_control_scrolled_out_of_its_panel_names_the_scroll_step(page, tmp_path):
    import re
    page.set_content(PANEL)
    r = wg.do_step(page, {'click': 'Far button'}, {**CFG, '_root': str(_app(tmp_path, 'Far button'))}, wait_ms=300)
    assert not r['ok'] and r['error'].startswith('no visible control showing'), r['error']
    assert 'inside a scrolling panel' in r['error'] and 'The page is at' not in r['error'], r['error']
    m = re.search(r'\{"scroll": (\d+), "x": (\d+), "y": (\d+)\}', r['error'])
    assert m, r['error']
    page.set_content(PANEL)
    s = wg.do_step(page, {'scroll': int(m[1]), 'x': int(m[2]), 'y': int(m[3])}, CFG, wait_ms=300)
    assert s['ok'], s
    assert wg.do_step(page, {'click': 'Far button'}, CFG, wait_ms=300)['ok']


def test_docs_draft_goldens_before_the_fanout_and_name_the_seed_file():
    sk = PLUGIN / "skills"
    cfv = (sk / "clone-from-videos" / "SKILL.md").read_text()
    step3 = cfv[cfv.index("3. **First pass"):cfv.index("\n4. ")]
    assert step3.index("draft_tasks.py <project>") < step3.index("fanout.py <project>"), step3[:400]
    # 0.52: a draft feeds the task plan's work table and is never moved to clone/tasks/ (task-builders write tasks)
    assert "wait for the built screens" not in cfv and "inputs to the task plan" in step3
    for doc in (sk / "clone-from-videos" / "SKILL.md", sk / "build-environment" / "SKILL.md"):
        assert "`data/seed.json`, which `seeded_state()`" in doc.read_text(), doc
    # stage.py points the lead at stage-1.md, so its step 3 gives the same order
    st1 = (sk / "clone-from-videos" / "references" / "stage-1.md").read_text()
    step3 = st1[st1.index("3. First pass"):st1.index("\n4. ")]
    assert step3.index("draft_tasks.py <project>") < step3.index("fanout.py <project>"), step3[:400]
    assert "clone/private/drafts/" in step3 and "golden paths and tasks" not in step3, step3



def _draft(root, name: str, d: dict):
    drafts = root / "clone" / "private" / "drafts"
    drafts.mkdir(parents=True, exist_ok=True)
    (drafts / name).write_text(json.dumps(d))


def _stub(field, option):   # draft_tasks.py's eval stub for a recorded choice: evals still TODO
    return {"type": "jmespath", "query": f"TODO: the state path {field} is saved to",
            "expected_value": "TODO: from the golden end state",
            "why": f"the recording sets {field} (the option or text '{option}')", "trace_step": 3}


@pytest.mark.parametrize("live,field_click", [
    ("Deny", True),      # click the field, then the recorded option
    ("Denied", True),    # the live option reads otherwise than the recording: the click after the field click
    ("Deny", False),     # a choice whose options show without opening (radios): the quoted option
])
def test_first_fanout_brief_leaves_out_the_option_of_a_rewritten_draft_choice(tmp_path, live, field_click):
    import fanout
    types = _packets(tmp_path, {"s001": ["Worklist", "Open request"], "s002": ["Decision", live, "Approve", "Submit"]},
                     [])
    golden = [{"click": "Open request"}] + [{"click": "Decision"}] * field_click + [{"click": live}, {"click": "Submit"}]
    _draft(tmp_path, "wf-visit.json", {
        "id": "wf-visit", "workflow": "wf-visit", "draft": True, "start": "TODO: the route of s001",
        "evals": [_stub("Decision", "Deny")], "golden": golden,
        "step_by_step": ["On s001: open s002.", "On s002: choose 'Deny' in Decision.", "On s002: submit."]})
    body = _section(fanout.brief(tmp_path, "u-pa", ["T1"], types, {}, {"s001": "/", "s002": "/pa"}, 9101, False))
    assert f'- click "Submit" (draft wf-visit step {len(golden)})' in body, body
    assert ('- click "Decision" (draft wf-visit step 2)' in body) == field_click and "Den" not in body, body


@pytest.mark.parametrize("parked", ["t9.red.json", "wf-visit.red2.json"])
def test_brief_never_quotes_a_task_parked_red_in_the_drafts(tmp_path, parked):
    import fanout
    types = _packets(tmp_path, {"s001": ["Worklist"], "s002": ["Decision", "Submit"]}, [])
    _draft(tmp_path, parked, {"id": parked.split(".")[0], "workflow": "wf-visit", "start": "/pa",
                              "golden": [{"click": "Decision"}, {"click": "Submit"}]})
    out = fanout.brief(tmp_path, "u-pa", ["T1"], types, {}, {"s001": "/", "s002": "/pa"}, 9101, False)
    assert "## Golden steps" not in out, _section(out)


@pytest.mark.parametrize("task", [
    {"id": "visit-1", "workflow": "wf-visit"},   # a task unit's <key>-1.json naming the draft's workflow
    {"id": "wf-visit", "workflow": "visit"},
])
def test_a_written_task_of_the_drafts_workflow_replaces_the_draft_in_the_brief(tmp_path, task):
    import fanout
    types = _packets(tmp_path, {"s001": ["Worklist"], "s002": ["Decision", "Submit"]},
                     [dict(task, start="/pa", golden=[{"click": "Decision"}, {"click": "Submit"}])])
    _draft(tmp_path, "wf-visit.json", {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO: the route of s002",
                                       "golden": [{"click": "Decision"}, {"click": "Submit"}]})
    body = _section(fanout.brief(tmp_path, "u-pa", ["T1"], types, {}, {"s001": "/", "s002": "/pa"}, 9101, False))
    assert f'- click "Submit" ({task["id"]} step 2)' in body and "draft" not in body, body


def test_a_draft_with_a_todo_start_places_its_first_shared_label_on_the_screen_that_records_it(tmp_path):
    import fanout
    types = _packets(tmp_path, {"s001": ["Worklist", "Save"], "s002": ["Decision", "Save"]}, [])
    _draft(tmp_path, "wf-visit.json", {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO: the route of s002",
                                       "golden": [{"click": "Save"}]})
    routes = {"s001": "/", "s002": "/req/r1"}   # a TODO start read as a path matches no two-segment route
    body = _section(fanout.brief(tmp_path, "u-pa", ["T1"], types, {}, routes, 9101, False))
    assert '- click "Save" (draft wf-visit step 1)' in body, body


_PANEL_BOX = '<div style="position:fixed;left:0;top:0;width:900px;height:690px"><div id=pn style="overflow:auto;{box}">'
PANELS = {
    # the control above a panel that opens scrolled to its end (a log or chat panel)
    "up": (_PANEL_BOX.format(box="height:500px") + '<button>Far button</button><div style="height:800px">x</div>'
           '</div></div>', 100000, "above its top edge"),
    # the control further below than one step wheels
    "far": (_PANEL_BOX.format(box="height:300px") + '<div style="height:1600px">x</div><button>Far button</button>'
            '</div></div>', 0, "below its bottom edge"),
}


@pytest.mark.parametrize("case", sorted(PANELS))
def test_scroll_remedy_is_signed_and_sized_to_the_distance(page, tmp_path, case):
    import re
    html, top, side = PANELS[case]

    def load():
        page.set_content(html)
        page.evaluate(f"document.getElementById('pn').scrollTop = {top}")
    load()
    r = wg.do_step(page, {'click': 'Far button'}, {**CFG, '_root': str(_app(tmp_path, 'Far button'))}, wait_ms=300)
    assert not r['ok'] and side in r['error'], r['error']
    m = re.search(r'(?:, (\d+) times in a row)?, \{"scroll": (-?\d+), "x": (\d+), "y": (\d+)\}', r['error'])
    assert m, r['error']
    times, amount = int(m[1] or 1), int(m[2])
    assert (amount < 0) == (case == "up") and abs(amount) <= wg.SCROLL_STEP_MAX and (times > 1) == (case == "far")
    load()
    for _ in range(times):
        assert wg.do_step(page, {'scroll': amount, 'x': int(m[3]), 'y': int(m[4])}, CFG, wait_ms=300)['ok']
    assert wg.do_step(page, {'click': 'Far button'}, CFG, wait_ms=300)['ok']


def test_scroll_remedy_for_a_control_clipped_sideways_is_the_layout_fix(page, tmp_path):
    page.set_content(_PANEL_BOX.format(box="width:300px;height:200px;white-space:nowrap")
                     + '<span style="display:inline-block;width:1200px">x</span><button>Far button</button></div></div>')
    r = wg.do_step(page, {'click': 'Far button'}, {**CFG, '_root': str(_app(tmp_path, 'Far button'))}, wait_ms=300)
    assert 'right edge), and no step scrolls a panel sideways' in r['error'] and '"scroll"' not in r['error'], r['error']


def test_docs_give_one_flow_for_when_goldens_are_written():
    sk = PLUGIN / "skills"
    assert "Write a workflow's tasks once the units" not in (sk / "build-environment" / "references" / "tasks.md").read_text()
    be = (sk / "build-environment" / "SKILL.md").read_text()
    assert "(one builder per recorded flow)" not in be and "drafted before the screens" in be
    assert "draft the tasks (draft_tasks.py)" not in (sk / "clone-from-videos" / "scripts" / "fanout.py").read_text()
