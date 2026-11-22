"""Planted-bug tests for the release and episode scripts: ci_watch.sh, run_episode.py's checked-build gate,
release_chain.sh, done_check.py (commit_units.sh: test_commit_units.py). Every test builds a throwaway git repo and talks only to stub servers on
127.0.0.1 (no network, no model API, no spend).  Run: python3 -m pytest -q tests/test_release_scripts.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import fonts  # tests/fonts.py: a TrueType font on macOS and Linux
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "verify-benchmark" / "scripts"


# ---------------------------------------------------------------- helpers
def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def make_project(d: Path, cfg: dict | None = None) -> Path:
    (d / "clone" / "tasks").mkdir(parents=True)
    (d / "clone" / "config.json").write_text(json.dumps({"base_url": "http://127.0.0.1:9",
                                                         "personal_data_file": "clone/personal_data.txt",
                                                         **(cfg or {})}, indent=1))
    (d / "clone" / "personal_data.txt").write_text("Zorblax Quintavel\n")
    (d / ".gitignore").write_text("clone/evidence/\nclone/runs/\nclone/personal_data.txt\n")
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "user.name", "t")
    git(d, "config", "user.email", "t@example.invalid")
    git(d, "config", "commit.gpgsign", "false")
    commit(d, "init", ".gitignore", "clone")
    return d


def commit(repo: Path, msg: str, *paths: str) -> str:
    git(repo, "add", "--", *paths)
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "--short=7", "HEAD")


def ci_result(repo: Path, sha: str, first_line: str) -> None:
    d = repo / "clone" / "evidence" / "ci"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{sha}.txt").write_text(first_line + "\nsha: " + sha + "\n")


def run(cmd: list[str], cwd: Path, timeout: float = 120, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env={**os.environ, **(env or {})})


class Stub:
    """A tiny HTTP server: routes[path] = (status, body, headers) or a callable returning one."""

    def __init__(self, routes: dict):
        stub = self
        self.routes, self.posts = routes, []

        class H(BaseHTTPRequestHandler):
            def _send(self):
                path = self.path.split("?")[0]
                r = stub.routes.get(path) or stub.routes.get("*") or (404, "not found", {})
                status, body, hdr = r() if callable(r) else r
                data = body.encode() if isinstance(body, str) else body
                self.send_response(status)
                for k, v in {"Content-Type": "text/html", **hdr}.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._send()

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                stub.posts.append((self.path, json.loads(self.rfile.read(n) or b"null")))
                self._send()

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def stubs():
    made = []
    yield lambda routes: made.append(Stub(routes)) or made[-1]
    for s in made:
        s.close()


def first_line(p: Path) -> str:
    return p.read_text().splitlines()[0]


# ---------------------------------------------------------------- ci_watch.sh
FAKE_VERIFY = r"""#!/bin/bash
# fake verify_sharded.sh: counts calls; FAKE_MODE file says what this call does
SHA="" WORK=""
while [ $# -gt 0 ]; do case "$1" in --sha) SHA=$2; shift 2;; --work) WORK=$2; shift 2;; *) shift;; esac; done
echo x >> "$FAKE_DIR/calls"
case "$(cat "$FAKE_DIR/mode")" in
  infra) echo "RESULT: ERROR — port 4951 already has a listener: refusing"; exit 3;;
  red) echo "crashed before the summary"; exit 1;;
  green) mkdir -p "$WORK"; printf 'sha: %s\npytest: skipped (no tests/)\nRESULT: GREEN — %s: all checks GREEN\n' "$SHA" "$SHA" > "$WORK/verify-$SHA.txt"; exit 0;;
