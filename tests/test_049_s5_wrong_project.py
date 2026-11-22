"""quick_prepare run on a folder without the recordings writes nothing and prints the right command; every leading
intake commit is folded, not only a lone one."""
import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import quick_prepare  # noqa: E402


def _tree(d: Path) -> set[str]:
    return {str(p.relative_to(d)) for p in d.rglob("*")}


def test_a_folder_without_the_recordings_writes_nothing_and_names_the_right_command(tmp_path):
    proj = tmp_path / "myclone"
    (proj / "recordings").mkdir(parents=True)
    (proj / "recordings" / "flow1.mp4").write_bytes(b"\0" * 64)
    (proj / "request.txt").write_text("Clone the app shown in the recordings in ./recordings.\n")
    before = _tree(tmp_path)
    r = subprocess.run([sys.executable, str(SCRIPTS / "quick_prepare.py"), "myclone", "request.txt"], cwd=proj,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode != 0
    assert _tree(tmp_path) == before                       # no folder, file or repository written
    assert not (proj / ".git").exists() and not (proj / "myclone").exists()
    assert "quick_prepare.py . request.txt" in r.stdout    # the folder that holds the recordings, from cwd


def test_every_leading_intake_commit_is_folded_into_one(tmp_path, monkeypatch):
    root = tmp_path / "p"
    (root / "clone").mkdir(parents=True)
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for k in range(2):   # a stray intake, then the intake in the right folder
        (root / "clone" / "config.json").write_text(json.dumps({"clock": f"2026-02-1{k}T09:00:00Z"}))
        (root / ".gitignore").write_text(f"clone/private/\n# {k}\n")
        subprocess.run([*git, "add", ".gitignore", "clone/config.json"], check=True)
        subprocess.run([*git, "commit", "-q", "--no-verify", "-m", "intake: config and .gitignore"], check=True)
    real = quick_prepare.run
    monkeypatch.setattr(quick_prepare, "run", lambda step, cmd, r, log=None: "" if step == "scrub config"
                        else real(step, cmd, r, log))
    quick_prepare.fold_intake_config(root, sys.executable, root / "clone" / "private")
    out = lambda *a: subprocess.run([*git, *a], capture_output=True, text=True).stdout.strip()  # noqa: E731
    assert out("rev-list", "--count", "HEAD") == "1"
    assert "# 1" in out("show", "HEAD:.gitignore") and "2026-02-11" in out("show", "HEAD:clone/config.json")
    assert out("status", "--porcelain") == ""


def test_a_history_with_a_build_commit_after_intake_is_not_rewritten(tmp_path):
    root = tmp_path / "p"
    (root / "clone").mkdir(parents=True)
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for msg in ("intake: config and .gitignore", "unit:scaffold"):
        (root / "clone" / "config.json").write_text(json.dumps({"m": msg}))
        subprocess.run([*git, "add", "clone/config.json"], check=True)
        subprocess.run([*git, "commit", "-q", "--no-verify", "-m", msg], check=True)
    quick_prepare.fold_intake_config(root, sys.executable, root / "clone" / "private")
    assert subprocess.run([*git, "rev-list", "--count", "HEAD"], capture_output=True, text=True).stdout.strip() == "2"
