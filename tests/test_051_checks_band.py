"""compare_sheet --pair: the first band at the top of the key frame and of the clone (a header or app bar) must match;
a fault several screens share is one shell line.

    python3 -m pytest -q tests/test_051_checks_band.py
"""
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import compare_sheet  # noqa: E402

DARK, RED_, BODY = (37, 37, 37), (200, 30, 30), (255, 255, 255)


def screen(p: Path, band: int = 0, fill=DARK, body=BODY) -> Path:
    im = Image.new("RGB", (1280, 720), body)
    d = ImageDraw.Draw(im)
    if band:
        d.rectangle([0, 0, 1279, band - 1], fill=fill)
        d.text((20, band // 3), "App", fill="white")
    for k in range(12):
        d.text((300, band + 30 + 40 * k), "Row label text", fill="black")
    p.parent.mkdir(parents=True, exist_ok=True)
    im.save(p, quality=95)
    return p


def test_top_band_reads_height_and_fill(tmp_path):
    assert compare_sheet.top_band(screen(tmp_path / "a.jpg", 60)) == (60, "#252525")
    assert compare_sheet.top_band(screen(tmp_path / "b.jpg")) is None                       # no band
    assert compare_sheet.top_band(screen(tmp_path / "c.jpg", 300)) is None                  # a page region, not chrome
    assert compare_sheet.top_band(screen(tmp_path / "d.jpg", 60, fill=(250, 250, 250))) is None   # body-coloured


def test_a_header_video_compression_split_into_runs_is_one_band(tmp_path):
    im = Image.new("RGB", (1280, 720), BODY)
    d = ImageDraw.Draw(im)
    for y0, y1, c in ((0, 7, (93, 179, 205)), (7, 18, (93, 181, 197)), (18, 40, (93, 181, 205))):
        d.rectangle([0, y0, 1279, y1 - 1], fill=c)
    im.save(tmp_path / "h.png")
    assert compare_sheet.top_band(tmp_path / "h.png")[0] == 40


def test_the_recorded_band_comes_from_another_key_frame_when_the_closest_is_scrolled(tmp_path):
    """A scrolled key frame starts below the header: the screen's band is the first of its key frames showing one."""
    scrolled, top = screen(tmp_path / "f1.jpg"), screen(tmp_path / "f2.jpg", 60)
    assert compare_sheet.screen_band([scrolled, top]) == (60, "#252525")
    assert compare_sheet.screen_band([scrolled, tmp_path / "missing.jpg"]) is None


@pytest.mark.parametrize("frame, clone, fault", [
    ((60, "#252525"), None, "lack"),            # the frame shows a dark 60 px band, the clone starts light
    (None, (60, "#252525"), "extra"),           # the reverse
    ((60, "#252525"), (60, "#2A2A2A"), ""),     # the band is in the shell
    ((60, "#252525"), (54, "#252525"), ""),     # a 10% height difference
    ((60, "#252525"), (40, "#252525"), "height"),
    ((10, "#252525"), (17, "#252525"), ""),     # within 8 px
    ((60, "#252525"), (60, "#C81E1E"), "fill"),
    (None, None, ""),
])
def test_band_fault(frame, clone, fault):
    assert compare_sheet.band_fault(frame, clone) == fault


def test_a_clone_band_the_recording_shows_on_another_screen_is_chrome_and_only_a_missing_band_is_a_fault():
    """A frame whose top is a patient banner (scrolled past the header) or blank: the clone's band equal to the header
    other screens record is no fault; a band no frame shows, or no band, still is."""
    known = [(37, "#252525"), None, (81, "#334455")]
    assert compare_sheet.band_fault((70, "#D1E9F1"), (36, "#262626"), known) == ""
    assert compare_sheet.band_fault(None, (36, "#262626"), known) == ""
    assert compare_sheet.band_fault(None, (36, "#C81E1E"), known) == "extra"
    assert compare_sheet.band_fault((37, "#252525"), None, known) == "lack"
    assert compare_sheet.band_lines({"s001": ((70, "#D1E9F1"), (36, "#262626"))}, known) == []


def test_chrome_is_a_band_two_screens_record(tmp_path):
    every = {"s001": [screen(tmp_path / "a.jpg", 37)], "s002": [screen(tmp_path / "b.jpg", 38), tmp_path / "gone.jpg"],
             "s003": [screen(tmp_path / "c.jpg", 36, fill=(204, 232, 236))], "s004": [screen(tmp_path / "d.jpg")]}
    assert compare_sheet.chrome_bands(every) == [(37, "#252525"), (38, "#252525")]   # the light band one screen shows is not


def test_one_screen_gets_its_own_red_and_two_sharing_a_fault_get_one_shell_line():
    one = compare_sheet.band_lines({"s001": ((60, "#252525"), None), "s002": ((60, "#252525"), (60, "#252525"))})
    assert one == ["RED band s001: frame 60px #252525 top band, clone none: match the recording's top band "
                   "(height and fill)"]
    rev = compare_sheet.band_lines({"s003": (None, (48, "#C81E1E"))})
    assert rev[0].startswith("RED band s003: frame none, clone 48px #C81E1E top band")
    two = compare_sheet.band_lines({"s001": ((60, "#252525"), None), "s004": ((58, "#262626"), None),
                                    "s005": ((60, "#252525"), (30, "#252525"))})
    assert two[0] == ("RED shell band: 2 screens lack the app-wide top band the frames show: add it to the shared "
                      "shell (s001, s004)")
    assert len(two) == 2 and two[1].startswith("RED band s005: frame 60px #252525 top band, clone 30px #252525")


@pytest.fixture
def project(tmp_path):
    r = tmp_path / "ws"
    (r / "clone" / "private" / "brief").mkdir(parents=True)
    (r / "clone" / "private" / "brief.md").write_text("# Brief\n")
    (r / "clone" / "private" / "brief" / "T01.md").write_text(
        "### s001 · workflow · T01 · x · key frames V1/a\n### s002 · workflow · T01 · y · key frames V1/b\n")
    screen(r / "clone" / "frames" / "V1" / "a.jpg", 60)
    screen(r / "clone" / "frames" / "V1" / "b.jpg", 60)
    return r


def _shots(r, bands):
    return {sid: {"png": screen(r / "clone" / "private" / "compare" / f"clone_{sid}.png", b), "text": "Row label text",
                  "elements": 30} for sid, b in bands.items()}


def test_pair_reds_a_screen_without_the_recorded_band(project):
    lines = compare_sheet.pair(project, [("s001", "/x")], _shots(project, {"s001": 0}))
    assert any(ln.startswith("RED band s001: frame 60px #252525 top band, clone none") for ln in lines), lines
    assert "review/<sid>.md" in lines[-1]


def test_pair_groups_the_band_two_screens_lack_into_one_shell_line(project):
    lines = compare_sheet.pair(project, [("s001", "/x"), ("s002", "/y")], _shots(project, {"s001": 0, "s002": 0}))
    reds = [ln for ln in lines if ln.startswith("RED")]
    assert reds == ["RED shell band: 2 screens lack the app-wide top band the frames show: add it to the shared shell "
                    "(s001, s002)"], lines


def test_pair_reds_a_clone_without_the_band_when_its_closest_frame_is_scrolled(project):
    screen(project / "clone" / "frames" / "V1" / "a2.jpg")   # s001 also recorded scrolled, closest to a bare clone
    p = project / "clone" / "private" / "brief" / "T01.md"
    p.write_text(p.read_text().replace("key frames V1/a\n", "key frames V1/a2, V1/a\n"))
    lines = compare_sheet.pair(project, [("s001", "/x")], _shots(project, {"s001": 0}))
    assert "key frame V1/a2" in lines[0], lines
    assert any(ln.startswith("RED band s001: frame 60px #252525 top band, clone none") for ln in lines), lines


def test_pair_with_the_band_in_the_shell_has_no_band_red(project):
    lines = compare_sheet.pair(project, [("s001", "/x"), ("s002", "/y")], _shots(project, {"s001": 60, "s002": 56}))
    assert not [ln for ln in lines if "band" in ln and ln.startswith("RED")], lines


# ---------------------------------------------------------------- frames that say nothing about the band
def dialog_frame(p: Path, top: int) -> Path:
    """A dialog open over a page dimmed by a 50% black overlay: the dimmed header, then the dialog from y `top`."""
    im = Image.new("RGB", (1280, 720), (120, 124, 128))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 1279, 39], fill=(52, 52, 52))                  # the page's header, dimmed
    d.rectangle([128, top, 1150, 719], fill=(255, 255, 255))           # the dialog
    d.rectangle([128, top, 1150, top + 40], fill=(29, 85, 213))        # its title bar
    for k in range(8):
        d.text((160, top + 70 + 40 * k), "Field label text", fill="black")
    p.parent.mkdir(parents=True, exist_ok=True)
    im.save(p, quality=95)
    return p


