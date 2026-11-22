"""Screen-list completeness: every brief type is listed in screens.md before the first task (a single-screen type,
such as a second app's sign-in, drawn from memory with no screens.md row is never seen by any check), --fast scores
the look of single-screen types, and a single-screen type measured below its look floor is open for the background lane."""
import os
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
SCRIPTS = BC / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(BC / "hooks"))
sys.path.insert(0, str(SCRIPTS))
import look_guard  # noqa: E402
import post_tool  # noqa: E402
import quick_check as qc  # noqa: E402
import scoreboard as sb  # noqa: E402

# BENCH_CLONE_ARCHIVE: a directory of archived builds (build-a, build-b, build-c, each with its ws/); the tests
# that read one skip when the variable is unset or the build is missing.
ARCH_TREE = Path(os.environ.get("BENCH_CLONE_ARCHIVE") or "/nonexistent") / "build-c" / "ws"


def git(r, *a):
    return subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", *a], cwd=r, capture_output=True,
                          text=True, check=True).stdout.strip()


def _brief(r: Path, types: dict[str, list[str]]):
    pv = r / "clone" / "private"
    (pv / "brief").mkdir(parents=True, exist_ok=True)
    (pv / "brief.md").write_text("".join(f"- {t} · workflow · {len(s)} screen(s) · x\n" for t, s in types.items()))
    for t, sids in types.items():
        (pv / "brief" / f"{t}.md").write_text(f"# {t}\n\n" + "".join(f"### {s} · workflow · {t}\n" for s in sids))


# ---------------------------------------------------------------- 1. screen-list completeness
@pytest.mark.parametrize("lines,want", [
    ("", "lists no screen"),                                           # no list at all: the old refusal
    ("s001 | / | start\n", "T02 (s002, s003)"),                        # one line no longer satisfies the gate
    ("s001 | / | start\ns003 | /items/7 | item\n", None),              # one screen of each type is enough
    ("s001 | / | start\ns002 | (no route) | item\n", "T02 (s002, s003)"),  # a line without a route is not listed
    ("start | / | s001\nitem | `/items/7` | s002\n", None),            # id anywhere on the line, route in backticks
])
def test_b8_every_brief_type_needs_a_listed_screen(tmp_path, lines, want):
    r = tmp_path / "ws"
    _brief(r, {"T01": ["s001"], "T02": ["s002", "s003"], "T03": []})   # T03 lists no screen: never asked for
    (r / "clone" / "trace").mkdir(parents=True)
    (r / "clone" / "trace" / "screens.md").write_text(lines)
    task = r / "clone" / "tasks" / "t1.json"
    why = look_guard.no_screens_refusal(r, task)
    if want is None:
        assert why is None
    else:
        assert why and want in why and "T03" not in why and "T01 (" not in why
    # the live channel: PreToolUse on a Write and on a shell redirect both meet it
    via_write = look_guard.tool_refusal("Write", {"file_path": str(task), "content": "{}"}, str(r), r)
    via_bash = look_guard.bash_refusal(f"cat > {task} <<'EOF'\n{{}}\nEOF", str(r), r)
    for w in (via_write, via_bash):
        assert (w is None) if want is None else (w and want in w)


def test_b8_never_refuses_an_edit_of_an_existing_task(tmp_path):
    r = tmp_path / "ws"
    _brief(r, {"T01": ["s001"], "T02": ["s002"]})
    (r / "clone" / "trace").mkdir(parents=True)
    (r / "clone" / "trace" / "screens.md").write_text("s001 | / | start\n")
    (r / "clone" / "tasks").mkdir(parents=True)
    (r / "clone" / "tasks" / "t1.json").write_text("{}")
    assert look_guard.no_screens_refusal(r, r / "clone" / "tasks" / "t1.json") is None
    assert "T02 (s002)" in look_guard.no_screens_refusal(r, r / "clone" / "tasks" / "t2.json")


