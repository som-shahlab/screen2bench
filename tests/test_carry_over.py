"""Planted-leak tests for carry_over.py: an identifier-shaped value or a seed-data name that a recording frame also
shows is RED, reported without the value; shifted or reserved-range surrogates are GREEN. Frames are given as a
pre-filled OCR cache in check_ui_text's format, so no OCR engine is needed."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import fonts  # tests/fonts.py: a TrueType font on macOS and Linux
import pytest

HERE = Path(__file__).resolve().parent
S = HERE.parent / "bench-clone" / "skills" / "verify-benchmark" / "scripts"
sys.path.insert(0, str(S))

import carry_over  # noqa: E402

FRAME = "rec1/rec1_t00000"
OCR = ("Worklist  Chart Review\nPatient: QUILLBROOK, REBECCA J  DOB: 08/23/1962\nPreferred Name: Lindy\n"
       "MRN: 84213377   SSN: 512-00-6789\nHome phone (415) 167-2309\nEmail: Rebecca.Quillbrook+ehr@Mail.invalid\n"
       "Address: 1200 Main Street, Apt 4B\nPalo Alto, CA 92999\n")
OCR2 = "Patient: HOLLOWAY, GEORGIANA\nAddress: 77 Elm Street\nSpringfield, CA 94310\n"  # another patient's frame
# every spelling of a planted value that must never reach a log
PLANTED = ("84213377", "08/23/1962", "1962-08-23", "167-2309", "1672309", "quillbrook", "rebecca", "quilblrook",
           "92999", "main street", "512-00", "006789", "rebecca.quillbrook", "rebeccaquillbrook", "mail.invalid", "lindy",
           "becky", "1200 main", "holloway", "georgiana", "77 elm", "94310")
GIT = ["git", "-c", "user.email=t@example.org", "-c", "user.name=t"]


def _project(tmp: Path, files: dict[str, str], allow: str | None = None, ocr3: str | None = None, **cfg) -> Path:
    root = tmp / "proj"
    v = root / "clone" / "frames" / "rec1"
    v.mkdir(parents=True)
    frames = {"rec1_t00000": OCR, "rec1_t00001": OCR2, **({"rec1_t00002": ocr3} if ocr3 else {})}
    (v / "index.json").write_text(json.dumps([{"frame": f, "t": float(i)} for i, f in enumerate(frames)]))
    (v / "ocr.json").write_text(json.dumps(frames))
    conf = {"base_url": "http://127.0.0.1:9", "clock": "2026-01-15T09:00:00Z",
            "personal_data_file": "clone/personal_data.txt", **cfg}
    (root / "clone" / "config.json").write_text(json.dumps(conf))
    (root / "clone" / "personal_data.txt").write_text("# terms\nQuillbrook\n")
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    if allow is not None:
        (root / "clone" / "carry_over_allow.txt").write_text(allow)
    (root / ".gitignore").write_text("clone/frames/\nclone/evidence/\nclone/personal_data.txt\nclone/.cache/\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


def _commit(root: Path, msg: str) -> None:
    subprocess.run([*GIT, "-C", str(root), "add", "-A"], check=True)
    subprocess.run([*GIT, "-C", str(root), "commit", "-qm", msg, "--allow-empty"], check=True)


def _run(root: Path, *args: str) -> tuple[int, str]:
    p = subprocess.run([sys.executable, str(S / "carry_over.py"), *args], cwd=root, capture_output=True, text=True,
                       timeout=120)
    out = p.stdout + p.stderr
    logs = sorted((root / "clone" / "evidence").glob("carry_over-*.log"))
    out += "".join(f.read_text() for f in logs)
    # log names carry a timestamp and a PID (carry_over-20261106T020312Z-92999.log); a PID can equal a planted
    # digit string by chance, so drop them before any leak check
    return p.returncode, re.sub(r"\S*carry_over-\d{8}T\d{6}Z-\d+\.log", "<log>", out)


def _no_leak(out: str) -> None:
    low = out.lower()
    for v in PLANTED:
        assert v not in low, f"log echoes a planted value ({v})"


def _seed(**fields) -> str:
    return json.dumps({"patients": [{"id": "p1", **fields}]}, indent=1)


# ---------------------------------------------------------------- unit: extraction and normalisation
@pytest.mark.parametrize("text,key", [
    ("DOB 8/23/62", "d:1962-08-23"), ("DOB 08/23/1962", "d:1962-08-23"), ("August 23, 1962", "d:1962-08-23"),
    ("23 Aug 1962", "d:1962-08-23"), ("1962-08-23T00:00:00Z", "d:1962-08-23"), ("23-AUG-1962", "d:1962-08-23"),
    ("(415) 167-2309", "n:4151672309"), ("+1 415.167.2309", "n:4151672309"),
    ("SSN 123-45-6789", "n:123456789"), ("MRN 84213377", "n:84213377"), ("Member A12345678", "n:A12345678"),
    ("Jane.Doe+work@Mail.invalid", "e:janedoe@mail.invalid"), ("Palo Alto, CA 92999", "z:92999"),
    ("92999-1234", "z:92999-1234"), ("1200 Main Street", "a:1200 main"), ("1200 Main St.", "a:1200 main"),
])
def test_extract_normalises(text, key):
    assert key in {k for _, k in carry_over.extract(text)}


@pytest.mark.parametrize("text", ["Born 1962", "Total 12345", "Page 2 of 3", "v1.2.34", "Room 12 Main",
                                  "10 items in the way", "2/30/2026"])
def test_extract_ignores_non_identifiers(text):
    assert carry_over.extract(text) == []


# ---------------------------------------------------------------- integration: planted leaks
@pytest.mark.parametrize("rel,text,kind", [
    ("data/patients.json", _seed(mrn="84213377"), "id"),
    ("data/patients.json", _seed(dob="1962-08-23"), "date"),  # same day, another format
    ("app/page.js", 'export const phone = "415.167.2309";\n', "phone"),
    ("data/patients.json", _seed(patientName="Rebecca Quillbrook"), "name"),  # reversed, other case in the frame
    ("data/patients.json", _seed(firstName="Ann", lastName="Quillbrook"), "name"),
])
def test_recorded_value_in_shipped_file_is_red(tmp_path, rel, text, kind):
    code, out = _run(_project(tmp_path, {rel: text}))
    assert code == 1, out
    assert re.search(rf"^RED {re.escape(rel)}:\d+: {kind} also in recording {FRAME}$", out, re.M), out
    _no_leak(out)


@pytest.mark.parametrize("fields,warns", [
    # a date-shifted DOB, a reserved 555-01xx phone, example.com, a 9xx SSN, a name the recordings never show
    ({"dob": "1962-08-30", "phone": "415-555-0142", "email": "a@example.com", "ssn": "900-12-3456",
      "patientName": "Synthia Testperson"}, 0),
    # surrogates not in any recording but outside the reserved formats: WARN, never RED (a phone in seed data is RED:
    # test_phone_in_seed_data_must_be_fictional)
    ({"email": "x@webmail.zz", "ssn": "123-45-6789"}, 2),
])
def test_surrogates_are_green(tmp_path, fields, warns):
    code, out = _run(_project(tmp_path, {"data/patients.json": _seed(**fields)}))
    assert code == 0, out
    assert out.count("\nWARN ") == 2 * warns, out  # printed once, written once to the log
    _no_leak(out)


@pytest.mark.parametrize("rel,text,red", [
    ("data/suppliers.json", '{"supplier_fax": "1-888-234-7781"}\n', True),      # toll-free, 1- prefixed
    ("data/suppliers.json", '{"fax": "+1 (646) 234-7781"}\n', True),            # real-looking
    ("data/suppliers.json", '{"fax": "18882347781", "n": 1731234567}\n', True),  # bare digits under a fax key
    ("seed_records.py", 'PHONE = "800.234.7781"\n', True),
    ("data/suppliers.json", '{"fax": "1-888-555-0142", "phone": "(646) 555-0199", "at": 1731234567}\n', False),
    ("app/page.js", 'const fax = "1-888-234-7781";\n', False),               # not seed data: WARN, as before
])
def test_phone_in_seed_data_must_be_fictional(tmp_path, rel, text, red):
    """An invented real-looking or toll-free number can equal the original app's data although no recording shows it:
    in seed data every phone/fax sits in 555-0100..0199. Elsewhere a non-fictional phone stays a WARN."""
    code, out = _run(_project(tmp_path, {rel: text}))
    assert code == int(red), out
    hit = f"RED {rel}:1: phone/fax not in the fictional 555-0100..0199 range: use one"
    assert (hit in out) == red, out
    assert ("phone outside the fictional range" in out) == (rel == "app/page.js"), out
    assert "234-7781" not in out and "2347781" not in out, out


@pytest.mark.parametrize("allow,why", [
    ("84213377  # payer's public account number, shown on its website\n", None),
    ("84213377\n", "has no \"# reason\""),
    ("# reason only\n84213377 #   \n", "has no \"# reason\""),
    # whatever the reason, nothing about a person: a recorded name in either order, a person-shaped name, a date, an
    # email, a street address, a phone or fax number (toll-free too), a labelled ID
    ("Quillbrook, Rebecca  # required verbatim by the task goal\n", "holds a person's name"),
    ("rebecca quillbrook  # required by the goal\n", "holds a person's name"),
    ("Morrow, Kellan  # the supervisor\n", "holds a person's name"),
    ("Dr. Kellan Morrow  # public clinician\n", "holds a person's name"),
    ("08/23/1962  # synthetic dob-shift date\n", "holds a date"),
    ("Rebecca.Quillbrook+ehr@Mail.invalid  # contact\n", "holds an email"),
    ("1200 Main Street  # clinic address\n", "holds a street address"),
    ("(415) 167-2309  # business line\n", "holds a phone or fax number"),
    ("888-126-4410  # supplier's toll-free fax\n", "holds a phone or fax number"),
    ("4151672309  # bare digits\n", "holds a phone or fax number"),
    ("MRN 84213377  # test patient\n", "holds a labelled ID"),
    ("d:1962-08-23  # normalised key\n", "holds a date"),
])
def test_allow_list_rules(tmp_path, allow, why):
    """An entry needs a reason; an entry about a person is RED whatever its reason, and allows nothing."""
    root = _project(tmp_path, {"data/patients.json": _seed(mrn="84213377")}, allow=allow)
    got, out = _run(root)
    assert got == (1 if why else 0), out
    if why:
        assert re.search(rf"^RED clone/carry_over_allow\.txt:\d+: entry {re.escape(why)}", out, re.M), out
    _no_leak(out)


def test_forbidden_allow_entry_allows_nothing_and_the_list_is_scanned(tmp_path):
    root = _project(tmp_path, {"clone/notes/n.md": "Quillbrook, Rebecca\n"},
                    allow="Quillbrook, Rebecca  # goal names her\n")
    code, out = _run(root)
    assert code == 1, out
    assert re.search(rf"^RED clone/notes/n\.md:1: name \(recorded label\) also in recording {FRAME}$", out, re.M), out
    assert re.search(rf"^RED clone/carry_over_allow\.txt:1: name \(recorded label\) also in recording {FRAME}$",
                     out, re.M), out
    _no_leak(out)


def test_none_declaration_still_reports_every_copy(tmp_path):
    root = _project(tmp_path, {"data/patients.json": _seed(mrn="84213377")}, personal_data_file="none")
    code, out = _run(root)
    assert code == 1 and "while real_people is true" in out, out
    assert re.search(rf"^RED data/patients\.json:\d+: id also in recording {FRAME}$", out, re.M), out
    _no_leak(out)


@pytest.mark.parametrize("pd", ["none", "NONE"])
def test_none_declaration_is_red(tmp_path, pd):
    """No downgrade: "none" never turns copies into WARNs; the fix never suggests "none"."""
    root = _project(tmp_path, {"data/patients.json": _seed(mrn="84213377", patientName="Rebecca Quillbrook")},
                    personal_data_file=pd)
    code, out = _run(root)
    assert code == 1 and "RESULT: RED" in out and "while real_people is true" in out, out
    assert "WARN declared synthetic" not in out, out
    _no_leak(out)


@pytest.mark.parametrize("later,commit,want", [
    (True, True, False), (False, True, True), (False, False, True), ("none", False, True)])
def test_real_people_is_bound_at_intake(tmp_path, later, commit, want):
    """The intake commit's real_people binds: flipping it later (committed or in the tree) is RED."""
    root = _project(tmp_path, {"data/patients.json": _seed(mrn="11112222")}, real_people=True)
    _commit(root, "intake")
    conf = root / "clone" / "config.json"
    conf.write_text(json.dumps({**json.loads(conf.read_text()), "real_people": later}))
    if commit:
        _commit(root, "later")
    code, out = _run(root)
    assert ("intake answer is binding" in out) is want and (code == 1) is want, out


