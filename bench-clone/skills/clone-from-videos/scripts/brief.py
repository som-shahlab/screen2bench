#!/usr/bin/env python3
"""brief.py PROJECT [--max-tokens N] [--max-screens N] [--json]: everything one builder needs: a short index
(clone/private/brief.md, git-ignored; the FITS line is printed) and one file per screen type
(clone/private/brief/T01.md, ...), opened when that type is built (a single 59 KB brief was re-read 2-6 times
and drove 2-3 compactions per build).

Reads only prep's masked outputs (clone/private/packets/*: checklist.txt and packet.json; clone/frames/<video>/
key frames) plus the task goals and the config. The index holds:
  FITS yes|no  (screens <= --max-screens and estimated tokens <= --max-tokens): yes = the solo path, no = the
               build workflow;
  the distinct-screen and screen-type counts first (prep folds blank and loading frames into no screen, and
  repeated states of one page into one screen with states; screen_types groups screens whose own interface text
  matches, the same page or tab for different records, into one type, built once and routed per record);
  the tasks (id, difficulty, goal verbatim); with no task files, quick_prepare's stubs (clone/private/goals.json):
  one per workflow recording covering its whole flow through its final step, and up to 3 tour lookups;
  each video's timeline (which screen is on screen when), the recorded path for golden steps;
  the lines most screens share (header, nav), once;
  one line per screen type (its screens, its contact sheet, its file, its first labels);
  each workflow recording's steps (every recording's also in clone/private/steps/<video>.md), from consecutive-frame
  OCR diffs, each recording with its own budget so every workflow's end is covered: time, screen, the control or
  label, and what changed (a screen or tab opened, a dialog, a field's value as a kind, a download, a row leaving a
  list, a notice confirming a record action), masked with the packets' own Masker;
  the contact sheets to read up front, all in one message: clone/private/sheets/types_NN.jpg (every screen's key
  frame, grouped by type) and clone/private/steps/steps_<video>_NN.jpg (up to STEP_IMAGES step frames per
  recording, in time order), 2x2 at 784x441 a frame with a label strip above each.
A type's file holds, per screen, its key frames, its full-size tile (clone/private/tiles/tile_NN.jpg, for copying
exact text), its checklist without the shared lines, and its states.
Checklists are prep's masked text: personal data is already a surrogate or <PD>. Never paste a <PD> line's
neighbourhood from a frame into the clone; use surrogates.py for every person, ID or organisation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

LINE = re.compile(r"^\[(\d+),\s*(\d+)\]\s+(.*)$")


def read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def tasks_of(root: Path, cfg: dict) -> list[dict]:
    src = cfg.get("task_source")
    dirs = [root / src] if isinstance(src, str) and src else []
    dirs += [root / "inputs" / "tasks"]
    for d in dirs:
        files = sorted(d.rglob("*.json")) if d.is_dir() else []
        if files:
            out = []
            for f in files:
                t = read_json(f, {}) or {}
                out.append({"id": t.get("id", f.stem), "difficulty": t.get("difficulty") or t.get("tier") or "",
                            "goal": t.get("goal", ""), "file": str(f.relative_to(root))})
            return out
    return []


def screens_of(root: Path) -> list[dict]:
    from text_coverage import holds_private, private_terms  # noqa: PLC0415

    private = private_terms(root)  # the type files list "ui" strings as text to copy (critics read them too)
    out = []
    for d in sorted((root / "clone" / "private" / "packets").glob("*/")):
        p = read_json(d / "packet.json", {}) or {}
        cl = (d / "checklist.txt").read_text(errors="replace").splitlines() if (d / "checklist.txt").is_file() else []
        head = [l for l in cl if l.startswith("#")]
        items = []
        for l in cl:
            m = LINE.match(l)
            if m:
                items.append((int(m.group(1)), int(m.group(2)), m.group(3).strip()))
        kf = [k for k in p.get("key_frames") or [] if k.get("frame")]
        best = next((k for k in kf if k.get("why") == "most text"), kf[0] if kf else None)
        ui = list(dict.fromkeys(it["text"].strip() for it in p.get("checklist") or []
                                if it.get("kind") == "ui" and it.get("text", "").strip()
                                and not holds_private(it["text"], private)))
        out.append({"id": p.get("id") or d.name, "head": head, "items": items, "seen_in": p.get("seen_in") or {},
                    "states": [st for st in p.get("states") or [] if isinstance(st, dict)],
                    "key_frames": [k["frame"] for k in kf], "tile_frame": best["frame"] if best else None,
                    "ui": ui or [t for _, _, t in items if "<PD>" not in t and not holds_private(t, private)]})
    return out


def timelines(screens: list[dict]) -> dict[str, list[tuple[float, float, str]]]:
    tl: dict[str, list] = {}
    for s in screens:
        for video, spans in s["seen_in"].items():
            for span in spans or []:
                if isinstance(span, (list, tuple)) and len(span) >= 2:
                    tl.setdefault(video, []).append((float(span[0]), float(span[1]), s["id"]))
    return {v: sorted(x) for v, x in tl.items()}


TILE_PER = 1  # screens per tile image: one at full 1280x720, so small labels, toolbars and tab rows reach
# the model at full size (a 2x2 tile at 2560x1440 is shown at ~60%)
TILE_TOKENS = 1250  # a 1280x720 image
# contact sheets, 2x2, read up front: fewer, denser images get opened, where many single tiles and step images
# mostly go unread.
# A cell is 784x441, so a sheet is 1568 px wide, the size a Read shows without scaling it down (a 2560-wide
# sheet is shrunk to ~60% and small labels go unbuilt); the full-size tiles stay for copying exact text.
SHEET_PER, CELL_W, CELL_H = 4, 784, 441
SHEET_TOKENS = 2000  # a 1568x930 image
TYPE_J = 0.6  # screens of one type: their own interface words overlap this much (Jaccard) pairwise
STRIP = 24  # px: the id strip above each image
# tiles are NOT masked. Black boxes hide each field's look (a banner's layout, a date's format) and the builder
# guesses; privacy does not depend on the builder never seeing a value: every commit replaces recorded values
# with surrogates automatically (privacy_fix.py via the pre-commit hook).
MASK = False
# identifier-shaped words blacked out on the tiles: dates, phone/fax numbers, long digit runs, MRN-like codes
ID_SHAPED = re.compile(r"\d{4}-\d\d-\d\d|\d{1,2}/\d{1,2}/\d{2,4}|\(?\d{3}\)?[-. ]?\d{3}[-.]\d{4}|\d{5,}|[A-Z]{2,5}-?\d{4,}")
WORD = re.compile(r"[a-z]{3,}")


def redaction(root: Path, cfg: dict):
    """(frame id -> boxes to black out): OCR words that hold a personal-data term's name token or are identifier-
    shaped. The builder reads every label legibly but never a real name, ID or date, so it cannot type one."""
    pd = root / str(cfg.get("personal_data_file") or "clone/personal_data.txt")
    toks = set()
    if pd.is_file():
        for ln in pd.read_text(errors="replace").splitlines():
            if ln.strip() and not ln.startswith("#"):
                toks |= set(WORD.findall(ln.lower()))
    boxes: dict[str, list] = {}
    for f in (root / "clone" / "frames").glob("*/ocr_words.json"):
        for fid, words in (read_json(f, {}) or {}).get("frames", {}).items():
            for w in words or []:
                if isinstance(w, list) and len(w) == 5 and isinstance(w[0], str):
                    if ID_SHAPED.search(w[0]) or set(WORD.findall(w[0].lower())) & toks:
                        boxes.setdefault(fid, []).append(w[1:])
    return boxes


def tiles(root: Path, screens: list[dict], write: bool, cfg: dict | None = None) -> list[Path]:
    """Each screen's key frame at full size (TILE_PER per image), labelled with the screen id, personal data blacked
    out: every label legible, no real name, ID or date."""
    cells = [(s["id"], root / "clone" / "frames" / f"{s['tile_frame']}.jpg") for s in screens if s.get("tile_frame")]
    cells = [(i, f) for i, f in cells if f.is_file()]
    out_dir = root / "clone" / "private" / "tiles"
    paths = [out_dir / f"tile_{n // TILE_PER + 1:02d}.jpg" for n in range(0, len(cells), TILE_PER)]
    if not write:
        return paths
    from PIL import Image, ImageDraw
    hide = redaction(root, cfg or {}) if MASK else {}
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("tile_*.jpg"):
        old.unlink()
    for n, path in zip(range(0, len(cells), TILE_PER), paths):
        ims = []
        for sid, f in cells[n:n + TILE_PER]:
            im = Image.open(f).convert("RGB")
            if MASK:
                dr = ImageDraw.Draw(im)
                for x0, y0, x1, y1 in hide.get(f.stem, []):
                    dr.rectangle([x0 - 2, y0 - 2, x1 + 2, y1 + 2], fill="black")
            ims.append((sid, im))
        w, h = max(im.width for _, im in ims), max(im.height for _, im in ims)
        cols = 1 if TILE_PER == 1 else 2
        # the id goes in a strip ABOVE the frame: a label drawn on the frame covered the app's logo and first nav items
        sheet = Image.new("RGB", (cols * w, ((TILE_PER + cols - 1) // cols) * (h + STRIP)), "black")
        d = ImageDraw.Draw(sheet)
        for k, (sid, im) in enumerate(ims):
            x, y = (k % cols) * w, (k // cols) * (h + STRIP)
            sheet.paste(im, (x, y + STRIP))
            d.text((x + 6, y + 5), sid, fill="yellow")
        sheet.save(path, quality=88)
    return paths


TRACE = Path(__file__).resolve().parents[2] / "trace-recordings" / "scripts"
STEP_EVENTS = {"workflow": 40, "tour": 25}  # transcript lines per recording: each recording its own budget, so
# every workflow's end is covered (a budget shared by all workflows leaves a long form fill a few frames and
# the final clear none)
OPTION_SET = "the option or text"  # value_kind's words for a chosen option (draft_tasks.OPTION reads them)
STEP_IMAGES = {"workflow": 16, "tour": 8}  # step frames per recording, its last step always among them, on 2x2
# contact sheets in time order
DOWNLOAD = re.compile(r"\bdownload(?:ed|ing)\b|\bsaved to\b", re.I)
DOC = re.compile(r"letter|document|\.pdf\b|\bnote\b|report|fax|attachment", re.I)
COUNT = re.compile(r"\d+")
LISTCOUNT = re.compile(r"\b(?:total|results?|items?|rows?|showing|records?|entries|active|queue)\b", re.I)
# a confirmation the app shows after a record action ("<record> cleared from worklist", "note added successfully",
# "your request has been submitted"): a past participle bound to "successfully" or "has been", or a removal bound to
# "from". "<verb> to" is not enough: list cells, statuses and history lines read "assigned to", "submitted to"
_DONE = (r"(?:cleared|removed|deleted|sent|submitted|saved|approved|rejected|denied|released|posted|signed|completed|"
         r"cancell?ed|archived|assigned|resolved|closed|updated|created|added|faxed|uploaded|attached|scheduled|"
         r"transferred|moved|returned|routed|queued)")
NOTICE = re.compile(rf"\bsuccessfully\s+{_DONE}\b|\b{_DONE}\s+successfully\b|\b(?:has|have)\s+been\s+"
                    rf"(?:successfully\s+)?{_DONE}\b|\b(?:cleared|removed|deleted|archived|dismissed)\s+from\b", re.I)
NOTICE_MARK = "a notice confirms a record action"  # draft_tasks reads these words
MISREAD = "its words also read as the value of"  # a notice the trace also logged as a field's value (draft_tasks)
SCROLL_PX = 40  # a frame shifted at least this far scrolled; a notice pushing content shifts it a few px
NOTICES_KEPT = 10  # notices a thinned trace keeps on top of its budget
NOTICE_WINDOW = 4.0  # seconds: a notice like one logged this recently on the same screen, with no screen change
# between, is that notice read again (OCR splits and re-reads it); so is one like a line on the frame before
# not a confirmation: a relative clause ("notes that have been signed cannot ...": help text) or an agent after the
# action ("removed from worklist 01/02 by RN": a history row)
_NOT_NOTICE = re.compile(r"\b(?:that|which|who)\s+(?:has|have|had|is|are|was|were)\b|\bby\s+\S", re.I)
ICD = re.compile(r"^[A-TV-Z]\d{2}(?:\.\d{1,4})?$")
CPT = re.compile(r"^(?:\d{5}|[A-Z]\d{4})$")


def _prep():
    """prep.py (trace-recordings) as a module: lines_of, Masker, masker_for, transient."""
    if str(TRACE) not in sys.path:
        sys.path.insert(0, str(TRACE))
    import prep  # noqa: PLC0415
    return prep


def workflow_videos(root: Path) -> list[str]:
    vids = sorted(d.name for d in (root / "clone" / "frames").glob("*/") if (d / "index.json").is_file())
    wf = [v for v in vids if re.search(r"workflow|task|flow", v, re.I)]
    return wf or vids[-1:]


def videos(root: Path) -> list[tuple[str, str]]:
    """[(video, "workflow"|"tour")]: every recording; a workflow records a piece of work, the rest are tours."""
    vids = sorted(d.name for d in (root / "clone" / "frames").glob("*/") if (d / "index.json").is_file())
    wf = set(workflow_videos(root))
    return [(v, "workflow" if v in wf else "tour") for v in vids]


def _frame_lines(root: Path, video: str, prep) -> dict[str, list]:
    """{frame name: [(text, box or None), ...]} in reading order: OCR boxes (ocr_words.json) when cached, else the
    text cache (ocr.json) line by line."""
    d = root / "clone" / "frames" / video
    words = (read_json(d / "ocr_words.json", {}) or {}).get("frames") or {}
    if words:
        return {n: prep.lines_of(ws) if ws else [] for n, ws in words.items()}
    o = read_json(d / "ocr.json", {}) or {}
    o = o.get("frames", o) if isinstance(o, dict) else {}
    return {n: [(ln.strip(), None) for ln in str(t).splitlines() if ln.strip()] for n, t in o.items()}


def value_kind(raw: str, masked: str) -> str:
    """What kind of value a line holds, never the value: a date, an ID, a code, a name, a number, free text, or (an
    interface word the masker left alone, short) the option chosen, quoted."""
    import carry_over as co  # noqa: PLC0415 (prep put verify-benchmark on the path)
    kinds = {k for k, _, _, _ in co.spans(raw)}
    s = raw.strip()
    if ICD.match(s):
        return "an ICD-10 code"
    if CPT.match(s):
        return "a CPT/HCPCS code"
    for k, name in (("date", "a date"), ("phone", "a phone number"), ("email", "an email"), ("ssn", "an SSN"),
                    ("id", "an ID")):
        if k in kinds:
            return name
    if masked != raw:
        return "a name or identifier (masked)"
    if re.fullmatch(r"[\d.,$%/ -]+", s):
        return "a number"
    n = len(s.split())
    from deid_scan import known  # noqa: PLC0415
    toks = re.findall(r"[a-z]+", s.lower())
    if n <= 4 and toks and not re.search(r"\d", s) and all(known(w) for w in toks):
        return f"{OPTION_SET} '{masked}'"  # ordinary words only: a misread name never shows
    return f"free text ({n} words)"


def _label(lines: list, i: int, skip: set[str]) -> str:
    """The interface line labelling line i: the nearest line on its left in the same row, else the nearest above it
    that overlaps it horizontally (within 3 line heights); '' when the lines carry no boxes."""
    _, raw, box = lines[i]
    if box is None:
        return ""
    x0, y0, x1, y1 = box
    h = max(8, y1 - y0)
    best, dist = "", 1e9
    for k, (m, r, b) in enumerate(lines):
        if k == i or b is None or m in skip or m != r or re.search(r"\d", m) or not re.search(r"[A-Za-z]{2}", m):
            continue
        same_row = abs((b[1] + b[3]) / 2 - (y0 + y1) / 2) <= h / 2 and b[2] <= x0 + 4
        above = 0 <= y0 - b[3] <= 3 * h and b[0] < x1 and b[2] > x0
        if same_row or above:
            d = (x0 - b[2]) if same_row else (y0 - b[3]) * 2
            if d < dist:
                best, dist = m, d
    return best.rstrip(" :*")


def _diff(old: list, new: list) -> tuple[list[int], list[tuple[int, int]], int]:
    """(indexes of new lines that appeared, [(old index, new index)] of lines whose text changed in place, vertical
    scroll in px) between two frames' masked lines [(masked, raw, box)]. Lines found in both frames give the scroll;
    a new line whose place (scroll undone) held another text changed in place; one whose place was off the old frame
    scrolled into view and counts as neither; OCR jitter (two readings of one text) is no change."""
    import difflib  # noqa: PLC0415
    pos: dict[str, list] = {}
    for m, _, b in old:
        pos.setdefault(m, []).append(b)
    once = Counter(m for m, _, _ in new)
    # only a line shown once in each frame gives the scroll: a list repeats "Elective" in every row
    dys = sorted(b[1] - pos[m][0][1] for m, _, b in new
                 if once[m] == 1 and len(pos.get(m, ())) == 1 and b is not None and pos[m][0] is not None)
    dy = dys[len(dys) // 2] if dys else 0
    olds = [(i, b) for i, (m, _, b) in enumerate(old) if b is not None and m not in {x[0] for x in new}]
    top = min((b[1] for _, _, b in old if b is not None), default=0)
    bottom = max((b[3] for _, _, b in old if b is not None), default=0)
    seen_new = {x[0] for x in old}
    appeared, changed = [], []
    for i, (m, r, b) in enumerate(new):
        if m in seen_new:
            continue
        if b is None:
            appeared.append(i)
            continue
        y0, y1 = b[1] - dy, b[3] - dy
        if dy and (y1 < top or y0 > bottom):
            continue  # scrolled into view
        h = max(8, b[3] - b[1])
        hit = next((k for k, ob in olds if abs((ob[1] + ob[3]) / 2 - (y0 + y1) / 2) <= h * 0.7
                    and ob[0] < b[2] and ob[2] > b[0]), None)
        if hit is None:
            appeared.append(i)
            continue
        o = old[hit][0]
        if difflib.SequenceMatcher(None, o.lower(), m.lower()).ratio() >= 0.75 and not m.startswith(o):
            continue  # one text read twice
        changed.append((hit, i))
    return appeared, changed, dy


def _document(lines: list) -> bool:
    """A document view (a letter, a note, a report): most of its lines are prose (6+ words)."""
    return len(lines) >= 5 and sum(len(m.split()) >= 6 for m, _, _ in lines) >= 0.4 * len(lines)


def notice_text(masked: str) -> str:
    """A notice's action phrase alone ('... cleared from ...'): every word around it reads '...', since what was
    acted on is often a record's name, and a name made of ordinary words passes any dictionary test."""
    m = NOTICE.search(masked)
    if not m:
        return ""
    return " ".join((["..."] if masked[:m.start()].strip() else []) + [m.group(0)]
                    + (["..."] if masked[m.end():].strip() else []))


