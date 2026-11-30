"""quick_check: a dirty tree is checked with a WARN rather than refused, --fast runs
goldens and evals only, a stub screen goes RED, and `look` is RED when a recorded screen type has no compare sheet or
the build's mean score is a blank app's (per screen the score ranks the screens to open, never gates)."""
import pytest
import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw

SCRIPTS = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import compare_sheet  # noqa: E402
import quick_check  # noqa: E402

UI = ["Prior Authorization Worklist", "Patient Workboard", "Coverage and Authorization", "Submit to Payer",
      "Referral Details", "Clinical Indication"]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def scaffolded(tmp_path, port):
    root = tmp_path / "p"
    (root / "clone").mkdir(parents=True)
    (root / "clone" / "config.json").write_text(json.dumps({"ports": {"range": [port, port]}}))
    subprocess.run([sys.executable, str(SCRIPTS / "scaffold.py"), str(root)], check=True, capture_output=True)
    return root


def dense_frame(path):
    """A recorded EHR-like frame: dark header, blue band, ruled table."""
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (1280, 720), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 1280, 40], fill=(33, 39, 38))
    d.rectangle([0, 40, 1280, 100], fill=(120, 170, 220))
    for y in range(120, 720, 24):
        d.line([0, y, 1280, y], fill=(150, 150, 150))
        for x in range(20, 1280, 160):
            d.text((x, y + 6), "Row text", fill="black")
    im.save(path)


def test_similarity_scores_a_matching_render_high_and_a_bare_page_low(tmp_path):
    dense_frame(tmp_path / "rec.png")
    Image.new("RGB", (1280, 720), "white").save(tmp_path / "bare.png")
    same = compare_sheet.similarity(tmp_path / "rec.png", tmp_path / "rec.png", 1.0)
    bare = compare_sheet.similarity(tmp_path / "rec.png", tmp_path / "bare.png", 0.0)
    assert same["look"] > 0.95 and bare["look"] < compare_sheet.LOOK_BELOW, (same, bare)


def test_score_screens_marks_stubs_from_the_rendered_text_and_elements(tmp_path):
    for sid in ("s002", "s003", "s004", "s005"):
        (tmp_path / "clone" / "private" / "packets" / sid).mkdir(parents=True)
        texts = UI if sid != "s005" else ["Loading"]
        (tmp_path / "clone" / "private" / "packets" / sid / "packet.json").write_text(
            json.dumps({"checklist": [{"kind": "ui", "text": t} for t in texts]}))
    items = [("s002", "/a"), ("s003", "/b"), ("s004", "/c"), ("s005", "/d")]
    shots = {"s002": {"png": tmp_path / "x.png", "text": " | ".join(UI), "elements": 80},  # a built screen
             "s003": {"png": tmp_path / "x.png", "text": "Items Name Status", "elements": 24},  # the template
             "s004": {"png": tmp_path / "x.png", "text": " | ".join(UI), "elements": 3},  # one text blob
             "s005": {"png": tmp_path / "x.png", "text": "", "elements": 2}}  # a loading frame lists 1 string
    got = compare_sheet.score_screens(tmp_path, items, shots)
    assert [sid for sid, r in got.items() if r["stub"]] == ["s003", "s004"], got
    assert "0/6" in got["s003"]["stub"]


def test_dirty_tree_is_checked_with_a_warn_and_fast_runs_changed_goldens_only(tmp_path):
    port = free_port()
    root = scaffolded(tmp_path, port)
    git = lambda *a: subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True)  # noqa: E731
    git("init", "-q")
    git("add", "server.py", "app", "actions", "tools", "CONTRACT.json", "clone/config.json")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "scaffold")
    (root / "app" / "app.css").write_text("body { color: #111; }\n")  # tracked, not committed
    r = subprocess.run([sys.executable, str(SCRIPTS / "quick_check.py"), str(root), "--fast", "--port", str(port)],
                       capture_output=True, text=True, timeout=300)
    out = r.stdout + r.stderr
    assert r.returncode != 2 and "WARN dirty:" in out and "file(s) not committed" in out, out
    assert "walk_golden:" in out and "contract:" not in out and "check_env:" not in out and "ship:" not in out, out
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "--short=7", "HEAD"], capture_output=True,
                          text=True).stdout.strip()
    ev = root / "clone" / "evidence"
    # not HEAD's check: next.py reads only quick-<HEAD>.txt
    assert (ev / f"quick-{head}-fast-dirty.txt").is_file() and not (ev / f"quick-{head}.txt").exists()