@pytest.mark.parametrize("terms,red", [("# none listed\n\n", True), ("# terms\nQuillbrook\n", False)])
def test_emptied_terms_file_is_red(tmp_path, terms, red):
    """Emptying the personal-data file weakens the intake answer like "none" does."""
    root = _project(tmp_path, {"data/patients.json": _seed(mrn="11112222")})
    (root / "clone" / "personal_data.txt").write_text(terms)
    code, out = _run(root)
    assert ("has no terms while real_people is true" in out and code == 1) is red, out


@pytest.mark.parametrize("goal,red", [("Fax the order for Rebecca Quillbrook to the payer", True),
                                      ("Fax the order for Ann Lee to the payer", False)])
def test_task_goal_with_a_recorded_name_is_red(tmp_path, goal, red):
    """A ported goal ships: one still naming a recorded patient is RED; its alias-map rewrite is not."""
    root = _project(tmp_path, {"clone/tasks/t1.json": json.dumps({"id": "t1", "goal": goal})})
    code, out = _run(root)
    hit = re.search(r"^RED clone/tasks/t1\.json:1: name .*also in recording", out, re.M)
    assert (code == 1 and hit is not None) is red, out
    _no_leak(out)


def test_no_frames_is_red(tmp_path):
    root = _project(tmp_path, {"data/patients.json": _seed(mrn="84213377")})
    for f in (root / "clone" / "frames" / "rec1").iterdir():
        f.unlink()
    code, out = _run(root)
    assert code == 1 and "RESULT: RED" in out and "no recording frames" in out, out


@pytest.mark.parametrize("shipped,red", [
    ("Referral No. 20931\n", True), ("Auth #: 44710\n", True), ("Serial: 77120\n", True), ("Lot 09387\n", True),
    ("Referral No. 55120\n", False)])
def test_auth_referral_and_device_ids_are_ids(tmp_path, shipped, red):
    """Authorization, referral, licence, device serial and lot numbers are Safe Harbor IDs once a label names them."""
    root = _project(tmp_path, {"data/a.txt": shipped},
                    ocr3="Referral No. 20931   Auth #: 44710\nDevice serial: 77120   Lot 09387\n")
    code, out = _run(root)
    assert (code == 1 and re.search(r"^RED data/a\.txt:1: id also in recording", out, re.M) is not None) is red, out


