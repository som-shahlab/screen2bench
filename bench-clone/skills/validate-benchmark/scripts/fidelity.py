"""Score how closely the clone matches the recordings: recorded frame vs clone screenshot, pair by pair. Model-free.

Usage: python3 fidelity.py [--task ID ...] [--routes-only] [--base-url URL]   (run from your project dir)

Pairs:
  golden  each golden step anchored to a trace line (the step's own "trace": {"video", "frame"}, else the "trace" of
          the milestone the step marks) is replayed in the clone (walk_golden.walk); the clone screenshot after that
          step is paired with the line's frame_after (else the next line's frame): the screen the action produced.
  route   each clone/trace/screens.md line (`id | route | frames | description`) pairs the route's start screenshot
          (env.start at the config clock) with the best of the screen's frames: every frame screens.md cites, plus
          trace frames on that screen (line screen id, or a recorded url/route). Best = highest interface-word F-score
          with the clone screenshot (data masked); recorded as frame_choice best_of_N with the runner-up's overlap
          and the first-cited frame's own scores (first_cited), so the choice can be audited.
State: a pair is different-state (state_mismatch lists why; never when its recall is under RECALL_MISSING 0.3, a missing
  screen) when under 0.2 of the frame's data words (the masked
  state values, digits, dates) are in the clone's OCR AND a dialog or scroll differs (a dialog the trace records
  for the frame vs the clone's DOM; or the frame lacks the clone's top-of-page lines, read as scrolled). Such pairs
  compare another patient or view, not fidelity: totals exclude them (totals_all includes them), they never WARN,
  and REVIEW.md lists them separately.
Per pair (the frame is resized to the clone viewport first):
  recall     share of the frame's OCR interface words found in the clone's OCR. Interface words = each OCR line with
             data masked (check_ui_text.ui_part: clone state values, digits, dates, day/month names); found = the same
             word, or within check_ui_text's OCR slip allowance (1 edit at 5+ letters, 2 at 9+), each clone word used
             once. precision = the reverse (clone words found in the frame).
  token_fscore  Counter F-score (harmonic mean of precision and recall) of whitespace tokens (lowercase, edge
             punctuation stripped, dates/times as <DATE>/<TIME>) on the raw OCR text, no masking. For cross-checking only.
  layout     OCR lines found on both sides by text (same masked words, slips allowed; nearest when repeated):
             median centre offset in px, the share within 24 px, the p90 offset, and displaced_48px: the matched lines
             whose offset differs from the pair's median offset vector by more than 48 px (a moved panel, not a
             scrolled page; median and share average it away).
  tiles      tile_ssim_min: SSIM map averaged on a 4x4 grid, each tile scored against the best-aligned of the
             screen's frames (the highest-scoring candidate frame for that tile; golden pairs have one), then the worst
             tile and its [row, col]. Sees a moved box with no text (an empty textarea) that OCR lines cannot.
  ssim       F3b: grey SSIM (skimage defaults: 7x7 uniform window, sample covariance, data_range 255) at the clone
             viewport size; numpy fallback computes the same. Reported, never gated.
Coverage:
  screens    share of screens.md routes that load: goto succeeds and the page text differs from an unknown route's.
  controls   share of distinct trace action targets (click/type/select/... lines) that are the visible name of some
             control (text, aria-label, title, placeholder or label) on a route or golden state of the clone.
  anchored   share of reviewed trace lines (clone/trace/*.jsonl, not .draft) some golden step is anchored to.
             Reported, not gated: anchors are per milestone (2-20 per task), so this is far below 1 by design.
Output: clone/evidence/fidelity.json (pairs, screens, totals as median + IQR) and clone/evidence/fidelity-<ts>/
(pairs/*.png side by side, recording left and clone right; REVIEW.md, pairs worst-first by recall with the missing
interface words). RESULT: RED (exit 1) when no pair at all was scored; else GREEN, or WARN when a same-state pair's recall is under 0.8 or screen/control coverage is under 1.0,
or a same-state pair (recall >= 0.8) has:
  - label: a missing frame word (3+ letters, not a stopword) that is interface vocabulary: a word of the reviewed trace
    (action targets, observations, expected changes) or of clone/trace/*.md (screens.md, controls.md). OCR junk is
    not in that vocabulary. A word missing on pairs of 3+ screens is one shell-label line instead of one per pair.
    A good build misses many such words (other records' values, shell text), so every one is listed in REVIEW.md
    and the WARN names only words missing since the previous fidelity.json (a regression); the first run prints
    one summary line.
  - layout: displaced_48px >= DISPLACED_WARN, or tile_ssim_min < TILE_SSIM_WARN (calibrated on unmodified reruns
    of a real build: at most 1 in 20 pairs fires).
No RED until thresholds are calibrated on real builds. Frames and OCR are local (gitignored): run this where the
recordings were traced. Frame OCR boxes are cached in clone/frames/<video>/ocr_boxes.json.
Cannot see: colour beyond SSIM, data correctness (masked), screens no anchor or screens.md line cites.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import milestones  # noqa: E402
from bench_common import BenchError, Env, build_note, die, find_root, load_config, load_tasks, task_clock  # noqa: E402
from check_ui_text import _near, state_strings, ui_part, words  # noqa: E402
from frame_evidence import find_frame, ocr_boxes  # noqa: E402
from walk_golden import new_page, open_browser, open_path, walk  # noqa: E402

RECALL_WARN = 0.8
RECALL_MISSING = 0.3  # a pair this far below is a missing or wrong screen, never excused as a different state: a build
                      # serving one page for 26 recorded screens had 22 pairs at 0.01-0.07 excluded as 'different state'
DATA_OVERLAP_MIN = 0.2
DIALOG_WORDS = re.compile(r"\b(dialog|modal|pop-?up|overlay|lightbox)\b", re.I)
CLONE_VIEW_JS = """() => ({scrolled: window.scrollY > 0 || document.scrollingElement.scrollTop > 0,
  dialog: [...document.querySelectorAll('[role=dialog], [role=alertdialog], dialog[open], [aria-modal=true]')]
    .some(el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; })})"""
NEAR_PX = 24
FAR_PX = 48
# Layout bars: the tightest pair that leaves at most 1 of 31 pairs firing on two unmodified reruns of a real build
# (an EMR and a fax clone: base max displaced_48px 3, base min tile_ssim_min 0.32).
DISPLACED_WARN = 3
TILE_SSIM_WARN = 0.32
TILE_GRID = 4
SHELL_SCREENS = 3
STOPWORDS = set("the and for with from not this that are was has have you your all any its into onto over under per "
                "via but can will one two off out see now new".split())
NOT_FOUND_PROBE = "/__fidelity_no_such_route__"
ACTION_TYPES = {"click", "double_click", "right_click", "type", "select", "hover", "drag"}
NAMES_JS = """() => {
  const vis = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity !== 0; };
  const sel = 'button, a[href], input, select, textarea, [role=button], [role=link], [role=tab], [role=menuitem], '
            + '[role=checkbox], [role=radio], [role=option], [role=textbox], [role=combobox], [role=switch], summary, '
            + 'th, h1, h2, h3, h4, h5, h6, label, legend';
  const out = [];
  for (const el of document.querySelectorAll(sel)) if (vis(el) || (el.labels && el.labels.length)) {
    for (const line of (el.innerText || '').split('\\n')) if (line.trim()) out.push(line.trim());
    for (const a of ['aria-label', 'title', 'placeholder']) if (el.getAttribute(a)) out.push(el.getAttribute(a));
    if (el.labels) for (const l of el.labels) out.push(l.innerText.trim());
    if (el.type === 'button' || el.type === 'submit') if (el.value) out.push(el.value);
  }
  return out;
}"""


# ---------------------------------------------------------------- F3a / F3b (kept identical to the scorecard)
_MON = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_FDATE = re.compile(r"^(\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}-\d{1,2}-\d{2,4})$")
_FTIME = re.compile(r"^\d{1,2}:\d{2}(:\d{2})?(am|pm)?$")


def f3a_tokens(text: str) -> Counter:
    t = text.lower()
    t = re.sub(_MON + r"\s+\d{1,2},?\s+\d{4}", " <date> ", t)
    t = re.sub(r"(\d{1,2}:\d{2}(?::\d{2})?)\s*(am|pm)\b", r"\1\2", t)
    out = []
    for w in t.split():
        w = w.strip(".,;:()[]{}\"'!?|")
        if not w:
            continue
        out.append("<DATE>" if w == "<date>" or _FDATE.match(w) else "<TIME>" if _FTIME.match(w) else w)
    return Counter(out)


def token_f1(a: Counter, b: Counter) -> float:
    if not a and not b:
        return 1.0
    ov = sum((a & b).values())
    p, r = ov / max(1, sum(b.values())), ov / max(1, sum(a.values()))
    return 0.0 if ov == 0 else 2 * p * r / (p + r)


def ssim(a, b) -> float:
    """Grey SSIM of two equal-size uint8 arrays, as skimage.metrics.structural_similarity(a, b, data_range=255)."""
    try:
        from skimage.metrics import structural_similarity
        return float(structural_similarity(a, b, data_range=255))
    except ImportError:
        pass
    return float(ssim_map(a, b).mean())  # skimage crops the padded border, so only the full 7x7 windows count


# ---------------------------------------------------------------- text + layout
def ui_lines(boxes, data: set) -> list[tuple[list[str], tuple]]:
    """[(interface words, box)] per OCR line with something left after masking data."""
    out = []
    for t, b in boxes:
        ws = [w for seg in ui_part(t, data) for w in seg.split()]
        if ws:
            out.append((ws, b))
    return out


def _take(w: str, pool: Counter) -> bool:
    if pool[w] > 0:
        pool[w] -= 1
        return True
    for v in pool:
        if pool[v] > 0 and _near(w, v):
            pool[v] -= 1
            return True
    return False


def match_words(src: list[str], dst: list[str]) -> list[str]:
    """Words of src not found in dst (each dst word used once, OCR slips allowed)."""
    pool = Counter(dst)
    return [w for w in src if not _take(w, pool)]


def _same(a: list[str], b: list[str]) -> bool:
    return len(a) == len(b) and all(_near(x, y) for x, y in zip(a, b))


def _ctr(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def layout(rec_lines, clone_lines) -> dict:
    vecs = []
    for ws, b in rec_lines:
        cands = [cb for cws, cb in clone_lines if _same(ws, cws)]
        if cands:
            (x, y) = _ctr(b)
            vecs.append(min(((cx - x, cy - y) for cx, cy in map(_ctr, cands)), key=lambda v: v[0] ** 2 + v[1] ** 2))
    if not vecs:
        return {"matched_lines": 0, "median_offset_px": None, "within_24px": None, "offset_p90_px": None,
                "displaced_48px": None}
    offs = [(dx ** 2 + dy ** 2) ** 0.5 for dx, dy in vecs]
    gx, gy = _q([v[0] for v in vecs], 0.5), _q([v[1] for v in vecs], 0.5)  # the pair's common shift (scroll, scale)
    return {"matched_lines": len(offs), "median_offset_px": round(_q(offs, 0.5), 1),
            "within_24px": round(sum(o <= NEAR_PX for o in offs) / len(offs), 3),
            "offset_p90_px": round(_q(offs, 0.9), 1),
            "displaced_48px": sum(((dx - gx) ** 2 + (dy - gy) ** 2) ** 0.5 > FAR_PX for dx, dy in vecs)}


def ssim_map(a, b):
    """Grey SSIM per 7x7 window (the windows ssim() averages), shape (h-6, w-6)."""
    import numpy as np
    w, n = 7, 49
    x, y = a.astype(np.float64), b.astype(np.float64)

    def box(z):
        c = np.pad(z, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
        return (c[w:, w:] - c[:-w, w:] - c[w:, :-w] + c[:-w, :-w]) / n
    ux, uy = box(x), box(y)
    cov = n / (n - 1)
    vx, vy, vxy = cov * (box(x * x) - ux * ux), cov * (box(y * y) - uy * uy), cov * (box(x * y) - ux * uy)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    return ((2 * ux * uy + c1) * (2 * vxy + c2)) / ((ux * ux + uy * uy + c1) * (vx + vy + c2))


def tile_scores(rec_greys, clone_grey, grid: int = TILE_GRID) -> list[list[float]]:
    """grid x grid mean SSIM of the clone screenshot, each tile against the best of the recorded frames for that tile."""
    import numpy as np
    maps = [ssim_map(r, clone_grey) for r in rec_greys]
    h, w = maps[0].shape
    ys, xs = np.linspace(0, h, grid + 1).astype(int), np.linspace(0, w, grid + 1).astype(int)
    return [[round(max(float(m[ys[i]:ys[i + 1], xs[j]:xs[j + 1]].mean()) for m in maps), 3) for j in range(grid)]
            for i in range(grid)]


def worst_tile(tiles) -> dict:
    v, i, j = min((v, i, j) for i, row in enumerate(tiles) for j, v in enumerate(row))
    return {"tile_ssim_min": v, "tile_min_at": [i, j]}


def interface_vocab(root: Path, traces: dict[str, list[dict]]) -> set[str]:
    """Words the clone's own trace uses for the interface: reviewed trace lines' action targets, observations and
    expected changes, and clone/trace/*.md (screens.md descriptions, controls.md). OCR junk ("flle", "sestch") is not
    in it, so a missing word that is in it names a real label."""
    out: set[str] = set()
    for ls in traces.values():
        for ln in ls:
            act = ln.get("action") if isinstance(ln.get("action"), dict) else {}
            exp = ln.get("expectation") if isinstance(ln.get("expectation"), dict) else {}
            out.update(words(act.get("target") or ""), words(ln.get("observation") or ""),
                       words(" ".join(map(str, exp.get("changes") or []))))
    for p in sorted((root / "clone" / "trace").glob("*.md")):
        if ".draft" not in p.name:
            out.update(words(p.read_text(errors="replace")))
    return {w for w in out if len(w) >= 3 and w.isalpha() and w not in STOPWORDS}


def frame_screens(traces: dict[str, list[dict]]) -> dict[str, str]:
    """frame id -> the screen id the trace says it shows (a line's screen; a frame_after's expected screen)."""
    out: dict[str, str] = {}
    for ls in traces.values():
        for ln in ls:
            exp = ln.get("expectation") if isinstance(ln.get("expectation"), dict) else {}
            if ln.get("frame") and ln.get("screen"):
                out.setdefault(ln["frame"], ln["screen"])
            if ln.get("frame_after") and (exp.get("screen") or ln.get("screen")):
                out.setdefault(ln["frame_after"], exp.get("screen") or ln.get("screen"))
    return out


def label_findings(pairs: list[dict], vocab: set[str], f2s: dict[str, str]) -> tuple[dict[str, list[str]], list[str]]:
    """({pair label: missing interface words}, shell words). Only same-state pairs at or above RECALL_WARN (the ones
    below already WARN with every missing word). A word missing on pairs of SHELL_SCREENS+ distinct screens is a shell
    difference, reported once instead of on every pair."""
    per, where = {}, {}
    for p in pairs:
        if p.get("recall") is None or p["recall"] < RECALL_WARN or p.get("state_mismatch"):
            continue
        ws = sorted({w for w in p.get("missing") or [] if w in vocab})
        per[p["label"]] = ws
        for w in ws:
            where.setdefault(w, set()).add(p.get("screen") or f2s.get(p.get("frame")) or p["label"])
    shell = sorted(w for w, s in where.items() if len(s) >= SHELL_SCREENS)
    per = {k: [w for w in ws if w not in shell] for k, ws in per.items()}
    return {k: ws for k, ws in per.items() if ws}, shell


def _q(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    i = (len(xs) - 1) * q
    lo, hi = int(i), min(int(i) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (i - lo)


def frame_boxes(path: Path, cache: dict) -> list:
    """OCR line boxes of a recorded frame, cached in clone/frames/<video>/ocr_boxes.json."""
    cp = path.parent / "ocr_boxes.json"
    key = str(cp)
    if key not in cache:
        cache[key] = json.loads(cp.read_text()) if cp.exists() else {}
    c = cache[key]
    if path.name not in c:
        c[path.name] = [[t, list(b)] for t, b in ocr_boxes(path)]
        cp.write_text(json.dumps(c))
    return [(t, tuple(b)) for t, b in c[path.name]]


def scaled_boxes(frame: Path, vw: int, vh: int, cache: dict):
    """(frame image, its OCR line boxes scaled to the clone viewport)."""
    from PIL import Image
    img = Image.open(frame).convert("RGB")
    sx, sy = vw / img.size[0], vh / img.size[1]
    return img, [(t, (b[0] * sx, b[1] * sy, b[2] * sx, b[3] * sy)) for t, b in frame_boxes(frame, cache)]


def data_words(boxes, data: set) -> list[str]:
    """The words masking removed: state values, digits, dates (what differs between two patients or two dates)."""
    out = []
    for t, _ in boxes:
        ui = Counter(w for seg in ui_part(t, data) for w in seg.split())
        for w in words(t):
            if ui[w] > 0:
                ui[w] -= 1
            else:
                out.append(w)
    return out


def ui_overlap(rboxes, cboxes, data: set) -> float:
    """F-score of the interface words of two OCR'd screens (data masked): how to choose among a screen's frames."""
    rw = [w for ws, _ in ui_lines(rboxes, data) for w in ws]
    cw = [w for ws, _ in ui_lines(cboxes, data) for w in ws]
    if not rw or not cw:
        return 0.0
    r, p = 1 - len(match_words(rw, cw)) / len(rw), 1 - len(match_words(cw, rw)) / len(cw)
    return 0.0 if r + p == 0 else round(2 * r * p / (r + p), 3)


def top_shown(rl, cl, vh: int) -> bool | None:
    """Does the frame show the clone's top-of-page interface lines (top 12% of the viewport)? False reads as the
    frame being scrolled (or another view); None when the clone has no text up there."""
    top = [ws for ws, b in cl if _ctr(b)[1] < 0.12 * vh]
    if not top:
        return None
    return any(_same(ws, rws) for ws in top for rws, _ in rl)


def unless_missing(mismatch: list[str], recall: float | None) -> list[str]:
    """A pair under RECALL_MISSING shows almost none of its frame's interface words: the screen is missing or wrong,
    which is a fidelity failure, never another state of the right screen."""
    return [] if mismatch and recall is not None and recall < RECALL_MISSING else mismatch


def state_mismatch(data_overlap: float | None, rec_view: dict, clone_view: dict) -> list[str]:
    """Why the frame shows another state than the clone screenshot, or [] when it is the same state. A different
    state needs BOTH: under DATA_OVERLAP_MIN of the frame's data words in the clone (another patient, date, note) and
    a dialog or scroll that differs (a dialog open on one side only; the frame not showing the clone's top lines)."""
    if data_overlap is None or data_overlap >= DATA_OVERLAP_MIN:
        return []
    why = []
    if rec_view.get("dialog") is not None and rec_view["dialog"] != clone_view.get("dialog"):
        why.append(f"dialog {'open' if rec_view['dialog'] else 'closed'} in the frame, "
                   f"{'open' if clone_view.get('dialog') else 'closed'} in the clone")
    if rec_view.get("top_shown") is False or (rec_view.get("scrolled") is not None
                                              and rec_view["scrolled"] != clone_view.get("scrolled")):
        why.append("scroll differs (the frame does not show the clone's top-of-page lines)"
                   if rec_view.get("top_shown") is False else "scroll differs (trace)")
    return [f"data overlap {data_overlap:.2f} < {DATA_OVERLAP_MIN}"] + why if why else []


def score_pair(frame: Path, shot: Path, data: set, vw: int, vh: int, cache: dict, cboxes=None, peers=None) -> dict:
    """peers: the screen's candidate frames, used only for tile SSIM (each tile against its best frame); None skips tiles."""
    import numpy as np
    from PIL import Image
    img, rboxes = scaled_boxes(frame, vw, vh, cache)
    cboxes = ocr_boxes(shot) if cboxes is None else cboxes
    rl, cl = ui_lines(rboxes, data), ui_lines(cboxes, data)
    rw, cw = [w for ws, _ in rl for w in ws], [w for ws, _ in cl for w in ws]
    missing, extra = match_words(rw, cw), match_words(cw, rw)
    rd = data_words(rboxes, data)
    dov = round(1 - len(match_words(rd, data_words(cboxes, data))) / len(rd), 3) if rd else None
    rimg = img.resize((vw, vh), Image.BILINEAR)
    cimg = Image.open(shot).convert("RGB").resize((vw, vh), Image.BILINEAR)
    cg = np.asarray(cimg.convert("L"))
    s = ssim(np.asarray(rimg.convert("L")), cg)
    tiles = None
    if peers is not None:
        greys = [np.asarray(rimg.convert("L"))] + [np.asarray(Image.open(f).convert("RGB").resize((vw, vh), Image.BILINEAR)
                                                              .convert("L")) for f in peers if f != frame]
        tiles = tile_scores(greys, cg)
    return {"recall": round(1 - len(missing) / len(rw), 3) if rw else None,
            "precision": round(1 - len(extra) / len(cw), 3) if cw else None,
            "ui_words": len(rw), "missing": missing, "extra": extra,
            "token_fscore": round(token_f1(f3a_tokens("\n".join(t for t, _ in rboxes)),
                                       f3a_tokens("\n".join(t for t, _ in cboxes))), 3),
            **layout(rl, cl), "ssim": round(s, 3), **(worst_tile(tiles) if tiles else {}), "tiles": tiles, "data_overlap": dov, "top_shown": top_shown(rl, cl, vh),
            "_img": (rimg, cimg)}


def side_by_side(rimg, cimg, label: str, out: Path) -> None:
    from PIL import Image, ImageDraw
    w, h = rimg.size
    bar = 28
    canvas = Image.new("RGB", (2 * w + 8, h + bar), "white")
    canvas.paste(rimg, (0, bar))
    canvas.paste(cimg, (w + 8, bar))
    d = ImageDraw.Draw(canvas)
    d.rectangle((w, 0, w + 7, h + bar), fill="black")
    d.text((6, 8), f"RECORDING  {label}", fill="black")
    d.text((w + 14, 8), "CLONE", fill="black")
    canvas.save(out)


# ---------------------------------------------------------------- inputs
def read_screens(root: Path) -> list[dict]:
    """clone/trace/screens.md lines `id | route | frames | description` (a markdown table row works too)."""
    p = root / "clone" / "trace" / "screens.md"
    out = []
    for line in (p.read_text().splitlines() if p.exists() else []):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3 or not cells[1].startswith("/"):
            continue  # header, separator, prose
        frames = [f.strip() for f in cells[2].split(",") if f.strip()]
        out.append({"id": cells[0], "route": cells[1], "frames": frames})
    return out


def trace_lines(root: Path) -> dict[str, list[dict]]:
    return {p.stem: milestones.load_trace(root, p.stem) for p in sorted((root / "clone" / "trace").glob("*.jsonl"))
            if not p.stem.endswith(".draft")}


def anchors(task: dict) -> dict[int, dict]:
    """1-based golden step -> {"video", "frame"}: the step's own trace ref, else the trace of a milestone it marks."""
    ms = {m.get("name"): m.get("trace") for m in task.get("milestones") or [] if isinstance(m.get("trace"), dict)}
    out = {}
    for i, s in enumerate(task.get("golden") or [], 1):
        a = s.get("trace") if isinstance(s.get("trace"), dict) else next(
            (ms[n] for n in milestones.step_marks(s) if n in ms), None)
        if a:
            out[i] = a
    return out


def after_frame(lines: list[dict], frame: str) -> str | None:
    for i, ln in enumerate(lines):
        if ln.get("frame") == frame:
            return ln.get("frame_after") or (lines[i + 1].get("frame") if i + 1 < len(lines) else None)
    return None


def route_frames(sc: dict, traces: dict[str, list[dict]]) -> list[str]:
    """Every frame that shows a screens.md screen: the frames it cites (first-cited first), then the frames of trace
    lines on that screen (line "screen" = its id, or a recorded "url"/"route" with its path) and the frame_after of
    lines whose expectation.screen is it."""
    out = list(sc["frames"])
    for ls in traces.values():
        for ln in ls:
            at = ln.get("url") or ln.get("route")
            path = re.sub(r"^\w+://[^/]+", "", at).split("?")[0].split("#")[0] if isinstance(at, str) else None
            if ln.get("screen") == sc["id"] or (path and path == sc["route"]):
                out.append(ln.get("frame"))
            exp = ln.get("expectation") if isinstance(ln.get("expectation"), dict) else {}
            if exp.get("screen") == sc["id"] and ln.get("frame_after"):
                out.append(ln["frame_after"])
    return list(dict.fromkeys(f for f in out if isinstance(f, str) and f))


def trace_view(traces: dict[str, list[dict]], frame: str) -> dict:
    """{"dialog", "scrolled"} the trace records for a frame (None when it says nothing): a line showing it before
    its action (observation) or after it (expectation.changes, and a scroll action)."""
    dialog = scrolled = None
    for ls in traces.values():
        for ln in ls:
            exp = ln.get("expectation") if isinstance(ln.get("expectation"), dict) else {}
            act = ln.get("action") if isinstance(ln.get("action"), dict) else {}
            if ln.get("frame") == frame:
                dialog = dialog or bool(DIALOG_WORDS.search(str(ln.get("observation") or ""))) or None
            if ln.get("frame_after") == frame:
                ch = " ".join(map(str, exp.get("changes") or []))
                dialog = dialog or (bool(DIALOG_WORDS.search(ch)) and not re.search(r"\bcloses?\b", ch)) or None
                scrolled = scrolled or (act.get("type") == "scroll") or None
    return {"dialog": dialog, "scrolled": scrolled}


# ---------------------------------------------------------------- run
def visible_text(page) -> str:
    return page.evaluate("() => document.body ? document.body.innerText : ''").strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--task", nargs="*", help="only these task ids")
    ap.add_argument("--routes-only", action="store_true", help="screens.md route pairs only, no golden replay")
    ap.add_argument("--base-url", help="override config base_url")
    a = ap.parse_args()
    try:
        root = find_root()
        cfg = load_config(root)
        if a.base_url:
            cfg["base_url"] = a.base_url
        tasks = [] if a.routes_only else load_tasks(root, a.task or None)
        env = Env(cfg["base_url"])
        health = env.health()
        traces = trace_lines(root)
    except BenchError as e:
        die(str(e))
    if not (root / "clone" / "frames").is_dir():
        die("no clone/frames/: run trace-recordings' extract_frames.py first (frames are gitignored, so run this "
            "where the recordings were traced)")
    vw, vh = (int(x) for x in cfg["viewport"])
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = root / "clone" / "evidence" / f"fidelity-{stamp}-{os.getpid()}"
    (out_dir / "pairs").mkdir(parents=True)
    lines_log: list[str] = []

    def log(m: str = "") -> None:
        print(m, flush=True)
        lines_log.append(m)
    log(build_note(root, health))
    screens = read_screens(root)
    targets = sorted({ln["action"]["target"] for ls in traces.values() for ln in ls
                      if isinstance(ln.get("action"), dict) and ln["action"].get("type") in ACTION_TYPES
                      and isinstance(ln["action"].get("target"), str) and words(ln["action"]["target"])})
    names: set[str] = set()
    pairs, cache, warns = [], {}, []
    t_pairs = 0.0

    def add_pair(kind: str, label: str, frame_ids: list, shot: Path | None, data: set, extra: dict,
                 clone_view: dict | None = None):
        """frame_ids: one frame (a golden anchor) or every frame of a screen (a route: the best UI-word overlap with
        the clone screenshot is scored, best_of_N; the first-cited frame's score is kept beside it)."""
        nonlocal t_pairs
        found = [(f, find_frame(root, f)) for f in frame_ids]
        found = [(f, fp) for f, fp in found if fp]
        frame_id = found[0][0] if found else (frame_ids[0] if frame_ids else None)
        rec = {"kind": kind, "label": label, "frame": frame_id, **extra}
        if not found or shot is None:
            rec.update(recall=0.0 if found and shot is None else None,
                       error="clone screen not reached" if shot is None else f"frame {frame_id!r} not in clone/frames")
            pairs.append(rec)
            return
        t0 = time.time()
        cboxes = ocr_boxes(shot)
        if len(found) > 1:
            ranked = sorted(((ui_overlap(scaled_boxes(fp, vw, vh, cache)[1], cboxes, data), i, f, fp)
                             for i, (f, fp) in enumerate(found)), key=lambda x: (-x[0], x[1]))
            best, first = ranked[0], next(x for x in ranked if x[1] == 0)
            frame_id, fpath = best[2], best[3]
            m0 = score_pair(first[3], shot, data, vw, vh, cache, cboxes)
            rec.update(frame=frame_id, frame_choice=f"best_of_{len(found)}", overlap=best[0],
                       runner_up={"frame": ranked[1][2], "overlap": ranked[1][0]},
                       first_cited={"frame": first[2], "overlap": first[0],
                                    **{k: m0[k] for k in ("recall", "precision", "token_fscore", "ssim")}})
        else:
            fpath = found[0][1]
            rec["frame_choice"] = "anchor" if kind == "golden" else "only"
        m = score_pair(fpath, shot, data, vw, vh, cache, cboxes, peers=[fp for _, fp in found])
        view = {**trace_view(traces, frame_id), "top_shown": m.pop("top_shown")}
        rec["state_mismatch"] = unless_missing(state_mismatch(m["data_overlap"], view, clone_view or {}), m.get("recall"))
        rimg, cimg = m.pop("_img")
        slug = re.sub(r"[^\w-]+", "_", f"{len(pairs) + 1:03d}_{label}")[:80]
        side_by_side(rimg, cimg, f"{frame_id}  |  {label}", out_dir / "pairs" / f"{slug}.png")
        t_pairs += time.time() - t0
        rec.update(m, image=str((out_dir / "pairs" / f"{slug}.png").relative_to(root)))
        pairs.append(rec)

    pw, browser = open_browser(False)
    try:
        page = new_page(browser, cfg)
        try:
            env.start(0, None, task_clock(cfg))
            open_path(page, cfg, NOT_FOUND_PROBE)
            nf_text = visible_text(page)
        except Exception:  # noqa: BLE001
            nf_text = None
        finally:
            page.context.close()
        screen_rows = []
        for sc in screens:
            page = new_page(browser, cfg)
            try:
                env.start(0, None, task_clock(cfg))
                data = state_strings(env.state())
                shot, loads, why, cview = out_dir / f"route_{sc['id']}.png", False, "", {}
                try:
                    open_path(page, cfg, sc["route"])
                    txt = visible_text(page)
                    loads = bool(txt) and txt != nf_text
                    why = "" if loads else "page text equals an unknown route's (not found)"
                    page.screenshot(path=str(shot))
                    names.update(page.evaluate(NAMES_JS))
                    cview = page.evaluate(CLONE_VIEW_JS)
                except Exception as e:  # noqa: BLE001
                    why, shot = f"{type(e).__name__}: {str(e).splitlines()[0][:120]}", None
                screen_rows.append({"id": sc["id"], "route": sc["route"], "loads": loads, "why": why})
                log(f"screen {sc['id']} {sc['route']}: {'loads' if loads else 'DOES NOT LOAD: ' + why}")
                add_pair("route", f"{sc['id']} {sc['route']}", route_frames(sc, traces), shot, data,
                         {"screen": sc["id"]}, cview)
            finally:
                page.context.close()
        anchored_lines = set()
        for t in tasks:
            anc = anchors(t)
            if not anc:
                continue
            got: dict[int, tuple[Path, set]] = {}

            def obs(pg, k, t=t, got=got, anc=anc):
                names.update(pg.evaluate(NAMES_JS))
                if k in anc:
                    p = out_dir / f"{t['id']}_step{k}.png"
                    pg.screenshot(path=str(p))
                    got[k] = (p, state_strings(env.state()), pg.evaluate(CLONE_VIEW_JS))
            page = new_page(browser, cfg)
            try:
                env.start(int(t.get("seed", 0)), t["id"], task_clock(cfg, t))
                base_data = state_strings(env.state())
                res = walk(page, cfg, env, t, t.get("golden") or [], observer=obs)
            finally:
                page.context.close()
            for f in res["failures"]:
                log(f"{t['id']}: golden {f}; later pairs have no clone screen (walk_golden.py names the cause)")
            for k, ref in sorted(anc.items()):
                lines = traces.get(ref.get("video"), [])
                fa = after_frame(lines, ref.get("frame"))
                if fa is None:
                    log(f"{t['id']} step {k}: anchor {ref} is not a line of a reviewed trace with a frame after it")
                else:
                    anchored_lines.add((ref.get("video"), ref.get("frame")))
                shot, data, cview = got.get(k, (None, set(), {}))
                step = t["golden"][k - 1]
                add_pair("golden", f"{t['id']} step {k} {step.get('click') or step.get('fill') or ''}".strip(),
                         [fa] if fa else [], shot, base_data | data, {"task": t["id"], "step": k, "anchor": ref}, cview)
    finally:
        browser.close()
        pw.stop()

    # ---------------------------------------------------------------- coverage + totals
    norm_names = [words(n) for n in names]
    missing_ctl = [tg for tg in targets if not any(_same(words(tg), n) for n in norm_names)]
    n_lines = sum(len(v) for v in traces.values())
    cov = {"screens": round(sum(r["loads"] for r in screen_rows) / len(screen_rows), 3) if screen_rows else None,
           "screens_not_loading": [r["route"] for r in screen_rows if not r["loads"]],
           "controls": round(1 - len(missing_ctl) / len(targets), 3) if targets else None,
           "controls_missing": missing_ctl,
           "anchored": round(len(anchored_lines) / n_lines, 3) if n_lines else None}
    scored = [p for p in pairs if p.get("recall") is not None]
    same = [p for p in scored if not p.get("state_mismatch")]

    def stat(ps, key):
        xs = [p[key] for p in ps if p.get(key) is not None]
        return {"n": len(xs), "median": _r(_q(xs, 0.5)), "iqr": [_r(_q(xs, 0.25)), _r(_q(xs, 0.75))]}
    keys = ("recall", "precision", "token_fscore", "median_offset_px", "within_24px", "offset_p90_px", "displaced_48px",
            "ssim", "tile_ssim_min", "data_overlap")
    totals = {k: stat(same, k) for k in keys}  # default: same-state pairs only
    totals_all = {k: stat(scored, k) for k in keys}
    mismatched = [p["label"] for p in scored if p.get("state_mismatch")]
    for p in same:
        if p["recall"] < RECALL_WARN:
            warns.append(f"{p['kind']} pair {p['label']}: text recall {p['recall']:.2f} < {RECALL_WARN} "
                         f"(missing: {' '.join(p.get('missing') or []) or p.get('error', '')})")
    labels_missing, shell = label_findings(same, interface_vocab(root, traces), frame_screens(traces))
    # Label misses on a good build are many and stable (other patients' departments, shell words), so they are
    # findings for REVIEW.md; a WARN names only words missing since the previous run (a regression), or, on a first
    # run, one summary line.
    prev = {}
    try:
        old_doc = json.loads((root / "clone" / "evidence" / "fidelity.json").read_text())
        prev = {q["label"]: set(q.get("labels_missing") or []) for q in old_doc.get("pairs", [])
                if q.get("recall") is not None}
        prev_shell = set(old_doc.get("shell_labels_missing") or [])
        prev_build = f"the previous run ({old_doc.get('review') or 'fidelity.json'})"
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        prev_shell, prev_build = set(), None
    for p in same:
        if p["label"] in labels_missing:
            p["labels_missing"] = labels_missing[p["label"]]
            if prev_build and p["label"] in prev:
                new_words = [w for w in labels_missing[p["label"]] if w not in prev[p["label"]]]
                if new_words:
                    warns.append(f"label {p['kind']} pair {p['label']}: interface words missing since {prev_build}: "
                                 + ", ".join(new_words))
    if labels_missing and not prev_build:
        warns.append(f"label: {len(labels_missing)} pair(s) miss recorded interface words (first run; listed in "
                     "REVIEW.md, later runs WARN only on new ones)")
    shell_new = [w for w in shell if w not in prev_shell] if prev_build else shell
    for p in same:
        if p["recall"] >= RECALL_WARN and (p.get("displaced_48px") or 0) >= DISPLACED_WARN:
            warns.append(f"layout {p['kind']} pair {p['label']}: {p['displaced_48px']} matched line(s) moved > {FAR_PX}px "
                         f"against the pair's common offset (p90 offset {p.get('offset_p90_px')}px)")
        if p["recall"] >= RECALL_WARN and p.get("tile_ssim_min") is not None and p["tile_ssim_min"] < TILE_SSIM_WARN:
            warns.append(f"tile {p['kind']} pair {p['label']}: tile {p['tile_min_at']} ssim {p['tile_ssim_min']} < "
                         f"{TILE_SSIM_WARN} (best-aligned frame)")
    if shell_new:
        warns.append(f"shell labels missing from the clone on pairs of {SHELL_SCREENS}+ screens"
                     + (f" since {prev_build}" if prev_build else "") + f": {', '.join(shell_new)}")
    if cov["screens"] is not None and cov["screens"] < 1:
        warns.append(f"screen coverage {cov['screens']:.2f}: not loading {', '.join(cov['screens_not_loading'])}")
    if cov["controls"] is not None and cov["controls"] < 1:
        warns.append(f"control coverage {cov['controls']:.2f}: recorded targets absent from the clone: "
                     + ", ".join(repr(x) for x in missing_ctl[:20]))
    doc = {"build": build_note(root, health), "viewport": [vw, vh], "pairs": pairs, "screens": screen_rows,
           "coverage": cov, "totals": totals, "totals_all": totals_all,
           "state_mismatch_pairs": mismatched, "shell_labels_missing": shell,
           "thresholds": {"recall": RECALL_WARN, "displaced_48px": DISPLACED_WARN, "tile_ssim_min": TILE_SSIM_WARN}, "seconds_per_pair": _r(t_pairs / len(scored)) if scored else None,
           "review": str(out_dir.relative_to(root))}
    (root / "clone" / "evidence" / "fidelity.json").write_text(json.dumps(doc, indent=1) + "\n")
    review = [f"# Fidelity review {stamp}", "", f"{len(pairs)} pair(s), worst text recall first. Recording left, "
              "clone right. Missing = interface words of the frame not in the clone (data masked).", "",
              f"Coverage: screens {cov['screens']}, controls {cov['controls']}, anchored trace lines {cov['anchored']}",
              "", "| # | pair | frame | recall | precision | within 24px | p90 offset | moved >48px | ssim | worst tile "
              "ssim | missing words (interface labels) | image |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    order = sorted(pairs, key=lambda p: (bool(p.get("state_mismatch")), p.get("recall") is None,
                                         p.get("recall") if p.get("recall") is not None else 0))
    for i, p in enumerate(order, 1):
        if i == len(same) + 1 and mismatched:
            review += ["", "Different-state pairs (excluded from totals; the frame shows another record or view):", "",
                       review[6], review[7]]
        fr = f"{p.get('frame')} ({p['frame_choice']})" if str(p.get("frame_choice", "")).startswith("best") else p.get("frame")
        review.append(f"| {i} | {p['label']} | {fr} | {p.get('recall')} | {p.get('precision')} | "
                      f"{p.get('within_24px')} | {p.get('offset_p90_px')} | {p.get('displaced_48px')} | {p.get('ssim')} | "
                      f"{p.get('tile_ssim_min')} {p.get('tile_min_at') or ''} | "
                      f"{' '.join(p.get('missing') or []) or p.get('error', '')}"
                      + (f" (**{', '.join(p['labels_missing'])}**)" if p.get("labels_missing") else "")
                      + f" | {Path(p['image']).name if p.get('image') else ''} |")
    if missing_ctl:
        review += ["", "Recorded control names absent from the clone: " + ", ".join(missing_ctl)]
    if shell:
        review += ["", "Interface words missing on pairs of 3+ screens (shell): " + ", ".join(shell)]
    (out_dir / "REVIEW.md").write_text("\n".join(review) + "\n")
    for p in pairs:
        log(f"pair {p['kind']} {p['label']} <- {p.get('frame')}: recall {p.get('recall')} precision "
            f"{p.get('precision')} token_fscore {p.get('token_fscore')} within24 {p.get('within_24px')} offset "
            f"{p.get('median_offset_px')} p90 {p.get('offset_p90_px')} moved48 {p.get('displaced_48px')} ssim {p.get('ssim')} "
            f"tile_min {p.get('tile_ssim_min')}" + (f" missing {p['missing']}" if p.get("missing") else "")
            + (f" ({p['error']})" if p.get("error") else ""))
    log(f"coverage: {json.dumps(cov)}")
    for p in pairs:
        if p.get("first_cited"):
            log(f"  {p['label']}: {p['frame_choice']} chose {p['frame']} (overlap {p['overlap']}); runner-up "
                f"{p['runner_up']}; first cited {p['first_cited']}")
        if p.get("state_mismatch"):
            log(f"  {p['label']}: different state, excluded from totals: {'; '.join(p['state_mismatch'])}")
    log(f"totals (same-state pairs): {json.dumps(totals)}")
    log(f"totals (all pairs): {json.dumps(totals_all)}")
    for w in warns:
        log(f"WARN {w}")
    summary = (f"{len(same)} same-state pair(s) scored ({len(mismatched)} different-state excluded), recall median {totals['recall']['median']}, ssim median "
               f"{totals['ssim']['median']}; screens {cov['screens']}, controls {cov['controls']}")
    if not pairs:  # nothing compared is not a pass: a build with no screens.md once read GREEN at 0 pairs
        result = ("RESULT: RED — nothing scored: clone/trace/screens.md lists no route (`id | route | frames | "
                  f"description`) and no golden step is anchored to a trace frame; {summary}")
    else:
        result = f"RESULT: WARN — {len(warns)} warning(s); {summary}" if warns else f"RESULT: GREEN — {summary}"
    (root / "clone" / "evidence" / f"fidelity-{stamp}-{os.getpid()}.log").write_text("\n".join(lines_log + [result]) + "\n")
    print(result)
    print(f"review: {(out_dir / 'REVIEW.md').relative_to(root)}")
    return 1 if not pairs else 0


def _r(x):
    return None if x is None else round(x, 3)


if __name__ == "__main__":
    sys.exit(main())
