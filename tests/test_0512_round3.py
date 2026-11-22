"""0.51.2. the survey hold (opening.survey_refusal) is the lead's: a unit's app-building write with frames
unread passes, through Write and through a Bash write, and the lead's is still refused. walk_golden's top
`build:` line names the server it replayed. Hold-1 freshness: a RED replayed on a tree equal to HEAD's is fresh."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_look_guard import HOOKS, env, root, run  # noqa: F401,E402  (fixtures)


def _write(root, env, path, agent=None):
    p = {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": str(root),
         "tool_input": {"file_path": str(root / path), "content": "{}"}}
    return run("look_guard.py", dict(p, **({"agent_id": agent} if agent else {})), env)


def _bash(root, env, cmd, agent=None):
    p = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(root), "tool_input": {"command": cmd}}
    return run("guard.py", dict(p, **({"agent_id": agent} if agent else {})), env)


@pytest.mark.parametrize("path", ["data/seed.json", "server.py", "app/app.css"])
def test_a_units_write_is_never_survey_held_and_the_leads_still_is(root, env, path):
    code, err = _write(root, env, path)
    assert code == 2, err                                                            # the lead: held
    assert "screen units:" not in err and "build-shell:" not in err                 # it talks to the lead only
    assert _write(root, env, path, agent="a1")[0] == 0                              # a unit: never


def test_a_units_bash_write_is_never_survey_held_and_the_leads_still_is(root, env):
    cmd = "mkdir -p data && cat > data/seed.json <<'EOF'\n{}\nEOF"
    assert _bash(root, env, cmd)[0] == 2
    assert _bash(root, env, cmd, agent="a1")[0] == 0


def test_the_log_says_where_the_replays_ran_and_keeps_its_warn_top_line(tmp_path, monkeypatch):
    """the base server served another commit, so the replays moved to
    servers started from the working tree. The top line stays the WARN (the walks ran on the stale base), the line
    under it names the replays' build, and validation_report reads the WARN (no sha to cite)."""
    import argparse
    pytest.importorskip("playwright.sync_api")
    import test_051_walker_parity as wp
    wg = wp.wg
    gen = wp.project.__wrapped__(tmp_path)
    root, base, head = next(gen)
    try:
        import bench_common
        log = bench_common.Log(root, "walk_golden")
        cfg = dict(bench_common.load_config(root), _root=str(root))
        env = bench_common.Env(base)
        a = argparse.Namespace(task=None, headed=False, base_url=None, no_wrong=False, golden_only=False, changed=None,
                               contract_eval=None)
        wg._main_walk(a, root, cfg, env, env.health(), [], log, [], [])
        assert log.lines[0].startswith("WARN build: the server serves 0123456789ab"), log.lines[:3]
        assert log.lines[1] == f"replays ran on: build: {head[:12]}", log.lines[:3]
        import validation_report
        p = tmp_path / "walk_golden-20261115T100000Z-1.log"
        p.write_text("\n".join(log.lines + ["RESULT: GREEN"]) + "\n")
        got = validation_report.read_log(p)
        assert got["build"].startswith("WARN build:") and got["sha"] == "" and bench_common.clean_build(p.read_text()) is None
    finally:
        next(gen, None)


# ---------------------------------------------------------------- hold-1 freshness on the real check_tasks log shape

import os  # noqa: E402
import time  # noqa: E402

from test_051_hooks_closeout import CAP, WALKS, _replay  # noqa: E402
from test_051_hooks_freshness import V, build_hold, git, project  # noqa: E402
import holds  # noqa: E402
from timing_budget import SLACK  # noqa: E402

RED2 = "the golden replay does not pass (step 2)"
CLOSE = "bench-clone: this stop would end the run with no State: DONE line"
HOLD = "Do not repair these goldens yourself"   # floor_text's own sentence
SEQ_SMOKE2 = "4.7:28:24 4.8:2:2 5.5:4:4 7.5:3:3 7.5:1:0 7.7:2:1 7.7:1:1 8.6:1:1 12.6:11:8 12.7:1:0 13.2:11:4 15.8:0:0 " \
             "18.0:1:1 18.0:0:0 18.1:0:0"
