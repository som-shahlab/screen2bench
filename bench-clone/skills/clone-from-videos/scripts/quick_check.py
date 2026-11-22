#!/usr/bin/env python3
"""quick_check.py PROJECT [--port N] [--fast]: the solo path's one check, in one command.

Starts the clone with the contract's `start` command on a free port, then runs:
  check_env     determinism, answer leaks, clean render;
  seed          the first 3 records of every list in the reset state have each sub-list another record fills
                (seed_check.py: an empty Home Meds or Results tab on the record agents open first);
  tasks         RED when two tasks' eval sets are identical (one end state graded twice; --fast too), or when
                fewer tasks than the brief's recorded-work stubs exist and STATUS.md does not name the missing ones;
  walk_golden   every task: golden by clicks passes, empty floor and navigate-only fail, generated wrong answers fail;
  contract      reset, then `golden <id>` exits 0 and `eval` prints `<id> PASS`, for every task;
  check_tasks   no task's evals credit another task's work (a task that includes another declares it), and no
                goal states a laterality or sex its own record holds otherwise (RED); goal grounding WARNs;
  stub          every screens.md screen rendered: RED when it shows too little of its recorded interface text or draws
                too few elements (compare_sheet.STUB_*), worst screens named;
  look          the same renders scored against their recorded key frames (layout, colour, text; compare_sheet.py),
                every screen under LOOK_BELOW named with its sheet to open; RED when a recorded screen type has no
                compare sheet, the build's mean score is under 0.2 (a blank app), or the recorded screens' mean
                layout+colour score is under VISUAL_TARGET (every screen under it named, furthest first, with all of
                frame_spec's px/hex differences); writes the sheets;
  style         every screens.md screen's recorded labels measured on its render: text and background colour,
                text size (WARN, worst first), missing tables (RED) (style_diff.py --brief);
  reach         every screens.md route a click from / reaches (RED: a recorded screen type no click reaches); its
                reach walk gets what is left of QUICK_WALL_S, so the whole check stays under 9.5 minutes;
  states        (WARN only) each listed screen's recorded states the clone can show (state_check.py; prep packets): a tab a
                key frame shows selected works and the route opens on the recorded one; a dialog the recording
                draws over a window closes onto that window, one the recording opens over the route opens by a click;
  review        RED until the fidelity review has run (references/fidelity_review.md) and every critic item is
                marked applied or skipped; --fast checks only the marking
  inert         (--fast too) a recorded form primary button that does nothing while its label names a screen the clone
                builds: RED naming that screen; a link-drawn value whose field names one: WARN (dead_controls.py
                --inert); a timeout or crash: WARN
  privacy_gate  deid_scan (tree + history), carry_over, surrogate origin, secrets (in parallel with the rest);
  text coverage recorded interface strings the code lacks, per screen (text_coverage.py; WARN only, never RED).
--fast runs walk_golden --changed only (the goldens a change touched): for the loop of fixing a task. A full check
runs every step again (several minutes), so run it once at the end of a stage, not after each fix,
and run in the background (Bash run_in_background) while you keep building, and act on its result when it reports (it stays under 9.5 minutes). Re-run it only after a commit that changed what its REDs measure.
Prints every RED step (most blocking first), the coverage lines (and every waiver, which the status file must list as UNVERIFIED), then
`RESULT: GREEN|RED head <sha>`. The same lines go to clone/evidence/quick-<HEAD>.txt, which next.py reads. A dirty
tree is checked as it is; in a full check its privacy_gate is RED (commit first). That result, like a --fast one, goes
to quick-<HEAD>-dirty.txt (-fast.txt) and does not count as HEAD's check. Exit 0 only on GREEN.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stage  # noqa: E402


def stage_now(root: Path) -> int | None:
    """The solo build's stage (stage.py), None on the workflow path."""
    try:
        return stage.current(root) if json.loads((root / "clone" / "config.json").read_text()).get("build_mode") == "solo" else None
    except (OSError, ValueError):
        return None
V = HERE.parents[1] / "verify-benchmark" / "scripts"
RES = re.compile(r"^RESULT: (GREEN|RED|ERROR)\b.*$", re.M)


def run_note(root: Path, name: str, after: int = 2) -> int:
    """Count runs of `name` on this project (git-ignored clone/private/runs.json) and, past `after`, print a note: each
    run's output goes into the build's context, so a re-run pays off when something it checks has changed. Advice,
    not a refusal: a build that is still fixing the look or a RED keeps checking."""
    f = root / "clone" / "private" / "runs.json"
    try:
        n = json.loads(f.read_text()) if f.is_file() else {}
    except (OSError, ValueError):
        n = {}
    n[name] = n.get(name, 0) + 1
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(n))
    if n[name] > after:
        print(f"note: run {n[name]} of {name} on this clone; worth it when you changed what it checks.")
    return n[name]




SLOW_S = 180.0   # a run this long gets the pacing note on the next run, whatever its flag
SECS_KEY = "quick_check_last_secs"


def note_secs(root: Path, t0: float) -> None:
    """Record this run's measured duration in clone/private/runs.json (never fails the check)."""
    f = root / "clone" / "private" / "runs.json"
    try:
        n = json.loads(f.read_text()) if f.is_file() else {}
        n[SECS_KEY] = round(time.time() - t0, 1)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(n))
    except (OSError, ValueError, TypeError):
        pass


def last_secs(root: Path) -> float:
    """The measured duration of the last quick_check run on this clone (0 without one)."""
    try:
        v = json.loads((root / "clone" / "private" / "runs.json").read_text()).get(SECS_KEY)
        return float(v) if isinstance(v, (int, float)) else 0.0
    except (OSError, ValueError, AttributeError):
        return 0.0


def pacing_note(root: Path, fast: bool, k: int) -> str:
    """the pacing note keys on how long the last run took (SLOW_S or more), --fast or not; a third full check
    gets it too."""
    last_s = last_secs(root)
    if last_s >= SLOW_S:
        return (f"note: the last quick_check took {last_s / 60:.1f} minutes; at most one start per 15 minutes, each run "
                "in the background (Bash run_in_background) while you keep building, and act on its result when it "
                "reports.")
    if not fast and k > 2:
        return (f"note: full check {k} of this build; at most one start per 15 minutes, each run in the background (Bash run_in_background) while you keep building, and act on its result when it reports: once every screen type "
                "is written, once before DONE.")
    return ""


def git(root: Path, *a: str) -> str:
    return subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True).stdout.strip()


def free_port(cfg: dict, root: Path | None = None) -> int:
    """A port in the request's range that nothing listens on, leased to this process until it exits
    (port_lease: two checks started at once never pick the same port)."""
    lo, hi = ((cfg.get("ports") or {}).get("range") or [3101, 3199])[:2]
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "verify-benchmark" / "scripts"))
        import port_lease  # noqa: PLC0415
        got = port_lease.lease(root or Path.cwd(), range(int(lo), int(hi) + 1), 1, free=port_lease.connect_free)
        if got:
            return got[0]
    except (ImportError, OSError):
        for p in range(int(lo), int(hi) + 1):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", p)) != 0:
                    return p
    raise SystemExit("quick_check: no free port in the request's range")


