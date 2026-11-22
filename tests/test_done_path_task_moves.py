"""A VALIDITY-RED task is moved out on every DONE path, the last resume included; padding counts revisited and
ungraded views; a short task is
extended with the next recorded workflow, never with re-reads; a fill on a disabled control is a golden failure."""
from __future__ import annotations

import os
import json
import time

import pytest

from test_red_golden_parking import build_hold, parked
from test_validity_parking import B, V, _fresh_ws, _log

import holds  # noqa: E402  (another test put the hooks on sys.path)


# ---------------------------------------------------------------- 1. parking on the DONE path at the last resume

def _spend(r, max_resumes):
    """The audit's launcher file: minute 97 of 100, $8.60 of $9, resumes 0 of max_resumes."""
    (r / ".budget.json").write_text(json.dumps({"spent_usd": 8.6, "cap_usd": 9, "minutes": 97, "cap_min": 100,
                                                "resumes": 0, "max_resumes": max_resumes}))


def _two(tmp_path, max_resumes, extra=()):
    r = _fresh_ws(tmp_path, ["ta", "tb", *[i for i, _ in extra]])
    _log(r, ["ta", "tb", *[i for i, _ in extra]],
         [f"RED ta V2: the golden replay does not pass (step 3){V}"] + [line for _, line in extra],
         "check_tasks-20261114T120000Z-x.log")
    _spend(r, max_resumes)
    return r


def _shipped(r):
    return sorted(p.stem for p in (r / "clone" / "tasks").glob("*.json"))


@pytest.mark.parametrize("max_resumes", [0, 1])
def test_the_counted_task_hold_moves_a_validity_red_task_out_before_it_lets_done_through(tmp_path, monkeypatch,
                                                                                        max_resumes):
    """With max_resumes 0 the room never exists and never ends, so the counted-refusal hold itself moves the
    VALIDITY-RED task out before it lets DONE through."""
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    r = _two(tmp_path, max_resumes)
    texts = [build_hold.tasks_text(r) for _ in range(10)]
    assert _shipped(r) == ["tb"] and parked(r) == ["ta.red.json"], texts
    moved = [t for t in texts if "write State: DONE again" in t]
    assert len(moved) == 1 and "commit" in moved[0], texts      # one refusal to commit the move
    assert texts[-1] == ""                                       # then DONE goes through: never a trap


def test_bar_red_and_green_tasks_are_never_moved_on_the_done_path(tmp_path, monkeypatch):
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    r = _two(tmp_path, 0, extra=[("tc", f"RED tc V19: 14 counted actions, below 20{B}")])
    for _ in range(10):
        build_hold.tasks_text(r)
    assert _shipped(r) == ["tb", "tc"] and parked(r) == ["ta.red.json"]


def test_a_stale_check_never_moves_a_task_on_the_done_path(tmp_path, monkeypatch):
    from test_red_golden_parking import _commit
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    r = _two(tmp_path, 0)
    (r / "app.js").write_text("fixed")   # the app changed after the check: its RED no longer holds
    _commit(r)
    for _ in range(10):
        build_hold.tasks_text(r)
    assert _shipped(r) == ["ta", "tb"] and parked(r) == []


def test_a_done_already_written_at_the_last_resume_moves_the_red_task_at_the_stop(tmp_path):
    """done_stop: a DONE that reached STATUS.md by any route still never ships a VALIDITY-RED task."""
    r = _two(tmp_path, 0)
    (r / "STATUS.md").write_text("# Status\nState: DONE\nComplete: no\n")
    why = build_hold.done_stop(r)
    assert _shipped(r) == ["tb"] and parked(r) == ["ta.red.json"]
    assert why and "commit" in why
    assert "moved out" not in (build_hold.done_stop(r) or "")   # once per move


def test_after_the_close_out_a_done_write_still_moves_the_red_task(tmp_path, monkeypatch):
    """done_refusal lets every DONE through once the close-out was said; a VALIDITY RED found after it is moved first."""
    import stop_nudge
    monkeypatch.setattr(stop_nudge, "solo", lambda root: True)
    monkeypatch.setattr(build_hold, "closeout_given", lambda root: True)
    r = _two(tmp_path, 0)
    why = build_hold.done_refusal(r)
    assert _shipped(r) == ["tb"] and why and "write State: DONE again" in why
    assert build_hold.done_refusal(r) is None


