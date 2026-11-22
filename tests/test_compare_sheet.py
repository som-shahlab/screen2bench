import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import compare_sheet  # noqa: E402


@pytest.mark.parametrize("line, want", [
    ("s002 | /worklist | Patient Lists", [("s002", "/worklist")]),
    # a screen named by the build: the brief id anywhere on the line still pairs it with its recording
    ("worklist | / | Patient Lists (recorded screen s002)", [("s002", "/")]),
    ("worklist | / | Patient Lists", []),
    ("s003 | :param | not a route", []),
])
def test_screen_lines_pair_with_the_brief_id_wherever_it_is_written(tmp_path, line, want):
    (tmp_path / "clone" / "trace").mkdir(parents=True)
    (tmp_path / "clone" / "trace" / "screens.md").write_text(f"# Screens\n\nid | route | description\n--- | --- | ---\n{line}\n")
    assert compare_sheet.screens(tmp_path) == want


def test_shoot_closes_a_screens_context_when_the_screen_throws(tmp_path, monkeypatch):
    """ctx.close() runs even when goto or a screenshot throws, so a failing screen never leaves its context open."""
    import types  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415
    closed, opened = [], []

    class Page:
        def goto(self, url, **k):
            if "bad" in url:
                raise RuntimeError("net::ERR_ABORTED")
            self.url = url  # landed where it asked: no sign-in to pass

        def on(self, *a): pass
        def wait_for_load_state(self, *a, **k): pass
        def wait_for_timeout(self, *a): pass
        def screenshot(self, path): Path(path).write_bytes(b"")
        def evaluate(self, js): return {"text": "t", "elements": 1}

    class Ctx:
        def new_page(self): return Page()
        def close(self): closed.append(1)

    class Browser:
        def new_context(self, **k):
            opened.append(1)
            return Ctx()

        def close(self): pass

    class PW:
        chromium = types.SimpleNamespace(launch=lambda **k: Browser())
        def __enter__(self): return self
        def __exit__(self, *a): return False

    api = types.ModuleType("playwright.sync_api")
    api.sync_playwright = PW
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", api)
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: types.SimpleNamespace(read=lambda: b""))
    shots = compare_sheet.shoot("http://x", [("s1", "/bad"), ("s2", "/good")], tmp_path)
    assert isinstance(shots["s1"], str) and isinstance(shots["s2"], dict)
    assert len(closed) == len(opened) == 2


def test_a_record_route_counts_as_reached_when_the_crawl_opens_another_record_of_its_shape():
    """screens.md names one record's route (often not a first-row record); the reach walk opens the first rows.
    Matching exact URLs would call a record's tabs unreachable though an agent reaches them on another record."""
    seen = {"/", "/patient/P007/flags", "/patient/P007/coverage", "/payer"}
    items = [("s001", "/"), ("s004", "/patient/R01/flags"), ("s005", "/patient/:pid/coverage"),
             ("s006", "/patient/R01/referral"), ("s007", "/payer/login")]
    assert compare_sheet.unreached_of("http://x", items, seen) == {"s006", "s007"}


# ---------------------------------------------------------------- --pair (screen-loop.md step 1)
def _screen(p, sidebar, header=(37, 37, 37)):
    from PIL import Image, ImageDraw  # noqa: PLC0415
    im = Image.new("RGB", (1280, 720), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 1279, 59], fill=header)
    if sidebar:
        d.rectangle([0, 60, 249, 719], fill=(200, 206, 214))
    for k in range(12):
        d.text((300, 90 + 40 * k), "Row label text", fill="black")
    p.parent.mkdir(parents=True, exist_ok=True)
    im.save(p, quality=95)
    return p


@pytest.fixture
def paired(tmp_path):
    """s001 recorded in two states: V2/b (no sidebar) listed first, V1/a (a sidebar); the clone draws the sidebar under
    a header in another colour."""
    import json  # noqa: PLC0415
    r = tmp_path / "ws"
    (r / "clone" / "private" / "brief").mkdir(parents=True)
    (r / "clone" / "private" / "brief.md").write_text("# Brief\n")
    (r / "clone" / "private" / "brief" / "T01.md").write_text("### s001 · workflow · T01 · x · key frames V2/b, V1/a\n")
    _screen(r / "clone" / "frames" / "V2" / "b.jpg", False)
    _screen(r / "clone" / "frames" / "V1" / "a.jpg", True)
    png = _screen(r / "clone" / "private" / "compare" / "clone_s001.png", True, header=(200, 30, 30))
    (r / "clone" / "private" / "compare" / "scores.json").write_text(json.dumps({"s002": {"look": 0.4}}))
    return r, png


