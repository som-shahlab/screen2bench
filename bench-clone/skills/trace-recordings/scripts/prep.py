"""Prep: recordings -> frames, de-duplicated, OCR'd and grouped into candidate screens; a personal-data draft and one
packet per screen. Scripted, no model calls, safe to run in the background (prep.sh runs it at low priority).

Usage (from the clone project, or name the dirs):
  python3 prep.py [--recordings DIR] [--clone DIR] [--jobs N] [--ocr auto|vision|tesseract] [--fill-every 2]
                  [--threshold auto|N] [--max-per-min 60] [--min-gap 0.5] [--force]

Steps:
  1. frames   extract_frames.extract() on every video in --recordings (default <project>/recordings): the same
              frames, settings, index.json and contact sheets as extract_frames.py; a video whose index.json is newer
              than it is reused (--force re-extracts). Then gap fill: a frame every --fill-every s where the screen
              drifted from the last kept frame without one big change (a slow scroll), entries marked "fill": true.
              Measured on one app: 6 of the draft's 10 misses were shown only in such stretches.
  2. dedupe   a frame near-identical to an earlier kept frame of the same size (any video; at quarter size at most
              DUP_FRAC of pixels differ by > DUP_LEVEL grey levels: a cursor move, a revisit) is a duplicate of it.
              Only kept frames are OCR'd; a duplicate inherits its original's text and screen.
  3. OCR      ONE engine, by default the checks' own (check_ui_text.ocr_backend: Apple Vision on macOS, else
              tesseract via frame_evidence.tesseract_boxes), --jobs processes. Boxes are cached per video in
              clone/frames/<stem>/ocr_words.json, and ocr.json (the check_ui_text/carry_over text cache) gets exactly
              the text those checks would write; --ocr naming another engine leaves ocr.json alone. On one app's
              recordings both engines found the same hand-list values on the same 125 frames (147 each); Vision was
              over 10x faster at background priority, hence the default.
  4. PD draft clone/private/pd_draft.txt: candidate personal-data terms in deid_scan's terms-file format, by category,
              most frequent first: names after a field label, names in person context, unlabelled "LAST, First"
              cells and "Dr. Last" (carry_over's harvesters plus those two rules), organisation names, and every
              identifier-shaped value carry_over extracts (IDs, dates, phones, emails, SSNs, ZIPs, addresses; the
              fictional 555-01XX range too; short zero-padded counters excepted); each name also as its surname alone.
              The coordinator confirms it into the personal-data file; it is never the guarantee (the deid hooks and
              privacy gates are). clone/private/pd_draft.json says where each term was seen.
              With clone/config.json present, surrogates.py map runs over the draft's names, IDs, phones, emails,
              addresses, ZIPs, organisations and dates (one record, one shift) ->
              clone/private/surrogates-pd_draft_surrogates.json.
  5. screens  a blank or loading frame (under 3 interface words, or a "Loading..." line and at most 8) belongs to no
              screen and never splits a visit. Consecutive frames of one video form a visit; a new visit starts when
              the interface words (OCR words of 3+ letters, personal-data terms, digits and months removed) overlap
              the previous frame's by less than SEG_J (or by less than SEG_J_VISUAL across a large repaint). A visit
              joins the first page whose words overlap its own by MERGE_J or more. A page of 4+ frames then splits by
              its body: the words on 60%+ of its frames are its shell (header, sidebar, tab strip), and a visit
              splits where the rest changes (a tab or section opened), so each chart tab is its own screen. Pages
              that are states of one page (scrolled, a row selected, a dialog over it, the same tab of another
              record) fold into one screen with states. Ids s001, s002, ... and states s001.1, ... in order of
              first appearance (videos by name): the same inputs give the same ids.
  6. packets  clone/private/packets/<id>/packet.json + checklist.txt: 1-3 key frames of its main state (the most typical
              frame, the one with the most text of its own (an open dialog or menu), the one with the most text) plus
              one per other state, "states" (id, frames, seen_in, key_frame), the on-screen text
              checklist in reading order with boxes (every personal-data term, name token and identifier-shaped value
              replaced through clone/private/surrogates-*.json when a map knows it, a coordinator's map before the
              draft's, else <PD>), dominant colours and rough layout bands. Frames stay where they are; packets name
              their paths. clone/private/packets/index.json lists every frame's duplicate and screen.
Everything written is never-ship (clone/frames/, clone/private/). Output: one line, counts only, never a value:
  PREP: <frames> frames, <kept> kept, <screens> screens, <terms> PD terms, <s>s -> clone/private/packets/
ERROR (exit 2): no clone/ dir, no videos, ffmpeg/pillow/numpy or an OCR engine missing, or a video that does not decode.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
for _p in (HERE, SKILLS / "verify-benchmark" / "scripts", SKILLS / "build-environment" / "scripts"):
    sys.path.insert(0, str(_p))

VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi"}
DUP_LEVEL, DUP_FRAC = 30, 0.0006  # quarter-size pixels differing by > 30 grey levels, share of the frame
SEG_J, SEG_J_VISUAL, VISUAL_JUMP = 0.5, 0.7, 20.0  # visit split: word overlap, and overlap across a repaint
MERGE_J = 0.6  # a visit joins a screen at this word overlap
OCR_VERSION = 1
SAVE_EVERY = 25
MONTHS = {"jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec", "january",
          "february", "march", "april", "june", "july", "august", "september", "october", "november", "december"}
PD = "<PD>"


class PrepError(Exception):
    pass


def die(msg: str) -> None:
    print(f"RESULT: ERROR — {msg}")
    sys.exit(2)


# ---------------------------------------------------------------- 1. frames
def frames_for(root: Path, video: Path, a) -> list[dict]:
    import extract_frames
    idx = root / "clone" / "frames" / video.stem / "index.json"
    if idx.exists() and not a.force and idx.stat().st_mtime >= video.stat().st_mtime:
        index = json.loads(idx.read_text())
    else:
        try:
            index, _ = extract_frames.extract(root, video, a.threshold, a.min_gap, a.max_per_min)
        except extract_frames.FramesError as e:
            raise PrepError(str(e))
    return index if a.fill_every <= 0 or any(e.get("fill") for e in index) else fill_gaps(idx.parent, video, index,
                                                                                            a.fill_every)


def fill_gaps(out: Path, video: Path, index: list[dict], every: float) -> list[dict]:
    """Adds a frame every `every` s wherever the screen drifted from the last kept frame without one big change (a
    slow scroll, a list paging in): scene-change extraction misses those, and a value they show is in no frame.
    Measured on one app: 6 of 10 draft misses were shown only in such a stretch. Added entries carry "fill": true."""
    import tempfile

    import numpy as np
    tmp = Path(tempfile.mkdtemp(prefix="prep-fill-"))
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(video), "-an", "-vf", f"fps=1/{every}",
                            "-q:v", "3", str(tmp / "u_%05d.jpg")], capture_output=True, text=True)
        if r.returncode != 0:
            raise PrepError(f"ffmpeg failed on {video}: {r.stderr.strip()[-300:]}")
        times = [e["t"] for e in index]
        cache: dict[str, object] = {}

        def q(path: Path):
            if str(path) not in cache:
                cache[str(path)] = thumbs(path)[0]
            return cache[str(path)]
        added = []
        for k, f in enumerate(sorted(tmp.glob("u_*.jpg"))):
            t = round(k * every, 3)
            if any(abs(t - x) < every / 2 for x in times):
                continue
            prev = max((e for e in index + added if e["t"] < t), key=lambda e: e["t"], default=None)
            g = q(f)
            if prev is not None:
                pg = q(out / f"{prev['frame']}.jpg")
                if pg.shape == g.shape and int((np.abs(pg - g) > DUP_LEVEL).sum()) <= max(24, DUP_FRAC * g.size):
                    continue
            fid = f"{video.stem}_t{int(round(t * 10)):05d}"
            if (out / f"{fid}.jpg").exists():
                continue
            shutil.move(str(f), str(out / f"{fid}.jpg"))
            cache[str(out / f"{fid}.jpg")] = g
            added.append({"frame": fid, "t": t, "fill": True})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    index = sorted(index + added, key=lambda e: e["t"])
    (out / "index.json").write_text(json.dumps(index, indent=1) + "\n")
    if added:  # the timeline sheets the builder reads first must include the gap-fill frames (values the
        import extract_frames  # first pass missed can sit in those stretches)
        extract_frames.contact_sheets(out, index)
    return index


# ---------------------------------------------------------------- 2. dedupe
def thumbs(path: Path):
    """(quarter-size grey int16 array, 16x9 block means float32)."""
    import numpy as np
    from PIL import Image
    im = Image.open(path).convert("L")
    q = np.asarray(im.resize((max(1, im.width // 4), max(1, im.height // 4)), Image.BILINEAR), dtype=np.int16)
    b = np.asarray(im.resize((16, 9), Image.BOX), dtype=np.float32).ravel()
    return q, b


def dedupe(frames: list[dict], jobs: int) -> dict[str, str]:
    """{frame id: id of the earlier kept frame it duplicates}; frames are in video-then-time order."""
    import numpy as np
    with ThreadPoolExecutor(jobs) as ex:
        th = list(ex.map(lambda f: thumbs(f["path"]), frames))
    dup: dict[str, str] = {}
    kept: list[int] = []
    for i, f in enumerate(frames):
        q, b = th[i]
        f["thumb"] = q
        cands = [k for k in kept if th[k][0].shape == q.shape]
        if cands:
            dist = np.abs(np.stack([th[k][1] for k in cands]) - b).max(axis=1)
            limit = max(24, DUP_FRAC * q.size)
            for j in np.argsort(dist)[:5]:
                if dist[j] > 6:
                    break
                k = cands[int(j)]
                if int((np.abs(th[k][0] - q) > DUP_LEVEL).sum()) <= limit:
                    dup[f["id"]] = frames[k]["id"]
                    break
        if f["id"] not in dup:
            kept.append(i)
    return dup


# ---------------------------------------------------------------- 3. OCR
def checks_engine() -> str | None:
    """The engine check_ui_text/carry_over cache ocr.json with (Apple Vision, else tesseract)."""
    try:
        from check_ui_text import ocr_backend
        return ocr_backend()
    except Exception:  # noqa: BLE001
        return "tesseract" if shutil.which("tesseract") else None


def _ocr_one(path: str, engine: str) -> list:
    from frame_evidence import ocr_boxes, tesseract_boxes
    read = tesseract_boxes if engine == "tesseract" else ocr_boxes
    return [[w, *(round(v) for v in box)] for w, box in read(Path(path))]


def _save(caches: dict) -> None:
    for d, c in caches.items():
        tmp = d / "ocr_words.json.tmp"
        tmp.write_text(json.dumps(c, separators=(",", ":")))
        tmp.replace(d / "ocr_words.json")


def ocr_frames(frames: list[dict], dup: dict[str, str], jobs: int, engine: str) -> dict[str, list]:
    """{kept frame id: [[text, x0, y0, x1, y1], ...]} (tesseract: words; Vision: lines), cached per video in
    ocr_words.json. When engine is the checks' own engine, their text cache ocr.json gets the same text they would
    write (one engine for every ocr.json); with another engine ocr.json is left alone."""
    from frame_evidence import rows_text
    fill_text_cache = engine == checks_engine()
    by_dir: dict[Path, list[dict]] = {}
    for f in frames:
        if f["id"] not in dup:
            by_dir.setdefault(f["path"].parent, []).append(f)
    caches, todo = {}, []
    for d, fs in by_dir.items():
        p = d / "ocr_words.json"
        c = json.loads(p.read_text()) if p.exists() else {}
        if c.get("version") != OCR_VERSION or c.get("engine") != engine:
            c = {"version": OCR_VERSION, "engine": engine, "frames": {}}
        caches[d] = c
        todo += [f for f in fs if f["name"] not in c["frames"]]
    # one process per job: tesseract_boxes' PIL filters hold the GIL, so threads would run one frame at a time.
    # The cache is saved every SAVE_EVERY frames, so a killed run keeps what it read.
    done = 0
    with ProcessPoolExecutor(jobs) as ex:
        futs = [ex.submit(_ocr_one, str(f["path"]), engine) for f in todo]
        for f, fut in zip(todo, futs):
            caches[f["path"].parent]["frames"][f["name"]] = fut.result()
            done += 1
            if done % SAVE_EVERY == 0:
                _save(caches)
    _save(caches)
    out = {}
    for d, c in caches.items():
        if fill_text_cache:  # check_ui_text.ocr: tesseract rows rebuilt, Vision lines in result order
            tp = d / "ocr.json"
            tc = json.loads(tp.read_text()) if tp.exists() else {}
            new = {n: rows_text([(w[0], tuple(w[1:])) for w in ws]) if engine == "tesseract"
                   else "\n".join(w[0] for w in ws) for n, ws in c["frames"].items() if n not in tc}
            if new:
                tp.write_text(json.dumps({**tc, **new}, indent=0))
        for f in by_dir[d]:
            out[f["id"]] = c["frames"].get(f["name"], [])
    return out


def lines_of(words: list) -> list[tuple[str, list[int]]]:
    """OCR words as reading-order text segments with boxes: rows by vertical centre, split at wide gaps."""
    rows: list[list] = []
    for w in sorted(words, key=lambda w: (w[2] + w[4]) / 2):
        cy, h = (w[2] + w[4]) / 2, max(1, w[4] - w[2])
        if rows and abs(cy - rows[-1][0]) <= max(h, rows[-1][1]) / 2:
            rows[-1][2].append(w)
        else:
            rows.append([cy, h, [w]])
    out = []
    for _, h, ws in rows:
        ws.sort(key=lambda w: w[1])
        seg = [ws[0]]
        for w in ws[1:]:
            if w[1] - seg[-1][3] > 1.5 * h:
                out.append(seg)
                seg = []
            seg.append(w)
        out.append(seg)
    return [(" ".join(w[0] for w in s), [min(w[1] for w in s), min(w[2] for w in s), max(w[3] for w in s),
                                         max(w[4] for w in s)]) for s in out]


# ---------------------------------------------------------------- 4. personal-data draft
CELL_LF = re.compile(r"(?<![A-Za-z])([A-Z][A-Za-z'\-]+),[ \t]*([A-Z][A-Za-z'\-]+)(?:[ \t]+([A-Z])\.?)?(?![A-Za-z])")
DR = re.compile(r"(?<![A-Za-z])Dr\.?[ \t]+([A-Z][A-Za-z'\-]+)(?:[ \t]+([A-Z][A-Za-z'\-]+))?(?![A-Za-z])")
CATS = ["names after a field label", "names in person context", "unlabelled Last, First cells and Dr. names",
        "organisations", "ids", "dates", "phones and faxes", "emails", "ssn", "addresses", "zips", "vendors and products"]
KIND_CAT = {"id": "ids", "date": "dates", "phone": "phones and faxes", "email": "emails", "ssn": "ssn",
            "address": "addresses", "zip": "zips", "zip5": "zips"}


def _title(ws) -> str:
    return " ".join(w.capitalize() for w in ws)


# Payers and providers an EHR shows as bare table cells (a Payer column, a Provider column) or after a label the person
# harvesters do not know ("Insurance: X", "Coverage: X", "Provider: First Last"): without this, shown payers are
# missed and a file written from the recording can ship them
ORG_HEAD = {"payer", "payor", "insurance", "primary insurance", "secondary insurance", "insurer", "carrier", "plan",
            "health plan", "plan name", "coverage", "payer name", "insurance name", "insurance plan"}
PERSON_HEAD = {"provider", "physician", "attending", "attending physician", "referring", "referring provider",
               "referring physician", "ordering", "ordering provider", "ordering physician", "rendering provider",
               "pcp", "surgeon", "clinician", "doctor", "prescriber", "servicing provider"}
TOKEN_RX = re.compile(r"[a-z0-9]+")
# a one-word organisation (a payer or vendor named by one word, often an everyday one) under one of these column heads
# is drafted as "organisation_word": never an active term (an everyday word would scrub the interface), matched by the
# stop hook only in seed and data files, case as recorded (build_hold.orgword_hits)
ORGWORD_HEAD = {"vendor", "vendor name", "supplier", "supplier name", "manufacturer", "facility",
                "facility name"}
ORGWORD_CAT = "organisation_word"
ORGWORD_SKIP = {"active", "inactive", "pending", "none", "unknown", "self", "other", "primary", "secondary", "tertiary",
                "approved", "denied", "yes", "no", "commercial", "private", "government", "cash", "all", "total",
                "selfpay", "medicare", "medicaid", "tricare", "champva", "hmo", "ppo", "epo", "pos", "open", "closed"}
PAYER_WORDS = {"health", "healthcare", "insurance", "plan", "plans", "care", "medicare", "medicaid", "shield", "cross",
               "mutual", "alliance", "assurance", "benefit", "benefits", "life", "casualty", "indemnity", "hmo", "ppo"}
# a plan category, not a payer: a programme word with nothing but regulatory category words ("Medicare Advantage",
# "Gold PPO", "Medicare Part D"). Both lists are closed and hold no product word (plus, choice, select, preferred, ...),
# which carriers brand: any other word ("Golden", "Plus", a coined or census word) keeps the term mapped
PLAN_PROGRAM = {"medicare", "medicaid", "tricare", "champva", "hmo", "ppo", "epo", "pos"}
PLAN_TIERS = {"bronze", "silver", "gold", "platinum", "catastrophic", "advantage", "supplement", "supplemental",
              "part", "original", "traditional", "dual"}
PLAN_PARTS = {"a", "b", "c", "d"}  # a category word only right after "part" ("Part D")


def plan_category(toks: list[str]) -> bool:
    """Lower-case words of an organisation term that only name a kind of plan: a PLAN_PROGRAM word, and every other
    word one of PLAN_TIERS (or a PLAN_PARTS letter right after "part"). Fail closed: one word outside the lists keeps
    the term mapped."""
    return bool(set(toks) & PLAN_PROGRAM) and any(t in PLAN_TIERS for t in toks) and \
        all(t in PLAN_PROGRAM or t in PLAN_TIERS or (t in PLAN_PARTS and i and toks[i - 1] == "part")
            for i, t in enumerate(toks))


PAYER_SUFFIX = {"health", "healthcare", "plan", "plans", "alliance", "partners", "insurance", "mutual", "assurance",
                "medicare", "medicaid", "shield", "cross", "network", "hmo", "ppo", "benefits", "care"}
_HEAD_ALT = "|".join(sorted((re.escape(h).replace(r"\ ", r"\s+") for h in ORG_HEAD | PERSON_HEAD), key=len, reverse=True))
LABELLED = re.compile(rf"(?i:(?<![A-Za-z])(?P<head>{_HEAD_ALT}|(?:added|entered|reviewed|signed)\s+by|by))[ \t]*:[ \t]*"
                      r"(?:Dr\.?[ \t]+)?(?P<val>[A-Z][A-Za-z'&.\-]*(?:[ \t]+(?:[A-Z&][A-Za-z'&.\-]*|of|and)){0,4})")


def _cell_value(text: str) -> list[str] | None:
    """The words of a table cell that can be a payer or a person: letters only, 1-5 words, starting with a capital."""
    ws = text.replace(",", " ").split()
    if not 1 <= len(ws) <= 5 or not ws[0][:1].isupper() or any(any(c.isdigit() for c in w) for w in ws):
        return None
    return ws


def labelled_and_column_terms(texts: dict[str, str], words: dict[str, list] | None) -> list[tuple[str, str, str]]:
    """(kind "org"|"person", value, frame id) for values after a payer/provider label and for cells under a payer or
    provider column header (a cell whose left edge or span lines up with the header, within 15 rows below it)."""
    out = []
    for fid, text in texts.items():
        for m in LABELLED.finditer(text):
            head = re.sub(r"\s+", " ", m.group("head").lower())
            out.append(("org" if head in ORG_HEAD else "person", m.group("val"), fid))
    for fid, ws in (words or {}).items():
        segs = lines_of(ws) if ws else []
        for text, (x0, y0, x1, y1) in segs:
            head = re.sub(r"[^a-z ]", "", text.lower()).strip()
            # "plan" and "coverage" head care-plan and benefit sections too: they count after a label, never as a column
            kind = ("org" if head in ORG_HEAD - {"plan", "coverage"} else "person" if head in PERSON_HEAD else
                    "orgword" if head in ORGWORD_HEAD else None)
            if kind is None:
                continue
            h, cx = max(8, y1 - y0), (x0 + x1) / 2
            for t2, (a0, b0, a1, b1) in segs:
                if b0 <= y1 or b0 > y1 + 15 * 2.2 * h:
                    continue
                if abs(a0 - x0) <= 1.5 * h or a0 <= cx <= a1:
                    v = None if ":" in t2 else _cell_value(t2)
                    if not v or re.sub(r"[^a-z ]", "", t2.lower()).strip() in ORG_HEAD | PERSON_HEAD | ORGWORD_HEAD:
                        continue
                    # a one-word cell beside a payer column is as often a department or status as a payer: drafted
                    # as an organisation word (data files only), never an organisation
                    if kind != "person" and len(v) == 1:
                        out.append(("orgword", v[0], fid))
                    elif kind in ("org", "person"):
                        out.append((kind, " ".join(v), fid))
        # a payer picker or plan list: 3+ left-aligned cells, each a name ending in a payer word ("... Health Alliance",
        # "... Care Plan"), with no header above them (a payer form can list its payers this way)
        cells = [(" ".join(v), b) for t, b in segs if ":" not in t and (v := _cell_value(t)) and len(v) >= 2
                 and v[-1].lower().strip(".,") in PAYER_SUFFIX]
        for t, b in cells:
            if sum(1 for _, b2 in cells if abs(b2[0] - b[0]) <= 1.5 * max(8, b[3] - b[1])) >= 3:
                out.append(("org", t, fid))
    return out


def pd_terms(texts: dict[str, str], words: dict[str, list] | None = None) -> dict[str, dict]:
    """{term: {"cat", "frames": [ids]}} from every kept frame's OCR text (and its word boxes, for table columns)."""
    import carry_over as co
    found: dict[str, dict] = {}
    seen_line: dict[str, list] = {}

    def add(term: str, cat: str, fid: str) -> None:
        term = term.strip()
        # a lone everyday or label word as a name or organisation, or a 3-letter fragment that is not an ID, matches
        # ordinary text: it blocked commits and the models deleted terms to get past it; a multi-word term
        # holding the word stays, and a vendor's everyday-word product name stays
        # a person harvester's term is dropped only when it is an interface label: a short or everyday-word surname
        # (Lee, Ng, Price) a record names is a person and stays listed
        if co.label_term(term) if cat in CATS[:3] else co.weak_term(term, everyday_ok=cat not in CATS[:4]):
            return
        e = found.setdefault(term.lower(), {"term": term, "cat": cat, "frames": []})
        if not e["frames"] or e["frames"][-1] != fid:
            e["frames"].append(fid)

    def person(last: str, given: list[str], cat: str, fid: str) -> None:
        if given:
            add(_title([given[0], last]), cat, fid)
        add(_title([last]), cat, fid)
    from deid_scan import NICKNAMES, known
    try:
        from surrogates import FIRST, LAST
    except Exception:  # noqa: BLE001 - a broken sibling must not stop the draft; the nickname list still counts
        FIRST, LAST = [], []
    names = {w.lower() for w in FIRST + LAST} | set(NICKNAMES) | {n for v in NICKNAMES.values() for n in v}

    def name_like(toks: list[str], text: str) -> bool:
        """A harvested person needs one word that is a listed first name or surname, or no dictionary word ("Same
        As PCP" and "System Interface" after a Provider label are not people). A 2-4 letter word the text shows in
        capitals is an acronym and counts for neither, unless every word of the name is in capitals (a banner)."""
        caps = {t for t in toks if 2 <= len(t) <= 4 and re.search(rf"(?<![A-Za-z]){t.upper()}(?![A-Za-z])", text)}
        if len(caps) == len(toks):
            caps = set()
        return any(t not in caps and (t in names or not known(t)) for t in toks)
    for fid, text in texts.items():
        for last, given, _ in co.harvest_names(text):
            if name_like([*given, last], text):
                person(last, given, CATS[0], fid)
        for last, given, _ in co.harvest_context_names(text):
            if name_like([*given, last], text):
                person(last, given, CATS[1], fid)
        for m in CELL_LF.finditer(text):
            last, first = m.group(1).lower(), m.group(2).lower()
            if co._distinct(last) and co._distinct(first) and not {last, first} <= co._COMMON \
                    and last not in co._CRED and first not in co._CRED:
                person(last, [first], CATS[2], fid)
        for m in DR.finditer(text):
            ws = [w.lower() for w in m.groups() if w]
            if all(co._distinct(w) for w in ws):
                person(ws[-1], ws[:-1], CATS[2], fid)
        for org in co.harvest_orgs(text):
            add(_title(org), CATS[3], fid)
        for line in text.splitlines():
            if line not in seen_line:
                # fictional 555-01XX phones and digit runs stay in: a recording's values are listed as shown,
                # and the hand lists (seed values) hold them; only a short zero-padded counter is left out
                seen_line[line] = [(KIND_CAT.get(k, "ids"), line[a:b]) for k, key, a, b in co.spans(line)
                                   if not (co.trivial(key) and len(key) < 9)]
            for cat, val in seen_line[line]:
                add(val, cat, fid)
    orgwords: dict[str, list] = {}   # one-word organisation cells, added last: any other harvester's class wins
    for kind, val, fid in labelled_and_column_terms(texts, words):
        toks = [t for t in TOKEN_RX.findall(val.lower()) if t not in ("of", "and")]
        if kind == "orgword":
            w = val.strip(".,'&-")
            if len(w) >= 3 and w.isalpha() and w.lower() not in ORGWORD_SKIP:
                orgwords.setdefault(w, []).append(fid)
            continue
        if kind == "org":
            # a status, department or placeholder cell next to the column ("Pending", "Ophthalmology - Retina") is
            # all ordinary words: listing it would scrub the interface, so it counts only with a payer word in it
            if any(not c.isalnum() and c not in " '&.-" for c in val):
                continue
            if any(not known(t) for t in toks) or (len(toks) >= 2 and set(toks) & PAYER_WORDS):
                add(val, CATS[3], fid)
        elif 2 <= len(toks) <= 3 and co._distinct(toks[-1]) and not set(toks) & co._CRED \
                and name_like(toks, texts[fid]):  # "Medication Name" under a Provider heading
            person(toks[-1], toks[:-1], CATS[0], fid)
    person_words = names | {w for e in found.values() if e["cat"] in CATS[:3] for w in e["term"].lower().split()}
    for t, fs in vendor_terms(texts, words, person_words).items():
        for fid in fs:
            add(t, CATS[-1], fid)
        # the software's name, though an organisation or id harvester listed it under another class; never a name a
        # person harvester listed ("App - First Last - TRAINING" in a title bar): mapped as an organisation, its
        # first name left the masker's name tokens. Names win.
        if t.lower() in found and found[t.lower()]["cat"] not in CATS[:3]:
            found[t.lower()]["cat"] = CATS[-1]
    for w, fs in orgwords.items():
        if w.lower() not in found:
            found[w.lower()] = {"term": w, "cat": ORGWORD_CAT, "frames": list(dict.fromkeys(fs)), "review": True}
    return drop_interface_names(found, texts, words)


