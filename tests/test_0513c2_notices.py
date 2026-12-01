"""0.51.3-clean2: a confirmation notice the recording shows ("... cleared from worklist", "note added successfully") is a
step of the trace, so the task draft and the workflow stub keep the record action it confirms. Before, a workflow that
ended by clearing its record (the clear's control also left the screen; OCR jitter on the list hid the removed row)
traced to "opened <list>" and every task written from it dropped the clear."""
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "bench-clone" / "skills"
sys.path.insert(0, str(ROOT / "clone-from-videos" / "scripts"))
sys.path.insert(0, str(ROOT / "validate-benchmark" / "scripts"))
import brief  # noqa: E402
import draft_tasks as dt  # noqa: E402

LIST = ["Clinic Desk", "Search for a patient", "Sent to", "Assigned to reviewer", "Pat Doe 01/02/1950 Bed 4",
        "Jane Roe 03/04/1960 Bed 6", "Sam Poe 05/06/1970 Bed 9"]
CHART = ["Clinic Desk", "Chart Summary", "Orders", "Notes", "Clear from Worklist"]


class _NoValues:
    """A Values that finds no record value in any line (the trace reads every line as interface text)."""
    def spans(self, line):
        return []

    def key(self, line):
        return line


NO_VALUES = _NoValues()


def project(tmp_path, frames):
    """frames: [(t, screen, [lines])] for one workflow recording 'S2_workflow_1' (text cache, no boxes)."""
    v = "S2_workflow_1"
    d = tmp_path / "clone" / "frames" / v
    d.mkdir(parents=True)
    (d / "index.json").write_text(json.dumps([{"frame": f"f{k:03d}", "t": t} for k, (t, _, _) in enumerate(frames)]))
    (d / "ocr.json").write_text(json.dumps({"frames": {f"f{k:03d}": "\n".join(ls)
                                                       for k, (_, _, ls) in enumerate(frames)}}))
    info = {f"{v}/f{k:03d}": {"screen": s, "state": f"{s}.1"} for k, (_, s, _) in enumerate(frames)}
    (tmp_path / "clone" / "private" / "packets").mkdir(parents=True)
    (tmp_path / "clone" / "private" / "packets" / "index.json").write_text(json.dumps({"frames": info}))
    return tmp_path, v, info


def trace(tmp_path, frames):
    root, v, info = project(tmp_path, frames)
    return brief.transcript(root, v, values=NO_VALUES, info=info, prep=brief._prep())


def flow(end_list):
    return [(0, "s001", LIST), (4, "s009", CHART), (8, "s009", CHART + ["Note added successfully"]),
            (12, "s001", end_list)]


def test_a_notice_on_the_list_the_clear_returns_to_is_a_step_and_names_no_record(tmp_path):
    jitter = ["Clinic Desk", "Search tore patiant", "Sent to", "Assigned to reviewer",   # OCR re-reads the list
              "Pat Doe 01/02/1950 Bed 4", "Sam Poe 05/06/1970 Bed 9", "Jane Roe cleared from worklist"]
    ev = trace(tmp_path, flow(jitter))
    last = ev[-1]
    assert last["kind"] == "screen" and last["what"].startswith("opened s001; " + brief.NOTICE_MARK), last
    assert "'Jane Roe cleared from worklist'" in last["what"]   # c22: the notice reads as recorded
    note = [e for e in ev if e["kind"] == "notice"]
    value = next(e for e in ev if e["kind"] == "value" and "successfully" in e["what"])
    assert [e["what"] for e in note] == [f"{brief.NOTICE_MARK} 'Note added successfully'" + brief.misread_mark("", brief.misread_key(value), 0)]
    # the trace only adds: a notice the old trace also read as a field's value keeps that line, and the draft drops it
    d = draft_of(ev)
    assert len(dt.parse(md_of(ev))[2]) == len(ev)
    assert not any("successfully" in x for x in d["step_by_step"] if "enter" in x or "choose" in x)


def test_list_cells_statuses_and_text_shown_from_the_start_are_no_notice(tmp_path):
    ev = trace(tmp_path, flow(LIST))   # back on the list, nothing new: no notice there
    assert not any(brief.NOTICE_MARK in e["what"] and e["screen"] == "s001" for e in ev)
    for line in ("Sent to", "Assigned to reviewer", "Claim submitted to the wrong payer", "Status: Saved",
                 "Last updated by", "Submitted to:"):
        assert not brief._notices([(line, line, None)], set()), line
    for line in ("Referral cleared from worklist", "Fax sent successfully to the supplier",
                 "Your request has been submitted", "Order successfully saved"):
        assert brief._notices([(line, line, None)], set()) == [0], line
        assert not brief._notices([(line, line, None)], {line}), line   # shown before: not new


