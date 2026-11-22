"""c9 park: a BAR-only RED task is no GREEN cover for its workflow (environment and app-wide shared rows aside), and a
task whose own golden replay fails is never shipped as if it were valid. The repair ask lives before the close-out
only (floor_stop, naming the task file and its failing check); at and after the close-out DONE stands, a RED task with
a GREEN sibling moves out, and one with none stays shipped, its workflow listed in STATUS.md as RED (as clean2.8)."""
KEPT = "RED tasks kept: workflow(s) with no GREEN task: w"
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_0512_floor_hold import _repair_claim, _spend  # noqa: E402
from test_051_hooks_freshness import V, _log, build_hold, git, project  # noqa: E402

import holds  # noqa: E402

B = " [BAR: below the task bar; it holds the build until fixed but never parks the task]"
GOLDEN = "the golden replay does not pass (step 7 of 9)"
LOG = "check_tasks-20261119T100000Z-1.log"


def _ws(tmp_path, tasks, rows, minutes=None):
    r, _ = project(tmp_path, tasks)
    _log(r, f"build: {git(r, 'rev-parse', 'HEAD')}", rows, sorted(tasks), LOG)
    if minutes is not None:
        _spend(r, minutes=minutes)
    return r


def _moved(r):
    d = r / "clone" / "private" / "drafts"
    return sorted(p.name for p in d.glob("*.json")) if d.is_dir() else []


def _green(r):
    return set(build_hold._verdicts(r, sorted((r / "clone" / "tasks").glob("*.json")))[3])


def test_a_bar_only_red_task_is_not_green_cover(tmp_path):
    """c6h denials: two BAR-RED variants counted as GREEN let the park move the workflow's one end-to-end task."""
    r = _ws(tmp_path, {"base": "w", "v1": "w", "v2": "w", "other": "x"},
            [f"RED base V2: {GOLDEN}{V}", f"RED v1 V7: two tasks share one outcome{B}",
             f"RED v2 A15: an eval is padding{B}"])
    assert _green(r) == {"other"}
    note, moved = build_hold._park(r, "the close-out")
    assert moved == 0 and _moved(r) == [] and KEPT in (r / "STATUS.md").read_text()   # the workflow task stays


def test_environment_and_app_wide_bar_rows_keep_cover_and_an_id_with_a_space_reads(tmp_path):
    two = "a fresh reset differs (the fresh reset and the replay may have run on two builds: restart it)"
    r = _ws(tmp_path, {"a": "w", "b": "w", "c": "x"},
            [f"RED a V2: {GOLDEN}{V}", f"RED b V11: {two}{B}"] + [f"RED {t} V18: unread fetch replies{B}" for t in "abc"])
    assert _green(r) == {"b", "c"}   # an env-check row and a row every task shares strip no cover
    assert build_hold._park(r, "the close-out")[1] == 1 and _moved(r) == ["a.red.json"]   # b covers w
    (tmp_path / "s").mkdir()
    r2 = _ws(tmp_path / "s", {"my task": "w", "ok": "x"}, [f"RED my task V7: two tasks share one outcome{B}"])
    assert _green(r2) == {"ok"}


def test_before_the_close_out_the_floor_hold_asks_for_the_repair_naming_the_file(tmp_path):
    r = _ws(tmp_path, {"only": "w", "ok": "x"}, [f"RED only V2: {GOLDEN}{V}"], minutes=60.0)
    stop = build_hold.floor_stop(r, {"transcript_path": ""})
    assert f"clone/tasks/only.json {build_hold.REPAIR_ASK} (V2 RED)" in stop and "--repair" in stop
    assert GOLDEN not in stop and "step 7" not in stop   # the check, never its values
    done = build_hold.done_refusal(r)
    assert done and "clone/tasks/only.json" in done and (r / "clone" / "tasks" / "only.json").exists()


def test_the_reserved_close_out_keeps_the_only_task_and_done_stands_at_once(tmp_path):
    """review c29d P0: the reserved close-out never asks for a repair, and the DONE write after it is never held."""
    r = _ws(tmp_path, {"only": "w", "ok": "x"}, [f"RED only V2: {GOLDEN}{V}"], minutes=60.0)
    assert build_hold.early_room(r)
    text = build_hold.closeout_stop(r, {"transcript_path": ""}, reserved=True)
    assert "Close out now" in text and "does not hold this DONE back" in text and build_hold.REPAIR_ASK not in text
    assert _moved(r) == [] and KEPT in (r / "STATUS.md").read_text()
    assert build_hold.done_refusal(r) is None   # the first DONE write goes through


def test_ended_repairs_are_recorded_so_a_rerun_never_renews_the_hold(tmp_path):
    r = _ws(tmp_path, {"only": "w", "ok": "x"}, [f"RED only V2: {GOLDEN}{V}"], minutes=60.0)
    _repair_claim(r, "task-only", "only", name=".released-task-only", age=600)
    _repair_claim(r, "task-only2", "only", name=".released-task-only2", age=300)
    assert build_hold.floor_open(r) == []   # REPAIR_FAILS ended repairs: let go
    for f in (Path(git(r, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims").iterdir():
        f.unlink()   # the record outlives the claim files
    time.sleep(1.1)
    _log(r, f"build: {git(r, 'rev-parse', 'HEAD')}", [f"RED only V2: {GOLDEN}{V}"], ["ok", "only"],
         "check_tasks-20261119T110000Z-2.log")   # a rerun, still RED, under a new log name
    assert len(holds.get(r, f"{build_hold.FLOOR_KEY}:w")) == 2 and build_hold.floor_open(r) == []


def test_after_state_done_the_only_task_stays_listed_once(tmp_path):
    r = _ws(tmp_path, {"only": "w", "ok": "x"}, [f"RED only V2: {GOLDEN}{V}"], minutes=60.0)
    (r / "STATUS.md").write_text("# Status\nState: DONE\nComplete: no\n")
    got = build_hold.done_stop(r)
    assert "--repair" not in (got or "") and _moved(r) == []
    build_hold._park_moved(r)
    assert (r / "STATUS.md").read_text().count(KEPT) == 1


def test_a_red_task_with_a_green_sibling_still_moves_at_the_close_out(tmp_path):
    r = _ws(tmp_path, {"red": "w", "ok": "w"}, [f"RED red V2: {GOLDEN}{V}"], minutes=60.0)
    assert "Close out now" in build_hold.closeout_stop(r, {"transcript_path": ""}, reserved=True)
    assert _moved(r) == ["red.red.json"] and build_hold.done_refusal(r) is None


def test_never_a_set_with_no_task_left(tmp_path):
    r = _ws(tmp_path, {"a": "w", "b": "x"}, [f"RED a V2: {GOLDEN}{V}", f"RED b V3: the reset state already passes{V}"])
    note, moved = build_hold._park(r, "the close-out")
    assert moved == 0 and _moved(r) == [] and "RED tasks kept" in (r / "STATUS.md").read_text()
