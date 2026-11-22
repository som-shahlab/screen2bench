"""0.52.3 task units (TASKGEN_AUDIT_0522 + REVIEW_0522 addendum): seed asks reach the lead and re-run a unit once;
fanout never crashes on written slots, never takes a file on disk, runs at most 3 units, and tells a unit to renew its
claim; the scoreboard names no spawn while a unit runs."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

P = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(P / "hooks"))
sys.path.insert(0, str(P / "skills" / "clone-from-videos" / "scripts"))
sys.dont_write_bytecode = True
import worklist  # noqa: E402


@pytest.mark.parametrize("line,n", [
    ('- seed: claims {"status": "denied", "code": "x1"}', 1),
    ('1. seed: referrals {"kind": "urgent"}', 1),
    ('**seed:** orders {"qty": 2}', 1),
    ('- `seed: claims {"n": 2}`', 1),
    ('seed : claims {"n": 3}', 1),
    ("- seed: none", 0),
    ("seed: n/a", 0),
    ("- seed: -", 0),
    ("- seed: none needed, used the seeded row", 0),     # REVIEW_0523 P2-8: only the exact-row form asks
    ('the seed: was fine {"x": 1}', 0),
])
def test_a_seed_line_counts_only_when_it_asks_for_a_record(tmp_path, line, n):
    rep = tmp_path / "clone" / "notes" / "reports"
    rep.mkdir(parents=True)
    (rep / "task-1.md").write_text(f"done\n{line}\n")
    assert worklist.seed_asks(tmp_path, 0) == n


def _git(r, *a):
    return subprocess.run(["git", "-C", str(r), *a], check=True, capture_output=True, text=True).stdout


def _seed_commit(r, n, at):
    (r / "data").mkdir(exist_ok=True)
    (r / "data" / "seed.json").write_text(json.dumps({"n": n}))
    _git(r, "add", "-A")
    subprocess.run(["git", "-C", str(r), "commit", "-qm", f"seed {n}"], check=True, capture_output=True,
                   env={**os.environ, "GIT_COMMITTER_DATE": f"@{at:.0f} +0000", "GIT_AUTHOR_DATE": f"@{at:.0f} +0000"})


def test_a_unit_that_asked_reruns_once_per_report_after_a_seed_commit_and_at_most_twice(tmp_path):
    r = tmp_path
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    rep = r / "clone" / "notes" / "reports" / "task-1.md"
    rep.parent.mkdir(parents=True)
    rerun = rep.with_suffix(".rerun")
    t0 = time.time() - 1000
    for n in (1, 2):
        t = t0 + 30 * (n - 1)
        rep.write_text('done\n- seed: claims {"n": 1}\n')
        os.utime(rep, (t,) * 2)
        assert worklist.unit_ran(r, 0) and worklist.open_asks(r, 0) == 1   # no seed commit since: asks open
        _seed_commit(r, n, t + 10)
        assert not worklist.unit_ran(r, 0)               # the lead committed the seed: it runs again
        with rerun.open("a") as fh:                      # fanout's claim command stamps that re-run
            fh.write(f"{rep.stat().st_mtime:.0f}\n")
        assert worklist.unit_ran(r, 0) and worklist.open_asks(r, 0) == 0   # once per report
        _seed_commit(r, n + 10, t + 20)                  # an unrelated data commit re-runs nothing
        assert worklist.unit_ran(r, 0)
    rep.write_text('done\n- seed: claims {"n": 3}\n')    # a third report asking again: re-runs are used up
    os.utime(rep, (t0 + 60,) * 2)
    _seed_commit(r, 3, t0 + 70)
    assert worklist.unit_ran(r, 0) and worklist.open_asks(r, 0) == 0


def _proj(tmp_path, written=0):
    r = tmp_path / "ws"
    (r / "clone" / "private" / "steps").mkdir(parents=True)
    (r / "clone" / "tasks").mkdir(parents=True)
    (r / "clone" / "private" / "goals.json").write_text(json.dumps({f"wf-{c}": c for c in "abcde"}))
    (r / "clone" / "private" / "steps" / "S2_a.md").write_text("# workflow recording\n")
    for n in range(1, written + 1):
        (r / "clone" / "tasks" / f"a-{n}.json").write_text(json.dumps({"workflow": "wf-a"}))
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    return r


def test_fanout_writes_into_free_slots_and_never_crashes_when_most_are_written(tmp_path, capsys):
    import fanout
    r = _proj(tmp_path, written=6)
    (r / "clone" / "tasks" / "a-7.json").write_text(json.dumps({"workflow": "wf-b"}))   # someone else's file
    assert fanout.main([str(r), "--task-units"]) == 0
    a = (r / "clone" / "private" / "fanout" / "task-1.md").read_text()
    assert "a-8.json" in a and "a-7.json" not in a.split("Already written")[0]
    assert "a-7.json" not in capsys.readouterr().out.split("--claim task-1 ")[1].split(";")[0]
    for n in (7, 8):
        (r / "clone" / "tasks" / f"a-{n}.json").write_text(json.dumps({"workflow": "wf-a"}))
    rep = r / "clone" / "notes" / "reports" / "task-1.md"   # REVIEW_0523b P1: a unit that asked, with no slot left
    rep.parent.mkdir(parents=True)
    rep.write_text('done\n- seed: claims {"n": 1}\n')
    os.utime(rep, (time.time() - 300,) * 2)
    (r / "data").mkdir()
    (r / "data" / "seed.json").write_text("{}")
    subprocess.run(["git", "-C", str(r), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(r), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "s"], check=True)
    assert not worklist.unit_ran(r, 0)                   # the seed changed after its asks: due a re-run
    assert fanout.main([str(r), "--task-units"]) == 0
    assert "task-1: skipped, all 8 task files" in capsys.readouterr().out
    assert worklist.open_asks(r, 0) == 0 and worklist.unit_ran(r, 0)   # closed, never a workflow held open for good


def test_fanout_starts_at_most_three_task_units_and_tells_each_to_renew_its_claim(tmp_path, capsys):
    import fanout
    r = _proj(tmp_path)
    assert fanout.main([str(r), "--task-units"]) == 0
    out = capsys.readouterr().out
    assert out.count("--claim task-") == 3 and "task-4: next time" in out and "task-5: next time" in out
    b = (r / "clone" / "private" / "fanout" / "task-1.md").read_text()
    assert "renew it with `bash" in b and "--claim task-1" in b
    assert "a missing record goes in your report as a `seed:` line" in b
    assert "your report clone/notes/reports/task-1.md and your plan clone/private/task_plan-" in b


def test_a_rerun_is_stamped_by_the_claim_command_not_when_fanout_prints(tmp_path, capsys):
    """REVIEW_0523 P1-2: the .rerun stamp was written at print time, so a unit fanout printed but the lead never
    spawned counted as re-run."""
    import fanout
    r = _proj(tmp_path)
    rep = r / "clone" / "notes" / "reports" / "task-1.md"
    rep.parent.mkdir(parents=True)
    rep.write_text('done\n- seed: claims {"n": 1}\n')
    os.utime(rep, (time.time() - 300,) * 2)
    subprocess.run(["git", "-C", str(r), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                    "--allow-empty", "-m", "x"], check=True)
    (r / "data").mkdir()
    (r / "data" / "seed.json").write_text("{}")
    subprocess.run(["git", "-C", str(r), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(r), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "s"], check=True)
    assert fanout.main([str(r), "--task-units"]) == 0
    out = capsys.readouterr().out
    assert not rep.with_suffix(".rerun").exists()
    assert f"echo {rep.stat().st_mtime:.0f} >> {rep.with_suffix('.rerun')}" in out


def test_written_slots_that_are_not_contiguous_are_listed_one_by_one(tmp_path):
    """REVIEW_0523 P2-10: "a-1.json to a-8.json" named files already on disk as the unit's own."""
    import fanout
    r = _proj(tmp_path, written=0)
    for n in (2, 5):
        (r / "clone" / "tasks" / f"a-{n}.json").write_text(json.dumps({"workflow": "wf-a"}))
    assert fanout.main([str(r), "--task-units"]) == 0
    b = (r / "clone" / "private" / "fanout" / "task-1.md").read_text()
    assert " to a-8.json" not in b and "a-1.json and" in b and "a-3.json and" in b


