#!/usr/bin/env python3
"""SessionStart hook (startup | resume | clear | compact) for bench-clone projects.

Inside a clone (clone/config.json at or above cwd) it re-shows, as additionalContext, at most 40 lines (a solo build:
its work list (worklist.py) first, then the playbook, on resume or compact the current phase's guide, then its
current stage, layout.md and screen ledger; in up to three parts of under 10,000 characters each):
  - the `## Playbook` section of clone-from-videos/SKILL.md (else `## Always`), word for word (read live, so edits
    apply at once; the playbook is re-shown on startup, resume and compact, guides.py has the rest);
  - from clone/NOW.md: the `State:` line, the `## Status` section, and the first 8 open `- [ ]` items of `## Next`.
Compaction drops skill descriptions and reference files; this card is what survives it.
Silent outside a clone. A missing or malformed NOW.md leaves only the rules. Fails open on its own errors.
On startup (not resume, clear or compact) it also writes clone/private/build_start, the build's start time, if absent:
in the clone, or in cwd when recordings wait there and no clone exists yet; the elapsed minutes (stage.py, scoreboard.py) count from it.
Inside a clone, startup writes clone/.hooks/segment = 1 if absent and resume adds 1 (holds.py: the stop holds re-arm
per resume segment; a compact or clear is no new segment).
"""
import itertools
import json
import os
import re
import sys
import time
from pathlib import Path

MAX_LINES = 40
MAX_NEXT = 8
OPEN_ITEM = re.compile(r"^\s*[-*]\s+\[ \]\s+\S")


def _emit(root, data: dict, what: str, text: str) -> None:
    """Print the SessionStart context and log its size (holds.log_emit: measurement only)."""
    try:
        from holds import log_emit
        log_emit(root, f"{what}:{data.get('source') or ''}", {"text": len(text)})
    except Exception:  # noqa: BLE001
        pass
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))


def clone_root(cwd: str):
    p = Path(cwd or os.getcwd()).resolve()
    return next((d for d in (p, *p.parents) if (d / "clone" / "config.json").is_file()), None)


def sections(text: str) -> dict:
    """`## Heading` -> lines under it (heading included), keyed by the heading's first word, lower case."""
    out, key = {}, None
    for line in text.splitlines():
        m = re.match(r"^##\s+(\S+)", line)
        if m and not line.startswith("###"):
            key = m.group(1).lower().rstrip(":")
            out.setdefault(key, [])
        if key is not None:
            out[key].append(line.rstrip())
    return out


def read_now(root: Path) -> dict:
    """{'state': 'ACTIVE' | ... | None, 'state_line', 'status': [lines], 'next': [open items]}; {} if unreadable."""
    try:
        text = (root / "clone" / "NOW.md").read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return {}
    sm = re.search(r"^\s*State:\s*([A-Za-z]+)[^\n]*", text, re.M)
    sec = sections(text)
    return {
        "state": sm.group(1).upper() if sm else None,
        "state_line": sm.group(0).strip() if sm else None,
        "status": sec.get("status", []),
        "next": [ln.strip() for ln in sec.get("next", []) if OPEN_ITEM.match(ln)],
    }


