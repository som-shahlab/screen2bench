"""One owner (bench_common) for the build line and its reader. A note or evidence edit never
makes the line dirty; a check whose every replay ran on servers started from the working tree names `build: <HEAD>`
even while the base server is stale; and a V11 reset compared across two builds never parks a task."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(ROOT / "skills" / "validate-benchmark" / "scripts"))
sys.path.insert(0, str(ROOT / "hooks"))
import bench_common  # noqa: E402
import build_hold  # noqa: E402
import check_tasks  # noqa: E402

V = " [VALIDITY: as written the task cannot be scored; a task still RED here at the finish is parked]"
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@t"}


def git(r, *a):
    return subprocess.run(["git", "-C", str(r), *a], check=True, capture_output=True, text=True, env=ENV).stdout.strip()


def project(tmp_path, tasks):
    """A git project: config, app file, STATUS.md and tasks {id: workflow}, committed; returns (root, first sha)."""
    r = tmp_path
    git(r, "init", "-q")
    (r / "clone" / "tasks").mkdir(parents=True)
    (r / "clone" / "evidence").mkdir()
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo", "base_url": "http://127.0.0.1:1"}))
    (r / "app.js").write_text("v1")
    (r / "STATUS.md").write_text("# Status\nState: BUILDING\n")
    for tid, wf in tasks.items():
        (r / "clone" / "tasks" / f"{tid}.json").write_text(json.dumps({"id": tid, "workflow": wf, "goal": "g"}))
    git(r, "add", "-A")
    git(r, "commit", "-qm", "c1")
    old = time.time() - 60
    for p in (r / "clone" / "tasks").glob("*.json"):
        os.utime(p, (old, old))
    return r, git(r, "rev-parse", "HEAD")


def test_a_note_or_evidence_edit_never_makes_the_build_line_dirty(tmp_path):
    r, head = project(tmp_path, {"t1": "w"})
    (r / "STATUS.md").write_text("# Status\nState: BUILDING\nnotes\n")   # tracked, uncommitted
    assert bench_common.build_note(r, {"sha": head}) == f"build: {head}"
    assert bench_common.build_note(r, {"sha": head + "+dirty"}) == f"build: {head}"   # the server counted STATUS.md
    assert bench_common.clean_build(bench_common.build_note(r, {"sha": head})) == head
    (r / "app.js").write_text("v2")
    line = bench_common.build_note(r, {"sha": head})
    assert line.endswith(bench_common.DIRTY_NOTE) and bench_common.clean_build(line) is None


def test_the_parser_reads_exactly_the_lines_the_writer_writes(tmp_path):
    r, head = project(tmp_path, {"t1": "w"})
    assert bench_common.clean_build(bench_common.tree_build_note(r)) == head[:12]
    for bad in (f"build: {head}+dirty", f"build: {head}{bench_common.DIRTY_NOTE}",
                f"WARN build: the server serves {head} but the project HEAD is x", "build: dev"):
        assert bench_common.clean_build(bad) is None, bad


class _Stale:
    """The base server, started at the first commit and never restarted."""
    sha = ""

    def __init__(self, url, timeout=3):
        pass

    def health(self):
        return {"sha": _Stale.sha}


def _log(r, line, rows, ids, name):
    out = ["check_tasks: %d task(s)" % len(ids), line] + rows + [
        f"check_tasks started {int(time.time())}", "check_tasks ids: " + " ".join(ids), "RESULT: RED - x"]
    (r / "clone" / "evidence" / name).write_text("\n".join(out) + "\n")


def test_joint_stale_server_and_a_commit_give_a_fresh_build_line_and_park_work(tmp_path, monkeypatch):
    """The 0.49.1 shape: the base server serves an early commit, the lead commits on; every log named the stale server,
    so no task check was ever fresh and nothing parked. With every replay on servers started from the tree, the line
    is `build: <HEAD>` and a task's own VALIDITY RED parks (its workflow keeps a GREEN task)."""
    r, first = project(tmp_path, {"t1": "w1", "t2": "w1", "t3": "w2"})
    _Stale.sha = first
    (r / "app.js").write_text("v2")
    git(r, "commit", "-qam", "c2")
    head = git(r, "rev-parse", "HEAD")
    monkeypatch.setattr(check_tasks, "Env", _Stale)
    base = "http://127.0.0.1:1"
    assert check_tasks.tested_build(r, base, True, {}).startswith("WARN build: the server serves")   # 0.50 behaviour
    line = check_tasks.tested_build(r, base, True, {"working_tree": True})
    assert line == f"build: {head[:12]}"
    (r / "STATUS.md").write_text("# Status\nState: BUILDING\nwhat I did\n")   # a note edit after the check: still fresh
    _log(r, line, [f"RED t1 V5: a run that skips step 4 still passes{V}"], ["t1", "t2", "t3"],
         "check_tasks-20261115T100000Z-1.log")
    note, moved = build_hold._park(r, "the room's end")
    assert moved == 1 and (r / "clone" / "private" / "drafts" / "t1.red.json").exists(), note


def test_a_reset_compared_across_two_builds_is_bar_and_parks_nothing(tmp_path, monkeypatch):
    """0.49.1's all-task V11: the fresh reset came from the stale base server, the replays from servers started from
    the tree, and the seed had renamed two fields since. That row is BAR (TWO_BUILDS); the same row from one build
    stays VALIDITY."""
    v11 = {"check": "V11", "verdict": "RED", "task": "t1",
           "msg": "a reset after the golden replay differs from a fresh reset at ['a.b']: reset must replace all state"}
    stale = "WARN build: the server serves abc1234 but the project HEAD is def5678: restart the server on HEAD"
    got = check_tasks.one_build_resets([v11], {}, stale)[0]
    assert check_tasks._line(got).endswith("[" + check_tasks.CLASS_NOTE[check_tasks.BAR] + "]")
    for served, line in (({"working_tree": True}, stale), ({}, "build: abc1234")):
        same = check_tasks.one_build_resets([v11], served, line)[0]
        assert check_tasks._line(same).endswith("[" + check_tasks.CLASS_NOTE[check_tasks.VALIDITY] + "]")