esac
"""


READY_TASK = {"id": "t1", "goal": "g", "start": "/", "evals": [{"query": "a", "expected_value": 1}],
              "golden": [{"click": "Go"}]}


def add_task(proj: Path, task: dict, name: str = "t1") -> str:
    (proj / "clone" / "tasks" / f"{name}.json").write_text(json.dumps(task))
    return commit(proj, f"task {name}", "clone/tasks")


@pytest.fixture
def watcher_unready(tmp_path):
    """A project with no task yet; go(mode, *extra_args, prefix=[...]) runs one watcher pass."""
    proj = make_project(tmp_path / "proj")
    sd = tmp_path / "scripts"
    sd.mkdir()
    shutil.copy(SCRIPTS / "ci_watch.sh", sd)
    (sd / "verify_sharded.sh").write_text(FAKE_VERIFY)
    fake = tmp_path / "fake"
    fake.mkdir()

    def go(mode: str, *extra: str, prefix: tuple = ()) -> tuple[subprocess.CompletedProcess, int]:
        (fake / "mode").write_text(mode)
        args = {"--min-gap": "0", "--min-cpu-idle": "0", **dict(zip(extra[::2], extra[1::2]))}
        r = run([*prefix, "bash", str(sd / "ci_watch.sh"), "--project", str(proj), "--once", "--interval", "0",
                 "--infra-wait", "0", "--max-mem-pct", "100", *[x for kv in args.items() for x in kv]],
                proj, env={"FAKE_DIR": str(fake)})
        calls = len((fake / "calls").read_text().splitlines()) if (fake / "calls").exists() else 0
        return r, calls

    return proj, go


@pytest.fixture
def watcher(watcher_unready):
    proj, go = watcher_unready
    return proj, add_task(proj, READY_TASK), go


def test_ci_watch_exit3_retried_then_error_never_red_then_retried_later(watcher):
    proj, sha, go = watcher
    ci = proj / "clone" / "evidence" / "ci"
    r, calls = go("infra")
    assert r.returncode == 0, r.stdout + r.stderr
    assert calls == 3, "exit 3 must be retried twice (3 tries)"
    line = first_line(ci / f"{sha}.txt")
    assert line.startswith(f"RESULT: ERROR {sha} (infrastructure:") and "listener" in line and "RED" not in line
    assert not (ci / "LATEST").exists(), "an ERROR is not a finished result"
    assert (ci / f"{sha}.verify.try1.log").exists() and (ci / f"{sha}.verify.try2.log").exists()
    # a later pass retries the ERROR SHA instead of trusting it
    r, calls = go("green")
    assert calls == 4, r.stdout
    assert first_line(ci / f"{sha}.txt").startswith(f"RESULT: GREEN {sha} verify")
    assert (ci / "LATEST").read_text().strip() == sha
    assert list((ci / ".trash").glob(f"{sha}.error-*.txt")), "the ERROR record is moved aside, not deleted"


def test_ci_watch_real_failure_still_red_and_cached(watcher):
    proj, sha, go = watcher
    ci = proj / "clone" / "evidence" / "ci"
    r, calls = go("red")
    assert calls == 1 and first_line(ci / f"{sha}.txt").startswith(f"RESULT: RED {sha}")
    assert (ci / "LATEST").read_text().strip() == sha
    r, calls = go("green")
    assert calls == 1, "a RED result is cached: the next pass does not re-run it"


def test_ci_watch_infra_then_recovers_within_retries(watcher):
    proj, sha, go = watcher
    # a fake whose first call is infra and second is green: switch mode after the first call via a wrapper
    sd = proj.parent / "scripts"
    real = (sd / "verify_sharded.sh").read_text()
    (sd / "verify_sharded.sh").write_text(real.replace('case "$(cat "$FAKE_DIR/mode")" in',
                                                       '[ -s "$FAKE_DIR/calls" ] && [ "$(wc -l < "$FAKE_DIR/calls")" -ge 2 ] && echo green > "$FAKE_DIR/mode"\n'
                                                       'case "$(cat "$FAKE_DIR/mode")" in'))
    r, calls = go("infra")
    assert calls == 2, r.stdout
    assert first_line(proj / "clone" / "evidence" / "ci" / f"{sha}.txt").startswith(f"RESULT: GREEN {sha}")


def test_ci_watch_idles_until_a_task_has_evals_and_a_golden_path(watcher_unready):
    proj, go = watcher_unready
    ci = proj / "clone" / "evidence" / "ci"
    r, calls = go("green")
    assert calls == 0 and "waiting: not ready" in r.stdout, r.stdout + r.stderr
    sha = add_task(proj, {**READY_TASK, "golden": []})  # a stub task: evals but no golden path
    r, calls = go("green")
    assert calls == 0 and not (ci / f"{sha}.txt").exists(), r.stdout
    sha = add_task(proj, READY_TASK)
    r, calls = go("green")
    assert calls == 1 and first_line(ci / f"{sha}.txt").startswith(f"RESULT: GREEN {sha}"), r.stdout + r.stderr


def test_ci_watch_min_gap_debounces_starts(watcher):
    proj, sha, go = watcher
    ci = proj / "clone" / "evidence" / "ci"
    r, calls = go("green", "--min-gap", "3600")
    assert calls == 1, r.stdout  # no previous start: runs at once
    sha2 = add_task(proj, {**READY_TASK, "goal": "g2"}, "t2")
    r, calls = go("green", "--min-gap", "3600")
    assert calls == 1 and "waiting: previous run started" in r.stdout and not (ci / f"{sha2}.txt").exists(), r.stdout
    r, calls = go("green")  # gap 0: the newest commit runs
    assert calls == 2 and first_line(ci / f"{sha2}.txt").startswith(f"RESULT: GREEN {sha2}")


def test_ci_watch_waits_while_another_watchers_run_is_unfinished(watcher):
    proj, sha, go = watcher
    ci = proj / "clone" / "evidence" / "ci"
    ci.mkdir(parents=True, exist_ok=True)
    other = subprocess.Popen(["sleep", "60"])
    try:
        (ci / ".running").write_text(f"{other.pid}\n")
        r, calls = go("green")
        assert calls == 0 and f"watcher {other.pid} has a run in progress" in r.stdout, r.stdout
    finally:
        other.kill()
        other.wait()
    r, calls = go("green")  # the lock's process is gone: a stale lock does not block
    assert calls == 1, r.stdout


SANDBOX = shutil.which("sandbox-exec")


@pytest.mark.skipif(not SANDBOX, reason="macOS sandbox-exec only")
def test_ci_watch_cpu_gate_works_inside_a_sandbox_that_refuses_top(watcher, tmp_path):
    """Builds run Bash under a sandbox-exec profile that refuses setuid tools (top, ps): the old CPU gate printed
    'top: Operation not permitted' and never started a run. The gate now reads the load average with sysctl."""
    proj, sha, go = watcher
    profile = ("(version 1)(deny default)(allow process-exec)(allow process-fork)(allow signal)(allow file-read*)"
               "(allow file-write*)(allow sysctl-read)(allow mach-lookup)(allow ipc-posix-shm)")
    probe = run([SANDBOX, "-p", profile, "/usr/bin/top", "-l", "1", "-n", "0"], tmp_path)
    assert probe.returncode != 0 and "Operation not permitted" in probe.stderr, "the profile must refuse top"
    r, calls = go("green", "--min-cpu-idle", "1", prefix=(SANDBOX, "-p", profile))
    out = r.stdout + r.stderr
    assert "not permitted" not in out, out
    idle = re.search(r"(?:start \(memory \d+%, cpu idle|waiting: cpu idle) (\d+)%", out)
    assert idle, out  # a number was read: the run started, or waited on a real reading
    assert calls == (1 if int(idle.group(1)) >= 1 else 0)


# ---------------------------------------------------------------- run_episode.py checked-build gate
PAGE = "<html><body style='margin:0'><h1>Stub app</h1><button>Go</button></body></html>"


def env_stub(stubs):
    state = {"done": False}
    ok = (200, json.dumps({"ok": True}), {"Content-Type": "application/json"})
    return stubs({"/__bench/health": (200, json.dumps({"contract": "1", "sha": "stub"}), {"Content-Type": "application/json"}),
                  "/__bench/state": (200, json.dumps(state), {"Content-Type": "application/json"}),
                  "/__bench/reset": ok, "/__bench/clock": ok, "/": (200, PAGE, {})})


def chat_stub(stubs):
    body = json.dumps({"choices": [{"message": {"content": "Thought: nothing to do\nAction: done()"}, "finish_reason": "stop"}],
                       "usage": {"prompt_tokens": 10, "completion_tokens": 3, "cost": 0.0}})
    return stubs({"*": (200, body, {"Content-Type": "application/json"})})


@pytest.fixture
def episode_proj(tmp_path, stubs):
    pytest.importorskip("playwright")
    env = env_stub(stubs)
    proj = make_project(tmp_path / "proj", {"base_url": env.url})
    (proj / "clone" / "tasks" / "t-1.json").write_text(json.dumps({
        "id": "t-1", "goal": "do nothing", "start": "/", "seed": 1, "tier": "easy", "max_steps": 3, "origin": "create",
        "evals": [{"type": "jmespath", "query": "done", "expected_value": True, "description": "done"}]}))
    sha = commit(proj, "task", "clone/tasks")
    chat = chat_stub(stubs)
    environ = {"OPENAI_BASE_URL": chat.url, "OPENROUTER_API_KEY": ""}

    def go(*extra: str, model: str = "stub/model", arm: str = "a") -> subprocess.CompletedProcess:
        return run([sys.executable, str(SCRIPTS / "run_episode.py"), "t-1", "--model", model, "--arm", arm, *extra],
                   proj, env=environ)

    return proj, sha, go


def test_run_episode_refuses_unchecked_head(episode_proj):
    proj, sha, go = episode_proj
    r = go()
    assert r.returncode == 2 and "RESULT: ERROR" in r.stdout and "--allow-unverified" in r.stdout
    assert f"HEAD {sha} is not a checked build" in r.stdout
    assert not (proj / "clone" / "runs").exists(), "a refused episode must not start"
    ci_result(proj, sha, f"RESULT: RED {sha} verify (9 s): pytest: exit 1")
    r = go()
    assert r.returncode == 2 and "its check says: RESULT: RED" in r.stdout


def test_run_episode_override_runs_and_is_recorded(episode_proj):
    proj, sha, go = episode_proj
    r = go("--allow-unverified")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "RESULT: GREEN" in r.stdout and "[UNVERIFIED build]" in r.stdout
    traj = json.loads((proj / "clone" / "runs" / "t-1__a__1" / "trajectory.json").read_text())
    assert traj["ci_gate"] == {"head": sha, "ci_result": None, "allow_unverified": True}
    log = proj / r.stdout.strip().splitlines()[-1].removeprefix("log: ")
    assert "WARN --allow-unverified" in log.read_text()


def test_run_episode_green_head_runs_and_scripted_is_ungated(episode_proj):
    proj, sha, go = episode_proj
    r = go(model="scripted:noop", arm="noop")  # no CI result at all: scripted agents are never gated
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ci_gate" not in json.loads((proj / "clone" / "runs" / "t-1__noop__1" / "trajectory.json").read_text())
    ci_result(proj, sha, f"RESULT: GREEN {sha} verify (9 s): pytest: exit 0: 3 passed")
    r = go(arm="b")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "UNVERIFIED" not in r.stdout
    assert json.loads((proj / "clone" / "runs" / "t-1__b__1" / "trajectory.json").read_text())["ci_gate"]["allow_unverified"] is False


# ---------------------------------------------------------------- release_chain.sh
@pytest.fixture
def release(tmp_path, stubs):
    live = tmp_path / "live"
    live.mkdir()
    (live / "sha").write_text("0ld0000")

    def health():
        return 200, json.dumps({"contract": "1", "sha": (live / "sha").read_text().strip()}), {"Content-Type": "application/json"}

    site = stubs({"/__bench/health": health, "/": (200, PAGE, {})})

    def setup(deploy_cmd: str) -> Path:
        proj = make_project(tmp_path / "proj", {"release": {"deploy_cmd": deploy_cmd, "public_url": site.url + "/",
                                                            "health_path": "/__bench/health", "ready_timeout_s": 1}})
        return proj

    def go(proj: Path) -> subprocess.CompletedProcess:
        return run(["bash", str(SCRIPTS / "release_chain.sh")], proj)

    return live, setup, go


def test_release_chain_refuses_red_only_history(release):
    live, setup, go = release
    proj = setup(f"touch {live}/deployed")
    s1 = git(proj, "rev-parse", "--short=7", "HEAD")
    (proj / "a.txt").write_text("a\n")
    s2 = commit(proj, "a", "a.txt")
    ci_result(proj, s1, f"RESULT: RED {s1} verify (9 s): pytest: exit 1")
    ci_result(proj, s2, f"RESULT: ERROR {s2} (infrastructure: port busy)")
    r = go(proj)
    assert r.returncode == 1 and "RESULT: RED" in r.stdout and "no GREEN commit" in r.stdout, r.stdout + r.stderr
    assert not (live / "deployed").exists(), "nothing may be deployed when no commit passed"
    assert "log: " in r.stdout


def test_release_chain_fails_on_noop_deploy(release):
    live, setup, go = release
    proj = setup('echo "deploying $V"')  # the zsh $V case: an unset variable makes the deploy a silent no-op
    sha = git(proj, "rev-parse", "--short=7", "HEAD")
    ci_result(proj, sha, f"RESULT: GREEN {sha} verify (9 s): pytest: exit 0")
    r = go(proj)
    assert r.returncode == 1 and "RESULT: RED" in r.stdout and "health" in r.stdout, r.stdout + r.stderr
    assert f"does not report {sha}" in r.stdout and "0ld0000" in r.stdout


def test_release_chain_green_releases_newest_green_and_skips_red_head(release):
    live, setup, go = release
    proj = setup(f'test -f "{{tree}}/clone/config.json" && echo {{sha}} > {live}/sha')
    good = git(proj, "rev-parse", "--short=7", "HEAD")
    (proj / "a.txt").write_text("a\n")
    bad = commit(proj, "a", "a.txt")
    ci_result(proj, good, f"RESULT: GREEN {good} verify (9 s): pytest: exit 0")
    ci_result(proj, bad, f"RESULT: RED {bad} verify (9 s): pytest: exit 1")
    r = go(proj)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"RESULT: GREEN — released {good}" in r.stdout and f"skip {bad}" in r.stdout
    assert (live / "sha").read_text().strip() == good
    log = Path(r.stdout.strip().splitlines()[-1].removeprefix("log: "))
    assert log.name.startswith(f"release-{good}-") and log.exists()


# ---------------------------------------------------------------- done_check.py
REPORT = "".join(f"## {h}\n\ntext for {h}\n\n" for h in
                 ["Link", "Pages and features", "Tasks and scores", "Intended quirks", "Unintended quirks", "Fidelity",
                  "Personal data", "Walkthrough"])


@pytest.fixture
def done(tmp_path, stubs):
    def setup(status: int, report: str = REPORT, extra: dict | None = None) -> tuple[Path, str]:
        site = stubs({"*": (status, PAGE if status == 200 else "Unauthorized", {})})
        proj = make_project(tmp_path / f"proj{len(list(tmp_path.iterdir()))}", {"release": {"public_url": site.url, **(extra or {})}})
        (proj / "clone" / "REPORT.md").write_text(report)
        sha = commit(proj, "report", "clone/REPORT.md")
        ci_result(proj, sha, f"RESULT: GREEN {sha} verify (9 s): pytest: exit 0")
        return proj, sha

    def go(proj: Path) -> subprocess.CompletedProcess:
        return run([sys.executable, str(SCRIPTS / "done_check.py")], proj)

    return setup, go


def test_done_check_fails_on_planted_401(done):
    setup, go = done
    proj, sha = setup(401)
    r = go(proj)
    assert r.returncode == 1 and "RESULT: RED" in r.stdout and "returned 401" in r.stdout, r.stdout + r.stderr
    log = proj / "clone" / "evidence" / f"done-{sha}.log"
    assert log.exists() and "RESULT: RED" in log.read_text()


def test_done_check_green_and_planted_report_and_export_bugs(done):
    setup, go = done
    proj, sha = setup(200)
    r = go(proj)
    assert r.returncode == 0 and "RESULT: GREEN" in r.stdout, r.stdout + r.stderr
    assert (proj / "clone" / "evidence" / f"done-{sha}.log").exists()
    # planted: a missing heading, an empty section, a failing harness re-export, a RED HEAD
    proj, sha = setup(200, REPORT.replace("## Walkthrough\n\ntext for Walkthrough\n\n", "## Walkthrough\n")
                      .replace("## Intended quirks", "## Quirks"), {"harness_export_check": "echo differs >&2; exit 1"})
    ci_result(proj, sha, f"RESULT: RED {sha} verify (9 s): pytest: exit 1")
    r = go(proj)
    assert r.returncode == 1
    for want in ("FAIL ci:", "no heading 'Intended quirks'", "'Walkthrough' has nothing under it", "FAIL harness-export"):
        assert want in r.stdout, want


def test_probe_public_rejects_sso_redirect_and_wall(stubs):
    wall = stubs({"*": (200, "<title>Vercel Authentication</title>", {})})
    sso = stubs({"*": (302, "", {"Location": "https://vercel.com/sso/login"})})
    for url, want in ((wall.url, "login wall"), (sso.url, "another host")):
        r = run([sys.executable, str(SCRIPTS / "done_check.py"), "--probe-public", url], Path.cwd())
        assert r.returncode == 1 and want in r.stdout, r.stdout


def test_deid_default_scan_skips_copies_of_the_terms_file(tmp_path):
    """verify/release trees under clone/evidence/ hold a copy of personal_data.txt; the copy is the list, not a leak,
    while a real term anywhere else in the clone still fails the scan."""
    root = make_project(tmp_path, {"personal_data_file": "clone/personal_data.txt"})
    (root / "clone" / "personal_data.txt").write_text("Zorblax Quintavel\n")
    (root / ".gitignore").write_text("clone/evidence/\nclone/runs/\nclone/personal_data.txt\n")
    tree = root / "clone" / "evidence" / "ci" / "verify" / "tree-abc1234" / "clone"
    tree.mkdir(parents=True)
    shutil.copy(root / "clone" / "personal_data.txt", tree / "personal_data.txt")
    r = run([sys.executable, str(SCRIPTS / "deid_scan.py")], root)
    assert r.returncode == 0 and "RESULT: GREEN" in r.stdout, r.stdout + r.stderr
    assert "scope: full" in r.stdout, r.stdout  # validation_report counts only a full scan
    shipped = root / "app" / "names.txt"  # the same copy anywhere outside clone/evidence/ is a leak
    shipped.parent.mkdir()
    shutil.copy(root / "clone" / "personal_data.txt", shipped)
    r = run([sys.executable, str(SCRIPTS / "deid_scan.py")], root)
    assert r.returncode != 0 and "app/names.txt:1" in r.stdout + r.stderr, r.stdout + r.stderr
    r = run([sys.executable, str(SCRIPTS / "deid_scan.py"), str(tree)], root)  # named on the command line: strict
    assert r.returncode != 0 and "tree-abc1234/clone/personal_data.txt:1" in r.stdout + r.stderr, r.stdout + r.stderr
    assert "scope: subset (1 path(s), 0 url(s), git diff -)" in r.stdout, r.stdout
    shipped.unlink()
    (tree / "notes.md").write_text("seen: zorblax quintavel\n")  # git-ignored (clone/evidence/): never ships
    r = run([sys.executable, str(SCRIPTS / "deid_scan.py")], root)
    assert r.returncode == 0, r.stdout + r.stderr


TERM = "Zorblax Quintavel"


def _deid(root: Path, *args: str, env: dict | None = None) -> str:
    r = run([sys.executable, str(SCRIPTS / "deid_scan.py"), *args], root, env=env)
    out = r.stdout + r.stderr
    assert "zorblax" not in out.lower() and "quintavel" not in out.lower(), out  # the matched text is never echoed
    return out


def _png(path: Path, text: str) -> None:
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (1100, 160), "white")
    ImageDraw.Draw(img).text((30, 40), text, fill="black", font=fonts.font(72))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def _plant(root: Path, kind: str) -> str:
    """Plant the term where it ships (and nowhere in the working tree's text); return the hit line the scan must print."""
    app = root / "app"
    app.mkdir(exist_ok=True)
    if kind == "path":  # a video stem turned file name
        (app / "zorblax_quintavel_visit.json").write_text("{}\n")
        commit(root, "add trace", "app")
        return "app/***_visit.json: personal-data term #1 (file path)"
    if kind == "deleted":  # in an old commit, gone from HEAD
        (app / "old.txt").write_text(f"ok\npatient {TERM}\n")
        sha = commit(root, "old", "app")
        git(root, "rm", "-q", "app/old.txt")
        git(root, "commit", "-q", "-m", "scrub")
        return f"commit {git(root, 'rev-parse', sha)[:12]}:app/old.txt:2: personal-data term #1"
    if kind == "message":
        (app / "a.txt").write_text("ok\n")
        sha = commit(root, f"fix for {TERM}'s chart", "app")
        return f"commit {git(root, 'rev-parse', sha)[:12]} message: personal-data term #1"
    if kind == "image":
        _png(app / "shot.png", TERM.upper())
        commit(root, "shot", "app")
        return "app/shot.png: personal-data term #1 (image text)"
    if kind == "pdf":  # a scanned PDF: no text layer, the name is only in the page image
        _png(app / "scan.pdf", TERM.upper())
        commit(root, "scan", "app")
        return "app/scan.pdf: personal-data term #1 (pdf text)"
    if kind == "small-image":  # 8 px grey on grey: 1x OCR misreads it, the 2x autocontrast pass reads it
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (220, 24), (175, 175, 175))
        ImageDraw.Draw(img).text((4, 6), TERM, fill=(140, 140, 140),
                                 font=fonts.font(8))
        img.save(app / "tiny.png")
        commit(root, "tiny", "app")
        return "app/tiny.png: personal-data term #1 (image text)"
    if kind == "fuzzy":  # an OCR/transcription typo: one letter dropped, one swapped
        (app / "notes.txt").write_text("ok\nseen: Zorblx Quintaevl today\n")
        commit(root, "notes", "app")
        return "app/notes.txt:2: personal-data term #1 (fuzzy)"
    if kind == "tag":  # a tag's name and its annotation both ship with `git push --tags`
        (app / "a.txt").write_text("ok\n")
        commit(root, "release", "app")
        git(root, "tag", "-a", "zorblax-demo", "-m", f"demo for {TERM}")
        return "tag refs/tags/***-demo: personal-data term #1 (tag message)"  # the name is masked: term #3 hits it
    raise AssertionError(kind)


