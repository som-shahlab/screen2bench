#!/usr/bin/env python3
"""style_diff.py PROJECT --base-url URL [--screen sNNN] [--brief|--json] | PROJECT --tokens: where a rendered screen's look differs from its
recorded frame, in numbers, label by label. Model-free, deterministic, seconds.

For every clone/trace/screens.md row (`sNNN | /route | description`) the screen's first key frame (its packet,
clone/private/packets/<sid>/packet.json "key_frames"[0]) is compared with the route rendered at the project's viewport
(clone/config.json, default 1280x720) after POST /__bench/reset. Anchors are the recorded interface labels of that
frame (packet checklist items of kind "ui": no digits, no personal-data term, at most 6 words, never printed when
they hold one) that the render shows as the exact text of one visible element (case and punctuation ignored).
Both sides are measured with the same pixel reader (`measure`): background = the commonest colour of a thin ring
around the text box, text colour = the median of the 30% of in-box pixels farthest from it, text height = the rows
those pixels cover. Per label:
  text colour   ΔE (CIE76, Lab) between the two text colours;
  background    ΔE between the two backgrounds (a filled button, a coloured header);
  size          |ln(recorded ink height / rendered ink height)|, reported as px of the element's font-size;
  position      the label's offset after removing the screen's median offset (a scrolled frame moves every label).
  layout        the median offset itself (24+ px with 60% of labels moving together) and the labels' vertical span
                (4%+ taller or shorter), listed per screen as lines to check (a scrolled frame moves every label).
Ranked by impact = text-box area x the largest of the two ΔE and 50 x size; each line names both values and the
element (tag.class) to change. A recorded label the page does not show anywhere is missing; a recorded table (a
row of 3+ short labels with 2+ rows of cells aligned under it) whose column headers the render mostly lacks is a
missing table (the page's visible empty-state text, if any, is named).
A packet state other than the key frame's (a dialog over the page) is compared too when a link on the rendered
page to a sub-route of its row (`/route/...` or `/route?...`) shows at least half of that state's own labels.
Score per screen = 1 - weighted mean penalty (each label min(1, max(ΔE_text/40, ΔE_bg/40, size/0.4)), a missing
label 1, weights sqrt(area)); 1.0 = same look on every anchor.
RESULT: RED (exit 1) when a screen has a label over a threshold below (area >= MIN_AREA) or a missing table (with
--brief, quick_check's view, only a missing table: label mismatches are listed as WARN, see main); the
thresholds are set so the original app's own reached screens, compared with the same recorded frames, stay GREEN
(calibration notes beside them). Writes clone/private/style_diff.json (git-ignored: it names recorded labels).
--tokens (no clone needed): per key frame, each label's measured text colour, background and font size
(`frame_tokens`, for a brief to print before the screen is built), largest text first, --top per screen.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# Calibrated image vs image (OCR boxes on both sides, `image_pair`) on matched pairs of an original app's screens
# against the same recorded reference frames. Largest
# values on the original, label boxes >= MIN_AREA, its fax screens left out (the original's fax client is a
# different window from the recorded one: bg ΔE 86-89): background ΔE 33.8, text ΔE 34.5,
# size 0.19. Each threshold is that plus a margin, so a faithful build reaches them on most of
# their matched pairs.
T_BG = 40.0       # background ΔE
T_FG = 40.0       # text-colour ΔE
T_SIZE = 0.25     # |ln(height ratio)|: 1.28x
MIN_AREA = 300    # px^2 of the recorded text box; smaller boxes (icons, 1-2 letter misreads) never gate
CORE = 0.12        # a core row inks at least this share of the most inked row's columns
MIN_INK = 40      # max channel distance from the background for a box to hold text at all
PEN_DE, PEN_SIZE = 40.0, 0.4
DISPLACED = 48    # px residual offset reported as moved
FONT_PER_INK = 1.65  # CSS font-size / measured ink height: median over 531 rendered labels (h21 DME, p10-p90 1.43-1.86)
FAR = 160         # px residual offset past which a label is compared for position only
SHIFT_PX = 24     # px: a common offset this large (about one row) is a layout difference, not a detail
SHIFT_SHARE = 0.6  # ... when this share of the measured labels sits within SHIFT_TOL of it (the whole screen moved)
SHIFT_TOL = 12
SPREAD_LN = 0.04  # |ln(rendered / recorded vertical span)| past which rows run taller or shorter than recorded
SPREAD_MIN = 150  # px of recorded span (and 4+ labels) before the span ratio means anything
SPREAD_SCREEN_LN = 0.10  # a screen line also needs this far from the app's usual span (app_layout says that once)
MAX_WORDS = 6
SKIP_TAGS = "['SCRIPT','STYLE','LINK','META','NOSCRIPT','TEMPLATE','HEAD','TITLE']"


# ---------------------------------------------------------------- colour
def lab(rgb) -> tuple[float, float, float]:
    def lin(c):
        c /= 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(float(v)) for v in rgb)
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    f = lambda t: t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116  # noqa: E731
    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e(a, b) -> float:
    return math.dist(lab(a), lab(b))


def rgb_s(c) -> str:
    return "rgb({},{},{})".format(*(int(round(v)) for v in c))


# ---------------------------------------------------------------- pixels
def measure(arr, box) -> dict | None:
    """Text colour, background colour and ink box of the text inside `box` (x0, y0, x1, y1) of an H x W x 3 uint8
    array; None when the box holds no text (no pixel MIN_INK from the background). Background = the commonest colour
    (16 levels a channel) of the box grown by 2 px, text pixels being the minority; ink = pixels at least half the
    largest distance from it, minus rows 80% inked (an underline, a tab rule); text colour = median of the farthest
    30% of ink, None when that ink has two colours (a label and its red value read as one line); height = sqrt(12)
    x the standard deviation of ink rows weighted by distance from the background, over the core rows (the run of
    rows, each inking at least a quarter as many columns as the most inked row, that holds the most ink: a mouse
    pointer, a caret below, a field border or a descender row is cut on both sides alike): the same text at two sizes scales it by their ratio, and blur
    from a video codec barely moves it."""
    import numpy as np
    h, w = arr.shape[:2]
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    grown = arr[max(0, y0 - 2):min(h, y1 + 2), max(0, x0 - 2):min(w, x1 + 2)].reshape(-1, 3).astype(np.int16)
    q = grown // 16
    keys = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    vals, counts = np.unique(keys, return_counts=True)
    bg = grown[keys == vals[counts.argmax()]].mean(axis=0)
    ry0, ry1 = max(0, y0 - 2), min(h, y1 + 2)  # OCR boxes can clip ascenders and descenders
    reg = arr[ry0:ry1, x0:x1].astype(np.int16)
    d = np.abs(reg - bg).max(axis=2)
    top = int(d.max())
    if top < MIN_INK:
        return None
    ink = d >= max(MIN_INK, top * 0.5)
    far = reg[ink & (d >= np.percentile(d[ink], 70))].astype(float)
    fg = np.median(far, axis=0)
    if len(far) >= 8:  # two text colours: 2-means on the farthest ink
        c = np.stack([far[far.sum(1).argmin()], far[far.sum(1).argmax()]])
        for _ in range(6):
            lab_ = np.linalg.norm(far[:, None, :] - c[None], axis=2).argmin(1)
            c = np.stack([far[lab_ == k].mean(0) if (lab_ == k).any() else c[k] for k in (0, 1)])
        share = min((lab_ == 0).mean(), (lab_ == 1).mean())
        if share >= 0.25 and delta_e(c[0], c[1]) > 30:
            fg = None
    rule = ink.mean(axis=1) >= 0.8  # an underline, a border or a tab rule is not text
    ink[rule] = False
    if not ink.any():
        return None
    frac = ink.mean(axis=1)
    rows = frac >= CORE * frac.max()  # the text's core rows; a pointer or a descender row inks a few columns
    runs, start = [], None
    for i, v in enumerate(list(rows) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append((start, i))
            start = None
    ra, rb = max(runs, key=lambda r: float(frac[r[0]:r[1]].sum()))
    band = ink[ra:rb]
    cols = np.where(band.any(axis=0))[0]
    ib = (x0 + int(cols[0]), ry0 + ra, x0 + int(cols[-1]) + 1, ry0 + rb)
    wd = np.where(d >= MIN_INK / 2, d, 0).astype(float)
    wd[rule] = 0
    a0, b0 = ra, rb
    wr = wd[a0:b0].sum(axis=1)
    yy = np.arange(a0, b0)
    m = (wr * yy).sum() / wr.sum()
    hh = math.sqrt(12 * (wr * (yy - m) ** 2).sum() / wr.sum())
    return {"fg": None if fg is None else [float(v) for v in fg], "bg": [float(v) for v in bg], "ink": ib,
            "h": round(hh, 2), "contrast": top}


def video_like(arr):
    """A render as a screen recording stores it: colour (Cb, Cr) at half resolution (4:2:0), so thin coloured text
    loses saturation on both sides alike (one app: small red and blue labels read ΔE 35-42 apart, original vs its own
    recording, before this)."""
    from PIL import Image
    im = Image.fromarray(arr).convert("YCbCr")
    y, cb, cr = im.split()
    half = (max(1, im.width // 2), max(1, im.height // 2))
    cb, cr = (c.resize(half, Image.BOX).resize(im.size, Image.BILINEAR) for c in (cb, cr))
    import numpy as np
    return np.asarray(Image.merge("YCbCr", (y, cb, cr)).convert("RGB"))


# ---------------------------------------------------------------- text
def norm(s: str) -> str:
    return " ".join(re.findall(r"[a-z0-9&]+", str(s).lower()))


def trimmed(s: str) -> list[str]:
    """The label, then without a leading/trailing one-letter token (an icon OCR read as a letter: 'A Providers')."""
    w = norm(s).split()
    out = [" ".join(w)]
    if len(w) > 1 and len(w[0]) == 1 and w[0].isalnum():
        out.append(" ".join(w[1:]))
    if len(w) > 1 and len(w[-1]) == 1 and w[-1].isalnum():
        out.append(" ".join(w[:-1]))
    return [x for x in dict.fromkeys(out) if x]


def label_ok(text: str, private: list[str]) -> bool:
    from text_coverage import holds_private, worded  # noqa: PLC0415
    return (not re.search(r"\d", text) and "<PD>" not in text and worded(text)
            and len(norm(text).split()) <= MAX_WORDS and not holds_private(text, private))


def rows_of(lines: list[tuple[str, tuple]]) -> list[list[tuple[str, tuple]]]:
    """OCR lines grouped into visual rows by vertical centre (within half the median line height)."""
    if not lines:
        return []
    hs = sorted(b[3] - b[1] for _, b in lines)
    tol = max(3.0, hs[len(hs) // 2] / 2)
    rows: list[list] = []
    for t, b in sorted(lines, key=lambda tb: (tb[1][1] + tb[1][3]) / 2):
        c = (b[1] + b[3]) / 2
        if rows and abs(c - rows[-1][0]) <= tol:
            rows[-1][1].append((t, b))
        else:
            rows.append([c, [(t, b)]])
    return [sorted(r, key=lambda tb: tb[1][0]) for _, r in rows]


def tables(lines: list[tuple[str, tuple]], is_label) -> list[dict]:
    """Recorded tables: a row of 3+ short labels (no colon: "Name:" labels a field) spanning 300+ px, not itself under
    an aligned row, with 2+ rows below (within 320 px) whose cells line up (left edge +-14 px or centre +-14 px) with 2+
    of its columns."""
    rows, out = rows_of(lines), []
    for i, r in enumerate(rows):
        heads = [(t, b) for t, b in r if is_label(t) and len(norm(t).split()) <= 3 and not t.rstrip().endswith(":")
                 and ":" not in t]  # "Name:" labels a form field, not a column
        if len(heads) < 3 or len(heads) < len(r) - 1 or heads[-1][1][2] - heads[0][1][0] < 300:
            continue
        cols = [b for _, b in heads]
        aligned = lambda row: sum(any(abs(b[0] - c[0]) <= 14 or abs(b[0] + b[2] - c[0] - c[2]) <= 28  # noqa: E731
                                      for _, b in row) for c in cols)  # left or centre aligned
        if i and aligned(rows[i - 1]) >= 2 and min(b[1] for _, b in r) - max(b[3] for _, b in rows[i - 1]) < 40:
            continue  # a row of cells under another aligned row: data, not the header
        y = max(b[3] for _, b in r)
        body = 0
        for r2 in rows[i + 1:]:
            if min(b[1] for _, b in r2) > y + 320:
                break
            if aligned(r2) >= 2:
                body += 1
        if body >= 2:
            out.append({"headers": [t for t, _ in heads], "rows": body, "x": round(heads[0][1][0]),
                        "y": round(heads[0][1][1])})
    return out


# ---------------------------------------------------------------- comparison
def compare(rec_arr, labels: list[dict], clone_arr, found: dict[int, dict]) -> list[dict]:
    """labels: [{"text", "box"}] on the recording; found: {label index: {"box", ...extra}} on the clone (DOM element
    or OCR line). One row per label: measured values on both sides, deltas, penalty, impact (None when unmeasured)."""
    rows = []
    for i, lb in enumerate(labels):
        x0, y0, x1, y1 = lb["box"]
        area = max(1.0, (x1 - x0) * (y1 - y0))
        row = {"text": lb["text"], "box": [round(v) for v in lb["box"]], "area": round(area)}
        f = found.get(i)
        if f is None:
            row["missing"] = True
            rows.append(row)
            continue
        row.update({k: v for k, v in f.items() if k != "box"})
        row["clone_box"] = [round(v) for v in f["box"]]
        a, b = measure(rec_arr, lb["box"]), measure(clone_arr, f["box"])
        if a is None or b is None:
            row["unmeasured"] = True
            rows.append(row)
            continue
        size = abs(math.log(a["h"] / b["h"])) if a["h"] > 0 and b["h"] > 0 else 0.0
        row.update(rec={"fg": a["fg"], "bg": a["bg"], "h": a["h"], "c": [(a["ink"][0] + a["ink"][2]) / 2,
                                                                         (a["ink"][1] + a["ink"][3]) / 2]},
                   clone={"fg": b["fg"], "bg": b["bg"], "h": b["h"], "c": [(b["ink"][0] + b["ink"][2]) / 2,
                                                                           (b["ink"][1] + b["ink"][3]) / 2]},
                   de_fg=round(delta_e(a["fg"], b["fg"]), 1) if a["fg"] and b["fg"] else 0.0,
                   de_bg=round(delta_e(a["bg"], b["bg"]), 1),
                   size=round(size, 3))
        row["penalty"] = round(min(1.0, max(row["de_fg"] / PEN_DE, row["de_bg"] / PEN_DE, size / PEN_SIZE)), 3)
        row["impact"] = round(area * max(row["de_fg"], row["de_bg"], 50 * size))
        rows.append(row)
    meas = [r for r in rows if "rec" in r]
    if meas:
        dx = sorted(r["clone"]["c"][0] - r["rec"]["c"][0] for r in meas)
        dy = sorted(r["clone"]["c"][1] - r["rec"]["c"][1] for r in meas)
        mx, my = dx[len(dx) // 2], dy[len(dy) // 2]
        for r in meas:
            r["moved"] = round(math.hypot(r["clone"]["c"][0] - r["rec"]["c"][0] - mx,
                                          r["clone"]["c"][1] - r["rec"]["c"][1] - my))
            if r["moved"] > FAR:  # likely another instance of the text: its colours say nothing about this one
                r["far"] = True
                r["penalty"], r["impact"] = 0.5, 0
    return rows


def match_lines(labels: list[dict], lines: list[tuple[str, tuple]]) -> tuple[dict[int, dict], list[int]]:
    """Image vs image: each recorded label's box on the other image's OCR lines, the same text (else the run of
    words inside a longer line, its box cut by character share), nearest to the recorded spot after the median shift
    of single matches; and the labels found nowhere."""
    norms = [norm(t) for t, _ in lines]
    cands: dict[int, list[dict]] = {}
    for i, lb in enumerate(labels):
        for alt in trimmed(lb["text"]):
            exact = [{"box": tuple(b)} for (t, b), n in zip(lines, norms) if n == alt]
            if not exact:
                for (t, b), n in zip(lines, norms):
                    k = f" {n} ".find(f" {alt} ")
                    if k >= 0 and n:
                        w = (b[2] - b[0]) / len(n)
                        exact.append({"box": (b[0] + w * k, b[1], b[0] + w * (k + len(alt)), b[3])})
            if exact:
                cands[i] = exact
                break
    ctr = lambda b: ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)  # noqa: E731
    uniq = [(ctr(c[0]["box"]), ctr(labels[i]["box"])) for i, c in cands.items() if len(c) == 1]
    shift = ((sorted(c[0] - r[0] for c, r in uniq)[len(uniq) // 2], sorted(c[1] - r[1] for c, r in uniq)[len(uniq) // 2])
             if uniq else (0.0, 0.0))
    chosen = {i: pick(c, ctr(labels[i]["box"]), shift) for i, c in cands.items()}
    return chosen, [i for i in range(len(labels)) if i not in chosen]


def image_pair(rec_path: Path, rec_lines, clone_path: Path, clone_lines, is_label, size=(1280, 720)) -> dict:
    """The same comparison with OCR on both sides (no DOM): rows, tables and score. Both images are resized to
    `size` first, boxes with them."""
    import numpy as np
    from PIL import Image

    def load(path, lines):
        im = Image.open(path).convert("RGB")
        sx, sy = size[0] / im.width, size[1] / im.height
        return np.asarray(im.resize(size)), [(t, (b[0] * sx, b[1] * sy, b[2] * sx, b[3] * sy)) for t, b in lines]
    ra, rl = load(rec_path, rec_lines)
    ca, cl = load(clone_path, clone_lines)
    seen, labels = set(), []
    for t, b in rl:
        if is_label(t) and norm(t) not in seen:
            seen.add(norm(t))
            labels.append({"text": t, "box": list(b)})
    chosen, missing = match_lines(labels, cl)
    rows = compare(ra, labels, video_like(ca), chosen)
    hay = " " + " | ".join(norm(t) for t, _ in cl) + " "
    tabs = table_findings(rl, is_label, lambda h: any(f" {a} " in hay for a in trimmed(h)), [])
    return {"rows": rows, "tables": tabs, "score": score(rows), "layout": layout_lines(rows)}


def gates(r: dict) -> list[str]:
    if "rec" not in r or r.get("far") or r["area"] < MIN_AREA:
        return []
    return ([f"background ΔE {r['de_bg']}"] if r["de_bg"] > T_BG else []) + \
        ([f"text colour ΔE {r['de_fg']}"] if r["de_fg"] > T_FG else []) + \
        ([f"size {math.exp(r['size']):.2f}x"] if r["size"] > T_SIZE else [])


def score(rows: list[dict]) -> float | None:
    num = den = 0.0
    for r in rows:
        if "penalty" in r or r.get("missing"):
            w = math.sqrt(r["area"])
            num += w * (1.0 if r.get("missing") else r["penalty"])
            den += w
    return round(1 - num / den, 3) if den else None


def describe(r: dict) -> str:
    """One fix line for a measured label."""
    what = f"'{r['text']}'" + (f" ({r['el']})" if r.get("el") else "")
    if r.get("far"):
        return what + f": {r['moved']} px from where the recording puts it (after the screen's common shift)"
    parts = []
    if r["de_bg"] >= 10:
        parts.append(f"background {rgb_s(r['rec']['bg'])} in the recording, {rgb_s(r['clone']['bg'])} here "
                     f"(ΔE {r['de_bg']:.0f})" + (f"; css {r['css_bg']}" if r.get("css_bg") else ""))
    if r["de_fg"] >= 10:
        parts.append(f"text {rgb_s(r['rec']['fg'] or [0, 0, 0])} in the recording, {rgb_s(r['clone']['fg'] or [0, 0, 0])} here "
                     f"(ΔE {r['de_fg']:.0f})" + (f"; css {r['css_color']}" if r.get("css_color") else ""))
    if r["size"] >= 0.08:
        if r.get("font_px"):
            want = r["font_px"] * r["rec"]["h"] / r["clone"]["h"]
            parts.append(f"text {want:.0f}px in the recording vs {r['font_px']:.0f}px here "
                         f"(ink {r['rec']['h']:.0f} vs {r['clone']['h']:.0f} px)")
        else:
            parts.append(f"text ink {r['rec']['h']:.0f} px tall in the recording vs {r['clone']['h']:.0f} px here")
    if r.get("moved", 0) > DISPLACED:
        parts.append(f"{r['moved']} px from where the recording puts it (after the screen's common shift)")
    return what + ": " + ("; ".join(parts) if parts else "same look")


# ---------------------------------------------------------------- project inputs
def screens(root: Path) -> list[tuple[str, str]]:
    from compare_sheet import screens as cs_screens  # noqa: PLC0415
    return cs_screens(root)


def packet(root: Path, sid: str) -> dict | None:
    p = root / "clone" / "private" / "packets" / sid / "packet.json"
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def frame_lines(root: Path, frame_id: str, path: Path) -> list[tuple[str, tuple]]:
    """Every OCR line of a key frame (prep's cache clone/frames/<video>/ocr_words.json, else OCR now)."""
    video, stem = frame_id.split("/", 1) if "/" in frame_id else (path.parent.name, path.stem)
    try:
        c = json.loads((root / "clone" / "frames" / video / "ocr_words.json").read_text())
        ws = c["frames"].get(stem)
        if ws:
            return [(w[0], tuple(w[1:5])) for w in ws]
    except (OSError, ValueError, KeyError):
        pass
    sys.path.insert(0, str(HERE.parents[1] / "verify-benchmark" / "scripts"))
    from frame_evidence import ocr_boxes  # noqa: PLC0415
    return ocr_boxes(path)


def ui_texts(root: Path) -> set[str]:
    """Every recorded interface label of the project (packet checklist items of kind "ui", normalised): the only OCR
    lines this check reads as labels or prints. Personal data is masked out of them by prep."""
    out = set()
    for p in (root / "clone" / "private" / "packets").glob("*/packet.json"):
        try:
            out |= {norm(c["text"]) for c in json.loads(p.read_text()).get("checklist", []) if c.get("kind") == "ui"}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def state_labels(root: Path, pk: dict, frame: dict, private: list[str], ui: set[str]) -> list[dict]:
    """The frame's labels with boxes: its OCR lines (prep's cache) that are recorded interface labels; else its own
    checklist items (the checklist lists a text once per screen, so a later key frame lacks the shared ones)."""
    lines = frame_lines(root, frame["frame"], root / frame["path"])
    labs = [{"text": t, "box": list(b)} for t, b in lines if norm(t) in ui and label_ok(t, private)]
    return labs or [{"text": c["text"], "box": c["box"]} for c in pk.get("checklist", [])
                    if c.get("frame") == frame["frame"] and c.get("kind") == "ui" and label_ok(c["text"], private)]


def hexc(c) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, int(round(v)))) for v in c))


