"""A task whose golden does not replay is moved out of the shipped set when the room ends (never shipped as a
working task, never leaving the set empty); a summary never counts a replay check that did not run as GREEN; an eval
that holds on the reset state is RED; a typed text compared by part is tried with its last word changed."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1] / "bench-clone" / "hooks"
SCRIPTS = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "validate-benchmark" / "scripts"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(SCRIPTS))
import build_hold  # noqa: E402
import check_tasks  # noqa: E402
import walk_golden as wg  # noqa: E402


# ---------------------------------------------------------------- park tasks whose golden does not replay

import subprocess  # noqa: E402


def _git(r, *a):
    return subprocess.run(["git", *a], cwd=r, check=True, capture_output=True, text=True).stdout.strip()


def _commit(r):
    _git(r, "add", "-A")
    _git(r, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x")


def _log(r, ids, red, name="check_tasks-20261114T090000Z-1.log", sha=None, start=None):
    """A full check_tasks log as check_tasks.py writes it: header, start line, REDs, build line, RESULT."""
    sha = sha if sha is not None else _git(r, "rev-parse", "HEAD")
    start = start if start is not None else int(time.time())
    lines = [f"check_tasks: {len(ids)} task(s)", f"check_tasks started {start}"]
    lines += [f"RED {i} V2: the golden replay does not pass (step 3 click 'X': no visible control)" for i in red]
    lines += [f"build: {sha}" if sha else "WARN build: the server reports no build sha (none)"]
    lines += [f"RESULT: RED — {len(red)} problem(s); first: x"]
    (r / "clone" / "evidence").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "evidence" / name).write_text("\n".join(lines) + "\n")


def _ws(tmp_path: Path, ids, red, status="# Status\nState: BUILDING\n"):
    r = tmp_path / "ws"
    (r / "clone" / "tasks").mkdir(parents=True)
    old = time.time() - 60
    for i in ids:
        (r / "clone" / "tasks" / f"{i}.json").write_text(json.dumps({"id": i, "workflow": "wf-1"}))   # 0.51: one recorded workflow (a task with none covers no other)
        os.utime(r / "clone" / "tasks" / f"{i}.json", (old, old))
    (r / "STATUS.md").write_text(status)
    (r / "app.js").write_text("v1")   # a tracked app file: an uncommitted fix edits it
    _git(r, "init", "-q")
    _commit(r)
    _log(r, ids, red)
    return r


def parked(r):
    d = r / "clone" / "private" / "drafts"
    return sorted(p.name for p in d.glob("*.json")) if d.exists() else []


def test_red_golden_tasks_move_to_private_drafts_with_reason(tmp_path):
    r = _ws(tmp_path, ["t1", "t2", "t3"], red=["t1", "t3"])
    note = build_hold.park_red_tasks(r)
    assert sorted(p.name for p in (r / "clone" / "tasks").glob("*.json")) == ["t2.json"]
    assert parked(r) == ["t1.red.json", "t3.red.json"]
    st = (r / "STATUS.md").read_text()
    assert "t1" in st and "t3" in st and "golden" in st.lower()
    assert "t1" in note and "commit" in note.lower()
    assert build_hold.park_red_tasks(r) == ""   # the moves left the tree changed: nothing more moves


def test_a_parked_copy_is_never_overwritten(tmp_path):
    r = _ws(tmp_path, ["t1", "t2"], red=["t1"])
    d = r / "clone" / "private" / "drafts"
    d.mkdir(parents=True)
    (d / "t1.red.json").write_text("earlier")
    build_hold.park_red_tasks(r)
    assert (d / "t1.red.json").read_text() == "earlier" and (d / "t1.red2.json").exists()


def test_all_tasks_red_are_kept_and_stated(tmp_path):
    r = _ws(tmp_path, ["t1", "t2"], red=["t1", "t2"])
    build_hold.park_red_tasks(r)
    assert sorted(p.name for p in (r / "clone" / "tasks").glob("*.json")) == ["t1.json", "t2.json"]
    assert parked(r) == []
    st = (r / "STATUS.md").read_text()
    assert "RED" in st and "t1" in st and "t2" in st


def test_task_edited_after_the_check_started_is_not_moved(tmp_path):
    r = _ws(tmp_path, ["t1", "t2"], red=["t1"])
    _log(r, ["t1", "t2"], ["t1"], start=int(time.time()) - 120)   # the task file (60 s old) changed after the start
    (r / "clone" / "tasks" / "t1.json").write_text(json.dumps({"id": "t1", "workflow": "wf-1", "goal": "edited"}))
    note = build_hold.park_red_tasks(r)
    assert (r / "clone" / "tasks" / "t1.json").exists() and "task check" in note


def test_a_check_of_an_older_head_moves_nothing(tmp_path):
    r = _ws(tmp_path, ["t1", "t2"], red=["t1"])
    (r / "app.js").write_text("fixed")
    _commit(r)
    note = build_hold.park_red_tasks(r)
    assert (r / "clone" / "tasks" / "t1.json").exists() and "none was moved" in note


def test_uncommitted_app_fix_moves_nothing(tmp_path):
    r = _ws(tmp_path, ["t1", "t2"], red=["t1"])
    (r / "app.js").write_text("fixed")
    build_hold.park_red_tasks(r)
    assert (r / "clone" / "tasks" / "t1.json").exists()


def test_a_log_with_no_build_line_moves_nothing(tmp_path):
    r = _ws(tmp_path, ["t1", "t2"], red=["t1"])
    _log(r, ["t1", "t2"], ["t1"], sha="")
    build_hold.park_red_tasks(r)
    assert (r / "clone" / "tasks" / "t1.json").exists()


def test_no_full_check_moves_nothing(tmp_path):
    r = _ws(tmp_path, ["t1", "t2"], red=["t1"])
    (r / "clone" / "tasks" / "t3.json").write_text("{}")   # 3 tasks now: the 2-task log is not the full check
    _commit(r)
    build_hold.park_red_tasks(r)
    assert (r / "clone" / "tasks" / "t1.json").exists()


def test_tasks_text_parks_when_the_room_has_ended(tmp_path, monkeypatch):
    r = _ws(tmp_path, ["t1", "t2"], red=["t1"])
    monkeypatch.setattr(build_hold, "room_state", lambda root: ("", True))
    assert "commit" in build_hold.tasks_text(r)   # the DONE write that meets the move is held once
    assert not (r / "clone" / "tasks" / "t1.json").exists() and parked(r) == ["t1.red.json"]
    assert build_hold.tasks_text(r) == "" or "refusal" not in build_hold.tasks_text(r)


def test_tasks_text_never_parks_while_the_room_runs(tmp_path, monkeypatch):
    r = _ws(tmp_path, ["t1", "t2"], red=["t1"])
    monkeypatch.setattr(build_hold, "room_state", lambda root: ("$1 of $9 spent", False))
    build_hold.tasks_text(r)
    assert (r / "clone" / "tasks" / "t1.json").exists()


# Probes with no git and no build line, so nothing may move.
def _plog(r, name, ids, red, mtime):
    lines = [f"check_tasks: {len(ids)} task(s)"] + [f"RED {i} V2: the golden replay does not pass (step 2 click 'Go': no visible control)" for i in red]
    lines += ["RESULT: RED"]
    p = r / 'clone' / 'evidence' / name
    p.write_text("\n".join(lines) + "\n")
    os.utime(p, (mtime, mtime))


def _pmk(r, ids, mtime):
    for i in ids:
        p = r / 'clone' / 'tasks' / f'{i}.json'
        p.write_text(json.dumps({'id': i}))
        os.utime(p, (mtime, mtime))


def test_probe_cascade_from_stale_log(tmp_path):
    r = tmp_path; (r / 'clone' / 'tasks').mkdir(parents=True); (r / 'clone' / 'evidence').mkdir(parents=True)
    (r / 'STATUS.md').write_text('# s\n')
    now = time.time()
    _pmk(r, ['a', 'b', 'c', 'd'], now - 7200)
    _plog(r, 'check_tasks-20261114T060000Z-1.log', ['a', 'b', 'c', 'd'], ['d'], now - 3600)
    _pmk(r, ['e', 'f'], now - 1800)
    _plog(r, 'check_tasks-20261114T090000Z-2.log', ['a', 'b', 'c', 'd', 'e', 'f'], ['e', 'f'], now - 60)
    build_hold.park_red_tasks(r)
    build_hold.park_red_tasks(r)
    left = sorted(p.stem for p in (r / 'clone' / 'tasks').glob('*.json'))
    assert 'd' in left, f"d (GREEN in the last full check) was moved by a stale 4-task log: {left}"


def test_probe_app_fixed_after_check(tmp_path):
    r = tmp_path; (r / 'clone' / 'tasks').mkdir(parents=True); (r / 'clone' / 'evidence').mkdir(parents=True)
    (r / 'STATUS.md').write_text('# s\n'); now = time.time()
    _pmk(r, ['a', 'b'], now - 600)
    _plog(r, 'check_tasks-20261114T090000Z-2.log', ['a', 'b'], ['a'], now - 300)
    (r / 'app').mkdir(); (r / 'app' / 'screen.js').write_text('fixed')
    build_hold.park_red_tasks(r)
    assert (r / 'clone' / 'tasks' / 'a.json').exists(), 'a moved though the app was fixed after the check'


def test_probe_task_edited_during_check(tmp_path):
    r = tmp_path; (r / 'clone' / 'tasks').mkdir(parents=True); (r / 'clone' / 'evidence').mkdir(parents=True)
    (r / 'STATUS.md').write_text('# s\n'); now = time.time()
    _pmk(r, ['a', 'b'], now - 900)
    os.utime(r / 'clone' / 'tasks' / 'a.json', (now - 200, now - 200))
    _plog(r, 'check_tasks-20261114T090000Z-2.log', ['a', 'b'], ['a'], now - 100)
    build_hold.park_red_tasks(r)
    assert (r / 'clone' / 'tasks' / 'a.json').exists(), 'a moved though edited after its replay ran'


def test_cascade_with_git_after_a_move(tmp_path):
    """With a real HEAD: after the first move, an older log for the remaining count never moves more."""
    r = _ws(tmp_path, ["a", "b", "c", "d"], red=["d"])
    _log(r, ["a", "b", "c", "d"], ["d"], name="check_tasks-20261114T060000Z-1.log")
    for i in ("e", "f"):
        (r / "clone" / "tasks" / f"{i}.json").write_text('{"workflow": "wf-1"}')
        os.utime(r / "clone" / "tasks" / f"{i}.json", (time.time() - 30,) * 2)
    _commit(r)
    _log(r, list("abcdef"), ["e", "f"], name="check_tasks-20261114T090000Z-2.log")
    build_hold.park_red_tasks(r)
    _commit(r)   # the lead commits the removal
    build_hold.park_red_tasks(r)
    assert (r / "clone" / "tasks" / "d.json").exists() and parked(r) == ["e.red.json", "f.red.json"]


# ---------------------------------------------------------------- a check that did not run is never GREEN

def test_summary_counts_skipped_replays_as_skip_not_green():
    findings = [{'check': 'V1', 'verdict': 'RED', 'task': 'a', 'msg': 'bad eval type'},
                {'check': 'replay', 'verdict': 'WARN', 'task': 'a',
                 'msg': 'replay checks skipped until its V1 schema and V17 draft REDs are fixed'},
                {'check': 'V3', 'verdict': 'GREEN', 'task': 'b', 'msg': 'ok'}]
    lines = check_tasks.summarize(findings, ['a', 'b'], ['V1', 'V3', 'V12'])
    v3 = next(l for l in lines if l.startswith('V3 '))
    v12 = next(l for l in lines if l.startswith('V12 '))
    assert '1 GREEN' in v3 and '1 SKIP' in v3, v3
    assert '1 GREEN' in v12 and '1 SKIP' in v12, v12
    v1 = next(l for l in lines if l.startswith('V1 '))
    assert 'SKIP' not in v1 or '0 SKIP' in v1


# ---------------------------------------------------------------- evals checked on the zoo app

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_clean_dynamic import Log, jm, project, q, small, verdicts  # noqa: E402
from zoo_dynamic_app import make_server, url  # noqa: E402

PADDING = small('pad', [{'click': 'Open', 'nth': 1}, {'fill': 'Zip', 'text': '7781'}, {'click': 'Save'}],
                [jm(q('A2', 'zip'), '7781'), jm(q('A2', 'shipping'), 'ground')], 'Set order A2 zip to "7781" and save.')
LOOSE = small('loose', [{'click': 'Open', 'nth': 3}, {'fill': 'Contact', 'text': 'Rae Sun'}, {'click': 'Save'}],
              [{'type': 'jmespath', 'query': f'norm({q("A4", "contact")})', 'contains_value': 'rae'}],
              'Set order A4 contact to "Rae Sun" and save.')
PHRASE = small('phrase', [{'click': 'Open', 'nth': 0}, {'fill': 'Note', 'text': 'Called the payer and the auth was approved today'}, {'click': 'Save'}],
               [{'type': 'jmespath', 'query': f'norm({q("A1", "note")})', 'contains_value': 'auth was approved'}],
               'Open order A1 and note that you called the payer and the auth was approved today, then save.')
WHOLE = small('whole', [{'click': 'Open', 'nth': 2}, {'fill': 'Contact', 'text': 'Ivo Moss'}, {'click': 'Save'}],
              [{'type': 'jmespath', 'query': f'norm({q("A3", "contact")})', 'expected_value': 'ivo moss'}],
              'Set order A3 contact to "Ivo Moss" and save.')


@pytest.fixture(scope='module')
def zoo_run(tmp_path_factory):
    srv = make_server()
    root = project(tmp_path_factory.mktemp('zparking'), [PADDING, LOOSE, WHOLE, PHRASE], [url(srv)], auto=True)
    rows = wg.check_counterexamples(root, [PADDING, LOOSE, WHOLE, PHRASE], Log())
    srv.shutdown()
    return rows


def test_an_eval_holding_on_the_reset_state_is_red(zoo_run):
    assert verdicts(zoo_run).get(('pad', 'V3')) == 'RED', [r for r in zoo_run if r['task'] == 'pad']
    msg = ' '.join(r['msg'] for r in zoo_run if r['task'] == 'pad' and r['check'] == 'V3' and r['verdict'] == 'RED')
    assert 'eval 1' in msg and 'reset' in msg


def test_typed_text_compared_by_part_is_tried_with_its_last_word_changed(zoo_run):
    assert verdicts(zoo_run).get(('loose', 'V4')) == 'RED', [r for r in zoo_run if r['task'] == 'loose']


def test_whole_text_comparison_stays_green(zoo_run):
    v = verdicts(zoo_run)
    assert v.get(('whole', 'V4')) == 'GREEN' and v.get(('whole', 'V3')) == 'GREEN', [r for r in zoo_run if r['task'] == 'whole']


# ---------------------------------------------------------------- no run ends without its state line

from test_build_hold import CONT, SCORE, commit, root, stop  # noqa: E402,F401
import holds  # noqa: E402

CLOSE = "would end the run with no State: DONE line"


def test_a_stop_past_the_held_stops_gets_the_close_out_once_then_goes_through(root):
    """Once the held stops run out, the next stop names the close-out once per segment (with no resumes the run
    would otherwise end with no State: DONE line); the one after goes through."""
    assert stop(root).startswith(SCORE)
    assert all(CONT in stop(root) for _ in range(build_hold.CONT_CAP))
    close = stop(root)
    assert CLOSE in close and "State: DONE" in close and "Complete: no" in close and "Open questions" in close
    assert "commit" in close.lower()
    assert stop(root) == ""
    assert stop(root) == ""
    holds.mark_segment(root, "resume")   # a new segment gets its own close-out after its own held stops
    out = [stop(root) for _ in range(build_hold.CONT_CAP + 3)]
    assert sum(CLOSE in x for x in out) == 1 and out[-1] == ""


def test_the_close_out_never_fires_once_done_is_written(root):
    for _ in range(build_hold.CONT_CAP + 1):
        stop(root)
    (root / "STATUS.md").write_text("# Status\nState: DONE\n")
    holds.bump(root, "done_reprompt")
    assert stop(root) == ""


def test_the_close_out_lets_done_through_the_task_hold(root, monkeypatch):
    monkeypatch.setattr(build_hold, "tasks_text", lambda r, t="": "the last task check on this build is RED (2 problem(s))")
    assert build_hold.done_refusal(root) is not None
    for _ in range(build_hold.CONT_CAP + 2):
        stop(root)
    assert build_hold.done_refusal(root) is None   # the session is ending: DONE with Complete: no beats no state line


def test_the_close_out_parks_red_tasks_before_the_room_ends(root):
    (root / "clone" / "tasks").mkdir(parents=True)
    (root / "clone" / "evidence").mkdir(parents=True, exist_ok=True)
    old = time.time() - 60
    for i in ("t1", "t2"):
        (root / "clone" / "tasks" / f"{i}.json").write_text('{"workflow": "wf-1"}')
        os.utime(root / "clone" / "tasks" / f"{i}.json", (old, old))
    commit(root)
    _log(root, ["t1", "t2"], ["t1"])
    texts = [stop(root) for _ in range(build_hold.CONT_CAP + 4)]
    close = [x for x in texts if CLOSE in x]
    assert len(close) == 1 and "t1" in close[0]
    assert parked(root) == ["t1.red.json"] and (root / "clone" / "tasks" / "t2.json").exists()
    assert "t1" in (root / "STATUS.md").read_text()


def test_a_contains_phrase_on_free_text_gets_no_near_miss(zoo_run):
    """V9 accepts a contains() phrase as coverage of free text (6+ words); the near miss leaves it alone."""
    assert not [r for r in zoo_run if r['task'] == 'phrase' and 'near miss' in r['msg']], [r for r in zoo_run if r['task'] == 'phrase']
    assert verdicts(zoo_run).get(('phrase', 'V4')) != 'RED', [r for r in zoo_run if r['task'] == 'phrase' and r['check'] == 'V4']


# ---------------------------------------------------------------- a fault in the check never moves a task

def test_hook_and_walker_agree_on_the_v2_wording():
    assert build_hold.V2_FAILS == wg.V2_FAILS and build_hold.WALKER_FAULT == wg.WALKER_FAULT
    assert not wg.V2_INFRA.startswith(wg.V2_FAILS)


@pytest.mark.parametrize("reason", [
    f"{wg.V2_INFRA} (no replay worker is left (its browser stopped)): a fault in the check",
    f"{wg.V2_INFRA} (no replay finished for 180 s (a replay hangs)): a fault in the check",
    f"{wg.V2_INFRA} (['step 2 click \\'Open\\': TargetClosedError: Target page, context or browser has been closed']): x",
    f"{wg.V2_FAILS} (['step 3 click \\'X\\': {wg.WALKER_FAULT} while looking for control \\'X\\' (TypeError)']): fix",
])
def test_an_infrastructure_red_in_a_fresh_check_moves_nothing(tmp_path, reason):
    r = _ws(tmp_path, ["t1", "t2"], red=[])
    _log(r, ["t1", "t2"], [])
    log = r / "clone" / "evidence" / "check_tasks-20261114T090000Z-1.log"
    log.write_text(log.read_text().replace("RESULT:", f"RED t1 V2: {reason}\nRESULT:"))
    assert build_hold.park_red_tasks(r) == ""
    assert (r / "clone" / "tasks" / "t1.json").exists() and parked(r) == []


def test_a_driver_error_during_the_golden_replay_is_v2_infra(monkeypatch, tmp_path):
    """The replay's own exception path (walk_golden: a step that raises) reports V2_INFRA, not V2_FAILS."""
    real = wg.do_step

    def boom(page, step, cfg):
        if step.get('text') == 'Kaboom Ville':
            raise RuntimeError('Target page, context or browser has been closed')
        return real(page, step, cfg)
    monkeypatch.setattr(wg, 'do_step', boom)
    t = small('boom', [{'click': 'Open', 'nth': 0}, {'fill': 'City', 'text': 'Kaboom Ville'}, {'click': 'Save'}],
              [jm(f'norm({q("A1", "city")})', 'kaboom ville')], 'Set order A1 city to "Kaboom Ville" and save.')
    srv = make_server()
    try:
        root = project(tmp_path, [t], [url(srv)])
        rows = wg.check_counterexamples(root, [t], Log())
    finally:
        srv.shutdown()
    v2 = [r['msg'] for r in rows if r['task'] == 'boom' and r['check'] == 'V2' and r['verdict'] == 'RED']
    assert v2 and v2[0].startswith(wg.V2_INFRA), rows