@pytest.fixture
def deid_root(tmp_path):
    root = make_project(tmp_path, {"personal_data_file": "clone/personal_data.txt"})
    (root / "clone" / "personal_data.txt").write_text(f"{TERM}\n# a comment line is not a term\nZorblax\n")
    (root / ".gitignore").write_text("clone/evidence/\nclone/runs/\nclone/personal_data.txt\nclone/frames/\n")
    commit(root, "ignore the terms file and frames", ".gitignore")
    return root


@pytest.mark.parametrize("kind", ["path", "deleted", "message", "image", "small-image", "pdf", "fuzzy", "tag"])
def test_deid_default_scan_covers_everything_that_ships(deid_root, kind):
    """Shipping = tracked files, their names, images, and the whole git history: a term in any of them is RED, and the
    hit line never echoes it (a file name is printed with the term masked)."""
    assert "RESULT: GREEN" in _deid(deid_root)
    want = _plant(deid_root, kind)
    out = _deid(deid_root)
    assert "RESULT: RED" in out and want in out, out
    assert "scope: full" in out, out
    assert "fix: term #N = line N of" in out, out  # what a hit means, so nobody reads the scanner to find out


@pytest.mark.parametrize("term,text,hit", [
    ("Zorblax Quintavel", "zorblx quintavel", True),    # 16 letters: 2 edits
    ("Hollingsworth", "Holingsworht", True),            # deletion + transposition
    ("Quintavel", "quintavelle", True),                 # 9 letters: 2 edits
    ("Smyth", "Smythe", True),                          # 5 letters: 1 edit
    ("Smyth", "Smithy", False),                         # 5 letters: 2 edits is too many
    ("Jane", "Jnae", False),                            # under 5 letters: exact only
    ("Smyth", "blacksmith", False),                     # fuzzy is word-boundary aware ("smith" alone is a hit)
    ("Smyth", "smith", True),
    ("Smyth", "blacksmyth", True),                      # ...but a literal term still matches inside a word
    ("MRN-\\d{4}", "mrn-1234", True),                   # a regex term is unchanged
    ("MRN-\\d{4}", "mrn-123", False),
    ("(650) 555-2231", "_650__555-2231", True),        # 7+ digits: the digits with any separators
    ("(650) 555-2231", "650.555.2231", True),
    ("(650) 555-2231", "6505552231", True),
    ("(650) 555-2231", "16505552231", False),           # the digit run must stand alone
    ("(650) 555-2231", "6505552231 7", True),
    ("(650) 555-2231", "65055522310", False),
    ("MRN 48213377", "mrn_48213377", True),
    ("1234 Calloway Street", "1234_Calloway", True),    # an address: house number + first street word
    ("1234 Calloway Street", "21234 Calloway", False),
    ("1234 Calloway Street", "1234 Main", False),
    # an everyday word is a fuzzy hit only through vowel swaps (name spellings), never a consonant edit
    ("Patel", "metabolic panel", False), ("Evans", '"evals": [', False), ("Clarke", "clerk", False),
    ("Clark", "clerk", True), ("Reid", "reed", False),     # Reid: 4 letters, exact only
    ("Patel", "Patel", True), ("Evans", "evans", True), ("Patel", "Pattel", True),  # exact, and a non-word typo
    ("Lorde", "lords", False),  # an inflected everyday word ("lord"+s) is an everyday word: no consonant edit
])
def test_deid_fuzzy_term_match(tmp_path, term, text, hit):
    sys.path.insert(0, str(SCRIPTS))
    import deid_scan
    (tmp_path / "t.txt").write_text(term + "\n")
    assert bool(deid_scan.Terms(tmp_path / "t.txt").find(f"x {text} y")) is hit


