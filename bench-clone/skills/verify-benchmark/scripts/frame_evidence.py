"""Does a cited recording frame really show a control disabled? Model-free: OCR boxes + text contrast.

verify_disabled(root, frame, name) -> None when clone/frames has the frame, OCR finds `name` in it, and that text is
faint next to the frame's other text (greyed); else the reason. Contrast of a text box = background minus darkest 5%
per colour channel (largest channel; inverted on a dark fill). Greyed = below GREY_RATIO of the median contrast of the
6 nearest other text boxes.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

GREY_RATIO = 0.6


def find_frame(root: Path, frame: str) -> Path | None:
    name = Path(frame).name
    hits = sorted((root / "clone" / "frames").glob(f"*/{name}"))
    if not hits and "." not in name:
        hits = sorted(h for x in (".jpg", ".png") for h in (root / "clone" / "frames").glob(f"*/{name}{x}"))
    return hits[0] if hits else None


def tesseract_boxes(path: Path) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Word boxes from two tesseract passes over the image upscaled k=2x (k=1 above 2048 px), in original pixels.
    Pass 1 reads a greyscale, autocontrasted copy: at a screenshot's own size tesseract drops whole tinted panels and
    misreads 12-14 px words. Pass 2 reads ink = pixels far from their local background (21 px median), either
    polarity: tesseract skips text inside a filled box, such as a white label on a coloured button or banner. A pass-2
    word is kept only where pass 1 read nothing."""
    from PIL import Image, ImageChops, ImageFilter, ImageOps
    g = Image.open(path).convert("L")
    k = 2 if max(g.size) <= 2048 else 1
    up = (lambda im: im.resize((im.width * k, im.height * k), Image.LANCZOS)) if k > 1 else (lambda im: im)
    g, plain = up(g), up(ImageOps.autocontrast(g))  # autocontrast first, as deid_scan's own 2x pass
    ink = ImageChops.difference(g, g.filter(ImageFilter.MedianFilter(21))).point(lambda v: 0 if v > 48 else 255)
    passes = []
    with tempfile.TemporaryDirectory() as td:
        for i, im in enumerate((plain, ink)):
            p = Path(td) / f"ocr{i}.png"
            im.save(p)
            out = subprocess.run(["tesseract", str(p), "-", "--psm", "11", "tsv"], capture_output=True, text=True,
                                 timeout=120).stdout
            boxes = []
            for line in out.splitlines()[1:]:
                f = line.split("\t")
                if len(f) == 12 and f[11].strip():
                    x, y, bw, bh = (int(v) / k for v in f[6:10])
                    boxes.append((f[11], (x, y, x + bw, y + bh)))
            passes.append(boxes)
    first, second = passes
    return first + [b for b in second if not any(b[1][0] < o[1][2] and o[1][0] < b[1][2] and b[1][1] < o[1][3]
                                                 and o[1][1] < b[1][3] for o in first)]


def rows_text(boxes) -> str:
    """OCR boxes as text, one line per visual row (Vision gives lines, tesseract words: rows rebuild both)."""
    rows: list[list] = []
    for text, (x0, y0, x1, y1) in sorted(boxes, key=lambda b: (b[1][1] + b[1][3]) / 2):
        cy, h = (y0 + y1) / 2, y1 - y0
        if rows and abs(cy - rows[-1][0]) <= max(h, rows[-1][1]) / 2:
            rows[-1][2].append((x0, text))
        else:
            rows.append([cy, h, [(x0, text)]])
    return "\n".join(" ".join(t for _, t in sorted(r[2])) for r in rows)


def ocr_boxes(path: Path) -> list[tuple[str, tuple[float, float, float, float]]]:
    """[(text, (x0, y0, x1, y1) in pixels, top-left origin)] per recognised line (Vision) or word (tesseract)."""
    from PIL import Image
    w, h = Image.open(path).size
    try:
        import Quartz
        import Vision
        from Foundation import NSURL
    except Exception:  # noqa: BLE001 — no Vision: tesseract's TSV output
        if not shutil.which("tesseract"):
            raise RuntimeError("no OCR: needs Apple Vision (macOS, pyobjc-framework-Vision) or the tesseract binary")
        return tesseract_boxes(path)
    src = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(path.resolve())), None)
    img = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(False)
    Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(img, None).performRequests_error_([req], None)
    boxes = []
    for o in req.results() or []:
        c = o.topCandidates_(1)
        if not (c and len(c)):
            continue
        b = o.boundingBox()  # normalised, bottom-left origin
        x0, y0 = b.origin.x * w, (1 - b.origin.y - b.size.height) * h
        boxes.append((str(c[0].string()), (x0, y0, x0 + b.size.width * w, y0 + b.size.height * h)))
    return boxes


