"""Rank check: does the clone order agents the way the original does? Model-free statistics on agent scores.

Usage:
  python3 rank_check.py SCORES.csv [SCORES.csv ...] [--runs DIR[=ENV] ...] [--original ENV] [--boot N] [--seed S]

This is the check the internal checks cannot make. A clone can pass every one of them (golden paths finish, empty
runs score 0, every control works) and still not measure agents the way the original does: replaying nine models'
stored episodes on two builds of one app that both passed, one kept 7 of the 10 model pairs the original separates
and reversed none; on the other every model fell to the floor and no pair stayed apart. It needs the original, or a
test or training instance of it, and the same agents scored on both. Without one, skip it and say so in the final
report.

Input rows: env, model, task, score [, rep]. CSV files need those column names; a score is 0-1 (or 0-100, rescaled
when any score in the file is above 1). --runs DIR reads run_episode.py trajectories (DIR/*/trajectory.json: task,
model, rep, score; scripted arms golden/noop and runs with a harness_error are skipped) as env ENV (default the
directory name). One env is the original (--original, default "original"); every other env is compared with it.
Reps of a (env, model, task) are averaged first. Only tasks every model has in both envs are used, and only models
with at least one such task.

Per clone env:
  gap        per model: clone mean - original mean, with a 90% CI from a paired bootstrap over tasks; the average
             shift over models (a clone harder for every model alike moves scores, not ranks); and each model's gap
             minus the average shift, with a Bonferroni-corrected CI over the models.
  rank       Spearman rho and Kendall tau-b between the models' original and clone means, and tau's bootstrap
             median and 90% CI over tasks (tasks resampled, every model's mean recomputed).
  ceiling    when the original has 2+ reps per (model, task): tau between rep-1 and rep-2 means on the original, the
             agreement noise allows. A clone tau near it is as good as rerunning the original.
  pairs      model pairs the original separates (paired-bootstrap 90% CI of the difference excludes 0): kept when
             the clone's CI excludes 0 on the same side, reversed when on the other side by 0.05 or more.
RESULT: RED (exit 1) when any separated pair is reversed; WARN (exit 0) when tau's 90% CI reaches 0, the clone keeps
under half of the separated pairs, the average shift or a model's shift beyond it is 0.05 or more with a CI that
excludes 0, or there are under 3 models or 5 shared tasks (too few to rank); GREEN otherwise. Writes clone/evidence/rank_check.json and a
log when run inside a clone project, else prints only. Exit 2 on bad input.
Cannot see: why a rank moved (audit the episodes), tasks the original cannot score, agents that were not run.
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import os
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import BenchError, find_root  # noqa: E402

SCRIPTED = {"golden", "noop"}
MIN_MODELS, MIN_TASKS = 3, 5
MIN_EFFECT = 0.05  # a shift under 5 points of score is not worth a WARN, whatever its CI


# ---------------------------------------------------------------- input
def read_csv(path: Path) -> list[dict]:
    with path.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    need = {"env", "model", "task", "score"}
    if rows and not need <= set(rows[0]):
        raise BenchError(f"{path}: needs columns {sorted(need)} (has {sorted(rows[0])})")
    out = []
    for i, r in enumerate(rows, 2):
        try:
            s = float(r["score"])
        except (TypeError, ValueError):
            raise BenchError(f"{path}:{i}: score {r['score']!r} is not a number") from None
        out.append({"env": r["env"].strip(), "model": r["model"].strip(), "task": r["task"].strip(),
                    "rep": str(r.get("rep") or "1").strip(), "score": s})
    if any(r["score"] > 1 for r in out):
        for r in out:
            r["score"] /= 100.0
    return out


def read_runs(spec: str) -> list[dict]:
    d, _, env = spec.partition("=")
    p = Path(d)
    if not p.is_dir():
        raise BenchError(f"--runs {d}: not a directory")
    env = env or p.name
    out = []
    for f in sorted(p.glob("*/trajectory.json")):
        try:
            t = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if t.get("arm") in SCRIPTED or t.get("harness_error") or t.get("score") is None:
            continue
        out.append({"env": env, "model": str(t.get("model") or t.get("arm")), "task": str(t["task"]),
                    "rep": str(t.get("rep", 1)), "score": float(t["score"])})
    return out


def table(rows: list[dict]) -> dict:
    """env -> model -> task -> {rep: score} (reps averaged later)."""
    t: dict = {}
    for r in rows:
        t.setdefault(r["env"], {}).setdefault(r["model"], {}).setdefault(r["task"], {})[r["rep"]] = r["score"]
    return t


# ---------------------------------------------------------------- statistics (stdlib only)
def ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def pearson(a: list[float], b: list[float]) -> float | None:
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va == 0 or vb == 0:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (va * vb) ** 0.5


def spearman(a: list[float], b: list[float]) -> float | None:
    return pearson(ranks(a), ranks(b))


def kendall_tau_b(a: list[float], b: list[float]) -> float | None:
    conc = disc = ta = tb = 0
    n = len(a)
    for i in range(n):
        for j in range(i + 1, n):
            da, db = a[i] - a[j], b[i] - b[j]
            if da == 0 and db == 0:
                continue
            if da == 0:
                ta += 1
            elif db == 0:
                tb += 1
            elif (da > 0) == (db > 0):
                conc += 1
            else:
                disc += 1
    den = ((conc + disc + ta) * (conc + disc + tb)) ** 0.5
    return None if den == 0 else (conc - disc) / den


def quantile(xs: list[float], q: float) -> float:
    s = sorted(xs)
    k = (len(s) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def ci90(xs: list[float]) -> list[float]:
    return [round(quantile(xs, 0.05), 4), round(quantile(xs, 0.95), 4)]


def mean(xs) -> float:
    xs = list(xs)
    return sum(xs) / len(xs)


# ---------------------------------------------------------------- comparison
def compare(t: dict, orig: str, env: str, boot: int, seed: int) -> dict:
    models = sorted(set(t[orig]) & set(t[env]))
    tasks = sorted(set.intersection(*[set(t[orig][m]) & set(t[env][m]) for m in models])) if models else []
    res: dict = {"env": env, "models": models, "tasks": tasks, "n_models": len(models), "n_tasks": len(tasks)}
    if len(models) < 2 or not tasks:
        return res
    o = {m: [mean(t[orig][m][k].values()) for k in tasks] for m in models}
    c = {m: [mean(t[env][m][k].values()) for k in tasks] for m in models}
    om, cm = [mean(o[m]) for m in models], [mean(c[m]) for m in models]
    rng = random.Random(seed)
    idx = [[rng.randrange(len(tasks)) for _ in tasks] for _ in range(boot)]
    res["per_model"] = {}
    lvl = [mean(mean(c[m][k] - o[m][k] for k in s) for m in models) for s in idx]
    res["level_shift"] = {"gap": round(mean(cm) - mean(om), 4), "gap_ci90": ci90(lvl)}
    q = 0.05 / len(models)  # per-model CIs, Bonferroni over the models
    for i, m in enumerate(models):
        gaps = [mean(c[m][k] - o[m][k] for k in s) for s in idx]
        rel = [g - l for g, l in zip(gaps, lvl)]
        res["per_model"][m] = {"original": round(om[i], 4), "clone": round(cm[i], 4),
                               "gap": round(cm[i] - om[i], 4), "gap_ci90": ci90(gaps),
                               "relative_gap": round(cm[i] - om[i] - (mean(cm) - mean(om)), 4),
                               "relative_ci": [round(quantile(rel, q), 4), round(quantile(rel, 1 - q), 4)]}
    res["spearman"] = spearman(om, cm)
    res["kendall_tau"] = kendall_tau_b(om, cm)
    taus = [x for s in idx if (x := kendall_tau_b([mean(o[m][k] for k in s) for m in models],
                                                  [mean(c[m][k] for k in s) for m in models])) is not None]
    if taus:
        res["tau_boot_median"], res["tau_ci90"] = round(quantile(taus, 0.5), 4), ci90(taus)
    rev, sep, kept = [], 0, 0
    for i, a in enumerate(models):
        for b in models[i + 1:]:
            lo_o, hi_o = ci90([mean(o[a][k] - o[b][k] for k in s) for s in idx])
            dc = [mean(c[a][k] - c[b][k] for k in s) for s in idx]
            lo_c, hi_c = ci90(dc)
            d_c = mean(c[a]) - mean(c[b])
            if lo_o > 0 or hi_o < 0:
                sep += 1
                if (lo_o > 0 and lo_c > 0) or (hi_o < 0 and hi_c < 0):
                    kept += 1
                elif abs(d_c) >= MIN_EFFECT and ((lo_o > 0 and hi_c < 0) or (hi_o < 0 and lo_c > 0)):
                    rev.append({"pair": [a, b], "original_diff_ci90": [lo_o, hi_o], "clone_diff_ci90": [lo_c, hi_c]})
    res["separated_pairs"], res["kept"], res["reversed"] = sep, kept, rev
    return res


def ceiling(t: dict, orig: str, models: list[str], tasks: list[str]) -> float | None:
    """tau between rep-1 and rep-2 means on the original (the first two reps of each task, sorted by name)."""
    r1, r2 = [], []
    for m in models:
        a, b = [], []
        for k in tasks:
            reps = [t[orig][m][k][r] for r in sorted(t[orig][m][k])]
            if len(reps) < 2:
                return None
            a.append(reps[0])
            b.append(reps[1])
        r1.append(mean(a))
        r2.append(mean(b))
    return kendall_tau_b(r1, r2)


def verdict(res: dict) -> tuple[list[str], list[str]]:
    red, warn = [], []
    env = res["env"]
    if res["n_models"] < MIN_MODELS or res["n_tasks"] < MIN_TASKS:
        warn.append(f"{env}: {res['n_models']} model(s) x {res['n_tasks']} shared task(s); needs {MIN_MODELS}+ models "
                    f"and {MIN_TASKS}+ tasks to compare a ranking")
    for r in res.get("reversed", []):
        a, b = r["pair"]
        red.append(f"{env}: the original ranks {a} and {b} apart (diff 90% CI {r['original_diff_ci90']}) and the clone "
                   f"reverses them (CI {r['clone_diff_ci90']})")
    if "tau_ci90" in res and res["tau_ci90"][0] <= 0:
        warn.append(f"{env}: Kendall tau 90% CI {res['tau_ci90']} reaches 0: the clone's order is not shown to follow "
                    f"the original's")
    if res.get("separated_pairs") and res["kept"] * 2 < res["separated_pairs"]:
        warn.append(f"{env}: the clone keeps {res['kept']} of the {res['separated_pairs']} model pair(s) the original "
                    f"separates: it does not tell these models apart")
    ls = res.get("level_shift")
    if ls and abs(ls["gap"]) >= MIN_EFFECT and (ls["gap_ci90"][0] > 0 or ls["gap_ci90"][1] < 0):
        warn.append(f"{env}: every score shifts {ls['gap']:+.3f} on average (90% CI {ls['gap_ci90']}): compare ranks "
                    f"across the two, not scores")
    for m, p in res.get("per_model", {}).items():
        lo, hi = p["relative_ci"]
        if abs(p["relative_gap"]) >= MIN_EFFECT and (lo > 0 or hi < 0):
            warn.append(f"{env}: the clone {'favours' if lo > 0 else 'penalises'} {m} by {p['relative_gap']:+.3f} "
                        f"beyond the average shift (CI [{lo}, {hi}], Bonferroni over models)")
    return red, warn


def fmt(x) -> str:
    return "n/a" if x is None else f"{x:.2f}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("csv", nargs="*", type=Path)
    ap.add_argument("--runs", action="append", default=[], help="DIR[=ENV]: run_episode trajectories as env ENV")
    ap.add_argument("--original", default="original", help='the original env name (default "original")')
    ap.add_argument("--boot", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    try:
        root = find_root()
    except BenchError:
        root = None
    lines: list[str] = []

    def log(m: str = "") -> None:
        print(m, flush=True)
        lines.append(m)
    try:
        rows = [r for p in a.csv for r in read_csv(p)] + [r for s in a.runs for r in read_runs(s)]
    except (BenchError, OSError) as e:
        print(f"RESULT: ERROR — {e}")
        return 2
    t = table(rows)
    if a.original not in t:
        print(f"RESULT: ERROR — no rows for the original env {a.original!r} (envs: {sorted(t) or 'none'})")
        return 2
    others = sorted(e for e in t if e != a.original)
    if not others:
        print(f"RESULT: ERROR — only the original env {a.original!r}; add the clone's scores")
        return 2
    report, red, warn = {"original": a.original, "envs": []}, [], []
    for env in others:
        res = compare(t, a.original, env, a.boot, a.seed)
        if res.get("tasks"):
            res["ceiling_tau"] = ceiling(t, a.original, res["models"], res["tasks"])
        report["envs"].append(res)
        log(f"{env} vs {a.original}: {res['n_models']} model(s), {res['n_tasks']} shared task(s)")
        for m, p in res.get("per_model", {}).items():
            log(f"  {m}: original {p['original']:.3f}  clone {p['clone']:.3f}  gap {p['gap']:+.3f} "
                f"90% CI {p['gap_ci90']}")
        if "per_model" in res:
            log(f"  Spearman {fmt(res['spearman'])}  Kendall tau {fmt(res['kendall_tau'])}  tau boot median "
                f"{fmt(res.get('tau_boot_median'))} 90% CI {res.get('tau_ci90')}  ceiling tau "
                f"{fmt(res.get('ceiling_tau'))}")
            log(f"  pairs the original separates: {res['separated_pairs']}; the clone keeps {res['kept']}, reverses "
                f"{len(res['reversed'])}; average shift {res['level_shift']['gap']:+.3f} "
                f"90% CI {res['level_shift']['gap_ci90']}")
        r, w = verdict(res)
        red += r
        warn += w
    for w in warn:
        log(f"WARN {w}")
    for r in red:
        log(f"RED {r}")
    summary = f"{len(others)} clone env(s) compared with {a.original}"
    result = (f"RESULT: RED — {len(red)} problem(s); first: {red[0][:200]}" if red else
              f"RESULT: WARN — {len(warn)} warning(s); {summary}" if warn else f"RESULT: GREEN — {summary}")
    print(result)
    if root:
        ev = root / "clone" / "evidence"
        ev.mkdir(parents=True, exist_ok=True)
        (ev / "rank_check.json").write_text(json.dumps(report, indent=1) + "\n")
        stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        lf = ev / f"rank_check-{stamp}-{os.getpid()}.log"
        lf.write_text("\n".join(lines + [result]) + "\n")
        print(f"log: {lf.relative_to(root)}")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
