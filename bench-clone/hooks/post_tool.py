#!/usr/bin/env python3
"""PostToolUse and PostToolUseFailure hook (Read, Edit, Write, MultiEdit, NotebookEdit, Bash) for a solo bench-clone
build: it delivers context, it never refuses (guides.py and holds.py have the why).

  - look log: a Read of a type sheet, tile, steps file or frame is logged in clone/.hooks/looked.json (look_guard.py
    reads it), from subagents too, and from a failed Read (a frame that cannot be read never locks the build out);
  - guides, main thread only (a subagent's Read never uses a guide up), each once per build:
      fidelity  on the first Read of a type sheet (clone/private/sheets/types_*.jpg) or clone/private/brief/T*.md,
                else (subagents did the looking) after the first main-thread write under app/;
      timeline  at the first main-thread write under app/, a note naming the recordings' unread timeline sheets
                (clone/frames/<recording>/sheet_*.jpg), if any;
      privacy   at the first main-thread write under app/: invented seed data and the served-page gate;
      tasks     once work-list item 2a is done, or the screen fan-out has started, or after the first write under tasks/ or clone/tasks/, or by
                TASKS_FRAC of a stated budget (information only: it nudges the tasks early, never refuses or stops);
      finish    once work-list items 1-3 are done;
  - scoreboard, main thread only: after a Bash call that made a commit touching app/, data/ or the task files, the
    scoreboard's 10-line form and its Next line, once per commit (information).
  - check block, main thread only: after a Bash call once a check's evidence file (quick_check, check_tasks,
    reach, walk_golden) is newer than the last block, background checks included: GOAL, the top Next item, the open
    Fix-first line, the lane line and the finish-15 line; one line "Next unchanged" when none of them changed.
No release note (no wrap-up; a stated budget is information on the scoreboard).
Silent outside a clone and on any error.
"""
import json
import re
import sys
from pathlib import Path


def _task_stems(root: Path, data: dict) -> list[str]:
    """The task ids (file stems) of task JSON files this tool call wrote; [] for anything else."""
    from look_guard import in_tasks, resolve, _targets
    ti, cwd = data.get("tool_input") or {}, data.get("cwd") or ""
    try:
        if data.get("tool_name") == "Bash":
            paths = _targets(str(ti.get("command") or ""), cwd)[0]
        elif data.get("tool_name") in ("Write", "Edit", "MultiEdit"):
            paths = [resolve(ti.get("file_path") or "", cwd)]
        else:
            return []
    except Exception:  # noqa: BLE001
        return []
    return sorted({Path(str(x)).stem for x in paths if str(x).endswith(".json") and in_tasks(root, x)})


def _wrote_tasks(root: Path, data: dict) -> bool:
    from look_guard import in_tasks, resolve, _targets
    ti, cwd = data.get("tool_input") or {}, data.get("cwd") or ""
    if data.get("tool_name") == "Bash":
        try:
            return any(in_tasks(root, p) for p in _targets(str(ti.get("command") or ""), cwd)[0])
        except Exception:  # noqa: BLE001
            return False
    return in_tasks(root, resolve(ti.get("file_path") or ti.get("notebook_path") or "", cwd))


def _wrote_app(root: Path, data: dict) -> bool:
    from look_guard import in_app, resolve, _targets
    ti, cwd = data.get("tool_input") or {}, data.get("cwd") or ""
    if data.get("tool_name") == "Bash":
        try:
            return any(in_app(root, p) for p in _targets(str(ti.get("command") or ""), cwd)[0])
        except Exception:  # noqa: BLE001
            return False
    return in_app(root, resolve(ti.get("file_path") or ti.get("notebook_path") or "", cwd))


def _is_sheet_read(root: Path, data: dict) -> bool:
    from look_guard import resolve, _rel
    rel = _rel(root, resolve((data.get("tool_input") or {}).get("file_path") or "", data.get("cwd") or ""))
    if rel is None:
        return False
    parts = Path(rel).parts
    sheet = parts[:3] == ("clone", "private", "sheets") and Path(rel).name.startswith("types_")
    tfile = parts[:3] == ("clone", "private", "brief") and len(parts) == 4 and Path(rel).name.startswith("T")
    return sheet or tfile


