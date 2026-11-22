"""Stop-time rules (hooks/holds.py, worklist.reminder, stop_nudge.py, post_tool.py, session_context.py
segments).

Unit tests on a synthetic solo clone, a driver test whose fake session calls the real hooks (a build that writes DONE
early ends DONE_RUN on its first resume or sooner, never "gave up"), and fire tests on copies of three recorded plugin
build end states (skipped when those run dirs are absent). Hooks run with HOME and XDG_CACHE_HOME in tmp, so nothing is
written to the real cache.
"""
import contextlib
import importlib
import io
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
HOOKS = PLUGIN / "hooks"
sys.path.insert(0, str(HOOKS))
holds = importlib.import_module("holds")
ALWAYS = ("walk_golden", "contract", "check_tasks", "check_env", "privacy_gate")
REMIND = "work-list item(s) are open"
WRAP = ("wrap-up", "70%", "time is short")   # no time-based release text
CHECK_TASK = {"id": "b1", "command": "python3 /p/scripts/quick_check.py /ws"}   # a check in the background
TASK8 = json.dumps({"id": "wf-1", "workflow": "v1", "golden": [{"click": "Next"}] * 20}) + "\n"   # a task item 3 accepts (20 to 80 actions)
SERVER_TASK = {"id": "s1", "command": "python3 server.py 13600"}                 # a dev server, up all build


def git(root, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=root, capture_output=True,
                          text=True, check=True).stdout.strip()


class Clone:
    """A solo clone with a full check on HEAD (finish GREEN unless told), driven through the real hooks."""

    def __init__(self, tmp, mode="solo", budget=120, ago=30, at=1, finish="GREEN", root=None):
        self.tmp = tmp
        self.env = {**{k: v for k, v in os.environ.items() if k not in ("CLAUDE_PLUGIN_ROOT", "CLAUDE_PROJECT_DIR")},
                    "HOME": str(tmp / "home"), "XDG_CACHE_HOME": str(tmp / "cache"),
                    "BENCH_CLONE_BUILD_HOLD": "off"}  # these test the other Stop mechanisms (test_build_hold.py)
        self.tr = tmp / f"{uuid.uuid4().hex[:12]}.jsonl"
        self.tr.write_text(TASK8)
        if root is not None:
            self.root = root
            return
        self.root = r = tmp / "ws"
        (r / "clone" / "private").mkdir(parents=True)
        (r / "clone" / "evidence").mkdir()
        (r / "clone" / "evidence" / "validate.txt").write_text("EXIT 0\n")   # the request's task checker passed
        cfg = {"build_mode": mode, **({"budget_min": budget} if budget else {})}
        (r / "clone" / "config.json").write_text(json.dumps(cfg))
        (r / ".gitignore").write_text("clone/evidence/\nclone/private/\n")
        (r / "app").mkdir()
        (r / "app" / "app.js").write_text("1\n")
        (r / "clone" / "private" / "brief.md").write_text("".join(f"- T0{k} · workflow · 1 screen(s) · x\n"
                                                                  for k in (1, 2, 3)))
        (r / "STATUS.md").write_text("# Status\n")
        git(r, "init", "-q")
        git(r, "add", "-A")
        git(r, "commit", "-qm", "app")
        self.check(finish)
        self.set(ago=ago, at=at)

    def check(self, finish="GREEN"):
        sha = git(self.root, "rev-parse", "--short", "HEAD")
        body = "".join(f"{k}: {'RED' if k == 'privacy_gate' and finish == 'RED' else 'GREEN'}\n" for k in ALWAYS)
        f = self.root / "clone" / "evidence" / f"quick-{sha}.txt"
        f.write_text(body + f"RESULT: {finish} head {sha}\n")
        return f

    def built(self, unbuilt=(), types=("T01", "T02", "T03")):
        """A fake clone/evidence/built-<HEAD>.json in reach.py's schema (reach.py writes the real one)."""
        sha = git(self.root, "rev-parse", "HEAD")
        d = {"head": sha, "types": {t: {"built": t not in unbuilt, "share": 0.2 if t in unbuilt else 0.8}
                                    for t in types}, "all_built": not unbuilt}
        f = self.root / "clone" / "evidence" / f"built-{sha[:7]}.json"
        f.write_text(json.dumps(d))
        return f

    def set(self, ago=None, at=None, seg=None):
        priv = self.root / "clone" / "private"
        if ago is not None:
            (priv / "build_start").write_text(f"{time.time() - ago * 60:.0f}\n")
        if at is not None:
            (priv / "stage").write_text(f"{at}\n")
        if seg is not None:
            holds.hooks_dir(self.root)
            (self.root / "clone" / ".hooks" / "segment").write_text(f"{seg} 0\n")

    def run(self, name, payload):
        p = subprocess.run([sys.executable, str(HOOKS / name)], input=json.dumps(payload), capture_output=True,
                           text=True, env=self.env, timeout=30)
        assert p.returncode == 0, p.stderr
        assert "error" not in p.stderr, p.stderr
        return p.stdout

    def stop(self, active=False, **extra):
        out = self.run("stop_nudge.py", {"hook_event_name": "Stop", "cwd": str(self.root), "stop_hook_active": active,
                                         "transcript_path": str(self.tr), **extra})
        return json.loads(out)["reason"] if out else ""

    def post(self, event="PostToolUse", tool="Write"):
        out = self.run("post_tool.py", {"hook_event_name": event, "cwd": str(self.root), "tool_name": tool,
                                        "transcript_path": str(self.tr), "tool_input": {}})
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    def start(self, source):
        return self.run("session_context.py", {"hook_event_name": "SessionStart", "source": source,
                                               "cwd": str(self.root)})