def test_one_notice_read_again_or_split_by_ocr_is_logged_once(tmp_path):
    frames = [(0, "s009", CHART), (2, "s009", CHART + ["Class Note added successfully"]),
              (3, "s009", CHART + ["Note added successfully"]), (4, "s009", CHART + ["Note added successfuly"])]
    ev = trace(tmp_path, frames)
    assert sum(brief.NOTICE_MARK in e["what"] for e in ev) == 1


def test_notice_text_is_the_recorded_notice():
    assert brief.notice_text("Jane Roe cleared from worklist") == "Jane Roe cleared from worklist"
    assert brief.notice_text("Note added successfully") == "Note added successfully"
    assert brief.notice_text("Fax sent successfully to Acme Supply") == "Fax sent successfully to Acme Supply"
    assert brief.notice_text("Successfully saved") == "Successfully saved"
    assert brief.notice_text("Saved") == ""


def test_thin_keeps_every_notice_on_top_and_the_same_other_lines(tmp_path):
    rng = random.Random(7)
    kinds = ["screen", "dialog", "download", "rows", "value", "value", "view", "value"]
    for _ in range(200):
        base = [{"kind": rng.choice(kinds), "what": f"e{i}", "control": f"c{i % 7}", "screen": f"s{i % 5}"}
                for i in range(rng.randint(5, 120))]
        with_notes = list(base)
        for k in range(rng.randint(1, 4)):
            with_notes.insert(rng.randint(0, len(with_notes)), {"kind": "notice", "what": f"n{k}", "control": "",
                                                                "screen": "s0"})
        for budget, fields in ((40, True), (25, False), (10, True)):
            want = [e["what"] for e in brief.thin(base, budget, fields)]
            got = brief.thin(with_notes, budget, fields)
            assert [e["what"] for e in got if e["kind"] != "notice"] == want
            assert [e["what"] for e in got if e["kind"] == "notice"] == \
                [e["what"] for e in with_notes if e["kind"] == "notice"]


def md_of(ev, images=False):
    """The steps file the trace writes (brief.step_line), so the draft reads exactly what the plugin writes; the
    plugin's own prep appends each step's contact-sheet image ('steps_<video>_01.jpg #3')."""
    return "# S2_workflow_1 (workflow recording): its steps in order\n" + "\n".join(
        brief.step_line(k + 1, e, f"steps_S2_workflow_1_01.jpg #{k + 1}" if images else "")
        for k, e in enumerate(ev)) + "\n"


def draft_of(ev, images=False):
    return dt.draft("S2_workflow_1", dt.parse(md_of(ev, images))[2], "x")


def steps_md(lines):
    return "# S2_workflow_1 (workflow recording): its steps in order\n" + "\n".join(
        f"{k + 1}. t={t}s · {s} · - · {w}" for k, (t, s, w) in enumerate(lines)) + "\n"


def test_draft_turns_notices_into_a_record_action_with_an_eval_stub_once():
    mark = brief.NOTICE_MARK
    _, _, steps = dt.parse(steps_md([(0, "s001", "starts on s001"), (4, "s009", "opened s009"),
                                     (8, "s009", f"{mark} 'Note added successfully'"),
                                     (12, "s001", f"opened s001; {mark} '... cleared from ...'")]))
    d = dt.draft("S2_workflow_1", steps, "x")
    stubs = [e for e in d["evals"] if e.get("why") == dt.NOTICE_STUB["why"]]
    assert [e["trace_step"] for e in stubs] == [3, 4]
    assert "record action" in d["golden"][-1]["todo"] and "s009" in d["golden"][-1]["todo"]
    assert d["step_by_step"][-1] == "On s009: do the record action; s001 opens and confirms it."
    # the same clear also logged as a list count falling, in the same frame: one action, the row stub alone
    _, _, steps = dt.parse(steps_md([(0, "s001", "starts on s001"), (4, "s009", "opened s009"),
                                     (12, "s001", f"opened s001; {mark} '... cleared from ...'"),
                                     (12, "s001", "'Active (Total: #)' fell by 1: a row left the list")]))
    d = dt.draft("S2_workflow_1", steps, "x")
    assert [(e["trace_step"], e["why"]) for e in d["evals"]] == [(3, dt.ROW_STUB["why"])]


