"""prep.py on a tiny synthetic recording: frames de-duplicated, screens grouped, a planted name in the personal-data
draft and masked (or surrogated) in every packet."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import fonts  # tests/fonts.py: a TrueType font on macOS and Linux
import pytest

HERE = Path(__file__).resolve().parent
PREP = HERE.parent / "bench-clone" / "skills" / "trace-recordings" / "scripts" / "prep.py"
sys.path.insert(0, str(PREP.parents[2] / "verify-benchmark" / "scripts"))

NAME, MRN = "QUILLBROOK, REBECCA", "48213307"
pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("tesseract")),
                                reason="needs ffmpeg and tesseract")


def _screen(kind: str, cursor: int):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (960, 540), "white")
    d = ImageDraw.Draw(im)
    big, f = fonts.font(26), fonts.font(20)
    d.rectangle([0, 0, 960, 60], fill=(31, 78, 121))
    d.text((20, 15), "Supply Portal", font=big, fill="white")
    if kind == "worklist":
        d.text((20, 90), "Referral Worklist", font=big, fill="black")
        d.text((20, 160), f"Patient: {NAME}    DOB: 08/23/1962", font=f, fill="black")
        d.text((20, 200), f"MRN: {MRN}", font=f, fill="black")
        d.text((20, 260), "Open Referral     Refresh List     Assign Owner", font=f, fill="black")
    else:
        d.text((20, 90), "Order Detail", font=big, fill="black")
        d.text((20, 160), "Equipment: Standard Wheelchair", font=f, fill="black")
        d.text((20, 200), "Delivery Method: Courier", font=f, fill="black")
        d.text((20, 260), "Submit Order     Cancel Order     Print Summary", font=f, fill="black")
    d.rectangle([700 + cursor, 400, 706 + cursor, 406], fill="black")  # a cursor
    return im


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    root = tmp_path_factory.mktemp("prep")
    (root / "clone").mkdir()
    (root / "recordings").mkdir()
    src = root / "src"
    src.mkdir()
    # 4 fps: worklist 0-3 s (the cursor moves once), order detail 3-6 s, worklist again 6-9 s
    plan = [("worklist", 0)] * 6 + [("worklist", 12)] * 6 + [("detail", 0)] * 12 + [("worklist", 0)] * 12
    for i, (kind, cur) in enumerate(plan):
        _screen(kind, cur).save(src / f"f{i:03d}.png")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-framerate", "4", "-i", str(src / "f%03d.png"),
                    "-c:v", "mpeg4", "-q:v", "2", "-pix_fmt", "yuv420p", str(root / "recordings" / "rec1.mp4")],
                   check=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / ".gitignore").write_text("clone/frames/\nclone/private/\nrecordings/\nsrc/\n")
    return root


def _prep(root: Path, *extra: str) -> str:
    r = subprocess.run([sys.executable, str(PREP), "--clone", str(root / "clone"), "--threshold", "0.0001", *extra],
                       cwd=root, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


@pytest.fixture(scope="module")
def ran(project):
    return project, _prep(project)


def _packets(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): p.read_text() for p in (root / "clone" / "private" / "packets").rglob("*")
            if p.is_file()}


def test_one_summary_line_without_values(ran):
    root, out = ran
    lines = out.strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("PREP: "), out
    assert "quillbrook" not in out.lower() and MRN not in out


def test_near_identical_frames_are_deduped(ran):
    root, _ = ran
    idx = json.loads((root / "clone" / "private" / "packets" / "index.json").read_text())
    frames = idx["frames"]
    dups = {f: e["dup_of"] for f, e in frames.items() if "dup_of" in e}
    assert dups, "the cursor move and the revisit must be duplicates"
    times = {f: int(f.rsplit("_t", 1)[1]) for f in frames}
    # the revisit (after the detail screen, t >= 6 s) duplicates a worklist frame from the first 3 s
    assert any(times[f] >= 60 and times[o] < 30 for f, o in dups.items())
    words = json.loads((root / "clone" / "frames" / "rec1" / "ocr_words.json").read_text())
    assert set(words["frames"]) == {f.split("/")[1] for f in frames if f not in dups}, "only kept frames are OCR'd"


def test_screens_grouped_across_a_revisit(ran):
    root, _ = ran
    idx = json.loads((root / "clone" / "private" / "packets" / "index.json").read_text())
    assert [s["id"] for s in idx["screens"]] == ["s001", "s002"]
    by_t = sorted((int(f.rsplit("_t", 1)[1]), e["screen"]) for f, e in idx["frames"].items())
    first, middle, last = by_t[0][1], [s for t, s in by_t if 30 <= t < 60], by_t[-1][1]
    assert first == last == "s001" and set(middle) == {"s002"}
    s1 = idx["screens"][0]
    assert s1["visits"] == 2 and 1 <= len(s1["key_frames"]) <= 3
    for p in s1["key_frames"]:
        assert (root / p).is_file() and p.startswith("clone/frames/")


def test_name_in_draft_and_masked_in_packets(ran):
    root, _ = ran
    draft = (root / "clone" / "private" / "pd_draft.txt").read_text()
    terms = [ln.strip().lower() for ln in draft.splitlines() if ln.strip() and not ln.startswith("#")]
    assert "quillbrook" in terms and "rebecca quillbrook" in terms and MRN in terms
    from deid_scan import Terms  # the draft is a valid terms file: it catches the name as shipped text would hold it
    assert Terms(root / "clone" / "private" / "pd_draft.txt").hits("Rebecca Quillbrook")
    packets = _packets(root)
    blob = "\n".join(packets.values()).lower()
    assert "quillbrook" not in blob and "rebecca" not in blob and MRN not in blob and "08/23/1962" not in blob
    s1 = json.loads(packets["clone/private/packets/s001/packet.json"])
    texts = [c["text"] for c in s1["checklist"]]
    assert any("<PD>" in t and t.lower().startswith("patient") for t in texts), texts
    assert any("Referral Worklist" in t for t in texts) and any(c["kind"] == "ui" for c in s1["checklist"])
    assert s1["colours"] and s1["colours"][0]["hex"] == "#ffffff"
    assert s1["layout"]["bands"][0]["box"][1] == 0 and s1["layout"]["bands"][0]["colour"] != "mixed"


def test_surrogate_map_replaces_instead_of_masking(project):
    root = project
    mp = root / "clone" / "private" / "surrogates-seed.json"
    mp.parent.mkdir(parents=True, exist_ok=True)  # under xdist this test can run before the one that made it
    mp.write_text(json.dumps({"maps": {"name": {"quillbrook": "harper", "rebecca": "susan"}}}))
    try:
        _prep(root)
        s1 = json.loads((root / "clone" / "private" / "packets" / "s001" / "packet.json").read_text())
        line = next(c["text"] for c in s1["checklist"] if c["text"].lower().startswith("patient"))
        assert "HARPER" in line.upper() and "quillbrook" not in line.lower(), line
    finally:
        mp.unlink()


def test_draft_surrogate_map_when_config_exists(project):
    root = project
    cfg = root / "clone" / "config.json"
    cfg.write_text(json.dumps({"base_url": "http://127.0.0.1:9", "clock": "2026-02-02T09:00:00Z"}))
    try:
        out = _prep(root)
        assert "surrogate map made" in out
        mp = json.loads((root / "clone" / "private" / "surrogates-pd_draft_surrogates.json").read_text())
        assert "quillbrook" in mp["maps"]["name"]
        s1 = json.loads((root / "clone" / "private" / "packets" / "s001" / "packet.json").read_text())
        line = next(c["text"] for c in s1["checklist"] if c["text"].lower().startswith("patient"))
        surname = mp["maps"]["name"]["quillbrook"]
        assert surname.lower() in line.lower() and "quillbrook" not in line.lower(), line
    finally:
        cfg.unlink()
        for p in (root / "clone" / "private").glob("*surrogates*"):
            p.unlink()


def test_draft_drops_field_labels_picked_up_as_names_and_keeps_names():
    """The DME draft blocked 16 of the portal's 198 interface strings with label words taken for names."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("prep_t", PREP)
    prep = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(PREP.parent))
    spec.loader.exec_module(prep)
    texts = {"f1": "Preferred Language: English\nAuth Reference #: AR-1\nPatient: Zorblax Quintavel",
             "f2": "Preferred Language: Spanish\nAuth Reference: AR-2\nSeen by Dr. Quintavel"}
    c0, c1, c2 = prep.CATS[:3]
    found = {k.lower(): {"term": k, "cat": c, "frames": ["f1"]} for k, c in [
        ("Preferred Language", c0), ("Language", c0), ("Reference", c0), ("Auth Reference", c0),
        ("Zorblax Quintavel", c0), ("Quintavel", c0), ("Once", c1), ("Zorblax", c1), ("Brown", c2),
        ("Dorothy Brown", c2), ("Preferred Reference", "organisations"), ("Language Health", "organisations"),
        ("Quorvex Partners", "organisations")]}
    out = prep.drop_interface_names(found, texts)
    assert len(out) == len(found)  # nothing is dropped silently
    assert {e["term"] for e in out.values() if not e.get("review")} == {
        "Zorblax Quintavel", "Quintavel", "Zorblax", "Brown", "Dorothy Brown", "Once", "Language Health",
        "Quorvex Partners"}  # an organisation with an organisation-type word, or a non-label word, stays mapped
    assert {e["term"] for e in out.values() if e.get("review")} == {
        "Preferred Language", "Language", "Reference", "Auth Reference", "Preferred Reference"}
    # a label-shaped organisation (labels under a Payer heading) is left out of the surrogate map
    assert {e["term"] for e in out.values() if e.get("label_org")} == {"Preferred Reference"}


