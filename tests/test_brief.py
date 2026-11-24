"""brief.py: one file with everything a solo builder needs, from prep's masked packets; FITS decides solo vs workflow."""
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image

BRIEF = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts" / "brief.py"
NAV = ["Home", "Orders", "Fax Inbox", "Sign out"]
PANELS = ["Coverage", "Referral", "Schedule", "Billing", "Allergies", "Imaging", "Messages", "Pharmacy", "Vitals"]


def make(tmp_path, n_screens=6, lines_per=5):
    root = tmp_path
    (root / "clone" / "private" / "packets").mkdir(parents=True)
    (root / "clone" / "config.json").write_text(json.dumps({"base_url": "http://127.0.0.1:9012", "viewport": [1280, 720]}))
    (root / "inputs" / "tasks").mkdir(parents=True)
    (root / "inputs" / "tasks" / "t1.json").write_text(json.dumps({"id": "t1", "difficulty": "easy",
                                                                  "goal": "Send the order for Quill Parker by fax."}))
    for i in range(n_screens):
        d = root / "clone" / "private" / "packets" / f"s{i:03d}"
        d.mkdir()
        lines = [f"# screen s{i:03d}: synthetic"] + [f"[{10 + 90 * k},20] {t}" for k, t in enumerate(NAV)]
        lines += [f"[100,90] {PANELS[i]} Panel"] + [f"[100,{100 + 20 * k}] Field {i}-{k}" for k in range(lines_per)]
        if i == 2:
            lines.append("[300,400] <PD>")
        (d / "checklist.txt").write_text("\n".join(lines) + "\n")
        (d / "packet.json").write_text(json.dumps({"id": f"s{i:03d}", "seen_in": {"V2": [[10.0 * i, 10.0 * i + 5]]},
                                                   "key_frames": [{"frame": f"V2/V2_t{i:05d}", "why": "typical"},
                                                                  {"frame": f"V2/V2_m{i:05d}", "why": "most text"}]}))
    (root / "clone" / "frames" / "V2").mkdir(parents=True)
    (root / "clone" / "frames" / "V2" / "index.json").write_text("[]")  # the only video, so the workflow video
    for i in range(n_screens):
        Image.new("RGB", (64, 36), "white").save(root / "clone" / "frames" / "V2" / f"V2_m{i:05d}.jpg")
    (root / "clone" / "personal_data.txt").write_text("# terms\nQuillon Parkerson\n")
    words = {"V2_m00000": [["2015-05-20", 4, 26, 20, 32], ["Quillon,", 40, 26, 60, 32], ["Orders", 24, 26, 36, 32]]}
    (root / "clone" / "frames" / "V2" / "ocr_words.json").write_text(json.dumps({"version": 1, "frames": words}))
    return root


def run(root, *extra):
    return subprocess.run([sys.executable, str(BRIEF), str(root), *extra], capture_output=True, text=True, timeout=30)


def test_brief_writes_one_file_with_tasks_timeline_shared_lines_once_and_sheets(tmp_path):
    root = make(tmp_path, lines_per=8)
    r = run(root)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("FITS yes") and "brief.md" in r.stdout
    text = (root / "clone" / "private" / "brief.md").read_text()
    assert "- t1 [easy] Send the order for Quill Parker by fax." in text
    assert "V2: 0-5 s000, 10-15 s001" in text
    for t in NAV:  # shared chrome printed once, not per screen
        assert text.count(f" {t}\n") == 1 or text.count(f"  {t}") == 1
        assert f"] {t}" not in text
    # the index holds one line per screen type; each type's interface text sits in its own file, read when the
    # type is built, so one large brief is not re-read and compacted away
    types = root / "clone" / "private" / "brief"
    assert "Field 3-6" not in text and "<PD>" not in text  # the index names a type's first labels only
    assert sorted(f.name for f in types.glob("T*.md")) == [f"T{k:02d}.md" for k in range(1, 7)]
    assert sum(f.read_text().count("Field 3-6") for f in types.glob("T*.md")) == 1
    tiles = sorted((root / "clone" / "private" / "tiles").glob("tile_*.jpg"))  # 6 screens -> 6 full-size tiles
    assert [t.name for t in tiles] == [f"tile_{k:02d}.jpg" for k in range(1, 7)]
    # the images come before any text, so a build looks before it works from the checklist text
    assert 0 < text.index("## Images: read these first") < text.index("## Tasks") < text.index("## Screen types")
    assert all(str(t) in "".join(f.read_text() for f in types.glob("T*.md")) for t in tiles)  # for exact text
    tile = Image.open(tiles[0])
    # one full-size frame per tile (a 2x2 tile reaches the model downscaled), its id in a 24 px strip ABOVE it
    # (a label drawn on the frame would cover the app's logo and first nav items)
    assert tile.size == (64, 36 + 24) and max(tile.getpixel((40, 20))) < 60
    # not masked: black boxes would hide each field's look; every commit replaces recorded
    # values automatically (privacy_fix.py), so privacy no longer depends on the builder never seeing one
    assert min(tile.getpixel((12, 24 + 5))) > 200 and min(tile.getpixel((50, 24 + 5))) > 200
    sheets = sorted((root / "clone" / "private" / "sheets").glob("types_*.jpg"))  # 6 screens, 4 a sheet
    # plus one index line per type file (type, screens, key frames, absolute path)
    assert len(sheets) == 2 and len(r.stdout) < 900 + 200 * len(sheets) + 300 * 6
    assert "First Read these 2 sheets" in r.stdout and str(sheets[-1]) in r.stdout
    assert r.stdout.index("First Read these") < r.stdout.index("for copying exact strings after looking")


