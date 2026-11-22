"""Repair routing, nth in scrolling panels and the full-check lock:
- a golden step that throws on three walks goes to the task unit owning the task, with the row in its brief;
- --repair looks for a label in every file a page renders (frames, shell) and sends a missing frame control to the
  family's frame owner;
- with every copy of a label in one scrolling panel, nth counts the copies in and out of view;
- the full-check lock never holds the close-out (past the finish clock), and a waiter reuses the holder's result;
- the frame brief no longer promises record params."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_fanout import BC, fanout, git, proj  # noqa: F401
from test_049_m3 import HOLD, V, ctlog, red, repair, setup_repair

import walk_golden as wg  # noqa: E402

# ---- a step that throws on three walks


def test_a_step_that_throws_on_three_walks_goes_to_its_task_unit(proj, capsys):
    g, tasks = setup_repair(proj, {})
    row = ("RED orders-1 V2: the golden replay could not run to its end: step 4 click 'Save' throws Error: boom on "
           "three golden walks in a row, so running the check again will not help. This step throws every walk: "
           "rewrite it with a unique label, or report a walker bug. The task is not parked for it, but the build is "
           "held until its golden replays; its variants were not run")
    ctlog(proj, "20261114T000000Z", ["orders-1", "orders-2"], [row], int(time.time()))
    rc, out = repair(proj, capsys)
    assert rc == 0 and "run the task check again" not in out, out
    assert f"--claim task-orders-1 {tasks / 'orders-1.json'}" in out, out
    b = (proj / "clone" / "private" / "fanout" / "task-orders-1.md").read_text()
    assert row in b and "Failing step: step 4 click 'Save': throws on three golden walks" in b


def test_a_plain_infra_row_still_says_run_the_check_again(proj, capsys):
    setup_repair(proj, {})
    infra = ("RED orders-1 V2: the golden replay could not run to its end (Timeout 30000ms exceeded): a fault in the "
             "check, its browser or its server, not evidence about the task; run the check again")
    ctlog(proj, "20261114T000000Z", ["orders-1", "orders-2"], [infra], int(time.time()))
    rc, out = repair(proj, capsys)
    assert rc == 0 and "- orders-1: its replay stopped on a fault in the check" in out and "--claim" not in out, out


# ---- a family /patient/:id/{summary,orders} (T01 owns the frame, T02 is another unit's)


@pytest.fixture
def fam(proj):
    md = proj / "clone" / "trace" / "screens.md"
    rows = md.read_text().splitlines()
    rows[0] = "s001 | /patient/:id/summary | screen 1"
    rows[1] = "s002 | /patient/:id/orders | screen 2"
    md.write_text("\n".join(rows) + "\n")
    return proj


def owners(proj):
    plan = json.loads((proj / "clone" / "private" / "fanout" / "frames.json").read_text())
    groups = json.loads((proj / "clone" / "private" / "fanout" / "groups.json").read_text())
    unit_of = {t: g for g, ts in groups.items() for t in ts}
    assert plan["patient"]["owner"] == unit_of["T01"] != unit_of["T02"], (plan, groups)
    return unit_of["T01"], unit_of["T02"]


@pytest.mark.parametrize("where", ["frame", "shell"])
def test_a_label_the_frame_or_the_shell_draws_goes_to_the_task_unit(fam, capsys, where):
    """The tab `Orders` is in the frame owner's file (bench.frame) / `Inbox` in the lead's app.js: the label exists, so
    the golden missed the step that shows it. Before: fix-<the page's unit>, which then drew a second copy."""
    label = {"frame": "Orders", "shell": "Inbox"}[where]
    g, tasks = setup_repair(fam, {"s001": f"[1,1] {label}\n", "s002": f"[1,1] {label}\n"})
    own, other = owners(fam)
    if where == "frame":
        (fam / "app" / "screens" / f"{own}.js").write_text(
            "bench.frame = bench.frame || {};\nbench.frame['patient'] = (body) => "
            "'<div class=\"fam-patient\"><nav><a href=\"/x\" data-nav>Orders</a></nav>' + body + '</div>';\n")
    else:
        (fam / "app" / "app.js").write_text("const NAV = ['Home', 'Inbox'];\n")
    ctlog(fam, "20261114T000000Z", ["orders-1", "orders-2"], [red("orders-1", label, "/patient/R7/orders")],
          int(time.time()))
    rc, out = repair(fam, capsys)
    assert rc == 0 and "fix-" not in out and f"--claim task-orders-1 {tasks / 'orders-1.json'}" in out, out


