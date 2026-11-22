"""Work list: ONE list of what a solo build still has to do, shown on the session card, by the one Stop
reminder, by PreCompact and by `stage.py`. It drives the guides (guides.py) and replaces every stage hold.

  1   looked: every recording's timeline sheets and the type sheets were Read (look_guard.gate_paths);
  2a  the types the recorded workflows pass through (`· workflow ·` in clone/private/brief.md) are built: the last
      reach walk's verdict while app/ is unchanged since it ran (clone/evidence/built-<sha>.json), else a `// Tnn` marker in
      app/ counts as "built (unverified)", so tasks can start without waiting on a 20-35 min reach walk;
  3   tasks (tasks/ or clone/tasks/; the write-tasks skill): done when every recorded workflow has a task and no task
      breaks a task rule (task_breaks, dictated); task_lint findings are listed in the detail (fixed if time allows,
      never a reason to hold or remove a task whose golden replays); the request's own task checker is shown as information, never
      required (a 40-step task replays 18-75 min, which would keep a build on it instead of the screens);
  2b  the other types built, or named in STATUS.md on a line with "Not built" and the reason (only a type whose frame
      is in the look log: a type never looked at cannot be named away); a reason seeding fixes (a second record
      on a built template, SEED_REASON) does not close it, and such a workflow type is listed here, not under 2a;
  4   the hard gates: the server starts and resets, no recorded personal data ships;
  5   the fresh-context reviews, each by its own agent: critics compare every screen group with its recording (the
      fidelity review, due once every type has code), the verifier walks the golden paths and attacks the evals (once
      tasks exist), the privacy reviewer reads the shipped tree (once the fidelity review closes). A long build's lead loses frames and
      rules to compaction; agents with fresh context find what it no longer sees.
Advisory line (never an item): the latest check_ui_text count of on-screen text no recording frame shows. Why the order: tasks need only the workflow path, so they come right after it and the request's task checker runs
in the background while the other types are built; the finish guide's first step is those open types ("Stop adding screens"
ends a build with types unbuilt).
File reads and a few git calls; every function fails soft (an unreadable file is an open item, never an error).
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[0] / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SCRIPTS))
import holds  # noqa: E402
import look_guard  # noqa: E402
import stage  # noqa: E402

SHOW = 10
WORKFLOW = re.compile(r"^(?:- |### )(\S+) · workflow · (\d+) steps", re.M)
NOT_BUILT = re.compile(r"not built", re.I)
TYPE_ID = re.compile(r"\bT\d{2}\b")
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9'-]{2,}")


def _git(root: Path, *args) -> tuple[int, str]:
    try:
        r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=20)
        return r.returncode, r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def _names(ts: list[str], k: int = SHOW) -> str:
    return ", ".join(ts[:k]) + (f" (+{len(ts) - k} more)" if len(ts) > k else "")


def workflows(root: Path) -> list[str]:
    """The recorded workflows: quick_prepare's `wf-*` goal stubs, else the brief's workflow lines."""
    try:
        goals = json.loads((root / "clone" / "private" / "goals.json").read_text())
        wf = [k for k in goals if str(k).startswith("wf-")] if isinstance(goals, dict) else []
        if wf:
            return wf
    except (OSError, ValueError):
        pass
    try:
        return list(dict.fromkeys(v for v, _ in WORKFLOW.findall(
            (root / "clone" / "private" / "brief.md").read_text(errors="replace"))))
    except OSError:
        return []


def task_files(root: Path) -> list[Path]:
    seen, out = set(), []
    for d in (root / "tasks", root / "clone" / "tasks"):
        for f in sorted(d.glob("*.json")) if d.is_dir() else []:
            key = f.resolve()
            if key not in seen:
                seen.add(key)
                out.append(f)
    return out


def task_workflow(f: Path) -> str | None:
    """The recorded workflow a task file names in its optional `workflow` field, or None."""
    try:
        t = json.loads(f.read_text())
        w = t.get("workflow") if isinstance(t, dict) else None
        return str(w) if isinstance(w, str) and w.strip() else None
    except (OSError, ValueError):
        return None


def _wf_key(w) -> str:
    # the recording's file stem ("S2_workflow_1") names the same workflow as its key ("wf-s2-workflow-1"): c14 leads
    # wrote the stem, and a key-only match read their tasks as naming no recorded workflow
    return "-".join(str(w or "").strip().casefold().replace("_", " ").replace("-", " ").split()).removeprefix("wf-")


def unknown_workflows(flows: list[str], files: list[Path]) -> list[str]:
    """'task X names workflow Y' for each task whose `workflow` names no recorded workflow, and 'task X names no
    workflow' for each task without the field (the field is required)."""
    keys = {_wf_key(f) for f in flows}
    out = []
    for f in files:
        w = task_workflow(f)
        if not w:
            out.append(f"task {f.stem} names no workflow")
        elif _wf_key(w) not in keys:
            out.append(f"task {f.stem} names workflow {w}")
    return out


# a `seed:` line of a unit report asks for a record only when it carries the row as JSON: `seed: <list> {...}` (a list
# item, numbered, bold or in backticks); "seed: none", "seed: used the seeded row ..." never count
SEED_ASK = re.compile(r"^[ \t>]*(?:[-*+]|\d+[.)])?[ \t]*[*_`]*seed[*_`]*[ \t]*:[^\n{]{0,120}\{", re.I | re.M)
MAX_RERUNS = 2   # a unit that asked runs again at most this often (each after a seed commit newer than its report)


def _unit_report(root: Path, k: int) -> Path:
    return root / "clone" / "notes" / "reports" / f"task-{k + 1}.md"


