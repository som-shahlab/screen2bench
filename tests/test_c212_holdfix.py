"""c212 hold and fairness fixes, each watched to fire:

- the shipped plugin names no evaluator path, scorer, scoring crawler or scored column, and carries no click-reach
  crawl or hold;
- two ship_check runs never share a half-written log, and --fast writes no log (c22: ship_check.sh replaces
  privacy_gate.sh; the brand, privacy-DONE, pd_draft and privacy-guide cases went with the hiding code).
No browser, no server, no network. Fixture terms are invented."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent / "bench-clone"
SCRIPTS = PLUGIN / "skills" / "clone-from-videos" / "scripts"
HOOKS = PLUGIN / "hooks"
for p in (str(SCRIPTS), str(HOOKS)):
    if p not in sys.path:
        sys.path.insert(0, p)


# ---------------------------------------------------------------- P0-2: no scorer knowledge ships
# files another branch edits in parallel (their own audit covers them)
OTHERS = ("skills/write-tasks/", "agents/task-", "skills/build-environment/references/tasks.md", "task_lint.py",
          "check_tasks.py")
SCORER = re.compile(r"judge_reach|judge-reach|click_reach|click-reach|clickreach|judge crawl|scoring crawler|crawl\.py|score_v\d|bench-clone-paper|"
                    r"vlm-fidelity|visual preference|visual similarity|scores? zero|visual columns?|"
                    r"the judge(?:'s)? crawler|text match\b", re.I)


def test_fire_no_scorer_or_evaluator_reference_ships():
    hits = []
    for f in sorted(PLUGIN.rglob("*")):
        rel = f.relative_to(PLUGIN).as_posix()
        if not f.is_file() or "__pycache__" in rel or any(o in rel for o in OTHERS):
            continue
        if f.suffix not in (".py", ".md", ".sh", ".mjs", ".json", ".txt"):
            continue
        for n, ln in enumerate(f.read_text(errors="replace").splitlines(), 1):
            if SCORER.search(ln) and "Visual similarity to the recordings is reviewed by a verifier" not in ln:
                hits.append(f"{rel}:{n}")
    assert not hits, hits


# ---------------------------------------------------------------- fixtures
def _git(root: Path, *a: str) -> str:
    return subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, check=True).stdout.strip()


def _project(tmp_path: Path, screens_md: str = "s001 | / | worklist\ns002 | /denials/D-1001 | detail\n") -> Path:
    root = tmp_path / "p"
    (root / "clone" / "trace").mkdir(parents=True)
    (root / "clone" / "trace" / "screens.md").write_text(screens_md)
    (root / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    (root / "app").mkdir()
    (root / "app" / "a.js").write_text("// T01\n")
    (root / ".gitignore").write_text("clone/evidence/\nclone/private/\nclone/.hooks/\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x")
    return root


def _stub_gate(tmp_path: Path, sleep_s: float) -> tuple[Path, Path]:
    """ship_check.sh in a copy of its folder layout whose checks are stubs (each sleeps, then prints GREEN)."""
    base = tmp_path / "plug"
    v = base / "skills" / "validate-benchmark" / "scripts"
    v.mkdir(parents=True)
    shutil.copy(PLUGIN / "skills" / "validate-benchmark" / "scripts" / "ship_check.sh", v / "ship_check.sh")
    (v / "ship_check.py").write_text(f"import time, sys\ntime.sleep({sleep_s})\nprint('RESULT: GREEN')\n")
    root = _project(tmp_path / "proj")
    return v / "ship_check.sh", root


def test_fire_a_running_ship_check_never_leaves_a_half_written_log(tmp_path):
    gate, root = _stub_gate(tmp_path, 1.0)
    head = _git(root, "rev-parse", "--short", "HEAD")
    log = root / "clone" / "evidence" / f"ship-{head}.log"
    a = subprocess.Popen(["bash", str(gate), str(root)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    time.sleep(2.0)
    b = subprocess.Popen(["bash", str(gate), str(root)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    mid = []
    while b.poll() is None or a.poll() is None:
        if log.is_file():
            mid.append(log.read_text())
        time.sleep(0.2)
    assert a.returncode == 0 and b.returncode == 0
    assert all(t.count("RESULT:") == 1 for t in mid), [t.count("RESULT:") for t in mid]   # never partial or mixed
    final = log.read_text()
    assert final.count("RESULT: GREEN") == 1 and final.count("secrets: GREEN") == 1, final


def test_fire_ship_check_fast_writes_no_log(tmp_path):
    gate, root = _stub_gate(tmp_path, 0)
    r = subprocess.run(["bash", str(gate), str(root), "--fast"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "secrets: GREEN" in r.stdout and "RESULT: GREEN" in r.stdout
    assert not list((root / "clone" / "evidence").glob("ship-*.log")) if (root / "clone" / "evidence").is_dir() \
        else True
