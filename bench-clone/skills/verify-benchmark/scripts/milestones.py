"""Milestones: each task's major steps (2-20, not clicks), checked without a model, located in the recording for a
descriptive demonstrator time, and tracked per agent episode. Milestones never change a task's score.

Usage (from the clone project):
  python3 milestones.py check  [--task ID ...]           schema + recording anchors, offline (walk_golden checks firing)
  python3 milestones.py report [RUN_DIR ...] [--runs DIR] per-episode summaries + per-model totals -> clone/evidence/

Task fields (clone/tasks/<id>.json):
  "milestones": [{"name": "Ship the order", "kind": "outcome", "done_when": [{"eval": 0}, {"eval": 1}],
                  "trace": {"video": "rec1", "frame": "rec1_t01153"}}, ...]
  golden steps carry the boundary: {"click": "Ship", "milestone": "Ship the order"} on the LAST step of each milestone;
  every milestone is marked exactly once, in list order, and the last golden step carries the last milestone. A step
  that ends several milestones lists them: "milestone": ["Open the order", "See the missing address"].
  done_when  ALL conditions hold, model-free:
             {"eval": i}                                  task eval i passes on /__bench/state (prefer this for outcomes)
             {"state": jmespath, "expected_value"|"contains_value": v}       on /__bench/state
             {"field": label, "value": v}                 the visible field with that accessible label holds v
             {"text": s, "in": css}                       s in the visible text of the elements matching css (default
                                                          "main, [role=main]", falling back to body; an explicit
                                                          css that matches nothing reads as empty; text inside
                                                          role=status|alert, i.e. toasts, never counts)
             {"url": substring} | {"url_re": regex}       on the page URL
  kind       "outcome": a state change the goal needs (needs an eval/state condition; must hold from its step to the
             end of the golden walk; counted for the agent only if it still holds at the episode's end);
             "path": a screen or fact passed on the way (reported to locate where an agent diverged, never aggregated).
  trace      optional: the trace line whose action completes the milestone (video = trace file stem, frame = that
             line's "frame"). Recorded seconds for milestone k = end(k) - end(k-1), end = t of the next line (the frame
             showing the effect); the first starts at the video's first line. Descriptive only: no agent/human ratio.
Reached (agent and golden walk alike): observations o_0 (start page) .. o_n (end); milestone k is reached at the
first j >= reached(k-1) where done_when holds (an unreached milestone does not move the cursor, so a valid shortcut
past a path milestone still credits later ones).
Config: "milestones": "required" makes a task without milestones RED; "recordings_by": "human" | "demonstrator" |
"script" labels recorded times (default "demonstrator": a recording is a rehearsed run by someone who knew the task).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import BenchError, Log, _git, _search, die, evaluate, find_root, load_config, load_tasks, values_match  # noqa: E402

MAX_MILESTONES = 20
KINDS = ("outcome", "path")
COND_KEYS = ("eval", "state", "field", "text", "url", "url_re")
DEFAULT_IN = "main, [role=main]"
# visible text of the matching elements (the default selector falls back to body); toast text excluded
TEXT_JS = """([sel, fallback]) => {
  const vis = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  let els = [...document.querySelectorAll(sel)].filter(vis);
  if (!els.length && fallback && document.body) els = [document.body];
  const live = '[role=status],[role=alert]';  // toasts; aria-live alone is not skipped (apps put it on main)
  return els.filter(e => !e.closest(live)).map(e => {
    let t = e.innerText;  // read-only: live-region text (toasts) is cut out of the string, the DOM is never touched
    for (const n of e.querySelectorAll(live)) { const x = n.innerText; if (x) t = t.replace(x, ''); }
    return t;
  }).join('\\n');
}"""


def gestures(golden: list[dict]) -> int:
    return sum(2 if "fill" in s else 1 for s in golden)


def agent_actions(golden: list[dict]) -> int:
    """Golden steps in the agent's action grammar: a fill is click + type, a native select click + type + Enter."""
    return sum(3 if "select" in s else 2 if "fill" in s else 1 for s in golden)


def ms_hash(task: dict) -> str:
    body = {"milestones": task.get("milestones"), "marks": [s.get("milestone") for s in task.get("golden") or []],
            "evals": task.get("evals")}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]


