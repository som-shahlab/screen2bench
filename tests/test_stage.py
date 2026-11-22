"""stage.py: the solo build's stages. Each rule is shown to fire on a broken fixture and stay quiet on a good one."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
SCRIPTS = PLUGIN / "skills" / "clone-from-videos" / "scripts"
REFS = PLUGIN / "skills" / "clone-from-videos" / "references"
sys.path.insert(0, str(SCRIPTS))
import stage  # noqa: E402

GREEN = {k: "GREEN" for k in (*stage.FINISH_STEPS, "reach", "look", "review", "seed")}


def g(root, *a):
    return subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *a],
                          capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def proj(tmp_path):
    root = tmp_path / "proj"
    (root / "clone" / "tasks").mkdir(parents=True)
    (root / "clone" / "trace").mkdir()
    (root / "clone" / "config.json").write_text('{"build_mode": "solo"}')
    (root / ".gitignore").write_text("clone/evidence/\nclone/private/\n")
    for t in ("t1", "t2"):
        (root / "clone" / "tasks" / f"{t}.json").write_text(json.dumps({"id": t, "golden": [{"click": "Go"}]}))
    (root / "clone" / "trace" / "screens.md").write_text("s001 | / | list\ns002 | /r/1 | record\n")
    (root / "app.js").write_text("1\n")
    (root / "clone" / "private").mkdir()  # stage 1's own look process done (git-ignored, as in a build)
    (root / "clone" / "private" / "layout.md").write_text("".join(f"- region {k}\n" for k in range(15)))
    (root / "clone" / "private" / "runs.json").write_text('{"compare_sheet": 1}')
    (root / "clone" / "evidence").mkdir()                 # the request's task checker passed (a hard gate)
    (root / "clone" / "evidence" / "validate.txt").write_text("ok\nEXIT 0\n")
    g(root, "init", "-q")
    g(root, "add", "-A")
    g(root, "commit", "-qm", "build")
    return root


def check(root, drop=(), **over):
    """A full quick_check result on HEAD: the JSON beside its text, as quick_check writes them."""
    head = g(root, "rev-parse", "--short", "HEAD")
    ev = root / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    steps = {k: v for k, v in {**GREEN, **over}.items() if k not in drop}
    (ev / f"quick-{head}.txt").write_text("".join(f"{k}: {v}\n" for k, v in steps.items()) + f"RESULT: X head {head}\n")
    (ev / f"quick-{head}.json").write_text(json.dumps({"head": head, "steps": {k: {"verdict": v, "lines": []}
                                                                              for k, v in steps.items()}}))


def commit(root, path="app.js", body="2\n"):
    (root / path).write_text(body)
    g(root, "add", "-A")
    g(root, "commit", "-qm", "more")


def nxt(root):
    return stage.advance(root, stage.current(root))


def test_every_stage_text_is_short_and_mentions_no_later_stage_tool():
    # visual first: the fidelity review runs right after the first pass, so stage 1 names it
    later_tools = {1: ("frame_spec", "llm_judge"), 2: ("llm_judge",), 3: (), 4: (), 5: ()}
    for n, *_ in stage.STAGES:
        body = (REFS / f"stage-{n}.md").read_text()
        # a guideline, not a hard word cap (1250 from clean2.7, which says a decision's goal never names the answer and a
        # missing inventory row is the build's to seed; 1200 from clean2.6: stage 3 names the task inventory, whose text replaced
        # a one-line quota; cutting other stage-3 guidance to fit would change behaviour beyond the task count)
        # 0.52: the task standard stage 3 must carry verbatim (test_task_coherence) is shared text, so it is not counted
        import guides
        own = len(body.split()) - (len(guides.TASK_STANDARD.split()) if " ".join(guides.TASK_STANDARD.split())
                                   in " ".join(body.split()) else 0)
        assert own <= 1250, (n, own)
        assert not [t for t in later_tools[n] if t in body], n


def test_show_prints_the_stage_with_absolute_paths_and_how_it_ends(proj):
    out = stage.show(proj, 1)
    assert out.startswith("STAGE 1 of 5: replicate and deliver")
    assert "$N/" not in out and "<plugin>/" not in out and str(SCRIPTS) in out and "moves on to stage 2" in out
    out2 = stage.show(proj, 2)    # long checks in the foreground, never a background task left running
    assert "--next" in out2 and "600000" in out2 and "run_in_background" in out2  # checks in the background


@pytest.mark.parametrize("app, committed, moves", [
    ("// T01\n", True, True),                 # every brief type has committed code: stage 2, tagged
    ("// T01\n", False, False),               # complete but uncommitted: a note, still stage 1
    ("// nothing\n", True, False),            # a type without code: stage 1
])
def test_stage_1_moves_on_by_itself_once_the_first_pass_is_committed(proj, app, committed, moves):
    """Stage 1 ends with the first pass (every brief type has a `// Tnn` marker), not with a full check."""
    (proj / "clone" / "private" / "brief.md").write_text("- T01 · workflow · 1 screen(s) · x\n")
    (proj / "app").mkdir()
    (proj / "app" / "a.js").write_text(app)
    if committed:
        g(proj, "add", "-A")
        g(proj, "commit", "-qm", "first pass")
    out = stage.show(proj, stage.current(proj))
    assert stage.current(proj) == (2 if moves else 1)
    assert out.split("\n\n", 1)[1].startswith("STAGE 2 of 5") if moves else "STAGE 1 of 5" in out
    assert ("stage-1-ok" in g(proj, "tag").split()) is moves
    assert ("commit it once" in out) is (app.startswith("// T01") and not committed)


@pytest.mark.parametrize("state,ok,says", [
    ("nocheck", False, "No full quick_check covers HEAD"),
    ("dirty", False, "Uncommitted changes"),
    ("finish_red", False, "privacy_gate RED"),
    ("validator_red", True, "Stage 1 passed"),               # the request's task checker never holds a stage
    ("validator_none", True, "Stage 1 passed"),
    ("green", True, "Stage 1 passed"),
])
def test_stage_1_advances_only_on_a_full_check_with_the_hard_gates_green(proj, state, ok, says):
    if state != "nocheck":
        check(proj, **({"privacy_gate": "RED"} if state == "finish_red" else {}))
    v = proj / "clone" / "evidence" / "validate.txt"
    if state == "validator_red":
        v.write_text("EXIT 0\nrerun\nEXIT 2\n")                 # the last recorded run decides
    elif state == "validator_none":
        v.rename(proj / "v.txt")
    if state == "dirty":
        (proj / "app.js").write_text("changed\n")
    code, msg = nxt(proj)
    assert (code == 0) is ok and says in msg, msg
    assert stage.current(proj) == (2 if ok else 1)
    tags = g(proj, "tag").split()
    assert (("parity" in tags and "stage-1-ok" in tags) if ok else not tags)
    if ok:
        assert msg.split("\n\n", 1)[1].startswith("STAGE 2 of 5")


def test_every_red_but_the_hard_gates_is_a_to_do_that_never_holds_a_stage(proj):
    """Only the server, reset, the request's task checker and privacy hold; golden walks, check_tasks,
    reach, recorded_screens, look, the review and the layout process are a to-do list, and nothing is left to defer."""
    (proj / "clone" / "private" / "layout.md").write_text("one line\n")
    reds = ("walk_golden", "contract", "check_tasks", "reach", "recorded_screens", "look", "review", "style", "tasks")
    check(proj, **{k: "RED" for k in reds})
    code, msg = nxt(proj)
    assert code == 0 and stage.current(proj) == 2, msg
    assert "To do (advisory, never a hold): " in msg and all(k in msg for k in reds) and "layout.md has 1" in msg
    assert stage.main([str(proj), "--defer", "reach", "--reason", "x"]) == 1   # no own step is left to defer


@pytest.mark.parametrize("harm,says", [
    ("step", "seed went from GREEN at stage-1-ok to RED (a to-do"),
    ("task", "task(s) at stage-1-ok are gone"),
    ("golden", "golden path(s) at stage-1-ok are gone"),
    ("screen", "screens.md line(s) at stage-1-ok are gone"),
    ("eval", "1 task(s) check less than at stage-1-ok"),
    ("loosen", "1 task(s) check less than at stage-1-ok"),
    (None, "Stage 2 passed"),
])
def test_a_later_stage_that_makes_anything_worse_than_the_last_tag_is_refused(proj, harm, says):
    ev = [{"type": "jmespath", "query": "a", "expected_value": 1}, {"type": "jmespath", "query": "b", "expected_value": 2}]
    commit(proj, "clone/tasks/t1.json", json.dumps({"id": "t1", "golden": [{"click": "Go"}], "evals": ev}))
    check(proj)
    assert nxt(proj)[0] == 0
    if harm == "task":
        g(proj, "rm", "-q", "clone/tasks/t2.json")
        g(proj, "commit", "-qm", "drop")
    elif harm == "golden":
        commit(proj, "clone/tasks/t2.json", json.dumps({"id": "t2", "golden": []}))
    elif harm == "screen":
        commit(proj, "clone/trace/screens.md", "s001 | / | list\n")
    elif harm in ("eval", "loosen"):
        new = ev[:1] if harm == "eval" else [ev[0], {"type": "jmespath", "query": "b", "contains_value": 2}]
        commit(proj, "clone/tasks/t1.json", json.dumps({"id": "t1", "golden": [{"click": "Go"}], "evals": new}))
    else:
        commit(proj)
    check(proj, **({"seed": "RED"} if harm == "step" else {}))
    code, msg = nxt(proj)
    soft = harm in ("eval", "loosen", "step")  # a non-gate step going RED is a to-do: the checks ask for these changes, so they are noted, never a block
    assert (code == 0) is (harm is None or soft) and says in msg, msg
    if harm and not soft:
        assert "--revert" in msg and "git show" in msg
    if soft:
        assert "Noted since" in msg and "--revert" not in msg
    if harm == "step":
        check(proj, check_env="RED")                       # a hard gate still holds
        assert nxt(proj)[0] == 1


def test_revert_puts_tracked_files_back_at_the_last_tag_and_commits(proj):
    check(proj)
    assert nxt(proj)[0] == 0
    g(proj, "rm", "-q", "clone/tasks/t2.json")
    commit(proj, "new.js", "x\n")
    code, msg = stage.revert(proj, stage.current(proj))
    assert code == 1 and "--revert --yes" in msg and (proj / "new.js").exists()   # shows what it would discard
    code, msg = stage.revert(proj, stage.current(proj), yes=True)
    assert code == 0 and (proj / "clone" / "tasks" / "t2.json").is_file() and not (proj / "new.js").exists()
    assert "covers them" in msg and "run the full" not in msg   # the tag's check covers the reverted tree
    assert (proj / "app.js").read_text() == "1\n"
    assert g(proj, "status", "--porcelain", "--untracked-files=no") == ""
    assert g(proj, "log", "-1", "--format=%s") == "revert to stage-1-ok"
    assert (proj / "clone" / "config.json").is_file()


def test_an_old_format_check_is_read_from_its_text(proj):
    head = g(proj, "rev-parse", "--short", "HEAD")
    ev = proj / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / f"quick-{head}.txt").write_text("walk_golden: RED (4s)\nprivacy_gate: RED\nRESULT: RED\n")
    assert stage.verdicts(ev / f"quick-{head}.txt")["walk_golden"] == "RED"
    assert stage.verdicts(ev / f"quick-{head}.txt")["privacy_gate"] == "RED"
    assert nxt(proj)[0] == 1


def test_stage_file_out_of_range_or_garbage_reads_as_a_valid_stage(proj):
    (proj / "clone" / "private").mkdir(parents=True, exist_ok=True)
    for body, want in (("9\n", 5), ("0\n", 1), ("x\n", 1)):
        (proj / "clone" / "private" / "stage").write_text(body)
        assert stage.current(proj) == want
    assert re.search(r"Stage 5 is the last", stage.advance(proj, 5)[1])


@pytest.mark.parametrize("drop", ["privacy_gate", "check_env"])
def test_a_finish_step_missing_from_the_check_is_never_a_pass(proj, drop):
    """A finish step left out of the check (version skew or a cut-short run) never reads as not RED."""
    check(proj, drop=(drop,))
    code, msg = nxt(proj)
    assert code == 1 and f"{drop} (not in the check)" in msg, msg


def test_a_json_result_for_another_commit_is_not_read(proj):
    """A stale or copied JSON beside the text: the text decides."""
    check(proj)
    head = g(proj, "rev-parse", "--short", "HEAD")
    ev = proj / "clone" / "evidence"
    (ev / f"quick-{head}.txt").write_text("walk_golden: RED\nprivacy_gate: RED\nRESULT: RED\n")
    d = json.loads((ev / f"quick-{head}.json").read_text())
    d["head"] = "0000000"
    (ev / f"quick-{head}.json").write_text(json.dumps(d))
    assert stage.verdicts(ev / f"quick-{head}.txt")["walk_golden"] == "RED"
    assert stage.verdicts(ev / f"quick-{head}.txt")["privacy_gate"] == "RED"


@pytest.mark.parametrize("n", range(1, len(stage.STAGES) + 1))
def test_every_path_a_stage_prints_exists(proj, n):
    """Every references/ path a stage prints resolves from the project's directory."""
    out = stage.show(proj, n)
    paths = [m for m in re.findall(r"(?:(?<=[\s`(])|^)(/[\w./-]+\.(?:md|py|sh))", out, re.M) if "<" not in m]
    assert paths or n == len(stage.STAGES), out[:200]
    missing = [p for p in paths if not Path(p).exists() and not p.startswith(str(proj))]
    assert not missing, missing
    assert "`references/" not in out


