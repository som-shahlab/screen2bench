"""Escalation of a stuck Fix-first entry to its ENTRY type's fix unit, a re-walk after the entry's file changed, the
final walk at the close-out, the single-screen look floor, and no reach verdict (DONE guard + block line). The
Fix-first exception for invisible types is covered by test_post_check_block.py::test_loss_p2_2_*."""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(BC / "hooks"))
sys.path.insert(0, str(BC / "skills" / "clone-from-videos" / "scripts"))
import post_tool  # noqa: E402
import scoreboard as sb  # noqa: E402

# BENCH_CLONE_ARCHIVE: a directory of archived builds (build-a, build-b, build-c, each with its ws/); the tests
# that read one skip when the variable is unset or the build is missing.
ARCH_TREE = Path(os.environ.get("BENCH_CLONE_ARCHIVE") or "/nonexistent") / "build-c" / "ws"


def git(r, *a):
    return subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", *a], cwd=r, capture_output=True,
                          text=True, check=True).stdout.strip()


# ---------------------------------------------------------------- a project whose s002 entry sits below the fold on /
def _proj(tmp_path, walks=3, item_types=("T02",), fold=True, parts=("fold",), steps=False, route="/items/7"):
    """T01 (s001, '/', app/screens/g1.js) holds the entry control into T02 (s002, /items/:id, g2.js) below the fold."""
    r = tmp_path / "ws"
    pv = r / "clone" / "private"
    (pv / "brief").mkdir(parents=True)
    (pv / "brief.md").write_text("- T01 · workflow · 1 screen(s) · x\n- T02 · workflow · 1 screen(s) · x\n")
    for t, s in (("T01", "s001"), ("T02", "s002")):
        (pv / "brief" / f"{t}.md").write_text(f"# {t}\n\n### {s} · workflow · {t}\n")
    (r / "clone" / "trace").mkdir(parents=True)
    (r / "clone" / "trace" / "screens.md").write_text("s001 | / | start\ns002 | /items/:id | item\n")
    (r / "app" / "screens").mkdir(parents=True)
    (r / "app" / "screens" / "g1.js").write_text("// T01\nbench.screen({path: '/'});\n")
    (r / "app" / "screens" / "g2.js").write_text("// T02\nbench.screen({path: '/items/:id'});\n")
    (pv / "fanout").mkdir()
    (pv / "fanout" / "groups.json").write_text(json.dumps({"g1": ["T01"], "g2": ["T02"]}))
    if steps:   # the recording opens s002 from s001
        (pv / "steps").mkdir()
        (pv / "steps" / "V1.md").write_text("1. t=0:01 · s001 · start\n2. t=0:04 · s002 · item\n")
    (r / ".gitignore").write_text("clone/private/\nclone/evidence/\n")
    git(r, "init", "-q")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "init")
    head = git(r, "rev-parse", "HEAD")
    ev = r / "clone" / "evidence"
    ev.mkdir(parents=True)
    it = {"sids": ["s002"], "route": route, "types": list(item_types), "n": len(item_types), "parts": list(parts),
          "fold": {"page": "/", "y": 900, "label": "x", "recorded": "above", "recorded_y": 400} if fold else None,
          "workflow": True, "red": True, "line": "RED s002 at /items/7: ..."}
    (ev / f"built-{head}.json").write_text(json.dumps({
        "head": head, "types": {"T01": {"built": True, "share": 1.0}, "T02": {"built": True, "share": 1.0}},
        "visibility": {"screens": {"s001": {"class": "visible", "needs": [], "route": "/"},
                                   "s002": {"class": "below the fold", "needs": ["fold"], "route": "/items/7"}},
                       "fix_first": [it], "fix_first_line": "RED Fix first: (1) s002 at /items/7: ..."}}))
    for k in range(walks):
        f = ev / f"reach-{k}.log"
        f.write_text("reach: ...\nRED Fix first: (1) s002 at /items/7: ...\n")
        os.utime(f, (time.time() - 100 + k, time.time() - 100 + k))
    return r


@pytest.mark.parametrize("walks,item_types,parts,steps,esc", [
    (3, ("T02",), ("fold",), False, "T01"),          # stuck 3 walks, entry file unchanged -> the ENTRY type T01
    (2, ("T02",), ("fold",), False, ""),             # 2 walks: still promoted as Fix first, not escalated
    (3, ("T01", "T02"), ("fold",), False, ""),       # the entry's type is one the fix makes visible: never that type
])
def test_b2_escalation_to_the_entry_type(tmp_path, walks, item_types, parts, steps, esc):
    r = _proj(tmp_path, walks=walks, item_types=item_types, fold="fold" in parts, parts=parts, steps=steps)
    d = sb.collect(r)
    assert d["fix_first"]["walks"] == walks
    assert sb.ff_escalated(d).get("type", "") == esc
    assert ("T01" in sb.open_types(d)) is bool(esc)       # T01 is visible, scored nothing, no critic: open only by escalation
    assert ("Fix first, escalated to T01" in sb.render(d)) is bool(esc)
    if esc:
        assert sb.ff_escalated(d)["files"] == ["app/screens/g1.js"]