def _same_notice(a: str, b: str) -> bool:
    """One notice read twice: the same action words, and one text holds the other or OCR changed a few letters.
    "Request saved successfully" and "Request submitted successfully" are two actions."""
    import difflib  # noqa: PLC0415
    ma, mb = NOTICE.search(a), NOTICE.search(b)
    if not ma or not mb or " ".join(ma.group(0).lower().split()) != " ".join(mb.group(0).lower().split()):
        return False
    a, b = a.lower(), b.lower()
    return a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() >= 0.75


def _notices(lines: list, ever: set[str], first: bool = False) -> list[int]:
    """The index of the one line that reads as a confirmation notice and was never shown before in this recording,
    or []. A list column such as 'Sent to' is shown from the first frame, so it never counts; a notice has 3 to 16
    words, no relative clause and no agent after the action. A notice is one line: two or more different matches on
    one frame are a log or a history list, not a confirmation. On a screen opened for the first time (a confirmation
    page, or any page's own text) a line with a digit is a row or a record's text, and a line with every word
    capitalised is a heading (unless it says "successfully"); neither is counted."""
    hits = [i for i, (m, _, _) in enumerate(lines)
            if m not in ever and 3 <= len(m.split()) <= 16 and not m.rstrip().endswith(":") and NOTICE.search(m)
            and not _NOT_NOTICE.search(m)
            and not (first and (re.search(r"\d", m) or (all(w[:1].isupper() for w in m.split())
                                                        and "successfully" not in m.lower())))]
    a = lines[hits[0]][0].lower() if hits else ""
    if not hits or any(not (lines[i][0].lower() in a or a in lines[i][0].lower()) for i in hits[1:]):
        return []   # one notice split by OCR is one text inside the other; anything else is a log
    return hits[:1]


