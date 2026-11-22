"""Stop behaviour for a solo build: information at every stop,
never a hold on the clone's progress; the privacy holds stay hard.

Why: an earlier hold (no stop and no State: DONE while a recorded type was unbuilt or a workflow had no task, lifted at a
wrap-up minute or after a stall) answered early quits with many types unbuilt, but
it ran on a clock the docs no longer have, and a refusal costs turns. So:
  scoreboard  at a stop while objective gaps remain (scoreboard.objective_gaps: an unbuilt or unreached screen, a
              workflow without a working task, a screen below its look or text target), the first lines of
              scoreboard.py and its Next line, the first time and again after each commit or resume (holds.json
              "gap_stop" = [HEAD, segment]); the builder's own lists (structural items, unreviewed screens) are shown
              in the table but never bring the reminder back;
  DONE        the first State: DONE line that leaves objective gaps open gets ONE re-prompt with those gaps (holds.json
              "done_reprompt"); after that, and whenever no objective gap is open, a DONE stands: no refusal, no reset;
  brand       a shipped file holding a term prep drafted as the recorded software's
              vendor or product blocks the stop (BRAND_CAP stops) and every State: DONE write before the finish clock
              (no cap; a `#- <term>` drop never clears a vendor or product: brand_scan honours one only for a drafted
              organisation a frame shows as a label); the per-commit scrub is commit_units.sh's;
  privacy     every State: DONE write before the finish clock while HEAD's privacy gate log
              (clone/evidence/privacy-<HEAD>.log, written by privacy_gate.sh, which gates.py runs) is RED or missing
              (no cap). Past the finish clock (holds.past_finish, or the close-out given) a DONE that says
              `Complete: no` and names the open brand or privacy item goes through (closeout_names): never a trap.
A stated time budget is reported on the scoreboard and never ends, shortens or changes any of this.
Every function fails soft to "nothing to say" (an error never traps a build).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[0] / "skills" / "clone-from-videos" / "scripts"))
import holds  # noqa: E402
import look_guard  # noqa: E402

STATE_FILES = ("STATUS.md", "NOW.md")
STATE_NAMES = {n.lower() for n in STATE_FILES}  # macOS paths are case-insensitive: status.md is STATUS.md
STOP_LINES = 25  # scoreboard lines a stop shows (its Next line is always added)


def _git(root: Path, *args) -> str:
    try:
        r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _board(root: Path) -> tuple[str, dict]:
    import scoreboard
    return scoreboard.stop_text(root, STOP_LINES)


def _gaps_said(d: dict) -> str:
    import scoreboard
    g = scoreboard.objective_gaps(d)
    names = {"unreached": "screen(s) unbuilt or unreached", "workflow": "workflow(s) without a working task",
             "seed": "seed check(s) with items open on HEAD's records",
             "target": "screen(s) below their look or text target"}
    return ", ".join(f"{len(v)} {names[k]}" for k, v in g.items())


def _note_next(root: Path, d: dict) -> None:
    """Remember the item Next named at this stop and its progress (holds.json "next_hist"), so a board that names one
    item at scoreboard.STUCK stops with no gain names the one after it."""
    import scoreboard
    item, progress, text = scoreboard.next_pick(d)
    holds.note_next_text(root, text)
    keep = max(2 * scoreboard.STUCK, getattr(scoreboard, "WORN_WINDOW", 0))   # the worn window's length
    holds.update(root, "next_hist", lambda h: ((h if isinstance(h, list) else []) + [[item, progress]])[-keep:])


def _minute(d: dict) -> str:
    m, b = d.get("minutes"), d.get("stated")
    if m is None:
        return ""
    return f"It is minute {m:.0f}" + (f" of the stated {b:.0f}" if b else "") + ". "


def gap_stop(root: Path, transcript: str = "", force: bool = False, peek: bool = False,
             data: dict | None = None) -> str | None:
    """None when no objective gap is open (or on any error); '' when the scoreboard was already shown on this commit
    in this session segment; else the stop text: the scoreboard's first STOP_LINES lines and its Next line (one
    line instead when the board is unchanged since its last full print, holds.board_text, or while the Stop input
    `data` lists helpers running and nothing changed, helpers_line). With peek (another text answers this stop) only
    the open gaps' summary, and nothing is recorded as shown."""
    try:
        if off():
            return None
        text, d = _board(root)
        if not _gaps_said(d):
            return None
        key = [str(d.get("head") or "nohead"), holds.segment(root)]
        if not force and holds.get(root, "gap_stop") == key:
            return ""
        if peek:
            return _gaps_said(d)
        holds.update(root, "gap_stop", lambda _: key)
        _note_next(root, d)
        if not force and (short := helpers_line(root, data, _gaps_said(d))):
            return short
        if not force:   # the board unchanged since its last full print is one line; the stop text around it stays
            text = holds.board_text(root, text)
        try:   # the first full held stop on this commit: later continue holds with the same Next are one line
            import scoreboard
            nl = scoreboard.next_line(d) + "\n"
            holds.update(root, CONT_FULL, lambda _: [_git(root, "rev-parse", "--short", "HEAD") or "nohead",
                                                     holds.segment(root), nl])
        except Exception:  # noqa: BLE001
            pass
        return (f"bench-clone: before you stop, the scoreboard (information; nothing is refused; it comes again after "
                f"your next commit). Open: {_gaps_said(d)}.\n{text}\nThe gap Next names is the most valuable work "
                "left: closing it is what an agent will see. " + holds.goal(root, transcript) + " " + holds.NO_USER)
    except Exception:  # noqa: BLE001
        return None


CONT_FULL = "cont_full"   # holds.json: [HEAD, segment, Next line] of the last full continue text
CONT_SHORT = "bench-clone: no State: DONE line is written, so the build goes on: do the item Next names now."
CONT_CAP = 10  # stops held per commit and session segment by continue_stop (a commit resets it; never a trap); a smaller cap let a stop through to an idle session
CONT_SEG_CAP = 30  # = CLAUDE_CODE_STOP_HOOK_BLOCK_CAP; and per session segment (a trivial commit per held stop must not churn to the cap;
# the driver's resume opens a new segment, MAX_RESUMES bounds those); it binds only once early_room is over


def continue_stop(root: Path, data: dict) -> str:
    """The stop text for every stop of a solo build with no State: DONE line that nothing above held: the
    Next item and the default-decision rule, CONT_CAP times per HEAD and session segment (a commit or a resume resets
    the count), then the stop goes through; '' when the hold is off, DONE is written, or on any error.
    While builders run, builder_hold answers instead (once per running-agent set, no count bumped); early
    in a capped run (early_room) an exhausted CONT_CAP names another open item instead of letting the stop through to
    the close-out; every text carries holds.GOAL.
    Why: sessions ended to ask the user, because "nothing changed", or with a background dev server open (the
    session then sat until the server died). Earlier hard stop blocks were removed and the stops came back. So:
    dev servers run detached (guard.background_refusal) and long checks in the background while the build
    keeps working; this hold keeps a turn from ending on one, so no turn needs to end to wait for one. NOW.md State: PAUSED is no
    exemption either: nobody resumes an unattended build."""
    try:
        if off() or holds.done_files(root):
            return ""
        seg = holds.segment(root)
        transcript = (data or {}).get("transcript_path") or ""
        fin = holds.finish_due(root, transcript)
        if fin:  # before the cont caps, so a long session's earlier holds never skip the close-out; past the finish clock the held stop names only the close-out
            # FINISH_HOLDS per session segment, then the stop goes through (the driver's resume bounds the rest);
            # further holds only drew identical status reports
            fkey = f"finish_hold:{seg}"
            if holds.count(root, fkey) >= holds.FINISH_HOLDS:
                return ""
            holds.bump(root, fkey)
            return holds.finish_text(*fin, root)
        if builders_running(root, data):   # once per running-agent set, never on the counted holds
            return builder_hold(root, data)
        key = f"cont:{progress_key(root)}:{seg}"
        n = holds.count(root, key)
        if (holds.count(root, f"cont_seg:{seg}") >= min(CONT_SEG_CAP, block_cap())
                and not early_room(root, transcript)):
            # early in a capped run the segment cap never lets a stop through: with no resume left that stop ended
            # the run 30-40 minutes before its cap, with no DONE line. The CLI's own row of
            # blocks with no tool call between them is stop_nudge's count (close-out at block cap-1), not this one.
            return ""
        rotate = n >= CONT_CAP
        if rotate and not early_room(root, transcript):
            return ""
        if not rotate:
            holds.bump(root, key)
        holds.bump(root, f"cont_seg:{seg}")
        try:
            _, d = _board(root)
            if rotate:   # CONT_CAP spent on one progress state early in the run: another item, no close-out
                nxt = _rotate_next(root, d) + "\n"
            else:
                _note_next(root, d)
                import scoreboard
                nxt = scoreboard.next_line(d) + "\n"
        except Exception:  # noqa: BLE001
            nxt = ""
        held = (f" (Held stop {CONT_CAP}+ with no progress on this state: Next named another open item; "
                f"{_left_text(root) or 'most of the run'} left, so this is build time, not the close-out.)" if rotate
                else f" (Held stop {n + 1} of {CONT_CAP} on this commit.)")
        if rotate and holds.count(root, f"stop_block:{seg}") >= block_cap() - 6:
            # near the CLI's block cap a background task lets the next stop end only the turn (its
            # notification resumes the session) instead of the reserved close-out ending the run early
            qc = Path(__file__).resolve().parents[1] / "skills" / "clone-from-videos" / "scripts" / "quick_check.py"
            held += (f" Start python3 {qc} . --fast in the background now (Bash run_in_background) and keep working "
                     "while it runs: a stop while a background task runs ends only this turn, and its result resumes "
                     "the session.")
        # after the first full text on this commit, a repeat hold with the same Next item is that line and one sentence
        full = [key.split(":")[1] if key.count(":") >= 3 else key, seg, nxt]
        if holds.get(root, CONT_FULL) == full:
            return CONT_SHORT + held + "\n" + nxt.rstrip("\n")
        holds.update(root, CONT_FULL, lambda _: full)
        return ("bench-clone: no State: DONE line is written, so the build goes on. " + holds.GOAL + " Never wait "
                "on a background check or agent.\n" + nxt
                + "A check or a dev server is no reason to stop: a check running in the background reports by "
                "itself while you keep building, and a dev server stays detached (nohup ... &). "
                "Do the item Next names instead of repeating a status (a status changes nothing); after 3 stops with "
                f"no gain on one item Next may name another, and after {CONT_CAP} held stops on one state it does. "
                "When the scoreboard shows no gap you can still close, write "
                "State: DONE as a line of its own (the DONE guard names anything it still waits for); at FINISH NOW "
                "write it whatever is left. FINISH NOW comes near the spend or time limit or at the last resume (the "
                "scoreboard's Run line names the points). " + holds.NO_USER + held)
    except Exception:  # noqa: BLE001
        return ""


EARLY_FRAC = 0.9   # before this share of the launcher's wall cap and spend cap an exhausted CONT_CAP rotates


def early_room(root: Path, transcript: str = "") -> bool:
    """True while the launcher's run (spend.json with a wall cap and a spend cap) is short of EARLY_FRAC of both caps
    and not past its finish clock. Why: otherwise ten held stops on one progress state fall through to the close-out
    and the build ends with most of its time and spend unused. False without spend.json (the stated budget alone
    keeps the plain count) and on any error."""
    try:
        sp = holds.spend(root)
        if not sp or not sp.get("cap_min") or not sp.get("cap_usd"):
            return False
        if float(sp.get("minutes") or 0) >= EARLY_FRAC * float(sp["cap_min"]):
            return False
        if float(sp.get("cost_usd") or 0) >= EARLY_FRAC * float(sp["cap_usd"]):
            return False
        return not holds.past_finish(root, transcript)
    except (KeyError, ValueError, TypeError):
        return False


def _rotate_next(root: Path, d: dict) -> str:
    """The Next line of an open item other than the one the last held stop named, in rank order and cycling
    (holds.json "rotate"), recorded in next_hist like any Next; the scoreboard's own Next line when nothing else is open."""
    import scoreboard
    cands = [c for c in scoreboard.candidates(d) if c[0] != "none"]
    hist = holds.get(root, "next_hist")
    last = hist[-1][0] if isinstance(hist, list) and hist and isinstance(hist[-1], list) and hist[-1] else None
    others = [c for c in cands if c[0] != last]
    if not others:
        _note_next(root, d)
        return scoreboard.next_line(d)
    k = holds.bump(root, "rotate") - 1
    item, progress, line = others[k % len(others)]
    keep = max(2 * scoreboard.STUCK, getattr(scoreboard, "WORN_WINDOW", 0))
    holds.update(root, "next_hist", lambda h: ((h if isinstance(h, list) else []) + [[item, progress]])[-keep:])
    return line


BUILDER_HOLD_SET = "builder_hold_set"     # holds.json: the running-agent set the last builder hold named
BUILDER_HOLD_TOTAL = "builder_hold_total"  # holds.json: builder holds over the build (cap: block_cap() - 5)
BUILDER_HOLD_LEAD = "builder_hold_lead"    # holds.json: lead_sig at the last builder hold