def test_screens_step_reds_a_type_never_compared_and_a_blank_build_and_names_the_worst_sheets(tmp_path, monkeypatch):
    """look is RED when a recorded screen type has no compare sheet, or when the build's mean is a blank app's
    (<= 0.12). Sheets older than the last app change only WARN, so a stale sheet does not re-fire RED after every late
    fix. Per screen the score only ranks, naming every screen under LOOK_BELOW with the sheet to open. Under
    VISUAL_TARGET (the recorded screens' mean layout+colour) look is RED and names every screen under it, furthest
    first, with frame_spec's measured differences."""
    import os
    monkeypatch.setattr(quick_check, "VISUAL_TARGET", 0.0)  # the LOOK_BELOW and stale-sheet rules first
    port = free_port()
    root = scaffolded(tmp_path, port)
    rows = "".join(f"<tr><td>{t}</td><td>value</td></tr>" for t in UI * 3)
    (root / "app" / "screens" / "built.js").write_text(
        "bench.screen({id: 'built', path: '/built', title: 'Built', render(root) { root.innerHTML ="
        f" '<header style=\"background:#212726;color:#fff;height:40px\">{UI[0]}</header>"
        f"<nav style=\"background:#78aadc;height:60px\">{UI[1]}</nav><table>{rows}</table>'; }}}});\n")
    (root / "clone" / "trace").mkdir(parents=True)
    (root / "clone" / "trace" / "screens.md").write_text("s001 | / | worklist\ns002 | /built | workboard\n")
    brief = ""
    for sid in ("s001", "s002"):
        (root / "clone" / "private" / "packets" / sid).mkdir(parents=True)
        (root / "clone" / "private" / "packets" / sid / "packet.json").write_text(
            json.dumps({"checklist": [{"kind": "ui", "text": t} for t in UI]}))
        dense_frame(root / "clone" / "frames" / "v1" / f"{sid}.jpg")
        brief += f"### {sid} · workflow · key frames v1/{sid}\n"
    (root / "clone" / "private" / "brief.md").write_text(brief)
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
        first = quick_check.screens_step(root, base)  # no compare yet
        second = quick_check.screens_step(root, base)  # the app unchanged since the first run's sheets
        later = time.time() + 5
        os.utime(root / "app" / "screens" / "built.js", (later, later))  # an edit after the last compare
        third = quick_check.screens_step(root, base)
        (root / "clone" / "private" / "brief.md").write_text(brief + "### s003 · secondary · key frames v1/s001\n")
        fourth = quick_check.screens_step(root, base)  # compared, but a recorded screen has no screens.md line
        scores = json.loads((root / "clone" / "private" / "compare" / "scores.json").read_text())
        (root / "clone" / "private" / "brief.md").write_text("### s001 · workflow · key frames v1/s001\n")
        blank = quick_check.screens_step(root, base)  # the only recorded screen is the template's stub
        (root / "clone" / "private" / "brief.md").write_text(brief)
        monkeypatch.setattr(quick_check, "VISUAL_TARGET", 0.99)
        far = quick_check.screens_step(root, base)  # both screens under the target
    finally:
        srv.terminate()
        srv.wait(5)
    stub_v, stub_lines = first["stub"]
    assert stub_v == "RED" and any("s001 /:" in ln for ln in stub_lines), stub_lines
    assert not any("s002" in ln for ln in stub_lines), stub_lines
    look_v, look_lines = first["look"]
    assert look_v == "WARN" and "WARN the app changed after the last compare sheets" in look_lines[0], look_lines
    worst = [ln for ln in look_lines if ln.startswith("look:   ")]
    assert worst[0].startswith("look:   s001 /") and len(worst) == 1, look_lines  # under LOOK_BELOW only
    sheet = root / "clone" / "private" / "compare" / "sheet_01.jpg"
    assert sheet.is_file() and all(ln.endswith(f"in {sheet}") for ln in worst), worst
    assert any("open those sheets" in ln for ln in look_lines)
    assert second["look"][0] == "WARN", second["look"]  # a low score alone only warns
    assert third["look"][0] == "WARN" and "changed after" in third["look"][1][0], third["look"]
    assert fourth["look"][0] == "RED" and "no compare sheet" in fourth["look"][1][0], fourth["look"]
    assert "s003" in fourth["look"][1][0]
    assert blank["look"][0] == "RED" and "mean look score" in blank["look"][1][0], blank["look"]
    assert scores["s001"]["look"] < compare_sheet.LOOK_BELOW <= scores["s002"]["look"], scores
    far_v, far_lines = far["look"]
    assert far_v == "RED" and "mean layout+colour score" in far_lines[0], far_lines
    red_block = far_lines[:next(i for i, ln in enumerate(far_lines) if "a ranking, not a gate" in ln)]
    named = [ln for ln in red_block if ln.startswith("look:   s")]
    assert [ln.split()[1] for ln in named] == ["s001", "s002"], red_block  # furthest first
    assert any(ln.startswith("look:     band y") for ln in far_lines), far_lines  # measured px/hex differences


