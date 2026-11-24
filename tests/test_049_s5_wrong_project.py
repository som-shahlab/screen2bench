"""S5: quick_prepare run on a folder without the recordings writes nothing and prints the right command."""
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
