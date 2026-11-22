"""0.51.2: (A) a golden step naming a person in another word order than the screen draws it gets the page's own text
in the miss, from walk_golden and names.py, and the brief says how screens draw each recorded person; (B) the commit
scrub keeps exactly one kind of recorded text, fail closed: a plan category made only of a programme word and
regulatory category words ("Medicare Advantage", "Gold PPO"). Every other identifying value is still replaced at
commit through the real pre-commit hook: a capitals name in a note with or without a study, trial, "et al" or year
cue nearby, a carrier's branded plan product, a payer named with everyday words, a logo with no brand mark, an
OCR-split brand, a census-style name, a facility, ids and dates. Every value is invented."""
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parent / "bench-clone" / "skills"
VB = SKILLS / "verify-benchmark" / "scripts"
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
    (priv / "surrogate_records.json").write_text(json.dumps([{"name": "Ada Quillon"}, {"name": "Bo Tarrant"}]))
    cl = priv / "packets" / "s001" / "checklist.txt"
    cl.write_text(cl.read_text() + "[120,300] Quillon, Ada\n[120,320] Quillon, Ada  02/03/1990\n")
    r = run(root)
    assert r.returncode == 0, r.stderr
    text = (priv / "brief.md").read_text()
    assert 'recorded person 1 -> Ada Quillon (the screens draw it "Quillon, Ada")' in text, text
    assert "recorded person 2 -> Bo Tarrant\n" in text   # no other form shown: nothing added
    assert "names a person as the screen draws them" in text


# ---------------------------------------------------------------- B. the commit scrub, fail closed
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
    return texts, prep.pd_terms(texts, w)


def test_the_draft_reviews_only_a_plan_category_and_keeps_every_identifying_term_active():
    prep = _prep()
    from deid_scan import known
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


APP_JS = ('const plans = ["Medicare Advantage"];\n'
          f'const note = "{CITE}";\n')
LEAK_JS = 'const nav = "kestralink-nav", logo = "bayhaven-logo", label = "KESTRALINK";\n'
SEED = {"patient": "PARKER, DIANE", "name": "Diane Parker", "mrn": "48213902", "dob": "03/14/1961",
        "note": NOTE, "staff": "Mercy Frost", "payer": "Golden Shield Plan", "payer2": "Lantern Mutual Insurance",
        "plan": "Quorvane Health Plan", "facility": "Northvale Medical Center", "footer": "Powered by Zentrova",
        "logo": "KestraLink", "brand": "BayHaven", "cite": CITE}
LEAKS = ("parker", "diane", "48213902", "03/14/1961", "frost", "mercy", "golden shield", "lantern", "meadow",
         "quorvane", "northvale", "zentrova", "kestralink", "bayhaven")


def project(tmp_path: Path, prep, w: dict[str, list], files: dict[str, str]) -> Path:
    from quick_prepare import personal_data
    root = tmp_path / "proj"
    priv = root / "clone" / "private"
    priv.mkdir(parents=True)
    (root / "data").mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / ".gitignore").write_text("clone/private/\nclone/frames/\nclone/personal_data.txt\n")
    (root / "clone" / "config.json").write_text(json.dumps({"personal_data_file": "clone/personal_data.txt",
                                                             "base_url": "http://127.0.0.1:9", "clock": "2026-03-01"}))
    texts, found = draft(prep, w)
    for rec in ("v1", "v2"):
        d = root / "clone" / "frames" / rec
        d.mkdir(parents=True)
        ids = sorted(f.split("/")[1] for f in texts if f.startswith(rec + "/"))
        (d / "index.json").write_text(json.dumps([{"frame": n} for n in ids]))
        (d / "ocr.json").write_text(json.dumps({n: texts[f"{rec}/{n}"] for n in ids}))
    prep.write_draft(root / "clone", found, 10, 10)
    assert prep.surrogate_map(root, found)
    keep, _ = personal_data(priv / "pd_draft.txt", priv / "pd_draft_records.json")
    (root / "clone" / "personal_data.txt").write_text("\n".join(keep) + "\n")
    for rel, body in files.items():
        (root / rel).write_text(body)
    return root


