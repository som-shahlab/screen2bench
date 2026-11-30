"""0.51 s5: (A) a golden step naming a person in another word order than the screen draws it gets the page's own text
in the miss, from walk_golden and names.py, and the brief says how screens draw each recorded person; (B) prep's
record-term harvest marks exactly one kind of recorded text for review: a plan category made only of a programme
word and regulatory category words ("Medicare Advantage", "Gold PPO"); every other record value stays an active term.
Every value is invented."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parent / "bench-clone" / "skills"
VB = SKILLS / "validate-benchmark" / "scripts"
CV = SKILLS / "clone-from-videos" / "scripts"
PREP = SKILLS / "trace-recordings" / "scripts" / "prep.py"
sys.path[:0] = [str(CV), str(VB), str(PREP.parent)]
import walk_golden as wg  # noqa: E402

CFG = {'viewport': (1000, 700)}


@pytest.fixture(scope="module")
def browser():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context(viewport={'width': 1000, 'height': 700})
    pg = ctx.new_page()
    wg.track_requests(pg)
    yield pg
    ctx.close()


# ---------------------------------------------------------------- A. names in another word order
@pytest.mark.parametrize('html, twin', [
    ('<a href="#r">Quillon, Ada</a>', 'Quillon, Ada'),                                  # the screen's order
    ('<a href="#r">Ada Quillonx</a>', None),                                            # other words: no twin
    ('<a href="#r">Quillon, Ada</a><a href="#s">QUILLON ADA</a>', None),                # two forms: ambiguous
])
def test_a_miss_names_the_page_text_holding_the_same_words(page, html, twin):
    page.set_content(html)
    r = wg.do_step(page, {'click': 'Ada Quillon'}, CFG, wait_ms=300)
    assert not r['ok'] and r['error'].startswith("no visible control showing 'Ada Quillon'"), r
    if twin:
        assert f"The page shows these words as {twin!r}" in r['error'], r['error']
    else:
        assert 'shows these words as' not in r['error'], r['error']


def test_names_py_says_a_name_is_not_usable_and_gives_the_page_form(page):
    import names
    page.set_content('<a href="#r">Quillon, Ada</a><button>Save</button>')
    rows = names.list_names(page)
    texts = page.locator('body *').evaluate_all(names._TEXTS)
    assert names.name_check('Quillon, Ada', rows, texts).endswith('usable here')
    line = names.name_check('Ada Quillon', rows, texts)
    assert 'not a usable name here' in line and "shows these words as 'Quillon, Ada'" in line, line


def test_the_brief_says_how_the_screens_draw_each_recorded_person(tmp_path):
    from test_brief import make, run
    root = make(tmp_path)
    priv = root / "clone" / "private"
    (priv / "record_terms.json").write_text(json.dumps(
        {n: {"category": "names in person context", "frames": 1, "first_frame": "v/f0", "review": False}
         for n in ("Ada Quillon", "Quillon", "Bo Tarrant", "Tarrant")}))  # a surname alone is no person
    cl = priv / "packets" / "s001" / "checklist.txt"
    cl.write_text(cl.read_text() + "[120,300] Quillon, Ada\n[120,320] Quillon, Ada  02/03/1990\n")
    r = run(root)
    assert r.returncode == 0, r.stderr
    text = (priv / "brief.md").read_text()
    assert 'recorded person 1: Ada Quillon (the screens draw it "Quillon, Ada")' in text, text
    assert "recorded person 2: Bo Tarrant\n" in text   # no other form shown: nothing added
    assert "names a person as the screen draws them" in text


# ---------------------------------------------------------------- B. the record-term harvest
def _prep():
    spec = importlib.util.spec_from_file_location("prep_s5", PREP)
    prep = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prep)
    return prep


CITE = "The patient enrolled after the LANTERN, MEADOW trial (2019) showed the dose was safe for most adults"
NOTE = "Discussed the case today with FROST, MERCY and the patient agreed to continue the plan"


def frames() -> dict[str, list]:
    """Two recordings of five frames each: every word box is invented."""
    out = {}
    for rec, mrn in (("v1", "4821390"), ("v2", "7730152")):
        for i in range(5):
            out[f"{rec}/f{i}"] = [
                ["Northvale Medical Center - Worklist - TRAINING", 10, 2, 600, 14],   # facility in the title bar
                ["Bay-Haven" if (rec, i) == ("v1", 1) else "BayHaven", 900, 40, 980, 54],   # brand the OCR splits once
                ["KestraLink", 10, 60, 90, 74],                                       # sidebar logo, no brand mark
                ["Payer", 600, 100, 640, 114],
                ["Medicare Advantage", 600, 130, 740, 144],                           # a plan category option
                ["Golden Shield Plan", 600, 150, 740, 164],                           # payers named with everyday words
                ["Lantern Mutual Insurance", 600, 170, 780, 184],
                [CITE, 10, 300, 700, 314],                                            # a capitals pair cited as a study
                [NOTE, 10, 330, 700, 344],                                            # a name in a note, no cue
                ["PARKER, DIANE", 10, 160, 120, 174],                                 # census-style worklist cell
                [f"MRN {mrn}{i}", 200, 160, 300, 174],
                ["DOB 03/14/1961", 320, 160, 420, 174],
                ["Plan: Quorvane Health Plan", 10, 200, 260, 214],                    # a proper-noun plan
                ["Powered by Zentrova", 10, 690, 160, 704]]                           # the brand mark
    return out


def draft(prep, w=None):
    w = w or frames()
    texts = {f: "\n".join(t for t, _ in prep.lines_of(x)) for f, x in w.items()}
    return texts, prep.harvest_terms(texts, w)


def test_the_harvest_reviews_only_a_plan_category_and_keeps_every_record_term_active():
    prep = _prep()
    from words import known
    if not known("meadow"):
        pytest.skip("no system word list")
    _, found = draft(prep)
    active = {e["term"] for e in found.values() if not e.get("review")}
    review = {e["term"] for e in found.values() if e.get("review")}
    assert review == {"Medicare Advantage"}, review
    assert active >= {"Mercy Frost", "Frost", "Meadow Lantern", "Lantern", "Golden Shield Plan",
                      "Lantern Mutual Insurance", "KestraLink", "BayHaven", "Zentrova", "Quorvane Health Plan",
                      "Northvale Medical Center", "Diane Parker", "03/14/1961", "48213902"}, active


@pytest.mark.parametrize("toks, category", [
    ("medicare advantage", True), ("gold ppo", True), ("medicare part d", True), ("medicare supplement", True),
    ("silver plan", False), ("silver select plan", False), ("select choice plus hmo", False), ("gold plus hmo", False),
    ("preferred ppo", False), ("medicare d", False), ("d hmo", False), ("part d", False),
    ("golden shield plan", False), ("lantern mutual insurance", False), ("gold shield plan", False),
    ("harris plan", False), ("gold plan health", False), ("plan", False), ("gold silver", False),
])
def test_a_plan_category_is_only_a_programme_word_and_regulatory_category_words(toks, category):
    assert _prep().plan_category(toks.split()) is category