def step_marks(step: dict) -> list[str]:
    """The milestone names a golden step ends: "milestone" is a name, or a list when one step ends several."""
    m = step.get("milestone")
    return [m] if isinstance(m, str) else [x for x in m if isinstance(x, str)] if isinstance(m, list) else []


def marks(task: dict) -> dict[str, int]:
    """milestone name -> 1-based golden step that ends it."""
    return {n: i for i, s in enumerate(task.get("golden") or [], 1) for n in step_marks(s)}


# ---------------------------------------------------------------- conditions
def _page_keys(task: dict) -> tuple[set, set]:
    sels, fields = set(), set()
    for m in task.get("milestones") or []:
        for c in m.get("done_when") or []:
            if isinstance(c, dict) and "text" in c:
                sels.add(c.get("in") or DEFAULT_IN)
            if isinstance(c, dict) and "field" in c:
                fields.add(c["field"])
    return sels, fields


def observe(page, env, task: dict) -> dict:
    """{"state", "url", "text": {css: str}, "field": {label: value|None}}: what the conditions read, nothing else."""
    sels, fields = _page_keys(task)
    obs = {"state": env.state(), "url": page.url, "text": {}, "field": {}}
    for sel in sels:
        try:
            obs["text"][sel] = page.evaluate(TEXT_JS, [sel, sel == DEFAULT_IN])
        except Exception:  # noqa: BLE001 — mid-navigation: the context is gone, the next observation sees the page
            obs["text"][sel] = ""
    for f in fields:
        try:
            loc = page.get_by_label(f, exact=True)
            vis = [loc.nth(i) for i in range(loc.count()) if loc.nth(i).is_visible()]
            obs["field"][f] = vis[0].input_value() if vis else None
        except Exception:  # noqa: BLE001
            obs["field"][f] = None
    return obs


def cond_holds(c: dict, obs: dict, task: dict) -> bool:
    if "eval" in c:
        evs = task.get("evals") or []
        i = c["eval"]
        if obs.get("state") is None or not isinstance(i, int) or not 0 <= i < len(evs):
            return False
        return evaluate({"evals": [evs[i]]}, obs["state"])["evals"][0]["ok"] is True
    if "state" in c:
        if obs.get("state") is None:
            return False
        got = _search(c["state"], obs["state"])
        if "expected_value" in c:
            return values_match(got, c["expected_value"])
        try:
            return got is not None and c["contains_value"] in got
        except (TypeError, KeyError):
            return False
    if "field" in c:
        got = (obs.get("field") or {}).get(c["field"])
        return got is not None and str(got) == str(c.get("value", ""))
    if "text" in c:
        return c["text"] in (obs.get("text") or {}).get(c.get("in") or DEFAULT_IN, "")
    if "url" in c:
        return c["url"] in (obs.get("url") or "")
    if "url_re" in c:
        return re.search(c["url_re"], obs.get("url") or "") is not None
    return False


def holds(m: dict, obs: dict, task: dict) -> bool:
    conds = m.get("done_when") or []
    return bool(conds) and all(cond_holds(c, obs, task) for c in conds)


def vector(task: dict, obs: dict) -> list[bool]:
    return [holds(m, obs, task) for m in task.get("milestones") or []]


def reached(vectors: list[list[bool]]) -> list[int | None]:
    """Ordered first-reached observation index per milestone (see module doc)."""
    out, cur = [], 0
    n = len(vectors[0]) if vectors else 0
    for k in range(n):
        j = next((j for j in range(cur, len(vectors)) if vectors[j][k]), None)
        out.append(j)
        if j is not None:
            cur = j
    return out


