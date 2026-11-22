"""Stop behaviour (hooks/build_hold.py, stop_nudge.py): no wrap-up and no
hold on unbuilt types, tasks or a stall. At a stop while objective gaps remain (an unbuilt or unreached screen, a
workflow without a working task, a screen below its look or text target) the hook shows the scoreboard and its Next
line, again after each commit or resume; the first State: DONE that leaves objective gaps open is re-prompted once,
then accepted. The privacy holds stay hard: the brand hold at a stop and on a DONE write, and the per-commit scrub."""
import json
import subprocess
import time
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1] / "bench-clone" / "hooks"
sys.path.insert(0, str(HOOKS))
import build_hold  # noqa: E402
import holds  # noqa: E402
import look_guard  # noqa: E402
import stop_nudge  # noqa: E402
_b = lambda d: json.dumps({("spent_usd" if k == "cost_usd" else k): v for k, v in d.items()})  # the budget file names spend spent_usd

SCORE = "bench-clone: before you stop, the scoreboard"
WORK_CAP = build_hold.WORK_CAP
REPROMPT = "the one reminder"


def git(r, *a):
    subprocess.run(["git", *a], cwd=r, check=True, capture_output=True)


@pytest.fixture
def root(tmp_path, monkeypatch):
    r = tmp_path / "ws"
    (r / "clone" / "private" / "brief").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo", "budget_min": 120}))
    (r / "clone" / ".hooks").mkdir(parents=True, exist_ok=True)   # build-shell has committed (the 0.51 shell hold is open)
    (r / "clone" / ".hooks" / "holds.json").write_text(json.dumps({"open:shell": "build-shell done"}))
    (r / "clone" / "private" / "brief.md").write_text("- T01 · workflow · 1 screen(s) · x\n"
                                                      "- T02 · secondary · 1 screen(s) · x\n")
    for t, s in (("T01", "s001"), ("T02", "s002")):
        (r / "clone" / "private" / "brief" / f"{t}.md").write_text(
            f"# {t}\n\n### {s} · workflow · {t} · tile · key frames V1/V1_t{s[1:]}0, V1/V1_t{s[1:]}5\n")
    (r / "clone" / "private" / "goals.json").write_text(json.dumps({"wf-one": {}}))
    (r / "STATUS.md").write_text("# Status\n")
    git(r, "init", "-q")
    git(r, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "init")
    monkeypatch.setattr(holds, "elapsed", lambda root, transcript="": 30.0)
    monkeypatch.delenv("BENCH_CLONE_BUILD_HOLD", raising=False)
    holds.update(r, "open:first_pass", lambda _: "test")   # these tests rank after the first pass
    rv = r / "clone" / "private" / "review"   # and after the fidelity review (one group, its diffs file)
    rv.mkdir(parents=True)
    (rv / "index.md").write_text("## Group A\n- T01 s001\n- T02 s002\n")
    (rv / "diffs_A.md").write_text("- [x] applied\n")
    monkeypatch.setattr(build_hold, "WORK_CAP", 0)   # the visual-work DONE hold off; its own tests switch it on
    (r / "clone" / "private" / "fanout").mkdir()   # these builds fanned their screens out (test_fanout.py)
    (r / "clone" / "private" / "fanout" / "groups.json").write_text("{}")
    return r


def commit(r, msg="x"):
    git(r, "add", "-A")
    git(r, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", msg)


def crawl(r, **built):
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=r, capture_output=True, text=True).stdout.strip()
    (r / "clone" / "evidence").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "evidence" / f"built-{head}.json").write_text(json.dumps(
        {"head": head, "types": {t: {"built": b, "share": 1.0 if b else 0.0} for t, b in built.items()}}))


def task(r):
    (r / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    for k in ("one", "two"):   # two tasks per recorded workflow close the task gaps
        # a task covers only the recorded workflow it names in `workflow` (no count fallback)
        (r / "clone" / "tasks" / f"{k}.json").write_text(json.dumps({"goal": "g", "golden": [], "evals": [],
                                                                      "workflow": "wf-one"}))
    (r / "clone" / "notes" / "reports").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "notes" / "reports" / "task-1.md").write_text("done\n")   # 0.52.1: the workflow's unit returned


def at_target(r):
    (r / "clone" / "private" / "compare").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "private" / "compare" / "scores.json").write_text(json.dumps(
        {s: {"look": 0.7, "text": 0.95, "layout": 0.7, "colour": 0.7, "stub": None} for s in ("s001", "s002")}))


def finished(r):
    """No objective gap: both types built on a reach walk of HEAD, the workflow's task, both screens at target, the
    privacy reviewer run."""
    task(r)
    fo = r / "clone" / "private" / "fanout"  # a fan-out counts once a builder committed; the verifier reported
    fo.mkdir(parents=True, exist_ok=True)
    (fo / "groups.json").write_text('{"g1": ["T01", "T02"]}')
    (r / "clone" / "notes" / "reports").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "notes" / "reports" / "verify-tasks.md").write_text("checked\n")
    holds.note_agent(r, "phi-reviewer")      # the privacy reviewer read the shipped tree
    rv = r / "clone" / "private" / "review"   # the task critic reviewed every task (0.52.4: Next names it until then)
    rv.mkdir(parents=True, exist_ok=True)
    (rv / "tasks.critic.md").write_text("".join(f"GREEN {f.stem}\n" for f in (r / "clone" / "tasks").glob("*.json")))
    holds.note_agent(r, "task-critic")
    (r / "STATUS.md").write_text("# Status\n\n## Task inventory\n- option a: frame f001, record R1\n")
    commit(r, "unit:build-g1")
    crawl(r, T01=True, T02=True)
    at_target(r)


def stop(r, transcript=""):
    return stop_nudge.solo_stop(r, {"transcript_path": transcript})


def test_an_unbuilt_screen_shows_the_scoreboard_and_its_next_line_at_the_stop(root):
    why = stop(root)
    assert why.startswith(SCORE) and "Scoreboard (HEAD " in why and "Next: s001 (T01) is not built" in why
    assert "Goal:" in why and "Why:" in why and "not finished" not in why and "refused" not in why.replace(
        "never a refusal", "").replace("nothing is refused", "")


