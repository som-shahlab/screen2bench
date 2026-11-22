"""quick_prepare folds only commits intake itself made (its exact commit message), never a
commit of the user's whose subject merely starts with "intake"."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import intake  # noqa: E402
import quick_prepare  # noqa: E402


def test_a_users_commit_whose_subject_starts_with_intake_is_not_folded(tmp_path, monkeypatch):
    root = tmp_path / "p"
    (root / "clone").mkdir(parents=True)
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for k, msg in enumerate(("intake form screen", intake.COMMIT_MSG)):
        (root / "clone" / "config.json").write_text(json.dumps({"clock": f"2026-02-1{k}T09:00:00Z"}))
        subprocess.run([*git, "add", "clone/config.json"], check=True)
        subprocess.run([*git, "commit", "-q", "--no-verify", "-m", msg], check=True)
    real = quick_prepare.run
    monkeypatch.setattr(quick_prepare, "run", lambda step, cmd, r, log=None: "" if step == "scrub config"
                        else real(step, cmd, r, log))
    quick_prepare.fold_intake_config(root, sys.executable, root / "clone" / "private")
    out = lambda *a: subprocess.run([*git, *a], capture_output=True, text=True).stdout.strip()  # noqa: E731
    assert out("log", "--format=%s") == f"{intake.COMMIT_MSG}\nintake form screen"  # old: folded into one