@pytest.mark.parametrize("then,now,worse", [
    ({"look_mean": 0.50, "text_found": 80, "text_total": 100}, {"look_mean": 0.48, "text_found": 79, "text_total": 100}, 0),
    ({"look_mean": 0.50}, {"look_mean": 0.40}, 1),
    ({"text_found": 80, "text_total": 100}, {"text_found": 70, "text_total": 100}, 1),
    ({}, {"look_mean": 0.1}, 0),                       # nothing measured at the tag: nothing to compare
])
def test_a_fidelity_drop_inside_a_step_is_a_regression(proj, then, now, worse):
    """A clear drop in mean look or text found since the tag is a regression; a small one is not."""
    check(proj)
    head = g(proj, "rev-parse", "--short", "HEAD")
    j = proj / "clone" / "evidence" / f"quick-{head}.json"
    d = json.loads(j.read_text())
    j.write_text(json.dumps({**d, "metrics": then}))
    assert nxt(proj)[0] == 0
    commit(proj)
    check(proj)
    head = g(proj, "rev-parse", "--short", "HEAD")
    j = proj / "clone" / "evidence" / f"quick-{head}.json"
    j.write_text(json.dumps({**json.loads(j.read_text()), "metrics": now}))
    code, msg = nxt(proj)
    assert code == 0 and (("down from" in msg) is bool(worse)), msg  # a note, never a block


