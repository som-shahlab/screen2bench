"""Fixes:
- the frame owner's brief tells it to mark the active tab from location.pathname;
- a sign-in page under a record parameter never owns (nor renders) the family frame;
- a full check waits for a live lock holder (progress every 60 s) and takes over a dead holder's lock;
- the privacy unit starts once every unit owning app/, data/ or server.py files is final (task units do not
     delay it)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_fanout import fanout  # noqa: E402


def test_p2_1_owner_brief_marks_the_active_tab_from_the_location():
    plan = {"patient": {"owner": "g1", "type": "T01", "class": "fam-patient", "types": ["T01", "T02"],
                        "units": ["g1", "g2"]}}
    owner = "\n".join(fanout.frame_lines("g1", plan))
    assert "location.pathname" in owner and "aria-current" in owner, owner
    assert "location.pathname" not in "\n".join(fanout.frame_lines("g2", plan))


def test_p2_2_a_sign_in_page_under_the_record_param_never_owns_the_frame():
    types = {t: {"screens": [s]} for t, s in (("T01", "s001"), ("T02", "s002"), ("T03", "s003"))}
    routes = {"s001": "/portal/:payer/login", "s002": "/portal/:payer/claims", "s003": "/portal/:payer/status"}
    frames = {"s001": list("abcdefgh"), "s002": ["x"], "s003": ["y"]}   # the sign-in page has the most frames
    groups = {"g1": ["T01"], "g2": ["T02"], "g3": ["T03"]}
    plan = fanout.frame_plan(types, frames, routes, groups)
    assert plan["portal"]["owner"] == "g2" and plan["portal"]["types"] == ["T02", "T03"], plan
    # a list page under the same first segment carries no record parameter: never in the family either
    routes2 = {**routes, "s001": "/portal/claims"}
    assert fanout.frame_plan(types, frames, routes2, groups)["portal"]["types"] == ["T02", "T03"]
    # a sign-in page beside one record page leaves a one-type family: no shared frame
    assert fanout.frame_plan({k: types[k] for k in ("T01", "T02")}, frames, routes, groups) == {}


import os  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
import types  # noqa: E402

V = HERE.parent / "bench-clone" / "skills" / "verify-benchmark" / "scripts"
HOLD = """
import sys, time
sys.path.insert(0, sys.argv[1])
from bench_common import full_check_lock
from pathlib import Path
full_check_lock(Path(sys.argv[2]), sys.argv[3])
print("held", flush=True)
time.sleep(float(sys.argv[4]))
print("done", flush=True)
"""


def _repo(tmp_path):
    r = tmp_path / "ws"
    r.mkdir()
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    h = tmp_path / "hold.py"
    h.write_text(HOLD)
    return r, h


def _env(**kw):
    env = dict(os.environ, **kw)
    env.pop("BENCH_FULL_CHECK_LOCKED", None)
    return env


def test_p2_3_a_lock_whose_holder_is_dead_is_taken_over(tmp_path):
    """The lock file is still locked (a child of the dead check kept the descriptor) but its holder pid has ended."""
    import fcntl
    r, h = _repo(tmp_path)
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    path = r / ".git" / "bench-full-check.lock"
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.pwrite(fd, f"{dead.pid} {time.time():.0f}\n".encode(), 0)
        b = subprocess.run([sys.executable, str(h), str(V), str(r), "second", "0"], capture_output=True, text=True,
                           env=_env(BENCH_FULL_CHECK_LOCK_TIMEOUT="5"), timeout=30)
    finally:
        os.close(fd)
    assert b.returncode == 0 and "held" in b.stdout and "done" in b.stdout, b.stdout + b.stderr
    assert f"pid {dead.pid}" in b.stdout and "has ended" in b.stdout, b.stdout


def test_p2_3_a_live_holder_is_waited_on_past_480_s(tmp_path, monkeypatch, capsys):
    """A fake clock: each half-second poll advances 10 s, so the 3 s the holder runs are ~600 s of waiting."""
    sys.path.insert(0, str(V))
    import bench_common
    r, h = _repo(tmp_path)
    a = subprocess.Popen([sys.executable, str(h), str(V), str(r), "first", "3"], stdout=subprocess.PIPE, text=True)
    clock = [0.0]

    def sleep(s):
        time.sleep(0.05)
        clock[0] += 10.0
    fake = types.SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep, time=time.time, strftime=time.strftime,
                                 localtime=time.localtime)
    monkeypatch.setattr(bench_common, "time", fake)
    monkeypatch.setattr(bench_common, "_FULL_LOCK", [])
    monkeypatch.delenv("BENCH_FULL_CHECK_LOCKED", raising=False)
    monkeypatch.delenv("BENCH_FULL_CHECK_LOCK_TIMEOUT", raising=False)
    try:
        assert a.stdout.readline().strip() == "held"
        assert bench_common.full_check_lock(r, "check_tasks") is True
        out = capsys.readouterr().out
        assert clock[0] > 480, (clock[0], out)
        assert "RESULT: ERROR" not in out and out.count("still waiting") >= 8, out
        assert f"pid {a.pid}" in out, out
    finally:
        for fd in bench_common._FULL_LOCK:
            os.close(fd)
        os.environ.pop("BENCH_FULL_CHECK_LOCKED", None)
        a.kill()
        a.wait()


from test_049_m3 import claims_dir  # noqa: E402
from test_commit_units import cu, proj as cu_proj  # noqa: E402,F401
from test_fanout import proj  # noqa: E402,F401


def test_p2_4_a_live_task_unit_does_not_delay_the_privacy_unit(proj, capsys):
    c = claims_dir(proj)
    (c / "task-orders-1").write_text(f"{int(time.time())}\nclone/tasks/orders-1.json\n")
    assert fanout.main([str(proj), "--privacy"]) == 0, capsys.readouterr().out
    assert "--claim privacy" in capsys.readouterr().out
    (proj / "clone" / "private" / "fanout" / "privacy.md").unlink()
    (c / "fix-g1").write_text(f"{int(time.time())}\napp/screens/g1.js\n")   # a unit with app files still delays it
    assert fanout.main([str(proj), "--privacy"]) == 2
    out = capsys.readouterr().out
    assert "--privacy refused: fix-g1 still hold(s)" in out and "task-orders-1" not in out, out


def test_p2_4_a_task_units_later_commit_on_privacy_paths_is_left_out(cu_proj, capsys):
    p = cu_proj
    c = claims_dir(p)
    (c / "task-orders-1").write_text(f"{int(time.time())}\nclone/tasks/orders-1.json\n")
    assert fanout.main([str(p), "--privacy"]) == 0
    claim = next(ln for ln in capsys.readouterr().out.splitlines() if "--claim privacy" in ln)
    r = subprocess.run(claim, shell=True, cwd=p, capture_output=True, text=True, timeout=120)
    assert r.stdout.strip().endswith("CLAIMED privacy 4 paths"), r.stdout + r.stderr
    (p / "app" / "screens" / "g1.js").write_text("export const g1 = 2;\n")
    r = cu(p, "task-orders-1", "app/screens/g1.js")
    assert "left out 1 file(s) unit privacy is still building" in r.stdout, r.stdout