def seed_asks(root: Path, k: int) -> int:
    """The `seed:` lines in the returned report of workflow k's task unit: records a task needs that no seeded row
    gives (the seed is the lead's, so the unit asks for them and writes those tasks on its next run)."""
    try:
        return len(SEED_ASK.findall(_unit_report(root, k).read_text(errors="replace")))
    except OSError:
        return 0


SEED_FILES = ("data", "seed_data.py", "seed.py")   # where a seed's records live (app code aside: not a seed change)


def _seed_commit_time(root: Path) -> float:
    """When the last commit touching data/ was made (0 when none): a committed seed change, never a file an app or a
    check writes there at run time, so a unit that asked re-runs once per seed commit and never loops on runtime writes."""
    return _commit_time(root, SEED_FILES)


def _reruns(root: Path, k: int) -> list[str]:
    """The report stamps (mtime as text) each re-run of workflow k's unit was claimed for (task-<k>.rerun, one per line;
    fanout's claim command appends it)."""
    try:
        return [x for x in _unit_report(root, k).with_suffix(".rerun").read_text().split() if x]
    except OSError:
        return []


def _stamp(p: Path) -> str:
    return f"{p.stat().st_mtime:.0f}"


def open_asks(root: Path, k: int) -> int:
    """The `seed:` asks of workflow k's returned unit that still wait for the lead: 0 once a re-run was claimed for this
    report (the unit runs again) or the re-runs are used up (never a trap: the asks stay in the report)."""
    p = _unit_report(root, k)
    if not p.is_file():
        return 0
    runs = _reruns(root, k)
    return 0 if _stamp(p) in runs or len(set(runs)) >= MAX_RERUNS else seed_asks(root, k)


def flow_task_count(root: Path, k: int) -> int:
    """Task files that name recorded workflow k (0-based) in their `workflow` field."""
    fl = workflows(root)
    if k >= len(fl):
        return 0
    key = _wf_key(fl[k])
    return sum(1 for f in task_files(root) if _wf_key(task_workflow(f) or "") == key)


def _commit_time(root: Path, paths: tuple[str, ...]) -> float:
    rc, out = _git(root, "log", "-1", "--format=%ct", "--", *paths)
    return float(out) if rc == 0 and out.strip().isdigit() else 0.0


def unspawned_units(root: Path) -> list[str]:
    """task-<n> units whose fanout brief exists but whose launch agent_guard never saw after that brief was written
    (holds spawned:unit:<unit>), and that have not returned. one build (0.52.8): fanout --task-units printed task-1 and
    task-2, the lead deferred them ("after the screen units commit"), then spent 20+ minutes repairing the anchors
    itself while its hold said only "do the lead's work: tasks"; the workflow units that write the further tasks
    never ran. [] on any error."""
    try:
        out = []
        for f in (root / "clone" / "private" / "fanout").glob("task-*.md"):
            m = re.fullmatch(r"task-(\d+)", f.stem)
            if not m or unit_ran(root, int(m.group(1)) - 1):
                continue
            if holds.spawned_at(root, f"unit:{f.stem}") >= f.stat().st_mtime - 60:
                continue
            out.append((int(m.group(1)), f.stem))
        return [u for _, u in sorted(out)]
    except Exception:  # noqa: BLE001
        return []


def unit_ran(root: Path, k: int) -> bool:
    """True once the task unit of recorded workflow k (0-based; fanout.py --task-units names it task-<k+1>) has
    returned its report. A task the lead wrote names the workflow but writes one of the tasks the recordings
    support; the unit plans and writes the rest, so the workflow's task work is done only once it has run. A unit
    whose report asks for seeded records (`seed:` lines) has not run once a commit changed the seed (SEED_FILES) after
    that report: it runs again (at most MAX_RERUNS times, once per report) and writes the tasks those records allow."""
    p = _unit_report(root, k)
    if not p.is_file():
        return False
    runs = _reruns(root, k)
    if _stamp(p) in runs or len(set(runs)) >= MAX_RERUNS:
        return True
    t = p.stat().st_mtime
    if seed_asks(root, k):   # pending asks: only the seed commit re-runs it (REVIEW_0524t P1-1), never an app commit
        return not (_seed_commit_time(root) > t)
    # a unit that left its workflow with the anchor alone (an app RED stopped it, or it found nothing) runs again once
    # the app or the seed changed after its report: the lead's fixes are what it was waiting for
    return not (flow_task_count(root, k) <= 1 and _commit_time(root, ("app",) + SEED_FILES) > t)


def flow_tasks(flows: list[str], named: list[str | None]) -> list[int | None]:
    """For each recorded workflow, the index of the first task that names it in `workflow` (with or without the wf-
    prefix), or None. A task without the field, or naming no recorded workflow, covers none (a count match would let
    two tasks of one workflow stand in for a missing one, so the missing workflow would never be named)."""
    want = {_wf_key(f): i for i, f in enumerate(flows)}
    out: list[int | None] = [None] * len(flows)
    for j, w in enumerate(named):
        i = want.get(_wf_key(w)) if w else None
        if i is not None and out[i] is None:
            out[i] = j
    return out


