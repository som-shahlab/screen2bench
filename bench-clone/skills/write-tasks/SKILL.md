---
name: write-tasks
description: Write the benchmark tasks for a bench-clone environment the way a hard benchmark does - the recorded work, left for the agent to decide, with every effect it saves checked and nothing else. Plans the set from a work table of what the recordings show, sends one task-builder per recorded workflow (fanout.py --task-units) and one task-critic over the set, and runs the task checks. Use when the workflow screens a task walks are built, or when adding or fixing a task.
---

# Write the tasks

A task tests two things at once: can the agent operate this app through a recorded workflow, and can it reason about
the case the way a skilled specialist would. Write it the way a hard benchmark does: a short goal, a hidden
walkthrough, and an outcome that follows from facts the agent has to find. Never copy the wording of the request that
asked for the clone, and never copy a recording's personal data into a goal, a record or a note.

## The task standard (the same text the task guide, the task-builder and the task-critic carry)
Task standard: a task is the recorded work, left for the agent to decide, with every effect it saves checked and
nothing else. 1. Recorded work: a flow task runs a workflow the recordings show, from the start page through its last saved change, on the record(s) that work touches; a novel task uses only the recorded screens and controls and names in `workflow` the recorded workflow whose screens it starts on. Two tracks, each task labelled in metadata.track. Flow tasks ("flow", 1-3 per recorded workflow, written first): the work as the recording shows it, ending in the decision or main saved outcome and the side effects the recording shows and with that same result, every entry and side effect the recording makes (each code, line item, attachment, note field) and never fewer, the record found as the recording finds it; the first (its anchor) on the recorded record, the others on other records the seed holds (or a unit asks for) whose facts lead to that same result. Novel tasks ("novel", after this workflow's flow tasks, as many as are really different work): other real work done with the recorded screens and controls that no recording shows end to end, such as a correction found by comparing two records, a lookup that joins screens the workflows visit separately, or an exception path the recordings show on another record; never a recorded path with only the chosen option changed, never a screen or control the recordings do not show. The recordings fix the work, the screens and the controls; the records
may be any the seed holds. The answer on another record is the one its facts on the screens settle, read with the option's own meaning or a public rule of the field (a deadline passed, a required item missing, a code's published meaning); the recordings need not show that record decided. Where no screen fact settles it, the record lacks the fact: ask for it in a seed row, never stop at the anchor. 2. The agent finds and decides: the goal, 3-6 sentences a supervisor would write, names the
record, the kind of review and what to leave done. It never states or hints at the outcome, never names an option of
any control (the agent reads the choices on the screen), never gives a record fact (apart from the record's own name
or id), a rule that settles the case or text to type, never lists what to read or check (finding where the deciding
facts sit is part of the work), and never names a screen, tab, button or field. The deciding fact is never a label or status that already shows the answer. A note is asked for by what it must
establish (the decision and why), never by the facts it must carry; the agent finds them and writes the words, and one
rubric per fact grades them. The goal does state any value the agent must type that no screen shows (a sign-in, a due
date); a choice from a list is never such a value. The decision is saved with a control whose choices the screen
shows; a typed reason is graded as free text. 3. Every effect is checked, on this task's own record: one eval per
change the agent makes (what it chose or entered), expecting the value the golden leaves; a value the app generates (a
time, a number) is checked for presence only, except where the recorded work copies it into another field (a confirmation number typed into a note): one eval checks that copy against the generated value the state saved. Any other text typed, any other option picked, the same control on
another row clicked, or any step that saves something left out makes an eval fail. One points-3 eval on the decision
or main saved outcome that every other option fails, its description naming the deciding fact that makes its expected
value right; every other eval carries its own points (keep one on every value the agent sets): a wrong decision loses the decision's points and the rest of the run is scored on its own. One check that the other records the work could touch are unchanged, joined to this record having changed (never
to the chosen option, so a wrong answer costs the decision's points once) so it does not hold at reset, and a negative
eval where a wrong action is plausible (the usual route at a trap). No eval on a value the agent did not set (an app
default, a field the app fills, the signed-in user), no two evals on one fact, and every eval can be failed by the
agent's own action. No other task's finished state passes this task's checks. A saved note gets one eval that it
exists, a contains check only on words copied from the goal or the record, and one rubric per element the agent
composes (each deciding fact it names, the reasoning). Viewing evals are not effect checks; an eval on a list item selects the item by this task's record key ([?key=='...']), never by position ([0], [-1]). 4. Nothing extra: no check on something the goal does not ask
for or the recording does not show (the unchanged check of item 3 is not extra; an eval may read any option the recorded control shows); a look at a screen is checked (1 point) only where that screen shows a deciding fact, and such
checks stay under 30% of points; no order the work does not need (two items added in either order both pass), and
where the work needs an order the app enforces it. 5. Sound: no eval holds right after reset; the golden replays from
the start page and every control it uses is the only one of its name where it is used, or is told apart by its row;
every eval has a description saying what it checks on which record; step_by_step is the golden in plain words, its
deciding step marked DECIDING STEP:. 6. As long as the work: the recorded steps plus the lookups the decision rests
on. The request's own numbers (golden actions, evals) are reached with real lookups and the checks the work needs,
never with repeats or padding; a faithful task that stays shorter ships, and STATUS says why. 7. Distinct: each task tests something no other task tests (other work, or one of a workflow's 1-3 flow tasks); a copy is a task on the same record, or the same path with only the chosen option changed (a workflow's flow tasks (up to 3) on other records whose facts lead to the recorded result are not copies, and never differ from the anchor by leaving out a recorded entry); two tasks on
one record interfere, since one's finished state can pass the other's checks.

