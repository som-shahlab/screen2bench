"""Post-check block, Fix-first promotion and the work ranking: a workflow with no task ranks ahead of the RED task
check."""
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(BC / "hooks"))
sys.path.insert(0, str(BC / "skills" / "clone-from-videos" / "scripts"))
import post_tool  # noqa: E402
import quick_check  # noqa: E402
import scoreboard as sb  # noqa: E402

# BENCH_CLONE_ARCHIVE: a directory of archived builds (build-a, build-b, build-c, each with its ws/); the tests
# that read one skip when the variable is unset or the build is missing.
ARCH = Path(os.environ.get("BENCH_CLONE_ARCHIVE") or "/nonexistent") / "build-b"
HOOK = BC / "hooks" / "post_tool.py"


# ---------------------------------------------------------------- ranking
def _d(tmp_path, **kw):
    d = {"rows": [], "flows": [{"n": 1, "task": True, "golden": "GREEN", "evals": "RED"},
                               {"n": 2, "task": False, "golden": "-", "evals": "-"}],
         "n_tasks": 1, "seed": {"n": 0}, "critics": {}, "tasks_due": True, "root": str(tmp_path), "minutes": 40.0,
         "stated": None, "walk_on_head": True, "task_info": "RED (2 problem(s)) on HEAD", "last_red": True,
         "verify_due": True, "verify_brief": False, "verify_started": False, "clock": (40.0, 100.0),
         "fix_first": {}, "finish15": False, "next_hist": [], "reach_limit": ""}
    d.update(kw)
    return d


def _items(d):
    return [c[2] for c in sb._ranked(d)]


def test_a1_workflow_without_task_ranks_ahead_of_red_task_check(tmp_path):
    its = _items(_d(tmp_path))
    assert its.index("W2") < its.index("tasks") < its.index("W1")


@pytest.mark.parametrize("walks,promoted", [(1, True), (2, True), (3, False)])
def test_b2_fix_first_promoted_after_no_task_then_demoted(tmp_path, walks, promoted):
    its = _items(_d(tmp_path, fix_first={"item": "s004", "line": "RED Fix first: s004", "file": "reach-x.log",
                                         "walks": walks}))
    k = its.index("fixfirst:s004")
    if promoted:   # right after "workflow has no task", ahead of the RED task check
        assert its[k - 1] == "W2" and k < its.index("tasks")
    else:          # demoted behind the task work
        assert k > max(its.index(x) for x in ("tasks", "W1", "verify"))


def test_b2_fix_first_quiet_from_finish15(tmp_path):
    d = _d(tmp_path, finish15=True, fix_first={"item": "s004", "line": "x", "file": "f", "walks": 1})
    assert not any(i.startswith("fixfirst") for i in _items(d))


@pytest.mark.parametrize("minute,started,top", [(56.0, False, True), (54.0, False, False), (56.0, True, False)])
def test_verifier_tops_the_task_items_at_55_percent(tmp_path, minute, started, top):
    d = _d(tmp_path, clock=(minute, 100.0), verify_started=started, verify_due=not started)
    rk = sb._ranked(d)
    tasks = [c[2] for c in rk if c[0] in sb.TASK_KINDS]
    assert (tasks[:1] == ["verify"]) is top


def _reach_log(ev: Path, name: str, first: str, age: float):
    f = ev / name
    f.write_text("reach: ...\nRED type T01 not built\nRED Fix first: " + first + " (2 types); s009 (1 type)\n")
    os.utime(f, (time.time() - age, time.time() - age))


def test_b2_fix_first_counts_walks_in_a_row(tmp_path):
    ev = tmp_path / "clone" / "evidence"
    ev.mkdir(parents=True)
    assert sb.fix_first(tmp_path) == {}
    _reach_log(ev, "reach-1.log", "s007", 300)
    _reach_log(ev, "reach-2.log", "s004", 200)
    _reach_log(ev, "reach-3.log", "s004", 100)
    ff = sb.fix_first(tmp_path)
    assert (ff["item"], ff["walks"], ff["file"]) == ("s004", 2, "reach-3.log")
    assert ff["line"].startswith("RED Fix first: s004")


