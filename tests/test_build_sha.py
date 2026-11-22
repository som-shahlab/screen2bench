"""Every check log names the build it tested: build_note WARNs on no sha or a stale server; the app template
reports its git HEAD when BUILD_SHA is unset."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from test_check_scripts import S  # noqa: E402,F401  (puts the scripts dir on sys.path)

from bench_common import build_note  # noqa: E402

TEMPLATE = HERE.parent / "bench-clone" / "skills" / "build-environment" / "assets" / "app-template" / "server.py"


def _repo(tmp_path: Path) -> tuple[Path, str]:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    git = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True, text=True,
                                    env=env).stdout.strip()
    git("init", "-q")
    (tmp_path / "a.txt").write_text("1")
    (tmp_path / "clone").mkdir()
    (tmp_path / "clone" / "config.json").write_text("{}")
    git("add", "a.txt", "clone/config.json")
    git("commit", "-qm", "c1")
    return tmp_path, git("rev-parse", "HEAD")


def test_build_note_branches(tmp_path):
    root, head = _repo(tmp_path)
    assert build_note(root, {"sha": head}) == f"build: {head}"
    assert build_note(root, {"sha": head[:7]}) == f"build: {head[:7]}"
    assert build_note(root, {"sha": "dev"}).startswith("WARN build: the server reports no build sha (dev)")
    assert build_note(root, {}).startswith("WARN build: the server reports no build sha (none)")
    stale = build_note(root, {"sha": "0123456789abcdef"})
    assert stale.startswith("WARN build: the server serves 0123456789abcdef but the project HEAD is " + head[:12])
    # the server's +dirty mark counts a note edit too; only an app file differing from HEAD makes the line dirty (0.51)
    assert build_note(root, {"sha": head + "+dirty"}) == f"build: {head}"
    (root / "a.txt").write_text("2")  # tracked change, server started on HEAD before it
    assert build_note(root, {"sha": head}).endswith("(uncommitted changes: commit before citing this log)")


def test_exported_tree_inside_the_repo(tmp_path):
    # a `git archive` tree unpacked inside a repo (as verify trees once were, under clone/evidence/): the outer HEAD and
    # dirtiness are not the tree's; the server's BUILD_SHA is the only truth there
    root, head = _repo(tmp_path)
    (root / ".gitignore").write_text("clone/evidence/\n")
    tree = root / "clone" / "evidence" / "verify" / "tree-abc1234"
    (tree / "clone").mkdir(parents=True)
    (tree / "clone" / "config.json").write_text("{}")
    (root / "a.txt").write_text("edited in the working repo")
    assert build_note(tree, {"sha": "abc1234"}) == "build: abc1234"


def test_template_reads_git_head(tmp_path, monkeypatch):
    root, head = _repo(tmp_path)
    (root / "server.py").write_text(TEMPLATE.read_text())
    subprocess.run(["git", "-C", str(root), "add", "server.py"], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c2"],
                   check=True)
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    monkeypatch.delenv("BUILD_SHA", raising=False)
    spec = importlib.util.spec_from_file_location("tmpl_server", root / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.BUILD_SHA == head
    assert mod._git_sha() == head
    (root / "server.py").write_text(TEMPLATE.read_text() + "\n# edit\n")
    assert mod._git_sha() == head + "+dirty"