# ---------------------------------------------------------------- lab shapes
LAB = ("Specimen Inquiry   HM22-08649\nQUILLBRECK, ODARA N   DOB: 2/13/1971   MRN: T8253839\n"
       "Accession: S26-00038   Acct 314 159 2653   NPI 2276112560\nCollected: 7/15/2025 1354\n"
       "4417 Sorrelgate Ln\nBend OR 97759\nPayer line 888-126-4410   Build v3.2.1-build.20251104\n")
LAB_VALUES = ("08649", "8253839", "825-3839", "00038", "2653", "2276", "quillbreck", "odara", "1971", "4417",
              "sorrelgate", "4410", "20251104")


@pytest.mark.parametrize("rel,text,kind", [
    # 1. a labelled or letter-prefixed ID in any shape, separators normalised
    ("app/a.js", 'const acc = "hm22^08649";\n', "id"), ("app/a.js", 'const acc = "HM-22-08649";\n', "id"),
    ("app/a.js", 'const mrn = "t-825-3839";\n', "id"), ("app/a.py", 'MRN = "T 825 3839"\n', "id"),
    ("app/a.py", 'ACC = "s26 00038"\n', "id"), ("app/a.py", 'npi = "2276-112-560"\n', "id"),
    ("app/a.py", 'acct = "3141 592 653"\n', "id"), ("app/a.js", "slidesHM2208649Ready();\n", "id"),
    ("app/a.js", "accHM22_08649 = 1;\n", "id"),
    # 2. date and time formats
    ("data/a.csv", "s1,19710213,\n", "date"), ("data/a.csv", "s1,202507151354,\n", "date"),
    ("data/a.csv", "s1,20250715135400,\n", "date"), ("app/a.md", "collected 15JUL25 1354\n", "date"),
    ("app/a.md", "born Feb 13 '71\n", "date"), ("app/a.md", "dob 13.02.1971\n", "date"),
    ("app/a.py", '"dob": date(1971, 2, 13),\n', "date"), ("app/a.js", "dob: new Date(1971, 1, 13),\n", "date"),
    ("app/a.js", "born_1971_02_13();\n", "date"),
    # 3. normalised text: JS concatenation, SVG runs, identifiers, obfuscated email
    ("app/a.js", 'n = "QUILLBR" + "ECK, ODARA";\n', "name (recorded label)"),
    ("app/a.js", 'n = ["Odara ", "Quill", "breck"].join("");\n', "name (recorded label)"),
    ("app/a.svg", '<text><tspan>O. QUILL</tspan><tspan dx="1">BRECK</tspan></text>\n', "name (recorded label)"),
    ("app/a.js", "function openQuillbreckOdaraCase() {}\n", "name (recorded label)"),
    ("app/a.md", "mail rebecca.quillbrook [at] mail [dot] invalid\n", "email"),
    # 4. fields split across columns; 5. an address on one line in a CSV row
    ("data/a.csv", "s1,4417,Sorrelgate Ln,Bend,OR,97759\n", "address"),
    ("data/a.csv", "s1,1,4417 Sorrelgate Ln, Bend, OR 97759\n", "address"),
    ("data/a.csv", "s1,T825,3839,\n", "id"),
])
def test_lab_shapes_are_red(tmp_path, rel, text, kind):
    code, out = _run(_project(tmp_path, {rel: text}, ocr3=LAB))
    assert code == 1, out
    frame = "rec1_t00000" if kind == "email" else "rec1_t00002"  # the email is the first frame's patient's
    assert re.search(rf"^RED {re.escape(rel)}:1: {re.escape(kind)} also in recording rec1/{frame}$", out, re.M), out
    _no_leak(out)
    assert not any(v in out.lower() for v in LAB_VALUES), out


def test_base64_value_is_its_own_class(tmp_path):
    import base64
    blob = base64.b64encode(b"mrn: t-825-3839 patient QUILLBRECK, ODARA").decode()
    code, out = _run(_project(tmp_path, {"data/att.json": json.dumps({"a": 1, "blob": blob}, indent=1)}, ocr3=LAB))
    assert code == 1, out
    assert re.search(r"^RED data/att\.json:3: id also in recording rec1/rec1_t00002 \(base64\)$", out, re.M), out
    assert re.search(r"^RED data/att\.json:3: name \(recorded label\) also in recording rec1/rec1_t00002 \(base64\)$",
                     out, re.M), out


@pytest.mark.parametrize("text,code", [
    ("fax: 888-126-4410\n", 1),                   # a toll-free line the recording shows identifies the source site: RED
    ("fax: 888-555-0142\n", 0),                   # a surrogate toll-free line
    ('version = "3.2.1-build.20251104"\n', 0),    # a build date inside a version string is not a date or an ID
    ("build: 2.4.1+20251104\n", 0), ("year 1971\n", 0),
])
def test_lab_decoys_and_toll_free(tmp_path, text, code):
    got, out = _run(_project(tmp_path, {"config/a.toml": text}, ocr3=LAB))
    assert got == code, out
    if code:
        assert re.search(r"^RED config/a\.toml:1: phone also in recording rec1/rec1_t00002$", out, re.M), out
    assert not any(v in out.lower() for v in LAB_VALUES), out


# ---------------------------------------------------------------- channels beyond current text
def _png(path: Path, text: str) -> None:
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (1100, 160), "white")
    ImageDraw.Draw(img).text((30, 40), text, fill="black",
                             font=fonts.font(72))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def _plant_path(root):
    (root / "clone" / "notes").mkdir(parents=True)
    (root / "clone" / "notes" / "chart_84213377.md").write_text("chart\n")
    return r"clone/notes/chart_\*\*\*\.md: id also in recording {f} \(file path\)"


def _plant_path_date(root):
    (root / "clone" / "notes").mkdir(parents=True)
    (root / "clone" / "notes" / "chart_08_23_1962.md").write_text("chart\n")
    return r"clone/notes/chart_\*\*\*\.md: date also in recording {f} \(file path\)"


def _plant_deleted(root):
    _commit(root, "baseline")
    (root / "clone" / "notes").mkdir(parents=True)
    (root / "clone" / "notes" / "tmp.md").write_text("ok\nscratch: MRN 84213377\n")
    _commit(root, "scratch")
    (root / "clone" / "notes" / "tmp.md").unlink()
    _commit(root, "remove scratch")
    return r"commit [0-9a-f]{{12}}:clone/notes/tmp\.md:2: id also in recording {f}"


def _plant_message(root):
    _commit(root, "fix chart for (415) 167-2309")
    return r"commit [0-9a-f]{{12}} message: phone also in recording {f}"


def _plant_png(root):
    _png(root / "app" / "img" / "p.png", "MRN 84213377")
    return r"app/img/p\.png: id also in recording {f} \(image text\)"


def _plant_png_faint(root):  # 8 px grey on grey: unreadable at 1x, read at 2x with autocontrast
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (400, 40), (178, 178, 178))
    ImageDraw.Draw(img).text((5, 10), "Pt (415) 167-2309", fill=(160, 160, 160),
                             font=fonts.font(16))
    (root / "app" / "img").mkdir(parents=True, exist_ok=True)
    img.resize((200, 20), Image.BILINEAR).save(root / "app" / "img" / "faint.png")
    return r"app/img/faint\.png: phone also in recording {f} \(image text\)"


