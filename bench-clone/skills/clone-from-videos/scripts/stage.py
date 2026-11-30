#!/usr/bin/env python3
"""The solo build's stages: prints the current stage's text and how it ends, and advances only on a full quick_check of
HEAD that the stage passes.

  python3 stage.py <project>            print the current stage (its text, its exit check, elapsed minutes)
  python3 stage.py <project> --next     advance: the full quick_check covering HEAD must have every finish step and this
                                        stage's own steps GREEN, and nothing worse than at the last stage tag
                                        (the request's task check never holds a stage; it is a work-list item)
  python3 stage.py <project> --defer STEP --reason TEXT
                                        leave one of the OWN steps of this or an earlier stage RED (never a finish step); the reason goes
                                        to clone/private/deferred.txt and belongs under UNVERIFIED in STATUS.md
  python3 stage.py <project> --revert   show what going back to the last stage tag would discard; with --yes, put
                                        every tracked file back as it was at that tag and commit it

Why: the solo text was one 4,500-word file read once at the start and compacted away; builds acted on rules
for later work before the app existed, and the finish was defined in three places. Each stage now prints only what it
needs, and one definition of "finished" (FINISH_STEPS) is shared with the stop hook.
Stage 1 is the first complete deliverable; its passing commit is tagged `parity`. A later stage that makes any
check worse than that tag is fixed or reverted, so the plugin never ships less than its own first deliverable.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path


HERE = Path(__file__).resolve().parent
REFS = HERE.parent / "references"
# the hard gates before DONE, the one finish definition (stop_nudge and holds import it): the server starts and
# resets (server, check_env), the request's task checker passed (clone/evidence/validate.txt ends `EXIT 0`), and the
# committed tree is fit to ship (ship: no never-ship path tracked, no pasted recording frame, no API key or secret).
# Every other step (walk_golden, contract, check_tasks, reach, recorded_screens, look, review, layout) is a to-do line.
# SHIP_STEP is the one name of that step: quick_check, gates.py, worklist, next, build.js and check.js all use it.
SHIP_STEP = "ship"
FINISH_STEPS = ("server", "check_env", SHIP_STEP, "request_check")
# a full check with its server up always reports these (server appears only when RED): one missing means a check from
# another version, a renamed step or a cut-short run, never a pass
ALWAYS = ("check_env", SHIP_STEP)
VALIDATE = Path("clone") / "evidence" / "validate.txt"
# the EXIT line also records the commit and whether the task files were committed, so the work list knows
# which tasks it judged (a run on other tasks is no pass for these)
# validate.py runs the request's task checker on every task at once (one port each) and writes validate.txt
# with the same EXIT HEAD DIRTY line, so the run takes as long as the slowest task, not the sum
VALIDATE_CMD = f"python3 {Path(__file__).resolve().parent / 'validate.py'} ."
# long checks run in the foreground (a headless session idles while a background task it started runs)
FG = "in the foreground with the Bash timeout set to 600000"
# (number, title, the stage's own steps: GREEN to leave it, or deferred with a reason)
STAGES = (
# stage 1: a screen no click opens is a screen agents never see (reach), and the look process runs and writes
# layout.md (layout); both are to-do lines, never a hold
    (1, "replicate and deliver", ()),
    (2, "behaviour", ()),
    (3, "tasks", ()),
    (4, "polish (optional)", ()),
    (5, "finish", ()),
)
# the stage each advisory step belongs to: before it, quick_check lists the step as "later", not as a RED to fix now
STEP_STAGE = {"reach": 1, "look": 4, "review": 4, "style": 4, "states": 2, "seed": 1, "stub": 1}
# no wrap-up and no deadline. A time budget the ask states (clone/config.json `budget_min`, prompt_intake.py) is
# reported (the stage header, scoreboard.py) and never ends or shortens a stage.
# files a check does not read (STATUS.md stays a note; screens.md does not: reach and coverage read it)
NOTES = re.compile(r"(^(?!clone/trace/screens\.md$).*\.md$|^clone/evidence/|^clone/private/|^clone/NOW|^README)")
# the hard gates (server + reset, ship) read no screen ledger: screens.md bookkeeping keeps them
# current
GATE_NOTES = re.compile(r"(\.md$|^clone/evidence/|^clone/private/|^clone/NOW|^README)")


def _git(root: Path, *args) -> str:
    r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=60)
    return r.stdout.strip() if r.returncode == 0 else ""


def _ok(root: Path, *args) -> bool:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, timeout=60).returncode == 0


def owned(n: int) -> tuple[str, ...]:
    """The own steps of stages 1..n: a step an earlier stage owned can still go RED later (a stage-1 reach walk that timed out
    reads GREEN, a later full walk RED), and must stay deferrable then."""
    return tuple(s for k, _, steps in STAGES[:n] for s in steps)


LAYOUT_MIN_LINES = 15


def layout_missing(root: Path) -> list[str]:
    """What stage 1's own look process left undone: clone/private/layout.md with LAYOUT_MIN_LINES+ lines (step 1),
    and a shell compare_sheet.py run (step 3; its own counter in clone/private/runs.json, which quick_check's look
    renders never touch, so sheets on disk alone do not count)."""
    out = []
    try:
        n = sum(1 for ln in (root / "clone" / "private" / "layout.md").read_text(errors="ignore").splitlines()
                if ln.strip())
    except OSError:
        n = 0
    if n < LAYOUT_MIN_LINES:
        out.append(f"clone/private/layout.md has {n} line(s), not {LAYOUT_MIN_LINES}+ (stage-1.md step 2: from the "
                   "full-size frames, the header, colours, columns and panels of each screen type)")
    try:
        runs = json.loads((root / "clone" / "private" / "runs.json").read_text()).get("compare_sheet", 0)
    except (OSError, ValueError, AttributeError):
        runs = 0
    if not runs:
        out.append(f"compare_sheet.py has not run (the per-screen loop, after the first pass and the tasks: `python3 "
                   f"{HERE / 'compare_sheet.py'} <project> --screens <sNNN> --pair`, then fix every visible difference)")
    return out


def first_pass(root: Path) -> tuple[bool, bool]:
    """(every brief type has code, that code is committed), by hooks/opening.py unbuilt_types (a `// Tnn` marker
    holding some of the type's recorded text). (False, False) when the brief lists no type or on any error: stage 1
    then waits for --next as before (fail open)."""
    try:
        hooks = str(HERE.parents[2] / "hooks")
        if hooks not in sys.path:
            sys.path.insert(0, hooks)
        import holds
        import look_guard
        import opening
        if not look_guard.brief_types(root) or opening.unbuilt_types(root):
            return False, False
        pending = _git(root, "status", "--porcelain", "--untracked-files=all", "--", *holds.CODE_DIRS, *holds.CODE_FILES)
        return True, not pending.strip() and bool(_git(root, "rev-parse", "-q", "--verify", "HEAD"))
    except Exception:  # noqa: BLE001
        return False, False


def leave_stage_1(root: Path) -> str | None:
    """Stage 1 ends with the first pass: once every brief type has committed code, move to stage 2 (tagging that
    commit stage-1-ok and parity) and say so; a pass that is complete but uncommitted gets a one-line note; else None.
    The first pass ends stage 1 on its own; a full check is not needed to end it."""
    done, committed = first_pass(root)
    if not done:
        return None
    if not committed:  # shown above stage 1's text
        return ("The first pass is complete (every recorded type has code): commit it once (commit_units.sh), then run "
                "stage.py again to move on to stage 2.\n\n")
    _git(root, "tag", "-f", "stage-1-ok")
    _git(root, "tag", "-f", "parity")
    (root / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "private" / "stage").write_text("2\n")
    return "Stage 1 passed: the first pass is committed and every recorded type has code (tagged stage-1-ok).\n\n"


def current(root: Path) -> int:
    try:
        return min(max(int((root / "clone" / "private" / "stage").read_text().split()[0]), 1), len(STAGES))
    except (OSError, ValueError, IndexError):
        return 1


def text(n: int) -> str:
    return (REFS / f"stage-{n}.md").read_text(encoding="utf-8")


def _sha(f: Path) -> str:
    return re.sub(r"^(quick|gates)-", "", f.stem)


def cover(root: Path, rev: str = "HEAD", kinds: tuple[str, ...] = ("quick",), notes: re.Pattern = NOTES) -> Path | None:
    """The newest full quick_check text (or, with kinds, also a gates.py text) whose commit is rev, or an ancestor of it
    with only notes changed since."""
    head = _git(root, "rev-parse", "--short", rev)
    if not head:
        return None
    full = sorted((f for k in kinds for f in (root / "clone" / "evidence").glob(f"{k}-*.txt")
                   if "-fast" not in f.stem and "-dirty" not in f.stem), key=lambda f: -f.stat().st_mtime)
    for f in full:
        sha = _sha(f)
        if sha == head or (_ok(root, "merge-base", "--is-ancestor", sha, rev) and
                           all(notes.search(x) for x in _git(root, "diff", "--name-only", sha, rev).splitlines())):
            return f
    return None


def gates_cover(root: Path) -> Path | None:
    """The hard gates on HEAD come from gates.py or a full quick_check, whichever is newer."""
    return cover(root, kinds=("gates", "quick"), notes=GATE_NOTES)


def verdicts(txt: Path) -> dict[str, str]:
    """step -> GREEN | RED | WARN, from the JSON result beside the text (the text for older checks). A JSON
    whose head is not the text's commit (a run killed between the two writes, a stale or copied file) is not used."""
    try:
        d = json.loads(txt.with_suffix(".json").read_text())
        if d.get("head") != _sha(txt):
            raise ValueError("json head is not this check's commit")
        return {k: v["verdict"] for k, v in d["steps"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        out = {}
        for ln in txt.read_text(errors="ignore").splitlines():
            m = re.match(r"^([a-z_]+): (GREEN|RED|WARN)\b", ln)
            if m:
                out.setdefault(m.group(1), m.group(2))
        return out


def finish_steps(root: Path | None = None) -> tuple[str, ...]:
    """FINISH_STEPS (the same at every minute; there is no deadline)."""
    return FINISH_STEPS


def _validate_alive(root: Path) -> bool:
    try:
        os.kill(int((root / "clone" / "private" / "validate.pid").read_text().split()[0]), 0)
        return True
    except (OSError, ValueError, IndexError):
        return False


def checker_status(root: Path) -> str:
    """The request's task check, its recorded result: GREEN when clone/evidence/validate.txt's last EXIT line is 0, "RED"
    when it is not (or the run died before writing one), "not run" without the file."""
    try:
        text = (root / VALIDATE).read_text(errors="replace")
    except OSError:
        return "not run"
    codes = re.findall(r"(?m)^EXIT (-?\d+)\b", text)
    if not codes and text.startswith("RUNNING since") and _validate_alive(root):
        return "running"  # a run is going; not a RED to fix (a dead one without EXIT is RED)
    return "GREEN" if codes and codes[-1] == "0" else "RED"


VALIDATED = re.compile(r"(?m)^EXIT (-?\d+) HEAD ([0-9a-f]{7,40}) DIRTY\s+(\d+)\s*$")


def validated_head(root: Path) -> tuple[str, bool] | None:
    """(commit, task files clean) of the last EXIT line when it records them (VALIDATE_CMD), else None."""
    try:
        found = VALIDATED.findall((root / VALIDATE).read_text(errors="replace"))
    except OSError:
        return None
    return (found[-1][1], found[-1][2] == "0") if found else None


def finish_bad(now: dict[str, str], root: Path | None = None) -> list[str]:
    """The hard gates that keep a clone from DONE: RED, or missing from a check that should report them; with root,
    also the request's task check (its recorded result, never a check step)."""
    bad = [k for k in finish_steps(root) if k != "request_check" and now.get(k) == "RED"]
    if "server" not in bad:
        bad += [f"{k} (not in the check)" for k in ALWAYS if k not in now]
    return bad  # the request's task checker is a to-do, never a gate (long tasks replay for many minutes)


def _evals(root: Path, rev: str) -> dict[str, tuple[int, int]]:
    """task file -> (number of evals, number checked by an exact expected_value)."""
    out = {}
    for p in _tracked(root, rev, r"clone/tasks/[^/]+\.json"):
        try:
            ev = json.loads(_git(root, "show", f"{rev}:{p}") or "{}").get("evals") or []
        except ValueError:
            continue
        out[p] = (len(ev), sum(1 for e in ev if isinstance(e, dict) and "expected_value" in e))
    return out


def deferred(root: Path) -> set[str]:
    try:
        return {ln.split(":")[0].strip() for ln in (root / "clone" / "private" / "deferred.txt").read_text().splitlines()
                if ln.strip()}
    except OSError:
        return set()


def defer(root: Path, n: int, steps, reason: str) -> None:
    f = root / "clone" / "private" / "deferred.txt"
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a") as fh:
        fh.writelines(f"{s}: stage {n}: {reason}\n" for s in steps)


def last_tag(root: Path, n: int) -> str | None:
    for k in range(n - 1, 0, -1):
        if _git(root, "rev-parse", "-q", "--verify", f"refs/tags/stage-{k}-ok"):
            return f"stage-{k}-ok"
    return None


def _tracked(root: Path, rev: str, pattern: str) -> set[str]:
    return {p for p in _git(root, "ls-tree", "-r", "--name-only", rev).splitlines() if re.fullmatch(pattern, p)}


def _goldens(root: Path, rev: str) -> set[str]:
    out = set()
    for p in _tracked(root, rev, r"clone/tasks/[^/]+\.json"):
        try:
            if json.loads(_git(root, "show", f"{rev}:{p}") or "{}").get("golden"):
                out.add(p)
        except ValueError:
            continue
    return out


def _screens(root: Path, rev: str) -> set[str]:
    body = _git(root, "show", f"{rev}:clone/trace/screens.md")
    return {ln.split("|")[0].strip() for ln in body.splitlines() if re.match(r"\s*s\d+\s*\|", ln)}


# a drop counts beyond these bands (not yet measured as run-to-run noise: P6 V0 re-checks one commit twice on saved
# builds and narrows them)
LOOK_NOISE, TEXT_NOISE = 0.05, 0.03


def _metrics(txt: Path) -> dict:
    try:
        d = json.loads(txt.with_suffix(".json").read_text())
        return d.get("metrics") or {} if d.get("head") == txt.stem.removeprefix("quick-") else {}
    except (OSError, ValueError, AttributeError):
        return {}


def fidelity_drop(then: dict, now: dict, tag: str) -> list[str]:
    out = []
    if "look_mean" in then and "look_mean" in now and now["look_mean"] < then["look_mean"] - LOOK_NOISE:
        out.append(f"look mean {now['look_mean']:.2f}, down from {then['look_mean']:.2f} at {tag}")
    if then.get("text_total") and now.get("text_total"):
        a, b = then["text_found"] / then["text_total"], now["text_found"] / now["text_total"]
        if b < a - TEXT_NOISE:
            out.append(f"recorded text {now['text_found']}/{now['text_total']}, down from "
                       f"{then['text_found']}/{then['text_total']} at {tag}")
    return out


def regressions(root: Path, tag: str, now: dict[str, str], n: int | None = None) -> list[str]:
    """What is worse at HEAD than at the tag: a step GREEN there and RED here, a task, golden or screen removed. A step
    outside the finish set that went RED is a note (else look, stub or seed, which cannot be deferred, would hold --next
    for the rest of the build)."""
    out = []
    then_txt = cover(root, tag)
    if then_txt is not None:
        then = verdicts(then_txt)
        worse = [k for k, v in then.items() if v == "GREEN" and now.get(k) == "RED" and k not in deferred(root)]
        if worse:  # only a hard gate going RED holds the stage; any other step is a note
            keep = finish_steps(root)
            out += [f"note: {k} went from GREEN at {tag} to RED (a to-do, not holding the stage)"
                    for k in sorted(worse) if k not in keep]
            worse = [k for k in worse if k in keep]
        if worse:
            out.append(f"GREEN at {tag}, RED now: {', '.join(sorted(worse))}")
    for what, f in (("task", lambda r: _tracked(root, r, r"clone/tasks/[^/]+\.json")), ("golden path", lambda r: _goldens(root, r)),
                    ("screens.md line", lambda r: _screens(root, r))):
        gone = f(tag) - f("HEAD")
        if gone:
            out.append(f"{len(gone)} {what}(s) at {tag} are gone: {', '.join(sorted(gone)[:5])}")
    # notes, never a block: a mean over a growing screen set falls when screens are added, and the
    # checks themselves ask for contains_value on notes, merged NOT-done evals and segment tasks
    if then_txt is not None:  # per-step verdicts miss a fidelity drop inside a step already RED
        out += ["note: " + x for x in fidelity_drop(_metrics(then_txt), _metrics(cover(root) or then_txt), tag)]
    # a task kept as a file but with an eval dropped, or an exact check loosened to contains_value
    then_ev, now_ev = _evals(root, tag), _evals(root, "HEAD")
    weaker = [p for p, (n, x) in then_ev.items() if p in now_ev and (now_ev[p][0] < n or now_ev[p][1] < x)]
    if weaker:
        out.append(f"note: {len(weaker)} task(s) check less than at {tag} (an eval removed or an exact value loosened): "
                   f"{', '.join(sorted(weaker)[:5])}")
    return out


START_MAX_H = 12  # a pending start older than this before the first commit is another build's in the same folder


def start_cache(d: Path) -> Path:
    """Where the SessionStart(startup) hook keeps a build's start before its clone/ exists: a per-user cache keyed by
    the startup folder, so the hook never writes into a folder that is not a clone (a marker inside the folder made clone/ in any folder
    with a video two levels down, and a clone built in a subfolder never found the marker)."""
    import hashlib
    import os
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "bench-clone" / "build_start" / hashlib.sha256(str(d.resolve()).encode()).hexdigest()[:16]


def _stamp(f: Path) -> float | None:
    try:
        return float(f.read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def build_start(root: Path) -> tuple[float, str] | None:
    """(epoch seconds, what it is): when the build's first session began, from the SessionStart(startup) hook's marker
    (clone/private/build_start, or the pending one it kept for the startup folder: the project or up to two folders
    above it, before the clone existed), else the first commit (often minutes after the start)."""
    try:
        first = float(_git(root, "log", "--reverse", "--format=%ct").split()[0])
    except (ValueError, IndexError):
        first = None
    limit = first if first is not None else time.time()
    marks = [_stamp(root / "clone" / "private" / "build_start")]
    marks += [t for d in (root, *list(root.parents)[:2]) if (t := _stamp(start_cache(d))) is not None
              and 0 <= limit - t <= START_MAX_H * 3600]
    marks = [t for t in marks if t is not None]
    if marks:
        return min(marks), "the build started"
    return (first, "the first commit") if first is not None else None


def minutes(root: Path) -> float | None:
    st = build_start(root)
    return None if st is None else (time.time() - st[0]) / 60


def budget(root: Path) -> float | None:
    """The build's time budget in minutes, when the ask stated one (clone/config.json budget_min), else None."""
    try:
        b = json.loads((root / "clone" / "config.json").read_text()).get("budget_min")
        return float(b) if isinstance(b, (int, float)) and not isinstance(b, bool) and b > 0 else None
    except (OSError, ValueError, AttributeError):
        return None


def elapsed(root: Path) -> str:
    st, m = build_start(root), minutes(root)
    if st is None or m is None:
        return "no commit yet"
    return f"{m:.0f} min since {st[1]}"


def clock(root: Path, n: int) -> str:
    """The build's time line (empty without a stated budget): the minute against the stated time, as information."""
    m, b = minutes(root), budget(root)
    if b is None or m is None:
        return ""
    return f"Time: minute {m:.0f}; the request states {b:.0f} minutes (information: no clock closes out open work; FINISH NOW comes only near the run's spend or time limit).\n"


def show(root: Path, n: int) -> str:
    """The stage's text. Stage 1 shown after the first pass is committed moves on to stage 2 first (leave_stage_1), so
    neither this command nor the resume card prints STAGE 1 late in a build."""
    moved = leave_stage_1(root) if n == 1 else None
    if moved and current(root) == 2:
        return moved + show(root, 2)
    title = STAGES[n - 1][1]
    note = moved or ""
    qc, me = HERE / "quick_check.py", HERE / "stage.py"
    v = HERE.parents[1] / "validate-benchmark" / "scripts"
    body = (text(n).replace("$N/", f"{HERE}/").replace("$V/", f"{v}/").replace("<project>", str(root))
            .replace("`references/", f"`{REFS}/").replace("formats.md:", f"{REFS}/formats.md:")
            .replace("<plugin>/", f"{HERE.parents[2]}/"))
    if n == 1:  # stage 1 ends with the first pass (every type has code), and stage.py moves on by itself
        foot = (f"\nThis stage ends when every recorded type has code (`// Tnn`): commit the first pass once (`bash "
                f"{v}/commit_units.sh <name> <paths>`) and run `python3 {me} {root}`, which moves on to stage 2.")
    else:
        foot = (f"\nThis stage ends: commit (`bash {v}/commit_units.sh <name> <paths>`), run `python3 {qc} {root}` "
                f"{FG} (never end a turn while a background task you started is still running), then "
                f"`python3 {me} {root} --next`." if n < len(STAGES) else "")
    return f"{note}STAGE {n} of {len(STAGES)}: {title} ({elapsed(root)})\n{clock(root, n)}\n{body.rstrip()}\n{foot}"


def advance(root: Path, n: int) -> tuple[int, str]:
    me, qc = HERE / "stage.py", HERE / "quick_check.py"
    if n >= len(STAGES):
        return 0, "Stage 5 is the last: finish as it says (State: DONE)."
    if _git(root, "status", "--porcelain", "--untracked-files=no"):
        return 1, f"Uncommitted changes: commit them, run the full quick_check {FG}, then --next."
    txt = cover(root)
    if txt is None:
        return 1, (f"No full quick_check covers HEAD: run `python3 {qc} {root}` {FG}, then "
                   f"`python3 {me} {root} --next`.")
    now = dict(verdicts(txt))
    missing = layout_missing(root)  # a to-do line, never a hold
    now["layout"] = "RED" if missing else "GREEN"  # read from disk: no check runs it
    own = owned(n)
    # the task checker runs once per task batch, in the background; it never holds a stage before the
    # last (stage.py returns before advancing the last one)
    finish_red = [k for k in finish_bad(now, root) if not k.startswith("request_check")]
    own_red = [k for k in own if now.get(k) == "RED" and k not in deferred(root)]
    if finish_red or own_red:
        msg = [f"Stage {n} is still open: {', '.join(finish_red + own_red)} RED in {txt.relative_to(root)}."]
        if "layout" in own_red:
            msg.append("layout: " + "; ".join(missing) + ".")
        if own_red:
            msg.append(f"If one of {', '.join(own_red)} still resists after two honest fixes, `python3 {me} {root} "
                       "--defer <step> --reason \"...\"` leaves it RED and noted (never a finish step).")
        return 1, "\n".join(msg)
    tag = last_tag(root, n)
    found = regressions(root, tag, now, n) if tag else []
    worse = [w for w in found if not w.startswith("note: ")]
    notes = [w.removeprefix("note: ") for w in found if w.startswith("note: ")]
    if worse:
        return 1, (f"Stage {n} made the clone worse than {tag}: " + "; ".join(worse) + ". Fix what it names (the "
                   f"check's details say how); a removed task, golden path or screen comes back from `git show "
                   f"{tag}:<path>`. Only if this stage's work cannot be repaired, `python3 {me} {root} --revert` shows "
                   f"what going back to {tag} would discard.")
    _git(root, "tag", "-f", f"stage-{n}-ok")
    if n == 1:
        _git(root, "tag", "-f", "parity")
    nxt = n + 1
    (root / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "private" / "stage").write_text(f"{nxt}\n")
    noted = (f"Noted since {tag} (fine when a check asked for it; otherwise put it back): " + "; ".join(notes) + "\n\n"
             if notes else "")
    said = ""
    todo = [k for k, v in now.items() if v == "RED" and k not in FINISH_STEPS]
    said += (f"To do (advisory, never a hold): {', '.join(sorted(todo))} RED in {txt.relative_to(root)}"
             + (f"; layout: {'; '.join(missing)}" if missing else "") + ".\n" if todo else "")
    return 0, f"Stage {n} passed (tagged stage-{n}-ok).\n{said}{noted}\n" + show(root, nxt)


def revert(root: Path, n: int, yes: bool = False) -> tuple[int, str]:
    tag = last_tag(root, n)
    if tag is None:
        return 1, "No stage tag yet: nothing to revert to."
    if not yes:  # an easy exit could throw away hours of stage-3 tasks over one regression
        stat = _git(root, "diff", "--stat", tag, "HEAD", "--", ".") or "(no tracked change since the tag)"
        return 1, (f"--revert would discard every tracked change since {tag}:\n{stat}\nFixing the regression keeps "
                   f"this work; to discard it, run `python3 {HERE / 'stage.py'} {root} --revert --yes`.")
    if not _ok(root, "restore", f"--source={tag}", "--staged", "--worktree", "--", "."):
        return 1, f"git restore from {tag} failed."
    if _git(root, "status", "--porcelain", "--untracked-files=no"):
        # a machine with no git identity (a fresh container, a CI runner) refuses the commit: commit as intake does
        from intake import git_ident  # noqa: PLC0415
        ident = git_ident(root)
        if not _ok(root, *ident, "commit", "-q", "-m", f"revert to {tag}"):
            return 1, (f"Tracked files are back at {tag} but the commit failed; run `git commit` and read its error "
                       "(a pre-commit hook names what it found), then --next.")
    # the tree is the tag's, so the tag's check usually covers it
    if cover(root) is not None:
        return 0, f"Tracked files are back at {tag} and committed; the check at {tag} covers them. Next: --next."
    return 0, (f"Tracked files are back at {tag} and committed. No full check covers this commit yet: run the full "
               f"quick_check {FG}, then --next.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--next", action="store_true", help="advance if the full check on HEAD passes this stage")
    g.add_argument("--revert", action="store_true", help="restore tracked files to the last stage tag and commit")
    g.add_argument("--defer", metavar="STEP", help="leave an own step of stages 1..n RED, with --reason")
    ap.add_argument("--reason", default="")
    ap.add_argument("--yes", action="store_true", help="with --revert: discard the changes it lists")
    a = ap.parse_args(argv)
    root = Path(a.project).resolve()
    n = current(root)
    if a.defer:
        if a.defer not in owned(n) or not a.reason.strip():
            print(f"--defer takes one of the own steps of stages 1..{n} ({', '.join(owned(n)) or 'none'}) and a "
                  "--reason; finish steps are never deferred.")
            return 1
        defer(root, n, [a.defer], a.reason.strip())
        print(f"{a.defer} deferred; list it under UNVERIFIED in STATUS.md with the reason. Now --next.")
        return 0
    if a.revert:
        code, msg = revert(root, n, a.yes)
    elif a.next:
        code, msg = advance(root, n)
    else:
        code, msg = 0, show(root, n)
    print(msg)
    return code


if __name__ == "__main__":
    sys.exit(main())