# ---------------------------------------------------------------- schema
def schema_problems(task: dict, cfg: dict | None = None) -> tuple[list[str], list[str]]:
    """(RED, WARN) for the milestones fields (no browser)."""
    tid, ms = task["id"], task.get("milestones")
    golden = task.get("golden") or []
    if ms is None:
        stray = [i for i, s in enumerate(golden, 1) if step_marks(s)]
        red = [f"{tid}: golden steps {stray} carry milestone marks but the task has no milestones"] if stray else []
        if (cfg or {}).get("milestones") == "required":
            red.append(f"{tid}: no milestones (config \"milestones\": \"required\")")
        return red, []
    if not isinstance(ms, list) or not ms:
        return [f"{tid}: milestones must be a non-empty list"], []
    red, warn = [], []
    lo = 1 if gestures(golden) <= 3 else 2
    if not lo <= len(ms) <= MAX_MILESTONES:
        red.append(f"{tid}: {len(ms)} milestone(s); need {lo} to {MAX_MILESTONES} (major steps, not clicks)")
    names = [m.get("name") for m in ms]
    if any(not isinstance(n, str) or not n.strip() for n in names):
        red.append(f"{tid}: every milestone needs a name")
    if len(set(names)) != len(names):
        red.append(f"{tid}: milestone names must be unique")
    mk = [(i, n) for i, s in enumerate(golden, 1) for n in step_marks(s)]
    if [n for _, n in mk] != names:
        red.append(f"{tid}: golden milestone marks {[n for _, n in mk]} must name every milestone once, in order "
                   f"{names}")
    elif golden and mk[-1][0] != len(golden):
        red.append(f"{tid}: the last golden step must carry the last milestone {names[-1]!r} (the finished task)")
    n_evals = len(task.get("evals") or [])
    for k, m in enumerate(ms, 1):
        where = f"{tid} milestone {k} {m.get('name')!r}"
        if m.get("kind") not in KINDS:
            red.append(f"{where}: kind must be one of {KINDS}")
        conds = m.get("done_when")
        if not isinstance(conds, list) or not conds:
            red.append(f"{where}: done_when must be a non-empty list of conditions")
            continue
        for c in conds:
            keys = [x for x in COND_KEYS if x in c] if isinstance(c, dict) else []
            if len(keys) != 1:
                red.append(f"{where}: each condition needs exactly one of {COND_KEYS}: {c!r}")
            elif keys == ["eval"] and not (isinstance(c["eval"], int) and 0 <= c["eval"] < n_evals):
                red.append(f"{where}: eval index {c['eval']!r} is not one of the task's {n_evals} evals")
            elif keys == ["state"] and not ("expected_value" in c or "contains_value" in c):
                red.append(f"{where}: state condition needs expected_value or contains_value")
            elif keys == ["field"] and "value" not in c:
                red.append(f"{where}: field condition needs value")
            elif keys == ["url_re"]:
                try:
                    re.compile(c["url_re"])
                except re.error as e:
                    red.append(f"{where}: bad url_re: {e}")
            elif keys == ["text"] and not c.get("in"):
                warn.append(f"{where}: text {c['text']!r} without \"in\" reads all of main/body; scope it to the "
                            "panel or heading that shows it (a name also shows in lists and search results)")
        if m.get("kind") == "outcome" and not any(isinstance(c, dict) and ("eval" in c or "state" in c) for c in conds):
            red.append(f"{where}: an outcome milestone needs an eval or state condition (url/text/field prove a screen)")
    return red, warn


def firing_problems(task: dict, vectors: list[list[bool]]) -> list[str]:
    """RED strings from a golden walk: vectors[0] = start page, vectors[k] = after golden step k."""
    tid, ms, out = task["id"], task.get("milestones") or [], []
    if not ms or not vectors:
        return out
    end, mk, got = len(vectors) - 1, marks(task), reached(vectors)
    for k, m in enumerate(ms):
        where, want = f"{tid} milestone {k + 1} {m['name']!r}", mk.get(m["name"])
        if want is None or want > end:
            continue  # schema_problems or the failed walk reports it
        if m.get("kind") == "outcome" and vectors[0][k]:
            out.append(f"{where}: holds on the start page (the reset state already has this outcome)")
        if got[k] is None:
            out.append(f"{where}: never holds on the golden walk (it should after step {want})")
        elif got[k] < want:
            out.append(f"{where}: holds at step {got[k]}, before its last golden step {want}: make done_when need "
                       "this milestone's own work")
        elif got[k] > want:
            out.append(f"{where}: holds only at step {got[k]}, not after its last golden step {want} (move the mark, "
                       "or the condition reads something that appears later)")
        if m.get("kind") == "outcome" and got[k] is not None:
            lost = [j for j in range(want, end + 1) if not vectors[j][k]]
            if lost:
                out.append(f"{where}: outcome stops holding at step {lost[0]} (an undone outcome is not one)")
    return out


