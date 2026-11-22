"""fidelity.py: recorded frame vs clone screenshot. The zoo has no recording of itself, so the "recording" is
synthesised once per worker by screenshotting the CLEAN zoo along zoo-easy-1's golden path and on each route; a
reviewed trace and screens.md cite those frames. Each test then serves a perturbed zoo and compares it to the clean
run: a renamed label lowers recall and is listed as missing, a moved panel lowers the layout share, a removed route
lowers screen coverage. Needs Apple Vision or tesseract for OCR.

    python3 -m pytest -q tests/test_fidelity.py
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from test_check_scripts import S, dev_task, needs_zoo, project, result, run, serve, zoo_copy  # noqa: E402
from test_milestones import ZOO_MARKS, ZOO_MS  # noqa: E402

sys.path.insert(0, str(S))
import fidelity  # noqa: E402
import walk_golden  # noqa: E402
from bench_common import Env, load_config  # noqa: E402
from check_ui_text import ocr_backend  # noqa: E402

needs_ocr = pytest.mark.skipif(ocr_backend() is None, reason="no OCR engine")
SCREENS = [("worklist", "/"), ("referral_detail", "/referral/R2"), ("settings", "/settings")]


# ---------------------------------------------------------------- unit
def test_ssim_fallback_matches_skimage(monkeypatch):
    np = pytest.importorskip("numpy")
    pytest.importorskip("skimage")
    rng = np.random.default_rng(0)
    a = rng.integers(0, 256, (60, 90), dtype=np.uint8)
    b = np.clip(a.astype(int) + rng.integers(-40, 40, a.shape), 0, 255).astype(np.uint8)
    want = fidelity.ssim(a, b)
    monkeypatch.setitem(sys.modules, "skimage.metrics", None)  # force the numpy path
    assert fidelity.ssim(a, b) == pytest.approx(want, abs=1e-9) and fidelity.ssim(a, a) == pytest.approx(1.0)


@pytest.mark.parametrize("src,dst,missing", [
    (["send", "fax", "back"], ["send", "fax"], ["back"]),
    (["demographics"], ["demographcs"], []),  # one OCR slip in a 12-letter word
    (["send", "send"], ["send"], ["send"]),  # each clone word is used once
    (["fax"], ["fix"], ["fax"]),  # no slip allowance under 5 letters
])
def test_match_words(src, dst, missing):
    assert fidelity.match_words(src, dst) == missing


def test_f3a_tokens_match_scorecard():
    assert fidelity.f3a_tokens("Sent Jan 5, 2026 at 9:30 AM (02/20/2026).") == {
        "sent": 1, "<DATE>": 2, "at": 1, "<TIME>": 1}
    assert fidelity.token_f1(fidelity.f3a_tokens("a b c"), fidelity.f3a_tokens("a b d")) == pytest.approx(2 / 3)


def test_screens_md_and_anchors(tmp_path):
    (tmp_path / "clone" / "trace").mkdir(parents=True)
    (tmp_path / "clone" / "trace" / "screens.md").write_text(
        "| id | route | frames | description |\n|---|---|---|---|\n| worklist | / | rec_a, rec_b | list |\n"
        "detail | /referral/R2 | rec_c | one referral\nprose line\n")
    assert fidelity.read_screens(tmp_path) == [{"id": "worklist", "route": "/", "frames": ["rec_a", "rec_b"]},
                                               {"id": "detail", "route": "/referral/R2", "frames": ["rec_c"]}]
    t = {"milestones": [{"name": "m", "trace": {"video": "v", "frame": "f1"}}],
         "golden": [{"click": "a"}, {"click": "b", "milestone": "m"}, {"click": "c", "trace": {"video": "v", "frame": "f2"}}]}
    assert fidelity.anchors(t) == {2: {"video": "v", "frame": "f1"}, 3: {"video": "v", "frame": "f2"}}
    lines = [{"frame": "f1"}, {"frame": "f2", "frame_after": "f9"}]
    assert fidelity.after_frame(lines, "f1") == "f2" and fidelity.after_frame(lines, "f2") == "f9"


@pytest.mark.parametrize("dov,rec,clone,flagged", [
    (0.05, {"dialog": True}, {"dialog": False}, True),  # another patient, and the frame has a dialog open
    (0.05, {"top_shown": False}, {}, True),  # another patient, frame scrolled past the clone's top lines
    (0.05, {"dialog": None, "top_shown": True}, {"dialog": False}, False),  # data differs, view the same: unfaithful
    (0.9, {"dialog": True}, {"dialog": False}, False),  # same record, dialog differs: a real difference
    (None, {"top_shown": False}, {}, False),  # no data words to compare
])
def test_state_mismatch_needs_both_data_and_view(dov, rec, clone, flagged):
    assert bool(fidelity.state_mismatch(dov, rec, clone)) is flagged


WORDS = "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima".split()


def _lines():
    return [([w], (100, 40 * i, 200, 40 * i + 20)) for i, w in enumerate(WORDS)]


def test_layout_counts_lines_moved_against_the_common_offset():
    rec = _lines()
    scrolled = [(ws, (b[0], b[1] + 30, b[2], b[3] + 30)) for ws, b in rec]  # whole page 30 px down: not a moved panel
    assert fidelity.layout(rec, scrolled)["displaced_48px"] == 0
    panel = [(ws, (b[0] + 100, b[1], b[2] + 100, b[3])) if i < 3 else (ws, b) for i, (ws, b) in enumerate(rec)]
    m = fidelity.layout(rec, panel)
    assert m["displaced_48px"] == 3 and m["within_24px"] == 0.75 and m["median_offset_px"] == 0
    assert m["offset_p90_px"] == pytest.approx(100)


def test_worst_tile_sees_a_moved_textless_box_against_the_best_aligned_frame():
    np = pytest.importorskip("numpy")
    rec = np.full((160, 160), 240, np.uint8)
    rec[20:60, 20:60] = 40  # a dark empty box in the top-left tile
    moved = np.full((160, 160), 240, np.uint8)
    moved[20:60, 100:140] = 40  # the same box 80 px to the right
    t = fidelity.worst_tile(fidelity.tile_scores([rec], moved))
    assert t["tile_ssim_min"] < 0.8 and t["tile_min_at"][0] == 0
    assert fidelity.worst_tile(fidelity.tile_scores([rec], rec))["tile_ssim_min"] == pytest.approx(1.0)
    assert fidelity.worst_tile(fidelity.tile_scores([rec, moved], moved))["tile_ssim_min"] == pytest.approx(1.0)


def test_interface_vocab_keeps_trace_words_and_drops_junk(tmp_path):
    (tmp_path / "clone" / "trace").mkdir(parents=True)
    (tmp_path / "clone" / "trace" / "screens.md").write_text("orders | /orders | f1 | subtabs Active / MAR Hold\n")
    traces = {"v": [{"frame": "f1", "action": {"type": "click", "target": "Signed & Held"},
                     "observation": "Orders page, Religion row", "expectation": {"changes": ["toast 'Sent'"]}}]}
    v = fidelity.interface_vocab(tmp_path, traces)
    assert {"signed", "held", "orders", "religion", "sent", "active", "mar", "hold", "subtabs"} <= v
    assert not v & {"the", "f1", "flle", "and"}


def test_label_findings_name_vocab_words_and_fold_shell_words():
    vocab = {"religion", "ctrl", "refresh", "download"}
    pairs = [{"label": f"s{i}", "screen": f"s{i}", "recall": 0.95, "missing": ["ctrl", "flle", "kg"]} for i in range(3)]
    pairs += [{"label": "demo", "screen": "demo", "recall": 0.97, "missing": ["religion", "ctrl", "tor"]},
              {"label": "low", "screen": "low", "recall": 0.5, "missing": ["download"]},  # already WARNs on recall
              {"label": "other", "screen": "o", "recall": 0.9, "missing": ["refresh"], "state_mismatch": ["x"]}]
    per, shell = fidelity.label_findings(pairs, vocab, {})
    assert per == {"demo": ["religion"]} and shell == ["ctrl"]


# ---------------------------------------------------------------- zoo
def _task() -> dict:
    t = dev_task("zoo-easy-1")
    t["milestones"] = json.loads(json.dumps(ZOO_MS))
    for i, name in ZOO_MARKS.items():
        t["golden"][i - 1]["milestone"] = name
        t["milestones"][[m["name"] for m in ZOO_MS].index(name)]["trace"] = {"video": "rec", "frame": f"rec_t{i - 1:05d}"}
    return t


@pytest.fixture(scope="module")
def recording(tmp_path_factory):
    """clone/frames/rec + clone/trace from the clean zoo: frame rec_t0000k = after golden step k."""
    base_dir = tmp_path_factory.mktemp("rec")
    root = project(base_dir, [_task()])
    frames, trace = root / "clone" / "frames" / "rec", root / "clone" / "trace"
    frames.mkdir(parents=True)
    trace.mkdir(parents=True)
    task = _task()
    with serve(zoo_copy(base_dir)) as base:
        cfg = {**load_config(root), "base_url": base}
        env = Env(base)
        pw, browser = walk_golden.open_browser()
        try:
            res, _ = walk_golden.run_walk(browser, cfg, env, task, task["golden"],
                                          observer=lambda pg, k: pg.screenshot(path=str(frames / f"rec_t{k:05d}.png")))
            assert res["ok"], res["failures"]
            for sid, route in SCREENS:
                page = walk_golden.new_page(browser, cfg)
                env.start(0, None, cfg["clock"])
                walk_golden.open_path(page, cfg, route)
                page.screenshot(path=str(frames / f"rec_{sid}.png"))
                page.context.close()
        finally:
            browser.close()
            pw.stop()
    n = len(task["golden"])
    (frames / "index.json").write_text(json.dumps([{"frame": f"rec_t{k:05d}", "t": float(k)} for k in range(n + 1)]))
    lines = [{"video": "rec", "t": float(k - 1), "frame": f"rec_t{k - 1:05d}", "frame_after": f"rec_t{k:05d}",
              "screen": "worklist" if k == 1 else "referral_detail",
              "action": {"type": "type" if "fill" in s else "click", "target": s.get("click") or s.get("fill")},
              "source": "human"} for k, s in enumerate(task["golden"], 1)]
    (trace / "rec.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    (trace / "screens.md").write_text("".join(f"{sid} | {r} | rec_{sid} | zoo screen\n" for sid, r in SCREENS))
    return root


def _fid(tmp_path, recording, patches=None, defects="", screens=None, prev: Path | None = None
         ) -> tuple[dict, str, Path]:
    root = project(tmp_path, [_task()])
    if prev is not None:  # an earlier run of this project: label WARNs name only words missing since it
        (root / "clone" / "evidence").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(prev, root / "clone" / "evidence" / "fidelity.json")
    for d in ("frames", "trace"):
        shutil.copytree(recording / "clone" / d, root / "clone" / d)
    if screens is not None:
        (root / "clone" / "trace" / "screens.md").write_text(screens)
    with serve(zoo_copy(tmp_path, patches), defects) as base:
        rc, out = run("fidelity.py", root, base)
    assert rc == 0, out
    return json.loads((root / "clone" / "evidence" / "fidelity.json").read_text()), out, root


def _pair(doc, label_start):
    return next(p for p in doc["pairs"] if p["label"].startswith(label_start))


@pytest.fixture(scope="module")
def clean(tmp_path_factory, recording):
    return _fid(tmp_path_factory.mktemp("clean"), recording)


@needs_zoo
@needs_ocr
def test_clean_clone_pairs_every_anchored_step(clean):
    doc, out, root = clean
    golden = [p for p in doc["pairs"] if p["kind"] == "golden"]
    assert [p["step"] for p in golden] == sorted(ZOO_MARKS), out
    for p in doc["pairs"]:
        assert p["recall"] >= 0.95 and p["within_24px"] >= 0.95 and p["ssim"] > 0.95, p
        assert (root / p["image"]).exists()
    assert doc["coverage"]["screens"] == 1.0 and doc["coverage"]["controls"] == 1.0, doc["coverage"]
    assert result(out).startswith("RESULT: GREEN"), out
    assert (root / doc["review"] / "REVIEW.md").read_text().count("| zoo-easy-1 step") == len(ZOO_MARKS)


RENAME = {"app/app.js": [("Back to worklist</button>", "Return to worklist</button>")]}
NO_SETTINGS = {"app/app.js": [("if (path === '/settings') return renderSettings();", "")]}


@needs_zoo
@needs_ocr
@pytest.mark.parametrize("case", ["renamed_label", "moved_panel", "removed_route"])
def test_planted_defect_lowers_its_metric(tmp_path, recording, clean, case):
    base_doc = clean[0]
    if case == "renamed_label":  # the detail page's "Back to worklist" is now "Return to worklist"
        screens = "".join(f"{sid} | {r} | rec_{sid} | zoo screen{', Back to worklist' if sid == 'referral_detail' else ''}\n"
                          for sid, r in SCREENS)  # screens.md names the label, so "back" is interface vocabulary
        first = _fid(tmp_path / "first", recording, RENAME, screens=screens)[1]
        assert "WARN label: " in first and "first run" in first and "WARN label route" not in first, first
        doc, out, root = _fid(tmp_path, recording, RENAME, screens=screens,
                              prev=clean[2] / "clone" / "evidence" / "fidelity.json")
        for label in ("referral_detail", "zoo-easy-1 step 1 "):
            p, p0 = _pair(doc, label), _pair(base_doc, label)
            assert p["recall"] < p0["recall"] and "back" in p["missing"] and "back" not in p0["missing"], (p, p0)
        review = (root / doc["review"] / "REVIEW.md").read_text()
        assert any("referral_detail" in ln and " back " in f" {ln.split('|')[11]} " for ln in review.splitlines()
                   if ln.startswith("| ")), review
        assert re.search(r"WARN label route pair referral_detail /referral/R2: interface words missing since the "
                         r"previous run \(.*\): back$", out, re.M), out
        again = _fid(tmp_path / "again", recording, RENAME, screens=screens,
                     prev=root / "clone" / "evidence" / "fidelity.json")[1]
        assert "WARN label" not in again, again  # still missing, but not new: listed in REVIEW.md, no WARN
        assert "WARN label" not in clean[1] and "WARN layout" not in clean[1] and "WARN tile" not in clean[1]
    elif case == "moved_panel":  # zoo defect fidelity_shift: the detail panel moves 120 px right
        doc, out, root = _fid(tmp_path, recording, defects="fidelity_shift")
        p, p0 = _pair(doc, "referral_detail"), _pair(base_doc, "referral_detail")
        assert p["within_24px"] < p0["within_24px"] and p["median_offset_px"] >= p0["median_offset_px"], (p, p0)
        assert p["ssim"] < p0["ssim"]
        assert p["displaced_48px"] >= fidelity.DISPLACED_WARN > p0["displaced_48px"] and p0["offset_p90_px"] < 24, (p, p0)
        assert p["tile_ssim_min"] < p0["tile_ssim_min"], (p, p0)
        assert "WARN layout route pair referral_detail /referral/R2:" in out, out
    else:  # /settings renders "Page not found"
        doc, out, root = _fid(tmp_path, recording, NO_SETTINGS)
        assert doc["coverage"]["screens"] < base_doc["coverage"]["screens"] == 1.0, doc["coverage"]
        assert doc["coverage"]["screens_not_loading"] == ["/settings"]
        assert result(out).startswith("RESULT: WARN") and "not loading /settings" in out, out


@needs_zoo
@needs_ocr
def test_route_pair_picks_the_best_of_its_frames(tmp_path, recording):
    """settings cites a worklist frame first and its own frame second: best_of_N picks the second, and the first-cited
    frame's low score is kept beside it."""
    screens = "".join(f"{sid} | {r} | {'rec_worklist, ' if sid == 'settings' else ''}rec_{sid} | zoo screen\n"
                      for sid, r in SCREENS)
    doc, out, root = _fid(tmp_path, recording, screens=screens)
    p = _pair(doc, "settings")
    assert p["frame"] == "rec_settings" and p["frame_choice"] == "best_of_2", p
    assert p["recall"] >= 0.95 and p["runner_up"]["frame"] == "rec_worklist", p
    assert p["first_cited"]["frame"] == "rec_worklist" and p["first_cited"]["recall"] < 0.5, p
    assert not p["state_mismatch"] and doc["totals"]["recall"]["median"] >= 0.95, doc["totals"]
    assert result(out).startswith("RESULT: GREEN"), out



