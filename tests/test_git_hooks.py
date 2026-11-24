"""git_hooks.py: pre-commit and commit-msg block an API key inside git itself, never rewrite a file, and fail closed."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_release_scripts import SCRIPTS, git, make_project  # noqa: E402


def hooks(proj: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPTS / "git_hooks.py"), *args], cwd=proj, capture_output=True,
                          text=True, timeout=60)


def try_commit(proj: Path, msg: str, **files: str) -> subprocess.CompletedProcess:
    for name, text in files.items():
        (proj / name).write_text(text)
        git(proj, "add", "--", name)
    return subprocess.run(["git", "-C", str(proj), "commit", "-q", "-m", msg], capture_output=True, text=True,
                          timeout=120)


FAKE_KEY = "sk-ant-" + "api03-" + "FAKE" * 10


@pytest.fixture
def proj(tmp_path):
    return make_project(tmp_path / "p")


def test_check_is_red_before_install_and_green_after(proj):
    assert "RESULT: RED" in hooks(proj, "check").stdout
    r = hooks(proj, "install")
    assert "RESULT: GREEN" in r.stdout, r.stdout + r.stderr
    assert "RESULT: GREEN" in hooks(proj, "check").stdout


@pytest.mark.parametrize("msg,files,blocked", [
    ("add notes", {"notes.md": f"key {FAKE_KEY}\n"}, True),       # a key in a staged file
    (f"notes {FAKE_KEY}", {"notes.md": "synthetic\n"}, True),     # a key in the message
    ("add notes", {"notes.md": "patient Quarringford, H. called\n"}, False),  # a recorded value commits as it is
])
def test_hooks_block_api_keys_in_commits(proj, msg, files, blocked):
    assert "RESULT: GREEN" in hooks(proj, "install").stdout
    head = git(proj, "rev-parse", "HEAD")
    r = try_commit(proj, msg, **files)
    assert (r.returncode != 0) == blocked, r.stderr
    assert (git(proj, "rev-parse", "HEAD") == head) == blocked
    assert FAKE_KEY not in r.stderr
    if not blocked:
        assert git(proj, "show", "HEAD:notes.md") + "\n" == files["notes.md"]


def test_existing_hook_is_kept_and_runs_first(proj):
    d = proj / ".git" / "hooks"
    d.mkdir(exist_ok=True)
    (d / "pre-commit").write_text("#!/bin/sh\necho local-ran >&2\nexit 0\n")
    (d / "pre-commit").chmod(0o755)
    assert "RESULT: GREEN" in hooks(proj, "install").stdout
    assert (d / "pre-commit.local").exists()
    r = try_commit(proj, "ok", **{"a.md": "fine\n"})
    assert r.returncode == 0 and "local-ran" in r.stderr


def test_hook_fails_closed_when_the_scanner_is_gone(proj):
    assert "RESULT: GREEN" in hooks(proj, "install").stdout
    h = proj / ".git" / "hooks" / "pre-commit"
    h.write_text(h.read_text().replace(str(SCRIPTS / "ship_check.py"), "/nonexistent/ship_check.py"))
    r = try_commit(proj, "ok", **{"a.md": "fine\n"})
    assert r.returncode != 0 and "re-run git_hooks.py install" in r.stderr
    assert "RESULT: RED" in hooks(proj, "check").stdout


def test_hook_in_a_linked_worktree_scans_that_worktrees_staged_blobs(proj, tmp_path):
    """The hook scans what is staged in the worktree being committed, not the main checkout's copy of the same path."""
    assert "RESULT: GREEN" in hooks(proj, "install").stdout
    assert try_commit(proj, "base", **{"a.md": "fine\n"}).returncode == 0
    wt = tmp_path / "wt"
    git(proj, "worktree", "add", "-q", "-b", "unit", str(wt))
    r = try_commit(wt, "new screen", **{"screen.md": "synthetic\n"})  # a new file: absent from the main checkout
    assert r.returncode == 0, r.stderr
    head = git(wt, "rev-parse", "HEAD")
    r = try_commit(wt, "edit", **{"a.md": f"key {FAKE_KEY}\n"})  # main's a.md is still clean
    assert r.returncode != 0 and git(wt, "rev-parse", "HEAD") == head, r.stderr
    assert FAKE_KEY not in r.stderr
    git(wt, "reset", "-q")  # `commit -a` stages into a temporary index that git hands the hook
    r = subprocess.run(["git", "-C", str(wt), "commit", "-qam", "edit"], capture_output=True, text=True, timeout=120)
    assert r.returncode != 0 and git(wt, "rev-parse", "HEAD") == head, r.stderr