# ---------------------------------------------------------------- recorded time
def load_trace(root: Path, video: str) -> list[dict]:
    if video.endswith(".draft"):
        raise BenchError(f"{video}: anchor milestones in the reviewed trace, not a .draft trace")
    p = root / "clone" / "trace" / f"{video}.jsonl"
    if not p.exists():
        raise BenchError(f"trace clone/trace/{video}.jsonl not found")
    return [json.loads(ln) for ln in p.read_text().splitlines() if ln.strip()]


def recorded_times(root: Path, task: dict, traces: dict | None = None) -> dict:
    """{"video", "segments": [s|None], "total_s", "problems": [...], "inferred": [k...]} from milestone anchors."""
    traces = {} if traces is None else traces
    ms = task.get("milestones") or []
    anchors = [m.get("trace") if isinstance(m.get("trace"), dict) else None for m in ms]
    res = {"video": None, "segments": [None] * len(ms), "total_s": None, "problems": [], "inferred": []}
    vids = {a.get("video") for a in anchors if a}
    if not vids:
        return res
    tid = task["id"]
    if len(vids) > 1 or None in vids:
        res["problems"].append(f"{tid}: milestone trace anchors must all name one video, got {sorted(map(str, vids))}")
        return res
    video = res["video"] = vids.pop()
    try:
        if video not in traces:
            traces[video] = load_trace(root, video)
    except BenchError as e:
        res["problems"].append(f"{tid}: {e}")
        return res
    lines = traces[video]
    ts = [float(ln["t"]) for ln in lines]
    frames = {ln.get("frame"): i for i, ln in enumerate(lines)}
    ends, last = [], None
    for k, a in enumerate(anchors, 1):
        if not a:
            ends.append(None)
            continue
        idx = frames.get(a.get("frame"))
        if idx is None:
            res["problems"].append(f"{tid} milestone {k}: frame {a.get('frame')!r} is not a line of {video}")
            ends.append(None)
            continue
        if lines[idx].get("source") == "inferred":
            res["inferred"].append(k)
        e = ts[idx + 1] if idx + 1 < len(ts) else ts[idx]
        if last is not None and e <= last:
            res["problems"].append(f"{tid} milestone {k}: anchor {a.get('frame')} is not after the previous anchor")
        last = e
        ends.append(e)
    start = ts[0] if ts else 0.0
    for k, e in enumerate(ends):
        prev = start if k == 0 else ends[k - 1]
        if e is not None and prev is not None:
            res["segments"][k] = round(e - prev, 2)
    if ends and all(e is not None for e in ends):
        res["total_s"] = round(ends[-1] - start, 2)
    return res


# ---------------------------------------------------------------- episodes
def episode_summary(task: dict, traj: dict, rec: dict | None = None) -> dict:
    """One episode: per milestone reached step / held at end; totals the report aggregates."""
    ms, rec = task.get("milestones") or [], rec or {}
    mrec = traj.get("milestones") or {}
    vecs = mrec.get("vectors") or []
    got = reached(vecs) if vecs else [None] * len(ms)
    end = vecs[-1] if vecs else [False] * len(ms)
    stamps = mrec.get("t") or []
    rows, prev = [], 0
    for k, m in enumerate(ms):
        st = got[k]
        rows.append({"name": m["name"], "kind": m.get("kind"), "reached_step": st,
                     "steps": (st - prev) if st is not None else None,
                     "reached_s": stamps[st] if st is not None and st < len(stamps) else None,
                     "held_at_end": bool(end[k]) if k < len(end) else False,
                     "recorded_s": (rec.get("segments") or [None] * len(ms))[k]})
        if st is not None:
            prev = st
    outs = [r for r in rows if r["kind"] == "outcome"]
    acts = [s for s in traj.get("steps") or [] if (s.get("action") or {}).get("type") != "done"]
    return {"task": task["id"], "model": traj.get("model"), "arm": traj.get("arm"), "rep": traj.get("rep"),
            "score": traj.get("score"), "stop": traj.get("stop_reason"), "solved": traj.get("score") == 1.0,
            "stale": mrec.get("hash") not in (None, ms_hash(task)),
            "outcomes": len(outs), "outcomes_held": sum(r["held_at_end"] for r in outs),
            "first_missed": next((r["name"] for r in rows if r["reached_step"] is None), None),
            "agent_steps": len(acts), "golden_actions": agent_actions(task.get("golden") or []),
            "model_s": traj.get("model_s"), "cost_usd": (traj.get("usage") or {}).get("cost_usd"),
            "recorded_total_s": rec.get("total_s"), "rows": rows}


