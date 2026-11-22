"""Extract a content-free event trace from a plugin build stream, for test_build_stream_replay.py.

Usage: python3 tests/extract_build_trace.py <run dir with stream.jsonl and run.json> <app> [<types>]
writes tests/fixtures/build_replay/<app>.json. Main thread only. Each event is [minute, kind, arg]:
  start      a session start (system init): arg "startup" for the first, else "resume"
  commit     a Bash call that commits (commit_units.sh or git commit)
  bg_check   a background Bash call that runs a check (arg: its tool_use id); bg_done when its notification arrives
  validate   a Bash call that writes clone/evidence/validate.txt
  status     a Write/Edit of STATUS.md or NOW.md: arg "DONE" when it writes the driver's DONE line, else "ACTIVE"
  stop       a stop attempt: arg "blocked" (a Stop-hook block) or "ended" (the turn ended)
No command, path, text or value from the build is kept: kinds, minutes and opaque ids only.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

DONE_RE = re.compile(r"(?im)^[\s>*_#|\-]*state\W*\s*done[\s*_|.\x60]*$")
CHECK = re.compile(r"quick_check")
COMMIT = re.compile(r"commit_units\.sh|\bgit\s+commit\b")
VALIDATE = re.compile(r"validate\.txt")
NOTE = re.compile(r"(^|/)(STATUS|NOW)\.md$")


def _ts(e: dict):
    t = e.get("timestamp")
    return datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp() if isinstance(t, str) else None


def extract(run: Path) -> list:
    start = json.loads((run / "run.json").read_text())["start_epoch"]
    out, now, inits = [], start, 0
    for line in open(run / "stream.jsonl", errors="replace"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        now = _ts(e) or now
        m = round((now - start) / 60, 2)
        if e.get("type") == "system" and e.get("subtype") == "init":
            out.append([m, "start", "startup" if inits == 0 else "resume"])
            inits += 1
        elif e.get("type") == "system" and e.get("subtype") == "task_notification":
            out.append([m, "bg_done", str(e.get("tool_use_id") or "")])
        elif e.get("type") == "result":
            out.append([m, "stop", "ended"])
        elif e.get("parent_tool_use_id") is not None:
            continue
        elif e.get("type") == "assistant":
            for c in (e.get("message") or {}).get("content") or []:
                if not isinstance(c, dict) or c.get("type") != "tool_use":
                    continue
                ti = c.get("input") or {}
                if c.get("name") == "Bash":
                    cmd = str(ti.get("command") or "")
                    if ti.get("run_in_background") and CHECK.search(cmd):
                        out.append([m, "bg_check", c.get("id")])
                    if COMMIT.search(cmd):
                        out.append([m, "commit", ""])
                    if VALIDATE.search(cmd) and ">" in cmd:
                        out.append([m, "validate", ""])
                elif c.get("name") in ("Write", "Edit", "MultiEdit") and NOTE.search(str(ti.get("file_path") or "")):
                    body = str(ti.get("content") or ti.get("new_string") or "") + "".join(
                        str(x.get("new_string") or "") for x in ti.get("edits") or [] if isinstance(x, dict))
                    out.append([m, "status", "DONE" if DONE_RE.search(body) else "ACTIVE"])
        elif e.get("type") == "user" and e.get("isSynthetic"):
            msg = (e.get("message") or {}).get("content")
            txt = msg if isinstance(msg, str) else " ".join(
                x.get("text", "") for x in msg or [] if isinstance(x, dict) and x.get("type") == "text")
            if "Stop hook" in txt or "bench-clone:" in txt[:200]:
                out.append([m, "stop", "blocked"])
    return out


def main() -> int:
    run, app = Path(sys.argv[1]), sys.argv[2]
    types = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    ev = extract(run)
    dst = Path(__file__).resolve().parent / "fixtures" / "build_replay" / f"{app}.json"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps({"app": app, "types": types, "events": ev}, separators=(",", ":")) + "\n")
    blocked = sum(1 for _, k, a in ev if k == "stop" and a == "blocked")
    print(f"{app}: {len(ev)} events, {blocked} Stop-hook blocks -> {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
