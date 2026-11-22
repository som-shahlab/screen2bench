"""Surrogate data: turn the real records a builder transcribed from the recordings into replacement records that
pass deid_scan and carry_over by construction.

Usage (from the clone project):
  python3 surrogates.py map IN.json OUT.json [--seed S] [--ref-date YYYY-MM-DD] [--keep-id-prefix] [--keep-city]
                        [--keep-zip3] [--max-shift DAYS]
  python3 surrogates.py check OUT.json [--mapping M] [--input IN.json]
  python3 surrogates.py check-origin PROJECT   (seed/state/data files: RED "value the recordings show (file:line,
                        class)" for a name, DOB, MRN, member ID or phone equal to, or a near-variant of, a personal-data
                        term, a draft record value or a surrogate map's real side; pairs matching
                        clone/private/pd_draft.txt. Also RED "organisation/place not from the surrogate pool": an
                        org, facility, dept, payer, plan, supplier, vendor, clinic, practice, city or address value
                        with a word that is neither a type word nor a pool word: a real-looking invented name can
                        equal the original app's data although no recording shows it. A surrogate map output or a
                        literal the app's own code carries (a recorded label) passes)
  python3 surrogates.py draw org|payer|plan|supplier|city|address|phone [-n N] [--seed S]   (invented values for
                        seed data: coined pool words with type words, phones in NPA-555-01XX)
  python3 surrogates.py apply IN.txt OUT.txt [--mapping M]   (task goals, seed JSON: every mapped value replaced)

IN.json is a list of records: name, first, last, dob, mrn, member_id, account, claim, auth, referral, npi, license,
serial, lot, phone, fax, ssn, email, address (string or object), zip, dates (object of named dates), age, provider, staff, payer, organization, facility, supplier, and any
other fields (free text, e.g. notes, or a task goal).
`map` writes OUT.json with the same structure and the alias map clone/private/surrogates-<OUT stem>.json (real ->
surrogate; it re-identifies everyone, so it never ships; evals and checks read it there). Keep IN.json under clone/private/ too.
clone/private/ must be git-ignored; the script WARNs when `git check-ignore` says it is not.
Rules (HIPAA Safe Harbor minded; deterministic for a seed; the same real value gets the same surrogate everywhere):
  names     common census-style first/last names, never the real one (nor any term in the personal-data file), of
            about the same length, in the same style ("LAST, First M." stays that shape); one token map for all.
  dates     one random offset per patient (+-1..max-shift days, never 0; patient = mrn, else member_id, else name)
            applied to dob, every `dates` entry and every date in free text, so intervals hold; the offset is
            re-drawn until no shifted date equals any real input date. Formats are kept.
  age > 89  age becomes 90 and dob is set to 90 years (plus up to max-shift days) before --ref-date (default: the
            config clock); flagged in the log and the mapping. Ages <= 89 ship as recorded (Safe Harbor allows them).
  phone/fax NPA-555-01XX (the fictional range), same punctuation and digit count as the original.
  email     first.last@example.org from the record's surrogate name.   ssn  9XX-XX-XXXX, same punctuation.
  ids       same length and character classes (digit->digit, upper->upper, lower->lower, punctuation kept), never a
            real ID, an npi never a valid one; --keep-id-prefix keeps a leading system prefix of letters ("MRN-").
  address   random street number + synthetic street name; the city is replaced unless --keep-city (only when the
            user says the city is not identifying); the state is kept (Safe Harbor allows it).
  zip       default 000 + two random digits (no real ZIP starts with 000, so it is plainly synthetic); --keep-zip3
            keeps the first three digits + "00" (Safe Harbor allows this only where the 3-digit area holds > 20,000
            people: the user must confirm; the 17 Census-listed small areas always become 000).
  provider/staff    a person's name (string or list), replaced like a patient's: staff identify the source site.
  payer/organization/facility/supplier   an organisation name: its distinctive words become synthetic place words,
            its type words stay ("Northbridge Medical Center" -> "Ashford Medical Center").
  free text every other string: shifted dates, emails/phones/SSNs (known or not), known IDs, streets, cities, ZIPs,
            name tokens (whole words, any case) and organisation names (the phrase, its first 2+ words, and each
            distinctive word in any case, slugs and paths included; a common English word of the name only inside
            the phrase, so "the best option" stays) are replaced with the same surrogates.
`check` REDs any output value equal to a real one (from the mapping, and IN.json if given), any real name token, ID,
phone, email or SSN inside an output string, and any phone/email/SSN outside carry_over's reserved formats. Log
lines name the record and field, never the value.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import functools
import json
from collections import Counter
import random
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "verify-benchmark" / "scripts"))
from bench_common import BenchError, Log, die, find_root, load_config  # noqa: E402

# carry_over's identifier extraction, so `check` reads phones/emails/SSNs exactly as the shipped-side scan does. Its
# WARN predicates are inline in carry_over.main(), not importable, so they are re-implemented in reserved() below.
try:
    from carry_over import extract as _co_extract  # noqa: E402
except Exception:  # carry_over imports deid_scan/check_ui_text; a broken sibling must not stop surrogate generation
    _co_extract = None

FIRST = """James Mary Robert Patricia John Jennifer Michael Linda David Elizabeth William Barbara Richard Susan Joseph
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
LAST = """Smith Johnson Williams Brown Jones Garcia Miller Davis Rodriguez Martinez Hernandez Lopez Gonzalez Wilson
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
STREETS = ("Maple Oak Cedar Pine Elm Birch Willow Aspen Juniper Hawthorn Sycamore Magnolia Chestnut Laurel Spruce "
           "Alder Hickory Poplar Cypress Linden Briar Heather Meadow Orchard Quarry Ridge Summit Valley Harbor "
           "Lantern").split()
SUFFIX_ABBR, SUFFIX_FULL = ("St", "Ave", "Rd", "Ln", "Dr", "Ct", "Pl", "Way"), \
    ("Street", "Avenue", "Road", "Lane", "Drive", "Court", "Place", "Way")
CITIES = ("Ashford Bellmont Cedarvale Dunmore Eastwick Fairhollow Glenridge Halston Ivydale Kestrel Larkfield "
          "Millbrook Northcote Oakhurst Pinecrest Quillon Redmere Stonebridge Thornbury Westvale").split()
# coined place words for invented organisation, facility, payer, plan, supplier and city names (`draw`): no dictionary
# word and no real place, so an invented name cannot equal the original app's data by chance, as
# "<Word> <Word> Health" or "<Town> Health Plan" did although no recording showed them
ORG_POOL = ("Quellmoor Varnhollow Ostrevane Brimquay Dornwhistle Fennquill Yarrowquay Calderwisp Pellucane Vexmoor "
            "Glimmerfen Torvayne Mistlecombe Skellivane Brackwhist Lunquay Corvessa Hollowquin Tamberlow Wrenquist "
            "Pallowmere Quistrane Brenvoral Ostlewick").split()
# the type words `draw` puts after a pool word, per kind
DRAW_TYPES = {"org": ("Health", "Medical Center", "Clinic", "Care Group", "Health Partners"),
              "payer": ("Health Plan", "Mutual", "Health Insurance", "Benefits"),
              "plan": ("Gold PPO", "Silver HMO", "Bronze EPO", "Choice PPO"),
              "supplier": ("Medical Supply", "Home Equipment", "Respiratory Supply", "Mobility")}
# Census 2000 3-digit ZIP areas of <= 20,000 people (HHS Safe Harbor guidance): always 000 even with --keep-zip3
SMALL_ZIP3 = {"036", "059", "063", "102", "203", "556", "692", "790", "821", "823", "830", "831", "878", "879", "884",
              "890", "893"}
PEOPLE = {"provider", "staff"}
ORGS = {"payer", "organization", "organisation", "facility", "supplier"}
# record IDs (Safe Harbor: medical record, health plan, account, licence and device numbers)
IDS = ("mrn", "member_id", "account", "claim", "auth", "referral", "npi", "license", "serial", "lot")
STRUCT = {"name", "first", "last", "dob", "phone", "fax", "ssn", "email", "address", "zip", "dates", "age",
          *IDS} | PEOPLE | ORGS
try:  # carry_over's organisation words and generic words: an organisation keeps those, the rest is replaced
    from carry_over import _GENERIC as ORG_KEEP  # noqa: E402
except Exception:
    ORG_KEEP = {"hospital", "clinic", "health", "medical", "center", "care", "pharmacy", "lab", "group", "inc", "llc"}


@functools.lru_cache(maxsize=None)
def _gate_terms(real: str):
    try:
        from deid_scan import Terms
    except Exception:  # no privacy gate next to this script: the commit hook still checks every surrogate
        return None

    class _One:  # Terms reads a terms file; here the one real organisation name is the file
        def read_text(self):
            return real
    return Terms(_One())


def _gate_hits(real: str, sur: str) -> bool:
    """True when the privacy gate (deid_scan) would still find the real organisation name in its surrogate."""
    t = _gate_terms(real)
    return bool(t and t.hits(sur))


# common English words: an organisation's word that is one of these ("Option Care") is replaced only inside the
# organisation's phrase, so "the best option" stays; every other organisation word is replaced, and flagged by
# `check`, in any case and inside slugs, paths and file names
COMMON_WORDS = set("""a an the and or but if of to in on at by for from with without into over under up down out off
about after before again all any each every some many more most less much few other such same own only also very
just still even here there when where why how what which who this that these those it its is are be been was were has
have had do does did will would can could should may might must not no yes our your my their we you they one two
three first second next last best better good great well right left high low top new old open free fair true sure
safe smart simple direct express key core plus pro prime premier select choice option options advanced total complete
quality life home family day time year way part side point place kind level line end start share support connect
access link path bridge source star bright summit peak unity harmony grand royal gold golden silver blue green red
white black united central national global general standard premium elite superior trust partner partners friend
friends together hope faith grace joy peace light heart hand hands care cares caring help helping helper living
choose call order send find view""".split())
_CENSUS = frozenset(w.lower() for w in FIRST + LAST)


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
    replacing that word everywhere turned every "Home Phone" and "Mobile Phone" into a surrogate first name.
    A phrase counts when it reads as a label (_label_units: before a colon, a column header, a whole short line) on
    2+ distinct screens or recordings: frames of one recording whose line sets overlap by half or more are one
    screen, as OCR repeats a screen on many frames (e.g. "Ordered by Doe" on 2 frames of one screen kept a
    recorded surname that is an English word). It needs a word that is no name's, no title, every word an English word,
    the name's word no census name and not after by/with/from/to; and it never counts when it also sits in running
    text anywhere. Inside such a phrase the word stays; everywhere else it is replaced as before, so a lone surname
    ("Doe") never ships. A phrase inside a listed value (a street of an address, a full name) is never one."""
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

