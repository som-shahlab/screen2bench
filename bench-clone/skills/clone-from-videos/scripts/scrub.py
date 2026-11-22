#!/usr/bin/env python3
"""scrub.py PROJECT [PATH ...]: replace every real value in the clone's own files, in place, then scan them.

Default paths: every text file git would ship (tracked or not ignored) except the plugin's tools/ and the inputs.
Per file, in this order:
  1. surrogates.py's mapping (clone/private/surrogates-*.json): each real name, ID, phone, address, organisation and
     mapped date becomes its surrogate (the same function `surrogates.py apply` uses);
  2. every remaining date the recordings show (read from the frames' OCR) moves by one fixed project offset
     (drawn once at random, kept in git-ignored clone/private/date_shift.json), in its own format, including dates inside file names
     ("Evaluation_2026-02-10.pdf"), so dates stay consistent across the seed, the screens and the tasks.
Then deid_scan on the same files prints what is still left (place and class, never the value) and the RESULT line.
Run it before each commit instead of fixing values by hand. Exit 0 when the scan is GREEN.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import secrets
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
sys.path.insert(0, str(PLUGIN / "skills" / "build-environment" / "scripts"))
from surrogates import (COMMON_WORDS, DATE, EMAIL, FIRST, LAST, PHONE, SSN, _parse_date, apply_text,  # noqa: E402
                        recorded_label_phrases)

CENSUS = {w.lower() for w in FIRST + LAST}

WORD = re.compile(r"[A-Za-z][A-Za-z'.-]*")
ISO = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")  # also inside names: "_2026-02-10.pdf"
SKIP = ("tools/", "inputs/", "recordings/", "clone/private/", "clone/frames/", "clone/raw/", "clone/evidence/")
TEXT_EXT = {".json", ".js", ".mjs", ".ts", ".py", ".html", ".htm", ".css", ".md", ".txt", ".csv", ".tsv", ".yaml",
            ".yml", ".svg", ".xml"}


def shipped(root: Path, base: Path | None = None, staged: bool = False) -> list[Path]:
    """Text files git would ship under base (default root); staged=True: only those staged (added/changed) there."""
    base = base or root
    cmd = (["diff", "--cached", "--name-only", "--diff-filter=ACMR"] if staged
           else ["ls-files", "--cached", "--others", "--exclude-standard"])
    r = subprocess.run(["git", "-C", str(base), *cmd], capture_output=True, text=True)
    root = base
    try:
        pd = str(json.loads((root / "clone" / "config.json").read_text()).get("personal_data_file") or "")
    except (OSError, ValueError):
        pd = ""
    never = {pd, "clone/personal_data.txt"}  # the personal-data file is the list of real values itself
    return [root / p for p in r.stdout.split() if not p.startswith(SKIP) and p not in never
            and Path(p).suffix.lower() in TEXT_EXT and (root / p).is_file()]


def recorded_dates(root: Path) -> set[_dt.date]:
    out: set[_dt.date] = set()
    for f in (root / "clone" / "frames").glob("*/ocr_words.json"):
        try:
            frames = json.loads(f.read_text()).get("frames", {})
        except (OSError, ValueError):
            continue
        text = "\n".join(" ".join(w[0] for w in ws if isinstance(w, list) and w) for ws in frames.values())
        out |= {p[0] for m in DATE.finditer(text) if (p := _parse_date(m))}
        for m in ISO.finditer(text):
            try:
                out.add(_dt.date(int(m[1]), int(m[2]), int(m[3])))
            except ValueError:
                pass
    return out


def ui_words(root: Path) -> set[str]:
    """Lower-case words of the recordings' interface text (packet checklist items of kind ui)."""
    out: set[str] = set()
    for f in (root / "clone" / "private" / "packets").glob("*/packet.json"):
        try:
            items = json.loads(f.read_text()).get("checklist", [])
        except (OSError, ValueError):
            continue
        out |= {w.lower() for it in items if it.get("kind") == "ui" for w in WORD.findall(str(it.get("text", "")))}
    return out