def _plant_path_name(root):
    (root / "clone" / "notes").mkdir(parents=True)
    (root / "clone" / "notes" / "chart_Quillbrook__Rebecca.md").write_text("chart\n")
    return r"clone/notes/chart_\*\*\*\.md: name \(recorded label\) also in recording {f} \(file path\)"


@pytest.mark.parametrize("plant", [_plant_path, _plant_path_date, _plant_deleted, _plant_message, _plant_png,
                                   _plant_png_faint, _plant_path_name],
                         ids=["file_path", "date_in_path", "deleted_blob", "commit_message", "png_text", "png_faint",
                              "name_in_path"])
def test_every_shipped_channel_is_scanned(tmp_path, plant):
    from check_ui_text import ocr_backend
    if plant in (_plant_png, _plant_png_faint) and not ocr_backend():
        pytest.skip("no OCR engine")
    root = _project(tmp_path, {"app/page.js": "export const x = 1;\n"})
    want = plant(root).format(f=re.escape(FRAME))
    code, out = _run(root)
    assert code == 1, out
    assert re.search(rf"^RED {want}$", out, re.M), out
    _no_leak(out)


def test_gitignored_file_does_not_ship(tmp_path):
    root = _project(tmp_path, {"clone/aliases.md": "Quillbrook, Rebecca -> Doe, Jane; MRN 84213377\n"})
    (root / ".gitignore").write_text((root / ".gitignore").read_text() + "clone/aliases.md\n")
    code, out = _run(root)
    assert code == 0, out


# ---------------------------------------------------------------- names in free text, by recorded label
@pytest.mark.parametrize("text,red", [
    ("builder note: patient_name reads Quillbrook, Rebecca\n", True),
    ("builder note: chart shows Rebecca Quillbrook today\n", True),  # the other order
    ("const pt = 'QUILLBROOK REBECCA';\n", True),
    ("seen by R. Quillbrook at intake\n", True),  # surname of 6+ letters beside the first initial
    ("transcribed as Quilblrook, Rebecca\n", True),  # one transcription slip in a 6+ letter word
    ("Dr Quillbrook reviewed the chart\n", False),  # surname alone, no first name or initial beside it
    ("Rebecca reviewed the chart\n", False),
])
def test_recorded_label_names_in_free_text(tmp_path, text, red):
    code, out = _run(_project(tmp_path, {"clone/notes/n.md": text}))
    assert code == (1 if red else 0), out
    if red:
        assert re.search(rf"^RED clone/notes/n\.md:1: name \(recorded label\) also in recording {FRAME}"
                         r"( \(fuzzy\))?$", out, re.M), out
    _no_leak(out)


@pytest.mark.parametrize("ocr,name", [
    ("Patient Name: Rebecca Quillbrook", "First Last after Patient Name"),
    ("Pt: Quillbrook, Rebecca J  MRN: 1", "Last, First Middle after Pt"),
    ("Subscriber: HOLLOWAY, GEORGIANA", "all caps after Subscriber"),
    ("Ordering/Referring Provider: Dr. Perpetua Halvard, MD", "a provider, title and credential dropped"),
])
def test_label_harvest(ocr, name):
    got = carry_over.harvest_names(ocr)
    assert len(got) == 1 and len(got[0][1]) >= 1, (name, got)


@pytest.mark.parametrize("ocr", ["Name: Prior Authorization Request", "Patient Portal Access", "Status: Pending Review"])
def test_label_harvest_ignores_non_names(ocr):
    assert carry_over.harvest_names(ocr) == []


# ---------------------------------------------------------------- bare ZIPs need an address beside them
@pytest.mark.parametrize("text,code,warn", [
    ("1200 Main Street\nPalo Alto, CA 92999\n", 1, False),  # the recorded street address is within one line
    ("456 Oak Avenue, Springfield, CA 92999\n", 0, True),  # a chance collision: another address, same ZIP
    ("Palo Alto, CA 92999\n", 0, True),
])
def test_bare_zip_is_red_only_beside_a_recorded_address(tmp_path, text, code, warn):
    got, out = _run(_project(tmp_path, {"clone/notes/z.md": text}))
    assert got == code, out
    if code:
        assert re.search(rf"^RED clone/notes/z\.md:2: zip also in recording {FRAME}$", out, re.M), out
    assert bool(re.search(r"^WARN clone/notes/z\.md:\d+: ZIP also in recording", out, re.M)) == warn, out
    _no_leak(out)


# ---------------------------------------------------------------- variant classes a builder writes
NAME = "name (recorded label)"


@pytest.mark.parametrize("rel,text,kind,line", [
    # names: initials, any case, nicknames, middle initials, split across fields
    ("clone/notes/v.md", "seen by R.J. Quillbrook\n", NAME, 1),
    ("clone/notes/v.md", "seen by RJ Quillbrook\n", NAME, 1),
    ("clone/notes/v.md", "signed: Quillbrook, R.\n", NAME, 1),
    ("clone/notes/v.md", "quillbrook, rebecca j\n", NAME, 1),
    ("clone/notes/v.md", "Rebecca Q. Quillbrook called\n", NAME, 1),  # a middle initial the frame does not show
    ("clone/notes/v.md", "Lindy Quillbrook called\n", NAME, 1),  # the recorded preferred name
    ("clone/notes/v.md", "Becky Quillbrook called\n", NAME, 1),  # a common nickname of the recorded first name
    ("app/p.js", 'const p = {"first_name": "Rebecca", "plan": "x", "last_name": "Quillbrook"};\n', NAME, 1),
    ("clone/notes/v.md", "first: Rebecca\nnote: x\nlast: Quillbrook\n", NAME, 3),
    ("data/p.json", '{\n "first": "Rebecca",\n "a": 1,\n "b": 2,\n "c": 3,\n "d": 4,\n "last": "Quillbrook"\n}\n', NAME, 7),
    ("clone/notes/v.md", "first: Rebecca\na\nb\nc\nd\nlast: Quillbrook\n", None, 0),  # 5 lines apart, not one object
    ("clone/notes/v.md", "Bob Quillbrook called\n", None, 0),  # a nickname of another given name
    ("clone/notes/v.md", "Lindy reviewed it\n", None, 0),
    # emails: encoded, dots dropped, +tag dropped, case
    ("app/p.js", "fetch('/api/find?email=rebecca.quillbrook%2Behr%40mail.invalid')\n", "email", 1),
    ("clone/notes/v.md", "contact rebeccaquillbrook@mail.invalid\n", "email", 1),
    ("app/p.html", "<a>rebecca.quillbrook&#64;mail.invalid</a>\n", "email", 1),
    ("clone/notes/v.md", "contact Rebecca.Quillbrook@MAIL.INVALID\n", "email", 1),
    ("clone/notes/v.md", "contact front.desk@mail.invalid\n", None, 0),
    # IDs inside alphanumeric tokens; the boundary is no adjacent digit
    ("clone/notes/v.md", "MRN84213377\n", "id", 1),
    ("clone/notes/v.md", "acct-84213377-A\n", "id", 1),
    ("clone/notes/v.md", "pt_84213377_chart\n", "id", 1),
    ("clone/notes/v.md", "ref 842133770\n", None, 0),
    # phones and SSNs: any of - . / and spaces, +1, an extension
    ("clone/notes/v.md", "call 415/167-2309\n", "phone", 1),
    ("clone/notes/v.md", "call 415 167 2309\n", "phone", 1),
    ("clone/notes/v.md", "call +1.415.167.2309 ext. 12\n", "phone", 1),
    ("clone/notes/v.md", "ssn 512 00 6789\n", "ssn", 1),
    ("clone/notes/v.md", "ssn 512.00.6789\n", "ssn", 1),
    ("clone/notes/v.md", "SSN#512006789\n", "id", 1),
    # addresses: house number + first street word, units stripped
    ("clone/notes/v.md", "1200 Main St #4B\n", "address", 1),
    ("clone/notes/v.md", "Unit 4B, 1200 Main Street\n", "address", 1),
    ("clone/notes/v.md", "1300 Main Street\n", None, 0),
])
def test_variant_classes(tmp_path, rel, text, kind, line):
    code, out = _run(_project(tmp_path, {rel: text}))
    if kind is None:
        assert code == 0, out
    else:
        assert code == 1, out
        assert re.search(rf"^RED {re.escape(rel)}:{line}: {re.escape(kind)} also in recording {FRAME}( \(fuzzy\))?$",
                         out, re.M), out
    _no_leak(out)