from test_red_golden_parking import wg  # noqa: E402

# ---------------------------------------------------------------- 3. padding counts revisits and ungraded views

import check_tasks as ct  # noqa: E402

TABS = [{"click": "Open record"},   # 0 first visit, the next target is only there (d)
        {"click": "Tab A"},         # 1 first visit, no eval reads it, nothing done there
        {"click": "Tab B"},         # 2 the same
        {"click": "Tab A"},         # 3 a revisit
        {"click": "Tab C"},         # 4 first visit an eval reads (its view flag)
        {"click": "Note tab"},      # 5 first visit a later step works on
        {"fill": "Note", "text": "kept value"},   # 6 (c)
        {"click": "Save"}]          # 7 (a)
TAB_URLS = ["/home", "/r/1", "/r/1/a", "/r/1/b", "/r/1/a", "/r/1/c", "/r/1/n", "/r/1/n", "/r/1/n"]
TAB_EVALS = [{"type": "jmespath", "query": 'signals.viewed."/r/1/c"', "expected_value": True},
             {"type": "jmespath", "query": "notes[0].text", "expected_value": "kept value"}]


def _tab_walk(signal):
    page = "Tab A Tab B Tab C Note tab Save"
    info = [{"url": "http://h" + u, "text": "Open record" if u == "/home" else page} for u in TAB_URLS]
    view = (lambda r: [f"signals.viewed.{r}"]) if signal else (lambda r: [])
    deltas = [view("/r/1"), view("/r/1/a"), view("/r/1/b"), [], view("/r/1/c"), view("/r/1/n"), [], ["notes[0].text"]]
    return info, deltas


@pytest.mark.parametrize("signal", [True, False])
def test_tab_hopping_reads_are_padding_candidates_and_graded_or_worked_pages_are_not(signal):
    """Ungraded tab reads, repeats included, are padding for A15: neither a URL change nor (with the view signal)
    the first-visit flag clears such a step."""
    info, deltas = _tab_walk(signal)
    task = {"golden": TABS, "evals": TAB_EVALS}
    assert ct.padding_steps(task, info, deltas, {"notes": [{"text": "kept value"}]}) == [1, 2, 3]


def test_a_first_visit_on_the_way_to_a_saved_step_is_not_padding():
    golden = [{"click": "Orders"}, {"click": "Referrals"}, {"click": "Approve"}]
    info = [{"url": u, "text": "Orders Referrals Approve"} for u in ("/", "/orders", "/referrals", "/referrals")]
    deltas = [[], [], ["referrals[0].status"]]
    # Orders opens a page nothing reads or works on: a candidate; Referrals opens the page Approve saves on: kept
    assert ct.padding_steps({"golden": golden, "evals": []}, info, deltas, {}) == [0]


# ---------------------------------------------------------------- 4. a short task is extended with recorded work only

def _recorded(tmp_path, flows):
    """A project with workflow recordings {video: control steps} in work-list order (goals.json wf-* stubs)."""
    r = tmp_path / "proj"
    d = r / "clone" / "private" / "steps"
    d.mkdir(parents=True)
    for video, n in flows.items():
        lines = [f"# {video} (workflow recording)"] + [f"{k}. t={k}.0 · s00{k % 3} · Control {k} · changed" for k in
                                                      range(1, n + 1)] + [f"{n + 1}. t=99.0 · s001 · - · page settled"]
        (d / f"{video}.md").write_text("\n".join(lines) + "\n")
    (r / "clone" / "private" / "goals.json").write_text(json.dumps({f"wf-{v}": {} for v in flows}))
    return r