def timed(root, budget, ago_min):
    """A stated budget (clone/config.json budget_min) and a build_start marker ago_min minutes ago: the faked clock."""
    cfg = json.loads((root / "clone" / "config.json").read_text())
    if budget is not None:
        cfg["budget_min"] = budget
    (root / "clone" / "config.json").write_text(json.dumps(cfg))
    g(root, "commit", "-qam", "budget", "--allow-empty")
    (root / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "private" / "build_start").write_text(f"{stage.time.time() - ago_min * 60:.0f}\n")


INFO = "(information: no clock closes out open work; FINISH NOW comes only near the run's spend or time limit)."


@pytest.mark.parametrize("budget,ago,says", [
    (None, 50, ""),                                                                     # no stated budget: no time line
    (120, 10, f"Time: minute 10; the request states 120 minutes {INFO}"),
    (60, 55, f"Time: minute 55; the request states 60 minutes {INFO}"),   # past the stated time: still information
])
def test_the_time_line_reports_the_minute_against_the_stated_time_as_information(proj, budget, ago, says):
    """No wrap-up point and no late mode; the minute is information only."""
    timed(proj, budget, ago)
    assert not hasattr(stage, "late") and not hasattr(stage, "deadline") and not hasattr(stage, "RELEASE_FRAC")
    assert stage.elapsed(proj) == f"{ago} min since the build started"
    out = stage.show(proj, 1)
    assert (says in out) if says else "Time:" not in out
    assert "wrap-up" not in out
    (proj / "clone" / "private" / "build_start").unlink()   # no marker: the first commit, as before
    assert stage.elapsed(proj).endswith("since the first commit")