@pytest.fixture
def mk(tmp_path):
    return lambda **kw: Clone(tmp_path, **kw)


# ---------------------------------------------------------------- who is reminded, and when
@pytest.mark.parametrize("kw,reminded", [
    ({}, True),
    ({"mode": "workflow"}, False),    # workflow builds are led through NOW.md
    ({"budget": None}, True),         # no stated budget: the reminder all the same
    ({"ago": None}, True),            # no start marker, no transcript time: the reminder all the same
])
def test_the_reminder_needs_a_solo_build_and_no_clock_releases_anything(mk, kw, reminded):
    """There is no wrap-up at 70% of the stated time; past it nothing changes."""
    c = mk(**kw)
    assert (REMIND in c.stop()) is reminded
    if kw.get("ago", 1) is not None:
        c.set(ago=101)
    c.tr = c.tmp / f"{uuid.uuid4().hex[:12]}.jsonl"
    c.tr.write_text(TASK8)
    late = c.stop()
    assert not any(w in late for w in WRAP)


def test_transcript_start_past_the_old_release_minute_changes_nothing(mk):
    c = mk(ago=None)
    c.tr.write_text(json.dumps({"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 105 * 60))})
                    + "\n")
    first = c.stop()   # minute 105 of 120: the usual reminder, no wrap-up
    assert REMIND in first and not any(w in first for w in WRAP)


def test_no_release_constant_is_left():
    import stage
    assert not hasattr(holds, "RELEASE_FRAC") and not hasattr(stage, "RELEASE_FRAC")
    assert not hasattr(holds, "release_text") and not hasattr(stage, "deadline")
    assert not hasattr(stage, "DEADLINES") and not hasattr(holds, "LIFT_RESUMES")


@pytest.mark.parametrize("running", ["background", "pid"])
def test_a_running_check_never_blocks_beyond_the_one_reminder_and_paused_is_silent(mk, running):
    """A check in the background or a full quick_check running gets no stop block of its own (repeated blocks can end
    a build); its notification wakes the session. The work-list reminder still shows once."""
    c = mk()
    kw = {"background_tasks": [CHECK_TASK]} if running == "background" else {}
    if running == "pid":
        (c.root / "clone" / "private" / ".quick_check.pid").write_text(str(os.getpid()))
    got = [c.stop(**kw) for _ in range(4)]
    assert REMIND in got[0] and got[1:] == [""] * 3 and not any("do not wait" in g for g in got)
    (c.root / "clone" / "NOW.md").write_text("State: PAUSED\n")
    assert c.stop() == ""


def test_one_reminder_then_only_after_a_commit_changes_app_or_tasks(mk):
    c = mk()
    first = c.stop()
    assert REMIND in first and "[ ] 2a" in first and "T01" in first
    assert [c.stop(active=i % 2 == 0) for i in range(5)] == [""] * 5          # no change: no reminder, no block
    (c.root / "README.md").write_text("notes\n")
    git(c.root, "add", "-A")
    git(c.root, "commit", "-qm", "notes")
    assert c.stop() == ""                                                # a notes commit is no app change
    (c.root / "app" / "app.js").write_text("// T01\n")                  # uncommitted: a dev-server write is no commit
    assert c.stop() == ""
    git(c.root, "commit", "-qam", "T01")
    second = c.stop()
    assert REMIND in second and "1 built (unverified" in second
    assert c.stop() == ""
    (c.root / "clone" / "tasks").mkdir(parents=True)
    (c.root / "clone" / "tasks" / "t.json").write_text(TASK8)
    git(c.root, "add", "-A")
    git(c.root, "commit", "-qm", "task")
    assert REMIND in c.stop()
    assert holds.count(c.root, "reminders") == 3


def test_a_premature_done_is_neither_refused_nor_argued_with(mk):
    c = mk()
    (c.root / "STATUS.md").write_text("State: DONE\n")
    first = c.stop()
    assert REMIND in first and "State: ACTIVE" not in first and "not done" not in first.lower()
    assert c.post() == "" and c.stop() == ""


@pytest.mark.parametrize("line,said", [
    ("State: DONE, with the exceptions under UNVERIFIED", True),   # text goes on after DONE: named once
    ("**State:** DONE (see UNVERIFIED)", True),
    ("State: DONE", False),
    ("State: NOT DONE", False),
])
def test_a_done_line_that_goes_on_after_done_is_named_once(mk, line, said):
    c = mk()
    (c.root / "STATUS.md").write_text(f"# Status\n\n\n{line}\n")   # blank lines: the line number is the state line's
    first = c.stop()
    assert ("goes on after DONE" in first) is said
    if said:
        assert "STATUS.md line 4" in first and "If the build is done" in first and "`" not in first
        assert "goes on after DONE" not in c.stop()


def test_past_the_old_release_minute_the_stops_and_notes_are_the_usual_ones(mk):
    """Minute 101 of 120 gives the one reminder, then nothing; no release note, no revert."""
    c = mk(ago=101)
    got = [c.stop(active=i > 0, background_tasks=[CHECK_TASK]) for i in range(4)]
    assert REMIND in got[0] and got[1:] == [""] * 3
    assert "--revert" not in got[0] and not any(w in g for g in got for w in WRAP)
    note = c.post()
    assert not any(w in note for w in WRAP)


# ---------------------------------------------------------------- segments
def test_a_resume_opens_a_segment_and_compact_or_clear_does_not(mk):
    c = mk()
    c.start("startup")
    assert holds.segment(c.root) == 1
    for src, want in (("compact", 1), ("clear", 1), ("resume", 2), ("compact", 2), ("startup", 2), ("resume", 3)):
        c.start(src)
        assert holds.segment(c.root) == want, src
    assert git(c.root, "status", "--porcelain") == ""   # clone/.hooks ignores itself


def test_a_broken_segment_file_fails_open(mk):
    c = mk()
    holds.hooks_dir(c.root)
    (c.root / "clone" / ".hooks" / "segment").write_text("garbage")
    assert holds.segment(c.root) == 1
    c.start("resume")
    assert holds.segment(c.root) == 2


# ---------------------------------------------------------------- driver: a held build ends DONE_RUN
# BENCH_CLONE_DRIVER: an external build driver whose DONE_RE line this rule must match; checked only when set.
DRIVER = Path(os.environ.get("BENCH_CLONE_DRIVER") or "/nonexistent")
DONE_RE = re.compile(r"(?im)^[\s>*_#|\-]*state\W*\s*done[\s*_|.\x60]*$")   # build_lib.py DONE_RE, verbatim
MAX_RESUMES = 5


def done_marker(ws):  # build_lib.done_marker
    import glob
    cands = []
    for n in ("NOW.md", "STATUS.md"):
        cands += [os.path.join(ws, n)] + glob.glob(os.path.join(ws, "*", n))
    for p in cands:
        try:
            if DONE_RE.search(open(p, errors="replace").read()):
                return p
        except OSError:
            pass
    return None


def drive(run, ws):
    """build_lib.cmd_driver's loop: DONE is read only after a session ends; 5 resumes, then it gives up."""
    resumes = 0
    run(None)
    while True:
        if done_marker(ws):
            return "DONE_RUN", resumes
        if resumes >= MAX_RESUMES:
            return "GAVE_UP", resumes
        resumes += 1
        run("sid-1")


def test_the_driver_test_uses_the_drivers_own_done_rule():
    assert DONE_RE.pattern == holds.DONE_RE.pattern
    if DRIVER.is_file():
        line = next(ln for ln in DRIVER.read_text().splitlines() if ln.startswith("DONE_RE = "))
        assert repr(DONE_RE.pattern) in line or DONE_RE.pattern in line


def _call(mod, payload):
    old_in, buf = sys.stdin, io.StringIO()
    sys.stdin = io.StringIO(json.dumps(payload))
    try:
        with contextlib.redirect_stdout(buf):
            assert mod.main() == 0
    finally:
        sys.stdin = old_in
    return buf.getvalue()


def test_driver_a_build_that_writes_done_early_ends_done_run_never_gave_up(mk, monkeypatch):
    """An early DONE (minute ~30, every session) with the build hold off: nothing refuses or argues with it, the first
    stop gets the one reminder, the next stop goes through, and the driver sees DONE: DONE_RUN with no resume spent
    (there is no resume counter). Under the build hold an early DONE is refused and set back (test_build_hold.py)."""
    c = mk()
    monkeypatch.setenv("XDG_CACHE_HOME", str(c.tmp / "cache"))
    monkeypatch.setenv("BENCH_CLONE_BUILD_HOLD", "off")
    sn, pt, sc = (importlib.import_module(m) for m in ("stop_nudge", "post_tool", "session_context"))
    status = c.root / "STATUS.md"
    base = {"cwd": str(c.root), "transcript_path": str(c.tr)}

    def session(sid):
        _call(sc, {**base, "hook_event_name": "SessionStart", "source": "resume" if sid else "startup"})
        status.write_text("State: DONE\n")
        _call(pt, {**base, "hook_event_name": "PostToolUse", "tool_name": "Write", "tool_input": {}})
        active = False
        for _ in range(20):
            out = _call(sn, {**base, "hook_event_name": "Stop", "stop_hook_active": active})
            if not out:
                return
            active = True
        raise AssertionError("the stop hook never let the session end")

    assert drive(session, str(c.root)) == ("DONE_RUN", 0)


# ---------------------------------------------------------------- fire tests on copies of recorded plugin build end states
# BENCH_CLONE_ARCHIVE: a directory of archived builds; these tests read the end states end-pa, end-denials and
# end-dme (each with ws/ and stream.jsonl) and skip when the variable is unset or one is missing.
RUNS = Path(os.environ.get("BENCH_CLONE_ARCHIVE") or "/nonexistent")
RECORDED_BUILDS = {"pa": "end-pa", "denials": "end-denials", "dme": "end-dme"}


@pytest.fixture(scope="module")
def recorded_builds(tmp_path_factory):
    if not all((RUNS / d / "ws" / "clone" / "config.json").is_file() for d in RECORDED_BUILDS.values()):
        pytest.skip("BENCH_CLONE_ARCHIVE not set or the archived end states are missing")
    base = tmp_path_factory.mktemp("recorded")
    out = {}
    for k, d in RECORDED_BUILDS.items():
        subprocess.run(["cp", "-R", str(RUNS / d / "ws"), str(base / k)], check=True)
        out[k] = base / k
    return base, out


@pytest.fixture
def ws(recorded_builds, request, tmp_path):
    """One recorded workspace copy, with its STATUS.md and pid file put back after the case."""
    base, copies = recorded_builds
    root = copies[request.param]
    keep = {p: p.read_bytes() for p in (root / "STATUS.md", root / "clone" / "private" / ".quick_check.pid")
            if p.is_file()}
    c = Clone(tmp_path, root=root)
    c.name = request.param
    c.status0 = (root / "STATUS.md").read_text(errors="replace")
    c.porcelain0 = git(root, "status", "--porcelain")
    yield c
    for p in (root / "STATUS.md", root / "clone" / "private" / ".quick_check.pid"):
        if p in keep:
            p.write_bytes(keep[p])
        elif p.is_file():
            p.rename(tmp_path / f"moved-{p.name}")   # never deleted
    (root / "clone" / "private" / "stage").write_text("1\n")
    c.set(seg=1)
    for n in ("holds.json", "guide-finish", "guide-tasks", "guide-fidelity"):
        f = root / "clone" / ".hooks" / n
        if f.is_file():
            f.rename(tmp_path / f"moved-{n}")   # counters and guides start fresh per case (the original sid repeats)


@pytest.mark.parametrize("ws", ["pa", "denials", "dme"], indirect=True)
def test_fire_the_reminder_on_recorded_end_states(ws):
    """On each recorded end state: the first stop names the open items (their apps carry no `// Tnn` marker, so 2a is
    open); with no commit since, every later stop goes through, DONE or not, and a check running in the background
    never blocks (repeated holds can end a build)."""
    ws.set(ago=27, seg=1)
    srv = {"background_tasks": [SERVER_TASK]}
    first = ws.stop(**srv)
    assert REMIND in first and "[ ] 2a" in first
    assert ws.stop(active=True, **srv) == "" and ws.stop(**srv) == ""
    assert ws.stop(background_tasks=[SERVER_TASK, CHECK_TASK]) == ""   # a check running: no block, no busy note


@pytest.mark.parametrize("ws", ["pa", "denials", "dme"], indirect=True)
@pytest.mark.parametrize("ago", [101, 109])
def test_fire_past_the_old_release_minute_on_recorded_end_states(ws, ago):
    """Late in the build with a live check pid and background work in flight: the one reminder, then
    none; no wrap-up text anywhere."""
    (ws.root / "clone" / "private" / ".quick_check.pid").write_text(str(os.getpid()))
    bg = {"background_tasks": [CHECK_TASK]}
    ws.set(ago=ago, seg=1)
    got = [ws.stop(active=i > 0, **bg) for i in range(5)] + [ws.stop(active=False)]
    assert REMIND in got[0] and got[1:] == [""] * 5
    assert not any(w in g for g in got + [ws.post()] for w in WRAP)


# ---------------------------------------------------------------- DONE never needs the full quick_check
def _lint(c, body="RESULT: GREEN \u2014 2 task(s); 0 WARN\n", after=1):
    """clone/evidence/task_lint/task_lint.txt with `body`, dated `after` s past the newest task file."""
    f = c.root / "clone" / "evidence" / "task_lint" / "task_lint.txt"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(body)
    t = max(p.stat().st_mtime for p in (c.root / "clone" / "tasks").glob("*.json")) + after
    os.utime(f, (t, t))


def _all_done(c, gates="GREEN"):
    """Every work-list item closed with no quick_check run: markers for every type, a task per recorded workflow, a
    GREEN task_lint on the current task files, a gates.py result on HEAD, and the critics, verifier, privacy reviewer
    and task critic run."""
    r = c.root
    import holds
    for kind in ("critic", "verifier", "phi-reviewer", "task-critic"):
        holds.note_agent(r, kind)
    holds.update(r, "open:review", lambda _: "the fidelity review ran")
    (r / "app" / "app.js").write_text("// T01\n// T02\n// T03\n")
    (r / "clone" / "private" / "brief.md").write_text(
        (r / "clone" / "private" / "brief.md").read_text() + "## Workflows\n- v1 · workflow · 5 steps · x\n")
    (r / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "tasks" / "wf-1.json").write_text(TASK8)
    (r / "clone" / "tasks" / "wf-2.json").write_text(TASK8.replace('"wf-1"', '"wf-2"'))
    (r / "clone" / "notes" / "reports").mkdir(parents=True, exist_ok=True)
    for k in (1, 2):   # 0.52.1: each workflow's task unit has returned
        (r / "clone" / "notes" / "reports" / f"task-{k}.md").write_text("done\n")
    _lint(c)
    git(r, "add", "-A")
    git(r, "commit", "-qm", "all")
    for f in (r / "clone" / "evidence").glob("quick-*"):
        f.rename(c.tmp / f.name)                                      # no quick_check at all
    head = git(r, "rev-parse", "HEAD")
    (r / "clone" / "evidence" / "validate.txt").write_text(f"VALID\nEXIT 0 HEAD {head} DIRTY 0\n")
    sha = git(r, "rev-parse", "--short=7", "HEAD")
    (r / "clone" / "evidence" / f"gates-{sha}.txt").write_text(
        f"check_env: GREEN\nprivacy_gate: {gates}\nRESULT: {gates} head {sha}\n")


def test_done_with_the_three_gates_green_and_no_quick_check_is_accepted(mk):
    import worklist
    c = mk()
    _all_done(c)
    assert [i["n"] for i in worklist.items(c.root) if not i["done"]] == []
    (c.root / "STATUS.md").write_text("State: DONE\n")
    assert c.stop() == ""


def test_a_red_gate_from_gates_py_keeps_item_4_open(mk):
    import worklist
    c = mk()
    _all_done(c, gates="RED")
    assert [i["n"] for i in worklist.items(c.root) if not i["done"]] == ["4"]


def test_an_app_commit_leaves_item_3_closed_and_only_a_giveaway_goal_reopens_it(mk):
    """The request's task checker is a to-do, never part of item 3 (a 40-step task replays 18-75 min), so an app
    commit leaves it closed. A task file newer than the task_lint log is listed as unchecked but holds nothing; a goal
    that hands the agent the work (here: it lists the choices) opens it until the goal is rewritten."""
    import worklist
    c = mk()
    _all_done(c)
    item3 = lambda: next(i for i in worklist.items(c.root) if i["n"] == "3")  # noqa: E731
    (c.root / "app" / "app.js").write_text("// T01\n// T02\n// T03\nx\n")
    git(c.root, "commit", "-qam", "app")
    assert item3()["done"]
    f = c.root / "clone" / "tasks" / "wf-1.json"
    f.write_text(TASK8.replace('"wf-1"', '"wf-1", "goal": "Work the open request. Review the chart and decide"'))
    _lint(c, after=-5)                                                     # the log predates the edit
    it = item3()
    assert it["done"] and "task_lint not run on the current tasks" in it["detail"]
    f.write_text(TASK8.replace('"wf-1"', '"wf-1", "goal": "Work the open request. The choices are: approve; deny; '
                                         'pend; refer."'))
    it = item3()
    assert not it["done"] and "hands the agent the work" in it["detail"] and "wf-1" in it["detail"]
    f.write_text(TASK8)
    assert item3()["done"]


def test_done_written_with_unnamed_2b_types_shows_them_once(mk):
    c = mk()
    (c.root / "clone" / "private" / "brief.md").write_text(
        "- T01 · workflow · 1 screen(s) · x\n- T02 · secondary · 1 screen(s) · x\n")
    (c.root / "app" / "app.js").write_text("// T01\n")
    git(c.root, "commit", "-qam", "T01")
    assert REMIND in c.stop() and c.stop() == ""                      # one reminder, never a block
    (c.root / "STATUS.md").write_text("State: DONE\n")                # no commit: the DONE state alone
    again = c.stop()
    assert REMIND in again and "[ ] 2b" in again and "T02" in again
    assert c.stop() == "" and c.stop(active=True) == ""


def test_the_marker_scan_is_cached_by_head_and_app_state(mk, monkeypatch):
    c = mk()
    calls = []
    real = holds._scan_markers
    monkeypatch.setattr(holds, "_scan_markers", lambda r: calls.append(1) or real(r))
    assert holds.markers(c.root) == set() and holds.markers(c.root) == set() and len(calls) == 1
    (c.root / "app" / "app.js").write_text("// T02\n")                # a dirty app file: a new key
    assert holds.markers(c.root) == {"T02"} and len(calls) == 2
    git(c.root, "commit", "-qam", "T02")
    assert holds.markers(c.root) == {"T02"} and holds.markers(c.root) == {"T02"} and len(calls) == 3


# ---------------------------------------------------------------- the request's task checker runs when the builder chooses
def _guard(c, cmd, bg=True, timeout=7200000):
    p = subprocess.run([sys.executable, str(HOOKS / "guard.py")], capture_output=True, text=True, env=c.env, timeout=30,
                       input=json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(c.root),
                                         "transcript_path": str(c.tr), "tool_input": {
                                             "command": cmd, "run_in_background": bg, "timeout": timeout}}))
    assert "error" not in p.stderr, p.stderr
    return p.returncode, p.stderr


