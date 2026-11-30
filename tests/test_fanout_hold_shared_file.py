"""The fan-out hold reads screen code wherever the main thread writes it, not only under app/screens (a whole UI can
go into app/app.js without bench.screen calls, then through Bash writes)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(BC / "hooks"))
sys.path.insert(0, str(BC / "skills" / "clone-from-videos" / "scripts"))
sys.path.insert(0, str(BC / "skills" / "validate-benchmark" / "scripts"))
import holds  # noqa: E402
import look_guard  # noqa: E402
import opening  # noqa: E402

N = 4
OWN = {t: [f"type{t} heading {k}" for k in range(5)] for t in range(1, N + 1)}  # each type's own recorded strings
NAV = "every type nav"  # a string every brief quotes (a nav label shared by all types)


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
    lines = []
    for t in range(1, N + 1):
        typ = f"T{t:02d}"
        lines.append(f"- {typ} · workflow · 1 screen(s) · x")
        quoted = " ".join(f"'{s}'" for s in OWN[t] + [NAV])
        (pv / "brief" / f"{typ}.md").write_text(f"# {typ}: one screen type\n\nstrings: {quoted}\n")
    (pv / "brief.md").write_text("\n".join(lines) + "\n")
    (r / "app" / "screens").mkdir(parents=True)
    (r / "app" / "app.js").write_text("// shell\nconst routes = {};\n")
    git(r, "init", "-q")
    git(r, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "init")
    monkeypatch.setattr(holds, "past_finish", lambda root, transcript="": None)
    holds.update(r, "open:survey", lambda _: "t")
    return r


def ui(*types, per=3):
    return "\n".join(f"h('{s}');" for t in types for s in OWN[t][:per])


def test_shared_file_with_two_types_of_screen_code_waits_for_the_fan_out(proj):
    app = str(proj / "app" / "app.js")
    why = look_guard.tool_refusal("Write", {"file_path": app, "content": ui(1, 2)}, str(proj), proj)
    assert why and "app/app.js" in why and "T01, T02" in why and "fanout.py" in why
    assert "Write the shell" not in why  # the reason must not order the write it just refused
    assert "never edit app/app.js" in why and "delete that type's code" in why  # builders never edit it
    assert look_guard.tool_refusal("Edit", {"file_path": app, "old_string": "const routes = {};", "new_string": ui(1, 2)},
                                   str(proj), proj)


def test_one_type_nav_labels_and_shell_code_stay_open(proj):
    app = str(proj / "app" / "app.js")
    nav = "\n".join(f"nav('{NAV}', '{OWN[t][0]}');" for t in range(1, N + 1))  # one string per type: a nav, no screen
    for body in (ui(1), nav, "function render() { return route(); }"):
        assert look_guard.tool_refusal("Write", {"file_path": app, "content": body}, str(proj), proj) is None
    assert look_guard.tool_refusal("Write", {"file_path": app, "content": ui(1, 2)}, str(proj), proj,
                                   subagent=True) is None  # a builder may


def test_state_on_disk_counts_so_bash_writes_meet_the_same_hold(proj):
    (proj / "app" / "app.js").write_text(ui(1, 2))  # written earlier, e.g. through a python one-liner
    # a style file shows no type, so it is not the screen work
    assert look_guard.bash_refusal(f"cat >> {proj / 'app' / 'app.css'} <<'X'\n.a{{}}\nX", str(proj), proj) is None
    assert look_guard.bash_refusal(f"sed -i '' 's/a/b/' {proj / 'app' / 'app.js'}", str(proj), proj)


def test_reading_screen_files_and_writing_the_server_is_no_screen_write(proj):
    (proj / "app" / "screens" / "a.js").write_text("x\n")
    cmd = f"wc -l {proj / 'app' / 'screens'}/* ; cat > {proj / 'server.py'} <<'EOF'\nprint(1)\nEOF"
    assert look_guard.bash_refusal(cmd, str(proj), proj) is None


def test_after_the_fan_out_the_shared_file_is_open_again(proj):
    (proj / "clone" / "private" / "fanout").mkdir(parents=True)
    (proj / "clone" / "private" / "fanout" / "groups.json").write_text("{}")
    git(proj, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "unit:build-g1 x")
    app = str(proj / "app" / "app.js")
    assert look_guard.tool_refusal("Write", {"file_path": app, "content": ui(1, 2)}, str(proj), proj) is None


def test_shared_types_counts_own_strings_and_markers_only(proj):
    assert opening.shared_types(proj, ui(1, 2)) == {"T01", "T02"}
    assert opening.shared_types(proj, ui(1, per=2)) == set()  # under SHARED_TYPE_MIN own strings
    assert opening.shared_types(proj, f"'{NAV}'") == set()     # a string every type quotes is nobody's
    assert opening.shared_types(proj, "// T03\nx") == set()  # a bare marker, as a nav route tag, is no screen
    assert opening.shared_types(proj, f"// T03\nh('{OWN[3][0]}');") == set()  # marker plus one: a tagged nav route
    assert opening.shared_types(proj, f"// T03\n{ui(3, per=2)}") == {"T03"}  # marker plus two own strings


def test_the_resulting_file_is_judged_not_disk_plus_body(proj):
    """A Write replaces the file, an Edit applies its replacement; refuse only when the result shows >1
    type in shared code AND the target itself shows one of them."""
    app, css = proj / "app" / "app.js", proj / "app" / "app.css"
    app.write_text(ui(1, 2))
    # rewriting app.js down to shell code removes the screens: allowed
    assert look_guard.tool_refusal("Write", {"file_path": str(app), "content": "route();"}, str(proj), proj) is None
    # an Edit that cuts T02's strings out leaves one type: allowed
    assert look_guard.tool_refusal("Edit", {"file_path": str(app), "old_string": ui(2), "new_string": ""},
                                   str(proj), proj) is None
    # a style file that shows no type is not the screen work, even with two types in app.js
    assert look_guard.tool_refusal("Write", {"file_path": str(css), "content": ".a{}"}, str(proj), proj) is None
    # but adding a third type's screen to app.js is
    assert look_guard.tool_refusal("Edit", {"file_path": str(app), "old_string": ui(1), "new_string": ui(1, 3)},
                                   str(proj), proj)


# ---------------------------------------------------------------- items 2-3: progress-keyed holds, close-out in the cap

from test_build_hold import CONT, root, stop, _spend  # noqa: E402,F401
import build_hold  # noqa: E402
import stop_nudge  # noqa: E402

CLOSE = "would end the run with no State: DONE line"


def test_the_close_out_takes_the_last_block_claude_code_honours(root):
    """Claude Code overrides a stop once its Stop hook has blocked CAP (30) times in a row, and with no
    resume left that stop ends the run; the close-out must be block CAP-1 at the latest, whatever held before it."""
    seg = holds.segment(root)
    for _ in range(build_hold.CONT_SEG_CAP - 3):
        holds.bump(root, f"{stop_nudge.STOP_BLOCKS}:{seg}")   # 27 blocks given by any hold in this segment
    assert stop(root)                                          # block 28: still the ordinary hold
    close = stop(root)                                         # block 29 = CAP-1: the close-out
    assert CLOSE in close, close
    # past the reserved block the close-out is said again while DONE is missing, never the
    # rotate text ("this is build time"): this count can run ahead of the CLI's, so any later block may be the last
    assert CLOSE in stop(root)


def test_the_close_out_names_the_time_and_money_left(root):
    _spend(root, 2.07, 78, resumes=5)   # $2.07 of $9 at minute 78 of 100, last resume
    close = build_hold.closeout_stop(root, {})
    assert CLOSE in close and "22 min" in close and "$6.93" in close and "early end" in close, close


def test_uncommitted_progress_resets_the_held_stop_count(root):
    """Editing app.js between holds without a commit is progress: it resets the held stop count, so holds on one HEAD
    do not run out within minutes."""
    stop(root)                                                 # the scoreboard
    assert all(CONT in stop(root) for _ in range(build_hold.CONT_CAP))
    (root / "app").mkdir(exist_ok=True)
    (root / "app" / "app.js").write_text("// more work\n")   # progress, not committed
    assert CONT in stop(root)


def test_status_text_alone_makes_no_progress(root):
    stop(root)
    for _ in range(build_hold.CONT_CAP):
        stop(root)
    assert CONT not in stop(root)                              # no change: the count ran out (then the close-out)


def test_hook_launcher_and_status_files_are_no_progress(root):
    """A `git add -A` can track holds.json and .budget.json, which change at every stop; STATUS.md text is a status."""
    commit_all = __import__("test_build_hold").commit
    (root / ".budget.json").write_text("{}")
    commit_all(root)
    stop(root)
    for i in range(build_hold.CONT_CAP):
        (root / ".budget.json").write_text("{\"n\": %d}" % i)
        (root / "STATUS.md").write_text(f"# Status\nState: BUILDING {i}\n")
        stop(root)
    assert CONT not in stop(root)


# ---------------------------------------------------------------- hold edge cases: decoding, CLI cap, reserved block

def test_a_non_utf8_byte_in_uncommitted_work_keeps_the_holds(root):
    """A non-UTF-8 byte in the raw diff text must not break the decode and disable every continue hold."""
    commit_all = __import__("test_build_hold").commit
    (root / "blob.bin").write_bytes(b"a\n")
    commit_all(root)
    (root / "blob.bin").write_bytes(b"\xff\xfe bad \x80\n")
    stop(root)
    assert all(CONT in stop(root) for _ in range(build_hold.CONT_CAP))


def test_the_close_out_follows_the_cli_cap_from_the_environment(root, monkeypatch):
    """Claude Code's default cap is 8; a launch without the env setting is overridden at block 8."""
    monkeypatch.delenv("CLAUDE_CODE_STOP_HOOK_BLOCK_CAP")
    assert build_hold.block_cap() == 8
    out = [stop(root) for _ in range(8)]
    assert CLOSE in out[6] and not any(CLOSE in x for x in out[:6]), [x[:40] for x in out]


