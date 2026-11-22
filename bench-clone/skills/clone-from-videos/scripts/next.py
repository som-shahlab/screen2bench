#!/usr/bin/env python3
"""Where a clone build stands, from files, git and check logs only (no model, no memory of the session).

Usage (any dir inside the project, or pass it):
  python3 next.py [PROJECT]                  <= 15 lines: step, units done / ready / blocked, checks, next action
  python3 next.py [PROJECT] --workflow-args [--cap N] [--port-base P]
                                             the JSON args for the build and check workflows (paths resolved)
  python3 next.py [PROJECT] --json           the same facts as JSON (status.py reads them)

Steps: 1 intake (clone/config.json committed) -> 2 prep (clone/private/pd_draft.txt + clone/private/packets/*/)
-> 3 build (units) -> 4 check (privacy gate + full check GREEN on HEAD) -> 5 contract (config contract_file, default
CONTRACT.json at the repo root) + clone/REPORT.md -> with a release: done_check GREEN and release.public_url set ->
DONE once the status file (config status_file, default STATUS.md) has the line `State: DONE`.
Units: clone/units.json {"units": [{"id", "kind", "deps": [ids], "owns": [paths]}]} once the catalog wrote it; before
that, the first wave: shell, inv-<video> per video, catalog. A unit is done only when a commit message carries the
token `unit:<id>` (commit_units.sh writes it); an inventory's output is git-ignored, so it also needs
clone/private/inv/<video>.json on disk. Files without a commit are never trusted. Ready = not done and every dep done. This is the fallback when workflows are unavailable: start the ready
units as background Agent helpers (their brief starts with the same resume check), then run this again.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[3]
MAX_LINES = 15


def find_project(start: Path) -> Path | None:
    p = start.resolve()
    return next((d for d in (p, *p.parents) if (d / "clone" / "config.json").is_file()), None)


def git(root: Path, *args: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def slug(s: str) -> str:
    return re.sub(r"^-+|-+$", "", re.sub(r"[^a-z0-9_-]+", "-", str(s).lower()))[:48] or "x"


def unit_commits(root: Path) -> dict:
    """unit id -> short sha of the newest commit whose message carries `unit:<id>`."""
    out = {}
    for rec in git(root, "log", "--format=%h%x00%B%x1e").split("\x1e"):
        if "\x00" not in rec:
            continue
        sha, body = rec.strip("\n").split("\x00", 1)
        for m in re.finditer(r"(?:^|\s)unit:([A-Za-z0-9_.-]+)", body):
            out.setdefault(m.group(1), sha.strip())
    return out


def read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def videos(root: Path, cfg: dict) -> list:
    v = cfg.get("videos")
    if isinstance(v, list) and v:
        return [Path(str(x)).stem for x in v]
    fr = root / "clone" / "frames"
    return sorted(d.name for d in fr.iterdir() if d.is_dir()) if fr.is_dir() else []


def plan_units(root: Path, vids: list) -> list:
    wave1 = [{"id": "shell", "kind": "shell", "deps": []}] + \
        [{"id": f"inv-{slug(v)}", "kind": "inventory", "deps": [], "video": slug(v)} for v in vids]
    wave1.append({"id": "catalog", "kind": "catalog", "deps": [u["id"] for u in wave1 if u["kind"] == "inventory"]})
    later = (read_json(root / "clone" / "units.json", {}) or {}).get("units") or []
    known = {u["id"] for u in wave1}
    return wave1 + [u for u in later if isinstance(u, dict) and u.get("id") and u["id"] not in known]


def result_line(p: Path) -> str | None:
    try:
        for line in p.read_text(errors="replace").splitlines():
            if line.startswith("RESULT:"):
                return line.strip()
    except OSError:
        pass
    return None


def newest(paths) -> Path | None:
    paths = [p for p in paths if p.is_file()]
    return max(paths, key=lambda p: p.stat().st_mtime) if paths else None


def solo_tasks_ready(root: Path, cfg: dict) -> bool:
    """Every input task has a committed, unmodified clone/tasks/<id>.json with a golden path and evals."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from brief import tasks_of  # noqa: E402
    want = {t["id"] for t in tasks_of(root, cfg)}
    tracked = set(git(root, "ls-files", "clone/tasks").split())
    dirty = set(git(root, "status", "--porcelain", "--", "clone/tasks").split())
    have = set()
    for rel in tracked - dirty:
        t = read_json(root / rel, {}) or {}
        if t.get("golden") and t.get("evals"):
            have.add(t.get("id"))
    return bool(have) and want <= have


