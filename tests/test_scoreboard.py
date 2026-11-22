"""Scoreboard (skills/clone-from-videos/scripts/scoreboard.py): one compact table of where the clone stands, read
from the newest outputs on disk, with one Next line ranked objective first. $0, read-only, ids and numbers only, never
the DONE marker, under 4,000 characters."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
SCRIPTS = PLUGIN / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(PLUGIN / "hooks"))
import holds  # noqa: E402
import scoreboard as sb  # noqa: E402
_b = lambda d: json.dumps({("spent_usd" if k == "cost_usd" else k): v for k, v in d.items()})  # the budget file names spend spent_usd

SECRET_ROUTE, SECRET_LABEL = "/patients/zq-ROUTE-417", "Quillonbrae Harrowgate"


def git(r, *a):
    return subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", *a], cwd=r, check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(r, msg="x"):
    git(r, "add", "-A")
    git(r, "commit", "-q", "--allow-empty", "-m", msg)
    return git(r, "rev-parse", "HEAD")


def mkproj(tmp_path, n_wf_types=2, n_sec_types=1):
    """A solo clone with T01..: workflow types first (one screen each, s001..), then secondary ones; 2 workflows."""
    r = tmp_path / "ws"
    (r / "clone" / "private" / "brief").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo", "budget_min": 90}))
    (r / ".gitignore").write_text("clone/private/\nclone/evidence/\n")
    lines = []
    for i in range(1, n_wf_types + n_sec_types + 1):
        t, s = f"T{i:02d}", f"s{i:03d}"
        kind = "workflow" if i <= n_wf_types else "secondary"
        lines.append(f"- {t} · {kind} · 1 screen(s) · x\n")
        (r / "clone" / "private" / "brief" / f"{t}.md").write_text(f"# {t}\n\n### {s} · {kind} · key frames V1/a\n")
    (r / "clone" / "private" / "brief.md").write_text("".join(lines))
    (r / "clone" / "private" / "goals.json").write_text(json.dumps({"wf-one": "g", "wf-two": "g"}))
    (r / "clone" / ".hooks").mkdir(parents=True)   # these tests rank after the first pass (opening.py)
    (r / "clone" / ".hooks" / "holds.json").write_text(json.dumps({"open:first_pass": "test"}))
    review_ran(r)   # these tests rank past the fidelity review (one group, its diffs file)
    units_ran(r)    # and past the task units (0.52.1): each workflow's unit has returned
    git(r, "init", "-q")
    commit(r, "init")
    return r


def units_ran(r, ks=(1, 2)):
    """clone/notes/reports/task-<k>.md for each k: the task unit of workflow k has returned (worklist.unit_ran)."""
    d = r / "clone" / "notes" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    for k in ks:
        (d / f"task-{k}.md").write_text("done\n")


def review_ran(r, groups=("A",), diffs=("A",)):
    """clone/private/review/index.md listing `## Group <G>` per group, and diffs_<G>.md for each of `diffs`."""
    d = r / "clone" / "private" / "review"
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.md").write_text("# Review\n\n" + "".join(f"## Group {g}\n- s001\n\n" for g in groups))
    for g in diffs:
        (d / f"diffs_{g}.md").write_text("- [x] applied\n")


def crawl(r, sha=None, **built):
    sha = sha or git(r, "rev-parse", "HEAD")
    (r / "clone" / "evidence").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "evidence" / f"built-{sha}.json").write_text(json.dumps(
        {"head": sha, "types": {t: {"built": b, "share": 1.0 if b else 0.0} for t, b in built.items()}}))


def scores(r, **per):
    d = {sid: {"route": SECRET_ROUTE, "elements": 30, "text": v[1], "strings": 9, "stub": None, "look": v[0],
               "layout": v[0], "colour": v[0]} for sid, v in per.items()}
    (r / "clone" / "private" / "compare").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "private" / "compare" / "scores.json").write_text(json.dumps(d))


def review(r, sid, body, critic=False):
    d = r / "clone" / "private" / "review"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{sid}{'.critic' if critic else ''}.md").write_text(body)


def task(r, name, wf=None):
    """A task naming its workflow (a task naming none covers none); by default the workflows in turn, so
    tasks a, b cover the first and second workflow and c, d are the second task of each."""
    d = r / "clone" / "tasks"
    d.mkdir(parents=True, exist_ok=True)
    wf = wf or ("wf-one", "wf-two")[len(list(d.glob("*.json"))) % 2]
    (d / f"{name}.json").write_text(json.dumps({"id": name, "goal": SECRET_LABEL, "evals": [], "workflow": wf}))


def inventory(r, n, none=0):
    """STATUS.md's task inventory: n option lines that ask for a task and `none` lines that give a reason instead."""
    lines = [f"- option {i}: frame f{i:03d}, record R{i}" for i in range(n)]
    lines += [f"- option x{i}: none (unrecorded): needs a screen no recording shows" for i in range(none)]
    p = r / "STATUS.md"
    old = p.read_text() if p.exists() else "# Status\n"
    p.write_text(old + "\n## Task inventory\n" + "\n".join(lines) + "\n\n## Notes\n")