def _named(root: Path) -> list[tuple[list[str], str, str]]:
    """(type ids, reason, the line) per STATUS.md line naming types Not built: a line that starts "Not built" or any line under a
    "Not built" heading (a `## Not built` section counts too)."""
    try:
        text = (root / "STATUS.md").read_text(errors="replace")
    except OSError:
        return []
    out, under = [], False
    for ln in text.splitlines():
        h = re.match(r"\s*#+\s*(.*)", ln)
        if h:
            under = bool(re.match(r"\W*not built\b", h.group(1), re.I))
            continue
        if not (under or re.match(r"\W*not built\b", ln, re.I)):
            continue
        ids = TYPE_ID.findall(ln)
        reason = re.sub(r"\bT\d{2}\b|not built", " ", ln, flags=re.I)
        if ids and re.search(r"[A-Za-z]{3,}", reason):
            out.append((ids, reason, ln))
    return out


# a Not-built reason such as "not seeded" or "same template as T04" names a second record on a built template, which
# then shares one reach state with its first record and goes unreached: such a reason does not close the type; seeding the record in its recorded state does (FIDELITY item 3)
SEED_REASON = re.compile(r"\b(not|un)[ -]?(yet )?seeded\b|\bno seed(ed)?\b|"
                         r"\bsame (template|screen|page|layout|tab|view) as\b|"
                         r"\b(second|2nd|another|other)[ -](record|patient|referral)s?\b", re.I)


TEMPLATE_ID = re.compile(r"\b(?:as|of|like)\s+(T\d{2})\b", re.I)  # "same template as T04", "second record of T15"


def seed_named(root: Path) -> set[str]:
    """Types named Not built for a reason seeding fixes (a second record, the same template): still open. Every id on
    such a line except the template it names ("T18 same template as T04": T04), and only when that template is not
    itself unbuilt: a second record of an unbuilt layout is that layout's work, not a seed ("T22 T23
    T24 second-record letters, not seeded" keeps all three open)."""
    lines = [(ids, why, set(TEMPLATE_ID.findall(ln))) for ids, why, ln in _named(root) if SEED_REASON.search(why)]
    tmpl = sorted({t for _, _, ts in lines for t in ts})
    st = holds.type_status(root, tmpl) if tmpl else {}
    return {t for ids, _, ts in lines if all(st.get(x) != "unbuilt" for x in ts) for t in ids if t not in ts}


def not_built(root: Path) -> set[str]:
    """Type ids STATUS.md names as Not built with a reason, except those seed_named keeps open."""
    return {t for ids, _, _ in _named(root) for t in ids} - seed_named(root)


def single_runs(root: Path) -> str:
    """`validate.py --task <id>` results (validate-<id>.txt), which the full-run line never read;
    plus the replay time a long task costs (~15 actions 2-3 min, ~40 about 18 min; slower under load), so a task over ~20 min is started early rather than shortened."""
    got = []
    for f in sorted((root / "clone" / "evidence").glob("validate-*.txt")):
        try:
            codes = re.findall(r"(?m)^EXIT (-?\d+)\b", f.read_text(errors="replace"))
        except OSError:
            continue
        got.append(f"{f.stem[9:]} {'running' if not codes else 'VALID' if codes[-1] == '0' else 'INVALID'}")
    slow = []
    for f in task_files(root):
        try:
            n = len(json.loads(f.read_text()).get("golden") or [])
        except (OSError, ValueError, AttributeError):
            continue
        if 0.0112 * n * n > 20:
            slow.append(f"{f.stem} ~{0.0112 * n * n:.0f} min")
    out = ([f"single-task runs: {', '.join(got[:SHOW])}"] if got else []) + (
        [f"long replays (start them early, in parallel): {', '.join(slow[:SHOW])}"] if slow else [])
    return "; ".join(out)


def _status(root: Path) -> str:
    try:
        return (root / "STATUS.md").read_text(errors="replace")
    except OSError:
        return ""


def checker_info(root: Path) -> str:
    """What the request's own task checker reported, if it ran (information, never an open item)."""
    v = stage.checker_status(root)
    full = {"GREEN": "the request's task checker passed every task", "RED": "the request's task checker reported failing tasks "
            "(clone/evidence/validate.txt): fix them if time allows", "running": "the request's task checker is running"}.get(v, "")
    return "; ".join(x for x in (full, single_runs(root)) if x)


VERIFY = HERE.parents[0] / "skills" / "verify-benchmark" / "scripts"
SHIP_MARK = "ship check (--ship):"   # the start of check_tasks.SHIP_MARK (tests pin it), logged on its second line


def full_check_logs(root: Path, n: int) -> list[Path]:
    """The full check_tasks logs for n tasks, oldest first (a --task run covers a subset: not the full check)."""
    logs = [p for p in (root / "clone" / "evidence").glob("check_tasks-*.log")
            if re.fullmatch(r"check_tasks-\d{8}T\d{6}Z-.*\.log", p.name)  # one stray name cannot win
            and re.search(rf"(?m)^check_tasks: {n} task\(s\)", head := p.read_text(errors="replace")[:3000])
            # quick_check's run skips the replays, and a --ship run replays one golden only: neither is the full check
            and "replays: skipped (--no-replays" not in head and SHIP_MARK not in head]
    return sorted(logs, key=lambda p: (p.name.split("-")[-2], p.stat().st_mtime))


