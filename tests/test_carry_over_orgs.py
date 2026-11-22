"""Planted-leak tests for carry_over's organisation seed fields and recorded names in notes (payer names in a seed and
vendor product names in STATUS.md / clone/REPORT.md, all shown in the recordings).
Every value here is invented; none may reach a log."""
from __future__ import annotations

import json
import re

import pytest
from test_carry_over import _project, _run

PLANTED = ("velquarin", "tessaline", "zorbiquant")


def _frames(root, *texts: str) -> None:
    """Add frames rec1_t00010.. holding these texts to the project's pre-filled OCR cache."""
    v = root / "clone" / "frames" / "rec1"
    ocr = json.loads((v / "ocr.json").read_text())
    idx = json.loads((v / "index.json").read_text())
    for i, t in enumerate(texts):
        f = f"rec1_t{10 + i:05d}"
        ocr[f] = t
        idx.append({"frame": f, "t": float(10 + i)})
    (v / "ocr.json").write_text(json.dumps(ocr))
    (v / "index.json").write_text(json.dumps(idx))


def _clean(out: str) -> None:
    assert not [v for v in PLANTED if v in out.lower()], "log echoes a planted value"


PAYER_TABLE = "Coverage\nPayer   Plan   Status\nVelquarin\nTessaline Crown Mutual\nMedicare\nActive\n"


@pytest.mark.parametrize("seed,gen,red", [
    ({"payer": "Velquarin"}, None, ["data/seed.json:3"]),  # a one-word payer shown as a bare cell
    ({"payer": "Tessaline Crown Mutual", "plan": "PPO"}, None, ["data/seed.json:3"]),  # no organisation word
    ({"insuranceName": "TESSALINE CROWN MUTUAL"}, None, ["data/seed.json:3"]),
    # the generator that writes the seed carries the same literal
    ({"payer": "Velquarin"}, 'P = {"payer": "Velquarin"}\n', ["data/seed.json:3", "data/make_seed.py:1"]),
    ({"payer": "Medicare"}, None, []),  # generic: names no one
    ({"payer": "Ashford Mutual"}, None, []),  # a surrogate the recordings never show
    ({"plan": "Active"}, None, []),  # an everyday word alone
    ({"payer": "Velquarin Health Plan"}, None, ["data/seed.json:3"]),  # the seed's longer name, the frame's bare cell
    ({"plan": "Crown Mutual"}, None, []),  # everyday words only (a plan tier): names no one
    ({"coverage": "Velquarin Shield"}, None, ["data/seed.json:3"]),  # a record's coverage names its payer
    ({"coverageType": "Velquarin"}, None, []),  # a category, not the payer
    ({"coverageNote": "Step therapy before Velquarin"}, None, []),  # text about the coverage
    ({"primaryCoverage": "Velquarin Shield"}, None, ["data/seed.json:3"]),
    # inside a list of payers, the name key holds the payer
    ({"payers": [{"name": "Velquarin Shield"}]}, None, ["data/seed.json:3"]),
    ({"note": "Velquarin"}, None, []),  # not an organisation field: other rules decide
    # a category of organisation, not one: never harvested, though the frame shows the word
    ({"insuranceType": "Velquarin"}, None, []),
    ({"facilityType": "Tessaline"}, None, []),
    ({"payerStatus": "Velquarin", "pharmacyCategory": "Tessaline", "planClass": "Velquarin", "vendorMode": "Velquarin"},
     None, []),
])
def test_organisation_seed_field(tmp_path, seed, gen, red):
    files = {"data/seed.json": '{\n "patients": [\n  ' + json.dumps(seed) + "\n ]\n}\n"}
    if gen:
        files["data/make_seed.py"] = gen
    root = _project(tmp_path, files)
    _frames(root, PAYER_TABLE)
    code, out = _run(root)
    got = re.findall(r"^RED (\S+): organisation \(seed field\) also in recording rec1/rec1_t00010$", out, re.M)
    assert sorted(set(got)) == sorted(red), out
    assert code == (1 if red else 0), out
    _clean(out)


HEADER = "Zorbiquant: Connected   Orders   Inbox\nPatient List\n"