@pytest.mark.parametrize("term,text,hit", [
    # names: initials + surname, nickname, either order, middle name or initial, split fields
    ("Margaret Thornbury", "seen by M. Thornbury", True),
    ("Margaret Thornbury", "M.Q. Thornbury", True),
    ("Margaret Thornbury", "MQ Thornbury", True),
    ("Margaret Thornbury", "Peggy Thornbury", True),
    ("Margaret Thornbury", "THORNBURY, MARGARET Q", True),
    ("Margaret Thornbury", "thornbury-margaret.json", True),
    ("Margaret Thornbury", "Margaret Q. Thornbury", True),
    ("Margaret Thornbury", "Margaret Quinn Thornbury", True),
    ("Thornbury, Margaret", "Maggie thornbury", True),
    ("Margaret Thornbury", '{"first_name": "Margaret",\n "mrn": "x",\n "last_name": "Thornbury"}', True),
    ("Margaret Thornbury", '{\n "first": "Peggy",\n "a": 1,\n "b": 2,\n "c": 3,\n "last": "Thornbury"\n}', True),
    ("Margaret Thornbury", "first Margaret / last Thornbury", True),
    ("Margaret Thornbury", "Margaret\n\n\n\nThornbury", False),       # 5 lines apart, not one object
    ("Margaret Thornbury", "R. Thornbury", False),
    ("Margaret Thornbury", "Thornbury Street", False),
    ("Thornbury", "the thornbury file", True),                         # a surname alone: unchanged
    # dates: any common format, normalised to Y-M-D; year only never matches
    ("03/04/1961", "March 4, 1961", True),
    ("03/04/1961", "dob 4 Mar 61", True),
    ("03/04/1961", "1961-03-04", True),
    ("03/04/1961", "03.04.1961", True),
    ("03/04/1961", "3/4/61", True),
    ("March 4, 1961", "03/04/1961", True),
    ("03/04/1961", "born 1961", False),
    ("03/04/1961", "March 5, 1961", False),
    ("03/04/1961", "13/04/1961", False),
    # emails: %xx and HTML entities decoded, case, dots and +tag ignored in the local part
    ("jane.okafor+clinic@example.org", "/api/p?email=jane.okafor%2Bclinic%40example.org", True),
    ("jane.okafor@example.org", "JaneOkafor@Example.org", True),
    ("janeokafor@example.org", "jane.okafor+x@example.org", True),
    ("jane.okafor@example.org", "jane.okafor&#64;example.org", True),
    ("jane.okafor@example.org", "jane.okafor%40example.org.evil", False),   # (a literal still matches as before)
    ("jane.okafor@example.org", "xjane.okafor%40example.org", False),
    # IDs and phones: the digit run may sit inside a token, never next to another digit
    ("48213377", "MRN48213377", True),
    ("48213377", "pt_48213377_chart", True),
    ("48213377", "4821 33779", False),
    ("(650) 555-2231", "650/555-2231", True),
    ("123-45-6789", "123 45 6789", True),
    ("123-45-6789", "chart_123456789.md", True),
    # v3: HL7 timestamps, code date literals; a date inside a version string is not one
    ("12/14/2024", "collected 20241214194000", True),
    ("12/14/2024", "at 202412141940", True),
    ("08/26/1975", '"dob": date(1975, 8, 26)', True),
    ("08/26/1975", "datetime(1975, 8, 26, 9, 30)", True),
    ("08/26/1975", "new Date(1975, 7, 26)", True),
    ("08/26/1975", "new Date(1975, 8, 26)", False),
    ("01/15/2026", "lib 2.4.1+20260115", False),
    ("01/15/2026", "v3.2.1-build.20260115", False),
    # v3: text normalised before matching: JS concatenation, adjacent SVG runs, identifiers, obfuscated emails
    ("Aelosz Stoviovic", "n = \"Aelo\" + \"sz Stoviovic's\";", True),
    ("Aelosz Stoviovic", "n = ['Stovio', 'vic, Aelosz'].join('')", True),
    ("Aelosz Stoviovic", 'n = "Stovio" +\n  "vic, Aelosz";', True),
    ("565-00-7100", '["565-", "00-", "7100"].join("")', True),
    ("Aelosz Stoviovic", '<text><tspan>A. STOVI</tspan><tspan dx="0.4">OVIC</tspan></text>', True),
    ("Aelosz Stoviovic", "function openStoviovicAeloszCase() {}", True),
    # a block tag between two runs is a word break (a 3-letter name must not match across "file</div><div>La")
    ("Ela", "<div><b>Phone:</b> Not on file</div><div><b>Label:</b> none</div>", False),
    ("Quarrington", "<span>Quar<b>rington</b></span>", True),
    ("Primrose Feskilenko", "<tr><td>Primrose</td><td>Feskilenko</td></tr>", True),
    ("09/09/1955", "born_1955_09_09", True),
    ("jane.okafor@mailbox.invalid", "jane.okafor [at] mailbox [dot] invalid", True),
    ("jane.okafor@mailbox.invalid", "JANE.OKAFOR (at) MAILBOX (dot) INVALID", True),
    # v4: segment formats separate a name's parts with * ^ | ~ /; X12 dates are D8*YYYYMMDD
    ("Primrose Feskilenko", "NM1*IL*1*FESKILENKO*PRIMROSE****MI*TEST~", True),
    ("Primrose Feskilenko", "PID|1||X||FESKILENKO^PRIMROSE^^^^L", True),
    ("Primrose Feskilenko", "D0001TEST FESKILENKO/PRIMROSE   IP", True),
    ("Primrose Feskilenko", "x|FESKILENKO|PRIMROSE|y", True),
    ("Primrose Feskilenko", "x~FESKILENKO~PRIMROSE~y", True),
    ("05/16/1942", "DMG*D8*19420516*F~", True),
    ("9717 Gallowglass Way, Dayton, OH 45487", "N3*9717 GALLOWGLASS WAY~N4*DAYTON*OH*45487~", True),
])
def test_deid_variant_classes(tmp_path, term, text, hit):
    """Users list the canonical form; the product carries variants (blind red-team set v2)."""
    sys.path.insert(0, str(SCRIPTS))
    import deid_scan
    (tmp_path / "t.txt").write_text(term + "\n")
    assert bool(list(deid_scan.Terms(tmp_path / "t.txt").text_hits(text))) is hit