def test_stage_3_always_goes_on_to_stage_4(proj):
    check(proj)
    (proj / "clone" / "private" / "stage").write_text("3\n")
    timed(proj, 120, 70)                                     # stage 3 before minute 75: on to stage 4
    check(proj)
    assert nxt(proj)[0] == 0 and stage.current(proj) == 4
    (proj / "clone" / "private" / "stage").write_text("3\n")
    timed(proj, 120, 110)                                    # no minute trigger skips a stage
    check(proj)
    code, msg = nxt(proj)
    assert code == 0 and stage.current(proj) == 4 and "skipped" not in msg


@pytest.mark.parametrize("path,covered", [("clone/trace/screens.md", True), ("STATUS.md", True), ("app/a.js", False)])
def test_gates_evidence_stays_current_across_a_notes_or_screens_md_commit(tmp_path, path, covered):
    """gates.py checks no screen ledger, so a commit that only changes notes or screens.md keeps its result current;
    a full quick_check still re-runs after screens.md."""
    g = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=tmp_path, check=True,
                                  capture_output=True, text=True).stdout.strip()
    for p in ("app/a.js", "clone/trace/screens.md", "STATUS.md"):
        (tmp_path / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / p).write_text("1\n")
    (tmp_path / ".gitignore").write_text("clone/evidence/\n")
    g("init", "-q"), g("add", "-A"), g("commit", "-qm", "a")
    ev = tmp_path / "clone" / "evidence"
    ev.mkdir()
    (ev / f"gates-{g('rev-parse', '--short', 'HEAD')}.txt").write_text("RESULT: GREEN\n")
    (tmp_path / path).write_text("2\n")
    g("commit", "-qam", "b")
    assert (stage.gates_cover(tmp_path) is not None) is covered