def guide_texts(root: Path, data: dict) -> list[str]:
    """The guides due after this tool call (each delivered once, main thread only)."""
    import guides
    import worklist
    out = []
    if data.get("tool_name") == "Read":
        if not guides.shown(root, "fidelity") and _is_sheet_read(root, data) and guides.once(root, "fidelity"):
            out.append(guides.FIDELITY)
        return out
    app = _wrote_app(root, data)
    if app and not guides.shown(root, "timeline") and guides.once(root, "timeline"):
        out += [n for n in [guides.timeline_note(root)] if n]  # information only: the write went through
    if not guides.shown(root, "fidelity") and app and guides.once(root, "fidelity"):
        out.append(guides.FIDELITY)   # subagents did the looking: the main thread gets it at its first app write
    if app and not guides.shown(root, "privacy") and guides.once(root, "privacy"):
        out.append(guides.PRIVACY)    # before the first seed record is written with a recorded value in it
    if guides.shown(root, "tasks"):
        # the task standard again at the first write of each task file (the guide came once and fades from view;
        # the one who writes a task is the one who needs it then)
        new = [st for st in _task_stems(root, data) if guides.once(root, f"standard-{st}")]
        if new:
            out.append("bench-clone task standard (again, for the task file you just wrote: check it against each "
                       "item before you ship it): " + guides.TASK_STANDARD)
    need_t, need_f = not guides.shown(root, "tasks"), not guides.shown(root, "finish")
    if not (need_t or need_f):
        return out
    its = worklist.items(root)
    if not its:
        return out
    done = {i["n"] for i in its if i["done"]}
    if need_t and ("2a" in done or _wrote_tasks(root, data) or _tasks_due(root, data) or _fanout_started(root)
                   ) and guides.once(root, "tasks"):
        out.append(guides.TASKS)
    if need_f and {"1", "2a", "3"} <= done and guides.once(root, "finish"):  # its step 1 is the open types (2b)
        out.append(guides.finish_text(root))
    return out


# minute 45 of 120: a build that leaves its tasks until its workflow screens are all done may never reach them.
# Information only: it brings the tasks guide early and never refuses or stops
TASKS_FRAC = 0.375


def _tasks_due(root: Path, data: dict) -> bool:
    """The tasks guide comes by TASKS_FRAC of the budget even while workflow types are open."""
    import holds
    m, b = holds.applies(root, data.get("transcript_path") or ""), holds.solo_budget(root)
    return m is not None and bool(b) and m >= TASKS_FRAC * b


def _fanout_started(root: Path) -> bool:
    """The tasks guide also comes once the screen fan-out has started (opening.fanout_started), so the task plan is
    written while the screen units run and the task-builders start as opening.TASK_START says, not after the critics."""
    try:
        import opening
        return opening.fanout_started(root)
    except Exception:  # noqa: BLE001
        return False


BOARD_PATHS = ("app", "data", "tasks", "clone/tasks")
BOARD_LINES = 10


def commit_board(root: Path, data: dict) -> str:
    """After a Bash call whose commit (a new HEAD since the last one seen) touched BOARD_PATHS: the scoreboard's first
    BOARD_LINES lines and its Next line (one line when unchanged, holds.board_text); '' otherwise. The first HEAD seen
    is only recorded."""
    if data.get("tool_name") != "Bash":
        return ""
    import os
    import subprocess
    import holds
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}

    def git(*a):
        r = subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, timeout=20, env=env)
        return r.returncode, r.stdout.strip()
    rc, head = git("rev-parse", "HEAD")
    last = holds.get(root, "board_head")
    if rc != 0 or not head or last == head:
        return ""
    holds.update(root, "board_head", lambda _: head)
    if not isinstance(last, str) or not last:
        return ""
    rc, diff = git("diff", "--name-only", last, head, "--", *BOARD_PATHS)
    if rc != 0 or not diff:
        return ""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "clone-from-videos" / "scripts"))
    import scoreboard
    text, _ = scoreboard.stop_text(root, BOARD_LINES)
    text = holds.board_text(root, text)   # one line when nothing on it changed since the last full board
    # name the changed tasks' own check, so a task is checked when it is edited and not only near the end
    ids = sorted({Path(p).stem for p in diff.splitlines()
                  if p.startswith("clone/tasks/") and p.endswith(".json") and (root / p).is_file()})
    ct = Path(__file__).resolve().parents[1] / "skills" / "verify-benchmark" / "scripts" / "check_tasks.py"
    hint = (f"\nTask file(s) changed in this commit: {' '.join(ids)}. Check them now in the background while you keep "
            f"working (`nohup python3 {ct} --task {' '.join(ids)} > /dev/null 2>&1 &`; the log lands in "
            "clone/evidence/), and fix each RED line it reports." if ids else "")
    return ("bench-clone: the scoreboard after this commit (information, never a refusal; full table: "
            f"`python3 {Path(scoreboard.__file__)} .`):\n{text}{hint}")


