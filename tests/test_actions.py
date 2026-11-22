"""hover / drag: golden steps, the scripted agent, the model action grammar, and the agent_actions gate."""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import test_check_scripts  # noqa: E402,F401  (puts the scripts dir on sys.path)
import run_episode  # noqa: E402
import walk_golden  # noqa: E402

PAGE = """<style>div[role=button]{display:inline-block;width:120px;height:40px;margin:20px;border:1px solid}</style>
<button id=info onmouseenter="document.getElementById('tip').hidden=false">Info</button>
<p id=tip hidden>Due Friday</p>
<div role=button tabindex=0 id=card>Card A</div><div role=button tabindex=0 id=done>Done column</div>
<script>let held = false, moves = 0;
card.onmousedown = () => { held = true; moves = 0; };
document.onmousemove = () => { if (held) moves++; };
document.onmouseup = e => { if (held && moves > 1 && document.elementFromPoint(e.clientX, e.clientY).id === 'done')
  document.body.dataset.dropped = 'A'; held = false; };</script>"""
CFG = {"zoom": 1, "min_target_px": 16, "agent_actions": ["hover", "drag"]}
HOVER, DRAG = {"hover": "Info"}, {"drag": "Card A", "to": "Done column"}


def _page():
    pw, browser = walk_golden.open_browser()
    page = browser.new_page(viewport={"width": 800, "height": 400})
    page.set_content(PAGE)
    return pw, browser, page


def test_golden_hover_and_drag_and_gate():
    pw, browser, page = _page()
    try:
        assert walk_golden.do_step(page, HOVER, CFG)["ok"] and page.is_visible("#tip")
        assert walk_golden.do_step(page, DRAG, CFG)["ok"] and page.get_attribute("body", "data-dropped") == "A"
        page.set_content(PAGE)
        for step, kind in ((HOVER, "hover"), (DRAG, "drag")):  # not offered to agents: the golden step fails
            r = walk_golden.do_step(page, step, {**CFG, "agent_actions": []})
            assert not r["ok"] and f'"{kind}" is not in clone/config.json agent_actions' in r["error"], r
        assert not page.is_visible("#tip") and page.get_attribute("body", "data-dropped") is None
    finally:
        browser.close()
        pw.stop()


def test_scripted_agent_emits_and_executes_hover_and_drag():
    pw, browser, page = _page()
    try:
        agent = run_episode.ScriptedAgent([HOVER, DRAG], 1.0, 16)
        acts = []
        for i in range(3):  # act, execute, act: the hover's tooltip moves the cards the drag then targets
            acts.append(json.loads(agent.act(page, b"", i, [])[0])["action"])
            if acts[-1]["type"] != "done":
                run_episode.execute(page, acts[-1])
        assert [a["type"] for a in acts] == ["hover", "drag", "done"], acts
        assert page.is_visible("#tip") and page.get_attribute("body", "data-dropped") == "A"
    finally:
        browser.close()
        pw.stop()


def test_model_grammar():
    p = lambda raw: run_episode.parse_action(raw, 800, 400)
    assert p("Thought: see the due date\nAction: hover(10, 20)")[0] == {"type": "hover", "x": 10, "y": 20}
    assert p("Action: drag(1, 2, 300, 40)")[0] == {"type": "drag", "x": 1, "y": 2, "x2": 300, "y2": 40}
    assert p('{"action": {"type": "drag", "x": 1, "y": 2, "x2": 3, "y2": 4}}')[0]["x2"] == 3
    assert "outside" in p("Action: drag(1, 2, 900, 40)")[2] and "non-numeric" in p("Action: drag(1, 2)")[2]
    task = {"goal": "g", "max_steps": 5}
    plain = run_episode.system_prompt(task, 800, 400)
    assert "hover" not in plain and "drag" not in plain  # clones without agent_actions keep the old prompt
    both = run_episode.system_prompt(task, 800, 400, ["hover", "drag"])
    assert both.startswith(plain) and "hover(x, y)" in both and "drag(x1, y1, x2, y2)" in both


def test_a_target_below_the_fold_is_scrolled_to_and_a_scroll_step_wheels_the_page():
    """A control below the fold is scrolled to before it is measured, so a build need not squeeze its forms to fit
    every control in 720 px; a scroll step wheels the page."""
    pw, browser = walk_golden.open_browser()
    try:
        page = browser.new_page(viewport={"width": 800, "height": 400})
        page.set_content("<div style='height:1500px'>Form</div><button onclick=\"document.body.dataset.sent=1\">Send"
                         "</button><div style='height:1500px'></div>")
        r = walk_golden.do_step(page, {"click": "Send"}, CFG)
        assert r["ok"] and page.get_attribute("body", "data-sent") == "1", r
        page.evaluate("scrollTo(0, 0)")
        assert walk_golden.do_step(page, {"scroll": 600}, CFG)["ok"] and page.evaluate("scrollY") >= 500
        assert walk_golden.step_desc({"scroll": 600}) == "scroll 600"
    finally:
        browser.close()
        pw.stop()


def test_a_form_holding_a_field_named_type_does_not_hide_controls():
    # form.type is then that field (an element), not a string: reading it as text threw and every step on the page
    # reported "no visible control"
    pw, browser = walk_golden.open_browser()
    try:
        page = browser.new_page(viewport={"width": 800, "height": 400})
        page.set_content("<form><select name=type><option>One</option></select><label>Kind <input name=kind></label>"
                         "<button type=button onclick=\"document.body.dataset.sent=1\">Send</button></form>")
        assert walk_golden.do_step(page, {"click": "Send"}, CFG)["ok"] and page.get_attribute("body", "data-sent") == "1"
        assert walk_golden.do_step(page, {"fill": "Kind", "value": "x"}, CFG)["ok"]
    finally:
        browser.close()
        pw.stop()


def test_a_page_the_checker_cannot_read_says_so(monkeypatch):
    pw, browser = walk_golden.open_browser()
    try:
        page = browser.new_page(viewport={"width": 800, "height": 400})
        page.set_content("<button>Send</button>")
        monkeypatch.setattr(walk_golden, "_FIND", "(els) => { throw new Error('boom'); }")
        loc, why = walk_golden.locate(page, {"click": "Send"}, CFG, wait_ms=0)
        assert loc is None and "could not read the page" in why and "boom" in why and "no visible" not in why, why
    finally:
        browser.close()
        pw.stop()


def test_no_skill_or_agent_sets_its_own_effort_or_model():
    # a build runs at the effort and model it was launched with; nothing in the plugin raises or swaps them
    import re
    root = Path(__file__).resolve().parents[1] / "bench-clone"
    for f in list((root / "agents").glob("*.md")) + list((root / "skills").glob("*/SKILL.md")):
        head = f.read_text().split("---")[1] if f.read_text().startswith("---") else ""
        assert not re.search(r"^\s*(effort|model)\s*:", head, re.M), f