def test_draft_without_a_notice_is_unchanged():
    _, _, steps = dt.parse(steps_md([(0, "s001", "starts on s001"), (4, "s009", "opened s009"),
                                     (12, "s001", "opened s001")]))
    d = dt.draft("S2_workflow_1", steps, "x")
    assert d["evals"] == [] and d["golden"][-1]["todo"] == "the control on s009 that opens s001"


def test_workflow_stub_ends_at_the_confirmed_record_action(tmp_path):
    ev = trace(tmp_path, flow(["Clinic Desk", "Pat Doe 01/02/1950 Bed 4", "Jane Roe cleared from worklist"]))
    stub = brief.goal_stubs(tmp_path, {"S2_workflow_1": {"kind": "workflow", "events": ev}})["wf-s2-workflow-1"]
    assert f"through its last state change (step {len(ev)}: opened s001; {brief.NOTICE_MARK}" in stub


def stripped(ev):
    """events without notices, a screen step's appended notice cut off: the trace a notice-free tracer writes"""
    return [dict(e, what=e["what"].split("; " + brief.NOTICE_MARK)[0]) for e in ev if e["kind"] != "notice"]


DIALOG = CHART + ["Confirm clear", "Reason for clearing", "Cancel", "Clear", "Jane Roe cleared from worklist"]
SCENARIOS = {
    "clear on the list": flow(["Clinic Desk", "Pat Doe 01/02/1950 Bed 4", "Jane Roe cleared from worklist"]),
    "dialog with a notice": [(0, "s009", CHART), (2, "s009", DIALOG), (4, "s009", CHART)],
    "typing around a notice": [(0, "s009", CHART + ["Reason"]), (2, "s009", CHART + ["Reason", "abc"]),
                               (4, "s009", CHART + ["Reason", "abc", "Note added successfully"]),
                               (6, "s009", CHART + ["Reason", "abcdef", "Note added successfully"])],
    "count and notice": [(0, "s001", LIST + ["Showing 3 results"]),
                         (2, "s001", LIST[:-1] + ["Showing 2 results", "Sam Poe cleared from worklist"])],
}


def test_notices_only_add_steps(tmp_path, monkeypatch):
    for k, (name, frames) in enumerate(SCENARIOS.items()):
        ev = trace(tmp_path / f"a{k}", frames)
        assert any(brief.NOTICE_MARK in e["what"] for e in ev), name
        with monkeypatch.context() as m:
            m.setattr(brief, "NOTICE", __import__("re").compile(r"(?!)"))
            off = trace(tmp_path / f"b{k}", frames)
        assert stripped(ev) == off, name


def test_no_notice_on_a_document_a_log_help_text_or_a_new_screens_numbered_line(tmp_path):
    letter = ["Determination Letter", "Dear member, we reviewed the request you sent to us on your behalf.",
              "Your request for prior authorization has been denied", "The reason for this decision is listed below.",
              "You may appeal this decision within sixty days of this letter.", "Sincerely, the review team"]
    cases = {
        "letter": [(0, "s001", LIST), (2, "s005", letter)],
        "history row": [(0, "s009", CHART), (2, "s009", CHART + ["Removed from worklist 01/02 by RN"])],
        "help text": [(0, "s009", CHART), (2, "s009", CHART + ["Notes that have been signed cannot be edited"])],
        "log of many": [(0, "s009", CHART), (2, "s009", CHART + ["Fax sent successfully to clinic", "Order sent "
                                                                  "successfully to supplier", "Note added successfully"])],
        "new screen, numbered": [(0, "s001", LIST), (2, "s030", ["Fax Log", "Sent successfully 3 pages", "Inbox"])],
    }
    for k, (name, frames) in enumerate(cases.items()):
        assert not any(brief.NOTICE_MARK in e["what"] for e in trace(tmp_path / str(k), frames)), name
    page = [(0, "s001", LIST), (2, "s030", ["Fax Confirmation", "Your fax was sent successfully to the supplier",
                                            "Back to worklist"])]
    assert any(brief.NOTICE_MARK in e["what"] for e in trace(tmp_path / "page", page))   # a confirmation page


def test_two_record_actions_are_two_notices(tmp_path):
    frames = [(0, "s001", LIST), (2, "s001", LIST + ["Jane Roe cleared from worklist"]), (4, "s001", LIST),
              (20, "s001", LIST + ["Sam Poe cleared from worklist"]), (22, "s001", LIST),
              (40, "s001", LIST + ["Note added successfully"]), (42, "s001", LIST),
              (60, "s001", LIST + ["Note added successfully"])]
    ev = trace(tmp_path, frames)
    assert sum(e["kind"] == "notice" for e in ev) == 4   # a second note added: the notice was gone, so it is new
    assert sum("cleared from" in e["what"] for e in ev) == 2