def lead_sig(root: Path) -> list:
    """The lead's own work while builders run: [file count, total size, newest mtime_ns] over clone/tasks/ and the seed
    (data/). A change re-arms the builder hold (within its total cap), so a lead that wrote a task or
    seed records is held again and keeps working rather than idling until the next builder report."""
    n = size = newest = 0
    for d in (root / "clone" / "tasks", root / "data"):
        if not d.is_dir():
            continue
        for f in d.rglob("*"):
            try:
                if f.is_file():
                    st = f.stat()
                    n, size, newest = n + 1, size + st.st_size, max(newest, st.st_mtime_ns)
            except OSError:
                continue
    return [n, size, newest]


def agent_set(root: Path, data: dict) -> list[str]:
    """The running-agent set: the live claims' unit names (opening.live_claims), else the ids of the live agents the
    Stop input lists (an agent with no claim, such as a critic or the task verifier). Sorted."""
    try:
        import opening
        claims = sorted(opening.live_claims(root))
    except Exception:  # noqa: BLE001
        claims = []
    if claims:
        return claims
    bg = (data or {}).get("background_tasks")
    items = list(bg.values()) if isinstance(bg, dict) else bg if isinstance(bg, list) else []
    return sorted({str(t.get("id") or t.get("task_id") or t.get("description") or "agent") for t in items
                   if isinstance(t, dict) and _live_agent(t)})


def builder_hold(root: Path, data: dict) -> str:
    """While builders run, a stop is held ONCE per running-agent set (agent_set), naming the lead's own work;
    the next stop under the same set goes through. It bumps neither cont nor cont_seg, and at most block_cap() - 5 of
    these holds are given over the build. Why: builders share the lead's checkout, so progress_key changes at every
    builder edit and a progress-keyed hold never ran out while they worked; a stop that goes through here ends only the
    turn, because the builder's notification resumes the session. '' otherwise."""
    try:
        names = agent_set(root, data)
        lead = lead_sig(root)
        if holds.get(root, BUILDER_HOLD_SET) == names and holds.get(root, BUILDER_HOLD_LEAD) == lead:
            return ""
        if holds.count(root, BUILDER_HOLD_TOTAL) >= max(0, block_cap() - 5):
            return ""
        holds.update(root, BUILDER_HOLD_SET, lambda _: names)
        holds.update(root, BUILDER_HOLD_LEAD, lambda _: lead)
        holds.bump(root, BUILDER_HOLD_TOTAL)
        if short := helpers_line(root, data):
            return short
        task_item = ""
        try:
            import scoreboard
            _, d = _board(root)
            c = next((c for c in scoreboard._ranked(d) if c[0] in scoreboard.TASK_KINDS), None)
            task_item = f"The scoreboard's first task item: {c[4]}\n" if c else ""
        except Exception:  # noqa: BLE001
            pass
        return (f"bench-clone: builders are running ({', '.join(names) or 'background agents'}); they own the screen "
                "files they claimed. " + holds.GOAL + "\nWhile they run, do the work only the lead does: plan the "
                "tasks (clone/private/task_plan.md, its work table first) and start task-builders as the task guide "
                "says, run the task check (check_tasks.py) and quick_check.py . --fast in the background and fix "
                "what they report, and fill seed records. Leave the files a builder claimed to that builder.\n"
                + task_item + unspawned_line(root).lstrip() + ("\n" if unspawned_line(root) else "")
                + "This hold is said once for this set of builders, and again after you change a task or "
                "the seed. A stop after it ends only this turn: "
                "the next builder report resumes the session, and you apply it then.")
    except Exception:  # noqa: BLE001
        return ""


HELPERS_KEY = "helpers_full"   # holds.json: {"agents", "gaps", "t", "seg"} at the last full stop text while helpers ran
HELPERS_FULL_S = 600.0         # while helpers run, the full text at least this often
HELPERS_SHORT = "helper(s) still running; their notices resume you. Meanwhile do the lead's work: tasks, seed, unowned screens"


def unspawned_line(root: Path) -> str:
    """' Not started yet: ...' naming the task units fanout printed that were never launched (worklist.unspawned_units);
    '' when none. A unit's goldens may replay against screens still being fixed: it runs its own task check and
    repairs its tasks after the fixes land, so waiting for the screens only makes the task work serial."""
    try:
        import worklist
        units = worklist.unspawned_units(root)
    except Exception:  # noqa: BLE001
        return ""
    if not units:
        return ""
    return (f" Not started yet: {', '.join(units)} (fanout printed their briefs; no launch was seen). They write the "
            "workflows' further tasks and repair their own goldens once screen fixes land, so start them now: one "
            "Agent call each, subagent_type bench-clone:task-builder, run_in_background true, prompt: Read "
            "clone/private/fanout/<unit>.md and do exactly what it says.")


def helpers_line(root: Path, data: dict | None, gaps: str | None = None) -> str:
    """While the Stop input `data` lists the lead's helpers running (builders_running): ONE line in place of a held
    stop's full text (the scoreboard, the builder hold) when nothing changed since the last full one; '' when the full
    text is due (no helper running, no full text yet this segment, a helper of the last full text finished, the open
    gaps changed, or HELPERS_FULL_S passed), and the full text is then recorded as shown. It never decides whether a
    stop is held, only how long its text is. Why: the lead re-read a ~4k-character scoreboard about 160 times a build,
    each a full-context turn, mostly while its own helpers were still running and their notices were what it waited
    for. '' without `data` and on any error."""
    try:
        if data is None or not builders_running(root, data):
            return ""
        names = agent_set(root, data)
        if gaps is None:
            gaps = _gaps_said(_board(root)[1])
        now, seg = time.time(), holds.segment(root)
        last = holds.get(root, HELPERS_KEY)
        if (isinstance(last, dict) and last.get("seg") == seg and last.get("gaps") == gaps
                and not set(last.get("agents") or []) - set(names)
                and 0 <= now - float(last.get("t") or 0) < HELPERS_FULL_S):
            shown = ", ".join(names[:6]) + (", ..." if len(names) > 6 else "")
            return f"bench-clone: builders are running ({shown}): {len(names)} {HELPERS_SHORT}." + unspawned_line(root)
        holds.update(root, HELPERS_KEY, lambda _: {"agents": names, "gaps": gaps, "t": now, "seg": seg})
        return ""
    except Exception:  # noqa: BLE001
        return ""


PROGRESS_SKIP = ("clone/.hooks", ".budget.json", "STATUS.md", "clone/STATUS.md", "clone/NOW.md", "NOW.md",
                 "clone/.server.log", "clone/.server.pid")   # the plugin's own dev-server files
GIT_WAIT_S = 4   # under the Stop hook's 10 s timeout (hooks.json), with room for the rest of the hook
UNTRACKED_MAX = 5000   # untracked files hashed by stat, at most
CLI_BLOCK_CAP_DEFAULT = 8   # Claude Code's default for CLAUDE_CODE_STOP_HOOK_BLOCK_CAP


def block_cap() -> int:
    """The Stop-hook block cap Claude Code enforces in this session: CLAUDE_CODE_STOP_HOOK_BLOCK_CAP from the hook's
    environment (the CLI passes its own), else the CLI default (the launchers set 30; a launch without
    it is overridden at block 8)."""
    raw = os.environ.get("CLAUDE_CODE_STOP_HOOK_BLOCK_CAP")
    try:
        n = CLI_BLOCK_CAP_DEFAULT if raw is None or raw.strip() == "" else int(raw)
    except ValueError:
        return CLI_BLOCK_CAP_DEFAULT
    if n == 0:   # the CLI's "no cap" : the segment's own CONT_SEG_CAP bounds the holds
        return CONT_SEG_CAP
    return n if n >= 2 else CLI_BLOCK_CAP_DEFAULT


def _digest_git(root: Path, h, *args) -> None:
    """Feed git's raw output to hash h in chunks: no decoding (a non-UTF-8 byte in an uncommitted file
    would make a decode raise and disable every continue hold) and no 100 MB buffer on a large dirty tree."""
    try:
        p = subprocess.Popen(["git", *args], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            for chunk in iter(lambda: p.stdout.read(1 << 16), b""):
                h.update(chunk)
        finally:
            p.stdout.close()
            try:
                p.wait(timeout=GIT_WAIT_S)
            except subprocess.TimeoutExpired:
                p.kill()   # own child only
                p.wait()
    except (OSError, subprocess.SubprocessError):
        h.update(b"?")


def progress_key(root: Path) -> str:
    """HEAD plus a digest of the uncommitted work (tracked diff and untracked file names), so the held-stop count
    resets on progress, committed or not. Why: a build can edit files between holds but decline to commit (Claude
    Code's rule to commit only when asked); a HEAD-only count then spends its holds in minutes and the close-out ends
    the build early. A model that only answers with status text makes no progress, so its count still runs out;
    CONT_SEG_CAP bounds the segment."""
    import hashlib
    head = _git(root, "rev-parse", "--short", "HEAD") or "nohead"
    # hook, launcher and status files change at every stop whatever the model does, and a `git add -A` can track them
    skip = [f":(exclude){x}" for x in PROGRESS_SKIP]
    h = hashlib.sha1()
    _digest_git(root, h, "diff", "HEAD", "--no-ext-diff", "--no-color", "--", ".", *skip)
    h.update(b"\0")
    # untracked files by name, size and mtime: their edits are progress too (a file the scaffold did not commit)
    try:
        r = subprocess.run(["git", "ls-files", "-z", "--others", "--exclude-standard", "--", ".", *skip], cwd=root,
                           capture_output=True, timeout=GIT_WAIT_S)
        for name in r.stdout.split(b"\0")[:UNTRACKED_MAX]:
            if name:
                try:
                    st = (Path(root) / os.fsdecode(name)).stat()
                    h.update(name + b"|%d|%d\0" % (st.st_size, st.st_mtime_ns))
                except OSError:
                    h.update(name + b"\0")
    except (OSError, subprocess.SubprocessError):
        h.update(b"?")
    return f"{head}:{h.hexdigest()[:10]}"


def _left_text(root: Path) -> str:
    """'N min and $X are left of the run's caps', from spend.json, or '' when unknown."""
    try:
        sp = holds.spend(root) or {}
        parts = []
        if sp.get("cap_min"):
            parts.append(f"{max(0.0, float(sp['cap_min']) - float(sp.get('minutes') or 0)):.0f} min")
        if sp.get("cap_usd"):
            parts.append(f"${max(0.0, float(sp['cap_usd']) - float(sp.get('cost_usd') or 0)):.2f}")
        return " and ".join(parts)
    except (ValueError, TypeError):
        return ""


CLOSEOUT_MAX = 3   # close-outs per segment when the model works past one
AGENT_TASK_TYPES = ("subagent", "teammate", "cloud session",                      # the Stop input (CLI 2.1.325)
                    "local_agent", "agent", "remote_agent", "in_process_teammate")  # the stream's task_type
LIVE_STATUS = ("running", "pending", "")


def builders_running(root: Path, data: dict) -> bool:
    """A builder unit or another agent the session started is still running. The Stop input carries background_tasks
    (items {id, type, status, description, agent_type}, type a label such as "subagent"):
    when the key is present it is the answer, so a builder that died without its final commit does not hold the
    close-out off for its claim's 20 minutes with nothing left to wake the session. Without the key, a
    live claim (commit_units.sh) renewed in the last CLAIM_RECENT_S counts (recent_claims), build-* and fix-* units
    alike. A dev server or a check is not an agent."""
    try:
        data = data or {}
        if "background_tasks" in data:
            bg = data.get("background_tasks")
            items = list(bg.values()) if isinstance(bg, dict) else bg if isinstance(bg, list) else []
            return any(isinstance(t, dict) and _live_agent(t) for t in items)
        return bool(recent_claims(root))
    except Exception:  # noqa: BLE001
        return False


CLAIM_RECENT_S = 600.0   # without background_tasks, a claim counts only if renewed this recently


def recent_claims(root: Path, secs: float = CLAIM_RECENT_S) -> dict:
    """The live claims (opening.live_claims) whose claim file was written or renewed (each unit commit renews it)
    within secs. A builder that died without its final commit leaves a claim live for its 20-minute TTL;
    with no background_tasks in the Stop input that stale claim would hold the close-out off with nothing left to
    resume the session, and the run could end with no State: DONE line. {} on any error."""
    try:
        import opening
        live = opening.live_claims(root)
        if not live:
            return {}
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root,
                                capture_output=True, text=True, timeout=GIT_WAIT_S).stdout.strip()
        import unit_claims   # opening put verify-benchmark/scripts on sys.path
        fresh = unit_claims.live(str(Path(common) / "bench-units" / "claims"), secs) if common else {}
        return {u: ps for u, ps in live.items() if u in fresh}
    except Exception:  # noqa: BLE001
        return {}


CHECK_TASK = re.compile(r"quick_check|check_tasks|reach|walk_golden|verify|check|critic|test", re.I)
SERVER_TASK = re.compile(r"\b(dev|serve|server|next start|npm run|pnpm|yarn|vite)\b", re.I)