@pytest.mark.skipif(not ARCH_TREE.is_dir(), reason="BENCH_CLONE_ARCHIVE not set or the archived build is missing")
def test_a_screen_list_missing_a_type_is_refused_and_one_write_clears_it(tmp_path):
    """A build with 25 types: a one-line screens.md (the sign-in left out) is refused naming the sign-in's type; one write
    listing a screen of every named type clears it (never a trap)."""
    w = tmp_path / "ws"
    shutil.copytree(ARCH_TREE / "clone" / "private" / "brief", w / "clone" / "private" / "brief")
    shutil.copy(ARCH_TREE / "clone" / "private" / "brief.md", w / "clone" / "private" / "brief.md")
    (w / "clone" / "trace").mkdir(parents=True)
    sm = w / "clone" / "trace" / "screens.md"
    sm.write_text("s001 | / | start\n")
    gone = look_guard.unlisted_types(w, sm.read_text())
    assert len(gone) == 24 and "T11" in {t for t, _ in gone}
    why = look_guard.no_screens_refusal(w, w / "clone" / "tasks" / "t1.json")
    assert "24 recorded type(s)" in why
    sm.write_text("s001 | / | start\n" + "".join(f"{s[0]} | /r{i} | x\n" for i, (_, s) in enumerate(gone)))
    assert look_guard.no_screens_refusal(w, w / "clone" / "tasks" / "t1.json") is None


# ---------------------------------------------------------------- 2. --fast scores single-screen looks
def _fast_proj(tmp_path):
    r = tmp_path / "ws"
    _brief(r, {"T01": ["s001"], "T02": ["s002"], "T03": ["s003", "s004"], "T04": ["s005"], "T05": ["s006"]})
    (r / "clone" / "trace").mkdir(parents=True)
    (r / "clone" / "trace" / "screens.md").write_text(
        "s001 | / | start\ns002 | /login | sign-in\ns003 | /a | a\ns004 | /b | b\ns005 | /c | c\n")  # s006 unlisted
    (r / "app").mkdir()
    (r / "app" / "app.js").write_text("// T01\n// T02\n// T03\n")
    (r / "clone" / "private" / "ceilings.json").write_text(json.dumps({"s002": {"look": .8}}))
    git(r, "init", "-q")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "init")
    return r


@pytest.fixture
def fake_shots(monkeypatch):
    import compare_sheet as cs
    shot: list[list[str]] = []
    vis = {"s001": .70, "s002": .20, "s005": .50}

    def shoot(base, items, out, root=None):
        shot.append([s for s, _ in items])
        return {s: {"png": out / f"clone_{s}.png", "text": "", "elements": 9} for s, _ in items}

    def score(root, items, shots, frames=None):
        return {s: {"route": rt, "look": vis.get(s, .6), "layout": vis.get(s, .6), "colour": vis.get(s, .6),
                    "text": None, "stub": None} for s, rt in items}
    monkeypatch.setattr(cs, "shoot", shoot)
    monkeypatch.setattr(cs, "score_screens", score)
    monkeypatch.setattr(cs, "best_frames", lambda *a, **k: {})
    return shot


def test_fast_scores_single_screen_types_missing_then_stale(tmp_path, fake_shots):
    r = _fast_proj(tmp_path)
    v, lines = qc.single_look_step(r, "http://x", limit=2)
    # no score first; s003/s004 are one two-screen type (not the start page): never; s006 has no screens.md line
    assert fake_shots == [["s001", "s002"]] and v == "WARN"
    assert any("s002 (T02) visual 0.20 under its floor 0.48" in ln for ln in lines)   # max(.45, .6 x .8)
    assert any("1 more wait" in ln for ln in lines) and not any("s001 (T01)" in ln for ln in lines)
    sc = json.loads((r / "clone" / "private" / "compare" / "scores.json").read_text())
    assert sc["s002"]["app_sig"] == qc.app_sig(r)
    qc.single_look_step(r, "http://x", limit=2)
    assert fake_shots[-1] == ["s005"]            # the one left; the scored ones are current
    assert qc.single_look_step(r, "http://x") == ("GREEN", []) and len(fake_shots) == 2   # nothing to score: no shot
    (r / "app" / "app.js").write_text("// T01\n// T02\n// T03\n// changed\n")
    qc.single_look_step(r, "http://x", limit=5)
    assert sorted(fake_shots[-1]) == ["s001", "s002", "s005"]   # app changed: every single-screen look is stale