def frame_tokens(root: Path, sids: list[str] | None = None) -> dict[str, list[dict]]:
    """Per screen (packet id), the measured style of each recorded interface label on its first key frame, for a
    brief to print before a screen is built: {sid: [{"label", "text", "background", "font_px", "ink_px", "line_px",
    "box"}]}, biggest text box first. Colours are what the recording shows (thin coloured text reads a little paler
    than its CSS colour after video compression); font_px = ink height x FONT_PER_INK, the CSS font-size that renders
    that ink height; line_px = the OCR line box height. Labels with personal data never appear (label_ok)."""
    import numpy as np
    from PIL import Image
    from text_coverage import private_terms  # noqa: PLC0415
    private, ui, out = private_terms(root), ui_texts(root), {}
    for pf in sorted((root / "clone" / "private" / "packets").glob("*/packet.json")):
        sid = pf.parent.name
        if sids and sid not in sids:
            continue
        pk = packet(root, sid)
        if not pk or not pk.get("key_frames"):
            continue
        kf = pk["key_frames"][0]
        try:
            arr = np.asarray(Image.open(root / kf["path"]).convert("RGB"))
        except OSError:
            continue
        rows = []
        for lb in state_labels(root, pk, kf, private, ui):
            m = measure(arr, lb["box"])
            if m is None:
                continue
            b = lb["box"]
            rows.append({"label": lb["text"], "text": hexc(m["fg"]) if m["fg"] else "mixed", "background": hexc(m["bg"]),
                         "font_px": round(m["h"] * FONT_PER_INK), "ink_px": round(m["h"], 1),
                         "line_px": round(b[3] - b[1], 1), "box": [round(v) for v in b]})
        rows.sort(key=lambda r: -(r["box"][2] - r["box"][0]) * (r["box"][3] - r["box"][1]))
        out[sid] = rows
    return out