def test_the_scoreboard_then_three_held_stops_per_commit_then_the_stop_goes_through(root):
    """The scoreboard once per commit and segment, then continue_stop CONT_CAP times,
    then the stop goes through; a commit or a resume starts again. An uncommitted edit is no new commit."""
    assert stop(root).startswith(SCORE)
    assert all(CONT in stop(root) for _ in range(build_hold.CONT_CAP))
    assert CLOSE in stop(root)   # the close-out once per segment before a stop ends the run undone
    assert stop(root) == ""
    (root / "STATUS.md").write_text("# Status\nnotes\n")
    assert stop(root) == ""
    (root / "app").mkdir()
    (root / "app" / "a.js").write_text("// T01\n")
    commit(root)
    assert stop(root).startswith(SCORE) and CONT in stop(root)
    (holds.hooks_dir(root) / "segment").write_text("2 0\n")   # a resume
    assert stop(root).startswith(SCORE)


def test_a_workflow_without_a_task_is_named_once_every_screen_is_built(root):
    commit(root)
    crawl(root, T01=True, T02=True)
    at_target(root)
    assert "Next: workflow W1 has no task yet" in stop(root)


def test_a_screen_below_its_target_is_an_objective_gap(root):
    finished(root)
    (root / "clone" / "private" / "compare" / "scores.json").write_text(json.dumps(
        {"s001": {"look": 0.3, "text": 0.95, "layout": 0.3, "colour": 0.3, "stub": None},
         "s002": {"look": 0.7, "text": 0.95, "layout": 0.7, "colour": 0.7, "stub": None}}))
    # s001 is the only screen of a single-screen type, so its look floor item comes first; same screen
    out = stop(root)
    assert "Next: s001 (T01) is the best screen of a single-screen type" in out and "below its floor" in out


def test_with_no_objective_gap_the_stop_is_the_work_list_reminder_only(root):
    finished(root)
    assert build_hold.gap_stop(root) is None
    assert not stop(root).startswith(SCORE)


def test_the_first_done_with_objective_gaps_is_reprompted_once_then_accepted(root):
    (root / "STATUS.md").write_text("# Status\nState: DONE\nnotes\n")
    first = stop(root)
    assert REPROMPT in first and "Next: s001 (T01) is not built" in first and "UNVERIFIED" in first
    assert (root / "STATUS.md").read_text() == "# Status\nState: DONE\nnotes\n"   # never set back
    assert stop(root) == ""
    (root / "app").mkdir()
    (root / "app" / "a.js").write_text("// T01\n")
    commit(root)
    assert stop(root) == "" and holds.done_files(root)                              # accepted for good


def test_a_done_with_no_objective_gap_is_accepted_at_once(root):
    finished(root)
    (root / "STATUS.md").write_text("State: DONE\n\n## Task inventory\n- option a: frame f001, record R1\n")
    assert stop(root) == ""


def test_a_done_in_a_lower_case_status_file_in_a_subdirectory_counts(root):
    """The driver's glob reads clone/status.md."""
    (root / "clone" / "status.md").write_text("State: DONE\n")
    assert REPROMPT in stop(root) and (root / "clone" / "status.md").read_text() == "State: DONE\n"


@pytest.mark.parametrize("tool,ti", [
    ("Write", {"file_path": "STATUS.md", "content": "# Status\nState: DONE\n"}),
    ("Edit", {"file_path": "/x/ws/STATUS.md", "old_string": "a", "new_string": "**State: DONE**"}),
    ("MultiEdit", {"file_path": "NOW.md", "edits": [{"old_string": "a", "new_string": "State: DONE"}]}),
])
def test_a_done_line_waits_for_open_visual_work_up_to_its_cap(root, monkeypatch, tool, ti):
    """An unreached workflow screen refuses DONE
    WORK_CAP times over the build, then it goes through (never a trap)."""
    monkeypatch.setattr(build_hold, "WORK_CAP", WORK_CAP)
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    seen = [look_guard.tool_refusal(tool, ti, str(root), root) for _ in range(WORK_CAP + 1)]
    assert all(x and "2 listed screen(s) are unbuilt or unreached" in x for x in seen[:-1]) and seen[-1] is None
    assert f"refusal {WORK_CAP} of {WORK_CAP}" in seen[-2]
    assert look_guard.bash_refusal("echo 'State: DONE' >> STATUS.md", str(root), root) is None


def test_the_work_hold_names_the_review_and_open_critic_items_and_never_holds_the_close_out(root, monkeypatch):
    monkeypatch.setattr(build_hold, "WORK_CAP", WORK_CAP)
    finished(root)
    assert build_hold.work_text(root) == ""                      # nothing visual open: critic-covered = reviewed
    rv = root / "clone" / "private" / "review"
    (rv / "index.md").write_text("## Group A\n- T01 s001\n")    # T02 outside every group and without its own review
    assert "1 screen(s) were never compared with their recording" in build_hold.work_text(root)
    (rv / "index.md").write_text("## Group A\n- T01 s001\n- T02 s002\n")
    (rv / "diffs_A.md").rename(rv / "diffs_A.old")
    assert "the fidelity review has not run" in build_hold.work_text(root)
    (rv / "diffs_A.md").write_text("## T01\n- [ ] tab row missing\n- [x] header colour\n")
    assert "1 critic item(s) are open" in build_hold.work_text(root)
    monkeypatch.setattr(build_hold.holds, "past_finish", lambda r, t="": (70.0, 120.0))
    assert build_hold.work_text(root) == ""                      # the close-out is never held


def test_paused_still_sees_the_scoreboard_once(root):
    """Nobody resumes a paused solo build, so the scoreboard comes before PAUSED."""
    (root / "clone" / "NOW.md").write_text("State: PAUSED\n")   # read_now reads clone/NOW.md
    assert stop(root).startswith(SCORE) and CONT in stop(root)  # PAUSED is no exemption (nobody resumes)


def test_a_stated_budget_never_ends_or_changes_the_stop(root, monkeypatch):
    monkeypatch.setattr(holds, "elapsed", lambda root, transcript="": 500.0)
    why = stop(root)
    assert why.startswith(SCORE) and "wrap-up" not in why and "deadline" not in why