def test_deid_base64_is_its_own_class(tmp_path):
    """A listed value base64-encoded in a JSON value is found, reported as (base64), at the line of the token."""
    import base64
    sys.path.insert(0, str(SCRIPTS))
    import deid_scan
    (tmp_path / "t.txt").write_text("Aelosz Stoviovic\n484-00-6043\n")
    terms = deid_scan.Terms(tmp_path / "t.txt")
    sc = deid_scan.Scanner(tmp_path, terms, b"")
    blob = base64.b64encode(b"patient: Aelosz Stoviovic's ssn: 484-00-6043").decode()
    sc.text("data/att.json", '{\n "a": 1,\n "b": "' + blob + '"\n}\n')
    assert sc.hits == ["data/att.json:3: personal-data term #1 (base64)",
                       "data/att.json:3: personal-data term #2 (base64)"], sc.hits
    sc.hits.clear()
    sc.text("data/plain.json", '{"b": "' + base64.b64encode(b"\x89PNG\x00\xff").decode() + 'AAAAAAAAAAAA"}')
    assert sc.hits == []


def test_deid_masks_a_path_hit_found_only_after_normalising(tmp_path):
    sys.path.insert(0, str(SCRIPTS))
    import deid_scan
    (tmp_path / "t.txt").write_text("Aelosz Stoviovic\n")
    terms = deid_scan.Terms(tmp_path / "t.txt")
    assert terms.hits("app/openStoviovicAeloszCase.js")
    assert "toviovic" not in terms.mask("app/openStoviovicAeloszCase.js").lower()


def test_deid_export_dir_scans_text_images_and_names(deid_root):
    """release runs `deid_scan --export DIR` on the built site before deploy: its text, images and file names."""
    out_dir = deid_root / "dist"
    (out_dir / "assets").mkdir(parents=True)
    (out_dir / "index.html").write_text("<h1>Claims</h1>\n")
    assert "RESULT: GREEN" in _deid(deid_root, "--export", str(out_dir))
    (out_dir / "assets" / "zorblax-chart.js").write_text("x\n")
    _png(out_dir / "assets" / "banner.png", TERM)
    (out_dir / "index.html").write_text("<h1>Claims</h1>\n<p>Zorblax  Quintavel</p>\n")
    out = _deid(deid_root, "--export", str(out_dir))
    for want in ("dist/index.html:2: personal-data term #1", "dist/assets/banner.png: personal-data term #1 (image text)"):
        assert want in out, out
    (deid_root / "clone" / "personal_data.txt").write_text("Zorblax\n")
    assert "dist/assets/***-chart.js: personal-data term #1 (file path)" in _deid(deid_root, "--export", str(out_dir))


