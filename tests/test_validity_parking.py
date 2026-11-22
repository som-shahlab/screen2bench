"""A task is parked only for a VALIDITY RED in its own newest task check, fresh for that task."""
from __future__ import annotations

import time

from test_red_golden_parking import _commit, _ws, build_hold, parked

V = " [VALIDITY: as written the task cannot be scored; a task still RED here at the finish is parked]"
B = " [BAR: below the task bar; it holds the build until fixed but never parks the task]"


def _log(r, ids, lines, name, start=None, sha=None, with_ids=True):
    from test_red_golden_parking import _git
    sha = sha or _git(r, "rev-parse", "HEAD")
    out = [f"check_tasks: {len(ids)} task(s)"] + lines + [f"build: {sha}", f"check_tasks started {start or int(time.time())}"]
    if with_ids:
        out.append("check_tasks ids: " + " ".join(ids))
    out.append("RESULT: x")
    (r / "clone" / "evidence" / name).write_text("\n".join(out) + "\n")


def _fresh_ws(tmp_path, ids):
    r = _ws(tmp_path, ids, red=[])
    for f in (r / "clone" / "evidence").glob("*.log"):
        f.unlink()
    return r


def test_validity_red_parks_and_bar_red_does_not(tmp_path):
    r = _fresh_ws(tmp_path, ["t1", "t2", "t3", "t4"])   # c9: t4 GREEN is t1's cover (a BAR-RED task covers none)
    _log(r, ["t1", "t2", "t3", "t4"], [f"RED t1 V5: a run that skips step 4 still passes{V}",
                                 f"RED t2 V19: 14 counted actions, below 20{B}",
                                 f"RED t3 V2: the golden replay could not run to its end (browser crashed){B}"],
         "check_tasks-20261114T100000Z-1.log")
    note = build_hold.park_red_tasks(r)
    assert parked(r) == ["t1.red.json"], note
    assert (r / "clone" / "tasks" / "t2.json").exists() and (r / "clone" / "tasks" / "t3.json").exists()


def test_a_newer_task_check_that_passes_supersedes_an_older_red(tmp_path):
    r = _fresh_ws(tmp_path, ["t1", "t2"])
    now = int(time.time())
    _log(r, ["t1", "t2"], [f"RED t1 V2: the golden replay does not pass{V}"], "check_tasks-20261114T100000Z-1.log", start=now - 5)
    _log(r, ["t1"], [], "check_tasks-20261114T101000Z-2.log", start=now)   # a later check of that task alone: GREEN
    assert build_hold.park_red_tasks(r) == "" and parked(r) == []


def test_a_task_only_check_of_another_task_keeps_the_older_red(tmp_path):
    r = _fresh_ws(tmp_path, ["t1", "t2", "t3"])
    now = int(time.time())
    _log(r, ["t1", "t2", "t3"], [f"RED t1 V4: a wrong value passes{V}"], "check_tasks-20261114T100000Z-1.log", start=now - 5)
    _log(r, ["t2"], [], "check_tasks-20261114T101000Z-2.log", start=now)
    build_hold.park_red_tasks(r)
    assert parked(r) == ["t1.red.json"]


def test_a_task_only_commit_after_the_check_keeps_it_fresh(tmp_path):
    """Per-task freshness: another task's file changing (and being committed) does not make t1's check stale."""
    r = _fresh_ws(tmp_path, ["t1", "t2", "t3"])
    _log(r, ["t1", "t2", "t3"], [f"RED t1 V3: the reset state already passes{V}"], "check_tasks-20261114T100000Z-1.log")
    time.sleep(1.1)
    (r / "clone" / "tasks" / "t2.json").write_text('{"id": "t2", "workflow": "wf-1", "goal": "edited"}')
    _commit(r)
    build_hold.park_red_tasks(r)
    assert parked(r) == ["t1.red.json"]


def test_an_app_change_after_the_check_keeps_the_task(tmp_path):
    r = _fresh_ws(tmp_path, ["t1", "t2"])
    _log(r, ["t1", "t2"], [f"RED t1 V5: a run that skips step 2 still passes{V}"], "check_tasks-20261114T100000Z-1.log")
    (r / "app.js").write_text("fixed")
    _commit(r)
    note = build_hold.park_red_tasks(r)
    assert parked(r) == [] and "UNVERIFIED" in note and "shipped files" in note