def check_running(data: dict) -> bool:
    """Whether the Stop input lists a live agent, or a live background Bash task that runs a check (its
    description or command names one) and is not a dev server. A check or an agent ends and its notification resumes
    the session; a dev server never ends, so it does not count."""
    try:
        bg = (data or {}).get("background_tasks")
        items = list(bg.values()) if isinstance(bg, dict) else bg if isinstance(bg, list) else []
        for t in items:
            if not isinstance(t, dict):
                continue
            if _live_agent(t):
                return True
            text = f"{t.get('description') or ''} {t.get('command') or ''}"
            if (str(t.get("status") or "").lower() in LIVE_STATUS and CHECK_TASK.search(text)
                    and not SERVER_TASK.search(text)):
                return True
        return False
    except Exception:  # noqa: BLE001
        return False


def agent_running(data: dict) -> bool:
    """Whether the Stop input lists a live background agent (a repair, fix or build unit): its notification resumes
    the session, so a stop that goes through ends only this turn."""
    try:
        bg = (data or {}).get("background_tasks")
        items = list(bg.values()) if isinstance(bg, dict) else bg if isinstance(bg, list) else []
        return any(isinstance(t, dict) and _live_agent(t) for t in items)
    except Exception:  # noqa: BLE001
        return False


def _live_agent(t: dict) -> bool:
    """A Stop-input background task that is an agent and still running."""
    kind = str(t.get("type") or t.get("task_type") or "").lower()
    agent = kind in AGENT_TASK_TYPES or bool(t.get("agent_type") or t.get("subagent_type"))
    return agent and str(t.get("status") or "").lower() in LIVE_STATUS


CLOSEOUT_KEY = "closeout"   # holds.json closeout:<segment>, at most one close-out per session segment


def final_walk_text(root: Path, sp: dict, reserved: bool) -> str:
    """'' when a completed reach walk covers the final app tree (a built-<sha>.json whose commit has the app
    files HEAD has, and no uncommitted change under app/). Else, while room remains, the close-out gap with the
    background reach command; at the hard cap or the last block (reserved) the STATUS line instead."""
    import scoreboard
    _, head = scoreboard._git(root, "rev-parse", "HEAD")
    _, on_head, _ = scoreboard.crawl(root, head)
    if on_head and not _git(root, "status", "--porcelain", "--", "app"):
        return ""
    cap = float(sp.get("cap_min") or 0)
    if reserved or (cap > 0 and float(sp.get("minutes") or 0) >= cap):
        return (" No reach walk ran on the final app tree: write `no walk on the final tree` under Complete: no in "
                "STATUS.md.")
    reach = Path(scoreboard.__file__).with_name("reach.py")
    run = ("a reach walk is running now: let it land, and" if scoreboard.walk_running(root) else
           f"start one in the background now (`python3 {reach} {root} --base-url http://127.0.0.1:<your server port> "
           "--skip-if-running`, Bash run_in_background) and")
    return (f" The close-out still lacks a completed reach walk on the final app tree: commit, {run} close out while it "
            "runs; put its result in STATUS.md, or, if it has not finished when you write DONE, `no walk on the final "
            "tree` under Complete: no. Why: only a walk of the final tree shows what an agent can reach in the "
            "shipped app.")


def closeout_stop(root: Path, data: dict, again: bool = False, reserved: bool = False) -> str:
    """A build whose held stops ran out before FINISH NOW, with no resumes left, otherwise ends with no State: DONE line,
    and reads as unfinished: the stop that every other hold lets through on a build with no
    State: DONE line, with no resume left or past the finish clock, gets the close-out once per session segment
    (holds.json closeout:<segment>); the next one goes
    through. Tasks whose golden path fails its replay are moved out first (park_red_tasks). '' when the hold is off, DONE
    is written, the close-out was given in this segment, or on any error."""
    try:
        if off() or holds.done_files(root):
            return ""
        # while a resume remains the launcher continues the run, and a DONE now would end it with budget
        # unused; with no budget file (no resumes stated) the run ends at this stop
        sp = holds.spend(root) or {}
        late = holds.past_finish(root, data.get("transcript_path") or "")
        if int(sp.get("resumes") or 0) < int(sp.get("max_resumes") or 0) and not late:
            return ""
        # early in the run (early_room) the close-out comes only at the last block the CLI allows
        # (reserved: stop_nudge's block_cap - 1); continue_stop rotates Next instead of letting the stop fall here
        if not late and not reserved and early_room(root, data.get("transcript_path") or ""):
            return ""
        # with builders or critics running, a stop that goes through ends only the turn (their notification starts
        # the next one, and DONE can come much later), so before the finish clock no close-out while one runs
        if not late and builders_running(root, data):
            return ""
        key, seg = f"{CLOSEOUT_KEY}:{holds.segment(root)}", holds.segment(root)
        given, prog = holds.count(root, key), progress_key(root)
        # said once; again at the reserved block, or after work since the last one, at most
        # CLOSEOUT_MAX (a close-out the model worked past must come again at the stop that ends the run)
        if given and not again and (given >= CLOSEOUT_MAX or holds.get(root, f"closeout_at:{seg}") == prog):
            return ""
        parked = park_red_tasks(root, "the close-out")
        try:
            walk = final_walk_text(root, sp, reserved)
        except Exception:  # noqa: BLE001
            walk = ""
        left = _left_text(root)
        left = (f" {left} are left of the run's caps, so name in Complete: no what that time would have built; "
                "this DONE is recorded as an early end, not a finished build." if left else "")
        text = ("bench-clone: this stop would end the run with no State: DONE line, and a run that ends without its "
                "state line reads as unfinished rather than as what it is. Close out now: commit what is uncommitted, "
                "then write State: DONE as a line of its own in STATUS.md, on the next line Complete: no with what is "
                "open (Complete: yes if nothing is), and the rest under Open questions; then stop. The DONE guard "
                "does not hold this DONE back." + walk + left + " " + (holds.GOAL_FINISH if late else holds.GOAL)
                + " (Said once per session.)"
                + ("\n" + parked if parked else ""))
        # recorded as given only once its text is built: a hook cut off before this line never counts as said
        holds.bump(root, key)
        holds.update(root, f"closeout_at:{seg}", lambda _: prog)
        return text
    except Exception:  # noqa: BLE001
        return ""


def closeout_given(root: Path) -> bool:
    """Whether this session segment already got the close-out (closeout_stop)."""
    try:
        return bool(holds.count(root, f"{CLOSEOUT_KEY}:{holds.segment(root)}"))
    except Exception:  # noqa: BLE001
        return False


def idle_stop(root: Path, data: dict) -> str:
    """Old name, kept for callers: continue_stop."""
    return continue_stop(root, data)


def done_stop(root: Path) -> str | None:
    """None when no State: DONE line is written (or the hold is off); '' when the DONE stands (no objective gap open,
    the one re-prompt already given, or the scoreboard cannot be read); else the one re-prompt."""
    try:
        if off() or not holds.done_files(root):
            return None
    except Exception:  # noqa: BLE001
        return None
    try:
        # a DONE that reached the state file by any route never ships a VALIDITY-RED task; once per move
        if moved := _park_hold(root):
            return ("bench-clone: State: DONE is written, and " + moved.replace(", then write State: DONE again",
                                                                                "; the DONE line stands") + ".")
        if holds.count(root, "done_reprompt") or holds.past_finish(root) or closeout_given(root):   # after the close-out a DONE stands
            return ""  # past the finish clock DONE stands (no "set State: BUILDING" re-prompt)
        text, d = _board(root)
        gaps = _gaps_said(d)
        if not gaps:
            return ""
        holds.bump(root, "done_reprompt")
        _note_next(root, d)
        return (f"bench-clone: DONE is written while the scoreboard shows objective gaps ({gaps}). This is the one "
                f"reminder; at the next stop DONE stands.\n{text}\n{_minute(d)}The gap Next names is work you can "
                "close: set State: BUILDING while you work on it, and write DONE again when the scoreboard shows "
                "nothing you can close. A gap you cannot close goes under UNVERIFIED in STATUS.md with what you tried. "
                + holds.GOAL)
    except Exception:  # noqa: BLE001
        return ""


BRAND_CAP = 3  # Stop blocks one set of brand hits may cause (then the stop goes through: never a trap); the DONE
# refusal has its own cap (BRANDDONE_CAP). The keep list never clears one (carry_over_allow.txt ships,
# so a kept name would ship); nor does a `#- <term>` drop in clone/private/brands.txt: a drop is self-certified, and
# brand_scan honours one only for a drafted organisation a frame shows as a label, never a vendor or product
VENDOR_CAT = "vendors and products"
NO_TEXT = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".avif", ".bmp", ".webm", ".mp4", ".pyc", ".woff",
           ".woff2", ".ttf", ".otf", ".zip", ".gz", ".db", ".sqlite", ".pdf"}


BRANDDONE_CAP = 3   # brand DONE refusals over the build: a misdrafted interface word never traps DONE
UI_TERMS = ("clone", "ui_terms.txt")   # `<term> | <frame>: <where>` lines: interface text a frame shows (ships)


def _kept_terms(root: Path, terms: set[str]) -> set[str]:
    """terms plus every vendor or product term seen before, kept in clone/.hooks/vendor_terms.json (the hooks' own
    folder), so a removed or emptied pd_draft.json never clears the brand hold."""
    f = holds.hooks_dir(root) / "vendor_terms.json"
    try:
        old = set(json.loads(f.read_text()))
    except (OSError, ValueError, TypeError):
        old = set()
    if terms - old:
        try:
            tmp = f.with_name(f"vendor_terms.json.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(sorted(terms | old)))
            os.replace(tmp, f)
        except OSError:
            pass
    return terms | old


def _ui_terms(root: Path) -> set[str]:
    try:
        lines = Path(root, *UI_TERMS).read_text(errors="replace").splitlines()
    except OSError:
        return set()
    return {ln.split("|", 1)[0].strip().casefold() for ln in lines if "|" in ln and ln.split("|", 1)[1].strip()}


def vendor_hits(root: Path) -> list[str]:
    """'path:line' (line 0: the path itself) of every shipped file (git ls-files -co --exclude-standard) holding, as a
    whole word in any case, a term prep drafted as a vendor or product (clone/private/pd_draft.json, and every such
    term seen before: _kept_terms) and not listed as interface text in clone/ui_terms.txt. A shipped product name is a
    leak whether it lands in app code or in STATUS.md."""
    try:
        draft = json.loads((root / "clone" / "private" / "pd_draft.json").read_text())
    except (OSError, ValueError):
        draft = {}
    found = {t.strip() for t, e in draft.items() if isinstance(e, dict) and e.get("category") == VENDOR_CAT
             and len(t.strip()) >= 4} if isinstance(draft, dict) else set()
    ui = _ui_terms(root)
    terms = sorted((t for t in _kept_terms(root, found) if t.casefold() not in ui), key=len, reverse=True)
    if not terms:
        return []
    rx = re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(t.strip()) for t in terms) + r")(?![A-Za-z0-9])", re.I)
    hits = []
    for rel in _git(root, "ls-files", "-co", "--exclude-standard").splitlines()[:20000]:
        if not rel or "node_modules/" in rel or rel.startswith((".git/", "clone/private/")) or rel == "/".join(UI_TERMS):
            # clone/private is deid_scan's never-ship RED (git-ignore it), not a name to replace
            continue
        if rx.search(rel):
            hits.append(f"{rel}:0")
        f = root / rel
        if f.suffix.lower() in NO_TEXT:
            continue
        try:
            if not f.is_file() or f.stat().st_size > 3_000_000:
                continue
            text = f.read_text(errors="ignore")
        except OSError:
            continue
        hits += [f"{rel}:{n}" for n, ln in enumerate(text.splitlines(), 1) if rx.search(ln)]
    return hits


def brand_text(root: Path, kind: str = "brand") -> str:
    """The brand item while a shipped file names a drafted vendor or product (a drop never clears one): every DONE refusal
    ("branddone"), and at most BRAND_CAP Stop blocks over the whole build ("brand"; a key on the hit lines or files
    reset on every edit, and fixing one file at a time multiplied them); ''."""
    hits = vendor_hits(root)
    if not hits:
        return ""
    files = sorted({h.rsplit(":", 1)[0] for h in hits})
    if holds.count(root, kind) >= (BRAND_CAP if kind == "brand" else BRANDDONE_CAP):
        return ""
    holds.bump(root, kind)
    return (f"{len(hits)} place(s) in {len(files)} shipped file(s) hold a term prep drafted as the recorded software's "
            f"vendor or product ({', '.join(hits[:8])}{' ...' if len(hits) > 8 else ''}; line 0 is a file's path; the "
            "term is in clone/private/pd_draft.json under \"vendors and products\"). Commit first (the commit scrub "
            "replaces the terms your personal-data file lists), then replace what is left with its surrogate or a role "
            "(\"the EHR\", \"the portal\"), notes and STATUS.md included, since they ship. Neither the keep list "
            "nor a `#- <term>` drop in clone/private/brands.txt clears a vendor or product term. Only a term a frame "
            "shows as interface text (a button or menu label, not a company or product name) may stay: list it in "
            "clone/ui_terms.txt as `<term> | <frame>: <where it shows>` (it ships, and the privacy reviewer checks it)")