def test_fast_runs_the_single_screen_look_and_a_failure_never_fails_it(tmp_path, monkeypatch):
    src = (SCRIPTS / "quick_check.py").read_text()
    body = src.split("def main(", 1)[1]
    assert 'if a.fast:' in body and 'timed("look_single", single_look_safe, root, base)' in body
    monkeypatch.setattr(qc, "single_look_step", lambda *a: (_ for _ in ()).throw(RuntimeError("no browser")))
    assert qc.single_look_safe(tmp_path, "http://x")[0] == "WARN"


# ---------------------------------------------------------------- 3. the background lane: below-floor single-screen types are open
def _lane_proj(tmp_path, scores):
    r = tmp_path / "ws"
    _brief(r, {"T01": ["s001"], "T02": ["s002"], "T03": ["s003"], "T04": ["s004"]})
    (r / "clone" / "trace").mkdir(parents=True)
    (r / "clone" / "trace" / "screens.md").write_text("s001 | / | a\ns002 | /login | b\ns003 | /c | c\ns004 | /d | d\n")
    (r / "app").mkdir()
    (r / "app" / "app.js").write_text("// T01 T02 T03 T04\n")
    pv = r / "clone" / "private"
    (pv / "fanout").mkdir(parents=True)
    (pv / "fanout" / "groups.json").write_text(json.dumps({"g1": ["T01", "T02"], "g2": ["T03"], "g3": ["T04"]}))
    (pv / "compare").mkdir()
    (pv / "compare" / "scores.json").write_text(json.dumps(scores))
    (r / ".gitignore").write_text("clone/private/\nclone/evidence/\n")
    git(r, "init", "-q")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "init")
    head = git(r, "rev-parse", "HEAD")
    (r / "clone" / "evidence").mkdir(parents=True)
    (r / "clone" / "evidence" / f"built-{head}.json").write_text(json.dumps({
        "head": head, "types": {t: {"built": True, "share": 1.0} for t in ("T01", "T02", "T03", "T04")},
        "visibility": {"screens": {s: {"class": "visible"} for s in ("s001", "s002", "s003", "s004")}}}))
    return r


def _sc(v, look):
    return {"look": look, "layout": v, "colour": v, "text": None}


def test_lane_names_every_single_screen_type_below_its_floor(tmp_path):
    # s002 and s003 below the .45 visual floor with looks AT their target (the old open rule missed both); s001 passes;
    # s004 has no score yet: not open (quick_check --fast scores it first)
    r = _lane_proj(tmp_path, {"s001": _sc(.7, .7), "s002": _sc(.2, .6), "s003": _sc(.3, .6)})
    d = sb.collect(r)
    assert sb.open_types(d) == ["T02", "T03"]
    lane = post_tool.lane_line(r, d, sb, claims={})
    assert "g1 (T02)" in lane and "g2 (T03)" in lane and "g3" not in lane
    # Next still ranks only the worst floor item ahead of the rest
    rk = [c[2] for c in sb._ranked(d)]
    floors = [x for x in rk if x.startswith("floor:")]
    assert floors[0] == "floor:s004"   # unscored first
    assert rk.index("floor:s002") < rk.index("floor:s003")


def test_lane_stays_quiet_when_every_single_screen_type_is_at_its_floor(tmp_path):
    r = _lane_proj(tmp_path, {s: _sc(.7, .7) for s in ("s001", "s002", "s003", "s004")})
    d = sb.collect(r)
    assert sb.open_types(d) == [] and post_tool.lane_line(r, d, sb, claims={}) == ""