def test_zip_shared_with_another_patient_is_not_an_address_match(tmp_path):
    """77 Elm Street is the second patient's; 92999 is only the first patient's ZIP: the address is RED, the ZIP is a
    chance collision (WARN), never cited as the first patient's."""
    code, out = _run(_project(tmp_path, {"clone/notes/z.md": "77 Elm Street\nPalo Alto, CA 92999\n"}))
    assert code == 1, out
    assert re.search(r"^RED clone/notes/z\.md:1: address also in recording rec1/rec1_t00001$", out, re.M), out
    assert not re.search(r"^RED .*zip also in recording", out, re.M), out
    assert re.search(r"^WARN clone/notes/z\.md:2: ZIP also in recording", out, re.M), out
    _no_leak(out)


@pytest.mark.parametrize("script", ["carry_over.py", "deid_scan.py"])
def test_project_nested_in_another_repo_is_red_not_green(tmp_path, script):
    """A project with no .git of its own, sitting git-ignored inside another repository, made both gates scan 0 files
    and print GREEN. A full scan that cannot see the project is RED."""
    root = _project(tmp_path, {"app/a.js": "const x = 1;\n"})
    shutil.rmtree(root / ".git")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("proj/\n")
    p = subprocess.run([sys.executable, str(S / script)], cwd=root, capture_output=True, text=True, timeout=120)
    out = p.stdout + p.stderr
    assert p.returncode == 1 and "RESULT: RED" in out, out
    assert "not its own git repository" in out and "nothing scanned" in out, out


# ---------------------------------------------------------------- revenue-cycle screens
CMS = ("CMS-1500 Claim Edit\n1a INSURED'S ID NUMBER 7G70F88HY77\n"
       "2. PATIENT'S NAME (Last Name, First Name, Middle Initial)\nFESKILENKO, PRIMROSE\n"
       "3 PATIENT'S BIRTH DATE 06 21 1966\n4 INSURED'S NAME PELLIGUPP, ZBIGNIEW\n"
       "5 PATIENT'S ADDRESS 9717 GALLOWGLASS WAY DAYTON OH 45487  TELEPHONE (890) 162-1738\n"
       "17 REFERRING PROVIDER DN WENDELINE BRASKERARDINE  17b NPI 2479092580\n"
       "24A DATE OF SERVICE 10 13 2024   Admit 04/07/2021\n26 PATIENT ACCOUNT NO H43777761   MRN 67994707\n"
       "Coverage 5WA8PC9WA47  Member # 4FM3WA4QA59\n")
CHART = ("Chart Review - Ulrika Ulbretstone  DOB 06/25/1968  MRN 52187544\n"
         "Admitted 03/06/2025  Attending Ottokar Haverletanis, MD (NPI 1775715310)\n"
         "Home: 9373 Hawkweed Loop, Boise, ID 83732  Guarantor Wolfram Ulbretstone  DOS 10/26/2019\n")
F3 = "rec1/rec1_t00002"
V4_PLANTED = ("7g70f88hy77", "feskilenko", "primrose", "1966", "pelligupp", "zbigniew", "9717", "gallowglass",
              "braskerardine", "wendeline", "2024-10-13", "67994707", "4fm3", "5wa8pc9wa47", "ulbretstone", "ulrika",
              "haverletanis", "ottokar", "hawkweed", "9373", "wolfram")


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
    got = {(last, given[0]) for last, given, _ in carry_over.harvest_names(ocr)}
    assert want in got, (ocr, got)


@pytest.mark.parametrize("ocr", ["Guarantor Relationship Self", "2. PATIENT'S NAME (Last Name, First Name, Middle Initial)",
                                 "Attending Physician Signature Required", "Coding Worklist  DOB  MRN",
                                 "Rendering Provider Details", "Account Summary  DOB 01/02/1990"])
def test_label_harvest_revenue_cycle_ignores_non_names(ocr):
    assert carry_over.harvest_names(ocr) == [], carry_over.harvest_names(ocr)


@pytest.mark.parametrize("text,key", [
    ("1a INSURED'S ID NUMBER 7G70F88HY77", "n:7G70F88HY77"), ("Coverage 5WA8PC9WA47", "n:5WA8PC9WA47"),
    ("3 PATIENT'S BIRTH DATE 06 21 1966", "d:1966-06-21"), ("24A DATE OF SERVICE 10 13 2024", "d:2024-10-13"),
    ("5 PATIENT'S ADDRESS 9717 GALLOWGLASS WAY DAYTON OH", "a:9717 gallowglass"),
    ("Home: 9373 Hawkweed Loop, Boise", "a:9373 hawkweed"), ("869 TAMARACK BEND, LUBBOCK", "a:869 tamarack"),
    ("N3*9717 GALLOWGLASS WAY~N4*DAYTON*OH*45487~", "a:9717 gallowglass"),
    ("PID|1||X||T^P||||||9373 Hawkweed Loop^^Boise^ID^83732||", "a:9373 hawkweed"),
    ("DMG*D8*19661006*F~", "d:1966-10-06"), ("NM1*IL*1*X*Y****MI*7G70F88HY77~", "n:7G70F88HY77"),
    ("Claim # 2250762425236", "n:2250762425236"), ("Policy # XYZ88812345", "n:XYZ88812345"),
])
def test_extract_revenue_cycle(text, key):
    assert key in {k for _, k in carry_over.extract(text)}, carry_over.extract(text)


@pytest.mark.parametrize("text", ["CPT 99214 MS-DRG 291", "a1b2c3d4e5f6", "patientId8Abc12", "10 13 items",
                                  "page 01 02 of 2024 lines", "12 31 99", "Group # GRP7A2"])
def test_extract_revenue_cycle_ignores(text):
    keys = {k for _, k in carry_over.extract(text)}
    assert not keys & {"n:A1B2C3D4E5F6", "n:PATIENTID8ABC12", "d:2024-01-02", "d:1999-12-31", "n:GRP7A2"}, keys


