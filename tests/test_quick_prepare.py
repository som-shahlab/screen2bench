"""quick_prepare.py: the personal-data file from prep's draft without a model turn."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import quick_prepare  # noqa: E402
from quick_prepare import personal_data  # noqa: E402


def test_draft_terms_keep_names_and_drop_comments_and_ordinary_words_unless_a_record_names_them(tmp_path):
    draft = tmp_path / "pd_draft.txt"
    draft.write_text("# names in person context (3)\nQuillon Parkerson\nDrive\nAvenue Road\nPrice\nRiver\n\n")
    recs = tmp_path / "pd_draft_records.json"
    recs.write_text(json.dumps([{"name": "Price, Dana"}, {"address": "1 River Rd"}]))
    keep, dropped = personal_data(draft, recs)
    # a street word or one only an address uses goes, since it would block every honest commit that says "Drive" or
    # "River"; a surname that is also a word stays when a record names that person (Price)
    assert keep == ["Quillon Parkerson", "Price"] and dropped == 3


def test_the_intake_commit_never_keeps_a_recorded_date_in_the_config(tmp_path):
    """Intake commits the config before the recordings' dates are known, so its default clock may equal a recorded
    date; a scrub at HEAD alone would leave it in history. While the intake commit is the only one, prep scrubs the
    config into it."""
    import subprocess
    import sys
    from test_scrub import RECORDED, project
    root = project(tmp_path)
    cfg = root / "clone" / "config.json"
    cfg.write_text(json.dumps({**json.loads(cfg.read_text()), "clock": f"{RECORDED[0]}T09:00:00Z"}))
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "add", ".gitignore", "clone/config.json"], check=True)
    subprocess.run([*git, "commit", "-q", "--no-verify", "-m", "intake"], check=True)
    quick_prepare.fold_intake_config(root, sys.executable, root / "clone" / "private")
    out = lambda *a: subprocess.run([*git, *a], capture_output=True, text=True).stdout.strip()  # noqa: E731
    assert out("rev-list", "--count", "HEAD") == "1"
    assert RECORDED[0] not in out("show", "HEAD:clone/config.json")
    assert out("status", "--porcelain", "clone/config.json") == ""


def test_personal_data_never_keeps_a_lone_label_everyday_or_short_term(tmp_path):
    """A lone common word or a 3-letter fragment in personal_data.txt would block commits for nothing; a record or
    organisation naming the word does not keep it alone. A vendor's everyday-word product name stays; a full name and
    an ID-like short token stay."""
    draft = tmp_path / "pd_draft.txt"
    draft.write_text("Quorin Phone\nPhone\nGarden\nVok\nA7Z\nTrelian Vok\nOrchid\nFax Health Partners\nFax\n")
    recs = tmp_path / "pd_draft_records.json"
    recs.write_text(json.dumps([{"name": "Quorin Phone"}, {"name": "Lena Garden"}, {"name": "Trelian Vok"}]))
    (tmp_path / "pd_draft.json").write_text(json.dumps({
        "Orchid": {"category": "vendors and products"}, "Fax Health Partners": {"category": "organisations"}}))
    keep, dropped = personal_data(draft, recs)
    # a word a record names as a person stays even when short or everyday: Garden, Vok;
    # a label stays out even when a misread record holds it (Phone, Fax)
    assert keep == ["Quorin Phone", "Garden", "Vok", "A7Z", "Trelian Vok", "Orchid", "Fax Health Partners"] \
        and dropped == 2, keep