def skill_rules() -> list:
    base = os.environ.get("CLAUDE_PLUGIN_ROOT")
    paths = ([Path(base) / "skills" / "clone-from-videos" / "SKILL.md"] if base else []) + \
        [Path(__file__).resolve().parents[1] / "skills" / "clone-from-videos" / "SKILL.md"]
    for p in paths:
        try:
            sec = sections(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        lines = sec.get("playbook") or sec.get("always") or sec.get("rules") or []  # the playbook first
        while lines and not lines[-1].strip():
            lines.pop()
        return lines
    return []


# Claude Code's limit (code.claude.com/docs/en/hooks): an additionalContext over 10,000 characters (a JS string length,
# so UTF-16 units) is saved to a file and only its first 2,000 characters reach the model; each hook output is
# measured on its own and no setting raises it. A longer card is not cut short (cutting dropped thousands of
# characters from long cards): it goes out in parts, one SessionStart command each (hooks.json
# `--part N`), split at line ends; only past the last part is anything left out, with a pointer.
HOOK_LIMIT = 10_000
PART_ROOM = 150         # the "part k of n" line and slack
PART_BUDGET = HOOK_LIMIT - PART_ROOM
SPLIT_SLACK = 300       # a part ends at a line end when less than this is left, else inside the line (at a space)
CARD_PARTS = 3          # hooks.json: session_context.py, --part 2, --part 3
RULES_PARTS = 2         # hooks.json: --rules, --rules --part 2
# the card's own trimming (card(), in UTF-16 units) applies only past what every part holds: each part but the last
# leaves at most SPLIT_SLACK unused, so a card of this size always splits into CARD_PARTS parts or fewer
MAX_SOLO_CHARS = CARD_PARTS * PART_BUDGET - (CARD_PARTS - 1) * SPLIT_SLACK
CARD_WHAT = "bench-clone session card"


def u16(text: str) -> int:
    """Characters as Claude Code counts them (JavaScript string length)."""
    return len(text.encode("utf-16-le")) // 2


def cut16(text: str, n: int) -> str:
    """The longest start of `text` of at most n UTF-16 units (never half a surrogate pair)."""
    if n <= 0:
        return ""
    if u16(text) <= n:
        return text
    k, used = 0, 0
    for ch in text:
        w = 2 if ord(ch) > 0xFFFF else 1
        if used + w > n:
            break
        used, k = used + w, k + 1
    return text[:k]


def _kept_at(line: str, k: int, keep):
    """Where a string of `keep` starts in `line` if a cut at k would split it, else None."""
    for s in keep:
        a = line.find(s)
        while 0 <= a < k:
            if k < a + len(s):
                return a
            a = line.find(s, a + 1)
    return None


def split_parts(text: str, budget: int = PART_BUDGET, keep=()) -> list[str]:
    """`text` in pieces of at most `budget` UTF-16 units: a piece ends at a line end when less than SPLIT_SLACK is
    left, else inside the line that does not fit (at its last space in reach, else anywhere), so no piece but the last
    leaves more than SPLIT_SLACK unused. Joined in order (a line end between pieces cut at a line end), they are
    `text`; whitespace-only pieces are left out. A cut never falls inside a string of `keep` (within one line): the
    piece ends just before it, and it opens the next piece (unless it alone is longer than a piece)."""
    out, cur = [], None
    for line in text.split("\n"):
        while True:
            cand = line if cur is None else cur + "\n" + line
            if u16(cand) <= budget:
                cur = cand
                break
            room = budget - (0 if cur is None else u16(cur) + 1)
            if cur is not None and room < SPLIT_SLACK:
                out.append(cur)
                cur = None
                continue
            k = len(cut16(line, room))
            sp = line.rfind(" ", 0, k)
            if sp > 0 and room - u16(line[:sp + 1]) < SPLIT_SLACK:   # unused room in UTF-16 units, as Claude Code counts length
                k = sp + 1
            a = _kept_at(line, k, keep)
            if a == 0 and cur is not None:   # a kept string opens this line: the piece ends at the line end before it
                out.append(cur)
                cur = None
                continue
            if a:
                k = a
            out.append(line[:k] if cur is None else cur + "\n" + line[:k])
            cur, line = None, line[k:]
    if cur is not None:
        out.append(cur)
    return [x for x in out if x.strip()]


def done_keep(text: str) -> tuple:
    """The Done paragraph (guides.DONE through guides.DONE_HOW, when on one line; else each) as split_parts' `keep`:
    a split inside DONE_HOW would leave neither output holding the whole definition."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from guides import DONE, DONE_HOW  # noqa: PLC0415
    except Exception:  # noqa: BLE001  (fails open: an unprotected split, as before)
        return ()
    i = text.find(DONE)
    j = text.find(DONE_HOW, max(i, 0))
    if i >= 0 and j >= 0 and "\n" not in text[i:j + len(DONE_HOW)]:
        return (text[i:j + len(DONE_HOW)],)
    return tuple(x for x in (DONE, DONE_HOW) if x in text)


def part_of(text: str, part: int, n: int, what: str, rest: str) -> str:
    """Part `part` (1-based) of `text` split for n hook outputs, under a "part k of m" line when m > 1; '' when there is
    no such part. When the text needs more than n parts, the last one ends with `rest` (a pointer). The Done paragraph
    is never split between two parts (done_keep)."""
    keep = done_keep(text)
    parts = split_parts(text, keep=keep)
    if len(parts) > n:
        tail = split_parts("\n".join(parts[n - 1:]), PART_BUDGET - u16(rest) - 1, keep)
        parts = parts[:n - 1] + [tail[0] + "\n" + rest]
    if not 1 <= part <= len(parts):
        return ""
    if len(parts) == 1:
        return parts[0]
    head = (f"{what} (part 1 of {len(parts)}; the next part follows):\n" if part == 1 else
            f"{what} (part {part} of {len(parts)}, continued from part {part - 1}):\n")
    return head + parts[part - 1]


SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "clone-from-videos" / "scripts"
CARD_REST = f"  ... (rest of this card: python3 {SCRIPTS / 'stage.py'} ., clone/NOW.md)"


def solo_card(root: Path) -> list:
    """A solo build keeps no NOW.md: after compaction it re-sees its current stage in full (stage.py's text), its
    shared layout and its screen ledger, so it goes on from where it is instead of from what the summary kept (the old
    card re-showed 8 step headings; 81% of what builds re-read after compaction was not about building)."""
    try:
        if json.loads((root / "clone" / "config.json").read_text()).get("build_mode") != "solo":
            return []
    except (OSError, ValueError):
        return []
    sys.path.insert(0, str(SCRIPTS))
    import stage  # noqa: PLC0415
    out = ["", stage.show(root, stage.current(root))]
    layout = root / "clone" / "private" / "layout.md"
    if layout.is_file():
        body = layout.read_text(encoding="utf-8", errors="replace")
        out += ["", f"Your shared layout ({layout}), re-read before each screen:", body[:2500].rstrip()
                + ("\n  ... (rest in the file)" if len(body) > 2500 else "")]
    try:
        ledger = [ln.strip() for ln in (root / "clone" / "trace" / "screens.md").read_text().splitlines()
                  if re.match(r"\s*s\d+\s*\|", ln)]
    except OSError:
        ledger = []
    if ledger:
        out += ["", f"Screens written so far ({len(ledger)}, clone/trace/screens.md):"] + ledger[:40]
    return out


PHASE_GUIDE = {"look": "fidelity", "build": "fidelity", "tasks": "tasks", "finish": "finish"}


def work(root: Path, source: str = "") -> tuple[list, list]:
    """A solo build's (work list lines, the current phase's guide lines on resume/compact); ([], []) otherwise. The
    work list goes right after the card's header, so the 40-line and character cuts never drop it."""
    try:
        if json.loads((root / "clone" / "config.json").read_text()).get("build_mode") != "solo":
            return [], []
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import worklist  # noqa: PLC0415
        import guides  # noqa: PLC0415
        its = worklist.items(root)
        wl = worklist.render(root, its).splitlines()
        g = guides.text(PHASE_GUIDE[worklist.phase(its)], root) if its and source in ("resume", "compact") else ""
        # the task standard stays in view after a compaction once the task guide has been shown, whatever the phase
        # (the fidelity and finish guides carry none, yet option tasks, repairs and critic fixes run in those phases)
        if g and source in ("resume", "compact") and guides.shown(root, "tasks") and guides.TASK_STANDARD not in g:
            g += "\n\nbench-clone " + guides.TASK_STANDARD
        if source in ("resume", "compact", "startup"):  # a resumed session past the clock starts
            import holds  # noqa: PLC0415  # with the close-out, not a guide that says build the open types
            fin = holds.finish_due(root)
            if fin:
                g = holds.finish_text(*fin, root)
        return wl, (["", g] if g else [])
    except Exception as e:  # noqa: BLE001
        print(f"bench-clone session_context: no work list: {type(e).__name__}: {e}", file=sys.stderr)
        return [], []


# the playbook (~5.7k characters) goes out as its own SessionStart output (`--rules`, a second
# hooks.json command with its own 10,000-character inline limit); with it inside, a 25-type card cut the phase guide.
SPLIT_RULES = True
RULES_HEAD = "bench-clone playbook (skills/clone-from-videos/SKILL.md), re-shown at session start and after compaction:"


def _split(root: Path) -> bool:
    """Solo builds only: an interactive card keeps its rules inline (it is short)."""
    try:
        return SPLIT_RULES and json.loads((root / "clone" / "config.json").read_text()).get("build_mode") == "solo"
    except (OSError, ValueError, AttributeError):
        return False


def rules_card(root: Path, part: int = 1) -> str:
    rules = skill_rules() if _split(root) else []
    if not rules:
        return ""
    return part_of("\n".join([RULES_HEAD] + rules), part, RULES_PARTS, "bench-clone playbook",
                   "  ... (rest of the playbook: skills/clone-from-videos/SKILL.md)")


AGENTS_LINE = ("Agents (Agent tool, subagent_type as named, run_in_background: true; keep working while they run): "
               "bench-clone:builder builds one unit (fanout.py prints the briefs); bench-clone:critic compares a screen "
               "group with its recording at full size (the fidelity review, once every type has code: review_pairs.py); "
               "bench-clone:verifier walks every golden path and tries to break each eval (once tasks exist: fanout.py "
               "--tasks); bench-clone:task-builder plans, writes and checks one recorded workflow's tasks (fanout.py --task-units "
               "prints them, at most 3 at once); bench-clone:task-critic reads every task as a tested agent would (once "
               "every workflow's task unit has returned: fanout.py --task-critic); bench-clone:phi-reviewer reads the shipped tree for identifiers "
               "(once the fidelity review closes: fanout.py --phi-review). Work-list item 5 shows which ran.")


def last_next(root: Path) -> str:
    """The Next line the hooks showed last (holds.json "next_text"), for a resumed or compacted session: the summary
    drops it, and until the next commit or stop the lead would otherwise resume without its next action."""
    try:
        import holds  # noqa: PLC0415
        v = holds.get(root, "next_text")
        if isinstance(v, list) and len(v) == 2 and isinstance(v[1], str) and v[1].strip():
            ago = max(0, int((time.time() - float(v[0])) / 60))
            return (f"Next, as the hooks showed it {ago} min before this point (a fresh one comes with your next commit "
                    f"or stop): {v[1].strip()}")
    except Exception:  # noqa: BLE001
        pass
    return ""


def card(root: Path, source: str = "") -> str:
    rules, now = ([] if _split(root) else skill_rules()), read_now(root)
    head = [f"bench-clone: this session is inside the clone at {root}. Rules and live state, re-shown after compaction:"]
    try:  # the run rules, the order and the open opening holds lead every card (opening.py has the why)
        import opening
        head += opening.card_lines(root, compact=True)
    except Exception as e:  # noqa: BLE001
        print(f"bench-clone session_context: opening card skipped: {type(e).__name__}: {e}", file=sys.stderr)
    wl, guide = work(root, source)
    head += wl + ([""] if wl else [])
    if wl:
        head += [AGENTS_LINE, ""]
    if source in ("resume", "compact"):
        last = last_next(root)
        if last:
            head += [last, ""]
    tail = []
    if now.get("state_line") or now.get("status") or now.get("next"):
        tail.append("")
        tail.append("From clone/NOW.md (keep it current; it is the one living document):")
        if now.get("state_line"):
            tail.append(now["state_line"])
        nxt = now.get("next", [])[:MAX_NEXT]
        if nxt:
            nxt = ["## Next (top open items)"] + nxt
        status = now.get("status", [])
        room = MAX_LINES - len(head) - len(rules) - len(tail) - len(nxt)
        if len(status) > room:
            status = status[:max(room - 1, 0)] + (["  ... (rest of Status in clone/NOW.md)"] if room > 0 else [])
        tail += status + nxt
    if not tail:
        solo = solo_card(root)
        if solo:
            # the stage text (solo[1]) gives way first, so the layout and the ledger after it are never cut off
            more = f"\n  ... (rest: python3 {SCRIPTS / 'stage.py'} .)"
            room = MAX_SOLO_CHARS - u16("\n".join(head + rules + guide + solo[:1] + solo[2:])) - u16(more) - 2
            if u16(solo[1]) > room:
                solo[1] = cut16(solo[1], room).rstrip() + more
            # still over (a long work list): the work list, the rules and the guide stay whole; the
            # last lines of the layout and the ledger go, whole lines, with a pointer instead of a cut mid-line
            tail_more = "  ... (rest: stage.py, clone/private/layout.md, clone/trace/screens.md)"
            if u16("\n".join(head + rules + guide + solo)) > MAX_SOLO_CHARS - 1:
                while solo and u16("\n".join(head + rules + guide + solo + [tail_more])) > MAX_SOLO_CHARS - 1:
                    solo.pop()
                solo.append(tail_more)
            over = u16("\n".join(head + rules + guide + solo)) - MAX_SOLO_CHARS + 1
            if over > 0 and guide:  # the work list and rules alone leave too little: the guide's end goes last
                gmore = "\n  ... (rest of this guide: references/screen-loop.md and SKILL.md)"
                guide[-1] = cut16(guide[-1], u16(guide[-1]) - over - u16(gmore)).rstrip() + gmore
            out = "\n".join(head + rules + guide + solo)
            # a work list larger than every part (never seen; 25 real types are ~2.5k): its end goes, with a pointer
            return out if u16(out) <= MAX_SOLO_CHARS else (
                cut16(out, MAX_SOLO_CHARS - u16(CARD_REST) - 1).rstrip() + "\n" + CARD_REST)
    if not rules and not tail and not wl:
        return ""
    return "\n".join((head + rules + tail)[:MAX_LINES])


VIDEO = (".webm", ".mp4", ".mov", ".mkv", ".m4v")


PARTS_FILE = "card_parts.json"
PARTS_WAIT_S = 4.0     # hooks.json gives each command 10 s; part 1 takes ~0.2 s
PENDING_WAIT_S = 0.5   # how long a later part waits for part 1's pending mark before splitting on its own
SAME_START_S = 1.5     # one start's commands begin within ms of each other; a file from a start further off is another's
T_START = time.time()


def _sess(data: dict) -> str:
    return str(data.get("session_id") or data.get("transcript_path") or "")


def save_parts(root: Path, data: dict, parts) -> None:
    """Part 1's split (None: pending, part 1 is building the card), for the later parts' commands: Claude Code runs a
    SessionStart's commands at the same time, and cards each built on its own can differ (part 1 marks the segment
    first; the clock moves), moving a line into two parts or none."""
    try:
        import holds  # noqa: PLC0415
        d = holds.hooks_dir(root)
        tmp = d / f".{PARTS_FILE}.{os.getpid()}"
        tmp.write_text(json.dumps({"session": _sess(data), "source": data.get("source") or "", "started": T_START,
                                   "parts": parts}))
        os.replace(tmp, d / PARTS_FILE)
    except Exception as e:  # noqa: BLE001
        print(f"bench-clone session_context: parts not shared: {type(e).__name__}: {e}", file=sys.stderr)


def shared_part(root: Path, data: dict, part: int) -> str:
    """Card part `part` from part 1's split of this same session start: waited for up to PENDING_WAIT_S for part 1's
    pending mark, then up to PARTS_WAIT_S for its parts; else this command's own split."""
    sess, src = _sess(data), data.get("source") or ""
    f = root / "clone" / ".hooks" / PARTS_FILE
    seen = False
    while sess:
        try:
            d = json.loads(f.read_text())
            if (d.get("session") == sess and d.get("source") == src
                    and abs(float(d.get("started") or 0) - T_START) < SAME_START_S):
                seen = True
                ps = d.get("parts")
                if isinstance(ps, list):
                    return ps[part - 1] if 0 < part <= len(ps) else ""
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        if time.time() - T_START > (PARTS_WAIT_S if seen else PENDING_WAIT_S):
            break
        time.sleep(0.05)
    return part_of(card(root, src), part, CARD_PARTS, CARD_WHAT, CARD_REST)


def mark_start(cwd: str) -> None:
    """The build's start time (the elapsed minutes stage.py and scoreboard.py report), written once: O_EXCL keeps the first session's, so a resumed
    or restarted session never moves it. It goes under the project's clone/ (at or above cwd, or one or two folders
    down), never into cwd itself. Before intake a build is a folder of recordings (at most two levels down)
    with no clone/ yet: the start waits in a per-user cache keyed by that folder (stage.start_cache), which
    stage.build_start reads. A session anywhere else writes nothing."""
    p = Path(cwd or os.getcwd()).resolve()
    root = clone_root(str(p)) or next((c.parents[1] for c in sorted(itertools.chain(
        p.glob("*/clone/config.json"), p.glob("*/*/clone/config.json")))), None)
    if root is None:
        if not any(f.suffix.lower() in VIDEO for f in itertools.chain(p.glob("*"), p.glob("*/*"))):
            return
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "clone-from-videos" / "scripts"))
        import stage  # noqa: PLC0415  (the one cache path, shared with the reader)
        f = stage.start_cache(p)
        t = stage._stamp(f)
        if t is not None and time.time() - t <= stage.START_MAX_H * 3600:  # a restart before intake keeps the first
            return
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"{time.time():.0f}\n")
        return
    f = root / "clone" / "private" / "build_start"
    f.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        return
    with os.fdopen(fd, "w") as fh:
        fh.write(f"{time.time():.0f}\n")


