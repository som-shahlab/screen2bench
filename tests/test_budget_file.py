"""The budget comes from the launcher's .budget.json in the project folder, the same file every arm gets."""
import json, os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "hooks"))
import holds  # noqa: E402


def test_spend_reads_the_budget_file_and_names_spend_cost(tmp_path):
    (tmp_path / ".budget.json").write_text(json.dumps({"spent_usd": 2.5, "cap_usd": 9, "minutes": 30, "cap_min": 120}))
    sp = holds.spend(tmp_path)
    assert sp["cost_usd"] == 2.5 and "spent_usd" not in sp and sp["cap_min"] == 120


def test_old_private_spend_file_is_not_read(tmp_path):
    (tmp_path / "clone" / "private").mkdir(parents=True)
    (tmp_path / "clone" / "private" / "spend.json").write_text(json.dumps({"cost_usd": 2.5, "cap_usd": 9}))
    assert holds.spend(tmp_path) is None


def test_stale_or_malformed_budget_is_no_reading(tmp_path):
    f = tmp_path / ".budget.json"
    f.write_text(json.dumps({"spent_usd": 1, "cap_usd": 0}))
    assert holds.spend(tmp_path) is None
    f.write_text("{not json")
    assert holds.spend(tmp_path) is None
    f.write_text(json.dumps({"spent_usd": 1, "cap_usd": 9}))
    old = time.time() - holds.SPEND_STALE_S - 5
    os.utime(f, (old, old))
    assert holds.spend(tmp_path) is None
