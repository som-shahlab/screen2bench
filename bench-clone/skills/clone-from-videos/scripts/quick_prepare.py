#!/usr/bin/env python3
"""quick_prepare.py PROJECT REQUEST.txt: everything before the build in ONE command, no model turns.

Run it in the foreground with the Bash timeout at 600000 (prep takes a few minutes); its last lines say what to Read next. It does, in order:
  1. intake: answers from the request (prompt_intake.py), config + .gitignore + personal-data hooks (intake.py),
     the remaining answers merged into clone/config.json;
  2. prep (prep.sh): frames, OCR, per-screen packets, the personal-data draft and its records;
  3. the personal-data file from the draft: comment lines and terms made only of ordinary words or street words
     dropped (they block honest commits), unless the draft records name that term as a person;
  4. surrogates for every drafted record (surrogates.py map -> clone/private/surrogate_records.json and the alias map);
  5. the task goals with every real value replaced (scrub.py: surrogates, recorded dates moved by the project
     offset) -> clone/private/goals.json, the only goal text the brief shows; with no task files, one stub per
     workflow recording (its whole flow through its final step, unsplit) and up to 3 tour lookups instead;
  6. scaffold (template, contract, replay tools) and its commit;
  7. the brief and the key-frame tiles (brief.py);
  8. per-screen ceilings from the recording alone (ceilings.py -> clone/private/ceilings.json): how alike two
     recorded frames of one screen are, which sets the scoreboard's look and text targets.
Every step is idempotent: re-running it after a failure redoes only what is missing. Exit 0, or the failing step's
exit code with its log path. Never prints a personal-data value (counts only).
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
V = PLUGIN / "skills" / "verify-benchmark" / "scripts"
PREP = PLUGIN / "skills" / "trace-recordings" / "scripts" / "prep.sh"
SURR = PLUGIN / "skills" / "build-environment" / "scripts" / "surrogates.py"
TOKEN = re.compile(r"[a-z0-9]+", re.I)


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


def fold_intake_config(root: Path, py: str, priv: Path) -> None:
    """The intake commit holds the config as intake wrote it, before the recordings' dates were known, and its default
    clock can equal a date they show: history then keeps a recorded date the build cannot remove without rewriting
    history. While the history is that commit alone, or intake commits only (a stray intake run, then the one in the
    right folder: kept apart, they held the privacy gate RED for a whole build), fold them into one commit, then
    scrub the config and fold it in."""
    subjects = subprocess.run(["git", "log", "--format=%s", "HEAD"], cwd=root, capture_output=True,
                              text=True).stdout.splitlines()
    if not subjects or not (root / "clone" / "config.json").is_file():
        return
    if len(subjects) > 1:
        from intake import COMMIT_MSG  # noqa: PLC0415 - intake's exact message: never a user's "intake ..." commit
        if not all(x == COMMIT_MSG for x in subjects):
            return
        from intake import git_ident  # noqa: PLC0415
        ident = git_ident(root)
        first = subprocess.run(["git", "rev-list", "--max-parents=0", "HEAD"], cwd=root, capture_output=True,
                               text=True).stdout.split()[0]
        msg = subprocess.run(["git", "log", "-1", "--format=%B", first], cwd=root, capture_output=True, text=True).stdout
        r = subprocess.run(["git", *ident, "commit-tree", "HEAD^{tree}", "-m", msg.strip()], cwd=root,
                           capture_output=True, text=True)
        if r.returncode != 0 or not r.stdout.strip():
            print(f"quick_prepare: intake commits not folded ({r.stderr.strip()[-200:]})")
            return
        run("fold intake commits", ["git", "reset", "-q", "--soft", r.stdout.strip()], root)
    run("scrub config", [py, str(HERE / "scrub.py"), str(root), str(root / "clone" / "config.json")], root,
        priv / "scrub_config.log")
    if git_dirty(root, ["clone/config.json"]):
        from intake import git_ident  # noqa: PLC0415
        ident = git_ident(root)
        run("amend intake", ["git", *ident, "commit", "-q", "--amend", "--no-edit", "--only", "--",
                             "clone/config.json"], root, priv / "amend_intake.log")


def personal_data(draft: Path, records: Path) -> tuple[list[str], int]:
    """Draft terms minus comments and terms that are only ordinary or street words (unless a record names them, or
    the draft lists them as an organisation or the software's own name: payers and an EHR product named with everyday
    words occur), minus weak terms (carry_over.weak_term: one label or everyday word, or a 3-letter non-ID)."""
    sys.path.insert(0, str(V))
    from carry_over import label_term, weak_term  # noqa: E402
    from deid_scan import KNOWN_WORDS, STREET_WORDS  # noqa: E402
    named = set()
    try:
        for rec in json.loads(records.read_text()):
            for k in ("name", "first", "last", "provider", "staff"):
                v = rec.get(k)
                for s in (v if isinstance(v, list) else [v]):
                    if isinstance(s, str):
                        named |= {t.lower() for t in TOKEN.findall(s)}
    except (OSError, ValueError):
        pass
    persons = set(named)  # words a record names as a person: never dropped as weak (a surname Lee, Ng or Price)
    vendors: set[str] = set()
    try:
        cats = json.loads((draft.parent / "pd_draft.json").read_text())
        named |= {t.lower() for term, e in cats.items() if isinstance(e, dict)
                  and e.get("category") in ("organisations", "vendors and products") for t in TOKEN.findall(term)}
        vendors = {term.lower() for term, e in cats.items() if isinstance(e, dict)
                   and e.get("category") == "vendors and products"}
    except (OSError, ValueError):
        pass
    keep, dropped = [], 0
    for line in draft.read_text(errors="replace").splitlines():
        term = line.strip()
        if not term or term.startswith("#"):
            continue
        toks = [t.lower() for t in TOKEN.findall(term)]
        # a lone everyday or label word, or a 3-letter non-ID fragment, alone matches ordinary text (it blocked
        # commits, and the models deleted terms to pass); a full name holding it is kept
        person = bool(toks) and all(t in persons for t in toks) and not label_term(term)
        if not person and (weak_term(term, everyday_ok=term.lower() in vendors) or
                           toks and all((t in KNOWN_WORDS or t in STREET_WORDS) and t not in named for t in toks)):
            dropped += 1
            continue
        keep.append(term)
    return keep, dropped


def write_goals(root: Path) -> tuple[dict, bool, int]:
    """clone/private/goals.json: each given task's goal with every real value replaced; with no task files, one stub
    per workflow recording (its whole flow through its final step, unsplit) and up to 3 tour lookups, from the
    recordings' step transcripts (an earlier version left goals.json empty, so the brief's Tasks section was blank and nothing tied
    a recorded workflow to one task). Returns (goals, tasks were given, the date offset)."""
    sys.path.insert(0, str(HERE))
    from brief import goal_stubs, tasks_of  # noqa: E402
    from scrub import scrubber  # noqa: E402
    scrub = scrubber(root)
    given = tasks_of(root, json.loads((root / "clone" / "config.json").read_text()))
    goals = {t["id"]: scrub(t["goal"])[0] for t in given} if given else \
        {k: scrub(g)[0] for k, g in goal_stubs(root).items()}
    (root / "clone" / "private" / "goals.json").write_text(json.dumps(goals, indent=1) + "\n")
    return goals, bool(given), scrub.days


def write_ceilings(root: Path, py: str = sys.executable) -> str:
    """Step 8: clone/private/ceilings.json (ceilings.py) and its one line. A failure never fails prep: the scoreboard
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
    # intake commit into a nested folder before prep failed, and that stray commit held the privacy gate RED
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
               "--real-people", "true" if a.get("real_people", True) else "false",
               "--viewport", "x".join(str(v) for v in a.get("viewport") or [1280, 720]), "--zoom", str(a.get("zoom", 1)),
               "--concurrency", str(a.get("concurrency", 8)), "--base-url", f"http://127.0.0.1:{ports.get('main', 3100)}"]
        if a.get("task_source"):
            cmd += ["--task-source", a["task_source"]]
        run("intake", cmd, root, priv / "intake.log")
    run("prompt_intake --config", [py, str(HERE / "prompt_intake.py"), str(req), "--project", str(root),
                                   "--config", "clone/config.json"], root)
    print(f"intake: done (mode {a.get('mode')}, real people {a.get('real_people')}, ports {a.get('ports')}, "
          f"{a.get('n_tasks')} tasks; assumed: {', '.join(a.get('assumed') or []) or 'none'})")

    # 2. prep
    if not (priv / "pd_draft.txt").is_file() or not packets.is_dir() or not any(packets.iterdir()):
        rec = root / str(a.get("recordings") or "recordings")
        run("prep", ["bash", str(PREP), "--recordings", str(rec), "--clone", str(root / "clone")], root, priv / "prep.log")
    print(f"prep: {sum(1 for p in packets.iterdir() if p.is_dir())} screens")

    # 3. personal-data file (never overwritten once it exists: a reviewed file is kept)
    cfg = json.loads((root / "clone" / "config.json").read_text())
    pd_file = root / str(cfg.get("personal_data_file") or "clone/personal_data.txt")
    terms = [ln for ln in (pd_file.read_text().splitlines() if pd_file.is_file() else []) if ln.strip() and not ln.startswith("#")]
    if a.get("real_people", True) and not terms:  # intake leaves a comment-only placeholder
        keep, dropped = personal_data(priv / "pd_draft.txt", priv / "pd_draft_records.json")
        pd_file.write_text("\n".join(keep) + "\n")
        print(f"personal data: {len(keep)} terms ({dropped} ordinary-word terms dropped) -> {pd_file.relative_to(root)}")

    # 4. surrogates
    recs, out = priv / "pd_draft_records.json", priv / "surrogate_records.json"
    if recs.is_file() and not out.is_file():
        run("surrogates", [py, str(SURR), "map", str(recs), str(out)], root, priv / "surrogates.log")
    if out.is_file():
        print(f"surrogates: {len(json.loads(out.read_text()))} records -> clone/private/surrogate_records.json "
              f"(alias map clone/private/surrogates-surrogate_records.json: real -> surrogate)")

    # 5. goals with surrogates (the brief shows these, so the clone never starts from a real value)
    goals, given, days = write_goals(root)
    print(f"goals: {len(goals)} {'with surrogates' if given else 'stubs from the recordings (no task files)'} -> "
          f"clone/private/goals.json (recorded dates {days:+d} days)")

    # 6. scaffold + commit
    fold_intake_config(root, py, priv)
    sc = run("scaffold", [py, str(HERE / "scaffold.py"), str(root)], root)
    contract = str(json.loads((root / "clone" / "config.json").read_text()).get("contract_file") or "CONTRACT.json")
    # every scaffold path, not only what this run wrote: a re-run after a failed commit must still commit them
    # the tasks LINK (scaffold's tasks -> clone/tasks) is committed so the benchmark reads its tasks; a given tasks/ folder holds the
    # request's raw task files (values before surrogates) and never enters history
    paths = [p for p in ("server.py", "app", "actions", "tools", contract, "clone/config.json") if (root / p).exists()]
    paths += ["tasks"] if (root / "tasks").is_symlink() else []
    pending = git_dirty(root, paths)
    if pending:
        run("scaffold commit", ["bash", str(V / "commit_units.sh"), "scaffold", *paths], root, priv / "scaffold_commit.log")
    print(sc.splitlines()[0])

    # 7. brief + tiles
    brief_out = run("brief", [py, str(HERE / "brief.py"), str(root)], root).strip()

    # 8. ceilings: the targets come from the recording, never from a grade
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
