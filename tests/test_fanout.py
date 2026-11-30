"""Parallel team: fanout.py briefs (every frame, own file, absolute paths), the fan-out and claim holds on
main-thread screen writes, and the DONE gaps (a running unit, unread frames, no fan-out)."""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(BC / "hooks"))
sys.path.insert(0, str(BC / "skills" / "clone-from-videos" / "scripts"))
sys.path.insert(0, str(BC / "skills" / "validate-benchmark" / "scripts"))
import build_hold  # noqa: E402
import fanout  # noqa: E402
import holds  # noqa: E402
import look_guard  # noqa: E402
import opening  # noqa: E402

N = 6


def git(r, *a):
    return subprocess.run(["git", *a], cwd=r, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def proj(tmp_path, monkeypatch):
    r = tmp_path / "ws"
    pv = r / "clone" / "private"
    (pv / "brief").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo", "budget_min": 120,
                                                         "ports": {"main": 9012, "range": [9101, 9140]}}))
    (r / "clone" / ".hooks").mkdir(parents=True, exist_ok=True)   # build-shell has committed (the 0.51 shell hold is open)
    (r / "clone" / ".hooks" / "holds.json").write_text(json.dumps({"open:shell": "build-shell done"}))
    lines, index, screens_md = [], {"screens": [], "frames": {}}, []
    for t in range(1, N + 1):
        typ, sid = f"T{t:02d}", f"s{t:03d}"
        lines.append(f"- {typ} · {'workflow' if t <= 2 else 'secondary'} · 1 screen(s) · x")
        fr = [f"v1/v1_t{t}{k:03d}" for k in range(4)]
        for f in fr:
            p = r / "clone" / "frames" / f"{f}.jpg"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"jpg")
            index["frames"][f] = {"screen": sid}
        index["screens"].append({"id": sid, "frames": 4, "key_frames": [f"clone/frames/{fr[0]}.jpg"]})
        (pv / "brief" / f"{typ}.md").write_text(
            f"# {typ}: one screen type, 1 recorded screen(s): {sid}\n\n### {sid} · x · {typ} · key frames {fr[0]}\n")
        screens_md.append(f"{sid} | /p{chr(96 + t)} | screen {t}")
    index["frames"]["v1/v1_t9999"] = {"transient": True}  # a transition frame belongs to no screen
    (r / "clone" / "frames" / "v1" / "v1_t9999.jpg").write_bytes(b"jpg")
    (pv / "brief.md").write_text("\n".join(lines) + "\n")
    (pv / "packets").mkdir()
    (pv / "packets" / "index.json").write_text(json.dumps(index))
    (r / "clone" / "trace").mkdir()
    (r / "clone" / "trace" / "screens.md").write_text("\n".join(screens_md) + "\n")
    (r / "app" / "screens").mkdir(parents=True)
    git(r, "init", "-q")
    git(r, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "init")
    monkeypatch.setattr(holds, "past_finish", lambda root, transcript="": None)
    return r


def test_briefs_list_every_screen_frame_once_with_absolute_paths_and_own_files(proj, capsys):
    # 0.51: the shell unit (build-shell) runs first and the screen units are claimed only once its stop has passed
    # the seed and privacy checks; record that so this run prints the screen units' claims
    holds.update(proj, "shell_unit", lambda _: {"ends": ["green"]})
    assert fanout.main([str(proj)]) == 0
    out = capsys.readouterr().out
    groups = json.loads((proj / "clone" / "private" / "fanout" / "groups.json").read_text())
    assert 2 <= len(groups) <= 4 and sorted(t for g in groups.values() for t in g) == [f"T{t:02d}" for t in
                                                                                        range(1, N + 1)]
    assert all(any(t in ("T01", "T02") for t in g) for g in groups.values()) or len(groups) > 2
    listed = []
    for g in groups:
        b = (proj / "clone" / "private" / "fanout" / f"build-{g}.md").read_text()
        assert f"You own exactly app/screens/{g}.js" in b and f"commit_units.sh build-{g} {proj.resolve()}/app/screens/{g}.js" in b
        assert "${" not in b and "$V" not in b  # agents can't expand plugin variables
        listed += [ln.strip()[2:] for ln in b.splitlines() if ln.startswith("  - ")]
    assert len(listed) == len(set(listed)) == 4 * N and all(Path(p).is_absolute() and Path(p).is_file()
                                                            for p in listed)
    assert f"--claim build-g1 {proj.resolve()}/app/screens/g1.js" in out and "subagent_type bench-clone:builder" in out
    assert "run_in_background: true" in out


def test_fix_units_own_the_build_units_files(proj, capsys):
    fanout.main([str(proj)])
    g1 = json.loads((proj / "clone" / "private" / "fanout" / "groups.json").read_text())
    assert fanout.main([str(proj), "--fix", "--groups", "4"]) == 0
    assert json.loads((proj / "clone" / "private" / "fanout" / "groups.json").read_text()) == g1  # fixed at first run
    b = (proj / "clone" / "private" / "fanout" / "fix-g1.md").read_text()
    assert "diffs_*.md" in b and "sweep_controls.py" in b and f"commit_units.sh fix-g1 {proj.resolve()}/app/screens/g1.js" in b
    assert "Do not edit the diffs files" in b