def _never_ship(root: Path, kind: str) -> str | None:
    """Recordings-derived material may hold PHI but must never ship; return the RED it must cause (None = GREEN)."""
    if kind == "ignored-ocr":  # the raw OCR cache of a frame, git-ignored: not read at all
        (root / "clone" / "frames" / "v").mkdir(parents=True)
        (root / "clone" / "frames" / "v" / "ocr.json").write_text(f'["{TERM}"]\n')
        return None
    if kind == "tracked-frame":  # a frame in git is a leak even when its text is clean
        _png(root / "clone" / "frames" / "v" / "f1.png", "hello")
        git(root, "add", "-f", "clone/frames")
        git(root, "commit", "-q", "-m", "frame")
        return "never-ship clone/frames/ tracked: 1 file(s)"
    if kind == "frame-in-history":
        _png(root / "clone" / "frames" / "v" / "f1.png", "hello")
        git(root, "add", "-f", "clone/frames")
        git(root, "commit", "-q", "-m", "frame")
        git(root, "rm", "-q", "-r", "--cached", "clone/frames")
        git(root, "commit", "-q", "-m", "untrack")
        return "never-ship clone/frames/ in history: 1 path(s)"
    if kind == "unignored-raw":  # the next `git add -A` would ship it
        (root / "clone" / "raw").mkdir()
        (root / "clone" / "raw" / "map.json").write_text("{}\n")
        return "add clone/raw/ to .gitignore"
    if kind == "unignored-video":
        (root / "clone" / "visit.mp4").write_bytes(b"\0\0\0 ftypisom")
        return "add *.mp4 to .gitignore"
    if kind == "unignored-audio":
        (root / "clone" / "call.m4a").write_bytes(b"\0\0\0 ftypM4A ")
        return "add *.m4a to .gitignore"
    if kind in ("committed-alias-map", "ignored-alias-map"):  # real -> surrogate pairs re-identify everyone
        (root / "clone" / "private").mkdir()
        (root / "clone" / "private" / "aliases.json").write_text('{"Wendeline Braskerardine": "Ann Lee"}\n')
        if kind == "ignored-alias-map":
            (root / ".gitignore").write_text((root / ".gitignore").read_text() + "clone/private/\n")
            return None
        git(root, "add", "-f", "clone/private")
        git(root, "commit", "-q", "-m", "aliases")
        return "never-ship clone/private/ tracked: 1 file(s)"
    if kind in ("unignored-inputs", "ignored-inputs"):  # the user's materials (source goals) name real people
        (root / "inputs" / "tasks").mkdir(parents=True)
        (root / "inputs" / "tasks" / "t1.json").write_text('{"goal": "open the chart"}\n')
        if kind == "ignored-inputs":
            (root / ".gitignore").write_text((root / ".gitignore").read_text() + "inputs/\n")
            return None
        return "add inputs/ to .gitignore"
    if kind in ("ignored-evidence", "tracked-evidence", "unignored-evidence"):  # check_env's route screenshots
        _png(root / "clone" / "evidence" / "routes-1" / "home.png", "hello")
        if kind == "ignored-evidence":
            return None
        if kind == "unignored-evidence":
            (root / ".gitignore").write_text((root / ".gitignore").read_text().replace("clone/evidence/\n", ""))
            return "add clone/evidence/ to .gitignore"
        git(root, "add", "-f", "clone/evidence")
        git(root, "commit", "-q", "-m", "evidence")
        return "never-ship clone/evidence/ tracked: 1 file(s)"
    raise AssertionError(kind)


@pytest.mark.parametrize("kind", ["ignored-ocr", "tracked-frame", "frame-in-history", "unignored-raw", "unignored-video",
                                  "unignored-audio", "unignored-inputs", "ignored-inputs", "ignored-evidence",
                                  "tracked-evidence", "unignored-evidence", "committed-alias-map", "ignored-alias-map"])
def test_deid_never_ship_paths(deid_root, kind):
    """Only shipped material must be clean: git-ignored files are skipped, while a never-ship path (frames, raw,
    aliases, the terms file, videos, ocr.json) that is tracked, in history, or not git-ignored is RED."""
    want = _never_ship(deid_root, kind)
    out = _deid(deid_root)
    if want is None:
        assert "RESULT: GREEN" in out, out
    else:
        assert "RESULT: RED" in out and want in out, out


@pytest.mark.parametrize("pd", [None, "none", "NONE"])
def test_deid_refuses_a_missing_or_none_declaration(tmp_path, pd):
    """No downgrade: with real_people true (the default) an unset or "none" personal-data file is RED, and the fix
    never offers "none"."""
    root = make_project(tmp_path, {"personal_data_file": pd})
    out = _deid(root)
    assert "RESULT: RED" in out and "while real_people is true" in out and 'set it to "none"' not in out, out


@pytest.mark.parametrize("intake,later,where,want", [
    (False, False, "commit", None),  # the intake said test patients only: "none" is accepted
    (True, True, "commit", None),
    (True, False, "commit", "intake answer is binding"),
    (True, False, "tree", "intake answer is binding"),
    (True, "none", "tree", "intake answer is binding"),
    ("unset", False, "commit", "intake answer is binding"),  # unset at intake means true
    (False, True, "tree", "intake answer is binding"),
])
def test_deid_real_people_is_bound_at_intake(tmp_path, intake, later, where, want):
    """real_people is read from the first commit holding clone/config.json; any later change is RED."""
    cfg = {} if intake == "unset" else {"real_people": intake}
    root = make_project(tmp_path, {**cfg, "personal_data_file": "none" if intake is False else "clone/personal_data.txt"})
    conf = root / "clone" / "config.json"
    conf.write_text(json.dumps({**json.loads(conf.read_text()), "real_people": later}))
    if where == "commit":
        commit(root, "later", "clone/config.json")
    out = _deid(root)
    if want is None:
        assert "RESULT: GREEN" in out, out
    else:
        assert "RESULT: RED" in out and want in out, out


def test_deid_unignored_evidence_is_one_red(deid_root):
    """The plugin's screenshots in an un-ignored clone/evidence/ give one RED naming the fix, not one per image."""
    for i in range(3):
        _png(deid_root / "clone" / "evidence" / f"routes-1/s{i}.png", "hello")
    (deid_root / ".gitignore").write_text((deid_root / ".gitignore").read_text().replace("clone/evidence/\n", ""))
    out = _deid(deid_root)
    reds = [ln for ln in out.splitlines() if ln.startswith("RED ")]
    assert len(reds) == 1 and "add clone/evidence/ to .gitignore" in reds[0], out


@pytest.mark.parametrize("pd,real", [("none", True), (None, True), ("none", False)])
def test_deid_without_a_terms_file_still_runs_the_full_scan(tmp_path, pd, real):
    """A missing declaration is RED (unless the intake said no real people), and the scan still reports everything
    else it can see (never-ship paths)."""
    root = make_project(tmp_path, {"personal_data_file": pd, "real_people": real})
    (root / "clone" / "frames" / "v").mkdir(parents=True)
    (root / "clone" / "frames" / "v" / "f1.txt").write_text("frame\n")
    git(root, "add", "-f", "clone/frames")
    git(root, "commit", "-q", "-m", "frame")
    out = _deid(root)
    assert "RESULT: RED" in out and ("while real_people is true" in out) is real, out
    assert "never-ship clone/frames/ tracked: 1 file(s)" in out, out


@pytest.mark.parametrize("plant,want", [
    ("drawn", None),  # an image drawn fresh ships
    ("copy", "app/img/screen.png: the same bytes as recording frame"),
    ("copy-in-history", "(in history)"),
], ids=["drawn", "frame-copy", "frame-copy-in-history"])
def test_deid_image_copied_from_a_frame_is_red(deid_root, plant, want):
    """No recording-derived image ships: an image with the bytes of an extracted frame is RED, now or in history."""
    _png(deid_root / "clone" / "frames" / "v" / "f1.png", "hello")
    img = deid_root / "app" / "img" / "screen.png"
    if plant == "drawn":
        _png(img, "drawn")
    else:
        img.parent.mkdir(parents=True)
        img.write_bytes((deid_root / "clone" / "frames" / "v" / "f1.png").read_bytes())
    git(deid_root, "add", "-A")
    git(deid_root, "commit", "-q", "-m", "image")
    if plant == "copy-in-history":
        git(deid_root, "rm", "-q", str(img))
        git(deid_root, "commit", "-q", "-m", "drop")
    out = _deid(deid_root)
    if want is None:
        assert "RESULT: GREEN" in out, out
    else:
        assert "RESULT: RED" in out and want in out, out


@pytest.mark.parametrize("inside", [True, False])
def test_verify_tree_never_lives_inside_the_project(tmp_path, stubs, inside):
    """verify_sharded unpacks each commit's tree outside the project: a tree copy inside it would ship an old commit's
    data. A tree dir inside the project is refused before anything is unpacked."""
    root = make_project(tmp_path / "p")
    busy = stubs({"*": (200, "x", {})})  # a busy port stops the run right after the tree check
    port = busy.url.rsplit(":", 1)[1].strip("/")
    trees = root / "clone" / "evidence" / "trees" if inside else tmp_path / "trees"
    r = run(["bash", str(SCRIPTS / "verify_sharded.sh"), "--ports", f"{port} {port}"], root,
            env={"BENCH_CLONE_TREES": str(trees)})
    out = r.stdout + r.stderr
    if inside:
        assert r.returncode == 2 and "is inside the project" in out, out
    else:
        assert r.returncode == 3 and "already has a listener" in out, out
    assert not list(root.rglob("tree-*")), out


