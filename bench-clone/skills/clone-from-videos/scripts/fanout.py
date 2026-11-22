#!/usr/bin/env python3
"""fanout.py PROJECT [--fix] [--groups N]: the briefs for parallel background builders in a solo build.

Building every screen in the main thread leaves recorded frames unopened and applies long critic lists one Edit at a
time until the minutes run out. This script splits the recorded screen types into groups of about 45 recorded frames
each (2-6, at most the workflow concurrency; workflow types spread first) and writes one complete builder brief per group
to clone/private/fanout/<unit>.md, with absolute paths (agents can't expand plugin variables): its types and screens,
EVERY recorded frame of those screens (not only the key frames), the exact-text sources, its own file, the
compare-and-fix loop that proves the work, and the claim and commit commands.

  build (default): first the unit `build-shell` (the shell: server.py, app/index.html, app.css, app.js nav and
         header, and the seed under data/), alone; once it has committed, a second run prints the screen units: unit
         `build-<g>` owns app/screens/g<k>.js (+ .css) and builds its types from the frames. A shell unit that fails
         twice (no commit, or its stop's seed or privacy check still RED) hands the shell back to the lead.
  --fix: unit `fix-<g>` owns the same file and applies the critics' items for its types from every diffs_*.md, the
         dead controls sweep_controls finds on its routes, and every visible difference its own pairs show; last, it
         runs the task check of the tasks its screens serve on its own server and reports the RED lines verbatim.
  --task-units: one brief per recorded workflow that has no task yet: unit `task-<k>` owns clone/tasks/<key>-1.json to
         -<TASK_SLOTS>.json, a bench-clone:task-builder, writes that workflow's tasks by the task standard (its anchor, then the
         distinct tasks the recordings support) and loops the task check on its own server
         until no RED, in parallel with the other units and the lead (a lead that writes and checks every task
         itself, one check at a time, spends most of its minutes blocked while the builders sit finished).
  --tasks: one brief for a background `bench-clone:verifier` (modes run-checks + disprove) on every task: it walks
         the golden paths, runs the task check and tries to pass each task's evals without doing the task.
  --repair: one unit per task whose newest covering task check is RED: `task-<file>` owns that task file; only when the
         failing step names a whole label recorded on that very screen and the app's code lacks it, `fix-<g>` owns
         that page's screen file.
  --task-critic: one brief for a background `bench-clone:task-critic` over the task set.
  --phi-review: one brief for a background `bench-clone:phi-reviewer` on the shipped tree (an export of HEAD and
         the running clone); --tasks prints it too once the fidelity review has closed and none has run.
  --privacy: one `privacy` unit claiming app/, actions/, data/ and server.py for the scrub and the privacy gate; refused while
         any unit holding files under those paths has a live claim (task units do not delay it).

The groups are fixed at the first run (clone/private/fanout/groups.json), so a fix unit owns the file its build unit
wrote. Prints, last, the claim commands and the one-line prompt per unit: spawn them all in ONE message (Agent,
subagent_type bench-clone:builder, run_in_background: true) and keep working on the shared files, the seed and the
tasks while they run. Nothing under clone/private is committed.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]  # <plugin>/skills/clone-from-videos/scripts
V = PLUGIN / "skills" / "verify-benchmark" / "scripts"
HOOKS = PLUGIN / "hooks"
TYPE_HEAD = re.compile(r"^# (T\d{2}):.*recorded screen\(s\): (.+)$", re.M)


def types_of(root: Path) -> dict[str, dict]:
    """{type: {workflow, screens}} from the brief, in brief order."""
    sys.path.insert(0, str(HOOKS))
    import look_guard  # noqa: PLC0415
    out = {}
    for t, wf in look_guard.brief_types(root).items():
        try:
            text = (root / "clone" / "private" / "brief" / f"{t}.md").read_text(errors="replace")
        except OSError:
            continue
        m = TYPE_HEAD.search(text)
        sids = re.findall(r"\bs\d{3}\b", m.group(2)) if m else []
        out[t] = {"workflow": wf, "screens": sids}
    return out


def _rel(name: str) -> str:
    """A frame as the project-relative path the look log uses: clone/frames/<recording>/<frame>.jpg."""
    n = name if name.startswith("clone/frames/") else f"clone/frames/{name}"
    return n if n.endswith(".jpg") else n + ".jpg"


def frames_of(root: Path) -> dict[str, list[str]]:
    """{screen id: every recorded frame of it, project-relative}, from the packets index (key frames first)."""
    try:
        idx = json.loads((root / "clone" / "private" / "packets" / "index.json").read_text())
    except (OSError, ValueError):
        return {}
    out: dict[str, list[str]] = {}
    for s in idx.get("screens") or []:
        out[s["id"]] = list(dict.fromkeys(_rel(f) for f in s.get("key_frames") or []))
    for name, v in sorted((idx.get("frames") or {}).items()):
        sid = v.get("screen") if isinstance(v, dict) else None
        if sid and _rel(name) not in out.setdefault(sid, []):
            out[sid].append(_rel(name))
    return {k: [f for f in v if (root / f).is_file()] for k, v in out.items()}


def routes_of(root: Path) -> dict[str, str]:
    """{screen id: route} from clone/trace/screens.md."""
    out = {}
    p = root / "clone" / "trace" / "screens.md"
    for ln in (p.read_text().splitlines() if p.is_file() else []):
        sid = next(iter(re.findall(r"\b(s\d{3})\b", ln)), None)
        # a route in backticks, written as a full URL or followed by a note counts as
        # its path, up to the first space or backtick
        hits = (re.match(r"`?(?:https?://[^/\s`]+)?(/[^\s`|]*)", x.strip()) for x in ln.split("|"))
        route = next((m.group(1) for m in hits if m), None)
        if sid and route:
            out.setdefault(sid, route)
    return out


def route_segs(route: str) -> list[str]:
    """A route's path segments, a record-id-like literal (R7, 2024) as a param: /rec/R7/tab is an instance of
    /rec/:id/tab. A placeholder (`[id]`, `{id}`, `<name-slug>`, `<MRN` as routes_of cuts
    `<MRN alias>` at its space) is a param too."""
    segs = [x for x in route.split("?")[0].split("#")[0].strip("/").split("/") if x]
    return [":p" if x.startswith((":", "[", "{", "<")) or re.search(r"\d", x) else x.lower() for x in segs]


def same_page(a: str, b: str) -> bool:
    """Could one path serve both routes? The template router matches a whole path (^...$, a :param is one segment), so
    two routes collide only with as many segments, each pair equal or a param (/orders/:id shadows /orders/new; it
    never shadows /orders or /orders/:id/fax)."""
    x, y = route_segs(a), route_segs(b)
    return len(x) == len(y) and all(p == q or ":p" in (p, q) for p, q in zip(x, y))


def clusters(types: dict[str, dict], routes: dict[str, str]) -> list[list[str]]:
    """Types joined when any of their screens share a page (same_page): the router serves a path from the first file
    that registers it, so every type of one page must be built in one unit's file (one route can carry several types)."""
    parent = {t: t for t in types}

    def find(t):
        while parent[t] != t:
            parent[t] = parent[parent[t]]
            t = parent[t]
        return t
    seen: list[tuple[str, str]] = []  # (route, type)
    for t, info in types.items():
        for s in info["screens"]:
            if s in routes:
                for r, u in seen:
                    if same_page(routes[s], r):
                        parent[find(t)] = find(u)
                seen.append((routes[s], t))
    out: dict[str, list[str]] = {}
    for t in types:
        out.setdefault(find(t), []).append(t)
    return list(out.values())


def split(types: dict[str, dict], frames: dict[str, list[str]], n: int,
          routes: dict[str, str] | None = None) -> list[list[str]]:
    """At most n groups of similar frame counts; the types of one page always share a group (clusters), and
    clusters holding a workflow type are placed first so every group starts on a workflow."""
    load = lambda t: max(1, sum(len(frames.get(s, [])) for s in types[t]["screens"]))  # noqa: E731
    cl = clusters(types, routes or {})
    cl.sort(key=lambda c: (not any(types[t]["workflow"] for t in c), -sum(map(load, c)), min(c)))
    groups: list[list[str]] = [[] for _ in range(min(n, len(cl)))]
    weight = [0] * len(groups)
    for c in cl:
        k = min(range(len(groups)), key=lambda i: (weight[i], i))
        groups[k] += c
        weight[k] += sum(map(load, c))
    return [sorted(g) for g in groups if g]


FRAMES_PER_UNIT = 45   # recorded frames one builder reads (~1.2K tokens each, about 55K tokens of frames)
MAX_UNITS = 6


