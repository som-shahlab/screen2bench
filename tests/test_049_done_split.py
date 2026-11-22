"""The playbook goes out in RULES_PARTS SessionStart outputs, split near PART_BUDGET inside a line; the Done
paragraph (guides.DONE through guides.DONE_HOW, one line of SKILL.md step 10) is never split between two outputs, so
whatever an edit to an earlier step does to its length, one output carries the whole definition. (A split inside
DONE_HOW would end part 1 on "...list what" and start part 2 on "you did not verify ..." under its own header.)
"""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1] / "bench-clone" / "hooks"
sys.path.insert(0, str(HOOKS))
import guides  # noqa: E402
import session_context as sc  # noqa: E402


def _solo(tmp_path):
    r = tmp_path / "ws"
    (r / "clone" / "private").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo", "budget_min": 120}))
    (r / "clone" / "private" / "build_start").write_text(f"{time.time() - 60:.0f}\n")
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    return r


@pytest.mark.parametrize("pad", range(0, 2400, 61))
def test_a_longer_step_never_splits_the_done_paragraph(tmp_path, monkeypatch, pad):
    rules = sc.skill_rules()
    nine = next(i for i, ln in enumerate(rules) if ln.startswith("9. "))
    longer = list(rules)
    longer[nine] += " " + ("x" * 9 + " ") * (pad // 10) + "y" * (pad % 10)
    monkeypatch.setattr(sc, "skill_rules", lambda: longer)
    r = _solo(tmp_path)
    outs = [sc.rules_card(r, k) for k in range(1, sc.RULES_PARTS + 1)]
    assert all(sc.u16(o) <= sc.HOOK_LIMIT for o in outs)
    flat = [" ".join(o.split()) for o in outs]
    assert any(guides.DONE in f and guides.DONE_HOW in f for f in flat)
    assert longer[-1].strip() in outs[-1]   # nothing left out: the playbook's last line reaches the last output


def test_a_kept_string_moves_whole_to_the_next_part():
    text = "a " * 40 + "KEEP THIS TOGETHER" + " b" * 40
    parts = sc.split_parts(text, budget=90, keep=("KEEP THIS TOGETHER",))
    assert any("KEEP THIS TOGETHER" in p for p in parts) and all(sc.u16(p) <= 90 for p in parts)
    assert "".join(parts) == text