def test_draft_merges_a_clear_logged_twice_and_nothing_else():
    mark, row = brief.NOTICE_MARK, "'Showing # results' fell by 1: a row left the list"
    for steps_in in ([(0, "s001", "starts on s001"), (2, "s001", row), (2, "s001", f"{mark} '... cleared from ...'")],
                     [(0, "s001", "starts on s001"), (2, "s001", f"{mark} '... cleared from ...'"), (4, "s001", row)],
                     [(0, "s001", "starts on s001"), (2, "s009", f"opened s009; {mark} '... cleared from ...'"),
                      (4, "s009", row)]):
        d = dt.draft("S2_workflow_1", dt.parse(steps_md(steps_in))[2], "x")
        assert [e["why"] for e in d["evals"]] == [dt.ROW_STUB["why"]], steps_in
        assert len(d["golden"]) == len(steps_in) - 2, steps_in
    # a note added, then another record's row leaving: two actions, two stubs
    d = dt.draft("S2_workflow_1", dt.parse(steps_md([(0, "s001", "starts on s001"),
                                                     (2, "s001", f"{mark} '... added successfully'"),
                                                     (4, "s001", row)]))[2], "x")
    assert [e["why"] for e in d["evals"]] == [dt.NOTICE_STUB["why"], dt.ROW_STUB["why"]]


def test_a_notice_scrolled_into_view_is_page_text_one_that_appears_in_place_is_a_notice(tmp_path, monkeypatch):
    body = ["Request Summary", "Member plan details", "Ordering provider", "Requested service", "Clinical notes"]
    note = "Your request has been submitted"

    def boxed(texts, shift=0):
        return [(m, (40, 100 + 80 * k + shift, 600, 120 + 80 * k + shift)) for k, m in enumerate(texts)]
    for name, second, want in (
            ("scrolled", boxed(body, -200) + [(note, (40, 650, 600, 670))], False),   # the page moved up 200 px
            ("in place", boxed(body) + [(note, (40, 60, 600, 80))], True)):
        frames = {"f000": boxed(body), "f001": second}
        monkeypatch.setattr(brief, "_frame_lines", lambda root, video, prep, fr=frames: fr)
        root, v, info = project(tmp_path / name, [(0, "s009", body), (2, "s009", body)])
        ev = brief.transcript(root, v, values=NO_VALUES, info=info, prep=brief._prep())
        assert any(e["kind"] == "notice" for e in ev) is want, name


def test_a_second_record_action_after_a_screen_change_or_with_other_words_is_its_own_notice(tmp_path):
    two_clears = [(0, "s001", LIST), (4, "s009", CHART), (6, "s009", CHART + ["Jane Roe cleared from worklist"]),
                  (8, "s010", CHART[:2] + ["Pharmacy"]), (10, "s010", CHART[:2] + ["Pharmacy",
                                                                                  "Sam Poe cleared from worklist"])]
    # value steps quote their line as recorded, so count the notice steps
    assert sum(e["kind"] == "notice" and "cleared from" in e["what"] for e in trace(tmp_path / "a", two_clears)) == 2
    save_submit = [(0, "s009", CHART), (2, "s009", CHART + ["Request saved successfully"]), (4, "s009", CHART),
                   (6, "s009", CHART + ["Request submitted successfully"])]
    ev = trace(tmp_path / "b", save_submit)
    assert [e["what"].split("'")[1] for e in ev if e["kind"] == "notice"] == \
        ["Request saved successfully", "Request submitted successfully"]


def test_a_notice_never_takes_a_row_removal_stub_away():
    mark, row = brief.NOTICE_MARK, "'Showing # results' fell by 1: a row left the list"
    cases = [[(0, "s001", "starts on s001"), (2, "s001", f"{mark} '... cleared from ...'"), (4, "s001", row),
              (6, "s001", row)],
             [(0, "s001", "starts on s001"), (4, "s009", "opened s009"),
              (12, "s001", f"opened s001; {mark} '... cleared from ...'"), (12, "s001", row), (15, "s001", row)],
             [(0, "s001", "starts on s001"), (2, "s001", row), (2, "s001", f"{mark} '... cleared from ...'"),
              (4, "s001", row), (4, "s001", f"{mark} '... cleared from ...'")],
             # a clear's notice, then its count falling in the next frame twice (two lists): one row action, as plain
             [(0, "s001", "starts on s001"), (2, "s001", f"{mark} '... cleared from ...'"), (4, "s001", row),
              (4, "s001", row)]]
    for steps_in in cases:
        plain = [(t, s, w.split("; " + mark)[0]) for t, s, w in steps_in if not w.startswith(mark)]
        rows = lambda st: sum(e["why"] == dt.ROW_STUB["why"] for e in
                              dt.draft("S2_workflow_1", dt.parse(steps_md(st))[2], "x")["evals"])
        assert rows(steps_in) == rows(plain), steps_in


