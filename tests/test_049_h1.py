"""A build unit (fanout brief line `bench-clone unit: build-<g>`) is held at SubagentStop while screen types of
its group have no code (holds.type_status) and the run has room (build_hold.room_state); at most 3 holds, never a hold
again without a commit since the last one; every other subagent, a non-clone folder and bad input stop silently."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
HOOK = BC / "hooks" / "subagent_stop.py"
sys.path.insert(0, str(BC / "skills" / "clone-from-videos" / "scripts"))
sys.path.insert(0, str(BC / "hooks"))

TYPES = [f"T{k:02d}" for k in range(1, 13)]


def git(r, *a):
    return subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", *a], cwd=r, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def proj(tmp_path):
    r = tmp_path / "ws"
    pv = r / "clone" / "private"
    (pv / "brief").mkdir(parents=True)
    (pv / "fanout").mkdir()
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    (pv / "brief.md").write_text("".join(f"- {t} · workflow · 1 screen(s) · x\n" for t in TYPES))
    for k, t in enumerate(TYPES, 1):
        (pv / "brief" / f"{t}.md").write_text(f"# {t}: x, 1 recorded screen(s): s{k:03d}\n")
    (pv / "fanout" / "groups.json").write_text(json.dumps({"g1": TYPES[:10], "g2": TYPES[10:]}))
    (r / "app" / "screens").mkdir(parents=True)
    git(r, "init", "-q")
    git(r, "commit", "-q", "--allow-empty", "-m", "init")
    return r


def room(r, on=True):
    f = r / ".budget.json"
    if on:   # minute 10 of 100, $1 of $20: far from the close-out, so the room is open
        f.write_text(json.dumps({"spent_usd": 1.0, "cap_usd": 20.0, "minutes": 10, "cap_min": 100}))
    elif f.exists():
        f.unlink()


def transcript(r, unit="build-g1", name="agent.jsonl"):
    p = r.parent / name
    lines = [{"type": "user", "message": {"content": "Read /x/build-g1.md and do exactly what it says"}}]
    if unit:
        lines.append({"type": "user", "message": {"content": [{"type": "tool_result", "content":
                      f"     1\tbench-clone unit: {unit}\n     2\t# Unit {unit} (build) in {r}\n"}]}})
    p.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    return p


def build(r, types):
    (r / "app" / "screens" / "g1.js").write_text("".join(f"// {t}\nbench.screen({{}});\n" for t in types))


def stop(r, tp=None, raw=None, key="agent_transcript_path"):
    inp = raw if raw is not None else json.dumps({"hook_event_name": "SubagentStop", "cwd": str(r),
                                                  "transcript_path": str(r.parent / "lead.jsonl"),
                                                  key: str(tp), "agent_id": "a1", "stop_hook_active": False})
    p = subprocess.run([sys.executable, str(HOOK)], input=inp, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout) if p.stdout.strip() else None


def test_build_unit_with_unbuilt_group_types_and_room_is_held_naming_them(proj):
    room(proj)
    build(proj, ["T01", "T02"])
    out = stop(proj, transcript(proj))
    assert out and out["decision"] == "block"
    why = out["reason"]
    assert "T03" in why and "T10" in why and "and 0 more" not in why
    assert "T01" not in why and "T02" not in why   # built
    assert "T11" not in why   # another group's type
    # at most 8 named, then "and N more" (8 open types: T03..T10)
    build(proj, ["T01"])   # 9 open: T02..T10
    holds_file = proj / "clone" / ".hooks" / "holds.json"
    holds_file.unlink()
    out = stop(proj, transcript(proj))
    assert "and 1 more" in out["reason"]
    assert "decide open questions yourself (a recorded screen is the answer; a record or field the seed lacks goes under `seed` in your report with field, screen and frame, while the screen " \
           "renders the value the frame shows; never edit server.py or data/), build these, commit with commit_units.sh, then stop" in out["reason"]
    assert len(out["reason"]) <= 2000
    assert "bench-clone unit:" not in out["reason"]   # the reason never reads as a unit brief


def test_without_agent_transcript_path_the_stop_goes_through(proj):
    room(proj)
    tp = transcript(proj)   # transcript_path is the lead's transcript: never read as the subagent's
    inp = json.dumps({"cwd": str(proj), "transcript_path": str(tp), "agent_id": "a1"})
    assert stop(proj, raw=inp) is None


def test_all_group_types_built_is_allowed(proj):
    room(proj)
    build(proj, TYPES[:10])
    assert stop(proj, transcript(proj)) is None


def test_no_room_is_allowed(proj):
    room(proj, on=False)
    assert stop(proj, transcript(proj)) is None


def test_at_most_three_holds_per_unit(proj):
    room(proj)
    tp = transcript(proj)
    for k in range(3):
        assert stop(proj, tp)["decision"] == "block"
        git(proj, "commit", "-q", "--allow-empty", "-m", "unit:build-g1")   # a commit after every hold
    assert stop(proj, tp) is None


def test_no_commit_since_the_last_hold_is_allowed(proj):
    room(proj)
    tp = transcript(proj)
    git(proj, "commit", "-q", "--allow-empty", "-m", "unit:build-g1")   # committed before the first hold
    assert stop(proj, tp)["decision"] == "block"
    git(proj, "commit", "-q", "--allow-empty", "-m", "unit:build-g2")   # another unit's commit does not count
    assert stop(proj, tp) is None


@pytest.mark.parametrize("unit", ["fix-g1", "task-1", "privacy", None])
def test_fix_task_privacy_or_non_unit_subagent_is_allowed(proj, unit):
    room(proj)
    assert stop(proj, transcript(proj, unit)) is None


@pytest.mark.parametrize("raw", ["", "{not json", "[]", json.dumps({"cwd": 5, "agent_transcript_path": 3})])
def test_malformed_input_is_allowed_silently(raw):
    p = subprocess.run([sys.executable, str(HOOK)], input=raw, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0 and p.stdout == ""


def test_outside_a_clone_project_is_allowed(tmp_path):
    tp = tmp_path / "t.jsonl"
    tp.write_text(json.dumps({"content": "bench-clone unit: build-g1"}) + "\n")
    assert stop(tmp_path, tp) is None


def test_hooks_json_registers_the_subagent_stop_hook():
    h = json.loads((BC / "hooks" / "hooks.json").read_text())["hooks"]
    cmds = [x["command"] for e in h.get("SubagentStop", []) for x in e["hooks"]]
    assert any("hooks/subagent_stop.py" in c for c in cmds)


def test_every_fanout_build_and_fix_brief_starts_with_the_unit_line(tmp_path):
    import fanout
    types = {"T01": {"workflow": True, "screens": ["s001"]}}
    for unit, fix in (("build-g1", False), ("fix-g1", True)):
        text = fanout.brief(tmp_path, unit, ["T01"], types, {}, {"s001": "/a"}, 9121, fix, None, {}, {})
        assert text.splitlines()[0] == f"bench-clone unit: {unit}"
        assert text.splitlines()[1] == f"# Unit {unit} ({'fix' if fix else 'build'}) in {tmp_path}"


def test_unit_of_takes_the_first_valid_unit_line(tmp_path):
    import subagent_stop
    p = tmp_path / "t.jsonl"
    p.write_text(json.dumps({"content": "README row: `bench-clone unit: build-<g>`"}) + "\n"
                 + json.dumps({"content": "     1\tbench-clone unit: build-g1"}) + "\n")
    assert subagent_stop.unit_of(str(p)) == "build-g1"
    p.write_text(json.dumps({"content": "bench-clone unit: build-g<k>\n     1\tbench-clone unit: build-g2"}) + "\n")
    assert subagent_stop.unit_of(str(p)) == "build-g2"
    # the first valid line decides: a fix unit that later reads a build brief is not a build unit
    p.write_text(json.dumps({"content": "bench-clone unit: fix-g1\nbench-clone unit: build-g2"}) + "\n")
    assert subagent_stop.unit_of(str(p)) == ""


def test_a_type_with_code_that_shows_too_little_is_named_apart_and_never_held_on(proj):
    room(proj)
    # T03 has its marker but none of its recorded strings: built, thin (type_status "unbuilt"), not "no code"
    (proj / "clone" / "private" / "brief" / "T03.md").write_text("# T03\n'Claim summary' 'Payer name' 'Submit now'\n")
    build(proj, ["T01", "T02", "T03"])
    why = stop(proj, transcript(proj))["reason"]
    no_code = why.split("have no code yet: ", 1)[1].split(".", 1)[0]
    assert "T04" in no_code and "T03" not in no_code
    assert "T03" in why.split("have no code yet: ", 1)[1]   # mentioned in its own group
    assert len(why) <= 2000
    (proj / "clone" / ".hooks" / "holds.json").unlink()
    build(proj, TYPES[:10])   # every type has code; T03 is still thin: no hold
    assert stop(proj, transcript(proj)) is None


def test_a_unit_the_hold_lets_go_releases_its_claim(proj):
    room(proj)
    claims = proj / ".git" / "bench-units" / "claims"
    claims.mkdir(parents=True)
    (claims / "build-g1").write_text("1\napp/screens/g1.js\n")
    tp = transcript(proj)
    assert stop(proj, tp)["decision"] == "block"
    assert (claims / "build-g1").is_file()   # held: the builder still owns its files
    assert stop(proj, tp) is None            # no commit since the hold: let go
    assert not (claims / "build-g1").exists() and (claims / ".released-build-g1").is_file()