@pytest.mark.parametrize("plant", ["symlink", "not-owned", "private"])
def test_verify_tree_dir_is_private(tmp_path, stubs, plant):
    """Trees hold the personal-data file: their dir is refused when it is a symlink or another user's, and is mode 700."""
    root = make_project(tmp_path / "p")
    busy = stubs({"*": (200, "x", {})})
    port = busy.url.rsplit(":", 1)[1].strip("/")
    trees = tmp_path / "trees"
    if plant == "symlink":  # pre-created by someone else to catch the copy
        (tmp_path / "elsewhere").mkdir()
        trees.symlink_to(tmp_path / "elsewhere")
    elif plant == "not-owned":
        trees = Path("/usr")
    r = run(["bash", str(SCRIPTS / "verify_sharded.sh"), "--ports", f"{port} {port}"], root,
            env={"BENCH_CLONE_TREES": str(trees)})
    out = r.stdout + r.stderr
    if plant == "private":
        assert r.returncode == 3 and "already has a listener" in out, out
        assert all(oct(d.stat().st_mode & 0o777) == "0o700" for d in (trees, *trees.iterdir())), out
    else:
        assert r.returncode == 2 and "symlink or not owned" in out, out
        assert not list((tmp_path / "elsewhere").iterdir()) if plant == "symlink" else True


def test_deid_image_without_an_ocr_engine_is_red(deid_root, tmp_path_factory):
    """An image that cannot be read is not proven clean: no Apple Vision and no tesseract is RED, not a silent skip."""
    _png(deid_root / "app" / "shot.png", "hello")
    commit(deid_root, "shot", "app")
    shim, bin_ = tmp_path_factory.mktemp("shim"), tmp_path_factory.mktemp("bin")
    (shim / "Vision.py").write_text("raise ImportError('blocked for the test')\n")
    (bin_ / "git").symlink_to(shutil.which("git"))
    out = _deid(deid_root, env={"PYTHONPATH": str(shim), "PATH": str(bin_)})
    assert "RESULT: RED" in out and "no OCR engine" in out and "app/shot.png" in out, out


def test_run_episode_logs_a_non_empty_reply_cut_off_at_max_tokens(monkeypatch):
    """A reply cut off at max_tokens that is not empty is returned as is (no retry), but leaves a truncated_output
    event, so an audit can tell a lost step from a model choice (one episode's steps 7, 9 and 25)."""
    sys.path.insert(0, str(SCRIPTS))
    import run_episode
    agent = run_episode.ModelAgent.__new__(run_episode.ModelAgent)
    agent.system, agent.max_steps, agent.events, agent.max_tokens, agent.model = "s", 10, [], 64, "m"
    replies = iter([{"choices": [{"message": {"content": "I will click the Case"}, "finish_reason": "length"}]},
                    {"choices": [{"message": {"content": "click(1, 2)"}, "finish_reason": "stop"}]}])
    monkeypatch.setattr(agent, "_post", lambda body, step=-1: next(replies), raising=False)
    assert agent.act(None, b"png", 3, [])[0] == "I will click the Case"
    assert agent.events == [{"event": "truncated_output", "step": 3, "max_tokens": 64, "chars": 21}]
    assert agent.act(None, b"png", 4, [])[0] == "click(1, 2)" and len(agent.events) == 1


def test_run_episode_sends_reasoning_effort_only_when_set(monkeypatch):
    """--reasoning-effort adds OpenRouter's reasoning.effort to every step request; unset leaves the request as
    before, so the provider default applies (glm-5.3-flash: low ~3x cheaper per step than default)."""
    sys.path.insert(0, str(SCRIPTS))
    import run_episode
    agent = run_episode.ModelAgent.__new__(run_episode.ModelAgent)
    agent.system, agent.max_steps, agent.events, agent.max_tokens, agent.model = "s", 10, [], 64, "m"
    sent = []
    monkeypatch.setattr(agent, "_post", lambda body, step=-1: sent.append(body) or {
        "choices": [{"message": {"content": "click(1, 2)"}, "finish_reason": "stop"}]}, raising=False)
    agent.act(None, b"png", 1, [])
    agent.reasoning_effort = "low"
    agent.act(None, b"png", 2, [])
    assert "reasoning" not in sent[0] and sent[1]["reasoning"] == {"effort": "low"}