def wait_up(url: str, proc: subprocess.Popen, secs: float = 30) -> bool:
    end = time.time() + secs
    while time.time() < end and proc.poll() is None:
        try:
            urllib.request.urlopen(urllib.request.Request(url + "/__bench/state", headers={"X-Bench": "1"}), timeout=2).read()
            return True
        except OSError:
            time.sleep(0.3)
    return False


def check(name: str, cmd: list[str], root: Path, timeout: int = 1200, raw: list | None = None) -> tuple[str, list[str]]:
    """(GREEN|RED, lines to show) from a script that prints `RESULT:` (or exits non-zero); raw gets every output line."""
    try:
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=timeout)
        out, rc = r.stdout + r.stderr, r.returncode
        if raw is not None:
            raw += out.splitlines()
    except subprocess.TimeoutExpired:
        return "RED", [f"{name}: timed out after {timeout}s"]
    m = RES.findall(out)
    verdict = "GREEN" if rc == 0 and (not m or m[-1] == "GREEN") else "RED"
    show = [ln for ln in out.splitlines() if ln.startswith(("RED", "RESULT", "log:")) or "waived" in ln]
    lines = show if verdict == "RED" else [l for l in show if "waived" in l]
    if name in ("seed", "style", "states", "check_tasks", "inert"):  # WARN lines are worth seeing whatever the verdict
        lines += [l for l in out.splitlines() if l.startswith("WARN")]
    if name == "reach":  # the count and the secondary screens no click reaches, whatever the verdict
        lines = [l for l in out.splitlines() if l.startswith(("reach:", "WARN", "log:"))] + [l for l in lines if l.startswith("RED")]
    return verdict, [f"{name}: {ln}" for ln in lines]  # whole lines, no truncation


def inert_step(root: Path, base: str) -> tuple[str, list[str]]:
    """A recorded form primary button that does nothing while its label names a built screen (dead_controls.py
    --inert): RED with its lines; a timeout or a crash is WARN, never RED (the probe is advisory about the app, not a
    gate on the checker)."""
    v, lines = check("inert", [sys.executable, str(V / "dead_controls.py"), "--inert", "--base-url", base], root, 120)
    if v == "RED" and not any(ln.startswith("inert: RED ") for ln in lines):
        return "WARN", ["inert: WARN the inert probe did not finish: " + " ".join(lines)[:200]]
    return v, lines


UI_WARN = re.compile(r"^WARN (\S+) (.+?): \S+ (['\"])(.*)\3 appears in no recording frame")


def ui_text_step(root: Path, base: str, fast: bool) -> tuple[str, list[str]]:
    """Interface text on screen that no recording frame shows (check_ui_text.py; --fast: the
    configured routes only, else also every golden-path screen). WARN, never RED. Text the recording never shows is
    wrong text on screen; missing strings alone (text_coverage) cannot reveal it."""
    cmd = [sys.executable, str(V / "check_ui_text.py"), "--base-url", base] + (["--no-golden"] if fast else [])
    try:
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return "WARN", ["ui_text: WARN not run (timed out after 600s)"]
    out = r.stdout + r.stderr
    tot = re.search(r"(\d+) UI string\(s\) checked", out)
    per: dict[str, list[str]] = {}
    for ln in out.splitlines():
        if m := UI_WARN.match(ln):
            per.setdefault(f"{m[1]} {m[2]}", []).append(m[4])
    if not tot:
        return "WARN", [f"ui_text: WARN did not run ({(out.strip().splitlines() or ['no output'])[-1][:160]})"]
    n = sum(map(len, per.values()))
    if not n:
        return "GREEN", []
    lines = [f"ui_text: WARN {n}/{tot[1]} interface strings on screen appear in no recording frame. Text the "
             "recording never shows lowers fidelity as much as missing text: change each to the wording its frame "
             "shows, or drop the tab, column, button or heading the recording never shows (keep one a frame shows "
             "that OCR missed):"]
    for where, ss in sorted(per.items(), key=lambda kv: -len(kv[1])):  # every screen and string
        lines.append(f"  {where}: {len(ss)}: " + " · ".join(ss))
    return "WARN", lines


def recorded_screens(root: Path, reach: tuple[str, list[str]]) -> tuple[str, list[str]]:
    """A WORKFLOW screen kind the recording shows (reach's "RED type": a record's detail and its tabs) that neither a
    click from / nor any golden walk opens is a finish step, never deferred: every recorded screen must be reachable
    by the actions an agent has, or no agent can use it.
    A kind a golden walk lands on counts as reached (reach never picks an option, so a dialog-gated screen would read
    unreachable); tour-only kinds stay reach's deferrable REDs; no screens.md rows while
    the brief has kinds is RED, a reach run that judged nothing (crash, timeout) a WARN."""
    import reach as rc  # noqa: PLC0415
    sys.path.insert(0, str(V))
    from walk_golden import load_touch, route_shape  # noqa: PLC0415
    types = rc.types_of(root) or {sid: {"screens": [sid], "workflow": True} for sid in rc.workflow_ids(root)}
    if not any(v.get("workflow") for v in types.values()):
        return "GREEN", []
    rows = dict(rc.listed(root))
    if not rows:
        return "RED", ["recorded_screens: RED clone/trace/screens.md has no rows, and the recording shows workflow screen "
                       "kinds: list each built screen as `s002 | /route | description`"]
    if not any(ln.startswith("reach: reach: ") and "listed screens reachable" in ln for ln in reach[1]):
        return "WARN", ["recorded_screens: WARN reach gave no verdict (it crashed or timed out)"]
    golden = {r for t in load_touch(root).values() if isinstance(t, dict) for r in t.get("visited") or []}
    kinds = []
    for ln in reach[1]:
        m = re.match(r"reach: RED type (\S+) ", ln)
        v = types.get(m.group(1)) if m else None
        if v and v.get("workflow") and not any(route_shape(rows[s]) in golden for s in v["screens"] if s in rows):
            kinds.append(ln.replace("reach: RED type", "recorded_screens: RED type", 1))
    return ("RED", kinds) if kinds else ("GREEN", [])


def contract_selftest(root: Path, contract: dict, base: str, tasks: list[str]) -> tuple[str, list[str]]:
    red = []
    for tid in tasks:
        r = subprocess.run(f"{contract['golden']} {shlex.quote(tid)} {shlex.quote(base)}", shell=True, cwd=root, capture_output=True, text=True,
                           timeout=600)
        if r.returncode != 0:
            red.append(f"contract: golden {tid} exit {r.returncode}: {(r.stdout + r.stderr).strip().splitlines()[-1:]}")
            continue
        e = subprocess.run(f"{contract['eval']} {shlex.quote(base)}", shell=True, cwd=root, capture_output=True, text=True, timeout=300)
        if not re.search(rf"^{re.escape(tid)}\s+PASS\b", e.stdout, re.M):
            red.append(f"contract: eval after golden {tid} does not print '{tid} PASS'")
    subprocess.run(f"{contract['reset']} {shlex.quote(base)}", shell=True, cwd=root, capture_output=True, timeout=120)
    return ("RED" if red else "GREEN"), red


REPLAYED = ("clone", "evidence", "contract_replay.json")