# ---------------------------------------------------------------- clock and pacing
@pytest.mark.parametrize("minute,late", [(74.0, False), (75.0, True), (88.0, True)])
def test_c7_finish15_from_the_budget_file(tmp_path, minute, late):
    (tmp_path / ".budget.json").write_text(json.dumps({"spent_usd": 1.0, "minutes": minute, "cap_usd": 9.0,
                                                      "cap_min": 100.0}))
    assert sb.clock(tmp_path) == (minute, 100.0)
    assert sb.finish15(tmp_path) is late


@pytest.mark.parametrize("secs,fast,k,note", [(240.0, True, 1, "took 4.0 minutes"), (60.0, True, 9, ""),
                                              (60.0, False, 3, "full check 3"), (181.0, False, 1, "took 3.0")])
def test_c6_pacing_note_keys_on_the_last_runs_duration(tmp_path, secs, fast, k, note):
    quick_check.note_secs(tmp_path, time.time() - secs)
    got = quick_check.pacing_note(tmp_path, fast, k)
    assert (note in got) if note else got == ""


# ---------------------------------------------------------------- the block
class FakeSB:
    TASK_KINDS = sb.TASK_KINDS

    def __init__(self, types=("T06",), room=40.0, late=False, item="s004", ff="", flows=(), head="abc1234"):
        self.types, self.room, self.late, self.item, self.ff = list(types), room, late, item, ff
        self.flows, self.head, self.boom, self.rows = list(flows), head, 0, []
        self.__file__ = sb.__file__

    def open_types(self, d):
        return self.types

    def room_min(self, root):
        return self.room

    def collect(self, root):
        if self.boom:
            self.boom -= 1
            raise RuntimeError("collect failed")
        ff = {"line": self.ff, "item": (sb.SID.findall(self.ff) or [""])[0]} if self.ff else {}
        return {"finish15": self.late, "fix_first": ff, "tasks_due": False, "flows": self.flows, "head": self.head,
                "rows": self.rows}

    def ff_live(self, d):
        return sb.ff_live(d)

    def next_pick(self, d):
        return self.item, 0.0, f"Next: {self.item} is not reached. Goal: x."


@pytest.fixture
def clone(tmp_path, monkeypatch):
    (tmp_path / "clone" / "evidence").mkdir(parents=True)
    claims = {}
    import opening
    monkeypatch.setattr(opening, "live_claims", lambda root: dict(claims))
    return tmp_path, claims


def _evidence(root: Path, name="quick-abc-fast.txt"):
    f = root / "clone" / "evidence" / name
    f.write_text("RESULT: RED")
    t = time.time() + len(list(f.parent.iterdir()))   # strictly newer each call
    os.utime(f, (t, t))


def _bash(cmd="cat clone/evidence/quick-abc-fast.txt", event="PostToolUse", **kw):
    return {"tool_name": "Bash", "hook_event_name": event, "tool_input": {"command": cmd}, **kw}


@pytest.mark.parametrize("event", ["PostToolUse", "PostToolUseFailure"])
def test_c2_block_on_new_evidence_from_any_bash_call(clone, monkeypatch, event):
    root, _ = clone
    fake = FakeSB()
    monkeypatch.setattr(post_tool, "_scoreboard", lambda: fake)
    assert post_tool.check_block(root, _bash(event=event)) == ""          # no evidence yet
    _evidence(root)                                                       # a background check landed
    full = post_tool.check_block(root, _bash(event=event))
    assert "Next: s004" in full and post_tool.GOAL in full
    assert post_tool.check_block(root, _bash(event=event)) == ""          # nothing newer: silent
    assert post_tool.check_block(root, _bash(agent_id="a1")) == ""        # a subagent never gets it
    _evidence(root, "check_tasks-1.log")
    one = post_tool.check_block(root, _bash(event=event))
    assert one.startswith("bench-clone: Next unchanged: s004") and "\n" not in one
    fake.item = "W2"
    _evidence(root, "reach-1.log")
    again = post_tool.check_block(root, _bash(event=event))
    assert "Next: W2" in again and post_tool.GOAL not in again and post_tool.goal_text(False) in again