def safe(mapping: dict, ui: set[str], people: set[str], keep=frozenset()) -> dict:
    """The mapping minus entries that are interface words: a single word the screens show as interface text or a
    common English word (an organisation word "Medical") is never replaced on its own, unless it is a word of a person's
    name in the drafted records (privacy first: a surname "Price" is replaced even where a "Price" column shows); full
    names, IDs, phones, addresses and multi-word organisation names always are. A single dictionary word is replaced
    alone only when it is a person's name word; an organisation's dictionary word alone ("Prescription") is not.
    A term in the keep list (`keep`: carry_over.keep_terms, which keeps no person's name, date, id, phone, email or
    address) is never replaced when its map entry is an organisation/product kind (KEEP_KINDS): a recorded label
    the draft took for an organisation stays as the recording shows it."""
    plain = (ui | COMMON_WORDS) - people
    dic = dictionary()
    kept = set(keep)

    def keep(kind: str, k: str) -> bool:
        if kind in KEEP_KINDS and " ".join(str(k).lower().split()) in kept:
            return False  # a keep term spares an organisation/product entry only, never a name, id, phone, address
        if len(WORD.findall(str(k))) != 1:
            return True  # a full form is replaced everywhere, even one that reads like a label (privacy first)
        w = str(k).lower()
        if w in plain:
            return False
        if kind in PERSON_KINDS:  # privacy first: a drafted person's name word is replaced alone whatever the
            # dictionary says; an English word no drafted person carries ("order" of a misread "Example Order") is not:
            # replaced everywhere it turned "Order History" into a surname and "Run once" into "Run Doe"
            return w in people or not is_word(w, dic)
        # an organisation's generic English word alone ("Prescription") is interface text; organisations are
        # identified by their distinctive words and full forms (else "Prescription" becomes a surrogate in the seed)
        return not (is_word(w, dic) and w not in people)
    maps = {kind: {k: v for k, v in m.items() if keep(kind, k)} for kind, m in mapping.get("maps", {}).items()}
    return {**mapping, "maps": maps}


PERSON_KINDS = {"name", "first", "last", "fullname"}
try:  # carry_over (on the path surrogates set) owns the keep list
    from carry_over import KEEP_KINDS  # noqa: E402
except ImportError:
    KEEP_KINDS = frozenset()  # no keep list without carry_over: nothing is spared


def misread_label(name: str) -> bool:
    """A drafted person name made only of ordinary English words, none of them a common first or last name
    ("Example Once", "Chief Complaint", "Example Order"): most likely an interface line the draft misread as a person.
    Used ONLY to keep such a name's words from being replaced alone everywhere; the full name stays listed and is
    replaced as a whole (a real "Dawn Summers" is never shipped whole)."""
    ws = [w.lower() for w in re.findall(r"[A-Za-z]+", name)]
    dic = dictionary()
    return bool(ws) and bool(dic) and all(is_word(w, dic) and w not in CENSUS for w in ws)


def is_word(w: str, dic: set[str]) -> bool:
    """w is an English word: in the word list as is or by a plural/past/-ing ending (the list has no inflections)."""
    if w in dic:
        return True
    for suf, rep in (("ies", "y"), ("es", ""), ("s", ""), ("ed", ""), ("ed", "e"), ("d", ""), ("ing", ""), ("ing", "e")):
        if w.endswith(suf) and len(w) - len(suf) >= 3 and w[: -len(suf)] + rep in dic:
            return True
    return False


_DICT: set[str] | None = None


def dictionary() -> set[str]:
    """Lower-case English words from the system word list (/usr/share/dict/words; empty where there is none)."""
    global _DICT
    if _DICT is None:
        try:
            _DICT = {w.strip() for w in open("/usr/share/dict/words", errors="replace") if w.strip().islower()}
        except OSError:
            _DICT = set()
    return _DICT