def quick_result(root: Path) -> tuple[str | None, Path | None]:
    """quick_check.py's result for HEAD, or for the newest ancestor it checked when every file changed since is
    Markdown (the report and status commits change no behaviour). A RESULT line whose head is not that commit is
    ignored."""
    ev = root / "clone" / "evidence"
    for sha in git(root, "rev-list", "--abbrev-commit", "--abbrev=7", "--max-count=30", "HEAD").split():
        f = ev / f"quick-{sha}.txt"
        if f.is_file():
            if any(not c.endswith(".md") for c in git(root, "diff", "--name-only", sha, "HEAD").split()):
                return None, None
            res = result_line(f)
            return (res, f) if res and f"head {sha}" in res else (None, None)
    return None, None


# a deferral ("- [-] deferred, not in this pass, UNVERIFIED") is not a reason to leave an item.
# Leaving a recorded panel, column or sidebar unbuilt as "not built (open question)", "not in the seed" or
# "partly applied" is not one either: a missing
# region is built (with invented seed rows when the seed lacks them), so these leave the item open too.
# A skipped item (`- [-] <why>`) closes only on one of the reasons fidelity_review.md allows, at the start of the reason.
# An allow-list, because a list of banned phrases is always one synonym short ("not implemented", "left unbuilt",
# "TODO later"), and matched anywhere it would also reopen legit reasons that quote a label.
REASON = re.compile(r"(?i)^(an? |the )?(data( value)?\b|already (right|correct|applied|matches|matched|fixed|done)\b"
                    r"|matches the recording|not (in|shown in|visible in) the recording|not recorded\b"
                    r"|the recording (does not|doesn't) show|(frame )?pairing defect|wrong frame)")


def skip_reasons(why: str) -> list[str]:
    """Where a skip reason can sit: before the item (`- [-] <why> | ...`), as the last field, or after the last field's
    " - " (`... | app/x.js - already right`)."""
    segs = [s.strip(" .:-") for s in why.split("|")]
    last = segs[-1]
    return [segs[0], last] + ([last.rsplit(" - ", 1)[1].strip(" .:-")] if " - " in last else [])


_ITEM = re.compile(r"^(?:[-*+]|\d{1,3}[.)])\s+")


def as_item(ln: str) -> str | None:
    """Critics write numbered items as often as bulleted ones, and every item must count toward DONE: a critic item line in any list form (`- `, `* `, `+ `, `1. `, `1) `) as `- ...`,
    else None. A mark stays where the item puts it (`1. [x] ...` -> `- [x] ...`)."""
    m = _ITEM.match(ln)
    return "- " + ln[m.end():] if m else None


def item_open(ln: str) -> bool:
    """A critic item line (`- ...`) still owes work: neither applied (`- [x]`) nor left with an allowed reason
    (`- [-] <why>` starting with a data value, already right/applied, not in the recording, or a frame pairing
    defect). Any other reason ("deferred", "not built", "not implemented", "partly applied", "no time") leaves it open."""
    ln = as_item(ln) or ""
    if not ln.startswith("- ") or "no visible difference" in ln or ln.startswith(("- [x]", "- [X]")):
        return False
    if not ln.startswith("- [-]"):
        return True
    why = ln[5:].strip(" .:-")
    return not why or not any(REASON.match(r) for r in skip_reasons(why))


PER_TYPE, SHARED = 6, 8  # fidelity_review.md's caps; g20 critics wrote up to 3x that, and every item costs turns


def capped_items(text: str) -> list[str]:
    """The critic item lines a build owes: the first PER_TYPE under each type heading, SHARED under `## shared`.
    Lines past the cap may be applied too, but never hold the review open (the cap is in the guide, now enforced)."""
    out, n, cap = [], 0, PER_TYPE
    for ln in text.splitlines():
        if ln.startswith("#"):
            n, cap = 0, SHARED if ln.lstrip("#").strip().lower().startswith("shared") else PER_TYPE
        elif (it := as_item(ln)) and "no visible difference" not in it:
            n += 1
            if n <= cap:
                out.append(it)
    return out


def review_done(root: Path) -> bool:
    """The fidelity review ran (its index exists) and every critic item is marked applied or skipped."""
    rev = root / "clone" / "private" / "review"
    if not (rev / "index.md").is_file():
        return False
    for f in rev.glob("diffs_*.md"):
        if any(item_open(ln) for ln in capped_items(f.read_text(errors="ignore"))):
            return False
    return any(rev.glob("diffs_*.md"))


