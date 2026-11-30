#!/usr/bin/env python3
"""scoreboard.py <project>: one compact table of where the clone stands, read from the newest outputs already on disk.

$0, read-only, seconds: it runs no check, starts no server and writes nothing (git runs with GIT_OPTIONAL_LOCKS=0).
  per screen    reached: the reach walk on HEAD (clone/evidence/built-<sha>.json; `~` = a walk of an older commit, `code` =
                a `// Tnn` marker but no walk yet, `-` = nothing built); look, text, layout, colour: the newest
                compare_sheet scores (clone/private/compare/scores.json) against each screen's target; struct: the open
                items under `### Structural` in clone/private/review/<sid>.md (a `- [x]` item is closed; `-` = not
                reviewed); critic: clone/private/review/<sid>.critic.md, written by a fresh critic (`ok` = it lists no
                structural item, a number = the items it found);
  per workflow  a task (matched by the workflow it names, as the work list does; a task naming none covers nothing), its golden replay (walk_golden, contract) and its
                evals proven (check_tasks), from the full quick_check covering HEAD (clone/evidence/quick-<sha>.txt);
  time          minutes since the build started against the time the request states (clone/private/request.txt), as
                information;
  Next          one line, objective gaps first: an unbuilt or unreached workflow screen; a workflow without a task (or
                whose golden or evals are RED); open seed items on HEAD's records; the workflow screen furthest below
                its look or text target (the per-screen loop); then the same two for secondary screens; then the
                self-listed structural items, the screens not reviewed, the critic. An item Next named at the last
                STUCK stops with no gain (clone/.hooks/holds.json "next_hist", written by the Stop hook) gives way to
                the one after it, once; a reach item (or the walk item) gives way to the per-screen loop instead,
                and does so at every stop while the newest reach log reports a page or time limit.
Targets: look 0.57 and text 0.90, or per screen from clone/private/ceilings.json ({"sNNN": {"look": c, "text": c}},
the instrument run between two recorded frames of the screen): look clamp(0.90 c, 0.35, 0.69), text
clamp(0.95 c, 0.80, 0.95). It prints ids and numbers only (screen, type and workflow ids), never a route, label or
value, and stays under MAX_CHARS. The scoreboard is information, never a refusal.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

LOOK_TARGET, TEXT_TARGET = 0.57, 0.90
LOOK_CLAMP, TEXT_CLAMP = (0.35, 0.69), (0.80, 0.95)
MAX_CHARS = 4000
TYPE_LINE = re.compile(r"^- (T\d{2}) · (workflow|secondary) ·", re.M)
SCREEN_HEAD = re.compile(r"^### (s\d{3})\b", re.M)
WORKFLOW = re.compile(r"^(?:- |### )(\S+) · workflow · (\d+) steps", re.M)
MARK = re.compile(r"(?://|/\*|\{/\*|<!--|#)\s*(T\d{2})\b")
APP_SUFFIX = (".js", ".jsx", ".ts", ".tsx", ".html", ".css", ".py", ".vue", ".svelte")
ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*\S)")
CLOSED = re.compile(r"^(\[[xX]\]|~~)")
NONE_ITEM = re.compile(r"^\(?(none|nothing)\b", re.I)
HEADING = re.compile(r"^#{1,6}\s")
STRUCT_HEAD = re.compile(r"^#{2,4}\s*structural\b", re.I)
GAP_RANKS = ("unreached", "workflow", "seed", "target")   # the objective gaps (the stop hook re-prompts on these)
LOOP_FIRST = 3   # workflow screens whose loop items rank before secondary reach
SEED_PATHS = ("app", "data", "actions", "src", "lib", "server.py", "server.js", "seed_data.py")   # the records a seed check reads
STUCK = 3   # stops in a row naming one item with no gain before Next names the one after it
WORN_WINDOW = 12  # the stops _worn looks back over
REACH_LIMIT = re.compile(r"(?m)^(?:WARN )?(page|time|server)(?: limit| lost):")   # reach.py's walk-log lines for a cut walk


# ---------------------------------------------------------------- reading
def _git(root: Path, *args) -> tuple[int, str]:
    try:
        r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=30,
                           env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
        return r.returncode, r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def _json(p: Path):
    try:
        return json.loads(p.read_text(errors="replace"))
    except (OSError, ValueError):
        return None


def screens(root: Path) -> list[tuple[str, str, bool]]:
    """(screen id, type id, workflow?) for every recorded screen in the brief, workflow types first, brief order."""
    try:
        text = (root / "clone" / "private" / "brief.md").read_text(errors="replace")
    except OSError:
        return []
    types = TYPE_LINE.findall(text)
    out, seen = [], set()
    for t, kind in [x for x in types if x[1] == "workflow"] + [x for x in types if x[1] != "workflow"]:
        try:
            body = (root / "clone" / "private" / "brief" / f"{t}.md").read_text(errors="replace")
        except OSError:
            body = ""
        for sid in dict.fromkeys(SCREEN_HEAD.findall(body)):
            if sid not in seen:
                seen.add(sid)
                out.append((sid, t, kind == "workflow"))
    return out


def _covers(root: Path, head: str, sha: str, paths: tuple[str, ...]) -> bool:
    """sha is HEAD, or an ancestor of it with no change under paths since."""
    if not sha or not head or not re.fullmatch(r"[0-9a-f]{7,40}", sha):   # a commit id, never an option
        return False
    if head.startswith(sha) or sha.startswith(head):
        return True
    return (_git(root, "merge-base", "--is-ancestor", sha, "HEAD")[0] == 0
            and _git(root, "diff", "--quiet", sha, "HEAD", "--", *paths)[0] == 0)


def crawl(root: Path, head: str) -> tuple[dict, bool, str]:
    """(types verdict, on HEAD?, file name) of the newest reach walk (built-<sha>.json): the newest one covering HEAD (no
    app/ change since), else the newest of any commit; ({}, False, '') without one."""
    files = sorted((root / "clone" / "evidence").glob("built-*.json"), key=lambda f: -f.stat().st_mtime)
    docs = []
    for f in files:
        d = _json(f)
        if isinstance(d, dict) and isinstance(d.get("types"), dict):
            docs.append((f, d))
    for f, d in docs:
        if _covers(root, head, str(d.get("head") or f.stem.removeprefix("built-")), ("app",)):
            return d["types"], True, f.name
    return (docs[0][1]["types"], False, docs[0][0].name) if docs else ({}, False, "")


def markers(root: Path) -> set[str]:
    out: set[str] = set()
    app = root / "app"
    for f in app.rglob("*") if app.is_dir() else []:
        if f.is_file() and f.suffix in APP_SUFFIX and "node_modules" not in f.parts:
            try:
                out |= set(MARK.findall(f.read_text(errors="replace")))
            except OSError:
                continue
    return out


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def targets(root: Path) -> dict[str, tuple[float, float]]:
    """sid -> (look target, text target) from clone/private/ceilings.json; a screen it does not list gets the defaults."""
    d = _json(root / "clone" / "private" / "ceilings.json")
    out = {}
    for sid, c in (d.items() if isinstance(d, dict) else []):
        if not isinstance(c, dict):
            continue
        lk, tx = c.get("look"), c.get("text")
        out[str(sid)] = (_clamp(0.90 * lk, *LOOK_CLAMP) if isinstance(lk, (int, float)) else LOOK_TARGET,
                         _clamp(0.95 * tx, *TEXT_CLAMP) if isinstance(tx, (int, float)) else TEXT_TARGET)
    return out


def structural(p: Path) -> int | None:
    """Open items under the file's `### Structural` heading (a `- [x]` or struck item is closed, `- none` is none);
    None without the file or without that heading (a file of other notes is not a review)."""
    try:
        lines = p.read_text(errors="replace").splitlines()
    except OSError:
        return None
    n, inside, found = 0, False, False
    for ln in lines:
        if HEADING.match(ln):
            inside = bool(STRUCT_HEAD.match(ln))
            found = found or inside
            continue
        m = ITEM.match(ln) if inside else None
        if m and not CLOSED.match(m.group(1)) and not NONE_ITEM.match(m.group(1)):
            n += 1
    return n if found else None


def workflows(root: Path) -> list[str]:
    """The recorded workflows: quick_prepare's `wf-*` goal stubs, else the brief's workflow lines (worklist.py)."""
    g = _json(root / "clone" / "private" / "goals.json")
    wf = [k for k in g if str(k).startswith("wf-")] if isinstance(g, dict) else []
    if wf:
        return wf
    try:
        return list(dict.fromkeys(v for v, _ in WORKFLOW.findall(
            (root / "clone" / "private" / "brief.md").read_text(errors="replace"))))
    except OSError:
        return []


def tasks(root: Path) -> list[dict]:
    seen, out = set(), []
    for d in (root / "tasks", root / "clone" / "tasks"):
        for f in sorted(d.glob("*.json")) if d.is_dir() else []:
            if f.resolve() in seen:
                continue
            seen.add(f.resolve())
            t = _json(f)
            out.append({"keys": {f.stem, str(t.get("id") or f.stem) if isinstance(t, dict) else f.stem},
                        "workflow": t.get("workflow") if isinstance(t, dict) and isinstance(t.get("workflow"), str) else None,
                        "golden": t.get("golden") if isinstance(t, dict) and isinstance(t.get("golden"), list) else None,
                        "evals": len(t["evals"]) if isinstance(t, dict) and isinstance(t.get("evals"), list) else 0,
                        "port": isinstance(t, dict) and t.get("origin") == "port"})
    return out


def full_check(root: Path) -> tuple[dict, bool]:
    """({step: {"verdict", "lines"}}, on HEAD?) of the full quick_check covering HEAD; ({}, False) without one."""
    import stage
    try:
        txt = stage.cover(root)
    except Exception:  # noqa: BLE001 - a read never fails the scoreboard
        txt = None
    if txt is None:
        return {}, False
    d = _json(txt.with_suffix(".json"))
    steps = d.get("steps") if isinstance(d, dict) else None
    if isinstance(steps, dict):
        return {k: v for k, v in steps.items() if isinstance(v, dict)}, True
    return {k: {"verdict": v, "lines": []} for k, v in stage.verdicts(txt).items()}, True


def _task_verdict(steps: dict, names: tuple[str, ...], keys: set[str], all_keys: set[str]) -> str:
    """GREEN / RED / '-' for one task over the named steps: a RED step counts against the task its lines name, or
    against every task when they name none."""
    got = [steps[n] for n in names if n in steps]
    if not got:
        return "-"
    for s in got:
        if s.get("verdict") != "RED":
            continue
        text = " ".join(str(x) for x in s.get("lines") or [])
        named = {k for k in all_keys if k and k in text}
        if not named or named & keys:
            return "RED"
    return "GREEN"


def stated_minutes(root: Path) -> float | None:
    """The build time the request states (clone/private/request.txt), else clone/config.json budget_min."""
    import prompt_intake
    import stage
    try:
        low = (root / "clone" / "private" / "request.txt").read_text(errors="replace").lower()
        found = [float(m.group(1)) * (60 if m.group(2).startswith("h") else 1)
                 for m in prompt_intake.BUDGET.finditer(low)]
        if found:
            return max(found)
    except OSError:
        pass
    return stage.budget(root)


def seed_gap(root: Path, head: str) -> dict:
    """{"n": open items, "file": name} of the newest seed check (clone/evidence/seed-<sha>.json) when it covers HEAD's
    records (its commit, or an ancestor with no change under SEED_PATHS since, nothing uncommitted); n 0 otherwise."""
    files = sorted((root / "clone" / "evidence").glob("seed-*.json"), key=lambda f: -f.stat().st_mtime)
    for f in files:
        d = _json(f)
        if not (isinstance(d, dict) and isinstance(d.get("open"), list)):
            continue
        n = sum(1 for x in d["open"] if isinstance(x, dict))
        sha = str(d.get("head") or f.stem.removeprefix("seed-"))
        if d.get("dirty"):   # a check of uncommitted records is no verdict; an older clean one may be
            continue
        if n and _covers(root, head, sha, SEED_PATHS):
            return {"n": n, "file": f.name}
        break
    return {"n": 0, "file": ""}


def next_hist(root: Path) -> list:
    """[[item, progress], ...] the Stop hook recorded each time it showed Next (read only here)."""
    h = (_json(root / "clone" / ".hooks" / "holds.json") or {})
    h = h.get("next_hist") if isinstance(h, dict) else None
    return [x for x in h if isinstance(x, list) and len(x) == 2] if isinstance(h, list) else []


def reach_limit(root: Path) -> str:
    """'page' or 'time' when the newest reach log (clone/evidence/reach-*.log) says its walk stopped at that limit."""
    try:
        f = max((root / "clone" / "evidence").glob("reach-*.log"), key=lambda p: p.stat().st_mtime, default=None)
        m = REACH_LIMIT.search(f.read_text(errors="replace")) if f else None
    except OSError:
        return ""
    return m.group(1) if m else ""


FINISH_LEAD_MIN = 15.0   # the final reach walk and the per-task rechecks start this long before the finish
VERIFY_FRAC = 0.55       # tasks exist and no validator started by this share of the time cap -> it tops the tasks
FIX_FIRST = re.compile(r"(?m)^(?:RED\s+)?Fix first:\s*(.*\S)")   # reach.py's last line
FIX_FIRST_WALKS = 3   # the walk that named it plus 2 that did not clear it, then it is demoted
SID = re.compile(r"\bs\d{3}\b")


def clock(root: Path) -> tuple[float, float] | None:
    """(minutes, cap minutes) of the run: the launcher's budget file (holds.spend: <project>/.budget.json minutes and
    cap_min), else the build's own clock against the stated time; None when neither is known."""
    try:
        sp = _spend(Path(root)) if _spend else None
        if sp and float(sp.get("cap_min") or 0) > 0:
            return float(sp.get("minutes") or 0), float(sp["cap_min"])
        import stage
        m, b = stage.minutes(Path(root)), stated_minutes(Path(root))
        return (float(m), float(b)) if m is not None and b else None
    except Exception:  # noqa: BLE001
        return None


