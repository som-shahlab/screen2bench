"""Tests for the bench-clone hooks: guard.py, session_context.py, stop_nudge.py, agent_guard.py, hooks.json.

Every hook runs as a subprocess exactly as Claude Code runs it (JSON on stdin, exit code + stdout/stderr out).
Clone projects are temp dirs with clone/config.json; the plugin root for SKILL.md is a fixture (CLAUDE_PLUGIN_ROOT).
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
HOOKS = PLUGIN / "hooks"
RM = "r" + "m"  # keeps this file's own text clear of the guard's patterns

SKILL = """---
name: clone-from-videos
---
# Clone from videos

## Always
1. The recordings are the truth.
2. Done means a passing script log.
3. Never edit goals or evals.
4. Real people's data never leaves the recordings.
5. Up to N agents at once, where N comes from NOW.md: a ceiling, not a target.
6. Never wait in the foreground, and never wait on one job.
7. Fix jobs run only the tests their change touches.
8. Episodes only on a commit whose full check passed.

## Steps
step text that must not appear in the card
"""

NOW = """# zoo clone: now
State: ACTIVE            (ACTIVE | PAUSED | DONE: the hooks read this line)
## Status
step 5 verify · main 1a2b3c4 GREEN clone/evidence/verify-1a2b3c4.log · concurrency 8 · ETA 2 h · $0.12
## Running
- builder b-shell since 10:02, check TaskOutput
## Next
- [x] trace video 1
- [ ] fix the worklist sort
- [ ] audit screen 4
- [ ] rerun sweep_controls
- [ ] write final report
## Open questions for the user
- none
## Decisions
- 10-04 threshold kept
## Lessons
- 10-04 shard the suite
"""


def run_hook(name, payload, env_extra=None, raw=None):
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PLUGIN_ROOT", "CLAUDE_PROJECT_DIR")}
    env.update(env_extra or {})
    p = subprocess.run([sys.executable, str(HOOKS / name)], input=raw if raw is not None else json.dumps(payload),
                       capture_output=True, text=True, env=env, timeout=10)
    return p


@pytest.fixture
def plugin_root(tmp_path):
    root = tmp_path / "plugin"
    (root / "skills" / "clone-from-videos").mkdir(parents=True)
    (root / "skills" / "clone-from-videos" / "SKILL.md").write_text(SKILL)
    return root


@pytest.fixture
def clone(tmp_path):
    root = tmp_path / "zoo-clone"
    (root / "clone").mkdir(parents=True)
    (root / "clone" / "config.json").write_text("{}")
    (root / "clone" / "NOW.md").write_text(NOW)
    return root


@pytest.fixture
def outside(tmp_path):
    d = tmp_path / "workspace"  # same parent as the clone, but no clone/config.json at or above it
    d.mkdir()
    return d


# ---------------------------------------------------------------- guard.py (Bash)

def guard(cmd, cwd, bg=None, tool="Bash"):
    ti = {"command": cmd}
    if bg is not None:
        ti["run_in_background"] = bg
    return run_hook("guard.py", {"tool_name": tool, "cwd": str(cwd), "tool_input": ti}).returncode


# The v0.2 guard rules, copied verbatim from that version's tests; they must stay exactly as they were.
V2_BLOCK = ["pkill -f server.py", "killall python3", "kill $(pgrep -f x)", "pgrep x | xargs kill", RM + " -rf clone/runs",
            "ls; " + RM + " a.txt", "git clean -fd", "git reset --hard HEAD", "git checkout .", "git restore .",
            "find . -name x -delete", "git add -A", "git add .", "git commit -am msg",
            "git commit -m \"$(cat <<'E'\nfix\n\nCo-Authored-By: Claude Opus <noreply@anthropic.com>\nE\n)\"",
            "gh pr create --body 'x 🤖 Generated with [Claude Code](https://claude.com/claude-code)'"]
V2_ALLOW = ["kill 12345", "mv a .trash/", "git add clone/tasks/a.json", "git commit -m 'add screen worklist'",
            "grep -r term .", "cat > f.py <<'EOF2'\nimport os\nos.system('r' 'm x')\n" + RM + " -rf y\nEOF2",
            "python3 run.py --format x", "echo inform"]

# A heredoc fed to an interpreter runs its body, so the body is checked (security-review finding).
INTERP_BLOCK = ["bash <<'EOF'\n" + RM + " -rf y\nEOF", "sh <<EOF\n" + RM + " x\nEOF", "zsh <<EOF\npkill x\nEOF",
                "/bin/bash <<EOF\nkillall node\nEOF", "cat <<'EOF' | bash\n" + RM + " -rf y\nEOF",
                "cat <<EOF | sh\ngit add -A\nEOF",
                "python3 - <<'EOF'\nimport os; os.system(\"cd /x; " + RM + " -rf y\")\nEOF",
                "cat <<EOF >/dev/null; " + RM + " -rf y\nhello\nEOF"]  # the rest of the opening line is a command
INTERP_ALLOW = ["cat > run.sh <<'EOF'\n" + RM + " -rf build\nEOF", "tee notes.md <<EOF\npkill is banned\nEOF",
                "cat > x.sh <<-EOF\n\t" + RM + " y\n\tEOF\necho ok"]

WAIT_BLOCK = ["sleep 60; cat x", "sleep 21", "sleep 1m", "cd a && sleep 30 && tail log",
              "until grep -q done log; do sleep 5; done", "while ! curl -s localhost:3000; do sleep 2; done",
              "while kill -0 123; do sleep 1; done; echo gone",
              "for i in $(seq 40); do grep -q GREEN log && break; sleep 3; done",
              "for i in {1..10}; do test -f x && break; sleep 5; done",
              "while true\ndo\n  for f in a b; do echo $f; done\n  sleep 10\ndone",
              "bash <<'EOF'\nsleep 60\nEOF", "until test -f x; do sleep $N; done",
              'python3 -c "import time; time.sleep(170)"; grep RESULT log',  # a sleep inside an inline script
              "python3 - <<'EOF'\nimport time\ntime.sleep(45)\nEOF", 'node -e "setTimeout(() => 0, 60000)"']
WAIT_ALLOW = ["cat > tools/poller.py <<'PY'\nimport time\ntime.sleep(30)\nPY", "grep -rn 'time.sleep(60)' app/",
              "git commit -m 'drop time.sleep(30)'", 'node -e "setTimeout(() => process.exit(1), 120000); run()"',
              "sleep 2", "sleep 20", "sleep 0.5; cat x", 'python3 -c "import time; time.sleep(0.5)"', "timeout 30 python3 run.py", "echo waiting for the build; sleep 2",
              "cat > poll.sh <<'EOF'\nsleep 60\nuntil grep -q done log; do sleep 5; done\nEOF",
              "python3 - <<'EOF'\ns = s.replace('sleep 60', 'sleep 5')\nEOF",
              "while read l; do echo $l; done < f.txt", "for f in a b c; do wc -l $f; done",
              "until curl -s localhost:3201/health >/dev/null; do sleep 0.2; done; pytest -q",  # sub-second readiness poll
              "for i in 1 2 3; do curl -s x && break; sleep 5; done",  # bounded: 15 s
              "grep -c 'until' notes.md; sleep 1"]


def test_guard_v2_blocks(clone):
    assert [c for c in V2_BLOCK if guard(c, clone) != 2] == []


def test_guard_v2_allows(clone):
    assert [c for c in V2_ALLOW if guard(c, clone) != 0] == []


TRASH_ALLOW = [RM + " -rf .trash/old-screens", RM + " -rf ./.trash/a .trash/b", RM + " -rf .trash/*",
               RM + " .trash/x; ls"]
TRASH_BLOCK = [RM + " -rf clone/private/x", RM + " -rf .trash/../app", RM + " -rf .trash/.*", RM + " -rf app/.trash/x",
               RM + " .trash/a && " + RM + " app/b", RM + " -rf $D/.trash", RM + " -rf .trash/a $(echo app)",
               # xargs and find -exec append paths the rm does not show
               "git ls-files | xargs " + RM + " -f .trash/k", "find . -name '*.js' | xargs -0 " + RM + " .trash/x",
               "find app -type f -exec " + RM + " .trash/x {} +"]


def test_guard_allows_rm_only_of_paths_under_trash(clone):
    """`rm` is allowed inside .trash/, where the guard itself sends files; every other rm stays blocked."""
    assert [c for c in TRASH_ALLOW if guard(c, clone) != 0] == []
    assert [c for c in TRASH_BLOCK if guard(c, clone) != 2] == []


def test_guard_says_nothing_ran_when_it_blocks_a_compound_command(clone):
    """A heredoc batch of screens plus an `rm` in one call is blocked whole, and the block says nothing ran, so the
    agent does not take the screens as written."""
    def why(cmd):
        return run_hook("guard.py", {"tool_name": "Bash", "cwd": str(clone), "tool_input": {"command": cmd}}).stderr
    batch = "cat > app/screens/s002.js <<'EOF'\nbench.screen({})\nEOF\n" + RM + " app/screens/old.js"
    for cmd in (batch, "pkill -f server.py; python3 server.py --port 3101", "git add -A && git commit -m x"):
        assert "Nothing in this command ran" in why(cmd), cmd
    assert "Nothing in this command ran" not in why("pkill -f server.py")  # one command: nothing else to lose


def test_guard_interpreter_heredoc_blocks(clone):
    assert [c for c in INTERP_BLOCK if guard(c, clone) != 2] == []


def test_guard_file_heredoc_allows(clone):
    assert [c for c in INTERP_ALLOW if guard(c, clone) != 0] == []


def test_guard_foreground_wait_blocks(clone):
    """A Monitor call reaches PreToolUse exactly like a Bash call with no `timeout` (the transcript does not hold the
    call yet either). Every wait without `timeout` passes (Monitor, or a Bash call its 2-minute default ends, so a
    Monitor `sleep N; tail` wait is not blocked while the Stop hook says to use Monitor); with a `timeout` every wait
    is blocked."""
    timed = lambda c: run_hook("guard.py", {"tool_name": "Bash", "cwd": str(clone),  # noqa: E731
                                            "tool_input": {"command": c, "timeout": 600000}}).returncode
    assert [c for c in WAIT_BLOCK if timed(c) != 2] == []
    assert [c for c in WAIT_BLOCK if guard(c, clone) != 0] == []


def test_guard_foreground_wait_allows(clone):
    assert [c for c in WAIT_ALLOW if guard(c, clone) != 0] == []


def test_guard_background_waits_allowed(clone):
    assert [c for c in WAIT_BLOCK if guard(c, clone, bg=True) != 0] == []


def test_guard_background_still_checks_other_rules(clone):
    assert guard("pkill x", clone, bg=True) == 2


def test_guard_wait_message_points_to_background_and_building(clone):
    p = run_hook("guard.py", {"tool_name": "Bash", "cwd": str(clone),
                              "tool_input": {"command": "sleep 60", "timeout": 600000}})
    # a long check runs in the background while the agent keeps building; it never waits on it
    assert p.returncode == 2 and "run_in_background" in p.stderr and "keep building" in p.stderr
    assert "Never wait" in p.stderr


LOOP = "until grep -q RESULT clone/evidence/v.log; do sleep 5; done; tail -3 clone/evidence/v.log"


@pytest.mark.parametrize("tool,extra,cmd,code", [
    ("Bash", {"description": "Wait for RESULT"}, LOOP, 0),  # a Monitor call as PreToolUse sees it (probed, 2.1.319)
    ("Monitor", {}, LOOP, 0),
    ("Bash", {"timeout": 600000}, LOOP, 2),                  # a Bash foreground wait of up to 10 min is still blocked
    ("Bash", {"description": "Wait"}, "sleep 60; tail -3 clone/evidence/v.log", 0),   # a Monitor-style wait
    ("Bash", {"timeout": 600000}, "sleep 60", 2),            # a timed bare sleep is still blocked
])
def test_guard_lets_monitor_waits_through(clone, tool, extra, cmd, code):
    p = run_hook("guard.py", {"tool_name": tool, "cwd": str(clone), "tool_input": {"command": cmd, **extra}})
    assert p.returncode == code, p.stderr


def test_guard_monitor_still_checks_other_rules(clone):
    p = run_hook("guard.py", {"tool_name": "Bash", "cwd": str(clone),
                              "tool_input": {"command": "while true; do pkill x; sleep 1; done"}})
    assert p.returncode == 2


def test_guard_nested_cwd(clone):
    sub = clone / "app" / "screens"
    sub.mkdir(parents=True)
    assert guard("pkill x", sub) == 2


def test_guard_outside_project_is_inert(outside):
    assert guard("pkill x", "/tmp") == 0
    assert [c for c in V2_BLOCK + WAIT_BLOCK + INTERP_BLOCK if guard(c, outside) != 0] == []


def test_guard_other_tools_ignored(clone):
    assert guard("pkill x", clone, tool="Write") == 0


def test_guard_fails_open(clone):
    p = run_hook("guard.py", None, raw="not json")
    assert p.returncode == 0 and "error (allowed)" in p.stderr


# Helpers share one checkout: git from a subagent (Claude Code sets agent_id only there) is default-deny, only the
# read-only subcommands pass; the main session keeps git; helpers commit through commit_units.sh.
SUB_GIT_BLOCK = ["git commit -m 'unit screen'", "git add app/screens/a.js", "git -C /p checkout main", "git merge job",
                 "git rebase main", "git reset HEAD a.js", "git worktree add ../w", "git push origin main", "git stash",
                 "git stash list", "git worktree list", "git branch -D x", "git tag v1", "git update-ref HEAD x",
                 "cd clone && git add a.js && git commit -m x", "GIT_DIR=.git git switch -c x", "/usr/bin/git restore a",
                 "for f in a b; do git add $f; done", "bash <<'EOF'\ngit commit -m x\nEOF", "git status\ngit push",
                 # wrapper and option bypasses of a pattern rule
                 "sh -c 'git commit -m x'", 'bash -c "git status"', "eval 'git commit -m x'", "env git commit -m x",
                 "command git commit -m x", "nice -n 19 git push", "taskpolicy -b nice -n 19 git commit -m x",
                 "echo a.js | xargs git add", "find . -name '*.js' -exec git add {} +",
                 "git -c alias.x=commit x -m y", "git -calias.st=commit st", "git --git-dir .git commit -m x",
                 "git --work-tree . --git-dir .git add a.js", "git --git-dir=.git --work-tree=. add a.js",
                 "git commit --no-verify -m x", "git status --no-verify", "git --config-env=alias.x=V x",
                 "echo \"$(git commit -m x)\"", "echo `git add a.js`", "python3 -c 'import os; os.system(\"git commit\")'",
                 "python3 - <<'EOF'\nimport subprocess\nsubprocess.run(['git', 'commit', '-m', 'x'])\nEOF",
                 "git grep -Ovim foo", "echo 'unbalanced git commit",
                 # an unquoted heredoc delimiter: the shell runs $(...) and backticks in the body before python sees it
                 "G=git; python3 - <<EOF\nprint('$($G commit -m x)')\nEOF", "python3 - <<EOF\nx = '`$G add a.js`'\nEOF"]
SUB_GIT_ALLOW = ["git status", "git log --grep commit", "git diff HEAD", "git rev-parse --short HEAD", "git show HEAD",
                 "git ls-files clone", "git grep -n foo", "git blame a.js", "git -C /p --no-pager log -1",
                 "git show --no-textconv HEAD", "git diff --no-ext-diff", "x=$(ls); echo $x", "nice -n 19 git status",
                 "cd clone && git status && git diff --stat", "echo 'run git commit'", "grep -n 'git add' notes.md",
                 "cat .git/HEAD", "python3 /plugin/git_hooks.py check",
                 "bash /plugin/skills/validate-benchmark/scripts/commit_units.sh screen-a app/screens/a.js",
                 "cat > n.md <<'EOF'\ngit commit -m x\nEOF",
                 # a wrapper is looked through to its command: a $ argument of that command is not a command word
                 "timeout 300 python3 $B/check_env.py --route / --base-url http://127.0.0.1:9101 > $W/x.txt 2>&1",
                 "nice -n 19 python3 $S/walk_golden.py --task t1", "env -i A=b python3 $X/run.py",
                 "timeout -s KILL 5m bash $P/skills/validate-benchmark/scripts/ci.sh .", "taskpolicy -b nice -n 19 git status",
                 "timeout --signal KILL 5 git status", "env --unset VAR python3 run.py",
                 # an interpreter's heredoc body is no shell: a JS template or $ line in it is no command word
                 "python3 - <<'EOF'\np = 'app/a.js'\ns = open(p).read().replace('x', '`${row.id}`')\n${tail}\nEOF",
                 "node <<'EOF'\nconst t = `${a}`;\n$('#x').hide();\nEOF"]
# any config from the command line, GIT_* variables, options that write a file or run a configured program, and a
# command word built from $ or a backtick
SUB_GIT_BLOCK_CONFIG = ["env --unset VAR git commit -m x", "timeout --signal KILL 5 git push",
                        "exec -a name git commit -m x", "env --unset VAR $G commit -m x",
                        "env --chdir /x sh -c 'git commit -m x'", "git -c color.ui=never diff", "git -c core.pager=x log", "git -ccore.pager=x log",
                        "git --config-env=core.pager=X log", "GIT_DIR=/x git status", "env GIT_PAGER=sh git log",
                        "env GIT_PAGER=cat git log -1", "export GIT_DIR=/x; git status", "git diff --output=/tmp/x",
                        "git log -p --output /tmp/x", "git log --ext-diff", "git show --textconv HEAD:a",
                        "git --exec-path=/tmp status", "$GIT commit -m x", "${G} status", "`echo git` status",
                        "$(echo git) status", "nice -n 5 $G commit -m x",
                        # $ or git inside a wrapper's own words: `env $X` word-splits into a command
                        "env $X python3 run.py", "timeout $T git commit -m x", "nice -n 19 env A=$(git add a) ls",
                        "timeout 5 $G commit -m x", "env -i git commit -m x", "timeout 300 sh -c 'git commit -m x'"]
MAIN_GIT_ALLOW = ["git commit -m 'unit screen'", "git -C /p checkout main", "sh -c 'git commit -m x'",
                  "env git commit -m x", "git --git-dir .git commit -m x"]


def sub_guard(cmd, cwd, agent_id="a1b2c3"):
    payload = {"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": cmd}}
    if agent_id:
        payload.update(agent_id=agent_id, agent_type="bench-clone:builder")
    return run_hook("guard.py", payload)


def test_guard_blocks_git_beyond_reads_from_a_subagent_only(clone):
    assert [c for c in SUB_GIT_BLOCK if sub_guard(c, clone).returncode != 2] == []
    assert [c for c in MAIN_GIT_ALLOW if sub_guard(c, clone, agent_id=None).returncode != 0] == []
    p = sub_guard("git commit -m 'unit screen'", clone)
    assert len(p.stderr.strip().splitlines()) == 1 and "commit_units.sh" in p.stderr
    assert sub_guard("git commit -m x", clone, agent_id="").returncode == 0  # empty id: the main session


def test_guard_blocks_config_env_and_built_command_words_from_a_subagent(clone):
    assert [c for c in SUB_GIT_BLOCK_CONFIG if sub_guard(c, clone).returncode != 2] == []
    assert sub_guard("git -c core.pager=x log", clone, agent_id=None).returncode == 0


def test_guard_allows_reads_and_commit_units_from_a_subagent(clone):
    assert [c for c in SUB_GIT_ALLOW if sub_guard(c, clone).returncode != 0] == []


def test_guard_subagent_git_rule_is_inert_outside_a_clone(outside):
    assert sub_guard("git commit -m x", outside).returncode == 0


# ---------------------------------------------------------------- session_context.py (SessionStart)

def context(cwd, plugin_root=None, source="compact"):
    env = {"CLAUDE_PLUGIN_ROOT": str(plugin_root)} if plugin_root else {}
    return run_hook("session_context.py", {"hook_event_name": "SessionStart", "source": source, "cwd": str(cwd)}, env)


def card_text(p):
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "SessionStart"
    return out["additionalContext"]


def test_card_has_rules_verbatim_and_now_state(clone, plugin_root):
    text = card_text(context(clone, plugin_root))
    always = SKILL.split("## Always\n")[1].split("\n\n## Steps")[0]
    assert "## Always\n" + always in text
    assert "step text" not in text
    assert "State: ACTIVE" in text
    assert "step 5 verify" in text and "concurrency 8" in text
    assert "- [ ] fix the worklist sort" in text and "- [x] trace video 1" not in text
    assert "builder b-shell" not in text and "threshold kept" not in text  # Running/Decisions are not on the card
    assert len(text.splitlines()) <= 40


def test_card_caps_at_40_lines_and_8_items(clone, plugin_root):
    status = "\n".join(f"status line {i}" for i in range(60))
    nxt = "\n".join(f"- [ ] item {i}" for i in range(20))
    (clone / "clone" / "NOW.md").write_text(f"# z clone: now\nState: ACTIVE\n## Status\n{status}\n## Next\n{nxt}\n")
    text = card_text(context(clone, plugin_root))
    lines = text.splitlines()
    assert len(lines) <= 40
    assert sum(1 for ln in lines if ln.startswith("- [ ] item")) == 8
    assert "- [ ] item 7" in text and "- [ ] item 8" not in text
    assert "8. Episodes only on a commit whose full check passed." in text


def test_card_missing_now_shows_only_rules(clone, plugin_root):
    (clone / "clone" / "NOW.md").unlink()
    text = card_text(context(clone, plugin_root))
    assert "1. The recordings are the truth." in text and "From clone/NOW.md" not in text and "State:" not in text


def test_card_malformed_now_shows_only_rules(clone, plugin_root):
    (clone / "clone" / "NOW.md").write_bytes(b"\xff\xfe garbage \x00 no headings at all")
    text = card_text(context(clone, plugin_root))
    assert "1. The recordings are the truth." in text and "From clone/NOW.md" not in text


def test_card_now_is_a_directory(clone, plugin_root):
    (clone / "clone" / "NOW.md").unlink()
    (clone / "clone" / "NOW.md").mkdir()
    text = card_text(context(clone, plugin_root))
    assert "1. The recordings are the truth." in text


def test_card_silent_outside_clone(outside, plugin_root):
    p = context(outside, plugin_root)
    assert p.returncode == 0 and p.stdout == ""


def test_card_falls_back_to_skill_next_to_the_hook(clone, tmp_path):
    """Without CLAUDE_PLUGIN_ROOT the hook reads ../skills/clone-from-videos/SKILL.md relative to itself."""
    copy = tmp_path / "copied-plugin"
    (copy / "hooks").mkdir(parents=True)
    (copy / "skills" / "clone-from-videos").mkdir(parents=True)
    shutil.copy(HOOKS / "session_context.py", copy / "hooks")
    (copy / "skills" / "clone-from-videos" / "SKILL.md").write_text(SKILL.replace("truth.", "truth (fallback)."))
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PLUGIN_ROOT", "CLAUDE_PROJECT_DIR")}
    p = subprocess.run([sys.executable, str(copy / "hooks" / "session_context.py")],
                       input=json.dumps({"cwd": str(clone)}), capture_output=True, text=True, env=env, timeout=10)
    assert "The recordings are the truth (fallback)." in card_text(p)


def test_card_no_rules_no_now_prints_nothing(clone, tmp_path):
    (clone / "clone" / "NOW.md").unlink()
    p = context(clone, tmp_path / "no-such-plugin")
    # falls back to the real plugin SKILL.md; whatever it holds, the hook must not fail
    assert p.returncode == 0
    if p.stdout:
        assert json.loads(p.stdout)["hookSpecificOutput"]["hookEventName"] == "SessionStart"


def test_card_fails_open_on_bad_input():
    p = run_hook("session_context.py", None, raw="{oops")
    assert p.returncode == 0 and p.stdout == ""


# ---------------------------------------------------------------- stop_nudge.py (Stop)

def stop(cwd, active=False, **extra):
    return run_hook("stop_nudge.py", {"hook_event_name": "Stop", "cwd": str(cwd), "stop_hook_active": active, **extra})


def test_stop_blocks_once_with_top_3(clone):
    p = stop(clone)
    assert p.returncode == 0
    out = json.loads(p.stdout)
    assert out["decision"] == "block"
    r = out["reason"]
    assert "- [ ] fix the worklist sort" in r and "- [ ] audit screen 4" in r and "- [ ] rerun sweep_controls" in r
    assert "write final report" not in r and "trace video 1" not in r
    assert r.rstrip().endswith("Do one, or say why not.")


@pytest.mark.parametrize("checks,review", [
    (["quick-abc1234.txt"], None),                                        # review not run
    (["quick-abc1234-dirty.txt"], "- [ ] header is taller\n"),            # an open critic item
])
def test_the_review_never_holds_a_stop(clone, tmp_path, checks, review):
    """The review is stage 4's advisory polish; at stage 4 an unrun or open review never blocks a stop (a "not done"
    from it while the finish is GREEN would only be filed under UNVERIFIED)."""
    (clone / "clone" / "NOW.md").unlink()                                 # solo builds keep STATUS.md, no NOW.md
    mode, at, old = "solo", "4", False
    (clone / "clone" / "config.json").write_text(json.dumps({"build_mode": mode}))
    (clone / "clone" / "private").mkdir(exist_ok=True)
    (clone / "clone" / "private" / "stage").write_text(at + "\n")
    ev = clone / "clone" / "evidence"
    ev.mkdir()
    for c in checks:
        (ev / c).write_text("RESULT: RED\n")
        if old:
            os.utime(ev / c, (1_000_000_000, 1_000_000_000))
    if review is not None:
        rev = clone / "clone" / "private" / "review"
        rev.mkdir(parents=True, exist_ok=True)
        (rev / "index.md").write_text("pairs\n")
        if review:
            (rev / "diffs_g1.md").write_text(review)
    tr = tmp_path / "t.jsonl"
    tr.write_text(json.dumps({"type": "summary"}) + "\n" + json.dumps({"timestamp": "2020-01-01T00:00:00.000Z"}) + "\n")
    p = stop(clone, transcript_path=str(tr))
    assert p.returncode == 0
    # the stop may carry the scoreboard's Next line (which names the critic); it is never held for the review
    assert "has not run" not in p.stdout and "not done" not in p.stdout   # held only by the continue rule, never the review




def test_stop_second_attempt_allowed(clone):
    p = stop(clone, active=True)
    assert p.returncode == 0 and p.stdout == ""


def test_stop_subagent_allowed(clone):
    p = stop(clone, agent_id="a123", agent_type="bench-clone:builder")
    assert p.returncode == 0 and p.stdout == ""


@pytest.mark.parametrize("state", ["PAUSED", "DONE", "paused-ish"])
def test_stop_not_active_allowed(clone, state):
    (clone / "clone" / "NOW.md").write_text(NOW.replace("State: ACTIVE", f"State: {state}"))
    p = stop(clone)
    assert p.returncode == 0 and p.stdout == ""


def test_stop_all_ticked_allowed(clone):
    (clone / "clone" / "NOW.md").write_text(NOW.replace("- [ ]", "- [x]"))
    p = stop(clone)
    assert p.returncode == 0 and p.stdout == ""


WAITS = ["- [ ] waiting: merge f-codebook", "- [ ] merge f-codebook when it commits", "- [ ] audits running, still running",
         "- [ ] fix batch once the audit reports", "- [ ] sweep in progress", "- [ ] ship after CI is GREEN"]


@pytest.mark.parametrize("ready", [None, "- [ ] brief the summary screen"])
def test_stop_waiting_items_never_block_only_ready_ones_do(clone, ready):
    body = NOW.split("## Next")[0] + "## Next\n" + "\n".join(WAITS + ([ready] if ready else [])) + "\n## Lessons\n"
    (clone / "clone" / "NOW.md").write_text(body)
    p = stop(clone)
    if ready is None:
        assert p.returncode == 0 and p.stdout == "", p.stdout  # nothing to do but wait on background jobs
    else:
        r = json.loads(p.stdout)["reason"]
        assert ready in r and not any(w in r for w in WAITS), r


def test_stop_open_items_outside_next_ignored(clone):
    text = NOW.replace("- [ ]", "- [x]").replace("- none", "- [ ] ask about screen 9")
    (clone / "clone" / "NOW.md").write_text(text)
    assert stop(clone).stdout == ""


@pytest.mark.parametrize("body", [None, b"", b"\xff\xfe\x00 garbage", b"State: ACTIVE\nno sections\n- [ ] loose item",
                                  b"## Next\n- [ ] item but no State line"])
def test_stop_missing_or_malformed_now_allowed(clone, body):
    f = clone / "clone" / "NOW.md"
    f.unlink()
    if body is not None:
        f.write_bytes(body)
    p = stop(clone)
    assert p.returncode == 0 and p.stdout == ""


def test_stop_now_is_directory_fails_open(clone):
    (clone / "clone" / "NOW.md").unlink()
    (clone / "clone" / "NOW.md").mkdir()
    p = stop(clone)
    assert p.returncode == 0 and p.stdout == ""


def test_stop_silent_outside_clone(outside):
    (outside / "clone").mkdir()
    (outside / "clone" / "NOW.md").write_text(NOW)  # a NOW.md without config.json is not a clone
    p = stop(outside)
    assert p.returncode == 0 and p.stdout == "" and p.stderr == ""


def test_stop_bad_stdin_fails_open():
    p = run_hook("stop_nudge.py", None, raw="")
    assert p.returncode == 0 and p.stdout == ""


# ---------------------------------------------------------------- agent_guard.py (PreToolUse Agent|Task, Workflow)

SCRIPTS = PLUGIN / "skills" / "validate-benchmark" / "scripts"


def spawn(cwd, kind, tool="Agent", project_dir=None):
    return run_hook("agent_guard.py", {"tool_name": tool, "cwd": str(cwd),
                                       "tool_input": {"subagent_type": kind, "prompt": "p"}},
                    {"CLAUDE_PROJECT_DIR": str(project_dir)} if project_dir else None)


def workflow(cwd, tool_input):
    return run_hook("agent_guard.py", {"tool_name": "Workflow", "cwd": str(cwd), "tool_input": tool_input})


@pytest.fixture
def hooked(clone):
    """The clone as a git repo with the personal-data hooks installed."""
    for args in (["init", "-q"], ["config", "user.email", "t@example.invalid"], ["config", "user.name", "t"]):
        subprocess.run(["git", *args], cwd=clone, check=True, capture_output=True)
    r = subprocess.run([sys.executable, str(SCRIPTS / "git_hooks.py"), "install"], cwd=clone, capture_output=True,
                       text=True, timeout=60)
    assert "RESULT: GREEN" in r.stdout, r.stdout + r.stderr
    return clone


def test_agent_guard_accepts_a_hooked_clone_at_cwd_or_start_folder(hooked, outside):
    assert spawn(hooked, "bench-clone:builder", project_dir=outside).returncode == 0
    assert spawn(outside, "bench-clone:builder", project_dir=hooked).returncode == 0
    assert spawn(hooked / "clone", "bench-clone:builder").returncode == 0


def test_agent_guard_blocks_builder_with_no_clone(outside):
    for tool in ("Agent", "Task"):
        p = spawn(outside, "bench-clone:builder", tool)
        assert p.returncode == 2
        assert f"no clone/config.json at or above {outside}" in p.stderr and "Finish intake first" in p.stderr


def test_agent_guard_blocks_builder_while_hooks_are_missing(clone, hooked):
    (hooked / ".git" / "hooks" / "pre-commit").write_text("#!/bin/sh\nexit 0\n")  # edited: the scan is skipped
    p = spawn(hooked, "bench-clone:builder")
    assert p.returncode == 2 and "git_hooks.py" in p.stderr and "install" in p.stderr, p.stderr


def test_agent_guard_blocks_builder_in_a_clone_with_no_repo(clone):
    p = spawn(clone, "bench-clone:builder")
    assert p.returncode == 2 and "git_hooks.py" in p.stderr


@pytest.mark.parametrize("kind", ["bench-clone:validator", "bench-clone:auditor", "general-purpose", "builder", ""])
def test_agent_guard_other_agents_pass(outside, clone, kind):
    for d in (outside, clone):  # clone has no hooks: only builders and workflows need them
        p = spawn(d, kind)
        assert p.returncode == 0 and p.stderr == ""


def test_agent_guard_ignores_other_tools(outside):
    assert spawn(outside, "bench-clone:builder", tool="Bash").returncode == 0


# Workflow agents fire no Agent/Task PreToolUse event, so the check runs before the Workflow itself.
WF = {"script": "/plugins/bench-clone/workflows/build.js", "args": {"units": ["shell", "screen-a"]}}


def test_agent_guard_workflow_needs_hooks_in_the_clone(clone, hooked):
    assert workflow(hooked, WF).returncode == 0
    assert workflow(hooked, {"script": "/x/other.js"}).returncode == 0
    (hooked / ".git" / "hooks" / "commit-msg").unlink()
    for ti in (WF, {"script": "/x/other.js"}):  # any workflow inside a clone commits there
        p = workflow(hooked, ti)
        assert p.returncode == 2 and "this workflow" in p.stderr and "git_hooks.py" in p.stderr, p.stderr


def test_agent_guard_workflow_outside_a_clone(outside):
    p = workflow(outside, WF)
    assert p.returncode == 2 and "no clone/config.json" in p.stderr
    assert workflow(outside, {"script": "/x/other.js"}).returncode == 0  # user-wide plugin: other workflows pass


def test_agent_guard_blocks_when_the_hooks_check_times_out(hooked):
    env = {"BENCH_CLONE_HOOKS_CHECK_TIMEOUT": "0.001"}  # the check cannot even start a Python in a millisecond
    for p in (run_hook("agent_guard.py", {"tool_name": "Agent", "cwd": str(hooked),
                                          "tool_input": {"subagent_type": "bench-clone:builder"}}, env),
              run_hook("agent_guard.py", {"tool_name": "Workflow", "cwd": str(hooked), "tool_input": WF}, env)):
        assert p.returncode == 2 and "gave no answer" in p.stderr and "allowed" not in p.stderr, p.stderr


def test_agent_guard_check_timeout_is_well_under_the_hook_timeout(monkeypatch):
    spec = importlib.util.spec_from_file_location("agent_guard_mod", HOOKS / "agent_guard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    hook = {g["matcher"]: g["hooks"][0]["timeout"]
            for g in json.loads((HOOKS / "hooks.json").read_text())["hooks"]["PreToolUse"]}
    assert mod.CHECK_TIMEOUT <= min(hook["Agent|Task"], hook["Workflow"]) - 10
    monkeypatch.setenv("BENCH_CLONE_HOOKS_CHECK_TIMEOUT", "600")  # the knob can only lower it
    assert mod.check_timeout() == mod.CHECK_TIMEOUT


def test_agent_guard_fails_open():
    p = run_hook("agent_guard.py", None, raw="[]")
    assert p.returncode == 0 and "error (allowed)" in p.stderr


# ---------------------------------------------------------------- hooks.json

def test_hooks_json_registers_every_hook():
    h = json.loads((HOOKS / "hooks.json").read_text())["hooks"]
    cmds = {ev: [(g.get("matcher"), x["command"], x["timeout"]) for g in groups for x in g["hooks"]]
            for ev, groups in h.items()}
    # the guard also sees the wait tools (ScheduleWakeup, CronCreate, Monitor)
    assert ("Bash|Monitor|ScheduleWakeup|CronCreate", 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/guard.py"', 10) in cmds["PreToolUse"]
    for m in ("Agent|Task", "Workflow"):
        assert (m, 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/agent_guard.py"', 30) in cmds["PreToolUse"]
    # the card, then the playbook (its own 10k output), each in parts, one command per part
    (m, c, _), *rest = cmds["SessionStart"]
    assert set(m.split("|")) >= {"startup", "resume", "compact"} and c.endswith('session_context.py"')
    assert all(m2 == m for m2, _, _ in rest)
    assert [c2.split('session_context.py"')[1] for _, c2, _ in rest] == [" --part 2", " --part 3", " --rules",
                                                                          " --rules --part 2"]
    assert not {"WorktreeCreate", "WorktreeRemove"} & set(cmds)  # no worktrees: builders share one checkout
    assert not (HOOKS / "worktree.py").exists()
    (m, c, _), = cmds["Stop"]
    assert m is None and c.endswith('stop_nudge.py"')
    for ev in ("PostToolUse", "PostToolUseFailure"):  # a DONE written by Write/Edit or a failing Bash call
        (m, c, _), = cmds[ev]
        assert set(m.split("|")) >= {"Edit", "Write", "Bash"} and c.endswith('post_tool.py"')
    for groups in h.values():
        for g in groups:
            for x in g["hooks"]:
                assert x["timeout"] <= 30 and (HOOKS / x["command"].split("/hooks/")[1].split('"')[0]).is_file()


# ---------------------------------------------------------------- read_guard: the plugin's source is run, not read
_S = "${CLAUDE_PLUGIN_ROOT}/skills/clone-from-videos/scripts"


@pytest.mark.parametrize("tool,ti,blocked", [
    ("Read", {"file_path": str(PLUGIN / "skills/clone-from-videos/scripts/quick_check.py")}, True),
    ("Read", {"file_path": str(PLUGIN / "hooks/guard.py")}, True),
    ("Read", {"file_path": str(PLUGIN / "skills/clone-from-videos/references/stage-1.md")}, False),
    ("Read", {"file_path": "/tmp/project/app/app.js"}, False),
    ("Grep", {"pattern": "def ", "path": str(PLUGIN / "skills")}, True),
    ("Grep", {"pattern": "x", "path": "/tmp/project"}, False),
    ("Bash", {"command": f"cat {_S}/stage.py"}, True),
    ("Bash", {"command": f"sed -n 1,80p {PLUGIN}/skills/validate-benchmark/scripts/walk_golden.py"}, True),
    ("Bash", {"command": f"grep -rn flags {PLUGIN}/skills"}, True),
    ("Bash", {"command": f"python3 {_S}/quick_check.py ."}, False),
    ("Bash", {"command": f"python3 {_S}/compare_sheet.py . | head -20"}, False),
    ("Bash", {"command": "cat app/app.js"}, False),
])
def test_read_guard_blocks_reading_plugin_source_but_not_running_it(clone, tool, ti, blocked):
    p = run_hook("read_guard.py", {"tool_name": tool, "tool_input": ti, "cwd": str(clone)},
                 env_extra={"CLAUDE_PLUGIN_ROOT": str(PLUGIN)})
    assert (p.returncode == 2) == blocked, (tool, ti, p.returncode, p.stderr)
    if blocked:
        assert "Run the script instead" in p.stderr


@pytest.mark.parametrize("tool,ti", [
    ("Read", {"file_path": str(PLUGIN / "hooks/guard.py")}),
    ("Grep", {"pattern": "def ", "path": str(PLUGIN / "skills")}),
    ("Bash", {"command": f"cat {_S}/stage.py"}),
])
def test_read_guard_does_nothing_outside_a_clone_project(outside, tool, ti):
    """Like the other hooks, the guard only acts in a clone project (clone/config.json at or above cwd): a user-wide
    install must not stop anyone reading the plugin's source in their other projects."""
    p = run_hook("read_guard.py", {"tool_name": tool, "tool_input": ti, "cwd": str(outside)},
                 env_extra={"CLAUDE_PLUGIN_ROOT": str(PLUGIN)})
    assert (p.returncode, p.stdout, p.stderr) == (0, "", "")