def test_duplicate_tasks_keys_on_every_check_field(tmp_path):
    """Two tasks reading the same query but expecting different contained values are different tasks."""
    import quick_check
    d = tmp_path / "clone" / "tasks"
    d.mkdir(parents=True)
    ev = {"type": "jmespath", "query": "orders[0].status", "points": 1, "description": "status"}
    for tid, val in (("a", "approved"), ("b", "denied")):
        (d / f"{tid}.json").write_text(json.dumps({"id": tid, "evals": [{**ev, "contains_value": val}]}))
    assert quick_check.duplicate_tasks(tmp_path) == []
    (d / "c.json").write_text(json.dumps({"id": "c", "evals": [{**ev, "contains_value": "denied", "points": 3,
                                                                  "description": "other words"}]}))
    assert len(quick_check.duplicate_tasks(tmp_path)) == 1


def test_review_open_items_are_red_until_marked(tmp_path):
    import quick_check
    d = tmp_path / "clone" / "private" / "review"
    d.mkdir(parents=True)
    assert quick_check.review_open(tmp_path) == []
    (d / "diffs_A.md").write_text("## T01 s001 /\n- tab row A, B | A | app/x.js\n- no visible difference\n"
                                  "- [x] header 40px | 32px | app.css\n- [-] badge colour | x | - already right\n")
    red = quick_check.review_open(tmp_path)
    assert len(red) == 1 and red[0].startswith("review: 1 of 3")
    (d / "diffs_A.md").write_text("- [x] tab row A, B | A | app/x.js\n")
    assert quick_check.review_open(tmp_path) == []
    assert quick_check.review_open(tmp_path, full=True) == []


@pytest.mark.parametrize("line,is_open", [
    ("- [x] header 40px | 32px | app.css", False),
    ("- [-] patient name | other name | - a data value", True),   # c22: a recorded value shown differently is a fidelity item
    ("- [-] Pending orders column | none | x - already right", False),   # a label word is not a deferral
    ("- [-] status Unverified badge | none | x - not in the recording", False),
    ("- [-] deferred, not in this pass, UNVERIFIED", True),
    ("- [-] status badge Deferred | none | app/x.js - already right", False),  # a recorded label, not the reason
    ("- [-] no timestamp column | none | app/x.js - not in the recording", False),               # a recorded absence is an allowed reason
    ("- [-]", True),
    ("- [-] row height 26px | 17px | app.css (for now)", True),
    ("- [-] not built (open question). recording: order list panel", True),   # an open question is not an allowed reason
    ("- [-] referral data is not in the seed; not built", True),
    ("- [-] partly applied: sidebar on chart pages", True),
    ("- [-] frame pairing defect: the frame shows another record", False),
    # synonyms of a waiver stay open; an allowed reason that quotes a banned phrase closes
    ("- [-] not implemented: needs a new data model | Claims panel missing", True),
    ("- [-] skipped: deferred to a follow-up | Tab row missing", True),
    ("- [-] seed lacks these rows, so left unbuilt | Payments table missing", True),
    ("- [-] TODO later | Toolbar icons missing", True),
    ("- [-] already applied on the shared header | Header band colour", False),
    ("- [-] data value: the recording's open question count differs | Badge shows 3", True),
    ("- [-] not in the recording: the frame shows another record, out of scope | Status chip colour", False),
    ("- tab row A, B | A | app/x.js", True),
    ("- no visible difference", False),
    ("T01: 6 items", False),
])
def test_a_deferred_or_reasonless_skip_leaves_a_critic_item_open(line, is_open):
    import next as nx
    assert nx.item_open(line) is is_open