def _v19(root, n, wf):
    t = {"id": "t", "goal": "g", "start": "/", "max_steps": 400, "step_by_step": ["s"], "workflow": wf,
         "golden": [{"click": f"Control {k}"} for k in range(1, n + 1)],
         "evals": [{"type": "jmespath", "query": "a", "expected_value": 1}]}
    found, _ = ct.static_findings(root, [("t", t, None)])
    return [(f["verdict"], f["msg"]) for f in found if f["check"] == "V19"]


def test_a_task_shorter_than_its_recording_runs_the_whole_recording_first(tmp_path):
    root = _recorded(tmp_path, {"intake": 12, "determination": 10})
    (v, msg), = _v19(root, 9, "wf-intake")
    assert v == "WARN" and ct.red_class("V19", msg) is None   # length is a WARN row
    assert "12 recorded steps: run the whole of it" in msg and "wf-determination" in msg


def test_a_task_that_runs_its_whole_recording_is_carried_on_with_the_next_recorded_workflow(tmp_path):
    """The remedy carries the task on with the next recorded workflow, never with reads the recording does not show."""
    root = _recorded(tmp_path, {"intake": 9, "determination": 10})
    (v, msg), = _v19(root, 9, "wf-intake")
    assert v == "WARN" and ct.red_class("V19", msg) is None   # length is a WARN row
    assert "add the next recorded workflow, wf-determination, on the same record" in msg
    assert "reads the decision rests on" not in msg and "Never add re-reads" in msg


def test_a_whole_recording_with_nothing_recorded_after_it_is_a_warn(tmp_path):
    root = _recorded(tmp_path, {"intake": 9, "determination": 10})
    (v, msg), = _v19(root, 10, "wf-determination")
    assert v == "WARN" and "no recorded workflow follows it" in msg and "recorded lookups its decision rests on" in msg
    assert ct.check_length({"golden": [{"click": "x"}] * 10, "workflow": "wf-determination"},
                           ct.recorded_lengths(root)) == []


# ---------------------------------------------------------------- 5. a control that does not take the input fails the golden

class _Env:
    def start(self, *a):
        pass

    def state(self):
        return {}


def _walk(html, steps, monkeypatch):
    monkeypatch.setattr(wg, "open_path", lambda page, cfg, path: page.set_content(html))
    pw, browser = wg.open_browser()
    try:
        page = browser.new_page(viewport={"width": 800, "height": 400})
        return wg.walk(page, {"zoom": 1, "min_target_px": 16}, _Env(), {"id": "t"}, steps)
    finally:
        browser.close()
        pw.stop()


@pytest.mark.parametrize("html,step,want", [
    # enabled when found, disabled by its own click: Playwright's fill then times out
    ('<label>Note <input id=n onmousedown="this.disabled=true"></label>', {"fill": "Note", "text": "x"},
     "an agent cannot use it"),
    # a text box role on an element that takes no typed text: the step to write instead
    ('<div role=textbox aria-label="Note" style="width:200px;height:30px;border:1px solid">x</div>',
     {"fill": "Note", "text": "x"}, "fill the text input itself, by its own label, not its wrapper"),
    # the option the golden picks is disabled
    ('<select aria-label="Plan"><option>Basic</option><option disabled>Gold</option></select>',
     {"select": "Plan", "option": "Gold"}, "an agent cannot use it"),
])
def test_a_control_that_does_not_take_the_input_is_a_golden_failure_not_a_fault_of_the_check(html, step, want, monkeypatch):
    """A timeout inside do_step on a control that does not take the input is a golden failure, not a fault of the
    check (BAR, "run again"), so a task whose golden cannot be performed is parked."""
    res = _walk(html, [step], monkeypatch)
    assert not res["ok"] and not res.get("infra"), res
    assert want in res["failures"][0], res


def test_a_fault_inside_the_action_on_a_usable_field_stays_a_fault_of_the_check(monkeypatch):
    def crash(*a, **kw):
        raise RuntimeError("Target page, context or browser has been closed")
    monkeypatch.setattr(wg, "_act", crash)
    res = _walk("<label>Note <input></label>", [{"fill": "Note", "text": "x"}], monkeypatch)
    assert not res["ok"] and res.get("infra") and "RuntimeError" in res["failures"][0], res