SUMMARY = ["V1 schema: ok", "V2 reference replay: x", "V5 missing: x", "V10 determinism: ok", "V11 reset: ok",
           "A14 workflow: ok", "rules rules: ok"]


def _blob(r, tid):
    """The git blob id of the task file as the check read it (check_tasks' blobs line)."""
    return git(r, "hash-object", f"clone/tasks/{tid}.json")


def _check_log(r, build, rows, ids, name, start, replay=None):
    """A check_tasks log in the order check_tasks.py writes it (the shape a real build wrote: header, replay servers and
    build, summary lines, the build line, WARN rows, the start and ids lines, RED rows, RESULT)."""
    sha = build.split()[1] if build.startswith("build: ") else "mixed"
    out = [f"check_tasks: {len(ids)} task(s)", "replay servers: 4 started from the working tree",
           replay or f"replay build: {sha} on 4 server(s)", "replay checks: 4 server(s)", *SUMMARY, build,
           f"WARN {ids[-1]} V5: x", f"check_tasks started {start}", "check_tasks ids: " + " ".join(ids),
           "check_tasks blobs: " + " ".join(f"{i}={_blob(r, i)}" for i in ids), *rows,
           f"RESULT: RED — {len(rows)} problem(s); first: x"]
    (r / "clone" / "evidence" / name).write_text("\n".join(out) + "\n")


def _spend(r, minutes=20.0):
    (r / holds.BUDGET_FILE).write_text(json.dumps({"spent_usd": 1.0, "cap_usd": 10.0, "minutes": minutes,
                                                   "cap_min": 120.0}))


def _real(tmp_path):
    """w1 (t1, t2) both VALIDITY RED, w2 (t3, t4) with t3 GREEN; the check ran at HEAD two minutes ago."""
    r, head = project(tmp_path, {"t1": "w1", "t2": "w1", "t3": "w2", "t4": "w2"})
    rows = [f"RED t1 V2: {RED2}{V}", f"RED t2 V5: skips{V}", f"RED t4 V2: {RED2}{V}"]
    _check_log(r, f"build: {head}", rows, ["t1", "t2", "t3", "t4"], "check_tasks-20261115T100000Z-1.log",
               int(time.time()) - 120)
    _spend(r)
    return r, head, rows


def _touch(r):
    """A checkout, stash or rewrite after the check: every task file's mtime moves, its bytes stay."""
    for p in (r / "clone" / "tasks").glob("*.json"):
        p.write_bytes(p.read_bytes())
        os.utime(p)


def test_a_task_rewritten_with_its_tested_bytes_keeps_its_red_fresh(tmp_path):
    """A real build's case: the tasks' mtimes moved after the check (same bytes as the tested commit), so every RED read
    'the task file changed after it started' and hold 1 never counted it."""
    r, _head, _rows = _real(tmp_path)
    _touch(r)
    assert [(w, ids) for w, ids, _ in build_hold.floor_open(r)] == [("w1", ["t1", "t2"])]


def test_a_task_whose_bytes_changed_after_the_check_is_still_stale(tmp_path):
    r, _head, _rows = _real(tmp_path)
    for t in ("t1", "t2"):
        (r / "clone" / "tasks" / f"{t}.json").write_text(json.dumps({"id": t, "workflow": "w1", "goal": "edited"}))
    assert build_hold.floor_open(r) == []
    _red, stale, _src, _green = build_hold._verdicts(r, sorted((r / "clone" / "tasks").glob("*.json")))
    assert stale["t1"][1] == "the task file changed after it started"


def test_a_red_at_an_older_head_with_the_same_app_tree_is_fresh(tmp_path):
    r, _head, _rows = _real(tmp_path)
    (r / "STATUS.md").write_text("# Status\nState: BUILDING\nnotes\n")   # a commit that ships no app file
    git(r, "commit", "-qam", "notes")
    _touch(r)
    assert [w for w, *_ in build_hold.floor_open(r)] == ["w1"]