@pytest.mark.parametrize("rel,text,kind", [
    ("tests/fixtures/edi/837.txt", "NM1*IL*1*FESKILENKO*PRIMROSE****MI*TESTMEMBER~\n", NAME),
    ("tests/fixtures/edi/837.txt", "NM1*IL*1*TESTPATIENT*ALPHA****MI*7G70F88HY77~\n", "id"),
    ("tests/fixtures/edi/837.txt", "DMG*D8*19660621*U~\n", "date"),
    ("tests/fixtures/edi/837.txt", "N3*9717 GALLOWGLASS WAY~N4*DAYTON*OH*45487~\n", "address"),
    ("tests/fixtures/hl7/a04.hl7", "PID|1||TEST^^^SOLV^MR||TEST^PATIENT||||||9373 Hawkweed Loop^^Boise^ID^83732||\n",
     "address"),
    ("data/import/adt.dat", "D0067994707TEST/PATIENT                       IP\n", "id"),
    ("actions/core.py", "# FIXME: payer lookup fails for member 4FM3-WA4-QA59, falls back\n", "id"),
    ("public/a.min.js", 'push([[201],{8813:(e,t,n)=>{const r={banner:"PELLIGUPP, ZBIGNIEW",m:"5WA8PC9WA47"}}}]);\n', NAME),
    ("scripts/eda.ipynb", '  "2   Braskerardine Wendeline   CO-50\\n",\n', NAME),
    ("scripts/eda.ipynb", '  "10                2024-10-13  CO-16\\n",\n', "date"),
    ("WALKTHROUGH.md", "- The attending is O. Haverletanis; the rail lists them first.\n", NAME),
    ("actions/core.py", '# TODO: note reads "Pt Ulbretstone tolerated L TKA well"\n', NAME),
    ("app/img/c.svg", '<text x="16">5 PATIENT\'S ADDRESS: 9373 Hawkweed Loop, Boise, ID 83732</text>\n', "address"),
])
def test_revenue_cycle_channels(tmp_path, rel, text, kind):
    root = _project(tmp_path, {rel: text}, ocr3=CMS + CHART)
    code, out = _run(root)
    assert code == 1, out
    assert re.search(rf"^RED {re.escape(rel)}:1: {re.escape(kind)} also in recording {F3}( \(fuzzy\))?$", out, re.M), out
    low = out.lower()
    assert not [v for v in V4_PLANTED if v in low], out


def test_patient_surname_alone_is_not_red(tmp_path):
    """Only a title or "Pt" makes a recorded surname alone a name; the bare word is not."""
    code, out = _run(_project(tmp_path, {"clone/notes/n.md": "Ulbretstone reviewed\n"}, ocr3=CHART))
    assert code == 0, out


def test_facility_address_shown_with_many_patients_is_red(tmp_path):
    """A facility address on the screens of three different patients identifies the source site: RED like a home
    address; a surrogate facility address is GREEN."""
    fac = "\n300 Example Dr, Springfield, CA 94000\n"
    frames = {"rec1_t00002": "Patient: QUELLOVA, ZENOBIA  DOB: 01/02/1950" + fac,
              "rec1_t00003": "Patient: MORDWETELL, GRISELDA  DOB: 01/03/1950" + fac,
              "rec1_t00004": "Patient: OXLERINGTON, LAZARUS  DOB: 01/04/1950" + fac}
    root = _project(tmp_path, {"WALKTHROUGH.md": "- Facility header: 300 Example Dr, Springfield, CA 94000.\n"})
    v = root / "clone" / "frames" / "rec1"
    allf = {**json.loads((v / "ocr.json").read_text()), **frames}
    (v / "ocr.json").write_text(json.dumps(allf))
    (v / "index.json").write_text(json.dumps([{"frame": f, "t": float(i)} for i, f in enumerate(allf)]))
    code, out = _run(root)
    assert code == 1, out
    assert re.search(r"^RED WALKTHROUGH\.md:1: address also in recording rec1/rec1_t0000[234]$", out, re.M), out
    (root / "WALKTHROUGH.md").write_text("- Facility header: 410 Quarry Rd, Ashford, CA 00012.\n")
    code, out = _run(root)
    assert code == 0, out
    _no_leak(out)


# ---------------------------------------------------------------- organisations and names without a field label
ORGS = ("Facility: Northbridge Valley Medical Center   Fax 555-0101\nSupplier: Quellmont Mobility Supply, Inc.\n"
        "Signed by Wendeline Braskerardine on 01/02/2026\nProvider  Haverford, Seraphine J\nProvider  Haverford, Pulmonology\n"
        "Care Coordination   Message Center   Medical Records   Home Health   Prior Authorization Center\n"
        "Created by System Admin   Patient Portal Access\n"
        "Past Medical History   Goals of Care   Pain Medicine Clinic   Medical Necessity\n")
ORG_PLANTED = ("northbridge", "quellmont", "braskerardine", "wendeline", "haverford", "seraphine")


@pytest.mark.parametrize("text,kind", [
    ("Referred from Northbridge Valley Medical Center.\n", "organisation"),
    ("NORTHBRIDGE VALLEY MEDICAL CENTER\n", "organisation"),
    ("Referred from Northbridge Valley Hospital.\n", "organisation"),  # its distinctive words, another type word
    ("order sent to Quellmont Mobility Supply\n", "organisation"),
    ("signed: Wendeline Braskerardine\n", "name (person context)"),
    ("provider = 'Seraphine Haverford'\n", "name (person context)"),
    # screen words with an organisation word are no organisation; a lone given name is no name
    ("Tabs: Care Coordination, Message Center, Medical Records, Home Health\n", None),
    ("Prior Authorization Center | Created by System Admin | Patient Portal Access\n", None),
    ("Past Medical History; Goals of Care; Pain Medicine Clinic; Medical Necessity\n", None),
    ("Ashford Medical Center (surrogate)\nsigned: Nicole Wilson\n", None),
    ("Wendeline reviewed it\n", None),
    ("Haverford Pulmonology\n", None),  # a surname beside a specialty is no full name
])
def test_organisations_and_context_names(tmp_path, text, kind):
    code, out = _run(_project(tmp_path, {"clone/notes/o.md": text}, ocr3=ORGS))
    assert code == (1 if kind else 0), out
    if kind:
        assert re.search(rf"^RED clone/notes/o\.md:1: {re.escape(kind)} also in recording rec1/rec1_t00002"
                         r"( \(fuzzy\))?$", out, re.M), out
    assert not [v for v in ORG_PLANTED if v in out.lower()], out


@pytest.mark.parametrize("ignored", [False, True])
def test_evidence_is_read_unless_ignored(tmp_path, ignored):
    """clone/evidence holds the plugin's own logs and screenshots: git-ignored, it ships nothing and is not read;
    not ignored, it ships, and carry_over (which runs no never-ship check) compares it like any file."""
    root = _project(tmp_path, {"clone/evidence/old/server.py": 'MRN = "84213377"\n'})
    (root / ".gitignore").write_text("clone/frames/\nclone/personal_data.txt\nclone/.cache/\n"
                                     + ("clone/evidence/\n" if ignored else ""))
    code, out = _run(root)
    assert code == (0 if ignored else 1) and ("clone/evidence/old/server.py:1: id also" in out) != ignored, out
    _no_leak(out)


@pytest.mark.parametrize("line,want", [
    # roles, sort keys and audit-trail phrases after a person word are no person
    ("Sort by Delivery Method", []), ("Submitted by Front Desk", []), ("Created by Intake Specialist", []),
    ("Approved by Peer Reviewer", []), ("Submitted by Case Manager", []), ("Sort by Received Time", []),
    ("Assigned to Billing Coordinator", []),
    ("Signed by Wendeline Braskerardine", [("braskerardine", ["wendeline"], [])]),
    ("Approved by Seraphine Haverford", [("haverford", ["seraphine"], [])]),
])
def test_context_harvest_takes_only_name_shaped_runs(line, want):
    assert carry_over.harvest_context_names(line) == want


