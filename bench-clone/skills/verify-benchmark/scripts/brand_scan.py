"""Brand scan: no real company, plan or product name may appear in anything that ships.

Usage (from the clone project):
  python3 brand_scan.py [PATH ...]

deid_scan.py finds the people and IDs the recordings show; this finds the organisations: a payer, PBM, EHR or portal
vendor, clearinghouse, equipment maker or product, or national health system, whether copied from a frame or invented for
seed data from the build agent's own knowledge. The names come from brands.txt beside this script (the plugin ships
it with no names) and the project's clone/private/brands.txt (one per line, `#` comments), which each run first
drafts from the recordings: every organisation and vendor/product
term prep put in clone/private/pd_draft.json is added to it (never shipped). With no names at all the scan is GREEN.
served_scan.py (privacy_gate's rendered_text step) matches the same names on the served pages.
What is scanned: with no PATH, deid_scan's default file set (every git-tracked or untracked-not-ignored file; outside
a git repo, everything under clone/), minus what never ships (deid_scan's never-ship paths: clone/frames, clone/raw,
clone/private, inputs, clone/evidence, videos, ocr.json; and recordings/, .trash/, clone/.cache, the personal-data
file). With PATHs: every file under them. The plugin's replay tools copied into tools/ ship, so they are scanned.
Binary files and images are not read. Each file's path is matched too.
Matching: case-insensitive whole words. The words of a listed name may be joined by nothing or by up to 3 of
space _ - . & ' / +  ("North Wind" = northwind, north_wind). Each text is also read as deid_scan.norm_views()
rewrites it (string concatenation joined, tags between text runs dropped, identifiers split into words), and in that
identifier view a camelCase name also matches split at its humps (northwindPlanId for a listed NorthWind).
The keep list (clone/carry_over_allow.txt) never clears a brand: it ships, so a kept name would ship with it. A drafted
name that is recorded interface text, not a company or product, is dropped in clone/private/brands.txt (never shipped)
by writing it as `#- <name>`; the drafting then leaves it out. A drop is honoured only when prep drafted the name as an
organisation (never a vendor or product) and a recording frame's OCR shows it on a short line (a label of at most 4
words); each honoured drop is a `WARN brand drop honoured: clone/private/brands.txt line N` line (privacy_gate shows
it, for the phi-reviewer to confirm). Any other drop is ignored: the name stays a brand (a `note:` line says so).
Output on RED: one `fix:` line first (privacy_gate.sh shows a check's first 8 RED/fix lines), then
`RED <file>:<line> brand` per line holding a name and `RED <path with the name as ***> brand (file path)`; always a
last `RESULT: GREEN|RED`; exit 0 only on GREEN. The matched name is never printed.
"""
from __future__ import annotations

import argparse
import bisect
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import BenchError, _git, find_root, load_config  # noqa: E402
from deid_scan import (IDENT, IDENT_SPLIT, IMAGE_EXT, NOT_SHIPPED, OFFICE_EXT, SAFE_BINARY_EXT, VIDEO_EXT,  # noqa: E402
                       as_text, default_files, expand, never_ship, norm_views, scope_problems)

BRANDS = Path(__file__).resolve().parent / "brands.txt"
SKIP_EXT = IMAGE_EXT | OFFICE_EXT | SAFE_BINARY_EXT | VIDEO_EXT | {".pdf", ".gz", ".zip"}
SEP = r"[ \t_.&'/+-]{0,3}"
FIX = ("fix: a real company or product name ships: replace it with a made-up name (surrogates.py org for "
       "organisations); for a recorded one, add it to clone/personal_data.txt so the commit hook replaces it")


def load_brands(path: Path = BRANDS) -> list[str]:
    return [ln.strip() for ln in path.read_text().splitlines() if ln.strip() and not ln.lstrip().startswith("#")]


def project_brands(root: Path) -> list[str]:
    """The project's own list (clone/private never ships): the user's names and the drafted ones (draft_brands)."""
    p = root / "clone" / "private" / "brands.txt"
    return load_brands(p) if p.is_file() else []


DRAFT_CATS = ("organisations", "vendors and products")
DRAFT_HEAD = ("# Drafted by brand_scan.py from prep's clone/private/pd_draft.json: the organisations, payers, vendors and "
              "products the recordings show.\n# Never shipped (clone/private). A drafted organisation that is recorded "
              "interface text (a label a frame shows), not a company: write it as `#- <name>`\n# (honoured only then; "
              "a vendor or product is never dropped; deleting a line does not last: the next scan drafts it again). "
              "The keep list never clears a brand.\n")


