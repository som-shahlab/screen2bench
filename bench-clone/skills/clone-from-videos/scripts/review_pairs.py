#!/usr/bin/env python3
"""review_pairs.py PROJECT [--groups N] [--types T03,T05] [--port N]: the full-size pairs for the fidelity review
(references/fidelity_review.md). For each recorded screen type (the brief's TNN) it pairs the clone's render of the
type's example URL in clone/trace/screens.md (1280x720: compare_sheet's clone_sNNN.png when it is newer than the app,
else rendered once with compare_sheet's renderer) with a recorded frame of the SAME screen: its typical frame (the
first key frame that is not blank or loading), or one of its state frames (a dialog, a selected row) only when that
frame is closer to the render by STATE_MARGIN in layout and colour; another screen's frame only when this screen has
no usable frame. A frame chosen by look alone from every screen of the type is often the wrong screen, and critics
then skip its items as pairing defects: look cannot tell a faithful clone page from a generic one (its ranking of
clone pages matched a visual judgement about as well as chance), so it may only break a near-tie inside one screen. Both are copied at full size to
clone/private/review/<type>_recording.jpg and <type>_clone.png (git-ignored: the recording shows real data), and
clone/private/review/index.md gets one line per type with the pair and a note when the frame is scrolled, shows
another record or another state of the page, grouped into 2-4 groups of similar size (A, B, ...): one fresh critic
per group. --types re-renders and re-pairs only those types (after fixing them) and leaves the index as it is.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import compare_sheet as cs  # noqa: E402
from brief import _diff, _frame_lines, _prep, read_json, recorded_types  # noqa: E402
from quick_check import free_port, wait_up  # noqa: E402

STATE_MARGIN = 0.15  # a state frame replaces the typical one only when this much closer in look
SCROLL_PX = 40  # content that sits this much higher than in another frame of the same screen: the page is scrolled
SOURCES = {".html", ".css", ".js", ".jsx", ".mjs", ".ts", ".tsx", ".vue", ".svelte"}


def newest_app_change(root: Path) -> float:
    """What a render shows comes from the front end, the seed, the actions and the server."""
    paths = [p for d in ("app", "data", "actions") if (root / d).is_dir() for p in (root / d).rglob("*") if p.is_file()]
    paths += [root / "server.py"] if (root / "server.py").is_file() else []
    return max((p.stat().st_mtime for p in paths), default=0.0)


def render(root: Path, items: list[tuple[str, str]], port: int | None) -> dict:
    """compare_sheet.shoot over a server started with the contract's start command, as compare_sheet does."""
    cfg = json.loads((root / "clone" / "config.json").read_text())
    contract = json.loads((root / str(cfg.get("contract_file") or "CONTRACT.json")).read_text())
    port = port or free_port(cfg)
    base = f"http://127.0.0.1:{port}"
    srv = subprocess.Popen(f"{contract['start']} {port}", shell=True, cwd=root, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        if not wait_up(base, srv):
            return {sid: "the clone did not start with the contract's start command" for sid, _ in items}
        out = root / "clone" / "private" / "compare"
        out.mkdir(parents=True, exist_ok=True)
        return cs.shoot(base, items, out)
    finally:
        cs.stop(srv)


def frame_id(path_or_id: str) -> str:
    """'clone/frames/<video>/<frame>.jpg' or '<video>/<frame>' -> '<video>/<frame>'."""
    s = re.sub(r"^clone/frames/", "", str(path_or_id))
    return s[:-4] if s.endswith(".jpg") else s


def candidates(root: Path, screens: list[str], first: str) -> list[dict]:
    """Every key and state frame of the type's screens, the example screen's first, each with its screen, its state
    and whether that is the screen's main state (the state of its typical frame, the first key frame)."""
    index = (read_json(root / "clone" / "private" / "packets" / "index.json", {}) or {}).get("frames") or {}
    out, seen = [], set()
    for sid in [first] + [s for s in screens if s != first]:
        p = read_json(root / "clone" / "private" / "packets" / sid / "packet.json", {}) or {}
        fids = [frame_id(k.get("frame") or k.get("path") or "") for k in p.get("key_frames") or []]
        fids += [frame_id(st["key_frame"]) for st in p.get("states") or [] if st.get("key_frame")]
        main = (index.get(fids[0]) or {}).get("state") if fids else None
        for f in fids:
            if f and f not in seen:
                seen.add(f)
                st = (index.get(f) or {}).get("state")
                out.append({"frame": f, "screen": sid, "state": st, "main": st == main,
                            "transient": bool((index.get(f) or {}).get("transient"))})
    return out


class Frames:
    """Each recorded frame's OCR lines, one read per video."""

    def __init__(self, root: Path):
        self.root, self.prep, self.cache = root, _prep(), {}

    def lines(self, fid: str) -> list:
        video, _, name = fid.rpartition("/")
        if video not in self.cache:
            self.cache[video] = _frame_lines(self.root, video, self.prep)
        return self.cache[video].get(name) or []

    def loading(self, c: dict) -> bool:
        """A blank or loading frame (prep's rule): no page to compare with."""
        text = "\n".join(t for t, _ in self.lines(c["frame"]))
        return c["transient"] or self.prep.transient(frozenset(re.findall(r"[a-z]{2,}", text.lower())), text)

    def scrolled(self, fid: str, others: list[str]) -> tuple[int, str] | None:
        """(px, other frame) when this frame's content sits SCROLL_PX+ higher than in another frame of its screen."""
        new = [(t, t, b) for t, b in self.lines(fid)]
        best = None
        for o in others:
            dy = -_diff([(t, t, b) for t, b in self.lines(o)], new)[2]
            if dy >= SCROLL_PX and (best is None or dy > best[0]):
                best = (dy, o)
        return best


def choose(root: Path, cands: list[dict], clone_png: Path, fr: Frames) -> tuple[dict | None, list[str]]:
    """The example screen's typical recorded frame (first key frame not blank or loading); a state frame of the same
    screen only when it is STATE_MARGIN closer to the clone's render in layout and colour; another screen's frame
    only when the example screen has no usable frame. Returns it and the index notes."""
    usable = [c for c in cands if (root / "clone" / "frames" / f"{c['frame']}.jpg").is_file()]
    skipped = [c for c in usable if fr.loading(c)]
    usable = [c for c in usable if c not in skipped]
    if not usable:
        return None, [f"no usable recorded frame ({len(skipped)} blank or loading)"]
    own = [c for c in usable if c["screen"] == cands[0]["screen"]] or usable
    look = {id(c): cs.similarity(root / "clone" / "frames" / f"{c['frame']}.jpg", clone_png)["look"] for c in own}
    best = next((c for c in own if c["main"]), own[0])
    alt = max((c for c in own if not c["main"]), key=lambda c: look[id(c)], default=None)
    if alt is not None and look[id(alt)] >= look[id(best)] + STATE_MARGIN:
        best = alt
    notes = []
    if best["screen"] != cands[0]["screen"]:
        notes.append(f"frame from {best['screen']}: the same page for another record")
    if not best["main"] and best["state"]:
        notes.append(f"frame shows state {best['state']} (the page scrolled, a row selected, a dialog over it, or "
                     "another record)")
    sc = fr.scrolled(best["frame"], [c["frame"] for c in usable if c["screen"] == best["screen"] and c is not best])
    if sc:
        notes.append(f"frame is scrolled: its content sits about {sc[0]} px higher than in {sc[1]}, so compare only "
                     "what both show")
    if skipped:
        notes.append(f"{len(skipped)} blank or loading frame(s) skipped")
    return best, notes


def split(types: list[str], n: int | None) -> list[list[str]]:
    """2-4 groups of similar size in type order (workflow types first): one critic each."""
    if not types:
        return []
    n = min(len(types), max(1, n) if n else min(4, max(2, math.ceil(len(types) / 5))))
    q, r = divmod(len(types), n)
    out, i = [], 0
    for k in range(n):
        out.append(types[i:i + q + (k < r)])
        i += q + (k < r)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project")
    ap.add_argument("--groups", type=int, default=0, help="number of critic groups (default: 2-4 by type count)")
    ap.add_argument("--types", default="", help="comma-separated types to re-render and re-pair after a fix")
    ap.add_argument("--port", type=int, default=0, help="port for a render (default: the request's range)")
    a = ap.parse_args(argv)
    root = Path(a.project).resolve()
    types = recorded_types(root)
    only = {x.strip() for x in a.types.split(",") if x.strip()}
    items = cs.screens(root)
    example = {t: next(((sid, r) for sid, r in items if sid in v["screens"]), None) for t, v in types.items()}
    todo = [t for t in types if not only or t in only]
    comp, rev = root / "clone" / "private" / "compare", root / "clone" / "private" / "review"
    rev.mkdir(parents=True, exist_ok=True)
    changed = newest_app_change(root)
    stale = [example[t] for t in todo if example[t] and (only or not (comp / f"clone_{example[t][0]}.png").is_file()
                                                         or (comp / f"clone_{example[t][0]}.png").stat().st_mtime < changed)]
    shots = render(root, stale, a.port or None) if stale else {}
    if not only:
        for old in list(rev.glob("T*_recording.jpg")) + list(rev.glob("T*_clone.png")):
            old.unlink()
    fr, lines, unpaired = Frames(root), {}, []
    for t in todo:
        if example[t] is None:
            unpaired.append(f"{t} (no clone/trace/screens.md line names one of its screens {', '.join(types[t]['screens'])})")
            continue
        sid, route = example[t]
        png = Path(shots[sid]["png"]) if isinstance(shots.get(sid), dict) else comp / f"clone_{sid}.png"
        if isinstance(shots.get(sid), str) or not png.is_file():
            unpaired.append(f"{t} ({sid} {route} did not render: {shots.get(sid) or 'no render'})")
            continue
        best, notes = choose(root, candidates(root, types[t]["screens"], sid), png, fr)
        if best is None:
            unpaired.append(f"{t} ({'; '.join(notes)})")
            continue
        shutil.copyfile(root / "clone" / "frames" / f"{best['frame']}.jpg", rev / f"{t}_recording.jpg")
        shutil.copyfile(png, rev / f"{t}_clone.png")
        kind = "workflow" if types[t]["workflow"] else "secondary"
        lines[t] = (f"- {t} · {kind} · {sid} {route} · recording {rev / f'{t}_recording.jpg'} ({best['frame']}) · "
                    f"clone {rev / f'{t}_clone.png'} · text {root / 'clone' / 'private' / 'brief' / f'{t}.md'}"
                    + (f" · note: {'; '.join(notes)}" if notes else ""))
    if only:
        for t in todo:
            print(lines.get(t) or f"{t}: not paired")
        for u in unpaired:
            print(f"not paired: {u}")
        return 0
    groups = split(list(lines), a.groups or None)
    layout = root / "clone" / "private" / "layout.md"  # may be missing: critics are told so, not left to look for it
    names = [chr(ord("A") + k) for k in range(len(groups))]
    app = sorted(str(p.relative_to(root)) for p in (root / "app").rglob("*")
                 if p.is_file() and p.suffix in SOURCES) if (root / "app").is_dir() else []
    out = [f"# Fidelity review: {len(lines)} screen types in {len(groups)} groups (recording frame | clone render, "
           "full size)", "",
           "Brief: references/fidelity_review.md. One critic per group reads its pairs (each image whole), "
           + (f"{layout} " if layout.is_file() else "(no layout.md was written: skip it, take the shared header, "
              "navigation and colours from the recording images) ")
           + f"and the app files its types use, then writes only {rev}/diffs_<group>.md.", "",
           f"App files (under {root}): " + (", ".join(app) or "none under app/"), ""]
    for g, ts in zip(names, groups):
        out.append(f"## Group {g} ({len(ts)} types) -> {rev / f'diffs_{g}.md'}")
        out += [lines[t] for t in ts] + [""]
    if unpaired:
        out.append("## Not paired (fix these first: the critics cannot see them)")
        out += [f"- {u}" for u in unpaired]
    (rev / "index.md").write_text("\n".join(out) + "\n")
    print(f"review_pairs: {len(lines)}/{len(types)} screen types paired in {len(groups)} groups ("
          + ", ".join(f"{g}: {len(ts)}" for g, ts in zip(names, groups)) + f"); {len(stale)} rendered, "
          f"{sum(1 for t in lines if example[t] not in stale)} reused; index {rev / 'index.md'}")
    for u in unpaired:
        print(f"not paired: {u}")
    if not layout.is_file():
        print(f"note: {layout} is missing (stage 1 writes it): the critics compare the shell without it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