GROUPS = {"g1": ["T06"], "g2": ["T12"], "g3": ["T20"]}


def _groups(root, groups=GROUPS):
    f = root / "clone" / "private" / "fanout" / "groups.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(groups))


@pytest.mark.parametrize("claims,state,room,want", [
    ({}, {}, 40.0, ["g1 (T06)", "g2 (T12)"]),                                  # two idle groups with open types
    ({"fix-g1": ["app/x.js"]}, {}, 40.0, ["g2 (T12)"]),                         # a running unit silences its group only
    ({"build-g2": ["app/y.js"]}, {}, 40.0, ["g1 (T06)"]),                      # a first-pass builder is screen work
    ({"task-1": ["clone/tasks/a.json"]}, {}, 40.0, ["g1 (T06)", "g2 (T12)"]),  # a task unit is not screen work
    ({}, {"g1": {"head": "abc1234", "rounds": 1}}, 40.0, ["g2 (T12)"]),        # g1's round ended on this HEAD
    ({}, {"g1": {"head": "0ld0000", "rounds": 1}}, 40.0, ["g1 (T06)", "g2 (T12)"]),   # HEAD moved: re-armed
    ({}, {"g1": {"head": "0ld0000", "rounds": 3}}, 40.0, ["g2 (T12)"]),        # 3 fix rounds: capped
    ({}, {}, 14.0, []),                                                         # under 15 minutes to the finish
])
def test_c3_lane_line_per_group(clone, claims, state, room, want):
    """Named per fanout group (g3 has no open type: never named), re-armed when HEAD moves, 3 rounds."""
    root, live = clone
    live.update(claims)
    _groups(root)
    import holds
    holds.update(root, "lane_groups", lambda _: state)
    got = post_tool.lane_line(root, {"head": "abc1234"}, FakeSB(types=["T06", "T12"], room=room), dict(live))
    if not want:
        assert got == ""
    else:
        assert got.startswith("RED background lane idle: start fanout.py --fix for " + "; ".join(want) + " (")
        assert "one builder per group" in got and "g3" not in got


def test_lane_records_a_fix_round_when_its_unit_ends(clone):
    root, live = clone
    _groups(root)
    import holds
    sb_ = FakeSB(types=["T06"])
    live["fix-g1"] = ["app/x.js"]
    assert post_tool.lane_line(root, {"head": "aaa"}, sb_, dict(live)) == ""          # g1 runs; g2/g3 nothing open
    live.clear()
    assert post_tool.lane_line(root, {"head": "bbb"}, sb_, dict(live)) == ""          # ended on bbb: quiet on bbb
    assert holds.get(root, "lane_groups")["g1"]["rounds"] == 1
    assert "g1 (T06)" in post_tool.lane_line(root, {"head": "ccc"}, sb_, dict(live))   # the lead committed: re-armed