def wiring_hash(root: Path, contract: dict, tid: str) -> str:
    """sha256 of what the contract's own golden replay adds to walk_golden's walk of the same task: the task file, the
    contract file and every file in the folders of the scripts its commands name (tools/contract.py runs its sibling
    walker). The app is not in it: walk_golden walked the golden path on this app in the same run."""
    import hashlib  # noqa: PLC0415
    h = hashlib.sha256()
    names = {"clone/tasks/" + p.name for p in (root / "clone" / "tasks").glob("*.json") if p.stem == tid}
    names |= {"clone/tasks/" + p.name for p in (root / "clone" / "tasks").glob("*.json") if tid in p.read_text()}
    names.add(str(contract.get("_file", "CONTRACT.json")))
    for cmd in (contract.get(k, "") for k in ("reset", "golden", "eval")):
        for tok in shlex.split(cmd):
            f = (root / tok)
            if tok and f.is_file() and root in f.resolve().parents:
                names |= {str(x.relative_to(root)) for x in f.parent.iterdir() if x.is_file()}
    for n in sorted(names):
        try:
            h.update(n.encode() + b"\0" + (root / n).read_bytes())
        except OSError:
            h.update(n.encode() + b"\0<unreadable>")
    return h.hexdigest()


def contract_step(root: Path, contract: dict, base: str, tasks: list[str], walked: list[str],
                  fast: bool) -> tuple[str, list[str]] | None:
    """`eval` ran on each golden final state inside walk_golden's pass (its `contract:` lines); the contract's
    own `golden` replay runs only for a task with no such line, or whose wiring (wiring_hash) changed since its last
    GREEN replay. --fast reports a failed eval only (None otherwise: the replay is a full check's)."""
    seen = {m[1]: m[2] for m in (re.match(r"^contract: (\S+) (PASS|FAIL)\b", ln) for ln in walked) if m}
    red = [f"contract: {ln.split(' FAIL ', 1)[1]} ({ln.split()[1]})" for ln in walked
           if re.match(r"^contract: \S+ FAIL ", ln)]
    if fast:
        return ("RED", red) if red else None
    f = root.joinpath(*REPLAYED)
    try:
        done = json.loads(f.read_text())
    except (OSError, ValueError):
        done = {}
    want = {t: wiring_hash(root, contract, t) for t in tasks}
    todo = [t for t in tasks if t not in seen or (seen[t] == "PASS" and done.get(t) != want[t])]
    v, more = contract_selftest(root, contract, base, todo)  # with no task it still resets
    bad = {t for t in todo if any(f" {t} " in f"{ln} " or f"'{t} PASS'" in ln for ln in more)}
    done.update({t: want[t] for t in todo if t not in bad})
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(done, indent=1, sort_keys=True))
    red += more
    lines = red or [f"contract: replayed {len(todo)} of {len(tasks)} golden(s) with the contract's own command (the "
                    "others' task file, contract and scripts are unchanged since their GREEN replay); eval ran on each "
                    "golden final state in walk_golden's pass"]
    return ("RED" if red else "GREEN"), lines


PATH = re.compile(r"[A-Za-z_]\w*(?:\[[^\]]*\])*(?:\.[A-Za-z_]\w*(?:\[[^\]]*\])*)*")
FUNCS = {"length", "sort", "contains", "norm", "lower", "keys", "values", "to_string", "join", "max", "min",
         "starts_with", "ends_with", "type", "not_null", "sum", "avg", "map", "reverse", "abs", "floor", "ceil"}


def touched(query: str) -> set[str]:
    """State areas a query reads, as `<first key>.<first named key below it>` (record ids dropped):
    `patients.P2.notes[0].type` -> `patients.notes`, `length(outbox.sent)` -> `outbox.sent`."""
    out = set()
    for m in PATH.finditer(re.sub(r"'[^']*'|`[^`]*`|\"[^\"]*\"", "", query)):
        segs = [x for x in re.sub(r"\[[^\]]*\]", "", m.group()).split(".") if x]
        if not segs or segs[0] in FUNCS or segs[0] in ("true", "false", "null"):
            continue
        named = [x for x in segs[1:] if not re.search(r"\d", x)]
        out.add(segs[0] + ("." + named[0] if named else ""))
    return out


def decision_gaps(root: Path) -> list[str]:
    """Tasks that never check a state area other tasks check (a message sent, a record cleared): a run that does that
    anyway passes."""
    per = {}
    for p in sorted((root / "clone" / "tasks").glob("*.json")):
        try:
            t = json.loads(p.read_text())
        except ValueError:
            continue
        per[t.get("id", p.stem)] = set().union(*[touched(str(e.get("query", ""))) for e in t.get("evals", [])] or [set()])
    lines = []
    for tid, areas in per.items():
        missing = sorted(set().union(*[a for k, a in per.items() if k != tid] or [set()]) - areas)
        if missing:
            lines.append(f"decision_check: WARN {tid} never checks {', '.join(missing)}, which other tasks check: a run "
                         f"that changes it anyway passes. Add an eval for the right direction (it happened, or "
                         f"when the right answer is not to do it, length(...) == `0` && <an outcome the run must produce>, "
                         f"so the eval still needs an action)")
    return lines


def review_open(root: Path, full: bool = False) -> list[str]:
    """A WARN while a fidelity-review diffs file has items neither applied (`- [x]`) nor skipped with a reason (`- [-]`):
    Earlier builds got 264-274 critic items and changed 10-35 lines, so most of the review went unread. On a full check,
    also RED while the review has not run at all: two earlier builds ran quick_check 10-12 times, never next.py's
    review step, and finished without a critic."""
    files = sorted((root / "clone" / "private" / "review").glob("diffs_*.md"))
    if full and not files:
        guide = HERE.parent / "references" / "fidelity_review.md"
        return [f"review: the fidelity review has not run: follow {guide} now (review_pairs.py, then one read-only "
                f"critic per group in parallel, apply and mark every item; the next full check reads the marks). Nothing else "
                f"compares your screens with the recording at full size"]
    from next import capped_items, item_open
    items = [ln for f in files for ln in capped_items(f.read_text(errors="ignore"))]
    open_ = [ln for ln in items if item_open(ln)]
    if not open_:
        return []
    deferred = sum(ln.startswith("- [-]") for ln in open_)
    return [f"review: {len(open_)} of {len(items)} critic items in clone/private/review/diffs_*.md are open"
            + (f" ({deferred} marked `- [-]` with no allowed reason)" if deferred
               else "") + ": apply each and mark it `- [x]`, or mark it `- [-] <why>` with <why> starting \"data value\", "
            "\"already right\", \"already applied\", \"not in the recording\" or \"frame pairing defect\" (anything else, "
            "such as not built, not implemented or deferred, keeps it open); missing regions, controls and icons, and colours, are where clones drift from their "
            "recordings most. Read every diffs file"]


