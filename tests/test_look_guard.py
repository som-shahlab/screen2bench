"""Look before write (hooks/look_guard.py, the Read log in post_tool.py, guard.py's Bash path).

Unit tests on a synthetic clone with a typed brief, and fire tests that replay the app writes of three recorded
builds (Write, Edit, Bash) on copies of their end states: before any look each is refused; after the listed images
are read, the same calls pass. Nothing from the recordings is printed: counts only.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
HOOKS = PLUGIN / "hooks"
sys.path.insert(0, str(HOOKS))
import look_guard  # noqa: E402
import opening  # noqa: E402

# BENCH_CLONE_ARCHIVE: a directory of archived builds; these tests read the end states end-pa, end-denials and
# end-dme (each with ws/ and stream.jsonl) and skip when the variable is unset or one is missing.
RUNS = Path(os.environ.get("BENCH_CLONE_ARCHIVE") or "/nonexistent")
RECORDED_BUILDS = {"pa": "end-pa", "denials": "end-denials", "dme": "end-dme"}


def run(name, payload, env):
    p = subprocess.run([sys.executable, str(HOOKS / name)], input=json.dumps(payload), capture_output=True, text=True,
                       env=env, timeout=30)
    return p.returncode, p.stderr


@pytest.fixture
def env(tmp_path):
    return {**{k: v for k, v in os.environ.items() if k not in ("CLAUDE_PLUGIN_ROOT", "CLAUDE_PROJECT_DIR")},
            "HOME": str(tmp_path / "home"), "XDG_CACHE_HOME": str(tmp_path / "cache")}


@pytest.fixture
def root(tmp_path):
    """A clone with 2 type sheets, a workflow type T01 (3 frames, one missing on disk) and a secondary T02."""
    r = tmp_path / "ws"
    priv = r / "clone" / "private"
    (priv / "sheets").mkdir(parents=True)
    (priv / "brief").mkdir()
    (r / "clone" / "frames" / "v1").mkdir(parents=True)
    (r / "app").mkdir()
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    for k in (1, 2):
        (priv / "sheets" / f"types_0{k}.jpg").write_bytes(b"x")
    for f in ("f1", "f2", "f4", "sheet_1", "sheet_2"):   # sheet_N: the recording's timeline sheets
        (r / "clone" / "frames" / "v1" / f"{f}.jpg").write_bytes(b"x")
    (priv / "brief.md").write_text("- T01 · workflow · 1 screen(s) s001 · a\n- T02 · secondary · 1 screen(s) s002 · b\n")
    (priv / "brief" / "T01.md").write_text("# T01\n### s001 · workflow · T01 · /x/tile_01.jpg · key frames v1/f1, "
                                           "v1/f2\n")
    (priv / "brief" / "T02.md").write_text("### s002 · secondary · T02 · no frame · key frames v1/f3, v1/f4\n")
    (r / "app" / "app.js").write_text("// T01\n")
    (r / "clone" / "trace").mkdir()   # a task waits for a screens.md that lists every type; listed here
    (r / "clone" / "trace" / "screens.md").write_text("s001 | /x | a\ns002 | /y | b\n")
    (r / "clone" / ".hooks").mkdir()   # the first-write guides already delivered (test_session_sim.py covers them)
    (r / "clone" / ".hooks" / "holds.json").write_text(json.dumps({"guide:fidelity": 1, "guide:tasks": 1,
                                                                         "open:shell": "build-shell done"}))
    return r


def read(root, rel, env, cwd=None, event="PostToolUse"):
    return run("post_tool.py", {"hook_event_name": event, "tool_name": "Read", "cwd": str(cwd or root),
                                "tool_input": {"file_path": rel}, "agent_id": "a1"}, env)


def write(root, env, tool="Write", path="app/new.js", **ti):
    ti = {"file_path": str(root / path), **({"content": "x"} if tool == "Write" else {}), **ti}
    return run("look_guard.py", {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(root),
                                 "tool_input": ti}, env)


def bash(root, env, cmd):
    return run("guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(root),
                            "tool_input": {"command": cmd}}, env)


GATE = ["clone/frames/v1/sheet_1.jpg", "clone/frames/v1/sheet_2.jpg",   # the whole recording first
        "clone/private/sheets/types_01.jpg", "clone/private/sheets/types_02.jpg",   # then the type sheets,
        "clone/frames/v1/f1.jpg"]   # then ONE full-size frame per workflow type (sheet cells are too small
# for labels); the rest are read per type when it is written, which keeps the gate's image count small


SURVEY = list(GATE)   # the survey is the sheets and one frame per workflow type; key frames come in the first pass
KEYS = ["clone/frames/v1/f2.jpg", "clone/frames/v1/f4.jpg"]


def survey(root, env):  # the survey, then every key frame (what the first pass reads too)
    for k, g in enumerate(SURVEY + KEYS):
        assert read(root, g if k else str(root / g), env)[0] == 0        # relative and absolute paths log alike


@pytest.mark.parametrize("tool,ti", [
    ("Write", {}), ("Edit", {"old_string": "a", "new_string": "b", "path": "app/app.js"}),
    ("MultiEdit", {"edits": [{"old_string": "a", "new_string": "b"}], "path": "app/app.js"}),
])
def test_an_app_write_waits_for_the_survey_then_passes_and_the_look_list_is_logged(root, env, tool, ti):
    """An app write is refused until every sheet, type sheet, workflow frame and key
    frame is read; then it passes, and the hold stays open for good."""
    path = ti.pop("path", "app/new.js")
    code, err = write(root, env, tool, path, **ti)
    assert code == 2 and "before the recordings are surveyed" in err and f"{len(SURVEY)} of {len(SURVEY)}" in err
    assert [str(p.relative_to(root)) for p in opening.survey_paths(root)] == SURVEY
    survey(root, env)
    assert look_guard.unread(root, opening.survey_paths(root)) == []
    assert json.loads((root / "clone" / ".hooks" / "looked.json").read_text()) == sorted(SURVEY + KEYS)
    assert write(root, env, tool, path, **ti) == (0, "")
    (root / "clone" / "frames" / "v1" / "sheet_3.jpg").write_bytes(b"x")   # a sheet added later never closes it
    assert write(root, env, tool, path, **ti) == (0, "")


def test_parallel_refusals_count_once_and_the_hold_escapes_after_its_cap(root, env, monkeypatch):
    """One message of parallel writes spends one refusal; the hold opens for good past ESCAPE."""
    for _ in range(5):
        assert write(root, env)[0] == 2
    assert opening.holds.get(root, "refusal:survey")["n"] == 1
    clock = [__import__("time").time()]
    monkeypatch.setattr(opening, "_now", lambda: clock[0])
    for k in range(opening.ESCAPE + 1):
        clock[0] += opening.ESCAPE_GAP_S + 1
        why = opening.survey_refusal(root)
        assert (why is None) is (k == opening.ESCAPE - 1), (k, why)
        if why is None:
            break
    assert opening.holds.get(root, "open:survey") and write(root, env) == (0, "")


def test_reads_resolve_from_cwd_count_on_failure_and_ignore_other_files(root, env):
    read(root, "../frames/v1/f1.jpg", env, cwd=root / "clone" / "private")
    read(root, "clone/private/sheets/types_01.jpg", env, event="PostToolUseFailure")
    read(root, "app/app.js", env)
    read(root, "clone/private/brief.md", env)
    assert look_guard.looked(root) == {"clone/frames/v1/f1.jpg", "clone/private/sheets/types_01.jpg"}


@pytest.mark.parametrize("cmd,writes_app", [
    ("cat > app/x.js <<'EOF'\nconst a = 1;\nEOF", True),
    ("cd app && cat > x.js <<EOF\nhi\nEOF", True),
    ("printf 'x' | tee -a app/x.css", True),
    ("sed -i '' 's/a/b/' app/app.js", True),
    ("cp server.py app/s.js", True),
    ("python3 - <<'EOF'\nopen('app/x.js', 'w').write('x')\nEOF", True),
    ("python3 -c \"from pathlib import Path; Path('app/x.js').write_text('x')\"", True),
    ("node -e \"require('fs').writeFileSync('app/x.js', 'x')\"", True),
    ("cat app/app.js | grep T01 > /tmp/out.txt", False),
    ("sed -n 1,5p app/app.js", False),
    ("git add app/app.js clone/tasks && git status", False),
    ("cat > clone/tasks/t1.json <<'EOF'\n{}\nEOF", False),
    ("python3 server.py 13600 > clone/private/server.log 2>&1", False),
])
def test_bash_writes_into_app_wait_for_the_survey(root, env, cmd, writes_app):
    """_targets (post_tool's marker log reads it) finds the app writes; each waits for the survey."""
    assert any(look_guard.in_app(root, p) for p in look_guard._targets(cmd, str(root))[0]) is writes_app
    code, err = bash(root, env, cmd)
    assert (code == 2 and "surveyed" in err) if writes_app else code == 0, err
    survey(root, env)
    code, err = bash(root, env, cmd)
    assert code == 0, err


@pytest.mark.parametrize("cmd", [
    "cp clone/frames/v1/f1.jpg app/bg.jpg",
    "mkdir -p app/img && cp clone/private/tiles/tile_01.jpg app/img/",
    "sips -c 200 300 clone/private/sheets/types_01.jpg --out app/head.png",
    "python3 - <<'EOF'\nimport shutil; shutil.copy('clone/frames/v1/f2.jpg', 'app/a.jpg')\nEOF",
])
def test_a_recorded_image_never_goes_into_app_whatever_was_read(root, env, cmd):
    survey(root, env)
    code, err = bash(root, env, cmd)
    assert code == 2 and "copies a recorded image" in err


@pytest.mark.parametrize("case", ["no-brief", "outside-app", "broken-log", "released", "not-a-clone"])
def test_the_rule_stays_out_of_the_way_and_fails_open(root, env, tmp_path, case):
    path = "app/new.js"
    if case == "no-brief":
        (root / "clone" / "private" / "brief.md").rename(tmp_path / "brief.md")
    elif case == "outside-app":
        path = "clone/tasks/t1.json"
    elif case == "broken-log":
        (root / "clone" / ".hooks" / "looked.json").write_text("{oops")
    elif case == "released":
        (root / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo", "budget_min": 120}))
        (root / "clone" / "private" / "build_start").write_text(f"{__import__('time').time() - (__import__('holds').LATE_FRAC * 120 + 1) * 60:.0f}\n")
    elif case == "not-a-clone":
        (root / "clone" / "config.json").rename(tmp_path / "config.json")
    held = case == "broken-log"   # no read log: the survey holds; past the finish clock nothing holds
    assert write(root, env, path=path)[0] == (2 if held else 0)
    assert bash(root, env, f"cat > {path} <<EOF\nx\nEOF")[0] == (2 if held else 0)


def test_a_hook_error_allows_the_write(root, env, monkeypatch):
    import io
    monkeypatch.setattr(look_guard, "tool_refusal", lambda *a: 1 / 0)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_name": "Write", "cwd": str(root),
                                                              "tool_input": {"file_path": str(root / "app/x.js")}})))
    assert look_guard.main() == 0


