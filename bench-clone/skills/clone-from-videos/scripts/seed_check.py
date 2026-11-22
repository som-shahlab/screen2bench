#!/usr/bin/env python3
"""seed_check.py (--url BASE | --state FILE): the first rows of every list are complete records.

Agents open the first rows of a list (the first patient, the first order), and a tab that
lists a sub-record (Home Meds, Results, Notes) is an empty page on a record that has none, where the recording shows
rows. A build that filled each sub-list only on the record the recording filmed it on (one build: a sub-list on 1 of 56
patients, labs on 1, encounters on 2) showed empty tabs on almost every record where the recording shows rows.

Reads the app state (POST BASE/__bench/reset {} then GET BASE/__bench/state: the state the screens open on; keys starting with "_" are skipped) and finds every
record list: a list of 3 or more objects, or an object whose 3 or more values are objects of the same kind, outside
another record. For each list- or dict-valued field (None or a dict of blank values is empty) a record of
that list carries:
  WARN  one of the first 3 records (in the order the start page lists them with --url, else state order) has the field
        empty while another record has entries: fill it only with rows a recording shows (the record they are
        shown on among the first rows); a record whose rows no recording shows, or whose facts need the list empty
        (a task decides on "this patient has no held order"), says so: "_empty_ok": ["<field>"] on it;
  WARN  the field is empty on every record: fine when no recorded screen lists it, an empty page when one does.
  WARN  rows whose every section is empty (stub records), anywhere in the list: each opens empty tabs.
"_empty_ok" lifts a field on EMPTY_OK_FIRST of the first rows at most.
  WARN  more than POOL_WARN distinct invented dates in one birth- or death-date field (a key whose words hold dob/dod,
        or birth/death/deceased plus date/day; one field = one key path, array rows and id-keyed records pooled), anywhere
        in the state: filler rows reuse a pool of POOL_MAX per field; each fresh invented date is
        one more chance to equal a real person's, which no scan can see. Dates on the surrogate side of
        clone/private/surrogates-*.json (the recorded people's) are not counted (needs --project or --evidence).
Open items (first-row fields, stub rows, an invented-date pool over the limit) go to --evidence, which the scoreboard
and the DONE hold read.
Prints `RED seed ...` / `WARN seed ...` lines, then `RESULT: GREEN|RED`. Exit 0 on GREEN.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

FIRST = 3
MIN_RECORDS = 3
EMPTY_OK_STUB = 2  # rows a list may leave with every section empty when "_empty_ok" says the recording shows it
EMPTY_OK_FIRST = 1  # "_empty_ok" lifts a field on one of the first rows at most
STUB_SHOW = 10
POOL_MAX = 2    # invented dates per birth/death-date key that filler rows reuse (formats.md, data/seed.json)
POOL_WARN = 3   # distinct invented dates above which the pool WARN fires

# "first 3" is the first rows as the list screen shows them, which can differ from state order (a worklist
# array, a server-side sort, empty records on top of the screen).
# With --url the order is the one the start page renders; state order only when it shows fewer than 3 records.
DOM_JS = """() => { const out = [];
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el); if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    for (const a of el.attributes) if (a.name === 'href' || a.name.startsWith('data-') || a.name === 'value') out.push(a.value);
    for (const n of el.childNodes) if (n.nodeType === 3 && n.textContent.trim()) out.push(n.textContent.trim());
  } return out; }"""


def record_lists(o, path: str = "", out: list | None = None) -> list[tuple[str, list]]:
    """[(path, records)] for every record list not nested inside another record. A map's records carry their key as
    "_key" (a copy) so the render order can find them by it."""
    out = [] if out is None else out
    if isinstance(o, list):
        if len(o) >= MIN_RECORDS and all(isinstance(x, dict) for x in o):
            out.append((f"{path}[]", o))
        return out
    if isinstance(o, dict):
        items = [(k, v) for k, v in o.items() if not str(k).startswith("_")]
        vals = [v for _, v in items]
        if len(vals) >= MIN_RECORDS and all(isinstance(v, dict) for v in vals) and same_kind(vals):
            out.append((f"{path}{{}}" if path else "{}", [{**v, "_key": k} for k, v in items]))
            return out
        for k, v in o.items():
            if not str(k).startswith("_"):
                record_lists(v, f"{path}.{k}" if path else str(k), out)
    return out


def same_kind(recs: list[dict]) -> bool:
    """Objects of one kind share most of their keys (a map of patients by id, not a config object of sections)."""
    keys = [set(k for k in r if not str(k).startswith("_")) for r in recs]
    common = set.intersection(*keys) if keys else set()
    return bool(common) and all(len(common) >= 0.6 * max(1, len(k)) for k in keys)


def render_order(recs: list[dict], tokens: list[str]) -> list[dict] | None:
    """recs sorted by where the page first shows each (its id or map key in a link, data attribute or text; else a
    string field no other record shares, as text), or None when the page shows fewer than FIRST of them."""
    def ids(r):
        return [str(x) for x in (r.get("id"), r.get("_key")) if isinstance(x, (str, int)) and str(x)]
    counts: dict[str, int] = {}
    for r in recs:
        for k, v in r.items():
            if isinstance(v, str) and len(v) >= 4 and not str(k).startswith("_"):
                counts[v] = counts.get(v, 0) + 1
    def first(match) -> dict[int, int]:
        pos = {}
        for i, r in enumerate(recs):
            for j, t in enumerate(tokens):
                if match(r, t):
                    pos[i] = j
                    break
        return pos
    # ids first: a record's link is its row. Text only when the page links fewer than FIRST of them (a filler
    # record's unique text in a cell inside row 1 must not outrank the real row 2's link)
    # an id of 1-2 characters ("7") counts only as a whole attribute value or a whole path segment of a link
    # (/patient/7), never inside text: a "10/2" cell must not put record 10 second
    short = {id(r): [re.compile(r"^(?:[a-z]+://[^/]*)?(?:/[^/?#]*)*/" + re.escape(x) + r"(?=$|[/?#])")
                     for x in ids(r) if len(x) <= 2] for r in recs}
    long_ = {id(r): [re.compile(r"(?<![A-Za-z0-9])" + re.escape(x) + r"(?![A-Za-z0-9])")
                     for x in ids(r) if len(x) > 2] for r in recs}

    def by_id(r, t):
        if any(p.search(t) for p in long_[id(r)]):
            return True
        return any(t == x for x in ids(r) if len(x) <= 2) or (
            t.startswith(("/", "http")) and " " not in t and any(p.match(t) for p in short[id(r)]))
    pos = first(by_id)
    if len(pos) < FIRST:
        pos = first(lambda r, t: t in [v for k, v in r.items() if isinstance(v, str) and counts.get(v) == 1
                                       and not str(k).startswith("_")])
    if len(pos) < FIRST:
        return None
    return [recs[i] for i in sorted(pos, key=pos.get)] + [r for i, r in enumerate(recs) if i not in pos]


def long_linked(recs: list[dict], tokens: list[str]) -> bool:
    """Each of the first rows is found on the start page by an id of 3+ characters (a link, data attribute or text
    the record's own id: how agents open it). Rows reached only by their id would be missed by shows_rows alone."""
    toks = tokens or []
    for r in recs[:FIRST]:
        ids = [str(x) for x in (r.get("id"), r.get("_key")) if isinstance(x, (str, int)) and len(str(x)) > 2]
        pats = [re.compile(r"(?<![A-Za-z0-9])" + re.escape(x) + r"(?![A-Za-z0-9])") for x in ids]
        if not any(p.search(t) for p in pats for t in toks):
            return False
    return True


def shows_rows(recs: list[dict], tokens: list[str]) -> bool:
    """The start page renders the first rows of this list: each carries a string of 4+ characters no other record of
    the list has, shown as a whole text token (a lookup list with ids 1-5 matched link paths of another list)."""
    toks = set(tokens or [])
    counts: dict[str, int] = {}
    for r in recs:
        for k, v in r.items():
            if isinstance(v, str) and not str(k).startswith("_"):
                counts[v] = counts.get(v, 0) + 1
    return all(any(isinstance(v, str) and len(v) >= 4 and counts.get(v) == 1 and v in toks
                   for k, v in r.items() if not str(k).startswith("_")) for r in recs[:FIRST])


def named_in(field: str, brief: str) -> bool:
    """A section the recorded screens list must not be empty on every record: the field's name, as
    words, in the recordings' brief (clone/private/brief*), singular or plural."""
    w = re.sub(r"[_\-]+", " ", str(field)).strip().lower()
    if len(w) < 4 or not brief:
        return False
    stem = re.escape(w[:-1] if w.endswith("s") else w)
    # named at least twice (a heading and its content, or two screens): one passing mention of a common word such as
    # "notes" does not make an empty section a gap
    return len(re.findall(rf"\b{stem}s?\b", brief.lower())) >= 2


def check(state, tokens: list[str] | None = None, opened: list | None = None,
          brief: str = "") -> tuple[list[str], list[str]]:
    """opened collects {list, field, rows} for each field empty on the first rows in the order the
    start page lists them: the build hold reads those, never a state-order guess (9 of 10 false REDs were)."""
    red, warn = [], []
    for path, recs in record_lists(state):
        shown = render_order(recs, tokens) if tokens else None
        where = "as the start page lists them" if shown else "in state order"
        recs = shown or recs
        fields, scalar = {}, set()
        for r in recs:
            for k, v in r.items():
                # a dict section (coverage, referral) counts too, and None or an all-empty dict is empty
                if isinstance(v, (list, dict)) and not str(k).startswith("_"):
                    fields.setdefault(k, 0)
                    fields[k] += not empty(v)
                    if isinstance(v, list) and any(isinstance(x, str) and (len(x) > 40 or len(x.split()) >= 4)
                                                   for x in v):
                        scalar.add(k)
        # rows are objects, lists (a table row as cells) or short id-like strings (ids of linked records); a list of
        # text lines (an alert banner) is not a tab of rows; rows stored as lists and ids stored as strings are
        # tabs of rows, so their empty first rows are found
        fields = {k: n for k, n in fields.items() if k not in scalar}
        n = len(recs)
        for f, filled in sorted(fields.items()):
            if filled == 0:
                if named_in(f, brief):   # a recorded screen lists it, so every record opens it empty
                    if opened is not None and shown is not None:
                        opened.append({"list": path, "field": f, "rows": list(range(1, min(FIRST, n) + 1)),
                                       "all_empty": n})
                    warn.append(f"WARN seed {path}.{f} is empty on every record (0/{n}) and the recordings' brief "
                                f"names {f}: the screen that lists it renders empty for every record. Fill it on every "
                                "record from the recorded rows (the same kinds of rows, labels and statuses; names, ids "
                                "and dates from the surrogate map)")
                    continue
                warn.append(f"WARN seed {path}.{f} is empty on every record (0/{n}): fine if no recorded screen lists "
                            f"{f}; a screen that does renders empty for every record")
                continue
            empty_first, ok_used = [], 0
            for i, r in enumerate(recs[:FIRST]):
                if not empty(r.get(f)):
                    continue
                if f in (r.get("_empty_ok") or []) and ok_used < EMPTY_OK_FIRST:
                    ok_used += 1
                    continue
                empty_first.append(i + 1)
            if empty_first and shown is not None and opened is not None and (long_linked(recs, tokens)
                                                                                or shows_rows(recs, tokens)):
                opened.append({"list": path, "field": f, "rows": empty_first})
            if empty_first:  # WARN, never RED: a RED pushes builds to invent rows that match no recorded label
                warn.append(f"WARN seed {path}.{f} is empty on row(s) {', '.join(map(str, empty_first))} of the first "
                           f"{min(FIRST, n)} "
                           f"{where} (filled on {filled}/{n}): agents open the first rows, and a "
                           f"tab listing {f} is an empty page there. Fill it from the {f} rows the recorded records "
                           f"carry, from whichever recorded record has them, even if only one does (the same kinds of rows, labels and statuses; names, ids and dates from the "
                           f"surrogate map), never with labels no recording shows (an invented document is "
                           f"wrong data); \"_empty_ok\": [\"{f}\"] only where a recording shows {f} empty or a task "
                           f"needs it empty, on {EMPTY_OK_FIRST} of the first rows at most")
        # a blank text field (a banner's demographic or provider value) on a first row while the full records fill
        # it is missed by the list/dict checks: a short text
        # field filled on some records and blank on a first row is an open item too
        texts = {}
        for r in recs:
            for k, v in r.items():
                if isinstance(v, str) and not str(k).startswith("_") and len(v) <= 60:
                    texts[k] = texts.get(k, 0) + bool(v.strip())
        # a field only records of another status fill (a decision and its date on decided records, blank
        # on a pending one) is the record's state, not a stub: it is left out when this row's status value is one no
        # filling record has
        # whole status-like names with few values only (an address `state` or a `lab_result` is no status)
        status_keys = [k for k in texts if re.search(r"^(status|stage|decision|outcome|disposition)$|_status$|^status_",
                                                     str(k), re.I)
                       and len({str(x.get(k) or "") for x in recs}) <= 6]

        def by_status(r, k):
            fill = [x for x in recs if str(x.get(k) or "").strip()]
            return any(str(r.get(s) or "") not in {str(x.get(s) or "") for x in fill} for s in status_keys if s != k)
        for i, r in enumerate(recs[:FIRST]):
            blank = sorted(k for k, n_ in texts.items() if n_ >= 2 and isinstance(r.get(k, ""), str)
                           and not str(r.get(k) or "").strip() and k not in (r.get("_empty_ok") or [])
                           and k not in status_keys and not by_status(r, k))
            if not blank:
                continue
            if shown is not None and opened is not None and (long_linked(recs, tokens) or shows_rows(recs, tokens)):
                opened.append({"list": path, "field": "text:" + ",".join(blank[:8]), "rows": [i + 1]})
            warn.append(f"WARN seed {path}: row {i + 1} of the first {min(FIRST, n)} {where} leaves {len(blank)} text "
                        f"field(s) blank that other records fill ({', '.join(blank[:8])}): a header or banner shows "
                        "them empty. Fill them with surrogate values like the recorded records'; a field a task needs blank on this "
                        "row goes in its _empty_ok list")
        # a field filled on every record (an address, a tag list) cannot tell a stub, so stubs are judged
        # over the sections some rows leave empty; "_empty_ok" lifts a stub row
        # on at most EMPTY_OK_STUB rows a list (a task's other-branch record)
        judged = [f for f, n_ in fields.items() if 0 < n_ < len(recs)]
        stubs, lifted = [], 0
        for i, r in enumerate(recs):
            if len(judged) < 2 or not all(empty(r.get(f)) for f in judged):
                continue
            if set(r.get("_empty_ok") or []) & set(judged) and lifted < EMPTY_OK_STUB:
                lifted += 1
                continue
            stubs.append(i + 1)
        if stubs and shown is not None and opened is not None and (long_linked(recs, tokens)
                                                                   or shows_rows(recs, tokens)):
            opened.append({"list": path, "field": "*", "rows": stubs[:STUB_SHOW], "stubs": len(stubs)})
        if stubs:  # a row whose every section is empty is a stub page, wherever it sits in the list
            warn.append(f"WARN seed {path}: {len(stubs)} of {len(recs)} rows {where} open a record whose every "
                        f"section is empty (rows {', '.join(map(str, stubs[:STUB_SHOW]))}"
                        f"{' ...' if len(stubs) > STUB_SHOW else ''}): fill every row's record from the recorded ones "
                        "with one function (the same kinds of rows, labels and statuses the recording shows; names, "
                        "ids and dates from the surrogate map), so no row opens an empty tab the recording shows filled")
    return red, warn


def day(v) -> str | None:
    """A date string as YYYY-MM-DD (ISO, with or without a time; MM/DD/YYYY or MM-DD-YYYY), else None."""
    v = str(v).strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:$|[T ])", v)
    if m:
        y, mo, d = m.groups()
    else:
        m = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$", v)
        if not m:
            return None
        mo, d, y = m.groups()
    return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"