@pytest.mark.parametrize("newer", ["uncommitted changes", "mixed servers", "stale server"])
def test_an_older_check_of_the_tree_as_it_is_stands_behind_a_newer_unclean_one(tmp_path, newer):
    """A newer check that ran on an unclean build (an uncommitted edit since reverted, servers at mixed commits, a
    stale server) says nothing about the tree now; the older clean check of a build equal to the tree still counts."""
    r, head, _rows = _real(tmp_path)
    u = "http://127.0.0.1:1"
    build, replay = {
        "uncommitted changes": (f"build: {head} (uncommitted changes: commit before citing this log)", None),
        "mixed servers": (f"WARN build: no server answered at {u} (GET {u}/__bench/health failed: refused), so this "
                          "log names no build",
                          f"replay build: mixed on 4 server(s) (they differ: {{'{u}': None, 'x': '{head[:12]}+dirty'}})"),
        "stale server": (f"WARN build: the server serves {head[:12]}+dirty but the project HEAD is {head[:12]}: "
                         "restart the server on HEAD, or this log tests a different build",
                         f"replay build: {head[:12]}+dirty on 4 server(s)")}[newer]
    _check_log(r, build, [], ["t1", "t2", "t3", "t4"], "check_tasks-20261115T101000Z-1.log",
               int(time.time()) - 30, replay)   # newer, and GREEN on every task
    assert [w for w, *_ in build_hold.floor_open(r)] == ["w1"]


def test_a_newer_unclean_check_with_the_app_still_changed_counts_nothing(tmp_path):
    r, head, _rows = _real(tmp_path)
    (r / "app.js").write_text("v2")   # the uncommitted edit the newer check ran on is still in the tree
    _check_log(r, f"build: {head} (uncommitted changes: commit before citing this log)", [],
               ["t1", "t2", "t3", "t4"], "check_tasks-20261115T101000Z-1.log", int(time.time()) - 30)
    assert build_hold.floor_open(r) == []


@pytest.mark.parametrize("cap", [4, CAP])
@pytest.mark.parametrize("seq", ["smoke-1", "smoke-2"])
def test_hold_1_fires_on_the_smoke_sequences_and_cap_minus_1_is_the_close_out(tmp_path, monkeypatch, seq, cap):
    """The stop sequences on a workspace whose check log has a real build's shape and whose task files were
    rewritten after it (that build's state): hold 1 fires before the reserved block; every block at the CLI's CAP-1 row
    is the close-out and never the hold."""
    from test_0512_floor_hold import SEQ_SMOKE1   # noqa: PLC0415
    monkeypatch.setenv("CLAUDE_CODE_STOP_HOOK_BLOCK_CAP", str(cap))
    r, _head, _rows = _real(tmp_path)
    _touch(r)
    got = _replay(r, SEQ_SMOKE1 if seq == "smoke-1" else SEQ_SMOKE2)
    assert WALKS["clock"] and not WALKS["timeouts"], WALKS   # the stops walked, each inside its own budget
    assert any(HOLD in t for _, t, _, _ in got)
    at = [t for _, t, _, row in got if row == cap - 1]
    assert all(t.startswith(CLOSE) for t in at)
    assert not any(HOLD in t for _, t, _, row in got if row >= cap - 1)
    assert all(n >= row for _, _, n, row in got)
    if cap == 4:
        assert at



from test_0512_brief_answers import CODE_EVAL, ROUTES, _brief, _draft  # noqa: E402,F401
from test_051_s3_golden_names import _stub  # noqa: E402

SEAM_GOLDEN = [{"click": "Open request"}, {"click": "Decision"}, {"click": "Deny"}, {"click": "Attach note"},
               {"click": "Send to payer"}]
SEAM_SBS = ["On s001: open s002.", "On s002: choose 'Deny' in Decision.", "On s002: attach a note.",
            "On s002: submit."]   # draft_tasks wording: names neither seam's label
SEAM_S = {"s001": ["Worklist", "Open request"], "s002": ["Decision", "Deny", "Approve", "Attach note", "Send to payer"]}


