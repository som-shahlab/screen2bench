#!/usr/bin/env python3
"""PreToolUse hook (matchers Agent|Task and Workflow): no builder or bench-clone workflow starts without a clone to
work in and the personal-data git hooks installed there.

Builders work in the clone's one shared checkout (no worktrees) and commit their owned files with commit_units.sh,
which needs that clone's git repo and refuses to commit without the hooks. Workflow agents fire no Agent/Task
PreToolUse event (none of 13 workflow spawns in a test fired one), so the same check also runs before a Workflow starts.

Blocked (exit 2, the fix on stderr):
  - a `bench-clone:...builder` spawn, or a Workflow whose input names bench-clone, with no clone (a folder with
    clone/config.json) at or above the session's cwd or CLAUDE_PROJECT_DIR (the start folder): such agents would work in the
    outer workspace instead;
  - a builder spawn, or any Workflow, with a clone in reach whose `git_hooks.py check` is not GREEN (without the hooks
    a leaked name goes straight into history).
Every other agent type passes, and so does a Workflow with no clone in reach that does not name bench-clone (the
plugin is installed user-wide). A `git_hooks.py check` that outlives CHECK_TIMEOUT (well under the 30 s hook
timeout, past which Claude Code lets the spawn through) is a block. Fails open on its own other errors.
"""
import json
import re
import time
import os
import subprocess
import sys
from pathlib import Path

NO_CLONE = ("{what} works and commits in the clone, and there is no clone/config.json at or above {where}. "
            "Finish intake first (git repo, clone/config.json, first commit), or `cd` into the clone's folder.")
NO_HOOKS = ("{what} commits in {root}, whose personal-data git hooks are not installed as git_hooks.py writes them "
            "({result}). Run `python3 {script} install` there first.")
NO_ANSWER = ("{what} commits in {root}, and `git_hooks.py check` there gave no answer in {secs:g} s, so the "
             "personal-data hooks are unproven. Run `python3 {script} check` there and fix what hangs.")
GIT_HOOKS = Path(__file__).resolve().parents[1] / "skills" / "verify-benchmark" / "scripts" / "git_hooks.py"
CHECK_TIMEOUT = 20.0  # seconds; hooks.json gives this hook 30, and a hook killed at its timeout does not block


def check_timeout() -> float:
    """CHECK_TIMEOUT, or BENCH_CLONE_HOOKS_CHECK_TIMEOUT when set lower (tests); never above CHECK_TIMEOUT."""
    try:
        return min(float(os.environ.get("BENCH_CLONE_HOOKS_CHECK_TIMEOUT", CHECK_TIMEOUT)), CHECK_TIMEOUT)
    except ValueError:
        return CHECK_TIMEOUT


def hooks_result(root: Path) -> str:
    """The RESULT line of `git_hooks.py check` run in the clone; '' when GREEN."""
    p = subprocess.run([sys.executable, str(GIT_HOOKS), "check"], cwd=root, capture_output=True, text=True,
                       timeout=check_timeout())
    res = next((ln for ln in p.stdout.splitlines() if ln.startswith("RESULT")), "no RESULT line")
    return "" if res.startswith("RESULT: GREEN") else res[:160]


def _solo_here(data: dict) -> bool:
    """A solo bench-clone build at or above the session's cwd (clone/config.json build_mode solo)."""
    try:
        from session_context import clone_root
        root = clone_root(data.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or "")
        return bool(root) and json.loads((root / "clone" / "config.json").read_text()).get("build_mode") == "solo"
    except Exception:  # noqa: BLE001
        return False


FG_GAP_S = 30  # spawns closer together than this are one message's parallel calls: refused together, counted once
_now = time.time


