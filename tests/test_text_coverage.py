"""text_coverage.py: recorded interface text the clone's shipped code lacks, per screen, without OCR junk."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
from text_coverage import coverage  # noqa: E402


def test_missing_strings_are_listed_per_screen_and_junk_data_and_plugin_tools_do_not_count(tmp_path):
    root = tmp_path / "p"
    for d in ("app", "tools", "clone/private/packets/s001"):
        (root / d).mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "app" / "fax.js").write_text('h("Fax Queue"); h("Home Meds"); h("Signed &amp; Held")')
    (root / "tools" / "replay.py").write_text('"Hold for preview"')  # the plugin's tools are not the clone
    (root / "clone" / "private" / "packets" / "s001" / "packet.json").write_text(json.dumps({"checklist": [
        {"kind": "ui", "text": t} for t in ("Fax Queue", "Home Med", "Signed & Held", "Hold for preview", "SG",
                                           "= Qx", "<PD> Room")] + [{"kind": "data", "text": "Delay send"}]}))
    res = coverage(root, root / "clone" / "private" / "packets")
    # a cut-off last word matches as a prefix; HTML escapes are ignored; junk and masked data are never asked for
    assert res["screens"]["s001"] == {"total": 4, "missing": ["Hold for preview"]}
    assert (res["found"], res["total"]) == (3, 4)
    from text_coverage import WARN_BELOW  # noqa: PLC0415
    assert WARN_BELOW == 0.7 and res["coverage"] >= WARN_BELOW  # the bar stays at 0.7: a higher one pulls builds toward the metric


def test_a_string_holding_a_record_term_is_never_asked_for_but_a_review_term_is(tmp_path):
    root = tmp_path / "p"
    (root / "clone" / "private" / "packets" / "s001").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "clone" / "private" / "record_terms.json").write_text(json.dumps({
        "Quorvex Health": {"category": "organisations", "review": False},
        "Preferred Reference": {"category": "organisations", "review": True}}))  # a label prep marked for review
    (root / "clone" / "private" / "packets" / "s001" / "packet.json").write_text(json.dumps({"checklist": [
        {"kind": "ui", "text": t} for t in ("QUORVEX HEALTH Portal", "Preferred Reference", "Fax Queue")]}))
    res = coverage(root, root / "clone" / "private" / "packets")
    assert res["screens"]["s001"] == {"total": 2, "missing": ["Preferred Reference", "Fax Queue"]}


def test_the_brief_never_lists_a_string_holding_a_record_term_as_interface_text_to_copy(tmp_path):
    """review_021_diff: brief.py wrote the same strings into brief/T*.md as exact text to copy (critics read them)."""
    import brief
    root = tmp_path / "p"
    (root / "clone" / "private" / "packets" / "s001").mkdir(parents=True)
    (root / "clone" / "private" / "record_terms.json").write_text(json.dumps(
        {"Quorvex Health": {"review": False}, "Velmora Clinic": {"category": "organisations", "review": False}}))
    (root / "clone" / "private" / "packets" / "s001" / "packet.json").write_text(json.dumps({"id": "s001", "checklist": [
        {"kind": "ui", "text": t} for t in ("Quorvex Health Portal", "VELMORA CLINIC", "Fax Queue")]}))
    assert brief.screens_of(root)[0]["ui"] == ["Fax Queue"]
