"""Guides: what the model needs to see, delivered as context at the moment it applies; nothing is refused.

Why: builds never opened a reference file on their own; only SKILL.md (once), quick_prepare's output,
stage.py's output and hook messages reached the model. And the plugin's own texts disagreed on when a build is done
(the model asked the user instead of deciding). So:
  DONE      ONE definition of done (DONE) and how to write it (DONE_HOW), word for word the same in SKILL.md's
            playbook, the session card (which shows the playbook), the finish guide and stage-5.md
            (tests/test_done_definition.py checks it); the finish clock (holds.FINISH_FRAC) ends the build;
  playbook  SessionStart startup, resume and compact (session_context.py): SKILL.md's `## Playbook`, read live;
  fidelity  PostToolUse on the first Read of a type sheet (else of a clone/private/brief/T*.md file);
  timeline  PostToolUse on the first main-thread app write, only if a recording's timeline sheet is still unread
            (the timeline order is only in the brief's output);
  privacy   PostToolUse on the first main-thread app write: invent the seed data, and the gate reads served pages;
  tasks     PostToolUse once work-list item 2a is done, or after the first write under tasks/ or clone/tasks/;
  finish    PostToolUse once work-list items 1-3 are done.
Each guide reaches the main thread once per build: an O_CREAT|O_EXCL marker file clone/.hooks/guide-<name> (18 parallel
Reads deliver it once) and never from a subagent (its Read would use the guide up unseen). A resumed or compacted
session sees the current phase's guide again on the session card.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

DONE = ("Done = every recorded screen type built from its frames and reachable by clicks from / (a reach run on the curre"
        "nt commit finds its recorded text), a task per recorded workflow and as many distinct tasks as the recordings support, the full task check with no task RED (each golden replays and each wrong run fails), the server resets, th"
        "e two hard gates GREEN (the server starts and resets: server, check_env; no recorded personal data ships: "
        "privacy_gate).")
# how a build writes DONE, word for word in SKILL.md and stage-5.md too; between the two, each place says in its
# own words when to stop (the scoreboard shows no gap you can still close, or FINISH NOW)
DONE_HOW = ("When Done holds, write State: DONE as a line of its own (nothing after DONE) and list what you did not "
            "verify under UNVERIFIED. At FINISH NOW write it after the close-out even if Done does not hold: there State: "
            "DONE records that the build is closed out (committed, the two hard gates GREEN), not that Done holds, so the "
            "next line says Complete: no with the types still open (name the open privacy or brand item there), and the "
            "rest goes under Open questions and "
            "UNVERIFIED. A second record the recordings show on a built template is seeded, never left "
            "out. STATUS.md ships with the clone: name screens by their ids (T09, s013) and records by their surrogate ids "
            "or roles, never by a person, product, vendor or organisation name or an identifier a recording shows (the "
            "privacy gate reads STATUS.md like any shipped file).")
STOPPING = ("At each stop the hook shows the scoreboard and the next gap; write DONE when it shows no gap you can still "
            "close, or at FINISH NOW after the close-out (then Complete: no with the types still open).")

FIDELITY = (
    "bench-clone fidelity guide (once, while you look). Fidelity to the recording comes first: "
    "1. Before any app write, Read every recording's timeline sheets (clone/frames/<recording>/sheet_*.jpg, the whole "
    "video in order), then the type sheets and the trace notes. The full-size frames (clone/private/brief/<type>.md "
    "lists them) are for the units that build each type, and each unit keeps its frames open while it writes; if you "
    "write a type yourself, open its frames first. The brief is an index of what to look at; the frames are the spec. "
    "2. Copy the exact text, layout, columns, order and colours; same header, nav and panel positions on every screen. "
    "No URL, port, file path or developer text on a screen the recording does not show it on (it is text the "
    "recorded app never shows). "
    "A label the recording never shows is as wrong as a missing one: no invented tabs, columns, buttons or headings. "
    "3. Build every recorded type, including the second application the recording switches to; a click from / must "
    "reach each one. A list shows the record the workflow opens within its first screen (keep the recorded order). "
    "Seed every record the recordings open, each in the state its frames show (status, document list, filled fields), "
    "each reachable from its list; names and IDs from the surrogate map, any document body written new. The same "
    "template for two records in two states is two seeded records (one route), and a clone with one record there "
    "cannot show one of those screens. "
    "4. A dialog opens over its page, never as its own route. "
    "5. In a table row only the control the recording clicks is a link; the other cells are plain text. "
    "6. Each screen's code carries its type id as a comment (`// T07`). Never copy a recorded image into app/. "
    "7. Look at each screen in the order Next names them: `python3 {compare} . --screens <its sNNN> --pair`, then "
    "the per-screen loop (references/screen-loop.md); `python3 {compare} .` scores every screen. Commit through "
    "commit_units.sh at milestones (the whole first pass, then each fixed batch). "
    "Look at your own app next to its frames, screen by screen: a score says that a screen differs, not what differs. "
    "A screen that stops improving after three re-shoots gets another method (each frame_spec number literally, a "
    "rebuild in a new file keeping the closer one), never a stop; a polish round that turns a golden RED, loses a task "
    "or hides a screen is fixed or reverted. Build only what the recordings show."
)

TASK_START = ("Plan the tasks (clone/private/task_plan.md) while the screen units run; start the task-builders once "
              "the units that own the recorded workflows' screens have committed --final, in parallel with the fidelity "
              "critics.")   # = opening.TASK_START (tests pin the equality)
# The task standard: ONE text, stated here and copied verbatim into write-tasks SKILL.md, agents/task-builder.md and
# agents/task-critic.md (tests/test_task_coherence.py asserts each holds it). Every task rule an agent reads is this
# text; other texts point to it instead of restating it.
TASK_STANDARD = (
    "Task standard: a task is the recorded work, left for the agent to decide, with every effect it saves checked "
    "and nothing else. "
    "1. Recorded work: a flow task runs a workflow the recordings show, from the start page through its last saved "
    "change, on the record(s) that work touches; a novel task uses only the recorded screens and controls and names in "
    "`workflow` the recorded workflow whose screens it starts on. Two tracks, each task labelled in metadata.track. Flow tasks (\"flow\", 1-3 per "
    "recorded workflow, written first): the work as the recording shows it, ending in the decision or main saved "
    "outcome and the side effects the recording shows and with that same result, every entry and side effect the recording makes (each code, line item, attachment, note field) and never fewer, the record found as the recording finds it; the first (its anchor) on the "
    "recorded record, the others on other records the seed holds (or a unit asks for) whose facts lead to that same "
    "result. Novel tasks (\"novel\", after this workflow's flow tasks, as many as are really different work): "
    "other real work done with the recorded screens and controls that no recording shows end to end, such as a "
    "correction found by comparing two records, a lookup that joins screens the workflows visit separately, or an "
    "exception path the recordings show on another record; never a recorded path with only the chosen option "
    "changed, never a screen or control the recordings do not show. The recordings fix the work, the screens and "
    "the controls; the records may be any the seed holds. The answer on another record is the one its facts on the "
    "screens settle, read with the option's own meaning or a public rule of the field (a deadline passed, a required item "
    "missing, a code's published meaning); the recordings need not show that record decided. Where no screen fact "
    "settles it, the record lacks the fact: ask for it in a seed row, never stop at the anchor. "
    "2. The agent finds and decides: the goal, 3-6 sentences a supervisor would write, names the record, the kind of "
    "review and what to leave done. It never states or hints at the outcome, never names an option of any control "
    "(the agent reads the choices on the screen), never gives a record fact (apart from the record's own name or id),"
    " a rule that settles the case or text to type, never lists what to read or check (finding where the deciding "
    "facts sit is part of the work), and never names a screen, tab, button or field. The deciding fact is never a label or status that already shows the answer. A note is asked for by what it "
    "must establish (the decision and why), never by the facts it must carry; the agent finds them and writes the "
    "words, and one rubric per fact grades them. The goal does state any value the agent must type that no screen "
    "shows (a sign-in, a due date); a choice from a list is never such a value. The decision is saved with a control "
    "whose choices the screen shows; a typed reason is graded as free text. "
    "3. Every effect is checked, on this task's own record: one eval per change the agent makes (what it chose or "
    "entered), expecting the value the golden leaves; a value the app generates (a time, a number) is checked for "
    "presence only, except where the recorded work copies it into another field (a confirmation number typed into a note): one eval checks that copy against the generated value the state saved. Any other text typed, any other option picked, the same control on another row clicked, or any "
    "step that saves something left out makes an eval fail. One points-3 eval on the decision or main saved outcome "
    "that every other option fails, its description naming the deciding fact that makes its expected value right; "
    "every other eval carries its own points (keep one on every value the agent sets): a wrong decision loses the "
    "decision's points and the rest of the run is scored on its own. One "
    "check that the other records the work could touch are unchanged, joined to this record having changed (never to "
    "the chosen option, so a wrong answer costs the decision's points once) so it does not hold at reset, and a "
    "negative eval where a wrong action is plausible (the usual route at a trap). No eval on a value the agent did not "
    "set (an app default, a field the app fills, the signed-in user), no two evals on one fact, and every eval can be "
    "failed by the agent's own action. No "
    "other task's finished state passes this task's checks. A saved note gets one eval that it exists, a contains "
    "check only on words copied from the goal or the record, and one rubric per element the agent composes (each "
    "deciding fact it names, the reasoning). Viewing evals are not effect checks; an eval on a list item selects the "
    "item by this task's record key ([?key=='...']), never by position ([0], [-1]). "
    "4. Nothing extra: no check on something the goal does not ask for or the recording does not show (the unchanged "
    "check of item 3 is not extra; an eval may read any option the recorded control shows); a look at a screen is checked (1 point) only where that screen shows a deciding "
    "fact, and such checks stay under 30% of points; no order the work does not need (two items added in either "
    "order both pass), and where the work needs an order the app enforces it. "
    "5. Sound: no eval holds right after reset; the golden replays from the start page and every control it uses is "
    "the only one of its name where it is used, or is told apart by its row; every eval has a description saying what "
    "it checks on which record; step_by_step is the golden in plain words, its deciding step marked DECIDING STEP:. "
    "6. As long as the work: the recorded steps plus the lookups the decision rests on. The request's own numbers "
    "(golden actions, evals) are reached with real lookups and the checks the work needs, never with repeats or "
    "padding; a faithful task that stays shorter ships, and STATUS says why. "
    "7. Distinct: each task tests something no other task tests (other work, or one of a workflow's 1-3 flow tasks); "
    "a copy is a task on the same record, or the same path with only the chosen option changed (a workflow's flow tasks (up to 3) on other records whose facts lead to the recorded result are not copies, and never differ from the anchor by leaving out a recorded entry); two tasks on one record interfere, since one's finished state can pass the other's checks."
)
TASKS = (
    "bench-clone task guide (once, when the screen units start). The tasks follow the task standard below; the "
    "task-builders and the task-critic carry the same text. " + TASK_STANDARD + " "
    "How: 1. Plan (you): clone/private/task_plan.md opens with a work table per recorded workflow, from the "
    "trace: each change the recording saves, the decision (the option the recording picks, and every exception path the recordings show), "
    "the screens that hold deciding facts, the records next to the worked one that a wrong click would change, and each "
    "fact a saved note must carry. Then one entry per task: workflow, track (flow or novel), "
    "record (existing, or one you append after the recorded rows, with the first screen of every recorded list "
    "unchanged and its facts on 2-3 screens), expected answer, 2+ deciding facts with their screens, the wrong runs "
    "to check against, the goal, and the table rows it covers. Flow tasks first: each workflow's anchor, then up to "
    "2 more on records whose facts lead to the recorded result; then novel tasks, each other real work on the "
    "recorded screens (a correction, a cross-screen lookup, an exception path the recordings show), never the same "
    "path with another option. No cap on novel tasks: write each one that tests something no task tests yet (item 7). "
    "2. Build. " + TASK_START + " First append every record the plan builds for a task in one commit, then run "
    "`python3 {fanout} <project> --task-units`: it writes one brief per recorded workflow (its plan entries, the "
    "request's task lines verbatim, its task files, its own port, the commit command and the plugin directory) and "
    "prints one bench-clone:task-builder Agent call per workflow, at most 3 running at a time (run_in_background: "
    "true); spawn what it prints while you keep fixing screens. Builders never write the seed: a builder that "
    "needs a record changed returns the exact rows as `seed:` lines in its report (clone/notes/reports/task-<k>.md); "
    "you append them, commit, and run --task-units again (that unit runs once more for them). A builder that returns \"cannot carry\" (a fact "
    "or an option the recording shows is missing from its screen, or a control does nothing) has found a gap in the "
    "clone: fix that screen as the recording shows it, commit, then, once that unit has returned (it holds its "
    "unwritten task files while it runs), write that task yourself; never drop the work or bend the task around the gap. Never delete a written task to replace it with a new one: repair it in place (its recorded entries stay). "
    "3. Check: a task ships on `python3 {check} --task <id> --ship` GREEN. Neither --ship nor --quick is the task "
    "check: after the last task commit run the full "
    "`python3 {check}` in the background and fix each RED in its task (a wrong run that passes: add the eval that "
    "tells it apart). Only a VALIDITY RED parks a task, and the close-out does that itself; a task whose golden "
    "replays is never moved out. task_lint runs inside every task check (`python3 {lint} .` lints the whole set in seconds): its REDs (the answer, the options, the text to type, the deciding facts or the rule in the goal, a walk-through goal, a removal no eval checks, look checks over their share, a copy) are fixed like any RED, and a goal that hands over the work keeps work-list item 3 open; its length line is a WARN. If the request ships its own "
    "task checker, run `{validate}` in the background. "
    "4. Critique: once every workflow's task unit has returned (the set is built), `python3 {fanout} . --task-critic` prints the brief and spawn line of one "
    "background bench-clone:task-critic over the set (--task-units and Next print it too when it is due); send each RED line of clone/private/review/tasks.critic.md "
    "to a task-builder. Never edit a goal or eval to move a score; fix the task or the record."
)

TIMELINE = ("bench-clone look note (once, information only): {n} of {m} timeline sheet(s) are unread: {names}. They "
            "show each whole recording in order, which the type sheets do not; Read them in parallel Read calls before "
            "the next screen.")

PRIVACY = (
    "bench-clone privacy guide (once, at your first app write). The recordings show real people and organisations; "
    "nothing that ships may: every tracked file, the git history, and every page the clone serves. From the first "
    "seed record on, invent the data: names, birth dates, MRNs, member, claim and auth IDs, phones and addresses come "
    "from `python3 {surrogates} map` (its map stays in clone/private/), and payer, plan, facility and vendor names are "
    "invented too, even a one-word one, never a recorded one or a real company from memory. A screen that builds "
    "an ID from parts (a prefix + a counter) needs invented parts. The hard gate is `bash {gate} .`: files, history, brand names and every served page "
    "(the running clone's rendered text, links followed); a hit, or a page it could not read, is RED. Right after "
    "the shell and seed commit run `bash {gate} . --fast` in the background (files and history only: no server, no "
    "browser, a few minutes), so a hit shows while the build is young, and fix what it names; the served-page scan runs at "
    "the gates (gates.py), not during the build. "
    "A privacy RED is fixed in the data a task or screen shows, never by removing or moving a task out of "
    "clone/tasks: the task keeps working on the corrected record. "
    "build-environment's references/healthcare.md has the rest."
)

_SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "clone-from-videos" / "scripts"
VALIDATE = f"python3 {_SCRIPTS / 'validate.py'} ."  # = stage.VALIDATE_CMD (tests pin the equality)
TASKS = TASKS.replace("{plugin}", str(_SCRIPTS.parents[2])).replace("{check}", str(_SCRIPTS.parents[1] / "verify-benchmark" / "scripts" / "check_tasks.py")).replace(
    "{validate}", VALIDATE).replace("{fanout}", str(_SCRIPTS / "fanout.py")).replace("{lint}", str(_SCRIPTS.parents[1] / "verify-benchmark" / "scripts" / "task_lint.py"))
FIDELITY = FIDELITY.replace("{compare}", str(_SCRIPTS / "compare_sheet.py"))
PRIVACY = PRIVACY.replace("{surrogates}", str(_SCRIPTS.parents[1] / "build-environment" / "scripts" / "surrogates.py")
                          ).replace("{gate}", str(_SCRIPTS.parents[1] / "verify-benchmark" / "scripts" / "privacy_gate.sh"))

FINISH = (
    "bench-clone finish guide. From here: "
    "1. Before FINISH NOW: build the screen types still open (work list 2b), then fix what breaks a task. "
    "2. Two hard gates: the server starts and resets, no recorded personal data "
    "ships (privacy_gate, brand names included). Everything else a check reports is a to-do. "
    "3. Run the full `{quick}` once before you finish (golden replay, evals, wrong runs, on-screen text no frame "
    "shows) and, if the request ships its own task checker, `{validate}`, both in the background (Bash run_in_background) while you keep building, and act on its result when it reports (at FINISH NOW the close-out runs its gates in the foreground), and "
    "fix what they report. Re-run the full check only after a commit "
    "that changed what its REDs measure; between runs, fix with --fast. "
    "4. " + DONE + " " + STOPPING + " " + DONE_HOW
)


def playbook() -> str:
    """SKILL.md's `## Playbook` section, word for word (read live, so an edit applies at once); '' if not found."""
    base = os.environ.get("CLAUDE_PLUGIN_ROOT")
    paths = ([Path(base) / "skills" / "clone-from-videos" / "SKILL.md"] if base else []) + \
        [Path(__file__).resolve().parents[1] / "skills" / "clone-from-videos" / "SKILL.md"]
    for p in paths:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        m = re.search(r"^## Playbook\n(.*?)(?=^## |\Z)", text, re.S | re.M)
        return m.group(0).strip() if m else ""
    return ""


def _marker(root: Path, name: str) -> Path:
    import holds
    return holds.hooks_dir(root) / f"guide-{name}"


def once(root: Path, name: str) -> bool:
    """True the first time a guide is asked for in this build (and records it), False after: O_CREAT|O_EXCL, so
    parallel hook processes deliver it once."""
    try:
        os.close(os.open(_marker(root, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        return True
    except FileExistsError:
        return False


def shown(root: Path, name: str) -> bool:
    return (root / "clone" / ".hooks" / f"guide-{name}").is_file()


def finish_text(root: Path) -> str:
    import stage
    return FINISH.format(validate=stage.VALIDATE_CMD, quick=f"python3 {_SCRIPTS / 'quick_check.py'} .")


def timeline_note(root: Path) -> str:
    """TIMELINE naming every recording's unread timeline sheet (look_guard.timeline), '' when all were Read."""
    import look_guard
    sheets = look_guard.timeline(root)
    missing = look_guard.unread(root, sheets)
    return TIMELINE.format(n=len(missing), m=len(sheets), names=", ".join(missing)) if missing else ""


def text(name: str, root: Path) -> str:
    return finish_text(root) if name == "finish" else {"fidelity": FIDELITY, "tasks": TASKS, "privacy": PRIVACY}[name]
