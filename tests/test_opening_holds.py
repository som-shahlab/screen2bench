"""Fire tests for the opening and finish holds: each hold breached on purpose and seen firing.

Synthetic clones only (test_look_guard's fixture); nothing from any recording is used or printed.
"""
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from test_look_guard import HOOKS, PLUGIN, bash, env, read, root, run, survey, write  # noqa: F401  (fixtures)

sys.path.insert(0, str(HOOKS))
import holds  # noqa: E402
import opening  # noqa: E402
_b = lambda d: json.dumps({("spent_usd" if k == "cost_usd" else k): v for k, v in d.items()})  # the budget file names spend spent_usd


def bg(root, env, cmd, **ti):
    return run("guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(root),
                            "tool_input": {"command": cmd, "timeout": 600000, **ti}}, env)


def test_opening_imports_and_every_caller_can_reach_it():
    """Every caller fails open, so a missing or broken opening.py would switch all the opening holds off silently."""
    for name in ("survey_refusal", "first_pass_refusal", "held_write", "card_lines", "unbuilt_types"):
        assert callable(getattr(opening, name))


@pytest.mark.parametrize("cmd,why", [
    ("python3 server.py --port 13600", "nohup"),
    ("npm run dev", "nohup"),
])
def test_a_check_or_dev_server_as_a_background_task_is_refused_in_a_solo_build(root, env, cmd, why):
    """In a solo build a check or dev server started as a background task is refused, so the session never idles on
    background work it cannot see."""
    code, err = bg(root, env, cmd, run_in_background=True)
    assert code == 2 and why in err
    assert bg(root, env, cmd)[0] == 0 or "first pass" in bg(root, env, cmd)[1]   # the foreground run is not this rule


@pytest.mark.parametrize("cmd", ["python3 tools/quick_check.py .",
                                 "python3 /p/skills/clone-from-videos/scripts/reach.py . --port 13600"])
def test_a_check_in_the_background_is_not_refused_for_being_in_the_background(root, env, cmd):
    """A long check runs as a background task while the agent keeps building; only the first-pass rule may still
    hold it."""
    code, err = bg(root, env, cmd, run_in_background=True)
    assert code == 0 or err.startswith("bench-clone guard: blocked, this command runs a reach walk or full check before the first pass"), err


def test_a_detached_server_and_a_non_solo_background_task_pass(root, env):
    assert bg(root, env, "nohup python3 server.py --port 13600 > clone/.server.log 2>&1 & echo $! > clone/.server.pid",
              run_in_background=True)[0] == 0
    (root / "clone" / "config.json").write_text(json.dumps({"build_mode": "interactive"}))
    assert bg(root, env, "python3 server.py --port 13600", run_in_background=True)[0] == 0


@pytest.mark.parametrize("path,held", [("server.py", True), ("data/make_seed.py", True), ("actions/save.py", True),
                                       ("app/x.js", True), ("clone/notes.md", False), ("STATUS.md", False),
                                       (".trash/x", False), ("tasks/t1.json", False)])
def test_the_survey_holds_every_app_building_write_not_only_app(root, env, path, held):
    """data/, actions/ and server.py writes are held like app/ writes, so writing them first does not skip the hold."""
    code, err = write(root, env, path=path)
    assert (code == 2) == held, err
    if held:
        survey(root, env)
        assert write(root, env, path=path)[0] == 0