def dropped(root: Path) -> set[str]:
    """Drafted names the build marked as not a brand (`#- <name>` in clone/private/brands.txt), lower case, folded."""
    p = root / "clone" / "private" / "brands.txt"
    lines = p.read_text(errors="replace").splitlines() if p.is_file() else []
    return {" ".join(ln[2:].lower().split()) for ln in lines if ln.startswith("#- ") and ln[2:].strip()}


LABEL_WORDS = 4  # a recorded interface label: an OCR line of at most this many words holding the dropped name


def _fold(s: str) -> str:
    return " ".join(s.lower().split())


def drops(root: Path) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """([(line, name)] honoured, [(line, name)] ignored) of the `#- <name>` lines in clone/private/brands.txt. A drop is
    self-certified, so it is honoured only for a name prep drafted as an organisation (pd_draft.json; never a vendor or
    product) that a recording frame's OCR shows on a line of at most LABEL_WORDS words (an interface label)."""
    p = root / "clone" / "private" / "brands.txt"
    lines = p.read_text(errors="replace").splitlines() if p.is_file() else []
    try:
        draft = json.loads((root / "clone" / "private" / "pd_draft.json").read_text())
    except (OSError, ValueError):
        draft = {}
    orgs = {_fold(t) for t, e in (draft.items() if isinstance(draft, dict) else [])
            if isinstance(e, dict) and e.get("category") == "organisations"}
    labels = []
    for f in sorted((root / "clone" / "frames").glob("*/ocr.json")):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        labels += [_fold(ln) for v in (d.values() if isinstance(d, dict) else []) for ln in str(v).splitlines()
                   if 0 < len(ln.split()) <= LABEL_WORDS]
    ok, bad = [], []
    for n, ln in enumerate(lines, 1):
        if not (ln.startswith("#- ") and ln[2:].strip()):
            continue
        name = _fold(ln[2:])
        rx = re.compile(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])")
        good = name in orgs and len(name.split()) <= LABEL_WORDS and any(rx.search(lb) for lb in labels)
        (ok if good else bad).append((n, ln[2:].strip()))
    return ok, bad


def draft_brands(root: Path) -> int:
    """Add every organisation and vendor/product term prep drafted from the recordings (pd_draft.json, not the
    review-only ones) to clone/private/brands.txt; the number added. A project without clone/private: 0."""
    priv = root / "clone" / "private"
    try:
        draft = json.loads((priv / "pd_draft.json").read_text())
    except (OSError, ValueError):
        return 0
    terms = [t.strip() for t, e in (draft.items() if isinstance(draft, dict) else [])
             if isinstance(e, dict) and e.get("category") in DRAFT_CATS and not e.get("review")
             and len(t.strip()) >= 4 and re.search(r"[A-Za-z]", t)]
    f = priv / "brands.txt"
    have = {" ".join(n.lower().split()) for n in project_brands(root)} | dropped(root)
    new = [t for t in dict.fromkeys(terms) if " ".join(t.lower().split()) not in have]
    if new:
        old = f.read_text() if f.is_file() else DRAFT_HEAD
        f.write_text(old + ("" if old.endswith("\n") else "\n") + "\n".join(new) + "\n")
    return len(new)


def all_brands(root: Path) -> list[str]:
    """Every name to check: the plugin's list and the project's (drafted first), and every drop not honoured (drops).
    The keep list never clears one."""
    draft_brands(root)
    return list(dict.fromkeys(load_brands() + project_brands(root) + [t for _, t in drops(root)[1]]))


def _pattern(names: list[str], humps: bool) -> re.Pattern:
    """One regex for every name: its words joined by SEP; with humps, each camelCase word split at its humps too."""
    alts = set()
    for n in names:
        words = re.findall(r"[A-Za-z0-9]+", n)
        if humps:
            words = [h for w in words for h in IDENT_SPLIT.sub(" ", w).split()]
        if words:
            alts.add(SEP.join(re.escape(w) for w in words))
    body = "|".join(sorted(alts, key=len, reverse=True))
    return re.compile(rf"(?<![A-Za-z0-9])(?:{body})(?![A-Za-z0-9])", re.IGNORECASE)


