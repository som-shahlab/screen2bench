"""quick_check decision_check: a task that never checks a state area other tasks check (a fax sent, a referral
cleared) is flagged, so a hold-the-order task whose run faxes anyway cannot pass unnoticed."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import quick_check  # noqa: E402


def write(root: Path, tid: str, queries: list[str]) -> None:
    (root / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "tasks" / f"{tid}.json").write_text(json.dumps(
        {"id": tid, "evals": [{"type": "jmespath", "query": q, "expected_value": 1} for q in queries]}))


def test_a_task_missing_the_decision_other_tasks_check_is_flagged_and_a_complete_set_is_not(tmp_path):
    write(tmp_path, "easy", ["length(fax.sent)", "sort(fax.sent[0].attachments)", "patients.P1.cleared",
                             "norm(patients.P1.notes[0].content)"])
    write(tmp_path, "hold", ["sort(downloads)", "length(patients.P2.notes)"])
    flagged = {ln.split()[2]: ln.split(" never checks ")[1].split(", which")[0]
               for ln in quick_check.decision_gaps(tmp_path)}
    # hold is flagged for the fax and the worklist; easy only for the downloads hold checks (both directions count)
    assert flagged == {"easy": "downloads", "hold": "fax.sent, patients.cleared"}
    write(tmp_path, "hold", ["sort(downloads)", "length(patients.P2.notes)", "length(fax.sent)",
                             "patients.P2.cleared"])
    write(tmp_path, "easy", ["length(fax.sent)", "patients.P1.cleared", "sort(downloads)",
                             "norm(patients.P1.notes[0].content)"])
    assert quick_check.decision_gaps(tmp_path) == []


def test_two_tasks_with_the_same_checks_are_red_and_one_record_apart_is_not(tmp_path):
    """Tour stubs s011 and s013 checked the same end state, so one task was graded twice."""
    write(tmp_path, "tour-a", ["length(patients.P1.notes)", "patients.P1.notes[0].type"])
    write(tmp_path, "tour-b", ["patients.P1.notes[0].type", "length(patients.P1.notes)"])
    write(tmp_path, "tour-c", ["length(patients.P2.notes)", "patients.P2.notes[0].type"])
    lines = quick_check.duplicate_tasks(tmp_path)
    assert len(lines) == 1 and lines[0].startswith("tasks: tour-b checks exactly what tour-a checks"), lines
    write(tmp_path, "tour-b", ["length(patients.P3.notes)", "patients.P3.notes[0].type"])
    assert quick_check.duplicate_tasks(tmp_path) == []
