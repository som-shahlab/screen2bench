"""validate.py: the request's validation script on every task at once, writing the EXIT HEAD DIRTY line the work
list reads."""
import importlib.util
import json
import subprocess
import sys
import os
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "bench-clone"
SCRIPTS = ROOT / "skills" / "clone-from-videos" / "scripts"
sys.path[:0] = [str(SCRIPTS), str(ROOT / "hooks")]
import guides  # noqa: E402
import stage  # noqa: E402

spec = importlib.util.spec_from_file_location("validate29", SCRIPTS / "validate.py")
V = importlib.util.module_from_spec(spec)
spec.loader.exec_module(V)

# a stand-in for the request's validation script: sleeps 1 s, fails the task ids that start with "bad"
FAKE = """import argparse, sys, time
ap = argparse.ArgumentParser(); ap.add_argument('--port'); ap.add_argument('--workspace'); ap.add_argument('--task')
ap.add_argument('--out'); a = ap.parse_args(); time.sleep(1)
import pathlib; bad = a.task.startswith('bad') or not (pathlib.Path(a.workspace) / 'tasks' / f'{a.task}.json').is_file()
print(f"{a.task}: {'INVALID' if bad else 'VALID'} ws={a.workspace}"); sys.exit(1 if bad else 0)
"""


@pytest.fixture
def proj(tmp_path):
    def make(ids):
        r = tmp_path / "proj"
        (r / "clone" / "tasks").mkdir(parents=True)
        (r / "tools").mkdir()
        (r / "tools" / "task_checker.py").write_text(FAKE)
        for t in ids:
            (r / "clone" / "tasks" / f"{t}.json").write_text(json.dumps({"id": t}))
        subprocess.run(["git", "init", "-q", str(r)], check=True)
        subprocess.run(["git", "-C", str(r), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(r), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"],
                       check=True)
        (r / "tasks").symlink_to("clone/tasks")   # scaffold's link to clone/tasks, never committed
        return r
    return make


def test_every_task_runs_at_once_and_the_work_list_reads_the_result(proj):
    r = proj(["t-a", "t-b", "t-c", "t-d"])
    assert V.task_ids(r) == ["t-a", "t-b", "t-c", "t-d"]          # the symlinked tasks/ is not counted twice
    t0 = time.time()
    assert V.main([str(r), "--checker", str(r / "tools" / "task_checker.py"), "--ports", "13700-13760"]) == 0
    assert time.time() - t0 < 3.5                                  # parallel: about one task's time, not four
    assert stage.checker_status(r) == "GREEN"
    sha, clean = stage.validated_head(r)
    assert clean and subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True,
                                    text=True).stdout.startswith(sha)
    log = (r / "clone" / "evidence" / "validate" / "t-c.log").read_text()
    assert log.startswith("t-c: VALID")
    # the validation script is served a copy taken at launch (the build keeps editing the live folder), removed
    # afterwards; the fake script reads tasks/<id>.json in that copy, as the request's does, so the untracked link
    # must be there
    ws = Path(log.split("ws=", 1)[1].split()[0])
    assert ws != r and "validate_tree_" in ws.name and not ws.exists()


def test_an_uncommitted_task_is_checked_from_the_launch_copy_and_reported_dirty(proj):
    r = proj(["t-a"])
    (r / "clone" / "tasks" / "t-new.json").write_text(json.dumps({"id": "t-new"}))
    (r / "clone" / "frames" / "v1").mkdir(parents=True)
    (r / "clone" / "frames" / "v1" / "f1.jpg").write_bytes(b"x" * 10)
    assert V.main([str(r), "--checker", str(r / "tools" / "task_checker.py"), "--ports", "13700-13760"]) == 0
    assert "tasks valid 2/2" in (r / "clone" / "evidence" / "validate.txt").read_text()
    assert stage.validated_head(r)[1] is False          # DIRTY: the work list still shows the task as not validated
    assert not list((r / "clone" / "private").glob("validate_tree_*"))


def test_one_invalid_task_makes_the_run_red(proj):
    r = proj(["t-a", "bad-b"])
    assert V.main([str(r), "--checker", str(r / "tools" / "task_checker.py"), "--ports", "13700-13760"]) == 1
    assert stage.checker_status(r) == "RED"
    assert "tasks valid 1/2" in (r / "clone" / "evidence" / "validate.txt").read_text()


def test_the_guides_and_the_work_list_name_the_same_runnable_command():
    assert guides.VALIDATE == stage.VALIDATE_CMD
    assert str(SCRIPTS / "validate.py") in guides.TASKS
    # the task commands: the guide and the work list name the same check_tasks script and its --ship run
    import worklist
    check = str(worklist.VERIFY / "check_tasks.py")
    assert check in guides.TASKS and f"{check} --task <id> --ship" in guides.TASKS
    assert str(worklist.VERIFY / "task_lint.py") in guides.TASKS
    root = Path(__import__("tempfile").mkdtemp())
    (root / "clone" / "tasks").mkdir(parents=True)
    (root / "clone" / "tasks" / "t1.json").write_text("{}")
    assert f"{check} --task <id> --ship" in worklist.task_check_info(root)
    assert (SCRIPTS / "validate.py").is_file()


def test_a_full_run_runs_here_and_a_second_full_run_while_it_lives_waits_its_turn(proj, capsys):
    """The run stays in the caller's background shell, whose notification wakes a solo session
    (a detached run woke nothing). One full run at a time; a --task run is never locked out."""
    r = proj(["t-a", "t-b"])
    (r / V.PID).parent.mkdir(parents=True, exist_ok=True)
    (r / V.PID).write_text(f"{os.getpid()} 10:00:00\n")              # a live full run
    assert V.main([str(r), "--checker", str(r / "tools" / "task_checker.py"), "--ports", "13700-13760"]) == 0 and "already going" in capsys.readouterr().out
    assert V.main([str(r), "--checker", str(r / "tools" / "task_checker.py"), "--ports", "13700-13760", "--task", "t-a"]) == 0
    assert "tasks valid 1/1" in (r / "clone" / "evidence" / "validate-t-a.txt").read_text()
    (r / V.PID).write_text("999999999 10:00:00\n")                   # that run died
    assert V.main([str(r), "--checker", str(r / "tools" / "task_checker.py"), "--ports", "13700-13760"]) == 0
    assert stage.checker_status(r) == "GREEN" and "tasks valid 2/2" in (r / V.OUT).read_text()


def test_one_task_lands_in_its_own_file_never_as_the_whole_set(proj):
    r = proj(["t-a", "bad-b"])
    assert V.main([str(r), "--checker", str(r / "tools" / "task_checker.py"), "--ports", "13700-13760", "--task", "t-a"]) == 0
    assert "tasks valid 1/1" in (r / "clone" / "evidence" / "validate-t-a.txt").read_text()
    assert stage.checker_status(r) == "not run"                          # the set is not validated by one task


def test_a_dead_run_without_an_exit_line_is_red_not_running(proj):
    r = proj(["t-a"])
    (r / V.OUT).parent.mkdir(parents=True, exist_ok=True)
    (r / V.OUT).write_text("RUNNING since 10:00:00: 1 task(s)\n")
    (r / V.PID).parent.mkdir(parents=True, exist_ok=True)
    (r / V.PID).write_text("999999999 10:00:00\n")
    assert stage.checker_status(r) == "RED"
