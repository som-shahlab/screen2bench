"""rank_check.py: model-free rank agreement between the original and a clone, on synthetic score tables with a known
answer (same order, a reversed pair, a clone that scores every model alike, too few models), run_episode trajectories
as input, and the evidence file inside a project.

    python3 -m pytest -q tests/test_rank_check.py
"""
from __future__ import annotations

import csv
import json
import random
import re
import subprocess
import sys
from pathlib import Path

import pytest

S = Path(__file__).resolve().parent.parent / "bench-clone" / "skills" / "validate-benchmark" / "scripts"
sys.path.insert(0, str(S))
import rank_check as R  # noqa: E402

LEVELS = {"m1": 0.9, "m2": 0.7, "m3": 0.5, "m4": 0.3}


def table(path: Path, envs: dict, tasks: int = 12, seed: int = 1, scale: float = 1.0) -> Path:
    """envs: env -> model -> level; each task's score = level + noise, clipped to [0, 1]."""
    rng = random.Random(seed)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["env", "model", "task", "score"])
        for env, lv in envs.items():
            for m, x in lv.items():
                for k in range(tasks):
                    w.writerow([env, m, f"t{k}", round(scale * min(1, max(0, x + rng.uniform(-0.1, 0.1))), 4)])
    return path


def run(cwd: Path, *args: str) -> tuple[int, str]:
    p = subprocess.run([sys.executable, str(S / "rank_check.py"), *args], cwd=cwd, capture_output=True, text=True,
                       timeout=120)
    return p.returncode, p.stdout + p.stderr


def test_same_order_is_green(tmp_path):
    f = table(tmp_path / "s.csv", {"original": LEVELS, "clone": {m: x - 0.02 for m, x in LEVELS.items()}})
    code, out = run(tmp_path, str(f))
    assert code == 0 and "RESULT: GREEN" in out, out
    assert "the clone keeps 6, reverses 0" in out, out


def test_reversed_pair_is_red(tmp_path):
    clone = dict(LEVELS, m1=0.3, m4=0.9)
    f = table(tmp_path / "s.csv", {"original": LEVELS, "clone": clone})
    code, out = run(tmp_path, str(f))
    assert code == 1 and "RESULT: RED" in out, out
    assert "reverses them" in out, out


def test_clone_that_scores_everyone_alike_warns(tmp_path):
    f = table(tmp_path / "s.csv", {"original": LEVELS, "clone": {m: 0.1 for m in LEVELS}})
    code, out = run(tmp_path, str(f))
    assert code == 0 and "RESULT: WARN" in out, out
    assert "keeps 0 of the 6 model pair(s)" in out and "every score shifts" in out, out


def test_uniform_shift_warns_once_not_per_model(tmp_path):
    f = table(tmp_path / "s.csv", {"original": LEVELS, "clone": {m: x - 0.25 for m, x in LEVELS.items()}})
    code, out = run(tmp_path, str(f))
    assert code == 0 and "every score shifts" in out, out
    assert "beyond the average shift" not in out, out


def test_too_few_models_warns(tmp_path):
    lv = {"m1": 0.9, "m2": 0.3}
    f = table(tmp_path / "s.csv", {"original": lv, "clone": lv})
    code, out = run(tmp_path, str(f))
    assert code == 0 and "needs 3+ models" in out, out


def test_percent_scores_rescaled(tmp_path):
    f = table(tmp_path / "s.csv", {"original": LEVELS, "clone": LEVELS}, scale=100)
    code, out = run(tmp_path, str(f))
    assert code == 0 and re.search(r"m1: original 0\.\d{3}  clone 0\.\d{3}", out), out


def test_bad_input_is_error(tmp_path):
    (tmp_path / "s.csv").write_text("env,model,task\noriginal,m1,t0\n")
    code, out = run(tmp_path, "s.csv")
    assert code == 2 and "RESULT: ERROR" in out and "needs columns" in out, out
    f = table(tmp_path / "o.csv", {"clone": LEVELS})
    code, out = run(tmp_path, str(f))
    assert code == 2 and "no rows for the original" in out, out


def test_runs_dir_and_project_evidence(tmp_path):
    root = tmp_path / "proj"
    (root / "clone").mkdir(parents=True)
    (root / "clone" / "config.json").write_text("{}")
    runs = root / "clone" / "runs"
    rng = random.Random(3)
    for m, x in LEVELS.items():
        for k in range(8):
            for arm, score, err in ((m, x + rng.uniform(-0.05, 0.05), None), ("golden", 1.0, None),
                                    ("noop", 0.0, None), (m + "-crash", 0.0, "timeout")):
                d = runs / f"t{k}__{arm}__1"
                d.mkdir(parents=True, exist_ok=True)
                (d / "trajectory.json").write_text(json.dumps(
                    {"task": f"t{k}", "arm": arm, "model": m if arm != "golden" and arm != "noop" else arm,
                     "rep": 1, "score": score, "harness_error": err}))
    orig = table(tmp_path / "o.csv", {"original": LEVELS}, tasks=8)
    code, out = run(root, str(orig), "--runs", f"{runs}=clone")
    assert code == 0 and "RESULT: GREEN" in out, out
    assert "4 model(s), 8 shared task(s)" in out, out  # golden, noop and the harness errors skipped
    rep = json.loads((root / "clone" / "evidence" / "rank_check.json").read_text())
    assert rep["envs"][0]["kept"] == 6 and rep["envs"][0]["reversed"] == []
    assert list((root / "clone" / "evidence").glob("rank_check-*.log"))


def test_ceiling_from_two_reps(tmp_path):
    f = tmp_path / "s.csv"
    rng = random.Random(5)
    with f.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["env", "model", "task", "score", "rep"])
        for env in ("original", "clone"):
            for m, x in LEVELS.items():
                for k in range(10):
                    for rep in (1, 2) if env == "original" else (1,):
                        w.writerow([env, m, f"t{k}", round(x + rng.uniform(-0.05, 0.05), 3), rep])
    code, out = run(tmp_path, str(f))
    assert code == 0 and "ceiling tau 1.00" in out, out


@pytest.mark.parametrize("a,b,tau", [([1, 2, 3, 4], [1, 2, 3, 4], 1.0), ([1, 2, 3, 4], [4, 3, 2, 1], -1.0),
                                     ([1, 2, 3], [1, 1, 1], None)])
def test_kendall_tau_b(a, b, tau):
    assert R.kendall_tau_b(a, b) == tau


def test_spearman_ties_average_ranks():
    assert R.ranks([3, 1, 3, 2]) == [3.5, 1.0, 3.5, 2.0]
    assert R.spearman([1, 2, 3], [10, 20, 30]) == pytest.approx(1.0)
