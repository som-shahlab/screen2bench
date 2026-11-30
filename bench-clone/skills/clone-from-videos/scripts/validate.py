#!/usr/bin/env python3
"""validate.py [PROJECT] [--checker PATH] [--ports A-B] [--jobs N]: the request's own task checker on every task at once.

The request's task checker can be slow: it may print nothing until a task's verdict, so one task can take minutes and
a run over every task takes their sum. Silence for several minutes is normal, not a hang. This starts one checker per task, each on its own
free port, prints one line per task as it finishes, and writes clone/evidence/validate.txt: every task's report, then
the line the work list reads, `EXIT <0 when every task passed> HEAD <commit> DIRTY <uncommitted task files>`, both
taken when the run started. While it runs, validate.txt has no EXIT line (a stale pass can never be read as current).
The checker serves a copy of the folder taken at launch, so keep editing while it runs; edits after launch are not checked.

Run it in the foreground (Bash timeout 600000) unless it needs over 10 minutes; then in the background, and keep
building. For the loop of writing or fixing one task use
`quick_check.py PROJECT --fast` instead (seconds: the goldens your change touched, and their evals).
"""
import argparse
import errno
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

OUT = Path("clone") / "evidence" / "validate.txt"
LOGS = Path("clone") / "evidence" / "validate"
PID = Path("clone") / "private" / "validate.pid"


def running(root: Path) -> tuple[int, str] | None:
    """(pid, started HH:MM:SS) of a live full run, else None."""
    try:
        pid, since = (root / PID).read_text().split()[:2]
        os.kill(int(pid), 0)
        return int(pid), since
    except (OSError, ValueError):
        return None


def task_ids(root: Path) -> list[str]:
    """Ids of every task file in clone/tasks/ and tasks/ (one id per file, a symlinked dir counted once)."""
    ids, seen = [], set()
    for d in (root / "clone" / "tasks", root / "tasks"):
        if not d.is_dir() or d.resolve() in seen:
            continue
        seen.add(d.resolve())
        for f in sorted(d.glob("*.json")):
            try:
                tid = json.loads(f.read_text()).get("id") or f.stem
            except (ValueError, OSError, AttributeError):
                tid = f.stem
            if tid not in ids:
                ids.append(tid)
    return ids


def free_ports(n: int, lo: int, hi: int) -> list[int]:
    """Ports in [lo, hi] that nothing listens on and the sandbox lets us reach (a refused connect: free and allowed;
    a permission error: blocked here; a connect that succeeds: in use)."""
    out = []
    for p in range(lo, hi + 1):
        s = socket.socket()
        s.settimeout(0.3)
        try:
            rc = s.connect_ex(("127.0.0.1", p))
        finally:
            s.close()
        if rc == errno.ECONNREFUSED:
            out.append(p)
            if len(out) == n:
                break
    return out


def git(root: Path, *a: str) -> str:
    return subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True).stdout


SKIP_TOP = {".git", "recordings", "node_modules", ".trash", "__pycache__"}
IMAGE = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp4", ".webm", ".mov")


def snapshot_tree(root: Path) -> Path | None:
    """A copy of the folder as it is at launch, under clone/private/ (git-ignored), so the build can keep editing app/
    while the checker serves a fixed tree (when it served the live folder, a write mid-run could fail a task
    falsely). A copy, not `git archive HEAD`: the request's tasks/ link and git-ignored files the server reads are
    untracked (a tasks -> clone/tasks link that was never committed leaves a HEAD copy with no tasks/). Symlinks stay links;
    .git, recordings and images under clone/ are left out. None if the copy fails."""
    tree = root / "clone" / "private" / f"validate_tree_{time.strftime('%H%M%S')}_{os.getpid()}"

    def skip(d: str, names: list[str]) -> set[str]:
        rel = Path(d).relative_to(root)
        out = {n for n in names if n.startswith("validate_tree_")}
        if rel == Path("."):
            out |= SKIP_TOP & set(names)
        if rel.parts[:1] == ("clone",):
            out |= {n for n in names if n.lower().endswith(IMAGE)} | ({"frames"} if rel == Path("clone") else set())
        return out

    try:
        shutil.copytree(root, tree, symlinks=True, ignore=skip)
    except (OSError, shutil.Error):
        shutil.rmtree(tree, ignore_errors=True)
        return None
    return tree


