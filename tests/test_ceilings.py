"""ceilings.py writes clone/private/ceilings.json at prep from the
recording alone: per screen, how alike two recorded key frames are (compare_sheet's own look instrument, pairs from two
recordings first) and how much of the screen's recorded interface text one key frame's OCR shows. scoreboard.py turns
them into targets; quick_prepare's step 8 writes the file and never fails prep over it."""
import json
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

SCRIPTS = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import ceilings  # noqa: E402
import compare_sheet  # noqa: E402
import quick_prepare  # noqa: E402
import scoreboard  # noqa: E402

UI = ["Patient List", "Save Draft", "Submit Request", "Cancel Order", "Search Records", "Print Summary"]


def _frame(p: Path, sidebar: bool, rows: int = 12) -> None:
    im = Image.new("RGB", (1280, 720), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 1279, 59], fill=(37, 37, 37))
    if sidebar:
        d.rectangle([0, 60, 249, 719], fill=(220, 224, 230))
    for k in range(rows):
        d.text((300, 90 + 40 * k), "Row label text", fill="black")
    p.parent.mkdir(parents=True, exist_ok=True)
    im.save(p, quality=95)


@pytest.fixture
def proj(tmp_path):
    r = tmp_path / "ws"
    priv = r / "clone" / "private"
    (priv / "brief").mkdir(parents=True)
    (priv / "brief.md").write_text("# Brief\n")
    (priv / "brief" / "T01.md").write_text("# T01\n\n### s001 · workflow · T01 · x · key frames V1/a, V1/b, V2/c\n\n"
                                           "### s002 · secondary · T01 · x · key frames V1/d\n")
    fr = r / "clone" / "frames"
    _frame(fr / "V1" / "a.jpg", True)
    _frame(fr / "V1" / "b.jpg", True, rows=11)
    _frame(fr / "V2" / "c.jpg", False)
    _frame(fr / "V1" / "d.jpg", True)
    (fr / "V1" / "ocr.json").write_text(json.dumps({"frames": {"a": "Patient List\nSave Draft\nSubmit Request",
                                                               "b": "Patient List", "d": "Cancel Order"}}))
    (fr / "V2" / "ocr.json").write_text(json.dumps({"c": "Patient List | Save Draft | Submit Request | Cancel Order "
                                                         "| Search Records"}))
    for sid in ("s001", "s002"):
        (priv / "packets" / sid).mkdir(parents=True)
        (priv / "packets" / sid / "packet.json").write_text(
            json.dumps({"checklist": [{"kind": "ui", "text": t} for t in UI]}))
    return r


def test_ceilings_come_from_pairs_of_recorded_frames_and_one_frames_ocr(proj):
    d = ceilings.write(proj)
    assert d == json.loads((proj / "clone" / "private" / "ceilings.json").read_text())
    s1 = d["s001"]
    assert s1["frames"] == 3 and s1["pairs"] == 2   # the two cross-recording pairs (a-c, b-c), not a-b
    fr = proj / "clone" / "frames"
    want = sorted([compare_sheet.similarity(fr / "V1" / "a.jpg", fr / "V2" / "c.jpg")["look"],
                   compare_sheet.similarity(fr / "V1" / "b.jpg", fr / "V2" / "c.jpg")["look"]])
    assert s1["look"] == pytest.approx(sum(want) / 2, abs=1e-3)
    assert s1["text"] == pytest.approx(5 / 6, abs=1e-3)   # the best key frame (c) shows 5 of the 6 strings
    assert d["s002"] == {"frames": 1, "pairs": 0, "text": pytest.approx(1 / 6, abs=1e-3)}   # one frame: no look ceiling
    # the scoreboard turns them into targets: look clamp(0.90 x ceiling), text clamp(0.95 x ceiling); s002 the defaults
    t = scoreboard.targets(proj)
    assert t["s001"] == (pytest.approx(min(0.69, max(0.35, 0.9 * s1["look"]))),
                         pytest.approx(min(0.95, max(0.80, 0.95 * s1["text"]))))
    assert t["s002"] == (scoreboard.LOOK_TARGET, 0.80)        # the look default; text clamped up to 0.80


def test_ceilings_json_holds_ids_and_numbers_only(proj):
    raw = (proj / "clone" / "private" / "ceilings.json").read_text() if ceilings.write(proj) else ""
    assert not any(t.lower() in raw.lower() for t in UI + ["V1", "V2", "Row label"])
    assert set(json.loads(raw)) == {"s001", "s002"}


def test_quick_prepare_step_8_writes_the_ceilings_and_a_failure_never_fails_prep(proj):
    line = quick_prepare.write_ceilings(proj)
    assert line.startswith("ceilings: 2 screens -> clone/private/ceilings.json")
    assert (proj / "clone" / "private" / "ceilings.json").is_file()
    src = (SCRIPTS / "quick_prepare.py").read_text()
    assert "print(write_ceilings(root, py))" in src.split("def main", 1)[1]   # main runs it, after the brief
    p = proj / "clone" / "private" / "ceilings.json"
    p.rename(proj / "moved-ceilings.json")
    p.mkdir()                                      # unwritable: ceilings.py exits non-zero
    line = quick_prepare.write_ceilings(proj)
    assert line.startswith("ceilings: not written (exit ") and "the default targets apply" in line