def test_only_the_capped_critic_items_hold_the_review_open(tmp_path):
    """A critic may write more than the guide's 6 items per type; the gate owes only the capped items, so a long list
    cannot run a build into its cost cap."""
    import next as nx
    text = "## shared\n" + "- s | c | f\n" * 10 + "## T01 s001 /\n" + "- a | b | c\n" * 9 + "T01: 9 items\n"
    assert len(nx.capped_items(text)) == 8 + 6


def test_review_open_names_the_deferred_items(tmp_path):
    import next as nx
    import quick_check
    d = tmp_path / "clone" / "private" / "review"
    d.mkdir(parents=True)
    (d / "index.md").write_text("x")
    (d / "diffs_A.md").write_text("- [x] a | b | c\n- [-] deferred, not in this pass, UNVERIFIED\n")
    red = quick_check.review_open(tmp_path, full=True)
    assert red[0].startswith("review: 1 of 2") and "with no allowed reason" in red[0]
    assert not nx.review_done(tmp_path)


def test_review_not_run_is_red_on_a_full_check_only(tmp_path):
    import quick_check
    assert quick_check.review_open(tmp_path) == []  # --fast: goldens and evals only
    red = quick_check.review_open(tmp_path, full=True)
    assert len(red) == 1 and "has not run" in red[0] and red[0].count("fidelity_review.md") == 1
    assert Path(red[0].split("follow ")[1].split(" now")[0]).is_file()


def test_a_full_check_with_the_same_reds_as_the_last_names_it(tmp_path):
    """A full check whose REDs match the last full check's names that check (a --fast run and the head's own file do
    not count), so the same REDs are not re-run for nothing."""
    import quick_check
    ev = tmp_path / "evidence"
    ev.mkdir()
    reds = ["reach: RED type T02 (s002) has no listed screen", "walk_golden: RED t1: not found"]
    (ev / "quick-aaa1111.txt").write_text("\n".join(reds + ["RESULT: RED head aaa1111"]) + "\n")
    (ev / "quick-aaa1111-fast.txt").write_text("walk_golden: RED other\n")
    (ev / "quick-aaa1111-fast-dirty.txt").write_text("walk_golden: RED other\n")  # a --fast run on a dirty tree
    assert quick_check.same_reds(ev, "bbb2222", reds + ["RESULT: RED head bbb2222"]) == "aaa1111"
    assert quick_check.same_reds(ev, "bbb2222", reds[:1]) == ""
    assert quick_check.same_reds(ev, "aaa1111", reds) == ""  # its own file is not "the last full check"


@pytest.mark.parametrize("fast,review,same,want", [
    (False, "not run", "", ["UNVERIFIED in STATUS.md with the attempts.", "the fidelity review (stage 4)"]),
    (False, "open", "", ["with the attempts.", "apply the open critic items"]),
    (False, "not run", "aaa1111", ["changes method (references/screen-loop.md).", "with the attempts.",
                                   "the fidelity review"]),
    (False, "", "", ["UNVERIFIED in STATUS.md with the attempts."]),
    (True, "not run", "", []),
])
def test_the_review_gets_its_own_advisory_next_line(fast, review, same, want):
    """The review keeps its own next: line, and an open-items review must not invite a second critic pass (it would
    rewrite the marked diffs files). It is advisory, so no line calls it a RED that cannot be listed."""
    import quick_check
    out = quick_check.next_lines("RED", fast, review, same)
    assert len(out) == len(want) and all(w in o for w, o in zip(want, out))
    assert all("critics again" in o for o in out if "open critic items" in o)
    assert not any("cannot go under UNVERIFIED" in o for o in out)       # a deferred item is listed
    # the full check is re-run only after a commit that changed what its REDs measure, never "stop", and it runs in
    # the background while the build keeps going
    assert all("run_in_background" in o and "keep building" in o for o in out if o.startswith("next: fix the REDs"))
    assert all("only after a commit that changed what" in o for o in out if "same REDs" in o or "fix the REDs" in o)
    assert not any("stop re-running" in o for o in out)
    assert quick_check.next_lines("GREEN", False, "", "") == []


@pytest.mark.parametrize("fast,want", [(False, 2), (True, 0)])
def test_a_dirty_full_check_ends_by_saying_commit_first(fast, want):
    """A build that pipes the full check through tail loses the mid-output gate line, so the commit instruction
    sits in the next: lines, above RESULT."""
    import quick_check
    out = quick_check.next_lines("RED", fast, "", "", dirty=True)
    assert len(out) == want and (fast or out[0].startswith("next: commit"))