# The software's own name: a window title's segments ("<dept> • <Product> • TRAINING UNIT", in a frame's first lines)
# and "Powered by X" / "© 2024 X" / "X™". A product name from the title bar can be an everyday word, so no name
# or organisation harvester lists it
TITLE_SEP = re.compile(r"\s+[•·|–—»-]\s+|\s*[•·»]\s*")
BRAND = re.compile(r"(?:(?i:powered[ \t]+by)[ \t]+|(?:©|\((?i:c)\)|(?i:copyright))[ \t]*\d{4}(?:[ \t]*[-–][ \t]*\d{4})?[ \t]+)"
                   r"(?P<a>[A-Z][A-Za-z&'.\-]*(?:[ \t]+[A-Z][A-Za-z&'.\-]*){0,2})|"
                   r"(?P<b>[A-Z][A-Za-z&'.\-]*(?:[ \t]+[A-Z][A-Za-z&'.\-]*){0,2})[ \t]*™")  # OCR reads icons as © or ®
TITLE_LINES, TITLE_FRAMES = 3, 3
TAB_SEGS = 5  # a line split into this many segments is a tab strip, not a window title: there a vendor needs a
# word no dictionary has; a 3-4 segment title keeps an everyday-word product name (App - Patient - TRAINING)


def vendor_terms(texts: dict[str, str], words: dict[str, list] | None = None,
                 names: frozenset | set = frozenset()) -> dict[str, list[str]]:
    """{name: [frame ids]} for the software's own names: a segment of a window-title line (one of a frame's first
    TITLE_LINES lines with 2+ separators) seen on TITLE_FRAMES+ frames, 1-3 capitalised words of letters, not all
    capitals (TRAINING UNIT, PROD) and not interface words, on a tab-strip line (TAB_SEGS+ segments) with a word no
    dictionary has (a tab strip's labels
    listed as vendors turned every such tab label into an organisation surrogate); and
    every brand after Powered by or a copyright sign and year, or before a trademark sign (a bare © or ® is often an
    icon OCR misread), everyday words or not. With word boxes, a coined capitals-then-lower word in the top band (S7
    below); `names` are person-name words, never made vendors there."""
    import carry_over as co
    from deid_scan import known
    seen: dict[str, list[str]] = {}
    for fid, text in texts.items():
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        for ln in lines[:TITLE_LINES]:
            segs = [x.strip() for x in TITLE_SEP.split(ln)]
            if len(segs) < 3:
                continue
            for sg in segs:
                ws = sg.split()
                if 1 <= len(ws) <= 3 and all(re.fullmatch(r"[A-Z][A-Za-z&'\-]{2,}", w) for w in ws) \
                        and not sg.isupper() and not all(w.lower() in co._GENERIC for w in ws) \
                        and (len(segs) < TAB_SEGS or not all(known(w) for w in re.findall(r"[A-Za-z]+", sg))):
                    seen.setdefault(sg, []).append(fid)
    out = {t: fs for t, fs in seen.items() if len(set(fs)) >= TITLE_FRAMES}
    for fid, text in texts.items():
        for m in BRAND.finditer(text):
            t = (m.group("a") or m.group("b")).strip(" .")
            if t and not all(w.lower() in co._GENERIC for w in t.split()):
                out.setdefault(t, []).append(fid)
    # a brand mark in the chrome: a camelCase or all-capitals (5+ letters) word no dictionary has, on a frame's
    # first line on TITLE_FRAMES+ frames or on CHROME_FRAC of one recording's frames (a window header, a
    # persistent label). Everyday compounds
    # (Dashboard, Workqueue), drug names and 4-letter codes are neither shape, so they keep their recorded text.
    first, per_rec, n_rec = {}, {}, {}
    for fid, text in texts.items():
        rec = fid.split("/")[0]
        n_rec[rec] = n_rec.get(rec, 0) + 1
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        for n, ln in enumerate(lines):
            for w in set(CHROME_WORD.findall(ln)):
                if known(w.lower()) or w.lower() in co._GENERIC or w.lower() in CODE_WORDS or \
                        not (re.search(r"[a-z][A-Z]", w) or (w.isupper() and len(w) >= 5)):
                    continue
                if n == 0:
                    first.setdefault(w, set()).add(fid)
                per_rec.setdefault(w, {}).setdefault(rec, set()).add(fid)
    for w, recs in per_rec.items():
        if len(first.get(w, ())) >= TITLE_FRAMES or any(len(fs) >= max(TITLE_FRAMES, CHROME_FRAC * n_rec[r])
                                                        for r, fs in recs.items()):
            out.setdefault(w, []).extend(sorted(set().union(*recs.values())))
    # a product name in the window or tab bar: a word no dictionary has written as a capitals run then
    # lower case (ABCdef), in an OCR box whose top edge is in the frame's top TOP_BAND, on TITLE_FRAMES+ frames
    # (seen on a few screens near the top edge): it is neither camelCase (no lower-to-upper
    # step) nor all capitals, on no 3+ segment title and not the first text line (a tab strip's later segments follow
    # its first), so no rule above saw it. A plain Capitalised coined word there is not enough: on the same frames it
    # would draft interface words every build shows. The recording's lowest box edge stands in for the frame height;
    # a person-name word (a listed name, a harvested person's) stays a name.
    height: dict[str, float] = {}
    for fid, ws in (words or {}).items():
        rec = fid.split("/")[0]
        height[rec] = max([height.get(rec, 0), *(w[4] for w in ws)])
    top: dict[str, set] = {}
    skip = set(co._GENERIC) | CODE_WORDS | {n.lower() for n in names}
    for fid, ws in (words or {}).items():
        band = TOP_BAND * height[fid.split("/")[0]]
        for w in {w for r in ws if r[2] < band for w in CHROME_WORD.findall(r[0])}:
            if TOP_WORD.fullmatch(w) and not known(w) and w.lower() not in skip:
                top.setdefault(w, set()).add(fid)
    for w, fs in top.items():
        if len(fs) >= TITLE_FRAMES:
            out.setdefault(w, []).extend(sorted(fs))
    return out