@pytest.mark.parametrize("cmd,bg,timeout", [
    ("cd /w && python3 /p/scripts/validate.py .", True, 7200000),
    ("python3 /p/scripts/validate.py . --jobs 4", False, 600000),
    ("python3 /p/scripts/validate.py . --task wf-1", True, 600000),
    ("python3 tools/task_checker.py --port 12001", False, 120000),
])
def test_the_validator_is_never_refused_and_a_stop_ends_after_the_one_reminder(mk, cmd, bg, timeout):
    """The request's task checker is feedback the builder runs when and how it chooses (a killed run costs one
    re-run). A stop with items open and no commit is blocked by the one reminder only."""
    c = mk(ago=10)
    assert _guard(c, cmd, bg=bg, timeout=timeout)[0] == 0
    got = [c.stop() for _ in range(4)]
    assert REMIND in got[0] and got[1:] == [""] * 3
    c.set(ago=101)
    assert c.stop() == ""                                                   # no release block past minute 84


def _tool(c, name, ti):
    p = subprocess.run([sys.executable, str(HOOKS / "guard.py")], capture_output=True, text=True, env=c.env, timeout=30,
                       input=json.dumps({"hook_event_name": "PreToolUse", "tool_name": name, "cwd": str(c.root),
                                         "transcript_path": str(c.tr), "tool_input": ti}))
    assert "error" not in p.stderr, p.stderr
    return p.returncode, p.stderr