def test_a_reach_red_must_be_tried_before_it_goes_under_unverified():
    """A reach RED gets a "try a fix" next: line, so an unreached type is not filed under UNVERIFIED untried."""
    import quick_check
    assert "try a fix" in quick_check.next_lines("RED", False, "", "", reach_red=True)[-1]
    assert "try a fix" not in " ".join(quick_check.next_lines("RED", False, "", ""))


def test_same_reds_ignores_the_run_time_on_a_status_line(tmp_path):
    import quick_check
    ev = tmp_path
    (ev / "quick-aaa1111.txt").write_text("reach: RED (120s)\nRESULT: RED head aaa1111\n")
    assert quick_check.same_reds(ev, "bbb2222", ["reach: RED (121s)", "RESULT: RED head bbb2222"]) == "aaa1111"


def test_stub_shortfall_needs_one_task_per_workflow_or_a_named_stub(tmp_path):
    (tmp_path / "clone" / "private").mkdir(parents=True)
    (tmp_path / "clone" / "private" / "goals.json").write_text(json.dumps({"wf-v1": "x", "wf-v2": "x"}))
    assert quick_check.stub_shortfall(tmp_path, 1)[0].startswith("tasks: RED 1 task(s) for 2 recorded workflows")
    assert quick_check.stub_shortfall(tmp_path, 2) == [], "one end-to-end task per workflow is enough (no segments)"
    (tmp_path / "STATUS.md").write_text("## Open questions\n- wf-v2: the recording ends before its last step\n")
    assert quick_check.stub_shortfall(tmp_path, 1) == []
    (tmp_path / "STATUS.md").write_text("## Open questions\n- wf-v20: another flow\n")
    assert quick_check.stub_shortfall(tmp_path, 1), "a longer id (wf-v20) does not name wf-v2"


def test_summary_shows_every_red_step_whole_verdict_first_scorability_order(tmp_path):
    """No line cap and no truncation: every RED step is shown whole, verdict first, in scorability order."""
    long = "walk_golden: RED t1 step 3 " + "x" * 400
    res = {f"s{k}": ("RED", [f"s{k}: RED thing {k}", "more"]) for k in range(12)}
    res["walk_golden"] = ("RED", [long])
    res["server"] = ("GREEN", [])
    res["style"] = ("WARN", ["style: WARN x"])
    lines = ["RESULT: RED head abc tasks 3 (quick_check: ...)"]
    out = quick_check.summary(res, "RED", lines, tmp_path / "clone" / "evidence" / "quick-abc.txt", tmp_path)
    assert out[0] == "RESULT: RED head abc tasks 3"
    assert out[1] == long  # scorability order: walk_golden before unknown steps, the line whole
    assert all(f"s{k}: RED thing {k} (+1 more" in "\n".join(out) for k in range(12)), out
    assert out[-1].startswith("details: clone/evidence/quick-abc.txt")
    assert not any(ln.startswith("... ") for ln in out)


@pytest.mark.parametrize("now,gate,first,later", [
    (1, True, "stage 1: fix ship first (hard gates", "later stages (not now): look"),
    (2, False, "stage 2: its hard gates are GREEN (other REDs are a to-do list)", "later stages (not now): look"),
    (4, False, "stage 4: its hard gates are GREEN", None),
])
def test_summary_names_the_hard_gates_and_lists_the_rest_as_to_dos(tmp_path, now, gate, first, later):
    """Only the server, reset and ship decide; walk_golden and
    reach REDs are listed, never "fix first"; a later stage's RED (look before stage 4) is not a to-do yet."""
    (tmp_path / "clone" / "private").mkdir(parents=True)
    res = {"walk_golden": ("RED", ["walk_golden: RED t1"]), "reach": ("RED", ["reach: RED s002"]),
           "look": ("RED", ["look: RED mean low"]), "server": ("GREEN", [])}
    if gate:
        res["ship"] = ("RED", ["ship: RED a name"])
    out = quick_check.summary(res, "RED", ["RESULT: RED head abc"], tmp_path / "q.txt", tmp_path, now=now)
    assert out[1].startswith(first), out
    assert (later in out) if later else not any(ln.startswith("later stages") for ln in out), out
    shown = [ln.split(":")[0] for ln in out[2:] if ": RED" in ln]
    assert "look" not in shown if now < 4 else "look" in shown