def default_groups(root: Path, types: dict[str, dict], frames: dict[str, list[str]]) -> int:
    """The number of build groups when --groups is not given: one per FRAMES_PER_UNIT recorded frames of the types
    built, at least 2, at most MAX_UNITS and the workflow concurrency (clone/config.json `concurrency`, default 8).
    Why: every builder reads every frame of its types; a builder handed ~100 frames crossed a 100K-token prompt within
    minutes, where each token costs 5x, and small units stayed far under it. One page's types still share a group
    (split), so a group can hold more than FRAMES_PER_UNIT frames when one page alone does."""
    total = sum(len(frames.get(s, [])) for t in types.values() for s in t["screens"])
    try:
        conc = int(json.loads((root / "clone" / "config.json").read_text()).get("concurrency") or 8)
    except (OSError, ValueError, TypeError, AttributeError):
        conc = 8
    return max(2, min(-(-total // FRAMES_PER_UNIT), MAX_UNITS, conc))


SLUGGY = re.compile(r"[-_.~@%]")   # a record written as a name carries a separator (rec-alpha, j.doe)


def _slug_at(segs: list[str], i: int, sib: list[list[str]]) -> bool:
    """Is the literal segment i of `segs` a record written as a name (a slug or alias), judged
    against the other routes `sib`? Only when something follows it (a tab), no param follows (/ehr/orders/:id: a
    kind), and another route has the same segments before it and either (a) a param there with the same tail
    (/patient/zorblat/orders beside /patient/:id/orders), or with another tail when the name is slug-like
    (/patient/rec-alpha/orders beside /patient/:id/summary); (b) another literal there with the same tail, both
    slug-like (/messages/team-a/thread beside /messages/team-b/thread) or, for plain words, one of them with tabs
    of its own (/patient/zorblat/orders and /summary beside /patient/quuxle/orders); or (c) the same slug-like
    name on another page (/patient/rec-alpha/orders beside /patient/rec-alpha/summary or /patient/rec-alpha).
    A page named by a word beside a record param (/patient/search/advanced,
    /patient/inbox/unread next to /patient/:id/orders) or beside other words (/portal/claims/search,
    /portal/auth/search) is no record: it would join the family and call the frame without a record, and adding
    it could move the frame's owner."""
    if i + 1 >= len(segs) or ":p" in segs[i + 1:]:
        return False
    tail, slug = segs[i + 1:], bool(SLUGGY.search(segs[i]))

    def tabs(x: str) -> int:   # how many pages (tails, the bare one included) the name x has
        return len({tuple(o[i + 1:]) for o in [segs, *sib] if len(o) > i and o[:i] == segs[:i] and o[i] == x})

    if slug and tabs(segs[i]) >= 2:                                                       # (c)
        return True
    for o in sib:
        if len(o) <= i or o[:i] != segs[:i] or o[i] == segs[i]:
            continue
        if o[i] == ":p" and (o[i + 1:] == tail or slug):                                 # (a)
            return True
        if o[i] != ":p" and o[i + 1:] == tail and (
                bool(SLUGGY.search(o[i])) if slug else max(tabs(segs[i]), tabs(o[i])) >= 2):   # (b)
            return True
    return False


def family(route: str, routes=()) -> str | None:
    """The record-page family of a route: its literal path segments up to the first record parameter
    (/patient/:id/orders and /patient/R7 are family `patient`, /ehr/orders/:id is `ehr/orders`, never merged with
    `ehr/patient`); None for a route without one (/patients, /home) or that starts with one. A param is
    a `:name`, a placeholder or an id-like literal, or, judged against the app's other `routes`, a record name (a
    slug or alias: _slug_at). A name that is a record on any route is one on every route under it,
    so the record's landing page (/patient/rec-alpha) joins its tabs' family."""
    segs = route_segs(route)
    sib = [route_segs(r) for r in routes]
    if not segs or segs[0] == ":p":
        return None
    for i in range(1, len(segs)):
        if segs[i] == ":p":
            return "/".join(segs[:i])
        if ":p" not in segs[i + 1:] and any(_slug_at(o, i, sib) for o in [segs, *sib] if o[:i + 1] == segs[:i + 1]):
            return "/".join(segs[:i])
    return None


# a sign-in, sign-up or sign-out page, the same words in any web app: under a record parameter
# (/portal/:payer/login) it is no record page and shows no record frame
SIGN_IN = re.compile(r"^(?:(?:log|sign)[-_]?(?:in|on|out|up)|register|registration|auth|authenticate|authentication|"
                     r"sso|mfa|otp|password|(?:forgot|reset)[-_]?password)$")


def shows_frame(route: str) -> bool:
    """Can a family page show the record frame? Not a sign-in page (any literal segment a SIGN_IN word): it would
    otherwise own the frame (it often has the most recorded frames) or be told to render it."""
    return not any(SIGN_IN.match(x) for x in route_segs(route))


def frame_class(fam: str) -> str:
    """The CSS class that scopes a family's shared frame (header, sidebar, top bar): `fam-<family>`."""
    return "fam-" + (re.sub(r"[^a-z0-9]+", "-", fam.lower()).strip("-") or "x")


def frame_plan(types: dict[str, dict], frames: dict[str, list[str]], routes: dict[str, str],
               groups: dict[str, list[str]]) -> dict[str, dict]:
    """{family: {owner, type, class, types, units}} for each family with 2+ types: several builders each drew
    their own copy of one record page's frame (and chained one shared view, which recursed and blanked screens; the
    copies differed in colour). The unit holding the family's type with the most recorded frames (on that family's
    screens; ties to the lower type id) draws the frame once; every other unit renders inside it. A family page
    is one whose route carries the record parameter (family); a sign-in page under it is not one (shows_frame), so it
    never owns the frame and never renders it."""
    fams: dict[str, dict[str, int]] = {}
    every = sorted(set(routes.values()))
    for t, info in types.items():
        for s in info["screens"]:
            if s in routes and shows_frame(routes[s]) and (f := family(routes[s], every)):
                fams.setdefault(f, {}).setdefault(t, 0)
                fams[f][t] += len(frames.get(s, []))
    unit_of = {t: g for g, ts in groups.items() for t in ts}
    out = {}
    for f, load in sorted(fams.items()):
        ts = sorted(t for t in load if t in unit_of)
        if len(ts) < 2:
            continue
        top = min(ts, key=lambda t: (-load[t], t))
        out[f] = {"owner": unit_of[top], "type": top, "class": frame_class(f), "types": ts,
                  "units": sorted({unit_of[t] for t in ts})}
    return out


def frame_lines(g: str, plan: dict[str, dict], fix: bool = False) -> list[str]:
    """The brief section for unit group g: the frames it draws (owner) and the frames it renders inside (others)."""
    out = []
    for f, e in sorted(plan.items()):
        if g not in e["units"]:
            continue
        cls, key = e["class"], json.dumps(f)
        if e["owner"] == g:
            out += [
                f"- You OWN the shared frame of the `/{f}/:id` record pages (types {', '.join(e['types'])}): the parts "
                "every one of those pages shows that the shell (app.js, index.html) does not already draw, such "
                "as the record banner, the record sidebar and the record tab bar. Write it once in your own screen "
                "file, after the line `bench.frame = bench.frame || {};` (it keeps the other families' frames):",
                "",
                "```js",
                f"bench.frame[{key}] = (body, params) => '<div class=\"{cls}\">' + /* banner, sidebar, tabs */ '' + "
                "'<main>' + body + '</main></div>';",
                "```",
                "",
                f"  It returns the frame's markup, scoped by the class `{cls}` on its outer element (all its CSS under "
                f"`.{cls}`, in your own .css), with `body` (the page's own content) in its content area; `params` are "
                "the route's parameters when the router passes any (the record's id on a record page), and `{}` on a "
                "page of the family whose route names no record: draw nothing that needs them when they are absent. "
                "Your own screens of this family render through it too. Mark the current tab or sidebar item inside "
                "the frame function from `location.pathname` (`aria-current=\"page\"` and the active style on the link "
                "whose href matches it), so every page of the family, the other units' pages included, highlights its "
                "own tab. The frame "
                "function only returns markup: inside it, never call a screen's render, bench.frame or bench.navigate "
                "(a frame that calls a shared view recurses and blanks the page).",
                "- Every control in that frame must work on every page of the family, including the pages other units "
                "draw, which only insert your markup and never run your screens' code: a link is "
                "`<a href=\"/...\" data-nav>` (app.js routes every data-nav click on any page), and any other control "
                "(a toggle, a search, a refresh) carries `data-frame-act=\"<name>\"` and is wired once, when your file "
                "loads, by one delegated listener outside the frame function: "
                f"`document.addEventListener('click', (e) => {{ const c = e.target.closest('.{cls} [data-frame-act]'); "
                "if (!c) return; ... })`, which may call bench.act and bench.navigate. Never wire a frame control "
                "inside a screen's render: the other units' pages never run it."]
            if fix:   # the other units leave frame items to the owner
                out.append(f"- Fix every frame item (banner, sidebar, tab bar, the frame's colours) the critics or the "
                           f"other units' reports name on any page of types {', '.join(e['types'])}, in your frame: "
                           "the other units never touch it.")
        else:
            out.append(
                f"- The shared frame of the `/{f}/:id` record pages (types {', '.join(e['types'])}) is drawn once by "
                f"unit {e['owner']} (app/screens/{e['owner']}.js). Render each of your pages of this family as "
                f"`root.innerHTML = bench.frame?.[{key}]?.(body, params) ?? body`, with only your screen's own content "
                f"in `body`; never draw the header, sidebar or top bar yourself and never use the class `{cls}` (a "
                "hook refuses it: copies of one frame differ in colour). A frame difference you see on your pages goes "
                f"in your report's questions for {e['owner']}.")
    return ["", "## Shared record-page frame"] + out if out else []


def frame_gaps(root: Path, busy: dict | None = None, units: bool = False) -> list:
    """One line per shared frame no file draws once its owner unit has ended (the owner crashed
    or never wrote it: every page of the family then renders without its banner and sidebar, and nothing else says
    so), and per non-owner unit whose ended file never renders through the frame (it draws its own copy or none).
    A unit has ended when it holds no live claim and its file exists or its build brief is older than the claim TTL.
    With `units`, (unit, line) pairs: the unit whose file the gap is in, and the line without the lead's instruction
    (a fanout run that spawns that unit puts the line in its brief instead of telling the lead to
    write a file that unit claims)."""
    root = Path(root)
    try:
        plan = json.loads((root / "clone" / "private" / "fanout" / "frames.json").read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(plan, dict) or not plan:
        return []
    live = {u.split("-", 1)[-1] for u in (live_units(root) if busy is None else busy)}
    import time
    ttl = 1200.0

    def ended(g: str) -> bool:
        b = root / "clone" / "private" / "fanout" / f"build-{g}.md"
        return g not in live and ((root / "app" / "screens" / f"{g}.js").is_file()
                                  or (b.is_file() and time.time() - b.stat().st_mtime > ttl))

    sys.path.insert(0, str(HOOKS))
    import look_guard  # noqa: PLC0415
    code = "\n".join(p.read_text(errors="replace") for p in sorted((root / "app").rglob("*.js")))
    out = []
    for f, e in sorted(plan.items()):
        if not isinstance(e, dict) or not e.get("owner"):
            continue
        g, k = str(e["owner"]), json.dumps(f)
        own = root / "app" / "screens" / f"{g}.js"
        # every form the guard lets the owner write (look_guard.frame_defines), or a computed key
        defined = look_guard.frame_defines(code, f) or (own.is_file() and re.search(
            r"\bbench\.frame\s*\[[^\]]+\]\s*=(?!=)", own.read_text(errors="replace")))
        if not defined and ended(g):
            ln = (f"family /{f}/:id has no frame: owner {g} never defined bench.frame[{k}] in "
                  f"app/screens/{g}.js, so the pages of {', '.join(e.get('types') or [])} render without their "
                  "shared banner and sidebar.")
            out.append((g, ln) if units else
                       f"{ln} Unit {g} has ended: write the frame in app/screens/{g}.js and .css yourself (its brief, "
                       f"clone/private/fanout/build-{g}.md, says how).")
        for u in e.get("units") or []:
            p = root / "app" / "screens" / f"{u}.js"
            if u != g and ended(u) and p.is_file() and "bench.frame" not in p.read_text(errors="replace"):
                ln = (f"family /{f}/:id: unit {u}'s pages never render through the frame (app/screens/{u}.js "
                      f"has no bench.frame?.[{k}]?.(body, params) ?? body), so they draw their own copy or none.")
                out.append((u, ln) if units else ln)
    return out


def board(root: Path) -> dict | None:
    """The scoreboard's numbers (scoreboard.collect), None when it cannot say."""
    try:
        import scoreboard
        return scoreboard.collect(root)
    except Exception:  # noqa: BLE001
        return None


def board_lines(d: dict | None, g: list[str], types: dict, routes: dict, units: dict | None = None) -> list[str]:
    """What a fix unit must know before the critics' items, written straight into its brief (the scoreboard table
    prints none of it): the newest reach walk's Fix-first entries (scoreboard.fix_first, while scoreboard.ff_live),
    each to the unit that owns a page the entry's remedy is on ("on /page": the page holding the control, the
    template that carries it, the sign-in itself); a unit whose type or screen an entry names but whose pages hold
    none of it gets one line naming the unit it waits on (`units`: group -> types). Then the look-floor items of its
    types (scoreboard.look_floor), and the walk's visibility class of each of its screens (built-<sha>.json
    "visibility"), for reference only: a screen that is not visible changes only through a RED line."""
    if d is None:
        return ["- The scoreboard could not be read when this brief was written: run "
                f"`python3 {HERE}/scoreboard.py <project>` and work its rows for your types first."]
    import scoreboard
    sids = [s for t in g for s in types[t]["screens"]]
    pages = [routes[s] for s in sids if s in routes]
    out = []
    ff = d.get("fix_first") or {}
    if ff.get("line") and scoreboard.ff_live(d):
        mine, wait = [], []
        for e in re.split(r" (?=\(\d+\) )", ff["line"].removeprefix("RED Fix first: ")):
            named = set(re.findall(r"\b(?:s\d{3}|T\d{2})\b", e))
            on = list(dict.fromkeys(re.findall(r"\bon (/[^\s,;)]*)", e)))
            if any(same_page(a, b) for a in on for b in pages) or (named & (set(g) | set(sids)) and not on):
                mine.append(e)
            elif named & (set(g) | set(sids)):
                who = sorted({f"fix-{u}" for u, ts in (units or {}).items() for t in ts if t in types
                              for s in types[t]["screens"] if s in routes and any(same_page(routes[s], a) for a in on)})
                sid = (re.findall(r"\bs\d{3}\b", e) or ["its screen"])[0]
                wait.append(f"{sid} is waiting on {' and '.join(who) or 'the unit that owns ' + ' and '.join(on)}'s "
                            "entry fix; nothing for you to move")
        if mine:
            out.append("- Fix first (newest reach walk; RED): " + " ".join(mine))
        out += [f"- {w}." for w in wait]
    esc = scoreboard.ff_escalated(d)
    # the unit of the entry's own (first) type only, with the page and that type's own files (none yet when the type
    # has no code markers): the lane line says this step names it; another unit is never pointed at a file it does
    # not own
    if (esc.get("types") or [None])[0] in g and esc.get("page"):
        types_hid = ", ".join(sorted(esc.get("hidden") or ()))
        hid = f"{ff.get('item') or 'the hidden screens'}" + (f" ({types_hid})" if types_hid else "")
        own = esc.get("own_files", esc.get("files")) or ()
        out.append(f"- Fix first, escalated to you (RED, unchanged over {ff.get('walks')} walks): the entry to {hid} "
                   f"goes on {esc.get('page')}" + (f" in {', '.join(own)}" if own else "") + ". Make it reachable "
                   "there the way the recording does, before anything else.")
    for f in scoreboard.look_floor(d):
        if f["type"] in g and (f["visual"] is None or scoreboard.below_floor(f)):
            v = "no score" if f["visual"] is None else f"visual {f['visual']:.2f}"
            lk = "no look" if f["look"] is None else f"look {f['look']:.2f} (target {f['look_t']:.2f})"
            out.append(f"- Look floor: {f['sid']} ({f['type']}) {v}, floor {f['floor']:.2f}; {lk}")
    lowf = [f for f in scoreboard.look_floor(d) if f["type"] in g and scoreboard.below_floor(f)]
    if lowf:
        out.append(
            f"- {', '.join(f['sid'] for f in lowf)}: a single-screen type below its look floor (a sign-in, a start "
            "page, the first screen of a second app: an agent sees it first or alone). Shoot it with compare_sheet "
            "--pair beside its own first recorded frame (the first key frame its brief lists) and fill every region "
            "the pair marks missing, top to bottom, at the recorded sizes: its page background, header and card, and "
            "every row the frame shows below the primary button (links, dividers, help lines). Keep what already "
            "matches; a top bar or side bar stays only where that frame shows one. Re-shoot until the pair shows no "
            "missing region.")
    walked ={r["sid"]: r.get("vis") or "" for r in d.get("rows") or []}
    cls = [f"{s} {walked[s] or 'no class in the newest walk'}" for s in sids if s in walked]
    if cls:
        out.append("- Walk class per screen, for reference and not an item to fix (visible = an agent sees its entry on "
                   "the first screen): " + "; ".join(cls) + ". A screen that is not visible changes only through a "
                   "Fix first entry above or a reach RED line; one without such a line stays where the recording has it.")
    return out or ["- No Fix-first entry, look-floor item or hidden screen names your types now."]


def code_items(root: Path, unit: str, g: list[str], types: dict, routes: dict, d: dict | None) -> list[str]:
    """A fix unit's first work: a build item per type of its group with no code in the app (no `// Tnn` marker
    in any file under app/, as the scoreboard's "no code" reads it), and a reach item per type with code that the
    newest reach walk (scoreboard rows, `d`) reaches on none of its screens, naming where the recording enters it
    (or saying there is no recorded entry)."""
    import scoreboard  # noqa: PLC0415
    gid = unit.split("-", 1)[1]
    coded = scoreboard.markers(root)
    rows = [r for r in (d or {}).get("rows") or [] if isinstance(r, dict)]
    out = []
    for t in g:
        sids = types[t]["screens"]
        if t not in coded:
            out.append(f"- Build {t} ({', '.join(sids)}): it has no code in app/ (no screen registered or rendered "
                       f"with its `// {t}` marker in any file). Write it in app/screens/{gid}.js from its frames above "
                       "before anything else, as a build unit does: register each screen on its route, copy its "
                       "recorded text verbatim.")
            continue
        rs = [r for r in rows if r.get("type") == t]
        if rs and all(r.get("reach") in ("no", "no~") and not r.get("share") for r in rs):
            sid = sids[0]
            pre = [x for x in scoreboard._preds(root, sid) if x not in sids]
            if not pre:  # no recorded entry: a control the recording does not show is a fidelity loss
                out.append(f"- Reach {t} ({', '.join(sids)}): it has code, but the newest reach walk reaches none of "
                           "its screens by clicks, and the recording shows no entry to it (no recorded entry). Add no "
                           "link or control for it; list it under `questions` as no recorded entry.")
                continue
            where = (f" (the recording enters it from {', '.join(pre[:3])}"
                     + "".join(f" {routes[x]}" for x in pre[:1] if x in routes) + ")")
            out.append(f"- Reach {t} ({', '.join(sids)}): it has code, but the newest reach walk reaches none of its "
                       f"screens by clicks. Add a working link or entry from where the recording enters it{where} to "
                       f"{routes.get(sid, 'its route')}, with the recorded label and place; nothing the recording lacks.")
    return out


# The shell (server, index, css, app.js nav and header, shared state) and the seed are the first unit, `build-shell`:
# a lead that wrote them itself entered the fan-out at ~275K context, so every later lead call paid the >100K price
# tier (about $5 of an $8.5 build). The lead reads sheets and coordinates; the screen units start after this unit's
# commit, so they build on its shell.
SHELL_UNIT = "build-shell"
SHELL_OWN = ("app/index.html", "app/app.css", "app/app.js", "server.py", "data")
# The one place the seed lives (formats.md says it in these words): the scripts read data/seed.json (check_tasks V14,
# walk_golden) and the shell unit's stop scans data/ and every module server.py imports (hooks/subagent_stop.py)
SEED_HOME = ("The seed lives in data/: its records in data/seed.json, which seeded_state() in server.py reads "
             "(a generator, if any, is data/make_seed.py); never a seed module outside data/.")
SHELL_KEY = "shell_unit"   # holds.json: the shell unit's stop outcomes, written by hooks/subagent_stop.py
SHELL_TRIES = 2            # failed shell units (no commit, or still RED at its stop) before the lead writes the shell
SHELL_WALL_MIN = 15        # the shell unit's brief: its --final commit within this many minutes (every screen unit waits)
# A build-shell claim reads as running this long after its last renewal (each commit renews it), not the 20-min claim
# TTL: a slow shell unit must never read as open and get a second build-shell spawned on the same files. Its stop hook
# releases the claim on every let-go; a claim this old belongs to a unit whose stop never ran.
SHELL_STALE_S = 3600.0

# The lead's stage-1 shell and seed instructions formerly in stage-1.md (steps 2-3 and its Seed rule), moved here
# verbatim: the shell unit does this work now.
SHELL_STAGE1 = [
    "Design (the lead's, in clone/private/layout.md: header, logo, colours, nav, sidebar, tab strips, toolbars, "
    "density): sizes and colours from each type file's \"Measured on its frame\" line, never from the sheets (a frame "
    "at about 60%).",
    "First pass: write the shell (app/index.html, app/app.css, app/app.js nav and header), the seed and commit.",
    "Seed: every record the screens show, people from the brief's list exactly, rows in the recorded order (a record seeded for a task goes after them). Every row "
    "opens a full record: one function fills every section and banner field on every row, each from whichever recorded "
    "record has it (even if only one does) (names, ids and dates from the surrogate map); a section stays empty only "
    "where a recording shows it empty (`\"_empty_ok\"`, at most one of a list's first 3 rows). A link the recording "
    "shows on one record's page is on every record page of that kind: an agent looking for a record opens the first "
    "rows, and every recorded screen must be reachable by the actions an agent has from those rows. Seed values render "
    "as data, never as headings, buttons or links.",
    "At 1280x720 the header and toolbars keep the recorded line count: a wrapped toolbar moves every row below it.",
]
CHROME_RULE = ("App-wide chrome that the recorded frames show on every screen (a global header or bar, a left nav) "
               "lives in the shared shell (app/index.html, app/app.css, app/app.js), never in a screen file. A screen "
               "builder whose frames show chrome the shell lacks names it in its report's questions for the lead "
               "instead of drawing it.")


def seed_rules() -> str:
    """The `## data/seed.json` section of formats.md, read when the brief is written (one source for the seed rules)."""
    try:
        text = (PLUGIN / "skills" / "clone-from-videos" / "references" / "formats.md").read_text(errors="replace")
    except OSError:
        return ""
    m = re.search(r"^## data/seed\.json\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else ""


def _git_out(root: Path, *args) -> str:
    import subprocess
    try:
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def shell_claim(root: Path) -> tuple[bool, str]:
    """The shell unit's claim: (live, stamp). live = a claim file renewed within SHELL_STALE_S (outside the finish
    clock); stamp = the claim's first line (its last renewal), from the claim or its released copy, '' when neither
    exists. The stop hook records the stamp with each outcome, so a claim that ended with none recorded is seen."""
    common = _git_out(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not common:
        return False, ""
    d = Path(common) / "bench-units" / "claims"
    for name, can_live in ((SHELL_UNIT, True), (f".released-{SHELL_UNIT}", False)):
        try:
            stamp = (d / name).read_text().splitlines()[0].strip()
            age = time.time() - float(stamp)
        except (OSError, IndexError, ValueError):
            continue
        if not can_live:
            return False, stamp
        sys.path.insert(0, str(V))
        import unit_claims  # noqa: PLC0415
        return age <= SHELL_STALE_S and not unit_claims.finishing(str(root)), stamp
    return False, ""


def shell_holding(st) -> float | None:
    """Seconds since the shell unit's stop was last held (holds.json SHELL_KEY "holding", set by hooks/subagent_stop.py
    and cleared by its next let-go); None when it is not held. A held unit is still at work on files its --final
    released, so it reads as running until it stops or SHELL_STALE_S passes. A mark more than a minute in the future
    (a clock jump) is stale: past SHELL_STALE_S, so it lapses instead of reading as running forever."""
    try:
        age = time.time() - float(st.get("holding")) if isinstance(st, dict) and st.get("holding") else None
    except (TypeError, ValueError):
        return None
    return None if age is None else max(0.0, age) if age > -60 else SHELL_STALE_S + 1


def shell_status(root: Path, busy: dict) -> str:
    """Where the shell unit stands: running (a live claim, or its stop held RED within SHELL_STALE_S), done (its last stop passed the shell checks, or a build
    from before the shell unit already has screen-unit commits), lead (it failed SHELL_TRIES times: no commit, still
    RED when its stop went through, a stop check that never finished, or a claim that ended with no outcome recorded),
    else open (spawn it)."""
    live, stamp = shell_claim(root)
    if SHELL_UNIT in busy or live:
        return "running"
    sys.path.insert(0, str(HOOKS))
    import holds  # noqa: PLC0415
    st = holds.get(root, SHELL_KEY)
    st = st if isinstance(st, dict) else {}
    ends = [e for e in st.get("ends") or [] if isinstance(e, str)]
    age = shell_holding(st)
    if age is not None and age <= SHELL_STALE_S:
        # its --final released the claim, but its stop is held RED and it is fixing the same files: never a second
        # build-shell on them
        return "running"
    if age is not None:
        # held, then never stopped again within SHELL_STALE_S (the unit died): one failure, recorded once
        holds.update(root, SHELL_KEY, lambda old: {k: v for k, v in (old if isinstance(old, dict) else {}).items()
                                                   if k != "holding"} | {"ends": ends + ["red"]})
        ends.append("red")
    if stamp and stamp != st.get("claim"):
        # the last shell unit's claim ended (released by its --final, or past SHELL_STALE_S) and its stop recorded
        # nothing (a hook that never ran or failed early): one failure, recorded once per claim, so a stop hook that
        # records nothing can never make fanout respawn the shell unit forever
        end = "red" if _git_out(root, "log", "-1", "--format=%H", f"--grep=^unit:{SHELL_UNIT}$") else "none"
        holds.update(root, SHELL_KEY, lambda old: dict(old if isinstance(old, dict) else {},
                                                       ends=ends + [end], claim=stamp))
        ends.append(end)
    # only a passed check is done; a leftover "checking" (the stop hook was cut off mid-check, so the stop went
    # through unchecked) is a failure, like red and none
    if ends and ends[-1] == "green":
        return "done"
    if not ends and any(not ln.startswith("unit:build-shell") for ln in
                        _git_out(root, "log", "--all", "--format=%s", "--grep=^unit:build-").splitlines()):
        return "done"
    if sum(1 for e in ends if e in ("red", "none", "checking")) >= SHELL_TRIES:
        return "lead"
    return "open"


def shell_brief(root: Path, types: dict, frames: dict, routes: dict, port: int, tries: int = 0) -> str:
    own = [root / p for p in SHELL_OWN]
    own_s = " ".join(str(p) for p in own)
    pages = sorted({routes[s] for t in types.values() for s in t["screens"] if s in routes})
    lines = [f"bench-clone unit: {SHELL_UNIT}", f"# Unit {SHELL_UNIT} (the shell and the seed) in {root}", "",
             f"Project dir: {root}. You own exactly {', '.join(SHELL_OWN)} (the server, the page shell, its CSS, "
             "app.js with the nav and header, shared state, and the seed). Every app/screens/ file is a screen unit's; "
             "the screen units start after your --final commit and build inside your shell.",
             f"Your port for a server of your own: {port}.",
             f"Resume check: `git -C {root} log --format=%h -1 --grep '^unit:{SHELL_UNIT}$'`: a sha means this unit "
             "already committed; return status done with it unless your deliverable below is still open."]
    if tries:
        lines.append(f"An earlier {SHELL_UNIT} unit ended without a shell that passes its checks ({tries} so far): "
                     "read its report in clone/notes/reports/ if there is one, and finish the work.")
    lines += ["", "## Read first",
              f"- {root}/clone/private/layout.md (the lead's design), {root}/clone/private/brief.md (screen types, "
              f"the seed's people), {root}/clone/trace/screens.md (one route per screen), "
              f"{PLUGIN}/skills/clone-from-videos/references/formats.md",
              "- One frame per screen type, at full size (many Reads per message): what every screen shares is "
              "your work."]
    sys.path.insert(0, str(HOOKS))
    import look_guard  # noqa: PLC0415
    for t, info in types.items():
        # the frame the survey hold waits on (look_guard.type_frames, from brief/<type>.md), so these Reads clear it;
        # the packets index only when the type's brief names no frame on disk
        lg = look_guard.type_frames(root, t, 1)
        f = lg[0] if lg else next((root / frames[s][0] for s in info["screens"] if frames.get(s)), None)
        if f:
            lines.append(f"  - {t}: {f}")
    lines += ["", "## Time", f"- Every screen unit waits for your --final commit: make it within about {SHELL_WALL_MIN} "
              "minutes. Commit as soon as the shell files and the seed exist, before the checks below (each commit "
              "renews your claim), then fix and commit again; a shell that is close and committed beats a late one."]
    lines += ["", "## The shell and the seed (the stage-1 instructions, verbatim)"] + [f"- {x}" for x in SHELL_STAGE1]
    lines += ["- One screen shown for two records in two states is two seeded records, each reachable from its list.",
              "- Never copy a recorded image into app/."]
    lines += ["", "## App-wide chrome", f"- {CHROME_RULE}",
              "- The header's logo is a neutral wordmark that replaces the recorded logo or product mark, never the "
              "recorded product or vendor name or logo (privacy keeps it; give it the recorded mark's size, box and "
              "colours).",
              "- Draw every part of it the frames show on every screen once, here, in its recorded place, size and "
              "colours, so no screen draws its own. The nav links every recorded route:"]
    lines += [f"  - {p}" for p in pages]
    rules = seed_rules()
    if rules:
        lines += ["", "## data/seed.json (formats.md, verbatim)", rules]
    import compare_sheet  # noqa: PLC0415
    entry = compare_sheet.entry_screen(root)   # the screen whose --pair verdict the shell stop reads (subagent_stop)
    lines += [
        "", "## Deliverable and the check that proves it",
        f"1. The shell: {root}/app/index.html, app.css, app.js (router kept, the chrome above), and server.py "
        "serving the seed. Never register a route (bench.screen) in a shell file: the router serves the first screen "
        "that matches, so a registration there shadows the screen units' screens.",
        f"2. The seed: every record and person the screens show, as the rules above say. {SEED_HOME}",
        f"3. Start your server (`cd {root} && nohup python3 server.py --port {port} > clone/notes/srv-{port}.log 2>&1 "
        f"& echo $! > clone/notes/srv-{port}.pid`), load / once, then "
        f"`python3 {HERE}/seed_check.py --url http://127.0.0.1:{port} --project {root}` and "
        f"`python3 {HERE}/compare_sheet.py {root} --screens {entry or '<the first workflow screen>'} --pair` (Read "
        "the pair: the chrome against the recording). Fix every RED, run that --pair again after your last fix, then "
        "stop your server by its pid file. Your stop reads the top band only from that last --pair run on the tree "
        "you commit; it never shoots the screen itself.",
        "", "## Commit and return",
        f"- Commit with `bash {V}/commit_units.sh {SHELL_UNIT} {own_s}`; your LAST commit is "
        f"`bash {V}/commit_units.sh --final {SHELL_UNIT} {own_s}`. When you stop, the seed check and the privacy "
        "scans run on your commit; a RED holds you until it is fixed. Never print, copy or quote a recorded value: "
        "names, ids and dates come from the surrogate map (clone/private/surrogates-*.json).",
        "- If a message says FINISH NOW: make the --final commit at once and return.",
        f"- Report in {root}/clone/notes/reports/{SHELL_UNIT}.md (at most 40 lines). Return only JSON: "
        '{"status": "done|partial", "sha": "<last commit>", "decided": [..], "questions": [..]}', ""]
    return "\n".join(lines)


def group_tasks(root: Path, g: str) -> list[str]:
    """The task ids whose golden path names a whole label recorded on a screen of group g (its checklists): the tasks
    its screens serve. A label shared with other screens counts too (a task re-checked for nothing costs a replay;
    one never re-checked can ship broken)."""
    sys.path.insert(0, str(HOOKS))
    import worklist  # noqa: PLC0415
    try:
        ts = json.loads((root / "clone" / "private" / "fanout" / "groups.json").read_text()).get(g) or []
    except (OSError, ValueError, AttributeError):
        return []
    types = types_of(root)
    labels: set[str] = set()
    for t in ts:
        for s in (types.get(t) or {}).get("screens") or []:
            labels |= recorded_labels(root / "clone" / "private" / "packets" / s / "checklist.txt")
    out = []
    for f in worklist.task_files(root):
        try:
            task = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(task, dict):
            continue
        named = {_norm(st.get(k)) for st in task.get("golden") or [] if isinstance(st, dict)
                 for k in ("click", "fill", "select") if isinstance(st.get(k), str)}
        if named & labels:
            out.append(str(task.get("id") or f.stem))
    return out


def _step_name(st) -> tuple[str, str] | None:
    """(verb, name) of a golden step that names a control, else None. A draft placeholder (draft_tasks.py: {todo,
    hint, field}) names its recorded field: "fill" for a typed value, "choose in" for an option (never the option)."""
    if isinstance(st, dict):
        for k in ("click", "fill", "select"):
            if isinstance(st.get(k), str):
                return k, st[k]
        f = st.get("field")
        if "todo" in st and isinstance(f, str) and f.strip() and not f.startswith("TODO"):
            return ("fill" if st.get("hint") == "fill" else "choose in"), f
    return None


DRAFTS = ("clone", "private", "drafts")   # draft_tasks.py writes the golden drafts here (never committed)


def _personal_terms(root: Path):
    """The privacy scan's personal-data terms (config.personal_data_file), or None when none are set or readable."""
    try:
        sys.path.insert(0, str(V))
        import bench_common  # noqa: PLC0415
        import deid_scan  # noqa: PLC0415
        pd = bench_common.load_config(root).get("personal_data_file")
        f = (root / str(pd)).resolve() if pd and str(pd).lower() != "none" else None
        return deid_scan.load_terms(f) if f and f.is_file() else None
    except Exception:  # noqa: BLE001  no config or terms: the eval-value filter still applies
        return None


SCREEN_STEPS_SHOWN = 40   # brief lines; the rest are counted

# a quoted literal inside a jmespath query: 'x', `"x"` or `x`
_JP_LITERAL = re.compile(r"'([^']*)'|`\"?([^`\"]*)\"?`")


def _names_answer(key: str | None, answers: set[str]) -> bool:
    """Does a step's normalised name hold an eval-compared value: equal to it, or (2+ chars) as a whole word in it (an
    option `Deny - not necessary` for a contains `Deny`)?"""
    if not key:
        return False
    return key in answers or any(len(a) >= 2 and re.search(rf"(?<!\w){re.escape(a)}(?!\w)", key) for a in answers)


_NOT_VALUES = ("type", "id", "description", "rubric", "category", "name", "trace_step", "provenance")


def eval_values(task: dict) -> set[str]:
    """Every string a task's evals compare against, normalised: expected and contained values and the literals in
    their queries (the answers a golden's chosen option or typed text produces)."""
    out: set[str] = set()

    def walk(x, key=""):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, str(k))
        elif isinstance(x, list):
            for v in x:
                walk(v, key)
        elif key in _NOT_VALUES:   # bookkeeping keys (a draft stub's trace_step number): never an answer
            return
        elif isinstance(x, (int, float)) and not isinstance(x, bool):
            out.add(_norm(str(x)))
        elif isinstance(x, str):
            if key in ("query", "jmespath", "expression"):
                out.update(_norm(a or b) for a, b in _JP_LITERAL.findall(x) if (a or b).strip())
            else:
                out.add(_norm(x))
    walk(task.get("evals") or [])
    return out


# draft_tasks.py's wording of a recorded choice ("choose '<option>' in <field>" in a placeholder and its step_by_step
# line) and of the value its eval stub names ("the option or text '<option>'")
_CHOOSE = re.compile(r"choose '(.+?)' in ([^\n]+)")
_RECORDED_OPTION = re.compile(r"the option or text '(.+?)'\)")


def draft_answers(task: dict) -> tuple[set[str], set[str]]:
    """(answers, choice fields) of a golden draft, normalised. At the first fan-out a draft's evals are still TODO
    stubs, so eval_values finds nothing; the recorded choice survives the lead's rewrite of its golden in the
    step_by_step line, and in the placeholder until then: every option a draft quotes (`choose '<option>' in`, a step's
    `option`, the eval stub's recorded option) is an answer, and the field it is chosen in is a choice field."""
    answers: set[str] = set()
    fields: set[str] = set()

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
            if isinstance(x.get("option"), str) and x["option"].strip():
                answers.add(_norm(x["option"]))
                if isinstance(x.get("field"), str):
                    fields.add(_norm(x["field"]))
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            for m in _CHOOSE.finditer(x):
                answers.add(_norm(m.group(1)))
                fields.add(_norm(m.group(2).rstrip(". ")))
            answers.update(_norm(m.group(1)) for m in _RECORDED_OPTION.finditer(x))
    walk(task)
    answers.discard("")
    return answers, fields


def _wf_slug(w) -> str:
    """The one workflow key drafts and tasks are matched by: worklist._wf_key (case, the wf- prefix) and then
    draft_tasks.slug, so a raw recording name (`Visit_Flow`) and its draft's slug (`wf-visit-flow`) agree."""
    sys.path.insert(0, str(HOOKS))
    import worklist  # noqa: PLC0415
    import draft_tasks  # noqa: PLC0415
    return draft_tasks.slug(worklist._wf_key(w))


def _lines(task: dict) -> list[str]:
    sbs = task.get("step_by_step")
    return [_norm(x) for x in (sbs if isinstance(sbs, list) else []) if isinstance(x, str)]


def _provs(task: dict) -> list:
    """The provenance of each _lines entry (draft_tasks keeps `provenance` aligned with step_by_step: the recorded
    step a line came from), None for every line when the two lists are not the same length."""
    sbs, pv = task.get("step_by_step"), task.get("provenance")
    sbs = sbs if isinstance(sbs, list) else []
    pv = pv if isinstance(pv, list) and len(pv) == len(sbs) else [None] * len(sbs)
    return [p if isinstance(p, (int, str)) else None for x, p in zip(sbs, pv) if isinstance(x, str)]


def choose_provs(task: dict) -> dict:
    """{provenance: choice fields} of a task's `choose '<x>' in <field>` lines: a written line with the same
    provenance as a replaced draft's choose line was written from it, so it is that choice's line."""
    out: dict = {}
    for ln, p in zip(_lines(task), _provs(task)):
        for m in _CHOOSE.finditer(ln) if p is not None else ():
            out.setdefault(p, set()).add(_norm(m.group(2).rstrip(". ")))
    return out


def _word(w: str, line: str) -> bool:
    return bool(w) and re.search(rf"(?<!\w){re.escape(w)}(?!\w)", line) is not None


def _plain_lines(task: dict, fields: set[str] = frozenset(), from_choose: dict = None) -> list[str]:
    """A task's step_by_step lines that choose nothing (normalised): the steps it names outside a choice. A line in
    the `choose '<x>' in <field>` form, one naming a field the task chooses in ("set Decision to Denied", "pick
    the decision"), or one written from a replaced draft's choose line (from_choose: its index, by provenance) is the
    choice's line, whatever else it names."""
    return [x for k, x in enumerate(_lines(task))
            if k not in (from_choose or {}) and not _CHOOSE.search(x) and not any(_word(f, x) for f in fields)]


# the step_by_step verbs that name a click: draft_tasks writes "open <screen or dialog>", stage-3's plain words
# "click" or "press". "select" and "choose" name an option, so a line using them never ends a choice's drop
_CLICK_FORM = r"(?:click|press|open)(?:\s+on)?(?:\s+the)?\s+[\"'\u2018\u201c]?"


def _names_click(key: str | None, lines: list[str]) -> bool:
    """Does a line name this click in click form ("click Send to payer", "press 'Save'", "open Attach note", or a
    line that is the label alone: "On s002: submit.")? A bare word inside a descriptive line ("a note saying why it
    is denied") does not."""
    return bool(key) and any(re.search(rf"(?<!\w){_CLICK_FORM}{re.escape(key)}(?!\w)", ln)
                             or re.sub(r"^on [^:]+:\s*", "", ln).rstrip(". ") == key for ln in lines)


def _choice_arms(steps: list, lines: list[str], fields: set[str], from_choose: dict = None) -> set[int]:
    """The step indices after which a choice with no field click (radios, a chip row) starts its drop, -1 before the
    first step: per choice field no golden step names, the step the line before its choice line names in click form
    (that line's earliest golden step; a line naming none hands over to the line before it), or the task's start when
    no earlier line names a step so. Its choice line is a `choose '<x>' in <field>` line for that field, or a line
    written from a replaced draft's (from_choose: {line index: fields}, by provenance), or an earlier line naming the
    field word when one comes before it (a choose line can be written after a later click); with neither the drop
    starts at the task's start (a line that only names the field word, "send the decision", can come after the
    option). A click an
    earlier line names comes before the option, so the drop starts at or before it (a bare word is not enough: a
    descriptive line can name a label the task reaches later)."""
    named = {_norm(n[1]) for n in map(_step_name, steps) if n}
    from_choose = from_choose or {}
    arms = set()
    for f in fields - named:
        j = next((k for k, ln in enumerate(lines) if f in from_choose.get(k, ())
                  or any(_norm(m.group(2).rstrip(". ")) == f for m in _CHOOSE.finditer(ln))), None)
        # a choose line written after a later click: an earlier line naming the field word anchors first
        j = 0 if j is None else min([j] + [k for k, ln in enumerate(lines[:j]) if _word(f, ln)])
        at = -1
        for ln in reversed(lines[:j]):
            hits = [i for i, st in enumerate(steps) if (n := _step_name(st)) and _names_click(_norm(n[1]), [ln])]
            if hits:
                at = min(hits)
                break
        arms.add(at)
    return arms


def screen_steps(root: Path, g: list[str], types: dict, routes: dict | None = None) -> list[str]:
    """The golden steps that act on a unit's screens, placed by walk position: a step naming a whole line recorded on
    one of its screens and on no other is here; a label recorded here and on other screens too (a shell nav item, a
    Save, a tab or title the next screen repeats) is here when the step before it was (or it is the task's first step
    and the task starts on one of this unit's routes); a step naming no recorded line (a field, a seed value) stays
    where the step before it was. A click whose next step names a control not recorded here says it leads to another
    screen or state; no line names that step's control or any typed or chosen value. One line per distinct step (the
    tasks that use it listed), the lines that lead elsewhere first. A step naming a value the task's evals compare (an
    in-page option a decision task picks) is left out, and so is a name holding a personal-data term (the privacy
    scan's list). The golden drafts in clone/private/drafts/ (draft_tasks.py's wf-<slug>.json; a task parked there as
    <id>.red*.json is not one) count too, so the first fan-out's briefs carry the recorded steps before any task is
    written: a draft is left out once a task in tasks/ or clone/tasks/ has its id or names its workflow (a task unit
    writes <key>-1.json, <key>-2.json, ... with the draft's workflow in `workflow`). In a draft every option it quotes is
    an answer (draft_answers, for written tasks too, and a draft a written task of its workflow replaces hands its
    answers and choice fields to that task). After a click on a field the task chooses in, the next click and each
    one up to a click a non-choice step_by_step line names in click form are the choice's (an option, a "show more",
    whatever its live text) and are left out; a choice with no field click starts at _choice_arms. Known limit: a
    click on a label recorded on several screens (a tab or nav item the next screen repeats) whose next step is also
    recorded on both cannot be told from a click that stays: it is placed where the walk was, without the
    leads-elsewhere clause."""
    sys.path.insert(0, str(HOOKS))
    import worklist  # noqa: PLC0415
    mine = {s for t in g for s in (types.get(t) or {}).get("screens") or []}
    starts = [r for s, r in (routes or {}).items() if s in mine]
    pk = root / "clone" / "private" / "packets"
    labels: set[str] = set()
    others: set[str] = set()
    for d in sorted(pk.iterdir()) if pk.is_dir() else []:
        got = recorded_labels(d / "checklist.txt")
        if d.name in mine:
            labels |= got
        else:
            others |= got
    own = labels - others
    seen: dict[tuple, list[str]] = {}
    terms = _personal_terms(root) if labels else None
    tasks, ids, flows, carried = [], set(), set(), {}
    for f in worklist.task_files(root) if labels else []:
        try:
            task = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(task, dict):
            tasks.append((f, task, ""))
            ids.add(str(task.get("id") or f.stem))
            if isinstance(task.get("workflow"), str) and task["workflow"].strip():
                flows.add(_wf_slug(task["workflow"]))
    # the golden drafts: at the first fan-out no task is in clone/tasks/ yet, and the drafts carry the recorded steps
    for f in sorted(root.joinpath(*DRAFTS).glob("wf-*.json")) if labels else []:
        if "." in f.stem:   # a RED task parked as <id>.red.json, .red2.json ...: not a draft
            continue
        try:
            task = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(task, dict):
            continue
        wf = task.get("workflow") if isinstance(task.get("workflow"), str) else task.get("id") or f.stem
        did = str(task.get("id") or f.stem)
        if did not in ids and _wf_slug(wf) not in flows:   # a written task wins
            tasks.append((f, task, "draft "))
        else:   # its recorded choices stay with the written task that replaces it (moved, or a task unit's <key>-1)
            got = draft_answers(task)
            for k in (("id", did), ("wf", _wf_slug(wf))):
                a, c, cp = carried.setdefault(k, (set(), set(), {}))
                a |= got[0]
                c |= got[1]
                for p, fs in choose_provs(task).items():
                    cp.setdefault(p, set()).update(fs)
    for f, task, kind in tasks:
        steps = task.get("golden")
        steps = steps if isinstance(steps, list) else []
        start = str(task.get("start") or "/")
        # a draft's start is still a TODO: the walk's screen is unknown until a label recorded here places it
        prev = None if start.startswith("TODO") else any(same_page(r, start) for r in starts)
        tid = str(task.get("id") or f.stem)
        tid = terms.mask(tid) if terms else tid
        # a chosen option is the task's answer, never in a screen unit's brief: the values its evals compare and
        # its recorded choices (a draft's evals are TODO stubs; a written task's eval may compare a stored code, not
        # the option's label), plus those of a draft it replaced
        answers, choice_fields = map(set, draft_answers(task))
        answers |= eval_values(task)
        from_choose: dict = {}   # line index: the fields of the replaced draft's choose line it was written from
        if not kind:
            wf = task.get("workflow")
            for k in (("id", str(task.get("id") or f.stem)), ("wf", _wf_slug(wf) if isinstance(wf, str) else None)):
                a, c, cp = carried.get(k, (set(), set(), {}))
                answers |= a
                choice_fields |= c
                for i, p in enumerate(_provs(task)):
                    if p in cp:
                        from_choose.setdefault(i, set()).update(cp[p])
        plain = _plain_lines(task, choice_fields, from_choose)
        arms = _choice_arms(steps, _lines(task), choice_fields, from_choose)
        choosing = first = -1 in arms
        for i, st in enumerate(steps):
            here = _step_name(st)
            key = _norm(here[1]) if here else None
            # after a click on a field the task chooses in (or, with no field click, after the step _choice_arms
            # names), every click is the choice's (the option, a "show more") and left out: always the first one, then
            # each up to the click that names an answer (left out too) or one a non-choice step_by_step line names in
            # click form (listed). It fails closed: a seam no line names may drop with the choice, an option never shows
            option_click = False
            if here and here[0] == "click":
                if key in choice_fields:
                    choosing = first = True
                elif choosing:
                    named = not first and _names_click(key, plain)
                    option_click, first = not named, False
                    if named or _names_answer(key, answers):
                        choosing = False
            if i in arms:
                choosing = first = True
            # prev: True (the walk is on this unit's screens), False (elsewhere), None (it left another screen for one
            # not yet known: the next label recorded here places it here)
            if key in own:
                at = True
            elif key in labels:
                at = prev is not False
            elif key in others:
                at = False
            else:
                at = prev
            nxt = _step_name(steps[i + 1]) if i + 1 < len(steps) else None
            leads = bool(here) and here[0] == "click" and bool(nxt) and _norm(nxt[1]) not in labels
            prev = None if leads else at   # after a click that may lead elsewhere the screen is unknown
            if (not (at and key in labels) or option_click or _names_answer(key, answers)
                    or (terms and terms.hits(here[1]))):
                continue
            seen.setdefault((leads, here[0], here[1]), []).append(f"{kind}{tid} step {i + 1}")
    out = []
    for (leads, verb, name), uses in sorted(seen.items(), key=lambda kv: not kv[0][0]):
        out.append(f"- {verb} {json.dumps(name, ensure_ascii=False)} ({', '.join(uses[:6])}"
                   f"{f' and {len(uses) - 6} more' if len(uses) > 6 else ''})"
                   + ("; the step after it acts on another screen or state, so this control leads there" if leads else ""))
    return out


def screen_steps_lines(root: Path, g: list[str], types: dict, routes: dict | None = None) -> list[str]:
    steps = screen_steps(root, g, types, routes)
    if not steps:
        return []
    more = len(steps) - SCREEN_STEPS_SHOWN
    return ["", "## Golden steps that act on or leave your screens",
            "The task replays (and agents) use these controls of yours. Each must work when clicked or filled: it "
            "opens the screen or state the next step acts on (another unit's route included: lead to its route), or "
            "it posts what the task saves. So none of them is a deliberate no-op, even where no frame shows its "
            "click, and a hidden link with no text is never the only way to the next screen: the replay clicks the "
            "visible control the step names, and an agent sees only that. Every sibling of such a control (the other "
            "options, rows or choices beside it) works the same way, not only the one a step uses. Keep each name "
            "exactly as the step has it.",
            *steps[:SCREEN_STEPS_SHOWN], *([f"- and {more} more step(s) like these"] if more > 0 else [])]


def task_check_line(root: Path, ids: list[str], port: int) -> str:
    """The task check a fix unit runs on its own server, the same line its stop hold names."""
    return (f"`cd {root} && python3 {V}/check_tasks.py --task {' '.join(ids)} --base-url http://127.0.0.1:{port}` "
            "(foreground, your server on your last commit)")


def brief(root: Path, unit: str, g: list[str], types: dict, frames: dict, routes: dict, port: int, fix: bool,
          d: dict | None = None, units: dict | None = None, plan: dict | None = None) -> str:
    own = f"app/screens/{unit.split('-', 1)[1]}"
    act = f"actions/{unit.split('-', 1)[1]}.py"
    # the stable first line: the SubagentStop hook (hooks/subagent_stop.py) reads which unit a subagent is from it
    lines = [f"bench-clone unit: {unit}", f"# Unit {unit} ({'fix' if fix else 'build'}) in {root}", "",
             f"Project dir: {root}. You own exactly {own}.js (and {own}.css, and actions/{own.rsplit('/', 1)[1]}.py for "
             "the form actions your screens post, if you need them: name every action type you add "
             f"`{own.rsplit('/', 1)[1]}_<verb>`, since the server refuses a type defined twice); every other file is "
             "someone else's. Other builders work in this checkout at the same time on their own files.",
             f"Your port for a server of your own: {port} (compare_sheet.py and review_pairs.py start their own).",
             ("Resume check: `git -C " + str(root) + f" log --format=%h -1 --grep '^unit:{unit}$'`: a sha means this "
              "unit already committed; return status done with it unless your deliverable below is still open."
              if not fix else
              f"This is a fix round: commits from an earlier `{unit}` round do not mean this one is done. Your "
              "deliverable is the open items below as they stand now; return status done only when none is left."), "",
             "## Your screen types"]
    for t in g:
        sids = types[t]["screens"]
        lines.append(f"### {t} ({'workflow' if types[t]['workflow'] else 'secondary'}): screens {', '.join(sids)}")
        lines.append(f"- text source: {root}/clone/private/brief/{t}.md (exact labels, columns, states)")
        for s in sids:
            paths = [str(root / f) for f in frames.get(s, [])]
            lines.append(f"- {s} route {routes.get(s, '(see clone/trace/screens.md)')}; checklist "
                         f"{root}/clone/private/packets/{s}/checklist.txt; {len(paths)} frame(s):")
            lines += [f"  - {p}" for p in paths]
    lines += frame_lines(unit.split("-", 1)[1], plan or {}, fix)
    lines += screen_steps_lines(root, g, types, routes)
    if fix:
        items = code_items(root, unit, g, types, routes, d)
        if items:
            lines += ["", "## Types to build or reach (first, before every other item)"] + items
        lines += ["", "## Open on the scoreboard when this brief was written"] + board_lines(d, g, types, routes, units)
    lines += ["", "## Deliverable"]
    if not fix:
        lines += [
            "1. One screen at a time, workflow types first: Read EVERY frame listed for that screen at full size "
            "(many Reads per message), write it, commit, then the next screen. Each frame can show a state, a dialog, "
            "a tab or a scrolled part the key frames miss; nothing listed stays unread. Several types on one route "
            "are one page: build them as that page's states or tabs, in the order the frames show. Run the check "
            "below on your FIRST screen at once, and avoid what it shows wrong (shell, fonts, spacing) in every later "
            "one; then write every other type before you check the rest, so no recorded type is left without code "
            "if the run stops (checking as you go leaves types with no code at the "
            "close-out; a type with no code is a screen nobody can reach).",
            f"2. Write every type above into {own}.js: register each screen with bench.screen({{path, title, render}}) "
            "on its route (parameterised for records, as app/screens/item.js in the template shows), each with its "
            "type marker comment (`// T07`). Copy every label, column, tab, button and heading verbatim from the "
            "checklist and brief; every panel, tab, dialog and state the frames show; nothing they do not show.",
            "3. Every control the frames show enabled works with its standard behaviour (tabs switch, rows open "
            "their record, dialogs open over the page and close, forms post through bench.act), also when no frame "
            "shows it clicked: a form's primary button posts its form (with the recorded confirmation) and, when its "
            "label names a recorded screen the action leads to, opens it; text the recording shows clicked, or draws "
            "as a link and that names a recorded screen, opens that screen. Each keeps its recorded place and look. "
            "No recorded click is never a reason to leave a control without action; with no plausible recorded "
            "screen, decide yourself: keep it in place with its control type's standard behaviour on this page, "
            "never invent a screen, and list it under `decided`. A link only where the recording has one.",
            "4. Data comes from bench.state (read data/seed.json, or server.py's seeded_state, to see the fields). A field the seed "
            "lacks never stops a screen: render a surrogate of the recorded shape (same kind, length and format as "
            "the frame shows) and list it under `decided`; list each seed field you need under `seed` as its field, "
            "screen and frame, so the lead adds it. Never edit server.py, data/, app.css, app.js or index.html.",
        ]
    else:
        lines += [
            "0. First, the scoreboard's open items for your types: every item under \"Types to build or reach\" "
            "above, if there is that section (a type with no code is built before anything else), then those listed "
            "above under \"Open on the scoreboard\": a "
            "Fix first entry (an entry an agent cannot see: do exactly what the entry says, for every record of the "
            "template) and a look floor below its target; a walk class there is for reference only. For everything "
            "in that section and in the scoreboard: never reorder recorded rows, never add an entry the recording "
            "lacks, and never move an entry above the fold unless a RED line says the recording shows it there as the "
            "screen loads; an entry its own text says to check, keep or leave stays where it is. Then "
            f"`python3 {HERE}/scoreboard.py {root}` for the table: a row of your types whose look or text is below "
            "its target, or whose reach is not yes and a RED line names. These come before the critics' items: a "
            "screen nobody reaches scores nothing however well it is drawn.",
            f"1. Open items for your types: every line under your types' headings in each {root}/clone/private/"
            "review/diffs_*.md that is not marked `[x]` or `[-]`. Do not edit the diffs files: list the item text's "
            "first words you applied, by type, in your report; the main agent marks them.",
            f"2. Dead controls: with your server up (`cd {root} && nohup python3 server.py --port {port} > "
            f"clone/notes/srv-{port}.log 2>&1 & echo $! > clone/notes/srv-{port}.pid`), run "
            f"`python3 {V}/dead_controls.py --inert --base-url http://127.0.0.1:{port}` once and "
            f"`python3 {V}/sweep_controls.py --route <route> --base-url http://127.0.0.1:{port}` for each of your "
            "routes. A recorded control that either check lists as doing nothing gets what the frames show it doing; "
            "when no frame shows its click, it gets its control type's behaviour toward the recorded screen the "
            "inert check names. Never leave it without action, and never remove or restyle it; with no plausible "
            "recorded screen, keep its standard behaviour on its page and list it under `decided`.",
            "3. Read every frame listed above that you have not read, and fix every visible difference you see.",
        ]
    lines.append(f"- {CHROME_RULE}")
    lines += [
        "",
        "## The check that proves it (loop until it shows nothing to fix)",
        f"- For each of your screens: `python3 {HERE}/compare_sheet.py {root} --screens <sid> --pair` and Read the "
        "pair it prints (recording left, clone right). List every difference: missing regions, panels, columns, "
        "controls, icons, then colours, order, labels, sizes and spacing. Fix them all, re-shoot, Read again: at most "
        "2 rounds per screen, then commit it and go on (what is left goes in your report; fix units take it later).",
        f"- Then `python3 {HERE}/quick_check.py {root} --fast` once (it walks the golden paths through your screens).",
        "- Your checks are these two, plus curl or one page load while you write: compare_sheet is your screenshot of "
        "your render. A RED on your own screen (a missing control, a label not verbatim) is yours: fix it from the "
        "frames. A RED on a route or screen another unit owns, or in the seed or shell, is the lead's: name it in "
        "your report's questions and go on; never debug it. git: status, log, diff and show only; commit with "
        "commit_units.sh (running the shared checks, chasing walks through other units' screens and fighting git "
        "refusals spends the minutes your types need for code).",
        "",
        "## Commit and return",
        f"- Commit with `bash {V}/commit_units.sh {unit} {root}/{own}.js {root}/{own}.css {root}/{act}` as soon as your first screen renders, "
        "then after each screen, so the work is kept if the run stops. Your LAST commit, before you return, is "
        f"`bash {V}/commit_units.sh --final {unit} {root}/{own}.js {root}/{own}.css {root}/{act}` (it hands the files back to the lead).",
        "- If a message says FINISH NOW: make the --final commit at once and return.",
        f"- Stop your server by its pid file if you started one. Details (frames read, screens passed, what you "
        f"could not fix, questions) go in {root}/clone/notes/reports/{unit}.md, at most 40 lines.",
        '- Return only JSON: {"status": "done|partial", "sha": "<last commit>", "screens_passed": [..], '
        '"decided": [..], "seed": [{"field": "..", "screen": "sNNN", "frame": ".."}], "questions": [..], '
        '"applied": {"T07": ["first words of each item"]}}',
        "- `status` is `partial` ONLY when a type of yours has no code (name it in `questions`). Everything else you "
        "settle yourself with the recording-faithful default: an inert control, a missing seed field (a surrogate of "
        "the recorded shape), an unclear state; list each under `decided`, and each seed field you need under "
        "`seed` (field, screen and frame). `questions` is for what the recording cannot settle.",
    ]
    tids = group_tasks(root, unit.split("-", 1)[1]) if fix else []
    if tids:   # the same check the stop hold names (hooks/subagent_stop.py), so a fix never ships a broken golden
        lines += ["", "## Last, before your --final commit: the task check on your own server",
                  f"- Your screens serve task(s) {', '.join(tids)}. Run {task_check_line(root, tids, port)} and put "
                  "each RED line it prints, verbatim, in your report's questions; a RED on your own screen (a control "
                  "missing or not labelled as recorded) is yours to fix first, then run it again."]
    return "\n".join(lines) + "\n"


def verify_brief(root: Path, port: int) -> str:
    sha = ""
    try:
        import subprocess  # noqa: PLC0415
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, capture_output=True, text=True,
                             timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    base = f"http://127.0.0.1:{port}"
    return "\n".join([
        "bench-clone unit: verify-tasks", f"# Verifier brief: tasks of {root}", "",
        f"Project dir: {root} · commit {sha or 'HEAD'} · your port {port} · modes run-checks and disprove · "
        f"references {PLUGIN}/skills/build-environment/references/tasks.md",
        f"Start the app: `cd {root} && nohup python3 server.py --port {port} > clone/notes/srv-{port}.log 2>&1 & "
        f"echo $! > clone/notes/srv-{port}.pid`; stop it by that pid when done.", "",
        "## Deliverable",
        f"1. `python3 {V}/walk_golden.py --base-url {base}` (every task): report each RED line verbatim.",
        f"2. `python3 {V}/check_tasks.py --base-url {base}`: report each RED line verbatim, and each V15 WARN line "
        "(recorded work no task does).",
        "3. Disprove each task (task-critic): can its evals pass without doing the task (already true on the reset "
        "state, a shorter path, another record, the other decision, a step left out, a duplicate save)? Write each "
        f"wrong run you think passes as UI actions, the golden's own steps changed where the wrong run differs, to "
        f"{root}/clone/counterexamples/<task>-<n>.json "
        '{"task": "<id>", "golden": [steps], "expect": "fail", "why": "<one line>"}; '
        "write another correct way to do the task (other order, the goal's words only) with \"expect\": \"pass\". "
        f"Then `python3 {V}/check_tasks.py --task <id>` replays each file against the evals and REDs every one "
        "the evals get wrong; report those lines.",
        f"3b. Against the recording, starting from step 2's V15 lines: read the task's workflow in "
        f"{root}/clone/private/steps/ (and its frames' OCR text): does the golden do the recorded workflow end to end (every field the recording fills, its decision, "
        "its save), in the recorded order, on controls the recording shows? Is the goal ambiguous, or does it name "
        "the decision? Does each step_by_step line name the control its golden steps use? Two tasks of one workflow "
        "that are near copies? Does each rubric name a fact from the record?",
        f"4. Write the findings to {root}/clone/notes/reports/verify-tasks.md (task id | problem | evidence | the "
        "fix in the app or seed), at most 60 lines. Never edit app code, a goal or an eval.",
        '5. Return only JSON: {"status": "done", "red": <count>, "tasks_with_problems": [..]}', ""])


def phi_due(root: Path) -> bool:
    """A solo build's privacy reviewer is due: none launched yet and the fidelity review closed (work-list item 5's
    rule). Printed with the verifier's spawn line because a lead acts on a script's spawn line, and in stored builds it
    passed over the same request when it was one clause of the work list."""
    sys.path.insert(0, str(HOOKS))
    try:
        import holds  # noqa: PLC0415
        import opening  # noqa: PLC0415
        if holds.agents_run(root).get("phi-reviewer") or not opening._solo(root):
            return False
        return bool(opening.review_done(root) or opening._open(root, "review"))
    except Exception:
        return False


def phi_export(root: Path) -> tuple[str, Path | None]:
    """HEAD's tree exported to clone/evidence/export-<sha12> (git-ignored, apart from clone/private and its
    personal-data file, which the blind reviewer must never open). Made here, by the lead's own script: a helper's shell
    allows read-only git only, so the reviewer could not make it. (sha, dir), or (sha, None) when it failed."""
    import subprocess  # noqa: PLC0415
    sha = _git_out(root, "rev-parse", "HEAD")
    if not sha:
        return "", None
    exp = root / "clone" / "evidence" / f"export-{sha[:12]}"
    if exp.is_dir() and any(exp.iterdir()):
        return sha, exp
    try:
        tar = subprocess.run(["git", "archive", sha], cwd=root, capture_output=True, timeout=120, check=True).stdout
        tmp = exp.with_name(exp.name + ".part")   # extracted aside and renamed: a broken extract is never reused
        tmp.mkdir(parents=True, exist_ok=True)
        subprocess.run(["tar", "-x", "-C", str(tmp)], input=tar, capture_output=True, timeout=120, check=True)
        tmp.rename(exp)
        return sha, exp
    except (OSError, subprocess.SubprocessError):
        return sha, None


def phi_brief(root: Path, port: int) -> str:
    sha, exp = phi_export(root)
    out = root / "clone" / "evidence" / f"phi-review-{sha[:12] or 'HEAD'}"
    return "\n".join([
        f"# Privacy reviewer brief: {root}", "",
        f"Project dir: {root} · release sha {sha or 'HEAD'} · export dir "
        f"{exp if exp else 'none (the export failed: review the tracked files, `git ls-files`)'} · your port {port} · "
        f"deliverable {out}.txt (findings in {out}.tsv beside it)",
        f"Start the app: `cd {root} && nohup python3 server.py --port {port} > clone/notes/srv-{port}.log 2>&1 & "
        f"echo $! > clone/notes/srv-{port}.pid`; stop it by that pid when done.", "",
        "Review the export, its git history and the running clone as your agent file says; never edit anything but "
        "your deliverable. Return only JSON: "
        '{"verdict": "CLEAN|FINDINGS|COULD NOT REVIEW", "findings": <count>, "report": "<deliverable path>"}', ""])


def phi_spawn(root: Path, port: int, also: bool) -> str:
    out = root / "clone" / "private" / "fanout"
    out.mkdir(parents=True, exist_ok=True)
    p = out / "phi-review.md"
    p.write_text(phi_brief(root, port))
    return (f"fanout: privacy reviewer brief -> {p}\n{'In the same message, also spawn' if also else 'Spawn'} ONE "
            "Agent: subagent_type bench-clone:phi-reviewer, run_in_background: true, description phi-review, prompt: "
            f"\"Read {p} and do exactly what it says; it is your whole brief.\" It never edits: apply each finding it "
            "reports in the app, seed or task files.")


TASK_SLOTS = 8   # task files a task unit owns: the flow and novel tasks of its workflow (unused ones stay unwritten)
TASK_UNITS_LIVE = 3   # task units running at once (one server and one browser each)

REQUEST_TASK_WORDS = re.compile(r"\b(tasks?|evals?|golden|goal)\b", re.I)


def request_task_lines(root: Path, cap: int = 1500) -> str:
    """The request's own lines about tasks (clone/private/request.txt), verbatim, for every task-builder brief: the
    builders never see the request, and its task requirements bind them as they bind the lead."""
    try:
        text = (root / "clone" / "private" / "request.txt").read_text(errors="replace")
    except OSError:
        return ""
    keep = [ln.strip() for ln in text.splitlines() if ln.strip() and REQUEST_TASK_WORDS.search(ln)]
    return "\n".join(keep)[:cap]


def _slot_names(fs: list[Path]) -> str:
    """The free task files a unit writes into, in order: 'a-2.json, a-3.json, ...' (no file left: say so)."""
    if not fs:
        return "no further file (every slot is written: stop after this one)"
    return ", ".join(f.name for f in fs[:2]) + (", ..." if len(fs) > 2 else "")


def task_unit_brief(root: Path, unit: str, wf: str, key: str, steps: list[Path], port: int,
                    repair: dict | None = None, written: list[Path] | None = None,
                    own: list[Path] | None = None) -> str:
    """The brief of one task unit (a bench-clone:task-builder): the task standard (the text the lead, every builder
    and the critic get), its own files, its loop.
    `repair` ({file, id, line, step}): a repair unit of one written task whose golden fails, owning only it."""
    sys.path.insert(0, str(HOOKS))
    import guides  # noqa: PLC0415
    written = written or []
    own = [repair["file"]] if repair else own if own is not None else [
        f for f in (root / "clone" / "tasks" / f"{key}-{n}.json" for n in range(1, TASK_SLOTS + 1)) if not f.exists()]
    if not own:
        raise ValueError(f"{unit}: no task file left for workflow {wf}")
    base = f"http://127.0.0.1:{port}"
    nums = [int(x.group(1)) if (x := re.search(r"-(\d+)\.json$", f.name)) else -1 for f in own]
    contiguous = len(own) >= 3 and nums == list(range(nums[0], nums[0] + len(nums)))
    files = (f"{own[0]} to {own[-1].name} (one file per task)" if contiguous else " and ".join(str(f) for f in own)) + (
        "" if repair else f", your report clone/notes/reports/{unit}.md and your plan clone/private/task_plan-{key}.md")
    if repair:
        deliver = [
            f"## The failing check (task `{repair['id']}`; the task check's own lines)", repair["line"],
            f"Failing step: {repair['step'] or 'none named: read the line above'}", "",
            "## Deliverable and the loop that proves it",
            f"1. Read {own[0].name}, the recorded steps of its workflow and their frames; fix the task (golden, evals, "
            "goal, step_by_step) from the recording as the line's remedy says, starting at the failing step. Never "
            "weaken an eval so the task passes; the golden must do the recorded work.",
            f"2. Loop until it shows no RED: `cd {root} && python3 {V}/check_tasks.py --task {repair['id']} --base-url "
            f"{base}` (foreground). A RED that needs the app or the seed changed (a control missing or labelled "
            "otherwise than the recording shows, a missing record) is not yours: put it in your report's questions "
            "with the exact fix and the screen, and return."]
    else:
        deliver = [
            "## Deliverable and the loop that proves it",
            f"0. Plan first: if clone/private/task_plan.md has entries for workflow `{wf}`, start from them; either way "
            f"write its work table in clone/private/task_plan-{key}.md (yours): each change the recording saves, the "
            "decision (the option the recording picks, and every exception path the recordings show), the screens with deciding facts, the "
            "records next to the worked one, each fact a saved note must carry; then one entry per task that covers rows.",
            (f"1. Already written for this workflow (not yours: keep them, never copy them): "
             f"{', '.join(f.name for f in written)}. Your tasks are the plan's other entries: " if written else
             f"1. Write task 1 ({own[0].name}): the workflow's anchor, by the standard above. Then ") + "the distinct further "
            "tasks of this workflow: up to 2 more flow tasks (the recorded work on another seeded record whose facts "
            "lead to the recorded result), then novel tasks (other real work on the recorded screens: a correction "
            "found by comparing records, a lookup joining screens, an exception path the recordings show; never the "
            f"same path with only the option changed), each on its own record, metadata.track set; standard items 1 and 7, in "
            f"{_slot_names(own if written else own[1:])}. For each, write down the three most plausible wrong runs and the eval each fails. A task "
            "that needs a record no recorded row gives: first look in data/ for a seeded row whose data already leads "
            "there (seeds carry rows the recordings never show) and use it. Only when none fits, write one line per "
            "record in your report starting `seed:`: its list, then the exact row as JSON in the shape of that list's "
            "rows (to append after the recorded rows), and go on with the other tasks: the seed is the lead's, and once the lead adds those rows your unit "
            "runs again for the tasks they allow.",
            f"2. Loop on each task until it shows no RED: `cd {root} && python3 {V}/check_tasks.py --task <id> --base-url {base}` "
            "(foreground: you are a background agent), read every RED line and fix the task (golden, evals, goal, "
            "step_by_step) as its remedy says. A RED that needs the app or the seed changed is the lead's: a missing record "
            "goes in your report as a `seed:` line, anything else (a missing field, a control that does not work) in "
            "its questions with the exact fix; go on with the other tasks. A RED in the app on the route all your tasks share "
            "never stops you: write every planned task anyway, name that RED once in your questions, and return; the lead "
            "fixes the app, and the task check's REDs send a repair unit to each task it leaves failing. A condition in a plan (\"only if the first passes\") never "
            "gates your tasks."]
    own_s = " ".join(str(f) for f in own)
    return "\n".join([
        f"bench-clone unit: {unit}",   # the SubagentStop hook reads the unit from this first line (saves its report)
        f"# Unit {unit} ({'golden repair' if repair else 'tasks'}) in {root}", "",
        f"Project dir: {root}. Your workflow: `{wf}` (put exactly this in each task's `workflow` field). You own exactly "
        f"{files}; every other file is someone else's: the app, the seed (server.py, data/) and the "
        "shell are the lead's, the screens are the builders'. Other units work in this checkout at the same time.",
        f"Your port: {port}. Start the app: `cd {root} && nohup python3 server.py --port {port} > "
        f"clone/notes/srv-{port}.log 2>&1 & echo $! > clone/notes/srv-{port}.pid` (restart it after the lead commits "
        "a seed or server change); stop it by that pid when you return.",
        "Recorded steps of the workflow recordings (yours is the one this workflow names; read it and its step "
        "frames first): " + ", ".join(str(f) for f in steps), f"Goal stub: {root}/clone/private/goals.json key `{wf}`.",
        "This brief replaces the one-task scope of your agent file: you own exactly the files above.",
        "", "## The task standard (verbatim)", guides.TASK_STANDARD, ""]
        + (["## The request's own task lines (verbatim; they bind you as they bind the lead)", req, ""] if (req := request_task_lines(root)) else [])
        + deliver + [
        f"3. Commit with `bash {V}/commit_units.sh {unit} {own_s}` after each GREEN; your LAST commit is "
        f"`bash {V}/commit_units.sh --final {unit} {own_s}`. If a message says FINISH NOW: make the --final "
        "commit at once and return. Your claim lapses 20 minutes after your last commit, and a lapsed claim lets another "
        f"unit take your files: when a check loop runs long, renew it with `bash {V}/commit_units.sh --claim {unit} "
        f"{own_s}`.",
        f"4. Report in {root}/clone/notes/reports/{unit}.md (at most 40 lines; required output that a hook reads to "
        "know your unit returned, not documentation: write it even when you wrote no task). Return only JSON: "
        '{"status": "done|partial", "sha": "<last commit>", "green": [..], "red": [..], '
        '"questions": [..]}', ""])


def critic_spawn(root: Path, port: int, ids: list[str]) -> str:
    """The brief and spawn line of one background bench-clone:task-critic over the task set (ids: the tasks it must
    review). Printed by --task-critic and with --task-units whenever worklist.task_critic_due names tasks, because a
    lead acts on a script's spawn line, and stored builds passed over the critic when only the work list named it."""
    out = root / "clone" / "private" / "fanout"
    out.mkdir(parents=True, exist_ok=True)
    p = out / "task-critic.md"
    p.write_text("\n".join([
        "bench-clone unit: taskcritic", f"# Task critic brief: {root}", "",
        f"Project dir: {root} · plugin dir {PLUGIN} · your port {port} · review first: {', '.join(ids)} (then the "
        "rest of clone/tasks/*.json)",
        f"Start the app: `cd {root} && nohup python3 server.py --port {port} > clone/notes/srv-{port}.log 2>&1 & "
        f"echo $! > clone/notes/srv-{port}.pid`; stop it by that pid when done.", "",
        "Review the tasks as your agent file says; write only clone/private/review/tasks.critic.md. Return only JSON: "
        '{"tasks": <count>, "red": <count>, "report": "clone/private/review/tasks.critic.md"}', ""]))
    return (f"fanout: task critic brief -> {p} ({len(ids)} task(s) unreviewed)\nSpawn ONE "
            "Agent: subagent_type bench-clone:task-critic, run_in_background: true, description task-critic, prompt: "
            f"\"Read {p} and do exactly what it says; it is your whole brief.\" Keep working while it runs; send each "
            "RED line of clone/private/review/tasks.critic.md to that task's builder (or fix the task or record "
            "yourself), never a goal or eval edited to move a score.")


def task_units(root: Path, lo: int) -> int:
    sys.path.insert(0, str(HOOKS))
    import worklist  # noqa: PLC0415
    flows = worklist.workflows(root)
    if not flows:
        print("fanout: no recorded workflows (clone/private/goals.json wf-* or the brief's workflow lines)")
        return 2
    tfs = worklist.task_files(root)
    have = {k: [f for f in tfs if worklist.task_workflow(f) and worklist._wf_key(worklist.task_workflow(f))
                == worklist._wf_key(wf)] for k, wf in enumerate(flows)}   # tasks already written per workflow
    steps = []
    for f in sorted((root / "clone" / "private" / "steps").glob("*.md")):
        try:
            with open(f, errors="replace") as fh:
                if "workflow recording" in fh.readline():
                    steps.append(f)
        except OSError:
            pass
    out = root / "clone" / "private" / "fanout"
    out.mkdir(parents=True, exist_ok=True)
    busy = live_units(root)
    room = TASK_UNITS_LIVE - sum(1 for u in busy if re.fullmatch(r"task-\d+", u))   # each runs a server and a browser
    claims, prompts = [], []
    for k, wf in enumerate(flows):
        unit = f"task-{k + 1}"
        if worklist.unit_ran(root, k):
            print(f"- {unit}: skipped, its report is in (clone/notes/reports/{unit}.md)")
            continue
        if unit in busy:
            print(f"- {unit}: skipped, still running")
            continue
        if room <= 0:
            print(f"- {unit}: next time (at most {TASK_UNITS_LIVE} task units run at once; run --task-units again "
                  "when one returns)")
            continue
        key = re.sub(r"[^a-z0-9]+", "-", worklist._wf_key(wf).lower()).strip("-") or f"wf{k + 1}"
        own = [f for f in (root / "clone" / "tasks" / f"{key}-{n}.json" for n in range(1, TASK_SLOTS + 1))
               if not f.exists()]   # a file on disk is someone's task, whatever workflow it names
        if not own:
            print(f"- {unit}: skipped, all {TASK_SLOTS} task files of this workflow are written")
            rep = root / "clone" / "notes" / "reports" / f"{unit}.md"
            if rep.is_file():   # no slot for a re-run: its asks are closed, never a workflow held open for good
                with rep.with_suffix(".rerun").open("a") as fh:
                    fh.write(f"{rep.stat().st_mtime:.0f}\n")
            continue
        room -= 1
        rep = root / "clone" / "notes" / "reports" / f"{unit}.md"
        rerun = (f" && echo {rep.stat().st_mtime:.0f} >> {rep.with_suffix('.rerun')}" if rep.is_file() else "")
        p = out / f"{unit}.md"
        p.write_text(task_unit_brief(root, unit, wf, key, steps, lo + 40 + k, written=have[k], own=own))
        print(f"- {unit}: workflow {k + 1} -> {p}")
        claims.append(f"bash {V}/commit_units.sh --claim {unit} " + " ".join(str(f) for f in own) + rerun)
        prompts.append(f"{unit}: \"Read {p} and do exactly what it says; it is your whole brief.\"")
    due = worklist.task_critic_due(root)
    if not claims:
        print("fanout: every recorded workflow has a task or a running unit; nothing to start")
        if due:
            print(critic_spawn(root, lo + 32, due))
        return 0
    print(f"\n1. Claim every unit's files (one Bash call):\ncd {root} && " + "; ".join(claims))
    print("\n2. Spawn every unit in ONE message: one Agent call each, subagent_type bench-clone:task-builder, "
          "run_in_background: true, description the unit id, prompt:")
    print("\n".join(prompts))
    print("\n3. While they run: fix the app and seed items their reports name (records, fields, controls), the "
          "screens' open items, and run the checks in the background. Never edit a unit's task file while it runs.")
    if due:
        print("\n4. In the same message as step 2, also: " + critic_spawn(root, lo + 32, due))
    return 0


V2_RED = re.compile(r"^RED (\S+) V2:? (.*)$")
STEP = re.compile(r"step (\d+) ((?:click|fill|select|hover|drag) .*?): (.*?) \(at (https?://[^)\s]+)\)")
MISSING = re.compile(r"no visible (?:control showing|field labelled) (['\"])(.+?)\1")
# a step that throws the same error on three walks (walk_golden); the step and its golden line are the task file's
THROWS = re.compile(r"step (\d+) (.*?) throws .* on three golden walks")


def _norm(s: str) -> str:
    return " ".join(str(s).casefold().split())


def failing_goldens(root: Path, files: dict[str, Path]) -> tuple[bool, list[dict], list[dict]]:
    """The task check's REDs per task, read as the build hold reads them (build_hold._task_logs/_covers):
    for each task (files: {id: task file}) its newest check_tasks log that covered it, full or --task. Returns (any
    log, fresh, stale): one {id, line, step, label, path, infra, log} per task whose newest covering result is RED,
    fresh when that log tested a clean build whose shipped files are the tree's now and started after the task file's
    last change (build_hold._task_fresh), else stale with `why`. The step, the control it could not find (label) and
    the page it was on (path) come from its golden replay line (V2), when it has one; infra: the check itself failed."""
    sys.path.insert(0, str(HOOKS))
    import build_hold  # noqa: PLC0415
    logs = build_hold._task_logs(root)
    wide = build_hold.app_wide_unread(root, files)   # the '*' V18 row's replies: an app fault, never a task unit's

    def app_wide(ln: str) -> bool:
        m = build_hold.V18_TASK_RE.match(ln)
        return bool(m and wide) and set(x.strip() for x in m.group(2).split(", ")) <= wide
    fresh, stale = [], []
    for tid, f in files.items():
        hit = None
        for _, p, text, ids in logs:
            c = build_hold._covers(text, ids, tid, len(files))
            if c is None:
                break
            if c:
                hit = (p, text)
                break
        if hit is None:
            continue
        p, text = hit
        reds = [ln for ln in text.splitlines() if ln.startswith(f"RED {tid} ") and not app_wide(ln)]
        if not reds:
            continue   # its newest covering check passes it (an app-wide unread reply is the '*' row's, no task's)
        v2 = next((ln for ln in reds if V2_RED.match(ln)), None)
        s = STEP.search(v2) if v2 else None
        miss = MISSING.search(s.group(3)) if s else None
        w3 = THROWS.search(v2) if v2 else None   # rerunning will not help, the golden step is rewritten
        it = {"id": tid, "line": v2 or "\n".join(reds[:5]), "log": p.name,
              "step": f"step {s.group(1)} {s.group(2)}: {s.group(3)}" if s else
              f"step {w3.group(1)} {w3.group(2)}: throws on three golden walks" if w3 else None,
              "label": miss.group(2) if miss else None,
              "path": urllib.parse.urlsplit(s.group(4)).path or "/" if s else None,
              "infra": bool(v2) and len(reds) == 1 and not w3 and (
                  "could not run to its end" in v2 or "fault in the check" in v2)}
        why = build_hold._task_fresh(root, text, f)
        (stale if why else fresh).append(dict(it, why=why) if why else it)
    return bool(logs), fresh, stale


CHECKLIST_LINE = re.compile(r"^\[\d+,\s*\d+\]\s*(.*)$")   # prep.py: "[x,y] text", one on-screen line per row
JS_STR = re.compile(r"""(['"`])((?:(?!\1)[^\\\n]|\\.)*)\1""")   # a string literal in the screen code
JS_NODE = re.compile(r">([^<>{}\n]+)<")                          # a text node in its markup


def recorded_labels(checklist: Path) -> set[str]:
    """The whole on-screen lines a screen's recording shows (its checklist.txt), normalised; a label matches only a
    whole line, never part of one."""
    try:
        rows = checklist.read_text(errors="replace").splitlines()
    except OSError:
        return set()
    return {_norm(m.group(1)) for r in rows if (m := CHECKLIST_LINE.match(r.strip())) and m.group(1).strip()}


def app_shows(files: list[Path], label: str) -> bool:
    """Does the app's code already carry this whole label (a string literal or a text node)? Then the control exists
    and the golden missed the step that shows it."""
    want = _norm(label)
    for f in files:
        try:
            src = f.read_text(errors="replace")
        except OSError:
            continue
        if any(_norm(m.group(2)) == want for m in JS_STR.finditer(src)) or \
                any(_norm(m.group(1)) == want for m in JS_NODE.finditer(src)):
            return True
    return False


def app_code(root: Path) -> list[Path]:
    """Every file whose text a page of the app can show: each unit's screens (a family frame owner's file among them),
    the form actions, and the lead's shell (app/*.js, app/index.html)."""
    return sorted([*(root / "app" / "screens").glob("*.js"), *(root / "actions").glob("*.py"),
                   *(root / "app").glob("*.js"), *(root / "app").glob("*.html")])


def app_owner(root: Path, label: str | None, path: str | None, types: dict, routes: dict, groups: dict,
              plan: dict | None = None):
    """(group, [sids]) only when a golden fails on app code: the recorded screen at the page the step failed on (its
    route serves that path) shows a line that is exactly the label (whole, case and spacing aside), AND no app code a
    page renders has it (a frame tab is in the family frame owner's file, a nav item in the lead's
    shell, so a label anywhere in app_code is the golden's). A missing control recorded on that screen goes to the
    group of that screen, except a frame control: on a page of a shared frame family (frames.json), a label recorded on
    the screens of 2+ of the family's types is the frame's, and goes to the family's frame owner (never another unit:
    a second copy of one frame control is what one frame owner prevents). Anything else, the default, is the task
    file's: a label shortened or mistyped in the golden, or a label recorded on another screen (the golden skipped the
    tab or row that opens it)."""
    if not label or not path:
        return None
    sids = [s for s, r in routes.items() if same_page(r, path)]
    pv = root / "clone" / "private"
    rec = lambda s: _norm(label) in recorded_labels(pv / "packets" / s / "checklist.txt")  # noqa: E731
    for g, ts in sorted(groups.items()):
        mine = [s for t in ts if t in types for s in types[t]["screens"] if s in sids]
        shown = [s for s in mine if rec(s)]
        if not shown:
            continue
        if app_shows(app_code(root), label):
            return None
        every = sorted(set(routes.values()))
        for f, e in (plan or {}).items():
            if not isinstance(e, dict) or not e.get("owner") or not any(
                    shows_frame(routes[s]) and family(routes[s], every) == f for s in shown):
                continue
            fam = [t for t in e.get("types") or [] if t in types]
            if sum(1 for t in fam if any(rec(s) for s in types[t]["screens"])) >= 2:
                o = str(e["owner"])
                return o, [s for t in fam if t in groups.get(o, []) for s in types[t]["screens"]] or shown
        return g, shown
    return None


def app_repair_brief(root: Path, unit: str, g: str, sids: list[str], items: list[dict], frames: dict, routes: dict,
                     port: int, plan: dict | None = None) -> str:
    """The brief of a fix unit for goldens that fail on its screens' code: its own files, the check's lines, its loop."""
    own = [root / "app" / "screens" / f"{g}.js", root / "app" / "screens" / f"{g}.css", root / "actions" / f"{g}.py"]
    own_s = " ".join(str(f) for f in own)
    base = f"http://127.0.0.1:{port}"
    lines = [f"# Unit {unit} (golden repair, app) in {root}", "",
             f"Project dir: {root}. You own exactly {own[0]} (and {own[1]}, and {own[2]} for the form actions your "
             "screens post); every other file is someone else's: the task files are the task units' and the lead's, the "
             "seed and shell the lead's. Never edit a task file: the golden names what the recording shows.",
             f"Your port: {port}. Start the app: `cd {root} && nohup python3 server.py --port {port} > "
             f"clone/notes/srv-{port}.log 2>&1 & echo $! > clone/notes/srv-{port}.pid`; stop it by that pid when you "
             "return.", "", "## Goldens that fail on your screens (the task check's own lines)"]
    for it in items:
        lines += [f"- task `{it['id']}`: {it['step']}", f"  {it['line']}"]
    lines += ["", "## Your screens at those pages"]
    for s in sids:
        lines.append(f"- {s} route {routes.get(s)}; checklist {root}/clone/private/packets/{s}/checklist.txt; frames:")
        lines += [f"  - {root / f}" for f in frames.get(s, [])]
    ids = " ".join(it["id"] for it in items)
    lines += ["", "## Deliverable and the loop that proves it",
              "1. Each failing step names a control its page's recording shows (the checklist above has its label): "
              "make that control show its recorded label verbatim, or add it where the frames show it, with its "
              "standard behaviour. Keep everything else as it is. A control of a shared record-page frame (below, if "
              "any) belongs in that frame, drawn once by its owner, never in a page's body.",
              f"2. Loop until no RED: `cd {root} && python3 {V}/check_tasks.py --task {ids} --base-url {base}` "
              "(foreground). A RED in a task file or the seed is not yours: put it in your report's questions.",
              f"3. Commit with `bash {V}/commit_units.sh {unit} {own_s}` after each fix; your LAST commit is "
              f"`bash {V}/commit_units.sh --final {unit} {own_s}`. If a message says FINISH NOW: make the --final "
              "commit at once and return.",
              f"4. Report in {root}/clone/notes/reports/{unit}.md (at most 40 lines). Return only JSON: "
              '{"status": "done|partial", "sha": "<last commit>", "green": [..], "red": [..], "questions": [..]}', ""]
    return "\n".join(lines + frame_lines(g, plan or {}, fix=True))


def task_files_by_id(root: Path) -> dict[str, Path]:
    """{task id: task file} of every written task (its `id`, else the file name)."""
    sys.path.insert(0, str(HOOKS))
    import worklist  # noqa: PLC0415
    files: dict[str, Path] = {}
    for f in worklist.task_files(root):
        try:
            files.setdefault(str(json.loads(f.read_text()).get("id") or f.stem), f)
        except (OSError, ValueError, AttributeError):
            files.setdefault(f.stem, f)
    return files


def repair_owned(root: Path, tid: str, f: Path, busy: dict) -> str | None:
    """The live unit already on task tid's repair: one whose claim covers its task file, or a running fix unit whose
    brief names it; None when no live unit has it (--repair would print a unit for it)."""
    sys.path.insert(0, str(V))
    import unit_claims  # noqa: PLC0415
    for path in (str(f), str(f.relative_to(root)) if f.is_relative_to(root) else str(f)):
        if (u := unit_claims.owner(path, busy)):
            return u
    for u in busy:
        if u.startswith("fix-"):
            try:
                brief = (root / "clone" / "private" / "fanout" / f"{u}.md").read_text(errors="replace")
            except OSError:
                continue
            # only a repair brief's own item line ("- task `<id>`: ...") owns a task: a look-fix brief lists every
            # task its screens serve, and a task-file fault never touches that unit's files
            if re.search(rf"(?m)^- task `{re.escape(tid)}`:", brief):
                return u
    return None


def repair_route(root: Path, items: list[dict], files: dict[str, Path], busy: dict) -> tuple[dict, list]:
    """--repair's routing and its ONE ownership rule, shared with the hook's --repair line (post_tool.repair_line) so
    the line names exactly the tasks --repair gives a unit. Each RED item that is no fault in the check goes to the
    fix unit owning a page's screen file when app_owner proves the app lacks a control recorded on that very screen,
    else to the task unit owning its file. A task is already owned (no unit; wait for the live one) when a live unit
    has it (repair_owned), its unit is live, or, for a fix unit, that group's screen builder is live (its claim would
    be refused). Returns ({unit: spec}, [(item, unit, owner)] of the owned)."""
    types, routes = types_of(root), routes_of(root)
    try:
        groups = json.loads((root / "clone" / "private" / "fanout" / "groups.json").read_text())
    except (OSError, ValueError):
        groups = {}
    try:   # who draws each shared record-page frame
        plan = json.loads((root / "clone" / "private" / "fanout" / "frames.json").read_text())
        plan = plan if isinstance(plan, dict) else {}
    except (OSError, ValueError):
        plan = {}
    units: dict[str, dict] = {}
    owned: list = []
    for it in items:
        if it["infra"]:
            continue
        own = app_owner(root, it["label"], it["path"], types, routes, groups, plan)
        unit = f"fix-{own[0]}" if own else f"task-{files[it['id']].stem}"
        by = (repair_owned(root, it["id"], files[it["id"]], busy) or (unit if unit in busy else None)
              or (f"build-{own[0]}" if own and f"build-{own[0]}" in busy else None))
        if by:
            owned.append((it, unit, by))
        elif own:
            u = units.setdefault(unit, {"g": own[0], "sids": [], "items": []})
            u["sids"] += [s for s in own[1] if s not in u["sids"]]
            u["items"].append(it)
        else:   # the default: the task unit, which returns an app item as a question
            units[unit] = {"item": it, "file": files[it["id"]]}
    return units, owned


def repair_units(root: Path, lo: int) -> int:
    """--repair: one unit per task whose newest task check is RED, spawned by the lead instead of repairing
    them itself: by default a task unit owning that task's file; the fix unit owning a page's screen file only when
    app_owner proves the app lacks a control recorded on that very screen (one brief per fix unit)."""
    sys.path.insert(0, str(HOOKS))
    import worklist  # noqa: PLC0415
    files = task_files_by_id(root)
    any_log, items, stale = failing_goldens(root, files)
    if not any_log:
        print("fanout: no task check log in clone/evidence (check_tasks-*.log): run check_tasks.py in the background "
              "first, then --repair")
        return 2
    for it in stale:
        print(f"- {it['id']}: RED in {it['log']}, but that check is stale ({it['why']}); no unit: run check_tasks.py "
              "--task " + it["id"] + " on HEAD, then --repair again")
    if not items:
        if stale:
            return 2
        print("fanout: every task's newest task check passes its golden; nothing to repair")
        return 0
    frames, routes = frames_of(root), routes_of(root)
    try:   # who draws each shared record-page frame
        plan = json.loads((root / "clone" / "private" / "fanout" / "frames.json").read_text())
        plan = plan if isinstance(plan, dict) else {}
    except (OSError, ValueError):
        plan = {}
    steps = sorted((root / "clone" / "private" / "steps").glob("*.md"))
    out = root / "clone" / "private" / "fanout"
    out.mkdir(parents=True, exist_ok=True)
    print(f"fanout --repair: {len(items)} RED task(s) in their newest task checks")
    for it in items:
        if it["infra"]:
            print(f"- {it['id']}: its replay stopped on a fault in the check, not the task; no unit: run the task check "
                  "again")
    units, owned = repair_route(root, items, files, live_units(root))
    for it, unit, by in owned:
        print(f"- {it['id']} ({unit}): skipped, {by} is still running on it or its files; run --repair again once it "
              "reports")
    claims, prompts, unit_type = [], [], {}
    first = lo + 40 + len(worklist.workflows(root))   # after the task units' ports (lo+40+k, one per workflow)
    for k, (unit, u) in enumerate(sorted(units.items())):
        p = out / f"{unit}.md"
        port = first + k
        if "g" in u:
            g = u["g"]
            p.write_text(app_repair_brief(root, unit, g, u["sids"], u["items"], frames, routes, port, plan))
            paths = [root / "app" / "screens" / f"{g}.js", root / "app" / "screens" / f"{g}.css", root / "actions" / f"{g}.py"]
            print(f"- {unit}: app code, task(s) {', '.join(i['id'] for i in u['items'])} fail on {', '.join(u['sids'])} "
                  f"-> {p}")
        else:
            wf = worklist.task_workflow(u["file"]) or "(the task's own `workflow` field)"
            p.write_text(task_unit_brief(root, unit, wf, "", steps, port, dict(u["item"], file=u["file"])))
            paths = [u["file"]]
            unit_type[unit] = "task-builder"
            print(f"- {unit}: task file {u['file'].name} ({u['item']['step'] or 'evals do not hold'}) -> {p}")
        claims.append(f"bash {V}/commit_units.sh --claim {unit} " + " ".join(str(x) for x in paths))
        prompts.append(f"{unit} (subagent_type bench-clone:{unit_type.get(unit, 'builder')}): \"Read {p} and do exactly "
                       "what it says; it is your whole brief.\"")
    if not claims:
        return 0
    print(f"\n1. Claim every unit's files (one Bash call; spawn only the units it prints CLAIMED for):\ncd {root} && "
          + "; ".join(claims))
    print("\n2. Spawn every unit in ONE message: one Agent call each, with the subagent_type named on its line, "
          "run_in_background: true, description the unit id, prompt:")
    print("\n".join(prompts))
    print("\n3. Do not repair these goldens yourself: keep working on what no unit owns, and apply the app and seed "
          "items their reports name. Run the task check again once they have reported.")
    return 0


PRIVACY_UNIT = "privacy"


def privacy_brief(root: Path, own: list[Path]) -> str:
    own_s = " ".join(str(f) for f in own)
    sg = PLUGIN / "skills" / "build-environment" / "scripts" / "surrogates.py"
    return "\n".join([
        f"# Unit {PRIVACY_UNIT} (privacy pass) in {root}", "",
        f"Project dir: {root}. You own exactly {own_s} (the app, its form actions, its data and the seed) until your --final commit; "
        "every unit that held files there has finished (task units may still run; their commits leave your files out). Names and IDs come only from the surrogate map (clone/private/surrogates-*.json).",
        "Never print, copy or quote a recorded value: in your notes and report name a file:line and a class only.", "",
        "## Deliverable and the loop that proves it",
        f"1. `python3 {HERE}/privacy_fix.py {root}`: every recorded value left in the clone's files becomes its "
        "surrogate, in place (it prints counts only).",
        f"2. Commit: `bash {V}/commit_units.sh {PRIVACY_UNIT} {own_s}` (the pre-commit scrub runs too).",
        f"3. `bash {V}/privacy_gate.sh {root}` (foreground). For each RED line in your files: replace the value with "
        f"its surrogate from the map (`python3 {sg} apply` for text, or the value the map gives); a recorded brand "
        "gets an invented name. Never a made-up person's name. Commit, then run the gate again; loop until "
        "`RESULT: GREEN`. A RED in a file outside your paths (a task file, STATUS.md) goes in your report's questions "
        "with its file:line and class.",
        f"4. Your LAST commit is `bash {V}/commit_units.sh --final {PRIVACY_UNIT} {own_s}` (it hands the files back "
        "to the lead). If a message says FINISH NOW: make the --final commit at once and return.",
        f"5. Report in {root}/clone/notes/reports/{PRIVACY_UNIT}.md (at most 40 lines). Return only JSON: "
        '{"status": "done|partial", "sha": "<last commit>", "gate": "GREEN|RED", "questions": [..]}', ""])


PRIVACY_PATHS = ("app", "actions", "data", "server.py")


def privacy_paths_held(root: Path, paths: list[str]) -> bool:
    """Does a claim on these repo paths reach into a privacy-claimed path (one inside it, or a folder above it)?"""
    for x in paths:
        x = str(x).rstrip("/")
        x = x[len(str(root)) + 1:] if x.startswith(str(root) + "/") else x
        if any(x in ("", ".") or x == q or x.startswith(q + "/") or q.startswith(x + "/") for q in PRIVACY_PATHS):
            return True
    return False


def privacy_unit(root: Path) -> int:
    """--privacy: one privacy unit claiming app/, actions/, data/ and server.py, once every unit whose claim holds
    files there is --final. A unit owning only task files (a task unit) does not delay it; a later commit of its
    that touches the privacy unit's paths leaves them out (commit_units.sh)."""
    busy = live_units(root)
    if PRIVACY_UNIT in busy:
        print(f"fanout: the {PRIVACY_UNIT} unit is still running; nothing to start")
        return 0
    busy = {u: ps for u, ps in busy.items() if privacy_paths_held(root, ps)}
    if busy:
        print(f"fanout: --privacy refused: {', '.join(sorted(busy))} still hold(s) a live claim (no --final commit "
              "yet). Run --privacy again once each has reported. Why: the privacy unit claims app/, actions/, "
              "data/ and server.py, where those units' files are, and scrubs files nobody else is editing.")
        return 2
    own = [root / "app", root / "actions", root / "data", root / "server.py"]
    out = root / "clone" / "private" / "fanout"
    out.mkdir(parents=True, exist_ok=True)
    p = out / f"{PRIVACY_UNIT}.md"
    p.write_text(privacy_brief(root, own))
    print(f"fanout: privacy unit brief -> {p}")
    print(f"\n1. Claim its files (one Bash call):\ncd {root} && bash {V}/commit_units.sh --claim {PRIVACY_UNIT} "
          + " ".join(str(x) for x in own))
    print(f"\n2. Spawn it: one Agent call, subagent_type bench-clone:builder, run_in_background: true, description "
          f"{PRIVACY_UNIT}, prompt: \"Read {p} and do exactly what it says; it is your whole brief.\"")
    print("\n3. Do not do the privacy pass yourself; your commits leave its files out until its --final commit.")
    return 0


def live_units(root: Path) -> dict[str, list[str]]:
    """The units with a live claim in this repo (unit_claims.live), {} when there are none or no repo."""
    import subprocess
    try:
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root,
                                capture_output=True, text=True, check=True).stdout.strip()
        sys.path.insert(0, str(V))
        import unit_claims
        import os
        ttl = float(os.environ.get("BENCH_UNITS_CLAIM_TTL") or unit_claims.CLAIM_TTL)  # the TTL commit_units.sh uses
        return {} if unit_claims.finishing(str(root)) else unit_claims.live(str(Path(common) / "bench-units" / "claims"),
                                                                           ttl)
    except (OSError, subprocess.CalledProcessError, ImportError):
        return {}


def open_types(root: Path) -> set[str] | None:
    """The screen types still open (scoreboard.open_types: not built, not visible, below the look target, never
    scored, an open critic item); None when the scoreboard cannot say (then every group gets its fix unit)."""
    try:
        import scoreboard
        return set(scoreboard.open_types(scoreboard.collect(root), unmeasured=True))
    except Exception:  # noqa: BLE001
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project")
    ap.add_argument("--fix", action="store_true", help="fix units over the build units' files")
    ap.add_argument("--groups", type=int, default=0, help="number of groups (default: one per 45 recorded frames, 2 to 6, at most the concurrency)")
    ap.add_argument("--tasks", action="store_true", help="the brief for one background verifier of every task")
    ap.add_argument("--task-units", action="store_true", help="one task-writing unit per recorded workflow")
    ap.add_argument("--repair", action="store_true", help="one unit per golden the newest task check finds failing")
    ap.add_argument("--privacy", action="store_true", help="one privacy unit, once every unit holding app or data files is --final")
    ap.add_argument("--task-critic", action="store_true", help="the brief for one background task critic of the task set")
    ap.add_argument("--phi-review", action="store_true", help="the brief for one background privacy reviewer of the shipped tree")
    a = ap.parse_args(argv)
    root = Path(a.project).resolve()
    if a.privacy:
        return privacy_unit(root)
    if a.task_units or a.repair:
        try:
            lo = int((json.loads((root / "clone" / "config.json").read_text()).get("ports") or {}).get("range",
                                                                                                    [9101])[0])
        except (OSError, ValueError, TypeError, IndexError):
            lo = 9101
        return repair_units(root, lo) if a.repair else task_units(root, lo)
    if a.tasks:
        try:
            lo = int((json.loads((root / "clone" / "config.json").read_text()).get("ports") or {}).get("range",
                                                                                                    [9101])[0])
        except (OSError, ValueError, TypeError, IndexError):
            lo = 9101
        out = root / "clone" / "private" / "fanout"
        out.mkdir(parents=True, exist_ok=True)
        p = out / "verify-tasks.md"
        p.write_text(verify_brief(root, lo + 30))
        print(f"fanout: verifier brief -> {p}\nSpawn ONE Agent: subagent_type bench-clone:verifier, "
              f"run_in_background: true, description verify-tasks, prompt: \"Read {p} and do exactly what it says; "
              "it is your whole brief.\" Keep building while it runs; fix what its report names in the app or seed.")
        if phi_due(root):
            print(phi_spawn(root, lo + 31, also=True))
        return 0
    if a.task_critic:
        sys.path.insert(0, str(HOOKS))
        import worklist  # noqa: PLC0415
        ids = [f.stem for f in worklist.task_files(root)]
        if not ids:
            print("fanout: no task yet; the task critic reviews written tasks")
            return 2
        try:
            lo = int((json.loads((root / "clone" / "config.json").read_text()).get("ports") or {}).get("range",
                                                                                                    [9101])[0])
        except (OSError, ValueError, TypeError, IndexError):
            lo = 9101
        if not worklist.tasks_built(root):   # 0.53.2: the critic reviews the whole set once, after the units return
            print("fanout: task units are still writing tasks (a workflow's unit has not returned); the task critic "
                  "reviews the set once they are back. Run --task-critic again then (Next names it when it is due)")
            return 0
        print(critic_spawn(root, lo + 32, worklist.task_critic_due(root) or ids))
        return 0
    if a.phi_review:
        try:
            lo = int((json.loads((root / "clone" / "config.json").read_text()).get("ports") or {}).get("range",
                                                                                                    [9101])[0])
        except (OSError, ValueError, TypeError, IndexError):
            lo = 9101
        print(phi_spawn(root, lo + 31, also=False))
        return 0
    types, frames, routes = types_of(root), frames_of(root), routes_of(root)
    if not types:
        print("fanout: no brief types (run quick_prepare first)")
        return 2
    unrouted = [t for t in sorted(types, key=lambda t: (not types[t]["workflow"], t))
                if types[t]["screens"] and not any(s in routes for s in types[t]["screens"])]
    if unrouted and not a.fix:
        # with no clone/trace/screens.md every screen's brief reads "route (see clone/trace/screens.md)": the
        # builders guess routes, the groups cannot keep one page's types together, and reach and the review
        # have nothing to read
        more = f" (first 8 of {len(unrouted)})" if len(unrouted) > 8 else ""
        print(f"fanout: refused, clone/trace/screens.md gives no route for {len(unrouted)} of {len(types)} recorded "
              f"screen type(s){more}: {', '.join(unrouted[:8])}. Write one `sNNN | /route | description` line per "
              "recorded screen first (the route the recording shows for it, or, where it shows no URL, one route you "
              "choose per page and keep; the screens of one page share that page's route), then run fanout again. Why: every builder brief names its screens' routes, the groups "
              "keep one page's types in one unit by route, and reach, review_pairs and quick_check read the same "
              "lines; without them each builder guesses a route and two units can claim the same page.")
        return 2
    out = root / "clone" / "private" / "fanout"
    out.mkdir(parents=True, exist_ok=True)
    gf = out / "groups.json"
    try:
        groups = json.loads(gf.read_text())
    except (OSError, ValueError):
        n = a.groups or default_groups(root, types, frames)  # sized by recorded frames so each builder stays small
        groups = {f"g{k + 1}": g for k, g in enumerate(split(types, frames, n, routes))}
        gf.write_text(json.dumps(groups, indent=1))
    try:
        cfg = json.loads((root / "clone" / "config.json").read_text())
        lo = int((cfg.get("ports") or {}).get("range", [9101])[0])
    except (OSError, ValueError, TypeError, IndexError):
        lo = 9101
    plan = frame_plan(types, frames, routes, groups)   # one owner per shared record-page frame
    try:   # a family whose types are unchanged keeps the owner it was given (its file has the frame)
        prev = json.loads((out / "frames.json").read_text())
    except (OSError, ValueError):
        prev = {}
    for f, e in plan.items():
        q = prev.get(f) if isinstance(prev, dict) else None
        if isinstance(q, dict) and q.get("types") == e["types"] and q.get("owner") in e["units"] and q.get("type"):
            e["owner"], e["type"] = q["owner"], q["type"]
    (out / "frames.json").write_text(json.dumps(plan, indent=1))  # look_guard reads it (non-owner frame writes)
    print(f"fanout: {len(types)} types in {len(groups)} groups ({'fix' if a.fix else 'build'} units)")
    for f, e in sorted(plan.items()):
        print(f"- shared frame of /{f}/:id ({', '.join(e['types'])}): drawn once by {e['owner']}'s unit "
              f"(type {e['type']}); the others render inside it")
    busy = live_units(root)
    gaps = frame_gaps(root, busy, units=True)
    claims, prompts = [], []
    # the shell unit first: the screen units are listed, and start once it has committed
    shell = "done" if a.fix else shell_status(root, busy)
    wait = shell in ("open", "running")
    if shell != "done":
        sys.path.insert(0, str(HOOKS))
        import holds  # noqa: PLC0415
        st = holds.get(root, SHELL_KEY)
        tries = sum(1 for e in (st.get("ends") if isinstance(st, dict) else None) or [] if e in ("red", "none", "checking"))
        sp = out / f"{SHELL_UNIT}.md"
        if shell != "running":
            sp.write_text(shell_brief(root, types, frames, routes, lo + 19, tries))
        print(f"- {SHELL_UNIT}: FIRST, the shell and the seed ({', '.join(SHELL_OWN)}) -> {sp}"
              + {"running": " (still running)", "lead": f" (failed {tries} times: yours now)"}.get(shell, ""))
    d = board(root) if a.fix else None
    open_t = open_types(root) if a.fix else None
    for k, (g, ts) in enumerate(sorted(groups.items())):
        unit = f"{'fix' if a.fix else 'build'}-{g}"
        running = next((u for u in (unit, f"build-{g}", f"fix-{g}") if u in busy), None)
        if running:  # a unit still edits this group's file (a builder, or a fix unit from an earlier run)
            print(f"- {unit}: skipped, {running} is still running ({'run --fix again once it reports' if a.fix else 'it reports itself'})")
            continue
        # a frame owner's fix unit runs while any type of its family is open (the other units' fix units leave
        # frame items to the owner)
        owns_open = open_t is not None and any(isinstance(e, dict) and e.get("owner") == g and open_t & set(e["types"])
                                               for e in plan.values())
        mine = [ln for u, ln in gaps if u == g]   # a frame gap in this unit's file is its work
        # a fix unit with nothing to fix idles
        if open_t is not None and not open_t & set(ts) and not owns_open and not mine:
            print(f"- {unit}: skipped, none of its types is open on the scoreboard (built, visible, at its look "
                  "target, no open critic item)")
            continue
        ts = [t for t in ts if t in types]
        p = out / f"{unit}.md"
        text = brief(root, unit, ts, types, frames, routes, lo + 20 + k, a.fix, d, groups, plan)
        if mine:
            text += ("\n## Frame gaps in your file (fix these first)\n" + "\n".join(f"- {ln}" for ln in mine)
                     + "\n  Fix it in app/screens/" + g + ".js as the Shared record-page frame section says.\n")
            gaps = [(u, ln) for u, ln in gaps if u != g]
        p.write_text(text)
        nf = sum(len(frames.get(s, [])) for t in ts for s in types[t]["screens"])
        print(f"- {unit}: {len(ts)} types ({', '.join(ts)}), {nf} frames -> {p}"
              + (f" (depends on {SHELL_UNIT}: starts after its commit)" if wait else ""))
        if wait:
            continue
        claims.append(f"bash {V}/commit_units.sh --claim {unit} {root}/app/screens/{g}.js {root}/app/screens/{g}.css "
                      f"{root}/actions/{g}.py")
        prompts.append(f"{unit}: \"Read {p} and do exactly what it says; it is your whole brief.\"")
    for g, ln in gaps:   # gaps no unit started here takes: the lead's (that unit has ended and is not respawned)
        print(f"- {ln} Unit {g} has ended: fix it in app/screens/{g}.js (and .css) yourself (its brief, "
              f"clone/private/fanout/build-{g}.md, says how).")
    if shell == "running":
        print(f"\nfanout: {SHELL_UNIT} is still running; the screen units start after its --final commit. Run "
              "fanout.py again once it reports.")
        return 0
    if shell == "open":
        own = " ".join(str(root / x) for x in SHELL_OWN)
        print(f"\n1. Claim the shell unit's files (one Bash call):\ncd {root} && bash {V}/commit_units.sh --claim "
              f"{SHELL_UNIT} {own}")
        print(f"\n2. Spawn it alone: one Agent call, subagent_type bench-clone:builder, run_in_background: true, "
              f"description {SHELL_UNIT}, prompt: \"Read {sp} and do exactly what it says; it is your whole brief.\"")
        print(f"\n3. Do not write the shell, the seed or any screen yourself: you read the sheets and coordinate. "
              f"When {SHELL_UNIT} reports (its --final commit; its stop runs the seed check and the privacy scans), "
              "apply its questions to clone/ files, then run fanout.py again: it prints the screen units' claims and "
              "prompts, whose briefs quote the golden drafts in clone/private/drafts/. While it runs, finish each draft's "
              "golden steps from the recorded names (run draft_tasks.py first if no draft exists yet) and read the "
              "frames the tasks need.")
        return 0
    if shell == "lead":
        print(f"\nfanout: {SHELL_UNIT} failed {SHELL_TRIES} times (no commit, or its seed or privacy check still RED "
              f"when it stopped). The shell and the seed are yours, as in its brief ({sp}): write them, run its checks, "
              "commit, and only then spawn the screen units below.")
    if not claims:
        print("fanout: every group's builder is still running; nothing to start")
        return 0
    print(f"\n1. Claim every unit's files (one Bash call; spawn only the units it prints CLAIMED for):\ncd {root} && "
          + "; ".join(claims))
    print("\n2. Spawn every unit in ONE message: one Agent call each, subagent_type bench-clone:builder, "
          "run_in_background: true, description the unit id, prompt:")
    print("\n".join(prompts))
    print("\n3. While they run, work on what no unit owns: the seed and records (server.py, data/), the shared shell "
          "(app.css, app.js, index.html), golden paths and tasks. Never edit a unit's file. Commit your own paths by "
          "name (commit_units.sh review app/app.css data ...); a claimed file is left out of any other commit. When "
          "a unit reports, apply its questions (seed fields, shell), then run one full check in the background. If the "
          "template's example screens (app/screens/home.js, item.js) are still there, move them to .trash/ (a builder "
          "owns every recorded route), home.js only once a recorded screen is registered at / (the recorded start "
          "screen; register it yourself if no unit owns /): / must never show the router's Page not found, since "
          "every agent starts there. Route constants you share go in a file that only defines them: never register a "
          "route (bench.screen) in a shared file, since the router serves a path from the first screen that matches "
          "and a registration there shadows the builders' screens.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
