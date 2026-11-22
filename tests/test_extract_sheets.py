"""extract_frames.contact_sheets: the recording in time order on 4x3 sheets 1560 px wide, 12 frames per
recorded minute, with no stale sheet left from an earlier, longer run."""
import importlib.util
from pathlib import Path

from PIL import Image
import pytest

P = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "trace-recordings" / "scripts" / "extract_frames.py"
spec = importlib.util.spec_from_file_location("xf30", P)
X = importlib.util.module_from_spec(spec)
spec.loader.exec_module(X)


@pytest.mark.parametrize("frames,step,sheets", [
    (100, 2.0, 4),    # 198 s -> 4 minutes (ceil) -> 48 frames -> 4 sheets
    (150, 2.0, 5),    # 298 s -> 5 minutes (PA's longest) -> 60 frames -> 5 sheets
    (20, 2.0, 1),     # 38 s, under a minute -> 12 frames -> 1 sheet
])
def test_long_recording_is_thinned_to_readable_4x3_sheets(tmp_path, frames, step, sheets):
    index = []
    for k in range(frames):
        Image.new("RGB", (1280, 720), (k % 256, 0, 0)).save(tmp_path / f"f{k:03d}.jpg")
        index.append({"frame": f"f{k:03d}", "t": k * step})
    (tmp_path / "sheet_13.jpg").write_bytes(b"stale")
    n = X.contact_sheets(tmp_path, index)
    assert n == sheets
    assert sorted(p.name for p in tmp_path.glob("sheet_*.jpg")) == sorted(f"sheet_{k}.jpg" for k in range(1, n + 1))
    assert Image.open(tmp_path / "sheet_1.jpg").width == 4 * 390
