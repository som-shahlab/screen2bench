#!/usr/bin/env python3
"""frame_spec.py PROJECT [--base-url URL] [--screen sNNN] [--json]: where each rendered screen differs from its
recorded key frame, in pixels and hex colours, biggest first. Model-free, seconds a screen.

Both images are cut into regions by background colour the way a page is laid out: horizontal bands (a header, a tab
strip, a toolbar, the body, a footer), then, inside every band taller than TALL px, vertical panels (a sidebar, a
list beside a detail pane). Per region: its background (hex), its box, the text inside it (ink colour, the ink height
of a line ~ the font size, the pitch from line to line ~ a row height) and the 1-2 px rules between regions.
The frame's regions are matched to the render's by position and colour and each difference is named: a region the
render lacks or paints another colour, a band or panel whose size is off, text whose size, colour or row pitch is
off, missing rules. quick_check's `look` step prints these for the screens that look least like their recording.
`score` = mean of background agreement (share of pixels whose region background is within DE_SAME) and ink overlap
(where text and icons are drawn, weighted Jaccard on GRID cells): a summary for ranking, not quick_check's gate."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

TALL = 120          # bands at least this tall are cut into vertical panels
MIN_REGION = 6      # px; thinner runs of another colour are rules (borders, table lines), not regions
DE_SPLIT = 4.0      # CIE76 dE that starts a new region: a light grey panel is dE 4-7 from white
DE_SAME = 6.0       # dE under which a render's background counts as the frame's
DE_INK = 28.0       # a pixel this far from its region background is ink (text, icon, control outline)
GRID = (64, 36)     # ink layout cells at 1280x720 (20 px)


# ---------------------------------------------------------------- colour
def _lab(rgb) -> np.ndarray:
    """sRGB (..., 3) -> CIE Lab (D65)."""
    c = np.asarray(rgb, np.float64) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = np.einsum("...j,ij->...i", c, m) / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def de(a, b) -> float:
    return float(np.linalg.norm(_lab(a) - _lab(b)))


def hexc(rgb) -> str:
    """Hex of a colour; a near-grey (channels within 4) is snapped to its grey: video compression tints whites."""
    v = [int(x) for x in rgb]
    if max(v) - min(v) <= 4:
        v = [round(sum(v) / 3)] * 3
    return "#%02X%02X%02X" % tuple(v)


def _rgb(h: str) -> tuple[int, int, int]:
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def _mode(px: np.ndarray) -> np.ndarray:
    """Commonest colour of a pixel list (binned 4 levels a channel), as the exact mean of that bin."""
    flat = px.reshape(-1, 3)
    q = (flat >> 2).astype(np.int32)
    key = (q[:, 0] << 12) | (q[:, 1] << 6) | q[:, 2]
    vals, counts = np.unique(key, return_counts=True)
    return flat[key == vals[counts.argmax()]].mean(0).round().astype(np.uint8)


# ---------------------------------------------------------------- measure
def _runs(colours: list[np.ndarray]) -> list[tuple[int, int, np.ndarray]]:
    """Consecutive lines (rows or columns) of the same background colour, as runs (start, end, colour)."""
    runs: list[list] = []
    for i, c in enumerate(colours):
        if runs and de(runs[-1][2], c) <= DE_SPLIT:
            runs[-1][1] = i + 1
        else:
            runs.append([i, i + 1, c])
    return [(a, b, c) for a, b, c in runs]


def _split(runs) -> tuple[list[tuple[int, int, np.ndarray]], list[tuple[int, np.ndarray]]]:
    """Runs thinner than MIN_REGION are rules (a border, a table line) and stay inside the region they cross."""
    regions, rules = [], []
    for a, b, c in runs:
        if b - a < MIN_REGION and regions:
            if de(regions[-1][2], c) > DE_SPLIT:
                rules.append((a, c))
            regions[-1] = (regions[-1][0], b, regions[-1][2])
        elif regions and de(regions[-1][2], c) <= DE_SPLIT:
            regions[-1] = (regions[-1][0], b, regions[-1][2])
        else:
            regions.append((a, b, c))
    return regions, rules


def _text(px: np.ndarray, bg: np.ndarray) -> dict:
    """Ink inside a region: its share, colour, median line ink height (~ font size, px) and median line pitch."""
    ink = np.linalg.norm(_lab(px) - _lab(bg), axis=-1) > DE_INK
    if ink.sum() < 30:
        return {"ink": 0.0}
    rows = ink.sum(1) > max(2, 0.004 * ink.shape[1])
    lines, start = [], None
    for y, on in enumerate(list(rows) + [False]):
        if on and start is None:
            start = y
        elif not on and start is not None:
            if 5 <= y - start <= 60:
                lines.append((start, y))
            start = None
    out = {"ink": round(float(ink.mean()), 4), "ink_hex": hexc(np.median(px[ink], 0))}
    if lines:
        out["line_px"] = int(np.median([b - a for a, b in lines]))
        out["lines"] = len(lines)
        if len(lines) > 2:
            out["pitch_px"] = int(np.median(np.diff([a for a, _ in lines])))
    return out


def measure(img, size: tuple[int, int] = (1280, 720)) -> dict:
    """One screen image as regions: bands (y0, y1, bg, text, panels inside a tall band) and horizontal rules."""
    im = (img if isinstance(img, Image.Image) else Image.open(img)).convert("RGB")
    if im.size != size:
        im = im.resize(size, Image.LANCZOS)
    a = np.asarray(im)
    W, H = size
    bands_raw, hrules = _split(_runs([_mode(a[y]) for y in range(H)]))
    bands = []
    for y0, y1, bg in bands_raw:
        band = {"y0": y0, "y1": y1, "bg": hexc(bg), "text": _text(a[y0:y1], bg)}
        if y1 - y0 >= TALL:
            cols, vrules = _split(_runs([_mode(a[y0:y1, x]) for x in range(W)]))
            if len(cols) > 1:
                band["panels"] = [{"x0": x0, "x1": x1, "bg": hexc(c), "text": _text(a[y0:y1, x0:x1], c)}
                                  for x0, x1, c in cols]
        bands.append(band)
    return {"size": [W, H], "bands": bands, "hrules": [(y, hexc(c)) for y, c in hrules], "img": a}


def _bgmap(spec: dict) -> np.ndarray:
    W, H = spec["size"]
    m = np.zeros((H, W, 3), np.uint8)
    for b in spec["bands"]:
        m[b["y0"]:b["y1"]] = _rgb(b["bg"])
        for p in b.get("panels", []):
            m[b["y0"]:b["y1"], p["x0"]:p["x1"]] = _rgb(p["bg"])
    return m


def _inkgrid(spec: dict, bgmap: np.ndarray) -> np.ndarray:
    ink = np.linalg.norm(_lab(spec["img"]) - _lab(bgmap), axis=-1) > DE_INK
    gw, gh = GRID
    H, W = ink.shape
    return ink[:H - H % gh, :W - W % gw].reshape(gh, H // gh, gw, W // gw).mean((1, 3))


def compare(frame, render) -> dict:
    """Score and ranked differences of a render against its recorded frame (both measured with `measure`)."""
    fs, rs = measure(frame), measure(render)
    fm, rm = _bgmap(fs), _bgmap(rs)
    background = float((np.linalg.norm(_lab(fm) - _lab(rm), axis=-1) <= DE_SAME).mean())
    fg, rg = _inkgrid(fs, fm), _inkgrid(rs, rm)
    hi = np.maximum(fg, rg).sum()
    ink = float(np.minimum(fg, rg).sum() / hi) if hi else 1.0
    return {"score": round((background + ink) / 2, 3), "background": round(background, 3), "ink": round(ink, 3),
            "differences": differences(fs, rs)}


# ---------------------------------------------------------------- differences
def _overlap(a0, a1, b0, b1) -> float:
    return max(0, min(a1, b1) - max(a0, b0)) / max(1, max(a1, b1) - min(a0, b0))


def _best(r: dict, cands: list[dict], k0: str, k1: str) -> dict | None:
    """The candidate region overlapping r most along k0-k1, a colour match breaking near ties."""
    sc = [(_overlap(r[k0], r[k1], c[k0], c[k1]) - de(_rgb(r["bg"]), _rgb(c["bg"])) / 200, c) for c in cands]
    sc = [x for x in sc if x[0] > 0.2]
    return max(sc, key=lambda x: x[0])[1] if sc else None


def _textdiff(where: str, ft: dict, rt: dict, area: int) -> list[tuple[float, str]]:
    out = []
    if ft.get("ink", 0) > 0.002 and rt.get("ink", 0) < 0.25 * ft["ink"]:
        out.append((area * 0.5, f"{where}: the frame draws text or controls here (ink {ft['ink']:.1%}), yours is "
                                f"nearly empty ({rt.get('ink', 0):.1%})"))
    if "line_px" in ft and "line_px" in rt and abs(ft["line_px"] - rt["line_px"]) >= 2:
        d = ft["line_px"] - rt["line_px"]
        out.append((area * 0.15 * abs(d) / ft["line_px"], f"{where}: text lines are {ft['line_px']}px of ink in the "
                                                          f"frame, {rt['line_px']}px in yours (font-size {d:+d}px)"))
    if "pitch_px" in ft and "pitch_px" in rt and abs(ft["pitch_px"] - rt["pitch_px"]) >= 3:
        out.append((area * 0.2 * min(1, abs(ft["pitch_px"] - rt["pitch_px"]) / ft["pitch_px"]),
                    f"{where}: line/row pitch {ft['pitch_px']}px in the frame, {rt['pitch_px']}px in yours"))
    if "ink_hex" in ft and "ink_hex" in rt and de(_rgb(ft["ink_hex"]), _rgb(rt["ink_hex"])) > 25:
        out.append((area * 0.1, f"{where}: text colour {ft['ink_hex']} in the frame, {rt['ink_hex']} in yours"))
    return out


def differences(fs: dict, rs: dict, top: int = 12) -> list[str]:
    """Concrete differences, biggest (area-weighted) first."""
    out: list[tuple[float, str]] = []
    W = fs["size"][0]
    for b in fs["bands"]:
        h = b["y1"] - b["y0"]
        area = h * W
        where = f"band y {b['y0']}-{b['y1']} ({h}px, bg {b['bg']})"
        m = _best(b, rs["bands"], "y0", "y1")
        if m is None:
            out.append((area, f"{where}: missing in yours"))
            continue
        d = de(_rgb(b["bg"]), _rgb(m["bg"]))
        if d > DE_SAME:
            out.append((area * min(1, d / 40), f"{where}: yours paints {m['bg']} there (dE {d:.0f})"))
        mh = m["y1"] - m["y0"]
        if abs(mh - h) >= max(4, 0.08 * h):
            out.append((W * abs(mh - h), f"{where}: yours is {mh}px tall (y {m['y0']}-{m['y1']})"))
        out += _textdiff(where, b["text"], m["text"], area)
        for p in b.get("panels", []):
            pw = p["x1"] - p["x0"]
            parea = pw * h
            pwhere = f"panel x {p['x0']}-{p['x1']} ({pw}px, bg {p['bg']}) in {where}"
            mp = _best(p, m.get("panels", []), "x0", "x1")
            if mp is None:
                if pw < 0.9 * W:
                    out.append((parea, f"{pwhere}: missing in yours"))
                continue
            d = de(_rgb(p["bg"]), _rgb(mp["bg"]))
            if d > DE_SAME:
                out.append((parea * min(1, d / 40), f"{pwhere}: yours paints {mp['bg']} (dE {d:.0f})"))
            mw = mp["x1"] - mp["x0"]
            if abs(mw - pw) >= max(6, 0.08 * pw):
                out.append((h * abs(mw - pw), f"{pwhere}: yours is {mw}px wide"))
            out += _textdiff(pwhere, p["text"], mp["text"], parea)
    fr, rr = len(fs["hrules"]), len(rs["hrules"])
    if fr >= 3 and rr < fr / 2:
        out.append((fr * W, f"the frame draws {fr} horizontal rules (borders, table lines, e.g. {fs['hrules'][0][1]}), "
                            f"yours {rr}"))
    out.sort(key=lambda x: -x[0])
    return [s for _, s in out[:top]]


# ---------------------------------------------------------------- CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--screen")
    ap.add_argument("--base-url", default="http://127.0.0.1:3000")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import compare_sheet as cs  # noqa: PLC0415
    root = Path(a.project).resolve()
    frames = cs.key_frames(root)
    items = [(s, r) for s, r in cs.screens(root) if (not a.screen or s == a.screen) and s in frames]
    if not items:
        print("frame_spec: no clone/trace/screens.md screen has a recorded key frame (write `sNNN | /route | ...` lines)")
        return 1
    out = root / "clone" / "private" / "compare"
    out.mkdir(parents=True, exist_ok=True)
    shots = cs.shoot(a.base_url, items, out, root)
    res = {}
    for sid, route in items:
        shot = shots.get(sid)
        res[sid] = ({"route": route, **compare(frames[sid], shot["png"])} if isinstance(shot, dict)
                    else {"route": route, "error": str(shot)})
    if a.json:
        print(json.dumps(res, indent=1))
        return 0
    for sid, r in sorted(res.items(), key=lambda kv: kv[1].get("score", -1)):
        if "error" in r:
            print(f"{sid} {r['route']}: does not open ({r['error'][:100]})")
            continue
        print(f"{sid} {r['route']} {r['score']:.2f} (background {r['background']:.2f}, ink {r['ink']:.2f})")
        for d in r["differences"]:
            print(f"  {d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
