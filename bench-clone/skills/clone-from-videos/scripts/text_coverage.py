#!/usr/bin/env python3
"""text_coverage.py PROJECT [--packets DIR] [--json]: which recorded interface text the clone's code lacks. $0, seconds.

The other direction from check_ui_text.py (which flags text the clone invented): for each screen packet, every
checklist item of kind "ui" (headings, labels, tabs, buttons, column headers, empty states the recording shows; data is
already masked) is looked up in the files the clone ships (git; not tools/, inputs, recordings, or clone/ other than
clone/tasks/), case, punctuation
and HTML escapes ignored, the last word allowed to be a prefix (OCR cuts words at a frame edge). Prints the coverage
and, worst screen first, the strings no file has, so one fix round can add them where the screen shows them.
WARN only (OCR noise and text the recording shows only in passing make 100% unnecessary); never prints data values.
"""
from __future__ import annotations

import html
import json
import re
import subprocess
import sys
from pathlib import Path

SHORT = set("a i an as at be by do go if in is it me my no of on or so to up us we id ok".split())

SKIP = ("tools/", "inputs/", "recordings/")
EXT = {".js", ".mjs", ".html", ".htm", ".css", ".py", ".json", ".txt", ".md", ".svg"}
WORD = re.compile(r"[a-z0-9]+")
# WARN under this share of the recorded text the frames show; OCR noise counts as missing, so the bar stays well
# under 1
WARN_BELOW = 0.7


def norm(s: str) -> str:
    s = html.unescape(re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), s))
    return " ".join(WORD.findall(s.lower()))


def haystack(root: Path) -> str:
    r = subprocess.run(["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
                       capture_output=True, text=True)
    files = [root / p for p in r.stdout.split() if Path(p).suffix in EXT and not p.startswith(SKIP)
             and (not p.startswith("clone/") or p.startswith("clone/tasks/"))]
    parts = []
    for f in files:
        try:
            parts.append(norm(f.read_text(errors="replace")))
        except OSError:
            continue
    return " " + " | ".join(parts) + " "


def worded(text: str) -> bool:
    """OCR noise out: every word 3+ letters, a number or a common short word, and at least one 3+ letter word ("SG",
    "v Save", "= Qx" stay off the list a builder works through)."""
    words = norm(text).split()
    return any(len(w) >= 3 and w.isalpha() for w in words) and \
        all(w.isdigit() or len(w) >= 3 or w in SHORT for w in words)


def private_terms(root: Path) -> list[str]:
    """Normalised personal-data terms: the confirmed file (config personal_data_file, what the scrub reads) plus the
    draft's active entries (clone/private/pd_draft.json, not those marked for review). prep masks people as <PD> in
    packets, but an organisation name can stay in a "ui" checklist string (one build: 3 of 1,647), and the
    coverage list and the brief would ask the build to copy it."""
    terms = []
    try:
        cfg = json.loads((root / "clone" / "config.json").read_text())
        terms += [ln.strip() for ln in (root / cfg["personal_data_file"]).read_text().splitlines()
                  if ln.strip() and not ln.strip().startswith("#")]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        d = json.loads((root / "clone" / "private" / "pd_draft.json").read_text())
        terms += [k for k, v in d.items() if not (isinstance(v, dict) and v.get("review"))]
    except (OSError, ValueError, AttributeError):
        pass
    return sorted({t for k in terms if (t := norm(k))})


def holds_private(text: str, private: list[str]) -> bool:
    """True when the text contains a private term as whole words."""
    s = f" {norm(text)} "
    return any(f" {t} " in s for t in private)


def wanted(packets: Path, private: list[str] | None = None) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for p in sorted(packets.glob("*/packet.json")):
        try:
            items = json.loads(p.read_text()).get("checklist", [])
        except (OSError, ValueError):
            continue
        texts = [str(i.get("text", "")) for i in items if i.get("kind") == "ui" and "<PD>" not in str(i.get("text", ""))]
        keep = [t for t in dict.fromkeys(texts) if worded(t) and not holds_private(t, private or [])]
        if keep:
            out[p.parent.name] = keep
    return out


def found(text: str, hay: str) -> bool:
    words = norm(text).split()
    if not words:
        return True
    rx = r"(?<![a-z0-9])" + "".join(re.escape(w) + " " for w in words[:-1]) + re.escape(words[-1])  # last: prefix
    return re.search(rx, hay) is not None


def rendered(texts: list[str], page_text: str) -> dict:
    """How much of one screen's recorded interface text its rendered page shows (quick_check's stub check reads
    the page, not the code: a string that sits in a file the route never draws does not count)."""
    hay = " " + norm(page_text) + " "
    miss = [t for t in texts if not found(t, hay)]
    return {"total": len(texts), "missing": miss, "coverage": round(1 - len(miss) / len(texts), 3) if texts else 1.0}


def coverage(root: Path, packets: Path) -> dict:
    hay, per = haystack(root), {}
    for sid, texts in wanted(packets, private_terms(root)).items():
        miss = [t for t in texts if not found(t, hay)]
        per[sid] = {"total": len(texts), "missing": miss}
    total = sum(v["total"] for v in per.values())
    got = total - sum(len(v["missing"]) for v in per.values())
    return {"found": got, "total": total, "coverage": round(got / total, 3) if total else 1.0, "screens": per}


def main(argv: list[str]) -> int:
    if not argv or argv[0].startswith("-"):
        print(__doc__, file=sys.stderr)
        return 2
    root = Path(argv[0]).resolve()
    packets = Path(argv[argv.index("--packets") + 1]) if "--packets" in argv else root / "clone" / "private" / "packets"
    res = coverage(root, packets)
    if "--json" in argv:
        print(json.dumps(res, indent=1))
        return 0
    verdict = "WARN" if res["coverage"] < WARN_BELOW else "OK"
    print(f"text_coverage: {verdict} {res['found']}/{res['total']} recorded interface strings in the code "
          f"({res['coverage']:.0%}; WARN below {WARN_BELOW:.0%})")
    worst = sorted(res["screens"].items(), key=lambda kv: -len(kv[1]["missing"]))
    for sid, v in worst:
        if v["missing"]:
            print(f"  {sid} missing {len(v['missing'])}/{v['total']}: " + " · ".join(v["missing"]))  # every one, never truncated
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