def test_brief_says_no_fit_for_a_large_clone(tmp_path):
    root = make(tmp_path, n_screens=8)
    meta = json.loads(run(root, "--json", "--max-screens", "5").stdout)
    assert meta == {**meta, "fits": False, "screens": 8, "types": 8, "tasks": 1, "sheets": 2}
    assert not (root / "clone" / "private" / "tiles").exists()  # --json only counts; tiles are written by a real run
    assert json.loads(run(root, "--json", "--max-tokens", "100").stdout)["fits"] is False
    assert run(root).stdout.startswith("FITS yes")


def test_brief_needs_prep(tmp_path):
    (tmp_path / "clone").mkdir()
    r = run(tmp_path)
    assert r.returncode == 2 and "prep" in r.stderr


def test_brief_shows_the_surrogate_goals_quick_prepare_wrote_instead_of_the_real_ones(tmp_path):
    root = make(tmp_path)
    (root / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "private" / "goals.json").write_text(json.dumps({"t1": "Send the order for Zavik Dunmore by fax."}))
    assert run(root).returncode == 0
    text = (root / "clone" / "private" / "brief.md").read_text()
    assert "- t1 [easy] Send the order for Zavik Dunmore by fax." in text and "Quill Parker" not in text


def _rec(root, video, frames, info):
    """A recording: frames [(t, screen, [(text, x, y)])] with OCR boxes, and prep's frame -> screen map."""
    d = root / "clone" / "frames" / video
    d.mkdir(parents=True)
    words, idx = {}, []
    for t, screen, lines in frames:
        fid = f"{video}_t{int(t * 10):05d}"
        Image.new("RGB", (64, 36), "white").save(d / f"{fid}.jpg")
        idx.append({"frame": fid, "t": float(t)})
        h = 28 if lines and lines[0][2] < 60 else 16
        words[fid] = [[tok, x + 12 * k, y, x + 12 * k + 10, y + (h if i == 0 else 16)]
                      for i, (text, x, y) in enumerate(lines) for k, tok in enumerate(text.split())]
        info[f"{video}/{fid}"] = {"screen": screen, "state": f"{screen}.1"}
    (d / "index.json").write_text(json.dumps(idx))
    (d / "ocr_words.json").write_text(json.dumps({"version": 1, "frames": words}))


