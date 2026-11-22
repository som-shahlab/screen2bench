"""c212 gap fixes, each watched to fire:

- a one-word organisation name the recordings show in a payer or vendor column is drafted (pd_draft.json category
  "organisation_word", kept out of the active terms) and, copied into a seed or data file, holds the stop at most
  ORGWORD_CAP times (matched whole-word, case as recorded, in data files only; never a DONE refusal);
- the phi-reviewer runs at most 40 turns.
No browser, no server, no network. Fixture names are invented."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from test_c212_holdfix import _git, _project  # noqa: F401

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent / "bench-clone"
PREP = PLUGIN / "skills" / "trace-recordings" / "scripts" / "prep.py"
HOOKS = PLUGIN / "hooks"
ORG = "Quillmark"   # an invented one-word payer name


def _prep():
    spec = importlib.util.spec_from_file_location("prep_orgword", PREP)
    prep = importlib.util.module_from_spec(spec)
    sys.path[:0] = [str(PREP.parent), str(PREP.parents[2] / "verify-benchmark" / "scripts")]
    spec.loader.exec_module(prep)
    return prep


WORDS = {"f1": [["Patient", 10, 100, 70, 116], ["Payer", 300, 100, 345, 116], ["Status", 520, 100, 570, 116],
                [ORG, 300, 130, 380, 146], ["Pending", 520, 130, 580, 146],
                ["Active", 300, 160, 350, 176], ["Zentrava Mutual", 300, 190, 420, 206]]}


def test_fire_a_one_word_payer_cell_is_drafted_as_a_data_only_organisation_word():
    prep = _prep()
    texts = {fid: "\n".join(t for t, _ in prep.lines_of(w)) for fid, w in WORDS.items()}
    found = prep.pd_terms(texts, WORDS)
    words = {e["term"]: e for e in found.values() if e["cat"] == "organisation_word"}
    assert ORG in words, sorted(found)
    assert "Active" not in words and "Pending" not in words          # a status word is never one
    assert all(e.get("review") for e in words.values())              # never an active term (no scrub, no coverage cut)
    assert "Zentrava Mutual" in {e["term"] for e in found.values() if e["cat"] == "organisations"}


def _seed_project(tmp_path: Path, where: str) -> Path:
    root = _project(tmp_path)
    (root / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "private" / "pd_draft.json").write_text(json.dumps(
        {ORG: {"category": "organisation_word", "frames": 2, "first_frame": "f1", "review": True}}))
    (root / "data").mkdir()
    if where == "seed":
        (root / "data" / "seed.json").write_text(json.dumps({"payers": [{"name": ORG}]}))
    elif where == "ui":
        (root / "app" / "header.js").write_text(f"// {ORG} label\n")
        (root / "data" / "seed.json").write_text(json.dumps({"payers": [{"name": "Brindlecove"}]}))
    else:   # lower case in seed: another word, not the recorded name
        (root / "data" / "seed.json").write_text(json.dumps({"note": ORG.lower()}))
    _git(root, "add", "-A")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "seed")
    return root


@pytest.fixture
def hooks(monkeypatch):
    monkeypatch.delenv("BENCH_CLONE_BUILD_HOLD", raising=False)
    sys.path.insert(0, str(HOOKS))
    import build_hold
    import holds
    monkeypatch.setattr(holds, "past_finish", lambda *a, **k: None)
    return build_hold, holds


def test_fire_a_recorded_one_word_organisation_copied_into_seed_holds_the_stop_twice(tmp_path, hooks):
    build_hold, _ = hooks
    root = _seed_project(tmp_path, "seed")
    said = [build_hold.orgword_stop(root) for _ in range(4)]
    assert all("data/seed.json" in x for x in said[:2]) and said[2:] == ["", ""], said
    assert ORG not in said[0]                                        # never a value, only places
    assert build_hold.done_refusal(root, "", "State: DONE\n") is None or "one-word" not in (
        build_hold.done_refusal(root, "", "State: DONE\n") or "")   # never a DONE refusal


@pytest.mark.parametrize("where", ["ui", "case"])
def test_an_interface_label_or_another_case_is_not_a_seed_hit(tmp_path, hooks, where):
    build_hold, _ = hooks
    assert build_hold.orgword_stop(_seed_project(tmp_path, where)) == ""


def test_the_phi_reviewer_runs_at_most_40_turns():
    head = (PLUGIN / "agents" / "phi-reviewer.md").read_text().split("---")[1]
    assert "maxTurns: 40" in head


def test_the_stop_hook_says_the_organisation_word_hold(tmp_path, hooks):
    import stop_nudge
    root = _seed_project(tmp_path, "seed")
    assert "data/seed.json" in stop_nudge._solo_stop(root, {"transcript_path": ""})