def test_a_unit_that_left_its_workflow_with_the_anchor_alone_runs_again_after_an_app_fix(tmp_path):
    """0.52.4 (T2_AUDIT_c13 cause 3: units stopped on an app RED, wrote no seed line, and their report closed the
    workflow for good)."""
    r = _proj(tmp_path, written=1)
    rep = r / "clone" / "notes" / "reports" / "task-1.md"
    rep.parent.mkdir(parents=True)
    rep.write_text("done\nquestions: a control on the shared route is ambiguous\n")
    t0 = time.time() - 1000
    os.utime(rep, (t0,) * 2)
    assert worklist.flow_task_count(r, 0) == 1 and worklist.unit_ran(r, 0)
    (r / "app").mkdir()
    (r / "app" / "x.js").write_text("fix")
    _git(r, "add", "-A")
    subprocess.run(["git", "-C", str(r), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "fix"],
                   check=True, env={**os.environ, "GIT_COMMITTER_DATE": f"@{t0 + 10:.0f} +0000"})
    assert not worklist.unit_ran(r, 0)                   # the lead fixed the app: the unit runs again
    with rep.with_suffix(".rerun").open("a") as fh:
        fh.write(f"{rep.stat().st_mtime:.0f}\n")
    assert worklist.unit_ran(r, 0)                       # once per report
    (r / "clone" / "tasks" / "a-2.json").write_text(json.dumps({"workflow": "wf-a"}))
    rep.write_text("done\n")
    os.utime(rep, (t0 + 5,) * 2)
    assert worklist.unit_ran(r, 0)                       # two tasks: never re-opened by an app commit
