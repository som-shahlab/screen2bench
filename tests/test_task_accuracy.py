"""Task accuracy: the hook's task-length rule equals the checker's, workflow coverage, word endings, bad task
files, the hand-off card split."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bench-clone" / "skills" / "validate-benchmark" / "scripts"))

import check_tasks as ct  # noqa: E402
import task_rules  # noqa: E402  (the task-writing rules)



def _task(**kw):
    t = {"id": "t", "goal": "Do it.", "start": "/", "max_steps": 60, "step_by_step": ["Click A"],
         "golden": [{"click": "A"}], "evals": [{"type": "jmespath", "query": "a", "expected_value": 1,
                                                 "description": "d"}]}
    t.update(kw)
    return t


# ---------------------------------------------------------------- length


# ---------------------------------------------------------------- step_by_step vs golden
def _g(labels):
    return [{"click": x} for x in labels]


def test_the_hooks_free_text_rule_is_the_checkers():
    sys.path.insert(0, str(HERE.parent / "bench-clone" / "hooks"))
    import worklist  # noqa: PLC0415
    assert worklist.FREE_TEXT_WORDS == ct.FREE_TEXT_WORDS


@pytest.mark.parametrize("a,b", [("saved", "save"), ("saving", "save"), ("Submitted", "submit"),
                                 ("statuses", "status"), ("settings", "setting"), ("approved", "approve"),
                                 ("processes", "process"), ("notes", "note")])
def test_endings_are_stripped_alike(a, b):
    assert task_rules._words(a) == task_rules._words(b)


# ---------------------------------------------------------------- workflow reach (trace)
def _trace(tmp_path, controls):
    d = tmp_path / "clone" / "private" / "steps"
    d.mkdir(parents=True)
    body = [f"{i + 1}. t={i}s · S2 · {c} · opened" for i, c in enumerate(controls)]
    (d / "S2_workflow_1.md").write_text("# S2_workflow_1 (workflow recording): steps\n" + "\n".join(body) + "\n")
    (d / "S1_tour.md").write_text("# S1_tour (tour recording): steps\n1. t=0s · S1 · Zebra · opened\n")
    return tmp_path


def test_each_task_must_reach_its_workflows_end_a_split_does_not_count(tmp_path):
    """Per task, not the union of a workflow's tasks: two half-workflow tasks are two fragments."""
    root = _trace(tmp_path, ["Open", "-", "Status", "Notes", "Submit", "Confirm"])
    frag = {"id": "wf-s2-workflow-1-a", "golden": _g(["Open", "Status"])}
    out = task_rules.workflow_coverage(root, [frag], set())
    assert len(out) == 1 and out[0][0] == frag["id"] and "step 3 of 6" in out[0][1] and "4, 5, 6" in out[0][1]
    assert "split" not in out[0][1]
    rest = {"id": "wf-s2-workflow-1-b", "golden": [{"fill": "Notes", "text": "x"}] + _g(["Submit", "Confirm"])}
    assert [t for t, _ in task_rules.workflow_coverage(root, [frag, rest], set())] == [frag["id"]]
    whole = {"id": "wf-s2-workflow-1-c", "golden": frag["golden"] + rest["golden"]}
    assert task_rules.workflow_coverage(root, [whole], set()) == []
    assert task_rules.workflow_coverage(root, [frag], {"wf-s2-workflow-1-a"}) == []    # a proven port is not judged
    assert task_rules.workflow_coverage(root, [{"id": "other", "golden": _g(["Open"])}], set()) == []   # bound to no recording




def test_a_workflow_whose_tasks_stop_one_step_short_warns(tmp_path):
    """The tasks run to the last recorded step that names a control; no fitted share of the steps."""
    root = _trace(tmp_path, ["Open", "Status", "Notes", "Submit", "Confirm", "Print", "Close"])
    near = {"id": "wf-s2-workflow-1-a", "golden": _g(["Open", "Status", "Submit", "Confirm", "Print"])}
    out = task_rules.workflow_coverage(root, [near], set())
    assert len(out) == 1 and "step 6 of 7" in out[0][1]
    assert task_rules.workflow_coverage(root, [dict(near, golden=near["golden"] + _g(["Close"]))], set()) == []

def test_the_commit_board_names_the_changed_tasks_check(tmp_path):
    import subprocess  # noqa: PLC0415
    sys.path.insert(0, str(HERE.parent / "bench-clone" / "hooks"))
    import post_tool  # noqa: PLC0415

    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "clone" / "tasks").mkdir(parents=True)
    git("init", "-q")
    git("-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "a")
    assert post_tool.commit_board(tmp_path, {"tool_name": "Bash"}) == ""     # the first HEAD is only recorded
    (tmp_path / "clone" / "tasks" / "wf-x-a.json").write_text("{}")
    git("add", "-A")
    git("-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "-m", "b")
    out = post_tool.commit_board(tmp_path, {"tool_name": "Bash"})
    assert "--task wf-x-a" in out and "nohup" in out


def test_a_task_check_log_with_no_green_result_is_not_finished(tmp_path, monkeypatch):
    sys.path.insert(0, str(HERE.parent / "bench-clone" / "hooks"))
    import worklist  # noqa: PLC0415
    (tmp_path / "clone" / "tasks").mkdir(parents=True)
    (tmp_path / "clone" / "tasks" / "t.json").write_text("{}")
    ev = tmp_path / "clone" / "evidence"
    ev.mkdir()
    log = ev / "check_tasks-20261113T000000Z-1.log"
    log.write_text("check_tasks: 1 task(s) against http://x\nRESULT: ERROR — boom\n")
    assert "did not finish" in worklist.task_check_info(tmp_path)
    log.write_text("check_tasks: 1 task(s) against http://x\nRESULT: GREEN — ok\n")
    assert worklist.task_check_info(tmp_path) == ""


# --- a card over Claude Code's 10,000-character hook limit goes out in parts, never cut -------------------------------

def _sc():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "hooks"))
    import session_context
    return session_context


