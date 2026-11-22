"""git_hooks.py: pre-commit and commit-msg block personal data inside git itself, and fail closed."""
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


@pytest.fixture
def proj(tmp_path):
    p = make_project(tmp_path / "p", {"personal_data_file": "clone/personal_data.txt"})
    (p / "clone" / "personal_data.txt").write_text("Quarringford\n")
    with (p / ".gitignore").open("a") as fh:
        fh.write("clone/personal_data.txt\n")
    git(p, "add", ".gitignore")
    git(p, "commit", "-q", "-m", "ignore terms")
    return p


def test_check_is_red_before_install_and_green_after(proj):
    assert "RESULT: RED" in hooks(proj, "check").stdout
    r = hooks(proj, "install")
    assert "RESULT: GREEN" in r.stdout, r.stdout + r.stderr
    assert "RESULT: GREEN" in hooks(proj, "check").stdout


@pytest.mark.parametrize("msg,files,blocked", [
    ("add notes", {"notes.md": "patient Quarringford, H. called\n"}, True),  # term in a staged file
    ("add notes", {"chart_quarringford.md": "synthetic\n"}, True),  # term in a staged file name
    ("notes for Quarringford", {"notes.md": "synthetic\n"}, True),  # term in the message
    ("notes for Quarrinford", {"notes.md": "synthetic\n"}, True),  # one OCR slip in the message
    ("add notes", {"notes.md": "synthetic patient Doe\n"}, False),
])
def test_hooks_block_personal_data_in_commits(proj, msg, files, blocked):
    assert "RESULT: GREEN" in hooks(proj, "install").stdout
    head = git(proj, "rev-parse", "HEAD")
    r = try_commit(proj, msg, **files)
    assert (r.returncode != 0) == blocked, r.stderr
    assert (git(proj, "rev-parse", "HEAD") == head) == blocked
    assert "Quarringford" not in r.stderr and "quarringford" not in r.stderr.lower().replace("chart_", "")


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
    h.write_text(h.read_text().replace(str(SCRIPTS / "deid_scan.py"), "/nonexistent/deid_scan.py"))
    r = try_commit(proj, "ok", **{"a.md": "fine\n"})
    assert r.returncode != 0 and "re-run git_hooks.py install" in r.stderr
    assert "RESULT: RED" in hooks(proj, "check").stdout


@pytest.mark.parametrize("case", ["scan_silent", "carry_silent", "partly_staged"])
def test_pre_commit_fails_closed_unless_each_check_says_green_on_the_committed_bytes(proj, tmp_path, case):
    """A scanner that prints no RESULT (a crash) fails the commit, and carry_over reads the committed bytes, not the
    working copies, so a partly staged file is checked on what is committed."""
    assert "RESULT: GREEN" in hooks(proj, "install").stdout
    (proj / "clone" / "frames" / "v1").mkdir(parents=True, exist_ok=True)
    (proj / "clone" / "frames" / "v1" / "index.json").write_text("{}")
    with (proj / ".gitignore").open("a") as fh:
        fh.write("clone/frames/\n")
    git(proj, "add", ".gitignore")
    silent = tmp_path / "silent.py"
    silent.write_text("import sys\nsys.exit(0)\n")
    h = proj / ".git" / "hooks" / "pre-commit"
    if case == "scan_silent":
        h.write_text(h.read_text().replace(str(SCRIPTS / "deid_scan.py"), str(silent)))
    if case == "carry_silent":
        h.write_text(h.read_text().replace(str(SCRIPTS / "carry_over.py"), str(silent)))
    head = git(proj, "rev-parse", "HEAD")
    if case == "partly_staged":
        (proj / "a.md").write_text("fine\n")
        git(proj, "add", "a.md")
        (proj / "a.md").write_text("fine\nchanged after staging\n")
        r = subprocess.run(["git", "-C", str(proj), "commit", "-q", "-m", "ok"], capture_output=True, text=True,
                           timeout=120)
        assert "partly staged" in r.stderr
    else:
        r = try_commit(proj, "ok", **{"a.md": "fine\n"})
    assert r.returncode != 0 and git(proj, "rev-parse", "HEAD") == head, r.stderr