CHROME_WORD = re.compile(r"(?<![A-Za-z])[A-Z][A-Za-z]{3,}(?![A-Za-z])")
CHROME_FRAC = 0.4
TOP_BAND = 0.03  # the window and tab bar: OCR boxes starting in this top fraction of the frame
TOP_WORD = re.compile(r"[A-Z]{2,}[a-z]+")  # a brand mark's capitals run then lower case
# claim and coding vocabulary written in capitals that no dictionary has: never a brand
CODE_WORDS = {"hcpcs", "dmepos", "ncpdp", "snomed", "loinc", "rxnorm", "hipaa", "tricare", "champva", "icd10", "medigap"}


LABEL = re.compile(r"((?:[A-Za-z][A-Za-z'&/-]*[ \t]+){0,2}[A-Za-z][A-Za-z'&/-]*)[ \t]*#?[ \t]*:")


def chrome_terms(terms: list[str], texts: dict[str, str], words: dict[str, list] | None) -> set[str]:
    """The lower-case terms the recordings show as interface chrome, not as a value in a record: a field label (the
    term right before a ':' on any frame), or a whole text segment at the same place (within CHROME_PX) on frames of
    2+ recordings (a tab, button, column header or menu option stays where it is while the records change)."""
    out = set()
    blob = "\n".join(texts.values())
    at: dict[str, list[tuple[str, list[int]]]] = {}
    for fid, ws in (words or {}).items():
        for text, box in lines_of(ws):
            at.setdefault(" ".join(text.lower().split()), []).append((fid.split("/")[0], box))
    for t in terms:
        k = " ".join(t.lower().split())
        if re.search(rf"(?<![A-Za-z]){re.escape(t)}[ \t]*#?[ \t]*:", blob, re.I):
            out.add(k)
            continue
        seen = at.get(k, [])
        if any(va != vb and abs(a[0] - b[0]) <= CHROME_PX and abs(a[1] - b[1]) <= CHROME_PX
               for i, (va, a) in enumerate(seen) for vb, b in seen[i + 1:]):
            out.add(k)
    return out