def finish_minute(root: Path, cap: float) -> float:
    """The wall minute of the finish (holds.run_out): CLOSE_RESERVE_MIN before the launcher's cap, else LATE_FRAC of
    the stated time."""
    sp = _spend(Path(root)) if _spend else None
    if sp and float(sp.get("cap_min") or 0) > 0:
        return cap - _CLOSE_RESERVE_MIN
    return _LATE_FRAC * cap


def room_min(root: Path) -> float | None:
    """Wall minutes left before the finish; None without a clock."""
    c = clock(root)
    return None if c is None else finish_minute(root, c[1]) - c[0]


def finish15(root: Path) -> bool:
    """True from FINISH_LEAD_MIN minutes before the finish on."""
    r = room_min(root)
    return r is not None and r <= FINISH_LEAD_MIN


def ff_live(d: dict) -> bool:
    """Whether the Fix first line still counts: always before finish-15; from finish-15 on only when its first
    screen's type has ZERO visible screens, every one of its screens carrying a walk class other than visible (a type
    no agent can see from the first screen scores nothing, even in the last minutes)."""
    ff = d.get("fix_first") or {}
    if not (ff.get("item") or ff.get("line")):
        return False
    if not d.get("finish15"):
        return True
    rows = d.get("rows") or []
    t = next((r["type"] for r in rows if r.get("sid") == ff.get("item")), None)
    mine = [r for r in rows if t is not None and r.get("type") == t]
    return bool(mine) and all(r.get("vis") and r["vis"] != "visible" for r in mine)


def _ff_item(rest: str) -> str:
    return (SID.findall(rest) or [rest.split(";")[0].strip()])[0] if rest else ""


def fix_first(root: Path) -> dict:
    """The newest reach walk's Fix first line: {"line", "item" (its first screen id, else its first entry),
    "file", "walks" (how many walks in a row, newest back, named that same first item)}; {} without one. Read from
    the reach logs (reach-*.log, its last RED line), else (when the line went to stdout only) from the walks'
    built-<sha>.json "visibility"."fix_first_line"."""
    ev = Path(root) / "clone" / "evidence"
    for pat, get in (("reach-*.log", lambda f: (FIX_FIRST.findall(f.read_text(errors="replace")) or [""])[-1]),
                     ("built-*.json", lambda f: FIX_FIRST.findall(str(((_json(f) or {}).get("visibility") or {})
                                                                         .get("fix_first_line") or "")) or [""])):
        try:
            files = sorted(ev.glob(pat), key=lambda f: -f.stat().st_mtime)
        except OSError:
            files = []
        seq = []
        for f in files:
            try:
                rest = get(f)
            except (OSError, AttributeError):
                continue
            rest = rest[-1] if isinstance(rest, list) else rest
            seq.append((f, rest))
        if not any(r for _, r in seq):
            continue
        f0, r0 = seq[0]
        if not r0:   # the newest walk has no Fix first line: nothing is to fix first
            return {}
        out = {"line": "RED Fix first: " + r0, "item": _ff_item(r0), "file": f0.name, "walks": 1}
        for _, r in seq[1:]:
            if _ff_item(r) != out["item"]:
                break
            out["walks"] += 1
        return out
    return {}


def open_types(d: dict, unmeasured: bool = False) -> list[str]:
    """The screen types still open: a screen with no code, one the walk does not show (not reached, or a
    visibility class other than visible), a type whose best screen is below its look target, or a type in a critic
    group with an open item. Workflow types first. With unmeasured (fanout --fix), a type no screen of which has a
    look score yet is open too: a fix pass that skips it as "at target" leaves a never-compared screen unrepaired."""
    by: dict[str, list] = {}
    for r in d.get("rows") or []:
        by.setdefault(r["type"], []).append(r)
    crit = set(d.get("critic_open") or ())
    out = []
    for t, rs in by.items():
        looks = [r["look"] for r in rs if r["look"] is not None]
        if (any(r["reach"] in ("-", "no", "no~") for r in rs) or any(r.get("vis") and r["vis"] != "visible" for r in rs)
                or (looks and max(looks) < min(r["look_t"] for r in rs)) or (unmeasured and not looks) or t in crit):
            out.append((not any(r["wf"] for r in rs), t))
    for esc in ff_escalated(d).get("types") or []:   # the Fix-first entry's types, for their groups' units
        if esc in by and esc not in {t for _, t in out}:
            out.append((not any(r["wf"] for r in by[esc]), esc))
    # every single-screen type MEASURED below its look floor (look_floor; an unscored one waits for its score,
    # quick_check --fast takes it) gets a unit, so a screen far under its floor is never left unsent
    for f in look_floor(d):
        if (below_floor(f) and f["type"] in by and f["type"] not in {t for _, t in out}):
            out.append((not f["wf"], f["type"]))
    return [t for _, t in sorted(out)]