# ---------------------------------------------------------------- late stops, resumes and a dirty tree

from test_build_hold import _spend  # noqa: E402


def _room_ended(r, monkeypatch):
    holds.bump(r, "room_quoted")
    monkeypatch.setattr(build_hold, "room_state", lambda root: ("", True))
    monkeypatch.setattr(build_hold, "agents_active", lambda root: False)


def test_a_stale_check_at_the_rooms_end_still_says_write_done_now(tmp_path, monkeypatch):
    """Past the room's end there is only the margin for the commit and DONE; a stale check is reported, and the
    REDs listed under UNVERIFIED, never a new full check that can run the run into its wall cap."""
    r = _ws(tmp_path, ["t1", "t2"], red=["t1"])
    (r / "app.js").write_text("fixed")   # uncommitted: the check is stale
    _room_ended(r, monkeypatch)
    note = build_hold.room_end_notice(r)
    assert "write State: DONE now" in note and "UNVERIFIED" in note, note
    assert "run a full task check" not in note and "restart the server" not in note, note
    assert (r / "clone" / "tasks" / "t1.json").exists()


def test_all_tasks_kept_red_still_says_write_done(tmp_path):
    r = _ws(tmp_path, ["t1", "t2"], red=["t1", "t2"])
    assert "then write State: DONE" in build_hold.park_red_tasks(r)


