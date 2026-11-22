"""The commit scrub never rewrites interface labels. prep drafts an organisation term the recordings show as a field
label or as fixed interface text for review (never mapped); scrub, the privacy autofix and the brand check spare a term
in the keep list (carry_over_allow.txt); a person's name is still replaced and carry_over still refuses a keep entry
holding a phone."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent / "bench-clone" / "skills"
PREP = PLUGIN / "trace-recordings" / "scripts" / "prep.py"
sys.path[:0] = [str(PLUGIN / "clone-from-videos" / "scripts"), str(PLUGIN / "verify-benchmark" / "scripts"),
                str(PREP.parent)]
import scrub  # noqa: E402
from test_scrub import project  # noqa: E402


def _prep():
    spec = importlib.util.spec_from_file_location("prep_s2", PREP)
    prep = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prep)
    return prep


def test_an_organisation_the_recordings_show_as_a_label_or_fixed_interface_text_is_drafted_for_review():
    prep = _prep()
    words = {"v1/f1": [["Plan Type: Gold", 10, 100, 120, 116], ["Member Portal", 600, 10, 700, 26],
                       ["Quorvex Partners", 10, 200, 140, 216]],
             "v2/f4": [["Member Portal", 601, 11, 701, 27], ["Status: open", 10, 100, 110, 116]]}
    texts = {fid: "\n".join(t for t, _ in prep.lines_of(w)) for fid, w in words.items()}
    org = "organisations"
    found = {k.lower(): {"term": k, "cat": org, "frames": ["v1/f1"]}
             for k in ("Plan Type", "Member Portal", "Quorvex Partners")}
    out = prep.drop_interface_names(found, texts, words)
    assert {e["term"] for e in out.values() if e.get("label_org")} == {"Plan Type", "Member Portal"}
    assert not out["quorvex partners"].get("review")  # a value in a record stays mapped


def _staged(root: Path, keep: str) -> str:
    (root / "clone" / "private" / "surrogates-surrogate_records.json").write_text(json.dumps({"maps": {
        "name": {"quillon": "zavik", "parkerson": "dunmore"}, "fullname": {"quillon parkerson": "Zavik Dunmore"},
        "organization": {"Plan Type": "Zentor Group"}}, "dates": []}))
    (root / "clone" / "carry_over_allow.txt").write_text(keep)
    (root / "data" / "seed.json").write_text(json.dumps({"label": "Plan Type", "patient": "Quillon Parkerson"}))
    subprocess.run(["git", "-C", str(root), "add", "data/seed.json"], check=True)
    scrub.staged_mode(root, root)
    return (root / "data" / "seed.json").read_text()


def test_the_staged_scrub_keeps_a_label_in_the_keep_list_and_still_replaces_a_persons_name(tmp_path):
    out = _staged(project(tmp_path), "Plan Type  # field label the recording shows\n"
                                     "Quillon Parkerson  # not allowed: a listed person\n")
    assert "Plan Type" in out and "Zentor" not in out
    assert "Quillon" not in out and "Zavik Dunmore" in out


def test_without_a_keep_entry_the_mapped_label_is_still_replaced(tmp_path):
    out = _staged(project(tmp_path), "")
    assert "Zentor Group" in out


def test_a_keep_entry_holding_a_phone_keeps_nothing_and_carry_over_still_refuses_it(tmp_path):
    import carry_over  # noqa: PLC0415
    root = project(tmp_path)
    (root / "clone" / "carry_over_allow.txt").write_text("Plan Type 650-321-4567  # front desk\nMedicare  # program\n")
    assert carry_over.keep_terms(root) == {"medicare"}
    entries, _ = carry_over.load_allow(root / "clone" / "carry_over_allow.txt", "clone/carry_over_allow.txt")
    assert carry_over.allow_problem(entries[0][1], entries[0][2], set()) == "a phone or fax number"


def test_the_keep_list_never_passes_a_brand_and_a_private_drop_line_does(tmp_path):
    """carry_over_allow.txt ships, so a kept brand would ship with it: the keep list never clears one. A drafted name
    that is interface text is dropped as `#- <name>` in clone/private/brands.txt (never shipped), honoured only for a
    drafted organisation a recording frame shows as a label (otherwise the name stays a brand)."""
    import brand_scan  # noqa: PLC0415
    brand = "Zentrova Mutual"
    root = project(tmp_path)
    (root / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "private" / "brands.txt").write_text(brand + "\n")   # the plugin ships no names
    (root / "app.js").write_text(f"const vendor = '{brand}';\n")
    run = lambda: subprocess.run([sys.executable, str(Path(brand_scan.__file__)), "app.js"], cwd=root,  # noqa: E731
                                 capture_output=True, text=True, timeout=60)
    assert run().returncode != 0
    (root / "clone" / "carry_over_allow.txt").write_text(f"{brand}  # the app's own product name, public\n")
    r = run()
    assert r.returncode != 0 and "RED app.js:1 brand" in r.stdout, r.stdout
    (root / "clone" / "private" / "brands.txt").write_text(f"#- {brand}\n")
    r = run()
    assert r.returncode != 0 and "note: brand drop ignored" in r.stdout, r.stdout   # self-certified: not drafted
    (root / "clone" / "private" / "pd_draft.json").write_text(json.dumps({brand: {"category": "organisations"}}))
    (root / "clone" / "frames" / "v1").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "frames" / "v1" / "ocr.json").write_text(json.dumps({"f001": f"Home\n{brand}\nQueue\n"}))
    r = run()
    assert r.returncode == 0 and "WARN brand drop honoured" in r.stdout, r.stdout