try:   # one shared goal paragraph (holds.py); empty until it lands
    from holds import GOAL
except ImportError:
    GOAL = ""

# the newest result of a check the lead ran, in the foreground or in the background (a background check's
# result arrives with no hook of its own, so the next Bash call after it lands carries the block)
EVIDENCE = ("quick-*.txt", "check_tasks-*.log", "reach-*.log", "built-*.json", "walk_golden-*.log", "golden_pass.json")
LANE_ROOM_MIN = 15.0   # the lane line needs this many minutes before the finish


def _scoreboard():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "clone-from-videos" / "scripts"))
    import scoreboard
    return scoreboard


def evidence_mtime(root: Path) -> float:
    """The newest mtime of a check's evidence file (0 without one)."""
    ev = root / "clone" / "evidence"
    best = 0.0
    for pat in EVIDENCE:
        for f in ev.glob(pat):
            try:
                best = max(best, f.stat().st_mtime)
            except OSError:
                continue
    return best


def goal_text(first: bool) -> str:
    """GOAL in full the first time, its first sentence after that."""
    if not GOAL:
        return ""
    return GOAL if first else GOAL.split(". ")[0].rstrip(".") + "."


LANE_ROUNDS = 3   # fix rounds per group the lane asks for; then the group's open items stay with
#   the per-screen loop (a type the builders could not fix in 3 rounds is not fixed by a 4th)


def _groups(root: Path) -> dict[str, list[str]]:
    """fanout.py's groups (clone/private/fanout/groups.json: {g: [types]}); {} before the first fan-out."""
    try:
        g = json.loads((root / "clone" / "private" / "fanout" / "groups.json").read_text())
        return {str(k): [str(t) for t in v] for k, v in g.items() if isinstance(v, list)} if isinstance(g, dict) else {}
    except (OSError, ValueError):
        return {}


def lane_line(root: Path, d: dict, sb, claims: dict | None = None) -> str:
    """Per group: RED 'background lane idle' naming each fanout group that has an open screen
    type (sb.open_types), no live build-<g> or fix-<g> claim, fewer than LANE_ROUNDS fix rounds, and a HEAD that moved
    since its last round ended; only while the finish is at least LANE_ROOM_MIN away. '' otherwise. Before groups.json
    exists the open types form one group. Only build-*/fix-* claims count as screen work (a task-* unit does not)."""
    import holds
    import opening
    if opening.review_due(root):   # fanout.py --fix waits for the fidelity review: a fix nudge now would spend its refusals
        return ""
    if claims is None:
        claims = opening.live_claims(root)
    open_t = sb.open_types(d)
    groups = _groups(root) or {"all": list(open_t)}
    head = str(d.get("head") or "")
    st = holds.get(root, "lane_groups")
    st = dict(st) if isinstance(st, dict) else {}
    named = []
    for g, ts in sorted(groups.items()):
        s = dict(st.get(g) or {})
        units = [u for u in claims if u in (f"build-{g}", f"fix-{g}")] if g != "all" else \
            [u for u in claims if u.startswith(("build-", "fix-"))]
        if units:   # a round runs: note whether it is a fix round
            s["live"], s["fix"] = True, bool(s.get("fix")) or any(u.startswith("fix-") for u in units)
            st[g] = s
            continue
        if s.get("live"):   # its round ended since the last block: record where, count a fix round
            s.update(live=False, head=head, rounds=int(s.get("rounds") or 0) + (1 if s.get("fix") else 0), fix=False)
        st[g] = s
        gt = [t for t in open_t if t in ts]
        if gt and int(s.get("rounds") or 0) < LANE_ROUNDS and s.get("head") != head:
            named.append((g, gt))
    holds.update(root, "lane_groups", lambda _: st)
    room = sb.room_min(root)
    if not named or (room is not None and room < LANE_ROOM_MIN):
        return ""
    fan = Path(sb.__file__).with_name("fanout.py")
    what = "; ".join(f"{g} ({', '.join(ts)})" if g != "all" else ", ".join(ts) for g, ts in named)
    esc = sb.ff_escalated(d) if hasattr(sb, "ff_escalated") else {}
    carry = ""
    first = (esc.get("types") or [None])[0] if esc else None
    if first and any(first in ts for _, ts in named):   # escalation: the unit of the ENTRY's (first) type
        ff = d.get("fix_first") or {}
        own = esc.get("own_files", esc.get("files")) or ()
        carry = (f" The unit that owns {first} also carries the Fix first entry for {ff.get('item')}: its fix goes on "
                 f"{esc['page']}" + (f" in {', '.join(own)}" if own else "") + f", unchanged over {ff.get('walks')} "
                 "walks (its brief's step 0 names it).")
    return (f"RED background lane idle: start fanout.py --fix for {what} (`python3 {fan} {root} --fix` writes one fix "
            "unit per group with an open type; spawn each unit it prints with run_in_background: one builder per "
            "group, in the background) and keep doing the tasks yourself." + carry + " Why: these screen types are "
            "still open (not built, not visible from the first screen, below their look target or with open critic "
            "items) and no builder is working on them; the builders own the screen files, you own the tasks and the "
            "checks.")