def recordings(root, tour_steps=30, tail=()):
    """A tour that wanders (more steps than its budget) and a workflow: the chart gets a phone number, a dialog opens,
    a letter downloads, and back on the worklist the count falls (the referral left the list)."""
    info = {}
    wl = lambda n: [("Referral Worklist", 20, 20), (f"Active (Total: {n})", 20, 80),  # noqa: E731
                    ("Elective Pending Ophthalmology", 20, 120)] + \
        ([("Quillon Parkerson Elective Pending", 20, 150)] if n == 3 else [])
    chart = [("Patient Chart General", 20, 20), ("Quillon Parkerson", 20, 80), ("Phone:", 20, 200)]
    dialog = chart + [("Authorization Request", 300, 300), ("Procedure Code", 300, 360), ("Urgency Routine", 300, 390),
                      ("Submit Cancel", 300, 420)]
    _rec(root, "S2_workflow_1", [(0, "s100", wl(3)), (5, "s101", chart),
                                 (10, "s101", chart + [("(415) 555-0134", 120, 200)]),
                                 (12, "s101", chart + [("(415) 555-0134", 120, 200), ("Approved", 200, 80)]),
                                 (15, "s101", dialog), (20, "s101", dialog + [("Letter.pdf downloaded", 20, 600)]),
                                 (25, "s100", wl(2)), *tail], info)
    tour = [(0, "s100", wl(3))]
    for k in range(tour_steps):  # flip between two screens: each flip is a step
        tour.append((4 + 2 * k, "s102" if k % 2 == 0 else "s103",
                     [("Coverage Details" if k % 2 == 0 else "Clinical Flags", 20, 20), ("Plan Type", 20, 80)]))
    tour[-1] = (tour[-1][0] + 30, "s104", [("Activity History", 20, 20), ("Assigned To", 20, 80)])
    _rec(root, "S1_tour", tour, info)
    (root / "clone" / "private" / "packets" / "index.json").write_text(json.dumps({"screens": [], "frames": info}))
    (root / "clone" / "private" / "record_terms.json").write_text(json.dumps(
        {"Quillon Parkerson": {"category": "names in person context", "frames": 3, "first_frame": "S2_workflow_1/f0",
                               "review": False}}))


def test_every_recording_gets_its_own_steps_through_its_end(tmp_path):
    """No shared frame budget: a long first recording cannot use it up and hide the end of the work (the referral
    leaving the worklist), and tours get steps too. Each recording has its own transcript, in the brief and in
    clone/private/steps/<video>.md, through its last step: what changed (a value's kind and the value as recorded; a
    dialog; a download; a row leaving the list)."""
    root = make(tmp_path)
    recordings(root)
    r = run(root)
    assert r.returncode == 0, r.stderr
    text = (root / "clone" / "private" / "brief.md").read_text()
    wf = (root / "clone" / "private" / "steps" / "S2_workflow_1.md").read_text()
    tour = (root / "clone" / "private" / "steps" / "S1_tour.md").read_text()
    assert "### S2_workflow_1 · workflow" in text and "### S1_tour · tour" in text
    assert "Phone got a phone number '(415) 555-0134'" in wf  # the value as recorded
    assert "got the option or text 'Approved'" in wf  # beside the patient's name, which never labels it
    assert "a dialog or panel appeared 'Authorization Request'" in wf
    assert "a download (pdf file)" in wf and "free text" not in wf  # the download notice is no field value
    last = wf.strip().splitlines()[-1]
    assert "t=25s" in last and "fell by 1: a row left the list" in last, last
    assert "t=" + str(4 + 2 * 29 + 30) + "s" in tour.strip().splitlines()[-1]  # the tour's last screen, past its budget
    assert len(tour.strip().splitlines()) - 1 <= 25
    assert "fell by 1: a row left the list" in text  # the workflow's end is in the brief too
    assert "Quillon Parkerson got" not in wf  # a line holding a record value never labels a field


def test_no_task_files_gives_one_stub_per_workflow_and_nothing_invented(tmp_path):
    """With no task files goals.json still gets one stub per recorded workflow, so the brief's Tasks section is never
    blank and invents nothing."""
    sys.path.insert(0, str(BRIEF.parent))
    import quick_prepare  # noqa: PLC0415
    root = make(tmp_path)
    (root / "inputs" / "tasks" / "t1.json").unlink()
    recordings(root, tour_steps=6)
    goals, given = quick_prepare.write_goals(root)
    assert not given
    assert json.loads((root / "clone" / "private" / "goals.json").read_text()) == goals
    wf = [k for k in goals if k.startswith("wf-")]
    # no alt- or tour- stubs (they would ask for work no recording shows)
    assert wf == ["wf-s2-workflow-1"] and sorted(goals) == wf
    assert "checks read the whole set" in goals[wf[0]]
    assert "through its last state change" in goals[wf[0]] and "a row left the list" in goals[wf[0]]
    assert "end to end" in goals[wf[0]] and "every state change" in goals[wf[0]]
    # one task per recorded workflow, no segments; the goal names the record and typed inputs, never the
    # decision; free text gets an llm_judge eval
    for g in (goals[wf[0]],):
        assert "no shorter task for a part of it" in g and "includes" not in g and "segment" not in g
        assert "never the decision" in g and "does not state the chosen value" in g and "llm_judge" in g
        assert "hidden_choices" in g and "no screen shows" in g
    assert run(root).returncode == 0
    text = (root / "clone" / "private" / "brief.md").read_text()
    assert f"- {wf[0]} [stub]" in text and "[stub]" not in text.replace(f"- {wf[0]} [stub]", "")
    assert "no screen or outcome the recordings never show gets one" in text and "untaken option" not in text
    assert "segment" not in text.split("## Tasks", 1)[1].split("## Config", 1)[0] and "never the decision" in text
    assert "Opening a screen is a step on the way, not an outcome" in text
    assert "count as checkable outcomes" not in text
    # the stubs are not headed "the goal exactly as written here", so a build writes its own goal, not the stub text
    assert "exactly as written" not in text and "write each goal in your own words from its transcript" in text