LOOK_FLOOR = 0.45      # a single-screen type's best screen needs visual (layout+colour)/2 at least this
FLOOR_CEIL = 0.60      # ... and at least this share of its recording's own look ceiling (ceilings.json);
                       # a higher share (.9) put every single screen of a real build under it, the best ones too


def _shape(u: str) -> str:
    """A route's shape: path only, record ids and :params as '*' (so /items/7 and /items/:id match)."""
    p = re.sub(r"^[a-z]+://[^/]+", "", str(u or "")).split("?")[0].split("#")[0].rstrip("/") or "/"
    return "/".join("*" if s.startswith((":", "[", "{")) or re.fullmatch(r"\d+|[0-9a-fA-F-]{8,}", s) else s
                    for s in p.split("/"))


def routes(root: Path) -> dict[str, str]:
    """{sid: route} from clone/trace/screens.md (`sNNN | /route | ...`, as fanout.routes_of reads it)."""
    out: dict[str, str] = {}
    try:
        lines = (Path(root) / "clone" / "trace" / "screens.md").read_text(errors="replace").splitlines()
    except OSError:
        return out
    for ln in lines:
        sid = next(iter(SID.findall(ln)), None)
        m = next((m for m in (re.match(r"`?(?:https?://[^/\s`]+)?(/[^\s`|]*)", x.strip()) for x in ln.split("|")) if m),
                 None)
        if sid and m:
            out.setdefault(sid, m.group(1))
    return out


def type_files(root: Path, t: str) -> list[str]:
    """The app files (relative paths) that carry type t's marker comment (`// T05`)."""
    out = []
    app = Path(root) / "app"
    for f in sorted(app.rglob("*")) if app.is_dir() else []:
        if f.is_file() and f.suffix in APP_SUFFIX and "node_modules" not in f.parts:
            try:
                if t in MARK.findall(f.read_text(errors="replace")):
                    out.append(str(f.relative_to(root)))
            except OSError:
                continue
    return out


def walk_running(root: Path) -> bool:
    """Whether a reach walk holds clone/private/reach.lock now (reach.single_flight's flock; a shared probe, released
    at once)."""
    p = Path(root) / "clone" / "private" / "reach.lock"
    if not p.is_file():
        return False
    try:
        import fcntl  # noqa: PLC0415
        with open(p) as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(fh, fcntl.LOCK_UN)
    except OSError:
        return False
    return False


STEP_LINE = re.compile(r"^\s*\d+\.\s*t=[^·]*·\s*(s\d{3})\s*·")   # clone/private/steps/*.md (as reach.STEP)


def _preds(root: Path, sid: str) -> list[str]:
    """The screens the recorded steps show just before `sid` opens (clone/private/steps/*.md), first seen first."""
    out: list[str] = []
    try:
        fs = sorted((Path(root) / "clone" / "private" / "steps").glob("*.md"))
    except OSError:
        return out
    for f in fs:
        prev = None
        try:
            lines = f.read_text(errors="replace").splitlines()
        except OSError:
            continue
        for ln in lines:
            m = STEP_LINE.match(ln)
            if not m:
                continue
            if m.group(1) == sid and prev and prev != sid and prev not in out:
                out.append(prev)
            prev = m.group(1)
    return out


def ff_entry(root: Path, ff: dict, rows: list[dict]) -> dict:
    """Where the top Fix-first item's fix goes. {"hidden": the types the fix makes visible} once the item is
    found, plus, when its place can be named, {"type" (the first entry type), "types", "sid", "page", "files" (app
    files with those types' markers), "head" (the walk's commit), "changed" (those files differ from the walk's commit
    now, committed or not)}. The fold part's place: the type of the listed screen on the fold part's page, never a
    hidden type. {} without an item."""
    if not ff.get("item"):
        return {}
    ev = Path(root) / "clone" / "evidence"
    try:
        files = sorted(ev.glob("built-*.json"), key=lambda f: -f.stat().st_mtime)
    except OSError:
        return {}
    for f in files[:5]:   # the newest walks only: the hook reads this in seconds
        doc = _json(f)
        vis = doc.get("visibility") if isinstance(doc, dict) else None
        if not isinstance(vis, dict) or not vis.get("fix_first"):
            continue
        its = [it for it in vis["fix_first"] if isinstance(it, dict)]
        it = next((x for x in its if ff["item"] in (x.get("sids") or [])), its[0] if its else None)
        if not it:
            return {}
        hidden = [str(t) for t in it.get("types") or []]
        rts = {sid: v.get("route") for sid, v in (vis.get("screens") or {}).items() if isinstance(v, dict)}
        rts.update({sid: r for sid, r in routes(root).items() if sid not in rts})
        tof = {r["sid"]: r["type"] for r in rows}
        at = lambda pg: next((x for x in sorted(rts) if x in tof and rts[x] and _shape(rts[x]) == _shape(pg)), None)  # noqa: E731
        found: list[tuple[str, str, str]] = []   # (type, sid, page)
        fold = it.get("fold") if isinstance(it.get("fold"), dict) else {}
        if fold.get("page") and (x := at(fold["page"])) and tof[x] not in hidden:
            found.append((tof[x], x, fold["page"]))
        out = {"hidden": hidden}
        if not found:
            return out
        types = list(dict.fromkeys(t for t, _, _ in found))
        tf = list(dict.fromkeys(fp for t in types for fp in type_files(root, t)))
        head = str(doc.get("head") or f.stem.removeprefix("built-"))
        # a commit id only (the file is the build's own); never an option-shaped value passed to git
        changed = (bool(tf) and bool(re.fullmatch(r"[0-9a-f]{7,40}", head))
                   and _git(root, "diff", "--quiet", "--end-of-options", head, "--", *tf)[0] == 1)
        return {**out, "type": found[0][0], "types": types, "sid": found[0][1], "page": found[0][2], "files": tf,
                "own_files": type_files(root, types[0]), "head": head[:7], "changed": changed}
    return {}


def ff_escalated(d: dict) -> dict:
    """Escalation: the top Fix-first item still open after FIX_FIRST_WALKS walks with no
    change to its entry's files goes to the lane as a fix unit of the ENTRY's type; {} otherwise."""
    ff, ent = d.get("fix_first") or {}, d.get("ff_entry") or {}
    if ent.get("type") and not ent.get("changed") and ff.get("walks", 1) >= FIX_FIRST_WALKS and ff_live(d):
        return ent
    return {}


def ff_rewalk(d: dict) -> bool:
    """The files holding the Fix-first entry changed since the walk that named it and no walk runs now."""
    ent = d.get("ff_entry") or {}
    return bool(ent.get("changed") and not d.get("walk_running") and ff_live(d))


def single_types(d: dict) -> dict[str, list[dict]]:
    """{type: its rows} for each single-screen type: a type with one recorded screen, or the start page's
    type (a screen whose screens.md route is `/`). look_floor and quick_check --fast read this one list."""
    by: dict[str, list] = {}
    for r in d.get("rows") or []:
        by.setdefault(r["type"], []).append(r)
    start = {r["type"] for r in d.get("rows") or [] if r.get("route") and _shape(r["route"]) == "/"}
    return {t: rs for t, rs in by.items() if len(rs) == 1 or t in start}


def below_floor(f: dict) -> bool:
    """A look_floor item measured under its visual floor (a look_floor item may only be under its look target)."""
    return f["visual"] is not None and f["visual"] < f["floor"]


def look_floor(d: dict) -> list[dict]:
    """Each single-screen type (a type with one listed screen, and the start page's
    type) whose best built screen has visual = (layout+colour)/2 below max(LOOK_FLOOR, FLOOR_CEIL x its recording's
    look ceiling), a look below its target, or no score. Worst first (no score first). A proxy: compare_sheet's look,
    not the benchmark's own measure."""
    out = []
    for t, rs in single_types(d).items():
        built = [r for r in rs if r["reach"] != "-"]
        if not built:
            continue   # no code: the reach items cover it
        vis = lambda r: ((r["layout"] + r["colour"]) / 2 if r.get("layout") is not None  # noqa: E731
                         and r.get("colour") is not None else None)
        best = max(built, key=lambda r: -1.0 if vis(r) is None else vis(r))
        v, c = vis(best), best.get("ceil")
        floor = max(LOOK_FLOOR, FLOOR_CEIL * c) if isinstance(c, (int, float)) else LOOK_FLOOR
        if v is None or v < floor or best["look"] is None or best["look"] < best["look_t"]:
            out.append({"sid": best.get("sid", ""), "type": t, "wf": best["wf"], "visual": v, "floor": round(floor, 3),
                        "look": best["look"], "look_t": best["look_t"]})
    return sorted(out, key=lambda x: (x["visual"] is not None, x["visual"] or 0.0, not x["wf"]))