def task_check_info(root: Path) -> str:
    """A task check of an older build says nothing about HEAD: whether the last full task check tested HEAD with nothing shipped uncommitted (tracked, notes aside), and whether it was RED
    (information, never an open item). Judged by the build sha the log names, not file times (a background check that
    overlaps an edit tested the older tree)."""
    try:
        ctasks = sorted((root / "clone" / "tasks").glob("*.json"))  # what check_tasks loads (bench_common.load_tasks)
        if not ctasks:
            return ""
        logs = full_check_logs(root, len(ctasks))
        cmd = (f"`python3 {VERIFY / 'check_tasks.py'}` from the project in the background (Bash run_in_background) before "
               "DONE, building on meanwhile (it replays wrong runs of every task, ~25 s each, on a server of its own; "
               f"ship each task on `python3 {VERIFY / 'check_tasks.py'} --task <id> --ship` as soon as it is written "
               "(one golden replay, foreground), so its REDs show while there is time to fix them); a value an agent "
               "types or clicks that is in neither the goal nor the reset state is one no agent can know (V12 RED)")
        if not logs:
            return "the task check has not run on these tasks: " + cmd
        last = logs[-1].read_text(errors="replace")
        # the build the check tested: "build: <sha>[+dirty]" or "WARN build: the server serves <sha> but ..."
        m = re.search(r"(?m)^(?:build: |WARN build: the server serves )([0-9a-f]{7,40})", last)
        rc_head, _ = _git(root, "rev-parse", "HEAD")
        if m and rc_head == 0:  # no sha or no git: nothing to compare, the RED still shows

            def shipped(*rev):  # notes (.md .log .out) and clone/evidence aside; rc, files
                rc, out = _git(root, "diff", "--name-only", "--no-renames", "--relative", *rev, "--", ".")
                return rc, [f for f in out.splitlines() if f and not f.endswith((".md", ".log", ".out"))
                            and not f.startswith("clone/evidence/")]
            rc, since = shipped(m.group(1), "HEAD")
            if rc != 0 or since:  # committed since the tested build (or the server serves a build git lacks)
                return (f"the last task check tested an older build ({', '.join(since[:3]) or 'not a commit here'}"
                        f"{' ...' if len(since) > 3 else ''} changed since): restart the server on HEAD, then run "
                        + cmd)
            _, dirty = shipped("HEAD")
            if dirty:  # uncommitted: a re-run alone would test the same dirty tree under the same sha
                return (f"shipped files have uncommitted changes ({', '.join(dirty[:3])}{' ...' if len(dirty) > 3 else ''})"
                        ": commit them, restart the server on HEAD, then run " + cmd)
        red = re.findall(r"(?m)^RESULT: RED\b.*?(\d+) problem", last)
        if not red and not re.search(r"(?m)^RESULT: GREEN\b", last):   # an ERROR or cut-off log is no GREEN
            return "the last task check on this build did not finish (no RESULT: GREEN line): run " + cmd
        if not red:
            return ""
        import build_hold
        room, _ = build_hold.room_state(root)
        # while the run has room, listing a task under UNVERIFIED never lifts the DONE hold: never offer it then
        way = (f"; DONE waits for a GREEN check until the room's end ({build_hold.room_end(room) or 'the hooks say when'})"
               if room else ", or list each under UNVERIFIED")
        return (f"the last task check on this build is RED ({red[-1]} problem(s)): run `python3 "
                f"{SCRIPTS / 'fanout.py'} {root} --repair` and spawn the units it prints (at FINISH NOW fix them "
                "yourself)" + way)
    except OSError:
        return ""


def gates(root: Path) -> list[str]:
    """The open hard gates: server and reset, privacy (gates.py or a full quick_check on HEAD), the request's task checker."""
    out = []
    cover = stage.gates_cover(root)
    if cover is None:
        out.append(f"server + reset and privacy: not checked on HEAD: `python3 {SCRIPTS / 'gates.py'} {root}` " 
                   "in the background (Bash run_in_background) while you keep building, and act on its result when it reports (a few minutes; it runs only these gates; a later commit that only "
                   "changes notes or screens.md keeps it current)")
    else:
        bad = stage.finish_bad(stage.verdicts(cover))
        if bad:
            out.append(f"{', '.join(sorted(bad))} RED in {cover.relative_to(root)}: the server must start and reset "
                       "and no recorded personal data may ship")
    return out


def decision_in_goal(task: dict) -> list[int]:
    """Indexes of jmespath evals whose expected value (whole tokens of 3+ characters) appears in the goal, unless
    the agent types that value (a golden `fill` or `text`)."""
    goal = {t.lower() for t in TOKEN.findall(str(task.get("goal") or ""))}
    typed = {t.lower() for s in task.get("golden") or [] if isinstance(s, dict)
             for k in ("text", "fill_text", "value") for t in TOKEN.findall(str(s.get(k) or ""))}
    out = []
    for k, e in enumerate(task.get("evals") or []):
        if not isinstance(e, dict) or e.get("type") != "jmespath":
            continue
        ev = e.get("expected_value", e.get("contains_value"))
        vals = ev if isinstance(ev, list) else [ev]
        toks = {t.lower() for v in vals if isinstance(v, str) for t in TOKEN.findall(v)}
        if toks and toks <= goal and not toks <= typed:
            out.append(k)
    return out