def test_hook_in_a_linked_worktree_scans_that_worktrees_staged_blobs(proj, tmp_path):
    """A builder worktree has no terms file (it is git-ignored); the hook reads it from the main project and scans
    what is staged in the worktree, not the main checkout's copy of the same path."""
    assert "RESULT: GREEN" in hooks(proj, "install").stdout
    assert try_commit(proj, "base", **{"a.md": "fine\n"}).returncode == 0
    wt = tmp_path / "wt"
    git(proj, "worktree", "add", "-q", "-b", "unit", str(wt))
    r = try_commit(wt, "new screen", **{"screen.md": "synthetic\n"})  # a new file: absent from the main checkout
    assert r.returncode == 0, r.stderr
    head = git(wt, "rev-parse", "HEAD")
    r = try_commit(wt, "edit", **{"a.md": "patient Quarringford\n"})  # main's a.md is still clean
    assert r.returncode != 0 and git(wt, "rev-parse", "HEAD") == head, r.stderr
    assert "quarringford" not in r.stderr.lower()
    git(wt, "reset", "-q")  # `commit -a` stages into a temporary index that git hands the hook
    r = subprocess.run(["git", "-C", str(wt), "commit", "-qam", "edit"], capture_output=True, text=True, timeout=120)
    assert r.returncode != 0 and git(wt, "rev-parse", "HEAD") == head, r.stderr


@pytest.mark.parametrize("shipped, pick", [
    (SCRIPTS / "walk_golden.py", r"\b[a-z]{7,}\b"),
    # the template's synthetic NAMES line: solo-2's scaffold commit was blocked on it (the exemption pointed one
    # directory too shallow, so no template file was exempt)
    (SCRIPTS.parents[1] / "build-environment" / "assets" / "app-template" / "server.py", r"\b[A-Z][a-z]{5,}(?=\")"),
])
def test_a_line_the_plugin_ships_is_not_matched_but_a_changed_copy_is(proj, shipped, pick):
    """Template and replay-tool lines hold nothing from the recordings: a listed term that one of them happens to
    contain (or fuzzily resemble) must not block the scaffold commit; the same line edited by the build still does."""
    import re
    line = next(ln for ln in shipped.read_text().splitlines()
                if ln.strip() and re.search(pick, ln) and len(ln) < 160)
    term = re.search(pick, line).group(0).lower()
    (proj / "clone" / "personal_data.txt").write_text(term.capitalize() + "\n")
    assert "RESULT: GREEN" in hooks(proj, "install").stdout
    assert try_commit(proj, "scaffold", **{"tool.py": line + "\n"}).returncode == 0
    r = try_commit(proj, "build", **{"tool.py": line + "\n" + line.rstrip() + "  # x\n"})
    assert r.returncode != 0 and term not in r.stderr


def test_pre_commit_forwards_report_only_id_and_brand_lines(proj, tmp_path):
    """REVIEW_0523 P1-4: carry_over --brands-report-only logs an id-scheme hit as `ID ...`, but the hook forwarded
    only `BRAND ` lines, so the lead never saw it until the privacy gate held DONE."""
    assert "RESULT: GREEN" in hooks(proj, "install").stdout
    (proj / "clone" / "frames" / "v1").mkdir(parents=True, exist_ok=True)   # the check runs only on a recorded project
    (proj / "clone" / "frames" / "v1" / "index.json").write_text("{}")
    with (proj / ".gitignore").open("a") as fh:
        fh.write("clone/frames/\n")
    git(proj, "add", ".gitignore")
    fake = tmp_path / "fake_carry.py"
    fake.write_text("print('ID data/seed.json:1: recorded id scheme reused')\nprint('BRAND app/x.html:2: brand')\n"
                    "print('RESULT: GREEN')\n")
    h = proj / ".git" / "hooks" / "pre-commit"
    h.write_text(h.read_text().replace(str(SCRIPTS / "carry_over.py"), str(fake)))
    r = try_commit(proj, "ok", **{"a.md": "fine\n"})
    assert r.returncode == 0, r.stderr
    assert "bench-clone: id: data/seed.json:1: recorded id scheme reused" in r.stderr
    assert "bench-clone: brand: app/x.html:2" in r.stderr
