"""validation_report.py: VALIDATION.md is GREEN only when every required check's newest log is GREEN on HEAD."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from test_check_scripts import S, project  # noqa: E402

CHECKS = ("check_env", "walk_golden", "sweep", "check_tasks", "deid_scan")
FULL = "scope: full (every config route)"


def _git(root: Path, *a: str) -> str:
    return subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, check=True).stdout.strip()


def _report(root: Path) -> tuple[int, str]:
    p = subprocess.run([sys.executable, str(S / "validation_report.py")], cwd=root, capture_output=True, text=True,
                       timeout=60)
    return p.returncode, p.stdout + p.stderr


def _log(root: Path, name: str, stamp: str, build: str, result: str, warns: int = 0, scope: str = FULL) -> None:
    ev = root / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    body = [build] + ([scope] if name in ("sweep", "deid_scan") or scope != FULL else []) + [f"WARN x{i}" for i in range(warns)] + [f"RESULT: {result}"]
    (ev / f"{name}-{stamp}-1.log").write_text("\n".join(body) + "\n")


def test_green_only_on_head(tmp_path):
    root = project(tmp_path, [])
    _git(root, "init", "-q")
    _git(root, "add", "clone/config.json")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c")
    head = _git(root, "rev-parse", "HEAD")
    for n in CHECKS:  # an older RED log of each check is superseded by the newer GREEN one
        _log(root, n, "20261104T000000Z", f"build: {head[:12]}", "RED — 1 problem(s); first: old")
        _log(root, n, "20261104T010000Z", f"build: {head[:12]}", "GREEN — fine", warns=2)
    rc, out = _report(root)
    md = (root / "clone" / "VALIDATION.md").read_text()
    assert rc == 0 and out.splitlines()[-2].startswith("RESULT: GREEN"), out
    assert f"| walk_golden | GREEN | {head[:12]} | 2 |" in md and "| check_ui_text | not run |" in md, md

    # a newer GREEN log of another build, a log with no build, and recorded frames (check_ui_text, carry_over and
    # fidelity now required)
    _log(root, "sweep", "20261104T020000Z", "build: 0123456789ab", "GREEN — fine")
    _log(root, "check_env", "20261104T020000Z", "WARN build: the server reports no build sha (dev)", "GREEN — ok")
    (root / "clone" / "frames").mkdir()
    rc, out = _report(root)
    assert rc == 1 and "RESULT: RED — 5 problem(s)" in out, out
    for want in ("RED check_env: GREEN but names no build", "RED check_ui_text: not run", "RED carry_over: not run",
                 "RED fidelity: not run",
                 f"RED sweep: GREEN but tested 0123456789ab, not HEAD {head[:12]}"):
        assert want in out, out

    # a later sweep of one route is a slice: the full sweep of another build still decides (review finding)
    _log(root, "sweep", "20261104T030000Z", f"build: {head[:12]}", "GREEN — fine", scope="scope: subset (route ['/b'])")
    assert f"RED sweep: GREEN but tested 0123456789ab, not HEAD {head[:12]}" in _report(root)[1]

    # walk_golden --task / --changed is a slice: an older RED full walk still decides
    _log(root, "walk_golden", "20261104T030000Z", f"build: {head[:12]}", "RED — 1 problem(s); first: x")
    _log(root, "walk_golden", "20261104T030500Z", f"build: {head[:12]}", "GREEN — fine",
         scope="scope: subset (1 of 3 task(s); a full walk is required before DONE)")
    assert "RED walk_golden: RESULT: RED — 1 problem(s); first: x" in _report(root)[1]
    _log(root, "walk_golden", "20261104T031000Z", f"build: {head[:12]}", "GREEN — fine")  # the full walk again

    # deid: a newer scan of one page is a slice, and a full scan of another commit does not count (review finding)
    _log(root, "deid_scan", "20261104T040000Z", "build: 0123456789ab (the tree)", "GREEN — ok")
    _log(root, "deid_scan", "20261104T050000Z", f"build: {head[:12]} (the tree)", "GREEN — ok",
         scope="scope: subset (0 path(s), 1 url(s), git diff -)")
    assert f"RED deid_scan: GREEN but tested 0123456789ab, not HEAD {head[:12]}" in _report(root)[1]

    # verify_sharded's summary for HEAD is the record of the checks it runs (it tested a git archive of HEAD)
    v = root / "clone" / "evidence" / "verify"
    v.mkdir()
    lines = ["sha: x", "check_env RESULT: GREEN — ok", "walk RESULT: GREEN — ok", "tasks RESULT: GREEN — ok",
             "sweeps GREEN: 3 / 4", "deid RESULT: GREEN — ok", "pytest: exit 0: 5 passed", "RESULT: RED — x: sweep"]
    (v / f"verify-{head[:7]}.txt").write_text("\n".join(lines) + "\n")
    rc, out = _report(root)
    assert rc == 1 and "RED sweep: RESULT: RED — 3 / 4 routes GREEN" in out and "RED check_ui_text: not run" in out, out
    assert "RED check_env" not in out, out  # fixed by the CI summary

    # pytest failed: the per-check lines are GREEN but the summary's own RESULT is RED (review finding)
    (root / "tests").mkdir()
    lines[4:] = ["sweeps GREEN: 4 / 4", "deid RESULT: GREEN — ok", "pytest: exit 1: 1 failed", "RESULT: RED — x: pytest"]
    (v / f"verify-{head[:7]}.txt").unlink()
    (v / f"verify-{head[:8]}.txt").write_text("\n".join(lines) + "\n")  # --short=7 grew on an ambiguous prefix
    (root / "clone" / "frames").rmdir()
    rc, out = _report(root)
    assert rc == 1 and "RED verify_sharded: RESULT: RED — x: pytest" in out and "RED pytest: RESULT: RED" in out, out

    # all GREEN but swept only --routes: not the build's sweep, so the full-sweep log decides
    lines[1:1] = ["routes: subset (/a): not a full sweep"]
    lines[-2:] = ["pytest: exit 0: 5 passed", "RESULT: GREEN — x: all checks GREEN"]
    (v / f"verify-{head[:8]}.txt").write_text("\n".join(lines) + "\n")
    rc, out = _report(root)
    assert rc == 1 and "RED sweep: GREEN but tested 0123456789ab" in out and "RESULT: RED — 1 problem(s)" in out, out

    # pytest skipped by --pytest-workers 0 while tests/ exists ran no tests: not GREEN (review finding); a project
    # without tests/ is told "skipped (no tests/)" and pytest is then not required at all
    del lines[1]
    lines[-2:] = ["pytest: skipped (--pytest-workers 0)", "RESULT: GREEN — x: all checks GREEN"]
    (v / f"verify-{head[:8]}.txt").write_text("\n".join(lines) + "\n")
    rc, out = _report(root)
    assert rc == 1 and "RED pytest: RESULT: RED — pytest: skipped (--pytest-workers 0)" in out, out
    assert "RESULT: RED — 1 problem(s)" in out, out


def _committed(tmp_path, tasks=()) -> tuple[Path, str]:
    root = project(tmp_path, list(tasks))
    _git(root, "init", "-q")
    _git(root, "add", "clone")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c")
    return root, _git(root, "rev-parse", "HEAD")


@pytest.mark.parametrize("name, result, other_build, passes", [
    ("fidelity", "WARN — 2 warning(s); 3 same-state pair(s) scored", False, True),  # advisory: WARN passes
    ("fidelity", "GREEN — 3 same-state pair(s) scored", False, True),
    ("fidelity", "RED — 1 problem(s)", False, False),
    ("fidelity", "WARN — 2 warning(s)", True, False),
    ("fidelity", None, False, False),
    ("milestones_check", "GREEN — 1/1 task(s) with milestones", False, True),
    ("milestones_check", "WARN — x", False, False),  # not advisory
    ("milestones_check", "GREEN — 1/1 task(s) with milestones", True, False),
    ("milestones_check", None, False, False),
])
def test_fidelity_and_milestones_rows(tmp_path, name, result, other_build, passes):
    # fidelity is required once clone/frames exists, milestones_check once a task has "milestones"
    root, head = _committed(tmp_path, [{"id": "t1", "milestones": []}] if name == "milestones_check" else [])
    base = CHECKS + (("check_ui_text", "carry_over") if name == "fidelity" else ())
    for n in base:
        _log(root, n, "20261104T010000Z", f"build: {head[:12]}", "GREEN — fine")
    if name == "fidelity":
        assert _report(root)[0] == 0  # not required before clone/frames exists
        (root / "clone" / "frames").mkdir()
    if result:
        ev = root / "clone" / "evidence"
        build = "build: 0123456789ab" if other_build else f"build: {head[:12]}"
        (ev / f"{name}-20261104T020000Z-7.log").write_text("\n".join([build, "WARN a", f"RESULT: {result}"]) + "\n")
    rc, out = _report(root)
    md = (root / "clone" / "VALIDATION.md").read_text()
    assert (rc == 0) == passes and out.splitlines()[-2].startswith("RESULT: GREEN" if passes else "RESULT: RED"), out
    if not result:
        assert f"RED {name}: not run" in out, out
    elif other_build:
        assert f"RED {name}: {result.split(' — ')[0]} but tested 0123456789ab, not HEAD {head[:12]}" in out, out
    if result:  # the row reports its log, passing or not
        assert f"| {name} | {result.split(' — ')[0]}" in md, md
    if result and name == "fidelity":
        assert f"| fidelity | {result} |" in md, md


def test_milestones_check_log_names_head(tmp_path):
    # milestones.py check reads the tree, so its log names HEAD and the report counts it on HEAD
    root, head = _committed(tmp_path, [{"id": "t1", "goal": "g", "evals": []}])
    p = subprocess.run([sys.executable, str(S / "milestones.py"), "check"], cwd=root, capture_output=True, text=True,
                       timeout=60)
    assert p.returncode == 0 and f"build: {head[:12]} (the tree)" in p.stdout, p.stdout + p.stderr
    _report(root)
    md = (root / "clone" / "VALIDATION.md").read_text()
    assert f"| milestones_check | GREEN | {head[:12]} | 0 | clone/evidence/milestones_check-" in md, md


@pytest.mark.parametrize("recorded", ["trace", "config"])
def test_frame_checks_required_when_recorded_and_missing_frames_is_error(tmp_path, recorded):
    """A fresh checkout has no clone/frames (git-ignored): a recorded build must not drop check_ui_text and
    carry_over silently; missing frames are an ERROR."""
    root = project(tmp_path, [])
    if recorded == "trace":
        (root / "clone" / "trace").mkdir()
        (root / "clone" / "trace" / "screens.md").write_text("home | / | rec1_t00001 | home\n")
    else:
        cfg = json.loads((root / "clone" / "config.json").read_text())
        (root / "clone" / "config.json").write_text(json.dumps({**cfg, "recordings": ["inputs/visit.mp4"]}))
    _git(root, "init", "-q")
    _git(root, "add", "clone")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c")
    head = _git(root, "rev-parse", "HEAD")
    for n in CHECKS + ("check_ui_text", "carry_over", "fidelity"):
        _log(root, n, "20261104T010000Z", f"build: {head[:12]}", "GREEN — fine")
    rc, out = _report(root)
    assert rc == 1, out
    for n in ("check_ui_text", "carry_over"):
        assert f"RED {n}: ERROR — no clone/frames" in out, out
