"""Carry-over scan: no identifier-shaped value the recordings show may appear in what you ship.

Usage (from the clone project):
  python3 carry_over.py [--frames-dir DIR] [PATH ...]

deid_scan.py only finds the terms someone listed. This finds the ones nobody listed: a value shaped like an
identifier that appears both in a recording frame's OCR text and in a shipped text file was copied from the
recordings, so it is real data that survived.
Recording side: every frame's OCR from check_ui_text's cache (clone/frames/<video>/ocr.json; --frames-dir for another
frames root). Frames missing from the cache are OCR'd with the same function and cached (the log says how many).
Shipped side, as deid_scan's full scan: every git-tracked or untracked-not-ignored file (git-ignored files do not
ship) without clone/frames, clone/.cache and the personal-data file; each file's
path (also read with _ as a space or dash: chart_04_22_1967.md); image text (.png .jpg .gif .webp OCR'd) and PDF
text; and the git history (every blob reachable from any ref, every commit and tag message, every path that ever
existed), through deid_scan's Scanner and scan_history. With PATHs: those only, no history.
Identifiers, normalised on both sides: phone/fax numbers (10 digits), SSN shapes, emails, full dates in any common
format (as Y-M-D: also YYYYMMDD and X12 D8*YYYYMMDD, HL7 YYYYMMDDHHMM[SS], DDMONYY, Mon D 'YY, D.M.YYYY, a form's
spaced MM DD YYYY (MM DD YY after a date label), date(Y, M, D) and new Date(Y, M-1, D); a year alone is not one,
nor a build date inside a version string), ZIP+4, a 5-digit ZIP after
a state code (RED only when a recorded street address is within one line, else WARN: a city's ZIPs collide by
chance), numbers of 6+ digits (zero-padded ones also without the zeros), letter-prefixed IDs (A12345678,
AB12-34567), mixed payer IDs (MBI 1EG4TE5MK73 or 1EG4-TE5-MK73: 8-15 characters, 3+ digits, 2+ letters, one case)
and any value after an ID label (MRN, Accession, Specimen, Acct, Member ID/#, Insured's ID, Subscriber ID, Policy,
Patient Account, Order, Requisition, NPI, Case, Encounter/CSN, Claim, ICN, Visit, HAR: "X12-34567", "123 456 7890";
not Group #, which an employer's whole plan shares), street addresses (number after any non-alphanumeric, as in
X12 N3*/HL7 ^; capitalised name; suffix), a facility's included. A recorded ID of 7+ characters also matches
with any separators in the shipped text (t-825-3839, 2276-112-564, hm22^08649, a CSV row's V337,0338). The shipped
text is also read as deid_scan.norm_views() rewrites it (JS concatenation joined, <tspan> runs joined, identifiers
split into words, obfuscated emails restored, CSV columns as gaps) and with base64 tokens decoded (reported with
" (base64)"); hits keep their original line numbers. A toll-free number is a phone like any other.
Short ids (2-4 letters, an optional - or _, 3-4 digits) are below those floors, so they are read as a scheme: a
prefix and width the frames show with 2+ distinct numbers is RED in a shipped file that holds a recorded one or 2+ ids
on it (surrogates numbered on the recorded scheme land on the recorded values; short_id_problems).
Names, three sources: (1) "name (recorded label)": every person name a frame shows after a label (Patient:, Patient
Name, Pt:, Member:, Subscriber:, Guarantor:, Insured:, Ordering/Referring Provider:, and Name: in "Last, First"
form; without a colon: Patient's/Insured's/Subscriber's Name, Guarantor, Attending, Rendering/Referring/Attending/
Ordering/Billing/Supervising Provider or Physician, also as CMS-1500 captions "2. PATIENT'S NAME (Last Name, First
Name, Middle Initial)" with the value on the line below, and box 17's DN/DK/DQ qualifier), or right before DOB/MRN
in a banner; a name without a colon label never takes a screen word (Self, Summary, Details), searched in the
shipped text in both orders, with or without middle names, and as the surname (6+ letters) beside the first initial
or after "Pt"/"Patient" (a note's "Pt Last"); (2) "name": the values of seed-data JSON fields (data/**/*.json, and any .json the config
names) whose key is a person's name (firstName, lastName, patientName, provider, ...; a plain `name` only beside a
dob/mrn/ssn/gender/sex/age key) that a frame also shows. Whole words, case-insensitive; a word of 6+ letters may
differ by one edit (a transcription slip), reported with " (fuzzy)"; (3) "name (person context)": "Last, First" on a
line with a person word (Dr, provider, nurse, signed, by, ...) and "First Last" right after one or before a credential;
never role or UI words (Front Desk, Case Manager, Delivery Method).
Organisations: "organisation also in recording": a capitalised phrase a frame shows that ends in an organisation word
(Hospital, Clinic, Health, Medical, Center, Care, Pharmacy, Lab, Imaging, Supply, Group, Inc, LLC, ...; or starts
"University of"), with at least one word that is not a screen or generic word (Northbridge Medical Center, not Medical
Records, Diabetic Supplies); matched in full, without its legal suffix, and as its distinctive words with any
organisation word. "organisation (seed field)": the value of a seed-data organisation field (payer, plan, insurance,
carrier, facility, supplier, vendor, ...) holding a word no dictionary or generic list has (not Medicare, Self Pay,
Gold Choice) that a frame shows as whole words, in full or as its longest run holding that word ("<Payer> Health Plan"
in the seed, the bare "<Payer>" cell on screen): a one-word payer or one shown as a bare table cell.
"organisation (recorded name in a note)": a capitalised word of 4+ letters no dictionary or generic list has, on 2+
frames, that a shipped note (.md/.txt/.rst: STATUS.md, REPORT.md, README.md) names while no shipped code or data file
has it: the app replaced that vendor, product or payer name, so the note must too (name the screen or role instead).
"organisation (recorded phrase in a note)": a capitalised phrase of 3-4 words (of/and/&/the/for allowed between) a
shipped note names that 2+ frames show and no shipped code or data file holds: a payer or vendor name made of
dictionary words, or a recorded screen title the app never renders (name the screen by its id).
"organisation (recorded data phrase)": a seed data value (any seed JSON string; in a seed*.py, tuple/list/set elements,
dict values and call arguments) of 3-4 capitalised words, one of 4+ letters no dictionary has, that a frame shows as
whole words: a full payer or vendor name in positional rows no field key marks. UI literals are not read for it.
RED: `path:line: <kind> also in recording <video/frame>` (deid_scan's forms for paths, images, commits and
messages); the value is never echoed, and a path that contains one prints it as ***, so the log is safe to share.
Also RED: an allow-list entry with no `# reason`, and one that holds a person's name (labelled, in seed data or beside
a birth date; "Last, First"; with a title or credential), a date, an email, a street address, a phone/fax/SSN-shaped number or a labelled ID, whatever
its reason. The config date (`clock`, and each task's, also as YYYYMMDD), zero-padded counters under 1000 and runs like
1234567 are exempt.
Allow-list: config carry_over_allow (default clone/carry_over_allow.txt, scanned like any file), one value per line,
`value  # reason`, for public values that identify nobody (a drug code, a national program such as Medicare; plan and
payer names get surrogates). An entry also clears a person-context name and any organisation holding it as words.
RED: a phone or fax number in seed data (a .json under data/, a seed*.py) outside the fictional 555-0100..555-0199,
any area code, 1-/+1-prefixed, toll-free and bare 10/11-digit forms under a phone/fax key included: an invented
real-looking number can equal the original app's data although no recording shows it.
WARN (shipped side only): a phone outside the fictional 555-0100..555-0199 (in a file other than seed data), an email
outside example.com/.org/.net (or a reserved .test/.example/.invalid/.localhost domain), an SSN not starting with 9,
000 or 666.
RED: real_people changed since intake (bench_common.real_people), personal_data_file "none" while it is true, and a
run without frames.
"""
from __future__ import annotations

import argparse
import ast
import datetime as _dt
import hashlib
import html
import itertools
import json
import re
import sys
from collections import Counter
import tempfile
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import (BenchError, Log, _git, die, find_root, load_config, load_tasks,  # noqa: E402
                          real_people)
from check_ui_text import frame_texts  # noqa: E402
from deid_scan import (IMAGE_EXT, OCR_CACHE_VERSION, Scanner, _merge, b64_view, default_files, expand,  # noqa: E402
                       norm_views, ocr_lines, osa, scan_history, scope_problems, without_plugin_lines)

# ---------------------------------------------------------------- identifier extraction
_STATES = ("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
           "OH OK OR PA PR RI SC SD TN TX UT VT VA WA WV WI WY GU VI AS MP").split()
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_SUFFIX = {"street": "st", "avenue": "ave", "road": "rd", "boulevard": "blvd", "drive": "dr", "lane": "ln",
           "court": "ct", "place": "pl", "parkway": "pkwy", "circle": "cir", "terrace": "ter", "highway": "hwy",
           "trail": "trl", "plaza": "plz", "square": "sq", "crossing": "xing", "alley": "aly", "heights": "hts",
           "hollow": "holw", "crescent": "cres", "expressway": "expy", "turnpike": "tpke", "cove": "cv"}
_SUF = "|".join(sorted(set(_SUFFIX) | set(_SUFFIX.values()) | {"way", "loop", "bend", "run", "row", "path", "pike",
                                                               "walk", "glen", "ridge", "landing", "pass", "mews"},
                       key=len, reverse=True))

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?<!\d)(?:\+?1[\s./-]{0,2})?(?:\(\d{3}\)|\d{3})[\s./-]{0,3}\d{3}[\s./-]{0,3}\d{4}(?!\d)"
                   r"(?:\s*(?:x|ext\.?|extension)\s*\d{1,6})?", re.I)  # groups 3-3-4, any of - . / space
SSN = re.compile(r"(?<!\d)(\d{3})[\s./-]{1,2}(\d{2})[\s./-]{1,2}(\d{4})(?!\d)")  # groups 3-2-4
ZIP4 = re.compile(r"(?<![\w-])(\d{5})-(\d{4})(?![\w-])")
ZIPST = re.compile(rf"\b(?:{'|'.join(_STATES)})\.?,? +(\d{{5}})(?![\w-])")
LONG = re.compile(r"(?<!\d)\d{6,}(?!\d)")  # inside any token: no adjacent digit
ALNUM = re.compile(r"(?<![\w.-])[A-Za-z]{1,3}-?\d{5,}[A-Za-z]?(?![\w-])")
ISO = re.compile(r"(?<![\w./-])(\d{4})([/. -])(\d{1,2})\2(\d{1,2})(?![\d.])")
US = re.compile(r"(?<![\w./-])(\d{1,2})([/-])(\d{1,2})\2(\d{4}|\d{2})(?![\w/-]|\.\d)")
USDOT = re.compile(r"(?<![\w./-])(\d{1,2})\.(\d{1,2})\.(\d{4})(?![\w.])")
MDY = re.compile(rf"\b{_MON} +(\d{{1,2}})(?:st|nd|rd|th)?,? +(\d{{4}})\b", re.I)
DMY = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?[ -]+{_MON}[ ,-]+(\d{{4}}|\d{{2}})\b", re.I)
ADDR = re.compile(rf"(?<![A-Za-z0-9])(?<!\d[,.])(\d{{1,6}}) +(?!\d+\b)((?:[NSEW]\.? +)?(?:(?!\d+\b)[A-Z0-9][A-Za-z0-9'-]*\.? +){{0,3}}"
                  rf"[A-Z][A-Za-z'-]*)"
                  rf" +(?i:({_SUF}))\b")


# compact dates: YYYYMMDD, or an HL7 timestamp YYYYMMDDHHMM[SS]
COMPACT = re.compile(r"(?<![\w+.])((?:19|20)\d{2})(\d{2})(\d{2})(?:([01]\d|2[0-3])([0-5]\d)([0-5]\d)?)?(?!\d)")
DMONY = re.compile(rf"(?<![\w])(\d{{1,2}})({'|'.join(_MONTHS)})(\d{{2}}|\d{{4}})(?!\d)", re.I)  # 15JUL25, 15JUL2025
MDYY = re.compile(rf"\b{_MON} +(\d{{1,2}})(?:st|nd|rd|th)?,? +['\u2019](\d{{2}})(?!\d)", re.I)  # Jul 10 '03
EUDOT = re.compile(r"(?<![\w./-])(\d{1,2})\.(\d{1,2})\.(\d{4})(?![\w.])")  # 20.01.1974 (day first)
PYDATE = re.compile(r"(?<![\w.])(?<!new )(?:date|datetime)\(\s*(\d{4})\s*,\s*(\d{1,2})\s*,\s*(\d{1,2})\s*[,)]")
JSDATE = re.compile(r"\bnew\s+Date\(\s*(\d{4})\s*,\s*(\d{1,2})\s*,\s*(\d{1,2})\s*[,)]")  # month from 0
# a letter-prefixed ID split by a dash or caret (accession AB12-34567, CD12^34567)
ALNUM_SPLIT = re.compile(r"(?<![\w.-])[A-Za-z]{1,4}-?\d{1,4}[-^]\d{3,8}[A-Za-z]?(?![\w-])")
# a value after an ID label, any shape: letters, dashes or spaces ("Accession: X12-34567", "Acct 123 456 7890")
# (Group # is left out on purpose: a group number names an employer's plan, shared by every member of it)
LABELLED_ID = re.compile(
    r"(?<![A-Za-z])(?i:mrn|med(?:ical)?\s+rec(?:ord)?|accession|acc|specimen(?:\s+id)?|acct|account|member\s+id|"
    r"order|requisition|req|npi|case|encounter|enc|csn|claim|fin|visit|insured'?s?\s+id|subscriber\s+id|policy|"
    r"member|patient\s+account|icn|dcn|har|(?:authorization|auth|referral|licen[cs]e|serial|s/n|lot|device\s+id|udi)"
    r"(?![a-z]))(?:\s*(?i:#|no\.?|number|num|id))?"
    r"\s*[:#]?\s*((?:[A-Za-z]{1,4}[ -]?)?\d+(?:[ ^./-]\d+)*[A-Za-z]?)(?![\w-])")
# a mixed letters-and-digits ID as payers issue them (MBI 1EG4TE5MK73 or 1EG4-TE5-MK73): 8-15 characters, 3+ digits
# and 2+ letters, one letter case (camelCase is code, lowercase hex is a hash); dashes inside are dropped
MIXED = re.compile(r"(?<![A-Za-z0-9-])(?=(?:[A-Za-z-]*\d){3})(?=(?:[\d-]*[A-Za-z]){2})[A-Za-z0-9]{2,15}"
                   r"(?:-[A-Za-z0-9]{2,6}){0,3}(?![A-Za-z0-9-])")
