"""c22 verify fire tests: the ship step (ship_check.sh/.py), secrets-only commit hooks that never rewrite a file, one
step-name constant, words.py equal to c19's harvesters, and frame_citations' logic kept with recorded_forms gone."""
from __future__ import annotations

import ast
import re
import resource
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_release_scripts import SCRIPTS, git, make_project  # noqa: E402

PLUGIN = SCRIPTS.parents[2]
CFV = PLUGIN / "skills" / "clone-from-videos" / "scripts"
REPO = PLUGIN.parent
FAKE_KEY = "sk-ant-" + "api03-" + "FAKE" * 10
# what a recording shows and c19's pre-commit hook rewrote or refused: a listed name, a birth date, an MRN
RECORDED = "Patient: Quarringford, Hester  DOB 03/14/1961  MRN 004417829\n"


def run(cmd, cwd, timeout=120):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)


@pytest.fixture
def proj(tmp_path):
    """An intake-like clone: config, the c19 terms file listing the recorded name, hooks installed."""
    p = make_project(tmp_path / "p", {"personal_data_file": "clone/personal_data.txt"})
    (p / "clone" / "personal_data.txt").write_text("Quarringford\nHester Quarringford\n004417829\n03/14/1961\n")
    r = run([sys.executable, str(SCRIPTS / "git_hooks.py"), "install"], p)
    assert "RESULT: GREEN" in r.stdout, r.stdout + r.stderr
    return p


def try_commit(p: Path, msg: str, **files: str):
    for name, text in files.items():
        (p / name).parent.mkdir(parents=True, exist_ok=True)
        (p / name).write_text(text)
        git(p, "add", "--", name)
    return run(["git", "-C", str(p), "commit", "-q", "-m", msg], p)


# ---------------------------------------------------------------- commit hooks (F8, P1-4)
def test_a_recorded_values_commit_byte_equal(proj):
    """(a) a recorded-looking name, date and id commit as they are: no refusal, no rewrite."""
    r = try_commit(proj, "seed", **{"data/seed.txt": RECORDED})
    assert r.returncode == 0, r.stderr
    assert git(proj, "show", "HEAD:data/seed.txt") + "\n" == RECORDED
    assert (proj / "data" / "seed.txt").read_text() == RECORDED


def test_b_api_key_in_staged_file_refused(proj):
    head = git(proj, "rev-parse", "HEAD")
    r = try_commit(proj, "cfg", **{"app/key.js": f"const k = '{FAKE_KEY}';\n"})
    assert r.returncode != 0 and git(proj, "rev-parse", "HEAD") == head
    assert "app/key.js:1" in r.stderr and FAKE_KEY not in r.stderr


def test_c_api_key_in_commit_message_refused(proj):
    head = git(proj, "rev-parse", "HEAD")
    r = try_commit(proj, f"notes {FAKE_KEY}", **{"notes.txt": "synthetic\n"})
    assert r.returncode != 0 and git(proj, "rev-parse", "HEAD") == head
    assert "commit message" in r.stderr and FAKE_KEY not in r.stderr


def test_d_commit_units_on_fresh_intake_and_fast_check(proj):
    # CPU seconds of the check and its children: wall time under background QoS (taskpolicy -b) is throttled
    ru = lambda: (lambda u: u.ru_utime + u.ru_stime)(resource.getrusage(resource.RUSAGE_CHILDREN))  # noqa: E731
    c0, t = ru(), time.monotonic()
    r = run([sys.executable, str(SCRIPTS / "git_hooks.py"), "check"], proj)
    assert "RESULT: GREEN" in r.stdout and ru() - c0 < 2.0, (r.stdout, ru() - c0, time.monotonic() - t)
    (proj / "app").mkdir()
    (proj / "app" / "page.js").write_text(RECORDED)
    r = run(["bash", str(SCRIPTS / "commit_units.sh"), "screen1", "app"], proj)
    assert r.stdout.strip().splitlines()[-1].startswith("COMMITTED"), r.stdout + r.stderr
    assert git(proj, "show", "HEAD:app/page.js") + "\n" == RECORDED
    assert "scrub" not in r.stdout and "brand" not in r.stdout