@pytest.mark.parametrize("via", ["link", "real"])
def test_read_guard_fires_on_a_linked_plugin_root(tmp_path, clone, via):
    """Builds run the plugin from a frozen copy; reading it by either path is blocked."""
    link = tmp_path / "frozen-bench-clone"
    link.symlink_to(PLUGIN, target_is_directory=True)
    target = (link if via == "link" else PLUGIN) / "skills/clone-from-videos/scripts/quick_check.py"
    p = run_hook("read_guard.py", {"tool_name": "Read", "tool_input": {"file_path": str(target)}, "cwd": str(clone)},
                 env_extra={"CLAUDE_PLUGIN_ROOT": str(link)})
    assert p.returncode == 2 and "Run the script instead" in p.stderr


def test_read_guard_fails_open_on_bad_input():
    assert run_hook("read_guard.py", None, raw="not json").returncode == 0


GIT_RM_ALLOW = ["git " + RM + " actions/home.py app/screens/home.js", "git " + RM + " -q app/screens/home.js",
                "git " + RM + " --cached clone/old.json"]
GIT_RM_BLOCK = ["git " + RM + " -f app/screens/home.js", "git " + RM + " -r app", "git " + RM + " -rf app",
                "git ls-files | xargs git " + RM, "git " + RM + " app/*.js", "git " + RM + " .", RM + " app/x.js"]