CHROME_PX = 12


def drop_interface_names(found: dict[str, dict], texts: dict[str, str],
                         words: dict[str, list] | None = None) -> dict[str, dict]:
    """Mark name candidates that look like interface words for review instead of listing them as active terms (the
    one draft blocked 16 of an app's 198 interface strings with label words taken for names, such as a column
    heading). A candidate is marked when every word of it is a field-label word: it sits in the 1-3 words
    before a ':' on 2+ frames, or is one of carry_over's generic interface words. A one-word candidate that is also a
    word of a kept multi-word name (a surname) is never marked. Marked terms are written as commented review lines,
    never dropped silently: the coordinator re-activates any that is a real name.
    An organisation the recordings show as a field label, or as fixed interface text with no organisation-type word
    (chrome_terms), is marked too and left out of the surrogate map: mapped, the commit scrub rewrote that recorded
    label at every commit; so is a plan category (plan_category: "Medicare Advantage", "Gold PPO"), though it has a
    payer word. A vendor or product name (its own category) is still mapped."""
    import carry_over as co
    seen: dict[str, set] = {}
    for fid, text in texts.items():
        for m in LABEL.finditer(text):
            for w in m.group(1).lower().split():
                seen.setdefault(w, set()).add(fid)
    label = {w for w, fs in seen.items() if len(fs) >= 2} | set(co._GENERIC)
    names = set(CATS[:3])
    in_full = {w for e in found.values() if e["cat"] in names and len(e["term"].split()) > 1
               and not all(t in label for t in e["term"].lower().split()) for w in e["term"].lower().split()}
    org_type = co.ORG_WORDS | PAYER_WORDS
    for e in found.values():
        toks = e["term"].lower().split()
        if e["cat"] in names and toks and all(t in label for t in toks) and not (len(toks) == 1 and toks[0] in in_full):
            e["review"] = True
        # interface labels stacked under a "Payer" heading (short field labels on most frames) would be drafted as
        # payer organisations, mapped, and renamed in the app at every commit, and the build would spend its calls
        # restoring them. An organisation every word of which is a field label is reviewed, not
        # mapped, unless it has an organisation-type word (a real payer named like a label still gets a surrogate).
        elif e["cat"] == "organisations" and toks and all(t in label for t in toks) and \
                (not set(toks) & org_type or plan_category(toks)):
            e["review"] = e["label_org"] = True
    orgs = [e["term"] for e in found.values() if e["cat"] == "organisations" and not e.get("review")]
    labelled = chrome_terms(orgs, texts, None)
    fixed = chrome_terms(orgs, {}, words) - labelled
    for e in found.values():
        k = " ".join(e["term"].lower().split())
        if e["cat"] == "organisations" and not e.get("review") and (
                k in labelled or (k in fixed and (not set(e["term"].lower().split()) & org_type
                                                  or plan_category(e["term"].lower().split())))):
            e["review"] = e["label_org"] = True
    return found