def says(want, nxt):
    """want in Next; a target item may come as the floor item for the same screen (every type in these
    fixtures has one screen, so its best screen is also its floor screen)."""
    floor = want.replace("sits furthest below its target", "is the best screen of a single-screen type")
    return want in nxt or (floor != want and floor in nxt)


def full_check(r, **steps):
    sha = git(r, "rev-parse", "--short", "HEAD")
    ev = r / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / f"quick-{sha}.txt").write_text("\n".join(f"{k}: {v[0]}" for k, v in steps.items()) + "\n")
    (ev / f"quick-{sha}.json").write_text(json.dumps({"head": sha, "steps": {
        k: {"verdict": v[0], "lines": v[1]} for k, v in steps.items()}}))


def board(r):
    return sb.render(sb.collect(r))


def row(out, sid):
    return next(ln for ln in out.splitlines() if ln.startswith(sid + " "))


def finished(r):
    """Every objective gap closed: built on HEAD, a task per inventory line (four), GREEN, every screen at target."""
    for n in "abcd":
        task(r, n)
    inventory(r, 4, none=1)
    sha = commit(r)
    crawl(r, sha, T01=True, T02=True, T03=True)
    scores(r, s001=(0.7, 0.95), s002=(0.7, 0.95), s003=(0.7, 0.95))
    full_check(r, walk_golden=("GREEN", []), contract=("GREEN", []), check_tasks=("GREEN", []))


def test_each_screen_shows_reach_look_text_struct_and_critic_against_its_target(tmp_path):
    r = mkproj(tmp_path)
    sha = commit(r)
    crawl(r, sha, T01=True, T02=False, T03=True)
    scores(r, s001=(0.52, 0.81), s002=(0.70, 0.93))
    review(r, "s001", "### Structural\n- tab row missing\n- [x] header colour\n- ~~sidebar width~~\n"
                      "### Detail\n- radius\n- shade\n")
    review(r, "s002", "### Structural\n- none\n")
    review(r, "s002", "### Structural\n- table header fill differs\n", critic=True)
    review(r, "s003", "### Structural\n- [x] fixed\n")
    review(r, "s003", "### Structural\n- none left\n", critic=True)
    out = board(r)
    assert row(out, "s001").split()[:7] == ["s001", "T01", "w", "yes", ".52/.57", ".81/.90", ".52"]
    assert row(out, "s001").split()[-2:] == ["1", "-"]          # one open, two closed; no critic yet
    assert row(out, "s002").split()[3] == "no" and row(out, "s002").split()[-2:] == ["0", "1"]
    assert row(out, "s003").split()[-3:] == ["-", "0", "ok"]   # not shot; the critic closed it
    assert "Gaps: 1 unbuilt or unreached" in out


