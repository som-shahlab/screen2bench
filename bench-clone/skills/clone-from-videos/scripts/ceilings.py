#!/usr/bin/env python3
"""ceilings.py PROJECT: how alike the recording is to itself, per screen, written once at prep to
clone/private/ceilings.json. scoreboard.py turns each ceiling into the screen's target:
look clamp(0.90 x ceiling, 0.35, 0.69), text clamp(0.95 x ceiling, 0.80, 0.95); a screen without one gets the
defaults (look 0.57, text 0.90).

Per brief screen (`### sNNN ... key frames a, b, c`), from the recording only, model-free, seconds in all:
  look  the instrument compare_sheet scores the clone with (layout and colour, compare_sheet.similarity), run between
        two key frames of the same screen. The median over the pairs, using pairs from two different recordings when
        there are any (they more likely show two records, as the clone does). Left out for a screen with one key
        frame: its target is the default.
  text  the share of the screen's recorded interface strings (its packet's checklist, as quick_check counts the
        clone's text) that one recorded key frame's own OCR shows, best key frame. Left out without OCR or strings.
{sid: {"look", "text", "frames", "pairs"}}; never a value, a route or a name. Idempotent: a re-run rewrites the file.
"""
from __future__ import annotations

import json
import re
import statistics
import sys
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

KEYS = re.compile(r"^### (s\d+)\b.*?key frames ([^\n]+)$", re.M)
MIN_STRINGS = 5   # compare_sheet.STUB_MIN_STRINGS: under this the text share says little


def key_frames(root: Path) -> dict[str, list[str]]:
    """sid -> its key frame names (`video/frame`) in the brief's order."""
    from brief import brief_text  # noqa: PLC0415
    out: dict[str, list[str]] = {}
    for sid, rest in KEYS.findall(brief_text(root)):
        names = [x.strip() for x in rest.split(",") if x.strip() and x.strip() != "none"]
        if names and sid not in out:
            out[sid] = names
    return out


def _ocr(root: Path, video: str, cache: dict) -> dict[str, str]:
    if video not in cache:
        p = root / "clone" / "frames" / video / "ocr.json"
        try:
            o = json.loads(p.read_text())
        except (OSError, ValueError):
            o = {}
        o = o.get("frames", o) if isinstance(o, dict) else {}
        cache[video] = {str(k): str(v) for k, v in o.items()} if isinstance(o, dict) else {}
    return cache[video]


def look_ceiling(root: Path, names: list[str]) -> tuple[float | None, int]:
    from compare_sheet import similarity  # noqa: PLC0415
    files = [(n.split("/")[0], root / "clone" / "frames" / f"{n}.jpg") for n in names]
    files = [(v, f) for v, f in files if f.is_file()]
    pairs = list(combinations(files, 2))
    cross = [(a, b) for a, b in pairs if a[0] != b[0]]
    use = cross or pairs
    if not use:
        return None, 0
    return round(statistics.median(similarity(a[1], b[1])["look"] for a, b in use), 3), len(use)


def text_ceiling(root: Path, names: list[str], want: list[str], cache: dict) -> float | None:
    from text_coverage import rendered  # noqa: PLC0415
    if len(want) < MIN_STRINGS:
        return None
    best = None
    for n in names:
        video, _, frame = n.partition("/")
        txt = _ocr(root, video, cache).get(frame)
        if txt:
            c = rendered(want, txt)["coverage"]
            best = c if best is None else max(best, c)
    return None if best is None else round(best, 3)


def compute(root: Path) -> dict[str, dict]:
    from text_coverage import private_terms, wanted  # noqa: PLC0415
    want = wanted(root / "clone" / "private" / "packets", private_terms(root))
    cache: dict = {}
    out = {}
    for sid, names in key_frames(root).items():
        look, pairs = look_ceiling(root, names)
        text = text_ceiling(root, names, want.get(sid, []), cache)
        row = {"frames": len(names), "pairs": pairs}
        if look is not None:
            row["look"] = look
        if text is not None:
            row["text"] = text
        out[sid] = row
    return out


def write(root: Path) -> dict[str, dict]:
    d = compute(root)
    p = root / "clone" / "private" / "ceilings.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, indent=1, sort_keys=True) + "\n")
    return d


def summary(d: dict) -> str:
    looks = [r["look"] for r in d.values() if "look" in r]
    texts = [r["text"] for r in d.values() if "text" in r]
    med = lambda xs: f"{statistics.median(xs):.2f}" if xs else "-"  # noqa: E731
    return (f"ceilings: {len(d)} screens -> clone/private/ceilings.json (look ceiling for {len(looks)}, median {med(looks)}; "
            f"text ceiling for {len(texts)}, median {med(texts)}; the rest get the default targets)")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    print(summary(write(Path(argv[0]).resolve())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