@pytest.mark.parametrize("flows,claims,room,fires", [
    ([{"task": True}, {"task": False}], {}, 40.0, True),
    ([{"task": True}, {"task": False}], {"fix-g1": ["a"]}, 40.0, True),        # a fix round is no task work
    ([{"task": True}, {"task": False}], {"task-2": ["b"]}, 40.0, False),       # a task unit runs
    ([{"task": True}, {"task": False}], {"build-g1": ["a"]}, 40.0, False),     # the first pass still runs
    ([{"task": True}, {"task": False}], {}, 14.0, False),                      # under 15 minutes to the finish
    ([{"task": True}], {}, 40.0, False),                                       # every workflow has a task
    ([{"task": True, "unit": True}, {"task": True, "unit": False}], {}, 40.0, True),   # 0.52.1: its unit never returned
    ([{"task": True, "unit": True}], {}, 40.0, False),                         # the unit returned
])
def test_task_lane_line(clone, flows, claims, room, fires):
    root, _ = clone
    got = post_tool.task_lane_line(root, {"flows": flows}, FakeSB(room=room), claims)
    assert got.startswith("RED task lane idle: 1 recorded workflow(s) have no task or no returned task unit, and no "
                          "task unit runs: run "
                          "`python3 ") if fires else got == ""
    if fires:
        assert "--task-units` and spawn what it prints in the background (one task-builder per such workflow, at most 3" in got


def test_task_lane_is_in_the_block_signature(clone, monkeypatch):
    root, _ = clone
    fake = FakeSB(types=[])
    monkeypatch.setattr(post_tool, "_scoreboard", lambda: fake)
    _evidence(root)
    assert "RED task lane idle" not in post_tool.check_block(root, _bash())
    fake.flows = [{"task": False}]
    _evidence(root, "check_tasks-1.log")
    out = post_tool.check_block(root, _bash())
    assert "RED task lane idle" in out and "Next unchanged" not in out


def test_p2_1_a_failed_collect_leaves_the_evidence_undelivered(clone, monkeypatch):
    root, _ = clone
    fake = FakeSB()
    fake.boom = 1
    monkeypatch.setattr(post_tool, "_scoreboard", lambda: fake)
    _evidence(root)
    with pytest.raises(RuntimeError):
        post_tool.check_block(root, _bash())            # main() swallows it; the evidence is not marked delivered
    assert "Next: s004" in post_tool.check_block(root, _bash())   # the next Bash call gives the block


@pytest.mark.parametrize("late", [False, True])
def test_c7_finish15_line_and_fix_first_quiet(clone, monkeypatch, late):
    root, _ = clone
    monkeypatch.setattr(post_tool, "_scoreboard", lambda: FakeSB(late=late, ff="RED Fix first: s004 (2 types)"))
    _evidence(root)
    out = post_tool.check_block(root, _bash())
    assert ("start the final reach walk and the per-task rechecks of RED tasks in the background now" in out) is late
    assert ("RED Fix first: s004" in out) is not late


# ---------------------------------------------------------------- replay: a recorded build's 13 --fast results
def _fast_results():
    start = json.loads((ARCH / "run.json").read_text())["start_epoch"]
    uses, out = {}, []
    ts = lambda o: datetime.fromisoformat(o["timestamp"].replace("Z", "+00:00")).timestamp()  # noqa: E731
    with open(ARCH / "stream.jsonl") as fh:
        for ln in fh:
            if "quick" not in ln:
                continue
            try:
                o = json.loads(ln)
            except ValueError:
                continue
            for c in (o.get("message") or {}).get("content") or []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "tool_use" and c.get("name") == "Bash" and "--fast" in str(c["input"].get("command")):
                    uses[c["id"]] = ts(o)
                elif c.get("type") == "tool_result" and c.get("tool_use_id") in uses:
                    body = c.get("content")
                    body = "\n".join(x.get("text", "") for x in body if isinstance(x, dict)) if isinstance(body, list) else str(body)
                    t0 = uses[c["tool_use_id"]]
                    if "RESULT:" in body and ts(o) - t0 >= 10 and (ts(o) - start) / 60 >= 24:   # main phase, real runs
                        out.append({"min": (ts(o) - start) / 60, "head": body.split("RESULT: ")[1].split()[2].split("-")[0],
                                    "text": body})
    return out