def test_draft_lists_payers_and_providers_from_table_columns_and_labels_not_the_interface_beside_them():
    """Payers shown as bare cells under a Payer column, and values after "Coverage:", are drafted (a missed one could
    ship in a file the agent writes from the recording). The cells beside the column (status,
    department) and the form rows under a Provider heading are interface and stay out."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("prep_c", PREP)
    prep = importlib.util.module_from_spec(spec)
    sys.path[:0] = [str(PREP.parent), str(PREP.parents[2] / "verify-benchmark" / "scripts")]
    spec.loader.exec_module(prep)
    words = {"f1": [["Patient", 10, 100, 70, 116], ["Payer", 300, 100, 345, 116], ["Status", 520, 100, 570, 116],
                    ["Quorvex Health Partners", 300, 130, 470, 146], ["Pending", 520, 130, 580, 146],
                    ["Zentrava Mutual", 300, 160, 420, 176], ["Ophthalmology - Retina", 302, 190, 480, 206]],
             "f2": [["Provider", 10, 100, 80, 116], ["Medication Name", 10, 130, 140, 146],
                    ["Phone: Not on File", 10, 160, 150, 176], ["Ilsabet Varnokov", 12, 190, 140, 206]]}
    texts = {fid: "\n".join(t for t, _ in prep.lines_of(w)) for fid, w in words.items()}
    texts["f3"] = "Reviewed Coverage: Brontavia Care Plan\nProvider: Delphine Ostravik\nStatus: Pending"
    active = {e["term"] for e in prep.pd_terms(texts, words).values() if not e.get("review")}
    assert {"Quorvex Health Partners", "Zentrava Mutual", "Brontavia Care Plan"} <= active
    assert {"Ilsabet Varnokov", "Delphine Ostravik"} <= active
    assert not {"Pending", "Ophthalmology - Retina", "Medication Name", "Phone: Not on File", "Status"} & active
    # a payer picker: 3+ aligned plan names ending in a payer word, no header; an EHR menu of tabs is not one
    picker = {"f4": [["Yolvane Health Alliance", 400, 200, 560, 216], ["Trestwick Care Plan", 400, 230, 540, 246],
                     ["Quimby Partners", 400, 260, 510, 276], ["Chart Summary", 10, 200, 100, 216],
                     ["Wellness Reminders", 10, 230, 130, 246], ["Outside Records", 10, 260, 120, 276]]}
    ptexts = {fid: "\n".join(t for t, _ in prep.lines_of(w)) for fid, w in picker.items()}
    pact = {e["term"] for e in prep.pd_terms(ptexts, picker).values() if not e.get("review")}
    assert {"Yolvane Health Alliance", "Trestwick Care Plan", "Quimby Partners"} <= pact
    assert not {"Chart Summary", "Wellness Reminders", "Outside Records"} & pact


def test_draft_lists_no_person_from_a_provider_label_holding_interface_words():
    """A label value with one non-dictionary word is not a person by itself: "Referring Provider: Same As PCP" must
    not list "Same Pcp" or "Pcp", nor "Ordering Provider: System Interface" list "System Interface", or the scrub would
    rewrite the interface. A harvested person needs a listed first name or surname, or a word no dictionary has; an
    acronym in capitals counts for neither. Real names after the same labels stay."""
    prep = _prep_module("prep_iface")
    lines = ["Referring Provider: Same As PCP", "Ordering Provider: System Interface",
             "Referring Provider: Delphine Ostravik", "Ordering Provider: Mary Brown"]
    texts = {f"v/{c}{i}": ln for i, ln in enumerate(lines) for c in "fg"}  # each on two frames
    active = {e["term"] for e in prep.pd_terms(texts, None).values() if not e.get("review")}
    assert not {"Same Pcp", "Pcp", "Same As Pcp", "System Interface", "Interface"} & active, active
    assert {"Delphine Ostravik", "Mary Brown"} <= active, active


def _prep_module(name: str):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, PREP)
    prep = importlib.util.module_from_spec(spec)
    sys.path[:0] = [str(PREP.parent), str(PREP.parents[2] / "verify-benchmark" / "scripts")]
    spec.loader.exec_module(prep)
    return prep


def test_two_tab_chart_is_two_screens_a_scrolled_list_one_and_blank_or_loading_frames_none():
    """A chart's Referral, Flags, Services, Procedures and Diagnoses tabs must not fold into one screen (the header,
    sidebar and tab strip can outweigh the tab's text), and blank or loading frames are not screens. Two tabs under
    one chart shell are two screens; a worklist scrolled by a few rows stays one screen; blank
    and loading frames are in none."""
    import numpy as np
    prep = _prep_module("prep_tabs")
    w = lambda *s: frozenset(x for t in s for x in t.split())  # noqa: E731
    shell = w("emr storyboard basket reporting schedule referrals patient search chart summary general diagnoses "
              "services flags coverages sidebar demographics allergies clear worklist back")
    head = w("emr storyboard basket reporting schedule referrals worklist search refresh filter status department "
             "payer admitted elective class owner assigned priority received", " ".join(f"col{i}" for i in range(30)))
    tab_a = w("code description primary secondary type laterality onset resolved chronic noted")
    tab_b = w("cpt units modifier authstatus requested approved denied quantity rendering billing")
    rows1 = w("ophthal ent cardio radiol pending urgent routine inpatient outpatient")  # 9 words under a 50-word head
    rows2 = w("neuro ortho pulmon derm approved denied review hold expired")
    plan = ([("blank", frozenset(), ""), ("loading", w("loading"), "Loading...")]
            + [("list", head | rows1, "")] * 2 + [("scrolled", head | rows2, "")] * 3
            + [("tab_a", shell | tab_a, "")] * 2 + [("tab_b", shell | tab_b, "")] * 3
            + [("tab_a", shell | tab_a, "")] + [("list", head | rows1, "")])
    frames = [{"id": f"rec1/f{i:02d}", "video": "rec1", "thumb": np.zeros((4, 4))} for i in range(len(plan))]
    sig = {f["id"]: s for f, (_, s, _) in zip(frames, plan)}
    kind = {f["id"]: k for f, (k, _, _) in zip(frames, plan)}
    skip = {f["id"] for f, (_, s, t) in zip(frames, plan) if prep.transient(s, t)}
    assert {kind[x] for x in skip} == {"blank", "loading"} and len(skip) == 2
    screens, where = prep.group(frames, {}, sig, skip)
    by_kind: dict[str, set] = {}
    for f in frames:
        by_kind.setdefault(kind[f["id"]], set()).add(where.get(f["id"]))
    assert by_kind["blank"] == by_kind["loading"] == {None}
    assert len(by_kind["tab_a"]) == len(by_kind["tab_b"]) == len(by_kind["list"]) == 1
    assert by_kind["tab_a"] != by_kind["tab_b"], "two tabs of one chart are two screens"
    assert by_kind["scrolled"] == by_kind["list"], "a scrolled worklist is the worklist"
    assert len(screens) == 3


def test_a_patients_name_in_a_title_bar_stays_a_name_not_a_vendor(tmp_path):
    """A patient's name in a title bar seen on 3+ frames ("App - First Last - TRAINING") stays a name: pd_terms does
    not re-file it as a vendor, so its first name stays among the masker's name tokens and a lone first name elsewhere
    is replaced. Names win."""
    prep = _prep_module("prep_title_name")
    texts = {f"v/f{i}": f"Zentrova - Ada Quill - TRAINING\nPatient: Ada Quill\nVisit {i}" for i in range(3)}
    found = prep.pd_terms(texts, None)
    assert found["ada quill"]["cat"] in prep.CATS[:3], found["ada quill"]
    clone = tmp_path / "clone"
    prep.write_draft(clone, found, 3, 3)
    assert "Ada" not in prep.masker_for(tmp_path)("Called Ada back at noon")


def test_tab_strip_words_are_not_vendors_but_a_coined_or_branded_name_is():
    """A tab strip's everyday words (Medications, Problem List, Appeals) are not the software's name, so the scrub
    never turns every "Appeals" into an organisation surrogate. A title segment needs a word no dictionary has; a brand after "Powered by" or before
    a trademark sign counts as before."""
    prep = _prep_module("prep_tabs")
    if not prep_known("medications"):
        pytest.skip("no system word list")
    texts = {f"v/f{i}": "Zentrova • Medications • Problem List • Appeals • Denials • Eligibility • Settings\n"
                        f"Encounters\nRow {i}\nPowered by Lighthouse" for i in range(3)}
    got = set(prep.vendor_terms(texts))
    assert got == {"Zentrova", "Lighthouse"}, got
    # a 3-segment window title keeps an everyday-word product name: only a tab strip needs a coined word
    titles = {f"v/t{i}": f"Harbor Light - Ada Quill - TRAINING\nRow {i}" for i in range(3)}
    assert "Harbor Light" in set(prep.vendor_terms(titles))


def prep_known(word: str) -> bool:
    from deid_scan import known
    return known(word)


def test_draft_never_lists_a_lone_everyday_label_or_short_word_as_a_name_but_keeps_the_full_name():
    """A common word or a 3-letter fragment listed alone as a name would block commits (and invite deleting terms
    from personal_data.txt to get past the gate). A lone dictionary word, interface label or non-ID
    fragment under 4 characters is never a name or organisation term; the full name holding it stays."""
    prep = _prep_module("prep_weak")
    lines = ["Provider: Mary Baker", "Provider: Trelian Vok", "Provider: Ilsabet Varnokov"]
    texts = {f"v/{c}{i}": ln for i, ln in enumerate(lines) for c in "fg"}
    active = {e["term"] for e in prep.pd_terms(texts, None).values() if not e.get("review")}
    assert {"Mary Baker", "Trelian Vok", "Ilsabet Varnokov", "Varnokov"} <= active, active
    # a person harvester's short or everyday-word surname stays listed; only labels drop
    assert {"Baker", "Vok"} <= active, active
    import carry_over as co
    for weak in ("Fax", "Date", "Name", "Address", "Status", "Phone", "garden", "Vok", "ab"):
        assert co.weak_term(weak), weak
    for ok in ("A7Z", "123", "Q9", "Varnokov", "Ann Baker", "Quorin Phone", "Zentrava Mutual"):
        assert not co.weak_term(ok), ok
    assert not co.weak_term("Garden", everyday_ok=True) and co.weak_term("Status", everyday_ok=True)


def test_a_brand_mark_in_the_chrome_is_a_vendor_but_ui_compounds_and_codes_are_not():
    """Product names in a window header and persistent labels are drafted as vendors. A camelCase or 5+ letter
    all-capitals word no dictionary has, in the chrome, is drafted as a vendor; Dashboard-like compounds and codes stay."""
    prep = _prep_module("prep_chrome")
    if not prep_known("medications"):
        pytest.skip("no system word list")
    texts = {f"v/f{i}": f"ZenFaxo Pro\nOrders\nHCPCS Workqueue Toolbar\nKLORVEX TRAINING\nRow {i}" for i in range(5)}
    got = set(prep.vendor_terms(texts))
    assert {"ZenFaxo", "KLORVEX"} <= got and not got & {"HCPCS", "Workqueue", "Toolbar", "Orders"}, got
    rare = {f"v/f{i}": ("QuorTrak\n" if i < 2 else "Orders\n") + f"x QuorTrak y\nRow {i}" * (i == 9) for i in range(10)}
    assert "QuorTrak" not in set(prep.vendor_terms(rare)), "on 2 of 10 frames' first line and nowhere else: not chrome"


def test_a_coined_capitals_then_lower_word_in_the_top_bar_is_a_vendor_but_names_ui_words_and_content_are_not():
    """A product's name in the window/tab bar (a thin band at the top of the frame, on a few screens), written as a
    capitals run then lower case: neither camelCase nor all capitals, on no 3+ segment title and not the first text
    line, is caught by no other vendor rule. Such a coined word in the top band on
    TITLE_FRAMES+ frames is drafted as a vendor; one on fewer frames, a dictionary word, a plain Capitalised coined
    interface word (2 shown by every PA build), the same shape lower on the screen and a person's name are not."""
    prep = _prep_module("prep_topbar")
    if not prep_known("lantern"):
        pytest.skip("no system word list")

    def frame(i: int) -> list:  # 1280 x 720: the bar at y 8-22, page text below, a footer sets the height
        bar = ["Home", "VANtrelo", "Orders", "LANtern", "Kestrova", "ZARelle", "Ilsabet"]
        bar += ["QUIssane"] * (i < prep.TITLE_FRAMES - 1)
        recs, x = [], 10
        for w in bar:
            recs.append([w, x, 8, x + 60, 22])
            x += 150
        return recs + [["MORvanta Queue", 40, 300, 240, 320], ["Provider: Ilsabet Varnokov", 40, 340, 400, 360],
                       [f"Row {i}", 40, 690, 120, 712]]
    words = {f"v/f{i}": frame(i) for i in range(6)}
    texts = {fid: "\n".join(t for t, _ in prep.lines_of(ws)) for fid, ws in words.items()}
    got = set(prep.vendor_terms(texts, words, {"zarelle"}))
    assert "VANtrelo" in got, got
    assert not got & {"QUIssane", "Home", "Orders", "LANtern", "Kestrova", "MORvanta", "ZARelle", "Ilsabet"}, got
    assert "VANtrelo" not in set(prep.vendor_terms(texts)), "no word boxes: no top band"
    found = prep.pd_terms(texts, words)
    assert found["vantrelo"]["cat"] == prep.CATS[-1], found["vantrelo"]
    assert found.get("ilsabet", {}).get("cat") != prep.CATS[-1] and "morvanta" not in found