# ---------------------------------------------------------------- the render
FIND_JS = """(labels) => {
  const norm = s => (String(s).toLowerCase().match(/[a-z0-9&]+/g) || []).join(' ');
  const skip = new Set(%s);
  const want = new Map(); labels.forEach((alts, i) => alts.forEach(a => { if (!want.has(a)) want.set(a, i); }));
  const vis = el => { const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0) return false;
    const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const bgOf = el => { for (let e = el; e; e = e.parentElement) { const c = getComputedStyle(e).backgroundColor;
    if (c && c !== 'transparent' && !/rgba\\([^)]*,\\s*0\\)$/.test(c)) return c; } return 'rgb(255, 255, 255)'; };
  const sx = window.scrollX, sy = window.scrollY, out = {};
  const desc = el => el.tagName.toLowerCase() + (el.classList.length ? '.' + [...el.classList].slice(0, 2).join('.') : '')
    + (el.getAttribute('role') ? '[role=' + el.getAttribute('role') + ']' : '');
  const add = (i, el, r) => { (out[i] = out[i] || []).push({box: [r.left + sx, r.top + sy, r.right + sx, r.bottom + sy],
    el: desc(el), css_color: getComputedStyle(el).color, css_bg: bgOf(el),
    font_px: parseFloat(getComputedStyle(el).fontSize), weight: getComputedStyle(el).fontWeight}); };
  for (const el of document.body.querySelectorAll('*')) {
    if (skip.has(el.tagName)) continue;
    let t, r = null;
    if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') { t = norm(el.value || el.placeholder || ''); }
    else if (el.tagName === 'SELECT') { t = norm(el.selectedOptions[0] ? el.selectedOptions[0].text : ''); }
    else { t = norm(el.innerText || ''); }
    if (!t || !want.has(t) || !vis(el)) continue;
    if (!['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName)) {
      if ([...el.children].some(c => norm(c.innerText || '') === t)) continue;
      const rg = document.createRange(); rg.selectNodeContents(el);
      const rs = [...rg.getClientRects()].filter(q => q.width > 0 && q.height > 0);
      if (rs.length) r = {left: Math.min(...rs.map(q => q.left)), top: Math.min(...rs.map(q => q.top)),
                          right: Math.max(...rs.map(q => q.right)), bottom: Math.max(...rs.map(q => q.bottom))};
    }
    if (!r) { const b = el.getBoundingClientRect(), cs = getComputedStyle(el), px = k => parseFloat(cs[k]) || 0;
      const fs = px('fontSize'), cy = (b.top + b.bottom) / 2;
      const l = b.left + px('borderLeftWidth') + px('paddingLeft'), rr = b.right - px('borderRightWidth') - px('paddingRight');
      const top = b.top + px('borderTopWidth') + 1, bot = b.bottom - px('borderBottomWidth') - 1;
      r = {left: l, right: Math.min(rr, l + fs * 0.6 * t.length), top: Math.max(top, cy - fs * 0.65), bottom: Math.min(bot, cy + fs * 0.65)}; }
    add(want.get(t), el, r);
  }
  const extra = [];
  for (const el of document.body.querySelectorAll('[placeholder], input[value], option:checked'))
    extra.push(el.getAttribute('placeholder') || el.value || el.textContent);
  const empty = [...document.body.querySelectorAll('*')].filter(el => vis(el) && el.children.length === 0
    && /^(no |nothing |none |empty)/i.test((el.innerText || '').trim()) && (el.innerText || '').length < 60)
    .map(el => { const b = el.getBoundingClientRect(); return {text: el.innerText.trim(), x: b.left + sx, y: b.top + sy}; });
  return {found: out, text: norm(document.body.innerText + ' | ' + extra.join(' | ')), empty,
          links: [...document.querySelectorAll('a[href]')].map(a => a.href)};
}""" % SKIP_TAGS