def test_ui_phrase_after_a_person_word_is_no_name(tmp_path):
    code, out = _run(_project(tmp_path, {"app/index.html": "<th>Delivery Method</th><td>Front Desk</td>\n"},
                              ocr3="Sort by Delivery Method\nSubmitted by Front Desk\nCase Manager\n"))
    assert code == 0, out


@pytest.mark.parametrize("ocr3,allowed", [
    ("Signed by Wendeline Braskerardine\n", True),  # found only by context: the allow-list may clear it
    ("Signed by Wendeline Braskerardine\nDOB: 02/11/1961\n", False),  # a birth date beside it: a patient
])
def test_allow_list_clears_a_context_only_name(tmp_path, ocr3, allowed):
    root = _project(tmp_path, {"clone/notes/n.md": "Medical director: Wendeline Braskerardine\n"}, ocr3=ocr3,
                    allow="Wendeline Braskerardine  # the portal's named medical director, on its public page\n")
    code, out = _run(root)
    assert code == (0 if allowed else 1), out
    if not allowed:
        assert re.search(r"^RED clone/carry_over_allow\.txt:1: entry holds a person's name", out, re.M), out
    _no_leak(out)


@pytest.mark.parametrize("ocr3,ship,allow,red", [
    # an allow entry clears every harvested organisation that contains it as whole words
    ("Plan: Tavistane Cross Tavistane Shield Health Plan\n", "Payer: Tavistane Cross Tavistane Shield\n",
     "Tavistane Cross Tavistane Shield  # national payer name the task requires\n", False),
    ("Plan: Tavistane Cross Tavistane Shield Health Plan\n", "Payer: Tavistane Cross Tavistane Shield\n", None, True),
    # a product category is no organisation
    ("Category: Insulin Pump Supplies\nDiabetic Supplies  Ostomy Supplies  Respiratory Care  Oxygen Supply\n",
     "Insulin Pump Supplies, Diabetic Supplies, Ostomy Supplies, Respiratory Care, Oxygen Supply\n", None, False),
])
def test_org_allow_entry_clears_containing_runs_and_categories_are_no_org(tmp_path, ocr3, ship, allow, red):
    code, out = _run(_project(tmp_path, {"clone/notes/o.md": ship}, allow=allow, ocr3=ocr3))
    assert code == (1 if red else 0), out
    if red:
        assert re.search(rf"^RED clone/notes/o\.md:1: organisation also in recording rec1/rec1_t00002$", out, re.M)
        assert "tavistane" not in out.lower()


@pytest.mark.parametrize("allow", [None, "(415) 555-0142  # fictional fax from the recorded demo\n"])
def test_reserved_fictional_phone_is_never_a_recorded_value(tmp_path, allow):
    """A recording that shows a 555-0100..0199 number (fictional by construction) does not make it real: no RED for
    shipping it, and the allow-list accepts it."""
    root = _project(tmp_path, {"app/fax.json": '{"fax": "(415) 555-0142", "ref": "4155550142"}\n'}, allow=allow,
                    ocr3="Pharmacy fax (415) 555-0142\n")
    code, out = _run(root)
    assert code == 0, out


@pytest.mark.parametrize("ocr3,ship,allow", [
    # a bare "Name:" label with its value on the next line takes the same rule as on one line: an org is no person
    ("Name:\nQuellmont Healthcare\nFax 555-0101\n", "Supplier Quellmont Healthcare\n",
     "Quellmont Healthcare  # national supplier the task names\n"),
    ("Patient:\nWendeline Braskerardine\n", "Patient Wendeline Braskerardine\n", None),
])
def test_label_on_the_line_above_follows_the_one_line_rules(tmp_path, ocr3, ship, allow):
    root = _project(tmp_path, {"clone/notes/n.md": ship}, allow=allow, ocr3=ocr3)
    code, out = _run(root)
    assert code == (0 if allow else 1), out
    assert "entry holds a person's name" not in out, out
    if not allow:
        assert re.search(r"^RED clone/notes/n\.md:1: name \(recorded label\)", out, re.M), out


@pytest.mark.parametrize("ocr3,ship", [
    ("SSN: 995-55-0142\n", '{"ssn": "995-55-0142"}\n'),  # 9 digits ending in 5550142: an SSN, not a fictional phone
    ("Member ID 815550142\n", '{"member": "815550142"}\n'),
])
def test_ids_ending_in_the_fictional_phone_range_are_still_recorded(tmp_path, ocr3, ship):
    code, out = _run(_project(tmp_path, {"app/m.json": ship}, ocr3=ocr3))
    assert code == 1 and re.search(r"^RED app/m\.json:1: \w+ also in recording rec1/rec1_t00002", out, re.M), out


def test_recorded_name_inside_an_org_shaped_allow_entry_is_a_person(tmp_path):
    root = _project(tmp_path, {"clone/notes/n.md": "ok\n"}, allow="Rebecca Quillbrook Health  # clinic name\n")
    code, out = _run(root)
    assert code == 1 and "entry holds a person's name" in out, out


def test_trivial_digit_runs_are_no_recorded_ids(tmp_path):
    """The config clock as YYYYMMDD, a zero-padded counter under 1000 and a strictly monotone run identify nobody."""
    text = "Order 0000042  Batch 1234567890  Run 20260115  Ref 9876543\n"
    root = _project(tmp_path, {"app/orders.json": json.dumps({"note": text}) + "\n"}, ocr3=text)
    code, out = _run(root)
    assert code == 0, out


# ---------------------------------------------------------------- seed names: departments are not people
@pytest.mark.parametrize("provider,code", [
    ("Wound Care Center", 0),  # every word generic: a department stored under a person-role key
    ("Cardiology", 0),         # a specialty
    ("Kellan Morrow", 1),      # a person the recording shows: still RED
    ("June West", 1),          # every word generic, but no care unit: still a person
])
def test_seed_department_under_a_role_key_is_not_a_person(tmp_path, provider, code):
    ocr3 = "Attending: Kellan Morrow  Nurse: June West\nLocation: Wound Care Center   Dept: Cardiology\n"
    root = _project(tmp_path, {"data/patients.json": _seed(sex="F", provider=provider)}, ocr3=ocr3)
    got, out = _run(root)
    assert got == code, out
    if code:
        assert re.search(r"^RED data/patients\.json:\d+: name.* also in recording rec1/rec1_t00002$", out, re.M), out


@pytest.mark.parametrize("edited", [False, True])
def test_the_plugins_own_lines_are_not_recorded_values(tmp_path, edited):
    """The replay tools' default clock can be the very date the portal shows; carry_over must not RED the plugin's
    unchanged bench_common.py (that would refuse the scaffold commit before the build begins). A line the plugin
    ships is not matched (as in deid_scan); the same date on a line the build wrote still is."""
    tool = (Path(carry_over.__file__).parent / "bench_common.py").read_text()
    if edited:
        tool += 'TODAY = "2026-01-15"  # the build\'s own line\n'
    code, out = _run(_project(tmp_path, {"tools/bench_common.py": tool}, ocr3="Today 01/15/2026  Worklist\n",
                         clock="2025-06-02T09:00:00Z"))  # a clock date is exempt anyway: use another
    assert (code == 1) == edited, out
    assert edited == bool(re.search(r"^RED tools/bench_common.py:\d+: date also in recording rec1/rec1_t00002$",
                                    out, re.M)), out