def test_the_close_out_with_a_stale_check_asks_for_no_new_check(tmp_path):
    r = _ws(tmp_path, ["t1", "t2"], red=["t1"])
    (r / "app.js").write_text("fixed")
    close = build_hold.closeout_stop(r, {})
    assert "State: DONE" in close and "UNVERIFIED" in close and "run a full task check" not in close, close


def test_the_close_out_waits_while_a_resume_remains(root, monkeypatch):
    """With a resume left the launcher continues the run, so a DONE now would end it with budget unused."""
    _spend(root, 3.0, 30, resumes=2)
    assert build_hold.closeout_stop(root, {}) == ""
    monkeypatch.setattr(build_hold.holds, "past_finish", lambda r, t="": (95.0, 90.0))
    assert CLOSE in build_hold.closeout_stop(root, {})


def test_the_close_out_fires_on_the_last_resume(root):
    _spend(root, 3.0, 30, resumes=5)
    assert CLOSE in build_hold.closeout_stop(root, {})


def test_an_untracked_scratch_file_does_not_block_parking(tmp_path):
    """The same dirty test as the build note's: untracked files do not make a checked HEAD stale."""
    r = _ws(tmp_path, ["t1", "t2"], red=["t1"])
    (r / "scratch.py").write_text("x")
    build_hold.park_red_tasks(r)
    assert parked(r) == ["t1.red.json"]


