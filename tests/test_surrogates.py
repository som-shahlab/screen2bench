"""surrogates.py: real transcribed records -> surrogate records that pass carry_over and deid_scan by construction.
Each test maps planted real records in a throwaway clone project and asserts on the output, the never-shipped
mapping, `check`, and (for formats) carry_over.py itself run against recordings that show the real values."""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parent / "bench-clone" / "skills"
SG = SKILLS / "build-environment" / "scripts" / "surrogates.py"
CO = SKILLS / "verify-benchmark" / "scripts" / "carry_over.py"
sys.path.insert(0, str(SG.parent))

import surrogates  # noqa: E402

REF = dt.date(2026, 1, 15)
REAL = {"name": "QUILLBROOK, REBECCA A.", "dob": "08/23/1962", "mrn": "MRN-0084213377", "member_id": "W123456789",
        "phone": "(415) 167-2309", "fax": "415.167.2310", "ssn": "123-45-6789", "email": "mquillbrook@mail.invalid",
        "address": "1200 Main Street, Apt 4B, Palo Alto, CA 92999", "zip": "92999",
        "dates": {"admit": "2025-11-02", "discharge": "Nov 9, 2025", "auth": "12-NOV-2025", "fu": "1/5/26"},
        "age": 68, "provider": "Dr. Alan Grant", "payer": "Aetna",
        "notes": "Spoke with Rebecca Quillbrook (MRN-0084213377) on 11/03/2025 at 415-167-2309, "
                 "1200 Main Street, Palo Alto. She will call back."}
# every spelling of a real value that must never reach a log or the output
PLANTED = ("quillbrook", "rebecca", "0084213377", "123456789", "167-2309", "1672309", "mquillbrook", "1200 main",
           "palo alto", "92999", "08/23/1962", "1962-08-23")


def _project(tmp: Path, ignored: bool = True) -> Path:
    root = tmp / "proj"
    (root / "clone").mkdir(parents=True)
    (root / "clone" / "config.json").write_text(json.dumps({"base_url": "http://127.0.0.1:9",
                                                            "clock": "2026-01-15T09:00:00Z"}))
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    if ignored:
        (root / ".gitignore").write_text("clone/private/\n")
    return root