def surrogate_days(root: Path | None) -> set[str]:
    """The surrogate side of every clone/private/surrogates-*.json, as days: the dates the recorded people carry."""
    out: set[str] = set()
    priv = root / "clone" / "private" if root else None
    for mp in sorted(priv.glob("surrogates-*.json")) if priv and priv.is_dir() else []:
        try:
            m = json.loads(mp.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(m, dict):
            continue
        vals = [x[3] for x in m.get("dates") or [] if isinstance(x, list) and len(x) > 3]
        for d in (m.get("maps") or {}).values() if isinstance(m.get("maps"), dict) else []:
            vals += list(d.values()) if isinstance(d, dict) else []
        out |= {x for x in map(day, vals) if x}
    return out


def date_kind(key: str) -> str | None:
    """"birth" or "death" for a birth- or death-date key, else None: its words (split at _ - space and camelCase)
    include dob or dod, or a birth/death/deceased word plus a date or day word (date_of_birth, patientBirthDate,
    birthdate, deceased_date); birth_place and update_date are not."""
    ws = [w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", str(key))]
    bd = [w for w in ws if w.startswith(("birth", "death", "deceased"))]
    if not ({"dob", "dod"} & set(ws) or (bd and any("date" in w or "day" in w for w in ws))):
        return None
    return "death" if "dod" in ws or any(w.startswith(("death", "deceased")) for w in bd) else "birth"


def date_pool(state, keep: set[str] | frozenset = frozenset()) -> tuple[list[str], list[dict]]:
    """(WARN lines, open items) for each birth/death-date field holding more than POOL_WARN distinct dates that are not
    on the surrogate side (keep): filler rows invent identifiers from a small pool. A field is the key's path, with a
    list's rows as [] and a map of records by id as {} (record_lists' notation), so every row of one list shares a
    field while the patient's and the guarantor's dob are two."""
    seen: dict[str, set[str]] = {}
    kinds: dict[str, str] = {}

    def walk(o, path):
        if isinstance(o, dict):
            items = [(str(k), v) for k, v in o.items() if not str(k).startswith("_")]
            vals = [v for _, v in items]
            rec_map = len(vals) >= MIN_RECORDS and all(isinstance(v, dict) for v in vals) and same_kind(vals)
            for k, v in items:
                sub = f"{path}{{}}" if rec_map else (f"{path}.{k}" if path else k)
                if isinstance(v, str) and (kd := date_kind(k)) and (d := day(v)) and d not in keep:
                    seen.setdefault(sub, set()).add(d)
                    kinds[sub] = kd
                walk(v, sub)
        elif isinstance(o, list):
            for x in o:
                walk(x, f"{path}[]")
    walk(state, "")
    warn, items = [], []
    for f, ds in sorted(seen.items()):
        if len(ds) > POOL_WARN:
            line = (f"WARN seed {f}: {len(ds)} distinct invented {kinds[f]} dates: reuse a pool of <= {POOL_MAX} (filler "
                    "rows draw them from a small pool; recorded people keep their surrogate dates)")
            warn.append(line)
            items.append({"list": "*", "field": f, "rows": [], "invented_dates": len(ds), "detail": line})
    return warn, items


def empty(v) -> bool:
    """None, "", [], {}, a list of empty items, or a dict whose values are all empty (a section of blank fields)."""
    if v is None or v == "" or v == [] or v == {}:
        return True
    if isinstance(v, list):   # [{}] or ["", ""] is an empty section too
        return all(empty(x) for x in v)
    return isinstance(v, dict) and all(empty(x) for x in v.values())


def write_evidence(root: Path, opened: list, ordered: bool) -> None:
    """clone/evidence/seed-<HEAD>.json: {"head", "dirty" (app/ or data uncommitted when checked), "ordered", "open"}."""
    import subprocess  # noqa: PLC0415

    def git(*a):
        r = subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, timeout=30)
        return r.stdout.strip() if r.returncode == 0 else ""
    sha = git("rev-parse", "HEAD") or "nohead"
    dirty = bool(git("status", "--porcelain", "--", *SEED_PATHS))
    p = root / "clone" / "evidence" / f"seed-{sha}.json"
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"head": sha, "dirty": dirty, "ordered": ordered, "open": opened}, indent=1) + "\n")
    except OSError:
        pass


