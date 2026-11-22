"""Recordings -> key frames, contact sheets and a draft trace to annotate.

Usage (from the clone project, or any dir under it):
  python3 extract_frames.py VIDEO [VIDEO ...] [--threshold auto|N] [--max-per-min 60] [--min-gap 0.5]

Per video (stem = file name without extension) it writes:
  clone/frames/<stem>/<stem>_t<tenths:05d>.jpg  one frame per visible change (first and last frame always kept)
  clone/frames/<stem>/index.json                [{"frame", "t"}]
  clone/frames/<stem>/sheet_N.jpg               4x3 labelled thumbnails, so review is one image per 12 frames
  clone/trace/<stem>.draft.jsonl                one line per frame-to-frame transition with TODO placeholders;
                                                finished lines go to <stem>.jsonl, then the draft is moved aside
How frames are chosen: ffmpeg scores every frame for scene change. --threshold auto (default) takes 3x the 95th
percentile score (the compression/cursor jitter of a still screen), clamped to [0.003, 0.28], then raises it (binary search)
until at most --max-per-min frames per minute survive. Kept frames are at least --min-gap s apart, and a frame
whose pixels barely differ from the previous kept one (<= 8 pixels off by > 40 grey levels) is dropped.
Re-running moves the old clone/frames/<stem>/ to clone/.trash/ first; an existing draft is overwritten, an
annotated <stem>.jsonl is never touched.

RESULT: GREEN when every video produced frames. ERROR (exit 2) when ffmpeg/ffprobe/pillow/numpy is missing, a
video does not exist or cannot be decoded, or no clone/ dir is found. Common fixes: `brew install ffmpeg`,
`pip install pillow numpy`; too few frames on a quiet recording -> --threshold 0.003; too many -> --max-per-min 30.
"""
from __future__ import annotations

import math
import argparse
import datetime as _dt
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

AUTO_FLOOR, AUTO_CEIL, NOISE_MULT = 0.003, 0.28, 3.0
# Measured: real UI changes (one typed field, a hover) differ in 46+ pixels by > 40 grey levels; a mean-difference
# test dropped them. At most SAME_FRAME_PX such pixels = the same frame.
SAME_FRAME_PX = 8
SELECT_BATCH = 64  # select terms per ffmpeg call; ~100 overflows the expression parser
TODO = "TODO"


class FramesError(Exception):
    pass


def die(msg: str) -> None:
    print(f"RESULT: ERROR — {msg}")
    sys.exit(2)


def find_root(start: Path | None = None) -> Path:
    p = (start or Path.cwd()).resolve()
    for d in (p, *p.parents):
        if (d / "clone").is_dir():
            return d
    raise FramesError("no clone/ directory here or in any parent (run from the clone project)")


def tool(name: str) -> str:
    exe = shutil.which(name)
    if not exe:
        raise FramesError(f"{name} not found on PATH (install ffmpeg: `brew install ffmpeg`)")
    return exe


