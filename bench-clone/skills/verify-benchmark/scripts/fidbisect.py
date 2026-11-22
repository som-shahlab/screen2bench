#!/usr/bin/env python3
"""Find the commit that broke one fidpack step or changed one shot, by binary search over first-parent history.

Usage (from the clone project's git repo, or pass --project):
  python3 fidbisect.py --file STEPS.json --good SHA [--bad HEAD] (--step N | --shot TAG) [--port 4955] [--work W]
  python3 fidbisect.py --file STEPS.json --probe SHA [--port 4955]     (build one tree, replay once, print the result)

--step: "bad" = that step logs an ERR.  --shot: "bad" = that shot differs from the --good commit's shot (> 8/channel).
Each probe is a `git archive | tar` tree of the candidate commit (plus the gitignored personal_data_file, if the
project has one) and one fidpack replay on a single worker, so a 40-commit range costs about 6 probes.
Trees and replays go to --work (default <project>/clone/evidence/bisect/); trees move to <work>/.trash afterwards.
Prints one FIDBISECT line naming the first bad commit (or why there is nothing to bisect).
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import fidpack  # noqa: E402
from bench_common import find_root  # noqa: E402


class Repo:
    def __init__(self, root: Path, work: Path):
        self.root, self.work = root, work

    def git(self, *a: str) -> str:
        return subprocess.check_output(["git", "-C", str(self.root), *a], text=True).strip()

    def tree(self, sha: str) -> Path:
        tree = self.work / f"tree-{sha}"
        if not tree.exists():
            tree.mkdir(parents=True)
            arc = subprocess.Popen(["git", "-C", str(self.root), "archive", sha], stdout=subprocess.PIPE)
            subprocess.run(["tar", "-x", "-C", str(tree)], stdin=arc.stdout, check=True)
            arc.stdout.close()
            if arc.wait():
                raise SystemExit(f"git archive {sha} failed")
            pd = fidpack.config(self.root).get("personal_data_file")  # gitignored: never in the archive
            if pd and pd != "none" and (self.root / pd).is_file() and not (tree / pd).exists():
                (tree / pd).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(self.root / pd, tree / pd)
        return tree

    def probe(self, sha: str, f: Path, port: int) -> Path:
        tree, out = self.tree(sha), self.work / f"out-{sha}-{f.stem}"
        d = out / f"{fidpack.audit_name(f)}__{f.stem}"
        if not (d / "log.json").exists():
            out.mkdir(parents=True, exist_ok=True)
            fidpack.run_worker(tree, port, [f], out)
        return d


def is_bad(repo: Repo, sha: str, a, f: Path, good_dir: Path | None) -> bool:
    d = repo.probe(sha, f, a.port)
    if a.step is not None:
        log = json.loads((d / "log.json").read_text())["log"]
        return any("ERR" in e and e["i"] == a.step for e in log)
    png, ref = d / f"{a.shot}.png", good_dir / f"{a.shot}.png"
    return not png.exists() or fidpack.img_diff(ref, png)[0] > 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--project", help="git repo of the clone project (default: the clone project above the cwd)")
    ap.add_argument("--file", required=True, help="one fidpack step file")
    ap.add_argument("--good", help="a commit where the step/shot is fine"); ap.add_argument("--bad", default="HEAD")
    ap.add_argument("--step", type=int); ap.add_argument("--shot")
    ap.add_argument("--probe", metavar="SHA", help="only build SHA's tree and replay --file once")
    ap.add_argument("--port", type=int, default=4955); ap.add_argument("--work")
    a = ap.parse_args()
    root = Path(a.project).resolve() if a.project else find_root()
    repo = Repo(root, Path(a.work).resolve() if a.work else root / "clone" / "evidence" / "bisect")
    f = Path(a.file).resolve()
    if a.probe:
        sha = repo.git("rev-parse", "--short=7", a.probe)
        d = repo.probe(sha, f, a.port)
        log = json.loads((d / "log.json").read_text())["log"]
        print(f"FIDBISECT probe {sha}: tree {repo.work / f'tree-{sha}'}, {sum('shot' in e for e in log)} shots, "
              f"{sum('ERR' in e for e in log)} step errors -> {d}")
        return
    if not a.good:
        ap.error("--good is required (or use --probe)")
    if (a.step is None) == (a.shot is None):
        ap.error("give exactly one of --step / --shot")
    good, bad = repo.git("rev-parse", "--short=7", a.good), repo.git("rev-parse", "--short=7", a.bad)
    revs = repo.git("rev-list", "--first-parent", "--abbrev-commit", "--abbrev=7", f"{good}..{bad}").split()[::-1]  # oldest first
    t0 = time.time()
    good_dir = repo.probe(good, f, a.port) if a.shot else None
    if a.step is not None and is_bad(repo, good, a, f, None):
        print(f"FIDBISECT: step {a.step} already errors at good {good}: not a regression in this range"); return
    if not is_bad(repo, bad, a, f, good_dir):
        print(f"FIDBISECT: {bad} is not bad (step/shot clean): nothing to bisect"); return
    lo, hi = -1, len(revs) - 1  # revs[hi] is bad; revs[lo] (or good) is good
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if is_bad(repo, revs[mid], a, f, good_dir):
            hi = mid
        else:
            lo = mid
    first = revs[hi]
    print(f"FIDBISECT: first bad {first} ({repo.git('log', '-1', '--format=%s', first)[:120]}) "
          f"after {revs[lo] if lo >= 0 else good}; {len(revs)} commits, {round(time.time() - t0)} s")
    trash = repo.work / ".trash"
    trash.mkdir(exist_ok=True)
    for p in repo.work.glob("tree-*"):
        p.rename(trash / f"{p.name}-{int(time.time())}")


if __name__ == "__main__":
    main()