def test_no_wrap_up_stall_or_type_hold_is_left():
    import stage
    for mod, names in ((build_hold, ("DEFAULT_BUDGET", "wrapping", "stalled", "STALL_SEGMENTS", "stop_hold",
                                     "why_open", "_undo_done")),
                       (holds, ("RELEASE_FRAC", "release_text", "released", "release_at")),
                       (stage, ("RELEASE_FRAC", "deadline", "late"))):
        assert [n for n in names if hasattr(mod, n)] == [], mod.__name__


def test_an_error_inside_never_traps_a_build(root, monkeypatch):
    import scoreboard
    monkeypatch.setattr(scoreboard, "collect", lambda r: 1 / 0)
    assert build_hold.gap_stop(root) is None and build_hold.done_stop(root) is None
    (root / "STATUS.md").write_text("State: DONE\n")
    assert build_hold.done_stop(root) == ""   # a DONE line is accepted when the scoreboard cannot be read


def test_the_hook_test_switch_turns_the_scoreboard_stop_off(root, monkeypatch):
    monkeypatch.setenv("BENCH_CLONE_BUILD_HOLD", "off")
    assert build_hold.gap_stop(root) is None and build_hold.done_stop(root) is None


def test_the_stop_text_fits_the_hook_limit_and_never_carries_the_done_marker(root):
    (root / "clone" / "private" / "brief.md").write_text("".join(
        f"- T{i:02d} · workflow · 1 screen(s) · x\n" for i in range(1, 100)))
    for i in range(1, 100):
        (root / "clone" / "private" / "brief" / f"T{i:02d}.md").write_text(f"### s{i:03d} · key frames V1/a\n")
    (root / "STATUS.md").write_text("State: DONE\n")
    for why in (stop(root), build_hold.gap_stop(root, force=True)):
        assert 0 < len(why) < 10_000
        assert not holds.DONE_RE.search(why) and not holds.NEAR_DONE_RE.search(why)


# ---------------------------------------------------------------- the privacy holds stay hard
def drafted(r, term="Zentrova"):
    (r / "clone" / "private" / "pd_draft.json").write_text(json.dumps(
        {term: {"category": "vendors and products", "frames": 12}, "Someone": {"category": "patient names"}}))


def test_a_shipped_vendor_name_holds_the_stop_and_names_only_the_place(root, monkeypatch):
    """The recorded product's name is held in any shipped file, STATUS.md (written last) included."""
    finished(root)
    drafted(root)
    (root / "STATUS.md").write_text("# Status\nBuilt the zentrova clone.\nState: DONE\n")
    monkeypatch.setattr(holds, "elapsed", lambda root, transcript="": 500.0)
    why = stop(root)
    assert why.startswith("bench-clone: not finished: ") and "STATUS.md:2" in why
    assert "zentrova" not in why.lower() and "Commit first" in why


def test_the_brand_hold_comes_before_the_done_acceptance(root):
    drafted(root)
    (root / "app").mkdir()
    (root / "app" / "b.js").write_text("// zentrova\n")
    (root / "STATUS.md").write_text("# Status\nState: DONE\n")
    commit(root)
    why = stop(root)
    assert "app/b.js:1" in why and REPROMPT not in why and "State: DONE" in (root / "STATUS.md").read_text()


def test_the_brand_stop_cap_ignores_line_shifts_and_the_done_refusal_has_its_own_cap_and_no_drop(root):
    """The Stop block's cap is keyed without line numbers, so an edit that moves the hit does not reset it; the DONE
    refusal has its own cap (BRANDDONE_CAP: a misdrafted interface word never traps DONE): neither the keep list (it ships) nor a self-certified
    `#- <term>` drop in clone/private/brands.txt clears a drafted vendor or product term."""
    drafted(root)
    (root / "app").mkdir()
    (root / "app" / "a.js").write_text("const x = 'Zentrovanian'; // Someone\n")
    assert build_hold.vendor_hits(root) == []
    (root / "app" / "b.js").write_text("title: 'ZENTROVA'\n")
    assert build_hold.vendor_hits(root) == ["app/b.js:1"]
    for check, cap in ((build_hold.brand_stop, build_hold.BRAND_CAP), (build_hold.done_refusal, build_hold.BRANDDONE_CAP)):
        seen = []
        for n in range(build_hold.BRAND_CAP + 2):
            (root / "app" / "b.js").write_text("\n" * n + "title: 'ZENTROVA'\n")  # the hit moves down a line each time
            seen.append(bool(check(root)))
        want = [n < cap for n in range(build_hold.BRAND_CAP + 2)]
        assert seen == want, check.__name__
    (root / "clone" / "carry_over_allow.txt").write_text("Zentrova  # the recorded window title, interface text\n")
    # the keep list ships: it never clears a brand, and the kept line is itself a shipped hit
    assert build_hold.vendor_hits(root) == ["app/b.js:5", "clone/carry_over_allow.txt:1"]
    (root / "clone" / "carry_over_allow.txt").unlink()
    (root / "clone" / "private" / "brands.txt").write_text("#- Zentrova\n")   # dropped, privately: still a brand
    assert build_hold.vendor_hits(root) == ["app/b.js:5"]


@pytest.mark.parametrize("tool,ti,before", [
    ("Write", {"file_path": "STATUS.md", "content": "# Status\nState: DONE\n"}, ""),
    ("Edit", {"file_path": "STATUS.md", "old_string": "BUILDING", "new_string": "DONE"}, "State: BUILDING\n"),
    ("Edit", {"file_path": "status.md", "old_string": "a", "new_string": "State: DONE"}, "# a\n"),
    ("MultiEdit", {"file_path": "STATUS.md", "edits": [{"old_string": "BUILDING", "new_string": "DONE"}]},
     "State: BUILDING\n"),
    ("Edit", {"file_path": "STATUS.md", "old_string": "State: DONE, except T02", "new_string": "State: DONE"},
     "State: DONE, except T02\n"),
])
def test_a_done_write_is_refused_while_a_shipped_file_holds_a_drafted_vendor_term(root, tool, ti, before):
    if before:
        (root / ti["file_path"]).write_text(before)
    assert look_guard.tool_refusal(tool, ti, str(root), root) is None
    drafted(root)
    (root / "app").mkdir(exist_ok=True)
    (root / "app" / "b.js").write_text("ZENTROVA\n")
    why = look_guard.tool_refusal(tool, ti, str(root), root)
    assert why and "app/b.js:1" in why and "zentrova" not in why.lower()