def collect(root: Path) -> dict:
    """Everything the table shows, as numbers and ids."""
    import stage
    root = Path(root)
    _, head = _git(root, "rev-parse", "HEAD")
    verdict, on_head, walk_path = crawl(root, head)
    wdoc = _json(root / "clone" / "evidence" / walk_path) if walk_path else None
    vscreens = ((wdoc or {}).get("visibility") or {}).get("screens") if isinstance(wdoc, dict) else None
    vscreens = vscreens if isinstance(vscreens, dict) else {}
    marks = markers(root) if not on_head else set()
    scores = _json(root / "clone" / "private" / "compare" / "scores.json")
    scores = scores if isinstance(scores, dict) else {}
    tg = targets(root)
    ceil = _json(root / "clone" / "private" / "ceilings.json")
    ceil = ceil if isinstance(ceil, dict) else {}
    rts = routes(root)
    rows = []
    for sid, t, wf in screens(root):
        v = verdict.get(t)
        share = None
        if isinstance(v, dict):
            reach = ("yes" if v.get("built") else "no") + ("" if on_head else "~")
            share = float(v["share"]) if isinstance(v.get("share"), (int, float)) else None
        else:
            reach = "code" if t in marks else "-"
        s = scores.get(sid) if isinstance(scores.get(sid), dict) else {}
        num = lambda k: float(s[k]) if isinstance(s.get(k), (int, float)) else None  # noqa: E731
        lt, tt = tg.get(sid, (LOOK_TARGET, TEXT_TARGET))
        rv = root / "clone" / "private" / "review"
        vs = vscreens.get(sid)   # reach writes the visibility class per screen, built["visibility"]["screens"]
        vis = str(vs.get("class") or "") if isinstance(vs, dict) else ""
        rows.append({"sid": sid, "type": t, "wf": wf, "reach": reach, "share": share, "vis": vis, "look": num("look"), "text": num("text"),
                     "layout": num("layout"), "colour": num("colour"), "stub": bool(s.get("stub")),
                     "look_t": lt, "text_t": tt, "struct": structural(rv / f"{sid}.md"),
                     "critic": structural(rv / f"{sid}.critic.md"), "route": rts.get(sid, ""),
                     "ceil": (ceil.get(sid) or {}).get("look") if isinstance(ceil.get(sid), dict) else None})
    steps, check_on_head = full_check(root)
    ts = tasks(root)
    all_keys = set().union(*(t["keys"] for t in ts)) if ts else set()
    flows, wfs = [], workflows(root)
    sys.path.insert(0, str(HERE.parents[2] / "hooks"))
    from worklist import flow_tasks, open_asks, task_critic_due, unit_ran   # a task covers the workflow it names
    try:   # task units running now (a live claim): their Next item would be a no-op
        from fanout import live_units
        live = set(live_units(root))
    except Exception:  # noqa: BLE001
        live = set()
    for i, j in enumerate(flow_tasks(wfs, [t["workflow"] for t in ts])):
        t = ts[j] if j is not None else None
        ran = unit_ran(root, i)
        flows.append({"n": i + 1, "task": t is not None, "unit": ran, "asks": open_asks(root, i) if ran else 0,
                      "live": f"task-{i + 1}" in live,
                      "golden": _task_verdict(steps, ("walk_golden", "contract"), t["keys"], all_keys) if t else "-",
                      "evals": _task_verdict(steps, ("check_tasks",), t["keys"], all_keys) if t else "-"})
    try:
        minutes = stage.minutes(root)
    except Exception:  # noqa: BLE001
        minutes = None
    try:
        crit_due = len(task_critic_due(root))
    except Exception:  # noqa: BLE001
        crit_due = 0
    return {"head": head[:7], "rows": rows, "critic_due": crit_due, "walk_on_head": on_head, "walk_file": walk_path,
            "scored": bool(scores), "flows": flows, "n_tasks": len(ts),
            "match": "name", "check_on_head": check_on_head,
            "minutes": minutes, "stated": stated_minutes(root), "seed": seed_gap(root, head),
            "next_hist": next_hist(root), "reach_limit": reach_limit(root), "first_pass": first_pass(root), "root": str(root),
            "review_open": review_open(root), "critics": critics(root),
            "tasks_due": bool(_tasks_due and _tasks_due(root, minutes, stated_minutes(root))),
            "fix_first": (ff := fix_first(root)), "finish15": finish15(root), "clock": clock(root),
            "ff_entry": ff_entry(root, ff, rows), "walk_running": walk_running(root),
            "no_verdict": not any((root / "clone" / "evidence").glob("built-*.json")),
            "critic_open": critic_open_types(root), "verify_started": verify_started(root), "frames": frame_gaps(root),
            **task_state(root, len(ts))}


def frame_gaps(root: Path) -> list[str]:
    """fanout.frame_gaps (a shared record-page frame nobody drew once its owner ended)."""
    try:
        import fanout
        return fanout.frame_gaps(root)
    except Exception:  # noqa: BLE001
        return []


def task_state(root: Path, n_tasks: int) -> dict:
    """A RED or stale task check must reach Next, and the validator must be asked for before the DONE refusal: {"task_info": the DONE hold's task-check item ('' when GREEN on
    HEAD), "verify_due": tasks exist, solo build, no validator report and no validator brief yet}."""
    out = {"task_info": "", "verify_due": False, "last_red": False, "last_red_n": 0, "verify_brief": False}
    if not n_tasks:
        return out
    try:
        import worklist
        out["task_info"] = worklist.task_check_info(root) or ""
    except Exception:  # noqa: BLE001 - a read never fails the scoreboard
        pass
    try:  # the newest FULL check's verdict even once a later commit made it stale (a RED stays seen after
        # screen commits); a --task subset run is not the full check (worklist.task_check_info's filter)
        full = worklist.full_check_logs(root, len(list((root / "clone" / "tasks").glob("*.json"))))
        m = re.search(r"(?m)^RESULT: RED\b\D*(\d+) problem", full[-1].read_text(errors="replace")) if full else None
        out["last_red"], out["last_red_n"] = bool(m), int(m.group(1)) if m else 0
    except (OSError, NameError):
        pass
    try:  # due until the validator's REPORT exists (a brief with no agent spawned is not a check)
        solo = json.loads((root / "clone" / "config.json").read_text()).get("build_mode") == "solo"
        out["verify_due"] = bool(solo and not (root / "clone" / "notes" / "reports" / "verify-tasks.md").is_file())
        out["verify_brief"] = (root / "clone" / "private" / "fanout" / "verify-tasks.md").is_file()
    except (OSError, ValueError, AttributeError):
        pass
    return out


def verify_started(root: Path) -> bool:
    """The task validator started: its report exists, or a validator agent (agent_type naming validator; holds.json
    verifier_seen, post_tool) made a tool call after fanout.py --tasks wrote its brief. A builder's or critic's call
    does not count."""
    try:
        if (root / "clone" / "notes" / "reports" / "verify-tasks.md").is_file():
            return True
        brief = root / "clone" / "private" / "fanout" / "verify-tasks.md"
        seen = (_json(root / "clone" / ".hooks" / "holds.json") or {}).get("verifier_seen")
        return brief.is_file() and isinstance(seen, (int, float)) and seen >= brief.stat().st_mtime
    except OSError:
        return False


def critics(root: Path) -> dict:
    """The fidelity review's state: {"types": types in a group whose diffs_<G>.md exists, "open": items neither
    applied nor closed with an allowed reason, "total": items}; empty without an index (or on any error)."""
    try:
        from next import capped_items, item_open
        rev = root / "clone" / "private" / "review"
        idx = (rev / "index.md").read_text(errors="ignore")
        types, items = set(), []
        for g, body in re.findall(r"^## Group (\w+)\b[^\n]*\n(.*?)(?=^## |\Z)", idx, re.M | re.S):
            f = rev / f"diffs_{g}.md"
            if f.is_file():
                types |= set(re.findall(r"\bT\d+\b", body))
                items += capped_items(f.read_text(errors="ignore"))
        return {"types": sorted(types), "open": sum(1 for ln in items if item_open(ln)), "total": len(items)}
    except Exception:  # noqa: BLE001
        return {}


def critic_open_types(root: Path) -> list[str]:
    """The types of critic groups (clone/private/review/index.md) whose diffs_<G>.md has an open item."""
    try:
        from next import capped_items, item_open
        rev = root / "clone" / "private" / "review"
        idx = (rev / "index.md").read_text(errors="ignore")
        out: set[str] = set()
        for g, body in re.findall(r"^## Group (\w+)\b[^\n]*\n(.*?)(?=^## |\Z)", idx, re.M | re.S):
            f = rev / f"diffs_{g}.md"
            if f.is_file() and any(item_open(ln) for ln in capped_items(f.read_text(errors="ignore"))):
                out |= set(re.findall(r"\bT\d+\b", body))
        return sorted(out)
    except Exception:  # noqa: BLE001
        return []


def review_open(root: Path) -> bool:
    """The fidelity review is due and has not run (hooks/opening.py review_due: every type has code; an unread frame
    does not hold it back)."""
    try:
        sys.path.insert(0, str(HERE.parents[2] / "hooks"))
        import opening
        return opening.review_due(root)
    except Exception:  # noqa: BLE001
        return False