def facts(root: Path) -> dict:
    cfg = read_json(root / "clone" / "config.json", {}) or {}
    head = git(root, "rev-parse", "--short=7", "HEAD").strip()
    vids = videos(root, cfg)
    commits = unit_commits(root)
    solo = cfg.get("build_mode") == "solo"
    units = [] if solo else plan_units(root, vids)
    done = {}
    for u in units:
        # done = its commit exists; files left by an attempt that never committed do not count. An inventory's
        # output is git-ignored, so it also needs that file still on disk (its commit holds only the hash marker).
        inv = root / "clone" / "private" / "inv" / f"{u.get('video', u['id'][4:])}.json"
        if u["id"] in commits and (u.get("kind") != "inventory" or inv.is_file()):
            done[u["id"]] = commits[u["id"]]
    ready = [u["id"] for u in units if u["id"] not in done and all(d in done for d in u.get("deps") or [])]
    blocked = [f"{u['id']}<-{','.join(d for d in u.get('deps') or [] if d not in done)}"
               for u in units if u["id"] not in done and u["id"] not in ready]
    ev = root / "clone" / "evidence"
    ci = ev / "ci" / f"{head}.txt" if head else None
    ci_res = result_line(ci) if ci else None
    priv = newest(list(ev.glob("privacy*.log")) + list(ev.glob("privacy*/*.log")) + list(ev.glob("privacy*.txt")))
    priv_res = result_line(priv) if priv else None
    quick_res, quick_log = quick_result(root) if solo and head else (None, None)
    done_log = ev / f"done-{head}.log" if head else None
    done_res = result_line(done_log) if done_log else None
    contract = next((p for p in (root / str(cfg.get("contract_file") or "CONTRACT.json"),) if p.is_file()), None)
    status_file = root / str(cfg.get("status_file") or "STATUS.md")
    state_done = status_file.is_file() and re.search(r"^\s*State:\s*DONE\b", status_file.read_text(errors="replace"), re.M)
    release = cfg.get("release") is not False
    running = []
    for pid_file in sorted((root / "clone" / "notes").glob("*.pid")) + sorted((root / "clone" / "evidence").rglob("*.pid")):
        try:
            pid = int(pid_file.read_text().split()[0])
            subprocess.run(["kill", "-0", str(pid)], check=True, capture_output=True)
            running.append(f"{pid_file.stem} pid {pid}")
        except (OSError, ValueError, IndexError, subprocess.CalledProcessError):
            continue
    has_packets = (root / "clone" / "private" / "packets").is_dir() and any((root / "clone" / "private" / "packets").iterdir())
    prep_ok = (root / "clone" / "private" / "pd_draft.txt").is_file() and has_packets
    green = lambda r: bool(r) and "GREEN" in r.split()[1:2]  # noqa: E731
    if not head:
        step, action = "1 intake", "run intake.py (config, .gitignore, hooks, first commit)"
    elif not prep_ok:
        prep = PLUGIN / "skills" / "trace-recordings" / "scripts" / "prep.sh"
        rec = root / str(cfg.get("recordings") or "recordings")
        step, action = "2 prep", (f"run in the background: bash {prep} --recordings {rec} --clone {root / 'clone'} ; "
                                  "confirm clone/private/pd_draft.txt when it lands")
    elif solo and not state_done:  # the solo build is staged; stage.py prints the stage and how it ends
        import stage  # noqa: PLC0415
        n = stage.current(root)
        step, action = f"stage {n}", (f"python3 {Path(__file__).resolve().parent / 'stage.py'} {root}: prints stage {n} "
                                      f"({stage.STAGES[n - 1][1]}), how it ends, and the command that moves on")
    elif ready or blocked:
        step = "3 build"
        action = ("launch (or relaunch) the build workflow" if ready else "wait for the running units")
    elif not solo and not (green(ci_res) and green(priv_res)):
        step, action = "4 check", "launch the check workflow"
    elif not contract or not (root / "clone" / "REPORT.md").is_file():
        step, action = "5 contract", "write CONTRACT.json and clone/REPORT.md, then self-test the contract"
    elif release and not green(done_res):
        step, action = "6 done", "run done_check.py"
    elif release and not ((cfg.get("release") or {}).get("public_url") if isinstance(cfg.get("release"), dict) else None):
        step, action = "7 release", "user go, then release_chain.sh"
    elif not state_done:
        step, action = "6 done", f"write the line State: DONE in {status_file.name}"
    else:
        step, action = "DONE", "nothing left"
    return {"project": str(root), "head": head, "step": step, "action": action, "videos": vids,
            "units_total": len(units), "units_done": len(done), "done": done, "ready": ready, "blocked": blocked,
            "check": quick_res if solo else ci_res,
            "check_log": str(quick_log) if solo and quick_log else str(ci) if ci and ci.is_file() else None,
            "privacy": priv_res, "privacy_log": str(priv) if priv else None,
            "contract": str(contract) if contract else None, "done_check": done_res, "running": running}


