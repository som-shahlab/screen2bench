#!/usr/bin/env python3
"""The external contract, run from the project root (standard library plus jmespath only):

  python3 tools/contract.py reset  BASE_URL            POST /__bench/reset (default seed): the initial state
  python3 tools/contract.py eval   BASE_URL            one `<task_id> PASS|FAIL` line per clone/tasks/*.json, judged on
                                                       GET BASE_URL/__bench/state (PASS = every scored eval passes)
  python3 tools/contract.py golden TASK_ID BASE_URL    resets and replays only that task's golden path with
                                                       tools/walk_golden.py --golden-only and leaves its final state; exit 0 = completed and every eval passes

Exit codes: 0 ok, 1 a request or replay failed, 2 usage or a missing file.
"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"


def _call(url: str, body: dict | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "X-Bench": "1"},
                                 method="GET" if body is None else "POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"{}")


def reset(base: str) -> int:
    _call(base.rstrip("/") + "/__bench/reset", {})
    return 0


def evaluate_all(base: str) -> int:
    sys.path.insert(0, str(TOOLS))
    from bench_common import evaluate  # noqa: E402  (copied into tools/ by the scaffold)
    state = _call(base.rstrip("/") + "/__bench/state")
    files = sorted((ROOT / "clone" / "tasks").glob("*.json"))
    if not files:
        print("no tasks in clone/tasks/", file=sys.stderr)
        return 2
    for p in files:
        task = json.loads(p.read_text())
        score = evaluate(task, state).get("score")
        print(f"{task['id']} {'PASS' if score == 1.0 else 'FAIL'}")
    return 0


def golden(task_id: str, base: str) -> int:
    walker = TOOLS / "walk_golden.py"
    if not walker.is_file():
        print("tools/walk_golden.py is missing: run the bench-clone scaffold", file=sys.stderr)
        return 2
    return subprocess.run([sys.executable, str(walker), "--task", task_id, "--base-url", base, "--golden-only"],
                          cwd=ROOT).returncode


def main(argv: list[str]) -> int:
    usage = __doc__.split("\n\n")[1]
    try:
        if len(argv) == 2 and argv[0] == "reset":
            return reset(argv[1])
        if len(argv) == 2 and argv[0] == "eval":
            return evaluate_all(argv[1])
        if len(argv) == 3 and argv[0] == "golden":
            return golden(argv[1], argv[2])
    except (OSError, ValueError) as e:
        print(f"contract: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    print(usage, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