def test_check_refuses_an_edited_hook(proj):
    h = Path(git(proj, "rev-parse", "--git-path", "hooks/pre-commit"))
    h = h if h.is_absolute() else proj / h
    h.write_text(h.read_text().replace("--staged-secret", "--version"))
    assert "differs" in run([sys.executable, str(SCRIPTS / "git_hooks.py"), "check"], proj).stdout


# ---------------------------------------------------------------- ship_check (the ship step)
def ship(p: Path, *extra):
    return run(["bash", str(SCRIPTS / "ship_check.sh"), str(p), *extra], p, timeout=180)


def test_ship_check_green_on_a_clean_tree_with_recorded_values(proj):
    try_commit(proj, "seed", **{"data/seed.txt": RECORDED})
    r = ship(proj)
    short = git(proj, "rev-parse", "--short", "HEAD")
    log = proj / "clone" / "evidence" / f"ship-{short}.log"
    assert r.returncode == 0, r.stdout
    lines = r.stdout.splitlines()
    assert lines[:3] == ["never_ship: GREEN", "frame_copy: GREEN", "secrets: GREEN"], r.stdout
    assert "gate: GREEN" in lines and lines[-1] == f"RESULT: GREEN log {log}"
    assert log.read_text() == r.stdout and not list(log.parent.glob("ship-*.part.*"))


def test_ship_check_reds(proj):
    (proj / "clone" / "frames" / "v1").mkdir(parents=True)
    frame = bytes(range(256)) * 40
    (proj / "clone" / "frames" / "v1" / "f001.png").write_bytes(frame)
    (proj / "public").mkdir()
    (proj / "public" / "shot.png").write_bytes(frame)               # a pasted frame
    (proj / "clone" / "raw").mkdir()
    (proj / "clone" / "raw" / "ocr.json").write_text("{}")          # a never-ship path, tracked below
    (proj / "old.js").write_text(f"k='{FAKE_KEY}'\n")
    git(proj, "add", "-f", "public/shot.png", "clone/raw/ocr.json", "old.js")
    git(proj, "commit", "-q", "--no-verify", "-m", "x")
    git(proj, "rm", "-q", "old.js")
    git(proj, "commit", "-q", "-m", "drop key")                     # the key stays in history
    r = ship(proj)
    assert r.returncode == 1, r.stdout
    out = r.stdout
    assert "never_ship: RED" in out and "clone/raw/" in out
    assert "frame_copy: RED" in out and "public/shot.png" in out
    assert "secrets: RED" in out and "anthropic-key" in out and "git history" in out
    assert "gate: RED" in out and FAKE_KEY not in out


def test_ship_check_fast_is_not_logged(proj):
    r = ship(proj, "--fast")
    assert r.returncode == 0 and r.stdout.splitlines()[-1].startswith("RESULT: GREEN (--fast")
    assert not list((proj / "clone" / "evidence").glob("ship-*.log"))


def test_secret_selftest():
    assert run([sys.executable, str(SCRIPTS / "ship_check.py"), "--secret-selftest"], SCRIPTS).returncode == 0


# ---------------------------------------------------------------- one step name (P1-3)
def test_ship_step_constant_feeds_stage_quick_check_and_gates():
    sys.path.insert(0, str(CFV))
    import stage  # noqa: PLC0415
    assert stage.SHIP_STEP == "ship"
    assert stage.SHIP_STEP in stage.FINISH_STEPS and stage.SHIP_STEP in stage.ALWAYS
    import quick_check  # noqa: PLC0415
    assert stage.SHIP_STEP in quick_check.ORDER and "privacy_gate" not in quick_check.ORDER
    for f in ("quick_check.py", "gates.py", "stage.py"):
        src = (CFV / f).read_text()
        assert "privacy_gate" not in src, f
    g = (CFV / "gates.py").read_text()
    assert "from stage import SHIP_STEP" in g and 'results[SHIP_STEP]' in g and "ship_check.sh" in g


@pytest.mark.xfail(reason="worklist/next/build.js/check.js are other agents' files: passes after the c22 merge",
                   strict=False)
def test_ship_step_name_everywhere_after_merge():
    files = [PLUGIN / "hooks" / "build_hold.py", CFV / "next.py", PLUGIN / "workflows" / "build.js",
             PLUGIN / "workflows" / "check.js"]
    for f in files:
        src = f.read_text()
        assert "privacy_gate" not in src and "privacy-" not in src, f
    assert "SHIP_STEP" in (CFV / "next.py").read_text()
    for js in files[2:]:
        assert re.search(r"['\"]ship['\"]|ship_check", js.read_text()), js


