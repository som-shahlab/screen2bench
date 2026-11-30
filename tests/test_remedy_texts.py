"""A4/A8/V7 remedy texts: grade a decision exactly, never loosen a text eval, name a field without its colon."""
from pathlib import Path

import pytest

WG = (Path(__file__).resolve().parents[1] / "bench-clone/skills/validate-benchmark/scripts/walk_golden.py").read_text()


@pytest.mark.parametrize("gone,present", [
    ("compare with lower()/norm()", "never loosen the eval"),
    (None, "without the colon: agents and evals find a field by that exact name"),   # fix-A rewording
])
def test_remedy_text(gone, present):
    if gone:
        assert gone not in WG
    assert present in WG