def summary(f: dict) -> list:
    short = lambda xs, n=6: ", ".join(xs[:n]) + (f" (+{len(xs) - n})" if len(xs) > n else "")  # noqa: E731
    lines = [f"STEP: {f['step']} · HEAD {f['head'] or 'none'} · units {f['units_done']}/{f['units_total']} done",
             f"NEXT: {f['action']}",
             f"READY ({len(f['ready'])}): {short(f['ready']) or '-'}",
             f"BLOCKED ({len(f['blocked'])}): {short(f['blocked'], 4) or '-'}",
             f"CHECK: {f['check'] or 'no result on HEAD'}" + (f" ({f['check_log']})" if f['check_log'] else ""),
             f"PRIVACY: {f['privacy'] or 'not run'}" + (f" ({f['privacy_log']})" if f['privacy_log'] else ""),
             f"CONTRACT: {f['contract'] or 'missing'} · DONE CHECK: {f['done_check'] or 'not run'}",
             f"RUNNING: {short(f['running'], 5) or '-'}"]
    return [ln if ln.startswith("NEXT:") else ln[:200] for ln in lines][:MAX_LINES]  # NEXT may be a command: whole


def find_script(name: str, default: Path) -> str:
    if default.exists():
        return str(default)
    hits = sorted(p for p in PLUGIN.rglob(name) if "__pycache__" not in p.parts)
    return str(hits[0]) if hits else str(default)


def workflow_args(f: dict, cap: int, port_base: int, port_hi: int, cfg: dict) -> dict:
    sk = PLUGIN / "skills"
    ver = sk / "verify-benchmark" / "scripts"
    return {
        "project": f["project"], "plugin": str(PLUGIN), "videos": f["videos"],
        "cap": cap, "port_base": port_base, "port_hi": port_hi, "n_tasks": int(cfg.get("n_tasks") or 15), "fix_rounds": 2,
        "task_source": cfg.get("task_source"),
        "scripts": {
            "verify": str(ver),
            "commit_units": find_script("commit_units.sh", ver / "commit_units.sh"),
            "privacy_gate": find_script("privacy_gate.sh", ver / "privacy_gate.sh"),
            "prep": find_script("prep.sh", sk / "trace-recordings" / "scripts" / "prep.sh"),
            "intake": find_script("intake.py", sk / "clone-from-videos" / "scripts" / "intake.py"),
            "template": str(sk / "build-environment" / "assets" / "app-template"),
            "refs": str(sk / "build-environment" / "references"),
            "surrogates": str(sk / "build-environment" / "scripts" / "surrogates.py"),
        },
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument("--workflow-args", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--cap", type=int, default=None, help="workflow concurrency (default config concurrency, else 8)")
    ap.add_argument("--port-base", type=int, default=None, help="default: config ports.range[0], else 3101")
    a = ap.parse_args(argv)
    root = find_project(Path(a.project))
    if root is None:
        print("STEP: 1 intake · no clone/config.json at or above this dir\nNEXT: run intake.py")
        return 0
    f = facts(root)
    if a.workflow_args:
        cfg = read_json(root / "clone" / "config.json", {}) or {}
        cap = a.cap or int(cfg.get("concurrency") or 8)
        rng = ((cfg.get("ports") or {}).get("range") or [None, None]) if isinstance(cfg.get("ports"), dict) else [None, None]
        lo = a.port_base or rng[0] or 3101
        hi = rng[1] if rng[1] and rng[1] >= lo else lo + 99
        print(json.dumps(workflow_args(f, cap, lo, hi, cfg), indent=1))
    elif a.json:
        print(json.dumps(f, indent=1))
    else:
        print("\n".join(summary(f)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
