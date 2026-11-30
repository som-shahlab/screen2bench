"""0.51.3: the checks keep only the plugin's own task rules (CLEAN_SPEC): no copied validator logic, a task parked
only when it cannot be done or cannot tell doing from not doing, reach judged by the fold alone, no default checker."""
import subprocess
import sys
from pathlib import Path


BC = Path(__file__).resolve().parents[1] / "bench-clone"
SCRIPTS = BC / "skills" / "validate-benchmark" / "scripts"
CFV = BC / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(CFV))
import check_tasks as ct  # noqa: E402
import reach  # noqa: E402
import walk_golden as wg  # noqa: E402

def test_validity_is_only_what_makes_a_task_undoable_or_blind():
    validity = {k for k, v in ct.RED_CLASS.items() if v == ct.VALIDITY}
    assert validity == {"V1", "V2", "V3", "V10", "V11"}
    for check in ("V4", "V4c", "V5", "V8", "V12", "A13", "A14", "A15"):
        assert ct.red_class(check, "anything") == ct.BAR
    assert not {"A11", "A16", "A17"} & (set(ct.NAMES) | set(ct.ORDER) | set(ct.DYNAMIC) | set(ct.STATIC))


def test_no_copied_scorer_logic_ships():
    for name in ("_opposite_decision", "_OUTCOMES", "_e8a_rows", "E8A_REMEDY", "_a11_rows", "_counted"):
        assert not hasattr(wg, name), name
    for f in ("a11_provenance.py", "told_values.py"):
        assert not (SCRIPTS / f).exists(), f
    text = "\n".join(p.read_text(errors="replace") for p in BC.rglob("*") if p.is_file() and p.suffix in (".py", ".md", ".json", ".js", ".sh"))
    for term in ("real test", "bench_validate", "reference checker", "E5f", "E8a", "E5b"):
        assert term not in text, term


def test_reach_judges_only_the_fold():
    assert reach.PARTS == ("fold",) and reach.CLASS == {"fold": "below the fold"}
    # (a, b, below the fold, row place, typed at a sign-in): a row-9 edge and a typed edge both count as reached
    edges = [("/", "/list", False, -1, False), ("/list", "/rec/9", False, 8, False), ("/rec/9", "/payer", False, -1, True),
             ("/", "/low", True, -1, False)]
    got = reach.reach_set("/", edges)
    assert {"/list", "/rec/9", "/payer"} <= got and "/low" not in got
    assert not hasattr(reach, "click_only_sign_ins")


def test_validate_runs_no_checker_unless_named(tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    flag = tmp_path / "ran"
    (tools / "bench_validate.py").write_text(f"open({str(flag)!r}, 'w').write('x')\n")
    p = subprocess.run([sys.executable, str(CFV / "validate.py"), str(tmp_path)], capture_output=True, text=True,
                       timeout=60)
    assert p.returncode == 0 and "no task checker given" in p.stdout and not flag.exists()
