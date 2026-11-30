"""c22 data1: the values-and-terms path with the hiding removed. prep's harvest writes clone/private/record_terms.json
and the packets carry the text as recorded (checklist lines deduped on the raw line); text_coverage reads the record
terms and keeps the exclusion (interface-text measures leave record values out), so write_ceilings still writes
ceilings.json; the brief's steps quote the recorded value; people() lists the recorded people from record_terms.json in
first-seen order, then the extra rows. Every value is invented."""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parent / "bench-clone" / "skills"
CV = SKILLS / "clone-from-videos" / "scripts"
TR = SKILLS / "trace-recordings" / "scripts"
sys.path[:0] = [str(CV), str(TR), str(SKILLS / "validate-benchmark" / "scripts")]

NAMES = "names in person context"


def terms_file(root: Path, terms: dict[str, str]) -> None:
    priv = root / "clone" / "private"
    priv.mkdir(parents=True, exist_ok=True)
    (priv / "record_terms.json").write_text(json.dumps(
        {t: {"category": c, "frames": 1, "first_frame": "v/f0", "review": False} for t, c in terms.items()}))


def frame(root: Path, name: str, text: str) -> None:
    from PIL import Image, ImageDraw
    d = root / "clone" / "frames" / "v"
    d.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (400, 300), "white")
    ImageDraw.Draw(im).text((10, 10), text, fill="black")
    im.save(d / f"{name}.jpg")


def test_packets_dedupe_on_the_raw_line_and_carry_values_as_recorded(tmp_path):
    """Two rows that differ only by their record values are two checklist lines (keyed on Values.key, as 0.57.0 did,
    they merged into one), each shown as recorded and kind "data"."""
    import prep
    root = tmp_path
    terms_file(root, {"Ada Quill": NAMES, "Bo Tarrant": NAMES})
    frame(root, "f0", "list")
    words = {"v/f0": [["Referral", 10, 10, 60, 20], ["Worklist", 64, 10, 120, 20],
                      ["Patient:", 10, 40, 60, 50], ["Ada", 64, 40, 84, 50], ["Quill", 88, 40, 120, 50],
                      ["Patient:", 10, 70, 60, 80], ["Bo", 64, 70, 80, 80], ["Tarrant", 84, 70, 130, 80]]}
    frames = [{"id": "v/f0", "name": "f0", "video": "v", "t": 0.0, "path": root / "clone" / "frames" / "v" / "f0.jpg"}]
    screens = [{"id": "s001", "visits": [["v/f0"]],
                "states": [{"id": "s001.1", "visits": [["v/f0"]], "core": frozenset({"referral", "worklist"})}]}]
    values = prep.values_for(root)
    sig = {"v/f0": frozenset({"referral", "worklist", "patient"})}
    prep.write_packets(root, root / "clone", screens, frames, {}, {"v/f0": "s001"}, words, sig, values)
    pk = json.loads((root / "clone" / "private" / "packets" / "s001" / "packet.json").read_text())
    rows = [c for c in pk["checklist"] if c["text"].startswith("Patient")]
    assert [c["text"] for c in rows] == ["Patient: Ada Quill", "Patient: Bo Tarrant"], pk["checklist"]
    assert all(c["kind"] == "data" for c in rows)
    assert [c["kind"] for c in pk["checklist"] if c["text"] == "Referral Worklist"] == ["ui"]
    priv = root / "clone" / "private"
    assert (priv / "packets" / "index.json").is_file()  # the prep-done marker
    blob = "".join(p.read_text() for p in priv.rglob("*") if p.is_file())
    assert "<PD>" not in blob and "<RV>" not in blob and not list(priv.glob("pd_draft*"))


def test_the_segmentation_signature_reads_values_key_by_default():
    """The one switch: "rv" (what 0.57/0.58 shipped and c21 builds were scored on) reads Values.key, so record values
    leave the screen signature; "raw" reads the line as recorded."""
    import prep
    values = prep.Values(["Ada Quill"], {"ada", "quill"})
    line = "Patient: Ada Quill"
    assert prep.SEG_KEY == "rv" and prep.ui_words(prep.seg_key(values, line)) == {"patient"}
    old = prep.SEG_KEY
    try:
        prep.SEG_KEY = "raw"
        assert prep.ui_words(prep.seg_key(values, line)) == {"patient", "ada", "quill"}
    finally:
        prep.SEG_KEY = old


