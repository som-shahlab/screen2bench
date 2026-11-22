"""c212 review fixes to the holds' own inputs, each watched to fire:

- the pd_draft.json guard fails closed: any Bash command that names the file (or a glob or folder holding it) and is
  not plainly read-only is refused while the file lists a vendor or product term;
- the file is matched by its resolved, case-folded path or by identity (a symlink, another case, a hard link);
- past the finish clock a DONE goes through only when its own block (the newest State: DONE line to the next heading)
  says Complete: no right after the State line and names the open item as a word;
- the first commit that tracks seed data names the files-only privacy check once.
No browser, no server, no network. Fixture names are invented."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from test_c212_holdfix import (VENDOR, _brand_project, _git, _project, hooks)  # noqa: F401

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bench-clone" / "hooks"))


# ---------------------------------------------------------------- 1: fail closed on Bash
@pytest.mark.parametrize("cmd", [
    "mv clone/private/pd_draft.json clone/private/old.json",
    "cp /dev/null clone/private/pd_draft.json",
    "sed -i '' '/vendors/d' clone/private/pd_draft.json",
    "python3 -c \"import os; os.remove('clone/private/pd_draft.json')\"",
    "find clone/private -name pd_draft.json -delete",
    "rm clone/private/*.json",
    "mv clone/private clone/private2",
    "cd clone/private && mv pd_draft.json x.json",
])
def test_fire_a_bash_command_that_may_change_pd_draft_is_refused(tmp_path, cmd):
    import look_guard
    root = _brand_project(tmp_path)
    assert look_guard.bash_refusal(cmd, str(root), root), cmd


@pytest.mark.parametrize("cmd", [
    "cat clone/private/pd_draft.json",
    "jq 'keys' clone/private/pd_draft.json | head -5",
    "grep -c vendors clone/private/pd_draft.json",
    "python3 -c \"import json; print(len(json.load(open('clone/private/pd_draft.json'))))\"",
    "ls clone/private",
])
def test_a_read_only_look_at_pd_draft_goes_through(tmp_path, cmd):
    import look_guard
    root = _brand_project(tmp_path)
    assert look_guard.bash_refusal(cmd, str(root), root) is None, cmd


# ---------------------------------------------------------------- 2: identity, not spelling
@pytest.mark.parametrize("how", ["case", "symlink", "hardlink"])
def test_fire_pd_draft_is_matched_by_identity(tmp_path, how):
    import look_guard
    root = _brand_project(tmp_path)
    real = root / "clone" / "private" / "pd_draft.json"
    if how == "case":
        other = root / "clone" / "private" / "PD_DRAFT.json"
        if not other.exists():
            pytest.skip("case-sensitive file system")
    elif how == "symlink":
        other = root / "alias.json"
        other.symlink_to(real)
    else:
        other = root / "alias.json"
        os.link(real, other)
    assert look_guard.tool_refusal("Write", {"file_path": str(other), "content": "{}"}, str(root), root), how
    assert look_guard.bash_refusal(f"rm {other.name if how != 'case' else 'clone/private/PD_DRAFT.json'}",
                                   str(root), root), how


# ---------------------------------------------------------------- 3: the close-out reads its own block
def _late(build_hold, holds, monkeypatch, tmp_path):
    root = _brand_project(tmp_path)
    for name in ("floor_open", "tasks_text", "seed_text", "work_text", "_park_hold"):
        monkeypatch.setattr(build_hold, name, lambda *a, **k: None if name in ("floor_open", "_park_hold") else "")
    monkeypatch.setattr(build_hold, "privacy_text", lambda r: "")
    monkeypatch.setattr(holds, "past_finish", lambda *a, **k: (95.0, 100.0))
    return root


@pytest.mark.parametrize("text", [
    "# Status\nThe brand scan ran.\nState: DONE\nComplete: no\n- tasks open\n",              # named outside the block
    "State: DONE\nAll good.\nComplete: no: brand term in app/b.js\n",                        # not right after it
    "State: DONE\nComplete: no: rebranded header\n",                                         # not a whole word
    "State: DONE\nComplete: no: brand\nState: DONE\nComplete: yes\n",                       # the newest block says yes
])
def test_fire_a_late_done_must_name_the_open_item_in_its_own_block(tmp_path, hooks, monkeypatch, text):
    build_hold, holds = hooks
    root = _late(build_hold, holds, monkeypatch, tmp_path)
    assert build_hold.done_refusal(root, "", text), text


def test_a_late_done_naming_the_open_item_on_its_complete_no_line_goes_through(tmp_path, hooks, monkeypatch):
    build_hold, holds = hooks
    root = _late(build_hold, holds, monkeypatch, tmp_path)
    assert build_hold.done_refusal(root, "", "State: DONE\nComplete: no: the brand term in app/b.js is open\n") is None


# ---------------------------------------------------------------- orchestration 11: the files-only check, early
def test_fire_the_first_commit_holding_seed_data_names_the_files_only_privacy_check_once(tmp_path, monkeypatch):
    import guides
    import holds
    import post_tool
    monkeypatch.setattr(holds, "past_finish", lambda *a, **k: None)
    root = _project(tmp_path)
    data = {"tool_name": "Bash", "tool_input": {"command": "git commit -qm shell"}, "cwd": str(root)}
    assert post_tool.fast_privacy_line(root, data) == ""          # no seed data committed yet
    (root / "data").mkdir()
    (root / "data" / "seed.json").write_text("{}")
    _git(root, "add", "-A")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "seed")
    said = [post_tool.fast_privacy_line(root, data) for _ in range(3)]
    assert "--fast" in said[0] and "background" in said[0] and said[1:] == ["", ""], said
    assert "shell and seed commit" in guides.PRIVACY
