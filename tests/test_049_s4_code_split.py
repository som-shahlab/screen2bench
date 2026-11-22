"""The scoreboard tells a type with no code from one that is coded but not yet rendering or reached, with the
reason for each; the first-pass ranking itself is unchanged."""
import json
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path[:0] = [str(PLUGIN / "skills" / "clone-from-videos" / "scripts"), str(PLUGIN / "hooks")]
import look_guard  # noqa: E402
import opening  # noqa: E402
import scoreboard  # noqa: E402


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "p"
    (root / "app" / "screens").mkdir(parents=True)
    (root / "clone" / "private" / "brief").mkdir(parents=True)
    (root / "clone" / "trace").mkdir(parents=True)
    (root / "clone" / "evidence").mkdir(parents=True)
    (root / "clone" / "private" / "brief.md").write_text(
        "- T01 · workflow · list\n- T02 · workflow · detail\n- T03 · secondary · history\n")
    for t, sid in (("T01", "s001"), ("T02", "s002"), ("T03", "s003")):
        (root / "clone" / "private" / "brief" / f"{t}.md").write_text(f"### {sid} screen\n")
    (root / "clone" / "trace" / "screens.md").write_text("s001 | / | list\ns002 | /records/R1 | detail\n"
                                                        "s003 | /records/:id/history | history\n")
    # T02 and T03 are registered in the app; T01 has no code at all
    (root / "app" / "screens" / "detail.js").write_text("// T02\nexport function detail() { return 'Detail'; }\n")
    (root / "app" / "screens" / "history.js").write_text("// T03\nexport function history() { return 'H'; }\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", "add", "-A"],
                   check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm",
                    "x"], check=True)
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    (root / "clone" / "evidence" / f"built-{head}.json").write_text(json.dumps({"head": head, "types": {
        "T01": {"built": False, "share": 0.0}, "T02": {"built": False, "share": 0.0},
        "T03": {"built": False, "share": 0.0}}}))
    return root


def test_no_code_and_coded_not_reached_are_two_lines_with_their_reasons(tmp_path, monkeypatch):
    root = _project(tmp_path)
    monkeypatch.setattr(opening, "first_pass_open", lambda r: False)
    monkeypatch.setattr(opening, "unbuilt_types", lambda r: ["T01", "T02", "T03"])
    monkeypatch.setattr(opening, "unread_key_frames", lambda r: {})
    monkeypatch.setattr(look_guard, "brief_types", lambda r: {"T01": True, "T02": True, "T03": False})
    fp = scoreboard.first_pass(root)
    assert fp["types"] == ["T01", "T02", "T03"]          # the ranking reads the same list as before
    ranked = scoreboard._ranked({"rows": [], "flows": [], "n_tasks": 0, "first_pass": fp})
    assert ranked[0][0] == "first" and ranked[0][3] == -3.0
    line = ranked[0][4]
    assert "still have no code" not in line
    assert "no code: T01 (" in line
    assert "coded, not yet rendering or reached: T02 (not reached), T03 (route has :param)" in line