def next_lines(verdict: str, fast: bool, review: str, same: str, dirty: bool = False,
               reach_red: bool = False) -> list[str]:
    """The closing next: lines of a RED check. review: "" (no review RED), "not run" or "open" (items unmarked)."""
    out = []
    if dirty and not fast:  # f20 PA piped checks through tail and lost the mid-output privacy line
        out.append(f"next: commit (bash {V / 'commit_units.sh'} <name> <the folders you changed>) before the next "
                   "full check: a full check on uncommitted files never counts.")
    if verdict != "GREEN" and not fast and same:
        # the same REDs as the last full check: a re-run without a commit spends the build's time on nothing new
        out.append(f"next: the same REDs as the last full check ({same}): re-run the full check only after a commit "
                   "that changed what these REDs measure. Fix the code they name (the reach lines say what a click must "
                   "do) and check it with --fast; a RED that does not move after three fixes changes method "
                   "(references/screen-loop.md)." +
                   (" Never privacy_gate on uncommitted files: commit." if dirty else ""))
    if verdict != "GREEN" and not fast:  # a full check re-run on the same REDs repeats minutes of work
        out.append("next: fix the REDs, checking each fix with --fast (goldens and evals, about a minute). Re-run the "
                   "full check (run in the background (Bash run_in_background) while you keep building, and act on its result when it reports) only after a commit that changed what its REDs measure. "
                   "A RED you tried and could not close goes under UNVERIFIED in STATUS.md "
                   "with the attempts." +
                   (" Never privacy_gate on uncommitted files: commit." if dirty else "") +
                   (" A reach RED is a screen an agent cannot find: try a fix (the click sets the "
                    "screen's route, or the control that opens it moves into the first 720 px) before listing it." if reach_red else ""))
    if review and not fast:
        # the review is never filed under UNVERIFIED: the next line points at its guide or its open items
        guide = HERE.parent / "references" / "fidelity_review.md"
        out.append(f"next: the fidelity review (stage 4): {guide}." if review == "not run" else
                   "next: apply the open critic items in clone/private/review/diffs_*.md and mark each fixed or "
                   "deferred with its reason (the review has run: do not start critics again).")
    return out


def same_reds(ev: Path, head: str, lines: list[str]) -> str:
    """The tag of the latest earlier full check whose RED lines are exactly these, else ''."""
    def red_set(ls) -> set:  # "reach: RED (120s)": the timing differs run to run
        return {re.sub(r" \(\d+s\)$", "", ln) for ln in ls if " RED " in f" {ln} " and not ln.startswith("RESULT")}

    reds = red_set(lines)
    prev = [f for f in ev.glob("quick-*.txt") if "-fast" not in f.stem and f.stem != f"quick-{head}"]
    for f in sorted(prev, key=lambda f: f.stat().st_mtime, reverse=True)[:1]:
        old = red_set(f.read_text(errors="ignore").splitlines())
        if reds and old == reds:
            return f.stem.removeprefix("quick-")
    return ""


def duplicate_tasks(root: Path) -> list[str]:
    """Tasks whose eval sets are identical (h16 tour stubs s011 and s013 checked one end state): the same end state
    graded twice, so the second task adds nothing to the benchmark."""
    seen: dict[frozenset, str] = {}
    lines = []
    for p in sorted((root / "clone" / "tasks").glob("*.json")):
        try:
            t = json.loads(p.read_text())
        except ValueError:
            continue
        # every field that changes what is checked (contains_value, operator, ...), not only the four common ones
        key = frozenset(json.dumps({k: v for k, v in e.items() if k not in _EVAL_PROSE}, sort_keys=True)
                        for e in t.get("evals", []) if isinstance(e, dict))
        tid = t.get("id", p.stem)
        if key and key in seen:
            lines.append(f"tasks: {tid} checks exactly what {seen[key]} checks, so it grades the same end state "
                         f"twice: give it its own record, fact or decision, or drop it")
        seen.setdefault(key, tid)
    return lines


_EVAL_PROSE = {"points", "weight", "description", "name", "id", "label", "category"}


def stub_shortfall(root: Path, n_tasks: int) -> list[str]:
    """RED (a `tasks` line) when the build wrote fewer tasks than the brief has workflow stubs, one end-to-end task per
    recorded workflow, and does not name the stubs it leaves out, with a reason, in STATUS.md (one build wrote 1 task
    from 4 stubs). Segment tasks are gone (one build: 6 of 8 tasks were segments), so one task per stub is enough.
    Given task files (no stubs) are never short."""
    try:
        goals = json.loads((root / "clone" / "private" / "goals.json").read_text())
    except (OSError, ValueError):
        return []
    stubs = [k for k in goals if k.startswith("wf-")]
    status = (root / "STATUS.md").read_text(errors="ignore") if (root / "STATUS.md").is_file() else ""
    named = [k for k in stubs if re.search(rf"\b{re.escape(k)}\b", status)]  # "wf-1" is not "wf-10"
    if n_tasks + len(named) >= len(stubs):
        return []
    return [f"tasks: RED {n_tasks} task(s) for {len(stubs)} recorded workflows ({', '.join(stubs)}): every recorded "
            "workflow needs its end-to-end task (its anchor; task units add the others on other records). Write one per workflow, or name each stub you leave out under Open "
            "questions in STATUS.md with the reason"]


# reach's own wall (reach.WALL_S) keeps one foreground Bash call under its 10-minute cap; inside a full check its walk
# gets what is left of QUICK_WALL_S after the earlier steps and AFTER_REACH_S (reach's browser start and close, its
# checks after the walk, state_check), so the whole check stays under 9.5 minutes; never under REACH_MIN_S
QUICK_WALL_S, AFTER_REACH_S, REACH_MIN_S = 510, 90, 60
BUILD_LOOK_FLOOR = 0.2  # build-mean look score: blank/template <= 0.12, every real build >= 0.25, originals 0.54-0.72
# the recorded screens' mean of compare_sheet layout and colour (no text part) must reach VISUAL_TARGET. This score
# ranks screen pairs in the same order as a visual comparison of the whole screen (structure and visual style);
# original apps sit above the target, builds that kept a plain white shell well under it. Per screen it stays a
# ranking: the original app itself has a third of its screens under 0.35 (a frame mid-transition, a dialog the route does not open).
VISUAL_TARGET = 0.45


def newest(paths) -> float:
    return max((p.stat().st_mtime for p in paths if p.is_file()), default=0.0)


def visual_differences(root: Path, worst: list, shots: dict) -> list[str]:
    """frame_spec's measured differences (px, hex) of each named screen's render against its recorded key frame."""
    import compare_sheet as cs  # noqa: PLC0415
    try:
        import frame_spec  # noqa: PLC0415
        frames = cs.key_frames(root)
    except Exception as e:  # noqa: BLE001 - the RED stands without the details
        return [f"look:   (frame_spec could not run: {type(e).__name__})"]
    out = []
    for v, sid, r in worst:
        out.append(f"look:   {sid} {r['route']} {v:.2f} (layout {r['layout']:.2f}, colour {r['colour']:.2f})")
        try:
            diffs = frame_spec.compare(frames[sid], shots[sid]["png"])["differences"]  # all of them
        except Exception as e:  # noqa: BLE001
            diffs = [f"(not measured: {type(e).__name__})"]
        out += [f"look:     {d}" for d in diffs]
    return out


FAST_LOOK_MAX = 4      # single-screen screens --fast scores per run (no score first, then stale ones)