@pytest.mark.skipif(not (ARCH / "stream.jsonl").is_file(), reason="BENCH_CLONE_ARCHIVE not set or the archived build is missing")
def test_replay_13_fast_checks_of_an_archived_build(tmp_path):
    runs = _fast_results()
    assert len(runs) == 13
    ws = tmp_path / "ws"
    shutil.copytree(ARCH / "ws", ws, ignore=shutil.ignore_patterns("recordings", "sweep-*", "routes-*"), symlinks=True)
    (ws / "clone" / ".hooks" / "holds.json").write_text("{}")
    for f in (ws / "clone" / "evidence").iterdir():
        os.utime(f, (1, 1))
    rate, kinds, items, tops = 6.2133 / 81.87, [], [], []
    for r in runs:
        now = time.time()
        subprocess.run(["git", "-C", str(ws), "checkout", "-q", "-f", r["head"]], check=True)
        (ws / ".budget.json").write_text(json.dumps({"spent_usd": rate * r["min"], "minutes": r["min"], "cap_usd": 9.0,
                                                    "cap_min": 100.0}))
        (ws / "clone" / "private" / "build_start").write_text(str(now - 60 * r["min"]))
        q = ws / "clone" / "evidence" / f"quick-{r['head']}-fast-dirty.txt"
        q.write_text(r["text"])
        os.utime(q, (now, now))
        t = time.time()
        p = subprocess.run([sys.executable, str(HOOK)], capture_output=True, text=True, timeout=30,
                           input=json.dumps({"cwd": str(ws), "tool_name": "Bash", "hook_event_name": "PostToolUse",
                                             "transcript_path": "", "tool_input": {"command": "quick_check.py . --fast"}}))
        assert time.time() - t < 10   # the hook's budget
        ctx = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]
        blk = next(b for b in ctx.split("\n\n") if "after this check" in b or "Next unchanged" in b)
        full = "after this check" in blk
        kinds.append(full)
        nxt = next(ln for ln in blk.splitlines() if ln.startswith(("Next:", "bench-clone: Next unchanged")))
        items.append(nxt.split("Next: " if full else "unchanged: ", 1)[1].split(" ")[0])
        tops.append("Next task item: the task validator" in blk)
    assert kinds[0] and sum(kinds) < len(kinds)
    for i in range(1, len(runs)):   # one line only while the item stays; full when it changed
        if not kinds[i]:
            assert items[i] == items[i - 1]
    assert sum(1 for x in items if x.startswith("s")) >= 10   # content: the not-visible screens lead, not the task eval
    # with no validator started, from 55% of its 100-minute cap the block names it as the top task item
    assert [m["min"] >= 55 for m, full, top in zip(runs, kinds, tops) if top] and \
        all(r["min"] >= 55 for r, top in zip(runs, tops) if top)


def _row(t, wf=True, reach="yes", look=0.6, vis=""):
    return {"type": t, "wf": wf, "reach": reach, "look": look, "look_t": 0.57, "vis": vis}


@pytest.mark.parametrize("rows,crit,want", [
    ([_row("T01")], [], []),                                                  # built, visible, at its look target
    ([_row("T01", reach="-")], [], ["T01"]),                                  # not built
    ([_row("T01", reach="no~")], [], ["T01"]),                                # not reached
    ([_row("T01", vis="below the fold")], [], ["T01"]),                       # B1 class other than visible
    ([_row("T01", look=0.3), _row("T01", look=0.4)], [], ["T01"]),            # its best screen below the floor
    ([_row("T01", look=0.3), _row("T01", look=0.6)], [], []),                 # its best screen meets it
    ([_row("T01")], ["T01"], ["T01"]),                                        # an open critic item
    ([_row("T02", wf=False, reach="-"), _row("T01", reach="-")], [], ["T01", "T02"]),   # workflow types first
])
def test_c3_open_types(rows, crit, want):
    assert sb.open_types({"rows": rows, "critic_open": crit}) == want


@pytest.mark.parametrize("report,brief,seen_after,started", [(True, False, False, True), (False, False, False, False),
                                                              (False, True, False, False), (False, True, True, True)])