def people_words(root: Path, ui: set[str] | None = None) -> set[str]:
    """Lower-case words of every person's name in the drafted records (prep's pd_draft_records.json)."""
    out: set[str] = set()
    ui = ui or set()
    try:
        recs = json.loads((root / "clone" / "private" / "pd_draft_records.json").read_text())
    except (OSError, ValueError):
        return out
    for rec in recs if isinstance(recs, list) else []:
        for k in ("name", "first", "last", "provider", "staff"):
            v = rec.get(k) if isinstance(rec, dict) else None
            for x in (v if isinstance(v, list) else [v]):
                if isinstance(x, str):
                    ws = {w.lower() for w in WORD.findall(x)}
                    # a drafted "name" every word of which the screens show as interface text ("Example Order") is a
                    # misread label: its words stay interface words (its full form is still replaced everywhere). A
                    # real name made of dictionary words ("Rose Baker") is not interface text and stays a name.
                    if ws and (ws <= ui or misread_label(x)):
                        continue
                    out |= ws
    try:  # a field label ("Phone" of a "Doe, Phone" table line) is no name word: its full form is still replaced
        from carry_over import FIELD_LABELS  # noqa: PLC0415
    except ImportError:
        FIELD_LABELS = set()  # noqa: N806
    return out - FIELD_LABELS


def offset(root: Path, real: set[_dt.date]) -> int:
    """The project's date offset: drawn once at random (secrets), kept in clone/private/date_shift.json (git-ignored,
    never shipped: anyone holding it could undo the shift). It never maps one recorded date onto another, so a second
    scrub leaves already-shifted dates alone (idempotent)."""
    p = root / "clone" / "private" / "date_shift.json"
    try:
        days = json.loads(p.read_text()).get("days")
    except (OSError, ValueError):
        days = None
    cfg_p = root / "clone" / "config.json"
    try:
        cfg = json.loads(cfg_p.read_text())
    except (OSError, ValueError):
        cfg = {}
    if isinstance(cfg.get("date_shift_days"), int):  # a date offset in the shipped config: move it out
        if not isinstance(days, int) or days == 0:
            days = cfg["date_shift_days"]  # the same offset, so dates already shifted stay consistent
        del cfg["date_shift_days"]
        cfg_p.write_text(json.dumps(cfg, indent=1) + "\n")
        print("scrub: date_shift_days moved out of clone/config.json into clone/private/; it is still in earlier "
              "commits: draw a new offset (delete clone/private/date_shift.json, restore the recorded dates) before "
              "any release")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"days": days}) + "\n")
    if not isinstance(days, int) or days == 0:
        sign = 1 if secrets.randbelow(2) else -1
        start = 17 + secrets.randbelow(45)
        for k in [17 + (start - 17 + i) % 45 for i in range(45)] + list(range(62, 400)):  # 17-61 days first
            if not any(d + _dt.timedelta(days=sign * k) in real for d in real):
                break
        days = sign * k
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"days": days}) + "\n")
    return days


def shift(text: str, real: set[_dt.date], days: int) -> tuple[str, int]:
    n = 0
    delta = _dt.timedelta(days=days)

    def via_date(m: re.Match) -> str:
        nonlocal n
        p = _parse_date(m)
        if p and p[0] in real:
            n += 1
            return p[1](p[0] + delta)
        return m.group()

    def via_iso(m: re.Match) -> str:
        nonlocal n
        try:
            d = _dt.date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return m.group()
        if d in real:
            n += 1
            return (d + delta).isoformat()
        return m.group()
    text = DATE.sub(via_date, text)
    return ISO.sub(via_iso, text), n


