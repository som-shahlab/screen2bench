"""A fill/select step finds its field by the field's accessible name (aria-labelledby, else aria-label, else its
<label>s), the name agents and evals resolve. 0.49.1 build: a fix unit gave a <select> an aria-label shorter than its
visible <label>; the golden named the label, the walker accepted it, and the validator (by accessible name) could not
replay the task."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "validate-benchmark" / "scripts"))
import walk_golden  # noqa: E402

SEL = '<option>A</option><option>B</option></select>'


@pytest.fixture(scope="module")
def page():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        yield pg
        b.close()


@pytest.mark.parametrize("html, name, found, hint", [
    # the 0.49.1 defect: the aria-label overrides the label, so the label's text is not the field's name
    (f'<label for=s><span>*</span> Kind of request</label><select id=s aria-label="Kind">{SEL}', "* Kind of request",
     False, "but its aria-label names it 'Kind'"),
    (f'<label for=s><span>*</span> Kind of request</label><select id=s aria-label="Kind">{SEL}', "Kind", True, None),
    (f'<label for=s>Kind of request</label><select id=s>{SEL}', "Kind of request", True, None),
    # aria-labelledby beats aria-label and the label
    (f'<span id=n>Other name</span><label for=s>Kind</label><select id=s aria-label="Kind" aria-labelledby=n>{SEL}',
     "Kind", False, "its aria-labelledby names it 'Other name'"),
    (f'<span id=n>Other name</span><label for=s>Kind</label><select id=s aria-labelledby=n>{SEL}', "Other name", True,
     None),
    # an empty aria-label, or an aria-labelledby whose ids all miss, leaves the label as the name (accname; the
    # validator's Playwright 1.63); an aria-labelledby naming an empty element is the (empty) name
    ('<label for=f>Notes</label><input id=f aria-label="">', "Notes", True, None),
    ('<label for=f>Notes</label><input id=f aria-labelledby="missing">', "Notes", True, None),
    ('<label for=f>Notes</label><input id=f aria-label="Notes" aria-labelledby="missing">', "Notes", True, None),
    ('<span id=e></span><label for=f>Notes</label><input id=f aria-labelledby="e">', "Notes", False,
     "its aria-labelledby points at an element with no text"),
    # an aria-label equal to the label is one name
    ('<label for=f>Notes</label><input id=f aria-label="Notes">', "Notes", True, None),
    # a wrapping label with a dynamic prefix and an aria-label: the aria-label is the name (the A8 'wrap' remedy)
    ('<label><span>Case 12</span> Notes<textarea aria-label="Notes"></textarea></label>', "Notes", True, None),
])
def test_field_step_resolves_by_accessible_name(page, html, name, found, hint):
    page.set_content(html)
    step = {"select": name, "option": "B"} if "<select" in html else {"fill": name, "text": "x"}
    loc, why = walk_golden.locate(page, step, {}, wait_ms=50)
    assert (loc is not None) == found, why
    if hint:
        assert hint in why and "remove the aria-" in why, why
    if 'aria-labelledby="missing"' in html:   # Playwright before 1.63 ignored the label here; the validator pins 1.63
        return
    # Playwright's own by-label lookup (the validator's first resolver) agrees
    assert page.get_by_label(name, exact=True).count() == (1 if found else 0)


@pytest.mark.parametrize("html, name, found, ax", [
    (f'<label>Kind <select>{SEL}</label>', "Kind", True, "Kind"),
    (f'<label>Kind <select>{SEL}</label>', "Kind A B", False, "Kind"),
    # a label word that is also an option's text stays in the name
    ('<label>Yes, send copy <select><option>Yes</option></select></label>', "Yes, send copy", True,
     "Yes, send copy"),
])
def test_a_select_inside_its_label_is_named_by_the_label_words_only(page, html, name, found, ax):
    """A browser names a <select> wrapped in its <label> by the label's words, never by its own option list (accname: a
    control does not name itself). A stored build's goldens named three such selects by the label text with every
    option, the walker accepted it, and no by-name lookup could replay them."""
    page.set_content(html)
    loc, why = walk_golden.locate(page, {"select": name, "option": "B" if "Kind" in html else "Yes"}, {}, wait_ms=50)
    assert (loc is not None) == found, why
    assert page.get_by_role("combobox", name=name, exact=True).count() == (1 if found else 0)
    nodes = page.context.new_cdp_session(page).send("Accessibility.getFullAXTree")["nodes"]
    assert [n["name"]["value"].strip() for n in nodes if n.get("role", {}).get("value") == "combobox"] == [ax]
    if not found:   # the miss's hint names the select by its real name, never the option list again
        assert "Kind A B" not in why.replace(repr(name), ""), why