def test_c8_verify_started(tmp_path, report, brief, seen_after, started):
    if report:
        (tmp_path / "clone" / "notes" / "reports").mkdir(parents=True)
        (tmp_path / "clone" / "notes" / "reports" / "verify-tasks.md").write_text("r")
    if brief:
        (tmp_path / "clone" / "private" / "fanout").mkdir(parents=True)
        b = tmp_path / "clone" / "private" / "fanout" / "verify-tasks.md"
        b.write_text("b")
        (tmp_path / "clone" / ".hooks").mkdir(parents=True)
        seen = b.stat().st_mtime + (5 if seen_after else -5)
        (tmp_path / "clone" / ".hooks" / "holds.json").write_text(json.dumps({"verifier_seen": seen, "agent_seen": seen + 99}))
    assert sb.verify_started(tmp_path) is started


# ---------------------------------------------------------------- walks json, close-out and holds
from test_build_hold import CONT, root  # noqa: E402,F401
import build_hold  # noqa: E402
import holds  # noqa: E402
import stop_nudge  # noqa: E402

CLOSE = "would end the run with no State: DONE line"


def _spend(r, cost, minutes):
    """The launcher's budget file with no resumes stated (minute 40, $2 of $9)."""
    (r / ".budget.json").write_text(json.dumps({"spent_usd": cost, "cap_usd": 9.0, "minutes": minutes, "cap_min": 100}))


CHECK_BG = {"id": "b1", "type": "local_bash", "status": "running", "description": "quick_check fast in the background"}
SERVER_BG = {"id": "s1", "type": "local_bash", "status": "running", "description": "start the dev server"}


def test_p0_1_fix_first_from_the_walks_json_when_the_log_lacks_it(tmp_path):
    """reach.py printed the Fix first line to stdout only; built-<sha>.json carries it in visibility.fix_first_line."""
    ev = tmp_path / "clone" / "evidence"
    ev.mkdir(parents=True)
    (ev / "reach-1.log").write_text("reach: ...\nRED type T01 not built\n")    # the log as reach.py writes it
    for k, (first, age) in enumerate((("s004", 200), ("s004", 100))):
        f = ev / f"built-{k}.json"
        f.write_text(json.dumps({"visibility": {"fix_first_line": f"RED Fix first: {first} (2 types); s009 (1 type)"}}))
        os.utime(f, (time.time() - age, time.time() - age))
    ff = sb.fix_first(tmp_path)
    assert (ff["item"], ff["walks"], ff["file"]) == ("s004", 2, "built-1.json")
    (ev / "built-2.json").write_text(json.dumps({"visibility": {"fix_first_line": ""}}))   # newest walk: nothing first
    assert sb.fix_first(tmp_path) == {}


@pytest.mark.parametrize("cls,open_", [("visible", False), ("below the fold", True), (None, False)])
def test_p0_2_row_visibility_from_the_walks_json(tmp_path, monkeypatch, cls, open_):
    ev = tmp_path / "clone" / "evidence"
    ev.mkdir(parents=True)
    screens = {"s001": {"class": cls, "needs": [], "route": "/"}} if cls else {}
    (ev / "built-abc.json").write_text(json.dumps({"visibility": {"screens": screens}}))
    monkeypatch.setattr(sb, "crawl", lambda root, head: ({"T01": {"built": True, "share": 1.0}}, True, "built-abc.json"))
    monkeypatch.setattr(sb, "screens", lambda root: [("s001", "T01", True)])
    d = sb.collect(tmp_path)
    assert d["rows"][0]["vis"] == (cls or "")
    assert (sb.open_types(d) == ["T01"]) is open_


@pytest.mark.parametrize("bg,through", [([CHECK_BG], True), ([SERVER_BG], False), ([], False),
                                        ([{"id": "a", "type": "subagent", "status": "running"}], True)])