def scrolled_frame(p: Path) -> Path:
    """A list recorded scrolled down: rows of text from above the top edge, no header in sight."""
    im = Image.new("RGB", (1280, 720), BODY)
    d = ImageDraw.Draw(im)
    for k in range(20):   # the first row's text is cut by the top edge
        for x in (20, 420, 820):
            d.text((x, -5 + 36 * k), "Row label text  Elective  Pending", fill="black")
    p.parent.mkdir(parents=True, exist_ok=True)
    im.save(p, quality=95)
    return p


def test_dialog_and_scrolled_frames_are_read_as_such(tmp_path):
    dlg, scr = dialog_frame(tmp_path / "d.jpg", 81), scrolled_frame(tmp_path / "s.jpg")
    assert compare_sheet.dialog_open(dlg) and not compare_sheet.scrolled(dlg)
    assert compare_sheet.scrolled(scr) and not compare_sheet.dialog_open(scr)
    plain, banded = screen(tmp_path / "p.jpg"), screen(tmp_path / "b.jpg", 60)
    assert not any(f(x) for x in (plain, banded) for f in (compare_sheet.dialog_open, compare_sheet.scrolled))
    assert compare_sheet.frame_band(dlg) == "a dialog is open over the page"
    assert compare_sheet.frame_band(scr) == "recorded scrolled below the page top"
    assert compare_sheet.screen_band([scr, banded]) == (60, "#252525")   # another key frame shows the band
    assert compare_sheet.screen_band([scr, dlg]) == "recorded scrolled below the page top"
    # a screen recorded scrolled: its frame whose list starts a few px down (no cut line) is not "a page with no band"
    assert compare_sheet.screen_band([plain, scr]) == "recorded scrolled below the page top"
    assert compare_sheet.screen_band([plain]) is None
    assert compare_sheet.chrome_bands({"a": [dlg], "b": [dialog_frame(tmp_path / "d2.jpg", 40)]}) == []