def task_lane_line(root: Path, d: dict, sb, claims: dict) -> str:
    """RED 'task lane idle' while a recorded workflow has no task (the scoreboard's flows, worklist.flow_tasks), no
    task-* unit and no build-* unit runs (the first pass is done), no task-builder was launched within
    holds.TASK_BUILDER_LIVE_S (they hold no claim), and the finish is at least LANE_ROOM_MIN away."""
    import holds
    n = sum(1 for f in d.get("flows") or [] if not f.get("task") or f.get("unit") is False)
    if not n or any(u.startswith(("task-", "build-")) for u in claims) or holds.task_builders_recent(root):
        return ""
    room = sb.room_min(root)
    if room is not None and room < LANE_ROOM_MIN:
        return ""
    fan = Path(sb.__file__).with_name("fanout.py")
    return (f"RED task lane idle: {n} recorded workflow(s) have no task or no returned task unit, and no task unit runs: run `python3 {fan} "
            f"{root} --task-units` and spawn what it prints in the background (one task-builder per such workflow, at most 3 at a time; "
            "each writes its workflow's work table first if none exists); keep fixing "
            "the app and seed items they report yourself. Why: a workflow with no task is not part of the benchmark, "
            "and a unit writes and checks it while you work.")


NO_VERDICT_LINE = ("RED no reach verdict on the current tree: no reach walk has written clone/evidence/built-*.json, "
                   "so every screen type counts as not visible and DONE waits for one. Start reach.py in the background "
                   "(Bash run_in_background, --skip-if-running) and keep working. Why: only a walk shows what an agent "
                   "can reach from the first screen.")

FINISH15_LINE = ("Finish in 15 minutes: start the final reach walk and the per-task rechecks of RED tasks in the "
                 "background now (Bash run_in_background), and keep working while they run. Why: the close-out needs a "
                 "reach walk of the final app and a fresh check of every RED task, and both take minutes.")


def check_block(root: Path, data: dict) -> str:
    """After a main-thread Bash call (PostToolUse or PostToolUseFailure) once a check's evidence file is newer
    than the last block: GOAL, the scoreboard's top Next item, its top task item once tasks are due, the open
    Fix-first line (quiet from finish-15), the lane line and the finish-15 line. The whole block when one of them changed since the last block, else the
    one line 'Next unchanged: <item>'. '' when no new evidence."""
    if data.get("tool_name") != "Bash" or data.get("agent_id"):
        return ""
    import holds
    newest = evidence_mtime(root)
    last = holds.get(root, "block_mtime")
    if not newest or (isinstance(last, (int, float)) and newest <= last):
        return ""
    sb = _scoreboard()
    d = sb.collect(root)
    item, _, nxt = sb.next_pick(d)
    holds.note_next_text(root, nxt)
    late = bool(d.get("finish15"))
    # quiet from finish-15 on, except for a type with no visible screen (scoreboard.ff_live)
    ff = str((d.get("fix_first") or {}).get("line") or "") if sb.ff_live(d) else ""
    import opening
    claims = opening.live_claims(root)
    lane = lane_line(root, d, sb, claims)
    tlane = task_lane_line(root, d, sb, claims)
    task = ""
    if d.get("tasks_due"):   # the top task item (the verifier once it is late), when Next itself is not a task item
        rk = sb._ranked(d)
        top = next((c for c in rk if c[0] in sb.TASK_KINDS), None)
        if top is not None and top[2] != item and rk and rk[0][0] != "finish":
            task = "Next task item: " + top[4].removeprefix("Next: ")
    sig = [item, ff, lane, tlane, late, task.split(":", 2)[1] if task else ""] + ([True] if d.get("no_verdict") else [])
    prev = holds.get(root, "block_sig")
    # the evidence counts as delivered only once its block is built (an error or a timeout retries it)
    holds.update(root, "block_mtime", lambda _: newest)
    if prev == sig:
        short = nxt.removeprefix("Next: ").split(". Goal:")[0]
        # an open Fix-first line is repeated every time (the short line alone would hide it)
        return f"bench-clone: Next unchanged: {short}" + (f"\nStill open: {ff}" if ff else "")
    holds.update(root, "block_sig", lambda _: sig)
    first = not holds.get(root, "block_goal")
    if first:
        holds.update(root, "block_goal", lambda _: True)
    nov = NO_VERDICT_LINE if d.get("no_verdict") else ""   # only while no built-*.json exists at all
    lines = [ln for ln in (lane, tlane, nov, goal_text(first), nxt, task, ff, FINISH15_LINE if late else "") if ln]
    return "bench-clone: after this check (information, never a refusal):\n" + "\n".join(lines)