def test_summary_shows_the_red_line_the_rerun_advice_and_the_fidelity_numbers(tmp_path):
    """reach's count line comes before its RED; the next: and fidelity: lines stay in the summary."""
    res = {"reach": ("RED", ["reach: 10/12 listed screens reachable", "reach: WARN slow", "reach: RED s004 no click "
                             "reaches it: give the click its route"]), "server": ("GREEN", [])}
    lines = ["look: mean 0.61 over 9 screens (a ranking, not a gate); the 3 that look least like their recording, ...:",
             "look:   s004 /x 0.42 (layout 0.40, colour 0.44) in /p/sheet-s004.jpg",
             "text_coverage: WARN 120/180 recorded interface strings in the code (67%); add each ...:",
             "  s003 missing 14/30: a · b",
             "next: the same REDs as the last full check (abc): re-run the full check only after a commit that changed "
             "what these REDs measure.",
             "next: fix the REDs, checking each fix with --fast", "RESULT: RED head def tasks 3 (quick_check: ...)"]
    out = quick_check.summary(res, "RED", lines, tmp_path / "q.txt", tmp_path)
    assert out[1].startswith("reach: RED s004"), out
    assert any(ln.startswith("next: the same REDs") for ln in out), out
    fid = next(ln for ln in out if ln.startswith("fidelity: "))
    assert "0.61" in fid and "s004" in fid and "120/180" in fid and "s003" in fid


def test_visual_differences_lists_every_measured_difference(tmp_path, monkeypatch):
    """Every frame_spec difference of a named screen is listed, with no cap."""
    import compare_sheet
    import frame_spec
    monkeypatch.setattr(compare_sheet, "key_frames", lambda root: {"s001": tmp_path / "f.jpg"})
    monkeypatch.setattr(frame_spec, "compare", lambda f, p: {"differences": [f"band y {k}" for k in range(9)]})
    out = quick_check.visual_differences(tmp_path, [(0.3, "s001", {"route": "/x", "layout": 0.3, "colour": 0.3})],
                                         {"s001": {"png": tmp_path / "c.png"}})
    assert [ln for ln in out if ln.startswith("look:     ")] == [f"look:     band y {k}" for k in range(9)], out


def test_reach_wall_fits_one_bash_call_and_a_full_check_leaves_it_a_budget():
    """reach's own wall fits one foreground Bash call; inside a full check its
    walk gets QUICK_WALL_S less the earlier steps and AFTER_REACH_S, so the whole check stays under 9.5 minutes."""
    import reach
    assert reach.WALL_S == 420 < 600 and reach.MAX_CLICKS == 200  # with start-up it stays under the 600 s Bash cap
    assert quick_check.QUICK_WALL_S <= 510 and quick_check.QUICK_WALL_S - quick_check.AFTER_REACH_S <= reach.WALL_S


def test_metrics_reads_the_look_mean_and_text_coverage_lines():
    lines = ["look: mean 0.61 over 9 screens (a ranking, not a gate); ...", "text_coverage: WARN 120/180 recorded "
             "interface strings in the code (67%); ...", "walk_golden: GREEN"]
    assert quick_check.metrics(lines) == {"look_mean": 0.61, "look_screens": 9, "text_found": 120, "text_total": 180}
    assert quick_check.metrics(["walk_golden: GREEN"]) == {}


V = SCRIPTS.parents[1] / "validate-benchmark" / "scripts"
CONTRACT_PY = r'''import sys
from pathlib import Path
cmd = sys.argv[1]
if cmd == "golden":
    with open("replays.txt", "a") as f:
        f.write(sys.argv[2] + "\n")
elif cmd == "eval":
    print("t1 PASS\nt2 PASS")
'''