SEED_PATHS = ("app", "data", "actions", "src", "lib", "server.py", "server.js", "seed_data.py")  # where a clone keeps its records and the code that serves them


def golden_ids(root: Path) -> list[str]:
    """Record ids a task's golden path opens: whole words of 3+ characters in its steps' targets and URLs."""
    out: list[str] = []
    for f in sorted((root / "clone" / "tasks").glob("*.json")):
        try:
            steps = json.loads(f.read_text()).get("golden") or []
        except (OSError, ValueError, AttributeError):
            continue
        out += [json.dumps(st) for st in steps if isinstance(st, dict)]
    return out


def _idlike(x) -> bool:
    """A record id, not a word: 3+ characters with a digit, '-' or '_' (a collection key such as "patients" is a word
    a typed note can contain)."""
    return isinstance(x, str) and len(x) >= 3 and bool(re.search(r"[\d_-]", x))


def task_days(state, root: Path | None) -> set[str]:
    """Birth/death days of the records a task works on: records whose id a golden path names (golden_ids) and the
    records they link to by id. A build adds such a record when no recorded row leads to the outcome a task needs; it is a
    task record, not filler, so its dates stay out of the filler pool (as recorded people's surrogate dates do)."""
    if root is None:
        return set()
    text = " ".join(golden_ids(root))
    if not text:
        return set()
    recs: dict[str, dict] = {}

    def walk(o):
        if isinstance(o, dict):
            i = o.get("id")
            if _idlike(i):
                recs.setdefault(i, o)
            for k, v in o.items():
                if isinstance(v, dict) and _idlike(k) and "id" not in v:
                    recs.setdefault(k, v)
                walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    walk(state)
    named = {i for i in recs if re.search(rf"(?<![\w-]){re.escape(i)}(?![\w-])", text)}
    linked = {v for i in named for v in recs[i].values() if isinstance(v, str) and v in recs}
    out: set[str] = set()

    def days(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, str) and date_kind(str(k)) and (d := day(v)):
                    out.add(d)
                elif isinstance(v, (dict, list)):
                    days(v)
        elif isinstance(o, list):
            for x in o:
                days(x)
    for i in named | linked:
        days(recs[i])
    return out