RED_TASK = re.compile(r"(?m)^RED (\S+) \S+: ")


COMMIT = re.compile(r"\bgit\b[^;&|]*\bcommit\b|commit_units\.sh")


def fast_privacy_line(root: Path, data: dict) -> str:
    """Once per build, on the main thread's first commit that leaves seed or data files tracked (the shell and seed
    commit), before the finish clock: run the files-only privacy check now. Why: the full gate first runs at the gates,
    so a personal-data or brand hit in the seed showed near the end of a build (minute 105 of 120) when the files-only
    check takes seconds."""
    if data.get("tool_name") != "Bash" or data.get("agent_id"):
        return ""
    if not COMMIT.search(str((data.get("tool_input") or {}).get("command") or "")):
        return ""
    import holds
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_hold
    if holds.count(root, "fast_privacy_said") or holds.past_finish(root, data.get("transcript_path") or ""):
        return ""
    tracked = build_hold._git(root, "ls-files").splitlines()
    if not any(build_hold.DATA_FILE.search(f) and not f.startswith("clone/") for f in tracked):
        return ""
    holds.bump(root, "fast_privacy_said")
    gate = Path(__file__).resolve().parents[1] / "skills" / "verify-benchmark" / "scripts" / "privacy_gate.sh"
    return (f"bench-clone: seed data is committed: run `bash {gate} . --fast` now in the background (files and git "
            "history only, no server, a few minutes) and fix what it names before building on top of it; the served-page "
            "scan stays at the gates (gates.py).")


def repair_line(root: Path, data: dict) -> str:
    """Once per RED task check log, on the main thread's next Bash call after it lands: name `fanout.py --repair` and
    its tasks (one app fault the tasks share named first, fixed once). Why: the lead repairing tasks itself cost 5x a
    unit's spend in one build and blocked every other item for the whole repair, while units repair in parallel.
    Only the tasks --repair would then give a unit: RED in this log and fresh there (fanout.failing_goldens: a clean
    build of the tree as it is now), not a fault in the check, and no live unit on them (fanout.repair_route: the
    same routing and ownership rule --repair spawns by). A unit's in-loop --task check in the shared checkout while
    another unit has uncommitted edits is stale, and a task a unit is repairing now is that unit's: --repair and its
    step 3 say to wait for both, so this line says nothing for them."""
    if data.get("tool_name") != "Bash":
        return ""
    import holds
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_hold
    logs = build_hold._task_logs(root)
    if not logs:
        return ""
    _, p, text, _ = logs[0]
    if not re.search(r"(?m)^RESULT: RED\b", text) or holds.count(root, f"repair_said:{p.name}"):
        return ""
    holds.bump(root, f"repair_said:{p.name}")
    if not {t for t in RED_TASK.findall(text) if t != "*"}:
        return ""
    fan = Path(_scoreboard().__file__).with_name("fanout.py")
    import fanout
    files = fanout.task_files_by_id(root)
    _, fresh, _ = fanout.failing_goldens(root, files)
    units, _ = fanout.repair_route(root, [it for it in fresh if it["log"] == p.name], files, fanout.live_units(root))
    ids = sorted(i["id"] for u in units.values() for i in (u.get("items") or [u["item"]]))
    if not ids:
        return ""
    once = build_hold.shared_text(root)
    return (f"bench-clone: the task check {p.name} is RED on {len(ids)} task(s) ({', '.join(ids)}). "
            + (f"First, {once}. " if once else "")
            + f"Run `python3 {fan} {root} --repair` and spawn each unit it prints in the background "
            "(run_in_background), then keep working; their notifications resume you. Why: repairing tasks yourself "
            "costs about 5x a unit and blocks every other item while it runs.")