def test_ceilings_set_per_screen_targets_clamped(tmp_path):
    r = mkproj(tmp_path)
    (r / "clone" / "private" / "ceilings.json").write_text(json.dumps(
        {"s001": {"look": 0.5, "text": 0.9}, "s002": {"look": 0.95, "text": 0.5}}))
    scores(r, s001=(0.4, 0.8), s002=(0.4, 0.8), s003=(0.4, 0.8))
    out = board(r)
    assert ".40/.45" in row(out, "s001") and ".80/.85" in row(out, "s001")   # 0.9 x .5; 0.95 x .9
    assert ".40/.69" in row(out, "s002") and ".80/.80" in row(out, "s002")   # clamped high; clamped low
    assert ".40/.57" in row(out, "s003") and ".80/.90" in row(out, "s003")   # defaults


def test_workflows_show_task_golden_and_evals_from_the_full_check_on_head(tmp_path):
    r = mkproj(tmp_path)
    task(r, "first-task")
    commit(r)
    full_check(r, walk_golden=("RED", ["walk_golden: RED first-task stops at step 3"]), contract=("GREEN", []),
               check_tasks=("GREEN", []))
    out = board(r)
    assert "Workflows: 2 recorded, 1 task(s)" in out and "full check on HEAD: yes" in out
    assert re.search(r"^W1 +yes +RED +GREEN$", out, re.M) and re.search(r"^W2 +no +- +-$", out, re.M)
    (r / "app").mkdir()
    (r / "app" / "x.js").write_text("1\n")
    commit(r)  # an app commit since: that check no longer covers HEAD
    assert "full check on HEAD: no" in board(r) and re.search(r"^W1 +yes +- +-$", board(r), re.M)


def test_time_is_minutes_against_the_requests_stated_time(tmp_path, monkeypatch):
    r = mkproj(tmp_path)
    (r / "clone" / "private" / "request.txt").write_text("Build it. You have 2 hours. Each recording is 3 minutes long.")
    import stage
    monkeypatch.setattr(stage, "minutes", lambda root: 34.4)
    out = board(r)
    assert ("Time: minute 34; the request states 120 minutes (information: no clock closes out open work; FINISH NOW "
            "comes only near the run's spend or time limit)") in out
    (r / "clone" / "private" / "request.txt").write_text("Build it.")
    assert "the request states 90 minutes" in board(r)  # config budget_min when the text states none


# Visual first: a never-walked screen's walk and the loop on the first workflow screens, then workflows and
# tasks, then workflow targets, then a secondary screen's items. No per-screen critic item.
STEPS = ["unbuilt", "unwalked", "unreviewed", "task", "target", "struct", "none"]


@pytest.mark.parametrize("step", STEPS)
def test_next_names_one_gap_visual_first_with_goal_and_why(tmp_path, step):
    r = mkproj(tmp_path)
    want = {"unbuilt": "s001 (T01) is not built", "unreviewed": "s001 (T01) is not reviewed",
            "target": "s002 (T02) sits furthest below its target", "unwalked": "no reach walk of this commit confirms them",
            "task": "workflow W2 has no task yet", "struct": "s003 (T03) has 2 structural item(s) open",
            "none": "shows no open gap"}[step]
    done = set(STEPS[:STEPS.index(step)])
    if "unbuilt" in done:
        (r / "app").mkdir()
        (r / "app" / "a.js").write_text("// T01\n// T02\n// T03\n")
    if "unwalked" in done:
        crawl(r, commit(r), T01=True, T02=True, T03=True)
    if "task" in done:
        for n in "abcd":   # one per inventory line
            task(r, n)
        inventory(r, 4)
        crawl(r, commit(r), T01=True, T02=True, T03=True)
    else:
        task(r, "a")
    if "target" in done:
        scores(r, s001=(0.6, 0.92), s002=(0.6, 0.92), s003=(0.6, 0.92))
    else:
        scores(r, s001=(0.55, 0.92), s002=(0.30, 0.92), s003=(0.6, 0.70))
    if "struct" in done:
        review(r, "s003", "### Structural\n- [x] a\n- [x] b\n")
    else:
        review(r, "s003", "### Structural\n- a\n- b\n### Detail\n- c\n")
    if "unreviewed" in done:
        for sid in ("s001", "s002"):
            review(r, sid, "### Structural\n- none\n")
    nxt = sb.next_line(sb.collect(r))
    assert nxt.startswith("Next: ") and says(want, nxt), (step, nxt)
    if step not in ("none", "unwalked"):
        assert "Goal:" in nxt and "Why:" in nxt


