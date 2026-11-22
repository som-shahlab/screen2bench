"""Replay three recorded plugin build streams through the hooks.

tests/fixtures/build_replay/<app>.json holds a content-free trace of each stream (tests/extract_build_trace.py made
it: minutes, event kinds and opaque ids, no command, path or text). Each trace drives a synthetic solo clone with the
build's number of screen types: session starts and resumes go through session_context.py, commits are made, background checks
start and end (a GREEN full check on HEAD when one ends), STATUS.md lines are written, and every stop attempt goes
through stop_nudge.py at its minute. The recorded streams were blocked 66 / 15 / 57 times. The replay gives at most one
reminder per real app/tasks change (every replayed commit changes app/), no reminder text contradicts the done
definition, and no block carries a once-per-resume-segment release.
"""
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / "bench-clone" / "hooks"
FIX = Path(__file__).resolve().parent / "fixtures" / "build_replay"
sys.path.insert(0, str(HOOKS))
import guides  # noqa: E402

RECORDED_BLOCKS = {"pa": 66, "dme": 15, "denials": 57}
STEPS = ("walk_golden", "contract", "check_tasks", "check_env", "privacy_gate")


def git(root, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=root, capture_output=True,
                          text=True, check=True).stdout.strip()


def clone(tmp: Path, types: int) -> Path:
    r = tmp / "ws"
    (r / "clone" / "private").mkdir(parents=True)
    (r / "clone" / "evidence").mkdir()
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo", "budget_min": 120}))
    (r / "clone" / "private" / "brief.md").write_text(
        "".join(f"- T{k:02d} · workflow · 1 screen(s) s{k:03d} · x\n" for k in range(1, types + 1)))
    (r / ".gitignore").write_text("clone/evidence/\nclone/private/\nclone/.hooks/\n")
    (r / "app").mkdir()
    (r / "app" / "app.js").write_text("0\n")
    (r / "STATUS.md").write_text("State: ACTIVE\n")
    git(r, "init", "-q")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "template")
    return r


def hook(name, payload, env):
    p = subprocess.run([sys.executable, str(HOOKS / name)], input=json.dumps(payload), capture_output=True, text=True,
                       env=env, timeout=60)
    assert p.returncode == 0 and "error" not in p.stderr, p.stderr
    return p.stdout


def replay(tmp: Path, trace: dict) -> list[tuple[int, str]]:
    """(commits so far, reason) of every block the new Stop hook gives over the trace's stop attempts."""
    env = {**{k: v for k, v in os.environ.items() if k not in ("CLAUDE_PLUGIN_ROOT", "CLAUDE_PROJECT_DIR")},
           "HOME": str(tmp / "home"), "XDG_CACHE_HOME": str(tmp / "cache"),
                    "BENCH_CLONE_BUILD_HOLD": "off"}  # the build hold: test_build_hold.py
    r = clone(tmp, trace["types"])
    tr = tmp / f"{uuid.uuid4().hex[:12]}.jsonl"
    tr.write_text("{}\n")
    priv, live, active, reasons, n = r / "clone" / "private", set(), False, [], 0
    for minute, kind, arg in trace["events"]:
        (priv / "build_start").write_text(f"{time.time() - minute * 60:.0f}\n")
        if kind == "start":
            hook("session_context.py", {"hook_event_name": "SessionStart", "source": arg, "cwd": str(r)}, env)
            active = False
        elif kind == "commit":
            n += 1
            (r / "app" / "app.js").write_text(f"{n}\n")
            git(r, "commit", "-qam", f"unit {n}")
        elif kind == "bg_check":
            live.add(arg)
            (priv / ".quick_check.pid").write_text(str(os.getpid()))
        elif kind == "bg_done" and arg in live:
            live.discard(arg)
            sha = git(r, "rev-parse", "--short", "HEAD")
            (r / "clone" / "evidence" / f"quick-{sha}.txt").write_text(
                "".join(f"{k}: GREEN\n" for k in STEPS) + f"RESULT: GREEN head {sha}\n")
            if not live:
                (priv / ".quick_check.pid").write_text("999999999\n")   # a dead pid: no check running
        elif kind == "validate":
            (r / "clone" / "evidence" / "validate.txt").write_text("EXIT 0\n")
        elif kind == "status":
            (r / "STATUS.md").write_text(f"State: {arg}\n")
        elif kind == "stop":
            bg = [{"id": t, "command": "python3 quick_check.py ."} for t in sorted(live)]
            out = hook("stop_nudge.py", {"hook_event_name": "Stop", "cwd": str(r), "stop_hook_active": active,
                                         "transcript_path": str(tr), "background_tasks": bg}, env)
            active = bool(out)
            if out:
                reasons.append((n, json.loads(out)["reason"]))
    return reasons


@pytest.mark.parametrize("app", sorted(RECORDED_BLOCKS))
def test_recorded_streams_get_at_most_one_reminder_per_real_change(tmp_path, app):
    trace = json.loads((FIX / f"{app}.json").read_text())
    recorded = sum(1 for _, k, a in trace["events"] if k == "stop" and a == "blocked")
    assert recorded == RECORDED_BLOCKS[app]                                   # the trace is the stream it came from
    blocks = replay(tmp_path, trace)
    reminders = [(n, t) for n, t in blocks if "work-list item(s) are open" in t]
    releases = [t for _, t in blocks if "the wrap-up" in t]          # none (no time-based release)
    busy = [t for _, t in blocks if "do not wait for it" in t]       # a check running is no reason to idle
    segments = 1 + sum(1 for _, k, a in trace["events"] if k == "start" and a == "resume")
    opens = [t for _, t in blocks if "do not stop" in t]             # open items, no commit, no background task
    assert len(reminders) + len(releases) + len(busy) + len(opens) == len(blocks)   # nothing else holds a stop
    seg, windows = 0, set()
    for minute, kind, arg in trace["events"]:
        seg += kind == "start" and arg == "resume"
        if kind == "stop" and minute < 100:
            windows.add((seg, int(minute // 10)))
    assert len(opens) <= 3 * len(windows)                           # at most 3 per 10-minute window per session
    for (a, _), (b, _) in zip(reminders, reminders[1:]):
        assert b > a                                                # a commit (an app change) between two reminders
    commits = sum(1 for _, k, _ in trace["events"] if k == "commit")
    assert len(reminders) <= commits + 1
    assert releases == [] and segments >= 1
    assert len(busy) <= 3 * (commits + 1)                           # at most 3 busy notes per commit
    for _, t in blocks:
        assert "not done" not in t.lower() and "State: ACTIVE" not in t and "minute 75" not in t
    print(f"{app}: recorded {recorded} blocks, replay {len(blocks)} ({len(reminders)} reminders, {len(opens)} open notes, {commits} commits)")
