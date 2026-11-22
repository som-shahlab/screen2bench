#!/usr/bin/env python3
"""layout_gate.py PROJECT: stage 1's shell gate. `layout_ok(root) -> (bool, reason)`.

Stage 1's layout step closes when the clone's shell (the header band across the top and the nav column down the
left) looks like the recording's: compare_sheet.py's shell run (`--screens <shell and first workflow screen>`) leaves
clone/private/compare/clone_<sid>.png next to each screen's recorded key frame, and the best of those screens' shell
score must reach SHELL_MIN. The score is compare_sheet.similarity's layout and colour, taken on the shell regions only
(the content of the first screen is what stage 1 is still writing): the top SHELL_TOP of the height across the full
width, and the left SHELL_LEFT of the width below it, their mean.

A recorded frame pasted into app/ as an image would max the score and ship recorded personal data: any raster image
under app/ whose difference hash is within PASTE_BITS of a recorded frame, tile or sheet fails the gate.

SHELL_MIN is fixed by rule: 0.75 x the lowest score of the ORIGINAL apps (the recorded app itself, rendered at `/`,
against the same key frame; a video still never scores 1.0), so a shell as close to the recording as the real app's
own passes. It is not set to make any build pass or fail.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

SHELL_TOP, SHELL_LEFT = 0.15, 0.18
# 0.75 of what an original app's own first walk state scores against its first workflow screen's key frame:
# reported, not fitted
SHELL_MIN = 0.59
PASTE_BITS = 6
RASTER = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}


def _crop(path: Path, box: tuple[float, float, float, float], to: Path) -> Path:
    im = Image.open(path).convert("RGB")
    w, h = im.size
    im.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h))).save(to)
    return to


def shell_score(recording: Path, clone: Path, tmp: Path) -> float:
    """Mean of layout and colour (compare_sheet.similarity) on the top band and on the left column below it."""
    from compare_sheet import similarity  # noqa: PLC0415
    tmp.mkdir(parents=True, exist_ok=True)
    parts = []
    for k, box in enumerate([(0, 0, 1, SHELL_TOP), (0, SHELL_TOP, SHELL_LEFT, 1)]):
        s = similarity(_crop(recording, box, tmp / f"r{k}.png"), _crop(clone, box, tmp / f"c{k}.png"))
        parts.append((s["layout"] + s["colour"]) / 2)
    return round(sum(parts) / len(parts), 3)


def dhash(path: Path) -> int:
    im = Image.open(path).convert("L").resize((9, 8), Image.BOX)
    px = list(im.getdata())
    return sum(1 << i for i in range(64) if px[(i // 8) * 9 + i % 8] > px[(i // 8) * 9 + i % 8 + 1])


def pasted(root: Path) -> list[str]:
    """app/ images that are copies of a recorded frame, tile or sheet (difference hash within PASTE_BITS)."""
    app = root / "app"
    imgs = [p for p in app.rglob("*") if p.suffix.lower() in RASTER and p.is_file()] if app.is_dir() else []
    if not imgs:
        return []
    rec = []
    for d in (root / "clone" / "frames", root / "clone" / "private" / "tiles", root / "clone" / "private" / "sheets"):
        rec += [p for p in d.rglob("*.jpg")] if d.is_dir() else []
    hashes = []
    for p in rec:
        try:
            hashes.append(dhash(p))
        except OSError:
            continue
    out = []
    for p in imgs:
        try:
            h = dhash(p)
        except OSError:
            continue
        if any(bin(h ^ x).count("1") <= PASTE_BITS for x in hashes):
            out.append(str(p.relative_to(root)))
    return out


def layout_ok(root: Path) -> tuple[bool, str]:
    root = Path(root)
    cmp = root / "clone" / "private" / "compare"
    copies = pasted(root)
    if copies:
        return False, (f"{len(copies)} image(s) under app/ are copies of recorded frames ({', '.join(copies[:3])}): a "
                       "pasted frame is not a built shell and ships recorded data; draw the shell in HTML/CSS")
    try:
        ids = list(json.loads((cmp / "scores.json").read_text()))
    except (OSError, ValueError):
        ids = []
    from compare_sheet import key_frames  # noqa: PLC0415
    frames = key_frames(root)
    scores = {}
    for sid in ids:
        fr, png = frames.get(sid), cmp / f"clone_{sid}.png"
        if fr is not None and fr.is_file() and png.is_file():
            scores[sid] = shell_score(fr, png, cmp / "shell")
    if not scores:
        return False, ("no shell compare to score: run compare_sheet.py <project> --screens <shell and first workflow "
                       "screen>, then read its sheet")
    sid, best = max(scores.items(), key=lambda kv: kv[1])
    if best < SHELL_MIN:
        return False, (f"shell score {best:.2f} (best of {', '.join(sorted(scores))}) is under {SHELL_MIN:.2f}: the "
                       "header band and left nav differ from the recording's; open the full-size frames and match "
                       "their position, height, colours and items, then re-run the shell compare")
    return True, f"shell score {best:.2f} on {sid} (>= {SHELL_MIN:.2f})"


if __name__ == "__main__":
    ok, why = layout_ok(Path(sys.argv[1]).resolve())
    print(f"layout: {'GREEN' if ok else 'RED'} {why}")
    sys.exit(0 if ok else 1)