def write_draft(clone: Path, found: dict[str, dict], n_frames: int, n_kept: int) -> None:
    priv = clone / "private"
    priv.mkdir(parents=True, exist_ok=True)
    # a solo build read "NOT the list ... then copy" after quick_prepare had copied it, re-copied it by
    # hand and appended 87 surrogate values as personal data
    lines = [f"# personal-data DRAFT from OCR of {n_kept} kept frames ({n_frames} extracted), by prep.py. If the",
             "# personal-data file (config personal_data_file) already lists terms, quick_prepare copied them, filtered:",
             "# edit that file, never copy this draft over it. Otherwise confirm or delete each line, add what OCR",
             "# missed, and copy the confirmed lines there. Invented (surrogate) values never go in that file. Never ship: clone/private/ is git-ignored. Most frequent first."]
    for cat in CATS:
        es = sorted((e for e in found.values() if e["cat"] == cat and not e.get("review")),
                    key=lambda e: (-len(e["frames"]), e["term"].lower()))
        if es:
            lines += ["", f"# {cat} ({len(es)})"] + [e["term"] for e in es]
    rv = sorted((e for e in found.values() if e.get("review") and e["cat"] != ORGWORD_CAT), key=lambda e: e["term"].lower())
    if rv:
        lines += ["", f"# possible interface words, NOT active ({len(rv)}): every word is a field label on 2+ frames, or "
                  "an organisation the recordings show as a field label or fixed interface text. Remove the '#? ' of "
                  "any line that is a real name or ID; keep a recorded label as shown via clone/carry_over_allow.txt."] + [f"#? {e['term']}" for e in rv]
    (priv / "pd_draft.txt").write_text("\n".join(lines) + "\n")
    (priv / "pd_draft.json").write_text(json.dumps(
        {e["term"]: {"category": e["cat"], "frames": len(e["frames"]), "first_frame": e["frames"][0],
                     "review": bool(e.get("review"))}
         for e in found.values()}, indent=1) + "\n")


class Masker:
    """Replaces personal data in a line: every listed term, name token and identifier-shaped value is put through the
    surrogate maps when one knows it, else becomes <PD>."""

    def __init__(self, terms: list[str], tokens: set[str], mappings: list[dict], protect=frozenset()):
        import carry_over as co
        self.co = co
        alts = sorted({t for t in terms if len(t) >= 3} | {t for t in tokens if len(t) >= 2}, key=len, reverse=True)
        self.rx = re.compile(rf"(?<![A-Za-z0-9])(?:{'|'.join(map(re.escape, alts))})(?![A-Za-z0-9])", re.I) \
            if alts else None
        self.mappings = mappings
        self.protect = protect  # interface label phrases holding a name's word ("Home Phone"): never masked
        self.memo: dict[str, str] = {}

    def _rep(self, val: str) -> str:
        if self.mappings:
            from surrogates import apply_text
            for mp in self.mappings:
                new, n = apply_text(val, mp)
                if n and new != val:
                    return new
        return PD

    def __call__(self, line: str) -> str:
        if line in self.memo:
            return self.memo[line]
        sp = [(m.start(), m.end()) for m in self.rx.finditer(line)] if self.rx else []
        sp += [(a, b) for k, key, a, b in self.co.spans(line) if not self.co.fictional(k, key)]
        if sp and self.protect:
            from surrogates import protected_spans
            keep = protected_spans(line, self.protect)
            sp = [(a, b) for a, b in sp if not any(x <= a and b <= y for x, y in keep)]
        merged: list[list[int]] = []
        for a, b in sorted(sp):
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        out, pos = [], 0
        for a, b in merged:
            out += [line[pos:a], self._rep(line[a:b])]
            pos = b
        self.memo[line] = "".join(out + [line[pos:]])
        return self.memo[line]