@pytest.mark.parametrize("kind", ["written task", "draft"])
def test_the_clicks_after_a_choice_are_listed_and_the_option_is_not(tmp_path, kind):
    """Before 0.51.2, every click after the choice-field click was dropped until one a step_by_step
    line names, and draft wording names none, so Attach note and Send to payer vanished from the brief."""
    if kind == "draft":
        _draft(tmp_path, "wf-visit.json", {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO",
                                           "golden": SEAM_GOLDEN, "step_by_step": SEAM_SBS,
                                           "evals": [_stub("Decision", "Deny")]})
        tasks, tid = [], "draft wf-visit"
    else:
        tasks, tid = [{"id": "visit-1", "workflow": "wf-visit", "start": "/", "golden": SEAM_GOLDEN,
                       "step_by_step": SEAM_SBS, "evals": CODE_EVAL}], "visit-1"
        _draft(tmp_path, "wf-visit.json", {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO",
                                           "golden": SEAM_GOLDEN, "step_by_step": SEAM_SBS,
                                           "evals": [_stub("Decision", "Deny")]})
    body = _brief(tmp_path, SEAM_S, tasks)
    assert '"Deny"' not in body, body
    assert f'click "Attach note" ({tid} step 4)' in body and f'click "Send to payer" ({tid} step 5)' in body, body


def test_two_choices_each_drop_only_their_own_option(tmp_path):
    golden = [{"click": "Open request"}, {"click": "Decision"}, {"click": "Deny"}, {"click": "Attach note"},
              {"click": "Reason"}, {"click": "Show more"}, {"click": "Not covered"}, {"click": "Send to payer"}]
    sbs = ["On s001: open s002.", "On s002: choose 'Deny' in Decision.", "On s002: attach a note.",
           "On s002: choose 'Not covered' in Reason.", "On s002: submit."]
    s = {"s001": SEAM_S["s001"], "s002": SEAM_S["s002"] + ["Reason", "Show more", "Not covered"]}
    _draft(tmp_path, "wf-visit.json", {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO", "golden": golden,
                                       "step_by_step": sbs, "evals": [_stub("Decision", "Deny")]})
    body = _brief(tmp_path, s)
    assert '"Deny"' not in body and '"Not covered"' not in body and '"Show more"' not in body, body
    assert 'click "Attach note"' in body and 'click "Send to payer"' in body, body



from test_0512_shell_band_pool import FIVE, TWO, _commit as _shell_commit, rows  # noqa: E402
from test_051_fanout_shell import git as fgit, holds as fholds, proj, stop, transcript  # noqa: E402,F401


def test_a_band_cache_miss_starts_no_shot_in_the_stop(proj, monkeypatch, tmp_path):
    """the miss path took 15-17 s against an 8 s window, so the in-hook shot never finished; it is
    gone. A miss holds nothing and runs no compare."""
    import subagent_stop
    mark = tmp_path / "ran"
    fake = tmp_path / "fake_compare.py"
    fake.write_text(f"open({str(mark)!r}, 'w').write('1')\n")
    monkeypatch.setattr(subagent_stop, "COMPARE", fake)
    monkeypatch.setattr(subagent_stop, "shell_checks", lambda root, unit: [])
    _shell_commit(proj, {"records": rows()})   # no --pair run: no bands.json entry for this tree
    assert subagent_stop.shell_reason(proj, "build-shell") == ""
    import time as _t
    _t.sleep(0.5)
    assert not mark.exists()
    assert fholds.get(proj, "shell_unit")["ends"] == ["green"]