@needs_zoo
@needs_ocr
def test_a_missing_screen_is_not_excused_as_another_state_and_nothing_scored_is_red(tmp_path, recording):
    """Every screen served by the worklist page (a build that made one page for all its recorded screens): the
    settings and detail pairs show almost none of their frames' words and must WARN, never be excluded as a
    different state. With no screens.md line and --routes-only, nothing is compared: RED, exit 1 (it read GREEN)."""
    screens = "".join(f"{sid} | / | rec_{sid} | zoo screen\n" for sid, _ in SCREENS)
    doc, out, root = _fid(tmp_path / "one", recording, screens=screens)
    p = _pair(doc, "settings")
    assert p["recall"] < 0.8 and not p["state_mismatch"], p
    assert result(out).startswith("RESULT: WARN"), out
    root = project(tmp_path / "none", [_task()])
    for d in ("frames", "trace"):
        shutil.copytree(recording / "clone" / d, root / "clone" / d)
    (root / "clone" / "trace" / "screens.md").write_text("")
    with serve(zoo_copy(tmp_path / "none")) as base:
        rc, out = run("fidelity.py", root, base, "--routes-only")
    assert rc == 1 and result(out).startswith("RESULT: RED — nothing scored"), out


@pytest.mark.parametrize("mismatch,recall,kept", [
    (["data", "scrolled"], 0.05, False),   # 22 of 26 pairs of a one-page build sat at 0.01-0.07: a missing screen
    (["data", "scrolled"], 0.6, True),     # another patient on the right screen keeps its interface words
    (["data", "dialog"], None, True),
    ([], 0.05, False),
])
def test_a_pair_far_below_recall_is_a_missing_screen_not_another_state(mismatch, recall, kept):
    assert bool(fidelity.unless_missing(mismatch, recall)) is kept