def transcript(root: Path, video: str, mask=None, info: dict | None = None, screens: list[dict] | None = None,
               prep=None) -> list[dict]:
    """The recording's steps from consecutive-frame OCR diffs: [{"t", "frame", "screen", "control", "what", "kind"}],
    in order. A step is a screen or tab opened (a document view said so), a dialog or panel appearing (named by its
    title) or closing, a field getting a value (its label; a kind, never the value; an option's interface text
    quoted), a download, a row leaving a list, or a notice confirming a record action (its action words only;
    after a screen change it is added to that step, so a record action whose control also leaves the screen is
    still in the trace). A notice only adds: every other step is the one the trace has without notices, and a
    same-screen notice is its own step after the frame's others. None on a document view opened (a letter's "has been
    denied" is its text) and none scrolled into view: a notice appears in place. Text is masked with the packets' own Masker (personal data a surrogate or <PD>), so a step
    holds nothing the packets do not."""
    prep = prep or _prep()
    mask = mask or prep.masker_for(root)
    if info is None:
        info = (read_json(root / "clone" / "private" / "packets" / "index.json", {}) or {}).get("frames") or {}
    spans = timelines(screens) if screens is not None else {}
    cache: dict[str, dict] = {}

    def lines_of(ref: str) -> list:  # "<video>/<frame>": a duplicate's text is its original's, maybe in another video
        v, _, name = ref.rpartition("/")
        if v not in cache:
            cache[v] = _frame_lines(root, v, prep)
        return cache[v].get(name, [])
    events: list[dict] = []
    prev = None  # (screen, state, lines)
    seen: dict[str, list] = {}  # screen -> its lines when last left, in this video
    shown: set[str] = set()  # every line shown since this screen opened: OCR that re-segments a line is no change
    counts: dict[tuple, int] = {}  # (screen, a list count's text with # for its number) -> the number last shown
    ever: set[str] = set()  # every masked line shown so far in this recording: a notice is new text
    noted: list[list] = []  # [notice, t logged, t last seen]: OCR re-reads one notice in the next frames
    since = 0.0  # t of the last screen change: a notice logged before it was another action's
    later: list[tuple[int, dict]] = []  # (index, same-screen notice step): inserted at the end, so no other step moves
    misreads: dict[int, dict] = {}  # id(notice step) -> the value step its own line was logged as
    touched: set[int] = set()  # value steps a later line updated in place (may hold a real fill): never marked

    def add(t, fid, screen, control, what, kind):
        last = events[-1] if events else None
        if last and last["kind"] == kind == "value" and last["screen"] == screen and last["control"] == control:
            last.update(t=t, frame=fid, what=what)  # typing: the field's last value
            touched.add(id(last))
            return
        events.append({"t": t, "frame": fid, "screen": screen, "control": control, "what": what, "kind": kind})
    for e in read_json(root / "clone" / "frames" / video / "index.json", []) or []:
        fid, t = e.get("frame"), float(e.get("t") or 0)
        if not fid:
            continue
        inf = info.get(f"{video}/{fid}", {})
        raw = lines_of(str(inf.get("dup_of") or f"{video}/{fid}"))
        lines = [(mask(r), r, b) for r, b in raw]
        sig = frozenset(w for m, _, _ in lines for w in prep.ui_words(m))
        screen = inf.get("screen") if info else next(
            (sid for a, b, sid in spans.get(video, []) if a - 0.01 <= t <= b + 0.01), None)
        state = inf.get("state")
        before = {m for m, _, _ in prev[2]} if prev else set()
        dl = [m for m, _, _ in lines if DOWNLOAD.search(m) and m not in before]
        if dl:
            ext = re.search(r"\.(pdf|docx?|xlsx?|csv|png|jpe?g|txt)\b", dl[0], re.I)
            add(t, fid, screen or (prev[0] if prev else None), "",
                f"a download ({ext.group(1).lower() + ' file' if ext else 'file'})", "download")
        if inf.get("transient") or (not info and prep.transient(sig, "\n".join(r for r, _ in raw))) or not lines:
            if prev and dl:
                prev = (prev[0], prev[1], prev[2] + [x for x in lines if x[0] in dl])
            continue
        first = prev is not None and screen != prev[0] and screen not in seen
        # a notice gone for longer than NOTICE_WINDOW and shown again is a second action, unless the screen held it
        # when it was left (a banner still there on return)
        held = seen.get(screen, []) if prev and screen != prev[0] else []
        back = {n for n, _, ts in noted if t - ts > NOTICE_WINDOW and n not in {m for m, _, _ in prev[2]}
                and not any(_same_notice(n, m) for m, _, _ in held)} if prev else set()
        notes = [] if prev is None or (first and _document(lines)) else [
            i for i in _notices(lines, ever - back if back else ever, first)
            if not any(_same_notice(lines[i][0], m) for m, _, _ in prev[2])
            and not any(since <= tl and t - ts <= NOTICE_WINDOW and _same_notice(lines[i][0], n)
                        for n, tl, ts in noted)]
        note, misread = "", None
        if notes:
            noted.append([lines[notes[0]][0], t, t])
            note = f"{NOTICE_MARK} '{notice_text(lines[notes[0]][0])}'"
        if prev is None or screen != prev[0]:
            since = t
            what = (f"starts on {screen}" if prev is None else f"opened {screen}") + \
                (" (a document view)" if _document(lines) else "")
            if screen in seen:  # back on a screen seen earlier: rows gone since (a row left the list)
                old = seen[screen]
                cur = {m for m, _, _ in lines}
                gone = [m for m, _, _ in old if m not in cur]
                if [m for m, _, _ in old[:3]] == [m for m, _, _ in lines[:3]] and 1 <= len(gone) <= 8:
                    what += f"; {len(gone)} line(s) gone since it was last shown (a row left the list?)"
            add(t, fid, screen, "", what + (f"; {note}" if note else ""), "screen")
            shown = {m for m, _, _ in lines}
        else:
            appeared, changed, dy = _diff(prev[2], lines)
            if note and abs(dy) >= SCROLL_PX and notes[0] not in set(appeared) | {i for _, i in changed}:
                note = ""   # scrolled into view: text the page holds, not a confirmation that appeared
                noted.pop()
            titles = sorted((i for i in appeared if lines[i][0] == lines[i][1] and not re.search(r"\d", lines[i][0])
                             and re.search(r"[A-Za-z]{3}", lines[i][0]) and lines[i][2] is not None),
                            key=lambda i: (-(lines[i][2][3] - lines[i][2][1]), lines[i][2][1]))
            gone = len(prev[2]) - len(lines)
            reps = Counter(m for m, _, _ in lines)
            rows = max(reps.values(), default=0) >= 4  # a list: rows scroll, highlight and re-read
            if rows:  # only text that is not a row's (once on screen, no digits, no personal data) makes a dialog
                appeared = [i for i in appeared if reps[lines[i][0]] == 1 and lines[i][0] == lines[i][1]
                            and not re.search(r"\d", lines[i][0])]
            if len(appeared) >= 4:
                title = lines[titles[0]][0] if titles else ""
                add(t, fid, screen, title, "a dialog or panel appeared" + (f" '{title}'" if title else "") +
                    (f" (state {state})" if state != prev[1] else ""), "dialog")
            elif gone >= 4 and not appeared and not changed and not dy:
                add(t, fid, screen, "", "a dialog or panel closed", "dialog")
            else:
                skip = {lines[i][0] for i in appeared} | {lines[i][0] for _, i in changed}
                cands = [i for i in [i for _, i in changed] + appeared
                         if re.search(r"[A-Za-z0-9]", lines[i][0]) and lines[i][0] not in shown
                         and lines[i][0] not in dl]  # a download notice is its own step
                if rows:
                    pass  # a list: a row highlighted or re-read is no field getting a value
                elif len(cands) > 3:
                    add(t, fid, screen, "", f"the view changed ({len(cands)} lines new or changed)", "view")
                else:
                    for i in cands:
                        m, r, _ = lines[i]
                        lab = _label(lines, i, skip)
                        n0 = len(events)
                        add(t, fid, screen, lab, f"{lab or 'a field'} got {value_kind(r, m)}", "value")
                        if note and i == notes[0] and len(events) > n0:
                            misread = events[-1]   # the notice's own line, logged as a new field value
        for m, _, _ in lines:  # a list's count that fell: a row left the list (cleared, sent, moved on)
            if LISTCOUNT.search(m) and 1 <= len(COUNT.findall(m)) <= 2:
                key, n = (screen, COUNT.sub("#", m)), sum(map(int, COUNT.findall(m)))
                if key in counts and 0 < counts[key] - n <= 50:
                    add(t, fid, screen, key[1], f"'{key[1]}' fell by {counts[key] - n}: a row left the list", "rows")
                counts[key] = n
        if note and not (prev is None or screen != prev[0]):   # same screen: its own step, after the frame's others
            step = {"t": t, "frame": fid, "screen": screen, "control": "", "kind": "notice", "what": note}
            later.append((len(events), step))
            if misread is not None:
                misreads[id(step)] = misread
        for e in noted:   # when each notice was last on screen
            if any(_same_notice(e[0], m) for m, _, _ in lines):
                e[2] = t
        if prev and screen != prev[0]:
            seen[prev[0]] = prev[2]
        shown |= {m for m, _, _ in lines}
        ever |= {m for m, _, _ in lines}
        prev = (screen, state, lines)
    for i, e in reversed(later):
        events.insert(i, e)
    for n, e in enumerate(events):
        v = misreads.get(id(e))
        # only a value step no later line updated in place: an updated one may hold a real fill
        if v is not None and id(v) not in touched:
            at = next(j for j in range(n) if events[j] is v)
            e["what"] += misread_mark(v["control"], misread_key(v), len(misread_hits(events, v["control"],
                                                                                    misread_key(v), at)))
    return events