def test_a_later_seed_change_after_the_pool_warn_gets_its_own_hold_then_warn(proj):
    """unit names repeat across rounds (fix-<g>, task-<stem>); once warned, a later seed change by the
    same unit name was never held again."""
    _shell_commit(proj, {"records": rows(TWO)})
    assert stop(proj, transcript(proj, "build-shell")) is None
    tp = transcript(proj, "privacy")

    def seed(rs):
        (proj / "data" / "seed.json").write_text(json.dumps({"records": rs}))
        fgit(proj, "add", "data")
        fgit(proj, "commit", "-qm", "unit:privacy")
    seed(rows(FIVE))
    assert stop(proj, tp)["decision"] == "block"
    seed(rows(FIVE)[::-1])
    assert stop(proj, tp) is None
    assert stop(proj, tp) is None                                      # the warned commit is not read again
    seed(rows(FIVE)[1:] + rows(FIVE)[:1])
    out = stop(proj, tp)
    assert out and out["decision"] == "block" and "changed the seed" in out["reason"]
    seed(rows(FIVE))
    assert stop(proj, tp) is None
    assert (proj / "STATUS.md").read_text().count("WARN pool (privacy commit") == 2



from test_051_s3_golden_names import _packets, _section  # noqa: E402

LIVE_S = {"s001": ["Worklist", "Open request"],
          "s002": ["Decision", "Denied", "Approve", "Show more", "Attach note", "Send to payer", "Reason", "Not covered"]}
_O, _D, _SM, _DN, _AT, _SE = ({"click": x} for x in ["Open request", "Decision", "Show more", "Denied", "Attach note",
                                                       "Send to payer"])
_CH = "On s002: choose 'Deny' in Decision."   # recorded "Deny"; the live option reads "Denied"; the eval compares a code
_KEY = {"key": "ArrowDown"}
SHAPES = {   # name: (golden, step_by_step without the seam lines, carried draft)
    "A_plain": ([_O, _D, _DN, _AT, _SE], ["On s001: open s002.", _CH], False),
    "B_key_between": ([_O, _D, _KEY, _DN, _AT, _SE], ["On s001: open s002.", _CH], False),
    "C_showmore_extra_line": ([_O, _D, _SM, _DN, _AT, _SE],
                              ["On s001: open s002.", _CH, "On s002: review the clinical notes."], False),
    "D_showmore_no_choose_line_carried": ([_O, _D, _SM, _DN, _AT, _SE],
                                          ["On s001: open s002.", "On s002: pick the decision."], True),
    "E_choice_last": ([_O, _D, _DN], ["On s001: open s002.", _CH], False),
    "F_key_no_choose_line_carried": ([_O, _D, _KEY, _DN, _AT, _SE],
                                     ["On s001: open s002.", "On s002: pick the decision."], True),
    "G_field_twice_one_choose": ([_O, _D, _D, _DN, _AT, _SE], ["On s001: open s002.", _CH], False),
    "H_fewer_lines_than_steps": ([_O, _D, _DN, _AT, _SE], ["On s001: open s002.", _CH], False),
    "I_two_choices_adjacent": ([_O, _D, _DN, {"click": "Reason"}, {"click": "Not covered"}, _AT, _SE],
                               ["On s001: open s002.", _CH, "On s002: choose 'Not covered' in Reason."], False),
}
SEAMS = {"draft wording": ["On s002: attach a note.", "On s002: submit."],
         "lines name the seams": ["On s002: click Attach note.", "On s002: click Send to payer."]}


@pytest.mark.parametrize("seams", list(SEAMS))
@pytest.mark.parametrize("shape", list(SHAPES))
def test_the_chosen_option_never_shows_and_named_seams_are_listed(tmp_path, shape, seams):
    """Nine shapes through the real fanout.brief. On an earlier draft the step-count drop fell short on C (an extra
    reading line), D (no choose line, a Show more) and F (no choose line, a key step) and named "Denied"."""
    import fanout
    golden, sbs, carried = SHAPES[shape]
    sbs = sbs + (SEAMS[seams] if len(golden) > 3 else [])
    types = _packets(tmp_path, LIVE_S, [{"id": "visit-1", "workflow": "wf-visit", "start": "/", "golden": golden,
                                         "step_by_step": sbs, "evals": CODE_EVAL}])
    if carried:
        _draft(tmp_path, "wf-visit.json", {"id": "wf-visit", "workflow": "wf-visit", "start": "TODO",
                                           "golden": golden, "step_by_step": [_CH],
                                           "evals": [_stub("Decision", "Deny")]})
    body = _section(fanout.brief(tmp_path, "u-pa", ["T1"], types, {}, ROUTES, 9101, False))
    assert '"Denied"' not in body and '"Not covered"' not in body and '"Show more"' not in body
    if seams == "lines name the seams" and len(golden) > 3:
        assert '"Attach note"' in body and '"Send to payer"' in body