@pytest.mark.parametrize("n_lines, width", [(140, 100), (1, 25_000), (300, 3), (60, 165)])
def test_split_parts_keeps_every_character_in_parts_under_the_limit(n_lines, width):
    sc = _sc()
    text = "\n".join(f"{i:04d} " + "é𝄞x" * (width // 3) for i in range(n_lines))   # 𝄞: two UTF-16 units
    parts = sc.split_parts(text)
    assert all(sc.u16(p) <= sc.PART_BUDGET for p in parts)
    assert "".join(parts).replace("\n", "") == text.replace("\n", "")


def test_a_14k_character_card_goes_out_whole_in_two_parts(monkeypatch):
    """A 14,092-character compact card would be cut at the hook limit; part 1 and part 2 carry all of it."""
    sc = _sc()
    text = "\n".join(f"line {i:03d} " + "w" * 90 for i in range(140))                # ~14.1k
    p1, p2, p3 = (sc.part_of(text, k, sc.CARD_PARTS, sc.CARD_WHAT, "") for k in (1, 2, 3))
    assert p3 == "" and p2.startswith("bench-clone session card (part 2 of 2, continued from part 1):\n")
    assert all(sc.u16(p) <= sc.HOOK_LIMIT for p in (p1, p2))
    assert p1.startswith("bench-clone session card (part 1 of 2; the next part follows):\n")
    assert p1.split("\n", 1)[1] + "\n" + p2.split("\n", 1)[1] == text


def test_past_the_last_part_the_rest_is_a_pointer():
    sc = _sc()
    text = "\n".join(f"line {i:04d} " + "w" * 90 for i in range(400))                # ~40k, 2 parts allowed
    rest = "  ... (rest of the playbook: skills/clone-from-videos/SKILL.md)"
    p2 = sc.part_of(text, 2, 2, "bench-clone playbook", rest)
    assert p2.endswith(rest) and sc.u16(p2) <= sc.HOOK_LIMIT
    assert sc.part_of(text, 3, 2, "bench-clone playbook", rest) == ""


def test_later_parts_use_part_ones_split_and_fall_back_to_their_own(tmp_path, monkeypatch):
    sc = _sc()
    root = tmp_path / "ws"
    (root / "clone").mkdir(parents=True)
    data = {"session_id": "s1", "source": "compact"}
    sc.save_parts(root, data, ["one", "two", ""])
    monkeypatch.setattr(sc, "card", lambda r, src="": pytest.fail("part 1's split was there"))
    assert sc.shared_part(root, data, 2) == "two" and sc.shared_part(root, data, 3) == ""
    monkeypatch.setattr(sc, "card", lambda r, src="": "\n".join("x" * 100 for _ in range(150)))
    other = sc.shared_part(root, {"session_id": "s2", "source": "compact"}, 2)   # another session's split: not used
    assert other.startswith("bench-clone session card (part 2 of 2")
    monkeypatch.setattr(sc, "T_START", sc.T_START + 2)    # a split from a start 2 s before, same session
    assert sc.shared_part(root, data, 2).startswith("bench-clone session card (part 2 of 2")


def test_a_later_part_does_not_wait_when_part_one_cannot_share(tmp_path, monkeypatch):
    """clone/.hooks cannot be made, so part 1 writes no pending mark; part 2 waits only PENDING_WAIT_S."""
    import time
    sc = _sc()
    root = tmp_path / "ws"
    (root / "clone").mkdir(parents=True)
    (root / "clone" / ".hooks").write_text("a file")
    monkeypatch.setattr(sc, "card", lambda r, src="": "short card")
    monkeypatch.setattr(sc, "T_START", time.time())
    sc.save_parts(root, {"session_id": "s1", "source": "startup"}, None)
    t = time.time()
    assert sc.shared_part(root, {"session_id": "s1", "source": "startup"}, 2) == ""
    assert time.time() - t < sc.PENDING_WAIT_S + 0.3


def test_a_pending_mark_makes_a_later_part_wait_for_the_split(tmp_path, monkeypatch):
    import threading
    import time
    sc = _sc()
    root = tmp_path / "ws"
    (root / "clone").mkdir(parents=True)
    data = {"session_id": "s1", "source": "resume"}
    monkeypatch.setattr(sc, "T_START", time.time())
    monkeypatch.setattr(sc, "card", lambda r, src="": pytest.fail("built its own card while part 1 was pending"))
    sc.save_parts(root, data, None)
    threading.Timer(1.0, lambda: sc.save_parts(root, data, ["p1", "p2", "p3"])).start()   # past PENDING_WAIT_S
    assert sc.shared_part(root, data, 3) == "p3"


@pytest.mark.parametrize("pad, astral", [(900, False), (1100, False), (900, True), (0, True)])
def test_a_card_trimmed_to_its_budget_always_fits_its_parts(tmp_path, monkeypatch, pad, astral):
    """The trimming measures in the UTF-16 units the split cuts at line ends in, so a trimmed card never needs a 4th
    part and never loses its work list's end silently. Real card(), the 25-type sizes."""
    import json
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "hooks"))
    import guides
    sc = _sc()
    r = tmp_path / "ws"
    (r / "clone").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    w = " w\U0001D11E" if astral else " w"
    wl = ["Work list (25 recorded types):"] + [f"- [ ] T{i:02d} · build s{i:03d}" + w * (pad // 2) for i in range(1, 26)]
    monkeypatch.setattr(sc, "work", lambda root, source="": (wl, ["", guides.FIDELITY]))
    ledger = [f"s{i:03d} | T{i:02d} | screen {i} written" + w * 40 for i in range(1, 41)]
    monkeypatch.setattr(sc, "solo_card", lambda root: ["", "Stage 3 text. " * 150, "", "Your shared layout:",
                                                       "z" * 300, "", "Screens written so far (40):"] + ledger)
    full = sc.card(r, "compact")
    assert sc.u16(full) <= sc.MAX_SOLO_CHARS and len(sc.split_parts(full)) <= sc.CARD_PARTS
    # the work list stays whole, unless it alone outgrows every part (1100; 900 astral): then a pointer ends the card
    assert all(ln in full for ln in wl) or full.endswith("\n" + sc.CARD_REST)
    assert all(ln in full for ln in wl) == ((pad, astral) in ((900, False), (0, True)))
    parts = [sc.part_of(full, k, sc.CARD_PARTS, sc.CARD_WHAT, sc.CARD_REST) for k in (1, 2, 3)]
    assert all(sc.u16(p) <= sc.HOOK_LIMIT for p in parts)


def test_any_text_within_the_budget_fits_the_parts():
    import random
    sc = _sc()
    rnd = random.Random(46)
    for _ in range(300):
        lines, n = [], 0
        while True:
            ln = "".join(rnd.choice("ab c\U0001D11E") for _ in range(rnd.choice([0, 1, 40, 120, 299, 301, 900, 4000])))
            if n + sc.u16(ln) + 1 > sc.MAX_SOLO_CHARS:
                break
            lines.append(ln)
            n += sc.u16(ln) + 1
        text = "\n".join(lines)
        parts = sc.split_parts(text)
        assert len(parts) <= sc.CARD_PARTS and all(sc.u16(p) <= sc.PART_BUDGET for p in parts)


def test_astral_lines_cut_at_a_space_leave_at_most_the_slack():
    """The space step-back counts UTF-16 units, not code points, so astral text leaves at most the slack unused."""
    sc = _sc()
    text = ("\U0001D11E" * 164 + " ") * 200
    text = sc.cut16(text, sc.MAX_SOLO_CHARS - 1)
    parts = sc.split_parts(text)
    assert len(parts) <= sc.CARD_PARTS and all(sc.PART_BUDGET - sc.u16(p) < sc.SPLIT_SLACK for p in parts[:-1])


def test_a_blank_line_at_a_part_start_is_kept():
    sc = _sc()
    text = "x" * sc.PART_BUDGET + "\n\n## Heading"
    p1, p2 = sc.split_parts(text)
    assert p1 == "x" * sc.PART_BUDGET and p2 == "\n## Heading"


def test_bad_task_files_are_red_rows_not_a_crash(tmp_path):
    """check_tasks reads each file itself: invalid JSON, a non-object, and an id that differs from the file name
    are V1 RED rows; the run still finishes and reports."""
    import json  # noqa: PLC0415
    import subprocess  # noqa: PLC0415
    d = tmp_path / "clone" / "tasks"
    d.mkdir(parents=True)
    (tmp_path / "clone" / "config.json").write_text(json.dumps({"base_url": "http://127.0.0.1:9"}))
    (d / "a.json").write_text(json.dumps(_task(id="b")))
    (d / "c.json").write_text("{not json")
    (d / "e.json").write_text("[1]")
    p = subprocess.run([sys.executable, str(HERE.parent / "bench-clone" / "skills" / "validate-benchmark" / "scripts"
                        / "check_tasks.py"), "--quick"], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    out = p.stdout + p.stderr
    assert "Traceback" not in out and p.returncode != 0, out
    assert 'id "b" differs from the file name "a.json"' in out, out
    assert "RED c V1: the task file is not valid JSON" in out, out
    assert any(ln.startswith("RED e V1") for ln in out.splitlines()), out