def items(root: Path) -> list[dict]:
    """[{"n", "title", "done", "detail"}] in work order (1, 2a, 3, 2b, 4, 5); [] before the brief exists."""
    types = look_guard.brief_types(root)
    if not types:
        return []
    out = []
    missing = look_guard.unread(root, look_guard.gate_paths(root))
    out.append({"n": "1", "title": "look", "done": not missing,
                "detail": (f"{len(missing)} image(s) unread: {_names(missing)}" if missing else "sheets and frames read")})
    status = holds.type_status(root, list(types))
    wf = [t for t, w in types.items() if w]
    other = [t for t, w in types.items() if not w]
    # a type named under Not built (with its reason) in STATUS.md closes its item, as SKILL.md's Done says (else an
    # item that can never close keeps the builder from ever writing DONE)
    # a workflow type kept open only by seed_named is listed under 2b, so 2a can close and the finish
    # guide (gated on 2a) still comes; 2b is never a gate
    seeds_all = seed_named(root)
    seeds = seeds_all & set(types)
    # Not built in STATUS.md is a record, never an exit: naming types Not built before reading their frames must not
    # let a build quit early with types unbuilt
    named_all: set[str] = set()
    wf_open = [t for t in wf if status[t] == "unbuilt" and t not in named_all and t not in seeds]
    unver = [t for t in wf if status[t] == "unverified"]
    wf_named = [t for t in wf if status[t] == "unbuilt" and t in named_all]
    wf_seed = [t for t in wf if status[t] == "unbuilt" and t in seeds]
    out.append({"n": "2a", "title": "workflow screen types built", "done": not wf_open, "detail": (
        f"{len(wf) - len(wf_open) - len(wf_named) - len(wf_seed)} of {len(wf)}" + (f"; open: {_why(root, wf_open, seeds_all)}" if wf_open else "")
        + (f"; {len(wf_named)} named Not built" if wf_named else "")
        + (f"; {len(wf_seed)} to seed (under 2b)" if wf_seed else "")
        + (f"; {len(unver)} built (unverified: a marker in app/, not yet confirmed by a reach walk after the last app change)" if unver else ""))})
    flows, tasks = workflows(root), task_files(root)
    vl = "; ".join(x for x in (checker_info(root), task_check_info(root)) if x)
    # at least one task per recorded workflow, then as many DISTINCT tasks as the recordings support (write-tasks
    # skill and its task standard). task_lint findings are advice listed in the detail: a length or style finding
    # never holds the item or a task whose golden replays (the full check_tasks run is the task bar).
    # A rule break keeps the item open; an open item is information, never a refusal.
    cover = flow_tasks(flows, [task_workflow(f) for f in tasks])
    bare = [w for w, j in zip(flows, cover) if j is None]
    unrun = [w for k, (w, j) in enumerate(zip(flows, cover)) if j is not None and not unit_ran(root, k)]
    short = len(bare) + len(unrun)
    # no recorded workflow (no wf-* goal stub, no brief workflow line: a port or a fixture): nothing to name, as
    # check_tasks A14 is silent then; flagging every task kept item 3 open for good
    odd = unknown_workflows(flows, tasks) if flows else []
    lint = task_lint_info(root) if tasks else None
    told = "; ".join(x for x in (dictated(root), lint_giveaways(root) if tasks else "", task_breaks(root, len(flows)), (
        "; ".join(odd) + f": every task names the recorded workflow it runs in `workflow`, one of {', '.join(flows)}") if odd else "") if x)
    out.append({"n": "3", "title": "tasks: a working task for every recorded workflow (write-tasks skill)",
                "done": not short and bool(tasks) and not told,
                "tasks": not short and bool(tasks) and not task_breaks(root, len(flows)),  # open on dictated() only
                "covered": not short and bool(tasks),  # every recorded workflow has a task (lint may still be open)
                "detail": "; ".join(x for x in (
                    f"{len(tasks)} task file(s) for {len(flows)} recorded workflow(s)" + (
                        f"; {short} workflow(s) without a task ({', '.join(bare)}): one end-to-end task per recorded workflow, "
                        "naming it in `workflow`, before any other task" if bare else "") + (
                        f"; {len(unrun)} workflow(s) whose task unit has not returned ({', '.join(unrun)}): run fanout.py "
                        "--task-units and spawn the task-builders it prints in the background; each plans its workflow "
                        "and writes every distinct task the recordings support" if unrun else ""), lint, vl, told) if x)})
    named = named_all & set(other)
    o_open = [t for t in other if status[t] == "unbuilt" and t not in named] + wf_seed
    out.append({"n": "2b", "title": "other screen types built",
                "done": not o_open, "detail": f"{len(other) - len(o_open) + len(wf_seed)} of {len(other)}"
                + (f"; open: {_why(root, o_open, seeds_all)}" if o_open else "") + (f"; {len(named)} named Not built" if named else "")})
    gl = gates(root)
    out.append({"n": "4", "title": "hard gates", "done": not gl, "detail": "; ".join(gl) or "GREEN"})
    out.append(reviews(root, bool(tasks)))
    return out



TASK_LINT_LOG = Path("clone") / "evidence" / "task_lint" / "task_lint.txt"


def task_lint_info(root: Path) -> str | None:
    """None when the newest task_lint log says GREEN and is newer than every task file; else what to do."""
    log = root / TASK_LINT_LOG
    cmd = f"`python3 {HERE.parent / 'skills' / 'verify-benchmark' / 'scripts' / 'task_lint.py'} .`"
    tasks = list((root / "clone" / "tasks").glob("*.json"))
    if not log.is_file() or any(t.stat().st_mtime > log.stat().st_mtime for t in tasks):
        return f"task_lint not run on the current tasks: {cmd} (write-tasks skill)"
    res = [ln.split(":", 1)[1].strip() for ln in log.read_text(errors="replace").splitlines() if ln.startswith("RESULT:")]
    return None if res and res[-1].startswith("GREEN") else f"task_lint findings open ({cmd}): fix them if time allows (send a bench-clone:task-builder its line); a task whose golden replays stays meanwhile"


# task_lint REDs that hand the agent the work (the options, the text to type, the deciding facts, the rule, the note's
# facts; TL3 only for its answer-in-the-goal finding): these keep item 3 open; shape, length and style findings never do
GIVEAWAY_RULES = ("TL3", "TL4", "TL16", "TL17", "TL18", "TL20")