@pytest.mark.parametrize("cmd,refused", [
    ("echo 'State: DONE' >> STATUS.md", True),
    ("printf 'State: DONE\\n' | tee -a STATUS.md", True),
    ("python3 -c \"open('STATUS.md','a').write('State: DONE')\"", True),
    ("sed -i '' 's/BUILDING/DONE/' STATUS.md", True),
    ("perl -pi -e 's/BUILDING/DONE/' status.md", True),
    ("grep -n 'State: DONE' STATUS.md", False),  # reading it is fine
    ("echo hi >> STATUS.md", False),
    ("sed -i '' 's/T01/T02/' STATUS.md", False),
])
def test_a_shell_done_write_is_refused_on_a_brand_hit_too(root, cmd, refused):
    drafted(root)
    (root / "app").mkdir()
    (root / "app" / "b.js").write_text("ZENTROVA\n")
    assert bool(look_guard.bash_refusal(cmd, str(root), root)) is refused


def test_a_script_that_stores_state_done_in_app_data_is_not_refused(root):
    """`'state': 'done'` in a python body that never names a state file."""
    drafted(root)
    (root / "app").mkdir()
    (root / "app" / "b.js").write_text("ZENTROVA\n")
    cmd = "python3 -c \"import json; open('data/x.json','w').write(json.dumps({'state': 'done'}))\""
    assert look_guard.bash_refusal(cmd, str(root), root) is None


def test_an_interactive_build_may_write_done(root):
    """The DONE refusal is for solo builds only."""
    (root / "clone" / "config.json").write_text(json.dumps({"build_mode": "interactive"}))
    drafted(root)
    (root / "app").mkdir()
    (root / "app" / "b.js").write_text("ZENTROVA\n")
    assert look_guard.tool_refusal("Write", {"file_path": "NOW.md", "content": "State: DONE\n"}, str(root), root) is None


def test_a_vendor_name_in_a_path_counts_and_ignored_files_do_not(root):
    drafted(root)
    (root / ".gitignore").write_text("secret/\n")
    (root / "secret").mkdir()
    (root / "secret" / "n.md").write_text("Zentrova\n")
    (root / "public").mkdir()
    (root / "public" / "zentrova-logo.svg").write_text("<svg/>")
    assert build_hold.vendor_hits(root) == ["public/zentrova-logo.svg:0"]


def test_fixing_one_brand_file_at_a_time_does_not_reset_the_cap_and_the_out_keeps_the_term_out_of_status(root):
    """The cap is not keyed on the hit files, so a partial fix does not reset it, and the out never tells the model
    to write the term into STATUS.md, which ships."""
    drafted(root)
    (root / "app").mkdir()
    for i in range(5):
        (root / "app" / f"f{i}.js").write_text("ZENTROVA\n")
    seen = []
    for i in range(5):
        seen.append(bool(build_hold.brand_stop(root)))
        (root / "app" / f"f{i}.js").write_text("the portal\n")  # one file fixed per stop
    assert seen == [True] * build_hold.BRAND_CAP + [False] * (5 - build_hold.BRAND_CAP)


def test_the_brand_message_never_asks_to_write_the_term(root):
    """The out never asks to write the term anywhere (STATUS.md ships; a drop never clears a vendor term)."""
    drafted(root)
    (root / "app").mkdir()
    (root / "app" / "b.js").write_text("ZENTROVA\n")
    text = build_hold.brand_text(root)
    assert "nor a `#- <term>` drop" in text and "write it as" not in text


def test_the_done_reprompt_says_the_minute_and_to_keep_building_never_to_end_the_turn(root, monkeypatch):
    import stage
    monkeypatch.setattr(stage, "minutes", lambda r: 41.2)
    (root / "STATUS.md").write_text("# Status\nState: DONE\n")
    first = stop(root)
    assert REPROMPT in first and "end the turn" not in first and "minute 41 of the stated 120" in first
    assert "State: BUILDING" in first and "write DONE again when the scoreboard shows nothing you can close" in first
    assert stop(root) == "" and holds.count(root, "done_reprompt") == 1


def test_each_stop_that_shows_next_records_it_for_the_stuck_rotation(root):
    stop(root)
    assert holds.get(root, "next_hist") == [["s001", 0.0]]
    for i in range(3):
        (root / f"n{i}").write_text("x")
        commit(root)
        stop(root)
    assert [h[0] for h in holds.get(root, "next_hist")] == ["s001", "s001", "s001", "W1"]


@pytest.mark.parametrize("state", ["building", "done"])
def test_an_unattended_stop_names_the_default_and_the_loop_once_per_segment_and_never_blocks_done(root, state):
    """With no background work a build must not end saying the gaps left need the user's decisions, nor be sent to
    reach under a checker page limit. The one stop text per commit and segment carries the recording-faithful default
    and a Next line on the loop; a second stop on the commit goes through (holds cost time), and a DONE that already
    had its one re-prompt is never blocked."""
    (root / "clone" / "evidence").mkdir(parents=True)
    (root / "clone" / "evidence" / "reach-20261111T000000Z-1.log").write_text("x\n\ncrawl:\npage limit: MAX_PAGES\n")
    (root / "clone" / "private" / "compare").mkdir(parents=True)
    (root / "clone" / "private" / "compare" / "scores.json").write_text(json.dumps(
        {"s001": {"look": 0.40, "text": 0.95, "layout": 0.4, "colour": 0.4, "stub": None}}))
    if state == "done":
        (root / "STATUS.md").write_text("# Status\nState: DONE\n")
        holds.bump(root, "done_reprompt")
    n = 3 + build_hold.CONT_CAP   # + the close-out
    seg1 = [stop(root) for _ in range(n)]
    holds.mark_segment(root, "resume")
    seg2 = [stop(root) for _ in range(n)]
    if state == "done":
        assert seg1 + seg2 == [""] * 2 * n
        return
    for first in (seg1[0], seg2[0]):
        assert SCORE in first and holds.NO_USER in first and "recording-faithful default" in first
        assert "Reach waits" in first and "Next: reach" not in first
    assert "Next: s001 (T01) sits furthest below its target" in seg1[0]
    # seg1's held stops wore its loop items (scoreboard._worn); with every loop item worn the loop's own pick comes
    # back, never the reach item the page limit holds
    assert "Next: s001" in seg2[0] or "Next: workflow W1" in seg2[0]
    for seg in (seg1, seg2):   # then continue_stop CONT_CAP times, then the stop goes through
        # after the first full text on a commit a repeat hold with the same Next is one sentence and the Next line
        assert all(CONT in x and (holds.NO_USER in x or x.startswith(build_hold.CONT_SHORT)) for x in seg[1:-2])
        assert CLOSE in seg[-2] and seg[-1] == ""


