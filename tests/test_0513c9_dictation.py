"""task_rules.dictated_text (clean2.9): free text (20+ characters, 8+ words) the goal gives word for word and an eval
matches exactly is RED (BAR); a goal that describes the facts, a choice listed with all its options, a short subject
line and a short identifier are not. task_rules.hidden_text: a long typed exact string no one shows is RED."""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import test_check_scripts  # noqa: E402,F401  (puts the scripts dir on sys.path)
import check_tasks  # noqa: E402
import task_rules  # noqa: E402

NOTE = "Appeal filed because the denial cited missing records that were sent on time."


def _task(goal: str, evals: list, golden: list | None = None) -> dict:
    return {"id": "t-dict", "goal": goal, "start": "/", "max_steps": 40, "evals": evals,
            "golden": golden or [{"click": "Case A"}, {"fill": "Triage note", "text": NOTE}, {"click": "Save note"}]}


DICTATED = _task(f'Open case A and save the triage note "{NOTE}"',
                 [{"type": "jmespath", "query": "cases[?id=='A'].note | [0]", "expected_value": NOTE,
                   "description": "The saved triage note is the text given in the goal"}])


def test_dictated_note_is_red_and_names_no_value():
    out = task_rules.dictated_text(DICTATED)
    assert len(out) == 1 and "eval 0" in out[0] and NOTE.lower()[:20] not in out[0].lower()
    # the same text compared inside the query (== literal, expected_value true) is the same pattern
    eq = _task(DICTATED["goal"], [{"type": "jmespath", "query": f"cases[?id=='A'].note | [0] == '{NOTE}'",
                                   "expected_value": True}])
    assert len(task_rules.dictated_text(eq)) == 1


def test_described_note_with_content_checks_is_not_red():
    t = _task("Open case A and save a triage note that says why the appeal is filed: name the denial reason "
              "and when the records were sent.",
              [{"type": "jmespath", "query": "contains(lower(cases[?id=='A'].note | [0]), 'missing records')",
                "expected_value": True},
               {"type": "jmespath", "query": "contains(lower(cases[?id=='A'].note | [0]), 'on time')",
                "expected_value": True},
               {"type": "llm_judge", "rubric": "The triage note explains why the appeal is filed."}])
    assert task_rules.dictated_text(t) == []


def test_choice_listed_with_all_options_is_not_red():
    opt = "Request additional clinical documentation from the ordering provider"
    t = _task("Open case A and set the next step to one of: Close the case without further action, "
              f"{opt}, Escalate to the medical director for review.",
              [{"type": "jmespath", "query": "cases[?id=='A'].next_step | [0]", "expected_value": opt}],
              [{"click": "Case A"}, {"select": "Next step", "option": opt}, {"click": "Save"}])
    assert len(opt) >= 20 and task_rules.dictated_text(t) == []
    # the same long option dictated without being a golden choice is RED
    t["golden"] = [{"click": "Case A"}, {"fill": "Next step", "text": opt}, {"click": "Save"}]
    assert len(task_rules.dictated_text(t)) == 1


def test_short_subject_line_is_not_red_and_a_long_note_is():
    subject = "Appeal filed for missing records"                            # 5 words, 32 characters
    note = "Appeal filed because the denial cited missing records that were sent on time"   # 13 words
    for text, n in ((subject, 0), (subject + " today", 0), (note, 1)):
        assert len(text) >= 20
        t = _task(f'Open case A and save a note with the text "{text}"',
                  [{"type": "jmespath", "query": "cases[?id=='A'].note | [0]", "expected_value": text}],
                  [{"click": "Case A"}, {"fill": "Note", "text": text}, {"click": "Save note"}])
        assert len(task_rules.dictated_text(t)) == n, (len(text.split()), n)
    t.pop("id")                                                             # no id: no KeyError
    assert task_rules.dictated_text(t)[0].startswith("?: ")


def test_short_identifier_is_not_red():
    t = _task("Open claim CLM 2041 77 and mark it reviewed",
              [{"type": "jmespath", "query": "claims[?reviewed].id", "expected_value": ["CLM 2041 77"]}])
    assert task_rules.dictated_text(t) == []


def test_rule_findings_reports_it_as_advice(tmp_path):
    """0.53.2 (RED_RULES_AUDIT): dictated text guards no scored column, so it is a WARN that never holds DONE."""
    rows = check_tasks.rule_findings(tmp_path, [DICTATED], None, {}, full=False)
    hit = [r for r in rows if "word for word" in r["msg"]]
    assert [r["verdict"] for r in hit] == ["WARN"]


# ---------------------------------------------------------------- E8a: a long exact string no one shows
NOTE10 = "Appeal filed because the payer cited missing records sent on time"   # 11 words
HIDDEN = _task("Open case A and save a triage note that says why the appeal is filed.",
               [{"type": "jmespath", "query": "cases[?id=='A'].note | [0]", "expected_value": NOTE10}],
               [{"click": "Case A"}, {"fill": "Triage note", "text": NOTE10}, {"click": "Save note"}])
STATE = {"cases": [{"id": "A", "reason": "missing records", "note": ""}]}
SCREENS = ["case list", "case A detail"]


def test_long_exact_note_in_neither_goal_nor_state_nor_screens_is_red():
    out = task_rules.hidden_text(HIDDEN, STATE, SCREENS)
    assert len(out) == 1 and "'Triage note'" in out[0] and NOTE10.lower()[:20] not in out[0].lower()
    assert task_rules.hidden_text(HIDDEN, None, SCREENS) == []               # no reset state: not checked


def test_short_phrases_readable_values_and_other_fields_are_not_hidden():
    five = _task(HIDDEN["goal"], [{"type": "jmespath", "query": "contains(lower(cases[?id=='A'].note | [0]), "
                                   "'records were sent on time')", "expected_value": True}],
                 [{"click": "Case A"}, {"fill": "Triage note", "text": "The records were sent on time"}])
    assert task_rules.hidden_text(five, STATE, SCREENS) == []               # a 5-word key phrase
    assert task_rules.hidden_text(HIDDEN, {"cases": [{"id": "A", "summary": NOTE10}]}, SCREENS) == []   # in state
    assert task_rules.hidden_text(HIDDEN, STATE, ["", NOTE10]) == []        # on a screen before the fill step
    assert task_rules.hidden_text(DICTATED, STATE, SCREENS) == []           # in the goal: dictated_text's case
    # an app-built filename read on the attachments, which the note only happens to list
    fname = "Referral packet for the member signed by the ordering provider.pdf"
    other = _task(HIDDEN["goal"], [{"type": "jmespath", "query": "faxes[-1].attachments[0].name",
                                    "expected_value": fname}],
                  [{"click": "Case A"}, {"fill": "Cover note", "text": f"Sent {fname} today"}, {"click": "Send"}])
    assert task_rules.hidden_text(other, STATE, SCREENS) == []


def test_rule_findings_reports_hidden_text_red_with_screens_and_warn_without(tmp_path):
    def rows(walks):
        got = check_tasks.rule_findings(tmp_path, [HIDDEN], STATE, {}, full=False, walks=walks)
        return [r for r in got if "writes its own words" in r["msg"]]
    red = rows({HIDDEN["id"]: {"start": STATE, "texts": SCREENS}})
    assert [r["verdict"] for r in red] == ["RED"]
    assert check_tasks.red_class(red[0]["check"], red[0]["msg"]) == check_tasks.BAR
    assert [r["verdict"] for r in rows(None)] == ["WARN"]                   # no screens (--quick): WARN, never RED