def first_pass(root: Path) -> dict | None:
    """{"types": unbuilt type ids, workflow first; "frames": key frames unread} while the first-pass hold
    (hooks/opening.py) is closed and the pass is incomplete; None once it is complete or the hold is open (or on any
    error). The ranking then names only the pass: reach walks and tasks over a half-built app test nothing."""
    try:
        sys.path.insert(0, str(HERE.parents[2] / "hooks"))
        import opening
        import look_guard
        if opening.first_pass_open(root):
            return None
        import holds  # noqa: PLC0415
        import stage  # noqa: PLC0415
        if holds.tasks_due(root, stage.minutes(root), stated_minutes(root)):
            # from tasks due the pass no longer leads Next (the hold already lets the reach walk run then): two of
            # three stored PA builds kept "finish the first pass" on top to the end, the frames read inside units, and
            # every item below it, the task work and the task critic among them, never reached the lead. A type with
            # no code still has its own reach items.
            return None
        types = look_guard.brief_types(root)
        left = sorted(opening.unbuilt_types(root), key=lambda t: (not types.get(t), t))
        frames = len({p for v in opening.unread_key_frames(root).values() for p in v})   # a frame two types share counts once
        if not (left or frames):
            return None
        # "no code" means no `// Tnn` registration or render in app/; a type with code that the walk does not yet
        # count as built is named apart with its reason (a lead read 14 coded types as 14 with no code)
        import built  # noqa: PLC0415
        marks, rts, of = markers(root), routes(root), {}
        for sid, t, _ in screens(root):
            of.setdefault(t, []).append(rts.get(sid, ""))
        verdict = crawl(root, _git(root, "rev-parse", "HEAD")[1])[0]
        return {"types": left, "frames": frames, "nocode": [t for t in left if t not in marks],
                "coded": {t: built.not_built_reason(verdict.get(t), of.get(t, [])) for t in left if t in marks}}
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- ranking
def _short(r: dict) -> float:
    """How far the screen sits below its look or text target, as a share of the target (0 when it meets both)."""
    out = 0.0
    if r["look"] is not None:
        out = max(out, (r["look_t"] - r["look"]) / r["look_t"])
    if r["text"] is not None:
        out = max(out, (r["text_t"] - r["text"]) / r["text_t"])
    return max(out, 0.0)


def task_need(d: dict) -> int:
    """Tasks the build needs at least: one working task per recorded workflow (its golden replays, its checks hold
    only for the work); length is the work's own, never a count to reach."""
    # no per-option inventory (one task per option made same-template copies that count once); the
    # write-tasks skill plans as many distinct tasks as the recordings support, and task_lint checks them
    return len(d["flows"])


def gaps(d: dict) -> dict[str, list]:
    """Open gaps by kind, each list worst first (workflow screens first where the order is otherwise equal)."""
    rows = d["rows"]
    wf_first = lambda r: not r["wf"]  # noqa: E731
    unreached = [r for r in rows if r["reach"] in ("no", "no~", "-")]
    target = sorted((r for r in rows if _short(r) > 0), key=lambda r: (-_short(r), wf_first(r)))
    return {
        "unreached": unreached,
        "seed": [d["seed"]] if (d.get("seed") or {}).get("n") else [],
        "unwalked": [r for r in rows if r["reach"] in ("code", "yes~")],
        "workflow": [f for f in d["flows"] if not f["task"] or f.get("unit") is False or "RED" in (f["golden"], f["evals"])],
        "target": target,
        "struct": sorted((r for r in rows if (r["struct"] or 0) + (r["critic"] or 0) > 0),
                         key=lambda r: (wf_first(r), -((r["struct"] or 0) + (r["critic"] or 0)))),
        "unreviewed": sorted((r for r in rows if r["struct"] is None), key=wf_first),
        "critic": sorted((r for r in rows if r["struct"] == 0 and r["critic"] is None), key=wf_first),
    }


def objective_gaps(d: dict) -> dict[str, list]:
    """The objective gaps only (reach, a task per workflow, look and text against target): the ones the stop hook
    names, never the builder's own lists."""
    g = gaps(d)
    out = {k: g[k] for k in GAP_RANKS if g[k]}
    if d.get("no_verdict"):   # no reach walk at all -> every screen counts as not visible (DONE guard)
        extra = [r for r in d.get("rows") or [] if r not in g["unreached"]]
        if extra:
            out["unreached"] = g["unreached"] + extra
    return out


def _shoot(sid: str) -> str:
    return f"`compare_sheet.py <project> --screens {sid} --pair`"


def _reach_text(r: dict, n_open: int) -> str:
    if r["reach"] == "-":
        what = "is not built"
    elif (r["share"] or 0) > 0:
        what = f"shows under half its recorded text on the last walk (share {_n(r['share'])})"
    else:
        what = f"is not reached by clicks from / on the last walk (share {_n(r['share'] or 0.0)})"
    how = (f"build it from the key frames its brief lists (clone/private/brief/{r['type']}.md), reachable from where "
           "the recording opens it" if r["reach"] == "-" or (r["share"] or 0) > 0 else
           "it is built: make it reachable as reach.py's RED line for it says (the link the recording uses, on "
           "every record page of that kind, the recorded row order kept)")
    return (f"Next: {r['sid']} ({r['type']}) {what} ({n_open} screen(s) open): {how}. Goal: every "
            "recorded screen built and reached by clicks. Why: a screen nobody can reach scores nothing for agents or "
            "the comparison, however good the others are.")


def _target_text(r: dict) -> str:
    parts = [f"look {_n(r['look'])} vs {_n(r['look_t'])}"] if r["look"] is not None else []
    parts += [f"text {_n(r['text'])} vs {_n(r['text_t'])}"] if r["text"] is not None else []
    return (f"Next: {r['sid']} ({r['type']}) sits furthest below its target ({', '.join(parts)}; layout "
            f"{_n(r['layout'])}, colour {_n(r['colour'])}): run {LOOP} on it, starting with {_shoot(r['sid'])}. "
            f"Goal: every structural difference from its recording gone. Why: {STRUCT_WHY}.")


LOOP = "the per-screen loop (references/screen-loop.md)"
STRUCT_WHY = ("a screen that differs from its recording in structure is a different screen as a whole, and the screen is "
              "where agents will be tested")


def candidates(d: dict) -> list[tuple[str, float, str]]:
    """(item, progress, Next line) in rank order: workflow-screen reach > a workflow without a working task >
    seed items > the workflow screen furthest below target > the loop's open structural
    items, review and critic on built workflow screens > secondary reach > secondary below target > the rest
    of the loop. progress rises when the item gets closer (walk share, -shortfall, -open items)."""
    return [c[2:] for c in _ranked(d)]


try:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "hooks"))
    from holds import LATE_FRAC as _LATE_FRAC, finish_ready as _finish_ready, spend as _spend, tasks_due as _tasks_due
    from holds import finish_point as _finish_point, CLOSE_RESERVE_MIN as _CLOSE_RESERVE_MIN
except Exception:  # noqa: BLE001
    _LATE_FRAC, _finish_ready, _spend, _tasks_due = 1.5, None, None, None
    _finish_point, _CLOSE_RESERVE_MIN = None, 10.0