def commit(root: Path, paths: list[str]) -> tuple[subprocess.CompletedProcess, dict[str, str] | None, str]:
    """Install the real pre-commit hook and commit `paths`: (the commit, {path: HEAD text} or None if blocked,
    every shipped byte lower-cased). A refused commit ships nothing, so then the whole history is what shipped."""
    g = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*g, "add", ".gitignore", "clone/config.json"], check=True)
    subprocess.run([*g, "commit", "-q", "--no-verify", "-m", "init"], check=True)
    r = subprocess.run([sys.executable, str(VB / "git_hooks.py"), "install"], cwd=root, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    subprocess.run([*g, "add", *paths], check=True)
    c = subprocess.run([*g, "commit", "-q", "-m", "app"], capture_output=True, text=True, timeout=300)
    if c.returncode != 0:
        assert "commit blocked" in c.stderr, c.stdout + c.stderr
        return c, None, subprocess.run([*g, "log", "-p", "--all"], capture_output=True, text=True).stdout.lower()
    head = {p: subprocess.run([*g, "show", f"HEAD:{p}"], capture_output=True, text=True).stdout for p in paths}
    return c, head, "".join(head.values()).lower()


def ships(word: str, shipped: str) -> bool:
    return re.search(rf"(?<![a-z]){re.escape(word.lower())}(?![a-z])", shipped) is not None


def test_the_commit_keeps_a_plan_category_and_replaces_every_identifying_value(tmp_path):
    prep = _prep()
    from deid_scan import known
    if not known("meadow"):
        pytest.skip("no system word list")
    root = project(tmp_path, prep, frames(), {"app.js": APP_JS, "leak.js": LEAK_JS,
                                              "data/seed.json": json.dumps(SEED, indent=1) + "\n"})
    c, head, shipped = commit(root, ["app.js", "leak.js", "data/seed.json"])
    if head is not None:
        assert 'const plans = ["Medicare Advantage"];' in head["app.js"], head["app.js"]   # the category, as recorded
    for real in LEAKS:
        assert not ships(real, shipped), real


# Must-replace: a capitals "LAST, FIRST" next to a word clinical notes use (trial, study, a year, "et al") is a
# person; so is a worklist name in a row with a "Study" cell; a carrier's branded plan product under a Payer heading
# is an organisation. Each line is a separate OCR line; the names are drafted from the lines alone.
CUE_NOTES = [
    ("Failed trial of naproxen per HOLLOWAY, IRIS and the patient now requests the injection", "HOLLOWAY", "IRIS"),
    ("Sleep study ordered by MARSH, OPAL and reviewed with the patient at the visit today", "MARSH", "OPAL"),
    ("Per Lindqvist et al. dosing was adjusted. Seen today by CRANE, WREN in clinic and she agreed", "CRANE", "WREN"),
    ("Annual visit (2023) with STONE, IVY was reviewed and the plan was continued today", "STONE", "IVY"),
    ("Last seen in 2024; ASH, ROWAN to follow up on the plan next week with the patient", "ASH", "ROWAN"),
    ("Medication trial reviewed by MILLER, SARAH today and the patient agreed to continue it", "MILLER", "SARAH"),
    ("Enrolled in the trial; seen today by FROST, MERCY.", "FROST", "MERCY"),
    ("Study visit with KESSLER, ANNA, follow up in 2 weeks.", "KESSLER", "ANNA"),
    ("Chart reviewed by JOHNSON, MARY et al. with the patient at the visit today", "JOHNSON", "MARY"),
]
ROW = [["WINTER, HOPE", 10, 250, 140, 262], ["CT CHEST", 150, 250, 250, 262], ["Study complete", 260, 250, 380, 262]]
PRODUCTS = ["Select Choice Plus HMO", "Gold Plus HMO"]


def cue_frames() -> dict[str, list]:
    out = {}
    for rec in ("v1", "v2"):
        for i in range(5):
            fr = [*ROW, ["Payer", 700, 100, 740, 114], ["Medicare Advantage", 700, 130, 840, 144],
                  [PRODUCTS[0], 700, 150, 860, 164], [PRODUCTS[1], 700, 170, 820, 184]]   # at a fixed place
            fr += [[line, 10, 300 + 22 * k, 760, 314 + 22 * k] for k, (line, _, _) in enumerate(CUE_NOTES)]
            out[f"{rec}/f{i}"] = fr
    return out


def test_a_person_next_to_a_cue_word_and_a_branded_plan_product_are_replaced_at_commit(tmp_path):
    prep = _prep()
    seed = {"row": "WINTER, HOPE", "row_name": "Hope Winter", "row_status": "Study complete",
            "payers": ["Medicare Advantage", *PRODUCTS]}
    for k, (line, last, first) in enumerate(CUE_NOTES):
        seed[f"note{k}"], seed[f"pair{k}"], seed[f"name{k}"] = line, f"{last}, {first}", f"{first.title()} {last.title()}"
    root = project(tmp_path, prep, cue_frames(), {"data/seed.json": json.dumps(seed, indent=1) + "\n"})
    _, head, shipped = commit(root, ["data/seed.json"])
    leaked = [w for _, last, first in CUE_NOTES for w in (last, first) if ships(w, shipped)]
    leaked += [w for w in ("WINTER", "HOPE", "Select Choice Plus", "Gold Plus") if ships(w, shipped)]
    assert not leaked, leaked
    if head is not None:
        assert "medicare advantage" in shipped    # the category alone is kept