# ---------------------------------------------------------------- a task names the workflow it covers

import worklist  # noqa: E402
from test_scoreboard import commit as sb_commit, crawl_share, mkproj, review, scores  # noqa: E402
import scoreboard as sb  # noqa: E402


def _wtask(r, name, wf=None):
    (r / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    t = {"id": name, "goal": "g", "evals": []}
    if wf is not None:
        t["workflow"] = wf
    (r / "clone" / "tasks" / f"{name}.json").write_text(json.dumps(t))


def _board(tmp_path, tasks):
    r = mkproj(tmp_path)   # two recorded workflows: wf-one, wf-two
    for name, wf in tasks:
        _wtask(r, name, wf)
    sha = sb_commit(r)
    crawl_share(r, sha, T01=1.0, T02=1.0, T03=1.0)
    for sid in ("s001", "s002"):
        review(r, sid, "### Structural\n- none\n")
    scores(r, **{s: (0.7, 0.95) for s in ("s001", "s002", "s003")})
    return r


def test_two_tasks_on_one_workflow_leave_the_other_without_a_task(tmp_path):
    """Two tasks on the first workflow do not cover the second: Next names the workflow with no task instead of
    moving on to second-record variants."""
    r = _board(tmp_path, [("a", "wf-one"), ("b", "wf-one")])
    d = sb.collect(r)
    assert [f["task"] for f in d["flows"]] == [True, False]
    assert "workflow W2 has no task yet" in sb.next_line(d), sb.next_line(d)
    item = next(i for i in worklist.items(r) if i["n"] == "3")
    assert not item["done"] and "1 workflow(s) without a task" in item["detail"], item


def test_tasks_naming_each_workflow_cover_both(tmp_path):
    r = _board(tmp_path, [("a", "wf-one"), ("b", "two")])   # the wf- prefix is optional
    d = sb.collect(r)
    assert [f["task"] for f in d["flows"]] == [True, True]
    assert "has no task" not in sb.next_line(d)


def test_tasks_without_the_field_cover_nothing(tmp_path):
    """A task must name its workflow; the count fallback is gone, so an unnamed task covers no workflow."""
    r = _board(tmp_path, [("a", None), ("b", None)])
    d = sb.collect(r)
    assert [f["task"] for f in d["flows"]] == [False, False]


def test_the_task_schema_accepts_the_workflow_field():
    import check_tasks as ct
    r, w = ct._unknown_keys({"id": "x", "workflow": "wf-one"}, ct.KNOWN_TASK_KEYS, "")
    assert not r and not w


def test_a_misspelt_workflow_name_covers_nothing(tmp_path):
    """A typo must not fall back to the count match and stand in for a missing workflow."""
    assert worklist.flow_tasks(['wf-referral', 'wf-appeal'], ['wf-referal', 'wf-referral']) == [1, None]
    assert worklist.flow_tasks(['wf-referral', 'wf-appeal'], [None, 'wf-referral']) == [1, None]   # no field: nothing
    r = _board(tmp_path, [("a", "wf-one"), ("b", "wf-on")])
    d = sb.collect(r)
    assert [f["task"] for f in d["flows"]] == [True, False]
    item = next(i for i in worklist.items(r) if i["n"] == "3")
    assert "task b names workflow wf-on: every task names the recorded workflow it runs in `workflow`, one of wf-one, wf-two" in item["detail"], item