# a form date with single spaces, as CMS-1500 boxes print it (06 21 1966); a 2-digit year only after a date label
SPACED = re.compile(r"(?<![\w./:-])(0[1-9]|1[0-2]) (0[1-9]|[12]\d|3[01]) ((?:19|20)\d{2})(?![\w./:-])")
SPACED_YY = re.compile(r"(?i:\b(?:date|dob|dos|birth))\b[^\d\n]{0,25}(0[1-9]|1[0-2]) (0[1-9]|[12]\d|3[01]) (\d{2})"
                       r"(?![\w./:-])")
# a version string (leading v, or a -/+ part): a date or number inside it is a build stamp, not an identifier
VERSION = re.compile(r"(?i)(?<![\w.])(?:v\d+(?:\.\d+)+(?:[-+][0-9a-z]+(?:[.-][0-9a-z]+)*)*|"
                     r"\d+(?:\.\d+)+(?:[-+][0-9a-z]+(?:[.-][0-9a-z]+)*)+)")
# shipped side: a run of ID pieces (letters then digits, up to 3 separators between pieces), matched against the
# recorded IDs with the separators dropped: hm22^08649, t-825-3839, 2276-112-564, a CSV row's V337,0338
ID_RUN = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]{1,4}[\W_]{0,3})?\d(?:[\W_]{0,3}\d)*[A-Za-z]?(?![A-Za-z0-9])")
ID_PIECE = re.compile(r"[A-Za-z]+|\d+")
_DIGIT = re.compile(r"\d")


def versions(text: str) -> list[tuple[int, int]]:
    return [m.span() for m in VERSION.finditer(text)] if "." in text else []


_DIRS = {"n", "s", "e", "w", "north", "south", "east", "west", "ne", "nw", "se", "sw"}


def email_key(e: str) -> str:
    """Canonical email: lowercase, the local part without dots or a +tag."""
    local, _, dom = e.lower().rpartition("@")
    return f"e:{local.split('+')[0].replace('.', '')}@{dom}"


def decoded(text: str) -> str:
    """text with HTML entities and %xx escapes decoded (an email in a route or an HTML attribute)."""
    t = html.unescape(text) if "&" in text else text
    return urllib.parse.unquote(t) if "%" in t else t


def _date(y: str, m: int | str, d: int | str) -> str | None:
    yy = int(y)
    if len(y) == 2:
        yy += 2000 if yy <= 30 else 1900
    try:
        day = _dt.date(yy, int(m), int(d))
    except ValueError:
        return None
    return f"d:{day.isoformat()}" if 1900 <= yy <= 2100 else None


def spans(text: str) -> list[tuple[str, str, int, int]]:
    """[(kind, normalised key, start, end)] of the identifier-shaped values in one line of text, first kind per key.
    Keys share a namespace per shape, so the same number matches whether written as a phone, an SSN or a bare ID.
    Kind "zip5" is a bare 5-digit ZIP (after a state code, or the head of a ZIP+4)."""
    if "@" not in text and not _DIGIT.search(text):  # every shape but an email holds a digit
        return []
    out: dict[str, tuple[str, int, int]] = {}
    ver = versions(text)

    def add(kind: str, key: str | None, m: re.Match) -> None:
        if key and key not in out and not any(a <= m.start() and m.end() <= b for a, b in ver):
            out[key] = (kind, m.start(), m.end())

    for m in EMAIL.finditer(text):
        add("email", email_key(m.group()), m)
    for m in PHONE.finditer(text):
        g = re.sub(r"(?i)\s*(?:x|ext\.?|extension)\s*\d{1,6}$", "", m.group())
        d = re.sub(r"\D", "", g)
        if d != g.lstrip("+"):  # a bare digit run is an ID (same key), not a formatted phone
            add("phone", "n:" + (d[1:] if len(d) == 11 else d), m)
    for m in SSN.finditer(text):
        add("ssn", "n:" + re.sub(r"\D", "", m.group()), m)
    for m in ZIP4.finditer(text):
        add("zip", f"z:{m.group(1)}-{m.group(2)}", m)
        add("zip5", f"z:{m.group(1)}", m)
    for m in ZIPST.finditer(text):
        add("zip5", f"z:{m.group(1)}", m)
    for m in ISO.finditer(text):
        add("date", _date(m.group(1), m.group(3), m.group(4)), m)
    for m in US.finditer(text):
        add("date", _date(m.group(4), m.group(1), m.group(3)), m)
    for m in USDOT.finditer(text):
        add("date", _date(m.group(3), m.group(1), m.group(2)), m)
    for m in EUDOT.finditer(text):
        add("date", _date(m.group(3), m.group(2), m.group(1)), m)
    for m in COMPACT.finditer(text):
        add("date", _date(m.group(1), m.group(2), m.group(3)), m)
    for m in DMONY.finditer(text):
        add("date", _date(m.group(3), _MONTHS.index(m.group(2).lower()) + 1, m.group(1)), m)
    for m in MDYY.finditer(text):
        add("date", _date(m.group(3), _MONTHS.index(m.group(1).lower()) + 1, m.group(2)), m)
    for m in PYDATE.finditer(text):
        add("date", _date(m.group(1), m.group(2), m.group(3)), m)
    for m in JSDATE.finditer(text):
        add("date", _date(m.group(1), int(m.group(2)) + 1, m.group(3)), m)
    for m in MDY.finditer(text):
        add("date", _date(m.group(3), _MONTHS.index(m.group(1).lower()) + 1, m.group(2)), m)
    for m in DMY.finditer(text):
        add("date", _date(m.group(3), _MONTHS.index(m.group(2).lower()) + 1, m.group(1)), m)
    if " " in text:
        for m in SPACED.finditer(text):
            add("date", _date(m.group(3), m.group(1), m.group(2)), m)
        for m in SPACED_YY.finditer(text):
            add("date", _date(m.group(3), m.group(1), m.group(2)), m)
    for m in ADDR.finditer(text):
        words = [w.strip(".").lower() for w in m.group(2).split()]
        words = [w for w in words if w not in _DIRS] or words
        add("address", f"a:{m.group(1)} {words[0]}", m)  # house number + first street word: units, suffix vary
    for m in LONG.finditer(text):
        add("id", "n:" + m.group(), m)
        if m.group()[0] == "0" and len(z := m.group().lstrip("0")) >= 6:  # zero-padded (fixed-width, HL7)
            add("id", "n:" + z, m)
        if len(m.group()) == 11 and m.group()[0] == "1":  # +1 and a 10-digit phone
            add("id", "n:" + m.group()[1:], m)
    for m in ALNUM.finditer(text):
        add("id", "n:" + m.group().replace("-", "").upper(), m)
    for m in ALNUM_SPLIT.finditer(text):
        add("id", "n:" + re.sub(r"[-^]", "", m.group()).upper(), m)
    for m in MIXED.finditer(text):
        v = m.group().replace("-", "")
        if len(v) >= 8 and (v.isupper() or (v.islower() and not re.fullmatch(r"[0-9a-f]+", v))):
            add("id", "n:" + v.upper(), m)
    for m in LABELLED_ID.finditer(text):
        v = m.group(1)
        if sum(c.isdigit() for c in v) >= 5:
            add("id", "n:" + re.sub(r"[^A-Za-z0-9]", "", v).upper(), m)
    return [(k, key, a, b) for key, (k, a, b) in out.items()]


def fictional(kind: str, key: str) -> bool:
    """A phone/fax key that is a NANP number (10 digits, or 11 with a leading 1) in 555-0100..555-0199, the range
    reserved for fiction: nobody's number. An SSN or ID that ends in those digits is not."""
    d = key[2:] if key.startswith("n:") else ""
    d = d[1:] if len(d) == 11 and d[0] == "1" else d
    return kind == "phone" and d.isdigit() and len(d) == 10 and d[3:6] == "555" and 100 <= int(d[6:]) <= 199


def trivial(key: str) -> bool:
    """A digit run that identifies nobody: a zero-padded counter under 1000 (0000042) or a run whose every digit steps
    by one the same way (1234567890, 9876543)."""
    d = key[2:] if key.startswith("n:") else ""
    if not d.isdigit():
        return False
    steps = {(int(b) - int(a)) % 10 for a, b in zip(d, d[1:])}
    return (d[0] == "0" and int(d) < 1000) or steps in ({1}, {9})


def extract(text: str) -> list[tuple[str, str]]:
    """[(kind, normalised key)] of spans(text); a bare ZIP's kind is "zip"."""
    return [("zip" if k == "zip5" else k, key) for k, key, _, _ in spans(text)]


# ---------------------------------------------------------------- names from seed data
_ROLES = ("patient", "provider", "physician", "guarantor", "subscriber")
_NAME_KEYS = {"first", "last", "surname", "firstname", "lastname", "middlename", "fullname", "givenname", "familyname"}
_PERSON = ("dob", "birth", "mrn", "ssn", "gender", "sex")


def phrase(s: str) -> str:
    return " ".join(re.findall(r"[^\W\d_]+", str(s).lower()))


def _nk(k: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(k).lower())


def _name_key(k: str, person: bool) -> bool:
    if k in _NAME_KEYS or (any(r in k for r in _ROLES) and (k in _ROLES or k.endswith("name"))):
        return True
    return person and (k == "name" or k.endswith("name"))


# a unit of a care organisation: with every other word generic, the value names a department, not a person
_UNIT = {"care", "center", "centre", "centers", "clinic", "clinics", "department", "dept", "unit", "units", "service",
         "services", "hospital", "hospitals", "health", "healthcare", "medicine", "surgery", "surgical", "therapy",
         "therapies", "rehab", "rehabilitation", "imaging", "radiology", "lab", "labs", "laboratory", "pharmacy",
         "office", "practice", "group", "team", "medical", "wound", "oncology", "dialysis", "infusion", "emergency",
         "urgent", "primary", "inpatient", "outpatient"}
_SPECIALTY = ("ology", "iatry", "iatrics")


def _department(p: str) -> bool:
    """A department or clinic stored under a person key ("provider": "Wound Care Center", "Cardiology"): every word
    generic or a specialty and at least one a care unit or specialty. A name like "June West" or "Al Ng" is not."""
    ws = p.split()
    return bool(ws) and all(w in _GENERIC or w.endswith(_SPECIALTY) for w in ws) and \
        any(w in _UNIT or w.endswith(_SPECIALTY) for w in ws)


def _name_value(v: str) -> str | None:
    if not 2 <= len(v) <= 80 or re.search(r"[\d@/]", v):
        return None
    p = phrase(v)
    return p if len(p.replace(" ", "")) >= 3 and len(p.split()) <= 6 and not _department(p) else None


def name_values(obj, src: str, out: dict[str, str]) -> None:
    """{phrase: source file} for every person-name field value in a JSON document."""
    if isinstance(obj, dict):
        person = any(any(h in _nk(k) for h in _PERSON) or _nk(k) == "age" for k in obj)
        for k, v in obj.items():
            if isinstance(v, str):
                if _name_key(_nk(k), person) and (p := _name_value(v)):
                    out.setdefault(p, src)
            else:
                name_values(v, src, out)
    elif isinstance(obj, list):
        for v in obj:
            name_values(v, src, out)


# seed fields that hold an organisation: a payer, plan, facility or vendor. A one-word payer, or a payer shown as a bare
# table cell, ends in no organisation word, so harvest_orgs never sees it
_ORG_FIELDS = ("payer", "payor", "insurer", "insurance", "carrier", "healthplan", "planname", "facility",
               "organization", "organisation", "orgname", "supplier", "vendor", "manufacturer", "pharmacy", "practice")


# coverage names a payer only as the whole key or with a name ending (coverageNote, coverageCriteria are text)
_COVERAGE = ("coverage", "coveragename", "coveragepayer", "coverageplan", "coverageprovider", "coverageorg")


def _org_key(k: str) -> bool:
    """A key naming an organisation, not a category of one (insuranceType "Medigap", facilityType "Telehealth") or
    text about one (payerNotes, coverageReason)."""
    return not k.endswith(("type", "status", "category", "class", "mode", "note", "notes", "reason", "criteria",
                           "description", "comment", "comments")) and (
        k in ("plan", "org", "company", "clinic", "hospital") or k in _COVERAGE or k.endswith("coverage") or
        any(k.endswith(f) or k.startswith(f) for f in _ORG_FIELDS))


def _nwords(ws: list[str]) -> int:
    """Words of a name, connectors (of, and, the, for) aside."""
    return sum(w not in _CONNECT for w in ws)


# a list or object of organisations ({"payers": [{"name": ...}]}): its name keys hold an organisation too
_ORG_PLURALS = {"payers", "payors", "insurers", "insurances", "carriers", "plans", "healthplans", "facilities",
                "organizations", "organisations", "orgs", "companies", "clinics", "hospitals", "pharmacies",
                "practices", "suppliers", "vendors", "manufacturers"}
_NAME_OF = {"name", "label", "title", "displayname", "fullname", "shortname"}


def org_values(obj, src: str, out: dict[str, str], within: bool = False) -> None:
    """{phrase: source file} for every organisation field value in a JSON document (an organisation key, or a name key
    inside an organisation list or object) that holds a word of its own no dictionary has: not only generic,
    organisation or everyday words (Medicare, Self Pay, Home Health, Gold Choice); or a name of 3-4 words, one not
    generic, which counts only where a frame shows it whole."""
    from deid_scan import known  # noqa: PLC0415
    if isinstance(obj, dict):
        for k, v in obj.items():
            nk = _nk(k)
            if isinstance(v, str):
                if (_org_key(nk) or (within and nk in _NAME_OF)) and 2 <= len(v) <= 80 and not re.search(r"[\d@/]", v):
                    ws = phrase(v).split()
                    if 1 <= len(ws) <= 6 and (any(_distinct(w) and len(w) >= 4 and not known(w) for w in ws) or
                                              (3 <= _nwords(ws) <= 4 and any(_distinct(w) for w in ws))):
                        out.setdefault(" ".join(ws), src)
            else:
                org_values(v, src, out, nk in _ORG_PLURALS or _org_key(nk))
    elif isinstance(obj, list):
        for v in obj:
            org_values(v, src, out, within)


# a full proper name stored as a data value: 3-4 capitalised words (an initial counts), one of them no dictionary has.
# Read from data positions only, never from UI literals, which must copy recorded labels: a payer's full name can
# sit in positional seed.py rows or a seed JSON value, where no field key says "payer"
DATA_WORD = re.compile(r"[A-Z][A-Za-z'&.-]*")


