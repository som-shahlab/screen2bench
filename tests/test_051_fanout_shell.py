"""The shell and the seed are the first fan-out unit (`build-shell`); the screen units depend on it; app-wide
chrome lives in the shell; the shell unit's stop runs the seed check and the privacy scans on its commit; a fix unit
that changed app/ after the newest task check of its tasks gets one hold; after two failed shell units the lead writes
the shell (the 0.50.0 path)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
HOOK = BC / "hooks" / "subagent_stop.py"
SKILL = BC / "skills" / "clone-from-videos"
sys.path.insert(0, str(BC / "hooks"))
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(BC / "skills" / "verify-benchmark" / "scripts"))
import fanout  # noqa: E402
import holds  # noqa: E402

N = 4
# 0.50.0 stage-1.md: the lead's seed rule, moved verbatim into the shell unit's brief
SEED_RULE = ("Seed: every record the screens show, people from the brief's list exactly, rows in the recorded order (a record seeded for a task "
             "goes after them). Every row opens a full record: one function fills every section and banner field on every row")
SHELL_STEP = "write the shell (app/index.html, app/app.css, app/app.js nav and header), the seed"
FORMATS_SEED = "People: the brief's list (recorded people in order, then extra rows), copied exactly."


def git(r, *a):
    return subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", *a], cwd=r, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def proj(tmp_path, monkeypatch):
    r = tmp_path / "ws"
    pv = r / "clone" / "private"
    (pv / "brief").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo", "budget_min": 120,
                                                         "base_url": "http://127.0.0.1:9012",
                                                         "ports": {"main": 9012, "range": [9101, 9140]}}))
    lines, index, screens_md = [], {"screens": [], "frames": {}}, []
    for t in range(1, N + 1):
        typ, sid = f"T{t:02d}", f"s{t:03d}"
        lines.append(f"- {typ} · {'workflow' if t <= 2 else 'secondary'} · 1 screen(s) · x")
        f = f"v1/v1_t{t}000"
        p = r / "clone" / "frames" / f"{f}.jpg"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"jpg")
        index["frames"][f] = {"screen": sid}
        index["screens"].append({"id": sid, "frames": 1, "key_frames": [f"clone/frames/{f}.jpg"]})
        (pv / "brief" / f"{typ}.md").write_text(f"# {typ}: one screen type, 1 recorded screen(s): {sid}\n")
        (pv / "packets" / sid).mkdir(parents=True)
        (pv / "packets" / sid / "checklist.txt").write_text(f"[10, 10] Open {typ}\n[10, 40] Save\n")
        screens_md.append(f"{sid} | /p{chr(96 + t)} | screen {t}")
    (pv / "brief.md").write_text("\n".join(lines) + "\n")
    (pv / "packets" / "index.json").write_text(json.dumps(index))
    (r / "clone" / "trace").mkdir()
    (r / "clone" / "trace" / "screens.md").write_text("\n".join(screens_md) + "\n")
    (r / "app" / "screens").mkdir(parents=True)
    git(r, "init", "-q")
    git(r, "commit", "-q", "--allow-empty", "-m", "init")
    monkeypatch.setattr(holds, "past_finish", lambda root, transcript="": None)
    return r


def run(proj, capsys, *extra):
    assert fanout.main([str(proj), *extra]) == 0
    return capsys.readouterr().out


def ends(proj, *e):
    holds.update(proj, "shell_unit", lambda _: {"ends": list(e), "n": 0, "sha": ""})


def test_plan_lists_build_shell_first_and_screen_units_depend_on_it(proj, capsys):
    out = run(proj, capsys)
    units = [ln for ln in out.splitlines() if ln.startswith("- build-")]
    assert units[0].startswith("- build-shell: FIRST") and len(units) >= 3
    assert all("depends on build-shell" in ln for ln in units[1:])
    assert "--claim build-shell" in out and "--claim build-g1" not in out   # only the shell unit is spawned now
    assert "Do not write the shell, the seed or any screen yourself" in out
    ends(proj, "green")   # its stop passed the seed and privacy checks: the screen units start
    out = run(proj, capsys)
    assert "--claim build-g1" in out and "--claim build-shell" not in out and "depends on" not in out


def test_shell_brief_carries_the_moved_stage1_text_and_the_seed_rules(proj, capsys):
    run(proj, capsys)
    b = (proj / "clone" / "private" / "fanout" / "build-shell.md").read_text()
    assert b.splitlines()[0] == "bench-clone unit: build-shell"
    assert SEED_RULE in b and SHELL_STEP in b and FORMATS_SEED in b
    assert "/pa" in b and "/pd" in b   # the nav links every recorded route
    assert "commit_units.sh --final build-shell" in b
    stage1 = (SKILL / "references" / "stage-1.md").read_text()
    assert SEED_RULE not in stage1   # moved, not copied: the lead no longer writes the seed
    assert "build-shell" in stage1
    # the lead writes neither the first shell, the seed nor the screens, but still applies shared items afterwards
    assert "you do not\n   write the first shell, the seed or the screens" in stage1 and "write app code" not in stage1
    skill = (SKILL / "SKILL.md").read_text()
    assert "you do not write the first shell, the seed or the screens" in skill and "write app code" not in skill
    assert "the shared items are yours as before" in skill
    # the lead's 0.50.0 privacy and seed rules travel with the shell work
    assert "neutral wordmark" in b and "never the recorded product or vendor name or logo" in b
    assert "Never copy a recorded image into app/." in b
    assert "One screen shown for two records in two states is two seeded records, each reachable from its list." in b
    # a bounded wall time and an early commit (each commit renews the claim)
    assert "within about 15 minutes" in b and "Commit as soon as the shell files and the seed exist" in b


def test_chrome_rule_in_screen_briefs_and_references(proj, capsys):
    run(proj, capsys)
    ends(proj, "green")
    run(proj, capsys)
    for name in ("build-g1.md", "build-shell.md"):   # the shell brief was written by the first run
        b = (proj / "clone" / "private" / "fanout" / name).read_text()
        assert "lives in the shared shell" in b and "never in a screen file" in b
    assert "questions for the lead" in (proj / "clone" / "private" / "fanout" / "build-g1.md").read_text()
    for ref in (SKILL / "references" / "stage-1.md", SKILL / "references" / "screen-loop.md",
                BC / "skills" / "build-environment" / "references" / "screens.md"):
        assert "in a screen file" in ref.read_text(), ref


def test_fallback_after_two_failed_shell_units(proj, capsys):
    ends(proj, "none")   # one failure: the shell unit is spawned again, told an earlier one failed
    out = run(proj, capsys)
    assert "--claim build-shell" in out and "--claim build-g1" not in out
    assert "An earlier build-shell unit ended" in (proj / "clone" / "private" / "fanout" / "build-shell.md").read_text()
    ends(proj, "none", "red")   # two failures: the lead writes the shell, then spawns the screen units
    out = run(proj, capsys)
    assert "failed 2 times" in out and "The shell and the seed are yours" in out
    assert "--claim build-g1" in out and "--claim build-shell" not in out


# ---------------------------------------------------------------- the stop holds (hooks/subagent_stop.py)
def transcript(r, unit):
    p = r.parent / f"{unit}.jsonl"
    p.write_text(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content":
                 f"     1\tbench-clone unit: {unit}\n     2\t# Unit {unit} in {r}\n"}]}}) + "\n")
    return p


def stop(r, tp):
    inp = json.dumps({"hook_event_name": "SubagentStop", "cwd": str(r), "transcript_path": str(r.parent / "lead.jsonl"),
                      "agent_transcript_path": str(tp), "agent_id": "a1", "stop_hook_active": False})
    p = subprocess.run([sys.executable, str(HOOK)], input=inp, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout) if p.stdout.strip() else None


SERVER = '''import json
from pathlib import Path
DEFAULT_TODAY = "2026-01-15"
def seeded_state(seed, today):
    return json.loads((Path(__file__).parent / "data" / "seed.json").read_text())
class Store:
    def __init__(self):
        self.state = seeded_state(0, DEFAULT_TODAY)
if __name__ == "__main__":
    raise SystemExit("not in a test")
'''


def shell_commit(r, seed):
    (r / "data").mkdir(exist_ok=True)
    (r / "data" / "seed.json").write_text(json.dumps(seed))
    (r / "server.py").write_text(SERVER)
    git(r, "add", "server.py", "data")
    git(r, "commit", "-q", "-m", "unit:build-shell")


def test_shell_stop_hold_runs_seed_check_and_privacy_scans_on_its_commit(proj):
    cfg = json.loads((proj / "clone" / "config.json").read_text())
    cfg.update(personal_data_file="clone/private/pd.txt", real_people=True)
    (proj / "clone" / "config.json").write_text(json.dumps(cfg))
    (proj / "clone" / "private" / "pd.txt").write_text("Quillborne Zarathex\n")
    v = proj / "clone" / "frames" / "v1"   # the recording's OCR: a fax number carry_over must keep out
    ocr = {f"v1_t{t}000": "Fax 650-555-2231 Open" for t in range(1, N + 1)}
    (v / "index.json").write_text(json.dumps([{"frame": f, "t": float(i)} for i, f in enumerate(ocr)]))
    (v / "ocr.json").write_text(json.dumps(ocr))
    rows = [{"id": f"R{k}", "name": "Quillborne Zarathex" if k == 1 else f"Row {k}", "fax": "650-555-2231",
             "notes": [] if k == 1 else [{"text": "n"}]} for k in range(1, 5)]
    shell_commit(proj, {"records": rows})
    tp = transcript(proj, "build-shell")
    out = stop(proj, tp)
    assert out and out["decision"] == "block"
    why = out["reason"]
    assert "seed_check:" in why and "deid_scan:" in why and "carry_over:" in why and "hold 1 of 3" in why
    assert "Quillborne" not in why and "555-2231" not in why   # a hold names places and classes, never the value
    for r in rows:
        r["fax"] = "555-0100"
    rows[0].update(name="Row 1", notes=[{"text": "n"}])
    shell_commit(proj, {"records": rows})
    assert stop(proj, tp) is None
    assert holds.get(proj, "shell_unit")["ends"] == ["green"]


def test_shell_stop_without_a_commit_is_recorded_as_a_failure(proj):
    assert stop(proj, transcript(proj, "build-shell")) is None
    assert holds.get(proj, "shell_unit")["ends"] == ["none"]


def fix_setup(r):
    (r / "clone" / "private" / "fanout").mkdir(parents=True, exist_ok=True)
    (r / "clone" / "private" / "fanout" / "groups.json").write_text(json.dumps({"g1": ["T01"], "g2": ["T02"]}))
    (r / "clone" / "private" / "fanout" / "fix-g1.md").write_text(
        "bench-clone unit: fix-g1\nYour port for a server of your own: 9121.\n")
    (r / "clone" / "tasks").mkdir(parents=True)
    (r / "clone" / "tasks" / "t-open.json").write_text(json.dumps({"id": "t-open", "golden": [{"click": "Open T01"}]}))
    (r / "clone" / "tasks" / "t-other.json").write_text(json.dumps({"id": "t-other", "golden": [{"click": "Open T02"}]}))
    (r / "app" / "screens" / "g1.js").write_text("// T01\n")
    git(r, "add", "app")
    git(r, "commit", "-q", "-m", "unit:fix-g1")


def test_fix_unit_that_changed_app_after_its_task_check_is_held_once(proj):
    fix_setup(proj)
    tp = transcript(proj, "fix-g1")
    out = stop(proj, tp)
    assert out and out["decision"] == "block"
    why = out["reason"]
    assert "check_tasks.py --task t-open --base-url http://127.0.0.1:9121" in why and "t-other" not in why
    assert "verbatim" in why and "the only such hold" in why
    assert stop(proj, tp) is None   # once, then the stop goes through


def test_fix_unit_with_a_newer_task_check_is_not_held(proj):
    fix_setup(proj)
    ev = proj / "clone" / "evidence"
    ev.mkdir(parents=True)
    import time
    (ev / "check_tasks-20991231T000000Z-x.log").write_text(
        f"check_tasks: 1 task(s)\ncheck_tasks ids: t-open\ncheck_tasks started {int(time.time()) + 60}\nRESULT: GREEN\n")
    assert stop(proj, transcript(proj, "fix-g1")) is None


def test_fix_brief_ends_with_the_task_check_on_its_own_server(proj, capsys, monkeypatch):
    ends(proj, "green")
    (proj / "clone" / "tasks").mkdir(parents=True)
    (proj / "clone" / "tasks" / "t-open.json").write_text(json.dumps({"id": "t-open", "golden": [{"click": "Open T01"}]}))
    run(proj, capsys)
    monkeypatch.setattr(fanout, "open_types", lambda root: None)
    run(proj, capsys, "--fix")
    groups = json.loads((proj / "clone" / "private" / "fanout" / "groups.json").read_text())
    g = next(g for g, ts in groups.items() if "T01" in ts)
    b = (proj / "clone" / "private" / "fanout" / f"fix-{g}.md").read_text()
    tail = b.rstrip().split("\n## ")[-1]
    assert tail.startswith("Last, before your --final commit: the task check")
    assert "check_tasks.py --task t-open --base-url http://127.0.0.1:91" in tail and "verbatim" in tail


def test_the_shell_units_commit_alone_is_not_the_fan_out(proj, capsys):
    import opening
    run(proj, capsys)   # groups.json and the briefs exist
    git(proj, "commit", "-q", "--allow-empty", "-m", "unit:build-shell")
    claims = Path(git(proj, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    claims.mkdir(parents=True)
    (claims / ".released-build-shell").write_text("0\n")
    assert not opening.fanned_out(proj)   # the screen units have not been spawned yet
    git(proj, "commit", "-q", "--allow-empty", "-m", "unit:build-g1")
    assert opening.fanned_out(proj)


# ---------------------------------------------------------------- fail closed (security review of 1a5e3e4)
def privacy_project(proj):
    cfg = json.loads((proj / "clone" / "config.json").read_text())
    cfg.update(personal_data_file="clone/private/pd.txt", real_people=True)
    (proj / "clone" / "config.json").write_text(json.dumps(cfg))
    (proj / "clone" / "private" / "pd.txt").write_text("Quillborne Zarathex\n")
    v = proj / "clone" / "frames" / "v1"
    ocr = {f"v1_t{t}000": "Open record" for t in range(1, N + 1)}
    (v / "index.json").write_text(json.dumps([{"frame": f, "t": float(i)} for i, f in enumerate(ocr)]))
    (v / "ocr.json").write_text(json.dumps(ocr))


def test_a_seed_state_that_times_out_holds_the_shell_unit_never_passes_it(proj):
    shell_commit(proj, {"records": [{"id": f"R{k}", "notes": [{"text": "n"}]} for k in range(1, 5)]})
    (proj / "server.py").write_text("import time\ntime.sleep(60)\n" + SERVER)   # importing it never finishes
    git(proj, "commit", "-q", "-am", "unit:build-shell")
    out = stop(proj, transcript(proj, "build-shell"))
    assert out and out["decision"] == "block"
    assert "seed_check: server.py could not build its seeded state (timed out)" in out["reason"]
    assert holds.get(proj, "shell_unit")["ends"] == []   # held: no outcome yet, and no leftover "checking"


def test_a_leftover_checking_is_a_failure_never_done(proj, capsys):
    ends(proj, "checking")   # a stop hook cut off mid-check: the stop went through unchecked
    out = run(proj, capsys)
    assert "--claim build-shell" in out and "--claim build-g1" not in out
    assert "An earlier build-shell unit ended" in (proj / "clone" / "private" / "fanout" / "build-shell.md").read_text()
    ends(proj, "red", "checking")
    out = run(proj, capsys)
    assert "failed 2 times" in out and "--claim build-g1" in out


def test_a_file_named_like_an_option_is_scanned_not_read_as_a_flag(proj):
    privacy_project(proj)
    shell_commit(proj, {"records": [{"id": f"R{k}", "notes": [{"text": "n"}]} for k in range(1, 5)]})
    (proj / "--secret-selftest").write_text("Quillborne Zarathex\n")   # relative, deid_scan would run its selftest
    git(proj, "add", "--", "--secret-selftest")
    git(proj, "commit", "-q", "-m", "unit:build-shell")
    out = stop(proj, transcript(proj, "build-shell"))
    assert out and out["decision"] == "block"
    assert "deid_scan:" in out["reason"] and "Quillborne" not in out["reason"]
    assert "carry_over: exit 2" not in out["reason"]   # no argument error either


# ---------------------------------------------------------------- loop bounds and the shell-to-screens gate
import time  # noqa: E402


def claims_dir(proj):
    d = Path(git(proj, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    d.mkdir(parents=True, exist_ok=True)
    return d


def claim(proj, age, name="build-shell"):
    """A build-shell claim (or its released copy) last renewed `age` seconds ago; returns its stamp."""
    stamp = str(int(time.time() - age))
    (claims_dir(proj) / name).write_text(f"{stamp}\n{proj}/server.py\n")
    return stamp


GREEN_SEED = {"records": [{"id": f"R{k}", "name": f"Row {k}", "fax": "555-0100", "notes": [{"text": "n"}]}
                          for k in range(1, 5)]}


def red_commit(proj):
    """A shell commit whose server.py cannot build its state: RED at once (no scan waits)."""
    shell_commit(proj, GREEN_SEED)
    (proj / "server.py").write_text(f"raise RuntimeError('broken {time.time()}')\n")
    git(proj, "commit", "-q", "-am", "unit:build-shell")


def test_a_shell_claim_that_ended_with_no_outcome_recorded_counts_as_a_failure(proj, capsys):
    # F1: the stop hook recorded nothing (no transcript path, or it failed early) and the unit's --final released
    # its claim: one failure, counted once per claim, so the two-failure fallback still fires
    shell_commit(proj, GREEN_SEED)
    claim(proj, 600, ".released-build-shell")
    for _ in range(2):   # running fanout again on the same ended claim never counts it twice
        out = run(proj, capsys)
        assert "--claim build-shell" in out and "--claim build-g1" not in out
        assert holds.get(proj, "shell_unit")["ends"] == ["red"]
    assert "An earlier build-shell unit ended" in (proj / "clone" / "private" / "fanout" / "build-shell.md").read_text()
    claim(proj, 60, ".released-build-shell")   # the respawned unit ended the same way
    out = run(proj, capsys)
    assert "failed 2 times" in out and "--claim build-g1" in out and "--claim build-shell" not in out


def test_a_stop_without_its_transcript_records_nothing_and_fanout_counts_it(proj, capsys):
    claim(proj, 30)
    shell_commit(proj, GREEN_SEED)
    inp = json.dumps({"hook_event_name": "SubagentStop", "cwd": str(proj), "agent_id": "a1"})
    p = subprocess.run([sys.executable, str(HOOK)], input=inp, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0 and not p.stdout.strip() and holds.get(proj, "shell_unit") is None
    (claims_dir(proj) / "build-shell").replace(claims_dir(proj) / ".released-build-shell")   # its --final
    out = run(proj, capsys)
    assert "--claim build-shell" in out and holds.get(proj, "shell_unit")["ends"] == ["red"]


def test_a_recorded_outcome_is_not_counted_again_from_the_released_claim(proj, capsys):
    privacy_project(proj)
    claim(proj, 30)
    shell_commit(proj, GREEN_SEED)
    assert stop(proj, transcript(proj, "build-shell")) is None
    assert holds.get(proj, "shell_unit")["ends"] == ["green"]
    d = claims_dir(proj)
    assert not (d / "build-shell").exists() and (d / ".released-build-shell").is_file()   # released on green (M1)
    out = run(proj, capsys)
    assert "--claim build-g1" in out and "--claim build-shell" not in out
    assert holds.get(proj, "shell_unit")["ends"] == ["green"]


def test_a_stop_with_no_commit_releases_the_claim_and_counts_once(proj, capsys):
    claim(proj, 30)
    assert stop(proj, transcript(proj, "build-shell")) is None
    d = claims_dir(proj)
    assert not (d / "build-shell").exists() and (d / ".released-build-shell").is_file()   # released on none (M9)
    run(proj, capsys)
    assert holds.get(proj, "shell_unit")["ends"] == ["none"]


@pytest.mark.parametrize("age", [5, 1500])   # fresh, and past the 20-min claim TTL with no commit yet (F2)
def test_a_running_shell_unit_holds_the_screen_units_and_is_never_spawned_twice(proj, capsys, age):
    claim(proj, age)
    out = run(proj, capsys)
    assert "build-shell: FIRST" in out and "(still running)" in out and "is still running" in out
    assert "--claim build-shell" not in out and "--claim build-g" not in out   # no screen claim while it runs
    assert holds.get(proj, "shell_unit") is None   # running is no failure


def test_a_shell_claim_whose_stop_never_ran_lapses_after_an_hour_as_a_failure(proj, capsys):
    claim(proj, fanout.SHELL_STALE_S + 60)
    out = run(proj, capsys)
    assert "--claim build-shell" in out and holds.get(proj, "shell_unit")["ends"] == ["none"]


def test_a_stop_with_no_commit_since_its_hold_is_let_go_red(proj):
    red_commit(proj)
    tp = transcript(proj, "build-shell")
    out = stop(proj, tp)
    assert out and "hold 1 of 3" in out["reason"]
    assert stop(proj, tp) is None   # no new commit since the hold: let go, never held again
    assert holds.get(proj, "shell_unit")["ends"] == ["red"]


def test_the_shell_hold_is_capped(proj):
    red_commit(proj)
    tp = transcript(proj, "build-shell")
    for k in range(1, 4):
        out = stop(proj, tp)
        assert out and f"hold {k} of 3" in out["reason"]
        red_commit(proj)   # a new commit each time, still RED
    assert stop(proj, tp) is None   # the 4th stop goes through, recorded red
    assert holds.get(proj, "shell_unit")["ends"] == ["red"]


def test_a_build_from_before_the_shell_unit_counts_its_shell_as_done(proj, capsys):
    git(proj, "commit", "-q", "--allow-empty", "-m", "unit:build-g1")   # pre-0.51 screen-unit commits, no ends
    out = run(proj, capsys)
    assert "--claim build-shell" not in out and "build-shell: FIRST" not in out and "--claim build-g2" in out


def test_a_held_shell_unit_whose_final_released_its_claim_reads_running(proj, capsys):
    # --final released the claim, then the stop was held RED; while it fixes the same files fanout
    # must never print a second build-shell claim; its next let-go clears the mark and the fallback still counts
    claim(proj, 30)
    red_commit(proj)
    (claims_dir(proj) / "build-shell").rename(claims_dir(proj) / ".released-build-shell")
    tp = transcript(proj, "build-shell")
    out = stop(proj, tp)
    assert out and out["decision"] == "block"
    assert fanout.shell_status(proj, {}) == "running"
    o = run(proj, capsys)
    assert "(still running)" in o and "--claim build-shell" not in o and "--claim build-g" not in o
    import opening
    assert opening._shell_held(proj)
    assert stop(proj, tp) is None                       # no commit since the hold: let go red, the mark cleared
    assert "holding" not in holds.get(proj, "shell_unit") and holds.get(proj, "shell_unit")["ends"] == ["red"]
    assert fanout.shell_status(proj, {}) == "open" and not opening._shell_held(proj)
    holds.update(proj, "shell_unit", lambda old: dict(old, ends=["red", "red"]))
    assert fanout.shell_status(proj, {}) == "lead"     # the two-failure fallback is unchanged


def test_a_hold_with_no_stop_after_it_lapses_as_one_failure(proj, capsys):
    # a held unit that died: after SHELL_STALE_S its hold counts once as a failure, never again on the next run
    holds.update(proj, "shell_unit", lambda _: {"ends": [], "n": 1, "sha": "x",
                                                "holding": time.time() - fanout.SHELL_STALE_S - 60})
    for _ in range(2):
        out = run(proj, capsys)
        assert "--claim build-shell" in out and holds.get(proj, "shell_unit")["ends"] == ["red"]
    assert "holding" not in holds.get(proj, "shell_unit")


def test_the_shell_hold_names_the_pool_remedy_for_invented_dates(proj):
    # an invented-date pool line holds the shell unit; its remedy is a pool (seed_check.POOL_MAX
    # per field, unlike task records' dates), the same as the lead's seed hold, not "filling the records"
    import seed_check
    rows = [dict(r, dob=f"19{50 + k}-0{k}-1{k}") for k, r in enumerate(GREEN_SEED["records"], 1)]
    shell_commit(proj, {"records": rows})
    out = stop(proj, transcript(proj, "build-shell"))
    assert out and "WARN seed" in out["reason"] and "invented" in out["reason"]
    assert f"pool of at most {seed_check.POOL_MAX} dates per field" in out["reason"]
    assert "unlike every task record's date, never by filling records" in out["reason"]


def test_a_cut_off_recheck_after_a_hold_never_reads_running_and_counts_once(proj, monkeypatch):
    # hold, a new commit, then the stop's re-check is cut off right after its "checking" write (the 20 s hook
    # timeout, or a crash): the unit has ended, so it never reads as running, and it counts as ONE failure
    import subagent_stop
    claim(proj, 30)
    red_commit(proj)
    (claims_dir(proj) / "build-shell").rename(claims_dir(proj) / ".released-build-shell")
    tp = transcript(proj, "build-shell")
    out = stop(proj, tp)
    assert out and out["decision"] == "block" and holds.get(proj, "shell_unit").get("holding")
    red_commit(proj)

    def cut_off(root, unit):
        raise SystemExit("hook timeout")
    monkeypatch.setattr(subagent_stop, "shell_checks", cut_off)
    with pytest.raises(SystemExit):
        subagent_stop.shell_reason(proj, "build-shell")
    st = holds.get(proj, "shell_unit")
    assert st["ends"] == ["checking"] and "holding" not in st
    for _ in range(2):   # read again later: still one failure, never a phantom running unit
        assert fanout.shell_status(proj, {}) == "open"
        assert holds.get(proj, "shell_unit")["ends"] == ["checking"]


def test_a_held_shell_refuses_a_lead_screen_write_as_the_shell_units(proj):
    # no build-shell claim file, only the hold mark: the lead's screen write is refused with the shell-unit text
    import opening
    holds.update(proj, "shell_unit", lambda _: {"ends": [], "n": 1, "sha": "x", "holding": time.time()})
    why = opening.fanout_refusal(proj, proj / "app" / "screens" / "g1.js")
    assert why and f"while unit {fanout.SHELL_UNIT} writes the shell and the seed" in why


def test_a_holding_mark_in_the_future_lapses_as_one_failure(proj):
    # a clock jump left the mark in the future; it is stale, never running forever
    holds.update(proj, "shell_unit", lambda _: {"ends": [], "n": 1, "sha": "x", "holding": time.time() + 10 * 86400})
    assert fanout.shell_status(proj, {}) == "open"
    st = holds.get(proj, "shell_unit")
    assert st["ends"] == ["red"] and "holding" not in st