def scrubber(root: Path):
    """text -> (scrubbed text, recorded dates shifted), with the project's surrogate maps, recorded dates and offset."""
    ui = ui_words(root)
    people = people_words(root, ui)
    try:  # the keep list: one route for a recorded interface term to stay as shown (scrub, privacy_fix, brand_scan)
        from carry_over import keep_terms  # noqa: PLC0415
        keep = keep_terms(root, people)
    except ImportError:
        keep = set()
    maps = [safe(json.loads(p.read_text()), ui, people, keep)
            for p in sorted((root / "clone" / "private").glob("surrogates-*.json"))]
    real = recorded_dates(root)
    days = offset(root, real)
    # interface labels holding a recorded name's word ("Home Phone"): whole phrases from the recordings stay
    protect = recorded_label_phrases(root, {k for mp in maps for k in mp.get("maps", {}).get("name", {})},
                                     [k for mp in maps for kind, m in mp.get("maps", {}).items() if kind != "name"
                                      for k in m])
    protect = frozenset(protect) | frozenset(keep)  # privacy_fix skips a match inside a protected phrase too

    def run(text: str) -> tuple[str, int]:
        for mp in maps:
            text = apply_text(text, mp, protect)[0]
        return shift(text, real, days)
    run.days = days
    run.protect = protect
    return run


LONG_LINE = 400  # characters; a longer line is diffed on words and punctuation, not characters
_TOKENS = re.compile(r"\w+|\s+|[^\w\s]")


def _spans(o: str, n: str) -> list[tuple[int, int]]:
    """[(start, end)] in o of each stretch a rewrite changed (an insertion is an empty stretch). A line over LONG_LINE
    characters is diffed on word/punctuation tokens after its shared head and tail are cut: a character diff of a
    one-line JSON seed is super-quadratic (27 KB took 36 s, 100 KB never finished, and the pre-commit hook stalled)."""
    import difflib  # noqa: PLC0415
    if len(o) <= LONG_LINE and len(n) <= LONG_LINE:
        return [(x1, x2) for t, x1, x2, _, _ in difflib.SequenceMatcher(None, o, n, autojunk=False).get_opcodes()
                if t != "equal"]
    p, m = 0, min(len(o), len(n))
    while p < m and o[p] == n[p]:
        p += 1
    s = 0
    while s < m - p and o[-1 - s] == n[-1 - s]:
        s += 1
    while p > 0 and (o[p - 1].isalnum() or o[p - 1] in "'.-"):  # cut at a token edge, so a word is diffed whole
        p -= 1
    while s > 0 and (o[len(o) - s].isalnum() or o[len(o) - s] in "'.-"):
        s -= 1
    oe, ne = len(o) - s, len(n) - s
    ta = [(t.start() + p, t.end() + p) for t in _TOKENS.finditer(o[p:oe])]
    tb = [t.group() for t in _TOKENS.finditer(n[p:ne])]
    out = []
    for t, i1, i2, _, _ in difflib.SequenceMatcher(None, [o[a:b] for a, b in ta], tb).get_opcodes():
        if t != "equal":
            x = ta[i1][0] if i1 < len(ta) else oe
            out.append((x, ta[i2 - 1][1] if i2 > i1 else x))
    return out