def brand_stop(root: Path, transcript: str = "") -> str:
    """The Stop block for a brand hit (BRAND_CAP stops over the build), ''. stop_nudge calls it first: it comes before
    an accepted DONE (a build that took another branch first would never see the STATUS.md hit)."""
    try:
        if off():
            return ""
        brand = brand_text(root)
        return f"bench-clone: not finished: {brand}." if brand else ""
    except Exception:  # noqa: BLE001
        return ""


# A one-word organisation the recordings show in a payer or vendor column (prep's "organisation_word": often an
# everyday word, so never an active term) copied into seed or data files ships a recorded payer or vendor. Matched
# whole-word, case as recorded, in data files only (an interface label holding the same word stays free), and said at
# most ORGWORD_CAP times at a stop, never at DONE and never past the finish clock (a false hit must not trap a build).
ORGWORD_CAT = "organisation_word"
ORGWORD_CAP = 2
DATA_FILE = re.compile(r"(?:^|/)(?:data|fixtures?|seeds?)/|seed", re.I)


def orgword_hits(root: Path) -> list[str]:
    """'path:line' of every tracked seed or data file (DATA_FILE) holding a drafted organisation word, whole word and
    case as recorded."""
    try:
        draft = json.loads((root / "clone" / "private" / "pd_draft.json").read_text())
    except (OSError, ValueError):
        return []
    terms = sorted({t.strip() for t, e in draft.items() if isinstance(e, dict) and e.get("category") == ORGWORD_CAT
                    and len(t.strip()) >= 3}, key=len, reverse=True) if isinstance(draft, dict) else []
    if not terms:
        return []
    rx = re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(map(re.escape, terms)) + r")(?![A-Za-z0-9])")
    hits = []
    for rel in _git(root, "ls-files", "-co", "--exclude-standard").splitlines()[:20000]:
        if not rel or not DATA_FILE.search(rel) or "node_modules/" in rel or rel.startswith(("clone/", ".git/")):
            continue
        f = root / rel
        if f.suffix.lower() in NO_TEXT:
            continue
        try:
            if not f.is_file() or f.stat().st_size > 3_000_000:
                continue
            text = f.read_text(errors="ignore")
        except OSError:
            continue
        hits += [f"{rel}:{n}" for n, ln in enumerate(text.splitlines(), 1) if rx.search(ln)]
    return hits


def orgword_stop(root: Path, transcript: str = "") -> str:
    """The Stop block while a seed or data file holds a recorded one-word organisation (ORGWORD_CAP stops over the
    build, none past the finish clock), ''."""
    try:
        if off() or holds.past_finish(root, transcript) or holds.count(root, "orgword") >= ORGWORD_CAP:
            return ""
        hits = orgword_hits(root)
        if not hits:
            return ""
        holds.bump(root, "orgword")
        files = sorted({h.rsplit(":", 1)[0] for h in hits})
        return (f"bench-clone: not finished: {len(hits)} place(s) in {len(files)} seed or data file(s) hold a one-word "
                f"organisation name a recording shows in a payer or vendor column ({', '.join(hits[:8])}"
                f"{' ...' if len(hits) > 8 else ''}; the word is in clone/private/pd_draft.json under "
                "\"organisation_word\"). Every organisation in seed data is an invented name, even a one-word one: "
                "replace each with a coined name (surrogates.py), commit, and go on. A word there that is no "
                "organisation (a status, a department) can stay. This reminder comes at most "
                f"{ORGWORD_CAP} times.")
    except Exception:  # noqa: BLE001
        return ""


def off() -> bool:
    """BENCH_CLONE_BUILD_HOLD=off in the hook process's environment (the hook tests of the other Stop mechanisms; a
    model's Bash shell cannot set it)."""
    return os.environ.get("BENCH_CLONE_BUILD_HOLD", "").lower() == "off"


TASKS_CAP = 6  # DONE refusals while the task check is RED, stale or never run (then DONE goes through); fixing every RED can take several rounds
TASKS_LATE_CAP = 1  # past the finish clock one refusal in all, so the close-out keeps its DONE line
TASKS_GAP_S = 30  # DONE writes this close together (STATUS.md and NOW.md in one message) count once


# The room runs to a margin before the caps, not only to the close-out (which starts early enough that a hold ending
# there barely acts; the close-out, screens frozen and the lead alone, is the time it is for). The margin is the larger
# of ROOM_END_USD, ROOM_END_FRAC of the cap and ROOM_END_MIN minutes at the run's recent rate (capped like the close-out
# reserve; a fixed dollar margin is only a few minutes while builders still spend), and ROOM_END_MIN wall minutes.
ROOM_END_USD = 0.50
ROOM_END_FRAC = 0.06
ROOM_END_MIN = 8.0
ROOM_LAG_MIN = 1.0   # spend.json is written once a minute, so the cost read can be a minute old
BURST_SPAN_MIN = (1.0, 3.0)   # a burst after a quiet window shows in the 1-3 minute rate first
AGENT_RECENT_S = 120.0   # a subagent tool call this recent keeps the full margin: subagents can spend through the
# room faster than a one-minute-old spend.json shows


def agents_active(root: Path) -> bool:
    """True when a subagent made a tool call in the last AGENT_RECENT_S seconds (post_tool's agent_seen)."""
    import time
    try:
        return time.time() - float(holds.get(root, "agent_seen") or 0) < AGENT_RECENT_S
    except (TypeError, ValueError):
        return False


def room_state(root: Path) -> tuple[str, bool]:
    """(text, ended). text: '$X of $Y spent, minute M of N; ...' while the launcher's run (spend.json) has room, ''
    otherwise. ended: True only when the room reached its margin (not for the last resume, no wall cap
    or a malformed file, where the counted holds apply). Before the close-out (holds.run_out: a reserve of at least
    8% of the cap and 10 minutes) the room never ends; after it, it ends at the larger of ROOM_END_USD,
    ROOM_END_FRAC of the cap and ROOM_END_MIN + ROOM_LAG_MIN minutes at the faster of the 1-3 and 5-10 minute spend
    rates (capped at the close-out reserve's 15%), or ROOM_END_MIN wall minutes before the cap."""
    try:
        sp = holds.spend(root)
        if not sp:
            return "", False
        cost, cap = float(sp.get("cost_usd") or 0), float(sp["cap_usd"])
        mins, cap_min = float(sp.get("minutes") or 0), float(sp.get("cap_min") or 0)
        if not cap_min:   # no wall cap, no room
            return "", False
        if sp.get("max_resumes") is not None and int(sp.get("resumes") or 0) >= int(sp["max_resumes"]):
            return "", False
        rates = [r for r in (holds.recent_rate(root, sp), holds.recent_rate(root, sp, BURST_SPAN_MIN)) if r is not None]
        rate = max(rates) if rates else (cost / mins if mins >= 5.0 else 0.0)
        margin = max(ROOM_END_USD, ROOM_END_FRAC * cap,
                     min((ROOM_END_MIN + ROOM_LAG_MIN) * rate, holds.CLOSE_RESERVE_MAX_FRAC * cap))
        if agents_active(root):   # subagents can outspend any rate the lag lets the hook see
            margin = max(margin, holds.CLOSE_RESERVE_MAX_FRAC * cap)
        end_usd = cap - margin
        end_min = cap_min - ROOM_END_MIN
        if holds.run_out(sp) and (cost >= end_usd or mins >= end_min):
            return "", True
        return (f"${cost:.2f} of ${cap:.2f} spent, minute {mins:.0f} of {cap_min:.0f}; the hold lifts near "
                f"${end_usd:.2f} (it moves with the spend rate) or at minute {end_min:.0f}, in time to commit and "
                "write DONE", False)
    except (KeyError, ValueError, TypeError):
        return "", False


def room_left(root: Path) -> str:
    """room_state's text."""
    return room_state(root)[0]


def room_end_notice(root: Path) -> str:
    """Once, the first time the room ends after a DONE was held for it (nothing told the lead, whose
    last refusal said to keep fixing until the room lifts): write State: DONE now. '' otherwise."""
    try:
        if not holds.count(root, "room_quoted") or holds.count(root, "room_end_told") or holds.done_files(root):
            return ""
        if not room_state(root)[1] or agents_active(root):   # an end from the agents' margin may reopen
            return ""
        holds.bump(root, "room_end_told")
        parked = park_red_tasks(root)   # tasks whose golden does not replay are not shipped
        # the DONE instruction always stands; what parking found is information. The margin left is for
        # the commit and the DONE line, so nothing here asks for a new check that could run the run into its caps
        return ("bench-clone: the run's room for the tasks is spent: write State: DONE now (commit first if anything "
                "is uncommitted; Complete: no with what is open). The rest of "
                "the spend and time is the margin that keeps the run inside its caps." + ("\n" + parked if parked else ""))
    except Exception:  # noqa: BLE001
        return ""


RUNNING_STOPS = 2   # "a check is running, wait for it" refusals per HEAD; then the counted holds apply


def workflows_without_tasks(root: Path) -> int:
    """Recorded workflows (clone/private/steps/*.md whose first line names a workflow recording) when clone/tasks holds
    no task file; 0 otherwise or on any error."""
    try:
        if any((root / "clone" / "tasks").glob("*.json")):
            return 0
        n = 0
        for f in (root / "clone" / "private" / "steps").glob("*.md"):
            with open(f, errors="replace") as fh:
                n += "workflow recording" in fh.readline()
        return n
    except OSError:
        return 0


# A task moves out only for a VALIDITY RED (check_tasks.RED_CLASS: as written it cannot be scored as a working task; a
# fault in the check, its browser or its server is BAR there and never moves a task). Older logs carry no class; their
# golden-replay failures are the one VALIDITY RED they can name.
V2_FAILS, WALKER_FAULT = "the golden replay does not pass", "the walker could not read the page"
PARK_RE = re.compile(r"(?m)^RED (\S+) (\S+): (.*?)\s*\[VALIDITY: [^\n]*$")
LEGACY_RE = re.compile(r"(?m)^RED (\S+) (V2): (" + re.escape(V2_FAILS) + r"\b[^\n]*)$")
START_RE = re.compile(r"(?m)^check_tasks started (\d+)$")   # check_tasks.py writes it into its log file, before RESULT
IDS_RE = re.compile(r"(?m)^check_tasks ids: (.*)$")         # the task ids a check ran (full or --task)
BLOBS_RE = re.compile(r"(?m)^check_tasks blobs: (.*)$")     # {task file stem}={git blob id of the bytes it read}
# one entry of that line: the blob id is always 40 hex digits, so a stem holding a space or an "=" still parses
BLOB_RE = re.compile(r"(?:^| )(.+?)=([0-9a-f]{40})(?= |$)")
VERDICTS_BUDGET_S = 2.0   # every _verdicts walk of one hook process; past it the freshness is unknown and every hold
# built on it lets go
_VERDICTS_T0: list = []   # when this hook process first walked (one budget for all its calls: a stop can walk twice)


def _task_logs(root: Path) -> list:
    """[(start, path, text, ids or None)] for every task check log that ran the replays (full or --task), newest
    first. ids None: an older log, which names no ids (it covers the set only when it is a full check)."""
    out = []
    for p in (root / "clone" / "evidence").glob("check_tasks-*.log"):
        if not re.fullmatch(r"check_tasks-\d{8}T\d{6}Z-.*\.log", p.name):
            continue
        text = p.read_text(errors="replace")
        if ("replays: skipped (--no-replays" in text or "ship check (--ship):" in text   # a --ship run is no replay proof
                or not re.search(r"(?m)^check_tasks: \d+ task\(s\)", text)):
            continue
        st, ids = START_RE.search(text), IDS_RE.search(text)
        out.append((int(st.group(1)) if st else 0, p, text, ids.group(1).split() if ids else None))
    return sorted(out, key=lambda x: (x[0], x[1].name), reverse=True)


# walk_golden.v18_row's '*' row as check_tasks logs it; it names every unread request line, comma separated
V18_STAR_RE = re.compile(r"(?m)^RED \* V18: the app never reads the reply of (.+?): a failed save goes ")
V18_TASK_RE = re.compile(r"^RED (\S+) V18: the app never reads the reply of (.+?): a failed save goes ")


def app_wide_unread(root: Path, ids) -> set:
    """The request lines the newest FULL task check (one that covered every id in ids) reported as its
    environment-wide V18 row (task '*'): one fault in the app's fetch helper. Empty when that check has no such row
    or no full check ran. A --task run sees one task, so it cannot tell an app-wide reply from the task's own."""
    ids = list(ids)
    for _, _p, text, got in _task_logs(root):
        if not ids or not all(_covers(text, got, t, len(ids)) for t in ids):
            continue
        return {x.strip() for m in V18_STAR_RE.finditer(text) for x in m.group(1).split(", ") if x.strip()}
    return set()


def _covers(text: str, ids, tid: str, n_tasks: int):
    """True when the log checked the task, False when it did not, None when it cannot say: an older log
    names no ids, so it covers the set only when its count is the set's; any other count may be a set the task was
    in (a newer reading of it), so no older log may stand in for it."""
    if ids is not None:
        return tid in ids
    m = re.search(r"(?m)^check_tasks: (\d+) task\(s\)", text)
    return True if m and int(m.group(1)) == n_tasks else None


