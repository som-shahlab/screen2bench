#!/usr/bin/env python3
"""One-line efficiency readout of a Claude Code session transcript (main thread only).

usage: session_metrics.py [transcript.jsonl] [--since 1h|30m|2d|<ISO time>] [--until <ISO time>] [--away-min 60]

With no path, reads the newest .jsonl in ~/.claude/projects/<slug of cwd>/.
  idle            % of present time the main thread sat with its turn ended, waiting for a wake (gaps > 30 s).
                  present = window span minus "away" gaps (idle gaps longer than --away-min, the user was gone).
  running agents  mean subagents working (spawn -> first report, TaskStop or end), sampled per minute of present time.
  zero-tool wakes notification/teammate wakes whose turn made no tool call.
  fg waits        foreground Bash calls the bench-clone guard would block as waits.
Stdlib only.
"""
import argparse
import datetime as dt
import importlib.util
import json
import re
import sys
from pathlib import Path

GAP_S = 30
WAKE_PREFIX = (("<task-notification", "notif"), ("Another Claude session", "peer"), ("<teammate-message", "peer"))
NOT_HUMAN = ("This session is being continued", "<local-command-stdout", "<command-")


def ts_of(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def parse_when(s: str, now: dt.datetime) -> dt.datetime:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([mhd])", s)
    if m:
        return now - dt.timedelta(seconds=float(m.group(1)) * {"m": 60, "h": 3600, "d": 86400}[m.group(2)])
    t = ts_of(s)
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def default_transcript(cwd: Path) -> Path:
    """Newest transcript of the session launched at cwd, or at the nearest parent that has one."""
    root = Path.home() / ".claude" / "projects"
    for d in (cwd, *cwd.parents):
        files = sorted((root / re.sub(r"[^A-Za-z0-9]", "-", str(d))).glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
        if files:
            return files[-1]
    sys.exit(f"session_metrics: no transcript for {cwd} or its parents in {root}")


def load_guard():
    """The plugin's guard.py decides what a foreground wait is, so the metric and the block agree."""
    try:
        p = Path(__file__).resolve().parents[3] / "hooks" / "guard.py"
        spec = importlib.util.spec_from_file_location("bc_guard", p)
        g = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(g)
        return lambda cmd: g.check(cmd) == g.WAIT_WHY
    except Exception:  # noqa: BLE001  fallback: long sleeps only
        return lambda cmd: any(int(n) > 20 for n in re.findall(r"(?:^|[;&|\n])\s*sleep\s+(\d+)\b", cmd))


def text_of(c) -> str:
    if isinstance(c, str):
        return c
    return "\n".join(b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")


def read_events(path: Path, start, end):
    """Main-thread events (time, kind, payload); kind is act | wake | notice (queued, may never wake) | tool | result."""
    ev = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("isSidechain") or not d.get("timestamp") or d.get("type") not in ("assistant", "user", "queue-operation"):
                continue
            t = ts_of(d["timestamp"])
            if (start and t < start) or (end and t > end):
                continue
            if d["type"] == "queue-operation":  # notifications absorbed mid-turn appear only here
                if d.get("operation") == "enqueue" and isinstance(d.get("content"), str):
                    ev.append((t, "notice", d["content"]))
                continue
            content = (d.get("message") or {}).get("content")
            if d["type"] == "assistant":
                ev.append((t, "act", None))
                for b in content if isinstance(content, list) else []:
                    if b.get("type") == "tool_use":
                        ev.append((t, "tool", b))
                continue
            results = [x for x in content if isinstance(x, dict) and x.get("type") == "tool_result"] \
                if isinstance(content, list) else []
            if results:
                ev.append((t, "act", None))
                ev.extend((t, "result", x) for x in results)
            else:
                s = text_of(content).strip()
                if s:
                    kind = next((k for p, k in WAKE_PREFIX if s.startswith(p)), "other")
                    if kind == "other" and not d.get("isMeta") and not s.startswith(NOT_HUMAN):
                        kind = "human"
                    ev.append((t, "wake", (kind, s)))
    ev.sort(key=lambda e: e[0])
    return ev


def away_spans(ev, away_s):
    """User away: more than away_s with no main-thread tool call, ended by a human message (the user came back)."""
    spans, last_tool = [], None
    for t, k, p in ev:
        if k == "tool":
            last_tool = t
        elif k == "wake" and p[0] == "human":
            if last_tool is not None and (t - last_tool).total_seconds() > away_s:
                spans.append((last_tool, t))
            last_tool = t
    return spans


def metrics(ev, is_wait, away_s=3600):
    if not ev:
        return None
    t0, t1 = ev[0][0], ev[-1][0]
    away = away_spans(ev, away_s)
    inside = lambda a, b: any(a < y and b > x for x, y in away)  # noqa: E731
    idle, last_act = 0.0, None
    turns = []  # [wake kind, tool calls in the turn]
    agents, by_key, fg_waits = {}, {}, 0
    for t, k, p in ev:
        if k == "act":
            last_act = t
        elif k in ("wake", "notice"):
            if k == "wake":
                kind, s = p
                if last_act is not None and (t - last_act).total_seconds() > GAP_S and not inside(last_act, t):
                    idle += (t - last_act).total_seconds()
                last_act = None
                turns.append([kind, 0])
            else:
                s = p
            for key in re.findall(r"<tool-use-id>(.*?)</tool-use-id>|<task-id>(.*?)</task-id>"
                                  r"|teammate_id=\"([^\"]+)\"|<agent-message from=\"([^\"]+)\""
                                  r"|<summary>Agent (\"[^\n]*?\") (?:finished|failed|stopped|was stopped)", s):
                a = by_key.get("".join(key))
                if a and a["end"] is None:
                    a["end"] = t
        elif k == "tool":
            if turns:
                turns[-1][1] += 1
            inp, name = p.get("input") or {}, p.get("name")
            if name == "Bash" and inp.get("run_in_background") not in (True, "true") and is_wait(inp.get("command") or ""):
                fg_waits += 1
            elif name in ("Agent", "Task"):
                a = agents[p["id"]] = {"start": t, "end": None, "bg": inp.get("run_in_background") in (True, "true")}
                by_key[p["id"]] = a
                by_key[f'"{inp.get("description", "")}"'] = a  # notifications without ids name the description
                if inp.get("name"):
                    by_key[inp["name"]] = a
            elif name == "TaskStop":
                a = by_key.get(inp.get("task_id") or inp.get("shell_id") or "")
                if a and a["end"] is None:
                    a["end"] = t
        elif k == "result" and p.get("tool_use_id") in agents:
            a = agents[p["tool_use_id"]]
            m = re.search(r"agent_?[iI]d:\s*([\w-]+)", text_of(p.get("content")))  # async agent / named teammate
            if m:
                by_key[m.group(1)] = a
            elif not a["bg"] and a["end"] is None:  # a foreground agent is done when its result arrives
                a["end"] = t
    away_total = sum((y - x).total_seconds() for x, y in away)
    present = (t1 - t0).total_seconds() - away_total
    samples = running = zero = 0
    t = t0
    while t < t1:
        if not inside(t, t):
            n = sum(1 for a in agents.values() if a["start"] <= t and (a["end"] is None or a["end"] > t))
            samples, running, zero = samples + 1, running + n, zero + (n == 0)
        t += dt.timedelta(minutes=1)
    woke = [n for kind, n in turns if kind in ("notif", "peer")]
    return {
        "from": t0, "to": t1, "present_h": present / 3600, "away_h": away_total / 3600,
        "idle_pct": 100 * idle / present if present > 0 else 0.0,
        "mean_agents": running / samples if samples else 0.0,
        "zero_agents_pct": 100 * zero / samples if samples else 0.0,
        "agents": len(agents), "zero_tool_wakes": sum(1 for n in woke if n == 0), "wakes": len(woke),
        "fg_waits": fg_waits,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("transcript", nargs="?")
    ap.add_argument("--since", help="1h, 30m, 2d, or an ISO time")
    ap.add_argument("--until", help="ISO time")
    ap.add_argument("--away-min", type=float, default=60, help="idle gaps longer than this are 'user away'")
    ap.add_argument("--json", action="store_true", help="print the numbers as JSON")
    a = ap.parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc)
    path = Path(a.transcript).expanduser() if a.transcript else default_transcript(Path.cwd())
    m = metrics(read_events(path, a.since and parse_when(a.since, now), a.until and parse_when(a.until, now)),
                load_guard(), a.away_min * 60)
    if m is None:
        print(f"session_metrics: {path.name}: no main-thread events in the window")
        return 1
    if a.json:
        print(json.dumps({k: (v.isoformat() if isinstance(v, dt.datetime) else round(v, 3) if isinstance(v, float) else v)
                          for k, v in m.items()}))
        return 0
    zt = 100 * m["zero_tool_wakes"] / m["wakes"] if m["wakes"] else 0.0
    print(f"session_metrics {path.name} {m['from']:%m-%dT%H:%MZ}..{m['to']:%m-%dT%H:%MZ}: "
          f"present {m['present_h']:.1f} h (away {m['away_h']:.1f} h) | idle {m['idle_pct']:.0f}% | "
          f"running agents mean {m['mean_agents']:.1f} (none {m['zero_agents_pct']:.0f}% of the time, {m['agents']} spawned) | "
          f"zero-tool wakes {zt:.0f}% ({m['zero_tool_wakes']}/{m['wakes']}) | foreground waits {m['fg_waits']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