def _ranked(d: dict) -> list[tuple]:
    """candidates() with each item's kind and workflow flag in front: (kind, wf, item, progress, Next line)."""
    g = gaps(d)
    m, b = d.get("minutes"), d.get("stated")
    ready = (_finish_ready(Path(d["root"]), m, b) if _finish_ready and d.get("root")
             else m is not None and b and m >= _LATE_FRAC * b)
    if ready:  # the close-out outranks everything (holds.finish_ready: near the run's spend or wall cap, else LATE_FRAC)
        sp = _spend(Path(d["root"])) if _spend and d.get("root") else None
        if sp:   # the launcher's numbers, not the stated budget the build has outrun
            lim = (f"${float(sp.get('cost_usd') or 0):.2f} of ${float(sp['cap_usd']):.2f}, minute "
                   f"{float(sp.get('minutes') or 0):.0f} of {float(sp.get('cap_min') or 0):.0f}")
        else:
            lim = f"minute {m:.0f} of {b:.0f}" if m is not None and b else "the run is near its limit"
        return [("finish", True, "finish", 0.0, f"Next: FINISH NOW ({lim}; the run is near its limit): commit everything, "
                 f"the hard gates GREEN (python3 {Path(__file__).resolve().parent / 'gates.py'} ., foreground), then `State: DONE` as a line of its own in "
                 "STATUS.md with what is left under Open questions. Start no new screen; a recorded workflow with no "
                 "task still gets one (--fast checked). Why: a build with no "
                 "State: DONE line when time runs out ships as unfinished.")]
    fp = d.get("first_pass")
    if fp:  # the first pass before anything else (walks are held until it is complete; opening.py)
        what = []
        more = lambda xs: ", ..." if len(xs) > 12 else ""  # noqa: E731
        if "nocode" in fp:
            if fp["nocode"]:
                what.append("no code: " + ", ".join(fp["nocode"][:12]) + more(fp["nocode"])
                            + " (no `// Tnn` registration or render in app/)")
            if fp["coded"]:
                what.append("coded, not yet rendering or reached: " + ", ".join(
                    f"{t} ({why})" for t, why in list(fp["coded"].items())[:12]) + more(fp["coded"]))
        elif fp["types"]:
            what.append(f"{len(fp['types'])} recorded type(s) still have no code (" + ", ".join(fp["types"][:12])
                        + more(fp["types"]) + ")")
        if fp["frames"]:
            what.append(f"{fp['frames']} key frame(s) are unread (python3 {HERE.parents[2] / 'hooks' / 'opening.py'} {d.get('root', '.')} "
                        "lists them)")
        first_item = [("first", True, "first_pass", -float(len(fp["types"]) + fp["frames"]),
                 "Next: finish the first pass: " + "; ".join(what) + ". In a solo build background builders "
                 "write the types (fanout.py's briefs: every frame and checklist per unit); while units run, build "
                 "the seed (every record the first rows open) and apply their reports; a type no unit owns gets a fix unit (fanout.py --fix), "
                 "each marked `// Tnn` and copied from its frames (exact text, columns, panels, tabs, order). Goal: the whole recorded app in code. "
                 "Why: reach walks, tasks and the per-screen loop all need the whole app; reach.py and quick_check.py are "
                 "held until the pass is complete.")]
        # the rest still ranks below it, so the stuck rotation has somewhere to go when one type
        # cannot be made to read as built (its marker in a file the test cannot see)
        return first_item + [c for c in _ranked(dict(d, first_pass=None))]
    reach = lambda rs: [("reach", r["wf"], r["sid"], r["share"] or 0.0, _reach_text(r, len(g["unreached"])))  # noqa: E731
                        for r in rs]
    target = lambda rs: [("target", r["wf"], r["sid"], round(-_short(r), 3), _target_text(r)) for r in rs]  # noqa: E731
    cr = d.get("critics") or {}
    walk_item = ("walk", True, "walk", 0.0, f"Next: {len(g['unwalked'])} screen(s) have code but no reach walk of this commit "
                  "confirms them: commit, then run reach.py on HEAD in the foreground (Bash timeout 600000). Goal: every "
                  "recorded screen reached by clicks on HEAD, from the shell or its list. Why: only a "
                  "reach walk shows what an agent can reach. One walk per stage end is enough: build first.")
    lead: list[tuple] = []
    if d.get("review_open"):
        lead.append(("fidelity", True, "fidelity", 0.0, "Next: the fidelity review (references/fidelity_review.md; "
                     f"VISUAL FIRST): python3 {HERE / 'review_pairs.py'} ., then ONE message with one Agent call per "
                     "group (subagent_type bench-clone:critic; if unknown, general-purpose with the same brief), then apply every item in the app and commit. Goal: "
                     "every screen type compared with its recording at full size by fresh eyes. Why: the screens are "
                     "compared first: a screen nobody compared with its recording drifts from it."))
    for sd in g["seed"]:
        lead.append(("seed", True, "seed", -float(sd["n"]), f"Next: the seed check on HEAD's records lists {sd['n']} item(s) open "
                     f"(clone/evidence/{sd['file']}): fill every row's record from the recorded ones with one function "
                     "(the same kinds of rows, labels and statuses; never a recorded free-text body), then re-run the "
                     "seed check (quick_check.py --fast). Goal: no list row opens an empty tab the recording shows "
                     "filled. Why: an empty or stub row is what an agent opens first; DONE is refused "
                     "while these stay open."))
    if any(r["reach"] == "code" for r in g["unwalked"]) and not d["walk_on_head"]:
        lead.append(walk_item)   # a screen no walk has ever confirmed: one walk now finds what no click reaches
    lead += reach([r for r in g["unreached"] if r["wf"]])
    if cr.get("open"):
        lead.append(("critics", True, "critics", -float(cr["open"]), f"Next: {cr['open']} of {cr['total']} critic items "
                     "in clone/private/review/diffs_*.md are open: apply each in the app (missing regions, tabs, "
                     "columns and controls first, then colours, labels and order) and mark it `- [x]`, or `- [-] <why>` "
                     "with an allowed reason (fidelity_review.md); commit after each diffs file. Goal: every difference "
                     "the critics saw gone. Why: a list read once and set aside changes nothing (two builds got 264 and "
                     "274 items and changed 10-35 lines)."))
    loop = []
    for r in g["struct"]:
        n = (r["struct"] or 0) + (r["critic"] or 0)
        loop.append(("struct", r["wf"], r["sid"] + ":struct", -float(n), f"Next: {r['sid']} ({r['type']}) has {n} structural item(s) open "
                     f"(clone/private/review/{r['sid']}.md" + (f", {r['sid']}.critic.md" if r["critic"] else "")
                     + f"): fix each in its element's own rule, re-shoot ({_shoot(r['sid'])}) and re-list. Goal: every "
                     f"structural difference gone. Why: {STRUCT_WHY}; fixing two of three still leaves "
                     "a different screen."))
    covered = set(cr.get("types") or ())   # a type the critics reviewed needs no second per-screen review
    unrev = [r for r in g["unreviewed"] if r["type"] not in covered]
    for r in unrev:
        loop.append(("review", r["wf"], r["sid"] + ":review", 0.0, f"Next: {r['sid']} ({r['type']}) is not reviewed "
                     f"({len(unrev)} screen(s)): shoot the pair ({_shoot(r['sid'])}) and list its differences "
                     f"in clone/private/review/{r['sid']}.md under Structural and Detail ({LOOP}). Goal: every screen "
                     "compared with its recording. Why: a difference nobody listed is a difference nobody fixes."))
    # a screen with no code has no pair to shoot, so its loop items wait for its code.
    nocode = {r["sid"] for r in d["rows"] if r["reach"] == "-" or (r["reach"] in ("no", "no~") and not r["share"])}
    wf_loop = [c for c in loop if c[1] and c[2].split(":")[0] not in nocode]
    top = list(dict.fromkeys(c[2].split(":")[0] for c in wf_loop))[:LOOP_FIRST]
    first = [c for c in wf_loop if c[2].split(":")[0] in top]
    work: list[tuple] = []
    if g["unwalked"] and not d["walk_on_head"] and walk_item not in lead:
        work.append(walk_item)
    notask: list[tuple] = []
    fan = HERE / "fanout.py"
    unrun = lambda f: f["task"] and f.get("unit") is False and "RED" not in (f["golden"], f["evals"])  # noqa: E731
    running = [f for f in g["workflow"] if unrun(f) and f.get("live")]   # the unit runs: nothing for the lead to do
    for f in g["workflow"]:
        if unrun(f) and f not in running:
            notask.append(("workflow", True, f"W{f['n']}", 0.0, f"Next: workflow W{f['n']} has a task but its task "
                           f"unit has not returned or is due again after a fix ({d['n_tasks']} task(s) for {len(d['flows'])} workflow(s)): run "
                           f"`python3 {fan} {d.get('root', '.')} --task-units` and spawn the task-builder it prints in the "
                           "background, then keep working. Goal: every distinct task the recordings support for each "
                           "recorded workflow (1-3 flow tasks with the recorded result, then novel work on the recorded "
                           "screens, never the same path with another option). Why: one task per workflow tests one path of it; the unit plans the "
                           "workflow and writes and checks the rest while you work."))
    for f in d.get("flows") or []:   # a returned unit whose report asks for seeded records (worklist.seed_asks)
        if f.get("asks") and f.get("unit") and not f.get("live"):
            notask.append(("workflow", True, f"W{f['n']}", 0.0, f"Next: the task unit of workflow W{f['n']} asks for "
                           f"{f['asks']} seeded record(s) (the `seed:` lines of clone/notes/reports/task-{f['n']}.md): "
                           "add each to the seed after the recorded rows (the first screen of every recorded list "
                           f"unchanged), commit, then run `python3 {fan} {d.get('root', '.')} --task-units` and spawn the "
                           "task-builder it prints in the background. Goal: every distinct task the recordings support "
                           "for each recorded workflow. Why: a flow task on another record needs that record, "
                           "and the unit writes and checks those tasks once the rows exist."))
    for f in [f for f in g["workflow"] if not unrun(f) and not f.get("live")]:   # a running unit's: wait for its report
        what = ("has no task yet" if not f["task"] else
                "has a task whose golden replay is RED" if f["golden"] == "RED" else "has a task whose evals are RED")
        (work if f["task"] else notask).append(
                    ("workflow", True, f"W{f['n']}", 0.0, f"Next: workflow W{f['n']} {what} ({d['n_tasks']} task(s) for "
                     f"{len(d['flows'])} workflow(s), {d.get('match', 'name')}): plan it in clone/private/task_plan.md and spawn its task-builder (`python3 {fan} {d.get('root', '.')} --task-units` prints it; or repair the task) end to end, with an eval per state change "
                     "that fails on a wrong run; once its golden path passes, start check_tasks.py --task <its id> in "
                     "the background (it replays wrong runs of that task that its evals must fail, minutes per task, and the full "
                     "check before DONE reuses them). Goal: every distinct task each recorded workflow supports (its anchor first, then up to 2 more flow tasks with the recorded result, then novel work). Why: a workflow with no "
                     "working task is not part of the benchmark."))
    notask.sort(key=lambda c: "has no task yet" not in c[4])   # a workflow with no task first, then units to run
    flows_ = d.get("flows") or []
    if d.get("critic_due") and d.get("tasks_due") and any(f.get("task") and f.get("golden") != "RED" for f in flows_):
        # after the unit items: the critic reviews what the units wrote. Stored builds ran it once in ten, because only
        # the one-off task guide and the work list at stops named it; Next and fanout's spawn line are what a lead acts on
        notask.append(("taskcritic", True, "taskcritic", 0.0, f"Next: {d['critic_due']} task(s) no task critic has "
                       f"reviewed: run `python3 {fan} {d.get('root', '.')} --task-critic` and spawn the "
                       "bench-clone:task-critic it prints in the background, then keep working; send each RED line of "
                       "clone/private/review/tasks.critic.md to that task's builder. Goal: every task the recorded work, "
                       "left for the agent to decide, with every effect it saves checked (the task standard). Why: a "
                       "fresh reader opening each record as a tested agent does finds the wrong run that still passes, "
                       "the goal that hands over the answer and the copy that the writer cannot see."))
    # a workflow with no task ranks ahead of the RED task check; then only the top Fix-first item, demoted
    # after FIX_FIRST_WALKS - 1 walks that did not clear it; quiet from finish-15 on unless its type has
    # no visible screen (ff_live)
    ff, ff_item, ff_late = d.get("fix_first") or {}, [], []
    ent = d.get("ff_entry") or {}
    reach_py = HERE / "reach.py"
    if ff.get("item") and ff_rewalk(d):   # the entry's file changed since that walk: confirm it, once
        ff_item.append(("rewalk", True, "rewalk:" + ff["item"], 0.0,
                        f"Next: re-walk: start reach.py in the background (`python3 {reach_py} {d.get('root', '.')} "
                        "--base-url http://127.0.0.1:<your server port> --skip-if-running`, Bash run_in_background) and "
                        f"keep working. {', '.join(ent.get('files') or [])} (where {ff['item']}'s Fix first entry sits, on "
                        f"{ent.get('page')}) changed since the walk that named it ({ent.get('head')}). Goal: every recorded "
                        "screen reachable by recorded controls on the first screen. Why: only a walk shows whether the "
                        "fix made the screen visible; its Fix first line confirms it or names what is left."))
    elif ff.get("item") and ff_live(d):
        sid = ff["item"] if SID.fullmatch(ff["item"]) else "its first entry"
        (ff_late if ff.get("walks", 1) >= FIX_FIRST_WALKS else ff_item).append(
            ("fixfirst", True, "fixfirst:" + ff["item"], -float(ff.get("walks", 1)),
             f"Next: fix first {sid}, as the newest reach walk's Fix first line says (clone/evidence/{ff['file']}, its "
             f"last line; {ff.get('walks', 1)} walk(s) in a row named it): move the recorded entry above the fold or "
             "render the control the recording shows on every record of that template, recording-faithful only (never "
             "reorder recorded rows, never add an entry the recording lacks), commit, and let the next walk confirm it. "
             "Goal: every recorded screen reachable by recorded controls on the first screen. Why: a screen an agent "
             "cannot see from the first screen scores nothing, and this fix makes the most listed types visible."))
    floor = [("floor", f["wf"], "floor:" + f["sid"], -float(f["visual"] or 0.0),
              f"Next: {f['sid']} ({f['type']}) is the best screen of a single-screen type and its look sits below its "
              "floor (" + ("no look score yet" if f["visual"] is None else
                           f"visual (layout+colour)/2 {_n(f['visual'])} vs floor {_n(f['floor'])}, look {_n(f['look'])} "
                           f"vs target {_n(f['look_t'])}") + f"): shoot the pair ({_shoot(f['sid'])}) and fix what it shows "
              "against the recording (layout, panels, colours, spacing, as the frames have them; never reorder recorded "
              "rows, never add what the recording lacks). Goal: every single-screen type (the start page, a sign-in, a "
              "type with one listed screen) at its own look floor and target on its best screen. Why: a mean over many "
              "screens hides a sparse one, and an agent and the comparison see this screen first or alone. The look "
              "score is a proxy (compare_sheet's layout and colour against the recorded key frame), not the final comparison.")
             for f in look_floor(d)]
    head_n = (1 if work and work[0][0] == "walk" else 0)
    work[head_n:head_n] = notask + ff_item + floor[:1]   # the worst one right after the top Fix-first
    head_n += len(notask) + len(ff_item) + len(floor[:1])
    # A RED check (on HEAD, or the newest one before later commits) leads the task work after those; a check that never
    # ran follows the workflow items once tasks are due; a stale check after a GREEN one is left to the DONE gate (every
    # screen commit makes it stale, and a re-run per commit would hold Next off the screens).
    info = d.get("task_info") or ""
    task_tail: list[tuple] = []
    nred = re.search(r"RED \((\d+) problem", info)
    red = bool(nred) or bool(info and d.get("last_red"))
    if info and (red or ("has not run" in info and d.get("tasks_due"))):
        item = ("tasks", True, "tasks", -float(nred.group(1)) if nred else -float(d.get("last_red_n") or 0),
                f"Next: the task check: {info}{'' if nred or not red else ' (the last check was RED)'}. Goal: every "
                "task GREEN under check_tasks on HEAD; it replays each golden step as an agent's click lands (a click whose "
                "name matches two visible controls needs \"nth\"). Why: a task the check reds cannot tell a right run "
                "from a wrong one, and no screen work fixes that.")
        if not d.get("tasks_due"):  # before tasks are due the workflow screens keep priority
            task_tail.append(item)
        elif red:
            work.insert(head_n, item)
        else:
            work.append(item)
    c = d.get("clock")
    late = bool(d.get("verify_due") and not d.get("verify_started") and c and c[1] and c[0] >= VERIFY_FRAC * c[1])
    if d.get("verify_due") and (d.get("tasks_due") or late):
        how = ("unless it is already running, spawn the ONE background agent clone/private/fanout/verify-tasks.md "
               "briefs (its brief is written; no report yet)" if d.get("verify_brief") else
               f"python3 {HERE / 'fanout.py'} {d.get('root', '.')} --tasks, then spawn the ONE background agent it prints")
        vitem = ("verify", True, "verify", 0.0, f"Next: the task validator: {how}, and keep building; fix what its "
                 "report names. Goal: every task checked by fresh eyes before DONE (DONE waits for its report). "
                 "Why: DONE waits for it, so a late start costs minutes at the end."
                 + (f" It has not started by {VERIFY_FRAC:.0%} of the time cap: start it now, before any other task "
                    "item." if late else ""))
        if late:   # the top task item
            k = next((i for i, x in enumerate(work) if x[0] in TASK_KINDS), len(work))
            work.insert(k, vitem)
        else:
            work.append(vitem)
    work += ff_late
    # visual first, then workflows and tasks: the review, the seed, one walk, unreached workflow screens and the
    # critics' items, then the loop on the first LOOP_FIRST workflow screens, then workflows and tasks, then the rest
    # of the loop. From
    # tasks_due (holds.TASKS_FRAC of the stated time or TASKS_SPEND of the run) tasks rank right after the lead.
    later = floor[1:] + [c for c in wf_loop if c not in first] + target([r for r in g["target"] if r["wf"]])
    rest = reach([r for r in g["unreached"] if not r["wf"]]) + target([r for r in g["target"] if not r["wf"]])
    rest += [c for c in loop if c not in wf_loop]
    if ff_item:   # the cause before its symptoms. The reach items of the screens the Fix-first fix makes
        # visible fold into it, and it leads (after a recorded workflow with no task), since no stop rotates Next in
        # the main phase
        hid = set((d.get("ff_entry") or {}).get("hidden") or ())
        hid |= {r["type"] for r in d["rows"] if r["sid"] in set(ff_item[0][2].split(":", 1)[1:])}
        sym = lambda c: c[0] == "reach" and any(r["sid"] == c[2] and r["type"] in hid and r["reach"] != "-"  # noqa: E731
                                                for r in d["rows"])
        lead = [c for c in lead if not sym(c)]
        rest = [c for c in rest if not sym(c)]
        work = [c for c in work if c not in notask and c not in ff_item]
        lead = notask + ff_item + lead
    if d.get("tasks_due"):  # tasks before built screens no walk reaches (an unreachable deep row would hold Next)
        crit = [c for c in lead if c[0] == "critics"]
        unbuilt = {r["sid"] for r in d["rows"] if r["reach"] == "-"}   # a screen with no code stays
        dead = [c for c in lead if c[0] == "reach" and not c[3] and c[2] not in unbuilt]   # built, share 0
        work = [c for c in work if c[0] != "walk"] + [c for c in work if c[0] == "walk"]
        out = ([c for c in lead if c[0] != "critics" and c not in dead] + work + dead + crit + first + later + rest)
    else:
        out = lead + first + work + later + task_tail + rest
    return out