def changes(old: str, new: str) -> list[tuple[int, str]]:
    """[(line, class)] for each value a rewrite replaced: the class of the old text at each changed span (a date,
    phone, email or SSN it falls in, else the word it falls in: an id when it has a digit, an organisation, a name),
    one entry per class per line. Never the value."""
    import difflib  # noqa: PLC0415

    from privacy_fix import ORG_HINT  # noqa: PLC0415
    shapes = (("date", DATE), ("date", ISO), ("phone", PHONE), ("email", EMAIL), ("ssn", SSN))
    a, b = old.split("\n"), new.split("\n")
    out: list[tuple[int, str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        for k in range(i1, i2):
            o, n = a[k], b[j1 + k - i1] if j1 + k - i1 < j2 else ""
            got: list[str] = []
            found = None  # the line's shaped values, found once per line
            for x1, x2 in _spans(o, n):
                x1, x2 = (x1, x2) if x2 > x1 else (max(0, x1 - 1), x1 + 1)
                if found is None:
                    found = [(m.start(), m.end(), c) for c, rx in shapes for m in rx.finditer(o)]
                cls = next((c for s0, e0, c in found if s0 < x2 and e0 > x1), None)
                if cls is None:
                    while x1 > 0 and (o[x1 - 1].isalnum() or o[x1 - 1] in "'.-"):
                        x1 -= 1
                    while x2 < len(o) and (o[x2].isalnum() or o[x2] in "'.-"):
                        x2 += 1
                    w = o[x1:x2]
                    cls = "id" if re.search(r"\d", w) else "organisation" if ORG_HINT.search(w) else "name"
                if cls not in got:
                    got.append(cls)
            out += [(k + 1, c) for c in got]
    return out


def staged_mode(project: Path, wt: Path) -> int:
    """scrub.py --staged PROJECT WORKTREE (run by the pre-commit hook before the personal-data scan): replace every
    real value in the staged text files of WORKTREE with its surrogate and shift recorded dates, using PROJECT's
    git-ignored surrogate map and offset. Each rewritten file is written to the working tree AND staged, so after the
    commit disk == index == HEAD (an agent saw a committed value it never wrote and chased it for 7 minutes).
    Prints one line per replaced value, `bench-clone: scrub: <file>:<line>: recorded <class> replaced`, then one
    summary line; never a value. Exit 0 always: the scan that follows decides whether the commit goes through."""
    if not (project / "clone" / "private").is_dir():
        return 0
    paths = shipped(project, wt, staged=True)
    if not paths:
        return 0
    before = {}
    for f in paths:
        try:
            before[f] = f.read_text()
        except (OSError, UnicodeDecodeError):
            pass
    # the map, the date offset, and every listed term or recorded value the gates would still report
    from privacy_fix import fix  # noqa: PLC0415
    try:
        changed, n = fix(project, paths)
    except Exception as e:  # noqa: BLE001 - the scans that follow still decide; never block on the fixer itself
        print(f"bench-clone: privacy_fix did not run ({type(e).__name__}); the scan decides", file=sys.stderr)
        return 0
    if changed:
        for f in changed:  # fix() wrote each file on disk; `git add` below stages that same text
            rel = f.relative_to(wt).as_posix() if f.is_relative_to(wt) else f.name
            for ln, cls in changes(before.get(f, ""), f.read_text()):
                print(f"bench-clone: scrub: {rel}:{ln}: recorded {cls} replaced", file=sys.stderr)
        subprocess.run(["git", "-C", str(wt), "add", "--", *map(str, changed)], check=False)
        print(f"bench-clone: replaced recorded personal data with surrogates in {len(changed)} staged file(s)"
              f" ({n} value(s) beyond the map); the files on disk hold the same text as the commit. If a script or "
              "the server writes one of these values, change it there too", file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__, file=sys.stderr)
        return 0 if argv else 2
    if argv[0].startswith("-") and argv[0] != "--staged":
        print(f"scrub.py: unknown option {argv[0]} (usage: scrub.py PROJECT [PATH ...])", file=sys.stderr)
        return 2
    if argv[0] == "--staged":  # the pre-commit hook: scrub the staged files of worktree W, re-stage, one line
        return staged_mode(Path(argv[1]).resolve(), Path(argv[2]).resolve())
    root = Path(argv[0]).resolve()
    paths = [Path(p).resolve() for p in argv[1:]] or shipped(root)
    scrub = scrubber(root)
    changed = shifted = 0
    for f in paths:
        try:
            text = f.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        new, k = scrub(text)
        if new != text:
            f.write_text(new)
            changed, shifted = changed + 1, shifted + k
            print(f"scrub: {f.relative_to(root)}: changed ({k} recorded date(s) shifted)")
    print(f"scrub: {changed} of {len(paths)} file(s) changed, {shifted} recorded date(s) shifted {scrub.days:+d} days")
    scan = subprocess.run([sys.executable, str(PLUGIN / "skills" / "verify-benchmark" / "scripts" / "deid_scan.py"),
                           *map(str, paths)], cwd=root, capture_output=True, text=True)
    left = [ln for ln in scan.stdout.splitlines() if ln.startswith(("RED", "RESULT"))]
    print("\n".join(left[:20] + ([f"... {len(left) - 20} more"] if len(left) > 20 else [])))
    return scan.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