class Matcher:
    def __init__(self, names: list[str]):
        self.whole = _pattern(names, humps=False)  # the name as written, humps glued
        self.split = _pattern(names, humps=True)   # inside identifiers split into words

    def lines(self, text: str) -> set[int]:
        """1-based numbers of the lines that hold a name, in the text itself or any of its rewritten views."""
        hits: set[int] = set()

        def scan(rx: re.Pattern, t: str) -> None:
            starts = [0] + [m.end() for m in re.finditer("\n", t)]
            for m in rx.finditer(t):
                hits.add(bisect.bisect_right(starts, m.start()))
        scan(self.whole, text)
        for v in norm_views(text):
            scan(self.whole, v)
        idents = "\n".join(" | ".join(w for t in IDENT.findall(ln) if (w := IDENT_SPLIT.sub(" ", t)) != t)
                           for ln in text.split("\n"))
        if idents.strip(" |\n"):
            scan(self.split, idents)
        return hits

    def mask_path(self, rel: str) -> str | None:
        """The path with each name in it as ***, or None when it holds none."""
        segs = []
        for s in rel.split("/"):
            w = self.whole.sub("***", s)
            if w == s and self.split.search(IDENT_SPLIT.sub(" ", s)):
                w = "***" + Path(s).suffix  # a name split across humps: the whole segment
            segs.append(w)
        out = "/".join(segs)
        return out if out != rel else None


def shipped(root: Path, paths: list[Path], skip: set[Path]) -> list[Path]:
    """The PATHs' files, or what ships: deid_scan's default set minus never-ship and local-only material."""
    if paths:
        files = expand([p.resolve() for p in paths])
    else:
        rroot = root.resolve()
        files = []
        for f in default_files(root, never_ship_checked=True):
            rel = f.resolve().relative_to(rroot).as_posix() if f.resolve().is_relative_to(rroot) else f.as_posix()
            if never_ship(rel, None) or rel.startswith(NOT_SHIPPED):
                continue
            files.append(f)
    return [f for f in files if f.resolve() not in skip]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("paths", nargs="*", type=Path)
    a = ap.parse_args()
    try:
        root = find_root()
        cfg = load_config(root)
    except BenchError:  # a plain project without clone/config.json: the git repository it is run in
        root, cfg = Path(_git(Path.cwd(), "rev-parse", "--show-toplevel") or Path.cwd()), {}
    skip = {BRANDS}
    pd = cfg.get("personal_data_file")
    if pd and str(pd).lower() != "none":
        skip.add((root / pd).resolve())
    names = all_brands(root)
    ok, bad = drops(root)
    for n, _ in ok:  # never the name: the line, for the phi-reviewer to read in clone/private/brands.txt
        print(f"WARN brand drop honoured: clone/private/brands.txt line {n} (an organisation the recordings show as a "
              "label): the phi-reviewer confirms it is interface text, not a company the clone names")
    for n, _ in bad:
        print(f"note: brand drop ignored: clone/private/brands.txt line {n}: a drop clears only a drafted organisation "
              f"that a recording frame shows as a label of at most {LABEL_WORDS} words; the name stays a brand")
    if not names:
        print("RESULT: GREEN (no organisation names listed; names the recordings show are checked through the "
              "personal-data file)")
        return 0
    n_names, m = len(names), Matcher(names)
    rroot = root.resolve()
    red, n_files, files_hit = [], 0, set()
    try:
        files = shipped(root, a.paths, skip)
    except BenchError as e:
        print(f"RESULT: ERROR — {e}")
        return 2
    for f in files:
        r = f.resolve()
        rel = r.relative_to(rroot).as_posix() if r.is_relative_to(rroot) else str(f)
        masked = m.mask_path(rel)
        if masked:
            red.append(f"{masked} brand (file path)")
            files_hit.add(rel)
        if f.suffix.lower() in SKIP_EXT or f.is_symlink():
            continue
        try:
            text = as_text(f.name, f.read_bytes())
        except OSError:
            continue
        if text is None:
            continue
        n_files += 1
        for n in sorted(m.lines(text)):
            red.append(f"{(masked or rel)}:{n} brand")
            files_hit.add(rel)
    if not a.paths:
        red += scope_problems(root, n_files)
    if red:
        print(FIX)
        for r_ in red:
            print(f"RED {r_}")
        print(f"RESULT: RED — {len(red)} problem(s) in {len(files_hit)} file(s) ({n_names} names checked)")
        return 1
    print(f"RESULT: GREEN — no real brand name in {n_files} file(s) ({n_names} names checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
