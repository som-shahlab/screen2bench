#!/usr/bin/env python3
"""Stop hook for bench-clone projects. It informs; it holds almost nothing (holds.py has the why).

A solo build (clone/config.json build_mode solo), main thread only (no agent_id), in this order:
  near-DONE  a state line that starts State: DONE but goes on after it: named once per line;
  brand      a shipped file holds a drafted vendor or product term (build_hold.brand_stop; a hard privacy hold);
  orgword    a seed or data file holds a one-word organisation a recording shows (build_hold.orgword_stop; 2 stops,
             never past the finish clock, never at DONE);
  DONE       a State: DONE line is written: the first that leaves objective gaps open gets one re-prompt with them
             (build_hold.done_stop), then every stop goes through;
  scoreboard while objective gaps remain, the scoreboard and its Next line (build_hold.gap_stop), the first time and
             after each commit or resume; on the same commit the stop goes through;
  reminder   with no objective gap open and State not PAUSED, the one informational work-list reminder;
  continue   every other stop with no State: DONE line (PAUSED included, a check running included): the Next
             item and the default-decision rule, held CONT_CAP times per commit and segment (build_hold.continue_stop;
             a session that ends with no background work idles); while builders run, held once per running-agent
             set instead (build_hold.builder_hold); early in a capped run an exhausted count names another item;
  close-out  the stop all of the above let through with no State: DONE line gets the close-out once per
             session segment (commit, State: DONE, Complete: no with what is open; build_hold.closeout_stop), so a run
             never ends without its state line; the next stop goes through.
No wrap-up, no hold on unbuilt types, tasks or a stall (a stated budget is information only).
Claude Code's own CLAUDE_CODE_STOP_HOOK_BLOCK_CAP bounds a chain of blocks; the reminder needs a change to come back.
Any other clone (interactive, with NOW.md): a soft once-per-stop reminder when NOW.md says the build is active and its
`## Next` section has open `- [ ]` items that are not waiting on a background job ("waiting", "when it reports",
"once X commits", "still running", "in progress": the job's own notification wakes the session).
Otherwise, and on any error, the stop goes through.
"""
import json
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(SCRIPTS))

SHOW = 3
_EVENT = r"(reports?|commits?|finish(es)?|lands?|returns?|is (done|GREEN|RED))"
WAITING = re.compile(rf"\bwaiting\b|\b(when|once|after)( \S+){{1,3}} {_EVENT}\b|\b(still|is|are) running\b|\bin progress\b", re.I)


sys.path.insert(0, str(Path(__file__).resolve().parent))
import holds  # noqa: E402  (segments, DONE lines, counters)


def solo(root: Path) -> bool:
    try:
        return json.loads((root / "clone" / "config.json").read_text()).get("build_mode") == "solo"
    except (OSError, ValueError, AttributeError):
        return False


STOP_BLOCKS = "stop_block"  # holds.json stop_block:<segment>: blocks since the last pass-through or Bash/Read call
ROW_RESET_TOOLS = ("Bash", "Read")   # tool calls fire-tested to restart the CLI's row of blocks


IDLE_REPLY = "idle_reply"   # holds.json idle_reply:<segment>: held stops since the lead's last main-thread tool call


def tool_call(root: Path, tool: str) -> None:
    """A main-thread tool call the CLI counts as progress (ROW_RESET_TOOLS) restarts this count, as it restarts the
    CLI's row (solo_stop has the test). Any main-thread tool call also restarts IDLE_REPLY (idle_wait)."""
    holds.update(root, f"{IDLE_REPLY}:{holds.segment(root)}", lambda _: 0)
    if tool in ROW_RESET_TOOLS:
        holds.update(root, f"{STOP_BLOCKS}:{holds.segment(root)}", lambda _: 0)


def solo_stop(root: Path, data: dict) -> str:
    """The block reason for a solo build's stop, or ''. Claude Code lets a stop through
    once a Stop hook has blocked it CLAUDE_CODE_STOP_HOOK_BLOCK_CAP times in a row (build_hold.block_cap), and with no
    resume left that stop ends the run. Fire-tested on the CLI (headless, cap 4, 0.51): a stop that goes through and a
    Bash or Read call between two blocks each restart the CLI's row (12 blocks with a Bash call between each, 9 with a
    Read call, all held); blocks with no tool call between them are overridden at block cap+1. This count restarts on the
    same events (post_tool: Bash and Read on the main thread, the two tested; any other tool keeps counting), so it
    stays at or ahead of the CLI's row and the close-out comes at block CAP-1 or earlier, never after the CLI has taken
    over: given later it is overridden and the run ends with no State: DONE line. Counting every block since the last
    pass-through (0.50) gave the reserved close-out at minute 101 of a 120-minute run with a RED task and room left.
    At the reserved block the close-out is said again if it was said before and DONE is still missing; when it does
    not apply (a resume left, DONE written), the ordinary holds answer."""
    import build_hold
    key = f"{STOP_BLOCKS}:{holds.segment(root)}"
    reason = ""
    n, cap = holds.count(root, key), build_hold.block_cap()
    transcript = data.get("transcript_path") or ""
    if n >= cap - 2 and ((build_hold.agent_running(data) and not holds.past_finish(root, transcript))
                         or (build_hold.check_running(data) and build_hold.early_room(root, transcript))):
        # early in the run with a check or an agent running in the background, the stop goes through:
        # it ends only this turn (the task's notification resumes the session and the CLI's row starts again), where the
        # reserved close-out would end the run 20+ minutes early (one build closed out at minute 78 of 100); a running
        # unit (a --repair or --fix unit) lets it through until the finish clock: its notification resumes the session
        # (past it a hung unit would idle the run with no DONE, so the close-out comes)
        reason = ""
    elif n >= cap - 2:   # the close-out is block CAP-1, whether the CLI overrides at block CAP or after it
        # said again at every reserved block, never the rotate text after it ("this is build time"); the workflow
        # floor hold never answers here (only blocks 1 to CAP-2), so the reserved block is the close-out it always was
        reason = build_hold.closeout_stop(root, data, again=True, reserved=True) or _solo_stop(root, data, floor=False)
    else:
        reason = _solo_stop(root, data)
    if reason:
        # every stop text carries the one goal paragraph; a repeat-refusal line only once per build_hold.GOAL_EVERY_S
        # the one-line helpers hold carries none: the full text it stands in for comes back when something changes
        if (holds.GOAL_CORE not in reason and build_hold.HELPERS_SHORT not in reason
                and not reason.startswith(build_hold.CONT_SHORT)
                and (not reason.startswith(build_hold.REPEAT_HEAD) or build_hold.goal_due(root))):
            reason += "\n" + holds.goal(root, data.get("transcript_path") or "")
        if holds.GOAL_CORE in reason:
            build_hold.goal_said(root)
        holds.bump(root, key)
        holds.bump(root, f"{IDLE_REPLY}:{holds.segment(root)}")
    else:   # the stop goes through: the turn ends and the CLI's row starts again
        seg = holds.segment(root)
        for k in (key, f"cont_seg:{seg}", f"{IDLE_REPLY}:{seg}"):
            holds.update(root, k, lambda _: 0)
    return reason