def _gives_away(rule: str, verdict: str, msg: str) -> bool:
    return verdict == "RED" and rule in GIVEAWAY_RULES and (rule != "TL3" or "appears in the goal" in msg)


def lint_giveaways(root: Path) -> str:
    """An item-3 condition: task ids whose current file task_lint marks RED on a giveaway rule. Static and fast, so it
    runs here on every work-list read rather than waiting for a task_lint run over the set."""
    try:
        if str(VERIFY) not in sys.path:
            sys.path.insert(0, str(VERIFY))
        import task_lint  # noqa: PLC0415
        tdir = root / "clone" / "tasks" if (root / "clone" / "tasks").is_dir() else root / "tasks"
        found = task_lint.lint(task_lint.load(tdir))
    except Exception:  # noqa: BLE001
        return ""
    bad = sorted(t for t, fs in found.items() if any(_gives_away(*f) for f in fs))
    return (f"{len(bad)} task(s) whose goal hands the agent the work ({', '.join(bad[:6])}: task_lint "
            f"{'/'.join(GIVEAWAY_RULES)}): rewrite the goal so the agent finds the facts and decides") if bad else ""


def reviews(root: Path, has_tasks: bool) -> dict:
    """Item 5: which fresh-context agents ran (agent_guard counts launches) and what each still needs."""
    import opening
    ran = holds.agents_run(root)
    if not opening._solo(root):   # an interactive build: the user says which reviews to run
        return {"n": "5", "title": "fresh-context reviews (agents)", "done": True,
                "detail": "interactive build: critics, verifier and privacy reviewer when the user asks"}
    cfv = HERE.parent / "skills" / "clone-from-videos"
    if opening.review_done(root) or opening._open(root, "review"):
        crit = f"critics (bench-clone:critic): {ran.get('critic', 0)} run, fidelity review closed"
        crit_ok = True
    elif opening.review_due(root):
        crit = (f"critics (bench-clone:critic): DUE now, every type has code: `python3 {cfv}/scripts/review_pairs.py .`, "
                "then ONE message with one Agent call per group in clone/private/review/index.md (run_in_background: "
                f"true, the brief from that file; {cfv}/references/fidelity_review.md); apply each critic's items as "
                "it reports")
        crit_ok = False
    else:
        crit, crit_ok = "critics (bench-clone:critic): after every type has code", False
    v, tc = ran.get("verifier", 0), ran.get("task-critic", 0)
    ver_ok = v > 0 or tc > 0 or not has_tasks  # the task critic plus check_tasks cover the verifier's task walk
    ver = (f"verifier (bench-clone:verifier): {v} run" + ("" if v or not has_tasks else
           "; not needed once the task critic has run (it opens each task's record; check_tasks replays the goldens)"))
    p = ran.get("phi-reviewer", 0)
    # due once the fidelity review closes, not at DONE: the run's finish line lifts the DONE hold, and a review left
    # for last is the one a run near its limit drops
    phi = (f"privacy reviewer (bench-clone:phi-reviewer): {p} run" + ("" if p else
           ("; DUE now (the fidelity review is closed): one on the shipped tree, run_in_background: true; "
            f"`python3 {cfv}/scripts/fanout.py . --phi-review` writes its brief and spawn line; it never edits, you "
            "apply its findings") if crit_ok else
           "; one on the shipped tree once the fidelity review closes (`fanout.py . --phi-review` then prints its "
           "brief and spawn line; it never edits, you apply its findings)"))
    built = tasks_built(root) if has_tasks else False
    unread = unreviewed_tasks(root) if tc and built else []
    tcrit = (f"task critic (bench-clone:task-critic): {tc} run" + ("" if tc or not has_tasks else
             (": DUE now (every workflow's task unit has returned): `fanout.py . --task-critic` prints its spawn line (one "
              "Agent call in the background); fix every RED in clone/private/review/tasks.critic.md" if built else
              ": after every workflow's task unit has returned (it reviews the whole set once)")) + (
             f"; DUE again: {len(unread)} task(s) written after its review ({', '.join(unread[:6])}), one Agent call "
             "over the set" if unread else ""))
    return {"n": "5", "title": "fresh-context reviews (agents)",
            "done": crit_ok and ver_ok and p > 0 and ((tc > 0 and built and not unread) or not has_tasks),
            "detail": "; ".join((crit, ver, phi, tcrit))}


CRITIC_BRIEF_TTL = 1500   # s: a task critic launched this recently is still reviewing (maxTurns 60)


def task_critic_due(root: Path) -> list[str]:
    """Task ids a task critic should review now: every task when none has reviewed the set, else the tasks written
    after its review; [] while the set is still being written (tasks_built) and when no task exists or a critic was LAUNCHED (agent_guard saw the Agent call) under
    CRITIC_BRIEF_TTL ago. Why: the work list named the critic only at stops, and nine of ten stored builds never ran
    it, so Next and fanout --task-units name it as well. A brief printed but never spawned counts for nothing: c14
    (0.52.5) leads passed over the spawn line once, and the brief's own time then kept it out of the next printouts."""
    tf = task_files(root)
    if not tf or not tasks_built(root):
        return []
    if time.time() - holds.spawned_at(root, "task-critic") < CRITIC_BRIEF_TTL:
        return []
    if not (root / "clone" / "private" / "review" / "tasks.critic.md").is_file():
        return [f.stem for f in tf]
    return unreviewed_tasks(root)


CRITIC_LATE_FRAC = 0.8   # of the run's spend or wall cap (or of a stated budget): the critic runs even if units are out


UNIT_STALE_S = 2700.0   # s: a task unit launched this long ago with no report since is taken as gone (crashed)