def ui_words(masked: str) -> set[str]:
    return {w for w in re.findall(r"[^\W\d_]{3,}", masked.replace(PD, " ").lower()) if w not in MONTHS}


# ---------------------------------------------------------------- 5. screens
def jac(a: frozenset, b: frozenset) -> float:
    return 1.0 if not a and not b else len(a & b) / len(a | b)


LOADING = re.compile(r"^\W*(?:loading|please wait|signing in|logging in|redirecting|processing)\b", re.I)
TRANSIENT_WORDS, LOADING_WORDS = 3, 8  # fewer interface words: blank; a loading line and at most this many: loading
SHELL_MIN, SHELL_FRAC = 4, 0.6  # tab split: the shell is the words on 60%+ of a screen's (4+) frames
BODY_SPLIT_J, BODY_MIN, BODY_FRAC, BODY_MERGE_J = 0.3, 8, 0.2, 0.4  # a split: bodies of 8+ words overlapping < 0.3
STATE_C, STATE_J = 0.5, 0.3  # states of one page: overlap of the smaller page's own words, and Jaccard


def transient(words: frozenset, text: str) -> bool:
    """A blank frame (the first frame of most recordings) or a loading frame: no screen of its own. Listed as screens,
    blank and loading frames lead builders to write stub screens the app never has."""
    return len(words) < TRANSIENT_WORDS or (len(words) <= LOADING_WORDS and
                                            any(LOADING.match(ln) for ln in text.splitlines()))


def _core(ids: list[str], sig: dict[str, frozenset]) -> frozenset:
    cnt: dict[str, int] = {}
    for k in ids:
        for w in sig[k]:
            cnt[w] = cnt.get(w, 0) + 1
    return frozenset(w for w, c in cnt.items() if c * 2 >= len(ids))


def _cluster(visits: list[list[str]], sig: dict[str, frozenset], dup: dict[str, str], merge: float) -> list[dict]:
    groups: list[dict] = []
    for v in visits:
        core = _core(list(dict.fromkeys(dup.get(x, x) for x in v)), sig)
        best = max(groups, key=lambda g: jac(g["core"], core), default=None)
        if best is None or jac(best["core"], core) < merge:
            best = {"core": core, "visits": []}
            groups.append(best)
        best["visits"].append(v)
    return groups


def split_tabs(screen: dict, dup: dict[str, str], sig: dict[str, frozenset]) -> list[dict]:
    """One screen per tab or page section: a chart's header, sidebar and tab strip repeat on every tab and outweigh
    the tab's own text, so word overlap alone puts every tab of one record in one screen, and a builder then draws the
    other tabs as dead labels. The words on
    SHELL_FRAC of the screen's frames are its shell; a visit splits where the rest (the body) changes, and the
    pieces group by body."""
    kept = list(dict.fromkeys(dup.get(x, x) for v in screen["visits"] for x in v))
    if len(kept) < SHELL_MIN:
        return [screen]
    cnt: dict[str, int] = {}
    for k in kept:
        for w in sig[k]:
            cnt[w] = cnt.get(w, 0) + 1
    shell = frozenset(w for w, c in cnt.items() if c >= SHELL_FRAC * len(kept))
    least = max(BODY_MIN, BODY_FRAC * len(shell))  # a few lines changing under a big shell is a scroll, not a tab
    body = {k: b if len(b) >= least else frozenset() for k in kept for b in [sig[k] - shell]}
    subs: list[list[str]] = []
    for v in screen["visits"]:
        subs.append([v[0]])
        for a, b in zip(v, v[1:]):
            x, y = body[dup.get(a, a)], body[dup.get(b, b)]
            if x and y and jac(x, y) < BODY_SPLIT_J:
                subs.append([b])
            else:
                subs[-1].append(b)
    parts = _cluster(subs, body, dup, BODY_MERGE_J)
    if len(parts) == 1:
        return [screen]
    # one shell object for every part: fold_states tells siblings apart by it
    return [{"core": _core(list(dict.fromkeys(dup.get(x, x) for v in p["visits"] for x in v)), sig),
             "visits": p["visits"], "shell": shell} for p in parts]