def main() -> int:
    try:
        data = json.load(sys.stdin)
        if data.get("source") == "startup":
            try:
                mark_start(data.get("cwd", ""))
            except OSError as e:
                print(f"bench-clone session_context: build_start not written: {e}", file=sys.stderr)
        root = clone_root(data.get("cwd", ""))
        if root is None:
            return 0
        args = sys.argv[1:]
        part = int(args[args.index("--part") + 1]) if "--part" in args else 1
        if "--rules" in args:  # the playbook part: no marks, the card's command makes them
            text = rules_card(root, part)
            if text:
                _emit(root, data, f"session:{'rules' if '--rules' in args else 'card'}{part}", text)
            return 0
        if part > 1:  # a later part of the card: no marks (part 1 makes them), and part 1's own split when it comes
            text = shared_part(root, data, part)
            if text:
                _emit(root, data, f"session:{'rules' if '--rules' in args else 'card'}{part}", text)
            return 0
        save_parts(root, data, None)   # pending: the later parts wait for part 1's split, not for nothing
        try:  # a resume opens a new hold segment (holds.py); a compact or clear does not
            from holds import board_reset, mark_segment
            mark_segment(root, data.get("source") or "")
            board_reset(root)   # after a start, resume, compact or clear the next scoreboard is printed in full
        except Exception as e:  # noqa: BLE001
            print(f"bench-clone session_context: segment not marked: {type(e).__name__}: {e}", file=sys.stderr)
        full = card(root, data.get("source") or "")
        parts = [part_of(full, k, CARD_PARTS, CARD_WHAT, CARD_REST) for k in range(1, CARD_PARTS + 1)]
        save_parts(root, data, parts)
        text = parts[0]
        if text:
            _emit(root, data, f"session:{'rules' if '--rules' in args else 'card'}{part}", text)
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"bench-clone session_context error (ignored): {type(e).__name__}: {e}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