def test_b2_escalation_reaches_the_lane_line_and_fanout_fix(tmp_path, monkeypatch, capsys):
    r = _proj(tmp_path)
    d = sb.collect(r)
    import holds
    monkeypatch.setattr(sb, "room_min", lambda root: 60.0)
    line = post_tool.lane_line(r, d, sb, claims={})
    assert "g1 (T01)" in line and "carries the Fix first entry for s002" in line and "app/screens/g1.js" in line
    import fanout
    monkeypatch.setattr(fanout, "live_units", lambda root: {})
    fanout.main([str(r), "--fix"])
    out = capsys.readouterr().out
    assert "- fix-g1:" in out and "skipped" not in out.split("- fix-g1:")[1].split("\n")[0]
    brief = (r / "clone" / "private" / "fanout" / "fix-g1.md").read_text()
    assert "0. First, the scoreboard's open items" in brief and "Fix first entry" in brief
    opened = brief.split("Open on the scoreboard")[1]   # the escalated entry itself, in the unit's items
    assert "escalated to you" in opened and "s002" in opened and "app/screens/g1.js" in opened
    del holds


# ---------------------------------------------------------------- re-walk after the entry's file changes
@pytest.mark.parametrize("how,locked,want", [
    ("uncommitted", False, True), ("committed", False, True), ("uncommitted", True, False), ("none", False, False)])
def test_b3_rewalk_armed_by_a_change_to_the_entry_file(tmp_path, how, locked, want):
    r = _proj(tmp_path, walks=1)
    if how != "none":
        (r / "app" / "screens" / "g1.js").write_text("// T01\nbench.screen({path: '/'}); // entry moved up\n")
    if how == "committed":
        git(r, "commit", "-qam", "move")
    fh = None
    if locked:   # a walk running holds reach.single_flight's flock
        (r / "clone" / "private" / "reach.lock").write_text("123")
        fh = open(r / "clone" / "private" / "reach.lock", "a+")
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        d = sb.collect(r)
        its = [c for c in sb._ranked(d) if c[0] in ("rewalk", "fixfirst")]
    finally:
        if fh:
            fh.close()
    assert sum(c[0] == "rewalk" for c in its) == (1 if want else 0)
    if want:
        assert "reach.py" in its[0][4] and "run_in_background" in its[0][4] and "app/screens/g1.js" in its[0][4]
        assert not any(c[0] == "fixfirst" for c in its)      # the re-walk stands in for the fix item
        assert not sb.ff_escalated(dict(d, fix_first=dict(d["fix_first"], walks=3)))   # a changed entry never escalates


def test_walk_running_releases_its_probe(tmp_path):
    p = tmp_path / "clone" / "private"
    p.mkdir(parents=True)
    (p / "reach.lock").write_text("")
    assert sb.walk_running(tmp_path) is False
    with open(p / "reach.lock", "a+") as fh:   # the probe left no lock behind: an exclusive lock still succeeds
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)


# ---------------------------------------------------------------- final walk at the close-out
from test_build_hold import root  # noqa: E402,F401
import build_hold  # noqa: E402

CLOSE = "would end the run with no State: DONE line"
GAP = "lacks a completed reach walk on the final app tree"
STATUS_LINE = "`no walk on the final tree` under Complete: no"


def _budget(r, minutes):
    (r / ".budget.json").write_text(json.dumps({"spent_usd": 2.0, "cap_usd": 9.0, "minutes": minutes, "cap_min": 100}))


def _walk_on_head(r):
    head = git(r, "rev-parse", "HEAD")
    ev = r / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / f"built-{head}.json").write_text(json.dumps({"head": head, "types": {"T01": {"built": True}}}))