def fetch(base: str):
    base = base.rstrip("/")
    urllib.request.urlopen(urllib.request.Request(base + "/__bench/reset", data=b"{}", method="POST",
                                                  headers={"Content-Type": "application/json", "X-Bench": "1"}),
                           timeout=20).read()
    req = urllib.request.Request(base + "/__bench/state", headers={"X-Bench": "1"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def page_tokens(base: str, path: str = "/") -> list[str] | None:
    """Link targets, data attributes and text of the start page after a reset, in DOM order (None: no browser)."""
    try:
        from playwright.sync_api import sync_playwright  # noqa: PLC0415
    except ImportError:
        return None
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        try:
            pg = br.new_page(viewport={"width": 1280, "height": 720})
            pg.goto(base.rstrip("/") + path if path else base, wait_until="load", timeout=30000)
            try:  # a page that polls never goes network-idle, so idle is best-effort; 12 s, since a list fetched
                # in 4-8 s (a dev server's cold API compile) read as empty rows at 3 s
                pg.wait_for_load_state("networkidle", timeout=12000)
            except Exception:  # noqa: BLE001
                pass
            return pg.evaluate(DOM_JS)
        finally:
            br.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--url")
    g.add_argument("--state", type=Path)
    ap.add_argument("--page", help="with --state: the list page whose order gives the first rows (a build without "
                                   "/__bench/state)")
    ap.add_argument("--evidence", type=Path, help="the clone project: write clone/evidence/seed-<HEAD>.json (the "
                                                  "build hold reads it)")
    ap.add_argument("--project", type=Path, help="the clone project: its tasks' golden paths name the workflow records, "
                                                 "which must sit in the first rows of their list")
    a = ap.parse_args(argv)
    try:
        state = fetch(a.url) if a.url else json.loads(a.state.read_text())
        tokens = page_tokens(a.url) if a.url else (page_tokens(a.page, "") if a.page else None)
    except Exception as e:  # noqa: BLE001
        print(f"RED seed could not read the state: {e}")
        print("RESULT: RED")
        return 1
    opened: list = []
    brief = ""
    if a.project or a.evidence:   # the brief names the sections the recorded screens list
        pr = a.project or a.evidence
        for f in [pr / "clone" / "private" / "brief.md", *sorted((pr / "clone" / "private" / "brief").glob("*.md"))]:
            try:
                brief += f.read_text(errors="replace") + "\n"
            except OSError:
                pass
    red, warn = check(state, tokens, opened, brief)
    pw, pool_items = date_pool(state, set(surrogate_days(a.project or a.evidence))
                                 | task_days(state, a.project or a.evidence))
    warn += pw
    opened += pool_items
    if a.evidence:
        write_evidence(a.evidence, opened, ordered=tokens is not None)
    for ln in red + warn:
        print(ln)
    print(f"RESULT: {'RED' if red else 'GREEN'}")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