def test_contract_replays_only_goldens_whose_wiring_changed_and_reds_an_eval_failed_in_the_pass(tmp_path):
    """The contract's eval runs inside walk_golden's pass; its own golden replay runs once per change to the
    task, the contract or the scripts beside its command, never again on an unchanged one."""
    root = tmp_path
    (root / "clone" / "tasks").mkdir(parents=True)
    (root / "tools").mkdir()
    for t in ("t1", "t2"):
        (root / "clone" / "tasks" / f"{t}.json").write_text(json.dumps({"id": t}))
    (root / "tools" / "c.py").write_text(CONTRACT_PY)
    contract = {k: f"{sys.executable} tools/c.py {k}" for k in ("golden", "eval", "reset")}
    (root / "CONTRACT.json").write_text(json.dumps(contract))
    ok = ["contract: t1 PASS", "contract: t2 PASS"]

    def step(walked=ok, fast=False):
        return quick_check.contract_step(root, contract, "http://x", ["t1", "t2"], walked, fast)

    def replays():
        f = root / "replays.txt"
        return f.read_text().split() if f.is_file() else []
    assert step()[0] == "GREEN" and replays() == ["t1", "t2"]              # first full check: each replayed once
    v, ls = step()
    assert v == "GREEN" and replays() == ["t1", "t2"] and "replayed 0 of 2" in ls[0]   # unchanged: none
    (root / "clone" / "tasks" / "t1.json").write_text(json.dumps({"id": "t1", "goal": "x"}))  # breach: t1 changed
    assert step()[0] == "GREEN" and replays() == ["t1", "t2", "t1"]
    (root / "tools" / "helper.py").write_text("x = 1\n")                   # a script beside the contract's: both
    assert step()[0] == "GREEN" and replays() == ["t1", "t2", "t1", "t1", "t2"]
    assert step(ok[:1])[0] == "GREEN" and replays()[-1] == "t2"            # no line from the pass: replayed
    bad = ["contract: t1 FAIL eval after golden t1 does not print 't1 PASS'", "contract: t2 PASS"]
    assert step(bad, fast=True) == ("RED", ["contract: eval after golden t1 does not print 't1 PASS' (t1)"])
    assert step(ok, fast=True) is None                                     # --fast: no replay, no verdict
    n = len(replays())
    v, ls = step(bad)
    assert v == "RED" and ls[0].startswith("contract: eval after golden t1") and len(replays()) == n


COUNT = "reach: reach: 2/3 listed screens reachable by clicking from /"


@pytest.mark.parametrize("case,lines,verdict,n", [
    ("unreached-workflow", [COUNT, "reach: RED type T3 (s003) has no listed screen a click from / reaches"], "RED", 1),
    ("golden-lands", [COUNT, "reach: RED type T3 (s003) has no listed screen a click from / reaches"], "GREEN", 0),
    ("tour-only", [COUNT, "reach: RED type T4 (s004) has no listed screen a click from / reaches"], "GREEN", 0),
    ("time-stop", [COUNT, "reach: WARN type T3 (s003) not walked (time): the walk stopped"], "GREEN", 0),
    ("below-fold-only", [COUNT, "reach: RED below the fold: s002 open only from a control at y=900"], "GREEN", 0),
    ("reach-crashed", ["reach: timed out after 1200s"], "WARN", 1),
    ("no-screens-md", [], "RED", 1),
])
def test_recorded_screens_holds_only_an_unreached_workflow_kind(tmp_path, case, lines, verdict, n):
    """A recorded workflow kind that neither a click from / nor a golden walk opens is a finish
    step; a tour-only kind, a walk stopped by time and reach's other REDs are not; a reach that judged nothing WARNs;
    no screens.md rows while the brief has kinds is RED (for example a dialog-gated form)."""
    priv, trace, ev = (tmp_path / "clone" / d for d in ("private", "trace", "evidence"))
    for d in (priv, trace, ev):
        d.mkdir(parents=True)
    (priv / "brief.md").write_text("### s001 · T1 · workflow · home\n### s002 · T2 · workflow · list\n"
                                   "### s003 · T3 · workflow · form\n### s004 · T4 · tour · help\n")
    if case != "no-screens-md":
        (trace / "screens.md").write_text("s001 | / | home\ns002 | /a | list\ns003 | /form/7 | form\ns004 | /help | help\n")
    if case == "golden-lands":  # walk_golden's record of the routes each golden walk showed (route shapes)
        (ev / "walk_golden_touch.json").write_text(json.dumps({"t1": {"ok": True, "visited": ["/", "/a", "/form/*"]}}))
    v, ls = quick_check.recorded_screens(tmp_path, ("RED", lines))
    assert (v, len(ls)) == (verdict, n), ls
    assert all(x.startswith(f"recorded_screens: {verdict}") for x in ls)