def scene_scores(video: Path) -> list[tuple[float, float]]:
    """[(t, scene_score)] for every frame, from one ffmpeg pass."""
    r = subprocess.run([tool("ffmpeg"), "-hide_banner", "-nostdin", "-i", str(video), "-an", "-vf",
                        "select='gte(scene,0)',metadata=print:file=-", "-f", "null", "-"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise FramesError(f"ffmpeg failed on {video}: {r.stderr.strip()[-300:]}")
    out, t = [], None
    for line in r.stdout.splitlines():
        m = re.search(r"pts_time:\s*([-\d.]+)", line)
        if m:
            t = float(m.group(1))
        m = re.search(r"scene_score=([\d.]+)", line)
        if m and t is not None:
            out.append((t, float(m.group(1))))
    return out


def thin(times: list[float], min_gap: float) -> list[float]:
    kept: list[float] = []
    for t in times:
        if not kept or t - kept[-1] >= min_gap:
            kept.append(t)
    return kept


def auto_threshold(scores: list[tuple[float, float]], min_gap: float, max_per_min: float) -> float:
    """Lowest cutoff above the still-screen jitter, raised until the frame rate fits the ceiling."""
    vals = sorted(v for _, v in scores)
    noise = vals[int(0.95 * (len(vals) - 1))]
    th = min(AUTO_CEIL, max(AUTO_FLOOR, NOISE_MULT * noise))
    cap = max(1, int(max_per_min * max(scores[-1][0] - scores[0][0], 1.0) / 60))

    def n(cut: float) -> int:
        return len(thin([t for t, v in scores if v > cut], min_gap))

    if n(th) > cap:  # the count falls as the cutoff rises: find the smallest cutoff that fits
        cands = sorted({v for v in vals if v > th})
        lo, hi = 0, len(cands) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            lo, hi = (lo, mid) if n(cands[mid]) <= cap else (mid + 1, hi)
        th = cands[lo]
    return round(th, 5)


def grey(path: Path):
    import numpy as np
    from PIL import Image
    return np.asarray(Image.open(path).convert("L"), dtype=np.int16)


PER_MINUTE = 12  # frames per recorded minute on its sheets: one 4x3 sheet a minute, ~5 s apart


def timeline_budget(index: list[dict]) -> int:
    """Frames shown for one recording: 12 per minute of video (at least 12): one frame every 5 s on 4x3 sheets keeps a long
    recording to a few sheets, so a builder can see the whole video before writing anything."""
    dur = (index[-1]["t"] - index[0]["t"]) if len(index) > 1 else 0.0
    return PER_MINUTE * max(1, math.ceil(dur / 60))


def contact_sheets(out: Path, index: list[dict], cols: int = 4, rows: int = 3, tw: int = 390) -> int:
    """The recording in time order: sheet_N.jpg, 4x3 cells 390 px wide (1560x~700, under the ~1.15 MP an image keeps
    before it is shrunk, so labels stay legible). Few sheets let the whole video fit before the first app write, with
    its transitions, open menus and dialogs. More than timeline_budget frames are thinned evenly."""
    from PIL import Image, ImageDraw
    cap = timeline_budget(index)
    if len(index) > cap:
        index = [index[i] for i in dict.fromkeys(round(k * (len(index) - 1) / (cap - 1)) for k in range(cap))]
    for old in out.glob("sheet_*.jpg"):  # a longer earlier run must not leave sheets past the new last one
        old.unlink()
    n, per = 0, cols * rows
    for s in range(0, len(index), per):
        thumbs = []
        for e in index[s:s + per]:
            im = Image.open(out / f"{e['frame']}.jpg").convert("RGB")
            thumbs.append((e, im.resize((tw, max(1, round(im.height * tw / im.width))))))
        cell = max(t.height for _, t in thumbs) + 16
        sheet = Image.new("RGB", (cols * tw, rows * cell), "white")
        d = ImageDraw.Draw(sheet)
        for k, (e, im) in enumerate(thumbs):
            x, y = (k % cols) * tw, (k // cols) * cell
            sheet.paste(im, (x, y + 16))
            d.text((x + 4, y + 2), f"t={e['t']:.1f}s  {e['frame']}", fill="black")
        n += 1
        sheet.save(out / f"sheet_{n}.jpg", quality=85)
    return n


def extract(root: Path, video: Path, threshold: str, min_gap: float, max_per_min: float) -> tuple[list, float]:
    stem = video.stem
    out = root / "clone" / "frames" / stem
    if out.exists() and any(out.iterdir()):  # stale frames from another threshold must not mix with the new index
        stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dest = root / "clone" / ".trash" / stamp / "frames" / stem
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(out), str(dest))
        print(f"moved old frames to {dest.relative_to(root)}")
    out.mkdir(parents=True, exist_ok=True)
    scores = scene_scores(video)
    if not scores:
        raise FramesError(f"{video}: ffmpeg decoded no frames")
    th = auto_threshold(scores, min_gap, max_per_min) if threshold == "auto" else float(threshold)
    want = thin([scores[0][0]] + [t for t, v in scores[1:] if v > th], min_gap)
    last = scores[-1][0]
    if last != want[-1]:  # the end state is evidence too: keep it, displacing a kept frame closer than min_gap
        if last - want[-1] < min_gap and len(want) > 1:
            want.pop()
        want.append(last)
    tmp = Path(tempfile.mkdtemp(prefix="frames-"))
    # ffmpeg's expression parser dies ("Cannot allocate memory") past ~100 terms, so frames are selected in batches
    # by original timestamp (-copyts keeps `t` absolute after the seek), each batch decoding only its own span.
    for b in range(0, len(want), SELECT_BATCH):
        batch = want[b:b + SELECT_BATCH]
        pick = "+".join(f"lt(abs(t-{t:.4f}),0.004)" for t in batch)
        r = subprocess.run([tool("ffmpeg"), "-hide_banner", "-nostdin", "-ss", f"{max(0.0, batch[0] - 2):.3f}",
                            "-i", str(video), "-copyts", "-to", f"{batch[-1] + 0.5:.3f}", "-an", "-vf",
                            f"select='{pick}'", "-fps_mode", "vfr", "-q:v", "3",
                            str(tmp / f"f_{b // SELECT_BATCH:03d}_%05d.jpg")], capture_output=True, text=True)
        if r.returncode != 0:
            raise FramesError(f"ffmpeg failed on {video}: {r.stderr.strip()[-300:]}")
    files = sorted(tmp.glob("f_*.jpg"))
    if len(files) != len(want):
        raise FramesError(f"{video}: asked ffmpeg for {len(want)} frames, got {len(files)}")
    index: list[dict] = []
    prev = None
    for k, (f, t) in enumerate(zip(files, want)):
        g = grey(f)
        final = k == len(files) - 1
        if prev is not None and int((abs(g - prev) > 40).sum()) <= SAME_FRAME_PX and not final:
            continue
        fid = f"{stem}_t{int(round(t * 10)):05d}"
        if index and index[-1]["frame"] == fid:
            continue
        shutil.move(str(f), str(out / f"{fid}.jpg"))
        index.append({"frame": fid, "t": round(t, 3)})
        prev = g
    (out / "index.json").write_text(json.dumps(index, indent=1) + "\n")
    contact_sheets(out, index)
    return index, th


def skeleton(root: Path, video: Path, index: list[dict]) -> Path:
    rel = str(video.relative_to(root)) if video.is_relative_to(root) else str(video)
    pairs = list(zip(index, index[1:])) if len(index) > 1 else [(index[0], None)]
    lines = [{"video": rel, "t": cur["t"], "frame": cur["frame"], "frame_after": nxt["frame"] if nxt else None,
              "screen": TODO, "action": {"type": TODO, "target": TODO}, "expectation": {"changes": TODO},
              "source": "inferred", "confidence": None, "verified": None} for cur, nxt in pairs]
    out = root / "clone" / "trace" / f"{video.stem}.draft.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in lines))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("videos", nargs="+", type=Path)
    ap.add_argument("--threshold", default="auto", help="scene-change cutoff, or 'auto' (default)")
    ap.add_argument("--max-per-min", type=float, default=60, help="auto mode: frame-rate ceiling per minute")
    ap.add_argument("--min-gap", type=float, default=0.5, help="seconds between kept frames")
    a = ap.parse_args()
    try:
        if a.threshold != "auto":
            float(a.threshold)
    except ValueError:
        die(f"--threshold must be 'auto' or a number, got {a.threshold!r}")
    try:
        root = find_root()
        tool("ffmpeg"), tool("ffprobe")
        try:
            import numpy  # noqa: F401
            import PIL  # noqa: F401
        except ImportError as e:
            raise FramesError(f"{e.name} missing (`pip install pillow numpy`)")
        videos = [v.resolve() for v in a.videos]
        for v in videos:
            if not v.is_file():
                raise FramesError(f"video {v} not found")
        lines, total = [], 0
        for v in videos:
            index, th = extract(root, v, a.threshold, a.min_gap, a.max_per_min)
            sheets = len(list((root / "clone" / "frames" / v.stem).glob("sheet_*.jpg")))
            draft = skeleton(root, v, index)
            msg = (f"{v.name}: {len(index)} frames (threshold {th}), {sheets} contact sheet(s) -> clone/frames/"
                   f"{v.stem}/; {max(1, len(index) - 1)} draft steps -> {draft.relative_to(root)}")
            print(msg)
            lines.append(msg)
            total += len(index)
    except FramesError as e:
        die(str(e))
    result = f"RESULT: GREEN — {total} frames from {len(videos)} video(s); annotate clone/trace/*.draft.jsonl"
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    log = root / "clone" / "evidence" / f"extract_frames-{stamp}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("\n".join(lines + [result]) + "\n")
    print(result)
    print(f"log: {log.relative_to(root)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
