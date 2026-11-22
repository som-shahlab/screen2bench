"""commit_units.sh: parallel units commit their own files in one shared checkout, under a lock, through the
personal-data hooks, and never sweep in a file someone else staged."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_release_scripts import SCRIPTS, git, make_project  # noqa: E402

CU = SCRIPTS / "commit_units.sh"
TERMS = "Quarringford\n40417733\n"  # a surname and an MRN, as the personal-data file lists them


def cu(proj: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(CU), *args], cwd=cwd or proj, capture_output=True, text=True, timeout=300)


def files_in(proj: Path, rev: str = "HEAD") -> list[str]:
    return git(proj, "show", "--format=", "--name-only", "--no-renames", rev).splitlines()


@pytest.fixture
def proj(tmp_path):
    p = make_project(tmp_path / "p")
    (p / "clone" / "personal_data.txt").write_text(TERMS)
    r = subprocess.run([sys.executable, str(SCRIPTS / "git_hooks.py"), "install"], cwd=p, capture_output=True,
                       text=True, timeout=60)
    assert "RESULT: GREEN" in r.stdout, r.stdout + r.stderr
    (p / "app" / "screens").mkdir(parents=True)
    return p


def test_four_parallel_units_commit_only_their_own_files(proj):
    for i in range(4):
        (proj / "app" / "screens" / f"s{i}.js").write_text(f"export const s{i} = {i};\n")
    (proj / "notes.md").write_text("someone else's file\n")
    git(proj, "add", "notes.md")  # staged by another process: must not ride along in any unit commit
    (proj / "app" / "stray.js").write_text("untracked, owned by no unit\n")
    head = git(proj, "rev-parse", "HEAD")
    procs = [subprocess.Popen(["bash", str(CU), f"u{i}", f"app/screens/s{i}.js"], cwd=proj, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) for i in range(4)]
    outs = [p.communicate(timeout=300) for p in procs]
    assert [p.returncode for p in procs] == [0] * 4, outs
    for out, err in outs:
        assert len(out.splitlines()) == 1 and out.startswith("COMMITTED ") and out.rstrip().endswith(" 1 files"), out
        assert "index.lock" not in out + err
    subjects = git(proj, "log", "--format=%s", f"{head}..HEAD").splitlines()
    assert sorted(subjects) == [f"unit:u{i}" for i in range(4)]
    for rev in git(proj, "log", "--format=%H", f"{head}..HEAD").splitlines():
        unit = git(proj, "log", "-1", "--format=%s", rev).split(":")[1]
        assert files_in(proj, rev) == [f"app/screens/s{unit[1:]}.js"]
    assert git(proj, "diff", "--cached", "--name-only") == "notes.md"  # still staged, still uncommitted
    assert "?? app/stray.js" in git(proj, "status", "--porcelain")


def test_nothing_changed_is_nothing(proj):
    (proj / "app" / "screens" / "a.js").write_text("export const a = 1;\n")
    assert cu(proj, "screen-a", "app/screens/a.js").stdout.startswith("COMMITTED ")
    r = cu(proj, "screen-a", "app/screens/a.js")
    assert (r.returncode, r.stdout) == (0, "NOTHING screen-a\n")


def test_folder_owner_commits_new_changed_and_deleted_files_from_a_subfolder(proj):
    d = proj / "app" / "screens"
    (d / "a.js").write_text("1\n")
    (d / "b.js").write_text("1\n")
    assert cu(proj, "first", "app/screens").returncode == 0
    (d / "a.js").write_text("2\n")
    git(proj, "mv", "app/screens/b.js", "app/screens/c.js")
    r = cu(proj, "second", "screens", cwd=proj / "app")  # relative to the caller's folder
    assert r.stdout.startswith("COMMITTED ") and r.stdout.rstrip().endswith(" 3 files"), r.stdout
    assert "usage: git" not in r.stdout + r.stderr  # ls-files has no --pathspec-from-file: a usage dump per commit
    assert sorted(files_in(proj)) == ["app/screens/a.js", "app/screens/b.js", "app/screens/c.js"]


@pytest.mark.parametrize("owned", ["../outside.js", ".", "/etc/hosts"])
def test_foreign_owned_path_is_refused(proj, owned):
    (proj / "app" / "screens" / "a.js").write_text("1\n")
    head = git(proj, "rev-parse", "HEAD")
    r = cu(proj, "u0", "app/screens/a.js", owned)
    assert r.returncode == 1 and r.stdout.startswith("REFUSED owned path") and len(r.stdout.splitlines()) == 1
    assert git(proj, "rev-parse", "HEAD") == head and git(proj, "diff", "--cached", "--name-only") == ""


@pytest.mark.parametrize("plant", ["patient Quarringford, H. called\n", "MRN: 40417733\n"])
def test_planted_identifier_is_blocked_by_the_deid_hook(proj, plant):
    (proj / "app" / "screens" / "a.js").write_text(f"// {plant}")
    head = git(proj, "rev-parse", "HEAD")
    r = cu(proj, "screen-a", "app/screens/a.js")
    assert r.returncode == 1 and r.stdout.startswith("REFUSED personal-data hook blocked the commit"), r.stdout
    assert "Quarringford" not in r.stdout and "40417733" not in r.stdout  # names the place, never the value
    assert git(proj, "rev-parse", "HEAD") == head
    assert git(proj, "diff", "--cached", "--name-only") == ""  # the index is put back for the next unit


@pytest.mark.parametrize("tamper", ["edited", "marker-only", "missing"])
def test_refuses_hooks_that_are_not_exactly_git_hooks_output(proj, tamper):
    h = proj / ".git" / "hooks" / "pre-commit"
    if tamper == "missing":
        h.unlink()
    else:  # a hook that keeps the marker line but skips the scan passed the old grep
        keep = "\n".join(h.read_text().splitlines()[:2]) if tamper == "marker-only" else h.read_text()
        h.write_text(keep + "\nexit 0\n" if tamper == "marker-only" else keep.replace("exit 1", "exit 0"))
    (proj / "app" / "screens" / "a.js").write_text("1\n")
    head = git(proj, "rev-parse", "HEAD")
    r = cu(proj, "screen-a", "app/screens/a.js")
    assert r.returncode == 1 and "git_hooks.py install" in r.stdout and git(proj, "rev-parse", "HEAD") == head, r.stdout


def test_refuses_a_hooks_path_outside_the_git_dir(proj, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    git(proj, "config", "core.hooksPath", str(other))
    (proj / "app" / "screens" / "a.js").write_text("1\n")
    r = cu(proj, "screen-a", "app/screens/a.js")
    assert r.returncode == 1 and r.stdout.startswith("REFUSED core.hooksPath points outside"), r.stdout


def test_inherited_git_env_is_ignored(proj, tmp_path):
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    git(decoy, "init", "-q")
    (proj / "app" / "screens" / "a.js").write_text("1\n")
    env = {**os.environ, "GIT_DIR": str(decoy / ".git"), "GIT_INDEX_FILE": str(tmp_path / "idx"),
           "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": "/dev/null",
           "GIT_CONFIG_PARAMETERS": "'core.hooksPath'='/dev/null'"}
    r = subprocess.run(["bash", str(CU), "screen-a", "app/screens/a.js"], cwd=proj, env=env, capture_output=True,
                       text=True, timeout=300)
    assert r.stdout.startswith("COMMITTED "), r.stdout + r.stderr
    assert files_in(proj) == ["app/screens/a.js"]


def test_a_forged_lock_variable_does_not_skip_the_lock(proj):
    lock = proj / ".git" / "bench-units.lock"
    holder = subprocess.Popen([sys.executable, "-c", (
        "import fcntl, os, sys, time; fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT); "
        "fcntl.flock(fd, fcntl.LOCK_EX); print('held', flush=True); time.sleep(60)"), str(lock)],
        stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        (proj / "app" / "screens" / "a.js").write_text("1\n")
        env = {**os.environ, "BENCH_UNITS_LOCKED": "1", "BENCH_UNITS_LOCK_TIMEOUT": "1"}
        r = subprocess.run(["bash", str(CU), "screen-a", "app/screens/a.js"], cwd=proj, env=env,
                           capture_output=True, text=True, timeout=120)
        assert r.returncode == 1 and r.stdout.startswith("REFUSED lock"), r.stdout
    finally:
        holder.kill()
        holder.wait()


def test_refuses_conflict_markers(proj):
    (proj / "app" / "screens" / "a.js").write_text("<<<<<<< HEAD\na\n=======\nb\n>>>>>>> x\n")
    r = cu(proj, "screen-a", "app/screens/a.js")
    assert r.returncode == 1 and r.stdout.startswith("REFUSED conflict marker in app/screens/a.js")
    assert git(proj, "diff", "--cached", "--name-only") == ""


@pytest.mark.parametrize("args", [[], ["only-id"], ["bad id", "a.js"], ["../x", "a.js"]])
def test_bad_usage(proj, args):
    r = cu(proj, *args)
    assert r.returncode == 2 and r.stdout.startswith("REFUSED ")


FAKE_KEY = "sk-ant-api03-" + "Zq7_xK2-mW9pL4vB8nR1tY6cH3jD5fG0aS2eU7iO"  # 40 fake chars


def test_planted_api_key_is_refused_without_echoing_it(proj):
    (proj / "app" / "screens" / "a.js").write_text(f"const ok = 1;\nconst key = '{FAKE_KEY}';\n")
    head = git(proj, "rev-parse", "HEAD")
    r = cu(proj, "screen-a", "app/screens/a.js")
    assert r.returncode == 1 and r.stdout.startswith("REFUSED personal-data hook blocked the commit"), r.stdout
    assert "app/screens/a.js:2: API key (sk-ant-...)" in r.stdout
    assert "sk-ant-api03" not in r.stdout + r.stderr and FAKE_KEY[13:] not in r.stdout + r.stderr
    assert git(proj, "rev-parse", "HEAD") == head and git(proj, "diff", "--cached", "--name-only") == ""


def test_pre_commit_hook_blocks_an_api_key_in_a_raw_commit(proj):
    (proj / "notes.md").write_text(f"line one\nexport ANTHROPIC_API_KEY={FAKE_KEY}\n")
    git(proj, "add", "notes.md")
    head = git(proj, "rev-parse", "HEAD")
    r = subprocess.run(["git", "-C", str(proj), "commit", "-q", "-m", "notes"], capture_output=True, text=True,
                       timeout=120)
    assert r.returncode != 0 and "notes.md:2: API key (sk-ant-...)" in r.stderr, r.stderr
    assert "sk-ant-api03" not in r.stderr and FAKE_KEY[13:] not in r.stderr
    assert git(proj, "rev-parse", "HEAD") == head


def test_full_scan_finds_an_api_key_in_history(proj):
    """The sandbox probe committed a fake key and a full scan of tree and history came back GREEN."""
    f = proj / "app" / "screens" / "a.js"
    f.write_text(f"const key = '{FAKE_KEY}';\n")
    git(proj, "add", "app/screens/a.js")
    git(proj, "commit", "-q", "--no-verify", "-m", "planted past the hooks")
    f.write_text("const key = process.env.KEY;\n")
    git(proj, "add", "app/screens/a.js")
    git(proj, "commit", "-q", "-m", "key removed")
    r = subprocess.run([sys.executable, str(SCRIPTS / "deid_scan.py")], cwd=proj, capture_output=True, text=True,
                       timeout=300)
    out = r.stdout + r.stderr + "".join(p.read_text() for p in (proj / "clone" / "evidence").glob("deid_scan-*.log"))
    assert r.returncode == 1 and "app/screens/a.js:1: API key (sk-ant-...)" in out, r.stdout
    assert FAKE_KEY[13:] not in out


def test_hooks_check_is_red_when_the_key_matcher_misses(proj, tmp_path):
    """`git_hooks.py check` runs the installed scanner's own matcher on a fake key."""
    import shutil
    copy = tmp_path / "scripts"
    shutil.copytree(SCRIPTS, copy, ignore=shutil.ignore_patterns("__pycache__"))
    d = copy / "deid_scan.py"
    d.write_text(d.read_text().replace('SECRET = re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}")',
                                       'SECRET = re.compile(r"sk-ant-[A-Za-z0-9_-]{200,}")'))
    run = lambda *a: subprocess.run([sys.executable, str(copy / "git_hooks.py"), *a], cwd=proj, capture_output=True,
                                    text=True, timeout=60).stdout
    out = run("install")
    assert "RESULT: RED" in out and "missed a fake key" in out, out
    assert "RESULT: RED" in run("check")