# ---------------------------------------------------------------- words.py, task_rules
def _c19(path: str) -> str | None:
    r = subprocess.run(["git", "-C", str(REPO), "show", f"c89eaef:{path}"], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def _defs(src: str) -> dict[str, list]:
    out: dict[str, list] = {}
    for n in ast.parse(src).body:
        names = [n.name] if isinstance(n, (ast.FunctionDef, ast.ClassDef)) else \
            [t.id for t in n.targets if isinstance(t, ast.Name)] if isinstance(n, ast.Assign) else []
        for nm in names:
            out.setdefault(nm, []).append(n)
    return out


def test_words_harvesters_ast_equal_to_c19():
    """Every definition in words.py equals c19's in carry_over/deid_scan/surrogates, modulo 0.57.0's renames,
    reworded docstrings and the lazy `from deid_scan import known` (known now lives in the same module)."""
    base = "bench-clone/skills/verify-benchmark/scripts/"   # the paths at c89eaef
    srcs = [_c19(base + "carry_over.py"), _c19(base + "deid_scan.py"),
            _c19("bench-clone/skills/build-environment/scripts/surrogates.py")]
    if None in srcs:
        pytest.skip("c89eaef not in this repository")
    orig: dict[str, list] = {}
    for s in srcs:
        for k, v in _defs(s).items():
            orig.setdefault(k, []).extend(v)
    rename = {"GIVEN_NAMES": "FIRST", "FAMILY_NAMES": "LAST", "CRED": "_CRED", "GENERIC": "_GENERIC",
              "COMMON": "_COMMON", "distinct": "_distinct"}

    class Norm(ast.NodeTransformer):
        def visit_Name(self, node):
            node.id = rename.get(node.id, node.id)
            return node

    def dump(n):
        n = Norm().visit(ast.parse(ast.unparse(n)).body[0])
        for x in ast.walk(n):
            if isinstance(x, (ast.FunctionDef, ast.ClassDef)):
                x.name = rename.get(x.name, x.name)
                x.body = [b for b in x.body if not (isinstance(b, ast.ImportFrom) and b.module in ("deid_scan", "carry_over"))
                          and not (isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant)
                                   and isinstance(b.value.value, str))] or [ast.Pass()]
        return ast.dump(n)
    words = _defs((SCRIPTS / "words.py").read_text())
    diff, missing = [], []
    for nm, nodes in words.items():  # the c19-name aliases are one tuple assignment, not compared
        key = rename.get(nm, nm)
        if key not in orig:
            missing.append(nm)
            continue
        for i, n in enumerate(nodes):
            if dump(n) != dump(orig[key][min(i, len(orig[key]) - 1)]):
                diff.append(nm)
    assert not diff and not missing, (diff, missing)


def test_words_has_every_helper_callers_import():
    sys.path.insert(0, str(SCRIPTS))
    import words  # noqa: PLC0415
    for nm in ("spans", "fictional", "trivial", "harvest_names", "harvest_orgs", "harvest_context_names", "label_term",
               "weak_term", "FIELD_LABELS", "ORG_WORDS", "_GENERIC", "_COMMON", "_CRED", "_distinct", "known",
               "KNOWN_WORDS", "STREET_WORDS", "NICKNAMES"):
        assert hasattr(words, nm), nm


def _logic(src: str) -> str:
    """frame_citations' AST with its docstring dropped and every string constant blanked: the logic, not the wording."""
    import ast
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "frame_citations")
    fn.body = fn.body[1:] if isinstance(fn.body[0], ast.Expr) and isinstance(fn.body[0].value, ast.Constant) else fn.body
    for n in ast.walk(fn):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            n.value = ""
    return ast.dump(fn)


def test_frame_citations_logic_identical_and_recorded_forms_gone():
    old = _c19("bench-clone/skills/verify-benchmark/scripts/task_rules.py")
    if old is None:
        pytest.skip("c89eaef not in this repository")
    new = (SCRIPTS / "task_rules.py").read_text()
    assert _logic(new) == _logic(old)
    assert "surrogate" not in new[new.index("def frame_citations"):]
    assert "def recorded_forms" in old and "def recorded_forms" not in new
    assert "recorded_forms(" not in (SCRIPTS / "check_tasks.py").read_text()


