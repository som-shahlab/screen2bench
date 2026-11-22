"""A scoreboard the main session already saw is one line ("unchanged ... Next: ..."), not the full board again.
The full board comes the first time, whenever a line on it changed, after any SessionStart (startup, resume, compact,
clear) and when the last full one is over 15 minutes old. Hold and refusal texts are never shortened."""
import json
import subprocess
import sys
import time
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1] / "bench-clone" / "hooks"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_hold  # noqa: E402
import holds  # noqa: E402
import post_tool  # noqa: E402
import session_context  # noqa: E402
from test_build_hold import SCORE, commit, drafted, root, stop  # noqa: E402,F401  (root is the solo-build fixture)

UNCHANGED = "bench-clone: scoreboard unchanged since the last one ("


def test_two_identical_consecutive_stops_print_the_one_line_form_with_the_next_line(root):
    first = build_hold.gap_stop(root)
    assert "Scoreboard (HEAD " in first and UNCHANGED not in first
    commit(root, "nothing on the board changes")   # a new HEAD re-arms the stop; only the HEAD sha differs
    second = build_hold.gap_stop(root)
    assert second.startswith(SCORE) and "Scoreboard (HEAD " not in second
    line = next(ln for ln in second.splitlines() if ln.startswith(UNCHANGED))
    assert "min ago). Next: s001 (T01) is not built" in line
    assert "nothing is refused" in second and holds.NO_USER in second   # the stop text around the board stays


def test_a_changed_board_prints_in_full(root):
    build_hold.gap_stop(root)
    (root / "clone" / "tasks").mkdir(parents=True)   # a task for the workflow changes the board's lines
    (root / "clone" / "tasks" / "one.json").write_text(json.dumps({"goal": "g", "golden": [], "evals": [],
                                                                    "workflow": "wf-one"}))
    commit(root)
    again = build_hold.gap_stop(root)
    assert "Scoreboard (HEAD " in again and UNCHANGED not in again


def _session_start(root, source):
    proc = subprocess.run([sys.executable, str(HOOKS / "session_context.py")], input=json.dumps(
        {"source": source, "cwd": str(root), "session_id": "s", "transcript_path": ""}), capture_output=True, text=True,
        timeout=60)
    assert proc.returncode == 0, proc.stderr


def test_after_a_compaction_or_resume_the_next_board_is_full(root):
    for source in ("compact", "resume"):
        build_hold.gap_stop(root)
        _session_start(root, source)
        commit(root)
        assert holds.get(root, holds.BOARD_KEY) is None   # the record is cleared
        out = build_hold.gap_stop(root)
        assert "Scoreboard (HEAD " in out and UNCHANGED not in out, source


def test_after_fifteen_minutes_the_board_is_full(root, monkeypatch):
    build_hold.gap_stop(root)
    real = time.time
    monkeypatch.setattr(holds.time, "time", lambda: real() + holds.BOARD_FULL_S + 60)
    commit(root)
    out = build_hold.gap_stop(root)
    assert "Scoreboard (HEAD " in out and UNCHANGED not in out


def test_the_commit_board_says_unchanged_and_a_short_board_after_a_full_stop_board_too(root):
    (root / "app").mkdir()
    (root / "app" / "a.js").write_text("// T01\n")
    commit(root)
    assert post_tool.commit_board(root, {"tool_name": "Bash"}) == ""    # the first HEAD is only recorded
    build_hold.gap_stop(root)   # the 25-line board at a stop
    (root / "app" / "a.js").write_text("// T01 edited\n")
    commit(root)
    out = post_tool.commit_board(root, {"tool_name": "Bash"})   # its 10 lines were all on that board
    assert out.startswith("bench-clone: the scoreboard after this commit") and UNCHANGED in out
    assert "Scoreboard (HEAD " not in out and "min ago). Next: 1 screen(s) have code" in out


def test_a_holds_refusal_text_is_never_shortened(root):
    drafted(root)
    (root / "app").mkdir()
    (root / "app" / "b.js").write_text("// zentrova\n")
    commit(root)
    first = stop(root)
    build_hold.gap_stop(root)   # a full board on record
    second = stop(root)
    assert "app/b.js:1" in first and first == second and UNCHANGED not in second
