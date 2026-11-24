"""Extra rows: people for list rows the recordings do not show (a longer worklist), added after the recorded rows.

Usage (from the clone project):
  python3 extra_rows.py PROJECT [--seed S] [-n N]
writes clone/private/spare_people.json: N people (default 30), each a name from the FIRST/LAST pools, a birth date,
an id shaped like the most common recorded id, and a 555-01xx phone. Each stays distinct from the recorded records:
no name word a recorded name or the recordings' text holds, no recorded id, no recorded date as a birth date. The
recorded rows themselves are copied as recorded; these rows never replace one. brief.py lists them as `extra row:`.

The records come from clone/private/record_terms.json (prep): names, ids, phones, emails, addresses, ZIPs,
organisations and dates, one record per term.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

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
PEOPLE = {"provider", "staff"}
IDS = ("mrn", "member_id", "account", "claim", "auth", "referral", "npi", "license", "serial", "lot")
TITLES = {"mr", "mrs", "ms", "miss", "dr", "jr", "sr", "ii", "iii", "iv", "md", "do", "rn", "np", "pa", "phd", "dds",
          "lpn", "pac"}
# record_terms categories -> record fields
NAME_CATS = ("names after a field label", "names in person context", "unlabelled Last, First cells and Dr. names")
CAT_FIELD = {"ids": "account", "phones and faxes": "phone", "emails": "email", "ssn": "ssn", "addresses": "address",
             "zips": "zip", "organisations": "organization", "vendors and products": "organization"}

_MONTHS = ("January February March April May June July August September October November December").split()
_MON = r"(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)(?P<mrest>[a-z]*\.?)"
DATE = re.compile(
    r"(?<![\w/.-])(?P<iy>\d{4})-(?P<im>\d{2})-(?P<id>\d{2})(?![\d])"
    r"|(?<![\w/.-])(?P<um>\d{1,2})(?P<us>[/-])(?P<ud>\d{1,2})(?P=us)(?P<uy>\d{4}|\d{2})(?![\w/-])"
    rf"|\b{_MON} +(?P<md>\d{{1,2}}),? +(?P<my>\d{{4}})\b"
    rf"|\b(?P<dd>\d{{1,2}})(?P<ds>[ -]+){_MON.replace('mon>', 'dmon>').replace('mrest>', 'drest>')}"
    r"(?P<ds2>[ ,-]+)(?P<dy>\d{4})\b", re.I)


def _rng(seed, *parts) -> random.Random:
    return random.Random(":".join(map(str, (seed, *parts))))  # str seeds hash with sha512: stable across runs


def _date(m: re.Match) -> _dt.date | None:
    """The date one DATE match names, else None (an impossible day)."""
    g = m.groupdict()
    try:
        if g["iy"]:
            return _dt.date(int(g["iy"]), int(g["im"]), int(g["id"]))
        if g["uy"]:
            y = int(g["uy"])
            y += (2000 if y <= 30 else 1900) if len(g["uy"]) == 2 else 0
            return _dt.date(y, int(g["um"]), int(g["ud"]))
        mon = g["mon"] or g["dmon"]
        mi = [x[:3].lower() for x in _MONTHS].index(mon.lower()) + 1
        return _dt.date(int(g["my"]), mi, int(g["md"])) if g["mon"] else _dt.date(int(g["dy"]), mi, int(g["dd"]))
    except ValueError:
        return None


def dates_in(text: str) -> list[_dt.date]:
    return [d for m in DATE.finditer(text) if (d := _date(m))]


def spare(records: list[dict], avoid=frozenset(), seed: int = 0, n: int = 30) -> list[dict]:
    """n people for rows the recordings do not show (a longer worklist): pool names sharing no word with a recorded
    name or `avoid`, an id shaped like the most common recorded id and equal to none, a birth date that is no date in
    the records, a reserved 555-01xx phone."""
    real_ids = {str(r[k]) for r in records for k in IDS if r.get(k) not in (None, "")}
    real_tokens: set[str] = set()
    for r in records:
        for k in ("name", "first", "last", *PEOPLE):
            for v in (r.get(k) if isinstance(r.get(k), list) else [r.get(k)]):
                if isinstance(v, str):
                    real_tokens |= {t.lower() for t in re.findall(r"[A-Za-z][A-Za-z'.]*", v)
                                    if t.lower().rstrip(".") not in TITLES}
    real_tokens = {t.rstrip(".") if len(t.rstrip(".")) > 1 else t for t in real_tokens}
    real_dates = set()
    for t in re.findall(r'"([^"]*)"', json.dumps(records)):
        real_dates |= set(dates_in(t))
    shapes = Counter(re.sub(r"[A-Za-z]", "A", re.sub(r"\d", "9", i)) for i in real_ids)
    shape = shapes.most_common(1)[0][0] if shapes else "99999999"
    bad_tok = {t.lower() for t in real_tokens} | {a.lower() for a in avoid}
    bad_id = {x.lower() for x in real_ids}
    out, names, ids, phones = [], set(), set(), set()
    for i in range(n):
        r = _rng(seed, "spare", i)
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


def records_of(terms: dict) -> list[dict]:
    """record_terms.json -> records: a multi-word name, one field per id/phone/email/address/ZIP/organisation term, and
    every date in one record. An organisation prep marked for review is an interface label, never a record."""
    recs, dates = [], []
    for t, e in terms.items():
        c = e.get("category") if isinstance(e, dict) else None
        if c == "organisations" and e.get("review"):
            continue
        if c in NAME_CATS and " " in t:
            recs.append({"name": t})
        elif c in CAT_FIELD:
            recs.append({CAT_FIELD[c]: t})
        elif c == "dates" and dates_in(t):
            dates.append(t)
    if dates:
        recs.append({"dates": {f"d{i}": t for i, t in enumerate(dates, 1)}})
    return recs


def avoid_words(root: Path, terms: dict) -> set[str]:
    """Words no extra row may use: every word of the recorded terms, and every word the recordings show (OCR of the
    frames). Rows drawn from the name pool once held names a recorded worklist shows that the records missed."""
    out = {w for t in terms for w in re.findall(r"[A-Za-z]+", t.lower())}
    for f in (root / "clone" / "frames").glob("*/ocr_words.json"):
        try:
            frames = json.loads(f.read_text()).get("frames", {})
        except (OSError, ValueError):
            continue
        out |= {w for words in frames.values() for it in words
                for w in re.findall(r"[a-z]{3,}", str(it[0] if isinstance(it, list) and it else it).lower())}
    return out


def write(root: Path, seed: int = 0, n: int = 30) -> int:
    """clone/private/spare_people.json from clone/private/record_terms.json; the number of rows written."""
    priv = root / "clone" / "private"
    try:
        terms = json.loads((priv / "record_terms.json").read_text())
    except (OSError, ValueError):
        terms = {}
    terms = terms if isinstance(terms, dict) else {}
    rows = spare(records_of(terms), avoid_words(root, terms), seed, n)
    priv.mkdir(parents=True, exist_ok=True)
    (priv / "spare_people.json").write_text(json.dumps(rows, indent=1) + "\n")
    return len(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project", type=Path)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("-n", type=int, default=30)
    a = ap.parse_args(argv)
    k = write(a.project.resolve(), a.seed, a.n)
    print(f"extra rows: {k} people -> clone/private/spare_people.json (rows after the recorded rows)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
