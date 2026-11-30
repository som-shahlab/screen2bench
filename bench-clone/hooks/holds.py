"""Stop-time support for a solo build, shared by stop_nudge (Stop), post_tool (PostToolUse and
PostToolUseFailure) and session_context (SessionStart).

Why: an early DONE is not the main risk. Contradicting texts are (a build deadline at a fixed minute, "the build is
not done" on every gate line, a stage-5-only DONE), and so are holds that take the time. So the hooks inform and hold almost nothing:
  reminder  ONE informational Stop reminder (worklist.py): it lists the open work-list items when the model decides
            to stop, the first time, and again only after app/ or the task files changed in a commit since the last
            one (`git diff --name-only <last reminder HEAD> HEAD -- app tasks clone/tasks`). No count cap, no per-HEAD
            re-arming, no minute trigger, no DONE refusal, no resume counter.
  wait      a full quick_check of this root still running and not in the Stop input's background tasks: the Stop
            hook says to keep building the next open item and read its result when it lands (no waiting).
No wrap-up and no release (a stated budget is information: the scoreboard prints elapsed minutes against it);
the scoreboard stop and the one DONE re-prompt live in build_hold.py. Nothing applies outside a solo build; NOW.md
State: PAUSED and a check running in the background (its notification wakes the session; a dev server is none) keep
the reminder silent.

State lives in clone/.hooks/ (a folder that ignores itself in git): `segment` ("n epoch": 1 at startup, +1 on each
SessionStart with source "resume"; a compact or clear is no new segment) and `holds.json` (counters and the last
reminder's HEAD), written under an flock with a per-process temporary file.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import stage  # noqa: E402

# the build driver's own DONE test, verbatim: the run ends on this line
DONE_RE = re.compile(r"(?im)^[\s>*_#|\-]*state\W*\s*done[\s*_|.\x60]*$")
# a state line that starts like DONE_RE but goes on after DONE ("State: DONE, with the exceptions ..."): the
# driver does not read it as done, so the run spends its resumes and ends without DONE
NEAR_DONE_RE = re.compile(r"(?im)^[\s>*_#|\-]*state\W*\s*done\b.*$")
# A solo build runs unattended (the driver resumes a session that ends, a few times at most, and nobody reads a
# question). A session that ends saying the gaps left "need decisions from you" (cut seeded records, accept partial
# reach, or change the checker) spends a resume, so the Stop texts carry the default. Records: no need for hundreds;
# the list rows on screen, and no data added or cut for a checker's limit. Full detail only on the filmed records
# leaves most rows opening empty panels (and the first rows are the ones agents open), so every row's record is
# filled from the recorded ones by one function.
NO_USER = ("Nobody answers questions in this run. Where you would ask, take the recording-faithful default: keep the "
           "controls, text and list rows the recording shows on screen (a list screen must match its frames), "
           "fill every row's record from the recorded ones (one function, the labels the recording "
           "shows; no row opens an empty tab the recording shows filled), and never add or cut rows "
           "because of a checker's limit (that limit is a gap you note; a record you seed for a task "
           "goes after the recorded rows, so the first screen still matches its frames). Write the call and its reason under Open "
           "questions in STATUS.md, then go on with the next item (the scoreboard's Next line). Stop only on State: "
           "DONE or a cap.")

# ONE goal paragraph, used verbatim by every stop, hold, finish and close-out text (and the opening card),
# so no two texts state the goal differently. GOAL_FINISH swaps the keep-working sentence for the close-out's.
GOAL_CORE = ("GOAL: build a clone an agent cannot tell from the recordings: every recorded screen built, matching its "
             "recording exactly (the same panels, tabs, columns, labels, filled records, colours and spacing, no "
             "deviation) and reachable by recorded controls, on the first screen (1280x720) and on the screens those "
             "controls open. Every recorded workflow is a deep task an agent can finish end to end, and the task check "
             "proves it.")
GOAL_NOBODY = (" Nobody reads a summary or answers a question in this run: write no status report, ask nothing, and do "
               "the next item now.")
GOAL = (GOAL_CORE + " Keep working until every item is 100% complete; never wait on a background check or agent: "
        "while one runs, work on what it does not own (the tasks, the seed, golden paths, the next open item)." + GOAL_NOBODY)
GOAL_FINISH = (GOAL_CORE + " The run's time is up: close out as this text says; anything still open goes under "
               "Complete: no." + GOAL_NOBODY)


GOAL_DONE = (GOAL_CORE + " State: DONE is written and stands: keep the line; an item still open goes under "
             "UNVERIFIED. Nobody reads a summary or answers a question in this run: write no status report and ask "
             "nothing.")


def goal(root: Path | None = None, transcript: str = "") -> str:
    """GOAL, GOAL_FINISH once the run is past its finish clock (past_finish), or GOAL_DONE once State: DONE is
    written (a keep-working text after DONE can draw the DONE line's removal)."""
    try:
        if root is not None and done_files(root):
            return GOAL_DONE
        return GOAL_FINISH if root is not None and past_finish(root, transcript) else GOAL
    except Exception:  # noqa: BLE001
        return GOAL


# ---------------------------------------------------------------- state under clone/.hooks/
def hooks_dir(root: Path) -> Path:
    d = root / "clone" / ".hooks"
    d.mkdir(parents=True, exist_ok=True)
    gi = d / ".gitignore"
    if not gi.is_file():
        gi.write_text("*\n")
    return d


def segment(root: Path) -> int:
    """The resume segment: 1 for the first session (or no marker), +1 per resume."""
    try:
        return max(int((root / "clone" / ".hooks" / "segment").read_text().split()[0]), 1)
    except (OSError, ValueError, IndexError):
        return 1


def mark_segment(root: Path, source: str) -> None:
    """SessionStart: startup writes segment 1 if absent; resume opens the next segment; compact and clear do nothing."""
    if source not in ("startup", "resume"):
        return
    f = hooks_dir(root) / "segment"
    if source == "startup" and f.is_file():
        return
    n = 1 if source == "startup" else segment(root) + 1
    tmp = f.with_name("segment.tmp")
    tmp.write_text(f"{n} {time.time():.0f}\n")
    os.replace(tmp, f)


def _state(root: Path) -> dict:
    try:
        d = json.loads((root / "clone" / ".hooks" / "holds.json").read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def count(root: Path, key: str) -> int:
    v = _state(root).get(key, 0)
    return v if isinstance(v, int) else 0


def get(root: Path, key: str):
    return _state(root).get(key)


def update(root: Path, key: str, fn):
    """holds.json[key] = fn(old value), read and written under an flock (parallel hooks lose no key); returns it."""
    d = hooks_dir(root)
    with open(d / "holds.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        st = _state(root)
        st[key] = fn(st.get(key))
        tmp = d / f"holds.json.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(st))
        os.replace(tmp, d / "holds.json")
        return st[key]


def bump(root: Path, key: str) -> int:
    return update(root, key, lambda v: (v if isinstance(v, int) else 0) + 1)


REVIEW_AGENTS = ("critic", "validator", "task-critic")


def note_agent(root: Path, kind: str) -> None:
    """Count one launch of a bench-clone agent kind (agent_guard), so the work list can show which fresh-context
    reviews ran."""
    update(root, "agents_run", lambda v: {**(v if isinstance(v, dict) else {}),
                                          kind: int((v if isinstance(v, dict) else {}).get(kind) or 0) + 1})
    update(root, f"spawned:{kind}", lambda _: time.time())   # the last launch: worklist.task_critic_due reads it


def spawned_at(root: Path, kind: str) -> float:
    """When agent_guard last saw a launch of this agent kind (0.0 when never)."""
    v = get(root, f"spawned:{kind}")
    return float(v) if isinstance(v, (int, float)) else 0.0


def note_unit(root: Path, unit: str) -> None:
    """Record when agent_guard saw a launch whose prompt reads fanout brief <unit>.md (worklist.unspawned_units)."""
    update(root, f"spawned:unit:{unit}", lambda _: time.time())


TASK_BUILDER_LIVE_S = 1200.0   # a task-builder launch counts as a running task unit this long (= the claim TTL)


def note_task_builder(root: Path) -> None:
    """Record one task-builder launch time (agent_guard). Task-builders hold no claim, so without this the task lane
    read as idle while they wrote and sent a second writer to the same workflow."""
    now = time.time()
    update(root, "task_builders", lambda v: [t for t in (v if isinstance(v, list) else [])
                                             if isinstance(t, (int, float)) and now - t < TASK_BUILDER_LIVE_S] + [now])


def task_builders_recent(root: Path, secs: float = TASK_BUILDER_LIVE_S) -> int:
    """Task-builders launched in the last `secs` (0 on any error)."""
    try:
        v, now = get(root, "task_builders"), time.time()
        return sum(1 for t in (v if isinstance(v, list) else []) if isinstance(t, (int, float)) and 0 <= now - t < secs)
    except Exception:  # noqa: BLE001
        return 0


def agents_run(root: Path) -> dict:
    """{agent kind: launches} as agent_guard counted them; {} when none or unreadable."""
    try:
        v = get(root, "agents_run")
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


# ---------------------------------------------------------------- the scoreboard said once, then "unchanged"
# Why: the full board at every turn end and after every commit was mostly the previous copy again, and that repeated
# text pushed the lead's context over the price step. So a board whose lines (HEAD, minutes, clock times and spend
# masked) were all in the last full board of this session segment, printed under BOARD_FULL_S ago, is one line.
# session_context clears the record at every SessionStart (startup, resume, compact, clear): the next board is full.
BOARD_KEY = "board_seen"   # holds.json: {"lines": [line hashes of the last full board], "t": epoch, "seg": segment}
BOARD_FULL_S = 900         # a full board at least every 15 minutes
_VOLATILE = ((re.compile(r"\bHEAD [0-9a-f]{7,40}\b"), "HEAD *"), (re.compile(r"\$\d+(?:\.\d+)?"), "$*"),
             (re.compile(r"\bminutes? \d+(?:\.\d+)?"), "minute *"), (re.compile(r"\b\d+(?:\.\d+)? ?min\b"), "* min"),
             (re.compile(r"\b\d{8}T\d{6}Z?\b"), "*T*"), (re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"), "*:*"))


def _board_lines(text: str) -> list[str]:
    import hashlib
    out = set()
    for ln in text.splitlines():
        for rx, sub in _VOLATILE:
            ln = rx.sub(sub, ln)
        if ln.strip():
            out.add(hashlib.sha1(ln.strip().encode()).hexdigest()[:12])
    return sorted(out)


def board_text(root: Path, text: str) -> str:
    """The scoreboard text to print to the main session: `text` itself, recorded as the last full board; or ONE line
    with the board's Next line when every line of `text` (volatile parts masked) was in the last full board of this
    segment and that board is under BOARD_FULL_S old. Only board text goes through here, never a hold's reason."""
    now, seg = time.time(), segment(root)
    nxt = next((ln for ln in text.splitlines() if ln.startswith("Next:")), "")
    new = _board_lines(text)
    last = get(root, BOARD_KEY)
    if (nxt and isinstance(last, dict) and last.get("seg") == seg
            and now - float(last.get("t") or 0) <= BOARD_FULL_S and set(new) <= set(last.get("lines") or [])):
        return (f"bench-clone: scoreboard unchanged since the last one ({(now - float(last['t'])) / 60:.0f} min ago). "
                + nxt)
    update(root, BOARD_KEY, lambda _: {"lines": new, "t": now, "seg": seg})
    return text


def board_reset(root: Path) -> None:
    """SessionStart (startup, resume, compact, clear): the next scoreboard is printed in full."""
    update(root, BOARD_KEY, lambda _: None)


# ---------------------------------------------------------------- the common guards
def session_start(transcript: str):
    """Epoch seconds of the transcript's first entry (one file across --resume), else None."""
    from datetime import datetime

    with open(transcript, encoding="utf-8", errors="replace") as fh:
        for _, line in zip(range(50), fh):
            ts = (json.loads(line) if line.strip() else {}).get("timestamp")
            if isinstance(ts, str):
                return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    return None


def solo_budget(root: Path) -> float | None:
    """The budget in minutes of a solo build that stated one, else None (cheap: one file read)."""
    try:
        if json.loads((root / "clone" / "config.json").read_text()).get("build_mode") != "solo":
            return None
    except (OSError, ValueError, AttributeError):
        return None
    return stage.budget(root)


def elapsed(root: Path, transcript: str = "") -> float | None:
    """Minutes since the build started: the SessionStart marker, else the transcript's first entry. The first-commit
    fallback of stage.build_start lags the real start by 3-17 min, so it is no clock here."""
    st = stage.build_start(root)
    t = st[0] if st and st[1] == "the build started" else None
    if t is None and transcript:
        try:
            t = session_start(transcript)
        except (OSError, ValueError):
            t = None
    return None if t is None else (time.time() - t) / 60


def applies(root: Path, transcript: str = "") -> float | None:
    """Elapsed minutes of a solo build with a stated budget and a known clock, else None (information: the tasks
    guide's timing and the wait guard; never a deadline)."""
    if solo_budget(root) is None:
        return None
    return elapsed(root, transcript)


# The finish clock. A build that works until the cap or the driver's last resume and never writes State: DONE loses
# its DONE line (the driver stops at the first DONE), and one that closes out early ends half built with budget unused.
# So no clock closes out a build while work is open: a complete build closes itself (Next lists nothing open, the DONE
# hold passes), and the close-out (commit, the two hard gates, DONE) comes only when the run is about to run out: at a
# reserve before the launcher's spend cap or wall cap (clone/private/spend.json, written by a launcher that caps the
# run), or at its last resume; with no such file, at LATE_FRAC of the stated budget.
CLOSE_SPEND = 0.8     # kept for importers; the close-out uses a reserve, not a fraction
CLOSE_MIN_LEFT = 25   # kept for importers; the close-out uses CLOSE_RESERVE_MIN of the build's own rate
# The reserve is sized to the close-out itself (a fixed fraction of the cap leaves the lead idle with time and spend
# unused): CLOSE_RESERVE_MIN wall minutes, and on spend the larger of CLOSE_RESERVE_FRAC of the cap or
# CLOSE_RESERVE_MIN minutes at the build's own rate.
CLOSE_RESERVE_MIN = 10.0
CLOSE_RESERVE_FRAC = 0.08
LATE_FRAC = 0.9       # without spend.json: the stated budget is the user's limit
SPEND_STALE_S = 900   # a spend.json older than this is no run's (a frozen or copied workspace)
FINISH_FRAC = LATE_FRAC  # one clock now; the name stays for importers
FINISH_REPEAT_MIN = 10
FINISH_HOLDS = 2  # finish holds per session segment; more only draw identical status reports


BUDGET_FILE = ".budget.json"


def spend(root: Path) -> dict | None:
    """The run's budget file in the project folder ({spent_usd, cap_usd, minutes, cap_min, resumes, max_resumes}),
    written by a launcher that caps the run, as {cost_usd, ...}; None when absent, stale or malformed."""
    try:
        f = root / BUDGET_FILE
        if time.time() - f.stat().st_mtime > SPEND_STALE_S:
            return None
        d = json.loads(f.read_text())
        if not isinstance(d, dict) or float(d.get("cap_usd") or 0) <= 0:
            return None
        d["cost_usd"] = float(d.pop("spent_usd", 0) or 0)
        return d
    except (OSError, ValueError, TypeError):
        return None


CLOSE_RESERVE_MAX_FRAC = 0.15  # the rate term never holds more than this share of the cap


def close_reserve(cost: float, cap: float, mins: float) -> float:
    """The spend kept for the close-out: CLOSE_RESERVE_FRAC of the cap, or CLOSE_RESERVE_MIN minutes at the run's
    average rate, whichever is larger, the rate term capped at CLOSE_RESERVE_MAX_FRAC of the cap: parallel builders
    raise the average rate far above what the close-out itself spends."""
    rate = cost / mins if mins >= 5.0 else 0.0
    return max(CLOSE_RESERVE_FRAC * cap, min(CLOSE_RESERVE_MIN * rate, CLOSE_RESERVE_MAX_FRAC * cap))


SPEND_SPAN_MIN = (5.0, 10.0)  # recent_rate reads the spend over the last 5-10 minutes


def recent_rate(root: Path, sp: dict, span: tuple[float, float] = SPEND_SPAN_MIN) -> float | None:
    """The run's spend per minute over its last SPEND_SPAN_MIN minutes, from (minute, cost) samples of spend.json kept
    in holds.json; None until a sample at least 5 minutes old exists (or on any error). The whole-run average carries
    the builders' spend into a close-out the lead runs alone."""
    try:
        mins, cost = float(sp.get("minutes") or 0), float(sp.get("cost_usd") or 0)
        lo, hi = span
        keep_min = SPEND_SPAN_MIN[1] + 2

        def add(old):
            keep = [x for x in (old if isinstance(old, list) else []) if isinstance(x, list) and len(x) == 2
                    and mins - keep_min <= float(x[0]) < mins]
            return keep + [[mins, cost]]
        got = update(root, "spend_samples", add)
        base = [x for x in got if mins - hi <= float(x[0]) <= mins - lo]
        if not base:
            return None
        m0, c0 = float(base[0][0]), float(base[0][1])
        return max(0.0, (cost - c0) / (mins - m0))
    except (OSError, ValueError, TypeError, ZeroDivisionError):
        return None


def run_out(sp: dict) -> bool:
    """True once the run is about to run out: CLOSE_RESERVE_MIN wall minutes left, a spend reserve left (the larger
    of CLOSE_RESERVE_FRAC of the cap or CLOSE_RESERVE_MIN minutes at the build's own rate), or its last resume."""
    try:
        cost, cap, mins = float(sp.get("cost_usd") or 0), float(sp["cap_usd"]), float(sp.get("minutes") or 0)
        if cost >= cap - close_reserve(cost, cap, mins):
            return True
        if sp.get("cap_min") and mins >= float(sp["cap_min"]) - CLOSE_RESERVE_MIN:
            return True
        return sp.get("max_resumes") is not None and int(sp.get("resumes") or 0) >= int(sp["max_resumes"])
    except (KeyError, ValueError, TypeError):
        return False


# Tasks started late in a long run leave too little time to make them work, so tasks rank right after the visual lead from TASKS_DUE_FRAC of the stated time or TASKS_SPEND of the run's spend or wall cap,
# or once the units that own the recorded workflows' screens have committed --final (opening.TASK_START), whichever comes first; before that they still follow the loop on the first LOOP_FIRST workflow screens.
TASKS_SPEND = 0.3
TASKS_DUE_FRAC = 0.4


def tasks_due(root: Path, m: float | None, b: float | None) -> bool:
    """True from TASKS_DUE_FRAC of the stated budget, or TASKS_SPEND of the run's spend or wall cap (spend.json), whichever
    comes first, or once the units that own the recorded workflows' screens have reported (opening.fanout_done with
    workflow_only, the trigger opening.TASK_START states) (False on any error)."""
    try:
        if b and m is not None and m >= TASKS_DUE_FRAC * b:
            return True
        import opening   # noqa: PLC0415  (opening imports holds)
        if opening.fanout_done(root, workflow_only=True):
            return True
        sp = spend(root)
        return bool(sp) and (float(sp.get("cost_usd") or 0) >= TASKS_SPEND * float(sp["cap_usd"])
                             or bool(sp.get("cap_min")) and float(sp.get("minutes") or 0) >= TASKS_SPEND * float(sp["cap_min"]))
    except Exception:  # noqa: BLE001
        return False


def finish_point(sp: dict) -> str:
    """run_out's thresholds in words, for the scoreboard (a stale threshold in words makes a lead stop starting work
    while it still has room)."""
    try:
        cost, cap, mins = float(sp.get("cost_usd") or 0), float(sp["cap_usd"]), float(sp.get("minutes") or 0)
        parts = [f"${cap - close_reserve(cost, cap, mins):.2f} spent"]
        if sp.get("cap_min"):
            parts.append(f"minute {float(sp['cap_min']) - CLOSE_RESERVE_MIN:.0f}")
        if sp.get("max_resumes") is not None:
            parts.append("the last resume")
        return "FINISH NOW comes at " + " or ".join(parts) + " (the hook says it); until then every minute is build time"
    except (KeyError, ValueError, TypeError):
        return "FINISH NOW comes only near the run's spend or time limit (the hook says it)"


def finish_ready(root: Path, m: float | None, b: float | None) -> bool:
    """True once the run is about to run out (spend.json), else from LATE_FRAC of the stated budget (False on any
    error). Never because the work looks finished: a finished build ends through the DONE hold."""
    try:
        sp = spend(root)
        if sp:
            recent_rate(root, sp)   # a sample per lead tool call keeps the trailing rate current
        if sp is not None:
            return run_out(sp)
        return bool(b) and m is not None and m >= LATE_FRAC * b
    except Exception:  # noqa: BLE001
        return False


def past_finish(root: Path, transcript: str = "") -> tuple[float, float] | None:
    """(elapsed, limit) minutes once finish_ready, DONE or not, else None (also on any error); the limit is the
    launcher's wall cap when spend.json exists, else the stated budget. From then on no hold refuses the
    close-out."""
    try:
        b, m = solo_budget(root), applies(root, transcript)
        if not finish_ready(root, m, b):
            return None
        sp = spend(root)
        if sp is not None:
            return float(sp.get("minutes") or m or 0), float(sp.get("cap_min") or b or 0)
        return m, b
    except Exception:  # noqa: BLE001
        return None


def finish_due(root: Path, transcript: str = "") -> tuple[float, float] | None:
    """past_finish while no State: DONE line is written, else None."""
    try:
        got = past_finish(root, transcript)
        return None if not got or done_files(root) else got
    except Exception:  # noqa: BLE001
        return None


_PLUGIN = Path(__file__).resolve().parents[1]
_V = _PLUGIN / "skills" / "validate-benchmark" / "scripts"
_S = _PLUGIN / "skills" / "clone-from-videos" / "scripts"


REACH_CLOSE_MIN = 15.0   # the reach-walk step only with this many wall minutes left
REACH_TOLD = "reach_step_told"   # FINISH NOW repeats every 10 minutes; the reach-walk step is given once


def reach_step(root: Path | None, m: float, b: float) -> str:
    """An unreached screen named in STATUS is still unreachable by an agent's clicks. Given
    once per build, and only while the room hold has not ended (a spend close-out: the dollars are what bound it) with
    REACH_CLOSE_MIN wall minutes left (a wall close-out comes 10 minutes before the cap: no time). reach.py's own
    walk time (WALL_S, 420 s): a shorter walk leaves recorded screens queued."""
    if root is None or not b or b - m < REACH_CLOSE_MIN or count(root, REACH_TOLD) >= 1:
        return ""
    try:
        import build_hold
        room, ended = build_hold.room_state(root)
    except Exception:  # noqa: BLE001
        return ""
    if not room or ended:
        return ""
    update(root, REACH_TOLD, lambda n: int(n or 0) + 1)
    return (f"1b (once) unless a reach walk ran on HEAD (the scoreboard's reached column): restart the dev server detached "
            f"on HEAD (its port is ports.main in clone/config.json), then start python3 {_S}/reach.py . --base-url "
            "http://127.0.0.1:<that port> --skip-if-running as a background task and do 2 and 2b while it runs; if "
            "it reports a RED unreached recorded screen whose code exists (not a 'not walked (time)' WARN) and the "
            "hold has not lifted, give it the link the recording shows or the seed field that link needs (a small "
            "fix, never a new screen), commit, and run the gates and the task check again; if either is RED or "
            "unfinished when the hold lifts, git revert that commit before DONE; otherwise note the screen under "
            "Open questions (every recorded screen must be reachable by an agent's clicks, and a screen named "
            "only in STATUS is not); ")


def finish_text(m: float, b: float, root: Path | None = None) -> str:
    # absolute paths ($V is not a shell variable in a hook's text); gates.py writes the gates evidence the
    # work list and stage read. A workflow with no task still gets one (tasks are part of what the build delivers).
    return (f"bench-clone FINISH NOW: minute {m:.0f}" + (f" of {b:.0f}" if b else "") + f"; the run is near its spend or time limit. Start no new screen. If a "
            f"recorded workflow has no task yet, write one now yourself, end to end (check it with check_tasks.py --task <id> --ship). "
            f"Then close out in this order: 1 commit everything (bash {_V}/commit_units.sh <name> <paths>); "
            + reach_step(root, m, b)
            + f"1c if not started yet, start the per-task rechecks of the RED tasks in the background now "
            f"(python3 {_V}/check_tasks.py --task <id>, one per RED task) and, with 8 or more minutes left, the final "
            "reach walk of the final app tree; keep closing out while they run; "
            + "2 the hard "
            f"gates GREEN, in the foreground with the Bash timeout at 600000: python3 {_S}/gates.py . (the server "
            "starts and resets, no local-only file, pasted frame or secret ships); fix only what it reds; 2b the task check "
            f"GREEN on HEAD: python3 {_V}/check_tasks.py (each created task its whole recorded workflow, "
            "every value a task types or picks shown in its goal or on a screen before the step); fix what it reds in the "
            "task, a wrong run that passes first (V4 wrong input, V4c wrong record or twin control, V5 missing step: add "
            "the eval that tells it apart); a task whose golden replays stays in clone/tasks (only a VALIDITY RED parks "
            "a task, and the close-out does that itself); until the "
            "run's last minutes (the refusal names the spend and minute where it lifts) DONE waits for that check to "
            "be GREEN, so spend the close-out fixing the tasks; 3 write "
            "`State: DONE` as a line of its own in STATUS.md, then `Complete: no` with the types still open (name the open "
            "gates item there) on the next line "
            "if Done does not hold, and the rest under Open questions. Here State: DONE records that the build is closed "
            "out (committed, the two hard gates GREEN, nothing more this run), not that Done holds; the Complete line "
            "keeps the record true. Why: a build with no State: DONE line when time runs out ships as unfinished, "
            "however good its screens are. " + GOAL_FINISH + " " + NO_USER)


def built(root: Path) -> dict | None:
    """The reach walk's verdict for HEAD: the newest clone/evidence/built-<sha>.json ({"head", "types": {T: {"built", "share"}},
    "all_built"}) whose sha is HEAD, or an ancestor with no app/ change since. File reads and two git calls."""
    head = stage._git(root, "rev-parse", "HEAD")
    if not head:
        return None
    files = sorted((root / "clone" / "evidence").glob("built-*.json"), key=lambda f: -f.stat().st_mtime)
    memo = (str(root), head, tuple((f.name, f.stat().st_mtime_ns) for f in files))
    if memo in _BUILT:  # one hook call asks 2-6 times; each miss costs 1-2 git calls per reach-walk file
        return _BUILT[memo]
    _BUILT[memo] = d = _built(root, head, files)
    return d


_BUILT: dict = {}


def _built(root: Path, head: str, files: list) -> dict | None:
    for f in files:
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        sha = str(d.get("head") or f.stem.removeprefix("built-")) if isinstance(d, dict) else ""
        if not sha or not isinstance(d.get("types"), dict):
            continue
        if head.startswith(sha) or (stage._ok(root, "merge-base", "--is-ancestor", sha, "HEAD")
                                    and stage._ok(root, "diff", "--quiet", sha, "HEAD", "--", "app")):
            return d
    return None


_MARK = re.compile(r"(?://|/\*|\{/\*|<!--|#)\s*(T\d{2})\b")
APP_SUFFIX = (".js", ".jsx", ".ts", ".tsx", ".html", ".css", ".py", ".vue", ".svelte", ".mjs", ".cjs", ".htm", ".ejs",
              ".hbs", ".njk", ".jinja", ".j2")  # server-rendered templates hold screens too
CODE_DIRS = ("app", "actions")  # a screen rendered in server.py or actions/ is code too
CODE_FILES = ("server.py",)


def markers(root: Path) -> set[str]:
    """Type ids named by a `// Tnn` marker in app/, cached by HEAD and app/'s dirty state (clone/.hooks/markers.json),
    so a PostToolUse or Stop hook reads app/ only after it changed."""
    import hashlib
    st = stage._git(root, "status", "--porcelain", "--untracked-files=all", "--", *CODE_DIRS, *CODE_FILES)
    dirty = [ln[3:] for ln in st.splitlines() if ln.strip()]
    stamp = ";".join(f"{x}:{(root / x).stat().st_mtime_ns if (root / x).is_file() else 0}" for x in dirty)
    key = hashlib.sha1(f"{stage._git(root, 'rev-parse', 'HEAD')}|{stamp}".encode()).hexdigest()
    f = root / "clone" / ".hooks" / "markers.json"
    try:
        d = json.loads(f.read_text())
        if d.get("key") == key:
            return set(d.get("types") or [])
    except (OSError, ValueError, AttributeError):
        pass
    out = _scan_markers(root)
    tmp = hooks_dir(root) / f"markers.json.{os.getpid()}.tmp"
    tmp.write_text(json.dumps({"key": key, "types": sorted(out)}))
    os.replace(tmp, f)
    return out


def code_files(root: Path) -> list[Path]:
    """The app's code files: app/ and actions/ (APP_SUFFIX) and server.py."""
    out = [root / n for n in CODE_FILES if (root / n).is_file()]
    for d in CODE_DIRS:
        if (root / d).is_dir():
            out += [f for f in (root / d).rglob("*") if f.is_file() and f.suffix in APP_SUFFIX
                    and "__pycache__" not in f.parts]
    return out


def marker_files(root: Path) -> dict[str, list[str]]:
    """{type id: lower-cased text of every code file that holds its `// Tnn` marker}."""
    out: dict[str, list[str]] = {}
    for f in code_files(root):
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        for t in set(_MARK.findall(text)):
            out.setdefault(t, []).append(text.lower())
    return out


def _scan_markers(root: Path) -> set[str]:
    return set(marker_files(root))


def type_status(root: Path, types) -> dict[str, str]:
    """type -> "built" | "unbuilt" | "unverified": the last reach walk's verdict while app/ is unchanged since it ran
    (built-<sha>.json); else a `// Tnn` marker in app/ counts as built (unverified) until a reach walk runs, provided the app
    holds some of the type's recorded interface text (type_strings)."""
    d = built(root)
    if d is not None:
        v = d["types"]
        def miss(t):  # a time-cut walk decides what it reached (share > 0), not what it never saw
            if (v.get(t) or {}).get("thin"):  # a listed screen drawn at its route shows too little of itself
                return "unbuilt"
            return "unverified" if d.get("timed") and not float((v.get(t) or {}).get("share") or 0) else "unbuilt"
        return {t: "built" if isinstance(v.get(t), dict) and v[t].get("built") else miss(t) for t in types}
    marks = markers(root)
    text = None
    out = {}
    for t in types:
        if t not in marks:
            out[t] = "unbuilt"
            continue
        want = type_strings(root, t)
        if want and text is None:
            text = app_text(root)
        # a marker alone is not a screen; it counts only when the app also holds some of the type's recorded
        # interface text (a $0 grep, no reach walk)
        hit = sum(1 for w in want if w in text) if want else 0
        out[t] = "unverified" if not want or hit >= min(3, max(1, len(want) * 3 // 10)) else "unbuilt"
    return out


_QUOTED = re.compile(r"'([^'\n]{4,60})'")


# brief.py's measured labels: `'<label>' #rrggbb on #rrggbb Npx`, joined by "; ". Read whole, so a label over 60
# characters or one holding an apostrophe never pairs the quote that closes it with the next label's opening quote
# (c22 PA T18: every "string" was the colour text between two long recorded letter lines, which no app holds).
_LABEL = re.compile(r"(?:(?<=: )|(?<=; ))'((?:(?!' #)[^\n])+?)' #[0-9a-fA-F]{6} on #[0-9a-fA-F]{6} [\d.]+px")


def type_strings(root: Path, t: str) -> list[str]:
    """The type's recorded interface strings (quoted in clone/private/brief/<t>.md), lower-cased; [] without the file.
    A measured label counts at 4-60 characters, as any quoted string does; a longer one is a body line the seed holds."""
    f = root / "clone" / "private" / "brief" / f"{t}.md"
    try:
        text = f.read_text(errors="replace")
    except OSError:
        return []
    labels = [m for m in _LABEL.findall(text) if 4 <= len(m) <= 60]
    rest = _QUOTED.findall(_LABEL.sub("", text))
    return sorted({m.lower() for m in labels + rest if "<" not in m})


def app_text(root: Path) -> str:
    """Lower-cased text of the app's code (code_files: app/, actions/, server.py). Seed data (data/,
    *.json) is not counted: the seed carries recorded strings as values, so a stub app read as built."""
    parts = []
    for f in code_files(root):
        try:
            parts.append(f.read_text(errors="replace").lower())
        except OSError:
            pass
    return "\n".join(parts)


CHECK_CMD = re.compile(r"quick_check|gates\.py|\bvalidate\.py|walk_golden|check_tasks|\breach(\.py)?\b")


def bg_checks(root: Path) -> set[str]:
    """Ids of background Bash calls that launched a check (post_tool.py records them from the tool response)."""
    try:
        d = json.loads((root / "clone" / ".hooks" / "bg_checks.json").read_text())
        return {str(x) for x in d} if isinstance(d, list) else set()
    except (OSError, ValueError):
        return set()


def busy(data: dict, root: Path | None = None) -> bool:
    """A check runs in the background (its notification wakes the session): a background task whose command names a
    check, or, without a command, whose id post_tool saw launched with one. A dev server, which builds keep in the
    background for the whole run, is no reason to stay silent."""
    bg = data.get("background_tasks")
    items = list(bg.values()) if isinstance(bg, dict) else bg if isinstance(bg, list) else []
    ids = None
    for t in items:
        cmd = " ".join(str(t.get(k) or "") for k in ("command", "cmd", "description")) if isinstance(t, dict) else ""
        if cmd.strip():
            if CHECK_CMD.search(cmd):
                return True
            continue
        tid = str(t.get("id") or t.get("task_id") or t.get("shell_id") or "") if isinstance(t, dict) else str(t)
        if ids is None:
            ids = bg_checks(root) if root is not None else set()
        if tid and tid in ids:
            return True
    return False


# only a full check_tasks run lifts the task hold (worklist.full_check_logs): a --task run (the commit hint) and
# quick_check's --quick child are not it, and validate.py writes no check_tasks log
TASK_CHECK_CMD = re.compile(r"check_tasks\.py(?![^|;&\n]*\s--(?:task|quick|ship|no-replays)\b)")


def check_running(root: Path, pattern: re.Pattern | None = None) -> bool:
    """A check (CHECK_CMD, or `pattern`) runs now for this clone: a live process whose command names one and whose
    working directory or command line is in the clone (ps, then lsof for the working directory). False on any error.
    The task hold asks with TASK_CHECK_CMD, so a running reach is not a task check."""
    pattern = pattern or CHECK_CMD
    try:
        ps = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=10).stdout
        root_s = str(Path(root).resolve())
        pids = []
        for ln in ps.splitlines():
            pid, _, cmd = ln.strip().partition(" ")
            if pattern.search(cmd) and "python" in cmd.lower() and pid.isdigit() and int(pid) != os.getpid():
                if root_s in cmd:
                    return True
                pids.append(pid)
        if not pids:
            return False
        out = subprocess.run(["lsof", "-a", "-d", "cwd", "-Fn", "-p", ",".join(pids[:50])], capture_output=True,
                             text=True, timeout=10).stdout
        cwds = [Path(x[1:]).resolve() for x in out.splitlines() if x.startswith("n")]
        return any(c == Path(root_s) or Path(root_s) in c.parents for c in cwds)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


_ID_KEYS = ("backgroundTaskId", "background_task_id", "shellId", "shell_id", "bash_id", "task_id", "taskId", "id")


def note_bg_check(root: Path, tool_input: dict, response) -> None:
    """PostToolUse(Bash): remember the id of a background call that runs a check (keys or an `ID: x` in the text)."""
    if tool_input.get("run_in_background") not in (True, "true", "True"):
        return
    if not CHECK_CMD.search(str(tool_input.get("command") or "")):
        return
    found: set[str] = set()

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in _ID_KEYS and isinstance(v, (str, int)):
                    found.add(str(v))
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            found.update(re.findall(r"\bID:?\s*([A-Za-z0-9_-]{3,})", x))

    walk(response)
    if found:
        f = hooks_dir(root) / "bg_checks.json"
        tmp = f.with_name("bg_checks.json.tmp")
        tmp.write_text(json.dumps(sorted(bg_checks(root) | found)))
        os.replace(tmp, f)


def paused(root: Path) -> bool:
    from session_context import read_now
    return read_now(root).get("state") == "PAUSED"


def _state_files(root: Path):
    """(path, text) of the driver's path set: NOW.md, STATUS.md, */NOW.md, */STATUS.md, in any case (the driver's
    glob matches clone/status.md on macOS; Path.glob does not)."""
    names = {"now.md", "status.md"}
    found = set()
    for d in [root] + sorted(x for x in root.iterdir() if x.is_dir()) if root.is_dir() else []:
        try:
            found |= {p for p in d.iterdir() if p.name.lower() in names and p.is_file()}
        except OSError:
            continue
    for p in sorted(found):
        try:
            yield p, p.read_text(errors="replace")
        except OSError:
            continue


def near_done(root: Path) -> list[tuple[Path, int]]:
    """(file, line number) of each state line that starts `State: DONE` but has more text after DONE, when no file
    holds a real DONE line. File reads only."""
    if done_files(root):
        return []
    return [(p, text.count("\n", 0, m.start() + m.group(0).lower().index("state")) + 1)
            for p, text in _state_files(root) for m in NEAR_DONE_RE.finditer(text) if not DONE_RE.match(m.group(0))]


def done_files(root: Path) -> list[tuple[Path, int]]:
    """(file, line number) of every `State: DONE` line in the driver's path set: NOW.md, STATUS.md, */NOW.md,
    */STATUS.md (case-insensitive DONE_RE). File reads only."""
    out = []
    for p, text in _state_files(root):
        m = DONE_RE.search(text)
        if m:
            out.append((p, text.count("\n", 0, m.start() + m.group(0).lower().index("state")) + 1))
    return out


def note_next_text(root: Path, text: str) -> None:
    """Keep the last Next text the hooks showed (holds.json "next_text"); session_context re-shows it after a
    compaction, which drops it from the summary."""
    try:
        if text:
            update(root, "next_text", lambda _: [time.time(), str(text)[:1500]])
    except Exception:  # noqa: BLE001
        pass


def log_emit(root, hook: str, parts: dict) -> None:
    """One line per hook output that reaches the lead's context: clone/.hooks/emitted.jsonl {t, hook, chars per part}.
    Measurement only (the context the hooks add is what no stream records); fails soft."""
    try:
        import json as _json
        p = Path(root) / "clone" / ".hooks" / "emitted.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a") as fh:
            fh.write(_json.dumps({"t": round(time.time()), "hook": hook,
                                  "parts": {k: int(v) for k, v in parts.items() if v}}) + "\n")
    except Exception:  # noqa: BLE001
        pass