Why each part: a task that is not the recorded work measures something the recordings never showed; a goal that gives
the answer away tests reading, not reasoning; an effect no eval reads lets a wrong run pass as done; an extra check or
an order the work does not need fails a correct run; a padded step is one an agent can skip with the same result; a copy
measures the same thing twice.

## How to run it
1. **Work table (you, about 10 minutes).** Open `clone/private/task_plan.md` with one table per recorded workflow,
   read from the trace: each change the recording saves (which field, on which kind of record), the decision (the option
   the recording picks, and every exception path the recordings show), the screens that hold the facts the decision rests on, the records
   next to the worked one that a wrong click or a wrong record would change, and each fact a saved note must carry.
2. **Plan the set.** Below the tables, one entry per task: workflow, track (flow or novel), record (existing,
   or a row you append after the recorded rows, with the first screen of every recorded list unchanged and its facts on
   2-3 recorded screens), the expected answer, 2+ deciding facts and their screens, the wrong runs to check against,
   the goal text, and the table rows it covers. Flow tasks first: each workflow's anchor, then up to 2 more on records whose facts lead to the
   recorded result. Then novel tasks: each other real work on the recorded screens (a correction found by comparing
   records, a lookup joining screens the workflows visit separately, an exception path the recordings show on another
   record), never the same path with only the option changed. Check each entry against the standard before
   building. No cap on novel tasks: write each one that tests something no task tests yet (item 7).
3. **Build (task-builder agents).** Append every record the plan builds for a task to `data/seed.json` in one commit,
   then run `fanout.py <project> --task-units` (clone-from-videos scripts) and spawn the `bench-clone:task-builder`
   calls it prints with `run_in_background: true`: one per recorded workflow, **at most 3 running at a time**. Each
   brief holds that workflow's plan entries, the request's own task lines (clone/private/request.txt) verbatim, its task
   files, its own port, the commit command and the plugin directory's absolute path (an agent cannot expand plugin
   variables). Builders never write the seed: a builder that needs a record changed returns the exact rows as `seed:`
   lines in its report (clone/notes/reports/task-<k>.md); you append them, commit, and run --task-units again. A builder that returns "cannot carry" (a fact or an
   option the recording shows is missing from its screen, or a control does nothing) has found a gap in the clone:
   fix that screen as the recording shows it, commit, then, once that unit has returned (it holds its unwritten task files
   while it runs), write that task yourself; never drop the work or bend the task around the gap. Keep building screens while they work: builders replay
   their goldens in parallel and take every step's name from names.py. A task you write yourself follows the
   same brief (agents/task-builder.md).
4. **Check.** A task ships on `python3 ${CLAUDE_PLUGIN_ROOT}/skills/verify-benchmark/scripts/check_tasks.py --task <id> --ship`
   GREEN (static checks, task_lint, one golden replay). Neither `--ship` nor `--quick` is the task check: after the last task commit (and the last screen commit, since a
   renamed label breaks goldens) run the full `check_tasks.py` in the background: it replays wrong runs of every task
   (each saving step left out, other text, the next option, the neighbouring same-named control, another record) and
   each must fail an eval. Fix each RED in its task. Only a VALIDITY RED (the golden does not replay, its evals already
   hold at reset, its reset is not exact) parks a task: the close-out moves it to `clone/private/drafts/<id>.red.json`
   (never deleted; move it back once its own task check passes it). A task whose golden replays is never moved out.
   task_lint runs inside every task check: its REDs (the answer or the options in the goal, a goal that walks the
   screens, hands over the facts, a rule, a checklist or the note's text, a removal no eval checks, look checks over
   their share, a copy) are fixed like any RED; its length line is a WARN.
5. **Critique (task-critic agent).** Once every workflow's task unit has returned (the whole set is written), `fanout.py . --task-critic` prints the brief and spawn
   line of one background `bench-clone:task-critic` over the whole set. It checks every task against the standard and the work table and writes
   `clone/private/review/tasks.critic.md`. Send each RED line to a task-builder, then rerun step 4.
6. **Ship.** Commit the tasks and `clone/private/task_plan.md`.

## The task file
`clone/tasks/<id>.json` has the keys of build-environment `references/tasks.md` (id, goal, start, max_steps,
step_by_step, golden, evals, each eval with a description) plus a hidden `metadata` object, which the agent under test
never sees:
```json
"metadata": {"track": "flow|novel", "settled_outcome": "<the decision and what must be left done>",
             "outcome_basis": "<why, from the record's facts, in plain words>",
             "what_makes_it_hard": "<what must be found, or what makes the usual answer wrong here>",
             "deciding_facts": ["<fact 1 and the screen that shows it>", "<fact 2 and its screen>"],
             "options": ["<every option of the decision control>"]}
```
A worked example and bad-to-good goal rewrites are in `references/examples.md`.

Start when the task guide arrives. Plan the tasks (clone/private/task_plan.md) while the screen units run; start the task-builders once the units that own the recorded workflows' screens have committed --final, in parallel with the fidelity critics. Not at the very end: a build that runs out of time with polished
screens ships no tasks, and one that starts task-builders before its screens exist writes goldens against screens that
are not built yet.