def test_hooks_json_wires_the_look_guard_and_the_read_log():
    h = json.loads((HOOKS / "hooks.json").read_text())["hooks"]
    pre = {e["matcher"]: e["hooks"][0]["command"] for e in h["PreToolUse"]}
    assert "look_guard.py" in pre["Write|Edit|MultiEdit|NotebookEdit"]
    assert all("Read" in e["matcher"].split("|") for ev in ("PostToolUse", "PostToolUseFailure") for e in h[ev])


# ---------------------------------------------------------------- fire: recorded builds' own app writes, replayed
@pytest.fixture(scope="module")
def recorded_builds(tmp_path_factory):
    if not all((RUNS / d / "stream.jsonl").is_file() for d in RECORDED_BUILDS.values()):
        pytest.skip("BENCH_CLONE_ARCHIVE not set or the archived end states are missing")
    base = tmp_path_factory.mktemp("recordedlook")
    out = {}
    for k, d in RECORDED_BUILDS.items():
        subprocess.run(["cp", "-R", str(RUNS / d / "ws"), str(base / k)], check=True)
        out[k] = base / k
    return out


def app_writes(name, copy):
    """The build's Write/Edit calls into app/ and its Bash calls that write there, paths moved onto the copy."""
    orig = str(RUNS / RECORDED_BUILDS[name] / "ws")
    out = []
    for line in open(RUNS / RECORDED_BUILDS[name] / "stream.jsonl", errors="replace"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") != "assistant":
            continue
        for c in (e.get("message") or {}).get("content") or []:
            if not (isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") in ("Write", "Edit", "Bash")):
                continue
            ti = json.loads(json.dumps(c.get("input") or {}).replace(orig, str(copy)))
            if c["name"] == "Bash":
                if any(look_guard.in_app(copy, p) for p in look_guard._targets(ti.get("command") or "", str(copy))[0]):
                    out.append(("Bash", ti))
            elif look_guard.in_app(copy, Path(ti.get("file_path") or "/")):
                out.append((c["name"], ti))
    return out


@pytest.mark.parametrize("name", ["pa", "denials", "dme"])
def test_fire_every_recorded_app_write_waits_for_the_survey_then_passes(recorded_builds, env, name):
    copy = recorded_builds[name]
    calls = app_writes(name, copy)
    assert len(calls) >= 3, len(calls)
    hd = copy / "clone" / ".hooks"
    if (hd / "looked.json").is_file():
        (hd / "looked.json").rename(copy / "clone" / "private" / "looked-before.json")   # never deleted

    def fire(tool, ti):
        if tool == "Bash":
            return run("guard.py", {"tool_name": "Bash", "cwd": str(copy), "tool_input": ti}, env)
        return run("look_guard.py", {"tool_name": tool, "cwd": str(copy), "tool_input": ti}, env)

    need = [str(p) for p in opening.survey_paths(copy)]
    assert len(need) >= 7                                          # the survey list on a real build
    before = [fire(t, ti) for t, ti in calls]
    # every one is refused: for the survey, or first by another guard rule (guard.check runs before the look)
    assert all(code == 2 and ("surveyed" in err or "bench-clone guard: blocked" in err) for code, err in before), \
        sum(c == 2 for c, _ in before)
    assert sum("surveyed" in err for _, err in before) >= len(before) // 2
    for p in need:
        run("post_tool.py", {"hook_event_name": "PostToolUse", "tool_name": "Read", "cwd": str(copy),
                             "tool_input": {"file_path": p}}, env)
    after = [err for code, err in (fire(t, ti) for t, ti in calls) if code == 2]
    assert not [e for e in after if "surveyed" in e or "recorded image" in e], len(after)


@pytest.mark.parametrize("cmd, want", [
    ('python3 -c "import json; d = json.load(open(\'a.json\')); print(len(d) >= 0, \'>\', d)"', []),
    ("python3 -c 'print(1 > 0)' > out.txt", ["out.txt"]),
    ("echo a >> app/a.js 2>&1", ["app/a.js"]),
    ("ls &> log.txt", ["log.txt"]),
    ("echo a >| app/b.js", ["app/b.js"]),
    ("cmd 2>&1 | tee x.txt", []),
    ("echo 'unbalanced > app/c.js", ["app/c.js"]),
    # a command substitution inside quotes runs its redirect: the plain pattern's targets count too (fail closed)
    ('echo "$(cat > app/x.js)"', ["app/x.js"]),
    ("echo \"`date > app/y.js`\"", ["app/y.js"]),
])
def test_redirect_targets_are_read_past_quotes(cmd, want):
    assert look_guard.redirects(cmd) == want