def json_strings(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    vals = obj.values() if isinstance(obj, dict) else obj if isinstance(obj, list) else ()
    return [s for v in vals for s in json_strings(v)]


def py_data_strings(src: str) -> list[str]:
    """String literals in a seed module's data positions: elements of tuples, lists and sets, dict values, and call
    arguments (Payer("..."), dict(name=...)); not dict keys or docstrings."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return []
    out = []
    for n in ast.walk(tree):
        if isinstance(n, (ast.Tuple, ast.List, ast.Set)):
            vals = n.elts
        elif isinstance(n, ast.Dict):
            vals = n.values
        elif isinstance(n, ast.Call):
            vals = [*n.args, *(k.value for k in n.keywords)]
        else:
            continue
        out += [v.value for v in vals if isinstance(v, ast.Constant) and isinstance(v.value, str)]
    return out


def data_phrases(values: list[str], src: str, out: dict[str, str]) -> None:
    from deid_scan import known  # noqa: PLC0415
    for v in values:
        ws = v.split()
        if 3 <= len(ws) <= 4 and all(DATA_WORD.fullmatch(w) for w in ws):
            p = phrase(v)
            if any(len(w) >= 4 and not known(w) for w in p.split()):
                out.setdefault(p, src)


# a capitalised word of 4+ letters that no dictionary has: product, vendor, payer and place names
PROPER = re.compile(r"(?<![A-Za-z])[A-Z][a-z][A-Za-z]{2,}(?![A-Za-z])")
NOTE_EXT = {".md", ".markdown", ".txt", ".rst"}
APP_EXT = {".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".json", ".html", ".htm", ".css", ".svg", ".csv", ".yaml",
           ".yml", ".toml", ".sql"}


def note_nouns(texts: dict[str, str], files: list[Path], skip: set[Path]) -> dict[str, str]:
    """{word: first frame} for each recorded proper noun a shipped note (STATUS.md, REPORT.md, README.md) names that the
    app itself never shows: a capitalised word no dictionary or generic list has, on 2+ frames, absent from every
    shipped code and data file. The app replaced it (a vendor, product or payer name), so the note is the only copy
    (one build shipped three product names this way in its STATUS.md and clone/REPORT.md)."""
    from deid_scan import known  # noqa: PLC0415
    seen: dict[str, list[str]] = {}
    for f, t in texts.items():
        for w in set(PROPER.findall(t)):
            seen.setdefault(w, []).append(f)
    rec = {w: fs[0] for w, fs in seen.items() if len(fs) >= 2 and not known(w.lower()) and w.lower() not in _GENERIC}
    if not rec:
        return {}
    notes, app = set(), set()
    for f in files:
        sfx = f.suffix.lower()
        if f.resolve() in skip or sfx not in NOTE_EXT | APP_EXT:
            continue
        try:
            t = f.read_text(errors="replace")
        except OSError:
            continue
        if sfx in NOTE_EXT:
            notes |= set(PROPER.findall(t)) & set(rec)
        else:
            app |= {w.lower() for w in re.findall(r"[A-Za-z]{4,}", t)}
    return {w: rec[w] for w in sorted(notes) if w.lower() not in app}


# a capitalised run of 3+ words, up to two of of/and/&/the/for between them ("Bank of the West Mutual"); note_phrases
# reads every window of 3-4 capitalised words in it (a sentence's first word or a heading may run into the name)
NOTE_PHRASE = re.compile(r"(?<![A-Za-z])[A-Z][A-Za-z'’&-]+(?:\s+(?:(?:of|and|&|the|for)\s+){0,2}[A-Z][A-Za-z'’&-]+){2,}"
                         r"(?![A-Za-z])")
_CONN = {"of", "and", "the", "for"}
# where a note lives: a NOTE_EXT file outside these folders (a .md or .txt under data/ or public/ is a document the app
# serves, not a note); every other shipped text file is the app, read with markup tags dropped and entities decoded
_DATA_DIRS = {"data", "public", "documents", "docs-data", "fixtures", "seed", "seeds", "tasks", "static", "assets"}
UI_EXT = {".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".html", ".htm", ".css", ".scss", ".svg", ".vue", ".svelte",
          ".mdx", ".jsonl", ".xml"}


def _flat(t: str) -> str:
    """Letters-only words, the way NameMatcher and the allow keys read them, with & read as `and`."""
    return f" {phrase(t.replace('&', ' and '))} "


def _windows(run: str) -> list[str]:
    """Each flattened window of a capitalised run that starts and ends on a word and holds 3-4 words (a connector or a
    one-letter piece such as the s of an apostrophe does not count), longest first."""
    w = _flat(run).split()
    caps = [i for i, x in enumerate(w) if x not in _CONN and len(x) > 1]
    out = [" ".join(w[caps[a]:caps[a + n - 1] + 1]) for n in (4, 3) for a in range(len(caps) - n + 1)]
    return list(dict.fromkeys(out))


# a word that makes a window the title of a document, form or screen, not an organisation (Advance Beneficiary Notice,
# Letter of Medical Necessity, Local Coverage Determination, Episode Audit Report)
_DOC_WORDS = set("""notice letter certificate order determination advice report form statement summary explanation
review request record records audit attestation referral remittance episode appeal appeals denial claim claims policy
guideline guidelines criteria worksheet checklist queue inbox portal dashboard screen page tab section detail details
history log""".split())


def _named(p: str) -> bool:
    """A window that can name an organisation: one word at least that no generic list has (Durable Medical Equipment
    and Prior Authorization Request name no one) and no document word (a recorded form or screen title is no
    organisation: the note names the screen by its id)."""
    ws = [w for w in p.split() if w not in _CONN and len(w) > 1]
    return any(_distinct(w) for w in ws) and not any(w in _DOC_WORDS for w in ws)


def note_phrases(texts: dict[str, str], files: list[Path], skip: set[Path], root: Path
                 ) -> dict[str, tuple[str, list[tuple[str, int]]]]:
    """{phrase: (first frame, [(note, line)])} for each capitalised phrase of 3-4 words a shipped note names that 2+
    frames show as whole words and no other shipped file holds: the app dropped or replaced it, so the note is the only
    copy. A recorded record's text the seed or a task copies (a chart phrase) is the app's; a payer the seed holds in an
    organisation field is RED there and in the note (org_values).
    note_nouns needs a word no dictionary has; a payer or vendor name made only of dictionary words needs this (one
    build shipped such names in its STATUS.md and screen notes). A recorded screen title the app never renders reads
    the same: name the screen by its id instead. Phrases come from the current notes only: once a note drops one, its
    copies in older commits are not searched (note_nouns reads the same way)."""
    frames = {f: _flat(t) for f, t in texts.items()}
    by_pair: dict[tuple[str, str], set[str]] = {}  # adjacent words -> frames: a window's pairs narrow the frames fast
    for f, t in frames.items():
        ws = t.split()
        for pr in set(zip(ws, ws[1:])):
            by_pair.setdefault(pr, set()).add(f)
    runs: dict[str, list[tuple[str, int]]] = {}
    ui: list[str] = []
    base = root.resolve()
    for f in files:
        r = f.resolve()
        sfx = f.suffix.lower()
        if r in skip or sfx not in NOTE_EXT | APP_EXT | UI_EXT:
            continue
        rel = r.relative_to(base) if r.is_relative_to(base) else r
        note = sfx in NOTE_EXT and not any(p.lower() in _DATA_DIRS for p in rel.parts[:-1])
        try:
            t = html.unescape(f.read_text(errors="replace"))
        except OSError:
            continue
        if note:
            t = re.sub(r"[*_`]", "", t)  # **Crown** Mutual reads as one run
            for m in NOTE_PHRASE.finditer(t):
                runs.setdefault(m.group(0), []).append((str(rel), t.count("\n", 0, m.start()) + 1))
        else:
            ui.append(_flat(re.sub(r"<[^>]+>", " ", t)))
    out: dict[str, tuple[str, list[tuple[str, int]]]] = {}

    def at(run: str, p: str) -> list[tuple[str, int]]:  # the note line each copy of the window starts on
        toks = [(("and" if m.group() == "&" else m.group().lower()), m.start()) for m in re.finditer(r"[^\W\d_]+|&", run)]
        ws = p.split()
        i = next(i for i in range(len(toks)) if [w for w, _ in toks[i:i + len(ws)]] == ws)
        d = run.count("\n", 0, toks[i][1])
        return [(rel, ln + d) for rel, ln in runs[run]]

    for run in sorted(runs):
        got: list[str] = []
        for p in _windows(run):
            if any(f" {p} " in f" {q} " for q in got):
                continue  # inside a longer window of this run already reported
            if p in out:
                out[p][1].extend(x for x in at(run, p) if x not in out[p][1])
                got.append(p)
                continue
            if not _named(p):
                continue
            ws = p.split()
            cand = set.intersection(*(by_pair.get(pr, set()) for pr in zip(ws, ws[1:])))
            shown = list(itertools.islice((f for f in sorted(cand) if f" {p} " in frames[f]), 2))
            if len(shown) >= 2 and not any(f" {p} " in t for t in ui):
                out[p] = (shown[0], at(run, p))
                got.append(p)
    return out


def _forms(p: str) -> list[str]:
    w = p.split()
    return [p, f"{w[1]} {w[0]}"] if len(w) == 2 else [p]


# ---------------------------------------------------------------- names the recordings show beside a label
_TOK = r"[A-Z][A-Za-z'\-]*\.?"
_ROLE = r"(?:ordering|referring|attending|rendering|primary|billing|supervising)"
# a label that names a person by itself: the colon may be missing ("Guarantor Wolfram Ulbretstone", "4 INSURED'S NAME
# PELLIGUPP, ZBIGNIEW"); a CMS-1500 caption's "(Last Name, First Name, Middle Initial)" and box 17's DN/DK/DQ
# qualifier may follow it
_STRONG = (rf"(?:patient|insured|subscriber|guarantor|member|responsible\s+party)(?:'?s)?\s+name|guarantor|"
           rf"{_ROLE}(?:\s*/\s*{_ROLE})*\s+(?:provider|physician)(?:'?s)?(?:\s+name)?|attending")
_LABEL_RX = (rf"(?P<label>(?P<strong>{_STRONG})(?:\s*\([^)\n]*\))?(?:\s+(?-i:D[NKQ]))?\s*:?|"
             rf"(?:pt|patient|member|subscriber|guarantor|insured|name|"
             rf"(?:{_ROLE}\s*/?\s*)+(?:provider|physician))\s*:)")
_VALUE = (rf"(?:(?P<last>{_TOK}),[ \t]*(?P<given>{_TOK}(?:[ \t]+{_TOK}){{0,2}})"
          rf"|(?P<fl>{_TOK}(?:[ \t]+{_TOK}){{1,3}}))")
LABEL_NAME = re.compile(rf"(?<![A-Za-z])(?i:{_LABEL_RX})[ \t]*{_VALUE}")
LABEL_ONLY = re.compile(rf"(?<![A-Za-z])(?i:{_LABEL_RX})[ \t]*$")  # the value is on the next line
VALUE_LINE = re.compile(rf"^[ \t]*{_VALUE}")
# an EHR banner: the patient's name right before DOB/MRN ("Chart Review - Jane Doe  DOB 01/01/1970")
BEFORE_DOB = re.compile(rf"(?:^|(?<=\s\s)|(?<=\s[-|:]\s))(?P<fl>{_TOK}(?:[ \t]{_TOK}){{1,3}})(?:,?\s+)(?=(?i:dob|d\.o\.b\.|mrn)\b)")
# words of screens and forms: a label without a colon, or a banner, never takes them for a name
_UI = set("""account accounts add address admit admitted all attending authorization banner billing cancel chart claim
claims code codes coding contact coverage dashboard date demographics details discharge edit encounter enter export
filter form group header history home info information insurance insured list member name note notes number
other overview page panel patient patients pending physician plan policy primary print profile provider queue record
records referring relationship rendering report required results review save search secondary section select self
signature sort spouse status submit summary total type unknown view visit worklist assigned users user role roles
the a an and or of for to in on with by from is are was this that these indicates""".split())
_STOP = {"dob", "mrn", "ssn", "sex", "age", "phone", "email", "address", "id", "acct", "account", "member", "gender",
         "dos", "date", "ins", "insurance", "plan", "room", "bed", "status", "npi", "fax", "tel"}
_TITLES = {"dr", "mr", "mrs", "ms", "miss", "prof"}
# field labels no person is named: a name holding one ("Doe, Phone" read off one table line) keeps its full form,
# but the label word alone is never a name word or a listed term (else "Phone" becomes a surrogate name)
FIELD_LABELS = _STOP | {"name", "names", "phones", "mobile", "cell", "fax", "email", "address", "city", "state", "zip",
                        "dob", "date", "dates", "status", "type", "number", "notes", "comments"}
_ID_LIKE = re.compile(r"[A-Za-z0-9]*\d[A-Za-z0-9]*")


def label_term(term: str) -> bool:
    """term is one interface label word (Phone, Fax, Date): never a person's name on its own."""
    toks = re.findall(r"[A-Za-z0-9']+", term.strip())
    return len(toks) == 1 and toks[0].lower() in (FIELD_LABELS | _UI)


def weak_term(term: str, everyday_ok: bool = False) -> bool:
    """term is too weak to list on its own in the personal-data file: shorter than 4 characters unless an ID-like token
    (digits, or letters and digits), or one word that is an interface label, or (everyday_ok False) one everyday
    dictionary word. Such a term matched inside ordinary text and blocked commits (a common word and a 3-letter
    fragment); a multi-word term holding the word ("Ann Baker", "Phone Health Partners") is never weak."""
    from deid_scan import known  # noqa: PLC0415 - deid_scan imports nothing from here; lazy keeps it that way
    t = term.strip()
    if len(t) < 4:
        return not _ID_LIKE.fullmatch(t)
    toks = re.findall(r"[A-Za-z0-9']+", t)
    if len(toks) != 1 or not toks[0].isalpha():
        return False
    w = toks[0].lower()
    return w in FIELD_LABELS or w in _UI or (not everyday_ok and known(w))
_CRED = {"md", "do", "np", "pa", "rn", "dds", "phd", "jr", "sr", "ii", "iii", "iv", "facp", "mph", "dnp", "pac"}


# common English nicknames: given name -> nicknames (about 150 pairs)
_NICK_SRC = """abigail:abby,gail alexander:alex,al,xander alexandra:alex,sandra,lexi alfred:al,alf,fred andrew:andy,drew
anthony:tony antoinette:toni,netta barbara:barb,babs benjamin:ben,benny,benji bernard:bernie bradley:brad
catherine:cathy,cat,kate,katie charles:charlie,chuck,chaz christina:chris,tina christine:chris,tina
christopher:chris,kit cynthia:cindy daniel:dan,danny david:dave,davy deborah:deb,debbie donald:don,donnie
dorothy:dot,dottie douglas:doug edward:ed,eddie,ted,ned eleanor:ellie,nell,nora elizabeth:liz,beth,betty,eliza,lisa,
libby,betsy,liza emily:em,emmy eugene:gene florence:flo frances:fran,frannie francis:frank,fran frederick:fred,
freddie gabriel:gabe gerald:gerry,jerry gregory:greg harold:hal,harry henry:hank,harry herbert:herb,bert
isabella:bella,izzy jacob:jake james:jim,jimmy,jamie jennifer:jen,jenny jessica:jess,jessie joan:joanie
johanna:jo jonathan:jon john:jack,johnny joseph:joe,joey joshua:josh judith:judy katherine:kathy,kate,katie,
kat kathleen:kathy,kate kenneth:ken,kenny lawrence:larry leonard:len,lenny leopold:leo louis:lou margaret:maggie,
meg,peggy,marge,margie,greta,daisy martha:marty,mattie matthew:matt melissa:mel,missy michael:mike,mikey,mick
mitchell:mitch nathaniel:nate,nat,nathan nicholas:nick,nicky,nico pamela:pam patricia:pat,patty,tricia,trish
patrick:pat,paddy peter:pete philip:phil rebecca:becky,becca richard:rick,dick,rich,ricky robert:bob,rob,bobby,
robbie,bert ronald:ron,ronnie rosalind:roz,rosa samantha:sam,sammy samuel:sam,sammy sandra:sandy sarah:sally
stephen:steve steven:steve susan:sue,susie suzanne:sue,suzy theodore:ted,teddy,theo thomas:tom,tommy
timothy:tim,timmy victoria:vicky,tori vincent:vince,vinny virginia:ginny,ginger walter:walt,wally
william:bill,will,billy,willy,liam winifred:winnie zachary:zach,zack"""
NICKS: dict[str, set[str]] = {}
for _pair in _NICK_SRC.split():
    _g, _, _ns = _pair.partition(":")
    for _n in filter(None, _ns.split(",")):
        NICKS.setdefault(_g, set()).add(_n)
        NICKS.setdefault(_n, set()).add(_g)  # a recorded nickname also matches the full name
PREF = re.compile(r"(?i:\b(?:preferred(?:\s+name)?|nickname|goes\s+by|known\s+as|aka)\s*:)[ \t]*([A-Z][A-Za-z'\-]+)")
# an EHR patient banner: "LAST, FIRST M" in capitals, alone on a line or between wide gaps
BANNER = re.compile(r"(?:^|(?<=\s\s))([A-Z][A-Z'\-]+), ([A-Z][A-Z'\-]+)(?: ([A-Z])\.?)?(?=\s\s|\s*$)", re.M)


def _words(s: str) -> list[str]:
    return re.findall(r"[^\W\d_]+", s.lower())


def harvest_names(text: str) -> list[tuple[str, list[str], list[str]]]:
    """[(surname, [given names])] for each person name the text shows right after a label ("Patient: Last, First",
    "Patient Name First Last", "Pt:", "Member:", "Subscriber:", "Guarantor:", "Ordering/Referring Provider:"), 2-4
    capitalised words; titles and credentials dropped; stops at the next field label. A bare "Name:" counts only in
    the "Last, First" form, which UI phrases ("Name: Request Form") never take."""
    out: list[tuple[str, list[str], list[str]]] = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        for m in BANNER.finditer(line):
            last, first = m.group(1).lower(), m.group(2).lower()
            if last not in _STOP and first not in _STOP:
                out.append((last, [first] + ([m.group(3).lower()] if m.group(3) else []), []))
        found = list(LABEL_NAME.finditer(line)) + [m for m in BEFORE_DOB.finditer(line)]
        nxt = None
        if i + 1 < len(lines) and (above := LABEL_ONLY.search(line)) and (nxt := VALUE_LINE.match(lines[i + 1])):
            found.append(nxt)
        for m in found:
            gd = m.groupdict()
            # the value on the next line takes its label from this line ("Name:\nQuellmont Healthcare")
            label = ((above.group("label") if m is nxt else gd.get("label")) or "").lower()
            # no colon, a banner, or the value on the next line: screen words are never a name
            weak = "label" not in gd or ":" not in label or m is nxt
            if weak and any(w in _UI for w in _words(gd.get("last") or gd.get("fl") or "") +
                            _words(gd.get("given") or "")):
                continue
            generic = label.rstrip(": \t") == "name"
            if gd.get("last"):
                last, given = _words(gd["last"]), _words(gd["given"])
                toks = None
            elif generic:
                continue
            else:
                toks, last, given = _words(gd["fl"]), [], []
            if toks is not None:
                toks = [t for t in toks if t not in _TITLES]
                if any(t in _STOP for t in toks):
                    toks = toks[:min(i for i, t in enumerate(toks) if t in _STOP)]
                while toks and toks[-1] in _CRED:
                    toks.pop()
                if not 2 <= len(toks) <= 4:
                    continue
                last, given = [toks[-1]], toks[:-1]
            else:
                if any(t in _STOP for t in given):
                    given = given[:min(i for i, t in enumerate(given) if t in _STOP)]
                while given and given[-1] in _CRED:
                    given.pop()
                given = [g for g in given if g not in _TITLES]
            if len(last) != 1 or len(last[0]) < 2 or not given or len(given) > 3:
                continue
            out.append((last[0], given, []))
    prefs = [m.group(1).lower() for m in PREF.finditer(text)]
    if out and prefs:  # the frame's preferred name belongs to its first named person
        out[0] = (out[0][0], out[0][1], prefs)
    seen, uniq = set(), []
    for last, given, nicks in out:
        if (last, tuple(given)) not in seen:
            seen.add((last, tuple(given)))
            uniq.append((last, given, nicks))
    return uniq


# ---------------------------------------------------------------- organisations and unlabelled people
ORG_WORDS = set("""hospital hospitals clinic clinics health healthcare medical center centre centers care
pharmacy pharmacies laboratory laboratories lab labs imaging supply supplies mobility rehab rehabilitation associates
group inc llc ltd corp corporation foundation university institute hospice practice partners physicians diagnostics
""".split())
_LEGAL = {"inc", "llc", "ltd", "corp", "corporation", "co", "pc", "pllc", "lp", "llp"}
_CONNECT = {"of", "for", "and", "the", "at", "de", "la"}
# organisation words that are also adjectives: "Medical Necessity", "Care Plan" are no organisation
_ADJ = {"health", "healthcare", "medical", "care", "mobility", "imaging", "rehab", "rehabilitation", "diagnostics"}
# words that make no organisation (or person) distinctive: screen words, service and specialty words, places in general
_GENERIC = _UI | _STOP | _TITLES | _CRED | ORG_WORDS | _LEGAL | _CONNECT | set(_MONTHS) | set("""primary urgent home
family general community regional memorial national united american county city state public private behavioral mental
physical occupational speech therapy therapies services service department dept unit units team management solutions
system systems network durable equipment specialty pediatric pediatrics children womens surgical surgery orthopedic
orthopedics cardiology oncology radiology diagnostic outpatient inpatient emergency ambulatory acute senior medicare
medicaid benefits benefit prior auth authorization referral referrals request requests order orders new open closed
today north south east west central main saint our your my message messages document documents help resource
resources action command notification notifications inbox task tasks work data reports wound skin self respite
critical intensive palliative transitional managed continuing long term day child dental vision eye foot after post
pre prenatal maternity newborn comfort personal residential maintenance gaps coordination history results summary
supplier vendor payer payers network contacts directory portal login sign center monday tuesday wednesday thursday
friday saturday sunday medicine internal sleep pain vascular spine heart cancer kidney renal lung pulmonary neurology
dermatology urology psychiatry podiatry wellness sports infusion dialysis january february march april june july august september october november december
desk intake peer manager specialist reviewer method time coordinator admin administrator clerk technician scheduler
assistant supervisor analyst agent representative officer director staff nurse triage billing shift queue office
oxygen diabetic respiratory ostomy insulin glucose enteral nutrition monitor monitors pump pumps continuous supply
supplies catheter catheters incontinence nebulizer wheelchair wheelchairs cpap bipap orthotic orthotics prosthetic
prosthetics compression stockings testing strips""".split())
# everyday words: a person's name holds at least one word that is not one of these ("Front Case" is no name)
_COMMON = set("""front back case received sent due delivery shipping new old next last first final current active
inactive default custom manual auto total daily weekly monthly annual recent routine standard special other external
online paper electronic written verbal printed scanned faxed signed unsigned verified approved denied submitted created
updated modified completed cancelled scheduled unassigned reason source priority level stage step category description
comment comments quality clinical financial customer client night evening morning call mail""".split())
_CAP = re.compile(r"[A-Za-z][A-Za-z'.\-]*|&")
_PERSON_CTX = {"dr", "doctor", "provider", "physician", "prescriber", "clinician", "nurse", "attending", "ordering",
               "referring", "rendering", "pcp", "staff", "user", "assigned", "signed", "by", "contact", "caregiver",
               "therapist", "author", "reviewer", "patient", "pt", "attn", "cc", "rep", "coordinator", "manager",
               "mr", "mrs", "ms"}
CTX_LF = re.compile(r"(?<![A-Za-z])([A-Z][A-Za-z'\-]+),[ \t]*([A-Z][A-Za-z'\-]+)(?:[ \t]+([A-Z])\.?)?(?![A-Za-z])")
CTX_FL = re.compile(r"(?<![A-Za-z])([A-Z][a-z'\-]+)(?:[ \t]+([A-Z])\.)?[ \t]+([A-Z][A-Za-z'\-]+)(?![A-Za-z])")


def _distinct(w: str) -> bool:  # a specialty (-ology, -iatry) is generic too
    return len(w) >= 3 and w.isalpha() and w not in _GENERIC and not w.endswith(("ology", "iatry", "iatrics"))


def harvest_orgs(text: str) -> list[list[str]]:
    """[words] of each organisation name a text shows: a run of capitalised words (with of/and/&/the inside) that ends
    in an organisation word (and maybe a legal suffix) or starts "<organisation word> of", holding at least one word
    that is not a screen or generic word. A screen word (Patient, Review, Status) ends the run."""
    out: list[list[str]] = []
    for line in text.splitlines():
        toks = [(m.group().rstrip(".").lower(), m.group()[:1].isupper(), m.start(), m.end()) for m in _CAP.finditer(line)]

        def tok(i: int) -> bool:  # may be a word of an organisation name
            w = toks[i][0]
            return (toks[i][1] or w in _CONNECT or w == "&") and w not in _STOP and \
                (w not in _UI or w in ORG_WORDS or w in _CONNECT)

        def gap(i: int) -> bool:  # nothing but a space between word i-1 and word i (a comma before a legal suffix)
            g = line[toks[i - 1][3]:toks[i][2]].strip()
            return g == "" or (g == "," and toks[i][0] in _LEGAL)

        def joins(i: int) -> bool:
            return i < len(toks) and tok(i) and gap(i)
        for j, (w, cap, _, _) in enumerate(toks):
            if not cap or w not in ORG_WORDS or not tok(j):
                continue
            if joins(j + 1) and toks[j + 1][0] in ORG_WORDS - _LEGAL:
                continue  # not the last organisation word of its cluster
            if w in _ADJ and j + 1 < len(toks) and toks[j + 1][1] and line[toks[j][3]:toks[j + 1][2]] == " " and \
                    toks[j + 1][0] not in _LEGAL | {"plan", "plans", "system", "network", "partners", "services"}:
                continue  # an adjective of the next word (Medical Necessity, Health History)
            c0 = j
            while c0 > 0 and gap(c0) and toks[c0 - 1][0] in ORG_WORDS:
                c0 -= 1
            if c0 > 0 and gap(c0) and toks[c0 - 1][0] in ("of", "for"):
                continue  # the object of "of"/"for" (Goals of Care, Certificate of Medical ...)
            a = j
            while a > 0 and gap(a) and tok(a - 1):
                a -= 1
            b = j
            while joins(b + 1) and toks[b + 1][0] in _LEGAL:
                b += 1
            if b == j and joins(j + 1) and toks[j + 1][0] in ("of", "for"):  # University of Eastvale
                while joins(b + 1) and (toks[b + 1][1] or toks[b + 1][0] in _CONNECT):
                    b += 1
            words = [t[0] for t in toks[a:b + 1] if t[0] != "&"]
            while words and words[0] in _CONNECT:
                words.pop(0)
            while words and words[-1] in _CONNECT:
                words.pop()
            if len(words) >= 2 and any(_distinct(x) for x in words) and words not in out:
                out.append(words)
    return out


def org_forms(words: list[str]) -> list[list[str]]:
    """The full name, the name without a legal suffix, and its distinctive core with any organisation word."""
    forms = [words]
    bare = list(words)
    while len(bare) > 2 and bare[-1] in _LEGAL:
        bare.pop()
    forms.append(bare)
    idx = [i for i, w in enumerate(words) if _distinct(w)]
    core = words[idx[0]:idx[-1] + 1]
    if len(core) >= 2:
        forms.append(core)
    forms += [core + [o] for o in sorted(ORG_WORDS - _LEGAL)]
    out = []
    for f in forms:
        if f not in out:
            out.append(f)
    return out


DOB_LABEL = re.compile(r"(?i)\b(?:dob|d\.o\.b\.|date of birth|birth ?date)\b")


def dob_near(text: str, last: str) -> bool:
    """A birth-date label on the line of the name or a neighbouring one: the name is a patient's."""
    lines = text.splitlines()
    return any(re.search(rf"(?i)\b{re.escape(last)}\b", ln) and
               any(DOB_LABEL.search(x) for x in lines[max(0, i - 1):i + 2]) for i, ln in enumerate(lines))


def harvest_context_names(text: str) -> list[tuple[str, list[str], list[str]]]:
    """[(surname, [given names], [])] for person names shown without a field label: "Last, First" on a line holding a
    person word (Dr, provider, nurse, signed, by, assigned, ...), and "First Last" right after a person word or right
    before a credential (MD, RN, NP, ...). Screen, role, generic and organisation words are never part of a name,
    and a name is not made of everyday words alone (_COMMON)."""
    out = []
    for line in text.splitlines():
        words = _words(line)
        if not set(words) & (_PERSON_CTX | _CRED):
            continue
        cands = []
        if set(words) & _PERSON_CTX:
            cands += [(m.group(1), [m.group(2)] + ([m.group(3)] if m.group(3) else [])) for m in CTX_LF.finditer(line)]
        for m in CTX_FL.finditer(line):
            before = _words(line[:m.start()])[-1:]
            after = _words(line[m.end():])[:1]
            if (before and before[0] in _PERSON_CTX) or (after and after[0] in _CRED):
                cands.append((m.group(3), [m.group(1)] + ([m.group(2)] if m.group(2) else [])))
        for last, given in cands:
            last, given = last.lower(), [g.lower() for g in given]
            if all(_distinct(x) for x in [last, given[0]]) and not {last, given[0]} <= _COMMON and \
                    (last, given) not in [(a, b) for a, b, _ in out]:
                out.append((last, given, []))
    return out


def first_names(given: list[str], nicks: list[str]) -> list[str]:
    """The recorded first name, its recorded preferred names, and their common nicknames / full forms."""
    out = [given[0]] + [n for n in nicks if n != given[0]]
    for n in list(out):
        out += sorted(NICKS.get(n, set()) - set(out))
    return out


def name_forms(last: str, given: list[str], nicks: list[str] | None = None) -> list[list[str]]:
    """The word sequences a copied name may take: both orders, with and without middle names, any first name from
    first_names(), and (surname of 6+ letters) initials: "J. Last", "J.Q. Last", "JQ Last", "Last, J."."""
    first, mids = given[0], [g[0] for g in given[1:]]
    forms = [given + [last], [last] + given]
    for fn in first_names(given, nicks or []):
        forms += [[fn, last], [last, fn]]
    if len(last) >= 6:
        forms += [[first[0], last], [last, first[0]], ["pt", last], ["patient", last]]  # a note's "Pt Last"
        if mids:
            forms += [[first[0], *mids, last], [first[0] + "".join(mids), last], [last, first[0], *mids]]
    out = []
    for f in forms:
        if f not in out:
            out.append(f)
    return out


class NameMatcher:
    """Word-sequence search, case-insensitive, whole words; a word of 6+ letters may differ by one edit. Candidate
    words for a token come from a one-deletion index (symmetric delete), so a lookup costs the token's length, not the
    number of recorded names."""

    def __init__(self):
        self.forms: list[tuple[int, list[str]]] = []
        self._refs: dict[str, list[tuple[int, int]]] = {}  # word -> [(form, word index)]
        self._dels: dict[str, set[str]] = {}  # a 6+ letter word and each of its one-deletion variants -> words
        self._memo: dict[str, dict[int, dict[int, bool]]] = {}
        self._single: set[int] = set()  # one-word forms

    @staticmethod
    def _keys(w: str) -> set[str]:
        return {w} | {w[:i] + w[i + 1:] for i in range(len(w))}

    def add(self, label: int, words: list[str]) -> None:
        for wi, w in enumerate(words):
            if w not in self._refs and len(w) >= 6:
                for k in self._keys(w):
                    self._dels.setdefault(k, set()).add(w)
            self._refs.setdefault(w, []).append((len(self.forms), wi))
        if len(words) == 1:
            self._single.add(len(self.forms))
        self.forms.append((label, words))
        self._memo.clear()

    def _near(self, tok: str) -> dict[int, dict[int, bool]]:
        """{word index: {form: fuzzy}} of the recorded words this token matches."""
        got = self._memo.get(tok)
        if got is None:
            if len(self._memo) > 500_000:
                self._memo.clear()
            cands = {tok} if tok in self._refs else set()
            if len(tok) >= 6:
                for k in self._keys(tok):
                    cands |= self._dels.get(k, set())
            got = {}
            for w in cands:
                if tok == w or (len(w) >= 6 and osa(tok, w, 1) <= 1):
                    for fi, wi in self._refs[w]:
                        got.setdefault(wi, {}).setdefault(fi, tok != w)
            self._memo[tok] = got
        return got

    def find(self, text: str) -> list[tuple[int, int, int, bool]]:
        if not self.forms:
            return []
        toks = list(re.finditer(r"[^\W\d_]+", text))
        near = [self._near(t.group().lower()) for t in toks]
        n, out = len(toks), []

        def at(k: int, j: int) -> dict[int, bool]:
            return near[k].get(j, {}) if k < n else {}

        for i in range(n):
            s0 = near[i].get(0)
            if not s0:
                continue
            # a form's second word sits on the next token or, past a middle initial, the one after; checking from the
            # smaller side keeps a common first word ("patient", a shared given name) from costing every form
            nxt = at(i + 1, 1)
            if i + 1 < n and len(toks[i + 1].group()) == 1:
                nxt = {**at(i + 2, 1), **nxt}
            starts = s0 if len(s0) <= len(nxt) + len(self._single) else \
                [fi for fi in (*nxt, *self._single) if fi in s0]
            for fi in starts:
                fz = s0[fi]
                label, words = self.forms[fi]
                fuzzy, k = [fz], i
                for j in range(1, len(words)):
                    k += 1
                    hit = at(k, j).get(fi)
                    if hit is None and k + 1 < n and len(toks[k].group()) == 1:  # a middle initial
                        k += 1
                        hit = at(k, j).get(fi)
                    if hit is None:
                        break
                    fuzzy.append(hit)
                else:
                    out.append((label, toks[i].start(), toks[k].end(), any(fuzzy)))
        return out


# ---------------------------------------------------------------- the terms deid_scan's Scanner matches
def _variants(s: str) -> list[str]:
    """s, and s as a file name spells it (_ for spaces or dashes, the extension off), all the same length so spans
    line up for masking."""
    sp = s.replace("_", " ")
    dated = re.sub(r"(?<!\d)(\d{1,4}) (\d{1,2}) (\d{2,4})(?!\d)", r"\1/\2/\3", sp)  # chart_04_22_1967.md
    vs = [s, sp, s.replace("_", "-"), dated]
    return vs + [re.sub(r"\.[A-Za-z0-9]{1,5}$", lambda m: " " * len(m.group()), v) for v in vs]


class CarryTerms:
    """deid_scan.Terms' interface (find, hits, text_hits, mask), matching recorded values instead of listed terms.
    Each "term number" is an index into self.labels ("<kind> also in recording <frame>")."""

    def __init__(self, index: dict[str, str], skip: set[str], names: NameMatcher,
                 frames_of: dict[str, set[str]] | None = None):
        self.index, self.skip, self.names = index, skip, names
        self.frames_of = frames_of or {}  # address and ZIP keys -> every frame that shows them
        self.split: dict[str, list[tuple[int, set[str], str]]] = {}  # surname -> [(term, first names, initial)]
        self.labels: list[str] = []
        self._lid: dict[str, int] = {}
        # recorded IDs (7+ characters) that the shipped side may carry with any separators: ID_RUN pieces joined
        self.flex = {k for k in index if k.startswith("n:") and len(k) >= 9}

    def label(self, s: str) -> int:
        if s not in self._lid:
            self._lid[s] = len(self.labels)
            self.labels.append(s)
        return self._lid[s]

    def __len__(self) -> int:
        return len(self.index) + len(self.names.forms)

    def _line(self, text: str):
        """(matches other than bare ZIPs, recorded bare ZIP keys, frames of the recorded street addresses on the line).
        Matches found only in the decoded line (entities, %xx) carry start -1: they cannot be masked in place."""
        out, zips, addr = [], [], set()
        dec = decoded(text)
        for t, off in ((text, 0),) + (((dec, -1),) if dec != text else ()):
            seen = set()
            for kind, key, a, b in spans(t):
                seen.add(key)
                if key not in self.index or key in self.skip:
                    continue
                if kind == "zip5":
                    zips.append(key)
                    continue
                if key.startswith("a:"):
                    addr |= self.frames_of.get(key, set())
                out.append((self.label(f"{kind} also in recording {self.index[key]}"), a if off == 0 else -1, b, False))
            if self.flex and re.search(r"\d", t):
                ver = versions(t)
                for m in ID_RUN.finditer(t):
                    if any(va <= m.start() and m.end() <= vb for va, vb in ver):
                        continue
                    pieces = ID_PIECE.findall(m.group())
                    for i in range(len(pieces)):
                        k = "n:"
                        for p in pieces[i:i + 6]:
                            k += p.upper()
                            if k in self.flex and k not in seen and k not in self.skip:
                                seen.add(k)
                                out.append((self.label(f"id also in recording {self.index[k]}"),
                                            m.start() if off == 0 else -1, m.end(), False))
            out += [(lid, a if off == 0 else -1, b, fz) for lid, a, b, fz in self.names.find(t)]
        return out, zips, addr

    def _zip(self, key: str, addr: set[str]) -> int | None:
        """A bare ZIP is RED only beside a recorded street address from a frame that also shows this ZIP: a ZIP
        alone, or another patient's, never makes an address match."""
        shared = addr & self.frames_of.get(key, set())
        return self.label(f"zip also in recording {min(shared)}") if shared else None

    def scan(self, text: str, csv: bool = False):
        """(line number, {term: fuzzy}, [recorded bare ZIP keys with no matching recorded address within one line])
        for text as written and as norm_views() rewrites it."""
        got: dict[int, tuple[dict, list]] = {}
        for v in (text, *norm_views(text, csv)):
            for n, h, lone in self._scan(v):
                g = got.setdefault(n, ({}, []))
                _merge(g[0], h)
                g[1].extend(z for z in lone if z not in g[1])
        for n in sorted(got):
            yield n, dict(sorted(got[n][0].items())), got[n][1]

    def _scan(self, text: str):
        rows = [self._line(t) if t else ([], [], set()) for t in text.splitlines()]
        for i, (hits, zips, _) in enumerate(rows):
            near = set().union(*(rows[j][2] for j in range(max(0, i - 1), min(len(rows), i + 2))))
            got: dict[int, bool] = {}
            for tl, _, _, fz in hits:
                got[tl] = got.get(tl, True) and fz
            lone = []
            for z in zips:
                lid = self._zip(z, near)
                if lid is None:
                    lone.append(z)
                else:
                    got.setdefault(lid, False)
            if got or lone:
                yield i + 1, got, lone

    def text_hits(self, text: str, csv: bool = False):
        for n, h, _ in self.scan(text, csv):
            if h:
                yield n, h

    def split_hits(self, text: str, is_json: bool) -> list[tuple[int, int]]:
        """[(line, term)]: a recorded surname of 6+ letters with its first name (or a nickname) within 3 lines, or,
        in a JSON document, with its first name or initial as another value of the same object."""
        if not self.split:
            return []
        toks = [set(_words(ln)) for ln in text.splitlines()]
        out = set()
        for i, t in enumerate(toks):
            for sn in t & self.split.keys():
                for lid, firsts, _ in self.split[sn]:
                    if any(toks[j] & firsts for j in range(max(0, i - 3), min(len(toks), i + 4))):
                        out.add((i + 1, lid))
        if is_json and any(t & self.split.keys() for t in toks):
            try:
                doc = json.loads(text)
            except ValueError:
                doc = None
            stack = [doc]
            while stack:
                x = stack.pop()
                if isinstance(x, list):
                    stack += x
                elif isinstance(x, dict):
                    stack += [v for v in x.values() if isinstance(v, (dict, list))]
                    vals = [set(_words(v)) for v in x.values() if isinstance(v, str)]
                    words = set().union(*vals) if vals else set()
                    for sn in words & self.split.keys():
                        for lid, firsts, ini in self.split[sn]:
                            if words & firsts or any(v == {ini} for v in vals):
                                n = next(i for i, t in enumerate(toks) if sn in t)
                                out.add((n + 1, lid))
        return sorted(out)

    def find(self, text: str) -> list[tuple[int, int, int, bool]]:
        """Matches in one line (a path), also in its file-name spellings and as norm_views() rewrites it; a match
        found only in a rewrite carries start -1 (masked as a whole path part)."""
        out = []
        for v in _variants(text):
            hits, zips, addr = self._line(v)
            out += hits
            for kind, k, a, b in spans(v):
                if kind == "zip5" and k in zips and (lid := self._zip(k, addr)) is not None:
                    out.append((lid, a, b, False))
        got = {tl for tl, _, _, _ in out}
        for v in norm_views(text):
            out += [(tl, -1, b, fz) for tl, _, b, fz in self.find_plain(v) if tl not in got]
        return out

    def find_plain(self, text: str) -> list[tuple[int, int, int, bool]]:
        out = []
        for v in _variants(text):
            out += self._line(v)[0]
        return out

    def hits(self, text: str) -> dict[int, bool]:
        got: dict[int, bool] = {}
        for tl, _, _, fz in self.find(text):
            got[tl] = got.get(tl, True) and fz
        return dict(sorted(got.items()))

    def mask(self, s: str) -> str:
        found = self.find(s)
        if any(a < 0 for _, a, _, _ in found):  # matched only once decoded: mask the whole last path part
            head, sep, _ = s.rpartition("/")
            return f"{head}{sep}***"
        spans_ = sorted((a, b) for _, a, b, _ in found)
        out, pos = [], 0
        for a, b in spans_:
            if a >= pos:
                out += [s[pos:a], "***"]
            pos = max(pos, b)
        return "".join(out) + s[pos:]


class CarryScanner(Scanner):
    """deid_scan's Scanner (text, file paths, images, PDFs, history blobs), with names split across fields, images
    read at 1x and at 2x with autocontrast, and surrogate WARNs on current files."""

    def __init__(self, root: Path, terms: CarryTerms, key: bytes, skip_paths: set[str]):
        super().__init__(root, terms, key)
        self.cache_file = root / "clone" / ".cache" / "carry_over_ocr_clean.json"  # not deid_scan's: other terms
        try:
            c = json.loads(self.cache_file.read_text())
            self.clean = set(c["clean"]) if c.get("key") == self.cache_key else set()
        except (OSError, ValueError, KeyError, TypeError):
            self.clean = set()
        self._clean0 = set(self.clean)
        self.skip_paths, self.warn_on, self.warns = skip_paths, False, []

    def path(self, where: str, rel: str, tag: str = "file path") -> None:
        for tl, fz in self.t.hits(rel).items():
            self.hits.append(f"{self.t.mask(where)}: personal-data term #{tl} ({tag}){' (fuzzy)' if fz else ''}")

    def content(self, where: str, name: str, data: bytes, *args, **kw) -> None:
        if name in self.skip_paths:  # the terms file, in history too
            return
        if Path(name).suffix.lower() in IMAGE_EXT:
            return self._image(where, name, data)
        super().content(where, name, data, *args, **kw)

    def _image(self, where: str, name: str, data: bytes) -> None:
        """OCR at 1x and at 2x upscaled with autocontrast, text unioned: small (9-12 px) and grey-on-grey text."""
        digest = hashlib.sha256(data).hexdigest()
        if digest in self.clean:
            self.n_images += 1
            return
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / ("img" + Path(name).suffix.lower())
            src.write_bytes(data)
            try:
                from PIL import Image, ImageOps
                text = ocr_lines(src)
                g = ImageOps.autocontrast(Image.open(src).convert("L"))
                g = g.resize((g.width * 2, g.height * 2), Image.LANCZOS)
                g.save(Path(td) / "x2.png")
                text += "\n" + ocr_lines(Path(td) / "x2.png")
            except Exception as e:  # noqa: BLE001 — an unreadable image is not proven clean
                if isinstance(e, RuntimeError) and str(e).startswith("no OCR"):
                    self.no_ocr.append(self.t.mask(where))
                else:
                    self.hits.append(f"{self.t.mask(where)}: image could not be OCR'd ({type(e).__name__})")
                return
        self.n_images += 1
        before = len(self.hits)
        self._whole(where, text, "image text")
        for _, lid in self.t.split_hits(text, False):
            self.hits.append(f"{self.t.mask(where)}: personal-data term #{lid} (image text)")
        if len(self.hits) == before:
            self.clean.add(digest)

    def text(self, where: str, text: str) -> None:
        w = self.t.mask(where)
        # the plugin's own lines (template, replay tools) hold nothing recorded, as in deid_scan: the tools' default
        # clock can equal a date the recordings show, and must not refuse the scaffold commit. Names
        # split across fields read the whole text: a blanked "{" would hide that it is JSON.
        whole, text = text, without_plugin_lines(text)
        seen = set()
        for n, h, lone in self.t.scan(text, where.lower().endswith((".csv", ".tsv"))):
            self.hits += [f"{w}:{n}: personal-data term #{tl}{' (fuzzy)' if fz else ''}" for tl, fz in h.items()]
            seen |= {(n, tl) for tl in h}
            if self.warn_on and lone:
                self.warns.append(f"{w}:{n}: ZIP also in recording, but no recorded street address within one line")
        if (v := b64_view(text)) is not None:
            for n, h in self.t.text_hits(v):
                self.hits += [f"{w}:{n}: personal-data term #{tl}{' (fuzzy)' if fz else ''} (base64)"
                              for tl, fz in h.items() if (n, tl) not in seen]
                seen |= {(n, tl) for tl in h}
        for n, lid in self.t.split_hits(whole, where.endswith((".json", ".jsonl")) or whole.lstrip()[:1] in "{["):
            if (n, lid) not in seen:
                self.hits.append(f"{w}:{n}: personal-data term #{lid}")
        if self.warn_on:
            self.warns += surrogate_warns(w, text, phones=not _data_file(Path(where)))


def surrogate_warns(where: str, text: str, phones: bool = True) -> list[str]:
    """phones=False: seed data, where fictional_phone_problems makes a non-fictional phone RED instead."""
    warns = []
    for n, line in enumerate(text.splitlines(), 1):
        if not re.search(r"\d|@", line):
            continue
        for kind, k in extract(line):
            if kind == "phone" and phones and not fictional(kind, k):
                warns.append(f"{where}:{n}: phone outside the fictional range 555-0100..555-0199")
            elif kind == "email":
                dom = k.rsplit("@", 1)[1]
                if not (re.search(r"(^|\.)example\.(com|org|net)$", dom)
                        or re.search(r"\.(test|example|invalid|localhost)$", dom)):
                    warns.append(f"{where}:{n}: email outside example.com/.org/.net")
        for m in SSN.finditer(line):
            if not (m.group(1)[0] == "9" or m.group(1) in ("000", "666")):
                warns.append(f"{where}:{n}: SSN not in a reserved surrogate range (9xx, 000, 666)")
    return warns


# ---------------------------------------------------------------- inputs
_PERSON_SHAPE = re.compile(rf"^\s*{_TOK},\s*{_TOK}|(?i:\b(?:{'|'.join(_TITLES)})\.?\s+[A-Z])|"
                           rf"(?i:,?\s+(?:{'|'.join(_CRED)})\.?\s*$)")


def load_allow(path: Path, rel: str) -> tuple[list[tuple[int, str, set[str]]], list[str]]:
    """([(line, value, keys)] of the entries that have a reason, [RED for the ones without])."""
    out, red = [], []
    for i, ln in enumerate(path.read_text().splitlines(), 1):
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        val, _, reason = s.partition("#")
        if not reason.strip():
            red.append(f"{rel}:{i}: entry has no \"# reason\": say why the value is public, or remove it")
            continue
        val = val.strip()
        if re.fullmatch(r"[nzdeap]:\S.*", val):  # already a normalised key
            out.append((i, val, {val}))
            continue
        keys = {k for _, k in extract(val)}
        if phrase(val):
            keys.add("p:" + phrase(val))
        out.append((i, val, keys))
    return out, red


def allow_problem(val: str, keys: set[str], people: set[str]) -> str | None:
    """Why an allow-list entry may not be allowed, whatever its reason: it holds a person's name (a recorded one, or
    shaped like one), a date, an email, a street address, a phone/fax/SSN-shaped number or a labelled ID."""
    kinds = {k for k, _ in extract(val)} if not re.fullmatch(r"[nzdeap]:\S.*", val) else set()
    ex = extract(val)
    if all(fictional(kind, k) for kind, k in ex if kind == "phone"):  # 555-01xx is fiction: allowed
        kinds.discard("phone")
    keys = keys - ({k for kind, k in ex if fictional(kind, k)} - {k for kind, k in ex if kind != "phone"})
    if any(k[:2] == "p:" and k[2:] in people for k in keys) or \
            (_PERSON_SHAPE.search(val) and not ORG_WORDS & set(_words(val))):
        return "a person's name"
    what = {"date": "a date", "email": "an email", "address": "a street address", "phone": "a phone or fax number",
            "ssn": "an SSN", "d:": "a date", "e:": "an email", "a:": "a street address"}
    for k in sorted(kinds) + [k[:2] for k in keys]:
        if k in what:
            return what[k]
    if any(k[:2] == "n:" and k[2:].isdigit() and (len(k) == 12 or (len(k) == 13 and k[2] == "1")) for k in keys):
        return "a phone or fax number"
    if LABELLED_ID.search(val):
        return "a labelled ID"
    if any(k[:2] == "p:" and f" {p} " in f" {k[2:]} " for k in keys for p in people):  # "<recorded name> Health"
        return "a person's name"
    return None



_IDWORD = {"no", "nr", "nbr", "num", "number", "ref"}
_STREET_ABBR = {"st", "ave", "rd", "blvd", "ln", "ct", "pl", "hwy", "pkwy", "ste", "apt", "fl", "po", "box", "street",
                "avenue", "road", "boulevard", "highway", "parkway", "suite"}
# organisation descriptors that are not surnames (a curated subset of _GENERIC: no month, weekday, compass, "long",
# "day", "child", "foot", "senior", "main", "saint" or interface word, any of which can be a surname)
_ORG_DESC = set("""primary urgent family general community regional memorial national united american county
behavioral mental physical occupational speech therapy therapies services service department dept unit units team
management solutions system systems network durable equipment specialty pediatric pediatrics children womens surgical
surgery orthopedic orthopedics cardiology oncology radiology diagnostic diagnostics outpatient inpatient emergency
ambulatory acute medicare medicaid benefits benefit plans payer payers medicine internal vascular spine cancer kidney
renal pulmonary neurology dermatology urology psychiatry podiatry wellness infusion dialysis respiratory oxygen
hospice palliative transitional maternity prenatal newborn dental vision ppo hmo epo""".split())
_NEVER_NAME = ORG_WORDS | _UNIT | _ORG_DESC | _STOP | _LEGAL | _TITLES | _STREET_ABBR
# never-name words that are also surnames ("Ann Street", "Amy Po", "Ann Group"): exempt only beside another
# never-name word with no separator between ("Health Plan", "PO Box", "Group Practice")
_SURNAME_RISK = set("""street road avenue boulevard highway parkway suite box po co care center centre county general
group payer plan date health team spine vision age member partners tel office unit miss national united room
service""".split())
_CRED_SURNAMES = {"do", "pa", "np", "rn", "md"}   # credentials that are also surnames: dropped only in capitals
_ROLE = {"policy", "patient", "physician", "ordering", "referring", "attending", "rendering", "pcp", "subscriber", "guarantor"}
_NEVER_NAME |= _ROLE
_ORGISH = ORG_WORDS | _UNIT | _ORG_DESC | _LEGAL | _STREET_ABBR | {"plan", "plans"}   # "Health Plan" pairs
# a field label before a colon: never a title or an interface word, which can be a surname ("Dr Page:", "Page: Ann")
_LABEL_WORDS = (_STOP | (_NEVER_NAME - _TITLES) | {"name", "provider", "contact"}) - (_SURNAME_RISK - {"plan", "member", "date"})
_US_STATES = set("""AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC
ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC PR""".split())


def _pd_name_words(ln: str) -> set[str]:
    """The words of a personal-data line that may name a person, for keep_terms: every word of the line, whatever its
    separators or order, except words that are never a person's name (_NEVER_NAME: organisation, unit, specialty,
    stop, legal and street words, titles; one that is also a surname, _SURNAME_RISK, only beside another such word
    with no separator between, so "Ann Street" and "Ann Group" stay names while "Health Plan" and "PO Box" do not), a credential written in capitals ("MD", "DO": "Anh Do" stays
    a name), a connector written in lower case ("de la"), an id word before a number ("Policy No 4471"), a state code
    beside its ZIP ("IL 62704"), and a field label before a colon made only of interface words ("Ordering
    Provider:"). Digit and email tokens are dropped, so a name beside a DOB, an email or an NPI still counts. A
    month, compass, street or interface word stays a possible surname ("June West", "Ann Lane", "Ann Page")."""
    import unicodedata
    ln = re.sub(r"[\u200b-\u200f\u2060\ufeff\u00ad]", "", unicodedata.normalize("NFKC", ln))
    caps = not re.search(r"[a-z]", ln)
    if re.search(r"(?i)\b(?:" + "|".join(sorted(_STREET_ABBR - {"po", "box", "suite", "ste", "apt", "fl"})) + r")\b\.?[\s,]", ln):
        ln = re.sub(r"\b([A-Z]{2})(\s+\d{5}(?:-\d{4})?)\b",
                    lambda m: m.group(2) if m.group(1) in _US_STATES else m.group(0), ln)   # a state, on an address
    elif not caps:   # or after a city and a comma ("Springfield, IL 62704"); "AMY MA 40213" keeps its surname
        ln = re.sub(r"(,\s+)([A-Z]{2})(\s+\d{5}(?:-\d{4})?)\b",
                    lambda m: m.group(1) + m.group(3) if m.group(2) in _US_STATES else m.group(0), ln)
    ln = re.sub(r"(^|[\s,;|])([A-Za-z][A-Za-z ]{0,40}):",
                lambda m: m.group(1) + " " if all(w in _LABEL_WORDS for w in phrase(m.group(2)).split()) else m.group(0),
                ln)
    segs = [g.split() for g in re.split(r"[,;|/()\[\]:<>\t\u2013\u2014]+|(?<=[A-Za-z])-(?=[A-Za-z]{3,})", ln)]
    def orgish(t: str) -> bool:   # an organisation, unit, legal or street word (never a title, stop or role word)
        return any(w in _ORGISH or w.endswith(_SPECIALTY) for w in phrase(t).split())
    out = set()
    for k, seg in enumerate(segs):
        for i, t in enumerate(seg):
            if re.search(r"[\d@]", t):
                continue
            nxt = seg[i + 1] if i + 1 < len(seg) else ""
            beside = [seg[j] for j in (i - 1, i + 1) if 0 <= j < len(seg) and not re.search(r"[\d@]", seg[j])]
            for w in phrase(t).split():
                if len(w) < 2 or w.endswith(_SPECIALTY):
                    continue
                if w in _NEVER_NAME and (w not in _SURNAME_RISK or any(orgish(b) for b in beside)):
                    continue
                # only right after a word and a comma ("Ann Lane, MD", "MD, DO"); never after an id, "(" or "/"
                # and only when EVERY occurrence of it on the line sits there ("Anh DO, Rose Long, DO" keeps "do")
                every = len(re.findall(r"(?i)(?<![A-Za-z])" + re.escape(t) + r"(?![A-Za-z])", ln))
                # after two words or another credential ("Ann Lane, MD", "MD, DO"; not "Anh,DO"), and not before a name
                # word in its own field ("Guardian, DO Anh")
                cred_re = r"(?i)(?:[A-Za-z]+\s+[A-Za-z]+\.?|\b(?:" + "|".join(sorted(_CRED)) + r")\.?)\s*,\s*"
                after = every > 0 and every == len(re.findall(cred_re + re.escape(t) + r"(?![A-Za-z])", ln))
                nw = set(phrase(nxt).split())
                if nxt and not re.search(r"[\d@]", nxt) and not nw <= (_NEVER_NAME | _CRED) \
                        and not any(x.endswith(_SPECIALTY) for x in nw):
                    after = False
                if w in _CRED and (w not in _CRED_SURNAMES or (t.isupper() and not caps and after)):
                    continue
                if w in _CONNECT and (t.islower() or len(w) > 2):
                    continue
                prev_named = i > 0 and not set(phrase(seg[i - 1]).split()) <= _NEVER_NAME   # "Ji No 40213"
                if w in _IDWORD and re.fullmatch(r"#?\d+\.?", nxt) and not prev_named:
                    continue
                out.add(w)
    return out


def keep_terms(root: Path, people=()) -> set[str]:
    """The keep list (config carry_over_allow, default clone/carry_over_allow.txt) as lower-case values, whitespace
    folded: the one route by which a recorded interface term (a label, an option, the app's own name) stays as shown.
    scrub.py, privacy_fix.py and brand_scan.py read it. An entry this check refuses (no `# reason`, or one holding a
    person's name, a date, an email, a street address, a phone or a labelled ID) keeps nothing, nor one holding any
    surrogate-map key of a kind outside KEEP_KINDS (an id, phone, zip, address, ... labelled or not). Persons: the
    personal-data file's terms, the drafted records' names (clone/private/pd_draft_records.json), the map's name and
    fullname keys with their words, and `people`."""
    try:
        cfg = json.loads((root / "clone" / "config.json").read_text())
    except (OSError, ValueError):
        cfg = {}
    rel = (cfg.get("carry_over_allow") if isinstance(cfg, dict) else None) or "clone/carry_over_allow.txt"
    if not (root / rel).is_file():
        return set()
    names = {phrase(x) for x in people}
    mapped = set()  # values never kept, held anywhere in an entry: personal-data file lines, non-organisation map keys
    pd = cfg.get("personal_data_file") if isinstance(cfg, dict) else None
    if pd and str(pd).lower() != "none" and (root / str(pd)).is_file():
        lines = [ln for ln in (root / str(pd)).read_text(errors="replace").splitlines()
                 if ln.strip() and not ln.lstrip().startswith("#")]
        names |= {phrase(ln) for ln in lines}
        # the words of a recorded name too, as for the map's names: "Dr. <surname>" or "<surname> Pediatrics"
        # (digit and email tokens dropped, so a name beside a DOB, an email or an NPI still counts; generic words
        # such as plan, family, for are not names, so a recorded label holding them stays keepable)
        names |= {w for ln in lines for w in _pd_name_words(ln)}
        mapped |= {" ".join(ln.lower().split()) for ln in lines}
    try:
        recs = json.loads((root / "clone" / "private" / "pd_draft_records.json").read_text())
        names |= {phrase(r["name"]) for r in recs if isinstance(r, dict) and isinstance(r.get("name"), str)}
    except (OSError, ValueError, TypeError):
        pass
    for mp in sorted((root / "clone" / "private").glob("surrogates-*.json")):
        try:
            maps = json.loads(mp.read_text()).get("maps", {})
        except (OSError, ValueError, AttributeError):
            continue
        for kind, m in maps.items() if isinstance(maps, dict) else ():
            if kind in KEEP_KINDS or not isinstance(m, dict):
                continue
            if kind in ("name", "first", "last", "fullname"):  # a person only the map knows (staff, lower-case)
                names |= {phrase(k) for k in m} | {w for k in m for w in phrase(k).split()}
            mapped |= {" ".join(str(k).lower().split()) for k in m if str(k).strip()}
    names.discard("")
    entries, _ = load_allow(root / rel, rel)
    out = set()
    for _, val, keys in entries:
        v = " ".join(val.lower().split())
        if re.fullmatch(r"[nzdeap]:\S.*", val) or allow_problem(val, keys, names) is not None:
            continue
        if not any(re.search(rf"(?<!\w){re.escape(k)}(?!\w)", v) for k in mapped):
            out.add(v)
    return out


# surrogate-map kinds a keep-list entry may spare: organisations and products (a recorded label the draft took for one)
KEEP_KINDS = frozenset({"org", "orgword", "organization", "organisation", "payer", "facility", "supplier", "product"})

def _config_json(root: Path, x, out: set[Path]) -> None:
    if isinstance(x, dict):
        for v in x.values():
            _config_json(root, v, out)
    elif isinstance(x, list):
        for v in x:
            _config_json(root, v, out)
    elif isinstance(x, str) and x.endswith(".json") and (root / x).is_file():
        out.add((root / x).resolve())


def shipped_files(root: Path, paths: list[Path], skip: set[Path]) -> list[Path]:
    """The PATHs, or deid_scan's default file set minus what does not ship (git-ignored files) and minus the
    recordings' own frames (clone/frames, a never-ship path deid_scan REDs), the OCR cache and the skip files."""
    if paths:
        files = expand([p.resolve() for p in paths])
    else:
        got = default_files(root)
        files, ships = got if isinstance(got, tuple) else (got, set(got))
        ships = {f.resolve() for f in ships}
        if _git(root, "rev-parse", "--git-dir"):
            files = [f for f in files if f.resolve() in ships]
    clone = (root / "clone").resolve()
    local = [clone / "frames", clone / ".cache"]
    return [f for f in files if (r := f.resolve()) not in skip and not any(r.is_relative_to(d) for d in local)]


# ---------------------------------------------------------------- main
class NoFrames(BenchError):
    def __init__(self, pre: list[str], why: str):
        super().__init__(why)
        self.pre = pre


def prepare(root: Path, cfg: dict, log: Log, frames_dir: Path | None, paths: list[Path]):
    """The recorded side as matchers: CarryTerms over every identifier, labelled or context name, organisation and
    seed name the frames show, plus the shipped file list. Shared by the scan (main) and the fixer (privacy_fix.py)."""
    real, bind = real_people(root, cfg)
    pd = cfg.get("personal_data_file")
    pre = [bind] if bind else []  # a declaration problem is RED; the comparison still runs, so every copy is reported
    if pd is None or str(pd).lower() == "none":
        if real:
            pre.append(f"personal_data_file {'unset' if pd is None else 'none'} while real_people is true: point it at a "
                       "git-ignored file listing the names and IDs the recordings show, and ship surrogates")
        else:
            log("note: personal_data_file is \"none\" and real_people was false at intake")
        pd = None
    elif not (root / str(pd)).is_file():
        pre.append(f"personal_data_file {pd} does not exist")
    elif real and not any(ln.strip() and not ln.lstrip().startswith("#")
                          for ln in (root / str(pd)).read_text(errors="replace").splitlines()):
        pre.append(f"{pd} has no terms while real_people is true: list the names and IDs the recordings show")

    red: list[str] = []
    allow_rel = cfg.get("carry_over_allow") or "clone/carry_over_allow.txt"
    allow_p = (root / allow_rel).resolve()
    entries: list[tuple[int, str, set[str]]] = []
    if allow_p.is_file():
        entries, red = load_allow(allow_p, allow_rel)
    exempt = set()
    try:
        clocks = [cfg.get("clock")] + [t.get("clock") for t in load_tasks(root)]
    except (BenchError, ValueError, KeyError):
        clocks = [cfg.get("clock")]
    for c in filter(None, clocks):
        exempt |= {k for kind, k in extract(str(c)) if kind == "date"}
    if exempt:
        log(f"note: {len(exempt)} clock date(s) from the config and tasks exempt")
    exempt |= {"n:" + k[2:].replace("-", "") for k in exempt}  # the clock as YYYYMMDD

    # recording side: identifier -> first frame; labelled names; words for the seed-name lookup
    try:
        texts = frame_texts(root, log, frames_dir)
    except BenchError as e:
        raise NoFrames(pre, str(e)) from e
    index: dict[str, str] = {}
    labelled: dict[tuple, str] = {}
    frame_words: dict[str, str] = {}
    by_word: dict[str, list[str]] = {}
    frames_of: dict[str, set[str]] = {}
    context: dict[tuple, str] = {}
    near_dob: set[tuple] = set()  # context names beside a birth date: a patient, never allow-listed
    orgs: dict[tuple, str] = {}
    for f, t in texts.items():
        for line in t.splitlines():
            for kind, k in extract(line):
                if fictional(kind, k) or trivial(k):  # a demo's 555-01xx phone, a counter: nobody's
                    continue
                index.setdefault(k, f)
                if k[:2] in ("a:", "z:"):
                    frames_of.setdefault(k, set()).add(f)
        for last, given, nicks in harvest_names(t):
            labelled.setdefault((last, tuple(given), tuple(nicks)), f)
        for last, given, nicks in harvest_context_names(t):
            context.setdefault((last, tuple(given), tuple(nicks)), f)
            if dob_near(t, last):
                near_dob.add((last, tuple(given), tuple(nicks)))
        for words in harvest_orgs(t):
            orgs.setdefault(tuple(words), f)
        frame_words[f] = f" {phrase(t)} "
        for w in set(frame_words[f].split()):
            by_word.setdefault(w, []).append(f)

    skip_files = {(root / pd).resolve()} if pd and str(pd).lower() != "none" else set()
    skip_rels = {str(p.relative_to(root.resolve())) for p in skip_files if p.is_relative_to(root.resolve())}
    try:
        files = shipped_files(root, paths, skip_files)
    except BenchError as e:
        die(str(e))

    # seed names: person-name values of seed JSON (data/**/*.json in the file set, and any .json the config names)
    seeds: set[Path] = set()
    _config_json(root, cfg, seeds)
    seeds |= {f.resolve() for f in files if f.suffix.lower() == ".json" and "data" in f.parts}
    names: dict[str, str] = {}
    org_vals: dict[str, str] = {}
    data_vals: dict[str, str] = {}
    for s in sorted(seeds):
        try:
            doc = json.loads(s.read_text())
            name_values(doc, str(s), names)
            org_values(doc, str(s), org_vals)
            data_phrases(json_strings(doc), str(s), data_vals)
        except (OSError, ValueError):
            log(f"WARN {s.relative_to(root) if s.is_relative_to(root) else s}: seed JSON did not parse; names not read")
    for f in files:
        if f.suffix.lower() == ".py" and f.name.lower().startswith("seed"):
            try:
                data_phrases(py_data_strings(f.read_text(errors="replace")), str(f), data_vals)
            except OSError:
                pass
    # the allow-list never holds anything about a person found by a field label, in seed data or beside a birth
    # date: such an entry is RED and allows nothing. A name found only after a person word (a public director, a
    # signer) may be allow-listed, so a UI phrase misread as a name never forces a change to recorded UI text.
    people = {" ".join(g) for (last, given, nicks) in [*labelled, *near_dob]
              for g in name_forms(last, list(given), list(nicks))}
    people |= {f for p in names if any(f" {f} " in w for f in _forms(p) for w in frame_words.values())
               for f in _forms(p)}
    allow: set[str] = set()
    for i, val, keys in entries:
        if why := allow_problem(val, keys, people):
            red.append(f"{allow_rel}:{i}: entry holds {why}: the allow-list is for public values that identify "
                       "nobody; ship a surrogate instead")
        else:
            allow |= keys
    if entries:
        log(f"allow-list {allow_rel}: {len(entries)} entr(ies), {len(allow)} value(s) allowed")
    nm = NameMatcher()
    terms = CarryTerms(index, allow | exempt, nm, frames_of)
    n_seed = 0
    for p in names:
        if "p:" + p in allow:
            continue
        for form in _forms(p):
            fr = next((f for f in by_word.get(form.split()[0], ()) if f" {form} " in frame_words[f]), None)
            if fr:
                n_seed += 1
                lid = terms.label(f"name also in recording {fr}")
                for g in _forms(p):
                    nm.add(lid, g.split())
                break
    n_lab = 0
    for (last, given, nicks), fr, kind in [(k, f, "name (recorded label)") for k, f in labelled.items()] + \
            [(k, f, "name (person context)") for k, f in context.items() if k not in labelled]:
        forms = name_forms(last, list(given), list(nicks))
        if kind.endswith("context)") and any("p:" + " ".join(g) in allow for g in forms):
            continue
        n_lab += 1
        lid = terms.label(f"{kind} also in recording {fr}")
        for g in forms:
            nm.add(lid, g)
        if len(last) >= 6:  # the name split across fields
            firsts = {n for n in first_names(list(given), list(nicks)) if len(n) >= 2}
            terms.split.setdefault(last, []).append((lid, firsts, given[0][0]))

    n_org = 0
    # an allow entry clears every organisation run that holds it as whole words ("Tavistane Cross Shield" clears
    # "tavistane cross shield health"), if it has a distinctive word of its own
    allow_org = [f" {k[2:]} " for k in allow if k[:2] == "p:" and any(_distinct(w) for w in k[2:].split())]
    for words, fr in orgs.items():
        if any(a in f" {' '.join(words)} " for a in allow_org):
            continue
        n_org += 1
        lid = terms.label(f"organisation also in recording {fr}")
        for g in org_forms(list(words)):
            nm.add(lid, g)
    # an organisation seed field (payer, plan, facility, vendor) whose value, or its longest run of words holding a
    # word no dictionary has, a frame shows as whole words ("<Payer> Health Plan" in the seed, the bare "<Payer>" cell
    # on screen). Everyday-word plan tiers of 1-2 words ("Gold Choice") never count: they name no one; a value of 3-4
    # dictionary words counts only whole, on a frame
    from deid_scan import known  # noqa: PLC0415
    for p in org_vals:
        if "p:" + p in allow or any(a in f" {p} " for a in allow_org) or tuple(p.split()) in orgs:
            continue
        ws = p.split()
        runs = [ws[i:j] for n in range(len(ws), 0, -1) for i in range(len(ws) - n + 1) for j in [i + n]]
        for run in runs:
            # a run needs a word no dictionary has; a dictionary-word name of 3-4 words counts only whole
            if not any(_distinct(w) and len(w) >= 4 and not known(w) for w in run) and not (run is runs[0] and
                                                                                       3 <= _nwords(ws) <= 4):
                continue
            q = " ".join(run)
            fr = next((f for f in by_word.get(run[0], ()) if f" {q} " in frame_words[f]), None)
            if fr:
                n_org += 1
                nm.add(terms.label(f"organisation (seed field) also in recording {fr}"), run)
                break
    # a recorded full name stored as a data value, whatever holds it (a positional row, a call argument, any JSON key)
    for p in data_vals:
        if p in org_vals or "p:" + p in allow or any(a in f" {p} " for a in allow_org) or tuple(p.split()) in orgs:
            continue
        fr = next((f for f in by_word.get(p.split()[0], ()) if f" {p} " in frame_words[f]), None)
        if fr:
            n_org += 1
            nm.add(terms.label(f"organisation (recorded data phrase) also in recording {fr}"), p.split())
    # a recorded proper noun only a shipped note names (the app replaced it)
    nouns = note_nouns(texts, files, skip_files)
    for w, fr in nouns.items():
        if "p:" + w.lower() in allow or any(f" {w.lower()} " in a for a in allow_org):
            continue
        n_org += 1
        nm.add(terms.label(f"organisation (recorded name in a note) also in recording {fr}"), [w.lower()])
    # a recorded phrase of dictionary words only a shipped note names: RED on each note line itself (a name wrapped
    # across lines is one NameMatcher cannot see there), and searched in every other file and in history
    # with PATHs (the pre-commit hook, privacy_fix) the evidence is still every shipped file; REDs stay on the PATHs
    every = files
    if paths:
        try:
            every = shipped_files(root, [], skip_files)
        except BenchError:
            pass
    asked = {str(f.resolve().relative_to(root.resolve())) for f in files if f.resolve().is_relative_to(root.resolve())}
    phrases = note_phrases(texts, every, skip_files, root)
    noun_set = {w.lower() for w in nouns
                if not ("p:" + w.lower() in allow or any(f" {w.lower()} " in a for a in allow_org))}
    for p, (fr, where) in phrases.items():
        if "p:" + p in allow or any(a in f" {p} " or f" {p} " in a for a in allow_org) or \
                any(f" {w} " in f" {p} " for w in noun_set):
            continue
        n_org += 1
        msg = f"organisation (recorded phrase in a note) also in recording {fr}"
        red += [f"{rel}:{ln}: {msg}" for rel, ln in where if rel in asked]
        lid = terms.label(msg)
        nm.add(lid, p.split())
        if " and " in f" {p} ":  # written with & elsewhere
            nm.add(lid, [w for w in p.split() if w != "and"])

    from types import SimpleNamespace
    return SimpleNamespace(pre=pre, red=red, terms=terms, index=index, labelled=labelled, context=context, orgs=orgs,
                           names=names, allow=allow, exempt=exempt, skip_rels=skip_rels, files=files, texts=texts,
                           n_lab=n_lab, n_org=n_org, n_seed=n_seed,
                           extra=sorted(org_vals) + sorted(nouns) + sorted(phrases) + sorted(data_vals))


SHORT_ID = re.compile(r"(?<![\w#.-])([A-Za-z]{2,4})([-_]?)(\d{3,4})(?![\w-])")
SHORT_SERIES = 2   # distinct recorded numbers on one prefix and width that make a numbering scheme


def short_schemes(texts: dict[str, str]) -> dict[tuple[str, int], set[str]]:
    """{(prefix, digit width): recorded numbers} for each prefix and width the frames show with SHORT_SERIES+ numbers."""
    seen: dict[tuple[str, int], set[str]] = {}
    for t in texts.values():
        for m in SHORT_ID.finditer(t or ""):
            seen.setdefault((m.group(1).upper(), len(m.group(3))), set()).add(m.group(3))
    return {k: v for k, v in seen.items() if len(v) >= SHORT_SERIES}


def short_allowed(root: Path) -> tuple[Path, set[tuple[str, str]]]:
    """(the allow-list file, the short codes it names): a public reason or form code never counts."""
    try:
        cfg = json.loads((root / "clone" / "config.json").read_text())
    except (OSError, ValueError):
        cfg = {}
    named = cfg.get("carry_over_allow") if isinstance(cfg, dict) else None
    allow_f = None
    # the list skips the id scan, so only a .txt under clone/ may be it, resolved (a symlink to seed data or an app
    # file never counts; REVIEW_0524t P2-8)
    for cand in ([root / str(named)] if named else []) + [root / "clone" / "carry_over_allow.txt"]:
        cand = cand.resolve()
        if cand.suffix == ".txt" and (root / "clone").resolve() in cand.parents:
            allow_f = cand
            break
    if allow_f is None:
        return root / "clone" / "carry_over_allow.txt", set()
    try:   # only entries with a "# reason" count, never a comment line's text
        entries = load_allow(allow_f, "")[0]
    except (OSError, ValueError):
        return allow_f, set()
    return allow_f, {(m.group(1).upper(), m.group(3)) for _, v, _ in entries for m in SHORT_ID.finditer(v)}


def short_hits(text: str, schemes: dict, allowed: set) -> tuple[int, set, int]:
    """(ids equal to a recorded one, distinct ids on a recorded scheme, first line) in one text."""
    exact, reused, line = 0, set(), 0
    for m in SHORT_ID.finditer(text):
        k = (m.group(1).upper(), len(m.group(3)))
        if k not in schemes or (k[0], m.group(3)) in allowed:
            continue
        reused.add(k + (m.group(3),))
        if m.group(3) in schemes[k]:
            exact += 1
        line = line or text.count("\n", 0, m.start()) + 1
    return exact, reused, line


def short_id_problems(texts: dict[str, str], files: list[Path], root: Path) -> list[str]:
    """Recorded short ids (2-4 letters, an optional - or _, 3-4 digits: shorter than every other identifier shape here)
    as a numbering scheme: a prefix and digit width the frames show with SHORT_SERIES+ distinct numbers. A shipped
    text file that holds one of those exact ids, or 2+ distinct ids on the scheme, is RED: surrogate ids numbered on the
    recorded scheme (the same prefix, sequential numbers) land on the recorded values. A single code every frame
    repeats (a form number) is no scheme; a code the allow-list names (a public reason or form code) never counts, and
    the allow-list itself is not scanned. At commit (--brands-report-only) it is reported, never blocking. Values are
    never printed."""
    schemes = short_schemes(texts)
    if not schemes:
        return []
    allow_f, allowed = short_allowed(root)
    out = []
    for f in files:
        if f.resolve() == allow_f:
            continue
        try:
            data = f.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:4096]:
            continue
        exact, reused, line = short_hits(data.decode("utf-8", "replace"), schemes, allowed)
        if exact or len(reused) >= SHORT_SERIES:
            try:
                rel = f.resolve().relative_to(root.resolve())
            except ValueError:
                rel = f
            out.append(f"{rel}:{line}: recorded id scheme reused ({len(reused)} id(s) on a prefix and digit width the "
                       f"recordings number records with, {exact} equal to a recorded id): give surrogate ids a prefix "
                       "and width the recordings never show; a public code (a reason, remark or form code the app shows "
                       "as recorded) goes in clone/carry_over_allow.txt with a \"# reason\" instead")
    return out