def test_run_episode_retries_an_upstream_provider_400_but_not_other_400s(monkeypatch):
    """OpenRouter answers 400 "Provider returned error" when the upstream provider fails a valid request (an
    episode died on one at step 32): retried like a 5xx. Any other 400 is a bad request and stays fatal."""
    import io
    import urllib.error
    sys.path.insert(0, str(SCRIPTS))
    import run_episode
    agent = run_episode.ModelAgent.__new__(run_episode.ModelAgent)
    agent.url, agent.key, agent.timeout, agent.ctx, agent.events = "http://x/v1", "", 5, None, []
    monkeypatch.setattr(run_episode.time, "sleep", lambda s: None)

    def http_error(body: bytes):
        return urllib.error.HTTPError("http://x/v1", 400, "Bad Request", {}, io.BytesIO(body))

    class Ok(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    calls = [http_error(b'{"error":{"message":"Provider returned error","code":400}}'), Ok(b'{"choices": []}')]

    def urlopen(req, timeout=None, context=None):
        r = calls.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(run_episode.urllib.request, "urlopen", urlopen)
    assert agent._post({"m": 1}, 7) == {"choices": []}
    assert [e["event"] for e in agent.events] == ["transport_retry"]
    calls[:] = [http_error(b'{"error":{"message":"max_tokens must be positive","code":400}}')]
    with pytest.raises(run_episode.HarnessError, match="max_tokens must be positive"):
        agent._post({"m": 1}, 8)


def test_run_episode_cuts_a_response_body_that_trickles_past_the_deadline(monkeypatch):
    """The socket timeout is per read, so a provider trickling keep-alive bytes held one step open 9+ min (one
    episode). The whole body gets 5x the timeout; past it the request is retried like a read timeout."""
    import io
    sys.path.insert(0, str(SCRIPTS))
    import run_episode
    agent = run_episode.ModelAgent.__new__(run_episode.ModelAgent)
    agent.url, agent.key, agent.timeout, agent.ctx, agent.events = "http://x/v1", "", 2, None, []
    monkeypatch.setattr(run_episode.time, "sleep", lambda s: None)
    clock = iter(range(0, 10_000, 3))  # every monotonic() call advances 3 s: the 10 s deadline passes mid-body
    monkeypatch.setattr(run_episode.time, "monotonic", lambda: next(clock))

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Trickle(Resp):
        def read(self, n=-1):
            return b" "  # never ends

    calls = [Trickle(), Resp(b'{"choices": []}')]
    monkeypatch.setattr(run_episode.urllib.request, "urlopen", lambda req, timeout=None, context=None: calls.pop(0))
    assert agent._post({"m": 1}, 13) == {"choices": []}
    assert [e["event"] for e in agent.events] == ["transport_retry"]
    assert "still streaming after 10 s" in agent.events[0]["error"]


def _office(path: Path, kind: str, runs: list[str]) -> None:
    """A minimal Office file whose one paragraph (or cell, or slide line) is split across the given runs."""
    import zipfile
    if kind == "docx":
        part, body = "word/document.xml", "<w:document><w:body><w:p>" + "".join(
            f"<w:r><w:t>{r}</w:t></w:r>" for r in runs) + "</w:p><w:p><w:r><w:t>next</w:t></w:r></w:p></w:body></w:document>"
    elif kind == "xlsx":
        part, body = "xl/sharedStrings.xml", "<sst><si>" + "".join(f"<r><t>{r}</t></r>" for r in runs) + "</si></sst>"
    elif kind == "pptx":
        part, body = "ppt/slides/slide1.xml", "<p:sld><a:p>" + "".join(f"<a:r><a:t>{r}</a:t></a:r>" for r in runs) + "</a:p></p:sld>"
    else:  # odt / ods
        part, body = "content.xml", "<office:document-content><text:p>" + "".join(
            f"<text:span>{r}</text:span>" for r in runs) + "</text:p></office:document-content>"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr(part, body)


@pytest.mark.parametrize("kind", ["docx", "xlsx", "pptx", "odt", "ods"])
def test_deid_office_documents_are_read(tmp_path, kind):
    """v4: Office files were never read (fail-open). Their XML text is scanned, a value split across Word runs joined."""
    sys.path.insert(0, str(SCRIPTS))
    import deid_scan
    (tmp_path / "t.txt").write_text("Zorblax Quintavel\n930-61-9181\n")
    terms = deid_scan.Terms(tmp_path / "t.txt")
    sc = deid_scan.Scanner(tmp_path, terms, b"")
    f = tmp_path / f"letter.{kind}"
    _office(f, kind, ["Re: QUINTA", "VEL, ZORB", "LAX ssn 930-6", "1-9181"])
    sc.content(f"kb/letter.{kind}", f.name, f.read_bytes(), f)
    assert sc.hits == [f"kb/letter.{kind}: personal-data term #1 (document text)",
                       f"kb/letter.{kind}: personal-data term #2 (document text)"], sc.hits
    sc.hits.clear()
    sc.content("kb/bad.docx", "bad.docx", b"not a zip", None)
    assert sc.hits == ["kb/bad.docx: document could not be read (BadZipFile)"], sc.hits


def test_deid_unread_binary_is_a_warn_never_silent(deid_root):
    """A shipped binary no extractor reads is named in a WARN; fonts are known-safe; a .gz is decompressed and read."""
    import gzip
    app = deid_root / "app"
    app.mkdir(exist_ok=True)
    (app / "font.woff2").write_bytes(b"wOF2\0\0\x01")
    commit(deid_root, "font", "app")
    assert "not scanned (binary)" not in _deid(deid_root)
    (app / "blob.bin").write_bytes(b"\0\x01\x02" + TERM.encode())
    (app / "seed.json.gz").write_bytes(gzip.compress(f'{{"n": "{TERM}"}}'.encode()))
    commit(deid_root, "blobs", "app")
    out = _deid(deid_root)
    assert "WARN not scanned (binary): 1 file(s); first: app/blob.bin" in out, out
    assert "app/seed.json.gz:1: personal-data term #1" in out, out


def test_ci_watch_docs_only_commit_inherits_only_after_a_privacy_scan(watcher):
    """A commit that changes only *.md inherits the last verify, but deid_scan and carry_over still run on it: a
    recorded name in REPORT.md must not ride in on an inherited GREEN."""
    proj, sha, go = watcher
    sd = proj.parent / "scripts"
    for f in SCRIPTS.glob("*.py"):
        (sd / f.name).symlink_to(f)
    v = proj / "clone" / "frames" / "rec1"
    v.mkdir(parents=True)
    (v / "index.json").write_text(json.dumps([{"frame": "rec1_t00000", "t": 0.0}]))
    (v / "ocr.json").write_text(json.dumps({"rec1_t00000": "Worklist  Inbox\n"}))
    with (proj / ".gitignore").open("a") as fh:
        fh.write("clone/frames/\n")
    commit(proj, "ignore frames", ".gitignore")
    ci = proj / "clone" / "evidence" / "ci"
    r, calls = go("green")
    assert calls == 1, r.stdout
    (proj / "REPORT.md").write_text("Built the worklist.\n")
    clean = commit(proj, "report", "REPORT.md")
    r, calls = go("green")
    line = first_line(ci / f"{clean}.txt")
    assert calls == 1 and line.startswith(f"RESULT: GREEN {clean} (docs-only") and "deid GREEN" in line, r.stdout
    (proj / "REPORT.md").write_text("Patient Zorblax Quintavel was the example.\n")
    leak = commit(proj, "report", "REPORT.md")
    r, calls = go("green")
    line = first_line(ci / f"{leak}.txt")
    assert calls == 1 and line.startswith(f"RESULT: RED {leak} (docs-only") and "deid" in line, r.stdout
    assert "zorblax" not in (ci / f"{leak}.txt").read_text().lower()
    assert (ci / "LATEST").read_text().strip() == clean  # a later md commit inherits a verify, never this RED


def test_deid_outside_git_reads_clone_evidence(tmp_path):
    """No repo, so no never-ship check: a screenshot under clone/evidence/ is scanned like any file."""
    (tmp_path / "clone").mkdir()
    (tmp_path / "clone" / "config.json").write_text(json.dumps({"base_url": "http://127.0.0.1:9",
                                                               "personal_data_file": "clone/personal_data.txt"}))
    (tmp_path / "clone" / "personal_data.txt").write_text(f"{TERM}\n")
    _png(tmp_path / "clone" / "evidence" / "x.png", TERM.upper())
    out = _deid(tmp_path)
    assert "RESULT: RED" in out and "clone/evidence/x.png: personal-data term #1 (image text)" in out, out


@pytest.mark.parametrize("term,text,hit", [
    # a one-word term inside a longer everyday word is that word, not the name ("ray" in "array");
    # standing alone in any case, or inside a word that is not an everyday word, it still counts
    ("Ray", "const array = []", False), ("Ray", "rayon", False), ("Ray", "STRAY", False),
    ("Ray", "seen by Ray today", True), ("Ray", "RAY, JOHN", True), ("Ray", "openRayCase()", True),
    ("Ray", "ray_id", True), ("Ray", "x-ray", True), ("Will", "this will fail", True),
    ("Lee", "username lee", True), ("Smith", "jsmith", True), ("Smith", "JSMITH", True),
    ("Smith", "blacksmith", False),  # an everyday word holding the surname
])
def test_deid_term_inside_an_everyday_word(tmp_path, monkeypatch, term, text, hit):
    sys.path.insert(0, str(SCRIPTS))
    import deid_scan
    # the host dictionary differs (CI has none): pin the everyday words this test relies on
    monkeypatch.setattr(deid_scan, "KNOWN_WORDS", frozenset({"array", "rayon", "stray", "blacksmith", "will", "ray",
                                                            "smith", "const", "seen", "today"}))
    (tmp_path / "t.txt").write_text(term + "\n")
    assert bool(deid_scan.Terms(tmp_path / "t.txt").find(f"x {text} y")) is hit


def test_the_softwares_own_name_from_a_title_bar_is_listed_mapped_and_red_when_shipped(deid_root):
    """An EHR product's name read from the window title can be an everyday word, which no name or organisation
    harvester lists and personal_data drops. Synthetic ones here: a coined title-bar
    name ("Lumetrix"; a title segment of only dictionary words is a tab strip) and an everyday-word brand
    after "Powered by" ("Lighthouse")."""
    skills = SCRIPTS.parents[1]
    for d in ("trace-recordings", "clone-from-videos", "build-environment"):
        sys.path.insert(0, str(skills / d / "scripts"))
    import prep  # noqa: PLC0415
    import quick_prepare  # noqa: PLC0415
    texts = {f"f{i}": f"Search\nOps • Lumetrix • *TRAINING UNIT 4\nReferral {i}\nOrder\nPowered by Lighthouse"
             for i in range(3)}
    texts["f9"] = "Search\nA • Brovane • *TRAINING UNIT 4\nOrder"  # one frame: not a title the app keeps
    found = prep.pd_terms(texts, None)
    assert found["lumetrix"]["cat"] == found["lighthouse"]["cat"] == "vendors and products", found
    assert "brovane" not in found, found
    clone = deid_root / "clone"
    prep.write_draft(clone, found, 4, 4)
    keep, _ = quick_prepare.personal_data(clone / "private" / "pd_draft.txt", clone / "private" / "none.json")
    assert "Lighthouse" in keep, keep  # an everyday word, kept because it is the software's name
    (clone / "config.json").write_text(json.dumps({**json.loads((clone / "config.json").read_text()),
                                                   "clock": "2026-02-02T09:00:00Z"}))
    assert prep.surrogate_map(deid_root, found)
    org = json.loads((clone / "private" / prep.DRAFT_MAP).read_text())["maps"]
    sur = next(m["lighthouse"] for m in org.values() if isinstance(m, dict) and "lighthouse" in m)
    assert sur and "lighthouse" not in sur.lower(), org
    (clone / "personal_data.txt").write_text("\n".join(keep) + "\n")
    out_dir = deid_root / "dist"
    out_dir.mkdir()
    (out_dir / "index.html").write_text(f"<title>{sur}</title>\n")
    assert "RESULT: GREEN" in _deid(deid_root, "--export", str(out_dir))
    (out_dir / "index.html").write_text("<title>Lighthouse</title>\n")
    assert "dist/index.html:1: personal-data term #1" in _deid(deid_root, "--export", str(out_dir))
