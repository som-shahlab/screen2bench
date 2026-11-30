"""Port replay findings and replay-server cleanup around check_tasks. A proven port's replay findings about
its own evals are WARN (it keeps them as given); a replay server this process started is stopped when the check is
killed."""
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "validate-benchmark" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import check_tasks as ct  # noqa: E402


def _row(check, task, verdict="RED"):
    return {"check": check, "verdict": verdict, "task": task, "msg": "m"}


@pytest.mark.parametrize("check,ported,want", [
    ("V8", True, "WARN"), ("V4", True, "WARN"), ("V4c", True, "WARN"), ("V5", True, "WARN"), ("V3", True, "WARN"),
    ("V7", True, "WARN"),
    ("V2", True, "RED"), ("V10", True, "RED"), ("V11", True, "RED"), ("V16", True, "RED"),   # about the app: stay RED
    ("V8", False, "RED"),                                                                     # a declared, unproven port
])
def test_a_proven_ports_eval_findings_are_warn(monkeypatch, check, ported, want):
    monkeypatch.setattr(ct, "task_modes", lambda root, cfg, fit: {"p": (ported, "x")})
    out = ct.port_lenient(Path("."), {}, [{"id": "p"}], [_row(check, "p"), _row(check, "other")])
    assert out[0]["verdict"] == want and out[1]["verdict"] == "RED"
    assert out[0]["msg"].endswith("(proven port: its evals stay as given)") == (want == "WARN")


def test_no_task_source_means_no_port(monkeypatch):
    def boom(*a):
        raise ValueError("no source")
    monkeypatch.setattr(ct, "task_modes", boom)
    assert ct.port_lenient(Path("."), {}, [{"id": "p"}], [_row("V8", "p")])[0]["verdict"] == "RED"


def test_sigterm_stops_the_replay_servers_this_process_started(tmp_path):
    pidfile = tmp_path / "child.pid"
    code = textwrap.dedent(f"""
        import subprocess, sys, time
        sys.path.insert(0, {str(SCRIPTS)!r})
        import walk_golden as wg
        wg.stop_on_signal()
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        wg._LIVE.append(p)
        open({str(pidfile)!r}, "w").write(str(p.pid))
        time.sleep(120)
    """)
    proc = subprocess.Popen([sys.executable, "-c", code], stderr=subprocess.PIPE, text=True)
    t0 = time.monotonic()
    while not pidfile.exists() or not pidfile.read_text():
        assert time.monotonic() - t0 < 30, "child never started its server"
        time.sleep(0.05)
    child = int(pidfile.read_text())
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=20) == 143
    assert "replay servers stopped" in proc.stderr.read()
    t0 = time.monotonic()
    while True:   # the server is our grandchild: once stopped and reaped by its parent, the pid is gone
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        assert time.monotonic() - t0 < 10, "the replay server outlived the killed check"
        time.sleep(0.05)
