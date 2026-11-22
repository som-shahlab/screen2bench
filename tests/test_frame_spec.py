"""frame_spec: regions by background colour, and the differences of a render from its recorded frame in px and hex."""
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import frame_spec  # noqa: E402


def page(header="#1D3C6E", header_h=46, sidebar=None, rows=12, pitch=26, text="#333333"):
    im = Image.new("RGB", (1280, 720), "#FFFFFF")
    d = ImageDraw.Draw(im)
    if header:
        d.rectangle([0, 0, 1279, header_h - 1], fill=header)
        d.rectangle([20, 14, 200, 30], fill="#FFFFFF")
    x0 = 0
    if sidebar:
        d.rectangle([0, header_h, 219, 719], fill=sidebar)
        x0 = 220
    for i in range(rows):
        y = header_h + 20 + i * pitch
        d.rectangle([x0 + 20, y, x0 + 400, y + 11], fill=text)
        d.line([x0, y + pitch - 6, 1279, y + pitch - 6], fill="#D0D0D0")
    return im


def test_measure_finds_bands_panels_and_text():
    sp = frame_spec.measure(page(sidebar="#E8EEF4"))
    top = sp["bands"][0]
    assert (top["y0"], top["y1"], top["bg"]) == (0, 46, "#1D3C6E")
    body = sp["bands"][1]
    assert [p["bg"] for p in body["panels"]][:2] == ["#E8EEF4", "#FFFFFF"]
    assert abs(body["panels"][0]["x1"] - 220) <= 2
    assert body["panels"][1]["text"]["pitch_px"] == 26 and body["panels"][1]["text"]["line_px"] == 12


def test_same_image_scores_one_with_no_differences():
    r = frame_spec.compare(page(), page())
    assert r["score"] == 1.0 and r["differences"] == []


@pytest.mark.parametrize("render,expect", [
    (dict(header=None), "band y 0-46 (46px, bg #1D3C6E): missing in yours"),       # the plain white shell
    (dict(header="#4CAF50"), "yours paints #4CAF50"),                              # another colour
    (dict(header_h=70), "yours is 70px tall"),                                     # another size
    (dict(sidebar="#E8EEF4"), None),                                               # a panel the frame lacks: score drops
    (dict(pitch=40, rows=8), "pitch 26px in the frame, 40px in yours"),            # rows drawn too tall
])
def test_differences_name_what_the_render_gets_wrong(render, expect):
    r = frame_spec.compare(page(), page(**render))
    assert r["score"] < 1.0
    if expect:
        assert any(expect in d for d in r["differences"]), r["differences"]


def test_near_white_from_video_is_snapped_to_grey():
    assert frame_spec.hexc(np.array([254, 253, 255])) == "#FEFEFE"
    assert frame_spec.hexc(np.array([253, 255, 236])) == "#FDFFEC"
