"""0.51.3-clean2.6: reading the STATUS.md task inventory (inventory.py). Since clean2.12 the inventory no longer sets
how many tasks a build needs (one full-size task per recorded workflow; test_scoreboard pins that)."""
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import inventory  # noqa: E402


@pytest.mark.parametrize("text,lines,tasks", [
    ("# Status\nState: ACTIVE\n", None, None),                                       # no section: no inventory
    ("## Task inventory\n", 0, 0),                                                    # an empty section is one
    ("## Task inventory\n- a: f001, R1\n- b: f002, R2\n* c: f003, R3\n## Notes\n- not an item\n", 3, 3),
    ("### task inventory (denials)\n- Approve: f010\n- Write off: none: unrecorded: needs a screen\n"
     "- none (twin): same saved outcome as Approve\n- Resubmit: frame f012; record R2 has none of the codes\n", 4, 2),
    ("## Task inventory\nprose line\n  - indented: f1\n\n- after a blank: f2\n# Top\n- outside\n", 1, 1),
    ("## 7. Task Inventory\n### Workflow A\n1. Approve: f010\n2) Deny: f011\n   - a sub-item note\n### Workflow B\n"
     "+ Hold: f020\n- Refer: **none**: no record\n## Notes\n- x\n", 4, 4),                 # a seed reason: a task
    ("**Task inventory**\n| option | frame | record |\n|---|---|---|\n| Approve | f1 | R1 |\n| Deny | f2 | R2 |\n"
     "| Write off | f3 | n/a: not shown in any frame |\n\n## Open questions\n", 3, 2),
    ("## Task inventories\n- A: f1 \u2014 none (unrecorded: needs a screen)\n- B: no task: twin of A\n- C: f3\n", 3, 1),
])
def test_lines_and_task_lines(tmp_path, text, lines, tasks):
    (tmp_path / "STATUS.md").write_text(text)
    got = inventory.lines(tmp_path)
    assert (None if got is None else len(got)) == lines and inventory.task_lines(tmp_path) == tasks


@pytest.mark.parametrize("reason,task", [
    ("no recorded record in the seed shows data that leads to this option.", True),      # c8r denials, 10 of 11 lines
    ("no recorded record in the seed (frame f3) leads to this option.", True),           # a frame named is no reason
    ("only when no data of a recorded kind could lead there on the recorded screens", True),   # the ask's own words
    ("the data never supports it", True),
    ("greyed out on the recorded screen", True),          # prose, even a true screen fact, names no term: a task
    ("not-shown: the recorded list is open with only one option visible", False),
    ("(disabled) greyed out in every frame", False),
    ("fixed: the recorded save always writes a Progress Note", False),
    ("twin: the same saved outcome as Approve", False),
    ("Unrecorded \u2014 needs a screen the recordings do not show", False),
    ("not shown in any frame", False),
    ("not_shown; the list opens with one option", False),
    ("(fixed): no seeded record leads there", True),        # a tag over the seed excuse (review c29c P1-2)
    ("unrecorded / no seed record", True),
    ("twin", True),                                          # a twin naming no other line
    ("twin of Escalate", True),                              # ... or one that is not in the inventory
    ("twin of Approve", False),
    # an option the recorded control lists but no recording picks asks for a task
    ("(unrecorded): listed in the select, but no recording chooses it, so no task exists yet.", True),
    ("(unrecorded): same as above.", True),
    ("(not-shown): offered in the dropdown but never selected", True),
    ("(unrecorded): ditto", True),
    ("(not-shown): the recorded list is open with only one option visible", False),   # its own screen fact stays
    ("(unrecorded): needs the appeal letter screen, which no frame shows", False),
])
def test_only_a_named_screen_fact_keeps_an_option_out(tmp_path, reason, task):
    """The build writes the seed: "no record leads there" means add one; only a fact of the recorded screens, named by
    one of inventory.WHY, keeps an option out, so a model cannot write its way out of a task in free prose."""
    (tmp_path / "STATUS.md").write_text(f"## Task inventory\n- Approve: f1, R1\n- Refer: none: {reason}\n")
    assert inventory.task_lines(tmp_path) == (2 if task else 1)


def test_every_why_term_is_in_the_ask():
    assert all(w in inventory.NONE_ASK for w in inventory.WHY)


def test_no_status_file_is_no_inventory(tmp_path):
    assert inventory.lines(tmp_path) is None and inventory.task_lines(tmp_path) is None


def test_a_status_rewritten_without_the_section_keeps_the_last_count(tmp_path):
    (tmp_path / "clone" / "private").mkdir(parents=True)
    (tmp_path / "STATUS.md").write_text("## Task inventory\n- a: f1\n- b: f2\n- c: none: disabled in every frame\n")
    assert inventory.task_lines(tmp_path, remember=True) == 2
    (tmp_path / "STATUS.md").write_text("State: DONE\n")            # the DONE rewrite drops the section
    assert inventory.lines(tmp_path) is None and inventory.task_lines(tmp_path) == 2


def test_no_fixed_count_text_left_in_the_shipped_tree():
    """The old quota (a fixed number of tasks per recorded workflow) survives nowhere a model reads it or code counts it."""
    import re
    root = HERE.parent / "bench-clone"
    bad = re.compile(r"two (end-to-end |hard |working )?tasks per|second task per|TASKS_PER_FLOW|Second task: none|"
                     r"leads? down the other branch|2 \* len\(flows\)", re.I)
    hits = [f"{p.relative_to(root)}:{i}" for p in root.rglob("*") if p.suffix in (".py", ".md", ".json", ".sh")
            for i, ln in enumerate(p.read_text(errors="replace").splitlines(), 1) if bad.search(ln)]
    assert hits == []


def test_no_task_moves_out_while_a_reach_walk_runs(tmp_path, monkeypatch):
    """A RED task check that a running reach walk may have caused (the walk resets the server) moves nothing."""
    sys.path.insert(0, str(HERE.parent / "bench-clone" / "hooks"))
    import build_hold
    import holds
    tdir = tmp_path / "clone" / "tasks"
    tdir.mkdir(parents=True)
    for t in ("a", "b"):
        (tdir / f"{t}.json").write_text('{"id": "%s", "workflow": "w"}' % t)
    monkeypatch.setattr(build_hold, "_verdicts", lambda r, ts: ({"b": [("walk_golden", "step 3 not found")]}, {},
                                                                {"b": "check_tasks-x.log"}, ["a"]))
    monkeypatch.setattr(build_hold, "PARK_VALIDITY", True)
    monkeypatch.setattr(holds, "check_running", lambda r, pat=None: pat is build_hold.REACH_RUN)
    note, n = build_hold._park(tmp_path, "the close-out")
    assert n == 0 and (tdir / "b.json").exists() and "reach walk" in note and "re-check" not in note
    assert "UNVERIFIED" in (tmp_path / "STATUS.md").read_text()
    monkeypatch.setattr(holds, "check_running", lambda r, pat=None: False)
    note, n = build_hold._park(tmp_path, "the close-out")
    assert n == 1 and not (tdir / "b.json").exists()