def _run(root: Path, *args: str) -> tuple[int, str]:
    p = subprocess.run([sys.executable, str(SG), *args], cwd=root, capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout + p.stderr


def _map(root: Path, records: list[dict], *args: str, name: str = "out") -> tuple[list[dict], dict, str]:
    (root / "in.json").write_text(json.dumps(records))
    code, out = _run(root, "map", "in.json", f"{name}.json", *args)
    assert code == 0, out
    return (json.loads((root / f"{name}.json").read_text()),
            json.loads((root / "clone" / "private" / f"surrogates-{name}.json").read_text()), out)


def _strings(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)
    elif isinstance(obj, (str, int)):
        yield str(obj)


def _no_leak(text: str) -> None:
    low = text.lower()
    for v in PLANTED:
        assert v not in low, f"real value survives ({v})"


# ---------------------------------------------------------------- consistency
@pytest.mark.parametrize("second", [
    {"first": "Rebecca", "last": "Quillbrook", "mrn": "MRN-0084213377"},
    {"name": "Rebecca A. Quillbrook", "mrn": "MRN-0084213377"},
    {"name": "quillbrook, rebecca", "mrn": "MRN-0084213377"},
])
def test_same_person_same_surrogate_everywhere(tmp_path, second):
    rec2 = {**second, "dob": "1962-08-23",
            "notes": "QUILLBROOK called from (415) 167-2309 re MRN-0084213377; Rebecca to fax 415.167.2310"}
    out, mp, _ = _map(_project(tmp_path), [REAL, rec2], "--seed", "3", "--keep-id-prefix")
    a, b = out
    last, first = [w.strip(".") for w in re.split(r",\s*|\s+", a["name"])[:2]]
    if "first" in b:
        assert (b["first"], b["last"]) == (first.title(), last.title())
    else:
        words = {w.lower().strip(".,") for w in b["name"].split()}
        assert {first.lower(), last.lower()} <= words, b["name"]
    assert b["mrn"] == a["mrn"] and b["dob"] == dt.datetime.strptime(a["dob"], "%m/%d/%Y").date().isoformat()
    # inside free text: the same surrogates, in the text's own case and format
    assert b["notes"] == (f"{last.upper()} called from {a['phone']} re {a['mrn']}; {first.title()} to fax "
                          f"{a['fax']}"), b["notes"]
    assert a["notes"].startswith(f"Spoke with {first.title()} {last.title()} ({a['mrn']}) on ")
    assert a["address"].split(",")[0] in a["notes"]
    assert "She will call back." in a["notes"]  # lower-case words are never names
    assert len(mp["date_offsets"]) == 1  # one patient, one offset
    _no_leak(json.dumps(out))


def test_lowercase_word_equal_to_a_name_is_kept(tmp_path):
    out, _, _ = _map(_project(tmp_path), [{"name": "Will Hope", "notes": "We will hope Will calls; WILL HOPE."}])
    first, last = out[0]["name"].split()
    assert out[0]["notes"] == f"We will hope {first} calls; {first.upper()} {last.upper()}."


# ---------------------------------------------------------------- dates
def test_one_offset_preserves_every_interval(tmp_path):
    out, mp, _ = _map(_project(tmp_path), [REAL], "--seed", "11")
    real = [surrogates.dates_in(v)[0] for v in [REAL["dob"], *REAL["dates"].values()]]
    sur = [surrogates.dates_in(v)[0] for v in [out[0]["dob"], *out[0]["dates"].values()]]
    shifts = {s - r for s, r in zip(sur, real)}
    assert len(shifts) == 1, shifts
    (shift,) = shifts
    assert 1 <= abs(shift.days) <= 180
    assert list(mp["date_offsets"].values()) == [shift.days]
    for r, s in zip([REAL["dob"], *REAL["dates"].values()], [out[0]["dob"], *out[0]["dates"].values()]):
        assert re.sub(r"[A-Za-z]+", "M", re.sub(r"\d", "9", r)) == re.sub(r"[A-Za-z]+", "M", re.sub(r"\d", "9", s)) \
            or len(r.split()[0]) != 3, (r, s)  # same format (full month names may change length)
    note_date = surrogates.dates_in(out[0]["notes"])[0]
    assert note_date - dt.date(2025, 11, 3) == shift


@pytest.mark.parametrize("max_shift", [1, 30])
def test_shift_never_zero_and_bounded(tmp_path, max_shift):
    # (a zero shift is also impossible via collision avoidance: it lands every date on its own real value)
    recs = [{"mrn": f"{100000 + i}", "dob": (dt.date(1980, 1, 1) + dt.timedelta(days=100 * i)).isoformat()}
            for i in range(12)]
    _, mp, _ = _map(_project(tmp_path), recs, "--max-shift", str(max_shift))
    assert all(1 <= abs(o) <= max_shift for o in mp["date_offsets"].values()), mp["date_offsets"]


@pytest.mark.parametrize("seed", range(8))
def test_shifted_dates_never_equal_a_real_date(tmp_path, seed):
    # max-shift 2 leaves 4 offsets per patient, one of which lands on the other patient's real dob
    recs = [{"mrn": "111111", "dob": "1980-01-01"}, {"mrn": "222222", "dob": "1980-01-03"}]
    out, _, log = _map(_project(tmp_path), recs, "--max-shift", "2", "--seed", str(seed))
    assert not {r["dob"] for r in out} & {r["dob"] for r in recs}
    assert "WARN patient" not in log


def test_unavoidable_date_collision_warns(tmp_path):
    recs = [{"mrn": str(300000 + d), "dob": (dt.date(1980, 1, 1) + dt.timedelta(days=d)).isoformat()}
            for d in range(9)]
    _, _, log = _map(_project(tmp_path), recs, "--max-shift", "2")
    assert "WARN patient 4: every shift within --max-shift 2 lands a date on a real input date" in log, log


def test_unreadable_date_is_red_and_nothing_written(tmp_path):
    root = _project(tmp_path)
    (root / "in.json").write_text(json.dumps([{"name": "Ann Lee", "dob": "the spring of 62"}]))
    code, out = _run(root, "map", "in.json", "out.json")
    assert code == 1 and "RED record 0 dob: no date" in out, out
    assert not (root / "out.json").exists() and "spring" not in out


# ---------------------------------------------------------------- Safe Harbor ages
@pytest.mark.parametrize("rec,age,flagged", [
    ({"dob": "1931-05-02", "age": 94}, 90, True),
    ({"dob": "05/02/1931"}, None, True),                      # no age field: computed from the dob
    ({"dob": "1960-01-01", "age": "92 y"}, "90 y", True),     # the recorded age alone is over 89
    ({"dob": "1936-06-01", "age": 89}, 89, False),
])
def test_age_over_89_collapses_to_90(tmp_path, rec, age, flagged):
    out, mp, log = _map(_project(tmp_path), [{"name": "Ann Lee", "dates": {"visit": "2025-10-01"}, **rec}])
    o = out[0]
    assert o.get("age") == age
    assert bool(mp["flags"]) == flagged and ("flag record 0: age over 89" in log) == flagged
    b = surrogates.dates_in(o["dob"])[0]
    got = REF.year - b.year - ((REF.month, REF.day) < (b.month, b.day))
    if flagged and "age" not in rec or (flagged and isinstance(age, int)):
        assert got == 90, o["dob"]
    if not flagged:
        assert got in (88, 89, 90) and o["dob"] != rec["dob"]


# ---------------------------------------------------------------- reserved formats
@pytest.mark.parametrize("real,pattern", [
    ("(415) 167-2309", r"\(\d{3}\) 555-01\d\d"), ("415.167.2309", r"\d{3}\.555\.01\d\d"),
    ("+1 415-167-2309", r"\+1 \d{3}-555-01\d\d"), ("4151672309", r"\d{3}55501\d\d"), ("167-2309", r"555-01\d\d"),
])
def test_phone_keeps_format_in_fictional_range(tmp_path, real, pattern):
    out, _, _ = _map(_project(tmp_path), [{"name": "Ann Lee", "phone": real, "fax": real}])
    assert re.fullmatch(pattern, out[0]["phone"]), out[0]["phone"]
    assert out[0]["fax"] == out[0]["phone"]  # same real number, same surrogate


@pytest.mark.parametrize("real,pattern", [("123-45-6789", r"9\d\d-\d\d-\d{4}"), ("123456789", r"9\d{8}"),
                                          ("123 45 6789", r"9\d\d \d\d \d{4}")])
def test_ssn_in_invalid_area_keeps_format(tmp_path, real, pattern):
    out, _, _ = _map(_project(tmp_path), [{"ssn": real}])
    assert re.fullmatch(pattern, out[0]["ssn"]), out[0]["ssn"]


def test_carry_over_is_green_with_no_warn_on_the_output(tmp_path):
    """The real values sit in a recording frame's OCR. Shipping IN.json is RED (the control); shipping OUT.json is
    GREEN with zero WARN, so the surrogates are both unrecorded and in carry_over's reserved formats."""
    rec2 = {"first": "Harold", "last": "Finch", "dob": "1931-05-02", "mrn": "55512", "phone": "650-121-7788",
            "email": "hfinch@mail.invalid", "ssn": "234-00-7890", "notes": "Call 650.121.7788 or hfinch@mail.invalid"}
    root = _project(tmp_path)
    out, _, _ = _map(root, [REAL, rec2])
    v = root / "clone" / "frames" / "rec1"
    v.mkdir(parents=True)
    ocr = "\n".join(f"{k}: {x}" for r in (REAL, rec2) for k, x in r.items() if k not in ("provider", "payer"))
    (v / "index.json").write_text(json.dumps([{"frame": "rec1_t00000", "t": 0.0}]))
    (v / "ocr.json").write_text(json.dumps({"rec1_t00000": ocr}))
    (root / "clone" / "personal_data.txt").write_text("# terms\nQuillbrook\n")
    cfg = json.loads((root / "clone" / "config.json").read_text())
    (root / "clone" / "config.json").write_text(json.dumps({**cfg, "personal_data_file": "clone/personal_data.txt"}))

    def carry(data) -> tuple[int, str]:
        (root / "data").mkdir(exist_ok=True)
        (root / "data" / "patients.json").write_text(json.dumps({"patients": data}, indent=1))
        p = subprocess.run([sys.executable, str(CO)], cwd=root, capture_output=True, text=True, timeout=120)
        return p.returncode, p.stdout + p.stderr

    (root / "in.json").unlink()  # the real input lives under clone/private/ in a project, never beside shipped files
    code, log = carry([REAL, rec2])
    assert code == 1 and log.count("\nRED data/patients.json") >= 8, log
    code, log = carry(out)
    assert code == 0, log
    assert "\nWARN " not in log and "0 RED, 0 WARN" in log, log


# ---------------------------------------------------------------- no real value survives
def test_no_real_value_survives_and_check_is_green(tmp_path):
    root = _project(tmp_path)
    out, _, _ = _map(root, [REAL])
    reals = {s.lower() for k, v in REAL.items() if k not in ("provider", "payer", "age") for s in _strings(v)}
    assert not reals & {s.lower() for s in _strings(out)}
    _no_leak(json.dumps(out))
    code, log = _run(root, "check", "out.json", "--input", "in.json")
    assert code == 0, log
    code, log = _run(root, "check", "out.json")  # the mapping alone
    assert code == 0, log


@pytest.mark.parametrize("field,leak,why", [
    ("notes", "Call Rebecca today", "contains a real name"),
    ("notes", "Reached at 415.167.2309", "contains a real identifier"),
    ("mrn", "MRN-0084213377", "equals a real input value"),
    ("notes", "seen 1962-08-23", "contains a real identifier"),   # the real dob in another format
    ("phone", "(212) 167-5309", "phone outside the reserved format"),
    ("email", "someone@webmail.zz", "email outside the reserved format"),
    ("ssn", "123-45-0000", "SSN outside the reserved format"),
])
def test_check_reds_a_planted_leak_without_echoing_it(tmp_path, field, leak, why):
    root = _project(tmp_path)
    out, _, _ = _map(root, [REAL])
    out[0][field] = leak
    (root / "out.json").write_text(json.dumps(out))
    code, log = _run(root, "check", "out.json")
    assert code == 1 and f"RED record 0 {field}: {why}" in log, log
    _no_leak(log)
    assert leak.lower() not in log.lower()


def test_log_and_stdout_never_echo_real_values(tmp_path):
    root = _project(tmp_path)
    _, _, log = _map(root, [REAL])
    _no_leak(log + "".join(p.read_text() for p in (root / "clone" / "evidence").glob("*.log")))


# ---------------------------------------------------------------- determinism
def test_deterministic_by_seed(tmp_path):
    root = _project(tmp_path)
    a, ma, _ = _map(root, [REAL], "--seed", "5", name="a")
    b, mb, _ = _map(root, [REAL], "--seed", "5", name="b")
    c, _, _ = _map(root, [REAL], "--seed", "6", name="c")
    assert a == b and ma["maps"] == mb["maps"] and ma["date_offsets"] == mb["date_offsets"]
    assert a != c


# ---------------------------------------------------------------- IDs, ZIPs, addresses
@pytest.mark.parametrize("real,flags,pattern", [
    ("MRN-0084213377", ["--keep-id-prefix"], r"MRN-\d{10}"),
    ("MRN-0084213377", [], r"[A-Z]{3}-\d{10}"),
    ("W123456789", ["--keep-id-prefix"], r"W[1-9]\d{8}"),
    ("84213377", [], r"[1-9]\d{7}"),
    ("AB12cd34", [], r"[A-Z]{2}\d\d[a-z]{2}\d\d"),
    (84213377, [], r"[1-9]\d{7}"),
])
def test_id_keeps_length_and_character_classes(tmp_path, real, flags, pattern):
    out, _, _ = _map(_project(tmp_path), [{"mrn": real, "member_id": real}], *flags)
    got = out[0]["mrn"]
    assert type(got) is type(real) and got != real
    assert re.fullmatch(pattern, str(got)), got
    assert out[0]["member_id"] == got  # same real value, same surrogate
    if not flags and isinstance(real, str) and real[:3].isalpha():
        assert not str(got).startswith(real[:3])


@pytest.mark.parametrize("real,flags,want", [
    ("92999", [], r"000\d\d"), ("92999-1234", [], r"000\d\d-\d{4}"),
    ("92999", ["--keep-zip3"], r"92900"), ("03601", ["--keep-zip3"], r"000\d\d"),  # 036: < 20,000 people
])
def test_zip(tmp_path, real, flags, want):
    out, _, log = _map(_project(tmp_path), [{"zip": real}], *flags)
    assert re.fullmatch(want, out[0]["zip"]), out[0]["zip"]
    assert ("confirm each 3-digit area" in log) == bool(flags)


@pytest.mark.parametrize("flags,city_kept", [([], False), (["--keep-city"], True)])
def test_address_street_city_state(tmp_path, flags, city_kept):
    out, _, _ = _map(_project(tmp_path), [{"address": "1200 Main Street, Palo Alto, CA 92999",
                                          "addr2": {"street": "12 Oak Rd", "city": "Palo Alto", "state": "CA",
                                                    "zip": 92999}}], *flags)
    street, city, tail = [p.strip() for p in out[0]["address"].split(",")]
    assert re.fullmatch(r"\d{4} [A-Z][a-z]+ (Street|Avenue|Road|Lane|Drive|Court|Place|Way)", street), street
    assert (city == "Palo Alto") == city_kept
    assert re.fullmatch(r"CA 000\d\d", tail), tail
    assert out[0]["addr2"]["city"] == city and out[0]["addr2"]["state"] == "CA"  # free text sees the same city


def test_staff_and_organisations_are_replaced(tmp_path):
    """Staff and organisation names identify the source site: replaced everywhere, type words and titles kept."""
    rec = {**REAL, "staff": ["Kellan Morrow"], "facility": "Northbridge Valley Medical Center",
           "supplier": "Quellmont Mobility Supply, Inc.",
           "notes": "Dr. Grant at Northbridge Valley Medical Center; Kellan Morrow faxed Quellmont Mobility Supply."}
    root = _project(tmp_path)
    out, _, log = _map(root, [rec])
    o = out[0]
    assert o["provider"].startswith("Dr. ") and "grant" not in o["provider"].lower(), o
    assert o["facility"].endswith(" Medical Center") and o["supplier"].endswith(" Mobility Supply, Inc."), o
    low = json.dumps(o).lower()
    assert not [w for w in ("alan", "grant", "kellan", "morrow", "northbridge", "valley", "quellmont", "aetna")
                if re.search(rf"\b{w}\b", low)], o
    code, log = _run(root, "check", str(root / "out.json"))
    assert code == 0, log
    (root / "out.json").write_text(json.dumps([{**o, "notes": "faxed Quellmont today"}]))
    code, log = _run(root, "check", str(root / "out.json"))
    assert code == 1 and "record 0 notes: contains a real identifier" in log, log
    assert "quellmont" not in log.lower(), log


IDS = {"claim": "CLM-55120938", "auth": "PA77310492", "referral": "RF-20931", "npi": "1234567893",
       "serial": "SN4471-QZ", "lot": "L0938", "account": "4471209", "license": "G77120"}


def test_record_ids_are_replaced_and_an_npi_never_validates(tmp_path):
    """Claim, auth, referral, NPI, licence, device serial and lot numbers are IDs: replaced in fields and free text."""
    assert surrogates.npi_valid(IDS["npi"]) and not surrogates.npi_valid("1234567894")
    root = _project(tmp_path)
    out, _, _ = _map(root, [{**REAL, **IDS, "notes": f"auth {IDS['auth']} for serial {IDS['serial']}"}])
    o = out[0]
    for k, real in IDS.items():
        assert o[k] != real and len(o[k]) == len(real) and real.lower() not in json.dumps(o).lower(), (k, o)
    for seed in range(60):  # about one draw in ten is a valid NPI before the check digit is broken
        sg = surrogates.Surrogates(seed, dt.date(2026, 1, 15))
        sg.real_ids = set()
        assert not surrogates.npi_valid(sg.ident(IDS["npi"], npi=True)), seed
    code, log = _run(root, "check", "out.json", "--input", "in.json")
    assert code == 0, log
    (root / "out.json").write_text(json.dumps([{**o, "notes": f"claim {IDS['claim']}"}]))
    code, log = _run(root, "check", "out.json", "--input", "in.json")
    assert code == 1 and "record 0 notes: contains a real identifier" in log, log


def test_apply_rewrites_a_goal_through_the_alias_map(tmp_path):
    """One command puts a task goal (or seed JSON) through the alias map: names, IDs, phones and dates in any format."""
    root = _project(tmp_path)
    out, _, _ = _map(root, [REAL])
    goal = ("Fax the order for Rebecca Quillbrook (MRN-0084213377, DOB 1962-08-23) to 415-167-2309, "
            "then note QUILLBROOK's call; the patient will call back.")
    (root / "goal.txt").write_text(goal)
    code, log = _run(root, "apply", "goal.txt", "goal.out.txt")
    assert code == 0, log
    new = (root / "goal.out.txt").read_text()
    _no_leak(new)
    assert "the patient will call back" in new and out[0]["mrn"] in new, new
    assert re.search(r"DOB \d{4}-\d{2}-\d{2}\)", new) and "1962-08-23" not in new, new
    _no_leak(log)



@pytest.mark.parametrize("text, want", [
    ("MIRIAM Smith and Mirıam; we smith", "DANA Jones and Dana; we smith"),  # the map holds an OCR'd dotless "ı"
    ("Mirıam SMITH", "Dana JONES"),
])
def test_apply_matches_a_name_whatever_its_dotted_or_dotless_i(text, want):
    """An OCR'd first name with a dotless "ı" matches "I" under re.I, so a lowered lookup must not raise KeyError and
    crash prep before the build starts. Every case of the name is replaced."""
    for key in ("mirıam", "miriam"):
        got, _ = surrogates.apply_text(text, {"maps": {"name": {key: "dana", "smith": "jones"}}})
        assert got == want, (key, got)

# ---------------------------------------------------------------- the never-shipped mapping
@pytest.mark.parametrize("ignored", [True, False])
def test_mapping_must_be_git_ignored(tmp_path, ignored):
    out, mp, log = _map(_project(tmp_path, ignored=ignored), [REAL])
    assert "clone/private/ holds real data" in log
    assert ("WARN clone/private/surrogates-out.json is not git-ignored" in log) == (not ignored), log
    assert mp["maps"]["name"]["quillbrook"].lower() in json.dumps(out).lower()


def test_free_text_replaces_whole_org_phrases_never_common_words(tmp_path):
    """An org's words become place words only inside the org's phrase: a goal's "best option" or "better" is no org."""
    rec = {**REAL, "supplier": "Quellmont Option Wellness Group", "payer": "Tavistane Better Health",
           "notes": "Choose the best option and fax the order to Quellmont Option Wellness Group. It is better to call "
                    "Tavistane Better first; Quellmont Option Wellness faxed back."}
    root = _project(tmp_path)
    out, _, _ = _map(root, [rec])
    notes = out[0]["notes"]
    assert "Choose the best option and fax the order to " in notes and "It is better to call " in notes, notes
    assert not re.search(r"(?i)\b(quellmont|tavistane)\b", notes), notes
    assert f"fax the order to {out[0]['supplier']}." in notes, notes  # the phrase and its prefix variants
    code, log = _run(root, "check", str(root / "out.json"))
    assert code == 0, log


def test_distinctive_org_word_is_replaced_and_flagged_in_any_case(tmp_path):
    """Only a common English word of an org name ("option") is left alone outside the phrase; a distinctive one is
    replaced in any case, inside slugs and paths too, and `check` REDs it if it is left."""
    rec = {**REAL, "supplier": "Morvenhal Option Ashby Group",
           "notes": "File morvenhal-pa_intake.pdf, logo /logos/ashby.svg, MORVENHAL desk; choose the best option."}
    root = _project(tmp_path)
    out, _, _ = _map(root, [rec])
    notes = out[0]["notes"]
    assert not re.search(r"(?i)morvenhal|ashby", notes) and notes.endswith("choose the best option."), notes
    assert _run(root, "check", str(root / "out.json"))[0] == 0
    for leak in ("see /logos/ashby.svg", "morvenhal-pa_intake.pdf"):
        (root / "out.json").write_text(json.dumps([{**out[0], "notes": leak}]))
        code, log = _run(root, "check", str(root / "out.json"))
        assert code == 1 and "record 0 notes: contains a real identifier" in log, log
        assert "morvenhal" not in log.lower() and "ashby" not in log.lower()


def test_org_surrogate_that_keeps_type_words_still_passes_the_privacy_gate():
    """An org whose first and last words are type words ("National X Mobility") must not keep both: deid_scan reads a
    3-word term's first and last words as a name, so the commit hook refused such a surrogate."""
    sys.path.insert(0, str(SKILLS / "verify-benchmark" / "scripts"))
    import deid_scan

    class One:
        def __init__(self, s):
            self.s = s

        def read_text(self):
            return self.s
    sg = surrogates.Surrogates(7, dt.date(2026, 1, 15))
    sg.real_tokens = set()  # a mapping run sets the records' name tokens
    for real in ("National Brightwater Mobility", "Central Quellmont Supply", "Option Tavistane Care"):
        sur = sg.org(real)
        assert sur != real and not deid_scan.Terms(One(real)).hits(sur), (real, sur)
        assert sur == sg.org(real)  # stable
    assert "mobility" not in sg.maps["orgword"]  # swapped inside the phrase only: "power mobility device" stays
    out = sg.free_text("Order a power mobility device from National Brightwater Mobility.", 0)
    assert "power mobility device" in out and "Brightwater" not in out, out


def test_no_surrogate_uses_a_word_the_recordings_show(tmp_path):
    """A surrogate name must not be a name a recorded worklist shows (not in the drafted records), or carry_over
    refuses the commit. The avoid set holds every word of the frames' OCR as well as the term list."""
    import json as _json
    import surrogates as S
    root = tmp_path
    (root / "clone" / "frames" / "v1").mkdir(parents=True)
    (root / "clone" / "frames" / "v1" / "ocr_words.json").write_text(_json.dumps(
        {"frames": {"f1": [["Grelvnik", 0, 0, 9, 9], ["Orders", 0, 0, 9, 9]]}}))
    (root / "clone" / "pd.txt").write_text("Quillon\n")
    av = S._avoid_terms(root, {"personal_data_file": "clone/pd.txt"})
    assert {"grelvnik", "orders", "quillon"} <= av


def test_apply_replaces_a_whole_value_whatever_its_dotted_or_dotless_i():
    """Whole values (IDs, organisations, addresses) fold like names: a lower-cased lookup lets an OCR'd dotless "ı"
    match the pattern but miss the map, so the real value would stay."""
    got, _ = surrogates.apply_text("Fax to NORTHBRIDGE CLINIC and Northbrıdge Clinic",
                                   {"maps": {"org": {"Northbrıdge Clinic": "Ashford Care"}}})
    assert got == "Fax to ASHFORD CARE and Ashford Care", got


def test_generated_surrogates_never_read_as_a_recorded_name_to_the_privacy_scanner():
    """deid_scan matches names fuzzily and inside words, so a surrogate drawn from the census pools can read as a
    recorded name ("Anderson" for "Zanderson", "Edward" for "Dwar") and check-origin would send the agent its own
    surrogate as a recorded value. A candidate the scanner matches against a real name word is drawn again."""
    import random  # noqa: PLC0415
    from deid_scan import Terms  # noqa: PLC0415
    rnd = random.Random(1)
    reals = [f"{rnd.choice(surrogates.FIRST)} {rnd.choice(surrogates.LAST)}" for _ in range(60)]
    sg = surrogates.Surrogates(7, REF)
    sg.run([{"name": n} for n in reals])
    terms = Terms(surrogates._Lines(list(dict.fromkeys(reals + [n.split()[-1] for n in reals]))))
    flagged = [n for n in reals if terms.hits(sg.maps["fullname"][n])]
    assert flagged == [], len(flagged)


def _ocr(root: Path, video: str, frames: dict[str, str]) -> None:
    d = root / "clone" / "frames" / video
    d.mkdir(parents=True, exist_ok=True)
    (d / "ocr.json").write_text(json.dumps({"frames": frames}))


def test_a_label_phrase_is_a_label_on_two_screens_never_a_surname_in_running_text(tmp_path):
    """OCR repeats one screen on many frames, so protecting any 2-4 word phrase seen twice holding a name's word would
    let a surname that is also an English word ("Lantern") survive the scrub inside "Ordered by Lantern" and "Spoke with
    Lantern today". A phrase is protected only when it reads as an interface label (before a colon, a
    column header, a whole short line) on 2+ distinct screens or recordings, and never when it sits in running text."""
    if not surrogates._english():
        pytest.skip("no system word list")
    names = {"lantern", "phone", "provider", "service", "notes"}
    same = "Patient Chart\nOrdered by Lantern\nSpoke with Lantern today\nHome Phone\nLantern Notes"
    _ocr(tmp_path, "v1", {f"f{k}": same for k in range(4)})  # one screen, four frames
    assert surrogates.recorded_label_phrases(tmp_path, names) == frozenset()
    _ocr(tmp_path, "v2", {"g1": "Referrals\nOrdered by Lantern\nSpoke with Lantern today\nHome Phone\n"
                                "Date of Service: 01/02/2026\nPatient    Ordering Provider    Status\n"
                                "Lantern Notes\nPlease see the lantern notes from the last visit before signing"})
    _ocr(tmp_path, "v3", {"h1": "Encounter\nHome Phone\nDate of Service: 02/03/2026\n"
                                "Patient    Ordering Provider    Status\nLantern Notes"})
    got = surrogates.recorded_label_phrases(tmp_path, names)
    assert got == {"home phone", "date of service", "ordering provider"}, got


def test_orgword_pool_never_runs_out():
    """Vendor, payer and product names count as organisations, so a build can have more distinctive org words than the
    50 place words; setup must never raise "no free orgword surrogate after 500 draws". 300 invented organisations get
    distinct, consistent, seed-deterministic surrogates that neither equal nor are read as a recorded word."""
    syl = ["zor", "vak", "quel", "brin", "tosh", "mur", "dax", "fen", "lio", "pra", "skel", "wym", "hul", "ond", "trev"]
    words = list(dict.fromkeys((a + b + c).capitalize() for a in syl for b in syl for c in syl if len({a, b, c}) == 3))
    orgs = [f"{words[i]} {words[i + 300]} Health" for i in range(300)]

    def run():
        sg = surrogates.Surrogates(11, dt.date(2026, 1, 15))
        sg.real_tokens = set()
        return sg, [sg.org(o) for o in orgs]
    sg, out = run()
    assert run()[1] == out  # deterministic per seed
    assert [sg.org(o) for o in orgs] == out  # consistent
    sur = sg.maps["orgword"]
    assert len(sur) == 600 and len(set(sur.values())) == 600  # injective
    real = {w.lower() for o in orgs for w in o.split()[:2]}
    assert all(re.fullmatch(r"[A-Za-z]+", s) and s.lower() not in real for s in sur.values())
    assert not any(sg._scanned(s, real) for s in sur.values())