def test_a_wake_up_or_a_monitor_wait_is_refused_while_items_are_open(mk):
    """ScheduleWakeup and Monitor `until ...; do sleep` loops end the turn and idle the build. Refused while work-list items are open, at any minute."""
    c = mk(ago=20)
    code, err = _tool(c, "ScheduleWakeup", {"delaySeconds": 900, "reason": "wait", "prompt": "continue"})
    assert code == 2 and "Work on the next open item now: " in err
    loop = "until grep -q EXIT clone/evidence/validate.txt; do sleep 15; done"
    assert _tool(c, "Monitor", {"command": loop, "description": "wait"})[0] == 2
    assert _tool(c, "Bash", {"command": loop, "description": "wait"})[0] == 2              # Monitor's Bash-shaped payload
    # a dev server as a background task idles a headless session; detached with nohup it is allowed
    code, err = _tool(c, "Bash", {"command": "python3 server.py 13600", "run_in_background": True})[:2]
    assert code == 2 and "nohup" in err
    assert _tool(c, "Bash", {"command": "nohup python3 server.py 13600 > clone/.server.log 2>&1 & echo $! > clone/.server.pid",
                             "timeout": 10000})[0] == 0
    poll = "until curl -sf http://127.0.0.1:13600/ >/dev/null; do sleep 1; done"     # a server-start poll: not a wait
    assert _tool(c, "Bash", {"command": poll, "description": "server up"})[0] == 0
    for w in ("sleep 600; curl -s http://127.0.0.1:13600/ >/dev/null",               # a probe word is no pass
              "until lsof -i :13600 && grep -q EXIT clone/evidence/validate.txt; do sleep 30; done",
              "until curl -sf http://127.0.0.1:13600/ >/dev/null; do sleep 2m; done",          # a sleep with units
              "until curl -sf http://127.0.0.1:13600/ >/dev/null; do sleep $T; done",
              "until grep -q EXIT clone/evidence/validate.txt; do curl -s localhost:13600 >/dev/null; sleep 2; done"):
        assert _tool(c, "Bash", {"command": w, "description": "wait"})[0] == 2, w
    # a long foreground sleep with no timeout is a Monitor-shaped wait
    assert _tool(c, "Bash", {"command": 'python3 -c "import time; time.sleep(170)"; tail -3 clone/evidence/q.txt',
                             "description": "wait"})[0] == 2
    assert _tool(c, "Bash", {"command": 'python3 -c "import time; time.sleep(1)"', "description": "x"})[0] == 0
    assert _tool(c, "Bash", {"command": "sleep 240; tail -5 clone/evidence/validate.txt", "run_in_background": True,
                             "timeout": 600000})[0] == 2                              # a background sleep is a wait
    assert _tool(c, "CronCreate", {"cron": "*/5 * * * *", "prompt": "check"})[0] == 2
    c.set(ago=101)                                                     # no release, so the clock changes nothing
    assert _tool(c, "ScheduleWakeup", {"delaySeconds": 60, "reason": "r", "prompt": "p"})[0] == 2