def test_guard_allows_git_rm_of_literal_paths_and_blocks_forced_recursive_or_piped_ones(clone):
    """Removing the template's example home screen with `git rm` is allowed, so a build need not re-send it inside a
    long compound command. `git rm` of literal paths loses nothing (git refuses a file with uncommitted changes;
    history keeps committed ones); forced, recursive, globbed or xargs-fed removals stay blocked."""
    assert [c for c in GIT_RM_ALLOW if guard(c, clone) != 0] == []
    assert [c for c in GIT_RM_BLOCK if guard(c, clone) != 2] == []


def test_context_re_shows_the_current_stage_layout_and_ledger_to_a_solo_build(tmp_path):
    """A solo build that compacts can lose its place and skip compare and commit, so after compaction the card
    re-shows the build's current stage in full, its layout.md and its screen ledger; never another stage's text.
    The card names the project path several times, so it lives at a build-length path (a run's ws/ is ~45 characters;
    pytest's own tmp paths run past 100 under xdist and split the card by path length alone)."""
    import tempfile
    root = Path(tempfile.mkdtemp(prefix="bc", dir="/tmp")) / "solo-clone"   # /tmp exists on macOS and Linux
    (root / "clone" / "private").mkdir(parents=True)
    (root / "clone" / "trace").mkdir()
    (root / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    (root / "clone" / "private" / "layout.md").write_text("header band 48px\n")
    (root / "clone" / "trace" / "screens.md").write_text("# screens\ns001 | / | list\n")
    text = card_text(context(root))
    assert "STAGE 1 of 5: replicate and deliver" in text and "header band 48px" in text and "s001 | / | list" in text
    assert "Stage 3: tasks" not in text and len(text) <= 9850   # one card part (session_context.PART_BUDGET)
    (root / "clone" / "private" / "stage").write_text("3\n")
    text = card_text(context(root))
    assert "STAGE 3 of 5: tasks" in text and "# Stage 1" not in text
    (root / "clone" / "config.json").write_text(json.dumps({"build_mode": "workflow"}))
    assert "STAGE" not in (context(root).stdout or "")


@pytest.mark.parametrize("mode", ["solo", "workflow", "broken"])
def test_pre_compact_prints_a_keep_list_for_a_solo_build_and_always_exits_0(tmp_path, mode):
    root = tmp_path / "c"
    (root / "clone").mkdir(parents=True)
    (root / "clone" / "config.json").write_text("{oops" if mode == "broken" else json.dumps({"build_mode": mode}))
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    p = run_hook("pre_compact.py", {"hook_event_name": "PreCompact", "cwd": str(root), "trigger": "auto"})
    assert p.returncode == 0 and len(p.stdout) <= 9000
    if mode == "solo":
        assert "phase" in p.stdout and "layout.md" in p.stdout and "No full quick_check" in p.stdout
        assert "precompact auto" in (root / "clone" / "private" / "hook_marks.log").read_text()
    else:
        assert p.stdout == ""
    assert run_hook("pre_compact.py", None, raw="not json").returncode == 0

def _git_clone(clone):
    (clone / "clone" / "NOW.md").unlink()
    (clone / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    (clone / ".gitignore").write_text("clone/evidence/\nclone/private/\n")
    (clone / "app.js").write_text("1\n")
    g = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=clone,  # noqa: E731
                                  capture_output=True, text=True, check=True).stdout.strip()
    g("init", "-q")
    g("add", "-A")
    g("commit", "-qm", "app")
    (clone / "clone" / "evidence").mkdir()
    (clone / "clone" / "evidence" / "validate.txt").write_text("EXIT 0\n")   # the request's validation script passed
    (clone / "clone" / "private").mkdir(exist_ok=True)
    (clone / "clone" / "private" / "stage").write_text("5\n")   # the last stage: the stage reminder stays out of these
    return g














def _session_blocks(clone, tr, n):
    d = clone / "clone" / ".hooks"
    d.mkdir(parents=True, exist_ok=True)
    (d / "holds.json").write_text(json.dumps({f"blocks:{tr.stem}": n}))






def _start(cwd, cache, source="startup"):
    return run_hook("session_context.py", {"hook_event_name": "SessionStart", "source": source, "cwd": str(cwd)},
                    {"XDG_CACHE_HOME": str(cache)})


@pytest.mark.parametrize("video,source,writes", [
    (True, "startup", True),      # a folder of recordings, the build's first session
    (True, "resume", False),      # a resumed or compacted session never writes it
    (False, "startup", False),    # a session in any other folder writes nothing
])
def test_session_start_marks_the_build_start_once_and_never_in_cwd(tmp_path, video, source, writes):
    """stage.py's elapsed minutes count from the build's first session, not its first commit (which can come minutes
    later). Before intake the start waits in a per-user cache, never a clone/ made in cwd; a clone built later in a
    subfolder reads it."""
    sys.path.insert(0, str(PLUGIN / "skills" / "clone-from-videos" / "scripts"))
    import stage
    work, cache = tmp_path / "work", tmp_path / "cache"
    work.mkdir()
    if video:
        (work / "recordings").mkdir()
        (work / "recordings" / "S1_tour.webm").write_bytes(b"x")
    assert _start(work, cache, source).returncode == 0
    assert not (work / "clone").exists()
    pending = cache / "bench-clone" / "build_start" / stage.start_cache(work).name
    assert pending.is_file() is writes
    if not writes:
        return
    began = f"{stage.time.time() - 600:.0f}"                   # the first session began 10 min ago
    pending.write_text(began + "\n")
    assert _start(work, cache).returncode == 0 and pending.read_text().strip() == began   # kept, not rewritten
    app = work / "app"                                         # the clone, built in a subfolder
    (app / "clone").mkdir(parents=True)
    (app / "clone" / "config.json").write_text("{}")
    subprocess.run(["git", "init", "-q"], cwd=app, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
                   cwd=app, check=True)
    old = os.environ.get("XDG_CACHE_HOME")
    os.environ["XDG_CACHE_HOME"] = str(cache)
    try:
        st = stage.build_start(app)
    finally:
        os.environ.pop("XDG_CACHE_HOME") if old is None else os.environ.update(XDG_CACHE_HOME=old)
    assert st[1] == "the build started" and abs(st[0] - (stage.time.time() - 600)) < 5
    assert _start(work, cache).returncode == 0                 # a restart after intake: under the clone's own clone/
    assert (app / "clone" / "private" / "build_start").is_file() and not (work / "clone").exists()