def test_p1_1_no_early_close_out_while_a_check_or_agent_runs(root, bg, through):
    """At the reserved block, early in the run: a running check or agent lets the stop through (its notification
    resumes the session); a dev server never ends, so the close-out comes, with GOAL, not GOAL_FINISH."""
    _spend(root, 2.0, 40)
    seg = holds.segment(root)
    for _ in range(build_hold.block_cap() - 2):
        holds.bump(root, f"{stop_nudge.STOP_BLOCKS}:{seg}")
    out = stop_nudge.solo_stop(root, {"transcript_path": "", "background_tasks": bg})
    if through:
        assert out == "" and holds.count(root, f"{stop_nudge.STOP_BLOCKS}:{seg}") == 0
    else:
        assert CLOSE in out and holds.GOAL in out and holds.GOAL_FINISH not in out
        again = stop_nudge.solo_stop(root, {"transcript_path": "", "background_tasks": bg})
        assert CLOSE in again and "this is build time" not in again    # repeated, never the rotate text


def test_p1_1_rotate_text_near_the_cap_starts_a_background_check(root):
    _spend(root, 2.0, 40)
    seg = holds.segment(root)
    holds.update(root, f"cont:{build_hold.progress_key(root)}:{seg}", lambda _: build_hold.CONT_CAP)
    for _ in range(build_hold.block_cap() - 7):
        holds.bump(root, f"{stop_nudge.STOP_BLOCKS}:{seg}")
    assert "--fast in the background now" not in build_hold.continue_stop(root, {"transcript_path": ""})
    holds.bump(root, f"{stop_nudge.STOP_BLOCKS}:{seg}")                  # block_cap - 6
    out = build_hold.continue_stop(root, {"transcript_path": ""})
    assert "this is build time" in out and "quick_check.py . --fast in the background now" in out


def test_p1_3_builder_hold_re_arms_on_the_leads_own_work(root):
    bg = {"transcript_path": "", "background_tasks": [{"id": "a1", "type": "subagent", "status": "running"}]}
    assert build_hold.builder_hold(root, bg)
    assert build_hold.builder_hold(root, bg) == ""                      # same set, nothing new from the lead
    (root / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "tasks" / "t1.json").write_text("{}")            # the lead wrote a task
    again = build_hold.builder_hold(root, bg)                          # re-armed: still held, and one line
    assert again and build_hold.HELPERS_SHORT in again                  # while nothing changed (c212 short holds)
    assert build_hold.builder_hold(root, bg) == ""
    (root / "data").mkdir(exist_ok=True)
    (root / "data" / "seed.json").write_text("[]")
    holds.update(root, build_hold.BUILDER_HOLD_TOTAL, lambda _: build_hold.block_cap() - 5)
    assert build_hold.builder_hold(root, bg) == ""                      # within the total cap only


def test_hold_texts_start_no_agent_and_recheck_red_tasks_in_background(root):
    assert "Start no agent" not in build_hold.tasks_text(root)
    assert "per-task rechecks of the RED tasks in the background now" in holds.finish_text(91, 100, None)
    cont = build_hold.continue_stop(root, {"transcript_path": ""})
    assert CONT in cont and f"after {build_hold.CONT_CAP} held stops on one state it does" in cont


def test_p1_2_fanout_fix_skips_a_group_with_nothing_open(monkeypatch, capsys, tmp_path):
    from test_fanout import proj as _proj  # noqa: F401
    import fanout
    p = _proj.__wrapped__(tmp_path, monkeypatch) if hasattr(_proj, "__wrapped__") else None
    if p is None:
        pytest.skip("fixture not callable")
    fanout.main([str(p)])
    groups = json.loads((p / "clone" / "private" / "fanout" / "groups.json").read_text())
    g_open, g_shut = sorted(groups)[:2]
    monkeypatch.setattr(fanout, "open_types", lambda root: set(groups[g_open]))
    capsys.readouterr()
    assert fanout.main([str(p), "--fix"]) == 0
    out = capsys.readouterr().out
    assert f"--claim fix-{g_open}" in out and f"fix-{g_shut}: skipped, none of its types is open" in out


