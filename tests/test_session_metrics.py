"""Tests for skills/clone-from-videos/scripts/session_metrics.py: a synthetic transcript with known numbers, and a
recorded transcript when one is present."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts" / "session_metrics.py"
# The retro transcript is private; point BENCH_CLONE_RETRO_TRANSCRIPT at it to run the regression check.
RETRO_TRANSCRIPT = Path(os.environ.get("BENCH_CLONE_RETRO_TRANSCRIPT", "/nonexistent"))


def run(*args, env=None, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True,
                          env=env, cwd=cwd, timeout=300)


def ts(hms):
    return f"2026-10-04T{hms}.000Z"


def user(t, text, meta=False):
    return {"type": "user", "timestamp": ts(t), "isMeta": meta, "message": {"role": "user", "content": text}}


def asst(t, *blocks):
    return {"type": "assistant", "timestamp": ts(t), "message": {"role": "assistant", "content": list(blocks)}}


def result(t, tid, text):
    return {"type": "user", "timestamp": ts(t),
            "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": [{"type": "text", "text": text}]}]}}


def tool(tid, name, **inp):
    return {"type": "tool_use", "id": tid, "name": name, "input": inp}


TEXT = {"type": "text", "text": "ok"}

SYNTH = [
    user("00:00:00", "start the clone"),
    asst("00:00:05", tool("A1", "Agent", description="build shell", subagent_type="bench-clone:builder",
                          run_in_background=True)),
    result("00:00:06", "A1", "Async agent launched successfully.\nagentId: aX1 (internal ID)"),
    asst("00:00:10", TEXT),                                   # turn ends; idle 10 min
    user("00:10:10", "<task-notification>\n<task-id>aX1</task-id>\n<status>completed</status>"),
    asst("00:10:15", TEXT),                                   # zero-tool wake; idle 10 min
    {"type": "user", "timestamp": ts("00:15:00"), "isSidechain": True, "message": {"content": "ignored sidechain"}},
    user("00:20:15", 'Another Claude session sent a message:\n<teammate-message teammate_id="t1">hi</teammate-message>'),
    asst("00:20:20", tool("B1", "Bash", command="sleep 60; cat x")),     # a foreground wait
    result("00:21:20", "B1", "x"),
    asst("00:21:25", tool("B2", "Bash", command="sleep 60; cat y", run_in_background=True)),  # background: not a wait
    result("00:21:26", "B2", "started"),
    asst("00:21:30", TEXT),
    user("02:00:00", "back, continue"),                     # > 60 min since the last tool call: user away
    asst("02:00:05", TEXT),
]


@pytest.fixture
def synth(tmp_path):
    p = tmp_path / "s.jsonl"
    p.write_text("\n".join(json.dumps(e) for e in SYNTH) + "\nnot json\n")
    return p


def test_synthetic_numbers(synth):
    p = run(synth, "--json")
    assert p.returncode == 0, p.stderr
    m = json.loads(p.stdout)
    present = 7205 - (7200 - 1285)                            # span 02:00:05 minus away 00:21:25 -> 02:00:00
    assert m["away_h"] == pytest.approx((7200 - 1285) / 3600, abs=1e-3)
    assert m["present_h"] == pytest.approx(present / 3600, abs=1e-3)
    assert m["idle_pct"] == pytest.approx(100 * 1200 / present, abs=0.1)
    assert (m["zero_tool_wakes"], m["wakes"]) == (1, 2)
    assert m["fg_waits"] == 1
    assert m["agents"] == 1
    # agent runs 00:00:05 -> 00:10:10: per-minute samples at 1..10 min of 23 present samples (0..21 min, 120 min)
    assert m["mean_agents"] == pytest.approx(10 / 23, abs=1e-3)


def test_one_line_output(synth):
    p = run(synth)
    assert p.returncode == 0
    lines = p.stdout.strip().splitlines()
    assert len(lines) == 1
    for key in ("idle", "running agents mean", "zero-tool wakes", "foreground waits 1"):
        assert key in lines[0]


def test_since_and_until_window(synth):
    m = json.loads(run(synth, "--since", "2026-10-04T00:10:00Z", "--until", "2026-10-04T00:22:00Z", "--json").stdout)
    assert m["agents"] == 0 and m["fg_waits"] == 1 and m["away_h"] == 0


def test_parse_when_relative_and_iso():
    import datetime as dt
    import importlib.util
    spec = importlib.util.spec_from_file_location("sm", SCRIPT)
    sm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sm)
    now = dt.datetime(2026, 10, 4, 12, 0, tzinfo=dt.timezone.utc)
    assert sm.parse_when("1h", now) == now - dt.timedelta(hours=1)
    assert sm.parse_when("30m", now) == now - dt.timedelta(minutes=30)
    assert sm.parse_when("2d", now) == now - dt.timedelta(days=2)
    assert sm.parse_when("2026-10-01T05:18Z", now) == dt.datetime(2026, 10, 1, 5, 18, tzinfo=dt.timezone.utc)
    assert sm.parse_when("2026-10-01T05:18", now).tzinfo is not None


def test_empty_window(synth):
    p = run(synth, "--since", "2030-01-01T00:00:00Z")
    assert p.returncode == 1 and "no main-thread events" in p.stdout


def test_default_transcript_is_newest_for_cwd_or_parent(synth, tmp_path):
    home = tmp_path / "home"
    work = tmp_path / "work" / "clone-x"
    (work / "sub").mkdir(parents=True)
    proj = home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(work.resolve()))
    proj.mkdir(parents=True)
    old = proj / "old.jsonl"
    old.write_text("")
    new = proj / "new.jsonl"
    new.write_text(synth.read_text())
    os.utime(old, (1, 1))
    env = {**os.environ, "HOME": str(home)}
    p = run("--json", env=env, cwd=work / "sub")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["fg_waits"] == 1
    p = run(env=env, cwd=tmp_path)
    assert p.returncode != 0 and "no transcript" in p.stderr


@pytest.mark.skipif(not RETRO_TRANSCRIPT.exists(), reason="BENCH_CLONE_RETRO_TRANSCRIPT not set")
def test_metrics_match_the_retro_transcript():
    p = run(RETRO_TRANSCRIPT, "--since", "2026-10-01T05:18Z", "--json")
    assert p.returncode == 0, p.stderr
    m = json.loads(p.stdout)
    assert abs(m["idle_pct"] - 56) <= 3                       # retro: idle 56% of 38.2 present hours
    assert abs(m["present_h"] - 38.2) <= 1.5
    assert abs(100 * m["zero_tool_wakes"] / m["wakes"] - 27) <= 3   # retro: 27% of wakes made zero tool calls
    assert 1.5 <= m["mean_agents"] <= 3.0                     # retro: 2.0 (its end rule differs, see the report)
    assert m["agents"] == 437 and m["fg_waits"] == 10
