"""reach.recorded_fold and the fanout --fix brief.

reach.recorded_fold: the clone's label need not be one exact phrase inside a recorded item on the screen's first
frame. Every word of the label in one short recorded ui item of the entry's screen, at y < 720 on a frame that
shows that screen as loaded (the visit's opening frame, or one with its top strip and no scroll), is "above"; a match
only after a scroll is "later" (an entry recorded only after a 220 px scroll); a
one-word or common-words-only label still needs the item's whole text; digits count when the label has them; "none"
never says to keep the entry and never invites a move after a scroll.
fanout --fix: the Fix-first entries, look-floor items and walk classes of the unit's types are written into the
brief itself, never pointed at as scoreboard lines; each entry goes to the unit that owns the page its remedy is on,
and walk classes are reference only.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
SCRIPTS = BC / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(BC / "hooks"))
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import reach  # noqa: E402

# BENCH_CLONE_ARCHIVE: a directory of archived builds (build-a, build-b, build-c, each with its ws/); the tests
# that read one skip when the variable is unset or the build is missing.
ARCHIVE = Path(os.environ.get("BENCH_CLONE_ARCHIVE") or "/nonexistent")
KEEP = "keep it where the recording has it"
NEUTRAL = ("the recording does not show this label's position as the screen loads: leave the entry where it is unless "
           "a frame of that screen as loaded (its header in place, before any scroll) shows it")
SCROLLED = "if the user scrolls to it, keep it"
HINT = ("if a control the recording shows on the first screen of this page or an earlier one names this screen, or is "
        "the primary button of the form this screen completes, give that control its expected action: open this screen")


def _proj(tmp: Path, items: list[dict], frames: dict[int, object] | None = None) -> Path:
    """Steps open s025 from s004; s004's packet holds `items` (text, box top y, frame time t in tenths of a second,
    kind), and s004 is seen in S1_flow from 4.0 s to 40.0 s (one visit, opening at t=40). `frames`: t -> PIL image
    written to clone/frames/S1_flow/S1_flow_t<t>.jpg (none: no frame files, so the 0.5 s rule decides)."""
    root = tmp / "proj"
    (root / "clone" / "private" / "steps").mkdir(parents=True)
    (root / "clone" / "private" / "steps" / "S1_flow.md").write_text(
        "# S1_flow\n1. t=1s · s001 · - · starts\n2. t=4s · s004 · - · opened s004\n3. t=9s · s025 · - · opened s025\n")
    pk = root / "clone" / "private" / "packets" / "s004"
    pk.mkdir(parents=True)
    pk.joinpath("packet.json").write_text(json.dumps({"seen_in": {"S1_flow": [[4.0, 40.0]]}, "checklist": [
        {"text": c["text"], "box": [100, c["y"], 200, c["y"] + 12], "frame": f"S1_flow/S1_flow_t{c.get('t', 40):05d}",
         "kind": c.get("kind", "ui")} for c in [{"text": "Coverage", "y": 40}] + items]}))
    fd = root / "clone" / "frames" / "S1_flow"
    for t, im in (frames or {}).items():
        fd.mkdir(parents=True, exist_ok=True)
        im.save(fd / f"S1_flow_t{t:05d}.jpg", quality=90)
    return root


def _page():
    """A tall recorded page (1280 x 1400): an app bar, then rows of varied grey with some texture."""
    import numpy as np  # noqa: PLC0415
    from PIL import Image  # noqa: PLC0415
    rng = np.random.default_rng(7)
    a = np.repeat(rng.integers(30, 230, size=(175, 1)), 8, axis=0).astype(np.uint8)
    a = np.tile(a, (1, 1280))
    a[:, ::97] = 255
    a[:120] = 60                                         # the app bar and header
    a[20:40, 100:400] = 220
    return Image.fromarray(a)


def _views():
    """The page as loaded, the same after typing in a field, scrolled 220 px, scrolled 220 px under a header that
    stays put (only the content moves), and another view over the same content (its header strip differs)."""
    from PIL import Image  # noqa: PLC0415
    p = _page()
    loaded = p.crop((0, 0, 1280, 720))
    typed = loaded.copy()
    typed.paste(255, (300, 400, 700, 430))
    scrolled = p.crop((0, 220, 1280, 940))
    sticky = Image.new("L", (1280, 720))
    sticky.paste(p.crop((0, 0, 1280, 120)), (0, 0))
    sticky.paste(p.crop((0, 340, 1280, 940)), (0, 120))
    other = loaded.copy()
    other.paste(200, (0, 0, 1280, 110))
    return loaded, typed, scrolled, sticky, other


@pytest.mark.parametrize("label, items, want", [
    # same words, other order, one word more, only on a later frame of the visit (no frame files:
    # 34.8 s after the visit opens is not "as loaded"): the user scrolled to it, so it is never above
    ("Open payer portal", [{"text": "Payer portal (open)", "y": 588, "t": 388}], ("later", None)),
    ("Open payer portal", [{"text": "Payer portal (open)", "y": 588, "t": 44}], ("above", 588)),  # 0.4 s: as loaded
    ("Open payer portal", [{"text": "Payer portal (open)", "y": 588, "t": 50}], ("later", None)),  # 1.0 s: not
    ("Open payer portal", [{"text": "Payer portal (open)", "y": 588, "t": 20}], ("later", None)),  # in no visit
    ("Open payer portal", [{"text": "Payer portal (open)", "y": 588, "t": 388},
                           {"text": "open the payer portal now", "y": 508, "t": 40}], ("above", 508)),
    ("Open payer portal", [{"text": "Payer portal open", "y": 815, "t": 40}], ("later", None)),
    ("Open payer portal", [{"text": "Payer portal open", "y": 300, "t": 40},
                           {"text": "Open payer portal", "y": 200, "t": 42}], ("above", 200)),   # the highest
    ("Open payer portal", [{"text": "Payer site", "y": 300}], ("none", None)),   # a word missing: no match
    # fidelity guard: one word, or common UI words only, needs the whole item text
    ("New", [{"text": "New referral", "y": 100}], ("none", None)),
    ("New", [{"text": "new", "y": 100}], ("above", 100)),
    ("New", [{"text": "New", "y": 100, "t": 388}], ("later", None)),       # a short label: first frame only
    ("Save", [{"text": "Save draft", "y": 100}], ("none", None)),
    ("Open new", [{"text": "New open", "y": 100}], ("none", None)),
    ("Open new", [{"text": "Open new", "y": 100}], ("above", 100)),
    # one word not common still needs the whole text; ui items only; a short item only; digits count
    ("Referrals", [{"text": "Referrals pending", "y": 100}], ("none", None)),
    ("Referrals", [{"text": "Referrals", "y": 100}], ("above", 100)),
    ("Open payer portal", [{"text": "Open payer portal", "y": 100, "kind": "data"}], ("none", None)),
    ("Open payer portal", [{"text": "please open the form on the payer portal within 5 days", "y": 100}],
     ("none", None)),
    ("Open payer portal", [{"text": "Open the payer portal now", "y": 100}], ("above", 100)),  # 2 words more
    ("Step 2", [{"text": "Step 1", "y": 100}], ("none", None)),
    ("Page 3 of 9", [{"text": "Page 1 of 9", "y": 100}], ("none", None)),
    ("Step 2", [{"text": "Step 2 of 4", "y": 100}], ("above", 100)),
    ("Open payer portal", [{"text": "Open payer portal 1 2 3", "y": 100}], ("above", 100)),  # no digits in the label
])
def test_recorded_fold_matches_words_on_the_entry_screen(tmp_path, label, items, want):
    assert reach.recorded_fold(_proj(tmp_path, items), "s025", label) == want


def test_recorded_fold_reads_the_clone_entry_page_screens_too(tmp_path):
    """No steps predecessor: the listed screens of the page holding the clone's control are the entry's screen."""
    root = _proj(tmp_path, [{"text": "Payer portal open", "y": 588}])
    (root / "clone" / "private" / "steps" / "S1_flow.md").unlink()
    assert reach.recorded_fold(root, "s025", "Open payer portal") == ("none", None)
    assert reach.recorded_fold(root, "s025", "Open payer portal", ["s004"]) == ("above", 588)


def test_recorded_fold_reads_the_entry_page_screens_only_without_steps(tmp_path):
    """The steps name the entry's screen (s004); another screen listed on the clone's page (a dialog
    or another type) is not where the recording shows the entry, so its match never counts."""
    root = _proj(tmp_path, [{"text": "Coverage", "y": 40}])
    pk = root / "clone" / "private" / "packets" / "s009"
    pk.mkdir(parents=True)
    pk.joinpath("packet.json").write_text(json.dumps({"seen_in": {"S1_flow": [[4.0, 40.0]]}, "checklist": [
        {"text": "Open payer portal", "box": [1, 100, 2, 112], "frame": "S1_flow/S1_flow_t00040", "kind": "ui"}]}))
    assert reach.recorded_fold(root, "s025", "Open payer portal", ["s004", "s009"]) == ("none", None)
    (root / "clone" / "private" / "steps" / "S1_flow.md").unlink()
    assert reach.recorded_fold(root, "s025", "Open payer portal", ["s004", "s009"]) == ("above", 100)


@pytest.mark.parametrize("view, want", [(0, ("above", 300)), (1, ("above", 300)), (2, ("later", None)),
                                         (3, ("later", None)), (4, ("later", None))])
def test_recorded_fold_counts_only_a_frame_as_loaded(tmp_path, view, want):
    """With frame files: the visit opens on the loaded view (t=40); the match is on a frame 6 s later (t=100), which
    the 0.5 s rule alone would reject. It counts when its pixels show the page as loaded (the same, or after typing
    in a field), never when the page scrolled, also under a header that stays put, nor when its top strip shows
    another view."""
    pytest.importorskip("PIL")
    pytest.importorskip("numpy")
    views = _views()
    root = _proj(tmp_path, [{"text": "Payer portal open", "y": 300, "t": 100}], {40: views[0], 100: views[view]})
    assert reach.recorded_fold(root, "s025", "Open payer portal") == want


def test_as_loaded_on_an_archived_recording():
    """Recorded frames of an archived build (masked: only ids and times): s010's visit in S2_workflow_2 opens at
    36.92 s; the frame at 36.9 s shows the page as loaded, the one at 38.8 s after a 220 px scroll."""
    src = ARCHIVE / "build-b" / "ws"
    if not (src / "clone" / "frames" / "S2_workflow_2").is_dir():
        pytest.skip("BENCH_CLONE_ARCHIVE not set or the archived build is missing")
    pk = json.loads((src / "clone" / "private" / "packets" / "s010" / "packet.json").read_text())
    assert reach.as_loaded(src, pk, "S2_workflow_2/S2_workflow_2_t00369")
    assert not reach.as_loaded(src, pk, "S2_workflow_2/S2_workflow_2_t00388")


def _item(recorded):
    return {"sids": ["s025"], "route": "/portal", "n": 2, "types": ["T11", "T12"], "parts": ["fold", "row"],
            "red": True, "fold": {"page": "/rec/r7/coverage", "y": 815, "label": "x", "recorded": recorded,
                                  "recorded_y": 588 if recorded == "above" else None}}


@pytest.mark.parametrize("recorded", ["none", "later", "above"])
def test_fix_first_and_warn_wording_never_keep_an_unknown_entry(recorded):
    it = _item(recorded)
    line = reach.fix_first_line({"fix_first": [{**it, "line": reach.fix_line(it)}]})
    if recorded == "none":
        assert NEUTRAL in line and KEEP not in line and SCROLLED in line
        assert NEUTRAL in reach.fold_reason(it["fold"]) and KEEP not in reach.fold_reason(it["fold"])
    elif recorded == "later":
        assert KEEP in line and KEEP in reach.fold_reason(it["fold"])
    else:
        assert "move the recorded entry above the fold" in line and "y≈588" in line


def test_archived_final_tree_later_entry_is_kept(tmp_path):
    """An archived build's final tree: the walk's entry into s025 sits at y=815. The recording shows an item
    with its label's words on s010 only after the user scrolled about 220 px (the clone matches the
    recording within a few px), so it is "later": the entry is kept, and no Fix-first line moves it above the fold."""
    import test_reach_visibility as t5  # noqa: PLC0415
    src = ARCHIVE / "build-b" / "ws"
    doc, out = t5._walk(tmp_path, "p2final", src, "HEAD")
    vis = doc["visibility"]
    it = next(i for i in vis.get("items") or vis["fix_first"] if i["sids"] == ["s025"])
    f = it["fold"]
    assert f["y"] >= 720 and f["recorded"] == "later", f["recorded"]
    if (src / "clone" / "private" / "steps").is_dir():
        assert reach.recorded_fold(src, "s025", f["label"], []) == ("later", None)   # recomputed, masked
    for i in doc["visibility"]["fix_first"]:
        if "s025" in i["sids"]:
            assert "move the recorded entry above the fold" not in i["line"] and KEEP in i["line"]
    assert "s025 at" not in doc["visibility"].get("fix_first_line", "") or \
        "move the recorded entry above the fold" not in doc["visibility"]["fix_first_line"]
    warn = [ln for ln in out if ln.startswith("WARN below the fold: s025 ")]
    assert warn and KEEP in warn[0], warn
    assert HINT in warn[0] and not re.search(r"\bmov", warn[0], re.I)     # the inert recorded control
    assert not any(ln.startswith("RED below the fold: s025 ") for ln in out)


# ---------------------------------------------------------------- fanout --fix carries the scoreboard state
def _git(r, *a):
    return subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", *a], cwd=r, capture_output=True,
                          text=True, check=True).stdout.strip()


FF = ("RED Fix first: (1) s002 at /items/7: one fix makes 1 recorded type(s) visible (T02): move the recorded entry "
      "above the fold: the recording shows its control at y≈400 in the first screen, the clone at y=900 on /, below "
      "the first 720 px")


def _fanproj(tmp_path) -> Path:
    """T01 (s001 at /) holds the entry into T02 (s002, /items/:id) below the fold; T03 (s003, /other) is unrelated."""
    r = tmp_path / "ws"
    pv = r / "clone" / "private"
    (pv / "brief").mkdir(parents=True)
    (pv / "brief.md").write_text("".join(f"- T0{k} · workflow · 1 screen(s) · x\n" for k in (1, 2, 3)))
    for k in (1, 2, 3):
        (pv / "brief" / f"T0{k}.md").write_text(f"# T0{k}: a type, 1 recorded screen(s): s00{k}\n\n### s00{k} · x\n")
    (r / "clone" / "trace").mkdir(parents=True)
    (r / "clone" / "trace" / "screens.md").write_text("s001 | / | start\ns002 | /items/:id | item\ns003 | /other | o\n")
    (r / "app" / "screens").mkdir(parents=True)
    for k, rt in ((1, "/"), (2, "/items/:id"), (3, "/other")):
        (r / "app" / "screens" / f"g{k}.js").write_text(f"// T0{k}\nbench.screen({{path: '{rt}'}});\n")
    (pv / "fanout").mkdir()
    (pv / "fanout" / "groups.json").write_text(json.dumps({"g1": ["T01"], "g2": ["T02"], "g3": ["T03"]}))
    (r / ".gitignore").write_text("clone/private/\nclone/evidence/\n")
    _git(r, "init", "-q")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "init")
    head = _git(r, "rev-parse", "HEAD")
    ev = r / "clone" / "evidence"
    ev.mkdir(parents=True)
    it = {"sids": ["s002"], "route": "/items/7", "types": ["T02"], "n": 1, "parts": ["fold"], "workflow": True,
          "red": True, "fold": {"page": "/", "y": 900, "label": "x", "recorded": "above", "recorded_y": 400}}
    (ev / f"built-{head}.json").write_text(json.dumps({
        "head": head, "types": {t: {"built": True, "share": 1.0} for t in ("T01", "T02", "T03")},
        "visibility": {"screens": {"s001": {"class": "visible", "needs": [], "route": "/"},
                                   "s002": {"class": "below the fold", "needs": ["fold"], "route": "/items/7"},
                                   "s003": {"class": "visible", "needs": [], "route": "/other"}},
                       "fix_first": [it], "fix_first_line": FF}}))
    f = ev / "reach-0.log"
    f.write_text(f"reach: ...\n{FF}\n")
    os.utime(f, (time.time() - 50, time.time() - 50))
    return r


def test_fix_brief_carries_fix_first_floor_and_walk_class(tmp_path, monkeypatch, capsys):
    import fanout  # noqa: PLC0415
    import scoreboard  # noqa: PLC0415
    r = _fanproj(tmp_path)
    monkeypatch.setattr(fanout, "live_units", lambda root: {})
    monkeypatch.setattr(fanout, "open_types", lambda root: {"T01", "T02", "T03"})
    floor = [x["type"] for x in scoreboard.look_floor(scoreboard.collect(r))]
    assert set(floor) == {"T01", "T02", "T03"}                  # no compare scores: every single-screen type is open
    assert fanout.main([str(r), "--fix"]) == 0
    b = {g: (r / "clone" / "private" / "fanout" / f"fix-{g}.md").read_text() for g in ("g1", "g2", "g3")}
    entry = "(1) s002 at /items/7"
    assert entry in b["g1"] and "Fix first (newest reach walk; RED)" in b["g1"]   # the entry sits on g1's page /
    assert entry not in b["g2"] and "Fix first (" not in b["g2"]   # its target's unit cannot move g1's control
    assert "- s002 is waiting on fix-g1's entry fix; nothing for you to move." in b["g2"]
    assert entry not in b["g3"] and "Fix first (" not in b["g3"] and "waiting on" not in b["g3"]
    for g, k in (("g1", 1), ("g2", 2), ("g3", 3)):
        assert f"- Look floor: s00{k} (T0{k})" in b[g]
        assert f"s00{k} {'below the fold' if k == 2 else 'visible'}" in b[g]
        assert "Open on the scoreboard when this brief was written" in b[g]
        assert "listed above under \"Open on the scoreboard\"" in b[g]
        assert "and take every line that names one of your types" not in b[g]
        # the never-move guard covers the whole section, and a walk class is never an item to fix
        assert "a screen whose walk class is not visible" not in b[g]
        assert ("For everything in that section and in the scoreboard: never reorder recorded rows, never add an "
                "entry the recording lacks, and never move an entry above the fold unless a RED line says the "
                "recording shows it there as the screen loads") in b[g]
        assert "for reference and not an item to fix" in b[g]
        assert all(f"- Look floor: s00{j}" not in b[g] for j in (1, 2, 3) if j != k)
    assert not re.search(r"\breorder", b["g1"].split("## Deliverable")[0])


T = {"T01": {"screens": ["s001"]}, "T02": {"screens": ["s002"]}, "T03": {"screens": ["s003"]},
     "T04": {"screens": ["s004"]}}
ROUTES = {"s001": "/", "s002": "/items/:id", "s003": "/other", "s004": "/list/:id"}
UNITS = {"g1": ["T01"], "g2": ["T02"], "g3": ["T03"], "g4": ["T04"]}


def _lines(line: str, g: list[str], **d):
    import fanout  # noqa: PLC0415
    return "\n".join(fanout.board_lines({"fix_first": {"line": line, "item": "s002"}, "rows": [], **d}, g, T, ROUTES,
                                        UNITS))


@pytest.mark.parametrize("vis, shown", [("visible", False), ("below the fold", True)])
def test_fix_brief_drops_the_entry_once_ff_live_says_it_no_longer_counts(vis, shown):
    """From finish-15 on, a Fix-first entry counts only while its type has no visible screen (scoreboard.ff_live)."""
    out = _lines(FF, ["T01"], finish15=True, rows=[{"sid": "s002", "type": "T02", "vis": vis, "reach": "-"}])
    assert ("(1) s002 at /items/7" in out) is shown


@pytest.mark.parametrize("recorded", ["none", "later"])
def test_below_the_fold_entry_hint_names_the_recorded_control_never_a_move(recorded):
    """A recorded entry below the fold is kept, and the screen behind it may be reached through the form's recorded
    primary button. The WARN reason, and the Fix-first line that carries the entry, point the builder at such a
    control, keep the entry, and never say move."""
    it = {**_item(recorded), "parts": ["fold"]}
    reason = reach.fold_reason(it["fold"])
    line = reach.fix_first_line({"fix_first": [{**it, "line": reach.fix_line(it)}]})
    assert HINT in reason and HINT in line
    assert not re.search(r"\bmov", reason, re.I) and not re.search(r"\bmov", line, re.I)
    assert "keep" in reason and "move the recorded entry above the fold" not in line
    assert HINT not in reach.fix_line(_item("above"))     # the recording shows it on load: that line moves it