def test_real_holds_drive_the_count_to_the_reserved_block(root):
    """Coverage gap: the close-out comes from real holds (scoreboard + continue holds over commits), as block 29."""
    commit_all = __import__("test_build_hold").commit
    out = []
    for i in range(32):
        (root / "app").mkdir(exist_ok=True)
        (root / "app" / "app.js").write_text(f"// step {i}\n")   # progress every stop
        out.append(stop(root))
    assert CLOSE in out[28] and not any(CLOSE in x for x in out[:28]), [i for i, x in enumerate(out) if CLOSE in x]


def test_the_reserved_block_repeats_a_close_out_given_earlier(root):
    """A close-out said earlier in the segment, DONE still missing: block 29 says it again, not ''."""
    seg = holds.segment(root)
    assert CLOSE in build_hold.closeout_stop(root, {})   # said earlier (e.g. the holds ran out)
    for _ in range(build_hold.CONT_SEG_CAP - 3):
        holds.bump(root, f"{stop_nudge.STOP_BLOCKS}:{seg}")
    stop(root)
    assert CLOSE in stop(root)


def test_the_dev_server_log_is_no_progress(root):
    commit_all = __import__("test_build_hold").commit
    (root / "clone" / ".server.log").write_text("start\n")
    commit_all(root)
    stop(root)
    for i in range(build_hold.CONT_CAP):
        (root / "clone" / ".server.log").write_text("start\n" + "line\n" * (i + 1))
        stop(root)
    assert CONT not in stop(root)


