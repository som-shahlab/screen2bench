"""Golden repair and the privacy pass run as units, not on the lead (fanout.py --repair / --privacy), and
full task checks of one repo run one at a time."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from test_fanout import BC, fanout, git, proj  # noqa: F401  (the fan-out fixture: 6 types, routes /pa../pf)
from test_commit_units import cu, proj as cu_proj  # noqa: F401  (a project with the personal-data hooks installed)

V = BC / "skills" / "verify-benchmark" / "scripts"
HINT = ("an agent cannot see it. Check the exact visible text (or label), or that an earlier step opens the screen it "
        "is on")


def red(tid: str, label: str, path: str) -> str:
    """A V2 RED line as check_tasks prints it for a golden step that found no control."""
    return (f"RED {tid} V2: the golden replay does not pass ([\"step 3 click '{label}': no visible control showing "
            f"'{label}': {HINT} (at http://127.0.0.1:9121{path})\"]): fix the app or the golden path; its variants "
            "were not run [VALIDITY: as written the task cannot be scored]")


def ctlog(r: Path, stamp: str, ids: list[str], lines: list[str], start: int, sha: str | None = None) -> Path:
    """A check_tasks log as check_tasks.py writes it: its task count, the build it tested, start stamp, ids, REDs."""
    p = r / "clone" / "evidence" / f"check_tasks-{stamp}-1.log"
    p.parent.mkdir(parents=True, exist_ok=True)
    reds = [ln for ln in lines if ln.startswith("RED ")]
    p.write_text("\n".join([f"check_tasks: {len(ids)} task(s)", f"build: {sha or git(r, 'rev-parse', 'HEAD')}",
                            f"check_tasks started {start}", "check_tasks ids: " + " ".join(ids), *reds,
                            "RESULT: RED" if reds else "RESULT: GREEN"]) + "\n")
    return p


def setup_repair(proj: Path, checklists: dict[str, str], ids=("orders-1", "orders-2")) -> tuple[str, Path]:
    """The fan-out fixture plus recorded checklists ({screen: text}) and task files written in the past."""
    assert fanout.main([str(proj)]) == 0
    groups = json.loads((proj / "clone" / "private" / "fanout" / "groups.json").read_text())
    g = next(k for k, ts in groups.items() if "T02" in ts)   # s002, route /pb
    for sid, text in checklists.items():
        (proj / "clone" / "private" / "packets" / sid).mkdir(parents=True, exist_ok=True)
        (proj / "clone" / "private" / "packets" / sid / "checklist.txt").write_text(f"# screen {sid}\n" + text)
    tasks = proj / "clone" / "tasks"
    tasks.mkdir(parents=True, exist_ok=True)
    old = time.time() - 600
    for i in ids:
        (tasks / f"{i}.json").write_text(json.dumps({"id": i, "workflow": "wf-" + i.split("-")[0]}))
        os.utime(tasks / f"{i}.json", (old, old))
    return g, tasks


def claims_dir(r: Path) -> Path:
    d = Path(git(r, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    d.mkdir(parents=True, exist_ok=True)
    return d


def test_repair_sends_a_task_fault_to_its_task_unit_and_an_app_fault_to_the_screens_fix_unit(proj, capsys):
    g, tasks = setup_repair(proj, {"s002": "[10,20] Submit order\n"}, ("orders-1", "orders-2", "notes-1"))
    task_line, app_line = red("orders-1", "Sbumit ordr", "/pb"), red("orders-2", "Submit order", "/pb")
    infra = ("RED notes-1 V2: the golden replay could not run to its end (boom): a fault in the check, its browser or "
             "its server, not evidence about the task; run the check again")
    ctlog(proj, "20261114T000000Z", ["orders-1", "orders-2", "notes-1"], [task_line, app_line, infra],
          int(time.time()))
    capsys.readouterr()
    assert fanout.main([str(proj), "--repair"]) == 0
    out = capsys.readouterr().out
    fan = proj / "clone" / "private" / "fanout"
    tb, ab = (fan / "task-orders-1.md").read_text(), (fan / f"fix-{g}.md").read_text()
    # the task unit owns exactly its task file, with the check's own line and the failing step
    assert f"You own exactly {tasks / 'orders-1.json'};" in tb and "app/screens" not in tb.split("## The task rules")[0]
    assert task_line in tb and "Failing step: step 3 click 'Sbumit ordr'" in tb
    assert "check_tasks.py --task orders-1" in tb and f"--final task-orders-1 {tasks / 'orders-1.json'}" in tb
    # the app fault goes to the fix unit owning the page's screen file, never to a task unit
    assert f"You own exactly {proj / 'app' / 'screens' / f'{g}.js'}" in ab and app_line in ab
    assert "Never edit a task file" in ab and "s002 route /pb" in ab
    assert not (fan / "task-orders-2.md").exists() and not (fan / "task-notes-1.md").exists()  # infra: no unit
    assert "- notes-1: its replay stopped on a fault in the check" in out
    assert f"--claim task-orders-1 {tasks / 'orders-1.json'}" in out
    assert f"--claim fix-{g} {proj / 'app' / 'screens' / f'{g}.js'}" in out
    assert "Spawn every unit in ONE message" in out and "Do not repair these goldens yourself" in out


def test_privacy_unit_waits_for_every_other_unit_to_be_final(proj, capsys):
    c = claims_dir(proj)
    (c / "fix-g1").write_text(f"{int(time.time())}\napp/screens/g1.js\n")
    assert fanout.main([str(proj), "--privacy"]) == 2
    out = capsys.readouterr().out
    assert "--privacy refused: fix-g1 still hold(s) a live claim" in out
    assert not (proj / "clone" / "private" / "fanout" / "privacy.md").exists()
    (c / "fix-g1").rename(c / ".released-fix-g1")   # its --final commit
    assert fanout.main([str(proj), "--privacy"]) == 0
    out = capsys.readouterr().out
    b = (proj / "clone" / "private" / "fanout" / "privacy.md").read_text()
    own = f"{proj / 'app'} {proj / 'actions'} {proj / 'data'} {proj / 'server.py'}"
    assert f"--claim privacy {own}" in out and "subagent_type bench-clone:builder" in out
    assert "privacy_fix.py" in b and "privacy_gate.sh" in b and f"--final privacy {own}" in b


def test_a_unit_commit_after_the_privacy_claim_is_left_out(cu_proj, capsys):
    p = cu_proj
    assert fanout.main([str(p), "--privacy"]) == 0
    claim = next(ln for ln in capsys.readouterr().out.splitlines() if "--claim privacy" in ln)
    r = subprocess.run(claim, shell=True, cwd=p, capture_output=True, text=True, timeout=120)
    assert r.stdout.strip().endswith("CLAIMED privacy 4 paths"), r.stdout + r.stderr
    (p / "app" / "screens" / "g1.js").write_text("export const g1 = 1;\n")
    (p / "actions").mkdir(exist_ok=True)
    (p / "actions" / "g1.py").write_text("X = 1\n")   # a fix unit's form actions are app code too
    r = cu(p, "fix-g1", "app/screens/g1.js", "actions/g1.py")
    assert "left out 2 file(s) unit privacy is still building" in r.stdout and r.stdout.rstrip().endswith(
        "NOTHING fix-g1"), r.stdout


HARNESS = """
import os, sys, time
sys.path.insert(0, sys.argv[1])
import check_tasks
def slow(root, rows):
    with open(sys.argv[3], "a") as f:
        f.write(f"{sys.argv[4]} start {time.time()}\\n")
    time.sleep(1.5)
    with open(sys.argv[3], "a") as f:
        f.write(f"{sys.argv[4]} end {time.time()}\\n")
    return [], []
