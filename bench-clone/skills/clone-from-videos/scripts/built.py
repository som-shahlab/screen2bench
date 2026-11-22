#!/usr/bin/env python3
"""built.py: which recorded screen types a clone has BUILT, judged from what the clone renders (reach.py RED-lines a
listed screen no click reaches on its own).

A type counts as built when ONE page state an agent reaches from `/` by clicks (reach.py's click-through: the rows and
controls on the first 1280x720 screen), or a listed route rendered directly (reach.py's render pass), shows at least
BUILT_SHARE of the type's recorded interface strings, and every listed screen of the type draws at least
SCREEN_SHARE of its own recorded strings at its listed route (screen_shares).
A screens.md line or a route that opens a near-empty page counts nothing. The rule is fixed, not tuned to a build:
BUILT_SHARE is the plan's 50%; recorded strings are the brief's per-screen `ui` lines minus the shared chrome (the lines
on max(3, n/2)+ screens, as brief.py computes them: a page that draws only the shell would pass chrome-heavy types),
minus strings under 3 characters or with a digit (OCR noise and record values a clone's seed rightly changes).
A dialog type (brief.py flags it: it keeps its parent's text and adds its own block) counts its own strings only (its
parent's dropped), and only inside a dialog child; built as its own route instead, it is not built (`as_route`).
reach.py writes the verdict to clone/evidence/built-<HEAD>.json: {"head", "types": {Tnn: {"built", "share"}},
"all_built"}; holds and DONE read that file, never a fresh reach walk.
Reach adds the key "visibility" (merge): {"screens": {sid: {"class": visible | below the fold | deep |
gated | unreached, "needs": [fold, row, typing], "route"}}, "fix_first": [{"sids", "route", "types", "n", "parts",
"fold": {"page", "y", "label", "recorded": above|later|none, "recorded_y"} | null, "workflow", "red", "line"}] (top 3,
ranked), "fix_first_line": the "RED Fix first: ..." line reach printed last ("" when none)[, "timed": true: a walk
the time limit cut is not classed]}.
"""
from __future__ import annotations

import json
import re
import subprocess
from collections import Counter
from pathlib import Path

BUILT_SHARE = 0.5


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())).strip()


def checkable(s: str) -> bool:
    return len(s) >= 3 and not re.search(r"\d", s)


