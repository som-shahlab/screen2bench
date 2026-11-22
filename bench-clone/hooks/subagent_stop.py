#!/usr/bin/env python3
"""SubagentStop hook: a build unit keeps building while screen types of its own group have no code.

A fan-out builder that ends its turn with "partial" and questions leaves its types unbuilt, and nothing re-spawns them.
The unit is named by its brief's first line (fanout.brief: `bench-clone unit: <unit>`), read from the subagent's
transcript. A build unit (build-<g>; never fix, task, repair, privacy or a verifier) is held while a type of its group
(clone/private/fanout/groups.json) has no code (no `// Tnn` marker and no reach verdict "built"; a type with code the
walk finds thin or unreached is only named) and the run has room (build_hold.room_state).
Bounds: HOLD_CAP holds per unit, and no hold again when the unit made no `unit:<unit>` commit since the previous one
(a stuck unit is let go).
The shell unit (`build-shell`) is held instead while the seed check or the privacy scans (deid_scan, carry_over) are RED
on the files its commits wrote, HOLD_CAP times at most and never again without a new commit; each stop it is let go at
is recorded (holds.json `shell_unit`: green, red, none = no commit, with the claim's stamp), and fanout.py hands the
shell to the lead after two failures (a claim that ended with no outcome recorded counts as one). A fix unit (`fix-<g>`) whose last commit touched app/ after the newest task check covering the tasks its
screens serve gets ONE hold per fix round: run that check on its own server and report the RED lines verbatim.
Outside a clone project, for any other subagent, and on any error the stop goes through silently.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "skills" / "clone-from-videos" / "scripts"))

UNIT_LINE = re.compile(r"bench-clone unit: ([A-Za-z0-9_.-]+)")
UNIT_NAME = re.compile(r"[A-Za-z0-9_]+(?:[.-][A-Za-z0-9_]+)*")   # a whole unit name, never a `build-<g>` placeholder
BUILD_UNIT = re.compile(r"build-[A-Za-z0-9_]+")
FIX_UNIT = re.compile(r"fix-[A-Za-z0-9_]+")
TASK_UNIT = re.compile(r"task-[A-Za-z0-9_.-]+")   # fanout --task-units: task-<k> and repair units task-<stem>
CRITIC_UNIT = "taskcritic"                        # fanout --task-critic
VERIFY_UNIT = "verify-tasks"                      # fanout --tasks: build_hold reads its report before DONE
TAIL_BYTES = 2_000_000
REPORT_LINES = 60
HOLD_CAP = 3
SHELL_BUDGET_S = 14.0   # the stop hook has 20 s (hooks.json); the shell's checks run in parallel within this
SHELL_SHOW = 6
SHOW = 8
MAX_CHARS = 2000
READ_CAP = 4_000_000   # the brief is read in the first turns; never read a huge transcript whole


def unit_name(transcript: str) -> str:
    """The unit the subagent's brief names on its first line, '' for a subagent without one: the first valid unit
    line decides (a placeholder such as a README's `build-<g>` before it is skipped)."""
    with open(transcript, encoding="utf-8", errors="replace") as fh:
        text = fh.read(READ_CAP)
    m = next((m for m in UNIT_LINE.finditer(text)
              if UNIT_NAME.fullmatch(m.group(1)) and text[m.end():m.end() + 1] != "<"), None)
    return m.group(1) if m else ""


def unit_of(transcript: str) -> str:
    """The build unit (build-<g>, build-shell) the subagent's brief names, '' for any other subagent."""
    u = unit_name(transcript)
    return u if BUILD_UNIT.fullmatch(u) else ""


def last_commit(root: Path, unit: str) -> str:
    import stage
    return stage._git(root, "log", "-1", "--format=%H", f"--grep=^unit:{unit}$") or ""


def release_claim(root: Path, unit: str) -> None:
    """End the unit's claim as commit_units.sh --final does, so the group's fix unit can claim its files at once."""
    import stage
    common = stage._git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    c = Path(common) / "bench-units" / "claims" / unit
    if common and c.is_file():
        c.replace(c.with_name(f".released-{unit}"))


def final_message(transcript: str) -> str:
    """The subagent's last assistant text in its transcript ('' when none): read from the tail only."""
    try:
        with open(transcript, "rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - TAIL_BYTES))
            raw = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    last = ""
    for ln in raw.splitlines():
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        m = e.get("message") if isinstance(e, dict) and e.get("type") == "assistant" else None
        c = m.get("content") if isinstance(m, dict) else None
        if isinstance(c, str) and c.strip():
            last = c
        elif isinstance(c, list):
            t = "\n".join(x.get("text") or "" for x in c if isinstance(x, dict) and x.get("type") == "text").strip()
            last = t or last
    return last


def report_path(root: Path, unit: str) -> Path:
    """The file a task unit or the task critic must leave: hooks read it (worklist.unit_ran, task_critic_due)."""
    if unit == CRITIC_UNIT:
        return root / "clone" / "private" / "review" / "tasks.critic.md"
    return root / "clone" / "notes" / "reports" / f"{unit}.md"


def save_report(root: Path, unit: str, transcript: str) -> None:
    """A unit (task unit, task critic, task verifier, or any fanout unit via save_unit_report) that stops without writing its report (or leaves only one older than its brief)
    gets its final message saved there. Units declined the file as a "report .md" their system prompt forbids
    (c13: 6 units in 3 builds), so the work list never saw them return and spawned the workflow's unit again and again.
    The unit has ended, so its claim ends too."""
    rep = report_path(root, unit)
    brief = root / "clone" / "private" / "fanout" / ("task-critic.md" if unit == CRITIC_UNIT else f"{unit}.md")
    try:
        stale = not rep.is_file() or (brief.is_file() and rep.stat().st_mtime < brief.stat().st_mtime)
    except OSError:
        stale = True
    if stale and (msg := final_message(transcript)):
        rep.parent.mkdir(parents=True, exist_ok=True)
        rep.write_text("(the unit's final message, saved by the SubagentStop hook: the unit wrote no report)\n"
                       + "\n".join(msg.splitlines()[:REPORT_LINES]) + "\n")
    if TASK_UNIT.fullmatch(unit):
        release_claim(root, unit)


FLOW_UNIT = re.compile(r"task-(\d+)")   # a workflow's task unit (fanout --task-units), never a repair unit task-<stem>
THIN_FIX = ("A later flow task does the recorded work on another record whose screen facts lead to the recorded "
            "result; a novel task does other real work on the recorded screens (standard item 1). Where no seeded record leads to the recorded result, that record is missing, and the only ask the lead sees is a line in "
            "your report: `seed: <list> {the exact row as JSON, in the shape of that list's rows}`, one line per record "
            "(at most 3). A question such as \"tell me if you want that row drafted\" or `seed: none` reaches no one, "
            "and the workflow closes with its anchor alone. Now: write the further task where a seeded row already "
            "leads there, else write those `seed:` lines in clone/notes/reports/{unit}.md; then return. This hold comes "
            "once.")


def thin_reason(root: Path, unit: str, transcript: str) -> str:
    """A workflow's task unit that stops with its workflow at one task or none and no `seed:` ask, in its report
    (newer than its brief) or its final message, is held ONCE per brief while the run has room. c14 (0.52.5): a PA
    unit found no seeded record for a further task and asked "tell me if you want that row drafted" with
    `seed: none`, so the lead saw no ask and the workflow shipped one task (T2). ''."""
    import build_hold
    import holds
    import worklist
    k = int(FLOW_UNIT.fullmatch(unit).group(1)) - 1
    n = worklist.flow_task_count(root, k)
    if n > 1:
        return ""
    brief = root / "clone" / "private" / "fanout" / f"{unit}.md"
    if not brief.is_file():   # only a unit fanout briefed (its brief stamps the once-per-brief hold)
        return ""
    rep = report_path(root, unit)
    try:
        bt = brief.stat().st_mtime
        text = rep.read_text(errors="replace") if rep.is_file() and rep.stat().st_mtime >= bt else ""
    except OSError:
        text = ""
    if worklist.SEED_ASK.search(text + "\n" + final_message(transcript)):
        return ""
    if build_hold.room_state(root)[1]:
        return ""
    key = f"thin_unit:{unit}:{bt:.0f}"
    if holds.count(root, key):
        return ""
    holds.bump(root, key)
    return (f"bench-clone: workflow {k + 1} has {n} task(s) and your report asks for no record. "
            + THIN_FIX.replace("{unit}", unit))[:MAX_CHARS]


def save_unit_report(data: dict) -> None:
    """Any other fanout unit (build, fix, shell, privacy, repair: a brief clone/private/fanout/<unit>.md) that stops
    for good without its report gets its final message saved there too: c14 (0.52.5) builder units declined the file
    as a "report .md" just as the task units had (B19), and a retried unit and the lead read it. Runs only when no
    hold blocks the stop, so a held unit is never given a report it has not finished."""
    from session_context import clone_root
    root = clone_root(data.get("cwd") or "")
    tp = data.get("agent_transcript_path") or ""
    if root is None or not isinstance(tp, str) or not tp:
        return
    unit = unit_name(tp)
    if (unit and unit not in (CRITIC_UNIT, VERIFY_UNIT) and not TASK_UNIT.fullmatch(unit)
            and (root / "clone" / "private" / "fanout" / f"{unit}.md").is_file()):
        save_report(root, unit, tp)


def reason(data: dict) -> str:
    from session_context import clone_root
    import build_hold
    import holds
    root = clone_root(data.get("cwd") or "")
    tp = data.get("agent_transcript_path") or ""   # transcript_path is the parent session's, never the subagent's
    if root is None or not isinstance(tp, str) or not tp:
        return ""
    unit = unit_name(tp)
    import fanout
    if unit and unit != fanout.SHELL_UNIT and (pool := pool_reason(root, unit)):
        return pool
    if FLOW_UNIT.fullmatch(unit) and (thin := thin_reason(root, unit, tp)):
        return thin
    if unit in (CRITIC_UNIT, VERIFY_UNIT) or TASK_UNIT.fullmatch(unit):
        save_report(root, unit, tp)
        return ""
    if FIX_UNIT.fullmatch(unit):
        return fix_reason(root, unit)
    if not BUILD_UNIT.fullmatch(unit):
        return ""
    import fanout
    if unit == fanout.SHELL_UNIT:
        return shell_reason(root, unit)
    g = unit.split("-", 1)[1]
    groups = json.loads((root / "clone" / "private" / "fanout" / "groups.json").read_text())
    types = [t for t in groups.get(g) or [] if isinstance(t, str)]
    status, marks = holds.type_status(root, types), holds.markers(root)
    # held only on types with NO code (no `// Tnn` marker, the scoreboard's "no code" split); a type with code the walk
    # finds thin or unreached is named apart, never held on
    left = [t for t in types if t not in marks and status.get(t) != "built"]
    thin = [t for t in types if t in marks and status.get(t) == "unbuilt"]
    room, _ = build_hold.room_state(root)
    if not left or not room:
        return ""
    key, sha = f"unit_hold:{unit}", last_commit(root, unit)
    prev = holds.get(root, key)
    prev = prev if isinstance(prev, dict) else {}
    n = int(prev.get("n") or 0)
    if n >= HOLD_CAP or (n and prev.get("sha") == sha):   # capped, or no commit since the last hold: let go
        release_claim(root, unit)   # its last commit may not be --final; the claim would block the fix unit
        return ""
    holds.update(root, key, lambda _: {"n": n + 1, "sha": sha})
    more = f" and {len(left) - SHOW} more" if len(left) > SHOW else ""
    also = (f" {len(thin)} more have code but show too little or are not reached ({', '.join(thin[:SHOW])}"
            f"{', ...' if len(thin) > SHOW else ''}): finish them after these, if this hold leaves time." if thin else "")
    V = HERE.parent / "skills" / "verify-benchmark" / "scripts"
    files = f"{root}/app/screens/{g}.js {root}/app/screens/{g}.css {root}/actions/{g}.py"
    text = (f"bench-clone: {len(left)} screen type(s) of your group have no code yet: {', '.join(left[:SHOW])}{more}.{also} "
            f"The run still has room ({room.split(';')[0]}). Do not stop with them unbuilt: decide open questions yourself (a "
            "recorded screen is the answer; a record or field the seed lacks goes under `seed` in your report with field, screen and "
            "frame, while the screen renders the recorded shape; never edit server.py or data/), build these, commit with commit_units.sh, "
            f"then stop (`bash {V}/commit_units.sh {unit} {files}`, and --final as your last commit). This is hold "
            f"{n + 1} of {HOLD_CAP}; it lifts when these are built, when the room ends, or at a stop with no commit "
            "since this hold.")
    return text[:MAX_CHARS]


STATE_PY = ("import json, sys\nsys.path.insert(0, '.')\nimport server\nst = None\n"
            "try:\n    st = server.Store().state\nexcept Exception:\n    st = None\n"
            "if st is None:\n    st = server.seeded_state(0, getattr(server, 'DEFAULT_TODAY', '2026-01-15'))\n"
            "print(json.dumps(st))\n")


def _reds(name: str, rc: int | None, out: str, cmd: str) -> list[str]:
    """A check's RED lines (place and class only, as the checks print them), cut; [] when it passed."""
    if rc is None:
        return [f"{name}: did not finish within the stop hook's time; run `{cmd}` yourself and fix every RED it prints"]
    if rc == 0 and "RESULT: RED" not in out:
        return []
    reds = [ln[:160] for ln in out.splitlines() if ln.startswith("RED")][:SHELL_SHOW]
    return [f"{name}: {ln}" for ln in reds] or [f"{name}: exit {rc}, " + (out.strip().splitlines() or ["no output"])[-1][:120]]


# a top-level file the seed can live in (any case); a *seed*.md beside it is the lead's own note
SEED_EXTS = (".py", ".json", ".js", ".mjs", ".ts", ".csv", ".tsv", ".sql", ".txt", ".yaml", ".yml")


def seed_files(root: Path) -> list[Path]:
    """Every file the seed can live in that ships (git tracks it or does not ignore it), whoever wrote it: data/
    (fanout.SEED_HOME), any top-level *seed* data or code file (SEED_EXTS), and every project module server.py imports (a seed module the
    lead or a unit put elsewhere)."""
    import ast
    out = [f for f in (root / "data").rglob("*") if f.is_file() and "__pycache__" not in f.parts] \
        if (root / "data").is_dir() else []
    out += [f for f in root.iterdir() if "seed" in f.name.lower() and f.is_file() and f.suffix.lower() in SEED_EXTS]   # not the lead's .md notes
    try:
        tree = ast.parse((root / "server.py").read_text(errors="replace"))
    except (OSError, SyntaxError, ValueError):
        tree = None
    names = set()
    for node in ast.walk(tree) if tree else ():
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            names.add(node.module)
    for n in names:
        p = root.joinpath(*n.split("."))
        out += [c for c in (p.parent / f"{p.name}.py", p / "__init__.py") if c.is_file()]
    try:   # only what ships: a git-ignored file (a recorded source the lead keeps locally) never holds the unit
        ships = set(subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root,
                                   capture_output=True, text=True, timeout=5, check=True).stdout.split("\0"))
    except (subprocess.SubprocessError, OSError):
        return out
    return [f for f in out if f.relative_to(root).as_posix() in ships]


def shell_checks(root: Path, unit: str) -> list[str]:
    """The seed check on the state server.py seeds, and deid_scan and carry_over on every file the unit's commits
    wrote plus every file the seed can live in (seed_files), run in parallel within SHELL_BUDGET_S in all: their RED
    lines, [] only when all ran and passed. Fails closed: a step that times out or cannot start is a RED line, never a
    pass. No data/seed.json is RED: every script reads the seed's records there (fanout.SEED_HOME)."""
    t0 = time.time()
    left = lambda: max(0.5, SHELL_BUDGET_S - (time.time() - t0))  # noqa: E731
    N = HERE.parent / "skills" / "clone-from-videos" / "scripts"
    V = HERE.parent / "skills" / "verify-benchmark" / "scripts"
    red: list[str] = []
    try:
        log = subprocess.run(["git", "log", f"--grep=^unit:{unit}$", "--name-only", "--format="], cwd=root,
                             capture_output=True, text=True, timeout=min(5.0, left()), check=True).stdout
    except (subprocess.SubprocessError, OSError) as e:
        return [f"privacy: could not list the files your commits wrote ({type(e).__name__}); commit again and stop"]
    # absolute paths: a file named like an option ("--secret-selftest") is scanned, never read as a flag
    files = sorted({str(root / f) for f in log.splitlines() if f.strip() and (root / f).is_file()}
                   | {str(f) for f in seed_files(root)})
    jobs = []
    if not (root / "data" / "seed.json").is_file():
        import fanout
        red.append(f"seed: no data/seed.json. {fanout.SEED_HOME}")
    try:
        st = subprocess.run([sys.executable, "-c", STATE_PY], cwd=root, capture_output=True, text=True,
                            timeout=min(5.0, left()))
        why = "" if st.returncode == 0 and st.stdout.strip() else \
            (st.stderr.strip().splitlines() or ["no output"])[-1][:120]
    except subprocess.TimeoutExpired:
        st, why = None, "timed out"
    except (subprocess.SubprocessError, OSError) as e:
        st, why = None, type(e).__name__
    if not why:
        sf = root / "clone" / ".hooks" / "shell-state.json"
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text(st.stdout)
        jobs.append(("seed_check", [sys.executable, str(N / "seed_check.py"), "--state", str(sf), "--project", str(root)]))
    else:
        red.append(f"seed_check: server.py could not build its seeded state ({why})")
    if files:
        jobs.append(("deid_scan", [sys.executable, str(V / "deid_scan.py"), *files]))
        jobs.append(("carry_over", [sys.executable, str(V / "carry_over.py"), *files]))
    procs = []
    for n, c in jobs:
        try:
            procs.append((n, c, subprocess.Popen(c, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                                 text=True)))
        except OSError as e:
            red.append(f"{n}: could not start ({type(e).__name__})")
    for n, c, p in procs:
        try:
            out, _ = p.communicate(timeout=left())
            rc = p.returncode
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            out, rc = "", None
        cmd = f"python3 {c[1]} " + " ".join(c[2:5]) + (" ..." if len(c) > 5 else "")
        if n == "seed_check" and rc is not None and not _reds(n, rc, out, cmd):
            # GREEN with WARN items: a first row with an empty section, a section a recorded screen lists empty on
            # every record, stub rows. The seed rule says fill them (or "_empty_ok" where a recording shows it
            # empty); only a section no recorded screen lists may stay empty.
            red += [f"{n}: {ln[:160]}" for ln in out.splitlines() if ln.startswith("WARN seed")
                    and "fine if no recorded screen lists" not in ln][:SHELL_SHOW]
            continue
        red += _reds(n, rc, out, cmd)
    return red


BAND_KEY = "shell_band"   # holds.json: {"try": the shell attempt it was given in, "held": True}
POOL_KEY = "pool_hold"    # holds.json pool_hold (the shell) / pool_hold:<unit>: the pool hold given, and what it read
COMPARE = HERE.parent / "skills" / "clone-from-videos" / "scripts" / "compare_sheet.py"
POOL_MARK = "distinct invented"   # seed_check's invented-date pool line


def entry_screen(root: Path) -> str:
    """compare_sheet.entry_screen (the screen the shell brief pairs); '' when none or on error."""
    try:
        import compare_sheet
        return compare_sheet.entry_screen(root)
    except Exception:  # noqa: BLE001
        return ""


def band_cached(root: Path, sid: str, sha: str) -> list[str] | None:
    """The entry screen's RED band lines from compare_sheet's bands.json when the app tree it shot is the one commit
    sha holds (a --pair run before the commit counts), else None (not compared on this tree)."""
    try:
        import compare_sheet
        d = json.loads((root / "clone" / "private" / "compare" / compare_sheet.BANDS_FILE).read_text())
        e = d.get(sid) if isinstance(d, dict) else None
        if (isinstance(e, dict) and e.get("app") and isinstance(e.get("red"), list)
                and e["app"] == compare_sheet.app_digest(root, sha)):
            return [str(x) for x in e["red"]]
    except (OSError, ValueError, ImportError):
        pass
    return None


def _attempt(prev) -> int:
    """The shell attempt a stop belongs to: the outcomes recorded so far (each let-go ends one shell unit)."""
    return len(_ends(prev, False))


def status_warn(root: Path, mark: str, lines: list[str], tail: str) -> None:
    """A WARN under the UNVERIFIED heading of STATUS.md (added when missing), once per mark."""
    st = root / "STATUS.md"
    try:
        old = st.read_text(errors="replace") if st.is_file() else ""
        if mark in old:
            return
        add = f"- {mark}: " + "; ".join(ln.removeprefix("RED ") for ln in lines[:3]) + f". {tail}\n"
        m = re.search(r"^##+ *UNVERIFIED.*\n", old, re.M | re.I)
        new = (old[:m.end()] + add + old[m.end():]) if m else old.rstrip("\n") + "\n\n## UNVERIFIED\n" + add
        st.write_text(new.lstrip("\n"))
    except OSError:
        pass


def pool_lines(root: Path) -> list[str]:
    """seed_check's invented-date pool lines (more than seed_check.POOL_WARN invented dates in one birth or death date
    field) on the state server.py seeds now; [] when none, or when the state or the check cannot be had in
    SHELL_BUDGET_S (this hold never fails closed: it is a once-then-WARN hold)."""
    N = HERE.parent / "skills" / "clone-from-videos" / "scripts"
    try:
        st = subprocess.run([sys.executable, "-c", STATE_PY], cwd=root, capture_output=True, text=True, timeout=5)
        if st.returncode or not st.stdout.strip():
            return []
        sf = root / "clone" / ".hooks" / "pool-state.json"
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text(st.stdout)
        out = subprocess.run([sys.executable, str(N / "seed_check.py"), "--state", str(sf), "--project", str(root)],
                             cwd=root, capture_output=True, text=True, timeout=SHELL_BUDGET_S - 5).stdout
    except (subprocess.SubprocessError, OSError):
        return []
    return [ln[:160] for ln in out.splitlines() if ln.startswith("WARN seed") and POOL_MARK in ln][:SHELL_SHOW]


POOL_FIX = ("Give filler rows a pool of at most 2 dates per field, each unlike every task record's date, never by "
            "filling records; recorded people keep their surrogate dates. Commit with commit_units.sh (--final last), "
            "then stop. This hold is given once; at the next stop a pool line still firing is let go with a WARN "
            "line in STATUS.md.")


def pool_reason(root: Path, unit: str) -> str:
    """A unit other than the shell whose last commit changed a file the seed lives in (seed_files: a later repair of
    the seed) is held once while seed_check's invented-date pool line fires; at a later stop with it still firing it
    is let go with a WARN line in STATUS.md. A seed commit after that WARN starts a new round (one hold, then the
    WARN): unit names repeat across rounds. A commit read clean, or warned, is not read again. ''."""
    import holds
    sha = last_commit(root, unit)
    key = f"{POOL_KEY}:{unit}"
    rec = holds.get(root, key)
    rec = rec if isinstance(rec, dict) else {}
    if not sha or rec.get("warned") == sha or rec.get("read") == sha:
        return ""
    held = bool(rec.get("held")) and not rec.get("warned")   # a commit after the WARN: a new round
    try:
        changed = set(subprocess.run(["git", "show", "--name-only", "--format=", sha], cwd=root, capture_output=True,
                                     text=True, timeout=5, check=True).stdout.split())
    except (subprocess.SubprocessError, OSError):
        return ""
    seeds = {f.relative_to(root).as_posix() for f in seed_files(root)}
    if not changed & seeds:
        return ""
    lines = pool_lines(root)
    if not lines:
        holds.update(root, key, lambda old: dict(old if isinstance(old, dict) else {}, read=sha))
        return ""
    if held:
        status_warn(root, f"WARN pool ({unit} commit {sha[:8]})", lines,
                    "The unit was held once for it and let go: give filler rows a smaller date pool.")
        holds.update(root, key, lambda old: dict(old if isinstance(old, dict) else {}, warned=sha))
        return ""
    holds.update(root, key, lambda old: {k: v for k, v in (old if isinstance(old, dict) else {}).items()
                                         if k != "warned"} | {"held": sha})
    return (f"bench-clone: your commit {sha[:8]} changed the seed, and the seed check finds too many invented "
            "birth/death dates in one field:\n- " + "\n- ".join(f"seed_check: {ln}" for ln in lines)
            + "\n" + POOL_FIX)[:MAX_CHARS]


def _ends(old, ours: bool) -> list:
    """The recorded outcomes with our own trailing "checking" dropped; any other "checking" is a stop whose hook was
    cut off mid-check (the stop went through unchecked): a failure, "red", never a pass."""
    e = [x for x in (old.get("ends") if isinstance(old, dict) else None) or [] if isinstance(x, str)]
    if ours and e and e[-1] == "checking":
        e = e[:-1]
    return ["red" if x == "checking" else x for x in e]


def _shell_end(root: Path, outcome: str, ours: bool = False) -> None:
    import fanout
    import holds
    # one outcome per let-go; the hold count starts again for the next shell unit. The claim's stamp marks this
    # claim's outcome as recorded (fanout.shell_status counts a claim that ended with none as a failure).
    stamp = fanout.shell_claim(root)[1]
    holds.update(root, fanout.SHELL_KEY, lambda old: {"ends": _ends(old, ours) + [outcome], "n": 0, "sha": "",
                                                      "claim": stamp})


def shell_reason(root: Path, unit: str) -> str:
    """The shell unit's stop: held while its commit's seed or privacy checks are RED (HOLD_CAP holds, none again
    without a new commit); every let-go records its outcome for fanout.py's fallback."""
    import fanout
    import holds
    sha = last_commit(root, unit)
    if not sha:
        _shell_end(root, "none")
        release_claim(root, unit)
        return ""
    prev = holds.get(root, fanout.SHELL_KEY)
    prev = prev if isinstance(prev, dict) else {}
    n = int(prev.get("n") or 0)
    if n and prev.get("sha") == sha:   # no commit since the last hold: let go, still RED
        _shell_end(root, "red")
        release_claim(root, unit)
        return ""
    # "checking" first: a hook cut off mid-check leaves it, and it then counts as a failure (fanout.shell_status).
    # It drops an earlier hold's "holding" mark: a cut-off stop has ended the unit, so it never reads as running
    stamp = fanout.shell_claim(root)[1]
    attempt = _attempt(prev)
    holds.update(root, fanout.SHELL_KEY, lambda old: {k: v for k, v in (old if isinstance(old, dict) else {}).items()
                                                      if k != "holding"} | {"ends": _ends(old, False) + ["checking"],
                                                                            "claim": stamp})
    sid = entry_screen(root)
    # the band verdict is only the one the unit's own --pair run wrote for the tree this commit holds: a shot here
    # could never finish inside the stop's window, so a miss (no --pair since the last fix) holds nothing
    band = band_cached(root, sid, sha) if sid else []
    try:
        red = shell_checks(root, unit)
    except Exception as e:  # noqa: BLE001  (fail closed: a check that could not run is no pass)
        red = [f"shell checks: could not run ({type(e).__name__}); commit again and stop"]
    # the invented-date pool line is a once-then-WARN hold of its own: it never uses up HOLD_CAP or a shell try
    pool = [ln for ln in red if POOL_MARK in ln]
    red = [ln for ln in red if POOL_MARK not in ln]
    if not red:
        for cause, lines in (("pool", pool), ("band", band or [])):
            if not lines:
                continue
            key = POOL_KEY if cause == "pool" else BAND_KEY
            b = holds.get(root, key)
            if isinstance(b, dict) and b.get("try") == attempt and b.get("held"):
                # held once in this shell attempt: one comparison or count can be wrong, so let go with a WARN line
                status_warn(root, f"WARN {cause} (shell commit {sha[:8]})", lines,
                            "The shell unit was held once for it and let go"
                            + (": fix the top band in the shared shell." if cause == "band"
                               else ": give filler rows a smaller date pool."))
                continue
            holds.update(root, key, lambda _: {"try": attempt, "held": True})
            holds.update(root, fanout.SHELL_KEY, lambda old: dict(old if isinstance(old, dict) else {},
                                                                  ends=_ends(old, True), holding=time.time()))
            if cause == "pool":
                return (f"bench-clone: your shell commit {sha[:8]} seeds too many invented birth/death dates in one "
                        "field:\n- " + "\n- ".join(pool[:SHELL_SHOW]) + "\n" + POOL_FIX)[:MAX_CHARS]
            return (f"bench-clone: your shell commit {sha[:8]} draws the first screen ({sid}) with a top band unlike "
                    "its recording's:\n- " + "\n- ".join(band[:3]) + "\nThe first screen is the one an agent sees "
                    "first, so it should read as the recorded screen: build the recorded top band (header or app bar: "
                    "its height, fill and the items on it) in the shared shell, so every screen gets it. Then run "
                    f"`python3 {COMPARE} {root} --screens {sid} --pair` and Read the pair, commit with commit_units.sh "
                    "(--final last), and stop. This hold is given once; at the next stop a band still RED is let go "
                    "with a WARN line in STATUS.md.")[:MAX_CHARS]
        _shell_end(root, "green", ours=True)
        release_claim(root, unit)   # the screen units start once its claim has ended (fanout.shell_status)
        return ""
    if n >= HOLD_CAP:
        _shell_end(root, "red", ours=True)
        release_claim(root, unit)
        return ""

    def held(old):
        # holding: fanout.shell_status reads the unit as running (its --final released the claim) until its next let-go
        return dict(old if isinstance(old, dict) else {}, ends=_ends(old, True), n=n + 1, sha=sha, holding=time.time())
    holds.update(root, fanout.SHELL_KEY, held)
    # the pool lines ride along (fixed in the same commit), but only the other REDs count toward HOLD_CAP
    text = (f"bench-clone: your shell commit {sha[:8]} is not ready; {len(red)} check line(s) RED:\n- "
            + "\n- ".join((red + pool)[:SHELL_SHOW * 2]) +
            "\nFix each in your own files: a seed RED by filling the records as the seed rules in your brief say; an "
            "invented-date pool line (too many invented birth/death dates in one field) by giving filler rows a pool of "
            "at most 2 dates per field, each unlike every task record's date, never by filling records; a "
            "privacy RED by replacing the value with its surrogate from clone/private/surrogates-*.json (never print, "
            "copy or quote a recorded value). Commit with commit_units.sh (--final last), then stop. This is hold "
            f"{n + 1} of {HOLD_CAP}; it lifts when the checks pass, or at a stop with no commit since this hold.")
    return text[:MAX_CHARS]


def fix_reason(root: Path, unit: str) -> str:
    """ONE hold per fix round (its brief's mtime) when the unit's last commit touched app/ after the newest task check
    covering a task its screens serve (or no check covers it): run that check on its own server, report RED verbatim."""
    import fanout
    import holds
    import build_hold
    sha = last_commit(root, unit)
    if not sha:
        return ""
    import stage
    changed = stage._git(root, "show", "--name-only", "--format=", sha).splitlines()
    if not any(f.startswith("app/") for f in changed):
        return ""
    tids = fanout.group_tasks(root, unit.split("-", 1)[1])
    if not tids:
        return ""
    bf = root / "clone" / "private" / "fanout" / f"{unit}.md"
    key = f"fix_check:{unit}:{int(bf.stat().st_mtime) if bf.is_file() else 0}"
    if holds.get(root, key):
        return ""
    at = int(stage._git(root, "log", "-1", "--format=%ct", sha) or 0)
    logs = build_hold._task_logs(root)
    import worklist
    n_tasks = len(worklist.task_files(root))
    stale = []
    for tid in tids:
        start = None
        for st, _, text, ids in logs:
            c = build_hold._covers(text, ids, tid, n_tasks)
            if c is None:
                break
            if c:
                start = st
                break
        if start is None or start < at:
            stale.append(tid)
    if not stale:
        return ""
    holds.update(root, key, lambda _: {"sha": sha})
    m = re.search(r"Your port for a server of your own: (\d+)", bf.read_text(errors="replace")) if bf.is_file() else None
    port = int(m.group(1)) if m else 0
    line = fanout.task_check_line(root, tids, port) if port else fanout.task_check_line(root, tids, 0).replace(
        "127.0.0.1:0", "127.0.0.1:<your port>")
    text = (f"bench-clone: your last commit {sha[:8]} changed app/ after the newest task check of the task(s) your "
            f"screens serve ({', '.join(stale)}). Start your server on that commit and run {line}; put each RED line it "
            "prints, verbatim, in your report's questions (a RED on your own screen is yours to fix first, then run "
            "it again). This is the only such hold; then stop.")
    return text[:MAX_CHARS]


def main() -> int:
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict):
            return 0
        why = ""
        try:
            why = reason(data)
        except Exception:  # noqa: BLE001  (a hold that fails lets the stop through, and the report is still saved)
            pass
        if why:
            print(json.dumps({"decision": "block", "reason": why}))
        else:
            save_unit_report(data)
    except Exception:  # noqa: BLE001  (any error: the stop goes through, silently)
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