def misread_key(e: dict) -> str:
    """[v<t>:<hash>]: a value step's rendered time and text."""
    return f"[v{e['t']:.0f}:{hashlib.sha1(e['what'].encode()).hexdigest()[:8]}]"


MARK = re.compile(rf"; {MISREAD} '(.*?)' (\[v\d+:[0-9a-f]{{8}})#(\d+)\]")


def misread_mark(control: str, key: str, k: int) -> str:
    """'; its words also read as the value of '<field>' [v<t>:<hash>#k]': the notice's own line was logged as the
    k-th value step (from 0) with that field and key before it. Field, second and text are not unique (one frame can
    log two alike values in one field), so the ordinal names the very step; thin() rewrites it for the lines it keeps
    and draft_tasks drops exactly that step."""
    return f"; {MISREAD} '{control}' {key[:-1]}#{k}]"


def misread_hits(steps: list[dict], control: str, key: str, upto: int) -> list[int]:
    """Indexes of the steps before upto that a mark (field, key) can name, in order (trace events or parsed steps)."""
    return [j for j in range(upto) if " got " in steps[j]["what"] and steps[j]["control"] == control
            and misread_key(steps[j]) == key]


def thin(events: list[dict], budget: int, fields: bool = False) -> list[dict]:
    """At most budget events in order: screens, dialogs, downloads and rows leaving a list first, then values evenly;
    the last event always stays (the end of the recorded work), and every notice (up to NOTICES_KEPT) is kept on top
    of the budget. With fields (a workflow recording), the first value of every labelled control and every distinct
    chosen option are kept on top, at most budget more: the task drafts are written from these lines, and a long form
    thinned to its screens drafted a task with 8 of the 23 fields the recording fills (a task is the whole recorded
    workflow: every field it fills, its decision and its save). The other lines (view changes, unlabelled values,
    repeats) keep the share they had, so no draft step is lost to them."""
    # a notice (a record action the app confirmed, at most NOTICES_KEPT) is kept on top of the budget and outside
    # both pools, so the other lines chosen are exactly the ones chosen without it
    notices = [i for i, e in enumerate(events) if e["kind"] == "notice"][:NOTICES_KEPT]
    if len(events) - len(notices) <= budget:
        return events
    others = [i for i, e in enumerate(events) if e["kind"] != "notice"]
    last = others[-1] if others else len(events) - 1
    major = [i for i in others if i != last and events[i]["kind"] in ("screen", "dialog", "download", "rows")]
    rest = [i for i in others if i != last and i not in set(major)]
    keep = [last]
    for pool in (major, rest):
        room = budget - len(keep)
        if room <= 0:
            break
        keep += pool if len(pool) <= room else [pool[int(k * len(pool) / room)] for k in range(room)]
    keep += notices
    if fields:
        seen, extra = set(), []
        for i, e in enumerate(events):
            if e["kind"] != "value" or not e.get("control"):
                continue
            opt = OPTION_SET in e.get("what", "")
            key = (e.get("screen"), e["control"], e.get("what") if opt else "")  # one label on two screens: two fields
            if key not in seen:   # an option re-read by OCR flicker is one choice, not one line per frame
                seen.add(key)
                extra.append(i)
        extra = [i for i in extra if i not in set(keep)]
        if len(extra) > budget:   # bounded: OCR noise can never more than double the transcript
            extra = [extra[int(k * len(extra) / budget)] for k in range(budget)]
        keep += extra
    # a kept notice's own misread value step stays with it (the draft drops that step), added last so every other
    # line chosen is unchanged; its mark's ordinal is rewritten to count only the kept steps alike before it
    named = {}
    for i in notices:
        m = MARK.search(events[i]["what"])
        hits = misread_hits(events, m.group(1), m.group(2) + "]", i) if m else []
        if m and int(m.group(3)) < len(hits):
            named[i] = (m, hits, hits[int(m.group(3))])
            keep.append(named[i][2])
    kept = sorted(set(keep))
    out = []
    for i in kept:
        e = events[i]
        if i in named:
            m, hits, v = named[i]
            k = sum(j in set(kept) for j in hits[:hits.index(v)])
            e = dict(e, what=e["what"][:m.start()] + misread_mark(m.group(1), m.group(2) + "]", k) + e["what"][m.end():])
        out.append(e)
    return out


def step_line(n: int, e: dict, image: str = "") -> str:
    return f"{n}. t={e['t']:.0f}s · {e['screen'] or '?'} · {e['control'] or '-'} · {e['what']}" + \
        (f" · {image}" if image else "")


def transcripts(root: Path, screens: list[dict] | None = None) -> dict[str, dict]:
    """{video: {"kind": "workflow"|"tour", "events": [...]}} for every recording, each thinned to its own budget."""
    prep = _prep()
    mask = prep.masker_for(root)
    info = (read_json(root / "clone" / "private" / "packets" / "index.json", {}) or {}).get("frames") or {}
    out = {}
    for v, kind in videos(root):
        ev = transcript(root, v, mask, info, screens if not info else None, prep)
        out[v] = {"kind": kind, "events": thin(ev, STEP_EVENTS[kind], fields=kind == "workflow")}
    return out


