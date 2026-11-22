"""Two faults first seen on a Linux runner, each one real for any build:
- compare_sheet / review_pairs stopped a clone server by terminating only the shell that `start` runs under; a start
  command the shell does not exec into (a wrapper script, npm) left the server holding its port.
- stage --revert committed with the machine's git identity; on a machine with none the commit failed and the revert
  was reported as done."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_sheet  # noqa: E402
import stage  # noqa: E402
import test_stage as tst  # noqa: E402


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.parametrize("start", [
    "{py} -c '{body}' {pidfile}; echo stopped",   # the shell waits on its child: terminating the shell alone leaks it
    "exec {py} -c '{body}' {pidfile}",            # the shell becomes the server
])
def test_stop_ends_the_server_the_start_shell_launched(tmp_path, start):
    pidfile = tmp_path / "pid"
    body = "import os, sys, time; open(sys.argv[1], \"w\").write(str(os.getpid())); time.sleep(60)"
    srv = subprocess.Popen(start.format(py=sys.executable, body=body, pidfile=pidfile), shell=True,
                           start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.time() + 10
    while not (pidfile.exists() and pidfile.read_text()) and time.time() < end:
        time.sleep(0.05)
    pid = int(pidfile.read_text())
    try:
        compare_sheet.stop(srv)
        assert srv.returncode is not None, "stop() returned without reaping the start shell"
        end = time.time() + 3
        while _alive(pid) and time.time() < end:
            time.sleep(0.05)
        assert not _alive(pid), "the server outlived stop()"
    finally:
        if _alive(pid):
            os.kill(pid, 9)   # own child only


@pytest.mark.parametrize("name, email, env, strict, want", [
    (None, None, {}, True, ("bench-clone", "bench-clone@example.invalid")),   # a runner with no identity at all
    ("Builder", "b@example.invalid", {}, True, ("Builder", "b@example.invalid")),   # a configured identity is kept
    ("Builder", None, {}, True, ("Builder", "bench-clone@example.invalid")),  # only the missing part is filled
    ("Builder", None, {"EMAIL": "e@example.invalid"}, False, ("Builder", "e@example.invalid")),   # EMAIL is kept
    ("Builder", None, {"EMAIL": "e@example.invalid"}, True, ("Builder", "bench-clone@example.invalid")),  # unless ignored
    (None, None, {"GIT_AUTHOR_NAME": "Envy", "GIT_AUTHOR_EMAIL": "v@example.invalid"}, True,
     ("Envy", "v@example.invalid")),   # an author-only env identity: the committer still gets one, the author is kept
])
def test_revert_commits_with_or_without_a_git_identity(tmp_path, monkeypatch, name, email, env, strict, want):
    proj = tst.proj.__wrapped__(tmp_path)
    gc = tmp_path / "gitconfig"
    gc.write_text("[user]\n" + ("\tuseConfigOnly = true\n" if strict else "") + (f"\tname = {name}\n" if name else "")
                  + (f"\temail = {email}\n" if email else ""))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gc))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    tst.check(proj)
    assert tst.nxt(proj)[0] == 0
    tst.g(proj, "rm", "-q", "clone/tasks/t2.json")
    tst.commit(proj, "new.js", "x\n")
    code, msg = stage.revert(proj, stage.current(proj), yes=True)
    assert code == 0 and "covers them" in msg, msg
    assert tst.g(proj, "log", "-1", "--format=%s") == "revert to stage-1-ok"
    assert tuple(tst.g(proj, "log", "-1", "--format=%an %ae").split()) == want
    assert not (proj / "new.js").exists()
