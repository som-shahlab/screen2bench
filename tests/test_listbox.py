"""The golden replay drives an in-page dropdown (a builder-made role=listbox) and proves the pick took effect (a
click that chose nothing fails the walk); a native <select> still works through type-ahead."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bench-clone" / "skills" / "validate-benchmark" / "scripts"))
pw_api = pytest.importorskip("playwright.sync_api")
import bench_common  # noqa: E402
import walk_golden  # noqa: E402

CFG = {**bench_common.DEFAULTS, "base_url": "http://x.test", "agent_actions": []}
OPTS = "".join(f'<li role="option">Opt {i}</li>' for i in range(30))


def inpage(works: bool) -> str:
    pick = "b.textContent = e.target.textContent;" if works else ""
    return (f'<button id="b" role="combobox" aria-label="Category">-</button>'
            f'<ul id="l" role="listbox" hidden style="max-height:120px;overflow:auto;margin:0">{OPTS}</ul>'
            '<script>const b = document.getElementById("b"), l = document.getElementById("l");'
            'b.onclick = () => { l.hidden = !l.hidden; };'
            f'l.onclick = e => {{ {pick} l.hidden = true; }};</script>')


@pytest.fixture(scope="module")
def browser():
    with pw_api.sync_playwright() as pw:
        b = pw.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    pg = browser.new_page(viewport={"width": 1280, "height": 720})
    yield pg
    pg.close()


def load(page, body: str) -> None:
    page.route("http://x.test/**", lambda r: r.fulfill(content_type="text/html", body=f"<html><body>{body}</body></html>"))
    page.goto("http://x.test/")


@pytest.mark.parametrize("works,option", [(True, "Opt 2"), (True, "Opt 20"), (False, "Opt 2")],
                         ids=["picks", "picks-inside-the-scrolled-list", "a-click-that-chooses-nothing-fails"])
def test_a_select_step_on_an_in_page_list_fails(page, works, option):
    """A Playwright `select` acts only on a native <select>, so the walk fails one on any other control
    (an in-page list is walked as two clicks), whether or not the list would pick."""
    load(page, inpage(works))
    r = walk_golden.do_step(page, {"select": "Category", "option": option}, CFG)
    assert r["ok"] is False and "native <select>" in str(r), r


def test_a_native_select_still_picks_by_type_ahead_with_no_red(page):
    load(page, '<label for="c">Category</label><select id="c"><option value="">-</option>'
               '<option value="b">Billing</option><option value="r">Referral</option></select>')
    r = walk_golden.do_step(page, {"select": "Category", "option": "Referral"}, CFG)
    assert r["ok"] and r.get("native"), r
    assert page.locator("#c").input_value() == "r"
    assert not hasattr(walk_golden, "native_exempt")


def test_the_template_no_longer_rewrites_selects():
    t = HERE.parent / "bench-clone" / "skills" / "build-environment" / "assets" / "app-template" / "app"
    assert "listbox.js" not in (t / "index.html").read_text() and not (t / "listbox.js").exists()