def test_main_thread_screen_write_waits_for_the_fan_out_and_a_builder_may_write(proj):
    tgt = str(proj / "app" / "screens" / "all.js")
    holds.update(proj, "open:survey", lambda _: "t")
    why = look_guard.tool_refusal("Write", {"file_path": tgt}, str(proj), proj)
    assert why and "before the fan-out" in why and "fanout.py" in why
    assert look_guard.tool_refusal("Write", {"file_path": tgt}, str(proj), proj, subagent=True) is None
    assert look_guard.tool_refusal("Write", {"file_path": str(proj / "app" / "app.css")}, str(proj), proj) is None
    assert look_guard.bash_refusal(f"cat > {tgt} <<'X'\nx\nX", str(proj), proj)  # a heredoc meets the same hold
    fanout.main([str(proj)])
    assert look_guard.tool_refusal("Write", {"file_path": tgt}, str(proj), proj)  # groups.json alone is no fan-out
    git(proj, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "unit:build-g1 x")
    assert look_guard.tool_refusal("Write", {"file_path": tgt}, str(proj), proj) is None


def test_the_fan_out_hold_is_bounded(proj, monkeypatch):
    holds.update(proj, "open:survey", lambda _: "t")
    monkeypatch.setattr(opening, "ESCAPE_GAP_S", 0)
    tgt = {"file_path": str(proj / "app" / "screens" / "all.js")}
    hits = [look_guard.tool_refusal("Write", tgt, str(proj), proj) for _ in range(opening.ESCAPE + 2)]
    assert all(hits[:opening.ESCAPE]) and hits[-1] is None


