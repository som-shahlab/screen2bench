"""One shared goal paragraph in every stop text; builder-aware holds once per running-agent set; no early close-out while a capped run is short of 90% of both
caps."""
import os
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1] / "bench-clone" / "hooks"
sys.path.insert(0, str(HOOKS))
import build_hold  # noqa: E402
import holds  # noqa: E402
import opening  # noqa: E402
import stop_nudge  # noqa: E402
from test_build_hold import CONT, CLOSE, _spend, commit, drafted, finished, root, stop  # noqa: E402,F401

# BENCH_CLONE_ARCHIVE: a directory of archived builds (build-a, build-b, build-c, each with its ws/); the tests
# that read one skip when the variable is unset or the build is missing.
ARCHIVE_BUDGET = Path(os.environ.get("BENCH_CLONE_ARCHIVE") or "/nonexistent") / "build-c" / "ws" / ".budget.json"


def _claim(r, unit):
    common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=r,
                            capture_output=True, text=True).stdout.strip()
    d = Path(common) / "bench-units" / "claims"
    d.mkdir(parents=True, exist_ok=True)
    (d / unit).write_text(f"{int(time.time())}\napp/screens/{unit}.js\n")
    return d / unit


def _release(r, unit):
    common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=r,
                            capture_output=True, text=True).stdout.strip()
    (Path(common) / "bench-units" / "claims" / unit).unlink()


def _budget(r, cost, minutes, cap=9.0, cap_min=100.0):
    """A launcher budget file with no resume keys, the shape headless runs write (they resume in-process)."""
    (r / ".budget.json").write_text(json.dumps({"spent_usd": cost, "cap_usd": cap, "minutes": minutes,
                                                "cap_min": cap_min}))


def _next(text):
    return next((ln for ln in text.splitlines() if ln.startswith("Next:")), "")


# ---------------------------------------------------------------- one goal paragraph

def test_the_goal_paragraph_is_3_to_5_sentences():
    for g in (holds.GOAL, holds.GOAL_FINISH):
        assert 3 <= len(re.findall(r"[.!?](?:\s|$)", g)) <= 5, g
        assert g.startswith(holds.GOAL_CORE) and holds.GOAL_NOBODY in g
    for say in ("an agent cannot tell from the recordings", "by recorded controls, on the first screen (1280x720)",
                "deep task an agent can finish end to end", "Nobody reads a summary or answers a question"):
        assert say in holds.GOAL
    assert "until every item is 100% complete" in holds.GOAL
    assert "The run's time is up: close out as this text says; anything still open goes under Complete: no" in \
        holds.GOAL_FINISH and "100% complete" not in holds.GOAL_FINISH


def test_the_opening_card_and_the_finish_text_use_it_verbatim():
    assert opening.GOAL is holds.GOAL and holds.GOAL in opening.RUN_RULES and holds.GOAL in opening.CARD_RULES
    assert holds.GOAL_FINISH in holds.finish_text(90, 100)


def test_the_false_resume_sentence_is_gone():
    assert "uses one of the run's" not in (HOOKS / "build_hold.py").read_text()


def _scoreboard(r, mp):
    return stop(r)


def _continue(r, mp):
    stop(r)
    holds.update(r, build_hold.CONT_FULL, lambda _: None)   # a changed Next: the continue text is full again
    return stop(r)


def _closeout(r, mp):
    stop(r)
    for _ in range(build_hold.CONT_CAP):
        stop(r)
    return stop(r)


def _finish(r, mp):
    mp.setattr(holds, "past_finish", lambda root, transcript="": (95.0, 100.0))
    mp.setattr(holds, "finish_due", lambda root, transcript="": (95.0, 100.0))
    stop(r)
    return stop(r)


def _builders(r, mp):
    stop(r)
    _claim(r, "build-g1")   # spawned after the scoreboard: the builder hold is the first full text it runs under
    return stop(r)


def _rotation(r, mp):
    _budget(r, 2.0972, 78.27)
    return _closeout(r, mp)


