#!/usr/bin/env python3
"""words.py: word and value-shape helpers shared by prep, the brief and the task tools.

Spans of identifier-shaped values (dates, phones, emails, ids, codes), the word lists that tell an interface word or an
everyday word from a name, and the label phrases a screen shows next to its values. Prep uses them to tell interface
text from record values (screen grouping, checklists), the brief to say what kind of value a step enters. Standard
library only.
"""
from __future__ import annotations

import datetime as _dt
import functools
import json
import re
from pathlib import Path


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

_DIGIT = re.compile(r"\d")

def versions(text: str) -> list[tuple[int, int]]:
    return [m.span() for m in VERSION.finditer(text)] if "." in text else []

_DIRS = {"n", "s", "e", "w", "north", "south", "east", "west", "ne", "nw", "se", "sw"}

def email_key(e: str) -> str:
    """Canonical email: lowercase, the local part without dots or a +tag."""
    local, _, dom = e.lower().rpartition("@")
    return f"e:{local.split('+')[0].replace('.', '')}@{dom}"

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
# but the label word alone is never a name word or a listed term (else "Phone" is read as a name word)
FIELD_LABELS = _STOP | {"name", "names", "phones", "mobile", "cell", "fax", "email", "address", "city", "state", "zip",
                        "dob", "date", "dates", "status", "type", "number", "notes", "comments"}
_ID_LIKE = re.compile(r"[A-Za-z0-9]*\d[A-Za-z0-9]*")

def label_term(term: str) -> bool:
    """term is one interface label word (Phone, Fax, Date): never a person's name on its own."""
    toks = re.findall(r"[A-Za-z0-9']+", term.strip())
    return len(toks) == 1 and toks[0].lower() in (FIELD_LABELS | _UI)

def weak_term(term: str, everyday_ok: bool = False) -> bool:
    """term is too weak to count as a record term on its own: shorter than 4 characters unless an ID-like token
    (digits, or letters and digits), or one word that is an interface label, or (everyday_ok False) one everyday
    dictionary word. Such a term matches inside ordinary text (a common word and a 3-letter fragment); a multi-word term holding the word ("Ann Baker", "Phone Health Partners") is never weak."""
    t = term.strip()
    if len(t) < 4:
        return not _ID_LIKE.fullmatch(t)
    toks = re.findall(r"[A-Za-z0-9']+", t)
    if len(toks) != 1 or not toks[0].isalpha():
        return False
    w = toks[0].lower()
    return w in FIELD_LABELS or w in _UI or (not everyday_ok and known(w))