def test_a_claimed_file_is_the_units_until_it_commits(proj):
    fanout.main([str(proj)])
    holds.update(proj, "open:survey", lambda _: "t")
    claims = Path(git(proj, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    claims.mkdir(parents=True)
    (claims / "build-g1").write_text(f"{int(time.time())}\napp/screens/g1.js\napp/screens/g1.css\n")
    tgt = {"file_path": str(proj / "app" / "screens" / "g1.js")}
    why = look_guard.tool_refusal("Edit", tgt, str(proj), proj)
    assert why and "builder unit build-g1 owns" in why
    assert look_guard.tool_refusal("Edit", tgt, str(proj), proj, subagent=True) is None
    assert any("still running (build-g1)" in g for g in build_hold.parallel_gaps(proj))
    (claims / "build-g1").rename(claims / ".released-build-g1")
    assert look_guard.tool_refusal("Edit", tgt, str(proj), proj) is None
    assert not any("still running" in g for g in build_hold.parallel_gaps(proj))


def test_done_waits_for_every_screen_frame_read_by_anyone(proj):
    fanout.main([str(proj)])
    frames = sorted({f for fs in fanout.frames_of(proj).values() for f in fs})
    assert len(frames) == 4 * N  # the transition frame is no screen's
    assert build_hold.unread_frames(proj) == (4 * N, 4 * N)
    for f in frames[:-1]:  # the look log counts the main thread's and every subagent's Reads
        look_guard.log_read(proj, str(proj / f), str(proj))
    assert build_hold.unread_frames(proj) == (1, 4 * N)
    assert any("1 of 24 recorded screen frames were never Read" in g for g in build_hold.parallel_gaps(proj))
    look_guard.log_read(proj, str(proj / frames[-1]), str(proj))
    assert [g for g in build_hold.parallel_gaps(proj) if "never fanned out" not in g] == []


def test_a_solo_build_that_never_fanned_out_is_not_done(proj):
    assert any("never fanned out" in g for g in build_hold.parallel_gaps(proj))


def test_tasks_mode_writes_one_verifier_brief_with_absolute_script_paths(proj, capsys):
    assert fanout.main([str(proj), "--tasks"]) == 0
    b = (proj / "clone" / "private" / "fanout" / "verify-tasks.md").read_text()
    assert str(fanout.V / "walk_golden.py") in b and str(fanout.V / "check_tasks.py") in b and "--port 9131" in b
    assert "Never edit app code" in b and "${" not in b
    assert "subagent_type bench-clone:validator" in capsys.readouterr().out


def test_types_of_one_page_are_built_by_one_unit(proj):
    """The router serves a path from the first file that registers it, so two units writing
    the same page would leave one unit's work unreachable."""
    md = proj / "clone" / "trace" / "screens.md"
    md.write_text(md.read_text().replace("/pb ", "/pa ").replace("/pe ", "/rec/R7/tab ")
                  .replace("/pf ", "/rec/:id/tab "))
    fanout.main([str(proj), "--groups", "4"])
    groups = json.loads((proj / "clone" / "private" / "fanout" / "groups.json").read_text()).values()
    together = lambda a, b: any(a in g and b in g for g in groups)  # noqa: E731
    assert together("T01", "T02") and together("T05", "T06") and len(list(groups)) <= 4


@pytest.mark.parametrize("a, b, one", [("/rec/R7/tab", "/rec/:id/tab", True), ("/orders/new", "/orders/:id", True),
                                       ("/orders", "/orders/:id", False), ("/orders/:id", "/orders/:id/fax", False),
                                       ("/pa/list", "/pa/queue", False)])
def test_only_routes_one_path_can_match_share_a_page(a, b, one):
    """The template router matches a whole path (^...$), so types join only when one path could serve both routes;
    a shared first segment alone never packs a whole app into one unit."""
    assert fanout.same_page(a, b) is one



def test_fix_units_skip_a_group_whose_builder_is_still_running(proj, capsys):
    """A fix unit's claim would be refused while its build unit is live, so --fix starts only
    the groups whose builders have reported."""
    fanout.main([str(proj)])
    claims = Path(git(proj, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    claims.mkdir(parents=True)
    (claims / "build-g1").write_text(f"{int(time.time())}\napp/screens/g1.js\n")
    capsys.readouterr()
    assert fanout.main([str(proj), "--fix"]) == 0
    out = capsys.readouterr().out
    assert "fix-g1: skipped" in out and "--claim fix-g1" not in out and "--claim fix-g2" in out


def test_a_second_fix_run_never_restarts_a_fix_unit_still_running(proj, capsys):
    """The --fix rerun after a late builder reports must not spawn fix-g2 again."""
    fanout.main([str(proj)])
    claims = Path(git(proj, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    claims.mkdir(parents=True)
    (claims / "fix-g2").write_text(f"{int(time.time())}\napp/screens/g2.js\n")
    capsys.readouterr()
    assert fanout.main([str(proj), "--fix"]) == 0
    out = capsys.readouterr().out
    assert "fix-g2: skipped, fix-g2 is still running" in out and "--claim fix-g2" not in out and "--claim fix-g1" in out


def test_a_screen_write_while_builders_run_uncommitted_never_asks_to_spawn_them_again(proj):
    """With builders spawned and claimed but not yet committed, the fan-out text never tells the lead to run
    fanout.py and spawn builders again."""
    fanout.main([str(proj)])
    holds.update(proj, "open:survey", lambda _: "t")
    claims = Path(git(proj, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    claims.mkdir(parents=True)
    (claims / "build-g1").write_text(f"{int(time.time())}\napp/screens/g1.js\n")
    why = look_guard.tool_refusal("Write", {"file_path": str(proj / "app" / "screens" / "other.js")}, str(proj), proj)
    assert why and "build-g1 are running" in why and "do not run fanout.py" in why and "<project>" not in why


def test_the_lead_cannot_write_the_verifier_report_itself(proj):
    """The validator DONE gap only checks that the report exists, so the lead may not write the report itself."""
    rep = {"file_path": str(proj / "clone" / "notes" / "reports" / "verify-tasks.md"), "content": "ok"}
    why = look_guard.tool_refusal("Write", rep, str(proj), proj)
    assert why and "validator agent's report" in why and "--tasks" in why
    assert look_guard.tool_refusal("Write", rep, str(proj), proj, subagent=True) is None


def test_build_briefs_wait_for_a_route_per_type_in_screens_md(proj, capsys):
    """Build briefs wait until clone/trace/screens.md has a route per type, so no brief says 'see screens.md' and
    leaves the builders to guess routes; a fix run reuses the groups and is not refused."""
    md = proj / "clone" / "trace" / "screens.md"
    full = md.read_text()
    md.write_text("\n".join(ln for ln in full.splitlines() if not ln.startswith("s001")) + "\n")
    assert fanout.main([str(proj)]) == 2
    out = capsys.readouterr().out
    listed = out.split("type(s)", 1)[1].split(". Write", 1)[0]
    assert "refused" in out and "1 of" in out and "T01" in listed and "T02" not in listed
    assert not (proj / "clone" / "private" / "fanout" / "groups.json").exists()
    md.write_text(full)
    assert fanout.main([str(proj)]) == 0
    assert "see clone/trace/screens.md" not in (proj / "clone" / "private" / "fanout" / "build-g1.md").read_text()
    md.write_text("")
    assert fanout.main([str(proj), "--fix"]) == 0


def test_the_build_brief_checks_the_first_screen_then_codes_every_type_before_the_rest():
    b = fanout.brief(Path("/w"), "build-g1", [], {}, {}, {}, 9121, False)
    assert "FIRST screen at once" in b and "write every other type before you check the rest" in b
    assert "never debug it" in b and "commit_units.sh" in b


@pytest.mark.parametrize("line", ["s001 | `/pa` | screen 1", "s001 | http://127.0.0.1:9012/pa | screen 1",
                                  "s001 | `/pa` (list) | screen 1"])
def test_a_route_in_backticks_or_as_a_url_counts(proj, line):
    """A screens.md route in backticks or written as a URL counts as a route."""
    (proj / "clone" / "trace" / "screens.md").write_text(line + "\n")
    assert fanout.routes_of(proj)["s001"] == "/pa"


def test_the_brief_leaves_a_red_on_the_builders_own_screen_to_the_builder():
    b = fanout.brief(Path("/w"), "build-g1", [], {}, {}, {}, 9121, False)
    assert "A RED on your own screen" in b and "is yours: fix it" in b