@pytest.mark.parametrize("frames,shipped,red", [
    (["Ref QXR-014 open", "Ref QXR-027 closed"], "[\"QXR-001\", \"QXR-002\", \"QXR-003\"]", True),   # scheme reused
    (["Ref QXR-014 open", "Ref QXR-027 closed"], "{\"ref\": \"QXR-027\"}", True),                   # a recorded id
    (["Ref QXR-014 open", "Ref QXR-027 closed"], "[\"ZKP-101\", \"ZKP-102\"]", False),              # a new prefix
    (["Ref QXR-014 open", "Ref QXR-027 closed"], "[\"QXR-00011\", \"QXR-00012\"]", False),          # another width
    (["Form CMS-1500 page", "Form CMS-1500 again"], "<h1>Form CMS-1500</h1>", False),              # one code, no series
    (["Ref QXR-014 open", "Ref QXR-027 closed"], "color: #abc123; h100", False),                    # no scheme token
])
def test_a_recorded_short_id_scheme_is_red_in_a_shipped_file(tmp_path, frames, shipped, red):
    """0.52.1 (c12 denials plugin build: 45 seed refs numbered on the recorded 3-letter, 3-digit scheme, below every
    other identifier shape's length floor)."""
    import carry_over
    f = tmp_path / "data" / "seed.json"
    f.parent.mkdir()
    f.write_text(shipped)
    got = carry_over.short_id_problems({f"v/{i}": t for i, t in enumerate(frames)}, [f], tmp_path)
    assert bool(got) == red, got
    if red:
        assert got[0].startswith("data/seed.json:1: recorded id scheme reused") and "QXR" not in got[0]


@pytest.mark.parametrize("frames,seed,app,red", [
    # 0.52.3 (PRIV_GAP_AUDIT G2): a facility name made of everyday words, shown as its own line, copied into the seed
    (["Referrals\nNorthside Wound Care Center\nStatus"], {"dept": "Northside Wound Care Center"}, "", True),
    (["Referrals\nRiver Valley Clinic\nStatus"], [["x", "River Valley Clinic"]], "", True),
    # a frame shows it only inside a longer line: no RED (a label sentence, not the site)
    (["Sent to River Valley Clinic today"], {"dept": "River Valley Clinic"}, "", False),
    # the app's own code carries it as a literal (a recorded label): exempt
    (["Menu\nRiver Valley Clinic"], {"dept": "River Valley Clinic"}, "<h1>River Valley Clinic</h1>", False),
    # an adjective tail (a service category) and a one-word value never count
    (["Home Health\nClinic"], {"svc": "Home Health", "kind": "Clinic"}, "", False),
    # an invented name the recordings never show
    (["Referrals\nRiver Valley Clinic"], {"dept": "Lakeshore Family Clinic"}, "", False),
    # REVIEW_0523 P1-6: a list of 3+ labels is a control's options (a recorded menu), not a record
    (["Dept\nWound Care Center\nInfusion Center\nSleep Center"],
     {"depts": ["Wound Care Center", "Infusion Center", "Sleep Center"]}, "", False),
    # REVIEW_0523b: the same name also stored as a record's value is still RED
    (["Dept\nWound Care Center\nInfusion Center\nSleep Center"],
     {"depts": ["Wound Care Center", "Infusion Center", "Sleep Center"], "rec": {"site": "Wound Care Center"}}, "", True),
])
def test_a_recorded_everyday_word_facility_name_copied_as_data_is_red(tmp_path, frames, seed, app, red):
    d = tmp_path / "data"
    d.mkdir()
    f = d / "seed.json"
    f.write_text(json.dumps(seed, indent=1))
    files = [f]
    if app:
        (tmp_path / "app").mkdir()
        (tmp_path / "app" / "index.html").write_text(app)
        files.append(tmp_path / "app" / "index.html")
    got = carry_over.generic_org_problems({f"v/{i}": t for i, t in enumerate(frames)}, files, tmp_path, set())
    assert bool(got) == red, got
    if red:
        assert got[0].startswith("data/seed.json:") and ": organisation (recorded facility name" in got[0]
        assert not any(w in got[0] for w in ("Northside", "River", "Valley"))


def test_a_short_code_the_allow_list_names_never_counts_and_the_list_itself_is_not_scanned(tmp_path):
    """0.52.3 (REVIEW_0522 P0: a recorded public reason code on a 2-letter prefix made every file holding it RED, the
    allow-list included, so the documented escape was RED itself)."""
    import carry_over
    (tmp_path / "clone").mkdir()
    (tmp_path / "clone" / "config.json").write_text("{}")
    allow = tmp_path / "clone" / "carry_over_allow.txt"
    allow.write_text("QX-197  # public adjustment reason code\nQX-204  # public adjustment reason code\n")
    seed = tmp_path / "data" / "seed.json"
    seed.parent.mkdir()
    seed.write_text('{"code": "QX-197", "other": "QX-204"}')
    frames = {"v/0": "Reason QX-197", "v/1": "Reason QX-204"}
    assert carry_over.short_id_problems(frames, [seed, allow], tmp_path) == []
    allow.write_text("QX-197  # public adjustment reason code\n# QX-204 seen once\nQX-204\n")   # REVIEW_0523 P1-5:
    got = carry_over.short_id_problems(frames, [seed, allow], tmp_path)        # a comment or a bare line allows nothing
    assert [g.split(":")[0] for g in got] == ["data/seed.json"] and "1 equal to a recorded id" in got[0], got


def test_a_short_id_scheme_is_reported_at_commit_and_red_in_the_full_check(tmp_path):
    """0.52.3: the pre-commit hook runs carry_over --brands-report-only; an id-scheme hit there is logged, never
    blocking (a public code can look like a scheme), while the full run (privacy_gate) stays RED."""
    ocr3 = "Ref QXR-014 open\nRef QXR-027 closed\n"
    root = _project(tmp_path, {"data/seed.json": '["QXR-001", "QXR-002"]'}, ocr3=ocr3)
    code, out = _run(root, "data/seed.json", "--brands-report-only")
    assert code == 0 and "ID data/seed.json:1: recorded id scheme reused" in out, out
    code, out = _run(root)
    assert code == 1 and re.search(r"(?m)^RED data/seed.json:1: recorded id scheme reused", out), out


def test_a_configured_allow_list_outside_clone_never_exempts_a_shipped_file_from_the_id_scan(tmp_path):
    """0.52.3 security review: carry_over_allow pointed at data/seed.json made short_id_problems skip the seed itself."""
    import carry_over
    (tmp_path / "clone").mkdir()
    (tmp_path / "clone" / "config.json").write_text(json.dumps({"carry_over_allow": "data/seed.json"}))
    seed = tmp_path / "data" / "seed.json"
    seed.parent.mkdir()
    seed.write_text('["QXR-014", "QXR-027"]')
    frames = {"v/0": "Ref QXR-014 open", "v/1": "Ref QXR-027 closed"}
    got = carry_over.short_id_problems(frames, [seed], tmp_path)
    assert [g.split(":")[0] for g in got] == ["data/seed.json"], got


def test_an_allow_list_symlinked_to_seed_data_exempts_nothing(tmp_path):
    """REVIEW_0524t P2-8: the default allow path resolved outside clone/ (a symlink to seed data) is no allow list."""
    import carry_over as co
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "seed.json").write_text('{"a": "AB-123"}  # reason\n')
    (tmp_path / "clone").mkdir()
    (tmp_path / "clone" / "carry_over_allow.txt").symlink_to(tmp_path / "data" / "seed.json")
    assert co.short_allowed(tmp_path)[1] == set()