_MONTHS = ("January February March April May June July August September October November December").split()
_MON = r"(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)(?P<mrest>[a-z]*\.?)"
DATE = re.compile(
    r"(?<![\w/.-])(?P<iy>\d{4})-(?P<im>\d{2})-(?P<id>\d{2})(?![\d])"
    r"|(?<![\w/.-])(?P<um>\d{1,2})(?P<us>[/-])(?P<ud>\d{1,2})(?P=us)(?P<uy>\d{4}|\d{2})(?![\w/-])"
    rf"|\b{_MON} +(?P<md>\d{{1,2}}),? +(?P<my>\d{{4}})\b"
    rf"|\b(?P<dd>\d{{1,2}})(?P<ds>[ -]+){_MON.replace('mon>', 'dmon>').replace('mrest>', 'drest>')}"
    r"(?P<ds2>[ ,-]+)(?P<dy>\d{4})\b", re.I)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?<![\w.+-])(?:\+?1[ .-]?)?(?:\(\d{3}\) ?|\d{3}[ .-])\d{3}[ .-]\d{4}(?![\w-])")
SSN = re.compile(r"(?<![\w-])(\d{3})-\d{2}-\d{4}(?![\w-])")


def npi_valid(s: str) -> bool:
    """True when s holds 10 digits whose last is the NPI check digit (Luhn over "80840" + the first nine)."""
    d = re.sub(r"\D", "", s)
    if len(d) != 10:
        return False
    total = sum(int(c) if i % 2 else sum(divmod(int(c) * 2, 10)) for i, c in enumerate(reversed("80840" + d[:9])))
    return (10 - total % 10) % 10 == int(d[9])


def _rng(seed, *parts) -> random.Random:
    return random.Random(":".join(map(str, (seed, *parts))))  # str seeds hash with sha512: stable across runs


def _case(like: str, word: str) -> str:
    return word.upper() if like.isupper() else word.lower() if like.islower() else word


def reserved(kind: str, key: str) -> bool:
    """carry_over's WARN predicates (re-implemented; they are inline in its main()): True when the value is in a
    reserved surrogate format. key is carry_over's normalised key ("n:<10 digits>", "e:<email>") or SSN digits."""
    if kind == "phone":
        return key[5:8] == "555" and 100 <= int(key[8:12]) <= 199
    if kind == "email":
        dom = key.rsplit("@", 1)[1]
        return bool(re.search(r"(^|\.)example\.(com|org|net)$", dom) or
                    re.search(r"\.(test|example|invalid|localhost)$", dom))
    if kind == "ssn":
        return key[0] == "9" or key[:3] in ("000", "666")
    return True


def _extract(text: str) -> list[tuple[str, str]]:
    if _co_extract is not None:
        return _co_extract(text)
    out = [("email", "e:" + m.group().lower()) for m in EMAIL.finditer(text)]
    for m in PHONE.finditer(text):
        d = re.sub(r"\D", "", m.group())
        out.append(("phone", "n:" + (d[1:] if len(d) == 11 else d)))
    return out


def _parse_date(m: re.Match) -> tuple[_dt.date, callable] | None:
    """(date, formatter) for one DATE match; the formatter writes another date in the match's own format."""
    g = m.groupdict()
    try:
        if g["iy"]:
            return _dt.date(int(g["iy"]), int(g["im"]), int(g["id"])), lambda d: d.isoformat()
        if g["uy"]:
            y = int(g["uy"])
            y += (2000 if y <= 30 else 1900) if len(g["uy"]) == 2 else 0
            pm, pd, s, y2 = len(g["um"]) == 2, len(g["ud"]) == 2, g["us"], len(g["uy"]) == 2
            return _dt.date(y, int(g["um"]), int(g["ud"])), lambda d: (
                f"{d.month:0{2 if pm else 1}d}{s}{d.day:0{2 if pd else 1}d}{s}{d.year % 100:02d}" if y2 else
                f"{d.month:0{2 if pm else 1}d}{s}{d.day:0{2 if pd else 1}d}{s}{d.year}")
        mon, rest = (g["mon"], g["mrest"]) if g["mon"] else (g["dmon"], g["drest"])
        mi = [x[:3].lower() for x in _MONTHS].index(mon.lower()) + 1
        full, dot = len(mon) + len(rest.rstrip(".")) > 3, rest.endswith(".")

        def mname(d: _dt.date) -> str:
            w = _MONTHS[d.month - 1] if full else _MONTHS[d.month - 1][:3] + ("." if dot else "")
            return _case(mon, w)
        if g["mon"]:
            comma = "," in m.group()
            return _dt.date(int(g["my"]), mi, int(g["md"])), lambda d: f"{mname(d)} {d.day}{',' if comma else ''} {d.year}"
        pad = len(g["dd"]) == 2
        return _dt.date(int(g["dy"]), mi, int(g["dd"])), lambda d: (
            f"{d.day:0{2 if pad else 1}d}{g['ds']}{mname(d)}{g['ds2']}{d.year}")
    except ValueError:
        return None


def dates_in(text: str) -> list[_dt.date]:
    return [p[0] for m in DATE.finditer(text) if (p := _parse_date(m))]


def shift_text(text: str, days: int) -> tuple[str, int]:
    n = 0

    def sub(m: re.Match) -> str:
        nonlocal n
        p = _parse_date(m)
        if not p:
            return m.group()
        n += 1
        return p[1](p[0] + _dt.timedelta(days=days))
    return DATE.sub(sub, text), n