def app_sig(root: Path) -> str:
    """A cheap signature of app/ as it is on disk (path, size, mtime of every file): a look score stamped with it is
    current while app/ is unchanged, committed or not."""
    import hashlib  # noqa: PLC0415
    h = hashlib.sha1()
    app = root / "app"
    for f in sorted(app.rglob("*")) if app.is_dir() else []:
        if f.is_file() and "node_modules" not in f.parts:
            st = f.stat()
            h.update(f"{f.relative_to(root)}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return h.hexdigest()[:16]


def single_look_step(root: Path, base: str, limit: int = FAST_LOOK_MAX) -> tuple[str, list[str]]:
    """(--fast) the look of single-screen types (scoreboard.single_types: one recorded screen, or the start
    page) whose score is missing or older than app/ as it is now, at most `limit` screens per run (no score first,
    workflow types first). Scored as compare_sheet scores (best key frame) and merged into scores.json, so the
    scoreboard's look floor and the background lane see a number. WARN, never RED: --fast stays the fix loop's check.
    Without it a screen drawn once and never changed would go unscored through every --fast run."""
    import fcntl  # noqa: PLC0415
    import compare_sheet as cs  # noqa: PLC0415
    import scoreboard as sb  # noqa: PLC0415
    d = sb.collect(root)
    listed = dict(cs.screens(root))
    out = root / "clone" / "private" / "compare"
    try:
        old = json.loads((out / "scores.json").read_text())
        old = old if isinstance(old, dict) else {}
    except (OSError, ValueError):
        old = {}
    sig = app_sig(root)
    tf = out / ".single_tried.json"   # a screen that did not render is retried only once app/ changes
    try:
        tried = json.loads(tf.read_text())
        tried = tried if isinstance(tried, dict) else {}
    except (OSError, ValueError):
        tried = {}
    todo = []
    for t, rs in sb.single_types(d).items():
        start = [r for r in rs if r.get("route") and sb._shape(r["route"]) == "/"]
        for r in (rs if len(rs) == 1 else start):
            if r["sid"] not in listed:
                continue   # no screens.md line: the screen-list hold and the look step name those
            o = old.get(r["sid"]) if isinstance(old.get(r["sid"]), dict) else {}
            if (o.get("look") is None or o.get("app_sig") != sig) and tried.get(r["sid"]) != sig:
                todo.append((o.get("look") is not None, not r["wf"], r["sid"]))
    if not todo:
        return "GREEN", []
    todo.sort()
    items = [(sid, listed[sid]) for _, _, sid in todo[:limit]]
    out.mkdir(parents=True, exist_ok=True)
    cl = open(out / ".compare.lock", "a+")   # compare_sheet's lock: one scores.json writer at a time
    try:
        try:
            fcntl.flock(cl, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "WARN", ["look_single: WARN a compare runs now; the single-screen looks wait for the next --fast"]
        shots = cs.shoot(base, items, out, root)
        scores = cs.score_screens(root, items, shots, cs.best_frames(root, items, shots))
        for r in scores.values():
            r["app_sig"] = sig
        cs.save_scores(root, scores, merge=True)
        tried.update({sid: sig for sid, _ in items})
        tf.write_text(json.dumps(tried))
    finally:
        cl.close()
    lines = [f"look_single: scored {len(items)} single-screen screen(s) ({', '.join(s for s, _ in items)})"
             + (f"; {len(todo) - len(items)} more wait for the next --fast" if len(todo) > len(items) else "")]
    if not any((scores.get(sid) or {}).get("layout") is not None for sid, _ in items):
        return "WARN", [f"look_single: WARN none of {len(items)} single-screen screen(s) rendered "
                        f"({', '.join(s for s, _ in items)}): open each route and fix what stops it drawing"]
    rows = {r["sid"]: r for r in d.get("rows") or []}
    low = []
    for sid, _ in items:   # scoreboard.look_floor's floor; also before a walk says the type is built
        sc, r = scores.get(sid) or {}, rows.get(sid) or {}
        if sc.get("layout") is None or sc.get("colour") is None:
            continue
        v, c = (sc["layout"] + sc["colour"]) / 2, r.get("ceil")
        floor = max(sb.LOOK_FLOOR, sb.FLOOR_CEIL * c) if isinstance(c, (int, float)) else sb.LOOK_FLOOR
        if v < floor:
            low.append((v, sid, r.get("type", "?"), floor))
    for v, sid, t, floor in sorted(low):
        lines.append(f"look_single:   {sid} ({t}) visual {v:.2f} under its floor {floor:.2f}: "
                     f"`python3 {HERE / 'compare_sheet.py'} {root} --screens {sid} --pair`, then draw it from its own "
                     "recorded frame: fill what the pair marks missing, keep what matches")
    return ("WARN" if low else "GREEN"), lines


def single_look_safe(root: Path, base: str) -> tuple[str, list[str]]:
    """single_look_step, or a WARN naming why it could not run: it never fails the --fast check."""
    try:
        return single_look_step(root, base)
    except Exception as e:  # noqa: BLE001
        return "WARN", [f"look_single: WARN not scored ({type(e).__name__}: {str(e).splitlines()[0][:120] if str(e) else ''})"]


def param_warnings(items: list[tuple[str, str]], shots: dict) -> list[str]:
    """A WARN per screens.md line whose `:param` route compare_sheet could not fill with a concrete URL (no page of that
    record shape in the reach walk, no record id in /__bench/state that draws it): its screen is never compared."""
    import compare_sheet as cs  # noqa: PLC0415
    return [f"look: WARN {sid} {route}: {shots[sid]}" for sid, route in items
            if isinstance(shots.get(sid), str) and shots[sid].startswith(cs.PARAM_REFUSED)]


def screens_step(root: Path, base: str) -> dict[str, tuple[str, list[str]]]:
    """stub and look from one render of every screens.md screen (compare_sheet.shoot): a score of the clone as it
    runs now, not of sheets left on disk (sheets existing proves nothing about the app as it runs). look is RED when a recorded screen type has no compare sheet (no screens.md
    line, or none of its screens rendered), or when the build's mean score is under BUILD_LOOK_FLOOR (blank and
    template apps score well under it, real builds over it). Per screen the score is no gate (any cut-off fails
    many faithful screens, the original app's own among them): it ranks the screens to open first. Sheets older than the last app change are a WARN, so a late fix never re-REDs a finished build."""
    import compare_sheet as cs  # noqa: PLC0415 - imports this module
    from brief import recorded_types  # noqa: PLC0415
    items = cs.screens(root)
    if not items:
        why = ("no clone/trace/screens.md lines: write them as `s002 | /route | description` (the brief's ### sNNN "
               "ids), then run compare_sheet.py, read the sheets and fix what differs from the recording")
        return {"stub": ("RED", [f"stub: {why}"]), "look": ("RED", [f"look: {why}"])}
    out = root / "clone" / "private" / "compare"
    out.mkdir(parents=True, exist_ok=True)
    # was a compare made after the app last changed? read before this run writes its own sheets
    seen_at = newest(out.glob("sheet_*.jpg"))
    changed_at = newest((root / "app").rglob("*")) if (root / "app").is_dir() else 0.0
    shots = cs.shoot(base, items, out, root)
    scores = cs.score_screens(root, items, shots)
    sig = app_sig(root)   # a full check's scores are current for --fast's single-screen looks too
    for r in scores.values():
        r["app_sig"] = sig
    sheets = cs.write_sheets(root, items, shots, scores)
    stubs = [(sid, r) for sid, r in scores.items() if r["stub"]]
    stubs.sort(key=lambda kv: (kv[1].get("text", 0), kv[1].get("elements", 0)))
    stub = ("RED", [f"stub: {len(stubs)}/{len(items)} screens are stubs, worst first (build each from its image; the "
                    f"missing text is the recorded interface the page should show):"]
            + [f"stub:   {sid} {r['route']}: {r['stub']}" + (f"; missing: {' · '.join(r['missing'])}"
                                                            if r.get("missing") else "") for sid, r in stubs]  # every one, never truncated
            ) if stubs else ("GREEN", [])
    scored = sorted(((r["look"], sid, r) for sid, r in scores.items() if r["look"] is not None), key=lambda x: x[0])
    sheet_of = {sid.strip(): ln.split(":")[0] for ln in sheets for sid in ln.split(": ", 1)[1].split(",")}
    types = recorded_types(root)
    missing = [(t, v["screens"]) for t, v in types.items() if not set(sheet_of) & set(v["screens"])]
    red: list[str] = []
    if missing:
        red.append(f"look: {len(missing)} recorded screen type(s) have no compare sheet, so nothing compares them with "
                   "the recording: give each a line in clone/trace/screens.md (`sNNN | /route | description`) whose "
                   "route renders: " + "; ".join(f"{t} ({', '.join(sc)})" for t, sc in missing))  # every one, never truncated
    rec = [x for x in scored if any(x[1] in v["screens"] for v in types.values())] or scored
    if rec and (bm := sum(x[0] for x in rec) / len(rec)) < BUILD_LOOK_FLOOR:
        red.append(f"look: the build's mean look score is {bm:.2f} over {len(rec)} recorded screens, under "
                   f"{BUILD_LOOK_FLOOR} (a blank or template app scores <= 0.12): build the screens from their frames")
    vis = sorted(((r["layout"] + r["colour"]) / 2, sid, r) for _, sid, r in rec)
    if vis and (vm := sum(x[0] for x in vis) / len(vis)) < VISUAL_TARGET:
        red.append(f"look: the recorded screens' mean layout+colour score is {vm:.2f} over {len(vis)} screens, under "
                   f"{VISUAL_TARGET} (apps that look like their recordings measure 0.57-0.69; a plain shell 0.29-0.41). "
                   f"Every screen under {VISUAL_TARGET}, furthest from its frame first, with what differs (frame's "
                   "value, then yours): fix each and commit")
        red += visual_differences(root, [x for x in vis if x[0] < VISUAL_TARGET], shots)  # every one
    lines = list(red)
    params = param_warnings(items, shots)
    lines += params
    if seen_at < changed_at:
        lines.append("look: WARN the app changed after the last compare sheets; this run wrote fresh ones, so open the "
                     "worst below before you finish")
    if not scored:
        lines.append("look: no screen has a recorded key frame to score against (clone/private/brief.md or "
                     "clone/private/brief/<type>.md `### sNNN ... key frames <video>/<frame>`)")
    else:
        wf = {sid for v in types.values() if v["workflow"] for sid in v["screens"]}
        low = [x for x in scored if x[0] < cs.LOOK_BELOW]
        mean = sum(x[0] for x in scored) / len(scored)
        # every screen under LOOK_BELOW, worst first (the single worst when none is, so a sheet is named)
        lines.append(f"look: mean {mean:.2f} over {len(scored)} screens (a ranking, not a gate); "
                     + (f"every screen under {cs.LOOK_BELOW}" if low else "the one that looks least like its recording")
                     + ", worst first, with its sheet (recording left, clone right):")
        lines += [f"look:   {sid} {r['route']} {lk:.2f} (layout {r['layout']:.2f}, colour {r['colour']:.2f}"
                  + (f", text {r['text']:.2f}" if r["text"] is not None else "") + f") in "
                  f"{root / sheet_of[sid] if sid in sheet_of else '?'}" for lk, sid, r in (low or scored[:1])]
        lines.append("look: open those sheets (Read the .jpg) and fix every visible difference: regions, colours, "
                     "text, density; then commit")
        if low:
            lines.append(f"look: WARN {len(low)} screen(s) under {cs.LOOK_BELOW}, likely the wrong page or a bare one: "
                         + ", ".join(f"{sid}{' (workflow)' if sid in wf else ''}" for _, sid, _ in low))
    look = ("RED" if red else "WARN" if params or seen_at < changed_at or (scored and scored[0][0] < cs.LOOK_BELOW)
            else "GREEN", lines)
    return {"stub": stub, "look": look}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    t_start = time.time()
    ap.add_argument("project")
    ap.add_argument("--port", type=int)
    ap.add_argument("--fast", action="store_true", help="walk_golden --changed only (the goldens a change touched)")
    a = ap.parse_args(argv)
    root = Path(a.project).resolve()
    cfg = json.loads((root / "clone" / "config.json").read_text())
    if not a.fast and (again := same_head(root)):  # one full check per commit; a rerun returns its evidence
        print("\n".join(again[1]))
        return again[0]
    if not a.fast:   # full checks of one repo run one at a time (--fast never waits)
        sys.path.insert(0, str(V))
        from bench_common import full_check_lock  # noqa: PLC0415
        if full_check_lock(root, "quick_check") and (again := same_head(root)):
            print("\n".join(again[1]))
            return again[0]
    if not a.fast:  # the stop hook's finish gate waits while a full check of this root runs (stop_nudge.gate_waits)
        import atexit
        pid = root / "clone" / "private" / ".quick_check.pid"
        pid.parent.mkdir(parents=True, exist_ok=True)
        pid.write_text(str(os.getpid()))
        atexit.register(lambda: pid.unlink(missing_ok=True))
    st = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=normal"], capture_output=True,
                        text=True).stdout  # not git(): its strip() would eat the status column of the first line
    dirty = [ln for ln in st.splitlines() if ln.strip() and not ln.endswith(".pyc")]  # bytecode the server rewrote
    k = run_note(root, "quick_check" + ("_fast" if a.fast else ""), after=4 if a.fast else 99)
    if note := pacing_note(root, a.fast, k):
        print(note)
    import atexit
    atexit.register(note_secs, root, t_start)
    head = git(root, "rev-parse", "--short=7", "HEAD")
    warn = []
    if dirty:
        warn.append(f"WARN dirty: {len(dirty)} file(s) not committed (first: {dirty[0][3:]}): checked as they "
                    f"are on disk, so this result is not HEAD {head}'s; commit, and a run on the clean tree counts")
    contract = json.loads((root / str(cfg.get("contract_file") or "CONTRACT.json")).read_text())
    tasks = sorted(json.loads(p.read_text()).get("id", p.stem) for p in (root / "clone" / "tasks").glob("*.json"))
    port = a.port or free_port(cfg, root)
    base = f"http://127.0.0.1:{port}"
    # de-identification happens at commit (the pre-commit scrub): a privacy verdict on uncommitted files sends the
    # builder renaming values by hand (11-08 live audit), so on a dirty tree the gate waits for the commit
    priv = None if a.fast or dirty else subprocess.Popen(["bash", str(V / "privacy_gate.sh"), str(root)], cwd=root,
                                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                                env={**os.environ, "BENCH_RENDER_REQUIRED": "1"})
    srv = subprocess.Popen(f"{contract['start']} {port}", shell=True, cwd=root, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, start_new_session=True)
    results: dict[str, tuple[str, list[str]]] = {}
    secs: dict[str, float] = {}
    if not tasks:  # tasks written anywhere but clone/tasks are never replayed
        results["tasks"] = ("RED", ["tasks: no clone/tasks/<id>.json, and every check reads the tasks there. Write them "
                                    "there; a folder the request names for them can be a link to it "
                                    "(`ln -s clone/tasks tasks`)"])

    if tasks:
        short = stub_shortfall(root, len(tasks))
        if short and short[0].startswith("tasks: RED"):
            results["tasks"] = ("RED", short)
        else:
            warn += short
    if dup := duplicate_tasks(root):
        results["tasks"] = ("RED", results.get("tasks", ("", []))[1] + dup)
    if rev := review_open(root, full=not a.fast):  # advisory (stage 4's polish), never a RED that holds DONE
        results["review"] = ("WARN", [ln.replace("review: ", "review: WARN ", 1) for ln in rev])

    def timed(name, fn, *args):
        t = time.time()
        results[name] = fn(*args)
        secs[name] = time.time() - t

    try:
        if not wait_up(base, srv):
            results["server"] = ("RED", [f"server: `{contract['start']} {port}` did not answer {base}/__bench/state"])
        else:
            py = sys.executable
            if not a.fast:
                timed("check_env", check, "check_env", [py, str(V / "check_env.py"), "--base-url", base], root)
            # seed rows (home meds, labs, encounters) placed only on the one record each was filmed on leave the other
            # records empty. In --fast too (one state read and one page load, ~2-4 s), so seed WARNs are seen in the
            # fix loop
            timed("seed", check, "seed", [py, str(HERE / "seed_check.py"), "--url", base, "--evidence", str(root)], root)
            # --fast re-walks only the tasks a change touched (walk_golden --changed: a task file, or an app file its
            # last green walk loaded; unsure re-walks all) and skips the contract replay; the full check runs both
            # one replay of each golden serves walk_golden, the contract's eval and check_tasks, instead of
            # three replays per full check
            walked: list[str] = []
            timed("walk_golden", check, "walk_golden", [py, str(V / "walk_golden.py"), "--base-url", base,
                                                        "--contract-eval", contract["eval"]]
                  + (["--changed"] if a.fast else []), root, 1200, walked)
            timed("ui_text", ui_text_step, root, base, a.fast)
            # recorded controls left inert (a form button, a link-blue value with "no recorded behaviour") are
            # found only by clicking them, so --fast runs this too (time-boxed)
            timed("inert", inert_step, root, base)
            if a.fast:   # a full check scores every screen in screens_step
                timed("look_single", single_look_safe, root, base)
            t0 = time.time()
            if (cs := contract_step(root, dict(contract, _file=cfg.get("contract_file") or "CONTRACT.json"), base,
                                    tasks, walked, a.fast)) is not None:
                results["contract"], secs["contract"] = cs, time.time() - t0
            if not a.fast:
                # check_tasks: cross-task credit, and a goal that contradicts the seeded record (an agent stops on
                # such a goal)
                timed("check_tasks", check, "check_tasks", [py, str(V / "check_tasks.py"), "--base-url", base,
                                                            "--quick"], root)
                t = time.time()
                results.update(screens_step(root, base))
                secs["stub"] = secs["look"] = time.time() - t
                # style: each screen's label colours, text sizes and tables against its key frame (style_diff.py)
                timed("style", check, "style", [py, str(HERE / "style_diff.py"), str(root), "--base-url", base,
                                                "--brief"], root)
                # last: it clicks through the app (state reset before each page and after)
                wall = max(REACH_MIN_S, QUICK_WALL_S - AFTER_REACH_S - (time.time() - t_start))
                timed("reach", check, "reach", [py, str(HERE / "reach.py"), str(root), "--base-url", base,
                                                "--timeout", f"{wall:.0f}"], root)
                results["recorded_screens"] = recorded_screens(root, results["reach"])
                # a reference screen can be a state of a listed screen (a tab built as a heading, an editor
                # opening on the wrong tab, a list behind its dialog) that reach passes by its route alone
                timed("states", check, "states", [py, str(HERE / "state_check.py"), str(root), "--base-url",
                                                  base], root)
                # WARN, not RED: on builds it was not tuned on, 0 of its 2 REDs were real (a dialog sharing labels
                # with its window, a panel swap after submit); its lines name the state to open and the fix
                v, ls = results["states"]
                results["states"] = ("WARN" if v == "RED" else v,
                                     [ln.replace("states: RED", "states: WARN", 1) for ln in ls])
    finally:
        try:
            os.killpg(srv.pid, signal.SIGTERM)  # the server's own process group, started above
        except OSError:
            pass
    if priv is not None:
        out, _ = priv.communicate(timeout=1800)
        m = RES.findall(out)
        pv = "GREEN" if priv.returncode == 0 and m and m[-1] == "GREEN" else "RED"
        results["privacy_gate"] = (pv, [f"privacy_gate: {ln}" for ln in out.splitlines()  # whole lines
                                        if pv == "RED" and (ln.lstrip().startswith(("RED", "fix:")) or ln.startswith("RESULT"))])
    if dirty and not a.fast:
        # a dirty tree means privacy_gate cannot run, so a dirty full check is RED, never a SKIP to finish on
        results["privacy_gate"] = ("RED", ["privacy_gate: RED not run on uncommitted files: the commit hook de-identifies "
                                           "at commit. Commit (commit_units), then run quick_check (run in the background (Bash run_in_background) while you keep building, and act on its result when it reports); never rename "
                                           "or shift values by hand"])
    verdict = "RED" if any(v == "RED" for v, _ in results.values()) else "GREEN"  # a WARN never blocks
    lines = warn + [f"{k}: {v}" + (f" ({secs[k]:.0f}s)" if k in secs else "") for k, (v, _) in results.items()]
    lines += [ln for _, (_, ls) in results.items() for ln in ls]
    if not a.fast:
        # recorded interface text the code lacks: WARN, never RED (OCR noise); the fix round adds what a screen shows
        from text_coverage import WARN_BELOW, coverage  # noqa: PLC0415
        cov = coverage(root, root / "clone" / "private" / "packets")
        lines.append(f"text_coverage: {'WARN' if cov['coverage'] < WARN_BELOW else 'OK'} {cov['found']}/{cov['total']} "
                     f"recorded interface strings in the code ({cov['coverage']:.0%}); add each missing one where its "
                     f"screen shows it (OCR text: write the word the tile shows, e.g. a misread 'Allergles' is "
                     f"'Allergies'; skip one no tile shows):")
        for sid, v in sorted(cov["screens"].items(), key=lambda kv: -len(kv[1]["missing"])):  # all of them
            if v["missing"]:
                lines.append(f"  {sid} missing {len(v['missing'])}/{v['total']}: " + " · ".join(v["missing"]))
    # decision_gaps is not printed: it pushed evals onto tasks whose goals fix no decision; a check that
    # wrong runs must fail covers the real risk
    tag = head + ("-fast" if a.fast else "") + ("-dirty" if dirty else "")
    scope = ("--fast: walk_golden --changed with the contract's eval, ui_text on the routes, inert controls, the look of single-screen types; the contract's golden replay, check_env, stub, look of the rest, style, reach, states, privacy_gate and text "
             "coverage not run" if a.fast else "quick_check: check_env, seed, walk_golden, contract, stub, look, style, reach, "
             "states, privacy_gate, text coverage, ui_text, inert controls; route fidelity and the full control sweep not run")
    ev = root / "clone" / "evidence"
    rv = results.get("review", ("", []))[1] if stage_now(root) in (None, 4) else []  # stage 4's review only
    review = ("not run" if any("has not run" in r for r in rv) else "open") if rv else ""
    lines += next_lines(verdict, a.fast, review, same_reds(ev, head, lines) if not a.fast else "", bool(dirty),
                        any(ln.startswith("reach:") and " RED" in ln for ln in lines))
    lines.append(f"RESULT: {verdict} head {tag} tasks {len(tasks)} ({scope})")
    ev.mkdir(parents=True, exist_ok=True)
    (ev / f"quick-{tag}.txt").write_text("\n".join(lines) + "\n")
    (ev / f"quick-{tag}.json").write_text(json.dumps({
        "verdict": verdict, "head": head, "tag": tag, "fast": a.fast, "dirty": bool(dirty), "tasks": len(tasks),
        "metrics": metrics(lines),
        "steps": {k: {"verdict": v, "lines": ls} for k, (v, ls) in results.items()}}, indent=1))
    print("\n".join(summary(results, verdict, lines, ev / f"quick-{tag}.txt", root, now=stage_now(root))))
    return 0 if verdict == "GREEN" else 1


def same_head(root: Path) -> tuple[int, list[str]] | None:
    """(exit code, summary) of the full check that already covers HEAD (its commit, or only notes changed since, on a
    clean tree), else None. A full check takes minutes, and on an unchanged commit (a STATUS.md edit, a re-read of
    REDs) its result cannot change, so it is printed again instead."""
    st = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=normal"],
                        capture_output=True, text=True).stdout
    if any(ln.strip() and not ln.endswith(".pyc") and not stage.NOTES.search(ln[3:]) for ln in st.splitlines()):
        return None
    txt = stage.cover(root)
    js = txt.with_suffix(".json") if txt is not None else None
    if js is None or not js.is_file():
        return None
    d = json.loads(js.read_text())
    results = {k: (v.get("verdict", "RED"), v.get("lines") or []) for k, v in (d.get("steps") or {}).items()}
    lines = txt.read_text(errors="replace").splitlines()
    verdict = d.get("verdict", "RED")
    out = summary(results, verdict, lines, txt, root, now=stage_now(root))
    out.insert(1, f"same commit: the full check of {d.get('head', '?')} covers HEAD (only notes changed since), so "
                  "it was not run again; change the app, the tasks or the seed and commit to check again")
    return (0 if verdict == "GREEN" else 1), out