def test_removed_modules_gone_and_unimported():
    for f in ("brand_scan.py", "brands.txt", "carry_over.py", "deid_scan.py", "served_scan.py", "privacy_gate.sh"):
        assert not (SCRIPTS / f).exists(), f
    mine = [CFV / "gates.py", CFV / "quick_check.py", CFV / "stage.py", *SCRIPTS.glob("*.py"), *SCRIPTS.glob("*.sh")]
    rx = re.compile(r"\b(import|from) (carry_over|deid_scan|brand_scan|served_scan)\b|privacy_gate\.sh|"
                    r"(deid_scan|carry_over|brand_scan|served_scan)\.py")
    hits = [f.name for f in mine if rx.search(f.read_text())]
    assert not hits, hits


# ---------------------------------------------------------------- harvesters (c19 test_carry_over cases, now on words.py)
sys.path.insert(0, str(SCRIPTS))
import words  # noqa: E402


@pytest.mark.parametrize("ocr,name", [
    ("Patient Name: Rebecca Quillbrook", "First Last after Patient Name"),
    ("Pt: Quillbrook, Rebecca J  MRN: 1", "Last, First Middle after Pt"),
    ("Subscriber: HOLLOWAY, GEORGIANA", "all caps after Subscriber"),
    ("Ordering/Referring Provider: Dr. Perpetua Halvard, MD", "a provider, title and credential dropped"),
])
def test_label_harvest(ocr, name):
    got = words.harvest_names(ocr)
    assert len(got) == 1 and len(got[0][1]) >= 1, (name, got)


@pytest.mark.parametrize("ocr", ["Name: Prior Authorization Request", "Patient Portal Access", "Status: Pending Review"])
def test_label_harvest_ignores_non_names(ocr):
    assert words.harvest_names(ocr) == []
@pytest.mark.parametrize("ocr,want", [
    ("2. PATIENT'S NAME (Last Name, First Name, Middle Initial)\nFESKILENKO, PRIMROSE\n", ("feskilenko", "primrose")),
    ("4 INSURED'S NAME PELLIGUPP, ZBIGNIEW", ("pelligupp", "zbigniew")),
    ("17 REFERRING PROVIDER DN WENDELINE BRASKERARDINE  17b NPI 2479092580", ("braskerardine", "wendeline")),
    ("Guarantor Wolfram Ulbretstone  DOS 10/26/2019", ("ulbretstone", "wolfram")),
    ("Admitted 03/06/2025  Attending Ottokar Haverletanis, MD (NPI 1775715310)", ("haverletanis", "ottokar")),
    ("Chart Review - Ulrika Ulbretstone  DOB 06/25/1968  MRN 52187544", ("ulbretstone", "ulrika")),
    ("Rendering Physician: Dr. Perpetua Halvard", ("halvard", "perpetua")),
    ("Subscriber Name  HOLLOWAY, GEORGIANA", ("holloway", "georgiana")),
])
def test_label_harvest_revenue_cycle(ocr, want):
    got = {(last, given[0]) for last, given, _ in words.harvest_names(ocr)}
    assert want in got, (ocr, got)


@pytest.mark.parametrize("ocr", ["Guarantor Relationship Self", "2. PATIENT'S NAME (Last Name, First Name, Middle Initial)",
                                 "Attending Physician Signature Required", "Coding Worklist  DOB  MRN",
                                 "Rendering Provider Details", "Account Summary  DOB 01/02/1990"])
def test_label_harvest_revenue_cycle_ignores_non_names(ocr):
    assert words.harvest_names(ocr) == [], words.harvest_names(ocr)
@pytest.mark.parametrize("line,want", [
    # roles, sort keys and audit-trail phrases after a person word are no person
    ("Sort by Delivery Method", []), ("Submitted by Front Desk", []), ("Created by Intake Specialist", []),
    ("Approved by Peer Reviewer", []), ("Submitted by Case Manager", []), ("Sort by Received Time", []),
    ("Assigned to Billing Coordinator", []),
    ("Signed by Wendeline Braskerardine", [("braskerardine", ["wendeline"], [])]),
    ("Approved by Seraphine Haverford", [("haverford", ["seraphine"], [])]),
])
def test_context_harvest_takes_only_name_shaped_runs(line, want):
    assert words.harvest_context_names(line) == want
