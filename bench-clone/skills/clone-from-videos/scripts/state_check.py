#!/usr/bin/env python3
"""state_check.py PROJECT --base-url URL: recorded STATES of a listed screen the clone cannot show.

reach.py asks whether a click reaches each screens.md route; a screen's other recorded states (a tab, a dialog's
window) are screens of their own too, and a build can lose recorded screens that reach passes: a dialog's second
tab built as a heading, an editor opening on the wrong tab with the recorded tab an inert span, or the list behind a
dialog reachable only after a submit. Two checks,
from prep's packets (clone/private/packets/<sid>/packet.json: states, each with a key frame) and the frames' OCR
boxes (clone/frames/<video>/ocr_words.json), run on each screens.md route after a reset:

  tab     a row of short labels in a key frame with one label drawn selected (its fill, ink or underline differs
          from its neighbours'): a tab strip. A label selected in a state other than the screen's main state (most
          frames) is a tab the user switched to: on the route, a click on the control with that text must change the
          screen (URL or text). A label selected in the main state is the tab the route opens on: RED when the clone
          marks a different label of the strip selected (aria-selected/aria-current or an on/active/selected/current
          class); when that label repeats a sibling's (or the recorded one is only a heading) the fix is to relabel
          it. In a row of 4+ labels the selected one must differ by fill or underline: ink alone there is a logo.
  window  one state is the other with a dialog over it (the words they share stay put outside one box; inside it
          every word differs). The other state must be one click from the route: a dialog the route draws must
          close (a click, or Escape) onto its window: the dialog's words gone, the window's own words shown and
          the words both share still there; a dialog the recording opens
          over the route's state must open with a click. A window reached with under half (at least a quarter) of
          its recorded words is a WARN "reached but incomplete": the state is there, some of its labels are not.

Prints `RED tab|window <screen> <state> ...` per finding (the label, what the clone does, the fix) and
`RESULT: RED|GREEN`. Without prep packets (a build that did not run prep) it prints `not applicable` and is GREEN.
Labels come from OCR of interface text (personal-data terms and id-shaped strings dropped); a label the clone does
not render at all is left to text coverage.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from text_coverage import found, holds_private, norm, private_terms, worded  # noqa: E402

ID_SHAPED = re.compile(r"\d{4}-\d\d-\d\d|\d{1,2}/\d{1,2}/\d{2,4}|\d{5,}|[A-Z]{2,5}-?\d{4,}")
TAB_GAP = 50      # px between neighbouring tab labels (measured tabs 18-33; a toolbar beside its tabs 58, buttons 76)
TAB_MARGIN = 24   # selection score of the selected label over twice the next one (measured: tab fill 40, tab ink 61)
MAX_CLICKS = 40   # per route for the window check
SELECTED = re.compile(r"(?:^|[\s_-])(?:on|active|selected|current|sel|is-active|is-selected)(?:$|[\s_-])", re.I)


# ---------------------------------------------------------------- the recording side (offline)
def words(root: Path, key_frame: str, private: list[str]) -> list[tuple[str, list[int]]]:
    """A key frame's OCR phrases with boxes, interface text only: (raw text, [x0, y0, x1, y1])."""
    fr = Path(key_frame)
    try:
        data = json.loads((root / fr.parent / "ocr_words.json").read_text())
    except (OSError, ValueError):
        return []
    out = []
    for w in (data.get("frames") or {}).get(fr.stem) or []:
        t = str(w[0]).strip()
        if len(w) >= 5 and worded(t) and "<PD>" not in t and not ID_SHAPED.search(t) and not holds_private(t, private):
            out.append((t, [int(v) for v in w[1:5]]))
    return out


