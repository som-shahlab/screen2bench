"""0.49 review fix (S2): compare_sheet counts a resolved page as redirected only when it moved. Synthetic values only."""
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent / "bench-clone" / "skills"
sys.path[:0] = [str(PLUGIN / "clone-from-videos" / "scripts"), str(PLUGIN / "validate-benchmark" / "scripts")]


@pytest.mark.parametrize("asked, landed, moved", [
    ("/plans/gold", "/plans/gold?tab=summary", False), ("/items/7", "/items/7/", False),
    ("/items/7", "/login", True), ("/items/7", "/items/8", True), ("/#/items/7", "/#/login", True),
    ("/#/items/7", "/#/items/7?tab=a", False), ("/items/7", "/items/7#summary", False), ("/#!/items/7", "/#!/login", True),
    ("/", "/#/login", True), ("/items/7", "/items/7#/", False)])
def test_compare_sheet_counts_a_resolved_page_as_redirected_only_when_it_moved(asked, landed, moved):
    import compare_sheet
    base = "http://127.0.0.1:1"
    assert (compare_sheet._page(base + landed) != compare_sheet._page(base + asked)) is moved