TASK_KINDS = ("workflow", "tasks", "verify", "taskcritic")


def _loop(rk: list[tuple], unbuilt: set[str], screens_first: bool = False) -> tuple | None:
    """The per-screen loop's item: the workflow screen furthest below target, else a built workflow screen's open
    structural items, review or critic, else the first other item that is neither reach nor the walk (a screen with
    no code has no pair to shoot)."""
    rk = [c for c in rk if not (c[0] in ("struct", "review", "critic") and c[2].split(":")[0] in unbuilt)]
    tiers = [lambda c: c[0] == "target" and c[1], lambda c: c[0] in ("struct", "review", "critic") and c[1],
             lambda c: c[0] not in ("reach", "walk")]
    if screens_first:  # before tasks are due a screen item beats a task item
        tiers.insert(2, lambda c: c[0] not in ("reach", "walk") + TASK_KINDS)
    for ok in tiers:
        if (c := next((c for c in rk if ok(c)), None)) is not None:
            return c
    return None


def next_pick(d: dict) -> tuple[str, float, str]:
    """(item, progress, Next line): the first candidate, unless Next named it at the last STUCK stops with no gain in
    its progress; then the one after it, once.
    A reach item (or the walk item) on top gives way to the per-screen loop (_loop) instead, once when stuck
    and at every stop while the newest reach log reports a page or time limit: a checker's page limit must never
    leave the build with no way forward. A limit is the checker's to fix: the loop needs no reach walk."""
    rk = _ranked(d)
    if not rk:
        return ("none", 0.0, "Next: the scoreboard shows no open gap. Re-check what changed since the last reach walk and "
                "compare, then copy this table into STATUS.md.")
    last = (d.get("next_hist") or [])[-STUCK:]
    top = rk[0]
    if top[0] == "finish":  # the close-out is named until the build closes
        return top[2:]
    stuck = (len(rk) > 1 and len(last) == STUCK and all(h[0] == top[2] for h in last)
             and isinstance(last[0][1], (int, float)) and top[3] <= float(last[0][1]) + 1e-9)
    worn = _worn(d.get("next_hist") or [], rk)
    lim = d.get("reach_limit") or ""
    if len(rk) > 1 and top[2] in worn and not (top[0] in ("reach", "walk") and lim):
        stuck = True
    unbuilt = {r["sid"] for r in d["rows"] if r["reach"] == "-"}
    fresh = [c for c in rk if c[2] not in worn]
    if top[0] in ("reach", "walk") and (stuck or lim):
        if d.get("tasks_due"):  # the task items, not only the screen loop, so verify gets named
            lp = next((c for c in fresh if c[0] not in ("reach", "walk")), None) or _loop(rk, unbuilt)
        else:
            lp = _loop(fresh, unbuilt, True) or _loop(rk, unbuilt, True)
        if lp is not None:
            why = (f"the newest reach log says its walk stopped at its {lim} limit" if lim else
                   f"Next named it at the last {STUCK} stops with no gain")
            return lp[2], lp[3], (f"{lp[4]} Reach waits ({why}): a checker's limit is a gap you note, never a reason to "
                                  "change the data or to stop; this loop needs no reach walk.")
    if stuck:  # past every item Next named STUCK times with no gain (else Next rotates between two such items)
        ok = [c for c in rk[1:] if c[2] not in worn and not (lim and c[0] in ("reach", "walk"))]
        if not d.get("tasks_due"):  # before tasks are due screen items come before task items
            ok.sort(key=lambda c: c[0] in TASK_KINDS)
        return (ok[0] if ok else rk[1])[2:]
    return top[2:]