def _fmt_s(x) -> str:
    if x is None:
        return "--"
    return f"{x:.0f} s" if x < 90 else f"{int(x // 60)} m {int(x % 60):02d} s"


def render(s: dict, label: str) -> list[str]:
    score = "n/a" if s["score"] is None else f"{s['score']:.2f}"
    out = [f"{s['task']}  {s['model']} [{s['arm']}] rep {s['rep']}  score {score}  stop {s['stop']}  outcomes held "
           f"{s['outcomes_held']}/{s['outcomes']}" + (f"  first missed: {s['first_missed']!r}" if s["first_missed"]
                                                       else "") + ("  [STALE: milestones edited since]" if s["stale"]
                                                                  else ""),
           f"  {'milestone':<42} {'kind':<7} {label + ' time':>11} {'reached':>8} {'steps':>6} {'at end':>7}"]
    for r in s["rows"]:
        out.append(f"  {r['name'][:42]:<42} {r['kind']:<7} {_fmt_s(r['recorded_s']):>11} "
                   f"{('missed' if r['reached_step'] is None else 'step ' + str(r['reached_step'])):>8} "
                   f"{('--' if r['steps'] is None else r['steps']):>6} {('yes' if r['held_at_end'] else 'no'):>7}")
    ratio = f"{s['agent_steps'] / s['golden_actions']:.2f}x" if s["golden_actions"] else "n/a"
    out.append(f"  agent actions {s['agent_steps']} vs golden {s['golden_actions']} ({ratio}); model time "
               f"{_fmt_s(s['model_s'])}; {label} recording {_fmt_s(s['recorded_total_s'])} (descriptive, not a ratio)")
    return out