def sheet(path: Path, cells: list[tuple[str, Path]]) -> None:
    """One contact sheet: up to SHEET_PER frames 2x2 at CELL_W x CELL_H, each with its label in a strip ABOVE it (a
    label drawn on the frame covered the app's logo and first nav items)."""
    from PIL import Image, ImageDraw
    rows = (len(cells) + 1) // 2
    im = Image.new("RGB", (2 * CELL_W, rows * (CELL_H + STRIP)), "black")
    d = ImageDraw.Draw(im)
    for k, (label, f) in enumerate(cells):
        x, y = (k % 2) * CELL_W, (k // 2) * (CELL_H + STRIP)
        fr = Image.open(f).convert("RGB")
        full = fr.width
        fr.thumbnail((CELL_W, CELL_H))
        im.paste(fr, (x, y + STRIP))
        # the scale on every cell: a builder that takes pixel sizes from the sheets builds rows, fonts and
        # sidebars at ~61% (more list rows than the recording shows) unless it opens a full-size tile
        scale = f" · shown at {round(100 * fr.width / full)}%" if fr.width < full else ""
        d.text((x + 6, y + 5), label + scale, fill="yellow")
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, quality=85)


def step_images(root: Path, trs: dict[str, dict], write: bool) -> dict[tuple[str, int], tuple[Path, int]]:
    """{(video, event index): (contact sheet, cell 1-4)}: per recording up to STEP_IMAGES of its steps' frames
    (screens and dialogs first, its last step always), on 2x2 sheets in time order (steps_<video>_NN.jpg)."""
    out_dir = root / "clone" / "private" / "steps"
    pick: dict[tuple[str, int], tuple[Path, int]] = {}
    for v, tr in trs.items():
        ev = tr["events"]
        last = len(ev) - 1
        major = [i for i in range(len(ev)) if ev[i]["kind"] not in ("value", "view")]
        order = ([last] if ev else []) + major + [i for i in range(len(ev)) if i not in major]
        chosen = sorted(dict.fromkeys(order[:STEP_IMAGES[tr["kind"]]]))
        for k, i in enumerate(chosen):
            pick[(v, i)] = (out_dir / f"steps_{v}_{k // SHEET_PER + 1:02d}.jpg", k % SHEET_PER + 1)
    if write:
        out_dir.mkdir(parents=True, exist_ok=True)
        for old in list(out_dir.glob("step_*.jpg")) + list(out_dir.glob("steps_*.jpg")):
            old.unlink()
        by_sheet: dict[Path, list] = {}
        for (v, i), (path, _) in sorted(pick.items(), key=lambda kv: (kv[1][0].name, kv[1][1])):
            e = trs[v]["events"][i]
            by_sheet.setdefault(path, []).append((f"{v} step {i + 1} t={e['t']:.0f}s {e['screen'] or ''}",
                                                  root / "clone" / "frames" / v / f"{e['frame']}.jpg"))
        for path, cells in by_sheet.items():
            sheet(path, cells)
    return pick