FACILITY_TAIL = ORG_WORDS - _ADJ - {"supply", "supplies"}   # the last word of a facility, practice or vendor name


def _data_file(f: Path) -> bool:
    return (f.suffix.lower() == ".json" and "data" in f.parts) or (f.suffix.lower() == ".py" and
                                                                   f.name.lower().startswith("seed"))


def _option_values(obj) -> list[str]:
    """Strings that sit in a JSON list of 3+ strings, one per place: a control's options or an enum (recorded labels,
    not records)."""
    out: list[str] = []
    if isinstance(obj, list):
        strs = [v for v in obj if isinstance(v, str)]
        if len(strs) >= 3:
            out += strs
    for v in (obj.values() if isinstance(obj, dict) else obj if isinstance(obj, list) else ()):
        out += _option_values(v)
    return out


def _py_option_values(src: str) -> list[str]:
    """The same for a seed module: string literals of a list, tuple or set literal with 3+ strings."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    out: list[str] = []
    for n in ast.walk(tree):
        if isinstance(n, (ast.List, ast.Tuple, ast.Set)):
            strs = [e.value for e in n.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            if len(strs) >= 3:
                out += strs
    return out


def generic_org_problems(texts: dict[str, str], files: list[Path], root: Path, allow: set[str]) -> list[str]:
    """A recorded facility name copied as data: a seed value of 2-4 capitalised words ending in a facility word (Clinic,
    Center, Hospital, Practice, Group ...) that a frame shows as a whole line of its own. Names made only of everyday
    words ("<Place> Medical Center", "<Specialty> Clinic") pass every distinctive-word rule above, yet still name the
    recorded site. A phrase the app's own code carries as a literal (a recorded label) is exempt. Values never printed."""
    lines: set[str] = set()
    for t in texts.values():
        lines |= {p for ln in (t or "").splitlines() if len((p := phrase(ln)).split()) >= 2}
    if not lines:
        return []
    app = []
    for f in files:
        if f.suffix.lower() in APP_EXT and not _data_file(f):
            try:
                app.append(phrase(f.read_text(errors="replace")))
            except OSError:
                pass
    app_text = " " + " ".join(app) + " "
    out = []
    for f in files:
        if not _data_file(f):
            continue
        try:
            text = f.read_text(errors="replace")
            if f.suffix.lower() == ".json":
                obj = json.loads(text)
                vals, opts = json_strings(obj), _option_values(obj)
            else:
                vals, opts = py_data_strings(text), _py_option_values(text)
        except (OSError, ValueError, RecursionError, MemoryError):
            continue
        hits, first = set(), 0
        n_val, n_opt = Counter(vals), Counter(opts)
        for v in set(vals):
            if n_opt[v] >= n_val[v]:   # every place it sits is a list of 3+ labels: a control's options, not a record
                continue
            ws = v.split()
            if not (2 <= len(ws) <= 4 and all(DATA_WORD.fullmatch(w) for w in ws)):
                continue
            q = phrase(v)
            if not q or q.split()[-1] not in FACILITY_TAIL or q not in lines or f" {q} " in app_text or "p:" + q in allow:
                continue
            hits.add(q)
            i = text.find(v)
            ln = text.count("\n", 0, i) + 1 if i >= 0 else 1
            first = min(first, ln) if first else ln
        if hits:
            try:
                rel = f.resolve().relative_to(root.resolve())
            except ValueError:
                rel = f
            out.append(f"{rel}:{first}: organisation (recorded facility name copied as data: {len(hits)} value(s) a "
                       "frame shows as a whole line, every word an everyday word): invent a facility name the "
                       "recordings never show; a recorded label (not a facility) goes in clone/carry_over_allow.txt "
                       "with a \"# reason\"")
    return out


