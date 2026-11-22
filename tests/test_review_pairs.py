"""review_pairs.py: full-size recording | clone pairs per screen type for the fresh-context fidelity review."""
import json
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import review_pairs  # noqa: E402

N_TYPES = 7


def page(path: Path, rows: int, dialog: bool = False) -> None:
    im = Image.new("RGB", (1280, 720), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 1280, 60], fill=(20, 60, 120))
    for k in range(rows):
        d.rectangle([40, 100 + 40 * k, 1240, 120 + 40 * k], fill=(200, 200, 200))
    if dialog:
        d.rectangle([0, 0, 1280, 720], fill=(60, 60, 60))
        d.rectangle([400, 200, 880, 520], fill=(250, 250, 250))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)


def make(root: Path) -> None:
    """T01 has a typical frame, a loading frame identical to the clone's render, a dialog state, and a second screen
    (the same page for another record); T02-T07 one frame each. The renders already exist and no app file is newer."""
    frames, ocr, index = root / "clone" / "frames" / "v1", {}, {}
    screens_md, packets = ["id | route | description", "--- | --- | ---"], root / "clone" / "private" / "packets"
    for t in range(1, N_TYPES + 1):
        sid, typ = f"s{t:03d}", f"T{t:02d}"
        kf = [f"v1/a{t}"]
        page(frames / f"a{t}.jpg", rows=4 if t == 1 else 8 - t % 3)
        ocr[f"a{t}"] = "Worklist  Inbox  Orders\nPatients  Schedule  Reports"
        index[f"v1/a{t}"] = {"screen": sid, "state": f"{sid}.1"}
        states = []
        ids = [sid]
        if t == 1:
            page(frames / "L1.jpg", rows=3)
            ocr["L1"] = "Loading..."
            index["v1/L1"] = {"screen": sid, "state": "s001.1"}
            page(frames / "d1.jpg", rows=8, dialog=True)
            ocr["d1"] = "Worklist  Inbox  Orders\nConfirm  Cancel  Save  Close"
            index["v1/d1"] = {"screen": sid, "state": "s001.2"}
            kf.append("v1/L1")
            states = [{"id": "s001.1", "key_frame": "clone/frames/v1/a1.jpg"},
                      {"id": "s001.2", "key_frame": "clone/frames/v1/d1.jpg"}]
            page(frames / "b8.jpg", rows=12)
            ocr["b8"] = "Worklist  Inbox  Orders\nPatients  Schedule"
            index["v1/b8"] = {"screen": "s008", "state": "s008.1"}
            (packets / "s008").mkdir(parents=True)
            (packets / "s008" / "packet.json").write_text(json.dumps({"id": "s008", "key_frames": [
                {"frame": "v1/b8", "path": "clone/frames/v1/b8.jpg", "why": "typical"}], "states": []}))
            ids.append("s008")
        (packets / sid).mkdir(parents=True)
        (packets / sid / "packet.json").write_text(json.dumps({"id": sid, "key_frames": [
            {"frame": f, "path": f"clone/frames/{f}.jpg", "why": "typical"} for f in kf], "states": states}))
        brief = root / "clone" / "private" / "brief" / f"{typ}.md"
        brief.parent.mkdir(parents=True, exist_ok=True)
        brief.write_text(f"# {typ}\n" + "".join(f"### {s} · {'workflow' if t <= 2 else 'secondary'} · {typ} · tile · "
                                                 f"key frames v1/a{t}\nWorklist · Inbox\n" for s in ids))
        screens_md.append(f"{sid} | /p/{t} | screen {t}")
        page(root / "clone" / "private" / "compare" / f"clone_{sid}.png", rows=3 if t == 1 else 8 - t % 3)
    (frames / "ocr.json").write_text(json.dumps({"frames": ocr}))
    (packets / "index.json").write_text(json.dumps({"frames": index}))
    (root / "clone" / "trace").mkdir(parents=True)
    (root / "clone" / "trace" / "screens.md").write_text("\n".join(screens_md) + "\n")