def test_a_missing_frame_control_goes_to_the_frame_owner_never_to_the_page_unit(fam, capsys):
    g, tasks = setup_repair(fam, {"s001": "[1,1] Orders\n", "s002": "[1,1] Orders\n"})
    own, other = owners(fam)
    ctlog(fam, "20261114T000000Z", ["orders-1", "orders-2"], [red("orders-1", "Orders", "/patient/R7/orders")],
          int(time.time()))
    rc, out = repair(fam, capsys)
    assert rc == 0 and f"--claim fix-{own} {fam / 'app' / 'screens' / f'{own}.js'}" in out, out
    assert f"fix-{other}" not in out, out
    b = (fam / "clone" / "private" / "fanout" / f"fix-{own}.md").read_text()
    assert "You OWN the shared frame" in b and "Fix every frame item" in b


def test_a_missing_page_control_goes_to_its_unit_with_the_frame_rules(fam, capsys):
    g, tasks = setup_repair(fam, {"s002": "[1,1] Add order\n"})
    own, other = owners(fam)
    ctlog(fam, "20261114T000000Z", ["orders-1", "orders-2"], [red("orders-1", "Add order", "/patient/R7/orders")],
          int(time.time()))
    rc, out = repair(fam, capsys)
    assert rc == 0 and f"--claim fix-{other} " in out, out
    b = (fam / "clone" / "private" / "fanout" / f"fix-{other}.md").read_text()
    assert f"is drawn once by unit {own}" in b and "never draw the header" in b, b[-1500:]


# ---- the frame brief


def test_the_frame_brief_does_not_promise_record_params():
    plan = {"settings": {"owner": "g1", "type": "T01", "class": "fam-settings", "types": ["T01", "T02"],
                         "units": ["g1", "g2"]}}
    b = "\n".join(fanout.frame_lines("g1", plan))
    assert "(the record)." not in b and "`{}` on a page of the family whose route names no record" in b


# ---- a long form in a scrolling <main>, Save at its top and its bottom


FORM = """<!doctype html><html><body style="margin:0">
<header style="position:fixed;top:0;left:0;right:0;height:50px">Chart</header>
<main id="m" style="position:fixed;top:50px;bottom:0;left:0;right:0;overflow-y:auto"><form>
  <button type="button" onclick="document.body.dataset.hit='top'">Save</button>
  <div style="height:2400px">Fields</div>
  <button type="button" onclick="document.body.dataset.hit='bottom'">Save</button>
</form></main></body></html>"""


@pytest.fixture(scope="module")
def browser():
    pw, b = wg.open_browser()
    yield b
    b.close()
    pw.stop()


@pytest.mark.parametrize("scrolled", [False, True])
def test_nth_counts_every_copy_in_one_scrolling_panel(browser, scrolled):
    page = wg.new_page(browser, {"viewport": [800, 600]})
    try:
        page.set_content(FORM)
        if scrolled:
            page.evaluate("() => { const m = document.getElementById('m'); m.scrollTop = m.scrollHeight; }")
        loc, why = wg.resolve(page, {"click": "Save"})
        assert loc is None and why.startswith("ambiguous: two controls share this label"), why
        for nth, want in ((0, "top"), (1, "bottom")):
            loc, why = wg.resolve(page, {"click": "Save", "nth": nth})
            assert loc is not None and why is None, (nth, why)
            res = wg.do_step(page, {"click": "Save", "nth": nth}, {"agent_actions": []})   # the walker's own click
            assert res["ok"] and page.evaluate("() => document.body.dataset.hit") == want, (nth, scrolled, res)
            page.evaluate(f"() => {{ const m = document.getElementById('m'); m.scrollTop = {'m.scrollHeight' if scrolled else 0}; }}")
        loc, why = wg.resolve(page, {"click": "Save", "nth": 2})
        assert loc is None and why.startswith('"nth": 2 but only 2'), why
    finally:
        page.context.close()


# ---- the full-check lock


def lock_repo(tmp_path):
    r = tmp_path / "ws"
    r.mkdir()
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    h = tmp_path / "hold.py"
    h.write_text(HOLD)
    return r, h


PAST = """
import sys
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, sys.argv[3])
import holds
holds.past_finish = lambda *a, **k: (100.0, 90.0)
from bench_common import full_check_lock
from pathlib import Path
print("waited" if full_check_lock(Path(sys.argv[2]), "check_tasks") else "ran", flush=True)
"""