def idle_wait(root: Path, data: dict, transcript: str) -> bool:
    """The lead answered the last held stop with no tool call while a helper still runs, before the finish clock: it
    is waiting on that helper, so this stop goes through. The helper's notification resumes the session (three builds: a
    notice followed 64 of 68 stops that went through). Re-holding made a 0-tool restart after 37-43% of held stops
    (O16), about 3-10% of a build's cost. The privacy, floor and DONE holds above keep priority; with no live helper the
    stop is still held (nothing would resume it)."""
    import build_hold
    return (holds.count(root, f"{IDLE_REPLY}:{holds.segment(root)}") >= 1 and build_hold.agent_running(data)
            and not holds.past_finish(root, transcript))


def _solo_stop(root: Path, data: dict, floor: bool = True) -> str:
    import worklist
    transcript = data.get("transcript_path") or ""
    # a DONE line with more text after DONE is not read as done (the run would spend its resumes on it); said once a line
    for f, n in holds.near_done(root):
        key = f"near_done:{f.relative_to(root)}:{n}"
        if not holds.count(root, key):
            holds.bump(root, key)
            return (f"bench-clone: {f.relative_to(root)} line {n} starts State: DONE but goes on after DONE, so the run "
                    "does not read it as done. If the build is done, make that line exactly State: DONE (no backticks) and "
                    "move the rest to the next line; otherwise reword it.")
    import build_hold
    if brand := build_hold.brand_stop(root, transcript):  # a hard privacy hold, before DONE is accepted
        return brand
    if org := build_hold.orgword_stop(root, transcript):  # a recorded one-word organisation in seed data (capped)
        return org
    # a workflow with no GREEN task: spawn --repair; never at the reserved blocks (floor=False)
    if floor and (held := build_hold.floor_stop(root, data)):
        return held
    done = build_hold.done_stop(root)
    if done is not None:
        return done
    # the DONE guard refused again with the same open items on this HEAD: one line instead of the full text
    # (never in place of the close-out, which brings the state line)
    line = build_hold.repeat_line(root)
    if idle_wait(root, data, transcript):
        return ""
    # before PAUSED: nobody resumes a paused solo build (R38f); a board the repeat line replaces is never marked shown
    gap = build_hold.gap_stop(root, transcript, peek=bool(line), data=data)
    if gap:
        return line or gap
    if gap is None and not holds.paused(root) and (rem := worklist.reminder(root)):
        return line or rem
    # every other stop without DONE is held CONT_CAP times per commit (build_hold.continue_stop has the why;
    # PAUSED included: nobody resumes an unattended build). A commit resets the count, so a working build is never
    # cut off and a stuck one still ends.
    # when every hold above lets the stop through and no State: DONE line is written, the close-out once
    if cont := build_hold.continue_stop(root, data):
        return line or cont
    return build_hold.closeout_stop(root, data)


def main() -> int:
    try:
        from session_context import clone_root, read_now

        data = json.load(sys.stdin)
        if data.get("agent_id"):  # inside a subagent
            return 0
        root = clone_root(data.get("cwd", ""))
        if root is None:
            return 0
        if solo(root):
            reason = solo_stop(root, data)
            if reason:
                try:
                    from holds import log_emit
                    log_emit(root, "stop", {"reason": len(reason)})
                except Exception:  # noqa: BLE001
                    pass
                print(json.dumps({"decision": "block", "reason": reason}))
            return 0
        if data.get("stop_hook_active"):  # the soft reminder below is once per stop
            return 0
        now = read_now(root)
        items = [i for i in now.get("next") or [] if not WAITING.search(i)]
        if now.get("state") != "ACTIVE" or not items:
            return 0
        more = f" (top {SHOW} of {len(items)})" if len(items) > SHOW else ""
        reason = (f"bench-clone: {Path(root) / 'clone' / 'NOW.md'} says the build is active and Next still has open "
                  "items" + more + ":\n" + "\n".join(items[:SHOW]) + "\nDo one, or say why not.")
        print(json.dumps({"decision": "block", "reason": reason}))
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"bench-clone stop_nudge error (stop allowed): {type(e).__name__}: {e}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