def _refuse_fg(data: dict, offered: bool) -> bool:
    """Some sessions do not offer run_in_background, so foreground spawns are refused in at most two
    messages per build (then they run in the foreground rather than never); an explicit false in at most 3.
    Counted per message, not per call (fanout asks for every unit in ONE message, so a per-call
    count let the 3rd-6th spawn of that message through), under the holds.json flock so parallel hooks count once."""
    try:
        import holds
        from session_context import clone_root
        root = clone_root(data.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or "")
        if not root:
            return False
        cap, now = (3 if offered else 2), _now()

        def step(old):
            old = old if isinstance(old, dict) else {}
            at, n = old.get("at"), int(old.get("n") or 0)
            if old.get("open"):
                return old
            if isinstance(at, (int, float)) and 0 <= now - at < FG_GAP_S:
                return old  # same message as the last refusal: refuse it too
            if n >= cap:
                return {**old, "open": True}
            return {"at": now, "n": n + 1}
        return not holds.update(root, "refusal:fg_spawn", step).get("open")
    except Exception:  # noqa: BLE001
        return False


def _note(data: dict, kind: str, ti: dict) -> None:
    """Count a launched review agent in the clone's holds (a critic sent as general-purpose with the critic brief, as
    fidelity_review.md allows, counts as a critic). Fails soft."""
    try:
        from session_context import clone_root
        import holds
        name = kind.rsplit(":", 1)[-1] if kind.startswith("bench-clone") else (
            "critic" if str(ti.get("description") or "").lower().startswith("critic") else "")
        if name not in holds.REVIEW_AGENTS + ("task-builder",):
            return
        dirs = [d for d in (data.get("cwd"), os.environ.get("CLAUDE_PROJECT_DIR")) if d]
        root = next((r for r in map(clone_root, dirs) if r), None)
        if root is not None and name == "task-builder":   # holds a task lane with no claim (post_tool.task_lane_line)
            holds.note_task_builder(root)
            if m := re.search(r"fanout/(task-[\w.-]+?)\.md", str(ti.get("prompt") or "")):
                holds.note_unit(root, m.group(1))   # worklist.unspawned_units: this brief's unit was launched
        elif root is not None:
            holds.note_agent(root, name)
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from session_context import clone_root

        data = json.load(sys.stdin)
        tool = data.get("tool_name")
        ti = data.get("tool_input") or {}
        if tool in ("Agent", "Task"):
            kind = str(ti.get("subagent_type") or ti.get("agent_type") or "")
            # a builder, verifier or critic spawned in the foreground blocks the lead for its whole run; in a solo
            # build they run in the background
            if (kind.startswith("bench-clone") and kind.rsplit(":", 1)[-1] in ("builder", "verifier", "critic", "phi-reviewer", "task-builder", "task-critic")
                    and ti.get("run_in_background") not in (True, "true", "True") and _solo_here(data)
                    and _refuse_fg(data, "run_in_background" in ti)):
                print(f"bench-clone guard: blocked {kind} in the foreground. In this solo build every builder, verifier "
                      "and critic runs with run_in_background: true, all of one kind in ONE message, while you keep "
                      "building what no unit owns (the seed, the shell, golden paths, tasks); apply each report as it "
                      "arrives. Send the same call again with run_in_background: true.", file=sys.stderr)
                return 2
            _note(data, kind, ti)
            if not (kind.startswith("bench-clone") and kind.endswith("builder")):
                return 0
            what, needs_clone = kind, True
        elif tool == "Workflow":
            what, needs_clone = "this workflow", "bench-clone" in json.dumps(ti)
        else:
            return 0
        dirs = [d for d in (data.get("cwd"), os.environ.get("CLAUDE_PROJECT_DIR")) if d]
        root = next((r for r in map(clone_root, dirs) if r), None)
        if root is None:
            if not needs_clone:
                return 0
            where = " or ".join(dict.fromkeys(dirs)) or "cwd"
            print(f"bench-clone guard: blocked {what}. {NO_CLONE.format(what=what.capitalize(), where=where)}",
                  file=sys.stderr)
            return 2
        try:
            res = hooks_result(root)
        except subprocess.TimeoutExpired:
            print(f"bench-clone guard: blocked {what}. "
                  f"{NO_ANSWER.format(what=what.capitalize(), root=root, secs=check_timeout(), script=GIT_HOOKS)}",
                  file=sys.stderr)
            return 2
        if res:
            print(f"bench-clone guard: blocked {what}. "
                  f"{NO_HOOKS.format(what=what.capitalize(), root=root, result=res, script=GIT_HOOKS)}",
                  file=sys.stderr)
            return 2
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"bench-clone agent_guard error (allowed): {type(e).__name__}: {e}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