def _reserved(r, mp):
    _budget(r, 2.0972, 78.27)
    seg = holds.segment(r)
    for _ in range(build_hold.block_cap() - 2):
        holds.bump(r, f"{stop_nudge.STOP_BLOCKS}:{seg}")
    return stop(r)


def _done_reprompt(r, mp):
    (r / "STATUS.md").write_text("# Status\nState: DONE\n")
    return stop(r)


def _near_done(r, mp):
    (r / "STATUS.md").write_text("# Status\nState: DONE, except one screen\n")
    return stop(r)


def _brand(r, mp):
    drafted(r)
    (r / "app").mkdir(exist_ok=True)
    (r / "app" / "b.js").write_text("title: 'ZENTROVA'\n")
    commit(r)
    return stop(r)


def _reminder(r, mp):
    finished(r)
    return stop(r)


@pytest.mark.parametrize("make,mark,finish", [
    (_scoreboard, "before you stop, the scoreboard", False),
    (_continue, CONT, False),
    (_closeout, CLOSE, False),   # before the finish clock the close-out carries GOAL
    (_finish, "FINISH NOW", True),
    (_builders, "builders are running", False),
    (_rotation, "Next named another open item", False),
    (_reserved, CLOSE, False),   # GOAL_FINISH only when late (_finish)
    (_done_reprompt, "the one reminder", False),
    (_near_done, "starts State: DONE but goes on", False),
    (_brand, "not finished", False),
    (_reminder, "", False),
])
def test_every_stop_path_carries_the_goal_paragraph(root, monkeypatch, make, mark, finish):
    out = make(root, monkeypatch)
    assert out and mark in out, out[:300]
    assert (holds.GOAL_FINISH if finish else holds.GOAL) in out, out[-600:]
    assert "uses one of the run's" not in out


# ---------------------------------------------------------------- builder-aware holds

def _counts(r):
    seg = holds.segment(r)
    return holds.count(r, f"cont_seg:{seg}"), {k: v for k, v in holds._state(r).items() if k.startswith("cont:")}


@pytest.mark.parametrize("unit", ["build-g1", "fix-g2", "fix-r2-g3"])
def test_builders_running_counts_every_live_claim(root, unit):
    assert build_hold.builders_running(root, {}) is False
    _claim(root, unit)
    assert build_hold.builders_running(root, {}) is True


def test_a_stop_is_held_once_per_agent_set_and_never_bumps_the_counts(root):
    assert stop(root).startswith("bench-clone: before you stop")   # the scoreboard comes first, as before
    _claim(root, "build-g1")
    before = _counts(root)
    first = stop(root)
    assert "builders are running (build-g1)" in first and "check_tasks.py" in first and "task" in first
    assert _counts(root) == before                                  # neither cont nor cont_seg
    assert stop(root) == ""                                         # the second stop under this set goes through
    assert CLOSE not in stop(root)                                  # and never falls to the close-out
    assert holds.count(root, f"{build_hold.CLOSEOUT_KEY}:{holds.segment(root)}") == 0


def test_builder_edits_do_not_rearm_the_hold_but_a_new_agent_set_does(root):
    """Builders edit the main session's checkout, so progress_key moves at every builder edit."""
    stop(root)
    _claim(root, "build-g1")
    assert "builders are running" in stop(root)
    for i in range(5):
        key = build_hold.progress_key(root)
        (root / "app").mkdir(exist_ok=True)
        (root / "app" / "g1.js").write_text(f"// T01 builder edit {i}\n")   # uncommitted builder work
        assert build_hold.progress_key(root) != key
        assert stop(root) == ""
    _claim(root, "fix-g2")                                          # a new set: build-g1 + fix-g2
    assert "builders are running (build-g1, fix-g2)" in stop(root)
    assert stop(root) == ""
    _release(root, "build-g1")                                      # the set changes again: fix-g2 alone
    assert "builders are running (fix-g2)" in stop(root)


@pytest.mark.parametrize("cap", [8, 30])
def test_the_builder_holds_stop_at_block_cap_minus_5(root, monkeypatch, cap):
    monkeypatch.setenv("CLAUDE_CODE_STOP_HOOK_BLOCK_CAP", str(cap))
    stop(root)
    held = 0
    for i in range(cap):
        _claim(root, f"build-u{i}")                                 # every stop meets a new agent set
        held += "builders are running" in stop(root)
    assert held == cap - 5
    assert holds.count(root, build_hold.BUILDER_HOLD_TOTAL) == cap - 5