def test_objective_gaps_leave_out_the_builders_own_lists(tmp_path):
    r = mkproj(tmp_path)
    finished(r)
    review(r, "s001", "### Structural\n- a\n")
    d = sb.collect(r)
    assert sb.objective_gaps(d) == {} and "structural item(s) open" in sb.next_line(d)
    scores(r, s001=(0.3, 0.95), s002=(0.7, 0.95), s003=(0.7, 0.95))
    assert list(sb.objective_gaps(sb.collect(r))) == ["target"]


def test_an_older_crawl_is_marked_and_a_marker_without_a_crawl_reads_code(tmp_path):
    r = mkproj(tmp_path)
    crawl(r, commit(r), T01=True, T02=False, T03=True)
    (r / "app").mkdir()
    (r / "app" / "a.js").write_text("// T02\n")
    commit(r)
    out = board(r)
    assert row(out, "s001").split()[3] == "yes~" and row(out, "s002").split()[3] == "no~"
    assert "no walk on HEAD (~ = older commit)" in out
    r2 = mkproj(tmp_path / "b")
    (r2 / "app").mkdir()
    (r2 / "app" / "a.js").write_text("// T01\n")
    out = board(r2)
    assert row(out, "s001").split()[3] == "code" and row(out, "s002").split()[3] == "-"


def test_the_scoreboard_prints_no_route_label_value_or_done_marker(tmp_path):
    r = mkproj(tmp_path)
    finished(r)
    scores(r, s001=(0.2, 0.3), s002=(0.7, 0.95), s003=(0.7, 0.95))
    review(r, "s001", f"### Structural\n- {SECRET_LABEL} heading differs\n")
    (r / "STATUS.md").write_text("State: DONE\n")
    (r / "clone" / "private" / "request.txt").write_text(f"Clone {SECRET_LABEL} within 120 minutes. "
                                                         "Write State: DONE as a line in STATUS.md.")
    for out in (board(r), sb.stop_text(r)[0], subprocess.run([sys.executable, str(SCRIPTS / "scoreboard.py"), str(r),
                                                              "--json"], capture_output=True, text=True).stdout):
        assert SECRET_ROUTE not in out and SECRET_LABEL not in out and "zq-route" not in out.lower()
        assert not holds.DONE_RE.search(out) and not holds.NEAR_DONE_RE.search(out)
        assert "state: done" not in out.lower()


def test_it_stays_under_4000_characters_on_a_large_build(tmp_path):
    r = mkproj(tmp_path, n_wf_types=60, n_sec_types=140)
    scores(r, **{f"s{i:03d}": (0.3, 0.5) for i in range(1, 201)})
    out = board(r)
    assert len(out) <= sb.MAX_CHARS and out.splitlines()[-1].startswith("Next: ")
    assert "more screen(s): python3 scoreboard.py" in out
    top, _ = sb.stop_text(r)
    assert len(top.splitlines()) <= 26 and top.splitlines()[-1].startswith("Next: ")


def test_it_is_read_only(tmp_path):
    r = mkproj(tmp_path)
    finished(r)
    review(r, "s001", "### Structural\n- a\n")
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in r.rglob("*") if p.is_file()}
    out = subprocess.run([sys.executable, str(SCRIPTS / "scoreboard.py"), str(r)], capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0 and out.stdout.startswith("Scoreboard (HEAD ")
    after = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in r.rglob("*") if p.is_file()}
    assert after == before


def test_an_empty_project_prints_a_board_and_never_raises(tmp_path):
    r = tmp_path / "empty"
    r.mkdir()
    out = board(r)
    assert out.startswith("Scoreboard (HEAD none") and out.splitlines()[-1].startswith("Next: ")