@pytest.mark.parametrize("raw,cap", [("30", 30), ("", 8), ("0", build_hold.CONT_SEG_CAP), ("-3", 8), ("x", 8)])
def test_block_cap_from_the_environment(monkeypatch, raw, cap):
    monkeypatch.setenv("CLAUDE_CODE_STOP_HOOK_BLOCK_CAP", raw)
    assert build_hold.block_cap() == cap


# ---------------------------------------------------------------- holds while background agents run

# the Stop input's shape (CLI 2.1.325), not the stream event's
AGENT_BG = [{"id": "a1", "type": "subagent", "status": "running", "description": "u", "agent_type": "bench-clone:builder"}]


def _stop_bg(r, bg):
    return stop_nudge.solo_stop(r, {"transcript_path": "", "background_tasks": bg})


def test_no_close_out_while_builders_run(root):
    """A recorded build made no main-thread write for a long stretch while its builders ran; the 11th stop on one key
    fell through to the close-out at minute ~12 of a build that reached DONE at minute 94."""
    out = [_stop_bg(root, AGENT_BG) for _ in range(40)]
    assert not any(CLOSE in x for x in out)
    # the builder-phase stops bump no cont count, so once the builders end the held stops
    # on this state start fresh (CONT_CAP of them) and the close-out comes after them, not at the 3rd stop
    after = [_stop_bg(root, []) for _ in range(build_hold.CONT_CAP + 2)]
    assert CONT in after[0] and not any(CLOSE in x for x in after[:build_hold.CONT_CAP - 2])
    assert any(CLOSE in x for x in after)