# what the builder reads: the verdict first, one line per RED step in the order that decides scorability
# (every RED step, no line cap); every detail stays in the evidence file, so the output stays short
ORDER = ("server", "tasks", "walk_golden", "contract", "check_tasks", "check_env", "privacy_gate", "recorded_screens",
         "reach", "review", "inert",
         "seed", "ui_text", "look", "look_single", "stub", "style", "states")


def metrics(lines: list[str]) -> dict:
    """The fidelity numbers stage.py compares across stages (a step can stay RED and still get much worse)."""
    out = {}
    m = next((re.search(r"mean (\d\.\d\d) over (\d+)", ln) for ln in lines if ln.startswith("look: mean ")), None)
    if m:
        out["look_mean"], out["look_screens"] = float(m[1]), int(m[2])
    m = next((re.search(r"(\d+)/(\d+) recorded interface strings", ln) for ln in lines
              if ln.startswith("text_coverage:")), None)
    if m:
        out["text_found"], out["text_total"] = int(m[1]), int(m[2])
    return out


def fidelity_line(lines: list[str]) -> str:
    """One line of the fidelity numbers a full check measured: the look mean with the worst screen's sheet, and the
    recorded interface text the code has, with the screen that lacks most."""
    parts = []
    mean = next((re.search(r"mean (\d\.\d\d) over (\d+)", ln) for ln in lines if ln.startswith("look: mean ")), None)
    if mean:
        worst = next((ln.removeprefix("look:").strip() for ln in lines if ln.startswith("look:   s")), "")
        parts.append(f"look mean {mean[1]} over {mean[2]} screens" + (f", worst {worst}" if worst else ""))
    cov = next((re.search(r"(\d+)/(\d+) recorded interface strings", ln) for ln in lines
                if ln.startswith("text_coverage:")), None)
    if cov:
        miss = next((ln.split(":")[0].strip() for ln in lines if re.match(r"  s\d+ missing ", ln)), "")
        parts.append(f"recorded text {cov[1]}/{cov[2]}" + (f" (most missing: {miss})" if miss else ""))
    return ("fidelity: " + "; ".join(parts) + ": open the worst sheet and add the missing text the screens show") \
        if parts else ""  # no truncation


