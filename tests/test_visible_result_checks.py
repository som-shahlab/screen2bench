"""Task checks, each fired on the defect it targets and quiet on the fixed case: visible result (a Send that only
enables a button or empties a field), hidden_choices fix text, evals stricter than the goal, unasked fields, frame
citations, the record-entry rule and dead recorded controls."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bench-clone" / "skills" / "verify-benchmark" / "scripts"))

import agent_view  # noqa: E402
import task_rules  # noqa: E402  (the task-writing rules)
import dead_controls  # noqa: E402

CFG = {"viewport": [1280, 720], "zoom": 1.0, "min_target_px": 16}


@pytest.fixture(scope="module")
def browser():
    pw_api = pytest.importorskip("playwright.sync_api")
    with pw_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _page(browser, html):
    pg = browser.new_context(viewport={"width": 1280, "height": 720}).new_page()
    pg.set_content(html)
    return pg


# ------------------------------------------------------------------ 1. visible result
# a Send that only enables the next button, or a submit that only empties the note box (into a triage log the evals
# read), shows no result. A confirmation line is a result.
SEND = ("<h1>Order</h1><textarea id=n aria-label=Note></textarea><button id=s onclick=\"{on_send}\">Send</button>"
        "<button id=x disabled>Download</button><p id=m></p>")


@pytest.mark.parametrize("on_send,n", [
    ("x.disabled=false", 1),                                    # only the next button turns enabled
    ("n.value=''", 1),                                          # only the note box empties
    ("n.value='';x.disabled=false;m.innerText='Sent to queue'", 0),  # a confirmation is shown
], ids=["button-enabled", "input-emptied", "confirmation"])
def test_a_send_whose_only_change_is_a_flag_or_a_field_value_is_red(browser, on_send, n):
    pg = _page(browser, SEND.format(on_send=on_send))
    task = {"id": "t", "golden": [{"fill": "Note", "text": "done"}, {"click": "Send", "role": "button"}],
            "evals": [{"type": "jmespath", "query": "length(triage_log)", "expected_value": 1}]}
    av = agent_view.AgentView(task, CFG)
    av.observe(pg, 0)
    pg.fill("#n", "done")
    av.observe(pg, 1)
    pg.click("#s")
    av.observe(pg, 2)
    # the state change sits in a log-like key the evals read: it counts
    red = av.problems({"triage_log": []}, [{"triage_log": []}, {"triage_log": [{"note": "done"}]}])
    assert sum("identical to one before" in r for r in red) == n, red
    pg.context.close()


def test_a_log_key_counts_as_state_only_when_an_eval_reads_it():
    assert agent_view._changed({"triage_log": []}, {"triage_log": [1]}) == []
    assert agent_view._changed({"triage_log": []}, {"triage_log": [1]}, queries="length(triage_log)") == [("triage_log",)]
    assert agent_view._changed({"auditLog": []}, {"auditLog": [1]}, queries="length(triage_log)") == []


# ------------------------------------------------------------------ 2. hidden_choices fix text
def test_hidden_choices_fix_line_names_the_recorded_list_never_a_goal_list():
    line, = task_rules.hidden_choices({"id": "t", "goal": "Route the claim.",
                                        "golden": [{"select": "Disposition", "option": "Appeal"}]})
    assert "listbox.js" not in line and "never list the options in the goal" in line and "as the recording does" in line


# ------------------------------------------------------------------ 3. evals stricter than the goal


NOTE = {"id": "t", "golden": [{"fill": "Subject", "text": "Wheelchair faxed"},
                              {"fill": "Note text", "text": "Wheelchair faxed to supplier"}],
        "evals": [{"type": "jmespath", "query": "contains(lower(notes[-1].subject), 'wheelchair faxed')",
                   "expected_value": True}]}


@pytest.mark.parametrize("goal,texts,n", [
    ("Write a note saying: wheelchair faxed to supplier.", None, 1),          # subject never asked for
    ("Write a note with subject 'Wheelchair faxed' and say it was sent.", None, 0),  # the goal names the field
])
def test_an_eval_on_a_field_the_goal_never_asks_for_is_red(goal, texts, n):
    assert len(task_rules.unasked_fields({**NOTE, "goal": goal}, texts)) == n


def test_a_form_field_read_off_a_screen_is_not_unasked():
    task = {"id": "t", "goal": "Submit the request for this patient.",
            "golden": [{"click": "Open"}, {"fill": "Member ID", "text": "MB-55021"}],
            "evals": [{"type": "jmespath", "query": "req.member", "expected_value": "MB-55021"}]}
    assert len(task_rules.unasked_fields(task)) == 1                       # no walk: unknown
    assert task_rules.unasked_fields(task, ["list", "Member MB-55021"]) == []  # shown before its step: a lookup
    # a select whose option the goal states is asked, even when another field types the same word
    sel = {"id": "t", "goal": "File a clinical note.", "golden": [{"select": "Category", "option": "Clinical"},
                                                                {"fill": "Note", "text": "Clinical review done"}],
           "evals": [{"type": "jmespath", "query": "n.cat", "expected_value": "Clinical"}]}
    assert task_rules.unasked_fields(sel) == []


# ------------------------------------------------------------------ 5. K1 frame citations
FRAMES = {"S1_t00100": "Claim 4471 Denied CO-50 Amount $1,078.81 01/15/2026\tRx_Order_4471_2026-01-15.pdf",
          "S1_t00200": "", "S1_t00300": "Fax 555-0199"}


@pytest.mark.parametrize("task,n_red,n_warn", [
    ({"expected_answer": "CO-50", "answer_frame": "S1_t00100"}, 0, 0),
    ({"expected_answer": "co-50", "answer_frame": "frame S1_t00100.jpg"}, 0, 0),         # case, "frame ... .jpg"
    ({"expected_answer": "1078.81", "answer_frame": "S1_t00100"}, 0, 0),                # money punctuation folded
    ({"expected_answer": "2026-01-15", "answer_frame": "S1_t00100"}, 0, 0),             # date format folded
    ({"expected_answer": "CO-97", "answer_frame": "S1_t00100"}, 1, 0),                  # contradicts the frame
    ({"expected_answer": "CO-50"}, 0, 1),                                               # no citation
    ({"expected_answer": "CO-50", "answer_frame": "S9_t1"}, 0, 1),                      # unknown frame
    ({"expected_answer": "CO-50", "answer_frame": "S1_t00200"}, 0, 1),                  # frame without OCR text
    ({"evals": [{"type": "llm_judge", "rubric": "The note cites claim 4471 and CO-50.", "frame": "S1_t00100"}]}, 0, 0),
    ({"evals": [{"type": "llm_judge", "rubric": "The note cites claim 9999.", "frame": "S1_t00100"}]}, 1, 0),
    ({"evals": [{"type": "llm_judge", "rubric": "The note is polite."}]}, 0, 1),
])
def test_answer_keys_and_rubrics_cite_a_frame_that_shows_their_values(task, n_red, n_warn):
    red, warn = task_rules.frame_citations({"id": "t", "evals": [], **task}, FRAMES)
    assert (len(red), len(warn)) == (n_red, n_warn), (red, warn)
    assert task_rules.frame_citations({"id": "t", "evals": [], **task}, {}) == ([], [])  # no recordings


@pytest.mark.parametrize("answer,n_red,n_warn", [
    ("CLM-7302", 0, 0),                        # a surrogate claim id: its recorded form is on the frame
    ("2026-03-02", 0, 0),                      # a shifted date: shifted back, the frame shows it (01/15/2026)
    ("March 2, 2026", 0, 0),                   # the same date written out
    ("The claim CLM-7302 was denied on 2026-03-02 with code CO-50.", 0, 0),   # a sentence: each value mapped back
    ("MBR-5551", 0, 1),                        # in the task's own record, in no frame (a seed-only value): WARN
    ("MBR-6662", 1, 0),                        # only in another record than the one the goal names: wrong record
    ("CLM-9999", 1, 0),                        # neither in a frame nor in the data: a contradicting key stays RED
    ("2026-03-09", 1, 0),                      # a date no frame and no record holds
    # a surrogate joined by "_" and a shifted date
    # inside a file name map back; a short answer with words around its value is checked on the value
    ("Rx_Order_CLM-7302_2026-03-02.pdf", 0, 0),
    ("Rx_Order_CLM-7302_2026-03-02.pdf (downloaded)", 0, 0),
    ("555-0199", 0, 1),                        # another frame shows it: a WARN naming that frame
    ("March 9, 2026", 1, 0),                   # a date written out stays one value: its year alone grounds anywhere
])
def test_frame_citations_map_surrogates_and_shifted_dates_back(tmp_path, answer, n_red, n_warn):
    """The seed holds surrogates and shifted dates, the frames the recorded originals: a cited seed value maps back to
    its frame instead of reading RED."""
    priv = tmp_path / "clone" / "private"
    priv.mkdir(parents=True)
    (priv / "surrogates-records.json").write_text(json.dumps({"maps": {"id": {"4471": "CLM-7302"}},
                                                              "dates": [[0, "dos", "01/15/2026", "2026-03-02"]]}))
    (priv / "date_shift.json").write_text(json.dumps({"days": 30}))
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "claims.json").write_text(json.dumps([{"claim": "CLM-7302", "member": "MBR-5551"},
                                                                {"claim": "CLM-8813", "member": "MBR-6662"}]))
    forms, data = task_rules.recorded_forms(tmp_path), task_rules.data_text(tmp_path)
    records = task_rules.data_records(tmp_path)
    task = {"id": "t", "evals": [], "goal": "Look up claim CLM-7302.", "expected_answer": answer,
            "answer_frame": "S1_t00100"}
    red, warn = task_rules.frame_citations(task, FRAMES, forms, data, records)
    if answer.startswith("MBR"):  # no record determinable (a goal naming none): a seed value is a WARN, never RED
        nr, nw = task_rules.frame_citations({**task, "goal": "Look up the claim."}, FRAMES, forms, data, records)
        assert (len(nr), len(nw)) == (0, 1), (nr, nw)
    assert (len(red), len(warn)) == (n_red, n_warn), (red, warn)
    hint = "frame(s) S1_t00300 show it: cite one of them" if answer == "555-0199" else "no frame shows it"
    assert all(hint in r for r in red + warn if "does not show" in r), (red, warn)


# ------------------------------------------------------------------ 4. record entry
def _frames(tmp_path, words):
    d = tmp_path / "clone" / "frames" / "S1"
    d.mkdir(parents=True)
    (tmp_path / "clone" / "config.json").write_text("{}")
    (d / "ocr_words.json").write_text(json.dumps({"version": 1, "frames": {"S1_t0": words}}))
    return tmp_path


def test_row_entry_reads_the_recording(tmp_path):
    per_row = _frames(tmp_path / "a", [["Open", 10, y, 40, y + 10] for y in (100, 130, 160)])
    toolbar = _frames(tmp_path / "b", [["Open", 10, 50, 40, 60], ["Smith", 10, 100, 40, 110]])
    absent = _frames(tmp_path / "c", [["Smith", 10, 100, 40, 110]])
    assert agent_view._row_entry("Open", per_row) == "row"
    # no frame shows the label (an icon-only control, an OCR misread): no proof of absence, a WARN not a RED
    assert agent_view._row_entry("Open", absent) == "absent"
    assert not agent_view._row_entry("Open", toolbar)  # the original's own toolbar control: fidelity, quiet
    assert not agent_view._row_entry("Open", tmp_path / "none")  # no recordings: no RED


LIST = ("<table><tbody>{rows}</tbody></table><button onclick=\"location.hash='#/rec'\">Open</button>")


@pytest.mark.parametrize("row,n", [
    ("<tr><td>Pat {k}</td></tr>", 1),                                          # only a button outside the rows
    ("<tr style='cursor:pointer' onclick=''><td>Pat {k}</td></tr>", 0),       # a clickable row counts
    ("<tr><td><a href='#/r{k}'>Pat {k}</a></td></tr>", 0),                     # an in-row link counts
], ids=["outside-rows", "clickable-row", "row-link"])
def test_a_record_opened_only_from_outside_its_rows_is_red(browser, tmp_path, monkeypatch, row, n):
    monkeypatch.setattr(agent_view, "_row_entry", lambda label, root=None: True)
    pg = _page(browser, "")
    pg.goto("about:blank")
    pg.set_content(LIST.format(rows="".join(row.format(k=k) for k in range(5))))
    task = {"id": "t", "golden": [{"click": "Open", "role": "button"}]}
    av = agent_view.AgentView(task, CFG)
    av.observe(pg, 0)
    av.urls[0], av.urls[1] = "http://x/#/list", "http://x/patient/P1/chart"  # set_content pages have no route
    assert len(av._entries()) == n
    pg.context.close()


@pytest.mark.parametrize("seen,n_red,n_warn", [("row", 1, 0), ("absent", 0, 1)])
def test_record_entry_is_red_only_where_a_frame_shows_the_control_in_its_rows(browser, monkeypatch, seen, n_red, n_warn):
    """A label no frame shows is a WARN (an icon-only recorded control reads as absent); RED needs the rows."""
    monkeypatch.setattr(agent_view, "_row_entry", lambda label, root=None: seen)
    pg = _page(browser, "")
    pg.goto("about:blank")
    pg.set_content(LIST.format(rows="".join(f"<tr><td>Pat {k}</td></tr>" for k in range(5))))
    av = agent_view.AgentView({"id": "t", "golden": [{"click": "Open", "role": "button"}]}, CFG)
    av.observe(pg, 0)
    av.urls[0], av.urls[1] = "http://x/#/list", "http://x/patient/P1/chart"
    assert (len(av._entries()), len(av.warns)) == (n_red, n_warn), av.warns
    pg.context.close()


DEAD = ("<style>.sel{{background:#ddf}}</style><table><tbody>{rows}</tbody></table>"
        "<button onclick=\"location.hash='#/rec'\">Open</button><div id=panel></div>{js}")


@pytest.mark.parametrize("cell,js,n", [
    ("<span class='pt-link' style='color:#1a5fb4'>Pat {k}</span>", "", 1),                 # looks like a link, opens nothing
    ("<span style='text-decoration:underline'>Pat {k}</span>",                              # a row click only selects
     "<script>document.querySelectorAll('tr').forEach(r => r.addEventListener('click', () => r.className = 'sel'))"
     "</script>", 1),
    ("<span class='pt-link' style='color:#1a5fb4'>Pat {k}</span>",                          # a handler that opens
     "<script>document.querySelectorAll('.pt-link').forEach(c => c.addEventListener('click', () => "
     "document.getElementById('panel').textContent = 'Record ' + c.textContent))</script>", 0),
    ("<a href='#/r{k}'>Pat {k}</a>", "", 0),                                                # a real link
    ("<span>Pat {k}</span>", "", 0),                                                        # plain text
    ("<span style='color:#1a5fb4;background:#e0ecff'>Pending {k}</span>", "", 0),           # a filled status chip
    ("<span style='color:#1a5fb4'>Pending {k}</span>",                                      # blue status text
     "<script>document.querySelectorAll('tr').forEach(r => r.addEventListener('click', () => r.className = 'sel'))"
     "</script>", 0),
], ids=["link-class-dead", "underline-selects-only", "handler-opens", "anchor", "plain", "status-chip", "blue-status"])
def test_a_link_styled_row_cell_that_opens_nothing_is_red(browser, cell, js, n):
    """A name cell with a link class and link colour but no handler opens nothing, nor does a row click that only
    selects: either is RED."""
    pg = _page(browser, "")
    pg.goto("about:blank")
    pg.set_content(DEAD.format(rows="".join(f"<tr><td>{cell.format(k=k)}</td><td>2026</td></tr>" for k in range(5)),
                               js=js))
    av = agent_view.AgentView({"id": "t", "golden": [{"click": "Open", "role": "button"}]}, CFG)
    av.observe(pg, 0)
    assert len(av.links) == n, av.links
    pg.context.close()


def test_a_clickable_row_that_only_selects_does_not_count_as_a_way_in(browser, monkeypatch):
    """A row click that only selects the patient, while a button under the list opens the chart, is no way in."""
    monkeypatch.setattr(agent_view, "_row_entry", lambda label, root=None: True)
    rows = "".join(f"<tr style='cursor:pointer' onclick=\"this.style.background='#ddf'\"><td>Pat {k}</td></tr>"
                   for k in range(5))
    pg = _page(browser, LIST.format(rows=rows))
    task = {"id": "t", "golden": [{"click": "Pat 2"}, {"click": "Open", "role": "button"}]}
    av = agent_view.AgentView(task, CFG)
    av.observe(pg, 0)
    pg.get_by_text("Pat 2").click()
    av.observe(pg, 1)
    av.urls.update({0: "http://x/#/list", 1: "http://x/#/list", 2: "http://x/patient/P2/chart"})
    assert len(av._entries()) == 1
    pg.context.close()


# ------------------------------------------------------------------ 6. D1 dead recorded controls
def test_a_silent_recorded_control_is_red_and_an_unrecorded_one_warns():
    rows = [{"route": "/w", "state": "clean", "control": "Refresh", "label": "SILENT"},
            {"route": "/w", "state": "clean", "control": "Sparkle", "label": "SILENT"},
            {"route": "/w", "state": "dialog", "control": "Fax > Send", "label": "SILENT"},
            {"route": "/w", "state": "clean", "control": "Open", "label": "ANSWERED"}]
    ocr = "worklist refresh open\nfax send cancel"
    red, warn = dead_controls.judge(rows, ocr)
    assert len(red) == 2 and len(warn) == 1
    red2, warn2 = dead_controls.judge(rows, "")
    assert red2 == [] and len(warn2) == 3  # no recordings: every SILENT control is WARN