check_tasks.static_findings = slow
check_tasks.dynamic_findings = lambda *a, **k: ([], False)
check_tasks.rule_findings = lambda *a, **k: []
os.chdir(sys.argv[2])
sys.exit(check_tasks.main(sys.argv[5:]))
"""


def test_two_full_task_checks_run_one_at_a_time_and_the_per_task_check_never_waits(tmp_path):
    r = tmp_path / "ws"
    (r / "clone" / "tasks").mkdir(parents=True)
    (r / "clone" / "config.json").write_text("{}")
    (r / "clone" / "tasks" / "t1.json").write_text(json.dumps({"id": "t1"}))
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    h, times = tmp_path / "h.py", tmp_path / "times.txt"
    h.write_text(HARNESS)

    def start(tag, *args):
        return subprocess.Popen([sys.executable, str(h), str(V), str(r), str(times), tag, *args],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    first = start("a")
    time.sleep(0.6)
    second, per_task = start("b"), start("c", "--task", "t1")
    outs = {t: p.communicate(timeout=60)[0] for t, p in (("a", first), ("b", second), ("c", per_task))}
    assert all("RESULT:" in o for o in outs.values()), outs   # both full checks (and the per-task one) finish
    assert "waiting: another full task check" in outs["b"] and "waiting" not in outs["a"] + outs["c"], outs
    t = {ln.split()[0] + ln.split()[1]: float(ln.split()[2]) for ln in times.read_text().splitlines()}
    assert t["bstart"] >= t["aend"]          # the second full check ran after the first, not beside it
    assert t["cstart"] < t["aend"]           # the per-task check ran beside it


QC_HARNESS = """
import sys, time
sys.path.insert(0, sys.argv[1])
import quick_check
calls = []
def same_head(root):
    calls.append(1)
    return None if len(calls) == 1 else (0, ["reused the first check's result"])