def test_the_notice_read_as_an_unlabelled_value_is_one_action():
    mark = brief.NOTICE_MARK
    for value in ("a field got free text (5 words)", "a field got a name or identifier (masked)"):
        key = brief.misread_key({"t": 4, "what": value})
        d = dt.draft("S2_workflow_1", dt.parse(steps_md([(0, "s009", "starts on s009"), (4, "s009", value),
                                                         (4, "s009", f"{mark} '... cleared from ...'" + brief.misread_mark("", key, 0))]))[2], "x")
        assert [e["why"] for e in d["evals"]] == [dt.NOTICE_STUB["why"]], value
        # a value the trace did not mark as the notice's words stays, even unlabelled and in the same frame
        d = dt.draft("S2_workflow_1", dt.parse(steps_md([(0, "s009", "starts on s009"), (4, "s009", value),
                                                         (4, "s009", f"{mark} '... cleared from ...'")]))[2], "x")
        assert len(d["golden"]) == 2, value
    # a labelled field typed in another frame stays
    d = dt.draft("S2_workflow_1", dt.parse(steps_md([(0, "s009", "starts on s009"),
                                                     (2, "s009", "Reason got free text (5 words)"),
                                                     (4, "s009", f"{mark} '... added successfully'")]))[2], "x")
    assert len(d["evals"]) == 2


def test_a_dated_log_and_a_new_screens_heading_are_no_notice(tmp_path):
    cases = {"dated log": [(0, "s009", CHART), (2, "s009", CHART + ["Fax sent successfully 01/02/2025",
                                                                   "Fax sent successfully 01/05/2025"])],
             "heading": [(0, "s001", LIST), (2, "s040", ["Equipment", "Date Removed From Service", "Serial"])]}
    for k, (name, frames) in enumerate(cases.items()):
        assert not any(brief.NOTICE_MARK in e["what"] for e in trace(tmp_path / str(k), frames)), name


def test_the_same_masked_notice_twice_is_two_actions_once_it_was_gone(tmp_path):
    shown = "<PD> cleared from worklist"
    for gap in (6, 28):
        frames = [(0, "s001", LIST), (2, "s001", LIST + [shown]), (4, "s001", LIST),
                  (2 + gap, "s001", LIST + [shown])]
        assert sum(e["kind"] == "notice" for e in trace(tmp_path / str(gap), frames)) == 2, gap
    held = [(0, "s001", LIST), (2, "s001", LIST + [shown]), (4, "s001", LIST + [shown]), (6, "s001", LIST + [shown])]
    assert sum(e["kind"] == "notice" for e in trace(tmp_path / "held", held)) == 1   # one toast on screen a while


def test_a_notice_that_nudges_the_page_a_few_px_is_a_notice(tmp_path, monkeypatch):
    body = ["Request Summary", "Member plan details", "Ordering provider", "Requested service", "Clinical notes"]
    boxed = lambda texts, shift=0: [(m, (40, 100 + 80 * k + shift, 600, 120 + 80 * k + shift)) for k, m in enumerate(texts)]
    frames = {"f000": boxed(body), "f001": boxed(body, 4) + [("Note added successfully", (40, 520, 600, 540))]}
    monkeypatch.setattr(brief, "_frame_lines", lambda root, video, prep: frames)
    root, v, info = project(tmp_path, [(0, "s009", body), (2, "s009", body)])
    assert any(e["kind"] == "notice" for e in brief.transcript(root, v, values=NO_VALUES, info=info, prep=brief._prep()))


def test_a_notice_flickering_or_still_held_on_return_is_one_action(tmp_path):
    shown = "<PD> cleared from worklist"
    # on screen 2-8 s, one OCR miss at 10 s, back at 12 s: within NOTICE_WINDOW of when it was last seen
    flicker = [(0, "s001", LIST)] + [(k, "s001", LIST + [shown]) for k in (2, 4, 6, 8)] + \
              [(10, "s001", LIST), (12, "s001", LIST + [shown])]
    assert sum(e["kind"] == "notice" for e in trace(tmp_path / "f", flicker)) == 1
    # a banner the list still held when left is still there on return: no second action
    held = [(0, "s001", LIST), (2, "s001", LIST + [shown]), (4, "s009", CHART), (14, "s001", LIST + [shown])]
    ev = trace(tmp_path / "h", held)
    assert sum(brief.NOTICE_MARK in e["what"] for e in ev) == 1, [e["what"] for e in ev]


