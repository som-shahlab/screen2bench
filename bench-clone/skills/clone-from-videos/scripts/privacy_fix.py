#!/usr/bin/env python3
"""privacy_fix.py PROJECT [PATH ...]: replace every recorded value left in the clone's files with a consistent
surrogate, in place, so no one hunts for values by hand.

Per file: scrub.py's pass first (the surrogate map and the project's date offset), then every match the two gates
would still report is replaced where it stands:
  - deid_scan's personal-data terms (also near-miss spellings), by the shape of the matched text;
  - carry_over's recorded values nobody listed (IDs, phones, dates, addresses, names, organisations), by kind.
The same real value gets the same surrogate in every file and every later run (the new pairs are kept in the
git-ignored clone/private/surrogates-autofix.json, which scrub.py applies from then on). Up to 3 rounds per file.
Prints counts only, never a value. The pre-commit hook runs it on the staged files (scrub.py --staged), so a build
never sees a refused commit for a value the scripts can replace; what is left is a match inside encoded text.
Exit 0 always: the scans decide.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
for d in (PLUGIN / "skills" / "build-environment" / "scripts", PLUGIN / "skills" / "verify-benchmark" / "scripts", HERE):
    sys.path.insert(0, str(d))
import datetime as _dt  # noqa: E402

from bench_common import BenchError, Log, load_config  # noqa: E402
from surrogates import EMAIL, PHONE, SSN, Surrogates, _avoid_terms, protected_spans, shift_text  # noqa: E402

ORG_HINT = re.compile(r"\b(medical|health|healthcare|clinic|hospital|supply|supplies|mobility|pharmacy|insurance|"
                      r"plan|group|associates|center|centre|services|care|inc|llc|corp|company|labs?|orthotics?|"
                      r"prosthetics?|equipment|partners|network|foundation|institute)\b", re.I)
AUTOFIX = "surrogates-autofix.json"


def surrogates(root: Path, cfg: dict) -> Surrogates:
    """A generator that continues the project's maps: same seed, every pair already made kept, so a value replaced
    here gets the surrogate scrub.py would give it, and a new value never takes a surrogate already in use."""
    priv = root / "clone" / "private"
    maps = [json.loads(p.read_text()) for p in sorted(priv.glob("surrogates-*.json")) if p.name != AUTOFIX]
    auto = priv / AUTOFIX
    seed = next((m.get("seed") for m in maps if m.get("seed") is not None), None)
    if seed is None:
        seed = json.loads(auto.read_text()).get("seed", 0) if auto.is_file() else 0
    try:
        ref = _dt.date.fromisoformat(str(cfg.get("clock"))[:10])
    except ValueError:
        ref = _dt.date.today()
    s = Surrogates(int(seed), ref, avoid=_avoid_terms(root, cfg))
    for m in maps + ([json.loads(auto.read_text())] if auto.is_file() else []):
        for kind, pairs in (m.get("maps") or {}).items():
            if kind in s.maps:
                s.maps[kind].update(pairs)
                s.used[kind] |= {str(v) for v in pairs.values()}
    s.real_tokens = {k.lower() for k in s.maps["name"]}
    s.real_ids = {str(k) for k in s.maps["id"]}
    return s


def by_shape(s: Surrogates, val: str) -> str:
    if PHONE.fullmatch(val.strip()):
        return s.phone(val)
    if SSN.fullmatch(val.strip()):
        return s.ssn(val)
    if EMAIL.fullmatch(val.strip()):
        return s.email(val, None, None)
    if re.search(r"\d", val):
        return s.ident(val)
    if ORG_HINT.search(val):
        return s.org(val)
    return s.name(val)


def by_kind(s: Surrogates, kind: str, val: str, days: int) -> str:
    if kind == "date":
        new = shift_text(val, days)[0]
        return new if new != val else s.ident(val)
    if kind == "address":
        return s.street(val) if re.match(r"\d", val.strip()) else s.org_words(val)
    if kind == "organisation":
        return s.org(val)
    if kind == "name":
        return s.name(val)
    if kind in ("zip", "zip5"):
        return s.zip(val)
    return by_shape(s, val)


def apply_spans(line: str, spans: list[tuple[int, int, str]], fn) -> str:
    """Replace non-overlapping spans (start, end, kind) right to left; on overlap the earlier, longer span wins."""
    keep, end = [], -1
    for a, b, kind in sorted(spans, key=lambda x: (x[0], -(x[1] - x[0]))):
        if a >= end:
            keep.append((a, b, kind))
            end = b
    for a, b, kind in reversed(keep):
        new = fn(kind, line[a:b])
        if new and new != line[a:b]:
            line = line[:a] + new + line[b:]
    return line


def fix(root: Path, paths: list[Path], log: Log | None = None) -> tuple[list[Path], int]:
    """(changed files, values replaced). Never prints a value."""
    import carry_over  # noqa: PLC0415 - heavy; only when a fix runs
    from deid_scan import load_terms  # noqa: PLC0415
    from scrub import COMMON_WORDS, dictionary, is_word, people_words, scrubber, ui_words  # noqa: PLC0415
    cfg = load_config(root)
    log = log or Log(root, "privacy_fix")
    scrub = scrubber(root)
    s = surrogates(root, cfg)
    pd = cfg.get("personal_data_file")
    terms = load_terms(root / pd) if pd and str(pd).lower() != "none" and (root / pd).is_file() else None
    files = [p for p in paths if p.is_file()]
    try:
        ns = carry_over.prepare(root, cfg, log, None, files)
        carry = ns.terms
    except (BenchError, SystemExit):
        carry = None  # no frames: the listed terms and the map still apply
    changed, n = [], 0
    ui = ui_words(root)
    people, dic = people_words(root, ui), dictionary()

    def lone_word(val: str) -> bool:
        """A listed term matched as one ordinary English word no drafted person carries: interface text. deid_scan
        reports a listed name's single words, so "once" of a misread "Example Once" was replaced in the template's
        server.py at the very first commit; scrub.safe keeps the same words out of the surrogate map."""
        w = val.strip().lower()
        return w.isalpha() and w not in people and (w in ui or w in COMMON_WORDS or is_word(w, dic))

    def repl(kind: str, val: str) -> str:
        nonlocal n
        new = by_kind(s, kind, val, scrub.days) if kind != "term" else by_shape(s, val)
        n += new != val
        return new

    for f in files:
        try:
            text = f.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        new, _ = scrub(text)
        for _round in range(3):
            lines = new.split("\n")
            out = []
            for ln in lines:
                spans = []
                if terms is not None:
                    spans += [(a, b, "term") for _, a, b, _ in terms.find(ln) if a >= 0 and not lone_word(ln[a:b])]
                if carry is not None:
                    spans += [(a, b, carry.labels[tl].split()[0]) for tl, a, b, _ in carry.find(ln) if a >= 0]
                keep = protected_spans(ln, scrub.protect) if spans else []  # "Home Phone" stays a label
                spans = [(a, b, k) for a, b, k in spans if not any(x <= a and b <= y for x, y in keep)]
                out.append(apply_spans(ln, spans, repl) if spans else ln)
            nxt = "\n".join(out)
            if nxt == new:
                break
            new = nxt
        if new != text:
            f.write_text(new)
            changed.append(f)
    priv = root / "clone" / "private"
    if n and priv.is_dir():
        (priv / AUTOFIX).write_text(json.dumps(s.mapping(), indent=1) + "\n")
    return changed, n


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__, file=sys.stderr)
        return 0 if argv else 2
    root = Path(argv[0]).resolve()
    from scrub import shipped  # noqa: PLC0415
    paths = [Path(p).resolve() for p in argv[1:]] or shipped(root)
    changed, n = fix(root, paths)
    print(f"privacy_fix: {n} value(s) replaced in {len(changed)} of {len(paths)} file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