# ---------------------------------------------------------------- the look floor, Not built types, failed renders
def test_floor_spares_good_screens_and_catches_a_sparse_one(tmp_path):
    """The floor is .6 x ceiling: a screen at visual .74 under a .87 ceiling passes, a sparse sign-in (.39) does not
    (at .9 x ceiling even good single screens would sit under their floor and get the redraw text)."""
    assert sb.FLOOR_CEIL == 0.60
    f = lambda v, c: {"visual": v, "floor": max(sb.LOOK_FLOOR, sb.FLOOR_CEIL * c), "look": .5, "look_t": .6}  # noqa: E731
    assert not sb.below_floor(f(.74, .87)) and not sb.below_floor(f(.55, .79))
    assert sb.below_floor(f(.39, .72)) and sb.below_floor(f(.075, .72)) and not sb.below_floor(f(None, .72))


def test_fanout_redraw_text_only_for_below_floor_screens(tmp_path):
    """The lowf string goes to a below-floor screen only and
    says fill what is missing and keep what matches, never redraw the whole screen."""
    import fanout
    r = _lane_proj(tmp_path, {"s001": _sc(.7, .7), "s002": _sc(.2, .6), "s003": _sc(.7, .7)})
    d = sb.collect(r)
    lines = fanout.board_lines(d, ["T01", "T02"], {"T01": {"screens": ["s001"]}, "T02": {"screens": ["s002"]}, "T03": {"screens": ["s003"]}, "T04": {"screens": ["s004"]}}, {"s001": "/", "s002": "/login", "s003": "/c", "s004": "/d"})
    txt = "\n".join(lines)
    assert "s002: a single-screen type below its look floor" in txt and "Keep what already matches" in txt
    assert "s001" not in txt.split("a single-screen type below its look floor")[0].split("\n")[-1]
    lines3 = fanout.board_lines(d, ["T03"], {"T01": {"screens": ["s001"]}, "T02": {"screens": ["s002"]}, "T03": {"screens": ["s003"]}, "T04": {"screens": ["s004"]}}, {"s001": "/", "s002": "/login", "s003": "/c", "s004": "/d"})
    assert "below its look floor" not in "\n".join(lines3)


def test_b8_honours_a_not_built_line(tmp_path):
    """A type STATUS.md names Not built with a reason needs no route in screens.md."""
    r = tmp_path / "ws"
    _brief(r, {"T01": ["s001"], "T02": ["s002"]})
    (r / "clone" / "trace").mkdir(parents=True)
    (r / "clone" / "trace" / "screens.md").write_text("s001 | / | start\n")
    task = r / "clone" / "tasks" / "t1.json"
    assert "T02 (s002)" in (look_guard.no_screens_refusal(r, task) or "")
    (r / "STATUS.md").write_text("# Status\nNot built: T02 (the recording shows it only as a closed dialog)\n")
    assert look_guard.no_screens_refusal(r, task) is None


def test_fast_retries_an_unrendered_screen_only_after_an_app_change(tmp_path, monkeypatch):
    """A render that fails is a WARN (never GREEN 'scored'), and is not retried until app/ changes."""
    import compare_sheet as cs
    r = _fast_proj(tmp_path)
    shot = []
    monkeypatch.setattr(cs, "shoot", lambda base, items, out, root=None: shot.append([s for s, _ in items]) or {})
    monkeypatch.setattr(cs, "score_screens", lambda *a, **k: {})
    monkeypatch.setattr(cs, "best_frames", lambda *a, **k: {})
    v, lines = qc.single_look_step(r, "http://x", limit=5)
    assert v == "WARN" and "rendered" in lines[0] and len(shot) == 1
    assert qc.single_look_step(r, "http://x", limit=5) == ("GREEN", []) and len(shot) == 1
    (r / "app" / "app.js").write_text("// changed\n")
    qc.single_look_step(r, "http://x", limit=5)
    assert len(shot) == 2