@pytest.mark.parametrize("version, kept", [("4", False), ("5", False), ("6", True)])  # 6: fuzzy vowel-swap rule
def test_ocr_cache_from_before_the_key_matcher_is_discarded(tmp_path, version, kept):
    """A "clean" OCR verdict cached before the API-key matcher existed (cache version 4) is not reused."""
    import hashlib
    import json
    tbytes = b"Quarringford\n"
    cache = tmp_path / "clone" / ".cache" / "deid_ocr_clean.json"
    cache.parent.mkdir(parents=True)
    key = hashlib.sha256(tbytes + version.encode()).hexdigest()
    cache.write_text(json.dumps({"key": key, "clean": ["d" * 64]}))
    code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import deid_scan; "
            "print(len(deid_scan.Scanner(Path(sys.argv[2]), None, sys.argv[3].encode()).clean))")
    r = subprocess.run([sys.executable, "-c", code, str(SCRIPTS), str(tmp_path), tbytes.decode()],
                       capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == ("1" if kept else "0"), r.stdout + r.stderr


def test_a_plain_rm_is_committed_as_a_deletion_without_a_git_usage_dump(proj):
    d = proj / "app" / "screens"
    (d / "a.js").write_text("1\n")
    (d / "b.js").write_text("1\n")
    assert cu(proj, "first", "app/screens").returncode == 0
    (d / "b.js").unlink()                                             # unstaged: never git rm'd
    r = cu(proj, "second", "app/screens")
    assert r.returncode == 0 and "usage: git" not in r.stdout + r.stderr, r.stdout + r.stderr
    assert files_in(proj) == ["app/screens/b.js"]                    # the commit records the deletion
    assert "app/screens/b.js" not in git(proj, "ls-tree", "-r", "--name-only", "HEAD").split()


def test_a_claimed_screen_stays_out_of_a_broad_commit_until_its_builder_commits_it(proj):
    """The main agent's `commit_units.sh review app` must not sweep in a running
    builder's half-written file; the builder's own commit takes it and ends the claim."""
    r = cu(proj, "--claim", "T07", "app/screens/T07.js")
    assert (r.returncode, r.stdout) == (0, "CLAIMED T07 1 paths\n"), r.stdout + r.stderr
    (proj / "app" / "screens" / "T07.js").write_text("half written\n")
    (proj / "app" / "app.css").write_text("body{}\n")
    r = cu(proj, "review", "app")
    assert r.returncode == 0 and r.stdout.splitlines()[-1].endswith(" 1 files"), r.stdout
    assert "left out 1 file(s) unit T07 is still building" in r.stdout
    assert files_in(proj) == ["app/app.css"]
    r = cu(proj, "T07", "app/screens/T07.js")
    assert r.stdout.startswith("COMMITTED ") and files_in(proj) == ["app/screens/T07.js"], r.stdout
    claims = Path(git(proj, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    assert (claims / "T07").exists()  # a plain commit renews the claim: the unit keeps editing
    (proj / "app" / "screens" / "T07.js").write_text("more\n")
    assert "left out 1 file(s) unit T07" in cu(proj, "review", "app").stdout
    r = cu(proj, "--final", "T07", "app/screens/T07.js")
    assert r.stdout.startswith("COMMITTED "), r.stdout
    claims = Path(git(proj, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    assert not (claims / "T07").exists() and (claims / ".released-T07").exists()
    (proj / "app" / "screens" / "T07.js").write_text("a later main-agent fix\n")
    assert files_in(proj) != ["app/app.js"] and cu(proj, "review", "app").stdout.startswith("COMMITTED ")
    assert files_in(proj) == ["app/screens/T07.js"]  # released: the main agent commits it again


@pytest.mark.parametrize("age, left_out", [(10, True), (99999, False)])
def test_a_stale_claim_never_holds_files(proj, age, left_out):
    import time
    claims = Path(git(proj, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    claims.mkdir(parents=True)
    (claims / "T09").write_text(f"{int(time.time()) - age}\napp/screens/T09.js\n")
    (proj / "app" / "screens" / "T09.js").write_text("x\n")
    r = cu(proj, "review", "app")
    assert ("left out" in r.stdout) is left_out, r.stdout
    assert r.stdout.splitlines()[-1] == ("NOTHING review" if left_out else r.stdout.splitlines()[-1])
    assert r.stdout.splitlines()[-1].startswith("NOTHING" if left_out else "COMMITTED")


@pytest.mark.parametrize("age, taken", [(10, False), (99999, True)])
def test_a_claim_takes_over_only_a_lapsed_claim(proj, age, taken):
    """A fix unit's claim on a build unit's files waits while that builder is live, so two
    units never edit one file; a lapsed claim (a builder that never returned) is taken over."""
    import time
    claims = Path(git(proj, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    claims.mkdir(parents=True)
    (claims / "build-g1").write_text(f"{int(time.time()) - age}\napp/screens/g1.js\n")
    r = cu(proj, "--claim", "fix-g1", "app/screens/g1.js")
    if taken:
        assert r.returncode == 0 and "CLAIMED fix-g1" in r.stdout and (claims / ".taken-build-g1").exists(), r.stdout
    else:
        assert r.returncode != 0 and r.stdout.startswith("REFUSED") and "build-g1" in r.stdout, r.stdout
        assert (claims / "build-g1").exists() and not (claims / "fix-g1").exists()


def test_a_folder_claim_never_swallows_a_live_file_claim(proj):
    """`--claim lead app` while build-g1 holds app/screens/g1.js would leave the builder's own
    commit out of its file; it is refused instead."""
    assert cu(proj, "--claim", "build-g1", "app/screens/g1.js").returncode == 0
    r = cu(proj, "--claim", "lead", "app")
    assert r.returncode != 0 and r.stdout.startswith("REFUSED") and "build-g1" in r.stdout, r.stdout