def seed(r, n, sha=None, dirty=False):
    sha = sha or git(r, "rev-parse", "HEAD")
    (r / "clone" / "evidence").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "evidence" / f"seed-{sha}.json").write_text(json.dumps(
        {"head": sha, "dirty": dirty, "open": [{"list": "l", "field": "f", "rows": [1]}] * n}))


def crawl_share(r, sha, **share):
    (r / "clone" / "evidence").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "evidence" / f"built-{sha}.json").write_text(json.dumps(
        {"head": sha, "types": {t: {"built": s >= 0.5, "share": s} for t, s in share.items()}}))


@pytest.mark.parametrize("case,want", [
    ("wf-task", "workflow W2 has no task yet"),          # a workflow task outranks secondary reach
    ("seed", "seed check on HEAD's records lists 2 item(s)"),  # so do seed items on HEAD
    ("loop", "s001 (T01) sits furthest below its target"),     # and the loop on a workflow screen
    ("stale-seed", "s003 (T03) is not reached by clicks"),     # a seed check of older records is no gap
    ("sec-target", "s003 (T03) sits furthest below its target"),  # secondary reach done: secondary loop
])
def test_next_puts_workflow_work_and_seed_before_secondary_reach(tmp_path, case, want):
    r = mkproj(tmp_path)
    task(r, "a")
    if case != "wf-task":
        for n in "bcd":   # one per inventory line
            task(r, n)
        inventory(r, 4)
    sha = commit(r)
    crawl_share(r, sha, T01=1.0, T02=1.0, T03=1.0 if case == "sec-target" else 0.0)
    for sid in ("s001", "s002"):   # the workflow screens' review is done (it ranks first, visual first)
        review(r, sid, "### Structural\n- none\n")
    low = {"loop": "s001", "sec-target": "s003"}.get(case)
    scores(r, **{s: ((0.3, 0.6) if s == low else (0.7, 0.95)) for s in ("s001", "s002", "s003")})
    if case == "seed":
        seed(r, 2)
    if case == "stale-seed":
        seed(r, 2)
        (r / "app").mkdir()
        (r / "app" / "a.js").write_text("// T01\n")
        crawl_share(r, commit(r), T01=1.0, T02=1.0, T03=0.0)
    d = sb.collect(r)
    assert says(want, sb.next_line(d)), (case, sb.next_line(d))
    assert ("seed" in sb.objective_gaps(d)) == (case == "seed")
    if case == "wf-task":   # the task-per-workflow match is by the workflow each names, and the board says so
        assert "(matched by the workflow each names)" in sb.render(d) and "workflow(s), name)" in sb.next_line(d)


@pytest.mark.parametrize("share,want,not_want", [
    (0.31, "shows under half its recorded text on the last walk (share .31)", "not reached by clicks"),
    (0.0, "is not reached by clicks from / on the last walk (share .00)", "under half"),
])
def test_a_reached_screen_under_half_its_text_says_so_with_its_share(tmp_path, share, want, not_want):
    r = mkproj(tmp_path)
    crawl_share(r, commit(r), T01=share, T02=1.0, T03=1.0)
    nxt = sb.next_line(sb.collect(r))
    assert want in nxt and not_want not in nxt, nxt


LOOP_S2 = "s002 (T02) sits furthest below its target"