def _app_changed(root: Path, sha: str) -> list:
    """Shipped files that differ between the build sha and the working tree (tasks, evidence, notes aside); None when
    git cannot tell. bench_common owns the filter, so the build line's "dirty" and this freshness agree."""
    return _bench_common().app_changed(root, sha)


def _bench_common():
    v = str(HERE.parents[0] / "skills" / "verify-benchmark" / "scripts")
    if v not in sys.path:
        sys.path.insert(0, v)
    import bench_common  # noqa: PLC0415
    return bench_common


def _task_fresh(root: Path, text: str, task: Path, memo: dict | None = None) -> str:
    """'' when this log's check of the task still holds (per-task freshness): it ran on a clean build whose shipped
    files are unchanged in the tree now, and the task file holds the bytes the check read (its `check_tasks blobs:`
    line), or, for an older log that names none, it started after the task file's last change; else why not."""
    sha = _bench_common().clean_build(text)   # the one reader of the line check_tasks writes
    if not sha:
        return "its log names no clean build (no sha, a stale server or uncommitted changes)"
    memo = {} if memo is None else memo   # {sha: changed}: one git diff per tested build, however many tasks
    changed = memo[sha] if sha in memo else memo.setdefault(sha, _app_changed(root, sha))
    if changed is None:
        return "git cannot compare the build it tested with the tree now"
    if changed:
        return "shipped files have changed since the build it tested"
    st = START_RE.search(text)
    if not st:
        return "its log has no start time"
    blobs = BLOBS_RE.search(text)
    if blobs:   # the bytes the check read: the task file now must be those bytes, whatever its mtime
        read = dict(BLOB_RE.findall(blobs.group(1))).get(task.stem)
        key = ("blob", str(task))
        if key not in memo:
            memo[key] = _bench_common().blob_hash(task.read_bytes())
        return "" if read and read == memo[key] else "the task file changed after it started"
    if task.stat().st_mtime > int(st.group(1)):   # an older log names no bytes: its start against the file's mtime
        return "the task file changed after it started"
    return ""


class VerdictsTimeout(TimeoutError):
    """_verdicts ran past VERDICTS_BUDGET_S: a hook must answer inside its timeout, so the holds built on it let go."""


def _verdicts_clock() -> None:
    """Raise VerdictsTimeout once this hook process has spent VERDICTS_BUDGET_S since its first _verdicts walk."""
    if not _VERDICTS_T0:
        _VERDICTS_T0.append(time.monotonic())
    if time.monotonic() - _VERDICTS_T0[0] > VERDICTS_BUDGET_S:   # freshness unknown: every caller fails soft
        raise VerdictsTimeout(f"task freshness took over {VERDICTS_BUDGET_S} s")


def _verdicts(root: Path, tasks: list) -> tuple[dict, dict, dict, dict]:
    """Per task, from its own newest check, or its newest fresh one when that is stale: ({task: [(check, msg)] VALIDITY rows} fresh, {task: (reason, why stale)},
    {task: log name}, {task: True} fresh with no RED row of its own at all: GREEN for parking). A task whose only REDs
    are BAR rows is not GREEN: it is no cover for its workflow (c6h: two BAR-RED variants let the park move the
    workflow's one end-to-end task)."""
    logs = _task_logs(root)
    red, stale, src, green, memo = {}, {}, {}, {}, {}
    for t in tasks:
        _verdicts_clock()
        tid = t.stem
        hit = None
        # the newest covering log, or when it is stale the newest one that is fresh: a check of the tree as it is now
        # (its build's shipped files equal the tree's) holds whatever stale run came after it
        for _, p, text, ids in logs:
            c = _covers(text, ids, tid, len(tasks))
            if c is None:
                break
            if c:
                _verdicts_clock()   # one task's walk over many logs can run past the budget on its own
                fw = _task_fresh(root, text, t, memo)
                if hit is None:
                    hit = (p, text, fw)
                if not fw:
                    hit = (p, text, fw)
                    break
        if hit is None:
            continue
        p, text, w = hit
        why = [(c, m) for i, c, m in PARK_RE.findall(text) if i == tid]
        if not why and IDS_RE.search(text) is None:
            why = [(c, m) for i, c, m in LEGACY_RE.findall(text) if i == tid and WALKER_FAULT not in m]
        if not why:
            if not w and not _own_bar(text, tid, [p.stem for p in tasks]):
                green[tid] = True
            continue
        src[tid] = p.name
        if w:
            stale[tid] = (_reason(why), w)
        else:
            red[tid] = why
    return red, stale, src, green


def _own_bar(text: str, tid: str, ids: list) -> bool:
    """True when the log has a BAR RED row of the task's own: not an environment check (ENV_CHECKS) and not one every
    task of a set of 2 or more carries with the same text (task id aside: one app-wide fault, fixed once). Such a task
    is no GREEN cover for its workflow. The task id is matched literally, so an id with a space reads too."""
    def rows(t):   # [(check, text)] of t's BAR rows
        return re.findall(r"(?m)^RED " + re.escape(t) + r" (\S+): (.*?)\s*\[BAR: [^\n]*$", text)

    def same(c, m, u):   # u carries the row too: the same text, or the same once each task id reads <task>
        return any(cu == c and (mu == m or mu.replace(u, "<task>") == m.replace(tid, "<task>")) for cu, mu in rows(u))
    others = [u for u in ids if u != tid]
    return any(c not in ENV_CHECKS and not (others and all(same(c, m, u) for u in others)) for c, m in rows(tid))


def _reason(rows: list) -> str:
    return "; ".join(f"{c}: {m}" for c, m in rows)[:200]


# Whether a task's own fresh VALIDITY RED moves it out at the finish. The integration gate (whole-verdict
# parity on past builds' tasks) sets it; False keeps every task and lists the RED ones in STATUS.md.
PARK_VALIDITY = True
# checks about the whole environment (check_tasks.ENV_CHECKS): a task never moves for one of these, as no move fixes it
ENV_CHECKS = ("V10", "V11")


def _shared(red: dict, n_tasks: int) -> dict:
    """{(check, text): [tasks]} for the VALIDITY REDs that are one app fault, not a task's own: an environment check
    (ENV_CHECKS, grouped by check: their wording differs per replay), or the same check and text (task id aside)
    on every task of a set of 2 or more."""
    groups: dict = {}
    for tid, rows in red.items():
        for c, m in rows:
            key = (c, "") if c in ENV_CHECKS else (c, m.replace(tid, "<task>"))
            groups.setdefault(key, set()).add(tid)
    return {k: sorted(v) for k, v in groups.items() if k[0] in ENV_CHECKS or (n_tasks >= 2 and len(v) == n_tasks)}


def _workflow(p: Path) -> str:
    """The parking bucket of a task: its workflow key (bench_common.wf_key, check_tasks' key); a task with none is a
    bucket of its own (NUL + file stem), so it never counts as GREEN cover for another task."""
    try:
        w = json.loads(p.read_text()).get("workflow")
    except (OSError, ValueError, AttributeError):
        w = None
    k = _bench_common().wf_key(w) if isinstance(w, str) else ""
    return k or "\0" + p.stem


def _wf_name(w: str) -> str:
    return w[1:] + " (no workflow named)" if w.startswith("\0") else w


def shared_text(root: Path) -> str:
    """'one app fault reds N tasks (<check>: <msg>): fix it once' per shared VALIDITY RED in the tasks' fresh newest
    checks, '' when none: fixing it once clears every task it reds, where a repair per task would fix it N times."""
    try:
        tasks = sorted((root / "clone" / "tasks").glob("*.json"))
        red = _verdicts(root, tasks)[0] if tasks else {}
        out = []
        for (c, m), ids in sorted(_shared(red, len(tasks)).items()):
            msg = m or next(mm for cc, mm in red[ids[0]] if cc == c)
            out.append(f"one app fault reds {len(ids)} task(s) ({c}: {msg[:160]}): fix it once in the app, commit, "
                       "recheck; no task moves out for it")
        return "; ".join(out)
    except Exception:  # noqa: BLE001
        return ""


def shortfall_text(root: Path) -> str:
    """A recorded workflow whose tasks have no GREEN one in their fresh newest checks, named first in the task hold
    and routed to --repair: below one working task per workflow, the room goes to that workflow first."""
    try:
        import worklist
        tasks = sorted((root / "clone" / "tasks").glob("*.json"))
        red, stale, _, green = _verdicts(root, tasks)
        by = {}
        for p in tasks:
            by.setdefault(_workflow(p), []).append(p.stem)
        short = [(w, ids) for w, ids in sorted(by.items()) if not any(t in green for t in ids)
                 and any(t in red or t in stale for t in ids)]
        if not short:
            return ""
        n = lambda t: len(red.get(t) or []) or (1 if t in stale else 99)   # noqa: E731
        return "; ".join(f"workflow {_wf_name(w)} has no GREEN task: repair {min(ids, key=n)} first "
                         f"(`python3 {worklist.SCRIPTS / 'fanout.py'} {root} --repair`)" for w, ids in short)
    except Exception:  # noqa: BLE001
        return ""


# The workflow-floor hold. A recorded workflow whose tasks have no GREEN one cannot be parked (_park keeps them) and
# ships no working task for that workflow; in two builds the lead then repaired goldens itself or waited for the room's
# end, and --repair was never spawned. So while early_room lasts, a stop and a State: DONE write are held until a repair
# unit is claimed for that workflow's REDs (the claim is made after its newest RED task check, or is still live). It lets
# go at the finish clock, when early_room ends (EARLY_FRAC of the caps), after REPAIR_FAILS repair claims for it ended
# with the workflow still RED, and never in an interactive build (solo only, as every DONE hold).
# REPAIR_FAILS = 2: the first repair can fail on a fault its brief places on the wrong file; the second starts from
# the first's report and the newer check. A third costs one more unit cycle while tasks_text still holds DONE for the
# room, so past two the forced repair stops and the ordinary holds answer.
REPAIR_FAILS = 2
FLOOR_STOP_CAP = 5      # stop holds per workflow's newest RED check and session segment (then continue_stop answers)
FLOOR_KEY = "floor_fail"  # holds.json floor_fail:<workflow>: the ended repair claims ("unit@stamp") that left it RED


def _claim_files(root: Path) -> list:
    """[(unit, stamp, live, paths)] for every repair claim this repo made (commit_units.sh: live <unit>,
    .released-<unit>, .taken-<unit>); a claim is a repair claim when its fanout brief is a golden-repair brief
    (fanout.task_unit_brief / app_repair_brief), so the first task units that wrote the tasks never count."""
    common = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    d = Path(common) / "bench-units" / "claims" if common else None
    if d is None or not d.is_dir():
        return []
    import time
    sys.path.insert(0, str(HERE.parents[0] / "skills" / "verify-benchmark" / "scripts"))
    import unit_claims  # noqa: PLC0415
    ttl = float(os.environ.get("BENCH_UNITS_CLAIM_TTL") or unit_claims.CLAIM_TTL)
    out = []
    for f in d.iterdir():
        name, unit = f.name, f.name
        if name.endswith(".tmp"):
            continue
        for pre in (".released-", ".taken-"):
            if name.startswith(pre):
                unit = name[len(pre):]
        if unit.startswith("."):
            continue
        try:
            lines = f.read_text().splitlines()
            stamp = float(lines[0])
            head = (root / "clone" / "private" / "fanout" / f"{unit}.md").read_text(errors="replace")[:400]
        except (OSError, ValueError, IndexError):
            continue
        if "golden repair" not in head:
            continue
        live = unit == name and time.time() - stamp <= ttl
        out.append((unit, stamp, live, [p for p in lines[1:] if p]))
    return out


def floor_open(root: Path, transcript: str = "") -> list:
    """[(workflow, [RED task ids], newest RED log name)] for each recorded workflow the hold applies to: it has tasks,
    none GREEN in its fresh newest checks and at least one fresh VALIDITY RED (_verdicts), and no repair claim covers
    one of its RED tasks since that workflow's newest RED check (a live claim always covers: the unit is on it). The
    task-to-unit rule is fanout.repair_owned, the one --repair and the RED-log line use. A task's RED counts only for
    its own fault, as _park reads it: an environment check or a RED every task shares (one app fault, fixed once by
    the lead) never makes a workflow 'no GREEN'. [] when the hold is off, the build is not solo, a State: DONE line is
    written or the close-out was given (its 'then stop' stands), early_room is over, past the finish clock, or on any
    error. Ended repair claims older than the newest RED check are recorded as failed; REPAIR_FAILS of them let the
    workflow go."""
    try:
        import stop_nudge
        if (off() or not stop_nudge.solo(root) or holds.done_files(root) or closeout_given(root)
                or holds.past_finish(root, transcript) or not early_room(root, transcript)):
            return []
        tasks = sorted((root / "clone" / "tasks").glob("*.json"))
        if not tasks:
            return []
        red, _stale, src, green = _verdicts(root, tasks)
        one = set(_shared(red, len(tasks)))
        red = {t: rows for t, rows in red.items()
               if any(c not in ENV_CHECKS and (c, m.replace(t, "<task>")) not in one for c, m in rows)}
        if not red:
            return []
        starts = {p.name: st for st, p, _t, _i in _task_logs(root)}
        by: dict = {}
        for p in tasks:
            by.setdefault(_workflow(p), []).append(p)
        sys.path.insert(0, str(HERE.parents[0] / "skills" / "clone-from-videos" / "scripts"))
        import fanout  # noqa: PLC0415
        claims = None
        out = []
        for w, ps in sorted(by.items()):
            reds = [p for p in ps if p.stem in red]
            if not reds or any(p.stem in green for p in ps):
                continue
            newest = max(reds, key=lambda p: starts.get(src.get(p.stem, ""), 0))
            at = starts.get(src.get(newest.stem, ""), 0)
            claims = _claim_files(root) if claims is None else claims
            mine = [c for c in claims if any(fanout.repair_owned(root, p.stem, p, {c[0]: c[3]}) for p in reds)]
            if any(live or stamp >= at for _u, stamp, live, _p in mine):
                continue
            ended = {f"{u}@{int(stamp)}" for u, stamp, live, _p in mine if not live and stamp < at}
            fails = holds.update(root, f"{FLOOR_KEY}:{w}", lambda old: sorted(set(old if isinstance(old, list) else [])
                                                                               | ended))
            if len(fails) >= REPAIR_FAILS:
                continue
            out.append((w, [p.stem for p in reds], src.get(newest.stem, "")))
            for p in reds:
                _FLOOR_CHECKS[p.stem] = sorted({c for c, _m in red[p.stem]})
        return out
    except Exception:  # noqa: BLE001
        return []