@pytest.mark.parametrize("minutes,reserved,walk,dirty,want", [
    (95, False, False, False, GAP),           # late, room left (before the hard cap): the gap and the command
    (40, True, False, False, STATUS_LINE),    # the last block: yields, STATUS line
    (100, False, False, False, STATUS_LINE),  # the hard cap: yields, STATUS line
    (95, False, True, False, None),           # a walk on HEAD and no app change since: nothing
    (95, False, True, True, GAP),             # a walk on HEAD but app/ changed since: not the final tree
])
def test_b4_close_out_names_the_final_walk(root, minutes, reserved, walk, dirty, want):  # noqa: F811
    _budget(root, minutes)
    if walk:
        _walk_on_head(root)
    if dirty:
        (root / "app").mkdir(exist_ok=True)
        (root / "app" / "x.js").write_text("// T01\n")
    out = build_hold.closeout_stop(root, {"transcript_path": ""}, reserved=reserved)
    assert CLOSE in out
    for x in (GAP, STATUS_LINE):
        if x != want:
            assert x not in out or (x == STATUS_LINE and want == GAP)   # the gap text names the STATUS line as fallback
    if want:
        assert want in out
    if want == GAP:
        assert "reach.py" in out and "run_in_background" in out
    if want is None:
        assert GAP not in out and "no walk on the final tree" not in out


# ---------------------------------------------------------------- single-screen look floor
def _row(sid, t, layout, colour, look, ceil=None, route="", reach="yes", wf=True, look_t=0.57):
    return {"sid": sid, "type": t, "wf": wf, "reach": reach, "share": 1.0, "vis": "", "look": look, "text": None,
            "layout": layout, "colour": colour, "stub": False, "look_t": look_t, "text_t": 0.9, "struct": 0,
            "critic": 0, "route": route, "ceil": ceil}


@pytest.mark.parametrize("rows,want", [
    ([_row("s001", "T01", .40, .40, .60)], ["s001"]),                 # visual .40 < .45
    ([_row("s001", "T01", .60, .60, .60)], []),                       # at floor and target
    ([_row("s001", "T01", None, None, None)], ["s001"]),              # no score
    ([_row("s001", "T01", .47, .47, .60, ceil=.85)], ["s001"]),       # .47 < .6 x .85 = .51
    ([_row("s001", "T01", .60, .60, .50)], ["s001"]),                 # look below its target
    ([_row("s001", "T01", .3, .3, .3), _row("s002", "T01", .3, .3, .3)], []),          # two screens, not the start
    ([_row("s001", "T01", .3, .3, .3, route="/"), _row("s002", "T01", .7, .7, .7)], []),  # start page: best passes
    ([_row("s001", "T01", .3, .3, .3, route="/"), _row("s002", "T01", .4, .4, .6)], ["s002"]),
    ([_row("s001", "T01", None, None, None, reach="-")], []),         # no code: the reach items cover it
])
def test_b7_look_floor(rows, want):
    assert [f["sid"] for f in sb.look_floor({"rows": rows})] == want


def test_b7_floor_ranks_right_after_the_top_fix_first(tmp_path):
    from test_post_check_block import _d
    rows = [_row("s001", "T01", .3, .3, .3), _row("s003", "T03", None, None, None),
            _row("s004", "T04", .6, .6, .6), _row("s005", "T04", .6, .6, .6)]
    d = _d(tmp_path, rows=rows, fix_first={"item": "s004", "line": "RED Fix first: s004", "file": "r.log", "walks": 1})
    its = [c[2] for c in sb._ranked(d)]
    k = its.index("fixfirst:s004")
    assert its[k + 1] == "floor:s003" and k + 1 < its.index("tasks")   # no score first, then the task check
    assert "floor:s001" in its and its.index("floor:s001") > its.index("tasks")   # the rest after the task work
    assert "proxy" in next(c[4] for c in sb._ranked(d) if c[2] == "floor:s003")


@pytest.mark.skipif(not ARCH_TREE.is_dir(), reason="BENCH_CLONE_ARCHIVE not set or the archived build is missing")
def test_floor_items_and_no_verdict_gap_on_an_archived_tree(tmp_path):
    """A sparse build (sparse sign-in, no compare score, no reach verdict): every single-screen type gets a floor item, the
    no-verdict DONE gap counts every screen, the block carries the no-verdict line."""
    w = tmp_path / "ws"
    shutil.copytree(ARCH_TREE / "clone" / "private" / "brief", w / "clone" / "private" / "brief")
    shutil.copy(ARCH_TREE / "clone" / "private" / "brief.md", w / "clone" / "private" / "brief.md")
    shutil.copy(ARCH_TREE / "clone" / "private" / "ceilings.json", w / "clone" / "private" / "ceilings.json")
    shutil.copytree(ARCH_TREE / "app", w / "app")
    (w / "clone" / "evidence").mkdir()
    d = sb.collect(w)
    single = {t for t in {r["type"] for r in d["rows"]} if sum(r["type"] == t for r in d["rows"]) == 1}
    built = {r["type"] for r in d["rows"] if r["reach"] != "-"}
    fl = sb.look_floor(d)
    assert single & built and {f["type"] for f in fl} == single & built and all(f["visual"] is None for f in fl)
    assert d["no_verdict"] and len(sb.objective_gaps(d)["unreached"]) == len(d["rows"])


