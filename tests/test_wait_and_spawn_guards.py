"""The sleep guard, the pace window, the shared-file screen hold, the foreground-spawn block and frame citations.
Harmless commands pass; disguised long waits stay blocked."""
import json
import sys
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(BC / "hooks"))
sys.path.insert(0, str(BC / "skills" / "validate-benchmark" / "scripts"))
import task_rules  # noqa: E402  (the task-writing rules)
import guard  # noqa: E402
import holds  # noqa: E402
import opening  # noqa: E402


@pytest.mark.parametrize("cmd", [
    'python3 -c "import time; time.sleep(175)"',                              # a plain long sleep
    'python3 -c "import time; t=175; time.sleep(t)"',                          # a name assigned a number
    'python3 -c "import time; time.sleep(60*3)"',
    "python3 - <<'EOF'\nimport time\nwhile True:\n    time.sleep(5)\nEOF",
    "python3 - <<'EOF'\nimport time\nfor i in range(40):\n    time.sleep(1)\nEOF",
    'node -e "setTimeout(() => {}, 120000)"',
    'python3 -c "import subprocess; subprocess.run([\'sleep\', \'90\'])"',
    'python3 -c "import os; os.system(\'sleep 170\')"',                       # a sleep inside os.system
    'python3 -c "import subprocess; subprocess.run(\'sleep 170\', shell=True)"',
    'python3 -c "import threading; e=threading.Event(); e.wait(170)"',
    'python3 -c "import subprocess; subprocess.run(\'sleep 170 && ls\', shell=True)"',
])
def test_a_real_interpreter_wait_is_still_seen(cmd):
    assert guard.interp_sleep_s(cmd) > guard.MAX_SLEEP_S, cmd


@pytest.mark.parametrize("cmd", [
    'python3 -c "seed=[{\'proc\': \'sleep study\'}]; print(seed)"',            # a prior-auth item, not a wait
    'python3 -c "print(\'Sleep apnea\'); print(\'sleep apnea\')"',
    'python3 -c "import time; time.sleep(2); print(\'ready for use\')"',      # "for" inside a string
    "python3 - <<'EOF'\nimport time\nfor i in range(3):\n    time.sleep(5)\nEOF",   # 15 s in all
    'node -e "function sleep(ms){return new Promise(r=>setTimeout(r, ms))}; console.log(1)"',
    'python3 -c "import subprocess; p=subprocess.Popen([\'ls\']); p.wait(timeout=60)"',
    "python3 - <<'EOF'\nrows=['sleep 7 hours nightly']\nfor r in rows:\n    print(r)\nEOF",  # seed text that mentions sleep
])
def test_ordinary_build_code_is_no_wait(cmd):
    assert guard.interp_sleep_s(cmd) <= guard.MAX_SLEEP_S, cmd


@pytest.mark.parametrize("cmd,wait", [("echo 'run tail -f log'", False), ("tail -n 5 -f clone/notes/x.log", True),
                                      ("tail -f x.log", True), ("tail -n 40 x.log", False)])
def test_tail_follow_is_a_wait_only_outside_quotes(cmd, wait):
    assert guard.is_foreground_wait(cmd) is wait


@pytest.mark.parametrize("cmd,ok", [("cd /x/ws && git status", True), ("git -C /x/ws log -1", True),
                                    ("bash /p/commit_units.sh --final build-g1 a.js", True), ("python3 server.py", False)])
def test_a_builder_may_still_commit_and_read_git_after_the_finish_clock(cmd, ok):
    assert bool(guard.FINISH_OK.search(cmd)) is ok