DONE_LINE = re.compile(r"(?m)^State: DONE\s*$")


def done_write_line(root: Path, data: dict) -> str:
    """A State: DONE line written to STATUS.md: say to stop pending wakeups (a hook cannot cancel them; one build's
    900 s wakeup kept the finished session idle for 7.5 minutes)."""
    if data.get("tool_name") not in ("Write", "Edit", "MultiEdit"):
        return ""
    fp = Path(str((data.get("tool_input") or {}).get("file_path") or ""))
    if fp.name != "STATUS.md":
        return ""
    try:
        if not DONE_LINE.search((root / "STATUS.md").read_text(errors="replace")):
            return ""
    except OSError:
        return ""
    return ("bench-clone: State: DONE is written. Stop any wakeup or timer you scheduled and any background sleep "
            "now (CronDelete for a cron; a pending wakeup keeps the finished session alive with nothing to do).")


def task_workflow_line(root: Path, data: dict) -> str:
    """A task file just written whose `workflow` names no recorded workflow: name the recorded keys at once. The work list
    counts a workflow's tasks by that field only, so a descriptive name leaves the workflow "without a task" and its task
    unit writes the same work again (c14: a lead's first 5 tasks all named it in its own words)."""
    if data.get("tool_name") not in ("Write", "Edit", "MultiEdit"):
        return ""
    fp = Path(str((data.get("tool_input") or {}).get("file_path") or ""))
    if fp.suffix != ".json" or fp.parent.name != "tasks" or not fp.is_file():
        return ""
    import worklist
    flows = worklist.workflows(root)
    if not flows or not (bad := worklist.unknown_workflows(flows, [fp])):
        return ""
    return (f"bench-clone: {bad[0]}, which no recording has: set `workflow` to the recorded workflow this task runs, one "
            f"of {', '.join(flows)} (exactly; the work list counts a workflow's tasks by this field, and a task it cannot "
            "count leaves the workflow open, so its task unit writes the same work again).")


def note_review_write(root: Path, data: dict) -> None:
    """One line per write to clone/private/review/<sid>.critic.md in clone/.hooks/review_writes.jsonl
    (time, file name, agent_type, agent_id; empty on the main thread), so a critic file can be tied to the Agent call
    that wrote it. Ids only; never fails the hook."""
    try:
        fp = Path(str((data.get("tool_input") or {}).get("file_path") or ""))
        if not (fp.name.endswith(".critic.md") and fp.parent.name == "review"):
            return
        import holds
        import time
        line = {"t": round(time.time()), "file": fp.name, "agent_type": str(data.get("agent_type") or ""),
                "agent_id": str(data.get("agent_id") or "")}
        with open(holds.hooks_dir(root) / "review_writes.jsonl", "a") as f:
            f.write(json.dumps(line) + "\n")
    except Exception:  # noqa: BLE001
        return