def test_brief_puts_the_workflow_types_first_and_every_screen_on_contact_sheets_up_front(tmp_path):
    """Every screen is on a 2x2 sheet read up front (a few sheets, not dozens of single images that a compaction
    drops), workflow types first, then each recording's steps."""
    root = make(tmp_path)
    for i in (0, 1):  # seen only in the tour video
        p = root / "clone" / "private" / "packets" / f"s{i:03d}" / "packet.json"
        p.write_text(p.read_text().replace('"V2"', '"V1"'))
    (root / "clone" / "frames" / "V1").mkdir()
    (root / "clone" / "frames" / "V1" / "index.json").write_text("[]")
    r = run(root)
    assert r.returncode == 0, r.stderr
    text = (root / "clone" / "private" / "brief.md").read_text()
    idx = [ln for ln in text.splitlines() if ln.startswith("- T")]
    assert [ln.split(" · ")[2].split()[-1] for ln in idx] == ["s002", "s003", "s004", "s005", "s000", "s001"], idx
    assert " · workflow · " in idx[3] and " · secondary · " in idx[4]
    now = text.split("## Images: read these first", 1)[1].split("\n## ", 1)[0]
    assert now.count("types_") == 2 and "secondary" not in now and "First Read these 2 sheets" in r.stdout
    sheet = Image.open(root / "clone" / "private" / "sheets" / "types_01.jpg")
    assert sheet.width == 1568  # two 784 px frames: the size a Read shows unscaled


def test_one_tab_shown_for_two_records_is_one_screen_type(tmp_path):
    """A tab filmed for two records is not drawn once per filmed record. Two screens whose own interface text matches
    (one tab, two records) are one type: one line in the index, one file listing both screens as references, built once
    and routed per record."""
    root = make(tmp_path)
    for sid in ("s001",):  # the same tab as s000 for another record: its labels, other data
        src = (root / "clone" / "private" / "packets" / "s000" / "checklist.txt").read_text()
        (root / "clone" / "private" / "packets" / sid / "checklist.txt").write_text(src.replace("s000", sid))
    assert run(root).returncode == 0
    text = (root / "clone" / "private" / "brief.md").read_text()
    assert "6 distinct screens in 5 screen types" in text
    line = next(ln for ln in text.splitlines() if ln.startswith("- T") and "s000" in ln)
    assert "2 screen(s) s000, s001" in line, line
    t = line.split(" · ")[0][2:]
    body = (root / "clone" / "private" / "brief" / f"{t}.md").read_text()
    assert "route it with the record's id" in body and body.count("\n### s0") == 2
    assert "/patient/:id/orders" in text


def test_a_workflow_stub_runs_through_the_last_state_change_not_the_walk_back_to_the_list(tmp_path):
    """A golden that ends at "Back to Worklist", the recording's last step, can skip the state change just before it
    (clearing the referral) with no check reading it. The stub names the last step that changes
    state and asks for a check on every state change."""
    sys.path.insert(0, str(BRIEF.parent))
    import quick_prepare  # noqa: PLC0415
    root = make(tmp_path)
    (root / "inputs" / "tasks" / "t1.json").unlink()
    recordings(root, tour_steps=6, tail=[(30, "s105", [("Referral Worklist Home", 20, 20), ("Back to Worklist", 20, 80)])])
    goals, _ = quick_prepare.write_goals(root)
    stub = goals["wf-s2-workflow-1"]
    assert "through its last state change" in stub, stub
    part = stub.split("through its last state", 1)[1].split("no shorter task", 1)[0]
    assert "a row left the list" in part and "s105" not in part, part
    assert "every state change those steps make" in stub