@pytest.mark.parametrize("done", [True, False])
@pytest.mark.parametrize("hook", ["wait", "stop"])
def test_once_done_is_written_the_wait_refusal_and_the_reminder_say_it_stands(mk, hook, done):
    """An exact State: DONE stays after the wait refusal ("Work on the next open item now") and the Stop reminder
    ("Go on with the first open item"): with DONE written both say it stands and that open items go
    under UNVERIFIED; neither pushes the build back open. Without DONE the texts are unchanged."""
    c = mk(ago=20)
    if done:
        (c.root / "STATUS.md").write_text("State: DONE\n")
    if hook == "wait":
        code, got = _tool(c, "ScheduleWakeup", {"delaySeconds": 900, "reason": "wait", "prompt": "continue"})
        assert code == 2                                                   # information only: the refusal is unchanged
    else:
        got = c.stop()
        assert REMIND in got
    assert ("DONE stands" in got and "UNVERIFIED" in got) is done
    pushes = ("go on", "next open item", "first open item", "keep going")
    assert any(p in got.lower() for p in pushes) is not done


@pytest.mark.parametrize("log,why", [
    (None, "task_lint not run on the current tasks"),                     # never run: listed, never held
    ("RESULT: RED \u2014 1 of 2 task(s) RED\n", "task_lint findings open"),
    ("RESULT: GREEN \u2014 2 task(s); 0 WARN\n", None),
])
def test_item_3_lists_task_lint_findings_and_no_task_inventory_holds_it(mk, log, why):
    """task_lint findings are listed in item 3, never held on (only a goal that gives the work away holds it, tested
    above); a STATUS.md task inventory asks for nothing."""
    import worklist
    c = mk()
    _all_done(c)
    (c.root / "STATUS.md").write_text("## Task inventory\n" + "".join(f"- option {k}: frame f00{k}, record R{k}\n"
                                                                        for k in range(5)))
    if log is None:
        (c.root / "clone" / "evidence" / "task_lint" / "task_lint.txt").unlink()
    else:
        _lint(c, log)
    it = next(i for i in worklist.items(c.root) if i["n"] == "3")
    assert it["done"] and (why or "") in it["detail"] and "inventory" not in it["detail"].lower()