def test_past_the_finish_clock_a_full_check_takes_no_lock(tmp_path):
    r, h = lock_repo(tmp_path)
    p = tmp_path / "past.py"
    p.write_text(PAST)
    a = subprocess.Popen([sys.executable, str(h), str(V), str(r), "first", "20"], stdout=subprocess.PIPE, text=True)
    try:
        assert a.stdout.readline().strip() == "held"
        env = dict(os.environ, BENCH_FULL_CHECK_LOCK_TIMEOUT="3")
        env.pop("BENCH_FULL_CHECK_LOCKED", None)
        t = time.time()
        b = subprocess.run([sys.executable, str(p), str(V), str(r), str(BC / "hooks")], env=env, capture_output=True,
                           text=True, timeout=30)
        assert b.returncode == 0 and time.time() - t < 3 and b.stdout.strip().endswith("ran"), b.stdout + b.stderr
        assert "past the finish clock" in b.stdout and "waiting" not in b.stdout, b.stdout
    finally:
        a.kill()
        a.wait()


REUSE = """
import os, sys, time
sys.path.insert(0, sys.argv[1])
import check_tasks
class Srv:
    def __init__(self, *a, **k): pass
    def health(self): return {"sha": sys.argv[6]}
def slow(root, rows):
    with open(sys.argv[3], "a") as f:
        f.write(f"{sys.argv[4]} start {time.time()}\\n")
    time.sleep(2.0)
    return [], []
check_tasks.Env = Srv
check_tasks.static_findings = slow
check_tasks.dynamic_findings = lambda *a, **k: ([], False)
check_tasks.rule_findings = lambda *a, **k: []
check_tasks.port_lenient = lambda root, cfg, fit, f: f
os.chdir(sys.argv[2])
sys.exit(check_tasks.main(["--base-url", sys.argv[5]]))
"""


def test_a_waiting_full_check_reuses_the_result_of_the_check_it_waited_for(tmp_path):
    """The step-9 background quick_check (its own server port) holds the lock; the foreground check_tasks waits and,
    when that check tested HEAD and every task, prints its result instead of replaying the same build again."""
    r = tmp_path / "ws"
    (r / "clone" / "tasks").mkdir(parents=True)
    (r / "clone" / "config.json").write_text("{}")
    (r / "clone" / "tasks" / "t1.json").write_text(json.dumps({"id": "t1"}))
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    git(r, "add", "-A")
    git(r, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "-m", "init")
    old = time.time() - 600
    os.utime(r / "clone" / "tasks" / "t1.json", (old, old))
    head = git(r, "rev-parse", "HEAD")
    h, times = tmp_path / "h.py", tmp_path / "times.txt"
    h.write_text(REUSE)
    env = dict(os.environ)
    env.pop("BENCH_FULL_CHECK_LOCKED", None)

    def start(tag, port):
        return subprocess.Popen([sys.executable, str(h), str(V), str(r), str(times), tag, f"http://127.0.0.1:{port}",
                                 head], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    a = start("a", 9121)
    time.sleep(0.8)
    b = start("b", 9012)
    oa, ob = a.communicate(timeout=60)[0], b.communicate(timeout=60)[0]
    assert "RESULT: GREEN" in oa and b.returncode == 0, (oa, ob)
    assert "waiting: another full task check" in ob and "RESULT: GREEN" in ob, ob
    assert "the full task check that held the lock" in ob, ob
    assert [ln.split()[0] for ln in times.read_text().splitlines()] == ["a"]   # b never replayed


def test_a_waiter_whose_holder_tested_another_build_runs_its_own_check(tmp_path):
    r = tmp_path / "ws"
    (r / "clone" / "tasks").mkdir(parents=True)
    (r / "clone" / "config.json").write_text("{}")
    (r / "clone" / "tasks" / "t1.json").write_text(json.dumps({"id": "t1"}))
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    git(r, "add", "-A")
    git(r, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "-m", "init")
    h, times = tmp_path / "h.py", tmp_path / "times.txt"
    h.write_text(REUSE)
    env = dict(os.environ)
    env.pop("BENCH_FULL_CHECK_LOCKED", None)
    a = subprocess.Popen([sys.executable, str(h), str(V), str(r), str(times), "a", "http://127.0.0.1:9121", "dev"],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    time.sleep(0.8)
    b = subprocess.Popen([sys.executable, str(h), str(V), str(r), str(times), "b", "http://127.0.0.1:9012",
                          git(r, "rev-parse", "HEAD")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         env=env)
    a.communicate(timeout=60)
    ob = b.communicate(timeout=60)[0]
    assert "held the lock" not in ob and [ln.split()[0] for ln in times.read_text().splitlines()] == ["a", "b"], ob