@pytest.mark.parametrize("change,again", [
    (None, True),                                   # the same commit: the evidence, no new run
    ("commit:STATUS.md", True),                     # only notes changed since (a STATUS.md edit)
    ("dirty:STATUS.md", True),
    ("commit:app/a.js", False),                     # the app changed: a real run
    ("dirty:app/a.js", False),
])
def test_a_full_check_on_a_covered_commit_returns_its_evidence(tmp_path, change, again):
    """One full check per commit; a rerun on the same HEAD prints the stored result (exit code kept)."""
    import subprocess as sp
    g = lambda *a: sp.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=tmp_path, check=True,
                          capture_output=True, text=True).stdout.strip()
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "a.js").write_text("1\n")
    (tmp_path / "STATUS.md").write_text("State: ACTIVE\n")
    (tmp_path / ".gitignore").write_text("clone/evidence/\nclone/private/\n")
    g("init", "-q"), g("add", "-A"), g("commit", "-qm", "a")
    sha = g("rev-parse", "--short=7", "HEAD")
    ev = tmp_path / "clone" / "evidence"
    ev.mkdir(parents=True)
    (ev / f"quick-{sha}.txt").write_text(f"walk_golden: RED\nwalk_golden: RED t1 step 2\nRESULT: RED head {sha} tasks 1\n")
    (ev / f"quick-{sha}.json").write_text(json.dumps({"verdict": "RED", "head": sha, "steps": {
        "walk_golden": {"verdict": "RED", "lines": ["walk_golden: RED t1 step 2"]}}}))
    if change:
        how, path = change.split(":")
        (tmp_path / path).write_text("2\n")
        if how == "commit":
            g("commit", "-qam", "b")
    got = quick_check.same_head(tmp_path)
    assert (got is not None) is again
    if again:
        code, out = got
        assert code == 1 and out[0].startswith(f"RESULT: RED head {sha}") and "same commit" in out[1]
        assert any(ln.startswith("walk_golden: RED t1 step 2") for ln in out)


# ---------------------------------------------------------------- text the recording never shows
_UI_OUT = ("WARN route /: tab 'Made Up' appears in no recording frame and not in clone/UNRECORDED.md\n"
           "WARN route /: columnheader \"It's new\" appears in no recording frame and not in clone/UNRECORDED.md\n"
           "WARN task wf-1 after step 3: button 'Extra' appears in no recording frame and not in clone/UNRECORDED.md\n"
           "RESULT: GREEN — 10 UI string(s) checked against 5 frame(s): 7 found, 0 ledgered, 3 WARN\n")


@pytest.mark.parametrize("out,fast,verdict,want", [
    (_UI_OUT, True, "WARN", ["WARN 3/10", "route /: 2: Made Up · It's new", "task wf-1 after step 3: 1: Extra"]),
    ("RESULT: GREEN — 10 UI string(s) checked against 5 frame(s): 10 found, 0 ledgered, 0 WARN\n", False, "GREEN", []),
    ("Traceback: boom\n", False, "WARN", ["did not run (Traceback: boom)"]),
])
def test_ui_text_lists_on_screen_text_no_frame_shows_as_a_warn(monkeypatch, tmp_path, out, fast, verdict, want):
    seen = {}

    def fake(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, out, "")
    monkeypatch.setattr(quick_check.subprocess, "run", fake)
    v, lines = quick_check.ui_text_step(tmp_path, "http://127.0.0.1:1", fast)
    assert v == verdict and all(any(w in ln for ln in lines) for w in want), lines
    assert ("--no-golden" in seen["cmd"]) is fast and seen["cmd"][-2:] != ["--base-url", ""]


def test_the_check_tasks_call_quick_check_makes_parses(tmp_path):
    """The exact argv quick_check builds for check_tasks (read from its source) must get past check_tasks' argument
    parsing, so a flag passed without its value cannot kill every full run."""
    import ast as _ast
    src = (Path(quick_check.__file__)).read_text()
    calls = [n for n in _ast.walk(_ast.parse(src)) if isinstance(n, _ast.List)
             and any(isinstance(e, _ast.Call) and "check_tasks.py" in _ast.unparse(e) for e in n.elts)]
    assert calls, "quick_check no longer calls check_tasks.py"
    for lst in calls:
        args = [e.value if isinstance(e, _ast.Constant) else "http://127.0.0.1:9" for e in lst.elts[2:]]
        (tmp_path / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
        r = subprocess.run([sys.executable, str(Path(quick_check.__file__).parents[2] / "validate-benchmark" / "scripts"
                                                / "check_tasks.py"), *args], cwd=tmp_path, capture_output=True,
                           text=True, timeout=60)
        # check_tasks' own die() also exits 2, so argparse is told apart by its usage/error text
        assert "usage:" not in r.stderr and "error: argument" not in r.stderr, r.stderr
        assert "unrecognized arguments" not in r.stderr, r.stderr
