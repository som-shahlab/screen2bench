"""Served-page scan: no recorded identifier and no brand may reach a screen of the running clone, whatever builds it.

Usage (from the clone project; privacy_gate.sh runs it as its rendered_text step):
  python3 served_scan.py

The file scans (deid_scan, carry_over, brand_scan) read what ships as files; a screen can still show a value no file
holds whole: assembled by JS at render time, rendered from a seed JSON into the DOM, or fetched from an API. This
starts the clone's own server (deid_scan.start_own_server: CONTRACT.json `start` on a leased port, stopped after),
reads every page deid_scan.rendered_texts reads (config routes, clone/trace/screens.md routes and task start pages
after a seeded reset, then every same-origin place those pages lead to: links, hash routes, data-href rows, onclick
paths, a parameterised route's first concrete link; and /__bench/state), in ONE headless Chromium that it closes. A
page's text is every frame's text nodes, hidden ones included, its alt/title/placeholder/aria-label/value attributes
and its URL; a linked PDF or CSV is fetched and read. Each text is matched three ways:
  deid        the personal-data file's terms (deid_scan's matching): `rendered <route> (<seed>):<line>: personal-data
              term #N`;
  carry_over  every identifier, name and organisation the recording frames show (carry_over's matching, also when
              nobody listed it): `rendered ...:<line>: <kind> also in recording <frame>`; skipped with a note when the
              project has no frames (carry_over's own run is RED then);
  ids         carry_over's short-id scheme test (2+ ids on a prefix and digit width the frames number records with,
              or an exact recorded one): `rendered <route>:<line>: recorded id scheme reused ...`;
  brand       brand_scan's names (the plugin's brands.txt, clone/private/brands.txt and prep's drafted organisations
              and vendors, minus the keep list): `rendered ...:<line> brand`.
Every hit is RED, and so is every page it could not read (the matchers did not load, the server did not start, a reset
failed, a page did not load, a start page left unread at the time budget). What it leaves unread on purpose is a
`WARN rendered:` line naming the routes (digit runs as #): linked pages past the page cap (80 linked routes) or past
the time budget (420 s, inside gates.py's 600 s), or a document nothing here reads (a PDF without pdftotext). The cap
and budget are fixed here: BENCH_RENDER_PAGE_MAX / BENCH_RENDER_BUDGET_S apply to deid_scan --rendered run alone.
Never prints a matched value. Exit 0 only on GREEN.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import BenchError, Log, die, find_root, load_config  # noqa: E402
from deid_scan import Scanner, load_terms, rendered_texts, start_own_server, stop_server  # noqa: E402

TERM = re.compile(r"personal-data term #(\d+)")


def matchers(root: Path, cfg: dict, log: Log):
    """(deid Scanner, carry_over (CarryScanner, labels) or None, brand Matcher or None)."""
    pd = cfg.get("personal_data_file")
    tfile = (root / str(pd)).resolve() if pd and str(pd).lower() != "none" and (root / str(pd)).is_file() else None
    deid = Scanner(root, load_terms(tfile), tfile.read_bytes() if tfile else b"")
    carry = None
    import carry_over as co
    try:
        ns = co.prepare(root, cfg, log, None, [])
        carry = (co.CarryScanner(root, ns.terms, b"served", ns.skip_rels), ns.terms.labels,
                 co.short_schemes(ns.texts), co.short_allowed(root)[1])
    except co.NoFrames:
        log("note: no recording frames: carry_over matching skipped (carry_over's own run is RED without frames)")
    import brand_scan as bs
    names = bs.all_brands(root)
    return deid, carry, (bs.Matcher(names) if names else None)


def main() -> int:
    try:
        root = find_root()
        cfg = load_config(root)
    except BenchError as e:
        die(str(e))
    log = Log(root, "served_scan")
    try:
        deid, carry, brand = matchers(root, cfg, log)
    except Exception as e:  # noqa: BLE001 — a matcher that cannot be built reads nothing: RED with the reason
        return log.finish([f"served pages not scanned: the matchers did not load ({type(e).__name__})"], "")
    srv, got, gaps, warns = None, [], [], []
    try:
        srv, base = start_own_server(root, cfg)
        log(f"served: own server started at {base}")
        got, gaps, warns = rendered_texts(root, cfg, base, deid.t.mask, required=True)  # the gate: no env override
    except BenchError as e:
        gaps.append(f"clone not running ({deid.t.mask(str(e))[:160]})")
    except Exception as e:  # noqa: BLE001 — Chromium failed to launch, etc.: a reason, never a silent stop
        gaps.append(f"clone not running ({type(e).__name__})")
    finally:
        if srv is not None:
            stop_server(srv)
    for w in warns:  # left unread on purpose (page cap, time budget, a document nothing here reads): named, not RED
        log(f"WARN rendered: {w}")
    red, ids = [], []
    for where, text in got:
        deid.text(where, text)
        if carry:
            carry[0].text(where, text)
            if carry[2]:   # ids built at run time on the recorded numbering scheme (no shipped file holds them)
                import carry_over as co
                exact, reused, n = co.short_hits(text, carry[2], carry[3])
                if exact or len(reused) >= co.SHORT_SERIES:
                    loc = re.sub(r"(?<![A-Za-z])[A-Za-z]{2,4}[-_]?[\d#][\d#-]*", "<id>", where)   # never the id itself
                    ids.append(f"{loc}:{n}: recorded id scheme reused ({len(reused)} id(s) on a prefix and "
                               f"digit width the recordings number records with, {exact} equal to a recorded id): give "
                               "surrogate ids a prefix and width the recordings never show; a public code (a reason, "
                               "remark or form code the app shows as recorded) goes in clone/carry_over_allow.txt "
                               "with a \"# reason\" instead")
        if brand:
            red += [f"{brand.mask_path(where) or where}:{n} brand" for n in sorted(brand.lines(text))]
    red = deid.hits + (
        [TERM.sub(lambda m: carry[1][int(m.group(1))], h) for h in carry[0].hits] if carry else []) + red
    red = list(dict.fromkeys(red + ids)) + [f"rendered text not scanned: {g}" for g in gaps]
    if red:
        log("fix: a served page shows a recorded value or a brand that no shipped file holds whole: find the template, "
            "seed field or API that builds it and give its parts surrogates (surrogates.py), a counter or index too")
    return log.finish(red, f"no recorded identifier, name, organisation or brand on {len(got)} served page(s)/state(s)"
                           f" ({'carry_over on' if carry else 'no frames'}, {'brands on' if brand else 'no brands'})")


if __name__ == "__main__":
    sys.exit(main())