def contrast(rgb, box) -> float:
    """Text contrast inside a box of an H x W x 3 array (0-255): per channel, background (median) minus the darkest
    5% (or the brightest 5% minus background on a dark fill); the largest channel, so coloured text counts."""
    import numpy as np
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    a = rgb[max(0, y0):max(y0 + 1, y1), max(0, x0):max(x0 + 1, x1)].reshape(-1, 3)
    if a.size == 0:
        return 0.0
    bg = np.median(a, axis=0)
    if bg.mean() < 128:
        return float(np.max(np.percentile(a, 95, axis=0) - bg))
    return float(np.max(bg - np.percentile(a, 5, axis=0)))


def _words(s) -> list[str]:
    return re.findall(r"[0-9a-z]+", str(s).lower())


def _union(bs):
    return (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))


def locate(boxes, name: str) -> list:
    """Boxes showing the name: boxes whose text is exactly it, else boxes containing it, else a run of boxes whose
    words spell it in reading order (a toolbar label OCR'd as two lines)."""
    want = " ".join(_words(name))
    if not want:
        return []
    exact = [b for t, b in boxes if " ".join(_words(t)) == want]
    if exact:
        return exact
    part = [b for t, b in boxes if f" {want} " in f" {' '.join(_words(t))} "]
    if part:
        return part
    seq = [(w, b) for t, b in sorted(boxes, key=lambda tb: (round((tb[1][1] + tb[1][3]) / 40), tb[1][0]))
           for w in _words(t)]
    ws = want.split()
    return [_union([b for _, b in seq[i:i + len(ws)]]) for i in range(len(seq) - len(ws) + 1)
            if [w for w, _ in seq[i:i + len(ws)]] == ws]


def verify_disabled(root: Path, frame: str, name: str) -> str | None:
    """None if the cited frame shows `name` greyed, else why the citation does not hold. Greyed = contrast under
    GREY_RATIO of the median of its NEIGHBOURS (the 6 nearest other text boxes), so a modal's dimmed backdrop, which
    dims a control and its neighbours alike, does not read as greyed. Several boxes with the name: the strictest
    (highest contrast) counts."""
    if not (root / "clone" / "frames").is_dir():
        return None  # frames are local (gitignored): nothing to verify against here
    frame = re.sub(r"^frame\s+", "", frame.strip())
    path = find_frame(root, frame)
    if path is None:
        return f"cited frame {frame!r} is not in clone/frames"
    import numpy as np
    from PIL import Image
    rgb = np.asarray(Image.open(path).convert("RGB"), dtype=float)
    boxes = [(t, b) for t, b in ocr_boxes(path) if _words(t)]
    label = name.split(" > ")[-1]
    hit = locate(boxes, label)
    if not hit:
        return f"cited frame {path.name} does not show {label!r} (OCR)"
    worst = None
    for h in hit:
        cx, cy = (h[0] + h[2]) / 2, (h[1] + h[3]) / 2
        near = sorted((b for _, b in boxes if not (b[0] >= h[0] and b[2] <= h[2] and b[1] >= h[1] and b[3] <= h[3])),
                      key=lambda b: ((b[0] + b[2]) / 2 - cx) ** 2 + ((b[1] + b[3]) / 2 - cy) ** 2)[:6]
        if len(near) < 3:
            continue
        ref = float(np.median([contrast(rgb, b) for b in near]))
        c = contrast(rgb, h)
        if worst is None or c / max(ref, 1e-6) > worst[0] / max(worst[1], 1e-6):
            worst = (c, ref)
    if worst is None or worst[0] < GREY_RATIO * worst[1]:
        return None  # greyed (or too little text nearby to compare against: accept)
    return (f"cited frame {path.name} shows {label!r} at normal contrast ({worst[0]:.0f} vs {worst[1]:.0f} for the "
            "text around it): it looks enabled there")