CRED = {"md", "do", "np", "pa", "rn", "dds", "phd", "jr", "sr", "ii", "iii", "iv", "facp", "mph", "dnp", "pac"}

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
                while toks and toks[-1] in CRED:
                    toks.pop()
                if not 2 <= len(toks) <= 4:
                    continue
                last, given = [toks[-1]], toks[:-1]
            else:
                if any(t in _STOP for t in given):
                    given = given[:min(i for i, t in enumerate(given) if t in _STOP)]
                while given and given[-1] in CRED:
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
GENERIC = _UI | _STOP | _TITLES | CRED | ORG_WORDS | _LEGAL | _CONNECT | set(_MONTHS) | set("""primary urgent home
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
COMMON = set("""front back case received sent due delivery shipping new old next last first final current active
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

def distinct(w: str) -> bool:  # a specialty (-ology, -iatry) is generic too
    return len(w) >= 3 and w.isalpha() and w not in GENERIC and not w.endswith(("ology", "iatry", "iatrics"))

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
            if len(words) >= 2 and any(distinct(x) for x in words) and words not in out:
                out.append(words)
    return out

def harvest_context_names(text: str) -> list[tuple[str, list[str], list[str]]]:
    """[(surname, [given names], [])] for person names shown without a field label: "Last, First" on a line holding a
    person word (Dr, provider, nurse, signed, by, assigned, ...), and "First Last" right after a person word or right
    before a credential (MD, RN, NP, ...). Screen, role, generic and organisation words are never part of a name,
    and a name is not made of everyday words alone (_COMMON)."""
    out = []
    for line in text.splitlines():
        words = _words(line)
        if not set(words) & (_PERSON_CTX | CRED):
            continue
        cands = []
        if set(words) & _PERSON_CTX:
            cands += [(m.group(1), [m.group(2)] + ([m.group(3)] if m.group(3) else [])) for m in CTX_LF.finditer(line)]
        for m in CTX_FL.finditer(line):
            before = _words(line[:m.start()])[-1:]
            after = _words(line[m.end():])[:1]
            if (before and before[0] in _PERSON_CTX) or (after and after[0] in CRED):
                cands.append((m.group(3), [m.group(1)] + ([m.group(2)] if m.group(2) else [])))
        for last, given in cands:
            last, given = last.lower(), [g.lower() for g in given]
            if all(distinct(x) for x in [last, given[0]]) and not {last, given[0]} <= COMMON and \
                    (last, given) not in [(a, b) for a, b, _ in out]:
                out.append((last, given, []))
    return out

_ROLE = {"policy", "patient", "physician", "ordering", "referring", "attending", "rendering", "pcp", "subscriber", "guarantor"}


# ---------------------------------------------------------------- known words (dictionary and plugin vocabulary)
# Lowercase dictionary words plus the plugin's own vocabulary; with no dictionary on the host only the plugin
# vocabulary is known (stricter, never looser).
_VOCAB = {"evals", "eval", "jmespath", "config", "configs", "subtask", "subtasks", "rubric", "rubrics", "webm",
          "golden", "goldens", "repo", "repos", "params", "args", "kwargs", "stdout", "stderr", "async", "const",
          "enum", "bool", "href", "onclick", "localhost", "json", "html", "css", "seed", "seeds"}

def _known_words() -> frozenset:
    try:
        with open("/usr/share/dict/words", errors="replace") as fh:
            return frozenset({w.strip() for w in fh if w.strip().islower()} | _VOCAB)
    except OSError:
        return frozenset(_VOCAB)

KNOWN_WORDS = _known_words()

def known(tok: str) -> bool:
    """tok is an ordinary word: in the word list as is or by a plural/past/-ing ending (the list has no inflections;
    a plural code word fuzzy-matched a listed surname and blocked four commits)."""
    tok = tok.lower()
    if tok in KNOWN_WORDS:
        return True
    for suf, rep in (("ies", "y"), ("es", ""), ("s", ""), ("ed", ""), ("ed", "e"), ("d", ""), ("ing", ""), ("ing", "e")):
        if tok.endswith(suf) and len(tok) - len(suf) >= 3 and tok[: -len(suf)] + rep in KNOWN_WORDS:
            return True
    return False

STREET_WORDS = {"street", "st", "avenue", "ave", "road", "rd", "boulevard", "blvd", "drive", "dr", "lane", "ln",
                "court", "ct", "way", "place", "pl", "circle", "cir", "terrace", "parkway", "pkwy", "highway", "hwy",
                "suite", "apt", "unit", "floor", "clinic", "hospital", "center", "medical", "health"}
# canonical first name: common nicknames (both directions are used: a listed nickname matches the full name too)
NICKNAMES = {k: tuple(v.split()) for k, v in (ln.split(":") for ln in """
abigail:abby gail|alexander:alex al sandy xander|alexandra:alex alexa sandra sandy lexi|alfred:al alf fred freddie
albert:al bert bertie|alan:al|allison:allie ally|amanda:mandy manda|andrew:andy drew|angela:angie|anthony:tony
antonio:tony|arthur:art artie|barbara:barb barbie babs|benjamin:ben benny benji|bernard:bernie|beverly:bev
bradley:brad|calvin:cal|catherine:cathy kate katie cat kathy|katherine:kathy kate katie kat kitty|kathleen:kathy kate
charles:charlie chuck chas chip|charlotte:lottie charlie|christina:chris tina christy|christine:chris tina chrissy
christopher:chris kit topher|clifford:cliff|cynthia:cindy|daniel:dan danny|david:dave davy|deborah:deb debbie
dennis:denny|dolores:lola dee|donald:don donny|dorothy:dot dottie dora|douglas:doug|edward:ed eddie ted ned
edwin:ed eddie|eleanor:ellie nora elle|elizabeth:liz lizzie beth betty betsy eliza libby lisa bess|emily:em emmy
eugene:gene|frances:fran frannie|francis:frank fran|franklin:frank|frederick:fred freddie fritz|gabriel:gabe
gerald:gerry jerry|gregory:greg|harold:hal harry|henry:hank harry hal|herbert:herb bert|howard:howie
isabella:bella izzy isabel|jacob:jake|james:jim jimmy jamie|janet:jan|jeffrey:jeff|jennifer:jen jenny
jessica:jess jessie|john:jack johnny jon|jonathan:jon john|joseph:joe joey|joshua:josh|judith:judy|julia:julie
kenneth:ken kenny|kimberly:kim|lawrence:larry|leonard:leo len lenny|leslie:les|louis:lou|lucille:lucy
margaret:maggie meg peggy marge margie greta|martha:marty mattie|martin:marty|matthew:matt|melissa:mel missy
michael:mike mikey mick|michelle:shelly|mitchell:mitch|nancy:nan|natalie:nat|nathaniel:nate nat
nicholas:nick nicky|nicole:nikki|pamela:pam|patricia:pat patty trish tricia|patrick:pat paddy|peter:pete
philip:phil|phillip:phil|priscilla:cilla|rebecca:becky becca|richard:rick ricky dick rich
robert:bob bobby rob robbie bert|roberta:bobbie|ronald:ron ronnie|rosemary:rose rosie|russell:russ
samantha:sam sammy|samuel:sam sammy|sandra:sandy|stephanie:steph|stephen:steve|steven:steve|susan:sue susie
suzanne:sue suzy|terrence:terry|theodore:ted teddy theo|thomas:tom tommy|timothy:tim timmy|valerie:val
victoria:vicky tori|vincent:vince vinny|virginia:ginny ginger|walter:walt wally|william:bill billy will willie liam
zachary:zach zack|dominic:dom|jacqueline:jackie|josephine:jo josie|joanne:jo|gwendolyn:gwen|cassandra:cassie
jeremiah:jerry|jerome:jerry|raymond:ray|reginald:reggie reg|stanley:stan|wilfred:will fred|winifred:winnie
agnes:aggie|evelyn:evie|florence:flo|gertrude:gertie trudy|harriet:hattie|helen:nell nellie|irene:rene
lillian:lily lil|madeline:maddie|mildred:millie|millicent:millie|penelope:penny|sylvia:syl|teresa:terry tess tessa
theresa:terry tess tessa|geraldine:gerry|cornelius:neil|ignatius:iggy|montgomery:monty|percival:percy
solomon:sol|sebastian:seb|oliver:ollie|alfonso:al|manuel:manny|jose:pepe|francisco:paco pancho|guillermo:memo
alejandro:alex|roberto:beto|eduardo:lalo|enrique:kike|ignacio:nacho|ernest:ernie|eric:rick|frederica:freda
""".replace("\n", "|").split("|") if ln.strip())}


# ---------------------------------------------------------------- census given and family names (prep's name detection)
GIVEN_NAMES = """James Mary Robert Patricia John Jennifer Michael Linda David Elizabeth William Barbara Richard Susan Joseph
Jessica Thomas Sarah Charles Karen Christopher Lisa Daniel Nancy Matthew Betty Anthony Sandra Mark Margaret Donald
Ashley Steven Kimberly Andrew Emily Paul Donna Joshua Michelle Kenneth Carol Kevin Amanda Brian Melissa George Deborah
Timothy Stephanie Ronald Dorothy Jason Rebecca Edward Sharon Jeffrey Laura Ryan Cynthia Jacob Amy Gary Kathleen
Nicholas Angela Eric Shirley Jonathan Brenda Stephen Emma Larry Anna Justin Pamela Scott Nicole Brandon Samantha
Benjamin Katherine Samuel Christine Gregory Helen Alexander Debra Patrick Rachel Frank Carolyn Raymond Janet Jack Maria
Dennis Catherine Jerry Heather Tyler Diane Aaron Olivia Jose Julie Adam Joyce Nathan Victoria Henry Ruth Zachary
Virginia Douglas Lauren Peter Kelly Kyle Christina Noah Joan Ethan Evelyn Jeremy Judith Walter Andrea Christian Hannah
Keith Megan Roger Cheryl Terry Jacqueline Austin Martha Sean Madison Gerald Teresa Carl Gloria Harold Sara Dylan Janice
Arthur Ann Lawrence Kathryn Jordan Abigail Jesse Sophia Bryan Frances Billy Jean Bruce Alice Gabriel Judy Joe Isabella
Logan Julia Alan Grace Juan Amber Albert Denise Willie Danielle Elijah Marilyn Wayne Beverly Randy Charlotte Vincent
Natalie Mason Theresa Roy Diana Ralph Brittany Bobby Doris Russell Kayla Bradley Alexis Philip Lori Eugene Marie""".split()
FAMILY_NAMES = """Smith Johnson Williams Brown Jones Garcia Miller Davis Rodriguez Martinez Hernandez Lopez Gonzalez Wilson
Anderson Thomas Taylor Moore Jackson Martin Lee Perez Thompson White Harris Sanchez Clark Ramirez Lewis Robinson Walker
Young Allen King Wright Scott Torres Nguyen Hill Flores Green Adams Nelson Baker Hall Rivera Campbell Mitchell Carter
Roberts Gomez Phillips Evans Turner Diaz Parker Cruz Edwards Collins Reyes Stewart Morris Morales Murphy Cook Rogers
Gutierrez Ortiz Morgan Cooper Peterson Bailey Reed Kelly Howard Ramos Kim Cox Ward Richardson Watson Brooks Chavez Wood
James Bennett Gray Mendoza Ruiz Hughes Price Alvarez Castillo Sanders Patel Myers Long Ross Foster Jimenez Powell
Jenkins Perry Russell Sullivan Bell Coleman Butler Henderson Barnes Gonzales Fisher Vasquez Simmons Romero Jordan
Patterson Alexander Hamilton Graham Reynolds Griffin Wallace Moreno West Cole Hayes Bryant Herrera Gibson Ellis Tran
Medina Aguilar Stevens Murray Ford Castro Marshall Owens Harrison Fernandez Woods Washington Kennedy Wells Vargas
Henry Chen Freeman Webb Tucker Guzman Burns Crawford Olson Simpson Porter Hunter Gordon Mendez Silva Shaw Snyder Mason
Dixon Munoz Hunt Hicks Holmes Palmer Wagner Black Robertson Boyd Rose Stone Salazar Fox Warren Mills Meyer Rice Schmidt
Garza Daniels Ferguson Nichols Stephens Soto Weaver Ryan Gardner Payne Grant Dunn Kelley Spencer Hawkins Arnold Pierce
Hansen Peters Santos Hart Bradley Knight Elliott Cunningham Duncan Armstrong Hudson Carroll Lane Riley Andrews Ray
Berry Perkins""".split()

_CENSUS = frozenset(w.lower() for w in GIVEN_NAMES + FAMILY_NAMES)

@functools.lru_cache(maxsize=1)
def _english() -> frozenset:
    try:
        with open("/usr/share/dict/words", errors="replace") as fh:
            return frozenset(w.strip() for w in fh if w.strip().islower())
    except OSError:
        return frozenset()

def _english_word(w: str) -> bool:
    """w (lower case) is in the system word list, as is or by a plural, past or -ing ending."""
    dic = _english()
    return w in dic or any(w.endswith(suf) and len(w) - len(suf) >= 3 and w[: -len(suf)] + rep in dic for suf, rep in
                           (("ies", "y"), ("es", ""), ("s", ""), ("ed", ""), ("ed", "e"), ("d", ""), ("ing", ""),
                            ("ing", "e")))

LABEL_CELL = re.compile(r"\s{2,}|\t|[|\u2022\u00b7]")
LABEL_MINOR = {"of", "and", "or", "the", "a", "an", "for", "to", "in", "on", "at", "by", "with", "from", "per", "vs"}
LABEL_BEFORE_NAME = {"by", "with", "from", "to", "per", "attn", "cc"}
LABEL_VALUE = re.compile(r"[()\[\]{}<>=,;\d]+")

def _title_words(ws) -> bool:
    return all(w[0].isupper() or w.lower() in LABEL_MINOR for w in ws)

def _label_units(text: str) -> tuple[list[list[str]], list[list[str]]]:
    """(label-shaped units, running-text runs) of one frame's OCR text, as word lists (lower case). A label unit is
    the 2-4 words before a colon, or a whole cell without one (a short line, a column header cut at wide gaps,
    tabs, bars or bullets), letters only, every word capitalised but small joining words. Running text is any
    other run of 5+ words or with a lower-case word ("Spoke with Doe today"), cut at digits and brackets."""
    labels, running = [], []
    for ln in str(text).splitlines():
        for cell in LABEL_CELL.split(ln):
            parts = cell.split(":")
            for i, part in enumerate(parts):
                part = part.strip()
                if not part:
                    continue
                ws = re.findall(r"[A-Za-z]+", part)
                if (i < len(parts) - 1 or len(parts) == 1) and 2 <= len(ws) <= 4 and \
                        re.fullmatch(r"[A-Za-z &/'.-]+", part) and _title_words(ws):  # before a colon, or whole
                    labels.append([w.lower() for w in ws])
                    continue
                for seg in LABEL_VALUE.split(part):  # a value's words: a sentence or a lower-case run is running text
                    ws = re.findall(r"[A-Za-z]+", seg)
                    if len(ws) > 4 or not _title_words(ws):
                        running.append([w.lower() for w in ws])
    return labels, running

def label_phrases(frames, name_tokens: set[str], terms=()) -> frozenset:
    """Interface labels the recordings show that hold a word of a recorded name, as whole phrases (lower case).
    frames: (recording, OCR text) per frame. OCR read "Phone" of a "Home Phone" label beside a patient's name, and
    reading that word as a name made every "Home Phone" and "Mobile Phone" a name.
    A phrase counts when it reads as a label (_label_units: before a colon, a column header, a whole short line) on
    2+ distinct screens or recordings: frames of one recording whose line sets overlap by half or more are one
    screen, as OCR repeats a screen on many frames (e.g. "Ordered by Doe" on 2 frames of one screen kept a
    recorded surname that is an English word). It needs a word that is no name's, no title, every word an English word,
    the name's word no census name and not after by/with/from/to; and it never counts when it also sits in running
    text anywhere. Inside such a phrase the word stays; everywhere else it counts as a record word, so a lone
    surname ("Doe") is read as data. A phrase inside a listed value (a street of an address, a full name) is never one."""
    lines_of: list[tuple[str, frozenset]] = []
    occ: dict[str, list[int]] = {}
    runs: list[list[str]] = []
    for rec, text in frames:
        labels, running = _label_units(text)
        runs += [r for r in running if set(r) & name_tokens]
        cand = {" ".join(ws) for ws in labels if set(ws) & name_tokens}
        if cand:
            lines_of.append((str(rec), frozenset(ln.strip() for ln in str(text).splitlines() if ln.strip())))
            for ph in cand:
                occ.setdefault(ph, []).append(len(lines_of) - 1)

    def screens(ids: list[int]) -> int:
        reps: list[tuple[str, frozenset]] = []
        for i in ids:
            rec, ls = lines_of[i]
            if not any(r == rec and len(ls & rl) * 2 >= len(ls | rl) for r, rl in reps):
                reps.append((rec, ls))
        return len(reps)

    run_text = [" " + " ".join(r) + " " for r in runs]
    out = set()
    for ph, ids in occ.items():
        ws = ph.split()
        names = [w for w in ws if w in name_tokens]
        if names and len(names) < len(ws) and not set(ws) & TITLES and all(map(_english_word, ws)) \
                and not set(names) & _CENSUS \
                and not any(w in name_tokens and k and ws[k - 1] in LABEL_BEFORE_NAME for k, w in enumerate(ws)) \
                and not any(f" {ph} " in r for r in run_text) and screens(ids) >= 2:
            out.add(ph)
    inside = re.compile("|".join(rf"(?<![a-z]){re.escape(p)}(?![a-z])" for p in out)) if out else None
    for t in terms if inside else ():
        for m in inside.finditer(" ".join(re.findall(r"[a-z]+", str(t).lower()))):
            out.discard(m.group())
    return frozenset(out)

def recorded_label_phrases(root: Path, name_tokens: set[str], terms=()) -> frozenset:
    """label_phrases over every frame's OCR text of the recordings (clone/frames/<video>/ocr.json); terms: the listed
    values."""
    frames: list[tuple[str, str]] = []
    for f in sorted((root / "clone" / "frames").glob("*/ocr.json")):
        try:
            o = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        o = o.get("frames", o) if isinstance(o, dict) else {}
        frames += [(f.parent.name, str(t)) for t in o.values()]
    return label_phrases(frames, {t.lower() for t in name_tokens}, terms)

def protected_spans(text: str, phrases) -> list[tuple[int, int]]:
    """[(start, end)] of each label phrase in text, any case, the words joined by any whitespace."""
    if not phrases:
        return []
    rx = "|".join(r"\s+".join(map(re.escape, p.split())) for p in sorted(phrases, key=len, reverse=True))
    return [m.span() for m in re.finditer(rf"(?<![A-Za-z])(?:{rx})(?![A-Za-z])", text, re.I)]

TITLES = {"mr", "mrs", "ms", "miss", "dr", "jr", "sr", "ii", "iii", "iv", "md", "do", "rn", "np", "pa", "phd", "dds",
          "lpn", "pac"}

# The private names these four helpers had before 0.59.0, kept so callers written against them
# (tests/test_c22_verify.py) keep working unchanged
_GENERIC, _COMMON, _CRED, _distinct = GENERIC, COMMON, CRED, distinct
