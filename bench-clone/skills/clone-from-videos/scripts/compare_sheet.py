#!/usr/bin/env python3
"""compare_sheet.py PROJECT [--screens s002,s005] [--per 4] [--pair]: the solo path's look check. For every screen in
clone/trace/screens.md (or only the --screens ids: an early check of the shell on one or two screens) it
opens the route in the clone (fresh reset, 1280x720) and puts the screenshot next to the key frame of
that screen (brief.md and its screen-type files) that looks most like it, as --pair picks it: recording on the left, clone on the right, 4 screens per sheet. Writes
clone/private/compare/sheet_NN.jpg (git-ignored: the recording side shows real data) and prints one line per sheet
plus the screens it could not open. Each screen also gets a look score from 0 to 1 (printed, on its sheet label and
in clone/private/compare/scores.json): the mean of layout (where the recording and the clone draw edges, 32x18
cells), colour (how much of the recording's non-white area the clone paints in the same colours) and text (how much
of the screen's recorded interface text the rendered page shows). quick_check.py renders and scores every screen
itself, so its `look` follows the clone, not the sheets on disk. The full compare (no --screens) also clicks
through the clone from `/` and marks each screen no click reaches: an agent tested on the clone never types a URL.
A screen whose page throws an uncaught error while it is shot, logs a stack overflow ("Maximum call stack") or draws an
empty body (no visible text, no image, a flat screenshot) gets a RED line naming the screen, its owner and the first
error line: fix it first.
A route with a `:param` (`/records/:id`) is shot at a concrete URL: a page of the same record shape the newest reach
walk opened, else the route filled with record ids from /__bench/state (the collection its previous segment names)
until one draws a page; with neither it is refused, naming what was tried.
Read all the sheets in ONE message, then fix every difference you see (missing panels, tabs, columns, controls,
wrong layout, colours, density), worst score first. Re-run it after a change to the look.

--pair (with --screens; the per-screen loop's Shoot step, references/screen-loop.md): per screen, the recording frame
and the clone side by side at full size (1280x720 each), the frame chosen as the screen's key frame that looks most
like the clone, in clone/private/compare/pair_<sid>.jpg, plus frame_spec's measured differences (bands, panels,
colours, sizes, biggest first), printed and in pair_<sid>.txt. Its score updates that screen's row in scores.json.
It also compares the first horizontal band at the top (a header or app bar: a band whose fill differs from the body's
by more than BAND_DE, at most BAND_MAX of the height) of the key frame with the clone's (when that frame shows none,
the first of the screen's other key frames that does: a scrolled frame starts below the header): `RED band <sid>:
frame <h>px <hex> top band, clone none` when the clone lacks it, the reverse when only the clone draws one, and the
same line with the clone's band when its height differs by more than max(8 px, 25%) or its fill by more than BAND_TOL a channel (one
step of the look score's coarse colour). A clone band equal to a top band key frames of 2 or more screens show is the
recorded chrome, and then only a missing band is a fault (a frame whose top differs starts below the header). A key frame showing a
dialog over a dimmed page, or recorded scrolled below the top (content cut by the top edge), says nothing about the
band and is passed over; when no key frame of the screen is left, or the clone shows a dialog, the line is `band <sid>:
not compared (<why>)`, never a RED. When 2 or more screens of
one run share a band fault, it is one `RED shell band: ...` line instead: app-wide chrome lives in the shared shell,
fixed once.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import time
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from quick_check import free_port, run_note, wait_up  # noqa: E402

KEY = re.compile(r"^### (s\d+)\b.*?key frames ([^,\s]+)", re.M)
W, H = 800, 450  # two side by side stay under the ~1568 px a Read is shown at (1280 wide pairs are downscaled to <=2000 px anyway, and the score below is calibrated at 800x450)
# Calibrated on complete builds and the bare template scaffolded onto the same screens:
# the template's screens score 0.04-0.13 (0.22-0.58 on the four blank or loading frames), screens a build mapped to
# the wrong page (a search page for a record tab, a sign-in page for another site) 0.08-0.14, and
# every screen that shows the recorded page 0.22-0.70, pages drawn plain white lowest.
LOOK_BELOW = 0.2
# A stub: a screen whose recording shows at least STUB_MIN_STRINGS interface strings, while its rendered page shows
# under STUB_BELOW of them or draws under STUB_MIN_ELEMENTS visible elements. Template screens: 0-4% and 4 or 24
# elements; the same wrong-page screens 0-10%; real screens 20-100% (a plain-text clinical note 23%, a
# letter 20%) and 14+ elements. Blank and loading frames list 0-1 strings, so they never count.
STUB_BELOW, STUB_MIN_ELEMENTS, STUB_MIN_STRINGS = 0.15, 10, 5
GRID = (32, 18)


def screens(root: Path) -> list[tuple[str, str]]:
    out = []
    p = root / "clone" / "trace" / "screens.md"
    for ln in (p.read_text().splitlines() if p.is_file() else []):
        parts = [x.strip() for x in ln.split("|")]
        # the brief's screen id as the id ("s002 | /") or anywhere on the line ("worklist | / | Patient Lists, s002"):
        # builds name their screens either way, and an id-only match found no lines, so the look step never ran
        sid = parts[0] if parts and re.fullmatch(r"s\d+", parts[0]) else next(iter(re.findall(r"\b(s\d{3})\b", ln)), None)
        if len(parts) >= 2 and sid and parts[1].startswith("/"):
            out.append((sid, parts[1]))
    return out


def key_frames(root: Path) -> dict[str, Path]:
    from brief import brief_text  # noqa: PLC0415 - the index and the screen-type files
    return {sid: root / "clone" / "frames" / f"{fr}.jpg" for sid, fr in KEY.findall(brief_text(root))}


PAGE = """() => {
  const skip = new Set(['SCRIPT', 'STYLE', 'LINK', 'META', 'NOSCRIPT', 'TEMPLATE', 'BR', 'HEAD', 'TITLE']);
  let n = 0;
  for (const el of document.body.querySelectorAll('*')) {
    if (skip.has(el.tagName)) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none') continue;
    n++;
  }
  const extra = [];
  for (const el of document.body.querySelectorAll('[placeholder], [aria-label], [title], input[type=button], ' +
                                                  'input[type=submit], input[value], option')) {
    for (const k of ['placeholder', 'aria-label', 'title', 'value']) if (el.getAttribute(k)) extra.push(el.getAttribute(k));
    if (el.tagName === 'OPTION') extra.push(el.textContent);
  }
  // an empty body (no visible text, no image, no control) is a screen that drew nothing
  const media = [...document.body.querySelectorAll('img, svg, canvas, video, picture, object, embed, iframe, input, ' +
                                                   'select, textarea, button')].some(el => {
    const r = el.getBoundingClientRect();
    return r.width >= 1 && r.height >= 1 && getComputedStyle(el).visibility !== 'hidden';
  });
  return {text: document.body.innerText + ' | ' + extra.join(' | '), elements: n,
          blank: !document.body.innerText.trim() && !media};
}"""


def _first_line(text: str) -> str:
    return next((x.strip() for x in str(text).splitlines() if x.strip()), "(no message)")[:200]


def owner_of(root: Path | None, sid: str) -> str:
    """The file and units that own a screen (fanout's groups.json and the brief's types), else the lead."""
    try:
        groups = json.loads((root / "clone" / "private" / "fanout" / "groups.json").read_text())
        from fanout import types_of  # noqa: PLC0415
        types = types_of(root)
        for g, ts in sorted(groups.items()):
            if any(sid in (types.get(t) or {}).get("screens", []) for t in ts):
                return f"app/screens/{g}.js (units build-{g} and fix-{g})"
    except Exception:  # noqa: BLE001 - no fanout (a solo build) or an unreadable brief: the lead owns it
        pass
    return "the lead"


def page_faults(root: Path | None, items: list[tuple[str, str]], shots: dict) -> list[str]:
    """One RED line per screen whose page threw an uncaught error while it was shot, logged a stack
    overflow to the console, or drew an empty body. Such a screen shows an agent nothing (a view that renders itself
    forever, a route that throws), and the look score alone read it as a low look to fix later."""
    lines = []
    for sid, route in items:
        s = shots.get(sid)
        if not isinstance(s, dict):
            continue
        thrown = s.get("thrown") or []
        overflow = [x for x in s.get("console_errors") or [] if "Maximum call stack" in x]
        seen = "An agent sees this screen blank or half drawn"
        if thrown or overflow:
            what = (f"threw an uncaught error while drawing: {_first_line(thrown[0])}" if thrown
                    else f"logged a stack overflow while drawing: {_first_line(overflow[0])}")
            fix = ("find the throw in the screen's code (a view that renders itself or calls itself, a value read "
                   "before it exists), fix it")
            if thrown and not s.get("blank"):  # the screen drew, then something threw (often a fetch)
                what = (f"threw an uncaught error after drawing {s.get('elements', 0)} visible elements: "
                        f"{_first_line(thrown[0])}")
                fix = ("find the code that throws (often a fetch of a route the server does not serve, or a view "
                       "that reads a value before it exists), fix it")
                seen = "Whatever that code should draw or do is missing for an agent"
        elif s.get("blank"):
            what = "drew an empty body (no visible text, no image, no control)"
            fix = "make the route render its screen (the route table, the screen's render function, the console)"
        else:
            continue
        lines.append(f"RED {sid} {route}: the page {what}. Owner: {owner_of(root, sid)}. {seen}: {fix}, then "
                     f"re-shoot with compare_sheet.py --screens {sid} --pair.")
    return lines


def shoot(base: str, items: list[tuple[str, str]], out: Path, root: Path | None = None) -> dict[str, dict | str]:
    """Each screen's render after a fresh reset: {"png", "text" (what the page shows, labels and placeholders
    included), "elements" (visible elements)}, or why it would not open. Screens that share a route share one render.
    A screen that sends the signed-out visitor to a sign-in page is signed into as reach signs in (the text root's
    golden paths type, else `reach`) and opened again: one build scored its sign-in page as a form page, a stub.
    Also "blank" (an empty body), "thrown" (uncaught page errors) and "console_errors" (console errors), the
    facts page_faults reads, and "url" (the URL shot: a `:param` route is shot at a concrete URL, _shoot_param)."""
    from playwright.sync_api import sync_playwright
    from reach import golden_fills  # noqa: PLC0415
    import os
    fills = golden_fills(root)
    shots: dict[str, dict | str] = {}
    by_route: dict[str, dict | str] = {}
    probe: dict = {}  # the app's page for an unknown route, shot once when a :param route needs it
    with sync_playwright() as pw:
        exe = os.environ.get("PW_EXE")
        browser = pw.chromium.launch(**({"executable_path": exe} if exe else {}))
        for sid, route in items:
            if route in by_route:
                shots[sid] = by_route[route]
                continue
            if is_param(route):
                try:  # a route that fails to resolve is one refusal, never the whole sheet
                    shots[sid] = _shoot_param(browser, base, sid, route, out, fills, root, probe)
                except Exception as e:  # noqa: BLE001
                    first = str(e).splitlines()[0][:100] if str(e) else ""
                    shots[sid] = f"{PARAM_REFUSED}: {type(e).__name__}: {first}"
            else:
                try:
                    shots[sid] = _shoot_one(browser, base, sid, route, out, fills)
                except Exception as e:  # noqa: BLE001 - a screen that will not open is reported, not fatal
                    shots[sid] = f"{type(e).__name__}: {str(e).splitlines()[0][:100]}"
            by_route[route] = shots[sid]
        browser.close()
    return shots


def _shoot_one(browser, base: str, sid: str, route: str, out: Path, fills: dict) -> dict:
    """One screen's render after a fresh reset (shoot's facts); raises when the page will not open."""
    from reach import has_password, norm, sign_in  # noqa: PLC0415
    urllib.request.urlopen(urllib.request.Request(base + "/__bench/reset", data=b"{}", method="POST",
                           headers={"Content-Type": "application/json"}), timeout=30).read()
    ctx = browser.new_context(viewport={"width": 1280, "height": 720})
    try:  # a screen that throws still closes its context: later screens must not pile up pages
        page = ctx.new_page()
        thrown, console = [], []  # what the page threw or logged as an error while shot
        # bound per screen: the lists are rebound for each screen
        page.on("pageerror", lambda e, t=thrown: t.append(
            f"{getattr(e, 'name', '') or 'Error'}: {getattr(e, 'message', '') or e}"))
        page.on("console", lambda m, c=console: c.append(m.text) if m.type == "error" else None)
        for _ in range(2):
            resp = page.goto(base + route, wait_until="load", timeout=15000)
            try:
                page.wait_for_load_state("networkidle", timeout=3000)
            except Exception:  # noqa: BLE001 - a page that keeps polling never idles: take it as drawn
                pass
            if norm(page.url) == norm(base + route) or not has_password(page) or not sign_in(page, fills):
                break
        page.wait_for_timeout(300)
        landed, status = page.url, (resp.status if resp is not None else 0)
        p = out / f"clone_{sid}.png"
        page.screenshot(path=str(p))
        facts = page.evaluate(PAGE)
        # the DOM check cannot see shadow-DOM text, CSS-only drawing, ::before text or an
        # aria-label icon, so a screen is blank only if the shot just taken is flat as well
        if facts.get("blank"):
            lo, hi = Image.open(p).convert("L").getextrema()
            facts["blank"] = hi - lo < 8
    finally:
        ctx.close()
    return {"png": p, "text": facts["text"], "elements": int(facts["elements"]), "url": route,
            "blank": bool(facts.get("blank")), "thrown": thrown, "console_errors": console,
            "landed": landed, "status": status}


PARAM_REFUSED = "route has a :param that could not be resolved"
PARAM_TRIES = 8   # record ids tried per route from /__bench/state
REACH_TRIES = 5   # reach-walk URLs tried per route (each try is a reset and a page load)
NOT_FOUND_PROBE = "/__compare_sheet_no_such_route__"


def is_param(route: str) -> bool:
    """A route with a `:name` path segment (/records/:id); a ':' elsewhere (?at=10:30, http://host:port) is none."""
    return any(x.startswith(":") for x in urllib.parse.urlsplit(route).path.split("/")) and "://" not in route


def reach_urls(root: Path | None) -> list[str]:
    """Every page the newest reach walk log lists (its `page N <url>:` and `new:` entries), first seen first."""
    logs = sorted((root / "clone" / "evidence").glob("reach-*.log"), key=lambda f: f.stat().st_mtime) if root else []
    for f in reversed(logs):
        urls = []
        for ln in f.read_text(errors="replace").splitlines():
            m = re.match(r"page \d+ (/\S*): .*?new: (.*)$", ln)
            if m:
                urls += [m.group(1)] + [x.strip() for x in m.group(2).split(",") if x.strip().startswith("/")]
        if urls:
            return list(dict.fromkeys(urls))
    return []


IDKEY = re.compile(r"(?i:(^|_)(id|key|slug|uuid))$|[a-z](Id|ID|Key)$")  # never a phone_number, a date, a code


def _ids(v) -> list[str]:
    """The record ids a state value holds: a list of records (each one's id-like field), a list of plain values, or a
    map keyed by id."""
    out = []
    if isinstance(v, dict):
        recs = [x for x in v.values() if isinstance(x, dict)]
        out = _ids(recs) if recs and len(recs) == len(v) and _ids(recs) else [str(k) for k in v]
    elif isinstance(v, list):
        for x in v:
            if isinstance(x, dict):
                k = next((k for k in x if k == "id"), None) or next((k for k in x if IDKEY.search(k)), None)
                if k is not None and isinstance(x[k], (str, int)) and not isinstance(x[k], bool):
                    out.append(str(x[k]))
    return list(dict.fromkeys(out))


def state_ids(state, segment: str) -> list[str]:
    """Record ids for a `:param` that follows `segment`: the id-like fields of the collection the state names like it
    (records, record), searched at any depth; none when no such collection holds one (never another field's value)."""
    names = {segment.lower(), segment.lower().rstrip("s"), segment.lower() + "s", segment.lower() + "es"}
    stack = [state]
    while stack:
        v = stack.pop(0)
        if isinstance(v, dict):
            for k, x in v.items():
                if k.lower() in names and (ids := _ids(x)):
                    return ids
                stack.append(x)
        elif isinstance(v, list):
            stack.extend(v)
    return []


def param_urls(base: str, route: str, root: Path | None) -> tuple[list[str], list[str], str]:
    """Concrete URLs for a `:param` route, to try in order: (the URLs the reach walk saw with the route's record
    shape, URLs filled with record ids from /__bench/state, why the state gave none ("" when it did))."""
    from reach import route_key  # noqa: PLC0415
    want = route_key(base + route)
    seen = [u for u in reach_urls(root) if route_key(base + u) == want][:REACH_TRIES]
    path, _, rest = route.partition("?")
    segs = path.split("/")
    try:
        req = urllib.request.Request(base + "/__bench/state", headers={"X-Bench": "1"})  # the contract's checks header
        state = json.loads(urllib.request.urlopen(req, timeout=10).read() or b"null")
        why = ""
    except Exception as e:  # noqa: BLE001 - no state route: only the reach walk's URLs are tried
        state, why = None, f"/__bench/state did not answer ({type(e).__name__})"
    cands = {k: state_ids(state, segs[k - 1] if k else "") for k, x in enumerate(segs) if x.startswith(":")}
    if not cands:
        return seen, [], "the route has no :param path segment"
    if not why and not all(cands.values()):
        why = "/__bench/state holds no record ids (an id field of the collection named like the segment before) for " \
            + ", ".join("/".join(segs[max(k - 1, 0):k + 1]) for k, c in cands.items() if not c)
    tried = []
    if not why:
        for i in range(min(PARAM_TRIES, max(len(c) for c in cands.values()))):
            filled = [cands[k][min(i, len(cands[k]) - 1)] if k in cands else x for k, x in enumerate(segs)]
            tried.append("/".join(urllib.parse.quote(x, safe="") if k in cands else x for k, x in enumerate(filled))
                         + (f"?{rest}" if rest else ""))
    return seen, list(dict.fromkeys(tried)), why


def _page(url: str) -> str:
    """Path plus hash route of a URL, queries dropped: a hash-routed app's bounce to #/login is a move, while an
    in-page anchor or tab hash (#summary, written on load by a path-routed app) is not part of the page."""
    u = urllib.parse.urlsplit(url)
    frag = u.fragment.split("?")[0]
    route = frag.lstrip("!").rstrip("/") if frag.lstrip("!").startswith("/") else ""
    return (u.path.rstrip("/") or "/") + (f"#{route}" if route else "")


def _shoot_param(browser, base: str, sid: str, route: str, out: Path, fills: dict, root: Path | None,
                 probe: dict | None = None) -> dict | str:
    """A `:param` route (screens.md lines often name a record page `/x/:id`): shot at the first concrete URL that draws
    a page, from the reach walk's pages of the same record shape, then from record ids in /__bench/state; refused,
    naming both attempts, when none does. A page counts only when it is not the app's not-found or error page (an
    HTTP error, or the text an unknown route shows) and did not redirect to another screen."""
    from reach import route_key  # noqa: PLC0415
    seen, filled, why = param_urls(base, route, root)
    failed, probe = [], {} if probe is None else probe
    for url in seen + filled:
        try:
            shot = _shoot_one(browser, base, sid, url, out, fills)
            if "text" not in probe and not shot["blank"]:
                try:
                    probe["text"] = _shoot_one(browser, base, sid + "_notfound", NOT_FOUND_PROBE, out, fills)["text"]
                except Exception:  # noqa: BLE001 - no probe: HTTP status and redirects still checked
                    probe["text"] = None
        except Exception as e:  # noqa: BLE001 - try the next URL
            failed.append(f"{url} ({type(e).__name__})")
            continue
        if shot["blank"]:
            failed.append(f"{url} (empty page)")
        elif shot.get("status", 0) >= 400 or (probe.get("text") and shot["text"] == probe["text"]):
            failed.append(f"{url} (not-found or error page)")
        elif _page(shot.get("landed") or base + url) != _page(base + url):   # moved off the page it asked for (a
            # query the app adds on load, or a slug route_key would read differently, is not a redirect)
            failed.append(f"{url} (redirected to {_page(shot['landed'])})")
        else:
            return shot
    from_reach = (f"the reach walk's pages of this shape ({', '.join(seen)})" if seen else
                  "no page the reach walk saw (clone/evidence/reach-*.log) has this record shape")
    from_state = why or f"record ids from /__bench/state ({', '.join(filled)})"
    return (f"{PARAM_REFUSED}: tried {from_reach}; {from_state}"
            + (f"; none drew a page: {'; '.join(failed)}" if failed else "")
            + ". Write a concrete URL a seeded record makes valid in clone/trace/screens.md")


def tile(path: Path | None) -> Image.Image:
    if path is None or not Path(path).is_file():
        im = Image.new("RGB", (W, H), "white")
        ImageDraw.Draw(im).text((20, H // 2), "(missing)", fill="red")
        return im
    return Image.open(path).convert("RGB").resize((W, H))


def _features(path: Path) -> tuple[list[float], dict, float]:
    """Edge density per GRID cell, and the share of each coarse colour (8 levels a channel) that is not near-white."""
    im = Image.open(path).convert("RGB").resize((320, 180), Image.BOX)
    edges = list(im.convert("L").filter(ImageFilter.FIND_EDGES).resize(GRID, Image.BOX).getdata())
    hist: dict = {}
    for r, g, b in im.getdata():
        if r < 224 or g < 224 or b < 224:
            k = (r >> 5, g >> 5, b >> 5)
            hist[k] = hist.get(k, 0) + 1
    n = 320 * 180
    return edges, {k: v / n for k, v in hist.items()}, sum(hist.values()) / n


def similarity(recording: Path, clone: Path, text: float | None = None) -> dict:
    """Look score of a clone render against its recorded key frame, each part 0-1: layout = weighted Jaccard of the
    two edge grids (an empty page against a dense one scores near 0); colour = the coloured area both paint in the same
    coarse colour, over the larger coloured area (1 when both are near-white); text = rendered recorded text, when
    known. `look` is their mean."""
    ea, ha, ia = _features(recording)
    eb, hb, ib = _features(clone)
    hi = sum(max(x, y) for x, y in zip(ea, eb))
    layout = sum(min(x, y) for x, y in zip(ea, eb)) / hi if hi else 1.0
    colour = sum(min(v, hb.get(k, 0)) for k, v in ha.items()) / max(ia, ib) if max(ia, ib) > 0.005 else 1.0
    parts = [layout, colour] + ([text] if text is not None else [])
    return {"layout": round(layout, 3), "colour": round(colour, 3), "text": None if text is None else round(text, 3),
            "look": round(sum(parts) / len(parts), 3)}


def score_screens(root: Path, items: list[tuple[str, str]], shots: dict, frames: dict | None = None) -> dict[str, dict]:
    """Per screen: rendered text coverage and elements (stub: why it is one, else None) and its look score (None
    without a recorded key frame). `frames` (sid -> frame) overrides the first key frame (--pair: the best one)."""
    from text_coverage import record_terms, rendered, wanted  # noqa: PLC0415
    want, out = wanted(root / "clone" / "private" / "packets", record_terms(root)), {}
    frames = {**key_frames(root), **(frames or {})}
    for sid, route in items:
        shot = shots.get(sid)
        if not isinstance(shot, dict):
            out[sid] = {"route": route, "stub": f"does not open ({shot})", "look": None}
            continue
        cov = rendered(want.get(sid, []), shot["text"])
        row = {"route": route, "elements": shot["elements"], "text": cov["coverage"], "strings": cov["total"],
               "missing": cov["missing"], "stub": None, "look": None}
        if cov["total"] >= STUB_MIN_STRINGS and (cov["coverage"] < STUB_BELOW or shot["elements"] < STUB_MIN_ELEMENTS):
            row["stub"] = (f"shows {cov['total'] - len(cov['missing'])}/{cov['total']} of its recorded interface "
                           f"strings in {shot['elements']} elements")
        fr = frames.get(sid)
        if fr is not None and fr.is_file():
            # under STUB_MIN_STRINGS strings the text share says little (a loading frame): layout and colour decide
            row.update(similarity(fr, shot["png"], cov["coverage"] if cov["total"] >= STUB_MIN_STRINGS else None))
            row["frame"] = f"{fr.parent.name}/{fr.stem}"   # the key frame this look was scored against
        out[sid] = row
    return out


def all_key_frames(root: Path) -> dict[str, list[Path]]:
    """sid -> every key frame the brief lists for it, in order (key_frames keeps only the first)."""
    from ceilings import key_frames as names  # noqa: PLC0415
    return {sid: [root / "clone" / "frames" / f"{n}.jpg" for n in ns] for sid, ns in names(root).items()}


def best_frame(frames: list[Path], png: Path) -> Path | None:
    """The key frame that looks most like the clone's render (layout and colour), first on a tie: a screen recorded in
    several states is compared with the state the clone shows."""
    have = [f for f in frames if f.is_file()]
    if not have:
        return None
    return max(have, key=lambda f: (similarity(f, png)["look"], -have.index(f)))


PW, PH, LABEL = 1280, 720, 28
BAND_MAX = 0.25   # a first band taller than this share of the screen is a page region, not app chrome
BAND_DE = 10.0    # CIE76 dE from the body's fill above which the first band is a drawn band (a header, an app bar)
BAND_TOL = 32     # per channel: one step of the 8-level coarse colour the look score compares
BAND_GROUP = 2    # screens sharing one band fault in a run: one shell line
DIM_L = 20.0      # CIE L by which a dialog is lighter than the dimmed page beside it (a 30-50% black overlay: 27-46)


def _pixels(img):
    import numpy as np  # noqa: PLC0415
    im = (img if isinstance(img, Image.Image) else Image.open(img)).convert("RGB")
    return np.asarray(im.resize((PW, PH), Image.LANCZOS) if im.size != (PW, PH) else im)


def top_band(img) -> tuple[int, str] | None:
    """(height px, fill hex) of the band a 1280x720 screen draws first at y 0, when its fill differs from the body's
    (the tallest band) by more than BAND_DE and it is at most BAND_MAX of the height; None when the page has none."""
    import frame_spec as fsp  # noqa: PLC0415
    a = _pixels(img)
    bands, _ = fsp._split(fsp._runs([fsp._mode(a[y]) for y in range(PH)]))
    # video compression splits one header into runs a few dE apart: runs within DE_SAME of the first are one band
    while len(bands) > 2 and fsp.de(bands[0][2], bands[1][2]) <= fsp.DE_SAME:
        bands = [(bands[0][0], bands[1][1], bands[0][2])] + bands[2:]
    if len(bands) < 2:
        return None
    y0, y1, bg = bands[0]
    body = max(bands[1:], key=lambda b: b[1] - b[0])
    if y0 != 0 or y1 - y0 > BAND_MAX * PH or body[1] - body[0] < y1 - y0 or fsp.de(bg, body[2]) <= BAND_DE:
        return None
    return y1 - y0, fsp.hexc(bg)


def dialog_open(img) -> bool:
    """A dialog open over a dimmed page: the middle of the screen (x 40-60%, y 40-60%) is lighter by DIM_L or more
    (CIE L) than both edge strips (x 0-4% and 96-100%) on the same rows. The band above a dialog is the dimmed page,
    and its height follows where the dialog sits, so it says nothing about the app's chrome."""
    import frame_spec as fsp  # noqa: PLC0415
    a = _pixels(img)
    rows = a[int(0.4 * PH):int(0.6 * PH)]
    lum = lambda px: float(fsp._lab(px.reshape(-1, 3))[:, 0].mean())  # noqa: E731
    mid = lum(rows[:, int(0.4 * PW):int(0.6 * PW)])
    return all(mid - lum(e) >= DIM_L for e in (rows[:, :int(0.04 * PW)], rows[:, int(0.96 * PW):]))


def scrolled(img) -> bool:
    """Recorded scrolled away from the top: ink (text or icons, frame_spec's DE_INK from the row's fill) across 1% or
    more of the width in the first 3 rows, i.e. content cut by the top edge. A page at its top starts with a band or
    a margin."""
    import numpy as np  # noqa: PLC0415
    import frame_spec as fsp  # noqa: PLC0415
    a = _pixels(img)
    for y in range(3):
        ink = np.linalg.norm(fsp._lab(a[y]) - fsp._lab(fsp._mode(a[y])), axis=-1) > fsp.DE_INK
        if ink.mean() >= 0.01:
            return True
    return False


def frame_band(img) -> tuple | None | str:
    """top_band of a recorded frame, or why it cannot say (a dialog open, or scrolled below the top)."""
    if dialog_open(img):
        return "a dialog is open over the page"
    if scrolled(img):
        return "recorded scrolled below the page top"
    return top_band(img)


def band_fault(frame: tuple | None, clone: tuple | None, known: list | tuple = ()) -> str:
    """'' when the clone's top band matches the screen's recorded one, else the fault: lack, extra, height or fill.
    `known`: the top bands the recording shows on 2 or more screens (chrome_bands). A clone band matching one of them
    is the app's chrome as recorded, and a frame whose top differs is a scrolled or other state of the page (its top cut off), so only a
    missing band is a fault then."""
    if clone and any(k and not band_fault(k, clone) for k in known):
        return ""
    if not frame and not clone:
        return ""
    if not clone:
        return "lack"
    if not frame:
        return "extra"
    (fh, fc), (ch, cc) = frame, clone
    if abs(fh - ch) > max(8, 0.25 * fh):
        return "height"
    rgb = [tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in (fc, cc)]
    return "fill" if max(abs(x - y) for x, y in zip(*rgb)) > BAND_TOL else ""


SHELL_BAND = {
    "lack": "lack the app-wide top band the frames show: add it to the shared shell",
    "extra": "draw a top band the frames do not show: remove it from the shared shell",
    "height": "draw the app-wide top band at another height than the frames show: fix it once in the shared shell",
    "fill": "draw the app-wide top band in another colour than the frames show: fix it once in the shared shell",
}


def screen_band(frames: list[Path]) -> tuple | None | str:
    """The screen's recorded top band: that of the first of its readable key frames (the closest to the clone first)
    that shows one; None when every frame is readable and none shows a band; else why not (a frame shows a dialog or
    starts scrolled below the top: the band is not compared). A scrolled frame starts below the header, so a screen
    recorded scrolled and at the top has the band; one recorded only scrolled has frames whose content starts a few
    px down without a cut line, which read like a page with no band, so one scrolled frame stands for all of them."""
    why = ""
    for f in frames:
        if f is None or not Path(f).is_file():
            continue
        b = frame_band(f)
        if isinstance(b, str):
            why = why or b
        elif b:
            return b
    return why or None


def chrome_bands(every: dict[str, list[Path]]) -> list[tuple]:
    """The top bands the recording shows on 2 or more screens (each matched within band_fault's tolerance by a band of
    another screen): app-wide chrome. A band one screen alone shows is a state of that page, not chrome."""
    seen = [(sid, b) for sid, fs in every.items() for f in fs if f.is_file() and isinstance(b := frame_band(f), tuple)]
    return [b for sid, b in seen if any(o != sid and not band_fault(b, ob) for o, ob in seen)]


def band_lines(found: dict[str, tuple], known: list | tuple = ()) -> list[str]:
    """RED lines for {sid: (recorded band, clone band)}: one per screen, or one shell line for a fault BAND_GROUP or
    more screens share. `known` as in band_fault."""
    by: dict[str, list[str]] = {}
    out = []
    for sid, (f, c) in found.items():
        if isinstance(f, str):   # nothing to compare: say so, never a RED
            out.append(f"band {sid}: not compared ({f})")
        elif k := band_fault(f, c, known):
            by.setdefault(k, []).append(sid)
    for k, sids in by.items():
        if len(sids) >= BAND_GROUP:
            out.append(f"RED shell band: {len(sids)} screens {SHELL_BAND[k]} ({', '.join(sids)})")
            continue
        for sid in sids:
            f, c = found[sid]
            out.append(f"RED band {sid}: frame {f'{f[0]}px {f[1]} top band' if f else 'none'}, clone "
                       f"{f'{c[0]}px {c[1]}' + ('' if f else ' top band') if c else 'none'}: match the recording's "
                       "top band (height and fill)")
    return out


def write_pair(root: Path, sid: str, route: str, frame: Path | None, png: Path | None, look: float | None,
               diffs: list[str]) -> Path:
    """clone/private/compare/pair_<sid>.jpg: recording left, clone right, each at 1280x720; pair_<sid>.txt: the
    differences. Both git-ignored (the recording side shows real data)."""
    out = root / "clone" / "private" / "compare"
    out.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (2 * PW, PH + LABEL), "white")
    d = ImageDraw.Draw(im)
    for x, path in ((0, frame), (PW, png)):
        if path is not None and Path(path).is_file():
            im.paste(Image.open(path).convert("RGB").resize((PW, PH), Image.LANCZOS), (x, LABEL))
        else:
            d.text((x + 20, LABEL + PH // 2), "(missing)", fill="red")
    d.text((6, 7), f"{sid} recording {frame.parent.name + '/' + frame.stem if frame else '(no key frame)'}", fill="black")
    d.text((PW + 6, 7), f"{sid} clone {route}" + (f"  look {look:.2f}" if look is not None else ""), fill="black")
    d.line([(PW, 0), (PW, PH + LABEL)], fill="red", width=2)
    p = out / f"pair_{sid}.jpg"
    im.save(p, quality=90)
    (out / f"pair_{sid}.txt").write_text("".join(f"- {x}\n" for x in diffs) or "- (frame_spec found no difference)\n")
    return p


def save_scores(root: Path, scores: dict, merge: bool) -> None:
    """scores.json; a run on some screens (--screens, --pair) updates their rows and keeps the others' (scoreboard.py
    reads every screen's row from it)."""
    p = root / "clone" / "private" / "compare" / "scores.json"
    old = {}
    if merge and p.is_file():
        try:
            old = json.loads(p.read_text())
        except ValueError:
            old = {}
    rows = {sid: {k: v for k, v in r.items() if k != "missing"} for sid, r in scores.items()}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({**(old if isinstance(old, dict) else {}), **rows}, indent=1))


def best_frames(root: Path, items: list[tuple[str, str]], shots: dict) -> dict[str, Path]:
    """sid -> the key frame that looks most like the clone's render: the one look rule of --pair and the full run
    (scoring the first key frame in one and the best in the other would give one screen two looks)."""
    every, best = all_key_frames(root), {}
    for sid, _ in items:
        s = shots.get(sid)
        if isinstance(s, dict) and every.get(sid):
            b = best_frame(every[sid], s["png"])
            if b is not None:
                best[sid] = b
    return best


def pair(root: Path, items: list[tuple[str, str]], shots: dict) -> list[str]:
    """--pair: the full-size pair and frame_spec's differences per screen; the printed lines."""
    import frame_spec  # noqa: PLC0415
    every, best = all_key_frames(root), best_frames(root, items, shots)
    scores = score_screens(root, items, shots, best)
    save_scores(root, scores, merge=True)
    lines, bands = [], {}
    for sid, route in items:
        s, fr, look = shots.get(sid), best.get(sid), (scores.get(sid) or {}).get("look")
        png = s["png"] if isinstance(s, dict) else None
        diffs = frame_spec.compare(fr, png)["differences"] if fr is not None and png is not None else []
        if fr is not None and png is not None:
            rec = screen_band([fr, *every.get(sid, [])])
            bands[sid] = (rec, None) if isinstance(rec, str) else \
                ("the clone shows a dialog over the page", None) if dialog_open(png) else (rec, top_band(png))
        p = write_pair(root, sid, route, fr, png, look, diffs)
        n = len(every.get(sid, []))
        lines.append(f"{sid}: {p.relative_to(root)} (recording left, clone right, 1280x720 each; "
                     + (f"key frame {fr.parent.name}/{fr.stem}, the closest of {n}" if fr else "no key frame on disk")
                     + (f"; look {look:.2f}" if look is not None else "")
                     + ("" if png else f"; the clone did not open: {s}") + ")")
        if diffs:
            lines.append(f"  frame_spec differences, biggest first (also in clone/private/compare/pair_{sid}.txt):")
            lines += [f"  - {x}" for x in diffs]
    blines = band_lines(bands, chrome_bands(every) if bands else [])
    save_bands(root, items, shots, blines)
    lines += blines
    lines.append("Read each pair at full size, then list what differs under ### Structural and ### Detail in "
                 "clone/private/review/<sid>.md (references/screen-loop.md).")
    return lines


BANDS_FILE = "bands.json"   # clone/private/compare/bands.json: per screen, its band RED lines and the app tree shot


def entry_screen(root: Path) -> str:
    """The first screen an agent sees: the screens.md line routed at `/`, else its first line; '' when none. The shell
    brief names it for its --pair run and the shell stop reads that run's bands.json entry for it (it shoots nothing)."""
    items = screens(root)
    return next((sid for sid, r in items if r == "/"), items[0][0] if items else "")


def _shipped(path: str) -> bool:
    """A path whose content draws the app (everything but clone/, notes in .md files and Python bytecode, which
    running server.py writes)."""
    return not (path.startswith("clone/") or path.endswith((".md", ".pyc")) or "__pycache__/" in f"/{path}")


def app_digest(root: Path, rev: str | None = None) -> str:
    """A digest of the app files (_shipped) in commit rev, or with rev None in the working tree as it is now (a
    throwaway index, so the repo's own index is never touched): equal when the tree a --pair shot saw is the tree a
    commit holds, so a shot taken before the commit still answers for it. '' on any error."""
    import hashlib  # noqa: PLC0415
    import shutil  # noqa: PLC0415
    import tempfile  # noqa: PLC0415
    try:
        if rev:
            out = subprocess.run(["git", "ls-tree", "-r", rev], cwd=root, capture_output=True, text=True, timeout=5,
                                 check=True).stdout
            rows = [(ln.split("\t", 1)[1], ln.split()[0], ln.split()[2]) for ln in out.splitlines() if "\t" in ln]
        else:
            idx = subprocess.run(["git", "rev-parse", "--git-path", "index"], cwd=root, capture_output=True, text=True,
                                 timeout=5, check=True).stdout.strip()
            with tempfile.TemporaryDirectory() as d:
                tmp = Path(d) / "index"
                src = Path(idx) if Path(idx).is_absolute() else root / idx
                if src.is_file():
                    shutil.copyfile(src, tmp)
                env = dict(os.environ, GIT_INDEX_FILE=str(tmp))
                subprocess.run(["git", "add", "-A"], cwd=root, env=env, capture_output=True, timeout=10, check=True)
                out = subprocess.run(["git", "ls-files", "-s"], cwd=root, env=env, capture_output=True, text=True,
                                     timeout=5, check=True).stdout
            rows = [(ln.split("\t", 1)[1], ln.split()[0], ln.split()[1]) for ln in out.splitlines() if "\t" in ln]
    except (OSError, subprocess.SubprocessError, IndexError):
        return ""
    body = "\n".join(f"{m} {h} {f}" for f, m, h in sorted(rows) if _shipped(f))
    return hashlib.sha256(body.encode()).hexdigest()


def save_bands(root: Path, items: list[tuple[str, str]], shots: dict, blines: list[str]) -> None:
    """{sid: {"red": [its RED band / RED shell band lines], "app": app_digest of the working tree when shot}} merged
    into clone/private/compare/bands.json, so a stop check reads the band verdict of a commit holding the tree that
    was shot, without shooting again (subagent_stop's shell stop)."""
    app = app_digest(root)
    p = root / "clone" / "private" / "compare" / BANDS_FILE
    try:
        old = json.loads(p.read_text()) if p.is_file() else {}
    except ValueError:
        old = {}
    old = old if isinstance(old, dict) else {}
    for sid, _ in items:
        s = shots.get(sid)
        png = s.get("png") if isinstance(s, dict) else None
        if not png or not Path(png).is_file():
            continue
        red = [ln for ln in blines if ln.startswith(f"RED band {sid}:")
               or (ln.startswith("RED shell band:") and re.search(rf"[(, ]{re.escape(sid)}[,)]", ln))]
        old[sid] = {"red": red, "app": app}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(old, indent=1))


def write_sheets(root: Path, items: list[tuple[str, str]], shots: dict, scores: dict, unreached: set[str] = frozenset(),
                 per: int = 4, merge: bool = False, frames: dict | None = None) -> list[str]:
    """clone/private/compare/sheet_NN.jpg, recording left (the frame each look was scored against) and clone right, and
    scores.json; one line per sheet."""
    out, frames, lines = root / "clone" / "private" / "compare", {**key_frames(root), **(frames or {})}, []
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("sheet_*.jpg"):  # a sheet left from a longer screen list would read as current
        old.unlink()
    for n, i in enumerate(range(0, len(items), per), 1):
        group = items[i:i + per]
        sheet = Image.new("RGB", (2 * W, len(group) * (H + 22)), "white")
        d = ImageDraw.Draw(sheet)
        for k, (sid, route) in enumerate(group):
            y = k * (H + 22)
            look = (scores.get(sid) or {}).get("look")
            d.text((6, y + 4), f"{sid} recording", fill="black")
            d.text((W + 6, y + 4), f"{sid} clone {route}" + (f"  look {look:.2f}" if look is not None else ""),
                   fill="red" if look is not None and look < LOOK_BELOW else "black")
            if sid in unreached:
                d.text((W + 380, y + 4), "NO CLICK FROM / REACHES THIS SCREEN", fill="red")
            sheet.paste(tile(frames.get(sid)), (0, y + 22))
            s = shots.get(sid)
            sheet.paste(tile(s["png"] if isinstance(s, dict) else None), (W, y + 22))
        sheet.save(out / f"sheet_{n:02d}.jpg", quality=85)
        lines.append(f"clone/private/compare/sheet_{n:02d}.jpg: {', '.join(s for s, _ in group)}")
    save_scores(root, scores, merge)
    return lines


def unreached_of(base: str, items: list[tuple[str, str]], seen: set[str]) -> set[str]:
    """Screen ids whose route no click from / reaches. A route matches a reached page exactly or by its record shape
    (reach.route_key: path, query and hash, id-like parts as :id), the rule reach.py's own check uses: a record's
    screen counts as reached when the reach walk opens the same screen of another record."""
    from reach import norm, route_key  # noqa: PLC0415
    keys = {route_key(u) for u in seen}
    return {sid for sid, r in items if norm(base + r) not in seen and route_key(base + r) not in keys}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project")
    ap.add_argument("--per", type=int, default=4)
    ap.add_argument("--screens", default="", help="comma-separated brief screen ids (default: every line of screens.md)")
    ap.add_argument("--pair", action="store_true",
                    help="with --screens: each screen and its closest recorded key frame side by side at full size, "
                         "plus frame_spec's differences")
    a = ap.parse_args(argv)
    root = Path(a.project).resolve()
    cfg = json.loads((root / "clone" / "config.json").read_text())
    contract = json.loads((root / str(cfg.get("contract_file") or "CONTRACT.json")).read_text())
    run_note(root, "compare_sheet", after=4)
    items = screens(root)
    want = {x.strip() for x in a.screens.split(",") if x.strip()}
    if a.pair and not want:
        print("compare_sheet: --pair needs --screens <sid>[,<sid>] (one pair per screen, at full size)")
        return 2
    if want:
        items = [it for it in items if it[0] in want]
    if not items:
        print("compare_sheet: no screen line names a brief screen id: write each line of clone/trace/screens.md as "
              "`s002 | /route | description` (the ids are the brief's ### sNNN headings)")
        return 2
    out = root / "clone" / "private" / "compare"
    out.mkdir(parents=True, exist_ok=True)
    import fcntl  # noqa: PLC0415
    from reach import LOCK_WAIT_S, single_flight  # noqa: PLC0415 - reach's walk lock
    # compares queue on their own lock (one compare at a time: one port, one scores.json writer), so a
    # per-screen compare never waits on a background walk; a full compare
    # also walks, so it still waits on the walk lock; a per-screen compare (--screens) shoots beside a running walk.
    cl = open(out / ".compare.lock", "a+")
    end = time.time() + LOCK_WAIT_S
    while True:
        try:
            fcntl.flock(cl, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.time() > end:
                cl.close()
                print("compare_sheet: another compare of this project still runs; skipped. Run it again when it ends.")
                return 1
            time.sleep(1)
    try:
        lock = None if want else single_flight(root, wait=True)  # a per-screen compare never holds the walk lock
        if lock is None and not want:
            print(f"compare_sheet: a reach walk of this project still runs after {LOCK_WAIT_S:.0f} s of waiting; "
                  "skipped. Run it again when that one ends.")
            return 1
        if lock is None:
            print("compare_sheet: a reach walk of this project runs in the background; shooting these screens beside it",
                  flush=True)
        try:
            return _shoot_and_score(root, a, cfg, contract, items, want, out)
        finally:
            if lock is not None:
                lock.close()
    finally:
        cl.close()


def stop(srv: subprocess.Popen) -> None:
    """Stop a server started with shell=True and start_new_session=True: signal its whole process group, since a shell
    that does not exec into the start command (a wrapper script, npm, some /bin/sh builds) leaves the server holding
    the port after the shell alone is terminated."""
    try:
        os.killpg(srv.pid, signal.SIGTERM)
    except OSError:
        srv.poll()
        return
    end = time.time() + 5
    while time.time() < end:
        srv.poll()  # reap the shell, so only live members keep the group
        try:
            os.killpg(srv.pid, 0)
        except OSError:  # no live member (macOS answers EPERM for a group that holds only an unreaped zombie)
            break
        time.sleep(0.1)
    else:
        try:
            os.killpg(srv.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        srv.wait(5)  # always reap the shell, so no zombie is left behind
    except subprocess.TimeoutExpired:
        srv.kill()
        srv.wait(5)


def _shoot_and_score(root: Path, a, cfg: dict, contract: dict, items: list, want: set, out: Path) -> int:
    port = free_port(cfg)
    base = f"http://127.0.0.1:{port}"
    srv = subprocess.Popen(f"{contract['start']} {port}", shell=True, cwd=root, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        if not wait_up(base, srv):
            print("compare_sheet: the clone did not start with the contract's start command")
            return 1
        shots = shoot(base, items, out, root)
        unreached: set[str] = set()
        if not want:  # the full compare also asks what an agent can reach: it clicks from /, it never types a URL
            from reach import crawl, golden_fills  # noqa: PLC0415
            unreached = unreached_of(base, items, crawl(base, [r for _, r in items], golden_fills(root)))
    finally:
        stop(srv)
    for ln in page_faults(root, items, shots):
        print(ln)
    if a.pair:
        for ln in pair(root, items, shots):
            print(ln)
        return 0
    bad = [f"{sid}: {v}" for sid, v in shots.items() if isinstance(v, str)]
    best = best_frames(root, items, shots)
    scores = score_screens(root, items, shots, best)
    for ln in write_sheets(root, items, shots, scores, unreached, a.per, merge=bool(want), frames=best):
        print(ln)
    for sid, r in sorted(scores.items(), key=lambda kv: (kv[1]["look"] is None, kv[1]["look"] or 0)):
        if r["look"] is not None:
            print(f"{sid} look {r['look']:.2f} (layout {r['layout']:.2f}, colour {r['colour']:.2f}"
                  + (f", text {r['text']:.2f}" if r["text"] is not None else "") + ")"
                  + (" below the bar" if r["look"] < LOOK_BELOW else "") + (f"; stub: {r['stub']}" if r["stub"] else ""))
    # name the worst screens and their sheets, so the build opens them
    worst = [s for s, r in sorted(scores.items(), key=lambda kv: kv[1]["look"] if kv[1]["look"] is not None else 2)
             if r["look"] is not None][:2]
    where = {sid: k // a.per + 1 for k, (sid, _) in enumerate(items)}
    if worst:
        print("Read now, in one message: " + ", ".join(sorted({f"clone/private/compare/sheet_{where[s]:02d}.jpg"
                                                                for s in worst if s in where}))
              + f" (worst: {', '.join(worst)}). The score says where to look; the sheet shows what differs.")
    for b in bad:
        print(f"could not open {b}")
    if not want:
        print(f"reach: {len(items) - len(unreached)}/{len(items)} screens reachable by clicking from /"
              + (f"; link these where the recording does: {', '.join(sorted(unreached))}" if unreached else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