def unit_settled(root: Path, k: int) -> bool:
    """True when workflow k's task unit (task-<k+1>) is not writing tasks now: its report on disk is newer than its last
    launch, or its last launch is UNIT_STALE_S old with no report since. A re-run launched after the report is writing
    again (REVIEW_0532 P1-2). Unlike unit_ran this does not re-open on app commits: the set is built once the units
    are back, even if a thin workflow will be re-run later (REVIEW_0532 P1-1)."""
    rep = _unit_report(root, k)
    launched = holds.spawned_at(root, f"unit:task-{k + 1}")
    try:
        if rep.is_file() and rep.stat().st_mtime >= launched - 60:
            return True
    except OSError:
        pass
    return bool(launched) and time.time() - launched > UNIT_STALE_S


def tasks_built(root: Path) -> bool:
    """True once the task set is complete enough to review: every recorded workflow's task unit is back (unit_settled),
    or the build has reached CRITIC_LATE_FRAC of its spend or time cap, so a unit that never launches or returns cannot
    leave the set unreviewed. Why (user 11-21): a critic that reviews while the units still write tasks reviews half the
    set and needs a second run; the set is reviewed once, after it is built. True with no recorded workflow."""
    flows = workflows(root)
    if all(unit_settled(root, k) for k in range(len(flows))):
        return True
    return critic_late(root)


def critic_late(root: Path) -> bool:
    """True from CRITIC_LATE_FRAC of the run's spend or wall cap (spend.json), else of a stated budget (False on any
    error): late enough that the review must start even with a unit still out, early enough that its REDs get fixed."""
    try:
        sp = holds.spend(root)
        if sp:
            return (float(sp.get("cost_usd") or 0) >= CRITIC_LATE_FRAC * float(sp["cap_usd"])
                    or bool(sp.get("cap_min")) and float(sp.get("minutes") or 0) >= CRITIC_LATE_FRAC * float(sp["cap_min"]))
        b, m = holds.solo_budget(root), holds.elapsed(root)
        return bool(b) and m is not None and m >= CRITIC_LATE_FRAC * b
    except Exception:  # noqa: BLE001
        return False


def unreviewed_tasks(root: Path) -> list[str]:
    """Task ids the last task critic's file never names: tasks written after its review. A fix to a reviewed task does
    not count (the critic is not re-run for every repair, which could loop), a new task does."""
    try:
        text = (root / "clone" / "private" / "review" / "tasks.critic.md").read_text(errors="replace")
    except OSError:
        return []
    return [f.stem for f in task_files(root) if f.stem not in text]


def dictated(root: Path) -> str:
    """An item-3 condition: a goal that states an eval's expected value lets an agent pass
    by copying. Either the value is the decision (take it out of the goal) or it only confirms the record the goal
    names (check the state change the steps make instead): both leave the task harder and its checks meaningful."""
    out = []
    for f in task_files(root):
        try:
            t = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(t, dict) and (ks := decision_in_goal(t)):
            out.append(f"{f.stem} eval(s) {', '.join(map(str, ks))}")
    if not out:
        return ""
    return (f"goal states the expected value of {'; '.join(out[:SHOW])}: take the decision out of the goal, or check "
            "the state change the steps make instead of the record the goal names")


def _typed(step) -> str:
    """The text a golden fill/type step types: {"fill": label, "text": str} (the request's golden format)."""
    if not isinstance(step, dict) or not any(k in step for k in ("fill", "type")):
        return ""
    return str(step.get("text") or step.get("value") or "")


FREE_TEXT_WORDS = 6   # V9: a typed text of 6 or more words is free text (check_tasks.FREE_TEXT_WORDS)


def task_breaks(root: Path, flows: int) -> str:
    """The task rules, as item-3 conditions: free text typed (FREE_TEXT_WORDS or more words) needs an llm_judge rubric,
    or any text passes; a created task runs its recorded workflow to its end (check_tasks V15, task_rules)."""
    free, made = [], []
    for f in task_files(root):
        try:
            t = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(t, dict):
            continue
        if isinstance(t.get("id"), str) and t.get("origin") != "port":
            made.append(t)
        if any(len(_typed(s).split()) >= FREE_TEXT_WORDS for s in t.get("golden") or []) and not any(
                isinstance(e, dict) and e.get("type") == "llm_judge" for e in t.get("evals") or []):
            free.append(f.stem)
    out = [f"free text with no llm_judge rubric: {', '.join(free[:SHOW])}"] if free else []
    try:
        if str(VERIFY) not in sys.path:
            sys.path.insert(0, str(VERIFY))
        import task_rules  # noqa: PLC0415
        short = [tid for tid, _ in task_rules.workflow_coverage(root, made, set())]
    except Exception:  # noqa: BLE001
        short = []
    if short:
        out.append(f"stops before its recorded workflow's end: {', '.join(short[:SHOW])} (run the whole workflow "
                   "through its last recorded step; check_tasks V15 names the steps)")
    return "; ".join(out)


UI_RESULT = re.compile(r"(\d+) UI string\(s\) checked against \d+ frame\(s\): (\d+) found, \d+ ledgered, (\d+) WARN")


def advisory(root: Path) -> list[str]:
    """The latest check_ui_text count (quick_check runs it): text on screen no frame shows.
    Compare sheets written but none opened."""
    sheets = sorted((root / "clone" / "private" / "compare").glob("sheet_*.jpg"))
    pre = ([f"{len(sheets)} compare sheet(s) written, 0 opened: Read the worst (compare_sheet names them) and fix "
            "what differs from the recording"] if sheets and len(look_guard.unread(root, sheets)) == len(sheets) else [])
    return pre + _ui_text(root)