def type_strings(screens: list[dict], types: dict[str, dict]) -> dict[str, set[str]]:
    """{type: its recorded strings to find}, normalised; a dialog type's minus its parent screen's."""
    by = {s["id"]: s for s in screens}
    n = len(screens)
    df = Counter(u for s in screens for u in {norm(x) for x in s["ui"]})
    shared = {u for u, c in df.items() if n >= 4 and c >= max(3, n // 2)}
    out = {}
    for t, v in types.items():
        own = {norm(u) for sid in v["screens"] if sid in by for u in by[sid]["ui"]}
        parent = v.get("dialog")
        if parent and parent in by:
            own -= {norm(u) for u in by[parent]["ui"]}
        out[t] = {u for u in own - shared if checkable(u)}
    return out


SCREEN_SHARE = 0.5  # of a listed screen's own recorded strings, the share its route must draw


def judge(tstr: dict[str, set[str]], states: list[dict], dialogs: set[str] = frozenset()) -> dict[str, dict]:
    """Per type {"built", "share", "route", "as_route"} from reach walk states [{"shape", "text", "kind": page|tab|dialog,
    "agent": bool}]; only agent states count, and each state on its own (no union of the records and tabs under
    one route shape, which let a shape stand in for screens no single page drew). A dialog type is judged in dialog
    states only (its parent's strings are dropped by type_strings)."""
    pool = [(st["shape"], st.get("kind") or "page", " " + norm(st.get("text") or "") + " ")
            for st in states if st.get("agent")]

    def frac(ss: set[str], text: str) -> float:
        return sum(f" {u} " in text for u in ss) / len(ss) if ss else 0.0
    out = {}
    for t, ss in tstr.items():
        if not ss:  # nothing checkable recorded: not judged, never held against the build
            out[t] = {"built": True, "share": 1.0, "route": None, "as_route": False}
            continue
        dlg = t in dialogs
        share, route = max(((frac(ss, x), shp) for shp, k, x in pool if (k == "dialog") == dlg or not dlg),
                           default=(0.0, None))
        ok = share >= BUILT_SHARE
        as_route = dlg and not ok and any(frac(ss, x) >= BUILT_SHARE for _, k, x in pool if k != "dialog")
        out[t] = {"built": ok, "share": round(share, 3), "route": route, "as_route": as_route}
    return out


def screen_strings(screens: list[dict]) -> dict[str, set[str]]:
    """{screen id: its recorded strings minus the shared chrome (as type_strings), normalised}."""
    n = len(screens)
    df = Counter(u for s in screens for u in {norm(x) for x in s["ui"]})
    shared = {u for u, c in df.items() if n >= 4 and c >= max(3, n // 2)}
    return {s["id"]: {u for u in {norm(x) for x in s["ui"]} - shared if checkable(u)} for s in screens}


def screen_shares(sstr: dict[str, set[str]], drawn: dict[str, str | list[str]],
                  skip: set[str] = frozenset()) -> dict[str, float]:
    """Every listed screen must draw its own recorded content at its own route: one route that lists several recorded
    screens (a record's other tabs among them) but draws only part of some leaves those screens as empty shells
    nobody can use: {screen id: share of its own recorded strings its listed route draws}, for each screen whose
    route the direct render drew (`drawn`: {sid: page text, or the texts of every state drawn at that route, judged
    at the best}), dialogs and screens with no strings left out."""
    out = {}
    for sid, texts in drawn.items():
        ss = sstr.get(sid) or set()
        if sid in skip or not ss:
            continue
        best = 0.0
        for text in [texts] if isinstance(texts, str) else texts:
            t = " " + norm(text) + " "
            best = max(best, sum(f" {u} " in t for u in ss) / len(ss))
        out[sid] = round(best, 3)
    return out


def not_built_reason(v: dict | None, routes: list[str]) -> str:
    """Why a type that has code is not yet counted as built, from its verdict and its screens.md routes: its route
    has a `:param` (no concrete URL to open), no reach walk yet, not reached by clicks, or it renders under
    BUILT_SHARE of its recorded text (thin listed screens included)."""
    if any(":" in r for r in routes):
        return "route has :param"
    if not isinstance(v, dict):
        return "no reach walk yet"
    if v.get("thin") or (not v.get("built") and float(v.get("share") or 0) > 0):
        return "renders < half its text"
    if not v.get("built"):
        return "not reached"
    return "its files hold none of its recorded strings"


def head(root: Path) -> str:
    r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, timeout=30)
    return r.stdout.strip() if r.returncode == 0 else "nohead"


def write(root: Path, verdict: dict[str, dict], sha: str | None = None, timed: bool = False,
          rendered: set[str] = frozenset()) -> Path:
    sha = sha or head(root)
    doc = {"head": sha, "types": {t: {"built": bool(v["built"]), "share": float(v["share"]),
                                      **({"thin": v["thin"]} if v.get("thin") else {})}
                                  for t, v in sorted(verdict.items())},
           "all_built": all(v["built"] for v in verdict.values()),
           "timed": bool(timed),  # the walk hit its time limit, so a type it did not find may be unreached
           "rendered": sorted(rendered)}  # types whose listed route the direct render drew: never "unreached"
    p = root / "clone" / "evidence" / f"built-{sha}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=1) + "\n")
    return p


def merge(root: Path, sha: str | None, name: str, data) -> Path:
    """Adds one key to clone/evidence/built-<sha>.json (written by write() first; a missing file starts empty)."""
    sha = sha or head(root)
    p = root / "clone" / "evidence" / f"built-{sha}.json"
    try:
        doc = json.loads(p.read_text())
    except (OSError, ValueError):
        doc = {"head": sha}
    doc[name] = data
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=1) + "\n")
    return p