CONT = "no State: DONE line is written, so the build goes on"
CLOSE = "would end the run with no State: DONE line"
DEV_SERVER = {"id": "s1", "command": "python3 server.py 13600"}
CHECK = {"id": "b1", "command": "python3 /p/scripts/quick_check.py /ws"}


@pytest.mark.parametrize("bg", [[DEV_SERVER], [DEV_SERVER, CHECK]])
def test_a_silent_stop_on_an_unchanged_head_is_held_even_while_a_check_runs(root, bg):
    """HEAD unchanged since the last reminder, State not DONE, the dev server the only background task: a silent turn
    end would idle headless claude -p (a running shell keeps it alive, nothing wakes it). So one reminder with the
    default and the Next item, then the stop goes through; a running check's notification wakes the session, so it
    stays silent."""
    gap = build_hold.gap_stop(root)   # the last reminder, on this HEAD and segment
    assert SCORE in gap
    stops = [stop_nudge.solo_stop(root, {"transcript_path": "", "background_tasks": bg})
             for _ in range(build_hold.CONT_CAP + 2)]
    # a running check is no exemption: held CONT_CAP times, then the close-out once, then through
    assert all(CONT in x and "\nNext: " in x for x in stops[:-2]) and CLOSE in stops[-2] and stops[-1] == ""
    # the first full held stop on this commit (the scoreboard) said the rules; the repeat holds are one line and Next
    # (full again only where Next names another item: the stuck rotation)
    nexts = [next(ln for ln in x.splitlines() if ln.startswith("Next:")) for x in stops[:-2]]
    assert all(stops[i].startswith(build_hold.CONT_SHORT) == (nexts[i] == nexts[i - 1])
               for i in range(1, len(nexts))), [(x[:40], n[:30]) for x, n in zip(stops, nexts)]
    assert sum(x.startswith(build_hold.CONT_SHORT) for x in stops[:-2]) >= len(stops[:-2]) // 2
    assert "no status report" in gap
    assert "fill every row's record from the recorded ones" in gap



def _task(root, n=15):
    (root / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "tasks" / "t1.json").write_text(json.dumps({"id": "t1", "goal": "g", "golden": [{"click": "x"}] * n}))
    commit(root)


def test_done_is_refused_while_the_task_check_has_not_passed_on_head_up_to_its_cap(root, monkeypatch):
    """DONE is refused while the task
    check is missing, stale or RED on HEAD, TASKS_CAP times over the build, then it goes through (never a trap)."""
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    _task(root)
    seen = [build_hold.done_refusal(root) for _ in range(build_hold.TASKS_CAP + 1)]
    assert all(x and "task check" in x and "end to end" in x and "20 to 80" not in x for x in seen[:-1]) and seen[-1] is None
    assert "UNVERIFIED" not in seen[0]  # listing a task never lifts this hold, so the text never offers it


def test_two_done_writes_in_one_message_spend_one_task_refusal(root):
    """STATUS.md and NOW.md written in one message are one refusal, not two of the three."""
    _task(root)
    a, b = build_hold.done_refusal(root), build_hold.done_refusal(root)
    assert a and b and "refusal 1 of" in a and "refusal 1 of" in b


def test_past_the_finish_clock_the_task_hold_refuses_once(root, monkeypatch):
    """Past the finish clock the close-out keeps its DONE line: one task refusal, then it goes through."""
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    monkeypatch.setattr(build_hold.holds, "past_finish", lambda r, t="": (70.0, 120.0))
    _task(root)
    first, second = build_hold.done_refusal(root), build_hold.done_refusal(root)
    assert first and "refusal 1 of 1" in first and second is None


@pytest.mark.parametrize("result,refused", [("RESULT: RED - 2 problem(s); first: t1", True), ("RESULT: GREEN", False)])
def test_the_task_hold_reads_the_last_full_check_on_head(root, result, refused):
    """A full check_tasks log that tested HEAD decides: RED refuses DONE, GREEN lets it through on the first try."""
    _task(root)
    sha = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    ev = root / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / "check_tasks-20261112T090000Z-1.log").write_text(f"check_tasks: 1 task(s)\nbuild: {sha}\n{result}\n")
    assert bool(build_hold.done_refusal(root)) is refused

def test_no_task_files_never_refuse_done(root):
    assert build_hold.done_refusal(root) is None


def test_a_second_done_write_within_the_gap_at_the_cap_is_the_same_refusal(root, monkeypatch):
    """Dedupe runs before the cap, so the second write of the message that spent the last refusal is that
    refusal again, and the next message goes through."""
    now = [1000.0]   # both writes of one message at t=1000 (inside TASKS_GAP_S), the next message at t=1500
    monkeypatch.setattr("time.time", lambda: now[0])
    monkeypatch.setattr(build_hold.holds, "past_finish", lambda r, t="": (70.0, 120.0))  # cap 1
    _task(root)
    a, b = build_hold.done_refusal(root), build_hold.done_refusal(root)
    assert a and b and "refusal 1 of 1" in a and b == a
    now[0] += build_hold.TASKS_GAP_S + 470
    assert build_hold.done_refusal(root) is None


def _seed_open(root, n_open=2):
    sha = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    ev = root / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    opened = [{"list": "patients[]", "field": "*", "rows": [1, 2, 3], "stubs": 40}][:n_open] + \
        [{"list": "patients[]", "field": "docs", "rows": [1]}][: max(0, n_open - 1)]
    (ev / f"seed-{sha}.json").write_text(json.dumps({"head": sha, "dirty": False, "ordered": True, "open": opened}))