def test_p2_2_only_a_verifier_agent_sets_verifier_seen(tmp_path):
    r = tmp_path / "ws"
    (r / "clone" / "evidence").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    for kind, seen in (("bench-clone:builder", False), ("bench-clone:validator", True)):
        ev = {"tool_name": "Read", "hook_event_name": "PostToolUse", "cwd": str(r), "agent_id": "a1",
              "agent_type": kind, "tool_input": {"file_path": str(r / "x")}}
        subprocess.run([sys.executable, str(HOOK)], input=json.dumps(ev), text=True, capture_output=True, cwd=r,
                       timeout=30)
        assert ("verifier_seen" in holds._state(r)) is seen
        assert "agent_seen" in holds._state(r)


@pytest.mark.parametrize("late,classes,live", [
    (False, ["visible", "visible"], True),                 # before finish-15 the line always counts
    (True, ["visible", "below the fold"], False),           # late: the type has a visible screen
    (True, ["below the fold", "behind a click"], True),     # late: ZERO visible screens, the line stays live
    (True, ["below the fold", ""], False),                  # late: a screen with no class is not known invisible
])
def test_fix_first_after_finish15_only_for_an_invisible_type(late, classes, live):
    rows = [{"sid": f"s00{k}", "type": "T04", "wf": True, "reach": "yes", "share": 1.0, "vis": c, "look": 0.6,
             "text": 0.6, "layout": 0.6, "colour": 0.6, "stub": False, "look_t": 0.57, "text_t": 0.5, "struct": None,
             "critic": None} for k, c in enumerate(classes, 4)]
    d = _d(Path("/x"), rows=rows, finish15=late, fix_first={"item": "s004", "walks": 1, "file": "built-1.json",
                                                             "line": "RED Fix first: s004"})
    assert sb.ff_live(d) is live
    assert ("fixfirst:s004" in _items(d)) is live


def test_close_out_when_late_carries_goal_finish(root):
    _spend(root, 2.0, 95)
    out = build_hold.closeout_stop(root, {"transcript_path": ""})
    assert CLOSE in out and holds.GOAL_FINISH in out


@pytest.mark.parametrize("vis,shown", [("below the fold", True), ("visible", False)])
def test_block_keeps_fix_first_late_for_an_invisible_type(clone, monkeypatch, vis, shown):
    root, _ = clone
    fake = FakeSB(late=True, ff="RED Fix first: s004 (2 types)")
    fake.rows = [{"sid": "s004", "type": "T04", "vis": vis}]
    monkeypatch.setattr(post_tool, "_scoreboard", lambda: fake)
    _evidence(root)
    assert ("RED Fix first: s004" in post_tool.check_block(root, _bash())) is shown


@pytest.mark.parametrize("unmeasured,want", [(False, []), (True, ["T01"])])
def test_an_unscored_type_is_open_for_the_fix_pass_only(unmeasured, want):
    # 0.51.3: fanout --fix skipped never-scored types as "at target" (one build: 4 fix units instead of 13); the lane
    # hold keeps waiting for quick_check --fast to score them first
    rows = [dict(_row("T01"), look=None), _row("T02")]
    assert sb.open_types({"rows": rows, "critic_open": []}, unmeasured=unmeasured) == want


def test_fanout_fix_asks_for_unscored_types(monkeypatch, tmp_path):
    import fanout
    seen = {}
    monkeypatch.setattr(sb, "collect", lambda root: {"rows": [dict(_row("T01"), look=None)], "critic_open": []})
    real = sb.open_types
    monkeypatch.setattr(sb, "open_types", lambda d, **k: seen.update(k) or real(d, **k))
    assert fanout.open_types(tmp_path) == {"T01"} and seen == {"unmeasured": True}