def _worn(hist: list, rk: list[tuple]) -> set[str]:
    """Items Next named at STUCK or more of the last WORN_WINDOW stops with no gain in progress since the first of them."""
    win = [h for h in hist[-WORN_WINDOW:] if isinstance(h, (list, tuple)) and len(h) >= 2]
    out = set()
    for c in rk:
        if c[0] == "finish":  # the close-out is never passed over
            continue
        named = [h for h in win if h[0] == c[2]]
        if len(named) >= STUCK and isinstance(named[0][1], (int, float)) and c[3] <= float(named[0][1]) + 1e-9:
            out.add(c[2])
    return out


def next_line(d: dict) -> str:
    return next_pick(d)[2]


# ---------------------------------------------------------------- rendering
def _n(x) -> str:
    return "-" if x is None else f"{x:.2f}".lstrip("0") if x < 1 else f"{x:.2f}"


def _row(r: dict) -> str:
    look = "stub" if r["stub"] and r["look"] is None else f"{_n(r['look'])}/{_n(r['look_t'])}"
    text = f"{_n(r['text'])}/{_n(r['text_t'])}" if r["text"] is not None else "-"
    struct = "-" if r["struct"] is None else str(r["struct"])
    critic = "-" if r["critic"] is None else ("ok" if r["critic"] == 0 else str(r["critic"]))
    return (f"{r['sid']:<6} {r['type']:<4} {'w' if r['wf'] else ' '}  {r['reach']:<5} {look:<9} {text:<9} "
            f"{_n(r['layout']):<4} {_n(r['colour']):<4} {struct:<6} {critic}").rstrip()


def render(d: dict, max_chars: int = MAX_CHARS) -> str:
    g = gaps(d)
    head = [f"Scoreboard (HEAD {d['head'] or 'none'}; information, never a refusal)"]
    if d["minutes"] is not None or d["stated"]:
        m = f"minute {d['minutes']:.0f}" if d["minutes"] is not None else "minute unknown"
        head.append(f"Time: {m}" + (f"; the request states {d['stated']:.0f} minutes (information: no clock closes out open work; FINISH NOW comes only near the run's spend or time limit)"
                                    if d["stated"] else ""))
    left = room_min(Path(d["root"])) if d.get("root") else None
    if left is not None:   # minutes left, not only minutes spent: sessions misread "minute N" as the window passing
        head.append(f"Left: {max(0.0, left):.0f} minutes before the finish (FINISH NOW)")
    sp = _spend(Path(d["root"])) if _spend and d.get("root") else None
    if sp:   # the run's own limit, which is what ends a build (the stated time is information)
        head.append(f"Run: ${float(sp.get('cost_usd') or 0):.2f} of ${float(sp['cap_usd']):.2f}, minute "
                    f"{float(sp.get('minutes') or 0):.0f} of {float(sp.get('cap_min') or 0):.0f}; "
                    + (_finish_point(sp) if _finish_point else "FINISH NOW comes only near the run's limit"))
    head.append(f"Workflows: {len(d['flows'])} recorded, {d['n_tasks']} task(s) (matched by the workflow each names); full check on HEAD: "
                f"{'yes' if d['check_on_head'] else 'no'}")
    if d["flows"]:
        head.append("wf   task golden evals")
        head += [f"W{f['n']:<3} {'yes' if f['task'] else 'no':<4} {f['golden']:<6} {f['evals']}" for f in d["flows"]]
    if d["seed"]["n"]:
        head.append(f"Seed: {d['seed']['n']} list field(s) empty on the first rows (seed check on HEAD's records)")
    head.append(f"Gaps: {len(g['unreached'])} unbuilt or unreached, {len(g['workflow'])} workflow(s) without a "
                f"working task (count), {d['seed']['n']} seed item(s), {len(g['target'])} below target, {len(g['struct'])} with structural items open, "
                f"{len(g['unreviewed'])} not reviewed")
    head += [f"Frame: {ln}" for ln in d.get("frames") or []]
    esc = ff_escalated(d)
    if esc:   # fanout --fix item 0 tells the unit that owns this type to take this line
        ts = esc["types"][0]   # the entry's own type: its unit alone carries it (fanout.board_lines)
        own = esc.get("own_files", esc.get("files")) or ()
        head.append(f"Fix first, escalated to {ts}: {(d.get('fix_first') or {}).get('item')} is still hidden after "
                    f"{(d.get('fix_first') or {}).get('walks')} walks with no change to {', '.join(own) or 'its entry'}: "
                    f"its fix goes on {esc['page']}, a {esc['type']} screen ({esc['sid']}). The fix unit that owns "
                    f"{ts} (fanout.py --fix) makes it as the newest reach walk's Fix first line says, recording-faithful "
                    "only (never reorder recorded rows, never add an entry the recording lacks).")
    order: dict[int, int] = {}
    for r in g["unreached"] + g["target"] + g["struct"] + g["unreviewed"]:
        order.setdefault(id(r), len(order))
    rows = sorted(d["rows"], key=lambda r: order.get(id(r), len(order)))
    hdr = "screen type wf reach look/tgt  text/tgt  lay  col  struct critic"
    body = [_row(r) for r in rows]
    src = (f"reach: {'walk on HEAD' if d['walk_on_head'] else 'no walk on HEAD (~ = older commit)'}"
           f"{'' if d['walk_file'] else ', never walked'}; look/text: "
           f"{'clone/private/compare/scores.json' if d['scored'] else 'compare_sheet not run'}; struct: "
           "clone/private/review/<sid>.md")
    nxt = next_line(d)
    hidden = 0
    while True:  # worst rows first, so a cut drops the screens with the least to gain
        more = [f"(+{hidden} more screen(s): python3 scoreboard.py <project>)"] if hidden else []
        out = "\n".join(head + [hdr] + body + more + [src, nxt])
        if len(out) <= max_chars or not body:
            return out[:max_chars]
        body.pop()
        hidden += 1


def stop_text(root: Path, lines: int = 25) -> tuple[str, dict]:
    """(the first `lines` lines of the scoreboard plus its Next line, the data) for the Stop hook."""
    d = collect(root)
    full = render(d).splitlines()
    nxt = next((ln for ln in full if ln.startswith("Next:")), "")
    top = full[:lines]
    if nxt and nxt not in top:
        top.append(nxt)
    return "\n".join(top), d


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project")
    ap.add_argument("--json", action="store_true", help="print the numbers as JSON instead of the table")
    a = ap.parse_args(argv)
    d = collect(Path(a.project).resolve())
    print(json.dumps({**d, "gaps": {k: len(v) for k, v in gaps(d).items()}}) if a.json else render(d))
    return 0


if __name__ == "__main__":
    sys.exit(main())
