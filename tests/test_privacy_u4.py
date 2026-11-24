"""intake.py (hooks installed and checked, never-ship .gitignore, idempotent). Fixture values are invented."""
from __future__ import annotations

import json

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_release_scripts import SCRIPTS, git  # noqa: E402

SKILLS = SCRIPTS.parent.parent
INTAKE = SKILLS / "clone-from-videos" / "scripts" / "intake.py"
NEVER = ["clone/frames/", "clone/raw/", "clone/evidence/", "clone/private/", "clone/NOW.md", "clone/notes/", "inputs/",
         "recordings/", ".trash/", "*.mp4", "*.mov", "*.webm"]


def run(cmd, cwd, **kw) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, timeout=300, **kw)


def intake(proj: Path, *args: str) -> subprocess.CompletedProcess:
    return run([sys.executable, INTAKE, "--project", proj, *args], proj.parent)


@pytest.fixture
def fresh(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    git(p, "init", "-q", "-b", "main")
    return p


# ------------------------------------------------------------------ intake
def test_intake_installs_hooks_checks_them_and_is_idempotent(fresh):
    r = intake(fresh, "--mode", "create", "--budget-usd", "0")
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(r.stdout.strip().splitlines()) <= 10
    chk = run([sys.executable, SCRIPTS / "git_hooks.py", "check"], fresh)
    assert "RESULT: GREEN" in chk.stdout, chk.stdout
    ignore = (fresh / ".gitignore").read_text().splitlines()
    assert [e for e in NEVER if e not in ignore] == []
    cfg = json.loads((fresh / "clone" / "config.json").read_text())
    assert cfg["mode"] == "create" and cfg["budget_usd"] == 0
    assert git(fresh, "ls-files").split() == [".gitignore", "clone/config.json"]  # the first commit: nothing else
    head, files = git(fresh, "rev-parse", "HEAD"), {p: p.read_bytes() for p in (fresh / ".gitignore",
                                                                               fresh / "clone" / "config.json")}
    r2 = intake(fresh, "--mode", "create", "--budget-usd", "0")
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert git(fresh, "rev-parse", "HEAD") == head
    assert files == {p: p.read_bytes() for p in files}
    assert git(fresh, "status", "--porcelain", "--untracked-files=no") == ""


def test_intake_keeps_existing_config_values(fresh):
    assert intake(fresh, "--concurrency", "5").returncode == 0
    assert intake(fresh, "--mode", "port").returncode == 0
    cfg = json.loads((fresh / "clone" / "config.json").read_text())
    assert (cfg["concurrency"], cfg["mode"]) == (5, "port")


def test_the_concurrency_intake_writes_is_the_cap_the_workflows_get(fresh, tmp_path):
    """The defaults' Workflow concurrency goes through intake into config.json and comes out of next.py as the build
    workflow's cap, also after prompt_intake.py merges a request that names no limit (its default 8 never overrides)."""
    assert intake(fresh, "--concurrency", "4").returncode == 0
    req = tmp_path / "request.txt"
    req.write_text("Clone the app in recordings/tour.webm.\n")
    nxt = INTAKE.parent / "next.py"
    pi = run([sys.executable, INTAKE.parent / "prompt_intake.py", req, "--project", fresh,
              "--config", fresh / "clone" / "config.json"], fresh)
    assert pi.returncode == 0, pi.stdout + pi.stderr
    r = run([sys.executable, nxt, fresh, "--workflow-args"], fresh)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["cap"] == 4
    assert intake(fresh, "--agent-cap", "2").returncode == 0      # the 0.6.0 flag name sets the same key
    assert json.loads((fresh / "clone" / "config.json").read_text())["concurrency"] == 2


def test_intake_exits_nonzero_when_hooks_cannot_be_installed(fresh):
    hooks = fresh / ".git" / "hooks"
    hooks.chmod(0o555)
    try:
        r = intake(fresh)
    finally:
        hooks.chmod(0o755)
    assert r.returncode != 0, r.stdout
    assert "GREEN" not in r.stdout.splitlines()[0]
    assert run(["git", "rev-parse", "--verify", "-q", "HEAD"], fresh).returncode != 0  # no commit without hooks
