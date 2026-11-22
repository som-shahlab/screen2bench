"""c212 holdfix review (REVIEW_holdfix.md), each watched to fire:

- P0-1: past the finish clock a DONE appended from the shell (printf, echo, python) that says Complete: no and names
  the open item goes through, and the late brand/privacy refusal comes at most twice;
- P1-1: the item may be named anywhere in the DONE section, Open questions included; the guides say to name it;
- P1-2: before the finish clock the brand DONE refusal comes at most 3 times, and a term listed with its frame in
  clone/ui_terms.txt (shipped, so the reviewer sees it) is interface text, not a hit;
- P1-3: the pd_draft guard refuses only a command that can write or remove the draft (or its folder, with its own
  message); reads, copies from it and other commands pass;
- P1-4: the vendor terms are kept in clone/.hooks/, so removing the draft does not clear the brand hold.
No browser, no server, no network. Fixture terms are invented."""
from __future__ import annotations

import pytest

from test_c212_holdfix import VENDOR, _brand_project, hooks  # noqa: F401
from test_c212_holdfix3 import _late


@pytest.mark.parametrize("cmd", [
    "printf 'State: DONE\\nComplete: no (brand term in app/b.js still open)\\n' >> STATUS.md",
    'echo "State: DONE" >> STATUS.md && echo "Complete: no, the brand term is still open" >> STATUS.md',
])
def test_fire_a_late_shell_done_naming_the_item_goes_through(tmp_path, hooks, monkeypatch, cmd):
    import look_guard
    build_hold, holds = hooks
    root = _late(build_hold, holds, monkeypatch, tmp_path)
    (root / "STATUS.md").write_text("State: BUILDING\n")
    monkeypatch.setattr(look_guard, "brief_types", lambda r: True)
    assert look_guard.bash_refusal(cmd, str(root), root) is None, cmd


def test_fire_the_late_brand_refusal_comes_at_most_twice(tmp_path, hooks, monkeypatch):
    build_hold, holds = hooks
    root = _late(build_hold, holds, monkeypatch, tmp_path)
    said = [build_hold.done_refusal(root, "", "State: DONE\nComplete: yes\n") for _ in range(4)]
    assert all(said[:2]) and said[2:] == [None, None], said


def test_fire_the_item_named_under_open_questions_counts(tmp_path, hooks, monkeypatch):
    import guides
    build_hold, holds = hooks
    root = _late(build_hold, holds, monkeypatch, tmp_path)
    text = "State: DONE\nComplete: no: tasks open\n\n## Open questions\n- brand term in app/b.js\n"
    assert build_hold.done_refusal(root, "", text) is None
    assert "privacy or brand item" in guides.DONE_HOW


def test_fire_the_brand_done_refusal_is_capped_before_the_finish(tmp_path, hooks, monkeypatch):
    build_hold, holds = hooks
    root = _brand_project(tmp_path)
    monkeypatch.setattr(build_hold, "privacy_text", lambda r: "")
    said = [build_hold.brand_text(root, "branddone") for _ in range(5)]
    assert all(said[:3]) and said[3:] == ["", ""], said


def test_fire_a_term_listed_as_interface_text_is_not_a_hit(tmp_path, hooks):
    build_hold, _ = hooks
    root = _brand_project(tmp_path)
    assert build_hold.vendor_hits(root)
    (root / "clone" / "ui_terms.txt").write_text(f"{VENDOR} | f12: the toolbar button label\n")
    assert build_hold.vendor_hits(root) == []
    (root / "clone" / "ui_terms.txt").write_text(f"{VENDOR}\n")        # no frame named: not kept
    assert build_hold.vendor_hits(root)


@pytest.mark.parametrize("cmd", [
    "python3 -m json.tool clone/private/pd_draft.json",
    "cp clone/private/pd_draft.json /tmp/bak.json",
    "du -sh clone",
    "cd clone/private && python3 /x/foo.py",
    "bash /x/prep.sh --recordings recordings --clone ./clone",
])
def test_fire_a_command_that_cannot_write_the_draft_passes(tmp_path, cmd):
    import look_guard
    root = _brand_project(tmp_path)
    assert look_guard.bash_refusal(cmd, str(root), root) is None, cmd


def test_removing_the_draft_folder_gets_its_own_message(tmp_path):
    import look_guard
    root = _brand_project(tmp_path)
    why = look_guard.bash_refusal("rm -rf clone/private", str(root), root)
    assert why and "folder" in why


def test_fire_removing_the_draft_does_not_clear_the_brand_hold(tmp_path, hooks):
    build_hold, _ = hooks
    root = _brand_project(tmp_path)
    assert build_hold.vendor_hits(root)                                 # read once: the terms are kept
    (root / "clone" / "private" / "pd_draft.json").unlink()             # e.g. git clean -fdx
    assert build_hold.vendor_hits(root)