def test_a_live_build_claim_counts_only_when_the_input_lists_no_tasks(root, monkeypatch):
    """With background_tasks in the Stop input it is the answer (a dead builder's claim must not hold the
    close-out off); without the key, a live build claim counts."""
    import time
    claims = Path(subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root,
                                 capture_output=True, text=True).stdout.strip()) / "bench-units" / "claims"
    claims.mkdir(parents=True)
    (claims / "build-g1").write_text(f"{time.time()}\napp/screens/a.js\n")
    assert build_hold.builders_running(root, {}) is True
    # a claim not renewed for 10 minutes (a builder that died) no longer counts without the key
    (claims / "build-g1").write_text(f"{time.time() - build_hold.CLAIM_RECENT_S - 5}\napp/screens/a.js\n")
    assert build_hold.builders_running(root, {}) is False
    (claims / "build-g1").write_text(f"{time.time()}\napp/screens/a.js\n")
    assert build_hold.builders_running(root, {"background_tasks": []}) is False
    assert not any(CLOSE in stop(root) for _ in range(40))


@pytest.mark.parametrize("item,running", [
    ({"id": "a", "type": "subagent", "status": "running"}, True),
    ({"id": "a", "type": "teammate", "status": "pending"}, True),
    ({"id": "a", "type": "cloud session", "status": "running"}, True),
    ({"id": "a", "type": "x", "agent_type": "general-purpose", "status": "running"}, True),
    ({"id": "a", "type": "subagent", "status": "completed"}, False),
    ({"id": "a", "type": "shell", "status": "running", "description": "dev server"}, False),
])
def test_agent_task_shapes(root, item, running):
    assert build_hold.builders_running(root, {"background_tasks": [item]}) is running


def test_a_stop_that_goes_through_starts_the_block_count_again(root):
    """The CLI resets its consecutive count when a stop goes through; the hook's count follows it."""
    seg = holds.segment(root)
    outs = [_stop_bg(root, AGENT_BG) for _ in range(15)]
    assert "" in outs                                   # holds ran out on this key: the turn ends
    assert holds.count(root, f"{stop_nudge.STOP_BLOCKS}:{seg}") == 0
    assert holds.count(root, f"cont_seg:{seg}") == 0


def test_a_close_out_the_model_worked_past_comes_again(root):
    """An ignored close-out followed by more work gets another at the stop that would end the run; never more
    than CLOSEOUT_MAX, and never again without work in between."""
    assert CLOSE in build_hold.closeout_stop(root, {})
    assert build_hold.closeout_stop(root, {}) == ""               # no work since: not again
    for i in range(build_hold.CLOSEOUT_MAX + 2):
        (root / "app").mkdir(exist_ok=True)
        (root / "app" / "app.js").write_text(f"// more {i}\n")
        build_hold.closeout_stop(root, {})
    assert holds.count(root, f"{build_hold.CLOSEOUT_KEY}:{holds.segment(root)}") == build_hold.CLOSEOUT_MAX