def _median(px: list[tuple]) -> tuple:
    if not px:
        return (255, 255, 255)
    return tuple(sorted(p[i] for p in px)[len(px) // 2] for i in range(3))


def _dist(a, b) -> int:
    return sum(abs(x - y) for x, y in zip(a, b))


def _looks(im, box) -> tuple[tuple, tuple, tuple]:
    """(fill around the label, its ink, the band under it) as RGB."""
    x0, y0, x1, y1 = box
    h, (w_, h_), px = max(6, y1 - y0), im.size, im.load()

    def region(xa, ya, xb, yb):
        return [px[x, y] for x in range(max(0, xa), min(w_, xb), 2) for y in range(max(0, ya), min(h_, yb), 2)]
    fill = _median(region(x0 - 8, y0 - int(h * .7), x0 - 3, y1 + int(h * .7)) +
                   region(x1 + 3, y0 - int(h * .7), x1 + 8, y1 + int(h * .7)))
    txt = region(x0, y0, x1, y1)
    dark = sorted(txt, key=lambda p: -_dist(p, fill))[:max(1, len(txt) // 6)] or [fill]
    ink = tuple(sum(p[i] for p in dark) // len(dark) for i in range(3))
    under = _median(region(x0, y1 + int(h * .5), x1, y1 + h + 2))
    return fill, ink, under


def _row_fill(im, first, last) -> tuple:
    """The background of a label row just left of its first label and right of its last."""
    (w_, h_), px = im.size, im.load()
    ys = range(max(0, first[1]), min(h_, max(first[3], last[3])), 2)
    xs = [x for x in list(range(first[0] - 30, first[0] - 10, 2)) + list(range(last[2] + 10, last[2] + 30, 2))
          if 0 <= x < w_]
    return _median([px[x, y] for x in xs for y in ys])


def _selected(im, run: list, vertical: bool = False) -> str | None:
    """The label of a run drawn unlike the rest (fill, coloured ink, underline), or None when none stands out."""
    y1 = sorted(b[3] for _, b in run)[len(run) // 2]  # one band under a row: a descender moves no label's band
    looks = [_looks(im, [b[0], b[1], b[2], b[3] if vertical else y1]) for _, b in run]
    fill, band = _median([lk[0] for lk in looks]), _median([lk[2] for lk in looks])
    if len(run) == 2:  # the median of two is one of them: the row's own background outside the pair instead
        fill = _row_fill(im, run[0][1], run[1][1])
    # a vertical list's band under a label is the next label; coloured ink alone marks the pick only in a short row
    # (2-3 tabs) or a side list: in a long nav row it is the app's logo (a bold product name)
    inked = vertical or len(run) <= 3
    score = [_dist(f, fill) + (0 if vertical else max(0, _dist(u, band) - 30)) +
             (max(0, max(i) - min(i) - 40) if inked else 0) for f, i, u in looks]
    order = sorted(range(len(run)), key=lambda i: -score[i])
    if len({norm(t) for t, _ in run}) < len(run):
        return None  # a repeated label: a table column with a highlighted row, not tabs
    return run[order[0]][0] if score[order[0]] >= TAB_MARGIN + 2 * score[order[1]] else None


def strips(root: Path, key_frame: str, private: list[str]) -> list[tuple[list[str], str]]:
    """Tab strips in a key frame: [(labels in order, the selected one)]: a row of 2+ short labels (a gap under
    TAB_GAP between neighbours, one height) or a left-aligned column of 3+ at one pitch (a side list of sections or
    folders), kept only where one label is drawn unlike the rest (a lighter or darker fill, coloured ink, an
    underline)."""
    from PIL import Image  # noqa: PLC0415
    ws = [(t, b) for t, b in words(root, key_frame, private) if len(t.split()) <= 3 and len(t) <= 24]
    try:
        im = Image.open(root / key_frame).convert("RGB")
    except OSError:
        return []
    out = []
    rows: list[list] = []
    for t, b in sorted(ws, key=lambda w: (w[1][1] + w[1][3]) / 2):
        cy = (b[1] + b[3]) / 2
        if rows and abs(cy - rows[-1][0]) <= 4:
            rows[-1][1].append((t, b))
        else:
            rows.append([cy, [(t, b)]])
    for _, row in rows:
        row.sort(key=lambda w: w[1][0])
        runs, run = [], []
        for t, b in row:
            if run and (b[0] - run[-1][1][2] > TAB_GAP or abs((b[3] - b[1]) - (run[-1][1][3] - run[-1][1][1])) > 4):
                runs.append(run)
                run = []
            run.append((t, b))
        runs.append(run)
        out += [([t for t, _ in r], sel) for r in runs if len(r) >= 2 and (sel := _selected(im, r))]
    cols: list[list] = []
    for t, b in sorted(ws, key=lambda w: w[1][1]):  # top to bottom: a label 2 px to the right stays in its list
        col = next((c for c in cols if abs(c[0][1][0] - b[0]) <= 6 and 0 < b[1] - c[-1][1][3] <= 2 * (b[3] - b[1])),
                   None)
        (col.append((t, b)) if col else cols.append([(t, b)]))
    even = lambda c: (lambda d: max(d) - min(d) <= 6)([y[1][1] - x[1][1] for x, y in zip(c, c[1:])])  # noqa: E731
    out += [([t for t, _ in c], sel) for c in cols  # a side list's rows sit at one pitch; label/value columns do not
            if len(c) >= 3 and even(c) and (sel := _selected(im, c, vertical=True))]
    return out


def overlay(a: list, b: list, size=(1280, 720)):
    """'route' when state a (the route's) is a dialog over b's window, 'other' when b is a dialog over a, else None;
    with the words both keep in place, a's own and b's own. A dialog: the words the two share (same text within
    40 px) stay outside one box, which every word of one side's own fills and none shared falls in."""
    def same(w, ws):
        return any(norm(t) == norm(w[0]) and abs(x[0] - w[1][0]) <= 40 and abs(x[1] - w[1][1]) <= 40 for t, x in ws)
    kept = [w for w in a if same(w, b)]
    a_own, b_own = [w for w in a if not same(w, b)], [w for w in b if not same(w, a)]
    if len(kept) < 5:
        return None  # another page, not a dialog over it

    def inside(box, r):
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        return r[0] <= x <= r[2] and r[1] <= y <= r[3]
    for which, top, under in (("route", a_own, b_own), ("other", b_own, a_own)):
        if len(top) < 5:
            continue
        k = int(0.05 * len(top))  # a status-bar line that changed with the dialog stays out of its box
        r = tuple(sorted((w[1][i] for w in top), reverse=i >= 2)[k] for i in range(4))
        area = (r[2] - r[0]) * (r[3] - r[1]) / (size[0] * size[1])
        hid = [w for w in under if inside(w[1], r)]
        if (0.1 <= area <= 0.8 and len(hid) >= 3 and len(hid) >= 0.8 * len(under)
                and sum(inside(w[1], r) for w in kept) <= 0.1 * len(kept)):
            return which, kept, a_own, b_own
    return None


def switched(labels: list[str], sel: str, main_strips: list[tuple[list[str], str]]) -> bool:
    """True when the main state's key frame shows the same strip (two or more labels in common) with another label
    selected: the user switched tabs. A strip only one state shows selected (a hovered menu, a pressed button) is
    not."""
    mine = {norm(x) for x in labels}
    return any(len(mine & {norm(x) for x in other}) >= 2 and norm(osel) != norm(sel) for other, osel in main_strips)


def recorded(root: Path) -> list[dict]:
    """Per listed screen with prep states: {sid, route, main, states: [{id, frames, key_frame}]}."""
    from compare_sheet import screens  # noqa: PLC0415
    rows = dict(screens(root))
    out = []
    for f in sorted((root / "clone" / "private" / "packets").glob("*/packet.json")):
        try:
            p = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        sid = p.get("id") or f.parent.name
        sts = [s for s in p.get("states") or [] if s.get("key_frame")]
        if not sts and p.get("key_frames"):
            sts = [{"id": sid, "frames": p.get("frames", 1), "key_frame": p["key_frames"][0].get("path")}]
        if sid in rows and sts and ":" not in rows[sid]:
            out.append({"sid": sid, "route": rows[sid], "states": sts,
                        "main": max(sts, key=lambda s: s.get("frames", 0))["id"]})
    return out


def plan(root: Path) -> list[dict]:
    """What to test on each route, from the recording alone: tabs to open on, tabs to click, dialogs to cross."""
    private = private_terms(root)
    todo = []
    for scr in recorded(root):
        by = {s["id"]: s for s in scr["states"]}
        main = by[scr["main"]]
        tabs = {s["id"]: strips(root, s["key_frame"], private) for s in scr["states"]}
        opens = {sel: labels for labels, sel in tabs[main["id"]]}
        clicks: dict[str, tuple[str, list[str]]] = {}
        moved: set[str] = set()  # states whose difference from the main state a tab switch explains
        for st in scr["states"]:
            for labels, sel in tabs[st["id"]] if st is not main else []:
                if switched(labels, sel, tabs[main["id"]]):
                    moved.add(st["id"])
                    if sel not in opens and sel not in clicks:
                        clicks[sel] = (st["id"], labels)
        a = words(root, main["key_frame"], private)
        windows = []
        for st in scr["states"]:
            if st is not main and st["id"] not in moved and (ov := overlay(a, words(root, st["key_frame"], private))):
                windows.append({"state": st["id"], "dialog": ov[0], "kept": [t for t, _ in ov[1]],
                                "route_own": [t for t, _ in ov[2]], "other_own": [t for t, _ in ov[3]]})
        holders = {sel: [s["id"] for s in scr["states"] if any(x == sel for _, x in tabs[s["id"]])] for sel in opens}
        if opens or clicks or windows:
            todo.append({**scr, "opens": opens, "holders": holders, "clicks": clicks, "windows": windows})
    return todo


# ---------------------------------------------------------------- the clone side
FIND = """(want) => {
  const n = (s) => (s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const sel = /(^|[\\s_-])(on|active|selected|current|sel|is-active|is-selected)($|[\\s_-])/i;
  const out = {};
  let k = 0;
  for (const el of document.body.querySelectorAll('*')) {
    const t = n(el.innerText);
    if (!want.includes(t)) continue;
    if ([...el.children].some((c) => n(c.innerText) === t)) continue;  // the innermost element with the text
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1 || r.top >= innerHeight) continue;
    let marked = false;
    for (let e = el, i = 0; e && i < 3 && e !== document.body; e = e.parentElement, i++) {
      if (i > 0 && n(e.innerText) !== t) break;  // an ancestor holding the other labels marks none of them
      if (e.getAttribute('aria-selected') === 'true' || (e.getAttribute('aria-current') || 'false') !== 'false' ||
          sel.test(e.className && e.className.baseVal === undefined ? e.className : '')) marked = true;
    }
    el.setAttribute('data-sg', String(k));
    (out[t] = out[t] || []).push({k: k++, tag: el.tagName.toLowerCase(), marked});
  }
  return out;
}"""
TEXT = "() => location.href + '\\n' + document.body.innerText"


def _reset(base: str) -> None:
    try:
        urllib.request.urlopen(urllib.request.Request(base + "/__bench/reset", data=b"{}", method="POST",
                               headers={"Content-Type": "application/json"}), timeout=30).read()
    except OSError:
        pass


def _open(page, base: str, route: str, fills) -> None:
    from reach import visit  # noqa: PLC0415
    _reset(base)
    visit(page, base + route, fills)
    page.wait_for_timeout(200)


def _cover(texts: list[str], hay: str) -> float:
    hay = " " + norm(hay) + " "
    return sum(found(t, hay) for t in texts) / len(texts) if texts else 0.0


def _opens(page, base: str, item: dict, fills, el: dict, want: list[str]) -> bool:
    """Does a click on the element change the screen (URL or text)? A screen it changed is opened again after."""
    before = page.evaluate(TEXT)
    try:
        page.click(f"[data-sg='{el['k']}']", timeout=1500, no_wait_after=True)
        page.wait_for_timeout(300)
        changed = page.evaluate(TEXT) != before
    except Exception:  # noqa: BLE001 - covered or re-rendered away: a click cannot open it
        changed = False
    if changed:
        _open(page, base, item["route"], fills)
        page.evaluate(FIND, want)  # tag the elements again for the next click (same order on the same route)
    return changed


def check_tabs(page, base: str, item: dict, fills, say) -> set[str]:
    flagged: set[str] = set()
    want = sorted({norm(x) for labels in list(item["opens"].values()) + [v[1] for v in item["clicks"].values()]
                   for x in labels} - {""})
    _open(page, base, item["route"], fills)
    have = page.evaluate(FIND, want)
    for sel, labels in item["opens"].items():
        mine, others = have.get(norm(sel)), [x for x in labels if x != sel and have.get(norm(x))]
        lit = [x for x in others if any(e["marked"] for e in have[norm(x)])]
        if mine and lit and not any(e["marked"] for e in mine) and not _opens(page, base, item, fills, mine[0], want):
            sts = item["holders"].get(sel) or [item["main"]]
            flagged.update(sts)
            if len(have[norm(lit[0])]) > 1 or re.fullmatch(r"h[1-6]", mine[0]["tag"]):
                # the selected tab carries a sibling's label (or the recorded label is only the page's heading)
                say(f"RED tab {item['sid']} {','.join(sts)}: recorded with the '{sel}' tab selected; on {item['route']}"
                    f" the selected tab reads '{lit[0]}': relabel it '{sel}'")
            else:
                say(f"RED tab {item['sid']} {','.join(sts)}: recorded with the '{sel}' tab selected; {item['route']} "
                    f"opens on '{lit[0]}' and a click on '{sel}' changes nothing: open the route on '{sel}', both "
                    f"working tabs")
    for sel, (st, labels) in item["clicks"].items():
        els = have.get(norm(sel))
        if not els:
            continue  # not rendered at all: text coverage lists it
        if any(e["marked"] for e in els) or _opens(page, base, item, fills, els[0], want):
            continue
        flagged.add(st)
        say(f"RED tab {item['sid']} {st}: the recording switches to the '{sel}' tab; on {item['route']} it is a "
            f"<{els[0]['tag']}> a click does not change: make it a tab that opens {st} (a recorded screen of its own)")
    return flagged


def check_windows(page, base: str, item: dict, fills, say) -> set[str]:
    from reach import CANDIDATES, norm as unorm  # noqa: PLC0415
    flagged: set[str] = set()
    for w in item["windows"]:
        _open(page, base, item["route"], fills)
        start = page.evaluate(TEXT)
        kept = [t for t in w["kept"] if _cover([t], start)]
        dialog = [t for t in w["route_own"] if _cover([t], start)]
        window = w["other_own"]
        if w["dialog"] == "route" and (len(kept) < 3 or len(dialog) < 3):
            continue  # the route does not draw the recorded dialog over its window: the look check's business
        if w["dialog"] == "other" and _cover(window, start) >= 0.5:
            continue  # the dialog's text is already on the route

        was = _cover(window, start)

        def reached(text: str) -> float:
            """How much of the window's own text shows once the dialog is gone, 0 when it left the screen."""
            if _cover(kept, text) < 0.5 or (w["dialog"] == "route" and _cover(dialog, text) >= 0.3):
                return 0.0  # left the screen, or the dialog is still up
            return _cover(window, text)

        near: list = [0.0, ""]  # the best partial window seen: reached, but with recorded labels missing

        def seen(text: str) -> bool:
            """Closed onto the window: its own words (a list's columns) show; a click that only empties the dialog's
            panel does not count. A window under half drawn is kept as `near`."""
            r = reached(text)
            # a route dialog gone is the change itself (its form can share labels with the window, as a fax
            # list); a dialog the recording opens must add words the route did not show
            if 0.25 <= r < 0.5 and r > near[0] and (w["dialog"] == "route" or r > was):
                near[:] = [r, text]
            return r >= 0.5
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        now = page.evaluate(TEXT)
        good, dirty = seen(now), now != start
        if dirty and not good:
            _open(page, base, item["route"], fills)
        cands = [] if good else page.evaluate(CANDIDATES)[:MAX_CLICKS]
        here = unorm(page.url).split("?")[0]
        for j, href, *_ in cands:  # links by their href; the route is opened again only after a click changed it
            try:
                if href:
                    if unorm(href).split("?")[0] == here:
                        continue
                    page.goto(href, wait_until="load")
                    page.wait_for_timeout(250)
                    dirty = True
                else:
                    if dirty:
                        _open(page, base, item["route"], fills)
                        page.evaluate(CANDIDATES)  # tags again, in the same order
                    page.click(f"[data-reach='{j}']", timeout=1000, no_wait_after=True)
                    page.wait_for_timeout(250)
                now = page.evaluate(TEXT)
                dirty = dirty or now != start
            except Exception:  # noqa: BLE001 - covered or gone: try the next control
                continue
            if seen(now):
                good = True
                break
        if not good and near[0]:  # reachable: the missing labels are a fidelity gap, not a state the clone lacks
            miss = [t for t in window if not _cover([t], near[1])]
            say(f"WARN window {item['sid']} {w['state']}: reached but incomplete: a click or Escape "
                f"{'closes the dialog onto' if w['dialog'] == 'route' else 'opens the dialog over'} its window, but "
                f"{len(miss)} of its {len(window)} recorded labels are missing (" + ", ".join(f"'{t}'" for t in miss[:3])
                + "): build them")
        elif not good:
            flagged.add(w["state"])
            if w["dialog"] == "route":
                say(f"RED window {item['sid']} {w['state']}: the recording shows {item['route']} as a dialog over "
                    f"its own window; no click or Escape closes it onto that window: list the window in screens.md, "
                    f"link it, and make Cancel/close return to it")
            else:
                say(f"RED window {item['sid']} {w['state']}: the recording opens a dialog over {item['route']} that "
                    f"no click there opens: make the control the recording clicks open it")
    return flagged


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project")
    ap.add_argument("--base-url", required=True)
    a = ap.parse_args(argv)
    root, base = Path(a.project).resolve(), a.base_url.rstrip("/")
    if not (root / "clone" / "private" / "packets").is_dir():
        print("state_check: not applicable (no clone/private/packets: prep did not run)")
        print("RESULT: GREEN")
        return 0
    todo = plan(root)
    from reach import golden_fills  # noqa: PLC0415
    from playwright.sync_api import sync_playwright  # noqa: PLC0415
    fills, flagged, lines = golden_fills(root), set(), []

    def say(line: str) -> None:
        print(line, flush=True)
        lines.append(line)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.set_default_timeout(3000)
        for item in todo:
            try:
                flagged |= check_tabs(page, base, item, fills, say)
                flagged |= check_windows(page, base, item, fills, say)
            except Exception as e:  # noqa: BLE001 - one route that will not open is reported, the rest still run
                say(f"WARN {item['sid']} {item['route']}: not checked ({type(e).__name__})")
        browser.close()
    _reset(base)
    n_tabs = sum(len(i["opens"]) + len(i["clicks"]) for i in todo)
    n_win = sum(len(i["windows"]) for i in todo)
    print(f"state_check: {len(todo)} screens, {n_tabs} recorded tab selections, {n_win} recorded dialog/window "
          f"pairs; {len(flagged)} state(s) the clone cannot show: {', '.join(sorted(flagged)) or '-'}")
    print(f"RESULT: {'RED' if flagged else 'GREEN'}")
    return 1 if flagged else 0


if __name__ == "__main__":
    sys.exit(main())