def hold(*a, **k):   # runs once the lock is held: keep it a while, then end as a finished check would
    time.sleep(1.5)
    raise SystemExit(0)
quick_check.same_head = same_head
quick_check.run_note = hold
sys.exit(quick_check.main([sys.argv[2]]))
"""


def test_a_second_full_quick_check_waits_then_reuses_the_first_ones_result(tmp_path):
    r = tmp_path / "ws"
    (r / "clone").mkdir(parents=True)
    (r / "clone" / "config.json").write_text("{}")
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    h = tmp_path / "qc.py"
    h.write_text(QC_HARNESS)
    run = lambda: subprocess.Popen([sys.executable, str(h), str(BC / "skills" / "clone-from-videos" / "scripts"),  # noqa: E731
                                    str(r)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    a = run()
    time.sleep(0.6)
    b = run()
    oa, ob = a.communicate(timeout=60)[0], b.communicate(timeout=60)[0]
    assert a.returncode == b.returncode == 0, (oa, ob)
    assert "waiting" not in oa and "quick_check: waiting: another full task check" in ob
    assert "reused the first check's result" in ob


# ---- every failing golden goes to its task unit unless the app provably lacks the control


def repair(proj, capsys) -> tuple[int, str]:
    capsys.readouterr()
    rc = fanout.main([str(proj), "--repair"])
    return rc, capsys.readouterr().out


def test_a_golden_label_shorter_than_the_recorded_one_goes_to_its_task_unit(proj, capsys):
    """The recording and the app show 'Submit order'; the golden says 'Submit'. A substring of a
    recorded line is a golden mistake: a fix unit would add a 'Submit' control to a correct screen."""
    g, tasks = setup_repair(proj, {"s002": "[10,20] Submit order\n"})
    ctlog(proj, "20261114T000000Z", ["orders-1", "orders-2"], [red("orders-1", "Submit", "/pb")], int(time.time()))
    rc, out = repair(proj, capsys)
    assert rc == 0 and f"--claim task-orders-1 {tasks / 'orders-1.json'}" in out, out
    assert "fix-" not in out and not (proj / "clone" / "private" / "fanout" / f"fix-{g}.md").exists()


def test_a_skipped_tab_goes_to_its_task_unit(proj, capsys):
    """The golden clicked a tab or row label without first opening the screen it is on: the label is recorded on
    another screen (s003), or only inside a longer recorded line (a tab strip read as one line), or the page's own
    code already has the control (it sits behind a tab of the same route). Each is the task file's fault."""
    g, tasks = setup_repair(proj, {"s002": "[10,20] Overview Clinical Notes\n[30,40] Coverages/Auth\n",
                                   "s003": "[5,5] Services\n"}, ("orders-1", "orders-2", "orders-3"))
    (proj / "app" / "screens" / f"{g}.js").write_text("const tabs = ['Overview', 'Coverages/Auth'];\n")
    ctlog(proj, "20261114T000000Z", ["orders-1", "orders-2", "orders-3"],
          [red("orders-1", "Services", "/pb"), red("orders-2", "Clinical", "/pb"),
           red("orders-3", "coverages/auth", "/pb")], int(time.time()))
    rc, out = repair(proj, capsys)
    assert rc == 0 and "fix-" not in out, out
    assert all(f"--claim task-orders-{n} {tasks / f'orders-{n}.json'}" in out for n in (1, 2, 3)), out


def test_a_control_recorded_on_that_screen_and_missing_from_the_app_goes_to_the_fix_unit(proj, capsys):
    g, tasks = setup_repair(proj, {"s002": "[10,20] Submit  ORDER\n[1,1] Cancel\n"})
    (proj / "app" / "screens" / f"{g}.js").write_text("h('button', {}, 'Cancel'); h('p', {}, 'Submit order form');\n")
    ctlog(proj, "20261114T000000Z", ["orders-1", "orders-2"], [red("orders-1", "Submit order", "/pb")],
          int(time.time()))
    rc, out = repair(proj, capsys)
    assert rc == 0 and f"--claim fix-{g} {proj / 'app' / 'screens' / f'{g}.js'}" in out, out
    assert "task-orders-1" not in out