def test_the_survey_escape_needs_twenty_spaced_refusals(root, monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(opening, "_now", lambda: t[0])
    for i in range(opening.ESCAPE):
        assert opening.survey_refusal(root), i
        assert opening.survey_refusal(root)          # same second: counted once (parallel calls)
        t[0] += opening.ESCAPE_GAP_S + 1
    assert opening.survey_refusal(root) is None      # refusal ESCAPE+1 opens it for good
    assert opening.ESCAPE >= 20


@pytest.mark.parametrize("cmd,held", [
    ("python3 tools/quick_check.py .", True),
    ("python3 -m reach .", True),
    ("python3 tools/quick_check.py . --fast", False),
    ("sed -n 1,40p /p/scripts/reach.py", False),
    ("grep -n WALL_S /p/scripts/reach.py", False),
    ("echo 'run reach.py next' >> NOTES.md", False),
    ("git commit -qm 'reach.py and quick_check.py later'", False),
])
def test_the_first_pass_holds_only_runs_of_a_crawl_or_full_check(root, cmd, held):
    """--fast is not held (it checks tasks as they are written), nor is a sed/grep/echo that only names a script."""
    assert bool(opening.first_pass_refusal(cmd, root)) == held


def test_marker_evidence_lives_in_the_markers_file_and_server_rendered_screens_count(root):
    """A bare marker with none of the type's recorded strings anywhere is no screen; a marked type whose strings sit in
    its seed or a shared code file counts, and a screen in server.py counts."""
    (root / "clone" / "private" / "brief" / "T02.md").write_text(
        "### s002 · secondary · T02 · no frame · key frames v1/f3, v1/f4\n'Second Screen Label'\n")
    (root / "app" / "app.js").write_text("// T01\n// T02\n")
    assert "T02" in opening.unbuilt_types(root)                       # a bare marker, its text nowhere
    (root / "app" / "shared.js").write_text("const L = 'Second Screen Label'\n")
    assert "T02" not in opening.unbuilt_types(root)                   # marked, its text in a shared file
    (root / "app" / "app.js").write_text("// T01\n")
    (root / "app" / "shared.js").write_text("")
    (root / "server.py").write_text("# T02\nHTML = '<h1>Second Screen Label</h1>'\n")
    assert "T02" not in opening.unbuilt_types(root)                   # a server-rendered screen is code


def test_a_type_status_names_not_built_does_not_hold_the_first_pass(root):
    (root / "clone" / "private" / "brief" / "T02.md").write_text("### s002 · T02 · key frames v1/f4\n'Only Label'\n")
    (root / "app" / "app.js").write_text("// T01\n")
    assert "T02" in opening.unbuilt_types(root)
    (root / "STATUS.md").write_text("## Not built\n- T02: the recording shows it for one frame, mid-transition\n")
    assert "T02" not in opening.unbuilt_types(root)


def test_scaffold_files_are_writable_even_from_a_read_only_plugin(tmp_path):
    """A scaffolded file is writable even when the plugin's template is read-only (444)."""
    sys.path.insert(0, str(PLUGIN / "skills" / "clone-from-videos" / "scripts"))
    import scaffold
    src = tmp_path / "tpl"
    (src / "app").mkdir(parents=True)
    f = src / "app" / "x.js"
    f.write_text("x")
    os.chmod(f, 0o444)
    old = scaffold.TEMPLATE
    try:
        scaffold.TEMPLATE = src
        dst = tmp_path / "proj"
        (dst / "clone").mkdir(parents=True)
        (dst / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
        try:
            scaffold.scaffold(dst)
        except TypeError:
            pytest.skip("scaffold signature differs")
    finally:
        scaffold.TEMPLATE = old
    assert (dst / "app" / "x.js").stat().st_mode & stat.S_IWUSR


def test_the_finish_clock_names_only_the_close_out_near_the_limit(root, monkeypatch):
    """No clock closes out open work; without the launcher's spend.json the close-out comes from LATE_FRAC of the stated
    budget, every type built or not, and then the held stop, the scoreboard's Next and a PostToolUse note name it."""
    import build_hold
    sys.path.insert(0, str(PLUGIN / "skills" / "clone-from-videos" / "scripts"))
    import scoreboard
    monkeypatch.setattr(holds, "solo_budget", lambda r: 120.0)
    monkeypatch.setattr(holds, "built", lambda r: {"all_built": True, "types": {}})
    late = holds.LATE_FRAC * 120.0
    monkeypatch.setattr(holds, "applies", lambda r, t="": late - 1)
    assert holds.finish_due(root) is None and holds.past_finish(root) is None   # every type built: no early close-out
    monkeypatch.setattr(holds, "applies", lambda r, t="": late)
    assert holds.finish_due(root) == (late, 120.0)
    t = holds.finish_text(late, 120.0)
    assert t.startswith(f"bench-clone FINISH NOW: minute {late:.0f} of 120; the run is near its spend or time limit.")
    assert "State: DONE" in t and "gates.py" in t and "commit_units.sh" in t and "$V" not in t
    assert "Complete: no" in t and "closed out" in t and holds.NO_USER in t   # an honest DONE at the close-out
    assert opening.first_pass_refusal("python3 reach.py .", root) is None     # no hold refuses the close-out
    (root / "STATUS.md").write_text("State: DONE\n")
    assert holds.finish_due(root) is None                     # written: the clock is silent
    assert holds.past_finish(root) == (late, 120.0)           # but the holds stay open
    assert build_hold.done_stop(root) == ""                   # no "set State: BUILDING" re-prompt
    ranked = scoreboard._ranked({"minutes": late, "stated": 120.0, "rows": [], "flows": [], "n_tasks": 0,
                                 "first_pass": {"types": ["T01"], "frames": 3}})
    assert len(ranked) == 1 and ranked[0][0] == "finish"     # outranks the first pass too
    assert build_hold.CONT_CAP >= 10


@pytest.mark.parametrize("sp,due", [
    ({"cost_usd": 7.9, "cap_usd": 10.0, "minutes": 50, "cap_min": 120}, False),   # $2.1 left > 10 min at $0.16/min
    ({"cost_usd": 9.2, "cap_usd": 10.0, "minutes": 5, "cap_min": 120}, True),     # inside CLOSE_RESERVE_FRAC of the cap
    ({"cost_usd": 1.0, "cap_usd": 10.0, "minutes": 96, "cap_min": 120}, False),   # 0.8 of the wall cap is no close-out
    ({"cost_usd": 1.0, "cap_usd": 10.0, "minutes": 110, "cap_min": 120}, True),   # CLOSE_RESERVE_MIN wall minutes left
    ({"cost_usd": 6.0, "cap_usd": 10.0, "minutes": 30, "cap_min": 60}, False),    # $4 left > 10 min at $0.2/min
    ({"cost_usd": 8.2, "cap_usd": 10.0, "minutes": 30, "cap_min": 600}, False),   # rate term capped at 15% ($1.5)
    ({"cost_usd": 8.6, "cap_usd": 10.0, "minutes": 30, "cap_min": 600}, True),    # $1.4 left < the capped $1.5 reserve
    ({"cost_usd": 1.0, "cap_usd": 10.0, "minutes": 5, "cap_min": 120, "resumes": 3, "max_resumes": 3}, True),  # last
    ({"cost_usd": 1.0, "cap_usd": 10.0, "minutes": 5, "cap_min": 120, "resumes": 2, "max_resumes": 3}, False),
])
def test_the_launchers_spend_file_decides_the_close_out(root, monkeypatch, sp, due):
    """With clone/private/spend.json the close-out comes only near the run's spend or wall cap or on its last
    resume, whatever the stated budget says; past_finish then reads the wall cap."""
    monkeypatch.setattr(holds, "solo_budget", lambda r: 60.0)
    monkeypatch.setattr(holds, "applies", lambda r, t="": 500.0)   # far past 1.5x stated: the file decides
    (root / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (root / ".budget.json").write_text(_b(sp))
    assert holds.finish_due(root) == ((float(sp["minutes"]), float(sp["cap_min"])) if due else None)


def test_a_stale_spend_file_falls_back_to_the_stated_clock(root, monkeypatch):
    """A spend.json the launcher stopped writing (older than SPEND_STALE_S) is no reading of the run."""
    monkeypatch.setattr(holds, "solo_budget", lambda r: 60.0)
    monkeypatch.setattr(holds, "applies", lambda r, t="": holds.LATE_FRAC * 60.0)
    f = root / ".budget.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(_b({"cost_usd": 0.1, "cap_usd": 10.0, "minutes": 5, "cap_min": 120}))
    assert holds.spend(root) and holds.finish_due(root) is None             # fresh: the file decides
    old = f.stat().st_mtime - holds.SPEND_STALE_S - 60
    os.utime(f, (old, old))
    assert holds.spend(root) is None and holds.finish_due(root) == (holds.LATE_FRAC * 60.0, 60.0)


@pytest.mark.parametrize("cost,minutes,stated_frac,due", [
    (None, None, -1, False), (None, None, 0, True),         # no spend.json: TASKS_DUE_FRAC of the stated minutes
    (-0.01, -0.1, -1, False), (0, -0.1, -1, True),           # TASKS_SPEND of the spend cap
    (-0.1, 0.0, -1, True),                                   # TASKS_SPEND of the wall cap (minutes at the share)
    (-0.1, -0.1, 0, True),                                   # spend not there yet, the stated clock is: whichever first
])
def test_tasks_fall_due_from_their_share_of_the_run(root, cost, minutes, stated_frac, due):
    """Tasks rank right after the visual lead from TASKS_DUE_FRAC of the stated time or TASKS_SPEND of the run's
    spend or wall cap (clone/private/spend.json), whichever comes first."""
    if cost is not None:   # offsets from the share: 0 = exactly at it, negative = short of it
        (root / "clone" / "private").mkdir(parents=True, exist_ok=True)
        (root / ".budget.json").write_text(_b(
            {"cost_usd": round((holds.TASKS_SPEND + cost) * 10.0, 4), "cap_usd": 10.0,
             "minutes": round((holds.TASKS_SPEND + minutes) * 100.0, 4), "cap_min": 100}))
    m = holds.TASKS_DUE_FRAC * 120.0 + (0 if stated_frac == 0 else -1)
    assert holds.tasks_due(root, m, 120.0) is due


# benign Bash commands are not app writes, --help is not held, and a future stamp does not freeze the escape.
@pytest.mark.parametrize("cmd, held", [
    ("sed -i '' 's/a/b/' clone/NOW.md", False),
    ("mkdir -p .trash && mv README.md .trash/", False),
    ("python3 - <<'EOF'\nimport json\njson.dump({}, open('clone/notes.json','w'))\nEOF", False),
    ("cat > app/x.js <<'EOF'\nx\nEOF", True),
    ("cat > server.py <<'EOF'\nx\nEOF", True),
])
def test_survey_bash_targets(root, env, cmd, held):
    assert bash(root, env, cmd)[0] == (2 if held else 0)


def test_help_is_never_a_check_and_a_future_stamp_is_stale(root, monkeypatch):
    assert opening.first_pass_refusal("python3 quick_check.py --help", root) is None
    holds.update(root, "refusal:first_pass", lambda old: {"at": opening._now() + 3600, "n": 3})
    assert opening._refuse(root, "first_pass") == 4                   # counted, not frozen at the future stamp


# a new top-level file written by a redirect is a real app write; bare markers plus the seed are no first pass.
@pytest.mark.parametrize("cmd", ["cat > index.js <<'EOF'\nx\nEOF", "mkdir -p web && cat > web/app.js <<'EOF'\nx\nEOF",
                                 "echo x | tee styles.css"])
def test_a_redirect_to_a_new_top_is_survey_held(root, env, cmd):
    assert bash(root, env, cmd)[0] == 2


def test_bare_markers_and_the_seed_are_no_first_pass(root):
    (root / "clone" / "private" / "brief" / "T02.md").write_text("### s002 · T02 · key frames v1/f4\n'Second Screen Label'\n")
    (root / "app" / "app.js").write_text("// T01\n// T02\n")
    (root / "data").mkdir(exist_ok=True)
    (root / "data" / "seed.json").write_text(json.dumps({"x": "second screen label"}))
    assert "T02" in opening.unbuilt_types(root)                           # a list of markers is no code
    (root / "app" / "app.js").write_text("// T01\n// T02\n" + "".join(f"const v{i} = render({i});\n" for i in range(25)))
    assert "T02" not in opening.unbuilt_types(root)                       # real code rendering the seed


def test_finish_holds_are_capped_per_segment_then_the_stop_goes_through(root, monkeypatch):
    """Finish holds are capped per segment, so they do not draw a stream of identical status reports; FINISH_HOLDS
    then a stop."""
    import build_hold
    monkeypatch.setattr(holds, "finish_due", lambda r, t="": (80.0, 120.0))
    monkeypatch.setattr(build_hold, "off", lambda: False)
    got = [build_hold.continue_stop(root, {}) for _ in range(holds.FINISH_HOLDS + 2)]
    assert all("FINISH NOW" in g and "Held stop" not in g for g in got[:holds.FINISH_HOLDS])
    assert got[holds.FINISH_HOLDS:] == ["", ""]


def test_finish_holds_come_before_the_cont_caps_and_never_bump_them(root, monkeypatch):
    """A session whose cont holds are spent still gets the close-out."""
    import build_hold
    monkeypatch.setattr(build_hold, "off", lambda: False)
    seg = holds.segment(root)
    for _ in range(build_hold.CONT_SEG_CAP):
        holds.bump(root, f"cont_seg:{seg}")
    monkeypatch.setattr(holds, "finish_due", lambda r, t="": (70.0, 120.0))
    assert "FINISH NOW" in build_hold.continue_stop(root, {})
    assert holds.count(root, f"cont_seg:{seg}") == build_hold.CONT_SEG_CAP


@pytest.mark.parametrize("dm, all_built, finish", [(-1.0, True, False), (0.0, False, True)])
def test_the_scoreboard_never_finishes_early_when_every_type_is_built(root, monkeypatch, dm, all_built, finish):
    m = holds.LATE_FRAC * 120.0 + dm   # no spend.json: only LATE_FRAC of the stated time closes out
    sys.path.insert(0, str(PLUGIN / "skills" / "clone-from-videos" / "scripts"))
    import scoreboard
    monkeypatch.setattr(holds, "built", lambda r: {"all_built": all_built, "types": {}})
    ranked = scoreboard._ranked({"minutes": m, "stated": 120.0, "rows": [], "flows": [], "n_tasks": 0,
                                 "root": str(root), "first_pass": {"types": ["T01"], "frames": 3}})
    assert (ranked[0][0] == "finish") is finish


def test_a_closed_out_done_with_complete_no_is_done_for_the_hooks(root):
    (root / "STATUS.md").write_text("# Status\nState: DONE\nComplete: no (T03, T04 open)\n")
    assert holds.done_files(root) and not holds.near_done(root)


def test_a_resumed_session_past_the_clock_starts_with_the_close_out(root, monkeypatch):
    """The resume card past the finish clock shows the close-out, not the finish guide (build the open types)."""
    import session_context
    (root / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    monkeypatch.setattr(holds, "finish_due", lambda r, t="": (70.0, 120.0))
    _, g = session_context.work(root, "resume")
    assert g and "FINISH NOW" in g[-1]


def review_ran(root, groups=("A",), diffs=("A",)):
    d = root / "clone" / "private" / "review"
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.md").write_text("# Review\n\n" + "".join(f"## Group {g}\n- s001\n\n" for g in groups))
    for g in diffs:
        (d / f"diffs_{g}.md").write_text("- [ ] x\n")


def test_the_fidelity_review_holds_the_first_crawl_until_critics_ran(root, monkeypatch):
    """Past the first pass the FIRST reach walk or full check waits for the review, --fast never waits,
    and REVIEW_ESCAPE refusals open it for good."""
    monkeypatch.setattr(opening, "ESCAPE_GAP_S", 0)
    assert opening.review_refusal("python3 reach.py .", root) is None   # the first pass still open: not this hold
    opening._set_open(root, "first_pass", "test")
    assert opening.review_refusal("python3 quick_check.py . --fast", root) is None
    seen = [opening.review_refusal("python3 reach.py .", root) for _ in range(opening.REVIEW_ESCAPE + 1)]
    assert all(x and "fidelity review" in x and "bench-clone:critic" in x for x in seen[:-1]) and seen[-1] is None
    assert opening.review_refusal("python3 quick_check.py .", root) is None  # opened for good


@pytest.mark.parametrize("cmd,fast", [
    ("python3 quick_check.py . --fast", True),
    ("python3 quick_check.py . --fast && git log -1", True),            # a non-check part is not judged
    ("python3 quick_check.py . --fast; python3 reach.py .", False),     # each check judged on its own
    ("python3 quick_check.py . --fast | tee x.log && python3 quick_check.py .", False),
    ("python3 reach.py . --fast", False),                                # a reach walk is never fast
    ("python3 quick_check.py . --fast 2>&1 | tail -5", True),            # the & of 2>&1 splits nothing
    ("git status", False),                                               # no check at all
])
def test_fast_only_judges_every_simple_command(cmd, fast):
    assert opening.fast_only(cmd) is fast


@pytest.mark.parametrize("groups,diffs,done", [
    (None, (), False),                    # no index.md
    ((), ("A",), False),                  # an index naming no group
    (("A", "B"), ("A",), False),          # group B's critic has not written its diffs file
    (("A", "B"), ("A", "B"), True),
    (("A",), ("empty",), False),          # a diffs file with no item line and no "none" is no critic's output
])
def test_review_done_needs_every_groups_diffs_file(root, groups, diffs, done):
    if groups is not None:
        review_ran(root, groups, [g for g in diffs if g != "empty"])
    if "empty" in diffs:
        (root / "clone" / "private" / "review" / "diffs_A.md").write_text("# Group A\n\nnotes to self\n")
    assert opening.review_done(root) is done


def test_a_finished_review_opens_the_hold_and_the_finish_clock_never_waits(root, monkeypatch):
    opening._set_open(root, "first_pass", "test")
    monkeypatch.setattr(holds, "past_finish", lambda r, t="": (80.0, 120.0))
    assert opening.review_refusal("python3 reach.py .", root) is None       # close-out: no hold refuses it
    monkeypatch.setattr(holds, "past_finish", lambda r, t="": None)
    assert opening.review_refusal("python3 quick_check.py . --fast; python3 reach.py .", root)
    review_ran(root, ("A", "B"), ("A",))
    assert opening.review_refusal("python3 reach.py .", root)                # one group's diffs missing
    review_ran(root, ("A", "B"), ("A", "B"))
    assert opening.review_refusal("python3 reach.py .", root) is None
    assert opening._open(root, "review")


def test_the_review_hold_is_reached_from_the_guard(root, env):
    """The PreToolUse guard runs it after the first-pass hold (a fire test through the real hook)."""
    opening._set_open(root, "first_pass", "test")
    sub = run("guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(root), "agent_id": "a1",
                           "tool_input": {"command": "python3 reach.py .", "timeout": 600000}}, env)
    assert "fidelity review" not in json.dumps(sub), sub     # a subagent's reach walk never spends the build's refusals
    out = bg(root, env, "python3 reach.py .")
    assert "fidelity review" in json.dumps(out), out


# ---------------------------------------------------------------- critic output format, check pace
@pytest.mark.parametrize("text,done", [
    ("- frame 3 | clone | .banner: missing the age field\n", True),        # the critic brief's item line
    ("- no visible difference\n", True),
    ("T01: 6 items\n", True),
    ("none\n", True),
    ("- [x] applied\n", True),
    ("", False),
    ("# Group A\n\nborder: none on the banner\n", False),                  # 'none' inside prose is no review
])
def test_review_done_reads_the_critic_brief_s_own_format(root, text, done):
    d = root / "clone" / "private" / "review"
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.md").write_text("## Group A\n- s001\n")
    (d / "diffs_A.md").write_text(text)
    assert opening.review_done(root) is done


def test_full_checks_are_paced_and_the_pace_is_bounded(root, monkeypatch):
    """One full check start per PACE_GAP_S;
    --fast, gates, the close-out and a check past the gap run; PACE_ESCAPE refusals, then the next one runs."""
    (root / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    t = [10_000.0]
    monkeypatch.setattr(opening, "_now", lambda: t[0])
    assert opening.pace_refusal("python3 reach.py .", root) is None              # the first one runs
    t[0] += 60
    assert opening.pace_refusal("python3 quick_check.py . --fast", root) is None  # fast never paced
    assert opening.pace_refusal("python3 /x/gates.py .", root) is None            # gates are never paced
    got = opening.pace_refusal("python3 quick_check.py .", root)
    assert got and "CHECK PACE" in got and "refusal 1 of" in got
    assert "refusal 1 of" in opening.pace_refusal("python3 reach.py .", root)     # same second: counted once
    for k in range(2, opening.PACE_ESCAPE + 1):
        t[0] += opening.ESCAPE_GAP_S + 1
        assert f"refusal {k} of" in opening.pace_refusal("python3 reach.py .", root)
    t[0] += opening.ESCAPE_GAP_S + 1
    assert opening.pace_refusal("python3 reach.py .", root) is None              # bounded: then it runs
    t[0] += 60
    assert opening.pace_refusal("python3 reach.py .", root)                       # and starts a new window
    t[0] += opening.PACE_GAP_S
    assert opening.pace_refusal("python3 reach.py .", root) is None              # past the gap it runs
    t[0] += 60
    monkeypatch.setattr(holds, "past_finish", lambda r, tr="": (90.0, 110.0))
    assert opening.pace_refusal("python3 reach.py .", root) is None              # the close-out is never paced


def test_the_pace_is_reached_from_the_guard_and_never_paces_a_subagent(root, monkeypatch):
    import guard
    (root / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    monkeypatch.setattr(opening, "first_pass_refusal", lambda c, r: None)
    monkeypatch.setattr(opening, "review_refusal", lambda c, r: None)
    assert guard.first_pass("python3 reach.py .", str(root)) is None
    assert "CHECK PACE" in (guard.first_pass("python3 reach.py .", str(root)) or "")
    assert guard.first_pass("python3 reach.py .", str(root), subagent=True) is None


def test_the_close_out_keeps_a_reserve_not_a_fraction():
    """A slow spend line (half its spend unused at minute 80 of 100) closes out at minute 90, not 80; a 3-builder rate
    closes out with ~10 minutes of its spend left, never at a burst's 25."""
    spend = {"cost_usd": 3.8, "cap_usd": 8.0, "minutes": 80.0, "cap_min": 100.0, "resumes": 0, "max_resumes": 20}
    assert not holds.run_out(spend) and holds.run_out({**spend, "minutes": 90.0, "cost_usd": 4.0})
    sp = {"cost_usd": 5.8, "cap_usd": 8.0, "minutes": 30.0, "cap_min": 110.0, "resumes": 0, "max_resumes": 20}
    assert not holds.run_out(sp)                                     # $2.2 left > 10 min at $0.19/min
    # the rate term is capped at 15% of the cap ($1.20 here): a lead-alone close-out costs ~$1.0 over ~12 min
    # ($0.08/min) while a whole-run rate with 3 builders ($0.22/min) would predict 2.7x that and close out too early
    assert not holds.run_out({**sp, "cost_usd": 6.4, "minutes": 33.0})   # $1.6 left > the capped $1.20
    assert holds.run_out({**sp, "cost_usd": 6.9, "minutes": 35.0})       # $1.1 left





@pytest.mark.parametrize("room", [True, False])
def test_the_segment_cap_holds_a_stop_while_the_capped_run_has_room(root, monkeypatch, room):
    """30 held stops in one segment (Bash calls between them) ended three one-segment builds at minute 80-90 of 120
    with no State: DONE line; while early_room lasts the stop is held, after it the cap lets the stop through."""
    import build_hold
    monkeypatch.setattr(build_hold, "off", lambda: False)
    monkeypatch.setattr(holds, "finish_due", lambda r, t="": None)
    monkeypatch.setattr(build_hold, "builders_running", lambda r, d: False)
    monkeypatch.setattr(build_hold, "early_room", lambda r, t="": room)
    seg = holds.segment(root)
    for _ in range(build_hold.CONT_SEG_CAP):
        holds.bump(root, f"cont_seg:{seg}")
    got = build_hold.continue_stop(root, {})
    assert ("no State: DONE line is written" in got) is room
    assert (got == "") is (not room)
