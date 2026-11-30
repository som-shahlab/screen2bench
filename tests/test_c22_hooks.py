"""c22 hooks: the PHI holds are gone and the gates hold takes the privacy hold's exact slot, each watched to fire.

- gates_text refuses DONE, uncapped before the finish clock, while no finished gates.py or full quick_check result
  exists for exactly HEAD (a dirty or --fast result, or one on an ancestor with a notes-only commit since, never covers
  it), or while that result has server, check_env or ship RED or missing (a WARN passes);
- past the finish clock a DONE whose Complete: no names the gates item goes through, and "latedone" is shared;
- no brand, orgword, privacy guide, files-only privacy line, pd_draft guard or phi-reviewer item survives, and no
  model-facing hold text names privacy, brand, orgword, surrogate, PHI, personal data or pool;
- the survivors keep working: the seed hold (SEED_CAP), the shell unit's seed checks and git-failure RED, the
  recorded-image copy refusal, and the reminder's DONE offer once items 3 and 4 are done.
No browser, no server, no network. Fixture names are invented."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
HOOKS = HERE.parent / "bench-clone" / "hooks"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(HERE.parent / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
sys.path.insert(0, str(HERE))
from test_look_guard import root as look_root  # noqa: E402,F401  (the look_guard clone fixture)

import build_hold  # noqa: E402
import holds  # noqa: E402

SEED_TEXT = build_hold.seed_text   # the real one: the fixture quiets it for the gates tests
HIDING = re.compile(r"privacy|brand|orgword|surrogate|\bPHI\b|personal[ -]data|\bpool\b|phi-reviewer", re.I)
GATES = pytest.mark.gates_hold


def _git(root: Path, *a: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=root, capture_output=True,
                          text=True, check=True).stdout.strip()


@pytest.fixture
def proj(tmp_path, monkeypatch):
    """A solo clone with one commit; every other DONE branch is quiet, so only the gates hold can refuse."""
    monkeypatch.delenv("BENCH_CLONE_BUILD_HOLD", raising=False)
    root = tmp_path / "p"
    (root / "clone").mkdir(parents=True)
    (root / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    (root / "app").mkdir()
    (root / "app" / "a.js").write_text("// T01\n")
    (root / ".gitignore").write_text("clone/evidence/\nclone/private/\nclone/.hooks/\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "x")
    for name in ("floor_open", "tasks_text", "seed_text", "work_text", "_park_hold"):
        monkeypatch.setattr(build_hold, name, lambda *a, _n=name, **k: None if _n in ("floor_open", "_park_hold") else "")
    monkeypatch.setattr(build_hold, "closeout_given", lambda r: False)
    monkeypatch.setattr(holds, "past_finish", lambda *a, **k: None)
    return root


def _result(root: Path, kind: str = "gates", steps: dict | None = None, tag: str | None = None, json_too: bool = True,
            **extra) -> Path:
    """clone/evidence/<kind>-<tag>.txt and .json in gates.py's and quick_check's schema."""
    head = _git(root, "rev-parse", "--short=7", "HEAD")
    tag = tag or head
    steps = {"check_env": "GREEN", "ship": "GREEN"} if steps is None else steps
    ev = root / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    verdict = "GREEN" if all(v == "GREEN" for v in steps.values()) else "RED"
    (ev / f"{kind}-{tag}.txt").write_text("\n".join(f"{k}: {v}" for k, v in steps.items())
                                          + f"\nRESULT: {verdict} head {tag}\n")
    if json_too:
        (ev / f"{kind}-{tag}.json").write_text(json.dumps({
            "verdict": verdict, "head": head, "tag": tag, "dirty": tag.endswith("-dirty"),
            "steps": {k: {"verdict": v, "lines": []} for k, v in steps.items()}, **extra}))
    return ev


def _done(root: Path, text: str = "State: DONE\n") -> str | None:
    return build_hold.done_refusal(root, "", text)


# ---------------------------------------------------------------- the gates hold (privacy_text's slot)
@GATES
def test_fire_no_gates_result_on_head_refuses_done(proj):
    why = _done(proj)
    assert why and "no gates result on this commit" in why and "gates.py" in why, why


@GATES
def test_fire_a_dirty_result_alone_never_covers_head(proj):
    _result(proj, tag=_git(proj, "rev-parse", "--short=7", "HEAD") + "-dirty")
    assert "no gates result on this commit" in (_done(proj) or "")


@GATES
@pytest.mark.parametrize("kind", ["gates", "quick"])
def test_a_finished_green_full_result_on_head_lets_done_through(proj, kind):
    _result(proj, kind)
    assert _done(proj) is None


@GATES
def test_fire_a_result_on_an_ancestor_never_covers_a_notes_only_commit(proj):
    import stage
    _result(proj)
    (proj / "STATUS.md").write_text("notes\n")
    _git(proj, "add", "STATUS.md")
    _git(proj, "commit", "-qm", "notes")
    assert stage.gates_cover(proj) is not None   # the lenient cover the work list keeps would accept it
    assert "no gates result on this commit" in (_done(proj) or "")


@GATES
@pytest.mark.parametrize("how", ["fast-name", "fast-flag"])
def test_fire_a_fast_quick_check_is_no_full_result(proj, how):
    head = _git(proj, "rev-parse", "--short=7", "HEAD")
    if how == "fast-name":
        _result(proj, "quick", tag=f"{head}-fast", fast=True)
    else:
        _result(proj, "quick", fast=True)
    assert _done(proj), how


@GATES
@pytest.mark.parametrize("how", ["no-json", "other-head", "no-verdict"])
def test_fire_an_unfinished_result_refuses_as_not_finished(proj, how):
    ev = _result(proj, json_too=how != "no-json")
    head = _git(proj, "rev-parse", "--short=7", "HEAD")
    if how != "no-json":
        d = json.loads((ev / f"gates-{head}.json").read_text())
        d.update({"head": "0000000"} if how == "other-head" else {"verdict": ""})
        (ev / f"gates-{head}.json").write_text(json.dumps(d))
    why = _done(proj) or ""
    assert "has not finished" in why and "run_in_background" in why, why


@GATES
@pytest.mark.parametrize("steps,named", [
    ({"check_env": "GREEN", "ship": "RED"}, "ship RED"),
    ({"server": "RED", "ship": "GREEN"}, "server RED"),
    ({"check_env": "GREEN"}, "ship not run"),
])
def test_fire_a_hard_gate_not_green_refuses_with_no_cap_before_the_finish(proj, steps, named):
    _result(proj, steps=steps)
    said = [_done(proj) for _ in range(10)]
    assert all(said) and all(named in s for s in said), said[0]


@GATES
@pytest.mark.parametrize("steps", [{"check_env": "WARN", "ship": "GREEN"}, {"check_env": "GREEN", "ship": "WARN"},
                                   {"server": "WARN", "check_env": "GREEN", "ship": "GREEN"}])
def test_a_warn_on_a_hard_gate_lets_done_through(proj, steps):
    """c19 never held DONE on check_env; a WARN must not trap a healthy build (lead decision 11-23)."""
    _result(proj, steps=steps)
    assert _done(proj) is None


@GATES
def test_the_server_step_absent_with_check_env_green_is_a_pass(proj):
    _result(proj, steps={"check_env": "GREEN", "ship": "GREEN", "walk_golden": "RED"})
    assert _done(proj) is None


@GATES
def test_fire_past_the_finish_a_done_naming_the_gates_item_goes_through(proj, monkeypatch):
    _result(proj, steps={"check_env": "GREEN", "ship": "RED"})
    monkeypatch.setattr(holds, "past_finish", lambda *a, **k: (95.0, 100.0))
    assert _done(proj, "State: DONE\nComplete: yes\n"), "Complete: yes past the finish is refused"
    assert _done(proj, "State: DONE\nComplete: no: the gates check is RED (ship)\n") is None


@GATES
def test_fire_latedone_is_shared_and_caps_the_late_gates_refusal(proj, monkeypatch):
    monkeypatch.setattr(holds, "past_finish", lambda *a, **k: (95.0, 100.0))
    holds.bump(proj, "latedone")                 # one late refusal already given (tasks emptied shares the key)
    assert _done(proj) and holds.count(proj, "latedone") == build_hold.LATE_REFUSE_CAP
    assert _done(proj) is None                   # the shared cap is spent: the late DONE goes through


@GATES
def test_fire_a_late_shell_done_naming_the_gates_item_goes_through(proj, monkeypatch):
    import look_guard
    monkeypatch.setattr(holds, "past_finish", lambda *a, **k: (95.0, 100.0))
    monkeypatch.setattr(look_guard, "brief_types", lambda r: {"T01": True})
    (proj / "STATUS.md").write_text("State: BUILDING\n")
    cmd = "printf 'State: DONE\\nComplete: no (gates not run on HEAD)\\n' >> STATUS.md"
    assert look_guard.bash_refusal(cmd, str(proj), proj) is None
    assert look_guard.bash_refusal("echo 'State: DONE' >> STATUS.md", str(proj), proj)


# ---------------------------------------------------------------- what is gone
def test_fire_no_hiding_hold_or_guard_survives():
    import guides
    import look_guard
    import post_tool
    import subagent_stop
    gone = {build_hold: ("brand_stop", "brand_text", "orgword_stop", "vendor_hits", "privacy_text", "VENDOR_CAT",
                         "DATA_FILE", "BRAND_WORDS", "PRIVACY_WORDS"),
            guides: ("PRIVACY",), post_tool: ("fast_privacy_line",),
            look_guard: ("pd_draft_refusal", "pd_draft_bash", "PD_DRAFT"),
            subagent_stop: ("pool_reason", "pool_lines", "POOL_FIX", "seed_files")}
    left = [f"{m.__name__}.{n}" for m, ns in gone.items() for n in ns if hasattr(m, n)]
    assert left == [], left
    assert "phi-reviewer" not in holds.REVIEW_AGENTS


@GATES
def test_fire_no_model_facing_hold_text_names_hiding(proj, monkeypatch):
    import agent_guard
    import guides
    import look_guard
    import scoreboard
    import session_context
    import subagent_stop
    import worklist
    texts = [guides.DONE, guides.DONE_HOW, guides.FIDELITY, guides.TASKS, guides.finish_text(proj),
             holds.finish_text(95.0, 100.0, proj), session_context.AGENTS_LINE, look_guard.COPY_WHY,
             agent_guard.NO_HOOKS, agent_guard.NO_ANSWER, build_hold.gates_text(proj)]
    _result(proj, steps={"check_env": "GREEN", "ship": "RED"})
    import stage
    if not hasattr(stage, "SHIP_STEP"):   # the shared contract (BRIEF_impl 1) until stage.py's rename is merged
        monkeypatch.setattr(stage, "FINISH_STEPS", ("server", "check_env", "ship", "request_check"))
        monkeypatch.setattr(stage, "ALWAYS", ("check_env", "ship"))
    texts += [build_hold.gates_text(proj), "; ".join(worklist.gates(proj)),
              worklist.reviews(proj, has_tasks=True)["detail"]]
    monkeypatch.setattr(scoreboard, "seed_gap", lambda r, h: {"n": 2, "file": "seed-x.json"})
    texts.append(SEED_TEXT(proj))
    monkeypatch.setattr(subagent_stop, "shell_checks", lambda r, u: ["seed: x"])
    monkeypatch.setattr(subagent_stop, "last_commit", lambda r, u: _git(proj, "rev-parse", "HEAD"))
    monkeypatch.setattr(subagent_stop, "entry_screen", lambda r: "")
    texts.append(subagent_stop.shell_reason(proj, "build-shell"))
    hits = [(t[:80], m.group()) for t in texts for m in [HIDING.search(t or "")] if m]
    assert all(texts[-2:]) and hits == [], hits


# ---------------------------------------------------------------- the survivors
def test_the_seed_hold_keeps_its_cap_and_says_copy_from_the_recorded_records(proj, monkeypatch):
    import scoreboard
    monkeypatch.setattr(scoreboard, "seed_gap", lambda r, h: {"n": 3, "file": "seed-x.json"})
    monkeypatch.setattr(build_hold, "TASKS_GAP_S", 0)
    said = [SEED_TEXT(proj) for _ in range(3)]
    assert said[0] and "copied from the recorded records" in said[0] and "refusal 1 of 2" in said[0], said[0]
    assert said[1] and said[2] == "", said


def test_fire_the_shell_checks_fail_closed_on_git_with_their_own_name(tmp_path):
    import subagent_stop
    red = subagent_stop.shell_checks(tmp_path, "build-shell")   # no git repo: the unit's commits cannot be listed
    assert red and red[0].startswith("git: could not list the files your commits wrote"), red


def test_the_recorded_image_copy_refusal_stays(look_root):
    import look_guard
    why = look_guard.bash_refusal("cp clone/frames/v1/f1.jpg app/hero.jpg", str(look_root), look_root)
    assert why == look_guard.COPY_WHY and "pasted frame is no rebuilt screen" in why


def test_fire_the_reminder_offers_done_only_once_items_3_4_and_5_are_done(proj, monkeypatch):
    """c19's offer waited on items 3, 4 and 5 (item 5: critics, validator, task critic; c22 drops only its privacy
    reviewer), so item 5 open still holds the offer back."""
    import worklist
    its = [{"n": n, "title": n, "done": n in ("1", "2a", "2b", "3", "4"), "detail": ""} for n in
           ("1", "2a", "3", "2b", "4", "5")]
    monkeypatch.setattr(worklist, "items", lambda r: its)
    monkeypatch.setattr(worklist, "render", lambda r, i=None: "- 5 open")
    assert "write State: DONE now" not in worklist.reminder(proj)
    its[-1]["done"], its[0]["done"] = True, False   # item 1 open keeps a reminder; it is no part of the offer
    assert "write State: DONE now" in worklist.reminder(proj)
