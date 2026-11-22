#!/usr/bin/env python3
"""Write clone/VALIDATION.md: one row per check with its newest log's RESULT, the build it tested, WARN count, log
path, and what that check cannot see. No server, no browser: it reads logs only. For HEAD's commit,
verify_sharded.sh's summary (clone/evidence/verify/verify-<sha>.txt, run on a git archive of that commit) is the
record of every check it runs; other checks, or all of them without that summary, come from the newest
clone/evidence/<check>-*.log.

  python3 validation_report.py [--root DIR]

RESULT: GREEN only when every required check's newest log is GREEN and names the project HEAD as its build (a log of
another build, of no build, or of uncommitted changes does not count). check_ui_text, carry_over and fidelity are
required whenever the build is recorded (clone/frames, clone/trace/ or a config "recordings"/"videos" key); with no
clone/frames here (git-ignored, so absent from a fresh checkout) check_ui_text and carry_over are ERROR, never skipped; milestones_check (milestones.py check) once any clone/tasks/*.json has "milestones";
pytest when tests/ exists (from the verify_sharded summary only). fidelity is advisory: GREEN or WARN on HEAD passes,
and its row shows its RESULT summary (recall and SSIM medians, coverage). A sweep or a deid scan counts only from a full run
(log line `scope: full`; a verify_sharded summary without `routes: subset`); a walk_golden log with `scope: subset`
(--task, --changed) does not count. Exit 0 GREEN, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import BenchError, _git, die, find_root  # noqa: E402

# (log name, what a GREEN proves, what it cannot see)
CHECKS = [
    ("pytest", "the project's own tests/ pass (from verify_sharded.sh's summary only)", "anything the tests do not test"),
    ("check_env", "reset is deterministic and every route loads",
     "whether any screen matches the recording"),
    ("walk_golden", "every task is completable by clicks from its start; empty, navigate-only, partial and "
     "wrong answers score below 1", "whether an agent can find what the script knows; recording fidelity"),
    ("sweep", "every control in every start state responds; disabled controls cite evidence",
     "a control that changes state plausibly but wrongly; greyed icon-only controls"),
    ("check_tasks", "no task's evals credit another task's work; every value an eval compares is in the goal "
     "or on a screen before it is entered", "rubric-scored free text; whether a finding the agent must reason "
     "to (an expired date) is visible"),
    ("check_ui_text", "every UI string appears in a recording frame or clone/UNRECORDED.md; every value a frame "
     "shows in a select, filter, tab set or menu is an option there",
     "layout, colour, enabled state, other recorded text the clone is missing, values the frame sampling dropped"),
    ("deid_scan", "no personal-data term in anything that ships: files, file names, image text, the whole git history; "
     "no never-ship path (frames, raw, videos, OCR caches, the terms file) tracked or un-ignored", "quasi-identifiers and free-text names not in the list; PHI in pixels OCR cannot read "
     "(handwriting, faces, barcodes)"),
    ("carry_over", "no identifier a recording frame shows (ids, dates, phones, emails, addresses, labelled names) in "
     "anything that ships, listed or not", "values the recordings' OCR missed; rare combinations of non-identifiers"),
    ("fidelity", "every recorded screen and control target loads in the clone (advisory: WARN passes); the totals "
     "list text recall, layout offsets and SSIM against the recorded frames", "behaviour (what a control does); "
     "states no recording shows; whether a WARN pair is a real difference"),
    ("milestones_check", "every task's milestones are well formed and anchored in a reviewed recording trace",
     "whether milestones fire on the golden walk (walk_golden checks that); whether they are the task's real steps"),
]
ADVISORY = {"fidelity"}  # a WARN RESULT passes: its thresholds are not yet calibrated to RED


def newest_log(root: Path, name: str) -> Path | None:
    logs = [p for p in (root / "clone" / "evidence").glob(f"{name}-*.log")
            if re.fullmatch(rf"{re.escape(name)}-\d{{8}}T\d{{6}}Z-\d+\.log", p.name)]
    if name in ("sweep", "deid_scan"):  # a --route/--control/--task-start sweep, or a deid scan of some paths, a
        logs = [p for p in logs if "\nscope: full" in "\n" + p.read_text()]  # page or a diff, is one slice
    if name == "check_tasks":  # a --no-replays run (quick_check's) skips the replays: not the task check
        logs = [p for p in logs if "replays: skipped (--no-" not in p.read_text()]
    if name == "walk_golden":  # a --task or --changed walk is a slice (older logs name no scope)
        logs = [p for p in logs if "\nscope: subset" not in "\n" + p.read_text()]
    return max(logs, key=lambda p: (p.name.split("-")[-2], p.stat().st_mtime)) if logs else None


def read_log(path: Path) -> dict:
    lines = path.read_text().splitlines()
    result = next((l for l in reversed(lines) if l.startswith("RESULT:")), "RESULT: none (log has no RESULT line)")
    build = next((l for l in lines if l.startswith(("build: ", "WARN build: "))), "")
    sha = build[len("build: "):].split()[0] if build.startswith("build: ") else ""
    return {"result": result, "build": build, "sha": sha, "dirty": "uncommitted" in build or "+" in sha,
            "warn": sum(l.startswith("WARN ") and not l.startswith("WARN build") for l in lines)}


# verify_sharded.sh summary line prefix -> check
SHARDED = {"check_env": "check_env RESULT:", "walk_golden": "walk RESULT:", "check_tasks": "tasks RESULT:",
           "deid_scan": "deid RESULT:", "carry_over": "carry_over RESULT:"}


def sharded(root: Path, head: str) -> tuple[Path, dict[str, str], str] | None:
    """({check: RESULT line}, the summary's own final RESULT) from verify_sharded.sh's summary for HEAD. Its name
    carries `git rev-parse --short=7`, which grows past 7 characters when a prefix is ambiguous."""
    hits = [p for p in (root / "clone" / "evidence" / "verify").glob("verify-*.txt")
            if (sha := p.stem[len("verify-"):]) and len(sha) >= 7 and head.startswith(sha)] if head else []
    if not hits:
        return None
    path = max(hits, key=lambda p: p.stat().st_mtime)
    lines = path.read_text().splitlines()
    out = {n: "RESULT:" + l[len(pre):] for n, pre in SHARDED.items() for l in lines if l.startswith(pre)}
    sw = next((l for l in lines if l.startswith("sweeps GREEN: ")), "")
    m = re.fullmatch(r"sweeps GREEN: (\d+) / (\d+)", sw.strip())
    if m and not any(l.startswith("routes: subset") for l in lines):  # a --routes run is not the build's sweep
        ok = m.group(1) == m.group(2)
        out["sweep"] = f"RESULT: {'GREEN' if ok else 'RED'} — {sw[len('sweeps GREEN: '):]} routes GREEN"
    py = next((l for l in lines if l.startswith("pytest: ")), "")
    if py:
        # "skipped (no tests/)" is GREEN; "skipped (--pytest-workers 0)" ran no tests, so it is not (required only
        # when tests/ exists)
        out["pytest"] = ("RESULT: GREEN — " if py.startswith(("pytest: exit 0", "pytest: skipped (no tests/)"))
                         else "RESULT: RED — ") + py
    final = next((l for l in reversed(lines) if l.startswith("RESULT:")), "")
    return path, out, final


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path)
    a = ap.parse_args()
    try:
        root = find_root(a.root)
    except BenchError as e:
        die(str(e))
    head = _git(root, "rev-parse", "HEAD") if _git(root, "ls-files", "--", "clone/config.json") else ""
    frame_checks = {"check_ui_text", "carry_over", "fidelity"}  # all read the local recording frames
    with_ms = any("milestones" in json.loads(p.read_text()) for p in (root / "clone" / "tasks").glob("*.json"))
    try:
        cfg = json.loads((root / "clone" / "config.json").read_text())
    except (OSError, ValueError):
        cfg = {}
    has_frames = (root / "clone" / "frames").is_dir()
    trace = root / "clone" / "trace"
    recorded = has_frames or (trace.is_dir() and any(trace.iterdir())) or bool(cfg.get("recordings") or cfg.get("videos"))
    required = {n for n, *_ in CHECKS} - (set() if recorded else frame_checks) \
        - (set() if (root / "tests").is_dir() else {"pytest"}) - (set() if with_ms else {"milestones_check"})
    rows, problems = [], []
    if recorded and not has_frames:
        problems += [f"{n}: ERROR — no clone/frames in this checkout (git-ignored): run it where the recording "
                     "frames are (or verify_sharded with --frames-dir); a recorded build never skips it"
                     for n in ("check_ui_text", "carry_over")]
    summary, from_ci, final = sharded(root, head) or (None, {}, "")
    if final and not final.startswith("RESULT: GREEN"):
        problems.append(f"verify_sharded: {final[:160]}")
    for name, proves, blind in CHECKS:
        if name in from_ci:
            status = from_ci[name].split(" — ")[0].removeprefix("RESULT: ")
            if name in required and status != "GREEN":
                problems.append(f"{name}: {from_ci[name][:160]}")
            rows.append((name, status, head[:12], "-", str(summary.relative_to(root)), proves, blind))
            continue
        path = None if name == "pytest" else newest_log(root, name)
        if path is None:
            rows.append((name, "not run", "", "", "", proves, blind))
            if name in required:
                problems.append(f"{name}: not run")
            continue
        r = read_log(path)
        status = r["result"].split(" — ")[0].removeprefix("RESULT: ")
        if not r["sha"]:
            build, why = "none", "names no build"
        elif r["dirty"]:
            build, why = r["sha"], "tested uncommitted changes"
        elif head and not head.startswith(r["sha"].split("+")[0]):
            build, why = r["sha"], f"tested {r['sha']}, not HEAD {head[:12]}"
        else:
            build, why = r["sha"], ""
        if name in required:
            if status not in ({"GREEN", "WARN"} if name in ADVISORY else {"GREEN"}):
                problems.append(f"{name}: {r['result'][:160]}")
            elif why:
                problems.append(f"{name}: {status} but {why}")
        if name in ADVISORY and " — " in r["result"]:  # its one-line summary (medians, coverage)
            status = r["result"].removeprefix("RESULT: ")
        rows.append((name, status, build, str(r["warn"]), str(path.relative_to(root)), proves, blind))

    verdict = (f"GREEN — every required check is GREEN on {head[:12] or 'this tree'}" if not problems
               else f"RED — {len(problems)} problem(s); first: {problems[0]}")
    md = [f"# Validation of {head[:12] or 'this tree (not a git checkout)'}", "",
          "Generated by verify-benchmark/scripts/validation_report.py from the newest log of each check. "
          "Rerun it after any check; do not edit by hand.", "",
          "| Check | Result | Build | WARN | Log | A GREEN proves | Cannot see |", "|---|---|---|---|---|---|---|"]
    md += ["| " + " | ".join(c.replace("|", "\\|") for c in row) + " |" for row in rows]
    md += ["", f"RESULT: {verdict}"] + [f"- {p}" for p in problems]
    (root / "clone" / "VALIDATION.md").write_text("\n".join(md) + "\n")
    for p in problems:
        print(f"RED {p}")
    print(f"RESULT: {verdict}")
    print("wrote clone/VALIDATION.md")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
