"""brand_scan.py: real company/product names in what ships are RED (file:line only, never the name); what never
ships is not read; whole words only; wired into privacy_gate.sh; the plugin's own files are clean."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_release_scripts import SCRIPTS, commit, make_project  # noqa: E402

SCAN = SCRIPTS / "brand_scan.py"
PLUGIN = SCRIPTS.parents[2]
# The plugin ships no names (brands.txt is empty); a project's own list sits in clone/private/brands.txt (never ships).
TEST_LIST = "Zentrova\nQuellmarkCare\nBlue Harbor\nVantorix\nMedic\n"   # made-up names (Medic: a part of real words)


def project_list(p: Path, text: str = TEST_LIST) -> None:
    (p / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (p / "clone" / "private" / "brands.txt").write_text(text)


def scan(proj: Path, *paths) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCAN), *map(str, paths)], cwd=proj, capture_output=True, text=True,
                          timeout=120)


@pytest.fixture
def proj(tmp_path):
    p = make_project(tmp_path / "proj")
    project_list(p)
    (p / "app").mkdir()
    (p / "app" / "ok.js").write_text("const payer = 'Northwind Health Plan';\n")
    commit(p, "app", "app")
    return p


@pytest.mark.parametrize("line", [
    "const payer = 'Zentrova';",                 # plain
    "const PAYER = 'VANTORIX';",                 # any case
    "const blueharbor_id = 1;",                  # multi-word name glued, in snake_case
    "const id = 'blue-harbor-plan';",            # kebab
    "const zentrovaPlanId = 7;",                 # camelCase prefix
    "function getQuellmarkCareId() {}",          # a camelCase name split at its humps inside an identifier
    "const p = 'Zen' + 'trova';",                # string concatenation
])
def test_brand_in_tracked_file_is_red_at_its_line_without_the_name(proj, line):
    (proj / "app" / "seed.js").write_text("// header\n\n" + line + "\n")
    commit(proj, "seed", "app")
    r = scan(proj)
    assert r.returncode == 1, r.stdout
    assert "RED app/seed.js:3 brand" in r.stdout.splitlines()
    assert "RESULT: RED" in r.stdout and sum(ln.startswith("RED ") for ln in r.stdout.splitlines()) == 1
    low = r.stdout.lower()
    assert not any(w in low for w in ("zentrova", "vantorix", "quellmark", "blueharbor", "blue-harbor", "blue harbor"))
    assert "fix: a real company or product name ships" in r.stdout


def test_brand_in_a_path_is_red_with_the_name_masked(proj):
    (proj / "data").mkdir()
    (proj / "data" / "zentrova_claims.json").write_text("{}\n")
    r = scan(proj)  # untracked but not ignored: it ships with the next `git add -A`
    assert r.returncode == 1 and "RED data/***_claims.json brand (file path)" in r.stdout, r.stdout
    assert "zentrova" not in r.stdout.lower()


@pytest.mark.parametrize("rel", ["clone/personal_data.txt", "clone/evidence/run.log", "notes/ignored.md",
                                 "recordings/part1.txt", "clone/private/aliases.json", "clone/frames/v1/ocr.txt"])
def test_what_never_ships_is_not_read(proj, rel):
    (proj / ".gitignore").write_text((proj / ".gitignore").read_text() + "notes/\n")
    f = proj / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("Vantorix member services\n")
    r = scan(proj)
    assert r.returncode == 0 and "RESULT: GREEN" in r.stdout, r.stdout


def test_whole_words_only_and_made_up_names_green(proj):
    # "Medic" is listed: Medical/Medicaid/Medicare hold it as a substring and are not a hit
    (proj / "app" / "words.js").write_text("const t = 'Medical necessity; Medicaid; Medicare; humanities; "
                                           "Northwind Mutual; Contoso Medical Supply';\n")
    commit(proj, "words", "app")
    r = scan(proj)
    assert r.returncode == 0 and "RESULT: GREEN" in r.stdout, r.stdout


def test_privacy_gate_runs_brand_scan_after_carry_over():
    gate = (SCRIPTS / "privacy_gate.sh").read_text()
    runs = [ln.split()[1] for ln in gate.splitlines() if ln.startswith("run ")]
    assert runs.index("brand_scan") == runs.index("carry_over") + 1
    assert 'run brand_scan python3 "$HERE/brand_scan.py"' in gate


def test_the_plugin_ships_no_organisation_names():
    sys.path.insert(0, str(SCRIPTS))
    from brand_scan import load_brands
    assert load_brands() == []


def test_no_list_anywhere_is_green_and_says_so(tmp_path):
    p = make_project(tmp_path / "bare")
    (p / "app").mkdir()
    (p / "app" / "seed.js").write_text("const payer = 'Zentrova';\n")
    commit(p, "seed", "app")
    r = scan(p)
    assert r.returncode == 0 and "RESULT: GREEN (no organisation names listed" in r.stdout, r.stdout


def test_a_name_from_the_project_list_is_red_and_the_list_itself_is_not_read(proj):
    project_list(proj, "Zentrova Mutual\n")
    (proj / "app" / "seed.js").write_text("const payer = 'Zentrova Mutual';\n")
    commit(proj, "seed", "app")
    r = scan(proj)
    assert r.returncode == 1 and "RED app/seed.js:1 brand" in r.stdout, r.stdout
    assert "zentrova" not in r.stdout.lower()


def test_plugin_files_ship_no_real_brand(tmp_path):
    """A build copies the plugin's tools and template: none of the plugin may hold a real organisation name. The
    shipped list is empty, so the check reads the last shipped list (tests/data/brands_r3.txt, 340 names) as a
    project list, plus a drafted name (pd_draft.json); both must be in force (a name planted in the project is RED) and find nothing in the plugin. That list holds real names, so the release
    repo does not carry it: the test runs where it is present (the dev tree)."""
    names = Path(__file__).parent / "data" / "brands_r3.txt"
    if not names.is_file():
        pytest.skip("tests/data/brands_r3.txt (real names) is kept out of the release repo")
    project_list(tmp_path, names.read_text())
    (tmp_path / "clone" / "private" / "pd_draft.json").write_text(  # a name drafted from a build's recordings
        '{"Northwind Health Plan": {"category": "vendors and products", "frames": 2}}')
    planted = tmp_path / "planted.md"
    r3 = next(ln.strip() for ln in (Path(__file__).parent / "data" / "brands_r3.txt").read_text().splitlines()
              if ln.strip() and not ln.startswith("#"))   # a name from that list, never written in this file
    for text in (f"Claims go to {r3}.\n", "Claims go to Northwind Health Plan.\n"):
        planted.write_text(text)
        assert scan(tmp_path, planted).returncode != 0, "a planted name was not caught"
    assert "Northwind Health Plan" in (tmp_path / "clone" / "private" / "brands.txt").read_text()
    r = scan(tmp_path, PLUGIN)
    assert r.returncode == 0 and "RESULT: GREEN" in r.stdout, r.stdout