@pytest.mark.parametrize("files,frames,red", [
    # the app renamed the product; the build's notes still name it
    ({"STATUS.md": "# Status\nOrders sync like Zorbiquant does.\n", "app/app.js": "const s = 'Connected';\n"},
     (HEADER, HEADER), ["STATUS.md:2"]),
    ({"clone/REPORT.md": "Zorbiquant integration replaced.\n", "app/app.js": "x\n"}, (HEADER, HEADER),
     ["clone/REPORT.md:1"]),
    # the app itself shows the word: a label of the interface, not a name only the notes carry
    ({"STATUS.md": "Zorbiquant panel done\n", "app/app.js": "label('Zorbiquant');\n"}, (HEADER, HEADER), []),
    # on one frame only, or an everyday word, or never recorded: nothing
    ({"STATUS.md": "Zorbiquant panel done\n", "app/app.js": "x\n"}, (HEADER,), []),
    ({"STATUS.md": "Connected panel done; Orders tab\n", "app/app.js": "x\n"}, (HEADER, HEADER), []),
    ({"STATUS.md": "Quorvane panel done\n", "app/app.js": "x\n"}, (HEADER, HEADER), []),
])
def test_recorded_name_only_in_notes(tmp_path, files, frames, red):
    root = _project(tmp_path, files)
    _frames(root, *frames)
    code, out = _run(root)
    got = re.findall(r"^RED (\S+): organisation \(recorded name in a note\) also in recording rec1/rec1_t00010$",
                     out, re.M)
    assert sorted(set(got)) == red, out
    assert code == (1 if red else 0), out
    _clean(out)


def test_allow_list_clears_a_note_name(tmp_path):
    root = _project(tmp_path, {"STATUS.md": "Zorbiquant panel done\n", "app/app.js": "x\n"},
                    allow="Zorbiquant  # public product name in a how-to, identifies no practice\n")
    _frames(root, HEADER, HEADER)
    code, out = _run(root)
    assert code == 0, out


PAYER_ROW = "Coverage\nVelquarin Crown B   Active\nMedicare Shield B   Active\nTessaline Crown Mutual\n"
ROWS = 'PAYERS = [\n    ("p1", {}, 3),\n]\n'


@pytest.mark.parametrize("files,red", [
    # a recorded full payer name in positional seed rows (no field key) or a seed JSON value
    ({"seed.py": ROWS.format('"Velquarin Crown B"')}, ["seed.py:2"]),
    ({"data/seed.py": "make_row(1, 'Velquarin Crown B', plan='Gold')\n"}, ["data/seed.py:1"]),
    ({"seed.py": "ROW = dict(id=1, payer_display='Tessaline Crown Mutual')\n"}, ["seed.py:1"]),
    ({"data/seed.json": '{\n "rows": [\n  ["p1", "VELQUARIN CROWN B"]\n ]\n}\n'}, ["data/seed.json:3"]),
    # its only non-dictionary word may be a generic one (Medicare): the full recorded name still names the payer
    ({"seed.py": ROWS.format('"Medicare Shield B"')}, ["seed.py:2"]),
    # the same phrase as a UI literal, a non-seed module, a dict key, two words, lowercase joins, dictionary words
    # only, or a name no frame shows: other rules decide
    ({"app/app.js": "label('Velquarin Crown B');\n"}, []),
    ({"server.py": ROWS.format('"Velquarin Crown B"')}, []),
    ({"seed.py": "X = {'Velquarin Crown B': 1}\n"}, []),
    ({"seed.py": ROWS.format('"Velquarin Crown"')}, []),
    ({"seed.py": ROWS.format('"Velquarin of the Crown"')}, []),
    ({"seed.py": ROWS.format('"Shield B Active"')}, []),
    ({"seed.py": ROWS.format('"Quorvane Crown B"')}, []),
])
def test_recorded_full_name_in_seed_data(tmp_path, files, red):
    root = _project(tmp_path, files)
    _frames(root, PAYER_ROW)
    code, out = _run(root)
    got = re.findall(r"^RED (\S+): organisation \(recorded data phrase\) also in recording rec1/rec1_t00010$", out,
                     re.M)
    assert sorted(set(got)) == red, out
    assert code == (1 if red else 0), out
    _clean(out)


def test_allow_list_clears_a_recorded_data_phrase(tmp_path):
    root = _project(tmp_path, {"seed.py": ROWS.format('"Medicare Shield B"')},
                    allow="Medicare Shield B  # a public program tier, identifies no practice or payer contract\n")
    _frames(root, PAYER_ROW)
    code, out = _run(root)
    assert code == 0, out


def test_a_brand_is_reported_at_commit_and_red_in_the_full_gate(tmp_path):
    """The pre-commit hook runs carry_over with --brands-report-only: an organisation hit is a BRAND line
    and the commit goes through; the full run (privacy_gate before DONE) keeps it RED."""
    root = _project(tmp_path, {"data/seed.json": '{\n "patients": [\n  {"payer": "Velquarin"}\n ]\n}\n'})
    _frames(root, PAYER_TABLE)
    code, out = _run(root, "--brands-report-only", "data/seed.json")
    assert code == 0 and re.search(r"^BRAND data/seed\.json:3: organisation \(seed field\)", out, re.M), out
    assert "RESULT: GREEN" in out
    code, out = _run(root)
    assert code == 1 and "RED data/seed.json:3: organisation (seed field)" in out, out
    _clean(out)