def test_best_frame_is_the_key_frame_closest_to_the_clone_not_the_first(paired):
    r, png = paired
    frames = compare_sheet.all_key_frames(r)["s001"]
    assert [f"{f.parent.name}/{f.stem}" for f in frames] == ["V2/b", "V1/a"]   # every key frame, in the brief's order
    assert compare_sheet.key_frames(r)["s001"].stem == "b"                      # the sheet's first-frame rule
    assert compare_sheet.best_frame(frames, png).stem == "a"
    assert compare_sheet.best_frame([r / "nope.jpg"], png) is None


def test_pair_writes_the_full_size_pair_and_frame_specs_differences_and_keeps_other_scores(paired):
    import json  # noqa: PLC0415
    from PIL import Image  # noqa: PLC0415
    r, png = paired
    lines = compare_sheet.pair(r, [("s001", "/x")], {"s001": {"png": png, "text": "Row label text", "elements": 30}})
    out = r / "clone" / "private" / "compare"
    assert Image.open(out / "pair_s001.jpg").size == (2 * 1280, 720 + compare_sheet.LABEL)   # full size, side by side
    assert lines[0].startswith("s001: clone/private/compare/pair_s001.jpg (recording left, clone right, 1280x720 each; "
                               "key frame V1/a, the closest of 2; look ")
    diffs = [ln[4:] for ln in lines if ln.startswith("  - ")]
    assert any("yours paints #C81E1E" in x for x in diffs)                     # frame_spec names the header colour
    assert (out / "pair_s001.txt").read_text() == "".join(f"- {x}\n" for x in diffs)
    scores = json.loads((out / "scores.json").read_text())
    assert scores["s002"] == {"look": 0.4} and scores["s001"]["look"] is not None   # other screens' rows kept
    assert "review/<sid>.md" in lines[-1]


def test_pair_needs_screens_and_the_option_is_in_the_help(tmp_path, capsys):
    import json  # noqa: PLC0415
    r = tmp_path / "ws"
    (r / "clone" / "trace").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    (r / "CONTRACT.json").write_text(json.dumps({"start": "true"}))
    (r / "clone" / "trace" / "screens.md").write_text("s001 | /x | a\n")
    assert compare_sheet.main([str(r), "--pair"]) == 2
    assert "--pair needs --screens" in capsys.readouterr().out


@pytest.mark.parametrize("merge,kept", [(True, True), (False, False)])
def test_a_run_on_some_screens_updates_their_scores_and_keeps_the_rest(paired, merge, kept):
    """scoreboard.py reads every screen's row from scores.json; a --screens run updates its own few rows and keeps the
    rest. A full run (merge False) still rewrites it, so a screen dropped from screens.md leaves it."""
    import json  # noqa: PLC0415
    r, png = paired
    shots = {"s001": {"png": png, "text": "", "elements": 30}}
    scores = compare_sheet.score_screens(r, [("s001", "/x")], shots)
    compare_sheet.write_sheets(r, [("s001", "/x")], shots, scores, merge=merge)
    got = json.loads((r / "clone" / "private" / "compare" / "scores.json").read_text())
    assert "s001" in got and ("s002" in got) is kept


def test_the_full_run_and_pair_score_one_screen_against_the_same_best_frame_and_store_it(paired):
    """The full run and --pair score a screen by one rule, so its look in scores.json does not depend on which ran
    last, and the row names the frame it was scored against."""
    import json  # noqa: PLC0415
    r, png = paired
    shots = {"s001": {"png": png, "text": "Row label text", "elements": 30}}
    best = compare_sheet.best_frames(r, [("s001", "/x")], shots)
    full = compare_sheet.score_screens(r, [("s001", "/x")], shots, best)["s001"]
    compare_sheet.pair(r, [("s001", "/x")], shots)
    paired_row = json.loads((r / "clone" / "private" / "compare" / "scores.json").read_text())["s001"]
    assert full["frame"] == paired_row["frame"] == "V1/a" and full["look"] == paired_row["look"]
