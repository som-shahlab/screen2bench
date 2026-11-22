#!/usr/bin/env python3
"""Intake answers from the user's request text alone, so a build can start without asking anything.

Usage: python3 prompt_intake.py REQUEST.txt [--project DIR] [--config clone/config.json]
  REQUEST.txt  the user's request, verbatim ("-" = stdin)
  --project    resolve relative paths (recordings, task source) and count the task files there
  --config     merge the answers into this config.json: keys it already has are kept, missing ones are added
Prints the answers as JSON. A field the text does not settle keeps the conservative default shown in DEFAULTS and is
listed under "assumed" so the coordinator can note it under Open questions; nothing here ever asks the user.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VIDEO = re.compile(r"\b([\w.-]+\.(?:webm|mp4|mov|mkv|m4v))\b", re.I)
DEFAULTS = {"interactive": True, "real_people": True, "mode": "create", "task_source": None, "evals_given": False,
            "episodes": True, "release": True, "viewport": [1280, 720], "zoom": 1, "concurrency": 8,
            "ports": {"main": 3100, "range": [3101, 3199]}, "recordings": "recordings", "videos": [],
            "contract_file": "CONTRACT.json", "done_file": None, "status_file": None}


BUDGET = re.compile(r"\b(?:(?:build|session|you)\s+(?:has|have|gets?)|within|(?:time\s+)?(?:budget|limit)\s+(?:of|is)"
                    r"|time\s+(?:budget|limit):?)\s+(?:about\s+|up\s+to\s+)?(\d+(?:\.\d+)?)\s*(minutes?|mins?|hours?|hrs?)\b"
                    r"(?!\s+(?:of\s+(?:video|recordings?|footage)|long)\b)")


def parse(text: str, project: Path | None = None) -> dict:
    t = " ".join(text.split())
    low = t.lower()
    a, assumed = dict(DEFAULTS), []

    def found(key, value):
        a[key] = value

    if re.search(r"no human is present|nobody will answer|never use askuserquestion", low):
        found("interactive", False)
    m = re.search(r"real people[^.:]*:\s*(yes|no)\b", low)
    if m:
        found("real_people", m.group(1) == "yes")
    else:
        assumed.append("real_people")
    m = re.search(r"(?:goals?|tasks?) in (\./?[\w./-]+?)(?:/\*\.json|/)?[\s(]", t)
    if m:
        found("task_source", m.group(1).rstrip("/").removeprefix("./"))
        found("mode", "port")  # goals come from the user; ids and goal text are kept verbatim
    found("evals_given", not re.search(r"\bno evals\b|write each task's evals", low))
    if re.search(r"do not run model episodes|no model episodes", low):
        found("episodes", False)
    if re.search(r"do not (?:create any repository elsewhere or )?deploy|no release|do not release", low):
        found("release", False)
    m = re.search(r"(\d{3,4})\s*x\s*(\d{3,4}) viewport|viewport[^.]*?(\d{3,4})\s*x\s*(\d{3,4})", low)
    if m:
        w, h = [int(x) for x in m.groups() if x][:2]
        found("viewport", [w, h])
    else:
        assumed.append("viewport")
    m = re.search(r"at zoom (\d+(?:\.\d+)?)", low)
    if m:
        found("zoom", float(m.group(1)) if "." in m.group(1) else int(m.group(1)))
    m = re.search(r"at most (\d+) (?:agents|subagents)", low)
    if m:
        found("concurrency", int(m.group(1)))
    else:
        assumed.append("concurrency")
    main = re.search(r"(\d{4,5}) for the main server", low)
    rng = re.search(r"(\d{4,5})\s*-\s*(\d{4,5}) for anything else", low)
    # "only loopback ports 12090 and 12001-12040 work": the single port is the main server, the range the rest
    pair = re.search(r"ports?\s+(\d{4,5})\s+and\s+(\d{4,5})\s*-\s*(\d{4,5})", low)
    if pair and not (main or rng):
        main, rng = re.match(r"(\d+)", pair.group(1)), re.match(r"(\d+)-(\d+)", f"{pair.group(2)}-{pair.group(3)}")
    if main or rng:
        found("ports", {"main": int(main.group(1)) if main else DEFAULTS["ports"]["main"],
                        "range": [int(rng.group(1)), int(rng.group(2))] if rng else DEFAULTS["ports"]["range"]})
    else:
        assumed.append("ports")
    # a stated time budget ("within 120 minutes", "you have 2 hours") is reported (stage.py, scoreboard.py), never a deadline.
    # only a budget for the build or session counts, never a recording's length ("each recording is under 3
    # minutes", "the session has 2 hours of video"); of several, the largest (a stage or step limit is a part of it)
    budgets = [float(m.group(1)) * (60 if m.group(2).startswith("h") else 1) for m in BUDGET.finditer(low)]
    if budgets:
        b = max(budgets)
        found("budget_min", int(b) if b == int(b) else b)
    m = re.search(r"recordings in (\./?[\w./-]+)", t)
    if m:
        found("recordings", m.group(1).rstrip("/.").removeprefix("./"))
    vids = list(dict.fromkeys(VIDEO.findall(t)))
    if not vids and project and (project / a["recordings"]).is_dir():
        vids = sorted(p.name for p in (project / a["recordings"]).iterdir() if VIDEO.fullmatch(p.name))
    found("videos", vids)
    m = re.search(r"write \"?state: done\"? as a line in ([\w./-]+\.md)", low)
    if m:
        name = re.search(re.escape(m.group(1)), t, re.I).group(0)
        found("done_file", name)
        found("status_file", name)
    m = re.search(r"write ([\w.-]+\.json) in this folder's root", t)
    if m:
        found("contract_file", m.group(1))
    n = None
    if a["task_source"] and project and (project / a["task_source"]).is_dir():
        n = len(list((project / a["task_source"]).glob("*.json")))
    if not n:
        m = re.search(r"the (\d+) goals", low)
        n = int(m.group(1)) if m else None
    a["n_tasks"] = n or 15
    if not n:
        assumed.append("n_tasks")
    a["assumed"] = assumed
    return a


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("request")
    ap.add_argument("--project", type=Path)
    ap.add_argument("--config", type=Path)
    a = ap.parse_args(argv)
    text = sys.stdin.read() if a.request == "-" else Path(a.request).read_text(encoding="utf-8")
    ans = parse(text, a.project)
    if a.config:
        cfg = json.loads(a.config.read_text()) if a.config.is_file() else {}
        for k, v in ans.items():
            if k != "assumed":
                cfg.setdefault(k, v)
        a.config.parent.mkdir(parents=True, exist_ok=True)
        a.config.write_text(json.dumps(cfg, indent=1) + "\n")
    print(json.dumps(ans, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