@pytest.fixture
def overlay_project(tmp_path):
    r = tmp_path / "ws"
    (r / "clone" / "private" / "brief").mkdir(parents=True)
    (r / "clone" / "private" / "brief.md").write_text("# Brief\n")
    (r / "clone" / "private" / "brief" / "T01.md").write_text(
        "### s026 · workflow · T01 · x · key frames V1/d\n### s002 · workflow · T01 · y · key frames V1/s\n")
    dialog_frame(r / "clone" / "frames" / "V1" / "d.jpg", 40)
    scrolled_frame(r / "clone" / "frames" / "V1" / "s.jpg")
    return r


def test_pair_does_not_compare_the_band_over_a_dialog_or_on_a_scrolled_frame(overlay_project):
    """The two shapes that gave false REDs: a dialog whose dimmed band is 40 px in the recording and 64 px in the clone
    (it follows the dialog's offset), and a list recorded scrolled where the clone shows its header."""
    r = overlay_project
    shots = {"s026": {"png": dialog_frame(r / "clone" / "private" / "compare" / "clone_s026.png", 64),
                      "text": "Field label text", "elements": 30},
             "s002": {"png": screen(r / "clone" / "private" / "compare" / "clone_s002.png", 36),
                      "text": "Row label text", "elements": 30}}
    lines = compare_sheet.pair(r, [("s026", "/a"), ("s002", "/b")], shots)
    assert not [ln for ln in lines if ln.startswith("RED")], lines
    assert "band s026: not compared (a dialog is open over the page)" in lines, lines
    assert "band s002: not compared (recorded scrolled below the page top)" in lines, lines