# ---------------------------------------------------------------- no reach verdict
def test_b8_no_verdict_counts_every_screen_for_the_done_guard(tmp_path):
    rows = [_row("s001", "T01", .6, .6, .6, reach="code"), _row("s002", "T02", .6, .6, .6, reach="-")]
    d = {"rows": rows, "flows": [], "seed": {"n": 0}, "n_tasks": 0}
    assert [r["sid"] for r in sb.objective_gaps(dict(d, no_verdict=True))["unreached"]] == ["s002", "s001"]
    assert [r["sid"] for r in sb.objective_gaps(dict(d, no_verdict=False))["unreached"]] == ["s002"]


@pytest.mark.parametrize("walked", [False, True])
def test_b8_block_line_only_without_any_walk(tmp_path, monkeypatch, walked):
    r = _proj(tmp_path, walks=1)
    import opening
    monkeypatch.setattr(opening, "live_claims", lambda root: {})
    if not walked:
        for f in (r / "clone" / "evidence").glob("built-*.json"):
            f.unlink()
    out = post_tool.check_block(r, {"tool_name": "Bash", "tool_input": {"command": "x"}})
    assert out and ("RED no reach verdict on the current tree" in out) is not walked


# ---------------------------------------------------------------- Fix-first order, the repeated block line
def test_p1_1_fix_first_leads_and_folds_its_hidden_screens(tmp_path):
    from test_post_check_block import _d
    rows = [_row("s010", "T10", .6, .6, .6, reach="no"), _row("s011", "T11", .6, .6, .6, reach="no"),
            _row("s012", "T12", .6, .6, .6, reach="no"), _row("s013", "T13", None, None, None, reach="-")]
    for r in rows:
        r["share"] = 0.0
    d = _d(tmp_path, rows=rows, fix_first={"item": "s010", "line": "RED Fix first: s010", "file": "r.log", "walks": 1},
           ff_entry={"hidden": ["T10", "T11"]})
    its = _items(d)
    assert its[:2] == ["W2", "fixfirst:s010"]                        # first after a workflow with no task
    assert "s010" not in its and "s011" not in its                   # the hidden screens' reach items fold into it
    assert "s012" in its and "s013" in its                           # other reach items stay (s013 has no code)
    assert sb.next_pick(d)[0] == "W2"
    d["flows"] = [f for f in d["flows"] if f["task"]]
    assert sb.next_pick(d)[0] == "fixfirst:s010"


def _items(d):
    return [c[2] for c in sb._ranked(d)]


def test_p1_2_unchanged_block_repeats_the_fix_first_line(tmp_path, monkeypatch):
    r = _proj(tmp_path, walks=1)
    import opening
    monkeypatch.setattr(opening, "live_claims", lambda root: {})
    first = post_tool.check_block(r, {"tool_name": "Bash", "tool_input": {"command": "x"}})
    assert "RED Fix first:" in first
    f = r / "clone" / "evidence" / "quick-a-fast.txt"
    f.write_text("RESULT: RED")
    os.utime(f, (time.time() + 50, time.time() + 50))
    again = post_tool.check_block(r, {"tool_name": "Bash", "tool_input": {"command": "x"}})
    assert again.startswith("bench-clone: Next unchanged:") and "Still open: RED Fix first:" in again


@pytest.mark.parametrize("own, files, want", [
    (["app/screens/g1.js"], ["app/screens/g1.js", "app/screens/g2.js"], " in app/screens/g1.js."),  # its own type's only
    ([], [], "goes on /. Make it reachable"),       # no type markers yet: the page alone, never a silent unit
])
def test_escalated_line_names_only_the_entry_types_own_files(tmp_path, monkeypatch, own, files, want):
    import fanout
    d = sb.collect(_proj(tmp_path))
    esc = {**sb.ff_escalated(d), "types": ["T01", "T02"], "page": "/", "own_files": own, "files": files}
    monkeypatch.setattr(sb, "ff_escalated", lambda _d: esc)
    types = {"T01": {"screens": ["s001"]}, "T02": {"screens": ["s002"]}}
    line = next(x for x in fanout.board_lines(d, ["T01"], types, {"s001": "/", "s002": "/items/:id"})
                if "escalated to you" in x)
    assert want in line and ("g2.js" in line) is False
    assert not [x for x in fanout.board_lines(d, ["T02"], types, {"s001": "/", "s002": "/items/:id"})
                if "escalated to you" in x]