def fold_states(screens: list[dict]) -> list[dict]:
    """Repeated states of one page (scrolled, a row selected, a dialog over it, the same tab of another record) become
    one screen with states. A page's own words are those on 2+ pages (not one record's content), on fewer than a third
    of them and not on all (not chrome); a page joins a screen when its own words overlap EVERY state's by STATE_C of
    the smaller set and STATE_J Jaccard. Two tabs split from one page that share only its shell never fold (every
    tab stays its own screen; a list and its scrolled views become one)."""
    n = len(screens)
    df: dict[str, int] = {}
    for s in screens:
        for w in s["core"]:
            df[w] = df.get(w, 0) + 1
    own = [frozenset(w for w in s["core"] if 2 <= df[w] < min(n, max(3, n // 3))) for s in screens]

    def close(a: int, b: int) -> float:
        x, y = own[a], own[b]
        if not x or not y:
            return 0.0
        sa = screens[a].get("shell")
        if sa is not None and sa is screens[b].get("shell") and not (x & y) - sa:
            return 0.0  # two tabs split from one page that share only its shell are two screens
        c, j = len(x & y) / min(len(x), len(y)), len(x & y) / len(x | y)
        return c if c >= STATE_C and j >= STATE_J else 0.0
    out: list[list[int]] = []
    for i in range(n):
        best, score = None, 0.0
        for g in out:
            cs = [close(i, k) for k in g]
            if all(cs) and sum(cs) / len(cs) > score:
                best, score = g, sum(cs) / len(cs)
        if best is None:
            out.append([i])
        else:
            best.append(i)
    return [{"states": [screens[k] for k in g]} for g in out]


def group(frames: list[dict], dup: dict[str, str], sig: dict[str, frozenset],
          skip: set[str] = frozenset()) -> tuple[list[dict], dict[str, str]]:
    """Screens [{"id", "core", "visits": [[frame ids]], "states": [{"id", "core", "visits"}]}] and {frame id: screen
    id} (a frame in skip, a transient one, is in no screen and never splits a visit). Ids s001, s002, ... and states
    s001.1, s001.2, ... in order of first appearance."""
    import numpy as np
    by_id = {f["id"]: f for f in frames}
    visits: list[list[str]] = []
    prev = None
    for f in frames:
        if f["id"] in skip:
            continue
        s = sig[dup.get(f["id"], f["id"])]
        if prev is None or prev["video"] != f["video"]:
            visits.append([f["id"]])
        else:
            j = jac(sig[dup.get(prev["id"], prev["id"])], s)
            q0, q1 = by_id[dup.get(prev["id"], prev["id"])]["thumb"], by_id[dup.get(f["id"], f["id"])]["thumb"]
            jump = q0.shape == q1.shape and float(np.abs(q0 - q1).mean()) > VISUAL_JUMP
            if j < SEG_J or (jump and j < SEG_J_VISUAL):
                visits.append([f["id"]])
            else:
                visits[-1].append(f["id"])
        prev = f
    pages = [p for g in _cluster(visits, sig, dup, MERGE_J) for p in split_tabs(g, dup, sig)]
    order = {f["id"]: i for i, f in enumerate(frames)}
    first = lambda vs: min(order[x] for v in vs for x in v)  # noqa: E731
    screens = fold_states(sorted(pages, key=lambda p: first(p["visits"])))
    where: dict[str, str] = {}
    for n, s in enumerate(sorted(screens, key=lambda s: first([v for st in s["states"] for v in st["visits"]]))):
        s["id"] = f"s{n + 1:03d}"
        s["states"].sort(key=lambda st: first(st["visits"]))
        for k, st in enumerate(s["states"]):
            st["id"] = f"{s['id']}.{k + 1}"
            st["visits"].sort(key=lambda v: order[v[0]])
        s["visits"] = sorted((v for st in s["states"] for v in st["visits"]), key=lambda v: order[v[0]])
        s["core"] = frozenset().union(*(st["core"] for st in s["states"]))
        for st in s["states"]:
            for v in st["visits"]:
                for x in v:
                    where[x] = s["id"]
    screens.sort(key=lambda s: s["id"])
    return screens, where


# ---------------------------------------------------------------- 6. packets
def colours(path: Path, n: int = 6) -> list[dict]:
    from PIL import Image
    im = Image.open(path).convert("RGB")
    q = im.resize((max(1, im.width // 8), max(1, im.height // 8))).quantize(colors=8, method=Image.Quantize.MEDIANCUT)
    pal, total, out = q.getpalette(), q.width * q.height, {}
    for c, i in q.getcolors() or []:
        h = "#{:02x}{:02x}{:02x}".format(*pal[3 * i:3 * i + 3])
        out[h] = out.get(h, 0) + c
    return [{"hex": h, "share": round(c / total, 3)} for h, c in sorted(out.items(), key=lambda x: -x[1])[:n]]


def _bands(arr, axis: int, scale: int, span: int) -> list[dict]:
    """Runs of rows (axis 0) or columns (axis 1) whose median colour is the same and covers most of the run."""
    import numpy as np
    lines = arr if axis == 0 else arr.transpose(1, 0, 2)
    med = np.median(lines, axis=1)
    uni = (np.abs(lines - med[:, None, :]).max(axis=2) <= 24).mean(axis=1)
    keys = [tuple(int(v) for v in m) if u >= 0.6 else None for m, u in zip(med, uni)]
    runs: list[list] = []
    for i, k in enumerate(keys):
        same = runs and ((k is None and runs[-1][2] is None) or (k is not None and runs[-1][2] is not None and
                                                                max(abs(x - y) for x, y in zip(k, runs[-1][2])) <= 16))
        if same:
            runs[-1][1] = i + 1
        else:
            runs.append([i, i + 1, k])
    merged: list[list] = []
    for r in runs:  # a run under 3 lines (a rule, a text line) joins the run before it
        if merged and r[1] - r[0] < 3:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    out = []
    for a, b, k in merged[:16]:
        box = [0, a * scale, span, b * scale] if axis == 0 else [a * scale, 0, b * scale, span]
        out.append({"box": box, "colour": "#{:02x}{:02x}{:02x}".format(*k) if k else "mixed"})
    return out


def layout(path: Path, words: list) -> dict:
    import numpy as np
    from PIL import Image
    im = Image.open(path).convert("RGB")
    arr = np.asarray(im.resize((max(1, im.width // 4), max(1, im.height // 4))), dtype=np.int16)
    hs = sorted(w[4] - w[2] for w in words if w[4] > w[2])
    q = (lambda p: hs[min(len(hs) - 1, int(p * len(hs)))]) if hs else (lambda p: None)
    return {"size": [im.width, im.height], "bands": _bands(arr, 0, 4, im.width),
            "columns": _bands(arr, 1, 4, im.height), "text_px": {"p25": q(0.25), "median": q(0.5), "p75": q(0.75)}}


def key_frames(ids: list[str], sig: dict[str, frozenset], core: frozenset, words: dict[str, list]) -> list[tuple]:
    """Up to 3 (frame id, why): the most typical frame, the one with most text of its own, the one with most text."""
    sample = ids if len(ids) <= 40 else [ids[round(i * (len(ids) - 1) / 39)] for i in range(40)]
    med = max(ids, key=lambda x: (sum(jac(sig[x], sig[y]) for y in sample), -ids.index(x)))
    out = [(med, "typical")]
    own = max(ids, key=lambda x: (len(sig[x] - core), -ids.index(x)))
    if own != med and len(sig[own] - core) >= 3:
        out.append((own, "most text of its own"))
    most = max(ids, key=lambda x: (len(words.get(x, [])), -ids.index(x)))
    if most not in (x for x, _ in out):
        out.append((most, "most text"))
    return out


def write_packets(root: Path, clone: Path, screens: list[dict], frames: list[dict], dup: dict[str, str],
                  where: dict[str, str], words: dict[str, list], sig: dict[str, frozenset], mask: Masker) -> None:
    by_id = {f["id"]: f for f in frames}
    pk = clone / "private" / "packets"
    if pk.exists():
        shutil.rmtree(pk)
    pk.mkdir(parents=True)
    state_of = {x: st["id"] for s in screens for st in s["states"] for v in st["visits"] for x in v}
    index = {"screens": [], "frames": {f["id"]: ({"screen": where[f["id"]], "state": state_of[f["id"]]}
                                                 if f["id"] in where else {"screen": None, "transient": True}) |
                                                ({"dup_of": dup[f["id"]]} if f["id"] in dup else {}) for f in frames}}
    kpath = lambda fid: str(by_id[fid]["path"].relative_to(root))  # noqa: E731

    def spans_of(visits: list[list[str]]) -> dict[str, list]:
        spans: dict[str, list] = {}
        for v in visits:
            spans.setdefault(by_id[v[0]]["video"], []).append([by_id[v[0]]["t"], by_id[v[-1]]["t"]])
        return spans
    for s in screens:
        all_ids = [x for v in s["visits"] for x in v]
        kept = list(dict.fromkeys(dup.get(x, x) for x in all_ids))
        # the state with the most frames gives the screen's key frames; every other state adds its typical frame
        main = max(s["states"], key=lambda st: sum(len(v) for v in st["visits"]))
        mkept = list(dict.fromkeys(dup.get(x, x) for v in main["visits"] for x in v))
        kfs = [(fid, why, main["id"]) for fid, why in key_frames(mkept, sig, main["core"], words)]
        states = []
        for st in s["states"]:
            skept = list(dict.fromkeys(dup.get(x, x) for v in st["visits"] for x in v))
            typ = kfs[0][0] if st is main else key_frames(skept, sig, st["core"], words)[0][0]
            if st is not main and typ not in {f for f, _, _ in kfs}:
                kfs.append((typ, f"state {st['id']}", st["id"]))
            states.append({"id": st["id"], "frames": sum(len(v) for v in st["visits"]),
                           "seen_in": spans_of(st["visits"]), "key_frame": kpath(typ)})
        checklist, seen = [], set()
        for fid, _, sid in kfs:
            for text, box in lines_of(words.get(fid, [])):
                m = mask(text)
                k = " ".join(m.lower().split())
                if k and k not in seen:
                    seen.add(k)
                    kind = "data" if PD in m or re.search(r"\d", m) or m != text else "ui"
                    checklist.append({"text": m, "box": box, "frame": fid, "kind": kind, "state": sid})
        spans = spans_of(s["visits"])
        packet = {"id": s["id"], "frames": len(all_ids), "kept_frames": len(kept), "visits": len(s["visits"]),
                  "seen_in": spans,
                  "key_frames": [{"frame": fid, "path": kpath(fid), "why": why} for fid, why, _ in kfs],
                  "states": states if len(states) > 1 else [],
                  "checklist": checklist,
                  "colours": colours(by_id[kfs[0][0]]["path"]),
                  "layout": layout(by_id[kfs[0][0]]["path"], words.get(kfs[0][0], []))}
        d = pk / s["id"]
        d.mkdir()
        (d / "packet.json").write_text(json.dumps(packet, indent=1) + "\n")
        (d / "checklist.txt").write_text(
            f"# screen {s['id']}: on-screen text of its key frames, reading order; personal data is a surrogate or "
            f"{PD}\n" + "".join(f"[{c['box'][0]},{c['box'][1]}] {c['text']}\n" for c in checklist))
        index["screens"].append({"id": s["id"], "frames": len(all_ids), "visits": len(s["visits"]),
                                 "states": len(states), "key_frames": [kpath(f) for f, _, _ in kfs], "seen_in": spans})
    (pk / "index.json").write_text(json.dumps(index, indent=1) + "\n")


# ---------------------------------------------------------------- surrogate map of the draft
DRAFT_MAP = "surrogates-pd_draft_surrogates.json"
CAT_FIELD = {"ids": "account", "phones and faxes": "phone", "emails": "email", "ssn": "ssn", "addresses": "address",
             "zips": "zip", "organisations": "organization", "vendors and products": "organization"}


def surrogate_map(root: Path, found: dict[str, dict]) -> bool:
    """surrogates.py map over the draft's names, IDs, phones, emails, addresses, ZIPs, organisations and dates
    -> clone/private/surrogates-pd_draft_surrogates.json, so packets carry surrogates. The draft ties no date to a
    person, so its dates form one record: one shift for all of them (intervals hold), and the map's `dates` table
    holds every recorded date and its shifted form (when dates were left out, the table was empty and no seed DOB
    could pass the origin check). Needs clone/config.json (the map's clock); False when it is missing or the map fails
    (packets then mask <PD>)."""
    if not (root / "clone" / "config.json").exists():
        return False
    from surrogates import dates_in  # noqa: PLC0415 - only dates the map can read and shift
    recs, dates = [], []
    for e in found.values():
        t, c = e["term"], e["cat"]
        if e.get("label_org"):  # an interface label, not an organisation (drop_interface_names)
            continue
        if c in CATS[:3] and " " in t:
            recs.append({"name": t})
        elif c in CAT_FIELD:
            recs.append({CAT_FIELD[c]: t})
        elif c == "dates" and dates_in(t):
            dates.append(t)
    if dates:
        recs.append({"dates": {f"d{i}": t for i, t in enumerate(dates, 1)}})
    priv = root / "clone" / "private"
    (priv / "pd_draft_records.json").write_text(json.dumps(recs, indent=0) + "\n")
    try:
        r = subprocess.run([sys.executable, str(SKILLS / "build-environment" / "scripts" / "surrogates.py"), "map",
                            "clone/private/pd_draft_records.json", "clone/private/pd_draft_surrogates.json"],
                           cwd=root, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and (priv / DRAFT_MAP).exists()


def masker_for(root: Path) -> Masker:
    """The Masker the packets were made with, rebuilt from prep's outputs: every draft term (pd_draft.json) and
    confirmed term, the name tokens of the drafted names, and the surrogate maps (a coordinator's before the draft's).
    The brief's step transcripts mask with it, so they hold exactly what the packets hold."""
    priv = root / "clone" / "private"
    try:
        draft = json.loads((priv / "pd_draft.json").read_text())
    except (OSError, ValueError):
        draft = {}
    # an organisation word is matched in data files only (it is often an everyday word the interface shows too)
    terms = [t for t, e in draft.items() if not (isinstance(e, dict) and e.get("category") == ORGWORD_CAT)] + \
        existing_terms(root)
    import carry_over as co
    tokens = {w for t, e in draft.items() if isinstance(e, dict) and e.get("category") in CATS[:3]
              for w in re.findall(r"[^\W\d_]+", t.lower())} - co.FIELD_LABELS  # "Phone" of a misread name stays
    mappings = []
    for mp in sorted(priv.glob("surrogates-*.json"), key=lambda p: (p.name == DRAFT_MAP, p.name)):
        with contextlib.suppress(OSError, ValueError):
            mappings.append(json.loads(mp.read_text()))
    protect = frozenset()
    with contextlib.suppress(Exception):  # labels like "Home Phone" stay legible in the packets and the brief
        from surrogates import recorded_label_phrases
        protect = recorded_label_phrases(root, tokens, terms)
    return Masker(terms, tokens, mappings, protect)


# ---------------------------------------------------------------- main
def existing_terms(root: Path) -> list[str]:
    """The confirmed personal-data file's terms (config personal_data_file), to mask in packets too."""
    try:
        cfg = json.loads((root / "clone" / "config.json").read_text())
        p = root / cfg["personal_data_file"]
        return [s.strip() for s in p.read_text().splitlines() if s.strip() and not s.strip().startswith("#")]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def run(a) -> str:
    t0 = time.monotonic()
    clone = Path(a.clone).resolve() if a.clone else None
    if clone is None:
        for d in (Path.cwd(), *Path.cwd().parents):
            if (d / "clone").is_dir():
                clone = d / "clone"
                break
    if clone is None or clone.name != "clone" or not clone.is_dir():
        raise PrepError("no clone/ directory (pass --clone <project>/clone)")
    root = clone.parent
    rec = Path(a.recordings).resolve() if a.recordings else root / "recordings"
    videos = sorted(p for p in rec.iterdir() if p.suffix.lower() in VIDEO_EXT) if rec.is_dir() else []
    if not videos:
        raise PrepError(f"no videos ({', '.join(sorted(VIDEO_EXT))}) in {rec}")
    for exe in ("ffmpeg", "ffprobe"):
        if not shutil.which(exe):
            raise PrepError(f"{exe} not found on PATH")
    try:
        import numpy  # noqa: F401
        import PIL  # noqa: F401
    except ImportError as e:
        raise PrepError(f"{e.name} missing (`pip install pillow numpy`)")
    os.environ["OMP_THREAD_LIMIT"] = "1"  # one tesseract thread per job: --jobs bounds the CPU
    jobs = a.jobs or max(1, min(8, (os.cpu_count() or 2) // 2))

    with contextlib.redirect_stdout(io.StringIO()), ThreadPoolExecutor(min(jobs, 4, len(videos))) as ex:
        indexes = list(ex.map(lambda v: frames_for(root, v, a), videos))
    frames = [{"id": f"{v.stem}/{e['frame']}", "name": e["frame"], "video": v.stem, "t": e["t"],
               "path": root / "clone" / "frames" / v.stem / f"{e['frame']}.jpg"} for v, idx in zip(videos, indexes)
              for e in idx]
    dup = dedupe(frames, jobs)
    engine = checks_engine() if a.ocr == "auto" else a.ocr
    if engine is None or (engine == "tesseract" and not shutil.which("tesseract")):
        raise PrepError("no OCR engine: needs Apple Vision (pyobjc-framework-Vision) or the tesseract binary")
    words = ocr_frames(frames, dup, jobs, engine)
    texts = {fid: "\n".join(t for t, _ in lines_of(ws)) for fid, ws in words.items()}
    found = pd_terms(texts, words)
    write_draft(clone, found, len(frames), len(words))

    draft_map = surrogate_map(root, found)
    mask = masker_for(root)  # from the draft just written: the brief rebuilds the same one
    sig = {fid: frozenset(w for t in texts[fid].splitlines() for w in ui_words(mask(t))) for fid in words}
    skip = {f["id"] for f in frames if transient(sig[dup.get(f["id"], f["id"])], texts[dup.get(f["id"], f["id"])])}
    screens, where = group(frames, dup, sig, skip)
    write_packets(root, clone, screens, frames, dup, where, words, sig, mask)
    line = (f"PREP: {len(frames)} frames, {len(words)} kept, {len(screens)} screens "
            f"({sum(len(s['states']) for s in screens)} states, {len(skip)} blank or loading frames in none), "
            f"{len(found)} PD terms"
            f"{' (surrogate map made)' if draft_map else ''}, "
            f"{time.monotonic() - t0:.1f}s -> clone/private/packets/ (draft clone/private/pd_draft.txt)")
    try:
        ignored = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", "clone/private/pd_draft.txt"],
                                 capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ignored = False
    return line + ("" if ignored else "; WARN clone/private/ is not git-ignored: add it to .gitignore")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--recordings", help="dir of videos (default <project>/recordings)")
    ap.add_argument("--clone", help="the project's clone/ dir (default: found from the current dir)")
    ap.add_argument("--jobs", type=int, default=0, help="parallel OCR/thumbnail jobs (default min(8, CPUs/2))")
    ap.add_argument("--threshold", default="auto", help="extract_frames scene-change cutoff, or 'auto'")
    ap.add_argument("--max-per-min", type=float, default=60, help="extract_frames frame-rate ceiling per minute")
    ap.add_argument("--min-gap", type=float, default=0.5, help="extract_frames seconds between kept frames")
    ap.add_argument("--ocr", choices=("auto", "vision", "tesseract"), default="auto",
                    help="OCR engine (default auto: the checks' own engine, so ocr.json has one engine)")
    ap.add_argument("--fill-every", type=float, default=2.0,
                    help="seconds between gap-fill frames where the screen drifted without a scene change (0: off)")
    ap.add_argument("--force", action="store_true", help="re-extract frames even when they are newer than the video")
    a = ap.parse_args()
    if a.threshold != "auto":
        try:
            float(a.threshold)
        except ValueError:
            die(f"--threshold must be 'auto' or a number, got {a.threshold!r}")
    try:
        print(run(a))
    except PrepError as e:
        die(str(e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