def main() -> int:
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from session_context import clone_root
        import holds

        data = json.load(sys.stdin)
        root = clone_root(data.get("cwd", ""))
        if root is None:
            return 0
        if data.get("tool_name") == "Read":  # the look log: subagents too; a failed Read counts, never a lock-out
            from look_guard import log_read
            log_read(root, (data.get("tool_input") or {}).get("file_path") or "", data.get("cwd") or "")
        if data.get("tool_name") == "Bash" and (data.get("tool_input") or {}).get("run_in_background"):
            holds.note_bg_check(root, data.get("tool_input") or {}, data.get("tool_response"))
        if data.get("tool_name") in ("Write", "Edit", "MultiEdit"):
            note_review_write(root, data)
        if (data.get("tool_name") == "Bash" and not data.get("agent_id")
                and not (data.get("tool_input") or {}).get("run_in_background")):
            try:  # a full check that crashed opens no pace window (opening.pace_failed)
                import opening
                opening.pace_failed(str((data.get("tool_input") or {}).get("command") or ""),
                                    data.get("tool_response") if data.get("tool_response") is not None else
                                    data.get("error"), root, data.get("hook_event_name") == "PostToolUseFailure")
            except Exception:  # noqa: BLE001
                pass
        if data.get("agent_id"):  # a builder unit hears FINISH NOW too (commit --final and return)
            try:  # a subagent spends in parallel; the room's margin reads this (build_hold.agents_active)
                import time as _t
                holds.update(root, "agent_seen", lambda _: _t.time())
                if "verifier" in str(data.get("agent_type") or ""):   # the task item reads the verifier's own calls
                    holds.update(root, "verifier_seen", lambda _: _t.time())
            except Exception:  # noqa: BLE001
                pass
            try:
                if holds.past_finish(root, "") or "finish_at" in holds._state(root):
                    print(json.dumps({"hookSpecificOutput": {"hookEventName": data.get("hook_event_name") or
                                      "PostToolUse", "additionalContext": "bench-clone: FINISH NOW: the build is "
                                      "closing out. " + ("Make your --final commit (commit_units.sh --final <unit> "
                                      "<your files>) now and return your JSON; start nothing new." if "builder" in
                                      str(data.get("agent_type") or "") else "Return your report now with what you "
                                      "have; start nothing new.")}}))
            except Exception:  # noqa: BLE001
                pass
            return 0
        try:
            if json.loads((root / "clone" / "config.json").read_text()).get("build_mode") != "solo":
                return 0
        except (OSError, ValueError, AttributeError):
            return 0
        if data.get("hook_event_name", "PostToolUse") == "PostToolUse":   # the CLI's row of stop blocks restarts too
            try:
                import stop_nudge
                stop_nudge.tool_call(root, str(data.get("tool_name") or ""))
            except Exception as e:  # noqa: BLE001
                print(f"bench-clone post_tool stop row (ignored): {type(e).__name__}: {e}", file=sys.stderr)
        texts = guide_texts(root, data)
        sizes = {"guides": sum(len(t) for t in texts)}
        for f in (repair_line, done_write_line, fast_privacy_line, task_workflow_line):
            try:
                if line := f(root, data):
                    texts.append(line)
                    sizes[f.__name__] = len(line)
            except Exception as e:  # noqa: BLE001 - information only
                print(f"bench-clone post_tool {f.__name__} (ignored): {type(e).__name__}: {e}", file=sys.stderr)
        try:  # the finish clock, main thread only, every FINISH_REPEAT_MIN minutes until State: DONE
            import holds
            import time as _t
            fin = None if data.get("agent_id") else holds.finish_due(root, data.get("transcript_path") or "")
            last = holds.get(root, "finish_at") if fin else None
            if fin and (not isinstance(last, (int, float)) or _t.time() - last >= 60 * holds.FINISH_REPEAT_MIN):
                holds.update(root, "finish_at", lambda _: _t.time())
                texts.insert(0, holds.finish_text(*fin, root))
                sizes["finish"] = len(texts[0])
            if fin:
                import build_hold
                if note := build_hold.room_end_notice(root):   # once, when the room ends
                    texts.insert(0, note)
        except Exception as e:  # noqa: BLE001
            print(f"bench-clone post_tool finish clock (ignored): {type(e).__name__}: {e}", file=sys.stderr)
        try:
            board = commit_board(root, data)
        except Exception as e:  # noqa: BLE001 - the scoreboard is information: never at the cost of the guides
            board = ""
            print(f"bench-clone post_tool scoreboard (ignored): {type(e).__name__}: {e}", file=sys.stderr)
        texts += [board] if board else []
        try:
            block = check_block(root, data)
        except Exception as e:  # noqa: BLE001 - information: never at the cost of the guides
            block = ""
            print(f"bench-clone post_tool check block (ignored): {type(e).__name__}: {e}", file=sys.stderr)
        texts += [block] if block else []
        if texts:
            try:
                import holds
                holds.log_emit(root, "post_tool:" + str(data.get("tool_name") or ""),
                               dict(sizes, board=len(board), block=len(block)))
            except Exception:  # noqa: BLE001
                pass
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": data.get("hook_event_name") or "PostToolUse", "additionalContext": "\n\n".join(texts)}}))
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"bench-clone post_tool error (ignored): {type(e).__name__}: {e}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