@pytest.mark.parametrize("hist,gain,log,want,why", [
    ([["s001", 0.3]] * 3, 0.3, None, LOOP_S2, "at the last 3 stops"),   # stuck reach: the loop, not more reach
    ([["s001", 0.3]] * 3, 0.4, None, "s001 (T01)", None),     # a gain keeps it
    ([["s002", 0.3]] + [["s001", 0.3]] * 2, 0.3, None, "s001 (T01)", None),   # only 2 stops on it
    ([], 0.3, "page limit: MAX_PAGES=60 pages explored", LOOP_S2, "its page limit"),   # reach log says cut
    ([], 0.3, "WARN time limit: stopped after 9 page(s)", LOOP_S2, "its time limit"),
    ([], 0.3, "reach: 2/3 listed screens reachable", "s001 (T01)", None),   # a whole walk: reach stays first
])
def test_a_stuck_or_cut_reach_item_gives_way_to_the_loop(tmp_path, hist, gain, log, want, why):
    """An item named at 3 stops with no gain gives way once; a reach item gives way to
    the per-screen loop on the workflow screen furthest below target, and at every stop while the newest reach log
    reports a page or time limit (naming reach at every stop under a page limit would stall the session)."""
    r = mkproj(tmp_path)
    crawl_share(r, commit(r), T01=gain, T02=0.2, T03=1.0)
    scores(r, s002=(0.40, 0.95))
    (r / "clone" / ".hooks" / "holds.json").write_text(json.dumps({"next_hist": hist, "open:first_pass": "test"}))
    if log:
        (r / "clone" / "evidence" / "reach-20261111T000000Z-1.log").write_text(f"x\n\ncrawl:\n{log}\n")
    nxt = sb.next_line(sb.collect(r))
    assert nxt.startswith(f"Next: {want}") and "\n" not in nxt, nxt
    assert (f"Reach waits" in nxt) is bool(why) and (why or "") in nxt and SECRET_ROUTE not in nxt


@pytest.mark.parametrize("body,want", [("### Detail\n- radius\n", None), ("notes only\n", None),
                                       ("### Structural\n- none\n", 0), ("### Structural\n- a\n- [x] b\n", 1)])
def test_a_review_file_without_a_structural_heading_is_not_a_review(tmp_path, body, want):
    (tmp_path / "s.md").write_text(body)
    assert sb.structural(tmp_path / "s.md") == want


def test_a_task_inventory_never_raises_how_many_tasks_the_gap_asks_for(tmp_path):
    """clean2.12: the build needs one full-size task per recorded workflow; a STATUS.md task inventory, of any length,
    neither opens the task gap nor sets its count (per-option tasks were same-template copies that count once)."""
    r = mkproj(tmp_path)
    task(r, "a")
    task(r, "b")
    crawl_share(r, commit(r), T01=1.0, T02=1.0, T03=1.0)
    scores(r, s001=(0.7, 0.95), s002=(0.7, 0.95), s003=(0.7, 0.95))
    for sid in ("s001", "s002", "s003"):
        review(r, sid, "### Structural\n- none\n")
    assert "task2" not in sb.objective_gaps(sb.collect(r))
    inventory(r, 5, none=3)
    d = sb.collect(r)
    assert sb.task_need(d) == 2 and "task2" not in sb.objective_gaps(d)
    assert "inventory" not in sb.next_line(d).lower()


def test_while_the_first_pass_is_open_next_names_only_the_pass(tmp_path):
    """Before every type has code and every key frame is read, Next names the first pass and
    never a reach walk or a task (reach.py and quick_check.py are held until then)."""
    r = mkproj(tmp_path)
    (r / "clone" / ".hooks" / "holds.json").write_text("{}")
    (r / "app").mkdir()
    (r / "app" / "a.js").write_text("// T01\n")
    nxt = sb.next_line(sb.collect(r))
    assert nxt.startswith("Next: finish the first pass: no code: T02, T03 (no `// Tnn` registration"), nxt
    assert "reach.py on HEAD" not in nxt and "task" not in nxt.split("Why:")[0].lower().replace("first pass", "")
    (r / "app" / "a.js").write_text("// T01\n// T02\n// T03\n")
    (r / "clone" / "frames" / "V1").mkdir(parents=True)
    (r / "clone" / "frames" / "V1" / "a.jpg").write_bytes(b"x")
    assert "1 key frame(s) are unread" in sb.next_line(sb.collect(r))