BANNER = "Crown Shield of River Valley   Member Portal\nClaims   Appeals\n"


@pytest.mark.parametrize("files,frames,red", [
    # a recorded payer name of dictionary words only, in a shipped note the app dropped it from
    ({"STATUS.md": "# Status\nAppeals for Crown Shield of River Valley members.\n", "app/app.js": "x\n"},
     (BANNER, BANNER), ["STATUS.md:2"]),
    ({"clone/trace/screens.md": "s001 | /claims | rec1 | Crown Shield of River Valley claims list\n", "app/app.js": "x\n"},
     (BANNER, BANNER), ["clone/trace/screens.md:1"]),
    # the app itself renders it (case aside): a label of the interface
    ({"STATUS.md": "Crown Shield of River Valley banner done\n", "app/app.js": "h('CROWN SHIELD OF RIVER VALLEY');\n"},
     (BANNER, BANNER), []),
    # one frame only; two capitalised words only; a phrase no frame shows
    ({"STATUS.md": "Crown Shield of River Valley banner done\n", "app/app.js": "x\n"}, (BANNER,), []),
    ({"STATUS.md": "Member Portal done\n", "app/app.js": "x\n"}, (BANNER, BANNER), []),
    ({"STATUS.md": "Ashford Mutual Benefit Plan seeded\n", "app/app.js": "x\n"}, (BANNER, BANNER), []),
    # wrapped across a line, or with emphasis inside: the note line it starts on REDs
    ({"STATUS.md": "Appeals for members of Crown Shield of\nRiver Valley are done.\n", "app/app.js": "x\n"},
     (BANNER, BANNER), ["STATUS.md:1"]),
    ({"STATUS.md": "Appeals for **Crown Shield** of River Valley members.\n", "app/app.js": "x\n"},
     (BANNER, BANNER), ["STATUS.md:1"]),
    # a hyphen, an apostrophe (straight in the note, curly in OCR) or & against "and"
    ({"STATUS.md": "Appeals for Blue-Ridge Shield Mutual members.\n", "app/app.js": "x\n"},
     ("Blue-Ridge Shield Mutual   Member Portal\n",) * 2, ["STATUS.md:1"]),
    ({"STATUS.md": "Appeals for Shepherd's Crown Mutual Plan members.\n", "app/app.js": "x\n"},
     ("Shepherd\u2019s Crown Mutual Plan   Member Portal\n",) * 2, ["STATUS.md:1"]),
    ({"STATUS.md": "Appeals for Harbor & Pine Mutual members.\n", "app/app.js": "x\n"},
     ("Harbor and Pine Mutual   Member Portal\n",) * 2, ["STATUS.md:1"]),
    # two connectors in a row
    ({"STATUS.md": "Appeals for Bank of the West Mutual members.\n", "app/app.js": "x\n"},
     ("Bank of the West Mutual   Member Portal\n",) * 2, ["STATUS.md:1"]),
    # a generic domain phrase names no one
    ({"STATUS.md": "Durable Medical Equipment order flow done.\n", "app/app.js": "h('DME order');\n"},
     ("Order Entry\nDurable Medical Equipment\n",) * 2, []),
    # a recorded document or form title is no organisation
    ({"STATUS.md": "Advance Beneficiary Notice (ABN) built.\n", "app/app.js": "h('ABN form');\n"},
     ("Advance Beneficiary Notice\n",) * 2, []),
    # the app renders it, split across elements, or in a file type of its own
    ({"clone/trace/screens.md": "s004 | /lmn | rec1 | Letter of Medical Necessity\n",
      "app/Lmn.jsx": "<h1>Letter of <b>Medical Necessity</b></h1>\n"}, ("Letter of Medical Necessity\n",) * 2, []),
    ({"STATUS.md": "Letter of Medical Necessity screen done.\n",
      "app/Lmn.vue": "<template><h1>Letter of Medical Necessity</h1></template>\n"},
     ("Letter of Medical Necessity\n",) * 2, []),
])
def test_recorded_phrase_only_in_notes(tmp_path, files, frames, red):
    root = _project(tmp_path, files)
    _frames(root, *frames)
    code, out = _run(root)
    got = re.findall(r"^RED (\S+): organisation \(recorded phrase in a note\) also in recording rec1/rec1_t00010$",
                     out, re.M)
    assert sorted(set(got)) == red, out
    assert code == (1 if red else 0), out
    assert "river valley" not in out.lower(), "log echoes a planted value"