def summary(results: dict, verdict: str, lines: list[str], txt: Path, root: Path,
            now: int | None = None) -> list[str]:
    """now: the build's stage (stage.py); a RED step that belongs to a later stage is listed as later, not to fix now."""
    res = next((ln for ln in lines if ln.startswith("RESULT:")), f"RESULT: {verdict}")
    head = [res.split(" (")[0]]
    later = []
    if now is not None:
        later = [k for k, (v, _) in results.items() if v == "RED" and stage.STEP_STAGE.get(k, 0) > now]
        # an earlier stage's own step still holds, unless deferred (so a deferred reach is not still "fix reach
        # first" while --next passes)
        held = {k for st in stage.STAGES[:now] for k in st[2]} - stage.deferred(root)
        decide = [k for k, (v, _) in results.items() if v == "RED" and k not in later and
                  (k in stage.finish_steps(root) or k in held)]
        head.append(f"stage {now}: " + (f"fix {', '.join(decide)} first (hard gates: they decide DONE)" if decide
                                       else "its hard gates are GREEN (other REDs are a to-do list): commit, then "
                                       "stage.py --next"))
    head += [ln for ln in lines if ln.startswith("WARN dirty")]  # the run is not HEAD's: say so in full
    tail = [f"details: {txt.relative_to(root)} (read it for each RED's fix)"]
    # the advice that keeps builds out of a rerun loop on the same REDs and the
    # fidelity numbers (look, recorded text) stay in the summary, not only in the evidence file
    nxt = [ln for ln in lines if ln.startswith("next: ")]
    nxt = next((ln for ln in nxt if "same REDs" in ln), nxt[0] if nxt else "")
    if nxt:
        tail.insert(0, nxt)
    fid = fidelity_line(lines)
    if fid:
        tail.insert(0, fid)
    warns = [k for k, (v, _) in results.items() if v == "WARN"] + [
        ln.split(":")[0].removeprefix("WARN ") for ln in lines if ln.startswith("WARN ") and not ln.startswith("WARN dirty")]
    if warns:
        tail.insert(0, f"WARN (advisory): {', '.join(dict.fromkeys(warns))}")
    if later:
        tail.insert(0, f"later stages (not now): {', '.join(later)}")
    reds = sorted((k for k, (v, _) in results.items() if v == "RED" and k not in later),
                  key=lambda k: ORDER.index(k) if k in ORDER else len(ORDER))
    body = []
    for k in reds:  # every RED step, most blocking first, each line whole
        ls = [ln for ln in results[k][1] if ln.strip()]
        # reach puts count and WARN lines before its RED lines; show the RED and its fix, not a count
        first = next((ln for ln in ls if re.match(rf"{k}: RED\b", ln) or " RED " in f" {ln} "), ls[0] if ls else f"{k}: RED")
        first = first if first.startswith(f"{k}:") else f"{k}: {first}"
        n = len(results[k][1])
        body.append(first + (f" (+{n - 1} more in the details file)" if n > 1 else ""))
    return head + body + tail


if __name__ == "__main__":
    sys.exit(main())