def test_item_3_stays_open_until_each_workflow_task_unit_returns(mk):
    """0.52.1: a task the lead wrote covers its workflow's name, but the workflow's task work is done only once its
    task unit (fanout --task-units, which plans and writes every distinct task the recordings support) returned."""
    import worklist
    c = mk()
    _all_done(c)
    n = len(worklist.workflows(c.root))
    (c.root / "clone" / "notes" / "reports" / f"task-{n}.md").unlink()
    it = next(i for i in worklist.items(c.root) if i["n"] == "3")
    assert not it["done"] and not it["covered"] and "1 workflow(s) whose task unit has not returned" in it["detail"]
    assert worklist.phase(worklist.items(c.root)) in ("tasks", "look", "build")


def test_item_5_waits_for_the_task_critic_once_tasks_exist(mk):
    """clean2.12: with tasks, item 5 also needs one bench-clone:task-critic run."""
    import holds
    import worklist
    c = mk()
    _all_done(c)
    holds.update(c.root, "agents_run", lambda v: {k: n for k, n in v.items() if k != "task-critic"})
    it = next(i for i in worklist.items(c.root) if i["n"] == "5")
    assert not it["done"] and "task critic (bench-clone:task-critic): 0 run: DUE" in it["detail"]


@pytest.mark.parametrize("tool,ti", [("ScheduleWakeup", {"delaySeconds": 270, "reason": "check", "prompt": "go"}),
                                     ("Monitor", {"command": "until grep -q EXIT clone/evidence/q.txt; do sleep 15; "
                                                  "done", "description": "wait"})])
