"""Same-files reuse (scripts/same_run.py): reach.py and check_tasks.py print their last result when no file but
notes changed since it, rather than rerunning on unchanged files; --again runs them anyway."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone" / "skills"
sys.path.insert(0, str(PLUGIN / "clone-from-videos" / "scripts"))
sys.path.insert(0, str(PLUGIN / "validate-benchmark" / "scripts"))
import reach  # noqa: E402
import same_run  # noqa: E402


def git(r, *a):
    return subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", *a], cwd=r, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "ws"
    (r / "app").mkdir(parents=True)
    (r / "app" / "a.js").write_text("// T01\n")
    (r / "STATUS.md").write_text("# Status\n")
    (r / ".gitignore").write_text("clone/evidence/\n")
    git(r, "init", "-q")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "init")
    return r


def test_the_key_ignores_notes_and_follows_app_seed_and_task_files(root):
    k = same_run.key(root, "reach", [300], [])
    (root / "STATUS.md").write_text("# Status\nmore notes\n")
    (root / "clone" / "evidence").mkdir(parents=True)
    (root / "clone" / "evidence" / "x.log").write_text("1\n")
    assert same_run.key(root, "reach", [300], []) == k
    assert same_run.key(root, "reach", [600], []) != k                      # other arguments, other run
    (root / "app" / "a.js").write_text("// T01 changed\n")
    assert same_run.key(root, "reach", [300], []) != k


@pytest.fixture
def crawls(root, monkeypatch):
    n = []

    def fake(r, base, out, crawl_log, wall_s):
        n.append(1)
        out += ["reach: 1/1 listed screens reachable by clicking from /", "RESULT: GREEN"]
        crawl_log.append("page /")
        import built
        built.write(r, {"T01": {"built": True, "share": 1.0}})
        return 0
    monkeypatch.setattr(reach, "_check", fake)
    return n


def test_reach_on_the_same_files_prints_the_last_result_and_again_crawls(root, crawls, capsys):
    args = [str(root), "--base-url", "http://127.0.0.1:1"]
    assert reach.main(args) == 0 and reach.main(args) == 0 and len(crawls) == 1
    assert "same files: reach ran at" in capsys.readouterr().out
    assert reach.main(args + ["--again"]) == 0 and len(crawls) == 2
    (root / "app" / "a.js").write_text("// T01 v2\n")
    assert reach.main(args) == 0 and len(crawls) == 3


def test_a_notes_only_commit_after_a_crawl_gets_its_built_verdict_for_the_hold(root, crawls):
    args = [str(root), "--base-url", "http://127.0.0.1:1"]
    reach.main(args)
    (root / "STATUS.md").write_text("# Status\nnotes\n")
    git(root, "commit", "-qam", "notes")
    reach.main(args)
    head = git(root, "rev-parse", "HEAD")
    assert len(crawls) == 1 and (root / "clone" / "evidence" / f"built-{head}.json").is_file()


def test_a_run_that_never_crawled_is_not_reused(root, monkeypatch):
    n = []

    def down(r, base, out, crawl_log, wall_s):
        n.append(1)
        return 1
    monkeypatch.setattr(reach, "_check", down)
    args = [str(root), "--base-url", "http://127.0.0.1:1"]
    reach.main(args)
    reach.main(args)
    assert len(n) == 2




def test_check_tasks_on_the_same_files_prints_the_last_result(root, monkeypatch, capsys):
    """check_tasks keeps the reuse: the same files, server and build line print the last run verbatim."""
    import check_tasks as ct
    ran = []

    class Stop(Exception):
        pass

    class Env:
        def __init__(self, url, timeout=None):
            pass

        def health(self):
            return {}

    def log(*a, **k):
        ran.append(1)
        raise Stop
    (root / "clone").mkdir(exist_ok=True)
    (root / "clone" / "config.json").write_text(json.dumps({"base_url": "http://127.0.0.1:1"}))
    monkeypatch.setattr(ct, "find_root", lambda: root)
    monkeypatch.setattr(ct, "load_task_files", lambda r, ids: [])
    monkeypatch.setattr(ct, "Env", Env)
    monkeypatch.setattr(ct, "Log", log)
    ns = ct.argparse.Namespace(task=None, quick=False)
    k, mod = ct._reuse(root, ns, "http://127.0.0.1:1", ct.build_note(root, {}))
    red = ["RED wf-1: x", "RESULT: RED — 1 problem(s); first: wf-1: x"]
    mod.save(root, "check_tasks", k, 1, red)
    assert ct.main([]) == 1 and not ran
    out = capsys.readouterr().out
    assert all(ln in out for ln in red)  # the RESULT line worklist reads, verbatim
    log_f = max((root / "clone" / "evidence").glob("check_tasks-*.log"), key=lambda f: f.stat().st_mtime)
    assert log_f.read_text().splitlines() == red
    assert ct._reuse(root, ns, "http://127.0.0.1:2", ct.build_note(root, {}))[0] != k     # another server
    assert ct._reuse(root, ns, "http://127.0.0.1:1", "build: abc1234")[0] != k           # another build
    assert ct._reuse(root, ct.argparse.Namespace(task=None, quick=True), "http://127.0.0.1:1",
                     ct.build_note(root, {}))[0] != k                                     # a quick run is another run
    with pytest.raises(Stop):
        ct.main(["--again"])
    assert ran