def _q(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    if len(xs) < 4:
        return [statistics.median(xs)] * 3 if len(xs) == 1 else [xs[0], statistics.median(xs), xs[-1]]
    q = statistics.quantiles(xs, n=4)
    return [q[0], q[1], q[2]]


def totals(summs: list[dict]) -> list[dict]:
    """Per model x arm. Never pooled: solved with failed, path with outcome, censored (max_steps) with finished."""
    by: dict[tuple, list[dict]] = {}
    for s in summs:
        by.setdefault((s["model"], s["arm"]), []).append(s)
    rows = []
    for (model, arm), ss in sorted(by.items(), key=lambda kv: str(kv[0])):
        solved = [s for s in ss if s["solved"]]
        failed = [s for s in ss if not s["solved"]]
        miss: dict[str, int] = {}
        for s in failed:
            if s["first_missed"]:
                miss[f"{s['task']}: {s['first_missed']}"] = miss.get(f"{s['task']}: {s['first_missed']}", 0) + 1
        rows.append({
            "model": model, "arm": arm, "episodes": len(ss), "solved": len(solved),
            "failed_outcomes_held": (round(statistics.mean(s["outcomes_held"] / s["outcomes"] for s in failed
                                                           if s["outcomes"]), 3)
                                     if any(s["outcomes"] for s in failed) else None),
            "first_missed": sorted(miss.items(), key=lambda kv: -kv[1])[:10],
            "solved_step_ratio_iqr": _q([s["agent_steps"] / s["golden_actions"] for s in solved if s["golden_actions"]]),
            "censored": sum(s["stop"] == "max_steps" for s in ss),
            "model_s_median": _q([s["model_s"] for s in ss]),
            "cost_usd_median": _q([s["cost_usd"] for s in ss]),
            "stale": sum(s["stale"] for s in ss)})
    return rows


def _label(cfg: dict) -> str:
    return {"script": "scripted", "human": "human"}.get(cfg.get("recordings_by", "demonstrator"), "demo")


# ---------------------------------------------------------------- CLI
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").add_argument("--task", nargs="+")
    p = sub.add_parser("report")
    p.add_argument("run_dirs", nargs="*", type=Path)
    p.add_argument("--runs", type=Path, help="every run dir under this folder (default clone/runs if no RUN_DIR)")
    a = ap.parse_args()
    try:
        root = find_root()
        cfg = load_config(root)
        tasks = {t["id"]: t for t in load_tasks(root, getattr(a, "task", None))}
    except BenchError as e:
        die(str(e))
    log, red, label, traces = Log(root, f"milestones_{a.cmd}"), [], _label(cfg), {}
    if a.cmd == "check":
        warns, out = [], {}
        if _git(root, "ls-files", "--", "clone/config.json"):  # it reads the tree: validation_report needs HEAD
            dirty = bool(_git(root, "status", "--porcelain", "--untracked-files=no", "--", "."))
            log(f"build: {_git(root, 'rev-parse', 'HEAD')[:12]} (the tree)"
                + (" (uncommitted changes: commit before citing this log)" if dirty else ""))
        for t in tasks.values():
            r, w = schema_problems(t, cfg)
            red, warns = red + r, warns + w
            if not t.get("milestones"):
                log(f"{t['id']}: no milestones")
                continue
            rec = recorded_times(root, t, traces)
            red += rec["problems"]
            warns += [f"{t['id']} milestone {k}: anchored on a trace line marked source: inferred" for k in rec["inferred"]]
            out[t["id"]] = {"video": rec["video"], "total_s": rec["total_s"],
                            "milestones": [{"name": m["name"], "kind": m.get("kind"), "recorded_s": s}
                                           for m, s in zip(t["milestones"], rec["segments"])]}
            log(f"{t['id']}: {len(t['milestones'])} milestone(s) "
                f"({sum(m.get('kind') == 'outcome' for m in t['milestones'])} outcome); {label} recording "
                + (f"{_fmt_s(rec['total_s'])} in {rec['video']}" if rec["video"] else "not anchored"))
        for w in warns:
            log(f"WARN {w}")
        p = root / "clone" / "evidence" / "recorded_times.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"label": label, "tasks": out}, indent=1))
        n = sum(bool(t.get("milestones")) for t in tasks.values())
        return log.finish(red, f"{n}/{len(tasks)} task(s) with milestones; schema and recording anchors valid"
                               + (f"; {len(warns)} WARN" if warns else ""))
    dirs = list(a.run_dirs)
    if a.runs or not dirs:
        base = a.runs or root / "clone" / "runs"
        dirs += sorted(p.parent for p in base.glob("*/trajectory.json"))
    summs = []
    for d in dirs:
        try:
            traj = json.loads((d / "trajectory.json").read_text())
        except (OSError, ValueError) as e:
            red.append(f"{d}: unreadable trajectory ({e})")
            continue
        t = tasks.get(traj.get("task"))
        if not t or not t.get("milestones"):
            log(f"skip {d.name}: task {traj.get('task')!r} has no milestones")
            continue
        if not (traj.get("milestones") or {}).get("vectors"):
            log(f"skip {d.name}: trajectory has no milestone record (run_episode.py before 0.6)")
            continue
        s = episode_summary(t, traj, recorded_times(root, t, traces))
        summs.append(s)
        for ln in render(s, label):
            log(ln)
        log()
    tot = totals(summs)
    f3 = lambda q, fmt: "n/a" if q is None else f"{fmt(q[1])} (IQR {fmt(q[0])}-{fmt(q[2])})"  # noqa: E731
    for r in tot:
        held = "n/a" if r["failed_outcomes_held"] is None else f"{100 * r['failed_outcomes_held']:.0f}%"
        log(f"TOTAL {r['model']} [{r['arm']}]: solved {r['solved']}/{r['episodes']}; failed episodes hold {held} of "
            f"their outcome milestones at the end; solved episodes use {f3(r['solved_step_ratio_iqr'], '{:.2f}x'.format)}"
            f" the golden actions; {r['censored']} hit max_steps; model time {f3(r['model_s_median'], _fmt_s)}; cost "
            f"{f3(r['cost_usd_median'], '${:.3f}'.format)}" + (f"; {r['stale']} STALE" if r["stale"] else ""))
        for k, v in r["first_missed"]:
            log(f"  first missed x{v}: {k}")
    p = root / "clone" / "evidence" / "milestone_report.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"label": label, "episodes": summs, "totals": tot}, indent=1))
    return log.finish(red, f"{len(summs)} episode(s) summarised -> {p.relative_to(root)}")


if __name__ == "__main__":
    sys.exit(main())