# ---- per task, its newest covering check, as the build hold reads them


def test_a_green_per_task_check_newer_than_a_red_full_check_hides_no_other_task(proj, capsys):
    """The full check has orders-1 and orders-2 RED; a unit's `--task orders-2` run then ends GREEN.
    orders-1 is still RED in its newest covering check, so --repair must start its unit."""
    g, tasks = setup_repair(proj, {})
    t = int(time.time())
    ctlog(proj, "20261114T000000Z", ["orders-1", "orders-2"],
          [red("orders-1", "Sbumit", "/pb"), red("orders-2", "Sbumit", "/pb")], t)
    ctlog(proj, "20261114T000100Z", ["orders-2"], [], t + 60)
    rc, out = repair(proj, capsys)
    assert "nothing to repair" not in out and rc == 0, out
    assert f"--claim task-orders-1 {tasks / 'orders-1.json'}" in out and "task-orders-2" not in out, out


def test_a_red_from_an_older_build_starts_no_unit_and_is_never_nothing_to_repair(proj, capsys):
    g, tasks = setup_repair(proj, {})
    old = git(proj, "rev-parse", "HEAD")
    ctlog(proj, "20261114T000000Z", ["orders-1", "orders-2"], [red("orders-1", "Sbumit", "/pb")], int(time.time()),
          sha=old)
    (proj / "app" / "screens" / "g1.js").write_text("export const g1 = 2;\n")
    git(proj, "add", "app/screens/g1.js")
    git(proj, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "-m", "app")
    rc, out = repair(proj, capsys)
    assert rc == 2 and "nothing to repair" not in out, out
    assert "- orders-1: RED in check_tasks-20261114T000000Z-1.log, but that check is stale" in out
    assert "--claim" not in out


def test_repair_ports_follow_the_task_units_ports(proj, capsys):
    """Task units take lo+40+k, one per workflow; with 12 workflows repair units start after them."""
    g, tasks = setup_repair(proj, {})
    (proj / "clone" / "private" / "goals.json").write_text(json.dumps({f"wf-{i}": "x" for i in range(12)}))
    ctlog(proj, "20261114T000000Z", ["orders-1", "orders-2"], [red("orders-1", "Sbumit", "/pb")], int(time.time()))
    rc, out = repair(proj, capsys)
    b = (proj / "clone" / "private" / "fanout" / "task-orders-1.md").read_text()
    assert rc == 0 and "Your port: 9153." in b, b[:600]


# ---- a full check waits while another holds the lock, at most FULL_CHECK_LOCK_WAIT_S, then says what to do and exits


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


def test_a_full_check_that_cannot_get_the_lock_in_time_names_the_holder_and_exits(tmp_path):
    sys.path.insert(0, str(V))
    import bench_common
    assert bench_common.FULL_CHECK_LOCK_WAIT_S == 1800   # a hard ceiling of 30 min; a live holder is waited on
    r = tmp_path / "ws"
    r.mkdir()
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    h = tmp_path / "hold.py"
    h.write_text(HOLD)
    a = subprocess.Popen([sys.executable, str(h), str(V), str(r), "first", "20"], stdout=subprocess.PIPE, text=True)
    try:
        assert a.stdout.readline().strip() == "held"
        env = dict(os.environ, BENCH_FULL_CHECK_LOCK_TIMEOUT="1")
        env.pop("BENCH_FULL_CHECK_LOCKED", None)
        t = time.time()
        b = subprocess.run([sys.executable, str(h), str(V), str(r), "second", "0"], env=env, capture_output=True,
                           text=True, timeout=15)
        assert b.returncode == 2 and time.time() - t < 10, b.stdout + b.stderr
        hhmm = time.strftime("%H:%M")
        assert "second: waiting: another full task check" in b.stdout
        assert (f"RESULT: ERROR the full task check pid {a.pid} (started " in b.stdout
                and f"If it is stuck, stop it (kill {a.pid}); otherwise let it finish. Then run this check again"
                in b.stdout), b.stdout
        assert "held" not in b.stdout and hhmm[:2] in b.stdout
    finally:
        a.kill()
        a.wait()