def test_a_success_heading_on_a_new_screen_is_a_notice(tmp_path):
    ev = trace(tmp_path, [(0, "s001", LIST), (2, "s040", ["Note Added Successfully", "Patient Chart", "Orders"])])
    assert any(brief.NOTICE_MARK in e["what"] for e in ev)


def _off(tmp_path, frames, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(brief, "NOTICE", re.compile(r"(?!)"))
        return draft_of(trace(tmp_path / "off", frames))["step_by_step"]


def test_a_value_a_later_frame_updated_is_never_dropped(tmp_path, monkeypatch):
    # the notice's value re-read in the next frame, or a real fill typed into that field after it: kept, as without
    # notices (only a value step still as it was logged is the notice's)
    cases = [[(0, "s009", CHART), (2, "s009", CHART + ["Class Note added successfully"]),
              (3, "s009", CHART + ["Note added successfully"])],
             [(0, "s009", CHART), (4, "s009", CHART + ["Your request has been submitted successfully"]),
              (6, "s009", CHART + ["Your request has been submitted successfully",
                                   "patient reports mild pain since monday"])]]
    for k, frames in enumerate(cases):
        on = draft_of(trace(tmp_path / f"on{k}", frames), images=k == 1)["step_by_step"]
        assert all(x in on for x in _off(tmp_path / str(k), frames, monkeypatch)), k


def test_other_unlabelled_values_in_the_notices_second_stay():
    mark = brief.NOTICE_MARK
    vals = ["a field got free text (2 words)", "a field got the option or text 'abc'"]
    base = [(0, "s009", "starts on s009"), (4, "s009", vals[0]), (4, "s009", "a dialog or panel appeared 'Confirm'"),
            (4, "s009", vals[1])]
    gold = lambda note: len(dt.draft("S2_workflow_1", dt.parse(steps_md(base + [(4, "s009", note)]))[2], "x")["golden"])
    key = brief.misread_key({"t": 4, "what": vals[1]})
    assert gold(f"{mark} '... added successfully'" + brief.misread_mark("", key, 0)) == gold(f"{mark} '... added successfully'") - 1


def test_a_real_fill_the_notice_overwrote_in_place_is_kept(tmp_path, monkeypatch):
    frames = [(0, "s009", CHART + ["Reason"]), (2, "s009", CHART + ["Reason", "abc def"]),
              (4, "s009", CHART + ["Reason", "abc def", "Note added successfully"])]
    on = draft_of(trace(tmp_path / "on", frames))["step_by_step"]
    assert all(x in on for x in _off(tmp_path, frames, monkeypatch))


def test_of_two_value_steps_with_one_key_the_notices_is_dropped(tmp_path):
    frames = [(0, "s009", CHART), (4.0, "s009", CHART + ["lorem ipsum dolor sit"]),
              (4.2, "s009", CHART + ["lorem ipsum dolor sit", "File downloaded"]),
              (4.4, "s009", CHART + ["lorem ipsum dolor sit", "File downloaded", "Xq note added successfully"])]
    ev = trace(tmp_path, frames)
    kinds = [e["kind"] for e in ev if e["kind"] != "screen"]
    sbs = draft_of(ev)["step_by_step"]
    if kinds.count("value") == 2:   # both read as one key: the first (the real fill) stays before the download
        down = next(k for k, x in enumerate(sbs) if "download" in x.lower())
        assert any("enter" in x or "choose" in x for x in sbs[:down]), sbs


def test_the_same_banner_back_much_later_is_a_second_action(tmp_path):
    b = "Order saved successfully"
    ev = trace(tmp_path, [(0, "s001", LIST), (2, "s001", LIST + [b]), (4, "s009", CHART), (14, "s001", LIST + [b]),
                          (16, "s001", LIST), (46, "s001", LIST + [b])])
    assert any(e["t"] == 46 and brief.NOTICE_MARK in e["what"] for e in ev)


def test_notices_add_little_time_to_a_long_recording(tmp_path, monkeypatch):
    import time
    frames = [(0, "s009", CHART)] + [(2 + k, "s009", CHART + ["Note added successfully"]) for k in (0, 10, 20)]
    frames += [(40 + k, "s009", CHART + [f"row {k} item {j}" for j in range(20)] +
                [f"row {k - 1} item {j}" for j in range(20)]) for k in range(1200)]

    trace(tmp_path / "warm", frames)   # first notice imports the scanners once: not per-frame cost

    def took(tag):
        best = float("inf")
        for r in range(3):   # the fastest of three runs: a busy machine slows one run, not the algorithm
            t0 = time.perf_counter()
            trace(tmp_path / f"{tag}-{r}", frames)
            best = min(best, time.perf_counter() - t0)
        return best
    on = took("on")
    with monkeypatch.context() as m:
        m.setattr(brief, "NOTICE", re.compile(r"(?!)"))
        off = took("off")
    assert on / off < 6.0, (on, off)   # clean2.1's per-frame scan of every line ever seen took ~19x; CI runners reach ~3.3x


def test_a_value_updated_later_in_the_notices_own_frame_is_kept(tmp_path, monkeypatch):
    frames = [(0, "s009", CHART + ["Reason"]), (2, "s009", CHART + ["Reason", "Note added successfully", "03/04/2020"])]
    on = draft_of(trace(tmp_path / "on", frames))["step_by_step"]
    assert all(x in on for x in _off(tmp_path, frames, monkeypatch)), on


def test_the_dropped_value_is_the_one_before_its_notice_even_when_thinned(tmp_path, monkeypatch):
    frames = [(0, "s009", CHART), (4.0, "s009", CHART + ["Item cleared from worklist"]),
              (4.2, "s009", CHART + ["Item cleared from worklist", "File downloaded"]),
              (4.4, "s009", CHART + ["Item cleared from worklist", "File downloaded", "lorem ipsum dolor sit"])]
    ev = trace(tmp_path / "on", frames)
    with monkeypatch.context() as m:
        m.setattr(brief, "NOTICE", re.compile(r"(?!)"))
        off_ev = trace(tmp_path / "off", frames)
    for budget in (None, 3):
        a = ev if budget is None else brief.thin(ev, budget, True)
        b = off_ev if budget is None else brief.thin(off_ev, budget, True)
        on = draft_of(a)["step_by_step"]
        # the misread and the real fill render alike ("enter free text (4 words)"): the real one, after the download,
        # is the one that stays, thinned or not
        down = next(k for k, x in enumerate(on) if "download" in x)
        assert any("enter" in x for x in on[down + 1:]), (budget, on)


def test_a_mark_on_a_field_named_dash_still_drops_its_value():
    mark = brief.NOTICE_MARK
    value = "a field got free text (3 words)"
    key = brief.misread_key({"t": 4, "what": value})
    d = dt.draft("S2_workflow_1", dt.parse(steps_md([(0, "s009", "starts on s009"), (4, "s009", value),
                                                     (4, "s009", f"{mark} '... added successfully'" + brief.misread_mark("-", key, 0))]))[2], "x")
    assert [e["why"] for e in d["evals"]] == [dt.NOTICE_STUB["why"]]


def test_no_real_fill_is_lost_over_random_recordings(tmp_path, monkeypatch):
    import collections
    notes = ["Note added successfully", "Order saved successfully", "Item cleared from worklist"]
    vals = ["03/04/2020", "abc def", "lorem ipsum dolor sit amet", "12.50", "Reason", "Amount", "yes", "pending review now"]
    own = set(notes) | {brief.value_kind(n, n) for n in notes}
    rng = random.Random(3)
    for it in range(150):
        frames, t, cur = [], 0.0, list(CHART)
        for k in range(rng.randint(3, 9)):
            t += rng.choice([0.2, 0.3, 0.5, 1, 2])
            if rng.random() < 0.5 and len(cur) > len(CHART):
                cur.pop(rng.randrange(len(CHART), len(cur)))
            for _ in range(rng.randint(0, 2)):
                cur.insert(rng.randint(len(CHART), len(cur)), rng.choice(vals + notes))
            if rng.random() < 0.2:
                cur = list(CHART)
            frames.append((round(t, 1), "s009", list(cur)))
        on = trace(tmp_path / f"on{it}", frames)
        with monkeypatch.context() as m:
            m.setattr(brief, "NOTICE", re.compile(r"(?!)"))
            off = trace(tmp_path / f"off{it}", frames)
        for budget in (None, rng.randint(2, 6)):
            a, b = (on, off) if budget is None else (brief.thin(on, budget, True), brief.thin(off, budget, True))
            miss = collections.Counter(draft_of(b)["step_by_step"]) - collections.Counter(draft_of(a)["step_by_step"])
            assert not [x for x in miss if not any(o in x for o in own)], (frames, budget, miss)


def test_thinning_keeps_a_notices_own_value_so_an_earlier_fill_is_not_dropped(tmp_path, monkeypatch):
    frames = [(0, "s009", CHART), (4.0, "s009", CHART + ["lorem ipsum dolor sit"]),
              (4.2, "s009", CHART + ["lorem ipsum dolor sit", "File downloaded"]),
              (4.4, "s009", CHART + ["lorem ipsum dolor sit", "File downloaded", "Item cleared from worklist"]),
              (7, "s009", CHART + ["lorem ipsum dolor sit", "File downloaded", "Item cleared from worklist", "Notes"]),
              (9, "s010", ["Other screen", "x y z"])]
    on = trace(tmp_path / "on", frames)
    with monkeypatch.context() as m:
        m.setattr(brief, "NOTICE", re.compile(r"(?!)"))
        off = trace(tmp_path / "off", frames)
    for budget in (2, 3, 4):
        a, b = brief.thin(on, budget, True), brief.thin(off, budget, True)
        # every line thinning picks without notices is picked with them
        assert [e for e in a if e["kind"] != "notice" and e in b] == b, budget
        son, soff = draft_of(a)["step_by_step"], draft_of(b)["step_by_step"]
        down = next((k for k, x in enumerate(soff) if "download" in x), None)
        if down is not None and any("enter" in x for x in soff[:down]):   # the fill before the download stays
            dn = next(k for k, x in enumerate(son) if "download" in x)
            assert any("enter" in x for x in son[:dn]), (budget, soff, son)


def test_two_alike_values_in_one_field_and_frame_drop_only_the_notices(tmp_path, monkeypatch):
    """One frame logs the notice's line and a real fill in one field, rendering alike, with another field between them
    (no in-place merge): at every thinning budget the draft lacks at most the notice's own line, and only when the
    notices-off thinning kept that very step."""
    import collections
    lab = [("Alpha", (40, 100, 150, 120)), ("Beta", (40, 160, 150, 180)), ("Gamma", (40, 220, 150, 240))]
    ch = [(m, (40, 700 + 30 * j, 200, 720 + 30 * j)) for j, m in enumerate(CHART)]
    a1, a2, b, g = (160, 100, 400, 120), (410, 100, 650, 120), (160, 160, 400, 180), (160, 220, 400, 240)
    words = ["one two", "three four", "five six", "seven eight", "nine ten", "eleven twelve"]
    checked = 0
    for pre in range(3):
        for post in range(5):
            st, fs = {}, [ch + lab]
            snap = lambda: fs.append(ch + lab + [(m, bx) for bx, m in st.items()])
            st[a1] = "abc def"; snap()
            for k in range(pre):
                st[[b, g][k % 2]] = words[k]; snap()
            st[a1], st[b], st[a2] = "Chart note added successfully today", "yes", "lorem ipsum dolor sit amet"; snap()
            for k in range(post):
                st[[g, b][k % 2]] = words[(pre + k) % 6] + " x"; snap()
            st[(160, 300, 400, 320)] = "Tail line here"; snap()
            frames = [(float(k + 1), "s009", [m for m, _ in f]) for k, f in enumerate(fs)]
            boxes = {f"f{k:03d}": f for k, f in enumerate(fs)}
            monkeypatch.setattr(brief, "_frame_lines", lambda root, video, prep: boxes)
            on = trace(tmp_path / f"on{pre}{post}", frames)
            with monkeypatch.context() as m:
                m.setattr(brief, "NOTICE", re.compile(r"(?!)"))
                off = trace(tmp_path / f"off{pre}{post}", frames)
            nt = next((e["t"] for e in on if e["kind"] == "notice"), None)
            if nt is None:
                continue
            # the notice's own line is the first Alpha value of its frame: the step the draft may drop
            v_off = next(e for e in off if e["kind"] == "value" and e["control"] == "Alpha" and e["t"] == nt)
            for budget in range(1, len(on)):
                th, tho = brief.thin(on, budget, True), brief.thin(off, budget, True)
                miss = collections.Counter(draft_of(tho)["step_by_step"]) - collections.Counter(draft_of(th)["step_by_step"])
                assert sum(miss.values()) <= (1 if any(e is v_off for e in tho) else 0), (pre, post, budget, dict(miss))
                checked += 1
    assert checked > 50