def test_done_is_refused_while_heads_seed_check_lists_stub_rows_up_to_its_cap(root, monkeypatch):
    """DONE is refused SEED_CAP times while HEAD's seed evidence lists open items, then it goes through."""
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    _seed_open(root)
    seen = [build_hold.done_refusal(root) for _ in range(build_hold.SEED_CAP + 1)]
    assert all(x and "seed check on HEAD lists 2 item(s)" in x for x in seen[:-1]) and seen[-1] is None
    assert f"refusal {build_hold.SEED_CAP} of {build_hold.SEED_CAP}" in seen[-2]


@pytest.mark.parametrize("n_open,stale", [(0, False), (2, True)], ids=["nothing-open", "evidence-of-an-older-head"])
def test_the_seed_hold_reads_only_open_items_on_head(root, n_open, stale):
    _seed_open(root, n_open)
    if stale:
        (root / "data").mkdir()
        (root / "data" / "seed.json").write_text("{}")
        commit(root, "seed changed after the check")
    assert build_hold.done_refusal(root) is None


def _spend(root, cost, minutes, cap=9.0, cap_min=100, resumes=0):
    (root / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (root / ".budget.json").write_text(_b(
        {"cost_usd": cost, "cap_usd": cap, "minutes": minutes, "cap_min": cap_min, "resumes": resumes,
         "max_resumes": 5}))


def test_while_the_run_has_room_done_waits_for_the_task_check_every_time(root, monkeypatch):
    """While the run has room the task hold refuses DONE without a count; it lifts in the run's last margin (the counted
    holds then apply)."""
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    _task(root, 20)
    _spend(root, 7.0, 40)
    seen = [build_hold.done_refusal(root) for _ in range(build_hold.TASKS_CAP + 3)]
    assert all(x and "room" in x and "$7.65" in x and "refusal" not in x for x in seen), seen[-1]
    _spend(root, 8.5, 41)   # past the room's margin DONE goes through at once, no late refusal
    assert build_hold.done_refusal(root) is None
    _spend(root, 7.0, 93)                      # in the last 8 wall minutes
    assert build_hold.room_left(root) == ""
    _spend(root, 7.0, 40, resumes=5)           # the last resume
    assert build_hold.room_left(root) == ""


def test_with_room_too_few_tasks_do_not_hold(root, monkeypatch):
    """A task moved out because it cannot be fixed (as the hold advises) must not keep DONE refused."""
    (root / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "private" / "goals.json").write_text(json.dumps({"wf-a": {}, "wf-b": {}}))
    import worklist
    monkeypatch.setattr(worklist, "task_check_info", lambda r: "")
    _task(root, 20)
    _spend(root, 2.0, 20)
    assert build_hold.tasks_text(root) == ""


@pytest.mark.parametrize("cost,mins,cap_min,room", [
    (7.0, 40, 100, True),     # whole-run rate $0.175/min: margin 8 min of it, capped at 15% ($1.35): room to $7.65
    (7.7, 40, 100, False),    # with that rate the margin keeps the close-out's spend off the cap
    (8.46, 40, 100, False),   # the last max($0.50, 6%) of the spend cap: no room, DONE can be written
    (2.0, 91, 100, True),     # the last 10 wall minutes (close-out) still have room ...
    (2.0, 92, 100, False),    # ... up to the last 8
    (2.0, 20, 0, False),      # no wall cap, so only an undercounted cost could end the room: no room
])
def test_the_room_runs_through_the_close_out_to_a_margin_before_the_caps(root, cost, mins, cap_min, room):
    _spend(root, cost, mins, cap_min=cap_min)
    assert bool(build_hold.room_left(root)) is room
    _spend(root, 2.0, 20)
    assert build_hold.room_left(root)


def test_a_running_check_is_named_twice_per_head_then_the_counted_hold(root, monkeypatch):
    """A check's log lands at its end; while one runs the hold says so instead of
    asking for another check, RUNNING_STOPS times per HEAD."""
    import worklist
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    monkeypatch.setattr(worklist, "task_check_info", lambda r: "the last task check on this build is RED (2 problem(s))")
    monkeypatch.setattr(build_hold.holds, "check_running", lambda r, p=None: True)
    _task(root, 20)
    _spend(root, 7.0, 40)
    seen = [build_hold.tasks_text(root) for _ in range(build_hold.RUNNING_STOPS)]
    assert all("a task check is running now for this clone" in x and "Start no second check" in x for x in seen)
    assert not any("end your turn" in x for x in seen)   # the Stop hook holds such a stop
    after = build_hold.tasks_text(root)                  # the uncounted room text, never the counted hold
    assert "The run still has room" in after and "refusal" not in after
    commit(root, "a fix")                                # a new HEAD: the running text again
    assert "a task check is running now for this clone" in build_hold.tasks_text(root)
    monkeypatch.setattr(build_hold.holds, "check_running", lambda r, p=None: False)
    assert "The run still has room" in build_hold.tasks_text(root)


def test_with_room_no_task_file_at_all_holds_while_a_workflow_is_recorded(root, monkeypatch):
    """With every task moved out there is nothing for the check to read, so the hold reads the recorded workflows."""
    import worklist
    monkeypatch.setattr(worklist, "task_check_info", lambda r: "")
    steps = root / "clone" / "private" / "steps"
    steps.mkdir(parents=True, exist_ok=True)
    (steps / "v1.md").write_text("# v1 (workflow recording): steps\n1. t=1s · s1 · - · starts on s1\n")
    _spend(root, 2.0, 20)
    assert "no task file is in clone/tasks while 1 recorded workflow" in build_hold.tasks_text(root)
    monkeypatch.setattr(build_hold.holds, "past_finish", lambda r, t="": (40.0, 100.0))
    assert build_hold.tasks_text(root) == ""             # past the finish clock it closes out
    monkeypatch.undo()
    monkeypatch.setattr(worklist, "task_check_info", lambda r: "")
    (root / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "tasks" / "t1.json").write_text("{}")
    assert build_hold.tasks_text(root) == ""             # a task file lifts it
    (root / "clone" / "tasks" / "t1.json").unlink()
    (steps / "v1.md").write_text("# v1 (tour recording): steps\n")
    assert build_hold.tasks_text(root) == ""


def test_a_green_check_lifts_the_room_hold(root, monkeypatch):
    import worklist
    monkeypatch.setattr(worklist, "task_check_info", lambda r: "")
    monkeypatch.setattr(worklist, "workflows", lambda r: ["wf-a"])
    for i in (1, 2):
        (root / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
        (root / "clone" / "tasks" / f"t{i}.json").write_text("{}")
    _spend(root, 2.0, 20)
    assert build_hold.tasks_text(root) == ""


@pytest.mark.parametrize("cost,mins,reserve", [
    (6.7, 30, 1.35),     # 3 builders, $0.22/min: the rate term is capped at 15% of the $9 cap
    (2.0, 40, 0.72),     # a slow run keeps 8% of the cap
    (1.0, 2, 0.72),      # under 5 minutes no rate
])
def test_the_close_reserve_rate_term_is_capped(cost, mins, reserve):
    assert holds.close_reserve(cost, 9.0, mins) == pytest.approx(reserve)


def test_the_room_margin_reads_the_recent_rate_not_the_builders_average(root):
    """Three builders average $0.17/min while the close-out runs at ~$0.05/min: the trailing 5-10 minute rate keeps
    the lead-alone close-out as task time, where the average would end the room at $7.65."""
    _spend(root, 7.2, 30)
    holds.recent_rate(root, holds.spend(root))
    _spend(root, 7.7, 40)
    assert holds.recent_rate(root, holds.spend(root)) == pytest.approx(0.05)
    room = build_hold.room_left(root)
    assert room and "$8.46" in room
    _spend(root, 8.5, 41)
    assert build_hold.room_left(root) == ""


def test_inside_the_close_out_done_waits_for_the_check_then_goes_through_at_the_margin(root, monkeypatch):
    """DONE is refused in the close-out while the room lasts (FINISH NOW is due at $7.65), and goes
    through on the first try once the margin is reached: the hold never keeps DONE past the caps."""
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    _task(root, 20)
    _spend(root, 7.6, 36)                                # every lead tool call samples spend.json
    holds.recent_rate(root, holds.spend(root))
    _spend(root, 7.9, 44)
    assert holds.run_out(holds.spend(root))              # the close-out is due
    got = build_hold.done_refusal(root)
    assert got and "room" in got and "refusal" not in got
    _spend(root, 8.5, 45)
    assert build_hold.done_refusal(root) is None


def test_a_burst_after_a_quiet_close_out_ends_the_room_within_minutes(root, monkeypatch):
    """Lead alone at $0.05/min, then a $0.26/min burst: the 1-3 minute rate cuts the room."""
    for m, c in ((30, 7.2), (36, 7.5), (40, 7.7)):
        _spend(root, c, m)
        holds.recent_rate(root, holds.spend(root))
    _spend(root, 7.85, 41)
    holds.recent_rate(root, holds.spend(root))
    _spend(root, 8.0, 42)   # the 5-10 minute rate alone ($0.083/min) would hold the room to $8.25
    assert build_hold.room_state(root) == ("", True)
    monkeypatch.setattr(build_hold, "BURST_SPAN_MIN", (100.0, 200.0))
    assert build_hold.room_state(root)[0]


def test_the_last_resume_keeps_the_counted_late_refusal(root, monkeypatch):
    """No room because of the last resume is not a room that ended: the late refusal stands."""
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    _task(root, 20)
    _spend(root, 3.0, 30, resumes=5)
    monkeypatch.setattr(build_hold.holds, "past_finish", lambda r, t="": (30.0, 100.0))
    assert build_hold.room_state(root) == ("", False)
    assert "refusal 1 of 1" in build_hold.done_refusal(root)
    assert build_hold.done_refusal(root) is None


def test_the_lead_is_told_once_when_the_room_ends(root, monkeypatch):
    """The last refusal said to keep fixing until the room lifts; the end is said once."""
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    _task(root, 20)
    _spend(root, 7.0, 40)
    assert build_hold.room_end_notice(root) == ""
    assert "room" in build_hold.done_refusal(root)      # quoted
    assert build_hold.room_end_notice(root) == ""       # still room
    _spend(root, 8.5, 45)
    note = build_hold.room_end_notice(root)
    assert "write State: DONE now" in note
    assert build_hold.room_end_notice(root) == ""


def test_a_recent_subagent_keeps_the_full_margin_and_no_end_notice(root, monkeypatch):
    """Subagents at $0.46/min after a quiet close-out must not run a $9 cap out inside the room."""
    import time
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    _task(root, 20)
    _spend(root, 7.2, 30)
    holds.recent_rate(root, holds.spend(root))
    _spend(root, 7.7, 40)
    assert build_hold.room_state(root)[0]            # lead alone at $0.05/min: room to $8.46
    t = build_hold.done_refusal(root)               # task units may fan out, so the refusal
    assert t and "Start no agent" not in t          # does not forbid agents; the agent margin below covers them
    holds.update(root, "agent_seen", lambda _: time.time())
    assert build_hold.room_state(root) == ("", True)  # 15% of the cap: room to $7.65
    assert build_hold.room_end_notice(root) == ""
    holds.update(root, "agent_seen", lambda _: time.time() - build_hold.AGENT_RECENT_S - 1)
    assert build_hold.room_state(root)[0]


@pytest.mark.parametrize("m,b,cost,crawl", [
    (40, 100, 7.0, True),     # a spend close-out with room and wall time
    (85, 100, 2.0, True),     # the boundary: 15 wall minutes left
    (86, 100, 2.0, False),    # a wall close-out: 14 minutes, too few for a reach walk, a fix and a second gates run
    (40, 100, 8.6, False),    # the room has ended: the dollars left are the close-out's own
    (40, 0, 7.0, False),      # no wall cap known
])
def test_the_close_out_crawls_once_with_room_and_time_for_it(root, m, b, cost, crawl):
    """The close-out asks for one reach walk of a screen named unreached: never in a 10-minute wall close-out, only
    while the run has room (a spend close-out is bound by dollars), and once (FINISH NOW repeats every 10 minutes)."""
    _spend(root, cost, m, cap_min=b or 100)
    t = holds.finish_text(m, b, root)
    assert ("1b (once)" in t) is crawl
    if crawl:
        assert "--timeout" not in t and "ports.main" in t and "never a new screen" in t
        assert "not walked (time)" in t and "git revert that commit before DONE" in t and "Open questions" in t
        assert t.index("1b (once)") < t.index("2 the hard")
        assert "1b (once)" not in holds.finish_text(m + 1, b, root)       # told once per build
    assert "1b (once)" not in holds.finish_text(m, b)                     # no root, no reach step


def test_a_running_reach_is_not_a_running_task_check(root, monkeypatch):
    """With only reach running, the hold asks for the task check again, not to wait."""
    import worklist
    monkeypatch.setattr(worklist, "task_check_info", lambda r: "the last task check on this build is RED (2 problem(s))")
    monkeypatch.setattr(build_hold.holds, "check_running", lambda r, p=None: p is not holds.TASK_CHECK_CMD)
    _task(root, 20)
    _spend(root, 7.0, 40)
    t = build_hold.tasks_text(root)
    assert "is running now" not in t and "run the check again in the background" in t


@pytest.mark.parametrize("cmd,full", [
    ("python3 /x/check_tasks.py", True),
    ("python3 /x/check_tasks.py --base-url http://127.0.0.1:9012", True),
    ("nohup python3 /x/check_tasks.py > l 2>&1 & python3 y.py --task z", True),   # another command's flag
    ("nohup python3 /x/check_tasks.py --task a b > /tmp/l 2>&1", False),          # the commit hint's --task run
    ("python3 /x/check_tasks.py --task=a", False),
    ("python3 /x/check_tasks.py --base-url u --from-pass --quick", False),   # quick_check's child
    ("python3 /x/validate.py .", False),                                          # validate.py: no check_tasks log
    ("python3 /x/reach.py . --base-url http://127.0.0.1:1", False),
    ("python3 /x/gates.py .", False),
])
def test_only_a_full_task_check_counts_as_running(cmd, full):
    """Only a full check_tasks run lifts the hold (worklist.full_check_logs)."""
    assert bool(holds.TASK_CHECK_CMD.search(cmd)) is full


def test_check_running_tells_a_crawl_from_a_task_check(root):
    """The real ps + cwd path, with a process whose argv names reach.py and whose cwd is the clone."""
    import subprocess
    import sys as _sys
    script = root / "reach.py"
    script.write_text("import time\ntime.sleep(30)\n")
    p = subprocess.Popen([_sys.executable, str(script)], cwd=root)
    try:
        deadline = time.time() + 10
        while not holds.check_running(root) and time.time() < deadline:
            time.sleep(0.2)
        assert holds.check_running(root)
        assert not holds.check_running(root, holds.TASK_CHECK_CMD)
    finally:
        p.terminate()
        p.wait()




@pytest.mark.parametrize("items,want,not_want", [
    ([{"list": "*", "field": "recs[].dob", "rows": [], "invented_dates": 40, "detail": "x"}],
     "1 birth/death-date field(s) holding too many invented dates", "list rows that open"),
    ([{"list": "recs[]", "field": "*", "rows": [1], "stubs": 9},
      {"list": "*", "field": "recs[].dob", "rows": [], "invented_dates": 40, "detail": "x"}],
     "Also 1 birth/death-date field(s) hold too many invented dates", None),
], ids=["pool-only", "stubs-and-pool"])
def test_the_seed_hold_names_an_invented_date_pool(root, monkeypatch, items, want, not_want):
    """seed_check's invented-date pool item reaches the DONE hold with its own remedy, not the empty-section text."""
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    sha = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    ev = root / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / f"seed-{sha}.json").write_text(json.dumps({"head": sha, "dirty": False, "ordered": True, "open": items}))
    msg = build_hold.done_refusal(root)
    assert msg and want in msg and "pool of at most 2" in msg, msg
    if not_want:
        assert not_want not in msg


def test_the_work_hold_names_a_missing_privacy_reviewer(root, monkeypatch):
    monkeypatch.setattr(build_hold, "WORK_CAP", WORK_CAP)
    finished(root)
    holds.update(root, "agents_run", lambda v: {})
    assert "no privacy reviewer has read the shipped tree" in build_hold.work_text(root)


AGENT = {"id": "a1", "type": "local_agent", "status": "running", "description": "build-g1"}


def _stop(root, bg):
    return stop_nudge.solo_stop(root, {"transcript_path": "", "background_tasks": bg})


def test_idle_reply_with_a_live_helper_lets_the_next_stop_through_and_a_tool_call_rearms(root):
    """0.53.1 (O16): the lead answered a held stop with no tool call while a helper runs: it is waiting on that
    helper, so the next stop goes through (the helper's notice resumes it) instead of the builder hold. A main-thread
    tool call between the two stops keeps the builder hold."""
    bg = [DEV_SERVER, AGENT]
    assert "scoreboard" in _stop(root, bg)          # held: nothing said yet on this commit
    assert _stop(root, bg) == ""                    # 0-tool reply, helper live: through (was the builder hold)
    assert holds.count(root, f"{stop_nudge.IDLE_REPLY}:{holds.segment(root)}") == 0   # a pass-through restarts it


def test_a_tool_call_between_two_held_stops_keeps_the_builder_hold(root):
    bg = [DEV_SERVER, AGENT]
    assert "scoreboard" in _stop(root, bg)
    stop_nudge.tool_call(root, "Edit")             # any main-thread tool call is progress, not only Bash/Read
    assert "builders are running" in _stop(root, bg)


def test_idle_reply_with_no_live_helper_is_still_held(root):
    """Nothing would resume a stop that goes through with no live helper, so the hold stands (CONT_CAP, close-out)."""
    stops = [_stop(root, [DEV_SERVER]) for _ in range(3)]
    assert all(stops)


@pytest.mark.parametrize("why", ["brand", "finish"])
def test_idle_reply_never_beats_a_privacy_hold_or_the_finish_clock(root, monkeypatch, why):
    bg = [DEV_SERVER, AGENT]
    assert _stop(root, bg)
    if why == "brand":
        monkeypatch.setattr(build_hold, "brand_stop", lambda r, t: "bench-clone: brand held")
        assert "brand held" in _stop(root, bg)   # the idle reply would have let it through
    else:
        monkeypatch.setattr(holds, "past_finish", lambda r, t="": (101.0, 120.0))
        assert _stop(root, bg)