def test_agents_from_the_stop_input_hold_once_per_id_set(root):
    bg = [{"id": "a1", "type": "subagent", "status": "running"}]
    def run(b):   # the lead works between stops (a 0-tool reply lets the next stop through: 0.53.1 idle_wait)
        stop_nudge.tool_call(root, "Bash")
        return stop_nudge.solo_stop(root, {"transcript_path": "", "background_tasks": b})
    run(bg)
    assert "builders are running (a1)" in run(bg) and run(bg) == ""
    assert "(a1, a2)" in run(bg + [{"id": "a2", "type": "subagent", "status": "running"}])


# ---------------------------------------------------------------- no early close-out

def _exhaust(r):
    stop(r)
    return [stop(r) for _ in range(build_hold.CONT_CAP)]


def _archived_budget(r):
    """An archived launcher budget file at its close-out (minute 78.27 of 100), copied fresh."""
    if not ARCHIVE_BUDGET.is_file():
        pytest.skip("BENCH_CLONE_ARCHIVE not set or the archived build is missing")
    shutil.copy(ARCHIVE_BUDGET, r / ".budget.json")   # a copy, written now (spend.json older than 15 min is no run's)
    sp = holds.spend(r)
    assert sp and 78 < sp["minutes"] < 79 and 2.0 < sp["cost_usd"] < 2.2 and not sp.get("max_resumes")


def test_a_late_minute_rotates_next_instead_of_closing_out(root):
    _archived_budget(root)
    held = _exhaust(root)
    assert all(CONT in x for x in held)
    out = [stop(root) for _ in range(4)]
    assert all(CONT in x and "Next named another open item" in x and CLOSE not in x for x in out), out[0][:200]
    nexts = [_next(x) for x in [held[-1]] + out]
    assert all(a != b for a, b in zip(nexts, nexts[1:])), nexts       # each rotated stop names a different item
    assert build_hold.closeout_stop(root, {}) == ""                    # the fall-through close-out waits too


def test_early_the_close_out_comes_at_the_last_block_the_cli_allows(root):
    _archived_budget(root)
    seg = holds.segment(root)
    for _ in range(build_hold.block_cap() - 3):
        holds.bump(root, f"{stop_nudge.STOP_BLOCKS}:{seg}")
    assert CLOSE not in stop(root)
    assert CLOSE in stop(root)                                         # block_cap - 1


@pytest.mark.parametrize("cost,mins,cap_min,after", [
    (2.0972, 78.27, 100, "rotate"),   # the archived close-out point
    (2.0, 89.0, 100, "rotate"),       # 89% of the wall cap
    (7.0, 50.0, 100, "rotate"),       # 78% of the spend cap, short of the finish reserve
    (2.0, 220.0, 240, CLOSE),         # 92% of the wall cap, before the finish clock: the old count, then the close-out
    (8.2, 200.0, 240, CLOSE),         # 91% of the spend cap, before the finish clock
    (2.0, 91.0, 100, "FINISH NOW"),   # past the finish clock (cap_min - 10)
])
def test_rotation_only_before_90_percent_of_both_caps(root, cost, mins, cap_min, after):
    _budget(root, cost, mins, cap_min=cap_min)
    outs = _exhaust(root) + [stop(root)]
    rotated = ["Next named another open item" in x for x in outs]
    assert rotated[-1] is (after == "rotate") and not any(rotated[:-1]), outs[-1][:200]
    if after == CLOSE:   # the old count: CONT_CAP holds, then the fall-through close-out
        assert CLOSE in outs[-1] and not any(CLOSE in x for x in outs[:-1]), [x[:60] for x in outs]
    elif after != "rotate":
        assert after in outs[0], outs[0][:200]


def test_without_a_budget_file_the_old_count_stands(root):
    held = _exhaust(root)
    assert all(CONT in x for x in held) and CLOSE in stop(root) and stop(root) == ""