def test_coverage_reads_record_terms_and_keeps_the_exclusion(tmp_path):
    import text_coverage as tc
    terms_file(tmp_path, {"Quorvex Health": "organisations"})
    assert tc.record_terms(tmp_path) == ["quorvex health"]
    assert tc.holds_record("Quorvex Health Portal", tc.record_terms(tmp_path))
    assert not tc.holds_record("Fax Queue", tc.record_terms(tmp_path))


def test_write_ceilings_writes_ceilings_json_with_a_text_ceiling_not_the_defaults(tmp_path):
    """ceilings.py imports record_terms from text_coverage: a missing name made write_ceilings fall back to the
    default targets silently. The record-value string is left out of the wanted strings, so the frame that shows every
    interface string scores 1.0."""
    import quick_prepare
    root = tmp_path
    ui = ["Referral Worklist", "Search Patients", "Assigned To", "Clinical Flags", "Activity History",
          "Quorvex Health Portal"]
    terms_file(root, {"Quorvex Health": "organisations"})
    for n in ("f0", "f1"):
        frame(root, n, "x")
    shown = "\n".join(ui[:-1])  # every interface string; the record-value string not drawn
    (root / "clone" / "frames" / "v" / "ocr.json").write_text(json.dumps({"frames": {"f0": shown, "f1": shown}}))
    pk = root / "clone" / "private" / "packets" / "s001"
    pk.mkdir(parents=True)
    (pk / "packet.json").write_text(json.dumps({"id": "s001", "checklist": [{"kind": "ui", "text": t} for t in ui]}))
    (root / "clone" / "private" / "brief.md").write_text("### s001 · page · T01 · tile · key frames v/f0, v/f1\n")
    line = quick_prepare.write_ceilings(root)
    assert "not written" not in line, (root / "clone" / "private" / "ceilings.log").read_text()
    got = json.loads((root / "clone" / "private" / "ceilings.json").read_text())
    assert got["s001"]["text"] == 1.0 and "look" in got["s001"], got


def test_value_kind_quotes_the_recorded_value_after_its_kind():
    import brief
    import draft_tasks as dt
    assert brief.value_kind("01/02/2025", False) == "a date '01/02/2025'"
    assert brief.value_kind("Ada Quill", True) == "a name or identifier 'Ada Quill'"
    assert brief.value_kind("Approved", False) == "the option or text 'Approved'"
    assert dt.OPTION.search("Status got " + brief.value_kind("Approved", False)).group(1) == "Approved"
    fill = dt.action({"what": "DOB got " + brief.value_kind("01/02/2025", False), "screen": "s001", "control": "DOB"},
                     "s001")[0]
    assert "a date '01/02/2025'" in fill["todo"] and "the recorded value" in fill["todo"]


def test_value_kind_cuts_a_long_value_at_120_characters_and_keeps_a_short_one_whole():
    import brief
    banner = "Martinez, Carlos | Eye Care Center | Home: (650) 555-2000 | DOB: 1962-08-22 | " * 3
    got = brief.value_kind(banner, True)
    quoted = got.split("'", 1)[1].rsplit("'", 1)[0]
    assert got.startswith("a ") and len(quoted) == 121 and quoted == banner.strip()[:120] + "…", got
    exact = "x" * 119 + "y"
    assert brief.value_kind(exact, True) == f"a name or identifier '{exact}'"  # 120 characters: whole, no mark


def test_people_lists_recorded_names_from_record_terms_in_first_seen_order_then_extra_rows(tmp_path):
    import brief
    priv = tmp_path / "clone" / "private"
    terms_file(tmp_path, {"Bo Tarrant": NAMES, "Tarrant": NAMES, "Quorvex Health": "organisations",
                          "Ada Quill": "unlabelled Last, First cells and Dr. names", "Cy Rook": "names after a field label"})
    (priv / "spare_people.json").write_text(json.dumps([{"name": "Dee Fenn", "dob": "1970-01-01", "mrn": "M1",
                                                         "phone": "555-0100"}]))
    assert brief.people(tmp_path) == ["recorded person 1: Bo Tarrant", "recorded person 2: Ada Quill",
                                      "recorded person 3: Cy Rook",
                                      "extra row: Dee Fenn | dob 1970-01-01 | mrn M1 | phone 555-0100"]


def test_the_brief_tells_the_builder_to_copy_recorded_values():
    text = (CV / "brief.py").read_text()
    for gone in ("never a name from a frame", "the commit hook replaces", "neutral names you invent",
                 "surrogate map", "any document body written new", "never the value", "values masked"):
        assert gone not in text, gone
    assert "copy them exactly" in text and "document bodies copied exactly" in text