@pytest.mark.parametrize("seeded,due,want", [
    (False, False, "s001 (T01) is not reviewed"),        # visual first: the loop on built workflow screens
    (False, True, "workflow W2 has no task yet"),        # TASKS_SPEND of the run: workflows and tasks move up
    (True, True, "seed check on HEAD's records lists 2 item(s)"),   # the seed stays ahead of them
])
def test_from_tasks_spend_workflows_and_tasks_rank_before_the_rest_of_the_visual_loop(tmp_path, seeded, due, want):
    """After the first pass the visual items lead; once holds.tasks_due (TASKS_SPEND of the launcher's spend
    cap) the fidelity review and the seed stay first, then the reach, workflow and task items, then the rest."""
    r = mkproj(tmp_path)
    task(r, "a")
    sha = commit(r)
    crawl_share(r, sha, T01=1.0, T02=1.0, T03=1.0)
    scores(r, s001=(0.7, 0.95), s002=(0.7, 0.95), s003=(0.7, 0.95))
    if seeded:
        seed(r, 2)
    (r / ".budget.json").write_text(_b(
        {"cost_usd": 0.5 if due else 0.1, "cap_usd": 1.0, "minutes": 50 if due else 5, "cap_min": 100}))
    d = sb.collect(r)
    assert d["tasks_due"] is due and want in sb.next_line(d), sb.next_line(d)
    names = [c[0] for c in sb._ranked(d)]
    assert names.index("review") < names.index("workflow") if not due else names.index("workflow") < names.index("review")


@pytest.mark.parametrize("groups,diffs,open_", [
    (("A", "B"), ("A",), True),        # one group's critic has not written its diffs file
    (("A", "B"), ("A", "B"), False),   # every group's diffs file exists: the review ran
    ((), ("A",), True),                # an index naming no group is no review
])
def test_the_fidelity_review_item_leads_until_every_groups_diffs_file_exists(tmp_path, groups, diffs, open_):
    r = mkproj(tmp_path)
    for f in ("index.md", "diffs_A.md"):
        (r / "clone" / "private" / "review" / f).rename(r / "clone" / "private" / "review" / f"{f}.old")
    review_ran(r, groups, diffs)
    (r / ".budget.json").write_text(_b({"cost_usd": 0.5, "cap_usd": 1.0}))  # tasks_due too
    d = sb.collect(r)
    assert d["review_open"] is open_
    assert sb.next_line(d).startswith("Next: the fidelity review") is open_, sb.next_line(d)


def test_critic_groups_cover_their_types_and_open_items_rank_in_the_lead(tmp_path):
    """A type listed under a group whose diffs file exists needs no per-screen review, and the critics' open
    items (neither `- [x]` nor `- [-]` with an allowed reason) rank before the loop and the tasks until tasks_due."""
    r = mkproj(tmp_path)
    task(r, "a")
    crawl_share(r, commit(r), T01=1.0, T02=1.0, T03=1.0)
    scores(r, s001=(0.7, 0.95), s002=(0.7, 0.95), s003=(0.7, 0.95))
    rv = r / "clone" / "private" / "review"
    (rv / "index.md").write_text("## Group A\n- T01 s001\n- T02 s002\n\n## Group B\n- T03 s003\n")
    (rv / "diffs_A.md").write_text("## T01\n- [ ] tab row missing\n- [x] header colour\n## T02\n- [-] deferred\n")
    (rv / "diffs_B.md").write_text("## T03\n- [x] done\n")
    d = sb.collect(r)
    assert d["critics"] == {"types": ["T01", "T02", "T03"], "open": 2, "total": 4}   # "deferred" is no allowed reason
    assert sb.next_line(d).startswith("Next: 2 of 4 critic items"), sb.next_line(d)
    assert not [c for c in sb._ranked(d) if c[0] == "review"]   # covered types: no per-screen review item
    (r / ".budget.json").write_text(_b({"cost_usd": 0.5, "cap_usd": 1.0}))
    names = [c[0] for c in sb._ranked(sb.collect(r))]
    assert names.index("workflow") < names.index("critics")   # tasks_due: workflows and tasks first