# a bare 10-digit run (11 with a leading 1) as the value of a phone/fax key: "fax": "8001234567", fax=18001234567
_PHONE_KV = re.compile(r"""(?i)(?:phone|fax|tel|telephone|mobile|cell)\w*["']?\s*[:=]\s*["']?\+?(1?\d{10})(?!\d)""")


def fictional_phone_problems(files: list[Path], root: Path) -> list[str]:
    """A phone or fax number in seed data outside 555-0100..555-0199: an invented number in a real-looking or toll-free
    shape can equal the original app's data although no recording shows it, so seed data uses the fictional range
    only. Every formatted phone counts; a bare 10-digit run (11 with a leading 1) counts as a phone/fax key's value.
    One RED per line, the value never printed."""
    out = []
    for f in files:
        if not _data_file(f):
            continue
        try:
            text = without_plugin_lines(f.read_text(errors="replace"))
            rel = f.resolve().relative_to(root.resolve()).as_posix()
        except OSError:
            continue
        except ValueError:
            rel = str(f)
        for n, line in enumerate(text.splitlines(), 1):
            if not _DIGIT.search(line):
                continue
            keys = [(kind, k) for kind, k in extract(line) if kind == "phone"]
            keys += [("phone", "n:" + d[-10:]) for d in _PHONE_KV.findall(line)]
            if any(not fictional(kind, k) for kind, k in keys):
                out.append(f"{rel}:{n}: phone/fax not in the fictional 555-0100..0199 range: use one "
                           "(NPA-555-01XX, any area code)")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("paths", nargs="*", type=Path)
    ap.add_argument("--frames-dir", type=Path, help="frames root (default clone/frames)")
    ap.add_argument("--brands-report-only", action="store_true",
                    help="organisation hits are reported (BRAND lines), not RED: the pre-commit hook; the full "
                         "privacy_gate run before DONE still holds on them")
    a = ap.parse_args()
    try:
        root = find_root()
        cfg = load_config(root)
    except BenchError as e:
        die(str(e))
    log = Log(root, "carry_over")
    log("scope: full (every shipped file, file paths, images, and the git history)" if not a.paths
        else f"scope: subset ({len(a.paths)} path(s))")
    if _git(root, "ls-files", "--", "clone/config.json"):
        dirty = bool(_git(root, "status", "--porcelain", "--untracked-files=no", "--", "."))
        log(f"build: {_git(root, 'rev-parse', 'HEAD')[:12]} (the tree)"
            + (" (uncommitted changes: commit before citing this log)" if dirty else ""))
    try:
        ns = prepare(root, cfg, log, a.frames_dir.resolve() if a.frames_dir else None, a.paths)
    except NoFrames as e:
        return log.finish(e.pre + [f"no recording frames to compare ({e}): without them nothing proves the recorded "
                                   "values stayed out; run it where clone/frames/ (or --frames-dir) holds the frames"], "")
    pre, red, terms, index, labelled, context, orgs, names, allow, exempt, skip_rels, files, texts, n_lab, n_org, \
        n_seed = (ns.pre, ns.red, ns.terms, ns.index, ns.labelled, ns.context, ns.orgs, ns.names, ns.allow, ns.exempt,
                  ns.skip_rels, ns.files, ns.texts, ns.n_lab, ns.n_org, ns.n_seed)
    key = json.dumps([sorted(index.items()), sorted(map(list, labelled)), sorted(map(list, context)),
                      sorted(map(list, orgs)), sorted(names), sorted(allow | exempt), OCR_CACHE_VERSION,
                      "x1+x2", ns.extra]).encode()
    sc = CarryScanner(root, terms, key, skip_rels)
    hist = ""
    try:
        sc.warn_on = True
        for f in files:
            try:
                data = f.read_bytes()
            except OSError:
                continue
            where = sc.where(f)
            sc.path(where, where)
            sc.content(where, f.name, data, f)
        sc.warn_on = False
        if not a.paths:
            hist = scan_history(root, sc, log)
    except BenchError as e:
        die(str(e))
    sc.save_cache()
    term = re.compile(r"personal-data term #(\d+)")
    red = list(dict.fromkeys(pre + red + [term.sub(lambda m: terms.labels[int(m.group(1))], h) for h in sc.hits]))
    red += generic_org_problems(texts, files, root, allow)
    if a.brands_report_only:  # a brand never blocks a commit; privacy_gate holds DONE on it
        brands = [h for h in red if re.search(r": organisation\b", h)]
        red = [h for h in red if h not in brands]
        for b in brands:
            log(f"BRAND {b} (reported at commit; fix it before DONE: the privacy gate holds DONE on it)")
    ids = short_id_problems(texts, files, root)
    if a.brands_report_only:   # at commit an id scheme is reported, never blocking (a public code can look like one)
        for h in ids:
            log(f"ID {h} (reported at commit; fix it before DONE: the privacy gate holds DONE on it)")
    else:
        red += ids
    red += fictional_phone_problems(files, root)
    if not a.paths:
        red += scope_problems(root, sc.n_files)
    if sc.no_ocr:
        red.append(f"{len(sc.no_ocr)} image(s) not scanned: no OCR engine (needs Apple Vision via "
                   f"pyobjc-framework-Vision, or the tesseract binary); first: {sc.no_ocr[0]}")
    for u in sc.unscanned:
        log(f"WARN {u}: PDF not scanned (pdftotext is not installed)")
    if sc.binary:
        log(f"WARN not scanned (binary): {len(sc.binary)} file(s); first: {sc.binary[0]}")
    for w in sc.warns:
        log(f"WARN {w}")
    scope = f"{sc.n_files} file(s), {sc.n_images} image(s)/PDF(s)" + (f", {hist}" if hist else "")
    log(f"compared {len(index)} identifier(s), {n_lab} labelled or context name(s), {n_org} organisation(s) and "
        f"{n_seed} of {len(names)} seed name(s) from {len(texts)} frame(s) against {scope}: {len(red)} RED, "
        f"{len(sc.warns)} WARN")
    return log.finish(red, f"no recorded identifier, name or organisation in {scope} ({len(index)} identifier(s), "
                           f"{n_lab + n_seed} name(s), {n_org} organisation(s), {len(texts)} frame(s)); "
                           f"{len(sc.warns)} WARN")


if __name__ == "__main__":
    sys.exit(main())