import stop_nudge  # noqa: E402


def test_a_red_on_an_uncommitted_edit_that_was_reverted_is_stale(tmp_path):
    """the check read an uncommitted v2 of t1 (clone/tasks is not app, so the build line stays
    clean); t1 went back to v1. An earlier draft compared v1 with the committed blob and called the v2 RED fresh."""
    r, head = project(tmp_path, {"t1": "w1", "t2": "w1", "t3": "w2", "t4": "w2"})
    p = r / "clone" / "tasks" / "t1.json"
    v1 = p.read_bytes()
    p.write_text(json.dumps({"id": "t1", "workflow": "w1", "goal": "v2"}))
    rows = [f"RED t1 V2: {RED2}{V}", f"RED t2 V5: skips{V}"]
    _check_log(r, f"build: {head}", rows, ["t1", "t2", "t3", "t4"], "check_tasks-20261115T100000Z-1.log",
               int(time.time()) - 120)
    p.write_bytes(v1)
    _spend(r)
    _red, stale, _src, _green = build_hold._verdicts(r, sorted((r / "clone" / "tasks").glob("*.json")))
    assert stale["t1"][1] == "the task file changed after it started" and "t2" in _red


def test_an_older_log_with_no_blobs_line_and_a_touched_task_is_stale(tmp_path):
    """A log from before the blobs line: the start-vs-mtime rule, so a touched task is stale (fails open)."""
    r, _head, _rows = _real(tmp_path)
    p = r / "clone" / "evidence" / "check_tasks-20261115T100000Z-1.log"
    p.write_text("".join(ln for ln in p.read_text().splitlines(True) if not ln.startswith("check_tasks blobs:")))
    _touch(r)
    assert build_hold.floor_open(r) == []


def _big(tmp_path, n_tasks=40, n_logs=15, n_app=1000):
    """n_tasks in 10 workflows, n_app app files, n_logs full checks at one commit (two REDs a workflow), then a repair
    commit that rewrites every task file: each task misses on every log, the walk the review timed at 16.5 s."""
    tasks = {f"t{k:02d}": f"w{k % 10}" for k in range(n_tasks)}
    r, _ = project(tmp_path, tasks)
    for k in range(n_app):
        (r / f"a{k:04d}.js").write_text(f"x{k}")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "app")
    sha = git(r, "rev-parse", "HEAD")
    ids = sorted(tasks)
    rows = [f"RED {t} V2: {RED2} at {t}{V}" for t in ids]
    now = int(time.time())
    for j in range(n_logs):
        _check_log(r, f"build: {sha}", rows, ids, f"check_tasks-20261115T10{j:02d}00Z-1.log", now - 600 + j)
    for t, w in tasks.items():
        (r / "clone" / "tasks" / f"{t}.json").write_text(json.dumps({"id": t, "workflow": w, "goal": "repaired"}))
    git(r, "commit", "-qam", "repair")
    _spend(r)
    return r


def test_a_whole_stop_and_the_close_out_finish_inside_the_hook_window_at_40_tasks_by_15_logs(tmp_path, monkeypatch):
    """every block of a no-tool chain at cap 4, on 40 tasks x 15 logs after a repair commit, answers
    in under 3 s, and the block at CAP-1 delivers the close-out (recorded as given only with its text)."""
    monkeypatch.setenv("CLAUDE_CODE_STOP_HOOK_BLOCK_CAP", "4")
    r = _big(tmp_path)
    got = []
    for k in range(4):
        t0 = time.monotonic()
        text = stop_nudge.solo_stop(r, {"transcript_path": ""})
        got.append((time.monotonic() - t0, text))
        if text.startswith(CLOSE):
            break
    assert all(dt < 3.0 * SLACK for dt, _ in got), [round(dt, 2) for dt, _ in got]
    assert got[-1][1].startswith(CLOSE) and build_hold.closeout_given(r)