def test_a_task_unit_that_asked_for_seeded_records_is_named_until_the_seed_changes_then_runs_again(tmp_path):
    """0.52.3 (TASKGEN_AUDIT_0522: units stopped after the anchor because a further task needs a record only the lead
    may seed, and their report closed the workflow): the asks reach the lead's Next; a committed seed change re-opens the unit, a runtime write does not."""
    import os
    import time
    r = mkproj(tmp_path)
    task(r, "a")
    task(r, "b")
    rep = r / "clone" / "notes" / "reports" / "task-2.md"
    rep.write_text('done\nquestions:\n- seed: claims {"status": "denied", "code": "x1"}\n'
                   '- `seed: claims {"status": "open"}`\n')
    sha = commit(r)
    crawl_share(r, sha, T01=1.0, T02=1.0, T03=1.0)
    scores(r, s001=(0.7, 0.95), s002=(0.7, 0.95), s003=(0.7, 0.95))
    for sid in ("s001", "s002", "s003"):
        review(r, sid, "### Structural\n- none\n")
    os.utime(rep, (time.time() + 120,) * 2)   # the report came after every commit so far
    seed = r / "data" / "seed.json"
    seed.parent.mkdir(exist_ok=True)
    seed.write_text('{"run": 1}')                # a runtime write, uncommitted: the unit stays returned
    d = sb.collect(r)
    assert [(f["unit"], f["asks"]) for f in d["flows"]] == [(True, 0), (True, 2)]
    nxt = sb.next_pick(d)[2]
    assert "task unit of workflow W2 asks for 2 seeded record(s)" in nxt and "task-2.md" in nxt, nxt
    for f in (rep, r / "clone" / "notes" / "reports" / "task-1.md"):   # git's commit time has whole seconds
        os.utime(f, (time.time() - 120,) * 2)   # the lead commits the seed after both reports
    commit(r)
    d = sb.collect(r)
    # W2 re-runs for its asks; W1 holds its anchor alone, so a seed commit after its report re-runs it too (0.52.4)
    assert [f["unit"] for f in d["flows"]] == [False, False]
    assert "workflow W2 has a task but its task unit has not returned" in "\n".join(c[4] for c in sb._ranked(d))


def test_a_task_unit_that_is_running_is_no_next_item(tmp_path, monkeypatch):
    """0.52.3 (REVIEW_0522 P1 4: Next said "run --task-units and spawn" for the whole time a unit ran; fanout answered
    "nothing to start")."""
    import fanout
    r = mkproj(tmp_path)
    task(r, "a")
    task(r, "b")
    (r / "clone" / "notes" / "reports" / "task-2.md").unlink()
    sha = commit(r)
    crawl_share(r, sha, T01=1.0, T02=1.0, T03=1.0)
    scores(r, s001=(0.7, 0.95), s002=(0.7, 0.95), s003=(0.7, 0.95))
    for sid in ("s001", "s002", "s003"):
        review(r, sid, "### Structural\n- none\n")
    monkeypatch.setattr(fanout, "live_units", lambda root: {"task-2": ["x"]})
    d = sb.collect(r)
    assert [f["live"] for f in d["flows"]] == [False, True]
    assert "task unit has not returned" not in sb.next_pick(d)[2]


def test_a_workflow_whose_task_unit_never_returned_asks_for_the_unit_not_another_hand_written_task(tmp_path):
    """0.52.1 (TASKPROBE3: leads wrote one task per workflow, then Next went back to screens): a workflow with a task
    but no returned task unit is an objective gap whose Next item spawns the unit in the background."""
    r = mkproj(tmp_path)
    task(r, "a")
    task(r, "b")
    (r / "clone" / "notes" / "reports" / "task-2.md").unlink()
    sha = commit(r)
    crawl_share(r, sha, T01=1.0, T02=1.0, T03=1.0)
    scores(r, s001=(0.7, 0.95), s002=(0.7, 0.95), s003=(0.7, 0.95))
    for sid in ("s001", "s002", "s003"):
        review(r, sid, "### Structural\n- none\n")
    d = sb.collect(r)
    assert [f["unit"] for f in d["flows"]] == [True, False]
    assert [f["n"] for f in sb.objective_gaps(d).get("workflow", [])] == [2]
    nxt = sb.next_pick(d)[2]
    assert "workflow W2 has a task but its task unit has not returned" in nxt and "--task-units" in nxt, nxt
