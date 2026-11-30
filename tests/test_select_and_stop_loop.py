"""A native <select> option is picked without submitting its form, and the stop loop never stalls: a stale finish
line, a Next that rotates between two items the builder cannot move, tasks ranked below the screens."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent / "bench-clone"
sys.path.insert(0, str(PLUGIN / "skills" / "validate-benchmark" / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "clone-from-videos" / "scripts"))
sys.path.insert(0, str(PLUGIN / "hooks"))

import holds  # noqa: E402
import scoreboard as sb  # noqa: E402

CFG = {"zoom": 1, "min_target_px": 16, "viewport": [1280, 720]}


# ---------------------------------------------------------------- the walk picks options the way an agent's browser does
@pytest.fixture(scope="module")
def browser():
    pw_api = pytest.importorskip("playwright.sync_api")
    pw = pw_api.sync_playwright().start()
    b = pw.chromium.launch()
    yield b
    b.close()
    pw.stop()


@pytest.fixture
def page(browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 720})
    p = ctx.new_page()
    p._inflight = 0
    yield p
    ctx.close()


def load(page, body: str):
    page.set_content(f"<html><body>{body}<script>window.sent = 0;</script></body></html>")


FORM = ('<form id="f" onsubmit="event.preventDefault(); window.sent++; this.remove()" '
        'onkeydown="if (event.key === \'Enter\') { event.preventDefault(); window.sent++; this.remove(); }">'
        '<label for="c">Category</label><select id="c"><option value="">-</option><option>Billing</option>'
        '<option>Referral</option></select><button type="submit">Save</button></form>'
        '<form id="g"><button type="button">Save</button></form>')


def test_a_native_select_never_submits_the_form_around_it(page):
    """Picking an option submits nothing (no Enter), so the form stays open and its next click meets two Saves."""
    import walk_golden
    load(page, FORM)
    r = walk_golden.do_step(page, {"select": "Category", "option": "Referral"}, CFG)
    assert r["ok"] and r.get("native"), r
    assert page.evaluate("window.sent") == 0 and page.locator("#c").input_value() == "Referral"
    r = walk_golden.do_step(page, {"click": "Save"}, CFG)
    assert not r["ok"] and "ambiguous: 2 visible matches" in r["error"], r


def test_an_action_list_that_resets_on_change_passes_as_in_the_scorer(page):
    """The choice is never read back; a list that acts and resets is a pass."""
    import walk_golden
    load(page, '<label for="a">Actions</label><select id="a" onchange="window.sent++; this.value = \'\'">'
               '<option value="">-</option><option>Archive</option></select>')
    r = walk_golden.do_step(page, {"select": "Actions", "option": "Archive"}, CFG)
    assert r["ok"], r
    assert page.evaluate("window.sent") == 1


# ---------------------------------------------------------------- the stop loop
def test_the_finish_point_is_the_real_rule():
    sp = {"cost_usd": 5.0, "cap_usd": 11.0, "minutes": 50.0, "cap_min": 100.0, "max_resumes": 5}
    txt = holds.finish_point(sp)
    assert "80%" not in txt and "$10.00 spent" in txt and "minute 90" in txt and "last resume" in txt
    at = lambda c, m: holds.run_out({"cost_usd": c, "cap_usd": 11.0, "minutes": m})  # noqa: E731 - rate 0.1/min kept
    assert at(10.01, 100.1) and not at(9.9, 99.0)


def test_no_plugin_text_states_the_old_80_percent_close_out():
    for p in [PLUGIN / "skills" / "clone-from-videos" / "SKILL.md",
              PLUGIN / "skills" / "clone-from-videos" / "scripts" / "scoreboard.py",
              PLUGIN / "hooks" / "build_hold.py"]:
        assert "FINISH NOW at 80%" not in p.read_text() and "(80% of its cap)" not in p.read_text(), p


def test_the_stop_text_no_longer_offers_a_done_the_guard_refuses():
    assert "If nothing you can close is left, write State: DONE" not in (PLUGIN / "hooks" / "build_hold.py").read_text()


def _rk(*names):
    return [("k", True, n, 0.0, f"Next: {n}") for n in names]


def test_next_skips_every_worn_item(monkeypatch):
    """Next passes over items it has named 3+ times with no gain, rather than alternating between two of them."""
    monkeypatch.setattr(sb, "_ranked", lambda d: _rk("a", "b", "c"))
    hist = [["a", 0.0], ["b", 0.0], ["a", 0.0], ["b", 0.0], ["a", 0.0], ["b", 0.0]]
    assert sb.next_pick({"next_hist": hist, "rows": []})[0] == "c"
    assert sb.next_pick({"next_hist": [["a", 0.0]] * 3, "rows": []})[0] == "b"
    assert sb.next_pick({"next_hist": [["a", 0.0]] * 2, "rows": []})[0] == "a"


def test_tasks_rank_before_unreached_screens_once_due(tmp_path):
    from test_scoreboard import mkproj
    r = mkproj(tmp_path)
    d = sb.collect(r)
    d.update(tasks_due=True, task_info="the last task check on this build is RED (2 problem(s)): fix them",
             verify_due=True)
    rk = sb._ranked(d)
    kinds = [c[0] for c in rk]
    unbuilt = {r["sid"] for r in d["rows"] if r["reach"] == "-"}   # a screen with no code still leads
    later = [i for i, c in enumerate(rk) if c[0] in ("target", "critics", "struct") or (c[0] == "reach"
                                                                                        and c[2] not in unbuilt)]
    assert kinds.index("tasks") < min(later or [len(kinds)])
    assert "verify" in kinds
    d.update(tasks_due=False)
    assert "tasks" in [c[0] for c in sb._ranked(d)] and "verify" not in [c[0] for c in sb._ranked(d)]


STALE = "the last task check tested an older build (x changed since): restart"
NOT_RUN = "the task check has not run on these tasks: run it"
RED1 = "the last task check on this build is RED (1 problem(s)): fix them"


@pytest.mark.parametrize("info,due,last_red,where", [
    (STALE, False, False, None), (STALE, True, False, None),     # stale after GREEN: the DONE gate re-runs it
    (STALE, False, True, "tail"), (STALE, True, True, 0),        # RED, then screen commits made it stale
    (NOT_RUN, False, False, None), (NOT_RUN, True, False, "after-workflow"),
    (RED1, False, True, "tail"), (RED1, True, True, 0),          # screens first until tasks are due
], ids=["stale-green", "stale-green-due", "stale-red", "stale-red-due", "not-run", "not-run-due", "red", "red-due"])
def test_the_task_check_item_leads_on_red_follows_the_workflows_when_never_run_and_never_follows_each_commit(
        tmp_path, info, due, last_red, where):
    """Every screen commit makes the last task check stale; that alone never outranks the screen loop."""
    from test_scoreboard import mkproj
    d = sb.collect(mkproj(tmp_path))
    d.update(tasks_due=due, task_info=info, last_red=last_red, verify_due=False)
    work = [c for c in sb._ranked(d) if c[0] in ("tasks", "workflow", "task2")]
    kinds = [c[0] for c in work]
    if where is None:
        assert "tasks" not in kinds
    elif where == 0:   # "workflow has no task" items rank ahead of the RED task check
        k0 = next(i for i, k in enumerate(kinds) if k != "workflow")
        assert kinds[k0] == "tasks" and ("last check was RED" in work[k0][4]) is (info == STALE)
    elif where == "tail":
        wf = {r["sid"] for r in d["rows"] if r["wf"]}
        rk = [(c[0], c[2].split(":")[0]) for c in sb._ranked(d)]
        i = [k for k, _ in rk].index("tasks")
        assert all(k != "workflow" and not (k == "reach" and sid in wf) for k, sid in rk[i:])
    else:
        assert "tasks" in kinds and all(k != "workflow" for k in kinds[kinds.index("tasks"):])


def test_task_state_reads_the_hold_and_the_verifier_files(tmp_path):
    from test_scoreboard import mkproj
    r = mkproj(tmp_path)
    assert sb.task_state(r, 0) == {"task_info": "", "verify_due": False, "last_red": False, "last_red_n": 0,
                                   "verify_brief": False}
    st = sb.task_state(r, 2)
    assert st["verify_due"] is True and isinstance(st["task_info"], str)
    (r / "clone" / "notes" / "reports").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "notes" / "reports" / "verify-tasks.md").write_text("report")
    assert sb.task_state(r, 2)["verify_due"] is False


# ---------------------------------------------------------------- the stop loop: worn items, the validator, unbuilt screens
def test_one_worn_item_never_crashes_and_the_close_out_is_never_passed_over(monkeypatch):
    """A single ranked item named 3 times with no gain never raises IndexError (FINISH is the only item then)."""
    for kind, name in (("target", "s001"), ("finish", "finish")):
        monkeypatch.setattr(sb, "_ranked", lambda d, k=kind, n=name: [(k, True, n, 0.0, f"Next: {n}")])
        assert sb.next_pick({"next_hist": [[name, 0.0]] * 6, "rows": []})[0] == name
    monkeypatch.setattr(sb, "_ranked", lambda d: [("finish", True, "finish", 0.0, "F"), ("target", True, "s1", 0.0, "T")])
    assert sb.next_pick({"next_hist": [["finish", 0.0]] * 6, "rows": []})[0] == "finish"


def test_once_tasks_are_due_a_stuck_crawl_hands_over_to_the_task_items(monkeypatch):
    """Once tasks are due, a stuck walk item hands over to the task items rather than naming only screens."""
    rk = [("walk", True, "walk", 0.0, "C"), ("verify", True, "verify", 0.0, "V"), ("target", True, "s1", -0.2, "T")]
    monkeypatch.setattr(sb, "_ranked", lambda d: rk)
    d = {"next_hist": [["walk", 0.0]] * 3, "rows": [], "tasks_due": True}
    assert sb.next_pick(d)[0] == "verify"
    d["tasks_due"] = False
    assert sb.next_pick(d)[0] == "s1"


def test_once_tasks_are_due_the_crawl_ranks_after_the_task_items(tmp_path):
    from test_scoreboard import mkproj
    d = sb.collect(mkproj(tmp_path))
    d.update(tasks_due=True, verify_due=True, task_info=RED1, last_red=True)
    kinds = [c[0] for c in sb._ranked(d)]
    if "walk" in kinds:
        assert kinds.index("walk") > max(kinds.index(k) for k in ("tasks", "verify"))


def test_under_a_reach_limit_the_stuck_branch_never_names_reach(monkeypatch):
    """With the loop items worn, Next never falls through to a reach item the checker cannot move."""
    rk = [("reach", True, "s3", 0.0, "R"), ("target", True, "s1", -0.2, "T1"), ("target", True, "s2", -0.1, "T2"),
          ("reach", True, "s4", 0.0, "R4")]
    monkeypatch.setattr(sb, "_ranked", lambda d: rk)
    hist = [["s1", -0.2]] * 3 + [["s2", -0.1]] * 3
    nm = sb.next_pick({"next_hist": hist, "rows": [], "reach_limit": "page"})[0]
    assert nm in ("s1", "s2")


def test_the_history_holds_the_whole_worn_window(tmp_path, monkeypatch):
    import build_hold
    monkeypatch.setattr(sb, "next_pick", lambda d: ("a", 0.0, "Next: a"))
    for _ in range(20):
        build_hold._note_next(tmp_path, {})
    assert len(holds.get(tmp_path, "next_hist")) == max(2 * sb.STUCK, sb.WORN_WINDOW)


def test_the_verifier_stays_due_until_its_report_exists(tmp_path):
    """A written brief with no agent spawned does not clear the item while DONE still waits for the report."""
    from test_scoreboard import mkproj
    r = mkproj(tmp_path)
    (r / "clone" / "private" / "fanout").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "private" / "fanout" / "verify-tasks.md").write_text("brief")
    st = sb.task_state(r, 2)
    assert st["verify_due"] and st["verify_brief"]
    d = sb.collect(r)
    d.update(tasks_due=True, **st)
    v = [c for c in sb._ranked(d) if c[0] == "verify"]
    assert v and "brief is written" in v[0][4]
    (r / "clone" / "notes" / "reports").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "notes" / "reports" / "verify-tasks.md").write_text("report")
    assert sb.task_state(r, 2)["verify_due"] is False


def test_last_red_reads_only_full_checks_and_keeps_the_count(tmp_path):
    from test_scoreboard import mkproj
    r = mkproj(tmp_path)
    (r / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    for i in range(2):
        (r / "clone" / "tasks" / f"t{i}.json").write_text("{}")
    ev = r / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / "check_tasks-20261112T000000Z-1.log").write_text("check_tasks: 2 task(s)\nRESULT: RED — 3 problem(s); x\n")
    st = sb.task_state(r, 2)
    assert st["last_red"] and st["last_red_n"] == 3
    (ev / "check_tasks-20261112T010000Z-1.log").write_text("check_tasks: 1 task(s)\nRESULT: GREEN — ok\n")
    assert sb.task_state(r, 2)["last_red_n"] == 3   # a --task subset run is not the full check


def test_the_stop_text_states_the_real_rules():
    t = (PLUGIN / "hooks" / "build_hold.py").read_text()
    # the stop text never says "a stop ... uses one of the run's resumes"
    assert "after 3 stops with" in t and "no gap you can still close" in t and "uses one of the run's" not in t


# ---------------------------------------------------------------- ranking before tasks are due
def test_before_tasks_are_due_a_worn_screen_hands_over_to_another_screen_not_a_task_item(monkeypatch):
    """The worn rotation names no task or workflow while screen items are still open."""
    rk = [("target", True, "s1", -0.2, "T"), ("workflow", True, "W1", 0.0, "W"), ("tasks", True, "tasks", 0.0, "K"),
          ("struct", True, "s2:x", 0.0, "S")]
    monkeypatch.setattr(sb, "_ranked", lambda d: rk)
    d = {"next_hist": [["s1", -0.2]] * 3, "rows": []}
    assert sb.next_pick(d)[0] == "s2:x"
    d["tasks_due"] = True
    assert sb.next_pick(d)[0] == "W1"
    rk2 = [("reach", True, "s3", 0.0, "R"), ("workflow", True, "W1", 0.0, "W"), ("struct", True, "s2:x", 0.0, "S")]
    monkeypatch.setattr(sb, "_ranked", lambda d: rk2)
    assert sb.next_pick({"next_hist": [["s3", 0.0]] * 3, "rows": []})[0] == "s2:x"


def test_once_tasks_are_due_an_unbuilt_workflow_screen_still_leads(tmp_path):
    """A screen with no code (share None -> 0) is not demoted behind the task items with the dead built ones."""
    from test_scoreboard import mkproj
    d = sb.collect(mkproj(tmp_path))
    d.update(tasks_due=True)
    rk = [(c[0], c[2]) for c in sb._ranked(d)]
    unbuilt_wf = [r["sid"] for r in d["rows"] if r["reach"] == "-" and r["wf"]]
    assert unbuilt_wf and all(rk.index(("reach", s)) < rk.index(("workflow", "W1")) for s in unbuilt_wf)


# ---------------------------------------------------------------- the close-out text


def test_the_close_out_moves_a_task_red_for_a_surviving_mutant():
    # 0.51.5: only a VALIDITY RED parks a task (the close-out parks it); a replaying task stays and gets its eval
    assert "only a VALIDITY RED parks" in holds.finish_text(90, 100)