@pytest.fixture
def proj(tmp_path, monkeypatch):
    make(tmp_path)
    calls = []

    def fake_render(root, items, port):
        calls.append(items)
        for sid, _ in items:
            page(root / "clone" / "private" / "compare" / f"clone_{sid}.png", rows=5)
        return {}
    monkeypatch.setattr(review_pairs, "render", fake_render)
    return tmp_path, calls


def test_writes_full_size_pairs_skips_loading_frames_and_balances_groups(proj, capsys):
    root, calls = proj
    assert review_pairs.main([str(root)]) == 0
    assert calls == [], "renders newer than every app file are reused, not re-rendered"
    rev = root / "clone" / "private" / "review"
    for t in range(1, N_TYPES + 1):
        assert Image.open(rev / f"T{t:02d}_recording.jpg").size == (1280, 720)
        assert Image.open(rev / f"T{t:02d}_clone.png").size == (1280, 720)
    # the loading frame is pixel-identical to T01's render; the typical frame wins, not the dialog state
    assert (rev / "T01_recording.jpg").read_bytes() == (root / "clone" / "frames" / "v1" / "a1.jpg").read_bytes()
    idx = (rev / "index.md").read_text()
    t01 = next(ln for ln in idx.splitlines() if ln.startswith("- T01 "))
    assert "(v1/a1)" in t01 and "1 blank or loading frame(s) skipped" in t01
    sizes = [sum(1 for ln in block.splitlines() if ln.startswith("- T")) for block in idx.split("## Group ")[1:]]
    assert 2 <= len(sizes) <= 4 and sum(sizes) == N_TYPES and max(sizes) - min(sizes) <= 1, sizes
    assert f"{N_TYPES}/{N_TYPES} screen types paired in {len(sizes)} groups" in capsys.readouterr().out


@pytest.mark.parametrize("loading_rule", [True, False])
def test_loading_frame_first_is_skipped_only_by_the_loading_rule(proj, monkeypatch, loading_rule):
    """Fire test of the blank/loading rule: with the loading frame listed first, the rule pairs the typical frame;
    without it, the loading frame is paired."""
    root, _ = proj
    orig = review_pairs.candidates
    monkeypatch.setattr(review_pairs, "candidates", lambda *a: sorted(orig(*a), key=lambda c: c["frame"] != "v1/L1"))
    if not loading_rule:
        monkeypatch.setattr(review_pairs.Frames, "loading", lambda self, c: False)
    review_pairs.main([str(root)])
    want = "a1" if loading_rule else "L1"
    assert (root / "clone" / "private" / "review" / "T01_recording.jpg").read_bytes() == \
        (root / "clone" / "frames" / "v1" / f"{want}.jpg").read_bytes()


@pytest.mark.parametrize("render_rows, dialog, want", [
    (12, False, "a1"),  # the render matches another screen's frame (s008) best: the own screen's frame is paired
    (8, True, "d1"),    # the render shows the recorded dialog: the same screen's dialog state is paired
])
def test_pairs_a_frame_of_the_same_screen(proj, render_rows, dialog, want):
    root, _ = proj
    page(root / "clone" / "private" / "compare" / "clone_s001.png", rows=render_rows, dialog=dialog)
    review_pairs.main([str(root)])
    assert (root / "clone" / "private" / "review" / "T01_recording.jpg").read_bytes() == \
        (root / "clone" / "frames" / "v1" / f"{want}.jpg").read_bytes()


def test_types_rerenders_only_the_fixed_types_and_keeps_the_index(proj):
    root, calls = proj
    review_pairs.main([str(root)])
    idx = (root / "clone" / "private" / "review" / "index.md").read_text()
    assert review_pairs.main([str(root), "--types", "T03"]) == 0
    assert calls == [[("s003", "/p/3")]]
    assert (root / "clone" / "private" / "review" / "index.md").read_text() == idx


@pytest.mark.parametrize("n", [2, 3, 5, 6, 9, 14, 29])
def test_groups_are_two_to_four_of_similar_size(n):
    groups = review_pairs.split([f"T{k:02d}" for k in range(n)], None)
    sizes = [len(g) for g in groups]
    assert 2 <= len(groups) <= 4 and sum(sizes) == n and max(sizes) - min(sizes) <= 1, sizes