def run_one(root: Path, checker: Path, tid: str, port: int, ws: Path | None = None) -> tuple[str, int, float, str]:
    t0 = time.time()
    ws = ws or root
    log = root / LOGS / f"{tid}.log"
    p = subprocess.run([sys.executable, str(checker), "--port", str(port), "--workspace", str(ws), "--task", tid,
                        "--out", str(root / LOGS / tid)], cwd=ws, capture_output=True, text=True)
    text = p.stdout + p.stderr
    log.write_text(text)
    return tid, p.returncode, time.time() - t0, text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument("--checker", help="the task checker the request ships, as a path (none by default)")
    ap.add_argument("--ports", default="12001-12090", help="range to take free ports from, A-B")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--task", help="one task id only (minutes, not the whole set)")
    a = ap.parse_args(argv)
    root = Path(a.project).resolve()
    # runs in the caller's background shell, never detached: that task's notification is what wakes a solo
    # session. One full run at a time; single tasks never wait.
    checker = Path(a.checker).resolve() if a.checker else None
    if not checker or not checker.is_file():  # requests may ship none; never an error
        print("validate.py: no task checker given (--checker PATH names one the request ships). The full "
              "`quick_check.py .` is the check: golden replay, evals, and the wrong-input and missing-step replays.")
        return 0
    if not a.task:
        if (r := running(root)):
            print(f"validate.py: a full run is already going (pid {r[0]}, since {r[1]}); its result lands in {OUT}. "
                  "Keep building; its notification wakes you.")
            return 0
        (root / PID).parent.mkdir(parents=True, exist_ok=True)
        (root / PID).write_text(f"{os.getpid()} {time.strftime('%H:%M:%S')}\n")
    tree = snapshot_tree(root)
    ids = task_ids(tree or root)  # the tasks in the tree the checker serves
    if a.task:
        ids = [t for t in ids if t == a.task]
    if not ids:
        print("validate.py: no task files in clone/tasks/ or tasks/")
        tree and shutil.rmtree(tree, ignore_errors=True)
        return 2
    lo, hi = (int(x) for x in a.ports.split("-"))
    jobs = max(1, min(a.jobs, len(ids)))
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'validate-benchmark' / 'scripts'))
    from port_lease import connect_free, lease  # D2: shared with every other check, held until exit
    ports = lease(root, range(lo, hi + 1), jobs, free=connect_free)
    if not ports:
        print(f"validate.py: no free port in {a.ports} that this machine lets us reach; pass --ports A-B")
        tree and shutil.rmtree(tree, ignore_errors=True)
        return 2
    head = git(root, "rev-parse", "HEAD").strip() or "none"
    # uncommitted task files only: the tasks -> clone/tasks link itself is untracked in every build (scaffold never
    # commits it), and counting it would make every run DIRTY, so item 3 would never read as validated
    where = ["clone/tasks"] + (["tasks"] if (root / "tasks").is_dir() and not (root / "tasks").is_symlink() else [])
    dirty = sum(1 for ln in git(root, "status", "--porcelain", "--untracked-files=all", "--", *where).splitlines()
                if ln.rstrip().endswith(".json"))
    (root / LOGS).mkdir(parents=True, exist_ok=True)
    # one task: its own file, so a single VALID never reads as the whole set validated (stage.py reads OUT)
    out = root / (OUT.parent / f"validate-{a.task}.txt" if a.task else OUT)
    out.write_text(f"RUNNING since {time.strftime('%H:%M:%S')}: {len(ids)} task(s), {len(ports)} at a time "
                   f"(minutes per task; no EXIT line until every task is done)\n")
    print(f"validate.py: {len(ids)} task(s), {len(ports)} in parallel on ports {ports}; "
          f"each takes minutes (silent wrong-run phase); results in {OUT}")
    free = list(ports)
    results = {}
    with ThreadPoolExecutor(max_workers=len(ports)) as pool:
        pending = {}
        queue = list(ids)

        def submit():
            while queue and free:
                tid, port = queue.pop(0), free.pop(0)
                pending[pool.submit(run_one, root, checker, tid, port, tree)] = port

        submit()
        while pending:
            fut = next(as_completed(list(pending)))
            port = pending.pop(fut)
            tid, rc, secs, text = fut.result()
            results[tid] = (rc, secs, text)
            print(f"  {tid}: {'VALID' if rc == 0 else 'INVALID'} (exit {rc}, {secs:.0f}s) -> {LOGS / (tid + '.log')}",
                  flush=True)
            free.append(port)
            submit()
    if tree is not None:
        shutil.rmtree(tree, ignore_errors=True)
    bad = [t for t in ids if results[t][0] != 0]
    body = "".join(f"== {t}: exit {results[t][0]} in {results[t][1]:.0f}s\n{results[t][2].rstrip()}\n" for t in ids)
    e = 1 if bad else 0
    tmp = out.with_suffix(".tmp")
    tmp.write_text(body + f"tasks valid {len(ids) - len(bad)}/{len(ids)}\nEXIT {e} HEAD {head} DIRTY {dirty}\n")
    os.replace(tmp, out)
    print(f"validate.py: {len(ids) - len(bad)}/{len(ids)} task(s) valid" + (f"; invalid: {', '.join(bad)}" if bad else ""))
    return e


if __name__ == "__main__":
    sys.exit(main())