def test_row_pitch_is_the_median_gap_between_cells_of_one_column():
    """The brief prints each screen's row pitch so a build sizes rows from the recording (16 px vs 26)."""
    sys.path.insert(0, str(BRIEF.parent))
    import brief  # noqa: PLC0415
    col = [[10, 100 + 26 * k, 90, 114 + 26 * k] for k in range(8)]
    other = [[400, 100 + 26 * k + 3, 480, 114 + 26 * k] for k in range(8)] + [[700, 5, 760, 20]]
    assert brief.row_pitch(col + other) == 26
    assert brief.row_pitch(col[:3]) is None  # too few rows to say



def test_the_type_index_names_what_to_look_at_not_the_screens_strings(tmp_path):
    """The brief's text must not stand in for the images: the index line per type points at its sheet and file of
    full-size frames and carries none of its strings."""
    root = make(tmp_path, lines_per=3)
    assert run(root).returncode == 0
    text = (root / "clone" / "private" / "brief.md").read_text()
    idx = text.split("## Screen types", 1)[1].split("\n## ", 1)[0]
    assert "Read its full-size frames" in idx
    for i in range(6):
        assert f"{PANELS[i]} Panel" not in idx and f"Field {i}-0" not in idx
        assert f"{PANELS[i]} Panel" in (root / "clone" / "private" / "brief").joinpath(
            next(f.name for f in (root / "clone" / "private" / "brief").glob("T*.md")
                 if f"s{i:03d}" in f.read_text())).read_text()


def test_the_brief_sends_the_builder_to_every_recordings_timeline_sheets_first(tmp_path):
    """A build reads whole recordings before writing: the brief lists each recording's time-ordered sheets
    (extract_frames.py) ahead of the screen types."""
    root = make(tmp_path, lines_per=3)
    for v, n in (("rec_a", 2), ("rec_b", 3)):
        d = root / "clone" / "frames" / v
        d.mkdir(parents=True, exist_ok=True)
        for k in range(1, n + 1):
            (d / f"sheet_{k}.jpg").write_bytes(b"x")
    assert run(root).returncode == 0
    text = (root / "clone" / "private" / "brief.md").read_text()
    first = text.split("## Images: read these first", 1)[1].split("\n## ", 1)[0]
    lines = [ln.strip() for ln in first.splitlines() if ln.strip().endswith(".jpg")]
    tl = [ln for ln in lines if "/frames/rec_" in ln]
    assert len(tl) == 5 and lines[:5] == tl                     # every timeline sheet, ahead of the type sheets
    assert "before writing any app code" in first and "every recording in time order" in first



def test_type_files_list_every_state_and_label_and_stdout_indexes_them(tmp_path):
    """The type files hold every state of a screen and every measured label (none left only in packet.json), and
    stdout is an index of the files (type, screens, key frames, path)."""
    root = make(tmp_path)
    pk = root / "clone" / "private" / "packets" / "s000" / "packet.json"
    d = json.loads(pk.read_text())
    d["states"] = [{"id": f"s000.{k}", "frames": 10 - k, "seen_in": {"V2": [[0.0, 1.0]]}, "key_frame": "V2/V2_t00000"}
                   for k in range(1, 7)]
    d["layout"] = {"size": [1280, 720]}
    pk.write_text(json.dumps(d))
    r = run(root)
    assert r.returncode == 0, r.stderr
    tdir = root / "clone" / "private" / "brief"
    body = next(f.read_text() for f in tdir.glob("T*.md") if "### s000 " in f.read_text())
    assert all(f"s000.{k} (" in body for k in range(1, 7)) and "more in clone/private/packets" not in body, body
    idx = [ln.strip() for ln in r.stdout.splitlines() if ln.startswith("  T")]
    assert len(idx) == 6 and all(ln.endswith(".md") and " · 1 screen(s) · 2 key frame(s) · " in ln for ln in idx), idx
    assert "Field 0-0" not in r.stdout  # the index, not the content
    sys.path.insert(0, str(BRIEF.parent))
    import brief  # noqa: PLC0415
    toks = [{"label": f"L{k}", "text": "#111111", "background": "#ffffff", "font_px": 12} for k in range(14)]
    assert all(f"'L{k}'" in brief.measured(root, "s000", None, toks) for k in range(14))