def floor_text(root: Path, rows: list) -> str:
    """The hold text for floor_open's rows."""
    import worklist
    fan = worklist.SCRIPTS / "fanout.py"
    what = "; ".join(f"workflow {_wf_name(w)} has no GREEN task ({len(ids)} VALIDITY RED: {', '.join(ids)}; "
                     f"newest check {log})" for w, ids, log in rows)
    files = "; ".join(f"clone/tasks/{t}.json {REPAIR_ASK} ({', '.join(_FLOOR_CHECKS.get(t) or ['VALIDITY'])} RED)"
                      for _w, ids, _l in rows for t in ids)
    return (f"bench-clone: {what}. {files}. A workflow with no working task ships no task an agent can finish for "
            "it, and moving its RED tasks out would drop the workflow from the task set, so at the close-out they "
            "stay, listed in STATUS.md as RED. Repair first: run `python3 " + str(fan) + f" {root} --repair` now and spawn each "
            "unit it prints in the background (run_in_background), then keep working on what no unit owns; their "
            "notifications resume you. Do not repair these goldens yourself. This hold lifts once a repair unit is "
            f"claimed for the workflow, after {REPAIR_FAILS} repair claims for it have ended with it still RED, or at "
            "the finish clock; the room's end is not a time to wait for.")


def floor_stop(root: Path, data: dict) -> str:
    """The stop hold for floor_open, FLOOR_STOP_CAP times per workflow's newest RED check and session segment; ''.
    Never while a unit runs (builders_running): --repair skips the files a live unit owns, so the lead could do
    nothing with the hold, and the unit's notification resumes it. stop_nudge asks it only before the reserved block."""
    if builders_running(root, data):
        return ""
    rows = floor_open(root, (data or {}).get("transcript_path") or "")
    if not rows:
        return ""
    key = f"floor_stop:{holds.segment(root)}:" + ",".join(f"{w}@{log}" for w, _i, log in rows)
    if holds.count(root, key) >= FLOOR_STOP_CAP:
        return ""
    holds.bump(root, key)
    return floor_text(root, rows)


REACH_RUN = re.compile(r"reach\.py")   # a running reach walk (it resets the server a task check replays on)

# c9: the repair ask for a workflow with no GREEN task lives before the close-out only: floor_open / floor_stop hold
# stops and DONE writes while early_room lasts, bounded per workflow by the ended repair claims it records (FLOOR_KEY, a
# set of claims that a task-check rerun never resets). At and after the close-out (reserved block, closeout_given, a
# written DONE) _park never holds DONE: a RED task with a GREEN sibling moves out, and one with none stays shipped,
# listed in STATUS.md as RED (moving it out gains no valid task and drops its workflow from the task set).
REPAIR_ASK = "fails its own task check and is the only cover of its recorded workflow"
_FLOOR_CHECKS: dict = {}   # {task: [own RED check ids]} from the last floor_open, for floor_text (ids only, no values)


def _park(root: Path, when: str) -> tuple[str, int]:
    """(notice, tasks moved). See park_red_tasks. A task moves only for its own VALIDITY RED: never for an
    environment check or a RED every task shares (one app fault: fix it once), and never so that a recorded workflow
    is left without a GREEN task; a workflow with no GREEN task keeps its tasks and STATUS.md says so."""
    tdir = root / "clone" / "tasks"
    tasks = sorted(tdir.glob("*.json"))
    if not tasks:
        return "", 0
    red, stale, src, green = _verdicts(root, tasks)
    shared = _shared(red, len(tasks))
    one = {(c, m) for c, m in shared}
    own = {t: [(c, m) for c, m in rows if c not in ENV_CHECKS and (c, m.replace(t, "<task>")) not in one]
           for t, rows in red.items()}
    wf = {p.stem: _workflow(p) for p in tasks}
    greens = {}
    for t in green:
        greens.setdefault(wf.get(t, ""), []).append(t)
    movable = [p for p in tasks if own.get(p.stem) and greens.get(wf[p.stem])]
    due, off = (movable, []) if PARK_VALIDITY else ([], [p.stem for p in movable])
    floor = sorted({wf[p.stem] for p in tasks if own.get(p.stem) and not greens.get(wf[p.stem])})
    notes = []
    status = root / "STATUS.md"
    try:
        old = status.read_text(errors="replace")
    except OSError:
        old = ""
    lines = []
    if shared:
        mark = f"one app fault kept ({', '.join(sorted({src[t] for ids in shared.values() for t in ids}))})"
        if mark not in old:
            lines += [f"\n## UNVERIFIED: {mark}",
                      "A fault the app shares across tasks is fixed once in the app; no task moved out for it:"]
            for (c, m), ids in sorted(shared.items()):
                msg = m or next(mm for cc, mm in red[ids[0]] if cc == c)
                lines.append(f"- {c} RED on {len(ids)} task(s) ({', '.join(ids)}): {msg[:200]}")
            notes.append(shared_text(root) or "one app fault reds several tasks: fix it once")
    if off:
        mark = f"tasks kept RED, parking off ({', '.join(sorted({src[t] for t in off}))})"
        if mark not in old:
            lines += [f"\n## RED tasks kept: {mark}", "Each fails a validity check of its own; it stays shipped and is "
                      "not a working task:"] + [f"- {t}: {_reason(own[t])}" for t in off]
            notes.append(f"{len(off)} task(s) fail a validity check of their own ({', '.join(off)}); they stay, listed "
                         "in STATUS.md as RED")
    if floor:
        mark = f"workflow(s) with no GREEN task: {', '.join(_wf_name(w) for w in floor)}"
        if mark not in old:
            kept = [p.stem for p in tasks if own.get(p.stem) and wf[p.stem] in floor]
            lines += [f"\n## RED tasks kept: {mark}",
                      "Each fails a validity check (it cannot be scored as written); moving them out would leave "
                      "the workflow with no task, so they stay and are not working tasks:"] + [
                          f"- {t}: {_reason(red[t])}" for t in kept]
            notes.append(f"{mark}: its RED tasks stay, listed in STATUS.md as RED")
    if due and holds.check_running(root, REACH_RUN):
        # a reach walk resets the server the task check replays on, so a RED it may overlap says little about the
        # task: keep the tasks, listed as unverified (no new check is asked for: the margin is for the commit and DONE)
        kept = [p.stem for p in due]
        mark = "RED while a reach walk ran on their server, kept"
        if mark not in old:
            lines += [f"\n## UNVERIFIED: tasks {mark}", "Their last task check may have replayed while a reach walk "
                      "reset the server, so it is not taken as their verdict:"] + [f"- {t}: {_reason(own[t])}" for t in kept]
        notes.append(f"{len(kept)} task(s) RED while a reach walk ran on their server ({', '.join(kept)}): kept, "
                     "listed under UNVERIFIED in STATUS.md")
        due = []
    moved = []
    if due:
        drafts = root / "clone" / "private" / "drafts"   # where task drafts live (draft_tasks.py), never committed
        drafts.mkdir(parents=True, exist_ok=True)
        for p in due:
            dest, k = drafts / f"{p.stem}.red.json", 1
            while dest.exists():   # never over a parked copy
                k += 1
                dest = drafts / f"{p.stem}.red{k}.json"
            p.rename(dest)
            moved.append(p.stem)
        logs = ", ".join(sorted({src[t] for t in moved}))
        lines += [f"\n## Moved out at {when} ({logs})",
                  "A task that fails a validity check (its golden path does not replay, its evals already hold at reset, "
                  "or its reset is not exact) cannot be scored as a working task, so it is not shipped; each is in "
                  "clone/private/drafts as <id>.red.json (move it back once its own task check passes it):"] + [
                      f"- {t}: {_reason(own[t])}" for t in moved]
        notes.append(f"{len(moved)} task(s) fail a validity check of their own in their latest task check "
                     f"({', '.join(moved)}); they moved to clone/private/drafts, not shipped, and STATUS.md says why "
                     "under \"Moved out\"; commit the removal (git add -A clone/tasks)")
    if lines:
        status.write_text(old.rstrip("\n") + "\n" + "\n".join(lines) + "\n")
    if not notes:
        if stale:
            return (f"bench-clone: {len(stale)} task(s) were VALIDITY RED in their last task check, but that check no "
                    f"longer holds ({'; '.join(f'{t}: {w}' for t, (_, w) in sorted(stale.items()))}), so none was "
                    "moved out; list each under UNVERIFIED in STATUS.md with that reason (past the room's end the "
                    "margin is for the commit and DONE, not a new check).", 0)
        return "", 0
    return f"bench-clone: at {when}: " + "; ".join(notes) + ". Commit, then write State: DONE.", len(moved)


def _park_moved(root: Path, when: str = "the room's end") -> int:
    """Tasks _park moved now (0 on any error): the DONE write that meets a move is held once, to commit it."""
    try:
        return _park(root, when)[1]
    except Exception:  # noqa: BLE001
        return 0


PARKED_DONE = ("tasks that fail a validity check in their own latest task check were just moved out of the shipped "
               "set (or, when none would be left, listed as RED), with why in STATUS.md: commit that (git add -A "
               "clone), then write State: DONE again")


def _park_hold(root: Path, when: str = "the finish") -> str:
    """Every route by which a DONE goes through (a lifted or counted hold, the room's end, the last resume, the
    close-out) moves the VALIDITY-RED tasks out first; PARKED_DONE once when it moved any, else ''. Only a fresh
    VALIDITY RED in a task's own newest check moves it (_verdicts), so a GREEN, BAR-only or stale task stays."""
    return PARKED_DONE if _park_moved(root, when) else ""


def park_red_tasks(root: Path, when: str = "the room's end") -> str:
    """A task whose reference solution does not replay is not a working task, and a benchmark never
    ships one as if it were. Each task the newest full task check reports V2 RED moves from clone/tasks to
    clone/private/drafts (<id>.red.json, never over an earlier copy), with its reason under "Moved out" in STATUS.md,
    only when that check tested exactly HEAD as it stands (its build line, git) and started after every task file's
    last change; otherwise nothing moves and the notice names them (never a new check: past the room's
    end the margin is for the commit and DONE). When moving would leave no task,
    nothing moves and STATUS.md lists them as RED: a set with no task has nothing to run at all. Returns a notice for
    the lead, '' when there is nothing to say. Fails soft."""
    try:
        return _park(root, when)[0]
    except Exception:  # noqa: BLE001
        return ""