def open_route(browser, base: str, route: str, vw: int, vh: int, fills: dict, shot: Path):
    """Reset, open the route, sign in as compare_sheet does, full-page screenshot. Returns the page (caller closes
    its context)."""
    from reach import has_password, norm as unorm, sign_in  # noqa: PLC0415
    urllib.request.urlopen(urllib.request.Request(base + "/__bench/reset", data=b"{}", method="POST",
                                                  headers={"Content-Type": "application/json"}), timeout=30).read()
    ctx = browser.new_context(viewport={"width": vw, "height": vh})
    page = ctx.new_page()
    for _ in range(2):
        page.goto(base + route, wait_until="load", timeout=15000)
        try:
            page.wait_for_load_state("networkidle", timeout=1500)
        except Exception:  # noqa: BLE001 - a polling page never idles
            pass
        if unorm(page.url) == unorm(base + route) or not has_password(page) or not sign_in(page, fills):
            break
    page.wait_for_timeout(200)
    page.screenshot(path=str(shot), full_page=True)
    return page


def pick(cands: list[dict], want_c: tuple[float, float], shift: tuple[float, float]) -> dict:
    return min(cands, key=lambda c: math.hypot((c["box"][0] + c["box"][2]) / 2 - want_c[0] - shift[0],
                                               (c["box"][1] + c["box"][3]) / 2 - want_c[1] - shift[1]))