def image_tokens(p: Path) -> int:
    """What one Read of the image costs (width x height / 750, the API's image rule). A flat SHEET_TOKENS per sheet
    counted the 3x2 timeline sheets (1566x620, ~1.3k) as 2k, and 38 sheets put the PA brief over the solo limit, so
    the build ran in workflow mode with every solo hook off."""
    try:
        from PIL import Image  # noqa: PLC0415
        with Image.open(p) as im:
            w, h = im.size
        return max(1, w * h // 750)
    except Exception:  # noqa: BLE001 - unreadable or no PIL: the old flat guess
        return SHEET_TOKENS


def timeline_sheets(root: Path) -> dict[str, list[Path]]:
    """{recording: its time-ordered contact sheets clone/frames/<video>/sheet_N.jpg (extract_frames.py), in order}."""
    out = {}
    for d in sorted((root / "clone" / "frames").glob("*/")):
        shs = sorted(d.glob("sheet_*.jpg"), key=lambda f: int(re.sub(r"\D", "", f.stem) or 0))
        if shs:
            out[d.name] = shs
    return out


def image_ref(img: tuple[Path, int] | None) -> str:
    return f"{img[0].name} #{img[1]}" if img else ""


def write_steps(root: Path, trs: dict[str, dict], imgs: dict) -> None:
    """clone/private/steps/<video>.md: the recording's numbered steps (git-ignored, like the frames)."""
    d = root / "clone" / "private" / "steps"
    d.mkdir(parents=True, exist_ok=True)
    for v, tr in trs.items():
        body = [step_line(i + 1, e, image_ref(imgs.get((v, i)))) for i, e in enumerate(tr["events"])]
        (d / f"{v}.md").write_text(f"# {v} ({tr['kind']} recording): its steps in order, from consecutive-frame OCR "
                                   "changes. t · screen · control · what changed (values masked: a kind, never the "
                                   "value)\n" + "\n".join(body) + "\n")


def goal_stubs(root: Path, trs: dict[str, dict] | None = None) -> dict[str, str]:
    """Task stubs when no task files are given (an empty goals.json leaves the brief's Tasks section blank): one per
    workflow recording covering its whole flow through its final step, with checks on every state change it makes
    (a task that leaves recorded steps out loses those outcomes). No alt- or tour- stubs: they ask for work no
    recording shows. No segment tasks: a task is one whole unit of work, from its start to the decision it records;
    a 1-5 step fragment with one state change tests almost nothing, and eval values belong in the checks, not the
    goal (DECISION_RULE)."""
    trs = trs if trs is not None else transcripts(root, screens_of(root))
    out: dict[str, str] = {}
    wf_screens: set[str] = set()
    for v, tr in trs.items():
        ev = tr["events"]
        if tr["kind"] != "workflow" or not ev:
            continue
        wf_screens |= {e["screen"] for e in ev if e["screen"]}
        path = [e["screen"] for e in ev if e["kind"] == "screen"]
        path = [x for k, x in enumerate(path) if not k or x != path[k - 1]]
        n_val = sum(e["kind"] == "value" for e in ev)
        extra = [e["what"] for e in ev if e["kind"] in ("dialog", "download", "rows", "notice")
                 or (e["kind"] == "screen" and NOTICE_MARK in e["what"])]  # all listed
        # the last step that changes state, not the walk back to the list after it (a golden that stops at a "Back to list"
        # step never clears the record the recording cleared)
        last = max((k for k, e in enumerate(ev) if e["kind"] in ("value", "download", "rows", "notice")
                    or "a row left the list" in e["what"] or NOTICE_MARK in e["what"]), default=len(ev) - 1)
        out[f"wf-{slug(v)}"] = (
            f"STUB from workflow recording {v} (0-{ev[-1]['t']:.0f} s, {len(ev)} steps under '### {v}' in Recorded "
            f"steps): ONE task covering the whole recorded flow end to end, from its first step through its last state "
            f"change (step {last + 1}: {ev[last]['what']})" + f"; no shorter task for a part of it (further tasks: the write-tasks skill, up to 2 more flow tasks with "
            f"the recorded result on other records, then novel work on the recorded screens, never a copy or the same "
            f"path with only the option changed). Write its goal, "
            f"solution and checks from those steps: screens {' > '.join(path)}; {n_val} field values; "
            + "; ".join(extra) + ". Its checks read every state change those steps make (each saved entry with every "
            "field its form sets, each status, each row cleared, each item attached), not only the main one: a run that "
            "skips one must fail. Where the recording fills a set (several codes, attachments, line items), the seed "
            "carries every member it shows and the checks read the whole set, plus each choice the form records "
            "(every option set along the way). " + DECISION_RULE)
    return out


DECISION_RULE = (
    "The goal names the record and the structured values the agent types that no screen shows (a reference the caller "
    "gives, a code, a date), never the wording of free text and never the decision: where a screen the golden walk passes holds the facts a decision "
    "rests on (which outcome, which status, whether a follow-up is needed), the goal asks the agent to review "
    "them and determine it (\"review ... and determine whether ...\") and does not state the chosen value; "
    "expected_answer and rationale carry it and the checks read it. A decision picked from a native <select> the clone "
    "does not show on screen is redrawn as an on-page list once opened, as the recording shows it; the goal never "
    "names its options: naming one makes the decision and listing them hands over the choices (check_tasks: "
    "hidden_choices). "
    "Free text the agent writes (a note, a reason, a message) is never worded in the goal: the goal says what it "
    "must establish (the decision and why), never the facts it carries, and the checks are one contains eval per required fact (a short "
    "key term or value the record holds, case-folded; never the decision when the text explains one) plus an "
    "llm_judge eval for what it must say, never an exact match of the whole text (check_tasks reds an expected string "
    "of 20+ characters and 8+ words that the goal holds, or that the golden types and no goal, reset state or screen "
    "holds); what it must reason "
    "gets one rubric per fact the record supports (the code, the document the decision rests on, the reason against the nearest wrong "
    "one).")


def accents(f: Path) -> list[str]:
    """The saturated colours of a frame by area, as hex (buttons, tabs, links, status chips): prep's colour list is
    by share and is mostly the page's greys."""
    import colorsys

    from PIL import Image
    im = Image.open(f).convert("RGB")
    q = im.quantize(colors=16, method=Image.Quantize.MEDIANCUT)
    pal, total, out = q.getpalette(), im.width * im.height, []
    for n, i in sorted(q.getcolors(), reverse=True):
        rgb = tuple(pal[3 * i:3 * i + 3])
        _, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
        if s > 0.35 and v > 0.2 and n / total >= 0.002:
            out.append("#%02x%02x%02x" % rgb)
    return out[:6]


def row_pitch(boxes: list[list[int]]) -> int | None:
    """The px from one list or table row to the next: the median gap between text boxes that start at the same x
    (a column's cells), from the OCR boxes prep already has."""
    cols: dict[int, list[int]] = {}
    for x0, y0, *_ in boxes:
        cols.setdefault(round(x0 / 8), []).append(y0)
    gaps = []
    for ys in cols.values():
        ys = sorted(set(ys))
        if len(ys) >= 4:
            gaps += [b - a for a, b in zip(ys, ys[1:]) if 12 <= b - a <= 80]
    gaps.sort()
    return gaps[len(gaps) // 2] if len(gaps) >= 6 else None


def label_tokens(root: Path) -> dict[str, list[dict]]:
    """style_diff.frame_tokens for every packet, or {} when it cannot run (no numpy/PIL, no packets)."""
    try:
        from style_diff import frame_tokens  # noqa: PLC0415
        return frame_tokens(root)
    except Exception:  # noqa: BLE001 - the brief still prints the layout numbers
        return {}


def measured(root: Path, sid: str, frame: Path | None, tokens: list[dict] | None = None) -> str:
    """One line of numbers measured on a screen's recorded frame at its recorded size (prep's packet layout: bands
    and columns of one colour, text height, colours; plus row pitch and accent colours). Earlier builds took sizes
    from 61% contact sheets (16 px rows for the recording's 26) and named colours instead of reading them; colour,
    icons and placement were where those builds differed from their recordings most."""
    pk = read_json(root / "clone" / "private" / "packets" / sid / "packet.json", {}) or {}
    lay = pk.get("layout") or {}
    if not lay.get("size"):
        return ""
    w, h = lay["size"]
    band = lambda b, k: f"{b['box'][k]}-{b['box'][k + 2]} {b['colour']}"  # noqa: E731
    bands = [band(b, 1) for b in lay.get("bands", []) if b.get("colour") != "mixed"][:8]
    cols = [band(c, 0) for c in lay.get("columns", []) if c.get("colour") != "mixed"][:6]
    tp = lay.get("text_px") or {}
    pitch = row_pitch([c["box"] for c in pk.get("checklist", []) if len(c.get("box", [])) == 4])
    parts = [f"Measured on its frame at {w}x{h} (use these px and hex values; the sheets are at 61%):"]
    # one median "text boxes 12 px tall" for the whole frame is the body text's size, so headings come out a few px
    # small, and "colours by area" averages text into its background, so a blue button
    # is built green-grey. Each label's own measured text colour, background and CSS font-size
    # (style_diff.frame_tokens; a label's font-size is about its OCR box height)
    # replaces them.
    toks = [t for t in (tokens or []) if t.get("text") != "mixed"]  # every recorded label
    if toks:
        parts.append("each label as recorded, largest first (text colour on background, CSS font-size): " + "; ".join(
            f"'{t['label']}' {t['text']} on {t['background']} {t['font_px']}px" for t in toks))
    elif tp.get("median"):
        parts.append(f"body text {tp['median']} px (median OCR box, p25-p75 {tp.get('p25')}-{tp.get('p75')}; "
                     "headings and buttons are larger: read them on the frame)")
    if pitch:
        parts.append(f"list/table row pitch {pitch} px")
    if bands:
        parts.append("one-colour bands top to bottom, y px: " + ", ".join(bands))
    if cols:
        parts.append("one-colour columns left to right, x px: " + ", ".join(cols))
    if not toks:
        if pk.get("colours"):
            parts.append("colours by area: " + ", ".join(f"{c['hex']} {100 * c['share']:.0f}%" for c in pk["colours"][:6]))
        acc = accents(frame) if frame and frame.is_file() else []
        if acc:
            parts.append("saturated (buttons, tabs, links, status): " + ", ".join(acc))
    return parts[0] + " " + " · ".join(parts[1:])


def screen_types(screens: list[dict], shared: set[str]) -> list[list[dict]]:
    """Screens grouped into types, in screen order: a screen joins a type when its own interface words (shared chrome
    left out) overlap EVERY member's by TYPE_J (Jaccard), so one page or tab shown for several records is one type,
    built once and routed per record (earlier builds drew the Orders tab once per filmed patient and greyed out every
    other patient's tabs). Strict on purpose: a missed pair is two types the sheets show side by side; a wrong merge
    would hide a page."""
    def own(s: dict) -> set[str]:
        return {w for t in s["ui"] if t not in shared for w in re.findall(r"[a-z]{3,}", t.lower())}
    words = {s["id"]: own(s) for s in screens}

    def jac(a: set, b: set) -> float:
        return len(a & b) / len(a | b) if a | b else 0.0
    groups: list[list[dict]] = []
    for s in screens:
        fit = [(sum(jac(words[s["id"]], words[m["id"]]) for m in g) / len(g), g) for g in groups
               if all(jac(words[s["id"]], words[m["id"]]) >= TYPE_J for m in g)]
        if fit:
            max(fit, key=lambda x: x[0])[1].append(s)
        else:
            groups.append([s])
    return groups


SCREEN_LINE = re.compile(r"^### (s\d+)\b(.*)$", re.M)


def brief_text(root: Path) -> str:
    """The written brief: the index (clone/private/brief.md) and every screen type's file (clone/private/brief/)."""
    priv = root / "clone" / "private"
    files = [priv / "brief.md"] + sorted((priv / "brief").glob("T*.md"))
    return "\n".join(f.read_text(errors="replace") for f in files if f.is_file())


def recorded_types(root: Path) -> dict[str, dict]:
    """{type: {"screens": [ids], "workflow": bool, "dialog": parent screen id or None}} from the written brief; a
    brief without types (an older brief) gives each `### sNNN` screen its own type."""
    out: dict[str, dict] = {}
    for sid, rest in SCREEN_LINE.findall(brief_text(root)):
        m = re.search(r"· (T\d+) ·", rest)
        t = out.setdefault(m.group(1) if m else sid, {"screens": [], "workflow": False, "dialog": None})
        t["screens"].append(sid)
        t["workflow"] |= "· workflow ·" in rest
        if (d := re.search(r"· dialog over (s\d+)", rest)) and not t["dialog"]:
            t["dialog"] = d.group(1)
    return out


SECOND_APP_CHROME = 0.25  # a screen showing under a quarter of the shared chrome is drawn by another application
DIALOG_KEEPS, DIALOG_ADDS = 0.6, 3


def second_app(screens: list[dict], shared: set[str], wf_ids: list[str]) -> list[str]:
    """Tour-only screens of the application a workflow switches to: screens showing under SECOND_APP_CHROME of the
    shared chrome (another application's header), sharing 2+ interface lines with a workflow screen of that kind."""
    if not shared:
        return []
    low = [s for s in screens if len(set(s["ui"]) & shared) / len(shared) < SECOND_APP_CHROME]
    wf_lines = {u for s in low if s["id"] in wf_ids for u in s["ui"]}
    return [s["id"] for s in low if s["id"] not in wf_ids and len(set(s["ui"]) & wf_lines) >= 2]


def dialog_parents(screens: list[dict], shared: set[str], tl: dict) -> dict[str, str]:
    """{screen: the screen it opens over}: a screen a recording shows right after another, keeping DIALOG_KEEPS+ of
    that screen's own lines and adding DIALOG_ADDS+ of its own (an overlay leaves its page drawn under it)."""
    by = {s["id"]: s for s in screens}
    prev: dict[str, list[str]] = {}
    for spans in tl.values():
        for (_, _, a), (_, _, b) in zip(spans, spans[1:]):
            if a != b and a not in prev.setdefault(b, []):
                prev[b].append(a)
    out = {}
    for s in screens:
        own = set(s["ui"]) - shared
        for p in prev.get(s["id"], []):
            po = set(by[p]["ui"]) - shared if p in by else set()
            if po and len(own & po) / len(po) >= DIALOG_KEEPS and len(own - po) >= DIALOG_ADDS:
                out[s["id"]] = p
                break
    return out


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


NAME_SEP = re.compile(r"[\s,.]{1,3}")  # what may sit between the words of a name a screen draws ("Family, Given")


def shown_forms(name: str, lines: list[str]) -> list[str]:
    """The forms the screens draw a person's name in other than `name` itself: a run of the same words in another
    order, case or punctuation ("Family, Given" for "Given Family"), most frequent first."""
    words = sorted(w.casefold() for w in re.findall(r"\w+", name))
    if len(words) < 2:
        return []
    norm, seen = " ".join(name.split()), Counter()
    for line in lines:
        toks = list(re.finditer(r"\w+", line))
        for i in range(len(toks) - len(words) + 1):
            run = toks[i:i + len(words)]
            if sorted(t.group().casefold() for t in run) != words:
                continue
            if all(NAME_SEP.fullmatch(line[a.end():b.start()]) for a, b in zip(run, run[1:])):
                form = line[run[0].start():run[-1].end()]
                if " ".join(form.split()) != norm:
                    seen[form] += 1
    return [f for f, _ in seen.most_common(2)]


def people(root: Path) -> list[str]:
    priv = root / "clone" / "private"
    rec = [r.get("name") for r in read_json(priv / "surrogate_records.json", []) or [] if isinstance(r, dict)]
    spare = [f"{r.get('name')} | dob {r.get('dob')} | mrn {r.get('mrn')} | phone {r.get('phone')}"
             for r in read_json(priv / "spare_people.json", []) or [] if isinstance(r, dict)]
    drawn = [ln for f in sorted((priv / "packets").glob("*/checklist.txt"))
             for ln in f.read_text(errors="replace").splitlines() if not ln.startswith("#")]
    out = []
    for i, n in enumerate(rec):
        if n:
            forms = shown_forms(n, drawn)
            out.append(f"recorded person {i + 1} -> {n}" +
                       (" (the screens draw it " + " or ".join(f'"{f}"' for f in forms) + ")" if forms else ""))
    return out + [f"extra row: {x}" for x in spare]


def _spans(st: dict) -> str:
    return ", ".join(v + " " + " ".join(f"{a:.0f}-{b:.0f}s" for a, b in sp)
                     for v, sp in (st.get("seen_in") or {}).items())


def build(root: Path, max_tokens: int, max_screens: int, write_tiles: bool = False) -> tuple[str, dict]:
    cfg = read_json(root / "clone" / "config.json", {}) or {}
    tasks = tasks_of(root, cfg)
    safe = read_json(root / "clone" / "private" / "goals.json", {}) or {}
    for t in tasks:  # quick_prepare's goals with every real value replaced: the only goal text the clone may ship
        t["goal"] = safe.get(t["id"], t["goal"])
    screens = screens_of(root)
    trs = transcripts(root, screens)
    if not tasks:  # no task files: quick_prepare's stubs (one per workflow recording)
        stubs = {k: v for k, v in safe.items() if k.startswith("wf-")} or goal_stubs(root, trs)
        tasks = [{"id": k, "difficulty": "stub", "goal": v} for k, v in stubs.items()]
    # workflow screens first (the ones the workflow videos visit, in visit order): they carry the tasks and the
    # look comparison, so their images are read first and their text sits at the top; the tour's other screens follow
    tl = timelines(screens)
    wf_ids: list[str] = []
    for v in workflow_videos(root):
        for _, _, sid in tl.get(v, []):
            if sid not in wf_ids:
                wf_ids.append(sid)
    n = max(1, len(screens))
    df = Counter(t for s in screens for t in set(s["ui"]))
    shared = sorted(t for t, c in df.items() if len(screens) >= 4 and c >= max(3, n // 2))
    shared_set = set(shared)
    # the application the workflow switches to (payer portal, fax portal) is built with the workflow: its
    # tour-only screens follow the workflow ones, so its home, request form and created screens are not left stubs
    wf_ids += [sid for sid in second_app(screens, shared_set, wf_ids) if sid not in wf_ids]
    screens = sorted(screens, key=lambda s: wf_ids.index(s["id"]) if s["id"] in wf_ids else len(wf_ids))
    over = dialog_parents(screens, shared_set, tl)
    tokens = label_tokens(root)
    n_states = sum(len(s["states"]) for s in screens)
    pk_index = read_json(root / "clone" / "private" / "packets" / "index.json", {}) or {}
    n_trans = sum(1 for e in (pk_index.get("frames") or {}).values() if e.get("transient"))
    types = screen_types(screens, shared_set)
    tname = {s["id"]: f"T{k:02d}" for k, g in enumerate(types, 1) for s in g}
    out = []
    out.append(f"## {len(screens)} distinct screens in {len(types)} screen types ({n_states} states of them listed in "
               f"each type's file; {n_trans} blank or loading frames are no screen). A screen type is one page, tab or "
               "sub-tab. The recordings show it for one record or a few; the clone builds it once, as a template over "
               "the seed, routed with the record's id (`/patient/:id/orders`), so each tab and sub-tab works for "
               "every record. Seed every record the recordings open, each in the state its frames show (status, document list, "
               "filled fields), with names and IDs from the surrogate map and any document body written new: the same "
               "template showing a second record in another state is a second seeded record with its own screens.md "
               "line (no second route or component), and a click-through reaches it only if it is seeded. Every screen's image is its type's reference. A state is the same screen scrolled, "
               "with a row selected, or showing another record. A dialog, open menu or open drop-down list, or "
               "selected tab the recording holds on screen is a state to build, as an overlay on its page (never its own page "
               "or route), with its own screens.md line and a URL query that opens it so (a state with no URL is one no check and no one "
               "landing on the clone can open). Types are grouped by shared interface "
               "text: when the sheets show two types to be one page for different records, build them as one.")
    out.append("")
    stubs = bool(tasks) and all(t["difficulty"] == "stub" for t in tasks)
    if stubs:  # a stub is a recorded workflow to turn into a task, never a goal to copy
        out.append("## Tasks (one clone/tasks/<id>.json each; these stubs are the recorded workflows to turn into "
                   "tasks: write each goal in your own words from its transcript under Recorded steps, with the "
                   "surrogate names, IDs and dates)")
    else:
        out.append("## Tasks (one clone/tasks/<id>.json each; the goal exactly as written here: real names, IDs and "
                   "dates are already replaced by their surrogates)")
    for t in tasks:
        out.append(f"- {t['id']} [{t['difficulty']}] {t['goal']}")
    if stubs:
        out.append("No task files were given: these stubs are the recorded workflows. Per workflow recording: one "
                   "task through its final state change, end to end, with a check on every state change on the way "
                   "(a form submitted, a document downloaded or attached, a note or decision saved, a row "
                   "cleared); no shorter task for a part of a flow. Then as many distinct tasks as the recordings support (the write-tasks skill; same-template copies count once), each the whole recorded workflow with 15+ counted golden actions (the recorded clicks that reach and change state, no detours; no step waits) and, where the workflow makes one, a decision the agent must read from the record, so clicking through cannot pass. Every piece of work a workflow video records gets "
                   "an eval in its task; no screen or outcome the recordings never show gets one. The goal names the "
                   "record and the kind of work, never the decision, the options, a deciding value or text to copy; free "
                   "text the agent writes gets an llm_judge eval.")
    out.append("")
    out.append(f"## Config: viewport {cfg.get('viewport') or '1280x720'} · base_url {cfg.get('base_url', '?')} · "
               f"ports {cfg.get('ports') or cfg.get('port_range') or 'see request'}")
    out.append("")
    out.append("## Video timelines (start-end s: screen). A workflow video's sequence is its recorded path.")
    for video, spans in timelines(screens).items():
        out.append(f"- {video}: " + ", ".join(f"{a:.0f}-{b:.0f} {sid}" for a, b, sid in spans))
    out.append("")
    out.append(f"## Shared lines ({len(shared)}, on {max(3, n // 2)}+ screens: header, nav, chrome). Build them once.")
    out += [f"  {t}" for t in shared]
    out.append("")
    # per type: one line here, its detail (each screen's interface text, states, full-size frames) in its own file,
    # opened when that type is built (one large brief is re-read again and again and fills the context)
    tdir = root / "clone" / "private" / "brief"
    tiled = [s["id"] for s in screens if s.get("tile_frame") and
             (root / "clone" / "frames" / f"{s['tile_frame']}.jpg").is_file()]
    tile_paths = tiles(root, screens, write_tiles, cfg)
    tile_of = dict(zip(tiled, tile_paths))  # the same screens, in the same order, as tiles() writes them
    cells = [(f"{tname[s['id']]} {s['id']} · sizes from tiles/{tile_of[s['id']].name}",
              root / "clone" / "frames" / f"{s['tile_frame']}.jpg")
             for g in types for s in g if s["id"] in tiled]
    type_sheets = [root / "clone" / "private" / "sheets" / f"types_{k // SHEET_PER + 1:02d}.jpg"
                   for k in range(0, len(cells), SHEET_PER)]
    sheet_of = {c[0].split()[1]: type_sheets[k // SHEET_PER] for k, c in enumerate(cells)}
    # the index names WHAT TO LOOK AT (sheet, type file with its full-size frames), not the screens'
    # strings: a build given the text writes the app from it after a few images
    # the whole recordings first, on contact sheets: one key frame per type misses the
    # transitions, open menus and dialogs, and the text, look and reach they carry
    tl = timeline_sheets(root)
    out.append("## Screen types (workflow types first). Look before you write: open a type's file, Read its "
               "full-size frames, then build it from what the frames show; the file's interface text is for copying "
               "exact strings after looking")
    files: dict[str, str] = {}
    index: list[str] = []  # stdout's index of the type files (main)
    for g in types:
        t = tname[g[0]["id"]]
        kind = "workflow" if any(s["id"] in wf_ids for s in g) else "secondary"
        shs = sorted({sheet_of[s["id"]].name for s in g if s["id"] in sheet_of})
        out.append(f"- {t} · {kind} · {len(g)} screen(s) {', '.join(s['id'] for s in g)} · "
                   f"{', '.join(shs) or 'no frame'} · clone/private/brief/{t}.md" + (f" · dialog over {over[g[0]['id']]}"
                                                                                if g[0]["id"] in over else ""))
        body = [f"# {t}: one screen type ({kind}), {len(g)} recorded screen(s): {', '.join(s['id'] for s in g)}",
                "Build it once over the seed and route it with the record's id, so it opens for every record. Before "
                "writing or fixing it, Read the full-size frames below (each screen's tile and key frames, "
                "clone/frames/<video>/<frame>.jpg): the contact sheets are an overview and blur small text. Each "
                "screen below is a recorded instance: its interface text as recorded (labels, headings, buttons, "
                "tabs, columns, empty states; data values left out: the seed's come from the surrogates). Copy it "
                "verbatim; the frame shows where it goes, each state's key frame shows that state.", ""]
        for s in g:
            where = str(tile_paths[tiled.index(s["id"])]) if s["id"] in tiled else "no frame"
            dlg = f" · dialog over {over[s['id']]}" if s["id"] in over else ""
            body.append(f"### {s['id']} · {kind} · {t} · {where}{dlg} · key frames {', '.join(s['key_frames']) or 'none'}")
            body.append(" · ".join(x for x in s["ui"] if x not in shared_set))
            frame = root / "clone" / "frames" / f"{s.get('tile_frame')}.jpg" if s.get("tile_frame") else None
            if m := measured(root, s["id"], frame, tokens.get(s["id"])):
                body.append(m)
            if s["states"]:
                sts = sorted(s["states"], key=lambda st: -int(st.get("frames") or 0))
                body.append(f"States ({len(sts)}): " + " · ".join(f"{st['id']} ({_spans(st)}; {st.get('key_frame')})"
                                                                  for st in sts))  # every state, most frames first
        files[t] = "\n".join(body) + "\n"
        index.append(f"{t} · {len(g)} screen(s) · {sum(len(s['key_frames']) for s in g)} key frame(s) · "
                     f"{tdir / f'{t}.md'}")
    out.append("")
    imgs = step_images(root, trs, write_tiles)
    if write_tiles:
        write_steps(root, trs, imgs)
        for old in tdir.glob("T*.md") if tdir.is_dir() else []:
            old.unlink()
        tdir.mkdir(parents=True, exist_ok=True)
        for t, body in files.items():
            (tdir / f"{t}.md").write_text(body)
        for old in (root / "clone" / "private" / "sheets").glob("types_*.jpg"):
            old.unlink()
        for k, path in enumerate(type_sheets):
            sheet(path, cells[k * SHEET_PER:(k + 1) * SHEET_PER])
    out.append("## Recorded steps (t · screen · control · what changed; each workflow's here, each recording's also in "
               "clone/private/steps/<video>.md, with the contact sheet and cell of its frame). A workflow recording's "
               "steps are its golden path. Its outcomes to check are the state changes: each field filled (values "
               "are masked: their kind is given), each option chosen, each dialog submitted, each download its click "
               "records, and the final step (a status set, a row cleared from its worklist). Opening a screen is a "
               "step on the way, not an outcome.")
    for v, tr in trs.items():
        ev = tr["events"]
        if tr["kind"] == "workflow":
            out.append(f"### {v} · workflow · {len(ev)} steps" + (f", 0-{ev[-1]['t']:.0f} s" if ev else ""))
            out += [step_line(i + 1, e, image_ref(imgs.get((v, i)))) for i, e in enumerate(ev)]
        else:
            out.append(f"### {v} · tour · {len(ev)} steps" + (f", 0-{ev[-1]['t']:.0f} s" if ev else "") +
                       f": clone/private/steps/{v}.md")
    out.append("")
    ppl = people(root)
    out.append(f"## People for the seed ({len(ppl)}; use these names and values exactly, never a name from a frame)")
    out += [f"  {x}" for x in ppl]
    if ppl:
        out.append("A golden step names a person as the screen draws them, which may be another word order "
                   "or punctuation than the list above (\"Family, Given\" for \"Given Family\"): use the form a line "
                   "says the screens draw, and once the screen is committed copy the name from the live page (names.py "
                   "--route <page>), character for character.")
    out.append("Organisations (payers, suppliers, the practice): neutral names you invent (\"Lakeside Medical "
               "Supply\"). Never type a recorded value: the commit hook replaces the ones it finds, and may rewrite your file. Invented identifiers are "
               "fine; the gate flags only values the recordings show.")
    out.append("")
    order = [v for v, tr in trs.items() if tr["kind"] == "workflow"] + [v for v, tr in trs.items()
                                                                       if tr["kind"] != "workflow"]
    # the timeline sheets replace the 2x2 per-recording step sheets (same recordings, every frame kept in
    # time order, 4x3 at Read width) and come first; the type sheets follow
    sheets = [q for v in order + [v for v in tl if v not in order] for q in tl.get(v, [])] + type_sheets
    # first, before any text: the text lists what each screen holds, only the images show how it looks (a build
    # that reads few images before coding builds from the checklist text)
    out[2:2] = [f"## Images: read these first ({len(sheets)} sheets: first every recording in time order, 4x3, with all its screens, menus and dialogs; then every screen grouped by type, 2x2; the label above each cell names it). Read all of them in parallel Reads before writing any app code: only images show how a screen looks. The text lists below are for copying exact strings after looking, not a spec to write from. Then, before the first app write, Read the first full-size frame listed in each workflow type's file (small text and labels are only legible there); the rest when you write or fix that type."] \
        + [f"  {p}" for p in sheets] + \
        ["Full-size frames, for copying exact text: each screen's in its type's file; more frames of any screen or "
         "state: clone/frames/<video>/<frame>.jpg (the key frames listed per screen and state).", ""]
    text = "\n".join(out)
    est = (len(text) + sum(map(len, files.values()))) // 4 + sum(map(image_tokens, sheets))
    fits = len(screens) <= max_screens and est <= max_tokens
    meta = {"fits": fits, "screens": len(screens), "types": len(types), "states": n_states, "tasks": len(tasks),
            "sheets": len(sheets), "est_tokens": est, "shared_lines": len(shared), "index": index}
    head = (f"FITS {'yes' if fits else 'no'} · {len(screens)} distinct screens in {len(types)} types · "
            f"{len(tasks)} tasks\n"
            + ("Single-agent build: follow the work list (session card and each stop); scripts/stage.py <project> shows the current stage's how-to.\n" if fits else
               "Too big for one agent: use the build workflow.\n"))
    return head + "\n" + text, meta


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project")
    ap.add_argument("--max-tokens", type=int, default=90000)  # ~45 full-size images + text
    ap.add_argument("--max-screens", type=int, default=40)
    ap.add_argument("--json", action="store_true", help="print only the FITS facts as JSON")
    a = ap.parse_args(argv)
    root = Path(a.project).resolve()
    if not (root / "clone" / "private" / "packets").is_dir():
        print("brief: no clone/private/packets (run prep first)", file=sys.stderr)
        return 2
    text, meta = build(root, a.max_tokens, a.max_screens, write_tiles=not a.json)
    index = meta.pop("index")
    if a.json:
        print(json.dumps(meta))
        return 0
    out = root / "clone" / "private" / "brief.md"  # git-ignored: a long Bash output would be cut off, so Read it
    out.write_text(text + "\n")
    print(text.split("\n\n", 1)[0])
    now = text.split("## Images: read these first", 1)[-1].split("\n## ", 1)[0]
    sheets = [Path(x.strip()) for x in now.splitlines()[1:] if x.strip().endswith(".jpg")]
    if sheets:  # single tiles and step images mostly go unread; the contact sheets get read
        print(f"First Read these {len(sheets)} sheets (every recording in time order, then every screen by type; "
              "absolute paths), in parallel Read calls: the brief's text lists what each screen contains, but only "
              "the images show how it looks: " + " ".join(str(p) for p in sheets))
    # the type files hold every recorded string and state; stdout stays an index of them, not their content
    print(f"Type files ({len(index)}; type · screens · key frames · file):")
    print("\n".join(f"  {ln}" for ln in index))
    print(f"Then, before writing each type, Read its full-size frames (its file under clone/private/brief/); {out} "
          "holds the text lists, for copying exact strings after looking.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