def _walk_strings(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _walk_strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk_strings(v, f"{path}[{i}]")
    elif isinstance(obj, (str, int)) and not isinstance(obj, bool):
        yield path, obj


class Surrogates:
    def __init__(self, seed: int, ref: _dt.date, *, keep_id_prefix=False, keep_city=False, keep_zip3=False,
                 max_shift=180, avoid: set[str] = frozenset()):
        self.seed, self.ref, self.max_shift = seed, ref, max_shift
        self.keep_id_prefix, self.keep_city, self.keep_zip3 = keep_id_prefix, keep_city, keep_zip3
        self.maps: dict[str, dict[str, str]] = {k: {} for k in (
            "name", "fullname", "phone", "email", "ssn", "id", "street", "city", "zip", "address", "org", "orgword")}
        self.used: dict[str, set[str]] = {k: set() for k in self.maps}
        self.avoid = {a.lower() for a in avoid}
        self.offsets: dict[str, int] = {}
        self.flags: list[str] = []
        self.warns: list[str] = []
        self.dates: list[list] = []
        self.red: list[str] = []

    def _pick(self, kind: str, real: str, gen, forbid=(), fallback=None) -> str:
        """The surrogate of a real value: cached, never the real value, injective within its kind. A kind whose pool can
        fill up passes `fallback(n)`, an endless deterministic sequence tried in order after the 500 random draws."""
        if real in self.maps[kind]:
            return self.maps[kind][real]

        def free(s: str) -> bool:
            return s != real and s not in self.used[kind] and s.lower() not in forbid and not self._scanned(s, forbid)
        for attempt in range(500):
            r = _rng(self.seed, kind, real, attempt)
            r.attempt = attempt
            s = gen(r)
            if free(s):
                break
        else:
            # bounded only so a forbid list that rejects every word cannot hang the build
            s = next((c for c in map(fallback, range(10 ** 5)) if free(c)), None) if fallback else None
            if s is None:
                raise BenchError(f"no free {kind} surrogate after 500 draws")
        self.maps[kind][real], _ = s, self.used[kind].add(s)
        return s

    def _scanned(self, s: str, forbid) -> bool:
        """s is read as one of the forbidden words by deid_scan's matcher, which matches fuzzily and inside words
        ("Anderson" for a recorded "Zanderson", "Edward" for "Dwar", so check-origin sent the agent its own
        surrogate as a value the recordings show). Words of 3+ letters only: a 2-letter one sits in half the pool."""
        terms = sorted(w for w in forbid if len(w.rstrip(".")) >= 3)
        if not terms:
            return False
        key = frozenset(terms)
        if getattr(self, "_terms_key", None) != key:
            from deid_scan import Terms  # noqa: PLC0415 - the privacy gate's own matcher
            self._terms_key, self._terms = key, Terms(_Lines(terms))
        return bool(self._terms.hits(s))

    # ------------------------------------------------------------ names
    def token(self, real: str, pool=LAST) -> str:
        key = real.lower()
        if key.rstrip(".") in TITLES:
            return real
        if len(key.rstrip(".")) == 1:  # an initial
            s = self._pick("name", key, lambda r: r.choice("abcdefghijklmnoprstvw") + ("." if "." in key else ""),
                           self.real_tokens)
        else:
            near = [w for w in pool if abs(len(w) - len(key)) <= 2] or pool

            def gen(r):  # about the same length; then any length; then two-name composites
                w = r.choice(near if r.attempt < 200 else pool)
                return (w + r.choice(pool).lower() if r.attempt >= 400 else w).lower()
            s = self._pick("name", key, gen, self.real_tokens | self.avoid)
        return _case(real, s if s.endswith(".") else s.capitalize())

    def name(self, real: str) -> str:
        if real in self.maps["fullname"]:
            return self.maps["fullname"][real]
        comma = "," in real
        out, role = [], "last" if comma else "first"
        words = re.findall(r"[^\s,]+|[\s,]+", real)
        content = [i for i, w in enumerate(words) if not re.fullmatch(r"[\s,]+", w)]
        for i, w in enumerate(words):
            if re.fullmatch(r"[\s,]+", w):
                if "," in w:
                    role = "first"
                out.append(w)
                continue
            last_word = not comma and i == content[-1] and len(content) > 1
            pool = LAST if (comma and role == "last") or last_word else FIRST
            out.append("-".join(self.token(p, pool) for p in w.split("-")))
            if comma and role == "first":
                role = "middle"
        s = "".join(out)
        self.maps["fullname"][real] = s
        return s

    def org_words(self, text: str) -> str:
        """Each distinctive word becomes a synthetic place word (the same one everywhere); type words stay."""
        def word(m: re.Match) -> str:
            w = m.group()
            if w.lower() in ORG_KEEP or len(w) < 3:
                return w
            bad = self.real_tokens | self.avoid
            pool = [c for c in CITIES + STREETS if c.lower() not in bad] or CITIES + STREETS
            start = _rng(self.seed, "orgword", w.lower()).randrange(len(pool) ** 2)

            def gen(r):  # a place word; then two joined ("Oakmeadow"): 50 words alone ran out once vendors,
                a = r.choice(CITIES + STREETS)  # payers and products joined the organisations
                return a if r.attempt < 100 else a + r.choice(CITIES + STREETS).lower()

            def numbered(n):  # n-th word in base len(pool), 2+ pool words, letters only (digits read as an ID)
                i, ws = start + n, []
                while i or len(ws) < 2:
                    i, d = divmod(i, len(pool))
                    ws.append(pool[d])
                return ws[0] + "".join(x.lower() for x in ws[1:])
            return _case(w, self._pick("orgword", w.lower(), gen, bad, numbered))
        return re.sub(r"[A-Za-z][A-Za-z']*", word, text)

    def org(self, real: str) -> str:
        if real not in self.maps["org"]:
            s = self.org_words(real)
            # the privacy gate reads a multi-word term's first and last words as a name, so "National X Mobility" with
            # its type words kept still matches the real name: swap kept words too, first one first, until the gate
            # passes; inside this phrase only (no orgword entry, so "mobility" elsewhere in the data stays)
            k = 0
            while _gate_hits(real, s):
                ws = [m for m in re.finditer(r"[A-Za-z][A-Za-z']*", s) if len(m.group()) >= 3]
                kept = [j for j, m in enumerate(ws) if j >= k and m.group().lower() in ORG_KEEP]
                if not kept:
                    break
                k, m = kept[0], ws[kept[0]]
                r = _rng(self.seed, "orgkeep", real.lower(), k)
                bad = {x.lower() for x in self.real_tokens} | self.avoid
                pool = [c for c in CITIES + STREETS if c.lower() not in bad] or CITIES
                s = s[:m.start()] + _case(m.group(), r.choice(pool)) + s[m.end():]
                k += 1
            self.maps["org"][real] = s
        return self.maps["org"][real]

    # ------------------------------------------------------------ identifiers
    def phone(self, real: str) -> str:
        d = re.sub(r"\D", "", real)
        core = d[1:11] if len(d) >= 11 and d[0] == "1" else d[:10]

        def gen(r):
            return f"{r.randint(2, 9)}{r.randint(0, 8)}{r.randint(0, 9)}55501{r.randint(0, 99):02d}"
        sur = self._pick("phone", core, gen)
        new = ("1" + sur if len(d) >= 11 and d[0] == "1" else sur[3:] if len(d) == 7 else sur)
        new += "".join(str(_rng(self.seed, "ext", d, i).randint(0, 9)) for i in range(len(d) - len(new)))
        it = iter(new[:len(d)])
        return re.sub(r"\d", lambda _: next(it), real)

    def ssn(self, real: str) -> str:
        d = re.sub(r"\D", "", real)
        sur = self._pick("ssn", d, lambda r: "9" + "".join(str(r.randint(0, 9)) for _ in range(max(len(d) - 1, 0))))
        it = iter(sur)
        return re.sub(r"\d", lambda _: next(it), real)

    def ident(self, real, npi: bool = False):
        as_int = isinstance(real, int)
        s = str(real)
        prefix = ""
        if self.keep_id_prefix and (m := re.match(r"[A-Za-z]+[-_ #:]*", s)) and len(re.sub(r"\W", "", s[m.end():])) >= 3:
            prefix = m.group()
        body = s[len(prefix):]

        def gen(r):
            out = []
            for i, c in enumerate(body):
                if c.isdigit():
                    first = i == 0 and (as_int or c != "0")
                    out.append(str(r.randint(1 if first else 0, 9)))
                elif c.isalpha():
                    out.append(r.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") if c.isupper() else r.choice("abcdefghjkmnpqrstuvwxyz"))
                else:
                    out.append(c)
            if npi and npi_valid("".join(out)):  # a valid NPI may belong to a real clinician: break its check digit
                j = max(i for i, c in enumerate(out) if c.isdigit())
                out[j] = str((int(out[j]) + 1) % 10)
            return prefix + "".join(out)
        sur = self._pick("id", s, gen, {x.lower() for x in self.real_ids})
        return int(sur) if as_int else sur

    def email(self, real: str, first: str | None, last: str | None) -> str:
        base = ".".join(re.sub(r"[^a-z]", "", x.lower()) for x in (first, last) if x) or "patient"
        return self._pick("email", real.lower(), lambda r: f"{base}{r.randint(2, 99) if r.attempt else ''}@example.org")

    def zip(self, real) -> str:
        s = str(real)
        z5, _, z4 = s.partition("-")

        def gen(r):
            head = z5[:3] + "00" if self.keep_zip3 and z5[:3] not in SMALL_ZIP3 else f"000{r.randint(0, 99):02d}"
            return head + (f"-{r.randint(0, 9999):04d}" if z4 else "")
        return self._pick("zip", s, gen)

    def street(self, real: str) -> str:
        m = re.match(r"(\d+)(\s+)(.*?)(\s+(?:apt|unit|ste|suite|#)\.?\s*\S+)?$", real, re.I)
        if not m:
            return self._pick("street", real, lambda r: re.sub(r"\d", lambda _: str(r.randint(0, 9)), real))
        num, sp, name, unit = m.group(1), m.group(2), m.group(3), m.group(4) or ""
        full = name.split()[-1].lower() in {s.lower() for s in SUFFIX_FULL[:-1]} if name else False

        def gen(r):
            unit2 = re.sub(r"\d", lambda _: str(r.randint(1, 9)), unit)
            return (f"{r.randint(10 ** (len(num) - 1), 10 ** len(num) - 1)}{sp}{r.choice(STREETS)} "
                    f"{r.choice(SUFFIX_FULL if full else SUFFIX_ABBR)}{unit2}")
        return self._pick("street", real, gen)

    def city(self, real: str) -> str:
        if self.keep_city:
            return real
        return _case(real, self._pick("city", real.lower(), lambda r: r.choice(CITIES)))

    def address(self, real):
        if isinstance(real, dict):
            out = {}
            for k, v in real.items():
                lk = k.lower()
                if "zip" in lk or "postal" in lk:
                    out[k] = self.zip(v)
                elif not isinstance(v, str):
                    out[k] = v
                elif "city" in lk:
                    out[k] = self.city(v)
                elif lk in ("state", "st", "country"):
                    out[k] = v
                else:
                    out[k] = self.street(v)
            return out
        if real in self.maps["address"]:
            return self.maps["address"][real]
        parts = real.split(",")
        out = [self.street(parts[0].strip())]
        for i, p in enumerate(parts[1:], 1):
            lead, core = re.match(r"(\s*)(.*?)\s*$", p).groups()
            tail = re.fullmatch(r"(?:(?P<city>.*?)\s+)?(?P<st>[A-Z]{2})(?:\s+(?P<zip>\d{5}(?:-\d{4})?))?"
                                r"|(?P<zonly>\d{5}(?:-\d{4})?)", core)
            if tail and tail["zonly"]:
                new = self.zip(core)
            elif tail and i == len(parts) - 1:
                new = " ".join(x for x in (tail["city"] and self.city(tail["city"]), tail["st"],
                                           tail["zip"] and self.zip(tail["zip"])) if x)
            elif re.search(r"\d", core):
                new = self.street(core)
            else:
                new = self.city(core)
            out.append(lead + new)
        s = ",".join(out)
        self.maps["address"][real] = s
        return s

    # ------------------------------------------------------------ records
    def _patient(self, i: int, rec: dict) -> str:
        for k in ("mrn", "member_id"):
            if rec.get(k) not in (None, ""):
                return f"{k}:{rec[k]}"
        nm = rec.get("name") or " ".join(str(rec.get(k, "")) for k in ("first", "last")).strip()
        return "name:" + " ".join(sorted(re.findall(r"[a-z]+", nm.lower()))) if nm else f"record:{i}"

    def _offset(self, pkey: str, all_dates: set[_dt.date], mine: list[_dt.date]) -> int:
        if pkey not in self.offsets:
            choices = [d for d in range(-self.max_shift, self.max_shift + 1) if d]
            _rng(self.seed, "offset", pkey).shuffle(choices)
            pick = next((o for o in choices if not any(d + _dt.timedelta(days=o) in all_dates for d in mine)), None)
            if pick is None:
                pick = choices[0]
                self.warns.append(f"patient {len(self.offsets)}: every shift within --max-shift {self.max_shift} "
                                  "lands a date on a real input date; raise --max-shift")
            self.offsets[pkey] = pick
        return self.offsets[pkey]

    def free_text(self, s: str, days: int) -> str:
        s, _ = shift_text(s, days)
        s = EMAIL.sub(lambda m: self.email(m.group(), None, "contact"), s)
        s = PHONE.sub(lambda m: self.phone(m.group()), s)
        s = SSN.sub(lambda m: self.ssn(m.group()), s)
        # an organisation as its whole phrase or a leading run of 2+ of its words ("Option Care" of "Option Care
        # Health"), then each distinctive word alone in any case, slugs and paths included ("ashby.svg"); a common
        # English word of the name is replaced only inside the phrase: "the best option" is no organisation
        orgs = dict(self.maps["org"])
        for real in self.maps["org"]:
            rw = real.split()
            for n in range(2, len(rw)):
                pre = " ".join(rw[:n]).rstrip(",")
                if self.org_words(pre) != pre:
                    orgs.setdefault(pre, self.org_words(pre))
        for kind, mp in (("org", orgs), *((k, self.maps[k]) for k in ("address", "street", "zip", "city", "id"))):
            for real in sorted(mp, key=len, reverse=True):
                if len(real) >= 3 and not (kind == "city" and self.keep_city):
                    pat = r"\s+".join(map(re.escape, real.split()))
                    s = re.sub(rf"(?<![\w-]){pat}(?![\w-])", lambda m, x=mp[real], c=kind:
                               _case(m.group(), x) if c == "city" else x, s, flags=re.I)
        for real in sorted(self.maps["orgword"], key=len, reverse=True):
            if real not in COMMON_WORDS:
                s = re.sub(rf"(?<![A-Za-z0-9]){re.escape(real)}(?![A-Za-z0-9])",
                           lambda m, x=self.maps["orgword"][real]: _case(m.group(), x), s, flags=re.I)
        # name tokens as words in any case but all-lower ("Will" and "WILL" are the name, "will" is the verb)
        toks = sorted((t for t in self.real_tokens if len(t.rstrip(".")) >= 2), key=len, reverse=True)
        if toks:
            s = re.sub(rf"\b(?:{'|'.join(map(re.escape, toks))})\b",
                       lambda m: m.group() if m.group().islower() else self.token(m.group()), s, flags=re.I)
        return s

    def _free(self, v, days: int):
        if isinstance(v, str):
            return self.free_text(v, days)
        if isinstance(v, list):
            return [self._free(x, days) for x in v]
        if isinstance(v, dict):
            return {k: self._free(x, days) for k, x in v.items()}
        return v

    def _date_field(self, i: int, field: str, v, days: int):
        if not isinstance(v, str):
            self.red.append(f"record {i} {field}: not a date string; cannot shift it")
            return v
        new, n = shift_text(v, days)
        if not n:
            self.red.append(f"record {i} {field}: no date this script can read (ISO, M/D/Y, Mon D Y, D Mon Y); "
                            "transcribe it in one of those formats")
        else:
            self.dates.append([i, field, v, new])
        return new

    def run(self, records: list[dict]) -> list[dict]:
        self.real_tokens: set[str] = set()
        self.real_ids = {str(r[k]) for r in records for k in IDS if r.get(k) not in (None, "")}
        for r in records:
            for k in ("name", "first", "last", *PEOPLE):
                for v in (r.get(k) if isinstance(r.get(k), list) else [r.get(k)]):
                    if isinstance(v, str):
                        self.real_tokens |= {t.lower() for t in re.findall(r"[A-Za-z][A-Za-z'.]*", v)
                                             if t.lower().rstrip(".") not in TITLES}
        self.real_tokens = {t.rstrip(".") if len(t.rstrip(".")) > 1 else t for t in self.real_tokens}

        def rec_dates(r):
            vals = [r.get("dob")] + list((r.get("dates") or {}).values())
            return [d for v in vals if isinstance(v, str) for d in dates_in(v)]
        all_dates = {d for r in records for d in rec_dates(r)}
        out = []
        for i, r in enumerate(records):
            days = self._offset(self._patient(i, r), all_dates, rec_dates(r))
            o = {}
            # structured identity first, so free text in any record sees every mapping
            for k, pool in (("first", FIRST), ("last", LAST)):
                if isinstance(r.get(k), str):
                    o[k] = re.sub(r"[A-Za-z][A-Za-z'.]*", lambda m, p=pool: self.token(m.group(), p), r[k])
            if isinstance(r.get("name"), str):
                o["name"] = self.name(r["name"])
            for k in PEOPLE | ORGS:
                f = self.name if k in PEOPLE else self.org
                if isinstance(r.get(k), str):
                    o[k] = f(r[k])
                elif isinstance(r.get(k), list):
                    o[k] = [f(v) if isinstance(v, str) else v for v in r[k]]
            first, last = o.get("first"), o.get("last")
            if "name" in o and not (first and last):
                nm = o["name"]
                f2, l2 = (nm.split(",", 1)[1].split()[:1], nm.split(",")[0].split()[-1:]) if "," in nm else \
                    (nm.split()[:1], nm.split()[1:][-1:])
                first, last = first or (f2 or [None])[0], last or (l2 or [None])[0]
            for k in IDS:
                if r.get(k) not in (None, ""):
                    o[k] = self.ident(r[k], npi=k == "npi")
            for k in ("phone", "fax"):
                if isinstance(r.get(k), str):
                    o[k] = self.phone(r[k])
            if isinstance(r.get("ssn"), str):
                o["ssn"] = self.ssn(r["ssn"])
            if isinstance(r.get("email"), str):
                o["email"] = self.email(r["email"], first, last)
            if r.get("zip") not in (None, ""):
                o["zip"] = self.zip(r["zip"])  # always a string: 000-prefixed ZIPs lose their zeros as numbers
            if r.get("address") not in (None, ""):
                o["address"] = self.address(r["address"])
            if r.get("dob") is not None:
                o["dob"] = self._date_field(i, "dob", r["dob"], days)
            if isinstance(r.get("dates"), dict):
                o["dates"] = {k: self._date_field(i, f"dates.{k}", v, days) for k, v in r["dates"].items()}
            age = None
            if "age" in r:
                m = re.search(r"\d+", str(r["age"]))
                age = int(m.group()) if m else None
            dob = dates_in(r["dob"]) if isinstance(r.get("dob"), str) else []
            if dob:
                b = dob[0]
                calc = self.ref.year - b.year - ((self.ref.month, self.ref.day) < (b.month, b.day))
                age = max(age or 0, calc)
            if age is not None and age > 89:
                self.flags.append(f"record {i}: age over 89 collapsed to 90 (Safe Harbor); dob set to 90 years "
                                  "before the reference date")
                if dob:
                    try:
                        anchor = self.ref.replace(year=self.ref.year - 90)
                    except ValueError:  # Feb 29
                        anchor = self.ref.replace(year=self.ref.year - 90, day=28)
                    new_b = anchor - _dt.timedelta(days=abs(days))
                    o["dob"] = DATE.sub(lambda m: _parse_date(m)[1](new_b) if _parse_date(m) else m.group(),
                                        r["dob"], count=1)
                if "age" in r:
                    o["age"] = 90 if isinstance(r["age"], int) else re.sub(r"\d+", "90", str(r["age"]), count=1)
            out.append((r, o, days))
        result = []
        for r, o, days in out:
            result.append({k: o[k] if k in o else v if k == "age" else self._free(v, days) for k, v in r.items()})
        return result

    def spare(self, records: list[dict], n: int = 30) -> list[dict]:
        """n synthetic people for rows the recordings do not show (a longer worklist): pool names sharing no word with
        a real name or the personal-data list, an id shaped like the most common real id and equal to none, a birth
        date that is no date in the input, a reserved 555-01xx phone. Never shipped; the origin check accepts them."""
        real_dates = set()
        for t in re.findall(r'"([^"]*)"', json.dumps(records)):
            real_dates |= set(dates_in(t))
        shapes = Counter(re.sub(r"[A-Za-z]", "A", re.sub(r"\d", "9", i)) for i in self.real_ids)
        shape = shapes.most_common(1)[0][0] if shapes else "99999999"
        bad_tok = {t.lower() for t in self.real_tokens} | self.avoid
        bad_id = {x.lower() for x in self.real_ids} | {x.lower() for x in self.used["id"]}
        out, names, ids, phones = [], set(), set(), set(self.used["phone"])
        for i in range(n):
            r = _rng(self.seed, "spare", i)
            for _ in range(500):
                nm = f"{r.choice(FIRST)} {r.choice(LAST)}"
                if nm not in names and not {w.lower() for w in nm.split()} & bad_tok:
                    break
            for _ in range(500):
                mrn = "".join(str(r.randint(1 if j == 0 else 0, 9)) if c == "9" else
                              r.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") if c == "A" else c for j, c in enumerate(shape))
                if mrn.lower() not in bad_id and mrn not in ids:
                    break
            for _ in range(500):
                dob = _dt.date(1935, 1, 1) + _dt.timedelta(days=r.randint(0, 25000))
                if dob not in real_dates:
                    break
            for _ in range(500):
                ph = f"{r.randint(2, 9)}{r.randint(0, 8)}{r.randint(0, 9)}55501{r.randint(0, 99):02d}"
                if ph not in phones:
                    break
            names.add(nm), ids.add(mrn), phones.add(ph)
            out.append({"name": nm, "dob": dob.isoformat(), "mrn": mrn,
                        "phone": f"({ph[:3]}) {ph[3:6]}-{ph[6:]}", "spare": True})
        return out

    def mapping(self) -> dict:
        return {"_warning": "REAL personal data. Never ship, commit or paste this file; clone/private/ must be git-ignored.",
                "seed": self.seed, "ref_date": self.ref.isoformat(), "date_offsets": self.offsets,
                "flags": self.flags, "dates": self.dates, "maps": self.maps,
                "options": {"keep_id_prefix": self.keep_id_prefix, "keep_city": self.keep_city,
                            "keep_zip3": self.keep_zip3}}


# ---------------------------------------------------------------- commands
def _avoid_terms(root: Path, cfg: dict) -> set[str]:
    """Words no surrogate may use: every word of the personal-data list, and every word the recordings show (OCR of
    the frames). Spare people drawn from the name pool were names a recorded worklist shows that the
    drafted records missed; carry_over refused the commit and the build rebuilt its own pool (~15 requests)."""
    out: set[str] = set()
    pd = cfg.get("personal_data_file")
    p = root / pd if pd and str(pd).lower() != "none" else None
    if p and p.is_file():
        out |= {w for ln in p.read_text().splitlines() if not ln.lstrip().startswith("#")
                for w in re.findall(r"[A-Za-z]+", ln.lower())}
    for f in (root / "clone" / "frames").glob("*/ocr_words.json"):
        try:
            frames = json.loads(f.read_text()).get("frames", {})
        except (OSError, ValueError):
            continue
        out |= {w for words in frames.values() for it in words
                for w in re.findall(r"[a-z]{3,}", str(it[0] if isinstance(it, list) and it else it).lower())}
    return out


def mapping_path(root: Path, out: Path) -> Path:
    return root / "clone" / "private" / f"surrogates-{out.stem}.json"


def cmd_map(a, root: Path, cfg: dict, log: Log) -> int:
    try:
        records = json.loads(Path(a.input).read_text())
    except (OSError, ValueError) as e:
        die(f"cannot read {a.input}: {e}")
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        die(f"{a.input} must be a JSON list of record objects")
    ref = _dt.date.fromisoformat(a.ref_date or str(cfg.get("clock"))[:10])
    sg = Surrogates(a.seed, ref, keep_id_prefix=a.keep_id_prefix, keep_city=a.keep_city, keep_zip3=a.keep_zip3,
                    max_shift=a.max_shift, avoid=_avoid_terms(root, cfg))
    try:
        out = sg.run(records)
    except BenchError as e:
        die(str(e))
    log(f"seed {a.seed}, reference date {ref.isoformat()}, {len(records)} record(s), {len(sg.offsets)} patient(s)")
    for f in sg.flags:
        log(f"flag {f}")
    for w in sg.warns:
        log(f"WARN {w}")
    if a.keep_zip3:
        log("note: --keep-zip3 keeps 3-digit ZIPs; confirm each 3-digit area holds more than 20,000 people")
    if a.keep_city:
        log("note: --keep-city keeps cities; only correct when the user confirmed they are not identifying")
    if sg.red:
        return log.finish(sg.red, "")
    Path(a.output).write_text(json.dumps(out, indent=2) + "\n")
    mp = mapping_path(root, Path(a.output))
    mp.parent.mkdir(parents=True, exist_ok=True)
    spare = sg.spare(records)
    mp.write_text(json.dumps({**sg.mapping(), "spare": spare}, indent=2) + "\n")
    (mp.parent / "spare_people.json").write_text(json.dumps(spare, indent=1) + "\n")
    log(f"wrote {len(spare)} spare people to clone/private/spare_people.json (rows the recordings do not show)")
    rel = mp.relative_to(root)
    log(f"wrote {a.output} and the real->surrogate mapping {rel}")
    log("reminder: clone/private/ holds real data; it must be git-ignored and never shipped")
    try:
        ignored = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", str(rel)], timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ignored = False
    if not ignored:
        log(f"WARN {rel} is not git-ignored: add `clone/private/` to .gitignore before any commit")
    return log.finish([], f"{len(out)} record(s) mapped, {sum(map(len, sg.maps.values()))} value(s) replaced")


def _reals(mapping: dict, inp: list | None) -> tuple[set[str], set[str]]:
    """(whole real values, real name tokens), lower-cased. Values under 3 characters (a state code) are not compared."""
    maps = mapping.get("maps", {})
    keep_city = mapping.get("options", {}).get("keep_city")
    vals = {str(k).lower() for kind, m in maps.items()
            if kind not in ("name", "orgword") + (("city",) if keep_city else ()) for k in m}
    vals |= {str(d[2]).lower() for d in mapping.get("dates", [])}
    toks = {k for k in maps.get("name", {}) if len(k.rstrip(".")) > 1}
    for r in inp or []:
        for k, v in r.items():
            if k == "age" or k not in STRUCT:
                continue
            for path, x in _walk_strings(v, k):
                if not (keep_city and "city" in path.lower()) and not path.lower().endswith(("state", "country")):
                    vals.add(str(x).lower())
                if k in ("name", "first", "last", *PEOPLE):
                    toks |= {t.lower() for t in re.findall(r"[A-Za-z]{2,}", str(x)) if t.lower() not in TITLES}
    return {v for v in vals if len(v) >= 3}, toks


def cmd_check(a, root: Path, log: Log) -> int:
    out_p = Path(a.output)
    mp = Path(a.mapping) if a.mapping else mapping_path(root, out_p)
    try:
        out = json.loads(out_p.read_text())
        mapping = json.loads(mp.read_text()) if mp.is_file() else {}
        inp = json.loads(Path(a.input).read_text()) if a.input else None
    except (OSError, ValueError) as e:
        die(f"cannot read input: {e}")
    if not mapping and inp is None:
        die(f"no mapping at {mp} and no --input: nothing to compare against")
    vals, toks = _reals(mapping, inp)
    keys = {k for v in vals for _, k in _extract(v)} | {"n:" + re.sub(r"\D", "", v) for v in vals
                                                         if re.fullmatch(r"[\d\s().+-]{6,}", v)}
    words = [v for v in vals if re.search(r"[a-z]", v) and len(v) >= 5]
    # an organisation's distinctive word counts in any case, inside slugs and paths too; a common English one alone
    # does not ("the best option")
    owords = [w for w in mapping.get("maps", {}).get("orgword", {}) if len(w) >= 3 and w not in COMMON_WORDS]
    red: list[str] = []
    n = 0
    for i, rec in enumerate(out if isinstance(out, list) else [out]):
        for k, v in (rec.items() if isinstance(rec, dict) else []):
            if k == "age":
                continue
            for path, x in _walk_strings(v, k):
                n += 1
                s, where = str(x), f"record {i} {path}"
                low = s.lower()
                if low in vals:
                    red.append(f"{where}: equals a real input value")
                if any(not m.group().islower() for t in toks
                       for m in re.finditer(rf"\b{re.escape(t)}\b", s, re.I)):
                    red.append(f"{where}: contains a real name")
                found = _extract(s) + [("ssn", "n:" + re.sub(r"\D", "", m.group())) for m in SSN.finditer(s)]
                if re.fullmatch(r"[\d\s().+-]{6,}", s):
                    found.append(("id", "n:" + re.sub(r"\D", "", s)))
                if any(key in keys for _, key in found) or any(
                        re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", low) for w in words if w != low) or any(
                        re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", low) for w in owords):
                    red.append(f"{where}: contains a real identifier")
                for kind, key in found:
                    if kind in ("phone", "email") and not reserved(kind, key):
                        red.append(f"{where}: {kind} outside the reserved format")
                for m in SSN.finditer(s):
                    if not reserved("ssn", m.group(1)):
                        red.append(f"{where}: SSN outside the reserved format (9xx, 000, 666)")
    log(f"checked {n} value(s) against {len(vals)} real value(s) and {len(toks)} real name token(s)")
    return log.finish(list(dict.fromkeys(red)), f"no real value and no unreserved format in {n} value(s)")


def apply_text(text: str, mapping: dict, protect=()) -> tuple[str, int]:
    """text with every real value the mapping knows replaced by its surrogate: whole values first (longest first), then
    dates (any format, the patient's own shift), then name tokens in any case but all-lower, except inside a protected
    interface label phrase (label_phrases: "Home Phone"). Returns (text, count)."""
    maps, n = mapping.get("maps", {}), 0

    def sub(rx: str, fn, s: str, flags=re.I) -> str:
        nonlocal n
        new, k = re.subn(rx, fn, s, flags=flags)
        n += k
        return new
    # case-insensitive matching pairs letters that lower() does not (an OCR'd dotless "ı" matches "I"): every lookup
    # folds the same way, so a value in any case is replaced (and the lookup never raises a KeyError)
    def fold(s: str) -> str:
        return s.casefold().replace("ı", "i")
    whole = {str(k): str(v) for kind, m in maps.items() if kind != "name" for k, v in m.items() if len(str(k)) >= 3}
    whole_cf = {fold(k): v for k, v in whole.items()}
    if whole:
        text = sub(rf"(?<![\w-])(?:{'|'.join(map(re.escape, sorted(whole, key=len, reverse=True)))})(?![\w-])",
                   lambda m: _case(m.group(), whole_cf[fold(m.group())]) if fold(m.group()) in whole_cf
                   else m.group(), text)
    phones = {re.sub(r"\D", "", k)[-10:]: v for k, v in maps.get("phone", {}).items()}  # another punctuation
    text = sub(PHONE.pattern, lambda m: phones.get(re.sub(r"\D", "", m.group())[-10:], m.group()), text, 0)
    shifted = {a: b for d in mapping.get("dates", []) for a, b in zip(dates_in(str(d[2])), dates_in(str(d[3])))}

    def date(m: re.Match) -> str:
        p = _parse_date(m)
        return p[1](shifted[p[0]]) if p and p[0] in shifted else m.group()
    text = sub(DATE.pattern, date, text, DATE.flags)
    toks = {k: v for k, v in maps.get("name", {}).items() if len(k.rstrip(".")) >= 2}
    toks_cf = {fold(k): v for k, v in toks.items()}

    keep: list[tuple[int, int]] = []

    def tok(m: re.Match) -> str:
        g = m.group()
        v = toks_cf.get(fold(g))
        if g.islower() or v is None or any(a <= m.start() and m.end() <= b for a, b in keep):
            return g
        return _case(g, v.capitalize())
    if toks:
        keep = protected_spans(text, protect)
        text = sub(rf"\b(?:{'|'.join(map(re.escape, sorted(toks, key=len, reverse=True)))})\b", tok, text)
    return text, n


def cmd_apply(a, root: Path, log: Log) -> int:
    maps = sorted((root / "clone" / "private").glob("surrogates-*.json"))
    mp = Path(a.mapping) if a.mapping else maps[0] if len(maps) == 1 else None
    if mp is None:
        die(f"{len(maps)} mappings in clone/private/: name one with --mapping")
    try:
        text, n = apply_text(Path(a.input).read_text(), json.loads(mp.read_text()))
    except (OSError, ValueError) as e:
        die(f"cannot read {a.input} or {mp}: {e}")
    Path(a.output).write_text(text)
    log(f"{a.output}: {n} replacement(s) through {mp.name}; keep the original in inputs/ (never shipped)")
    return log.finish([], f"{n} replacement(s)")


# ---------------------------------------------------------------- origin check
SEED_EXT = {".json", ".py", ".js", ".ts", ".csv", ".txt", ".md", ".html", ".yaml", ".yml"}
SEED_DIRS = {"state", "data", "documents", "docs", "seed", "seeds", "fixtures"}
SEED_STEM = re.compile(r"seed|state|data|patients|records|roster", re.I)
SEED_SKIP = {".git", "node_modules", ".next", "__pycache__", ".venv", "venv", "clone", "inputs", "tests", "test",
             "recordings"}
ORG_WORDS = set("""medical center centre health healthcare hospital clinic insurance plan care services group
associates pharmacy laboratory labs inc llc corp company university department portal system""".split())
_KEYS_NAME = r"(?:patient_?name|full_?name|member_?name|first_?name|last_?name|name|patient|provider|staff|physician|" \
             r"doctor|subscriber|insured|contact)"
NAME_Q = re.compile(rf"""["']?\b({_KEYS_NAME})["']?\s*[:=]\s*["']([^"'\n]{{2,60}})["']""", re.I)
NAME_U = re.compile(rf"""\b({_KEYS_NAME})\s*:\s*([A-Z][^\n"<]{{1,60}})""", re.I)
DOB_Q = re.compile(r"""["']?\b(dob|date_?of_?birth|birth_?date)["']?\s*[:=]\s*["']([^"'\n]{4,40})["']""", re.I)
DOB_U = re.compile(r"""\b(dob|date of birth|birth date)\s*:\s*([^\n"<]{4,40})""", re.I)
MRN_Q = re.compile(r"""["']?\b(mrn|medical_?record(?:_?number)?|account(?:_?number)?)["']?\s*[:=]\s*["']"""
                   r"""([A-Za-z0-9][A-Za-z0-9-]{4,30})["']""", re.I)
MRN_U = re.compile(r"""\b(mrn|medical record(?: number)?)\s*:\s*([A-Za-z0-9][A-Za-z0-9-]{4,30})""", re.I)
# a health-plan member ID is its own class, so a member_id RED is never read as an "mrn" and MRNs remapped
MEMBER_Q = re.compile(r"""["']?\b(member_?id|member_?number|subscriber_?id|policy_?(?:id|number))["']?\s*[:=]\s*["']"""
                      r"""([A-Za-z0-9][A-Za-z0-9-]{4,30})["']""", re.I)
MEMBER_U = re.compile(r"""\b(member id|member number|subscriber id|policy number)\s*:\s*([A-Za-z0-9][A-Za-z0-9-]{4,30})""",
                      re.I)
_NAMEWORD = r"[A-Z][A-Za-z'.-]*"
NAME_SHAPE = re.compile(rf"^(?:(?:Dr|Mr|Mrs|Ms)\.? )?{_NAMEWORD}(?:,? {_NAMEWORD}){{1,3}}\.?$")
ONE_WORD_KEYS = {"first_name", "firstname", "last_name", "lastname", "first", "last"}


def _seed_files(root: Path) -> list[Path]:
    out = []
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root)
        if not f.is_file() or f.suffix.lower() not in SEED_EXT or any(
                x in SEED_SKIP or x.startswith(".") for x in rel.parts[:-1]) or f.stat().st_size > 2_000_000:
            continue
        if SEED_DIRS & {x.lower() for x in rel.parts[:-1]} or SEED_STEM.search(f.stem):
            out.append(f)
    return out


def _recorded(root: Path, cfg: dict) -> list[str]:
    """Every value the recordings show, one per line in deid_scan's terms format: the personal-data file's terms
    (config personal_data_file, default clone/personal_data.txt), every string in the draft records
    (clone/private/pd_draft_records.json) and the real side of each surrogate map in clone/private/ (whole names,
    IDs, phones, emails, addresses, organisations, and the dates of its `dates` table). Never printed."""
    out: list[str] = []
    pd = cfg.get("personal_data_file", "clone/personal_data.txt")
    p = root / str(pd) if pd and str(pd).lower() != "none" else None
    if p and p.is_file():
        out += [ln.strip() for ln in p.read_text(errors="replace").splitlines()
                if ln.strip() and not ln.strip().startswith("#")]
    priv = root / "clone" / "private"
    try:
        recs = json.loads((priv / "pd_draft_records.json").read_text())
    except (OSError, ValueError):
        recs = []
    for r in recs if isinstance(recs, list) else []:
        out += [str(v) for _, v in _walk_strings(r)]
    for mp in sorted(priv.glob("surrogates-*.json")) if priv.is_dir() else []:
        try:
            m = json.loads(mp.read_text())
        except (OSError, ValueError):
            continue
        for kind, d in (m.get("maps") or {}).items():
            # single name tokens, organisation words, streets, cities and ZIPs are no identifier alone: the
            # personal-data file lists a surname alone when it is one
            if kind not in ("name", "orgword", "street", "city", "zip") and isinstance(d, dict):
                out += [str(k) for k in d]
        out += [str(x[2]) for x in m.get("dates") or [] if isinstance(x, list) and len(x) > 2]
    return list(dict.fromkeys(v.strip() for v in out
                              if len(v.strip()) >= 3 and re.search(r"[A-Za-z0-9]", v) and "\n" not in v))


def _surrogate_outputs(root: Path) -> set[str]:
    """The output side of every surrogate map in clone/private/ (lower case, spaces collapsed)."""
    out: set[str] = set()
    priv = root / "clone" / "private"
    for mp in sorted(priv.glob("surrogates-*.json")) if priv.is_dir() else []:
        try:
            maps = json.loads(mp.read_text()).get("maps") or {}
        except (OSError, ValueError, AttributeError):
            continue
        for d in maps.values() if isinstance(maps, dict) else []:
            if isinstance(d, dict):
                out |= {" ".join(str(v).lower().split()) for v in d.values()}
    return out


class _Lines:
    """A terms 'file' held in memory (deid_scan.Terms reads its path's text)."""

    def __init__(self, lines: list[str]):
        self.text = "\n".join(lines)

    def read_text(self, *a, **k) -> str:
        return self.text


def _norm_id(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _origin_hits(f: Path, root: Path) -> list[tuple[int, str, str]]:
    """(line, class, value) for every person-name, DOB, MRN, member-ID and phone-shaped value in a seed/data file."""
    hits = []
    try:
        lines = f.read_text(errors="replace").splitlines()
    except OSError:
        return hits
    for i, ln in enumerate(lines, 1):
        seen = set()
        for rx, cls in ((NAME_Q, "name"), (NAME_U, "name"), (DOB_Q, "dob"), (DOB_U, "dob"), (MRN_Q, "mrn"),
                        (MRN_U, "mrn"), (MEMBER_Q, "member_id"), (MEMBER_U, "member_id")):
            for m in rx.finditer(ln):
                key, val = m.group(1).lower().replace(" ", "_"), m.group(2).strip().rstrip(",;")
                if (cls, val) in seen:
                    continue
                seen.add((cls, val))
                if cls == "name":
                    one = key in ONE_WORD_KEYS
                    if not (re.fullmatch(_NAMEWORD, val) if one else NAME_SHAPE.match(val)):
                        continue
                    if {w.lower() for w in re.findall(r"[A-Za-z]+", val)} & ORG_WORDS:
                        continue
                if cls == "dob" and not dates_in(val):
                    continue
                if cls in ("mrn", "member_id") and not re.search(r"\d", val):
                    continue
                hits.append((i, cls, val))
        for m in PHONE.finditer(ln):
            hits.append((i, "phone", m.group()))
    return hits


def origin_check(root: Path) -> tuple[list[str], int, bool]:
    """(RED lines, values checked, skipped). A deny-list: an identifier-shaped seed value is RED only when it is, or
    is a near-variant of, a value the recordings show (_recorded), by deid_scan's rules (any format of a listed date,
    a phone or ID by its digits, a name in its other orders and spellings), or an ID equal to a recorded one but for
    case and punctuation, or a date a recorded one names in any format. Invented values pass; so does a surrogate
    (a real date moved by its patient's shift is no recorded date). RED lines name file:line and class, never the
    value. An allow-list form (every value had to be a surrogate-map output) cost 17-30% of each build."""
    cfg, real = {}, True  # an unreadable config counts as real people: fail closed
    try:
        cfg = load_config(root)
        real = cfg.get("real_people", True) is not False
    except BenchError:
        pass
    rec = _recorded(root, cfg)
    outs = _surrogate_outputs(root)
    org_red, n_org = org_place_problems(root, outs)  # provenance, whatever the recordings show
    draft = root / "clone" / "private" / "pd_draft.txt"
    if not rec and not draft.is_file():
        if real:  # nothing to compare against is "cannot verify", never GREEN, while real people may be on screen
            return ["cannot verify: real_people is true but no recorded value is listed (the personal-data file, "
                    "draft records and surrogate maps are empty or missing); run the prep step, which writes them"] \
                + org_red, n_org, True
        return org_red, n_org, True
    from deid_scan import Terms  # noqa: PLC0415 - the privacy gate's own matcher, next to it in verify-benchmark
    terms = Terms(_Lines(rec))
    ids = {_norm_id(v) for v in rec if re.search(r"\d", v) and len(_norm_id(v)) >= 4}
    digits = {d for v in rec if len(d := re.sub(r"\D", "", v)) >= 5 and sum(c.isalpha() for c in v) < len(d)}
    real_dates = {d for v in rec for d in dates_in(v)}
    red, n = [], 0
    hits_by_file = {f: _origin_hits(f, root) for f in _seed_files(root)}
    for f, hits in hits_by_file.items():
        rel = f.relative_to(root).as_posix()
        for ln, cls, val in hits:
            n += 1
            if " ".join(val.lower().split()) in outs:  # the plugin's own surrogate is never a recorded value
                continue
            bad = bool(terms.hits(val))
            if not bad and cls == "dob":
                bad = bool(set(dates_in(val)) & real_dates)
            elif not bad and cls != "name":
                bad = _norm_id(val) in ids or re.sub(r"\D", "", val) in digits
            if bad:
                red.append(f"value the recordings show ({rel}:{ln}, {cls}): use its surrogate or an invented one")
    # (name, DOB), (name, MRN) or (name, member ID) pair that also stands together in the OCR'd personal-data draft
    if draft.is_file():
        dl = draft.read_text(errors="replace").splitlines()
        for f, hits in hits_by_file.items():
            rel = f.relative_to(root).as_posix()
            names = [h for h in hits if h[1] == "name"]
            for nl, _, nv in names:
                toks = {t.lower() for t in re.findall(r"[A-Za-z]{2,}", nv) if t.lower() not in TITLES}
                for ol, oc, ov in hits:
                    if oc not in ("dob", "mrn", "member_id") or abs(ol - nl) > 6:
                        continue
                    for j in range(len(dl)):
                        win = " ".join(dl[max(0, j - 2):j + 3])
                        wl = set(re.findall(r"[a-z]{2,}", win.lower()))
                        same = (set(dates_in(ov)) & set(dates_in(win))) if oc == "dob" else \
                            (_norm_id(ov) in _norm_id(win) and len(_norm_id(ov)) >= 5)
                        if toks and toks <= wl and same:
                            red.append(f"seed (name, {oc}) pair matches the personal-data draft ({rel}:{nl}, "
                                       f"draft line {j + 1})")
                            break
                    else:
                        continue
                    break
    return list(dict.fromkeys(red + org_red)), n + n_org, False


# seed keys holding an organisation or a place: a key token (snake_case, camelCase) in ORG_KEYS, its last token no id,
# code or other non-name field ("payer_name", "facilityName", "city"; not "payer_id", "plan_type")
ORG_KEYS = {"org", "organization", "organisation", "facility", "dept", "department", "payer", "payor", "plan",
            "supplier", "vendor", "clinic", "practice", "city", "address", "addr"}
_PLACE_KEYS = {"city", "address", "addr"}
_TYPE_KEYS = {"dept", "department", "plan", "address", "addr"}  # a value of type words alone names a type, not an org
_NOT_NAME = {"id", "ids", "code", "codes", "type", "status", "date", "at", "email", "mail", "url", "web", "phone",
             "fax", "tel", "number", "no", "num", "count", "zip", "state", "npi", "key", "slug", "color", "icon", "kind",
             "category", "tier", "level", "ip", "link", "href", "path", "index", "idx", "ref"}
ORG_KV = re.compile(r"""["']?\b([A-Za-z_][A-Za-z0-9_]*)["']?\s*[:=]\s*["']([^"'\n]{2,80})["']""")
_ADDR_WORDS = {w.lower() for w in SUFFIX_ABBR + SUFFIX_FULL} | {
    "apt", "suite", "ste", "unit", "floor", "fl", "bldg", "building", "room", "po", "box", "n", "s", "e", "w", "north",
    "south", "east", "west"}
_TYPE_WORDS = {w.lower() for w in ORG_KEEP | ORG_WORDS} | _ADDR_WORDS | {
    w.lower() for t in DRAW_TYPES.values() for x in t for w in x.split()} | {
    "of", "the", "and", "at", "for", "ppo", "hmo", "epo", "pos", "hdhp", "gold", "silver", "bronze", "platinum",
    "basic", "standard", "plus", "select", "choice", "premium", "advantage", "supplement", "benefits", "mutual",
    "dme", "rx", "equipment", "supply", "supplies", "medical", "durable", "home", "mobility", "respiratory"}
_POOL = {w.lower() for w in ORG_POOL + CITIES + STREETS}


def _pool_word(w: str) -> bool:
    """A pool word, or pool words joined ("Oakmeadow": org_words joins two once single ones run out)."""
    w = w.lower()
    return len(w) < 40 and (w in _POOL or any(w[:i] in _POOL and _pool_word(w[i:]) for i in range(3, len(w) - 2)))


def _key_tokens(key: str) -> list[str]:
    return [t.lower() for t in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", key)]


def _app_text(root: Path, seeds: set[Path]) -> str:
    """The app's own non-data source as words: a seed value it carries as a literal is a label, not invented data."""
    out = []
    for f in root.rglob("*"):
        rel = f.relative_to(root)
        if (f.suffix.lower() in {".js", ".jsx", ".ts", ".tsx", ".py", ".html", ".vue", ".svelte"} and f.is_file()
                and f not in seeds and not any(x in SEED_SKIP or x.startswith(".") for x in rel.parts[:-1])
                and f.stat().st_size <= 2_000_000):
            try:
                out.append(" ".join(re.findall(r"[a-z]+", f.read_text(errors="replace").lower())))
            except OSError:
                pass
    return " " + " ".join(out) + " "


def org_place_problems(root: Path, outs: set[str]) -> tuple[list[str], int]:
    """(RED lines, values checked): a seed value of an organisation or place key (ORG_KEYS) not drawn from the surrogate
    pool. Every word that is not a type word (Health, Clinic, Gold PPO, Street, Suite ...) must be a pool word
    (ORG_POOL, CITIES, STREETS, or pool words joined); an org, facility, payer, supplier, vendor, clinic, practice or
    city value needs at least one. A surrogate map output passes, and so does a phrase the app's own non-data code
    carries as a literal (a recorded label). Codes and slugs (one token, not a capitalised word) are not names. A
    real-looking invented name can equal the original app's data although no recording shows it. Values never printed."""
    seeds = _seed_files(root)
    app, red, n = None, [], 0
    for f in seeds:
        try:
            lines = f.read_text(errors="replace").splitlines()
        except OSError:
            continue
        rel = f.relative_to(root).as_posix()
        for i, ln in enumerate(lines, 1):
            for m in ORG_KV.finditer(ln):
                toks, val = _key_tokens(m.group(1)), m.group(2).strip()
                hit = {t for t in toks if t in ORG_KEYS}
                if not hit or toks[-1] in _NOT_NAME:
                    continue
                words = re.findall(r"[A-Za-z][A-Za-z']*", val)
                if not words or (len(words) == 1 and not re.fullmatch(r"[A-Z][a-z']+", val)):
                    continue
                n += 1
                if " ".join(val.lower().split()) in outs:
                    continue
                own = [w for w in words if w.lower() not in _TYPE_WORDS and not (len(w) == 2 and w.isupper())]
                if all(_pool_word(w) for w in own) and (own or hit & _TYPE_KEYS):
                    continue
                if app is None:
                    app = _app_text(root, set(seeds))
                if f" {' '.join(re.findall(r'[a-z]+', val.lower()))} " in app:
                    continue
                place = hit <= _PLACE_KEYS
                red.append(f"{'place' if place else 'organisation'} not from the surrogate pool ({rel}:{i}, "
                           f"{m.group(1)}): draw it with `python3 ${{CLAUDE_PLUGIN_ROOT}}/skills/build-environment/scripts/"
                           f"surrogates.py draw {'city' if place else 'org'}` (or payer, plan, supplier, address)")
    return red, n


def cmd_check_origin(a, log_root: Path) -> int:
    root = Path(a.project).resolve()
    if not (root / "clone" / "config.json").is_file():
        die(f"{root} has no clone/config.json")
    log = Log(root, "surrogates_check_origin")
    red, n, skipped = origin_check(root)
    if skipped:
        log("note: no personal-data term, draft record or surrogate map: no recorded value to compare")
    log(f"checked {n} name/DOB/MRN/member-ID/phone-shaped and organisation/place value(s) in seed and data files: "
        "none may be a value the recordings show, and organisation and place names come from the surrogate pool "
        "(`surrogates.py draw`)")
    return log.finish(red, f"{n} value(s), none a value the recordings show")


def draw(kind: str, n: int, seed: int) -> list[str]:
    """n distinct invented values of a kind: org/payer/plan/supplier "<pool word> <type>", city a pool word, address
    "<number> <street> <suffix>, <city>", phone NPA-555-01XX (the fictional range)."""
    r, out = random.Random(f"draw:{kind}:{seed}"), []
    words = ORG_POOL[:]
    r.shuffle(words)
    places = words + CITIES
    for i in range(n * 50 + 100):
        if kind in DRAW_TYPES:
            w = words[i % len(words)] + ("" if i < len(words) else r.choice(STREETS).lower())
            v = f"{w} {r.choice(DRAW_TYPES[kind])}"
        elif kind == "city":
            v = places[i % len(places)] + ("" if i < len(places) else r.choice(STREETS).lower())
        elif kind == "address":
            v = f"{r.randint(10, 9899)} {r.choice(STREETS)} {r.choice(SUFFIX_FULL)}, {r.choice(places)}"
        else:  # phone
            v = f"{r.randint(201, 989)}-555-01{r.randint(0, 99):02d}"
        if v not in out:
            out.append(v)
        if len(out) == n:
            break
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("map", help="real records -> surrogate records + never-shipped mapping")
    m.add_argument("input")
    m.add_argument("output")
    m.add_argument("--seed", type=int, default=0)
    m.add_argument("--ref-date", help="date ages are computed at (default: the config clock)")
    m.add_argument("--keep-id-prefix", action="store_true", help="keep a leading system prefix of letters on IDs")
    m.add_argument("--keep-city", action="store_true", help="keep cities (user confirmed they are not identifying)")
    m.add_argument("--keep-zip3", action="store_true", help="keep 3-digit ZIPs (user confirmed areas > 20,000 people)")
    m.add_argument("--max-shift", type=int, default=180, help="largest date shift in days (default 180)")
    c = sub.add_parser("check", help="verify an output holds no real value and only reserved formats")
    c.add_argument("output")
    c.add_argument("--mapping", help="mapping file (default clone/private/surrogates-<OUT stem>.json)")
    c.add_argument("--input", help="the real IN.json, compared too")
    ap_ = sub.add_parser("apply", help="rewrite a text file (task goals, seed JSON) through the alias map")
    ap_.add_argument("input")
    ap_.add_argument("output")
    ap_.add_argument("--mapping", help="mapping file (default: the one clone/private/surrogates-*.json)")
    o = sub.add_parser("check-origin", help="no name/DOB/MRN/member ID/phone in seed data is a value the recordings show")
    o.add_argument("project", help="the clone project directory")
    d = sub.add_parser("draw", help="invented organisation, place and phone values for seed data, one per line")
    d.add_argument("kind", choices=[*DRAW_TYPES, "city", "address", "phone"])
    d.add_argument("-n", type=int, default=1)
    d.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    if a.cmd == "draw":
        print("\n".join(draw(a.kind, a.n, a.seed)))
        return 0
    if a.cmd == "check-origin":
        return cmd_check_origin(a, Path(a.project))
    try:
        root = find_root()
        cfg = load_config(root)
    except BenchError as e:
        die(str(e))
    if a.cmd == "map" and a.max_shift < 1:
        die("--max-shift must be at least 1")
    log = Log(root, f"surrogates_{a.cmd}")
    return cmd_map(a, root, cfg, log) if a.cmd == "map" else cmd_apply(a, root, log) if a.cmd == "apply" \
        else cmd_check(a, root, log)


if __name__ == "__main__":
    sys.exit(main())