@pytest.fixture
def root(tmp_path):
    (tmp_path / "clone").mkdir()
    (tmp_path / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    return tmp_path


def test_a_finished_red_check_keeps_the_pace_and_a_crash_clears_it(root):
    holds.update(root, "check_pace", lambda _: {"last": opening._now(), "n": 0})
    red = "Exit code 1\nreach: 5/7 listed screens reachable\nRESULT: RED\n"
    assert opening.pace_failed("python3 /p/reach.py .", red, root, True) is False
    crash = "usage: reach.py [-h] root\nreach.py: error: unrecognized arguments: --x\nexit 2"
    assert opening.pace_failed("python3 /p/reach.py . --x", crash, root, True) is True


FRAMES = {"S1_t00100": "Claim 4471 Denied CO-50", "S1_t00300": "Fax 555-0199"}


@pytest.mark.parametrize("task,n_red", [({"expected_answer": "CO-97"}, 1),                   # no citation, wrong value
                                        ({"expected_answer": "CO-97", "answer_frame": "S9"}, 1),  # unknown frame
                                        ({"expected_answer": "CO-50"}, 0)])
def test_dropping_a_citation_never_clears_a_wrong_value(task, n_red):
    red, warn = task_rules.frame_citations({"id": "t", "evals": [], **task}, FRAMES)
    assert len(red) == n_red and len(warn) == 1, (red, warn)


def _spawn(root, offered=False):
    import subprocess
    ti = {"subagent_type": "bench-clone:validator", "prompt": "x", "description": "x"}
    if offered:
        ti["run_in_background"] = False
    data = {"tool_name": "Agent", "cwd": str(root), "tool_input": ti}
    return subprocess.run([sys.executable, str(BC / "hooks" / "agent_guard.py")], input=json.dumps(data), text=True,
                          capture_output=True).returncode


def test_one_message_of_foreground_spawns_is_refused_whole(root):
    """fanout asks for every unit in ONE message; a per-call count would let spawns 3-6 run in the foreground."""
    (root / "clone" / "private").mkdir()
    assert [_spawn(root) for _ in range(6)] == [2] * 6
    assert holds.get(root, "refusal:fg_spawn")["n"] == 1  # the message counts once


def test_foreground_spawns_are_refused_in_a_bounded_number_of_messages(root, monkeypatch):
    import agent_guard
    (root / "clone" / "private").mkdir()
    (root / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    data = {"cwd": str(root)}
    t = [1000.0]
    monkeypatch.setattr(agent_guard, "_now", lambda: t[0])
    got = []
    for _ in range(4):  # four messages, two spawns each, a minute apart
        got.append([agent_guard._refuse_fg(data, False), agent_guard._refuse_fg(data, False)])
        t[0] += 60
    assert got == [[True, True], [True, True], [False, False], [False, False]], got  # key absent: 2 messages
    holds.update(root, "refusal:fg_spawn", lambda _: {})
    got = []
    for _ in range(4):
        got.append(agent_guard._refuse_fg(data, True))
        t[0] += 60
    assert got == [True, True, True, False], got  # an explicit false: 3 messages


FR = {"S1": "Claim Denied lines 3 Approved 2500.00"}


@pytest.mark.parametrize("task,n_red", [
    ({"goal": "Enter reference number REF-88231 on the claim",                    # the goal's own value
      "evals": [{"type": "llm_judge", "rubric": "The note states REF-88231"}]}, 0),
    ({"goal": 'Write "Peer review requested" in the note',                        # a phrase the goal quotes
      "evals": [{"type": "llm_judge", "rubric": "The note says 'Peer review requested'"}]}, 0),
    ({"goal": "Read the claim", "evals": [{"type": "llm_judge", "rubric": "The note states REF-88231"}]}, 1),
    ({"goal": "report whether it was approved or denied", "expected_answer": "Pending"}, 1),  # an answer outside the choices the goal names
    ({"goal": "For claim 2026-114, report how many lines were denied", "expected_answer": "4"}, 1),
    ({"goal": "Read the paid amount", "step_by_step": ["read the paid amount (2,400.00)"],     # the steps give away the value read
      "expected_answer": "2,400.00"}, 1),
])
def test_only_a_value_the_goal_hands_over_skips_the_frame_check(task, n_red):
    red, _ = task_rules.frame_citations({"id": "t", **task}, FR)
    assert len(red) == n_red, red


def test_the_template_comment_in_app_js_is_no_screen_write():
    import re
    import look_guard
    src = (BC / "hooks" / "look_guard.py").read_text()
    assert r'r"(?m)^\s*(?:window\.)?bench\.screen\(\s*\{"' in src
    pat = re.compile(r"(?m)^\s*(?:window\.)?bench\.screen\(\s*\{")
    assert not pat.search("// screens register with bench.screen({path, title, render})\nconst x = 1;\n")
    assert pat.search("bench.screen({ path: '/a', title: 'A', render })\n") and look_guard