def test_a_freshness_walk_past_its_budget_holds_nothing_and_the_close_out_still_comes(tmp_path, monkeypatch):
    r, _head, _rows = _real(tmp_path)
    _touch(r)
    assert build_hold.floor_open(r)                             # the case is open
    monkeypatch.setattr(build_hold, "VERDICTS_BUDGET_S", -1.0)  # every walk is over budget at once
    assert build_hold.floor_open(r) == [] and build_hold.floor_stop(r, {"transcript_path": ""}) == ""
    text = build_hold.closeout_stop(r, {"transcript_path": ""}, again=True, reserved=True)
    assert text.startswith(CLOSE) and build_hold.closeout_given(r)


def test_a_close_out_cut_off_before_its_text_is_built_is_not_recorded_as_given(tmp_path, monkeypatch):
    """An earlier 0.51.2 draft bumped closeout:<segment> before the park walk, so a hook killed in that walk left
    the close-out recorded as given though the model never saw it."""
    r, _head, _rows = _real(tmp_path)

    def killed(root, when=""):
        raise SystemExit(1)   # the CLI kills the hook mid-walk (no except Exception catches it)
    monkeypatch.setattr(build_hold, "park_red_tasks", killed)
    with pytest.raises(SystemExit):
        build_hold.closeout_stop(r, {"transcript_path": ""}, again=True, reserved=True)
    assert not build_hold.closeout_given(r)


@pytest.mark.parametrize("top", ["build: 0123456789ab", "build: 0123456789ab (uncommitted changes: commit before "
                                 "citing this log)", "WARN build: the server serves 0123456789ab but the project HEAD "
                                 "is fedcba987654: restart the server on HEAD, or this log tests a different build"])
def test_a_log_whose_walks_and_replays_ran_on_different_builds_is_never_citable(tmp_path, top):
    """An earlier 0.51.2 draft replaced the top line with the replays' clean `build: <HEAD>`, so a walk of the old
    build was cited for the new one. Now every reader finds a WARN or a dirty line first."""
    import bench_common
    import validation_report
    import walk_golden as wg
    lines = [top, "walk: t1 GREEN"]
    wg.replays_note(lines, 0, "build: fedcba987654")
    assert lines[1] == "replays ran on: build: fedcba987654"
    p = tmp_path / "walk_golden-20261115T100000Z-1.log"
    p.write_text("\n".join(lines + ["RESULT: GREEN"]) + "\n")
    assert bench_common.clean_build(p.read_text()) is None
    assert validation_report.read_log(p)["sha"] in ("", "0123456789ab") and (
        validation_report.read_log(p)["dirty"] or validation_report.read_log(p)["sha"] == "")
    if top.startswith("WARN"):
        assert lines[0] == top


def test_check_tasks_logs_the_blob_of_every_task_file_it_read(tmp_path):
    """the log names, per task file, the git blob id of the bytes the check read, the one
    _task_fresh compares the file now against (it equals `git hash-object --no-filters` of that file: both sides hash
    the raw bytes, so a CRLF file under core.autocrlf compares as it is on disk)."""
    import subprocess
    import test_clean_check_tasks as tc
    root = tc.project(tmp_path, [tc.make_task("a-1"), tc.make_task("a-2")])
    subprocess.run([sys.executable, str(tc.SCRIPTS / "check_tasks.py"), "--quick"], cwd=root, capture_output=True,
                   text=True, timeout=60)
    text = next((root / "clone" / "evidence").glob("check_tasks-*.log")).read_text()
    line = next(ln for ln in text.splitlines() if ln.startswith("check_tasks blobs: "))
    got = dict(x.split("=", 1) for x in line.split(": ", 1)[1].split())
    want = {p.stem: subprocess.run(["git", "hash-object", "--no-filters", str(p)], capture_output=True,
                                   text=True).stdout.strip()
            for p in (root / "clone" / "tasks").glob("*.json")}
    assert got == want and len(got) == 2