def tasks_text(root: Path, transcript: str = "") -> str:
    """The task-check
    item while the last full check_tasks on HEAD is RED, stale or missing, for at most TASKS_CAP DONE refusals over
    the build (TASKS_LATE_CAP once past the finish clock); ''."""
    import time
    import worklist
    info = worklist.task_check_info(root)
    # Without this a DONE could go through on the late refusal with every task check RED and much of the run unused.
    # While the run has room (room_left: short of its last ROOM_END_USD and ROOM_END_MIN, not its last resume; the
    # close-out too, the time it is for) DONE waits for a GREEN full check on HEAD, refused every time, never counted;
    # past that DONE goes through at once. It cannot trap: the room ends at a margin before the caps the
    # launcher enforces (spend and wall), and on the last resume.
    room, ended = room_state(root)
    if ended and (moved := _park_hold(root, "the room's end")):
        # the moved files are not committed yet; one refusal, which the next DONE never meets again
        return "the room has just ended: " + moved
    # the room held DONE through the close-out to its margin; now DONE goes through at once
    cap = 0 if ended else TASKS_LATE_CAP if holds.past_finish(root, transcript) else TASKS_CAP
    if room and (info or workflows_without_tasks(root)):
        holds.update(root, "room_quoted", lambda _: 1)   # room_end_notice says when it ends
    if room:
        # no task-count condition: a task moved out because it cannot be fixed (as advised) would make
        # it unmeetable until the room ends; the worklist names a workflow with no working task
        key = f"room_running:{_git(root, 'rev-parse', '--short', 'HEAD') or 'nohead'}"
        task_running = bool(info) and holds.check_running(root, holds.TASK_CHECK_CMD)   # not a reach
        if task_running and holds.count(root, key) < RUNNING_STOPS:
            # a check's log lands only when it ends, so the hold cannot read a running one; repeating "run the
            # check" draws duplicate checks or a fast stop loop. Say so, RUNNING_STOPS times per HEAD, then the room
            # text (never the counted hold, which a long-lived process would spend). Never "end your turn": the
            # Stop hook holds that stop, and past the
            # finish clock lets it end the session, killing the check whose notification was promised.
            holds.bump(root, key)
            return (f"a task check is running now for this clone; DONE waits for its result while the run has "
                    f"room ({room}). Start no second check. Keep working while it runs: fix the RED lines of the "
                    "last finished check, or the next item; its notification arrives while you work, and then fix "
                    "what it reports")
        if info:
            again = ("the running check reports by itself; start no second one" if task_running else
                     "run the check again in the background")
            first = "; ".join(x for x in (shortfall_text(root), shared_text(root)) if x)
            return ((f"First: {first}. " if first else "") + f"{info}. The run still has room ({room}): this time is for the tasks, which an agent "
                    "must be able to finish exactly as written. Fix each RED line of the last check (or spawn a task-builder for the missing task, a whole recorded "
                    "workflow end to end), commit, restart the server on HEAD and " + again + "; "
                    "never move a task whose golden replays out of clone/tasks (a VALIDITY RED parks a task at the close-out "
                    "by itself). This hold lifts when the check is "
                    f"GREEN on HEAD, or at the room's end ({room_end(room) or 'the hooks say when'}); listing a task "
                    "under UNVERIFIED does not lift it while the room lasts. The room's end is not a time to wait "
                    "for: until then each minute is for the fix (spawn `fanout.py --repair`, never a sleep or a "
                    "wakeup).")
        elif workflows_without_tasks(root) and not holds.past_finish(root, transcript):
            # past the finish clock a build whose tasks were all moved out closes out; before it, a build with no
            # task file would otherwise have no check and no hold
            return (f"no task file is in clone/tasks while {workflows_without_tasks(root)} recorded workflow(s) have "
                    f"none, and the run still has room ({room}): plan each workflow's task and spawn its task-builder (the whole "
                    "recorded flow, end to end), then check it; DONE waits for that while the room lasts")
    if not info:
        return _park_hold(root)   # DONE goes through here, so a VALIDITY-RED task moves out first
    now = time.time()

    def step(old):
        old = old if isinstance(old, dict) else {}
        at, n = old.get("at"), int(old.get("n") or 0)
        if old.get("pass"):   # a lifted hold stays lifted inside the 30 s window
            return old
        if isinstance(at, (int, float)) and 0 <= now - at < TASKS_GAP_S and n:  # the same message, first
            return {"at": at, "n": n}
        if n >= cap:
            return {**old, "pass": True}
        return {"at": now, "n": n + 1}
    st = holds.update(root, "tasksdone", step)
    if st.get("pass"):
        # at the last resume (max_resumes 0) the room never exists and never ends, so this counted
        # hold is the one that lets DONE through: the VALIDITY-RED tasks move out first, once
        return _park_hold(root)
    info = info.replace(", or list each under UNVERIFIED", "")  # listing a task never lifts this hold
    return (f"{info}. A task the check reds cannot tell a right run from a wrong one: fix each "
            "RED line (every value a task types or picks shown in its goal or on a screen before the step; write the task as a whole recorded workflow, end to end"
            "), commit, restart the server on HEAD and run the check again. This is refusal "
            f"{st['n']} of {cap}")


SEED_CAP = 2  # DONE refusals while HEAD's seed check lists open items (then DONE goes through)
SEED_LATE_CAP = 0  # past the close-out no seed refusal; the close-out must fit the cap


def seed_text(root: Path, transcript: str = "") -> str:
    """A list row that opens a record with every section empty is a screen the recording never shows. The seed item while
    HEAD's seed evidence lists open items, for at most SEED_CAP DONE refusals over the build (SEED_LATE_CAP past the
    finish clock); ''."""
    import time
    import scoreboard
    gap = scoreboard.seed_gap(root, _git(root, "rev-parse", "HEAD") or "nohead")
    if not gap.get("n"):
        return ""
    cap = SEED_LATE_CAP if holds.past_finish(root, transcript) else SEED_CAP
    if cap <= 0:   # past the finish line no seed refusal, not even a repeat of one made before it
        return ""
    now = time.time()

    def step(old):
        old = old if isinstance(old, dict) else {}
        at, n = old.get("at"), int(old.get("n") or 0)
        if old.get("pass"):   # a lifted hold stays lifted inside the 30 s window
            return old
        if isinstance(at, (int, float)) and 0 <= now - at < TASKS_GAP_S and n:
            return {"at": at, "n": n}
        if n >= cap:
            return {**old, "pass": True}
        return {"at": now, "n": n + 1}
    st = holds.update(root, "seeddone", step)
    if st.get("pass"):
        return ""
    ev = scoreboard._json(root / "clone" / "evidence" / gap["file"]) or {}
    pools = [x for x in ev.get("open") or [] if isinstance(x, dict) and x.get("invented_dates")]
    if pools and len(pools) == gap["n"]:   # only invented-date pools are open
        return (f"the seed check on HEAD lists {gap['n']} birth/death-date field(s) holding too many invented dates "
                f"(clone/evidence/{gap['file']}): give filler rows a pool of at most 2 dates per field, each unlike every "
                "task record's date, and keep recorded people's surrogate dates; each fresh invented date is another "
                "chance to equal a real person's. Commit and run `quick_check.py . --fast`. "
                f"This is refusal {st['n']} of {cap}")
    if pools:
        gap = {**gap, "n": gap["n"] - len(pools)}
    return (f"the seed check on HEAD lists {gap['n']} item(s) open (clone/evidence/{gap['file']}): list rows that open "
            "records with empty sections the recording shows filled. Fill every row's record from the recorded ones "
            "with one function (the same kinds of rows, labels and statuses; names, ids and dates from the surrogate "
            "map), commit, restart the server on HEAD and run `quick_check.py . --fast` (its seed step takes seconds). An agent looking "
            f"for a record opens the first rows of a list."
            + (f" Also {len(pools)} birth/death-date field(s) hold too many invented dates: a pool of at most 2 per "
               "field." if pools else "")
            + f" This is refusal {st['n']} of {cap}")


# The goal is every screen complete and faithful to the recording, and a session re-prompted toward that goal keeps
# improving where one left alone writes DONE early with most of its spend unused. So DONE waits while ANY scoreboard
# gap is open, up to the close-out
# (holds.finish_point: the reserve before the cap or the last resume) that ends every build; WORK_CAP bounds it so a gap the agent cannot close never traps
WORK_CAP = 25


def _capped(root: Path, key: str, cap: int) -> int:
    """Count one refusal under `key` (one per TASKS_GAP_S: parallel stops count once); 0 once `cap` were given."""
    import time
    now = time.time()

    def step(old):
        old = old if isinstance(old, dict) else {}
        at, n = old.get("at"), int(old.get("n") or 0)
        if old.get("pass"):
            return old
        if isinstance(at, (int, float)) and 0 <= now - at < TASKS_GAP_S and n:
            return {"at": at, "n": n}
        if n >= cap:
            return {**old, "pass": True}
        return {"at": now, "n": n + 1}
    st = holds.update(root, key, step)
    return 0 if st.get("pass") else int(st["n"])


def unread_frames(root: Path) -> tuple[int, int]:
    """(recorded screen frames nobody has Read, all of them): the main thread's and every subagent's Reads count
    (post_tool logs both). Every unique frame is looked at at some point."""
    import look_guard
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "clone-from-videos" / "scripts"))
    import fanout
    frames = {f for fs in fanout.frames_of(root).values() for f in fs}
    return len(frames - look_guard.looked(root)), len(frames)


def parallel_gaps(root: Path) -> list[str]:
    """DONE also waits while a builder unit still runs, while recorded frames are unread, and in a solo build
    that never fanned out its screens."""
    import opening
    out = []
    if claims := opening.live_claims(root):
        out.append(f"{len(claims)} builder unit(s) still running ({', '.join(sorted(claims))}): keep building what "
                   "no unit owns, apply each report as it arrives")
    try:
        left, total = unread_frames(root)
    except Exception:  # noqa: BLE001
        left, total = 0, 0
    if left:
        out.append(f"{left} of {total} recorded screen frames were never Read (fanout.py's briefs list every frame "
                   "per unit; a fix unit or you reads the rest and fixes what they show)")
    if opening._solo(root) and not opening.fanned_out(root):
        out.append(f"the screens were never fanned out to builders (python3 {opening.FANOUT_SCRIPT} <project>; the "
                   "fan-out counts once a builder has committed)")
    # the tasks get one background verifier (fanout.py --tasks) before DONE, so what check_tasks flags is acted on
    try:
        tasks = [p for d in ("tasks", "clone/tasks") for p in (root / d).glob("*.json")]
        rep = root / "clone" / "notes" / "reports" / "verify-tasks.md"
        if opening._solo(root) and tasks and not rep.is_file():   # once: a rerun per task edit would loop
            out.append(f"the tasks were never checked by the verifier agent (python3 "
                       f"{opening.FANOUT_SCRIPT} <project> --tasks, then spawn what it prints in the background)")
    except OSError:
        pass
    return out


def work_text(root: Path, transcript: str = "") -> str:
    """While the fidelity review has not run,
    critic items are open or a workflow screen is unbuilt or unreached, and the run is not near its limit, DONE waits
    (WORK_CAP refusals over the build, then it goes through: never a trap); ''."""
    if holds.past_finish(root, transcript):
        return ""
    import scoreboard
    _, d = _board(root)
    if not d:
        return ""
    g, cr, why = scoreboard.gaps(d), d.get("critics") or {}, []
    if d.get("review_open"):
        why.append("the fidelity review has not run")
    if cr.get("open"):
        why.append(f"{cr['open']} critic item(s) are open")
    ran = holds.agents_run(root)
    if not ran.get("phi-reviewer"):
        why.append("no privacy reviewer has read the shipped tree (`fanout.py . --phi-review` prints its brief and "
                   "spawn line: one bench-clone:phi-reviewer, run_in_background: true)")

    # a screen with code and no reach walk of this commit is unknown, not reached (a walk that never finished
    # would otherwise read as 0 unreached)
    if not d.get("walk_on_head") and (n := len(g.get("unwalked") or [])):
        why.append(f"{n} screen(s) have code but no reach walk of this commit (python3 reach.py <project>; a walk "
                   "that exits on an error does not count)")
    for kind, say in (("unreached", "listed screen(s) are unbuilt or unreached"),
                      ("unreviewed", "screen(s) were never compared with their recording"),
                      ("struct", "screen(s) still differ from their recording (open diff items)"),
                      ("seed", "seed gap(s): records the first rows open are not filled like the recording's"),
                      ("workflow", "recorded workflow(s) lack a working task")):
        rows = g.get(kind) or []
        if kind == "unreviewed":   # a type the critics reviewed needs no second per-screen review (scoreboard Next)
            rows = [r for r in rows if r.get("type") not in set(cr.get("types") or ())]
        if n := len(rows):
            why.append(f"{n} {say}")
    why += parallel_gaps(root)
    if not why:
        return ""
    n = _capped(root, "workdone", WORK_CAP)
    if not n:
        return ""
    _note_next(root, d)
    return ("DONE WAITS: " + holds.GOAL + " Open: "
            + "; ".join(why) + ". The run is not near its spend or time limit, and these minutes are what the plugin "
            "is for: keep building with the scoreboard's Next (" + scoreboard.next_line(d) + "), commit, and go on to "
            "the next gap. Never stop or wait on a background check or agent; work while it runs. "
            f"(refusal {n} of {WORK_CAP}; the close-out near the limit ends the build)")


def privacy_text(root: Path) -> str:
    """The privacy item while HEAD's privacy gate log (clone/evidence/privacy-<short HEAD>.log, which privacy_gate.sh
    writes and gates.py runs) is RED or missing; ''. Names the RED checks and the fix, never a value."""
    head = _git(root, "rev-parse", "HEAD")
    if not head:
        return ""
    logs = [p for p in (root / "clone" / "evidence").glob("privacy-*.log")
            if len(p.stem) >= 15 and head.startswith(p.stem.removeprefix("privacy-"))]
    if not logs:
        return ("no privacy gate result on this commit: run gates.py <project> (it runs privacy_gate.sh) and fix "
                "what it names")
    log = max(logs, key=lambda p: p.stat().st_mtime)
    text = log.read_text(errors="replace")
    res = re.findall(r"(?m)^RESULT: (GREEN|RED)\b", text)
    if res and res[-1] == "GREEN":
        return ""
    if not res:   # cut off before it finished (a Bash timeout killed it): not run, not a RED
        return ("the privacy gate has not finished on this commit (clone/evidence/" + log.name + " has no RESULT line: "
                "the run was cut off, e.g. by a Bash timeout): run gates.py <project> again in the background (Bash "
                "run_in_background) and keep working while it runs")
    red = [c for c in re.findall(r"(?m)^(\w+): RED$", text) if c != "gate"]
    return (f"the privacy gate is RED on this commit ({', '.join(red) or 'no result'}): fix what "
            f"clone/evidence/{log.name} names in the file that shows it (a task file too: its value becomes the "
            "surrogate the seed uses), commit, and run gates.py <project> again; never move a task out to clear it (the "
            "gate reads git history, so a removal does not clear it)")