def test_allow_list_clears_a_note_phrase(tmp_path):
    root = _project(tmp_path, {"STATUS.md": "Crown Shield of River Valley banner done\n", "app/app.js": "x\n"},
                    allow="Crown Shield of River Valley  # a public plan name in a how-to, identifies no practice\n")
    _frames(root, BANNER, BANNER)
    code, out = _run(root)
    assert code == 0, out


def test_seed_payer_of_dictionary_words_reds_note_and_seed(tmp_path):
    """The worse leak: the seed also holds the recorded payer. Data files are no evidence that the app renders a
    phrase, and a 3-4 word org-field value counts when a frame shows it whole."""
    root = _project(tmp_path, {"STATUS.md": "Appeals for Crown Shield of River Valley members.\n",
                               "data/seed.json": '{"patients": [{"id": "p1",\n "coverage": "Crown Shield of River Valley"}]}\n',
                               "app/app.js": "x\n"})
    _frames(root, BANNER, BANNER)
    code, out = _run(root)
    assert code == 1 and re.search(r"^RED STATUS\.md:1: organisation", out, re.M), out
    assert re.search(r"^RED data/seed\.json:2: organisation", out, re.M), out
    assert "river valley" not in out.lower(), "log echoes a planted value"


def test_served_document_is_no_note(tmp_path):
    """A .md the app serves (under data/) is a document, not a note: its own heading is no note-only phrase."""
    root = _project(tmp_path, {"data/documents/lmn.md": "# Letter of Medical Necessity\n\nBody text.\n",
                               "app/app.js": "fetch('/data/documents/lmn.md')\n"})
    _frames(root, "Letter of Medical Necessity\n", "Letter of Medical Necessity\n")
    code, out = _run(root)
    assert code == 0, out


def test_allow_entry_longer_than_the_window_clears_it(tmp_path):
    root = _project(tmp_path, {"STATUS.md": "Crown Shield of River Valley banner done\n", "app/app.js": "x\n"},
                    allow="Crown Shield of River Valley Inc  # a public plan name in a how-to, identifies no practice\n")
    _frames(root, BANNER, BANNER)
    code, out = _run(root)
    assert code == 0, out


def test_one_red_line_per_place(tmp_path):
    """The note line found directly and by the name search is reported once."""
    root = _project(tmp_path, {"STATUS.md": "Appeals for Crown Shield of River Valley members.\n", "app/app.js": "x\n"})
    _frames(root, BANNER, BANNER)
    code, out = _run(root)
    assert code == 1 and re.search(r"no history: 1 RED,", out), out  # the run's own count (its log echoes the lines)


def test_payer_list_name_key_reds(tmp_path):
    """A dictionary-word payer under a name key in a list of payers, also in a note: the seed line and the note RED."""
    root = _project(tmp_path, {"STATUS.md": "Appeals for Crown Shield of River Valley members.\n",
                               "data/seed.json": '{"payers": [\n{"name": "Crown Shield of River Valley"}]}\n',
                               "app/app.js": "x\n"})
    _frames(root, BANNER, BANNER)
    code, out = _run(root)
    assert code == 1 and re.search(r"^RED data/seed\.json:2: organisation", out, re.M), out
    assert re.search(r"^RED STATUS\.md:1: organisation", out, re.M), out


def test_paths_scan_keeps_every_file_as_evidence(tmp_path):
    """With PATHs (the pre-commit hook), an app file outside them still shows the phrase is the app's."""
    root = _project(tmp_path, {"STATUS.md": "Crown Shield of River Valley banner done\n",
                               "app/app.js": "h('Crown Shield of River Valley');\n"})
    _frames(root, BANNER, BANNER)
    code, out = _run(root, "STATUS.md")
    assert code == 0, out


def test_noun_cleared_by_a_longer_allow_entry_shadows_no_phrase(tmp_path):
    """A coined word an allow entry clears does not clear a different recorded phrase that holds it."""
    root = _project(tmp_path, {"STATUS.md": "Velquarin Crown Mutual done. Velquarin Harbor Pine Trust too.\n",
                               "app/app.js": "x\n"},
                    allow="Velquarin Crown Mutual  # invented public name\n")
    _frames(root, "Velquarin Harbor Pine Trust\nVelquarin Crown Mutual\n", "Velquarin Harbor Pine Trust\n")
    code, out = _run(root)
    assert code == 1 and re.search(r"^RED STATUS\.md:1: organisation \(recorded phrase", out, re.M), out