def match_dom(labels: list[dict], facts: dict) -> tuple[dict[int, dict], list[int]]:
    """{label index: chosen DOM candidate} (nearest to the recorded spot after the median shift of the labels with a
    single candidate) and the indices of labels the page does not show anywhere (not even inside a longer text)."""
    found = {int(k): v for k, v in facts["found"].items()}
    ctr = lambda b: ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)  # noqa: E731
    uniq = [(ctr(found[i][0]["box"]), ctr(lb["box"])) for i, lb in enumerate(labels) if len(found.get(i, [])) == 1]
    if uniq:
        dx = sorted(c[0] - r[0] for c, r in uniq)
        dy = sorted(c[1] - r[1] for c, r in uniq)
        shift = (dx[len(dx) // 2], dy[len(dy) // 2])
    else:
        shift = (0.0, 0.0)
    chosen = {i: pick(c, ctr(labels[i]["box"]), shift) for i, c in found.items()}
    hay = f" {facts['text']} "
    missing = [i for i, lb in enumerate(labels) if i not in chosen
               and not any(f" {a} " in hay for a in trimmed(lb["text"]))]
    return chosen, missing


def table_findings(lines, is_label, present, empty: list[dict], shift=(0.0, 0.0)) -> list[str]:
    """A recorded table whose headers the render mostly lacks, with the render's empty-state text nearest to where
    the table should be (after the screen's common shift)."""
    out = []
    for t in tables(lines, is_label):
        shown = [h for h in t["headers"] if present(h)]
        if len(shown) * 2 < len(t["headers"]):
            msg = (f"table missing: the recording shows a table with columns {', '.join(t['headers'])} and "
                   f"{t['rows']} rows; this render shows {len(shown)} of those headers")
            near = [e for e in empty if math.hypot(e["x"] - t["x"] - shift[0], e["y"] - t["y"] - shift[1]) < 200]
            if near:
                e = min(near, key=lambda e: math.hypot(e["x"] - t["x"] - shift[0], e["y"] - t["y"] - shift[1]))
                msg += f" and the empty state '{e['text']}' instead"
            out.append(msg)
    return out


def run_screen(browser, root: Path, base: str, sid: str, route: str, frame_rel: str, frame_id: str, labels,
               vw: int, vh: int, fills: dict, out_dir: Path, private: list[str], lines=None) -> tuple[dict, dict]:
    import numpy as np
    from PIL import Image
    fpath = root / frame_rel
    im = Image.open(fpath).convert("RGB")
    sx, sy = vw / im.width, vh / im.height
    if (sx, sy) != (1.0, 1.0):
        im = im.resize((vw, vh))
        labels = [{**lb, "box": [lb["box"][0] * sx, lb["box"][1] * sy, lb["box"][2] * sx, lb["box"][3] * sy]}
                  for lb in labels]
    shot = out_dir / f"{sid.replace('/', '_')}.png"
    page = open_route(browser, base, route, vw, vh, fills, shot)
    try:
        facts = page.evaluate(FIND_JS, [trimmed(lb["text"]) for lb in labels])
    finally:
        page.context.close()
    chosen, missing = match_dom(labels, facts)
    rows = compare(np.asarray(im), labels, video_like(np.asarray(Image.open(shot).convert("RGB"))), chosen)
    for i in missing:
        rows[i]["missing"] = True
    for i, r in enumerate(rows):  # present somewhere but not as one element: not missing, not measured
        if i not in chosen and i not in missing:
            r.pop("missing", None)
            r["split"] = True
    if lines is None:
        lines = frame_lines(root, frame_id, fpath)
    if (sx, sy) != (1.0, 1.0):
        lines = [(t, (b[0] * sx, b[1] * sy, b[2] * sx, b[3] * sy)) for t, b in lines]
    hay = f" {facts['text']} "
    meas = [r for r in rows if "rec" in r]
    shift = ((sorted(r["clone"]["c"][0] - r["rec"]["c"][0] for r in meas)[len(meas) // 2],
              sorted(r["clone"]["c"][1] - r["rec"]["c"][1] for r in meas)[len(meas) // 2]) if meas else (0.0, 0.0))
    tabs = table_findings(lines, lambda t: label_ok(t, private),
                          lambda h: any(f" {a} " in hay for a in trimmed(h)), facts["empty"], shift)
    return {"id": sid, "route": route, "frame": frame_rel, "rows": rows, "tables": tabs, "score": score(rows),
            "layout": layout_lines(rows)}, facts


def sub_links(facts: dict, base: str, route: str, listed: set[str]) -> list[str]:
    from urllib.parse import urlsplit  # noqa: PLC0415
    out = []
    r = route.split("?")[0].rstrip("/")
    for h in facts.get("links", []):
        u = urlsplit(h)
        if f"{u.scheme}://{u.netloc}" != base.rstrip("/"):
            continue
        p = u.path + (f"?{u.query}" if u.query else "")
        if (u.path.startswith(r + "/") or (u.path.rstrip("/") == r and u.query)) and p not in listed:
            out.append(p)
    return list(dict.fromkeys(out))[:12]


def verdict(res: dict) -> list[str]:
    """RED lines of one screen: every label over a threshold (see T_BG), and every missing table."""
    red = []
    for r in res["rows"]:
        g = gates(r)
        if g:
            red.append(f"{res['id']}: {describe(r)} [{', '.join(g)}]")
    return red + [f"{res['id']}: {t}" for t in res["tables"]]


def span_ratio(rows: list[dict]) -> float | None:
    """Rendered / recorded vertical span of the measured labels (4+ labels over SPREAD_MIN px recorded), else None."""
    meas = [r for r in rows if "rec" in r and "clone" in r]
    ry = [r["rec"]["c"][1] for r in meas]
    cy = [r["clone"]["c"][1] for r in meas]
    if len(meas) < 4 or max(ry) - min(ry) < SPREAD_MIN or max(cy) <= min(cy):
        return None
    return (max(cy) - min(cy)) / (max(ry) - min(ry))


def span_line(ratio: float, where: str = "the labels span") -> str:
    return (f"layout: {where} {round(abs(ratio - 1) * 100)}% {'taller' if ratio > 1 else 'shorter'} than the recording "
            "(row height, line spacing, padding or font size): fix it as Structural")


def layout_lines(rows: list[dict], app_ratio: float = 1.0) -> list[str]:
    """What moves the whole screen, which the per-label position (after the common shift) cannot show: the labels
    sitting together lower/higher or left/right of the recording, and their vertical span running taller or shorter
    than the app's usual ratio (app_ratio, reported once by app_layout). A recorded frame scrolled down also shifts
    every label, so these are lines to check, never a RED."""
    meas = [r for r in rows if "rec" in r and "clone" in r]
    if len(meas) < 3:
        return []
    out = []
    for axis, (lo, hi) in ((1, ("higher", "lower")), (0, ("further left", "further right"))):
        d = sorted(r["clone"]["c"][axis] - r["rec"]["c"][axis] for r in meas)
        m = d[len(d) // 2]
        share = sum(abs(x - m) <= SHIFT_TOL for x in d) / len(d)
        if abs(m) >= SHIFT_PX and share >= SHIFT_SHARE:
            out.append(f"layout: the content sits {abs(round(m))} px {hi if m > 0 else lo} than the recording "
                       f"({round(share * 100)}% of {len(d)} labels move together): a band above or beside it differs "
                       "(an extra or taller title, header, mark or margin); fix it as Structural unless the recorded "
                       "frame is scrolled")
    ratio = span_ratio(rows)
    if ratio is not None and abs(math.log(ratio)) >= SPREAD_LN and abs(math.log(ratio / app_ratio)) >= (
            SPREAD_SCREEN_LN if app_ratio != 1.0 else SPREAD_LN):
        out.append(span_line(ratio))
    return out


def app_layout(results: list[dict]) -> tuple[float, str | None]:
    """(the app's usual span ratio, one line naming it) when most measured screens run taller or shorter than their
    recordings by the same kind of amount: a shared row height, line height or font size, fixed once in the shell
    or the shared stylesheet. (1.0, None) otherwise."""
    rs = sorted(r for r in (span_ratio(x.get("rows") or []) for x in results) if r is not None)
    if len(rs) < 3:
        return 1.0, None
    med = rs[len(rs) // 2]
    same = [r for r in rs if abs(math.log(r)) >= SPREAD_LN and (r > 1) == (med > 1)]
    if abs(math.log(med)) < SPREAD_LN or len(same) * 2 < len(rs):
        return 1.0, None
    return med, span_line(med, f"on {len(same)} of {len(rs)} measured screens the labels span about") + \
        " once, in the shared stylesheet; a screen line below is a screen that differs from that"


def report(res: dict, top: int | None = None) -> list[str]:
    rows = res["rows"]
    meas = sorted((r for r in rows if "impact" in r), key=lambda r: -r["impact"])
    miss = [r["text"] for r in rows if r.get("missing")]
    n = sum("rec" in r for r in rows)
    sc = res["score"]
    head = (f"{res['id']} {res['route']}: style {sc:.2f}" if sc is not None else f"{res['id']} {res['route']}: style -")
    head += f" ({n} labels measured, {len(miss)} missing of {len(rows)})"
    out = [head] + [f"  {x}" for x in res.get("layout", layout_lines(rows))]
    out += [f"  {describe(r)}" for r in meas[:top] if r["impact"] > 0 and (r["penalty"] >= 0.25 or r.get("moved", 0) > DISPLACED)]
    if miss:
        out.append(f"  missing ({len(miss)}): " + " · ".join(miss))  # every missing label
    out += [f"  {t}" for t in res["tables"]]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project")
    ap.add_argument("--base-url", help="the running clone (not needed with --tokens)")
    ap.add_argument("--screen", action="append", default=[], help="only this screen id (repeatable)")
    ap.add_argument("--top", type=int, help="mismatches listed per screen (default all)")
    ap.add_argument("--json", action="store_true", help="print the full result as JSON")
    ap.add_argument("--brief", action="store_true", help="only one line per RED screen (quick_check)")
    ap.add_argument("--tokens", action="store_true",
                    help="print each key frame's measured label styles (text, background, font px); no render")
    a = ap.parse_args(argv)
    root = Path(a.project).resolve()
    if a.tokens:  # no render: the recorded side only
        for sid, rows in frame_tokens(root, a.screen or None).items():
            print(f"{sid}: " + "; ".join(f"'{r['label']}' text {r['text']} on {r['background']} ~{r['font_px']}px"
                                         for r in rows[:a.top]))
        return 0
    if not a.base_url:
        ap.error("--base-url is required (except with --tokens)")
    base = a.base_url.rstrip("/")
    t0 = time.time()
    try:
        cfg = json.loads((root / "clone" / "config.json").read_text())
    except (OSError, ValueError):
        cfg = {}
    vw, vh = (int(x) for x in (cfg.get("viewport") or [1280, 720]))
    from reach import golden_fills  # noqa: PLC0415
    from text_coverage import private_terms  # noqa: PLC0415
    private, fills, ui = private_terms(root), golden_fills(root), ui_texts(root)
    items = screens(root)
    if a.screen:
        items = [it for it in items if it[0] in set(a.screen)]
    if not items:
        print("style_diff: no clone/trace/screens.md line (`sNNN | /route | description`) to compare")
        return 2
    out_dir = root / "clone" / "private" / "style_diff"
    out_dir.mkdir(parents=True, exist_ok=True)
    listed = {r for _, r in items}
    results, skipped, probed = [], [], {}
    from playwright.sync_api import sync_playwright  # noqa: PLC0415
    import os  # noqa: PLC0415
    with sync_playwright() as pw:
        exe = os.environ.get("PW_EXE")
        browser = pw.chromium.launch(**({"executable_path": exe} if exe else {}))
        try:
            for sid, route in items:
                pk = packet(root, sid)
                if not pk or not pk.get("key_frames") or ":" in route:
                    skipped.append(f"{sid}: {'route has a :param' if ':' in route else 'no packet key frame'}")
                    continue
                kf = pk["key_frames"][0]
                try:
                    own_labs = state_labels(root, pk, kf, private, ui)
                    res, facts = run_screen(browser, root, base, sid, route, kf["path"], kf["frame"], own_labs,
                                            vw, vh, fills, out_dir, private)
                except Exception as e:  # noqa: BLE001 - one screen that will not open is reported, not fatal
                    skipped.append(f"{sid}: {type(e).__name__}: {str(e).splitlines()[0][:100]}")
                    continue
                results.append(res)
                # other recorded states of this screen (a dialog over it): a sub-route link that shows them
                own = {norm(lb["text"]) for lb in own_labs}
                links = sub_links(facts, base, route, listed)
                shows = lambda txt, labs: [lb for lb in labs if any(f" {x} " in txt for x in trimmed(lb))]  # noqa: E731
                for st in pk.get("states") or []:
                    fr = next((k for k in pk["key_frames"] if k["path"] == st["key_frame"]), None)
                    if fr is None or fr["frame"] == kf["frame"] or not links:
                        continue
                    labs = state_labels(root, pk, fr, private, ui)
                    alls = list(dict.fromkeys(norm(lb["text"]) for lb in labs))
                    distinct = [x for x in alls if x not in own]
                    here = f" {facts['text']} "
                    base_all, base_dist = len(shows(here, alls)), len(shows(here, distinct))
                    # beat the row's own render: 2+ more of the state's own labels, or 1 more and more labels in all
                    best, key = None, (base_dist + 1, base_all)
                    for ln in links:
                        if ln not in probed:
                            page = open_route(browser, base, ln, vw, vh, fills, out_dir / "probe.png")
                            try:
                                probed[ln] = " " + page.evaluate(FIND_JS, [])["text"] + " "
                            finally:
                                page.context.close()
                        txt = probed[ln]
                        k = (len(shows(txt, distinct)), len(shows(txt, alls)))
                        if k > key:
                            best, key = ln, k
                    if best:
                        try:
                            r2, _ = run_screen(browser, root, base, st["id"], best, fr["path"], fr["frame"], labs,
                                               vw, vh, fills, out_dir, private)
                            r2["state_of"] = sid
                            results.append(r2)
                        except Exception as e:  # noqa: BLE001
                            skipped.append(f"{st['id']}: {type(e).__name__}: {str(e).splitlines()[0][:100]}")
        finally:
            browser.close()
    app_ratio, app_line = app_layout(results)
    for r in results:   # per-screen layout lines against the app's usual span (its own line says it once)
        r["layout"] = layout_lines(r["rows"], app_ratio)
    red = [ln for r in results for ln in verdict(r)]
    (root / "clone" / "private" / "style_diff.json").write_text(json.dumps(
        {"screens": results, "skipped": skipped, "red": red,
         "thresholds": {"T_BG": T_BG, "T_FG": T_FG, "T_SIZE": T_SIZE, "MIN_AREA": MIN_AREA}}, indent=1))
    if a.json:
        print(json.dumps(results, indent=1))
    elif a.brief:
        # quick_check's view. Only a missing table is RED here: label colour and size mismatches are WARN, worst
        # screens first. Most screens of a faithful build reach a label threshold, the per-screen
        # score tracks how alike two screens look only weakly, and fixing the three worst
        # mismatches with broad CSS rules can add as many new ones. As a gate it would never go
        # GREEN; as a ranked list it says which element to change first.
        worst = [(float("inf"), f"WARN app: {app_line}")] if app_line else []
        for r in results:
            over = sorted((x for x in r["rows"] if gates(x)), key=lambda x: -x["impact"])
            if over:
                worst.append((over[0]["impact"], f"WARN {r['id']} {r['route']}: {len(over)} label(s) over the style "
                                                 f"thresholds, worst {describe(over[0])}"))
            for t in r["tables"]:
                print(f"RED {r['id']} {r['route']}: {t}")
            for ln in r.get("layout") or []:   # a whole-screen move outranks any one label: listed first
                worst.append((float("inf"), f"WARN {r['id']} {r['route']}: {ln}"))
        for _, ln in sorted(worst, key=lambda w: -w[0]):  # every screen, worst first
            print(ln)
        print(f"style: details per screen: style_diff.py {root} --base-url <url> [--screen sNNN]; change the one "
              f"element named (its class), not a page-wide rule")
        red = [t for r in results for t in r["tables"]]
    else:
        if app_line:
            print(f"app: {app_line}")
        for r in sorted(results, key=lambda r: (r["score"] is None, r["score"] or 0)):
            print("\n".join(report(r, a.top)))
        for s in skipped:
            print(f"skipped {s}")
        for ln in red:
            print(f"RED {ln}")
        sc = [r["score"] for r in results if r["score"] is not None]
        print(f"style: mean {sum(sc) / len(sc):.2f} over {len(sc)} screens" if sc else "style: no screen scored")
    print(f"RESULT: {'RED' if red else 'GREEN'} {len(red)} mismatches over thresholds, {len(results)} screens "
          f"({time.time() - t0:.0f}s)")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