BRAND_WORDS = ("brand", "vendor", "product")
PRIVACY_WORDS = ("privacy", "personal data", "privacy_gate")
LATE_DONE = (" (past the finish clock a DONE goes through when the line right after it says `Complete: no` and the "
             "DONE section, Open questions included, names this open item)")
LATE_REFUSE_CAP = 2   # late brand/privacy DONE refusals over the build: never a trap at the finish


def closeout_names(text: str, words: tuple[str, ...]) -> bool:
    """True when the newest State: DONE in the written text (a state-file line, or inside an echo, printf or script
    that writes one) is followed by `Complete: no` and its section, Open questions included, names the open item
    (any of words, as a word, any case)."""
    t = (text or "").replace("\\n", "\n")
    at = list(re.finditer(r"(?i)state\W*\s*done\b", t))
    if not at:
        return False
    tail = t[at[-1].end():]
    if not re.match(r"(?is)\W*(?:[^\n]{0,40}?\becho\b\W*|[^\n]{0,40}?\bprint\w*\W*)?complete\W*\s*no\b", tail):
        return False
    return any(re.search(r"(?<![A-Za-z0-9_])" + re.escape(w) + r"(?![A-Za-z0-9_])", tail, re.I) for w in words)


def edited_text(tool: str, ti: dict, cwd: str = "") -> str:
    """A file's text after a Write/Edit/MultiEdit (writes_done's reading): closeout_names reads a state file's, the
    pd_draft.json guard its own."""
    return _after(tool, ti, cwd)[1]


def tasks_emptied(root: Path) -> str | None:
    """Why clone/tasks may not end empty, or None: it holds no task file now, yet a commit removed task files. An empty
    task set is no benchmark (the c12 round lost a whole build's tasks to a lead that moved them out to clear a RED),
    and restoring them is one command, so this holds DONE, close-out included (past the finish clock, LATE_REFUSE_CAP
    refusals at most)."""
    tdir = root / "clone" / "tasks"
    try:
        if any(tdir.glob("*.json")):
            return None
        git = ["git", "-C", str(root)]
        head = subprocess.run(git + ["ls-tree", "-r", "--name-only", "HEAD", "--", "clone/tasks/"],
                              capture_output=True, text=True, timeout=10).stdout.split()
        if any(f.endswith(".json") for f in head):   # moved or removed (staged or not), not yet committed
            return ("clone/tasks holds no task, but HEAD has task files: restore them (`git checkout HEAD -- clone/tasks`) "
                    "and fix what reds each one in place. A task is never removed to clear a privacy or any other RED "
                    "(fix the data it shows), and the set never ends empty")
        out = subprocess.run(git + ["log", "--diff-filter=D", "--format=%h", "-1", "--", "clone/tasks/*.json"],
                             capture_output=True, text=True, timeout=10).stdout.split()
    except Exception:  # noqa: BLE001
        return None
    if not out:
        return None
    return (f"clone/tasks holds no task, but commit {out[0]} removed task files: restore them "
            f"(`git checkout {out[0]}^ -- clone/tasks`) and fix what reds each one in place. A task is never removed to "
            "clear a privacy or any other RED (fix the data it shows), and the set never ends empty")


def done_refusal(root: Path, transcript: str = "", text: str = "") -> str | None:
    """Why a State: DONE line may not be written yet, or None: only while a shipped file holds a drafted vendor or
    product term (BRANDDONE_CAP), while HEAD's privacy gate log is RED or missing (no cap before the finish clock; past
    it a DONE whose section says Complete: no and names the item goes through, and LATE_REFUSE_CAP refusals at most), while the task check is RED, stale or missing
    (TASKS_CAP), or while HEAD's seed check lists open items (SEED_CAP). Solo builds only (an interactive user says when it is done). Open screens or a stall never
    refuse it (the stop shows the scoreboard instead)."""
    try:
        import stop_nudge
        if off() or not stop_nudge.solo(root):
            return None
        late = bool(holds.past_finish(root, transcript)) or closeout_given(root)
        # one command restores them, so close-out included; past the finish clock the same late cap as brand/privacy
        if (empty := tasks_emptied(root)) and not (late and holds.count(root, "latedone") >= LATE_REFUSE_CAP):
            holds.bump(root, "latedone") if late else None
            return _said(root, empty, f"writes State: DONE while {empty}.")
        # no cap before the finish clock: a shipped brand or a RED/unrun privacy gate never reaches DONE; past it a DONE
        # that says Complete: no and names the open item goes through (the run is ending: no state line is worse)
        if not (late and holds.count(root, "latedone") >= LATE_REFUSE_CAP):
            if (brand := brand_text(root, "branddone")) and not (late and closeout_names(text, BRAND_WORDS)):
                holds.bump(root, "latedone") if late else None
                return _said(root, brand, f"writes State: DONE while {brand}{LATE_DONE if late else ''}. "
                                          f"{holds.goal(root, transcript)}")
            if (priv := privacy_text(root)) and not (late and closeout_names(text, PRIVACY_WORDS)):
                holds.bump(root, "latedone") if late else None
                return _said(root, priv, f"writes State: DONE while {priv}{LATE_DONE if late else ''}.")
        if closeout_given(root):   # the session is ending; a DONE with Complete: no beats no state line
            # a VALIDITY RED found after the close-out moved its tasks still moves out first, once
            moved = _park_hold(root)
            return f"writes State: DONE while {moved}." if moved else None
        if rows := floor_open(root, transcript):   # a workflow with no GREEN task and no repair claimed for it
            floor = floor_text(root, rows).removeprefix("bench-clone: ")
            return _said(root, floor, f"writes State: DONE while {floor} {holds.goal(root, transcript)}")
        if tasks := tasks_text(root, transcript):  # TASKS_CAP lifts it (TASKS_LATE_CAP past the clock)
            return _said(root, tasks, f"writes State: DONE while {tasks}. {holds.goal(root, transcript)}")
        if seed := seed_text(root, transcript):  # SEED_CAP lifts it (SEED_LATE_CAP past the clock)
            return _said(root, seed, f"writes State: DONE while {seed}. {holds.goal(root, transcript)}")
        if work := work_text(root, transcript):  # WORK_CAP lifts it; never past the close-out (GOAL inside)
            return _said(root, work, f"writes State: DONE while {work}.")
        return None
    except Exception:  # noqa: BLE001
        return None


# A build refused DONE 9 times in 6 minutes drew 19 Stop-hook replies in 3, each with the full GOAL text, while the items
# stayed the same. So each refusal is recorded (REFUSED); a refusal with the same open items as the one before is a
# repeat: the full GOAL comes at most once per GOAL_EVERY_S, and the Stop hook answers a repeat on the same HEAD with
# one line (repeat_line) instead of its full text.
REFUSED = "done_refused"   # holds.json: {"head", "items", "repeat", "line", "board"} of the DONE guard's last refusal
GOAL_EVERY_S = 900
REPEAT_HEAD = "DONE still waits on the same"


def room_end(room: str) -> str:
    """When the room ends, from room_state's text: 'minute M (or near $X spent, if the spend gets there first)'."""
    m = re.search(r"lifts near (\$[\d.]+).*? or at minute (\d+)", room or "")
    return f"minute {m.group(2)} (or near {m.group(1)} spent, if the spend gets there first)" if m else ""


def _items(body: str) -> list[str]:
    """The open items a refusal names: work_text's `Open:` list, else the refusal's first clause."""
    m = re.search(r"Open: (.*?)\. The run", body)
    if m:
        return [x.strip() for x in m.group(1).split("; ") if x.strip()]
    return [re.split(r"[:;.] ", body, maxsplit=1)[0][:200]]


def goal_due(root: Path) -> bool:
    import time
    try:
        return time.time() - float(holds.get(root, "goal_at") or 0) >= GOAL_EVERY_S
    except (TypeError, ValueError):
        return True


def goal_said(root: Path) -> None:
    import time
    holds.update(root, "goal_at", lambda _: time.time())


def _board_print(root: Path) -> str:
    """A hash of the whole scoreboard as it stands (volatile parts masked as holds.board_text does; the Next line,
    which rotates on stops, left out): any changed row, count or check result changes it; '' on any error."""
    import hashlib
    try:
        import scoreboard
        text = "\n".join(ln for ln in scoreboard.render(scoreboard.collect(root)).splitlines()
                         if not ln.startswith("Next:"))
        return hashlib.sha1(",".join(holds._board_lines(text)).encode()).hexdigest()[:16]
    except Exception:  # noqa: BLE001
        return ""


def _said(root: Path, body: str, text: str) -> str:
    """Records the refusal (REFUSED) and returns its text, without the GOAL paragraph on a repeat inside
    GOAL_EVERY_S of the last full GOAL."""
    import time
    items, now = _items(body), time.time()
    prev = holds.get(root, REFUSED)
    prev = prev if isinstance(prev, dict) else {}
    same = prev.get("items") == items
    # two writes of one message (STATUS.md and NOW.md, TASKS_GAP_S) are one refusal: the second says the same
    one_msg = same and isinstance(prev.get("at"), (int, float)) and 0 <= now - prev["at"] < TASKS_GAP_S
    repeat = bool(prev.get("repeat")) if one_msg else same
    m = re.search(r"\((\d+) problem", items[0]) if len(items) == 1 else None
    n = int(m.group(1)) if m else len(items)
    room, _ = room_state(root)
    cap = re.search(r"refusal \d+ of (\d+)", body)
    until = (f"the room's end at {room_end(room)}" if room_end(room) else f"refusal {cap.group(1)}" if cap
             else "it is fixed")
    line = f"{REPEAT_HEAD} {n} item(s) until {until}: work on {items[0]}"
    board = _board_print(root)   # outside the update: the scoreboard takes the holds lock itself
    holds.update(root, REFUSED, lambda _: {"head": _git(root, "rev-parse", "HEAD"), "items": items, "repeat": repeat,
                                           "line": line, "at": prev["at"] if one_msg else now,
                                           "board": board})
    if repeat and not one_msg and not goal_due(root):
        for g in (holds.GOAL, holds.GOAL_FINISH, holds.GOAL_DONE):
            text = text.replace(" " + g, "").replace(g + " ", "").replace(g, "")
    if holds.GOAL_CORE in text:
        goal_said(root)
    return text


def repeat_line(root: Path) -> str:
    """The one-line Stop-hook reply while the DONE guard's last refusal repeated the one before it on this HEAD and
    the scoreboard is unchanged since it (a check that landed since may have changed the open items it names), ''."""
    rec = holds.get(root, REFUSED)
    if not (isinstance(rec, dict) and rec.get("repeat") and rec.get("line") and rec.get("board")):
        return ""
    if rec.get("head") != _git(root, "rev-parse", "HEAD") or rec["board"] != _board_print(root):
        return ""
    return str(rec["line"])


def writes_done(tool: str, ti: dict, cwd: str = "") -> bool:
    """A Write/Edit/MultiEdit after which STATUS.md or NOW.md (any case) holds more State: DONE lines
    (holds.NEAR_DONE_RE) than before: the edit is applied to the file as it is, so `BUILDING` -> `DONE` on a
    `State: BUILDING` line counts; a file or old_string not found is judged by the new text alone."""
    if Path(str(ti.get("file_path") or "")).name.lower() not in STATE_NAMES:
        return False
    before, after = _after(tool, ti, cwd)
    return any(len(rx.findall(after)) > len(rx.findall(before)) for rx in (holds.NEAR_DONE_RE, holds.DONE_RE))


def _after(tool: str, ti: dict, cwd: str = "") -> tuple[str, str]:
    """(the file's text before, after) a Write/Edit/MultiEdit: the edit applied to the file as it is; an old_string
    not found appends the new text."""
    fp = str(ti.get("file_path") or "")
    path = Path(fp) if Path(fp).is_absolute() or not cwd else Path(cwd) / fp
    try:
        before = path.read_text(errors="replace")
    except OSError:
        before = ""
    if tool == "Write":
        return before, str(ti.get("content") or "")
    after = before
    for e in (ti.get("edits") if tool == "MultiEdit" else [ti]) or []:
        if not isinstance(e, dict):
            continue
        old, new = str(e.get("old_string") or ""), str(e.get("new_string") or "")
        if old and old in after:
            after = after.replace(old, new) if e.get("replace_all") else after.replace(old, new, 1)
        else:
            after += "\n" + new
    return before, after


def bash_writes_done(cmd: str) -> bool:
    """A shell command that may write a State: DONE line: it has one, or edits in place with a DONE in it
    (`sed -i s/BUILDING/DONE/`). Paired with a state-file target in look_guard.bash_refusal; _undo_done is the
    backstop for every other route (cp, mv, git)."""
    return bool(re.search(r"(?i)state\W*\s*done", cmd)
                or (look_guard.INPLACE.search(cmd) and re.search(r"(?i)\bdone\b", cmd)))