def _ui_text(root: Path) -> list[str]:
    logs = sorted((root / "clone" / "evidence").glob("check_ui_text-*.log"))
    for f in reversed(logs[-3:]):
        try:
            m = UI_RESULT.search(f.read_text(errors="replace"))
        except OSError:
            continue
        if m and int(m[3]):
            return [f"{m[3]} of {m[1]} interface strings on screen appear in no recording frame (quick_check ui_text "
                    "lists them): use the wording the frame shows, or drop what the recording never shows"]
        if m:
            return []
    return []


def phase(its: list[dict]) -> str:
    """look | build | tasks | finish: the first open item among 1, 2a, 3. Item 3 counts as the tasks phase only while a
    recorded workflow has no task: once every workflow has one, a resume gets the finish guide (open screen types
    first, then the remaining items, task_lint among them), so screens are never left for task polish."""
    open_ = {i["n"] for i in its if not i["done"]}
    covered = any(i["n"] == "3" and i.get("covered") for i in its)
    return ("look" if "1" in open_ else "build" if "2a" in open_ else "tasks" if "3" in open_ and not covered
            else "finish")


def _why(root: Path, ts: list[str], seeds: set[str] | None = None) -> str:
    """Each open type with why it is open and how it closes (so a session never ends to ask what counts as a type)."""
    d, marks = holds.built(root), holds.markers(root)
    seeds = seed_named(root) if seeds is None else seeds

    def one(t: str) -> str:
        if t in seeds:
            return (f"{t} (named Not built for a reason seeding fixes: seed that record in the state its frames show, "
                    f"status, documents, filled fields, with surrogate names; put `// {t}` where the template renders "
                    "it; the reach walk reaches it only once it is seeded)")
        if d is not None:
            v = d["types"].get(t)
            share = v.get("share", 0) if isinstance(v, dict) else 0
            return (f"{t} (the last reach walk from / found {round(100 * share)}% of its recorded text; it needs half)"
                    + ("" if t in marks else f"; no `// {t}` marker"))
        if t in marks:
            return f"{t} (marked, but little of its recorded text is on screen)"
        return f"{t} (no `// {t}` marker)"
    shown = ", ".join(one(t) for t in ts[:8]) + (f", +{len(ts) - 8} more" if len(ts) > 8 else "")
    return (shown + ". Each closes when it is built from its frames and a click from / reaches it (a reach walk on this "
            "commit finds its recorded text); a second record on a built template is seeded, never left out")


def render(root: Path, its: list[dict] | None = None) -> str:
    its = items(root) if its is None else its
    if not its:
        return ""
    lines = ["Work list (in this order; open items marked [ ]):"]
    lines += [f"- [{'x' if i['done'] else ' '}] {i['n']} {i['title']}: {i['detail']}" for i in its]
    adv = advisory(root)
    lines += [f"  advisory: {a}" for a in adv]
    return "\n".join(lines)


def reminder(root: Path) -> str:
    """The one Stop reminder: the open items, the first time, then only after a commit changed app/ or the task files
    since the last reminder. '' otherwise. The reminder's HEAD is stored with it."""
    its = items(root)
    if not its or all(i["done"] for i in its):
        return ""
    _, head = _git(root, "rev-parse", "HEAD")
    head = head or "nohead"
    done = bool(holds.done_files(root))
    # the DONE offer comes when items 3 and 4 are done, never from a clock (half the stated time, or the third
    # reminder) with item 3 open, which lets a build write DONE with known unfixed gaps listed. DONE is never refused; the stop hook's scoreboard names the gaps
    ready = all(i["done"] for i in its if i["n"] in ("3", "4", "5"))
    last = holds.get(root, "reminder_head")
    # a State: DONE written since the last reminder is a new state: its first stop shows the open items once; so is
    # the DONE path opening (the gates turn GREEN after the commit that brought the last reminder)
    if (isinstance(last, str) and last and not (done and not holds.get(root, "reminder_done"))
            and not (ready and not done and not holds.get(root, "reminder_ready"))):
        if last == head:
            return ""
        rc, diff = _git(root, "diff", "--name-only", last, head, "--", "app", "tasks", "clone/tasks")
        if rc == 0 and not diff:
            return ""
    holds.update(root, "reminder_head", lambda _: head)
    holds.update(root, "reminder_done", lambda _: done)
    holds.update(root, "reminder_ready", lambda _: ready)
    holds.bump(root, "reminders")
    n = sum(not i["done"] for i in its)
    # once DONE is written (a "go on with the first open item" text after DONE can draw the DONE line's removal), the
    # reminder keeps the DONE line standing; improving further is optional, not a reopening
    if done:
        return (f"bench-clone: State: DONE stands; {n} work-list item(s) are open:\n{render(root, its)}\nKeep the "
                "DONE line. You may keep improving the open items; whatever stays open goes under UNVERIFIED in "
                "STATUS.md.")
    nxt = ("The work list is advice. If you consider the build done, write State: DONE now as a line of its own and name "
           "what is left under UNVERIFIED (an open item or rule you find does not apply goes there with your reason: "
           "nobody else waives it); "
           "otherwise go on with the first open item." if ready else
           "Go on with the first open item: the tasks and the hard gates are part of Done.")
    return (f"bench-clone: before you stop, {n} work-list item(s) are open (this reminder comes again only after a "
            f"commit changes app/ or the task files):\n{render(root, its)}\n{nxt} {holds.NO_USER}")
