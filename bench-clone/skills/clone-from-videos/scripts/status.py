#!/usr/bin/env python3
"""Regenerate the `## Status` and `## Running` sections of clone/NOW.md from facts (next.py), never by hand.

Usage: python3 status.py [PROJECT] [--spent "$1.20"] [--eta "14:30"]

NOW.md is git-ignored and never committed. The model edits only Next, Open questions, Decisions and Lessons; this
script rewrites Status and Running in place and keeps every other section byte for byte. A missing NOW.md is created
with `State: ACTIVE` and empty sections. Prints the new Status line.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import next as nxt  # noqa: E402

TEMPLATE = """# clone: now
State: ACTIVE
## Status
## Running
## Next
## Open questions for the user
## Decisions
## Lessons
"""


def status_block(f: dict, spent: str | None, eta: str | None) -> list:
    line = (f"Step {f['step']} · HEAD {f['head'] or 'none'} · units {f['units_done']}/{f['units_total']} done"
            f" · check {(f['check'] or 'none').replace('RESULT: ', '')[:60]}"
            f" · privacy {(f['privacy'] or 'not run').replace('RESULT: ', '')[:40]}")
    if eta:
        line += f" · ETA {eta}"
    if spent:
        line += f" · {spent} spent"
    out = [line, f"Next action: {f['action']}"]
    if f["ready"]:
        out.append("Ready: " + ", ".join(f["ready"][:8]) + (f" (+{len(f['ready']) - 8})" if len(f["ready"]) > 8 else ""))
    return out


def replace_section(text: str, name: str, body: list) -> str:
    """Swap the lines under `## <name>` (up to the next `## ` heading) for body; add the section if absent."""
    lines = text.splitlines()
    head = next((i for i, ln in enumerate(lines) if re.match(rf"^##\s+{name}\b", ln, re.I)), None)
    if head is None:
        nxt_i = next((i for i, ln in enumerate(lines) if re.match(r"^##\s+Next\b", ln, re.I)), len(lines))
        lines[nxt_i:nxt_i] = [f"## {name}", *body]
        return "\n".join(lines) + "\n"
    end = next((i for i in range(head + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    lines[head + 1:end] = body
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument("--spent")
    ap.add_argument("--eta")
    a = ap.parse_args(argv)
    root = nxt.find_project(Path(a.project))
    if root is None:
        print("RESULT: ERROR — no clone/config.json at or above this dir")
        return 2
    f = nxt.facts(root)
    now = root / "clone" / "NOW.md"
    text = now.read_text(encoding="utf-8") if now.is_file() else TEMPLATE
    block = status_block(f, a.spent, a.eta)
    text = replace_section(text, "Status", block)
    text = replace_section(text, "Running", [f"- {r}" for r in f["running"]] or ["- none"])
    now.write_text(text, encoding="utf-8")
    print(block[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
