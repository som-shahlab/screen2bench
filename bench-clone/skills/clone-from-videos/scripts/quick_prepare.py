#!/usr/bin/env python3
"""quick_prepare.py PROJECT REQUEST.txt: everything before the build in ONE command, no model turns.

Run it in the foreground with the Bash timeout at 600000 (prep takes a few minutes); its last lines say what to Read next. It does, in order:
  1. intake: answers from the request (prompt_intake.py), config + .gitignore + git hooks (intake.py),
     the remaining answers merged into clone/config.json;
  2. prep (prep.sh): frames, OCR, per-screen packets and the record terms (clone/private/record_terms.json);
  3. extra rows for list rows the recordings do not show (extra_rows.py -> clone/private/spare_people.json), added
     after the recorded rows;
  4. the task goals exactly as given -> clone/private/goals.json, the only goal text the brief shows; with no task
     files, one stub per workflow recording (its whole flow through its final step, unsplit) and up to 3 tour lookups
     instead;
  5. scaffold (template, contract, replay tools) and its commit;
  6. the brief and the key-frame tiles (brief.py);
  7. per-screen ceilings from the recording alone (ceilings.py -> clone/private/ceilings.json): how alike two
     recorded frames of one screen are, which sets the scoreboard's look and text targets.
Every step is idempotent: re-running it after a failure redoes only what is missing. Exit 0, or the failing step's
exit code with its log path.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
V = PLUGIN / "skills" / "validate-benchmark" / "scripts"
PREP = PLUGIN / "skills" / "trace-recordings" / "scripts" / "prep.sh"
XROWS = PLUGIN / "skills" / "build-environment" / "scripts" / "extra_rows.py"


def run(step: str, cmd: list[str], root: Path, log: Path | None = None) -> str:
    r = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
    out = r.stdout + r.stderr
    if log:
        log.write_text(out)
    if r.returncode != 0:
        print(f"quick_prepare: {step} FAILED (exit {r.returncode})" + (f"; log {log}" if log else ""))
        print("\n".join(out.strip().splitlines()[-15:]))
        sys.exit(r.returncode or 1)
    return out


def git_dirty(root: Path, paths: list[str]) -> bool:
    r = subprocess.run(["git", "status", "--porcelain", "--", *paths], cwd=root, capture_output=True, text=True)
    return bool(r.stdout.strip())


def write_goals(root: Path) -> tuple[dict, bool]:
    """clone/private/goals.json: each given task's goal exactly as given; with no task files, one stub per workflow
    recording (its whole flow through its final step, unsplit) and up to 3 tour lookups, from the recordings' step
    transcripts (an earlier version left goals.json empty, so the brief's Tasks section was blank and nothing tied a
    recorded workflow to one task). Returns (goals, tasks were given)."""
    sys.path.insert(0, str(HERE))
    from brief import goal_stubs, tasks_of  # noqa: E402
    given = tasks_of(root, json.loads((root / "clone" / "config.json").read_text()))
    goals = {t["id"]: t["goal"] for t in given} if given else dict(goal_stubs(root))
    (root / "clone" / "private" / "goals.json").write_text(json.dumps(goals, indent=1) + "\n")
    return goals, bool(given)


def write_ceilings(root: Path, py: str = sys.executable) -> str:
    """Step 7: clone/private/ceilings.json (ceilings.py) and its one line. A failure never fails prep: the scoreboard
    then uses its default targets."""
    priv = root / "clone" / "private"
    r = subprocess.run([py, str(HERE / "ceilings.py"), str(root)], cwd=root, capture_output=True, text=True)
    (priv / "ceilings.log").write_text(r.stdout + r.stderr)
    return (r.stdout.strip() if r.returncode == 0 else
            f"ceilings: not written (exit {r.returncode}; log clone/private/ceilings.log): the default targets apply")


def has_videos(folder: Path) -> bool:
    """The folder holds a video prep reads (prep.VIDEO_EXT): the same test prep makes before it starts."""
    sys.path.insert(0, str(PREP.parent))
    from prep import VIDEO_EXT  # noqa: PLC0415
    return folder.is_dir() and any(p.is_file() and p.suffix.lower() in VIDEO_EXT for p in folder.iterdir())


def find_project(start: Path, rec: str, depth: int = 3) -> Path | None:
    """The first folder at or below `start` (breadth first, at most `depth` levels, hidden folders skipped) whose
    `rec` subfolder holds videos."""
    level = [start]
    for _ in range(depth + 1):
        for d in level:
            if has_videos(d / rec):
                return d
        level = [c for d in level for c in sorted(d.iterdir()) if c.is_dir() and not c.name.startswith(".")
                 and c.name not in ("node_modules", "clone", rec)] if level else []
    return None


def wrong_project(root: Path, req: Path, rec: str) -> int:
    """No recordings in the project folder: print the right command and exit 2 with nothing written."""
    cwd = Path.cwd()
    found = find_project(cwd, rec)
    where = ("." if found == cwd else str(found.relative_to(cwd))) if found is not None else None
    try:
        rq = str(req.relative_to(found if found is not None else cwd)) if found is not None else str(req)
    except ValueError:
        rq = str(req)
    print(f"quick_prepare: {root} holds no recordings ({rec}/ with a video prep reads); nothing was written. "
          + (f"The recordings are in {(found / rec)}: run `python3 {Path(__file__).resolve()} {where} {rq}` from "
             f"{cwd}." if where is not None else
             f"Pass the project folder that holds {rec}/ (`.` when you are in it)."))
    return 2


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    root, req = Path(argv[0]).resolve(), Path(argv[1]).resolve()
    priv = root / "clone" / "private"
    py = sys.executable

    # 0. the project folder holds the recordings (prep's test), or nothing is written: a wrong folder argument once made
    # intake commit into a nested folder before prep failed, and that stray commit held the gate RED
    if not root.is_dir():
        return wrong_project(root, req, "recordings")
    a = json.loads(run("prompt_intake", [py, str(HERE / "prompt_intake.py"), str(req), "--project", str(root)], root))
    packets = priv / "packets"
    if not (packets.is_dir() and any(packets.iterdir())) and not has_videos(root / str(a.get("recordings") or "recordings")):
        return wrong_project(root, req, str(a.get("recordings") or "recordings"))
    priv.mkdir(parents=True, exist_ok=True)

    # 1. intake
    if not (root / "clone" / "config.json").is_file() or not (root / ".git").is_dir():
        ports = a.get("ports") or {}
        cmd = [py, str(HERE / "intake.py"), "--project", str(root), "--mode", a.get("mode") or "create",
               "--viewport", "x".join(str(v) for v in a.get("viewport") or [1280, 720]), "--zoom", str(a.get("zoom", 1)),
               "--concurrency", str(a.get("concurrency", 8)), "--base-url", f"http://127.0.0.1:{ports.get('main', 3100)}"]
        if a.get("task_source"):
            cmd += ["--task-source", a["task_source"]]
        run("intake", cmd, root, priv / "intake.log")
    run("prompt_intake --config", [py, str(HERE / "prompt_intake.py"), str(req), "--project", str(root),
                                   "--config", "clone/config.json"], root)
    print(f"intake: done (mode {a.get('mode')}, ports {a.get('ports')}, "
          f"{a.get('n_tasks')} tasks; assumed: {', '.join(a.get('assumed') or []) or 'none'})")

    # 2. prep
    if not (packets / "index.json").is_file() or not packets.is_dir() or not any(packets.iterdir()):
        rec = root / str(a.get("recordings") or "recordings")
        run("prep", ["bash", str(PREP), "--recordings", str(rec), "--clone", str(root / "clone")], root, priv / "prep.log")
    print(f"prep: {sum(1 for p in packets.iterdir() if p.is_dir())} screens")

    # 3. extra rows (written once; rows after the recorded rows, never in place of one)
    spare = priv / "spare_people.json"
    if (priv / "record_terms.json").is_file() and not spare.is_file():
        run("extra rows", [py, str(XROWS), str(root)], root, priv / "extra_rows.log")
    if spare.is_file():
        print(f"extra rows: {len(json.loads(spare.read_text()))} people -> clone/private/spare_people.json "
              "(rows after the recorded rows)")

    # 4. goals as given (the brief shows these)
    goals, given = write_goals(root)
    print(f"goals: {len(goals)} {'as given' if given else 'stubs from the recordings (no task files)'} -> "
          "clone/private/goals.json")

    # 5. scaffold + commit
    sc = run("scaffold", [py, str(HERE / "scaffold.py"), str(root)], root)
    contract = str(json.loads((root / "clone" / "config.json").read_text()).get("contract_file") or "CONTRACT.json")
    # every scaffold path, not only what this run wrote: a re-run after a failed commit must still commit them
    # the tasks LINK (scaffold's tasks -> clone/tasks) is committed so the benchmark reads its tasks; a given tasks/ folder holds the
    # request's raw task files and never enters history
    paths = [p for p in ("server.py", "app", "actions", "tools", contract, "clone/config.json") if (root / p).exists()]
    paths += ["tasks"] if (root / "tasks").is_symlink() else []
    pending = git_dirty(root, paths)
    if pending:
        run("scaffold commit", ["bash", str(V / "commit_units.sh"), "scaffold", *paths], root, priv / "scaffold_commit.log")
    print(sc.splitlines()[0])

    # 6. brief + tiles
    brief_out = run("brief", [py, str(HERE / "brief.py"), str(root)], root).strip()

    # 7. ceilings: the targets come from the recording, never from a grade
    print(write_ceilings(root, py))
    print(brief_out)   # the brief's lines, then the opening card: what to Read next and the run rules
    try:  # the card the build acts on first (hooks/opening.py has the why)
        sys.path.insert(0, str(HERE.parents[2] / "hooks"))
        import opening
        card = opening.card_lines(root, full=True)
        if card:
            print("\n" + "\n".join(card))
    except Exception as e:  # noqa: BLE001
        print(f"quick_prepare: opening card skipped: {type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