def test_a_wait_is_allowed_while_a_check_of_this_clone_runs(mk, tool, ti):
    """A wake-up or Monitor while reach.py or quick_check runs in the background was refused, so the
    builder polled by hand; the check's own process (cwd in the clone) lets the wait through, and its end refuses it."""
    c = mk(ago=20)
    script = c.root / "clone" / ".hooks" / "reach.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text("import time\ntime.sleep(60)\n")
    assert _tool(c, tool, ti)[0] == 2
    p = subprocess.Popen([sys.executable, "reach.py"], cwd=script.parent)
    try:
        import time
        time.sleep(0.5)
        assert _tool(c, tool, ti)[0] == 2      # a solo build never waits on a background check; it keeps building
        cfg = c.root / "clone" / "config.json"
        solo = cfg.read_text()
        cfg.write_text(json.dumps({"build_mode": "interactive"}))
        assert _tool(c, tool, ti)[0] == 0      # an interactive user may wait on their own check
        cfg.write_text(solo)
    finally:
        p.kill()
        p.wait()
    assert _tool(c, tool, ti)[0] == 2


@pytest.mark.parametrize("path,extra,logged", [
    ("clone/private/review/s004.critic.md", {"agent_id": "a1", "agent_type": "bench-clone:critic"},
     {"file": "s004.critic.md", "agent_type": "bench-clone:critic", "agent_id": "a1"}),
    ("clone/private/review/s004.critic.md", {}, {"file": "s004.critic.md", "agent_type": "", "agent_id": ""}),
    ("clone/private/review/s004.md", {"agent_id": "a1", "agent_type": "x"}, None),
])
def test_a_critic_file_write_is_logged_with_the_agent_that_wrote_it(mk, path, extra, logged):
    """A close file is tied to an Agent call by clone/.hooks/review_writes.jsonl."""
    c = mk(ago=20)
    c.run("post_tool.py", {"hook_event_name": "PostToolUse", "cwd": str(c.root), "tool_name": "Write",
                           "transcript_path": str(c.tr), "tool_input": {"file_path": str(c.root / path),
                                                                        "content": "x"}, **extra})
    f = c.root / "clone" / ".hooks" / "review_writes.jsonl"
    got = [json.loads(x) for x in f.read_text().splitlines()] if f.is_file() else []
    assert [{k: v for k, v in g.items() if k != "t"} for g in got] == ([logged] if logged else [])


@pytest.mark.parametrize("agent_type, final", [("bench-clone:builder", True), ("bench-clone:verifier", False)])
def test_finish_now_tells_a_builder_to_commit_and_any_other_subagent_to_report(mk, agent_type, final):
    """Only a builder unit owns files to --final commit; a verifier or critic just returns."""
    c = mk(ago=20)
    holds.update(c.root, "finish_at", lambda _: 1)
    out = c.run("post_tool.py", {"hook_event_name": "PostToolUse", "cwd": str(c.root), "tool_name": "Bash",
                                 "transcript_path": str(c.tr), "tool_input": {"command": "ls"},
                                 "agent_id": "a1", "agent_type": agent_type})
    msg = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    assert "FINISH NOW" in msg and ("--final" in msg) is final and ("Return your report" in msg) is not final
